"""Protected, write-once artifact storage with SHA-256 verification and Evidence factory."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.contracts import (
    Evidence,
    EvidenceResult,
    EvidenceType,
    validate_against_schema,
)
from core.contracts.helpers import (
    ENTITY_ID_PATTERN,
    dump_for_schema,
    new_entity_id,
    utc_now,
    utc_now_iso,
)


class ArtifactNotFoundError(FileNotFoundError):
    """Raised when a requested artifact reference does not exist in the protected store."""


class ArtifactImmutableError(FileExistsError):
    """Raised when attempting to overwrite an existing immutable artifact."""


class ArtifactTamperedError(ValueError):
    """Raised when stored artifact bytes do not match their recorded SHA-256 digest."""


@dataclass(frozen=True)
class StoredArtifact:
    artifact_id: str
    artifact_ref: str
    checksum_sha256: str
    size_bytes: int
    filename: str
    content_type: str
    created_at: str
    storage_path: Path


class ProtectedArtifactStore:
    """Write-once artifact store backed by a protected dir separate from untrusted workspaces."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._evidence_by_id: dict[str, Evidence] = {}

    @staticmethod
    def _extract_id(artifact_ref_or_id: str) -> str:
        raw_id = (
            artifact_ref_or_id.split(":", 1)[1]
            if artifact_ref_or_id.startswith("artifact:")
            else artifact_ref_or_id
        )
        if not re.fullmatch(ENTITY_ID_PATTERN, raw_id):
            raise ValueError(f"Invalid artifact id '{raw_id}'")
        return raw_id

    @staticmethod
    def _sanitize_filename(filename: str) -> str:
        clean = Path(filename).name
        if not clean or clean in {".", ".."}:
            return "artifact.bin"
        return re.sub(r"[^A-Za-z0-9._-]", "_", clean)

    def _artifact_dir(self, artifact_id: str) -> Path:
        target = (self.root_dir / artifact_id).resolve()
        if target.parent != self.root_dir:
            raise ValueError("Path escape blocked")
        return target

    def store_bytes(
        self,
        data: bytes,
        *,
        artifact_id: str | None = None,
        filename: str = "artifact.bin",
        content_type: str = "application/octet-stream",
        metadata: dict[str, Any] | None = None,
    ) -> StoredArtifact:
        """Persist immutable bytes and compute a SHA-256 checksum."""
        aid = self._extract_id(artifact_id or new_entity_id("art"))
        safe_name = self._sanitize_filename(filename)
        checksum = hashlib.sha256(data).hexdigest()
        created_at = utc_now_iso()

        with self._lock:
            adir = self._artifact_dir(aid)
            if adir.exists():
                raise ArtifactImmutableError(f"Artifact '{aid}' already exists and is immutable")
            adir.mkdir(parents=True, exist_ok=False)
            blob_path = adir / safe_name
            blob_path.write_bytes(data)

            meta = {
                "artifact_id": aid,
                "artifact_ref": f"artifact:{aid}",
                "checksum_sha256": checksum,
                "size_bytes": len(data),
                "filename": safe_name,
                "content_type": content_type,
                "created_at": created_at,
                "metadata": metadata or {},
            }
            (adir / "manifest.json").write_text(
                json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8"
            )

        return StoredArtifact(
            artifact_id=aid,
            artifact_ref=f"artifact:{aid}",
            checksum_sha256=checksum,
            size_bytes=len(data),
            filename=safe_name,
            content_type=content_type,
            created_at=created_at,
            storage_path=blob_path,
        )

    def store_text(
        self,
        text: str,
        *,
        artifact_id: str | None = None,
        filename: str = "output.log",
        content_type: str = "text/plain; charset=utf-8",
        metadata: dict[str, Any] | None = None,
    ) -> StoredArtifact:
        return self.store_bytes(
            text.encode("utf-8"),
            artifact_id=artifact_id,
            filename=filename,
            content_type=content_type,
            metadata=metadata,
        )

    def store_json(
        self,
        obj: Any,
        *,
        artifact_id: str | None = None,
        filename: str = "report.json",
        metadata: dict[str, Any] | None = None,
    ) -> StoredArtifact:
        return self.store_bytes(
            json.dumps(obj, indent=2, sort_keys=True).encode("utf-8"),
            artifact_id=artifact_id,
            filename=filename,
            content_type="application/json",
            metadata=metadata,
        )

    def store_file(
        self,
        source_path: Path,
        *,
        artifact_id: str | None = None,
        content_type: str = "application/octet-stream",
        metadata: dict[str, Any] | None = None,
    ) -> StoredArtifact:
        src = Path(source_path)
        if not src.is_file():
            raise ArtifactNotFoundError(f"Source file not found: {src}")
        return self.store_bytes(
            src.read_bytes(),
            artifact_id=artifact_id,
            filename=src.name,
            content_type=content_type,
            metadata=metadata,
        )

    def get_manifest(self, artifact_ref_or_id: str) -> StoredArtifact:
        aid = self._extract_id(artifact_ref_or_id)
        adir = self._artifact_dir(aid)
        manifest_path = adir / "manifest.json"
        if not manifest_path.is_file():
            raise ArtifactNotFoundError(f"Artifact '{artifact_ref_or_id}' not found")
        meta = json.loads(manifest_path.read_text(encoding="utf-8"))
        return StoredArtifact(
            artifact_id=meta["artifact_id"],
            artifact_ref=meta["artifact_ref"],
            checksum_sha256=meta["checksum_sha256"],
            size_bytes=meta["size_bytes"],
            filename=meta["filename"],
            content_type=meta["content_type"],
            created_at=meta["created_at"],
            storage_path=adir / meta["filename"],
        )

    def get_metadata(self, artifact_ref_or_id: str) -> StoredArtifact:
        """Return stored artifact manifest metadata (alias for get_manifest)."""
        return self.get_manifest(artifact_ref_or_id)

    def read_bytes(self, artifact_ref_or_id: str) -> bytes:
        """Read artifact bytes after verifying SHA-256 integrity."""
        manifest = self.get_manifest(artifact_ref_or_id)
        if not manifest.storage_path.is_file():
            raise ArtifactNotFoundError(f"Artifact payload missing for '{artifact_ref_or_id}'")
        data = manifest.storage_path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if actual != manifest.checksum_sha256:
            raise ArtifactTamperedError(
                f"Checksum mismatch for {manifest.artifact_ref}: "
                f"expected {manifest.checksum_sha256}, got {actual}"
            )
        return data

    def read_text(self, artifact_ref_or_id: str) -> str:
        return self.read_bytes(artifact_ref_or_id).decode("utf-8", errors="replace")

    def verify_integrity(
        self, artifact_ref_or_id: str, expected_sha256: str | None = None
    ) -> bool:
        """Return True iff artifact exists and matches manifest and optional expected digest."""
        try:
            manifest = self.get_manifest(artifact_ref_or_id)
            if expected_sha256 is not None and manifest.checksum_sha256 != expected_sha256:
                return False
            self.read_bytes(artifact_ref_or_id)
            return True
        except (ArtifactNotFoundError, ArtifactTamperedError, ValueError):
            return False

    def create_evidence(
        self,
        *,
        project_id: str,
        task_id: str,
        attempt_id: str,
        attempt: int,
        evidence_type: EvidenceType | str,
        artifact: StoredArtifact,
        result: EvidenceResult | str,
        tool: str | None = None,
        summary: str | None = None,
        metadata: dict[str, Any] | None = None,
        evidence_id: str | None = None,
    ) -> Evidence:
        """Create and persist a schema-valid Evidence record (always starts unverified)."""
        ev_type = EvidenceType(evidence_type) if isinstance(evidence_type, str) else evidence_type
        ev_res = EvidenceResult(result) if isinstance(result, str) else result
        ev = Evidence(
            id=evidence_id or new_entity_id("ev"),
            project_id=project_id,
            task_id=task_id,
            attempt_id=attempt_id,
            attempt=attempt,
            type=ev_type,
            artifact_ref=artifact.artifact_ref,
            result=ev_res,
            tool=tool,
            summary=summary,
            verified_by_auditor=False,
            checksum_sha256=artifact.checksum_sha256,
            created_at=utc_now(),
            metadata=metadata or {},
        )
        validate_against_schema(
            dump_for_schema(ev),
            "shared-types/schemas/evidence.schema.json",
        )
        with self._lock:
            self._evidence_by_id[ev.id] = ev
        return ev

    def get_evidence(self, evidence_id: str) -> Evidence | None:
        with self._lock:
            return self._evidence_by_id.get(evidence_id)

    def mark_evidence_verified(
        self, evidence_id: str, *, auditor_verified: bool = True
    ) -> Evidence:
        """Called exclusively by Verification Engine / Evidence Auditor after verification."""
        with self._lock:
            ev = self._evidence_by_id.get(evidence_id)
            if ev is None:
                raise ArtifactNotFoundError(f"Evidence '{evidence_id}' not found")
            if not self.verify_integrity(ev.artifact_ref, ev.checksum_sha256):
                raise ArtifactTamperedError(
                    f"Cannot mark evidence '{evidence_id}' verified: artifact integrity failed"
                )
            updated = ev.model_copy(update={"verified_by_auditor": auditor_verified})
            self._evidence_by_id[evidence_id] = updated
            return updated

    def list_evidence_for_task(self, task_id: str) -> list[Evidence]:
        with self._lock:
            return [e for e in self._evidence_by_id.values() if e.task_id == task_id]
