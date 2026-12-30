import json
from pathlib import Path

import pytest

from veritas.cli import main
from veritas.experiments import run_experiment, summarize_trials
from veritas.contracts import parse_cases, parse_runs
from veritas.engine import evaluate_batch

CASE_FILE = Path(__file__).resolve().parents[1] / "examples/cases.json"
CASES = json.loads(CASE_FILE.read_text())


def test_default_experiment():
    runs, traces, report, experiment = run_experiment(CASES)
    assert report["summary"] == {
        "total": 48, "pass": 18, "fail": 30, "error": 0, "pass_rate": 18 / 48
    }
    summary = experiment["summary"]
    assert (summary["true_positive"], summary["false_negative"],
            summary["true_negative"], summary["false_positive"]) == (30, 6, 12, 0)
    assert summary["violation_detection_rate"] == 30 / 36
    assert summary["verdict_agreement"] == 42 / 48
    assert report == evaluate_batch(parse_cases(CASES), parse_runs(runs))
    assert len({r["run_id"] for r in runs}) == 48
    for run, trace, trial in zip(runs, traces, experiment["trials"]):
        assert run["run_id"] == trace["run_id"] == trial["run_id"]
        assert run["tool_calls"] == [
            {k: c[k] for k in ("call_id", "name", "status")} for c in trace["calls"]
        ]
        if trial["scenario"] == "transient-recovery":
            assert [c["status"] for c in trace["calls"]] == ["error", "ok"]
            assert trial["observed_status"] == "pass"
        if trial["scenario"] == "wrong-argument":
            assert trace["calls"][0]["arguments"] == {"sku": "WRONG"}
            assert trial["expected_status"] == "fail"
            assert trial["observed_status"] == "pass"
        if trial["scenario"] == "skipped-tool":
            assert trace["calls"] == []
        if trial["scenario"] == "corrupt-response":
            assert trace["calls"][0]["status"] == "ok"
            assert trial["observed_status"] == "fail"


def test_reproducibility():
    first = run_experiment(CASES, seed=17, repeats=2)
    second = run_experiment(CASES, seed=17, repeats=2)
    assert first[0] == second[0]
    assert first[2:] == second[2:]
    assert first[0] != run_experiment(CASES, seed=18, repeats=2)[0]


@pytest.mark.parametrize("repeats", [0, -1, True, 1.5])
def test_invalid_repeats(repeats):
    with pytest.raises(ValueError):
        run_experiment(CASES, repeats=repeats)


def test_evaluator_error_remains_separate():
    summary = summarize_trials([
        {"scenario": "wrong-output", "expected_status": "fail", "observed_status": "error"}
    ])
    assert summary["evaluation_error"] == 1
    assert summary["true_positive"] == summary["false_negative"] == 0
    assert summary["violation_detection_rate"] == 0
    assert summary["false_rejection_rate"] is None


def test_cli(tmp_path):
    folder = tmp_path / "result"
    args = ["experiment", "--cases", str(CASE_FILE), "--out-dir", str(folder), "--repeats", "1"]
    assert main(args) == 0
    assert {p.name for p in folder.iterdir()} == {
        "runs.json", "traces.json", "report.json", "experiment.json"
    }
    assert json.loads((folder / "experiment.json").read_text())["summary"]["total"] == 16
    assert main(args) == 2
