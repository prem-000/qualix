"""Sandboxed Trivy CLI adapter for dependency and config security scans (P4-11)."""

from __future__ import annotations

import json
import sys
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
from integrations.common import dispatch_sandbox_command, map_severity, normalize_optional_path

TRIVY_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "paths": {"type": "array", "items": {"type": "string", "minLength": 1}, "default": []},
        "scanners": {
            "type": "array",
            "items": {"type": "string", "enum": ["vuln", "misconfig", "secret", "license"]},
            "default": ["vuln", "misconfig"],
        },
    },
}

TRIVY_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["vulnerabilities_count", "misconfigs_count", "exit_code", "summary"],
    "properties": {
        "vulnerabilities_count": {"type": "integer", "minimum": 0},
        "misconfigs_count": {"type": "integer", "minimum": 0},
        "exit_code": {"type": ["integer", "null"]},
        "summary": {"type": "string", "minLength": 1},
    },
}


def parse_trivy_json(
    raw_json: bytes | str, *, evidence_ref: str
) -> tuple[dict[str, int], list[NormalizedToolFinding]]:
    """Parse Trivy JSON scan results into counts and NormalizedToolFindings."""
    payload = json.loads(raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json)
    findings: list[NormalizedToolFinding] = []
    vuln_count = 0
    misconfig_count = 0

    for res in list(payload.get("Results", []) or []):
        rel_target = normalize_optional_path(res.get("Target"))

        for vuln in list(res.get("Vulnerabilities", []) or []):
            vuln_count += 1
            vid = str(vuln.get("VulnerabilityID", "CVE-UNKNOWN"))
            pkg = str(vuln.get("PkgName", "package"))
            inst = str(vuln.get("InstalledVersion", ""))
            fixed = vuln.get("FixedVersion")
            msg = str(vuln.get("Title") or vuln.get("Description") or f"{vid} in {pkg} {inst}")
            fix_hint = f"Upgrade {pkg} to {fixed}" if fixed else None
            findings.append(
                NormalizedToolFinding(
                    tool="trivy",
                    severity=map_severity(vuln.get("Severity"), default=Severity.HIGH),
                    category=FindingCategory.SECURITY,
                    message=msg[:4000],
                    rule_id=f"{vid}:{pkg}"[:256],
                    file=rel_target,
                    evidence_ref=evidence_ref,
                    reproducible=True,
                    reproduction_steps=[f"trivy fs --format json {rel_target or '.'}".strip()],
                    proposed_fix=fix_hint,
                )
            )

        for mc in list(res.get("Misconfigurations", []) or []):
            misconfig_count += 1
            mc_id = str(mc.get("ID", "TRIVY-MISCONFIG"))
            msg = str(mc.get("Message") or mc.get("Title") or f"Misconfiguration {mc_id}")
            resolution = mc.get("Resolution")
            findings.append(
                NormalizedToolFinding(
                    tool="trivy",
                    severity=map_severity(mc.get("Severity"), default=Severity.MEDIUM),
                    category=FindingCategory.SECURITY,
                    message=msg[:4000],
                    rule_id=mc_id[:256],
                    file=rel_target,
                    evidence_ref=evidence_ref,
                    reproducible=True,
                    reproduction_steps=[f"trivy fs --format json {rel_target or '.'}".strip()],
                    proposed_fix=str(resolution)[:4000] if resolution else None,
                )
            )

    return {
        "vulnerabilities_count": vuln_count,
        "misconfigs_count": misconfig_count,
    }, findings


def _run_trivy_in_sandbox(ctx: ToolInvocationContext, args: dict[str, Any]) -> ToolRawResult:
    paths = [str(p) for p in args.get("paths", [])] or ["."]
    scanners = ",".join(str(s) for s in args.get("scanners", ["vuln", "misconfig"]))
    runner_py = (
        "import os, subprocess, sys; "
        "art = os.environ.get('QAG_SANDBOX_ARTIFACTS', '/artifacts'); "
        "out = os.path.join(art, 'trivy.json'); "
        "cmd = ['trivy', 'fs', '--format', 'json', '--skip-db-update', "
        "'--offline-scan', '--scanners', sys.argv[1], '--output', out, *sys.argv[2:]]; "
        "raise SystemExit(subprocess.call(cmd))"
    )
    py_exe = "python3" if isinstance(ctx.worker.runner, DockerSandboxRunner) else sys.executable
    exec_res = dispatch_sandbox_command(ctx, [py_exe, "-c", runner_py, scanners, *paths])

    report_art = exec_res.artifacts.get("trivy.json")
    log_art = exec_res.artifacts["_execution.log"]
    primary = report_art or log_art

    if report_art is not None:
        raw = ctx.artifact_store.read_bytes(report_art.artifact_ref)
        counts, findings = parse_trivy_json(raw, evidence_ref=report_art.artifact_ref)
    else:
        counts = {"vulnerabilities_count": 0, "misconfigs_count": 0}
        findings = [
            NormalizedToolFinding(
                tool="trivy",
                severity=Severity.HIGH,
                category=FindingCategory.SECURITY,
                message=f"Trivy did not produce JSON report (exit_code={exec_res.exit_code})",
                rule_id="trivy::execution_error",
                evidence_ref=log_art.artifact_ref,
                reproducible=True,
            )
        ]

    total = counts["vulnerabilities_count"] + counts["misconfigs_count"]
    ok = exec_res.status == "completed" and exec_res.exit_code == 0 and total == 0 and not findings
    summary = (
        f"trivy: {counts['vulnerabilities_count']} vulnerability(ies), "
        f"{counts['misconfigs_count']} misconfiguration(s)"
    )
    evidence = ctx.artifact_store.create_evidence(
        project_id=ctx.project_id,
        task_id=ctx.task_id,
        attempt_id=ctx.attempt_id,
        attempt=ctx.attempt,
        evidence_type=EvidenceType.SECURITY_SCAN,
        artifact=primary,
        result=EvidenceResult.PASS if ok else EvidenceResult.FAIL,
        tool="trivy",
        summary=summary,
        metadata={"exit_code": exec_res.exit_code, "scanners": scanners, **counts},
    )
    return ToolRawResult(
        exit_code=exec_res.exit_code,
        summary=summary,
        data={**counts, "exit_code": exec_res.exit_code, "summary": summary},
        evidence=[evidence],
        findings=findings,
        error_code="timeout" if exec_res.status == "timed_out" else None,
    )


TRIVY_TOOL = ToolDefinition(
    name="scan.trivy",
    version="1.0.0",
    adapter="cli",
    description="Run Trivy dependency and config scan inside the sandbox",
    input_schema=TRIVY_INPUT_SCHEMA,
    output_schema=TRIVY_OUTPUT_SCHEMA,
    handler=_run_trivy_in_sandbox,
    filesystem_mode="workspace:read",
    requires_approval=False,
    path_arg_fields=("paths",),
    max_retries=0,
)
