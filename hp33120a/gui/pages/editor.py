"""Arbitrary waveform editor: design offline, save / load on the PC, send to the instrument.

Works with no instrument connected. Only the "send" button needs a connection.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRegularExpression, QStandardPaths
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from ...core import waveform as wf
from ...core.instrument import BUILTIN_ARBS, Limits, Shape, VoltageUnit
from ...i18n import tr
from ..widgets import FREQ_UNITS, VOLT_UNITS, TrCombo, UnitSpinBox, WaveformCanvas, format_si
from .base import BasePage

KINDS = [(kind, f"editor.kind.{kind}") for kind in wf.GENERATORS]


class EditorPage(BasePage):
    title_key = "editor.title"
    subtitle_key = "editor.subtitle"
    nav_key = "nav.editor"
    icon = "▤"
    requires_connection = False   # offline by design

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(controller, parent)
        self._path: Path | None = None
        self._dirty = False
        self._connected = False
        self._last_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)

        # ---- canvas
        self.canvas = WaveformCanvas()
        self.canvas.set_points(wf.generate("sine", wf.DEFAULT_POINTS))
        self.canvas.setMinimumHeight(220)
        self.content_layout.addWidget(self.canvas)
        self.info = QLabel(objectName="dim")
        self.info.setWordWrap(True)
        self.content_layout.addWidget(self.info)
        hint = QLabel(objectName="hint")
        hint.setWordWrap(True)
        self.bind(hint, "editor.hint")
        self.content_layout.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        grid.addWidget(self._build_generator(), 0, 0)
        grid.addWidget(self._build_output(), 0, 1)
        grid.addWidget(self._build_file(), 1, 0)
        grid.addWidget(self._build_instrument(), 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.content_layout.addLayout(grid)
        self.content_layout.addStretch(1)

        self.canvas.edited.connect(self._on_edited)
        self._retranslate_all()
        self._update_info()
        self._update_duty_enabled()
        self._update_send_enabled()

    # ------------------------------------------------------------------ construction
    def _build_generator(self) -> QWidget:
        card = self.card("editor.generator")
        form = self.form(card)
        self.kind = TrCombo(KINDS)
        self.add_row(form, "editor.kind", self.kind)
        self.count = QSpinBox()
        self.count.setRange(*Limits.ARB_POINTS)
        self.count.setValue(wf.DEFAULT_POINTS)
        self.count.setSingleStep(64)
        self.add_row(form, "editor.count", self.count)
        self.cycles = QSpinBox()
        self.cycles.setRange(1, 100)
        self.add_row(form, "editor.cycles", self.cycles)
        self.gen_amplitude = QSpinBox()
        self.gen_amplitude.setRange(1, 100)
        self.gen_amplitude.setSuffix(" %")
        self.gen_amplitude.setValue(100)
        self.add_row(form, "editor.gen_amplitude", self.gen_amplitude)
        self.gen_offset = QSpinBox()
        self.gen_offset.setRange(-100, 100)
        self.gen_offset.setSuffix(" %")
        self.add_row(form, "editor.gen_offset", self.gen_offset)
        self.duty = QSpinBox()
        self.duty.setRange(1, 99)
        self.duty.setSuffix(" %")
        self.duty.setValue(50)
        self.add_row(form, "editor.duty", self.duty)

        self.generate_button = self.bind(QPushButton(), "editor.generate")
        self.generate_button.setProperty("primary", True)
        form.addRow(self.generate_button)

        ops = QGridLayout()
        self.op_buttons = {}
        for position, (key, fn) in enumerate((
            ("normalize", lambda v: wf.normalize(v)),
            ("invert", lambda v: wf.invert(v)),
            ("reverse", lambda v: wf.reverse(v)),
            ("smooth", lambda v: wf.smooth(v, 5)),
            ("resample", lambda v: wf.resample(v, self.count.value())),
        )):
            button = self.bind(QPushButton(), f"editor.op.{key}")
            button.clicked.connect(lambda _c=False, f=fn: self._transform(f))
            ops.addWidget(button, position // 3, position % 3)
            self.op_buttons[key] = button
        form.addRow(ops)

        self.generate_button.clicked.connect(self._generate)
        self.kind.currentIndexChanged.connect(self._update_duty_enabled)
        return card

    def _build_output(self) -> QWidget:
        card = self.card("editor.output")
        form = self.form(card)
        self.name = QLineEdit("MYWAVE")
        self.name.setMaxLength(8)
        self.name.setValidator(QRegularExpressionValidator(QRegularExpression("[A-Za-z][A-Za-z0-9_]{0,7}")))
        self.add_row(form, "editor.name", self.name)
        self.frequency = UnitSpinBox(FREQ_UNITS, Limits.FREQ_MIN, Limits.FREQ_MAX[Shape.USER], 1e3)
        self.add_row(form, "editor.frequency", self.frequency)
        self.amplitude = UnitSpinBox(VOLT_UNITS, 0.05, 20.0, 1.0, decimals=4, auto_unit=False, default_unit="V")
        self.add_row(form, "editor.amplitude", self.amplitude)
        self.offset = UnitSpinBox(VOLT_UNITS, -10.0, 10.0, 0.0, decimals=4, auto_unit=False, default_unit="V")
        self.add_row(form, "editor.offset", self.offset)
        self.description = QLineEdit()
        self.add_row(form, "editor.description", self.description)
        for widget in (self.frequency, self.amplitude, self.offset):
            widget.valueChanged.connect(self._on_output_changed)
        self.name.textChanged.connect(self._on_output_changed)
        self.description.textChanged.connect(self._on_output_changed)
        return card

    def _build_file(self) -> QWidget:
        card = self.card("editor.file")
        layout = QVBoxLayout(card)
        self.file_label = QLabel(objectName="dim")
        self.file_label.setWordWrap(True)
        layout.addWidget(self.file_label)
        row = QHBoxLayout()
        self.open_button = self.bind(QPushButton(), "editor.open")
        self.save_button = self.bind(QPushButton(), "editor.save")
        self.save_as_button = self.bind(QPushButton(), "editor.save_as")
        for button in (self.open_button, self.save_button, self.save_as_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.open_button.clicked.connect(self.open_file)
        self.save_button.clicked.connect(self.save)
        self.save_as_button.clicked.connect(self.save_as)
        return card

    def _build_instrument(self) -> QWidget:
        card = self.card("editor.instrument")
        layout = QVBoxLayout(card)
        self.store = self.bind(QCheckBox(), "editor.store")
        self.store.setChecked(True)
        self.output_now = self.bind(QCheckBox(), "editor.output_now")
        self.output_now.setChecked(True)
        layout.addWidget(self.store)
        layout.addWidget(self.output_now)
        self.offline_hint = QLabel(objectName="hint")
        self.offline_hint.setWordWrap(True)
        layout.addWidget(self.offline_hint)
        self.send_button = self.bind(QPushButton(), "editor.send")
        self.send_button.setProperty("primary", True)
        layout.addWidget(self.send_button)
        self.send_button.clicked.connect(self.send_to_instrument)
        self.store.toggled.connect(self._update_send_enabled)
        return card

    # ------------------------------------------------------------------ model <-> widgets
    def current_waveform(self) -> wf.ArbWaveform:
        return wf.ArbWaveform(
            name=self.name.text(), points=self.canvas.points(), frequency=self.frequency.value(),
            amplitude=self.amplitude.value(), offset=self.offset.value(), description=self.description.text(),
        )

    def set_waveform(self, wave: wf.ArbWaveform) -> None:
        for widget in (self.name, self.description):
            widget.blockSignals(True)
        for widget in (self.frequency, self.amplitude, self.offset):
            widget.blockSignals(True)
        self.name.setText(wave.name)
        self.description.setText(wave.description)
        self.frequency.setValue(wave.frequency)
        self.amplitude.setValue(wave.amplitude)
        self.offset.setValue(wave.offset)
        for widget in (self.name, self.description, self.frequency, self.amplitude, self.offset):
            widget.blockSignals(False)
        self.count.setValue(len(wave.points))
        self.canvas.set_points(wave.points)
        self._update_info()

    def _set_points(self, points) -> None:
        self.canvas.set_points(points)
        self._mark_dirty()
        self._update_info()

    # ------------------------------------------------------------------ generation / editing
    def _generate(self) -> None:
        self._set_points(wf.generate(
            self.kind.value(), self.count.value(), self.cycles.value(),
            self.gen_amplitude.value() / 100.0, self.gen_offset.value() / 100.0, self.duty.value()))

    def _transform(self, fn) -> None:
        self._set_points(fn(self.canvas.points()))

    def _update_duty_enabled(self, *_args) -> None:
        self.duty.setEnabled(self.kind.value() in wf.USES_DUTY)

    def _on_edited(self) -> None:
        self._mark_dirty()
        self._update_info()

    def _on_output_changed(self, *_args) -> None:
        self._mark_dirty()
        self._update_info()
        self._update_send_enabled()

    # ------------------------------------------------------------------ info / state
    def _update_info(self) -> None:
        points = self.canvas.points()
        self.canvas.set_scale(self.amplitude.value(), self.offset.value())
        period = 1.0 / self.frequency.value()
        seconds = wf.estimate_download_seconds(len(points))
        self.info.setText(tr(
            "editor.info", count=len(points), period=format_si(period, "s", 4),
            rate=format_si(len(points) * self.frequency.value(), "Sa/s", 4),
            seconds=f"{seconds:.0f}"))

    def _mark_dirty(self) -> None:
        self._dirty = True
        self._update_file_label()

    def _update_file_label(self) -> None:
        name = str(self._path) if self._path else tr("editor.unsaved_file")
        mark = " •" if self._dirty else ""
        self.file_label.setText(f"{name}{mark}")

    def retranslate(self) -> None:
        self._update_file_label()
        self._update_info()
        self.offline_hint.setText("" if self._connected else tr("editor.offline"))

    def _update_send_enabled(self) -> None:
        name = self.name.text()
        ok = wf.is_valid_name(name) or not self.store.isChecked()
        self.send_button.setEnabled(self._connected and ok)
        self.send_button.setToolTip("" if self._connected else tr("editor.offline"))

    def set_connected(self, connected: bool) -> None:
        super().set_connected(connected)
        self._connected = connected
        self.offline_hint.setText("" if connected else tr("editor.offline"))
        self._update_send_enabled()

    # ------------------------------------------------------------------ files
    _FILTER = "{} (*" + wf.FILE_SUFFIX + ");;CSV (*.csv)"

    def confirm_discard(self) -> bool:
        """True when it is fine to replace the current waveform (saved, or the user agrees)."""
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self, tr("editor.title"), tr("editor.confirm_discard"),
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        return answer == QMessageBox.StandardButton.Discard

    def open_file(self) -> None:
        if not self.confirm_discard():
            return
        filters = tr("editor.filter") + " (*" + wf.FILE_SUFFIX + " *.json *.csv)"
        path, _ = QFileDialog.getOpenFileName(self, tr("editor.open"), self._last_dir, filters)
        if path:
            self.load_path(path)

    def load_path(self, path: str | Path) -> bool:
        try:
            wave = wf.load_waveform(path)
        except wf.WaveformFileError as exc:
            QMessageBox.warning(self, tr("editor.open"), str(exc))
            return False
        self._path = Path(path)
        self._last_dir = str(self._path.parent)
        self.set_waveform(wave)
        self._dirty = False
        self._update_file_label()
        self.status_message.emit(tr("editor.loaded", name=self._path.name, count=len(wave.points)))
        return True

    def save(self) -> bool:
        if self._path is None or self._path.suffix.lower() == ".csv":
            return self.save_as()
        return self.save_path(self._path)

    def save_as(self) -> bool:
        suggested = str(Path(self._last_dir) / (self.name.text() or "waveform"))
        path, _ = QFileDialog.getSaveFileName(
            self, tr("editor.save_as"), suggested + wf.FILE_SUFFIX, self._FILTER.format(tr("editor.filter")))
        if not path:
            return False
        if not Path(path).suffix:
            path += wf.FILE_SUFFIX
        return self.save_path(Path(path))

    def save_path(self, path: Path) -> bool:
        try:
            wf.save_waveform(self.current_waveform(), path)
        except (wf.WaveformFileError, OSError) as exc:
            QMessageBox.warning(self, tr("editor.save"), str(exc))
            return False
        self._path = path
        self._last_dir = str(path.parent)
        self._dirty = False
        self._update_file_label()
        self.status_message.emit(tr("editor.saved", name=path.name))
        return True

    # ------------------------------------------------------------------ instrument
    def send_to_instrument(self) -> None:
        send_waveform(self, self.current_waveform(), self.store.isChecked(), self.output_now.isChecked())

    def import_waveform(self, wave: wf.ArbWaveform) -> bool:
        """Take a waveform built elsewhere (signal builder) as a new, unsaved document."""
        if not self.confirm_discard():
            return False
        self.set_waveform(wave)
        self._path = None
        self._mark_dirty()
        self._update_send_enabled()
        return True


def send_waveform(page: BasePage, wave: wf.ArbWaveform, store: bool, output: bool,
                  load: float | None = None) -> None:
    """Download ``wave``, optionally store it under its name and output it (shared by editor pages).

    ``load`` (50 or math.inf) is sent first when given, because it changes the voltage limits.
    Frequency, amplitude (in Vpp, whatever unit the Waveform page used last) and offset are then
    set in one APPL:USER command, so no intermediate state can break the offset/amplitude limits.
    """
    try:
        wave.validate(check_name=store)
        if store and wave.name.upper() in (*BUILTIN_ARBS, "VOLATILE"):
            raise wf.WaveformFileError(tr("editor.reserved_name", name=wave.name))
    except wf.WaveformFileError as exc:
        QMessageBox.warning(page, tr("editor.send"), str(exc))
        return

    def job(dev):
        dev.download_arb(wave.points)
        if store:
            dev.copy_arb(wave.name)
        if load is not None:
            dev.set_output_load(load)
        if output:
            dev.select_arb(wave.name if store else "VOLATILE")
            dev.set_voltage_unit(VoltageUnit.VPP)
            dev.apply(Shape.USER, wave.frequency, wave.amplitude, wave.offset)

    def done(_):
        page.status_message.emit(tr("editor.sent", name=wave.name if store else "VOLATILE"))
        page.refresh_requested.emit()

    page.status_message.emit(tr("editor.sending", seconds=f"{wf.estimate_download_seconds(len(wave.points)):.0f}"))
    page.run(job, done, tr("editor.send"))
