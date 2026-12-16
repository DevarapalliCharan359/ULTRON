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

import psutil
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
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSlider,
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
                pm.loadFromData(base64.b64decode(b64_clean, validate=True), "JPG")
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
        lang = (m.group(1) or "").strip().lower()
        body = m.group(2).strip()
        if lang == "diff":
            diff_lines = []
            for raw_ln in body.splitlines():
                esc = html.escape(raw_ln)
                if raw_ln.startswith("+") and not raw_ln.startswith("+++"):
                    diff_lines.append(f'<span style="color:#4ade80;">{esc}</span>')
                elif raw_ln.startswith("-") and not raw_ln.startswith("---"):
                    diff_lines.append(f'<span style="color:#f87171;">{esc}</span>')
                elif raw_ln.startswith("@@"):
                    diff_lines.append(f'<span style="color:#38bdf8;">{esc}</span>')
                else:
                    diff_lines.append(esc)
            inner_html = "\n".join(diff_lines)
        else:
            inner_html = html.escape(body)
        code_html = (
            '<pre style="background-color:#0b1220; border:1px solid #1e293b; '
            'border-radius:8px; padding:10px 12px; margin:7px 0; '
            'font-family:Consolas,monospace; font-size:12px; color:#bae6fd; white-space:pre-wrap;">'
            f"{inner_html}</pre>"
        )
        token = f"@@ULTRON_CODE_{len(code_blocks)}@@"
        code_blocks.append(code_html)
        return token

    working = re.sub(r"```([a-zA-Z0-9_+-]*)\r?\n([\s\S]*?)```", _stash_code, text)
    safe = html.escape(working)

    safe = re.sub(
        r"(?m)^#{1,3}\s+(.+)$",
        r'<div style="color:#7dd3fc; font-weight:bold; font-size:14px; margin:7px 0 3px 0;">\1</div>',
        safe,
    )
    safe = re.sub(
        r"(?m)^&gt;\s+(.+)$",
        r'<div style="border-left:2px solid #334155; padding-left:8px; color:#94a3b8; margin:3px 0;">\1</div>',
        safe,
    )
    safe = re.sub(
        r"`([^`\n]+)`",
        r'<code style="background-color:#1e293b; color:#7dd3fc; padding:1px 6px; border-radius:4px; font-family:Consolas,monospace;">\1</code>',
        safe,
    )
    safe = re.sub(r"\*\*([^\*\n]+)\*\*", r'<b style="color:#f8fafc;">\1</b>', safe)
    safe = re.sub(r"(?<!\*)\*([^\*\n]+)\*(?!\*)", r'<i style="color:#94a3b8;">\1</i>', safe)
    safe = re.sub(r"(?m)^(\s*)[-*]\s+", r'\1<span style="color:#38bdf8;">•</span> ', safe)

    md_links: list[str] = []

    def _stash_md_link(m: re.Match[str]) -> str:
        lbl, href = m.group(1), m.group(2)
        tag = f'<a href="{href}" style="color:#38bdf8;">{lbl}</a>'
        tok = f"@@ULTRON_LINK_{len(md_links)}@@"
        md_links.append(tag)
        return tok

    safe = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s<>\")]+)\)", _stash_md_link, safe)
    safe = re.sub(
        r"(https?://(?:(?!&(?:gt|lt|quot);)[^\s<\"'])+)",
        lambda m: (
            f'<a href="{m.group(1).rstrip(".,)")}" style="color:#38bdf8;">'
            f'{m.group(1).rstrip(".,)")}</a>'
            + m.group(1)[len(m.group(1).rstrip(".,)")) :]
        ),
        safe,
    )
    for idx, link_html in enumerate(md_links):
        safe = safe.replace(f"@@ULTRON_LINK_{idx}@@", link_html)
    safe = safe.replace("\n", "<br>")
    for idx, block_html in enumerate(code_blocks):
        safe = safe.replace(f"@@ULTRON_CODE_{idx}@@", block_html)
    return safe


class TaskWorker(QThread):
    """Runs any callable off the UI thread with optional streaming chunks and goal progress events."""

    finished_with_result = Signal(object)
    chunk_received = Signal(str)
    progress_updated = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        fn: Callable[..., Any],
        pass_stream: bool = False,
        pass_progress: bool = False,
    ) -> None:
        super().__init__()
        self._fn = fn
        self._pass_stream = pass_stream
        self._pass_progress = pass_progress

    def run(self) -> None:
        try:
            if self._pass_stream and self._pass_progress:
                res = self._fn(self.chunk_received.emit, self.progress_updated.emit)
            elif self._pass_stream:
                res = self._fn(self.chunk_received.emit)
            elif self._pass_progress:
                res = self._fn(self.progress_updated.emit)
            else:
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

        try:
            while self._running:
                try:
                    conn, _ = self._srv.accept()
                    conn.settimeout(1.0)
                    with conn:
                        data = conn.recv(64)
                        if b"ACTIVATE" in data:
                            conn.sendall(b"OK\n")
                            self.activate_requested.emit()
                except socket.timeout:
                    continue
                except OSError:
                    break
        finally:
            if self._srv is not None:
                try:
                    self._srv.close()
                except OSError:
                    pass
                self._srv = None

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

    def validate_mcp_json(self) -> tuple[bool, str]:
        raw = self.mcp_json_edit.toPlainText().strip() or "{}"
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            return False, f"Invalid MCP Servers JSON: {exc}"
        if not isinstance(parsed, dict):
            return False, "MCP Servers JSON must be a JSON object mapping server names to configs."
        return True, ""

    def accept(self) -> None:
        ok, err = self.validate_mcp_json()
        if not ok:
            QMessageBox.warning(self, "Invalid MCP Servers JSON", err)
            return
        super().accept()

    def apply_to_config(self) -> None:
        self.cfg.user_name = self.user_name.text().strip() or "Sir"
        self.cfg.ai.provider = self.provider_combo.currentText()
        self.cfg.ai.anthropic_api_key = self.claude_key.text().strip()
        self.cfg.ai.claude_model = self.claude_model.text().strip() or "claude-sonnet-4-5"
        self.cfg.ai.gemini_api_key = self.gemini_key.text().strip()
        self.cfg.ai.gemini_model = self.gemini_model.text().strip() or "gemini-3.5-flash-lite"
        self.cfg.ai.openai_api_key = self.openai_key.text().strip()
        self.cfg.ai.openai_base_url = self.openai_base.text().strip() or "https://api.openai.com/v1"
        self.cfg.ai.openai_model = self.openai_model.text().strip() or "gpt-4o-mini"
        self.cfg.ai.ollama_url = self.ollama_url.text().strip() or "http://localhost:11434"
        self.cfg.ai.ollama_model = self.ollama_model.text().strip() or "qwen2.5-coder:7b"
        self.cfg.ai.transformers_model = self.tf_model.text().strip() or "Qwen/Qwen2.5-0.5B-Instruct"
        self.cfg.ai.transformers_embed_model = self.tf_embed.text().strip() or "sentence-transformers/all-MiniLM-L6-v2"
        self.cfg.ai.use_rag_by_default = self.rag_chk.isChecked()

        mic_data = self.mic_combo.currentData()
        self.cfg.voice.input_device_id = int(mic_data) if mic_data is not None else -1
        self.cfg.voice.input_device_name = self.mic_combo.currentText()
        spk_data = self.spk_combo.currentData()
        self.cfg.voice.output_device_id = int(spk_data) if spk_data is not None else -1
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
        self._last_stream_render: float = 0.0
        self._hotkey_registered = False
        self._query_started_at: float = 0.0
        self._compact_mode = False
        self._normal_geometry: Any = None

        self._orb_icon = _create_orb_icon()
        self.setWindowIcon(self._orb_icon)
        self.setWindowTitle("ULTRON — Autonomous AI Butler & Subconscious Command Center")
        self.resize(1340, 840)
        self.setAcceptDrops(True)

        self._build_ui()
        self._apply_styles()
        self._refresh_sidebar()
        self._refresh_inspector()
        self._setup_tray()
        self._start_ipc_and_hotkey()
        self._start_proactive_monitor()
        self.voice.warmup()
        self.butler_initial_greeting()

    def butler_initial_greeting(self) -> None:
        self._append_message(
            "ULTRON",
            f"Neural systems online, {self.cfg.user_name}. Autonomous Goal Runner, Subconscious Memory, live Web Surfing, Edge Profile, Audio Devices, and Windows 11 Controls are standing by. Toggle **⚡ Auto-Goal** for multi-step autonomous completion or press `Ctrl+Alt+U` anytime.",
        )

    def _build_left_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(250)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(12, 12, 12, 12)
        sb.setSpacing(8)

        hero_box = QVBoxLayout()
        hero_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.side_avatar = QLabel()
        self.side_avatar.setPixmap(_load_ultron_avatar_pixmap(76, "#ef4444"))
        self.side_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_title = QLabel("ULTRON CORE v2")
        hero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_title.setStyleSheet("color:#f8fafc; font-weight:700; letter-spacing:2px; font-size:12px;")
        hero_badge = QLabel("AUTONOMOUS • SUBCONSCIOUS")
        hero_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_badge.setStyleSheet("color:#38bdf8; font-size:10px; letter-spacing:1px;")
        hero_box.addWidget(self.side_avatar)
        hero_box.addWidget(hero_title)
        hero_box.addWidget(hero_badge)
        sb.addLayout(hero_box)

        new_chat_btn = QPushButton("+ New Session")
        new_chat_btn.setObjectName("SendBtn")
        new_chat_btn.clicked.connect(self._new_chat)
        sb.addWidget(new_chat_btn)

        prov_row = QHBoxLayout()
        prov_lbl = QLabel("Brain:")
        prov_lbl.setStyleSheet("color:#94a3b8; font-size:11px; font-weight:600;")
        self.quick_provider_combo = QComboBox()
        self.quick_provider_combo.addItems(["auto", "claude", "gemini", "openai", "ollama", "transformers", "offline"])
        self.quick_provider_combo.setCurrentText(self.cfg.ai.provider)
        self.quick_provider_combo.currentTextChanged.connect(self._on_quick_provider_changed)
        prov_row.addWidget(prov_lbl)
        prov_row.addWidget(self.quick_provider_combo, stretch=1)
        sb.addLayout(prov_row)

        proj_row = QHBoxLayout()
        self.active_proj_lbl = QLabel("Project: None")
        self.active_proj_lbl.setWordWrap(True)
        self.active_proj_lbl.setStyleSheet("color:#7dd3fc; font-size:11px;")
        proj_btn = QPushButton("Open")
        proj_btn.setFixedWidth(56)
        proj_btn.clicked.connect(self._pick_project_folder)
        proj_row.addWidget(self.active_proj_lbl, stretch=1)
        proj_row.addWidget(proj_btn)
        sb.addLayout(proj_row)

        sess_hdr = QLabel("Conversations")
        sess_hdr.setStyleSheet("color:#94a3b8; font-weight:bold; font-size:11px;")
        sb.addWidget(sess_hdr)

        self.sessions_list = QListWidget()
        self.sessions_list.setObjectName("SideList")
        self.sessions_list.itemClicked.connect(self._on_session_clicked)
        sb.addWidget(self.sessions_list, stretch=1)

        task_hdr = QLabel("Pending Tasks (double-click to finish)")
        task_hdr.setStyleSheet("color:#94a3b8; font-weight:bold; font-size:11px;")
        sb.addWidget(task_hdr)

        add_task_row = QHBoxLayout()
        self.quick_task_input = QLineEdit()
        self.quick_task_input.setPlaceholderText("Quick add task...")
        self.quick_task_input.returnPressed.connect(self._on_quick_add_task)
        add_task_btn = QPushButton("+")
        add_task_btn.setFixedWidth(34)
        add_task_btn.clicked.connect(self._on_quick_add_task)
        add_task_row.addWidget(self.quick_task_input, stretch=1)
        add_task_row.addWidget(add_task_btn)
        sb.addLayout(add_task_row)

        self.tasks_list = QListWidget()
        self.tasks_list.setObjectName("SideList")
        self.tasks_list.itemDoubleClicked.connect(self._on_task_double_clicked)
        sb.addWidget(self.tasks_list, stretch=1)
        return sidebar

    def _build_right_inspector(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("InspectorPanel")
        panel.setFixedWidth(315)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        hdr_row = QHBoxLayout()
        title = QLabel("NEURAL INSPECTOR")
        title.setStyleSheet("color:#f8fafc; font-weight:700; letter-spacing:1.5px; font-size:11px;")
        pulse_btn = QPushButton("Pulse")
        pulse_btn.setFixedWidth(60)
        pulse_btn.clicked.connect(lambda: (self.brain.butler.subconscious.pulse(), self._refresh_inspector()))
        hdr_row.addWidget(title)
        hdr_row.addStretch()
        hdr_row.addWidget(pulse_btn)
        layout.addLayout(hdr_row)

        tabs = QTabWidget()
        tabs.setObjectName("InspectorTabs")

        # Tab 1: Subconscious Mind
        sub_tab = QWidget()
        sub_l = QVBoxLayout(sub_tab)
        sub_l.setSpacing(6)
        feed_lbl = QLabel("Cognitive Stream")
        feed_lbl.setStyleSheet("color:#38bdf8; font-weight:600; font-size:11px;")
        self.sub_feed_list = QListWidget()
        self.sub_feed_list.setObjectName("SideList")
        mem_lbl = QLabel("Subconscious Memories (double-click forget)")
        mem_lbl.setStyleSheet("color:#f87171; font-weight:600; font-size:11px;")
        self.sub_mem_list = QListWidget()
        self.sub_mem_list.setObjectName("SideList")
        self.sub_mem_list.itemDoubleClicked.connect(self._on_sub_mem_double_clicked)

        teach_row = QHBoxLayout()
        self.teach_input = QLineEdit()
        self.teach_input.setPlaceholderText("Teach preference / fact...")
        self.teach_input.returnPressed.connect(self._on_teach_subconscious)
        teach_btn = QPushButton("Learn")
        teach_btn.setFixedWidth(62)
        teach_btn.clicked.connect(self._on_teach_subconscious)
        teach_row.addWidget(self.teach_input, stretch=1)
        teach_row.addWidget(teach_btn)

        sub_l.addWidget(feed_lbl)
        sub_l.addWidget(self.sub_feed_list, stretch=1)
        sub_l.addWidget(mem_lbl)
        sub_l.addWidget(self.sub_mem_list, stretch=1)
        sub_l.addLayout(teach_row)
        tabs.addTab(sub_tab, "Subconscious")

        # Tab 2: Autonomous Goals & Schedules
        goal_tab = QWidget()
        goal_l = QVBoxLayout(goal_tab)
        goal_l.setSpacing(6)
        g_lbl = QLabel("Autonomous Goal Runs")
        g_lbl.setStyleSheet("color:#38bdf8; font-weight:600; font-size:11px;")
        self.goals_list = QListWidget()
        self.goals_list.setObjectName("SideList")
        s_lbl = QLabel("Reminders & Schedules (double-click cancel)")
        s_lbl.setStyleSheet("color:#94a3b8; font-weight:600; font-size:11px;")
        self.scheds_list = QListWidget()
        self.scheds_list.setObjectName("SideList")
        self.scheds_list.itemDoubleClicked.connect(self._on_sched_double_clicked)

        rem_row = QHBoxLayout()
        self.quick_rem_input = QLineEdit()
        self.quick_rem_input.setPlaceholderText("e.g. remind me in 10m to stretch")
        self.quick_rem_input.returnPressed.connect(self._on_quick_schedule)
        rem_btn = QPushButton("Add")
        rem_btn.setFixedWidth(54)
        rem_btn.clicked.connect(self._on_quick_schedule)
        rem_row.addWidget(self.quick_rem_input, stretch=1)
        rem_row.addWidget(rem_btn)

        goal_l.addWidget(g_lbl)
        goal_l.addWidget(self.goals_list, stretch=1)
        goal_l.addWidget(s_lbl)
        goal_l.addWidget(self.scheds_list, stretch=1)
        goal_l.addLayout(rem_row)
        tabs.addTab(goal_tab, "Goals & Timers")

        # Tab 3: Windows 11 Quick Controls
        tabs.addTab(self._build_win11_controls_tab(), "Win11 Deck")

        layout.addWidget(tabs, stretch=1)
        return panel

    def _build_win11_controls_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        container = QWidget()
        col = QVBoxLayout(container)
        col.setSpacing(10)

        vol_hdr = QLabel("Master Volume")
        vol_hdr.setStyleSheet("color:#7dd3fc; font-weight:600; font-size:11px;")
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(50)
        self.vol_slider.sliderReleased.connect(lambda: self._submit_text(f"set volume to {self.vol_slider.value()}%"))

        br_hdr = QLabel("Display Brightness")
        br_hdr.setStyleSheet("color:#7dd3fc; font-weight:600; font-size:11px;")
        self.bright_slider = QSlider(Qt.Orientation.Horizontal)
        self.bright_slider.setRange(10, 100)
        self.bright_slider.setValue(75)
        self.bright_slider.sliderReleased.connect(lambda: self._submit_text(f"set brightness to {self.bright_slider.value()}%"))

        col.addWidget(vol_hdr)
        col.addWidget(self.vol_slider)
        col.addWidget(br_hdr)
        col.addWidget(self.bright_slider)

        grid = QGridLayout()
        grid.setSpacing(6)
        deck_buttons = [
            ("Dark Mode", "dark mode"),
            ("Light Mode", "light mode"),
            ("Play / Pause", "play pause"),
            ("Next Track", "next track"),
            ("Mute Audio", "mute"),
            ("Unmute Audio", "unmute"),
            ("Screenshot", "take screenshot"),
            ("Open Windows", "list open windows"),
            ("Flush DNS", "flush dns"),
            ("Net Status", "network status"),
            ("Organize DL", "organize downloads"),
            ("Edge Tabs", "list edge tabs"),
            ("MCP Servers", "list mcp servers"),
            ("Audit Log", "action history"),
        ]
        for idx, (lbl, cmd) in enumerate(deck_buttons):
            b = QPushButton(lbl)
            b.setObjectName("DeckBtn")
            b.clicked.connect(lambda _=False, c=cmd: self._submit_text(c))
            grid.addWidget(b, idx // 2, idx % 2)
        col.addLayout(grid)
        col.addStretch()
        scroll.setWidget(container)
        return scroll

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        self.sidebar = self._build_left_sidebar()
        outer.addWidget(self.sidebar)

        # --- Center Main Neural HUD ---
        main = QVBoxLayout()
        main.setSpacing(9)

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

        self.telemetry_pill = QLabel("CPU --% • RAM --% • C: --GB")
        self.telemetry_pill.setObjectName("TelemetryPill")

        self.wake_btn = QPushButton("Wake: OFF")
        self.wake_btn.setCheckable(True)
        self.wake_btn.clicked.connect(self._toggle_wake_mode)

        self.tts_btn = QPushButton("Voice: ON" if self.cfg.voice.tts_enabled else "Voice: OFF")
        self.tts_btn.setCheckable(True)
        self.tts_btn.setChecked(self.cfg.voice.tts_enabled)
        self.tts_btn.clicked.connect(self._toggle_tts)

        stop_spk_btn = QPushButton("Mute")
        stop_spk_btn.clicked.connect(self.voice.stop_speaking)

        copy_btn = QPushButton("Copy")
        copy_btn.clicked.connect(self._copy_last_reply)

        self.compact_btn = QPushButton("Spotlight")
        self.compact_btn.setCheckable(True)
        self.compact_btn.setToolTip("Toggle Compact Spotlight Bar vs Full Butler HUD")
        self.compact_btn.clicked.connect(lambda checked: self.set_compact_mode(checked))

        self.inspector_btn = QPushButton("Inspector")
        self.inspector_btn.setCheckable(True)
        self.inspector_btn.setChecked(True)
        self.inspector_btn.clicked.connect(lambda c: self.inspector.setVisible(c))

        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self._open_settings)

        header.addWidget(self.sidebar_btn)
        header.addWidget(self.orb_label)
        header.addLayout(title_col)
        header.addStretch()
        header.addWidget(self.telemetry_pill)
        header.addWidget(self.wake_btn)
        header.addWidget(self.tts_btn)
        header.addWidget(stop_spk_btn)
        header.addWidget(copy_btn)
        header.addWidget(self.compact_btn)
        header.addWidget(self.inspector_btn)
        header.addWidget(settings_btn)
        main.addLayout(header)

        self.chips_bar = QWidget()
        chips = QHBoxLayout(self.chips_bar)
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(6)
        quick_actions = [
            ("Briefing", lambda: self._submit_text("daily briefing")),
            ("Screen AI", lambda: self._submit_text("look at my screen")),
            ("Clipboard AI", lambda: self._submit_text("analyze clipboard")),
            ("Subconscious", lambda: self._submit_text("subconscious status")),
            ("VS Code", lambda: self._submit_text("open project in vscode")),
            ("Audio", lambda: self._submit_text("list audio devices")),
            ("Undo", lambda: self._submit_text("undo last action")),
        ]
        for label, cb in quick_actions:
            btn = QPushButton(label)
            btn.setObjectName("ChipBtn")
            btn.clicked.connect(cb)
            chips.addWidget(btn)
        main.addWidget(self.chips_bar)

        # Quick Mission Launch Cards
        self.welcome_cards = QWidget()
        cards_row = QHBoxLayout(self.welcome_cards)
        cards_row.setContentsMargins(0, 0, 0, 0)
        cards_row.setSpacing(8)
        starter_missions = [
            ("⚡ Research & Save Report", "Research latest AI agents & save summary report", "run task research latest AI agents breakthroughs and save a report"),
            ("🛠 Check Health & Tasks", "Audit Windows 11 health + pending tasks", "check system health and then list tasks"),
            ("🧠 What Do You Know?", "Inspect subconscious learned preferences & memory", "subconscious status"),
            ("🌐 Open Edge Tabs", "Inspect active Edge browser tabs via CDP", "list edge tabs"),
        ]
        for title_c, tip_c, prompt_c in starter_missions:
            card_btn = QPushButton(title_c)
            card_btn.setObjectName("MissionCard")
            card_btn.setToolTip(tip_c)
            card_btn.clicked.connect(lambda _=False, p=prompt_c: self._submit_text(p))
            cards_row.addWidget(card_btn, stretch=1)
        main.addWidget(self.welcome_cards)

        # Live Autonomous Goal Execution Tracker
        self.goal_progress_card = QWidget()
        self.goal_progress_card.setObjectName("GoalProgressCard")
        gp_l = QVBoxLayout(self.goal_progress_card)
        gp_l.setContentsMargins(10, 8, 10, 8)
        self.goal_progress_lbl = QLabel("Autonomous Execution")
        self.goal_progress_lbl.setWordWrap(True)
        self.goal_progress_lbl.setStyleSheet("color:#bae6fd; font-size:12px;")
        gp_l.addWidget(self.goal_progress_lbl)
        self.goal_progress_card.hide()
        main.addWidget(self.goal_progress_card)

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

        self.sources_panel = QWidget()
        self.sources_panel.setObjectName("SourcesPanel")
        src_layout = QHBoxLayout(self.sources_panel)
        src_layout.setContentsMargins(8, 4, 8, 4)
        src_label = QLabel("Sources:")
        src_label.setStyleSheet("color: #94a3b8; font-weight: 600;")
        self.sources_combo = QComboBox()
        self.sources_combo.setMinimumWidth(320)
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
        attach_btn = QPushButton("+ File")
        attach_btn.setToolTip("Attach or drag-and-drop PDF, DOCX, CSV, Code, or Image")
        attach_btn.clicked.connect(self._pick_any_file)

        self.goal_mode_btn = QPushButton("⚡ Auto-Goal")
        self.goal_mode_btn.setObjectName("GoalModeBtn")
        self.goal_mode_btn.setCheckable(True)
        self.goal_mode_btn.setToolTip("When enabled, ULTRON plans & runs multi-step tools autonomously to complete your goal")
        self.goal_mode_btn.toggled.connect(self._on_goal_mode_toggled)

        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask anything, drop a file, or toggle ⚡ Auto-Goal to complete multi-step missions...")
        self.input_box.returnPressed.connect(self._on_send_clicked)

        self.mic_btn = QPushButton("Mic")
        self.mic_btn.setObjectName("MicBtn")
        self.mic_btn.clicked.connect(self._on_mic_clicked)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("SendBtn")
        self.send_btn.clicked.connect(self._on_send_clicked)

        input_row.addWidget(attach_btn)
        input_row.addWidget(self.goal_mode_btn)
        input_row.addWidget(self.input_box, stretch=1)
        input_row.addWidget(self.mic_btn)
        input_row.addWidget(self.send_btn)
        main.addLayout(input_row)

        outer.addLayout(main, stretch=1)

        self.inspector = self._build_right_inspector()
        outer.addWidget(self.inspector)

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QDialog { background-color: #050811; color: #e2e8f0; font-family: 'Segoe UI'; }
            #TitleLabel { color: #f8fafc; letter-spacing: 3px; }
            #StatusLabel { color: #38bdf8; font-size: 11px; letter-spacing: 1px; }
            #TelemetryPill {
                background-color: #0b1324;
                border: 1px solid #1e293b;
                border-radius: 12px;
                padding: 5px 10px;
                color: #7dd3fc;
                font-size: 11px;
                font-weight: 600;
            }
            #OrbLabel { padding-right: 4px; }
            #Sidebar, #InspectorPanel {
                background-color: #090f1d;
                border: 1px solid #1e293b;
                border-radius: 14px;
            }
            #SideList {
                background-color: #060a14;
                border: 1px solid #1e293b;
                border-radius: 9px;
                color: #cbd5e1;
                font-size: 12px;
                padding: 4px;
            }
            #SideList::item { padding: 6px; border-radius: 5px; }
            #SideList::item:selected { background-color: #0284c7; color: #ffffff; }
            #ChatView, #StreamPreview {
                background-color: #080e1b;
                border: 1px solid #1e293b;
                border-radius: 14px;
                padding: 14px;
                color: #e2e8f0;
                font-size: 13px;
            }
            #StreamPreview { border-left: 3px solid #ef4444; background-color: #0d1527; }
            #GoalProgressCard {
                background-color: #0c1930;
                border: 1px solid #0284c7;
                border-left: 4px solid #38bdf8;
                border-radius: 10px;
            }
            #MissionCard {
                background-color: #0b1426;
                border: 1px solid #1e3a5f;
                border-radius: 10px;
                padding: 8px 10px;
                font-size: 11px;
                color: #bae6fd;
                text-align: left;
            }
            #MissionCard:hover { background-color: #12213d; border-color: #38bdf8; color: #ffffff; }
            QLineEdit, QComboBox, QSpinBox, QTextEdit {
                background-color: #0d1527;
                border: 1px solid #334155;
                border-radius: 9px;
                padding: 7px 11px;
                color: #f8fafc;
                font-size: 12px;
            }
            QComboBox QAbstractItemView {
                background-color: #0f172a;
                color: #e2e8f0;
                border: 1px solid #334155;
                selection-background-color: #0284c7;
                selection-color: #ffffff;
            }
            QLineEdit:focus, QTextEdit:focus { border-color: #ef4444; }
            QPushButton {
                background-color: #162033;
                color: #e2e8f0;
                border: 1px solid #2b3b55;
                border-radius: 8px;
                padding: 7px 11px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton:hover { background-color: #23324d; border-color: #38bdf8; }
            QPushButton:checked { background-color: #1e3a5f; border-color: #38bdf8; color: #ffffff; }
            #ChipBtn { font-size: 11px; padding: 5px 10px; border-radius: 13px; background-color: #0c1526; }
            #DeckBtn { font-size: 11px; padding: 7px 8px; border-radius: 8px; background-color: #0e182c; }
            #SendBtn { background-color: #b91c1c; border-color: #ef4444; color: #ffffff; }
            #SendBtn:hover { background-color: #dc2626; }
            #MicBtn { background-color: #0369a1; border-color: #38bdf8; color: #ffffff; }
            #MicBtn:hover { background-color: #0284c7; }
            #GoalModeBtn:checked { background-color: #7c2d12; border-color: #f97316; color: #ffedd5; }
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
            QTabWidget::pane { border: 1px solid #1e293b; border-radius: 8px; background-color: #070c17; padding: 6px; }
            QTabBar::tab {
                background-color: #0d1527;
                color: #94a3b8;
                padding: 6px 10px;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 2px;
                font-size: 11px;
                font-weight: 600;
            }
            QTabBar::tab:selected { background-color: #16233b; color: #38bdf8; border-bottom: 2px solid #ef4444; }
            QScrollBar:vertical { background: #050811; width: 8px; border-radius: 4px; }
            QScrollBar::handle:vertical { background: #293855; border-radius: 4px; min-height: 24px; }
            QScrollBar::handle:vertical:hover { background: #38bdf8; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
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

        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(5000)
        self._telemetry_timer.timeout.connect(self._refresh_telemetry)
        self._telemetry_timer.start()
        self._refresh_telemetry()

        self._schedule_timer = QTimer(self)
        self._schedule_timer.setInterval(15 * 1000)
        self._schedule_timer.timeout.connect(self._tick_automations)
        self._schedule_timer.start()

    def _refresh_telemetry(self) -> None:
        try:
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory().percent
            sys_drive = (os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else "/"
            disk_gb = round(psutil.disk_usage(sys_drive).free / (1024**3), 1)
            self.telemetry_pill.setText(f"CPU {cpu:.0f}% • RAM {ram:.0f}% • Disk: {disk_gb}GB")
        except Exception:
            pass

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

        if not getattr(self, "_pulse_busy", False):
            self._pulse_busy = True
            pw = TaskWorker(self.brain.butler.subconscious.pulse)
            pw.finished_with_result.connect(lambda _r: (setattr(self, "_pulse_busy", False), self._refresh_inspector()))
            pw.failed.connect(lambda _e: setattr(self, "_pulse_busy", False))
            self._track_worker(pw)
            pw.start()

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
                drv = snap.get("drive", "C:")
                alerts.append(f"Drive {drv} low space ({snap['c_free_gb']} GB free)")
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
            self.inspector.hide()
            self.chips_bar.hide()
            self.welcome_cards.hide()
            self.chat_view.setMaximumHeight(240)
            self.resize(800, 395)
            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                self.move(geo.center().x() - self.width() // 2, geo.top() + 80)
        else:
            self.sidebar.show()
            if hasattr(self, "inspector_btn") and self.inspector_btn.isChecked():
                self.inspector.show()
            self.chips_bar.show()
            self.welcome_cards.show()
            self.chat_view.setMaximumHeight(16777215)
            if self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)
            else:
                self.resize(1340, 840)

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

        if hasattr(self, "quick_provider_combo"):
            self.quick_provider_combo.blockSignals(True)
            self.quick_provider_combo.setCurrentText(self.cfg.ai.provider)
            self.quick_provider_combo.blockSignals(False)

    def _refresh_inspector(self) -> None:
        if hasattr(self, "sub_feed_list"):
            self.sub_feed_list.clear()
            for ev in self.brain.butler.memory.list_subconscious_feed(limit=18):
                self.sub_feed_list.addItem(f"[{ev['category']}] {ev['message']}")

        if hasattr(self, "sub_mem_list"):
            self.sub_mem_list.clear()
            for m in self.brain.butler.memory.list_subconscious(limit=20):
                it = QListWidgetItem(f"#{m['id']} [{m['kind']}] {m['fact']}")
                it.setData(Qt.ItemDataRole.UserRole, m["id"])
                self.sub_mem_list.addItem(it)

        if hasattr(self, "goals_list"):
            self.goals_list.clear()
            for g in self.brain.butler.memory.list_goal_runs(limit=12):
                self.goals_list.addItem(f"[{g['status']}] {g['goal'][:70]} ({len(g['steps'])} steps)")

        if hasattr(self, "scheds_list"):
            self.scheds_list.clear()
            for s in self.brain.butler.memory.list_schedules():
                it = QListWidgetItem(f"#{s['id']} {s['name']} @ {s['run_at']}")
                it.setData(Qt.ItemDataRole.UserRole, s["id"])
                self.scheds_list.addItem(it)

    def _on_quick_provider_changed(self, provider: str) -> None:
        self.cfg.ai.provider = provider
        save_config(self.cfg)
        self._set_status(f"AI BACKEND: {provider.upper()}", "#38bdf8")

    def _on_quick_add_task(self) -> None:
        title = self.quick_task_input.text().strip()
        if not title:
            return
        self.quick_task_input.clear()
        self.brain.butler.memory.add_task(title, project_name=self.cfg.butler.active_project)
        self._refresh_sidebar()

    def _on_sub_mem_double_clicked(self, item: QListWidgetItem) -> None:
        mid = item.data(Qt.ItemDataRole.UserRole)
        if mid is not None:
            self.brain.butler.memory.forget_subconscious(int(mid))
            self._refresh_inspector()

    def _on_teach_subconscious(self) -> None:
        txt = self.teach_input.text().strip()
        if not txt:
            return
        self.teach_input.clear()
        self.brain.butler.subconscious.learn_fact(txt, kind="preference", topic="user_taught")
        self._refresh_inspector()

    def _on_sched_double_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid is not None:
            self.brain.butler.memory.delete_schedule(int(sid))
            self._refresh_inspector()

    def _on_quick_schedule(self) -> None:
        txt = self.quick_rem_input.text().strip()
        if not txt:
            return
        self.quick_rem_input.clear()
        self._submit_text(txt)

    def _on_goal_mode_toggled(self, active: bool) -> None:
        if active:
            self.input_box.setPlaceholderText("⚡ AUTONOMOUS GOAL MODE: Describe any multi-step mission to complete...")
        else:
            self.input_box.setPlaceholderText("Ask anything, drop a file, or toggle ⚡ Auto-Goal to complete multi-step missions...")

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
        raw = url.toString().strip()
        if not raw or not raw.lower().startswith(("http://", "https://")):
            self._set_status("Blocked empty or non-HTTP(S) link", "#ef4444")
            return
        res = edge_browser.open_url_in_edge(raw, self.cfg.web)
        if not res.get("ok"):
            self._set_status(res.get("message", "Could not open link in Edge"), "#ef4444")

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
            existing = getattr(self, "_wake_worker", None)
            if existing is not None and existing.isRunning():
                self.voice.stop_wake_loop()
                existing.wait(500)
                if existing.isRunning():
                    self._set_status(f"WAKE WORD ACTIVE ('{self.cfg.voice.wake_word}')", "#22c55e")
                    return
            self.wake_btn.setText("Wake Word: ON")
            self._set_status(f"WAKE WORD ACTIVE ('{self.cfg.voice.wake_word}')", "#22c55e")
            self._wake_worker = WakeWordWorker(self.voice)
            self._wake_worker.command_heard.connect(self._submit_text)
            self._wake_worker.status_changed.connect(lambda s: self._set_status(s.upper(), "#22c55e"))
            self._wake_worker.start()
        else:
            self.wake_btn.setText("Wake Word: OFF")
            self.voice.stop_wake_loop()
            existing = getattr(self, "_wake_worker", None)
            if existing is not None and existing.isRunning():
                existing.wait(500)
            self._set_status("ONLINE • CTRL+ALT+U READY", "#ef4444")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to_config()
            self.tts_btn.setChecked(self.cfg.voice.tts_enabled)
            self.tts_btn.setText("Voice: ON" if self.cfg.voice.tts_enabled else "Voice: OFF")
            if hasattr(self, "quick_provider_combo"):
                self.quick_provider_combo.blockSignals(True)
                self.quick_provider_combo.setCurrentText(self.cfg.ai.provider)
                self.quick_provider_combo.blockSignals(False)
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
        auto_mode = bool(hasattr(self, "goal_mode_btn") and self.goal_mode_btn.isChecked())
        self._set_status("AUTONOMOUS PLANNING..." if auto_mode else "THINKING...", "#f59e0b")
        self._stream_chunks.clear()
        self._last_stream_render = 0.0
        self.stream_preview.clear()
        self.stream_preview.hide()
        self.goal_progress_card.hide()
        worker = TaskWorker(
            lambda cb, prog: self.brain.process(
                text, on_stream_chunk=cb, on_progress=prog, autonomous=auto_mode
            ),
            pass_stream=True,
            pass_progress=True,
        )
        worker.chunk_received.connect(self._on_stream_chunk)
        worker.progress_updated.connect(self._on_goal_progress)
        worker.finished_with_result.connect(self._on_brain_response)
        worker.failed.connect(self._on_worker_error)
        self._track_worker(worker)
        worker.start()

    def _on_goal_progress(self, data: dict[str, Any]) -> None:
        goal_txt = html.escape(str(data.get("goal", ""))[:90])
        steps = data.get("steps") or []
        lines = []
        for s in steps[-6:]:
            st = s.get("status", "running")
            icon = "✅" if st == "done" else ("⚠️" if st == "error" else "⏳")
            lbl = html.escape(str(s.get("title") or s.get("tool") or f"Step {s.get('step', '')}"))
            lines.append(f"{icon} <b>Step {s.get('step')}</b>: {lbl}")
        body = "<br>".join(lines) or "Planning autonomous steps..."
        self.goal_progress_lbl.setText(f"<b>⚡ Goal #{data.get('run_id', '')}:</b> {goal_txt}<br>{body}")
        self.goal_progress_card.show()
        self._set_status(f"AUTONOMOUS STEP {len(steps)}...", "#38bdf8")

    def _on_stream_chunk(self, chunk: str) -> None:
        self._stream_chunks.append(chunk)
        now = time.monotonic()
        if (now - self._last_stream_render) < 0.045 and "\n" not in chunk:
            return
        self._last_stream_render = now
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
        self.goal_progress_card.hide()
        elapsed = max(0.01, time.monotonic() - self._query_started_at) if self._query_started_at else 0.0
        speed_tag = f"{elapsed:.2f}s • " if elapsed > 0 else ""
        self._append_message("ULTRON", res.reply)
        self._update_sources_panel(res.sources)
        self._refresh_sidebar()
        self._refresh_inspector()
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
        self._refresh_inspector()
        msg = result.get("message") or result.get("raw_output") or json.dumps(result, indent=2)
        self._append_message("ULTRON", str(msg))
        if self.cfg.voice.tts_enabled:
            self._speak_async("Action completed.")

    def _on_worker_error(self, err: str) -> None:
        self.stream_preview.hide()
        self.stream_preview.clear()
        self.goal_progress_card.hide()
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
        for worker in list(self._workers):
            if worker.isRunning():
                worker.wait(500)
        self.brain.butler.close()
        super().closeEvent(event)


def launch_gui() -> int:
    """Launch the ULTRON PySide6 Windows 11 desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    win = UltronWindow()
    win.show()
    return app.exec()
