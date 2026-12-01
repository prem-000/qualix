"""Sandboxed Pytest CLI adapter producing checksummed artifacts and normalized findings."""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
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

_LINE_RE = re.compile(r"([A-Za-z0-9_./\\-]+\.py):(\d+)")

PYTEST_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "paths": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "default": [],
        },
        "pytest_args": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "default": [],
        },
    },
}

PYTEST_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["passed", "failed", "errors", "skipped", "total", "exit_code", "summary"],
    "properties": {
        "passed": {"type": "integer", "minimum": 0},
        "failed": {"type": "integer", "minimum": 0},
        "errors": {"type": "integer", "minimum": 0},
        "skipped": {"type": "integer", "minimum": 0},
        "total": {"type": "integer", "minimum": 0},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_pytest_junit_xml(
    xml_bytes: bytes, *, evidence_ref: str
) -> tuple[dict[str, int], list[NormalizedToolFinding]]:
    """Parse Pytest JUnit XML output into counts and NormalizedToolFindings."""
    root = ET.fromstring(xml_bytes.decode("utf-8", errors="replace"))
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
    total = failures = errors = skipped = 0
    findings: list[NormalizedToolFinding] = []

    for suite in suites:
        total += int(suite.attrib.get("tests", 0))
        failures += int(suite.attrib.get("failures", 0))
        errors += int(suite.attrib.get("errors", 0))
        skipped += int(suite.attrib.get("skipped", 0))

        for case in suite.findall("testcase"):
            fail_node = case.find("failure")
            err_node = case.find("error")
            problem = fail_node if fail_node is not None else err_node
            if problem is None:
                continue
            classname = case.attrib.get("classname", "")
            name = case.attrib.get("name", "unknown_test")
            rule_id = f"{classname}::{name}" if classname else name
            msg = (problem.attrib.get("message") or (problem.text or "") or "Test failed").strip()
            body = (problem.text or msg).strip()

            rel_file: str | None = None
            line_num: int | None = None
            m = _LINE_RE.search(body)
            if m:
                try:
                    rel_file = normalize_relative_path(m.group(1))
                    line_num = int(m.group(2))
                except ValueError:
                    rel_file = None

            findings.append(
                NormalizedToolFinding(
                    tool="pytest",
                    severity=Severity.HIGH if err_node is None else Severity.CRITICAL,
                    category=FindingCategory.TESTING,
                    message=msg[:4000] or f"Pytest failure in {rule_id}",
                    rule_id=rule_id[:256],
                    file=rel_file,
                    line=line_num,
                    evidence_ref=evidence_ref,
                    reproducible=True,
                    reproduction_steps=[f"pytest -k {name}"],
                )
            )

    passed = max(0, total - failures - errors - skipped)
    counts = {
        "total": total,
        "passed": passed,
        "failed": failures,
        "errors": errors,
        "skipped": skipped,
    }
    return counts, findings


def _run_pytest_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    paths = [str(p) for p in args.get("paths", [])]
    extra_args = [str(a) for a in args.get("pytest_args", [])]

    for flag in extra_args:
        if any(bad in flag for bad in (";", "&&", "|", "`", "$(")):
            raise ValueError(f"Disallowed shell metacharacter in pytest_args: {flag!r}")

    runner_py = (
        "import os, sys, pytest; "
        "art = os.environ.get('QAG_SANDBOX_ARTIFACTS', '/artifacts'); "
        "args = sys.argv[1:] + [f'--junitxml={art}/junit.xml', '-q']; "
        "raise SystemExit(pytest.main(args))"
    )
    py_exe = (
        "python3" if isinstance(ctx.worker.runner, DockerSandboxRunner) else sys.executable
    )
    cmd = [py_exe, "-c", runner_py, *extra_args, *paths]
    exec_res = dispatch_sandbox_command(ctx, cmd)

    junit_artifact = exec_res.artifacts.get("junit.xml")
    log_artifact = exec_res.artifacts["_execution.log"]
    primary_artifact = junit_artifact or log_artifact

    if junit_artifact is not None:
        xml_bytes = ctx.artifact_store.read_bytes(junit_artifact.artifact_ref)
        counts, findings = parse_pytest_junit_xml(
            xml_bytes, evidence_ref=junit_artifact.artifact_ref
        )
    else:
        counts = {"total": 0, "passed": 0, "failed": 0, "errors": 1, "skipped": 0}
        findings = [
            NormalizedToolFinding(
                tool="pytest",
                severity=Severity.CRITICAL,
                category=FindingCategory.TESTING,
                message=f"Pytest did not produce JUnit XML (exit_code={exec_res.exit_code})",
                rule_id="pytest::execution_error",
                evidence_ref=log_artifact.artifact_ref,
                reproducible=True,
            )
        ]

    all_passed = (
        exec_res.exit_code == 0
        and counts["failed"] == 0
        and counts["errors"] == 0
        and exec_res.status == "completed"
    )
    summary = (
        f"pytest: {counts['passed']}/{counts['total']} passed, "
        f"{counts['failed']} failed, {counts['errors']} errors, {counts['skipped']} skipped"
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.TEST_RUN,
        artifact=primary_artifact,
        result=EvidenceResult.PASS if all_passed else EvidenceResult.FAIL,
        tool="pytest",
        summary=summary,
        metadata={
            "exit_code": exec_res.exit_code,
            "duration_ms": exec_res.duration_ms,
            **counts,
        },
    )

    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=summary,
        data={**counts, "exit_code": exec_res.exit_code, "summary": summary},
        evidence=[evidence],
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


PYTEST_TOOL = ToolDefinition(
    name="test.pytest",
    version="1.0.0",
    adapter="cli",
    description="Execute Pytest inside the isolated sandbox and return normalized results",
    input_schema=PYTEST_INPUT_SCHEMA,
    output_schema=PYTEST_OUTPUT_SCHEMA,
    handler=_run_pytest_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("paths",),
    max_retries=0,
)
