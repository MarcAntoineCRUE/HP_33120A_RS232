"""Persistent user preferences (Windows registry via QSettings)."""

from __future__ import annotations

import json

from PySide6.QtCore import QByteArray, QSettings

from ..core.transport import Backend, SerialSettings
from ..i18n.translator import Translator


class AppSettings:
    def __init__(self):
        self._s = QSettings("HP33120A-Controller", "HP33120A-Controller")

    def _get(self, key: str, default):
        value = self._s.value(key, default)
        return default if value is None else value

    @property
    def language(self) -> str:
        return str(self._get("ui/language", Translator.system_language()))

    @language.setter
    def language(self, code: str) -> None:
        self._s.setValue("ui/language", code)

    @property
    def theme(self) -> str:
        return str(self._get("ui/theme", "dark"))

    @theme.setter
    def theme(self, name: str) -> None:
        self._s.setValue("ui/theme", name)

    @property
    def backend(self) -> Backend:
        try:
            return Backend(str(self._get("connection/backend", Backend.SERIAL.value)))
        except ValueError:
            return Backend.SERIAL  # also migrates the removed pyvisa-py choice

    @backend.setter
    def backend(self, backend: Backend) -> None:
        self._s.setValue("connection/backend", backend.value)

    @property
    def resource(self) -> str:
        return str(self._get("connection/resource", ""))

    @resource.setter
    def resource(self, resource: str) -> None:
        self._s.setValue("connection/resource", resource)

    @property
    def serial(self) -> SerialSettings:
        try:
            return SerialSettings.from_dict(json.loads(str(self._get("connection/serial", "{}"))))
        except json.JSONDecodeError:
            return SerialSettings()

    @serial.setter
    def serial(self, settings: SerialSettings) -> None:
        self._s.setValue("connection/serial", json.dumps(settings.to_dict()))

    @property
    def geometry(self) -> QByteArray | None:
        value = self._s.value("ui/geometry")
        return value if isinstance(value, QByteArray) else None

    @geometry.setter
    def geometry(self, data: QByteArray) -> None:
        self._s.setValue("ui/geometry", data)
