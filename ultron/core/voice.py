"""Advanced Windows 11 voice recognition (STT) and expressive streaming SSML/neural synthesis (TTS) engine."""

from __future__ import annotations

import base64
import html
import importlib.util
import math
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from ultron.config import VoiceConfig
from ultron.core.transformers_engine import is_transformers_available
from ultron.skills.audio_devices import play_wav_to_device, record_wav_from_device

ULTRON_COMMAND_HINTS = [
    "open chrome",
    "open settings",
    "open windows update",
    "system health",
    "check updates",
    "check inbox",
    "list installed apps",
    "list audio devices",
    "daily briefing",
    "dark mode",
    "light mode",
    "mute audio",
    "unmute audio",
    "take screenshot",
    "flush dns",
    "hey ultron",
    "ultron",
]

_RE_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]+", re.UNICODE)


def _encode_ps(script: str) -> str:
    """Encode a PowerShell script as UTF-16LE base64 for safe -EncodedCommand execution."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def _clean_for_speech(text: Any, max_chars: int = 520) -> str:
    """Strip code blocks, URLs, markdown, emojis, and expand symbols so speech sounds natural."""
    raw = "" if text is None else str(text)
    if not raw.strip():
        return ""
    cleaned = re.sub(r"```[\s\S]*?```", " code snippet omitted. ", raw)
    cleaned = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "web link", cleaned)
    cleaned = re.sub(r"\b[0-9a-fA-F]{32,64}\b", "checksum", cleaned)
    cleaned = _RE_EMOJI.sub("", cleaned)
    cleaned = cleaned.replace("->", " to ").replace("→", " to ").replace("|", ", ")
    cleaned = re.sub(r"\be\.g\.", "for example", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bi\.e\.", "that is", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\betc\.", "and so on", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bvs\.?\b", "versus", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*&\s*", " and ", cleaned)
    cleaned = re.sub(r"(\d+)\s*%", r"\1 percent", cleaned)
    cleaned = cleaned.replace("`", "").replace("**", "").replace("*", "")
    lines = [ln.strip(" -#•|>") for ln in cleaned.splitlines() if ln.strip()]
    joined = ". ".join(lines)
    joined = re.sub(r"\.\.+", ".", joined)
    joined = re.sub(r"\s{2,}", " ", joined).strip()
    if len(joined) > max_chars:
        joined = joined[:max_chars].rsplit(" ", 1)[0] + "."
    return joined


def cut_speakable_prefix(raw: str, final: bool = False, before: str = "") -> int:
    """Return length of leading complete sentences safe to speak now (never inside ``` code blocks)."""
    if not raw:
        return 0
    if final:
        return len(raw)
    fences = before.count("```")
    in_code = (fences % 2) == 1
    cut = 0
    for m in re.finditer(r"```|[.!?।]\s+|\n\n", raw):
        at = m.end()
        if m.group(0) == "```":
            in_code = not in_code
        elif not in_code:
            cut = at
    return cut


def compute_sentence_prosody(
    sentence: str,
    index: int = 0,
    base_rate: int = 1,
    emotion: str = "neutral",
    tone_mode: str = "neutral",
    pitch_bias_pct: int = 0,
) -> dict[str, Any]:
    """Compute subtle natural rate, pitch, and trailing pause variations per sentence."""
    clean = (sentence or "").strip()
    rate = max(-10, min(10, int(base_rate)))
    pitch_pct = int(pitch_bias_pct)

    # Emotional & tonal pacing adjustments
    emo = (emotion or "neutral").lower()
    tone = (tone_mode or "neutral").lower()
    if emo in {"sad_down", "stressed_anxious"} or tone == "empathetic":
        rate -= 2
        pitch_pct -= 3
    elif emo == "frustrated_angry":
        rate -= 1
        pitch_pct -= 2
    elif emo in {"happy_excited", "playful_sarcastic"} or tone == "witty_playful":
        rate += 1
        pitch_pct += 4

    # Deterministic cadence micro-variation across consecutive sentences
    wobble = math.sin(index * 2.399 + len(clean))
    rate += int(round(wobble))
    pitch_pct += int(round(-wobble * 2.0))

    # Punctuation intonation & sentence-length pacing
    pause_ms = 150
    if clean.endswith("?"):
        pitch_pct += 8
        pause_ms = 240
    elif clean.endswith("!"):
        rate += 1
        pitch_pct += 4
        pause_ms = 190
    elif clean.endswith("\n"):
        pause_ms = 380

    if len(clean) > 120:
        rate -= 1

    rate = max(-10, min(10, rate))
    pitch_pct = max(-20, min(20, pitch_pct))
    return {"rate": rate, "pitch_pct": pitch_pct, "pause_ms": pause_ms}


def compose_spoken_response(
    reply_text: Any,
    speak_hint: Any = "",
    llm_router: Any = None,
    user_name: str = "Sir",
) -> str:
    """Generate concise, natural butler speech from a detailed Markdown reply."""
    raw_hint = "" if speak_hint is None else str(speak_hint)
    if raw_hint.strip():
        return _clean_for_speech(raw_hint, max_chars=420)
    raw_reply = "" if reply_text is None else str(reply_text)
    cleaned = _clean_for_speech(raw_reply, max_chars=480)
    if len(raw_reply) > 700 and llm_router is not None:
        try:
            res = llm_router.generate(
                f"Convert this assistant reply into 1-2 short natural spoken sentences addressed to {user_name}. "
                f"Do not include markdown, URLs, or code:\n\n{raw_reply[:1800]}",
                system_prompt="You are ULTRON, a calm, concise AI butler.",
                temperature=0.2,
                max_tokens=120,
            )
            if res.ok and res.text.strip():
                return _clean_for_speech(res.text, max_chars=420)
        except Exception:
            pass
    return cleaned


def build_ssml(
    text: str,
    rate: int = 1,
    voice_name: str = "",
    emotion: str = "neutral",
    tone_mode: str = "neutral",
    pitch_bias_pct: int = 0,
) -> str:
    """Build valid W3C SSML with per-sentence prosody and natural conversational breaks."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text or "") if s.strip()]
    if not sentences:
        sentences = [text or ""]

    rendered_parts: list[str] = []
    for idx, sent in enumerate(sentences):
        p = compute_sentence_prosody(
            sent,
            index=idx,
            base_rate=rate,
            emotion=emotion,
            tone_mode=tone_mode,
            pitch_bias_pct=pitch_bias_pct,
        )
        rate_attr = f"{p['rate'] * 6:+d}%"
        pitch_attr = f"{p['pitch_pct']:+d}%"
        seg = f'<prosody rate="{rate_attr}" pitch="{pitch_attr}">{html.escape(sent)}</prosody>'
        rendered_parts.append(seg)
        if idx < len(sentences) - 1:
            rendered_parts.append(f'<break time="{p["pause_ms"]}ms"/>')

    body = "".join(rendered_parts)
    voice_open = f'<voice name="{html.escape(voice_name)}">' if voice_name else ""
    voice_close = "</voice>" if voice_name else ""
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
        f"{voice_open}{body}{voice_close}"
        "</speak>"
    )


def strip_wake_word(text: Any, wake_word: str = "ultron") -> tuple[bool, str]:
    """Check if text starts with or contains wake word and return remaining command."""
    raw_text = "" if text is None else str(text).strip()
    if not raw_text:
        return False, ""
    raw_ww = "" if wake_word is None else str(wake_word).strip().lower()
    ww = re.escape(raw_ww or "ultron")
    pattern = rf"^(?:(?:hey|ok|okay|hi|hello)[\s,.:!?-]+)?{ww}[\s,.:!?-]*(.*)$"
    m = re.match(pattern, raw_text, re.IGNORECASE)
    if not m:
        return False, ""
    return True, m.group(1).strip()


@dataclass
class ListenResult:
    """Result from microphone speech recognition."""

    ok: bool
    text: str = ""
    error: str = ""
    backend: str = "system_speech"


class VoiceEngine:
    """Thread-safe Windows 11 speech synthesis and recognition engine with streaming & prosody."""

    def __init__(self, config: VoiceConfig, transformers_engine: Any = None) -> None:
        self.config = config
        self.transformers_engine = transformers_engine
        self._audio_level_callback: Callable[[float], None] | None = None
        self._speak_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[str]] = None
        self._speech_host: Optional[subprocess.Popen[str]] = None
        self._stop_continuous = threading.Event()
        self._stop_requested = threading.Event()
        self._fw_model: Any = None

        # Real-time streaming speech coordinator state
        self._stream_lock = threading.Lock()
        self._stream_token: int = 0
        self._stream_fed: int = 0
        self._stream_sentence_idx: int = 0
        self._stream_active: bool = False
        self._stream_queue: queue.Queue[tuple[int, str, str, str, int, int] | None] = queue.Queue()
        self._stream_thread: Optional[threading.Thread] = None
        self._prefetch_lock = threading.Lock()
        self._prefetch_cache: dict[str, Path] = {}

    def set_audio_level_callback(self, callback: Callable[[float], None] | None) -> None:
        """Attach a thread-safe UI callback for PCM levels available during audio I/O."""
        self._audio_level_callback = callback

    def _emit_audio_level(self, level: float) -> None:
        callback = self._audio_level_callback
        if callback is None:
            return
        try:
            callback(max(0.0, min(1.0, float(level))))
        except Exception:
            pass

    def _ensure_speech_host(self) -> Optional[subprocess.Popen[str]]:
        if os.name != "nt":
            return None
        if self._speech_host is not None and self._speech_host.poll() is None:
            return self._speech_host
        ps_loop = (
            "Add-Type -AssemblyName System.Speech\n"
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            "while ($line = [Console]::In.ReadLine()) {\n"
            "  try {\n"
            "    $parts = $line.Split('|', 4)\n"
            "    if ($parts.Length -lt 4) { Write-Output 'ERR'; continue }\n"
            "    $mode = $parts[0]; $rate = [int]$parts[1]\n"
            "    $voice = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($parts[2]))\n"
            "    $payload = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($parts[3]))\n"
            "    $synth.Rate = $rate\n"
            "    if ($voice) { try { $synth.SelectVoice($voice) } catch {} }\n"
            "    if ($mode -eq 'SSML') { $synth.SpeakSsml($payload) } else { $synth.Speak($payload) }\n"
            "    Write-Output 'DONE'\n"
            "  } catch { Write-Output 'ERR' }\n"
            "}\n"
        )
        encoded = _encode_ps(ps_loop)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._speech_host = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=creation_flags,
            )
            return self._speech_host
        except OSError:
            self._speech_host = None
            return None

    def _clear_stream_queue(self) -> None:
        while not self._stream_queue.empty():
            try:
                self._stream_queue.get_nowait()
            except queue.Empty:
                break
        with self._prefetch_lock:
            for p in self._prefetch_cache.values():
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            self._prefetch_cache.clear()

    def stop_speaking(self) -> None:
        """Stop any currently playing speech synthesis process and clear queued stream (barge-in)."""
        self._stop_requested.set()
        with self._stream_lock:
            self._stream_token += 1
            self._stream_fed = 0
            self._stream_active = False
        self._clear_stream_queue()
        if os.name == "nt":
            try:
                import ctypes

                ctypes.windll.winmm.mciSendStringW("close all", None, 0, None)
            except Exception:
                pass
        for attr in ("_active_proc", "_speech_host"):
            proc = getattr(self, attr)
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
                setattr(self, attr, None)

    def warmup(self) -> None:
        """Pre-warm the persistent System.Speech host in a background thread."""
        if self.config.tts_enabled and self.config.output_device_id < 0:
            threading.Thread(target=self._ensure_speech_host, daemon=True).start()

    def shutdown(self) -> None:
        """Cleanly close persistent speech host and wake loop."""
        self.stop_wake_loop()
        self.stop_speaking()

    @staticmethod
    def _format_edge_rate_pitch(rate: int, pitch_pct: int) -> tuple[str, str]:
        r_pct = max(-50, min(60, int(rate) * 5))
        p_hz = max(-25, min(25, int(round(pitch_pct * 0.8))))
        return f"{r_pct:+d}%", f"{p_hz:+d}Hz"

    def _synthesize_edge_file(self, spoken: str, rate: int = 1, pitch_pct: int = 0) -> Path | None:
        if importlib.util.find_spec("edge_tts") is None:
            return None
        try:
            import asyncio
            import edge_tts  # type: ignore

            fd, mp3_name = tempfile.mkstemp(suffix=".mp3", prefix="ultron_neural_")
            os.close(fd)
            mp3_path = Path(mp3_name)
            r_str, p_str = self._format_edge_rate_pitch(rate, pitch_pct)

            async def _save() -> None:
                comm = edge_tts.Communicate(
                    spoken,
                    self.config.edge_tts_voice or "en-US-AndrewMultilingualNeural",
                    rate=r_str,
                    pitch=p_str,
                )
                await comm.save(str(mp3_path))

            asyncio.run(_save())
            if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                mp3_path.unlink(missing_ok=True)
                return None
            return mp3_path
        except Exception:
            return None

    def _prefetch_edge(self, key: str, spoken: str, rate: int, pitch_pct: int) -> None:
        if not spoken or self.config.tts_backend != "edge_tts" or self.config.output_device_id >= 0:
            return
        with self._prefetch_lock:
            if key in self._prefetch_cache:
                return

        def _bg() -> None:
            path = self._synthesize_edge_file(spoken, rate=rate, pitch_pct=pitch_pct)
            if path is None:
                return
            with self._prefetch_lock:
                self._prefetch_cache[key] = path

        threading.Thread(target=_bg, daemon=True).start()

    def _try_edge_tts(self, spoken: str, rate: int | None = None, pitch_pct: int = 0) -> bool:
        """Synthesize expressive neural voice via edge-tts when installed and online."""
        if importlib.util.find_spec("edge_tts") is None:
            return False
        if self.config.output_device_id >= 0:
            return False  # Use System.Speech WAV routing when targeting non-default WinMM speaker
        try:
            import ctypes

            eff_rate = self.config.tts_rate if rate is None else rate
            cache_key = f"{eff_rate}:{pitch_pct}:{spoken}"
            mp3_path: Path | None = None
            with self._prefetch_lock:
                mp3_path = self._prefetch_cache.pop(cache_key, None)
            if mp3_path is None or not mp3_path.is_file():
                mp3_path = self._synthesize_edge_file(spoken, rate=eff_rate, pitch_pct=pitch_pct)
            if mp3_path is None:
                return False
            try:
                alias = f"ultron_{threading.get_ident()}"
                winmm = ctypes.windll.winmm
                winmm.mciSendStringW(f'open "{mp3_path}" type mpegvideo alias {alias}', None, 0, None)
                winmm.mciSendStringW(f"play {alias} wait", None, 0, None)
                winmm.mciSendStringW(f"close {alias}", None, 0, None)
                return True
            finally:
                mp3_path.unlink(missing_ok=True)
        except Exception:
            return False

    def speak(
        self,
        text: str,
        *,
        emotion: str = "neutral",
        tone_mode: str = "neutral",
        pitch_bias_pct: int = 0,
        rate_override: int | None = None,
    ) -> None:
        """Speak text using expressive edge-tts or persistent Windows System.Speech host."""
        if not self.config.tts_enabled:
            return
        spoken = _clean_for_speech(text)
        if not spoken:
            return

        self._stop_requested.clear()
        with self._speak_lock:
            eff_rate = max(-10, min(10, int(self.config.tts_rate if rate_override is None else rate_override)))
            if self.config.tts_backend == "edge_tts":
                pros = compute_sentence_prosody(
                    spoken,
                    base_rate=eff_rate,
                    emotion=emotion,
                    tone_mode=tone_mode,
                    pitch_bias_pct=pitch_bias_pct,
                )
                if self._try_edge_tts(spoken, rate=pros["rate"], pitch_pct=pros["pitch_pct"]):
                    return

            use_target_device = self.config.output_device_id >= 0

            # Fast persistent host for default Windows audio output
            if not use_target_device:
                host = self._ensure_speech_host()
                if host and host.stdin and host.stdout:
                    mode = "SSML" if self.config.use_ssml else "TEXT"
                    payload = (
                        build_ssml(
                            spoken,
                            rate=eff_rate,
                            voice_name=self.config.voice_name,
                            emotion=emotion,
                            tone_mode=tone_mode,
                            pitch_bias_pct=pitch_bias_pct,
                        )
                        if self.config.use_ssml
                        else spoken
                    )
                    v_b64 = base64.b64encode((self.config.voice_name or "").encode("utf-8")).decode("ascii")
                    p_b64 = base64.b64encode(payload.encode("utf-8")).decode("ascii")
                    try:
                        host.stdin.write(f"{mode}|{eff_rate}|{v_b64}|{p_b64}\n")
                        host.stdin.flush()
                        host.stdout.readline()
                        return
                    except Exception:
                        self._speech_host = None

            # Device-targeted WAV synthesis path
            voice_line = ""
            if self.config.voice_name:
                vname = self.config.voice_name.replace("'", "''")
                voice_line = f"try {{ $synth.SelectVoice('{vname}') }} catch {{}}\n"
            tmp_wav: Path | None = None
            if use_target_device:
                fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="ultron_tts_")
                os.close(fd)
                tmp_wav = Path(tmp_name)

            if self.config.use_ssml:
                ssml = build_ssml(
                    spoken,
                    rate=eff_rate,
                    voice_name=self.config.voice_name,
                    emotion=emotion,
                    tone_mode=tone_mode,
                    pitch_bias_pct=pitch_bias_pct,
                )
                speak_call = f"$synth.SpeakSsml('{ssml.replace(chr(39), chr(39)*2)}')\n"
            else:
                speak_call = f"$synth.Speak('{spoken.replace(chr(39), chr(39)*2)}')\n"
            set_out_line = f"$synth.SetOutputToWaveFile('{str(tmp_wav).replace(chr(39), chr(39)*2)}')\n" if tmp_wav else ""
            ps_script = (
                "Add-Type -AssemblyName System.Speech\n"
                "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
                f"$synth.Rate = {eff_rate}\n{voice_line}{set_out_line}{speak_call}$synth.Dispose()\n"
            )
            encoded = _encode_ps(ps_script)
            try:
                creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                self._active_proc = subprocess.Popen(
                    ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creation_flags,
                    text=True,
                )
                self._active_proc.wait(timeout=45)
                if tmp_wav is not None and tmp_wav.is_file():
                    play_wav_to_device(
                        tmp_wav,
                        device_id=self.config.output_device_id,
                        on_audio_level=self._emit_audio_level,
                    )
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                self._active_proc = None
                if tmp_wav is not None:
                    tmp_wav.unlink(missing_ok=True)

    # ------------------------------------------------------------------
    # Real-Time Streaming Speech Coordinator
    # ------------------------------------------------------------------

    def _ensure_stream_worker(self) -> None:
        if self._stream_thread is not None and self._stream_thread.is_alive():
            return
        self._stream_thread = threading.Thread(target=self._drain_stream_queue, daemon=True)
        self._stream_thread.start()

    def _drain_stream_queue(self) -> None:
        while True:
            item = self._stream_queue.get()
            if item is None:
                continue
            token, sent, emotion, tone_mode, pitch_bias, pause_ms = item
            with self._stream_lock:
                current_token = self._stream_token
            if token != current_token or self._stop_requested.is_set():
                continue

            # Lookahead prefetch next queued Edge-TTS item cleanly if available
            try:
                nxt = self._stream_queue.queue[0] if not self._stream_queue.empty() else None
                if isinstance(nxt, tuple) and nxt[0] == current_token:
                    nxt_pros = compute_sentence_prosody(
                        nxt[1], base_rate=self.config.tts_rate, emotion=nxt[2], tone_mode=nxt[3], pitch_bias_pct=nxt[4]
                    )
                    self._prefetch_edge(f"{nxt_pros['rate']}:{nxt_pros['pitch_pct']}:{nxt[1]}", nxt[1], nxt_pros["rate"], nxt_pros["pitch_pct"])
            except Exception:
                pass

            self.speak(sent, emotion=emotion, tone_mode=tone_mode, pitch_bias_pct=pitch_bias)
            with self._stream_lock:
                if token != self._stream_token or self._stop_requested.is_set():
                    continue
            if pause_ms > 0 and not self._stream_queue.empty():
                time.sleep(min(0.45, pause_ms / 1000.0))

    @property
    def is_speaking(self) -> bool:
        """True when speech audio is actively playing or queued."""
        return self._speak_lock.locked() or not self._stream_queue.empty()

    @property
    def streamed_chars(self) -> int:
        with self._stream_lock:
            return self._stream_fed

    def start_stream_speech(self) -> None:
        """Reset streaming speech state for a fresh turn."""
        self.stop_speaking()
        self._stop_requested.clear()
        with self._stream_lock:
            self._stream_token += 1
            self._stream_fed = 0
            self._stream_sentence_idx = 0
            self._stream_active = True

    def feed_stream(
        self,
        full_text: str,
        *,
        final: bool = False,
        emotion: str = "neutral",
        tone_mode: str = "neutral",
        pitch_bias_pct: int = 0,
    ) -> int:
        """Feed live LLM text; queues newly completed speakable sentences without blocking."""
        if not self.config.tts_enabled or not self.config.stream_speech:
            return 0
        raw = full_text or ""
        with self._stream_lock:
            if not self._stream_active:
                self._stop_requested.clear()
                self._stream_token += 1
                self._stream_fed = 0
                self._stream_sentence_idx = 0
                self._stream_active = True
            token = self._stream_token
            fed = self._stream_fed

        if len(raw) <= fed:
            if final:
                with self._stream_lock:
                    self._stream_active = False
            return 0

        cut = cut_speakable_prefix(raw[fed:], final=final, before=raw[:fed])
        enqueued = 0
        if cut > 0:
            slice_txt = raw[fed : fed + cut]
            with self._stream_lock:
                self._stream_fed += cut
            spoken = _clean_for_speech(slice_txt, max_chars=900)
            if spoken:
                parts = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", spoken) if s.strip()]
                self._ensure_stream_worker()
                for part in parts:
                    with self._stream_lock:
                        idx = self._stream_sentence_idx
                        self._stream_sentence_idx += 1
                    pros = compute_sentence_prosody(
                        part,
                        index=idx,
                        base_rate=self.config.tts_rate,
                        emotion=emotion,
                        tone_mode=tone_mode,
                        pitch_bias_pct=pitch_bias_pct,
                    )
                    self._stream_queue.put((token, part, emotion, tone_mode, pros["pitch_pct"], pros["pause_ms"]))
                    enqueued += 1

        if final:
            with self._stream_lock:
                self._stream_active = False
        return enqueued

    # ------------------------------------------------------------------
    # Microphone Speech Recognition & Wake Loop
    # ------------------------------------------------------------------

    def listen_once(
        self,
        timeout_sec: Optional[int] = None,
        *,
        on_audio_level: Callable[[float], None] | None = None,
    ) -> ListenResult:
        """Capture one spoken utterance from the configured connected microphone."""
        self.stop_speaking()
        raw_t = (self.config.listen_timeout_sec or 6) if timeout_sec is None else timeout_sec
        timeout = max(1, min(60, int(raw_t)))
        use_faster_whisper = (
            self.config.stt_backend == "faster_whisper"
            and importlib.util.find_spec("faster_whisper") is not None
        )
        use_whisper = (
            self.config.stt_backend == "transformers_whisper"
            and is_transformers_available()
            and self.transformers_engine is not None
        )

        if self.config.input_device_id >= 0 or use_whisper or use_faster_whisper:
            fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="ultron_mic_")
            os.close(fd)
            wav_path = Path(tmp_name)
            try:
                rec = record_wav_from_device(
                    wav_path,
                    duration_sec=float(timeout),
                    device_id=self.config.input_device_id,
                    stop_on_silence=True,
                    on_audio_level=on_audio_level if on_audio_level is not None else self._emit_audio_level,
                )
                if not rec.get("ok"):
                    return ListenResult(ok=False, error=str(rec.get("message", "Recording failed.")))
                if not rec.get("speech_detected"):
                    return ListenResult(ok=False, error="No speech detected before timeout.")

                if use_faster_whisper:
                    try:
                        from faster_whisper import WhisperModel  # type: ignore

                        if self._fw_model is None:
                            self._fw_model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
                        segments, _ = self._fw_model.transcribe(str(wav_path))
                        text = " ".join(seg.text.strip() for seg in segments).strip()
                        if text:
                            return ListenResult(ok=True, text=text, backend="faster_whisper")
                    except Exception:
                        pass

                if use_whisper and self.transformers_engine is not None:
                    try:
                        text = self.transformers_engine.transcribe_wav(
                            wav_path, model_name=self.config.whisper_model
                        )
                        if text:
                            return ListenResult(ok=True, text=text, backend="whisper")
                    except Exception:
                        pass

                return self._recognize_wav_system_speech(wav_path)
            finally:
                wav_path.unlink(missing_ok=True)

        # Fast path: Windows default microphone with command-hinted System.Speech grammars
        hints_ps = ", ".join(f"'{h}'" for h in ULTRON_COMMAND_HINTS)
        ps_script = (
            "Add-Type -AssemblyName System.Speech\n"
            "try {\n"
            "  $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine\n"
            "  $rec.SetInputToDefaultAudioDevice()\n"
            f"  $choices = New-Object System.Speech.Recognition.Choices(@({hints_ps}))\n"
            "  $gb = New-Object System.Speech.Recognition.GrammarBuilder($choices)\n"
            "  $cmdGram = New-Object System.Speech.Recognition.Grammar($gb)\n"
            "  $cmdGram.Weight = 0.65\n"
            "  $dictGram = New-Object System.Speech.Recognition.DictationGrammar\n"
            "  $rec.LoadGrammar($cmdGram)\n"
            "  $rec.LoadGrammar($dictGram)\n"
            f"  $res = $rec.Recognize([TimeSpan]::FromSeconds({timeout}))\n"
            "  if ($null -ne $res -and $res.Text) { Write-Output $res.Text }\n"
            "} catch {\n"
            "  Write-Error $_.Exception.Message\n"
            "  exit 2\n"
            "}\n"
        )
        return self._run_ps_recognition(ps_script, timeout=timeout + 8)

    def _recognize_wav_system_speech(self, wav_path: Path) -> ListenResult:
        wav_esc = str(wav_path).replace("'", "''")
        ps_script = (
            "Add-Type -AssemblyName System.Speech\n"
            "try {\n"
            "  $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine\n"
            f"  $rec.SetInputToWaveFile('{wav_esc}')\n"
            "  $dictGram = New-Object System.Speech.Recognition.DictationGrammar\n"
            "  $rec.LoadGrammar($dictGram)\n"
            "  $res = $rec.Recognize()\n"
            "  if ($null -ne $res -and $res.Text) { Write-Output $res.Text }\n"
            "} catch {\n"
            "  Write-Error $_.Exception.Message\n"
            "  exit 2\n"
            "}\n"
        )
        return self._run_ps_recognition(ps_script, timeout=15)

    @staticmethod
    def _run_ps_recognition(ps_script: str, timeout: int) -> ListenResult:
        encoded = _encode_ps(ps_script)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=creation_flags,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return ListenResult(ok=False, error=f"Voice capture failed: {exc}")

        if proc.returncode != 0:
            err = (proc.stderr or "").strip() or "No microphone or Windows Speech Recognition engine available."
            return ListenResult(ok=False, error=err)

        heard = (proc.stdout or "").strip()
        if not heard:
            return ListenResult(ok=False, error="No speech detected before timeout.")
        return ListenResult(ok=True, text=heard, backend="system_speech")

    def run_wake_loop(
        self,
        on_command: Callable[[str], None],
        on_status: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Continuously listen for the configured wake word and dispatch commands."""
        self._stop_continuous.clear()
        while not self._stop_continuous.is_set():
            res = self.listen_once(timeout_sec=4)
            if self._stop_continuous.is_set():
                break
            if not res.ok or not res.text:
                time.sleep(0.6)
                continue
            matched, cmd = strip_wake_word(res.text, self.config.wake_word)
            if not matched:
                continue
            if not cmd:
                if on_status:
                    on_status("Wake word heard — listening for command...")
                self.speak("Yes, listening.")
                follow = self.listen_once(timeout_sec=self.config.listen_timeout_sec)
                if follow.ok and follow.text:
                    on_command(follow.text)
            else:
                on_command(cmd)

    def speak_sentences(
        self,
        text: str,
        *,
        emotion: str = "neutral",
        tone_mode: str = "neutral",
        pitch_bias_pct: int = 0,
    ) -> None:
        """Speak long text one sentence at a time with natural prosody and responsive barge-in."""
        if not self.config.tts_enabled:
            return
        cleaned = _clean_for_speech(text, max_chars=900)
        if not cleaned:
            return
        parts = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", cleaned) if s.strip()]
        if len(parts) <= 1 or not self.config.stream_speech:
            self.speak(cleaned, emotion=emotion, tone_mode=tone_mode, pitch_bias_pct=pitch_bias_pct)
            return
        self._stop_requested.clear()
        for idx, sentence in enumerate(parts):
            if self._stop_requested.is_set():
                break
            pros = compute_sentence_prosody(
                sentence,
                index=idx,
                base_rate=self.config.tts_rate,
                emotion=emotion,
                tone_mode=tone_mode,
                pitch_bias_pct=pitch_bias_pct,
            )
            if idx + 1 < len(parts):
                nxt = parts[idx + 1]
                nxt_p = compute_sentence_prosody(
                    nxt, index=idx + 1, base_rate=self.config.tts_rate, emotion=emotion, tone_mode=tone_mode, pitch_bias_pct=pitch_bias_pct
                )
                self._prefetch_edge(f"{nxt_p['rate']}:{nxt_p['pitch_pct']}:{nxt}", nxt, nxt_p["rate"], nxt_p["pitch_pct"])
            self.speak(
                sentence,
                emotion=emotion,
                tone_mode=tone_mode,
                pitch_bias_pct=pros["pitch_pct"],
                rate_override=pros["rate"],
            )
            if idx + 1 < len(parts) and not self._stop_requested.is_set():
                time.sleep(min(0.4, pros["pause_ms"] / 1000.0))

    def stop_wake_loop(self) -> None:
        """Signal the continuous wake-word loop to stop."""
        self._stop_continuous.set()

    @staticmethod
    def list_voices() -> list[str]:
        """Return installed Windows TTS voice names."""
        ps_script = (
            "Add-Type -AssemblyName System.Speech\n"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }\n"
        )
        encoded = _encode_ps(ps_script)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=creation_flags,
            )
            if proc.returncode == 0:
                return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        except (OSError, subprocess.SubprocessError):
            pass
        return []
