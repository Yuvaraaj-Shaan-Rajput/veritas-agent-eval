import json
from pathlib import Path

import pytest

from veritas.cli import main
from veritas.demo import execute_demo
from veritas.runner import capture

CASES = str(Path(__file__).resolve().parents[1] / "examples/cases.json")


def test_replay(tmp_path):
    folder = tmp_path / "demo"
    args = ["run-demo", "--cases", CASES, "--out-dir", str(folder)]
    assert main(args + ["--strict"]) == 1
    report = (folder / "report.json").read_bytes()
    assert [r["status"] for r in json.loads(report)["runs"]] == [
        "pass", "fail", "fail", "pass", "fail", "fail"
    ]
    replay = tmp_path / "replay.json"
    assert main(["evaluate", "--cases", CASES, "--runs", str(folder / "runs.json"),
                 "--out", str(replay)]) == 0
    assert replay.read_bytes() == report
    assert main(args) == 2
    assert (folder / "report.json").read_bytes() == report


def test_no_claim_as_evidence():
    runs, traces = execute_demo()
    assert runs[2]["output"]["claim"]
    assert runs[2]["tool_calls"] == traces[2]["calls"] == []


def test_caught_failure():
    runs, traces = execute_demo()
    assert runs[4]["status"] == "completed"
    assert runs[4]["tool_calls"][0]["status"] == "error"
    assert traces[4]["calls"][0]["error_type"] == "KeyError"


def test_crash_preserves_history():
    runs, traces = execute_demo()
    assert runs[5]["status"] == "failed"
    assert runs[5]["output"] is None
    assert traces[5]["error_type"] == "RuntimeError"
    assert traces[5]["calls"][0]["result"]["stock"] == 7


def test_snapshots_and_retry():
    def mutate(data):
        data.append(2)
        return data

    def agent(call):
        try:
            call("unknown")
        except KeyError:
            pass
        result = call("change", data=[1])
        result.append(3)
        return result

    run, trace = capture("a", "b", agent, {"change": mutate})
    assert run["output"] == [1, 2, 3]
    assert [e["call_id"] for e in run["tool_calls"]] == ["1", "2"]
    event = trace["calls"][1]
    assert event["arguments"] == {"data": [1]}
    assert event["result"] == [1, 2]
    assert 0 <= event["duration_ns"] <= trace["duration_ns"]


@pytest.mark.parametrize("bad", [float("nan"), object(), {1: "x"}])
def test_invalid_tool_response(bad):
    run, trace = capture("a", "b", lambda call: call("tool"), {"tool": lambda: bad})
    assert run["status"] == "failed"
    assert trace["calls"][0]["status"] == "error"
    json.dumps(trace, allow_nan=False)


def test_expired_callback():
    saved = []
    capture("a", "b", lambda call: saved.append(call), {})
    with pytest.raises(RuntimeError):
        saved[0]("tool")
