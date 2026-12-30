import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from veritas.api import create_app
from veritas.cli import main
from veritas.live import (
    AgentProtocolError, BudgetExceeded, OllamaClient, ProviderError,
    execute_live, LIVE_CASES, MAX_TURNS,
)


def tool_call(name, args):
    return {"done": True, "message": {"role": "assistant", "content": "",
            "tool_calls": [{"function": {"name": name, "arguments": args}}]},
            "prompt_eval_count": 20, "eval_count": 8}


def final(value):
    return {"done": True, "message": {"role": "assistant", "content": json.dumps(value)},
            "prompt_eval_count": 30, "eval_count": 10}


class ScriptedProvider:
    def check(self, model):
        return {"model": model, "digest": "fixture-digest", "size": 100}

    def chat(self, model, messages, tools, seed):
        prompt = messages[1]["content"]
        assert all(v not in prompt for v in ("19.95", "59.85", "contains 7"))
        assert not any("checks" in m for m in messages)
        refund = "refund" in prompt
        name, sku = ("pricing_lookup", "R1") if refund else ("inventory_get", "A123")
        if messages[-1]["role"] == "user":
            return tool_call(name, {"sku": sku})
        result = json.loads(messages[-1]["content"])
        if "error" in result:
            return tool_call(name, {"sku": sku})
        return final({"refund": result["cents"] * 3 / 100, "currency": result["currency"]}
                     if refund else {"items": [result]})


def test_clean_and_recovery():
    cases, records, traces, report, manifest = execute_live(ScriptedProvider(), mode="both")
    assert cases == LIVE_CASES
    assert report["summary"]["pass"] == 4
    assert manifest["summary"]["provider_failures"] == 0
    assert manifest["summary"]["model_turns"] == 10
    assert manifest["summary"]["generated_tokens"] == 88
    for record, trace, trial in zip(records, traces, manifest["trials"]):
        assert record["run_id"] == trace["run_id"] == trial["run_id"]
        assert "expected_status" not in trial
        assert trial["observed_status"] == "pass"
        expected = ["error", "ok"] if trial["scenario"] == "transient-error" else ["ok"]
        assert [t["status"] for t in record["tool_calls"]] == expected
        assert trace["model"]["digest"] == "fixture-digest"


class Skipper(ScriptedProvider):
    def chat(self, model, messages, tools, seed):
        return final({"refund": 59.85, "currency": "USD"} if "refund" in messages[1]["content"]
                     else {"items": [{"sku": "A123", "stock": 7}]})


def test_self_report_cannot_pass():
    _, records, traces, report, manifest = execute_live(Skipper())
    assert report["summary"]["fail"] == 2
    assert all(not r["tool_calls"] for r in records)
    assert all(not t["calls"] for t in traces)


class Unknown(ScriptedProvider):
    def chat(self, model, messages, tools, seed):
        if len(messages) == 2:
            return tool_call("pricing.lookup", {"sku": "R1"})
        assert json.loads(messages[-1]["content"]) == {"error": "KeyError"}
        return final({})


def test_unadvertised_tool_cannot_dispatch():
    _, records, traces, report, _ = execute_live(Unknown())
    assert report["summary"]["fail"] == 2
    assert all(r["tool_calls"][0]["name"] == "unknown.pricing.lookup" for r in records)
    assert all(r["tool_calls"][0]["status"] == "error" for r in records)


class Unavailable(ScriptedProvider):
    def chat(self, *args):
        raise ProviderError("simulated network failure")


def test_provider_failure_visible():
    _, records, traces, report, manifest = execute_live(Unavailable())
    assert report["summary"]["fail"] == 2
    assert manifest["summary"]["provider_failures"] == 2
    assert all(t["model"]["provider_failure"] for t in traces)
    assert all(r["status"] == "failed" for r in records)
    assert manifest["summary"]["prompt_tokens"] is None


class Invalid(ScriptedProvider):
    def chat(self, *args):
        return {"done": True, "message": {"role": "assistant", "content": "not JSON"}}


def test_invalid_final_answer():
    _, records, traces, report, _ = execute_live(Invalid())
    assert report["summary"]["fail"] == 2
    assert all(t["error_type"] == "AgentProtocolError" for t in traces)
    assert all(t["model"]["turns"][0]["message"]["content"] == "not JSON" for t in traces)


class Infinite(ScriptedProvider):
    def chat(self, *args):
        return tool_call("inventory_get", {"sku": "A123"})


def test_turn_budget():
    _, records, traces, report, _ = execute_live(Infinite())
    assert report["summary"]["fail"] == 2
    assert all(len(t["model"]["turns"]) == MAX_TURNS for t in traces)
    assert all(t["error_type"] == "BudgetExceeded" for t in traces)


@pytest.mark.parametrize("kwargs", [{"model":"remote-cloud"}, {"repeats":4}, {"seed":-1}, {"mode":"unknown"}])
def test_invalid_config(kwargs):
    with pytest.raises(ValueError):
        execute_live(ScriptedProvider(), **kwargs)


def test_ollama_wire_format(monkeypatch):
    client = OllamaClient()
    seen = []
    def req(path, payload=None, timeout=None):
        seen.append((path,payload,timeout))
        if path == "/api/tags":
            return {"models":[{"name":"qwen3:8b","digest":"abc","size":100}]}
        return final({})
    monkeypatch.setattr(client, "_request", req)
    assert client.check("qwen3:8b")["digest"] == "abc"
    client.chat("qwen3:8b", [{"role":"user","content":"sample"}], [], 42)
    assert seen[1][0] == "/api/chat"
    assert seen[1][1]["stream"] is False
    assert seen[1][1]["think"] is False
    assert seen[1][1]["options"]["seed"] == 42
    with pytest.raises(ProviderError, match="not installed"):
        client.check("qwen3:4b")


def test_live_api_persists(tmp_path):
    url = f"sqlite:///{tmp_path / 'live.db'}"
    with TestClient(create_app(url, ScriptedProvider)) as c:
        response = c.post("/v1/live", json={"mode":"both"})
        assert response.status_code == 201
        row = response.json()
        assert row["kind"] == "live" and row["summary"]["pass"] == 4
        batch_id = row["batch_id"]
        assert c.get(f"/v1/batches/{batch_id}").json() == row
        details = c.get(f"/v1/batches/{batch_id}/runs/refund-calculation--transient-error--1").json()
        assert details["trace"]["model"]["turns"][0]["message"]["tool_calls"]
        assert c.post("/v1/live", json={"model":"bad"}).status_code == 422
    with TestClient(create_app(url)) as c:
        assert c.get(f"/v1/batches/{batch_id}").json()["kind"] == "live"


def test_missing_model_no_batch(tmp_path):
    class Missing(ScriptedProvider):
        def check(self, model):
            raise ProviderError("model unavailable")
    with TestClient(create_app(f"sqlite:///{tmp_path / 'missing.db'}", Missing)) as c:
        assert c.post("/v1/live", json={}).status_code == 503
        assert c.get("/v1/batches").json()["items"] == []


def test_cli_live(tmp_path, monkeypatch):
    monkeypatch.setattr("veritas.live.OllamaClient", ScriptedProvider)
    folder = tmp_path / "live"
    assert main(["live","--out-dir",str(folder)]) == 0
    assert json.loads((folder / "report.json").read_text())["summary"]["pass"] == 2
    assert (folder / "live.json").is_file()
    assert main(["live","--out-dir",str(folder)]) == 2


def test_native_http_transport(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from veritas import live
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def send_json(self, data):
            encoded = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self):
            observed.append(self.path)
            self.send_json({"models": [{"name": "qwen3:8b", "size": 100, "digest": "stub"}]})

        def do_POST(self):
            observed.append(self.path)
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert payload["stream"] is False and payload["think"] is False
            self.send_json(ScriptedProvider().chat(
                payload["model"], payload["messages"], payload["tools"], payload["options"]["seed"]
            ))

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setattr(live, "BASE", f"http://127.0.0.1:{server.server_port}")
        try:
            _, _, traces, report, manifest = execute_live(OllamaClient(timeout=5), mode="both")
            assert report["summary"]["pass"] == 4
            assert observed == ["/api/tags"] + ["/api/chat"] * 10
            assert manifest["digest"] == "stub"
            assert traces[0]["model"]["prompt_tokens"] == 50
        finally:
            server.shutdown()
            thread.join(timeout=5)
