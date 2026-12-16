"""Dark / light themes: a Fusion palette plus one stylesheet template."""

from __future__ import annotations

from pathlib import Path
from string import Template

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

ASSETS = Path(__file__).with_name("assets")

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#17181c", "surface": "#202227", "surface2": "#2a2d34", "border": "#353943",
        "input": "#1b1d21", "text": "#e7e9ee", "text_dim": "#9aa1ad", "text_disabled": "#5d636e",
        "accent": "#4f8cff", "accent_hover": "#6c9fff", "accent_soft": "#1f3256", "accent_text": "#ffffff",
        "danger": "#ef5350", "danger_soft": "#4a2224", "success": "#22c55e", "warning": "#f59e0b",
        "grid": "#2c3038", "trace": "#4fd1c5",
    },
    "light": {
        "bg": "#f2f4f7", "surface": "#ffffff", "surface2": "#eef1f5", "border": "#d6dbe3",
        "input": "#ffffff", "text": "#1d2129", "text_dim": "#5c6472", "text_disabled": "#a6adb9",
        "accent": "#2563eb", "accent_hover": "#3b76f0", "accent_soft": "#dce7fd", "accent_text": "#ffffff",
        "danger": "#dc2626", "danger_soft": "#fde2e2", "success": "#16a34a", "warning": "#d97706",
        "grid": "#e5e8ee", "trace": "#0d9488",
    },
}

class _ThemeState:
    """Name of the active palette (a holder, so that ``apply_theme`` needs no ``global``)."""

    name = "dark"


def current_name() -> str:
    return _ThemeState.name


def color(role: str) -> QColor:
    """Theme color for custom painted widgets."""
    return QColor(PALETTES[_ThemeState.name][role])


_QSS = Template(r"""
* { font-family: "Segoe UI", "Inter", sans-serif; font-size: 10pt; }
QMainWindow, QDialog { background: $bg; }
QWidget { color: $text; }
QWidget#page, QWidget#pageContent { background: $bg; }
QToolTip { background: $surface2; color: $text; border: 1px solid $border; padding: 4px 6px; }

/* ---- header / navigation ---- */
QFrame#connectionBar { background: $surface; border-bottom: 1px solid $border; }
QLabel#appTitle { font-size: 13pt; font-weight: 600; }
QLabel#idnLabel { color: $text_dim; }
QListWidget#nav { background: $surface; border: none; border-right: 1px solid $border; padding: 10px 8px; outline: 0; }
QListWidget#nav::item { padding: 10px 12px; border-radius: 8px; margin: 2px 0; color: $text_dim; }
QListWidget#nav::item:hover { background: $surface2; color: $text; }
QListWidget#nav::item:selected { background: $accent_soft; color: $accent; }

/* ---- page texts ---- */
QLabel#pageTitle { font-size: 17pt; font-weight: 600; }
QLabel#pageSubtitle, QLabel#dim, QLabel#hint { color: $text_dim; }
QPlainTextEdit#terminal, QLineEdit#terminal { font-family: "Cascadia Mono", "Consolas", monospace; font-size: 10pt; }
QPushButton#iconButton { font-size: 14pt; padding: 2px 6px; }
QLabel#value { font-family: "Consolas", "Cascadia Mono", monospace; font-size: 10.5pt; }
QLabel#badge { background: $accent_soft; color: $accent; border-radius: 10px; padding: 3px 10px; font-weight: 600; }
QLabel#error { color: $danger; }
QLabel#warningBanner { background: $danger_soft; color: $danger; border-radius: 8px; padding: 8px 12px; }

/* ---- guided tour ---- */
QFrame#tourCard { background: $surface; border: 1px solid $accent; border-radius: 12px; }
QFrame#tourCard QLabel { background: transparent; }
QLabel#tourCounter { color: $accent; font-weight: 600; font-size: 9pt; }
QLabel#tourTitle { font-size: 14pt; font-weight: 600; }
QLabel#tourText { color: $text; }

/* ---- cards ---- */
QGroupBox { background: $surface; border: 1px solid $border; border-radius: 10px;
            margin-top: 22px; padding: 16px 14px 14px 14px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 4px; top: 0px;
                   padding: 0 4px 6px 4px; color: $text_dim; }

/* ---- inputs ---- */
QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QListWidget#list {
    background: $input; border: 1px solid $border; border-radius: 6px; padding: 5px 8px;
    selection-background-color: $accent; selection-color: $accent_text; min-height: 20px; }
QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid $accent; }
QLineEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled { color: $text_disabled; background: $surface; }
QAbstractSpinBox { padding-right: 22px; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border; width: 20px; border: none; background: transparent; }
QAbstractSpinBox::up-button { subcontrol-position: top right; margin-top: 2px; }
QAbstractSpinBox::down-button { subcontrol-position: bottom right; margin-bottom: 2px; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: $surface2; border-radius: 4px; }
QAbstractSpinBox::up-arrow { image: url($assets/chevron_up.svg); width: 10px; height: 10px; }
QAbstractSpinBox::down-arrow { image: url($assets/chevron_down.svg); width: 10px; height: 10px; }
QComboBox { padding-right: 24px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 22px; border: none; }
QComboBox::down-arrow { image: url($assets/chevron_down.svg); width: 10px; height: 10px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; padding: 4px;
    selection-background-color: $accent_soft; selection-color: $text; outline: 0; }
QListWidget#list::item { padding: 6px; border-radius: 4px; }
QListWidget#list::item:selected { background: $accent_soft; color: $text; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid $border; border-radius: 4px; background: $input; }
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url($assets/check.svg); }
QCheckBox:disabled { color: $text_disabled; }
QRadioButton { spacing: 8px; }

/* ---- buttons ---- */
QPushButton, QToolButton { background: $surface2; border: 1px solid $border; border-radius: 6px; padding: 6px 14px; }
QPushButton:hover, QToolButton:hover { border-color: $accent; }
QPushButton:pressed, QToolButton:pressed { background: $border; }
QPushButton:disabled, QToolButton:disabled { color: $text_disabled; background: $surface; border-color: $border; }
QPushButton[primary="true"] { background: $accent; border-color: $accent; color: $accent_text; font-weight: 600; }
QPushButton[primary="true"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[primary="true"]:disabled { background: $surface2; border-color: $border; color: $text_disabled; }
QPushButton[danger="true"] { background: $danger_soft; border-color: $danger; color: $danger; font-weight: 600; }
QPushButton[chip="true"] { border-radius: 16px; padding: 7px 14px; }
QPushButton[chip="true"]:checked { background: $accent; border-color: $accent; color: $accent_text; font-weight: 600; }

/* ---- tabs ---- */
QTabWidget::pane { border: none; }
QTabBar::tab { background: transparent; color: $text_dim; padding: 8px 18px; border: none;
               border-bottom: 2px solid transparent; margin-right: 4px; }
QTabBar::tab:hover { color: $text; }
QTabBar::tab:selected { color: $accent; border-bottom: 2px solid $accent; font-weight: 600; }

/* ---- menus / status ---- */
QMenuBar { background: $surface; border-bottom: 1px solid $border; }
QMenuBar::item { padding: 6px 10px; background: transparent; }
QMenuBar::item:selected { background: $surface2; border-radius: 4px; }
QMenu { background: $surface; border: 1px solid $border; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 24px; border-radius: 4px; }
QMenu::item:selected { background: $accent_soft; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }
QStatusBar { background: $surface; border-top: 1px solid $border; color: $text_dim; }
QStatusBar::item { border: none; }
QProgressBar { background: $surface2; border: none; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }

/* ---- scroll ---- */
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
""")


def apply_theme(app: QApplication, name: str) -> None:
    _ThemeState.name = name if name in PALETTES else "dark"
    p = PALETTES[_ThemeState.name]

    app.setStyle("Fusion")
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: p["bg"],
        QPalette.ColorRole.WindowText: p["text"],
        QPalette.ColorRole.Base: p["input"],
        QPalette.ColorRole.AlternateBase: p["surface2"],
        QPalette.ColorRole.Text: p["text"],
        QPalette.ColorRole.Button: p["surface2"],
        QPalette.ColorRole.ButtonText: p["text"],
        QPalette.ColorRole.Highlight: p["accent"],
        QPalette.ColorRole.HighlightedText: p["accent_text"],
        QPalette.ColorRole.ToolTipBase: p["surface2"],
        QPalette.ColorRole.ToolTipText: p["text"],
        QPalette.ColorRole.PlaceholderText: p["text_dim"],
        QPalette.ColorRole.Link: p["accent"],
    }
    for role, value in roles.items():
        pal.setColor(role, QColor(value))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(p["text_disabled"]))
    app.setPalette(pal)
    app.setStyleSheet(_QSS.substitute(p, assets=ASSETS.as_posix()))
