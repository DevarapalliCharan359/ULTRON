"""Lightweight hybrid keyword + concept/semantic retrieval for ULTRON's permanent conversation archive.

Designed for 16 GB RAM laptops (HP Victus): pure Python stdlib + SQLite FTS5 when available,
no heavy model load required at startup. Optional dense embeddings can be blended in if already loaded.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

# Lightweight concept clusters for semantic recall without loading a multi-hundred-MB embedding model
_CONCEPT_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"voice", "speech", "speak", "spoken", "tts", "audio", "microphone", "mic", "edge", "guyneural", "ryanneural", "baritone", "silent", "loud", "aloud", "waveform", "lip", "sync", "tts"}),
    frozenset({"fast", "faster", "speed", "speedup", "latency", "lag", "slow", "sluggish", "optimize", "optimise", "performance", "ttft", "quick", "responsive", "delay"}),
    frozenset({"avatar", "face", "animation", "animations", "animate", "3d", "threejs", "webgl", "orb", "visual", "motion", "rive", "gsap", "svg", "ui", "hud"}),
    frozenset({"memory", "remember", "recall", "archive", "history", "conversation", "discussion", "earlier", "previous", "yesterday", "sqlite", "subconscious", "episodic", "semantic"}),
    frozenset({"truncate", "truncated", "truncation", "incomplete", "cutoff", "cut", "abrupt", "stopped", "continue", "continuation", "tokens", "max_tokens", "finish_reason", "stream", "streaming"}),
    frozenset({"groq", "openai", "claude", "gemini", "ollama", "provider", "model", "api", "key", "env", "fallback", "rate", "limit", "quota"}),
    frozenset({"code", "coding", "program", "programming", "python", "javascript", "typescript", "function", "class", "debug", "bug", "error", "traceback", "refactor", "test", "unittest", "cache", "lru"}),
    frozenset({"research", "search", "web", "source", "sources", "citation", "citations", "docs", "documentation", "academic", "paper", "verify", "current", "news"}),
    frozenset({"story", "stories", "tale", "creative", "write", "writing", "essay", "poem", "narrative", "character", "fiction"}),
    frozenset({"math", "maths", "equation", "solve", "calculate", "compute", "proof", "theorem", "probability", "integral", "algebra"}),
    frozenset({"plan", "planning", "architecture", "design", "tradeoff", "tradeoffs", "decision", "decided", "approach", "strategy", "roadmap"}),
    frozenset({"git", "github", "branch", "merge", "commit", "push", "worktree", "conflict", "sync", "codex", "antigravity"}),
)

_TOKEN_TO_CONCEPTS: dict[str, list[int]] = {}
for _cid, _grp in enumerate(_CONCEPT_GROUPS):
    for _tok in _grp:
        _TOKEN_TO_CONCEPTS.setdefault(_tok, []).append(_cid)

_STOPWORDS: frozenset[str] = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "had", "was", "were", "are", "been",
    "being", "will", "would", "could", "should", "can", "may", "might", "must", "shall", "not", "but",
    "you", "your", "yours", "our", "ours", "their", "its", "they", "them", "what", "when", "where",
    "which", "who", "whom", "why", "how", "about", "into", "over", "under", "after", "before", "did",
    "does", "doing", "done", "had", "has", "just", "very", "also", "more", "some", "any", "all",
    "one", "two", "then", "than", "here", "there", "please", "tell", "give", "make", "need", "want",
    "ultron", "remember", "discussion", "discussed", "talked", "said", "chat", "message", "earlier",
    "previous", "last", "time", "back", "ago", "work", "thing", "things", "something", "anything",
})

_RE_TOKEN = re.compile(r"[a-zA-Z0-9\u0900-\u0cff]{2,}")
_RE_DECISION = re.compile(
    r"\b(?:decided|decision|let'?s\s+(?:use|go\s+with|keep|switch)|we\s+(?:will|should|agreed\s+to|switched\s+to|chose)|"
    r"chosen\s+approach|final\s+plan|going\s+forward|use\s+[A-Za-z0-9_.-]+\s+instead\s+of|default\s+(?:is|to))\b",
    re.IGNORECASE,
)
_RE_INSTRUCTION = re.compile(
    r"\b(?:always\s+(?:use|keep|do|show|avoid|follow)|never\s+(?:use|modify|touch|delete|commit|push)|"
    r"do\s+not\s+(?:modify|overwrite|delete|assume|invent)|don'?t\s+(?:modify|overwrite|delete|assume|invent)|"
    r"make\s+sure\s+to|remember\s+to|from\s+now\s+on)\b",
    re.IGNORECASE,
)
_RE_TIME_WINDOW = re.compile(
    r"\b(?:yesterday|today|last\s+week|this\s+week|last\s+month|this\s+month|few\s+days\s+ago|earlier\s+today|(\d+)\s+days?\s+ago)\b",
    re.IGNORECASE,
)


def _simple_stem(tok: str) -> str:
    if len(tok) <= 4:
        return tok
    for suf in ("ations", "ation", "ments", "ment", "ness", "ings", "ing", "ized", "ised", "izes", "ises", "ers", "ies", "ied", "ed", "es", "s"):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3:
            base = tok[: -len(suf)]
            if suf in {"ies", "ied"}:
                return base + "y"
            return base
    return tok


def tokenize_for_archive(text: str | None) -> list[str]:
    """Extract normalized tokens + lightweight stems from text."""
    raw = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text or "")).replace("_", " ").lower()
    tokens: list[str] = []
    for tok in _RE_TOKEN.findall(raw):
        if tok in _STOPWORDS:
            continue
        tokens.append(tok)
        st = _simple_stem(tok)
        if st != tok and len(st) >= 3:
            tokens.append(st)
    return tokens


def extract_message_topics(text: str | None, max_topics: int = 6) -> list[str]:
    """Extract salient topic tags from a message or prompt."""
    tokens = tokenize_for_archive(text)
    if not tokens:
        return []
    # Prefer raw tokens (un-stemmed) or matching concept tags
    counts: Counter[str] = Counter()
    for t in tokens:
        if len(t) >= 3 and t not in _STOPWORDS:
            counts[t] += 1
    out: list[str] = []
    seen: set[str] = set()
    for word, _ in counts.most_common(max_topics * 3):
        st = _simple_stem(word)
        if st in seen or len(word) < 3:
            continue
        seen.add(st)
        out.append(word)
        if len(out) >= max_topics:
            break
    return out


def detect_message_flags(role: str, content: str) -> tuple[bool, bool]:
    """Return (is_decision, is_instruction) flags for archiving important turns."""
    txt = str(content or "").strip()
    if not txt:
        return False, False
    is_dec = bool(_RE_DECISION.search(txt))
    is_ins = (role == "user") and bool(_RE_INSTRUCTION.search(txt))
    return is_dec, is_ins


def parse_temporal_filter_days(query: str | None) -> int | None:
    """Infer an optional recency window (days) from natural phrases like 'yesterday' or 'last week'."""
    m = _RE_TIME_WINDOW.search(query or "")
    if not m:
        return None
    phrase = m.group(0).lower()
    if m.group(1):
        try:
            return max(1, min(3650, int(m.group(1)) + 1))
        except ValueError:
            return None
    if "today" in phrase:
        return 1
    if "yesterday" in phrase:
        return 2
    if "few days" in phrase:
        return 5
    if "week" in phrase:
        return 8
    if "month" in phrase:
        return 35
    return None


def _concept_vector(tokens: list[str]) -> Counter[str]:
    vec: Counter[str] = Counter()
    for t in tokens:
        vec[t] += 1.0
        for cid in _TOKEN_TO_CONCEPTS.get(t, ()):
            vec[f"__c{cid}"] += 1.4
        st = _simple_stem(t)
        for cid in _TOKEN_TO_CONCEPTS.get(st, ()):
            vec[f"__c{cid}"] += 0.9
    return vec


def _cosine_counter(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na * nb)


def score_archive_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    *,
    topic_filter: str = "",
    project_filter: str = "",
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Rank archived message dicts by hybrid lexical + concept cosine + decision + recency score."""
    q_tokens = tokenize_for_archive(query)
    q_vec = _concept_vector(q_tokens)
    q_raw_words = {t for t in _RE_TOKEN.findall((query or "").lower()) if t not in _STOPWORDS}
    t_filt = (topic_filter or "").strip().lower()
    p_filt = (project_filter or "").strip().lower()

    if not candidates:
        return []
    if not q_tokens and not t_filt and not p_filt:
        return candidates[:limit]

    # Build lightweight IDF weights across candidate batch
    n_docs = max(1, len(candidates))
    df: Counter[str] = Counter()
    doc_tokens_list: list[list[str]] = []
    for c in candidates:
        hay = f"{c.get('title', '')} {c.get('topics', '')} {c.get('session_topics', '')} {c.get('content', '')}"
        dtoks = tokenize_for_archive(hay)
        doc_tokens_list.append(dtoks)
        for u in set(dtoks):
            df[u] += 1

    idf_q = Counter({
        k: v * (1.0 + math.log((n_docs + 1.0) / (df.get(k, 0) + 1.0))) if not k.startswith("__c") else v
        for k, v in q_vec.items()
    })

    scored: list[tuple[float, dict[str, Any]]] = []
    for idx, (cand, dtoks) in enumerate(zip(candidates, doc_tokens_list)):
        if t_filt:
            t_hay = f"{cand.get('topics', '')} {cand.get('session_topics', '')} {cand.get('title', '')} {cand.get('content', '')}".lower()
            if t_filt not in t_hay:
                continue
        if p_filt:
            cp = str(cand.get("project_name") or "").strip().lower()
            if cp != p_filt:
                continue

        d_vec = _concept_vector(dtoks)
        cos = _cosine_counter(idf_q, d_vec) if q_tokens else 0.0
        content_low = f"{cand.get('title', '')} {cand.get('content', '')}".lower()
        exact_hits = sum(1 for w in q_raw_words if w in content_low)
        fts_boost = 0.25 if cand.get("_fts_match") else 0.0
        # Slight boost for decisions / instructions & mild recency tie-breaker (index 0 = newest)
        meta_boost = (0.14 if cand.get("is_decision") else 0.0) + (0.10 if cand.get("is_instruction") else 0.0)
        recency_boost = max(0.0, 0.12 - (idx * 0.002))
        role_boost = 0.04 if cand.get("role") == "assistant" else 0.0

        score = (cos * 2.4) + min(1.5, exact_hits * 0.35) + fts_boost + meta_boost + recency_boost + role_boost
        if q_tokens and cos < 0.08 and exact_hits == 0 and not cand.get("_fts_match"):
            continue
        item = dict(cand)
        item["relevance_score"] = round(score, 4)
        scored.append((score, item))

    scored.sort(key=lambda pair: (pair[0], str(pair[1].get("created_at") or "")), reverse=True)
    return [item for _, item in scored[:limit]]


def safe_fts_query(query: str | None) -> str:
    """Convert free-form user text into a safe SQLite FTS5 OR query."""
    words = []
    seen = set()
    for w in _RE_TOKEN.findall((query or "").lower()):
        if w in _STOPWORDS or len(w) < 3 or w in seen:
            continue
        if not w.isascii() or not w.isalnum():
            continue
        seen.add(w)
        words.append(f'"{w}"*')
        if len(words) >= 10:
            break
    return " OR ".join(words)
