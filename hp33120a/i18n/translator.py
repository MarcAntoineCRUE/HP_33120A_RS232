"""Live EN / FR translation.

Strings live in ``locales/<code>.json`` (flat "section.key": "text" maps).
Widgets call ``tr("key")`` and re-apply their texts when
``translator.language_changed`` is emitted, so the language switches
instantly without restarting. Missing keys fall back to English, then to
the key itself. Add a language by dropping a new JSON file and adding it to
``LANGUAGES``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QObject, QTranslator, Signal

log = logging.getLogger(__name__)

LOCALES_DIR = Path(__file__).with_name("locales")
LANGUAGES = {"en": "English", "fr": "Français"}
DEFAULT_LANGUAGE = "en"


class Translator(QObject):
    language_changed = Signal(str)

    def __init__(self):
        super().__init__()
        self._catalogs = {code: self._load(code) for code in LANGUAGES}
        self._language = DEFAULT_LANGUAGE
        self._qt_translator: QTranslator | None = None

    @staticmethod
    def _load(code: str) -> dict[str, str]:
        path = LOCALES_DIR / f"{code}.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.error("Cannot load translations %s: %s", path, exc)
            return {}

    @property
    def language(self) -> str:
        return self._language

    @staticmethod
    def system_language() -> str:
        code = QLocale.system().name()[:2].lower()
        return code if code in LANGUAGES else DEFAULT_LANGUAGE

    def set_language(self, code: str) -> None:
        if code not in LANGUAGES:
            code = DEFAULT_LANGUAGE
        changed = code != self._language
        self._language = code
        self._install_qt_translations(code)
        if changed:
            self.language_changed.emit(code)

    def _install_qt_translations(self, code: str) -> None:
        """Translate Qt's own texts too (standard dialog buttons, context menus)."""
        app = QCoreApplication.instance()
        if app is None:
            return
        if self._qt_translator is not None:
            app.removeTranslator(self._qt_translator)
            self._qt_translator = None
        if code == "en":
            return
        translator = QTranslator(self)
        import PySide6

        candidates = (
            QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath),
            str(Path(PySide6.__file__).parent / "translations"),  # compiled (Nuitka) build
        )
        for path in candidates:
            if translator.load(f"qtbase_{code}", path):
                app.installTranslator(translator)
                self._qt_translator = translator
                break

    def tr(self, key: str, **kwargs) -> str:
        text = self._catalogs.get(self._language, {}).get(key) or self._catalogs["en"].get(key) or key
        if kwargs:
            try:
                text = text.format(**kwargs)
            except (KeyError, IndexError, ValueError):
                pass
        return text


translator = Translator()


def tr(key: str, **kwargs) -> str:
    return translator.tr(key, **kwargs)
