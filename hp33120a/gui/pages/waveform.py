"""Main output: function, frequency, amplitude, offset, load, duty cycle, sync."""

# pylint: disable=no-member  # pylint cannot see Qt Signal.connect on PySide6's compiled signals

from __future__ import annotations

import math

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
    QWidget,
)

from ...core.controller import InstrumentController
from ...core.instrument import HP33120A, InstrumentState, Limits, Shape, VoltageUnit
from ...i18n import tr
from ..widgets import NumberSpinBox, FREQ_UNITS, VOLT_UNITS, ChoiceChips, TrCombo, UnitSpinBox, WaveformPreview, format_si
from .base import BasePage

SHAPES = [
    (Shape.SINE, "∿", "shape.sine"),
    (Shape.SQUARE, "⊓", "shape.square"),
    (Shape.TRIANGLE, "⋀", "shape.triangle"),
    (Shape.RAMP, "⟋", "shape.ramp"),
    (Shape.NOISE, "≋", "shape.noise"),
    (Shape.DC, "⎓", "shape.dc"),
    (Shape.USER, "✎", "shape.user"),
]

AMPLITUDE_RANGE = {VoltageUnit.VPP: (0.05, 20.0, " Vpp"), VoltageUnit.VRMS: (0.01, 7.1, " Vrms"),
                   VoltageUnit.DBM: (-40.0, 24.0, " dBm")}


def to_vpp(value: float, unit: str, shape: str) -> float:
    """Approximate peak-to-peak voltage, only for the preview drawing."""
    if unit == VoltageUnit.DBM:
        value = math.sqrt(10 ** (value / 10) * 1e-3 * 50)  # -> Vrms into 50 ohm
        unit = VoltageUnit.VRMS
    if unit == VoltageUnit.VRMS:
        crest: dict[str, float] = {Shape.SQUARE: 1.0, Shape.TRIANGLE: math.sqrt(3), Shape.RAMP: math.sqrt(3)}
        return value * 2 * crest.get(shape, math.sqrt(2))
    return value


class WaveformPage(BasePage):
    title_key = "wave.title"
    subtitle_key = "wave.subtitle"
    nav_key = "nav.waveform"
    icon = "∿"

    def __init__(self, controller: InstrumentController, parent: QWidget | None = None):
        super().__init__(controller, parent)
        self._updating = False
        self._auto_timer = QTimer(self, singleShot=True, interval=400)
        self._auto_timer.timeout.connect(self.apply_to_instrument)

        # ---- function selector
        function_card = self.card("wave.function")
        fl = QVBoxLayout(function_card)
        self.shape = ChoiceChips()
        for value, glyph, _key in SHAPES:
            self.shape.add_option(value, glyph)
        fl.addWidget(self.shape)
        self.content_layout.addWidget(function_card)

        # ---- parameters + preview side by side
        row = QHBoxLayout()
        row.setSpacing(16)
        params = self.card("wave.parameters")
        form = self.form(params)
        self.frequency = UnitSpinBox(FREQ_UNITS, Limits.FREQ_MIN, Limits.FREQ_MAX[Shape.SINE], 1e3)
        self.amplitude = NumberSpinBox()
        self.amplitude.setDecimals(4)
        self.amplitude.setKeyboardTracking(False)
        self.amplitude.setAccelerated(True)
        self.amplitude_unit = QComboBox()
        for unit in VoltageUnit:
            self.amplitude_unit.addItem(unit.value.replace("VPP", "Vpp").replace("VRMS", "Vrms")
                                        .replace("DBM", "dBm"), unit.value)
        self.amplitude_unit.setFixedWidth(80)
        amp_box = QWidget()
        al = QHBoxLayout(amp_box)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(6)
        al.addWidget(self.amplitude, 1)
        al.addWidget(self.amplitude_unit)
        self.offset = UnitSpinBox(VOLT_UNITS, -10.0, 10.0, 0.0, decimals=4, auto_unit=False, default_unit="V")
        self.load = TrCombo([(50.0, "wave.load.50"), (math.inf, "wave.load.highz")])
        self.duty = NumberSpinBox()
        self.duty.setDecimals(1)
        self.duty.setKeyboardTracking(False)
        self.duty.setSuffix(" %")
        self.duty.setRange(*Limits.DUTY)
        self.duty.setValue(50.0)
        self.sync = QCheckBox()
        self.bind(self.sync, "wave.sync_on")

        self._freq_label = self.add_row(form, "wave.frequency", self.frequency)
        self._amp_label = self.add_row(form, "wave.amplitude", amp_box)
        self._offset_label = self.add_row(form, "wave.offset", self.offset)
        self.add_row(form, "wave.load", self.load)
        self._duty_label = self.add_row(form, "wave.duty", self.duty)
        self.add_row(form, "wave.sync", self.sync)
        row.addWidget(params, 3)

        preview_card = self.card("wave.preview")
        pl = QVBoxLayout(preview_card)
        self.preview = WaveformPreview()
        self.summary = QLabel()
        self.summary.setObjectName("value")
        self.summary.setWordWrap(True)
        pl.addWidget(self.preview, 1)
        pl.addWidget(self.summary)
        row.addWidget(preview_card, 2)
        self.content_layout.addLayout(row)

        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.content_layout.addWidget(self.hint)
        self.content_layout.addStretch(1)

        # ---- actions
        actions = QHBoxLayout()
        self.auto_apply = QCheckBox()
        self.bind(self.auto_apply, "wave.auto_apply")
        self.read_button = QPushButton()
        self.bind(self.read_button, "common.read")
        self.apply_button = QPushButton()
        self.bind(self.apply_button, "common.apply")
        self.apply_button.setProperty("primary", True)
        actions.addWidget(self.auto_apply)
        actions.addStretch(1)
        actions.addWidget(self.read_button)
        actions.addWidget(self.apply_button)
        self.content_layout.addLayout(actions)

        # ---- signals
        self.shape.changed.connect(self._on_changed)
        self.frequency.valueChanged.connect(self._on_changed)
        self.amplitude.valueChanged.connect(self._on_changed)
        self.amplitude_unit.currentIndexChanged.connect(self._on_unit_changed)
        self.offset.valueChanged.connect(self._on_changed)
        self.load.currentIndexChanged.connect(self._on_changed)
        self.duty.valueChanged.connect(self._on_changed)
        self.sync.toggled.connect(self._on_changed)
        self.read_button.clicked.connect(self.refresh_requested.emit)
        self.apply_button.clicked.connect(self.apply_to_instrument)

        self._on_unit_changed()
        self.amplitude.setValue(0.1)
        self.sync.setChecked(True)
        self._retranslate_all()
        self._update_view()

    # ------------------------------------------------------------------ view logic
    def retranslate(self) -> None:
        for value, glyph, key in SHAPES:
            self.shape.set_text(value, f"{glyph}  {tr(key)}")
        self._update_view()

    def _on_unit_changed(self) -> None:
        low, high, suffix = AMPLITUDE_RANGE[VoltageUnit(self.amplitude_unit.currentData())]
        self.amplitude.setRange(low, high)
        self.amplitude.setSuffix(suffix)
        self._on_changed()

    def _load_ohms(self) -> float:
        value = self.load.value()
        return float(value) if isinstance(value, (int, float)) and value else 50.0

    def _on_changed(self, _value: object = None) -> None:
        self._update_view()
        if not self._updating and self.auto_apply.isChecked() and self.controller.is_connected:
            self._auto_timer.start()

    def _update_view(self) -> None:
        shape = Shape(self.shape.value())
        high_z = math.isinf(self._load_ohms())
        self.frequency.setRange(Limits.FREQ_MIN, Limits.FREQ_MAX[shape])
        self.frequency.setEnabled(shape not in (Shape.NOISE, Shape.DC))
        self.amplitude.setEnabled(shape != Shape.DC)
        self.amplitude_unit.setEnabled(shape != Shape.DC)
        self.duty.setEnabled(shape == Shape.SQUARE)
        max_offset = Limits.OFFSET_HIGHZ if high_z else Limits.OFFSET_50
        self.offset.setRange(-max_offset, max_offset)

        unit = self.amplitude_unit.currentData()
        vpp = 0.0 if shape == Shape.DC else to_vpp(self.amplitude.value(), unit, shape)
        self.preview.set_params(shape.value, vpp, self.offset.value(), self.duty.value(), max_offset)

        parts = [tr(f"shape.{shape.name.lower()}")]
        if shape not in (Shape.NOISE, Shape.DC):
            parts.append(format_si(self.frequency.value(), "Hz"))
        if shape != Shape.DC:
            parts.append(f"{self.amplitude.value():g} {self.amplitude_unit.currentText()}")
        parts.append(tr("wave.offset_short", value=format_si(self.offset.value(), "V", 4)))
        self.summary.setText("  ·  ".join(parts))

        hints = {Shape.NOISE: "wave.hint.noise", Shape.DC: "wave.hint.dc", Shape.USER: "wave.hint.user"}
        hint = tr(hints[shape]) if shape in hints else tr("wave.hint.limits",
                                                           fmax=format_si(Limits.FREQ_MAX[shape], "Hz"))
        self.hint.setText(hint)

    # ------------------------------------------------------------------ instrument
    def apply_to_instrument(self) -> None:
        shape = Shape(self.shape.value())
        frequency = self.frequency.value()
        amplitude = self.amplitude.value()
        unit = VoltageUnit(self.amplitude_unit.currentData())
        offset = self.offset.value()
        load = self._load_ohms()
        duty = self.duty.value()
        sync = self.sync.isChecked()

        def job(dev: HP33120A) -> None:
            dev.set_output_load(load)          # before amplitude: it changes the allowed range
            if shape == Shape.DC:
                dev.apply(Shape.DC, None, None, offset)
            else:
                dev.set_voltage_unit(unit)
                dev.apply(shape, None if shape == Shape.NOISE else frequency, amplitude, offset)
            if shape == Shape.SQUARE:
                dev.set_duty_cycle(duty)
            dev.set_sync(sync)

        self.run(job, lambda _r: self.status_message.emit(tr("wave.applied")), tr("wave.apply_job"))

    def apply_state(self, state: InstrumentState) -> None:
        self._updating = True
        try:
            self.shape.set_value(state.shape)
            self.load.set_value(math.inf if math.isinf(state.output_load) else 50.0)
            self.amplitude_unit.setCurrentIndex(max(0, self.amplitude_unit.findData(state.voltage_unit.value)))
            self.frequency.setValue(state.frequency)
            self.amplitude.setValue(state.amplitude)
            self.offset.setValue(state.offset)
            self.duty.setValue(state.duty_cycle)
            self.sync.setChecked(state.sync)
        finally:
            self._updating = False
        self._update_view()
