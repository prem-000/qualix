# P1-12: Model Provider Pricing & Cost Spike

- **Date:** 2026-11-29
- **Status:** Completed (Passed)
- **Sources exercised:**
  - [provider.py](../../core/model_router/provider.py)

## 1. Objective

Document server-side model provider auth, token limits, and estimated USD cost per planning call and per verification call.

## 2. Auth & Configuration

- Server-side API key resolved from `MODEL_API_KEY` or `GEMINI_API_KEY` (never exposed to browser or IDE extension).
- Requires `ProjectSettings.model_consent_granted == true` enforced by `ModelRouter` before any external model call.
- Default model: `gemini-2.5-flash` (configurable via `MODEL_NAME`).

## 3. Estimated Per-Call Cost (`GeminiProvider.estimate_cost`)

Assuming representative MVP token budgets (**planning:** ~2,500 input / 900 output tokens; **verification summary:** ~1,800 input / 500 output tokens):

| Model | Input / Output ($ per 1M) | Planning Call (USD) | Verification Call (USD) |
|---|---|---|---|
| `gemini-2.0-flash` | $0.10 / $0.40 | `$0.00061` | `$0.00038` |
| `gemini-2.5-flash` | $0.15 / $0.60 | `$0.000915` | `$0.00057` |
| `gemini-2.5-pro` | $1.25 / $10.00 | `$0.012125` | `$0.00725` |

## 4. Conclusion

Using `gemini-2.5-flash` as the default for planning and verification keeps per-task LLM cost well under `$0.002` (~`$0.0015` for one planning + one verification call), with deterministic checks (Pytest/Vitest/Semgrep/Playwright) running first to minimize unnecessary model calls.
