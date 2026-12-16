"""Arbitrary waveform memory: list, select, delete (download editor comes later)."""

# pylint: disable=no-member  # pylint cannot see Qt Signal.connect on PySide6's compiled signals

from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from ...core.controller import InstrumentController
from ...core.instrument import BUILTIN_ARBS, HP33120A
from ...i18n import tr
from .base import BasePage

_KEY_DELETE = "arb.delete"
_NAME_ROLE = 256   # Qt.ItemDataRole.UserRole: the bare catalog name stored on each list item


class ArbitraryPage(BasePage):
    title_key = "arb.title"
    subtitle_key = "arb.subtitle"
    nav_key = "nav.arbitrary"
    icon = "✎"

    def __init__(self, controller: InstrumentController, parent: QWidget | None = None):
        super().__init__(controller, parent)
        card = self.card("arb.catalog")
        layout = QVBoxLayout(card)
        self.list = QListWidget()
        self.list.setObjectName("list")
        self.list.setMinimumHeight(220)
        layout.addWidget(self.list)
        self.info = QLabel()
        self.info.setObjectName("dim")
        layout.addWidget(self.info)

        buttons = QHBoxLayout()
        self.refresh_button = QPushButton()
        self.bind(self.refresh_button, "common.refresh")
        self.delete_button = QPushButton()
        self.bind(self.delete_button, _KEY_DELETE)
        self.delete_button.setProperty("danger", True)
        self.select_button = QPushButton()
        self.bind(self.select_button, "arb.select")
        self.select_button.setProperty("primary", True)
        buttons.addWidget(self.refresh_button)
        buttons.addStretch(1)
        buttons.addWidget(self.delete_button)
        buttons.addWidget(self.select_button)
        layout.addLayout(buttons)
        self.content_layout.addWidget(card)

        hint = QLabel()
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.bind(hint, "arb.hint")
        self.content_layout.addWidget(hint)
        self.content_layout.addStretch(1)

        self._selected = ""
        self._free: int | None = None
        self.refresh_button.clicked.connect(self.refresh)
        self.select_button.clicked.connect(self._select)
        self.delete_button.clicked.connect(self._delete)
        self.list.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.list.currentTextChanged.connect(self._update_buttons)
        self._retranslate_all()
        self._update_buttons()

    def _current_name(self) -> str:
        item = self.list.currentItem()
        return str(item.data(_NAME_ROLE)) if item else ""

    def _on_item_double_clicked(self, _item: QListWidgetItem) -> None:
        self._select()

    def _update_buttons(self, _text: str = "") -> None:
        name = self._current_name()
        self.select_button.setEnabled(bool(name))
        self.delete_button.setEnabled(bool(name) and name not in BUILTIN_ARBS)

    def refresh(self) -> None:
        def job(dev: HP33120A) -> tuple[list[str], int, str]:
            return dev.arb_catalog(), dev.arb_free_slots(), dev.get_selected_arb()

        self.run(job, self._show_catalog, tr("arb.catalog"))

    @staticmethod
    def _kind_label(name: str) -> str:
        if name in BUILTIN_ARBS:
            return tr("arb.builtin")
        if name == "VOLATILE":
            return tr("arb.volatile")
        return tr("arb.user")

    def _show_catalog(self, result: tuple[list[str], int, str]) -> None:
        names, self._free, self._selected = result
        self.list.clear()
        for name in names:
            marker = "  ●" if name == self._selected else ""
            item = QListWidgetItem(f"{name}   —   {self._kind_label(name)}{marker}")
            item.setData(_NAME_ROLE, name)
            self.list.addItem(item)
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

        def done(_result: object) -> None:
            self.status_message.emit(tr("arb.selected", name=name))
            self.refresh()
            self.refresh_requested.emit()

        self.run(lambda d: d.select_arb(name), done, tr("arb.select"))

    def _delete(self) -> None:
        name = self._current_name()
        if not name or name in BUILTIN_ARBS:
            return
        answer = QMessageBox.question(self, tr(_KEY_DELETE), tr("arb.confirm_delete", name=name))
        if answer == QMessageBox.StandardButton.Yes:
            self.run(lambda d: d.delete_arb(name), lambda _: self.refresh(), tr(_KEY_DELETE))

    def set_connected(self, connected: bool) -> None:
        super().set_connected(connected)
        if connected:
            self.refresh()
        else:
            self.list.clear()
            self._free = None
            self.retranslate()
