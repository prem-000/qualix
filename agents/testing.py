"""Testing Agent: selects and runs automated tests via Unified Tool Registry (P4-16)."""

from __future__ import annotations

from agents.base import AgentRuntimeContext, BaseAgent
from core.contracts import (
    AgentError,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    EvidenceAttachment,
    EvidenceResult,
    HandoffRequest,
    NormalizedToolFinding,
)
from core.contracts.helpers import AgentStatus
from core.tool_registry import ToolExecutionOutput


class TestingAgent(BaseAgent):
    """Chooses and runs test tools (pytest, vitest, playwright) through ToolRegistry."""

    agent_id = AgentIdentifier.TESTING

    def _select_tools(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> list[str]:
        requested: list[str] = list(ctx.extras.get("requested_test_tools", []))
        if requested:
            return [t for t in requested if t in agent_input.allowed_tools]

        selected: list[str] = []
        criteria_text = " ".join(agent_input.acceptance_criteria).lower()
        scope_text = " ".join(agent_input.scope).lower()

        if "test.pytest" in agent_input.allowed_tools and (
            ".py" in scope_text or "pytest" in criteria_text or "python" in criteria_text
        ):
            selected.append("test.pytest")
        if "test.vitest" in agent_input.allowed_tools and (
            any(ext in scope_text for ext in (".ts", ".tsx", ".js", ".jsx"))
            or "vitest" in criteria_text
        ):
            selected.append("test.vitest")
        if "browser.playwright" in agent_input.allowed_tools and (
            "playwright" in criteria_text
            or "browser" in criteria_text
            or "ui" in criteria_text
            or "e2e" in criteria_text
        ):
            selected.append("browser.playwright")
        if not selected and "test.pytest" in agent_input.allowed_tools:
            selected.append("test.pytest")
        return selected

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        tools_to_run = self._select_tools(agent_input, ctx)
        if not tools_to_run:
            return AgentOutput(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.BLOCKED.value,
                summary="No allowed test tool matches task scope or acceptance criteria",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
                error=AgentError(
                    code="no_test_tool_allowed",
                    message="allowed_tools contains no applicable test adapter",
                    retryable=False,
                ),
            )

        evidences: list[EvidenceAttachment] = []
        findings: list[NormalizedToolFinding] = []
        summaries: list[str] = []
        outputs: list[ToolExecutionOutput] = []
        timed_out = False

        test_paths = list(ctx.extras.get("test_paths", []))
        for tool_name in tools_to_run:
            args = {"paths": test_paths} if test_paths else {}
            res = self.invoke_tool(
                tool_name=tool_name,
                arguments=args,
                agent_input=agent_input,
                ctx=ctx,
            )
            outputs.append(res)
            summaries.append(res.summary)
            findings.extend(res.findings)
            for ev in res.evidence:
                evidences.append(
                    EvidenceAttachment(
                        type=ev.type,
                        ref=ev.artifact_ref,
                        result=ev.result,
                        tool=ev.tool,
                        summary=ev.summary,
                    )
                )
            if res.data.get("exit_code") is None or any(
                "timeout" in (ev.summary or "").lower() for ev in res.evidence
            ):
                if res.status == "error":
                    timed_out = True

        ctx.extras["last_evidence_ids"] = [
            ev.id for out in outputs for ev in out.evidence
        ]
        all_pass = all(ev.result == EvidenceResult.PASS for ev in evidences) and not findings

        if timed_out:
            return AgentOutput(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                attempt_id=ctx.attempt_id,
                agent=self.agent_id,
                status=AgentStatus.TIMED_OUT.value,
                summary="; ".join(summaries),
                changes=[],
                findings=findings,
                evidence=evidences,
                claims=["Test execution timed out; partial evidence preserved"],
                error=AgentError(
                    code="tool_timeout",
                    message="Sandbox test timed out",
                    retryable=True,
                ),
            )

        handoffs = [
            HandoffRequest(
                target_agent=AgentIdentifier.EVIDENCE_AUDITOR,
                reason="Test run completed; submit artifacts for independent verification",
                context_refs=[e.ref for e in evidences],
            )
        ]
        claims = (
            ["All executed test checks passed (unverified until audited)"]
            if all_pass
            else [f"Executed tests recorded {len(findings)} failure finding(s)"]
        )

        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=AgentStatus.COMPLETED_UNVERIFIED.value,
            summary="; ".join(summaries),
            changes=[],
            findings=findings,
            evidence=evidences,
            claims=claims,
            handoff_requests=handoffs,
        )
