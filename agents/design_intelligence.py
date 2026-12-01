"""Design Intelligence Supervisor and 10-agent Design Intelligence Team (P4-24)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agents.base import AgentRuntimeContext, BaseAgent, make_attempt_id
from core.contracts import (
    AgentError,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    EvidenceAttachment,
    EvidenceResult,
    EvidenceType,
    FindingCategory,
    HandoffRequest,
    NormalizedToolFinding,
    Severity,
)
from core.contracts.helpers import AgentStatus


@dataclass(frozen=True)
class DesignCapabilitySpec:
    focus: str
    category: FindingCategory
    preferred_tools: tuple[str, ...]
    keywords: tuple[str, ...]


_CAPABILITY_SPECS: dict[AgentIdentifier, DesignCapabilitySpec] = {
    AgentIdentifier.DESIGN_THINKING: DesignCapabilitySpec(
        focus="Evaluate user intent, task clarity, and core UX flows",
        category=FindingCategory.DESIGN,
        preferred_tools=(),
        keywords=("ux", "usability", "journey", "workflow", "design"),
    ),
    AgentIdentifier.LAYOUT_COMPOSITION: DesignCapabilitySpec(
        focus="Check spacing, grid alignment, and visual hierarchy",
        category=FindingCategory.VISUAL,
        preferred_tools=("browser.playwright",),
        keywords=("layout", "grid", "spacing", "alignment", "hierarchy"),
    ),
    AgentIdentifier.RESPONSIVE_DESIGN: DesignCapabilitySpec(
        focus="Validate desktop, tablet, and mobile breakpoints",
        category=FindingCategory.DESIGN,
        preferred_tools=("browser.playwright",),
        keywords=("responsive", "mobile", "tablet", "breakpoint", "viewport"),
    ),
    AgentIdentifier.COMPONENT_INTELLIGENCE: DesignCapabilitySpec(
        focus="Inspect reusable components, design tokens, and UI states",
        category=FindingCategory.DESIGN,
        preferred_tools=("test.storybook",),
        keywords=("component", "storybook", "token", "state", "ui"),
    ),
    AgentIdentifier.TYPOGRAPHY_COLOUR: DesignCapabilitySpec(
        focus="Verify readable typography, contrast ratios, and palette usage",
        category=FindingCategory.ACCESSIBILITY,
        preferred_tools=("audit.axe_core", "audit.lighthouse"),
        keywords=("typography", "font", "colour", "color", "contrast"),
    ),
    AgentIdentifier.ACCESSIBILITY: DesignCapabilitySpec(
        focus="Audit semantic HTML, ARIA attributes, keyboard focus, and WCAG compliance",
        category=FindingCategory.ACCESSIBILITY,
        preferred_tools=("audit.axe_core",),
        keywords=("accessibility", "a11y", "axe", "wcag", "keyboard", "aria"),
    ),
    AgentIdentifier.INTERACTION_UX: DesignCapabilitySpec(
        focus="Verify loading, empty, error, stale, and form interaction feedback",
        category=FindingCategory.RUNTIME,
        preferred_tools=("browser.playwright", "test.storybook"),
        keywords=("interaction", "form", "loading", "error", "stale", "feedback"),
    ),
    AgentIdentifier.VISUAL_CONSISTENCY: DesignCapabilitySpec(
        focus="Check visual consistency across views and shared tokens",
        category=FindingCategory.VISUAL,
        preferred_tools=("browser.playwright", "audit.lighthouse"),
        keywords=("consistency", "theme", "visual", "page"),
    ),
    AgentIdentifier.VISUAL_REGRESSION: DesignCapabilitySpec(
        focus="Detect unexpected visual diffs against baseline screenshots",
        category=FindingCategory.VISUAL,
        preferred_tools=("browser.playwright",),
        keywords=("regression", "screenshot", "snapshot", "diff", "visual"),
    ),
    AgentIdentifier.DESIGN_EVIDENCE_AUDITOR: DesignCapabilitySpec(
        focus="Verify SHA-256 integrity of screenshots, measurements, and audit logs",
        category=FindingCategory.VERIFICATION,
        preferred_tools=(),
        keywords=("audit", "verify", "evidence", "reproducible"),
    ),
}


class _BaseDesignTeamAgent(BaseAgent):
    """Shared execution flow for Design Intelligence specialist sub-agents."""

    def _spec(self) -> DesignCapabilitySpec:
        return _CAPABILITY_SPECS[self.agent_id]

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        spec = self._spec()
        if self.agent_id == AgentIdentifier.DESIGN_EVIDENCE_AUDITOR:
            return self._audit_design_evidence(agent_input, ctx)

        evidences: list[EvidenceAttachment] = []
        findings: list[NormalizedToolFinding] = []
        invoked_tools: list[str] = []

        for tool_name in spec.preferred_tools:
            if tool_name not in agent_input.allowed_tools:
                continue
            invoked_tools.append(tool_name)
            args: dict[str, Any] = {}
            if tool_name in {"audit.axe_core", "audit.lighthouse"} and ctx.extras.get("target_url"):
                args["target_url"] = str(ctx.extras["target_url"])
            res = self.invoke_tool(
                tool_name=tool_name,
                arguments=args,
                agent_input=agent_input,
                ctx=ctx,
            )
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

        if not evidences:
            report = {
                "specialist": self.agent_id.value,
                "focus": spec.focus,
                "task_id": agent_input.task_id,
                "attempt": agent_input.attempt,
                "scope": list(agent_input.scope),
                "invoked_tools": invoked_tools,
            }
            art = ctx.artifact_store.store_json(
                report,
                filename=f"design-{self.agent_id.value}-{agent_input.task_id}-a{agent_input.attempt}.json",
            )
            ev = ctx.artifact_store.create_evidence(
                project_id=ctx.project_id,
                task_id=agent_input.task_id,
                attempt_id=ctx.attempt_id,
                attempt=agent_input.attempt,
                evidence_type=EvidenceType.AUDIT_REPORT,
                artifact=art,
                result=EvidenceResult.PASS,
                tool=self.agent_id.value,
                summary=f"{self.agent_id.value}: {spec.focus}",
            )
            evidences.append(
                EvidenceAttachment(
                    type=ev.type,
                    ref=ev.artifact_ref,
                    result=ev.result,
                    tool=ev.tool,
                    summary=ev.summary,
                )
            )

        ctx.extras.setdefault("design_collected_evidence_refs", []).extend(
            e.ref for e in evidences
        )
        summary_msg = (
            f"{self.agent_id.value}: {len(evidences)} evidence item(s), "
            f"{len(findings)} finding(s)"
        )
        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=AgentStatus.COMPLETED_UNVERIFIED.value,
            summary=summary_msg,
            changes=[],
            findings=findings,
            evidence=evidences,
            claims=[f"{self.agent_id.value} completed review (unverified)"],
            handoff_requests=[
                HandoffRequest(
                    target_agent=AgentIdentifier.DESIGN_EVIDENCE_AUDITOR,
                    reason=(
                        f"Design artifacts from {self.agent_id.value} ready for audit"
                    ),
                    context_refs=[e.ref for e in evidences],
                )
            ],
        )

    def _audit_design_evidence(
        self, agent_input: AgentInput, ctx: AgentRuntimeContext
    ) -> AgentOutput:
        refs = list(
            dict.fromkeys(
                [
                    r
                    for r in agent_input.context_refs
                    if r.startswith("artifact:")
                ]
                + [str(r) for r in ctx.extras.get("design_collected_evidence_refs", [])]
            )
        )
        tampered: list[str] = []
        valid_refs: list[str] = []
        for ref in refs:
            if ctx.artifact_store.verify_integrity(ref):
                valid_refs.append(ref)
            else:
                tampered.append(ref)

        audit_art = ctx.artifact_store.store_json(
            {
                "task_id": agent_input.task_id,
                "checked_refs": refs,
                "valid_refs": valid_refs,
                "tampered_or_missing_refs": tampered,
            },
            filename=f"design-audit-{agent_input.task_id}-a{agent_input.attempt}.json",
        )
        passed = bool(valid_refs) and not tampered
        ev = ctx.artifact_store.create_evidence(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt_id=ctx.attempt_id,
            attempt=agent_input.attempt,
            evidence_type=EvidenceType.AUDIT_REPORT,
            artifact=audit_art,
            result=EvidenceResult.PASS if passed else EvidenceResult.FAIL,
            tool=self.agent_id.value,
            summary=(
                f"Design Evidence Auditor verified {len(valid_refs)}/{len(refs)} artifact(s)"
            ),
        )
        findings: list[NormalizedToolFinding] = []
        if not passed:
            findings.append(
                NormalizedToolFinding(
                    tool="design_evidence_auditor",
                    severity=Severity.HIGH,
                    category=FindingCategory.VERIFICATION,
                    message=(
                        f"Design evidence check failed "
                        f"(valid={len(valid_refs)}, invalid={len(tampered)})"
                    ),
                    rule_id="design::invalid_or_missing_evidence",
                    evidence_ref=audit_art.artifact_ref,
                    reproducible=True,
                )
            )

        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=(
                AgentStatus.COMPLETED_UNVERIFIED.value if passed else AgentStatus.FAILED.value
            ),
            summary=ev.summary or "Design evidence audit completed",
            changes=[],
            findings=findings,
            evidence=[
                EvidenceAttachment(
                    type=ev.type,
                    ref=ev.artifact_ref,
                    result=ev.result,
                    tool=ev.tool,
                    summary=ev.summary,
                )
            ],
            claims=(
                [f"Verified {len(valid_refs)} immutable design artifact(s)"]
                if passed
                else []
            ),
            error=(
                AgentError(
                    code="design_evidence_invalid",
                    message="One or more design artifacts failed SHA-256 verification",
                    retryable=False,
                )
                if not passed
                else None
            ),
        )


class DesignThinkingAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.DESIGN_THINKING


class LayoutCompositionAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.LAYOUT_COMPOSITION


class ResponsiveDesignAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.RESPONSIVE_DESIGN


class ComponentIntelligenceAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.COMPONENT_INTELLIGENCE


class TypographyColourAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.TYPOGRAPHY_COLOUR


class AccessibilityAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.ACCESSIBILITY


class InteractionUxAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.INTERACTION_UX


class VisualConsistencyAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.VISUAL_CONSISTENCY


class VisualRegressionAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.VISUAL_REGRESSION


class DesignEvidenceAuditorAgent(_BaseDesignTeamAgent):
    agent_id = AgentIdentifier.DESIGN_EVIDENCE_AUDITOR


DESIGN_TEAM_AGENTS: dict[AgentIdentifier, type[BaseAgent]] = {
    AgentIdentifier.DESIGN_THINKING: DesignThinkingAgent,
    AgentIdentifier.LAYOUT_COMPOSITION: LayoutCompositionAgent,
    AgentIdentifier.RESPONSIVE_DESIGN: ResponsiveDesignAgent,
    AgentIdentifier.COMPONENT_INTELLIGENCE: ComponentIntelligenceAgent,
    AgentIdentifier.TYPOGRAPHY_COLOUR: TypographyColourAgent,
    AgentIdentifier.ACCESSIBILITY: AccessibilityAgent,
    AgentIdentifier.INTERACTION_UX: InteractionUxAgent,
    AgentIdentifier.VISUAL_CONSISTENCY: VisualConsistencyAgent,
    AgentIdentifier.VISUAL_REGRESSION: VisualRegressionAgent,
    AgentIdentifier.DESIGN_EVIDENCE_AUDITOR: DesignEvidenceAuditorAgent,
}


class DesignIntelligenceSupervisor(BaseAgent):
    """Coordinates selective specialists from the 10-agent Design Intelligence Team (P4-24)."""

    agent_id = AgentIdentifier.DESIGN_INTELLIGENCE_SUPERVISOR

    def select_specialists(
        self, agent_input: AgentInput, ctx: AgentRuntimeContext
    ) -> list[AgentIdentifier]:
        selected: list[AgentIdentifier]
        requested = list(ctx.extras.get("requested_design_specialists", []))
        if requested:
            parsed = [
                aid if isinstance(aid, AgentIdentifier) else AgentIdentifier(str(aid))
                for aid in requested
            ]
            selected = list(
                dict.fromkeys(
                    aid for aid in parsed if aid != AgentIdentifier.DESIGN_EVIDENCE_AUDITOR
                )
            )
        else:
            text = " ".join(
                [agent_input.objective, *agent_input.acceptance_criteria, *agent_input.scope]
            ).lower()
            selected = [
                aid
                for aid, spec in _CAPABILITY_SPECS.items()
                if aid != AgentIdentifier.DESIGN_EVIDENCE_AUDITOR
                and any(kw in text for kw in spec.keywords)
            ]
            if not selected:
                selected = [AgentIdentifier.DESIGN_THINKING, AgentIdentifier.ACCESSIBILITY]

        # Design Evidence Auditor always runs last to verify all collected team artifacts.
        selected.append(AgentIdentifier.DESIGN_EVIDENCE_AUDITOR)
        return selected

    def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
        specialists = self.select_specialists(agent_input, ctx)
        aggregated_findings: list[NormalizedToolFinding] = []
        aggregated_evidence: list[EvidenceAttachment] = []
        specialist_summaries: list[dict[str, Any]] = []
        any_failed = False

        for aid in specialists:
            cls = DESIGN_TEAM_AGENTS[aid]
            agent = cls()
            sub_ctx_refs = list(agent_input.context_refs)
            if aid == AgentIdentifier.DESIGN_EVIDENCE_AUDITOR:
                sub_ctx_refs = list(
                    dict.fromkeys([*sub_ctx_refs, *(e.ref for e in aggregated_evidence)])
                )
            sub_input = agent_input.model_copy(
                update={
                    "agent": aid,
                    "attempt_id": make_attempt_id(),
                    "context_refs": sub_ctx_refs,
                }
            )
            sub_ctx = AgentRuntimeContext(
                project_id=ctx.project_id,
                attempt_id=sub_input.attempt_id or ctx.attempt_id,
                workspace_dir=ctx.workspace_dir,
                tool_registry=ctx.tool_registry,
                worker=ctx.worker,
                artifact_store=ctx.artifact_store,
                emitter=ctx.emitter,
                project_settings=ctx.project_settings,
                extras=ctx.extras,
            )
            out = agent.run(sub_input, sub_ctx)
            aggregated_findings.extend(out.findings)
            aggregated_evidence.extend(out.evidence)
            specialist_summaries.append(
                {
                    "agent": aid.value,
                    "status": out.status,
                    "findings_count": len(out.findings),
                    "evidence_count": len(out.evidence),
                }
            )
            if out.status in {
                AgentStatus.FAILED.value,
                AgentStatus.BLOCKED.value,
                AgentStatus.TIMED_OUT.value,
            }:
                any_failed = True

        sup_art = ctx.artifact_store.store_json(
            {
                "task_id": agent_input.task_id,
                "specialists": specialist_summaries,
                "total_findings": len(aggregated_findings),
            },
            filename=f"design-supervisor-{agent_input.task_id}-a{agent_input.attempt}.json",
        )
        sup_result = (
            EvidenceResult.FAIL if (any_failed or aggregated_findings) else EvidenceResult.PASS
        )
        sup_ev = ctx.artifact_store.create_evidence(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt_id=ctx.attempt_id,
            attempt=agent_input.attempt,
            evidence_type=EvidenceType.AUDIT_REPORT,
            artifact=sup_art,
            result=sup_result,
            tool=self.agent_id.value,
            summary=(
                f"Design supervisor ran {len(specialists)} specialist(s): "
                f"{len(aggregated_findings)} finding(s)"
            ),
        )
        aggregated_evidence.append(
            EvidenceAttachment(
                type=sup_ev.type,
                ref=sup_ev.artifact_ref,
                result=sup_ev.result,
                tool=sup_ev.tool,
                summary=sup_ev.summary,
            )
        )

        return AgentOutput(
            project_id=ctx.project_id,
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=ctx.attempt_id,
            agent=self.agent_id,
            status=(
                AgentStatus.FAILED.value
                if any_failed
                else AgentStatus.COMPLETED_UNVERIFIED.value
            ),
            summary=sup_ev.summary or "Design Intelligence coordination completed",
            changes=[],
            findings=aggregated_findings,
            evidence=aggregated_evidence,
            claims=[
                f"Coordinated {len(specialists)} Design Intelligence specialists (unverified)"
            ],
            handoff_requests=[
                HandoffRequest(
                    target_agent=AgentIdentifier.EVIDENCE_AUDITOR,
                    reason="Design Intelligence Team evidence ready for final task audit",
                    context_refs=[e.ref for e in aggregated_evidence],
                )
            ],
            error=(
                AgentError(
                    code="design_specialist_failed",
                    message="One or more Design Intelligence specialists failed",
                    retryable=False,
                )
                if any_failed
                else None
            ),
        )
