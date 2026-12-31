"""ULTRON's Brain: central decision-making orchestrator, event bus, self-correction verifier, and adaptive style learner."""

from __future__ import annotations

import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from ultron.core.quality import normalize_ascii_punct, run_quality_control
from ultron.core.safety import eval_safe_math

ULTRON_EVENTS: tuple[str, ...] = (
    "idle",
    "listening",
    "thinking",
    "researching",
    "speaking",
    "interrupted",
    "task_execution",
    "research",
    "code_update_available",
    "error",
)


class EventBus:
    """Thread-safe event bus notifying external UI/avatar listeners of real backend activity."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []
        self._last_event: dict[str, Any] = {
            "event": "idle",
            "state": "idle",
            "source": "brain",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": {},
        }

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Register a listener callback and return an unsubscribe function."""
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

        def _unsubscribe() -> None:
            with self._lock:
                if callback in self._subscribers:
                    self._subscribers.remove(callback)

        return _unsubscribe

    def emit(
        self,
        event: str,
        *,
        source: str = "brain",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Publish a normalized ULTRON state event without letting subscriber failures disrupt execution."""
        ev = (event or "idle").strip().lower()
        if ev not in ULTRON_EVENTS:
            ev = "idle"
        packet = {
            "event": ev,
            "state": ev,
            "source": str(source or "brain"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": dict(payload or {}),
        }
        with self._lock:
            self._last_event = packet
            subs = list(self._subscribers)
        for cb in subs:
            try:
                cb(packet)
            except Exception:
                continue
        return packet

    @property
    def last_event(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._last_event)


@dataclass
class ExecutionDecision:
    """Structured routing decision produced by ULTRON's central orchestrator for each prompt."""

    primary_capability: str  # direct_chat|reasoning|research|memory|math|coding|file_analysis|vision|desktop|automation|specialist_agents
    capabilities: list[str] = field(default_factory=list)
    model_role: str = "general"  # general|reasoning|programming|research|math|vision|creative
    use_specialists: bool = False
    specialist_roles: list[str] = field(default_factory=list)
    use_web_research: bool = False
    use_memory: bool = False
    use_rag: bool = False
    use_self_check: bool = False
    requires_permission: bool = False
    reasoning_effort: str = "low"  # low|medium|high
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SelfCheckReport:
    """Internal verification result distinguishing certainty, inference, contradictions, and math errors."""

    passed: bool = True
    certainty: str = "inferred"  # certain|inferred|uncertain
    issues: list[str] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    quality_score: float = 1.0
    quality_flags: list[str] = field(default_factory=list)
    sanitized_text: str = ""


_MATH_BIN_OPS = frozenset("+-*/×÷·⋅∙^")


def _is_standalone_math_claim(prose: str, start: int, end: int) -> bool:
    """Return True only when an `a op b = c` match is not part of a larger compound expression."""
    before = prose[:start].rstrip()
    if before and before[-1] in _MATH_BIN_OPS:
        return False
    after = prose[end:].lstrip()
    if after and after[0] in _MATH_BIN_OPS:
        return False
    return True


_RE_MATH_EQ_CLAIM = re.compile(
    r"(?<![a-zA-Z0-9_.·⋅∙×÷*/+\-^(])(-?\d+(?:\.\d+)?)\s*([+\-*×])\s*(-?\d+(?:\.\d+)?)\s*=\s*(-?\d+(?:\.\d+)?)(?![a-zA-Z0-9_·⋅∙×÷*/+\-^]|\.\d)"
)
_RE_ALWAYS_NEVER = re.compile(r"\b([a-z][a-z0-9_\s]{2,28})\s+is\s+(always|never)\b", re.IGNORECASE)
_RE_DESTRUCTIVE_PERM = re.compile(
    r"\b(?:delete|remove|uninstall|install|wipe|format|registry|restart|shutdown|kill\s+process|webcam|camera)\b",
    re.IGNORECASE,
)


class UltronOrchestrator:
    """Central decision-making engine coordinating capabilities, model roles, specialists, and self-checks."""

    def decide(
        self,
        user_text: str,
        *,
        cog: Any = None,
        history: list[dict[str, str]] | None = None,
        has_active_project: bool = False,
        autonomous: bool = False,
    ) -> ExecutionDecision:
        """Analyze a user request and emit the leanest capable execution plan."""
        s = (user_text or "").strip()
        low = s.lower()
        caps: list[str] = []
        spec_roles: list[str] = []

        if autonomous or re.search(r"^(?:run\s+task|execute\s+goal|goal\s*:|autonomously\s+do|complete\s+goal|organi[sz]e\s+my\s+downloads)\b", low):
            caps.append("automation")
        if re.search(r"\b(?:screenshot|look\s+at\s+(?:my\s+)?screen|webcam|camera|analyze\s+image|inspect\s+image|this\s+(?:image|chart|diagram|graph)|what'?s\s+wrong\s+with\s+this\s+(?:code|screenshot))\b", low) or re.search(r"\.(?:png|jpe?g|webp|bmp|gif)\b", low):
            caps.append("vision")
        if re.search(r"\b(?:analyze\s+file|read\s+file|profile\s+data|spreadsheet|xlsx|csv|pdf|docx|indexed\s+docs?|access\s+[a-z]:[\\/]|list\s+(?:the\s+)?(?:folder|directory|files)|inspect\s+(?:the\s+|this\s+)?(?:folder|directory|project|codebase)|learn\s+about\s+yourself|search\s+files|file\s+metadata)\b", low):
            caps.append("file_analysis")
        if re.search(r"\b(?:research|cite\s+sources?|research\s+report|academic\s+paper|latest|current\s+(?:news|price|version|score|ceo)|who\s+won|news\s+today|search\s+docs|documentation\s+for|verify\s+online)\b", low):
            caps.append("research")
        if re.search(r"\b(?:continue\s+working\s+on|remember|what\s+did\s+we\s+discuss|last\s+time|previous\s+decision|earlier\s+conversation|my\s+project|what\s+do\s+you\s+know\s+about\s+me)\b", low):
            caps.append("memory")
        if re.search(r"\b(?:calculate|compute|solve|equation|integral|derivative|matrix|probability|bayes|factorial|gcd|lcm|profit|interest|proof|theorem)\b", low) or re.search(r"\d+\s*[+\-*/^%×]\s*\d+", low):
            caps.append("math")
        if (
            (cog is not None and getattr(cog, "intent_category", "") in {"coding_engineering", "troubleshooting_problem"})
            or re.search(r"\b(?:python|javascript|typescript|java|c\+\+|rust|golang|sql|debug|traceback|refactor|implement|function|class|algorithm|code|script|unit\s+tests?)\b", low)
        ):
            caps.append("coding")
        if re.search(r"\b(?:open|launch|volume|brightness|dark\s+mode|light\s+mode|wi-?fi|dns|services?|processes|downloads|clipboard|lock\s+pc|mute|unmute)\b", low):
            caps.append("desktop")
        if re.search(r"\b(?:write\s+(?:a|an)\s+(?:story|essay|poem|script|pitch|tagline)|brainstorm|creative|invent|names?\s+for)\b", low):
            caps.append("creative")

        is_complex = (
            len(s.split()) >= 22
            or "\n" in s
            or len(caps) >= 2
            or (cog is not None and getattr(cog, "intent_category", "") in {"logical_reasoning", "opinion_critique"})
            or bool(re.search(r"\b(?:compare|trade-?offs?|architecture|multi-step|step\s+by\s+step|plan|evaluate|pros?\s+and\s+cons?|why\s+does)\b", low))
        )
        if is_complex and "reasoning" not in caps and not (caps == ["coding"] and len(s.split()) < 16):
            caps.append("reasoning")

        if not caps:
            caps = ["direct_chat"]

        # Multi-agent specialist delegation ONLY when explicitly requested or high-value multi-domain prompt
        explicit_spec = bool(re.search(r"\b(?:use\s+specialists?|specialist\s+analysis|multi-agent|consult\s+specialists?)\b", low))
        if explicit_spec or (len([c for c in caps if c in {"research", "coding", "math", "creative", "desktop"}]) >= 2 and len(s.split()) >= 10):
            if "research" in caps:
                spec_roles.append("research")
            if "coding" in caps:
                spec_roles.append("coding")
            if "math" in caps:
                spec_roles.append("math")
            if "creative" in caps:
                spec_roles.append("creative")
            if "desktop" in caps or "automation" in caps:
                spec_roles.append("sysadmin")
            spec_roles = spec_roles[:3]

        use_specialists = bool(explicit_spec or len(spec_roles) >= 2)
        if use_specialists and "specialist_agents" not in caps:
            caps.append("specialist_agents")

        # Select primary capability and model role
        priority = (
            "automation",
            "vision",
            "file_analysis",
            "research",
            "coding",
            "math",
            "memory",
            "desktop",
            "specialist_agents",
            "reasoning",
            "creative",
            "direct_chat",
        )
        primary = next((p for p in priority if p in caps), "direct_chat")
        role_map = {
            "vision": "vision",
            "coding": "programming",
            "math": "math",
            "research": "research",
            "creative": "creative",
            "reasoning": "reasoning",
            "specialist_agents": "reasoning",
        }
        model_role = role_map.get(primary, "general")
        if model_role == "general" and "reasoning" in caps:
            model_role = "reasoning"

        effort = "high" if (is_complex or use_specialists or primary in {"automation", "reasoning"}) else (
            "medium" if primary in {"coding", "math", "research", "file_analysis", "vision"} else "low"
        )
        return ExecutionDecision(
            primary_capability=primary,
            capabilities=caps,
            model_role=model_role,
            use_specialists=use_specialists,
            specialist_roles=spec_roles,
            use_web_research=("research" in caps),
            use_memory=("memory" in caps or bool(history)),
            use_rag=(has_active_project and primary in {"coding", "file_analysis", "memory", "reasoning", "research"}),
            use_self_check=(effort != "low"),
            requires_permission=bool(_RE_DESTRUCTIVE_PERM.search(low) or primary == "automation"),
            reasoning_effort=effort,
            rationale=f"Selected `{primary}` ({model_role} role, {effort} effort) across {caps}.",
        )


def self_check_response(
    reply: str,
    user_text: str = "",
    action_name: str = "",
    *,
    web_used: bool = False,
    model_used: str = "",
    fallback_from: str = "",
    disclose_fallback: bool = True,
    decision: ExecutionDecision | None = None,
) -> SelfCheckReport:
    """Internal lightweight response evaluator checking math claims, contradictions, grounding, and certainty."""
    qc = run_quality_control(
        reply,
        user_text=user_text,
        action_name=action_name,
        web_used=web_used,
        model_used=model_used,
        fallback_from=fallback_from,
        disclose_fallback=disclose_fallback,
    )
    txt = qc.sanitized_text
    issues: list[str] = []
    corrections: list[str] = []
    flags = list(qc.flags)
    score = qc.score

    # Determine factual certainty label honestly
    deterministic_actions = {
        "math_eval", "stat_eval", "solve_equation", "quadratic_solve", "gcd_lcm",
        "comb_eval", "perm_eval", "encode_hash", "hmac_digest", "time_date",
        "unit_convert", "provider_status", "awareness", "system_health",
    }
    if action_name in deterministic_actions or (web_used and action_name in {"web_surf", "research"}):
        certainty = "certain"
    elif "unverified_current_info" in flags or "unverified_tool_claim" in flags or re.search(
        r"\b(?:might|maybe|possibly|cannot\s+verify|can't\s+verify|not\s+certain|uncertain|assuming|approx)\b",
        normalize_ascii_punct(txt),
        re.IGNORECASE,
    ):
        certainty = "uncertain"
    else:
        certainty = "inferred"

    # Skip heavy checks on trivial short replies for speed
    if decision is None or decision.use_self_check or len(txt) >= 180:
        # 1. Verify simple inline arithmetic equations claimed in text (skip code fences)
        prose = normalize_ascii_punct(re.sub(r"```[\s\S]*?```", "", txt))
        for m in _RE_MATH_EQ_CLAIM.finditer(prose):
            if not _is_standalone_math_claim(prose, m.start(), m.end()):
                continue
            a_s, op, b_s, claimed_s = m.group(1), m.group(2), m.group(3), m.group(4)
            expr = f"{a_s}{'*' if op == '×' else op}{b_s}"
            actual = eval_safe_math(expr)
            try:
                claimed = float(claimed_s)
            except ValueError:
                continue
            if actual is not None and abs(actual - claimed) > 0.01:
                actual_fmt = str(int(actual)) if float(actual).is_integer() else f"{actual:g}"
                issues.append(f"Arithmetic mismatch: `{a_s} {op} {b_s}` is `{actual_fmt}`, not `{claimed_s}`.")
                corrections.append(f"Check calculation: `{a_s} {op} {b_s} = {actual_fmt}` (not `{claimed_s}`).")
                flags.append("math_mismatch")
                score -= 0.2

        # 2. Detect obvious self-contradictions ("X is always ... X is never ...")
        polarity: dict[str, set[str]] = {}
        for m in _RE_ALWAYS_NEVER.finditer(prose):
            subj = re.sub(r"\s+", " ", m.group(1).strip().lower())
            pol = m.group(2).lower()
            polarity.setdefault(subj, set()).add(pol)
        for subj, pols in polarity.items():
            if {"always", "never"}.issubset(pols):
                issues.append(f"Possible contradiction regarding '{subj}' (described as both always and never).")
                corrections.append(f"Note: Verify whether '{subj}' actually holds always or never depending on context.")
                flags.append("contradiction_detected")
                score -= 0.15

        # 3. Ensure long responses aren't totally off-topic or blank
        if user_text and len(user_text.split()) >= 6 and len(txt) < 12:
            issues.append("Response may be too brief to answer the question.")
            flags.append("too_brief")
            score -= 0.2

    if corrections:
        txt = f"{txt}\n\n" + "\n".join(f"*(Self-check: {c})*" for c in corrections)

    return SelfCheckReport(
        passed=(not issues and "unverified_tool_claim" not in flags),
        certainty=certainty,
        issues=issues,
        corrections=corrections,
        quality_score=max(0.0, round(score, 2)),
        quality_flags=flags,
        sanitized_text=txt,
    )


_MATERIAL_SELF_CHECK_FLAGS = frozenset(
    {"math_mismatch", "contradiction_detected", "unverified_tool_claim", "too_brief"}
)


def revise_answer_with_self_correction(
    draft_text: str,
    report: SelfCheckReport,
    *,
    user_text: str,
    llm_router: Any,
    model_role: str = "reasoning",
    max_tokens: int = 2048,
) -> tuple[str, SelfCheckReport, bool]:
    """Run one targeted LLM revision pass ONLY when material self-check issues are detected.

    Returns (final_text, updated_report, was_revised). Zero latency on clean answers.
    """
    if (
        llm_router is None
        or not (draft_text or "").strip()
        or not report.issues
        or not (_MATERIAL_SELF_CHECK_FLAGS & set(report.quality_flags))
    ):
        return report.sanitized_text, report, False
    # Strip appended self-check footnotes before feeding the draft back for clean rewriting
    clean_draft = re.sub(r"(?:\n\n\*\(Self-check:[^*]+\)\*)+$", "", draft_text or "").strip()
    issues_bullet = "\n".join(f"- {iss}" for iss in report.issues)
    try:
        rev = llm_router.generate(
            (
                f"Original user question:\n{user_text[:1500]}\n\n"
                f"Draft answer:\n{clean_draft[:6000]}\n\n"
                f"Issues detected by verification:\n{issues_bullet}\n\n"
                "Rewrite ONLY what is needed to fix every detected issue cleanly, accurately, and naturally. "
                "Preserve valid code blocks, formatting, tone, and length. "
                "Do NOT apologize, mention self-checking, or add meta-commentary."
            ),
            system_prompt="You are ULTRON performing a silent factual & logical accuracy revision. Return ONLY the improved final answer.",
            temperature=0.1,
            max_tokens=max(512, int(max_tokens)),
            background=True,
        )
        if not getattr(rev, "ok", False) or not (getattr(rev, "text", "") or "").strip():
            return report.sanitized_text, report, False
        candidate = rev.text.strip()
        # Reject revision if it accidentally broke code fences
        if candidate.count("```") % 2 == 1:
            return report.sanitized_text, report, False
        recheck = self_check_response(candidate, user_text=user_text, action_name="llm_stream")
        if recheck.quality_score >= report.quality_score or (len(recheck.issues) < len(report.issues)):
            return recheck.sanitized_text, recheck, True
    except Exception:
        pass
    return report.sanitized_text, report, False


def detect_explanation_style_preference(user_text: str) -> tuple[str, str] | None:
    """Detect durable explanation-style instructions from user phrasing for adaptive learning."""
    low = (user_text or "").strip().lower()
    checks = (
        (r"\b(?:always\s+)?(?:keep\s+(?:answers?|replies|it)\s+(?:short|brief|concise)|be\s+brief|no\s+fluff)\b", "explanation_length", "Prefer concise, direct answers with minimal fluff."),
        (r"\b(?:explain\s+like\s+i'?m\s+(?:5|a\s+beginner)|keep\s+it\s+beginner(?:-friendly)?|simple\s+terms)\b", "explanation_level", "Prefer plain, beginner-friendly explanations with simple analogies."),
        (r"\b(?:deep\s+dive|go\s+in(?:to)?\s+depth|advanced\s+technical\s+level|don'?t\s+oversimplify)\b", "explanation_level", "Prefer deep, rigorous technical explanations without oversimplifying."),
        (r"\b(?:always\s+)?(?:use|show)\s+step[\s-]by[\s-]step\b", "explanation_format", "Prefer structured step-by-step reasoning and explanations."),
    )
    for pat, topic, fact in checks:
        if re.search(pat, low):
            return topic, fact
    return None


def run_critic_verify_pass(
    draft_text: str,
    *,
    user_text: str,
    llm_router: Any = None,
    allow_code_exec: bool = False,
    code_timeout_sec: float = 10.0,
    max_tokens: int = 2048,
) -> dict[str, Any]:
    """Test-time proposer -> adversarial critic -> deterministic verifier -> 1 targeted revision.

    Never fabricates verification results and preserves the original draft if revision does not improve.
    """
    import json

    from ultron.core.code_verifier import extract_python_blocks, verify_reply_python_blocks
    from ultron.core.planning import verify_math_expressions

    current = (draft_text or "").strip()
    if not current:
        return {"ok": False, "final_text": "", "revised": False, "critic_ran": False, "critic_passed": False, "defects": ["empty_draft"]}

    # 1. Deterministic checks first (cheap & exact)
    sc = self_check_response(current, user_text=user_text, action_name="llm_stream")
    math_res = verify_math_expressions(current)
    code_res: dict[str, Any] = {}
    has_code = bool(extract_python_blocks(current))
    if has_code and allow_code_exec:
        vr = verify_reply_python_blocks(current, timeout_sec=code_timeout_sec, allow_execution=True)
        code_res = vr.to_dict()

    defects: list[str] = list(sc.issues)
    for merr in math_res.get("errors") or []:
        defects.append(f"Math error: {merr['expression']} claimed {merr['claimed']}, actual {merr['actual']}.")
    if code_res and code_res.get("executed") and not code_res.get("ok"):
        defects.append(f"Code verification failed: {code_res.get('badge')}. {(code_res.get('stderr') or '')[:500]}")

    # 2. Adversarial critic pass (only when LLM router is supplied)
    critic_ran = False
    critic_passed = len(defects) == 0
    fix_instructions = ""
    if llm_router is not None and hasattr(llm_router, "generate"):
        critic_ran = True
        try:
            c_res = llm_router.generate(
                (
                    f"User prompt:\n{user_text[:1500]}\n\n"
                    f"Draft answer:\n{current[:5500]}\n\n"
                    f"Deterministic findings so far: {defects or 'none'}\n\n"
                    "Act as a skeptical senior engineer/reviewer. Look ONLY for material defects: "
                    "factual/logic errors, wrong math, buggy edge cases, contradictions, or unstated unsafe assumptions. "
                    "Ignore stylistic nitpicks. Return STRICT JSON ONLY:\n"
                    '{"pass": true/false, "defects": ["..."], "fix_instructions": "..."}'
                ),
                system_prompt="Return ONLY valid JSON with keys pass, defects, fix_instructions. Never wrap in markdown prose.",
                temperature=0.0,
                max_tokens=450,
                background=True,
            )
            raw_c = str(getattr(c_res, "text", "") or "").strip()
            if getattr(c_res, "ok", False) and raw_c:
                m_j = re.search(r"\{[\s\S]*\}", raw_c)
                if m_j:
                    parsed = json.loads(m_j.group(0))
                    if isinstance(parsed, dict):
                        critic_defects = [str(d).strip() for d in (parsed.get("defects") or []) if str(d).strip()][:6]
                        if parsed.get("pass") is False and critic_defects:
                            critic_passed = False
                            for cd in critic_defects:
                                if cd not in defects:
                                    defects.append(cd)
                        fix_instructions = str(parsed.get("fix_instructions") or "").strip()[:1000]
        except Exception:
            pass

    if not defects or llm_router is None or not hasattr(llm_router, "generate"):
        return {
            "ok": len(defects) == 0,
            "final_text": current,
            "revised": False,
            "critic_ran": critic_ran,
            "critic_passed": len(defects) == 0,
            "defects": defects,
            "math_verification": math_res,
            "code_verification": code_res,
        }

    # 3. Single targeted revision pass
    revised = False
    try:
        rev = llm_router.generate(
            (
                f"User prompt:\n{user_text[:1500]}\n\n"
                f"Draft answer:\n{current[:5500]}\n\n"
                f"Verified/critic defects to fix:\n" + "\n".join(f"- {d}" for d in defects)
                + (f"\n\nFix guidance: {fix_instructions}" if fix_instructions else "")
                + "\n\nFix every real defect cleanly. Keep valid formatting and runnable code blocks intact. Return ONLY the improved final answer."
            ),
            system_prompt="You are ULTRON producing a verified final answer after adversarial review. Return ONLY the final answer.",
            temperature=0.1,
            max_tokens=max(512, int(max_tokens)),
            background=True,
        )
        cand = str(getattr(rev, "text", "") or "").strip()
        if getattr(rev, "ok", False) and cand and cand.count("```") % 2 == 0:
            re_math = verify_math_expressions(cand)
            re_sc = self_check_response(cand, user_text=user_text, action_name="llm_stream")
            re_code: dict[str, Any] = {}
            code_ok = True
            if allow_code_exec and extract_python_blocks(cand):
                vr2 = verify_reply_python_blocks(cand, timeout_sec=code_timeout_sec, allow_execution=True)
                re_code = vr2.to_dict()
                code_ok = bool(vr2.ok or not vr2.executed)
            elif code_res:
                code_ok = False
            if re_math["ok"] and code_ok and len(re_sc.issues) <= len(sc.issues):
                current = cand
                math_res = re_math
                if re_code:
                    code_res = re_code
                revised = True
                critic_passed = True
    except Exception:
        pass

    return {
        "ok": bool(critic_passed or revised),
        "final_text": current,
        "revised": revised,
        "critic_ran": critic_ran,
        "critic_passed": critic_passed,
        "defects": defects,
        "math_verification": math_res,
        "code_verification": code_res,
    }
