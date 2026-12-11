"""PySide6 Windows 11 Dark HUD Desktop UI for ULTRON."""

from __future__ import annotations

import html
import json
import sys
from typing import Any, Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ultron.config import UltronConfig, load_config, save_config
from ultron.core.brain import BrainResponse, UltronBrain
from ultron.core.safety import PendingAction
from ultron.core.voice import ListenResult, VoiceEngine
from ultron.skills import audio_devices


class TaskWorker(QThread):
    """Runs any callable off the UI thread."""

    finished_with_result = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            res = self._fn()
            self.finished_with_result.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class WakeWordWorker(QThread):
    """Runs continuous wake-word listening in the background."""

    command_heard = Signal(str)
    status_changed = Signal(str)

    def __init__(self, voice: VoiceEngine) -> None:
        super().__init__()
        self.voice = voice

    def run(self) -> None:
        self.voice.run_wake_loop(
            on_command=self.command_heard.emit,
            on_status=self.status_changed.emit,
        )


class SettingsDialog(QDialog):
    """Settings modal for Multi-LLM, Transformers, Voice/Audio Devices, Web, and Email."""

    def __init__(self, cfg: UltronConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ULTRON Settings")
        self.setMinimumWidth(540)
        self.cfg = cfg

        root = QVBoxLayout(self)
        tabs = QTabWidget()

        # --- Tab 1: AI / LLMs / Transformers ---
        ai_tab = QWidget()
        ai_form = QFormLayout(ai_tab)
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["auto", "claude", "gemini", "openai", "ollama", "transformers", "offline"])
        self.provider_combo.setCurrentText(cfg.ai.provider)
        self.claude_key = QLineEdit(cfg.ai.anthropic_api_key)
        self.claude_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.claude_model = QLineEdit(cfg.ai.claude_model)
        self.gemini_key = QLineEdit(cfg.ai.gemini_api_key)
        self.gemini_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_model = QLineEdit(cfg.ai.gemini_model)
        self.openai_key = QLineEdit(cfg.ai.openai_api_key)
        self.openai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.openai_base = QLineEdit(cfg.ai.openai_base_url)
        self.openai_model = QLineEdit(cfg.ai.openai_model)
        self.ollama_url = QLineEdit(cfg.ai.ollama_url)
        self.ollama_model = QLineEdit(cfg.ai.ollama_model)
        self.tf_model = QLineEdit(cfg.ai.transformers_model)
        self.tf_embed = QLineEdit(cfg.ai.transformers_embed_model)
        self.rag_chk = QCheckBox("Automatically inject RAG project context into AI answers")
        self.rag_chk.setChecked(cfg.ai.use_rag_by_default)

        ai_form.addRow("Active AI Provider:", self.provider_combo)
        ai_form.addRow("Claude API Key:", self.claude_key)
        ai_form.addRow("Claude Model:", self.claude_model)
        ai_form.addRow("Gemini API Key:", self.gemini_key)
        ai_form.addRow("Gemini Model:", self.gemini_model)
        ai_form.addRow("OpenAI/Compat Key:", self.openai_key)
        ai_form.addRow("OpenAI Base URL:", self.openai_base)
        ai_form.addRow("OpenAI Model:", self.openai_model)
        ai_form.addRow("Ollama URL:", self.ollama_url)
        ai_form.addRow("Ollama Model:", self.ollama_model)
        ai_form.addRow("Transformers Model:", self.tf_model)
        ai_form.addRow("Transformers Embed:", self.tf_embed)
        ai_form.addRow("", self.rag_chk)
        tabs.addTab(ai_tab, "AI & RAG")

        # --- Tab 2: Voice & Audio Devices ---
        voice_tab = QWidget()
        voice_form = QFormLayout(voice_tab)
        devs = audio_devices.list_audio_devices()

        self.mic_combo = QComboBox()
        self.mic_combo.addItem("Windows Default Microphone", -1)
        for d in devs["inputs"]:
            self.mic_combo.addItem(f"[{d['id']}] {d['name']}", d["id"])
        idx_mic = self.mic_combo.findData(cfg.voice.input_device_id)
        if idx_mic >= 0:
            self.mic_combo.setCurrentIndex(idx_mic)

        self.spk_combo = QComboBox()
        self.spk_combo.addItem("Windows Default Speaker", -1)
        for d in devs["outputs"]:
            self.spk_combo.addItem(f"[{d['id']}] {d['name']}", d["id"])
        idx_spk = self.spk_combo.findData(cfg.voice.output_device_id)
        if idx_spk >= 0:
            self.spk_combo.setCurrentIndex(idx_spk)

        self.stt_combo = QComboBox()
        self.stt_combo.addItems(["auto", "system_speech", "transformers_whisper"])
        self.stt_combo.setCurrentText(cfg.voice.stt_backend)
        self.wake_word = QLineEdit(cfg.voice.wake_word)
        self.tts_enabled = QCheckBox("Enable Voice Output (TTS)")
        self.tts_enabled.setChecked(cfg.voice.tts_enabled)
        self.ssml_enabled = QCheckBox("Use SSML natural phrasing")
        self.ssml_enabled.setChecked(cfg.voice.use_ssml)
        self.tts_rate = QSpinBox()
        self.tts_rate.setRange(-10, 10)
        self.tts_rate.setValue(cfg.voice.tts_rate)

        voice_form.addRow("Connected Microphone:", self.mic_combo)
        voice_form.addRow("Connected Speaker:", self.spk_combo)
        voice_form.addRow("STT Engine:", self.stt_combo)
        voice_form.addRow("Wake Word:", self.wake_word)
        voice_form.addRow("Voice Rate (-10..10):", self.tts_rate)
        voice_form.addRow("", self.tts_enabled)
        voice_form.addRow("", self.ssml_enabled)
        tabs.addTab(voice_tab, "Voice & Audio")

        # --- Tab 3: Safety, Web & Email ---
        sys_tab = QWidget()
        sys_form = QFormLayout(sys_tab)
        self.user_name = QLineEdit(cfg.user_name)
        self.confirm_chk = QCheckBox("Require confirmation before settings changes, web actions, installs & file writes")
        self.confirm_chk.setChecked(cfg.require_confirmation)
        self.web_enabled = QCheckBox("Enable secure internet access (HTTPS + SSRF protection)")
        self.web_enabled.setChecked(cfg.web.enabled)
        self.https_only = QCheckBox("Enforce HTTPS-only requests")
        self.https_only.setChecked(cfg.web.https_only)
        self.email_addr = QLineEdit(cfg.email.email_address)
        self.email_pass = QLineEdit(cfg.email.app_password)
        self.email_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.smtp_host = QLineEdit(cfg.email.smtp_host)
        self.imap_host = QLineEdit(cfg.email.imap_host)

        sys_form.addRow("Your Name:", self.user_name)
        sys_form.addRow("", self.confirm_chk)
        sys_form.addRow("", self.web_enabled)
        sys_form.addRow("", self.https_only)
        sys_form.addRow("Email Address:", self.email_addr)
        sys_form.addRow("Email App Password:", self.email_pass)
        sys_form.addRow("SMTP Host:", self.smtp_host)
        sys_form.addRow("IMAP Host:", self.imap_host)
        tabs.addTab(sys_tab, "Safety, Web & Email")

        root.addWidget(tabs)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def apply_to_config(self) -> None:
        self.cfg.user_name = self.user_name.text().strip() or "Sir"
        self.cfg.ai.provider = self.provider_combo.currentText()
        self.cfg.ai.anthropic_api_key = self.claude_key.text().strip()
        self.cfg.ai.claude_model = self.claude_model.text().strip() or "claude-sonnet-4-5"
        self.cfg.ai.gemini_api_key = self.gemini_key.text().strip()
        self.cfg.ai.gemini_model = self.gemini_model.text().strip() or "gemini-2.5-flash"
        self.cfg.ai.openai_api_key = self.openai_key.text().strip()
        self.cfg.ai.openai_base_url = self.openai_base.text().strip() or "https://api.openai.com/v1"
        self.cfg.ai.openai_model = self.openai_model.text().strip() or "gpt-4o-mini"
        self.cfg.ai.ollama_url = self.ollama_url.text().strip() or "http://localhost:11434"
        self.cfg.ai.ollama_model = self.ollama_model.text().strip() or "qwen2.5-coder:7b"
        self.cfg.ai.transformers_model = self.tf_model.text().strip() or "Qwen/Qwen2.5-0.5B-Instruct"
        self.cfg.ai.transformers_embed_model = self.tf_embed.text().strip() or "sentence-transformers/all-MiniLM-L6-v2"
        self.cfg.ai.use_rag_by_default = self.rag_chk.isChecked()

        self.cfg.voice.input_device_id = int(self.mic_combo.currentData())
        self.cfg.voice.input_device_name = self.mic_combo.currentText()
        self.cfg.voice.output_device_id = int(self.spk_combo.currentData())
        self.cfg.voice.output_device_name = self.spk_combo.currentText()
        self.cfg.voice.stt_backend = self.stt_combo.currentText()
        self.cfg.voice.wake_word = self.wake_word.text().strip() or "ultron"
        self.cfg.voice.tts_enabled = self.tts_enabled.isChecked()
        self.cfg.voice.use_ssml = self.ssml_enabled.isChecked()
        self.cfg.voice.tts_rate = self.tts_rate.value()

        self.cfg.require_confirmation = self.confirm_chk.isChecked()
        self.cfg.web.enabled = self.web_enabled.isChecked()
        self.cfg.web.https_only = self.https_only.isChecked()
        self.cfg.email.email_address = self.email_addr.text().strip()
        self.cfg.email.app_password = self.email_pass.text().strip()
        self.cfg.email.smtp_host = self.smtp_host.text().strip() or "smtp.gmail.com"
        self.cfg.email.imap_host = self.imap_host.text().strip() or "imap.gmail.com"
        save_config(self.cfg)


class UltronWindow(QMainWindow):
    """Main ULTRON Voice & Chat Windows 11 Desktop Window."""

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.brain = UltronBrain(self.cfg)
        self.voice = VoiceEngine(self.cfg.voice, transformers_engine=self.brain.butler.llm.transformers)
        self.pending_action: PendingAction | None = None
        self._workers: list[TaskWorker] = []
        self._wake_worker: WakeWordWorker | None = None

        self.setWindowTitle("ULTRON — Windows 11 AI Butler & Multi-LLM Assistant")
        self.resize(1040, 760)
        self._build_ui()
        self._apply_styles()
        self._append_message(
            "ULTRON",
            f"Systems online, {self.cfg.user_name}. Ready for Windows 11 controls, secure web tasks, connected audio devices, RAG project assistance, Claude/Gemini/Ollama/Transformers, and voice control.",
        )

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(16, 16, 16, 16)
        main.setSpacing(10)

        header = QHBoxLayout()
        self.orb_label = QLabel("●")
        self.orb_label.setObjectName("OrbLabel")
        self.orb_label.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))

        title_col = QVBoxLayout()
        title = QLabel("ULTRON")
        title.setObjectName("TitleLabel")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.status_label = QLabel("ONLINE • WINDOWS 11 AI BUTLER")
        self.status_label.setObjectName("StatusLabel")
        title_col.addWidget(title)
        title_col.addWidget(self.status_label)

        self.wake_btn = QPushButton("Wake Word: OFF")
        self.wake_btn.setCheckable(True)
        self.wake_btn.clicked.connect(self._toggle_wake_mode)

        self.tts_btn = QPushButton("Voice: ON" if self.cfg.voice.tts_enabled else "Voice: OFF")
        self.tts_btn.setCheckable(True)
        self.tts_btn.setChecked(self.cfg.voice.tts_enabled)
        self.tts_btn.clicked.connect(self._toggle_tts)

        stop_spk_btn = QPushButton("Mute Speech")
        stop_spk_btn.clicked.connect(self.voice.stop_speaking)

        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self._open_settings)

        header.addWidget(self.orb_label)
        header.addLayout(title_col)
        header.addStretch()
        header.addWidget(self.wake_btn)
        header.addWidget(self.tts_btn)
        header.addWidget(stop_spk_btn)
        header.addWidget(settings_btn)
        main.addLayout(header)

        chips = QHBoxLayout()
        quick_actions = [
            ("Briefing", lambda: self._submit_text("daily briefing")),
            ("Audio Devices", lambda: self._submit_text("list audio devices")),
            ("System Health", lambda: self._submit_text("system health")),
            ("LLMs & RAG", lambda: self._submit_text("list llms")),
            ("Register Project...", self._pick_project_folder),
            ("Process Data...", self._pick_data_file),
            ("Screenshot", lambda: self._submit_text("take screenshot")),
        ]
        for label, cb in quick_actions:
            btn = QPushButton(label)
            btn.setObjectName("ChipBtn")
            btn.clicked.connect(cb)
            chips.addWidget(btn)
        main.addLayout(chips)

        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(True)
        self.chat_view.setObjectName("ChatView")
        main.addWidget(self.chat_view, stretch=1)

        self.confirm_panel = QWidget()
        self.confirm_panel.setObjectName("ConfirmPanel")
        confirm_layout = QHBoxLayout(self.confirm_panel)
        self.confirm_label = QLabel("")
        self.confirm_label.setWordWrap(True)
        self.confirm_yes = QPushButton("Confirm & Execute")
        self.confirm_yes.setObjectName("ConfirmYesBtn")
        self.confirm_yes.clicked.connect(self._confirm_pending)
        self.confirm_no = QPushButton("Cancel")
        self.confirm_no.clicked.connect(self._cancel_pending)
        confirm_layout.addWidget(self.confirm_label, stretch=1)
        confirm_layout.addWidget(self.confirm_yes)
        confirm_layout.addWidget(self.confirm_no)
        self.confirm_panel.hide()
        main.addWidget(self.confirm_panel)

        input_row = QHBoxLayout()
        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask ULTRON: 'daily briefing', 'search web ...', 'dark mode', 'ask claude ...', or press Mic...")
        self.input_box.returnPressed.connect(self._on_send_clicked)

        self.mic_btn = QPushButton("Mic (Speak)")
        self.mic_btn.setObjectName("MicBtn")
        self.mic_btn.clicked.connect(self._on_mic_clicked)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("SendBtn")
        self.send_btn.clicked.connect(self._on_send_clicked)

        input_row.addWidget(self.input_box, stretch=1)
        input_row.addWidget(self.mic_btn)
        input_row.addWidget(self.send_btn)
        main.addLayout(input_row)

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QDialog { background-color: #070b14; color: #e2e8f0; font-family: 'Segoe UI'; }
            #TitleLabel { color: #f8fafc; letter-spacing: 3px; }
            #StatusLabel { color: #38bdf8; font-size: 11px; letter-spacing: 1px; }
            #OrbLabel { color: #ef4444; padding-right: 6px; }
            #ChatView {
                background-color: #0b1120;
                border: 1px solid #1e293b;
                border-radius: 10px;
                padding: 12px;
                color: #e2e8f0;
                font-size: 13px;
            }
            QLineEdit, QComboBox, QSpinBox {
                background-color: #0f172a;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 8px 10px;
                color: #f8fafc;
                font-size: 13px;
            }
            QLineEdit:focus { border-color: #38bdf8; }
            QPushButton {
                background-color: #1e293b;
                color: #e2e8f0;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 8px 12px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #334155; }
            #ChipBtn { font-size: 12px; padding: 6px 10px; background-color: #0f172a; }
            #SendBtn { background-color: #0284c7; border-color: #38bdf8; color: #ffffff; }
            #SendBtn:hover { background-color: #0369a1; }
            #MicBtn { background-color: #991b1b; border-color: #ef4444; color: #ffffff; }
            #MicBtn:hover { background-color: #b91c1c; }
            #ConfirmPanel {
                background-color: #172554;
                border: 1px solid #38bdf8;
                border-radius: 8px;
                padding: 8px;
            }
            #ConfirmYesBtn { background-color: #15803d; border-color: #22c55e; color: #ffffff; }
            """
        )

    def _set_status(self, text: str, orb_color: str = "#ef4444") -> None:
        self.status_label.setText(text)
        self.orb_label.setStyleSheet(f"color: {orb_color};")

    def _append_message(self, sender: str, text: str) -> None:
        color = "#38bdf8" if sender == "ULTRON" else "#f87171"
        safe = html.escape(text).replace("\n", "<br>")
        block = (
            f'<div style="margin-bottom: 12px;">'
            f'<span style="color:{color}; font-weight:bold;">{html.escape(sender)}</span><br>'
            f'<span style="color:#e2e8f0; white-space:pre-wrap;">{safe}</span>'
            f"</div>"
        )
        self.chat_view.append(block)

    def _toggle_tts(self) -> None:
        self.cfg.voice.tts_enabled = self.tts_btn.isChecked()
        self.tts_btn.setText("Voice: ON" if self.cfg.voice.tts_enabled else "Voice: OFF")
        if not self.cfg.voice.tts_enabled:
            self.voice.stop_speaking()
        save_config(self.cfg)

    def _toggle_wake_mode(self) -> None:
        if self.wake_btn.isChecked():
            self.wake_btn.setText("Wake Word: ON")
            self._set_status(f"WAKE WORD ACTIVE ('{self.cfg.voice.wake_word}')", "#22c55e")
            self._wake_worker = WakeWordWorker(self.voice)
            self._wake_worker.command_heard.connect(self._submit_text)
            self._wake_worker.status_changed.connect(lambda s: self._set_status(s.upper(), "#22c55e"))
            self._wake_worker.start()
        else:
            self.wake_btn.setText("Wake Word: OFF")
            self.voice.stop_wake_loop()
            self._set_status("ONLINE • WINDOWS 11 AI BUTLER", "#ef4444")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to_config()
            self.tts_btn.setChecked(self.cfg.voice.tts_enabled)
            self.tts_btn.setText("Voice: ON" if self.cfg.voice.tts_enabled else "Voice: OFF")
            self._append_message("ULTRON", "Settings saved.")

    def _pick_project_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Folder to Register & Index")
        if folder:
            self._submit_text(f'register project "{folder}"')

    def _pick_data_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Dataset for ULTRON to Process",
            "",
            "Data Files (*.csv *.tsv *.json *.jsonl *.xlsx *.xls *.txt *.log);;All Files (*.*)",
        )
        if path:
            self._submit_text(f'process data "{path}"')

    def _on_send_clicked(self) -> None:
        text = self.input_box.text().strip()
        if not text:
            return
        self.input_box.clear()
        self._submit_text(text)

    def _submit_text(self, text: str) -> None:
        self._append_message("YOU", text)
        self._set_status("THINKING...", "#f59e0b")
        worker = TaskWorker(lambda: self.brain.process(text))
        worker.finished_with_result.connect(self._on_brain_response)
        worker.failed.connect(self._on_worker_error)
        self._track_worker(worker)
        worker.start()

    def _on_mic_clicked(self) -> None:
        self.mic_btn.setEnabled(False)
        self._set_status("LISTENING...", "#22c55e")
        worker = TaskWorker(self.voice.listen_once)
        worker.finished_with_result.connect(self._on_voice_heard)
        worker.failed.connect(self._on_worker_error)
        self._track_worker(worker)
        worker.start()

    def _on_voice_heard(self, res: ListenResult) -> None:
        self.mic_btn.setEnabled(True)
        if not res.ok:
            self._set_status("ONLINE • WINDOWS 11 AI BUTLER", "#ef4444")
            self._append_message("ULTRON", f"Voice input: {res.error}")
            return
        self._submit_text(res.text)

    def _on_brain_response(self, res: BrainResponse) -> None:
        self._append_message("ULTRON", res.reply)
        if res.pending_action is not None:
            self.pending_action = res.pending_action
            self.confirm_label.setText(f"Confirm: {res.pending_action.title}")
            self.confirm_panel.show()
            self._set_status("AWAITING CONFIRMATION", "#38bdf8")
        else:
            self.pending_action = None
            self.confirm_panel.hide()
            self._set_status("ONLINE • WINDOWS 11 AI BUTLER", "#ef4444")

        if res.speak_text and self.cfg.voice.tts_enabled:
            self._speak_async(res.speak_text)

    def _confirm_pending(self) -> None:
        action = self.pending_action
        if action is None:
            return
        self.confirm_panel.hide()
        self.pending_action = None
        self._set_status(f"EXECUTING: {action.title.upper()}", "#f59e0b")
        worker = TaskWorker(action.executor)
        worker.finished_with_result.connect(self._on_action_executed)
        worker.failed.connect(self._on_worker_error)
        self._track_worker(worker)
        worker.start()

    def _cancel_pending(self) -> None:
        self.pending_action = None
        self.confirm_panel.hide()
        self._set_status("ONLINE • WINDOWS 11 AI BUTLER", "#ef4444")
        self._append_message("ULTRON", "Action cancelled.")

    def _on_action_executed(self, result: dict[str, Any]) -> None:
        self._set_status("ONLINE • WINDOWS 11 AI BUTLER", "#ef4444")
        msg = result.get("message") or result.get("raw_output") or json.dumps(result, indent=2)
        self._append_message("ULTRON", str(msg))
        if self.cfg.voice.tts_enabled:
            self._speak_async("Action completed.")

    def _on_worker_error(self, err: str) -> None:
        self.mic_btn.setEnabled(True)
        self._set_status("ERROR • CHECK OUTPUT", "#ef4444")
        self._append_message("ULTRON", f"Error: {err}")

    def _speak_async(self, text: str) -> None:
        worker = TaskWorker(lambda: self.voice.speak(text))
        self._track_worker(worker)
        worker.start()

    def _track_worker(self, worker: TaskWorker) -> None:
        self._workers.append(worker)
        worker.finished.connect(lambda: self._cleanup_worker(worker))

    def _cleanup_worker(self, worker: TaskWorker) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def closeEvent(self, event: Any) -> None:
        self.voice.stop_wake_loop()
        self.voice.stop_speaking()
        if self._wake_worker is not None and self._wake_worker.isRunning():
            self._wake_worker.wait(1500)
        super().closeEvent(event)


def launch_gui() -> int:
    """Launch the ULTRON PySide6 Windows 11 desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)
    win = UltronWindow()
    win.show()
    return app.exec()
