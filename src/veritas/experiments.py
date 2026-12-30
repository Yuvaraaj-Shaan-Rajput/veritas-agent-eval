"""Repeatable, synthetic fault experiments for the two local demo tasks."""
from collections import Counter
from copy import deepcopy
from random import Random

from .contracts import parse_cases, parse_runs
from .demo import price, inventory
from .engine import evaluate_batch
from .runner import capture

# Ground truth includes a domain rule: the required SKU must actually be requested.
# Legacy checks miss wrong arguments; strict checks examine collector evidence.
SCENARIOS = {
    "clean": "pass",
    "wrong-output": "fail",
    "skipped-tool": "fail",
    "corrupt-response": "fail",
    "persistent-error": "fail",
    "transient-recovery": "pass",
    "agent-crash": "fail",
    "wrong-argument": "fail",
}
TASKS = {
    "refund-calculation": ("pricing.lookup", "R1", price),
    "inventory-lookup": ("inventory.get", "A123", inventory),
}


def _execute(case_id, scenario, delta, run_id):
    name, correct_sku, underlying = TASKS[case_id]
    attempts = 0

    def tool(sku):
        nonlocal attempts
        attempts += 1
        if scenario == "persistent-error" or (
            scenario == "transient-recovery" and attempts == 1
        ):
            raise ConnectionError("synthetic tool outage")
        # Simulate a faulty provider returning a cached result for a wrong SKU.
        result = underlying(correct_sku if scenario == "wrong-argument" else sku)
        if scenario == "corrupt-response":
            key = "cents" if case_id == "refund-calculation" else "stock"
            result[key] += delta
        return result

    def agent(call):
        if scenario == "skipped-tool":
            # Synthetic preexisting cache; no tool is invoked on this branch.
            result = ({"cents": 1995, "currency": "USD"} if case_id == "refund-calculation"
                      else {"sku": "A123", "stock": 7})
        else:
            sku = "WRONG" if scenario == "wrong-argument" else correct_sku
            try:
                result = call(name, sku=sku)
            except ConnectionError:
                if scenario != "transient-recovery":
                    raise
                result = call(name, sku=sku)
        if scenario == "agent-crash":
            raise RuntimeError("synthetic execution failure")
        if case_id == "refund-calculation":
            units = 3 + delta if scenario == "wrong-output" else 3
            return {"refund": units * result["cents"] / 100, "currency": result["currency"]}
        if scenario == "wrong-output":
            result = {**result, "stock": result["stock"] + delta}
        return {"items": [result]}

    return capture(run_id, case_id, agent, {name: tool})


def _rate(numerator, denominator):
    return numerator / denominator if denominator else None


def summarize_trials(trials):
    counts = Counter()
    groups = {scenario: Counter() for scenario in SCENARIOS}
    for trial in trials:
        expected, observed = trial["expected_status"], trial["observed_status"]
        if observed == "error":
            category = "evaluation_error"
        elif expected == "fail":
            category = "true_positive" if observed == "fail" else "false_negative"
        else:
            category = "true_negative" if observed == "pass" else "false_positive"
        counts[category] += 1
        group = groups[trial["scenario"]]
        group["total"] += 1
        group[observed] += 1
        group[category] += 1
    tp, fn, tn, fp = (counts[k] for k in
        ("true_positive", "false_negative", "true_negative", "false_positive"))
    total = len(trials)
    return {
        "total": total, "true_positive": tp, "false_negative": fn,
        "true_negative": tn, "false_positive": fp,
        "evaluation_error": counts["evaluation_error"],
        "violation_detection_rate": _rate(tp, sum(t["expected_status"] == "fail" for t in trials)),
        "false_rejection_rate": _rate(fp, sum(t["expected_status"] == "pass" for t in trials)),
        "verdict_agreement": _rate(tp + tn, total),
        "by_scenario": {key: dict(value) for key, value in groups.items()},
    }


def strict_cases(cases):
    """Upgrade the required successful tool check for the two built-in tasks."""
    upgraded = deepcopy(cases)
    for case in upgraded:
        tool, sku, _ = TASKS[case["case_id"]]
        for check in case["checks"]:
            if check["kind"] == "tool_succeeded" and check["tool"] == tool:
                check.update(kind="tool_succeeded_with_args", expected={"sku": sku})
    return upgraded


def run_experiment(cases, seed=42, repeats=3):
    if type(seed) is not int or type(repeats) is not int or repeats <= 0:
        raise ValueError("seed must be an integer and repeats must be a positive integer")
    case_definitions = cases
    cases = parse_cases(cases)
    if {case.case_id for case in cases} != TASKS.keys():
        raise ValueError("experiment expects the two demo case IDs")
    rng = Random(seed)
    plan = []
    for repeat in range(1, repeats + 1):
        for case_id in TASKS:
            for scenario, expected in SCENARIOS.items():
                delta = rng.randint(1, 9) if scenario in ("wrong-output", "corrupt-response") else 0
                plan.append({
                    "run_id": f"{case_id}--{scenario}--{repeat}",
                    "case_id": case_id, "scenario": scenario, "repeat": repeat,
                    "delta": delta, "expected_status": expected,
                })
    rng.shuffle(plan)
    runs, traces = [], []
    for trial in plan:
        run, trace = _execute(trial["case_id"], trial["scenario"], trial["delta"], trial["run_id"])
        runs.append(run)
        traces.append(trace)
    report = evaluate_batch(cases, parse_runs(runs), traces)
    observed = {r["run_id"]: r["status"] for r in report["runs"]}
    trials = [{**trial, "observed_status": observed[trial["run_id"]]} for trial in plan]
    experiment = {
        "schema_version": "0.1", "seed": seed, "repeats": repeats,
        "ground_truth": "Synthetic scenario labels, including a required correct SKU argument",
        "cases": case_definitions,
        "summary": summarize_trials(trials), "trials": trials,
    }
    # Compare both profiles on exactly the same captured runs; no rerun or resampling.
    if any(c.kind == "tool_succeeded_with_args" for case in cases for c in case.checks):
        baseline = deepcopy(case_definitions)
        for case in baseline:
            for check in case["checks"]:
                if check["kind"] == "tool_succeeded_with_args":
                    check["kind"] = "tool_succeeded"
                    check.pop("expected")
        baseline_report = evaluate_batch(parse_cases(baseline), parse_runs(runs))
        baseline_observed = {r["run_id"]: r["status"] for r in baseline_report["runs"]}
        baseline_trials = [{**trial, "observed_status": baseline_observed[trial["run_id"]]}
                           for trial in trials]
        experiment["baseline"] = {"cases": baseline, "summary": summarize_trials(baseline_trials),
                                  "trials": baseline_trials}
        experiment["profile"] = "argument-aware"
    else:
        experiment["profile"] = "legacy"
    return runs, traces, report, experiment
