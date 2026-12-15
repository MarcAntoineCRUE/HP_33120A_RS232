"""Offscreen smoke test: build the window, connect to the simulator, apply settings."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer
from PySide6.QtWidgets import QApplication

from hp33120a.core.controller import InstrumentController
from hp33120a.core.instrument import Shape
from hp33120a.core.transport import SIM_RESOURCE, Backend, SerialSettings
from hp33120a.gui import theme
from hp33120a.gui.main_window import MainWindow
from hp33120a.gui.pages import SystemPage, WaveformPage
from hp33120a.i18n import translator


class MemorySettings:
    language, theme, resource = "en", "dark", ""
    backend = Backend.SIMULATION
    serial = SerialSettings()
    geometry = None


def page(window, cls):
    return next(p for p in window.pages if isinstance(p, cls))


def type_in(unit_spin_box, value):
    """Like the user typing: UnitSpinBox.setValue() itself is silent."""
    unit_spin_box._spin.setValue(value)


def wait_until(predicate, timeout_ms=5000):
    timer = QElapsedTimer()
    timer.start()
    while not predicate():
        QCoreApplication.processEvents()
        if timer.elapsed() > timeout_ms:
            raise TimeoutError
    QCoreApplication.processEvents()


@pytest.fixture(scope="module")
def window():
    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app, "dark")
    controller = InstrumentController()
    win = MainWindow(controller, MemorySettings())
    win.show()
    yield win
    for p in win.pages:            # never block on an "unsaved changes" dialog, even after a failure
        if hasattr(p, "_dirty"):
            p._dirty = False
    win.close()


def test_connect_apply_and_translate(window):
    controller = window.controller
    controller.connect_device(Backend.SIMULATION, SIM_RESOURCE, SerialSettings())
    wait_until(lambda: controller.is_connected and not controller.is_busy)
    assert page(window, SystemPage).idn_values["model"].text() == "33120A"

    wave = page(window, WaveformPage)
    wave.shape.set_value(Shape.SQUARE)
    wave.frequency.setValue(25e3)
    wave.amplitude.setValue(2.0)
    wave.apply_to_instrument()
    window.refresh_state()
    wait_until(lambda: not controller.is_busy)
    assert wave.shape.value() == Shape.SQUARE and wave.frequency.value() == 25e3

    translator.set_language("fr")
    assert window.connection_bar.connect_button.text() == "Déconnecter"
    translator.set_language("en")
    assert window.connection_bar.connect_button.text() == "Disconnect"

    controller.disconnect_device()
    wait_until(lambda: controller.state == "disconnected")


def test_editor_offline_save_load_then_send(window, tmp_path):
    from hp33120a.core import waveform as wf
    from hp33120a.gui.pages import EditorPage

    editor = page(window, EditorPage)
    controller = window.controller
    assert not controller.is_connected
    assert not editor.send_button.isEnabled()          # offline: design and save only

    editor.kind.set_value("triangle")
    editor.count.setValue(128)
    editor.name.setText("OFFLINE")
    editor.frequency.setValue(2e3)
    editor._generate()
    assert len(editor.canvas.points()) == 128 and editor._dirty

    path = tmp_path / "offline.hpwf"
    assert editor.save_path(path) and not editor._dirty

    editor.kind.set_value("noise")
    editor._generate()
    assert editor.load_path(path)
    assert editor.canvas.points() == pytest.approx(wf.generate("triangle", 128), abs=1e-6)
    assert editor.name.text() == "OFFLINE" and editor.frequency.value() == 2e3

    controller.connect_device(Backend.SIMULATION, SIM_RESOURCE, SerialSettings())
    wait_until(lambda: controller.is_connected and not controller.is_busy)
    assert editor.send_button.isEnabled()
    editor.send_to_instrument()
    wait_until(lambda: not controller.is_busy)
    names = []
    controller.submit(lambda d: d.arb_user_catalog(), names.extend)
    wait_until(lambda: bool(names))
    assert "OFFLINE" in names
    controller.disconnect_device()
    wait_until(lambda: controller.state == "disconnected")


def test_signal_builder_compose_save_send(window, tmp_path):
    from hp33120a.core import composer as cp
    from hp33120a.gui.pages import BuilderPage, EditorPage

    builder = page(window, BuilderPage)
    controller = window.controller
    assert not controller.is_connected and not builder.send_button.isEnabled()

    builder.clear()
    assert not builder.comp.segments and builder.props.block is None
    ramp = builder.add_signal("ramp")                       # what a drop on the timeline does
    builder.timeline.signal_dropped.emit("hold", 0)         # a real drop signal: insert first
    assert [b.kind for b in builder.comp.segments] == ["hold", "ramp"]
    builder.timeline.effect_dropped.emit("invert", ramp.uid)
    effect = builder.comp.effects[0]
    assert effect.target == ramp.uid and builder.props.block is effect
    assert builder.effects_list.count() == 1

    # edit a parameter in % through the generated property form, then undo it
    builder.level_unit.set_value(cp.UNIT_PERCENT)
    builder._on_level_unit(cp.UNIT_PERCENT)
    builder.select(ramp.uid)
    builder.props._editors["to_level"].setValue(40)
    assert ramp.params["to_level"] == 40
    builder.undo()
    assert builder.comp.segments[1].params["to_level"] == 100
    builder.redo()
    assert builder.comp.segments[1].params["to_level"] == 40

    # volts: output 0 V ... 5 V into High-Z, then a level typed as 3.3 V is +32 %
    ramp = builder.comp.segments[1]
    builder.load.set_value(cp.LOAD_HIGH_Z)
    builder.range_mode.set_value(cp.RANGE_LEVELS)
    builder._on_range_mode(cp.RANGE_LEVELS)
    type_in(builder.low, 0.0)
    type_in(builder.high, 5.0)
    assert (builder.comp.amplitude, builder.comp.offset, builder.comp.load) == (5.0, 2.5, cp.LOAD_HIGH_Z)
    assert builder.amplitude.value() == 5.0 and builder.offset.value() == 2.5
    assert not builder.range_problems()
    builder.level_unit.set_value(cp.UNIT_VOLTS)
    builder._on_level_unit(cp.UNIT_VOLTS)
    builder.select(ramp.uid)
    editor_ = builder.props._editors["to_level"]
    assert editor_.suffix() == " V" and editor_.maximum() == pytest.approx(5.0)
    editor_.setValue(3.3)
    assert ramp.params["to_level"] == pytest.approx(32.0)
    assert builder.props._others["to_level"].text() == "32 %"
    type_in(builder.high, -1.0)                             # high below low: refused
    assert builder.range_problems() and builder.comp.amplitude == 5.0
    type_in(builder.high, 5.0)
    builder.load.set_value(cp.LOAD_50)                      # 0..5 V is exactly the 50 ohm limit
    assert not builder.range_problems()
    type_in(builder.high, 6.0)
    assert any("6 V" in t for t in builder.range_problems())
    type_in(builder.high, 5.0)

    builder.count.setValue(200)
    builder._render()
    assert len(builder.canvas.points()) == 200
    assert builder.canvas.points() == builder.comp.render()

    path = tmp_path / "built.hpsig"
    builder.name.setText("BUILT")
    assert builder.save_path(path) and not builder._dirty
    builder.load_preset()
    assert builder.load_path(path)
    assert builder.comp.render() == pytest.approx(cp.load_composition(path).render())
    assert builder.export_path(tmp_path / "built.csv")

    # hand-off to the editor
    builder.open_in_editor.emit(builder.comp.to_waveform())
    editor = page(window, EditorPage)
    assert window.stack.currentWidget() is editor and editor.name.text() == "BUILT"
    assert editor.canvas.points() == pytest.approx(builder.comp.render())
    editor._dirty = False

    translator.set_language("fr")
    assert builder.catalog.tabs.tabText(0) == "Signaux"
    translator.set_language("en")

    controller.connect_device(Backend.SIMULATION, SIM_RESOURCE, SerialSettings())
    wait_until(lambda: controller.is_connected and not controller.is_busy)
    assert builder.send_button.isEnabled()
    builder.send_to_instrument()
    wait_until(lambda: not controller.is_busy)
    names = []
    controller.submit(lambda d: d.arb_user_catalog(), names.extend)
    wait_until(lambda: bool(names))
    assert "BUILT" in names
    state = []
    controller.submit(lambda d: d.read_state(), state.append)
    wait_until(lambda: bool(state))
    assert (state[0].amplitude, state[0].offset) == (5.0, 2.5) and state[0].output_load == 50.0
    builder._dirty = False
    controller.disconnect_device()
    wait_until(lambda: controller.state == "disconnected")


def test_builder_model_library(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from hp33120a.core import composer as cp
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)   # no modal dialog in tests
    from hp33120a.gui.pages import BuilderPage

    builder = page(window, BuilderPage)
    builder.models_dir = tmp_path / "models"
    builder.refresh_models()
    assert not builder.model_load_button.isEnabled() and builder._selected_model() is None

    builder.load_preset()
    first = builder.comp.render()
    assert builder.save_model_as("Burst: A/B") and cp.list_models(builder.models_dir) == ["Burst_ A_B"]
    assert builder.model_combo.currentText() == "Burst_ A_B"

    builder.clear()
    builder.add_signal("ramp")
    assert builder.save_model_as("Ramp")
    assert [builder.model_combo.itemText(i) for i in range(builder.model_combo.count())] == ["Burst_ A_B", "Ramp"]
    assert not builder.save_model_as("Ramp", overwrite=False)      # refuses to replace silently
    assert not builder.save_model_as("  ..  ")                     # unusable name

    assert builder.load_model("Burst_ A_B") and builder.comp.render() == pytest.approx(first)
    builder.undo()                                                  # a loaded model is one undo step
    assert [b.kind for b in builder.comp.segments] == ["ramp"]

    builder.model_combo.setCurrentText("Ramp")
    assert builder.delete_model(confirm=False) and cp.list_models(builder.models_dir) == ["Burst_ A_B"]
    builder._dirty = False


def test_decimal_comma_and_point_both_work():
    from PySide6.QtCore import QLocale, Qt
    from PySide6.QtTest import QTest
    from hp33120a.gui.widgets import NumberSpinBox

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


def test_front_panel_page_operates_the_instrument(window):
    """Keys pressed on the painted faceplate reach the instrument, and the other pages catch up."""
    from hp33120a.core.frontpanel import Key
    from hp33120a.gui.pages import FrontPanelPage

    controller = window.controller
    fp = page(window, FrontPanelPage)
    assert fp.face.display().text == "DISCONNECTED"

    controller.connect_device(Backend.SIMULATION, SIM_RESOURCE, SerialSettings())
    wait_until(lambda: controller.is_connected and not controller.is_busy)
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

    window.nav.setCurrentRow(window.pages.index(page(window, WaveformPage)))   # leaving the panel re-reads the instrument
    wait_until(lambda: not controller.is_busy)
    wave = page(window, WaveformPage)
    assert wave.shape.value() == Shape.SQUARE and wave.frequency.value() > 200e3 - 1

    fp.face.grab()                                                          # painting must not raise
    controller.disconnect_device()
    wait_until(lambda: controller.state == "disconnected")
    assert fp.face.display().text == "DISCONNECTED"


def test_guided_tour_walks_every_step(window):
    """Help > Guided tour: each step shows its page, spotlights a visible area and keeps the card on screen."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from hp33120a.gui import tour

    assert window.tour_action.text() == "Guided tour"
    window.nav.setCurrentRow(window.pages.index(page(window, WaveformPage)))
    overlay = tour.start_tour(window)
    assert overlay.geometry() == window.rect()

    for index, step in enumerate(tour.STEPS):
        assert overlay._index == index
        if step.page is not None:
            assert window.stack.currentWidget() is page(window, step.page), step.key
        if step.target is not None:
            assert not overlay._spot.isEmpty(), step.key
            assert window.rect().contains(overlay._spot), step.key
        card = overlay.card.geometry()
        assert overlay.rect().contains(card), step.key
        spot = overlay._spot
        if not spot.isEmpty() and spot.width() * spot.height() < window.width() * window.height() / 3:
            hidden = card.intersected(spot)                           # a small target is (almost) never covered
            assert hidden.width() * hidden.height() <= card.width() * card.height() * 0.15, step.key
        assert overlay.title.text() and overlay.text.text()
        overlay.grab()                                                # painting must not raise
        if index < len(tour.STEPS) - 1:
            QTest.keyClick(overlay, Qt.Key.Key_Right)

    translator.set_language("fr")
    assert overlay.next_button.text() == "Terminer" and overlay.title.text() == "Vous êtes prêt"
    translator.set_language("en")

    QTest.keyClick(overlay, Qt.Key.Key_Left)                           # back one step, then leave with Esc
    assert overlay._index == len(tour.STEPS) - 2
    QTest.keyClick(overlay, Qt.Key.Key_Escape)
    assert not overlay.isVisible()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not window.findChildren(tour.TourOverlay)
    assert window.stack.currentWidget() is page(window, WaveformPage)  # the page shown before the tour is back
