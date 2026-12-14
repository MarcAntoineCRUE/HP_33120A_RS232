"""Drag-and-drop widgets of the signal builder: catalog, timeline, effect chain, properties.

The widgets never change the composition on their own, except the timeline while a
border is dragged (it emits ``about_to_change`` first). Drops and menu actions are
reported with signals and applied by the page, which also keeps the undo history.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QDrag, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QPushButton, QSizePolicy, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from ..core import composer as cp
from ..core.waveform import clamp
from ..i18n import tr
from . import theme
from .widgets import NumberSpinBox, TrCombo

MIME_ELEMENT = "application/x-hp33120a-element"   # a new element dragged from the catalog
MIME_BLOCK = "application/x-hp33120a-block"       # an existing block being moved
ICON_SIZE = QSize(46, 26)
WHOLE = -1                                        # "whole signal" in the target combo


# --------------------------------------------------------------------------- helpers
def element_name(kind: str) -> str:
    return tr(f"builder.el.{kind}")


def block_label(comp: cp.Composition, block: cp.Block) -> str:
    if block.category == cp.SIGNAL:
        return f"{comp.segment_index(block.uid) + 1}. {element_name(block.kind)}"
    return f"{comp.effects.index(block) + 1}. {element_name(block.kind)}"


def target_label(comp: cp.Composition, uid: int | None) -> str:
    block = comp.find(uid)
    return tr("builder.whole_signal") if block is None else block_label(comp, block)


def _trace_path(values, rect: QRectF) -> QPainterPath:
    path = QPainterPath()
    n = len(values)
    for i, v in enumerate(values):
        x = rect.left() + rect.width() * (i + 0.5) / n
        y = rect.center().y() - clamp(v) * rect.height() / 2
        path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
    return path


def shape_icon(kind: str) -> QIcon:
    """Small drawing of what an element does, in the current theme colors."""
    w, h = ICON_SIZE.width(), ICON_SIZE.height()
    pix = QPixmap(w * 2, h * 2)                 # drawn at 2x for high-DPI screens
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(0.5, 0.5, w - 1, h - 1)
    p.setPen(QPen(theme.color("border"), 1))
    p.setBrush(theme.color("input"))
    p.drawRoundedRect(rect, 5, 5)
    p.setPen(QPen(theme.color("grid"), 1))
    p.drawLine(QPointF(rect.left() + 3, rect.center().y()), QPointF(rect.right() - 3, rect.center().y()))
    element = cp.ELEMENTS[kind]
    color = theme.color("trace") if element.category == cp.SIGNAL else theme.color("accent")
    p.setPen(QPen(color, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(_trace_path(element.preview(60), rect.adjusted(4, 4, -4, -4)))
    p.end()
    return QIcon(pix)


def _is_palette_event(event: QEvent) -> bool:
    return event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange,
                            QEvent.Type.StyleChange)


def _element_from_mime(mime: QMimeData) -> str | None:
    if mime.hasFormat(MIME_ELEMENT):
        kind = bytes(mime.data(MIME_ELEMENT)).decode("ascii", "ignore")
        return kind if kind in cp.ELEMENTS else None
    return None


def _block_from_mime(mime: QMimeData) -> int | None:
    if mime.hasFormat(MIME_BLOCK):
        try:
            return int(bytes(mime.data(MIME_BLOCK)).decode("ascii"))
        except ValueError:
            return None
    return None


# --------------------------------------------------------------------------- catalog
class CatalogList(QListWidget):
    """Elements of one category; drag one out, or double-click it to add it."""

    activated_kind = Signal(str)

    def __init__(self, kinds: tuple[str, ...], parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("list")
        self.setDragEnabled(True)
        self.setDragDropMode(QListWidget.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setIconSize(ICON_SIZE)
        self.setSpacing(1)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        for kind in kinds:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, kind)
            self.addItem(item)
        self.itemDoubleClicked.connect(lambda item: self.activated_kind.emit(item.data(Qt.ItemDataRole.UserRole)))
        self.retranslate()

    def kinds(self) -> list[str]:
        return [self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count())]

    def retranslate(self) -> None:
        for i in range(self.count()):
            item = self.item(i)
            kind = item.data(Qt.ItemDataRole.UserRole)
            item.setText(element_name(kind))
            item.setToolTip(tr(f"builder.el.{kind}.desc"))
        self.refresh_icons()

    def refresh_icons(self) -> None:
        for i in range(self.count()):
            item = self.item(i)
            item.setIcon(shape_icon(item.data(Qt.ItemDataRole.UserRole)))

    def set_filter(self, text: str) -> int:
        """Hide the elements that do not match ``text``; return how many stay visible."""
        text = text.strip().lower()
        visible = 0
        for i in range(self.count()):
            item = self.item(i)
            match = not text or text in item.text().lower() or text in item.toolTip().lower()
            item.setHidden(not match)
            visible += match
        return visible

    def startDrag(self, _actions) -> None:
        item = self.currentItem()
        if item is None:
            return
        mime = QMimeData()
        mime.setData(MIME_ELEMENT, item.data(Qt.ItemDataRole.UserRole).encode("ascii"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(item.icon().pixmap(ICON_SIZE))
        drag.setHotSpot(QPoint(ICON_SIZE.width() // 2, ICON_SIZE.height() // 2))
        drag.exec(Qt.DropAction.CopyAction)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if _is_palette_event(event):
            self.refresh_icons()


class CatalogPanel(QWidget):
    """Search box plus one tab per category."""

    activated_kind = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(False)
        self.tabs.tabBar().setExpanding(True)
        self.signals = CatalogList(cp.SIGNAL_KINDS)
        self.effects = CatalogList(cp.EFFECT_KINDS)
        self.tabs.addTab(self.signals, "")
        self.tabs.addTab(self.effects, "")
        layout.addWidget(self.tabs, 1)
        for lst in (self.signals, self.effects):
            lst.activated_kind.connect(self.activated_kind)
        self.search.textChanged.connect(self._filter)

    def _filter(self, text: str) -> None:
        found_signals = self.signals.set_filter(text)
        found_effects = self.effects.set_filter(text)
        if text and found_signals == 0 and found_effects:
            self.tabs.setCurrentWidget(self.effects)
        elif text and found_effects == 0 and found_signals:
            self.tabs.setCurrentWidget(self.signals)

    def retranslate(self) -> None:
        self.search.setPlaceholderText(tr("builder.filter"))
        self.tabs.setTabText(0, tr("builder.tab.signals"))
        self.tabs.setTabText(1, tr("builder.tab.effects"))
        self.signals.retranslate()
        self.effects.retranslate()
        self._filter(self.search.text())


# --------------------------------------------------------------------------- timeline
class TimelineWidget(QWidget):
    """Signal blocks side by side, as wide as their share of the period.

    Drop a signal element between blocks to insert it, drop an effect on a block to
    attach it there, drag a block to move it, drag a border to resize two neighbours.
    """

    selected = Signal(object)              # uid or None
    signal_dropped = Signal(str, int)      # kind, insertion index
    effect_dropped = Signal(str, object)   # kind, target uid (None = whole signal)
    segment_moved = Signal(int, int)       # uid, insertion index
    action_requested = Signal(str, int)    # duplicate / delete / left / right, uid
    about_to_change = Signal()             # a border drag starts (undo checkpoint)
    changed = Signal()                     # a border moved

    HANDLE = 5      # px on each side of a border that grab it
    MARGIN = 6

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._comp: cp.Composition | None = None
        self._selected: int | None = None
        self._drop_index: int | None = None      # insertion indicator
        self._drop_target: object = None         # uid, "whole" or None, for effect drops
        self._resizing: int | None = None
        self._press: tuple[QPointF, int] | None = None
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_composition(self, comp: cp.Composition) -> None:
        self._comp = comp
        self.update()

    def set_selected(self, uid: int | None) -> None:
        self._selected = uid
        self.update()

    # ------------------------------------------------------------------ geometry
    def _plot(self) -> QRectF:
        return QRectF(self.rect()).adjusted(self.MARGIN, self.MARGIN, -self.MARGIN, -self.MARGIN)

    def _rects(self) -> list[tuple[cp.Block, QRectF]]:
        if not self._comp or not self._comp.segments:
            return []
        plot = self._plot()
        return [(block, QRectF(plot.left() + plot.width() * a, plot.top(), plot.width() * (b - a), plot.height()))
                for block, (a, b) in zip(self._comp.segments, self._comp.fractions())]

    def _boundary_at(self, x: float) -> int | None:
        rects = self._rects()
        for i, (_block, rect) in enumerate(rects[:-1]):
            if abs(x - rect.right()) <= self.HANDLE:
                return i
        return None

    def _segment_at(self, pos: QPointF) -> cp.Block | None:
        return next((block for block, rect in self._rects() if rect.contains(pos)), None)

    def _insert_index(self, x: float) -> int:
        return sum(1 for _block, rect in self._rects() if rect.center().x() < x)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(theme.color("border"), 1))
        p.setBrush(theme.color("input"))
        p.drawRoundedRect(frame, 10, 10)
        plot = self._plot()
        rects = self._rects()
        if not rects:
            p.setPen(theme.color("text_dim"))
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, tr("builder.timeline_empty"))
        metrics = QFontMetrics(self.font())
        for block, rect in rects:
            self._paint_block(p, block, rect.adjusted(1, 0, -1, 0), metrics)
        if self._drop_target == "whole":
            p.setPen(QPen(theme.color("accent"), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(plot.adjusted(-2, -2, 2, 2), 8, 8)
        if self._drop_index is not None:
            if not rects:
                x = plot.center().x()
            elif self._drop_index >= len(rects):
                x = rects[-1][1].right()
            else:
                x = rects[self._drop_index][1].left()
            p.setPen(QPen(theme.color("accent"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x, plot.top() - 2), QPointF(x, plot.bottom() + 2))

    def _paint_block(self, p: QPainter, block: cp.Block, rect: QRectF, metrics: QFontMetrics) -> None:
        is_selected = block.uid == self._selected
        is_target = block.uid == self._drop_target
        p.setPen(QPen(theme.color("accent") if (is_selected or is_target) else theme.color("border"),
                      2 if (is_selected or is_target) else 1,
                      Qt.PenStyle.DashLine if is_target else Qt.PenStyle.SolidLine))
        p.setBrush(theme.color("accent_soft") if is_selected else theme.color("surface2"))
        p.drawRoundedRect(rect, 6, 6)
        p.save()
        p.setClipRect(rect.adjusted(1, 1, -1, -1))
        wave = rect.adjusted(4, 20, -4, -16)
        p.setPen(QPen(theme.color("grid"), 1, Qt.PenStyle.DotLine))
        p.drawLine(QPointF(wave.left(), wave.center().y()), QPointF(wave.right(), wave.center().y()))
        count = int(min(max(rect.width(), 8), 400))
        p.setPen(QPen(theme.color("trace"), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(_trace_path(block.element.func(count, block.params), wave))
        text_rect = rect.adjusted(6, 2, -6, -2)
        effects = len(self._comp.effects_on(block.uid))
        badge = f"fx {effects}" if effects else ""
        badge_width = metrics.horizontalAdvance(badge) + 8 if badge else 0
        p.setPen(theme.color("text"))
        name = metrics.elidedText(block_label(self._comp, block), Qt.TextElideMode.ElideRight,
                                  int(text_rect.width() - badge_width))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, name)
        if badge and text_rect.width() > badge_width + 10:
            p.setPen(theme.color("accent"))
            p.drawText(text_rect, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, badge)
        share = 100.0 * block.params["duration"] / sum(b.params["duration"] for b in self._comp.segments)
        share_text = f"{share:.3g} %"
        if metrics.horizontalAdvance(share_text) < text_rect.width():
            p.setPen(theme.color("text_dim"))
            p.drawText(text_rect, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight, share_text)
        p.restore()

    # ------------------------------------------------------------------ mouse / keyboard
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._comp is None:
            return super().mousePressEvent(event)
        self.setFocus()
        pos = event.position()
        boundary = self._boundary_at(pos.x())
        if boundary is not None:
            self._resizing = boundary
            self.about_to_change.emit()
            return
        block = self._segment_at(pos)
        uid = block.uid if block else None
        self._press = (pos, uid) if uid is not None else None
        self.set_selected(uid)
        self.selected.emit(uid)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self._resizing is not None:
            plot = self._plot()
            self._comp.move_boundary(self._resizing, (pos.x() - plot.left()) / max(plot.width(), 1.0))
            self.update()
            self.changed.emit()
            return
        if self._press and event.buttons() & Qt.MouseButton.LeftButton:
            if (pos - self._press[0]).manhattanLength() >= QApplication.startDragDistance():
                uid = self._press[1]
                self._press = None
                self._start_move(uid)
            return
        if self._boundary_at(pos.x()) is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif self._segment_at(pos) is not None:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event) -> None:
        self._resizing = None
        self._press = None
        super().mouseReleaseEvent(event)

    def _start_move(self, uid: int) -> None:
        mime = QMimeData()
        mime.setData(MIME_BLOCK, str(uid).encode("ascii"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        block = self._comp.find(uid)
        if block is not None:
            drag.setPixmap(shape_icon(block.kind).pixmap(ICON_SIZE))
        drag.exec(Qt.DropAction.MoveAction)

    def keyPressEvent(self, event) -> None:
        if self._selected is not None:
            key = event.key()
            if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                return self.action_requested.emit("delete", self._selected)
            if key == Qt.Key.Key_Left and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return self.action_requested.emit("left", self._selected)
            if key == Qt.Key.Key_Right and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return self.action_requested.emit("right", self._selected)
        super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        block = self._segment_at(QPointF(event.pos()))
        if block is None:
            return
        self.set_selected(block.uid)
        self.selected.emit(block.uid)
        menu = QMenu(self)
        for action, key in (("duplicate", "builder.duplicate"), ("left", "builder.move_left"),
                            ("right", "builder.move_right"), ("delete", "builder.delete")):
            menu.addAction(tr(key), lambda a=action, u=block.uid: self.action_requested.emit(a, u))
        menu.exec(event.globalPos())

    # ------------------------------------------------------------------ drag and drop
    def _drop_info(self, mime: QMimeData) -> tuple[str, object] | None:
        kind = _element_from_mime(mime)
        if kind is not None:
            return ("signal" if cp.ELEMENTS[kind].category == cp.SIGNAL else "effect"), kind
        uid = _block_from_mime(mime)
        if uid is not None and self._comp is not None and self._comp.segment_index(uid) is not None:
            return "move", uid
        return None

    def dragEnterEvent(self, event) -> None:
        if self._drop_info(event.mimeData()) is None:
            return event.ignore()
        event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        info = self._drop_info(event.mimeData())
        if info is None:
            return event.ignore()
        pos = event.position()
        if info[0] == "effect":
            block = self._segment_at(pos)
            self._drop_target, self._drop_index = (block.uid if block else "whole"), None
        else:
            self._drop_target, self._drop_index = None, self._insert_index(pos.x())
        self.update()
        event.acceptProposedAction()

    def dragLeaveEvent(self, _event) -> None:
        self._drop_index = self._drop_target = None
        self.update()

    def dropEvent(self, event) -> None:
        info = self._drop_info(event.mimeData())
        target, index = self._drop_target, self._drop_index
        self._drop_index = self._drop_target = None
        self.update()
        if info is None:
            return event.ignore()
        event.acceptProposedAction()
        what, value = info
        if what == "signal":
            self.signal_dropped.emit(value, index if index is not None else len(self._comp.segments))
        elif what == "effect":
            self.effect_dropped.emit(value, None if target in (None, "whole") else target)
        elif index is not None:
            self.segment_moved.emit(value, index)


# --------------------------------------------------------------------------- effect chain
class EffectsList(QListWidget):
    """Effects in the order they are applied. Drop effects here, drag them to reorder."""

    selected = Signal(object)              # uid or None
    effect_dropped = Signal(str, int)      # kind, index (applies to the whole signal)
    effect_moved = Signal(int, int)        # uid, index
    action_requested = Signal(str, int)    # duplicate / delete / up / down, uid

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("list")
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QListWidget.DragDropMode.DragDrop)
        self.setIconSize(ICON_SIZE)
        self.setMinimumHeight(150)
        self._comp: cp.Composition | None = None
        self._drop_row: int | None = None
        self.currentItemChanged.connect(self._on_current)

    def set_composition(self, comp: cp.Composition) -> None:
        self._comp = comp
        self.refresh()

    def _uid(self, item: QListWidgetItem | None) -> int | None:
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def refresh(self) -> None:
        """Rebuild the rows from the composition, keeping the current selection."""
        current = self._uid(self.currentItem())
        self.blockSignals(True)
        self.clear()
        for block in self._comp.effects if self._comp else []:
            start, end = sorted((block.params["start"], block.params["end"]))
            region = "" if (start, end) == (0, 100) else f"  ({start:.3g}–{end:.3g} %)"
            item = QListWidgetItem(shape_icon(block.kind),
                                   f"{block_label(self._comp, block)}   →   "
                                   f"{target_label(self._comp, block.target)}{region}")
            item.setData(Qt.ItemDataRole.UserRole, block.uid)
            item.setToolTip(tr(f"builder.el.{block.kind}.desc"))
            self.addItem(item)
            if block.uid == current:
                self.setCurrentItem(item)
        self.blockSignals(False)
        self.viewport().update()

    def set_selected(self, uid: int | None) -> None:
        self.blockSignals(True)
        self.setCurrentRow(-1)
        for i in range(self.count()):
            if self._uid(self.item(i)) == uid:
                self.setCurrentRow(i)
        if uid is None:
            self.clearSelection()
        self.blockSignals(False)

    def _on_current(self, item, _previous) -> None:
        self.selected.emit(self._uid(item))

    def mousePressEvent(self, event) -> None:
        if self.itemAt(event.position().toPoint()) is None:     # click on empty space: unselect
            self.set_selected(None)
            self.selected.emit(None)
        super().mousePressEvent(event)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self.viewport())
        if self.count() == 0:
            p.setPen(theme.color("text_dim"))
            p.drawText(QRectF(self.viewport().rect()).adjusted(12, 8, -12, -8),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, tr("builder.effects_empty"))
        if self._drop_row is not None:
            if self.count() == 0:
                y = 4
            elif self._drop_row < self.count():
                y = self.visualItemRect(self.item(self._drop_row)).top()
            else:
                y = self.visualItemRect(self.item(self.count() - 1)).bottom() + 1
            p.setPen(QPen(theme.color("accent"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(6, y, self.viewport().width() - 6, y)

    # ------------------------------------------------------------------ drag and drop
    def startDrag(self, _actions) -> None:
        uid = self._uid(self.currentItem())
        if uid is None:
            return
        mime = QMimeData()
        mime.setData(MIME_BLOCK, str(uid).encode("ascii"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.currentItem().icon().pixmap(ICON_SIZE))
        drag.exec(Qt.DropAction.MoveAction)

    def _accepts(self, mime: QMimeData) -> bool:
        kind = _element_from_mime(mime)
        if kind is not None:
            return cp.ELEMENTS[kind].category == cp.EFFECT
        uid = _block_from_mime(mime)
        block = self._comp.find(uid) if self._comp else None
        return block is not None and block.category == cp.EFFECT

    def _row_at(self, pos: QPoint) -> int:
        item = self.itemAt(pos)
        if item is None:
            return self.count()
        rect = self.visualItemRect(item)
        return self.row(item) + (1 if pos.y() > rect.center().y() else 0)

    def dragEnterEvent(self, event) -> None:
        if not self._accepts(event.mimeData()):
            return event.ignore()
        event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if not self._accepts(event.mimeData()):
            return event.ignore()
        self._drop_row = self._row_at(event.position().toPoint())
        self.viewport().update()
        event.acceptProposedAction()

    def dragLeaveEvent(self, _event) -> None:
        self._drop_row = None
        self.viewport().update()

    def dropEvent(self, event) -> None:
        row = self._row_at(event.position().toPoint())
        self._drop_row = None
        self.viewport().update()
        if not self._accepts(event.mimeData()):
            return event.ignore()
        event.acceptProposedAction()
        kind = _element_from_mime(event.mimeData())
        if kind is not None:
            self.effect_dropped.emit(kind, row)
        else:
            self.effect_moved.emit(_block_from_mime(event.mimeData()), row)

    # ------------------------------------------------------------------ keyboard / menu
    def keyPressEvent(self, event) -> None:
        uid = self._uid(self.currentItem())
        if uid is not None and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            return self.action_requested.emit("delete", uid)
        super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        item = self.itemAt(event.pos())
        if item is None:
            return
        self.setCurrentItem(item)
        uid = self._uid(item)
        menu = QMenu(self)
        for action, key in (("duplicate", "builder.duplicate"), ("up", "builder.move_up"),
                            ("down", "builder.move_down"), ("delete", "builder.delete")):
            menu.addAction(tr(key), lambda a=action, u=uid: self.action_requested.emit(a, u))
        menu.exec(event.globalPos())

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if _is_palette_event(event) and self._comp is not None:
            self.refresh()


# --------------------------------------------------------------------------- properties
class PropertiesPanel(QWidget):
    """Settings of the selected block, built from its element's parameter list."""

    param_changed = Signal(int, str, object)   # uid, parameter, value
    target_changed = Signal(int, object)       # effect uid, signal uid or None
    action_requested = Signal(str, int)        # duplicate / delete, uid

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._comp: cp.Composition | None = None
        self._block: cp.Block | None = None
        self._editors: dict[str, QWidget] = {}
        self._others: dict[str, QLabel] = {}      # the value in the other unit (% or V)
        self._volt_editors: set[str] = set()      # parameters currently edited in volts
        self._target: TrCombo | None = None
        self._amplitude, self._offset = 1.0, 0.0  # output range, for volt conversions
        self._level_unit = cp.UNIT_VOLTS

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        header = QHBoxLayout()
        self.icon = QLabel()
        self.name = QLabel()
        self.name.setStyleSheet("font-weight: 600; font-size: 11pt;")
        header.addWidget(self.icon)
        header.addWidget(self.name, 1)
        layout.addLayout(header)
        self.description = QLabel(objectName="hint")
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setContentsMargins(0, 4, 0, 0)
        self.form.setHorizontalSpacing(12)
        self.form.setVerticalSpacing(8)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addWidget(self.form_host)
        self.error = QLabel(objectName="error")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        self.help = QLabel(objectName="hint")
        self.help.setWordWrap(True)
        self.help.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.help)
        self.info = QLabel(objectName="dim")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        buttons = QHBoxLayout()
        self.duplicate_button = QPushButton()
        self.delete_button = QPushButton()
        self.delete_button.setProperty("danger", True)
        buttons.addWidget(self.duplicate_button)
        buttons.addWidget(self.delete_button)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.duplicate_button.clicked.connect(lambda: self._act("duplicate"))
        self.delete_button.clicked.connect(lambda: self._act("delete"))
        self.show_block(None, None)

    @property
    def block(self) -> cp.Block | None:
        return self._block

    def set_output(self, amplitude: float, offset: float, level_unit: str) -> None:
        """Output range used to show levels in volts, and the unit chosen for them."""
        unit_changed = level_unit != self._level_unit
        self._amplitude, self._offset, self._level_unit = amplitude, offset, level_unit
        if unit_changed:
            self.show_block(self._comp, self._block)
        else:
            self.refresh_values()

    # ------------------------------------------------------------------ volt conversions
    def _in_volts(self, param: cp.Param) -> bool:
        return bool(param.unit) and self._level_unit == cp.UNIT_VOLTS and self._amplitude > 0

    def _volts(self, param: cp.Param, percent: float) -> float:
        return cp.percent_to_volts(param.unit, percent, self._amplitude, self._offset)

    def _percent(self, param: cp.Param, volts: float) -> float:
        return cp.volts_to_percent(param.unit, volts, self._amplitude, self._offset)

    def _other_text(self, param: cp.Param, percent: float) -> str:
        if param.name in self._volt_editors:
            return f"{percent:.4g} %"
        volts = self._volts(param, percent)
        return f"{volts:.4g} {'Vpp' if param.unit == cp.VPP else 'V'}"

    def _set_volt_range(self, editor: NumberSpinBox, param: cp.Param) -> None:
        editor.blockSignals(True)
        editor.setRange(self._volts(param, param.minimum), self._volts(param, param.maximum))
        editor.blockSignals(False)

    def _act(self, action: str) -> None:
        if self._block is not None:
            self.action_requested.emit(action, self._block.uid)

    # ------------------------------------------------------------------ building
    def show_block(self, comp: cp.Composition | None, block: cp.Block | None) -> None:
        """(Re)build the form for ``block`` (None shows a hint)."""
        self._comp, self._block = comp, block
        while self.form.rowCount():
            self.form.removeRow(0)
        self._editors.clear()
        self._others.clear()
        self._volt_editors.clear()
        self._target = None
        self.error.clear()
        self.info.clear()
        has_block = block is not None
        for widget in (self.form_host, self.duplicate_button, self.delete_button, self.icon):
            widget.setVisible(has_block)
        self.duplicate_button.setText(tr("builder.duplicate"))
        self.delete_button.setText(tr("builder.delete"))
        if not has_block:
            self.name.setText(tr("builder.no_selection"))
            self.description.setText(tr("builder.no_selection_hint"))
            self.help.clear()
            return
        element = block.element
        self.icon.setPixmap(shape_icon(block.kind).pixmap(ICON_SIZE))
        self.name.setText(block_label(comp, block))
        self.description.setText(tr(f"builder.el.{block.kind}.desc"))
        self.help.setText(tr("builder.formula_help") if block.kind == "formula" else "")
        if element.category == cp.EFFECT:
            self._target = TrCombo([(WHOLE, "builder.whole_signal")])
            for seg in comp.segments:
                self._target.addItem(block_label(comp, seg), seg.uid)
            self._target.set_value(WHOLE if block.target is None else block.target)
            self._target.currentIndexChanged.connect(self._on_target)
            self.form.addRow(tr("builder.applies_to"), self._target)
        for param in element.params:
            editor = self._make_editor(param, block.params[param.name])
            self._editors[param.name] = editor
            field = editor
            if param.unit:
                other = QLabel(self._other_text(param, block.params[param.name]), objectName="dim")
                other.setMinimumWidth(64)
                other.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._others[param.name] = other
                field = QWidget()
                row = QHBoxLayout(field)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(6)
                row.addWidget(editor, 1)
                row.addWidget(other)
            self.form.addRow(tr(f"builder.param.{param.name}"), field)

    def _make_editor(self, param: cp.Param, value) -> QWidget:
        name = param.name
        if param.type == "choice":
            editor = TrCombo([(c, f"builder.choice.{c}") for c in param.choices])
            editor.set_value(value)
            editor.currentIndexChanged.connect(lambda _i, e=editor: self._emit(name, e.value()))
        elif param.type == "text":
            editor = QLineEdit(str(value))
            editor.setMaxLength(cp.MAX_FORMULA_LENGTH)
            editor.setStyleSheet("font-family: Consolas, 'Cascadia Mono', monospace;")
            editor.textChanged.connect(lambda text: self._on_text(name, text))
        elif param.type == "int":
            editor = QSpinBox()
            editor.setRange(int(param.minimum), int(param.maximum))
            editor.setSingleStep(max(1, int(param.step)))
            editor.setSuffix(param.suffix)
            editor.setValue(int(value))
            editor.valueChanged.connect(lambda v: self._emit(name, v))
        elif self._in_volts(param):
            self._volt_editors.add(name)
            editor = NumberSpinBox()
            editor.setDecimals(3)
            editor.setSingleStep(0.1)
            editor.setSuffix(" Vpp" if param.unit == cp.VPP else " V")
            editor.setAccelerated(True)
            self._set_volt_range(editor, param)
            editor.setValue(self._volts(param, float(value)))
            editor.valueChanged.connect(lambda v, p=param: self._emit(p.name, self._percent(p, v)))
        else:
            editor = NumberSpinBox()
            editor.setDecimals(param.decimals if param.decimals else 1)
            editor.setRange(param.minimum, param.maximum)
            editor.setSingleStep(param.step)
            editor.setSuffix(param.suffix)
            editor.setAccelerated(True)
            editor.setValue(float(value))
            editor.valueChanged.connect(lambda v: self._emit(name, v))
        return editor

    def _on_target(self, _index: int) -> None:
        value = self._target.value()
        self.target_changed.emit(self._block.uid, None if value == WHOLE else value)

    def _emit(self, name: str, value) -> None:
        if self._block is not None:
            self.param_changed.emit(self._block.uid, name, value)

    def _on_text(self, name: str, text: str) -> None:
        try:
            cp.compile_formula(text)
        except cp.FormulaError as exc:
            self.error.setText(tr("builder.formula_invalid", error=str(exc)))
            return
        self.error.clear()
        self._emit(name, text)

    # ------------------------------------------------------------------ refresh
    def refresh_values(self) -> None:
        """Show the block's current values (after a border drag, an undo ...) without rebuilding."""
        if self._block is None:
            return
        self.name.setText(block_label(self._comp, self._block))
        element = self._block.element
        for name, editor in self._editors.items():
            value = self._block.params[name]
            param = element.param(name)
            if name in self._others:
                self._others[name].setText(self._other_text(param, value))
            if name in self._volt_editors:
                self._set_volt_range(editor, param)
            if editor.hasFocus() or (isinstance(editor, QSpinBox | NumberSpinBox) and editor.lineEdit().hasFocus()):
                continue
            editor.blockSignals(True)
            if name in self._volt_editors:
                editor.setValue(self._volts(param, value))
            elif isinstance(editor, TrCombo):
                editor.set_value(value)
            elif isinstance(editor, QLineEdit):
                if editor.text() != value and not self.error.text():
                    editor.setText(value)
            else:
                editor.setValue(value)
            editor.blockSignals(False)

    def set_info(self, text: str) -> None:
        self.info.setText(text)
