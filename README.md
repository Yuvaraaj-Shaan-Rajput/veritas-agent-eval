# Veritas — AI agent reliability evaluation

**A local-first evaluation workspace for tool-using AI agents.** Capture execution evidence, enforce independent task contracts, inject controlled failures, and compare model configurations without relying on an LLM judge.

Python · FastAPI · PostgreSQL / SQLite · Ollama · pytest

[![Tests](https://github.com/Yuvaraaj-Shaan-Rajput/veritas-agent-eval/actions/workflows/ci.yml/badge.svg)](https://github.com/Yuvaraaj-Shaan-Rajput/veritas-agent-eval/actions/workflows/ci.yml)

## Evaluation dashboard

![Veritas agent evaluation dashboard](veritas-dashboard.png)

## Measured results

### Synthetic fault detection

48 scripted trials: two fictional tasks × eight scenarios × three repeats. Both evaluators scored the same captured executions.

| Metric | Legacy evaluator | Argument-aware evaluator |
|---|---:|---:|
| Violations detected | 30/36 (83.3%) | 36/36 (100%) |
| Missed violations | 6 | 0 |
| Valid executions accepted | 12/12 | 12/12 |
| Verdict agreement | 87.5% | 100% |

The new evaluator detects successful calls made with wrong tool arguments, even when the returned data and final answer happen to be correct.

### Live local model study

12 executions per configuration: two tasks, clean and transient-error scenarios, three seeds.

| Model | Per-turn budget | Parsing | Passed |
|---|---:|---|---:|
| Qwen3 8B | 512 | Strict JSON | 12/12 |
| Qwen3 4B | 512 | Strict JSON | 0/12 |
| Qwen3 4B | 2048 | Strict JSON | 0/12 |
| Qwen3 4B | 2048 | Think-suffix | 12/12 |

Increasing the 4B generation budget eliminated observed truncation but did not resolve invalid final-response format. The explicit, opt-in normalization policy then accepted 12/12 tasks while preserving output and tool-argument checks. This is an integration and response-contract result on a narrow controlled benchmark, not a general model ranking.

[Benchmark methodology and limitations](docs/benchmark.md) · [Measured aggregate data](benchmarks/observed-results.json)

## Architecture

```mermaid
flowchart LR
    A[Case specifications] --> E[Deterministic evaluator]
    B[Scripted agent or local Ollama] --> C[Bounded runner]
    C --> D[Tool collector and trace]
    D --> E
    E --> F[FastAPI and storage]
    D --> F
    F --> G[Dashboard and JSON manifest]
```

- Exact JSON and numerical tolerance checks, required successful tool calls and recorded argument checks.
- Fault-injection scenarios with independently assigned ground-truth labels.
- Bounded native Ollama tool loop with provider-failure telemetry, configurable token budgets and explicit parsing profiles.
- Transactional persistence with run-level check details, raw provider responses, timing and batch history.
- Interactive dashboard with filtering, trace inspection, comparable batches and manifest export.
- 121 automated tests verified locally with PostgreSQL 16, with passing GitHub Actions workflows across Windows, Ubuntu and PostgreSQL.

## Quick start

Python 3.12 recommended. The synthetic benchmark needs no Ollama installation.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m veritas.cli experiment --seed 42 --repeats 3
.\.venv\Scripts\python.exe -m uvicorn veritas.api:app --host 127.0.0.1 --port 8000
```

On Linux/macOS use `python3 -m venv .venv` and `.venv/bin/python`. Open http://127.0.0.1:8000. SQLite is used by default. See the [developer guide](docs/developer-guide.md) for PostgreSQL, Docker Compose, execution replay and the API.

For live inference, install and launch Ollama on the same machine and download `qwen3:8b` or `qwen3:4b`. For example:

```powershell
ollama pull qwen3:4b
.\.venv\Scripts\python.exe -m veritas.cli live --model qwen3:4b --mode both --seed 42 --repeats 3 --num-predict 2048 --parsing think-suffix
```

To compare strictly, use `--parsing strict`. If dashboard settings and exported manifests disagree, refresh the browser and use the CLI or explicit POST /v1/live configuration; treat the recorded settings as authoritative.

## Repository structure

```text
src/veritas/     evaluator, collector, live adapter, API, storage, dashboard
tests/           contract, runner, experiments, API and adapter tests
examples/        synthetic case definitions and recorded runs
benchmarks/      aggregate measured results
docs/            contracts, architecture, setup, benchmark notes
.github/         CI workflow
```

## Scope and limitations

Veritas is a local development prototype, not a hosted production service. There is no authentication or isolation from hostile local code, and imported traces are not cryptographically authenticated. Tool data and raw responses are stored in plaintext. Use synthetic data, keep the API bound to loopback, and do not expose it directly to the internet. Live model performance is hardware- and provider-dependent.

## Version history

The v0.1.0–v0.8.0 tags are imports of the original archived source snapshots. The Git timestamps reflect the import, not the actual dates of development. This publication commit adds measured benchmark documentation without changing the tested v0.8 code. See [archive checksums and provenance](docs/snapshot-history.json).
