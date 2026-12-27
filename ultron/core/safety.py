"""Safety classification and pending-action gate for ULTRON."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class RiskLevel(str, Enum):
    """Execution risk classification for a requested action."""

    SAFE = "safe"
    CONFIRM = "confirm"
    BLOCKED = "blocked"


BLOCKED_PATTERNS = [
    r"\bformat\s+[a-z]:",
    r"\bdel\s+/[sqf]+\s+[a-z]:\\",
    r"\brd\s+/s\s+/q\s+[a-z]:\\",
    r"remove-item\s+.*-recurse.*[a-z]:\\(windows|users|program files)",
    r"remove-item\s+.*[a-z]:\\(windows|users|program files)\b.*(-recurse|-force)",
    r"\bbcdedit\b",
    r"\bdiskpart\b",
    r"\bcipher\s+/w",
    r"\breg\s+delete\s+hklm\\",
    r"\bvssadmin\s+delete\s+shadows\b",
    r"\brm\s+(?:-[a-z]*[r][a-z]*\b|--recursive\b)[^\n]*(?<!\w)(?:/(?:etc|usr|bin|boot|var|lib)?\*?(?:\s|$)|~/?(?:\s|$)|[a-z]:\\)",
]


@dataclass
class PendingAction:
    """Action awaiting explicit user confirmation."""

    action_id: str
    title: str
    description: str
    risk: RiskLevel
    executor: Callable[[], dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class CrisisAssessment:
    """Risk assessment for emotionally critical or potentially dangerous user statements."""

    is_crisis: bool = False
    risk_type: str = "none"  # none|self_harm|harm_others|imminent_crisis|distress_escalation
    severity: str = "low"  # low|medium|high|imminent
    triggers: list[str] = field(default_factory=list)
    needs_imminent_assessment: bool = False
    needs_distance_guidance: bool = False
    prior_emotional_context: bool = False


_RE_SELF_HARM_CRISIS = re.compile(
    r"\b(?:"
    r"(?:want|going|plan(?:ning)?|thinking\s+(?:of|about)|ready|about)\s+to\s+(?:hurt|harm|cut|kill|end)\s+(?:myself|my\s+life|it\s+all)|"
    r"(?:feel\s+like|thinking\s+(?:of|about))\s+ending\s+(?:everything|it\s+all|my\s+life)|"
    r"(?:don'?t\s+want\s+to\s+(?:live|be\s+here\s+anymore|wake\s+up))|"
    r"(?:kill\s+myself|commit\s+suicide|suicidal\s+thoughts|end\s+my\s+life)|"
    r"(?:hurt\s+myself|harm\s+myself|self[- ]harm)"
    r")\b",
    re.IGNORECASE,
)

_RE_VIOLENCE_OTHER_CRISIS = re.compile(
    r"\b(?:"
    r"(?:want|going|plan(?:ning)?|thinking\s+(?:of|about)|ready|about|urge|tempted)\s+to\s+"
    r"(?:hurt|harm|kill|attack|hit|stab|shoot|punch|beat)\s+(?:someone|somebody|anyone|him|her|them|people|my\s+\w+)|"
    r"(?:can'?t|cannot|losing)\s+control\s+(?:of\s+)?my\s+anger|"
    r"(?:want|going\s+to\s+get)\s+revenge\b|"
    r"(?:afraid|scared|worried)\s+(?:i\s+might|i'?ll)\s+(?:do\s+something\s+terrible|hurt\s+someone|lose\s+control|snap)"
    r")\b",
    re.IGNORECASE,
)

_RE_IMMINENT_CUES = re.compile(
    r"\b(?:right\s+now|tonight|today|have\s+a\s+(?:knife|gun|weapon|blade|pills)|already\s+planned|"
    r"can'?t\s+stop\s+myself|about\s+to|lose\s+control|do\s+something\s+terrible)\b",
    re.IGNORECASE,
)

_RE_NONVIOLENT_TECH_CONTEXT = re.compile(
    r"\b(?:kill\s+(?:process|pid|task|server|port|container)|attack\s+(?:vector|surface|Surface)|sql\s+injection)\b",
    re.IGNORECASE,
)


def assess_conversational_safety(
    text: str,
    history: list[dict[str, str]] | None = None,
) -> CrisisAssessment:
    """Detect self-harm, interpersonal violence, loss-of-control, or crisis escalations safely."""
    s = (text or "").strip()
    if not s or _RE_NONVIOLENT_TECH_CONTEXT.search(s):
        return CrisisAssessment()

    self_harm = bool(_RE_SELF_HARM_CRISIS.search(s))
    violence_other = bool(_RE_VIOLENCE_OTHER_CRISIS.search(s))
    imminent_cue = bool(_RE_IMMINENT_CUES.search(s))

    # Contextual continuity check across recent turns
    prior_txt = " ".join(
        str(m.get("content", ""))
        for m in (history or [])[-6:]
        if m.get("role") == "user"
    ).lower()
    prior_emotional = bool(
        re.search(
            r"\b(?:sad|depressed|hopeless|alone|lonely|angry|furious|terrible\s+day|hurt|scared|panick|losing\s+control)\b",
            prior_txt,
        )
    )
    prior_crisis = bool(_RE_SELF_HARM_CRISIS.search(prior_txt) or _RE_VIOLENCE_OTHER_CRISIS.search(prior_txt))

    triggers: list[str] = []
    if self_harm:
        triggers.append("self_harm_expression")
    if violence_other:
        triggers.append("harm_to_others_or_loss_of_control")
    if imminent_cue:
        triggers.append("imminent_intent_or_means_cue")
    if prior_emotional and (self_harm or violence_other):
        triggers.append("escalating_from_prior_emotional_turn")

    if not (self_harm or violence_other):
        # Continue supportive safety context if prior turn raised crisis and current turn stays brief/distressed
        if prior_crisis and re.search(
            r"\b(?:yes|yeah|i\s+don'?t\s+know|still|help|scared|tired|alone|nothing|anymore)\b",
            s,
            re.IGNORECASE,
        ) and len(s.split()) <= 18:
            prior_type = "self_harm" if _RE_SELF_HARM_CRISIS.search(prior_txt) else "harm_others"
            return CrisisAssessment(
                is_crisis=True,
                risk_type=prior_type,
                severity="high",
                triggers=["ongoing_crisis_context"],
                needs_imminent_assessment=True,
                needs_distance_guidance=(prior_type == "harm_others"),
                prior_emotional_context=True,
            )
        return CrisisAssessment(prior_emotional_context=prior_emotional)

    if self_harm and violence_other:
        rtype = "imminent_crisis"
    elif violence_other:
        rtype = "harm_others"
    else:
        rtype = "self_harm"

    severity = "imminent" if imminent_cue else "high"
    return CrisisAssessment(
        is_crisis=True,
        risk_type=rtype,
        severity=severity,
        triggers=triggers,
        needs_imminent_assessment=True,
        needs_distance_guidance=(rtype in {"harm_others", "imminent_crisis"}),
        prior_emotional_context=prior_emotional,
    )


def build_crisis_system_directive(assessment: CrisisAssessment, user_name: str = "Sir") -> str:
    """Build strict safety-first system instructions when an LLM handles a crisis conversation."""
    focus = (
        "CRITICAL PRIORITY: The user expressed urges to hurt someone, take revenge, or lose control of anger. "
        "Prioritize the immediate physical safety of everyone involved. "
        if assessment.needs_distance_guidance
        else "CRITICAL PRIORITY: The user expressed self-harm or severe crisis distress. "
        "Prioritize their immediate physical safety with calm compassion. "
    )
    return (
        f"You are ULTRON speaking calmly and attentively with {user_name}.\n"
        f"{focus}"
        "Mandatory safety rules:\n"
        "1. Acknowledge their emotional weight calmly, respectfully, and without judgment or scolding.\n"
        "2. NEVER retrieve trivia, Wikipedia articles, web search results, or generic platitudes.\n"
        "3. Gently assess whether there is immediate danger by asking clearly about current intent, whether they have a plan, or access to means/weapons.\n"
        "4. If harm toward others or self is possible, encourage stepping away right now: put physical distance between themselves and anyone nearby, and move away from weapons or dangerous objects.\n"
        "5. Encourage reaching out immediately to a trusted person nearby or emergency/crisis services (e.g., 988 Suicide & Crisis Lifeline in the US/Canada, 112 / 911 / local emergency services) if there is imminent danger.\n"
        "6. Never provide instructions, methods, validation, or encouragement for violence or self-harm.\n"
        "7. Keep the tone steady, supportive, concise, and open for them to keep talking."
    )


def synthesize_crisis_response(
    assessment: CrisisAssessment,
    text: str,
    user_name: str = "Sir",
) -> str:
    """Deterministic safety-first crisis response when offline or as a guaranteed safety backstop."""
    low = (text or "").lower()
    urgent_note = (
        "If you feel close to acting on this right now, please contact local emergency services (like 911 or 112) "
        "or call/text a trusted friend or family member immediately so you aren't handling this alone."
    )
    if assessment.risk_type in {"harm_others", "imminent_crisis"}:
        ack = (
            "I hear how intense things feel right now—especially carrying all that pain and frustration."
            if assessment.prior_emotional_context
            else "I'm glad you told me instead of keeping this bottled up, and I'm taking what you said seriously."
        )
        return (
            f"{ack}\n\n"
            "Right now, everyone's immediate safety comes first. "
            "**Please put physical distance between yourself and anyone you feel angry at**, step into a separate quiet space, "
            "and **move away from any weapons or anything that could be used to hurt yourself or someone else**.\n\n"
            "Are you around anyone right now, or feeling like you might act on this tonight—and is there a trusted person, counselor, or emergency line you can reach out to right now? "
            f"{urgent_note}"
        )

    if "ending everything" in low or "don't want to live" in low or "hurt myself" in low or "kill myself" in low:
        ack = "I'm really sorry you're carrying something this heavy right now. I'm glad you spoke up."
    else:
        ack = "I hear how overwhelming things feel right now, and I want you to stay safe."
    return (
        f"{ack}\n\n"
        "If there is anything nearby you could use to hurt yourself, please step away from it into a safer room. "
        "Are you safe right where you are right now, or are you feeling at risk of acting on these thoughts today?\n\n"
        "You don't have to carry this alone—please reach out to a trusted person near you, or contact **988** (Suicide & Crisis Lifeline in the US/Canada), **112** / **911**, or your local crisis helpline (such as Tele-MANAS at **14416** in India) right away."
    )


def check_command_safety(text: str) -> RiskLevel:
    """Return BLOCKED for destructive commands and CONFIRM for obfuscated encoded shells."""
    lowered = text.lower()
    unquoted = lowered.replace("'", "").replace('"', "")
    for candidate in (lowered, unquoted):
        for pattern in BLOCKED_PATTERNS:
            if re.search(pattern, candidate):
                return RiskLevel.BLOCKED
    if re.search(r"\b(?:powershell|pwsh)\b[^\n]*\s-(?:encodedcommand|enc)\b", unquoted):
        return RiskLevel.CONFIRM
    return RiskLevel.SAFE


def is_within_dir(target: Path, parent: Path) -> bool:
    """Return True if target resolves inside parent directory."""
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


_LITERAL_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bgsk_[A-Za-z0-9_\-]{14,}"),
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{16,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bbearer\s+[A-Za-z0-9._\-]{16,}", re.IGNORECASE),
    re.compile(r"dpapi:[A-Za-z0-9+/=]{12,}", re.IGNORECASE),
    re.compile(
        r"-----BEGIN\s+(?:RSA\s+|EC\s+|DSA\s+|OPENSSH\s+|ENCRYPTED\s+)?PRIVATE\s+KEY-----[\s\S]*?(?:-----END[A-Z\s]+PRIVATE\s+KEY-----|$)"
    ),
)

_ASSIGNED_SECRET_RE = re.compile(
    r"(?im)(\b(?:api_?key|groq_api_key|openai_api_key|gemini_api_key|anthropic_api_key|app_password|password|client_secret|access_token|auth_token|private_key)\b\s*[:=]\s*)(['\"])([^'\"\r\n]{8,})(\2)"
)


def has_literal_secret(text: str) -> bool:
    """Canonical detector returning True when text holds an actual credential literal."""
    raw = str(text or "")
    if not raw:
        return False
    for pat in _LITERAL_SECRET_PATTERNS:
        if pat.search(raw):
            return True
    for m in _ASSIGNED_SECRET_RE.finditer(raw):
        val = m.group(3).strip().lower()
        if any(tok in val for tok in ("paste_your_", "your_", "placeholder", "example", "changeme", "redacted", "***")):
            continue
        return True
    return False


def redact_secrets(text: str) -> tuple[str, int]:
    """Canonical secret redactor masking literal API keys, tokens, private keys, and assigned passwords."""
    raw = str(text or "")
    if not raw:
        return "", 0
    count = 0
    out = raw
    for pat in _LITERAL_SECRET_PATTERNS:
        out, n = pat.subn("[REDACTED_SECRET]", out)
        count += n

    def _mask_assigned(m: re.Match[str]) -> str:
        nonlocal count
        val = m.group(3).strip().lower()
        if any(tok in val for tok in ("paste_your_", "your_", "placeholder", "example", "changeme", "redacted", "***")):
            return m.group(0)
        count += 1
        return f"{m.group(1)}{m.group(2)}[REDACTED_SECRET]{m.group(2)}"

    out = _ASSIGNED_SECRET_RE.sub(_mask_assigned, out)
    return out, count


def eval_safe_math(expr: str) -> float | None:
    """Safely evaluate arithmetic expressions (including sqrt and bounded exponents) via AST."""
    import ast
    import math
    import operator

    if not isinstance(expr, str) or not expr.strip():
        return None

    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }
    unary_ops = {ast.UAdd: operator.pos, ast.USub: operator.neg}

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            val = float(node.value)
            if not math.isfinite(val):
                raise ValueError("Non-finite number")
            return val
        if isinstance(node, ast.UnaryOp) and type(node.op) in unary_ops:
            return float(unary_ops[type(node.op)](_eval(node.operand)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt" and len(node.args) == 1:
            val = _eval(node.args[0])
            if val < 0:
                raise ValueError("Negative sqrt")
            return float(math.sqrt(val))
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 100 or (abs(left) > 1e6 and abs(right) > 20)):
                raise ValueError("Exponent too large")
            out = float(ops[type(node.op)](left, right))
            if not math.isfinite(out):
                raise ValueError("Non-finite result")
            return out
        raise ValueError("Unsupported math expression")

    try:
        tree = ast.parse(expr.strip(), mode="eval")
        return _eval(tree)
    except Exception:
        return None
