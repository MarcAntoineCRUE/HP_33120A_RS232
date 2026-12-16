"""Base class for every page of the side navigation.

To add a new feature ("brick"): subclass ``BasePage``, set ``title_key`` /
``subtitle_key`` / ``nav_key`` / ``icon``, build widgets in ``__init__``,
register texts with ``self.bind(widget, "translation.key")`` and talk to the
instrument with ``self.run(lambda dev: dev.something(), on_success=...)``.
Then add the page to ``MainWindow._create_pages``.
"""

from __future__ import annotations

from typing import Any, Callable, TypeVar

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractButton, QFormLayout, QGroupBox, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

from ...core.controller import InstrumentController
from ...core.instrument import HP33120A, InstrumentState
from ...i18n import tr, translator

W = TypeVar("W", bound=QWidget)


class BasePage(QWidget):
    title_key = ""
    subtitle_key = ""
    nav_key = ""
    icon = "•"
    requires_connection = True

    refresh_requested = Signal()   # ask the main window to re-read the instrument state
    status_message = Signal(str)   # short feedback shown in the status bar

    def __init__(self, controller: InstrumentController, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("page")
        self.controller = controller
        self._bindings: list[tuple[QWidget, str, str]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(4)
        self._title = QLabel()
        self._title.setObjectName("pageTitle")
        self._subtitle = QLabel()
        self._subtitle.setObjectName("pageSubtitle")
        self._subtitle.setWordWrap(True)
        outer.addWidget(self._title)
        outer.addWidget(self._subtitle)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.content = QWidget()
        self.content.setObjectName("pageContent")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 4, 8, 4)
        self.content_layout.setSpacing(4)
        scroll.setWidget(self.content)
        outer.addWidget(scroll, 1)

        translator.language_changed.connect(self._retranslate_all)

    # ------------------------------------------------------------------ helpers for subclasses
    def bind(self, widget: W, key: str, attr: str = "text") -> W:
        """Register a widget whose text (or ``title``/``toolTip``) follows the language."""
        self._bindings.append((widget, key, attr))
        return widget

    def label(self, key: str) -> QLabel:
        return self.bind(QLabel(), key)

    def card(self, key: str) -> QGroupBox:
        return self.bind(QGroupBox(), key, "title")

    @staticmethod
    def form(parent: QWidget) -> QFormLayout:
        form = QFormLayout(parent)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return form

    def add_row(self, form: QFormLayout, key: str, widget: QWidget) -> QLabel:
        label = self.label(key)
        form.addRow(label, widget)
        return label

    def run(self, fn: Callable[[HP33120A], Any], on_success: Callable[[Any], None] | None = None,
            description: str = "", check_errors: bool = True) -> None:
        self.controller.submit(fn, on_success, description, check_errors)

    # ------------------------------------------------------------------ overridable
    def retranslate(self) -> None:
        """Update texts that are not registered with ``bind``."""

    def set_connected(self, connected: bool) -> None:
        if self.requires_connection:
            self.content.setEnabled(connected)

    def apply_state(self, state: InstrumentState) -> None:
        """Refresh widgets from an instrument snapshot."""

    # ------------------------------------------------------------------ internals
    def _retranslate_all(self, *_args: object) -> None:
        self._title.setText(tr(self.title_key))
        self._subtitle.setText(tr(self.subtitle_key))
        for widget, key, attr in self._bindings:
            self._apply_text(widget, tr(key), attr)
        self.retranslate()

    @staticmethod
    def _apply_text(widget: QWidget, text: str, attr: str) -> None:
        if attr == "toolTip":
            widget.setToolTip(text)
        elif isinstance(widget, QGroupBox) and attr == "title":
            widget.setTitle(text)
        elif isinstance(widget, (QLabel, QAbstractButton)):
            widget.setText(text)
