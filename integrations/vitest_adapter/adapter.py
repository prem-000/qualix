"""Sandboxed Vitest CLI adapter producing checksummed artifacts and normalized findings (P4-08)."""

from __future__ import annotations

import json
import posixpath
from typing import Any

from core.contracts import (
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

VITEST_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "paths": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "default": [],
        },
    },
}

VITEST_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["passed", "failed", "total", "exit_code", "summary"],
    "properties": {
        "passed": {"type": "integer", "minimum": 0},
        "failed": {"type": "integer", "minimum": 0},
        "total": {"type": "integer", "minimum": 0},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_vitest_json(
    raw_json: bytes | str, *, evidence_ref: str
) -> tuple[dict[str, int], list[NormalizedToolFinding]]:
    """Parse Vitest JSON reporter output into counts and NormalizedToolFindings."""
    payload = json.loads(raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json)
    total = int(payload.get("numTotalTests", 0))
    passed = int(payload.get("numPassedTests", 0))
    failed = int(payload.get("numFailedTests", 0))
    findings: list[NormalizedToolFinding] = []

    for suite in payload.get("testResults", []):
        suite_name = suite.get("name")
        rel_file: str | None = None
        if isinstance(suite_name, str) and suite_name:
            try:
                rel_file = normalize_relative_path(suite_name)
            except ValueError:
                rel_file = None

        for assertion in suite.get("assertionResults", []):
            if assertion.get("status") != "failed":
                continue
            title = assertion.get("fullName") or assertion.get("title") or "vitest_failure"
            msgs = assertion.get("failureMessages") or ["Vitest assertion failed"]
            loc = assertion.get("location") or {}
            findings.append(
                NormalizedToolFinding(
                    tool="vitest",
                    severity=Severity.HIGH,
                    category=FindingCategory.TESTING,
                    message=str(msgs[0])[:4000],
                    rule_id=str(title)[:256],
                    file=rel_file,
                    line=loc.get("line") if isinstance(loc.get("line"), int) else None,
                    column=loc.get("column") if isinstance(loc.get("column"), int) else None,
                    evidence_ref=evidence_ref,
                    reproducible=True,
                    reproduction_steps=[f"npx vitest run {rel_file or ''}".strip()],
                )
            )

    return {"total": total, "passed": passed, "failed": failed}, findings


def _run_vitest_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    paths = [str(p) for p in args.get("paths", [])]
    if isinstance(ctx.worker.runner, DockerSandboxRunner):
        cmd = [
            "npx",
            "--no-install",
            "vitest",
            "run",
            "--reporter=json",
            f"--outputFile={posixpath.join('/artifacts', 'vitest-report.json')}",
            *paths,
        ]
    else:
        runner_js = (
            "const { spawnSync } = require('node:child_process');"
            "const path = require('node:path');"
            "const art = process.env.QAG_SANDBOX_ARTIFACTS || '/artifacts';"
            "const outFile = path.join(art, 'vitest-report.json');"
            "const args = ['--no-install', 'vitest', 'run', '--reporter=json', "
            "`--outputFile=${outFile}`, ...process.argv.slice(1)];"
            "const r = spawnSync(process.platform === 'win32' ? 'npx.cmd' : 'npx', args, "
            "{ stdio: 'inherit', shell: process.platform === 'win32' });"
            "process.exit(r.status === null ? 1 : r.status);"
        )
        cmd = ["node", "-e", runner_js, *paths]
    exec_res = dispatch_sandbox_command(ctx, cmd)
    report_artifact = exec_res.artifacts.get("vitest-report.json")
    log_artifact = exec_res.artifacts["_execution.log"]
    primary = report_artifact or log_artifact

    if report_artifact is not None:
        raw = ctx.artifact_store.read_bytes(report_artifact.artifact_ref)
        counts, findings = parse_vitest_json(raw, evidence_ref=report_artifact.artifact_ref)
    else:
        counts = {"total": 0, "passed": 0, "failed": 1}
        findings = [
            NormalizedToolFinding(
                tool="vitest",
                severity=Severity.CRITICAL,
                category=FindingCategory.TESTING,
                message=f"Vitest failed to produce JSON report (exit_code={exec_res.exit_code})",
                rule_id="vitest::execution_error",
                evidence_ref=log_artifact.artifact_ref,
                reproducible=True,
            )
        ]

    ok = exec_res.exit_code == 0 and counts["failed"] == 0 and exec_res.status == "completed"
    summary = f"vitest: {counts['passed']}/{counts['total']} passed, {counts['failed']} failed"
    ev = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.TEST_RUN,
        artifact=primary,
        result=EvidenceResult.PASS if ok else EvidenceResult.FAIL,
        tool="vitest",
        summary=summary,
        metadata={"exit_code": exec_res.exit_code, **counts},
    )
    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=summary,
        data={**counts, "exit_code": exec_res.exit_code, "summary": summary},
        evidence=[ev],
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


VITEST_TOOL = ToolDefinition(
    name="test.vitest",
    version="1.0.0",
    adapter="cli",
    description="Execute Vitest inside the isolated sandbox and return normalized test results",
    input_schema=VITEST_INPUT_SCHEMA,
    output_schema=VITEST_OUTPUT_SCHEMA,
    handler=_run_vitest_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("paths",),
    max_retries=0,
)
