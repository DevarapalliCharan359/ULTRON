"""Multi-Step DAG Planning Engine, Deterministic Math Verifier, and Evidence-Based Confidence Engine.

Implements:
- Dependency-aware task decomposition (`TaskPlan`, `PlanStep`) with topological sorting, cycle
  detection, resource/time estimation, risk aggregation, failure adaptation, and verification.
- Deterministic mathematical verification using `sympy` (when installed) + `eval_safe_math`.
- Evidence-based confidence tiers (`verified`, `strongly_supported`, `reasonable_assumption`,
  `uncertain`, `unknown`) without fabricated self-reported percentages.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any

from ultron.core.safety import eval_safe_math

CONFIDENCE_TIERS: tuple[str, ...] = (
    "verified",
    "strongly_supported",
    "reasonable_assumption",
    "uncertain",
    "unknown",
)

_HIGH_RISK_PATTERNS = re.compile(
    r"\b(?:delete|remove|uninstall|wipe|format|registry|shutdown|restart|kill\s+process|"
    r"install|elevat(?:e|ed)|admin|overwrite|push\s+--force|drop\s+table)\b",
    re.IGNORECASE,
)


@dataclass
class PlanStep:
    """Single executable unit in a dependency-aware ULTRON task plan."""

    step_id: str
    title: str
    description: str = ""
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    estimated_seconds: int = 5
    risk_level: str = "safe"  # safe|confirm|blocked
    status: str = "pending"   # pending|running|completed|failed|skipped|awaiting_approval|blocked
    result_summary: str = ""
    verification_note: str = ""
    retries: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TaskPlan:
    """Structured multi-step execution plan with dependency validation and risk metadata."""

    objective: str
    steps: list[PlanStep] = field(default_factory=list)
    overall_risk: str = "safe"
    total_estimated_seconds: int = 0
    requires_approval_steps: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "objective": self.objective,
            "steps": [s.to_dict() for s in self.steps],
            "overall_risk": self.overall_risk,
            "total_estimated_seconds": self.total_estimated_seconds,
            "requires_approval_steps": list(self.requires_approval_steps),
            "notes": list(self.notes),
        }

    def execution_order(self) -> list[str]:
        """Return a deterministic topological ordering of step IDs; raises ValueError on cycles."""
        by_id = {s.step_id: s for s in self.steps}
        indeg: dict[str, int] = {s.step_id: 0 for s in self.steps}
        children: dict[str, list[str]] = {s.step_id: [] for s in self.steps}
        for s in self.steps:
            for dep in s.depends_on:
                if dep not in by_id:
                    raise ValueError(f"Step '{s.step_id}' depends on unknown step '{dep}'.")
                indeg[s.step_id] += 1
                children[dep].append(s.step_id)
        q: deque[str] = deque([sid for sid, deg in indeg.items() if deg == 0])
        order: list[str] = []
        while q:
            cur = q.popleft()
            order.append(cur)
            for ch in children[cur]:
                indeg[ch] -= 1
                if indeg[ch] == 0:
                    q.append(ch)
        if len(order) != len(self.steps):
            raise ValueError("Circular dependency detected in execution plan.")
        return order

    def next_runnable_steps(self) -> list[PlanStep]:
        """Return pending steps whose dependencies have all completed."""
        done = {s.step_id for s in self.steps if s.status == "completed"}
        return [
            s for s in self.steps
            if s.status == "pending" and all(d in done for d in s.depends_on)
        ]

    def verify_completion(self) -> dict[str, Any]:
        """Verify final plan status honestly; never claim completion if steps failed or remain pending."""
        total = len(self.steps)
        completed = [s.step_id for s in self.steps if s.status == "completed"]
        failed = [s.step_id for s in self.steps if s.status == "failed"]
        pending = [s.step_id for s in self.steps if s.status in {"pending", "running", "awaiting_approval"}]
        blocked = [s.step_id for s in self.steps if s.status == "blocked"]
        ok = (total > 0 and len(completed) == total and not failed and not pending and not blocked)
        return {
            "ok": ok,
            "total": total,
            "completed": completed,
            "failed": failed,
            "pending": pending,
            "blocked": blocked,
            "summary": (
                f"All {total} step(s) verified complete."
                if ok
                else f"{len(completed)}/{total} completed; failed={failed}, pending={pending}, blocked={blocked}."
            ),
        }


class PlanningEngine:
    """Decomposes complex objectives into validated DAG plans and adapts on failures."""

    def __init__(self, llm_router: Any = None) -> None:
        self.llm = llm_router

    def create_plan(self, objective: str, *, context: str = "", use_llm: bool = False) -> TaskPlan:
        """Build a dependency-ordered execution plan (deterministic first, optional LLM enrichment)."""
        clean = (objective or "").strip()
        if not clean:
            return TaskPlan(objective="", steps=[], notes=["Empty objective."])

        steps: list[PlanStep] = []
        if use_llm and self.llm is not None and hasattr(self.llm, "has_fast_llm") and self.llm.has_fast_llm():
            steps = self._plan_via_llm(clean, context=context)

        if not steps:
            steps = self._decompose_deterministic(clean)

        plan = self._finalize_plan(clean, steps)
        plan.execution_order()  # Validate DAG is acyclic
        return plan

    def _decompose_deterministic(self, objective: str) -> list[PlanStep]:
        """Decompose multi-clause objectives into reliable dependency-ordered steps."""
        raw_clauses = [
            c.strip(" .;")
            for c in re.split(r"\b(?:and\s+then|then|after\s+that|finally)\b|[;\n]+", objective, flags=re.IGNORECASE)
            if c.strip(" .;")
        ]
        if len(raw_clauses) == 1:
            # Also handle comma/and-joined multi-tool objectives lightly
            raw_clauses = [objective]

        steps: list[PlanStep] = [
            PlanStep(
                step_id="s1",
                title="Analyze objective & retrieve context",
                description=f"Clarify requirements, retrieve relevant memory/project context for: {objective[:160]}",
                tool="context_retrieve",
                depends_on=[],
                estimated_seconds=3,
                risk_level="safe",
            )
        ]
        prev_id = "s1"
        for idx, clause in enumerate(raw_clauses, start=2):
            sid = f"s{idx}"
            tool, est = self._infer_tool_and_cost(clause)
            risk = "confirm" if _HIGH_RISK_PATTERNS.search(clause) else "safe"
            steps.append(
                PlanStep(
                    step_id=sid,
                    title=clause[:72],
                    description=clause,
                    tool=tool,
                    depends_on=[prev_id],
                    estimated_seconds=est,
                    risk_level=risk,
                )
            )
            prev_id = sid

        steps.append(
            PlanStep(
                step_id=f"s{len(steps) + 1}",
                title="Verify results & summarize outcome",
                description="Verify outputs, check for errors/gaps, and deliver a concise summary.",
                tool="verify",
                depends_on=[prev_id],
                estimated_seconds=4,
                risk_level="safe",
            )
        )
        return steps

    @staticmethod
    def _infer_tool_and_cost(clause: str) -> tuple[str, int]:
        low = clause.lower()
        if re.search(r"\b(?:research|search|look\s+up|find\s+sources|compare|docs|paper)\b", low):
            return "research", 15
        if re.search(r"\b(?:test|pytest|unittest|run\s+tests|verify\s+build)\b", low):
            return "project_run_tests", 20
        if re.search(r"\b(?:code|implement|write|refactor|fix\s+bug|patch|script)\b", low):
            return "coding", 25
        if re.search(r"\b(?:diagnostic|health|cpu|ram|disk|storage|system)\b", low):
            return "system_health", 5
        if re.search(r"\b(?:file|folder|directory|search\s+files|organi[sz]e|backup)\b", low):
            return "filesystem", 10
        if re.search(r"\b(?:calculate|compute|solve|math|equation|integral|derivative)\b", low):
            return "math_eval", 4
        if re.search(r"\b(?:report|document|summary|export)\b", low):
            return "write_report", 8
        return "reasoning", 8

    def _plan_via_llm(self, objective: str, *, context: str = "") -> list[PlanStep]:
        from ultron.core.llm_providers import extract_json_object

        prompt = (
            f"Objective: {objective}\n"
            + (f"Context:\n{context[:1200]}\n" if context else "")
            + 'Return ONLY JSON: {"steps": [{"step_id": "s1", "title": "...", "description": "...", '
            '"tool": "...", "depends_on": [], "estimated_seconds": 10, "risk_level": "safe|confirm"}]}'
        )
        try:
            res = self.llm.generate(
                prompt,
                system_prompt="You are ULTRON's task planner. Create concise, dependency-ordered executable steps.",
                temperature=0.1,
                max_tokens=900,
                background=True,
            )
            if not getattr(res, "ok", False):
                return []
            data = extract_json_object(getattr(res, "text", "") or "")
            raw_steps = (data or {}).get("steps") if isinstance(data, dict) else None
            if not isinstance(raw_steps, list) or not raw_steps:
                return []
            steps: list[PlanStep] = []
            valid_ids = {str(s.get("step_id") or f"s{i}") for i, s in enumerate(raw_steps, 1) if isinstance(s, dict)}
            for i, s in enumerate(raw_steps[:12], 1):
                if not isinstance(s, dict):
                    continue
                sid = str(s.get("step_id") or f"s{i}")
                deps = [str(d) for d in (s.get("depends_on") or []) if str(d) in valid_ids and str(d) != sid]
                risk = str(s.get("risk_level") or "safe").lower()
                if risk not in {"safe", "confirm", "blocked"}:
                    risk = "safe"
                if _HIGH_RISK_PATTERNS.search(str(s.get("description") or "") + " " + str(s.get("title") or "")):
                    risk = "confirm"
                steps.append(
                    PlanStep(
                        step_id=sid,
                        title=str(s.get("title") or sid)[:80],
                        description=str(s.get("description") or ""),
                        tool=str(s.get("tool") or "reasoning"),
                        depends_on=deps,
                        estimated_seconds=max(1, min(600, int(s.get("estimated_seconds") or 8))),
                        risk_level=risk,
                    )
                )
            return steps
        except Exception:
            return []

    @staticmethod
    def _finalize_plan(objective: str, steps: list[PlanStep]) -> TaskPlan:
        approval_steps = [s.step_id for s in steps if s.risk_level == "confirm"]
        has_blocked = any(s.risk_level == "blocked" for s in steps)
        overall_risk = "blocked" if has_blocked else ("confirm" if approval_steps else "safe")
        total_sec = sum(max(1, int(s.estimated_seconds)) for s in steps)
        notes: list[str] = []
        if approval_steps:
            notes.append(f"Explicit user approval required before executing step(s): {', '.join(approval_steps)}.")
        return TaskPlan(
            objective=objective,
            steps=steps,
            overall_risk=overall_risk,
            total_estimated_seconds=total_sec,
            requires_approval_steps=approval_steps,
            notes=notes,
        )

    @staticmethod
    def adapt_on_failure(plan: TaskPlan, failed_step_id: str, error: str, *, max_retries: int = 1) -> dict[str, Any]:
        """Adapt a plan after a step fails: retry once when transient, otherwise mark dependents blocked."""
        by_id = {s.step_id: s for s in plan.steps}
        step = by_id.get(failed_step_id)
        if not step:
            return {"action": "unknown_step", "step_id": failed_step_id}
        step.result_summary = f"Error: {error[:240]}"
        if step.retries < max_retries and step.risk_level == "safe":
            step.retries += 1
            step.status = "pending"
            return {"action": "retry", "step_id": failed_step_id, "retry": step.retries}
        step.status = "failed"
        blocked: list[str] = []
        for s in plan.steps:
            if failed_step_id in s.depends_on and s.status == "pending":
                s.status = "blocked"
                s.verification_note = f"Blocked by failed dependency '{failed_step_id}'."
                blocked.append(s.step_id)
        return {"action": "block_dependents", "step_id": failed_step_id, "blocked_steps": blocked}


def verify_math_expressions(text: str) -> dict[str, Any]:
    """Deterministically verify inline arithmetic/algebraic equality claims using SymPy or eval_safe_math."""
    from ultron.core.orchestrator import _is_standalone_math_claim

    prose = re.sub(r"```[\s\S]*?```", "", text or "")
    pattern = re.compile(
        r"(?<![a-zA-Z0-9_.·⋅∙×÷*/+\-^(])(-?\d+(?:\.\d+)?)\s*([+\-*×/^])\s*(-?\d+(?:\.\d+)?)\s*=\s*(-?\d+(?:\.\d+)?)(?![a-zA-Z0-9_·⋅∙×÷*/+\-^]|\.\d)"
    )
    checked = 0
    errors: list[dict[str, str]] = []
    for m in pattern.finditer(prose):
        if not _is_standalone_math_claim(prose, m.start(), m.end()):
            continue
        a_s, op, b_s, claimed_s = m.group(1), m.group(2), m.group(3), m.group(4)
        norm_op = "*" if op == "×" else ("**" if op == "^" else op)
        expr = f"{a_s}{norm_op}{b_s}"
        actual = eval_safe_math(expr.replace("**", "^"))
        if actual is None:
            try:
                import sympy as sp  # type: ignore

                actual = float(sp.sympify(expr).evalf())
            except Exception:
                continue
        try:
            claimed = float(claimed_s)
        except ValueError:
            continue
        checked += 1
        if abs(actual - claimed) > 0.01:
            actual_fmt = str(int(actual)) if float(actual).is_integer() else f"{actual:g}"
            errors.append({
                "expression": f"{a_s} {op} {b_s}",
                "claimed": claimed_s,
                "actual": actual_fmt,
            })
    return {"ok": len(errors) == 0, "checked": checked, "errors": errors}


@dataclass
class ConfidenceAssessment:
    """Evidence-based confidence classification (never an arbitrary self-reported percentage)."""

    tier: str  # verified|strongly_supported|reasonable_assumption|uncertain|unknown
    basis: str
    evidence_count: int = 0
    has_conflicts: bool = False
    verification_passed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ConfidenceEngine:
    """Determines honest evidence tiers from verification status, source reliability, and conflicts."""

    def assess(
        self,
        *,
        deterministic_verified: bool = False,
        authoritative_sources: int = 0,
        total_sources: int = 0,
        project_grounded: bool = False,
        has_conflicts: bool = False,
        time_sensitive_unverified: bool = False,
        missing_evidence: bool = False,
        self_check_passed: bool = True,
    ) -> ConfidenceAssessment:
        if missing_evidence:
            return ConfidenceAssessment(
                tier="unknown",
                basis="Insufficient verified evidence or required data is unavailable.",
                evidence_count=total_sources,
                has_conflicts=has_conflicts,
                verification_passed=self_check_passed,
            )
        if not self_check_passed or has_conflicts or time_sensitive_unverified:
            reasons: list[str] = []
            if not self_check_passed:
                reasons.append("verification flagged an issue")
            if has_conflicts:
                reasons.append("sources disagree")
            if time_sensitive_unverified:
                reasons.append("time-sensitive claim lacked live verification")
            return ConfidenceAssessment(
                tier="uncertain",
                basis="Marked uncertain because " + "; ".join(reasons) + ".",
                evidence_count=total_sources,
                has_conflicts=has_conflicts,
                verification_passed=self_check_passed,
            )
        if deterministic_verified or (authoritative_sources >= 2):
            return ConfidenceAssessment(
                tier="verified",
                basis=(
                    "Verified by deterministic tool/calculation."
                    if deterministic_verified
                    else f"Corroborated by {authoritative_sources} authoritative source(s)."
                ),
                evidence_count=max(1, total_sources) if deterministic_verified else authoritative_sources,
                has_conflicts=False,
                verification_passed=True,
            )
        if project_grounded or authoritative_sources == 1 or total_sources >= 2:
            return ConfidenceAssessment(
                tier="strongly_supported",
                basis=(
                    "Grounded in actual local project files/Git state."
                    if project_grounded
                    else f"Supported by {total_sources} retrieved source(s) without detected conflict."
                ),
                evidence_count=max(1, total_sources),
                has_conflicts=False,
                verification_passed=True,
            )
        return ConfidenceAssessment(
            tier="reasonable_assumption",
            basis="Derived from model reasoning and available context without direct external verification.",
            evidence_count=total_sources,
            has_conflicts=False,
            verification_passed=True,
        )
