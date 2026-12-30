# Initial comparative benchmark (v0.7)

These are user-executed local Ollama observations, collected with seed 42, three repeats, two fictional tasks and two scenarios (clean and transient tool error). They are not a general model ranking. Both used a 4096-token context, 512-token per-turn output limit, temperature 0, requested think=false and strict JSON output parsing. Hardware: RTX 5070 Ti Laptop GPU, 12 GB VRAM; the 8B model was observed running fully on GPU. Individual timing for the historical manifests is not available.

| Model | Passes | Clean passes | Transient passes | Provider failures | Turns | Generated tokens |
|---|---:|---:|---:|---:|---:|---:|
| qwen3:8b | 12/12 | 6/6 | 6/6 | 0 | 39 | 792 |
| qwen3:4b | 0/12 | 0/6 | 0/6 | 0 | 17 | 7,707 |

4B trace audit: ten terminal responses ended with done_reason=length and 512 generated tokens. The other two included a correct final inventory JSON after a closing think marker, but violated the strict response contract. Five tool calls were observed (two successful; three injected ConnectionError events). The difference may depend on model/template/provider behavior, the generation budget, and response format. This does not demonstrate that the smaller model cannot solve these tasks.

The v0.8 experiment varies the output token budget while keeping strict parsing, then varies parsing policy while fixing the budget. Retain historical results unchanged and label any normalized passes. Repeat across the original three seeds; do not infer statistical significance from the narrow repeated tasks. No real v0.8 result is claimed until measured.
