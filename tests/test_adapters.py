"""Tool adapter tests for Pytest, Vitest, and Playwright (P4-08, P4-09)."""

from __future__ import annotations

import json
from pathlib import Path

from core.artifact_store import ProtectedArtifactStore
from core.contracts import (
    AgentIdentifier,
    AgentInput,
    AgentPermissions,
    EvidenceResult,
    EvidenceType,
    ExecutionLimits,
)
from core.events import AuditLogStore, EventEmitter, EventLog
from core.execution_worker import ExecutionWorker
from core.tool_registry import FindingMapper, FindingStore, ToolInvocationContext, ToolRegistry
from infrastructure.sandbox import (
    SandboxPolicy,
    SandboxResult,
    SandboxRunner,
    SubprocessSandboxRunner,
)
from integrations import (
    parse_playwright_artifacts,
    parse_vitest_json,
    register_mvp_tools,
)


def _setup_registry(tmp_path: Path):
    log = EventLog()
    emitter = EventEmitter(log)
    audit = AuditLogStore()
    store = ProtectedArtifactStore(tmp_path / "store")
    fstore = FindingStore()
    worker = ExecutionWorker(artifact_store=store, runner=SubprocessSandboxRunner())
    reg = register_mvp_tools(
        ToolRegistry(
            emitter=emitter,
            audit_log=audit,
            finding_mapper=FindingMapper(fstore),
        )
    )
    return store, fstore, worker, reg


def test_pytest_adapter_pass_and_fail_in_sandbox(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "tests" / "test_sample.py").write_text(
        "def test_ok():\n    assert 1 + 1 == 2\n\n"
        "def test_bad():\n    assert 2 + 2 == 5\n",
        encoding="utf-8",
    )

    store, _, worker, reg = _setup_registry(tmp_path)
    agent_input = AgentInput(
        project_id="proj-1",
        task_id="TASK-010",
        attempt=1,
        attempt_id="att_10",
        agent=AgentIdentifier.TESTING,
        objective="Run pytest",
        scope=["tests/**"],
        acceptance_criteria=["Pytest passes"],
        context_refs=[],
        allowed_tools=["test.pytest"],
        permissions=AgentPermissions(filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
    )
    ctx = ToolInvocationContext(
        project_id="proj-1",
        task_id="TASK-010",
        attempt=1,
        attempt_id="att_10",
        agent_input=agent_input,
        workspace_dir=ws,
        worker=worker,
        artifact_store=store,
    )

    fail_out = reg.invoke(
        tool_name="test.pytest", arguments={"paths": ["tests/test_sample.py"]}, ctx=ctx
    )
    assert fail_out.data["passed"] == 1
    assert fail_out.data["failed"] == 1
    assert len(fail_out.findings) == 1
    assert fail_out.findings[0].tool == "pytest"
    assert fail_out.evidence[0].result == EvidenceResult.FAIL
    assert len(fail_out.evidence[0].checksum_sha256 or "") == 64

    (ws / "tests" / "test_sample.py").write_text(
        "def test_ok():\n    assert 1 + 1 == 2\n\n"
        "def test_good():\n    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    pass_out = reg.invoke(
        tool_name="test.pytest", arguments={"paths": ["tests/test_sample.py"]}, ctx=ctx
    )
    assert pass_out.data["passed"] == 2
    assert pass_out.data["failed"] == 0
    assert pass_out.findings == []
    assert pass_out.evidence[0].result == EvidenceResult.PASS


def test_vitest_json_parser() -> None:
    sample = json.dumps(
        {
            "numTotalTests": 2,
            "numPassedTests": 1,
            "numFailedTests": 1,
            "testResults": [
                {
                    "name": "src/calc.test.ts",
                    "assertionResults": [
                        {"status": "passed", "fullName": "adds numbers"},
                        {
                            "status": "failed",
                            "fullName": "subtracts numbers",
                            "failureMessages": ["expected 3 to equal 1"],
                            "location": {"line": 12, "column": 5},
                        },
                    ],
                }
            ],
        }
    )
    counts, findings = parse_vitest_json(sample, evidence_ref="artifact:vitest-1")
    assert counts == {"total": 2, "passed": 1, "failed": 1}
    assert len(findings) == 1
    assert findings[0].tool == "vitest"
    assert findings[0].file == "src/calc.test.ts"
    assert findings[0].line == 12


def test_playwright_artifact_ingestion_screenshots_and_logs(tmp_path: Path) -> None:
    store, _, worker, _ = _setup_registry(tmp_path)
    png = store.store_bytes(b"\x89PNG\r\n\x1a\nfake", filename="home.png")
    console = store.store_text(
        "[CONSOLE:ERROR] Uncaught TypeError: x is null\n", filename="console.log"
    )
    trace = store.store_bytes(b"PK\x03\x04trace", filename="trace.zip")
    report = store.store_json(
        {
            "stats": {"expected": 1, "unexpected": 1, "flaky": 0},
            "suites": [
                {
                    "file": "e2e/login.spec.ts",
                    "specs": [{"title": "shows error banner", "ok": False, "line": 19}],
                }
            ],
        },
        filename="playwright-report.json",
    )
    exec_log = store.store_text("playwright output", filename="exec.log")

    ctx = ToolInvocationContext(
        project_id="proj-1",
        task_id="TASK-011",
        attempt=1,
        attempt_id="att_11",
        agent_input=AgentInput(
            project_id="proj-1",
            task_id="TASK-011",
            attempt=1,
            agent=AgentIdentifier.TESTING,
            objective="Run Playwright",
            scope=["e2e/**"],
            acceptance_criteria=["Login page renders cleanly"],
            context_refs=[],
            allowed_tools=["browser.playwright"],
            permissions=AgentPermissions(),
            limits=ExecutionLimits(timeout_s=60, max_tool_calls=5),
        ),
        workspace_dir=tmp_path,
        worker=worker,
        artifact_store=store,
    )

    data, evidences, findings = parse_playwright_artifacts(
        ctx=ctx,
        artifacts={
            "home.png": png,
            "console.log": console,
            "trace.zip": trace,
            "playwright-report.json": report,
            "_execution.log": exec_log,
        },
        exit_code=1,
    )
    assert data["screenshot_refs"] == [png.artifact_ref]
    assert console.artifact_ref in data["log_refs"]
    assert any(
        ev.type == EvidenceType.SCREENSHOT and ev.checksum_sha256 == png.checksum_sha256
        for ev in evidences
    )
    assert any(ev.type == EvidenceType.BROWSER_TRACE for ev in evidences)
    assert len(findings) == 2
    assert all(f.tool == "playwright" for f in findings)


def test_vitest_and_playwright_registry_dispatch_in_sandbox(tmp_path: Path) -> None:
    class _StubAdapterRunner(SandboxRunner):
        def __init__(self) -> None:
            self.commands: list[list[str]] = []

        def run(
            self,
            *,
            policy: SandboxPolicy,
            command: list[str],
            workspace_dir: Path | None,
            scope_globs: list[str],
            run_id: str | None = None,
        ) -> SandboxResult:
            self.commands.append(list(command))
            joined = " ".join(command)
            if "vitest" in joined:
                payload = json.dumps(
                    {
                        "numTotalTests": 1,
                        "numPassedTests": 1,
                        "numFailedTests": 0,
                        "testResults": [
                            {
                                "name": "src/ui.test.ts",
                                "assertionResults": [{"status": "passed", "fullName": "renders"}],
                            }
                        ],
                    }
                ).encode("utf-8")
                return SandboxResult(
                    run_id=run_id or "run-vitest",
                    exit_code=0,
                    stdout="vitest ok",
                    stderr="",
                    timed_out=False,
                    cancelled=False,
                    duration_ms=10,
                    artifact_files={"vitest-report.json": payload},
                    command_executed=command,
                    isolation_mode="stub",
                )
            report_bytes = json.dumps(
                {"stats": {"expected": 1, "unexpected": 0, "flaky": 0}, "suites": []}
            ).encode("utf-8")
            return SandboxResult(
                run_id=run_id or "run-pw",
                exit_code=0,
                stdout="pw ok",
                stderr="",
                timed_out=False,
                cancelled=False,
                duration_ms=15,
                artifact_files={
                    "playwright-report.json": report_bytes,
                    "home.png": b"\x89PNG\r\n\x1a\npw",
                    "console.log": b"[CONSOLE:INFO] rendered\n",
                },
                command_executed=command,
                isolation_mode="stub",
            )

        def cancel(self, run_id: str) -> bool:
            return False

    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    log = EventLog()
    emitter = EventEmitter(log)
    audit = AuditLogStore()
    store = ProtectedArtifactStore(tmp_path / "store")
    fstore = FindingStore()
    stub_runner = _StubAdapterRunner()
    worker = ExecutionWorker(artifact_store=store, runner=stub_runner)
    reg = register_mvp_tools(
        ToolRegistry(
            emitter=emitter,
            audit_log=audit,
            finding_mapper=FindingMapper(fstore),
        )
    )
    agent_input = AgentInput(
        project_id="proj-1",
        task_id="TASK-012",
        attempt=1,
        attempt_id="att_12",
        agent=AgentIdentifier.TESTING,
        objective="Run Vitest and Playwright",
        scope=["src/**"],
        acceptance_criteria=["UI tests pass"],
        context_refs=[],
        allowed_tools=["test.vitest", "browser.playwright"],
        permissions=AgentPermissions(filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=60, max_tool_calls=5),
    )
    ctx = ToolInvocationContext(
        project_id="proj-1",
        task_id="TASK-012",
        attempt=1,
        attempt_id="att_12",
        agent_input=agent_input,
        workspace_dir=ws,
        worker=worker,
        artifact_store=store,
    )

    v_out = reg.invoke(tool_name="test.vitest", arguments={"paths": ["src/ui.test.ts"]}, ctx=ctx)
    assert v_out.status == "success"
    assert v_out.data["passed"] == 1
    assert v_out.evidence[0].result == EvidenceResult.PASS
    assert "QAG_SANDBOX_ARTIFACTS" in " ".join(stub_runner.commands[0])

    p_out = reg.invoke(
        tool_name="browser.playwright",
        arguments={"paths": ["src/e2e.spec.ts"]},
        ctx=ctx,
    )
    assert p_out.status == "success"
    assert p_out.data["passed"] == 1
    assert len(p_out.data["screenshot_refs"]) == 1
    assert any(ev.type == EvidenceType.SCREENSHOT for ev in p_out.evidence)
