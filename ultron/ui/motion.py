"""Small, reusable motion components for the native desktop shell."""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QVariantAnimation, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QPushButton

from ultron.ui.theme import get_state_meta
from ultron.ui.widgets import NeuralCoreWidget


def _mix_color(start: QColor, end: QColor, amount: float) -> QColor:
    return QColor.fromRgbF(
        start.redF() + (end.redF() - start.redF()) * amount,
        start.greenF() + (end.greenF() - start.greenF()) * amount,
        start.blueF() + (end.blueF() - start.blueF()) * amount,
    )


class IdentityCoreWidget(NeuralCoreWidget):
    """A vector aperture with state colors and movement driven by live audio."""

    def __init__(self, size: int = 42, parent=None) -> None:
        super().__init__(size=size, parent=parent)
        self._visual_color = QColor(get_state_meta("idle")["accent"])
        self._target_color = QColor(self._visual_color)
        self._visible_energy = 0.0
        self.setAccessibleName("ULTRON assistant status")

    def _sync_timer(self) -> None:
        if not self._window_active:
            self._timer.stop()
            return
        super()._sync_timer()

    def set_state(self, state: str) -> None:
        super().set_state(state)
        self._target_color = QColor(get_state_meta(self._state)["accent"])
        if self._reduced_motion:
            self._visual_color = QColor(self._target_color)
        self.update()

    def set_reduced_motion(self, enabled: bool) -> None:
        super().set_reduced_motion(enabled)
        if enabled:
            self._visual_color = QColor(self._target_color)
            self._visible_energy = 0.0
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(level)))

    def _tick(self) -> None:
        self._visual_color = _mix_color(self._visual_color, self._target_color, 0.24)
        target = self._audio_level if self._state in {"listening", "speaking"} else 0.0
        self._visible_energy += (target - self._visible_energy) * 0.38
        super()._tick()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 180.0, self.height() / 180.0)
        center = QPointF(90, 90)
        color = self._visual_color
        phase = self._phase
        energy = 0.0 if self._reduced_motion else self._visible_energy
        breath = 0.5 if self._reduced_motion else 0.5 + 0.5 * math.sin(phase * 1.4)

        halo = QRadialGradient(center, 88)
        halo.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), int(82 + 35 * breath + 55 * energy)))
        halo.setColorAt(0.65, QColor(color.red(), color.green(), color.blue(), 35))
        halo.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(center, 88, 88)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 95), 1.6))
        painter.drawEllipse(center, 73, 73)
        tick_count = 36 if self.width() >= 64 else 24
        for index in range(tick_count):
            angle = index * math.tau / tick_count + phase * 0.16
            inner = 65 if index % 3 == 0 else 69
            painter.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 160 if index % 3 == 0 else 80), 1.8))
            painter.drawLine(
                QPointF(90 + inner * math.cos(angle), 90 + inner * math.sin(angle)),
                QPointF(90 + 73 * math.cos(angle), 90 + 73 * math.sin(angle)),
            )

        for index, tilt in enumerate((-30.0, 34.0)):
            painter.save()
            painter.translate(center)
            painter.rotate(tilt + math.sin(phase * (0.55 + index * 0.12)) * 9)
            pen = QPen(QColor(color.red(), color.green(), color.blue(), 190 - index * 45), 2.0)
            painter.setPen(pen)
            painter.drawEllipse(QRectF(-61, -27 - energy * 3, 122, 54 + energy * 6))
            painter.restore()

        radius = 35 + breath * 1.4 + energy * 4
        core = QRadialGradient(QPointF(80, 78), 52)
        core.setColorAt(0.0, QColor("#f5f1ff"))
        core.setColorAt(0.25, color)
        core.setColorAt(0.8, QColor("#30294d"))
        core.setColorAt(1.0, QColor("#171626"))
        painter.setBrush(core)
        painter.setPen(QPen(QColor(224, 217, 255, 190), 1.5))
        facet = QPainterPath()
        for index in range(8):
            angle = math.pi / 4 * index - math.pi / 8
            point = QPointF(90 + radius * math.cos(angle), 90 + radius * math.sin(angle))
            facet.moveTo(point) if index == 0 else facet.lineTo(point)
        facet.closeSubpath()
        painter.drawPath(facet)
        painter.setPen(QPen(QColor(242, 236, 255, 125), 1.4))
        painter.drawLine(QPointF(65, 80), QPointF(90, 105))
        painter.drawLine(QPointF(90, 105), QPointF(115, 80))
        painter.drawLine(QPointF(65, 80), QPointF(115, 80))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QPointF(90, 88), 4 + energy * 2, 4 + energy * 2)

        for index in range(4):
            angle = phase * (0.45 if index % 2 == 0 else -0.4) + index * math.tau / 4
            point = QPointF(90 + 59 * math.cos(angle), 90 + 59 * math.sin(angle))
            painter.setBrush(QColor("#e7e0ff") if index % 2 == 0 else color)
            painter.drawEllipse(point, 2.6, 2.6)
        painter.end()


class MotionButton(QPushButton):
    """A short, inexpensive hover and press highlight on native buttons."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._highlight = 0.0
        self._hover = False
        self._motion = QVariantAnimation(self)
        self._motion.valueChanged.connect(self._set_highlight)
        self.pressed.connect(lambda: self._animate_highlight(1.0))
        self.released.connect(lambda: self._animate_highlight(0.55 if self._hover else 0.0))

    def _set_highlight(self, value) -> None:
        self._highlight = float(value)
        self.update()

    def _animate_highlight(self, target: float) -> None:
        app = QApplication.instance()
        self._motion.stop()
        if app is not None and bool(app.property("ultronReducedMotion")):
            self._set_highlight(target)
            return
        self._motion.setDuration(95 if target > self._highlight else 170)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.setStartValue(self._highlight)
        self._motion.setEndValue(target)
        self._motion.start()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self._animate_highlight(0.55)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._animate_highlight(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._highlight <= 0 or not self.isEnabled():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tint = QColor("#a69aff")
        tint.setAlpha(int(34 * self._highlight))
        gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0, tint)
        tint.setAlpha(int(10 * self._highlight))
        gradient.setColorAt(1, tint)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        painter.end()


def personality_icon(color: str, variant: int) -> QIcon:
    """Draw a small distinct mark for each existing personality."""
    pixmap = QPixmap(28, 28)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    accent = QColor(color)
    fill = QColor(accent)
    fill.setAlpha(34)
    painter.setBrush(fill)
    painter.setPen(QPen(accent, 1.4))
    painter.drawRoundedRect(QRectF(2, 2, 24, 24), 7, 7)
    painter.translate(14, 14)
    painter.rotate(variant * 18)
    if variant % 2:
        painter.drawEllipse(QRectF(-6, -4, 12, 8))
        painter.drawLine(QPointF(-3, 0), QPointF(3, 0))
    else:
        mark = QPainterPath(QPointF(0, -7))
        mark.lineTo(6, 0)
        mark.lineTo(0, 7)
        mark.lineTo(-6, 0)
        mark.closeSubpath()
        painter.drawPath(mark)
        painter.drawLine(QPointF(0, -4), QPointF(0, 4))
    painter.end()
    return QIcon(pixmap)


def interface_icon(name: str, color: str = "#a69aff") -> QIcon:
    """Draw a consistent set of small outline controls."""
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def line(points: tuple[tuple[float, float], ...]) -> None:
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(*point)
        painter.drawPath(path)

    if name == "menu":
        for y in (7, 12, 17):
            painter.drawLine(QPointF(4, y), QPointF(20, y))
    elif name == "plus":
        painter.drawLine(QPointF(12, 5), QPointF(12, 19))
        painter.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "mic":
        painter.drawRoundedRect(QRectF(9, 3, 6, 12), 3, 3)
        painter.drawArc(QRectF(6, 7, 12, 12), 180 * 16, 180 * 16)
        painter.drawLine(QPointF(12, 19), QPointF(12, 22))
    elif name == "speaker":
        line(((4, 9), (8, 9), (13, 5), (13, 19), (8, 15), (4, 15), (4, 9)))
        painter.drawArc(QRectF(9, 8, 9, 8), -60 * 16, 120 * 16)
    elif name == "attach":
        path = QPainterPath(QPointF(9, 13))
        path.lineTo(15, 7)
        path.cubicTo(19, 3, 22, 8, 18, 12)
        path.lineTo(10, 20)
        path.cubicTo(5, 24, 1, 18, 5, 14)
        path.lineTo(14, 5)
        painter.drawPath(path)
    elif name == "send":
        line(((3, 11), (21, 4), (15, 21), (11, 14), (3, 11)))
        painter.drawLine(QPointF(11, 14), QPointF(21, 4))
    elif name == "stop":
        painter.drawRoundedRect(QRectF(6, 6, 12, 12), 2, 2)
    elif name == "settings":
        painter.drawEllipse(QRectF(8, 8, 8, 8))
        for index in range(8):
            angle = index * math.tau / 8
            painter.drawLine(
                QPointF(12 + 6 * math.cos(angle), 12 + 6 * math.sin(angle)),
                QPointF(12 + 9 * math.cos(angle), 12 + 9 * math.sin(angle)),
            )
    painter.end()
    return QIcon(pixmap)
