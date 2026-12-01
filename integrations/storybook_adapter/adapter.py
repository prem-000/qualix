"""Sandboxed Storybook component test adapter (P4-12)."""

from __future__ import annotations

import json
from typing import Any

from core.contracts import (
    EvidenceResult,
    EvidenceType,
    FindingCategory,
    NormalizedToolFinding,
    Severity,
)
from core.tool_registry import ToolDefinition, ToolInvocationContext, ToolRawResult
from infrastructure.sandbox import DockerSandboxRunner
from integrations.common import (
    build_node_artifact_command,
    dispatch_sandbox_command,
    normalize_optional_path,
)

STORYBOOK_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "paths": {"type": "array", "items": {"type": "string", "minLength": 1}, "default": []},
        "url": {"type": "string", "minLength": 1, "maxLength": 512},
    },
}

STORYBOOK_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["stories_total", "passed", "failed", "exit_code", "summary"],
    "properties": {
        "stories_total": {"type": "integer", "minimum": 0},
        "passed": {"type": "integer", "minimum": 0},
        "failed": {"type": "integer", "minimum": 0},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_storybook_json(
    raw_json: bytes | str, *, evidence_ref: str
) -> tuple[dict[str, int], list[NormalizedToolFinding]]:
    """Parse Storybook test-runner / Jest JSON report into counts and NormalizedToolFindings."""
    payload = json.loads(raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json)
    total = int(payload.get("numTotalTests", 0))
    passed = int(payload.get("numPassedTests", 0))
    failed = int(payload.get("numFailedTests", 0))
    findings: list[NormalizedToolFinding] = []

    for suite in list(payload.get("testResults", []) or []):
        rel_file = normalize_optional_path(suite.get("name"))
        for assertion in list(suite.get("assertionResults", []) or []):
            if assertion.get("status") != "failed":
                continue
            story_name = str(
                assertion.get("fullName") or assertion.get("title") or "storybook_story"
            )
            msgs = assertion.get("failureMessages") or ["Storybook interaction check failed"]
            findings.append(
                NormalizedToolFinding(
                    tool="storybook",
                    severity=Severity.HIGH,
                    category=FindingCategory.DESIGN,
                    message=str(msgs[0])[:4000],
                    rule_id=story_name[:256],
                    file=rel_file,
                    evidence_ref=evidence_ref,
                    reproducible=True,
                    reproduction_steps=["npx test-storybook --json"],
                )
            )

    return {"stories_total": total, "passed": passed, "failed": failed}, findings


def _run_storybook_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    paths = [str(p) for p in args.get("paths", [])]
    extra = ["--json", *paths]
    if "url" in args:
        extra = ["--url", str(args["url"]), *extra]
    cmd, env_extra = build_node_artifact_command(
        ["test-storybook", *extra],
        report_filename="storybook-report.json",
        is_docker=isinstance(ctx.worker.runner, DockerSandboxRunner),
        output_flag="--outputFile",
    )
    exec_res = dispatch_sandbox_command(ctx, cmd, env_allowlist=env_extra)
    report_art = exec_res.artifacts.get("storybook-report.json")
    log_art = exec_res.artifacts["_execution.log"]
    primary = report_art or log_art

    if report_art is not None:
        raw = ctx.artifact_store.read_bytes(report_art.artifact_ref)
        counts, findings = parse_storybook_json(raw, evidence_ref=report_art.artifact_ref)
    else:
        counts = {"stories_total": 0, "passed": 0, "failed": 1}
        findings = [
            NormalizedToolFinding(
                tool="storybook",
                severity=Severity.HIGH,
                category=FindingCategory.DESIGN,
                message=(
                    f"Storybook test-runner failed to produce JSON report "
                    f"(exit_code={exec_res.exit_code})"
                ),
                rule_id="storybook::execution_error",
                evidence_ref=log_art.artifact_ref,
                reproducible=True,
            )
        ]

    ok = exec_res.status == "completed" and exec_res.exit_code == 0 and counts["failed"] == 0
    summary = (
        f"storybook: {counts['passed']}/{counts['stories_total']} stories passed, "
        f"{counts['failed']} failed"
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.TEST_RUN,
        artifact=primary,
        result=EvidenceResult.PASS if ok else EvidenceResult.FAIL,
        tool="storybook",
        summary=summary,
        metadata={"exit_code": exec_res.exit_code, **counts},
    )
    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=summary,
        data={**counts, "exit_code": exec_res.exit_code, "summary": summary},
        evidence=[evidence],
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


STORYBOOK_TOOL = ToolDefinition(
    name="test.storybook",
    version="1.0.0",
    adapter="cli",
    description="Execute Storybook component isolation and interaction tests in sandbox",
    input_schema=STORYBOOK_INPUT_SCHEMA,
    output_schema=STORYBOOK_OUTPUT_SCHEMA,
    handler=_run_storybook_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("paths",),
    max_retries=0,
)
