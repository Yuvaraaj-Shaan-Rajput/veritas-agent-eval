"""Synthetic local scripts. No access to the evaluator's reference checks."""
from .runner import capture


def price(sku):
    return {"cents": {"R1": 1995}[sku], "currency": "USD"}


def inventory(sku):
    return {"sku": sku, "stock": {"A123": 7}[sku]}


def refund(call, units=3):
    quote = call("pricing.lookup", sku="R1")
    return {"refund": units * quote["cents"] / 100, "currency": quote["currency"]}


def skipped(call):
    return {"refund": 59.85, "currency": "USD", "claim": "Pricing lookup succeeded"}


def stock(call):
    return {"items": [call("inventory.get", sku="A123")]}


def fallback(call):
    try:
        return {"items": [call("inventory.get", sku="missing")]}
    except KeyError:
        return {"items": [{"sku": "A123", "stock": 7}]}


def crash(call):
    stock(call)
    raise RuntimeError("simulated failure after lookup")


def execute_demo():
    tools = {"pricing.lookup": price, "inventory.get": inventory}
    scripts = [
        ("refund-correct", "refund-calculation", refund),
        ("refund-wrong-number", "refund-calculation", lambda call: refund(call, 4)),
        ("refund-skipped-tool", "refund-calculation", skipped),
        ("inventory-correct", "inventory-lookup", stock),
        ("inventory-tool-error", "inventory-lookup", fallback),
        ("inventory-execution-failed", "inventory-lookup", crash),
    ]
    pairs = [capture(key, case, agent, tools) for key, case, agent in scripts]
    return [r for r, _ in pairs], [t for _, t in pairs]
