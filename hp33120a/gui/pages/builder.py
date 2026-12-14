"""Signal builder: compose a waveform by dragging configurable blocks, no code needed.

Signal blocks from the catalog go on the timeline (one after another over the period),
effect blocks go on a block or on the effect chain (whole signal). Every block has its own
settings. The result is previewed live, saved as a ``.hpsig`` project, exported as points,
opened in the waveform editor or sent to the instrument. Works with no instrument connected.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRegularExpression, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QRegularExpressionValidator, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ...core import composer as cp
from ...core import waveform as wf
from ...core.instrument import Limits, Shape
from ...i18n import tr
from ..builder_widgets import CatalogPanel, EffectsList, PropertiesPanel, TimelineWidget
from ..widgets import FREQ_UNITS, VOLT_UNITS, TrCombo, UnitSpinBox, WaveformCanvas, format_si
from .base import BasePage
from .editor import send_waveform

UNDO_LIMIT = 100


class BuilderPage(BasePage):
    title_key = "builder.title"
    subtitle_key = "builder.subtitle"
    nav_key = "nav.builder"
    icon = "⧉"
    requires_connection = False     # offline by design

    open_in_editor = Signal(object)   # ArbWaveform

    def __init__(self, controller, parent: QWidget | None = None):
        super().__init__(controller, parent)
        self.comp = cp.PRESETS["burst"]()
        self._selected: int | None = None
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._undo_key: str | None = None
        self._path: Path | None = None
        self._dirty = False
        self._connected = False
        self._last_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        self._render_timer = QTimer(self, singleShot=True, interval=30)
        self._render_timer.timeout.connect(self._render)

        self.content_layout.addLayout(self._build_toolbar())
        self.canvas = WaveformCanvas()
        self.canvas.set_editable(False)
        self.canvas.setMinimumHeight(200)
        self.content_layout.addWidget(self.canvas)
        self.info = QLabel(objectName="dim")
        self.info.setWordWrap(True)
        self.content_layout.addWidget(self.info)

        workspace = QHBoxLayout()
        workspace.setSpacing(16)
        workspace.addWidget(self._build_catalog())
        middle = QVBoxLayout()
        middle.setSpacing(0)
        middle.addWidget(self._build_timeline())
        middle.addWidget(self._build_effects(), 1)
        workspace.addLayout(middle, 1)
        workspace.addWidget(self._build_properties())
        self.content_layout.addLayout(workspace)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        bottom.addWidget(self._build_output(), 1)
        side = QVBoxLayout()
        side.setSpacing(0)
        side.addWidget(self._build_file())
        side.addWidget(self._build_instrument())
        bottom.addLayout(side, 1)
        self.content_layout.addLayout(bottom)
        self.content_layout.addStretch(1)

        for sequence, slot in ((QKeySequence.StandardKey.Undo, self.undo), (QKeySequence.StandardKey.Redo, self.redo)):
            shortcut = QShortcut(sequence, self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

        self._set_composition(self.comp)
        self._retranslate_all()
        self._update_send_enabled()

    # ------------------------------------------------------------------ construction
    def _build_toolbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.preset = TrCombo([(key, f"builder.preset.{key}") for key in cp.PRESETS])
        self.preset.setSizeAdjustPolicy(TrCombo.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.preset.setMinimumContentsLength(16)
        self.load_preset_button = self.bind(QPushButton(), "builder.load_example")
        row.addWidget(self.label("builder.example"))
        row.addWidget(self.preset)
        row.addWidget(self.load_preset_button)
        row.addSpacing(18)
        row.addWidget(self.label("builder.points"))
        self.count = QSpinBox()
        self.count.setRange(*Limits.ARB_POINTS)
        self.count.setSingleStep(100)
        self.count.setKeyboardTracking(False)
        row.addWidget(self.count)
        row.addStretch(1)
        self.undo_button = self.bind(QPushButton(), "builder.undo")
        self.redo_button = self.bind(QPushButton(), "builder.redo")
        self.clear_button = self.bind(QPushButton(), "builder.clear")
        for button in (self.undo_button, self.redo_button, self.clear_button):
            row.addWidget(button)
        self.load_preset_button.clicked.connect(self.load_preset)
        self.count.valueChanged.connect(self._on_count)
        self.undo_button.clicked.connect(self.undo)
        self.redo_button.clicked.connect(self.redo)
        self.clear_button.clicked.connect(self.clear)
        return row

    def _build_catalog(self) -> QWidget:
        card = self.card("builder.catalog")
        card.setFixedWidth(240)
        layout = QVBoxLayout(card)
        self.catalog = CatalogPanel()
        layout.addWidget(self.catalog, 1)
        hint = self.bind(QLabel(objectName="hint"), "builder.catalog_hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.catalog.activated_kind.connect(self._on_catalog_activated)
        return card

    def _build_timeline(self) -> QWidget:
        card = self.card("builder.timeline")
        layout = QVBoxLayout(card)
        self.timeline = TimelineWidget()
        layout.addWidget(self.timeline)
        hint = self.bind(QLabel(objectName="hint"), "builder.timeline_hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        t = self.timeline
        t.selected.connect(self.select)
        t.signal_dropped.connect(self._on_signal_dropped)
        t.effect_dropped.connect(self._on_effect_dropped_on_block)
        t.segment_moved.connect(self._on_moved)
        t.action_requested.connect(self.do_action)
        t.about_to_change.connect(lambda: self._checkpoint())
        t.changed.connect(lambda: self._changed(structure=False))
        return card

    def _build_effects(self) -> QWidget:
        card = self.card("builder.effects")
        layout = QVBoxLayout(card)
        self.effects_list = EffectsList()
        layout.addWidget(self.effects_list, 1)
        hint = self.bind(QLabel(objectName="hint"), "builder.effects_hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        e = self.effects_list
        e.selected.connect(self.select)
        e.effect_dropped.connect(self._on_effect_dropped_in_chain)
        e.effect_moved.connect(self._on_moved)
        e.action_requested.connect(self.do_action)
        return card

    def _build_properties(self) -> QWidget:
        card = self.card("builder.properties")
        card.setFixedWidth(310)
        layout = QVBoxLayout(card)
        self.props = PropertiesPanel()
        layout.addWidget(self.props)
        self.props.param_changed.connect(self._on_param)
        self.props.target_changed.connect(self._on_target)
        self.props.action_requested.connect(self.do_action)
        return card

    def _build_output(self) -> QWidget:
        card = self.card("editor.output")
        form = self.form(card)
        self.name = QLineEdit()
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
        grid = QGridLayout()
        self.open_button = self.bind(QPushButton(), "editor.open")
        self.save_button = self.bind(QPushButton(), "editor.save")
        self.save_as_button = self.bind(QPushButton(), "editor.save_as")
        self.export_button = self.bind(QPushButton(), "builder.export")
        self.to_editor_button = self.bind(QPushButton(), "builder.to_editor")
        grid.addWidget(self.open_button, 0, 0)
        grid.addWidget(self.save_button, 0, 1)
        grid.addWidget(self.save_as_button, 0, 2)
        grid.addWidget(self.export_button, 1, 0, 1, 2)
        grid.addWidget(self.to_editor_button, 1, 2)
        layout.addLayout(grid)
        layout.addStretch(1)
        self.open_button.clicked.connect(self.open_file)
        self.save_button.clicked.connect(self.save)
        self.save_as_button.clicked.connect(self.save_as)
        self.export_button.clicked.connect(self.export_points)
        self.to_editor_button.clicked.connect(lambda: self.open_in_editor.emit(self.comp.to_waveform()))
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

    # ------------------------------------------------------------------ composition <-> widgets
    def _set_composition(self, comp: cp.Composition, selected: int | None = None) -> None:
        self.comp = comp
        self.timeline.set_composition(comp)
        self.effects_list.set_composition(comp)
        widgets = (self.name, self.description, self.frequency, self.amplitude, self.offset, self.count)
        for widget in widgets:
            widget.blockSignals(True)
        self.name.setText(comp.name)
        self.description.setText(comp.description)
        self.frequency.setValue(comp.frequency)
        self.amplitude.setValue(comp.amplitude)
        self.offset.setValue(comp.offset)
        self.count.setValue(comp.points)
        for widget in widgets:
            widget.blockSignals(False)
        self.select(selected)
        self._render()

    def select(self, uid: int | None) -> None:
        block = self.comp.find(uid)
        self._selected = block.uid if block else None
        is_signal = block is not None and block.category == cp.SIGNAL
        self.timeline.set_selected(self._selected if is_signal else None)
        self.effects_list.set_selected(None if is_signal else self._selected)
        self.props.show_block(self.comp, block)
        self._update_highlight()
        self._update_block_info()

    def _changed(self, structure: bool = True) -> None:
        """Something in the composition changed: refresh the views and re-render soon."""
        self._mark_dirty()
        self.timeline.update()
        self.effects_list.refresh()
        if structure:
            self.select(self._selected)
        else:
            self.props.refresh_values()
        self._render_timer.start()

    # ------------------------------------------------------------------ undo / redo
    def _checkpoint(self, key: str | None = None) -> None:
        """Remember the state before a change. Repeated edits with the same ``key`` share one step."""
        if key is not None and key == self._undo_key:
            return
        self._undo.append(self.comp.to_dict())
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()
        self._undo_key = key
        self._update_undo_buttons()

    def _position_of(self, uid: int | None) -> tuple[str, int] | None:
        block = self.comp.find(uid)
        if block is None:
            return None
        if block.category == cp.SIGNAL:
            return cp.SIGNAL, self.comp.segment_index(uid)
        return cp.EFFECT, self.comp.effects.index(block)

    def _restore(self, data: dict, position: tuple[str, int] | None) -> None:
        comp = cp.Composition.from_dict(data)
        selected = None
        if position is not None:
            items = comp.segments if position[0] == cp.SIGNAL else comp.effects
            if position[1] < len(items):
                selected = items[position[1]].uid
        self._set_composition(comp, selected)
        self._undo_key = None
        self._mark_dirty()
        self._update_undo_buttons()

    def undo(self) -> None:
        if self._undo:
            self._redo.append(self.comp.to_dict())
            self._restore(self._undo.pop(), self._position_of(self._selected))

    def redo(self) -> None:
        if self._redo:
            self._undo.append(self.comp.to_dict())
            self._restore(self._redo.pop(), self._position_of(self._selected))

    def _update_undo_buttons(self) -> None:
        self.undo_button.setEnabled(bool(self._undo))
        self.redo_button.setEnabled(bool(self._redo))

    # ------------------------------------------------------------------ edits
    def add_signal(self, kind: str, index: int | None = None) -> cp.Block:
        self._checkpoint()
        block = self.comp.add_segment(kind, index)
        self._selected = block.uid
        self._changed()
        return block

    def add_effect(self, kind: str, target: int | None = None, index: int | None = None) -> cp.Block:
        self._checkpoint()
        block = self.comp.add_effect(kind, target, index)
        self._selected = block.uid
        self._changed()
        return block

    def _on_signal_dropped(self, kind: str, index: int) -> None:
        self.add_signal(kind, index)

    def _on_effect_dropped_on_block(self, kind: str, target) -> None:
        self.add_effect(kind, target)

    def _on_effect_dropped_in_chain(self, kind: str, index: int) -> None:
        self.add_effect(kind, None, index)

    def _on_catalog_activated(self, kind: str) -> None:
        """Double-click: append a signal block, or apply an effect to the selected block."""
        if cp.ELEMENTS[kind].category == cp.SIGNAL:
            self.add_signal(kind)
            return
        selected = self.comp.find(self._selected)
        self.add_effect(kind, selected.uid if selected and selected.category == cp.SIGNAL else None)

    def _on_moved(self, uid: int, index: int) -> None:
        self._checkpoint()
        self.comp.move(uid, index)
        self._selected = uid
        self._changed()

    def _on_param(self, uid: int, name: str, value) -> None:
        block = self.comp.find(uid)
        if block is None:
            return
        self._checkpoint(f"{uid}.{name}")
        block.set_param(name, value)
        self._changed(structure=False)
        self._update_highlight()

    def _on_target(self, uid: int, target) -> None:
        block = self.comp.find(uid)
        if block is None or block.target == target:
            return
        self._checkpoint()
        block.target = target
        self._changed(structure=False)
        self._update_highlight()

    def do_action(self, action: str, uid: int) -> None:
        block = self.comp.find(uid)
        if block is None:
            return
        self._checkpoint()
        if action == "delete":
            self.comp.remove(uid)
            self._selected = None
        elif action == "duplicate":
            copy_ = self.comp.duplicate(uid)
            self._selected = copy_.uid if copy_ else uid
        elif action in ("left", "up"):
            position = self._position_of(uid)[1]
            self.comp.move(uid, max(position - 1, 0))
        elif action in ("right", "down"):
            position = self._position_of(uid)[1]
            self.comp.move(uid, position + 2)
        self._changed()

    def clear(self) -> None:
        if not self.comp.segments and not self.comp.effects:
            return
        self._checkpoint()
        self.comp.clear()
        self._selected = None
        self._changed()

    def load_preset(self) -> None:
        self._checkpoint()
        preset = cp.PRESETS[self.preset.value()]()
        self._set_composition(preset)
        self._mark_dirty()
        self.status_message.emit(tr("builder.example_loaded", name=self.preset.currentText()))

    def _on_count(self, value: int) -> None:
        self._checkpoint("points")
        self.comp.points = value
        self._changed(structure=False)

    def _on_output_changed(self, *_args) -> None:
        self.comp.name = self.name.text()
        self.comp.description = self.description.text()
        self.comp.frequency = self.frequency.value()
        self.comp.amplitude = self.amplitude.value()
        self.comp.offset = self.offset.value()
        self._mark_dirty()
        self._update_send_enabled()
        self._render_timer.start()

    # ------------------------------------------------------------------ preview
    def _render(self) -> None:
        raw = self.comp.render_raw()
        clipped = cp.Composition.count_clipped(raw)
        self.canvas.set_points([wf.clamp(v) for v in raw])
        self.canvas.set_scale(self.comp.amplitude, self.comp.offset)
        self.canvas.set_markers([end for _start, end in self.comp.fractions()[:-1]] if self.comp.segments else [])
        self._update_highlight()
        frequency = self.comp.frequency
        text = tr("builder.info", count=self.comp.points, period=format_si(1.0 / frequency, "s", 4),
                  rate=format_si(self.comp.points * frequency, "Sa/s", 4),
                  seconds=f"{wf.estimate_download_seconds(self.comp.points):.0f}",
                  blocks=len(self.comp.segments), effects=len(self.comp.effects))
        if clipped:
            text += "   ·   ⚠ " + tr("builder.clipped", count=clipped)
        self.info.setText(text)
        self._update_block_info()

    def _update_highlight(self) -> None:
        block = self.comp.find(self._selected)
        if block is None:
            self.canvas.set_highlight(None)
        elif block.category == cp.SIGNAL:
            self.canvas.set_highlight(self.comp.fractions()[self.comp.segment_index(block.uid)])
        else:
            a, b = self.comp.region(block)
            self.canvas.set_highlight((a / self.comp.points, b / self.comp.points))

    def _update_block_info(self) -> None:
        block = self.comp.find(self._selected)
        if block is None:
            return
        period = 1.0 / self.comp.frequency
        if block.category == cp.SIGNAL:
            start, end = self.comp.fractions()[self.comp.segment_index(block.uid)]
            a, b = self.comp.spans()[block.uid]
            self.props.set_info(tr("builder.block_info", share=f"{100 * (end - start):.3g}",
                                   time=format_si((end - start) * period, "s", 4), count=b - a))
        else:
            a, b = self.comp.region(block)
            self.props.set_info(tr("builder.effect_info", count=b - a,
                                   time=format_si((b - a) / self.comp.points * period, "s", 4)))

    # ------------------------------------------------------------------ state / texts
    def _mark_dirty(self) -> None:
        self._dirty = True
        self._update_file_label()

    def _update_file_label(self) -> None:
        name = str(self._path) if self._path else tr("editor.unsaved_file")
        self.file_label.setText(f"{name}{' •' if self._dirty else ''}")

    def retranslate(self) -> None:
        self.catalog.retranslate()
        self.effects_list.refresh()
        self.timeline.update()
        self.select(self._selected)
        self._update_file_label()
        self._update_undo_buttons()
        self._render()
        self.offline_hint.setText("" if self._connected else tr("editor.offline"))

    def _update_send_enabled(self) -> None:
        ok = wf.is_valid_name(self.name.text()) or not self.store.isChecked()
        self.send_button.setEnabled(self._connected and ok)
        self.send_button.setToolTip("" if self._connected else tr("editor.offline"))

    def set_connected(self, connected: bool) -> None:
        super().set_connected(connected)
        self._connected = connected
        self.offline_hint.setText("" if connected else tr("editor.offline"))
        self._update_send_enabled()

    # ------------------------------------------------------------------ files
    def confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self, tr("builder.title"), tr("builder.confirm_discard"),
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        return answer == QMessageBox.StandardButton.Discard

    def _filter(self) -> str:
        return f"{tr('builder.file_filter')} (*{cp.FILE_SUFFIX})"

    def open_file(self) -> None:
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("editor.open"), self._last_dir, self._filter())
        if path:
            self.load_path(path)

    def load_path(self, path: str | Path) -> bool:
        try:
            comp = cp.load_composition(path)
        except cp.SignalFileError as exc:
            QMessageBox.warning(self, tr("editor.open"), str(exc))
            return False
        self._path = Path(path)
        self._last_dir = str(self._path.parent)
        self._undo.clear()
        self._redo.clear()
        self._undo_key = None
        self._set_composition(comp)
        self._dirty = False
        self._update_file_label()
        self._update_undo_buttons()
        self._update_send_enabled()
        self.status_message.emit(tr("builder.loaded", name=self._path.name))
        return True

    def save(self) -> bool:
        return self.save_as() if self._path is None else self.save_path(self._path)

    def save_as(self) -> bool:
        suggested = str(Path(self._last_dir) / ((self.comp.name or "signal") + cp.FILE_SUFFIX))
        path, _ = QFileDialog.getSaveFileName(self, tr("editor.save_as"), suggested, self._filter())
        if not path:
            return False
        if not Path(path).suffix:
            path += cp.FILE_SUFFIX
        return self.save_path(Path(path))

    def save_path(self, path: Path) -> bool:
        try:
            cp.save_composition(self.comp, path)
        except OSError as exc:
            QMessageBox.warning(self, tr("editor.save"), str(exc))
            return False
        self._path = path
        self._last_dir = str(path.parent)
        self._dirty = False
        self._update_file_label()
        self.status_message.emit(tr("editor.saved", name=path.name))
        return True

    def export_points(self) -> None:
        """Save the rendered points as a waveform file (.hpwf) or a CSV, for the editor or other tools."""
        suggested = str(Path(self._last_dir) / ((self.comp.name or "signal") + wf.FILE_SUFFIX))
        filters = f"{tr('editor.filter')} (*{wf.FILE_SUFFIX});;CSV (*.csv)"
        path, _ = QFileDialog.getSaveFileName(self, tr("builder.export"), suggested, filters)
        if not path:
            return
        if not Path(path).suffix:
            path += wf.FILE_SUFFIX
        self.export_path(Path(path))

    def export_path(self, path: Path) -> bool:
        try:
            wf.save_waveform(self.comp.to_waveform(), path)
        except (wf.WaveformFileError, OSError) as exc:
            QMessageBox.warning(self, tr("builder.export"), str(exc))
            return False
        self._last_dir = str(path.parent)
        self.status_message.emit(tr("builder.exported", name=path.name))
        return True

    # ------------------------------------------------------------------ instrument
    def send_to_instrument(self) -> None:
        send_waveform(self, self.comp.to_waveform(), self.store.isChecked(), self.output_now.isChecked())
