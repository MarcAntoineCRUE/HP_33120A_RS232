import math
from typing import NamedTuple

import pytest

from hp33120a.core.instrument import (
    HP33120A, IdnInfo, Modulation, Shape, SweepSpacing, TriggerSource, VoltageUnit,
)
from hp33120a.core.simulator import SimulatedTransport


MYWAVE = "MYWAVE"


class RecordingTransport:
    """Records writes and answers queries from a dict."""

    description = "fake"

    def __init__(self, answers: dict[str, str] | None = None) -> None:
        self.sent: list[str] = []
        self.timeouts: list[int | None] = []
        self.answers = answers or {}

    def write(self, command: str, timeout_ms: int | None = None) -> None:
        self.sent.append(command)
        self.timeouts.append(timeout_ms)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        self.write(command, timeout_ms)
        return self.answers.get(command, "0")

    def flush_input(self) -> None:
        """Nothing is buffered in this fake."""

    def close(self) -> None:
        """Nothing to release in this fake."""


class ScriptedTransport(RecordingTransport):
    """Answers every query with the next scripted reply, whatever the command."""

    def __init__(self, replies: list[str]) -> None:
        super().__init__()
        self._replies = iter(replies)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        self.write(command, timeout_ms)
        return next(self._replies)


class Fake(NamedTuple):
    transport: RecordingTransport
    dev: HP33120A


@pytest.fixture(name="fake")
def make_fake() -> Fake:
    t = RecordingTransport({"*IDN?": "HEWLETT-PACKARD,33120A,0,8.0-5.0-1.0", "*OPC?": "1"})
    return Fake(t, HP33120A(t))


def test_initialize_sends_remote_first(fake: Fake) -> None:
    t, dev = fake
    idn = dev.initialize()
    assert t.sent == ["", "SYST:REM", "*CLS", "*IDN?"]
    assert idn.is_33120a
    assert idn.firmware == "8.0-5.0-1.0"


def test_apply_formats_and_defaults(fake: Fake) -> None:
    t, dev = fake
    dev.apply(Shape.SINE, 1234567.891, 2.5, -0.25)
    dev.apply(Shape.NOISE, None, 1.0, 0.0)
    dev.apply(Shape.DC, None, None, 1.5)
    dev.apply(Shape.SQUARE)
    assert t.sent == ["APPL:SIN 1234567.891,2.5,-0.25", "APPL:NOIS DEF,1,0",
                      "APPL:DC DEF,DEF,1.5", "APPL:SQU"]


def test_setters(fake: Fake) -> None:
    t, dev = fake
    dev.set_output_load(math.inf)
    dev.set_output_load(50)
    dev.set_voltage_unit(VoltageUnit.DBM)
    dev.set_burst_cycles(None)
    dev.set_burst_cycles(10)
    dev.set_sweep_spacing(SweepSpacing.LOGARITHMIC)
    dev.set_trigger_source(TriggerSource.BUS)
    dev.show_text('Say "hi" to everyone')
    assert t.sent == ["OUTP:LOAD INF", "OUTP:LOAD 50", "VOLT:UNIT DBM", "BM:NCYC INF", "BM:NCYC 10",
                      "SWE:SPAC LOG", "TRIG:SOUR BUS", "DISP:TEXT \"Say 'hi' to \""]


def test_error_parsing() -> None:
    dev = HP33120A(ScriptedTransport(['-222,"Data out of range"', '+0,"No error"']))
    errors = dev.read_errors()
    assert len(errors) == 1
    assert errors[0].code == -222
    assert errors[0].message == "Data out of range"


def test_idn_parse_short() -> None:
    idn = IdnInfo.parse("ACME,X")
    assert idn.model == "X"
    assert not idn.is_33120a


# ---------------------------------------------------------------- simulator round trip
@pytest.fixture(name="sim")
def make_sim() -> HP33120A:
    return HP33120A(SimulatedTransport(latency_s=0))


def test_sim_read_state_defaults(sim: HP33120A) -> None:
    sim.initialize()
    state = sim.read_state()
    assert state.shape == Shape.SINE
    assert state.frequency == 1e3
    assert state.output_load == 50
    assert state.active_modulation == Modulation.NONE
    assert sim.read_errors() == []


def test_sim_apply_and_read_back(sim: HP33120A) -> None:
    sim.set_output_load(math.inf)
    sim.apply(Shape.SQUARE, 5e3, 3.0, -1.0)
    sim.set_duty_cycle(30)
    shape, freq, ampl, offs = sim.get_apply()
    assert (shape, freq, ampl, offs) == (Shape.SQUARE, 5e3, 3.0, -1.0)
    assert sim.get_output_load() == math.inf
    assert sim.get_duty_cycle() == 30


def test_sim_single_modulation(sim: HP33120A) -> None:
    sim.set_am_enabled(True)
    sim.set_fm_enabled(True)
    state = sim.read_state()
    assert state.fm_enabled
    assert not state.am_enabled
    sim.disable_modulation()
    assert sim.read_state().active_modulation == Modulation.NONE


def test_sim_reports_errors(sim: HP33120A) -> None:
    sim.set_frequency(99e6)
    sim.write("BOGUS:CMD 1")
    codes = [e.code for e in sim.read_errors()]
    assert codes == [-222, -113]


def test_sim_states_and_arbs(sim: HP33120A) -> None:
    sim.set_frequency(2e3)
    sim.save_state(1)
    sim.reset()
    assert sim.get_frequency() == 1e3
    sim.recall_state(1)
    assert sim.get_frequency() == 2e3
    sim.download_arb([0.0, 0.5, 1.0, 0.5, 0.0, -0.5, -1.0, -0.5])
    sim.copy_arb(MYWAVE)
    assert MYWAVE in sim.arb_catalog()
    assert sim.arb_free_slots() == 3
    sim.select_arb(MYWAVE)
    assert sim.get_shape() == Shape.USER
    assert sim.get_selected_arb() == MYWAVE
    with pytest.raises(ValueError):
        sim.download_arb([0.0] * 4)
