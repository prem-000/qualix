"""Contract schema validation, P1-02 negative invariant tests, G-01/G-03, and OpenAPI parity."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from apps.api.main import create_app
from core.contracts import (
    SchemaValidationError,
    validate_against_schema,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_codegen_has_no_drift() -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "codegen_models.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_agent_output_rejects_verified_status() -> None:
    bad_output = {
        "task_id": "TASK-001",
        "attempt": 1,
        "status": "verified",
        "summary": "Claiming verified directly",
        "changes": [],
        "findings": [],
        "evidence": [],
        "claims": ["done"],
    }
    with pytest.raises(SchemaValidationError):
        validate_against_schema(bad_output, "shared-types/schemas/agent-output.schema.json")


def test_task_verified_without_evidence_rejected_by_schema() -> None:
    bad_task = {
        "id": "TASK-001",
        "project_id": "proj_1",
        "name": "Auth task",
        "status": "Verified",
        "priority": "high",
        "owner": "implementation",
        "scope": ["apps/api/**"],
        "acceptance_criteria": ["Login returns 200"],
        "evidence_refs": [],
        "version": 2,
    }
    with pytest.raises(SchemaValidationError):
        validate_against_schema(bad_task, "shared-types/schemas/task.schema.json")


def test_task_without_required_planning_fields_rejected() -> None:
    bad_task = {
        "id": "TASK-001",
        "project_id": "proj_1",
        "name": "Auth task",
        "status": "Planned",
        "priority": "high",
        "owner": "",
        "scope": [],
        "acceptance_criteria": [],
        "version": 1,
    }
    with pytest.raises(SchemaValidationError):
        validate_against_schema(bad_task, "shared-types/schemas/task.schema.json")


def test_g01_task_transition_allows_inprogress_to_ready_and_rejects_illegal() -> None:
    validate_against_schema(
        {"from_status": "InProgress", "to_status": "Ready"},
        "shared-types/schemas/task.schema.json",
        fragment="/$defs/TaskTransition",
    )
    with pytest.raises(SchemaValidationError):
        validate_against_schema(
            {"from_status": "Planned", "to_status": "Verified"},
            "shared-types/schemas/task.schema.json",
            fragment="/$defs/TaskTransition",
        )


def test_g03_approval_schema_supports_plan_approval_and_rework() -> None:
    for action_type in ("plan_approval", "plan_rework", "model_consent_granted"):
        validate_against_schema(
            {
                "subject_ref": "plan:proj_1-v1",
                "action_type": action_type,
                "decision": "approve",
            },
            "api-contracts/schemas/approval.schema.json",
            fragment="/$defs/RecordApprovalRequest",
        )


def test_event_invariants_attempt_retry_and_agent_scope() -> None:
    bad_retry = {
        "id": "evt_1",
        "project_id": "proj_1",
        "sequence": 1,
        "type": "attempt.retry",
        "occurred_at": "2026-01-15T10:00:00Z",
        "task_id": "TASK-001",
        "attempt": 1,
        "actor": {"kind": "system", "name": "task-scheduler"},
        "payload": {
            "previous_attempt": 1,
            "new_attempt": 2,
            "agent": "implementation",
            "reason": "Retry",
        },
        "schema_version": 1,
    }
    with pytest.raises(SchemaValidationError):
        validate_against_schema(bad_retry, "event-schemas/schemas/event.schema.json")

    bad_agent_event = {
        "id": "evt_2",
        "project_id": "proj_1",
        "sequence": 2,
        "type": "agent.assigned",
        "occurred_at": "2026-01-15T10:00:00Z",
        "task_id": None,
        "attempt": None,
        "actor": {"kind": "system", "name": "task-scheduler"},
        "payload": {"agent": "implementation", "allowed_tools": ["fs.read"]},
        "schema_version": 1,
    }
    with pytest.raises(SchemaValidationError):
        validate_against_schema(bad_agent_event, "event-schemas/schemas/event.schema.json")


def test_chat_grounding_and_finding_invariants() -> None:
    bad_chat = {
        "answer_id": "ans_1",
        "project_id": "proj_1",
        "answer": "Verified",
        "segments": [{"text": "Tests pass", "certainty": "verified_fact", "record_refs": []}],
        "citations": [],
        "grounded_at": "2026-01-15T10:00:00Z",
        "private_ide_chat_accessed": False,
    }
    with pytest.raises(SchemaValidationError):
        validate_against_schema(
            bad_chat, "api-contracts/schemas/chat.schema.json", fragment="/$defs/ChatResponse"
        )

    bad_finding = {
        "id": "fnd_1",
        "project_id": "proj_1",
        "category": "testing",
        "severity": "high",
        "status": "open",
        "message": "Missing evidence_id",
        "file_refs": [],
        "certainty": "agent_reported_unverified",
    }
    with pytest.raises(SchemaValidationError):
        validate_against_schema(bad_finding, "shared-types/schemas/finding.schema.json")


def test_served_fastapi_paths_cover_phase2_and_phase3_openapi() -> None:
    openapi_spec = yaml.safe_load(
        (REPO_ROOT / "packages" / "api-contracts" / "openapi.yaml").read_text(encoding="utf-8")
    )
    app = create_app()
    served_openapi = app.openapi()
    served_paths = served_openapi["paths"]

    missing: list[str] = []
    for path, methods in openapi_spec["paths"].items():
        full_path = f"/api/v1{path}"
        if full_path not in served_paths:
            missing.append(full_path)
            continue
        for method in methods:
            if method.lower() not in served_paths[full_path]:
                missing.append(f"{method.upper()} {full_path}")

    assert not missing, f"Missing OpenAPI routes/methods: {missing}"
