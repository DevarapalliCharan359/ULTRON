"""Output-token management, truncation detection, and overlap-safe auto-continuation for ULTRON."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

DEFAULT_OUTPUT_TOKEN_LIMITS: dict[str, int] = {
    "fast": 1200,
    "normal": 3200,
    "creative": 4096,
    "coding": 4096,
    "deep": 4096,
    "continuation": 3072,
}

PROVIDER_MAX_OUTPUT_TOKENS: dict[str, int] = {
    "groq": 8192,
    "openai": 16384,
    "claude": 8192,
    "gemini": 8192,
    "ollama": 4096,
    "transformers": 1024,
}

# Known per-model output caps lower than the provider default
_MODEL_OUTPUT_CAPS: tuple[tuple[str, int], ...] = (
    ("prompt-guard", 512),
    ("qwen3.8-27b", 16384),
    ("gpt-oss", 8192),  # Actual Groq max_completion_tokens is 65536; keep safe per-turn cap for free-tier latency
    ("llama-3.1-8b", 8192),
    ("llama-3.3-70b", 8192),
)

_REASONING_MODEL_MARKERS: tuple[str, ...] = (
    "gpt-oss",
    "qwen3",
    "o1-",
    "o3-",
    "o4-",
    "deepseek-r1",
    "deepseek-reasoner",
    "reasoner",
    "thinking",
)

TRUNCATION_FINISH_REASONS: frozenset[str] = frozenset(
    {
        "length",
        "max_tokens",
        "max_output_tokens",
        "model_context_window_exceeded",
    }
)

NORMAL_FINISH_REASONS: frozenset[str] = frozenset(
    {
        "stop",
        "end_turn",
        "stop_sequence",
        "completed",
        "complete",
    }
)

_RE_CREATIVE_LONG_FORM = re.compile(
    r"\b(?:tell\s+(?:me\s+)?a\s+story|write\s+(?:me\s+)?a\s+(?:short\s+)?story|story\s+about|"
    r"fairy\s*tale|short\s+story|bedtime\s+story|fable|folktale|tale\s+(?:of|about)|"
    r"poem|sonnet|ballad|essay|novel|chapter|screenplay|script|monologue|dialogue|"
    r"creative\s+writing|in\s+detail|comprehensive|exhaustive|complete\s+guide|"
    r"step[-\s]+by[-\s]+step\s+guide|multi[-\s]?section|detailed\s+explanation|long\s+answer)\b",
    re.IGNORECASE,
)

_RE_STORY_PROMPT = re.compile(
    r"\b(?:story|tale|fable|narrative|novel|chapter|fiction|bedtime|myth|legend|parable|adventure|thriller|mystery|sci-?fi|fantasy)\b",
    re.IGNORECASE,
)

_RE_DANGLING_WORD = re.compile(
    r"(?:^|[\s\"'“”(\[,;—–-])("
    r"a|an|the|and|or|but|nor|so|yet|because|although|though|while|when|where|which|that|who|whom|whose|if|unless|until|since|"
    r"into|onto|from|with|without|within|through|during|before|after|between|among|under|over|above|below|across|against|"
    r"toward|towards|around|about|of|to|in|on|at|by|for|as|is|was|were|are|be|been|being|has|have|had|will|would|shall|should|"
    r"can|could|may|might|must|his|her|their|its|our|your|my|this|these|those|not|never|always|very|just|still|also|only|even"
    r")$",
    re.IGNORECASE,
)

_RE_BARE_LIST_MARKER = re.compile(r"^\s*(?:[-*•+]|\d+[.)]|#{1,6})\s*(?:\*\*[^*]*|\*[^*]*)?$")
_RE_INCOMPLETE_HEADING = re.compile(r"^\s*#{1,6}\s+\S[^\n]*$")
_RE_CONTINUE_PROMPT = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you)\s+)?"
    r"(?:continue|keep\s+going|go\s+on|finish\s+(?:it|that|this|the\s+(?:story|answer|response|code|explanation|list))|"
    r"complete\s+(?:it|that|this|the\s+(?:story|answer|response|code))|"
    r"continue\s+(?:from\s+where\s+you\s+(?:stopped|left\s+off)|the\s+(?:story|answer|response|code|list))|"
    r"what\s+happens\s+next)"
    r"[?.! ]*$",
    re.IGNORECASE,
)
_RE_FENCE_OPEN_HEADER = re.compile(r"^```[a-zA-Z0-9_+\-#]*[ \t]*\n?")


@dataclass
class CompletionAssessment:
    """Structured completeness assessment for an LLM response."""

    status: str  # completed | truncated | stream_interrupted | cancelled | error
    complete: bool
    reason: str = ""
    detail: str = ""
    can_continue: bool = False
    truncated: bool = False


def is_creative_or_long_form(user_text: str | None) -> bool:
    """Return True when the prompt requests a story, essay, poem, script, or long structured guide."""
    return bool(_RE_CREATIVE_LONG_FORM.search(user_text or ""))


def is_story_prompt(user_text: str | None) -> bool:
    """Return True when the prompt asks for narrative fiction / storytelling."""
    return bool(_RE_STORY_PROMPT.search(user_text or ""))


def is_continue_command(user_text: str | None) -> bool:
    """Return True when the user asks to resume/continue an interrupted response."""
    return bool(_RE_CONTINUE_PROMPT.match((user_text or "").strip()))


def is_reasoning_model(model: str | None) -> bool:
    """Return True for models whose hidden reasoning tokens consume completion token budgets."""
    low = (model or "").strip().lower()
    return any(marker in low for marker in _REASONING_MODEL_MARKERS)


def resolve_provider_output_cap(provider: str, model: str = "", explicit_max: int = 0) -> int:
    """Return the safe maximum output token ceiling for a given provider/model."""
    prov = (provider or "auto").strip().lower()
    base = PROVIDER_MAX_OUTPUT_TOKENS.get(prov, 4096)
    m_low = (model or "").strip().lower()
    for marker, cap in _MODEL_OUTPUT_CAPS:
        if marker in m_low:
            base = min(base, cap) if prov in {"groq", "transformers"} else max(base, cap)
            if prov == "groq" and marker == "qwen3.8-27b":
                base = min(16384, max(base, 8192))
            break
    if explicit_max and int(explicit_max) > 0:
        return max(128, min(base, int(explicit_max)))
    return max(256, base)


def resolve_max_output_tokens(
    ai_config: Any,
    route_tier: str = "normal",
    provider: str = "",
    model: str = "",
    *,
    is_continuation: bool = False,
    user_text: str = "",
) -> int:
    """Compute configurable output-token budget with reasoning-model headroom and provider clamps."""
    tier = "continuation" if is_continuation else (route_tier or "normal").strip().lower()
    if not is_continuation and is_creative_or_long_form(user_text) and tier in {"fast", "normal"}:
        tier = "creative"
    user_limits = getattr(ai_config, "output_token_limits", None) or {}
    if isinstance(user_limits, dict) and tier in user_limits:
        try:
            target = int(user_limits[tier])
        except (TypeError, ValueError):
            target = DEFAULT_OUTPUT_TOKEN_LIMITS.get(tier, DEFAULT_OUTPUT_TOKEN_LIMITS["normal"])
    else:
        target = DEFAULT_OUTPUT_TOKEN_LIMITS.get(tier, DEFAULT_OUTPUT_TOKEN_LIMITS["normal"])

    # Reasoning models share max_tokens between hidden thinking and visible output.
    if is_reasoning_model(model):
        target += 384 if tier == "fast" else 512

    explicit_cap = 0
    try:
        explicit_cap = int(getattr(ai_config, "max_output_tokens", 0) or 0)
    except (TypeError, ValueError):
        explicit_cap = 0
    prov = (provider or getattr(ai_config, "provider", "") or "").strip().lower()
    cap = resolve_provider_output_cap(prov, model=model, explicit_max=explicit_cap)
    return max(256, min(target, cap))


def has_unclosed_code_fence(text: str) -> bool:
    """Return True if triple-backtick markdown fences are unbalanced."""
    if not text:
        return False
    count = 0
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            count += 1
    return (count % 2) == 1


def _ends_with_terminal_punctuation(stripped: str) -> bool:
    if not stripped:
        return False
    tail = stripped.rstrip()
    # Allow closing quotes/brackets/markdown emphasis after sentence-ending punctuation
    if re.search(r"[.!?…][\"'”’\)\]*_]{0,3}$", tail):
        return True
    # Properly closed fenced code block or horizontal rule
    if re.search(r"\n```[ \t]*$", tail) or tail.endswith("```"):
        return True
    # Closed JSON/Python dict/list block
    if (tail.lstrip().startswith("{") and tail.endswith("}")) or (
        tail.lstrip().startswith("[") and tail.endswith("]")
    ):
        return True
    return False


def assess_response_completion(
    text: str,
    *,
    finish_reason: str = "",
    saw_done: bool = True,
    stream_error: str = "",
    cancelled: bool = False,
    user_text: str = "",
    route_tier: str = "normal",
) -> CompletionAssessment:
    """Evaluate whether a streamed or non-streamed reply finished coherently or stopped early."""
    if cancelled:
        return CompletionAssessment(
            status="cancelled",
            complete=False,
            reason="user_cancelled",
            detail="Generation stopped by user.",
            can_continue=bool((text or "").strip()),
            truncated=False,
        )

    raw = (text or "").rstrip()
    fr = (finish_reason or "").strip().lower()
    has_content = bool(raw)

    if fr in TRUNCATION_FINISH_REASONS:
        return CompletionAssessment(
            status="truncated",
            complete=False,
            reason="provider_length_limit",
            detail=f"Provider stopped at output-token limit ({fr}).",
            can_continue=has_content,
            truncated=True,
        )

    if stream_error:
        return CompletionAssessment(
            status="stream_interrupted" if has_content else "error",
            complete=False,
            reason="stream_error",
            detail=stream_error,
            can_continue=has_content,
            truncated=has_content,
        )

    if not has_content:
        return CompletionAssessment(
            status="error",
            complete=False,
            reason="empty_response",
            detail="Provider returned no text.",
            can_continue=False,
            truncated=False,
        )

    # Check structural / linguistic signs of truncation even when finish_reason was missing or "stop"
    if has_unclosed_code_fence(raw):
        return CompletionAssessment(
            status="truncated",
            complete=False,
            reason="unclosed_code_block",
            detail="A code block was left unclosed.",
            can_continue=True,
            truncated=True,
        )

    lines = [ln for ln in raw.splitlines() if ln.strip()]
    last_line = lines[-1].strip() if lines else ""
    words = raw.split()
    story_or_long = is_creative_or_long_form(user_text) or route_tier == "creative"

    # Explicit bare list bullet or dangling markdown heading at the end
    if len(lines) >= 2 and (
        _RE_BARE_LIST_MARKER.match(last_line)
        or (_RE_INCOMPLETE_HEADING.match(last_line) and not saw_done)
    ):
        return CompletionAssessment(
            status="truncated",
            complete=False,
            reason="incomplete_list",
            detail="Response ended on an incomplete list item or heading.",
            can_continue=True,
            truncated=True,
        )

    # Clearly dangling mid-clause / mid-phrase endings (comma, semicolon, open paren/bracket/dash/colon)
    if len(words) >= 8 and re.search(r"[,;:\(\[—–-]$", raw):
        return CompletionAssessment(
            status="stream_interrupted" if not saw_done else "truncated",
            complete=False,
            reason="unfinished_sentence",
            detail="Response ended mid-phrase on dangling punctuation.",
            can_continue=True,
            truncated=True,
        )

    # Dangling article/preposition/conjunction/auxiliary ("...slipped the pen into", "...the lighthouse was")
    if (len(words) >= 12 or story_or_long) and not _ends_with_terminal_punctuation(raw):
        if _RE_DANGLING_WORD.search(raw):
            return CompletionAssessment(
                status="stream_interrupted" if not saw_done else "truncated",
                complete=False,
                reason="unfinished_sentence",
                detail="Response stopped abruptly on a dangling word.",
                can_continue=True,
                truncated=True,
            )

    # Story / narrative / long-form prompt ending without terminal punctuation
    if story_or_long and len(words) >= 30 and not _ends_with_terminal_punctuation(raw):
        return CompletionAssessment(
            status="stream_interrupted" if not saw_done else "truncated",
            complete=False,
            reason="unfinished_story",
            detail="Narrative ended mid-sentence without closing punctuation.",
            can_continue=True,
            truncated=True,
        )

    # Stream dropped without [DONE]/stop marker AND ending looks suspiciously unfinished
    if not saw_done and fr not in NORMAL_FINISH_REASONS:
        if len(words) >= 8 and not _ends_with_terminal_punctuation(raw):
            return CompletionAssessment(
                status="stream_interrupted",
                complete=False,
                reason="stream_ended_early",
                detail="Stream closed before completion marker arrived.",
                can_continue=True,
                truncated=True,
            )

    # Balanced check on short replies/lists/tables/JSON — do NOT false-positive on normal endings!
    return CompletionAssessment(
        status="completed",
        complete=True,
        reason=fr or "stop",
        detail="",
        can_continue=False,
        truncated=False,
    )


def build_continuation_messages(
    original_messages: list[dict[str, str]],
    partial_text: str,
    *,
    user_text: str = "",
    reason: str = "",
) -> list[dict[str, str]]:
    """Construct messages instructing the LLM to continue seamlessly from the exact cut-off point."""
    msgs = [
        {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
        for m in (original_messages or [])
        if str(m.get("content", "")).strip()
    ]
    if not msgs and user_text.strip():
        msgs.append({"role": "user", "content": user_text.strip()})
    msgs.append({"role": "assistant", "content": partial_text})

    tail = partial_text[-260:] if len(partial_text) > 260 else partial_text
    if reason == "unclosed_code_block":
        guidance = (
            "Your previous response cut off inside an unclosed code block. "
            "Continue EXACTLY from the very next character after the excerpt below, complete the remaining code, "
            "close the ``` fence, and finish any remaining explanation. "
            "Do NOT repeat already-written lines or re-open the ``` fence."
        )
    elif is_story_prompt(user_text) or reason == "unfinished_story":
        guidance = (
            "Your previous story stopped abruptly before finishing. "
            "Continue EXACTLY from the very next word immediately after the excerpt below, "
            "preserving all characters, events, tense, POV, and writing style, and bring the story to a complete, "
            "satisfying conclusion. Do NOT repeat, recap, or restart any already-written text."
        )
    else:
        guidance = (
            "Your previous response stopped abruptly before finishing. "
            "Continue EXACTLY from the very next word/character immediately after the excerpt below, "
            "preserving the original formatting, tone, and structure until the answer is fully complete. "
            "Do NOT repeat, summarize, or restart any already-written text."
        )
    msgs.append(
        {
            "role": "user",
            "content": f"{guidance}\n\nExact ending where you stopped:\n<<<{tail}>>>",
        }
    )
    return msgs


def _needs_leading_space(partial: str, addition: str) -> bool:
    if not partial or not addition:
        return False
    p_last = partial[-1]
    a_first = addition[0]
    if p_last.isspace() or a_first.isspace():
        return False
    if a_first in ".,!?;:)]}'\"”’…":
        return False
    if p_last in "([{'\"“‘—–-/\\":
        return False
    # If partial ends in an unfinished alphanumeric word and addition starts with alphanumeric:
    # check whether the addition already starts with whitespace? No whitespace — usually a space is needed
    # unless it's clearly a short mid-word continuation suffix (caller can override via heuristic).
    if p_last.isalnum() and a_first.isalnum():
        return True
    if p_last in ",;:":
        return True
    return False


def _strip_overlap(partial: str, addition: str, *, inside_code_fence: bool = False) -> str:
    """Remove echoed tail-overlap or duplicate code-fence header from a continuation string."""
    add = addition
    if inside_code_fence:
        # Remove accidental re-opening ```lang fence when continuing inside an open block
        m = _RE_FENCE_OPEN_HEADER.match(add.lstrip())
        if m:
            add = add.lstrip()[m.end() :]
        return add

    # Trim accidental leading quote/wrapper markers from prompt quoting (<<< ... >>>)
    add_stripped = add.lstrip()
    if add_stripped.startswith("<<<"):
        add_stripped = add_stripped[3:]
    # Remove exact suffix(partial) == prefix(add) overlap (longest first, >= 10 chars)
    tail = partial[-360:]
    max_ov = min(len(tail), len(add_stripped))
    for k in range(max_ov, 9, -1):
        if tail[-k:] == add_stripped[:k]:
            return add_stripped[k:]
    # Also check whitespace-normalized suffix/prefix overlap on the last sentence/clause
    tail_norm_base = tail.rstrip()
    add_norm_base = add_stripped.lstrip()
    for k in range(min(220, len(tail_norm_base), len(add_norm_base)), 14, -1):
        if tail_norm_base[-k:].lower() == add_norm_base[:k].lower():
            return add_norm_base[k:]
    # Check if the first full paragraph of continuation duplicates the last paragraph of partial
    p_paras = [p.strip() for p in partial.split("\n\n") if p.strip()]
    a_paras = [p.strip() for p in add_stripped.split("\n\n") if p.strip()]
    if p_paras and a_paras and len(a_paras[0]) >= 25 and a_paras[0] == p_paras[-1]:
        return "\n\n".join(a_paras[1:])
    return add


def stitch_continuation_delta(partial_text: str, continuation_text: str) -> tuple[str, str]:
    """Combine partial + continuation without overlap, returning (combined_text, new_delta)."""
    partial = partial_text or ""
    raw_cont = continuation_text or ""
    if not raw_cont.strip():
        return partial, ""

    inside_fence = has_unclosed_code_fence(partial)
    cleaned = _strip_overlap(partial, raw_cont, inside_code_fence=inside_fence)
    if not cleaned.strip():
        return partial, ""

    # Avoid adding an extra leading space when mid-word completion clearly continues a broken token
    if not inside_fence and cleaned[0].isspace():
        delta = cleaned
        if partial and partial[-1].isspace():
            delta = cleaned.lstrip(" \t")
    elif not inside_fence and _needs_leading_space(partial, cleaned):
        first_tok = cleaned.split()[0] if cleaned.split() else ""
        # Short lowercase fragment ending a word like "extra" + "ordinary" -> keep check conservative:
        # default to inserting a space between complete dangling words ("into" + "his")
        if first_tok and len(first_tok) <= 2 and first_tok.isalpha() and first_tok.lower() in {"s", "d", "t", "ed", "ly", "er", "es"}:
            delta = cleaned
        else:
            delta = " " + cleaned
    else:
        delta = cleaned

    if not delta.strip():
        return partial, ""
    return partial + delta, delta


class StreamingOverlapBuffer:
    """Buffer the opening characters of a continuation stream so duplicates are never emitted."""

    def __init__(self, partial_text: str, buffer_chars: int = 220) -> None:
        self.partial_text = partial_text
        self.buffer_chars = max(60, int(buffer_chars))
        self._buf: list[str] = []
        self._buf_len = 0
        self._flushed = False
        self._emitted_any = False

    def feed(self, chunk: str) -> str:
        """Accept a raw continuation chunk and return only verified non-overlapping delta text."""
        if not chunk:
            return ""
        if self._flushed:
            self._emitted_any = True
            return chunk
        self._buf.append(chunk)
        self._buf_len += len(chunk)
        if self._buf_len < self.buffer_chars:
            return ""
        return self.flush()

    def flush(self) -> str:
        """Flush buffered text after stripping any overlap with the prior partial reply."""
        if self._flushed:
            return ""
        self._flushed = True
        raw = "".join(self._buf)
        self._buf.clear()
        self._buf_len = 0
        _, delta = stitch_continuation_delta(self.partial_text, raw)
        if delta:
            self._emitted_any = True
        return delta

    @property
    def emitted_any(self) -> bool:
        return self._emitted_any


def format_interrupted_notice(reason: str, *, can_continue: bool = True) -> str:
    """Render a clear, concise honesty notice when automatic completion recovery fails."""
    label_map = {
        "provider_length_limit": "output token limit reached",
        "stream_error": "connection interrupted during streaming",
        "stream_ended_early": "stream closed before completion",
        "unclosed_code_block": "code block ended before closing fence",
        "incomplete_list": "list or section ended prematurely",
        "unfinished_sentence": "generation stopped mid-sentence",
        "unfinished_story": "story stopped before its ending",
    }
    readable = label_map.get(reason, reason.replace("_", " ") or "generation ended early")
    action_hint = " Type **`continue`** to resume from where I stopped." if can_continue else ""
    return f"\n\n---\n⚠️ *Response interrupted before completion ({readable}).{action_hint}*"
