"""Main window: connection bar, side navigation, pages, menus and status bar."""

# pylint: disable=no-member  # pylint cannot see Qt Signal.connect on PySide6's compiled signals

from __future__ import annotations

import math
import platform
from typing import TypeVar

import PySide6
from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QAction, QActionGroup, QCloseEvent, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QProgressBar, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import __app_name__, __version__
from ..core.controller import InstrumentController
from ..core.instrument import IdnInfo, InstrumentErrorEntry, InstrumentState
from ..core.transport import SerialSettings
from ..core.waveform import ArbWaveform
from ..i18n import LANGUAGES, tr, translator
from . import theme
from .connection import ConnectionBar
from .pages import (
    ArbitraryPage, BasePage, BuilderPage, EditorPage, FrontPanelPage, ModulationPage, SystemPage, TerminalPage,
    WaveformPage,
)
from .settings import AppSettings
from .window_state import WindowState

P = TypeVar("P", bound=BasePage)


def app_icon() -> QIcon:
    """Small sine-wave icon drawn at runtime (no image file needed)."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2563eb"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 14, 14)
    path = QPainterPath()
    for i in range(49):
        x = 8 + i
        y = 32 - 14 * math.sin(i / 48 * 2 * math.pi)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    p.setPen(QPen(QColor("white"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.end()
    return QIcon(pix)


class MainWindow(QMainWindow):
    def __init__(self, controller: InstrumentController, settings: AppSettings):
        super().__init__()
        self.controller = controller
        self.settings = settings
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1080, 720)

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.connection_bar = ConnectionBar(controller, settings.backend, settings.resource, settings.serial)
        root.addWidget(self.connection_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(210)
        self.nav.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stack = QStackedWidget()
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)
        self.setCentralWidget(central)

        self.pages: list[BasePage] = []
        self._create_pages()
        self._row = 0
        self.nav.currentRowChanged.connect(self._on_page_changed)
        self.nav.setCurrentRow(0)

        self._create_status_bar()
        self._create_menus()

        controller.connection_state_changed.connect(self._on_connection_state)
        controller.busy_changed.connect(self.busy.setVisible)
        controller.job_failed.connect(self._on_job_failed)
        controller.instrument_errors.connect(self._on_instrument_errors)
        controller.identified.connect(self._on_identified)
        self.connection_bar.serial_settings_changed.connect(self._save_serial)
        translator.language_changed.connect(self.retranslate)

        state = settings.window_state
        if state is not None:
            state.apply(self)
        else:
            self.resize(1240, 820)
        self.retranslate()
        self._on_connection_state(controller.state)

    # ------------------------------------------------------------------ construction
    def _create_pages(self) -> None:
        """Register pages here when adding new features."""
        for page_cls in (FrontPanelPage, WaveformPage, ModulationPage, ArbitraryPage, EditorPage, BuilderPage,
                         SystemPage, TerminalPage):
            page = page_cls(self.controller)
            page.refresh_requested.connect(self.refresh_state)
            page.status_message.connect(self.show_message)
            self.pages.append(page)
            self.stack.addWidget(page)
            self.nav.addItem(QListWidgetItem(""))
        self._page(BuilderPage).open_in_editor.connect(self._open_in_editor)

    def _on_page_changed(self, row: int) -> None:
        """Pages show their own copy of the settings: after the front panel changed the instrument, re-read it."""
        leaving = self.pages[self._row] if 0 <= self._row < len(self.pages) else None
        self._row = row
        self.stack.setCurrentIndex(row)
        if isinstance(leaving, FrontPanelPage) and leaving.dirty:
            leaving.dirty = False
            self.refresh_state()

    def _page(self, cls: type[P]) -> P:
        return next(p for p in self.pages if isinstance(p, cls))

    def _open_in_editor(self, wave: ArbWaveform) -> None:
        """Signal builder -> waveform editor, for freehand touch-ups."""
        editor = self._page(EditorPage)
        if editor.import_waveform(wave):
            self.nav.setCurrentRow(self.pages.index(editor))
            self.show_message(tr("builder.opened_in_editor", name=wave.name))

    def _create_status_bar(self) -> None:
        bar = self.statusBar()
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFixedWidth(120)
        self.busy.setVisible(False)
        self.backend_info = QLabel()
        self.backend_info.setObjectName("dim")
        bar.addPermanentWidget(self.backend_info)
        bar.addPermanentWidget(self.busy)

    def _create_menus(self) -> None:
        menu = self.menuBar()
        self.file_menu = menu.addMenu("")
        self.exit_action = QAction(self)
        self.exit_action.triggered.connect(self.close)
        self.file_menu.addAction(self.exit_action)

        self.instrument_menu = menu.addMenu("")
        self.refresh_action = QAction(self)
        self.refresh_action.setShortcut(QKeySequence("F5"))
        self.refresh_action.triggered.connect(self.refresh_state)
        self.instrument_menu.addAction(self.refresh_action)

        self.view_menu = menu.addMenu("")
        self.theme_menu = self.view_menu.addMenu("")
        self.theme_group = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for name in theme.PALETTES:
            action = QAction(self, checkable=True)
            action.setChecked(name == theme.current_name())
            action.triggered.connect(lambda _c=False, n=name: self.set_theme(n))
            self.theme_group.addAction(action)
            self.theme_menu.addAction(action)
            self.theme_actions[name] = action
        self.language_menu = self.view_menu.addMenu("")
        self.language_group = QActionGroup(self)
        self.language_actions: dict[str, QAction] = {}
        for code, name in LANGUAGES.items():
            action = QAction(name, self, checkable=True)
            action.setChecked(code == translator.language)
            action.triggered.connect(lambda _c=False, c=code: self.set_language(c))
            self.language_group.addAction(action)
            self.language_menu.addAction(action)
            self.language_actions[code] = action

        self.help_menu = menu.addMenu("")
        self.setup_action = QAction(self)
        self.setup_action.triggered.connect(self._show_setup_help)
        self.about_action = QAction(self)
        self.about_action.triggered.connect(self._show_about)
        self.tour_action = QAction(self)
        self.tour_action.setShortcut(QKeySequence("F1"))
        self.tour_action.triggered.connect(self.start_tour)
        self.help_menu.addAction(self.tour_action)
        self.help_menu.addAction(self.setup_action)
        self.help_menu.addSeparator()
        self.help_menu.addAction(self.about_action)

    # ------------------------------------------------------------------ texts
    def retranslate(self, *_args: object) -> None:
        self.setWindowTitle(f"{__app_name__} {__version__}")
        for row, page in enumerate(self.pages):
            self.nav.item(row).setText(f"{page.icon}    {tr(page.nav_key)}")
        self.file_menu.setTitle(tr("menu.file"))
        self.exit_action.setText(tr("menu.exit"))
        self.instrument_menu.setTitle(tr("menu.instrument"))
        self.refresh_action.setText(tr("menu.refresh"))
        self.view_menu.setTitle(tr("menu.view"))
        self.theme_menu.setTitle(tr("menu.theme"))
        for name, action in self.theme_actions.items():
            action.setText(tr(f"menu.theme.{name}"))
        self.language_menu.setTitle(tr("menu.language"))
        self.help_menu.setTitle(tr("menu.help"))
        self.tour_action.setText(tr("menu.tour"))
        self.setup_action.setText(tr("menu.setup"))
        self.about_action.setText(tr("menu.about"))
        self._on_connection_state(self.controller.state)

    # ------------------------------------------------------------------ actions
    def set_language(self, code: str) -> None:
        translator.set_language(code)
        self.settings.language = code

    def set_theme(self, name: str) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply_theme(app, name)
        self.settings.theme = name
        for widget in QApplication.allWidgets():
            widget.update()

    def show_message(self, text: str, timeout_ms: int = 5000) -> None:
        self.statusBar().showMessage(text, timeout_ms)

    def refresh_state(self) -> None:
        if self.controller.is_connected:
            self.show_message(tr("status.reading"))
            self.controller.submit(lambda d: d.read_state(), self._distribute_state, tr("status.reading"))

    def _distribute_state(self, state: InstrumentState) -> None:
        for page in self.pages:
            page.apply_state(state)
        self.show_message(tr("status.read_done"))

    def _save_serial(self, serial: SerialSettings) -> None:
        self.settings.serial = serial

    # ------------------------------------------------------------------ controller events
    def _on_identified(self, _idn: IdnInfo) -> None:
        self.refresh_state()

    def _on_connection_state(self, state: str) -> None:
        connected = state == InstrumentController.STATE_CONNECTED
        for page in self.pages:
            page.set_connected(connected)
        self.refresh_action.setEnabled(connected)
        self.backend_info.setText(tr(f"conn.state.{state}"))
        if connected:
            self.settings.backend = self.connection_bar.current_backend()
            self.settings.resource = self.connection_bar.current_resource()
            self._page(FrontPanelPage).set_serial_settings(self.connection_bar.serial_settings)
            self.show_message(tr("status.connected"))

    def _on_job_failed(self, description: str, message: str) -> None:
        text = f"{description}: {message}" if description else message
        self.statusBar().showMessage("✖ " + text, 10000)
        if description == "Connect" or description == tr("conn.connect"):
            QMessageBox.warning(self, tr("conn.failed_title"), tr("conn.failed", message=message))

    def _on_instrument_errors(self, errors: list[InstrumentErrorEntry]) -> None:
        self.statusBar().showMessage("⚠ " + tr("status.instrument_error", error=str(errors[0])), 10000)

    def start_tour(self) -> None:
        """Help > Guided tour: spotlight each area of the application in turn."""
        from .tour import start_tour
        start_tour(self)

    def _show_setup_help(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(tr("menu.setup"))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(tr("help.setup"))
        box.exec()

    def _show_about(self) -> None:
        import pyvisa
        QMessageBox.about(self, tr("menu.about"), tr(
            "help.about", app=__app_name__, version=__version__, pyside=PySide6.__version__,
            pyvisa=pyvisa.__version__, python=platform.python_version()))

    # ------------------------------------------------------------------ close
    def closeEvent(self, event: QCloseEvent) -> None:
        for cls in (EditorPage, BuilderPage):
            page = next((p for p in self.pages if isinstance(p, cls)), None)
            if page is not None and not page.confirm_discard():
                event.ignore()
                return
        self.settings.window_state = WindowState.capture(self)
        self.settings.serial = self.connection_bar.serial_settings
        self.controller.shutdown()
        super().closeEvent(event)
