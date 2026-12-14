"""Modulation modes: AM, FM, FSK, Burst, Sweep, plus trigger settings.

The 33120A runs only one modulation mode at a time: enabling one turns the
others off.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QTabWidget, QVBoxLayout,
    QWidget,
)

from ...core.instrument import (
    AmSource, InstrumentState, Limits, Modulation, ModShape, Source, SweepSpacing, TriggerSource,
)
from ...i18n import tr
from ..widgets import NumberSpinBox, FREQ_UNITS, TIME_UNITS, TrCombo, UnitSpinBox
from .base import BasePage

MOD_SHAPES = [(s, f"modshape.{s.name.lower()}") for s in ModShape]


class ModulationPage(BasePage):
    title_key = "mod.title"
    subtitle_key = "mod.subtitle"
    nav_key = "nav.modulation"
    icon = "≈"

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(controller, parent)

        # ---- status row
        status = QHBoxLayout()
        status.addWidget(self.label("mod.active"))
        self.active = QLabel(objectName="badge")
        status.addWidget(self.active)
        status.addStretch(1)
        self.read_button = self.bind(QPushButton(), "common.read")
        self.off_button = self.bind(QPushButton(), "mod.all_off")
        self.off_button.setProperty("danger", True)
        status.addWidget(self.read_button)
        status.addWidget(self.off_button)
        self.content_layout.addLayout(status)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.content_layout.addWidget(self.tabs)
        self._tab_keys = []
        self._build_am()
        self._build_fm()
        self._build_fsk()
        self._build_burst()
        self._build_sweep()
        self._build_trigger()
        self.content_layout.addStretch(1)

        self.read_button.clicked.connect(self.refresh_requested.emit)
        self.off_button.clicked.connect(self._all_off)
        self._set_active(Modulation.NONE)
        self._retranslate_all()

    # ------------------------------------------------------------------ builders
    def _tab(self, key: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        self.tabs.addTab(page, "")
        self._tab_keys.append(key)
        return page, layout

    def _footer(self, layout: QVBoxLayout, apply_slot) -> tuple[QCheckBox, QPushButton]:
        row = QHBoxLayout()
        enable = self.bind(QCheckBox(), "mod.enable")
        apply_button = self.bind(QPushButton(), "common.apply")
        apply_button.setProperty("primary", True)
        apply_button.clicked.connect(apply_slot)
        row.addWidget(enable)
        row.addStretch(1)
        row.addWidget(apply_button)
        layout.addLayout(row)
        return enable, apply_button

    def _build_am(self) -> None:
        _page, layout = self._tab("mod.tab.am")
        card = self.card("mod.am.title")
        form = self.form(card)
        self.am_depth = NumberSpinBox(decimals=1, suffix=" %", keyboardTracking=False)
        self.am_depth.setRange(*Limits.AM_DEPTH)
        self.am_depth.setValue(100.0)
        self.am_shape = TrCombo(MOD_SHAPES)
        self.am_freq = UnitSpinBox(FREQ_UNITS, *Limits.AM_FREQ, 100.0)
        self.am_source = TrCombo([(AmSource.BOTH, "mod.source.both"), (AmSource.EXTERNAL, "mod.source.ext")])
        self.add_row(form, "mod.am.depth", self.am_depth)
        self.add_row(form, "mod.int_shape", self.am_shape)
        self.add_row(form, "mod.int_freq", self.am_freq)
        self.add_row(form, "mod.source", self.am_source)
        layout.addWidget(card)
        self.am_enable, _ = self._footer(layout, self._apply_am)

    def _build_fm(self) -> None:
        _page, layout = self._tab("mod.tab.fm")
        card = self.card("mod.fm.title")
        form = self.form(card)
        self.fm_dev = UnitSpinBox(FREQ_UNITS, *Limits.FM_DEVIATION, 100.0)
        self.fm_shape = TrCombo(MOD_SHAPES)
        self.fm_freq = UnitSpinBox(FREQ_UNITS, *Limits.FM_FREQ, 10.0)
        self.add_row(form, "mod.fm.deviation", self.fm_dev)
        self.add_row(form, "mod.int_shape", self.fm_shape)
        self.add_row(form, "mod.int_freq", self.fm_freq)
        layout.addWidget(card)
        self.fm_enable, _ = self._footer(layout, self._apply_fm)

    def _build_fsk(self) -> None:
        _page, layout = self._tab("mod.tab.fsk")
        card = self.card("mod.fsk.title")
        form = self.form(card)
        self.fsk_freq = UnitSpinBox(FREQ_UNITS, *Limits.FSK_FREQ, 100.0)
        self.fsk_rate = UnitSpinBox(FREQ_UNITS, *Limits.FSK_RATE, 10.0)
        self.fsk_source = TrCombo([(Source.INTERNAL, "mod.source.int"), (Source.EXTERNAL, "mod.source.ext")])
        self.add_row(form, "mod.fsk.hop", self.fsk_freq)
        self.add_row(form, "mod.fsk.rate", self.fsk_rate)
        self.add_row(form, "mod.source", self.fsk_source)
        layout.addWidget(card)
        self.fsk_enable, _ = self._footer(layout, self._apply_fsk)

    def _build_burst(self) -> None:
        _page, layout = self._tab("mod.tab.burst")
        card = self.card("mod.burst.title")
        form = self.form(card)
        cycles_box = QWidget()
        cl = QHBoxLayout(cycles_box)
        cl.setContentsMargins(0, 0, 0, 0)
        self.burst_cycles = QSpinBox(keyboardTracking=False)
        self.burst_cycles.setRange(*Limits.BURST_CYCLES)
        self.burst_infinite = self.bind(QCheckBox(), "mod.burst.infinite")
        self.burst_infinite.toggled.connect(lambda on: self.burst_cycles.setDisabled(on))
        cl.addWidget(self.burst_cycles, 1)
        cl.addWidget(self.burst_infinite)
        self.burst_phase = NumberSpinBox(decimals=1, suffix=" °", keyboardTracking=False)
        self.burst_phase.setRange(*Limits.BURST_PHASE)
        self.burst_rate = UnitSpinBox(FREQ_UNITS, *Limits.BURST_RATE, 100.0)
        self.burst_source = TrCombo([(Source.INTERNAL, "mod.source.int"), (Source.EXTERNAL, "mod.source.ext")])
        self.add_row(form, "mod.burst.cycles", cycles_box)
        self.add_row(form, "mod.burst.phase", self.burst_phase)
        self.add_row(form, "mod.burst.rate", self.burst_rate)
        self.add_row(form, "mod.source", self.burst_source)
        layout.addWidget(card)
        self.burst_enable, _ = self._footer(layout, self._apply_burst)

    def _build_sweep(self) -> None:
        _page, layout = self._tab("mod.tab.sweep")
        card = self.card("mod.sweep.title")
        form = self.form(card)
        self.sweep_start = UnitSpinBox(FREQ_UNITS, *Limits.SWEEP_FREQ, 100.0)
        self.sweep_stop = UnitSpinBox(FREQ_UNITS, *Limits.SWEEP_FREQ, 1e3)
        self.sweep_spacing = TrCombo([(SweepSpacing.LINEAR, "mod.sweep.lin"),
                                      (SweepSpacing.LOGARITHMIC, "mod.sweep.log")])
        self.sweep_time = UnitSpinBox(TIME_UNITS, *Limits.SWEEP_TIME, 1.0, decimals=3)
        self.add_row(form, "mod.sweep.start", self.sweep_start)
        self.add_row(form, "mod.sweep.stop", self.sweep_stop)
        self.add_row(form, "mod.sweep.spacing", self.sweep_spacing)
        self.add_row(form, "mod.sweep.time", self.sweep_time)
        layout.addWidget(card)
        self.sweep_enable, _ = self._footer(layout, self._apply_sweep)

    def _build_trigger(self) -> None:
        card = self.card("trig.title")
        layout = QHBoxLayout(card)
        layout.addWidget(self.label("trig.source"))
        self.trigger_source = TrCombo([(TriggerSource.IMMEDIATE, "trig.imm"),
                                       (TriggerSource.EXTERNAL, "trig.ext"),
                                       (TriggerSource.BUS, "trig.bus")])
        layout.addWidget(self.trigger_source, 1)
        apply_button = self.bind(QPushButton(), "common.apply")
        self.trigger_button = self.bind(QPushButton(), "trig.send")
        self.trigger_button.setProperty("primary", True)
        layout.addWidget(apply_button)
        layout.addWidget(self.trigger_button)
        hint = QLabel(objectName="hint")
        self.bind(hint, "trig.hint")
        self.content_layout.addWidget(card)
        self.content_layout.addWidget(hint)
        apply_button.clicked.connect(self._apply_trigger)
        self.trigger_button.clicked.connect(
            lambda: self.run(lambda d: d.trigger(), lambda _: self.status_message.emit(tr("trig.sent")),
                             tr("trig.send")))

    # ------------------------------------------------------------------ apply
    def _apply_mode(self, mode: Modulation, enabled: bool, configure, description: str) -> None:
        def job(dev):
            configure(dev)
            getattr(dev, {Modulation.AM: "set_am_enabled", Modulation.FM: "set_fm_enabled",
                          Modulation.FSK: "set_fsk_enabled", Modulation.BURST: "set_burst_enabled",
                          Modulation.SWEEP: "set_sweep_enabled"}[mode])(enabled)  # enable last

        def done(_result):
            self.status_message.emit(tr("mod.applied", mode=tr(f"mod.tab.{mode.name.lower()}")))
            self.refresh_requested.emit()

        self.run(job, done, description)

    def _apply_am(self) -> None:
        depth, shape, freq, source = (self.am_depth.value(), self.am_shape.value(),
                                      self.am_freq.value(), self.am_source.value())

        def configure(dev):
            dev.set_am_depth(depth)
            dev.set_am_shape(shape)
            dev.set_am_frequency(freq)
            dev.set_am_source(source)

        self._apply_mode(Modulation.AM, self.am_enable.isChecked(), configure, "AM")

    def _apply_fm(self) -> None:
        dev_hz, shape, freq = self.fm_dev.value(), self.fm_shape.value(), self.fm_freq.value()

        def configure(dev):
            dev.set_fm_deviation(dev_hz)
            dev.set_fm_shape(shape)
            dev.set_fm_frequency(freq)

        self._apply_mode(Modulation.FM, self.fm_enable.isChecked(), configure, "FM")

    def _apply_fsk(self) -> None:
        freq, rate, source = self.fsk_freq.value(), self.fsk_rate.value(), self.fsk_source.value()

        def configure(dev):
            dev.set_fsk_frequency(freq)
            dev.set_fsk_rate(rate)
            dev.set_fsk_source(source)

        self._apply_mode(Modulation.FSK, self.fsk_enable.isChecked(), configure, "FSK")

    def _apply_burst(self) -> None:
        cycles = None if self.burst_infinite.isChecked() else self.burst_cycles.value()
        phase, rate, source = self.burst_phase.value(), self.burst_rate.value(), self.burst_source.value()

        def configure(dev):
            dev.set_burst_cycles(cycles)
            dev.set_burst_phase(phase)
            dev.set_burst_rate(rate)
            dev.set_burst_source(source)

        self._apply_mode(Modulation.BURST, self.burst_enable.isChecked(), configure, "Burst")

    def _apply_sweep(self) -> None:
        start, stop = self.sweep_start.value(), self.sweep_stop.value()
        spacing, time_s = self.sweep_spacing.value(), self.sweep_time.value()

        def configure(dev):
            dev.set_sweep_start(start)
            dev.set_sweep_stop(stop)
            dev.set_sweep_spacing(spacing)
            dev.set_sweep_time(time_s)

        self._apply_mode(Modulation.SWEEP, self.sweep_enable.isChecked(), configure, "Sweep")

    def _apply_trigger(self) -> None:
        source = self.trigger_source.value()
        self.run(lambda d: d.set_trigger_source(source),
                 lambda _: self.status_message.emit(tr("trig.applied")), tr("trig.title"))

    def _all_off(self) -> None:
        def done(_result):
            self.status_message.emit(tr("mod.all_off_done"))
            self.refresh_requested.emit()

        self.run(lambda d: d.disable_modulation(), done, tr("mod.all_off"))

    # ------------------------------------------------------------------ state
    def _set_active(self, mode: Modulation) -> None:
        self._active_mode = mode
        self.active.setText(tr("mod.none") if mode == Modulation.NONE else tr(f"mod.tab.{mode.name.lower()}"))

    def retranslate(self) -> None:
        for index, key in enumerate(self._tab_keys):
            self.tabs.setTabText(index, tr(key))
        self._set_active(getattr(self, "_active_mode", Modulation.NONE))

    def apply_state(self, s: InstrumentState) -> None:
        self.am_enable.setChecked(s.am_enabled)
        self.am_depth.setValue(s.am_depth)
        self.am_shape.set_value(s.am_shape)
        self.am_freq.setValue(s.am_frequency)
        self.am_source.set_value(s.am_source)
        self.fm_enable.setChecked(s.fm_enabled)
        self.fm_dev.setValue(s.fm_deviation)
        self.fm_shape.set_value(s.fm_shape)
        self.fm_freq.setValue(s.fm_frequency)
        self.fsk_enable.setChecked(s.fsk_enabled)
        self.fsk_freq.setValue(s.fsk_frequency)
        self.fsk_rate.setValue(s.fsk_rate)
        self.fsk_source.set_value(s.fsk_source)
        self.burst_enable.setChecked(s.burst_enabled)
        self.burst_infinite.setChecked(s.burst_cycles is None)
        if s.burst_cycles is not None:
            self.burst_cycles.setValue(s.burst_cycles)
        self.burst_phase.setValue(s.burst_phase)
        self.burst_rate.setValue(s.burst_rate)
        self.burst_source.set_value(s.burst_source)
        self.sweep_enable.setChecked(s.sweep_enabled)
        self.sweep_start.setValue(s.sweep_start)
        self.sweep_stop.setValue(s.sweep_stop)
        self.sweep_spacing.set_value(s.sweep_spacing)
        self.sweep_time.setValue(s.sweep_time)
        self.trigger_source.set_value(s.trigger_source)
        self._set_active(s.active_modulation)
