"""Tests for P5-19: Cross-client parity between Web UI client and VS Code Extension client."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from core.contracts import (
    CertaintyLabel,
    FindingCategory,
    FindingStatus,
    Priority,
    ProjectPhase,
    Severity,
)
from core.orchestrator.engine import CentralDecisionEngine
from core.project_planner.master_planner import GeneratedPlanSpec, PlannedTaskSpec
from core.project_state.models import AttemptORM, EvidenceORM, FindingORM


def _login_headers(client: TestClient, *, client_kind: str) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "dev1@example.com", "password": "password1234", "client": client_kind},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_p5_19_web_and_extension_cross_client_state_and_approval_parity(
    api_client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    ext_headers = _login_headers(api_client, client_kind="vscode_extension")
    web_headers = _login_headers(api_client, client_kind="web")

    # Register project once from extension
    reg = api_client.post(
        "/api/v1/projects",
        headers={**ext_headers, "Idempotency-Key": "parity-proj-001"},
        json={
            "id": "proj_parity",
            "name": "Cross Client Parity",
            "requirement_texts": [{"text": "Verify parity", "source": "SPEC.md"}],
            "settings": {"model_consent_granted": False, "require_patch_approval": True},
        },
    )
    assert reg.status_code == 201, reg.text

    # Generate pending-approval master plan and attach a finding with file_refs + proposed_fix
    engine = CentralDecisionEngine()
    with session_factory() as s:
        ctx = engine.understanding.build_context(s, "proj_parity")
        engine.planner.generate_plan(
            s,
            project_id="proj_parity",
            context=ctx,
            authored_plan=GeneratedPlanSpec(
                summary="Parity test plan",
                tasks=[
                    PlannedTaskSpec(
                        id="TASK-001",
                        name="Implement route",
                        phase=ProjectPhase.WEBSITE,
                        priority=Priority.HIGH,
                        owner="implementation",
                        scope=["apps/web/src/**"],
                        acceptance_criteria=["Web & extension render same task"],
                        depends_on=[],
                    ),
                    PlannedTaskSpec(
                        id="TASK-002",
                        name="Verify route",
                        phase=ProjectPhase.WEBSITE,
                        priority=Priority.MEDIUM,
                        owner="testing",
                        scope=["tests/**"],
                        acceptance_criteria=["Parity test passes"],
                        depends_on=["TASK-001"],
                    ),
                ],
            ),
            require_developer_approval=True,
        )
        att = AttemptORM(
            id="att-par-1",
            task_id="TASK-001",
            attempt=1,
            agent="accessibility",
            outcome="completed_unverified",
            started_at=datetime(2026, 11, 29, 8, 59, tzinfo=UTC),
        )
        s.add(att)
        s.flush()
        s.add(
            EvidenceORM(
                id="ev-par-1",
                project_id="proj_parity",
                task_id="TASK-001",
                attempt_id=att.id,
                attempt=1,
                type="static_analysis",
                artifact_ref="artifact:art-par-1",
                result="fail",
                tool="eslint",
                summary="Detected accessibility issue",
                verified_by_auditor=True,
                checksum_sha256="ab" * 32,
                created_at=datetime(2026, 11, 29, 9, 0, tzinfo=UTC),
                metadata_json={},
            )
        )
        s.flush()
        s.add(
            FindingORM(
                id="F-PAR-1",
                project_id="proj_parity",
                task_id="TASK-001",
                attempt=1,
                category=FindingCategory.ACCESSIBILITY.value,
                severity=Severity.HIGH.value,
                status=FindingStatus.OPEN.value,
                title="Missing button label",
                message="Add accessible aria-label to icon button",
                tool="axe-core",
                agent="accessibility",
                rule_id="button-name",
                evidence_id="ev-par-1",
                evidence_ref="evidence:ev-par-1",
                file_refs_json=[{"path": "apps/web/src/components/DashboardView.tsx", "line": 42}],
                reproducible=True,
                reproduction_steps_json=["Open Dashboard"],
                proposed_fix_json={
                    "description": "Add aria-label on action button",
                    "diff_ref": "artifact:art-patch-par-1",
                    "requires_approval": True,
                },
                certainty=CertaintyLabel.VERIFIED_FACT.value,
                verified_by_auditor=True,
                created_at=datetime(2026, 11, 29, 9, 1, tzinfo=UTC),
                updated_at=datetime(2026, 11, 29, 9, 1, tzinfo=UTC),
            )
        )
        s.commit()

    # 1. Before approval: both clients observe identical summary, plan, findings, and task details
    for endpoint in (
        "/api/v1/projects/proj_parity",
        "/api/v1/projects/proj_parity/plan",
        "/api/v1/projects/proj_parity/findings",
        "/api/v1/projects/proj_parity/tasks/TASK-001",
        "/api/v1/projects/proj_parity/approvals",
    ):
        r_ext = api_client.get(endpoint, headers=ext_headers)
        r_web = api_client.get(endpoint, headers=web_headers)
        assert r_ext.status_code == 200
        assert r_web.status_code == 200
        assert r_ext.json() == r_web.json()

    assert api_client.get("/api/v1/projects/proj_parity/plan", headers=web_headers).json()["plan_status"] == "pending_approval"
    pending_before = api_client.get("/api/v1/projects/proj_parity/approvals", headers=ext_headers).json()["pending"]
    assert len(pending_before) == 1
    plan_subject_ref = pending_before[0]["subject_ref"]
    assert plan_subject_ref == "plan:proj_parity-v1"

    # 2. Extension records plan approval (with duplicate idempotent retry); web sees single approval + Ready TASK-001
    appr_payload = {
        "subject_ref": plan_subject_ref,
        "action_type": "plan_approval",
        "decision": "approve",
        "comment": "Approved from VS Code extension",
    }
    r_appr_1 = api_client.post(
        "/api/v1/projects/proj_parity/approvals",
        headers={**ext_headers, "Idempotency-Key": "parity-plan-appr-001"},
        json=appr_payload,
    )
    assert r_appr_1.status_code == 201, r_appr_1.text
    assert r_appr_1.json()["idempotent_replay"] is False

    r_appr_replay = api_client.post(
        "/api/v1/projects/proj_parity/approvals",
        headers={**ext_headers, "Idempotency-Key": "parity-plan-appr-001"},
        json=appr_payload,
    )
    assert r_appr_replay.status_code == 200
    assert r_appr_replay.json()["idempotent_replay"] is True

    web_plan = api_client.get("/api/v1/projects/proj_parity/plan", headers=web_headers).json()
    ext_plan = api_client.get("/api/v1/projects/proj_parity/plan", headers=ext_headers).json()
    assert web_plan == ext_plan
    assert web_plan["plan_status"] == "active"
    assert web_plan["next_eligible_task_ids"] == ["TASK-001"]
    t1_status = next(t["status"] for t in web_plan["tasks"] if t["id"] == "TASK-001")
    assert t1_status == "Ready"

    web_approvals = api_client.get("/api/v1/projects/proj_parity/approvals", headers=web_headers).json()
    ext_approvals = api_client.get("/api/v1/projects/proj_parity/approvals", headers=ext_headers).json()
    assert web_approvals == ext_approvals
    assert web_approvals["pending"] == []
    plan_approvals = [a for a in web_approvals["recorded"] if a["subject_ref"] == plan_subject_ref]
    assert len(plan_approvals) == 1

    # 3. Web approves the pending finding patch; extension immediately reflects recorded approval & zero pending items
    r_patch = api_client.post(
        "/api/v1/projects/proj_parity/approvals",
        headers={**web_headers, "Idempotency-Key": "parity-patch-appr-001"},
        json={
            "subject_ref": "finding:F-PAR-1",
            "action_type": "apply_patch",
            "decision": "approve",
            "comment": "Approved from web UI",
        },
    )
    assert r_patch.status_code == 201, r_patch.text

    ext_approvals_after = api_client.get("/api/v1/projects/proj_parity/approvals", headers=ext_headers).json()
    web_approvals_after = api_client.get("/api/v1/projects/proj_parity/approvals", headers=web_headers).json()
    assert ext_approvals_after == web_approvals_after
    assert ext_approvals_after["pending"] == []
    patch_approvals = [a for a in ext_approvals_after["recorded"] if a["subject_ref"] == "finding:F-PAR-1"]
    assert len(patch_approvals) == 1

    # 4. Settings response never contains secrets/model API keys
    settings_json = json.dumps(
        api_client.get("/api/v1/projects/proj_parity/settings", headers=web_headers).json()
    ).lower()
    assert "api_key" not in settings_json
    assert "secret" not in settings_json
    assert "password" not in settings_json
