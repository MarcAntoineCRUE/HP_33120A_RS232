"""Connection header bar and serial port settings dialog."""

# pylint: disable=no-member
# (pylint cannot see PySide6 Signal.connect; E1101 is a tool false positive in this module)

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ..core.controller import InstrumentController
from ..core.instrument import IdnInfo
from ..core.transport import (
    BAUD_RATES, FLOW_CONTROLS, FRAME_FORMATS, Backend, SerialSettings, check_backend, discover_ports,
)
from ..i18n import tr, translator
from .widgets import StatusLed, TrCombo

_KEY_NO_PORT = "conn.no_port"
_KEY_CONNECT = "conn.connect"


class SerialSettingsDialog(QDialog):
    def __init__(self, settings: SerialSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(14)

        self._hint = QLabel()
        self._hint.setObjectName("hint")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.baud = QComboBox()
        for rate in BAUD_RATES:
            self.baud.addItem(str(rate), rate)
        self.frame = TrCombo([(f"{p}{d}", f"serial.frame.{p}{d}") for p, d in FRAME_FORMATS])
        self.stop_bits = QComboBox()
        self.stop_bits.addItem("1", 1)
        self.stop_bits.addItem("2", 2)
        self.flow = TrCombo([(f, f"serial.flow.{f}") for f in FLOW_CONTROLS])
        self.timeout = QSpinBox()
        self.timeout.setRange(500, 120000)
        self.timeout.setSingleStep(500)
        self.timeout.setSuffix(" ms")
        self.delay = QSpinBox()
        self.delay.setRange(0, 1000)
        self.delay.setSingleStep(10)
        self.delay.setSuffix(" ms")

        self._labels: list[tuple[QLabel, str]] = []
        for key, widget in (("serial.baud", self.baud), ("serial.frame", self.frame),
                            ("serial.stop_bits", self.stop_bits), ("serial.flow", self.flow),
                            ("serial.timeout", self.timeout), ("serial.write_delay", self.delay)):
            label = QLabel()
            self._labels.append((label, key))
            form.addRow(label, widget)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel
                                   | QDialogButtonBox.StandardButton.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(
            lambda: self._load(SerialSettings()))
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        layout.addWidget(buttons)

        self._load(settings)
        self._retranslate()

    def _retranslate(self) -> None:
        self.setWindowTitle(tr("serial.title"))
        self._hint.setText(tr("serial.hint"))
        for label, key in self._labels:
            label.setText(tr(key))

    def _load(self, s: SerialSettings) -> None:
        self.baud.setCurrentIndex(max(0, self.baud.findData(s.baud_rate)))
        self.frame.set_value(f"{s.parity}{s.data_bits}")
        self.stop_bits.setCurrentIndex(max(0, self.stop_bits.findData(s.stop_bits)))
        self.flow.set_value(s.flow_control)
        self.timeout.setValue(s.timeout_ms)
        self.delay.setValue(s.write_delay_ms)

    def settings(self) -> SerialSettings:
        parity, data_bits = {f"{p}{d}": (p, d) for p, d in FRAME_FORMATS}[str(self.frame.value())]
        return SerialSettings(
            baud_rate=self.baud.currentData(), parity=parity, data_bits=data_bits,
            stop_bits=self.stop_bits.currentData(), flow_control=str(self.flow.value()),
            timeout_ms=self.timeout.value(), write_delay_ms=self.delay.value(),
        )


class ConnectionBar(QFrame):
    """Interface / port selection, connect button and status indicator."""

    serial_settings_changed = Signal(object)

    def __init__(self, controller: InstrumentController, backend: Backend, resource: str,
                 serial: SerialSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("connectionBar")
        self._controller = controller
        self._serial = serial
        self._initial_resource = resource
        self._idn: IdnInfo | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(10)

        self._title = QLabel("HP 33120A")
        self._title.setObjectName("appTitle")
        layout.addWidget(self._title)
        layout.addSpacing(16)

        self._backend_label = QLabel()
        self._backend_label.setObjectName("dim")
        self.backend = TrCombo([(Backend.SERIAL, "conn.backend.serial"),
                                (Backend.NI_VISA, "conn.backend.ni"),
                                (Backend.SIMULATION, "conn.backend.sim")])
        self.backend.set_value(backend)
        self._port_label = QLabel()
        self._port_label.setObjectName("dim")
        self.port = QComboBox()
        self.port.setEditable(True)
        self.port.setMinimumWidth(280)
        self.port.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.refresh_button = QPushButton("↻")
        self.refresh_button.setObjectName("iconButton")
        self.refresh_button.setFixedWidth(38)
        self.settings_button = QPushButton("⚙")
        self.settings_button.setObjectName("iconButton")
        self.settings_button.setFixedWidth(38)
        self.connect_button = QPushButton()
        self.connect_button.setProperty("primary", True)
        self.connect_button.setMinimumWidth(130)
        self.connect_button.setCursor(Qt.CursorShape.PointingHandCursor)

        for w in (self._backend_label, self.backend, self._port_label, self.port,
                  self.refresh_button, self.settings_button, self.connect_button):
            layout.addWidget(w)
        layout.addStretch(1)

        self.led = StatusLed()
        self.status = QLabel()
        self.idn_label = QLabel()
        self.idn_label.setObjectName("idnLabel")
        status_box = QVBoxLayout()
        status_box.setSpacing(0)
        status_box.addWidget(self.status)
        status_box.addWidget(self.idn_label)
        layout.addWidget(self.led)
        layout.addLayout(status_box)

        self.backend.currentIndexChanged.connect(self.refresh_ports)
        self.refresh_button.clicked.connect(self.refresh_ports)
        self.settings_button.clicked.connect(self._edit_serial)
        self.connect_button.clicked.connect(self._toggle_connection)
        controller.connection_state_changed.connect(self._update_state)
        controller.identified.connect(self._on_identified)
        translator.language_changed.connect(self.retranslate)

        self.retranslate()
        self.refresh_ports()
        self._update_state(controller.state)

    # ------------------------------------------------------------------ public
    @property
    def serial_settings(self) -> SerialSettings:
        return self._serial

    def current_backend(self) -> Backend:
        return Backend(self.backend.value())

    def current_resource(self) -> str:
        text = self.port.currentText().strip()
        index = self.port.findText(text)
        if index >= 0 and self.port.itemData(index):
            return self.port.itemData(index)
        return text  # manually typed resource string

    def refresh_ports(self) -> None:
        previous = self.current_resource() if self.port.count() else self._initial_resource
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ports = discover_ports(self.current_backend())
        finally:
            QApplication.restoreOverrideCursor()
        self.port.clear()
        for info in ports:
            self.port.addItem(("★ " if info.is_adapter else "") + info.label, info.resource)
            self.port.setItemData(self.port.count() - 1, info.resource, Qt.ItemDataRole.ToolTipRole)
        index = self.port.findData(previous)
        if index >= 0:
            self.port.setCurrentIndex(index)
        elif not ports:
            self.port.setEditText(previous or "")
        self._update_placeholder()

    def _update_placeholder(self) -> None:
        line_edit = self.port.lineEdit()
        if line_edit is not None:
            line_edit.setPlaceholderText(tr(_KEY_NO_PORT))

    # ------------------------------------------------------------------ slots
    def retranslate(self, *_args: object) -> None:
        self._backend_label.setText(tr("conn.interface"))
        self._port_label.setText(tr("conn.port"))
        self.refresh_button.setToolTip(tr("conn.refresh"))
        self.settings_button.setToolTip(tr("conn.serial_settings"))
        self.port.setToolTip(tr("conn.port_tooltip"))
        self._update_placeholder()
        self._update_state(self._controller.state)

    def _edit_serial(self) -> None:
        dialog = SerialSettingsDialog(self._serial, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._serial = dialog.settings()
            self.serial_settings_changed.emit(self._serial)

    def _toggle_connection(self) -> None:
        if self._controller.state == InstrumentController.STATE_DISCONNECTED:
            backend = self.current_backend()
            ok, details = check_backend(backend)
            if not ok:
                self._controller.traffic.emit("error", details)
                self._controller.job_failed.emit(tr(_KEY_CONNECT), tr("conn.backend_missing", details=details))
                return
            resource = self.current_resource()
            if not resource:
                self._controller.job_failed.emit(tr(_KEY_CONNECT), tr(_KEY_NO_PORT))
                return
            self._controller.connect_device(backend, resource, self._serial)
        else:
            self._controller.disconnect_device()

    def _on_identified(self, idn: IdnInfo) -> None:
        self._idn = idn
        self._update_state(self._controller.state)

    def _update_state(self, state: str) -> None:
        connected = state == InstrumentController.STATE_CONNECTED
        connecting = state == InstrumentController.STATE_CONNECTING
        if connected:
            led_state = "ok"
        elif connecting:
            led_state = "busy"
        else:
            led_state = "off"
        self.led.set_state(led_state)
        self.status.setText(tr(f"conn.state.{state}"))
        self.connect_button.setText(tr("conn.disconnect") if connected else tr(_KEY_CONNECT))
        self.connect_button.setEnabled(not connecting)
        for w in (self.backend, self.port, self.refresh_button, self.settings_button):
            w.setEnabled(state == InstrumentController.STATE_DISCONNECTED)
        if connected and self._idn:
            self.idn_label.setText(f"{self._idn.model}  ·  FW {self._idn.firmware}")
        else:
            self.idn_label.setText("")
            if not connected:
                self._idn = None
