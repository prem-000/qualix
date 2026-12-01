"""Sandboxed Playwright adapter storing screenshots and logs as SHA-256 artifacts (P4-09)."""

from __future__ import annotations

import json
from typing import Any

from core.artifact_store import StoredArtifact
from core.contracts import (
    Evidence,
    EvidenceResult,
    EvidenceType,
    FindingCategory,
    NormalizedToolFinding,
    Severity,
)
from core.contracts.scope import normalize_relative_path
from core.tool_registry import ToolDefinition, ToolInvocationContext, ToolRawResult
from infrastructure.sandbox import DockerSandboxRunner
from integrations.common import dispatch_sandbox_command

PLAYWRIGHT_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "paths": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "default": [],
        },
        "target_url": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512,
        },
    },
}

PLAYWRIGHT_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["passed", "failed", "screenshot_refs", "log_refs", "exit_code", "summary"],
    "properties": {
        "passed": {"type": "integer", "minimum": 0},
        "failed": {"type": "integer", "minimum": 0},
        "screenshot_refs": {"type": "array", "items": {"type": "string"}},
        "log_refs": {"type": "array", "items": {"type": "string"}},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_playwright_artifacts(
    *,
    ctx: ToolInvocationContext,
    artifacts: dict[str, StoredArtifact],
    exit_code: int | None,
) -> tuple[dict[str, Any], list[Evidence], list[NormalizedToolFinding]]:
    """Convert Playwright sandbox artifacts into Evidence and NormalizedToolFindings."""
    evidences: list[Evidence] = []
    findings: list[NormalizedToolFinding] = []
    screenshot_refs: list[str] = []
    log_refs: list[str] = []

    report_art = artifacts.get("playwright-report.json")
    console_art = artifacts.get("console.log") or artifacts.get("console.json")
    exec_log = artifacts["_execution.log"]

    for name, art in sorted(artifacts.items()):
        lower = name.lower()
        if lower.endswith((".png", ".jpg", ".jpeg", ".webp")):
            screenshot_refs.append(art.artifact_ref)
            evidences.append(
                ctx.artifact_store.create_evidence(
                    project_id=ctx.project_id,
                    task_id=ctx.task_id,
                    attempt_id=ctx.attempt_id,
                    attempt=ctx.attempt,
                    evidence_type=EvidenceType.SCREENSHOT,
                    artifact=art,
                    result=EvidenceResult.INFO,
                    tool="playwright",
                    summary=f"Playwright screenshot '{name}'",
                )
            )
        elif lower.endswith(".zip") and "trace" in lower:
            evidences.append(
                ctx.artifact_store.create_evidence(
                    project_id=ctx.project_id,
                    task_id=ctx.task_id,
                    attempt_id=ctx.attempt_id,
                    attempt=ctx.attempt,
                    evidence_type=EvidenceType.BROWSER_TRACE,
                    artifact=art,
                    result=EvidenceResult.INFO,
                    tool="playwright",
                    summary=f"Playwright browser trace '{name}'",
                )
            )
        elif lower.endswith(".log") or "console" in lower:
            log_refs.append(art.artifact_ref)

    passed = 0
    failed = 0
    if report_art is not None:
        report = json.loads(ctx.artifact_store.read_text(report_art.artifact_ref))
        stats = report.get("stats", {})
        passed = int(stats.get("expected", 0))
        failed = int(stats.get("unexpected", 0)) + int(stats.get("flaky", 0))
        for suite in report.get("suites", []):
            suite_file = suite.get("file")
            rel_file = None
            if isinstance(suite_file, str) and suite_file:
                try:
                    rel_file = normalize_relative_path(suite_file)
                except ValueError:
                    rel_file = None
            for spec in suite.get("specs", []):
                if spec.get("ok", True):
                    continue
                failed = max(failed, 1)
                findings.append(
                    NormalizedToolFinding(
                        tool="playwright",
                        severity=Severity.HIGH,
                        category=FindingCategory.RUNTIME,
                        message=f"Playwright spec failed: {spec.get('title', 'unnamed')}",
                        rule_id=str(spec.get("title", "playwright_spec"))[:256],
                        file=rel_file,
                        line=spec.get("line") if isinstance(spec.get("line"), int) else None,
                        evidence_ref=report_art.artifact_ref,
                        reproducible=True,
                    )
                )

    if console_art is not None:
        console_text = ctx.artifact_store.read_text(console_art.artifact_ref)
        for line in console_text.splitlines():
            if "[PAGEERROR]" in line or "[CONSOLE:ERROR]" in line:
                findings.append(
                    NormalizedToolFinding(
                        tool="playwright",
                        severity=Severity.MEDIUM,
                        category=FindingCategory.RUNTIME,
                        message=line.strip()[:4000],
                        rule_id="playwright::console_error",
                        evidence_ref=console_art.artifact_ref,
                        reproducible=True,
                    )
                )

    if report_art is None and exit_code not in (0, None):
        failed = max(failed, 1)
        findings.append(
            NormalizedToolFinding(
                tool="playwright",
                severity=Severity.HIGH,
                category=FindingCategory.RUNTIME,
                message=f"Playwright exited with code {exit_code}",
                rule_id="playwright::non_zero_exit",
                evidence_ref=exec_log.artifact_ref,
                reproducible=True,
            )
        )

    primary_art = report_art or console_art or exec_log
    overall_ok = exit_code == 0 and failed == 0 and not findings
    summary = (
        f"playwright: {passed} passed, {failed} failed, "
        f"{len(screenshot_refs)} screenshots, {len(log_refs)} logs"
    )
    evidences.insert(
        0,
        ctx.artifact_store.create_evidence(
            project_id=ctx.project_id,
            task_id=ctx.task_id,
            attempt_id=ctx.attempt_id,
            attempt=ctx.attempt,
            evidence_type=EvidenceType.LOG if report_art is None else EvidenceType.TEST_RUN,
            artifact=primary_art,
            result=EvidenceResult.PASS if overall_ok else EvidenceResult.FAIL,
            tool="playwright",
            summary=summary,
            metadata={"exit_code": exit_code, "passed": passed, "failed": failed},
        ),
    )
    data = {
        "passed": passed,
        "failed": failed,
        "screenshot_refs": screenshot_refs,
        "log_refs": log_refs,
        "exit_code": exit_code,
        "summary": summary,
    }
    return data, evidences, findings


def _run_playwright_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    paths = [str(p) for p in args.get("paths", [])]
    env_allowlist: dict[str, str] = {}
    if "target_url" in args:
        env_allowlist["PLAYWRIGHT_TEST_BASE_URL"] = str(args["target_url"])

    if isinstance(ctx.worker.runner, DockerSandboxRunner):
        env_allowlist["PLAYWRIGHT_JSON_OUTPUT_NAME"] = "/artifacts/playwright-report.json"
        cmd = ["npx", "--no-install", "playwright", "test", "--reporter=json", *paths]
    else:
        runner_js = (
            "const { spawnSync } = require('node:child_process');"
            "const path = require('node:path');"
            "const art = process.env.QAG_SANDBOX_ARTIFACTS || '/artifacts';"
            "const env = { ...process.env, PLAYWRIGHT_JSON_OUTPUT_NAME: "
            "path.join(art, 'playwright-report.json') };"
            "const args = ['--no-install', 'playwright', 'test', '--reporter=json', "
            "...process.argv.slice(1)];"
            "const r = spawnSync(process.platform === 'win32' ? 'npx.cmd' : 'npx', args, "
            "{ stdio: 'inherit', env, shell: process.platform === 'win32' });"
            "process.exit(r.status === null ? 1 : r.status);"
        )
        cmd = ["node", "-e", runner_js, *paths]

    exec_res = dispatch_sandbox_command(ctx, cmd, env_allowlist=env_allowlist)
    data, evidences, findings = parse_playwright_artifacts(
        ctx=ctx, artifacts=exec_res.artifacts, exit_code=exec_res.exit_code
    )
    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=data["summary"],
        data=data,
        evidence=evidences,
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


PLAYWRIGHT_TOOL = ToolDefinition(
    name="browser.playwright",
    version="1.0.0",
    adapter="cli",
    description="Execute Playwright browser checks in sandbox and capture artifacts",
    input_schema=PLAYWRIGHT_INPUT_SCHEMA,
    output_schema=PLAYWRIGHT_OUTPUT_SCHEMA,
    handler=_run_playwright_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("paths",),
    max_retries=0,
)
