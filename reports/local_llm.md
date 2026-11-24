# Local LLM on this computer (T4)

Measured 2026-11-25 with `python -m grapheval check-llm --provider ollama --model <model>` (one short JSON call,
`num_ctx` 8192, `think: false`). Ollama 0.40.18, NVIDIA GeForce RTX 5070 Ti (16,303 MiB).
`ollama ps` showed `100% GPU` for both models.

| Model | Size on disk / in VRAM | Very first call after download | Cold (unloaded, then 1 call) | Warm (already loaded) |
|---|---|---|---|---|
| `scb10x/typhoon2.5-qwen3-4b` | 2.5 GB / 3.9 GB | 65.4 s total, load 28.5 s, 13.7 token/s | 3.0 s total, load 2.7 s, 185 token/s | 0.2 s, 210.4 token/s |
| `scb10x/typhoon2.1-gemma3-12b` | 7.8 GB / 8.7 GB | failed: HTTP 400 (see below) | 4.3 s total, 79.4 token/s (load not reported, see below) | 0.5–0.7 s, 88.5–89.9 token/s |

GPU memory in use with the 12B loaded: 11,231 / 16,303 MiB.

## Problem found and fixed
- With `format: "json"` the 12B (gemma3) fails on this Ollama version: `{"error":"Failed to initialize samplers: std::exception"}`.
  Plain chat calls work. `grapheval/llm.py` now retries once without `format` and stops sending it for that client.
  The prompt already asks for JSON, and `parse_json` reads JSON inside a code fence. There is a test for this (`nogrammar` fake model).
- Because the first JSON request fails and is retried, Ollama reports the load time on the failed request, so the
  12B's cold "load 0 s" is not real. Its cold start is about 4.3 s end to end.
- The 12B advertises the `thinking` capability. Without `think: false` it wrote everything into `thinking` and left
  `content` empty. `think = "auto"` already sends `false` to it.

## Notes
- The very first 4B call (65 s) also includes first-time GPU/runtime setup after the download. Later cold loads take about 3 s.
- `python -m hrbot check-llm` was not used: with `provider = "auto"` it would pick a paid key first if `.env` has one.
