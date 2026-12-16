"""System functions: identity, reset, self-test, error queue, display, stored states."""

# pylint: disable=no-member  # pylint cannot see Qt Signal.connect on PySide6's compiled signals

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from PySide6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from ...core.controller import InstrumentController
from ...core.instrument import HP33120A, IdnInfo, InstrumentErrorEntry, Limits
from ...i18n import tr
from .base import BasePage

KEY_RESET = "sys.reset"
KEY_SELFTEST = "sys.selftest"


class SystemPage(BasePage):
    title_key = "sys.title"
    subtitle_key = "sys.subtitle"
    nav_key = "nav.system"
    icon = "⚙"

    def __init__(self, controller: InstrumentController, parent: QWidget | None = None):
        super().__init__(controller, parent)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(0)

        # ---- identity
        ident = self.card("sys.identity")
        form = self.form(ident)
        self.idn_values: dict[str, QLabel] = {}
        for key in ("manufacturer", "model", "serial", "firmware", "scpi"):
            value = QLabel("—")
            value.setObjectName("value")
            self.idn_values[key] = value
            self.add_row(form, f"sys.idn.{key}", value)
        grid.addWidget(ident, 0, 0)

        # ---- actions
        actions = self.card("sys.actions")
        al = QGridLayout(actions)
        al.setSpacing(8)
        self.reset_button = self.bind(QPushButton(), KEY_RESET)
        self.reset_button.setProperty("danger", True)
        self.cls_button = self.bind(QPushButton(), "sys.cls")
        self.test_button = self.bind(QPushButton(), KEY_SELFTEST)
        self.beep_button = self.bind(QPushButton(), "sys.beep")
        self.local_button = self.bind(QPushButton(), "sys.local")
        self.remote_button = self.bind(QPushButton(), "sys.remote")
        for i, b in enumerate((self.reset_button, self.cls_button, self.test_button,
                               self.beep_button, self.remote_button, self.local_button)):
            al.addWidget(b, i // 2, i % 2)
        grid.addWidget(actions, 0, 1)

        # ---- display
        display = self.card("sys.display")
        dl = QVBoxLayout(display)
        self.display_on = self.bind(QCheckBox(), "sys.display_on")
        self.display_on.setChecked(True)
        text_row = QHBoxLayout()
        self.display_text = QLineEdit(maxLength=Limits.DISPLAY_TEXT_LEN)
        self.show_button = self.bind(QPushButton(), "sys.show_text")
        self.clear_text_button = self.bind(QPushButton(), "sys.clear_text")
        text_row.addWidget(self.display_text, 1)
        text_row.addWidget(self.show_button)
        text_row.addWidget(self.clear_text_button)
        dl.addWidget(self.display_on)
        dl.addLayout(text_row)
        grid.addWidget(display, 1, 0)

        # ---- stored states
        states = self.card("sys.states")
        sl = QHBoxLayout(states)
        sl.addWidget(self.label("sys.slot"))
        self.slot = QSpinBox()
        self.slot.setRange(*Limits.STATE_SLOTS)
        sl.addWidget(self.slot)
        sl.addStretch(1)
        self.save_button = self.bind(QPushButton(), "sys.save")
        self.recall_button = self.bind(QPushButton(), "sys.recall")
        self.recall_button.setProperty("primary", True)
        self.delete_state_button = self.bind(QPushButton(), "sys.delete")
        self.recall_power_button = self.bind(QPushButton(), "sys.recall_power")
        for b in (self.save_button, self.recall_button, self.delete_state_button, self.recall_power_button):
            sl.addWidget(b)
        grid.addWidget(states, 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.content_layout.addLayout(grid)

        # ---- error queue
        errors = self.card("sys.errors")
        el = QVBoxLayout(errors)
        self.error_list = QListWidget()
        self.error_list.setObjectName("list")
        self.error_list.setMinimumHeight(130)
        el.addWidget(self.error_list)
        er = QHBoxLayout()
        self.read_errors_button = self.bind(QPushButton(), "sys.read_errors")
        self.clear_errors_button = self.bind(QPushButton(), "sys.clear_list")
        er.addStretch(1)
        er.addWidget(self.clear_errors_button)
        er.addWidget(self.read_errors_button)
        el.addLayout(er)
        self.content_layout.addWidget(errors)
        self.content_layout.addStretch(1)

        # ---- wiring
        self.reset_button.clicked.connect(self._reset)
        self.cls_button.clicked.connect(lambda: self._simple(lambda d: d.clear_status(), "sys.cls"))
        self.test_button.clicked.connect(self._self_test)
        self.beep_button.clicked.connect(lambda: self._simple(lambda d: d.beep(), "sys.beep"))
        self.local_button.clicked.connect(lambda: self._simple(lambda d: d.local(), "sys.local"))
        self.remote_button.clicked.connect(lambda: self._simple(lambda d: d.remote(), "sys.remote"))
        self.display_on.toggled.connect(self._on_display_toggled)
        self.show_button.clicked.connect(self._show_text)
        self.display_text.returnPressed.connect(self._show_text)
        self.clear_text_button.clicked.connect(lambda: self._simple(lambda d: d.clear_text(), "sys.clear_text"))
        self.save_button.clicked.connect(self._save)
        self.recall_button.clicked.connect(lambda: self._recall(self.slot.value()))
        self.recall_power_button.clicked.connect(lambda: self._recall(0))
        self.delete_state_button.clicked.connect(
            lambda: self._simple(lambda d, n=self.slot.value(): d.delete_state(n), "sys.delete"))
        self.read_errors_button.clicked.connect(self._read_errors)
        self.clear_errors_button.clicked.connect(self.error_list.clear)
        controller.identified.connect(self.show_identity)
        controller.instrument_errors.connect(self.add_errors)
        self._retranslate_all()

    # ------------------------------------------------------------------ actions
    def _simple(self, fn: Callable[[HP33120A], Any], key: str) -> None:
        self.run(fn, lambda _: self.status_message.emit(tr("common.done", what=tr(key))), tr(key))

    def _on_display_toggled(self, on: bool) -> None:
        self._simple(lambda d: d.set_display_enabled(on), "sys.display_on")

    def _reset(self) -> None:
        if QMessageBox.question(self, tr(KEY_RESET), tr("sys.confirm_reset")) == QMessageBox.StandardButton.Yes:
            def done(_result: Any) -> None:
                self.status_message.emit(tr("sys.reset_done"))
                self.refresh_requested.emit()

            self.run(lambda d: d.reset(), done, tr(KEY_RESET))

    def _self_test(self) -> None:
        self.status_message.emit(tr("sys.selftest_running"))

        def done(passed: bool) -> None:
            text = tr("sys.selftest_pass") if passed else tr("sys.selftest_fail")
            self.status_message.emit(text)
            (QMessageBox.information if passed else QMessageBox.warning)(self, tr(KEY_SELFTEST), text)

        self.run(lambda d: d.self_test(), done, tr(KEY_SELFTEST))

    def _show_text(self) -> None:
        text = self.display_text.text()
        self._simple(lambda d: d.show_text(text), "sys.show_text")

    def _save(self) -> None:
        slot = self.slot.value()
        self.run(lambda d: d.save_state(slot),
                 lambda _: self.status_message.emit(tr("sys.saved", slot=slot)), tr("sys.save"))

    def _recall(self, slot: int) -> None:
        def done(_result: Any) -> None:
            self.status_message.emit(tr("sys.recalled", slot=slot))
            self.refresh_requested.emit()

        self.run(lambda d: d.recall_state(slot), done, tr("sys.recall"))

    def _read_errors(self) -> None:
        def done(errors: list[InstrumentErrorEntry]) -> None:
            self.add_errors(errors)
            if not errors:
                self.status_message.emit(tr("sys.no_errors"))

        # read_errors() empties the queue itself; the controller then finds nothing more.
        self.run(lambda d: d.read_errors(), done, tr("sys.read_errors"), check_errors=False)

    # ------------------------------------------------------------------ slots
    def add_errors(self, errors: list[InstrumentErrorEntry]) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        for entry in errors:
            self.error_list.addItem(f"{stamp}   {entry}")
        self.error_list.scrollToBottom()

    def show_identity(self, idn: IdnInfo) -> None:
        self.idn_values["manufacturer"].setText(idn.manufacturer or "—")
        self.idn_values["model"].setText(idn.model or "—")
        self.idn_values["serial"].setText(idn.serial or "—")
        self.idn_values["firmware"].setText(idn.firmware or "—")
        self.run(lambda d: d.scpi_version(), self.idn_values["scpi"].setText,
                 "SYST:VERS?", check_errors=False)

    def set_connected(self, connected: bool) -> None:
        super().set_connected(connected)
        if not connected:
            for label in self.idn_values.values():
                label.setText("—")
