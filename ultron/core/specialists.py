"""Modular Multi-Agent Specialist Coordinator for ULTRON (single personality synthesis)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

SPECIALIST_ROLES: dict[str, dict[str, str]] = {
    "research": {
        "name": "Research Specialist",
        "model_role": "research",
        "directive": (
            "Synthesize verifiable facts, compare credible sources, distinguish evidence from speculation, "
            "and never invent citations or URLs."
        ),
    },
    "coding": {
        "name": "Coding Specialist",
        "model_role": "programming",
        "directive": (
            "Design clean, idiomatic, secure, edge-case-safe code. Catch bugs, complexity bottlenecks, "
            "and security flaws clearly."
        ),
    },
    "math": {
        "name": "Mathematics Specialist",
        "model_role": "math",
        "directive": (
            "Derive and double-check numerical results, algebraic steps, units, and boundary conditions carefully."
        ),
    },
    "creative": {
        "name": "Creative Specialist",
        "model_role": "creative",
        "directive": (
            "Produce vivid, original, tightly structured concepts, writing, or angles tailored to the user's goal."
        ),
    },
    "sysadmin": {
        "name": "System Administration Specialist",
        "model_role": "general",
        "directive": (
            "Advise on safe Windows 11 diagnostics, least-privilege automation, rollback steps, and permissions. "
            "Flag destructive actions clearly."
        ),
    },
}


@dataclass
class SpecialistFinding:
    """Output returned by one specialist agent to ULTRON's coordinator."""

    role: str
    ok: bool
    content: str
    model: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SpecialistCoordinator:
    """Delegates multi-domain problems sequentially to specialist roles and unifies output under ULTRON's voice."""

    def __init__(self, llm_router: Any = None) -> None:
        self.llm = llm_router

    def run_specialists(
        self,
        query: str,
        roles: list[str],
        *,
        context: str = "",
        cancel_event: Any = None,
        max_roles: int = 3,
    ) -> list[SpecialistFinding]:
        """Run up to max_roles specialist passes sequentially (RAM/rate-limit friendly on 16 GB laptops)."""
        chosen = [r for r in roles if r in SPECIALIST_ROLES][: max(1, min(5, int(max_roles)))]
        if not chosen:
            return []
        if self.llm is None or not hasattr(self.llm, "has_fast_llm") or not self.llm.has_fast_llm():
            return [
                SpecialistFinding(
                    role=r,
                    ok=False,
                    content="",
                    error="No active LLM backend configured for specialist delegation.",
                )
                for r in chosen
            ]

        findings: list[SpecialistFinding] = []
        for role in chosen:
            if cancel_event is not None and cancel_event.is_set():
                break
            meta = SPECIALIST_ROLES[role]
            prompt = f"User objective: {query.strip()}"
            if context.strip():
                prompt += f"\n\nRelevant context:\n{context[:2000]}"
            prompt += f"\n\nProvide concise, high-signal {meta['name'].lower()} findings (no fluff)."
            tier = "coding" if role == "coding" else ("deep" if role in {"math", "research"} else "normal")
            res = self.llm.generate(
                prompt,
                system_prompt=f"You are ULTRON's internal {meta['name']}. {meta['directive']}",
                temperature=0.2 if role != "creative" else 0.65,
                max_tokens=700,
                route_tier=tier,
                background=True,
            )
            findings.append(
                SpecialistFinding(
                    role=role,
                    ok=bool(getattr(res, "ok", False)),
                    content=str(getattr(res, "text", "") or "").strip(),
                    model=str(getattr(res, "model", "") or ""),
                    error=str(getattr(res, "error", "") or ""),
                )
            )
        return findings

    def synthesize(self, query: str, findings: list[SpecialistFinding], user_name: str = "Sir") -> str:
        """Merge specialist findings into a single cohesive ULTRON response."""
        ok_findings = [f for f in findings if f.ok and f.content]
        if not ok_findings:
            errs = "; ".join(f"{f.role}: {f.error}" for f in findings if f.error) or "No specialist output available."
            return f"Specialist analysis couldn't complete right now ({errs})."
        if len(ok_findings) == 1:
            return ok_findings[0].content

        sections = "\n\n".join(
            f"[{SPECIALIST_ROLES[f.role]['name']}]\n{f.content}" for f in ok_findings
        )
        if self.llm is not None and hasattr(self.llm, "has_fast_llm") and self.llm.has_fast_llm():
            res = self.llm.generate(
                f"User objective: {query}\n\nInternal specialist notes:\n{sections[:4500]}\n\n"
                "Synthesize these into ONE cohesive, sharp, accurate answer. Remove redundancy and reconcile any differences.",
                system_prompt=(
                    f"You are ULTRON speaking with ONE unified voice to {user_name}—brilliant, analytical, confident, "
                    "and concise. Do not refer to internal specialist panels unless helpful."
                ),
                temperature=0.25,
                max_tokens=1100,
                route_tier="deep",
            )
            if getattr(res, "ok", False) and str(getattr(res, "text", "") or "").strip():
                return str(res.text).strip()

        # Clean offline fallback if final synthesis LLM call failed
        return "\n\n".join(
            f"### {SPECIALIST_ROLES[f.role]['name']}\n{f.content}" for f in ok_findings
        )
