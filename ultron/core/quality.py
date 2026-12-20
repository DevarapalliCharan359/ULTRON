"""Lightweight, zero-extra-LLM-call quality control, grounding, and anti-hallucination verifier."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


_RE_PRIVATE_REASONING = re.compile(
    r"<(?:think|thinking|reasoning|scratchpad)>[\s\S]*?</(?:think|thinking|reasoning|scratchpad)>\s*",
    re.IGNORECASE,
)
_RE_UNVERIFIED_TOOL_CLAIM = re.compile(
    r"\b(?:i(?:'ve|\s+have)?\s+(?:just\s+)?(?:searched\s+the\s+web|browsed\s+the\s+internet|checked\s+(?:your|the)\s+inbox|"
    r"opened\s+(?:the|your)\s+file|executed\s+(?:the|your)\s+code|ran\s+the\s+(?:script|tests)|verified\s+(?:this|it)\s+online))\b",
    re.IGNORECASE,
)
_RE_TIME_SENSITIVE = re.compile(
    r"\b(?:latest|today'?s|right\s+now|current\s+(?:price|score|weather|news|ceo|president|version)|who\s+won|breaking\s+news)\b",
    re.IGNORECASE,
)
_RE_UNCERTAINTY_CUE = re.compile(
    r"\b(?:may\s+have\s+changed|cannot\s+verify|can'?t\s+verify|without\s+(?:live|real-time)\s+(?:web|internet)|as\s+of\s+my|might\s+be\s+outdated|not\s+certain|uncertain)\b",
    re.IGNORECASE,
)

_NON_TOOL_ACTIONS = {"llm_chat", "llm_stream", "fast_chat", "cognitive", "universal_offline", "chat", "fallback"}


@dataclass
class QualityReport:
    """Result of lightweight post-generation quality & grounding verification."""

    score: float = 1.0
    flags: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sanitized_text: str = ""


def strip_private_reasoning(text: str) -> tuple[str, bool]:
    """Remove raw private thinking tags (<think>...</think>) from user-facing output."""
    if not text:
        return "", False
    cleaned, count = _RE_PRIVATE_REASONING.subn("", text)
    return cleaned.strip(), count > 0


def deduplicate_paragraphs(text: str) -> tuple[str, bool]:
    """Collapse exact duplicated consecutive paragraphs to prevent repetition."""
    if not text or "\n\n" not in text:
        return text, False
    parts = [p.strip() for p in re.split(r"\n\s*\n", text)]
    out: list[str] = []
    removed = False
    prev_norm = ""
    for p in parts:
        if not p:
            continue
        norm = re.sub(r"\s+", " ", p).lower()
        if norm == prev_norm and len(norm) >= 24:
            removed = True
            continue
        out.append(p)
        prev_norm = norm
    return "\n\n".join(out), removed


def run_quality_control(
    reply: str,
    user_text: str = "",
    action_name: str = "",
    *,
    web_used: bool = False,
    model_used: str = "",
    fallback_from: str = "",
    disclose_fallback: bool = True,
) -> QualityReport:
    """Inspect and lightly sanitize a reply without adding extra LLM latency."""
    flags: list[str] = []
    warnings: list[str] = []
    score = 1.0
    txt = (reply or "").strip()

    if not txt:
        return QualityReport(score=0.0, flags=["empty_response"], sanitized_text="")

    # 1. Strip leaked internal reasoning tags
    txt, stripped_think = strip_private_reasoning(txt)
    if stripped_think:
        flags.append("stripped_private_reasoning")

    # 2. Collapse exact duplicate consecutive paragraphs
    txt, deduped = deduplicate_paragraphs(txt)
    if deduped:
        flags.append("removed_repetition")
        score -= 0.05

    # 3. Guard against claiming external tool execution that never occurred
    if action_name in _NON_TOOL_ACTIONS and not web_used and _RE_UNVERIFIED_TOOL_CLAIM.search(txt):
        flags.append("unverified_tool_claim")
        warnings.append("Note: No live external tool (web, file, inbox, or code runner) was executed for this turn.")
        score -= 0.25

    # 4. Flag unverified time-sensitive responses when live web retrieval did not run
    if (
        action_name in _NON_TOOL_ACTIONS
        and not web_used
        and _RE_TIME_SENSITIVE.search(user_text or "")
        and not _RE_UNCERTAINTY_CUE.search(txt)
    ):
        flags.append("unverified_current_info")
        warnings.append("Note: Live web retrieval was not used for this time-sensitive question, so current details may have changed.")
        score -= 0.15

    # 5. Transparent fallback disclosure (never silently downgrade to a weaker model)
    if fallback_from and disclose_fallback:
        flags.append("model_fallback")
        warnings.append(f"Note: Requested model `{fallback_from}` was unavailable; answered using `{model_used or 'fallback model'}`.")

    if warnings:
        txt = f"{txt}\n\n" + "\n".join(f"*({w})*" for w in warnings)

    return QualityReport(
        score=max(0.0, round(score, 2)),
        flags=flags,
        warnings=warnings,
        sanitized_text=txt,
    )
