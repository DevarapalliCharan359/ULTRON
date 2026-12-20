"""Unified Multi-LLM Router for Claude, Gemini, OpenAI-compatible, Ollama, and HuggingFace Transformers."""

from __future__ import annotations

import base64
import json
import socket
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import requests

from ultron.config import AIConfig, DEFAULT_MODEL_TIERS, is_placeholder_secret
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


_RETRY_STATUS = {408, 429, 500, 502, 503, 529}
_ORIG_REQUESTS_POST = requests.post
_ORIG_REQUESTS_GET = requests.get


def _retry_delay_seconds(resp: Any, attempt: int) -> float:
    """Compute bounded retry backoff honoring Retry-After headers when present."""
    try:
        ra = str(getattr(resp, "headers", {}).get("Retry-After") or "").strip()
        if ra.isdigit():
            return min(8.0, max(0.2, float(ra)))
    except Exception:
        pass
    return min(4.0, 0.8 * (2**attempt))


class LLMRouter:
    """Routes chat, structured planning, and summarization across multiple LLM backends."""

    def __init__(self, config: AIConfig) -> None:
        self.config = config
        self.transformers = TransformersEngine(config)
        self._ollama_cache_ts: float = 0.0
        self._ollama_cache_up: bool = False
        self._http_session = requests.Session()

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
        """Return ordered [primary_model, fallback_model] list honoring centralized config overrides."""
        prov = (provider or "").lower().strip()
        raw_tier = (route_tier or "normal").lower().strip()
        tier_key = "smart" if raw_tier == "normal" else raw_tier
        overrides = (getattr(self.config, "model_profiles", None) or {}).get(prov, {})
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

    def generate(
        self,
        prompt: str,
        system_prompt: str = "",
        provider_override: str = "",
        temperature: float = 0.2,
        max_tokens: int = 1200,
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
    ) -> LLMResult:
        """Generate text from the requested or auto-cascaded LLM provider."""
        selected = (provider_override or self.config.provider or "auto").lower().strip()
        if selected == "offline":
            return LLMResult(ok=False, provider="offline", model="", error="AI provider is set to offline.")

        # In 'auto' mode, never auto-download/load heavy local Transformers weights unprompted
        if selected == "auto":
            order = ["groq", "claude", "gemini", "openai", "ollama"]
        else:
            order = [selected]

        errors: list[str] = []
        for prov in order:
            res = self._call_single(
                prov,
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                allow_unconfigured_skip=(selected == "auto"),
                messages=messages,
                route_tier=route_tier,
            )
            if res.ok:
                return res
            if res.error:
                errors.append(f"{prov}: {res.error}")

        return LLMResult(
            ok=False,
            provider=selected,
            model="",
            error=" | ".join(errors) if errors else "No LLM backend available.",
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
            return self._call_groq(prompt, system_prompt, temperature, max_tokens, messages=messages, route_tier=route_tier)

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
            return self._call_openai(prompt, system_prompt, temperature, max_tokens, messages=messages, route_tier=route_tier)

        if provider == "ollama":
            return self._call_ollama(prompt, system_prompt, temperature, messages=messages)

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
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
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
        msg_list = [{"role": "system", "content": system_prompt}] if system_prompt else []
        msg_list.extend(messages or [{"role": "user", "content": prompt}])
        last_err = ""
        for attempt in range(2):
            try:
                resp = self._post(
                    url,
                    headers={"Authorization": f"Bearer {g_key}", "Content-Type": "application/json"},
                    json={
                        "model": g_model,
                        "messages": msg_list,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    },
                    timeout=30,
                )
                status = int(getattr(resp, "status_code", 200 if getattr(resp, "ok", False) else 0) or 0)
                if status == 401:
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error="Invalid GROQ_API_KEY (HTTP 401 Unauthorized).")
                if status == 404:
                    check = self.verify_groq_model(g_model)
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error=check["message"])
                if status in _RETRY_STATUS and attempt == 0:
                    time.sleep(_retry_delay_seconds(resp, attempt))
                    continue
                if status == 429:
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error="Groq free-tier rate limit reached (HTTP 429). Please wait a moment and retry.")
                if not resp.ok:
                    return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error=f"HTTP {status}: {resp.text[:300]}")
                data = resp.json()
                choices = data.get("choices") or []
                msg_obj = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
                txt = str(msg_obj.get("content") or "").strip()
                return LLMResult(
                    ok=bool(txt),
                    provider="groq",
                    model=g_model,
                    requested_model=g_model,
                    text=txt,
                    error="" if txt else "Empty response content from Groq.",
                )
            except Exception as exc:
                last_err = str(exc)
                if attempt == 0:
                    time.sleep(0.4)
                    continue
        return LLMResult(ok=False, provider="groq", model=g_model, requested_model=g_model, error=last_err)

    def _call_claude(
        self,
        prompt: str,
        system_prompt: str,
        temperature: float,
        max_tokens: int,
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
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
                resp = self._post(url, headers=headers, json=payload, timeout=30)
                if not resp.ok:
                    last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
                    if has_fallback and resp.status_code == 404:
                        continue
                    return LLMResult(ok=False, provider="claude", model=c_model, requested_model=req_model, error=last_err)
                data = resp.json()
                blocks = data.get("content", [])
                text = "\n".join(
                    b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
                ).strip()
                fb_from = req_model if c_model != req_model else ""
                return LLMResult(
                    ok=bool(text),
                    provider="claude",
                    model=c_model,
                    requested_model=req_model,
                    fallback_from=fb_from,
                    text=text,
                    error="" if text else "Empty response content from Claude.",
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
                    timeout=30,
                )
                if not resp.ok:
                    last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
                    if has_fallback and resp.status_code == 404:
                        continue
                    return LLMResult(ok=False, provider="gemini", model=candidate_model, requested_model=req_model, error=last_err)
                data = resp.json()
                candidates = data.get("candidates", [])
                if candidates:
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                    txt = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
                    return LLMResult(
                        ok=bool(txt),
                        provider="gemini",
                        model=candidate_model,
                        requested_model=req_model,
                        fallback_from=fb_from,
                        text=txt,
                        error="" if txt else "Empty response text from Gemini.",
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
        messages: list[dict[str, str]] | None = None,
        route_tier: str = "normal",
    ) -> LLMResult:
        base = self._validate_http_base(self.config.openai_base_url)
        if not base:
            return LLMResult(ok=False, provider="openai", model=self.config.openai_model, error="Invalid OpenAI base URL scheme (requires http:// or https://).")
        url = f"{base}/chat/completions"
        msg_list = [{"role": "system", "content": system_prompt}] if system_prompt else []
        msg_list.extend(messages or [{"role": "user", "content": prompt}])
        models_to_try = self.select_model_for_tier("openai", route_tier)
        req_model = models_to_try[0] if models_to_try else self.config.openai_model
        last_err = ""
        for idx, o_model in enumerate(models_to_try):
            has_fallback = idx + 1 < len(models_to_try)
            try:
                resp = self._post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self.config.openai_api_key.strip()}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": o_model,
                        "messages": msg_list,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    },
                    timeout=30,
                )
                if not resp.ok:
                    last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
                    if has_fallback and resp.status_code == 404:
                        continue
                    return LLMResult(ok=False, provider="openai", model=o_model, requested_model=req_model, error=last_err)
                data = resp.json()
                choices = data.get("choices") or []
                msg_obj = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
                txt = str(msg_obj.get("content") or "").strip()
                fb_from = req_model if o_model != req_model else ""
                return LLMResult(
                    ok=bool(txt),
                    provider="openai",
                    model=o_model,
                    requested_model=req_model,
                    fallback_from=fb_from,
                    text=txt,
                    error="" if txt else "Empty response content from OpenAI.",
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
                    "options": {"temperature": temperature},
                },
                timeout=8,
            )
            if resp.ok:
                txt = str(resp.json().get("response") or "").strip()
                return LLMResult(
                    ok=bool(txt),
                    provider="ollama",
                    model=self.config.ollama_model,
                    text=txt,
                    error="" if txt else "Empty response text from Ollama.",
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
        order = ["groq", "claude", "gemini", "openai", "ollama"] if selected == "auto" else [selected]
        clean_msgs = [
            {"role": "assistant" if str(m.get("role", "user")).lower() == "assistant" else "user", "content": str(m.get("content", ""))}
            for m in (messages or [{"role": "user", "content": prompt}])
            if str(m.get("content", "")).strip()
        ] or [{"role": "user", "content": prompt}]

        for prov in order:
            if prov == "groq":
                g_key = (getattr(self.config, "groq_api_key", "") or "").strip()
                if g_key and not is_placeholder_secret(g_key):
                    base = self._validate_http_base(getattr(self.config, "groq_base_url", "https://api.groq.com/openai/v1"))
                    if base:
                        g_model = self.select_model_for_tier("groq", route_tier)[0]
                        for attempt in range(2):
                            yielded = False
                            try:
                                msgs = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + clean_msgs
                                with self._post(
                                    f"{base}/chat/completions",
                                    headers={"Authorization": f"Bearer {g_key}", "Content-Type": "application/json"},
                                    json={"model": g_model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens, "stream": True},
                                    stream=True,
                                    timeout=30,
                                ) as r:
                                    status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                                    if status in {401, 404}:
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
                                                return
                                            if raw and raw.startswith("data: ") and raw != "data: [DONE]":
                                                try:
                                                    ev = json.loads(raw[6:])
                                                    if not isinstance(ev, dict):
                                                        continue
                                                    choices = ev.get("choices") or []
                                                    if choices and isinstance(choices[0], dict):
                                                        delta = choices[0].get("delta")
                                                        if isinstance(delta, dict):
                                                            txt = str(delta.get("content") or "")
                                                            if txt:
                                                                yielded = True
                                                                yield txt
                                                except (ValueError, KeyError, IndexError):
                                                    continue
                                        if yielded:
                                            return
                                    break
                            except Exception:
                                if yielded or attempt >= 1:
                                    break
                                time.sleep(0.4)

            if prov == "claude" and self.config.anthropic_api_key.strip():
                claude_models = self.select_model_for_tier("claude", route_tier)
                for m_idx, c_model in enumerate(claude_models):
                    for attempt in range(2):
                        yielded = False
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
                                timeout=30,
                            ) as r:
                                status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                                if status == 404 and m_idx + 1 < len(claude_models):
                                    break
                                if status in _RETRY_STATUS and attempt == 0:
                                    time.sleep(_retry_delay_seconds(r, attempt))
                                    continue
                                if r.ok:
                                    for raw in r.iter_lines(decode_unicode=True):
                                        if cancel_event is not None and cancel_event.is_set():
                                            return
                                        if raw and raw.startswith("data: "):
                                            try:
                                                ev = json.loads(raw[6:])
                                                if ev.get("type") == "content_block_delta":
                                                    txt = str((ev.get("delta") or {}).get("text") or "")
                                                    if txt:
                                                        yielded = True
                                                        yield txt
                                            except ValueError:
                                                continue
                                    if yielded:
                                        return
                                break
                        except Exception:
                            if yielded or attempt >= 1:
                                break
                            time.sleep(0.5)

            if prov == "gemini" and self.config.gemini_api_key.strip():
                g_key = self.config.gemini_api_key.strip()
                gem_payload = self._build_gemini_rest_payload(
                    prompt, system_prompt, temperature, max_tokens, messages=clean_msgs
                )
                models_to_try = self.select_model_for_tier("gemini", route_tier)
                for idx, candidate_model in enumerate(models_to_try):
                    for attempt in range(2):
                        yielded = False
                        try:
                            url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:streamGenerateContent?alt=sse"
                            with self._post(
                                url,
                                headers={"x-goog-api-key": g_key, "Content-Type": "application/json"},
                                json=gem_payload,
                                stream=True,
                                timeout=30,
                            ) as r:
                                status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
                                if status == 404 and idx + 1 < len(models_to_try):
                                    break
                                if status in _RETRY_STATUS and attempt == 0:
                                    time.sleep(_retry_delay_seconds(r, attempt))
                                    continue
                                if r.ok:
                                    for raw in r.iter_lines(decode_unicode=True):
                                        if cancel_event is not None and cancel_event.is_set():
                                            return
                                        if raw and raw.startswith("data: "):
                                            try:
                                                ev = json.loads(raw[6:])
                                                cands = ev.get("candidates") or []
                                                if cands and isinstance(cands[0], dict):
                                                    parts = (cands[0].get("content") or {}).get("parts") or []
                                                    txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
                                                    if txt:
                                                        yielded = True
                                                        yield txt
                                            except ValueError:
                                                continue
                                    if yielded:
                                        return
                                break
                        except Exception:
                            if yielded or attempt >= 1:
                                break
                            time.sleep(0.5)

            if prov == "openai" and self.config.openai_api_key.strip():
                base = self._validate_http_base(self.config.openai_base_url)
                if base:
                    openai_models = self.select_model_for_tier("openai", route_tier)
                    for o_idx, o_model in enumerate(openai_models):
                        for attempt in range(2):
                            yielded = False
                            try:
                                msgs = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + clean_msgs
                                with self._post(
                                    f"{base}/chat/completions",
                                    headers={"Authorization": f"Bearer {self.config.openai_api_key.strip()}", "Content-Type": "application/json"},
                                    json={"model": o_model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens, "stream": True},
                                    stream=True,
                                    timeout=30,
                                ) as r:
                                    status = int(getattr(r, "status_code", 200 if getattr(r, "ok", False) else 0) or 0)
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
                                                return
                                            if raw and raw.startswith("data: ") and raw != "data: [DONE]":
                                                try:
                                                    ev = json.loads(raw[6:])
                                                    if not isinstance(ev, dict):
                                                        continue
                                                    choices = ev.get("choices") or []
                                                    if choices and isinstance(choices[0], dict):
                                                        delta = choices[0].get("delta")
                                                        if isinstance(delta, dict):
                                                            txt = str(delta.get("content") or "")
                                                            if txt:
                                                                yielded = True
                                                                yield txt
                                                except (ValueError, KeyError, IndexError):
                                                    continue
                                        if yielded:
                                            return
                                    break
                            except Exception:
                                if yielded or attempt >= 1:
                                    break
                                time.sleep(0.5)

            if prov == "ollama" and self._is_ollama_up():
                o_base = self._validate_http_base(self.config.ollama_url)
                if o_base:
                    try:
                        yielded = False
                        body_prompt = "\n".join(
                            f"{m['role'].title()}: {m['content']}" for m in clean_msgs
                        ) if messages else prompt
                        with self._post(
                            f"{o_base}/api/generate",
                            json={
                                "model": self.config.ollama_model,
                                "prompt": f"{system_prompt}\n\n{body_prompt}".strip() if system_prompt else body_prompt,
                                "stream": True,
                                "options": {"temperature": temperature},
                            },
                            stream=True,
                            timeout=25,
                        ) as r:
                            if r.ok:
                                for raw in r.iter_lines(decode_unicode=True):
                                    if cancel_event is not None and cancel_event.is_set():
                                        return
                                    if raw:
                                        try:
                                            obj = json.loads(raw)
                                            if not isinstance(obj, dict):
                                                continue
                                            txt = str(obj.get("response") or "")
                                            if txt:
                                                yielded = True
                                                yield txt
                                        except ValueError:
                                            continue
                                if yielded:
                                    return
                    except Exception:
                        pass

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
