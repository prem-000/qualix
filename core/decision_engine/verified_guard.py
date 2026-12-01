"""Server-side Verified guard (P3-04) restricting Verified transitions to the Verification Engine."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import Actor, ActorKind, EvidenceResult
from core.project_state.errors import InvalidTransitionError, UnauthorizedVerificationError
from core.project_state.models import EvidenceORM

_AUTHORITY_SEAL = object()


class VerificationAuthority:
    """Capability token proving the caller is the server-side Verification Engine."""

    def __init__(self, *, seal: object, auditor_name: str = "verification-engine") -> None:
        if seal is not _AUTHORITY_SEAL:
            raise UnauthorizedVerificationError(
                "VerificationAuthority may only be issued by the Verification Engine."
            )
        self._seal = seal
        self.auditor_name = auditor_name
        self.actor = Actor(kind=ActorKind.SYSTEM, name="verification-engine")

    def is_valid(self) -> bool:
        return self._seal is _AUTHORITY_SEAL


def issue_verification_authority(auditor_name: str = "verification-engine") -> VerificationAuthority:
    """Internal factory for Verification Engine components."""
    return VerificationAuthority(seal=_AUTHORITY_SEAL, auditor_name=auditor_name)


def assert_verified_allowed(
    session: Session,
    *,
    project_id: str,
    task_id: str,
    actor: Actor,
    authority: VerificationAuthority | None,
    evidence_refs: list[str],
) -> list[str]:
    """Enforce P3-04: only the Verification Engine may set Verified, with >= 1 evidence_refs."""
    if authority is None or not isinstance(authority, VerificationAuthority) or not authority.is_valid():
        raise UnauthorizedVerificationError(
            "Only the server-side Verification Engine may mark a task Verified."
        )
    if actor.kind != ActorKind.SYSTEM or actor.name != "verification-engine":
        raise UnauthorizedVerificationError(
            f"Actor {actor.kind.value}:{actor.name} is not authorized to set Verified."
        )

    cleaned_refs = list(dict.fromkeys(ref for ref in evidence_refs if isinstance(ref, str) and ref))
    if len(cleaned_refs) < 1:
        raise InvalidTransitionError(
            "Task cannot transition to Verified without at least one evidence_ref.",
            field="evidence_refs",
        )

    rows = list(
        session.execute(
            select(EvidenceORM).where(
                EvidenceORM.project_id == project_id,
                EvidenceORM.task_id == task_id,
                EvidenceORM.id.in_(cleaned_refs),
            )
        ).scalars()
    )
    found_ids = {row.id for row in rows}
    missing = [ref for ref in cleaned_refs if ref not in found_ids]
    if missing:
        raise InvalidTransitionError(
            f"Verified requires persisted Evidence records for this task; missing: {missing}",
            field="evidence_refs",
        )

    audited_passing = [
        row
        for row in rows
        if row.verified_by_auditor and row.result == EvidenceResult.PASS.value
    ]
    if not audited_passing:
        raise InvalidTransitionError(
            "Verified requires at least one auditor-confirmed passing Evidence record.",
            field="evidence_refs",
        )

    return cleaned_refs
