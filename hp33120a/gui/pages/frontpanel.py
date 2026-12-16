"""Front panel: the 33120A keys, knob and display, to operate the instrument like on the bench."""

# pylint: disable=no-member  # pylint cannot see Qt Signal.connect on PySide6's compiled signals

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from ...core.controller import InstrumentController
from ...core.frontpanel import Done, Fail, FrontPanel, Job, Key
from ...core.instrument import IdnInfo, InstrumentState
from ...core.transport import SerialSettings
from ...i18n import tr
from ..faceplate import FaceplateWidget
from .base import BasePage

ARROW_NAMES = {"up": Key.UP, "down": Key.DOWN, "left": Key.LEFT, "right": Key.RIGHT}


class FrontPanelPage(BasePage):
    title_key = "panel.title"
    subtitle_key = "panel.subtitle"
    nav_key = "nav.panel"
    icon = "🎛"
    requires_connection = False        # the panel is always visible, it just goes dark when not connected

    def __init__(self, controller: InstrumentController, parent: QWidget | None = None):
        super().__init__(controller, parent)
        self.dirty = False             # the instrument was changed from here: other pages need a refresh
        self.panel = FrontPanel(self._send)
        self.face = FaceplateWidget()
        self.content_layout.addWidget(self.face, 1)

        row = QHBoxLayout()
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.mode_button = QPushButton()
        row.addWidget(self.hint, 1)
        row.addWidget(self.mode_button)
        self.content_layout.addLayout(row)

        self.face.key_pressed.connect(self._on_key)
        self.face.knob_turned.connect(self.panel.turn)
        self.face.typed.connect(self._on_typed)
        self.face.power_clicked.connect(lambda: self.status_message.emit(tr("panel.power_hint")))
        self.mode_button.clicked.connect(self._toggle_local)
        self.panel.listeners.append(self._refresh_face)

        self._timer = QTimer(self, interval=200)
        self._timer.timeout.connect(self.panel.tick)
        self._timer.start()
        controller.connection_state_changed.connect(self._on_connection)
        controller.instrument_errors.connect(self.panel.push_errors)
        controller.identified.connect(self._on_identified)

        self._retranslate_all()
        self._on_connection(controller.state)

    # ------------------------------------------------------------------ plumbing
    def _send(self, fn: Job, on_done: Done | None, on_fail: Fail | None, description: str) -> None:
        self.dirty = True
        self.controller.submit(fn, on_done, description or tr("panel.title"), True, on_fail)

    def retranslate(self) -> None:
        self.hint.setText(tr("panel.hint"))
        self._refresh_face()

    def _refresh_face(self) -> None:
        self.face.set_display(self.panel.display())
        connected = self.controller.is_connected
        self.mode_button.setEnabled(connected)
        self.mode_button.setText(tr("panel.remote") if self.panel.local else tr("panel.local"))

    # ------------------------------------------------------------------ events from the widget
    def _on_key(self, key: str, long: bool) -> None:
        self.panel.press(Key(key), long)

    def _on_typed(self, name: str) -> None:
        if name in ARROW_NAMES:
            self.panel.press(ARROW_NAMES[name])
        elif name == "enter":
            self.panel.press(Key.ENTER)
        elif name == "escape":
            self.panel.cancel()
        elif name == "backspace":
            if self.panel.num is not None:
                self.panel.press(Key.LEFT)
        else:
            self.panel.digit(name)

    def _toggle_local(self) -> None:
        if self.panel.local:
            self.panel.go_remote()
        else:
            self.panel.go_local()

    # ------------------------------------------------------------------ events from the application
    def _on_connection(self, state: str) -> None:
        self.panel.set_remote(state == InstrumentController.STATE_CONNECTED)

    def _on_identified(self, idn: IdnInfo) -> None:
        self.panel.idn = idn

    def set_serial_settings(self, settings: SerialSettings) -> None:
        """What the I/O MENU shows (it can only be changed on the instrument itself)."""
        parity = {"none": "NONE", "even": "EVEN", "odd": "ODD"}.get(settings.parity, settings.parity.upper())
        self.panel.io_info.update({
            "BAUD RATE": f"{settings.baud_rate} BAUD",
            "PARITY": f"{parity} {settings.data_bits} BITS",
        })

    def apply_state(self, state: InstrumentState) -> None:
        self.panel.load_state(state)
        if self.controller.is_connected:
            self.controller.submit(lambda dev: (dev.arb_catalog(), dev.get_selected_arb()),
                                   lambda r: self.panel.set_arbs(*r), "Arb list", False)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self.controller.is_connected:
            self.refresh_requested.emit()         # show what the other pages may have changed
