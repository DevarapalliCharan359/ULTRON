"""PySide6 Windows 11 Dark HUD Desktop UI for ULTRON (Tray, Hotkey Ctrl+Alt+U, Sidebar, Streaming, Sources Dropdown)."""

from __future__ import annotations

import base64
import ctypes
import html
import json
import os
import re
import socket
import sys
import time
import urllib.parse
from typing import Any, Callable

from PySide6.QtCore import QAbstractNativeEventFilter, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ultron.config import UltronConfig, load_config, save_config
from ultron.core.brain import BrainResponse, UltronBrain
from ultron.core.safety import PendingAction
from ultron.core.voice import ListenResult, VoiceEngine
from ultron.skills import app_verifier, audio_devices, edge_browser, win11_settings
from ultron.ui.avatar_data import ULTRON_AVATAR_B64

_RAW_AVATAR_PM: QPixmap | None = None


def _get_raw_avatar_pixmap() -> QPixmap:
    global _RAW_AVATAR_PM
    if _RAW_AVATAR_PM is None:
        from pathlib import Path

        pm = QPixmap()
        asset_path = Path(__file__).resolve().with_name("assets") / "ultron_avatar.jpg"
        try:
            if asset_path.is_file():
                pm.load(str(asset_path))
            if pm.isNull():
                b64_clean = "".join(ULTRON_AVATAR_B64.split())
                pm.loadFromData(base64.b64decode(b64_clean), "JPG")
        except Exception:
            pass
        _RAW_AVATAR_PM = pm
    return _RAW_AVATAR_PM


def _load_ultron_avatar_pixmap(size: int = 52, ring_color: str = "#ef4444") -> QPixmap:
    """Render the Ultron portrait clipped to a crisp circle with a glowing status ring."""
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    src = _get_raw_avatar_pixmap()
    margin = 3
    inner = size - margin * 2
    if not src.isNull():
        scaled = src.scaled(
            inner,
            inner,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (scaled.width() - inner) // 2)
        sy = max(0, (scaled.height() - inner) // 2)
        cropped = scaled.copy(sx, sy, inner, inner)
        clip = QPainterPath()
        clip.addEllipse(margin, margin, inner, inner)
        painter.setClipPath(clip)
        painter.drawPixmap(margin, margin, cropped)
        painter.setClipping(False)
    else:
        grad = QRadialGradient(size / 2, size / 2, size / 2)
        grad.setColorAt(0.0, QColor("#38bdf8"))
        grad.setColorAt(0.5, QColor("#ef4444"))
        grad.setColorAt(1.0, QColor("#070b14"))
        painter.setBrush(grad)
        painter.drawEllipse(margin, margin, inner, inner)

    pen = QPen(QColor(ring_color))
    pen.setWidth(2)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(margin, margin, inner, inner)
    painter.end()
    return out


def _create_orb_icon() -> QIcon:
    """Create the ULTRON Windows taskbar & tray icon from the avatar."""
    return QIcon(_load_ultron_avatar_pixmap(64, "#ef4444"))


def _render_markdown_html(text: str) -> str:
    """Convert ULTRON Markdown responses into polished dark-HUD HTML."""
    code_blocks: list[str] = []

    def _stash_code(m: re.Match[str]) -> str:
        code_html = (
            '<pre style="background-color:#0f172a; border:1px solid #1e293b; '
            'border-radius:6px; padding:8px 10px; margin:6px 0; '
            'font-family:Consolas,monospace; font-size:12px; color:#bae6fd; white-space:pre-wrap;">'
            f"{html.escape(m.group(1).strip())}</pre>"
        )
        token = f"@@ULTRON_CODE_{len(code_blocks)}@@"
        code_blocks.append(code_html)
        return token

    working = re.sub(r"```(?:[a-zA-Z0-9_+-]+)?\n([\s\S]*?)```", _stash_code, text)
    safe = html.escape(working)

    safe = re.sub(
        r"(?m)^#{1,3}\s+(.+)$",
        r'<div style="color:#7dd3fc; font-weight:bold; font-size:14px; margin:6px 0 3px 0;">\1</div>',
        safe,
    )
    safe = re.sub(
        r"`([^`\n]+)`",
        r'<code style="background-color:#1e293b; color:#7dd3fc; padding:1px 5px; border-radius:4px; font-family:Consolas,monospace;">\1</code>',
        safe,
    )
    safe = re.sub(r"\*\*([^\*\n]+)\*\*", r'<b style="color:#f8fafc;">\1</b>', safe)
    safe = re.sub(r"(?<!\*)\*([^\*\n]+)\*(?!\*)", r'<i style="color:#94a3b8;">\1</i>', safe)
    safe = re.sub(r"(?m)^(\s*)[-*]\s+", r'\1<span style="color:#38bdf8;">•</span> ', safe)
    safe = re.sub(
        r"(https?://[^\s<\"']+)",
        lambda m: (
            f'<a href="{m.group(1).rstrip(".,)")}" style="color:#38bdf8;">'
            f'{m.group(1).rstrip(".,)")}</a>'
            + m.group(1)[len(m.group(1).rstrip(".,)")) :]
        ),
        safe,
    )
    safe = safe.replace("\n", "<br>")
    for idx, block_html in enumerate(code_blocks):
        safe = safe.replace(f"@@ULTRON_CODE_{idx}@@", block_html)
    return safe


class TaskWorker(QThread):
    """Runs any callable off the UI thread."""

    finished_with_result = Signal(object)
    chunk_received = Signal(str)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], pass_stream: bool = False) -> None:
        super().__init__()
        self._fn = fn
        self._pass_stream = pass_stream

    def run(self) -> None:
        try:
            res = self._fn(self.chunk_received.emit) if self._pass_stream else self._fn()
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


class IPCWakeThread(QThread):
    """Listens on localhost for single-instance ACTIVATE commands (e.g. AutoHotkey Ctrl+Alt+U)."""

    activate_requested = Signal()

    def __init__(self, port: int) -> None:
        super().__init__()
        self.port = port
        self._running = True
        self._srv: socket.socket | None = None

    def run(self) -> None:
        try:
            self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._srv.bind(("127.0.0.1", self.port))
            self._srv.listen(4)
            self._srv.settimeout(0.6)
        except OSError:
            return

        while self._running:
            try:
                conn, _ = self._srv.accept()
                with conn:
                    data = conn.recv(64)
                    if b"ACTIVATE" in data:
                        conn.sendall(b"OK\n")
                        self.activate_requested.emit()
            except socket.timeout:
                continue
            except OSError:
                break

    def stop(self) -> None:
        self._running = False
        if self._srv is not None:
            try:
                self._srv.close()
            except OSError:
                pass


class Win32HotkeyFilter(QAbstractNativeEventFilter):
    """Handles native WM_HOTKEY (Ctrl+Alt+U) events while ULTRON runs in Windows 11."""

    WM_HOTKEY = 0x0312

    def __init__(self, callback: Callable[[], None], hotkey_id: int = 1) -> None:
        super().__init__()
        self.callback = callback
        self.hotkey_id = hotkey_id

    def nativeEventFilter(self, eventType: Any, message: Any) -> tuple[bool, int]:
        if os.name == "nt" and bytes(eventType) == b"windows_generic_MSG":
            try:
                from ctypes import wintypes

                msg = wintypes.MSG.from_address(int(message))
                if msg.message == self.WM_HOTKEY and msg.wParam == self.hotkey_id:
                    self.callback()
                    return True, 0
            except Exception:
                pass
        return False, 0


class SettingsDialog(QDialog):
    """Settings modal for Multi-LLM, Transformers, Voice/Audio Devices, Tray/Hotkey, Web, and Email."""

    def __init__(self, cfg: UltronConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ULTRON Settings")
        self.setMinimumWidth(560)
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

        self.tts_backend_combo = QComboBox()
        self.tts_backend_combo.addItems(["auto", "system_speech", "edge_tts"])
        self.tts_backend_combo.setCurrentText(cfg.voice.tts_backend)
        self.edge_tts_voice = QLineEdit(cfg.voice.edge_tts_voice)

        self.stt_combo = QComboBox()
        self.stt_combo.addItems(["auto", "system_speech", "faster_whisper", "transformers_whisper"])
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
        voice_form.addRow("TTS Engine:", self.tts_backend_combo)
        voice_form.addRow("Neural Edge-TTS Voice:", self.edge_tts_voice)
        voice_form.addRow("STT Engine:", self.stt_combo)
        voice_form.addRow("Wake Word:", self.wake_word)
        voice_form.addRow("Voice Rate (-10..10):", self.tts_rate)
        voice_form.addRow("", self.tts_enabled)
        voice_form.addRow("", self.ssml_enabled)
        tabs.addTab(voice_tab, "Voice & Audio")

        # --- Tab 3: Safety, Tray, Web & Email ---
        sys_tab = QWidget()
        sys_form = QFormLayout(sys_tab)
        self.user_name = QLineEdit(cfg.user_name)
        self.confirm_chk = QCheckBox("Require confirmation before settings changes, downloads, installs & file writes")
        self.confirm_chk.setChecked(cfg.require_confirmation)
        self.tray_chk = QCheckBox("Minimize to Windows System Tray on close (Ctrl+Alt+U wakes ULTRON)")
        self.tray_chk.setChecked(cfg.butler.minimize_to_tray)
        self.proactive_chk = QCheckBox("Enable proactive system health notifications in tray")
        self.proactive_chk.setChecked(cfg.butler.proactive_alerts)
        self.compact_hotkey_chk = QCheckBox("Open in Compact Spotlight bar on Ctrl+Alt+U")
        self.compact_hotkey_chk.setChecked(cfg.butler.compact_on_hotkey)
        self.watch_dl_chk = QCheckBox("Auto-organize finished files in Downloads folder")
        self.watch_dl_chk.setChecked(cfg.butler.auto_watch_downloads)
        self.web_enabled = QCheckBox("Enable secure internet access (HTTPS + SSRF protection)")
        self.web_enabled.setChecked(cfg.web.enabled)
        self.https_only = QCheckBox("Enforce HTTPS-only requests")
        self.https_only.setChecked(cfg.web.https_only)
        self.use_edge_chk = QCheckBox("Open URLs & web fallbacks via Microsoft Edge profile")
        self.use_edge_chk.setChecked(cfg.web.use_edge_profile)
        self.edge_profile_edit = QLineEdit(cfg.web.edge_profile_path)
        self.email_addr = QLineEdit(cfg.email.email_address)
        self.email_pass = QLineEdit(cfg.email.app_password)
        self.email_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.smtp_host = QLineEdit(cfg.email.smtp_host)
        self.imap_host = QLineEdit(cfg.email.imap_host)
        privacy_lbl = QLabel("All API keys & passwords are encrypted at rest with Windows DPAPI.")
        privacy_lbl.setStyleSheet("color:#22c55e; font-size:11px;")

        sys_form.addRow("Your Name:", self.user_name)
        sys_form.addRow("", self.confirm_chk)
        sys_form.addRow("", self.tray_chk)
        sys_form.addRow("", self.proactive_chk)
        sys_form.addRow("", self.compact_hotkey_chk)
        sys_form.addRow("", self.watch_dl_chk)
        sys_form.addRow("", self.web_enabled)
        sys_form.addRow("", self.https_only)
        sys_form.addRow("", self.use_edge_chk)
        sys_form.addRow("Edge Profile Path:", self.edge_profile_edit)
        sys_form.addRow("Email Address:", self.email_addr)
        sys_form.addRow("Email App Password:", self.email_pass)
        sys_form.addRow("SMTP Host:", self.smtp_host)
        sys_form.addRow("IMAP Host:", self.imap_host)
        sys_form.addRow("Security:", privacy_lbl)
        tabs.addTab(sys_tab, "Butler, Web & Email")

        # --- Tab 4: MCP Servers ---
        mcp_tab = QWidget()
        mcp_layout = QVBoxLayout(mcp_tab)
        self.mcp_enabled = QCheckBox("Enable Model Context Protocol (MCP) tools")
        self.mcp_enabled.setChecked(cfg.mcp.enabled)
        mcp_hint = QLabel("MCP Servers JSON (name -> {\"command\":\"...\",\"args\":[...]} or {\"url\":\"https://...\"}):")
        mcp_hint.setWordWrap(True)
        self.mcp_json_edit = QTextEdit()
        self.mcp_json_edit.setPlainText(json.dumps(cfg.mcp.servers, indent=2))
        mcp_layout.addWidget(self.mcp_enabled)
        mcp_layout.addWidget(mcp_hint)
        mcp_layout.addWidget(self.mcp_json_edit)
        tabs.addTab(mcp_tab, "MCP Servers")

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
        self.cfg.voice.tts_backend = self.tts_backend_combo.currentText()
        self.cfg.voice.edge_tts_voice = self.edge_tts_voice.text().strip() or "en-US-AndrewMultilingualNeural"
        self.cfg.voice.stt_backend = self.stt_combo.currentText()
        self.cfg.voice.wake_word = self.wake_word.text().strip() or "ultron"
        self.cfg.voice.tts_enabled = self.tts_enabled.isChecked()
        self.cfg.voice.use_ssml = self.ssml_enabled.isChecked()
        self.cfg.voice.tts_rate = self.tts_rate.value()

        self.cfg.require_confirmation = self.confirm_chk.isChecked()
        self.cfg.butler.minimize_to_tray = self.tray_chk.isChecked()
        self.cfg.butler.proactive_alerts = self.proactive_chk.isChecked()
        self.cfg.butler.compact_on_hotkey = self.compact_hotkey_chk.isChecked()
        self.cfg.butler.auto_watch_downloads = self.watch_dl_chk.isChecked()
        self.cfg.web.enabled = self.web_enabled.isChecked()
        self.cfg.web.https_only = self.https_only.isChecked()
        self.cfg.web.use_edge_profile = self.use_edge_chk.isChecked()
        self.cfg.web.edge_profile_path = self.edge_profile_edit.text().strip() or self.cfg.web.edge_profile_path
        self.cfg.email.email_address = self.email_addr.text().strip()
        self.cfg.email.app_password = self.email_pass.text().strip()
        self.cfg.email.smtp_host = self.smtp_host.text().strip() or "smtp.gmail.com"
        self.cfg.email.imap_host = self.imap_host.text().strip() or "imap.gmail.com"
        self.cfg.mcp.enabled = self.mcp_enabled.isChecked()
        try:
            parsed_mcp = json.loads(self.mcp_json_edit.toPlainText().strip() or "{}")
            if isinstance(parsed_mcp, dict):
                self.cfg.mcp.servers = parsed_mcp
        except ValueError:
            pass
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
        self._force_quit = False
        self._last_reply = ""
        self._stream_chunks: list[str] = []
        self._hotkey_registered = False
        self._query_started_at: float = 0.0
        self._compact_mode = False
        self._normal_geometry: Any = None

        self._orb_icon = _create_orb_icon()
        self.setWindowIcon(self._orb_icon)
        self.setWindowTitle("ULTRON — Windows 11 AI Butler & Multi-LLM Assistant")
        self.resize(1160, 790)
        self.setAcceptDrops(True)

        self._build_ui()
        self._apply_styles()
        self._refresh_sidebar()
        self._setup_tray()
        self._start_ipc_and_hotkey()
        self._start_proactive_monitor()
        self.voice.warmup()

        self._append_message(
            "ULTRON",
            f"Systems online, {self.cfg.user_name}. Press `Ctrl+Alt+U` anytime to summon me. Ready for internet answers, Edge browsing, screen vision, connected audio devices, RAG projects, and Windows 11 automation.",
        )

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(12)

        # --- Left Butler Sidebar ---
        self.sidebar = QWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(245)
        sb_layout = QVBoxLayout(self.sidebar)
        sb_layout.setContentsMargins(12, 12, 12, 12)
        sb_layout.setSpacing(8)

        hero_box = QVBoxLayout()
        hero_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.side_avatar = QLabel()
        self.side_avatar.setPixmap(_load_ultron_avatar_pixmap(74, "#ef4444"))
        self.side_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_title = QLabel("ULTRON CORE")
        hero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_title.setStyleSheet("color:#f8fafc; font-weight:700; letter-spacing:2px; font-size:12px;")
        hero_badge = QLabel("CTRL+ALT+U • WIN11")
        hero_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_badge.setStyleSheet("color:#38bdf8; font-size:10px; letter-spacing:1px;")
        hero_box.addWidget(self.side_avatar)
        hero_box.addWidget(hero_title)
        hero_box.addWidget(hero_badge)
        sb_layout.addLayout(hero_box)

        new_chat_btn = QPushButton("+ New Chat")
        new_chat_btn.setObjectName("SendBtn")
        new_chat_btn.clicked.connect(self._new_chat)
        sb_layout.addWidget(new_chat_btn)

        self.active_proj_lbl = QLabel("Project: None")
        self.active_proj_lbl.setWordWrap(True)
        self.active_proj_lbl.setStyleSheet("color:#7dd3fc; font-size:11px; padding:4px;")
        sb_layout.addWidget(self.active_proj_lbl)

        sess_hdr = QLabel("Conversations")
        sess_hdr.setStyleSheet("color:#94a3b8; font-weight:bold; font-size:11px;")
        sb_layout.addWidget(sess_hdr)

        self.sessions_list = QListWidget()
        self.sessions_list.setObjectName("SideList")
        self.sessions_list.itemClicked.connect(self._on_session_clicked)
        sb_layout.addWidget(self.sessions_list, stretch=1)

        task_hdr = QLabel("Pending Tasks (double-click to finish)")
        task_hdr.setStyleSheet("color:#94a3b8; font-weight:bold; font-size:11px;")
        sb_layout.addWidget(task_hdr)

        self.tasks_list = QListWidget()
        self.tasks_list.setObjectName("SideList")
        self.tasks_list.itemDoubleClicked.connect(self._on_task_double_clicked)
        sb_layout.addWidget(self.tasks_list, stretch=1)

        outer.addWidget(self.sidebar)

        # --- Right Main HUD ---
        main = QVBoxLayout()
        main.setSpacing(10)

        header = QHBoxLayout()
        self.sidebar_btn = QPushButton("☰")
        self.sidebar_btn.setFixedWidth(38)
        self.sidebar_btn.setToolTip("Toggle Butler Sidebar")
        self.sidebar_btn.clicked.connect(self._toggle_sidebar)

        self.orb_label = QLabel()
        self.orb_label.setObjectName("OrbLabel")
        self.orb_label.setFixedSize(48, 48)
        self.orb_label.setPixmap(_load_ultron_avatar_pixmap(48, "#ef4444"))

        title_col = QVBoxLayout()
        title = QLabel("ULTRON")
        title.setObjectName("TitleLabel")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.status_label = QLabel("ONLINE • CTRL+ALT+U READY")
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

        copy_btn = QPushButton("Copy Reply")
        copy_btn.clicked.connect(self._copy_last_reply)

        self.compact_btn = QPushButton("Spotlight")
        self.compact_btn.setCheckable(True)
        self.compact_btn.setToolTip("Toggle Compact Spotlight Bar vs Full Butler HUD")
        self.compact_btn.clicked.connect(lambda checked: self.set_compact_mode(checked))

        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self._open_settings)

        header.addWidget(self.sidebar_btn)
        header.addWidget(self.orb_label)
        header.addLayout(title_col)
        header.addStretch()
        header.addWidget(self.wake_btn)
        header.addWidget(self.tts_btn)
        header.addWidget(stop_spk_btn)
        header.addWidget(copy_btn)
        header.addWidget(self.compact_btn)
        header.addWidget(settings_btn)
        main.addLayout(header)

        self.chips_bar = QWidget()
        chips = QHBoxLayout(self.chips_bar)
        chips.setContentsMargins(0, 0, 0, 0)
        quick_actions = [
            ("Briefing", lambda: self._submit_text("daily briefing")),
            ("Look at Screen", lambda: self._submit_text("look at my screen")),
            ("Clipboard AI", lambda: self._submit_text("analyze clipboard")),
            ("Audio Devices", lambda: self._submit_text("list audio devices")),
            ("Register Project...", self._pick_project_folder),
            ("Analyze File...", self._pick_any_file),
            ("Undo", lambda: self._submit_text("undo last action")),
            ("Setup Ctrl+Alt+U", lambda: self._submit_text("setup hotkey")),
        ]
        for label, cb in quick_actions:
            btn = QPushButton(label)
            btn.setObjectName("ChipBtn")
            btn.clicked.connect(cb)
            chips.addWidget(btn)
        main.addWidget(self.chips_bar)

        self.chat_view = QTextBrowser()
        self.chat_view.setOpenLinks(False)
        self.chat_view.anchorClicked.connect(self._on_link_clicked)
        self.chat_view.setObjectName("ChatView")
        main.addWidget(self.chat_view, stretch=1)

        self.stream_preview = QTextBrowser()
        self.stream_preview.setOpenLinks(False)
        self.stream_preview.setObjectName("StreamPreview")
        self.stream_preview.setMaximumHeight(200)
        self.stream_preview.hide()
        main.addWidget(self.stream_preview)

        # Collapsible / dropdown Sources bar
        self.sources_panel = QWidget()
        self.sources_panel.setObjectName("SourcesPanel")
        src_layout = QHBoxLayout(self.sources_panel)
        src_layout.setContentsMargins(8, 4, 8, 4)
        src_label = QLabel("Sources:")
        src_label.setStyleSheet("color: #94a3b8; font-weight: 600;")
        self.sources_combo = QComboBox()
        self.sources_combo.setMinimumWidth(360)
        self.sources_open_btn = QPushButton("Open in Edge")
        self.sources_open_btn.clicked.connect(self._open_selected_source)
        src_layout.addWidget(src_label)
        src_layout.addWidget(self.sources_combo, stretch=1)
        src_layout.addWidget(self.sources_open_btn)
        self.sources_panel.hide()
        main.addWidget(self.sources_panel)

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
        self.input_box.setPlaceholderText("Ask ULTRON anything, look at screen, open YouTube/apps, or press Mic...")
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

        outer.addLayout(main, stretch=1)

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QDialog { background-color: #050811; color: #e2e8f0; font-family: 'Segoe UI'; }
            #TitleLabel { color: #f8fafc; letter-spacing: 3px; }
            #StatusLabel { color: #38bdf8; font-size: 11px; letter-spacing: 1px; }
            #OrbLabel { padding-right: 4px; }
            #Sidebar {
                background-color: #0a101f;
                border: 1px solid #1e293b;
                border-radius: 12px;
            }
            #SideList {
                background-color: #060a14;
                border: 1px solid #1e293b;
                border-radius: 8px;
                color: #cbd5e1;
                font-size: 12px;
                padding: 4px;
            }
            #SideList::item { padding: 6px; border-radius: 5px; }
            #SideList::item:selected { background-color: #0284c7; color: #ffffff; }
            #ChatView, #StreamPreview {
                background-color: #090f1d;
                border: 1px solid #1e293b;
                border-radius: 12px;
                padding: 14px;
                color: #e2e8f0;
                font-size: 13px;
            }
            #StreamPreview { border-left: 3px solid #ef4444; background-color: #0d1527; }
            QLineEdit, QComboBox, QSpinBox {
                background-color: #0e1628;
                border: 1px solid #334155;
                border-radius: 9px;
                padding: 9px 12px;
                color: #f8fafc;
                font-size: 13px;
            }
            QComboBox QAbstractItemView {
                background-color: #0f172a;
                color: #e2e8f0;
                border: 1px solid #334155;
                selection-background-color: #0284c7;
                selection-color: #ffffff;
            }
            QLineEdit:focus { border-color: #ef4444; }
            QPushButton {
                background-color: #162033;
                color: #e2e8f0;
                border: 1px solid #2b3b55;
                border-radius: 8px;
                padding: 8px 12px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #23324d; border-color: #38bdf8; }
            #ChipBtn { font-size: 12px; padding: 6px 11px; border-radius: 14px; background-color: #0d1526; }
            #SendBtn { background-color: #b91c1c; border-color: #ef4444; color: #ffffff; }
            #SendBtn:hover { background-color: #dc2626; }
            #MicBtn { background-color: #0369a1; border-color: #38bdf8; color: #ffffff; }
            #MicBtn:hover { background-color: #0284c7; }
            #ConfirmPanel {
                background-color: #172554;
                border: 1px solid #38bdf8;
                border-radius: 10px;
                padding: 8px;
            }
            #SourcesPanel {
                background-color: #0a101f;
                border: 1px solid #1e293b;
                border-radius: 9px;
            }
            #ConfirmYesBtn { background-color: #15803d; border-color: #22c55e; color: #ffffff; }
            """
        )

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._orb_icon, self)
        self.tray.setToolTip("ULTRON AI Butler (Ctrl+Alt+U)")
        menu = QMenu()
        act_show = QAction("Show ULTRON (Ctrl+Alt+U)", self)
        act_show.triggered.connect(self.activate_from_tray)
        act_compact = QAction("Toggle Spotlight / Full HUD", self)
        act_compact.triggered.connect(lambda: (self.activate_from_tray(), self.set_compact_mode(not self._compact_mode)))
        act_brief = QAction("Daily Briefing", self)
        act_brief.triggered.connect(lambda: (self.activate_from_tray(), self._submit_text("daily briefing")))
        act_screen = QAction("Look at Screen", self)
        act_screen.triggered.connect(lambda: (self.activate_from_tray(), self._submit_text("look at my screen")))
        act_quit = QAction("Quit ULTRON", self)
        act_quit.triggered.connect(self._quit_completely)
        menu.addAction(act_show)
        menu.addAction(act_compact)
        menu.addAction(act_brief)
        menu.addAction(act_screen)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.activate_from_tray()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        self.tray.show()

    def _start_ipc_and_hotkey(self) -> None:
        self._ipc_thread = IPCWakeThread(self.cfg.butler.ipc_port)
        self._ipc_thread.activate_requested.connect(self.activate_from_tray)
        self._ipc_thread.start()

        if os.name == "nt":
            try:
                app = QApplication.instance()
                self._hotkey_filter = Win32HotkeyFilter(self.activate_from_tray, hotkey_id=1)
                if app is not None:
                    app.installNativeEventFilter(self._hotkey_filter)
                # MOD_ALT (0x1) | MOD_CONTROL (0x2) = 0x3, VK_U = 0x55
                ok = ctypes.windll.user32.RegisterHotKey(int(self.winId()), 1, 0x0003, 0x55)
                self._hotkey_registered = bool(ok)
            except Exception:
                self._hotkey_registered = False

    def _start_proactive_monitor(self) -> None:
        self._proactive_timer = QTimer(self)
        self._proactive_timer.setInterval(15 * 60 * 1000)
        self._proactive_timer.timeout.connect(self._check_proactive_health)
        self._proactive_timer.start()

        self._schedule_timer = QTimer(self)
        self._schedule_timer.setInterval(15 * 1000)
        self._schedule_timer.timeout.connect(self._tick_automations)
        self._schedule_timer.start()

    def _tick_automations(self) -> None:
        if not getattr(self, "_sched_busy", False):
            try:
                if self.brain.butler.memory.due_schedules():
                    self._sched_busy = True
                    worker = TaskWorker(self.brain.run_due_schedules)
                    worker.finished_with_result.connect(self._on_schedules_done)
                    worker.failed.connect(lambda _e: setattr(self, "_sched_busy", False))
                    self._track_worker(worker)
                    worker.start()
            except Exception:
                self._sched_busy = False

        if self.cfg.butler.auto_watch_downloads:
            try:
                from pathlib import Path

                dl = Path.home() / "Downloads"
                now = time.time()
                ready = [
                    p
                    for p in dl.iterdir()
                    if p.is_file()
                    and not p.name.startswith(".")
                    and p.suffix.lower() not in {".crdownload", ".part", ".tmp"}
                    and (now - p.stat().st_mtime) > 30
                ]
                if ready:
                    res = self.brain._exec_organize_downloads()
                    if res.get("moved", 0) > 0:
                        self._append_message("ULTRON", f"**[Downloads Watcher]** {res['message']}")
            except Exception:
                pass

    def _on_schedules_done(self, res: dict[str, Any]) -> None:
        self._sched_busy = False
        for item in res.get("ran", []):
            self._append_message("ULTRON", f"**[Scheduled: {item['title']}]**\n{item['message']}")
            if self.tray.isVisible():
                self.tray.showMessage(
                    f"ULTRON — {item['title']}",
                    item["message"][:200],
                    QSystemTrayIcon.MessageIcon.Information,
                    5000,
                )

    def _check_proactive_health(self) -> None:
        if not self.cfg.butler.proactive_alerts:
            return
        try:
            snap = app_verifier.system_health_snapshot()
            alerts: list[str] = []
            if snap["ram_percent"] >= 92:
                alerts.append(f"RAM usage high ({snap['ram_percent']}%)")
            if snap["c_free_gb"] <= 5.0:
                alerts.append(f"Drive C: low space ({snap['c_free_gb']} GB free)")
            if alerts and self.tray.isVisible():
                self.tray.showMessage("ULTRON System Alert", " • ".join(alerts), QSystemTrayIcon.MessageIcon.Warning, 5000)
        except Exception:
            pass

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if hasattr(self, "compact_btn"):
            self.compact_btn.setChecked(self._compact_mode)
            self.compact_btn.setText("Full HUD" if self._compact_mode else "Spotlight")
        if self._compact_mode:
            self._normal_geometry = self.geometry()
            self.sidebar.hide()
            self.chips_bar.hide()
            self.chat_view.setMaximumHeight(240)
            self.resize(780, 390)
            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                self.move(geo.center().x() - self.width() // 2, geo.top() + 80)
        else:
            self.sidebar.show()
            self.chips_bar.show()
            self.chat_view.setMaximumHeight(16777215)
            if self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)
            else:
                self.resize(1160, 790)

    def activate_from_tray(self) -> None:
        if self.cfg.butler.compact_on_hotkey and not self._compact_mode:
            self.set_compact_mode(True)
        self.showNormal()
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        self.raise_()
        self.activateWindow()
        self.input_box.setFocus()

    def _quit_completely(self) -> None:
        self._force_quit = True
        self.close()
        QApplication.quit()

    def _toggle_sidebar(self) -> None:
        self.sidebar.setVisible(not self.sidebar.isVisible())

    def _refresh_sidebar(self) -> None:
        proj = self.brain.butler.get_active_project()
        self.active_proj_lbl.setText(f"Project: {proj['name']}" if proj else "Project: None")

        self.sessions_list.clear()
        for sess in self.brain.butler.memory.list_sessions():
            item = QListWidgetItem(sess["title"])
            item.setData(Qt.ItemDataRole.UserRole, sess["id"])
            self.sessions_list.addItem(item)
            if sess["id"] == self.brain.session_id:
                self.sessions_list.setCurrentItem(item)

        self.tasks_list.clear()
        for t in self.brain.butler.memory.list_tasks(status="pending"):
            item = QListWidgetItem(f"#{t['id']} {t['title']}")
            item.setData(Qt.ItemDataRole.UserRole, t["id"])
            self.tasks_list.addItem(item)

    def _new_chat(self) -> None:
        title, ok = QInputDialog.getText(self, "New ULTRON Session", "Session title:", text="Work Session")
        if ok:
            self.brain.new_session(title or "New Chat")
            self.chat_view.clear()
            self._update_sources_panel([])
            self._refresh_sidebar()
            self._append_message("ULTRON", f"Started new session: **{title or 'New Chat'}**.")

    def _on_session_clicked(self, item: QListWidgetItem) -> None:
        sid = str(item.data(Qt.ItemDataRole.UserRole) or "default")
        self.brain.switch_session(sid)
        self.chat_view.clear()
        self._update_sources_panel([])
        msgs = self.brain.butler.memory.recent_messages(limit=30, session_id=sid)
        for m in msgs:
            sender = "YOU" if m["role"] == "user" else "ULTRON"
            self._append_message(sender, m["content"])

    def _on_task_double_clicked(self, item: QListWidgetItem) -> None:
        tid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if tid:
            done = self.brain.butler.memory.complete_task(tid)
            if done:
                self._refresh_sidebar()
                self._append_message("ULTRON", f"Completed task **#{done['id']}**: {done['title']}")

    def _set_status(self, text: str, orb_color: str = "#ef4444") -> None:
        self.status_label.setText(text)
        self.orb_label.setPixmap(_load_ultron_avatar_pixmap(48, orb_color))
        if hasattr(self, "side_avatar"):
            self.side_avatar.setPixmap(_load_ultron_avatar_pixmap(74, orb_color))

    def _append_message(self, sender: str, text: str) -> None:
        if sender == "ULTRON":
            self._last_reply = text
        is_ultron = sender == "ULTRON"
        color = "#ef4444" if is_ultron else "#38bdf8"
        card_bg = "#0d1527" if is_ultron else "#111b2e"
        rendered = _render_markdown_html(text)
        block = (
            f'<div style="background-color:{card_bg}; border-left:3px solid {color}; '
            f'padding:10px 12px; margin-bottom:12px; border-radius:6px; line-height:1.45;">'
            f'<span style="color:{color}; font-weight:bold; font-size:11px; letter-spacing:1px;">{html.escape(sender)}</span><br>'
            f'<span style="color:#e2e8f0;">{rendered}</span>'
            f"</div>"
        )
        self.chat_view.append(block)

    def _copy_last_reply(self) -> None:
        if self._last_reply:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(self._last_reply)
            self._set_status("COPIED LAST REPLY TO CLIPBOARD", "#22c55e")

    def _on_link_clicked(self, url: QUrl) -> None:
        edge_browser.open_url_in_edge(url.toString(), self.cfg.web)

    def _update_sources_panel(self, sources: list[str]) -> None:
        self.sources_combo.clear()
        clean = [s.strip() for s in sources if isinstance(s, str) and s.strip()]
        if not clean:
            self.sources_panel.hide()
            return
        self.sources_combo.addItem(f"Select a source ({len(clean)} available)...", "")
        for url in clean:
            host = urllib.parse.urlparse(url).hostname or url
            label = f"{host} — {url}"
            self.sources_combo.addItem(label, url)
            self.sources_combo.setItemData(self.sources_combo.count() - 1, url, Qt.ItemDataRole.ToolTipRole)
        self.sources_panel.show()

    def _open_selected_source(self) -> None:
        idx = self.sources_combo.currentIndex()
        url = self.sources_combo.itemData(idx)
        if not url and self.sources_combo.count() > 1:
            url = self.sources_combo.itemData(1)
        if isinstance(url, str) and url:
            edge_browser.open_url_in_edge(url, self.cfg.web)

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
            self._set_status("ONLINE • CTRL+ALT+U READY", "#ef4444")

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

    def _pick_any_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select File or Image for ULTRON to Analyze",
            "",
            "All Supported (*.pdf *.docx *.txt *.md *.py *.csv *.tsv *.json *.xlsx *.png *.jpg *.jpeg);;All Files (*.*)",
        )
        if path:
            self._submit_text(f'analyze file "{path}"')

    def dragEnterEvent(self, event: Any) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: Any) -> None:
        urls = event.mimeData().urls()
        if not urls:
            return
        for url in urls[:3]:
            local = url.toLocalFile()
            if local:
                self._submit_text(f'analyze file "{local}"')
        event.acceptProposedAction()

    def _on_send_clicked(self) -> None:
        text = self.input_box.text().strip()
        if not text:
            return
        self.input_box.clear()
        self._submit_text(text)

    def _submit_text(self, text: str) -> None:
        self._query_started_at = time.monotonic()
        self._append_message("YOU", text)
        self._set_status("THINKING...", "#f59e0b")
        self._stream_chunks.clear()
        self.stream_preview.clear()
        self.stream_preview.hide()
        worker = TaskWorker(lambda cb: self.brain.process(text, on_stream_chunk=cb), pass_stream=True)
        worker.chunk_received.connect(self._on_stream_chunk)
        worker.finished_with_result.connect(self._on_brain_response)
        worker.failed.connect(self._on_worker_error)
        self._track_worker(worker)
        worker.start()

    def _on_stream_chunk(self, chunk: str) -> None:
        self._stream_chunks.append(chunk)
        partial = "".join(self._stream_chunks)
        self.stream_preview.setHtml(
            '<span style="color:#ef4444; font-weight:bold; font-size:11px;">ULTRON (LIVE)</span><br>'
            + _render_markdown_html(partial)
        )
        if self.stream_preview.isHidden():
            self.stream_preview.show()
        sb = self.stream_preview.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
        self._set_status("STREAMING RESPONSE...", "#38bdf8")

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
            self._set_status("ONLINE • CTRL+ALT+U READY", "#ef4444")
            self._append_message("ULTRON", f"Voice input: {res.error}")
            return
        self._submit_text(res.text)

    def _on_brain_response(self, res: BrainResponse) -> None:
        self.stream_preview.hide()
        self.stream_preview.clear()
        elapsed = max(0.01, time.monotonic() - self._query_started_at) if self._query_started_at else 0.0
        speed_tag = f"{elapsed:.2f}s • " if elapsed > 0 else ""
        self._append_message("ULTRON", res.reply)
        self._update_sources_panel(res.sources)
        self._refresh_sidebar()
        if res.pending_action is not None:
            self.pending_action = res.pending_action
            self.confirm_label.setText(f"Confirm: {res.pending_action.title}")
            self.confirm_panel.show()
            self._set_status(f"AWAITING CONFIRMATION • {speed_tag}CTRL+ALT+U", "#38bdf8")
        else:
            self.pending_action = None
            self.confirm_panel.hide()
            self._set_status(f"ONLINE • {speed_tag}CTRL+ALT+U READY", "#ef4444")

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
        self._set_status("ONLINE • CTRL+ALT+U READY", "#ef4444")
        self._append_message("ULTRON", "Action cancelled.")

    def _on_action_executed(self, result: dict[str, Any]) -> None:
        self._set_status("ONLINE • CTRL+ALT+U READY", "#ef4444")
        self._update_sources_panel(list(result.get("sources") or []))
        self._refresh_sidebar()
        msg = result.get("message") or result.get("raw_output") or json.dumps(result, indent=2)
        self._append_message("ULTRON", str(msg))
        if self.cfg.voice.tts_enabled:
            self._speak_async("Action completed.")

    def _on_worker_error(self, err: str) -> None:
        self.stream_preview.hide()
        self.stream_preview.clear()
        self.mic_btn.setEnabled(True)
        self._set_status("ERROR • CHECK OUTPUT", "#ef4444")
        self._append_message("ULTRON", f"Error: {err}")

    def _speak_async(self, text: str) -> None:
        worker = TaskWorker(lambda: self.voice.speak_sentences(text))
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
        if self.cfg.butler.minimize_to_tray and not self._force_quit and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "ULTRON Active in Background",
                "Press Ctrl+Alt+U anytime to summon ULTRON.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
            return

        self.voice.shutdown()
        self._ipc_thread.stop()
        self._ipc_thread.wait(1000)
        if os.name == "nt" and self._hotkey_registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(int(self.winId()), 1)
            except Exception:
                pass
        if self._wake_worker is not None and self._wake_worker.isRunning():
            self._wake_worker.wait(1500)
        super().closeEvent(event)


def launch_gui() -> int:
    """Launch the ULTRON PySide6 Windows 11 desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    win = UltronWindow()
    win.show()
    return app.exec()
