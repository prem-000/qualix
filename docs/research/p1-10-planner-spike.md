# P1-10: Planner Schema Validation & Reliability Spike

- **Date:** 2026-11-29
- **Status:** Completed (Passed)
- **Sources exercised:**
  - [master_planner.py](../../core/project_planner/master_planner.py)
  - [prompt_hygiene.py](../../core/model_router/prompt_hygiene.py)
  - [test_model_router_and_planner.py](../../tests/test_model_router_and_planner.py)

## 1. Objective

Verify that LLM planner output validates cleanly against `task.schema.json` and `GeneratedPlanSpec`, and measure failure modes and recovery behavior.

## 2. Observed Results

1. **Planner & Router unit suite (`pytest -v tests/test_model_router_and_planner.py`):**
   - **3 passed in 0.77s** (`test_p3_06_model_router_enforces_consent_and_logs_usage`, `test_p3_07_prompt_hygiene_separates_and_validates`, `test_p3_08_09_10_11_understanding_planner_retry_decomposer_and_approval`).
2. **Schema validation spike harness (4 synthetic LLM output cases):**
   - Sample 1 (valid JSON): **valid** against `GeneratedPlanSpec` and `task.schema.json`.
   - Sample 2 (markdown-fenced JSON): **valid** (fences stripped by `parse_and_validate_json`).
   - Sample 3 (empty `acceptance_criteria: []`): **rejected** (`ModelOutputValidationError`).
   - Sample 4 (malformed JSON `{not valid json`): **rejected** (`ModelOutputValidationError`).
   - Valid-plan rate on well-formed/fenced outputs: **100% (2/2)**; invalid outputs rejected **100% (2/2)** without silent coercion.

## 3. Failure Modes & Mitigations

- **Markdown code fences** around JSON → handled automatically by `parse_and_validate_json()`.
- **Empty `scope` / `acceptance_criteria` or malformed JSON** → caught by Pydantic + Draft 2020-12 validation; `MasterPlanner._generate_with_retries()` retries and falls back to deterministic context-based planning or developer-authored plans (`POST /projects/{id}/plan` with `mode: "submit"`).
