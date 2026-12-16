"""Guided tour: a dimmed overlay that spotlights one part of the window at a time and explains it.

To document a new feature, add a ``TourStep`` to ``STEPS`` and the two texts ``tour.<key>.title`` /
``tour.<key>.text`` to every language file.
"""

# pylint: disable=no-member
# (pylint cannot see PySide6 Signal.connect; E1101 is a tool false positive in this module)

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, TypeVar, Union

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import (
    QCloseEvent, QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen, QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from ..i18n import tr, translator
from . import theme
from .pages import (
    ArbitraryPage, BasePage, BuilderPage, EditorPage, FrontPanelPage, ModulationPage, SystemPage, TerminalPage,
    WaveformPage,
)

if TYPE_CHECKING:
    from .main_window import MainWindow

PageT = TypeVar("PageT", bound=BasePage)
Target = Union[QWidget, QRect, None]   # a widget, a rectangle in window coordinates, or nothing (centered card)

PAD = 8            # breathing room around the spotlight
CARD_WIDTH = 440
GAP = 16           # distance between the spotlight and the card


@dataclass(frozen=True)
class TourStep:
    key: str                                              # texts: tour.<key>.title and tour.<key>.text
    page: type[BasePage] | None = None                    # page to show first (None: leave as is)
    target: Callable[[MainWindow], Target] | None = None


def _page(win: MainWindow, cls: type[PageT]) -> PageT:
    return next(p for p in win.pages if isinstance(p, cls))


STEPS: tuple[TourStep, ...] = (
    TourStep("welcome", FrontPanelPage),
    TourStep("connection", FrontPanelPage, lambda w: w.connection_bar),
    TourStep("navigation", FrontPanelPage, lambda w: w.nav),
    TourStep("panel", FrontPanelPage, lambda w: _page(w, FrontPanelPage).face),
    TourStep("waveform", WaveformPage, lambda w: _page(w, WaveformPage).content),
    TourStep("modulation", ModulationPage, lambda w: _page(w, ModulationPage).tabs),
    TourStep("arbitrary", ArbitraryPage, lambda w: _page(w, ArbitraryPage).list),
    TourStep("editor", EditorPage, lambda w: _page(w, EditorPage).canvas),
    TourStep("builder", BuilderPage, lambda w: _page(w, BuilderPage).canvas),
    TourStep("builder_blocks", BuilderPage, lambda w: _page(w, BuilderPage).timeline.parentWidget()),
    TourStep("builder_send", BuilderPage, lambda w: _page(w, BuilderPage).name.parentWidget()),
    TourStep("system", SystemPage, lambda w: _page(w, SystemPage).content),
    TourStep("terminal", TerminalPage, lambda w: _page(w, TerminalPage).output),
    TourStep("menus", None, lambda w: w.menuBar()),
    TourStep("done", None, lambda w: w.statusBar()),
)


class _Card(QFrame):
    """The explanation card. It can be dragged away when it hides the part being explained."""

    def __init__(self, overlay: QWidget):
        super().__init__(overlay)
        self.setObjectName("tourCard")
        self._grab: QPoint | None = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._grab = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        parent = self.parentWidget()
        if self._grab is None or parent is None:
            return
        area = parent.rect()
        pos = self.mapToParent(event.position().toPoint() - self._grab)
        self.move(max(0, min(pos.x(), area.width() - self.width())), max(0, min(pos.y(), area.height() - self.height())))

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:
        self._grab = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)


class TourOverlay(QWidget):
    """Covers the whole main window; swallows the mouse so that the tour is not left by accident."""

    def __init__(self, window: MainWindow):
        super().__init__(window)
        self._win = window
        self._index = 0
        self._spot = QRect()
        self._previous_row = 0
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.card = _Card(self)
        self.card.setFixedWidth(CARD_WIDTH)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        self.counter = QLabel()
        self.counter.setObjectName("tourCounter")
        self.title = QLabel()
        self.title.setObjectName("tourTitle")
        self.title.setWordWrap(True)
        self.text = QLabel()
        self.text.setObjectName("tourText")
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.counter)
        layout.addWidget(self.title)
        layout.addWidget(self.text)
        layout.addSpacing(6)
        buttons = QHBoxLayout()
        self.skip_button = QPushButton()
        self.back_button = QPushButton()
        self.next_button = QPushButton()
        self.next_button.setProperty("primary", True)
        self.next_button.setDefault(True)
        buttons.addWidget(self.skip_button)
        buttons.addStretch(1)
        buttons.addWidget(self.back_button)
        buttons.addWidget(self.next_button)
        layout.addLayout(buttons)
        self.skip_button.clicked.connect(self.close)
        self.back_button.clicked.connect(self.previous)
        self.next_button.clicked.connect(self.advance)

        window.installEventFilter(self)
        translator.language_changed.connect(self._show_step)

    # ------------------------------------------------------------------ control
    def start(self) -> None:
        self._previous_row = self._win.nav.currentRow()
        self.setGeometry(self._win.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.go(0)

    def go(self, index: int) -> None:
        self._index = max(0, min(len(STEPS) - 1, index))
        step = STEPS[self._index]
        if step.page is not None:
            self._win.nav.setCurrentRow(self._win.pages.index(_page(self._win, step.page)))
        self._show_step()

    def advance(self) -> None:
        if self._index >= len(STEPS) - 1:
            self.close()
        else:
            self.go(self._index + 1)

    def previous(self) -> None:
        self.go(self._index - 1)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._win.removeEventFilter(self)
        try:
            translator.language_changed.disconnect(self._show_step)
        except (RuntimeError, TypeError):
            pass
        self._win.nav.setCurrentRow(self._previous_row)       # leave the window as it was found
        self._win.setFocus()
        super().closeEvent(event)

    # ------------------------------------------------------------------ content and layout
    def _show_step(self, *_args: object) -> None:
        step = STEPS[self._index]
        last = self._index == len(STEPS) - 1
        self.counter.setText(tr("tour.counter", current=self._index + 1, total=len(STEPS)))
        self.title.setText(tr(f"tour.{step.key}.title"))
        self.text.setText(tr(f"tour.{step.key}.text"))
        self.skip_button.setText(tr("tour.skip"))
        self.skip_button.setVisible(not last)
        self.back_button.setText(tr("tour.back"))
        self.back_button.setEnabled(self._index > 0)
        self.next_button.setText(tr("tour.finish") if last else tr("tour.next"))
        self.card.adjustSize()
        self._layout_step()
        self.next_button.setFocus()

    def _layout_step(self) -> None:
        """Compute the spotlight and put the card beside it. Run after the page switch has been laid out."""
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        step = STEPS[self._index]
        target = step.target(self._win) if step.target else None
        self._spot = self._spot_rect(target)
        self.card.adjustSize()
        self.card.move(self._card_position())
        self.update()

    def _spot_rect(self, target: Target) -> QRect:
        if target is None:
            return QRect()
        if isinstance(target, QRect):
            return target
        widget = target
        parent = widget.parentWidget()
        while parent is not None:                              # bring the target into view inside scroll areas
            if isinstance(parent, QScrollArea) and parent.widget() is not None:
                parent.ensureWidgetVisible(widget, 0, 0)
            parent = parent.parentWidget()
        rect = QRect(widget.mapTo(self._win, QPoint(0, 0)), widget.size())
        ancestor = widget.parentWidget()
        while ancestor is not None:                            # a child is only visible inside its parents
            rect = rect.intersected(QRect(ancestor.mapTo(self._win, QPoint(0, 0)), ancestor.size()))
            ancestor = ancestor.parentWidget()
        return rect.intersected(self.rect())

    @property
    def spot(self) -> QRect:
        """The area currently highlighted (empty when the step has no target)."""
        return QRect(self._spot)

    def _card_position(self) -> QPoint:
        area, size = self.rect(), self.card.size()
        if self._spot.isEmpty():
            return QPoint((area.width() - size.width()) // 2, (area.height() - size.height()) // 2)
        spot = self._spot.adjusted(-PAD, -PAD, PAD, PAD)
        candidates = (                                         # below, above, right, left, bottom-right corner
            QPoint(spot.center().x() - size.width() // 2, spot.bottom() + GAP),
            QPoint(spot.center().x() - size.width() // 2, spot.top() - GAP - size.height()),
            QPoint(spot.right() + GAP, spot.center().y() - size.height() // 2),
            QPoint(spot.left() - GAP - size.width(), spot.center().y() - size.height() // 2),
            QPoint(spot.right() - size.width() - GAP, spot.bottom() - size.height() - GAP),
        )
        best, best_overlap = QPoint(), None
        for pos in candidates:                                 # keep on screen, then take the least overlap
            pos = QPoint(max(GAP, min(pos.x(), area.width() - size.width() - GAP)),
                         max(GAP, min(pos.y(), area.height() - size.height() - GAP)))
            overlap = QRect(pos, size).intersected(spot)
            overlap_area = overlap.width() * overlap.height() if overlap.isValid() else 0
            if best_overlap is None or overlap_area < best_overlap:
                best, best_overlap = pos, overlap_area
        return best                                            # a card hiding a huge target can be dragged away

    # ------------------------------------------------------------------ events
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._win and event.type() == QEvent.Type.Resize:
            self.setGeometry(self._win.rect())
            self._layout_step()
        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self.advance()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp, Qt.Key.Key_Backspace):
            self.previous()
        elif key == Qt.Key.Key_Home:
            self.go(0)
        elif key == Qt.Key.Key_End:
            self.go(len(STEPS) - 1)
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:     # the dimmed window is inert
        event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.accept()

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        spot = QRectF(self._spot.adjusted(-PAD, -PAD, PAD, PAD)) if not self._spot.isEmpty() else QRectF()
        if not spot.isEmpty():
            hole = QPainterPath()
            hole.addRoundedRect(spot, 10, 10)
            shade = shade.subtracted(hole)
        p.fillPath(shade, QColor(0, 0, 0, 165))
        if not spot.isEmpty():
            p.setPen(QPen(theme.color("accent"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(spot, 10, 10)
        p.end()


def start_tour(window: MainWindow) -> TourOverlay:
    """Open the tour over ``window`` (any tour already open is replaced)."""
    for old in window.findChildren(TourOverlay):
        old.close()
    overlay = TourOverlay(window)
    overlay.start()
    return overlay
