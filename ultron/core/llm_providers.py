"""Unified Multi-LLM Router for Claude, Gemini, OpenAI-compatible, Ollama, and HuggingFace Transformers."""

from __future__ import annotations

import base64
import json
import re
import socket
import threading
import time
import urllib.parse
from collections import deque
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterator

import requests

from ultron.config import AIConfig, DEFAULT_MODEL_TIERS, is_placeholder_secret
from ultron.core.completion import TRUNCATION_FINISH_REASONS
from ultron.core.provider_verify import (
    STATUS_CONNECTED,
    STATUS_CONNECTING,
    STATUS_DISCONNECTED,
    STATUS_ERROR,
    AIRequestLogger,
    classify_provider_error,
    sanitize_log_text,
)
from ultron.core.transformers_engine import TransformersEngine, is_transformers_available


@dataclass
class LLMResult:
    """Standardized response from an LLM provider."""

    ok: bool
    provider: str
    model: str
    text: str = ""
    error: str = ""
    requested_model: str = ""
    fallback_from: str = ""
    failover_reason: str = ""
    failover_chain_tried: list[str] = field(default_factory=list)
    status_code: int = 0
    error_kind: str = ""
    finish_reason: str = ""
    saw_done: bool = True
    truncated: bool = False
    stream_error: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    reasoning_tokens: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


_RETRY_STATUS = {408, 429, 500, 502, 503, 529}
_ORIG_REQUESTS_POST = requests.post
_ORIG_REQUESTS_GET = requests.get


def _sse_data_payload(raw: str | None) -> str | None:
    """Extract the payload after 'data:' for both 'data: {...}' and 'data:{...}' SSE lines."""
    if not raw:
        return None
    if raw.startswith("data:"):
        return raw[5:].strip()
    return None


def _extract_reasoning_tokens(usage: Any) -> int:
    if not isinstance(usage, dict):
        return 0
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict):
        try:
            return int(details.get("reasoning_tokens") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


def _retry_delay_seconds(resp: Any, attempt: int) -> float:
    """Compute bounded retry backoff honoring numeric or HTTP-date Retry-After headers."""
    try:
        headers = getattr(resp, "headers", None) or {}
        ra = str(headers.get("Retry-After") or headers.get("retry-after") or "").strip()
        if ra:
            if re.fullmatch(r"\d+(?:\.\d+)?", ra):
                return min(8.0, max(0.05, float(ra)))
            try:
                dt = parsedate_to_datetime(ra)
                wait = dt.timestamp() - time.time()
                if wait > 0:
                    return min(8.0, max(0.05, wait))
            except (TypeError, ValueError):
                pass
    except Exception:
        pass
    return min(4.0, 0.8 * (2**attempt))


def estimate_tokens(text: str) -> int:
    """Lightweight char-to-token approximation (~4 chars/token) for pacing and context budgets."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def compact_tool_result(text: str, max_chars: int = 2400) -> str:
    """Deterministically compact multi-round tool output while preserving signatures, line numbers, and errors."""
    raw = str(text or "").strip()
    limit = max(200, int(max_chars or 2400))
    if len(raw) <= limit:
        return raw
    seen: set[str] = set()
    kept: list[str] = []
    priority_re = re.compile(
        r"(?:^\s*(?:def |async def |class |error|traceback|exception|warning|line \d+|\d+:)|\"(?:ok|error|path|line|summary)\"\s*:)",
        re.IGNORECASE,
    )
    lines = raw.splitlines()
    for ln in lines:
        s = ln.rstrip()
        norm = re.sub(r"\s+", " ", s.strip())
        if not norm:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if len(norm) >= 20 and norm in seen and not priority_re.search(norm):
            continue
        seen.add(norm)
        kept.append(s)
    compacted = "\n".join(kept).strip()
    if len(compacted) <= limit:
        return compacted
    marker_fmt = "\n... [{n} chars compacted] ...\n"
    reserve = len(marker_fmt.format(n=len(compacted)))
    head_len = max(40, int((limit - reserve) * 0.65))
    tail_len = max(24, limit - head_len - reserve)
    omitted = max(0, len(compacted) - head_len - tail_len)
    out = f"{compacted[:head_len].rstrip()}{marker_fmt.format(n=omitted)}{compacted[-tail_len:].lstrip()}"
    return out[:limit] if len(out) > limit else out


def apply_context_budgets(sections: dict[str, str], budgets: dict[str, int]) -> dict[str, str]:
    """Enforce per-section character budgets so huge RAG/tool blocks never evict system or recent history."""
    out: dict[str, str] = {}
    for key, val in sections.items():
        text = str(val or "")
        cap = int(budgets.get(key, 0) or 0)
        if cap <= 0 or len(text) <= cap:
            out[key] = text
        elif key in {"history", "conversation"}:
            # Preserve the newest conversation turns at the tail
            out[key] = "...[earlier turns trimmed]...\n" + text[-max(100, cap - 32) :]
        else:
            out[key] = compact_tool_result(text, max_chars=cap)
    return out


class ProviderRatePacer:
    """Thread-safe per-provider sliding-window RPM/TPM pacer preventing burst HTTP 429 loops."""

    def __init__(self, rpm: int = 28, tpm: int = 12000, max_wait_sec: float = 2.0) -> None:
        self.rpm = max(0, int(rpm or 0))
        self.tpm = max(0, int(tpm or 0))
        self.max_wait_sec = max(0.0, float(max_wait_sec))
        self._lock = threading.Lock()
        self._events: dict[str, deque[tuple[float, int]]] = {}
        self.total_waits: int = 0
        self.total_wait_ms: float = 0.0

    def reserve(self, provider: str, est_tokens: int = 128, *, sleep_fn: Any = time.sleep) -> float:
        """Record an outgoing call estimate and sleep briefly (capped) if window limit would be exceeded."""
        prov = (provider or "default").strip().lower()
        tok = max(1, int(est_tokens or 1))
        if self.rpm <= 0 and self.tpm <= 0:
            return 0.0
        now = time.monotonic()
        wait = 0.0
        with self._lock:
            dq = self._events.setdefault(prov, deque())
            cutoff = now - 60.0
            while dq and dq[0][0] < cutoff:
                dq.popleft()
            used_tok = sum(t for _, t in dq)
            if self.rpm > 0 and len(dq) >= self.rpm:
                wait = max(wait, 60.0 - (now - dq[0][0]))
            if self.tpm > 0 and dq and (used_tok + tok) > self.tpm:
                wait = max(wait, 60.0 - (now - dq[0][0]))
            wait = min(self.max_wait_sec, max(0.0, wait))
            dq.append((now + wait, tok))
            if wait > 0:
                self.total_waits += 1
                self.total_wait_ms += wait * 1000.0
        if wait > 0 and sleep_fn is not None:
            sleep_fn(wait)
        return round(wait * 1000.0, 2)


def _safe_runtime_status() -> dict[str, Any]:
    """Return startup/disk code revision metadata without ever raising."""
    try:
        from ultron.core.runtime_info import get_runtime_tracker

        return get_runtime_tracker().check_code_status()
    except Exception:
        return {}


class LLMRouter:
    """Routes chat, structured planning, and summarization across multiple LLM backends."""

    def __init__(self, config: AIConfig, request_log_path: Path | str | None = None) -> None:
        self.config = config
        self.transformers = TransformersEngine(config)
        self._ollama_cache_ts: float = 0.0
        self._ollama_cache_up: bool = False
        self._http_session = requests.Session()
        self.request_logger = AIRequestLogger(log_path=request_log_path)
        self.rate_pacer = ProviderRatePacer(
            rpm=int(getattr(config, "rate_limit_rpm", 28) or 28),
            tpm=int(getattr(config, "rate_limit_tpm", 12000) or 12000),
        )
        self.connection_status: str = STATUS_DISCONNECTED
        self.last_request_meta: dict[str, Any] = {}
        self.allow_silent_provider_switch: bool = False

    def max_tokens_for_tier(self, route_tier: str = "normal", requested_max: int = 0) -> int:
        """Return safe output token cap for a task complexity tier without overriding explicit caller caps."""
        if requested_max and int(requested_max) > 0:
            return int(requested_max)
        tier = (route_tier or "normal").strip().lower()
        defaults = {"fast": 512, "normal": 2048, "coding": 4096, "deep": 4096}
        cfg_map = getattr(self.config, "tier_max_tokens", None) or {}
        raw = cfg_map.get(tier, defaults.get(tier, 2048))
        try:
            return max(64, int(raw))
        except (TypeError, ValueError):
            return defaults.get(tier, 2048)

    def set_request_log_path(self, log_path: Path | str) -> None:
        """Redirect persistent JSONL AI request logs (e.g. next to butler DB)."""
        self.request_logger.set_log_path(log_path)

    def _is_provider_configured(self, prov: str) -> bool:
        p = (prov or "").lower().strip()
        if p == "groq":
            k = (getattr(self.config, "groq_api_key", "") or "").strip()
            return bool(k and not is_placeholder_secret(k))
        if p == "claude":
            k = (self.config.anthropic_api_key or "").strip()
            return bool(k and not is_placeholder_secret(k))
        if p == "gemini":
            k = (self.config.gemini_api_key or "").strip()
            return bool(k and not is_placeholder_secret(k))
        if p == "openai":
            k = (self.config.openai_api_key or "").strip()
            return bool(k and not is_placeholder_secret(k))
        if p == "ollama":
            return self._is_ollama_up()
        if p == "transformers":
            return is_transformers_available()
        return False

    def _candidate_order(self, selected: str) -> list[str]:
        """Return ordered providers; cross-provider failover is strictly opt-in via allow_provider_fallback."""
        sel = (selected or "auto").lower().strip()
        if sel == "offline":
            return []
        ready = [p for p in ("groq", "claude", "gemini", "openai", "ollama") if self._is_provider_configured(p)]
        allow_fb = bool(getattr(self.config, "allow_provider_fallback", False))
        raw_chain: list[str] = []
        for item in list(getattr(self.config, "failover_chain", None) or []):
            p = str(item or "").strip().lower()
            if p and p not in raw_chain:
                raw_chain.append(p)
        single_fb = (getattr(self.config, "fallback_provider", "") or "").strip().lower()
        if single_fb and single_fb not in raw_chain:
            raw_chain.append(single_fb)

        if sel != "auto":
            ordered = [sel]
            if allow_fb:
                for fb in raw_chain:
                    if fb != sel and fb in ready and fb not in ordered:
                        ordered.append(fb)
            return ordered

        if self.allow_silent_provider_switch:
            return ready
        chosen = ready[:1]
        if chosen and allow_fb:
            for fb in raw_chain:
                if fb in ready and fb not in chosen:
                    chosen.append(fb)
        return chosen

    def _failover_statuses(self) -> set[int]:
        raw = getattr(self.config, "failover_on_statuses", None) or [429, 404]
        out: set[int] = set()
        for code in raw:
            try:
                ci = int(code)
                if 400 <= ci <= 599:
                    out.add(ci)
            except (TypeError, ValueError):
                continue
        return out or {429, 404}

    def select_model_for_role(self, provider: str, role: str = "general") -> list[str]:
        """Select model IDs by semantic role (general, reasoning, programming, research, math, vision, creative)."""
        r = (role or "general").strip().lower()
        role_override = (getattr(self.config, "role_models", None) or {}).get(r, "").strip()
        if role_override:
            base_list = self.select_model_for_tier(provider, "normal")
            out = [role_override]
            for m in base_list:
                if m not in out:
                    out.append(m)
            return out
        tier_map = {
            "general": "fast",
            "creative": "normal",
            "research": "normal",
            "programming": "coding",
            "math": "deep",
            "reasoning": "deep",
            "vision": "normal",
        }
        return self.select_model_for_tier(provider, tier_map.get(r, "normal"))

    def active_provider_target(self, route_tier: str = "normal") -> dict[str, Any]:
        """Return exact configured provider, target provider, model ID, and key readiness (never the key)."""
        configured = (self.config.provider or "auto").lower().strip()
        cands = self._candidate_order(configured)
        target_prov = cands[0] if cands else ("offline" if configured == "offline" else "none")
        key_ready = self._is_provider_configured(target_prov) if target_prov not in {"offline", "none"} else False
        if target_prov in {"groq", "claude", "gemini", "openai", "ollama"}:
            models = self.select_model_for_tier(target_prov, route_tier)
            target_model = models[0] if models else ""
        elif target_prov == "transformers":
            target_model = self.config.transformers_model
        else:
            target_model = ""
        return {
            "configured_provider": configured,
            "target_provider": target_prov,
            "configured_model": target_model,
            "api_key_configured": key_ready,
        }

    def get_diagnostics(self) -> dict[str, Any]:
        """Return credential-free verification snapshot of the active AI provider and request history."""
        target = self.active_provider_target()
        status = self.connection_status
        if not target["api_key_configured"]:
            status = STATUS_DISCONNECTED
        elif status == STATUS_DISCONNECTED:
            status = STATUS_CONNECTED if self.last_request_meta.get("ok") else STATUS_DISCONNECTED
        summary = self.request_logger.summary()
        last = dict(self.last_request_meta or {})
        return {
            "ok": True,
            "configured_provider": target["configured_provider"],
            "active_provider": target["target_provider"],
            "configured_model": target["configured_model"],
            "last_actual_provider": str(last.get("provider") or ""),
            "last_actual_model": str(last.get("model") or ""),
            "status": status,
            "api_key_configured": target["api_key_configured"],
            "allow_silent_provider_switch": bool(self.allow_silent_provider_switch),
            "last_request_timestamp": str(last.get("timestamp") or ""),
            "last_first_token_ms": float(last.get("first_token_ms") or 0.0),
            "last_total_ms": float(last.get("total_ms") or 0.0),
            "last_status_code": int(last.get("status_code") or 0),
            "last_error_kind": str(last.get("error_kind") or ""),
            "last_error": str(last.get("error") or ""),
            "failover_used": bool(last.get("failover_used", False)),
            "failover_from": str(last.get("failover_from") or ""),
            "failover_reason": str(last.get("failover_reason") or ""),
            "failover_chain": list(last.get("failover_chain") or []),
            "credentials_exposed": False,
            "runtime": _safe_runtime_status(),
            **summary,
        }

    def _request_timeout(self) -> tuple[float, float]:
        conn = max(3.0, float(getattr(self.config, "stream_connect_timeout_sec", 10) or 10))
        read = max(15.0, float(getattr(self.config, "stream_read_timeout_sec", 90) or 90))
        return (conn, read)

    def _record_request(
        self,
        *,
        provider: str,
        model: str,
        requested_provider: str = "",
        requested_model: str = "",
        stream: bool = False,
        first_token_ms: float = 0.0,
        total_ms: float = 0.0,
        ok: bool = False,
        status_code: int = 0,
        error_kind: str = "",
        error: str = "",
        finish_reason: str = "",
        saw_done: bool = True,
        truncated: bool = False,
        cancelled: bool = False,
        reasoning_tokens: int = 0,
        update_status: bool = True,
        failover_used: bool = False,
        failover_from: str = "",
        failover_reason: str = "",
        failover_chain: list[str] | None = None,
    ) -> dict[str, Any]:
        entry = self.request_logger.log_request(
            provider=provider,
            model=model,
            requested_provider=requested_provider,
            requested_model=requested_model,
            stream=stream,
            first_token_ms=first_token_ms,
            total_ms=total_ms,
            ok=ok,
            status_code=status_code,
            error_kind=error_kind,
            error=error,
            finish_reason=finish_reason,
            saw_done=saw_done,
            truncated=truncated,
            cancelled=cancelled,
            reasoning_tokens=reasoning_tokens,
            failover_used=failover_used,
            failover_from=failover_from,
            failover_reason=failover_reason,
            failover_chain=failover_chain,
        )
        if update_status:
            self.last_request_meta = dict(entry)
            self.connection_status = STATUS_CONNECTED if ok else (STATUS_CONNECTED if cancelled else STATUS_ERROR)
        return entry

    def _post(self, url: str, **kwargs: Any) -> Any:
        """Use persistent HTTP keep-alive Session unless requests.post is patched by tests."""
        if requests.post is _ORIG_REQUESTS_POST:
            return self._http_session.post(url, **kwargs)
        return requests.post(url, **kwargs)

    def _get(self, url: str, **kwargs: Any) -> Any:
        """Use persistent HTTP keep-alive Session unless requests.get is patched by tests."""
        if requests.get is _ORIG_REQUESTS_GET:
            return self._http_session.get(url, **kwargs)
        return requests.get(url, **kwargs)

    def verify_groq_model(self, model: str = "") -> dict[str, Any]:
        """Verify the configured Groq model exists via /models without silently switching."""
        key = (getattr(self.config, "groq_api_key", "") or "").strip()
        target = (model or getattr(self.config, "groq_model", "openai/gpt-oss-120b") or "").strip()
        if not key or is_placeholder_secret(key):
            return {
                "ok": False,
                "model": target,
                "suggested_models": [],
                "message": "GROQ_API_KEY is missing or still set to placeholder text in .env.",
            }
        base = self._validate_http_base(getattr(self.config, "groq_base_url", "https://api.groq.com/openai/v1"))
        if not base:
            return {"ok": False, "model": target, "suggested_models": [], "message": "Invalid Groq base URL."}
        try:
            resp = self._get(
                f"{base}/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=15,
            )
            if resp.status_code == 401:
                return {"ok": False, "model": target, "suggested_models": [], "message": "Invalid GROQ_API_KEY (HTTP 401 Unauthorized). Check your .env file."}
            if not resp.ok:
                return {"ok": False, "model": target, "suggested_models": [], "message": f"Groq model check failed (HTTP {resp.status_code})."}
            data = resp.json().get("data") or []
            ids = sorted(
                str(item.get("id") or "").strip()
                for item in data
                if isinstance(item, dict) and str(item.get("id") or "").strip()
            )
            if target in ids:
                return {"ok": True, "model": target, "available_models": ids, "suggested_models": [], "message": f"Groq model '{target}' is available."}
            non_chat = ("prompt-guard", "safeguard", "whisper", "orpheus", "guard", "-tts")
            chat_ids = [m for m in ids if not any(tok in m.lower() for tok in non_chat)]
            suggested = [m for m in chat_ids if any(k in m.lower() for k in ("gpt-oss", "qwen", "llama", "mixtral", "gemma"))][:5] or chat_ids[:5] or ids[:5]
            sug_txt = ", ".join(suggested) if suggested else "none returned"
            return {
                "ok": False,
                "model": target,
                "available_models": ids,
                "suggested_models": suggested,
                "message": f"Groq model '{target}' is unavailable. Update AI_MODEL in .env to an accessible model (suggested: {sug_txt}).",
            }
        except Exception as exc:
            return {"ok": False, "model": target, "suggested_models": [], "message": f"Could not reach Groq to verify model: {exc}"}

    def select_model_for_tier(self, provider: str, route_tier: str = "normal") -> list[str]:
        """Return ordered [primary_model, fallback_model] list honoring role_models and model_profiles overrides."""
        prov = (provider or "").lower().strip()
        raw_tier = (route_tier or "normal").lower().strip()
        role_map = {
            "general": "fast",
            "creative": "smart",
            "research": "smart",
            "programming": "coding",
            "math": "deep",
            "reasoning": "deep",
            "vision": "smart",
            "normal": "smart",
        }
        tier_key = role_map.get(raw_tier, raw_tier)
        role_override = (getattr(self.config, "role_models", None) or {}).get(raw_tier, "").strip()
        overrides = (getattr(self.config, "model_profiles", None) or {}).get(prov, {})
        if role_override:
            base_cands = self.select_model_for_tier(prov, tier_key) if tier_key != raw_tier else []
            return [role_override, *[m for m in base_cands if m != role_override]]
        reg = DEFAULT_MODEL_TIERS.get(prov, {})
        allow_fb = bool(getattr(self.config, "allow_model_fallback", True))

        if prov == "groq":
            base = (getattr(self.config, "groq_model", "") or reg.get("smart", "openai/gpt-oss-120b")).strip()
            chosen = (overrides.get(tier_key) or base).strip()
            # Never silently switch Groq models when user explicitly configured AI_MODEL
            cands = [chosen]
        elif prov == "gemini":
            base = (self.config.gemini_model or reg.get("smart", "gemini-3.5-flash-lite")).strip()
            chosen = (overrides.get(tier_key) or (base if tier_key == "smart" else reg.get(tier_key, base))).strip()
            cands = [chosen, base, "gemini-3.5-flash-lite"] if allow_fb else [chosen]
        elif prov == "claude":
            base = (self.config.claude_model or reg.get("smart", "claude-sonnet-4-5")).strip()
            chosen = (overrides.get(tier_key) or (base if tier_key == "smart" else reg.get(tier_key, base))).strip()
            cands = [chosen, base] if allow_fb else [chosen]
        elif prov == "openai":
            base = (self.config.openai_model or reg.get("smart", "gpt-4o-mini")).strip()
            chosen = (overrides.get(tier_key) or (base if tier_key == "smart" else reg.get(tier_key, base))).strip()
            cands = [chosen, base] if allow_fb else [chosen]
        elif prov == "ollama":
            base = (self.config.ollama_model or reg.get("smart", "qwen2.5-coder:7b")).strip()
            chosen = (overrides.get(tier_key) or base).strip()
            cands = [chosen]
        else:
            cands = []
        seen: list[str] = []
        for m in cands:
            if m and m not in seen:
                seen.append(m)
        return seen

    def audit_models(self) -> list[dict[str, Any]]:
        """Summarize model routing, streaming support, and readiness per provider."""
        return [
            {
                "provider": "groq",
                "ready": bool((getattr(self.config, "groq_api_key", "") or "").strip() and not is_placeholder_secret(getattr(self.config, "groq_api_key", ""))),
                "fast": self.select_model_for_tier("groq", "fast")[0],
                "smart": self.select_model_for_tier("groq", "normal")[0],
                "coding": self.select_model_for_tier("groq", "coding")[0],
                "deep": self.select_model_for_tier("groq", "deep")[0],
                "streaming": True,
                "context_window": "131K tokens (openai/gpt-oss-120b)",
            },
            {
                "provider": "gemini",
                "ready": bool(self.config.gemini_api_key.strip()),
                "fast": self.select_model_for_tier("gemini", "fast")[0],
                "smart": self.select_model_for_tier("gemini", "normal")[0],
                "coding": self.select_model_for_tier("gemini", "coding")[0],
                "deep": self.select_model_for_tier("gemini", "deep")[0],
                "streaming": True,
                "context_window": "1M tokens",
            },
            {
                "provider": "claude",
                "ready": bool(self.config.anthropic_api_key.strip()),
                "fast": self.select_model_for_tier("claude", "fast")[0],
                "smart": self.select_model_for_tier("claude", "normal")[0],
                "coding": self.select_model_for_tier("claude", "coding")[0],
                "deep": self.select_model_for_tier("claude", "deep")[0],
                "streaming": True,
                "context_window": "200K tokens",
            },
            {
                "provider": "openai",
                "ready": bool(self.config.openai_api_key.strip()),
                "fast": self.select_model_for_tier("openai", "fast")[0],
                "smart": self.select_model_for_tier("openai", "normal")[0],
                "coding": self.select_model_for_tier("openai", "coding")[0],
                "deep": self.select_model_for_tier("openai", "deep")[0],
                "streaming": True,
                "context_window": "128K tokens",
            },
            {
                "provider": "ollama",
                "ready": self._is_ollama_up(),
                "fast": self.select_model_for_tier("ollama", "fast")[0],
                "smart": self.select_model_for_tier("ollama", "normal")[0],
                "coding": self.select_model_for_tier("ollama", "coding")[0],
                "deep": self.select_model_for_tier("ollama", "deep")[0],
                "streaming": True,
                "context_window": "Local model limit",
            },
        ]

    def available_providers(self) -> list[dict[str, Any]]:
        """Report readiness of every configured or local LLM backend."""
        ollama_up = self._is_ollama_up()
        tf_status = self.transformers.status()
        return [
            {
                "name": "groq",
                "ready": bool((getattr(self.config, "groq_api_key", "") or "").strip() and not is_placeholder_secret(getattr(self.config, "groq_api_key", ""))),
                "model": getattr(self.config, "groq_model", "openai/gpt-oss-120b"),
            },
            {
                "name": "claude",
                "ready": bool(self.config.anthropic_api_key.strip()),
                "model": self.config.claude_model,
            },
            {
                "name": "gemini",
                "ready": bool(self.config.gemini_api_key.strip()),
                "model": self.config.gemini_model,
            },
            {
                "name": "openai",
                "ready": bool(self.config.openai_api_key.strip()),
                "model": self.config.openai_model,
            },
            {
                "name": "ollama",
                "ready": ollama_up,
                "model": self.config.ollama_model,
            },
            {
                "name": "transformers",
                "ready": bool(tf_status["transformers_installed"] and tf_status["torch_installed"]),
                "model": self.config.transformers_model,
            },
        ]

    def has_fast_llm(self) -> bool:
        """Return True if a cloud LLM key is configured or local Ollama is reachable."""
        selected = (self.config.provider or "auto").lower().strip()
        if selected == "offline":
            return False
        if selected == "groq":
            key = (getattr(self.config, "groq_api_key", "") or "").strip()
            return bool(key and not is_placeholder_secret(key))
        if selected == "claude":
            return bool(self.config.anthropic_api_key.strip())
        if selected == "gemini":
            return bool(self.config.gemini_api_key.strip())
        if selected == "openai":
            return bool(self.config.openai_api_key.strip())
        if selected == "ollama":
            return self._is_ollama_up()
        if selected == "transformers":
            return is_transformers_available()
        return (
            bool((getattr(self.config, "groq_api_key", "") or "").strip() and not is_placeholder_secret(getattr(self.config, "groq_api_key", "")))
            or bool(self.config.anthropic_api_key.strip())
            or bool(self.config.gemini_api_key.strip())
            or bool(self.config.openai_api_key.strip())
            or self._is_ollama_up()
        )

    def generate_messages(
        self,
        messages: list[dict[str, str]],
        system_prompt: str = "",
        provider_override: str = "",
        temperature: float = 0.2,
        max_tokens: int = 1200,
        route_tier: str = "normal",
    ) -> LLMResult:
        """Generate text from structured multi-turn chat messages."""
        clean_msgs = [
            {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
            for m in messages
            if str(m.get("content", "")).strip()
        ]
        if not clean_msgs:
            return LLMResult(ok=False, provider="none", model="", error="Empty message list.")
        last_prompt = clean_msgs[-1]["content"]
        return self.generate(
            last_prompt,
            system_prompt=system_prompt,
            provider_override=provider_override,
            temperature=temperature,
            max_tokens=max_tokens,
            messages=clean_msgs,
            route_tier=route_tier,
        )

    def generate_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        tool_executor: Any,
        system_prompt: str = "",
        provider_override: str = "",
        temperature: float = 0.2,
        max_tokens: int = 2400,
        route_tier: str = "smart",
        max_rounds: int = 5,
        max_tool_result_chars: int = 6500,
        read_only_tools: frozenset[str] | None = None,
        max_parallel_tools: int = 4,
        tool_timeout_sec: float = 15.0,
    ) -> dict[str, Any]:
        """Run an OpenAI/Groq-compatible function/tool-calling loop executing real backend Python tools."""
        selected = (provider_override or self.config.provider or "auto").lower().strip()
        if selected == "offline":
            self.connection_status = STATUS_DISCONNECTED
            return {"ok": False, "provider": "offline", "model": "", "error": "AI provider is set to offline.", "tool_trace": []}
        order = [p for p in self._candidate_order(selected) if p in {"groq", "openai"}]
        if not order:
            return {
                "ok": False,
                "provider": selected,
                "model": "",
                "error": f"Active provider '{selected}' does not support OpenAI-style function calling.",
                "tool_trace": [],
            }

        convo: list[dict[str, Any]] = [dict(m) for m in messages if isinstance(m, dict)]
        tool_trace: list[dict[str, Any]] = []
        last_res: LLMResult | None = None
        last_provider = order[0]
        last_model = ""

        def _compact_tool_json(payload: Any) -> str:
            raw = json.dumps(payload, ensure_ascii=False)
            if len(raw) <= max_tool_result_chars:
                return raw
            if isinstance(payload, dict):
                slim = dict(payload)
                if isinstance(slim.get("content"), str) and len(slim["content"]) > max_tool_result_chars // 2:
                    slim["content"] = compact_tool_result(slim["content"], max_chars=max(400, max_tool_result_chars // 2))
                    slim["truncated_for_context"] = True
                elif isinstance(slim.get("entries"), list) and len(slim["entries"]) > 60:
                    slim["entries"] = slim["entries"][:60]
                    slim["truncated_for_context"] = True
                elif isinstance(slim.get("matches"), list) and len(slim["matches"]) > 30:
                    slim["matches"] = slim["matches"][:30]
                    slim["truncated_for_context"] = True
                elif isinstance(slim.get("tree"), str) and len(slim["tree"]) > max_tool_result_chars // 2:
                    slim["tree"] = slim["tree"][: max_tool_result_chars // 2] + "\n...[truncated]"
                    slim["truncated_for_context"] = True
                raw2 = json.dumps(slim, ensure_ascii=False)
                if len(raw2) <= max_tool_result_chars:
                    return raw2
            return json.dumps(
                {
                    "ok": bool(payload.get("ok")) if isinstance(payload, dict) else True,
                    "truncated_for_context": True,
                    "preview": raw[: max(500, max_tool_result_chars - 200)],
                },
                ensure_ascii=False,
            )

        for round_idx in range(max(1, int(max_rounds))):
            is_final_forced = (round_idx == max_rounds - 1) and bool(tool_trace)
            round_tools = None if is_final_forced else tools
            round_choice = None if is_final_forced else "auto"
            res: LLMResult | None = None
            for prov in order:
                if not self._is_provider_configured(prov) and selected == "auto":
                    continue
                self.connection_status = STATUS_CONNECTING
                t0 = time.perf_counter()
                res = self._call_single(
                    prov,
                    prompt="",
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    allow_unconfigured_skip=False,
                    messages=convo,
                    route_tier=route_tier,
                    tools=round_tools,
                    tool_choice=round_choice,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self._record_request(
                    provider=res.provider,
                    model=res.model,
                    requested_provider=selected,
                    requested_model=res.requested_model or res.model,
                    stream=False,
                    first_token_ms=elapsed_ms if res.ok else 0.0,
                    total_ms=elapsed_ms,
                    ok=res.ok,
                    status_code=res.status_code,
                    error_kind=res.error_kind,
                    error=res.error,
                    finish_reason=res.finish_reason,
                    saw_done=res.saw_done,
                    truncated=res.truncated,
                    reasoning_tokens=res.reasoning_tokens,
                    update_status=True,
                )
                last_res = res
                last_provider = res.provider
                last_model = res.model
                if res.ok:
                    order = [prov]  # Stay on the same provider within one multi-round tool conversation
                    break
            if res is None or not res.ok:
                return {
                    "ok": False,
                    "provider": last_provider,
                    "model": last_model,
                    "error": res.error if res else "No tool-capable LLM backend available.",
                    "error_kind": res.error_kind if res else "",
                    "status_code": res.status_code if res else 0,
                    "tool_trace": tool_trace,
                }

            if not res.tool_calls:
                return {
                    "ok": True,
                    "provider": res.provider,
                    "model": res.model,
                    "text": res.text,
                    "finish_reason": res.finish_reason,
                    "saw_done": res.saw_done,
                    "truncated": res.truncated,
                    "reasoning_tokens": res.reasoning_tokens,
                    "tool_trace": tool_trace,
                }

            # Append assistant tool_calls message and execute every real tool request
            convo.append(
                {
                    "role": "assistant",
                    "content": res.text or None,
                    "tool_calls": res.tool_calls,
                }
            )
            ro_set = read_only_tools if read_only_tools is not None else frozenset(
                {
                    "fs_list_dir",
                    "fs_read_file",
                    "fs_explore_tree",
                    "fs_search_files",
                    "fs_inspect_project",
                    "fs_get_metadata",
                    "web_search",
                    "memory_recall",
                }
            )
            parsed_calls: list[tuple[str, str, Any]] = []
            for idx_tc, tc in enumerate(res.tool_calls):
                call_id = str(tc.get("id") or f"call_{len(tool_trace) + idx_tc + 1}")
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                parsed_calls.append((call_id, str(fn.get("name") or ""), fn.get("arguments") or "{}"))

            def _exec_one(fn_name_i: str, fn_args_i: Any) -> dict[str, Any]:
                try:
                    out = tool_executor(fn_name_i, fn_args_i)
                except Exception as exc:
                    out = {"ok": False, "error_kind": "tool_exception", "error": sanitize_log_text(exc, 240)}
                return out if isinstance(out, dict) else {"ok": True, "result": str(out)}

            all_ro = len(parsed_calls) > 1 and all(fn_n in ro_set for _, fn_n, _ in parsed_calls)
            if all_ro:
                from concurrent.futures import ThreadPoolExecutor, TimeoutError as _FutureTimeout

                exec_results: list[dict[str, Any]] = []
                with ThreadPoolExecutor(max_workers=min(max(1, int(max_parallel_tools)), len(parsed_calls))) as pool:
                    futs = [pool.submit(_exec_one, fn_n, fn_a) for _, fn_n, fn_a in parsed_calls]
                    for fut in futs:
                        try:
                            exec_results.append(fut.result(timeout=max(1.0, float(tool_timeout_sec))))
                        except _FutureTimeout:
                            exec_results.append({"ok": False, "error_kind": "tool_timeout", "error": f"Read-only tool exceeded {tool_timeout_sec:g}s timeout."})
                        except Exception as exc:
                            exec_results.append({"ok": False, "error_kind": "tool_exception", "error": sanitize_log_text(exc, 240)})
            else:
                # Write / confirmation-gated / state-mutating calls ALWAYS run strictly sequentially
                exec_results = [_exec_one(fn_n, fn_a) for _, fn_n, fn_a in parsed_calls]

            for (call_id, fn_name, fn_args), t_res in zip(parsed_calls, exec_results):
                tool_trace.append(
                    {
                        "id": call_id,
                        "name": fn_name,
                        "arguments": fn_args if isinstance(fn_args, str) else json.dumps(fn_args, ensure_ascii=False),
                        "ok": bool(t_res.get("ok")),
                        "error_kind": str(t_res.get("error_kind") or ""),
                        "path": str(t_res.get("path") or t_res.get("root") or ""),
                        "result": t_res,
                    }
                )
                convo.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": fn_name,
                        "content": _compact_tool_json(t_res),
                    }
                )

        # Fallback if the last round still returned tool calls: synthesize strictly from tool_trace
        return {
            "ok": bool(last_res and last_res.text),
            "provider": last_provider,
            "model": last_model,
            "text": (last_res.text if last_res else ""),
            "error": "" if (last_res and last_res.text) else "Tool loop reached max rounds without final summary.",
            "tool_trace": tool_trace,
        }

    def generate(
        self,
        prompt: str,
        system_prompt: str = "",
        provider_override: str = "",
        temperature: float = 0.2,
        max_tokens: int = 1200,
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
        background: bool = False,
    ) -> LLMResult:
        """Generate text from the requested or auto-cascaded LLM provider."""
        selected = (provider_override or self.config.provider or "auto").lower().strip()
        if selected == "offline":
            self.connection_status = STATUS_DISCONNECTED
            return LLMResult(ok=False, provider="offline", model="", error="AI provider is set to offline.")

        order = self._candidate_order(selected)
        if not order:
            self.connection_status = STATUS_DISCONNECTED
            return LLMResult(ok=False, provider=selected, model="", error="No LLM backend configured or reachable.")

        errors: list[str] = []
        last_res: LLMResult | None = None
        chain_tried: list[str] = []
        failover_from_val = ""
        failover_reason_val = ""
        fb_statuses = self._failover_statuses()
        allow_fb = bool(getattr(self.config, "allow_provider_fallback", False))
        for idx, prov in enumerate(order):
            if not self._is_provider_configured(prov) and selected == "auto":
                continue
            if not background:
                self.connection_status = STATUS_CONNECTING
            chain_tried.append(prov)
            t0 = time.perf_counter()
            res = self._call_single(
                prov,
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                allow_unconfigured_skip=False,
                messages=messages,
                route_tier=route_tier,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            last_res = res
            used_fb = bool(failover_from_val and idx > 0 and res.ok)
            if used_fb:
                res.fallback_from = res.fallback_from or failover_from_val
                res.failover_reason = failover_reason_val
            res.failover_chain_tried = list(chain_tried)
            self._record_request(
                provider=res.provider,
                model=res.model,
                requested_provider=selected,
                requested_model=res.requested_model or res.model,
                stream=False,
                first_token_ms=elapsed_ms if res.ok else 0.0,
                total_ms=elapsed_ms,
                ok=res.ok,
                status_code=res.status_code,
                error_kind=res.error_kind,
                error=res.error,
                finish_reason=res.finish_reason,
                saw_done=res.saw_done,
                truncated=res.truncated,
                reasoning_tokens=res.reasoning_tokens,
                update_status=not background,
                failover_used=used_fb,
                failover_from=failover_from_val if used_fb else "",
                failover_reason=failover_reason_val if used_fb else "",
                failover_chain=list(chain_tried),
            )
            if res.ok:
                return res
            if res.error:
                errors.append(f"{prov}: {res.error}")
            # Fail over ONLY if explicitly opted in AND the failure status is eligible (e.g. 429 or 404)
            has_next = idx + 1 < len(order)
            if has_next and allow_fb and int(res.status_code or 0) in fb_statuses:
                if not failover_from_val:
                    failover_from_val = f"{res.provider}/{res.model}" if res.model else res.provider
                    failover_reason_val = f"HTTP {res.status_code} ({res.error_kind or 'error'})"
                continue
            if has_next and self.allow_silent_provider_switch:
                continue
            break

        return LLMResult(
            ok=False,
            provider=last_res.provider if last_res else selected,
            model=last_res.model if last_res else "",
            requested_model=last_res.requested_model if last_res else "",
            error=" | ".join(errors) if errors else "No LLM backend available.",
            status_code=last_res.status_code if last_res else 0,
            error_kind=last_res.error_kind if last_res else "",
        )

    def _call_single(
        self,
        provider: str,
        prompt: str,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        allow_unconfigured_skip: bool,
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
        background: bool = False,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> LLMResult:
        if provider == "groq":
            g_key = (getattr(self.config, "groq_api_key", "") or "").strip()
            g_model = (getattr(self.config, "groq_model", "openai/gpt-oss-120b") or "openai/gpt-oss-120b").strip()
            if not g_key or is_placeholder_secret(g_key):
                return LLMResult(
                    ok=False,
                    provider="groq",
                    model=g_model,
                    requested_model=g_model,
                    error="" if allow_unconfigured_skip else "GROQ_API_KEY is missing or still set to placeholder text in .env.",
                )
            return self._call_groq(
                prompt,
                system_prompt,
                temperature,
                max_tokens,
                messages=messages,
                route_tier=route_tier,
                tools=tools,
                tool_choice=tool_choice,
            )

        if provider == "claude":
            if not self.config.anthropic_api_key.strip():
                return LLMResult(ok=False, provider="claude", model=self.config.claude_model, error="" if allow_unconfigured_skip else "Anthropic API key not configured.")
            return self._call_claude(prompt, system_prompt, temperature, max_tokens, messages=messages, route_tier=route_tier)

        if provider == "gemini":
            if not self.config.gemini_api_key.strip():
                return LLMResult(ok=False, provider="gemini", model=self.config.gemini_model, error="" if allow_unconfigured_skip else "Gemini API key not configured.")
            return self._call_gemini(prompt, system_prompt, temperature, max_tokens, messages=messages, route_tier=route_tier)

        if provider == "openai":
            if not self.config.openai_api_key.strip():
                return LLMResult(ok=False, provider="openai", model=self.config.openai_model, error="" if allow_unconfigured_skip else "OpenAI API key not configured.")
            return self._call_openai(
                prompt,
                system_prompt,
                temperature,
                max_tokens,
                messages=messages,
                route_tier=route_tier,
                tools=tools,
                tool_choice=tool_choice,
            )

        if provider == "ollama":
            return self._call_ollama(prompt, system_prompt, temperature, messages=messages, max_tokens=max_tokens)

        if provider == "transformers":
            if not is_transformers_available():
                return LLMResult(
                    ok=False,
                    provider="transformers",
                    model=self.config.transformers_model,
                    error="" if allow_unconfigured_skip else "HuggingFace `transformers` is not installed.",
                )
            try:
                joined_prompt = (
                    "\n".join(f"{m['role']}: {m['content']}" for m in messages)
                    if messages
                    else prompt
                )
                txt = self.transformers.generate(
                    joined_prompt, system_prompt=system_prompt, max_new_tokens=min(max_tokens, 512)
                )
                return LLMResult(
                    ok=bool(txt),
                    provider="transformers",
                    model=self.config.transformers_model,
                    text=txt,
                    error="" if txt else "Empty response from local Transformers model.",
                )
            except Exception as exc:
                return LLMResult(ok=False, provider="transformers", model=self.config.transformers_model, error=str(exc))

        return LLMResult(ok=False, provider=provider, model="", error=f"Unknown provider '{provider}'.")

    def _call_groq(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        messages: list[dict[str, Any]] | None = None,
        route_tier: str = "normal",
        background: bool = False,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> LLMResult:
        """Call Groq's official OpenAI-compatible chat completions endpoint (never OpenAI Responses API)."""
        base = self._validate_http_base(getattr(self.config, "groq_base_url", "https://api.groq.com/openai/v1"))
        g_model = self.select_model_for_tier("groq", route_tier)[0]
        g_key = (getattr(self.config, "groq_api_key", "") or "").strip()
        if not base:
            return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error="Invalid Groq base URL scheme.")
        if not g_key or is_placeholder_secret(g_key):
            return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error="GROQ_API_KEY is missing or still set to placeholder text in .env.")
        url = f"{base}/chat/completions"
        msg_list: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}] if system_prompt else []
        msg_list.extend(messages or [{"role": "user", "content": prompt}])
        payload: dict[str, Any] = {
            "model": g_model,
            "messages": msg_list,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        last_err = ""
        est_in = estimate_tokens(system_prompt + " ".join(str(m.get("content") or "") for m in msg_list))
        for attempt in range(2):
            try:
                self.rate_pacer.reserve("groq", est_in + min(max_tokens, 512))
                resp = self._post(
                    url,
                    headers={"Authorization": f"Bearer {g_key}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=self._request_timeout(),
                )
                status = int(getattr(resp, "status_code", 200 if getattr(resp, "ok", False) else 0) or 0)
                if status in {401, 403}:
                    info = classify_provider_error(status, getattr(resp, "text", ""))
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, status_code=status, error_kind=info["error_kind"], error=f"Groq {info['label']} (HTTP {status}): {info['summary']}")
                if status == 404:
                    check = self.verify_groq_model(g_model)
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, status_code=404, error_kind="model_unavailable", error=check["message"])
                if status in _RETRY_STATUS and attempt == 0:
                    time.sleep(_retry_delay_seconds(resp, attempt))
                    continue
                if status == 429:
                    info = classify_provider_error(429, getattr(resp, "text", ""))
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, status_code=429, error_kind=info["error_kind"], error=f"Groq {info['label']} (HTTP 429): {info['summary']}")
                if not resp.ok:
                    info = classify_provider_error(status, getattr(resp, "text", ""))
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, status_code=status, error_kind=info["error_kind"], error=f"HTTP {status}: {sanitize_log_text(resp.text, 240)}")
                data = resp.json()
                choices = data.get("choices") or []
                first = choices[0] if choices and isinstance(choices[0], dict) else {}
                msg_obj = first.get("message") or {}
                fr = str(first.get("finish_reason") or "").strip().lower()
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                raw_tcs = msg_obj.get("tool_calls") if isinstance(msg_obj.get("tool_calls"), list) else []
                txt = str(msg_obj.get("content") or "").strip()
                has_ok = bool(txt or raw_tcs)
                return LLMResult(
                    ok=has_ok,
                    provider="groq",
                    model=g_model,
                    requested_model=g_model,
                    text=txt,
                    error="" if has_ok else "Empty response content from Groq.",
                    finish_reason=fr,
                    saw_done=True,
                    truncated=(fr in TRUNCATION_FINISH_REASONS),
                    usage=usage,
                    reasoning_tokens=_extract_reasoning_tokens(usage),
                    tool_calls=raw_tcs,
                )
            except Exception as exc:
                last_err = sanitize_log_text(exc, 240)
                if attempt == 0:
                    time.sleep(0.4)
                    continue
        info = classify_provider_error(0, last_err)
        return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error_kind=info["error_kind"], error=last_err)

    def _call_claude(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
        background: bool = False,
    ) -> LLMResult:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self.config.anthropic_api_key.strip(),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        msg_list = [
            {"role": "assistant" if m.get("role") == "assistant" else "user", "content": m.get("content", "")}
            for m in (messages or [{"role": "user", "content": prompt}])
        ]
        models_to_try = self.select_model_for_tier("claude", route_tier)
        req_model = models_to_try[0] if models_to_try else self.config.claude_model
        last_err = ""
        for idx, c_model in enumerate(models_to_try):
            has_fallback = idx + 1 < len(models_to_try)
            payload: dict[str, Any] = {
                "model": c_model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": msg_list,
            }
            if system_prompt:
                payload["system"] = system_prompt
            try:
                resp = self._post(url, headers=headers, json=payload, timeout=self._request_timeout())
                if not resp.ok:
                    status = int(getattr(resp, "status_code", 0) or 0)
                    info = classify_provider_error(status, getattr(resp, "text", ""))
                    last_err = f"HTTP {status}: {sanitize_log_text(resp.text, 240)}"
                    if has_fallback and status == 404:
                        continue
                    return LLMResult(ok=False, provider="claude", model=c_model, requested_model=req_model, status_code=status, error_kind=info["error_kind"], error=last_err)
                data = resp.json()
                blocks = data.get("content", [])
                text = "\n".join(
                    b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
                ).strip()
                stop_r = str(data.get("stop_reason") or "").strip().lower()
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                fb_from = req_model if c_model != req_model else ""
                return LLMResult(
                    ok=bool(text),
                    provider="claude",
                    model=c_model,
                    requested_model=req_model,
                    fallback_from=fb_from,
                    text=text,
                    error="" if text else "Empty response content from Claude.",
                    finish_reason=stop_r,
                    saw_done=True,
                    truncated=(stop_r in TRUNCATION_FINISH_REASONS),
                    usage=usage,
                )
            except Exception as exc:
                last_err = str(exc)
                return LLMResult(ok=False, provider="claude", model=c_model, requested_model=req_model, error=last_err)
        return LLMResult(ok=False, provider="claude", model=req_model, requested_model=req_model, error=last_err)

    @staticmethod
    def _build_gemini_rest_payload(
        prompt: str,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        messages: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Build structured multi-turn Gemini REST payload with systemInstruction."""
        src = messages or [{"role": "user", "content": prompt}]
        contents = [
            {
                "role": "model" if str(m.get("role", "user")).lower() == "assistant" else "user",
                "parts": [{"text": str(m.get("content", ""))}],
            }
            for m in src
            if str(m.get("content", "")).strip()
        ] or [{"role": "user", "parts": [{"text": prompt}]}]
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        return payload

    def _call_gemini(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
        background: bool = False,
    ) -> LLMResult:
        api_key = self.config.gemini_api_key.strip()
        models_to_try = self.select_model_for_tier("gemini", route_tier)
        if not models_to_try:
            models_to_try = [(self.config.gemini_model or "gemini-3.5-flash-lite").strip()]
        req_model = models_to_try[0]
        if messages:
            conv = "\n".join(f"{m.get('role', 'user').title()}: {m.get('content', '')}" for m in messages)
            combined = f"{system_prompt}\n\n{conv}".strip() if system_prompt else conv
        else:
            combined = f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt
        rest_payload = self._build_gemini_rest_payload(
            prompt, system_prompt, temperature, max_tokens, messages=messages
        )

        last_err = ""
        for idx, candidate_model in enumerate(models_to_try):
            has_fallback = idx + 1 < len(models_to_try)
            fb_from = req_model if candidate_model != req_model else ""

            # Try official google-genai SDK first if installed
            try:
                from google import genai  # type: ignore
                from google.genai import types  # type: ignore

                client = genai.Client(api_key=api_key)
                sdk_contents: Any = combined
                try:
                    if rest_payload.get("contents"):
                        sdk_contents = [
                            types.Content(
                                role=c["role"],
                                parts=[types.Part.from_text(text=p["text"]) for p in c.get("parts", [])],
                            )
                            for c in rest_payload["contents"]
                        ]
                except Exception:
                    sdk_contents = combined
                gen_cfg = types.GenerateContentConfig(
                    system_instruction=system_prompt or None,
                    temperature=temperature,
                    max_output_tokens=max_tokens,
                )
                resp = client.models.generate_content(
                    model=candidate_model,
                    contents=sdk_contents,
                    config=gen_cfg,
                )
                txt = (resp.text or "").strip()
                if txt:
                    return LLMResult(ok=True, provider="gemini", model=candidate_model, requested_model=req_model, fallback_from=fb_from, text=txt)
            except ImportError:
                pass
            except Exception as exc:
                last_err = str(exc)
                if has_fallback and ("404" in last_err or "NOT_FOUND" in last_err):
                    continue
                return LLMResult(ok=False, provider="gemini", model=candidate_model, requested_model=req_model, error=last_err)

            # Direct HTTPS REST fallback (passes key via header rather than URL query string)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:generateContent"
            try:
                resp = self._post(
                    url,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=rest_payload,
                    timeout=self._request_timeout(),
                )
                if not resp.ok:
                    status = int(getattr(resp, "status_code", 0) or 0)
                    info = classify_provider_error(status, getattr(resp, "text", ""))
                    last_err = f"HTTP {status}: {sanitize_log_text(resp.text, 240)}"
                    if has_fallback and status == 404:
                        continue
                    return LLMResult(ok=False, provider="gemini", model=candidate_model, requested_model=req_model, status_code=status, error_kind=info["error_kind"], error=last_err)
                data = resp.json()
                candidates = data.get("candidates", [])
                if candidates:
                    c0 = candidates[0] if isinstance(candidates[0], dict) else {}
                    parts = (c0.get("content") or {}).get("parts") or []
                    fr = str(c0.get("finishReason") or "").strip().lower()
                    txt = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
                    return LLMResult(
                        ok=bool(txt),
                        provider="gemini",
                        model=candidate_model,
                        requested_model=req_model,
                        fallback_from=fb_from,
                        text=txt,
                        error="" if txt else "Empty response text from Gemini.",
                        finish_reason=fr,
                        saw_done=True,
                        truncated=(fr in TRUNCATION_FINISH_REASONS),
                    )
                last_err = "No candidates returned."
            except Exception as exc:
                last_err = str(exc)
                return LLMResult(ok=False, provider="gemini", model=candidate_model, requested_model=req_model, error=last_err)

        return LLMResult(ok=False, provider="gemini", model=req_model, requested_model=req_model, error=last_err or "Gemini request failed.")

    @staticmethod
    def _validate_http_base(url: str) -> str | None:
        cleaned = url.strip().rstrip("/")
        parsed = urllib.parse.urlparse(cleaned)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return None
        return cleaned

    def _call_openai(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        messages: list[dict[str, Any]] | None = None,
        route_tier: str = "normal",
        background: bool = False,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> LLMResult:
        base = self._validate_http_base(self.config.openai_base_url)
        if not base:
            return LLMResult(ok=False, provider="openai", model=self.config.openai_model, error="Invalid OpenAI base URL scheme (requires http:// or https://).")
        url = f"{base}/chat/completions"
        msg_list: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}] if system_prompt else []
        msg_list.extend(messages or [{"role": "user", "content": prompt}])
        models_to_try = self.select_model_for_tier("openai", route_tier)
        req_model = models_to_try[0] if models_to_try else self.config.openai_model
        last_err = ""
        for idx, o_model in enumerate(models_to_try):
            has_fallback = idx + 1 < len(models_to_try)
            payload: dict[str, Any] = {
                "model": o_model,
                "messages": msg_list,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if tools:
                payload["tools"] = tools
                if tool_choice is not None:
                    payload["tool_choice"] = tool_choice
            try:
                resp = self._post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self.config.openai_api_key.strip()}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=self._request_timeout(),
                )
                if not resp.ok:
                    status = int(getattr(resp, "status_code", 0) or 0)
                    info = classify_provider_error(status, getattr(resp, "text", ""))
                    last_err = f"HTTP {status}: {sanitize_log_text(resp.text, 240)}"
                    if has_fallback and status == 404:
                        continue
                    return LLMResult(ok=False, provider="openai", model=o_model, requested_model=req_model, status_code=status, error_kind=info["error_kind"], error=last_err)
                data = resp.json()
                choices = data.get("choices") or []
                first = choices[0] if choices and isinstance(choices[0], dict) else {}
                msg_obj = first.get("message") or {}
                fr = str(first.get("finish_reason") or "").strip().lower()
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                raw_tcs = msg_obj.get("tool_calls") if isinstance(msg_obj.get("tool_calls"), list) else []
                txt = str(msg_obj.get("content") or "").strip()
                has_ok = bool(txt or raw_tcs)
                fb_from = req_model if o_model != req_model else ""
                return LLMResult(
                    ok=has_ok,
                    provider="openai",
                    model=o_model,
                    requested_model=req_model,
                    fallback_from=fb_from,
                    text=txt,
                    error="" if has_ok else "Empty response content from OpenAI.",
                    finish_reason=fr,
                    saw_done=True,
                    truncated=(fr in TRUNCATION_FINISH_REASONS),
                    usage=usage,
                    reasoning_tokens=_extract_reasoning_tokens(usage),
                    tool_calls=raw_tcs,
                )
            except Exception as exc:
                last_err = str(exc)
                return LLMResult(ok=False, provider="openai", model=o_model, requested_model=req_model, error=last_err)
        return LLMResult(ok=False, provider="openai", model=req_model, requested_model=req_model, error=last_err)

    def _call_ollama(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float,
        messages: list[dict[str, str]] | None = None,
        max_tokens: int = 2048,
    ) -> LLMResult:
        base = self._validate_http_base(self.config.ollama_url)
        if not base:
            return LLMResult(ok=False, provider="ollama", model=self.config.ollama_model, error="Invalid Ollama URL scheme (requires http:// or https://).")
        body_prompt = (
            "\n".join(f"{m.get('role', 'user').title()}: {m.get('content', '')}" for m in messages)
            if messages
            else prompt
        )
        try:
            resp = requests.post(
                f"{base}/api/generate",
                json={
                    "model": self.config.ollama_model,
                    "prompt": f"{system_prompt}\n\n{body_prompt}".strip() if system_prompt else body_prompt,
                    "stream": False,
                    "options": {"temperature": temperature, "num_predict": max_tokens},
                },
                timeout=self._request_timeout(),
            )
            if resp.ok:
                data = resp.json()
                txt = str(data.get("response") or "").strip()
                dr = str(data.get("done_reason") or "").strip().lower()
                return LLMResult(
                    ok=bool(txt),
                    provider="ollama",
                    model=self.config.ollama_model,
                    text=txt,
                    error="" if txt else "Empty response text from Ollama.",
                    finish_reason=dr,
                    saw_done=bool(data.get("done", True)),
                    truncated=(dr in TRUNCATION_FINISH_REASONS),
                )
            return LLMResult(ok=False, provider="ollama", model=self.config.ollama_model, error=f"HTTP {resp.status_code}")
        except Exception as exc:
            return LLMResult(ok=False, provider="ollama", model=self.config.ollama_model, error=str(exc))

    def _is_ollama_up(self) -> bool:
        now = time.monotonic()
        if (now - self._ollama_cache_ts) < 20.0:
            return self._ollama_cache_up
        up = False
        try:
            parsed = urllib.parse.urlparse(self.config.ollama_url)
            host = parsed.hostname or "127.0.0.1"
            if host.lower() in {"localhost", "::1"}:
                host = "127.0.0.1"
            port = parsed.port or 11434
            with socket.create_connection((host, port), timeout=0.04):
                r = requests.get(f"{self.config.ollama_url.rstrip('/')}/api/tags", timeout=0.35)
                up = bool(r.ok)
        except Exception:
            up = False
        self._ollama_cache_ts = now
        self._ollama_cache_up = up
        return up

    def embed_texts(self, texts: list[str]) -> tuple[str, list[list[float]] | None]:
        """Compute dense embeddings via Ollama or HuggingFace Transformers if available."""
        if not texts:
            return ("none", [])
        base = self._validate_http_base(self.config.ollama_url)
        if base and self._is_ollama_up():
            try:
                vectors: list[list[float]] = []
                for item in texts:
                    r = requests.post(
                        f"{base}/api/embeddings",
                        json={"model": self.config.ollama_model, "prompt": item},
                        timeout=6,
                    )
                    if not r.ok:
                        vectors = []
                        break
                    payload = r.json()
                    emb = payload.get("embedding") if isinstance(payload, dict) else None
                    if isinstance(emb, list) and emb:
                        vectors.append([float(x) for x in emb])
                    else:
                        vectors = []
                        break
                if len(vectors) == len(texts):
                    return ("ollama", vectors)
            except Exception:
                pass
        if is_transformers_available():
            try:
                vecs = self.transformers.embed_texts(texts)
                return ("transformers", vecs)
            except Exception:
                pass
        return ("tfidf", None)

    def generate_with_image(
        self,
        prompt: str,
        image_path: str | Path,
        system_prompt: str = "",
        provider_override: str = "",
        max_tokens: int = 1000,
    ) -> LLMResult:
        """Analyze an image/screenshot using multimodal Claude, Gemini, OpenAI, or Ollama vision."""
        p = Path(image_path)
        if not p.is_file():
            return LLMResult(ok=False, provider="vision", model="", error=f"Image not found: {p}")
        try:
            if p.stat().st_size == 0:
                return LLMResult(ok=False, provider="vision", model="", error=f"Image file is empty: {p.name}")
        except OSError as exc:
            return LLMResult(ok=False, provider="vision", model="", error=str(exc))
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        mime_map = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
        mime = mime_map.get(p.suffix.lower(), "image/png")

        selected = (provider_override or self.config.provider or "auto").lower().strip()
        order = ["claude", "gemini", "openai", "ollama"] if selected == "auto" else [selected]

        for prov in order:
            if prov == "claude" and self.config.anthropic_api_key.strip():
                try:
                    resp = requests.post(
                        "https://api.anthropic.com/v1/messages",
                        headers={
                            "x-api-key": self.config.anthropic_api_key.strip(),
                            "anthropic-version": "2023-06-01",
                            "content-type": "application/json",
                        },
                        json={
                            "model": self.config.claude_model,
                            "max_tokens": max_tokens,
                            "system": system_prompt or "You are ULTRON vision assistant.",
                            "messages": [
                                {
                                    "role": "user",
                                    "content": [
                                        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}},
                                        {"type": "text", "text": prompt},
                                    ],
                                }
                            ],
                        },
                        timeout=35,
                    )
                    if resp.ok:
                        txt = "\n".join(
                            b.get("text", "") for b in resp.json().get("content", []) if b.get("type") == "text"
                        ).strip()
                        if txt:
                            return LLMResult(ok=True, provider="claude", model=self.config.claude_model, text=txt)
                except Exception:
                    pass

            if prov == "gemini" and self.config.gemini_api_key.strip():
                g_model = (self.config.gemini_model or "gemini-3.5-flash-lite").strip()
                g_key = self.config.gemini_api_key.strip()
                for candidate_model in ([g_model] if g_model == "gemini-3.5-flash-lite" else [g_model, "gemini-3.5-flash-lite"]):
                    try:
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:generateContent"
                        resp = requests.post(
                            url,
                            headers={"x-goog-api-key": g_key, "Content-Type": "application/json"},
                            json={
                                "contents": [
                                    {
                                        "parts": [
                                            {"text": f"{system_prompt}\n\n{prompt}".strip()},
                                            {"inline_data": {"mime_type": mime, "data": b64}},
                                        ]
                                    }
                                ]
                            },
                            timeout=35,
                        )
                        if resp.status_code == 404:
                            continue
                        if resp.ok:
                            cands = resp.json().get("candidates") or []
                            if cands and isinstance(cands[0], dict):
                                parts = (cands[0].get("content") or {}).get("parts") or []
                                txt = "\n".join(str(pt.get("text") or "") for pt in parts if isinstance(pt, dict)).strip()
                                if txt:
                                    return LLMResult(ok=True, provider="gemini", model=candidate_model, text=txt)
                    except Exception:
                        pass

            if prov == "openai" and self.config.openai_api_key.strip():
                base = self._validate_http_base(self.config.openai_base_url)
                if base:
                    try:
                        resp = requests.post(
                            f"{base}/chat/completions",
                            headers={
                                "Authorization": f"Bearer {self.config.openai_api_key.strip()}",
                                "Content-Type": "application/json",
                            },
                            json={
                                "model": self.config.openai_model,
                                "max_tokens": max_tokens,
                                "messages": [
                                    {
                                        "role": "user",
                                        "content": [
                                            {"type": "text", "text": f"{system_prompt}\n\n{prompt}".strip()},
                                            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                                        ],
                                    }
                                ],
                            },
                            timeout=35,
                        )
                        if resp.ok:
                            choices = resp.json().get("choices") or []
                            msg_obj = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
                            txt = str(msg_obj.get("content") or "").strip()
                            if txt:
                                return LLMResult(ok=True, provider="openai", model=self.config.openai_model, text=txt)
                    except Exception:
                        pass

            if prov == "ollama" and self._is_ollama_up():
                o_base = self._validate_http_base(self.config.ollama_url)
                if o_base:
                    try:
                        resp = requests.post(
                            f"{o_base}/api/generate",
                            json={
                                "model": self.config.ollama_model,
                                "prompt": f"{system_prompt}\n\n{prompt}".strip(),
                                "images": [b64],
                                "stream": False,
                            },
                            timeout=25,
                        )
                        if resp.ok:
                            txt = str(resp.json().get("response") or "").strip()
                            if txt:
                                return LLMResult(ok=True, provider="ollama", model=self.config.ollama_model, text=txt)
                    except Exception:
                        pass

        return LLMResult(ok=False, provider=selected, model="", error="No multimodal vision backend available.")

    def generate_stream(
        self,
        prompt: str,
        system_prompt: str = "",
        provider_override: str = "",
        temperature: float = 0.2,
        max_tokens: int = 1200,
        messages: list[dict[str, str]] | None = None,
        cancel_event: Any = None,
        route_tier: str = "normal",
    ) -> Iterator[str]:
        """Yield streamed text chunks from Groq, Claude, Gemini, OpenAI, or Ollama with full multi-turn support."""
        selected = (provider_override or self.config.provider or "auto").lower().strip()
        order = self._candidate_order(selected)
        if not order:
            self.connection_status = STATUS_DISCONNECTED
            return
        clean_msgs = [
            {"role": "assistant" if str(m.get("role", "user")).lower() == "assistant" else "user", "content": str(m.get("content", ""))}
            for m in (messages or [{"role": "user", "content": prompt}])
            if str(m.get("content", "")).strip()
        ] or [{"role": "user", "content": prompt}]

        t_req_start = time.perf_counter()
        first_token_ms = 0.0
        stream_status = 0
        stream_err = ""
        stream_error_kind = ""
        active_prov_used = order[0]
        active_model_used = (self.select_model_for_tier(active_prov_used, route_tier) or [""])[0]
        allow_fb = bool(getattr(self.config, "allow_provider_fallback", False))
        fb_statuses = self._failover_statuses()
        failover_from_val = ""
        failover_reason_val = ""
        stream_chain: list[str] = []
        self.connection_status = STATUS_CONNECTING

        for p_idx, prov in enumerate(order):
            active_prov_used = prov
            stream_chain.append(prov)
            used_fb_stream = bool(failover_from_val and p_idx > 0)
            if prov == "groq":
                g_key = (getattr(self.config, "groq_api_key", "") or "").strip()
                if not g_key or is_placeholder_secret(g_key):
                    stream_err = "GROQ_API_KEY is missing or still set to placeholder text in .env."
                    stream_error_kind = "auth"
                    break
                base = self._validate_http_base(getattr(self.config, "groq_base_url", "https://api.groq.com/openai/v1"))
                if not base:
                    stream_err = "Invalid Groq base URL scheme."
                    stream_error_kind = "provider_error"
                    break
                g_model = self.select_model_for_tier("groq", route_tier)[0]
                active_model_used = g_model
                for attempt in range(2):
                    yielded = False
                    saw_done = False
                    finish_reason = ""
                    reasoning_tokens = 0
                    stream_err = ""
                    stream_error_kind = ""
                    try:
                        msgs = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + clean_msgs
                        with self._post(
                            f"{base}/chat/completions",
                            headers={"Authorization": f"Bearer {g_key}", "Content-Type": "application/json"},
                            json={
                                "model": g_model,
                                "messages": msgs,
                                "temperature": temperature,
                                "max_tokens": max_tokens,
                                "stream": True,
                                "stream_options": {"include_usage": True},
                            },
                            stream=True,
                            timeout=self._request_timeout(),
                        ) as r:
                            status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                            stream_status = status
                            if status in {401, 403}:
                                info = classify_provider_error(status, getattr(r, "text", ""))
                                stream_err = f"Groq {info['label']} (HTTP {status}): {info['summary']}"
                                stream_error_kind = info["error_kind"]
                                break
                            if status == 404:
                                stream_err = self.verify_groq_model(g_model)["message"]
                                stream_error_kind = "model_unavailable"
                                break
                            if status in _RETRY_STATUS and attempt == 0:
                                time.sleep(_retry_delay_seconds(r, attempt))
                                continue
                            if r.ok:
                                try:
                                    r.encoding = "utf-8"
                                except Exception:
                                    pass
                                for raw in r.iter_lines(decode_unicode=True):
                                    if cancel_event is not None and cancel_event.is_set():
                                        self._record_request(
                                            provider="groq",
                                            model=g_model,
                                            requested_provider=selected,
                                            requested_model=g_model,
                                            stream=True,
                                            first_token_ms=first_token_ms,
                                            total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                            ok=False,
                                            status_code=status,
                                            error_kind="cancelled",
                                            finish_reason=finish_reason,
                                            saw_done=False,
                                            cancelled=True,
                                            reasoning_tokens=reasoning_tokens,
                                        )
                                        return
                                    data_str = _sse_data_payload(raw)
                                    if data_str is None:
                                        continue
                                    if data_str == "[DONE]":
                                        saw_done = True
                                        break
                                    try:
                                        ev = json.loads(data_str)
                                        if not isinstance(ev, dict):
                                            continue
                                        if ev.get("usage"):
                                            reasoning_tokens = max(reasoning_tokens, _extract_reasoning_tokens(ev.get("usage")))
                                        choices = ev.get("choices") or []
                                        if choices and isinstance(choices[0], dict):
                                            fr = choices[0].get("finish_reason")
                                            if fr:
                                                finish_reason = str(fr).strip().lower()
                                            delta = choices[0].get("delta")
                                            if isinstance(delta, dict):
                                                txt = str(delta.get("content") or "")
                                                if txt:
                                                    if first_token_ms == 0.0:
                                                        first_token_ms = (time.perf_counter() - t_req_start) * 1000.0
                                                        self.connection_status = STATUS_CONNECTED
                                                    yielded = True
                                                    yield txt
                                    except (ValueError, KeyError, IndexError):
                                        continue
                                if yielded:
                                    is_trunc = finish_reason in TRUNCATION_FINISH_REASONS
                                    stream_complete = saw_done or (finish_reason != "")
                                    self._record_request(
                                        provider="groq",
                                        model=g_model,
                                        requested_provider=selected,
                                        requested_model=g_model,
                                        stream=True,
                                        first_token_ms=first_token_ms,
                                        total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                        ok=True,
                                        status_code=status,
                                        error_kind=("" if stream_complete else "stream_ended_early"),
                                        finish_reason=finish_reason,
                                        saw_done=stream_complete,
                                        truncated=is_trunc,
                                        reasoning_tokens=reasoning_tokens,
                                    )
                                    return
                                stream_err = "Empty stream response from Groq."
                                stream_error_kind = "provider_error"
                            else:
                                info = classify_provider_error(status, getattr(r, "text", ""))
                                stream_err = f"Groq {info['label']} (HTTP {status}): {info['summary']}"
                                stream_error_kind = info["error_kind"]
                            break
                    except Exception as exc:
                        stream_err = sanitize_log_text(exc, 240)
                        stream_error_kind = classify_provider_error(0, stream_err)["error_kind"]
                        if yielded or attempt >= 1:
                            if yielded:
                                self._record_request(
                                    provider="groq",
                                    model=g_model,
                                    requested_provider=selected,
                                    requested_model=g_model,
                                    stream=True,
                                    first_token_ms=first_token_ms,
                                    total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                    ok=False,
                                    status_code=stream_status,
                                    error_kind=stream_error_kind or "network",
                                    error=stream_err,
                                    finish_reason=finish_reason,
                                    saw_done=False,
                                    truncated=True,
                                    reasoning_tokens=reasoning_tokens,
                                )
                                return
                            break
                        time.sleep(0.4)
                self._record_request(
                    provider="groq",
                    model=g_model,
                    requested_provider=selected,
                    requested_model=g_model,
                    stream=True,
                    first_token_ms=first_token_ms,
                    total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                    ok=False,
                    status_code=stream_status,
                    error_kind=stream_error_kind,
                    error=stream_err,
                    saw_done=False,
                    failover_used=False,
                    failover_chain=list(stream_chain),
                )
                if allow_fb and (p_idx + 1 < len(order)) and stream_status in fb_statuses:
                    failover_from_val = f"groq/{g_model}"
                    failover_reason_val = f"HTTP {stream_status} ({stream_error_kind or 'error'})"
                    continue
                return

            if prov == "claude" and self.config.anthropic_api_key.strip():
                claude_models = self.select_model_for_tier("claude", route_tier)
                for m_idx, c_model in enumerate(claude_models):
                    active_model_used = c_model
                    for attempt in range(2):
                        yielded = False
                        saw_done = False
                        finish_reason = ""
                        stream_err = ""
                        stream_error_kind = ""
                        try:
                            with self._post(
                                "https://api.anthropic.com/v1/messages",
                                headers={
                                    "x-api-key": self.config.anthropic_api_key.strip(),
                                    "anthropic-version": "2023-06-01",
                                    "content-type": "application/json",
                                },
                                json={
                                    "model": c_model,
                                    "max_tokens": max_tokens,
                                    "temperature": temperature,
                                    "stream": True,
                                    "system": system_prompt,
                                    "messages": clean_msgs,
                                },
                                stream=True,
                                timeout=self._request_timeout(),
                            ) as r:
                                status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                                stream_status = status
                                if status == 404 and m_idx + 1 < len(claude_models):
                                    break
                                if status in _RETRY_STATUS and attempt == 0:
                                    time.sleep(_retry_delay_seconds(r, attempt))
                                    continue
                                if r.ok:
                                    try:
                                        r.encoding = "utf-8"
                                    except Exception:
                                        pass
                                    for raw in r.iter_lines(decode_unicode=True):
                                        if cancel_event is not None and cancel_event.is_set():
                                            self._record_request(
                                                provider="claude",
                                                model=c_model,
                                                requested_provider=selected,
                                                requested_model=claude_models[0],
                                                stream=True,
                                                first_token_ms=first_token_ms,
                                                total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                                ok=False,
                                                status_code=status,
                                                error_kind="cancelled",
                                                finish_reason=finish_reason,
                                                saw_done=False,
                                                cancelled=True,
                                            )
                                            return
                                        data_str = _sse_data_payload(raw)
                                        if not data_str:
                                            continue
                                        try:
                                            ev = json.loads(data_str)
                                            if not isinstance(ev, dict):
                                                continue
                                            ev_type = ev.get("type")
                                            if ev_type == "content_block_delta":
                                                txt = str((ev.get("delta") or {}).get("text") or "")
                                                if txt:
                                                    if first_token_ms == 0.0:
                                                        first_token_ms = (time.perf_counter() - t_req_start) * 1000.0
                                                        self.connection_status = STATUS_CONNECTED
                                                    yielded = True
                                                    yield txt
                                            elif ev_type == "message_delta":
                                                sr = (ev.get("delta") or {}).get("stop_reason")
                                                if sr:
                                                    finish_reason = str(sr).strip().lower()
                                            elif ev_type == "message_stop":
                                                saw_done = True
                                        except ValueError:
                                            continue
                                    if yielded:
                                        is_trunc = finish_reason in TRUNCATION_FINISH_REASONS
                                        stream_complete = saw_done or (finish_reason != "")
                                        self._record_request(
                                            provider="claude",
                                            model=c_model,
                                            requested_provider=selected,
                                            requested_model=claude_models[0],
                                            stream=True,
                                            first_token_ms=first_token_ms,
                                            total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                            ok=True,
                                            status_code=status,
                                            error_kind=("" if stream_complete else "stream_ended_early"),
                                            finish_reason=finish_reason,
                                            saw_done=stream_complete,
                                            truncated=is_trunc,
                                        )
                                        return
                                    stream_err = "Empty stream response from Claude."
                                    stream_error_kind = "provider_error"
                                else:
                                    info = classify_provider_error(status, getattr(r, "text", ""))
                                    stream_err = f"Claude {info['label']} (HTTP {status}): {info['summary']}"
                                    stream_error_kind = info["error_kind"]
                                break
                        except Exception as exc:
                            stream_err = sanitize_log_text(exc, 240)
                            stream_error_kind = classify_provider_error(0, stream_err)["error_kind"]
                            if yielded or attempt >= 1:
                                if yielded:
                                    self._record_request(
                                        provider="claude",
                                        model=c_model,
                                        requested_provider=selected,
                                        requested_model=claude_models[0],
                                        stream=True,
                                        first_token_ms=first_token_ms,
                                        total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                        ok=False,
                                        status_code=stream_status,
                                        error_kind=stream_error_kind or "network",
                                        error=stream_err,
                                        finish_reason=finish_reason,
                                        saw_done=False,
                                        truncated=True,
                                    )
                                    return
                                break
                            time.sleep(0.5)
                self._record_request(
                    provider="claude",
                    model=active_model_used,
                    requested_provider=selected,
                    requested_model=claude_models[0],
                    stream=True,
                    first_token_ms=first_token_ms,
                    total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                    ok=False,
                    status_code=stream_status,
                    error_kind=stream_error_kind or "provider_error",
                    error=stream_err or "Claude stream failed.",
                    saw_done=False,
                )
                return

            if prov == "gemini" and self.config.gemini_api_key.strip():
                g_key = self.config.gemini_api_key.strip()
                gem_payload = self._build_gemini_rest_payload(
                    prompt, system_prompt, temperature, max_tokens, messages=clean_msgs
                )
                models_to_try = self.select_model_for_tier("gemini", route_tier)
                for idx, candidate_model in enumerate(models_to_try):
                    active_model_used = candidate_model
                    for attempt in range(2):
                        yielded = False
                        saw_done = False
                        finish_reason = ""
                        stream_err = ""
                        stream_error_kind = ""
                        try:
                            url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:streamGenerateContent?alt=sse"
                            with self._post(
                                url,
                                headers={"x-goog-api-key": g_key, "Content-Type": "application/json"},
                                json=gem_payload,
                                stream=True,
                                timeout=self._request_timeout(),
                            ) as r:
                                status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                                stream_status = status
                                if status == 404 and idx + 1 < len(models_to_try):
                                    break
                                if status in _RETRY_STATUS and attempt == 0:
                                    time.sleep(_retry_delay_seconds(r, attempt))
                                    continue
                                if r.ok:
                                    try:
                                        r.encoding = "utf-8"
                                    except Exception:
                                        pass
                                    for raw in r.iter_lines(decode_unicode=True):
                                        if cancel_event is not None and cancel_event.is_set():
                                            self._record_request(
                                                provider="gemini",
                                                model=candidate_model,
                                                requested_provider=selected,
                                                requested_model=models_to_try[0],
                                                stream=True,
                                                first_token_ms=first_token_ms,
                                                total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                                ok=False,
                                                status_code=status,
                                                error_kind="cancelled",
                                                finish_reason=finish_reason,
                                                saw_done=False,
                                                cancelled=True,
                                            )
                                            return
                                        data_str = _sse_data_payload(raw)
                                        if not data_str or data_str == "[DONE]":
                                            if data_str == "[DONE]":
                                                saw_done = True
                                            continue
                                        try:
                                            ev = json.loads(data_str)
                                            cands = ev.get("candidates") or []
                                            if cands and isinstance(cands[0], dict):
                                                fr = cands[0].get("finishReason")
                                                if fr:
                                                    finish_reason = str(fr).strip().lower()
                                                    saw_done = True
                                                parts = (cands[0].get("content") or {}).get("parts") or []
                                                txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
                                                if txt:
                                                    if first_token_ms == 0.0:
                                                        first_token_ms = (time.perf_counter() - t_req_start) * 1000.0
                                                        self.connection_status = STATUS_CONNECTED
                                                    yielded = True
                                                    yield txt
                                        except ValueError:
                                            continue
                                    if yielded:
                                        is_trunc = finish_reason in TRUNCATION_FINISH_REASONS
                                        stream_complete = saw_done or (finish_reason != "")
                                        self._record_request(
                                            provider="gemini",
                                            model=candidate_model,
                                            requested_provider=selected,
                                            requested_model=models_to_try[0],
                                            stream=True,
                                            first_token_ms=first_token_ms,
                                            total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                            ok=True,
                                            status_code=status,
                                            error_kind=("" if stream_complete else "stream_ended_early"),
                                            finish_reason=finish_reason,
                                            saw_done=stream_complete,
                                            truncated=is_trunc,
                                        )
                                        return
                                    stream_err = "Empty stream response from Gemini."
                                    stream_error_kind = "provider_error"
                                else:
                                    info = classify_provider_error(status, getattr(r, "text", ""))
                                    stream_err = f"Gemini {info['label']} (HTTP {status}): {info['summary']}"
                                    stream_error_kind = info["error_kind"]
                                break
                        except Exception as exc:
                            stream_err = sanitize_log_text(exc, 240)
                            stream_error_kind = classify_provider_error(0, stream_err)["error_kind"]
                            if yielded or attempt >= 1:
                                if yielded:
                                    self._record_request(
                                        provider="gemini",
                                        model=candidate_model,
                                        requested_provider=selected,
                                        requested_model=models_to_try[0],
                                        stream=True,
                                        first_token_ms=first_token_ms,
                                        total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                        ok=False,
                                        status_code=stream_status,
                                        error_kind=stream_error_kind or "network",
                                        error=stream_err,
                                        finish_reason=finish_reason,
                                        saw_done=False,
                                        truncated=True,
                                    )
                                    return
                                break
                            time.sleep(0.5)
                self._record_request(
                    provider="gemini",
                    model=active_model_used,
                    requested_provider=selected,
                    requested_model=models_to_try[0],
                    stream=True,
                    first_token_ms=first_token_ms,
                    total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                    ok=False,
                    status_code=stream_status,
                    error_kind=stream_error_kind or "provider_error",
                    error=stream_err or "Gemini stream failed.",
                    saw_done=False,
                )
                return

            if prov == "openai" and self.config.openai_api_key.strip():
                base = self._validate_http_base(self.config.openai_base_url)
                if base:
                    is_official_openai = "api.openai.com" in base.lower()
                    openai_models = self.select_model_for_tier("openai", route_tier)
                    for o_idx, o_model in enumerate(openai_models):
                        active_model_used = o_model
                        for attempt in range(2):
                            yielded = False
                            saw_done = False
                            finish_reason = ""
                            reasoning_tokens = 0
                            stream_err = ""
                            stream_error_kind = ""
                            try:
                                msgs = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + clean_msgs
                                payload: dict[str, Any] = {
                                    "model": o_model,
                                    "messages": msgs,
                                    "temperature": temperature,
                                    "max_tokens": max_tokens,
                                    "stream": True,
                                }
                                if is_official_openai:
                                    payload["stream_options"] = {"include_usage": True}
                                with self._post(
                                    f"{base}/chat/completions",
                                    headers={"Authorization": f"Bearer {self.config.openai_api_key.strip()}", "Content-Type": "application/json"},
                                    json=payload,
                                    stream=True,
                                    timeout=self._request_timeout(),
                                ) as r:
                                    status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                                    stream_status = status
                                    if status == 404 and o_idx + 1 < len(openai_models):
                                        break
                                    if status in _RETRY_STATUS and attempt == 0:
                                        time.sleep(_retry_delay_seconds(r, attempt))
                                        continue
                                    if r.ok:
                                        try:
                                            r.encoding = "utf-8"
                                        except Exception:
                                            pass
                                        for raw in r.iter_lines(decode_unicode=True):
                                            if cancel_event is not None and cancel_event.is_set():
                                                self._record_request(
                                                    provider="openai",
                                                    model=o_model,
                                                    requested_provider=selected,
                                                    requested_model=openai_models[0],
                                                    stream=True,
                                                    first_token_ms=first_token_ms,
                                                    total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                                    ok=False,
                                                    status_code=status,
                                                    error_kind="cancelled",
                                                    finish_reason=finish_reason,
                                                    saw_done=False,
                                                    cancelled=True,
                                                    reasoning_tokens=reasoning_tokens,
                                                )
                                                return
                                            data_str = _sse_data_payload(raw)
                                            if data_str is None:
                                                continue
                                            if data_str == "[DONE]":
                                                saw_done = True
                                                break
                                            try:
                                                ev = json.loads(data_str)
                                                if not isinstance(ev, dict):
                                                    continue
                                                if ev.get("usage"):
                                                    reasoning_tokens = max(reasoning_tokens, _extract_reasoning_tokens(ev.get("usage")))
                                                choices = ev.get("choices") or []
                                                if choices and isinstance(choices[0], dict):
                                                    fr = choices[0].get("finish_reason")
                                                    if fr:
                                                        finish_reason = str(fr).strip().lower()
                                                    delta = choices[0].get("delta")
                                                    if isinstance(delta, dict):
                                                        txt = str(delta.get("content") or "")
                                                        if txt:
                                                            if first_token_ms == 0.0:
                                                                first_token_ms = (time.perf_counter() - t_req_start) * 1000.0
                                                                self.connection_status = STATUS_CONNECTED
                                                            yielded = True
                                                            yield txt
                                            except (ValueError, KeyError, IndexError):
                                                continue
                                        if yielded:
                                            is_trunc = finish_reason in TRUNCATION_FINISH_REASONS
                                            stream_complete = saw_done or (finish_reason != "")
                                            self._record_request(
                                                provider="openai",
                                                model=o_model,
                                                requested_provider=selected,
                                                requested_model=openai_models[0],
                                                stream=True,
                                                first_token_ms=first_token_ms,
                                                total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                                ok=True,
                                                status_code=status,
                                                error_kind=("" if stream_complete else "stream_ended_early"),
                                                finish_reason=finish_reason,
                                                saw_done=stream_complete,
                                                truncated=is_trunc,
                                                reasoning_tokens=reasoning_tokens,
                                            )
                                            return
                                        stream_err = "Empty stream response from OpenAI."
                                        stream_error_kind = "provider_error"
                                    else:
                                        info = classify_provider_error(status, getattr(r, "text", ""))
                                        stream_err = f"OpenAI {info['label']} (HTTP {status}): {info['summary']}"
                                        stream_error_kind = info["error_kind"]
                                    break
                            except Exception as exc:
                                stream_err = sanitize_log_text(exc, 240)
                                stream_error_kind = classify_provider_error(0, stream_err)["error_kind"]
                                if yielded or attempt >= 1:
                                    if yielded:
                                        self._record_request(
                                            provider="openai",
                                            model=o_model,
                                            requested_provider=selected,
                                            requested_model=openai_models[0],
                                            stream=True,
                                            first_token_ms=first_token_ms,
                                            total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                            ok=False,
                                            status_code=stream_status,
                                            error_kind=stream_error_kind or "network",
                                            error=stream_err,
                                            finish_reason=finish_reason,
                                            saw_done=False,
                                            truncated=True,
                                            reasoning_tokens=reasoning_tokens,
                                        )
                                        return
                                    break
                                time.sleep(0.5)
                    self._record_request(
                        provider="openai",
                        model=active_model_used,
                        requested_provider=selected,
                        requested_model=openai_models[0],
                        stream=True,
                        first_token_ms=first_token_ms,
                        total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                        ok=False,
                        status_code=stream_status,
                        error_kind=stream_error_kind or "provider_error",
                        error=stream_err or "OpenAI stream failed.",
                        saw_done=False,
                    )
                    return

            if prov == "ollama" and self._is_ollama_up():
                o_base = self._validate_http_base(self.config.ollama_url)
                if o_base:
                    yielded = False
                    saw_done = False
                    finish_reason = ""
                    try:
                        body_prompt = "\n".join(
                            f"{m['role'].title()}: {m['content']}" for m in clean_msgs
                        ) if messages else prompt
                        with self._post(
                            f"{o_base}/api/generate",
                            json={
                                "model": self.config.ollama_model,
                                "prompt": f"{system_prompt}\n\n{body_prompt}".strip() if system_prompt else body_prompt,
                                "stream": True,
                                "options": {"temperature": temperature, "num_predict": max_tokens},
                            },
                            stream=True,
                            timeout=self._request_timeout(),
                        ) as r:
                            stream_status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                            if r.ok:
                                for raw in r.iter_lines(decode_unicode=True):
                                    if cancel_event is not None and cancel_event.is_set():
                                        self._record_request(
                                            provider="ollama",
                                            model=self.config.ollama_model,
                                            requested_provider=selected,
                                            requested_model=self.config.ollama_model,
                                            stream=True,
                                            first_token_ms=first_token_ms,
                                            total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                            ok=False,
                                            status_code=stream_status,
                                            error_kind="cancelled",
                                            finish_reason=finish_reason,
                                            saw_done=False,
                                            cancelled=True,
                                        )
                                        return
                                    if raw:
                                        try:
                                            obj = json.loads(raw)
                                            if not isinstance(obj, dict):
                                                continue
                                            txt = str(obj.get("response") or "")
                                            if txt:
                                                if first_token_ms == 0.0:
                                                    first_token_ms = (time.perf_counter() - t_req_start) * 1000.0
                                                    self.connection_status = STATUS_CONNECTED
                                                yielded = True
                                                yield txt
                                            if obj.get("done"):
                                                saw_done = True
                                                if obj.get("done_reason"):
                                                    finish_reason = str(obj.get("done_reason")).strip().lower()
                                        except ValueError:
                                            continue
                                if yielded:
                                    is_trunc = finish_reason in TRUNCATION_FINISH_REASONS
                                    self._record_request(
                                        provider="ollama",
                                        model=self.config.ollama_model,
                                        requested_provider=selected,
                                        requested_model=self.config.ollama_model,
                                        stream=True,
                                        first_token_ms=first_token_ms,
                                        total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                        ok=True,
                                        status_code=stream_status,
                                        error_kind=("" if saw_done else "stream_ended_early"),
                                        finish_reason=finish_reason,
                                        saw_done=saw_done,
                                        truncated=is_trunc,
                                    )
                                    return
                    except Exception as exc:
                        stream_err = sanitize_log_text(exc, 240)
                        stream_error_kind = classify_provider_error(0, stream_err)["error_kind"]
                        if yielded:
                            self._record_request(
                                provider="ollama",
                                model=self.config.ollama_model,
                                requested_provider=selected,
                                requested_model=self.config.ollama_model,
                                stream=True,
                                first_token_ms=first_token_ms,
                                total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                                ok=False,
                                status_code=stream_status,
                                error_kind=stream_error_kind or "network",
                                error=stream_err,
                                finish_reason=finish_reason,
                                saw_done=False,
                                truncated=True,
                            )
                            return
                self._record_request(
                    provider="ollama",
                    model=self.config.ollama_model,
                    requested_provider=selected,
                    requested_model=self.config.ollama_model,
                    stream=True,
                    first_token_ms=first_token_ms,
                    total_ms=(time.perf_counter() - t_req_start) * 1000.0,
                    ok=False,
                    status_code=stream_status,
                    error_kind=stream_error_kind or "provider_error",
                    error=stream_err or "Ollama stream failed.",
                    saw_done=False,
                )
                return

        if active_prov_used == "transformers":
            res = self.generate(
                prompt,
                system_prompt=system_prompt,
                provider_override=provider_override,
                temperature=temperature,
                max_tokens=max_tokens,
                messages=clean_msgs if messages else None,
            )
            if res.ok and res.text:
                yield res.text


def extract_json_object(raw: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object from an LLM response string."""
    if not raw or not isinstance(raw, str):
        return None
    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(raw):
        start = raw.find("{", idx)
        if start < 0:
            return None
        try:
            obj, _ = decoder.raw_decode(raw, start)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        idx = start + 1
    return None
