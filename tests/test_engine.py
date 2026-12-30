import json
from pathlib import Path

import pytest

from veritas import engine
from veritas.cli import main
from veritas.contracts import Case, CheckSpec, ContractError, Run, parse_cases, parse_runs
from veritas.engine import evaluate_batch, evaluate_run

ROOT = Path(__file__).resolve().parents[1]


def case(spec=None):
    return Case.from_dict({"case_id": "c", "task": "test", "checks": [spec or {"id": "value", "kind": "exact", "path": ["value"], "expected": 7}]})


def run(output=None, calls=None, status="completed", run_id="r", case_id="c"):
    return Run.from_dict({"run_id": run_id, "case_id": case_id, "status": status, "output": {"value": 7} if output is None else output, "tool_calls": calls or []})


def tool(status="ok", name="lookup", call_id="1"):
    return {"call_id": call_id, "name": name, "status": status}


@pytest.mark.parametrize("value,expected", [(7, "pass"), (7.0, "pass"), (8, "fail"), ("7", "fail"), (True, "fail"), (None, "fail")])
def test_exact(value, expected):
    assert evaluate_run(case(), run({"value": value})).status == expected


def test_nested_booleans_not_numbers():
    c = case({"id": "x", "kind": "exact", "path": [], "expected": {"a": [1]}})
    assert evaluate_run(c, run({"a": [True]})).status == "fail"


def test_nested_path_and_missing():
    c = case({"id": "x", "kind": "exact", "path": ["items", 0, "stock"], "expected": 7})
    assert evaluate_run(c, run({"items": [{"stock": 7}]})).status == "pass"
    assert evaluate_run(c, run({"items": []})).checks[1].reason == "output path missing"


def test_null_is_not_missing():
    c = case({"id": "x", "kind": "exact", "path": ["value"], "expected": None})
    assert evaluate_run(c, run({"value": None})).status == "pass"
    assert evaluate_run(c, run({})).status == "fail"


@pytest.mark.parametrize("value,expected", [(100.4, "pass"), (99.4, "fail"), (100.6, "fail"), (True, "fail"), ("100", "fail")])
def test_numeric_absolute(value, expected):
    c = case({"id": "x", "kind": "numeric", "path": ["value"], "expected": 100, "abs_tol": .5})
    assert evaluate_run(c, run({"value": value})).status == expected


def test_numeric_relative():
    c = case({"id": "x", "kind": "numeric", "path": ["value"], "expected": 100, "rel_tol": .01})
    assert evaluate_run(c, run({"value": 100.5})).status == "pass"
    assert evaluate_run(c, run({"value": 102})).status == "fail"


@pytest.mark.parametrize("calls,expected", [([], "fail"), ([tool("error")], "fail"), ([tool(name="other")], "fail"), ([tool()], "pass")])
def test_required_tool(calls, expected):
    c = case({"id": "x", "kind": "tool_succeeded", "tool": "lookup"})
    assert evaluate_run(c, run({"claim": "lookup succeeded"}, calls)).status == expected


def test_required_count():
    c = case({"id": "x", "kind": "tool_succeeded", "tool": "lookup", "min_calls": 2})
    assert evaluate_run(c, run(calls=[tool(), tool("error", call_id="2")])).status == "fail"
    assert evaluate_run(c, run(calls=[tool(), tool(call_id="2")])).status == "pass"


def test_execution_failed_even_if_answer_correct():
    assert evaluate_run(case(), run(status="failed")).status == "fail"


def test_evaluator_error_not_success(monkeypatch):
    def broken(*args):
        raise RuntimeError("broken verifier")
    monkeypatch.setattr(engine, "_check", broken)
    r = evaluate_run(case(), run())
    assert r.status == "error"
    assert r.checks[1].reason == "evaluator error: RuntimeError"


@pytest.mark.parametrize("patch", [{"kind": "unknown"}, {"path": [-1]}, {"path": [True]}, {"expected": True}, {"abs_tol": -1}, {"rel_tol": float("inf")}, {"tool": "extra"}, {"expected": float("nan")}])
def test_invalid_spec(patch):
    d = {"id": "x", "kind": "numeric", "path": [], "expected": 1, **patch}
    with pytest.raises(ContractError):
        CheckSpec.from_dict(d)


def test_duplicate_checks():
    d = {"id": "x", "kind": "exact", "path": [], "expected": 1}
    with pytest.raises(ContractError):
        Case.from_dict({"case_id": "c", "task": "x", "checks": [d, d]})


def test_reserved_execution_check():
    with pytest.raises(ContractError):
        case({"id": "execution", "kind": "exact", "path": [], "expected": 1})


def test_duplicate_tool_calls():
    with pytest.raises(ContractError):
        run(calls=[tool(), tool()])


def test_invalid_run_output():
    with pytest.raises(ContractError):
        run({"value": float("inf")})


def test_unknown_run_fields():
    with pytest.raises(ContractError):
        Run.from_dict({"run_id": "r", "case_id": "c", "status": "completed", "output": 7, "tool_calls": [], "expected": 7})


def test_invalid_coverage():
    with pytest.raises(ContractError):
        evaluate_batch([case()], [run(case_id="unknown")])


def test_duplicate_runs():
    with pytest.raises(ContractError):
        evaluate_batch([case()], [run(), run()])


def test_mismatched_case():
    with pytest.raises(ContractError):
        evaluate_run(case(), run(case_id="wrong"))


def test_batch_multiple_runs():
    r = evaluate_batch([case()], [run(), run({"value": 8}, run_id="r2")])
    assert r["summary"] == {"total": 2, "pass": 1, "fail": 1, "error": 0, "pass_rate": .5}


def test_demo_results():
    cases = parse_cases(json.loads((ROOT / "examples/cases.json").read_text()))
    runs = parse_runs(json.loads((ROOT / "examples/runs.json").read_text()))
    report = evaluate_batch(cases, runs)
    assert report["summary"] == {"total": 6, "pass": 2, "fail": 4, "error": 0, "pass_rate": 2 / 6}
    assert [r["status"] for r in report["runs"]] == ["pass", "fail", "fail", "pass", "fail", "fail"]


def test_cli_strict_and_report(tmp_path):
    out = tmp_path / "reports" / "report.json"
    args = ["evaluate", "--cases", str(ROOT / "examples/cases.json"), "--runs", str(ROOT / "examples/runs.json"), "--out", str(out)]
    assert main(args) == 0
    assert main(args + ["--strict"]) == 1
    assert json.loads(out.read_text())["summary"]["fail"] == 4


def test_cli_bad_json(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text('{"x":1,"x":2}')
    assert main(["evaluate", "--cases", str(p), "--runs", str(p)]) == 2


def test_cli_no_input_overwrite():
    p = str(ROOT / "examples/cases.json")
    assert main(["evaluate", "--cases", p, "--runs", str(ROOT / "examples/runs.json"), "--out", p]) == 2
