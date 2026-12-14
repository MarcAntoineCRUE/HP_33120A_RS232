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

    # edit a parameter through the generated property form, then undo it
    builder.select(ramp.uid)
    builder.props._editors["to_level"].setValue(40)
    assert ramp.params["to_level"] == 40
    builder.undo()
    assert builder.comp.segments[1].params["to_level"] == 100
    builder.redo()
    assert builder.comp.segments[1].params["to_level"] == 40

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
    builder._dirty = False
    controller.disconnect_device()
    wait_until(lambda: controller.state == "disconnected")
