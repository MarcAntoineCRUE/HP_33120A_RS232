"""Virtual front panel of the HP 33120A: the instrument's key / menu logic, without any GUI.

The real instrument has no remote command to "press a key" and its display cannot be read back, so
the front panel is *re-implemented* here: this model keeps a mirror of the instrument settings, runs
the same state machine as the firmware (shift, number entry, the A..E menu tree, store / recall,
arb list ...) and turns every action into the SCPI calls of ``HP33120A``.

Everything the user sees on the display is computed by ``FrontPanel.display()``; the GUI only draws
it. Behaviour and messages follow the HP 33120A User's Guide (chapters 1-3).

No Qt import here: the model is driven by ``press()``, ``turn()``, ``digit()`` and ``tick()``, and
reaches the instrument through an injected ``send`` callable (see ``FrontPanel.__init__``).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from typing import Any, Callable

from .instrument import (
    BUILTIN_ARBS, AmSource, HP33120A, IdnInfo, InstrumentErrorEntry, InstrumentState, Limits, Modulation,
    ModShape, Shape, Source, SweepSpacing, TriggerSource, VoltageUnit,
)

MESSAGE_SECONDS = 1.6      # short messages: ENTERED, MAX VALUE ...
TIMEOUT_SECONDS = 10.0     # "appears on the display for approximately 10 seconds"
UNIT_PLACE = 99            # pseudo cursor position: the "CYC" unit of the burst count
DISPLAY_CELLS = 12
MAX_VALUE = "MAX VALUE"
MIN_VALUE = "MIN VALUE"


def _range_message(too_high: bool) -> str:
    """Display message when a value is out of range (too high -> MAX VALUE, too low -> MIN VALUE)."""
    return MAX_VALUE if too_high else MIN_VALUE


class Key(StrEnum):
    """Every key of the front panel (the power switch aside)."""

    SINE = "sine"
    SQUARE = "square"
    TRIANGLE = "triangle"
    RAMP = "ramp"
    NOISE = "noise"
    ARB = "arb"
    FREQ = "freq"
    AMPL = "ampl"
    OFFSET = "offset"
    SINGLE = "single"
    RECALL = "recall"
    ENTER_NUMBER = "enter_number"
    ENTER = "enter"
    SHIFT = "shift"
    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"


# characters printed beside the keys: active in "Enter Number" mode
DIGIT_KEYS = {
    Key.SINE: "1", Key.SQUARE: "2", Key.TRIANGLE: "3", Key.RAMP: "4", Key.NOISE: "5", Key.ARB: "±",
    Key.FREQ: "6", Key.AMPL: "7", Key.OFFSET: "8", Key.SINGLE: "9", Key.RECALL: "0", Key.ENTER_NUMBER: ".",
}
FUNCTION_KEYS = {
    Key.SINE: Shape.SINE, Key.SQUARE: Shape.SQUARE, Key.TRIANGLE: Shape.TRIANGLE, Key.RAMP: Shape.RAMP,
    Key.NOISE: Shape.NOISE,
}
# shifted function keys -> modulation
MODULATION_KEYS = {
    Key.SINE: Modulation.AM, Key.SQUARE: Modulation.FM, Key.TRIANGLE: Modulation.FSK,
    Key.RAMP: Modulation.BURST, Key.NOISE: Modulation.SWEEP,
}
# "recall menu" jumps to this command right after a modulation is enabled: (menu index, command index)
MODULATION_MENU = {
    Modulation.AM: (0, 0), Modulation.FM: (0, 2), Modulation.FSK: (0, 7), Modulation.BURST: (0, 3),
    Modulation.SWEEP: (1, 0),
}
_NAVIGATION_KEYS = (Key.UP, Key.DOWN, Key.LEFT, Key.RIGHT, Key.ENTER, Key.ENTER_NUMBER)
ANNUNCIATORS = ("Adrs", "Rmt", "Trig", "AM", "FM", "Ext", "FSK", "Burst", "Swp", "ERROR", "Offset", "Shift",
                "Num", "Arb")


# --------------------------------------------------------------------------- number formatting
@dataclass(frozen=True)
class Scale:
    factor: float
    text: str


FREQ_SCALES = (Scale(1.0, "Hz"), Scale(1e3, "KHz"), Scale(1e6, "MHz"))
SEC_SCALES = (Scale(1e-3, "mSEC"), Scale(1.0, "SEC"))
OFFSET_SCALES = (Scale(1e-3, "mVDC"), Scale(1.0, "VDC"))
VOLT_SCALES: dict[VoltageUnit, tuple[Scale, ...]] = {
    VoltageUnit.VPP: (Scale(1e-3, "mVPP"), Scale(1.0, "VPP")),
    VoltageUnit.VRMS: (Scale(1e-3, "mVRMS"), Scale(1.0, "VRMS")),
    VoltageUnit.DBM: (Scale(1.0, "dBm"),),
}


@dataclass
class Laid:
    """A formatted number: text, plus (index in text, place value exponent) of each editable digit."""

    text: str
    digits: list[tuple[int, int]]
    unit_range: tuple[int, int] | None = None   # slice of the unit text (burst count "CYC")


def _sign_text(value: float, signed: bool) -> str:
    if value < 0:
        return "-"
    return "+" if signed else ""


def _pick_scale(a: float, scales: tuple[Scale, ...]) -> Scale:
    """The largest scale that ``a`` reaches (0 shows as 0.000 V, 0 Hz ...)."""
    scale = next((s for s in scales if math.isclose(s.factor, 1.0)), scales[0])
    for s in scales:
        if a >= s.factor * (1 - 1e-9):
            scale = s
    return scale


def _round_in_scale(a: float, factor: float, digits: int) -> tuple[float, int]:
    """``a`` expressed in the scale, rounded to ``digits`` significant digits: (value, decimals)."""
    m = a / factor
    n_int = len(str(int(m)))
    dec = max(digits - n_int, 0)
    rounded = round(m, dec)
    if len(str(int(rounded))) > n_int:           # 9.9996 -> 10.000
        dec = max(digits - n_int - 1, 0)
        rounded = round(m, dec)
    return rounded, dec


def _auto_range(a: float, scales: tuple[Scale, ...], digits: int) -> tuple[str, str, int, str]:
    """Auto-ranging: ``digits`` significant digits -> (integer part, fraction, place exponent base, unit)."""
    scale = _pick_scale(a, scales)
    index = scales.index(scale)
    rounded, dec = 0.0, digits - 1
    for _ in range(3):
        rounded, dec = _round_in_scale(a, scale.factor, digits)
        if rounded >= 1000 and index + 1 < len(scales):
            index += 1
            scale = scales[index]
            continue
        break
    int_part, _, frac = f"{rounded:.{dec}f}".partition(".")
    return int_part, frac, round(math.log10(scale.factor)), scale.text


def _place_digits(text: str, int_part: str, frac: str, base: int, comma: bool) -> tuple[str, list[tuple[int, int]]]:
    """Append the digits to ``text``; returns the new text and (index, place exponent) of each digit."""
    places: list[tuple[int, int]] = []
    for j, ch in enumerate(int_part):
        places.append((len(text), base + len(int_part) - 1 - j))
        text += ch
    if frac:
        text += "."
        for k, ch in enumerate(frac):
            if comma and k and k % 3 == 0:
                text += ","
            places.append((len(text), base - 1 - k))
            text += ch
    return text, places


def layout(value: float | None, *, scales: tuple[Scale, ...], digits: int, decimals: int, signed: bool,
           prefix: str, suffix: str, comma: bool) -> Laid:
    """Format a value the way the front-panel display does (see the examples in the User's Guide)."""
    if value is None:
        return Laid(prefix + "INFINITE", [], (len(prefix), len(prefix) + len("INFINITE")))
    sign = _sign_text(value, signed)
    a = abs(value)
    if scales:                                   # auto-ranging: ``digits`` significant digits
        int_part, frac, base, unit = _auto_range(a, scales, digits)
    else:                                        # fixed number of digits (counts, percentages ...)
        width = digits + (decimals + 1 if decimals else 0)
        int_part, _, frac = f"{a:0{width}.{decimals}f}".partition(".")
        base, unit = 0, suffix
    text, places = _place_digits(prefix + sign, int_part, frac, base, comma)
    unit_range = None
    if unit:
        text += " "
        unit_range = (len(text), len(text) + len(unit))
        text += unit
    return Laid(text, places, unit_range)


# --------------------------------------------------------------------------- parameters
@dataclass(frozen=True)
class Spec:
    """A numeric parameter that can be edited with the knob, the arrows or "Enter Number"."""

    id: str
    kind: str                  # freq | volt | offs | sec | pct | count | deg | idx
    attr: str                  # attribute of InstrumentState
    write: str = ""            # HP33120A setter
    read: str = ""             # HP33120A getter (read-back after a write)
    digits: int = 4
    decimals: int = 0
    signed: bool = False
    prefix: str = ""
    suffix: str = ""
    annunciator: str | None = None
    timed: bool = False        # leaves the display after ~10 s


SPECS = {s.id: s for s in (
    Spec("freq", "freq", "frequency", "set_frequency", "get_frequency", digits=8),
    Spec("ampl", "volt", "amplitude", "set_amplitude", "get_amplitude"),
    Spec("offs", "offs", "offset", "set_offset", "get_offset", signed=True),
    Spec("duty", "pct", "duty_cycle", "set_duty_cycle", "get_duty_cycle", digits=2, suffix="% DUTY", timed=True),
    Spec("am_freq", "freq", "am_frequency", "set_am_frequency", "get_am_frequency", prefix="MOD ",
         annunciator="AM", timed=True),
    Spec("fm_freq", "freq", "fm_frequency", "set_fm_frequency", "get_fm_frequency", prefix="MOD ",
         annunciator="FM", timed=True),
    Spec("am_depth", "pct", "am_depth", "set_am_depth", "get_am_depth", digits=3, suffix="% DEPTH",
         annunciator="AM", timed=True),
    Spec("fm_dev", "freq", "fm_deviation", "set_fm_deviation", "get_fm_deviation", prefix="DEV ",
         annunciator="FM", timed=True),
    Spec("burst_cnt", "count", "burst_cycles", "set_burst_cycles", "get_burst_cycles", digits=5, suffix="CYC",
         annunciator="Burst"),
    Spec("burst_rate", "freq", "burst_rate", "set_burst_rate", "get_burst_rate", annunciator="Burst"),
    Spec("burst_phas", "deg", "burst_phase", "set_burst_phase", "get_burst_phase", digits=3, signed=True,
         suffix="DEG", annunciator="Burst"),
    Spec("fsk_freq", "freq", "fsk_frequency", "set_fsk_frequency", "get_fsk_frequency", annunciator="FSK"),
    Spec("fsk_rate", "freq", "fsk_rate", "set_fsk_rate", "get_fsk_rate", annunciator="FSK"),
    Spec("start_f", "freq", "sweep_start", "set_sweep_start", "get_sweep_start", annunciator="Swp"),
    Spec("stop_f", "freq", "sweep_stop", "set_sweep_stop", "get_sweep_stop", annunciator="Swp"),
    Spec("swp_time", "sec", "sweep_time", "set_sweep_time", "get_sweep_time", annunciator="Swp"),
    Spec("idx", "idx", "", digits=1),
)}


# --------------------------------------------------------------------------- menu tree
@dataclass(frozen=True)
class Cmd:
    name: str
    kind: str                       # enum | num | delete | errors | test | rev | comma | info
    number: int = 0
    spec: str = ""
    attr: str = ""
    write: str = ""
    choices: tuple[tuple[str, Any], ...] = ()
    annunciator: str | None = None


@dataclass(frozen=True)
class MenuGroup:
    letter: str
    name: str
    commands: tuple[Cmd, ...]


_MOD_SHAPES = (("SINE", ModShape.SINE), ("SQUARE", ModShape.SQUARE), ("TRIANGLE", ModShape.TRIANGLE),
               ("RAMP", ModShape.RAMP), ("NOISE", ModShape.NOISE), ("USER", ModShape.USER))
_INT_EXT = (("INTERNAL", Source.INTERNAL), ("EXTERNAL", Source.EXTERNAL))


def _numbered(commands: tuple[Cmd, ...]) -> tuple[Cmd, ...]:
    return tuple(c if c.number else replace(c, number=i + 1) for i, c in enumerate(commands))


MENUS: tuple[MenuGroup, ...] = (
    MenuGroup("A", "MOD MENU", _numbered((
        Cmd("AM SHAPE", "enum", attr="am_shape", write="set_am_shape", choices=_MOD_SHAPES, annunciator="AM"),
        Cmd("AM SOURCE", "enum", attr="am_source", write="set_am_source", annunciator="AM",
            choices=(("BOTH", AmSource.BOTH), ("EXTERNAL", AmSource.EXTERNAL))),
        Cmd("FM SHAPE", "enum", attr="fm_shape", write="set_fm_shape", choices=_MOD_SHAPES, annunciator="FM"),
        Cmd("BURST CNT", "num", spec="burst_cnt", annunciator="Burst"),
        Cmd("BURST RATE", "num", spec="burst_rate", annunciator="Burst"),
        Cmd("BURST PHAS", "num", spec="burst_phas", annunciator="Burst"),
        Cmd("BURST SRC", "enum", attr="burst_source", write="set_burst_source", annunciator="Burst",
            choices=(("INTERNAL", Source.INTERNAL), ("EXT GATED", Source.EXTERNAL))),
        Cmd("FSK FREQ", "num", spec="fsk_freq", annunciator="FSK"),
        Cmd("FSK RATE", "num", spec="fsk_rate", annunciator="FSK"),
        Cmd("FSK SRC", "enum", attr="fsk_source", write="set_fsk_source", choices=_INT_EXT, annunciator="FSK"),
    ))),
    MenuGroup("B", "SWP MENU", _numbered((
        Cmd("START F", "num", spec="start_f", annunciator="Swp"),
        Cmd("STOP F", "num", spec="stop_f", annunciator="Swp"),
        Cmd("SWP TIME", "num", spec="swp_time", annunciator="Swp"),
        Cmd("SWP MODE", "enum", attr="sweep_spacing", write="set_sweep_spacing", annunciator="Swp",
            choices=(("LINEAR", SweepSpacing.LINEAR), ("LOG", SweepSpacing.LOGARITHMIC))),
    ))),
    MenuGroup("C", "EDIT MENU", _numbered((
        Cmd("NEW ARB", "info"),
        Cmd("DELETE", "delete", number=7),
    ))),
    MenuGroup("D", "SYS MENU", _numbered((
        Cmd("OUT TERM", "enum", attr="output_load", write="set_output_load",
            choices=(("50 OHM", 50.0), ("HIGH Z", math.inf))),
        Cmd("POWER ON", "info"),
        Cmd("ERROR", "errors"),
        Cmd("TEST", "test"),
        Cmd("COMMA", "comma"),
        Cmd("REVISION", "rev"),
    ))),
    MenuGroup("E", "I/O MENU", _numbered((
        Cmd("HPIB ADDR", "info"),
        Cmd("INTERFACE", "info"),
        Cmd("BAUD RATE", "info"),
        Cmd("PARITY", "info"),
        Cmd("LANGUAGE", "info"),
    ))),
)
SYS_MENU, ERROR_COMMAND = 3, 2


# --------------------------------------------------------------------------- display
@dataclass(frozen=True)
class Display:
    text: str = ""
    annunciators: frozenset[str] = frozenset()
    flashing: frozenset[str] = frozenset()       # annunciators that blink
    cursor: tuple[int, int] | None = None        # slice of ``text`` that blinks (the digit being edited)
    flash_text: bool = False                     # the whole text blinks ("ENTER NUM")
    wave: str | None = None                      # SIN | SQU | TRI | RAMP: function annunciator
    off: bool = False                            # nothing lit (not connected)


# --------------------------------------------------------------------------- internal state
@dataclass
class _Edit:
    spec: Spec
    value: float | None
    cursor: int | None = None       # place value exponent of the flashing digit, None = no digit flashes
    live: bool = True               # True: every change goes to the instrument at once
    marker: bool = False            # menu parameter: a flashing "<" shows the "no digit" position
    deadline: float | None = None


def _no_commit(_value: float, _unit: VoltageUnit | None) -> None:
    """Default ``_Num.commit``: nothing to do."""


@dataclass
class _Num:
    spec: Spec
    buf: str = ""
    commit: Callable[[float, VoltageUnit | None], None] = _no_commit
    limits: tuple[float, float] = (-math.inf, math.inf)


@dataclass
class _Pick:
    kind: str                       # store | recall | arb
    index: int = 1
    deadline: float = 0.0


@dataclass
class _Menu:
    level: int = 0                  # 0 menus, 1 commands, 2 parameter
    mi: int = 0
    ci: int = 0
    pi: int = 0
    items: list[str] = field(default_factory=list[str])   # delete / error lists
    edit: _Edit | None = None
    dirty: bool = False


Job = Callable[[HP33120A], Any]                  # runs on the instrument
Done = Callable[[Any], None]                     # receives the job's result
Fail = Callable[[Exception], None]
Send = Callable[[Job, Done | None, Fail | None, str], None]


_WAVE_ANNUNCIATORS = {Shape.SINE: "SIN", Shape.SQUARE: "SQU", Shape.TRIANGLE: "TRI", Shape.RAMP: "RAMP"}


def _state_annunciators(s: InstrumentState) -> set[str]:
    """Annunciators that follow the instrument settings alone."""
    a = {name for flag, name in ((s.am_enabled, "AM"), (s.fm_enabled, "FM"), (s.fsk_enabled, "FSK"),
                                 (s.burst_enabled, "Burst"), (s.sweep_enabled, "Swp")) if flag}
    external = ((s.am_enabled and s.am_source is AmSource.EXTERNAL)
                or (s.fsk_enabled and s.fsk_source is Source.EXTERNAL)
                or (s.burst_enabled and s.burst_source is Source.EXTERNAL))
    if external:
        a.add("Ext")
    if (s.burst_enabled or s.sweep_enabled) and s.trigger_source is not TriggerSource.IMMEDIATE:
        a.add("Trig")
    if s.offset != 0 or s.shape is Shape.DC:
        a.add("Offset")
    if s.shape is Shape.USER:
        a.add("Arb")
    return a


_FREQ_KEY_SCALE = {Key.UP: 1e6, Key.DOWN: 1e3, Key.RIGHT: 1.0}
_VOLT_KEY_UNIT = {Key.UP: VoltageUnit.VPP, Key.DOWN: VoltageUnit.VRMS, Key.RIGHT: VoltageUnit.DBM}


def _key_scale(kind: str, key: Key, milli: bool) -> tuple[float, VoltageUnit | None] | None:
    """Scale factor and voltage unit selected by a units key; None when the key ends nothing."""
    if key is Key.ENTER:
        return None if kind in ("freq", "volt", "sec") else (1.0, None)     # these need units
    if kind == "freq":
        return _FREQ_KEY_SCALE[key], None
    if kind == "volt":
        unit = _VOLT_KEY_UNIT[key]
        return (1e-3 if milli and unit is not VoltageUnit.DBM else 1.0), unit
    if kind in ("offs", "sec"):
        return (1e-3 if milli else 1.0), None
    return None                                                              # no units for this parameter


class FrontPanel:
    """State machine of the front panel. ``send(fn, on_done, on_fail, description)`` runs ``fn(device)``
    on the instrument and calls back; the callbacks are always invoked from the thread that owns the model."""

    def __init__(self, send: Send, clock: Callable[[], float] = time.monotonic):
        self._send = send
        self._clock = clock
        self.state = InstrumentState()
        self.arb_names: list[str] = list(BUILTIN_ARBS)
        self.selected_arb = BUILTIN_ARBS[0]
        self.idn: IdnInfo | None = None
        self.io_info: dict[str, str] = {"INTERFACE": "RS-232", "LANGUAGE": "SCPI"}
        self.remote = False          # connected to an instrument
        self.local = False           # released to the real front panel
        self.shift = False
        self.comma = True
        self.errors: list[InstrumentErrorEntry] = []
        self.view = "freq"           # parameter shown when nothing else is going on
        self.edit: _Edit | None = None
        self.num: _Num | None = None
        self.menu: _Menu | None = None
        self.pick: _Pick | None = None
        self.last_cmd: tuple[int, int] | None = None
        self.listeners: list[Callable[[], None]] = []
        self._overlay: tuple[str, float] | None = None
        self._inflight: set[str] = set()
        self._latest: dict[str, Any] = {}
        self._pending = 0            # jobs sent and not yet answered

    # ------------------------------------------------------------------ plumbing
    def _notify(self) -> None:
        for listener in self.listeners:
            listener()

    def _now(self) -> float:
        return self._clock()

    def _submit(self, fn: Job, done: Done | None, fail: Fail | None, description: str) -> None:
        """Send a job and keep count of the unanswered ones (see ``load_state``)."""
        self._pending += 1

        def answered(callback: Callable[[Any], None] | None) -> Callable[[Any], None]:
            def wrapper(arg: Any) -> None:
                self._pending = max(0, self._pending - 1)
                if callback:
                    callback(arg)
            return wrapper

        self._send(fn, answered(done), answered(fail), description)

    def _job(self, fn: Job, done: Done | None = None, description: str = "") -> None:
        if self.remote and not self.local:
            self._submit(fn, done, None, description)

    def _flash(self, text: str, seconds: float = MESSAGE_SECONDS) -> None:
        self._overlay = (text, self._now() + seconds)

    def _beep(self) -> None:
        self._job(lambda dev: dev.beep(), None, "Beep")

    # ------------------------------------------------------------------ inputs from the application
    def set_remote(self, connected: bool) -> None:
        self.remote = connected
        self.local = False
        if not connected:
            self._inflight.clear()
            self._latest.clear()
            self._pending = 0
            self._reset_ui()
        self._notify()

    def load_state(self, state: InstrumentState) -> None:
        """Replace the mirror by a fresh read of the instrument.

        A read that finishes while commands from the panel are still on their way is older than those
        commands: it is dropped (the commands' own read-backs keep the mirror right)."""
        if self._pending:
            return
        self.state = state
        self._notify()

    def set_arbs(self, names: list[str], selected: str | None) -> None:
        if names:
            self.arb_names = list(names)
        if selected:
            self.selected_arb = selected
        self._notify()

    def push_errors(self, errors: list[InstrumentErrorEntry]) -> None:
        """Errors read from the instrument queue after a command (the ERROR annunciator turns on)."""
        self.errors.extend(errors)
        if any(e.code == -810 for e in errors):
            self._flash("NOT STORED")
        self._notify()

    def go_local(self) -> None:
        """Give the keyboard back to the physical front panel (``SYST:LOC``)."""
        if self.remote and not self.local:
            self._job(lambda dev: dev.local(), None, "Local")
            self.local = True
            self._reset_ui()
            self._notify()

    def go_remote(self) -> None:
        if self.remote and self.local:
            self.local = False
            self._submit(lambda dev: dev.remote(), None, None, "Remote")
            self._notify()

    def _need_menu(self) -> _Menu:
        if self.menu is None:
            raise RuntimeError("no menu is open")
        return self.menu

    def _reset_ui(self) -> None:
        self.shift = False
        self.edit = self.num = self.menu = self.pick = self._overlay = None

    # ------------------------------------------------------------------ time
    def tick(self) -> None:
        """Call a few times per second: expires messages and timed views."""
        now, changed = self._now(), False
        if self._overlay and now >= self._overlay[1]:
            self._overlay, changed = None, True
        if self.pick and now >= self.pick.deadline:
            self.pick, changed = None, True
        if self.edit and self.edit.deadline is not None and now >= self.edit.deadline:
            self.edit, changed = None, True
        if changed:
            self._notify()

    # ------------------------------------------------------------------ keys
    def press(self, key: Key | str, long: bool = False) -> None:
        key = Key(key)
        self._overlay = None
        if not self.remote or self.local:
            self._notify()
            return
        if key is Key.SHIFT:
            if long:
                self.shift = False
                self.go_local()
            else:
                self.shift = not self.shift
            self._notify()
            return
        shift, self.shift = self.shift, False
        if self.num is not None:
            self._key_number(key, shift)
        elif shift:
            self._key_shifted(key)
        else:
            self._key_plain(key, long)
        self._notify()

    def cancel(self) -> None:
        """Shift Cancel: leaves number mode, menus, lists and timed views."""
        self.shift = False
        self._overlay = None
        if self.remote and not self.local:
            self._cancel()
        self._notify()

    def digit(self, char: str) -> None:
        """A character typed on the PC keyboard (only meaningful in number mode)."""
        if self.num is not None and self.remote and not self.local:
            self._type(char)
            self._notify()

    def turn(self, steps: int) -> None:
        """The knob: positive = clockwise."""
        if not self.remote or self.local or not steps:
            return
        self._overlay = None
        for _ in range(abs(steps)):
            direction = 1 if steps > 0 else -1
            if self.num is not None:
                break
            if self.menu is not None:
                self._menu_knob(direction)
            elif self.pick is not None:
                self._pick_move(direction, arrows=False)
            elif self.edit is not None and self.edit.cursor is not None:
                self._bump(self.edit, direction)
        self._notify()

    # ------------------------------------------------------------------ plain keys
    def _key_plain(self, key: Key, long: bool) -> None:
        if key is Key.RECALL and self.pick is not None and self.pick.kind == "recall":
            self.pick = None                                    # "press Recall again to cancel"
            return
        if key not in _NAVIGATION_KEYS:
            self.menu = self.pick = None
        if long and (key in FUNCTION_KEYS or key in (Key.ARB, Key.OFFSET)):
            self._select_dc()
        elif key in FUNCTION_KEYS:
            self._select_function(FUNCTION_KEYS[key])
        elif key is Key.ARB:
            self._select_arb(self.selected_arb)
        else:
            self._key_plain_other(key)

    def _key_plain_other(self, key: Key) -> None:
        actions: dict[Key, Callable[[], None]] = {
            Key.OFFSET: lambda: self._start_modify("offs"),
            Key.FREQ: lambda: self._start_modify("freq"),
            Key.AMPL: lambda: self._start_modify("ampl"),
            Key.SINGLE: self._single,
            Key.RECALL: lambda: self._start_pick("recall"),
            Key.ENTER_NUMBER: self._start_number,
            Key.ENTER: self._enter,
        }
        action = actions.get(key)
        if action is not None:
            action()
        else:
            self._arrow(key)

    def _key_shifted(self, key: Key) -> None:
        if key in MODULATION_KEYS:
            self._toggle_modulation(MODULATION_KEYS[key])
            return
        actions: dict[Key, Callable[[], None]] = {
            Key.ARB: lambda: self._start_pick("arb"),
            Key.FREQ: lambda: self._modify_modulation("am_freq", "fm_freq"),
            Key.AMPL: lambda: self._modify_modulation("am_depth", "fm_dev"),
            Key.OFFSET: self._modify_duty,
            Key.SINGLE: self._internal_trigger,
            Key.RECALL: lambda: self._start_pick("store"),
            Key.ENTER_NUMBER: self._cancel,         # Cancel
            Key.ENTER: self._toggle_menu,           # Menu On/Off
            Key.LEFT: self._recall_menu,            # Recall Menu
        }
        action = actions.get(key)
        if action is not None:
            action()

    def _modify_modulation(self, am_spec: str, fm_spec: str) -> None:
        kind = self.state.active_modulation
        if kind is Modulation.AM:
            self._start_modify(am_spec)
        elif kind is Modulation.FM:
            self._start_modify(fm_spec)
        else:
            self._flash("AM/FM ONLY")

    def _modify_duty(self) -> None:
        if self.state.shape is Shape.SQUARE:
            self._start_modify("duty")
        else:
            self._flash("SQUARE ONLY")

    def _internal_trigger(self) -> None:
        self.state.trigger_source = TriggerSource.IMMEDIATE
        self._job(lambda dev: dev.set_trigger_source(TriggerSource.IMMEDIATE), None, "Internal trigger")

    def _cancel(self) -> None:
        self.num = self.pick = None
        if self.menu is not None:
            self._flash("EXITING")
            self.menu = None
        if self.edit is not None and self.edit.deadline is not None:
            self.edit = None

    # ------------------------------------------------------------------ function / modulation
    def _select_function(self, shape: Shape) -> None:
        s = self.state
        s.shape = shape
        had_modulation = s.active_modulation is not Modulation.NONE
        if had_modulation:
            s.am_enabled = s.fm_enabled = s.fsk_enabled = s.burst_enabled = s.sweep_enabled = False
        self.edit = None
        before = (s.frequency, s.amplitude)
        s.frequency = min(s.frequency, Limits.FREQ_MAX[shape])
        if s.frequency != before[0]:
            self._flash("FREQ LIMIT")

        def job(dev: HP33120A):
            if had_modulation:
                dev.disable_modulation()
            dev.set_shape(shape)
            return dev.get_frequency(), dev.get_amplitude()

        self._job(job, self._on_freq_ampl, "Function")

    def _select_dc(self) -> None:
        self.state.shape = Shape.DC
        self.view = "offs"
        self._job(lambda dev: dev.set_shape(Shape.DC), None, "DC volts")
        self._flash("DCV")
        self.edit = _Edit(SPECS["offs"], self.state.offset, cursor=self._rightmost("offs", self.state.offset))

    def _select_arb(self, name: str) -> None:
        s = self.state
        s.shape = Shape.USER
        s.frequency = min(s.frequency, Limits.FREQ_MAX[Shape.USER])
        self.selected_arb = name
        self.edit = None
        self._job(lambda dev: (dev.select_arb(name), dev.get_frequency(), dev.get_amplitude())[1:],
                  self._on_freq_ampl, "Arbitrary waveform")

    def _on_freq_ampl(self, result: tuple[float, float]) -> None:
        self._set_attr("frequency", result[0])
        self._set_attr("amplitude", result[1])

    def _toggle_modulation(self, kind: Modulation) -> None:
        s = self.state
        flags = {Modulation.AM: "am_enabled", Modulation.FM: "fm_enabled", Modulation.FSK: "fsk_enabled",
                 Modulation.BURST: "burst_enabled", Modulation.SWEEP: "sweep_enabled"}
        setters = {Modulation.AM: "set_am_enabled", Modulation.FM: "set_fm_enabled",
                   Modulation.FSK: "set_fsk_enabled", Modulation.BURST: "set_burst_enabled",
                   Modulation.SWEEP: "set_sweep_enabled"}
        self.edit = None
        if s.active_modulation is kind:                     # same key again: modulation off
            setattr(s, flags[kind], False)
            self._job(lambda dev: getattr(dev, setters[kind])(False), None, "Modulation off")
            return
        if s.shape in (Shape.NOISE, Shape.DC):
            self._flash("NOT ALLOWED")
            return
        for name in flags.values():
            setattr(s, name, False)
        setattr(s, flags[kind], True)
        self.last_cmd = MODULATION_MENU[kind]
        self._job(lambda dev: (getattr(dev, setters[kind])(True), dev.get_frequency())[1],
                  lambda f: self._set_attr("frequency", f), "Modulation")

    def _unsettled(self, attr: str) -> bool:
        """A newer write to this setting is still on its way (so an older read-back is out of date)."""
        return any(SPECS[i].attr == attr for i in (*self._inflight, *self._latest))

    def _set_attr(self, name: str, value: Any) -> None:
        """Store a value read back from the instrument, unless a newer local change is pending."""
        if not self._unsettled(name):
            setattr(self.state, name, value)
        self._notify()

    def _single(self) -> None:
        s = self.state
        if not (s.burst_enabled or s.sweep_enabled):
            return
        s.trigger_source = TriggerSource.BUS

        def job(dev: HP33120A) -> None:
            dev.set_trigger_source(TriggerSource.BUS)
            dev.trigger()

        self._job(job, None, "Single trigger")

    # ------------------------------------------------------------------ modify mode / digits
    def _effective_view(self) -> str:
        shape = self.state.shape
        if shape is Shape.DC:
            return "offs"
        if shape is Shape.NOISE and self.view == "freq":
            return "ampl"
        return self.view

    def _scales(self, spec: Spec) -> tuple[Scale, ...]:
        if spec.kind == "freq":
            return FREQ_SCALES
        if spec.kind == "sec":
            return SEC_SCALES
        if spec.kind == "offs":
            return OFFSET_SCALES
        if spec.kind == "volt":
            return VOLT_SCALES[self.state.voltage_unit]
        return ()

    def _value(self, spec: Spec) -> float | None:
        return getattr(self.state, spec.attr)

    def _lay(self, spec: Spec, value: float | None) -> Laid:
        signed = spec.signed or (spec.kind == "volt" and self.state.voltage_unit is VoltageUnit.DBM)
        return layout(value, scales=self._scales(spec), digits=spec.digits, decimals=spec.decimals,
                      signed=signed, prefix=spec.prefix, suffix=spec.suffix, comma=self.comma)

    def _rightmost(self, spec_id: str, value: float | None) -> int | None:
        digits = self._lay(SPECS[spec_id], value).digits
        return digits[-1][1] if digits else None

    def _start_modify(self, spec_id: str) -> None:
        spec = SPECS[spec_id]
        if spec_id in ("freq", "ampl", "offs"):
            self.view = spec_id
        value = self._value(spec)
        deadline = self._now() + TIMEOUT_SECONDS if spec.timed else None
        self.edit = _Edit(spec, value, cursor=self._rightmost(spec_id, value), live=True, deadline=deadline)

    def _limits(self, spec: Spec) -> tuple[float, float]:
        s = self.state
        match spec.id:
            case "freq":
                high = Limits.FREQ_MAX[s.shape]
                return Limits.FREQ_MIN, (min(high, 5e6) if s.burst_enabled else high)
            case "ampl":
                return self._amplitude_limits()
            case "offs":
                high = Limits.OFFSET_HIGHZ if math.isinf(s.output_load) else Limits.OFFSET_50
                return -high, high
            case "duty":
                return (40.0, 60.0) if s.frequency > 5e6 else Limits.DUTY
            case "am_freq":
                return Limits.AM_FREQ
            case "fm_freq":
                return Limits.FM_FREQ
            case "am_depth":
                return Limits.AM_DEPTH
            case "fm_dev":
                return Limits.FM_DEVIATION
            case "burst_cnt":
                return float(Limits.BURST_CYCLES[0]), float(Limits.BURST_CYCLES[1])
            case "burst_rate":
                return Limits.BURST_RATE
            case "burst_phas":
                return Limits.BURST_PHASE
            case "fsk_freq":
                return Limits.FSK_FREQ
            case "fsk_rate":
                return Limits.FSK_RATE
            case "start_f" | "stop_f":
                return Limits.SWEEP_FREQ
            case "swp_time":
                return Limits.SWEEP_TIME
            case "idx":
                return (0.0, 3.0) if (self.pick and self.pick.kind == "recall") else (1.0, 3.0)
            case _:
                return -math.inf, math.inf

    def _amplitude_limits(self, unit: VoltageUnit | None = None) -> tuple[float, float]:
        s = self.state
        unit = unit or s.voltage_unit
        lo, hi = Limits.AMPLITUDE_VPP_HIGHZ if math.isinf(s.output_load) else Limits.AMPLITUDE_VPP_50
        if unit is VoltageUnit.VPP:
            return lo, hi
        crest = {Shape.SQUARE: 2.0, Shape.TRIANGLE: 2 * math.sqrt(3), Shape.RAMP: 2 * math.sqrt(3)}.get(
            s.shape, 2 * math.sqrt(2))
        lo, hi = lo / crest, hi / crest
        if unit is VoltageUnit.VRMS:
            return lo, hi

        def dbm(v: float) -> float:
            return 10 * math.log10(v * v / 50 / 1e-3)

        return dbm(lo), dbm(hi)

    def _sync(self, edit: _Edit) -> None:
        """A live edit always follows the mirror (read-backs, unit conversions ...)."""
        if edit.live:
            edit.value = self._value(edit.spec)

    def _bump(self, edit: _Edit, direction: int) -> None:
        """Increment / decrement the flashing digit (carry included)."""
        self._sync(edit)
        spec = edit.spec
        if spec.id == "burst_cnt" and edit.cursor == UNIT_PLACE:
            if direction < 0:
                edit.value = None
            elif edit.value is None:
                edit.value = 1
            self._after_edit(edit)
            return
        if edit.value is None or edit.cursor is None:
            return
        step = Decimal(10) ** edit.cursor
        new = float(Decimal(repr(float(edit.value))) + direction * step)
        new = self._clamp(new, *self._limits(spec))
        edit.value = int(round(new)) if spec.kind == "count" else new
        self._fit_cursor(edit)
        self._after_edit(edit)

    def _clamp(self, value: float, lo: float, hi: float) -> float:
        """Limit a value to its range, with a MAX VALUE / MIN VALUE message when it was outside."""
        if value > hi or value < lo:
            self._flash(_range_message(value > hi))
            return min(max(value, lo), hi)
        return value

    def _fit_cursor(self, edit: _Edit) -> None:
        digits = self._lay(edit.spec, edit.value).digits
        places = [p for _, p in digits]
        cursor = edit.cursor
        if cursor is None or cursor == UNIT_PLACE or not places or cursor in places:
            return
        edit.cursor = min(places, key=lambda p: abs(p - cursor))

    def _after_edit(self, edit: _Edit) -> None:
        if edit.live:
            self._apply(edit.spec, edit.value)
        elif self.menu is not None:
            self.menu.dirty = True

    def _move_cursor(self, edit: _Edit, direction: int) -> None:
        """Cursor positions: [no digit] + every digit (+ the CYC unit for the burst count)."""
        self._sync(edit)
        positions: list[int | None] = [None] + [p for _, p in self._lay(edit.spec, edit.value).digits]
        if edit.spec.id == "burst_cnt":
            positions.append(UNIT_PLACE)
        try:
            at = positions.index(edit.cursor)
        except ValueError:
            at = 0
        edit.cursor = positions[(at + direction) % len(positions)]

    # ------------------------------------------------------------------ writing parameters
    def _apply(self, spec: Spec, value: float | None) -> None:
        """Mirror + instrument write. Rapid changes (knob) are coalesced: one write in flight per parameter."""
        setattr(self.state, spec.attr, value)
        if spec.id == "duty" and self.state.shape is not Shape.SQUARE:
            return
        self._latest[spec.id] = value
        if spec.id not in self._inflight and self.remote and not self.local:
            self._flush(spec)

    def _flush(self, spec: Spec) -> None:
        value = self._latest.pop(spec.id)
        self._inflight.add(spec.id)

        def job(dev: HP33120A):
            if spec.id == "burst_cnt":
                dev.set_burst_cycles(None if value is None else int(value))
            else:
                getattr(dev, spec.write)(value)
            return getattr(dev, spec.read)()

        def done(readback: float | None) -> None:
            self._inflight.discard(spec.id)
            if spec.id in self._latest:
                self._flush(spec)
                return
            current = getattr(self.state, spec.attr)
            self._flash_if_clipped(value, readback)
            if current == value:
                setattr(self.state, spec.attr, readback)
            self._notify()

        def failed(_exc: Exception) -> None:
            self._inflight.discard(spec.id)
            self._latest.pop(spec.id, None)

        self._submit(job, done, failed, "Front panel")

    def _flash_if_clipped(self, value: float | None, readback: float | None) -> None:
        """The instrument answered with another value than the one written: it was out of range."""
        if value is None or readback is None:
            return
        if abs(readback - value) > 1e-9 * max(1.0, abs(value)):
            self._flash(_range_message(readback < value))

    def _apply_amplitude(self, value: float, unit: VoltageUnit | None) -> None:
        """Amplitude with an optional change of units (the units keys), in one job."""
        s = self.state
        if unit is not None and unit is not s.voltage_unit:
            s.voltage_unit = unit
            s.amplitude = value

            def job(dev: HP33120A) -> float:
                dev.set_voltage_unit(unit)
                dev.set_amplitude(value)
                return dev.get_amplitude()

            self._job(job, lambda a: self._set_attr("amplitude", a), "Amplitude")
        else:
            self._apply(SPECS["ampl"], value)

    def _convert_units(self, unit: VoltageUnit) -> None:
        """Units key pressed without a number: convert the displayed amplitude (2 Vpp -> 707.1 mVrms)."""
        self.state.voltage_unit = unit

        def job(dev: HP33120A) -> float:
            dev.set_voltage_unit(unit)
            return dev.get_amplitude()

        self._job(job, lambda a: self._set_attr("amplitude", a), "Units")

    # ------------------------------------------------------------------ number entry
    def _start_number(self) -> None:
        if self.menu is not None:
            if not self._number_for_menu(self.menu):
                return
        elif self.pick is not None and self.pick.kind in ("store", "recall"):
            self._number_for_pick(self.pick)
        else:
            self._number_for_view()
        if self.pick is not None:
            self.pick.deadline = self._now() + TIMEOUT_SECONDS

    def _number_for_menu(self, menu: _Menu) -> bool:
        edit = menu.edit if menu.level == 2 else None
        if edit is None:
            return False

        def commit_menu(value: float, _unit: VoltageUnit | None) -> None:
            edit.value = int(round(value)) if edit.spec.kind == "count" else value
            menu.dirty = True
            self._fit_cursor(edit)

        self.num = _Num(edit.spec, commit=commit_menu, limits=self._limits(edit.spec))
        return True

    def _number_for_pick(self, pick: _Pick) -> None:
        def commit_pick(value: float, _unit: VoltageUnit | None) -> None:
            pick.index = int(value)

        self.num = _Num(SPECS["idx"], commit=commit_pick, limits=self._limits(SPECS["idx"]))

    def _number_for_view(self) -> None:
        spec = self.edit.spec if self.edit is not None else SPECS[self._effective_view()]
        if self.edit is None:
            self.view = spec.id if spec.id in ("freq", "ampl", "offs") else self.view

        def commit_view(value: float, unit: VoltageUnit | None) -> None:
            if spec.kind == "volt":
                self._apply_amplitude(value, unit)
            else:
                self._apply(spec, value)
            if self.edit is not None and self.edit.spec is spec:
                self.edit.value = self._value(spec)
                self._fit_cursor(self.edit)

        self.num = _Num(spec, commit=commit_view, limits=self._limits(spec))

    def _type(self, char: str) -> None:
        num = self.num
        if num is None:
            return
        if char in "0123456789":
            if len(num.buf) < 12:
                num.buf += char
        elif char == "." and "." not in num.buf:
            num.buf += "."
        elif char in "±-" and (num.spec.signed or num.spec.kind == "volt"
                               and self.state.voltage_unit is VoltageUnit.DBM):
            num.buf = num.buf[1:] if num.buf.startswith("-") else "-" + num.buf

    def _key_number(self, key: Key, shift: bool) -> None:
        num = self.num
        if num is None:
            return
        if shift and key is Key.ENTER_NUMBER:                  # Cancel
            self.num = None
        elif shift:
            if key in (Key.UP, Key.DOWN, Key.RIGHT):
                self._finish_number(key, True)                 # milli units
        elif key in DIGIT_KEYS:
            self._type(DIGIT_KEYS[key])
        elif key is Key.LEFT:                                   # Back Space
            num.buf = num.buf[:-1]
        elif key in (Key.UP, Key.DOWN, Key.RIGHT, Key.ENTER):
            self._finish_number(key, False)

    def _finish_number(self, key: Key, milli: bool) -> None:
        num = self.num
        if num is None:
            return
        kind = num.spec.kind
        scaled = _key_scale(kind, key, milli)
        if scaled is None:
            return
        scale, unit = scaled
        if not num.buf and unit is not None:
            self.num = None
            self._convert_units(unit)
            return
        try:
            value = float(num.buf) * scale
        except ValueError:
            return
        lo, hi = self._amplitude_limits(unit) if kind == "volt" else num.limits
        value = self._clamp(value, lo, hi)
        self.num = None
        num.commit(value, unit)

    # ------------------------------------------------------------------ arrows / enter
    def _arrow(self, key: Key) -> None:
        if self.menu is not None:
            self._menu_arrow(key)
        elif self.pick is not None:
            self._pick_move(1 if key in (Key.UP, Key.RIGHT) else -1, arrows=True, key=key)
        elif self.edit is not None:
            if key in (Key.UP, Key.DOWN):
                self._bump(self.edit, 1 if key is Key.UP else -1)
            else:
                self._move_cursor(self.edit, 1 if key is Key.RIGHT else -1)

    def _enter(self) -> None:
        if self.menu is not None:
            self._menu_execute()
        elif self.pick is not None:
            self._pick_execute()

    # ------------------------------------------------------------------ store / recall / arb list
    def _start_pick(self, kind: str) -> None:
        self.edit = None
        if self.pick is not None and self.pick.kind == kind:   # same key again: cancel
            self.pick = None
            return
        index = self.arb_names.index(self.selected_arb) if kind == "arb" and self.selected_arb in self.arb_names else 1
        self.pick = _Pick(kind, index, self._now() + TIMEOUT_SECONDS)
        if kind == "arb":
            self._job(lambda dev: (dev.arb_catalog(), dev.get_selected_arb()), self._on_arbs, "Arb list")

    def _on_arbs(self, result: tuple[list[str], str | None]) -> None:
        names, selected = result
        self.set_arbs(names, selected)

    def _pick_move(self, direction: int, arrows: bool, key: Key | None = None) -> None:
        pick = self.pick
        if pick is None:
            return
        pick.deadline = self._now() + TIMEOUT_SECONDS
        if pick.kind == "arb":
            if not arrows or key in (Key.LEFT, Key.RIGHT):
                pick.index = (pick.index + direction) % len(self.arb_names)
        elif not arrows or key in (Key.UP, Key.DOWN):
            lo, hi = self._limits(SPECS["idx"])
            pick.index = int(min(max(pick.index + direction, lo), hi))

    def _pick_execute(self) -> None:
        pick, self.pick = self.pick, None
        if pick is None:
            return
        if pick.kind == "arb":
            self._select_arb(self.arb_names[pick.index % len(self.arb_names)])
        elif pick.kind == "store":
            self._job(lambda dev: dev.save_state(pick.index), None, "Store state")
            self._flash(f"STORED {pick.index}")
        else:
            def job(dev: HP33120A) -> InstrumentState:
                dev.recall_state(pick.index)
                return dev.read_state()

            self._job(job, self.load_state, "Recall state")
            self._flash(f"RECALLED {pick.index}")

    # ------------------------------------------------------------------ menu
    def _toggle_menu(self) -> None:
        if self.menu is not None:
            self._close_menu()
            return
        self.edit = self.pick = None
        self.menu = _Menu()

    def _close_menu(self) -> None:
        menu, self.menu = self.menu, None
        if menu is None:
            return
        if menu.level == 2 and menu.mi == SYS_MENU and menu.ci == ERROR_COMMAND:
            self.errors.clear()                                 # reading them removes them
        self._flash("NOT ENTERED" if menu.dirty else "EXITING")

    def _recall_menu(self) -> None:
        self.edit = self.pick = None
        menu = _Menu()
        if self.errors and self.menu is None:
            menu.mi, menu.ci = SYS_MENU, ERROR_COMMAND
            self.menu = menu
            self._enter_parameter()
            return
        if self.last_cmd is not None:
            menu.level, (menu.mi, menu.ci) = 1, self.last_cmd
        self.menu = menu

    def _cmd(self, menu: _Menu | None = None) -> Cmd:
        menu = menu or self._need_menu()
        return MENUS[menu.mi].commands[menu.ci]

    def _menu_arrow(self, key: Key) -> None:
        m = self._need_menu()
        if key in (Key.LEFT, Key.RIGHT):
            self._menu_across(1 if key is Key.RIGHT else -1)
        elif key is Key.DOWN:
            self._menu_down(m)
        else:                                                   # UP
            self._menu_up(m)

    def _menu_down(self, m: _Menu) -> None:
        if m.level == 0:
            m.level, m.ci = 1, 0
            self.last_cmd = (m.mi, m.ci)
        elif m.level == 1:
            self._enter_parameter()
        elif m.edit is not None and m.edit.cursor is not None:
            self._bump(m.edit, -1)
        else:
            self._flash("MENU BOTTOM")

    def _menu_up(self, m: _Menu) -> None:
        if m.level == 0:
            self._flash("TOP OF MENU")
        elif m.level == 1:
            m.level = 0
        elif m.edit is not None and m.edit.cursor is not None:
            self._bump(m.edit, 1)
        else:
            m.level = 1
            m.edit = None

    def _menu_across(self, direction: int) -> None:
        m = self._need_menu()
        if m.level == 0:
            m.mi = (m.mi + direction) % len(MENUS)
            m.ci = 0
        elif m.level == 1:
            m.ci = (m.ci + direction) % len(MENUS[m.mi].commands)
            self.last_cmd = (m.mi, m.ci)
        elif m.edit is not None:
            self._move_cursor(m.edit, direction)
        elif m.items or self._cmd().choices:
            count = len(m.items) or len(self._cmd().choices)
            m.pi = (m.pi + direction) % count
            m.dirty = True

    def _menu_knob(self, direction: int) -> None:
        m = self._need_menu()
        if m.level == 2 and m.edit is not None:
            if m.edit.cursor is not None:
                self._bump(m.edit, direction)
        else:
            self._menu_across(direction)

    def _enter_parameter(self) -> None:
        m = self._need_menu()
        cmd = self._cmd()
        m.level, m.pi, m.edit, m.items, m.dirty = 2, 0, None, [], False
        self.last_cmd = (m.mi, m.ci)
        if cmd.kind == "enum":
            current = getattr(self.state, cmd.attr)
            for i, (_, value) in enumerate(cmd.choices):
                if value == current:
                    m.pi = i
        elif cmd.kind == "num":
            spec = SPECS[cmd.spec]
            m.edit = _Edit(spec, self._value(spec), cursor=None, live=False, marker=True)
        elif cmd.kind == "delete":
            m.items = [n for n in self.arb_names if n not in BUILTIN_ARBS and n != "VOLATILE"]
        elif cmd.kind == "errors":
            m.items = [f"ERR {i + 1}: {e.code}" for i, e in enumerate(self.errors)]
        elif cmd.kind == "comma":
            m.pi = 0 if self.comma else 1

    def _menu_execute(self) -> None:
        m = self._need_menu()
        if m.level < 2:
            return
        cmd = self._cmd()
        if cmd.kind == "test":
            self._flash("TESTING", 600.0)
            self.menu = None
            self._job(lambda dev: dev.self_test(), self._on_test, "Self-test")
            return
        if cmd.kind in ("info", "rev"):
            self._flash("LOCAL ONLY" if cmd.kind == "info" else "EXITING")
            self.menu = None
            return
        if cmd.kind == "enum":
            self._execute_enum(cmd, m)
        elif cmd.kind == "num" and m.edit is not None:
            self._apply(m.edit.spec, m.edit.value)
        elif cmd.kind == "delete":
            if not self._execute_delete(m):
                return
        elif cmd.kind == "comma":
            self.comma = m.pi == 0
        elif cmd.kind == "errors":
            self.errors.clear()
        self._beep()
        self._flash("ENTERED")
        self.last_cmd = (m.mi, m.ci)
        self.menu = None

    def _execute_enum(self, cmd: Cmd, m: _Menu) -> None:
        value = cmd.choices[m.pi][1]
        setattr(self.state, cmd.attr, value)
        if cmd.attr != "output_load":
            self._job(lambda dev: getattr(dev, cmd.write)(value), None, cmd.name)
            return

        def job(dev: HP33120A):
            dev.set_output_load(value)
            return dev.get_amplitude(), dev.get_offset()

        def readback(r: tuple[float, float]) -> None:
            self._set_attr("amplitude", r[0])
            self._set_attr("offset", r[1])

        self._job(job, readback, "Output termination")

    def _execute_delete(self, m: _Menu) -> bool:
        """Delete the selected user arb; False (with a message) when there is none."""
        if not m.items:
            self._flash("NO USER ARB")
            return False
        name = m.items[m.pi]
        self._job(lambda dev: (dev.delete_arb(name), dev.arb_catalog(), dev.get_selected_arb())[1:],
                  self._on_arbs, "Delete arb")
        return True

    def _on_test(self, passed: bool) -> None:
        self._flash("PASS" if passed else "FAIL", 3.0)
        if not passed:
            self.errors.append(InstrumentErrorEntry(-330, "Self-test failed"))
        self._notify()

    # ------------------------------------------------------------------ display
    def _base_annunciators(self) -> tuple[set[str], str | None]:
        s = self.state
        a = _state_annunciators(s)
        if self.remote and not self.local:
            a.add("Rmt")
        if self.errors:
            a.add("ERROR")
        if self.shift:
            a.add("Shift")
        if self.num is not None:
            a.add("Num")
        return a, _WAVE_ANNUNCIATORS.get(s.shape)

    def display(self) -> Display:
        if not self.remote:
            return Display("DISCONNECTED", off=True)
        ann, wave = self._base_annunciators()
        flashing: set[str] = set()
        cursor = None
        flash_text = False

        def finish(text: str) -> Display:
            return Display(text, frozenset(ann), frozenset(flashing), cursor, flash_text, wave)

        if self._overlay:
            return finish(self._overlay[0])
        if self.num is not None:
            if self.num.spec.annunciator:
                flashing.add(self.num.spec.annunciator)
            if self.num.buf:
                return finish(self.num.buf)
            flash_text = True
            return finish("ENTER NUM")
        if self.menu is not None:
            return self._display_menu(ann, flashing, wave)
        if self.pick is not None:
            pick = self.pick
            if pick.kind == "arb":
                return finish(self.arb_names[pick.index % len(self.arb_names)])
            return finish(f"{pick.kind.upper()} {pick.index}")
        if self.edit is not None:
            return self._display_edit(self.edit, ann, flashing, wave)
        spec = SPECS[self._effective_view()]
        return finish(self._lay(spec, self._value(spec)).text)

    def _display_edit(self, edit: _Edit, ann: set[str], flashing: set[str], wave: str | None) -> Display:
        self._sync(edit)
        if edit.spec.annunciator:
            ann.add(edit.spec.annunciator)
            flashing.add(edit.spec.annunciator)
        laid = self._lay(edit.spec, edit.value)
        return Display(laid.text, frozenset(ann), frozenset(flashing), self._cursor_range(edit, laid), False, wave)

    @staticmethod
    def _cursor_range(edit: _Edit, laid: Laid) -> tuple[int, int] | None:
        if edit.cursor is None:
            return None
        if edit.cursor == UNIT_PLACE:
            return laid.unit_range
        for index, place in laid.digits:
            if place == edit.cursor:
                return index, index + 1
        return None

    def _display_menu(self, ann: set[str], flashing: set[str], wave: str | None) -> Display:
        m = self._need_menu()
        group = MENUS[m.mi]
        if m.level == 0:
            return Display(f"{group.letter}: {group.name}", frozenset(ann), frozenset(), None, False, wave)
        cmd = self._cmd()
        if m.level == 1:
            return Display(f"{cmd.number}: {cmd.name}", frozenset(ann), frozenset(), None, False, wave)
        if cmd.annunciator:
            flashing.add(cmd.annunciator)
            ann.add(cmd.annunciator)
        if m.edit is not None:
            laid = self._lay(m.edit.spec, m.edit.value)
            cursor = self._cursor_range(m.edit, laid)
            text = laid.text
            if m.edit.cursor is None:                           # flashing "<": the "no digit" position
                text, cursor = "<" + text, (0, 1)
            elif cursor is not None:
                cursor = (cursor[0] + 1, cursor[1] + 1)
                text = "<" + text
            return Display(text, frozenset(ann), frozenset(flashing), cursor, False, wave)
        return Display(self._param_text(cmd, m), frozenset(ann), frozenset(flashing), None, False, wave)

    def _param_text(self, cmd: Cmd, m: _Menu) -> str:
        match cmd.kind:
            case "enum":
                return cmd.choices[m.pi][0]
            case "delete":
                return m.items[m.pi] if m.items else "NONE"
            case "errors":
                if not self.errors:
                    return "NO ERRORS"
                return f"{m.items[m.pi]}" if m.items else "NO ERRORS"
            case "comma":
                return "ON" if m.pi == 0 else "OFF"
            case "test":
                return "RUN TEST"
            case "rev":
                return self.idn.firmware if self.idn and self.idn.firmware else "UNKNOWN"
            case "info":
                return self.io_info.get(cmd.name, "LOCAL ONLY")
            case _:
                return ""
