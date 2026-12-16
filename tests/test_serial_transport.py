"""Direct serial transport, tested with pyserial's loop:// port (what is sent comes back)."""

import time
from collections.abc import Iterator

import pytest

from hp33120a.core.transport import SerialSettings, SerialTransport


def silent_send(_command: str) -> None:
    """Stands in for SerialTransport._send: the instrument stays silent."""


@pytest.fixture(name="loop")
def make_loop() -> Iterator[SerialTransport]:
    t = SerialTransport("loop://", SerialSettings(timeout_ms=200, write_delay_ms=0))
    yield t
    t.close()


def test_query_reads_one_line(loop: SerialTransport) -> None:
    assert loop.query("*IDN?") == "*IDN?"  # the loopback echoes the command


def test_query_timeout_without_answer(loop: SerialTransport, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop, "_send", silent_send)  # instrument stays silent
    with pytest.raises(TimeoutError, match="within 200 ms"):
        loop.query("*IDN?")


def test_long_timeout_is_restored(loop: SerialTransport, monkeypatch: pytest.MonkeyPatch) -> None:
    loop.write("DATA VOLATILE,0,1", timeout_ms=5000)
    assert loop.query("ECHO?", timeout_ms=1000) == "DATA VOLATILE,0,1"
    # the default 200 ms timeout is back in force: a silent instrument is given up on quickly
    loop.flush_input()
    monkeypatch.setattr(loop, "_send", silent_send)
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="within 200 ms"):
        loop.query("*IDN?")
    assert time.monotonic() - started < 2.0
