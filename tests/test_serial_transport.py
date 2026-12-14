"""Direct serial transport, tested with pyserial's loop:// port (what is sent comes back)."""

import pytest

from hp33120a.core.transport import SerialSettings, SerialTransport


@pytest.fixture
def loop():
    t = SerialTransport("loop://", SerialSettings(timeout_ms=200, write_delay_ms=0))
    yield t
    t.close()


def test_query_reads_one_line(loop):
    assert loop.query("*IDN?") == "*IDN?"  # the loopback echoes the command


def test_query_timeout_without_answer(loop, monkeypatch):
    monkeypatch.setattr(loop, "_send", lambda command: None)  # instrument stays silent
    with pytest.raises(TimeoutError, match="within 200 ms"):
        loop.query("*IDN?")


def test_long_timeout_is_restored(loop):
    loop.write("DATA VOLATILE,0,1", timeout_ms=5000)
    assert loop._serial.timeout == pytest.approx(0.2)
    assert loop.query("ECHO?", timeout_ms=1000) == "DATA VOLATILE,0,1"
