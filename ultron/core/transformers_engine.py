"""Local HuggingFace Transformers engine for generation, summarization, embeddings, and Whisper ASR."""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path
from typing import Any

from ultron.config import AIConfig

_CACHE_LOCK = threading.Lock()
_EMBED_CACHE: dict[str, tuple[Any, Any]] = {}


def is_transformers_available() -> bool:
    """Return True if transformers and torch are importable."""
    return (
        importlib.util.find_spec("transformers") is not None
        and importlib.util.find_spec("torch") is not None
    )


class TransformersEngine:
    """Lazy-loading wrapper around HuggingFace Transformers pipelines and models."""

    def __init__(self, config: AIConfig) -> None:
        self.config = config
        self._gen_pipe: Any = None
        self._gen_model_name: str = ""
        self._sum_pipe: Any = None
        self._embed_tok: Any = None
        self._embed_mod: Any = None
        self._embed_model_name: str = ""
        self._asr_pipe: Any = None
        self._asr_model_name: str = ""

    def status(self) -> dict[str, Any]:
        """Return availability details for local Transformers + PyTorch."""
        has_tf = importlib.util.find_spec("transformers") is not None
        has_torch = importlib.util.find_spec("torch") is not None
        cuda = False
        if has_torch:
            try:
                import torch  # type: ignore

                cuda = bool(torch.cuda.is_available())
            except Exception:
                cuda = False
        return {
            "transformers_installed": has_tf,
            "torch_installed": has_torch,
            "cuda_available": cuda,
            "chat_model": self.config.transformers_model,
            "embed_model": self.config.transformers_embed_model,
        }

    def generate(
        self,
        prompt: str,
        system_prompt: str = "",
        max_new_tokens: int = 320,
        model_name: str = "",
    ) -> str:
        """Run local text generation with a HuggingFace causal LM."""
        if not is_transformers_available():
            raise RuntimeError(
                "HuggingFace `transformers` is not installed in the current Python environment. "
                "Run scripts\\setup_python315_ultron.ps1 to install it."
            )
        from transformers import pipeline  # type: ignore

        target_model = model_name.strip() or self.config.transformers_model
        if self._gen_pipe is None or self._gen_model_name != target_model:
            try:
                self._gen_pipe = pipeline(
                    "text-generation",
                    model=target_model,
                    device_map="auto" if self._has_accelerate() else None,
                    model_kwargs={"local_files_only": True},
                )
            except OSError:
                self._gen_pipe = pipeline(
                    "text-generation",
                    model=target_model,
                    device_map="auto" if self._has_accelerate() else None,
                )
            self._gen_model_name = target_model

        full_prompt = f"{system_prompt}\n\n{prompt}".strip() if system_prompt else prompt
        safe_tokens = max(1, min(1024, int(max_new_tokens)))
        outputs = self._gen_pipe(
            full_prompt,
            max_new_tokens=safe_tokens,
            do_sample=True,
            temperature=0.3,
            return_full_text=False,
        )
        if outputs and isinstance(outputs, list):
            return str(outputs[0].get("generated_text", "")).strip()
        return ""

    def summarize(self, text: str, max_length: int = 160) -> str:
        """Summarize text locally using HuggingFace Transformers."""
        if not is_transformers_available():
            raise RuntimeError("HuggingFace `transformers` is not installed.")
        if not text or not isinstance(text, str):
            return ""
        trimmed = text.strip()[:3500]
        if not trimmed:
            return ""
        from transformers import pipeline  # type: ignore

        if self._sum_pipe is None:
            self._sum_pipe = pipeline("summarization")
        word_count = len(trimmed.split())
        dyn_min = min(30, max(5, word_count // 3))
        safe_max = max(dyn_min + 5, min(512, int(max_length)))
        res = self._sum_pipe(
            trimmed, max_length=safe_max, min_length=dyn_min, do_sample=False
        )
        if res and isinstance(res, list):
            return str(res[0].get("summary_text", "")).strip()
        return ""

    def embed_texts(self, texts: list[str], model_name: str = "") -> list[list[float]]:
        """Compute normalized mean-pooled embeddings using PyTorch + Transformers."""
        if not is_transformers_available():
            raise RuntimeError("HuggingFace `transformers` + `torch` are required for dense local embeddings.")
        if not texts:
            return []
        import torch  # type: ignore
        from transformers import AutoModel, AutoTokenizer  # type: ignore

        target_model = model_name.strip() or self.config.transformers_embed_model
        with _CACHE_LOCK:
            if target_model not in _EMBED_CACHE:
                try:
                    tok = AutoTokenizer.from_pretrained(target_model, local_files_only=True)
                    mod = AutoModel.from_pretrained(target_model, local_files_only=True)
                except OSError:
                    tok = AutoTokenizer.from_pretrained(target_model)
                    mod = AutoModel.from_pretrained(target_model)
                mod.eval()
                _EMBED_CACHE[target_model] = (tok, mod)
            self._embed_tok, self._embed_mod = _EMBED_CACHE[target_model]
            self._embed_model_name = target_model

        encoded = self._embed_tok(
            texts, padding=True, truncation=True, max_length=512, return_tensors="pt"
        )
        with torch.no_grad():
            model_out = self._embed_mod(**encoded)
            token_emb = model_out.last_hidden_state
            mask = encoded["attention_mask"].unsqueeze(-1).expand(token_emb.size()).float()
            summed = (token_emb * mask).sum(dim=1)
            counts = mask.sum(dim=1).clamp(min=1e-9)
            pooled = summed / counts
            normalized = torch.nn.functional.normalize(pooled, p=2, dim=1)
        return normalized.cpu().tolist()

    def transcribe_wav(self, wav_path: str | Path, model_name: str = "") -> str:
        """Transcribe a WAV audio file locally using a HuggingFace Whisper/ASR model."""
        if not is_transformers_available():
            raise RuntimeError("HuggingFace `transformers` is not installed for Whisper ASR.")
        p = Path(wav_path)
        if not p.is_file():
            raise FileNotFoundError(f"Audio WAV file not found: {p}")
        if p.stat().st_size == 0:
            raise ValueError(f"Audio WAV file is empty: {p}")
        from transformers import pipeline  # type: ignore

        target = model_name.strip() or "openai/whisper-tiny.en"
        if self._asr_pipe is None or self._asr_model_name != target:
            try:
                self._asr_pipe = pipeline("automatic-speech-recognition", model=target, model_kwargs={"local_files_only": True})
            except OSError:
                self._asr_pipe = pipeline("automatic-speech-recognition", model=target)
            self._asr_model_name = target
        res = self._asr_pipe(str(wav_path))
        if isinstance(res, dict):
            return str(res.get("text", "")).strip()
        return ""

    @staticmethod
    def _has_accelerate() -> bool:
        return importlib.util.find_spec("accelerate") is not None
