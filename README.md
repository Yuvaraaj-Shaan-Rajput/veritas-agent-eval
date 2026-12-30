# Veritas | Agent evaluation engine

Version 0.8.0 · local LLM agent evaluation. A deterministic, model-independent evaluation core for recorded AI agent executions. Includes a local FastAPI service with PostgreSQL and SQLite support. Live local Ollama model integration is available.

## Problem

A plausible answer or a self-reported successful tool call does not establish task completion. Veritas evaluates recorded executions against **separately supplied trusted case specifications**. Checks cover exact JSON values, numeric tolerances, required successful recorded tool calls and exact tool-argument evidence. An execution marked failed cannot pass, even when its output matches the reference.

## Run locally (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m veritas.cli run-demo
.\.venv\Scripts\python.exe -m veritas.cli evaluate --cases examples/cases.json --runs examples/runs.json --out outputs/report.json
```

Linux/macOS: create a virtual environment with `python3 -m venv .venv` and use `.venv/bin/python` for the remaining commands. The CLI core uses only the Python standard library. The API extra installs the service and database drivers. The package also installs the `veritas` console entry point.

## Inspect a captured run

Run `run-demo` from the project root. Each invocation creates a fresh directory under outputs. Use `--out-dir outputs/demo` for a fixed path that must be new. The command runs six Python scripts against two in-memory tools. It never reads examples/runs.json. The separate evaluate command above scores the original hand-written fixtures.

Open traces.json in the new directory and find inventory-tool-error. Its lookup raises KeyError. The script recovers with a correct cached answer, so runs.json shows a completed execution. In report.json the stock and SKU checks pass, but the required tool check fails. The final script crashes after a successful lookup, leaving a null output and a preserved call record. Both batches yield two passes and four failures.

To replay the captured batch, pass its runs.json to evaluate with the same cases file. For argument-aware cases also pass --traces <path-to-traces.json>. Only traces.json contains variable timing data.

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

## Fault-injection experiment

```powershell
.\.venv\Scripts\python.exe -m veritas.cli experiment --seed 42 --repeats 3 --out-dir outputs/experiment
```

Use a fresh output directory each time, or omit --out-dir for a unique directory.
The experiment crosses both fictional tasks with eight scenarios, repeating each combination three times. The seed controls trial order and the magnitude of numerical corruption. Ground truth is defined by the experiment before execution, including a domain rule that the requested SKU must be R1 for pricing and A123 for inventory. The default experiment uses examples/cases-strict.json. For the original benchmark explicitly use --cases examples/cases.json. Changing checks through --cases tests an alternate evaluator specification against the same scenario labels.

| Scenario | Injection | Desired verdict | v0.3 verdict |
|---|---|---|---|
| clean | None | Pass | Pass |
| wrong-output | Alter output quantity | Fail | Fail |
| skipped-tool | Use cached answer without a tool | Fail | Fail |
| corrupt-response | Change the tool's returned number | Fail | Fail |
| persistent-error | Tool raises ConnectionError | Fail | Fail |
| transient-recovery | First call fails, retry succeeds | Pass | Pass |
| agent-crash | Exception after lookup | Fail | Fail |
| wrong-argument | Wrong SKU, provider returns correct cached result | Fail | Pass |

Legacy result (v0.3–v0.6): 48 runs, 18 evaluator passes, 30 failures, no evaluator errors. Ground truth calls for 36 rejections and 12 acceptances. Of the 36 violations, 30 are rejected (83.33% detection), six escape detection. All 12 valid runs are accepted. Overall verdict agreement is 42/48 (87.5%). A positive classification means a detected violation. Evaluation errors are counted separately and do not count as correct classifications. Rates use all relevant labeled runs as denominators.

The six legacy false negatives exposed a limitation: the legacy evaluator counted successful calls by name but could not check SKU arguments. The v0.7 default requires a successful call with the exact correct SKU using collector arguments. It scores the same runs twice, recording the legacy comparison in the manifest under baseline.

| Metric (seed 42, 3 repeats) | Legacy | Argument-aware |
|---|---:|---:|
| Detected violations | 30/36 | 36/36 |
| Missed violations | 6 | 0 |
| False rejections | 0 | 0 |
| Verdict agreement | 87.5% | 100% |

The argument-aware acceptance criterion requires at least one successful correctly parameterized call; it does not forbid additional incorrect calls or prove the tool returned authentic data. Missing/inconsistent argument evidence yields an evaluator error, not a pass. Imported traces are caller-supplied, not authenticated. These constructed repeated trials measure behavior on this specific fixture, not general model reliability. The runs are scripted Python, not LLM calls.

Artifacts:
- runs.json: compact evaluations inputs.
- traces.json: tool observations, including retry events and durations.
- report.json: existing deterministic per-check report.
- experiment.json: seed, case definitions, trial configuration, expected and observed verdicts, confusion counts and per-scenario results.

Re-running with the same case definitions, seed, repeats and Python implementation reproduces the trial order, perturbations, runs and report. Durations are measured anew. The experiment command exits 0 on successful completion even when faults are detected or missed.

## Dashboard walkthrough

1. Launch a new experiment using seed 42 and three repeats. The default fixture returns 48 executions.
2. Inspect the scenario coverage bars. Click the wrong-argument bar to filter to the six newly detected violations.
3. Open a run. Its trace shows the incorrectly requested SKU and the tool's returned data, while the new argument check fails. The metric card reports the legacy detection rate for comparison.
4. Clear filters, select failed verdicts, page through results, and export the manifest as JSON.
5. Reload the page or restart the server with the same connection string. Stored batch history remains available.

Imported batches and six-script demos have no independent scenario labels, so their benchmark-only classification filters and scenario panel are hidden. See [dashboard details](docs/dashboard.md) for an optional browser smoke check. Imported records may include external traces, but those observations are not authenticated. Existing v0.4 data remains usable; no schema change is required.

## Local LLM agent evaluation

Install and launch Ollama on your laptop, then run `ollama pull qwen3:8b`. Start the Veritas server with your existing PostgreSQL URL. Open the dashboard and use the Live agent form. For the first run choose Qwen3 8B, clean, one repeat. This runs two genuine model-driven tasks. The output will vary with the model; a provider failure is recorded separately from task accuracy. No cloud API key is required. See [live evaluation details](docs/live.md).

## v0.8 configuration benchmark

The dashboard offers 512, 1024 and 2048 generation tokens per model turn; strict JSON remains the default. An opt-in `think-suffix` parsing policy accepts only a complete JSON object after exactly one explicit closing think marker. It does not search arbitrary prose for JSON, auto-retry, or alter tool verification. It changes the output contract, so label these runs separately from strict runs. A provider stop reason of "length" is classified as truncation and rejected before executing tools or accepting output.

The live manifest includes per-trial terminal failure categories, normalized output flags, elapsed execution time, median and total execution time, and the selected configuration. Raw provider responses are retained alongside parsed messages for diagnostics. The comparison table displays up to 25 recent live batches matching the selected task definitions, seed, repeats and scenario mode. Historical manifests without latency or classified failures display unknown values rather than fabricated metrics. No existing verdict is modified.

Start with a strict 2048-token run for the same 4B model configuration as the documented 512-token baseline. Then change only parsing policy at 2048 tokens if needed. See [benchmark notes](docs/benchmark.md) for the earlier measured results and limitations.

## Local API and database

Install the API and development extras as above, then start the server.

```powershell
.\.venv\Scripts\python.exe -m uvicorn veritas.api:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ to use the dashboard. Select a saved experiment or launch a new one. Click a scenario bar to filter classifications, inspect individual outputs and tool call arguments, and export the experiment manifest. The dashboard uses same-origin API requests and is served directly by FastAPI. It does not need Node, a separate frontend server, or an API key.

By default, this stores runs in a SQLite file named veritas.db in the working directory. Visit http://127.0.0.1:8000/docs for interactive OpenAPI documentation.

In a second PowerShell window at the same project root:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
$batch = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/experiments -ContentType "application/json" -Body '{"seed":42,"repeats":3}'
$batch.summary
$batch.experiment.summary
$batch.batch_id
Invoke-RestMethod "http://127.0.0.1:8000/v1/batches/$($batch.batch_id)/runs?status=fail"
```

Stop the service with Ctrl+C and restart it using the same directory and database URL. Retrieve the saved batch by its ID, or list batches through the API. The earlier experiment is still present.

### PostgreSQL

If Docker with Compose is installed and running, start the included development database.

```powershell
docker compose up -d --wait
$env:VERITAS_DATABASE_URL = "postgresql+psycopg://veritas:veritas_local_dev@127.0.0.1:5433/veritas"
$env:VERITAS_TEST_POSTGRES_URL = $env:VERITAS_DATABASE_URL
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn veritas.api:app --host 127.0.0.1 --port 8000
```

Run these commands after stopping the SQLite server. If upgrading from v0.4 and its PostgreSQL container is already running, reuse that container and database URL. Do not start a second Compose project on the same port. To start the previous container, run Docker Compose from the v0.4 directory, then return to the v0.8 directory to run Python. Compose binds the database to loopback port 5433 and uses a named volume. The example password is for local development only. Provide a custom URL with your own database credentials if you already have PostgreSQL. The integration test inserts a new small experiment and leaves it available for inspection. Stop the database with `docker compose stop`, which preserves the data. SQLite and PostgreSQL maintain separate databases.

Verified: 120 tests pass without PostgreSQL and one integration test is skipped; 121 tests pass with a UTF-8 PostgreSQL 16 test database. The test suite uses scripted model responses, not real Ollama inference.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health | Check application and database connectivity |
| POST | /v1/demo | Run and save six local scripted agents |
| POST | /v1/experiments | Execute and persist a seeded experiment |
| POST | /v1/live | Run a local Ollama tool-using agent and persist its traces |
| POST | /v1/evaluations | Evaluate supplied cases and run records |
| GET | /v1/live-comparisons | List recent live manifests and summaries |
| GET | /v1/batches | Page through stored batches |
| GET | /v1/batches/{batch_id} | Retrieve case definitions, summary and experiment manifest |
| GET | /v1/batches/{batch_id}/runs | Page and filter run summaries by status |
| GET | /v1/batches/{batch_id}/runs/{run_id} | Retrieve recorded output, detailed trace and verdict |

The database transaction persists a batch and all its runs together. Automatic schema creation is sufficient for this prototype; migrations, authentication, request size controls, queues, redaction and production deployment are still outstanding. The service accepts only local trusted traffic. Do not expose it publicly or send credentials or sensitive tool data. Imported records are explicitly labeled and have no authenticated trace. See [API and storage details](docs/api.md).

## Engineering decisions

- Keep case specifications outside observed run records; reject unexpected fields and duplicate IDs. This is a contract boundary, not yet an authenticated trust boundary.
- All checks must pass; an evaluator error is distinct from a failed check and cannot produce a successful run.
- Missing output paths fail, including when the expected value is null. JSON booleans and numbers are distinct.
- Numeric checks use Python `math.isclose` with explicit tolerances. They are for approximate comparisons, not exact accounting arithmetic. Use integer minor units and exact checks for production currency comparisons.
- Require at least one run for every supplied case; reject unknown case IDs. Multiple runs per case are supported.
- Emit deterministic reports for fixed input order; do not introduce timestamps or external model calls in the evaluator.
- Validate inputs through `parse_cases` / `parse_runs` or the CLI. The dataclasses are internal typed representations, not a substitute for validation.

See [contract details](docs/contracts.md) for schemas and the threat model. The runner records calls made through its callback. It provides no isolation or authentication. Use synthetic data because arguments and results are saved in plain text.

## Milestones

1. Deterministic evaluation core and contracts.
2. Local execution traces and telemetry.
3. Reproducible fault injection and experimental runner.
4. FastAPI and PostgreSQL persistence.
5. Interactive dashboard and live agent adapters.
6. Argument-aware checks, paired synthetic benchmark and cold-start timeout handling.
7. Model failure diagnostics, explicit token budgets and parsing profiles, side-by-side live comparison.
8. Broader benchmarks, GitHub release and deployment (planned).
