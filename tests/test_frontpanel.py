"""Front panel model: key sequences from the HP 33120A User's Guide, run against the simulator."""

import math
from typing import Any, NamedTuple

import pytest

from hp33120a.core.frontpanel import Key as K, FrontPanel, layout, FREQ_SCALES, Job, Done, Fail
from hp33120a.core.instrument import HP33120A, Modulation, Shape, TriggerSource, VoltageUnit
from hp33120a.core.simulator import SimulatedTransport


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class Rig(NamedTuple):
    panel: FrontPanel
    dev: HP33120A
    clock: Clock


@pytest.fixture(name="rig")
def make_rig() -> Rig:
    """(panel, device, clock): jobs run synchronously on a simulated instrument."""
    dev = HP33120A(SimulatedTransport(latency_s=0))
    clock = Clock()

    def send(fn: Job, done: Done | None, fail: Fail | None, _description: str = "") -> None:
        try:
            result = fn(dev)
        except (OSError, ValueError) as exc:        # pragma: no cover - would be a test failure anyway
            if fail:
                fail(exc)
            return
        if done:
            done(result)

    panel = FrontPanel(send, clock)
    dev.initialize()
    panel.set_remote(True)
    panel.load_state(dev.read_state())
    return Rig(panel, dev, clock)


def press(panel: FrontPanel, *keys: K) -> None:
    for key in keys:
        panel.press(key)


def text(panel: FrontPanel) -> str:
    return panel.display().text


def test_power_on_display_and_annunciators(rig: Rig) -> None:
    panel, _, _ = rig
    d = panel.display()
    assert d.text == "1.000,000,0 KHz"
    assert d.wave == "SIN"
    assert "Rmt" in d.annunciators
    assert "Offset" not in d.annunciators


def test_layout_matches_the_guide():
    def fmt(v: float, **kw: Any) -> str:
        base: dict[str, Any] = dict(scales=FREQ_SCALES, digits=8, decimals=0, signed=False, prefix="", suffix="",
                                    comma=True)
        return layout(v, **{**base, **kw}).text

    assert fmt(15e6) == "15.000,000 MHz"
    assert fmt(1.2e6) == "1.200,000,0 MHz"
    assert fmt(15e6, comma=False) == "15.000000 MHz"
    assert fmt(999.999999) == "1.000,000,0 KHz"        # rounds up into the next range
    assert fmt(500.0, digits=4) == "500.0 Hz"
    assert layout(4, scales=(), digits=5, decimals=0, signed=False, prefix="", suffix="CYC", comma=True).text == "00004 CYC"
    assert layout(80, scales=(), digits=3, decimals=0, signed=False, prefix="", suffix="% DEPTH", comma=True).text == "080 % DEPTH"


def test_set_frequency_with_number_entry(rig: Rig) -> None:
    """Quick start: Freq, Enter Number 1 . 2, MHz."""
    panel, dev, _ = rig
    press(panel, K.FREQ)
    assert panel.display().cursor is not None                       # a digit flashes
    press(panel, K.ENTER_NUMBER)
    d = panel.display()
    assert d.text == "ENTER NUM"
    assert d.flash_text
    assert "Num" in d.annunciators
    press(panel, K.SINE, K.ENTER_NUMBER, K.SQUARE)                  # 1 . 2
    assert text(panel) == "1.2"
    press(panel, K.UP)                                              # MHz
    assert dev.get_frequency() == pytest.approx(1.2e6)
    assert text(panel) == "1.200,000,0 MHz"


def test_amplitude_in_vrms_with_shift_for_milli(rig: Rig) -> None:
    """Quick start: Ampl, Enter Number 5 0, Shift, kHz/m Vrms -> 50 mVrms."""
    panel, dev, _ = rig
    press(panel, K.AMPL, K.ENTER_NUMBER, K.NOISE, K.RECALL, K.SHIFT, K.DOWN)
    assert dev.get_voltage_unit() is VoltageUnit.VRMS
    assert dev.get_amplitude() == pytest.approx(0.05)
    assert text(panel) == "50.00 mVRMS"


def test_unit_conversion_without_a_number(rig: Rig) -> None:
    """2 Vpp -> Enter Number, Vrms: 707.1 mVrms."""
    panel, dev, _ = rig
    dev.set_amplitude(2.0)
    panel.load_state(dev.read_state())
    press(panel, K.AMPL, K.ENTER_NUMBER, K.DOWN)
    assert text(panel) == "707.1 mVRMS"


def test_offset_negative_millivolts(rig: Rig) -> None:
    """Offset, Enter Number +/- 1 . 5, mV -> -1.5 mV."""
    panel, dev, _ = rig
    press(panel, K.OFFSET, K.ENTER_NUMBER, K.ARB, K.SINE, K.ENTER_NUMBER, K.NOISE, K.SHIFT, K.DOWN)
    assert dev.get_offset() == pytest.approx(-1.5e-3)
    assert "Offset" in panel.display().annunciators
    assert text(panel) == "-1.500 mVDC"


def test_duty_cycle_needs_square_and_enter(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.SHIFT, K.OFFSET)
    assert text(panel) == "SQUARE ONLY"
    press(panel, K.SQUARE, K.SHIFT, K.OFFSET)
    assert text(panel) == "50 % DUTY"
    press(panel, K.ENTER_NUMBER, K.RAMP, K.NOISE, K.ENTER)           # 4 5
    assert dev.get_duty_cycle() == 45.0
    assert text(panel) == "45 % DUTY"


def test_knob_and_arrows_edit_the_flashing_digit(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.FREQ)
    assert panel.display().cursor == (10, 11)                        # last digit: 0.0001 Hz
    panel.turn(2)
    assert dev.get_frequency() == pytest.approx(1000.0002, abs=1e-9)
    press(panel, K.LEFT, K.LEFT, K.LEFT, K.LEFT)                     # cursor onto the 1 Hz digit
    press(panel, K.UP)
    assert dev.get_frequency() == pytest.approx(1001.0002, abs=1e-9)
    press(panel, K.DOWN, K.DOWN)
    assert dev.get_frequency() == pytest.approx(999.0002, abs=1e-9)  # borrows from the kHz digit
    assert text(panel) == "999.000,20 Hz"
    press(panel, K.LEFT, K.LEFT, K.LEFT)                             # walk off the left: no digit flashes
    assert panel.display().cursor is None
    press(panel, K.LEFT)                                             # ... and it wraps to the last digit
    assert panel.display().cursor == (9, 10)


def test_limits_flash_max_value(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.FREQ, K.ENTER_NUMBER, K.SINE, K.NOISE, K.UP)      # 1 5 MHz
    assert dev.get_frequency() == 15e6
    press(panel, K.FREQ)
    panel.turn(1)                                                    # one more Hz is too much
    assert text(panel) == "MAX VALUE"
    assert dev.get_frequency() == 15e6


def test_function_change_adjusts_frequency(rig: Rig) -> None:
    panel, dev, _ = rig
    dev.set_frequency(1e6)
    panel.load_state(dev.read_state())
    press(panel, K.TRIANGLE)
    assert text(panel) == "FREQ LIMIT"
    assert dev.get_shape() is Shape.TRIANGLE
    assert panel.state.frequency == 100e3
    assert dev.get_frequency() == 100e3


def test_modulation_keys_and_recall_menu(rig: Rig) -> None:
    """Shift AM, then Shift Recall Menu goes straight to 1: AM SHAPE."""
    panel, dev, _ = rig
    press(panel, K.SHIFT, K.SINE)
    assert dev.get_am_enabled()
    assert "AM" in panel.display().annunciators
    press(panel, K.SHIFT, K.LEFT)
    assert text(panel) == "1: AM SHAPE"
    press(panel, K.DOWN)
    assert text(panel) == "SINE"
    assert "AM" in panel.display().flashing
    press(panel, K.RIGHT, K.ENTER)
    assert text(panel) == "ENTERED"
    assert dev.query_text("AM:INT:FUNC?").startswith("SQU")
    press(panel, K.SHIFT, K.SINE)                                    # same key again: off
    assert not dev.get_am_enabled()
    press(panel, K.SHIFT, K.NOISE)
    assert dev.get_sweep_enabled()
    press(panel, K.NOISE)                                            # a function key leaves modulation
    assert not dev.get_sweep_enabled()
    assert dev.get_shape() is Shape.NOISE
    press(panel, K.SHIFT, K.SINE)
    assert text(panel) == "NOT ALLOWED"
    assert not dev.get_am_enabled()


def test_am_modulating_frequency_and_depth(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.SHIFT, K.SINE, K.SHIFT, K.FREQ)
    assert text(panel).startswith("MOD ")
    assert "AM" in panel.display().flashing
    press(panel, K.ENTER_NUMBER, K.SQUARE, K.RECALL, K.RECALL, K.RIGHT)    # 2 0 0 Hz
    assert dev.get_am_frequency() == 200.0
    assert text(panel) == "MOD 200.0 Hz"
    press(panel, K.SHIFT, K.AMPL)
    assert text(panel) == "100 % DEPTH"
    press(panel, K.ENTER_NUMBER, K.OFFSET, K.RECALL, K.ENTER)       # 8 0
    assert dev.get_am_depth() == 80.0
    assert text(panel) == "080 % DEPTH"


def test_burst_count_menu_example(rig: Rig) -> None:
    """Menu example 3: MOD MENU > 4: BURST CNT > 00001 CYC > edit last digit up to 4."""
    panel, dev, _ = rig
    press(panel, K.SHIFT, K.ENTER)
    assert text(panel) == "A: MOD MENU"
    press(panel, K.DOWN, K.RIGHT, K.RIGHT, K.RIGHT)
    assert text(panel) == "4: BURST CNT"
    press(panel, K.DOWN)
    d = panel.display()
    assert d.text == "<00001 CYC"   # flashing "<"
    assert d.cursor == (0, 1)
    assert "Burst" in d.flashing
    press(panel, K.LEFT)                                             # wraps to the CYC unit
    press(panel, K.LEFT)                                             # ... then to the last digit
    press(panel, K.UP, K.UP, K.UP)
    assert text(panel) == "<00004 CYC"
    press(panel, K.ENTER)
    assert text(panel) == "ENTERED"
    assert dev.get_burst_cycles() == 4
    assert panel.menu is None


def test_burst_infinite_with_cyc_unit(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.SHIFT, K.ENTER, K.DOWN, K.RIGHT, K.RIGHT, K.RIGHT, K.DOWN, K.LEFT, K.DOWN)
    assert text(panel).endswith("INFINITE")
    press(panel, K.ENTER)
    assert dev.get_burst_cycles() is None


def test_sys_menu_output_termination(rig: Rig) -> None:
    """To select the output termination: MOD MENU > D: SYS MENU > 1: OUT TERM > HIGH Z."""
    panel, dev, _ = rig
    press(panel, K.SHIFT, K.ENTER, K.RIGHT, K.RIGHT, K.RIGHT)
    assert text(panel) == "D: SYS MENU"
    press(panel, K.DOWN)
    assert text(panel) == "1: OUT TERM"
    press(panel, K.DOWN)
    assert text(panel) == "50 OHM"
    press(panel, K.RIGHT)
    assert text(panel) == "HIGH Z"
    press(panel, K.ENTER)
    assert math.isinf(dev.get_output_load())


def test_menu_messages(rig: Rig) -> None:
    panel, _, _ = rig
    press(panel, K.SHIFT, K.ENTER, K.UP)
    assert text(panel) == "TOP OF MENU"
    press(panel, K.DOWN, K.DOWN, K.DOWN)
    assert text(panel) == "MENU BOTTOM"
    press(panel, K.SHIFT, K.ENTER)
    assert text(panel) == "EXITING"
    assert panel.menu is None


def test_store_and_recall_state(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.SQUARE, K.SHIFT, K.RECALL)
    assert text(panel) == "STORE 1"
    press(panel, K.UP)
    assert text(panel) == "STORE 2"
    press(panel, K.ENTER)
    press(panel, K.SINE)
    assert dev.get_shape() is Shape.SINE
    press(panel, K.RECALL, K.UP)
    assert text(panel) == "RECALL 2"
    press(panel, K.ENTER)
    assert dev.get_shape() is Shape.SQUARE
    assert panel.state.shape is Shape.SQUARE                         # mirror refreshed from the instrument


def test_arb_list_and_arb_key(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.SHIFT, K.ARB)
    assert text(panel) == "SINC"
    press(panel, K.RIGHT, K.RIGHT)
    assert text(panel) == "EXP_RISE"
    press(panel, K.ENTER)
    assert dev.get_shape() is Shape.USER
    assert dev.get_selected_arb() == "EXP_RISE"
    assert "Arb" in panel.display().annunciators
    press(panel, K.SINE, K.ARB)                                      # the Arb key replays the selection
    assert dev.get_shape() is Shape.USER


def test_dc_volts_by_long_press(rig: Rig) -> None:
    panel, dev, clock = rig
    panel.press(K.OFFSET, long=True)
    assert dev.get_shape() is Shape.DC
    assert text(panel) == "DCV"
    clock.now = 3.0
    panel.tick()
    assert text(panel) == "+0.000 VDC"
    assert "Offset" in panel.display().annunciators


def test_single_and_internal_trigger(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.SINGLE)                                           # ignored without burst / sweep
    assert panel.state.trigger_source is TriggerSource.IMMEDIATE
    press(panel, K.SHIFT, K.RAMP)                                    # burst
    press(panel, K.SINGLE)
    assert dev.get_trigger_source() is TriggerSource.BUS
    assert "Trig" in panel.display().annunciators
    press(panel, K.SHIFT, K.SINGLE)
    assert dev.get_trigger_source() is TriggerSource.IMMEDIATE


def test_messages_and_timed_views_expire(rig: Rig) -> None:
    panel, _, clock = rig
    press(panel, K.SQUARE, K.SHIFT, K.OFFSET)
    assert text(panel) == "50 % DUTY"
    clock.now = 11.0
    panel.tick()
    assert text(panel) == "1.000,000,0 KHz"
    press(panel, K.SINE, K.SHIFT, K.OFFSET)
    assert text(panel) == "SQUARE ONLY"
    clock.now = 20.0
    panel.tick()
    assert text(panel) == "1.000,000,0 KHz"


def test_cancel_and_shift_toggle(rig: Rig) -> None:
    panel, _, _ = rig
    press(panel, K.SHIFT)
    assert "Shift" in panel.display().annunciators
    press(panel, K.SHIFT)
    assert "Shift" not in panel.display().annunciators
    press(panel, K.FREQ, K.ENTER_NUMBER, K.SINE, K.SHIFT, K.ENTER_NUMBER)    # Shift Cancel
    assert panel.num is None
    assert "Num" not in panel.display().annunciators


def test_back_space_in_number_mode(rig: Rig) -> None:
    panel, _, _ = rig
    press(panel, K.FREQ, K.ENTER_NUMBER, K.SINE, K.SQUARE, K.LEFT)
    assert text(panel) == "1"


def test_error_annunciator_and_error_menu(rig: Rig) -> None:
    from hp33120a.core.instrument import InstrumentErrorEntry
    panel, _, _ = rig
    panel.push_errors([InstrumentErrorEntry(-113, "Undefined header")])
    assert "ERROR" in panel.display().annunciators
    press(panel, K.SHIFT, K.LEFT)                                    # Recall Menu reads the errors
    assert text(panel) == "ERR 1: -113"
    press(panel, K.SHIFT, K.ENTER)
    assert not panel.errors
    assert "ERROR" not in panel.display().annunciators


def test_local_and_disconnected(rig: Rig) -> None:
    panel, _, _ = rig
    panel.press(K.SHIFT, long=True)
    assert panel.local
    assert "Rmt" not in panel.display().annunciators
    press(panel, K.SQUARE)                                           # keys are dead while local
    assert panel.state.shape is Shape.SINE
    panel.go_remote()
    press(panel, K.SQUARE)
    assert panel.state.shape is Shape.SQUARE
    panel.set_remote(False)
    assert panel.display().off
    assert panel.display().text == "DISCONNECTED"


def test_noise_shows_amplitude_and_modulation_flags(rig: Rig) -> None:
    panel, dev, _ = rig
    press(panel, K.NOISE)
    assert text(panel).endswith("mVPP")
    assert dev.query_text("FUNC:SHAP?").startswith("NOIS")
    assert panel.state.active_modulation is Modulation.NONE
