"""Universal AI Assistant Core: adaptive styles, conversation compaction, follow-up resolution, and universal fallbacks."""

from __future__ import annotations

import ast
import re
from typing import Any


def detect_response_style(text: str) -> str:
    """Infer the best adaptive response style from a natural user prompt."""
    low = text.strip().lower()
    if re.search(r"\b(?:compare|comparison|vs\.?|versus|difference\s+between|pros\s+and\s+cons|table)\b", low):
        return "comparison"
    if re.search(r"\b(?:short|brief|concise|tl;?dr|direct\s+answer|in\s+one\s+(?:sentence|line))\b", low):
        return "concise"
    if re.search(r"\b(?:step\s+by\s+step|tutorial|guide|how\s+to\s+learn|walkthrough|roadmap|schedule|study\s+plan)\b", low):
        return "tutorial"
    if re.search(
        r"\b(?:write\s+(?:a\s+)?(?:python|js|javascript|ts|typescript|java|c\+\+|rust|go|sql|script|program|function)|"
        r"implement|reverse\s+a\s+linked\s+list|code|optimize\s+this|refactor)\b",
        low,
    ):
        return "code"
    if re.search(r"\b(?:slow|sluggish|freeze|crash|troubleshoot|not\s+working|broken|diagnose|issue)\b", low):
        return "troubleshooting"
    if re.search(r"\b(?:story|poem|brainstorm|creative|sci-fi|science-fiction|fiction|imagine)\b", low):
        return "creative"
    if re.search(r"\b(?:if\s+all|necessarily|syllogism|logic|fallacy|deduce|prove|why\s+does)\b", low):
        return "reasoning"
    return "balanced"


def style_instruction(style: str) -> str:
    """Return concise formatting guidance matching the inferred response style."""
    guides = {
        "comparison": "Present a structured side-by-side comparison table followed by clear tradeoff recommendations.",
        "concise": "Be maximally concise and direct; lead with the exact answer without filler.",
        "tutorial": "Structure the answer as clear numbered steps or a day-by-day/step-by-step plan.",
        "code": "Provide clean, runnable, well-commented code with complexity notes and edge-case handling.",
        "troubleshooting": "Provide ordered root-cause checks and concrete remediation commands from safest to deepest.",
        "creative": "Respond with vivid, engaging, cohesive prose tailored to the requested genre and tone.",
        "reasoning": "Show step-by-step deductive reasoning, test potential counterexamples, and state a clear conclusion.",
        "balanced": "Match depth and structure to the user's intent clearly without repetition or generic filler.",
    }
    return guides.get(style, guides["balanced"])


def compact_conversation_messages(
    messages: list[dict[str, str]],
    keep_recent: int = 8,
) -> tuple[str, list[dict[str, str]]]:
    """Summarize older messages outside the recent window while preserving live context."""
    safe_keep = max(2, min(20, int(keep_recent)))
    if len(messages) <= safe_keep:
        return "", [{"role": m["role"], "content": str(m.get("content", ""))[:1200]} for m in messages]

    older = messages[:-safe_keep]
    recent = [{"role": m["role"], "content": str(m.get("content", ""))[:1200]} for m in messages[-safe_keep:]]

    seen: set[str] = set()
    bullets: list[str] = []
    for m in older:
        role = str(m.get("role", "user")).capitalize()
        txt = re.sub(r"\s+", " ", str(m.get("content", "")).strip())
        if not txt:
            continue
        snippet = txt[:110]
        sig = snippet.lower()
        if sig in seen:
            continue
        seen.add(sig)
        bullets.append(f"- {role}: {snippet}")
        if len(bullets) >= 8:
            break

    summary = (
        f"Earlier Conversation Summary ({len(older)} prior turn(s) compacted):\n" + "\n".join(bullets)
        if bullets
        else ""
    )
    return summary, recent


def detect_ambiguous_request(
    text: str,
    has_prior_context: bool = False,
    history: list[dict[str, str]] | None = None,
) -> str | None:
    """Ask a targeted clarifying question when a request is genuinely underspecified."""
    s = text.strip()
    low = s.lower().rstrip(".!? ")
    prior_txt = " ".join(str(m.get("content", "")) for m in (history or []))
    has_tech_context = bool(
        re.search(r"```|\bdef\s+\w+\s*\(|\bclass\s+\w+|traceback\s*\(|file\s+\"|\.py\b|line\s+\d+", prior_txt, re.IGNORECASE)
    )
    if re.match(r"^(?:help(?:\s+me)?\s+(?:fix|debug|do|solve)\s+(?:it|this|that)|fix\s+(?:it|this|that))$", low):
        if has_prior_context and not (history is not None and not has_tech_context):
            return None
        return (
            "What specifically would you like me to fix? Please share the error message, code snippet, "
            "or affected file/app so I can diagnose it accurately."
        )
    if re.match(r"^(?:optimize|refactor|improve|explain|analyze|analyse)\s+(?:the\s+|my\s+)?(?:script|code|file|program|it|that)$", low):
        if has_prior_context and not (history is not None and not has_tech_context):
            return None
        return (
            "Which script, file path, or code snippet would you like me to analyze? "
            "Paste the code or provide the file path and tell me what goal matters most (speed, readability, or bug fixes)."
        )
    return None


def resolve_followup_simplify(text: str, history: list[dict[str, str]]) -> str | None:
    """Simplify or summarize the previous assistant answer cleanly when asked."""
    low = text.strip().lower().rstrip(".!? ")
    if not re.search(
        r"\b(?:explain\s+(?:that|this|it)\s+in\s+simpler\s+terms|simplify\s+(?:that|this|it)|in\s+simple(?:r)?\s+terms|eli5)\b",
        low,
    ):
        return None
    prev_assistant = ""
    for msg in reversed(history):
        if msg.get("role") == "assistant" and msg.get("content", "").strip():
            prev_assistant = msg["content"].strip()
            break
    if not prev_assistant:
        return None
    cleaned = re.sub(r"[`*#]+", "", prev_assistant)
    lines = [re.sub(r"\s+", " ", ln).strip("- ").strip() for ln in cleaned.splitlines() if ln.strip()]
    core = " ".join(lines[:4])[:420]
    return f"**In Simple Terms:**\nSimply put: {core}"


def analyze_inline_code_request(text: str) -> str | None:
    """Analyze inline Python code pasted in natural language prompts for bugs and optimizations."""
    low = text.lower()
    if not re.search(r"\b(?:analyze|analyse|audit|review|identify\s+bugs|fix|optimize)\b", low):
        return None

    code_block = re.search(r"```(?:python|py)?\r?\n([\s\S]+?)```", text, re.IGNORECASE)
    if code_block:
        code = code_block.group(1).strip()
    elif re.search(r"(?:^|\n)\s*(?:def\s+\w+\s*\(|class\s+\w+|for\s+\w+\s+in\s+|while\s+)", text):
        m = re.search(r"((?:def\s+|class\s+|for\s+|while\s+)[\s\S]+)$", text)
        code = m.group(1).strip() if m else ""
    else:
        return None

    if not code:
        return None

    from ultron.core.agent_builder import AgentBuilder

    issues = list(AgentBuilder.audit_python_code(code))
    tips: list[str] = []

    if re.search(r"def\s+\w+\([^)]*=\s*(?:\[\]|\{\})", code):
        if not any("mutable" in i.lower() for i in issues):
            issues.append("Mutable default argument (`=[]` or `={}`): shared across calls; default to `None` inside signature.")
        tips.append("Replace mutable default `= []` with `= None` and initialize `if param is None: param = []`.")
    if re.search(r"/\s*0\b", code):
        if not any("zero" in i.lower() for i in issues):
            issues.append("Division by zero (`/ 0`): guaranteed `ZeroDivisionError` at runtime.")
        tips.append("Guard divisor before dividing (e.g. `sum(vals) / len(vals)` after checking `if not vals:`).")
    if ".insert(0," in code:
        tips.append("Avoid `list.insert(0, ...)` inside a loop (`O(n^2)`); use `append()` + `reversed()` or `collections.deque`.")

    try:
        ast.parse(code)
    except SyntaxError as exc:
        issues.append(f"SyntaxError at line {exc.lineno}: {exc.msg}")

    findings_md = "\n".join(f"- {i}" for i in issues) if issues else "- No syntax or critical AST issues detected."
    opt_md = "\n".join(f"- {t}" for t in tips) if tips else "- Keep pure helper functions small, typed, and guarded against empty inputs."
    return f"**Code Analysis & Optimization Report:**\n**Issues Found:**\n{findings_md}\n\n**Optimization & Fix Guidance:**\n{opt_md}"


def offline_universal_response(
    text: str,
    health_snap: dict[str, Any] | None = None,
    history: list[dict[str, str]] | None = None,
) -> str | None:
    """Handle general-purpose universal assistant prompts cleanly when offline or prior to web search."""
    s = text.strip()
    low = s.lower()

    ambig = detect_ambiguous_request(s, has_prior_context=bool(history and len(history) > 1), history=history)
    if ambig:
        return ambig

    simp = resolve_followup_simplify(s, history or [])
    if simp:
        return simp

    code_rep = analyze_inline_code_request(s)
    if code_rep:
        return code_rep

    # Natural casual conversation
    if re.match(
        r"^(?:how\s+are\s+you(?:\s+doing)?(?:\s+today)?|what(?:'s|\s+is)\s+up|good\s+(?:morning|afternoon|evening)(?:\s+ultron)?)\??$",
        low,
    ):
        return (
            "Doing well and systems are online — ready to help with coding, reasoning, research, "
            "Windows tasks, planning, or everyday questions. What are we working on?"
        )

    # Deductive syllogism / converse fallacy ("If all A are B, are all B necessarily A?")
    m_all = re.search(
        r"\bif\s+all\s+([a-z0-9_]+)\s+are\s+([a-z0-9_]+)[,\s]+are\s+all\s+\2\s+necessarily\s+\1\??",
        low,
    )
    if m_all:
        a, b = m_all.group(1), m_all.group(2)
        return (
            f"**No** — that is the **converse fallacy** (affirming the consequent).\n"
            f"- `All {a} are {b}` means `{a} ⊆ {b}` (`{a}` is a subset of `{b}`).\n"
            f"- Elements can exist inside `{b}` outside `{a}` (for example, all squares are rectangles, but not all rectangles are squares)."
        )

    # Classic linked list reversal code request
    if re.search(r"\breverse\s+(?:a\s+)?(?:singly\s+)?linked\s+list\b", low) and re.search(
        r"\b(?:python|program|code|implement|write|function)\b", low
    ):
        return (
            "**Python Iterative Linked List Reversal (`O(n)` time, `O(1)` extra space):**\n"
            "```python\n"
            "class Node:\n"
            "    def __init__(self, val: int, next_node: 'Node | None' = None) -> None:\n"
            "        self.val = val\n"
            "        self.next = next_node\n\n"
            "def reverse_linked_list(head: Node | None) -> Node | None:\n"
            "    prev = None\n"
            "    curr = head\n"
            "    while curr is not None:\n"
            "        nxt = curr.next\n"
            "        curr.next = prev\n"
            "        prev = curr\n"
            "        curr = nxt\n"
            "    return prev\n"
            "```"
        )

    # Windows performance sluggishness troubleshooting
    if re.search(r"\b(?:windows|laptop|pc|computer)\b", low) and re.search(
        r"\b(?:slow|sluggish|lagging|running\s+slowly|freeze|freezing|high\s+cpu|high\s+ram)\b", low
    ):
        telemetry_line = ""
        if health_snap:
            telemetry_line = (
                f"- **Live System Telemetry**: CPU **{health_snap.get('cpu_percent', '?')}%** | "
                f"RAM **{health_snap.get('ram_percent', '?')}%** ({health_snap.get('ram_used_gb', '?')}/{health_snap.get('ram_total_gb', '?')} GB) | "
                f"{health_snap.get('drive', 'C:')} **{health_snap.get('c_free_gb', '?')} GB** free\n"
            )
        return (
            "**Windows Performance Troubleshooting Checklist:**\n"
            f"{telemetry_line}"
            "1. **Check CPU/RAM Hogs**: Inspect Task Manager (`Ctrl+Shift+Esc`) or top memory processes to close runaway background tabs/builds.\n"
            "2. **Trim Startup Apps**: Open Settings -> Apps -> Startup and disable non-essential auto-launchers.\n"
            "3. **Disk Free Space & Storage**: Keep at least 15% free space on your OS drive and run Storage Sense.\n"
            "4. **Power Plan & Thermal Throttling**: Verify Windows Power Mode isn't capped in power saver while plugged in.\n"
            "5. **Quick Security Scan**: Run Windows Security quick scan if CPU remains abnormally elevated idle."
        )

    # Weekly study / productivity schedule builder
    if re.search(r"\bweekly\s+(?:study|work|learning|coding)?\s*(?:schedule|plan|timetable|routine)\b", low):
        m_sub = re.search(r"\bfor\s+([A-Za-z0-9#+.,&\s]{2,60})$", s)
        subject = m_sub.group(1).strip().rstrip(".") if m_sub else "core topics"
        return (
            f"**Weekly Study Schedule ({subject}):**\n"
            "- **Monday**: Concept foundations & guided notes (45–60 min) + 2 practice problems.\n"
            "- **Tuesday**: Hands-on coding / active problem-solving drill (60 min).\n"
            "- **Wednesday**: Mid-week spaced repetition review + summarize weak spots (45 min).\n"
            "- **Thursday**: Deeper applied project or multi-step challenge (60 min).\n"
            "- **Friday**: Timed mixed practice set + error log review (60 min).\n"
            "- **Saturday**: Cumulative weekly mini-assessment & cleanup (45 min).\n"
            "- **Sunday**: Light recap & plan next week's priorities (30 min)."
        )

    return None
