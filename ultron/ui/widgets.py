"""Custom animated widgets for the redesigned ULTRON desktop UI."""

from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QTextEdit,
    QWidget,
)

from ultron.ui.theme import get_state_meta


class NeuralCoreWidget(QWidget):
    """Animated circular ULTRON neural core with state-driven orbital rings and waveform."""

    clicked = Signal()

    def __init__(
        self,
        size: int = 48,
        avatar_pixmap: QPixmap | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._core_size = max(32, int(size))
        self.setFixedSize(self._core_size, self._core_size)
        self._avatar: QPixmap | None = avatar_pixmap
        self._state: str = "idle"
        self._phase: float = 0.0
        self._reduced_motion: bool = False
        self._window_active: bool = True
        self._hovered: bool = False
        self._pulse_strength: float = 0.5
        self._audio_level: float = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(45)  # Light smooth update, paused automatically when inactive
        self._timer.timeout.connect(self._tick)

    @property
    def state(self) -> str:
        return self._state

    def set_avatar_pixmap(self, pixmap: QPixmap | None) -> None:
        self._avatar = pixmap
        self.update()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self._sync_timer()
        self.update()

    def set_window_active(self, active: bool) -> None:
        """Pause idle orbital painting when the OS window is inactive/minimized."""
        self._window_active = bool(active)
        self._sync_timer()
        if active:
            self.update()

    def set_audio_level(self, level: float) -> None:
        """Modulate orbital energy radius smoothly from live speech/mic level (0.0..1.0)."""
        self._audio_level = max(0.0, min(1.0, float(level)))
        self.update()

    def set_state(self, state: str) -> None:
        normalized = (state or "idle").strip().lower()
        if normalized not in {
            "idle",
            "listening",
            "processing",
            "thinking",
            "researching",
            "responding",
            "speaking",
            "interrupted",
            "executing",
            "success",
            "error",
        }:
            normalized = "idle"
        self._state = normalized
        if normalized == "idle":
            self._timer.setInterval(45)  # Quiet but visible breathing at idle
        else:
            self._timer.setInterval(33)  # Responsive neural animation (~30 FPS)
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        idle_paused = (not self._window_active) and (self._state == "idle")
        if self._reduced_motion or not self.isVisible() or idle_paused:
            if self._timer.isActive():
                self._timer.stop()
            return
        if not self._timer.isActive():
            self._timer.start()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:  # noqa: N802
        if self._timer.isActive():
            self._timer.stop()
        super().hideEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def _tick(self) -> None:
        speed_map = {
            "idle": 0.055,
            "listening": 0.14,
            "thinking": 0.11,
            "responding": 0.09,
            "speaking": 0.13,
            "interrupted": 0.10,
            "executing": 0.10,
            "success": 0.10,
            "error": 0.08,
        }
        step = speed_map.get(self._state, 0.04)
        self._phase = (self._phase + step) % (math.tau * 100.0)
        self._pulse_strength = 0.5 + 0.5 * math.sin(self._phase * 1.4)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w = float(self.width())
        h = float(self.height())
        cx, cy = w / 2.0, h / 2.0
        radius = min(w, h) / 2.0 - 2.0

        meta = get_state_meta(self._state)
        accent = QColor(meta["accent"])
        glow = QColor(meta["glow"])
        pulse = 0.5 if self._reduced_motion else self._pulse_strength

        # 1. Ambient radial halo behind the neural core
        halo_radius = radius + 2.0
        radial = QRadialGradient(QPointF(cx, cy), halo_radius)
        core_alpha = int(42 + 48 * pulse + (20 if self._hovered else 0))
        if self._state == "error":
            core_alpha = int(60 + 60 * pulse)
        c_center = QColor(glow)
        c_center.setAlpha(min(180, core_alpha))
        c_edge = QColor(glow)
        c_edge.setAlpha(0)
        radial.setColorAt(0.35, c_center)
        radial.setColorAt(1.0, c_edge)
        painter.setBrush(radial)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), halo_radius, halo_radius)

        # 2. Inner obsidian substrate (subtly reactive to live voice/mic amplitude)
        amp_scale = 1.0 + (0.08 * self._audio_level if not self._reduced_motion else 0.0)
        inner_r = radius * 0.72 * amp_scale
        painter.setBrush(QColor("#070c18"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

        # 3. Circular avatar artwork or synthesized core node
        if self._avatar and not self._avatar.isNull():
            clip_path = QPainterPath()
            clip_path.addEllipse(QPointF(cx, cy), inner_r - 1.0, inner_r - 1.0)
            painter.save()
            painter.setClipPath(clip_path)
            target_rect = QRectF(cx - inner_r, cy - inner_r, inner_r * 2.0, inner_r * 2.0)
            scaled = self._avatar.scaled(
                int(inner_r * 2.2),
                int(inner_r * 2.2),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - int(target_rect.width())) // 2)
            sy = max(0, (scaled.height() - int(target_rect.height())) // 2)
            painter.drawPixmap(
                target_rect.toRect(),
                scaled,
                scaled.rect().adjusted(sx, sy, -sx, -sy),
            )
            # Subtle tinted veil keyed to active state
            veil = QColor(accent)
            veil.setAlpha(28 if self._state != "error" else 55)
            painter.fillRect(target_rect, veil)
            painter.restore()
        else:
            node_grad = QRadialGradient(QPointF(cx, cy), inner_r)
            c1 = QColor(accent)
            c1.setAlpha(190)
            c2 = QColor("#091122")
            node_grad.setColorAt(0.0, c1)
            node_grad.setColorAt(0.85, c2)
            painter.setBrush(node_grad)
            painter.drawEllipse(QPointF(cx, cy), inner_r - 1.5, inner_r - 1.5)

        # 4. Outer subtle static frame ring
        frame_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 65), 1.1)
        painter.setPen(frame_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), radius * 0.88, radius * 0.88)

        # 5. State-specific dynamic orbital arcs & waveforms
        angle_deg = (self._phase * 48.0) % 360.0 if not self._reduced_motion else 0.0
        arc_rect = QRectF(cx - radius * 0.92, cy - radius * 0.92, radius * 1.84, radius * 1.84)
        inner_arc_rect = QRectF(cx - radius * 0.80, cy - radius * 0.80, radius * 1.60, radius * 1.60)

        if self._state == "idle":
            pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), int(130 + 60 * pulse)), 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(arc_rect, int((angle_deg * 0.35) * 16), 95 * 16)
            painter.drawArc(arc_rect, int((angle_deg * 0.35 + 180.0) * 16), 95 * 16)

        elif self._state == "listening":
            # Dynamic orbital waveform bars around perimeter
            bars = 16
            for i in range(bars):
                theta = (i / bars) * math.tau
                amp = 0.5 + 0.5 * math.sin(self._phase * 2.4 + i * 0.9)
                r0 = radius * 0.78
                r1 = radius * (0.86 + 0.14 * amp)
                p0 = QPointF(cx + math.cos(theta) * r0, cy + math.sin(theta) * r0)
                p1 = QPointF(cx + math.cos(theta) * r1, cy + math.sin(theta) * r1)
                b_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), int(140 + 100 * amp)), 1.8)
                b_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(b_pen)
                painter.drawLine(p0, p1)

        elif self._state in {"thinking", "responding"}:
            # Dual counter-rotating neural energy arcs
            conical = QConicalGradient(QPointF(cx, cy), -angle_deg)
            conical.setColorAt(0.0, accent)
            conical.setColorAt(0.4, QColor(accent.red(), accent.green(), accent.blue(), 30))
            conical.setColorAt(0.75, QColor(255, 255, 255, 190))
            conical.setColorAt(1.0, accent)
            arc_pen = QPen(conical, 2.2)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(arc_rect, int(angle_deg * 16), 130 * 16)
            painter.drawArc(arc_rect, int((angle_deg + 180.0) * 16), 90 * 16)

            rev_pen = QPen(QColor(125, 211, 252, 165), 1.4)
            rev_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(rev_pen)
            painter.drawArc(inner_arc_rect, int((-angle_deg * 1.35) * 16), 110 * 16)

            # Orbiting neural particles for Thinking / flowing synapse nodes for Responding
            p_count = 6 if self._state == "thinking" else 4
            orbit_r = radius * (0.91 if self._state == "thinking" else 0.85)
            for p_idx in range(p_count):
                dir_sign = 1.0 if p_idx % 2 == 0 else -1.15
                theta = math.radians(angle_deg * dir_sign) + (p_idx / p_count) * math.tau
                px = cx + math.cos(theta) * orbit_r
                py = cy + math.sin(theta) * orbit_r
                p_alpha = 215 if self._state == "thinking" else int(150 + 95 * pulse)
                p_color = QColor(186, 230, 253, p_alpha) if p_idx % 2 == 0 else QColor(accent.red(), accent.green(), accent.blue(), p_alpha)
                painter.setBrush(p_color)
                painter.setPen(Qt.PenStyle.NoPen)
                pr = 2.0 if self._state == "thinking" else 2.2
                painter.drawEllipse(QPointF(px, py), pr, pr)

        elif self._state == "speaking":
            # Harmonic concentric vocal energy ripples keyed to audio amplitude
            amp = max(0.25, self._audio_level)
            for ring_i, speed in ((0, 1.0), (1, 1.55)):
                r_wave = radius * (0.76 + 0.17 * (0.5 + 0.5 * math.sin(self._phase * speed + ring_i)))
                s_rect = QRectF(cx - r_wave, cy - r_wave, r_wave * 2.0, r_wave * 2.0)
                w_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), int(120 + 115 * amp)), 1.9 - ring_i * 0.5)
                w_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(w_pen)
                painter.drawArc(s_rect, int((angle_deg * (1.2 if ring_i == 0 else -1.5)) * 16), 150 * 16)
                painter.drawArc(s_rect, int((angle_deg * (1.2 if ring_i == 0 else -1.5) + 180.0) * 16), 110 * 16)

        elif self._state == "success":
            # Emerald verification completion ring with gentle radial bloom
            suc_pen = QPen(QColor(16, 185, 129, int(170 + 80 * pulse)), 2.3)
            suc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(suc_pen)
            painter.drawEllipse(arc_rect)
            inner_suc = QPen(QColor(110, 231, 183, int(90 + 120 * pulse)), 1.4)
            painter.setPen(inner_suc)
            painter.drawEllipse(inner_arc_rect)

        elif self._state == "executing":
            # Progressive segmented orbital sweep
            exec_pen = QPen(accent, 2.4)
            exec_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(exec_pen)
            span = int((140 + 120 * pulse) * 16)
            painter.drawArc(arc_rect, int((angle_deg * 1.1) * 16), span)
            tick_pen = QPen(QColor(251, 191, 36, 130), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(tick_pen)
            painter.drawEllipse(inner_arc_rect)

        elif self._state == "error":
            err_pen = QPen(QColor(239, 68, 68, int(170 + 80 * pulse)), 2.2)
            err_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(err_pen)
            painter.drawArc(arc_rect, int((angle_deg * 0.8) * 16), 120 * 16)
            painter.drawArc(arc_rect, int((angle_deg * 0.8 + 180.0) * 16), 120 * 16)

        # 6. Subtle inner rim highlight
        rim = QPen(QColor(226, 232, 240, 48), 0.9)
        painter.setPen(rim)
        painter.drawEllipse(QPointF(cx, cy), inner_r, inner_r)


class ChatInputEdit(QTextEdit):
    """Auto-expanding multi-line prompt editor supporting Enter=Send and Shift+Enter=Newline."""

    submitRequested = Signal()
    focusChanged = Signal(bool)

    def __init__(
        self,
        min_height: int = 38,
        max_height: int = 128,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PromptEdit")
        self._min_height = min_height
        self._max_height = max_height
        self.setAcceptRichText(False)
        self.setTabChangesFocus(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self._min_height)
        self.textChanged.connect(self._adjust_height)

    def _adjust_height(self) -> None:
        doc_height = int(self.document().size().height()) + 10
        target = max(self._min_height, min(self._max_height, doc_height))
        if self.height() != target:
            self.setFixedHeight(target)
        # Keep scrollbar hidden unless overflowed
        if doc_height <= self._max_height:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        else:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def focusInEvent(self, event) -> None:  # noqa: N802
        self.focusChanged.emit(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.focusChanged.emit(False)
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if mods & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            if not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
                event.accept()
                self.submitRequested.emit()
                return
        super().keyPressEvent(event)


class AttachmentChip(QFrame):
    """Compact pill chip previewing an attached file inside the floating input dock."""

    cleared = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AttachmentChip")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 6, 4)
        layout.setSpacing(6)

        self.icon_label = QLabel("📎")
        self.icon_label.setStyleSheet("font-size: 12px;")
        self.name_label = QLabel("")
        self.name_label.setStyleSheet("font-size: 11.5px; font-weight: 600; color: #bae6fd;")
        self.clear_btn = QPushButton("✕")
        self.clear_btn.setFixedSize(22, 22)
        self.clear_btn.setStyleSheet(
            "QPushButton { background: rgba(15, 23, 42, 0.55); border: 1px solid rgba(56, 189, 248, 0.25); "
            "border-radius: 11px; color: #94a3b8; font-size: 11px; padding: 0px; font-weight: 700; }"
            "QPushButton:hover { color: #ffffff; background: rgba(239, 68, 68, 0.35); border-color: rgba(239, 68, 68, 0.6); }"
        )
        self.clear_btn.setToolTip("Remove attached file")
        self.clear_btn.clicked.connect(self.cleared.emit)

        layout.addWidget(self.icon_label)
        layout.addWidget(self.name_label)
        layout.addWidget(self.clear_btn)
        self.hide()

    def set_file(self, filename: str) -> None:
        clean = (filename or "").strip()
        if not clean:
            self.hide()
            self.name_label.setText("")
            return
        self.name_label.setText(clean)
        self.show()


def animate_panel_width(
    panel: QWidget,
    expand: bool,
    target_width: int,
    duration_ms: int = 210,
    on_finished: Callable[[], None] | None = None,
) -> QPropertyAnimation:
    """Smoothly animate a collapsible side panel's maximumWidth with OutCubic easing."""
    existing = getattr(panel, "_width_anim", None)
    if existing is not None:
        try:
            existing.stop()
        except Exception:
            pass

    if expand:
        panel.show()
        start_w = panel.maximumWidth() if panel.maximumWidth() < target_width else 0
        end_w = target_width
    else:
        start_w = panel.width() if panel.isVisible() else 0
        end_w = 0

    anim = QPropertyAnimation(panel, b"maximumWidth", panel)
    anim.setDuration(max(0, int(duration_ms)))
    anim.setStartValue(start_w)
    anim.setEndValue(end_w)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _finish() -> None:
        if not expand:
            panel.hide()
        else:
            panel.setMaximumWidth(target_width)
        if on_finished is not None:
            on_finished()

    anim.finished.connect(_finish)
    setattr(panel, "_width_anim", anim)
    anim.start()
    return anim


class _WaveCanvas(QWidget):
    """Lightweight animated multi-bar audio equalizer painted only while voice activity runs."""

    def __init__(self, bars: int = 28, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bars = [0.12] * max(8, int(bars))
        self._phase = 0.0
        self._target_energy = 0.0
        self._audio_level = 0.0
        self._has_live_audio = False
        self._mode = "off"
        self._reduced_motion = False
        self.setMinimumSize(140, 22)
        self.setFixedHeight(22)

    def set_mode(self, mode: str, reduced_motion: bool = False) -> None:
        self._mode = mode
        self._reduced_motion = bool(reduced_motion)
        self._has_live_audio = False
        self._audio_level = 0.0
        if mode == "off":
            self._bars = [0.08] * len(self._bars)
            self._target_energy = 0.0
        else:
            self._bars = [0.08] * len(self._bars)
            self._target_energy = 0.0
        self.update()

    def pulse(self, level: float = 0.75) -> None:
        self._target_energy = max(self._target_energy, min(1.0, max(0.05, float(level))))

    def set_audio_level(self, level: float) -> None:
        """Drive the equalizer from normalized microphone or playback PCM samples."""
        self._audio_level = max(0.0, min(1.0, float(level)))
        self._has_live_audio = True

    def step_wave(self) -> None:
        self._phase = (self._phase + (0.42 if self._mode == "listening" else 0.34)) % (math.tau * 100.0)
        target = self._audio_level if self._has_live_audio else 0.0
        self._target_energy += (target - self._target_energy) * 0.48
        base = max(0.035, self._target_energy)
        n = len(self._bars)
        for i in range(n):
            env = 0.42 + 0.58 * math.sin((i + 1) / (n + 1) * math.pi)
            mod = 0.40 + 0.60 * abs(math.sin(self._phase + i * 0.65))
            self._bars[i] = max(0.14, min(1.0, base * env * mod))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        n = len(self._bars)
        if n <= 0 or w <= 0:
            return
        step = w / n
        bar_w = max(2.0, min(4.2, step * 0.56))
        grad = QLinearGradient(0.0, 0.0, w, 0.0)
        tint = QColor(get_state_meta("listening" if self._mode == "listening" else "speaking")["accent"])
        grad.setColorAt(0.0, tint.darker(118))
        grad.setColorAt(0.5, tint.lighter(112))
        grad.setColorAt(1.0, tint)
        painter.setPen(Qt.PenStyle.NoPen)
        for i, level in enumerate(self._bars):
            bh = max(3.0, (0.08 if self._reduced_motion else level) * (h - 4.0))
            x = i * step + (step - bar_w) / 2.0
            y = (h - bh) / 2.0
            painter.setOpacity(0.58 + 0.42 * level)
            painter.setBrush(grad)
            painter.drawRoundedRect(QRectF(x, y, bar_w, bh), 1.5, 1.5)
        painter.setOpacity(1.0)


class VoiceWaveformBar(QFrame):
    """Inline composer waveform for microphone capture or speech playback."""

    muteRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("VoiceWaveBar")
        self._mode = "off"
        self._reduced_motion = False
        self._window_active = True

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 8, 5)
        layout.setSpacing(10)

        self.status_lbl = QLabel("Voice Standby")
        self.status_lbl.setStyleSheet("font-size: 11.5px; font-weight: 600; color: #dc626b;")

        self.canvas = _WaveCanvas(bars=28, parent=self)

        self.stop_voice_btn = QPushButton("■ Stop Voice")
        self.stop_voice_btn.setObjectName("QuickActionPill")
        self.stop_voice_btn.setFixedHeight(24)
        self.stop_voice_btn.setToolTip("Stop current voice playback or listening")
        self.stop_voice_btn.clicked.connect(self.muteRequested.emit)

        layout.addWidget(self.status_lbl)
        layout.addWidget(self.canvas, stretch=1)
        layout.addWidget(self.stop_voice_btn)

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self.canvas.step_wave)
        self.hide()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        self.canvas.set_mode(self._mode, self._reduced_motion)
        self._sync_timer()

    def set_window_active(self, active: bool) -> None:
        self._window_active = bool(active)
        self._sync_timer()

    def _sync_timer(self) -> None:
        animate = (
            self._mode != "off" and self._window_active and self.isVisible()
            and not self._reduced_motion and self.canvas._has_live_audio
        )
        if animate and not self._timer.isActive():
            self._timer.start()
        elif not animate and self._timer.isActive():
            self._timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def set_mode(self, mode: str, label: str = "") -> None:
        norm = mode if mode in {"off", "listening", "speaking"} else "off"
        if norm == "off":
            self._mode = "off"
            self.canvas.set_mode("off", self._reduced_motion)
            if label:
                self.status_lbl.setText(label)
            if self._timer.isActive():
                self._timer.stop()
            self.hide()
            return
        if norm == self._mode:
            if label:
                self.status_lbl.setText(label)
            return
        self._mode = norm
        self.canvas.set_mode(norm, self._reduced_motion)
        self.status_lbl.setText(
            label or ("Listening on microphone…" if norm == "listening" else "Speaking response…")
        )
        self.show()
        self.canvas.step_wave()
        self._sync_timer()

    @property
    def mode(self) -> str:
        return self._mode

    def pulse_level(self, level: float = 0.75) -> None:
        self.canvas.pulse(level)

    def set_audio_level(self, level: float) -> None:
        self.canvas.set_audio_level(level)
        self._sync_timer()


class ToastBanner(QFrame):
    """Non-intrusive floating pill notification for quick UX confirmations and reminders."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ToastBanner")
        self.setProperty("kind", "info")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 7, 10, 7)
        layout.setSpacing(10)

        self.msg_lbl = QLabel("")
        self.msg_lbl.setStyleSheet("font-size: 12px; font-weight: 500; color: #f1f5f9;")
        dismiss_btn = QPushButton("✕")
        dismiss_btn.setFixedSize(20, 20)
        dismiss_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #94a3b8; font-size: 11px; padding: 0; }"
            "QPushButton:hover { color: #ffffff; }"
        )
        dismiss_btn.clicked.connect(self.hide)

        layout.addWidget(self.msg_lbl)
        layout.addWidget(dismiss_btn)

        self._reduced_motion = False
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self._fade_anim: QPropertyAnimation | None = None

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.fade_out)
        self.hide()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)

    def fade_out(self) -> None:
        if self._reduced_motion or not self.isVisible():
            self.hide()
            return
        if self._fade_anim is not None:
            self._fade_anim.stop()
        anim = QPropertyAnimation(self._effect, b"opacity", self)
        anim.setDuration(200)
        anim.setStartValue(float(self._effect.opacity()))
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(self.hide)
        self._fade_anim = anim
        anim.start()

    def show_toast(self, text: str, kind: str = "info", duration_ms: int = 3200) -> None:
        clean = (text or "").strip()
        if not clean:
            return
        self.msg_lbl.setText(clean[:180])
        self.setProperty("kind", kind if kind in {"info", "success", "error"} else "info")
        self.style().unpolish(self)
        self.style().polish(self)
        self.adjustSize()
        self.reposition()
        if self._fade_anim is not None:
            self._fade_anim.stop()
        if self._reduced_motion:
            self._effect.setOpacity(1.0)
            self.show()
            self.raise_()
        else:
            self._effect.setOpacity(0.0)
            self.show()
            self.raise_()
            anim = QPropertyAnimation(self._effect, b"opacity", self)
            anim.setDuration(180)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fade_anim = anim
            anim.start()
        QTimer.singleShot(0, self.reposition)
        if duration_ms > 0:
            self._hide_timer.start(int(duration_ms))

    def reposition(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        pw, ph = p.width(), p.height()
        tw = min(pw - 32, max(220, self.sizeHint().width()))
        th = max(34, self.sizeHint().height())
        self.setFixedSize(tw, th)
        dock = getattr(p, "input_dock", None)
        if dock is not None and dock.isVisible():
            dock_top = dock.mapTo(p, dock.rect().topLeft()).y()
            y = max(58, dock_top - th - 10)
        else:
            y = max(58, ph - th - 170)
        self.move((pw - tw) // 2, y)


def install_tab_fade_animation(
    tabs: QTabWidget,
    is_reduced_motion: Callable[[], bool] | None = None,
) -> None:
    """Attach subtle OutCubic opacity fade-in whenever switching tabs inside QTabWidget."""

    def _on_tab_changed(_idx: int) -> None:
        if is_reduced_motion is not None and is_reduced_motion():
            return
        page = tabs.currentWidget()
        if page is None:
            return
        eff = page.graphicsEffect()
        if not isinstance(eff, QGraphicsOpacityEffect):
            eff = QGraphicsOpacityEffect(page)
            page.setGraphicsEffect(eff)
        prev = getattr(page, "_tab_fade_anim", None)
        if prev is not None:
            try:
                prev.stop()
            except Exception:
                pass
        eff.setOpacity(0.35)
        anim = QPropertyAnimation(eff, b"opacity", page)
        anim.setDuration(160)
        anim.setStartValue(0.35)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        setattr(page, "_tab_fade_anim", anim)
        anim.start()

    tabs.currentChanged.connect(_on_tab_changed)
