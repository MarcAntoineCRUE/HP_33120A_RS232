"""Offscreen smoke test: build the window, connect to the simulator, apply settings."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TypeVar

import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent, QLocale, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFormLayout, QLabel, QMessageBox, QWidget

from hp33120a.core import composer as cp
from hp33120a.core import waveform as wf
from hp33120a.core.controller import InstrumentController
from hp33120a.core.frontpanel import Key
from hp33120a.core.instrument import InstrumentState, Shape
from hp33120a.core.transport import SIM_RESOURCE, Backend, SerialSettings
from hp33120a.gui import theme, tour
from hp33120a.gui.builder_widgets import PropertiesPanel
from hp33120a.gui.main_window import MainWindow
from hp33120a.gui.pages import BuilderPage, EditorPage, FrontPanelPage, SystemPage, WaveformPage
from hp33120a.gui.pages.base import BasePage
from hp33120a.gui.settings import AppSettings
from hp33120a.gui.widgets import NumberSpinBox, UnitSpinBox
from hp33120a.gui.window_state import WindowState
from hp33120a.i18n import tr, translator

P = TypeVar("P", bound=BasePage)

DISCONNECTED = InstrumentController.STATE_DISCONNECTED
DISPLAY_DISCONNECTED = "DISCONNECTED"
PARAM_TO_LEVEL = "to_level"
OFFLINE_NAME = "OFFLINE"
MODEL_BURST = "Burst_ A_B"
DIRTY_MARK = "•"


class MemorySettings(AppSettings):
    """Settings kept in memory: nothing is written to the registry or to window.json."""

    def __init__(self) -> None:
        super().__init__()
        self._language = "en"
        self._theme = "dark"
        self._resource = ""
        self._backend = Backend.SIMULATION
        self._serial = SerialSettings()
        self._window_state: WindowState | None = None

    @property
    def language(self) -> str:
        return self._language

    @language.setter
    def language(self, code: str) -> None:
        self._language = code

    @property
    def theme(self) -> str:
        return self._theme

    @theme.setter
    def theme(self, name: str) -> None:
        self._theme = name

    @property
    def backend(self) -> Backend:
        return self._backend

    @backend.setter
    def backend(self, backend: Backend) -> None:
        self._backend = backend

    @property
    def resource(self) -> str:
        return self._resource

    @resource.setter
    def resource(self, resource: str) -> None:
        self._resource = resource

    @property
    def serial(self) -> SerialSettings:
        return self._serial

    @serial.setter
    def serial(self, settings: SerialSettings) -> None:
        self._serial = settings

    @property
    def window_state(self) -> WindowState | None:
        return self._window_state

    @window_state.setter
    def window_state(self, state: WindowState) -> None:
        self._window_state = state


def page(window: MainWindow, cls: type[P]) -> P:
    return next(p for p in window.pages if isinstance(p, cls))


def type_in(unit_spin_box: UnitSpinBox, value: float) -> None:
    """Like the user typing: UnitSpinBox.setValue() itself is silent."""
    spin = unit_spin_box.findChild(NumberSpinBox)
    assert spin is not None
    spin.setValue(value)


def wait_until(predicate: Callable[[], bool], timeout_ms: int = 5000) -> None:
    timer = QElapsedTimer()
    timer.start()
    while not predicate():
        QCoreApplication.processEvents()
        if timer.elapsed() > timeout_ms:
            raise TimeoutError
    QCoreApplication.processEvents()


def connect_simulator(controller: InstrumentController) -> None:
    controller.connect_device(Backend.SIMULATION, SIM_RESOURCE, SerialSettings())
    wait_until(lambda: controller.is_connected and not controller.is_busy)


def disconnect_simulator(controller: InstrumentController) -> None:
    controller.disconnect_device()
    wait_until(lambda: controller.state == DISCONNECTED)


def is_dirty(owner: EditorPage | BuilderPage) -> bool:
    """The page marks unsaved changes with a dot after the file name."""
    return owner.file_label.text().endswith(DIRTY_MARK)


def param_widgets(props: PropertiesPanel, name: str) -> tuple[NumberSpinBox, QLabel | None]:
    """The editor of a block parameter and the label showing its value in the other unit (if any)."""
    caption = tr(f"builder.param.{name}")
    form = props.form
    for row in range(form.rowCount()):
        label_item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
        field_item = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
        if label_item is None or field_item is None:
            continue
        label = label_item.widget()
        field = field_item.widget()
        if isinstance(label, QLabel) and label.text() == caption and isinstance(field, QWidget):
            editor = field if isinstance(field, NumberSpinBox) else field.findChild(NumberSpinBox)
            assert editor is not None
            return editor, field.findChild(QLabel)
    raise LookupError(name)


def spotlight(overlay: tour.TourOverlay) -> QRect:
    """The area the guided tour highlights."""
    return overlay.spot


def discard_dialog(*_args: object, **_kwargs: object) -> QMessageBox.StandardButton:
    return QMessageBox.StandardButton.Discard


def no_dialog(*_args: object, **_kwargs: object) -> None:
    """Stands in for a modal message box."""


@pytest.fixture(name="window", scope="module")
def make_window() -> Iterator[MainWindow]:
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication([])
    theme.apply_theme(app, "dark")
    controller = InstrumentController()
    win = MainWindow(controller, MemorySettings())
    win.show()
    yield win
    with pytest.MonkeyPatch.context() as patch:       # never block on an "unsaved changes" dialog, even after a failure
        patch.setattr(QMessageBox, "question", discard_dialog)
        win.close()


def test_connect_apply_and_translate(window: MainWindow) -> None:
    controller = window.controller
    connect_simulator(controller)
    assert page(window, SystemPage).idn_values["model"].text() == "33120A"

    wave = page(window, WaveformPage)
    wave.shape.set_value(Shape.SQUARE)
    wave.frequency.setValue(25e3)
    wave.amplitude.setValue(2.0)
    wave.apply_to_instrument()
    window.refresh_state()
    wait_until(lambda: not controller.is_busy)
    assert wave.shape.value() == Shape.SQUARE
    assert wave.frequency.value() == 25e3

    translator.set_language("fr")
    assert window.connection_bar.connect_button.text() == "Déconnecter"
    translator.set_language("en")
    assert window.connection_bar.connect_button.text() == "Disconnect"

    disconnect_simulator(controller)


def test_editor_offline_save_load_then_send(window: MainWindow, tmp_path: Path) -> None:
    editor = page(window, EditorPage)
    controller = window.controller
    assert not controller.is_connected
    assert not editor.send_button.isEnabled()          # offline: design and save only

    editor.kind.set_value("triangle")
    editor.count.setValue(128)
    editor.name.setText(OFFLINE_NAME)
    editor.frequency.setValue(2e3)
    editor.generate_button.click()
    assert len(editor.canvas.points()) == 128
    assert is_dirty(editor)

    path = tmp_path / "offline.hpwf"
    assert editor.save_path(path)
    assert not is_dirty(editor)

    editor.kind.set_value("noise")
    editor.generate_button.click()
    assert editor.load_path(path)
    assert editor.canvas.points() == pytest.approx(wf.generate("triangle", 128), abs=1e-6)
    assert editor.name.text() == OFFLINE_NAME
    assert editor.frequency.value() == 2e3

    connect_simulator(controller)
    assert editor.send_button.isEnabled()
    editor.send_to_instrument()
    wait_until(lambda: not controller.is_busy)
    names: list[str] = []
    controller.submit(lambda d: d.arb_user_catalog(), names.extend)
    wait_until(lambda: bool(names))
    assert OFFLINE_NAME in names
    disconnect_simulator(controller)


def test_signal_builder_compose_save_send(window: MainWindow, tmp_path: Path) -> None:
    builder = page(window, BuilderPage)
    controller = window.controller
    assert not controller.is_connected
    assert not builder.send_button.isEnabled()

    builder.clear()
    assert not builder.comp.segments
    assert builder.props.block is None
    ramp = builder.add_signal("ramp")                       # what a drop on the timeline does
    builder.timeline.signal_dropped.emit("hold", 0)         # a real drop signal: insert first
    assert [b.kind for b in builder.comp.segments] == ["hold", "ramp"]
    builder.timeline.effect_dropped.emit("invert", ramp.uid)
    effect = builder.comp.effects[0]
    assert effect.target == ramp.uid
    assert builder.props.block is effect
    assert builder.effects_list.count() == 1

    # edit a parameter in % through the generated property form, then undo it
    builder.level_unit.set_value(cp.UNIT_PERCENT)
    builder.level_unit.changed.emit(cp.UNIT_PERCENT)
    builder.select(ramp.uid)
    param_widgets(builder.props, PARAM_TO_LEVEL)[0].setValue(40)
    assert ramp.params[PARAM_TO_LEVEL] == 40
    builder.undo()
    assert builder.comp.segments[1].params[PARAM_TO_LEVEL] == 100
    builder.redo()
    assert builder.comp.segments[1].params[PARAM_TO_LEVEL] == 40

    # volts: output 0 V ... 5 V into High-Z, then a level typed as 3.3 V is +32 %
    ramp = builder.comp.segments[1]
    builder.load.set_value(cp.LOAD_HIGH_Z)
    builder.range_mode.set_value(cp.RANGE_LEVELS)
    builder.range_mode.changed.emit(cp.RANGE_LEVELS)
    type_in(builder.low, 0.0)
    type_in(builder.high, 5.0)
    assert builder.comp.amplitude == 5.0
    assert builder.comp.offset == 2.5
    assert builder.comp.load == cp.LOAD_HIGH_Z
    assert builder.amplitude.value() == 5.0
    assert builder.offset.value() == 2.5
    assert not builder.range_problems()
    builder.level_unit.set_value(cp.UNIT_VOLTS)
    builder.level_unit.changed.emit(cp.UNIT_VOLTS)
    builder.select(ramp.uid)
    editor_, other = param_widgets(builder.props, PARAM_TO_LEVEL)
    assert editor_.suffix() == " V"
    assert editor_.maximum() == pytest.approx(5.0)
    editor_.setValue(3.3)
    assert ramp.params[PARAM_TO_LEVEL] == pytest.approx(32.0)
    assert other is not None
    assert other.text() == "32 %"
    type_in(builder.high, -1.0)                             # high below low: refused
    assert builder.range_problems()
    assert builder.comp.amplitude == 5.0
    type_in(builder.high, 5.0)
    builder.load.set_value(cp.LOAD_50)                      # 0..5 V is exactly the 50 ohm limit
    assert not builder.range_problems()
    type_in(builder.high, 6.0)
    assert any("6 V" in t for t in builder.range_problems())
    type_in(builder.high, 5.0)

    builder.count.setValue(200)
    wait_until(lambda: len(builder.canvas.points()) == 200)
    assert builder.canvas.points() == builder.comp.render()

    path = tmp_path / "built.hpsig"
    builder.name.setText("BUILT")
    assert builder.save_path(path)
    assert not is_dirty(builder)
    builder.load_preset()
    assert builder.load_path(path)
    assert builder.comp.render() == pytest.approx(cp.load_composition(path).render())
    assert builder.export_path(tmp_path / "built.csv")

    # hand-off to the editor
    builder.open_in_editor.emit(builder.comp.to_waveform())
    editor = page(window, EditorPage)
    assert window.stack.currentWidget() is editor
    assert editor.name.text() == "BUILT"
    assert editor.canvas.points() == pytest.approx(builder.comp.render())
    assert editor.save_path(tmp_path / "handoff.hpwf")      # leave the editor clean

    translator.set_language("fr")
    assert builder.catalog.tabs.tabText(0) == "Signaux"
    translator.set_language("en")

    connect_simulator(controller)
    assert builder.send_button.isEnabled()
    builder.send_to_instrument()
    wait_until(lambda: not controller.is_busy)
    names: list[str] = []
    controller.submit(lambda d: d.arb_user_catalog(), names.extend)
    wait_until(lambda: bool(names))
    assert "BUILT" in names
    state: list[InstrumentState] = []
    controller.submit(lambda d: d.read_state(), state.append)
    wait_until(lambda: bool(state))
    assert state[0].amplitude == 5.0
    assert state[0].offset == 2.5
    assert state[0].output_load == 50.0
    assert builder.save_path(tmp_path / "sent.hpsig")       # leave the builder clean
    disconnect_simulator(controller)


def test_builder_model_library(window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(QMessageBox, "warning", no_dialog)   # no modal dialog in tests

    builder = page(window, BuilderPage)
    builder.models_dir = tmp_path / "models"
    builder.refresh_models()
    assert not builder.model_load_button.isEnabled()
    assert not builder.model_combo.isEnabled()                # no model selected

    builder.load_preset()
    first = builder.comp.render()
    assert builder.save_model_as("Burst: A/B")
    assert cp.list_models(builder.models_dir) == [MODEL_BURST]
    assert builder.model_combo.currentText() == MODEL_BURST

    builder.clear()
    builder.add_signal("ramp")
    assert builder.save_model_as("Ramp")
    assert [builder.model_combo.itemText(i) for i in range(builder.model_combo.count())] == [MODEL_BURST, "Ramp"]
    assert not builder.save_model_as("Ramp", overwrite=False)      # refuses to replace silently
    assert not builder.save_model_as("  ..  ")                     # unusable name

    assert builder.load_model(MODEL_BURST)
    assert builder.comp.render() == pytest.approx(first)
    builder.undo()                                                  # a loaded model is one undo step
    assert [b.kind for b in builder.comp.segments] == ["ramp"]

    builder.model_combo.setCurrentText("Ramp")
    assert builder.delete_model(confirm=False)
    assert cp.list_models(builder.models_dir) == [MODEL_BURST]


def test_decimal_comma_and_point_both_work() -> None:
    for language in (QLocale.Language.French, QLocale.Language.English):
        for typed in ("2.5", "2,5"):
            box = NumberSpinBox()
            box.setLocale(QLocale(language))
            box.setDecimals(3)
            box.setRange(-10, 10)
            box.lineEdit().selectAll()
            QTest.keyClicks(box, typed)
            box.interpretText()
            assert box.value() == 2.5, (language, typed)
        box.lineEdit().selectAll()                                      # numeric keypad decimal key
        QTest.keyClick(box, Qt.Key.Key_1)
        QTest.keyClick(box, Qt.Key.Key_Period, Qt.KeyboardModifier.KeypadModifier)
        QTest.keyClick(box, Qt.Key.Key_5)
        box.interpretText()
        assert box.value() == 1.5, language


def test_front_panel_page_operates_the_instrument(window: MainWindow) -> None:
    """Keys pressed on the painted faceplate reach the instrument, and the other pages catch up."""
    controller = window.controller
    fp = page(window, FrontPanelPage)
    assert fp.face.display().text == DISPLAY_DISCONNECTED

    connect_simulator(controller)
    assert fp.face.display().text == "1.000,000,0 KHz"
    assert "Rmt" in fp.face.display().annunciators

    window.nav.setCurrentRow(window.pages.index(fp))
    fp.face.key_pressed.emit(Key.SQUARE.value, False)                      # Square
    for key in (Key.FREQ, Key.ENTER_NUMBER, Key.SQUARE, Key.RECALL, Key.RECALL, Key.DOWN):   # Freq 2 0 0 kHz
        fp.face.key_pressed.emit(key.value, False)
    wait_until(lambda: not controller.is_busy)
    assert fp.face.display().text == "200.000,00 KHz"
    fp.face.knob_turned.emit(1)
    fp.face.typed.emit("escape")
    wait_until(lambda: not controller.is_busy)

    wave = page(window, WaveformPage)
    window.nav.setCurrentRow(window.pages.index(wave))   # leaving the panel re-reads the instrument
    wait_until(lambda: not controller.is_busy)
    assert wave.shape.value() == Shape.SQUARE
    assert wave.frequency.value() > 200e3 - 1

    fp.face.grab()                                                          # painting must not raise
    disconnect_simulator(controller)
    assert fp.face.display().text == DISPLAY_DISCONNECTED


def test_guided_tour_walks_every_step(window: MainWindow) -> None:
    """Help > Guided tour: each step shows its page, spotlights a visible area and keeps the card on screen."""
    assert window.tour_action.text() == "Guided tour"
    window.nav.setCurrentRow(window.pages.index(page(window, WaveformPage)))
    overlay = tour.start_tour(window)
    assert overlay.geometry() == window.rect()

    total = len(tour.STEPS)
    for index, step in enumerate(tour.STEPS):
        assert overlay.counter.text() == tr("tour.counter", current=index + 1, total=total)
        if step.page is not None:
            assert window.stack.currentWidget() is page(window, step.page), step.key
        spot = spotlight(overlay)
        if step.target is not None:
            assert not spot.isEmpty(), step.key
            assert window.rect().contains(spot), step.key
        card = overlay.card.geometry()
        assert overlay.rect().contains(card), step.key
        if not spot.isEmpty() and spot.width() * spot.height() < window.width() * window.height() / 3:
            hidden = card.intersected(spot)                           # a small target is (almost) never covered
            assert hidden.width() * hidden.height() <= card.width() * card.height() * 0.15, step.key
        assert overlay.title.text()
        assert overlay.text.text()
        overlay.grab()                                                # painting must not raise
        if index < total - 1:
            QTest.keyClick(overlay, Qt.Key.Key_Right)

    translator.set_language("fr")
    assert overlay.next_button.text() == "Terminer"
    assert overlay.title.text() == "Vous êtes prêt"
    translator.set_language("en")

    QTest.keyClick(overlay, Qt.Key.Key_Left)                           # back one step, then leave with Esc
    assert overlay.counter.text() == tr("tour.counter", current=total - 1, total=total)
    QTest.keyClick(overlay, Qt.Key.Key_Escape)
    assert not overlay.isVisible()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not window.findChildren(tour.TourOverlay)
    assert window.stack.currentWidget() is page(window, WaveformPage)  # the page shown before the tour is back
