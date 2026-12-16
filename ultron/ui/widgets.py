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
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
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
        self._hovered: bool = False
        self._pulse_strength: float = 0.5

        self._timer = QTimer(self)
        self._timer.setInterval(40)  # ~25 FPS smooth, light CPU footprint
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

    def set_state(self, state: str) -> None:
        normalized = (state or "idle").strip().lower()
        if normalized not in {"idle", "listening", "thinking", "responding", "executing", "error"}:
            normalized = "idle"
        self._state = normalized
        if normalized == "idle":
            self._timer.setInterval(55)  # Gentle breathing, ultra-low CPU
        else:
            self._timer.setInterval(33)  # Responsive neural animation (~30 FPS)
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        if self._reduced_motion or not self.isVisible():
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
            "idle": 0.032,
            "listening": 0.14,
            "thinking": 0.11,
            "responding": 0.09,
            "executing": 0.10,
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

        # 2. Inner obsidian substrate
        inner_r = radius * 0.72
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
