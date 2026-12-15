"""Advanced Windows 11 voice recognition (STT) and SSML response synthesis (TTS) engine."""

from __future__ import annotations

import base64
import html
import importlib.util
import os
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


def _encode_ps(script: str) -> str:
    """Encode a PowerShell script as UTF-16LE base64 for safe -EncodedCommand execution."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def _clean_for_speech(text: str, max_chars: int = 520) -> str:
    """Strip code blocks, URLs, markdown, and long hashes so spoken output sounds natural."""
    cleaned = re.sub(r"```[\s\S]*?```", " code snippet omitted. ", text)
    cleaned = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "web link", cleaned)
    cleaned = re.sub(r"\b[0-9a-fA-F]{32,64}\b", "checksum", cleaned)
    cleaned = cleaned.replace("->", " to ").replace("→", " to ").replace("|", ", ")
    cleaned = cleaned.replace("`", "").replace("**", "").replace("*", "")
    lines = [ln.strip(" -#•|>") for ln in cleaned.splitlines() if ln.strip()]
    joined = ". ".join(lines)
    joined = re.sub(r"\s{2,}", " ", joined).strip()
    if len(joined) > max_chars:
        joined = joined[:max_chars].rsplit(" ", 1)[0] + "."
    return joined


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


def build_ssml(text: str, rate: int = 1, voice_name: str = "") -> str:
    """Build valid W3C SSML for Windows System.Speech."""
    clamped = max(-10, min(10, int(rate)))
    pct_delta = clamped * 6
    rate_attr = f"{pct_delta:+d}%"
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    body = '<break time="180ms"/>'.join(html.escape(s) for s in sentences) or html.escape(text)
    voice_open = f'<voice name="{html.escape(voice_name)}">' if voice_name else ""
    voice_close = "</voice>" if voice_name else ""
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
        f"{voice_open}<prosody rate=\"{rate_attr}\">{body}</prosody>{voice_close}"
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
    """Thread-safe Windows 11 speech synthesis and recognition engine with persistent TTS host and device routing."""

    def __init__(self, config: VoiceConfig, transformers_engine: Any = None) -> None:
        self.config = config
        self.transformers_engine = transformers_engine
        self._speak_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[str]] = None
        self._speech_host: Optional[subprocess.Popen[str]] = None
        self._stop_continuous = threading.Event()
        self._stop_requested = threading.Event()
        self._fw_model: Any = None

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

    def stop_speaking(self) -> None:
        """Stop any currently playing speech synthesis process (barge-in)."""
        self._stop_requested.set()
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

    def _try_edge_tts(self, spoken: str) -> bool:
        """Synthesize natural neural voice via edge-tts when installed and online."""
        if importlib.util.find_spec("edge_tts") is None:
            return False
        if self.config.output_device_id >= 0:
            return False  # Use System.Speech WAV routing when targeting non-default WinMM speaker
        try:
            import asyncio
            import ctypes
            import edge_tts  # type: ignore

            fd, mp3_name = tempfile.mkstemp(suffix=".mp3", prefix="ultron_neural_")
            os.close(fd)
            mp3_path = Path(mp3_name)
            try:
                async def _save() -> None:
                    comm = edge_tts.Communicate(spoken, self.config.edge_tts_voice or "en-US-AndrewMultilingualNeural")
                    await comm.save(str(mp3_path))

                asyncio.run(_save())
                if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                    return False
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

    def speak(self, text: str) -> None:
        """Speak text using neural edge-tts or persistent Windows System.Speech host."""
        if not self.config.tts_enabled:
            return
        spoken = _clean_for_speech(text)
        if not spoken:
            return

        self._stop_requested.clear()
        with self._speak_lock:
            if self.config.tts_backend == "edge_tts":
                if self._try_edge_tts(spoken):
                    return

            rate = max(-10, min(10, int(self.config.tts_rate)))
            use_target_device = self.config.output_device_id >= 0

            # Fast persistent host for default Windows audio output
            if not use_target_device:
                host = self._ensure_speech_host()
                if host and host.stdin and host.stdout:
                    mode = "SSML" if self.config.use_ssml else "TEXT"
                    payload = build_ssml(spoken, rate=rate, voice_name=self.config.voice_name) if self.config.use_ssml else spoken
                    v_b64 = base64.b64encode((self.config.voice_name or "").encode("utf-8")).decode("ascii")
                    p_b64 = base64.b64encode(payload.encode("utf-8")).decode("ascii")
                    try:
                        host.stdin.write(f"{mode}|{rate}|{v_b64}|{p_b64}\n")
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
                ssml = build_ssml(spoken, rate=rate, voice_name=self.config.voice_name)
                speak_call = f"$synth.SpeakSsml('{ssml.replace(chr(39), chr(39)*2)}')\n"
            else:
                speak_call = f"$synth.Speak('{spoken.replace(chr(39), chr(39)*2)}')\n"
            set_out_line = f"$synth.SetOutputToWaveFile('{str(tmp_wav).replace(chr(39), chr(39)*2)}')\n" if tmp_wav else ""
            ps_script = (
                "Add-Type -AssemblyName System.Speech\n"
                "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
                f"$synth.Rate = {rate}\n{voice_line}{set_out_line}{speak_call}$synth.Dispose()\n"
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
                    play_wav_to_device(tmp_wav, device_id=self.config.output_device_id)
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                self._active_proc = None
                if tmp_wav is not None:
                    tmp_wav.unlink(missing_ok=True)

    def listen_once(self, timeout_sec: Optional[int] = None) -> ListenResult:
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

    def speak_sentences(self, text: str) -> None:
        """Speak long text one sentence at a time for lower latency and responsive barge-in."""
        if not self.config.tts_enabled:
            return
        cleaned = _clean_for_speech(text, max_chars=900)
        if not cleaned:
            return
        parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
        if len(parts) <= 1 or not self.config.stream_speech:
            self.speak(cleaned)
            return
        self._stop_requested.clear()
        for sentence in parts:
            if self._stop_requested.is_set():
                break
            self.speak(sentence)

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
