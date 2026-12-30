# Veritas | Agent evaluation engine

Version 0.1.0 · first milestone. A deterministic, model-independent evaluation core for recorded AI agent executions. No live model, backend service or database is implemented yet.

## Problem

A plausible answer or a self-reported successful tool call does not establish task completion. Veritas evaluates recorded executions against **separately supplied trusted case specifications**. The initial checks cover exact JSON values, numeric tolerances and required successful recorded tool calls. An execution marked failed cannot pass, even when its output matches the reference.

## Run locally (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m veritas.cli evaluate --cases examples/cases.json --runs examples/runs.json --out outputs/report.json
```

Linux/macOS: create a virtual environment with `python3 -m venv .venv` and use `.venv/bin/python` for the remaining commands. The runtime uses only the Python standard library. The package also installs the `veritas` console entry point.

## Initial synthetic evaluation

The six hand-authored executions exercise two fictional tasks (refund calculation and inventory lookup). Four deliberately faulty runs are expected to fail. The 2/6 pass rate describes this constructed fixture, **not model accuracy or a measured fault detection rate on real agents**.

| Recorded execution | Expected outcome |
|---|---|
| Correct refund | Pass |
| Incorrect refund amount | Fail |
| Correct refund with missing tool call | Fail |
| Correct inventory record | Pass |
| Inventory result with tool error | Fail |
| Correct inventory output but failed execution | Fail |

`outputs/report.json` contains a run-level verdict, per-check verdict and explanation, and aggregate pass/fail/error counts. The default CLI exits 0 when evaluation completes, even for failed agent runs. Add `--strict` to exit 1 when any run fails or errors (useful for a quality gate). Malformed inputs or I/O failures exit 2.

## Engineering decisions

- Keep case specifications outside observed run records; reject unexpected fields and duplicate IDs. This is a contract boundary, not yet an authenticated trust boundary.
- All checks must pass; an evaluator error is distinct from a failed check and cannot produce a successful run.
- Missing output paths fail, including when the expected value is null. JSON booleans and numbers are distinct.
- Numeric checks use Python `math.isclose` with explicit tolerances. They are for approximate comparisons, not exact accounting arithmetic. Use integer minor units and exact checks for production currency comparisons.
- Require at least one run for every supplied case; reject unknown case IDs. Multiple runs per case are supported.
- Emit deterministic reports for fixed input order; do not introduce timestamps or external model calls in the evaluator.
- Validate inputs through `parse_cases` / `parse_runs` or the CLI. The dataclasses are internal typed representations, not a substitute for validation.

See [contract details](docs/contracts.md) for schemas and the threat model. The tool-call records are supplied fixtures, not authenticated telemetry. A forged trace could defeat these checks; collector-owned execution events and transport validation are planned. Semantic judgments, policy checks, cost tracking, fault injection, persistence, API, UI, CI and live-agent benchmarks are not implemented in v0.1.

## Milestones

1. Deterministic evaluation core and contracts (this version).
2. Collector-owned execution traces and telemetry.
3. Reproducible fault injection and experimental runner.
4. FastAPI and PostgreSQL persistence.
5. Interactive dashboard and live agent adapters.
6. Benchmarks, CI, packaging, deployment and documentation.

This starter was AI-assisted. Review and extend the code before representing it as your own independently engineered work. No existing coursework repository is modified or imported.
