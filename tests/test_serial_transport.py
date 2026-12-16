"""Direct serial transport, tested with pyserial's loop:// port (what is sent comes back)."""

import time
from collections.abc import Iterator

import pytest

from hp33120a.core.transport import (
    Backend,
    SerialSettings,
    SerialTransport,
    discover_ports,
    is_usb_adapter,
)


def silent_send(_command: str) -> None:
    """Stands in for SerialTransport._send: the instrument stays silent."""


@pytest.fixture(name="loop")
def make_loop() -> Iterator[SerialTransport]:
    t = SerialTransport("loop://", SerialSettings(timeout_ms=200, write_delay_ms=0))
    yield t
    t.close()


def test_query_reads_one_line(loop: SerialTransport) -> None:
    assert loop.query("*IDN?") == "*IDN?"  # the loopback echoes the command


def test_query_timeout_without_answer(
    loop: SerialTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(loop, "_send", silent_send)  # instrument stays silent
    with pytest.raises(TimeoutError, match="within 200 ms"):
        loop.query("*IDN?")


def test_long_timeout_is_restored(
    loop: SerialTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop.write("DATA VOLATILE,0,1", timeout_ms=5000)
    assert loop.query("ECHO?", timeout_ms=1000) == "DATA VOLATILE,0,1"
    # the default 200 ms timeout is back in force: a silent instrument is given up on quickly
    loop.flush_input()
    monkeypatch.setattr(loop, "_send", silent_send)
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="within 200 ms"):
        loop.query("*IDN?")
    assert time.monotonic() - started < 2.0


@pytest.mark.parametrize(
    ("description", "manufacturer", "hwid", "vid"),
    [
        ("USB Serial Port (COM3)", "FTDI", "USB VID:PID=0403:6001", 0x0403),  # FTDI
        ("USB-SERIAL CH340 (COM4)", "wch.cn", "USB VID:PID=1A86:7523", 0x1A86),  # CH340
        (
            "Silicon Labs CP210x USB to UART Bridge",
            None,
            "USB VID:PID=10C4:EA60",
            0x10C4,
        ),  # CP210x
        (
            "Prolific USB-to-Serial Comm Port",
            "Prolific",
            "USB VID:PID=067B:2303",
            0x067B,
        ),  # ATEN UC232A
        ("Unknown device", None, "n/a", 0x1234),  # any USB vendor id
        ("FTDI cable", None, "n/a", None),  # name only
    ],
)
def test_usb_adapters_are_recognised(
    description: str, manufacturer: str | None, hwid: str, vid: int | None
) -> None:
    assert is_usb_adapter(description, manufacturer, hwid, vid)


@pytest.mark.parametrize(
    ("description", "hwid"),
    [
        ("Communications Port (COM1)", "ACPI\\PNP0501\\0"),
        ("Standard Serial over Bluetooth link (COM5)", "BTHENUM\\{00001101}"),
    ],
)
def test_builtin_and_bluetooth_ports_are_not_adapters(
    description: str, hwid: str
) -> None:
    assert not is_usb_adapter(description, None, hwid, None)


def test_discover_ports_stars_every_usb_adapter_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from serial.tools import list_ports

    def port(device: str, description: str, vid: int | None) -> SimpleNamespace:
        return SimpleNamespace(
            device=device,
            description=description,
            manufacturer=None,
            hwid="USB" if vid else "ACPI",
            vid=vid,
        )

    monkeypatch.setattr(
        list_ports,
        "comports",
        lambda: [
            port("COM1", "Communications Port", None),
            port("COM12", "USB Serial Port", 0x0403),
            port("COM3", "Some CH340 cable", 0x1A86),
        ],
    )
    ports = discover_ports(Backend.SERIAL)
    assert [(p.resource, p.is_adapter) for p in ports] == [
        ("COM3", True),
        ("COM12", True),
        ("COM1", False),
    ]
