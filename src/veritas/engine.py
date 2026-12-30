"""Deterministic checks. The run cannot supply or override its own expected values."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Iterable

from .contracts import Case, CheckSpec, ContractError, Run, finite_number


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    status: str
    reason: str


@dataclass(frozen=True)
class RunResult:
    run_id: str
    case_id: str
    status: str
    checks: tuple[CheckResult, ...]


def _get(value: Any, path: tuple[str | int, ...]) -> tuple[bool, Any]:
    for part in path:
        if isinstance(part, str) and isinstance(value, dict) and part in value:
            value = value[part]
        elif type(part) is int and isinstance(value, list) and 0 <= part < len(value):
            value = value[part]
        else:
            return False, None
    return True, value


def _exact(a: Any, b: Any) -> bool:
    # JSON booleans are distinct from numbers; arrays are order-sensitive.
    if type(a) in (int, float) and type(b) in (int, float):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_exact(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_exact(x, y) for x, y in zip(a, b))
    return a == b


def _check(spec: CheckSpec, run: Run) -> CheckResult:
    def result(ok: bool, reason: str) -> CheckResult:
        return CheckResult(spec.check_id, "pass" if ok else "fail", reason)

    if spec.kind == "tool_succeeded":
        n = sum(c.name == spec.tool and c.status == "ok" for c in run.tool_calls)
        return result(n >= spec.min_calls, f"{n} successful recorded calls; required {spec.min_calls}")
    if spec.kind not in ("exact", "numeric"):
        raise ValueError("unsupported check")
    found, actual = _get(run.output, spec.path)
    if not found:
        return result(False, "output path missing")
    if spec.kind == "exact":
        ok = _exact(actual, spec.expected)
        return result(ok, "exact match" if ok else "exact mismatch")
    if not finite_number(actual):
        return result(False, "observed value is not a finite number")
    ok = math.isclose(actual, spec.expected, abs_tol=spec.abs_tol, rel_tol=spec.rel_tol)
    return result(ok, "within numeric tolerance" if ok else "outside numeric tolerance")


def evaluate_run(case: Case, run: Run) -> RunResult:
    if case.case_id != run.case_id:
        raise ContractError("run.case_id does not match case.case_id")
    checks = [CheckResult("execution", "pass" if run.status == "completed" else "fail", f"recorded execution status: {run.status}")]
    for spec in case.checks:
        try:
            checks.append(_check(spec, run))
        except Exception as exc:
            # A broken verifier must never be counted as a successful run.
            checks.append(CheckResult(spec.check_id, "error", f"evaluator error: {type(exc).__name__}"))
    states = {c.status for c in checks}
    status = "error" if "error" in states else "fail" if "fail" in states else "pass"
    return RunResult(run.run_id, case.case_id, status, tuple(checks))


def evaluate_batch(cases: Iterable[Case], runs: Iterable[Run]) -> dict:
    cases, runs = tuple(cases), tuple(runs)
    lookup = {c.case_id: c for c in cases}
    if not cases or not runs or len(lookup) != len(cases) or len({r.run_id for r in runs}) != len(runs):
        raise ContractError("batch requires nonempty unique cases and runs")
    observed_ids = {r.case_id for r in runs}
    if observed_ids != lookup.keys():
        raise ContractError(f"case coverage mismatch: missing={sorted(lookup.keys() - observed_ids)}, unknown={sorted(observed_ids - lookup.keys())}")
    results = [evaluate_run(lookup[r.case_id], r) for r in runs]
    counts = {s: sum(r.status == s for r in results) for s in ("pass", "fail", "error")}
    return {"schema_version": "0.1", "summary": {"total": len(results), **counts, "pass_rate": counts["pass"] / len(results)}, "runs": [asdict(r) for r in results]}
