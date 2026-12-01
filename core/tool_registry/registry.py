"""Unified Tool Registry — Permission Gate 3 (P4-04)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from core.approvals import ApprovalGate
from core.artifact_store import ProtectedArtifactStore
from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    Evidence,
    NormalizedToolFinding,
    ProjectSettings,
    SchemaValidationError,
    TypedRef,
    validate_against_schema,
)
from core.contracts.helpers import (
    ApprovalActionType,
    dump_for_schema,
    new_entity_id,
    validate_inline_schema,
)
from core.contracts.scope import is_sensitive_host_path, matches_scope, normalize_relative_path
from core.events import AuditLogStore, EventEmitter
from core.execution_worker import ExecutionWorker
from core.tool_registry.finding_mapper import FindingMapper


class ToolPermissionError(PermissionError):
    """Raised when a tool invocation violates Gate 3 permissions, scope, or limits."""


class ToolValidationError(ValueError):
    """Raised when tool input or untrusted tool output fails JSON Schema validation."""


_FS_RANK = {
    "none": 0,
    "workspace:read": 1,
    "scope:write": 2,
    "workspace:write": 3,
}


@dataclass(frozen=True)
class ToolInvocationContext:
    project_id: str
    task_id: str
    attempt: int
    attempt_id: str
    agent_input: AgentInput
    workspace_dir: Path | None
    worker: ExecutionWorker
    artifact_store: ProtectedArtifactStore
    project_settings: ProjectSettings | None = None
    subject_ref_override: TypedRef | None = None
    diff_ref: TypedRef | None = None


@dataclass
class ToolRawResult:
    exit_code: int | None
    summary: str
    data: dict[str, Any]
    evidence: list[Evidence] = field(default_factory=list)
    findings: list[NormalizedToolFinding] = field(default_factory=list)
    retryable_error: bool = False
    error_code: str | None = None


@dataclass
class ToolExecutionOutput:
    call_id: str
    tool_name: str
    status: str  # "success" | "error"
    exit_code: int | None
    summary: str
    data: dict[str, Any]
    evidence: list[Evidence]
    findings: list[NormalizedToolFinding]
    duration_ms: int


ToolHandler = Callable[[ToolInvocationContext, dict[str, Any]], ToolRawResult]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    version: str
    adapter: Literal["library", "cli", "sdk", "mcp", "sandbox_service"]
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    handler: ToolHandler
    filesystem_mode: Literal["none", "workspace:read", "scope:write", "workspace:write"] = (
        "workspace:read"
    )
    requires_network: bool = False
    requires_install: bool = False
    requires_sensitive_command: bool = False
    requires_approval: bool = False
    approval_action_type: ApprovalActionType | None = None
    path_arg_fields: tuple[str, ...] = ("paths", "path", "target")
    max_retries: int = 1
    retry_backoff_s: float = 0.05


class ToolRegistry:
    """Permission Gate 3: central validation, permission checks, sandbox dispatch, and audit."""

    def __init__(
        self,
        *,
        emitter: EventEmitter,
        audit_log: AuditLogStore,
        approval_gate: ApprovalGate | None = None,
        finding_mapper: FindingMapper | None = None,
    ) -> None:
        self.emitter = emitter
        self.audit_log = audit_log
        self.approval_gate = approval_gate
        self.finding_mapper = finding_mapper
        self._tools: dict[str, ToolDefinition] = {}
        self._lock = threading.Lock()
        self._call_counts: dict[tuple[str, str, int, str], int] = {}

    def register(self, definition: ToolDefinition) -> None:
        """Register or replace a tool definition in the Unified Tool Registry."""
        if not definition.name:
            raise ValueError("Tool name cannot be empty")
        with self._lock:
            self._tools[definition.name] = definition

    def get(self, tool_name: str) -> ToolDefinition | None:
        with self._lock:
            return self._tools.get(tool_name)

    def list_tools(self) -> list[ToolDefinition]:
        with self._lock:
            return list(self._tools.values())

    def calls_used(
        self, project_id: str, task_id: str, attempt: int, agent_name: str | None = None
    ) -> int:
        with self._lock:
            if agent_name is not None:
                return self._call_counts.get((project_id, task_id, attempt, agent_name), 0)
            return sum(
                v
                for (pid, tid, att, _), v in self._call_counts.items()
                if pid == project_id and tid == task_id and att == attempt
            )

    def invoke(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any],
        ctx: ToolInvocationContext,
        caller_agent: str | None = None,
    ) -> ToolExecutionOutput:
        """Validate, authorize, execute, validate output, emit events, and audit a tool call."""
        call_id = new_entity_id("call")
        default_agent = (
            ctx.agent_input.agent.value
            if isinstance(ctx.agent_input.agent, AgentIdentifier)
            else (ctx.agent_input.agent or "system")
        )
        agent_name = caller_agent or default_agent
        actor = Actor(kind=ActorKind.AGENT, name=agent_name)
        tool = self.get(tool_name)
        if tool is None:
            self._record_denied(ctx, actor, tool_name, call_id, "unknown_tool")
            raise ToolPermissionError(f"Tool '{tool_name}' is not registered")

        # 1. Check least-privilege allowed_tools
        if tool_name not in ctx.agent_input.allowed_tools:
            self._record_denied(ctx, actor, tool_name, call_id, "tool_not_allowed")
            raise ToolPermissionError(
                f"Tool '{tool_name}' is not in allowed_tools for task {ctx.task_id}"
            )

        # 2. Check max_tool_calls budget
        budget_key = (ctx.project_id, ctx.task_id, ctx.attempt, agent_name)
        with self._lock:
            used = self._call_counts.get(budget_key, 0)
            if used >= ctx.agent_input.limits.max_tool_calls:
                raise ToolPermissionError(
                    f"Tool call budget exhausted ({used}/{ctx.agent_input.limits.max_tool_calls})"
                )
            self._call_counts[budget_key] = used + 1

        # 3. Check AgentPermissions compatibility
        self._check_permissions(tool, ctx, actor, call_id)

        # 4. Validate input schema
        try:
            validate_inline_schema(tool.input_schema, arguments)
        except SchemaValidationError as exc:
            self._emit_finished_error(ctx, actor, tool_name, call_id, 0, "invalid_tool_input")
            raise ToolValidationError(f"Invalid input for '{tool_name}': {exc}") from exc

        # 5. Enforce scope globs on any workspace path arguments
        self._check_scope_arguments(tool, arguments, ctx, actor, call_id)

        # 6. Enforce Approval Gate (P4-06) if consequential action
        self._check_approval_gate(tool, arguments, ctx, agent_name)

        # 7. Snapshot immutable envelope invariants
        envelope_snapshot = (
            tuple(ctx.agent_input.scope),
            tuple(ctx.agent_input.allowed_tools),
            ctx.agent_input.permissions.model_dump(mode="json"),
            ctx.agent_input.limits.model_dump(mode="json"),
        )

        # 8. Emit tool.started
        self.emitter.emit_tool_started(
            project_id=ctx.project_id,
            task_id=ctx.task_id,
            attempt=ctx.attempt,
            actor=actor,
            tool_name=tool_name,
            call_id=call_id,
            adapter=tool.adapter,
            requires_approval=tool.requires_approval,
        )

        started = time.monotonic()
        raw_res = self._execute_with_retry(tool, ctx, arguments)
        duration_ms = int((time.monotonic() - started) * 1000)

        # 9. Verify untrusted tool execution did not mutate envelope permissions/scope/limits
        if envelope_snapshot != (
            tuple(ctx.agent_input.scope),
            tuple(ctx.agent_input.allowed_tools),
            ctx.agent_input.permissions.model_dump(mode="json"),
            ctx.agent_input.limits.model_dump(mode="json"),
        ):
            raise ToolPermissionError("Security violation: agent envelope mutated during tool call")

        # 10. Validate tool output schema and NormalizedToolFindings BEFORE leaving registry
        try:
            validate_inline_schema(tool.output_schema, raw_res.data)
            validated_findings: list[NormalizedToolFinding] = []
            for item in raw_res.findings:
                nf = (
                    item
                    if isinstance(item, NormalizedToolFinding)
                    else NormalizedToolFinding.model_validate(item)
                )
                validate_against_schema(
                    dump_for_schema(nf),
                    "shared-types/schemas/normalized-finding.schema.json",
                )
                validated_findings.append(nf)

            for ev in raw_res.evidence:
                validate_against_schema(
                    dump_for_schema(ev),
                    "shared-types/schemas/evidence.schema.json",
                )
                if not ctx.artifact_store.verify_integrity(ev.artifact_ref, ev.checksum_sha256):
                    raise ToolValidationError(
                        f"Evidence '{ev.id}' failed artifact SHA-256 integrity check"
                    )
        except (SchemaValidationError, ValueError) as exc:
            self._emit_finished_error(
                ctx, actor, tool_name, call_id, duration_ms, "invalid_tool_output"
            )
            raise ToolValidationError(
                f"Tool '{tool_name}' returned invalid output: {exc}"
            ) from exc

        # 11. Map normalized findings to persisted Findings (starting agent_reported_unverified)
        if self.finding_mapper is not None and validated_findings and raw_res.evidence:
            primary_ev = raw_res.evidence[0]
            for nf in validated_findings:
                ev_match = next(
                    (e for e in raw_res.evidence if e.artifact_ref == nf.evidence_ref),
                    primary_ev,
                )
                self.finding_mapper.persist_normalized(
                    normalized=nf,
                    project_id=ctx.project_id,
                    evidence=ev_match,
                    task_id=ctx.task_id,
                    attempt=ctx.attempt,
                    agent=agent_name if agent_name != "system" else None,
                    proposed_diff_ref=ctx.diff_ref,
                )

        primary_ref = raw_res.evidence[0].artifact_ref if raw_res.evidence else None
        status_str = "error" if raw_res.error_code else "success"
        self.emitter.emit_tool_finished(
            project_id=ctx.project_id,
            task_id=ctx.task_id,
            attempt=ctx.attempt,
            actor=actor,
            tool_name=tool_name,
            call_id=call_id,
            status=status_str,
            duration_ms=duration_ms,
            exit_code=raw_res.exit_code,
            evidence_ref=primary_ref,
            error_code=raw_res.error_code,
        )
        self.audit_log.record(
            project_id=ctx.project_id,
            actor=actor,
            action=f"tool.{tool_name}",
            target=primary_ref or f"task:{ctx.task_id}",
            details={
                "call_id": call_id,
                "status": status_str,
                "exit_code": raw_res.exit_code,
                "findings_count": len(validated_findings),
            },
        )
        return ToolExecutionOutput(
            call_id=call_id,
            tool_name=tool_name,
            status=status_str,
            exit_code=raw_res.exit_code,
            summary=raw_res.summary,
            data=raw_res.data,
            evidence=raw_res.evidence,
            findings=validated_findings,
            duration_ms=duration_ms,
        )

    def _execute_with_retry(
        self, tool: ToolDefinition, ctx: ToolInvocationContext, arguments: dict[str, Any]
    ) -> ToolRawResult:
        last_exc: Exception | None = None
        for attempt_idx in range(tool.max_retries + 1):
            try:
                res = tool.handler(ctx, arguments)
                if res.retryable_error and attempt_idx < tool.max_retries:
                    time.sleep(tool.retry_backoff_s * (2**attempt_idx))
                    continue
                return res
            except (TimeoutError, PermissionError, ValueError):
                raise
            except Exception as exc:
                last_exc = exc
                if attempt_idx < tool.max_retries:
                    time.sleep(tool.retry_backoff_s * (2**attempt_idx))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def _check_permissions(
        self,
        tool: ToolDefinition,
        ctx: ToolInvocationContext,
        actor: Actor,
        call_id: str,
    ) -> None:
        perms = ctx.agent_input.permissions
        if tool.requires_network and not perms.network:
            self._record_denied(ctx, actor, tool.name, call_id, "network_denied")
            raise ToolPermissionError(f"Tool '{tool.name}' requires network permission")
        if (
            tool.requires_network
            and ctx.project_settings is not None
            and not ctx.project_settings.allow_network_in_sandbox
        ):
            self._record_denied(ctx, actor, tool.name, call_id, "project_network_disabled")
            raise ToolPermissionError("Project settings disallow network in sandbox")
        if tool.requires_install and not perms.install_dependencies:
            self._record_denied(ctx, actor, tool.name, call_id, "install_denied")
            raise ToolPermissionError(f"Tool '{tool.name}' requires install_dependencies=true")
        if tool.requires_sensitive_command and not perms.sensitive_commands:
            self._record_denied(ctx, actor, tool.name, call_id, "sensitive_command_denied")
            raise ToolPermissionError(f"Tool '{tool.name}' requires sensitive_commands=true")
        if _FS_RANK[tool.filesystem_mode] > _FS_RANK[perms.filesystem]:
            self._record_denied(ctx, actor, tool.name, call_id, "filesystem_denied")
            raise ToolPermissionError(
                f"Tool '{tool.name}' requires filesystem '{tool.filesystem_mode}' "
                f"but attempt only allows '{perms.filesystem}'"
            )

    def _check_scope_arguments(
        self,
        tool: ToolDefinition,
        arguments: dict[str, Any],
        ctx: ToolInvocationContext,
        actor: Actor,
        call_id: str,
    ) -> None:
        paths_to_check: list[str] = []
        for field_name in tool.path_arg_fields:
            val = arguments.get(field_name)
            if isinstance(val, str):
                paths_to_check.append(val)
            elif isinstance(val, list):
                paths_to_check.extend(str(x) for x in val)

        for raw_p in paths_to_check:
            try:
                norm = normalize_relative_path(raw_p)
                if is_sensitive_host_path(norm):
                    raise ValueError(f"Sensitive host path forbidden: {raw_p!r}")
                if not matches_scope(norm, ctx.agent_input.scope):
                    raise ValueError(
                        f"Path '{norm}' outside task scope {ctx.agent_input.scope}"
                    )
            except ValueError as exc:
                self._record_denied(ctx, actor, tool.name, call_id, "scope_violation")
                raise ToolPermissionError(str(exc)) from exc

    def _check_approval_gate(
        self,
        tool: ToolDefinition,
        arguments: dict[str, Any],
        ctx: ToolInvocationContext,
        agent_name: str,
    ) -> None:
        if self.approval_gate is None:
            return
        action_type = tool.approval_action_type
        needs_gate = tool.requires_approval
        if tool.requires_network:
            action_type = ApprovalActionType.NETWORK_ACCESS
            needs_gate = True
        elif tool.requires_install:
            action_type = ApprovalActionType.INSTALL_DEPENDENCIES
            needs_gate = True
        elif tool.requires_sensitive_command:
            action_type = ApprovalActionType.RUN_COMMAND
            needs_gate = True

        if not needs_gate:
            return

        resolved_action = action_type or ApprovalActionType.OTHER
        subject_ref = (
            ctx.subject_ref_override
            or arguments.get("patch_ref")
            or f"task:{ctx.task_id}"
        )
        ev_refs = [str(x) for x in arguments.get("evidence_refs", [])]
        self.approval_gate.require_approved(
            project_id=ctx.project_id,
            action_type=resolved_action,
            subject_ref=subject_ref,
            summary=f"Tool '{tool.name}' requested {resolved_action.value} on {subject_ref}",
            proposing_agent=agent_name if agent_name != "system" else None,
            diff_ref=ctx.diff_ref or arguments.get("patch_ref"),
            evidence_refs=ev_refs,
            task_id=ctx.task_id,
            attempt=ctx.attempt,
        )

    def _record_denied(
        self,
        ctx: ToolInvocationContext,
        actor: Actor,
        tool_name: str,
        call_id: str,
        error_code: str,
    ) -> None:
        self.emitter.emit_tool_finished(
            project_id=ctx.project_id,
            task_id=ctx.task_id,
            attempt=ctx.attempt,
            actor=actor,
            tool_name=tool_name,
            call_id=call_id,
            status="denied",
            duration_ms=0,
            error_code=error_code,
        )
        self.audit_log.record(
            project_id=ctx.project_id,
            actor=actor,
            action=f"tool.{tool_name}.denied",
            target=f"task:{ctx.task_id}",
            details={"call_id": call_id, "error_code": error_code},
        )

    def _emit_finished_error(
        self,
        ctx: ToolInvocationContext,
        actor: Actor,
        tool_name: str,
        call_id: str,
        duration_ms: int,
        error_code: str,
    ) -> None:
        self.emitter.emit_tool_finished(
            project_id=ctx.project_id,
            task_id=ctx.task_id,
            attempt=ctx.attempt,
            actor=actor,
            tool_name=tool_name,
            call_id=call_id,
            status="error",
            duration_ms=duration_ms,
            error_code=error_code,
        )
