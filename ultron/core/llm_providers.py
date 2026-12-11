"""Unified Multi-LLM Router for Claude, Gemini, OpenAI-compatible, Ollama, and HuggingFace Transformers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import requests

from ultron.config import AIConfig
from ultron.core.transformers_engine import TransformersEngine, is_transformers_available


@dataclass
class LLMResult:
    """Standardized response from an LLM provider."""

    ok: bool
    provider: str
    model: str
    text: str = ""
    error: str = ""


class LLMRouter:
    """Routes chat, structured planning, and summarization across multiple LLM backends."""

    def __init__(self, config: AIConfig) -> None:
        self.config = config
        self.transformers = TransformersEngine(config)

    def available_providers(self) -> list[dict[str, Any]]:
        """Report readiness of every configured or local LLM backend."""
        ollama_up = self._is_ollama_up()
        tf_status = self.transformers.status()
        return [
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

    def generate(
        self,
        prompt: str,
        system_prompt: str = "",
        provider_override: str = "",
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> LLMResult:
        """Generate text from the requested or auto-cascaded LLM provider."""
        selected = (provider_override or self.config.provider or "auto").lower().strip()
        if selected == "offline":
            return LLMResult(ok=False, provider="offline", model="", error="AI provider is set to offline.")

        if selected == "auto":
            order = ["claude", "gemini", "openai", "ollama", "transformers"]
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
    ) -> LLMResult:
        if provider == "claude":
            if not self.config.anthropic_api_key.strip():
                return LLMResult(ok=False, provider="claude", model=self.config.claude_model, error="" if allow_unconfigured_skip else "Anthropic API key not configured.")
            return self._call_claude(prompt, system_prompt, temperature, max_tokens)

        if provider == "gemini":
            if not self.config.gemini_api_key.strip():
                return LLMResult(ok=False, provider="gemini", model=self.config.gemini_model, error="" if allow_unconfigured_skip else "Gemini API key not configured.")
            return self._call_gemini(prompt, system_prompt, temperature, max_tokens)

        if provider == "openai":
            if not self.config.openai_api_key.strip():
                return LLMResult(ok=False, provider="openai", model=self.config.openai_model, error="" if allow_unconfigured_skip else "OpenAI API key not configured.")
            return self._call_openai(prompt, system_prompt, temperature, max_tokens)

        if provider == "ollama":
            return self._call_ollama(prompt, system_prompt, temperature)

        if provider == "transformers":
            if not is_transformers_available():
                return LLMResult(
                    ok=False,
                    provider="transformers",
                    model=self.config.transformers_model,
                    error="" if allow_unconfigured_skip else "HuggingFace `transformers` is not installed.",
                )
            try:
                txt = self.transformers.generate(
                    prompt, system_prompt=system_prompt, max_new_tokens=min(max_tokens, 512)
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

    def _call_claude(
        self, prompt: str, system_prompt: str, temperature: float, max_tokens: int
    ) -> LLMResult:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self.config.anthropic_api_key.strip(),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.config.claude_model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_prompt:
            payload["system"] = system_prompt
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=30)
            if not resp.ok:
                return LLMResult(
                    ok=False,
                    provider="claude",
                    model=self.config.claude_model,
                    error=f"HTTP {resp.status_code}: {resp.text[:300]}",
                )
            data = resp.json()
            blocks = data.get("content", [])
            text = "\n".join(
                b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
            ).strip()
            return LLMResult(ok=bool(text), provider="claude", model=self.config.claude_model, text=text)
        except Exception as exc:
            return LLMResult(ok=False, provider="claude", model=self.config.claude_model, error=str(exc))

    def _call_gemini(
        self, prompt: str, system_prompt: str, temperature: float, max_tokens: int
    ) -> LLMResult:
        api_key = self.config.gemini_api_key.strip()
        model = self.config.gemini_model
        combined = f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt

        # Try official google-genai SDK first if installed
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(model=model, contents=combined)
            txt = (resp.text or "").strip()
            if txt:
                return LLMResult(ok=True, provider="gemini", model=model, text=txt)
        except ImportError:
            pass
        except Exception as exc:
            return LLMResult(ok=False, provider="gemini", model=model, error=str(exc))

        # Direct HTTPS REST fallback (works with requests only)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            resp = requests.post(
                url,
                params={"key": api_key},
                json={
                    "contents": [{"parts": [{"text": combined}]}],
                    "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
                },
                timeout=30,
            )
            if not resp.ok:
                return LLMResult(ok=False, provider="gemini", model=model, error=f"HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                txt = "\n".join(p.get("text", "") for p in parts).strip()
                return LLMResult(ok=bool(txt), provider="gemini", model=model, text=txt)
            return LLMResult(ok=False, provider="gemini", model=model, error="No candidates returned.")
        except Exception as exc:
            return LLMResult(ok=False, provider="gemini", model=model, error=str(exc))

    def _call_openai(
        self, prompt: str, system_prompt: str, temperature: float, max_tokens: int
    ) -> LLMResult:
        base = self.config.openai_base_url.rstrip("/")
        url = f"{base}/chat/completions"
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        try:
            resp = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.config.openai_api_key.strip()}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.config.openai_model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=30,
            )
            if not resp.ok:
                return LLMResult(ok=False, provider="openai", model=self.config.openai_model, error=f"HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            txt = data["choices"][0]["message"]["content"].strip()
            return LLMResult(ok=bool(txt), provider="openai", model=self.config.openai_model, text=txt)
        except Exception as exc:
            return LLMResult(ok=False, provider="openai", model=self.config.openai_model, error=str(exc))

    def _call_ollama(
        self, prompt: str, system_prompt: str, temperature: float
    ) -> LLMResult:
        base = self.config.ollama_url.rstrip("/")
        try:
            resp = requests.post(
                f"{base}/api/generate",
                json={
                    "model": self.config.ollama_model,
                    "prompt": f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt,
                    "stream": False,
                    "options": {"temperature": temperature},
                },
                timeout=8,
            )
            if resp.ok:
                txt = str(resp.json().get("response", "")).strip()
                return LLMResult(ok=bool(txt), provider="ollama", model=self.config.ollama_model, text=txt)
            return LLMResult(ok=False, provider="ollama", model=self.config.ollama_model, error=f"HTTP {resp.status_code}")
        except Exception as exc:
            return LLMResult(ok=False, provider="ollama", model=self.config.ollama_model, error=str(exc))

    def _is_ollama_up(self) -> bool:
        try:
            r = requests.get(f"{self.config.ollama_url.rstrip('/')}/api/tags", timeout=1.2)
            return r.ok
        except Exception:
            return False

    def embed_texts(self, texts: list[str]) -> tuple[str, list[list[float]] | None]:
        """Compute dense embeddings via Ollama or HuggingFace Transformers if available."""
        if not texts:
            return ("none", [])
        if self._is_ollama_up():
            try:
                vectors: list[list[float]] = []
                base = self.config.ollama_url.rstrip("/")
                for item in texts:
                    r = requests.post(
                        f"{base}/api/embeddings",
                        json={"model": self.config.ollama_model, "prompt": item},
                        timeout=6,
                    )
                    if r.ok and isinstance(r.json().get("embedding"), list):
                        vectors.append([float(x) for x in r.json()["embedding"]])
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


def extract_json_object(raw: str) -> dict[str, Any] | None:
    """Extract the first JSON object from an LLM response string."""
    import re

    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None
