# Initial comparative benchmark (v0.7)

These are user-executed local Ollama observations, collected with seed 42, three repeats, two fictional tasks and two scenarios (clean and transient tool error). They are not a general model ranking. Both used a 4096-token context, 512-token per-turn output limit, temperature 0, requested think=false and strict JSON output parsing. Hardware: RTX 5070 Ti Laptop GPU, 12 GB VRAM; the 8B model was observed running fully on GPU. Individual timing for the historical manifests is not available.

| Model | Passes | Clean passes | Transient passes | Provider failures | Turns | Generated tokens |
|---|---:|---:|---:|---:|---:|---:|
| qwen3:8b | 12/12 | 6/6 | 6/6 | 0 | 39 | 792 |
| qwen3:4b | 0/12 | 0/6 | 0/6 | 0 | 17 | 7,707 |

4B trace audit: ten terminal responses ended with done_reason=length and 512 generated tokens. The other two included a correct final inventory JSON after a closing think marker, but violated the strict response contract. Five tool calls were observed (two successful; three injected ConnectionError events). The difference may depend on model/template/provider behavior, the generation budget, and response format. This does not demonstrate that the smaller model cannot solve these tasks.

The v0.8 experiment varies the output token budget while keeping strict parsing, then varies parsing policy while fixing the budget. Retain historical results unchanged and label any normalized passes. Repeat across the original three seeds; do not infer statistical significance from the narrow repeated tasks. The measured v0.8 results are below.

## v0.8 measured configurations

Both new 2048-token batches used direct API calls with identical task definitions, mode, seed and repeats. The 512-token repeat reports the recorded 512-token configuration; the operator selected 2048 in the UI, but exported settings remained 512. The reason for this UI/API discrepancy is unconfirmed. Direct API requests recorded the requested 2048 setting.

| 4B setting | Passes | Token budget failures | Invalid JSON | Turns | Generated tokens | Median execution (s) | Total execution (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 512, strict | 0/12 | 9 | 3 | 18 | 7,686 | 4.25 | 56.29 |
| 2048, strict | 0/12 | 0 | 12 | 30 | 19,825 | 13.19 | 146.53 |
| 2048, think-suffix | 12/12 | 0 | 0 | 30 | 19,497 | 13.35 | 145.37 |

The normalized batch had twelve normalized passes, six clean and six transient-error passes, with no provider or evaluator errors. The profile accepts a complete JSON object after one explicit closing think marker. It does not change required output values or correct-argument checks. The observed improvement is in end-to-end acceptance under the changed response contract, not evidence of increased model intelligence or compliance with the original strict response format. Inference may vary; strict and normalized batches were separate executions, not paired replay of identical model responses. The synthetic benchmark compared two evaluators on identical recorded traces.

[Aggregate evidence](../benchmarks/observed-results.json). No private database or raw response traces are included.
