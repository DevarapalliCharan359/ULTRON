"""Focused rendering and audio-reactivity checks for ULTRON's animation layer."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ultron.config import VoiceConfig
from ultron.core.voice import VoiceEngine
from ultron.skills.audio_devices import audio_rms_to_level
from ultron.ui.theme import STATE_META
from ultron.ui.motion import IdentityCoreWidget
from ultron.ui.widgets import NeuralCoreWidget, VoiceWaveformBar


class TestAnimationSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["ultron-animation-tests"])

    def test_all_eleven_core_states_render_distinct_frames(self) -> None:
        states = ("idle", "listening", "processing", "thinking", "researching", "responding", "speaking", "interrupted", "executing", "success", "error")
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

    def test_native_idle_core_really_moves_and_reduced_motion_stops_it(self) -> None:
        core = IdentityCoreWidget(size=54)
        core.show()
        self.app.processEvents()
        self.assertTrue(core._timer.isActive())
        before = core.grab().toImage().convertToFormat(core.grab().toImage().Format.Format_RGBA8888).bits().tobytes()
        QTest.qWait(210)
        after = core.grab().toImage().convertToFormat(core.grab().toImage().Format.Format_RGBA8888).bits().tobytes()
        self.assertNotEqual(before, after, "idle orbit/breath animation should change rendered pixels")
        core.set_reduced_motion(True)
        self.assertFalse(core._timer.isActive())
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
              const states = ['idle','listening','processing','thinking','responding','speaking','interrupted','executing','success','error'];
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
            [[state] for state in ("idle", "listening", "processing", "thinking", "responding", "speaking", "interrupted", "executing", "success", "error")],
        )
        self.assertEqual(result["audioLevel"], "0.72")
        self.assertTrue(result["reduced"])
        self.assertTrue(result["invalidFallsBackToIdle"])
        self.assertEqual(result["theme"], "light")
        self.assertEqual(result["accent"], "green")

    def test_live_chat_motion_avatar_stream_audio_pause_and_accessibility(self) -> None:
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
              window.ultronSetReducedMotion(false);
              window.ultronSetCoreState('idle');
              window.ultronAppend({sender:'YOU', raw:'hello', html:'hello', isUser:true, ts:'10:00'});
              window.ultronAppend({sender:'ULTRON', raw:'Ready', html:'<p>Ready</p>', isUser:false, ts:'10:01'});
              const avatar = document.querySelector('.msg-row.ultron.motion-avatar .mini-core');
              const ring = avatar.querySelector('.mini-core-ring');
              const idleName = getComputedStyle(ring).animationName;
              const idleDuration = getComputedStyle(ring).animationDuration;
              const entranceTweenCount = window.gsap.getTweensOf(avatar.closest('.msg-row')).length;
              window.ultronSetCoreState('thinking');
              const thinkingDuration = getComputedStyle(ring).animationDuration;
              window.ultronSetCoreState('listening');
              const core = avatar.querySelector('.mini-core-core');
              core.style.transition = 'none';
              window.ultronSetAudioLevel(0);
              const quietTransform = getComputedStyle(core).transform;
              window.ultronSetAudioLevel(.82);
              const liveTransform = getComputedStyle(core).transform;
              const audioScale = getComputedStyle(document.body).getPropertyValue('--audio-scale').trim();
              const face = document.getElementById('ambient-face');
              const faceDuration = getComputedStyle(face.querySelector('.face-shell')).animationDuration;
              const faceOpacity = Number(getComputedStyle(face).opacity);
              window.ultronSetCoreState('speaking');
              const mouth = face.querySelector('.face-mouth-cavity');
              mouth.style.transition = 'none';
              window.ultronSetAudioLevel(0);
              const closedMouth = mouth.getAttribute('d');
              window.ultronSetAudioLevel(.42);
              const speakingScale = getComputedStyle(core).transform;
              const openMouth = mouth.getAttribute('d');
              const mouthOpen = getComputedStyle(document.body).getPropertyValue('--mouth-open').trim();
              window.ultronSetCoreState('interrupted');
              const interruptedName = getComputedStyle(avatar.querySelector('.mini-core-core')).animationName;
              window.ultronSetWindowActive(false);
              const paused = getComputedStyle(ring).animationPlayState;
              window.ultronSetWindowActive(true);
              window.ultronSetCoreState('thinking');
              window.ultronStartStream({ts:'10:02'});
              const streamDuration = getComputedStyle(document.querySelector('#active-stream-row .mini-core-ring')).animationDuration;
              const typingName = getComputedStyle(document.querySelector('.typing-dots span')).animationName;
              window.ultronUpdateStream({raw:'Streaming now', html:'<p>Streaming now</p>'});
              const cursorName = getComputedStyle(document.querySelector('.stream-cursor')).animationName;
              window.ultronFinishStream({raw:'Finished response', html:'<p>Finished response</p>'});
              const finishedText = document.querySelector('.msg-row.ultron:last-child .msg-body').textContent;
              window.ultronSetReducedMotion(true);
              const reducedName = getComputedStyle(document.querySelector('.motion-avatar .mini-core-ring')).animationName;
              const backgroundMotion = getComputedStyle(document.body, '::before').animationName;
              JSON.stringify({idleName,idleDuration,thinkingDuration,streamDuration,entranceTweenCount,quietTransform,liveTransform,
                audioScale,speakingScale,faceDuration,faceOpacity,closedMouth,openMouth,mouthOpen,interruptedName,paused,typingName,cursorName,finishedText,reducedName,backgroundMotion,
                onlyLatestMoves: document.querySelectorAll('.msg-row.ultron.motion-avatar').length === 1});
            """.strip()
            view.page().runJavaScript(
                script,
                lambda value: (result.update(json.loads(value) if value else {}), loop.quit()),
            )

        view.loadFinished.connect(inspect_page)
        QTimer.singleShot(15000, loop.quit)
        loop.exec()
        view.close()

        self.assertTrue(result.get("idleName"), result)
        self.assertNotEqual(result["idleName"], "none")
        self.assertEqual(result["idleDuration"], "10s")
        self.assertEqual(result["thinkingDuration"], "2.6s")
        self.assertEqual(result["streamDuration"], "2.6s")
        self.assertGreater(result["entranceTweenCount"], 0)
        self.assertNotEqual(result["quietTransform"], result["liveTransform"])
        self.assertGreater(float(result["audioScale"]), 1.08)
        self.assertNotEqual(result["liveTransform"], result["speakingScale"])
        self.assertEqual(result["faceDuration"], "5.4s")
        self.assertEqual(result["faceOpacity"], 1)
        self.assertNotEqual(result["closedMouth"], result["openMouth"])
        self.assertGreater(float(result["mouthOpen"]), .4)
        self.assertEqual(result["interruptedName"], "mini-core-interrupt")
        self.assertEqual(result["paused"], "paused")
        self.assertEqual(result["typingName"], "pulseDot")
        self.assertEqual(result["cursorName"], "blinkCursor")
        self.assertEqual(result["finishedText"], "Finished response")
        self.assertEqual(result["reducedName"], "none")
        self.assertEqual(result["backgroundMotion"], "none")
        self.assertTrue(result["onlyLatestMoves"])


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
                  faceAnimation: getComputedStyle(face.querySelector('.face-shell')).animationName,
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
        self.assertEqual(result["faceAnimation"], "face-breath")
        self.assertGreater(float(result["mouthOpen"]), .6)
        self.assertEqual(result["jawShift"], "2.58px")
        self.assertEqual(result["jawTransform"], "translate(0 2.38) rotate(4.08 180 285)")
        self.assertNotEqual(result["closed"], result["open"])
        self.assertGreater(float(result["speakingOpacity"]), .2)
        self.assertTrue(result["hiddenFromInput"])

    def test_procedural_3d_face_uses_playback_level_and_keeps_svg_fallback(self) -> None:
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
              window.ultronSetCoreState('speaking');
              window.ultronSetAudioLevel(0.68);
              setTimeout(() => {
                const api = window.UltronAvatar3D;
                const snap = api && api.getSnapshot ? api.getSnapshot() : null;
                window.__avatarTestResult = {
                  canvas: !!document.getElementById('ultron-avatar-canvas'),
                  fallback: !!document.querySelector('#ambient-face .face-shell'),
                  webgl: document.body.classList.contains('webgl-avatar-ready'),
                  state: document.body.dataset.state,
                  snapshot: snap
                };
              }, 180);
            """
            view.page().runJavaScript(script)
            QTimer.singleShot(
                350,
                lambda: view.page().runJavaScript(
                    "JSON.stringify(window.__avatarTestResult || {})",
                    lambda value: (result.update(json.loads(value) if value else {}), loop.quit()),
                ),
            )

        view.loadFinished.connect(inspect_page)
        QTimer.singleShot(15000, loop.quit)
        loop.exec()
        view.close()

        self.assertTrue(result.get("canvas"), result)
        self.assertTrue(result.get("fallback"), result)
        self.assertEqual(result.get("state"), "speaking")
        if result.get("webgl"):
            snapshot = result.get("snapshot") or {}
            self.assertEqual(snapshot.get("state"), "speaking")
            self.assertAlmostEqual(snapshot.get("audioLevel"), 0.68, places=2)
            self.assertGreater(snapshot.get("mouthOpen", 0), 0.02)
        else:
            self.assertIn("webgl", result)

if __name__ == "__main__":
    unittest.main()
