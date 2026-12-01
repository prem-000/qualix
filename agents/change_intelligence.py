"""Change Intelligence Agent: classifies changes and links to tasks only with evidence."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from agents.base import AgentRuntimeContext, BaseAgent, UntrustedDataBoundary
from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    ChangeRecord,
    EvidenceAttachment,
    EvidenceResult,
    EvidenceType,
    FileChangeType,
    FindingCategory,
    HandoffRequest,
    NormalizedToolFinding,
    ReportedChange,
    Severity,
    validate_against_schema,
)
from core.contracts.helpers import (
    AgentStatus,
    AssociationEvidence,
    ChangeSource,
    dump_for_schema,
    new_entity_id,
    utc_now,
)
from core.contracts.scope import is_sensitive_host_path, matches_scope, normalize_relative_path

_TASK_TOKEN_RE = re.compile(r"\b(TASK-\d+)\b")


@dataclass(frozen=True)
class ObservedChange:
    path: str
    change_type: FileChangeType | str
    previous_path: str | None = None
    source: ChangeSource | str = ChangeSource.WORKSPACE_MONITOR
    diff_summary: str | None = None
    branch: str | None = None
    commit_sha: str | None = None
    developer_selected_task_id: str | None = None
    agent_attempt_task_id: str | None = None
    detected_at: datetime = field(default_factory=utc_now)


class ChangeIntelligenceAgent(BaseAgent):
    """Classifies workspace/Git changes, detects conflicts, and links tasks via evidence."""

    agent_id = AgentIdentifier.CHANGE_INTELLIGENCE

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        raw_changes: list[ObservedChange] = list(ctx.extras.get("observed_changes", []))
        task_scopes: dict[str, list[str]] = dict(
            ctx.extras.get("task_scopes", {agent_input.task_id: list(agent_input.scope)})
        )
        active_task_scopes: dict[str, list[str]] = dict(
            ctx.extras.get("active_task_scopes", {})
        )

        untrusted_diffs = [
            UntrustedDataBoundary.wrap_untrusted_text(f"file:{c.path}", c.diff_summary or "")
            for c in raw_changes
        ]

        records: list[ChangeRecord] = []
        reported_changes: list[ReportedChange] = []
        findings: list[NormalizedToolFinding] = []
        conflict_paths: list[str] = []

        classified: list[tuple[str, str | None, AssociationEvidence, bool, ObservedChange]] = []
        for obs in raw_changes:
            norm_path = normalize_relative_path(obs.path)
            if is_sensitive_host_path(norm_path):
                continue

            linked_task_id, evidence_kind = self._associate_with_evidence(
                norm_path=norm_path,
                obs=obs,
                task_scopes=task_scopes,
            )

            matching_active = [
                tid
                for tid, globs in active_task_scopes.items()
                if matches_scope(norm_path, globs)
            ]
            conflict = len(set(matching_active)) > 1 or (
                linked_task_id is not None
                and any(tid != linked_task_id for tid in matching_active)
            )
            if conflict:
                conflict_paths.append(norm_path)

            classified.append((norm_path, linked_task_id, evidence_kind, conflict, obs))

        report_payload = {
            "task_id": agent_input.task_id,
            "attempt": agent_input.attempt,
            "untrusted_inputs_count": len(untrusted_diffs),
            "classified": [
                {
                    "path": p,
                    "change_type": (
                        o.change_type.value
                        if isinstance(o.change_type, FileChangeType)
                        else o.change_type
                    ),
                    "task_id": tid,
                    "association_evidence": ev_kind.value,
                    "conflict_detected": conf,
                }
                for p, tid, ev_kind, conf, o in classified
            ],
        }
        artifact = ctx.artifact_store.store_json(
            report_payload,
            filename=f"change-intel-{agent_input.task_id}-a{agent_input.attempt}.json",
        )
        ev_record = ctx.artifact_store.create_evidence(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt_id=ctx.attempt_id,
            attempt=agent_input.attempt,
            evidence_type=EvidenceType.AUDIT_REPORT,
            artifact=artifact,
            result=EvidenceResult.WARN if conflict_paths else EvidenceResult.PASS,
            summary=f"Classified {len(classified)} workspace changes",
        )

        for norm_path, linked_task_id, ev_kind, conflict, obs in classified:
            ctype = (
                obs.change_type
                if isinstance(obs.change_type, FileChangeType)
                else FileChangeType(obs.change_type)
            )
            src_val = (
                obs.source.value if isinstance(obs.source, ChangeSource) else str(obs.source)
            )
            rec = ChangeRecord(
                id=new_entity_id("chg"),
                project_id=ctx.project_id,
                path=norm_path,
                previous_path=obs.previous_path,
                change_type=ctype,
                task_id=linked_task_id,
                association_evidence=cast(Any, ev_kind.value),
                source=cast(Any, src_val),
                diff_summary=obs.diff_summary[:4000] if obs.diff_summary else None,
                branch=obs.branch,
                commit_sha=obs.commit_sha,
                conflict_detected=conflict,
                detected_at=obs.detected_at,
            )
            validate_against_schema(
                dump_for_schema(rec, preserve_null_keys=("task_id",)),
                "shared-types/schemas/change-record.schema.json",
            )
            records.append(rec)
            reported_changes.append(
                ReportedChange(
                    path=norm_path,
                    type=ctype,
                    previous_path=obs.previous_path,
                    requires_approval=False,
                )
            )
            if conflict:
                findings.append(
                    NormalizedToolFinding(
                        tool="change_intelligence",
                        severity=Severity.HIGH,
                        category=FindingCategory.CONFLICT,
                        message=f"Overlapping concurrent edits detected on '{norm_path}'",
                        rule_id="change::overlapping_scope_conflict",
                        file=norm_path,
                        evidence_ref=artifact.artifact_ref,
                        reproducible=True,
                    )
                )

        if records:
            ctx.emitter.emit_change_detected(
                project_id=ctx.project_id,
                actor=Actor(kind=ActorKind.AGENT, name=self.agent_id.value),
                source=str(records[0].source),
                changes=[
                    {
                        "change_id": r.id,
                        "path": r.path,
                        "change_type": r.change_type.value,
                        "task_id": r.task_id,
                        "association_evidence": r.association_evidence,
                        "conflict_detected": r.conflict_detected,
                    }
                    for r in records
                ],
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                branch=records[0].branch,
                commit_sha=records[0].commit_sha,
            )

        ctx.extras["classified_change_records"] = records
        status = (
            AgentStatus.CONFLICT_DETECTED.value
            if conflict_paths
            else AgentStatus.COMPLETED_UNVERIFIED.value
        )
        handoffs: list[HandoffRequest] = []
        if not conflict_paths and records:
            handoffs.append(
                HandoffRequest(
                    target_agent=AgentIdentifier.TESTING,
                    reason="Classified workspace changes ready for sandboxed test verification",
                    context_refs=[artifact.artifact_ref],
                )
            )

        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=cast(Any, status),
            summary=(
                f"Classified {len(records)} changes; "
                f"{len(conflict_paths)} conflict(s) detected"
            ),
            changes=reported_changes,
            findings=findings,
            evidence=[
                EvidenceAttachment(
                    type=EvidenceType.AUDIT_REPORT,
                    ref=artifact.artifact_ref,
                    result=ev_record.result,
                    summary=ev_record.summary,
                )
            ],
            claims=[
                f"Classified {len(records)} change records using evidence-backed rules"
            ],
            handoff_requests=handoffs,
        )

    @staticmethod
    def _associate_with_evidence(
        *,
        norm_path: str,
        obs: ObservedChange,
        task_scopes: dict[str, list[str]],
    ) -> tuple[str | None, AssociationEvidence]:
        """Link a change to task_id ONLY with explicit evidence; else return unassigned."""
        if obs.developer_selected_task_id:
            return obs.developer_selected_task_id, AssociationEvidence.DEVELOPER_SELECTED
        if obs.agent_attempt_task_id:
            return obs.agent_attempt_task_id, AssociationEvidence.AGENT_ATTEMPT
        if obs.branch:
            match = _TASK_TOKEN_RE.search(obs.branch)
            if match:
                return match.group(1), AssociationEvidence.BRANCH_NAME

        matching_tasks = [
            tid for tid, globs in task_scopes.items() if matches_scope(norm_path, globs)
        ]
        if len(matching_tasks) == 1:
            return matching_tasks[0], AssociationEvidence.TASK_SCOPE

        return None, AssociationEvidence.UNASSIGNED
