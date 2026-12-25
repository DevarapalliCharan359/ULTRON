"""Desktop and chat checks for ULTRON's visual motion components."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

from PySide6.QtCore import QAbstractAnimation, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget

from ultron.config import UltronConfig
from ultron.core.brain import BrainResponse
from ultron.core.voice import ListenResult
from ultron.ui.app import SettingsDialog, UltronWindow, _create_orb_icon
from ultron.ui.chat_canvas import ChatCanvasWidget
from ultron.ui.motion import IdentityCoreWidget, MotionButton
from ultron.ui.widgets import VoiceWaveformBar


class TestDesktopMotion(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["ultron-motion-tests"])

    def wait_until(self, predicate, timeout: float = 15.0) -> None:
        end = time.monotonic() + timeout
        while not predicate() and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(predicate(), "Timed out waiting for the UI")

    def run_js(self, view: ChatCanvasWidget, script: str):
        result = []
        view.page().runJavaScript(script, result.append)
        self.wait_until(lambda: bool(result))
        return json.loads(result[0])

    def test_humanoid_neural_app_logo_renders(self) -> None:
        icon = _create_orb_icon()
        self.assertFalse(icon.isNull())
        pixmap = icon.pixmap(64, 64)
        self.assertFalse(pixmap.isNull())
        image = pixmap.toImage()
        opaque_pixels = sum(
            1 for y in range(image.height()) for x in range(image.width())
            if image.pixelColor(x, y).alpha() > 0
        )
        self.assertGreater(opaque_pixels, 1800)

    def test_identity_states_audio_and_pause(self) -> None:
        core = IdentityCoreWidget(110)
        core.set_reduced_motion(True)
        core.show()
        self.app.processEvents()
        frames = set()
        states = ("idle", "listening", "processing", "thinking", "researching", "responding", "speaking", "interrupted", "executing", "success", "error")
        for state in states:
            core.set_state(state)
            self.app.processEvents()
            frame = core.grab().toImage().convertToFormat(core.grab().toImage().Format.Format_RGBA8888)
            frames.add(frame.bits().tobytes())
        self.assertEqual(len(frames), len(states))
        self.assertFalse(core._timer.isActive())
        core.set_reduced_motion(False)
        core.set_state("idle")
        before_idle = core.grab().toImage().convertToFormat(core.grab().toImage().Format.Format_RGBA8888).bits().tobytes()
        QTest.qWait(210)
        after_idle = core.grab().toImage().convertToFormat(core.grab().toImage().Format.Format_RGBA8888).bits().tobytes()
        self.assertNotEqual(before_idle, after_idle)
        self.assertTrue(core._timer.isActive())
        core.set_state("speaking")
        core.set_audio_level(0.8)
        for _ in range(8):
            core._tick()
        self.assertGreater(core._visible_energy, 0.7)
        core.set_window_active(False)
        self.assertFalse(core._timer.isActive())
        core.set_window_active(True)
        self.assertTrue(core._timer.isActive())
        core.close()

    def test_button_and_voice_meter(self) -> None:
        button = MotionButton("Action")
        clicked = []
        button.clicked.connect(lambda: clicked.append(True))
        button.show()
        button._animate_highlight(0.55)
        self.wait_until(lambda: button._highlight > 0.5)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertEqual(clicked, [True])
        button.close()

        bar = VoiceWaveformBar()
        self.assertFalse(bar.isVisible(), "idle voice visualizer should not occupy the composer")
        bar.set_mode("listening")
        self.assertTrue(bar.isVisible())
        self.assertFalse(bar._timer.isActive())
        bar.set_audio_level(0.0)
        for _ in range(10):
            bar.canvas.step_wave()
        quiet = sum(bar.canvas._bars)
        bar.set_audio_level(0.9)
        for _ in range(10):
            bar.canvas.step_wave()
        self.assertGreater(sum(bar.canvas._bars), quiet * 3)
        bar.set_window_active(False)
        self.assertFalse(bar._timer.isActive())
        bar.set_reduced_motion(True)
        bar.set_window_active(True)
        self.assertFalse(bar._timer.isActive())
        bar.set_mode("off", "Voice Standby")
        self.assertFalse(bar.isVisible(), "standby must hide the voice visualizer")
        bar.show()
        bar.set_mode("off")
        self.assertFalse(bar.isVisible(), "an off state must hide it even when already off")
        bar.close()

    def test_settings_preserve_personality_and_memory(self) -> None:
        cfg = UltronConfig()
        with patch("ultron.ui.app.audio_devices.list_audio_devices", return_value={"inputs": [], "outputs": []}), \
             patch("ultron.ui.app.save_config"):
            dialog = SettingsDialog(cfg)
            labels = [dialog.settings_tabs.tabText(i) for i in range(dialog.settings_tabs.count())]
            for label in ("General", "Appearance", "AI Models", "Memory", "Avatar", "Performance", "Personality", "Voice"):
                self.assertIn(label, labels)
            self.assertEqual(dialog.settings_tabs.tabPosition(), QTabWidget.TabPosition.West)
            for index in range(dialog.settings_tabs.count()):
                dialog.settings_tabs.setCurrentIndex(index)
                self.assertEqual(dialog.settings_tabs.currentIndex(), index)
            for key in dialog._behaviour_cards:
                dialog._select_behaviour_card(key)
                self.assertTrue(dialog._behaviour_cards[key].property("selected"))
            dialog._select_behaviour_card("friendly_companion")
            self.assertTrue(dialog._behaviour_cards["friendly_companion"].property("selected"))
            dialog.rag_top_k.setValue(7)
            dialog.avatar_visible_chk.setChecked(False)
            dialog.voice_visualization_chk.setChecked(False)
            dialog.avatar_attention_chk.setChecked(False)
            dialog.avatar_intensity_combo.setCurrentIndex(dialog.avatar_intensity_combo.findData("subtle"))
            dialog.visual_quality_combo.setCurrentIndex(dialog.visual_quality_combo.findData("performance"))
            dialog.apply_to_config()
            self.assertEqual(cfg.ai.behaviour_mode, "friendly_companion")
            self.assertEqual(cfg.ai.rag_top_k, 7)
            self.assertFalse(cfg.appearance.avatar_visible)
            self.assertFalse(cfg.appearance.voice_visualization)
            self.assertFalse(cfg.appearance.avatar_pointer_attention)
            self.assertEqual(cfg.appearance.avatar_motion_intensity, "subtle")
            self.assertEqual(cfg.appearance.visual_quality, "performance")
            dialog.show()
            self.assertIsNotNone(dialog._dialog_motion)
            self.assertEqual(dialog._dialog_motion.state(), QAbstractAnimation.State.Running)
            QTest.qWait(180)
            dialog.reject()
            self.wait_until(lambda: not dialog.isVisible())

    def test_chat_stream_and_state_events(self) -> None:
        view = ChatCanvasWidget()
        view.resize(900, 600)
        loaded = []
        view.loadFinished.connect(loaded.append)
        view.show()
        self.wait_until(lambda: bool(loaded))
        self.assertTrue(loaded[0])
        observed = self.run_js(view, """
          (() => {
            const states = ['idle','listening','processing','thinking','researching','responding','speaking','interrupted','executing','success','error'];
            const captions = states.map(s => {
              window.ultronSetCoreState(s);
              return document.querySelector('.identity-caption').textContent;
            });
            window.ultronSetCoreState('speaking');
            window.ultronSetAudioLevel(.75);
            const level = getComputedStyle(document.body).getPropertyValue('--audio-level').trim();
            window.ultronSetReducedMotion(true);
            const reduced = document.body.classList.contains('reduced-motion');
            window.ultronSetTheme('light', 'blue');
            const theme = [document.body.dataset.theme, document.body.dataset.accent];
            window.ultronSetTheme('dark', 'violet');
            const art = getComputedStyle(document.querySelector('.identity-art')).display;
            let quick = '';
            window.ultronQuick = p => { quick = p; };
            document.querySelector('.hero-card').click();
            window.ultronAppend({isUser:true, raw:'Hello', html:'Hello', ts:'10:00'});
            window.ultronStartStream({ts:'10:01'});
            for (let i = 1; i <= 60; i++) {
              const text = 'word '.repeat(i);
              window.ultronUpdateStream({raw:text, html:'<p>' + text + '</p>'});
            }
            window.ultronFinishStream({raw:'Finished', html:'<p>Finished</p>'});
            const finished = document.querySelectorAll('.msg-row').length === 2 &&
              document.querySelector('.msg-row.ultron .msg-body').textContent === 'Finished';
            window.ultronClear();
            for (let i = 0; i < 120; i++) {
              const text = 'Conversation entry ' + (i + 1);
              window.ultronAppend({isUser:i % 2 === 0, raw:text, html:'<p>' + text + '</p>', ts:'10:02'});
            }
            const longConversation = document.querySelectorAll('.msg-row').length === 120;
            window.ultronClear();
            return JSON.stringify({captions, level, reduced, theme, art, quick, finished,
              longConversation,
              restored: getComputedStyle(document.getElementById('welcome-hero')).display !== 'none'});
          })()
        """)
        self.assertEqual(observed["captions"], [
                "Ready", "Listening", "Processing", "Thinking", "Researching", "Responding",
                "Speaking", "Interrupted", "Working", "Complete", "Needs attention"
        ])
        self.assertEqual(observed["level"], "0.75")
        self.assertTrue(observed["reduced"])
        self.assertEqual(observed["theme"], ["light", "blue"])
        self.assertEqual(observed["art"], "grid")
        self.assertTrue(observed["quick"])
        self.assertTrue(observed["finished"])
        self.assertTrue(observed["longConversation"])
        self.assertTrue(observed["restored"])
        view.close()

    def test_desktop_navigation_and_streaming(self) -> None:
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            cfg = UltronConfig()
            cfg.butler.db_path = str(Path(directory) / "memory.db")
            cfg.butler.rag_db_path = str(Path(directory) / "rag.db")
            cfg.butler.minimize_to_tray = False
            cfg.voice.tts_enabled = True

            def start_ipc(window):
                window._ipc_thread = SimpleNamespace(stop=lambda: None, wait=lambda _ms: True)

            def process(_brain, _text, **kwargs):
                for part in ("A ", "streamed ", "answer."):
                    kwargs["on_stream_chunk"](part)
                    time.sleep(0.06)
                is_voice = kwargs.get("interaction_mode") == "voice"
                return BrainResponse(
                    reply="A streamed answer.",
                    speak_text="A streamed answer." if is_voice else "",
                    should_speak=is_voice,
                )

            stack.enter_context(patch("ultron.ui.app.load_config", return_value=cfg))
            stack.enter_context(patch("ultron.ui.app.save_config"))
            stack.enter_context(patch("ultron.ui.app.VoiceEngine.warmup"))
            stack.enter_context(patch.object(UltronWindow, "_setup_tray"))
            stack.enter_context(patch.object(UltronWindow, "_start_proactive_monitor"))
            stack.enter_context(patch.object(UltronWindow, "_start_ipc_and_hotkey", new=start_ipc))
            stack.enter_context(patch("ultron.ui.app.UltronBrain.process", new=process))
            window = UltronWindow()
            window.show()
            self.wait_until(lambda: window.chat_view._ready)
            self.assertFalse(window.windowIcon().isNull())
            self.assertTrue(window.core_orb.isVisible())
            self.assertFalse(window.voice_bar.isVisible(), "standby audio should not reserve composer space")
            window.sidebar_btn.click()
            self.assertEqual(window.sidebar._width_anim.state(), QAbstractAnimation.State.Running)
            self.wait_until(lambda: not window.sidebar.isVisible())
            window.sidebar_btn.click()
            self.assertEqual(window.sidebar._width_anim.state(), QAbstractAnimation.State.Running)
            self.wait_until(lambda: window.sidebar.isVisible())
            window.personality_quick.setCurrentIndex(window.personality_quick.findData("executive_concise"))
            self.assertEqual(cfg.ai.behaviour_mode, "executive_concise")
            window.resize(760, 600)
            self.wait_until(lambda: not window.sidebar.isVisible())
            window.input_box.setFocus()
            QTest.keyClicks(window.input_box, "First")
            QTest.keyClick(window.input_box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
            self.assertIn("\n", window.input_box.toPlainText())
            window.input_box.clear()
            window.input_box.setPlainText("Hello")
            spoken_calls = []
            with patch.object(window, "_speak_async", side_effect=lambda txt, **kw: spoken_calls.append(txt)):
                window.send_btn.click()
                self.wait_until(lambda: window._cancel_event is None)
            self.assertEqual(spoken_calls, [], "Default typed text chat must remain silent")
            self.assertEqual(window.chat_view.message_count(), 2)
            with patch.object(window, "_speak_async", side_effect=lambda txt, **kw: spoken_calls.append(txt)):
                window._submit_text("Hello by voice", interaction_mode="voice")
                self.wait_until(lambda: window._cancel_event is None)
            self.assertEqual(spoken_calls, ["A streamed answer."])
            original = window.brain.session_id
            window.brain.butler.memory.log_message("user", "Find this conversation", original)
            window._new_chat()
            self.assertNotEqual(window.brain.session_id, original)
            window.session_search_input.setText("Find this conversation")
            self.assertGreater(window.sessions_list.count(), 0)
            item = window.sessions_list.item(0)
            window._on_session_clicked(item)
            self.assertEqual(window.brain.session_id, original)
            window.session_search_input.clear()
            window.chat_view.start_stream()
            window._stream_tts_active = True
            window._stream_chunks.clear()
            with patch.object(type(window.voice), "is_speaking", new_callable=PropertyMock, return_value=True):
                for _ in range(20):
                    window._on_stream_chunk("More ")
                    window._set_audio_level(0.6)
                    self.app.processEvents()
                    self.assertEqual(window.core_orb.state, "speaking")
            window._stream_tts_active = False
            window.chat_view.finish_stream("More " * 20)
            window._set_status("Speaking", state="speaking")
            window.voice_bar.set_mode("speaking")
            window._set_audio_level(0.7)
            self.assertEqual(window.core_orb.state, "speaking")
            window._on_voice_stop_requested()
            self.assertEqual(window.core_orb.state, "idle")
            cfg.voice.tts_enabled = True
            window._set_status("Listening", state="listening")
            with patch.object(window, "_speak_async") as speak:
                window._on_brain_response(BrainResponse(reply="Late reply", speak_text="Late reply"))
                speak.assert_not_called()
            self.assertEqual(window.core_orb.state, "listening")
            cfg.voice.tts_enabled = False
            with patch.object(window.voice, "listen_once", return_value=ListenResult(False, error="No speech")):
                window._on_mic_clicked()
                self.assertEqual(window.core_orb.state, "listening")
                self.wait_until(lambda: window.mic_btn.isEnabled())
            window.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
