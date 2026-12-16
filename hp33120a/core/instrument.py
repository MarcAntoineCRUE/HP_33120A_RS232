"""HP 33120A driver: one method per SCPI feature, no GUI dependency.

Reference: HP 33120A User's Guide, chapter 4 "Remote Interface Reference".
All methods are blocking; the GUI calls them from the worker thread
(see ``controller.py``).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Sequence, TypeVar

from .transport import Transport

_E = TypeVar("_E", bound=StrEnum)

INF_RESPONSE = 9.9e37  # value returned by the instrument for "INFinity"


class Shape(StrEnum):
    SINE = "SIN"
    SQUARE = "SQU"
    TRIANGLE = "TRI"
    RAMP = "RAMP"
    NOISE = "NOIS"
    DC = "DC"
    USER = "USER"


class ModShape(StrEnum):
    """Internal modulating waveform for AM / FM."""

    SINE = "SIN"
    SQUARE = "SQU"
    TRIANGLE = "TRI"
    RAMP = "RAMP"
    NOISE = "NOIS"
    USER = "USER"


class VoltageUnit(StrEnum):
    VPP = "VPP"
    VRMS = "VRMS"
    DBM = "DBM"


class AmSource(StrEnum):
    BOTH = "BOTH"      # internal + external
    EXTERNAL = "EXT"


class Source(StrEnum):
    INTERNAL = "INT"
    EXTERNAL = "EXT"


class TriggerSource(StrEnum):
    IMMEDIATE = "IMM"
    EXTERNAL = "EXT"
    BUS = "BUS"


class SweepSpacing(StrEnum):
    LINEAR = "LIN"
    LOGARITHMIC = "LOG"


class Modulation(StrEnum):
    NONE = "NONE"
    AM = "AM"
    FM = "FM"
    FSK = "FSK"
    BURST = "BM"
    SWEEP = "SWE"


BUILTIN_ARBS = ("SINC", "NEG_RAMP", "EXP_RISE", "EXP_FALL", "CARDIAC")


class Limits:
    """Specification limits used by the GUI (the instrument still has the last word)."""

    FREQ_MIN = 100e-6
    FREQ_MAX = {
        Shape.SINE: 15e6,
        Shape.SQUARE: 15e6,
        Shape.TRIANGLE: 100e3,
        Shape.RAMP: 100e3,
        Shape.USER: 5e6,
        Shape.NOISE: 15e6,
        Shape.DC: 15e6,
    }
    AMPLITUDE_VPP_50 = (0.05, 10.0)
    AMPLITUDE_VPP_HIGHZ = (0.1, 20.0)
    OFFSET_50 = 5.0
    OFFSET_HIGHZ = 10.0
    DUTY = (20.0, 80.0)
    AM_DEPTH = (0.0, 120.0)
    AM_FREQ = (10e-3, 20e3)
    FM_DEVIATION = (10e-3, 7.5e6)
    FM_FREQ = (10e-3, 10e3)
    FSK_FREQ = (10e-3, 15e6)
    FSK_RATE = (10e-3, 50e3)
    BURST_CYCLES = (1, 50000)
    BURST_PHASE = (-360.0, 360.0)
    BURST_RATE = (10e-3, 50e3)
    SWEEP_FREQ = (10e-3, 15e6)
    SWEEP_TIME = (1e-3, 500.0)
    STATE_SLOTS = (1, 3)
    DISPLAY_TEXT_LEN = 12
    ARB_POINTS = (8, 16000)


@dataclass(frozen=True)
class IdnInfo:
    manufacturer: str
    model: str
    serial: str
    firmware: str
    raw: str

    @classmethod
    def parse(cls, response: str) -> "IdnInfo":
        parts = [p.strip() for p in response.split(",")]
        parts += [""] * (4 - len(parts))
        return cls(parts[0], parts[1], parts[2], ",".join(parts[3:]).strip(","), response)

    @property
    def is_33120a(self) -> bool:
        return "33120A" in self.model.upper()


@dataclass(frozen=True)
class InstrumentErrorEntry:
    code: int
    message: str

    def __str__(self) -> str:
        return f"{self.code:+d}, {self.message}"


@dataclass
class InstrumentState:
    """Snapshot of the main settings, used to refresh the GUI."""

    shape: Shape = Shape.SINE
    frequency: float = 1e3
    amplitude: float = 0.1
    offset: float = 0.0
    voltage_unit: VoltageUnit = VoltageUnit.VPP
    output_load: float = 50.0  # math.inf for High Z
    duty_cycle: float = 50.0
    sync: bool = True
    am_enabled: bool = False
    am_depth: float = 100.0
    am_shape: ModShape = ModShape.SINE
    am_frequency: float = 100.0
    am_source: AmSource = AmSource.BOTH
    fm_enabled: bool = False
    fm_deviation: float = 100.0
    fm_shape: ModShape = ModShape.SINE
    fm_frequency: float = 10.0
    fsk_enabled: bool = False
    fsk_frequency: float = 100.0
    fsk_rate: float = 10.0
    fsk_source: Source = Source.INTERNAL
    burst_enabled: bool = False
    burst_cycles: int | None = 1  # None means infinite
    burst_phase: float = 0.0
    burst_rate: float = 100.0
    burst_source: Source = Source.INTERNAL
    sweep_enabled: bool = False
    sweep_start: float = 100.0
    sweep_stop: float = 1e3
    sweep_spacing: SweepSpacing = SweepSpacing.LINEAR
    sweep_time: float = 1.0
    trigger_source: TriggerSource = TriggerSource.IMMEDIATE

    @property
    def active_modulation(self) -> Modulation:
        for flag, mod in (
            (self.am_enabled, Modulation.AM),
            (self.fm_enabled, Modulation.FM),
            (self.fsk_enabled, Modulation.FSK),
            (self.burst_enabled, Modulation.BURST),
            (self.sweep_enabled, Modulation.SWEEP),
        ):
            if flag:
                return mod
        return Modulation.NONE


# --------------------------------------------------------------------------- helpers
def _num(value: float) -> str:
    """Format a number for SCPI without losing resolution (10 significant digits)."""
    return format(float(value), ".10g")


def _to_float(response: str) -> float:
    return float(response.strip().strip('"'))


def _onoff(enabled: bool) -> str:
    return "ON" if enabled else "OFF"


def _enum(enum_cls: type[_E], response: str) -> _E:
    """Map an instrument response (short or long form) to an enum member."""
    text = response.strip().strip('"').upper()
    for member in enum_cls.__members__.values():
        if text == member.value or text.startswith(member.value):
            return member
    raise ValueError(f"Unexpected response {response!r} for {enum_cls.__name__}")


class HP33120A:
    """High level access to the HP / Agilent 33120A function generator."""

    def __init__(self, transport: Transport):
        self._t = transport

    @property
    def transport(self) -> Transport:
        return self._t

    # ------------------------------------------------------------------ low level
    def write(self, command: str, timeout_ms: int | None = None) -> None:
        self._t.write(command, timeout_ms)

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        return self._t.query(command, timeout_ms)

    def query_float(self, command: str) -> float:
        return _to_float(self.query(command))

    def query_bool(self, command: str) -> bool:
        return _to_float(self.query(command)) != 0

    def query_text(self, command: str) -> str:
        return self.query(command).strip().strip('"')

    def close(self) -> None:
        self._t.close()

    # ------------------------------------------------------------------ session / IEEE-488.2
    def initialize(self) -> IdnInfo:
        """Prepare the RS-232 session: flush, remote mode, clear status, identify."""
        self._t.flush_input()
        self.write("")          # terminates any partial command left in the instrument
        self.remote()           # mandatory on RS-232
        self.clear_status()
        return self.identify()

    def identify(self) -> IdnInfo:
        return IdnInfo.parse(self.query("*IDN?"))

    def reset(self) -> None:
        self.write("*RST")
        self.wait_complete(15000)

    def clear_status(self) -> None:
        self.write("*CLS")

    def wait_complete(self, timeout_ms: int = 10000) -> bool:
        return self.query("*OPC?", timeout_ms).strip() in ("1", "+1")

    def self_test(self) -> bool:
        """Run the internal self-test (about 5 s). True when it passed."""
        return int(_to_float(self.query("*TST?", 60000))) == 0

    def scpi_version(self) -> str:
        return self.query("SYST:VERS?")

    def read_error(self) -> InstrumentErrorEntry:
        response = self.query("SYST:ERR?")
        code, _, message = response.partition(",")
        try:
            value = int(float(code))
        except ValueError:
            value = -1
            message = response
        return InstrumentErrorEntry(value, message.strip().strip('"'))

    def read_errors(self, max_count: int = 30) -> list[InstrumentErrorEntry]:
        """Empty the error queue (max 20 entries in the instrument)."""
        errors: list[InstrumentErrorEntry] = []
        for _ in range(max_count):
            entry = self.read_error()
            if entry.code == 0:
                break
            errors.append(entry)
        return errors

    def beep(self) -> None:
        self.write("SYST:BEEP")

    def remote(self) -> None:
        self.write("SYST:REM")

    def local(self) -> None:
        self.write("SYST:LOC")

    def remote_lock(self) -> None:
        self.write("SYST:RWL")

    # ------------------------------------------------------------------ display
    def set_display_enabled(self, enabled: bool) -> None:
        self.write(f"DISP {_onoff(enabled)}")

    def is_display_enabled(self) -> bool:
        return self.query_bool("DISP?")

    def show_text(self, text: str) -> None:
        clean = text.replace('"', "'")[: Limits.DISPLAY_TEXT_LEN]
        self.write(f'DISP:TEXT "{clean}"')

    def clear_text(self) -> None:
        self.write("DISP:TEXT:CLE")

    # ------------------------------------------------------------------ output waveform
    def apply(self, shape: Shape, frequency: float | None = None,
              amplitude: float | None = None, offset: float | None = None) -> None:
        """APPLy command: shape + frequency + amplitude + offset in one go. None = DEFault."""
        args = ["DEF" if v is None else _num(v) for v in (frequency, amplitude, offset)]
        while args and args[-1] == "DEF":
            args.pop()
        command = f"APPL:{Shape(shape).value}"
        if args:
            command += " " + ",".join(args)
        self.write(command)

    def get_apply(self) -> tuple[Shape, float, float, float]:
        """Return (shape, frequency, amplitude, offset) using ``APPL?``."""
        text = self.query_text("APPL?")
        shape_text, _, values = text.partition(" ")
        numbers = [float(v) for v in values.split(",") if v.strip()]
        numbers += [0.0] * (3 - len(numbers))
        return _enum(Shape, shape_text), numbers[0], numbers[1], numbers[2]

    def set_shape(self, shape: Shape) -> None:
        self.write(f"FUNC:SHAP {Shape(shape).value}")

    def get_shape(self) -> Shape:
        return _enum(Shape, self.query("FUNC:SHAP?"))

    def set_frequency(self, hz: float) -> None:
        self.write(f"FREQ {_num(hz)}")

    def get_frequency(self) -> float:
        return self.query_float("FREQ?")

    def set_amplitude(self, value: float) -> None:
        self.write(f"VOLT {_num(value)}")

    def get_amplitude(self) -> float:
        return self.query_float("VOLT?")

    def set_offset(self, volts: float) -> None:
        self.write(f"VOLT:OFFS {_num(volts)}")

    def get_offset(self) -> float:
        return self.query_float("VOLT:OFFS?")

    def set_voltage_unit(self, unit: VoltageUnit) -> None:
        self.write(f"VOLT:UNIT {VoltageUnit(unit).value}")

    def get_voltage_unit(self) -> VoltageUnit:
        return _enum(VoltageUnit, self.query("VOLT:UNIT?"))

    def set_output_load(self, ohms: float) -> None:
        """50 or math.inf (High Z). Only changes the displayed / computed amplitude."""
        self.write("OUTP:LOAD INF" if math.isinf(ohms) or ohms >= 1e30 else "OUTP:LOAD 50")

    def get_output_load(self) -> float:
        value = self.query_float("OUTP:LOAD?")
        return math.inf if value >= 1e30 else value

    def set_duty_cycle(self, percent: float) -> None:
        self.write(f"FUNC:SQU:DCYC {_num(percent)}")

    def get_duty_cycle(self) -> float:
        return self.query_float("FUNC:SQU:DCYC?")

    def set_sync(self, enabled: bool) -> None:
        self.write(f"OUTP:SYNC {_onoff(enabled)}")

    def get_sync(self) -> bool:
        return self.query_bool("OUTP:SYNC?")

    # ------------------------------------------------------------------ AM
    def set_am_enabled(self, enabled: bool) -> None:
        self.write(f"AM:STAT {_onoff(enabled)}")

    def get_am_enabled(self) -> bool:
        return self.query_bool("AM:STAT?")

    def set_am_depth(self, percent: float) -> None:
        self.write(f"AM:DEPT {_num(percent)}")

    def get_am_depth(self) -> float:
        return self.query_float("AM:DEPT?")

    def set_am_shape(self, shape: ModShape) -> None:
        self.write(f"AM:INT:FUNC {ModShape(shape).value}")

    def get_am_shape(self) -> ModShape:
        return _enum(ModShape, self.query("AM:INT:FUNC?"))

    def set_am_frequency(self, hz: float) -> None:
        self.write(f"AM:INT:FREQ {_num(hz)}")

    def get_am_frequency(self) -> float:
        return self.query_float("AM:INT:FREQ?")

    def set_am_source(self, source: AmSource) -> None:
        self.write(f"AM:SOUR {AmSource(source).value}")

    def get_am_source(self) -> AmSource:
        return _enum(AmSource, self.query("AM:SOUR?"))

    # ------------------------------------------------------------------ FM
    def set_fm_enabled(self, enabled: bool) -> None:
        self.write(f"FM:STAT {_onoff(enabled)}")

    def get_fm_enabled(self) -> bool:
        return self.query_bool("FM:STAT?")

    def set_fm_deviation(self, hz: float) -> None:
        self.write(f"FM:DEV {_num(hz)}")

    def get_fm_deviation(self) -> float:
        return self.query_float("FM:DEV?")

    def set_fm_shape(self, shape: ModShape) -> None:
        self.write(f"FM:INT:FUNC {ModShape(shape).value}")

    def get_fm_shape(self) -> ModShape:
        return _enum(ModShape, self.query("FM:INT:FUNC?"))

    def set_fm_frequency(self, hz: float) -> None:
        self.write(f"FM:INT:FREQ {_num(hz)}")

    def get_fm_frequency(self) -> float:
        return self.query_float("FM:INT:FREQ?")

    # ------------------------------------------------------------------ FSK
    def set_fsk_enabled(self, enabled: bool) -> None:
        self.write(f"FSK:STAT {_onoff(enabled)}")

    def get_fsk_enabled(self) -> bool:
        return self.query_bool("FSK:STAT?")

    def set_fsk_frequency(self, hz: float) -> None:
        self.write(f"FSK:FREQ {_num(hz)}")

    def get_fsk_frequency(self) -> float:
        return self.query_float("FSK:FREQ?")

    def set_fsk_rate(self, hz: float) -> None:
        self.write(f"FSK:INT:RATE {_num(hz)}")

    def get_fsk_rate(self) -> float:
        return self.query_float("FSK:INT:RATE?")

    def set_fsk_source(self, source: Source) -> None:
        self.write(f"FSK:SOUR {Source(source).value}")

    def get_fsk_source(self) -> Source:
        return _enum(Source, self.query("FSK:SOUR?"))

    # ------------------------------------------------------------------ Burst
    def set_burst_enabled(self, enabled: bool) -> None:
        self.write(f"BM:STAT {_onoff(enabled)}")

    def get_burst_enabled(self) -> bool:
        return self.query_bool("BM:STAT?")

    def set_burst_cycles(self, cycles: int | None) -> None:
        """Number of cycles per burst, None for infinite."""
        self.write("BM:NCYC INF" if cycles is None else f"BM:NCYC {int(cycles)}")

    def get_burst_cycles(self) -> int | None:
        value = self.query_float("BM:NCYC?")
        return None if value >= 1e30 else int(round(value))

    def set_burst_phase(self, degrees: float) -> None:
        self.write(f"BM:PHAS {_num(degrees)}")

    def get_burst_phase(self) -> float:
        return self.query_float("BM:PHAS?")

    def set_burst_rate(self, hz: float) -> None:
        self.write(f"BM:INT:RATE {_num(hz)}")

    def get_burst_rate(self) -> float:
        return self.query_float("BM:INT:RATE?")

    def set_burst_source(self, source: Source) -> None:
        self.write(f"BM:SOUR {Source(source).value}")

    def get_burst_source(self) -> Source:
        return _enum(Source, self.query("BM:SOUR?"))

    # ------------------------------------------------------------------ Sweep
    def set_sweep_enabled(self, enabled: bool) -> None:
        self.write(f"SWE:STAT {_onoff(enabled)}")

    def get_sweep_enabled(self) -> bool:
        return self.query_bool("SWE:STAT?")

    def set_sweep_start(self, hz: float) -> None:
        self.write(f"FREQ:STAR {_num(hz)}")

    def get_sweep_start(self) -> float:
        return self.query_float("FREQ:STAR?")

    def set_sweep_stop(self, hz: float) -> None:
        self.write(f"FREQ:STOP {_num(hz)}")

    def get_sweep_stop(self) -> float:
        return self.query_float("FREQ:STOP?")

    def set_sweep_spacing(self, spacing: SweepSpacing) -> None:
        self.write(f"SWE:SPAC {SweepSpacing(spacing).value}")

    def get_sweep_spacing(self) -> SweepSpacing:
        return _enum(SweepSpacing, self.query("SWE:SPAC?"))

    def set_sweep_time(self, seconds: float) -> None:
        self.write(f"SWE:TIME {_num(seconds)}")

    def get_sweep_time(self) -> float:
        return self.query_float("SWE:TIME?")

    def disable_modulation(self) -> None:
        for prefix in ("AM", "FM", "FSK", "BM", "SWE"):
            self.write(f"{prefix}:STAT OFF")

    # ------------------------------------------------------------------ Trigger
    def set_trigger_source(self, source: TriggerSource) -> None:
        self.write(f"TRIG:SOUR {TriggerSource(source).value}")

    def get_trigger_source(self) -> TriggerSource:
        return _enum(TriggerSource, self.query("TRIG:SOUR?"))

    def trigger(self) -> None:
        """Software trigger, used when the trigger source is BUS."""
        self.write("*TRG")

    # ------------------------------------------------------------------ Stored states
    def save_state(self, slot: int) -> None:
        self.write(f"*SAV {int(slot)}")

    def recall_state(self, slot: int) -> None:
        """Slot 0 is the state at power-down, 1..3 are user slots."""
        self.write(f"*RCL {int(slot)}")
        self.wait_complete()

    def delete_state(self, slot: int) -> None:
        self.write(f"MEM:STAT:DEL {int(slot)}")

    # ------------------------------------------------------------------ Arbitrary waveforms
    @staticmethod
    def _parse_names(response: str) -> list[str]:
        return [n for n in re.findall(r'"([^"]*)"', response) if n]

    def arb_catalog(self) -> list[str]:
        """All waveforms that can be selected (built-in, volatile, user)."""
        return self._parse_names(self.query("DATA:CAT?"))

    def arb_user_catalog(self) -> list[str]:
        return self._parse_names(self.query("DATA:NVOL:CAT?"))

    def arb_free_slots(self) -> int:
        return int(_to_float(self.query("DATA:NVOL:FREE?")))

    def select_arb(self, name: str) -> None:
        """Select an arbitrary waveform and output it."""
        self.write(f"FUNC:USER {name}")
        self.set_shape(Shape.USER)

    def get_selected_arb(self) -> str:
        return self.query_text("FUNC:USER?")

    def delete_arb(self, name: str) -> None:
        self.write(f"DATA:DEL {name}")

    def download_arb(self, points: Sequence[float]) -> None:
        """Load normalized points (-1 ... +1) into volatile memory (slow over RS-232)."""
        if not Limits.ARB_POINTS[0] <= len(points) <= Limits.ARB_POINTS[1]:
            raise ValueError(f"An arbitrary waveform needs {Limits.ARB_POINTS} points")
        data = ",".join(format(max(-1.0, min(1.0, p)), ".4f") for p in points)
        command = f"DATA VOLATILE,{data}"
        # 10 bits per character at the configured baud rate is unknown here: assume 9600 baud
        # worst case and add a margin, so that long waveforms do not hit the normal 5 s timeout.
        timeout_ms = max(10000, int(len(command) * 10 / 9600 * 1000 * 1.5) + 5000)
        self.write(command, timeout_ms)
        self.wait_complete(timeout_ms)

    def copy_arb(self, name: str) -> None:
        """Copy the volatile waveform to non-volatile memory under ``name``."""
        self.write(f"DATA:COPY {name},VOLATILE")

    # ------------------------------------------------------------------ snapshot
    def read_state(self) -> InstrumentState:
        burst_cycles = self.get_burst_cycles()
        return InstrumentState(
            shape=self.get_shape(),
            frequency=self.get_frequency(),
            amplitude=self.get_amplitude(),
            offset=self.get_offset(),
            voltage_unit=self.get_voltage_unit(),
            output_load=self.get_output_load(),
            duty_cycle=self.get_duty_cycle(),
            sync=self.get_sync(),
            am_enabled=self.get_am_enabled(),
            am_depth=self.get_am_depth(),
            am_shape=self.get_am_shape(),
            am_frequency=self.get_am_frequency(),
            am_source=self.get_am_source(),
            fm_enabled=self.get_fm_enabled(),
            fm_deviation=self.get_fm_deviation(),
            fm_shape=self.get_fm_shape(),
            fm_frequency=self.get_fm_frequency(),
            fsk_enabled=self.get_fsk_enabled(),
            fsk_frequency=self.get_fsk_frequency(),
            fsk_rate=self.get_fsk_rate(),
            fsk_source=self.get_fsk_source(),
            burst_enabled=self.get_burst_enabled(),
            burst_cycles=burst_cycles,
            burst_phase=self.get_burst_phase(),
            burst_rate=self.get_burst_rate(),
            burst_source=self.get_burst_source(),
            sweep_enabled=self.get_sweep_enabled(),
            sweep_start=self.get_sweep_start(),
            sweep_stop=self.get_sweep_stop(),
            sweep_spacing=self.get_sweep_spacing(),
            sweep_time=self.get_sweep_time(),
            trigger_source=self.get_trigger_source(),
        )
