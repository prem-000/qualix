"""Contract schema fixture tests & negative invariant suite (P1-01, P1-02)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import ValidationError

from scripts.contracts.validate_schemas import (
    ROOT_DIR,
    discover_schema_files,
    make_validator,
    validate_all_contracts,
)

# Mapping from (fixture_rel_path, schema_rel_path, optional_$def, expected_valid)
FIXTURE_CASES: list[tuple[str, str, str | None, bool]] = [
    # shared-types: common.schema.json
    ("packages/shared-types/fixtures/common/valid-actor.json", "packages/shared-types/schemas/common.schema.json", "Actor", True),
    ("packages/shared-types/fixtures/common/invalid-actor.json", "packages/shared-types/schemas/common.schema.json", "Actor", False),
    # shared-types: task.schema.json
    ("packages/shared-types/fixtures/task/valid-planned.json", "packages/shared-types/schemas/task.schema.json", None, True),
    ("packages/shared-types/fixtures/task/valid-verified.json", "packages/shared-types/schemas/task.schema.json", None, True),
    ("packages/shared-types/fixtures/task/invalid-verified-no-evidence.json", "packages/shared-types/schemas/task.schema.json", None, False),
    ("packages/shared-types/fixtures/task/invalid-verified-missing-evidence-key.json", "packages/shared-types/schemas/task.schema.json", None, False),
    ("packages/shared-types/fixtures/task/invalid-missing-owner.json", "packages/shared-types/schemas/task.schema.json", None, False),
    ("packages/shared-types/fixtures/task/invalid-empty-scope.json", "packages/shared-types/schemas/task.schema.json", None, False),
    ("packages/shared-types/fixtures/task/invalid-empty-criteria.json", "packages/shared-types/schemas/task.schema.json", None, False),
    ("packages/shared-types/fixtures/task/valid-task-dependency.json", "packages/shared-types/schemas/task.schema.json", "TaskDependency", True),
    ("packages/shared-types/fixtures/task/invalid-task-dependency.json", "packages/shared-types/schemas/task.schema.json", "TaskDependency", False),
    ("packages/shared-types/fixtures/task/valid-task-transition.json", "packages/shared-types/schemas/task.schema.json", "TaskTransition", True),
    ("packages/shared-types/fixtures/task/invalid-task-transition.json", "packages/shared-types/schemas/task.schema.json", "TaskTransition", False),
    # shared-types: attempt, evidence, change-record, finding, normalized-finding, agent-input, agent-output
    ("packages/shared-types/fixtures/attempt/valid.json", "packages/shared-types/schemas/attempt.schema.json", None, True),
    ("packages/shared-types/fixtures/attempt/invalid-attempt-zero.json", "packages/shared-types/schemas/attempt.schema.json", None, False),
    ("packages/shared-types/fixtures/evidence/valid.json", "packages/shared-types/schemas/evidence.schema.json", None, True),
    ("packages/shared-types/fixtures/evidence/invalid-bad-checksum.json", "packages/shared-types/schemas/evidence.schema.json", None, False),
    ("packages/shared-types/fixtures/change-record/valid-assigned.json", "packages/shared-types/schemas/change-record.schema.json", None, True),
    ("packages/shared-types/fixtures/change-record/valid-unassigned.json", "packages/shared-types/schemas/change-record.schema.json", None, True),
    ("packages/shared-types/fixtures/change-record/invalid-path-traversal.json", "packages/shared-types/schemas/change-record.schema.json", None, False),
    ("packages/shared-types/fixtures/finding/valid.json", "packages/shared-types/schemas/finding.schema.json", None, True),
    ("packages/shared-types/fixtures/finding/invalid-missing-evidence-id.json", "packages/shared-types/schemas/finding.schema.json", None, False),
    ("packages/shared-types/fixtures/finding/invalid-missing-file-refs.json", "packages/shared-types/schemas/finding.schema.json", None, False),
    ("packages/shared-types/fixtures/finding/invalid-missing-certainty.json", "packages/shared-types/schemas/finding.schema.json", None, False),
    ("packages/shared-types/fixtures/normalized-finding/valid.json", "packages/shared-types/schemas/normalized-finding.schema.json", None, True),
    ("packages/shared-types/fixtures/normalized-finding/invalid-missing-evidence-ref.json", "packages/shared-types/schemas/normalized-finding.schema.json", None, False),
    ("packages/shared-types/fixtures/agent-input/valid.json", "packages/shared-types/schemas/agent-input.schema.json", None, True),
    ("packages/shared-types/fixtures/agent-input/invalid-empty-scope.json", "packages/shared-types/schemas/agent-input.schema.json", None, False),
    ("packages/shared-types/fixtures/agent-input/invalid-empty-criteria.json", "packages/shared-types/schemas/agent-input.schema.json", None, False),
    ("packages/shared-types/fixtures/agent-output/valid-completed-unverified.json", "packages/shared-types/schemas/agent-output.schema.json", None, True),
    ("packages/shared-types/fixtures/agent-output/valid-timed-out.json", "packages/shared-types/schemas/agent-output.schema.json", None, True),
    ("packages/shared-types/fixtures/agent-output/invalid-status-verified.json", "packages/shared-types/schemas/agent-output.schema.json", None, False),
    # shared-types: project.schema.json
    ("packages/shared-types/fixtures/project/valid-project.json", "packages/shared-types/schemas/project.schema.json", "Project", True),
    ("packages/shared-types/fixtures/project/invalid-project.json", "packages/shared-types/schemas/project.schema.json", "Project", False),
    ("packages/shared-types/fixtures/project/valid-requirement.json", "packages/shared-types/schemas/project.schema.json", "Requirement", True),
    ("packages/shared-types/fixtures/project/invalid-requirement.json", "packages/shared-types/schemas/project.schema.json", "Requirement", False),
    ("packages/shared-types/fixtures/project/valid-decision.json", "packages/shared-types/schemas/project.schema.json", "Decision", True),
    ("packages/shared-types/fixtures/project/invalid-decision.json", "packages/shared-types/schemas/project.schema.json", "Decision", False),
    ("packages/shared-types/fixtures/project/valid-approval.json", "packages/shared-types/schemas/project.schema.json", "Approval", True),
    ("packages/shared-types/fixtures/project/invalid-approval.json", "packages/shared-types/schemas/project.schema.json", "Approval", False),
    ("packages/shared-types/fixtures/project/valid-audit-log.json", "packages/shared-types/schemas/project.schema.json", "AuditLog", True),
    ("packages/shared-types/fixtures/project/invalid-audit-log.json", "packages/shared-types/schemas/project.schema.json", "AuditLog", False),
    ("packages/shared-types/fixtures/project/valid-plan-revision.json", "packages/shared-types/schemas/project.schema.json", "PlanRevision", True),
    ("packages/shared-types/fixtures/project/invalid-plan-revision.json", "packages/shared-types/schemas/project.schema.json", "PlanRevision", False),
    # event-schemas: envelope & events
    ("packages/event-schemas/fixtures/event-envelope/valid.json", "packages/event-schemas/schemas/event-envelope.schema.json", None, True),
    ("packages/event-schemas/fixtures/event-envelope/invalid-sequence-zero.json", "packages/event-schemas/schemas/event-envelope.schema.json", None, False),
    ("packages/event-schemas/fixtures/event/valid-plan-revised.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-task-status-changed.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-task-next-selected.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-agent-assigned.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-agent-started.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-tool-started.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-tool-finished.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-change-detected.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-approval-requested.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-approval-recorded.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-agent-handoff.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-agent-finished.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-verification-started.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-verification-failed.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-attempt-retry.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-verification-passed.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/valid-evidence-submitted.json", "packages/event-schemas/schemas/event.schema.json", None, True),
    ("packages/event-schemas/fixtures/event/invalid-attempt-retry-below-2.json", "packages/event-schemas/schemas/event.schema.json", None, False),
    ("packages/event-schemas/fixtures/event/invalid-agent-assigned-missing-task-id.json", "packages/event-schemas/schemas/event.schema.json", None, False),
    ("packages/event-schemas/fixtures/event/invalid-agent-started-missing-attempt.json", "packages/event-schemas/schemas/event.schema.json", None, False),
    ("packages/event-schemas/fixtures/event/invalid-tool-started-missing-task-id.json", "packages/event-schemas/schemas/event.schema.json", None, False),
    ("packages/event-schemas/fixtures/event/invalid-verification-passed-missing-attempt.json", "packages/event-schemas/schemas/event.schema.json", None, False),
    ("packages/event-schemas/fixtures/event/invalid-unknown-type.json", "packages/event-schemas/schemas/event.schema.json", None, False),
    # event-schemas: all 16 payload invalid fixtures
    ("packages/event-schemas/fixtures/payloads/invalid-agent-assigned.json", "packages/event-schemas/schemas/payloads/agent-assigned.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-agent-started.json", "packages/event-schemas/schemas/payloads/agent-started.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-tool-started.json", "packages/event-schemas/schemas/payloads/tool-started.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-tool-finished.json", "packages/event-schemas/schemas/payloads/tool-finished.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-agent-handoff.json", "packages/event-schemas/schemas/payloads/agent-handoff.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-agent-finished.json", "packages/event-schemas/schemas/payloads/agent-finished.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-verification-started.json", "packages/event-schemas/schemas/payloads/verification-started.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-verification-passed.json", "packages/event-schemas/schemas/payloads/verification-passed.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-verification-failed.json", "packages/event-schemas/schemas/payloads/verification-failed.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-attempt-retry.json", "packages/event-schemas/schemas/payloads/attempt-retry.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-task-status-changed.json", "packages/event-schemas/schemas/payloads/task-status-changed.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-task-next-selected.json", "packages/event-schemas/schemas/payloads/task-next-selected.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-change-detected.json", "packages/event-schemas/schemas/payloads/change-detected.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-approval-requested.json", "packages/event-schemas/schemas/payloads/approval-requested.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-approval-recorded.json", "packages/event-schemas/schemas/payloads/approval-recorded.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-plan-revised.json", "packages/event-schemas/schemas/payloads/plan-revised.schema.json", None, False),
    ("packages/event-schemas/fixtures/payloads/invalid-evidence-submitted.json", "packages/event-schemas/schemas/payloads/evidence-submitted.schema.json", None, False),
    # api-contracts
    ("packages/api-contracts/fixtures/auth/valid-login.json", "packages/api-contracts/schemas/auth.schema.json", "LoginRequest", True),
    ("packages/api-contracts/fixtures/auth/invalid-login.json", "packages/api-contracts/schemas/auth.schema.json", "LoginRequest", False),
    ("packages/api-contracts/fixtures/auth/valid-refresh.json", "packages/api-contracts/schemas/auth.schema.json", "RefreshRequest", True),
    ("packages/api-contracts/fixtures/auth/invalid-refresh.json", "packages/api-contracts/schemas/auth.schema.json", "RefreshRequest", False),
    ("packages/api-contracts/fixtures/auth/valid-token.json", "packages/api-contracts/schemas/auth.schema.json", "TokenResponse", True),
    ("packages/api-contracts/fixtures/auth/invalid-token.json", "packages/api-contracts/schemas/auth.schema.json", "TokenResponse", False),
    ("packages/api-contracts/fixtures/project/valid-register.json", "packages/api-contracts/schemas/project.schema.json", "RegisterProjectRequest", True),
    ("packages/api-contracts/fixtures/project/invalid-register.json", "packages/api-contracts/schemas/project.schema.json", "RegisterProjectRequest", False),
    ("packages/api-contracts/fixtures/project/valid-summary.json", "packages/api-contracts/schemas/project.schema.json", "ProjectSummaryResponse", True),
    ("packages/api-contracts/fixtures/project/invalid-summary.json", "packages/api-contracts/schemas/project.schema.json", "ProjectSummaryResponse", False),
    ("packages/api-contracts/fixtures/workspace-changes/valid-sync-request.json", "packages/api-contracts/schemas/workspace-changes.schema.json", "SyncChangesRequest", True),
    ("packages/api-contracts/fixtures/workspace-changes/invalid-empty-changes.json", "packages/api-contracts/schemas/workspace-changes.schema.json", "SyncChangesRequest", False),
    ("packages/api-contracts/fixtures/workspace-changes/valid-sync-response.json", "packages/api-contracts/schemas/workspace-changes.schema.json", "SyncChangesResponse", True),
    ("packages/api-contracts/fixtures/workspace-changes/invalid-sync-response.json", "packages/api-contracts/schemas/workspace-changes.schema.json", "SyncChangesResponse", False),
    ("packages/api-contracts/fixtures/plan/valid.json", "packages/api-contracts/schemas/plan.schema.json", None, True),
    ("packages/api-contracts/fixtures/plan/invalid.json", "packages/api-contracts/schemas/plan.schema.json", None, False),
    ("packages/api-contracts/fixtures/task-detail/valid.json", "packages/api-contracts/schemas/task-detail.schema.json", None, True),
    ("packages/api-contracts/fixtures/task-detail/invalid.json", "packages/api-contracts/schemas/task-detail.schema.json", None, False),
    ("packages/api-contracts/fixtures/approval/valid-request.json", "packages/api-contracts/schemas/approval.schema.json", "RecordApprovalRequest", True),
    ("packages/api-contracts/fixtures/approval/invalid-request.json", "packages/api-contracts/schemas/approval.schema.json", "RecordApprovalRequest", False),
    ("packages/api-contracts/fixtures/approval/valid-response.json", "packages/api-contracts/schemas/approval.schema.json", "ApprovalResponse", True),
    ("packages/api-contracts/fixtures/approval/invalid-response.json", "packages/api-contracts/schemas/approval.schema.json", "ApprovalResponse", False),
    ("packages/api-contracts/fixtures/findings-response/valid.json", "packages/api-contracts/schemas/findings-response.schema.json", None, True),
    ("packages/api-contracts/fixtures/findings-response/invalid.json", "packages/api-contracts/schemas/findings-response.schema.json", None, False),
    ("packages/api-contracts/fixtures/error-response/valid.json", "packages/api-contracts/schemas/error-response.schema.json", None, True),
    ("packages/api-contracts/fixtures/error-response/invalid.json", "packages/api-contracts/schemas/error-response.schema.json", None, False),
    ("packages/api-contracts/fixtures/chat/valid-request.json", "packages/api-contracts/schemas/chat.schema.json", "ChatRequest", True),
    ("packages/api-contracts/fixtures/chat/invalid-request.json", "packages/api-contracts/schemas/chat.schema.json", "ChatRequest", False),
    ("packages/api-contracts/fixtures/chat/valid-response.json", "packages/api-contracts/schemas/chat.schema.json", "ChatResponse", True),
    ("packages/api-contracts/fixtures/chat/invalid-verified-fact-without-refs.json", "packages/api-contracts/schemas/chat.schema.json", "ChatResponse", False),
    ("packages/api-contracts/fixtures/chat/invalid-private-ide-chat-accessed-true.json", "packages/api-contracts/schemas/chat.schema.json", "ChatResponse", False),
    # api-contracts: endpoints.schema.json (G-02)
    ("packages/api-contracts/fixtures/endpoints/valid-revoke-token-request.json", "packages/api-contracts/schemas/endpoints.schema.json", "RevokeTokenRequest", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-revoke-token-request.json", "packages/api-contracts/schemas/endpoints.schema.json", "RevokeTokenRequest", False),
    ("packages/api-contracts/fixtures/endpoints/valid-revoke-token-response.json", "packages/api-contracts/schemas/endpoints.schema.json", "RevokeTokenResponse", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-revoke-token-response.json", "packages/api-contracts/schemas/endpoints.schema.json", "RevokeTokenResponse", False),
    ("packages/api-contracts/fixtures/endpoints/valid-project-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "ProjectListResponse", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-project-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "ProjectListResponse", False),
    ("packages/api-contracts/fixtures/endpoints/valid-plan-action.json", "packages/api-contracts/schemas/endpoints.schema.json", "PlanActionRequest", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-plan-action.json", "packages/api-contracts/schemas/endpoints.schema.json", "PlanActionRequest", False),
    ("packages/api-contracts/fixtures/endpoints/valid-task-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "TaskListResponse", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-task-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "TaskListResponse", False),
    ("packages/api-contracts/fixtures/endpoints/valid-approval-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "ApprovalListResponse", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-approval-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "ApprovalListResponse", False),
    ("packages/api-contracts/fixtures/endpoints/valid-artifact-detail.json", "packages/api-contracts/schemas/endpoints.schema.json", "ArtifactDetailResponse", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-artifact-detail.json", "packages/api-contracts/schemas/endpoints.schema.json", "ArtifactDetailResponse", False),
    ("packages/api-contracts/fixtures/endpoints/valid-event-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "EventListResponse", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-event-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "EventListResponse", False),
    ("packages/api-contracts/fixtures/endpoints/valid-change-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "ChangeListResponse", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-change-list.json", "packages/api-contracts/schemas/endpoints.schema.json", "ChangeListResponse", False),
    ("packages/api-contracts/fixtures/endpoints/valid-update-settings.json", "packages/api-contracts/schemas/endpoints.schema.json", "UpdateSettingsRequest", True),
    ("packages/api-contracts/fixtures/endpoints/invalid-update-settings.json", "packages/api-contracts/schemas/endpoints.schema.json", "UpdateSettingsRequest", False),
]

EVENT_PAYLOAD_NAMES = [
    "agent-assigned",
    "agent-started",
    "tool-started",
    "tool-finished",
    "agent-handoff",
    "agent-finished",
    "verification-started",
    "verification-passed",
    "verification-failed",
    "attempt-retry",
    "task-status-changed",
    "task-next-selected",
    "change-detected",
    "approval-requested",
    "approval-recorded",
    "plan-revised",
    "evidence-submitted",
]


def _load_json(rel_path: str) -> Any:
    return json.loads((ROOT_DIR / rel_path).read_text(encoding="utf-8"))


def test_meta_validation_and_strict_lint_pass() -> None:
    """P1-01: all schemas meta-validate against Draft 2020-12, resolve $refs, and pass strict lint."""
    count, errors = validate_all_contracts(ROOT_DIR)
    assert count == 39
    assert errors == [], f"Validation errors: {errors}"


def test_every_schema_has_valid_and_invalid_fixtures() -> None:
    """P1-02: ensure 100% of .schema.json files have both valid and invalid test coverage."""
    all_schemas = {p.relative_to(ROOT_DIR).as_posix() for p in discover_schema_files()}
    valid_covered = {s for _, s, _, is_valid in FIXTURE_CASES if is_valid}
    invalid_covered = {s for _, s, _, is_valid in FIXTURE_CASES if not is_valid}

    # Payload valid fixtures are extracted from each valid full event fixture.
    for name in EVENT_PAYLOAD_NAMES:
        valid_covered.add(f"packages/event-schemas/schemas/payloads/{name}.schema.json")

    assert all_schemas == valid_covered, f"Missing valid fixtures for: {all_schemas - valid_covered}"
    assert all_schemas == invalid_covered, f"Missing invalid fixtures for: {all_schemas - invalid_covered}"


@pytest.mark.parametrize("fixture_rel,schema_rel,def_name,expected_valid", FIXTURE_CASES)
def test_fixture_validation(
    fixture_rel: str,
    schema_rel: str,
    def_name: str | None,
    expected_valid: bool,
) -> None:
    validator = make_validator(schema_rel, def_name=def_name)
    instance = _load_json(fixture_rel)
    if expected_valid:
        validator.validate(instance)
    else:
        with pytest.raises(ValidationError):
            validator.validate(instance)


@pytest.mark.parametrize("payload_name", EVENT_PAYLOAD_NAMES)
def test_event_payload_valid_extracted_from_event_fixtures(payload_name: str) -> None:
    event_doc = _load_json(f"packages/event-schemas/fixtures/event/valid-{payload_name}.json")
    validator = make_validator(f"packages/event-schemas/schemas/payloads/{payload_name}.schema.json")
    validator.validate(event_doc["payload"])


# ---------------------------------------------------------------------------
# Explicit negative tests for the 9 P1-02 required invariants
# ---------------------------------------------------------------------------


def test_invariant_1_agent_output_verified_rejected() -> None:
    validator = make_validator("packages/shared-types/schemas/agent-output.schema.json")
    doc = _load_json("packages/shared-types/fixtures/agent-output/invalid-status-verified.json")
    with pytest.raises(ValidationError):
        validator.validate(doc)


def test_invariant_2_task_verified_without_evidence_rejected() -> None:
    validator = make_validator("packages/shared-types/schemas/task.schema.json")
    for rel in (
        "packages/shared-types/fixtures/task/invalid-verified-no-evidence.json",
        "packages/shared-types/fixtures/task/invalid-verified-missing-evidence-key.json",
    ):
        with pytest.raises(ValidationError):
            validator.validate(_load_json(rel))


def test_invariant_3_task_without_owner_scope_or_criteria_rejected() -> None:
    validator = make_validator("packages/shared-types/schemas/task.schema.json")
    for rel in (
        "packages/shared-types/fixtures/task/invalid-missing-owner.json",
        "packages/shared-types/fixtures/task/invalid-empty-scope.json",
        "packages/shared-types/fixtures/task/invalid-empty-criteria.json",
    ):
        with pytest.raises(ValidationError):
            validator.validate(_load_json(rel))


def test_invariant_4_attempt_retry_below_2_rejected() -> None:
    validator = make_validator("packages/event-schemas/schemas/event.schema.json")
    doc = _load_json("packages/event-schemas/fixtures/event/invalid-attempt-retry-below-2.json")
    with pytest.raises(ValidationError):
        validator.validate(doc)


@pytest.mark.parametrize(
    "event_name",
    [
        "agent-assigned",
        "agent-started",
        "tool-started",
        "tool-finished",
        "agent-handoff",
        "agent-finished",
        "verification-started",
        "verification-passed",
        "verification-failed",
    ],
)
def test_invariant_5_agent_scoped_events_require_task_id_and_attempt(event_name: str) -> None:
    validator = make_validator("packages/event-schemas/schemas/event.schema.json")
    base = _load_json(f"packages/event-schemas/fixtures/event/valid-{event_name}.json")

    without_task = {**base, "task_id": None}
    with pytest.raises(ValidationError):
        validator.validate(without_task)

    without_attempt = {**base, "attempt": None}
    with pytest.raises(ValidationError):
        validator.validate(without_attempt)


def test_invariant_6_chat_verified_fact_without_record_refs_rejected() -> None:
    validator = make_validator("packages/api-contracts/schemas/chat.schema.json", def_name="ChatResponse")
    doc = _load_json("packages/api-contracts/fixtures/chat/invalid-verified-fact-without-refs.json")
    with pytest.raises(ValidationError):
        validator.validate(doc)


def test_invariant_7_chat_private_ide_chat_accessed_true_rejected() -> None:
    validator = make_validator("packages/api-contracts/schemas/chat.schema.json", def_name="ChatResponse")
    doc = _load_json("packages/api-contracts/fixtures/chat/invalid-private-ide-chat-accessed-true.json")
    with pytest.raises(ValidationError):
        validator.validate(doc)


def test_invariant_8_agent_input_empty_scope_or_criteria_rejected() -> None:
    validator = make_validator("packages/shared-types/schemas/agent-input.schema.json")
    for rel in (
        "packages/shared-types/fixtures/agent-input/invalid-empty-scope.json",
        "packages/shared-types/fixtures/agent-input/invalid-empty-criteria.json",
    ):
        with pytest.raises(ValidationError):
            validator.validate(_load_json(rel))


def test_invariant_9_finding_without_evidence_file_refs_or_certainty_rejected() -> None:
    validator = make_validator("packages/shared-types/schemas/finding.schema.json")
    for rel in (
        "packages/shared-types/fixtures/finding/invalid-missing-evidence-id.json",
        "packages/shared-types/fixtures/finding/invalid-missing-file-refs.json",
        "packages/shared-types/fixtures/finding/invalid-missing-certainty.json",
    ):
        with pytest.raises(ValidationError):
            validator.validate(_load_json(rel))
