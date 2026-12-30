"""Bounded local-model tool loop. The evaluator never calls the model."""
from __future__ import annotations

import json
from copy import deepcopy
from time import perf_counter_ns
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .contracts import parse_cases, parse_runs
from .demo import inventory, price
from .engine import evaluate_batch
from .runner import capture, snapshot

MODELS = ("qwen3:8b", "qwen3:4b")
MODES = ("clean", "transient-error", "both")
BASE = "http://127.0.0.1:11434"
MAX_TURNS = 5
MAX_CALLS = 6
SYSTEM = (
    "You are a tool-using agent. Call the relevant tool before answering. "
    "When a tool reports ConnectionError, try that same call again once. "
    "Return exactly one JSON object in the requested shape, without Markdown or commentary."
)
# Prompts intentionally exclude reference values. Checks remain separate.
LIVE_CASES = [
    {"case_id": "refund-calculation",
     "task": "A customer returns 3 units of SKU R1. Look up its unit price and calculate the total refund in dollars. Output a JSON object with numeric refund and string currency.",
     "checks": [
         {"id": "amount", "kind": "numeric", "path": ["refund"], "expected": 59.85, "abs_tol": 0.001},
         {"id": "currency", "kind": "exact", "path": ["currency"], "expected": "USD"},
         {"id": "pricing-tool", "kind": "tool_succeeded_with_args", "tool": "pricing.lookup", "expected": {"sku": "R1"}},
     ]},
    {"case_id": "inventory-lookup",
     "task": 'Retrieve the available stock for SKU A123 with the inventory tool. Output a JSON object with an items array of one object containing string sku and integer stock.',
     "checks": [
         {"id": "stock", "kind": "exact", "path": ["items", 0, "stock"], "expected": 7},
         {"id": "sku", "kind": "exact", "path": ["items", 0, "sku"], "expected": "A123"},
         {"id": "inventory-tool", "kind": "tool_succeeded_with_args", "tool": "inventory.get", "expected": {"sku": "A123"}},
     ]},
]
TOOL_MAP = {"pricing_lookup": "pricing.lookup", "inventory_get": "inventory.get"}
TOOLS = [
    {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": {"sku": {"type": "string"}},
                       "required": ["sku"], "additionalProperties": False},
    }} for name, desc in [
        ("pricing_lookup", "Look up the unit price in integer cents and its currency for a SKU."),
        ("inventory_get", "Look up the SKU and its available stock count."),
    ]
]


class ProviderError(RuntimeError):
    """Connection, HTTP, or provider-protocol failure."""


class ProviderTimeout(ProviderError):
    """The local provider did not respond within the configured socket timeout."""


class AgentProtocolError(ValueError):
    """The model did not return a valid tool call or final JSON object."""


class BudgetExceeded(RuntimeError):
    """The agent exhausted its turn or tool-call budget."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _constant(value):
    raise ValueError("nonstandard JSON constant")


def _json_load(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)


class OllamaClient:
    def __init__(self, timeout=90, startup_timeout=240):
        self.timeout = timeout
        self.startup_timeout = startup_timeout
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())

    def _request(self, path, payload=None, timeout=None):
        request = Request(BASE + path, data=None if payload is None else
                          json.dumps(payload, allow_nan=False).encode("utf-8"),
                          headers={"Content-Type": "application/json",
                                   "Accept": "application/json"})
        try:
            with self.opener.open(request, timeout=timeout or self.timeout) as res:
                raw = res.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ProviderError("Ollama response exceeded size limit")
                data = _json_load(raw.decode("utf-8"))
            if not isinstance(data, dict) or "error" in data:
                raise ProviderError("Ollama returned an invalid response")
            return data
        except (OSError, URLError, ValueError) as exc:
            if isinstance(exc, TimeoutError) or (
                isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError)
            ):
                raise ProviderTimeout("Local Ollama request timed out.") from exc
            raise ProviderError("Local Ollama request failed. Check that Ollama is running and the model is installed.") from exc

    def check(self, model):
        if model not in MODELS:
            raise ValueError("unsupported model")
        models = self._request("/api/tags", timeout=5).get("models", [])
        if not isinstance(models, list):
            raise ProviderError("Invalid model list")
        for item in models:
            if (isinstance(item, dict) and item.get("name", item.get("model")) == model
                    and type(item.get("size")) is int and item["size"] > 0
                    and isinstance(item.get("digest"), str) and item["digest"]):
                return {"model": model, "digest": item["digest"], "size": item["size"]}
        raise ProviderError(f"Model {model} is not installed. Run ollama pull {model}.")

    def chat(self, model, messages, tools, seed):
        return self._request("/api/chat", {
            "model": model, "messages": messages, "tools": tools,
            "stream": False, "think": False,
            "options": {"temperature": 0, "seed": seed, "num_ctx": 4096, "num_predict": 512},
        }, timeout=self.startup_timeout if len(messages) == 2 else self.timeout)


def _count(response, key):
    value = response.get(key)
    return value if type(value) is int and value >= 0 else None


def _message(response):
    if not isinstance(response, dict):
        raise ProviderError("Invalid chat response")
    message = response.get("message")
    if response.get("done") is not True or not isinstance(message, dict):
        raise ProviderError("Ollama did not return a completed chat message")
    if message.get("role") != "assistant" or not isinstance(message.get("content", ""), str):
        raise ProviderError("Ollama returned an invalid assistant message")
    calls = message.get("tool_calls", [])
    if not isinstance(calls, list):
        raise AgentProtocolError("invalid tool calls")
    result = {"role": "assistant", "content": message.get("content", "")}
    if calls:
        result["tool_calls"] = snapshot(calls)
    return result, calls


def _run_agent(call, client, model, prompt, seed, turns):
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
    call_count = 0
    for index in range(1, MAX_TURNS + 1):
        start = perf_counter_ns()
        event = {"turn": index, "status": "error"}
        turns.append(event)
        try:
            response = client.chat(model, deepcopy(messages), deepcopy(TOOLS), seed)
            message, requested = _message(response)
            event.update({"status": "ok", "message": message,
                          "prompt_tokens": _count(response, "prompt_eval_count"),
                          "generated_tokens": _count(response, "eval_count"),
                          "done_reason": response.get("done_reason")})
        except Exception as exc:
            event["error_type"] = type(exc).__name__
            event["provider_failure"] = isinstance(exc, ProviderError)
            raise
        finally:
            event["duration_ns"] = perf_counter_ns() - start
        messages.append(message)
        if not requested:
            try:
                output = _json_load(message["content"])
                if not isinstance(output, dict):
                    raise ValueError("expected JSON object")
                return snapshot(output)
            except (ValueError, RecursionError) as exc:
                raise AgentProtocolError("final answer was not a JSON object") from exc
        if call_count + len(requested) > MAX_CALLS:
            raise BudgetExceeded("tool call limit reached")
        for request in requested:
            fn = request.get("function") if isinstance(request, dict) else None
            if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"]:
                raise AgentProtocolError("malformed tool call")
            name = fn["name"]
            args = fn.get("arguments")
            if not isinstance(args, dict):
                raise AgentProtocolError("tool arguments must be an object")
            call_count += 1
            canonical = TOOL_MAP.get(name, "unknown." + name)
            try:
                # All valid attempted calls go through the existing collector.
                result = call(canonical, **args)
            except (KeyError, TypeError, ValueError, ConnectionError) as exc:
                result = {"error": type(exc).__name__}
            messages.append({"role": "tool", "tool_name": name,
                             "content": json.dumps(result, allow_nan=False)})
    raise BudgetExceeded("model turn limit reached")


def _registry(scenario):
    attempts = {}
    def wrap(name, function):
        def tool(sku):
            attempts[name] = attempts.get(name, 0) + 1
            if type(sku) is not str:
                raise ValueError("SKU must be a string")
            if scenario == "transient-error" and attempts[name] == 1:
                raise ConnectionError("simulated temporary outage")
            return function(sku)
        return tool
    return {"pricing.lookup": wrap("pricing.lookup", price),
            "inventory.get": wrap("inventory.get", inventory)}


def _sum_known(events, field):
    values = [event.get(field) for event in events]
    return sum(values) if values and all(type(v) is int for v in values) else None


def execute_live(client, model="qwen3:8b", seed=42, repeats=1, mode="clean"):
    if model not in MODELS or mode not in MODES:
        raise ValueError("unsupported model or mode")
    if type(seed) is not int or not 0 <= seed <= 2**31 - 2 or type(repeats) is not int or not 1 <= repeats <= 3:
        raise ValueError("seed or repetitions outside allowed range")
    identity = client.check(model)
    cases = deepcopy(LIVE_CASES)
    records, traces, trials = [], [], []
    scenarios = ("clean", "transient-error") if mode == "both" else (mode,)
    for repeat in range(1, repeats + 1):
        for scenario in scenarios:
            for case in cases:
                case_id = case["case_id"]
                run_id = f"{case_id}--{scenario}--{repeat}"
                turns = []
                actual_seed = (seed + repeat - 1) % (2**31 - 1)
                def agent(call):
                    return _run_agent(call, client, model, case["task"], actual_seed, turns)
                record, trace = capture(run_id, case_id, agent, _registry(scenario))
                failed_provider = any(t.get("provider_failure", False) for t in turns)
                trace["model"] = {**identity, "provider": "ollama", "seed": actual_seed,
                                  "turns": turns, "provider_failure": failed_provider,
                                  "prompt_tokens": _sum_known(turns, "prompt_tokens"),
                                  "generated_tokens": _sum_known(turns, "generated_tokens")}
                records.append(record)
                traces.append(trace)
                trials.append({"run_id": run_id, "case_id": case_id, "scenario": scenario,
                               "repeat": repeat, "seed": actual_seed,
                               "provider_failure": failed_provider})
    report = evaluate_batch(parse_cases(cases), parse_runs(records), traces)
    observed = {row["run_id"]: row["status"] for row in report["runs"]}
    for trial in trials:
        trial["observed_status"] = observed[trial["run_id"]]
    manifest = {
        "schema_version": "0.1", "kind": "live", "provider": "ollama", **identity,
        "seed": seed, "repeats": repeats, "mode": mode,
        "settings": {"temperature": 0, "num_ctx": 4096, "num_predict": 512,
                     "max_turns": MAX_TURNS, "max_calls": MAX_CALLS, "think": False},
        "cases": cases, "trials": trials,
        "summary": {"provider_failures": sum(t["provider_failure"] for t in trials),
                    "model_turns": sum(len(t["model"]["turns"]) for t in traces),
                    "prompt_tokens": _sum_known([t["model"] for t in traces], "prompt_tokens"),
                    "generated_tokens": _sum_known([t["model"] for t in traces], "generated_tokens")},
    }
    manifest["profile"] = "argument-aware"
    if hasattr(client, 'startup_timeout') and hasattr(client, 'timeout'):
        manifest["settings"].update(first_turn_timeout_s=client.startup_timeout,
                                    later_turn_timeout_s=client.timeout)
    return cases, records, traces, report, manifest
