"""Normalized tool finding -> persisted Finding mapper and store (P4-05)."""

from __future__ import annotations

import threading

from core.contracts import (
    AgentIdentifier,
    Evidence,
    FileRef,
    Finding,
    FindingStatus,
    NormalizedToolFinding,
    TypedRef,
    validate_against_schema,
)
from core.contracts.generated import FindingProposedFix
from core.contracts.helpers import dump_for_schema, new_entity_id, utc_now


class FindingStore:
    """In-memory authoritative Finding persistence store with certainty promotion guards."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._findings: dict[str, Finding] = {}

    def save(self, finding: Finding) -> Finding:
        validate_against_schema(
            dump_for_schema(finding),
            "shared-types/schemas/finding.schema.json",
        )
        with self._lock:
            self._findings[finding.id] = finding
        return finding

    def get(self, finding_id: str) -> Finding | None:
        with self._lock:
            return self._findings.get(finding_id)

    def promote_to_verified_fact(
        self,
        finding_id: str,
        *,
        auditor_caller: str,
        status: FindingStatus = FindingStatus.CONFIRMED,
    ) -> Finding:
        """Promote certainty to 'verified_fact' (auditor/verification engine only)."""
        if auditor_caller not in {"evidence_auditor", "verification-engine"}:
            raise PermissionError(
                f"Only evidence_auditor / verification-engine may set verified_fact, "
                f"not {auditor_caller!r}"
            )
        with self._lock:
            existing = self._findings.get(finding_id)
            if existing is None:
                raise KeyError(f"Finding '{finding_id}' not found")
            updated = existing.model_copy(
                update={
                    "certainty": "verified_fact",
                    "verified_by_auditor": True,
                    "status": status,
                    "updated_at": utc_now(),
                }
            )
            validate_against_schema(
                dump_for_schema(updated),
                "shared-types/schemas/finding.schema.json",
            )
            self._findings[finding_id] = updated
            return updated

    def update_status(self, finding_id: str, status: FindingStatus) -> Finding:
        with self._lock:
            existing = self._findings.get(finding_id)
            if existing is None:
                raise KeyError(f"Finding '{finding_id}' not found")
            updated = existing.model_copy(
                update={"status": status, "updated_at": utc_now()}
            )
            validate_against_schema(
                dump_for_schema(updated),
                "shared-types/schemas/finding.schema.json",
            )
            self._findings[finding_id] = updated
            return updated

    def list_findings(
        self,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        status: FindingStatus | str | None = None,
    ) -> list[Finding]:
        status_val = status.value if isinstance(status, FindingStatus) else status
        with self._lock:
            out: list[Finding] = []
            for f in self._findings.values():
                if project_id is not None and f.project_id != project_id:
                    continue
                if task_id is not None and f.task_id != task_id:
                    continue
                f_status = f.status.value if isinstance(f.status, FindingStatus) else f.status
                if status_val is not None and f_status != status_val:
                    continue
                out.append(f)
            return out


class FindingMapper:
    """Maps NormalizedToolFinding outputs into persisted Findings (starts unverified)."""

    def __init__(self, store: FindingStore) -> None:
        self.store = store

    def persist_normalized(
        self,
        *,
        normalized: NormalizedToolFinding,
        project_id: str,
        evidence: Evidence,
        task_id: str | None = None,
        attempt: int | None = None,
        agent: AgentIdentifier | str | None = None,
        proposed_diff_ref: TypedRef | None = None,
    ) -> Finding:
        """Convert normalized finding into Finding with certainty=agent_reported_unverified."""
        file_refs: list[FileRef] = list(normalized.file_refs or [])
        if normalized.file and not any(fr.path == normalized.file for fr in file_refs):
            file_refs.insert(
                0,
                FileRef(
                    path=normalized.file,
                    line=normalized.line,
                    end_line=normalized.end_line,
                    column=normalized.column,
                    end_column=normalized.end_column,
                ),
            )

        proposed_fix = (
            FindingProposedFix(
                description=normalized.proposed_fix,
                diff_ref=proposed_diff_ref,
                requires_approval=True,
            )
            if normalized.proposed_fix
            else None
        )
        now = utc_now()
        agent_enum = (
            agent
            if (agent is None or isinstance(agent, AgentIdentifier))
            else AgentIdentifier(agent)
        )
        finding = Finding(
            id=new_entity_id("fnd"),
            project_id=project_id,
            task_id=task_id,
            attempt=attempt,
            category=normalized.category,
            severity=normalized.severity,
            status=FindingStatus.OPEN,
            title=normalized.rule_id or f"{normalized.tool} finding",
            message=normalized.message,
            tool=normalized.tool,
            agent=agent_enum,
            rule_id=normalized.rule_id,
            evidence_id=evidence.id,
            evidence_ref=normalized.evidence_ref or evidence.artifact_ref,
            file_refs=file_refs,
            reproducible=normalized.reproducible,
            reproduction_steps=list(normalized.reproduction_steps or []),
            proposed_fix=proposed_fix,
            certainty="agent_reported_unverified",
            verified_by_auditor=False,
            created_at=now,
            updated_at=now,
        )
        return self.store.save(finding)
