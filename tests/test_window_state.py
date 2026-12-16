"""Window placement saved as JSON: round trip, corrupt files, and keeping the window on a visible screen."""

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMainWindow

from hp33120a.gui.window_state import ScreenInfo, WindowState


@pytest.fixture(scope="module", name="app")
def make_app() -> QApplication:
    instance = QApplication.instance()
    return instance if isinstance(instance, QApplication) else QApplication([])


def test_json_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "window.json"  # the folder is created on demand
    state = WindowState(120, 80, 1240, 820, True, ScreenInfo("DISPLAY2", 1920, 0, 2560, 1440))
    assert state.save(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["screen"]["name"] == "DISPLAY2"
    assert data["maximized"] is True
    assert WindowState.load(path) == state
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize("content", ["", "{not json", "[]", '{"x": 1}', '{"x":1,"y":2,"width":0,"height":5}',
                                     '{"x":"a","y":2,"width":5,"height":5}'])
def test_bad_file_is_ignored(tmp_path: Path, content: str) -> None:
    path = tmp_path / "window.json"
    path.write_text(content, encoding="utf-8")
    assert WindowState.load(path) is None


def test_missing_file(tmp_path: Path) -> None:
    assert WindowState.load(tmp_path / "nope.json") is None


def test_capture_and_apply(app: QApplication) -> None:
    win = QMainWindow()
    win.setMinimumSize(300, 200)
    avail = app.primaryScreen().availableGeometry()
    win.setGeometry(avail.x() + 20, avail.y() + 30, 640, 480)
    win.show()
    state = WindowState.capture(win)
    assert (state.width, state.height, state.maximized) == (640, 480, False)
    assert state.screen is not None
    assert state.screen.name == app.primaryScreen().name()

    other = QMainWindow()
    other.setMinimumSize(300, 200)
    state.apply(other)
    g = other.geometry()
    assert (g.x(), g.y(), g.width(), g.height()) == (state.x, state.y, 640, 480)
    win.close()


def test_offscreen_window_comes_back(app: QApplication) -> None:
    avail = app.primaryScreen().availableGeometry()
    win = QMainWindow()
    win.setMinimumSize(300, 200)
    # saved on a monitor that no longer exists, far outside the desktop, and bigger than this screen
    WindowState(avail.right() + 10000, -5000, avail.width() + 500, avail.height() + 500, False,
                ScreenInfo("GONE", avail.right() + 9000, -5000, 3000, 2000)).apply(win)
    assert avail.contains(win.geometry())
