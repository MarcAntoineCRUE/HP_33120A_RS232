"""Application bootstrap."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from . import __app_name__, __version__


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("HP33120A-Controller")

    # imported after QApplication exists
    from .core.controller import InstrumentController
    from .gui import theme
    from .gui.main_window import MainWindow
    from .gui.settings import AppSettings
    from .i18n import translator

    settings = AppSettings()
    translator.set_language(settings.language)
    theme.apply_theme(app, settings.theme)

    controller = InstrumentController()
    window = MainWindow(controller, settings)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
