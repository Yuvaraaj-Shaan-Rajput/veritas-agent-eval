"""Synchronous instrumentation for trusted local Python agents."""
from copy import deepcopy
from time import perf_counter_ns
from typing import Callable, Mapping

from .contracts import _json_value, _name, parse_runs


def snapshot(value):
    _json_value(value, "capture")
    return deepcopy(value)


def capture(run_id: str, case_id: str, agent: Callable, tools: Mapping[str, Callable]):
    """Run agent(call) and derive the evaluator input from observed invocations."""
    _name(run_id, "run_id")
    _name(case_id, "case_id")
    registry = dict(tools)
    events = []
    active = True

    def call(name, /, **kwargs):
        if not active:
            raise RuntimeError("run closed")
        _name(name, "tool")
        start = perf_counter_ns()
        event = dict(call_id=str(len(events) + 1), name=name, status="error")
        events.append(event)
        try:
            event["arguments"] = snapshot(kwargs)
            result = registry[name](**kwargs)
            event["result"] = snapshot(result)
            event["status"] = "ok"
            return result
        except Exception as exc:
            event["error_type"] = type(exc).__name__
            raise
        finally:
            event["duration_ns"] = perf_counter_ns() - start

    trace = dict(run_id=run_id, case_id=case_id, calls=events)
    start = perf_counter_ns()
    try:
        output = snapshot(agent(call))
        status = "completed"
    except Exception as exc:
        trace["error_type"] = type(exc).__name__
        output, status = None, "failed"
    finally:
        active = False
        trace["duration_ns"] = perf_counter_ns() - start
    calls = [{k: e[k] for k in ("call_id", "name", "status")} for e in events]
    run = dict(run_id=run_id, case_id=case_id, status=status, output=output, tool_calls=calls)
    parse_runs([run])
    return run, trace
