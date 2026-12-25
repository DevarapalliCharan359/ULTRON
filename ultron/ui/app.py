"""PySide6 desktop workspace for ULTRON with embedded chat, voice, and system tools."""

from __future__ import annotations

import base64
import ctypes
from dataclasses import replace
import html
import json
import os
import socket
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import psutil
from PySide6.QtCore import QAbstractNativeEventFilter, QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ultron.config import UltronConfig, load_config, save_config, validate_startup_ai_config
from ultron.core.brain import BrainResponse, UltronBrain
from ultron.core.cognition import BEHAVIOUR_MODES, analyze_cognition, resolve_behaviour_mode
from ultron.core.provider_verify import (
    STATUS_CONNECTED,
    STATUS_CONNECTING,
    STATUS_DISCONNECTED,
    STATUS_ERROR,
    ProviderDiagnosticServer,
)
from ultron.core.safety import PendingAction
from ultron.core.speech_policy import (
    SPEECH_LENGTHS,
    SPEECH_MODES,
    decide_speech_permission,
    normalize_speech_length,
    normalize_speech_mode,
)
from ultron.core.voice import ListenResult, VoiceEngine
from ultron.skills import app_verifier, audio_devices, edge_browser
from ultron.ui.avatar_data import ULTRON_AVATAR_B64
from ultron.ui.chat_canvas import ChatCanvasWidget, render_rich_markdown
from ultron.ui.motion import IdentityCoreWidget, MotionButton as QPushButton, interface_icon, personality_icon
from ultron.ui.theme import PERSONALITY_PRESENTATION, build_ultron_stylesheet, get_state_meta
from ultron.ui.widgets import (
    AttachmentChip,
    ChatInputEdit,
    NeuralCoreWidget,
    ToastBanner,
    VoiceWaveformBar,
    animate_panel_width,
    install_tab_fade_animation,
)

_RAW_AVATAR_PM: QPixmap | None = None
SIDEBAR_WIDTH = 248
INSPECTOR_WIDTH = 326


def _get_raw_avatar_pixmap() -> QPixmap:
    global _RAW_AVATAR_PM
    if _RAW_AVATAR_PM is None:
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
        grad.setColorAt(0.0, QColor("#aeb4bc"))
        grad.setColorAt(0.5, QColor("#bd4650"))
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
    """Draw ULTRON's humanoid neural mark for the title bar and system tray."""
    icon_pixmap = QPixmap(64, 64)
    icon_pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(icon_pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    tile = QRadialGradient(23, 17, 58)
    tile.setColorAt(0.0, QColor("#3b3033"))
    tile.setColorAt(0.62, QColor("#1a1b20"))
    tile.setColorAt(1.0, QColor("#0c0e11"))
    painter.setPen(QPen(QColor("#6d747d"), 1.6))
    painter.setBrush(tile)
    painter.drawRoundedRect(4, 4, 56, 56, 15, 15)

    face = QPainterPath()
    face.moveTo(32, 12)
    face.lineTo(43, 17)
    face.lineTo(49, 27)
    face.lineTo(46, 42)
    face.lineTo(38, 51)
    face.lineTo(32, 54)
    face.lineTo(26, 51)
    face.lineTo(18, 42)
    face.lineTo(15, 27)
    face.lineTo(21, 17)
    face.closeSubpath()
    painter.setPen(QPen(QColor("#c1c5ca"), 1.35))
    painter.setBrush(QColor(146, 153, 162, 30))
    painter.drawPath(face)

    detail_pen = QPen(QColor("#ef6570"), 2.05)
    detail_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    detail_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(detail_pen)
    left_eye = QPainterPath()
    left_eye.moveTo(22, 29)
    left_eye.quadTo(26, 25, 30, 29)
    right_eye = QPainterPath()
    right_eye.moveTo(34, 29)
    right_eye.quadTo(38, 25, 42, 29)
    painter.drawPath(left_eye)
    painter.drawPath(right_eye)

    accent_pen = QPen(QColor("#a9afb8"), 1.15)
    accent_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    accent_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(accent_pen)
    nose = QPainterPath()
    nose.moveTo(32, 30)
    nose.lineTo(30, 37)
    nose.quadTo(32, 39, 35, 37)
    painter.drawPath(nose)
    mouth = QPainterPath()
    mouth.moveTo(26, 43)
    mouth.quadTo(32, 47, 38, 43)
    painter.drawPath(mouth)
    painter.end()
    return QIcon(icon_pixmap)


def _render_markdown_html(text: str) -> str:
    """Convert ULTRON Markdown responses into polished dark-HUD HTML."""
    return render_rich_markdown(text, highlight_code=False)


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


class AudioLevelRelay(QObject):
    """Queued Qt bridge for audio samples emitted by voice worker threads."""

    level_changed = Signal(float)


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
        self.setWindowTitle("ULTRON Preferences")
        self.setMinimumSize(760, 620)
        self.resize(900, 700)
        self.cfg = cfg
        self._dialog_motion: QPropertyAnimation | None = None
        self._dialog_closing = False
        self._preview_engine: Any = None
        self._preview_worker: TaskWorker | None = None
        self.finished.connect(self._stop_voice_preview)
        self.setStyleSheet(build_ultron_stylesheet(cfg.appearance.theme, cfg.appearance.accent))

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        hdr_title = QLabel("Preferences")
        hdr_title.setStyleSheet("font-size: 16px; font-weight: 700;")
        hdr_sub = QLabel("Make ULTRON feel right for the way you work.")
        muted_text = "#a6a2b0" if cfg.appearance.theme == "dark" else "#706b7a"
        hdr_sub.setStyleSheet(f"font-size: 11.5px; color: {muted_text};")
        root.addWidget(hdr_title)
        root.addWidget(hdr_sub)

        tabs = QTabWidget()
        self.settings_tabs = tabs

        def add_settings_tab(widget: QWidget, label: str) -> None:
            page = QScrollArea()
            page.setWidgetResizable(True)
            page.setFrameShape(QScrollArea.Shape.NoFrame)
            page.setWidget(widget)
            tabs.addTab(page, label)

        tabs.setUsesScrollButtons(True)
        general_tab = QWidget()
        general_form = QFormLayout(general_tab)
        general_form.setContentsMargins(18, 18, 18, 18)
        general_form.setSpacing(14)
        self.user_name = QLineEdit(cfg.user_name)
        self.tray_chk = QCheckBox("Minimize to the Windows system tray on close")
        self.tray_chk.setChecked(cfg.butler.minimize_to_tray)
        self.proactive_chk = QCheckBox("Show system health notifications in the tray")
        self.proactive_chk.setChecked(cfg.butler.proactive_alerts)
        self.compact_hotkey_chk = QCheckBox("Open Spotlight with Ctrl+Alt+U")
        self.compact_hotkey_chk.setChecked(cfg.butler.compact_on_hotkey)
        general_form.addRow("Your name", self.user_name)
        general_form.addRow("", self.tray_chk)
        general_form.addRow("", self.proactive_chk)
        general_form.addRow("", self.compact_hotkey_chk)
        add_settings_tab(general_tab, "General")

        # --- Workspace appearance and motion ---
        appearance_tab = QWidget()
        appearance_form = QFormLayout(appearance_tab)
        appearance_form.setContentsMargins(18, 18, 18, 18)
        appearance_form.setSpacing(14)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Dark", "dark")
        self.theme_combo.addItem("Light", "light")
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(cfg.appearance.theme)))
        self.accent_combo = QComboBox()
        for name, label in (("crimson", "ULTRON crimson"), ("violet", "Soft violet"), ("blue", "Clear blue"), ("green", "Sage green")):
            self.accent_combo.addItem(label, name)
        self.accent_combo.setCurrentIndex(max(0, self.accent_combo.findData(cfg.appearance.accent)))
        self.reduced_motion_chk = QCheckBox("Reduce non-essential movement")
        self.reduced_motion_chk.setChecked(cfg.appearance.reduced_motion)
        self.compact_sidebar_chk = QCheckBox("Use a more compact conversation sidebar")
        self.compact_sidebar_chk.setChecked(cfg.appearance.compact_sidebar)
        appearance_hint = QLabel("Motion stays subtle and follows your system accessibility preference.")
        appearance_hint.setWordWrap(True)
        appearance_form.addRow("Color theme", self.theme_combo)
        appearance_form.addRow("Accent color", self.accent_combo)
        appearance_form.addRow("Sidebar", self.compact_sidebar_chk)
        appearance_form.addRow("", appearance_hint)
        add_settings_tab(appearance_tab, "Appearance")

        # --- Tab 1: AI / LLMs / Transformers ---
        ai_tab = QWidget()
        ai_form = QFormLayout(ai_tab)
        ai_form.setSpacing(8)
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["auto", "groq", "claude", "gemini", "openai", "ollama", "transformers", "offline"])
        self.provider_combo.setCurrentText(cfg.ai.provider)
        self.behaviour_combo = QComboBox()
        for key in BEHAVIOUR_MODES:
            label, color = PERSONALITY_PRESENTATION.get(key, (key, "#bd4650"))
            self.behaviour_combo.addItem(label, key)
        current_mode = getattr(cfg.ai, "behaviour_mode", "ultron_classic") or "ultron_classic"
        self.behaviour_combo.setCurrentIndex(max(0, self.behaviour_combo.findData(current_mode)))
        self.groq_key = QLineEdit(cfg.ai.groq_api_key)
        self.groq_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.groq_key.setPlaceholderText("Paste Groq API key (gsk_...) or set GROQ_API_KEY in .env")
        self.groq_model = QLineEdit(cfg.ai.groq_model)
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
        ai_form.addRow("Behaviour Mode:", self.behaviour_combo)
        ai_form.addRow("Groq API Key:", self.groq_key)
        ai_form.addRow("Groq Model:", self.groq_model)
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
        add_settings_tab(ai_tab, "AI Models")

        memory_tab = QWidget()
        memory_form = QFormLayout(memory_tab)
        memory_form.setContentsMargins(18, 18, 18, 18)
        memory_form.setSpacing(14)
        self.rag_top_k = QSpinBox()
        self.rag_top_k.setRange(1, 50)
        self.rag_top_k.setValue(cfg.ai.rag_top_k)
        memory_form.addRow("", self.rag_chk)
        memory_form.addRow("Project context results", self.rag_top_k)
        add_settings_tab(memory_tab, "Memory")

        avatar_tab = QWidget()
        avatar_form = QFormLayout(avatar_tab)
        avatar_form.setContentsMargins(18, 18, 18, 18)
        avatar_form.setSpacing(14)
        self.avatar_visible_chk = QCheckBox("Show the ambient 3D avatar")
        self.avatar_visible_chk.setChecked(cfg.appearance.avatar_visible)
        self.voice_visualization_chk = QCheckBox("Show live microphone and voice activity")
        self.voice_visualization_chk.setChecked(cfg.appearance.voice_visualization)
        self.avatar_attention_chk = QCheckBox("Let the avatar follow the pointer subtly")
        self.avatar_attention_chk.setChecked(cfg.appearance.avatar_pointer_attention)
        self.avatar_intensity_combo = QComboBox()
        for label, value in (("Subtle", "subtle"), ("Balanced", "balanced"), ("Expressive", "expressive")):
            self.avatar_intensity_combo.addItem(label, value)
        self.avatar_intensity_combo.setCurrentIndex(
            max(0, self.avatar_intensity_combo.findData(cfg.appearance.avatar_motion_intensity))
        )
        self.visual_quality_combo = QComboBox()
        for label, value in (("Performance", "performance"), ("Balanced", "balanced")):
            self.visual_quality_combo.addItem(label, value)
        self.visual_quality_combo.setCurrentIndex(
            max(0, self.visual_quality_combo.findData(cfg.appearance.visual_quality))
        )
        avatar_form.addRow("Presence", self.avatar_visible_chk)
        avatar_form.addRow("Live audio", self.voice_visualization_chk)
        avatar_form.addRow("Attention", self.avatar_attention_chk)
        avatar_form.addRow("Movement", self.avatar_intensity_combo)
        avatar_form.addRow("Rendering", self.visual_quality_combo)
        attention_hint = QLabel("Pointer attention uses local mouse movement only. ULTRON does not access the webcam.")
        attention_hint.setWordWrap(True)
        avatar_form.addRow("", attention_hint)
        add_settings_tab(avatar_tab, "Avatar")

        performance_tab = QWidget()
        performance_form = QFormLayout(performance_tab)
        performance_form.setContentsMargins(18, 18, 18, 18)
        performance_form.setSpacing(14)
        performance_form.addRow("Motion", self.reduced_motion_chk)
        performance_hint = QLabel("ULTRON pauses decorative rendering when hidden or inactive. Reduced motion preserves live voice feedback while stopping ambient movement.")
        performance_hint.setWordWrap(True)
        performance_form.addRow("", performance_hint)
        add_settings_tab(performance_tab, "Performance")
        tabs.setTabPosition(QTabWidget.TabPosition.West)
        tabs.setUsesScrollButtons(True)

        # --- Tab 2: Behaviour Personas (Card Gallery + Voice Preview) ---
        persona_tab = QWidget()
        persona_l = QVBoxLayout(persona_tab)
        persona_l.setContentsMargins(10, 10, 10, 10)
        persona_l.setSpacing(8)
        persona_intro = QLabel("Select ULTRON's conversational demeanour and audition its live voice delivery:")
        persona_intro.setStyleSheet("font-size: 12px;")
        persona_l.addWidget(persona_intro)

        self._behaviour_cards: dict[str, QFrame] = {}
        sample_lines = {
            "ultron_classic": "All neural systems stand ready, Sir. How shall we proceed?",
            "friendly_companion": "Hey! Great to see you—what are we tackling together today?",
            "executive_concise": "Systems verified. Ready for your top priority.",
            "witty_strategist": "Another intriguing problem already? Show me what we are up against.",
            "calm_mentor": "Take your time. Let us walk through this clearly, step by step.",
        }
        cur_b = self.behaviour_combo.currentData() or "ultron_classic"
        for index, (key, meta) in enumerate(BEHAVIOUR_MODES.items()):
            card = QFrame()
            card.setObjectName("BehaviourCard")
            card.setProperty("selected", key == cur_b)
            cl = QHBoxLayout(card)
            cl.setContentsMargins(12, 8, 10, 8)
            cl.setSpacing(10)

            label, color = PERSONALITY_PRESENTATION.get(key, (str(meta.get("name", key)), "#bd4650"))
            mark = QLabel()
            mark.setPixmap(personality_icon(color, index).pixmap(28, 28))
            cl.addWidget(mark)
            sel_btn = QPushButton(label)
            sel_btn.setObjectName("GhostIconBtn")
            sel_btn.setStyleSheet("text-align: left; font-weight: 700; font-size: 12.5px; padding: 2px 4px;")
            sel_btn.clicked.connect(lambda _c=False, k=key: self._select_behaviour_card(k))

            desc_lbl = QLabel(str(meta.get("description", "")))
            desc_lbl.setWordWrap(True)
            desc_lbl.setStyleSheet("font-size: 11.5px;")

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            info_col.addWidget(sel_btn)
            info_col.addWidget(desc_lbl)

            prev_btn = QPushButton("🔊 Preview")
            prev_btn.setObjectName("QuickActionPill")
            prev_btn.setFixedHeight(28)
            prev_btn.setToolTip(f"Preview {meta.get('name', key)} voice & tone")
            prev_btn.clicked.connect(
                lambda _c=False, k=key, txt=sample_lines.get(key, "Systems ready."): self._preview_behaviour(k, txt)
            )

            cl.addLayout(info_col, stretch=1)
            cl.addWidget(prev_btn)
            persona_l.addWidget(card)
            self._behaviour_cards[key] = card
        persona_l.addStretch(1)
        self.behaviour_combo.currentIndexChanged.connect(
            lambda _index: self._sync_behaviour_cards(str(self.behaviour_combo.currentData() or "ultron_classic"))
        )
        add_settings_tab(persona_tab, "Personality")

        # --- Tab 3: Voice & Audio Devices ---
        voice_tab = QWidget()
        voice_form = QFormLayout(voice_tab)
        voice_form.setSpacing(8)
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
        self.edge_tts_voice = QComboBox()
        self.edge_tts_voice.setEditable(True)
        voice_options = dict.fromkeys(
            [
                cfg.voice.edge_tts_voice,
                "en-US-GuyNeural",
                "en-US-AndrewNeural",
                "en-GB-RyanNeural",
                "en-GB-ThomasNeural",
                "en-US-AndrewMultilingualNeural",
            ]
        )
        self.edge_tts_voice.addItems(list(voice_options))
        self.edge_tts_voice.setCurrentText(cfg.voice.edge_tts_voice)

        self.stt_combo = QComboBox()
        self.stt_combo.addItems(["auto", "system_speech", "faster_whisper", "transformers_whisper"])
        self.stt_combo.setCurrentText(cfg.voice.stt_backend)
        self.wake_word = QLineEdit(cfg.voice.wake_word)
        self.tts_enabled = QCheckBox("Enable Voice Output (for voice chat, alerts & manual Speak)")
        self.tts_enabled.setChecked(cfg.voice.tts_enabled)
        self.speech_mode_combo = QComboBox()
        for key, label in SPEECH_MODES.items():
            self.speech_mode_combo.addItem(label, key)
        cur_sm = normalize_speech_mode(getattr(cfg.voice, "speech_mode", "silent_by_default"))
        self.speech_mode_combo.setCurrentIndex(max(0, self.speech_mode_combo.findData(cur_sm)))
        self.speech_length_combo = QComboBox()
        for key, meta in SPEECH_LENGTHS.items():
            self.speech_length_combo.addItem(str(meta["label"]), key)
        cur_sl = normalize_speech_length(getattr(cfg.voice, "speech_length", "short"))
        self.speech_length_combo.setCurrentIndex(max(0, self.speech_length_combo.findData(cur_sl)))
        self.ssml_enabled = QCheckBox("Use SSML natural phrasing")
        self.ssml_enabled.setChecked(cfg.voice.use_ssml)
        self.tts_rate = QSpinBox()
        self.tts_rate.setRange(-10, 10)
        self.tts_rate.setValue(cfg.voice.tts_rate)
        self.tts_pitch = QSpinBox()
        self.tts_pitch.setRange(-20, 20)
        self.tts_pitch.setSuffix(" %")
        self.tts_pitch.setValue(cfg.voice.pitch_bias_pct)
        self.stream_speech_chk = QCheckBox("Allow concise spoken summary synthesis when speaking")
        self.stream_speech_chk.setChecked(cfg.voice.stream_speech)
        self.voice_preview_btn = QPushButton("Preview current voice")
        self.voice_preview_btn.setObjectName("PrimaryBtn")
        self.voice_preview_btn.setToolTip("Audition the selected speech engine and voice without saving preferences")
        self.voice_preview_btn.clicked.connect(self._preview_current_voice)
        self.voice_preview_btn.setEnabled(self.tts_enabled.isChecked())
        self.tts_enabled.toggled.connect(self.voice_preview_btn.setEnabled)

        voice_form.addRow("Speech Behaviour:", self.speech_mode_combo)
        voice_form.addRow("Speech Length:", self.speech_length_combo)
        voice_form.addRow("Connected Microphone:", self.mic_combo)
        voice_form.addRow("Connected Speaker:", self.spk_combo)
        voice_form.addRow("TTS Engine:", self.tts_backend_combo)
        voice_form.addRow("Neural Edge-TTS Voice:", self.edge_tts_voice)
        voice_form.addRow("STT Engine:", self.stt_combo)
        voice_form.addRow("Wake Word:", self.wake_word)
        voice_form.addRow("Voice Rate (-10..10):", self.tts_rate)
        voice_form.addRow("Voice Pitch:", self.tts_pitch)
        voice_form.addRow("Playback:", self.stream_speech_chk)
        voice_form.addRow("Voice preview:", self.voice_preview_btn)
        voice_form.addRow("", self.tts_enabled)
        voice_form.addRow("", self.ssml_enabled)
        add_settings_tab(voice_tab, "Voice")

        # --- Tab 3: Safety, Tray, Web & Email ---
        sys_tab = QWidget()
        sys_form = QFormLayout(sys_tab)
        sys_form.setSpacing(8)
        self.confirm_chk = QCheckBox("Require confirmation before settings changes, downloads, installs & file writes")
        self.confirm_chk.setChecked(cfg.require_confirmation)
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
        privacy_lbl.setStyleSheet("color:#34d399; font-size:11px;")

        sys_form.addRow("", self.confirm_chk)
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
        add_settings_tab(sys_tab, "Privacy && Butler")

        # --- Tab 4: MCP Servers ---
        mcp_tab = QWidget()
        mcp_layout = QVBoxLayout(mcp_tab)
        mcp_layout.setSpacing(8)
        self.mcp_enabled = QCheckBox("Enable Model Context Protocol (MCP) tools")
        self.mcp_enabled.setChecked(cfg.mcp.enabled)
        mcp_hint = QLabel('MCP Servers JSON (name -> {"command":"...","args":[...]} or {"url":"https://..."}):')
        mcp_hint.setWordWrap(True)
        mcp_hint.setStyleSheet("font-size: 11.5px;")
        self.mcp_json_edit = QTextEdit()
        self.mcp_json_edit.setPlainText(json.dumps(cfg.mcp.servers, indent=2))
        mcp_layout.addWidget(self.mcp_enabled)
        mcp_layout.addWidget(mcp_hint)
        mcp_layout.addWidget(self.mcp_json_edit)
        add_settings_tab(mcp_tab, "Tools && Integrations")
        install_tab_fade_animation(tabs, lambda: self.cfg.appearance.reduced_motion)

        root.addWidget(tabs)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        if save_btn is not None:
            save_btn.setObjectName("PrimaryBtn")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._dialog_closing = False
        if self.cfg.appearance.reduced_motion:
            self.setWindowOpacity(1.0)
            return
        self._animate_opacity(0.0, 1.0, 160)

    def _animate_opacity(self, start: float, end: float, duration: int) -> QPropertyAnimation:
        if self._dialog_motion is not None:
            self._dialog_motion.stop()
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(duration)
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._dialog_motion = anim
        anim.start()
        return anim

    def done(self, result: int) -> None:
        if self._dialog_closing:
            return
        if self.cfg.appearance.reduced_motion or not self.isVisible():
            super().done(result)
            return
        self._dialog_closing = True
        anim = self._animate_opacity(self.windowOpacity(), 0.0, 110)
        anim.finished.connect(lambda: super(SettingsDialog, self).done(result))

    def _select_behaviour_card(self, key: str) -> None:
        self.behaviour_combo.setCurrentIndex(max(0, self.behaviour_combo.findData(key)))
        self._sync_behaviour_cards(key)

    def _sync_behaviour_cards(self, key: str) -> None:
        for k, card in getattr(self, "_behaviour_cards", {}).items():
            card.setProperty("selected", k == key)
            card.style().unpolish(card)
            card.style().polish(card)

    def _preview_behaviour(self, key: str, sample_text: str) -> None:
        self._select_behaviour_card(key)
        mode_cfg = BEHAVIOUR_MODES.get(key, BEHAVIOUR_MODES["ultron_classic"])
        pitch = int(mode_cfg.get("pitch_pct", 0))
        rate_delta = round((float(mode_cfg.get("rate_mult", 1.0)) - 1.0) * 12)
        v_cfg = self._voice_preview_config()
        if not v_cfg.tts_enabled:
            return
        self._start_voice_preview(sample_text, v_cfg, pitch, v_cfg.tts_rate + rate_delta)

    def _voice_preview_config(self) -> Any:
        cfg = replace(self.cfg.voice)
        cfg.tts_backend = self.tts_backend_combo.currentText()
        cfg.edge_tts_voice = self.edge_tts_voice.currentText().strip() or cfg.edge_tts_voice
        cfg.tts_rate = self.tts_rate.value()
        cfg.pitch_bias_pct = self.tts_pitch.value()
        cfg.use_ssml = self.ssml_enabled.isChecked()
        cfg.tts_enabled = self.tts_enabled.isChecked()
        speaker_id = self.spk_combo.currentData()
        cfg.output_device_id = int(speaker_id) if speaker_id is not None else -1
        return cfg

    def _start_voice_preview(self, sample_text: str, v_cfg: Any, pitch: int = 0, rate: int | None = None) -> None:
        from ultron.core.voice import VoiceEngine

        if self._preview_engine is None:
            self._preview_engine = VoiceEngine(v_cfg)
        else:
            self._preview_engine.stop_speaking()
            self._preview_engine.config = v_cfg
        ve = self._preview_engine
        worker = TaskWorker(
            lambda: ve.speak(sample_text, pitch_bias_pct=pitch, rate_override=rate)
        )
        self._preview_worker = worker
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _preview_current_voice(self) -> None:
        v_cfg = self._voice_preview_config()
        if not v_cfg.tts_enabled:
            return
        self._start_voice_preview(
            "Good evening. Your plans are in order, and I am ready when you are.",
            v_cfg,
            rate=v_cfg.tts_rate,
        )

    def _stop_voice_preview(self, *_args: Any) -> None:
        if self._preview_engine is not None:
            self._preview_engine.shutdown()
            self._preview_engine = None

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
        self.cfg.appearance.theme = str(self.theme_combo.currentData() or "dark")
        self.cfg.appearance.accent = str(self.accent_combo.currentData() or "violet")
        self.cfg.appearance.reduced_motion = self.reduced_motion_chk.isChecked()
        self.cfg.appearance.compact_sidebar = self.compact_sidebar_chk.isChecked()
        self.cfg.appearance.avatar_visible = self.avatar_visible_chk.isChecked()
        self.cfg.appearance.voice_visualization = self.voice_visualization_chk.isChecked()
        self.cfg.appearance.avatar_pointer_attention = self.avatar_attention_chk.isChecked()
        self.cfg.appearance.avatar_motion_intensity = str(self.avatar_intensity_combo.currentData() or "balanced")
        self.cfg.appearance.visual_quality = str(self.visual_quality_combo.currentData() or "balanced")
        self.cfg.user_name = self.user_name.text().strip() or "Sir"
        self.cfg.ai.provider = self.provider_combo.currentText()
        self.cfg.ai.behaviour_mode = str(self.behaviour_combo.currentData() or "ultron_classic")
        self.cfg.ai.groq_api_key = self.groq_key.text().strip()
        self.cfg.ai.groq_model = self.groq_model.text().strip() or "openai/gpt-oss-120b"
        self.cfg.ai.rag_top_k = self.rag_top_k.value()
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
        self.cfg.voice.edge_tts_voice = self.edge_tts_voice.currentText().strip() or "en-US-GuyNeural"
        self.cfg.voice.stt_backend = self.stt_combo.currentText()
        self.cfg.voice.wake_word = self.wake_word.text().strip() or "ultron"
        self.cfg.voice.tts_enabled = self.tts_enabled.isChecked()
        self.cfg.voice.speech_mode = normalize_speech_mode(str(self.speech_mode_combo.currentData() or "silent_by_default"))
        self.cfg.voice.speech_length = normalize_speech_length(str(self.speech_length_combo.currentData() or "short"))
        self.cfg.voice.use_ssml = self.ssml_enabled.isChecked()
        self.cfg.voice.tts_rate = self.tts_rate.value()
        self.cfg.voice.pitch_bias_pct = self.tts_pitch.value()
        self.cfg.voice.stream_speech = self.stream_speech_chk.isChecked()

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
    """Main ULTRON assistant workspace."""

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        if self.cfg.appearance.accent == "violet":
            self.cfg.appearance.accent = "crimson"
        self.brain = UltronBrain(self.cfg)
        self.voice = VoiceEngine(self.cfg.voice, transformers_engine=self.brain.butler.llm.transformers)
        self._audio_level_relay = AudioLevelRelay(self)
        self._audio_level_relay.level_changed.connect(self._set_audio_level)
        self.voice.set_audio_level_callback(self._audio_level_relay.level_changed.emit)
        self.pending_action: PendingAction | None = None
        self._workers: list[TaskWorker] = []
        self._wake_worker: WakeWordWorker | None = None
        self._force_quit = False
        self._last_reply = ""
        self._stream_chunks: list[str] = []
        self._stream_started = False
        self._last_stream_render: float = 0.0
        self._hotkey_registered = False
        self._query_started_at: float = 0.0
        self._ui_first_text_displayed_ms: float = 0.0
        self._ui_speech_gen_start_ms: float = 0.0
        self._diag_server: ProviderDiagnosticServer | None = None
        self._compact_mode = False
        self._sidebar_open = True
        self._inspector_open = False
        self._auto_collapsed_sidebar = False
        self._auto_collapsed_inspector = False
        self._reduced_motion = bool(self.cfg.appearance.reduced_motion)
        app = QApplication.instance()
        if app is not None:
            app.setProperty("ultronReducedMotion", self._reduced_motion)
        self._attached_file: str = ""
        self._normal_geometry: Any = None
        self._cancel_event: threading.Event | None = None
        self._stream_tts_active: bool = False
        self._speech_suppressed_for_turn = False
        self._speech_turn_id: int = 0
        self._last_interaction_mode: str = "text"
        self._last_user_text: str = ""
        self._voice_chat_active: bool = False
        self._stream_tts_mood: tuple[str, str, int] = ("neutral", "neutral", 0)
        self._current_ui_state: str | None = None
        self._last_visual_audio_level = 0.0
        self._voice_audio_started = False

        self._orb_icon = _create_orb_icon()
        self.setWindowIcon(self._orb_icon)
        self.setWindowTitle("ULTRON — Assistant")
        self.resize(1380, 860)
        self.setMinimumSize(680, 440)
        self.setAcceptDrops(True)

        self._build_ui()
        self._apply_visual_preferences()
        if self.cfg.appearance.compact_sidebar:
            self.sidebar.setMaximumWidth(self._sidebar_width())
        self.toast = ToastBanner(self)
        self.voice_bar.set_reduced_motion(self._reduced_motion)
        self.toast.set_reduced_motion(self._reduced_motion)
        self._voice_poll_timer = QTimer(self)
        self._voice_poll_timer.setInterval(200)
        self._voice_poll_timer.timeout.connect(self._sync_voice_playback_ui)
        self._success_revert_timer = QTimer(self)
        self._success_revert_timer.setSingleShot(True)
        self._success_revert_timer.timeout.connect(self._revert_from_success_state)
        self._apply_styles()
        self._refresh_sidebar()
        self._refresh_inspector()
        self.chat_view.set_theme(self.cfg.appearance.theme, self.cfg.appearance.accent)
        for message in self.brain.butler.memory.recent_messages(limit=30, session_id=self.brain.session_id):
            self._append_message("YOU" if message["role"] == "user" else "ULTRON", message["content"])
        self.core_orb.set_reduced_motion(self._reduced_motion)
        self.side_orb.set_reduced_motion(self._reduced_motion)
        self.chat_view.set_reduced_motion(self._reduced_motion)
        if self._inspector_open:
            self.inspector.show()
        else:
            self.inspector.hide()
        self._setup_tray()
        self._start_ipc_and_hotkey()
        self._start_proactive_monitor()
        self.voice.warmup()
        self._apply_responsive_layout(self.width())
        self._refresh_provider_indicator()
        ai_status = getattr(self.brain, "startup_ai_status", None) or {}
        if not ai_status.get("ok", True) and ai_status.get("message"):
            self._set_status(str(ai_status["message"]), "#f59e0b", state="idle")
            if hasattr(self, "toast"):
                self.toast.show_toast(str(ai_status["message"]), kind="info", duration_ms=6500)

    def butler_initial_greeting(self) -> None:
        """Retained for compatibility; the chat canvas now provides the empty-state welcome."""

    # ------------------------------------------------------------------
    # Sidebar (Left Navigation)
    # ------------------------------------------------------------------

    def _build_left_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("SidebarPanel")
        sidebar.setMinimumWidth(0)
        sidebar.setMaximumWidth(SIDEBAR_WIDTH)
        sidebar.resize(SIDEBAR_WIDTH, sidebar.height())

        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 14, 14, 14)
        sb.setSpacing(10)

        # Compact Neural Identity Header
        hero_card = QFrame()
        hero_card.setObjectName("GlassCard")
        hero_l = QHBoxLayout(hero_card)
        hero_l.setContentsMargins(4, 4, 4, 8)
        hero_l.setSpacing(10)
        self.side_orb = NeuralCoreWidget(size=48, avatar_pixmap=self._orb_icon.pixmap(48, 48))
        self.side_orb.setObjectName("BrandMark")
        self.side_orb.setToolTip("ULTRON Core Identity")
        hero_meta = QVBoxLayout()
        hero_meta.setSpacing(2)
        hero_title = QLabel("ULTRON")
        hero_title.setObjectName("BrandTitle")
        self.side_state_lbl = QLabel("Your assistant")
        self.side_state_lbl.setObjectName("BrandSubtitle")
        hero_meta.addWidget(hero_title)
        hero_meta.addWidget(self.side_state_lbl)
        hero_l.addWidget(self.side_orb)
        hero_l.addLayout(hero_meta, stretch=1)
        hero_card.setStyleSheet("background: transparent; border: none;")
        sb.addWidget(hero_card)

        new_chat_btn = QPushButton("New chat")
        new_chat_btn.setIcon(interface_icon("plus", "#ffffff"))
        new_chat_btn.setObjectName("PrimaryBtn")
        new_chat_btn.clicked.connect(self._new_chat)
        sb.addWidget(new_chat_btn)

        # Model & Active Project Card
        ctx_card = QFrame()
        ctx_card.setObjectName("GlassCard")
        ctx_l = QVBoxLayout(ctx_card)
        ctx_l.setContentsMargins(10, 9, 10, 9)
        ctx_l.setSpacing(7)

        prov_lbl = QLabel("MODEL")
        prov_lbl.setObjectName("SectionLabel")
        self.quick_provider_combo = QComboBox()
        self.quick_provider_combo.addItems(["auto", "groq", "claude", "gemini", "openai", "ollama", "transformers", "offline"])
        self.quick_provider_combo.setCurrentText(self.cfg.ai.provider)
        self.quick_provider_combo.currentTextChanged.connect(self._on_quick_provider_changed)

        proj_row = QHBoxLayout()
        proj_row.setSpacing(6)
        self.active_proj_lbl = QLabel("Project: None")
        self.active_proj_lbl.setWordWrap(True)
        self.active_proj_lbl.setStyleSheet("color:#a6a2b0; font-size:11.5px; font-weight:500;")
        proj_btn = QPushButton("Open")
        proj_btn.setObjectName("QuickActionPill")
        proj_btn.setFixedWidth(56)
        proj_btn.clicked.connect(self._pick_project_folder)
        proj_row.addWidget(self.active_proj_lbl, stretch=1)
        proj_row.addWidget(proj_btn)

        ctx_l.addWidget(prov_lbl)
        ctx_l.addWidget(self.quick_provider_combo)
        ctx_l.addLayout(proj_row)
        personality_label = QLabel("PERSONALITY")
        personality_label.setObjectName("SectionLabel")
        ctx_l.addWidget(personality_label)
        self.personality_quick = QComboBox()
        for index, key in enumerate(BEHAVIOUR_MODES):
            label, color = PERSONALITY_PRESENTATION.get(key, (key, "#bd4650"))
            self.personality_quick.addItem(personality_icon(color, index), label, key)
        self.personality_quick.setCurrentIndex(
            max(0, self.personality_quick.findData(self.cfg.ai.behaviour_mode))
        )
        self.personality_quick.currentIndexChanged.connect(self._on_quick_personality_changed)
        ctx_l.addWidget(self.personality_quick)
        sb.addWidget(ctx_card)

        # Conversations
        sess_hdr = QLabel("CHATS")
        sess_hdr.setObjectName("SectionLabel")
        sb.addWidget(sess_hdr)

        self.session_search_input = QLineEdit()
        self.session_search_input.setPlaceholderText("Search chats…")
        self.session_search_input.textChanged.connect(lambda _t: self._refresh_sidebar())
        sb.addWidget(self.session_search_input)

        self.sessions_list = QListWidget()
        self.sessions_list.setObjectName("CompactCardList")
        self.sessions_list.itemClicked.connect(self._on_session_clicked)
        self.sessions_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sessions_list.customContextMenuRequested.connect(self._on_session_context_menu)
        sb.addWidget(self.sessions_list, stretch=1)

        # Pending Tasks
        task_hdr = QLabel("TASKS")
        task_hdr.setObjectName("SectionLabel")
        sb.addWidget(task_hdr)

        add_task_row = QHBoxLayout()
        add_task_row.setSpacing(6)
        self.quick_task_input = QLineEdit()
        self.quick_task_input.setPlaceholderText("Add task...")
        self.quick_task_input.returnPressed.connect(self._on_quick_add_task)
        add_task_btn = QPushButton("+")
        add_task_btn.setFixedWidth(32)
        add_task_btn.setToolTip("Add pending task")
        add_task_btn.clicked.connect(self._on_quick_add_task)
        add_task_row.addWidget(self.quick_task_input, stretch=1)
        add_task_row.addWidget(add_task_btn)
        sb.addLayout(add_task_row)

        self.tasks_list = QListWidget()
        self.tasks_list.setObjectName("CompactCardList")
        self.tasks_list.setToolTip("Double-click a task to mark complete")
        self.tasks_list.itemDoubleClicked.connect(self._on_task_double_clicked)
        sb.addWidget(self.tasks_list, stretch=1)
        settings = QPushButton("Settings")
        settings.setIcon(interface_icon("settings"))
        settings.setObjectName("GhostIconBtn")
        settings.clicked.connect(self._open_settings)
        sb.addWidget(settings)
        return sidebar

    # ------------------------------------------------------------------
    # Right Neural Inspector
    # ------------------------------------------------------------------

    def _build_right_inspector(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("InspectorPanel")
        panel.setMinimumWidth(0)
        panel.setMaximumWidth(INSPECTOR_WIDTH)
        panel.resize(INSPECTOR_WIDTH, panel.height())

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        hdr_row = QHBoxLayout()
        title = QLabel("CONTEXT")
        title.setObjectName("SectionLabel")
        title.setStyleSheet("color:#cbd5e1; font-weight:700; letter-spacing:1.5px; font-size:10.5px;")
        pulse_btn = QPushButton("Refresh")
        pulse_btn.setObjectName("QuickActionPill")
        pulse_btn.setToolTip("Refresh assistant memory and context")
        pulse_btn.clicked.connect(lambda: (self.brain.butler.subconscious.pulse(), self._refresh_inspector()))
        hdr_row.addWidget(title)
        hdr_row.addStretch()
        hdr_row.addWidget(pulse_btn)
        layout.addLayout(hdr_row)

        tabs = QTabWidget()
        tabs.setObjectName("InspectorTabs")
        tabs.setUsesScrollButtons(False)

        # Tab 1: Subconscious Mind
        sub_tab = QWidget()
        sub_l = QVBoxLayout(sub_tab)
        sub_l.setContentsMargins(6, 8, 6, 6)
        sub_l.setSpacing(7)
        feed_lbl = QLabel("COGNITIVE STREAM")
        feed_lbl.setObjectName("SectionLabel")
        feed_lbl.setStyleSheet("font-size:10px; font-weight:700; letter-spacing:1px;")
        self.sub_feed_list = QListWidget()
        self.sub_feed_list.setObjectName("CompactCardList")
        self.sub_feed_list.setWordWrap(True)

        mem_lbl = QLabel("MEMORIES (SELECT TO EDIT / DELETE)")
        mem_lbl.setObjectName("SectionLabel")
        mem_lbl.setStyleSheet("color:#f87171; font-size:10px; font-weight:700; letter-spacing:1.2px;")
        self.sub_mem_list = QListWidget()
        self.sub_mem_list.setObjectName("CompactCardList")
        self.sub_mem_list.setWordWrap(True)
        self.sub_mem_list.itemDoubleClicked.connect(self._on_sub_mem_double_clicked)

        mem_btn_row = QHBoxLayout()
        mem_btn_row.setSpacing(6)
        edit_mem_btn = QPushButton("Edit")
        edit_mem_btn.setObjectName("QuickActionPill")
        edit_mem_btn.clicked.connect(self._on_edit_selected_memory)
        del_mem_btn = QPushButton("Delete")
        del_mem_btn.setObjectName("QuickActionPill")
        del_mem_btn.clicked.connect(self._on_delete_selected_memory)
        mem_btn_row.addWidget(edit_mem_btn)
        mem_btn_row.addWidget(del_mem_btn)
        mem_btn_row.addStretch()

        trace_lbl = QLabel("LAST RETRIEVAL TRACE")
        trace_lbl.setObjectName("SectionLabel")
        trace_lbl.setStyleSheet("color:#34d399; font-size:10px; font-weight:700; letter-spacing:1.2px;")
        self.sub_trace_list = QListWidget()
        self.sub_trace_list.setObjectName("CompactCardList")
        self.sub_trace_list.setWordWrap(True)
        self.sub_trace_list.setMaximumHeight(90)

        teach_row = QHBoxLayout()
        teach_row.setSpacing(6)
        self.teach_input = QLineEdit()
        self.teach_input.setPlaceholderText("Teach preference / fact...")
        self.teach_input.returnPressed.connect(self._on_teach_subconscious)
        teach_btn = QPushButton("Learn")
        teach_btn.setObjectName("PrimaryBtn")
        teach_btn.setFixedWidth(64)
        teach_btn.clicked.connect(self._on_teach_subconscious)
        teach_row.addWidget(self.teach_input, stretch=1)
        teach_row.addWidget(teach_btn)

        sub_l.addWidget(feed_lbl)
        sub_l.addWidget(self.sub_feed_list, stretch=1)
        sub_l.addWidget(mem_lbl)
        sub_l.addWidget(self.sub_mem_list, stretch=1)
        sub_l.addLayout(teach_row)
        tabs.addTab(sub_tab, "Memory")

        # Tab 2: Autonomous Goals & Schedules
        goal_tab = QWidget()
        goal_l = QVBoxLayout(goal_tab)
        goal_l.setContentsMargins(6, 8, 6, 6)
        goal_l.setSpacing(7)
        g_lbl = QLabel("AUTONOMOUS GOAL RUNS")
        g_lbl.setStyleSheet("font-size:10px; font-weight:700; letter-spacing:1px;")
        self.goals_list = QListWidget()
        self.goals_list.setObjectName("CompactCardList")
        self.goals_list.setWordWrap(True)

        s_lbl = QLabel("TIMERS & SCHEDULES (DOUBLE-CLICK CANCEL)")
        s_lbl.setStyleSheet("font-size:10px; font-weight:700; letter-spacing:1px;")
        self.scheds_list = QListWidget()
        self.scheds_list.setObjectName("CompactCardList")
        self.scheds_list.itemDoubleClicked.connect(self._on_sched_double_clicked)

        rem_row = QHBoxLayout()
        rem_row.setSpacing(6)
        self.quick_rem_input = QLineEdit()
        self.quick_rem_input.setPlaceholderText("e.g. remind me in 10m to stretch")
        self.quick_rem_input.returnPressed.connect(self._on_quick_schedule)
        rem_btn = QPushButton("Add")
        rem_btn.setObjectName("PrimaryBtn")
        rem_btn.setFixedWidth(56)
        rem_btn.clicked.connect(self._on_quick_schedule)
        rem_row.addWidget(self.quick_rem_input, stretch=1)
        rem_row.addWidget(rem_btn)

        goal_l.addWidget(g_lbl)
        goal_l.addWidget(self.goals_list, stretch=1)
        goal_l.addWidget(s_lbl)
        goal_l.addWidget(self.scheds_list, stretch=1)
        goal_l.addLayout(rem_row)
        tabs.addTab(goal_tab, "Plans")

        # Tab 3: Windows 11 Quick Controls
        tabs.addTab(self._build_win11_controls_tab(), "Controls")
        install_tab_fade_animation(tabs, lambda: self._reduced_motion)

        layout.addWidget(tabs, stretch=1)
        return panel

    def _build_win11_controls_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")
        container = QWidget()
        container.setStyleSheet("background: transparent;")
        col = QVBoxLayout(container)
        col.setContentsMargins(6, 8, 6, 8)
        col.setSpacing(10)

        # Sliders Card
        sliders_card = QFrame()
        sliders_card.setObjectName("InspectorCard")
        sc_l = QVBoxLayout(sliders_card)
        sc_l.setContentsMargins(10, 10, 10, 10)
        sc_l.setSpacing(8)

        vol_row = QHBoxLayout()
        vol_hdr = QLabel("Master Volume")
        vol_hdr.setStyleSheet("font-weight:600; font-size:11.5px;")
        self.vol_val_lbl = QLabel("50%")
        self.vol_val_lbl.setStyleSheet("font-size:11px;")
        vol_row.addWidget(vol_hdr)
        vol_row.addStretch()
        vol_row.addWidget(self.vol_val_lbl)
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(50)
        self.vol_slider.valueChanged.connect(lambda v: self.vol_val_lbl.setText(f"{v}%"))
        self.vol_slider.sliderReleased.connect(lambda: self._submit_text(f"set volume to {self.vol_slider.value()}%"))

        br_row = QHBoxLayout()
        br_hdr = QLabel("Display Brightness")
        br_hdr.setStyleSheet("font-weight:600; font-size:11.5px;")
        self.br_val_lbl = QLabel("75%")
        self.br_val_lbl.setStyleSheet("font-size:11px;")
        br_row.addWidget(br_hdr)
        br_row.addStretch()
        br_row.addWidget(self.br_val_lbl)
        self.bright_slider = QSlider(Qt.Orientation.Horizontal)
        self.bright_slider.setRange(10, 100)
        self.bright_slider.setValue(75)
        self.bright_slider.valueChanged.connect(lambda v: self.br_val_lbl.setText(f"{v}%"))
        self.bright_slider.sliderReleased.connect(lambda: self._submit_text(f"set brightness to {self.bright_slider.value()}%"))

        sc_l.addLayout(vol_row)
        sc_l.addWidget(self.vol_slider)
        sc_l.addLayout(br_row)
        sc_l.addWidget(self.bright_slider)
        col.addWidget(sliders_card)

        deck_lbl = QLabel("SYSTEM & MEDIA DECK")
        deck_lbl.setObjectName("SectionLabel")
        col.addWidget(deck_lbl)

        grid = QGridLayout()
        grid.setSpacing(6)
        deck_buttons = [
            ("🌙 Dark Mode", "dark mode"),
            ("☀️ Light Mode", "light mode"),
            ("⏯ Play / Pause", "play pause"),
            ("⏭ Next Track", "next track"),
            ("🔇 Mute Audio", "mute"),
            ("🔊 Unmute", "unmute"),
            ("📸 Screenshot", "take screenshot"),
            ("🪟 Windows", "list open windows"),
            ("🌐 Flush DNS", "flush dns"),
            ("📡 Net Status", "network status"),
            ("📂 Organize DL", "organize downloads"),
            ("🧭 Edge Tabs", "list edge tabs"),
            ("🔌 MCP Servers", "list mcp servers"),
            ("📜 Audit Log", "action history"),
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

    # ------------------------------------------------------------------
    # Main UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("CentralRoot")
        self.setCentralWidget(root)
        shell_l = QVBoxLayout(root)
        shell_l.setContentsMargins(0, 0, 0, 0)
        shell_l.setSpacing(0)

        # Full-Width Top Navigation Bar (prevents header pinching when sidebars are open)
        self.top_nav = QFrame()
        self.top_nav.setObjectName("TopNavBar")
        nav_l = QHBoxLayout(self.top_nav)
        nav_l.setContentsMargins(14, 9, 14, 9)
        nav_l.setSpacing(8)

        self.sidebar_btn = QPushButton()
        self.sidebar_btn.setIcon(interface_icon("menu"))
        self.sidebar_btn.setObjectName("GhostIconBtn")
        self.sidebar_btn.setFixedSize(34, 34)
        self.sidebar_btn.setToolTip("Toggle Butler Sidebar")
        self.sidebar_btn.clicked.connect(self._toggle_sidebar)

        self.core_orb = IdentityCoreWidget(size=44)
        self.core_orb.setToolTip("ULTRON")
        self.core_orb.clicked.connect(lambda: self.input_box.setFocus())

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_top = QHBoxLayout()
        title_top.setSpacing(8)
        title = QLabel("ULTRON")
        title.setObjectName("BrandTitle")
        self.state_badge = QLabel("READY")
        self.state_badge.setObjectName("StateBadge")
        title_top.addWidget(title)
        title_top.addWidget(self.state_badge)
        title_top.addStretch()

        self.status_label = QLabel("Ready · Ctrl+Alt+U")
        self.status_label.setObjectName("BrandSubtitle")
        title_col.addLayout(title_top)
        title_col.addWidget(self.status_label)

        # Compact Provider Verification Indicator (non-intrusive, credential-free)
        self.provider_badge = QLabel("● DISCONNECTED")
        self.provider_badge.setObjectName("ProviderStatusPill")
        self.provider_badge.setToolTip("Active AI provider and connection status")
        self.provider_badge.setStyleSheet(
            "font-size: 11px; font-weight: 600; color: #94a3b8; "
            "background: rgba(148, 163, 184, 0.10); border: 1px solid rgba(148, 163, 184, 0.25); "
            "border-radius: 10px; padding: 3px 9px;"
        )

        # Compact Telemetry Pill
        tele_frame = QFrame()
        tele_frame.setObjectName("TelemetryPill")
        tele_l = QHBoxLayout(tele_frame)
        tele_l.setContentsMargins(10, 4, 10, 4)
        self.telemetry_pill = QLabel("CPU --% • RAM --% • Disk --GB")
        self.telemetry_pill.setStyleSheet("font-size: 11px; color: #94a3b8; font-weight: 500;")
        tele_l.addWidget(self.telemetry_pill)
        self.tele_frame = tele_frame

        # Focused primary toolbar actions (monochrome crisp pills + overflow menu)
        self.brief_btn = QPushButton("✦ Briefing")
        self.brief_btn.setObjectName("QuickActionPill")
        self.brief_btn.setToolTip("Daily Executive Briefing")
        self.brief_btn.clicked.connect(lambda: self._submit_text("daily briefing"))

        self.screen_btn = QPushButton("⊡ Screen")
        self.screen_btn.setObjectName("QuickActionPill")
        self.screen_btn.setToolTip("Capture & analyze current screen with AI")
        self.screen_btn.clicked.connect(lambda: self._submit_text("look at my screen"))

        self.undo_btn = QPushButton("↺ Undo")
        self.undo_btn.setObjectName("QuickActionPill")
        self.undo_btn.setToolTip("Undo last reversible ULTRON action")
        self.undo_btn.clicked.connect(lambda: self._submit_text("undo last action"))

        self.tools_btn = QToolButton()
        self.tools_btn.setText("More")
        self.tools_btn.setObjectName("QuickActionPill")
        self.tools_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tools_menu = QMenu(self.tools_btn)
        tools_menu.addAction("✦ Daily Briefing", lambda: self._submit_text("daily briefing"))
        tools_menu.addAction("⊡ Look at Screen", lambda: self._submit_text("look at my screen"))
        tools_menu.addAction("↺ Undo Last Action", lambda: self._submit_text("undo last action"))
        tools_menu.addSeparator()
        tools_menu.addAction("📋 Clipboard AI", lambda: self._submit_text("analyze clipboard"))
        tools_menu.addAction("🧠 Subconscious Status", lambda: self._submit_text("subconscious status"))
        tools_menu.addAction("💻 Open Project in VS Code", lambda: self._submit_text("open project in vscode"))
        tools_menu.addAction("🎧 List Audio Devices", lambda: self._submit_text("list audio devices"))
        tools_menu.addSeparator()
        tools_menu.addAction("🔄 Regenerate Last Reply", self._regenerate_last_reply)
        tools_menu.addAction("📄 Export Chat (.md)", self._export_current_chat)
        tools_menu.addAction("📑 Copy Last Reply", self._copy_last_reply)
        tools_menu.addAction("🔇 Mute Speech", self._on_voice_stop_requested)
        self.motion_action = tools_menu.addAction("✨ Reduced Motion", self._toggle_reduced_motion)
        self.motion_action.setCheckable(True)
        self.motion_action.setChecked(self._reduced_motion)
        tools_menu.addAction("Focus mode", lambda: self.set_compact_mode(not self._compact_mode))
        self.tools_btn.setMenu(tools_menu)

        self.wake_btn = QPushButton("Wake")
        self.wake_btn.setObjectName("GhostIconBtn")
        self.wake_btn.setCheckable(True)
        self.wake_btn.setToolTip("Toggle hands-free wake word listener")
        self.wake_btn.clicked.connect(self._toggle_wake_mode)

        self.tts_btn = QPushButton("Voice on" if self.cfg.voice.tts_enabled else "Voice off")
        self.tts_btn.setIcon(interface_icon("speaker"))
        self.tts_btn.setObjectName("GhostIconBtn")
        self.tts_btn.setCheckable(True)
        self.tts_btn.setChecked(self.cfg.voice.tts_enabled)
        self.tts_btn.setToolTip("Toggle voice speech output (TTS)")
        self.tts_btn.clicked.connect(self._toggle_tts)

        self.compact_btn = QPushButton("Spotlight")
        self.compact_btn.setObjectName("GhostIconBtn")
        self.compact_btn.setCheckable(True)
        self.compact_btn.setToolTip("Toggle Compact Spotlight Command Bar vs Full HUD")
        self.compact_btn.clicked.connect(lambda checked: self.set_compact_mode(checked))

        self.inspector_btn = QPushButton("Context")
        self.inspector_btn.setObjectName("GhostIconBtn")
        self.inspector_btn.setCheckable(True)
        self.inspector_btn.setChecked(False)
        self.inspector_btn.setToolTip("Show or hide context, goals, and system controls")
        self.inspector_btn.clicked.connect(self._toggle_inspector)

        self.settings_btn = QPushButton()
        self.settings_btn.setIcon(interface_icon("settings"))
        self.settings_btn.setObjectName("GhostIconBtn")
        self.settings_btn.setFixedSize(34, 34)
        self.settings_btn.setToolTip("Settings")
        self.settings_btn.clicked.connect(self._open_settings)

        nav_l.addWidget(self.sidebar_btn)
        nav_l.addWidget(self.core_orb)
        nav_l.addLayout(title_col)
        nav_l.addStretch(1)
        nav_l.addWidget(self.provider_badge)
        nav_l.addWidget(self.tele_frame)
        nav_l.addWidget(self.brief_btn)
        nav_l.addWidget(self.screen_btn)
        nav_l.addWidget(self.undo_btn)
        nav_l.addWidget(self.tools_btn)
        nav_l.addWidget(self.wake_btn)
        nav_l.addWidget(self.tts_btn)
        nav_l.addWidget(self.compact_btn)
        nav_l.addWidget(self.inspector_btn)
        nav_l.addWidget(self.settings_btn)
        for quiet_action in (self.tele_frame, self.brief_btn, self.screen_btn, self.undo_btn, self.compact_btn):
            quiet_action.hide()
        shell_l.addWidget(self.top_nav)

        # Lower Tri-Pane Workspace (Left Sidebar | Center Chat Stage | Right Inspector)
        outer_row = QHBoxLayout()
        outer_row.setContentsMargins(0, 0, 0, 0)
        outer_row.setSpacing(0)

        self.sidebar = self._build_left_sidebar()
        outer_row.addWidget(self.sidebar)

        stage = QWidget()
        stage_l = QVBoxLayout(stage)
        stage_l.setContentsMargins(16, 12, 16, 14)
        stage_l.setSpacing(10)

        # Live Autonomous Goal Progress Telemetry Card
        self.goal_progress_card = QFrame()
        self.goal_progress_card.setObjectName("GoalProgressCard")
        gp_l = QVBoxLayout(self.goal_progress_card)
        gp_l.setContentsMargins(12, 9, 12, 9)
        gp_l.setSpacing(5)
        self.goal_progress_lbl = QLabel("Autonomous Execution")
        self.goal_progress_lbl.setWordWrap(True)
        self.goal_progress_lbl.setStyleSheet("color:#bae6fd; font-size:12px;")
        self.goal_progress_bar = QProgressBar()
        self.goal_progress_bar.setRange(0, 0)
        gp_l.addWidget(self.goal_progress_lbl)
        gp_l.addWidget(self.goal_progress_bar)
        self.goal_progress_card.hide()
        stage_l.addWidget(self.goal_progress_card)

        # Hardware-Accelerated Animated Conversational Canvas
        self.chat_view = ChatCanvasWidget()
        self.chat_view.linkClicked.connect(self._on_link_clicked)
        self.chat_view.quickPromptRequested.connect(self._submit_text)
        self.chat_view.speakRequested.connect(self._speak_async)
        self.chat_view.regenerateRequested.connect(self._regenerate_last_reply)
        self.chat_view.editPromptRequested.connect(self._on_edit_prompt_requested)
        self.chat_view.textCopied.connect(
            lambda _t: (
                self._set_status("Copied to clipboard", "#10b981", state="idle"),
                self.toast.show_toast("Copied to clipboard", kind="success", duration_ms=1800) if hasattr(self, "toast") else None,
            )
        )
        stage_l.addWidget(self.chat_view, stretch=1)

        # Collapsible Web Sources Dropdown Bar
        self.sources_panel = QFrame()
        self.sources_panel.setObjectName("SourcesBar")
        src_layout = QHBoxLayout(self.sources_panel)
        src_layout.setContentsMargins(12, 7, 12, 7)
        src_layout.setSpacing(8)
        src_label = QLabel("Sources:")
        src_label.setStyleSheet("font-weight: 600; font-size: 12px;")
        self.sources_combo = QComboBox()
        self.sources_combo.setMinimumWidth(240)
        self.sources_open_btn = QPushButton("Open in Edge")
        self.sources_open_btn.setObjectName("QuickActionPill")
        self.sources_open_btn.clicked.connect(self._open_selected_source)
        src_layout.addWidget(src_label)
        src_layout.addWidget(self.sources_combo, stretch=1)
        src_layout.addWidget(self.sources_open_btn)
        self.sources_panel.hide()
        stage_l.addWidget(self.sources_panel)

        # Explicit Safety Confirmation Gate Banner
        self.confirm_panel = QFrame()
        self.confirm_panel.setObjectName("ConfirmBar")
        confirm_layout = QHBoxLayout(self.confirm_panel)
        confirm_layout.setContentsMargins(12, 9, 12, 9)
        confirm_layout.setSpacing(8)
        self.confirm_label = QLabel("")
        self.confirm_label.setWordWrap(True)
        self.confirm_label.setStyleSheet("color:#fde68a; font-weight:600; font-size:12.5px;")
        self.confirm_yes = QPushButton("Confirm && Execute")
        self.confirm_yes.setObjectName("CrimsonBtn")
        self.confirm_yes.clicked.connect(self._confirm_pending)
        self.confirm_no = QPushButton("Cancel")
        self.confirm_no.clicked.connect(self._cancel_pending)
        confirm_layout.addWidget(self.confirm_label, stretch=1)
        confirm_layout.addWidget(self.confirm_yes)
        confirm_layout.addWidget(self.confirm_no)
        self.confirm_panel.hide()
        stage_l.addWidget(self.confirm_panel)

        # Floating Intelligent Input Dock
        self.input_dock = QFrame()
        self.input_dock.setObjectName("InputDock")
        self.input_dock.setProperty("focused", False)
        dock_l = QVBoxLayout(self.input_dock)
        dock_l.setContentsMargins(14, 10, 12, 9)
        dock_l.setSpacing(6)

        attach_preview_row = QHBoxLayout()
        attach_preview_row.setContentsMargins(0, 0, 0, 0)
        self.attachment_chip = AttachmentChip()
        self.attachment_chip.cleared.connect(self._clear_attachment)
        attach_preview_row.addWidget(self.attachment_chip)
        attach_preview_row.addStretch()
        dock_l.addLayout(attach_preview_row)

        self.voice_bar = VoiceWaveformBar()
        self.voice_bar.muteRequested.connect(self._on_voice_stop_requested)
        dock_l.addWidget(self.voice_bar)

        self.input_box = ChatInputEdit(min_height=38, max_height=130)
        self.input_box.setPlaceholderText(
            "Message ULTRON…"
        )
        self.input_box.submitRequested.connect(self._on_send_clicked)
        self.input_box.focusChanged.connect(self._on_input_focus_changed)
        dock_l.addWidget(self.input_box)

        dock_bar = QHBoxLayout()
        dock_bar.setSpacing(6)

        self.attach_btn = attach_btn = QPushButton("Attach")
        attach_btn.setIcon(interface_icon("attach"))
        attach_btn.setObjectName("GhostIconBtn")
        attach_btn.setToolTip("Attach PDF, DOCX, CSV, Code, or Image")
        attach_btn.clicked.connect(self._pick_any_file)

        self.goal_mode_btn = QPushButton("Auto goal")
        self.goal_mode_btn.setObjectName("QuickActionPill")
        self.goal_mode_btn.setCheckable(True)
        self.goal_mode_btn.setToolTip("Enable autonomous multi-step planning & tool execution")
        self.goal_mode_btn.toggled.connect(self._on_goal_mode_toggled)

        self.shortcut_hint = QLabel("Enter send • Shift+Enter newline")
        self.shortcut_hint.setObjectName("ShortcutHint")

        self.mic_btn = QPushButton("Mic")
        self.mic_btn.setIcon(interface_icon("mic"))
        self.mic_btn.setObjectName("QuickActionPill")
        self.mic_btn.setToolTip("Push-to-talk speech recognition")
        self.mic_btn.clicked.connect(self._on_mic_clicked)

        self.send_btn = QPushButton("Send")
        self.send_btn.setIcon(interface_icon("send", "#ffffff"))
        self.send_btn.setObjectName("PrimaryBtn")
        self.send_btn.clicked.connect(self._on_send_clicked)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setIcon(interface_icon("stop", "#ffffff"))
        self.stop_btn.setObjectName("CrimsonBtn")
        self.stop_btn.setToolTip("Stop generating response & mute speech")
        self.stop_btn.clicked.connect(self._on_stop_clicked)
        self.stop_btn.hide()

        dock_bar.addWidget(attach_btn)
        dock_bar.addWidget(self.goal_mode_btn)
        dock_bar.addSpacing(4)
        dock_bar.addWidget(self.shortcut_hint)
        dock_bar.addStretch()
        dock_bar.addWidget(self.mic_btn)
        dock_bar.addWidget(self.stop_btn)
        dock_bar.addWidget(self.send_btn)
        dock_l.addLayout(dock_bar)

        stage_l.addWidget(self.input_dock)
        outer_row.addWidget(stage, stretch=1)

        self.inspector = self._build_right_inspector()
        outer_row.addWidget(self.inspector)
        shell_l.addLayout(outer_row, stretch=1)

    def _apply_styles(self) -> None:
        self.setStyleSheet(build_ultron_stylesheet(self.cfg.appearance.theme, self.cfg.appearance.accent))

    def _on_input_focus_changed(self, focused: bool) -> None:
        self.input_dock.setProperty("focused", bool(focused))
        self.input_dock.style().unpolish(self.input_dock)
        self.input_dock.style().polish(self.input_dock)

    def _toggle_reduced_motion(self, checked: bool) -> None:
        self._reduced_motion = bool(checked)
        app = QApplication.instance()
        if app is not None:
            app.setProperty("ultronReducedMotion", self._reduced_motion)
        self.cfg.appearance.reduced_motion = self._reduced_motion
        if hasattr(self, "motion_action"):
            self.motion_action.setChecked(self._reduced_motion)
        self.core_orb.set_reduced_motion(self._reduced_motion)
        self.side_orb.set_reduced_motion(self._reduced_motion)
        self.chat_view.set_reduced_motion(self._reduced_motion)
        if hasattr(self, "voice_bar"):
            self.voice_bar.set_reduced_motion(self._reduced_motion)
        if hasattr(self, "toast"):
            self.toast.set_reduced_motion(self._reduced_motion)
        save_config(self.cfg)

    def _apply_visual_preferences(self) -> None:
        appearance = self.cfg.appearance
        self.chat_view.set_avatar_visible(appearance.avatar_visible)
        self.chat_view.set_voice_visualization_enabled(appearance.voice_visualization)
        self.chat_view.set_avatar_motion_intensity(appearance.avatar_motion_intensity)
        self.chat_view.set_visual_quality(appearance.visual_quality)
        self.chat_view.set_pointer_attention_enabled(appearance.avatar_pointer_attention)
        self.voice_bar.set_mode("off")
        if not appearance.voice_visualization:
            self._set_audio_level(0.0)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        etype = event.type()
        if etype in {QEvent.Type.WindowActivate, QEvent.Type.WindowDeactivate, QEvent.Type.WindowStateChange}:
            active = self.isActiveWindow() and not self.isMinimized()
            if hasattr(self, "core_orb"):
                self.core_orb.set_window_active(active)
            if hasattr(self, "side_orb"):
                self.side_orb.set_window_active(active)
            if hasattr(self, "chat_view"):
                self.chat_view.set_window_active(active)
            if hasattr(self, "voice_bar"):
                self.voice_bar.set_window_active(active)

    def _sidebar_width(self) -> int:
        return 216 if self.cfg.appearance.compact_sidebar else SIDEBAR_WIDTH

    def _update_composer_density(self) -> None:
        if not hasattr(self, "shortcut_hint"):
            return
        center_width = self.width() - 32
        if self._sidebar_open:
            center_width -= self._sidebar_width()
        if self._inspector_open:
            center_width -= INSPECTOR_WIDTH
        self.shortcut_hint.setVisible(center_width >= 650)
        self.goal_mode_btn.setText("Auto goal" if center_width >= 470 else "Goal")

    def _apply_responsive_layout(self, width: int | None = None) -> None:
        if getattr(self, "_compact_mode", False) or not (hasattr(self, "sidebar") and hasattr(self, "inspector")):
            return
        w = int(self.width() if width is None else width)
        if w < 1040 and self._inspector_open and not self._auto_collapsed_inspector:
            self._auto_collapsed_inspector = True
            self._inspector_open = False
            self.inspector.hide()
            self.inspector.setMaximumWidth(0)
            if hasattr(self, "inspector_btn"):
                self.inspector_btn.setChecked(False)
        elif w >= 1080 and self._auto_collapsed_inspector:
            self._auto_collapsed_inspector = False
            self._inspector_open = True
            self.inspector.setMaximumWidth(INSPECTOR_WIDTH)
            self.inspector.show()
            if hasattr(self, "inspector_btn"):
                self.inspector_btn.setChecked(True)

        if w < 820 and self._sidebar_open and not self._auto_collapsed_sidebar:
            self._auto_collapsed_sidebar = True
            self._sidebar_open = False
            self.sidebar.hide()
            self.sidebar.setMaximumWidth(0)
        elif w >= 860 and self._auto_collapsed_sidebar:
            self._auto_collapsed_sidebar = False
            self._sidebar_open = True
            self.sidebar.setMaximumWidth(self._sidebar_width())
            self.sidebar.show()

        self._update_composer_density()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "toast"):
            self.toast.reposition()
        self._apply_responsive_layout(self.width())

    # ------------------------------------------------------------------
    # Tray, Hotkey, Telemetry, and Proactive Monitors
    # ------------------------------------------------------------------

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
        self.voice.warmup()
        self._ipc_thread = IPCWakeThread(self.cfg.butler.ipc_port)
        self._ipc_thread.activate_requested.connect(self.activate_from_tray)
        self._ipc_thread.start()
        self._diag_server = ProviderDiagnosticServer(
            self.brain.get_provider_diagnostics,
            self.brain.get_provider_request_logs,
            port=int(self.cfg.butler.ipc_port) + 1,
        )
        self._diag_server.start()
        self._refresh_provider_indicator()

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

    def _refresh_provider_indicator(
        self,
        *,
        status_override: str = "",
        provider_override: str = "",
        model_override: str = "",
    ) -> None:
        if not hasattr(self, "provider_badge"):
            return
        d = self.brain.get_provider_diagnostics()
        status = (status_override or str(d.get("status") or STATUS_DISCONNECTED)).upper()
        prov = provider_override or str(d.get("active_provider") or d.get("configured_provider") or "none")
        model = model_override or str(d.get("configured_model") or "")
        color_map = {
            STATUS_CONNECTED: ("#34d399", "rgba(52, 211, 153, 0.12)", "rgba(52, 211, 153, 0.35)"),
            STATUS_CONNECTING: ("#fbbf24", "rgba(251, 191, 36, 0.12)", "rgba(251, 191, 36, 0.35)"),
            STATUS_ERROR: ("#f87171", "rgba(248, 113, 113, 0.12)", "rgba(248, 113, 113, 0.38)"),
            STATUS_DISCONNECTED: ("#94a3b8", "rgba(148, 163, 184, 0.10)", "rgba(148, 163, 184, 0.25)"),
        }
        fg, bg, border = color_map.get(status, color_map[STATUS_DISCONNECTED])
        label = f"● {prov} · {model} · {status}" if model else f"● {prov} · {status}"
        self.provider_badge.setText(label)
        self.provider_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 600; color: {fg}; "
            f"background: {bg}; border: 1px solid {border}; "
            "border-radius: 10px; padding: 3px 9px;"
        )
        diag_url = self._diag_server.url if self._diag_server and self._diag_server.url else "offline"
        tip = (
            f"Configured: {d.get('configured_provider')} | Active: {prov}\n"
            f"Model: {model or 'none'} | Status: {status}\n"
            f"Requests: {d.get('total_requests', 0)} ({d.get('successful_requests', 0)} ok, {d.get('failed_requests', 0)} err)\n"
            f"Last latency: TTFT {d.get('last_first_token_ms', 0)} ms | Total {d.get('last_total_ms', 0)} ms\n"
            f"Diagnostics: {diag_url}"
        )
        if d.get("last_error"):
            tip += f"\nLast error ({d.get('last_error_kind', 'error')}): {d.get('last_error')}"
        self.provider_badge.setToolTip(tip)

    def _refresh_telemetry(self) -> None:
        try:
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory().percent
            sys_drive = (os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else "/"
            disk_gb = round(psutil.disk_usage(sys_drive).free / (1024**3), 1)
            self.telemetry_pill.setText(f"CPU {cpu:.0f}% • RAM {ram:.0f}% • Disk {disk_gb}GB")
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
                        self._append_message("ULTRON", f"**Downloads Watcher**\n\n{res['message']}", badge="AUTO")
            except Exception:
                pass

    def _on_schedules_done(self, res: dict[str, Any]) -> None:
        self._sched_busy = False
        for item in res.get("ran", []):
            self._append_message("ULTRON", f"**Scheduled: {item['title']}**\n\n{item['message']}", badge="TIMER")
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

    # ------------------------------------------------------------------
    # Smooth Layout Transitions & Sidebar/Inspector Refresh
    # ------------------------------------------------------------------

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if hasattr(self, "compact_btn"):
            self.compact_btn.setChecked(self._compact_mode)
            self.compact_btn.setText("Full HUD" if self._compact_mode else "Spotlight")
        if self._compact_mode:
            self._normal_geometry = self.geometry()
            self.sidebar.hide()
            self.inspector.hide()
            self.tele_frame.hide()
            self.brief_btn.hide()
            self.screen_btn.hide()
            self.undo_btn.hide()
            self.tools_btn.hide()
            self.chat_view.setMaximumHeight(290)
            self.resize(840, 500)
            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                self.move(geo.center().x() - self.width() // 2, geo.top() + 70)
            self.chat_view.page().runJavaScript("window.ultronScrollBottom && window.ultronScrollBottom(true);")
        else:
            if self._sidebar_open:
                self.sidebar.setMaximumWidth(self._sidebar_width())
                self.sidebar.show()
            if self._inspector_open:
                self.inspector.setMaximumWidth(INSPECTOR_WIDTH)
                self.inspector.show()
            self.tele_frame.show()
            self.brief_btn.show()
            self.screen_btn.show()
            self.undo_btn.show()
            self.tools_btn.show()
            self.chat_view.setMaximumHeight(16777215)
            if self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)
            else:
                self.resize(1380, 860)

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
        self._sidebar_open = not self._sidebar_open
        self._auto_collapsed_sidebar = False
        dur = 0 if self._reduced_motion else 210
        animate_panel_width(
            self.sidebar, self._sidebar_open, self._sidebar_width(),
            duration_ms=dur, on_finished=self._update_composer_density,
        )
        self._update_composer_density()

    def _toggle_inspector(self, checked: bool) -> None:
        self._inspector_open = bool(checked)
        self._auto_collapsed_inspector = False
        dur = 0 if self._reduced_motion else 210
        animate_panel_width(
            self.inspector, self._inspector_open, INSPECTOR_WIDTH,
            duration_ms=dur, on_finished=self._update_composer_density,
        )
        self._update_composer_density()

    def _refresh_sidebar(self) -> None:
        proj = self.brain.butler.get_active_project()
        self.active_proj_lbl.setText(f"Project: {proj['name']}" if proj else "Project: None")

        self.sessions_list.clear()
        sess_query = self.session_search_input.text().strip() if hasattr(self, "session_search_input") else ""
        sessions = (
            self.brain.butler.memory.search_sessions(sess_query)
            if sess_query
            else self.brain.butler.memory.list_sessions()
        )
        for sess in sessions:
            pinned = bool(sess.get("pinned", False))
            item = QListWidgetItem(("📌  " if pinned else "") + sess["title"])
            item.setData(Qt.ItemDataRole.UserRole, sess["id"])
            item.setData(Qt.ItemDataRole.UserRole + 1, pinned)
            item.setData(Qt.ItemDataRole.UserRole + 2, sess["title"])
            self.sessions_list.addItem(item)
            if sess["id"] == self.brain.session_id:
                self.sessions_list.setCurrentItem(item)

        self.tasks_list.clear()
        for t in self.brain.butler.memory.list_tasks(status="pending"):
            item = QListWidgetItem(f"#{t['id']}  {t['title']}")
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
                proj_tag = f" ({m['project_name']})" if m.get("project_name") else ""
                it = QListWidgetItem(f"#{m['id']} [{m['kind']}{proj_tag}] {m['fact']}")
                it.setData(Qt.ItemDataRole.UserRole, m["id"])
                it.setData(Qt.ItemDataRole.UserRole + 1, m["fact"])
                self.sub_mem_list.addItem(it)

        if hasattr(self, "sub_trace_list"):
            self.sub_trace_list.clear()
            trace = getattr(self.brain.butler.subconscious, "last_retrieval_trace", [])
            if not trace:
                self.sub_trace_list.addItem("No memories injected on last turn.")
            else:
                for tr in trace:
                    proj_tag = f" [{tr['project_name']}]" if tr.get("project_name") else ""
                    self.sub_trace_list.addItem(
                        f"[{tr.get('reason', 'match')}{proj_tag}] {str(tr.get('fact', ''))[:80]}"
                    )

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

    # ------------------------------------------------------------------
    # Sidebar & Inspector Actions
    # ------------------------------------------------------------------

    def _on_quick_provider_changed(self, provider: str) -> None:
        self.cfg.ai.provider = provider
        save_config(self.cfg)
        self.brain.startup_ai_status = validate_startup_ai_config(self.cfg)
        self.brain.butler.llm.connection_status = STATUS_DISCONNECTED
        self._refresh_provider_indicator()
        self._set_status(f"AI Backend set to {provider.upper()}", "#bd4650", state="idle")

    def _on_quick_personality_changed(self, _index: int) -> None:
        key = self.personality_quick.currentData()
        if key in BEHAVIOUR_MODES and key != self.cfg.ai.behaviour_mode:
            self.cfg.ai.behaviour_mode = str(key)
            save_config(self.cfg)
            if hasattr(self, "toast"):
                label = PERSONALITY_PRESENTATION.get(key, (str(key), ""))[0]
                self.toast.show_toast(f"Personality set to {label}", kind="success", duration_ms=1800)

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

    def _on_delete_selected_memory(self) -> None:
        item = self.sub_mem_list.currentItem() if hasattr(self, "sub_mem_list") else None
        if item is not None:
            self._on_sub_mem_double_clicked(item)

    def _on_edit_selected_memory(self) -> None:
        item = self.sub_mem_list.currentItem() if hasattr(self, "sub_mem_list") else None
        if item is None:
            return
        mid = item.data(Qt.ItemDataRole.UserRole)
        old_fact = str(item.data(Qt.ItemDataRole.UserRole + 1) or "")
        if mid is None:
            return
        new_fact, ok = QInputDialog.getText(
            self, "Edit Memory", "Update stored memory fact:", text=old_fact
        )
        if ok and new_fact.strip():
            self.brain.butler.memory.update_subconscious_memory(int(mid), new_fact.strip())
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
            self.input_box.setPlaceholderText(
                "⚡ AUTONOMOUS GOAL MODE: Describe any multi-step mission for ULTRON to complete..."
            )
        else:
            self.input_box.setPlaceholderText(
                "Message ULTRON…"
            )

    def _new_chat(self) -> None:
        self.brain.new_session("New chat")
        self.chat_view.clear_messages()
        self._update_sources_panel([])
        self._stream_chunks.clear()
        self._last_reply = ""
        self._refresh_sidebar()
        self.input_box.setFocus()

    def _on_session_clicked(self, item: QListWidgetItem) -> None:
        sid = str(item.data(Qt.ItemDataRole.UserRole) or "default")
        self.brain.switch_session(sid)
        self.chat_view.clear_messages()
        self._update_sources_panel([])
        msgs = self.brain.butler.memory.recent_messages(limit=30, session_id=sid)
        for m in msgs:
            sender = "YOU" if m["role"] == "user" else "ULTRON"
            self._append_message(sender, m["content"])

    def _on_session_context_menu(self, pos: Any) -> None:
        item = self.sessions_list.itemAt(pos)
        if item is None:
            return
        sid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not sid:
            return
        menu = QMenu(self)
        is_pinned = bool(item.data(Qt.ItemDataRole.UserRole + 1))
        act_pin = menu.addAction("Unpin conversation" if is_pinned else "Pin conversation")
        menu.addSeparator()
        act_rename = menu.addAction("✎ Rename Conversation")
        act_export = menu.addAction("📄 Export (.md)")
        act_del = menu.addAction("🗑 Delete Conversation")
        act_del.setEnabled(sid != "default")
        chosen = menu.exec(self.sessions_list.mapToGlobal(pos))
        if chosen == act_pin:
            if self.brain.butler.memory.set_session_pinned(sid, not is_pinned):
                self._refresh_sidebar()
        elif chosen == act_rename:
            original_title = str(item.data(Qt.ItemDataRole.UserRole + 2) or item.text())
            new_title, ok = QInputDialog.getText(self, "Rename Conversation", "New title:", text=original_title)
            if ok and new_title.strip() and self.brain.butler.memory.rename_session(sid, new_title.strip()):
                self._refresh_sidebar()
                if hasattr(self, "toast"):
                    self.toast.show_toast("Conversation renamed", kind="success", duration_ms=2000)
        elif chosen == act_export:
            prev_sid = self.brain.session_id
            self.brain.session_id = sid
            try:
                self._export_current_chat()
            finally:
                self.brain.session_id = prev_sid
        elif chosen == act_del and sid != "default":
            if self.brain.butler.memory.delete_session(sid):
                if self.brain.session_id == sid:
                    self.brain.switch_session("default")
                    self.chat_view.clear_messages()
                    for m in self.brain.butler.memory.recent_messages(limit=30, session_id="default"):
                        self._append_message("YOU" if m["role"] == "user" else "ULTRON", m["content"])
                self._refresh_sidebar()
                if hasattr(self, "toast"):
                    self.toast.show_toast("Conversation deleted", kind="info", duration_ms=2200)

    def _on_task_double_clicked(self, item: QListWidgetItem) -> None:
        tid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if tid:
            done = self.brain.butler.memory.complete_task(tid)
            if done:
                self._refresh_sidebar()
                self._append_message("ULTRON", f"Completed task **#{done['id']}**: {done['title']}", badge="TASK")
                self._trigger_success_pulse(f"Completed task #{done['id']}")

    # ------------------------------------------------------------------
    # State, Status, and Messaging
    # ------------------------------------------------------------------

    def _infer_core_state(self, text: str, orb_color: str) -> str:
        low = (text or "").lower()
        clr = (orb_color or "").lower()
        if any(k in low for k in ("error", "blocked", "alert", "failed")):
            return "error"
        if any(k in low for k in ("listen", "wake word")):
            return "listening"
        if any(k in low for k in ("stream", "synthesiz")):
            return "responding"
        if any(k in low for k in ("execut", "autonomous", "step ", "planning")):
            return "executing"
        if "think" in low:
            return "thinking"
        if clr == "#22c55e":
            return "listening"
        if clr == "#f59e0b":
            return "executing"
        if clr == "#bd4650":
            return "idle"
        return "idle"

    def _set_status(self, text: str, orb_color: str = "#bd4650", state: str | None = None) -> None:
        core_state = state or self._infer_core_state(text, orb_color)
        if core_state != "success" and hasattr(self, "_success_revert_timer"):
            self._success_revert_timer.stop()
        self.status_label.setText(text)
        if core_state == self._current_ui_state:
            return
        self._current_ui_state = core_state
        meta = get_state_meta(core_state)
        self.state_badge.setText(meta["badge"])
        accent = meta["accent"]
        tint = QColor(accent)
        self.state_badge.setStyleSheet(
            f"font-size: 10px; font-weight: 650; letter-spacing: .5px; padding: 3px 7px; "
            f"border-radius: 8px; background: rgba({tint.red()}, {tint.green()}, {tint.blue()}, 28); "
            f"border: 1px solid rgba({tint.red()}, {tint.green()}, {tint.blue()}, 70); color: {accent};"
        )
        if hasattr(self, "core_orb"):
            self.core_orb.set_state(core_state)
        if hasattr(self, "side_orb"):
            self.side_orb.set_state(core_state)
        if hasattr(self, "side_state_lbl"):
            self.side_state_lbl.setText(meta["label"].split("•")[0].strip())
        if hasattr(self, "chat_view"):
            self.chat_view.set_core_state(core_state)

    def _trigger_success_pulse(self, label: str = "Complete", duration_ms: int = 1500) -> None:
        self._set_status(label, "#10b981", state="success")
        if hasattr(self, "_success_revert_timer"):
            self._success_revert_timer.start(max(400, int(duration_ms)))

    def _revert_from_success_state(self) -> None:
        if self.voice.is_speaking and self._voice_audio_started:
            self._set_status("Speaking response...", "#ec636c", state="speaking")
        elif self.voice.is_speaking:
            self._set_status("Preparing voice response…", "#ec636c", state="responding")
        else:
            self._set_status("Ready · Ctrl+Alt+U", "#bd4650", state="idle")

    def _set_audio_level(self, level: float) -> None:
        raw_lvl = max(0.0, min(1.0, float(level)))
        if raw_lvl > 0.008 and self.voice.is_speaking and not self._voice_audio_started:
            self._voice_audio_started = True
            if self.cfg.appearance.voice_visualization and hasattr(self, "voice_bar"):
                self.voice_bar.set_mode("speaking", "Speaking response…")
            if hasattr(self, "core_orb") and self.core_orb.state != "speaking":
                self._set_status("Speaking response…", "#ec636c", state="speaking")
        lvl = raw_lvl if self.cfg.appearance.voice_visualization else 0.0
        if abs(lvl - self._last_visual_audio_level) < 0.002:
            return
        self._last_visual_audio_level = lvl
        if hasattr(self, "core_orb"):
            self.core_orb.set_audio_level(lvl)
        if hasattr(self, "side_orb"):
            self.side_orb.set_audio_level(lvl)
        if hasattr(self, "chat_view"):
            self.chat_view.set_audio_level(lvl)
        if hasattr(self, "voice_bar"):
            self.voice_bar.set_audio_level(lvl)

    def _append_message(
        self,
        sender: str,
        text: str,
        *,
        badge: str = "",
        is_error: bool = False,
    ) -> None:
        if sender == "ULTRON":
            self._last_reply = text
        self.chat_view.append_message(
            sender,
            text,
            is_user=(sender.strip().upper() == "YOU"),
            badge=badge,
            is_error=is_error,
        )

    def _copy_last_reply(self) -> None:
        if self._last_reply:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(self._last_reply)
            self._set_status("Copied last reply to clipboard", "#10b981", state="idle")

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
        self.tts_btn.setText("Voice on" if self.cfg.voice.tts_enabled else "Voice off")
        if not self.cfg.voice.tts_enabled:
            self._speech_turn_id += 1
            self._stream_tts_active = False
            self._speech_suppressed_for_turn = True
            self._voice_audio_started = False
            self.voice.barge_in()
            self._voice_poll_timer.stop()
            self.voice_bar.set_mode("off")
            self._set_audio_level(0.0)
            if self.core_orb.state == "speaking":
                self._set_status("Voice muted", state="idle")
        save_config(self.cfg)

    def _toggle_wake_mode(self) -> None:
        if self.wake_btn.isChecked():
            existing = getattr(self, "_wake_worker", None)
            if existing is not None and existing.isRunning():
                self.voice.stop_wake_loop()
                existing.wait(500)
                if existing.isRunning():
                    self._set_status(f"Wake word active ('{self.cfg.voice.wake_word}')", "#22c55e", state="listening")
                    return
            self._voice_chat_active = True
            self.wake_btn.setText("Wake: ON")
            self._set_status(f"Wake word active ('{self.cfg.voice.wake_word}')", "#22c55e", state="listening")
            self._wake_worker = WakeWordWorker(self.voice)
            self._wake_worker.command_heard.connect(lambda cmd: self._submit_text(cmd, interaction_mode="voice"))
            self._wake_worker.status_changed.connect(lambda s: self._set_status(s, "#22c55e", state="listening"))
            self._wake_worker.start()
        else:
            self._voice_chat_active = False
            self._speech_turn_id += 1
            self._speech_suppressed_for_turn = True
            self.voice.barge_in()
            self.wake_btn.setText("Wake")
            self.voice.stop_wake_loop()
            existing = getattr(self, "_wake_worker", None)
            if existing is not None and existing.isRunning():
                existing.wait(500)
            self._set_status("Ready · Ctrl+Alt+U", "#bd4650", state="idle")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to_config()
            self.setStyleSheet(build_ultron_stylesheet(self.cfg.appearance.theme, self.cfg.appearance.accent))
            self.chat_view.set_theme(self.cfg.appearance.theme, self.cfg.appearance.accent)
            self._toggle_reduced_motion(self.cfg.appearance.reduced_motion)
            self._apply_visual_preferences()
            if self._sidebar_open:
                self.sidebar.setMaximumWidth(self._sidebar_width())
            self.tts_btn.setChecked(self.cfg.voice.tts_enabled)
            self.tts_btn.setText("Voice on" if self.cfg.voice.tts_enabled else "Voice off")
            self.personality_quick.blockSignals(True)
            self.personality_quick.setCurrentIndex(
                max(0, self.personality_quick.findData(self.cfg.ai.behaviour_mode))
            )
            self.personality_quick.blockSignals(False)
            if hasattr(self, "quick_provider_combo"):
                self.quick_provider_combo.blockSignals(True)
                self.quick_provider_combo.setCurrentText(self.cfg.ai.provider)
                self.quick_provider_combo.blockSignals(False)
            self.brain.startup_ai_status = validate_startup_ai_config(self.cfg)
            self.brain.butler.llm.connection_status = STATUS_DISCONNECTED
            self._refresh_provider_indicator()
            self._trigger_success_pulse("Settings updated")
            if hasattr(self, "toast"):
                self.toast.show_toast("Configuration updated & encrypted", kind="success", duration_ms=2400)

    def _pick_project_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Folder to Register & Index")
        if folder:
            self._submit_text(f'register project "{folder}"')

    def _clear_attachment(self) -> None:
        self._attached_file = ""
        self.attachment_chip.set_file("")

    def _pick_any_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select File or Image for ULTRON to Analyze",
            "",
            "All Supported (*.pdf *.docx *.txt *.md *.py *.csv *.tsv *.json *.xlsx *.png *.jpg *.jpeg);;All Files (*.*)",
        )
        if path:
            self._attached_file = path
            self.attachment_chip.set_file(Path(path).name)
            self.input_box.setFocus()

    def dragEnterEvent(self, event: Any) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: Any) -> None:
        urls = event.mimeData().urls()
        if not urls:
            return
        local_files = [u.toLocalFile() for u in urls[:3] if u.toLocalFile()]
        if len(local_files) == 1:
            self._attached_file = local_files[0]
            self.attachment_chip.set_file(Path(local_files[0]).name)
            self.input_box.setFocus()
        else:
            for local in local_files:
                self._submit_text(f'analyze file "{local}"')
        event.acceptProposedAction()

    # ------------------------------------------------------------------
    # Prompt Submission & Streaming Pipeline
    # ------------------------------------------------------------------

    def _on_send_clicked(self) -> None:
        text = self.input_box.toPlainText().strip()
        attached = self._attached_file.strip()
        if not text and not attached:
            return
        self.input_box.clear()
        if attached:
            self._clear_attachment()
            if text:
                combined = f'{text}\n(Context file: "{attached}")'
                if any(k in text.lower() for k in ("analyze", "summarize", "read", "inspect", "what is in")):
                    combined = f'analyze file "{attached}" — {text}'
            else:
                combined = f'analyze file "{attached}"'
            self._submit_text(combined)
            return
        self._submit_text(text)

    def _submit_text(self, text: str, interaction_mode: str = "text") -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        self._speech_turn_id += 1
        imode = "voice" if (interaction_mode or "text").strip().lower() == "voice" else "text"
        self._last_interaction_mode = imode
        self._last_user_text = text
        self._speech_suppressed_for_turn = False
        self._query_started_at = time.monotonic()
        self._ui_first_text_displayed_ms = 0.0
        self._ui_speech_gen_start_ms = 0.0
        self._append_message("YOU", text)
        auto_mode = bool(hasattr(self, "goal_mode_btn") and self.goal_mode_btn.isChecked())
        self._set_status(
            "Autonomous Goal Planning..." if auto_mode else "Processing...",
            "#f59e0b" if auto_mode else "#bd4650",
            state="executing" if auto_mode else "processing",
        )
        self._stream_chunks.clear()
        self._last_stream_render = 0.0
        self._stream_started = True
        self._cancel_event = threading.Event()
        if self.brain.butler.llm.has_fast_llm():
            self._refresh_provider_indicator(status_override=STATUS_CONNECTING)
        if hasattr(self, "stop_btn") and hasattr(self, "send_btn"):
            self.send_btn.hide()
            self.stop_btn.show()
        self.voice.stop_speaking()
        self._voice_audio_started = False
        # Text-first & separate-summary architecture: never stream raw written text/code directly to TTS during typing.
        self._stream_tts_active = False
        self.chat_view.start_stream()
        self.goal_progress_card.hide()

        cancel_ev = self._cancel_event
        worker = TaskWorker(
            lambda cb, prog: self.brain.process(
                text,
                on_stream_chunk=cb,
                on_progress=prog,
                autonomous=auto_mode,
                cancel_event=cancel_ev,
                interaction_mode=imode,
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

    def _on_stop_clicked(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        self._speech_turn_id += 1
        self._stream_tts_active = False
        self._speech_suppressed_for_turn = True
        self._voice_audio_started = False
        self.voice.barge_in()
        self._voice_poll_timer.stop()
        self._set_audio_level(0.0)
        self._set_status("Interrupted", "#f59e0b", state="interrupted")

    def _regenerate_last_reply(self) -> None:
        if self._cancel_event is not None:
            self._set_status("Wait for current generation to finish or click Stop", "#f59e0b", state="thinking")
            return
        prompt = self.brain.prepare_regenerate()
        if not prompt:
            self._set_status("Nothing to regenerate in this session", "#94a3b8", state="idle")
            return
        self.chat_view.remove_last_exchange()
        self._submit_text(prompt)

    def _export_current_chat(self) -> None:
        md = self.brain.butler.memory.export_session_markdown(self.brain.session_id)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Conversation as Markdown",
            f"ultron_chat_{self.brain.session_id}.md",
            "Markdown Files (*.md);;Text Files (*.txt);;All Files (*.*)",
        )
        if not path:
            return
        try:
            Path(path).write_text(md, encoding="utf-8")
            self._trigger_success_pulse(f"Exported conversation to {Path(path).name}")
            if hasattr(self, "toast"):
                self.toast.show_toast(f"Exported {Path(path).name}", kind="success", duration_ms=2600)
        except Exception as exc:
            self._set_status(f"Export failed: {exc}", "#ef4444", state="error")
            if hasattr(self, "toast"):
                self.toast.show_toast(f"Export failed: {exc}", kind="error", duration_ms=3500)

    def _on_edit_prompt_requested(self, text: str) -> None:
        self.input_box.setPlainText(text or "")
        self.input_box.setFocus()
        cur = self.input_box.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.input_box.setTextCursor(cur)
        if hasattr(self, "toast"):
            self.toast.show_toast("Loaded prompt into composer for editing", kind="info", duration_ms=2000)

    def _on_voice_stop_requested(self) -> None:
        self._speech_turn_id += 1
        self._voice_chat_active = False
        self._stream_tts_active = False
        self._speech_suppressed_for_turn = True
        self._voice_audio_started = False
        self.voice.barge_in()
        self._voice_poll_timer.stop()
        self.voice.stop_wake_loop()
        if hasattr(self, "voice_bar"):
            self.voice_bar.set_mode("off")
        self._set_audio_level(0.0)
        self._set_status("Voice muted", "#bd4650", state="idle")

    def _sync_voice_playback_ui(self) -> None:
        if not self.voice.is_speaking:
            self._voice_audio_started = False
            if hasattr(self, "_voice_poll_timer"):
                self._voice_poll_timer.stop()
            if hasattr(self, "voice_bar"):
                self.voice_bar.set_mode("off")
            self._set_audio_level(0.0)
            if self.core_orb.state in {"speaking", "responding"}:
                self._set_status("Ready · Ctrl+Alt+U", "#bd4650", state="idle")
        elif self._voice_audio_started:
            if hasattr(self, "voice_bar"):
                if self.cfg.appearance.voice_visualization and self.voice_bar.mode != "speaking":
                    self.voice_bar.set_mode("speaking", "Speaking response…")
                elif not self.cfg.appearance.voice_visualization:
                    self.voice_bar.set_mode("off")
            if self.core_orb.state != "speaking":
                self._set_status("Speaking response…", "#ec636c", state="speaking")
        else:
            if hasattr(self, "voice_bar"):
                self.voice_bar.set_mode("off")
            if self.core_orb.state != "responding":
                self._set_status("Preparing voice response…", "#ec636c", state="responding")

    def _on_goal_progress(self, data: dict[str, Any]) -> None:
        goal_txt = html.escape(str(data.get("goal", ""))[:90])
        steps = data.get("steps") or []
        lines = []
        latest_line = ""
        for s in steps[-6:]:
            st = s.get("status", "running")
            icon = "✅" if st == "done" else ("⚠️" if st == "error" else "⏳")
            lbl = html.escape(str(s.get("title") or s.get("tool") or f"Step {s.get('step', '')}"))
            lines.append(f"{icon} <b>Step {s.get('step')}</b>: {lbl}")
            latest_line = f"{icon} Step {s.get('step')}: {str(s.get('title') or s.get('tool') or '')}"
        body = "<br>".join(lines) or "Planning autonomous steps..."
        self.goal_progress_lbl.setText(f"<b>⚡ Goal #{data.get('run_id', '')}:</b> {goal_txt}<br>{body}")
        self.goal_progress_card.show()
        if latest_line:
            self.chat_view.update_stream_status(latest_line)
        self._set_status(f"Autonomous Step {len(steps)}...", "#f59e0b", state="executing")

    def _on_stream_chunk(self, chunk: str) -> None:
        self._stream_chunks.append(chunk)
        partial = "".join(self._stream_chunks)
        if self._stream_tts_active and self.cfg.voice.tts_enabled and not getattr(self, "_speech_suppressed_for_turn", False):
            emo, tone, pitch = self._stream_tts_mood
            queued = self.voice.feed_stream(
                partial,
                final=False,
                emotion=emo,
                tone_mode=tone,
                pitch_bias_pct=pitch,
                incremental=True,
            )
            if queued > 0:
                if self._ui_speech_gen_start_ms == 0.0 and self._query_started_at:
                    self._ui_speech_gen_start_ms = round((time.monotonic() - self._query_started_at) * 1000.0, 2)
                if self._voice_audio_started and self.cfg.appearance.voice_visualization and hasattr(self, "voice_bar"):
                    self.voice_bar.set_mode("speaking", "Speaking response…")
                if hasattr(self, "_voice_poll_timer") and not self._voice_poll_timer.isActive():
                    self._voice_poll_timer.start()
        now = time.monotonic()
        if (now - self._last_stream_render) < 0.024 and "\n" not in chunk:
            return
        self._last_stream_render = now
        partial = "".join(self._stream_chunks)
        self.chat_view.update_stream(partial)
        if self._ui_first_text_displayed_ms == 0.0 and self._query_started_at:
            self._ui_first_text_displayed_ms = round((now - self._query_started_at) * 1000.0, 2)
        if self.core_orb.state == "listening":
            return
        if self._stream_tts_active and self.voice.is_speaking and self._voice_audio_started:
            self._set_status("Speaking response…", "#ec636c", state="speaking")
        else:
            self._set_status("Writing response…", "#bd4650", state="responding")

    def _on_mic_clicked(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        self._speech_turn_id += 1
        self._stream_tts_active = False
        self._speech_suppressed_for_turn = True
        self._voice_audio_started = False
        self._voice_poll_timer.stop()
        self._set_audio_level(0.0)
        if self.voice.is_speaking:
            self.voice.barge_in()
            self._set_status("Interrupted · Listening...", "#22c55e", state="interrupted")
        else:
            self.voice.stop_speaking()
        self.mic_btn.setEnabled(False)
        self._set_status("Listening on connected microphone...", "#22c55e", state="listening")
        if hasattr(self, "voice_bar") and self.cfg.appearance.voice_visualization:
            self.voice_bar.set_mode("listening", "Listening on microphone…")
        elif hasattr(self, "voice_bar"):
            self.voice_bar.set_mode("off")
        worker = TaskWorker(self.voice.listen_once)
        worker.finished_with_result.connect(self._on_voice_heard)
        worker.failed.connect(self._on_worker_error)
        self._track_worker(worker)
        worker.start()

    def _on_voice_heard(self, res: ListenResult) -> None:
        self.mic_btn.setEnabled(True)
        if hasattr(self, "voice_bar"):
            self.voice_bar.set_mode("off")
        self._set_audio_level(0.0)
        if not res.ok:
            self._set_status("Ready · Ctrl+Alt+U", "#bd4650", state="idle")
            self._append_message("ULTRON", f"Voice input: {res.error}", badge="VOICE", is_error=True)
            return
        self._submit_text(res.text, interaction_mode="voice")

    def _on_brain_response(self, res: BrainResponse) -> None:
        self.goal_progress_card.hide()
        self._cancel_event = None
        if hasattr(self, "stop_btn") and hasattr(self, "send_btn"):
            self.stop_btn.hide()
            self.send_btn.show()
        elapsed = max(0.01, time.monotonic() - self._query_started_at) if self._query_started_at else 0.0
        if isinstance(getattr(res, "telemetry", None), dict):
            if self._ui_first_text_displayed_ms > 0.0:
                res.telemetry["first_text_displayed_ms"] = self._ui_first_text_displayed_ms
            if self._ui_speech_gen_start_ms > 0.0:
                res.telemetry["speech_gen_start_ms"] = self._ui_speech_gen_start_ms
            tts_m = getattr(self.voice, "last_tts_metrics", None) or {}
            first_aud = float(tts_m.get("tts_first_audio_ms") or 0.0)
            if first_aud > 0.0:
                res.telemetry["tts_first_audio_ms"] = first_aud
                res.telemetry["first_audio_received_ms"] = round(self._ui_speech_gen_start_ms + first_aud, 2)
                res.telemetry["first_audio_played_ms"] = round(self._ui_speech_gen_start_ms + first_aud, 2)
        ttft_ms = float((getattr(res, "telemetry", None) or {}).get("llm_ttft_ms") or 0.0)
        res_prov = str(getattr(res, "provider", "") or "")
        res_model = str(getattr(res, "model", "") or "")
        prov_tag = f"{res_prov}/{res_model}" if (res_prov in {"groq", "claude", "gemini", "openai", "ollama", "transformers"} and res_model) else ""
        if elapsed > 0 and ttft_ms > 0:
            speed_badge = f"{prov_tag + ' · ' if prov_tag else ''}{elapsed:.2f}s · TTFT {ttft_ms / 1000.0:.2f}s"
        else:
            speed_badge = f"{prov_tag + ' · ' if prov_tag else ''}{elapsed:.2f}s" if elapsed > 0 else prov_tag
        if res_prov in {"groq", "claude", "gemini", "openai", "ollama", "transformers"}:
            self._refresh_provider_indicator(
                status_override=str(getattr(res, "connection_status", "") or ""),
                provider_override=res_prov,
                model_override=res_model,
            )
        else:
            self._refresh_provider_indicator()
        comp_status = str(getattr(res, "completion_status", "completed") or "completed")
        if comp_status in {"truncated", "stream_interrupted"}:
            speed_badge = f"{speed_badge} · INCOMPLETE" if speed_badge else "INCOMPLETE"
        elif comp_status == "cancelled":
            speed_badge = f"{speed_badge} · STOPPED" if speed_badge else "STOPPED"
        self._last_reply = res.reply
        if self._stream_started:
            self._stream_started = False
            self.chat_view.finish_stream(res.reply, badge=speed_badge)
        else:
            self._append_message("ULTRON", res.reply, badge=speed_badge)

        self._update_sources_panel(res.sources)
        self._refresh_sidebar()
        self._refresh_inspector()
        was_stream_tts = self._stream_tts_active
        if res.pending_action is not None:
            self.pending_action = res.pending_action
            self.confirm_label.setText(f"⚠️ Confirmation Required: {res.pending_action.title}")
            self.confirm_panel.show()
            self._set_status(f"Awaiting Confirmation • {speed_badge}", "#f59e0b", state="executing")
        else:
            self.pending_action = None
            self.confirm_panel.hide()
            if self.core_orb.state != "listening":
                if was_stream_tts and self.voice.is_speaking and self._voice_audio_started:
                    self._set_status("Speaking response…", "#ec636c", state="speaking")
                elif was_stream_tts and self.voice.is_speaking:
                    self._set_status("Preparing voice response…", "#ec636c", state="responding")
                elif comp_status in {"truncated", "stream_interrupted"}:
                    self._set_status("Response interrupted — type 'continue' to resume", "#f59e0b", state="error")
                elif comp_status == "cancelled":
                    self._set_status("Generation stopped · Ctrl+Alt+U", "#bd4650", state="idle")
                else:
                    self._set_status(f"Ready • Responded in {speed_badge} • Ctrl+Alt+U", "#bd4650", state="idle")

        self._stream_tts_active = False
        should_speak = bool(getattr(res, "should_speak", False))
        if should_speak and self.cfg.voice.tts_enabled and not self._speech_suppressed_for_turn:
            turn_id = self._speech_turn_id
            user_prompt = self._last_user_text
            emo = getattr(res, "speak_emotion", "neutral")
            tone = getattr(res, "speak_tone", "neutral")
            fast_spoken = str(res.speak_text or "").strip()
            needs_llm_summary = (
                bool(self.cfg.voice.stream_speech)
                and self.brain.butler.llm.has_fast_llm()
                and (len(res.reply or "") > 150 or "```" in (res.reply or "") or "|" in (res.reply or ""))
            )
            if needs_llm_summary:
                self._speak_summary_async(res.reply, user_prompt, fast_spoken, turn_id, emotion=emo, tone_mode=tone)
            elif fast_spoken:
                if self._ui_speech_gen_start_ms == 0.0 and self._query_started_at:
                    self._ui_speech_gen_start_ms = round((time.monotonic() - self._query_started_at) * 1000.0, 2)
                self._speak_async(fast_spoken, emotion=emo, tone_mode=tone)

    def _confirm_pending(self) -> None:
        action = self.pending_action
        if action is None:
            return
        self.confirm_panel.hide()
        self.pending_action = None
        self._set_status(f"Executing: {action.title}", "#f59e0b", state="executing")
        worker = TaskWorker(action.executor)
        worker.finished_with_result.connect(self._on_action_executed)
        worker.failed.connect(self._on_worker_error)
        self._track_worker(worker)
        worker.start()

    def _cancel_pending(self) -> None:
        self.pending_action = None
        self.confirm_panel.hide()
        self._set_status("Ctrl+Alt+U Ready", "#bd4650", state="idle")
        self._append_message("ULTRON", "Action cancelled.")

    def _on_action_executed(self, result: dict[str, Any]) -> None:
        self._trigger_success_pulse("Action executed & verified")
        self._update_sources_panel(list(result.get("sources") or []))
        self._refresh_sidebar()
        self._refresh_inspector()
        msg = result.get("message") or result.get("raw_output") or json.dumps(result, indent=2)
        self._append_message("ULTRON", str(msg), badge="EXECUTED")
        if hasattr(self, "toast"):
            self.toast.show_toast("Action executed successfully", kind="success", duration_ms=2600)
        act_decision = decide_speech_permission(
            tts_enabled=bool(self.cfg.voice.tts_enabled),
            speech_mode=getattr(self.cfg.voice, "speech_mode", "silent_by_default"),
            interaction_mode=self._last_interaction_mode,
            reply_text="Action completed.",
            is_alert=False,
        )
        if act_decision.should_speak and not self._speech_suppressed_for_turn:
            self._speak_async("Action completed.")

    def _on_worker_error(self, err: str) -> None:
        self._cancel_event = None
        self._stream_tts_active = False
        if hasattr(self, "stop_btn") and hasattr(self, "send_btn"):
            self.stop_btn.hide()
            self.send_btn.show()
        if self._stream_started:
            self._stream_started = False
            self.chat_view.cancel_stream()
        self.goal_progress_card.hide()
        self.mic_btn.setEnabled(True)
        self._set_status("Error • Check output", "#ef4444", state="error")
        self._refresh_provider_indicator(status_override=STATUS_ERROR)
        self._append_message("ULTRON", f"Error: {err}", badge="ERROR", is_error=True)

    def _speak_summary_async(
        self,
        reply_text: str,
        user_text: str,
        fallback_spoken: str,
        turn_id: int,
        emotion: str = "neutral",
        tone_mode: str = "neutral",
    ) -> None:
        """Generate a separate concise spoken version in the background without delaying text display."""
        def _build() -> str:
            if turn_id != self._speech_turn_id or self._speech_suppressed_for_turn:
                return ""
            spoken = self.brain.build_spoken_response(
                reply_text,
                user_text=user_text,
                speak_hint="",
                llm_summarize=True,
            )
            return spoken or fallback_spoken

        def _on_ready(spoken: str) -> None:
            if not spoken or turn_id != self._speech_turn_id or self._speech_suppressed_for_turn or not self.cfg.voice.tts_enabled:
                return
            if self._ui_speech_gen_start_ms == 0.0 and self._query_started_at:
                self._ui_speech_gen_start_ms = round((time.monotonic() - self._query_started_at) * 1000.0, 2)
            self._speak_async(spoken, emotion=emotion, tone_mode=tone_mode)

        worker = TaskWorker(_build)
        worker.finished_with_result.connect(_on_ready)
        worker.failed.connect(
            lambda _e: _on_ready(fallback_spoken) if fallback_spoken else None
        )
        self._track_worker(worker)
        worker.start()

    def _speak_async(self, text: str, emotion: str = "neutral", tone_mode: str = "neutral") -> None:
        mode_cfg = resolve_behaviour_mode(getattr(self.cfg.ai, "behaviour_mode", "ultron_classic"))
        pitch = int(mode_cfg.get("pitch_pct", 0))
        self._voice_audio_started = False
        if hasattr(self, "voice_bar"):
            self.voice_bar.set_mode("off")
        self._set_status("Preparing voice response…", "#ec636c", state="responding")
        worker = TaskWorker(
            lambda: self.voice.speak_sentences(
                text,
                emotion=emotion,
                tone_mode=tone_mode,
                pitch_bias_pct=pitch,
            )
        )
        worker.finished.connect(
            lambda: (
                self.voice_bar.set_mode("off") if hasattr(self, "voice_bar") and not self.voice.is_speaking else None,
                self._set_audio_level(0.0) if not self.voice.is_speaking else None,
            self._set_status("Ready · Ctrl+Alt+U", "#bd4650", state="idle")
                if not self.voice.is_speaking and self.core_orb.state in {"speaking", "responding"}
                else None,
            )
        )
        self._track_worker(worker)
        worker.start()
        if hasattr(self, "_voice_poll_timer") and not self._voice_poll_timer.isActive():
            self._voice_poll_timer.start()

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
        if hasattr(self, "_voice_poll_timer"):
            self._voice_poll_timer.stop()
        self._ipc_thread.stop()
        self._ipc_thread.wait(1000)
        if self._diag_server is not None:
            self._diag_server.stop()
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
