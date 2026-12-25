"""Intelligent speech selection and separate concise spoken-summary generation for ULTRON."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

SPEECH_MODES: dict[str, str] = {
    "silent_by_default": "Silent by default",
    "voice_chat_only": "Speak during voice chat only",
    "speak_all": "Speak every response",
    "explicit_only": "Speak only when explicitly requested",
}

SPEECH_LENGTHS: dict[str, dict[str, Any]] = {
    "very_short": {
        "label": "Very short",
        "sentences": 1,
        "max_words": 20,
        "max_chars": 140,
        "max_tokens": 320,
        "instruction": "one sharp sentence (under 20 words)",
    },
    "short": {
        "label": "Short",
        "sentences": 2,
        "max_words": 38,
        "max_chars": 260,
        "max_tokens": 420,
        "instruction": "one or two crisp, natural sentences (under 38 words)",
    },
    "conversational": {
        "label": "Conversational",
        "sentences": 3,
        "max_words": 65,
        "max_chars": 420,
        "max_tokens": 520,
        "instruction": "two or three articulate conversational sentences (under 65 words)",
    },
}

_RE_EXPLICIT_SILENCE = re.compile(
    r"\b(?:don'?t\s+speak|do\s+not\s+speak|stay\s+silent|be\s+silent|text\s+only|in\s+text\s+only|"
    r"no\s+voice|without\s+voice|quiet\s+mode|mute\s+(?:yourself|voice|speech)|"
    r"do\s+not\s+read\s+(?:it|that|this)?\s*aloud|don'?t\s+read\s+(?:it|that|this)?\s*aloud)\b",
    re.IGNORECASE,
)

_RE_EXPLICIT_SPEECH = re.compile(
    r"(?:\b(?:read\s+(?:it|that|this|your\s+(?:answer|reply|response))?\s*(?:out\s+)?(?:aloud|loud)|"
    r"say\s+(?:it|that|this|the\s+answer)?\s*(?:out\s+)?(?:aloud|loud)|"
    r"speak\s+(?:it|that|this|aloud|out\s+loud|your\s+(?:answer|reply|response)|to\s+me)|"
    r"tell\s+me\s+(?:out\s+)?(?:aloud|loud)|answer\s+(?:out\s+)?(?:aloud|loud)|"
    r"reply\s+(?:out\s+)?(?:aloud|loud|with\s+voice|in\s+voice)|"
    r"voice\s+reply|read\s+(?:it|that|this)\s+to\s+me|say\s+it\s+verbally|answer\s+verbally)\b)",
    re.IGNORECASE,
)

_RE_REPLAY_PREVIOUS_ALOUD = re.compile(
    r"^(?:(?:can|could|would)\s+(?:you|u)\s+(?:please\s+)?)?"
    r"(?:please\s+)?"
    r"(?:read\s+(?:it|that|this|the\s+last\s+(?:reply|answer|response|message))?(?:\s+to\s+me)?(?:\s+out\s+loud|\s+aloud)?|"
    r"say\s+(?:it|that|this)(?:\s+out\s+loud|\s+aloud)|"
    r"speak\s+(?:it|that|this|that\s+aloud))[?.! ]*$",
    re.IGNORECASE,
)

_RE_CODE_FENCE = re.compile(r"```([a-zA-Z0-9_+\-#]*)\s*[\s\S]*?```")
_RE_TABLE_SEP = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$", re.M)
_RE_LOG_LINE = re.compile(
    r"(?:^|\n)\s*(?:\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}|Traceback \(most recent call last\)|"
    r"\b(?:ERROR|WARN|WARNING|INFO|DEBUG|CRITICAL)\b[:\s\[]|File \".+?\", line \d+|"
    r"at\s+[\w.$]+\([^)]+:\d+\))",
    re.M,
)
_RE_INLINE_CODE = re.compile(r"`[^`\n]+`")
_RE_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_RE_URL = re.compile(r"https?://\S+")
_RE_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]+", re.UNICODE)
_RE_ROBOTIC_PREFIX = re.compile(
    r"^(?:certainly(?:,\s*sir)?[!. ]*|sure(?:,\s*i\s+can\s+help\s+with\s+that)?[!.]\s*|"
    r"of\s+course!?\s*|here(?:'s|\s+is)\s+(?:a\s+)?(?:concise\s+)?(?:summary|overview|answer|explanation)[^:\n]*:\s*|"
    r"i\s+(?:would|'d)\s+be\s+happy\s+to\s+help(?:[,.!]|\s+with\s+that)?\s*|"
    r"as\s+an\s+ai(?:\s+(?:language\s+model|assistant))?,\s*|in\s+summary,\s*|great\s+question!?\s*)",
    re.IGNORECASE,
)


@dataclass
class SpeechDecision:
    """Decision record determining whether and how ULTRON should speak a turn."""

    should_speak: bool
    reason: str
    mode: str
    interaction_mode: str
    explicit_request: bool = False
    is_alert: bool = False
    summary_only: bool = True
    content_kind: str = "general"


def normalize_speech_mode(mode: str | None) -> str:
    clean = (mode or "silent_by_default").strip().lower()
    return clean if clean in SPEECH_MODES else "silent_by_default"


def normalize_speech_length(length: str | None) -> str:
    clean = (length or "short").strip().lower()
    return clean if clean in SPEECH_LENGTHS else "short"


def is_explicit_silence_request(user_text: str | None) -> bool:
    return bool(_RE_EXPLICIT_SILENCE.search(user_text or ""))


def is_explicit_speech_request(user_text: str | None) -> bool:
    txt = user_text or ""
    if is_explicit_silence_request(txt):
        return False
    return bool(_RE_EXPLICIT_SPEECH.search(txt))


def is_replay_aloud_command(user_text: str | None) -> bool:
    txt = (user_text or "").strip()
    if not txt or is_explicit_silence_request(txt):
        return False
    return bool(_RE_REPLAY_PREVIOUS_ALOUD.match(txt))


def classify_content_for_speech(reply_text: str | None) -> dict[str, Any]:
    """Inspect a written reply to detect code, tables, logs, dense technical text, or short acks."""
    raw = str(reply_text or "").strip()
    if not raw:
        return {
            "kind": "empty",
            "char_count": 0,
            "code_chars": 0,
            "code_langs": [],
            "code_heavy": False,
            "table_heavy": False,
            "log_heavy": False,
            "long_technical": False,
            "short_ack": False,
            "unsuitable_verbatim": True,
        }

    code_blocks = list(_RE_CODE_FENCE.finditer(raw))
    code_chars = sum(len(m.group(0)) for m in code_blocks)
    code_langs = []
    for m in code_blocks:
        lang = (m.group(1) or "").strip().lower()
        if lang and lang not in code_langs:
            code_langs.append(lang)
    code_ratio = code_chars / max(1, len(raw))
    code_heavy = bool(code_blocks and (code_ratio >= 0.30 or code_chars >= 260))

    table_lines = sum(1 for ln in raw.splitlines() if ln.strip().count("|") >= 2)
    table_heavy = bool(_RE_TABLE_SEP.search(raw) and (table_lines >= 3 or (table_lines / max(1, len(raw.splitlines()))) >= 0.25))

    log_hits = len(_RE_LOG_LINE.findall(raw))
    json_like = raw.lstrip().startswith(("{", "[")) and raw.rstrip().endswith(("}", "]")) and raw.count(":") >= 3
    log_heavy = log_hits >= 3 or json_like

    bullet_lines = sum(1 for ln in raw.splitlines() if re.match(r"^\s*(?:[-*•]|\d+\.)\s+", ln))
    heading_lines = sum(1 for ln in raw.splitlines() if re.match(r"^\s*#{1,4}\s+", ln))
    inline_code_count = len(_RE_INLINE_CODE.findall(raw))
    long_technical = (
        len(raw) >= 480
        or (len(raw) >= 320 and (bullet_lines >= 4 or heading_lines >= 2 or inline_code_count >= 5))
    )

    short_ack = len(raw) <= 140 and not code_blocks and not table_heavy and not log_heavy
    unsuitable_verbatim = code_heavy or table_heavy or log_heavy or long_technical

    if code_heavy:
        kind = "code"
    elif table_heavy:
        kind = "table"
    elif log_heavy:
        kind = "logs"
    elif long_technical:
        kind = "long_technical"
    elif short_ack:
        kind = "short_ack"
    else:
        kind = "general"

    return {
        "kind": kind,
        "char_count": len(raw),
        "code_chars": code_chars,
        "code_langs": code_langs,
        "code_heavy": code_heavy,
        "table_heavy": table_heavy,
        "log_heavy": log_heavy,
        "long_technical": long_technical,
        "short_ack": short_ack,
        "unsuitable_verbatim": unsuitable_verbatim,
    }


def decide_speech_permission(
    *,
    tts_enabled: bool,
    speech_mode: str = "silent_by_default",
    interaction_mode: str = "text",
    user_text: str = "",
    reply_text: str = "",
    is_alert: bool = False,
) -> SpeechDecision:
    """Determine whether ULTRON should speak automatically for a given turn."""
    mode = normalize_speech_mode(speech_mode)
    imode = "voice" if (interaction_mode or "text").strip().lower() == "voice" else "text"
    content = classify_content_for_speech(reply_text)
    kind = str(content["kind"])
    explicit_req = is_explicit_speech_request(user_text)

    if not tts_enabled:
        return SpeechDecision(False, "tts_disabled", mode, imode, explicit_req, is_alert, True, kind)
    if not (reply_text or "").strip():
        return SpeechDecision(False, "empty_reply", mode, imode, explicit_req, is_alert, True, kind)
    if is_explicit_silence_request(user_text):
        return SpeechDecision(False, "explicit_silence", mode, imode, False, is_alert, True, kind)

    if mode == "explicit_only":
        if explicit_req:
            return SpeechDecision(True, "explicit_request", mode, imode, True, is_alert, True, kind)
        return SpeechDecision(False, "explicit_only_mode", mode, imode, False, is_alert, True, kind)

    if mode == "voice_chat_only":
        if imode == "voice":
            return SpeechDecision(True, "voice_chat_active", mode, imode, explicit_req, is_alert, True, kind)
        if explicit_req:
            return SpeechDecision(True, "explicit_request", mode, imode, True, is_alert, True, kind)
        return SpeechDecision(False, "text_chat_silent", mode, imode, False, is_alert, True, kind)

    if mode == "silent_by_default":
        if explicit_req:
            return SpeechDecision(True, "explicit_request", mode, imode, True, is_alert, True, kind)
        if imode == "voice":
            return SpeechDecision(True, "voice_chat_active", mode, imode, False, is_alert, True, kind)
        if is_alert and len(reply_text.strip()) <= 200:
            return SpeechDecision(True, "brief_alert", mode, imode, False, True, True, kind)
        return SpeechDecision(False, "text_first_default", mode, imode, False, is_alert, True, kind)

    # mode == "speak_all"
    return SpeechDecision(
        True,
        "speak_all_summarized" if content["unsuitable_verbatim"] else "speak_all_mode",
        mode,
        imode,
        explicit_req,
        is_alert,
        True,
        kind,
    )


def _strip_markdown_for_speech(text: str) -> str:
    cleaned = _RE_CODE_FENCE.sub(" ", text or "")
    cleaned = _RE_MD_LINK.sub(r"\1", cleaned)
    cleaned = _RE_URL.sub("", cleaned)
    cleaned = _RE_EMOJI.sub("", cleaned)
    cleaned = re.sub(r"^\s*\|.*\|\s*$", "", cleaned, flags=re.M)
    cleaned = re.sub(r"^\s*#{1,6}\s+", "", cleaned, flags=re.M)
    cleaned = cleaned.replace("->", " to ").replace("→", " to ")
    cleaned = re.sub(r"\be\.g\.", "for example", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bi\.e\.", "that is", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\betc\.", "and so on", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bvs\.?\b", "versus", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*&\s*", " and ", cleaned)
    cleaned = re.sub(r"(\d+)\s*%", r"\1 percent", cleaned)
    cleaned = cleaned.replace("`", "").replace("**", "").replace("*", "")
    cleaned = re.sub(r"\b[0-9a-fA-F]{32,64}\b", "checksum", cleaned)
    cleaned = _RE_ROBOTIC_PREFIX.sub("", cleaned.strip())
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def _split_sentences(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return []
    parts = [p.strip(" -#•|>") for p in re.split(r"(?<=[.!?।])\s+", clean) if p.strip(" -#•|>")]
    return [p for p in parts if len(p) >= 2]


def _clamp_spoken_sentences(text: str, speech_length: str) -> str:
    spec = SPEECH_LENGTHS[normalize_speech_length(speech_length)]
    cleaned = _strip_markdown_for_speech(text)
    if not cleaned:
        return ""
    sents = _split_sentences(cleaned)
    if not sents:
        sents = [cleaned]
    chosen: list[str] = []
    words = 0
    for s in sents:
        s_words = len(s.split())
        if chosen and (len(chosen) >= spec["sentences"] or words + s_words > spec["max_words"]):
            break
        chosen.append(s if s[-1] in ".!?" else s + ".")
        words += s_words
    out = " ".join(chosen).strip()
    if len(out) > spec["max_chars"]:
        out = out[: spec["max_chars"]].rsplit(" ", 1)[0].rstrip(",;:") + "."
    return out


def _offline_distill_summary(reply_text: str, content: dict[str, Any], speech_length: str) -> str:
    """Create a concise, natural spoken version offline without dumping code/tables or truncating blindly."""
    kind = str(content["kind"])
    length = normalize_speech_length(speech_length)
    spec = SPEECH_LENGTHS[length]

    if kind == "code":
        langs = content.get("code_langs") or []
        lang_label = langs[0].upper() if langs else ""
        if lang_label == "PYTHON":
            lang_label = "Python"
        elif lang_label == "JAVASCRIPT":
            lang_label = "JavaScript"
        elif lang_label == "TYPESCRIPT":
            lang_label = "TypeScript"
        elif lang_label == "POWERSHELL":
            lang_label = "PowerShell"
        # Look for a concise prose lead describing what was built
        prose_only = _strip_markdown_for_speech(reply_text)
        prose_sents = [s for s in _split_sentences(prose_only) if len(s.split()) >= 5 and ":" not in s[:25]]
        if length == "very_short":
            return f"I've put the {lang_label + ' ' if lang_label else ''}code on screen for you."
        if prose_sents:
            lead = prose_sents[0] if prose_sents[0].endswith((".", "!", "?")) else prose_sents[0] + "."
            if len(lead.split()) <= 20:
                return _clamp_spoken_sentences(f"{lead} The code is on screen.", length)
        return f"I've written the {lang_label + ' ' if lang_label else ''}implementation on screen, ready to review."

    if kind == "table":
        return (
            "The comparison table is on screen."
            if length == "very_short"
            else "I've laid out the comparison on screen so you can scan the key differences at a glance."
        )

    if kind == "logs":
        return (
            "The error details are on screen."
            if length == "very_short"
            else "I've pulled the error output and key details onto the screen so we can inspect them cleanly."
        )

    # Extract prose paragraphs (ignore headings, raw bullet dumps, and examples)
    raw_no_code = _RE_CODE_FENCE.sub("", reply_text or "")
    paragraphs = []
    for block in re.split(r"\n\s*\n", raw_no_code):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if all(re.match(r"^(?:[-*•]|\d+\.|#|```|\|)", ln) for ln in lines):
            continue
        prose_lines = [
            ln
            for ln in lines
            if not re.match(r"^(?:#{1,6}\s+|\|)", ln)
            and not re.match(r"^\*{1,2}[^*]{2,55}\*{1,2}:?$", ln)
        ]
        joined = _strip_markdown_for_speech(" ".join(prose_lines))
        if joined and len(joined.split()) >= 3:
            paragraphs.append(joined)

    # Natural short reply: preserve crispness without distorting it
    if len(paragraphs) == 1 and len(paragraphs[0]) <= spec["max_chars"] and content["kind"] == "short_ack":
        return _clamp_spoken_sentences(paragraphs[0], length)

    # Distill: pick the strongest core thesis sentence + a distinct concluding takeaway (not blind truncation)
    if paragraphs:
        lead_sents = _split_sentences(paragraphs[0])
        tail_sents = _split_sentences(paragraphs[-1]) if len(paragraphs) > 1 else []
        picked: list[str] = []
        if lead_sents:
            # Prefer a declarative statement over meta headings ending in ":"
            first_good = next((s for s in lead_sents if not s.rstrip().endswith(":")), lead_sents[0])
            picked.append(first_good)
        if spec["sentences"] >= 2 and tail_sents:
            cand = next((s for s in reversed(tail_sents) if not s.rstrip().endswith(":") and s not in picked), "")
            if cand:
                picked.append(cand)
        if spec["sentences"] >= 2 and len(picked) < 2 and len(lead_sents) >= 2:
            # Pick a distinct later insight sentence rather than repeating intro words
            alt = next((s for s in lead_sents[1:] if not s.rstrip().endswith(":") and s not in picked), "")
            if alt:
                picked.append(alt)
        if picked:
            return _clamp_spoken_sentences(" ".join(picked), length)

    fallback_clean = _strip_markdown_for_speech(reply_text)
    if not fallback_clean:
        return "I've put the full details on screen."
    return _clamp_spoken_sentences(fallback_clean, length)


def generate_spoken_summary(
    reply_text: Any,
    user_text: str = "",
    *,
    speech_length: str = "short",
    llm_router: Any = None,
    user_name: str = "Sir",
    speak_hint: Any = "",
) -> str:
    """Generate a separate, natural, gentleman-style spoken response tailored to speech_length."""
    length = normalize_speech_length(speech_length)
    spec = SPEECH_LENGTHS[length]

    raw_hint = "" if speak_hint is None else str(speak_hint).strip()
    raw_reply = "" if reply_text is None else str(reply_text).strip()
    content = classify_content_for_speech(raw_reply)

    # If a concise explicit hint was provided and fits the target budget, use it
    if raw_hint and raw_hint != raw_reply and len(raw_hint) <= spec["max_chars"] and not classify_content_for_speech(raw_hint)["unsuitable_verbatim"]:
        return _clamp_spoken_sentences(raw_hint, length)

    if not raw_reply:
        return ""

    # Short crisp replies don't need an extra LLM round-trip
    if content["kind"] == "short_ack" and len(raw_reply) <= min(120, spec["max_chars"]):
        return _clamp_spoken_sentences(raw_reply, length)

    # Separate LLM summarization pass (runs with background=True so provider status stays CONNECTED)
    if llm_router is not None and hasattr(llm_router, "has_fast_llm") and llm_router.has_fast_llm():
        try:
            prompt = (
                f"User asked: {user_text[:280]}\n\n"
                f"Written answer already shown on screen:\n{raw_reply[:2400]}\n\n"
                f"Write a SEPARATE spoken version in {spec['instruction']}. "
                "Do NOT copy or read the first two sentences verbatim, and do NOT read code, tables, URLs, logs, or markdown aloud. "
                "Capture the core insight or conclusion sharply. If the screen mostly shows code, tables, or logs, briefly summarize what it covers and mention the details are on screen."
            )
            sys_prompt = (
                f"You are ULTRON speaking aloud to {user_name}. Sound like an intelligent, confident, articulate gentleman—"
                "natural, crisp, lightly conversational, never robotic, never verbose, never repeating 'Here is a summary' or 'Certainly'."
            )
            res = llm_router.generate(
                prompt,
                system_prompt=sys_prompt,
                temperature=0.35,
                max_tokens=spec["max_tokens"],
                route_tier="fast",
                background=True,
            )
            if getattr(res, "ok", False) and str(getattr(res, "text", "") or "").strip():
                spoken = _clamp_spoken_sentences(str(res.text), length)
                if spoken:
                    return spoken
        except Exception:
            pass

    return _offline_distill_summary(raw_reply, content, length)
