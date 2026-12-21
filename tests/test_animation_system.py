"""Focused rendering and audio-reactivity checks for ULTRON's animation layer."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from ultron.config import VoiceConfig
from ultron.core.voice import VoiceEngine
from ultron.skills.audio_devices import audio_rms_to_level
from ultron.ui.theme import STATE_META
from ultron.ui.widgets import NeuralCoreWidget, VoiceWaveformBar


class TestAnimationSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["ultron-animation-tests", "-platform", "offscreen"])

    def test_all_eight_core_states_render_distinct_frames(self) -> None:
        states = ("idle", "listening", "thinking", "responding", "speaking", "executing", "success", "error")
        core = NeuralCoreWidget(size=128)
        core.set_reduced_motion(True)
        core.show()
        self.app.processEvents()

        frames: list[bytes] = []
        for state in states:
            with self.subTest(state=state):
                self.assertIn(state, STATE_META)
                core.set_state(state)
                self.app.processEvents()
                frame = core.grab()
                self.assertFalse(frame.isNull())
                frames.append(frame.toImage().convertToFormat(frame.toImage().Format.Format_RGBA8888).bits().tobytes())

        self.assertEqual(len(set(frames)), len(states))
        core.close()

    def test_pcm_levels_drive_waveform_energy(self) -> None:
        bar = VoiceWaveformBar()
        canvas = bar.canvas
        canvas.set_mode("listening")
        canvas.set_audio_level(0.0)
        for _ in range(10):
            canvas.step_wave()
        quiet = sum(canvas._bars) / len(canvas._bars)

        canvas.set_audio_level(0.95)
        for _ in range(10):
            canvas.step_wave()
        loud = sum(canvas._bars) / len(canvas._bars)

        self.assertGreater(loud, quiet * 3)
        bar.close()

    def test_recording_forwards_live_pcm_levels_to_voice_callback(self) -> None:
        levels: list[float] = []

        def fake_record(*args, **kwargs):
            kwargs["on_audio_level"](0.47)
            return {"ok": False, "message": "test capture stopped"}

        voice = VoiceEngine(VoiceConfig(input_device_id=0))
        with patch("ultron.core.voice.record_wav_from_device", side_effect=fake_record):
            result = voice.listen_once(timeout_sec=1, on_audio_level=levels.append)

        self.assertFalse(result.ok)
        self.assertEqual(levels, [0.47])

    def test_pcm_rms_normalization_is_clamped_and_monotonic(self) -> None:
        samples = [audio_rms_to_level(value) for value in (0.0, 0.004, 0.01, 0.03, 0.054)]
        self.assertEqual(samples[0:2], [0.0, 0.0])
        self.assertEqual(samples, sorted(samples))
        self.assertEqual(samples[-1], 1.0)

    def test_workspace_welcome_hides_for_chat_and_returns_on_clear(self) -> None:
        from ultron.ui.chat_canvas import ChatCanvasWidget

        view = ChatCanvasWidget()
        view.resize(960, 640)
        view.show()
        loop = QEventLoop()
        result: dict[str, bool] = {}

        def inspect_page(ok: bool) -> None:
            if not ok:
                result["loaded"] = False
                loop.quit()
                return
            script = """
              const welcomeVisible = getComputedStyle(document.getElementById('welcome-hero')).display !== 'none';
              window.ultronAppend({sender:'YOU', raw:'hello', html:'hello', isUser:true, badge:'', ts:'00:01', isError:false});
              const chatHidesWelcome = getComputedStyle(document.getElementById('welcome-hero')).display === 'none';
              window.ultronClear();
              const clearRestoresWelcome = getComputedStyle(document.getElementById('welcome-hero')).display !== 'none';
              JSON.stringify({welcomeVisible, chatHidesWelcome, clearRestoresWelcome});
            """
            view.page().runJavaScript(
                script,
                lambda value: (result.update(json.loads(value) if value else {}), loop.quit()),
            )

        view.loadFinished.connect(inspect_page)
        QTimer.singleShot(15000, loop.quit)
        loop.exec()
        view.close()

        self.assertTrue(result.get("welcomeVisible"), result)
        self.assertTrue(result.get("chatHidesWelcome"), result)
        self.assertTrue(result.get("clearRestoresWelcome"), result)

    def test_web_animation_state_choreography_audio_and_reduced_motion(self) -> None:
        from ultron.ui.chat_canvas import ChatCanvasWidget

        view = ChatCanvasWidget()
        view.resize(960, 640)
        view.show()
        loop = QEventLoop()
        result: dict[str, object] = {}

        def inspect_page(ok: bool) -> None:
            if not ok:
                result["loaded"] = False
                loop.quit()
                return
            script = """
              window.ultronSetReducedMotion(false);
              const states = ['idle','listening','thinking','responding','speaking','executing','success','error'];
              const observed = states.map(state => {
                window.ultronSetCoreState(state);
                return [state, document.body.getAttribute('data-state')];
              });
              window.ultronSetAudioLevel(0.72);
              const audioLevel = getComputedStyle(document.body).getPropertyValue('--audio-level').trim();
              window.ultronSetReducedMotion(true);
              window.ultronSetCoreState('success');
              const reduced = document.body.classList.contains('reduced-motion');
              window.ultronSetCoreState('unknown-state');
              window.ultronSetTheme('light', 'green');
              JSON.stringify({
                observed,
                audioLevel,
                reduced,
                invalidFallsBackToIdle: document.body.getAttribute('data-state') === 'idle',
                theme: document.body.dataset.theme,
                accent: document.body.dataset.accent
              });
            """
            view.page().runJavaScript(
                script,
                lambda value: (result.update(json.loads(value) if value else {}), loop.quit()),
            )

        view.loadFinished.connect(inspect_page)
        QTimer.singleShot(15000, loop.quit)
        loop.exec()
        view.close()

        self.assertTrue(result.get("observed"), result)
        self.assertEqual(
            [entry[1:] for entry in result["observed"]],
            [[state] for state in ("idle", "listening", "thinking", "responding", "speaking", "executing", "success", "error")],
        )
        self.assertEqual(result["audioLevel"], "0.72")
        self.assertTrue(result["reduced"])
        self.assertTrue(result["invalidFallsBackToIdle"])
        self.assertEqual(result["theme"], "light")
        self.assertEqual(result["accent"], "green")

    def test_humanoid_background_face_lipsyncs_to_speaking_audio_level(self) -> None:
        from ultron.ui.chat_canvas import ChatCanvasWidget

        view = ChatCanvasWidget()
        view.resize(960, 640)
        view.show()
        loop = QEventLoop()
        result: dict[str, object] = {}

        def inspect_page(ok: bool) -> None:
            if not ok:
                result["loaded"] = False
                loop.quit()
                return
            script = r"""
              (() => {
              try {
                const face = document.getElementById('ambient-face');
                if (!face) return JSON.stringify({error:'ambient face missing'});
                const mouth = face.querySelector('.face-mouth-cavity');
                if (!mouth) return JSON.stringify({error:'mouth shape missing'});
                window.ultronSetReducedMotion(false);
                face.style.transition = 'none';
                window.ultronSetCoreState('speaking');
                window.ultronSetAudioLevel(0);
                const closed = mouth.getAttribute('d');
                window.ultronSetAudioLevel(.68);
                const open = mouth.getAttribute('d');
                return JSON.stringify({
                  present: true,
                  faceAnimation: getComputedStyle(face).animationName,
                  mouthOpen: getComputedStyle(document.body).getPropertyValue('--mouth-open').trim(),
                  jawShift: getComputedStyle(document.body).getPropertyValue('--jaw-shift').trim(),
                  jawTransform: face.querySelector('.face-jaw').getAttribute('transform'),
                  closed, open,
                  speakingOpacity: getComputedStyle(face).opacity,
                  hiddenFromInput: getComputedStyle(face).pointerEvents === 'none'
                });
              } catch (error) {
                return JSON.stringify({error:String(error)});
              }
              })()
            """.strip()
            view.page().runJavaScript(
                script,
                lambda value: (result.update(json.loads(value) if value else {"error": "empty JavaScript result"}), loop.quit()),
            )

        view.loadFinished.connect(inspect_page)
        QTimer.singleShot(15000, loop.quit)
        loop.exec()
        view.close()

        self.assertTrue(result.get("present"), result)
        self.assertEqual(result["faceAnimation"], "face-drift")
        self.assertGreater(float(result["mouthOpen"]), .6)
        self.assertEqual(result["jawShift"], "2.58px")
        self.assertEqual(result["jawTransform"], "translate(0 2.58)")
        self.assertNotEqual(result["closed"], result["open"])
        self.assertGreater(float(result["speakingOpacity"]), .2)
        self.assertTrue(result["hiddenFromInput"])


if __name__ == "__main__":
    unittest.main()
