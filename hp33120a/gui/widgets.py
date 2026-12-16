"""Reusable widgets: status LED, unit-aware number input, chips, translated combo, preview."""

# pylint: disable=no-member
# (pylint cannot see PySide6 Signal.connect; E1101 is a tool false positive in this module)

from __future__ import annotations

import math
import random
from collections.abc import Iterable
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QAbstractSpinBox, QButtonGroup, QComboBox, QDoubleSpinBox, QHBoxLayout, QPushButton,
    QSizePolicy, QWidget,
)

from ..i18n import tr, translator
from . import theme

FREQ_UNITS = [("mHz", 1e-3), ("Hz", 1.0), ("kHz", 1e3), ("MHz", 1e6)]
VOLT_UNITS = [("mV", 1e-3), ("V", 1.0)]
TIME_UNITS = [("ms", 1e-3), ("s", 1.0)]


def format_si(value: float | None, unit: str, digits: int = 6) -> str:
    """1234.5, 'Hz' -> '1.2345 kHz'."""
    if value is None or math.isnan(value):
        return "—"
    if math.isinf(value):
        return "∞"
    if value == 0:
        return f"0 {unit}"
    prefixes = [(1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "µ")]
    factor, prefix = prefixes[-1]          # smallest prefix when nothing matches
    for candidate_factor, candidate_prefix in prefixes:
        if abs(value) >= candidate_factor:
            factor, prefix = candidate_factor, candidate_prefix
            break
    return f"{value / factor:.{digits}g} {prefix}{unit}"


class NumberSpinBox(QDoubleSpinBox):
    """QDoubleSpinBox that hides trailing zeros (1.5 instead of 1.500000) and takes both
    ``,`` and ``.`` (main keyboard or numeric keypad) as decimal separator, whatever the
    Windows regional settings are. Typed or pasted, the separator is shown the locale's way.
    """

    SEPARATORS = (".", ",")

    def _normalize(self, text: str) -> str:
        point = self.locale().decimalPoint()
        for separator in self.SEPARATORS:
            if separator != point:
                text = text.replace(separator, point)
        return text

    def keyPressEvent(self, event: QKeyEvent) -> None:
        point = self.locale().decimalPoint()
        if event.text() in self.SEPARATORS and event.text() != point:
            event = QKeyEvent(event.type(), event.key(), event.modifiers(), point,
                              event.isAutoRepeat(), event.count())
        super().keyPressEvent(event)

    def validate(self, text: str, pos: int):
        return super().validate(self._normalize(text), pos)

    def valueFromText(self, text: str) -> float:
        return super().valueFromText(self._normalize(text))

    def textFromValue(self, value: float) -> str:
        loc = self.locale()
        text = loc.toString(value, "f", self.decimals())
        if not self.isGroupSeparatorShown():
            text = text.replace(loc.groupSeparator(), "")
        point = loc.decimalPoint()
        if point in text:
            text = text.rstrip("0").rstrip(point)
        return text


class StatusLed(QWidget):
    COLORS = {"off": "#6b7280", "ok": "#22c55e", "busy": "#f59e0b", "error": "#ef4444"}

    def __init__(self, parent: QWidget | None = None, diameter: int = 12):
        super().__init__(parent)
        self._state = "off"
        self.setFixedSize(diameter + 6, diameter + 6)

    def set_state(self, state: str) -> None:
        self._state = state if state in self.COLORS else "off"
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(self.COLORS[self._state])
        glow = QColor(c)
        glow.setAlpha(70)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(self.rect())
        p.setBrush(c)
        p.drawEllipse(self.rect().adjusted(3, 3, -3, -3))


class UnitSpinBox(QWidget):
    """Number input + unit selector. ``value()`` / ``setValue()`` work in base units."""

    valueChanged = Signal(float)

    def __init__(self, units: list[tuple[str, float]], minimum: float, maximum: float,
                 value: float = 0.0, decimals: int = 6, auto_unit: bool = True,
                 default_unit: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._min, self._max = minimum, maximum
        self._auto_unit = auto_unit
        self._spin = NumberSpinBox()
        self._spin.setDecimals(decimals)
        self._spin.setKeyboardTracking(False)
        self._spin.setAccelerated(True)
        self._spin.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToNearestValue)
        self._spin.setGroupSeparatorShown(False)   # "," is a decimal separator here
        self._combo = QComboBox()
        for label, factor in units:
            self._combo.addItem(label, factor)
        if default_unit:
            self._combo.setCurrentText(default_unit)
        self._combo.setFixedWidth(80)
        self._factor = self._combo.currentData()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._spin, 1)
        layout.addWidget(self._combo)

        self._spin.valueChanged.connect(self._on_spin_changed)
        self._combo.currentIndexChanged.connect(self._on_unit_changed)
        self._update_range()
        self.setValue(value)

    def value(self) -> float:
        return self._spin.value() * self._factor

    def setValue(self, value: float) -> None:
        value = min(max(value, self._min), self._max)
        if self._auto_unit:
            index = 0
            for i in range(self._combo.count()):
                if abs(value) >= self._combo.itemData(i) * 0.9999999:
                    index = i
            self._combo.blockSignals(True)
            self._combo.setCurrentIndex(index)
            self._combo.blockSignals(False)
            self._factor = self._combo.currentData()
            self._update_range()
        self._spin.blockSignals(True)
        self._spin.setValue(value / self._factor)
        self._spin.blockSignals(False)

    def setRange(self, minimum: float, maximum: float) -> None:
        current = self.value()
        self._min, self._max = minimum, maximum
        self._update_range()
        if not minimum <= current <= maximum:
            self.setValue(current)
            self.valueChanged.emit(self.value())

    def setToolTip(self, text: str) -> None:
        self._spin.setToolTip(text)

    def _update_range(self) -> None:
        self._spin.blockSignals(True)
        self._spin.setRange(self._min / self._factor, self._max / self._factor)
        self._spin.blockSignals(False)

    def _on_spin_changed(self, _value: float) -> None:
        self.valueChanged.emit(self.value())

    def _on_unit_changed(self) -> None:
        physical = self._spin.value() * self._factor
        self._factor = self._combo.currentData()
        self._update_range()
        self._spin.blockSignals(True)
        self._spin.setValue(physical / self._factor)
        self._spin.blockSignals(False)
        self.valueChanged.emit(self.value())


class ChoiceChips(QWidget):
    """Exclusive row of pill buttons (a modern radio group)."""

    changed = Signal(object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[object, QPushButton] = {}
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._layout.addStretch(1)

    def add_option(self, value: object, text: str) -> QPushButton:
        button = QPushButton(text)
        button.setCheckable(True)
        button.setProperty("chip", True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: self.changed.emit(value))
        self._group.addButton(button)
        self._buttons[value] = button
        self._layout.insertWidget(self._layout.count() - 1, button)
        if len(self._buttons) == 1:
            button.setChecked(True)
        return button

    def set_text(self, value: object, text: str) -> None:
        self._buttons[value].setText(text)

    def value(self) -> object | None:
        for value, button in self._buttons.items():
            if button.isChecked():
                return value
        return None

    def set_value(self, value: object) -> None:
        if value in self._buttons:
            self._buttons[value].setChecked(True)


class TrCombo(QComboBox):
    """Combo box whose items are (value, translation key); retranslates itself."""

    def __init__(self, items: list[tuple[object, str]], parent: QWidget | None = None):
        super().__init__(parent)
        self._keys: list[str] = []
        for value, key in items:
            self.addItem(tr(key), value)
            self._keys.append(key)
        translator.language_changed.connect(self._retranslate)

    def _retranslate(self, *_args: object) -> None:
        for i, key in enumerate(self._keys):
            self.setItemText(i, tr(key))

    def value(self) -> Any:
        return self.currentData()

    def set_value(self, value: object) -> None:
        index = self.findData(value)
        if index >= 0:
            self.setCurrentIndex(index)


class WaveformPreview(QWidget):
    """Small oscilloscope-like drawing of the configured waveform (two periods)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._shape = "SIN"
        self._duty = 50.0
        self._amplitude = 1.0
        self._offset = 0.0
        self._full_scale = 10.0
        self._noise = [random.Random(33120).uniform(-1, 1) for _ in range(400)]
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_params(self, shape: str, amplitude_vpp: float, offset: float,
                   duty: float = 50.0, full_scale: float = 10.0) -> None:
        self._shape, self._amplitude, self._offset = shape, amplitude_vpp, offset
        self._duty, self._full_scale = duty, full_scale
        self.update()

    def _sample(self, phase: float, index: int) -> float:
        x = phase % 1.0
        shape = self._shape
        if shape == "SIN":
            return math.sin(2 * math.pi * x)
        if shape == "SQU":
            return 1.0 if x < self._duty / 100.0 else -1.0
        if shape == "TRI":
            return 4 * x - 1 if x < 0.5 else 3 - 4 * x
        if shape == "RAMP":
            return 2 * x - 1
        if shape == "NOIS":
            return self._noise[index % len(self._noise)]
        if shape == "USER":
            t = (x - 0.5) * 16
            return 1.0 if t == 0 else math.sin(math.pi * t) / (math.pi * t)
        return 0.0  # DC

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(theme.color("border"), 1))
        p.setBrush(theme.color("input"))
        p.drawRoundedRect(rect, 10, 10)

        plot = rect.adjusted(14, 12, -14, -12)
        grid = QPen(theme.color("grid"), 1)
        p.setPen(grid)
        for i in range(1, 10):
            x = plot.left() + plot.width() * i / 10
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        for i in range(1, 8):
            y = plot.top() + plot.height() * i / 8
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        zero = QPen(theme.color("text_dim"), 1, Qt.PenStyle.DashLine)
        p.setPen(zero)
        mid = plot.center().y()
        p.drawLine(QPointF(plot.left(), mid), QPointF(plot.right(), mid))

        scale = plot.height() / 2 / max(self._full_scale, 1e-9)

        def to_y(volts: float) -> float:
            return mid - max(-self._full_scale, min(self._full_scale, volts)) * scale

        path = QPainterPath()
        n = max(int(plot.width()), 2)
        for i in range(n + 1):
            phase = 2.0 * i / n
            volts = self._offset if self._shape == "DC" else \
                self._offset + self._amplitude / 2 * self._sample(phase, i)
            point = QPointF(plot.left() + i, to_y(volts))
            if i == 0:
                path.moveTo(point)
            elif self._shape == "SQU" and self._sample(phase, i) != self._sample(2.0 * (i - 1) / n, i - 1):
                path.lineTo(QPointF(point.x(), path.currentPosition().y()))
                path.lineTo(point)
            else:
                path.lineTo(point)
        trace = QPen(theme.color("trace"), 2)
        trace.setCapStyle(Qt.PenCapStyle.RoundCap)
        trace.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(trace)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        p.setPen(theme.color("text_dim"))
        p.drawText(plot.adjusted(4, 0, 0, 0), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                   f"+{self._full_scale:g} V")
        p.drawText(plot.adjusted(4, 0, 0, 0), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
                   f"-{self._full_scale:g} V")
        p.drawText(plot.adjusted(0, 0, -4, 0), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight,
                   tr("preview.periods"))


class WaveformCanvas(QWidget):
    """One period of an arbitrary waveform. Click and drag to draw points freehand.

    ``points`` are normalized (-1 ... +1). ``edited`` is emitted while the user draws.
    """

    edited = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._points: list[float] = [0.0] * 8
        self._amplitude = 1.0      # Vpp shown on the vertical axis labels
        self._offset = 0.0
        self._last: tuple[int, float] | None = None
        self._editable = True
        self._markers: list[float] = []                      # vertical dashed lines (fractions)
        self._highlight: tuple[float, float] | None = None   # shaded band (fractions)
        self.setMinimumHeight(260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

    # ------------------------------------------------------------------ data
    def points(self) -> list[float]:
        return list(self._points)

    def set_points(self, points: Iterable[float]) -> None:
        self._points = list(points)
        self._last = None
        self.update()

    def set_scale(self, amplitude_vpp: float, offset: float) -> None:
        self._amplitude, self._offset = amplitude_vpp, offset
        self.update()

    def set_editable(self, editable: bool) -> None:
        """A read-only canvas is a plain preview: no freehand drawing."""
        self._editable = editable
        self.setCursor(Qt.CursorShape.CrossCursor if editable else Qt.CursorShape.ArrowCursor)

    def set_markers(self, fractions: Iterable[float]) -> None:
        self._markers = list(fractions)
        self.update()

    def set_highlight(self, span: tuple[float, float] | None) -> None:
        self._highlight = span
        self.update()

    # ------------------------------------------------------------------ geometry
    def _plot_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(1, 1, -1, -1).adjusted(14, 14, -14, -14)

    def _to_index_value(self, pos: QPointF) -> tuple[int, float]:
        plot = self._plot_rect()
        n = len(self._points)
        x = (pos.x() - plot.left()) / max(plot.width(), 1.0)
        index = min(max(int(x * n), 0), n - 1)
        value = 1.0 - 2.0 * (pos.y() - plot.top()) / max(plot.height(), 1.0)
        return index, max(-1.0, min(1.0, value))

    # ------------------------------------------------------------------ mouse
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._editable and event.button() == Qt.MouseButton.LeftButton:
            self._last = None
            self._draw_to(event.position())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._editable and event.buttons() & Qt.MouseButton.LeftButton:
            self._draw_to(event.position())

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:
        self._last = None

    def _draw_to(self, pos: QPointF) -> None:
        index, value = self._to_index_value(pos)
        if self._last is None:
            self._points[index] = value
        else:
            # fill every point crossed since the last event so fast strokes leave no gaps
            last_index, last_value = self._last
            step = 1 if index >= last_index else -1
            span = abs(index - last_index)
            for k in range(span + 1):
                i = last_index + step * k
                t = k / span if span else 1.0
                self._points[i] = last_value + (value - last_value) * t
        self._last = (index, value)
        self.update()
        self.edited.emit()

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(theme.color("border"), 1))
        p.setBrush(theme.color("input"))
        p.drawRoundedRect(rect, 10, 10)

        plot = self._plot_rect()
        if self._highlight is not None:
            a, b = self._highlight
            band = QColor(theme.color("accent"))
            band.setAlpha(45)
            p.fillRect(QRectF(plot.left() + plot.width() * a, plot.top(), plot.width() * (b - a), plot.height()), band)
        p.setPen(QPen(theme.color("grid"), 1))
        for i in range(1, 10):
            x = plot.left() + plot.width() * i / 10
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        for i in range(1, 8):
            y = plot.top() + plot.height() * i / 8
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        p.setPen(QPen(theme.color("text_dim"), 1, Qt.PenStyle.DashLine))
        mid = plot.center().y()
        p.drawLine(QPointF(plot.left(), mid), QPointF(plot.right(), mid))
        if self._markers:
            p.setPen(QPen(theme.color("accent"), 1, Qt.PenStyle.DotLine))
            for fraction in self._markers:
                x = plot.left() + plot.width() * fraction
                p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))

        n = len(self._points)
        half = plot.height() / 2

        def point_at(i: int) -> QPointF:
            x = plot.left() + plot.width() * (i + 0.5) / n
            return QPointF(x, mid - self._points[i] * half)

        trace = QPen(theme.color("trace"), 2)
        trace.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(trace)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        step = max(1, n // max(int(plot.width()), 1))   # decimate when there are more points than pixels
        for i in range(0, n, step):
            point = point_at(i)
            if i == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        p.drawPath(path)
        if plot.width() / n >= 6:                        # few points: show them as dots
            p.setBrush(theme.color("trace"))
            for i in range(n):
                p.drawEllipse(point_at(i), 2.5, 2.5)

        top = self._offset + self._amplitude / 2
        bottom = self._offset - self._amplitude / 2
        p.setPen(theme.color("text_dim"))
        p.drawText(plot.adjusted(4, 0, 0, 0), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                   f"{top:+.3g} V")
        p.drawText(plot.adjusted(4, 0, 0, 0), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
                   f"{bottom:+.3g} V")
        p.drawText(plot.adjusted(0, 0, -4, 0), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight,
                   tr("editor.points", count=n))
