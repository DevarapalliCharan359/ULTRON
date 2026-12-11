"""Advanced Windows 11 voice recognition (STT) and SSML response synthesis (TTS) engine."""

from __future__ import annotations

import base64
import html
import re
import subprocess
import tempfile
import threading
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
    cleaned = re.sub(r"https?://\S+", "web link", cleaned)
    cleaned = cleaned.replace("`", "").replace("**", "").replace("*", "")
    lines = [ln.strip(" -#•|>") for ln in cleaned.splitlines() if ln.strip()]
    joined = ". ".join(lines)
    joined = re.sub(r"\s{2,}", " ", joined).strip()
    if len(joined) > max_chars:
        joined = joined[:max_chars].rsplit(" ", 1)[0] + "."
    return joined


def compose_spoken_response(
    reply_text: str,
    speak_hint: str = "",
    llm_router: Any = None,
    user_name: str = "Sir",
) -> str:
    """Generate concise, natural butler speech from a detailed Markdown reply."""
    if speak_hint.strip():
        return _clean_for_speech(speak_hint, max_chars=420)
    cleaned = _clean_for_speech(reply_text, max_chars=480)
    if len(reply_text) > 700 and llm_router is not None:
        try:
            res = llm_router.generate(
                f"Convert this assistant reply into 1-2 short natural spoken sentences addressed to {user_name}. "
                f"Do not include markdown, URLs, or code:\n\n{reply_text[:1800]}",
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


def strip_wake_word(text: str, wake_word: str = "ultron") -> tuple[bool, str]:
    """Check if text starts with or contains wake word and return remaining command."""
    ww = re.escape(wake_word.strip().lower() or "ultron")
    pattern = rf"^(?:hey|ok|okay|hi|hello)?\s*{ww}[\s,.:!?-]*(.*)$"
    m = re.match(pattern, text.strip(), re.IGNORECASE)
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
    """Thread-safe Windows 11 speech synthesis and recognition engine with device routing."""

    def __init__(self, config: VoiceConfig, transformers_engine: Any = None) -> None:
        self.config = config
        self.transformers_engine = transformers_engine
        self._speak_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[str]] = None
        self._stop_continuous = threading.Event()

    def stop_speaking(self) -> None:
        """Stop any currently playing speech synthesis process (barge-in)."""
        proc = self._active_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def speak(self, text: str) -> None:
        """Speak text using Windows System.Speech (with optional SSML and target output device)."""
        if not self.config.tts_enabled:
            return
        spoken = _clean_for_speech(text)
        if not spoken:
            return

        rate = max(-10, min(10, int(self.config.tts_rate)))
        voice_line = ""
        if self.config.voice_name:
            vname = self.config.voice_name.replace("'", "''")
            voice_line = f"try {{ $synth.SelectVoice('{vname}') }} catch {{}}\n"

        use_target_device = self.config.output_device_id >= 0
        tmp_wav: Path | None = None
        if use_target_device:
            fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="ultron_tts_")
            Path(tmp_name).unlink(missing_ok=True)
            import os

            os.close(fd)
            tmp_wav = Path(tmp_name)

        if self.config.use_ssml:
            ssml = build_ssml(spoken, rate=rate, voice_name=self.config.voice_name)
            escaped_ssml = ssml.replace("'", "''")
            speak_call = f"$synth.SpeakSsml('{escaped_ssml}')\n"
        else:
            escaped = spoken.replace("'", "''")
            speak_call = f"$synth.Speak('{escaped}')\n"

        set_out_line = ""
        if tmp_wav is not None:
            wav_esc = str(tmp_wav).replace("'", "''")
            set_out_line = f"$synth.SetOutputToWaveFile('{wav_esc}')\n"

        ps_script = (
            "Add-Type -AssemblyName System.Speech\n"
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            f"$synth.Rate = {rate}\n"
            f"{voice_line}"
            f"{set_out_line}"
            f"{speak_call}"
            "$synth.Dispose()\n"
        )
        encoded = _encode_ps(ps_script)

        with self._speak_lock:
            self.stop_speaking()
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
        timeout = int(timeout_sec or self.config.listen_timeout_sec or 6)
        use_whisper = (
            self.config.stt_backend == "transformers_whisper"
            and is_transformers_available()
            and self.transformers_engine is not None
        )

        # If a specific mic device is selected OR Whisper STT is requested, capture via WinMM
        if self.config.input_device_id >= 0 or use_whisper:
            fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="ultron_mic_")
            import os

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
