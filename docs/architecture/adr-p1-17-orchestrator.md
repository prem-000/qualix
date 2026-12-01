# ADR P1-17: Orchestrator — Custom Deterministic State-Machine Orchestrator

- **Status:** Accepted
- **Date:** 2026-11-29
- **Context:** Phase 1 evaluated LangGraph vs. a custom orchestrator (`core/orchestrator/engine.py`, `core/decision_engine/state_machine.py`, `core/walking_skeleton/runner.py`). QAG requires strict server-side task transition invariants (`Verified` only with `evidence_refs`), optimistic concurrency versioning, deterministic retry/timeout handling (G-01), and event-sourced replay.
- **Decision:** Use a **custom deterministic state-machine orchestrator** in `core/orchestrator/` and `core/decision_engine/` for MVP and Phase 2–4, rather than adopting LangGraph as the core state engine.
- **Rationale:**
  1. **Strict contract invariants:** QAG's `TaskStateMachine` and `ExecutionSupervisor` enforce schema-validated `AgentInput` / `AgentOutput` envelopes and PostgreSQL optimistic locking directly without framework impedance.
  2. **Deterministic replay:** Every transition appends a sequenced `ProjectEvent`; the graph is a pure function of the event log.
  3. **Minimal dependency surface:** Avoids coupling core verification guarantees to external graph-framework breaking changes.
- **Consequences:** Orchestration logic remains testable pure Python in `core/`; if multi-step LLM agentic subgraphs are needed later, LangGraph can be wrapped inside a single specialist agent behind `AgentInput` / `AgentOutput`.
