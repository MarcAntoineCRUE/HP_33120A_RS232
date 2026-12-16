r"""Regenerate the README screenshots (docs/images/*.png).

    .\.venv\Scripts\python.exe tools\capture_screenshots.py

Runs the real window against the built-in simulator (no instrument needed). It uses throw-away
settings and a throw-away model library, so neither your registry preferences nor your saved
models appear in (or are touched by) the pictures.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication, QElapsedTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from hp33120a.core import composer as cp  # noqa: E402
from hp33120a.core.controller import InstrumentController  # noqa: E402
from hp33120a.core.instrument import HP33120A, Shape, VoltageUnit  # noqa: E402
from hp33120a.core import waveform as wf  # noqa: E402
from hp33120a.core.transport import SIM_RESOURCE, Backend, SerialSettings  # noqa: E402
from hp33120a.gui import theme  # noqa: E402
from hp33120a.gui.main_window import MainWindow  # noqa: E402
from hp33120a.gui.pages import (  # noqa: E402
    ArbitraryPage, BasePage, BuilderPage, EditorPage, FrontPanelPage, ModulationPage, SystemPage, TerminalPage,
    WaveformPage,
)
from hp33120a.gui.settings import AppSettings  # noqa: E402
from hp33120a.gui.window_state import WindowState  # noqa: E402
from hp33120a.i18n import translator, tr  # noqa: E402

P = TypeVar("P", bound=BasePage)

OUT = ROOT / "docs" / "images"
SIZE = (1320, 860)


class ScratchSettings(AppSettings):
    """Same interface as AppSettings, kept in memory (nothing is read from or written to the registry)."""

    def __init__(self) -> None:
        super().__init__()
        self._language = "en"
        self._theme = "dark"
        self._backend = Backend.SIMULATION
        self._resource = SIM_RESOURCE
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


def pump(ms: int = 150) -> None:
    timer = QElapsedTimer()
    timer.start()
    while timer.elapsed() < ms:
        QCoreApplication.processEvents()


def wait_until(predicate: Callable[[], bool], timeout_ms: int = 8000) -> None:
    timer = QElapsedTimer()
    timer.start()
    while not predicate():
        QCoreApplication.processEvents()
        if timer.elapsed() > timeout_ms:
            raise TimeoutError("timed out waiting for the simulator")
    pump(200)


def idle(controller: InstrumentController) -> None:
    pump(100)
    wait_until(lambda: not controller.is_busy)


def page(win: MainWindow, cls: type[P]) -> P:
    return next(p for p in win.pages if isinstance(p, cls))


def show(win: MainWindow, cls: type[BasePage]) -> None:
    win.nav.setCurrentRow(win.pages.index(page(win, cls)))
    pump(250)


def shot(win: MainWindow, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    pump(250)
    path = OUT / f"{name}.png"
    win.grab().save(str(path), "PNG")
    print("saved", path.relative_to(ROOT))


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("HP 33120A Controller")
    app.setOrganizationName("HP33120A-Controller")
    settings = ScratchSettings()
    translator.set_language("en")
    theme.apply_theme(app, "dark")

    controller = InstrumentController()
    win = MainWindow(controller, settings)
    win.resize(*SIZE)
    win.show()
    win.move(40, 40)
    pump(400)

    models = Path(tempfile.mkdtemp(prefix="hp33120a_models_"))
    builder = page(win, BuilderPage)
    builder.models_dir = models
    builder.refresh_models()

    # ---- connect to the simulator
    win.connection_bar.connect_button.click()
    wait_until(lambda: controller.is_connected)
    idle(controller)
    win.refresh_state()
    idle(controller)

    # ---- a believable output setting: 10 kHz sine, 2 Vpp
    def setup(dev: HP33120A) -> None:
        dev.set_voltage_unit(VoltageUnit.VPP)
        dev.apply(Shape.SINE, 10e3, 2.0, 0.0)

    controller.submit(setup, None, "setup")
    idle(controller)
    win.refresh_state()
    idle(controller)

    show(win, FrontPanelPage)
    shot(win, "front-panel")

    show(win, WaveformPage)
    shot(win, "waveform")

    # ---- modulation: AM 80 % with a 100 Hz internal sine
    mod = page(win, ModulationPage)
    show(win, ModulationPage)
    am_tab = tr("mod.tab.am")
    am_index = next(i for i in range(mod.tabs.count()) if mod.tabs.tabText(i) == am_tab)
    mod.tabs.setCurrentIndex(am_index)
    mod.am_depth.setValue(80.0)
    mod.am_enable.setChecked(True)
    apply_text = tr("common.apply")
    am_widget = mod.tabs.widget(am_index)
    assert am_widget is not None
    next(b for b in am_widget.findChildren(QPushButton) if b.text() == apply_text).click()
    idle(controller)
    shot(win, "modulation")
    mod.off_button.click()
    idle(controller)

    # ---- builder / editor are taller than the default window: give them room
    TALL = (SIZE[0], 1120)
    BUILDER = (SIZE[0], 1300)
    for name in ("Heartbeat demo", "NTC liquid to air"):
        builder.preset.set_value("heartbeat" if name.startswith("Heart") else "ntc_l2a")
        builder.load_preset()
        builder.save_model_as(name, overwrite=True)
    builder.preset.set_value("chirp")
    builder.load_preset()
    show(win, BuilderPage)
    win.resize(*BUILDER)
    pump(400)
    builder.select(builder.comp.segments[0].uid)
    shot(win, "builder")
    builder.preset.set_value("ringing")
    builder.load_preset()
    builder.select(builder.comp.segments[0].uid)
    pump(300)
    shot(win, "builder-ringing")
    win.resize(*SIZE)
    pump(300)

    # ---- send it, then the arbitrary list shows it
    builder.store.setChecked(True)
    builder.name.setText("RINGING")
    builder.output_now.setChecked(True)
    builder.send_to_instrument()
    idle(controller)
    idle(controller)

    # ---- editor
    editor = page(win, EditorPage)
    editor.import_waveform(builder.comp.to_waveform())
    show(win, EditorPage)
    win.resize(*TALL)
    pump(400)
    shot(win, "editor")
    win.resize(*SIZE)
    pump(300)

    # ---- arbitrary list
    show(win, ArbitraryPage)
    page(win, ArbitraryPage).refresh()
    idle(controller)
    arb = page(win, ArbitraryPage)
    for row in range(arb.list.count()):
        if arb.list.item(row).text().startswith("RINGING"):
            arb.list.setCurrentRow(row)
    pump(200)
    shot(win, "arbitrary")

    # ---- system
    show(win, SystemPage)
    shot(win, "system")

    # ---- terminal
    term = page(win, TerminalPage)
    show(win, TerminalPage)
    term.output.clear()
    for command in ("*IDN?", "FUNC:SHAP?", "FREQ?", "VOLT?", "SYST:ERR?"):
        term.input.setText(command)
        term.send()
        idle(controller)
    shot(win, "terminal")

    # ---- serial settings dialog
    from hp33120a.gui.connection import SerialSettingsDialog
    dialog = SerialSettingsDialog(settings.serial, win)
    dialog.show()
    pump(300)
    OUT.mkdir(parents=True, exist_ok=True)
    dialog.grab().save(str(OUT / "serial-settings.png"), "PNG")
    print("saved", (OUT / "serial-settings.png").relative_to(ROOT))
    dialog.close()

    # ---- guided tour (front panel step)
    from hp33120a.gui import tour
    show(win, FrontPanelPage)
    overlay = tour.start_tour(win)
    pump(400)
    overlay.go(3)
    pump(500)
    shot(win, "guided-tour")
    overlay.close()
    pump(300)

    # ---- light theme + French (a hero for the other look)
    translator.set_language("fr")
    theme.apply_theme(app, "light")
    for widget in app.allWidgets():
        widget.update()
    show(win, BuilderPage)
    builder.preset.set_value("ntc_l2a")
    builder.load_preset()
    builder.select(builder.comp.segments[0].uid)
    win.resize(*BUILDER)
    pump(400)
    shot(win, "builder-light-fr")

    # mark the builder and the editor as saved (into the throw-away folder) so closing does not ask to discard
    builder.save_path(models / f"scratch{cp.FILE_SUFFIX}")
    editor.save_path(models / f"scratch{wf.FILE_SUFFIX}")
    win.close()
    shutil.rmtree(models, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
