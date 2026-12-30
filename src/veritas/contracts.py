"""Validate the trusted case specification and the separately recorded run."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any


class ContractError(ValueError):
    """Malformed or incompatible input, not a failed agent check."""


def _object(value: Any, required: set[str], optional: set[str], where: str) -> dict:
    if not isinstance(value, dict):
        raise ContractError(f"{where}: expected an object")
    missing = required - value.keys()
    unknown = value.keys() - required - optional
    if missing or unknown:
        raise ContractError(f"{where}: missing={sorted(missing)}, unknown={sorted(unknown)}")
    return value


def _name(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{where}: expected a nonempty string")
    return value


def _list(value: Any, where: str) -> list:
    if not isinstance(value, list):
        raise ContractError(f"{where}: expected an array")
    return value


def finite_number(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _unique(values: list[str], where: str) -> None:
    if len(values) != len(set(values)):
        raise ContractError(f"{where}: duplicate identifier")


def _json_value(value: Any, where: str) -> None:
    if value is None or type(value) in (bool, str, int):
        return
    if type(value) is float and math.isfinite(value):
        return
    if type(value) is list:
        for item in value:
            _json_value(item, where)
        return
    if type(value) is dict and all(isinstance(k, str) for k in value):
        for item in value.values():
            _json_value(item, where)
        return
    raise ContractError(f"{where}: expected a finite JSON value")


@dataclass(frozen=True)
class CheckSpec:
    check_id: str
    kind: str
    path: tuple[str | int, ...] = ()
    expected: Any = None
    abs_tol: float = 0.0
    rel_tol: float = 0.0
    tool: str | None = None
    min_calls: int = 1

    @classmethod
    def from_dict(cls, value: Any) -> CheckSpec:
        d = _object(value, {"id", "kind"}, {"path", "expected", "abs_tol", "rel_tol", "tool", "min_calls"}, "check")
        check_id = _name(d["id"], "check.id")
        kind = d["kind"]
        if kind in ("exact", "numeric"):
            required = {"id", "kind", "path", "expected"}
            _object(d, required, {"abs_tol", "rel_tol"} if kind == "numeric" else set(), check_id)
            path = tuple(_list(d["path"], f"{check_id}.path"))
            if any(not (type(p) is str or (type(p) is int and p >= 0)) for p in path):
                raise ContractError(f"{check_id}: path must contain strings or nonnegative integer indexes")
            _json_value(d["expected"], f"{check_id}.expected")
            if kind == "numeric":
                if not finite_number(d["expected"]):
                    raise ContractError(f"{check_id}: expected must be a finite number (not a boolean)")
                a, r = d.get("abs_tol", 0.0), d.get("rel_tol", 0.0)
                if any(not finite_number(v) or v < 0 for v in (a, r)):
                    raise ContractError(f"{check_id}: tolerances must be finite and nonnegative")
                return cls(check_id, kind, path, d["expected"], a, r)
            return cls(check_id, kind, path, d["expected"])
        if kind in ("tool_succeeded", "tool_succeeded_with_args"):
            strict = kind == "tool_succeeded_with_args"
            required = {"id", "kind", "tool"} | ({"expected"} if strict else set())
            _object(d, required, {"min_calls"}, check_id)
            if strict:
                if not isinstance(d["expected"], dict):
                    raise ContractError(f"{check_id}: expected arguments must be an object")
                _json_value(d["expected"], f"{check_id}.expected")
            tool = _name(d["tool"], f"{check_id}.tool")
            n = d.get("min_calls", 1)
            if type(n) is not int or n < 1:
                raise ContractError(f"{check_id}: min_calls must be a positive integer")
            return cls(check_id, kind, expected=d.get("expected"), tool=tool, min_calls=n)
        raise ContractError(f"{check_id}: unsupported check kind {kind!r}")


@dataclass(frozen=True)
class Case:
    case_id: str
    task: str
    checks: tuple[CheckSpec, ...]

    @classmethod
    def from_dict(cls, value: Any) -> Case:
        d = _object(value, {"case_id", "task", "checks"}, set(), "case")
        checks = tuple(CheckSpec.from_dict(x) for x in _list(d["checks"], "case.checks"))
        if not checks:
            raise ContractError("case.checks must not be empty")
        _unique([c.check_id for c in checks], "case.checks")
        if any(c.check_id == "execution" for c in checks):
            raise ContractError("check ID 'execution' is reserved")
        return cls(_name(d["case_id"], "case.case_id"), _name(d["task"], "case.task"), checks)


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    status: str

    @classmethod
    def from_dict(cls, value: Any) -> ToolCall:
        d = _object(value, {"call_id", "name", "status"}, set(), "tool_call")
        if d["status"] not in ("ok", "error"):
            raise ContractError("tool_call.status must be ok or error")
        return cls(_name(d["call_id"], "tool_call.call_id"), _name(d["name"], "tool_call.name"), d["status"])


@dataclass(frozen=True)
class Run:
    run_id: str
    case_id: str
    status: str
    output: Any
    tool_calls: tuple[ToolCall, ...]

    @classmethod
    def from_dict(cls, value: Any) -> Run:
        d = _object(value, {"run_id", "case_id", "status", "output", "tool_calls"}, set(), "run")
        if d["status"] not in ("completed", "failed"):
            raise ContractError("run.status must be completed or failed")
        _json_value(d["output"], "run.output")
        calls = tuple(ToolCall.from_dict(x) for x in _list(d["tool_calls"], "run.tool_calls"))
        _unique([x.call_id for x in calls], "run.tool_calls")
        return cls(_name(d["run_id"], "run.run_id"), _name(d["case_id"], "run.case_id"), d["status"], d["output"], calls)


def parse_cases(value: Any) -> tuple[Case, ...]:
    cases = tuple(Case.from_dict(x) for x in _list(value, "cases"))
    if not cases:
        raise ContractError("cases must not be empty")
    _unique([c.case_id for c in cases], "cases")
    return cases


def parse_runs(value: Any) -> tuple[Run, ...]:
    runs = tuple(Run.from_dict(x) for x in _list(value, "runs"))
    if not runs:
        raise ContractError("runs must not be empty")
    _unique([r.run_id for r in runs], "runs")
    return runs
