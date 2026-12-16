"""In-memory HP 33120A simulator, so the GUI can be developed without hardware.

It understands the SCPI subset used by the driver (short forms), keeps a
state table, applies the "one modulation at a time" rule, a few range
checks, and an error queue.
"""

from __future__ import annotations

import copy
import math
import time
from collections import deque

IDN = "HEWLETT-PACKARD,33120A,0,8.0-5.0-1.0"
INF = 9.9e37

#: a state table entry is a number (booleans are stored as 0.0 / 1.0) or a text value
StateValue = float | str
#: (handled, response) returned by the command group handlers
_Reply = tuple[bool, str | None]
_UNHANDLED: _Reply = (False, None)


class SimulatedTimeout(TimeoutError):
    """Raised for queries the real instrument would not answer."""


_SHAPE = "FUNC:SHAP"
_OFFSET = "VOLT:OFFS"
_UNIT = "VOLT:UNIT"
_AM_STATE = "AM:STAT"
_FM_STATE = "FM:STAT"
_FSK_STATE = "FSK:STAT"
_BM_STATE = "BM:STAT"
_SWEEP_STATE = "SWE:STAT"
_TRIG_SOURCE = "TRIG:SOUR"

_ERR_UNDEFINED = "Undefined header"
_ERR_RANGE = "Data out of range"
_ERR_PARAMETER = "Illegal parameter value"
_ERR_MEMORY = "Not enough memory"

_DEFAULTS: dict[str, StateValue] = {
    _SHAPE: "SIN", "FREQ": 1e3, "VOLT": 0.1, _OFFSET: 0.0, _UNIT: "VPP",
    "OUTP:LOAD": 50.0, "FUNC:SQU:DCYC": 50.0, "OUTP:SYNC": 1.0,
    _AM_STATE: 0.0, "AM:DEPT": 100.0, "AM:INT:FUNC": "SIN", "AM:INT:FREQ": 100.0, "AM:SOUR": "BOTH",
    _FM_STATE: 0.0, "FM:DEV": 100.0, "FM:INT:FUNC": "SIN", "FM:INT:FREQ": 10.0,
    _FSK_STATE: 0.0, "FSK:FREQ": 100.0, "FSK:INT:RATE": 10.0, "FSK:SOUR": "INT",
    _BM_STATE: 0.0, "BM:NCYC": 1.0, "BM:PHAS": 0.0, "BM:INT:RATE": 100.0, "BM:SOUR": "INT",
    _SWEEP_STATE: 0.0, "FREQ:STAR": 100.0, "FREQ:STOP": 1e3, "SWE:SPAC": "LIN", "SWE:TIME": 1.0,
    _TRIG_SOURCE: "IMM", "DISP": 1.0, "FUNC:USER": "SINC",
}

_RANGES: dict[str, tuple[float, float]] = {
    "FREQ": (100e-6, 15e6), _OFFSET: (-10.0, 10.0), "FUNC:SQU:DCYC": (20.0, 80.0),
    "AM:DEPT": (0.0, 120.0), "AM:INT:FREQ": (10e-3, 20e3), "FM:DEV": (10e-3, 7.5e6),
    "FM:INT:FREQ": (10e-3, 10e3), "FSK:FREQ": (10e-3, 15e6), "FSK:INT:RATE": (10e-3, 50e3),
    "BM:NCYC": (1, INF), "BM:PHAS": (-360.0, 360.0), "BM:INT:RATE": (10e-3, 50e3),
    "FREQ:STAR": (10e-3, 15e6), "FREQ:STOP": (10e-3, 15e6), "SWE:TIME": (1e-3, 500.0),
}

_TEXT_KEYS = {_SHAPE, _UNIT, "AM:INT:FUNC", "AM:SOUR", "FM:INT:FUNC", "FSK:SOUR",
              "BM:SOUR", "SWE:SPAC", _TRIG_SOURCE, "FUNC:USER"}
_BOOL_KEYS = {"OUTP:SYNC", "DISP", _AM_STATE, _FM_STATE, _FSK_STATE, _BM_STATE, _SWEEP_STATE}
_MOD_KEYS = (_AM_STATE, _FM_STATE, _FSK_STATE, _BM_STATE, _SWEEP_STATE)
_BUILTIN_ARBS = ["SINC", "NEG_RAMP", "EXP_RISE", "EXP_FALL", "CARDIAC"]
_SHAPES = ("SIN", "SQU", "TRI", "RAMP", "NOIS", "DC", "USER")
_SHAPE_ALIASES = {"SINUSOID": "SIN", "SQUARE": "SQU", "TRIANGLE": "TRI", "NOISE": "NOIS"}
_MAX_USER_ARBS = 4


def _split_command(command: str) -> tuple[str, str, bool]:
    """Split a command into (normalized header, arguments, is_query)."""
    header, _, args = command.partition(" ")
    header = header.upper().lstrip(":")
    is_query = header.endswith("?")
    header = header.rstrip("?")
    for prefix in ("SOURCE:", "SOUR:"):
        if header.startswith(prefix):
            header = header[len(prefix):]
    return header, args.strip(), is_query


def _parse_number(text: str) -> float | None:
    """Numeric value of an argument (``INF`` allowed), or None when it is not a number."""
    if text == "INF":
        return INF
    try:
        return float(text)
    except ValueError:
        return None


class SimulatedTransport:
    """Transport that talks to an in-memory instrument model instead of a serial port."""

    description = "Simulated HP 33120A"

    def __init__(self, latency_s: float = 0.005):
        self._latency = latency_s
        self._errors: deque[tuple[int, str]] = deque(maxlen=20)
        self._stored: dict[int, dict[str, StateValue]] = {}
        self._user_arbs: list[str] = []
        self._volatile = False
        self.display_text = ""
        self.remote = False
        self.last_timeout_ms: int | None = None
        self.state: dict[str, StateValue] = {}
        self._reset()

    # ------------------------------------------------------------------ Transport API
    def write(self, command: str, timeout_ms: int | None = None) -> None:
        """Execute one or several ``;`` separated commands (no response expected)."""
        self.last_timeout_ms = timeout_ms
        time.sleep(self._latency)
        for part in command.split(";"):
            if part.strip():
                self._execute(part.strip())

    def query(self, command: str, timeout_ms: int | None = None) -> str:
        """Execute a command and return its response (SimulatedTimeout when there is none)."""
        self.last_timeout_ms = timeout_ms
        time.sleep(self._latency)
        response = self._execute(command.strip())
        if response is None:
            raise SimulatedTimeout(f"No response to {command!r} (timeout)")
        return response

    def flush_input(self) -> None:
        """Nothing to flush: the simulator has no input buffer."""

    def close(self) -> None:
        """Drop back to local mode."""
        self.remote = False

    # ------------------------------------------------------------------ internals
    def _reset(self) -> None:
        self.state = copy.deepcopy(_DEFAULTS)

    def _error(self, code: int, message: str) -> None:
        self._errors.append((code, message))

    def _num(self, key: str) -> float:
        return float(self.state[key])

    def _text(self, key: str) -> str:
        return str(self.state[key])

    @staticmethod
    def _fmt(value: StateValue) -> str:
        return f"{float(value):+.14E}"

    def _execute(self, command: str) -> str | None:
        header, args, is_query = _split_command(command)

        handled, response = self._common_command(header, args, is_query)
        if handled:
            return response
        handled, response = self._system_command(header)
        if handled:
            return response
        handled, response = self._display_command(header, args, is_query)
        if handled:
            return response
        if header.startswith("APPL"):
            return self._apply(header, args, is_query)
        if header.startswith("DATA"):
            return self._data(header, args)
        return self._state_table(header, args, is_query)

    def _common_command(self, header: str, args: str, is_query: bool) -> _Reply:
        """IEEE 488.2 common commands."""
        if header == "*IDN":
            return True, IDN
        if header == "*RST":
            self._reset()
            return True, None
        if header == "*CLS":
            self._errors.clear()
            return True, None
        if header == "*OPC":
            return True, ("1" if is_query else None)
        if header == "*TST":
            return True, "+0"
        if header == "*TRG":
            if self._text(_TRIG_SOURCE) != "BUS":
                self._error(-211, "Trigger ignored")
            return True, None
        if header in ("*SAV", "*RCL", "MEM:STAT:DEL"):
            self._memory(header, args)
            return True, None
        return _UNHANDLED

    def _system_command(self, header: str) -> _Reply:
        """SYSTem subsystem."""
        if header == "SYST:ERR":
            if self._errors:
                code, message = self._errors.popleft()
                return True, f'{code:+d},"{message}"'
            return True, '+0,"No error"'
        if header == "SYST:VERS":
            return True, "1993.0"
        if header in ("SYST:REM", "SYST:RWL"):
            self.remote = True
            return True, None
        if header == "SYST:LOC":
            self.remote = False
            return True, None
        if header == "SYST:BEEP":
            return True, None
        return _UNHANDLED

    def _display_command(self, header: str, args: str, is_query: bool) -> _Reply:
        """DISPlay text commands."""
        if header == "DISP:TEXT":
            if is_query:
                return True, f'"{self.display_text}"'
            self.display_text = args.strip("\"'")[:12]
            return True, None
        if header == "DISP:TEXT:CLE":
            self.display_text = ""
            return True, None
        return _UNHANDLED

    def _state_table(self, header: str, args: str, is_query: bool) -> str | None:
        """Generic get / set of a state table entry."""
        if header not in self.state:
            self._error(-113, _ERR_UNDEFINED)
            return None
        if is_query:
            return self._format_state(header)
        self._set(header, args)
        return None

    def _format_state(self, key: str) -> str:
        value = self.state[key]
        if key in _TEXT_KEYS:
            return str(value)
        if key in _BOOL_KEYS:
            return "1" if value else "0"
        return self._fmt(value)

    def _crest(self) -> float:
        """Vpp / Vrms for the current function."""
        return {"SQU": 2.0, "TRI": 2 * math.sqrt(3), "RAMP": 2 * math.sqrt(3)}.get(
            self._text(_SHAPE), 2 * math.sqrt(2))

    def _convert_amplitude(self, old: str, new: str) -> None:
        """Changing the units keeps the output level: 2 Vpp becomes 707.1 mVrms."""
        if old == new:
            return
        volt = self._num("VOLT")
        if old == "VPP":
            vrms = volt / self._crest()
        elif old == "VRMS":
            vrms = volt
        else:
            vrms = math.sqrt(10 ** (volt / 10) * 1e-3 * 50)
        if new == "VPP":
            self.state["VOLT"] = vrms * self._crest()
        elif new == "VRMS":
            self.state["VOLT"] = vrms
        else:
            self.state["VOLT"] = 10 * math.log10(vrms * vrms / 50 / 1e-3)

    def _clamp_frequency(self) -> None:
        """A function with a lower maximum frequency pulls the frequency down (error -221)."""
        high = {"TRI": 100e3, "RAMP": 100e3, "USER": 5e6}.get(self._text(_SHAPE), 15e6)
        if self._num("FREQ") > high:
            self.state["FREQ"] = high
            self._error(-221, "Settings conflict")

    def _set(self, key: str, args: str) -> None:
        text = args.upper()
        if key == _UNIT and text in ("VPP", "VRMS", "DBM"):
            self._convert_amplitude(self._text(_UNIT), text)
        if key in _TEXT_KEYS:
            self._set_text(key, text)
        elif key in _BOOL_KEYS:
            self._set_bool(key, text)
        else:
            self._set_number(key, text)

    def _set_text(self, key: str, text: str) -> None:
        self.state[key] = text
        if key == _SHAPE:
            self._clamp_frequency()

    def _set_bool(self, key: str, text: str) -> None:
        if text not in ("ON", "OFF", "1", "0"):
            self._error(-224, _ERR_PARAMETER)
            return
        enabled = text in ("ON", "1")
        if enabled and key in _MOD_KEYS:
            for other in _MOD_KEYS:
                self.state[other] = 0.0
        self.state[key] = 1.0 if enabled else 0.0

    def _set_number(self, key: str, text: str) -> None:
        value = _parse_number(text)
        if value is None:
            self._error(-138, "Suffix not allowed")
            return
        low, high = _RANGES.get(key, (-INF, INF))
        if not low <= value <= high:
            self._error(-222, _ERR_RANGE)
            value = min(max(value, low), high)
        if key == "OUTP:LOAD" and value not in (50.0, INF):
            self._error(-222, _ERR_RANGE)
            return
        self.state[key] = value

    def _apply(self, header: str, args: str, is_query: bool) -> str | None:
        if is_query:
            return (f'"{self._text(_SHAPE)} {self._fmt(self.state["FREQ"])},'
                    f'{self._fmt(self.state["VOLT"])},{self._fmt(self.state[_OFFSET])}"')
        shape = header.partition(":")[2]
        shape = _SHAPE_ALIASES.get(shape, shape)
        if shape not in _SHAPES:
            self._error(-113, _ERR_UNDEFINED)
            return None
        self.state[_SHAPE] = shape
        values = [v.strip() for v in args.split(",")] if args else []
        for key, raw in zip(("FREQ", "VOLT", _OFFSET), values):
            if raw.upper() not in ("", "DEF"):
                self._set(key, raw)
        for key in _MOD_KEYS:
            self.state[key] = 0.0
        self.state[_TRIG_SOURCE] = "IMM"
        return None

    def _arb_names(self) -> list[str]:
        return _BUILTIN_ARBS + (["VOLATILE"] if self._volatile else []) + self._user_arbs

    def _data(self, header: str, args: str) -> str | None:
        if header == "DATA:CAT":
            return ",".join(f'"{n}"' for n in self._arb_names())
        if header == "DATA:NVOL:CAT":
            return ",".join(f'"{n}"' for n in self._user_arbs) or '""'
        if header == "DATA:NVOL:FREE":
            return f"+{_MAX_USER_ARBS - len(self._user_arbs)}"
        if header in ("DATA", "DATA:DAC"):
            self._volatile = True
        elif header == "DATA:COPY":
            self._data_copy(args)
        elif header == "DATA:DEL":
            self._data_delete(args)
        elif header == "DATA:DEL:ALL":
            self._user_arbs.clear()
            self._volatile = False
        else:
            self._error(-113, _ERR_UNDEFINED)
        return None

    def _data_copy(self, args: str) -> None:
        name = args.partition(",")[0].strip().upper()
        if not self._volatile:
            self._error(-781, "Not enough memory to store new arb waveform")
        elif name and name not in self._user_arbs:
            if len(self._user_arbs) >= _MAX_USER_ARBS:
                self._error(-784, _ERR_MEMORY)
            else:
                self._user_arbs.append(name)

    def _data_delete(self, args: str) -> None:
        name = args.strip().upper()
        if name in self._user_arbs:
            self._user_arbs.remove(name)
        elif name == "VOLATILE":
            self._volatile = False
        else:
            self._error(-770, "Cannot delete a built-in or unknown arb waveform")

    def _memory(self, header: str, args: str) -> None:
        try:
            slot = int(float(args))
        except ValueError:
            self._error(-224, _ERR_PARAMETER)
            return
        if header == "*SAV" and 1 <= slot <= 3:
            self._stored[slot] = copy.deepcopy(self.state)
        elif header == "*RCL" and 0 <= slot <= 3:
            if slot in self._stored:
                self.state = copy.deepcopy(self._stored[slot])
            elif slot != 0:
                self._error(-810, "State has not been stored")
        elif header == "MEM:STAT:DEL" and 0 <= slot <= 3:
            self._stored.pop(slot, None)
        else:
            self._error(-222, _ERR_RANGE)
