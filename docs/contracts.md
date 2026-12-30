# Evaluation contracts

## Trusted cases

A JSON array of objects with `case_id` (unique nonempty string), `task` (nonempty description), and a nonempty `checks` array. Each check has a unique `id` within its case, other than reserved `execution`. Supported checks:

- `exact`: `path` (array of string object keys or nonnegative integer array indexes; empty path selects the whole output), `expected` (JSON value). Object order does not matter; array order does. JSON numbers compare by numeric equality, booleans do not equal numbers.
- `numeric`: `path`, finite numeric `expected`, optional nonnegative finite `abs_tol` and `rel_tol` (default zero). Uses `math.isclose` after rejecting booleans, strings and non-finite observations. Floating-point precision is a limitation for large integers; use `exact` for exact large integer comparisons.
- `tool_succeeded`: `tool` (exact recorded name), optional `min_calls` (positive integer, default one). Counts successful matching records, not textual output claims. Does not verify arguments, results or event authenticity.
- `tool_succeeded_with_args` (v0.7): same tool and min_calls, plus required `expected` JSON object. Counts successful calls whose entire recorded argument object matches; JSON object key order does not matter. Argument evidence comes from a separate trace array. Every call must align with compact metadata (identity, order, count, name, status); every successful event needs a valid argument object. Missing or inconsistent evidence is an evaluator error. This is not a cryptographic check or a prohibition on additional calls.

See `examples/cases.json` for concrete inputs.

## Recorded runs

A separate JSON array. Each run has unique nonempty `run_id`, `case_id` referring to a supplied case, `status` (`completed` or `failed`), `output` (JSON, including null), and `tool_calls` (array of objects with unique `call_id` within a run, `name`, `status`: `ok` or `error`). Unknown fields are rejected. Repeated runs for a case are permitted, but every case must be represented.

## Report

`schema_version` identifies report format. `summary` contains `total`, `pass`, `fail`, `error`, and `pass_rate` (fraction of all runs that pass). `runs` contains one record per input run with its IDs, status and ordered check results (`check_id`, `status`, `reason`). The mandatory `execution` check comes first. Error takes precedence over failure, then pass. Each individual check remains visible even when another fails.

## Trust boundary and scope

The caller is responsible for providing trusted expected values and authentic observations. In v0.1, both files are local fixtures; no authentication, remote input, execution sandbox or live collector is implemented. The evaluator does not execute code contained in the files. Neither an agent-supplied expected value nor an agent's textual statement about tools is treated as evidence by the evaluator. A forged input trace can still misrepresent an execution. Deterministic checks only establish whether the recorded output satisfies the chosen specification; they do not establish universal correctness or safety.

## v0.2 local runner

Use `capture(run_id, case_id, agent, tools)` from veritas.runner with a trusted synchronous Python callable and a mapping of names to functions. It returns a validated run dictionary and a trace dictionary. The agent receives a callback invoked as `call("inventory.get", sku="A123")`. See src/veritas/demo.py for examples.

Join runs and traces on run_id within a batch, then match calls by call_id. The runner snapshots finite JSON keyword arguments before invocation and results before returning to the agent. Invalid arguments can leave an error event without arguments. A tool exception records its class and propagates to the agent. An unhandled exception marks the execution failed. Durations use a monotonic clock in nanoseconds and include instrumentation overhead.

Only calls routed through the callback are observable. The evaluator checks successful call names and counts. Legacy checks treat arguments and results as diagnostic; v0.7 argument checks use the captured arguments. Plaintext traces can include sensitive data. There is no redaction, process isolation, timeout or tamper protection.

## v0.3 experiment manifest

The experiment is a batch of trusted local scripts. experiment.json contains the input case definitions, seed, repeats per task/scenario pair, trial list, and aggregate comparison of independently assigned scenario labels against evaluator verdicts. The trial run_id joins runs.json, traces.json and report.json. Numerical delta is zero for scenarios without numerical perturbation. The seed changes trial order and numeric deltas. Timing is excluded from reproducibility claims.

The ground-truth policy requires correct SKU arguments in addition to successful task completion. A recovered transient error is a valid execution. False negatives for the wrong-argument scenario are expected with the legacy evaluator. The strict case profile detects these on the same captured inputs; both verdict sets are retained in its manifest. No fault labels are provided to the evaluator. The experiment only supports the two bundled fictional tasks, and its labels are fixed to those task requirements. It does not exercise real service outages or real LLM agents.
