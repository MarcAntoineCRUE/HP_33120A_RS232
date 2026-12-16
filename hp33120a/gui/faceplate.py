"""Painted replica of the HP 33120A front panel: 14-segment display, annunciators, knob, keys.

Everything is drawn with QPainter in a fixed 1000 x 380 coordinate system that is scaled to the widget,
so the panel keeps its proportions at any size. The geometry follows the photograph of the instrument.
The widget only draws and reports mouse / keyboard input (``key_pressed``, ``knob_turned``, ``typed``);
the behaviour lives in ``core/frontpanel.py``.
"""

# pylint: disable=no-member
# (pylint cannot see PySide6 Signal.connect; E1101 is a tool false positive in this module)

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QKeyEvent, QLinearGradient, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen,
    QRadialGradient, QWheelEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..core.frontpanel import ANNUNCIATORS, DISPLAY_CELLS, Display, Key

LW, LH = 1000.0, 380.0           # logical size of the faceplate

FACE = QColor("#d7d6ce")
FACE_EDGE = QColor("#a5a49b")
KEY_FACE = QColor("#c8c7bf")
KEY_LIGHT = QColor("#e6e5de")
KEY_DARK = QColor("#8d8c84")
INK = QColor("#2a2a2a")
SHIFT_BLUE = QColor("#3466b0")
NUM_GREEN = QColor("#2e8a4c")
GRAY_TEXT = QColor("#6c6b64")
BAND = QColor("#08090b")
LIT = QColor("#c4f1ff")
UNLIT = QColor("#10202a")
DIM = QColor("#3d5560")

KNOB_CENTER = QPointF(829, 80)
KNOB_RADIUS = 70.0
KNOB_STEP_DEGREES = 14.0
CELL_PITCH, CELL_W, CELL_H = 40.0, 28.0, 52.0
CELLS_ORIGIN = QPointF(132, 52)
LONG_PRESS_MS = 2000             # "hold it down for more than 2 seconds" (dc volts)
SHIFT_LONG_MS = 1500             # hold Shift for LOCAL

# --------------------------------------------------------------------------- 14-segment glyphs
# A top, B upper right, C lower right, D bottom, E lower left, F upper left, G middle left, I middle right,
# H upper-left diagonal, J upper vertical, K upper-right diagonal, L lower-left diagonal, M lower vertical,
# N lower-right diagonal
GLYPHS = {
    "0": "ABCDEF", "1": "BC", "2": "ABDEGI", "3": "ABCDGI", "4": "BCFGI", "5": "ACDFGI", "6": "ACDEFGI",
    "7": "ABC", "8": "ABCDEFGI", "9": "ABCDFGI",
    "A": "ABCEFGI", "B": "ABCDIJM", "C": "ADEF", "D": "ABCDJM", "E": "ADEFGI", "F": "AEFGI", "G": "ACDEFI",
    "H": "BCEFGI", "I": "ADJM", "J": "BCDE", "K": "EFGKN", "L": "DEF", "M": "BCEFHK", "N": "BCEFHN",
    "O": "ABCDEF", "P": "ABEFGI", "Q": "ABCDEFN", "R": "ABEFGIN", "S": "ACDFGI", "T": "AJM", "U": "BCDEF",
    "V": "EFKL", "W": "BCEFLN", "X": "HKLN", "Y": "HKM", "Z": "ADKL",
    "-": "GI", "+": "GIJM", "%": "CFKL", "/": "KL", "<": "KN", ">": "HL", "=": "DGI", "_": "D", "?": "ABIM",
    "*": "GIHJKLMN", "±": "GIJMD", " ": "", "~": "",
}


def segment_lines(x: float, y: float, w: float, h: float) -> dict[str, tuple[QPointF, QPointF]]:
    """Segment end points inside a glyph box."""
    x0, x1, xm = x + 2, x + w - 2, x + w / 2
    y0, y1, ym = y + 2, y + h - 2, y + h / 2

    def seg(ax: float, ay: float, bx: float, by: float) -> tuple[QPointF, QPointF]:
        return QPointF(ax, ay), QPointF(bx, by)

    return {
        "A": seg(x0 + 3, y0, x1 - 3, y0), "D": seg(x0 + 3, y1, x1 - 3, y1),
        "F": seg(x0, y0 + 3, x0, ym - 3), "E": seg(x0, ym + 3, x0, y1 - 3),
        "B": seg(x1, y0 + 3, x1, ym - 3), "C": seg(x1, ym + 3, x1, y1 - 3),
        "G": seg(x0 + 3, ym, xm - 2, ym), "I": seg(xm + 2, ym, x1 - 3, ym),
        "J": seg(xm, y0 + 4, xm, ym - 4), "M": seg(xm, ym + 4, xm, y1 - 4),
        "H": seg(x0 + 4, y0 + 4, xm - 3, ym - 4), "K": seg(x1 - 4, y0 + 4, xm + 3, ym - 4),
        "L": seg(x0 + 4, y1 - 4, xm - 3, ym + 4), "N": seg(x1 - 4, y1 - 4, xm + 3, ym + 4),
    }


def split_cells(text: str) -> tuple[list[tuple[str, str]], list[int]]:
    """Text -> display cells ((char, dot) ...). '.' and ',' share the cell of the character before them.
    Also returns, for every character of ``text``, the cell it lives in."""
    cells: list[list[str]] = []
    owner: list[int] = []
    for ch in text:
        if ch in ".," and cells and not cells[-1][1]:
            cells[-1][1] = ch
        else:
            cells.append([ch.upper(), ""])
        owner.append(len(cells) - 1)
    return [(c, d) for c, d in cells][:DISPLAY_CELLS], owner


# --------------------------------------------------------------------------- key layout
class KeyDef:
    def __init__(self, key: Key, cx: float, cy: float, w: float, h: float, label: str = "", icon: str = "",
                 shifted: str = "", number: str = "", long_ms: int = 0, tip: str = ""):
        self.key = key
        self.rect = QRectF(cx - w / 2, cy - h / 2, w, h)
        self.label, self.icon, self.shifted, self.number, self.long_ms, self.tip = label, icon, shifted, number, long_ms, tip


COLS = (141.0, 229.0, 317.0, 405.0, 493.0, 581.0)
ROW1, ROW2 = 237.0, 315.0
KW, KH = 62.0, 40.0
KEYS: list[KeyDef] = [
    KeyDef(Key.SINE, COLS[0], ROW1, KW, KH, icon="sin", shifted="AM", number="1", long_ms=LONG_PRESS_MS),
    KeyDef(Key.SQUARE, COLS[1], ROW1, KW, KH, icon="squ", shifted="FM", number="2", long_ms=LONG_PRESS_MS),
    KeyDef(Key.TRIANGLE, COLS[2], ROW1, KW, KH, icon="tri", shifted="FSK", number="3", long_ms=LONG_PRESS_MS),
    KeyDef(Key.RAMP, COLS[3], ROW1, KW, KH, icon="ramp", shifted="Burst", number="4", long_ms=LONG_PRESS_MS),
    KeyDef(Key.NOISE, COLS[4], ROW1, KW, KH, label="Noise", shifted="Sweep", number="5", long_ms=LONG_PRESS_MS),
    KeyDef(Key.ARB, COLS[5], ROW1, KW, KH, label="Arb", shifted="Arb List", number="±", long_ms=LONG_PRESS_MS),
    KeyDef(Key.FREQ, COLS[0], ROW2, KW, KH, label="Freq", shifted="Freq", number="6"),
    KeyDef(Key.AMPL, COLS[1], ROW2, KW, KH, label="Ampl", shifted="Level", number="7"),
    KeyDef(Key.OFFSET, COLS[2], ROW2, KW, KH, label="Offset", shifted="% Duty", number="8", long_ms=LONG_PRESS_MS),
    KeyDef(Key.SINGLE, COLS[3], ROW2, KW, KH, label="Single", shifted="Internal", number="9"),
    KeyDef(Key.RECALL, COLS[4], ROW2, KW, KH, label="Recall", shifted="Store", number="0"),
    KeyDef(Key.ENTER_NUMBER, COLS[5], ROW2, KW, KH, label="Enter\nNumber", shifted="Cancel", number="."),
    KeyDef(Key.ENTER, 670.0, 238.0, KW, KH, label="Enter"),
    KeyDef(Key.SHIFT, 670.0, 316.0, KW, KH, label="Shift", long_ms=SHIFT_LONG_MS),
    KeyDef(Key.UP, 752.0, 208.0, 38, 30, icon="up"),
    KeyDef(Key.DOWN, 752.0, 253.0, 38, 30, icon="down"),
    KeyDef(Key.RIGHT, 752.0, 298.0, 38, 30, icon="right"),
    KeyDef(Key.LEFT, 752.0, 343.0, 38, 30, icon="left"),
]
BACK_SPACE = "Back Space"
UNIT_LABELS = (("MHz", "m Vpp"), ("kHz", "m Vrms"), ("Hz", "dBm"), (BACK_SPACE, "Recall Menu"))
TYPED_KEY_NAMES: dict[int, str] = {
    Qt.Key.Key_Up: "up", Qt.Key.Key_Down: "down", Qt.Key.Key_Left: "left", Qt.Key.Key_Right: "right",
    Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "enter", Qt.Key.Key_Escape: "escape",
    Qt.Key.Key_Backspace: "backspace",
}
POWER_RECT = QRectF(30, 248, 47, 47)


_WAVE_POLYLINES: dict[str, list[tuple[float, float]]] = {
    "squ": [(0, 1), (0, 0), (0.5, 0), (0.5, 1), (1, 1)],
    "tri": [(0, 0.5), (0.25, 0), (0.75, 1), (1, 0.5)],
    "ramp": [(0, 1), (0.7, 0), (0.7, 1), (1, 1)],
}


def wave_path(kind: str, rect: QRectF) -> QPainterPath:
    """One cycle of the function annunciators / key icons."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    path = QPainterPath()
    if kind == "sin":
        unit_points = [(i / 40, 0.5 - math.sin(i / 40 * 2 * math.pi) / 2) for i in range(41)]
    else:
        unit_points = _WAVE_POLYLINES.get(kind, _WAVE_POLYLINES["ramp"])
    for i, (u, v) in enumerate(unit_points):
        pt = QPointF(x + w * u, y + h * v)
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    return path


class FaceplateWidget(QWidget):
    key_pressed = Signal(str, bool)      # Key value, long press
    knob_turned = Signal(int)            # +1 clockwise
    typed = Signal(str)                  # PC keyboard: digits, ".", "-", "backspace", "enter", "escape", arrows
    power_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumSize(720, int(720 * LH / LW))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(False)
        self._display = Display("", off=True)
        self._blink_on = True
        self._knob_angle = 0.0
        self._down: KeyDef | None = None
        self._long_fired = False
        self._dragging_knob = False
        self._last_angle = 0.0
        self._acc = 0.0
        self._scale, self._origin = 1.0, QPointF()
        self._blink = QTimer(self, interval=450)
        self._blink.timeout.connect(self._toggle_blink)
        self._blink.start()
        self._long = QTimer(self, singleShot=True)
        self._long.timeout.connect(self._on_long)

    def sizeHint(self) -> QSize:
        return QSize(960, int(960 * LH / LW))

    # ------------------------------------------------------------------ public
    def set_display(self, display: Display) -> None:
        if display != self._display:
            self._display = display
            self._blink_on = True            # a change is always shown lit first
            self._blink.start()
            self.update()

    def display(self) -> Display:
        return self._display

    def key_rect(self, key: Key) -> QRectF:
        return next(k.rect for k in KEYS if k.key is key)

    # ------------------------------------------------------------------ geometry
    def _metrics(self) -> None:
        self._scale = min(self.width() / LW, self.height() / LH)
        self._origin = QPointF((self.width() - LW * self._scale) / 2, (self.height() - LH * self._scale) / 2)

    def to_logical(self, pos: QPointF) -> QPointF:
        self._metrics()
        return QPointF((pos.x() - self._origin.x()) / self._scale, (pos.y() - self._origin.y()) / self._scale)

    def _key_at(self, pt: QPointF) -> KeyDef | None:
        return next((k for k in KEYS if k.rect.adjusted(-2, -2, 2, 2).contains(pt)), None)

    # ------------------------------------------------------------------ input
    def _toggle_blink(self) -> None:
        self._blink_on = not self._blink_on
        d = self._display
        if d.cursor or d.flash_text or d.flashing:
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pt = self.to_logical(event.position())
        key = self._key_at(pt)
        if key is not None:
            self._down, self._long_fired = key, False
            if key.long_ms:
                self._long.start(key.long_ms)
            self.update()
        elif math.hypot(pt.x() - KNOB_CENTER.x(), pt.y() - KNOB_CENTER.y()) <= KNOB_RADIUS:
            self._dragging_knob = True
            self._last_angle = self._angle(pt)
        elif POWER_RECT.contains(pt):
            self.power_clicked.emit()

    def _angle(self, pt: QPointF) -> float:
        return math.degrees(math.atan2(pt.y() - KNOB_CENTER.y(), pt.x() - KNOB_CENTER.x()))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._dragging_knob:
            return
        angle = self._angle(self.to_logical(event.position()))
        delta = (angle - self._last_angle + 180) % 360 - 180
        self._last_angle = angle
        self._turn(delta)

    def _turn(self, degrees: float) -> None:
        self._knob_angle = (self._knob_angle + degrees) % 360
        self._acc += degrees
        while abs(self._acc) >= KNOB_STEP_DEGREES:
            step = 1 if self._acc > 0 else -1
            self._acc -= step * KNOB_STEP_DEGREES
            self.knob_turned.emit(step)
        self.update()

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:
        self._dragging_knob = False
        key, self._down = self._down, None
        self._long.stop()
        if key is not None and not self._long_fired:
            self.key_pressed.emit(key.key.value, False)
        self.update()

    def _on_long(self) -> None:
        if self._down is not None:
            self._long_fired = True
            self.key_pressed.emit(self._down.key.value, True)
            self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        steps = event.angleDelta().y() / 120
        if steps:
            self._turn(KNOB_STEP_DEGREES * (1 if steps > 0 else -1) * min(abs(steps), 5))
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        text = event.text()
        if event.key() in TYPED_KEY_NAMES:
            self.typed.emit(TYPED_KEY_NAMES[event.key()])
        elif text and text in "0123456789.-,":
            self.typed.emit("." if text == "," else text)
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self._metrics()
        p.translate(self._origin)
        p.scale(self._scale, self._scale)
        self._paint_face(p)
        self._paint_band(p)
        self._paint_display(p)
        self._paint_knob(p)
        self._paint_legends(p)
        for k in KEYS:
            self._paint_key(p, k)
        self._paint_power(p)
        self._paint_connectors(p)
        if self.hasFocus():
            p.setPen(QPen(QColor(79, 140, 255, 150), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, LW - 2, LH - 2), 16, 16)
        p.end()

    @staticmethod
    def _font(size: float, bold: bool = False, family: str = "Segoe UI") -> QFont:
        f = QFont(family)
        f.setPixelSize(int(size))
        f.setBold(bold)
        return f

    def _text(self, p: QPainter, text: str, rect: QRectF, color: QColor, size: float, bold: bool = False,
              align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignCenter) -> None:
        p.setFont(self._font(size, bold))
        p.setPen(color)
        p.drawText(rect, int(align), text)

    def _paint_face(self, p: QPainter) -> None:
        body = QRectF(0, 0, LW, LH)
        grad = QLinearGradient(0, 0, 0, LH)
        grad.setColorAt(0, FACE.lighter(106))
        grad.setColorAt(1, FACE.darker(104))
        p.setPen(QPen(FACE_EDGE, 2))
        p.setBrush(grad)
        p.drawRoundedRect(body.adjusted(1, 1, -1, -1), 18, 18)

    def _paint_band(self, p: QPainter) -> None:
        p.setPen(QPen(QColor("#1b1d20"), 2))
        p.setBrush(BAND)
        p.drawRoundedRect(QRectF(12, 10, LW - 24, 156), 8, 8)
        self._text(p, "33120A", QRectF(36, 12, 160, 24), QColor("#e8e8e8"), 20, True, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._text(p, "15 MHz FUNCTION / ARBITRARY WAVEFORM GENERATOR", QRectF(36, 34, 480, 14), QColor("#cfcfcf"), 11,
                   True, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def _paint_display(self, p: QPainter) -> None:
        d = self._display
        cells, owner = split_cells(d.text)
        hidden: set[int] = set()
        flash_off = not self._blink_on
        if flash_off and d.cursor:
            hidden = {owner[i] for i in range(*d.cursor) if i < len(owner)}
        for index in range(DISPLAY_CELLS):
            x = CELLS_ORIGIN.x() + index * CELL_PITCH
            char, dot = cells[index] if index < len(cells) else (" ", "")
            blanked = index in hidden or bool(d.flash_text and flash_off)
            lit: set[str] = set() if blanked else set(GLYPHS.get(char, ""))
            self._draw_glyph(p, x, CELLS_ORIGIN.y(), lit, bool(dot) and not blanked, dot == ",", d.off)
        if d.wave and not d.off:
            self._draw_wave_annunciator(p, d.wave)
        self._paint_annunciators(p, d, flash_off)

    def _paint_annunciators(self, p: QPainter, d: Display, flash_off: bool) -> None:
        names = ANNUNCIATORS
        width = (CELLS_ORIGIN.x() + DISPLAY_CELLS * CELL_PITCH - CELLS_ORIGIN.x() + 40) / len(names)
        for i, name in enumerate(names):
            on = name in d.annunciators and not d.off and not (name in d.flashing and flash_off)
            self._text(p, name, QRectF(CELLS_ORIGIN.x() + i * width, 130, width, 16), LIT if on else QColor("#1d2d36"),
                       10.5, on, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def _draw_glyph(self, p: QPainter, x: float, y: float, lit: set[str], dot: bool, comma: bool, off: bool) -> None:
        lines = segment_lines(x + (CELL_PITCH - CELL_W) / 2 - 4, y, CELL_W, CELL_H)
        color = DIM if off else LIT
        for name, (a, b) in lines.items():
            if name in lit:
                p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 55), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(a, b)
                p.setPen(QPen(color, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            else:
                p.setPen(QPen(UNLIT, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(a, b)
        if dot:
            cx, cy = x + (CELL_PITCH - CELL_W) / 2 - 4 + CELL_W + 5, y + CELL_H - 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawEllipse(QPointF(cx, cy), 2.4, 2.4)
            if comma:
                p.drawPolygon([QPointF(cx - 1.5, cy + 1), QPointF(cx + 1.5, cy + 1), QPointF(cx - 1.5, cy + 6)])

    def _draw_wave_annunciator(self, p: QPainter, kind: str) -> None:
        rect = QRectF(CELLS_ORIGIN.x() + DISPLAY_CELLS * CELL_PITCH + 8, 66, 34, 22)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(LIT.red(), LIT.green(), LIT.blue(), 60), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        path = wave_path({"SIN": "sin", "SQU": "squ", "TRI": "tri", "RAMP": "ramp"}[kind], rect)
        p.drawPath(path)
        p.setPen(QPen(LIT, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)

    def _paint_knob(self, p: QPainter) -> None:
        c, r = KNOB_CENTER, KNOB_RADIUS
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        shadow = QRadialGradient(c + QPointF(3, 5), r + 6)
        shadow.setColorAt(0.85, QColor(0, 0, 0, 140))
        shadow.setColorAt(1, QColor(0, 0, 0, 0))
        p.setBrush(shadow)
        p.drawEllipse(c + QPointF(3, 5), r + 6, r + 6)
        p.translate(c)
        p.rotate(self._knob_angle)
        body = QRadialGradient(QPointF(-r * 0.3, -r * 0.35), r * 1.4)
        body.setColorAt(0, QColor("#f3f2ec"))
        body.setColorAt(1, QColor("#b9b8b0"))
        p.setBrush(body)
        p.setPen(QPen(QColor("#8a8982"), 1.5))
        p.drawEllipse(QPointF(0, 0), r, r)
        p.setPen(QPen(QColor(120, 119, 112, 170), 1.4))
        for i in range(72):                                  # knurled edge
            a = math.radians(i * 5)
            p.drawLine(QPointF(math.cos(a) * (r - 5), math.sin(a) * (r - 5)), QPointF(math.cos(a) * (r - 1), math.sin(a) * (r - 1)))
        p.setPen(QPen(QColor("#9d9c94"), 1.5))
        p.setBrush(QColor("#d9d8d0"))
        p.drawEllipse(QPointF(0, 0), r - 8, r - 8)
        dimple = QRadialGradient(QPointF(r * 0.3, -r * 0.22), r * 0.3)
        dimple.setColorAt(0, QColor("#f6f5ef"))
        dimple.setColorAt(1, QColor("#b3b2aa"))
        p.setBrush(dimple)
        p.setPen(QPen(QColor("#8f8e86"), 1))
        p.drawEllipse(QPointF(r * 0.42, -r * 0.3), r * 0.28, r * 0.28)   # the finger dimple turns with the knob
        p.restore()

    # ------------------------------------------------------------------ legends
    def _paint_legends(self, p: QPainter) -> None:
        # FUNCTION / MODULATION bracket
        p.setPen(QPen(QColor("#b9b8af"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(110, 187), QPointF(278, 187))
        p.drawLine(QPointF(440, 187), QPointF(612, 187))
        self._text(p, "FUNCTION", QRectF(236, 178, 110, 18), INK, 12, True, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._text(p, "/ MODULATION", QRectF(346, 178, 110, 18), GRAY_TEXT, 12, False, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        # AM/FM bracket over the Freq and Ampl legends
        p.setPen(QPen(KEY_DARK, 1.2))
        p.drawLine(QPointF(113, 292), QPointF(113, 288))
        p.drawLine(QPointF(113, 288), QPointF(160, 288))
        p.drawLine(QPointF(202, 288), QPointF(259, 288))
        p.drawLine(QPointF(259, 288), QPointF(259, 292))
        self._text(p, "AM/FM", QRectF(160, 281, 42, 14), GRAY_TEXT, 9, False)
        # MODIFY / TRIG / STATE / LOCAL
        p.drawLine(QPointF(113, 346), QPointF(113, 351))
        p.drawLine(QPointF(113, 351), QPointF(200, 351))
        p.drawLine(QPointF(256, 351), QPointF(350, 351))
        p.drawLine(QPointF(350, 351), QPointF(350, 346))
        self._text(p, "MODIFY", QRectF(200, 342, 56, 18), INK, 10, True)
        self._text(p, "TRIG", QRectF(COLS[3] - 30, 342, 60, 18), INK, 10, True)
        self._text(p, "STATE", QRectF(COLS[4] - 30, 342, 60, 18), INK, 10, True)
        self._text(p, "LOCAL", QRectF(640, 342, 60, 18), INK, 10, True)
        # menu / arrow plates
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#c9c8c0"))
        p.drawRoundedRect(QRectF(634, 182, 74, 102), 8, 8)
        p.setBrush(QColor("#cbcac2"))
        p.drawRoundedRect(QRectF(716, 182, 74, 190), 8, 8)
        self._text(p, "MENU", QRectF(634, 186, 74, 14), INK, 12, True)
        self._text(p, "On/Off", QRectF(634, 199, 74, 13), SHIFT_BLUE, 10, False)
        # units printed next to the arrow keys
        for k, (top, bottom) in zip((KEYS[14], KEYS[15], KEYS[16], KEYS[17]), UNIT_LABELS):
            y = k.rect.center().y()
            p.setPen(QPen(QColor("#b2b1a8"), 1))
            if top != BACK_SPACE:
                p.drawLine(QPointF(797, y + 17), QPointF(866, y + 17))
            self._text(p, top, QRectF(796, y - 15, 74, 13), GRAY_TEXT, 10, False, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._text(p, bottom, QRectF(796, y - 2, 74, 13), SHIFT_BLUE if top == BACK_SPACE else GRAY_TEXT, 10, False,
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for k in KEYS[:12]:
            r = k.rect
            if k.shifted:
                self._text(p, k.shifted, QRectF(r.x() - 8, r.y() - 22, r.width() + 16, 14), SHIFT_BLUE, 10.5, False)
            if k.number:
                self._text(p, k.number, QRectF(r.x() - 19, r.center().y() - 7, 14, 14), NUM_GREEN, 11, True)
        p.setPen(Qt.PenStyle.NoPen)

    # ------------------------------------------------------------------ keys, power, connectors
    def _paint_key(self, p: QPainter, k: KeyDef) -> None:
        pressed = self._down is k
        r = k.rect.translated(0, 1.5 if pressed else 0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 60))
        p.drawRoundedRect(k.rect.translated(1.5, 2.5), 5, 5)
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0, KEY_LIGHT.darker(112) if pressed else KEY_LIGHT)
        grad.setColorAt(1, KEY_FACE.darker(115) if pressed else KEY_FACE)
        p.setPen(QPen(KEY_DARK, 1.2))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(r, 5, 5)
        if k.icon in ("sin", "squ", "tri", "ramp"):
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(INK, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(wave_path(k.icon, QRectF(r.center().x() - 11, r.y() + 8, 22, 12)))
            p.setPen(QPen(QColor(0, 0, 0, 45), 1))
            for dy in (25, 29, 33):                             # the grooves on the top row keys
                p.drawLine(QPointF(r.x() + 9, r.y() + dy), QPointF(r.right() - 9, r.y() + dy))
        elif k.icon in ("up", "down", "left", "right"):
            c = r.center()
            dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[k.icon]
            tip = QPointF(c.x() + dx * 5, c.y() + dy * 5)
            wing = QPointF(-dy, dx)
            path = QPainterPath(QPointF(tip.x() - dx * 8 + wing.x() * 8, tip.y() - dy * 8 + wing.y() * 8))
            path.lineTo(tip)
            path.lineTo(QPointF(tip.x() - dx * 8 - wing.x() * 8, tip.y() - dy * 8 - wing.y() * 8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(INK, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
        elif k.label:
            self._text(p, k.label, r.adjusted(0, -1, 0, -1), INK, 11 if "\n" not in k.label else 9, True)

    def _paint_power(self, p: QPainter) -> None:
        self._text(p, "Power", QRectF(18, 224, 70, 14), INK, 10.5, False)
        p.setPen(QPen(KEY_DARK, 1.5))
        p.setBrush(QColor("#f4f4ef"))
        p.drawRoundedRect(POWER_RECT, 5, 5)
        self._text(p, "Off", QRectF(40, 305, 40, 12), INK, 10, False, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._text(p, "On", QRectF(40, 319, 40, 12), INK, 10, False, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(INK)
        p.drawPolygon([QPointF(28, 315), QPointF(36, 315), QPointF(32, 310)])
        p.drawPolygon([QPointF(28, 330), QPointF(36, 330), QPointF(32, 325)])

    def _paint_connectors(self, p: QPainter) -> None:
        for cy in (234.0, 325.0):                                # SYNC and OUTPUT connectors
            c = QPointF(916, cy)
            ring = QRadialGradient(c - QPointF(6, 8), 40)
            ring.setColorAt(0, QColor("#f2f2ee"))
            ring.setColorAt(1, QColor("#8e8d86"))
            p.setPen(QPen(QColor("#6e6d66"), 1.5))
            p.setBrush(ring)
            p.drawEllipse(c, 29, 29)
            p.setBrush(QColor("#a9a8a0"))
            p.drawEllipse(c, 21, 21)
            p.setBrush(QColor("#2a2a2a"))
            p.drawEllipse(c, 15, 15)
            p.setBrush(QColor("#c9c9c3"))
            p.drawEllipse(c, 7, 7)
            p.setPen(QPen(QColor("#6e6d66"), 1.5))
            p.setBrush(QColor("#3a3a3a"))
            p.drawEllipse(c, 2.5, 2.5)
            p.setPen(QPen(QColor("#b0afa6"), 1.5))
            for a in (0, 180):                                   # bayonet studs
                rad = math.radians(a + 90)
                p.drawLine(c + QPointF(math.cos(rad) * 29, math.sin(rad) * 29), c + QPointF(math.cos(rad) * 33, math.sin(rad) * 33))
        self._text(p, "SYNC", QRectF(876, 180, 80, 14), INK, 11, True)
        self._text(p, "OUTPUT", QRectF(876, 270, 80, 14), INK, 11, True)
        self._text(p, "50Ω", QRectF(876, 356, 80, 14), QColor("#b0afa6"), 11, True)
        p.setPen(QPen(INK, 1.2))
        p.drawLine(QPointF(949, 252), QPointF(962, 252))              # bracket joining the two outputs
        p.drawLine(QPointF(962, 252), QPointF(962, 307))
        p.drawLine(QPointF(962, 307), QPointF(949, 307))
        self._text(p, "42V\nMax", QRectF(955, 318, 40, 28), INK, 10, True)
        p.drawLine(QPointF(976, 349), QPointF(976, 354))
        for i, half in enumerate((8, 5, 2)):
            p.drawLine(QPointF(976 - half, 354 + i * 3), QPointF(976 + half, 354 + i * 3))
