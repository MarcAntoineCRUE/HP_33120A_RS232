"""Modulation modes: AM, FM, FSK, Burst, Sweep, plus trigger settings.

The 33120A runs only one modulation mode at a time: enabling one turns the
others off.
"""

# pylint: disable=no-member  # pylint cannot see Qt Signal.connect on PySide6's compiled signals

from __future__ import annotations

from typing import Any, Callable, cast

from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QTabWidget, QVBoxLayout,
    QWidget,
)

from ...core.controller import InstrumentController
from ...core.instrument import (
    AmSource, HP33120A, InstrumentState, Limits, Modulation, ModShape, Source, SweepSpacing, TriggerSource,
)
from ...i18n import tr
from ..widgets import NumberSpinBox, FREQ_UNITS, TIME_UNITS, TrCombo, UnitSpinBox
from .base import BasePage

MOD_SHAPES: list[tuple[object, str]] = [(s, f"modshape.{s.name.lower()}") for s in ModShape]
SOURCE_LABEL_KEY = "mod.source"
SOURCE_INT_KEY = "mod.source.int"
SOURCE_EXT_KEY = "mod.source.ext"

_SET_ENABLED = {
    Modulation.AM: HP33120A.set_am_enabled, Modulation.FM: HP33120A.set_fm_enabled,
    Modulation.FSK: HP33120A.set_fsk_enabled, Modulation.BURST: HP33120A.set_burst_enabled,
    Modulation.SWEEP: HP33120A.set_sweep_enabled,
}


class ModulationPage(BasePage):
    title_key = "mod.title"
    subtitle_key = "mod.subtitle"
    nav_key = "nav.modulation"
    icon = "≈"

    def __init__(self, controller: InstrumentController, parent: QWidget | None = None):
        super().__init__(controller, parent)

        # ---- status row
        status = QHBoxLayout()
        status.addWidget(self.label("mod.active"))
        self.active = QLabel()
        self.active.setObjectName("badge")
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
        self._tab_keys: list[str] = []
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

    def _footer(self, layout: QVBoxLayout, apply_slot: Callable[[], None]) -> tuple[QCheckBox, QPushButton]:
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
        self.am_depth = NumberSpinBox(decimals=1, suffix=" %")
        self.am_depth.setKeyboardTracking(False)
        self.am_depth.setRange(*Limits.AM_DEPTH)
        self.am_depth.setValue(100.0)
        self.am_shape = TrCombo(MOD_SHAPES)
        self.am_freq = UnitSpinBox(FREQ_UNITS, *Limits.AM_FREQ, 100.0)
        self.am_source = TrCombo([(AmSource.BOTH, "mod.source.both"), (AmSource.EXTERNAL, SOURCE_EXT_KEY)])
        self.add_row(form, "mod.am.depth", self.am_depth)
        self.add_row(form, "mod.int_shape", self.am_shape)
        self.add_row(form, "mod.int_freq", self.am_freq)
        self.add_row(form, SOURCE_LABEL_KEY, self.am_source)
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
        self.fsk_source = TrCombo([(Source.INTERNAL, SOURCE_INT_KEY), (Source.EXTERNAL, SOURCE_EXT_KEY)])
        self.add_row(form, "mod.fsk.hop", self.fsk_freq)
        self.add_row(form, "mod.fsk.rate", self.fsk_rate)
        self.add_row(form, SOURCE_LABEL_KEY, self.fsk_source)
        layout.addWidget(card)
        self.fsk_enable, _ = self._footer(layout, self._apply_fsk)

    def _build_burst(self) -> None:
        _page, layout = self._tab("mod.tab.burst")
        card = self.card("mod.burst.title")
        form = self.form(card)
        cycles_box = QWidget()
        cl = QHBoxLayout(cycles_box)
        cl.setContentsMargins(0, 0, 0, 0)
        self.burst_cycles = QSpinBox()
        self.burst_cycles.setKeyboardTracking(False)
        self.burst_cycles.setRange(*Limits.BURST_CYCLES)
        self.burst_infinite = self.bind(QCheckBox(), "mod.burst.infinite")
        self.burst_infinite.toggled.connect(self.burst_cycles.setDisabled)
        cl.addWidget(self.burst_cycles, 1)
        cl.addWidget(self.burst_infinite)
        self.burst_phase = NumberSpinBox(decimals=1, suffix=" °")
        self.burst_phase.setKeyboardTracking(False)
        self.burst_phase.setRange(*Limits.BURST_PHASE)
        self.burst_rate = UnitSpinBox(FREQ_UNITS, *Limits.BURST_RATE, 100.0)
        self.burst_source = TrCombo([(Source.INTERNAL, SOURCE_INT_KEY), (Source.EXTERNAL, SOURCE_EXT_KEY)])
        self.add_row(form, "mod.burst.cycles", cycles_box)
        self.add_row(form, "mod.burst.phase", self.burst_phase)
        self.add_row(form, "mod.burst.rate", self.burst_rate)
        self.add_row(form, SOURCE_LABEL_KEY, self.burst_source)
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
        hint = QLabel()
        hint.setObjectName("hint")
        self.bind(hint, "trig.hint")
        self.content_layout.addWidget(card)
        self.content_layout.addWidget(hint)
        apply_button.clicked.connect(self._apply_trigger)
        self.trigger_button.clicked.connect(
            lambda: self.run(lambda d: d.trigger(), lambda _: self.status_message.emit(tr("trig.sent")),
                             tr("trig.send")))

    # ------------------------------------------------------------------ apply
    def _apply_mode(self, mode: Modulation, enabled: bool, configure: Callable[[HP33120A], None],
                    description: str) -> None:
        def job(dev: HP33120A) -> None:
            configure(dev)
            _SET_ENABLED[mode](dev, enabled)  # enable last

        def done(_result: Any) -> None:
            self.status_message.emit(tr("mod.applied", mode=tr(f"mod.tab.{mode.name.lower()}")))
            self.refresh_requested.emit()

        self.run(job, done, description)

    def _apply_am(self) -> None:
        depth, freq = self.am_depth.value(), self.am_freq.value()
        shape, source = cast(ModShape, self.am_shape.value()), cast(AmSource, self.am_source.value())

        def configure(dev: HP33120A) -> None:
            dev.set_am_depth(depth)
            dev.set_am_shape(shape)
            dev.set_am_frequency(freq)
            dev.set_am_source(source)

        self._apply_mode(Modulation.AM, self.am_enable.isChecked(), configure, "AM")

    def _apply_fm(self) -> None:
        dev_hz, freq = self.fm_dev.value(), self.fm_freq.value()
        shape = cast(ModShape, self.fm_shape.value())

        def configure(dev: HP33120A) -> None:
            dev.set_fm_deviation(dev_hz)
            dev.set_fm_shape(shape)
            dev.set_fm_frequency(freq)

        self._apply_mode(Modulation.FM, self.fm_enable.isChecked(), configure, "FM")

    def _apply_fsk(self) -> None:
        freq, rate = self.fsk_freq.value(), self.fsk_rate.value()
        source = cast(Source, self.fsk_source.value())

        def configure(dev: HP33120A) -> None:
            dev.set_fsk_frequency(freq)
            dev.set_fsk_rate(rate)
            dev.set_fsk_source(source)

        self._apply_mode(Modulation.FSK, self.fsk_enable.isChecked(), configure, "FSK")

    def _apply_burst(self) -> None:
        cycles = None if self.burst_infinite.isChecked() else self.burst_cycles.value()
        phase, rate = self.burst_phase.value(), self.burst_rate.value()
        source = cast(Source, self.burst_source.value())

        def configure(dev: HP33120A) -> None:
            dev.set_burst_cycles(cycles)
            dev.set_burst_phase(phase)
            dev.set_burst_rate(rate)
            dev.set_burst_source(source)

        self._apply_mode(Modulation.BURST, self.burst_enable.isChecked(), configure, "Burst")

    def _apply_sweep(self) -> None:
        start, stop = self.sweep_start.value(), self.sweep_stop.value()
        spacing, time_s = cast(SweepSpacing, self.sweep_spacing.value()), self.sweep_time.value()

        def configure(dev: HP33120A) -> None:
            dev.set_sweep_start(start)
            dev.set_sweep_stop(stop)
            dev.set_sweep_spacing(spacing)
            dev.set_sweep_time(time_s)

        self._apply_mode(Modulation.SWEEP, self.sweep_enable.isChecked(), configure, "Sweep")

    def _apply_trigger(self) -> None:
        source = cast(TriggerSource, self.trigger_source.value())
        self.run(lambda d: d.set_trigger_source(source),
                 lambda _: self.status_message.emit(tr("trig.applied")), tr("trig.title"))

    def _all_off(self) -> None:
        def done(_result: Any) -> None:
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

    def apply_state(self, state: InstrumentState) -> None:
        self.am_enable.setChecked(state.am_enabled)
        self.am_depth.setValue(state.am_depth)
        self.am_shape.set_value(state.am_shape)
        self.am_freq.setValue(state.am_frequency)
        self.am_source.set_value(state.am_source)
        self.fm_enable.setChecked(state.fm_enabled)
        self.fm_dev.setValue(state.fm_deviation)
        self.fm_shape.set_value(state.fm_shape)
        self.fm_freq.setValue(state.fm_frequency)
        self.fsk_enable.setChecked(state.fsk_enabled)
        self.fsk_freq.setValue(state.fsk_frequency)
        self.fsk_rate.setValue(state.fsk_rate)
        self.fsk_source.set_value(state.fsk_source)
        self.burst_enable.setChecked(state.burst_enabled)
        self.burst_infinite.setChecked(state.burst_cycles is None)
        if state.burst_cycles is not None:
            self.burst_cycles.setValue(state.burst_cycles)
        self.burst_phase.setValue(state.burst_phase)
        self.burst_rate.setValue(state.burst_rate)
        self.burst_source.set_value(state.burst_source)
        self.sweep_enable.setChecked(state.sweep_enabled)
        self.sweep_start.setValue(state.sweep_start)
        self.sweep_stop.setValue(state.sweep_stop)
        self.sweep_spacing.set_value(state.sweep_spacing)
        self.sweep_time.setValue(state.sweep_time)
        self.trigger_source.set_value(state.trigger_source)
        self._set_active(state.active_modulation)
