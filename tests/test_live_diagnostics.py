import json
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from veritas.api import create_app
from veritas.live import _parse_final, InvalidFinalJSON, execute_live, OllamaClient
from test_live import ScriptedProvider, final

class ThinkSuffix(ScriptedProvider):
    def chat(self,*args):
        response=super().chat(*args)
        msg=response["message"]
        if not msg.get("tool_calls"):
            msg["content"]="Model commentary</think>\n"+msg["content"]
        return response

def test_strict_vs_normalized():
    _,_,strict,report,m=execute_live(ThinkSuffix())
    assert report["summary"]["fail"]==2
    assert m["summary"]["failure_counts"]=={"invalid_json":2}
    _,_,traces,report,m=execute_live(ThinkSuffix(),parsing="think-suffix")
    assert report["summary"]["pass"]==2
    assert m["summary"]["normalized_passes"]==2
    assert all(t["model"]["turns"][-1]["provider_response"]["message"]["content"].startswith("Model commentary") for t in traces)
    assert m["settings"]["parsing"]=="think-suffix"

@pytest.mark.parametrize("bad", ['prefix {"ok":1}', '</think>{"x":1} trailing', '</think></think>{"x":1}', '</think>{"x":1,"x":2}', '</think>[]'])
def test_no_arbitrary_json_extraction(bad):
    with pytest.raises(InvalidFinalJSON):
        _parse_final(bad,"think-suffix")

class Length(ScriptedProvider):
    def chat(self,*args):
        response=super().chat(*args)
        response["done_reason"]="length"
        return response

def test_truncation_rejects_even_tool_call():
    _,runs,traces,report,m=execute_live(Length(),num_predict=2048)
    assert report["summary"]["fail"]==2
    assert all(not r["tool_calls"] for r in runs)
    assert m["summary"]["failure_counts"]=={"token_budget":2}
    assert m["settings"]["num_predict"]==2048
    assert m["summary"]["median_execution_ns"]>=0
    assert all(t["failure_kind"]=="token_budget" for t in m["trials"])

def test_budget_wire_format(monkeypatch):
    client=OllamaClient()
    captured=[]
    def req(path,payload=None,timeout=None):
        if path=="/api/tags":
            return {"models":[{"name":"qwen3:8b","size":100,"digest":"mock"}]}
        captured.append(payload["options"]["num_predict"])
        return ScriptedProvider().chat(payload["model"],payload["messages"],payload["tools"],payload["options"]["seed"])
    monkeypatch.setattr(client,"_request",req)
    _,_,_,report,m=execute_live(client,num_predict=1024)
    assert report["summary"]["pass"]==2
    assert captured==[1024]*4

def test_live_comparison_round_trip(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path/'test.db'}",ThinkSuffix)) as client:
        strict=client.post("/v1/live",json={"num_predict":512}).json()
        normalized=client.post("/v1/live",json={"num_predict":1024,"parsing":"think-suffix"}).json()
        assert strict["summary"]["fail"]==2
        assert normalized["summary"]["pass"]==2
        comparison=client.get("/v1/live-comparisons").json()["items"]
        assert [x["batch_id"] for x in comparison]==[normalized["batch_id"],strict["batch_id"]]
        assert comparison[0]["experiment"]["settings"]["num_predict"]==1024
        assert client.post("/v1/live",json={"num_predict":999}).status_code==422
        assert client.post("/v1/live",json={"parsing":"whatever"}).status_code==422

def test_wrong_output_classification():
    class Wrong(ScriptedProvider):
        def chat(self,*args):
            r=super().chat(*args)
            return r if r["message"].get("tool_calls") else final({"wrong":1})
    *_,report,m=execute_live(Wrong())
    assert report["summary"]["fail"]==2
    assert m["summary"]["failure_counts"]=={"output_mismatch":2}
