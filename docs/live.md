# Live local agents (v0.8)

Veritas uses Ollama's native chat API on the Windows host at http://127.0.0.1:11434. Install Ollama from https://ollama.com/download/windows and pull the local Qwen3 8B model. Qwen3 4B is a smaller option. The adapter accepts only these model tags, verifies the model is listed with weights and a digest, disables HTTP proxies and forbids redirects. No hosted model or API key is required. Keep Ollama and Veritas bound to loopback.

```powershell
ollama --version
ollama pull qwen3:8b
ollama list
Invoke-RestMethod http://127.0.0.1:11434/api/tags
```

Launch Veritas as usual and use the Live agent form with clean, transient tool error, or both. A clean batch initially runs two tasks. Both scenarios runs four tasks per repetition. The transient scenario injects a ConnectionError on the first call of each tool per run. If the model retries that tool, the subsequent call uses the original fixture. No successful call is fabricated. Runs can be successful, failed, or evaluator errors. No expected verdict is assigned to a live scenario: model behavior determines the outcome.

The prompts ask for the result format and SKU but do not include reference price or stock values. The model receives schemas for two read-only synthetic tools. Requests are parsed, routed through the existing capture callback, and the true result or error is returned as a tool message. The model is asked to produce a JSON object. Invalid JSON, attempts to call unadvertised tools, provider failures and exhausted budgets are observable. The evaluator scores exact/numeric outputs and requires an actual successful call with the expected SKU. The original v0.6 live batches retain their historical verdicts.

The default client uses temperature 0, seed 42, context 4096, default output cap 512 tokens (configurable to 1024 or 2048), five model turns, six tool calls, 240-second first-turn socket timeout and 90-second later-turn socket timeout, and one to three repetitions. Seeds annotate configuration but cannot guarantee identical inference across installations or hardware. The API serializes live batches in a single server process and returns after completion. It does not stream progress or support cancellation yet. A browser request may take several minutes. The longer initial timeout allows for cold model loading. This is not a guarantee against timeouts; no automatic inference retry is hidden from the benchmark. Warming the model manually is optional. Preflight errors do not create a batch. After preflight, provider errors are recorded as failed attempts and separately counted. Only documented response token counters are recorded; missing counters remain null.

The persisted live batch stores the model tag and digest, run configuration, model-turn messages and timings, tool events, output, and independent verdicts. Live batch metadata is stored in the existing manifest column without schema changes. The dashboard shows **task pass rate** and provider failures, separate from the synthetic benchmark's violation detection. Successful results from a mock provider in automated tests establish integration correctness only. Real-model behavior must be measured on your installed model.

## CLI alternative

```powershell
.\\.venv\\Scripts\\python.exe -m veritas.cli live --model qwen3:8b --mode clean --out-dir outputs/live
```

This writes cases.json, runs.json, traces.json, report.json and live.json without storing a database batch. Use a new output directory. The dashboard form stores results in the configured database instead.

The API endpoint is POST /v1/live with JSON model, seed, repeats, mode. A missing model or unavailable provider during the preflight returns HTTP 503. 409 indicates a live batch is already active. The test suite mocks model responses; local Ollama is not required for pytest. The real model download, inference and GPU compatibility must be verified on the laptop.

See https://docs.ollama.com/capabilities/tool-calling and https://docs.ollama.com/api/chat for the protocol.

## Diagnostic profiles

The API also accepts num_predict (512, 1024, or 2048) and parsing (strict or think-suffix). CLI flags are --num-predict and --parsing. Context remains 4096; longer generation within that limit can still exhaust context or time out. No model settings are changed silently. Strict JSON is still default; the alternative explicitly strips a single think terminator and parses only the complete suffix as JSON. It is a different response policy, not proof that the model complied with strict output formatting. Tool arguments and output values are still independently evaluated.

The manifest distinguishes terminal token budget exhaustion, invalid final JSON, invalid tool protocol, agent budgets, provider timeout/failure, execution failure, tool failure, missing tool calls, wrong or missing required arguments, output mismatch and evaluator error. One primary category per failed run is reported; underlying tool errors remain visible in the trace. The generation stop reason and raw JSON response are preserved. Timing is end-to-end within the collector, excluding preflight and database persistence; warm/cold loading and hardware affect it. The comparison view matches case definitions, seed, repeats and scenario mode, not hardware or inference engine version.
