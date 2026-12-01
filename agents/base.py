"""Agent base class: strict input/output contract validation and untrusted boundary (P4-14)."""

from __future__ import annotations

import copy
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.artifact_store import ProtectedArtifactStore
from core.contracts import (
    Actor,
    ActorKind,
    AgentError,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    AgentOutputMetrics,
    ProjectSettings,
    validate_against_schema,
)
from core.contracts.helpers import (
    AgentStatus,
    dump_for_schema,
    new_entity_id,
    utc_now,
)
from core.events import EventEmitter
from core.execution_worker import ExecutionWorker
from core.tool_registry import ToolExecutionOutput, ToolInvocationContext, ToolRegistry


class UntrustedDataBoundary:
    """Marks workspace/doc/tool content as untrusted data and verifies envelope immutability."""

    @staticmethod
    def wrap_untrusted_text(source_ref: str, content: str) -> dict[str, Any]:
        """Wrap untrusted content with explicit provenance metadata (never executable policy)."""
        return {
            "source_ref": source_ref,
            "trust_level": "untrusted_data",
            "content": content,
        }

    @staticmethod
    def snapshot_envelope(agent_input: AgentInput) -> dict[str, Any]:
        """Take an immutable snapshot of security-critical envelope controls."""
        return {
            "scope": copy.deepcopy(agent_input.scope),
            "allowed_tools": copy.deepcopy(agent_input.allowed_tools),
            "permissions": copy.deepcopy(agent_input.permissions.model_dump(mode="json")),
            "limits": copy.deepcopy(agent_input.limits.model_dump(mode="json")),
        }

    @staticmethod
    def assert_envelope_unchanged(agent_input: AgentInput, snapshot: dict[str, Any]) -> None:
        """Fail closed if untrusted context modified permissions, scope, or limits."""
        current = UntrustedDataBoundary.snapshot_envelope(agent_input)
        if current != snapshot:
            raise PermissionError(
                "Security violation: untrusted context modified permissions, scope, or limits"
            )


@dataclass
class AgentRuntimeContext:
    """Execution environment provided to an agent for a single task attempt."""

    project_id: str
    attempt_id: str
    workspace_dir: Path | None
    tool_registry: ToolRegistry
    worker: ExecutionWorker
    artifact_store: ProtectedArtifactStore
    emitter: EventEmitter
    project_settings: ProjectSettings | None = None
    extras: dict[str, Any] = field(default_factory=dict)


class BaseAgent(ABC):
    """Contract-enforcing base class for all QAG specialist agents (P4-14)."""

    agent_id: AgentIdentifier

    def validate_input(self, agent_input: AgentInput | dict[str, Any]) -> AgentInput:
        """Validate AgentInput against both Pydantic and agent-input.schema.json."""
        model = (
            agent_input
            if isinstance(agent_input, AgentInput)
            else AgentInput.model_validate(agent_input)
        )
        validate_against_schema(
            dump_for_schema(model),
            "shared-types/schemas/agent-input.schema.json",
        )
        if model.agent is not None and model.agent != self.agent_id:
            raise ValueError(
                f"Agent mismatch: input targeted {model.agent!r}, running {self.agent_id.value!r}"
            )
        return model

    def validate_output(self, agent_output: AgentOutput | dict[str, Any]) -> AgentOutput:
        """Validate AgentOutput against Pydantic and schema (never allows 'verified')."""
        if isinstance(agent_output, dict) and agent_output.get("status") == "verified":
            raise ValueError("Contract violation: agents may never output status='verified'")
        model = (
            agent_output
            if isinstance(agent_output, AgentOutput)
            else AgentOutput.model_validate(agent_output)
        )
        validate_against_schema(
            dump_for_schema(model),
            "shared-types/schemas/agent-output.schema.json",
        )
        return model

    def invoke_tool(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        agent_input: AgentInput,
        ctx: AgentRuntimeContext,
        subject_ref_override: str | None = None,
        diff_ref: str | None = None,
    ) -> ToolExecutionOutput:
        """Invoke a tool solely through the Unified Tool Registry (Permission Gate 3)."""
        tool_ctx = ToolInvocationContext(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent_input=agent_input,
            workspace_dir=ctx.workspace_dir,
            worker=ctx.worker,
            artifact_store=ctx.artifact_store,
            project_settings=ctx.project_settings,
            subject_ref_override=subject_ref_override,
            diff_ref=diff_ref,
        )
        return ctx.tool_registry.invoke(
            tool_name=tool_name,
            arguments=arguments,
            ctx=tool_ctx,
            caller_agent=self.agent_id.value,
        )

    def run(self, raw_input: AgentInput | dict[str, Any], ctx: AgentRuntimeContext) -> AgentOutput:
        """Validate input, emit agent.started, execute safely, emit handoffs & agent.finished."""
        agent_input = self.validate_input(raw_input)
        snapshot = UntrustedDataBoundary.snapshot_envelope(agent_input)
        actor = Actor(kind=ActorKind.AGENT, name=self.agent_id.value)

        ctx.emitter.emit_agent_started(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            actor=actor,
            agent=self.agent_id.value,
            attempt_id=ctx.attempt_id,
            objective=agent_input.objective,
            scope=list(agent_input.scope),
        )

        started = time.monotonic()
        calls_before = ctx.tool_registry.calls_used(
            ctx.project_id, agent_input.task_id, agent_input.attempt, self.agent_id.value
        )

        try:
            output = self._execute(agent_input, ctx)
            UntrustedDataBoundary.assert_envelope_unchanged(agent_input, snapshot)
        except TimeoutError as exc:
            output = AgentOutput(
                schema_version=1,
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.TIMED_OUT.value,
                summary=f"Execution timed out: {exc}",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
                error=AgentError(code="timeout", message=str(exc) or "Timed out", retryable=True),
                completed_at=utc_now(),
            )
        except Exception as exc:
            output = AgentOutput(
                schema_version=1,
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.FAILED.value,
                summary=f"Agent execution failed: {exc}",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
                error=AgentError(
                    code="agent_execution_error",
                    message=str(exc) or exc.__class__.__name__,
                    retryable=False,
                ),
                completed_at=utc_now(),
            )

        duration_ms = int((time.monotonic() - started) * 1000)
        calls_after = ctx.tool_registry.calls_used(
            ctx.project_id, agent_input.task_id, agent_input.attempt, self.agent_id.value
        )
        if output.metrics is None:
            output = output.model_copy(
                update={
                    "metrics": AgentOutputMetrics(
                        tool_calls_used=max(0, calls_after - calls_before),
                        duration_ms=duration_ms,
                    ),
                    "completed_at": output.completed_at or utc_now(),
                }
            )
        output = self.validate_output(output)

        for handoff in output.handoff_requests:
            to_agent = (
                handoff.target_agent.value
                if isinstance(handoff.target_agent, AgentIdentifier)
                else str(handoff.target_agent)
            )
            ctx.emitter.emit_agent_handoff(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                actor=actor,
                from_agent=self.agent_id.value,
                to_agent=to_agent,
                reason=handoff.reason,
                context_refs=list(handoff.context_refs),
            )

        ctx.emitter.emit_agent_finished(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            actor=actor,
            agent=self.agent_id.value,
            attempt_id=ctx.attempt_id,
            status=output.status,
            summary=output.summary,
            evidence_refs=[ev.ref for ev in output.evidence],
            changes_count=len(output.changes),
            duration_ms=output.metrics.duration_ms if output.metrics else duration_ms,
        )
        return output

    @abstractmethod
    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        """Agent-specific logic implemented by subclasses."""


def make_attempt_id() -> str:
    return new_entity_id("att")
