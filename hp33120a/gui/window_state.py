"""Window placement (position, size, maximised state and screen), kept in a small JSON file.

The file lives in the per-user data folder, next to the model library
(``%APPDATA%\\HP33120A-Controller\\HP 33120A Controller\\window.json`` on Windows)::

    {
      "version": 1,
      "x": 120, "y": 80, "width": 1240, "height": 820,
      "maximized": false,
      "screen": {"name": "\\\\.\\DISPLAY2", "x": 1920, "y": 0, "width": 2560, "height": 1440}
    }

``x``/``y``/``width``/``height`` are the normal (restored) geometry in virtual-desktop coordinates, so a maximised
window still comes back to its previous size when un-maximised. If the saved screen is gone (monitor unplugged,
resolution changed) the window is moved back onto a visible screen.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QRect, QStandardPaths, Qt
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)

FILE_NAME = "window.json"
VERSION = 1


def default_path() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base) / FILE_NAME


@dataclass
class ScreenInfo:
    name: str
    x: int
    y: int
    width: int
    height: int

    @property
    def rect(self) -> QRect:
        return QRect(self.x, self.y, self.width, self.height)

    @classmethod
    def of(cls, screen: QScreen) -> "ScreenInfo":
        g = screen.geometry()
        return cls(screen.name(), g.x(), g.y(), g.width(), g.height())

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ScreenInfo":
        return cls(str(raw.get("name", "")), int(raw["x"]), int(raw["y"]), int(raw["width"]), int(raw["height"]))


@dataclass
class WindowState:
    x: int
    y: int
    width: int
    height: int
    maximized: bool = False
    screen: ScreenInfo | None = None

    # ------------------------------------------------------------------ (de)serialisation
    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"version": VERSION, "x": self.x, "y": self.y, "width": self.width,
                                "height": self.height, "maximized": self.maximized}
        if self.screen is not None:
            data["screen"] = {"name": self.screen.name, "x": self.screen.x, "y": self.screen.y,
                              "width": self.screen.width, "height": self.screen.height}
        return data

    @classmethod
    def from_dict(cls, data: object) -> "WindowState | None":
        """Rebuild a state from parsed JSON; anything malformed gives ``None`` (the window then uses its defaults)."""
        if not isinstance(data, dict):
            return None
        fields = cast("dict[str, Any]", data)
        try:
            width, height = int(fields["width"]), int(fields["height"])
            if width <= 0 or height <= 0:
                return None
            screen = None
            raw = fields.get("screen")
            if isinstance(raw, dict):
                screen = ScreenInfo.from_dict(cast("dict[str, Any]", raw))
            return cls(int(fields["x"]), int(fields["y"]), width, height, bool(fields.get("maximized", False)), screen)
        except (KeyError, TypeError, ValueError):
            return None

    # ------------------------------------------------------------------ file
    @classmethod
    def load(cls, path: Path | None = None) -> "WindowState | None":
        path = path or default_path()
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:  # unreadable or corrupt file: ignore it, it is rewritten on exit
            log.warning("Ignoring window state %s: %s", path, exc)
            return None

    def save(self, path: Path | None = None) -> bool:
        path = path or default_path()
        tmp = path.with_name(path.name + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
            os.replace(tmp, path)  # atomic: a crash never leaves a half-written file
            return True
        except OSError as exc:
            log.warning("Could not save window state %s: %s", path, exc)
            return False

    # ------------------------------------------------------------------ window
    @classmethod
    def capture(cls, window: QWidget) -> "WindowState":
        maximized = window.isMaximized() or window.isFullScreen()
        g = window.normalGeometry() if maximized else window.geometry()
        screen = window.screen()
        return cls(g.x(), g.y(), g.width(), g.height(), maximized, ScreenInfo.of(screen) if screen else None)

    def apply(self, window: QWidget) -> None:
        """Put the window back where it was, corrected to stay reachable on the screens that exist now."""
        window.setGeometry(self._visible_rect(window))
        if self.maximized:
            window.setWindowState(window.windowState() | Qt.WindowState.WindowMaximized)

    def _target_screen(self) -> QScreen | None:
        screens = QGuiApplication.screens()
        if self.screen is not None:
            for s in screens:  # same monitor, by name
                if s.name() == self.screen.name:
                    return s
        centre = QRect(self.x, self.y, self.width, self.height).center()
        return QGuiApplication.screenAt(centre) or QGuiApplication.primaryScreen()

    def _visible_rect(self, window: QWidget) -> QRect:
        rect = QRect(self.x, self.y, self.width, self.height)
        screen = self._target_screen()
        if screen is None:
            return rect
        area = screen.availableGeometry()

        # the monitor changed place or resolution since last time: keep the same spot relative to it
        if self.screen is not None and screen.name() == self.screen.name:
            rect.translate(screen.geometry().x() - self.screen.x, screen.geometry().y() - self.screen.y)

        # never bigger than the screen, never below the window's own minimum
        min_size = window.minimumSize()
        rect.setWidth(max(min(rect.width(), area.width()), min(min_size.width(), area.width())))
        rect.setHeight(max(min(rect.height(), area.height()), min(min_size.height(), area.height())))

        # fully back inside the usable area (title bar reachable, not under the taskbar)
        rect.moveLeft(max(area.left(), min(rect.left(), area.right() - rect.width() + 1)))
        rect.moveTop(max(area.top(), min(rect.top(), area.bottom() - rect.height() + 1)))
        return rect
