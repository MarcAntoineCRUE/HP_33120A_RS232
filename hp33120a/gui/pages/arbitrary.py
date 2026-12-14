"""Arbitrary waveform memory: list, select, delete (download editor comes later)."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ...core.instrument import BUILTIN_ARBS
from ...i18n import tr
from .base import BasePage


class ArbitraryPage(BasePage):
    title_key = "arb.title"
    subtitle_key = "arb.subtitle"
    nav_key = "nav.arbitrary"
    icon = "✎"

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(controller, parent)
        card = self.card("arb.catalog")
        layout = QVBoxLayout(card)
        self.list = QListWidget(objectName="list")
        self.list.setMinimumHeight(220)
        layout.addWidget(self.list)
        self.info = QLabel(objectName="dim")
        layout.addWidget(self.info)

        buttons = QHBoxLayout()
        self.refresh_button = self.bind(QPushButton(), "common.refresh")
        self.delete_button = self.bind(QPushButton(), "arb.delete")
        self.delete_button.setProperty("danger", True)
        self.select_button = self.bind(QPushButton(), "arb.select")
        self.select_button.setProperty("primary", True)
        buttons.addWidget(self.refresh_button)
        buttons.addStretch(1)
        buttons.addWidget(self.delete_button)
        buttons.addWidget(self.select_button)
        layout.addLayout(buttons)
        self.content_layout.addWidget(card)

        hint = QLabel(objectName="hint")
        hint.setWordWrap(True)
        self.bind(hint, "arb.hint")
        self.content_layout.addWidget(hint)
        self.content_layout.addStretch(1)

        self._selected = ""
        self._free = None
        self.refresh_button.clicked.connect(self.refresh)
        self.select_button.clicked.connect(self._select)
        self.delete_button.clicked.connect(self._delete)
        self.list.itemDoubleClicked.connect(lambda _item: self._select())
        self.list.currentTextChanged.connect(self._update_buttons)
        self._retranslate_all()
        self._update_buttons()

    def _current_name(self) -> str:
        item = self.list.currentItem()
        return item.data(256) if item else ""

    def _update_buttons(self, *_args) -> None:
        name = self._current_name()
        self.select_button.setEnabled(bool(name))
        self.delete_button.setEnabled(bool(name) and name not in BUILTIN_ARBS)

    def refresh(self) -> None:
        def job(dev):
            return dev.arb_catalog(), dev.arb_free_slots(), dev.get_selected_arb()

        self.run(job, self._show_catalog, tr("arb.catalog"))

    def _show_catalog(self, result) -> None:
        names, self._free, self._selected = result
        self.list.clear()
        for name in names:
            kind = tr("arb.builtin") if name in BUILTIN_ARBS else \
                tr("arb.volatile") if name == "VOLATILE" else tr("arb.user")
            marker = "  ●" if name == self._selected else ""
            self.list.addItem(f"{name}   —   {kind}{marker}")
            self.list.item(self.list.count() - 1).setData(256, name)
        self.retranslate()
        self._update_buttons()

    def retranslate(self) -> None:
        if self._free is not None:
            self.info.setText(tr("arb.info", selected=self._selected or "—", free=self._free))
        else:
            self.info.setText(tr("arb.not_loaded"))

    def _select(self) -> None:
        name = self._current_name()
        if not name:
            return

        def done(_):
            self.status_message.emit(tr("arb.selected", name=name))
            self.refresh()
            self.refresh_requested.emit()

        self.run(lambda d: d.select_arb(name), done, tr("arb.select"))

    def _delete(self) -> None:
        name = self._current_name()
        if not name or name in BUILTIN_ARBS:
            return
        answer = QMessageBox.question(self, tr("arb.delete"), tr("arb.confirm_delete", name=name))
        if answer == QMessageBox.StandardButton.Yes:
            self.run(lambda d: d.delete_arb(name), lambda _: self.refresh(), tr("arb.delete"))

    def set_connected(self, connected: bool) -> None:
        super().set_connected(connected)
        if connected:
            self.refresh()
        else:
            self.list.clear()
            self._free = None
            self.retranslate()
