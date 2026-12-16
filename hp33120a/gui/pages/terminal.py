"""SCPI terminal: send raw commands and watch every exchanged line."""

# pylint: disable=no-member  # pylint cannot see Qt Signal.connect on PySide6's compiled signals

from __future__ import annotations

import html
from datetime import datetime

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox, QCompleter, QFileDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton, QWidget,
)

from ...core.controller import InstrumentController
from ...i18n import tr
from .base import BasePage

COLORS = {"tx": "#4f8cff", "rx": "#22c55e", "info": "#8b929e", "warning": "#f59e0b", "error": "#ef5350"}
PREFIX = {"tx": "→", "rx": "←", "info": "•", "warning": "⚠", "error": "✖"}
COMMON_COMMANDS = [
    "*IDN?", "*RST", "*CLS", "*TST?", "*OPC?", "*TRG", "*SAV 1", "*RCL 1", "SYST:ERR?", "SYST:VERS?",
    "SYST:BEEP", "SYST:REM", "SYST:LOC", "APPL?", "APPL:SIN 1E3,1,0", "APPL:SQU 1E3,1,0",
    "APPL:TRI 1E3,1,0", "APPL:RAMP 1E3,1,0", "APPL:NOIS DEF,1,0", "APPL:DC DEF,DEF,1",
    "FUNC:SHAP?", "FREQ?", "VOLT?", "VOLT:OFFS?", "VOLT:UNIT?", "OUTP:LOAD?", "OUTP:LOAD INF",
    "OUTP:LOAD 50", "FUNC:SQU:DCYC?", "OUTP:SYNC?", "AM:STAT?", "FM:STAT?", "FSK:STAT?", "BM:STAT?",
    "SWE:STAT?", "TRIG:SOUR?", "DATA:CAT?", "DATA:NVOL:CAT?", "DISP:TEXT 'HELLO'", "DISP:TEXT:CLE",
]
MAX_LINES = 5000


class _HistoryFilter(QObject):
    """Up / Down arrows browse the command history."""

    def __init__(self, page: "TerminalPage"):
        super().__init__(page)
        self._page = page

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() == Qt.Key.Key_Up:
                self._page.browse_history(-1)
                return True
            if event.key() == Qt.Key.Key_Down:
                self._page.browse_history(+1)
                return True
        return super().eventFilter(obj, event)


class TerminalPage(BasePage):
    title_key = "term.title"
    subtitle_key = "term.subtitle"
    nav_key = "nav.terminal"
    icon = "›_"
    requires_connection = False

    def __init__(self, controller: InstrumentController, parent: QWidget | None = None):
        super().__init__(controller, parent)
        self._history: list[str] = []
        self._history_index = 0

        self.output = QPlainTextEdit(readOnly=True)
        self.output.setObjectName("terminal")
        self.output.setMaximumBlockCount(MAX_LINES)
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(10)
        self.output.setFont(font)
        self.output.setMinimumHeight(320)
        self.content_layout.addWidget(self.output, 1)

        input_row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setObjectName("terminal")
        self.input.setFont(font)
        completer = QCompleter(COMMON_COMMANDS, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.input.setCompleter(completer)
        self.input.installEventFilter(_HistoryFilter(self))
        self.send_button = self.bind(QPushButton(), "term.send")
        self.send_button.setProperty("primary", True)
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.send_button)
        self.content_layout.addLayout(input_row)

        options = QHBoxLayout()
        self.show_traffic = self.bind(QCheckBox(), "term.show_traffic")
        self.show_traffic.setChecked(True)
        self.timestamps = self.bind(QCheckBox(), "term.timestamps")
        self.timestamps.setChecked(True)
        self.clear_button = self.bind(QPushButton(), "term.clear")
        self.save_button = self.bind(QPushButton(), "term.save")
        options.addWidget(self.show_traffic)
        options.addWidget(self.timestamps)
        options.addStretch(1)
        options.addWidget(self.clear_button)
        options.addWidget(self.save_button)
        self.content_layout.addLayout(options)

        self.send_button.clicked.connect(self.send)
        self.input.returnPressed.connect(self.send)
        self.clear_button.clicked.connect(self.output.clear)
        self.save_button.clicked.connect(self._save)
        controller.traffic.connect(self.log)
        self._retranslate_all()
        self.set_connected(False)

    def retranslate(self) -> None:
        self.input.setPlaceholderText(tr("term.placeholder"))

    def set_connected(self, connected: bool) -> None:
        self.input.setEnabled(connected)
        self.send_button.setEnabled(connected)

    # ------------------------------------------------------------------ log
    def log(self, kind: str, text: str) -> None:
        if kind in ("tx", "rx") and not self.show_traffic.isChecked():
            return
        stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3] + "  " if self.timestamps.isChecked() else ""
        color = COLORS.get(kind, COLORS["info"])
        shown = text if text else "⏎"
        self.output.appendHtml(
            f'<span style="color:#8b929e">{stamp}</span>'
            f'<span style="color:{color}">{PREFIX.get(kind, "")} {html.escape(shown)}</span>')

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("term.save"),
                                              f"hp33120a_log_{datetime.now():%Y%m%d_%H%M%S}.txt",
                                              "Text (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.output.toPlainText())

    # ------------------------------------------------------------------ commands
    def browse_history(self, step: int) -> None:
        if not self._history:
            return
        self._history_index = max(0, min(len(self._history), self._history_index + step))
        self.input.setText(self._history[self._history_index] if self._history_index < len(self._history) else "")

    def send(self) -> None:
        command = self.input.text().strip()
        if not command:
            return
        if not self._history or self._history[-1] != command:
            self._history.append(command)
        self._history_index = len(self._history)
        self.input.clear()
        # Exchanges are logged as tx/rx traffic; when that view is filtered out,
        # still show what the user typed and what came back.
        echo = not self.show_traffic.isChecked()
        if echo:
            self.log("info", f"→ {command}")
        if "?" in command:
            self.run(lambda d: d.query(command),
                     (lambda r: self.log("info", f"← {r}")) if echo else None, command)
        else:
            self.run(lambda d: d.write(command), None, command)
