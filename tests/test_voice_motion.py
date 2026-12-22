"""Checks for playback samples used by the voice visualization."""

from __future__ import annotations

import ctypes
import importlib.util
import io
import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ultron.config import VoiceConfig, load_config
from ultron.core.speech_policy import (
    classify_content_for_speech,
    decide_speech_permission,
)
from ultron.core.voice import VoiceEngine
from ultron.skills import audio_devices


class TestVoiceMotion(unittest.TestCase):
    def test_voice_config_migrates_legacy_default_and_uses_text_first_policy(self) -> None:
        import json

        config = VoiceConfig()
        self.assertEqual(config.edge_tts_voice, "en-US-GuyNeural")
        self.assertEqual(config.speech_mode, "silent_by_default")
        self.assertEqual(config.speech_length, "short")
        self.assertFalse(
            decide_speech_permission(
                tts_enabled=config.tts_enabled,
                speech_mode=config.speech_mode,
                interaction_mode="text",
                user_text="Tell me a story",
                reply_text="Here is a story.",
            ).should_speak
        )
        self.assertTrue(
            decide_speech_permission(
                tts_enabled=config.tts_enabled,
                speech_mode=config.speech_mode,
                interaction_mode="voice",
                user_text="Tell me a story",
                reply_text="Here is a short story.",
            ).should_speak
        )
        self.assertTrue(classify_content_for_speech("```python\nprint('hello')\n```")["code_heavy"])
        self.assertTrue(classify_content_for_speech("| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |")["table_heavy"])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(
                json.dumps({"voice": {"edge_tts_voice": "en-GB-RyanNeural", "speech_mode": "unknown", "speech_length": "huge"}}),
                encoding="utf-8",
            )
            migrated = load_config(path)
            self.assertEqual(migrated.voice.edge_tts_voice, "en-US-GuyNeural")
            self.assertEqual(migrated.voice.speech_mode, "silent_by_default")
            self.assertEqual(migrated.voice.speech_length, "short")

            path.write_text(json.dumps({"voice": {"edge_tts_voice": "en-GB-ThomasNeural"}}), encoding="utf-8")
            self.assertEqual(load_config(path).voice.edge_tts_voice, "en-GB-ThomasNeural")

    @unittest.skipUnless(
        importlib.util.find_spec("miniaudio") and importlib.util.find_spec("edge_tts"),
        "Audio decoder and neural voice dependencies are required",
    )
    def test_neural_voice_decodes_real_samples_for_playback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "speech.mp3"
            samples = struct.pack("<2400h", *([0] * 1200 + [12000] * 1200))
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                wav.writeframes(samples)
            voice = VoiceEngine(VoiceConfig())
            levels = []
            voice.set_audio_level_callback(levels.append)

            def play(frames, channels, width, rate, **kwargs):
                self.assertEqual((channels, width, rate), (1, 2, 24000))
                self.assertEqual(frames, samples)
                kwargs["on_audio_level"](audio_devices.audio_rms_to_level(
                    audio_devices.compute_pcm16_rms(frames[2400:])
                ))
                return {"ok": True}

            with patch.object(voice, "_synthesize_edge_file", return_value=path), \
                 patch("ultron.core.voice.play_pcm_to_device", side_effect=play):
                self.assertTrue(voice._try_edge_tts("Hello", generation=0))
            self.assertGreater(levels[0], 0)
            self.assertEqual(levels[-1], 0)
            self.assertFalse(path.exists())

    def test_system_voice_requests_waveform_for_ui(self) -> None:
        voice = VoiceEngine(VoiceConfig(tts_backend="system_speech", tts_enabled=True))
        voice.set_audio_level_callback(lambda _level: None)
        host = SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO("DONE\n"))
        paths = []

        def play(path, **_kwargs):
            self.assertTrue(path.is_file())
            paths.append(path)
            return {"ok": True}

        with patch.object(voice, "_ensure_speech_host", return_value=host), \
             patch("ultron.core.voice.play_wav_to_device", side_effect=play):
            voice.speak("Hello")
        self.assertEqual(len(host.stdin.getvalue().strip().split("|")), 5)
        self.assertEqual(len(paths), 1)
        self.assertFalse(paths[0].exists())

    @unittest.skipUnless(os.name == "nt", "Windows playback structures are required")
    def test_pcm_playback_reports_samples_and_cleans_up_on_cancel(self) -> None:
        events = []
        clock = [0.0]
        cancelled = SimpleNamespace(is_set=lambda: clock[0] >= 0.15)

        class WaveOut:
            def waveOutOpen(self, *_args):
                return 0

            def waveOutPrepareHeader(self, *_args):
                return 0

            def waveOutWrite(self, *_args):
                return 0

            def waveOutGetPosition(self, _handle, position, _size):
                value = ctypes.cast(position, ctypes.POINTER(audio_devices.MMTIME)).contents
                value.wType = 2
                value.u.sample = int(clock[0] * 0.8 * 24000)
                return 0

            def waveOutReset(self, *_args):
                events.append("reset")

            def waveOutUnprepareHeader(self, *_args):
                events.append("unprepare")

            def waveOutClose(self, *_args):
                events.append("close")

        fake_time = SimpleNamespace(
            monotonic=lambda: clock[0],
            sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
        frames = struct.pack("<2400h", *([0] * 1200 + [12000] * 1200))
        levels = []
        with patch.object(ctypes, "windll", SimpleNamespace(winmm=WaveOut())), \
             patch.object(audio_devices, "time", fake_time):
            result = audio_devices.play_pcm_to_device(
                frames, 1, 2, 24000, on_audio_level=levels.append, cancel_event=cancelled
            )
        self.assertTrue(result["ok"])
        self.assertEqual(levels[0], 0)
        self.assertGreater(max(levels), 0)
        self.assertEqual(levels[-1], 0)
        self.assertEqual(events, ["reset", "unprepare", "close"])


if __name__ == "__main__":
    unittest.main()
