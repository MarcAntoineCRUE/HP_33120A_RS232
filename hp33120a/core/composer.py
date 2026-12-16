"""Signal builder: compose a waveform from configurable blocks (no GUI, no instrument).

A composition holds

* a **timeline** of signal blocks played one after another over one period. Each block
  takes a share of the period proportional to its ``duration`` weight;
* an **effect chain** applied in order after the timeline is drawn. Each effect works on
  the whole signal or on one block (``target``), optionally restricted to a part of it
  (``start`` ... ``end`` in % of that target).

``Composition.render`` turns it into normalized points (-1 ... +1), ready for
``ArbWaveform`` and ``DATA VOLATILE``. Levels and amplitudes are stored in % of the
output range: -100 % is the low level (offset - Vpp/2), +100 % the high level (offset + Vpp/2).
``percent_to_volts`` / ``volts_to_percent`` convert for display, ``output_problems`` checks the
range against the instrument limits for the chosen load.

To add an element: write a function, then register an ``Element`` in ``ELEMENTS`` (and
add its ``builder.el.<kind>`` / ``builder.el.<kind>.desc`` texts and any new
``builder.param.<name>`` label to the locale files).
"""

from __future__ import annotations

import ast
import copy
import json
import math
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import CodeType
from typing import Any, cast

from .instrument import Limits
from .waveform import ArbWaveform, WaveformFileError, clamp

SIGNAL = "signal"
EFFECT = "effect"

FILE_FORMAT = "hp33120a-signal"
FILE_VERSION = 1
FILE_SUFFIX = ".hpsig"
DEFAULT_POINTS = 1000
MAX_FORMULA_LENGTH = 300
MIN_DURATION = 0.01

ParamDict = dict[str, Any]
ElementFunc = Callable[[Any, ParamDict], list[float]]


class SignalFileError(WaveformFileError):
    """The file is not a valid signal-builder file."""


class FormulaError(ValueError):
    """The formula cannot be used (syntax error, unknown name, forbidden construct)."""


# --------------------------------------------------------------------------- parameters
@dataclass(frozen=True)
class Param:
    """One setting of an element. ``type`` is float, int, choice or text."""

    name: str
    type: str = "float"
    default: Any = 0.0
    minimum: float = 0.0
    maximum: float = 100.0
    step: float = 1.0
    decimals: int = 1
    suffix: str = ""
    choices: tuple[str, ...] = ()
    unit: str = ""          # LEVEL, VPP or DELTA: the value can be shown in volts

    def coerce(self, value: Any) -> Any:
        """Return ``value`` converted to this parameter's type and range (default if unusable)."""
        if self.type == "text":
            return str(value)[:MAX_FORMULA_LENGTH]
        if self.type == "choice":
            return value if value in self.choices else self.default
        try:
            number = float(value)
        except (TypeError, ValueError):
            return self.default
        if not math.isfinite(number):
            return self.default
        number = min(max(number, self.minimum), self.maximum)
        return int(round(number)) if self.type == "int" else number


# how a % value maps to volts (see percent_to_volts)
LEVEL = "level"    # a point of the output range: -100 % = low level, +100 % = high level
VPP = "vpp"        # a peak-to-peak size: 100 % = the whole range
DELTA = "delta"    # a shift: 100 % = half the range


def _pct(name: str, default: float, minimum: float = -100.0, maximum: float = 100.0, step: float = 5.0,
         unit: str = "") -> Param:
    return Param(name, default=default, minimum=minimum, maximum=maximum, step=step, suffix=" %", unit=unit)


def _level(name: str, default: float) -> Param:
    return _pct(name, default, unit=LEVEL)


DURATION = Param("duration", default=1.0, minimum=MIN_DURATION, maximum=1000.0, step=0.25, decimals=3)
AMPLITUDE = _pct("amplitude", 100.0, 0.0, 100.0, unit=VPP)
OFFSET = _level("offset", 0.0)
SEED = Param("seed", type="int", default=1, minimum=0, maximum=99999, decimals=0)
REGION = (_pct("start", 0.0, 0.0, 100.0), _pct("end", 100.0, 0.0, 100.0))


def _cycles(default: float = 1.0) -> Param:
    return Param("cycles", default=default, minimum=0.25, maximum=1000.0, step=1.0, decimals=2)


# --------------------------------------------------------------------------- signal blocks
# Each signal function receives the number of points ``n`` and its parameters and returns
# ``n`` values. The local time ``t = i / n`` runs from 0 to 1 across the block.
def _times(n: int) -> list[float]:
    return [i / n for i in range(n)]


def _frac(x: float) -> float:
    return x - math.floor(x)


def _scaled(p: ParamDict, shape: Callable[[float], float], n: int) -> list[float]:
    amp, off = p["amplitude"] / 100.0, p["offset"] / 100.0
    return [off + amp * shape(t) for t in _times(n)]


def _sig_sine(n: int, p: ParamDict) -> list[float]:
    c, ph = p["cycles"], p["phase"] / 360.0
    return _scaled(p, lambda t: math.sin(2 * math.pi * (c * t + ph)), n)


def _sig_square(n: int, p: ParamDict) -> list[float]:
    c, duty = p["cycles"], p["duty"] / 100.0
    return _scaled(p, lambda t: 1.0 if _frac(c * t) < duty else -1.0, n)


def _sig_triangle(n: int, p: ParamDict) -> list[float]:
    c = p["cycles"]
    s = min(max(p["symmetry"] / 100.0, 1e-6), 1 - 1e-6)

    def shape(t: float) -> float:
        x = _frac(c * t)
        return -1 + 2 * x / s if x < s else 1 - 2 * (x - s) / (1 - s)
    return _scaled(p, shape, n)


def _sig_sawtooth(n: int, p: ParamDict) -> list[float]:
    c, sign = p["cycles"], 1.0 if p["direction"] == "up" else -1.0
    return _scaled(p, lambda t: sign * (2 * _frac(c * t) - 1), n)


def _sig_trapezoid(n: int, p: ParamDict) -> list[float]:
    c, low, high = p["cycles"], p["low"] / 100.0, p["high"] / 100.0
    rise, width, fall = p["rise"], p["width"], p["fall"]

    def level(t: float) -> float:
        u = _frac(c * t) * 100.0
        if u < rise:
            return low + (high - low) * u / rise
        if u < rise + width:
            return high
        if u < rise + width + fall:
            return high - (high - low) * (u - rise - width) / fall
        return low
    return [level(t) for t in _times(n)]


def _sig_hold(n: int, p: ParamDict) -> list[float]:
    return [p["level"] / 100.0] * n


def _sig_ramp(n: int, p: ParamDict) -> list[float]:
    a, b = p["from_level"] / 100.0, p["to_level"] / 100.0
    return [a + (b - a) * t for t in _times(n)]


def _sig_exponential(n: int, p: ParamDict) -> list[float]:
    a, b, k = p["from_level"] / 100.0, p["to_level"] / 100.0, p["curvature"]
    norm = 1 - math.exp(-k)
    return [a + (b - a) * (1 - math.exp(-k * t)) / norm for t in _times(n)]


def _sig_staircase(n: int, p: ParamDict) -> list[float]:
    a, b, steps = p["from_level"] / 100.0, p["to_level"] / 100.0, p["steps"]
    return [a + (b - a) * min(int(t * steps), steps - 1) / (steps - 1) for t in _times(n)]


def _sig_gaussian(n: int, p: ParamDict) -> list[float]:
    base, peak = p["base"] / 100.0, p["peak"] / 100.0
    centre = p["center"] / 100.0
    sigma = max(p["width"] / 100.0, 1e-3) / 2.3548        # width = full width at half maximum
    return [base + (peak - base) * math.exp(-((t - centre) ** 2) / (2 * sigma ** 2)) for t in _times(n)]


def _sig_sinc(n: int, p: ParamDict) -> list[float]:
    lobes = p["lobes"]

    def shape(t: float) -> float:
        x = (t - 0.5) * 2 * lobes
        return 1.0 if x == 0 else math.sin(math.pi * x) / (math.pi * x)
    return _scaled(p, shape, n)


def _sig_damped(n: int, p: ParamDict) -> list[float]:
    c, decay = p["cycles"], p["decay"]
    return _scaled(p, lambda t: math.sin(2 * math.pi * c * t) * math.exp(-decay * t), n)


def _sig_chirp(n: int, p: ParamDict) -> list[float]:
    f0, f1 = p["f_start"], p["f_end"]
    return _scaled(p, lambda t: math.sin(2 * math.pi * (f0 * t + (f1 - f0) * t * t / 2)), n)


def _sig_noise(n: int, p: ParamDict) -> list[float]:
    rng = random.Random(p["seed"])
    gaussian = p["distribution"] == "gaussian"

    def draw() -> float:
        if gaussian:
            return max(-1.0, min(1.0, rng.gauss(0.0, 1 / 3)))
        return rng.uniform(-1.0, 1.0)
    amp, off = p["amplitude"] / 100.0, p["offset"] / 100.0
    return [off + amp * draw() for _ in range(n)]


def _sig_formula(n: int, p: ParamDict) -> list[float]:
    try:
        code = compile_formula(p["expression"])
    except FormulaError:
        return [0.0] * n
    return [evaluate_formula(code, t) for t in _times(n)]


# --------------------------------------------------------------------------- effects
# Each effect function receives the values of its region and returns as many values.
def _fx_times(values: Sequence[float]) -> list[float]:
    n = len(values)
    return [i / n for i in range(n)]


def _fx_gain(v: list[float], p: ParamDict) -> list[float]:
    g = p["factor"] / 100.0
    return [x * g for x in v]


def _fx_shift(v: list[float], p: ParamDict) -> list[float]:
    d = p["amount"] / 100.0
    return [x + d for x in v]


def _fx_fade(v: list[float], p: ParamDict) -> list[float]:
    def env(t: float) -> float:
        t = t if p["direction"] == "in" else 1 - t
        return 0.5 - 0.5 * math.cos(math.pi * t) if p["curve"] == "smooth" else t
    n = len(v)
    # the last point of a fade-in / first point of a fade-out reach the full level
    times = [i / (n - 1) for i in range(n)] if n > 1 else [1.0]
    return [x * env(t) for x, t in zip(v, times)]


def _fx_am(v: list[float], p: ParamDict) -> list[float]:
    c, depth = p["cycles"], p["depth"] / 100.0
    return [x * (1 - depth * (1 - math.cos(2 * math.pi * c * t)) / 2) for x, t in zip(v, _fx_times(v))]


def _fx_decay(v: list[float], p: ParamDict) -> list[float]:
    rate = p["rate"]
    return [x * math.exp(-rate * t) for x, t in zip(v, _fx_times(v))]


def _fx_add_tone(v: list[float], p: ParamDict) -> list[float]:
    c, level, ph = p["cycles"], p["level"] / 100.0, p["phase"] / 360.0
    return [x + level * math.sin(2 * math.pi * (c * t + ph)) for x, t in zip(v, _fx_times(v))]


def _fx_add_noise(v: list[float], p: ParamDict) -> list[float]:
    rng, level = random.Random(p["seed"]), p["level"] / 100.0
    return [x + level * rng.uniform(-1.0, 1.0) for x in v]


def _fx_clip(v: list[float], p: ParamDict) -> list[float]:
    lo, hi = sorted((p["low"] / 100.0, p["high"] / 100.0))
    return [min(max(x, lo), hi) for x in v]


def _fx_quantize(v: list[float], p: ParamDict) -> list[float]:
    step = 2.0 / (p["levels"] - 1)
    return [round((x + 1) / step) * step - 1 for x in v]


def _fx_smooth(v: list[float], p: ParamDict) -> list[float]:
    """Moving average; the window is clipped at the region edges."""
    n, half = len(v), p["window"] // 2
    prefix = [0.0]
    for x in v:
        prefix.append(prefix[-1] + x)
    out: list[float] = []
    for i in range(n):
        a, b = max(0, i - half), min(n, i + half + 1)
        out.append((prefix[b] - prefix[a]) / (b - a))
    return out


def _fx_invert(v: list[float], _p: ParamDict) -> list[float]:
    return [-x for x in v]


def _fx_reverse(v: list[float], _p: ParamDict) -> list[float]:
    return v[::-1]


def _fx_rectify(v: list[float], p: ParamDict) -> list[float]:
    return [abs(x) for x in v] if p["mode"] == "full" else [max(x, 0.0) for x in v]


def _fx_repeat(v: list[float], p: ParamDict) -> list[float]:
    """Squeeze the region ``count`` times and play the copies one after another."""
    n, count = len(v), p["count"]
    # point i plays the original at copy-local position frac(i * count / n), i.e. index (i * count) mod n;
    # integer arithmetic keeps it exact (no 1.9999 -> 1 rounding)
    return [v[(i * count) % n] for i in range(n)]


def _fx_normalize(v: list[float], p: ParamDict) -> list[float]:
    peak = max((abs(x) for x in v), default=0.0)
    if peak == 0:
        return list(v)
    k = p["peak"] / 100.0 / peak
    return [x * k for x in v]


# --------------------------------------------------------------------------- catalog
@dataclass(frozen=True)
class Element:
    kind: str
    category: str
    params: tuple[Param, ...]
    func: ElementFunc

    def defaults(self) -> ParamDict:
        return {p.name: p.default for p in self.params}

    def param(self, name: str) -> Param | None:
        return next((p for p in self.params if p.name == name), None)

    def coerce_params(self, params: ParamDict | None) -> ParamDict:
        """Full parameter set: defaults, overridden by the valid entries of ``params``."""
        result = self.defaults()
        for p in self.params:
            if params and p.name in params:
                result[p.name] = p.coerce(params[p.name])
        return result

    def preview(self, n: int = 48) -> list[float]:
        """Small sample of what the element does, for icons (effects are shown on a sine)."""
        params = self.defaults()
        if self.category == SIGNAL:
            return [clamp(x) for x in self.func(n, params)]
        base = [0.6 * math.sin(2 * math.pi * 2 * i / n) for i in range(n)]
        return [clamp(x) for x in self.func(base, params)]


def _signal(kind: str, func: ElementFunc, *params: Param) -> Element:
    return Element(kind, SIGNAL, (DURATION, *params), func)


def _effect(kind: str, func: ElementFunc, *params: Param) -> Element:
    return Element(kind, EFFECT, (*params, *REGION), func)


_ELEMENT_LIST = (
    # ---- periodic shapes
    _signal("sine", _sig_sine, _cycles(), Param("phase", default=0.0, minimum=-360, maximum=360, step=15,
                                                  suffix=" °"), AMPLITUDE, OFFSET),
    _signal("square", _sig_square, _cycles(), _pct("duty", 50.0, 1.0, 99.0), AMPLITUDE, OFFSET),
    _signal("triangle", _sig_triangle, _cycles(), _pct("symmetry", 50.0, 0.0, 100.0), AMPLITUDE, OFFSET),
    _signal("sawtooth", _sig_sawtooth, _cycles(), Param("direction", "choice", "up", choices=("up", "down")),
            AMPLITUDE, OFFSET),
    _signal("trapezoid", _sig_trapezoid, _cycles(), _pct("rise", 10.0, 0.0, 100.0),
            _pct("width", 40.0, 0.0, 100.0), _pct("fall", 10.0, 0.0, 100.0), _level("low", 0.0), _level("high", 100.0)),
    # ---- levels and transitions
    _signal("hold", _sig_hold, _level("level", 0.0)),
    _signal("ramp", _sig_ramp, _level("from_level", -100.0), _level("to_level", 100.0)),
    _signal("exponential", _sig_exponential, _level("from_level", -100.0), _level("to_level", 100.0),
            Param("curvature", default=5.0, minimum=0.1, maximum=30.0, step=0.5)),
    _signal("staircase", _sig_staircase, Param("steps", "int", 5, minimum=2, maximum=256, decimals=0),
            _level("from_level", -100.0), _level("to_level", 100.0)),
    # ---- pulses and transients
    _signal("gaussian", _sig_gaussian, _level("base", 0.0), _level("peak", 100.0), _pct("width", 30.0, 1.0, 100.0),
            _pct("center", 50.0, 0.0, 100.0)),
    _signal("sinc", _sig_sinc, Param("lobes", default=6.0, minimum=1.0, maximum=100.0, step=1.0), AMPLITUDE, OFFSET),
    _signal("damped", _sig_damped, _cycles(8.0), Param("decay", default=5.0, minimum=0.0, maximum=50.0, step=0.5),
            AMPLITUDE, OFFSET),
    _signal("chirp", _sig_chirp, Param("f_start", default=1.0, minimum=0.0, maximum=1000.0, step=1.0, decimals=2),
            Param("f_end", default=12.0, minimum=0.0, maximum=1000.0, step=1.0, decimals=2), AMPLITUDE, OFFSET),
    _signal("noise", _sig_noise, Param("distribution", "choice", "uniform", choices=("uniform", "gaussian")),
            AMPLITUDE, OFFSET, SEED),
    _signal("formula", _sig_formula, Param("expression", "text", "sin(2*pi*3*t) * exp(-2*t)")),
    # ---- effects
    _effect("gain", _fx_gain, _pct("factor", 50.0, -400.0, 400.0)),
    _effect("shift", _fx_shift, _pct("amount", 20.0, -200.0, 200.0, unit=DELTA)),
    _effect("fade", _fx_fade, Param("direction", "choice", "in", choices=("in", "out")),
            Param("curve", "choice", "linear", choices=("linear", "smooth"))),
    _effect("am", _fx_am, _cycles(4.0), _pct("depth", 80.0, 0.0, 100.0)),
    _effect("decay", _fx_decay, Param("rate", default=3.0, minimum=0.0, maximum=50.0, step=0.5)),
    _effect("add_tone", _fx_add_tone, _cycles(20.0), _pct("level", 15.0, 0.0, 200.0, unit=VPP),
            Param("phase", default=0.0, minimum=-360, maximum=360, step=15, suffix=" °")),
    _effect("add_noise", _fx_add_noise, _pct("level", 10.0, 0.0, 200.0, unit=VPP), SEED),
    _effect("clip", _fx_clip, _level("low", -50.0), _level("high", 50.0)),
    _effect("quantize", _fx_quantize, Param("levels", "int", 8, minimum=2, maximum=4096, decimals=0)),
    _effect("smooth", _fx_smooth, Param("window", "int", 15, minimum=2, maximum=2001, step=2, decimals=0)),
    _effect("invert", _fx_invert),
    _effect("reverse", _fx_reverse),
    _effect("rectify", _fx_rectify, Param("mode", "choice", "full", choices=("full", "half"))),
    _effect("repeat", _fx_repeat, Param("count", "int", 3, minimum=2, maximum=200, decimals=0)),
    _effect("normalize", _fx_normalize, _pct("peak", 100.0, 1.0, 100.0)),
)

ELEMENTS: dict[str, Element] = {e.kind: e for e in _ELEMENT_LIST}
SIGNAL_KINDS = tuple(e.kind for e in _ELEMENT_LIST if e.category == SIGNAL)
EFFECT_KINDS = tuple(e.kind for e in _ELEMENT_LIST if e.category == EFFECT)
PARAM_NAMES = tuple(sorted({p.name for e in _ELEMENT_LIST for p in e.params}))
CHOICES = tuple(sorted({c for e in _ELEMENT_LIST for p in e.params for c in p.choices}))


# --------------------------------------------------------------------------- formula
def _sign(x: float) -> float:
    return float((x > 0) - (x < 0))


_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos,
    "atan": math.atan, "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "exp": math.exp,
    "log": math.log, "log10": math.log10, "sqrt": math.sqrt, "abs": abs, "floor": math.floor,
    "ceil": math.ceil, "min": min, "max": max,
    "sign": _sign,
    "frac": _frac,
}
_CONSTANTS: dict[str, float] = {"pi": math.pi, "e": math.e}
FORMULA_NAMES = ("t", *_CONSTANTS, *_FUNCTIONS)
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call, ast.Name,
    ast.Load, ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.USub, ast.UAdd, ast.Not, ast.And, ast.Or, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq,
)


class _FloatConstants(ast.NodeTransformer):
    """Integers become floats, so that a huge power overflows at once instead of hanging."""

    def visit_Constant(self, node: ast.Constant) -> ast.Constant:
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise FormulaError(f"Only numbers are allowed, not {node.value!r}")
        return ast.copy_location(ast.Constant(float(node.value)), node)


def _check_node(node: ast.AST) -> None:
    """Raise ``FormulaError`` unless ``node`` is an allowed construct of a formula."""
    if not isinstance(node, _ALLOWED_NODES):
        raise FormulaError(f"Not allowed in a formula: {type(node).__name__}")
    if isinstance(node, ast.Name) and node.id not in FORMULA_NAMES:
        raise FormulaError(f"Unknown name: {node.id}")
    if isinstance(node, ast.Call) and not _is_listed_call(node):
        raise FormulaError("Only the listed functions can be called")


def _is_listed_call(node: ast.Call) -> bool:
    return isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS and not node.keywords


@lru_cache(maxsize=64)
def compile_formula(expression: str) -> CodeType:
    """Check and compile a math expression of ``t`` (0 ... 1 across the block)."""
    text = expression.strip()
    if not text:
        raise FormulaError("The formula is empty")
    if len(text) > MAX_FORMULA_LENGTH:
        raise FormulaError(f"The formula is longer than {MAX_FORMULA_LENGTH} characters")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"Syntax error: {exc.msg}") from None
    for node in ast.walk(tree):
        _check_node(node)
    tree = ast.fix_missing_locations(_FloatConstants().visit(tree))
    return compile(tree, "<formula>", "eval")


def evaluate_formula(code: CodeType, t: float) -> float:
    """Value of a compiled formula at ``t``; math errors (log(0), 1/0 ...) give 0."""
    namespace: dict[str, Any] = {"t": t, **_CONSTANTS, **_FUNCTIONS}
    try:
        # the code was vetted by compile_formula (whitelisted nodes and names) and has no builtins
        value = float(eval(code, {"__builtins__": {}}, namespace))  # pylint: disable=eval-used
    except (ArithmeticError, ValueError, TypeError):
        return 0.0
    return value if math.isfinite(value) else 0.0


# --------------------------------------------------------------------------- output range
LOAD_50 = 50.0
LOAD_HIGH_Z = math.inf
RANGE_LEVELS = "levels"          # output range entered as low / high level
RANGE_AMPLITUDE = "amplitude"    # entered as amplitude (Vpp) / offset
UNIT_VOLTS = "volts"             # block levels shown in volts
UNIT_PERCENT = "percent"         # block levels shown in % of the range


def levels_to_amplitude(low: float, high: float) -> tuple[float, float]:
    """(low, high) volts -> (amplitude Vpp, offset V)."""
    return high - low, (high + low) / 2


def amplitude_to_levels(amplitude: float, offset: float) -> tuple[float, float]:
    """(amplitude Vpp, offset V) -> (low, high) volts."""
    return offset - amplitude / 2, offset + amplitude / 2


def percent_to_volts(unit: str, percent: float, amplitude: float, offset: float) -> float:
    """Volts meant by a parameter in % (see LEVEL, VPP, DELTA) for a given output range."""
    if unit == LEVEL:
        return offset + percent / 100.0 * amplitude / 2
    if unit == VPP:
        return percent / 100.0 * amplitude
    if unit == DELTA:
        return percent / 100.0 * amplitude / 2
    raise ValueError(f"No volt unit: {unit!r}")


def volts_to_percent(unit: str, volts: float, amplitude: float, offset: float) -> float:
    if amplitude <= 0:
        raise ValueError("The amplitude must be positive")
    if unit == LEVEL:
        return (volts - offset) / (amplitude / 2) * 100.0
    if unit == VPP:
        return volts / amplitude * 100.0
    if unit == DELTA:
        return volts / (amplitude / 2) * 100.0
    raise ValueError(f"No volt unit: {unit!r}")


def output_problems(amplitude: float, offset: float, load: float) -> list[tuple[str, dict[str, float]]]:
    """Why the instrument would refuse (or silently change) this output range.

    Returns (code, values) pairs; codes: ``order`` (high level not above low level),
    ``amplitude_low``, ``amplitude_high`` (Vpp outside the range for the load) and ``peak``
    (|offset| + Vpp/2 above the maximum voltage for the load). Empty list = fine.
    """
    high_z = math.isinf(load)
    vpp_min, vpp_max = Limits.AMPLITUDE_VPP_HIGHZ if high_z else Limits.AMPLITUDE_VPP_50
    v_max = Limits.OFFSET_HIGHZ if high_z else Limits.OFFSET_50
    eps = 1e-9
    if amplitude <= 0:
        return [("order", {})]
    problems: list[tuple[str, dict[str, float]]] = []
    if amplitude < vpp_min - eps:
        problems.append(("amplitude_low", {"vpp": amplitude, "min": vpp_min}))
    if amplitude > vpp_max + eps:
        problems.append(("amplitude_high", {"vpp": amplitude, "max": vpp_max}))
    peak = abs(offset) + amplitude / 2
    if peak > v_max + eps:
        problems.append(("peak", {"peak": peak, "max": v_max}))
    return problems


def _load_to_json(load: float) -> str | float:
    return "highz" if math.isinf(load) else LOAD_50


def _load_from_json(value: Any) -> float:
    if isinstance(value, str) and value.lower() in ("highz", "inf", "infinity"):
        return LOAD_HIGH_Z
    if value is None:
        return LOAD_50
    number = float(value)
    return LOAD_HIGH_Z if math.isinf(number) or number >= 1e30 else LOAD_50


# --------------------------------------------------------------------------- model
@dataclass
class Block:
    """A placed element: its kind, its settings and, for an effect, the block it acts on."""

    kind: str
    params: ParamDict
    uid: int = 0
    target: int | None = None     # effects only: uid of a signal block, None = whole signal

    @property
    def element(self) -> Element:
        return ELEMENTS[self.kind]

    @property
    def category(self) -> str:
        return self.element.category

    def set_param(self, name: str, value: Any) -> Any:
        param = self.element.param(name)
        if param is None:
            raise KeyError(name)
        self.params[name] = param.coerce(value)
        return self.params[name]


@dataclass
class Composition:
    """A signal built from blocks, plus the output settings it is meant for."""

    segments: list[Block] = field(default_factory=list[Block])
    effects: list[Block] = field(default_factory=list[Block])
    points: int = DEFAULT_POINTS
    name: str = "SIGNAL"
    frequency: float = 1000.0
    amplitude: float = 1.0
    offset: float = 0.0
    description: str = ""
    load: float = LOAD_50                 # LOAD_50 or LOAD_HIGH_Z (sent as OUTP:LOAD)
    range_mode: str = RANGE_LEVELS        # how the output range is entered (display only)
    level_unit: str = UNIT_VOLTS          # how block levels are shown (display only)
    _next_uid: int = 1

    # ------------------------------------------------------------------ editing
    def _make(self, kind: str, category: str, params: ParamDict | None) -> Block:
        element = ELEMENTS.get(kind)
        if element is None or element.category != category:
            raise ValueError(f"Unknown {category} element: {kind}")
        block = Block(kind, element.coerce_params(params), self._next_uid)
        self._next_uid += 1
        return block

    def add_segment(self, kind: str, index: int | None = None, params: ParamDict | None = None) -> Block:
        block = self._make(kind, SIGNAL, params)
        self.segments.insert(len(self.segments) if index is None else max(0, index), block)
        return block

    def add_effect(self, kind: str, target: int | None = None, index: int | None = None,
                   params: ParamDict | None = None) -> Block:
        if target is not None and self.segment_index(target) is None:
            raise ValueError(f"No signal block {target}")
        block = self._make(kind, EFFECT, params)
        block.target = target
        self.effects.insert(len(self.effects) if index is None else max(0, index), block)
        return block

    def find(self, uid: int | None) -> Block | None:
        return next((b for b in (*self.segments, *self.effects) if b.uid == uid), None)

    def segment_index(self, uid: int | None) -> int | None:
        return next((i for i, b in enumerate(self.segments) if b.uid == uid), None)

    def effects_on(self, uid: int) -> list[Block]:
        return [e for e in self.effects if e.target == uid]

    def remove(self, uid: int) -> None:
        """Remove a block; removing a signal block also removes the effects attached to it."""
        self.segments = [b for b in self.segments if b.uid != uid]
        self.effects = [b for b in self.effects if b.uid != uid and b.target != uid]

    def duplicate(self, uid: int) -> Block | None:
        """Copy a block right after itself (a signal block keeps copies of its own effects)."""
        block = self.find(uid)
        if block is None:
            return None
        if block.category == SIGNAL:
            position = self.segment_index(uid)
            copy_ = self.add_segment(block.kind, None if position is None else position + 1, block.params)
            for effect in self.effects_on(uid):
                self.add_effect(effect.kind, copy_.uid, self.effects.index(effect) + 1, effect.params)
            return copy_
        return self.add_effect(block.kind, block.target, self.effects.index(block) + 1, block.params)

    def move(self, uid: int, index: int) -> None:
        """Move a block to ``index``, counted in its list before the move (a drop position)."""
        items = self.segments if self.segment_index(uid) is not None else self.effects
        old = next((i for i, b in enumerate(items) if b.uid == uid), None)
        if old is None:
            return
        block = items.pop(old)
        if index > old:
            index -= 1
        items.insert(min(max(index, 0), len(items)), block)

    def clear(self) -> None:
        self.segments.clear()
        self.effects.clear()

    def move_boundary(self, index: int, position: float) -> None:
        """Drag the border between signal blocks ``index`` and ``index + 1`` to ``position`` (0 ... 1)."""
        if not 0 <= index < len(self.segments) - 1:
            return
        weights = [b.params["duration"] for b in self.segments]
        total = sum(weights)
        start = sum(weights[:index]) / total
        end = sum(weights[:index + 2]) / total
        pair = weights[index] + weights[index + 1]
        margin = MIN_DURATION / total
        position = min(max(position, start + margin), end - margin)
        left = (position - start) * total
        self.segments[index].set_param("duration", round(left, 3))
        self.segments[index + 1].set_param("duration", round(pair - left, 3))

    # ------------------------------------------------------------------ geometry
    def fractions(self) -> list[tuple[float, float]]:
        """(start, end) of every signal block as fractions of the period."""
        total = sum(b.params["duration"] for b in self.segments)
        spans: list[tuple[float, float]] = []
        pos = 0.0
        for b in self.segments:
            width = b.params["duration"] / total
            spans.append((pos, pos + width))
            pos += width
        return spans

    def spans(self) -> dict[int, tuple[int, int]]:
        """Point range [start, end) of every signal block (largest-remainder rounding)."""
        n = self.points
        total = sum(b.params["duration"] for b in self.segments)
        if not self.segments or total <= 0:
            return {}
        exact = [b.params["duration"] / total * n for b in self.segments]
        counts = [int(x) for x in exact]
        by_remainder = sorted(range(len(exact)), key=lambda i: exact[i] - counts[i], reverse=True)
        for i in by_remainder[:n - sum(counts)]:
            counts[i] += 1
        result: dict[int, tuple[int, int]] = {}
        pos = 0
        for b, count in zip(self.segments, counts):
            result[b.uid] = (pos, pos + count)
            pos += count
        return result

    def region(self, effect: Block, spans: dict[int, tuple[int, int]] | None = None) -> tuple[int, int]:
        """Point range [start, end) an effect works on."""
        spans = self.spans() if spans is None else spans
        a, b = (0, self.points) if effect.target is None else spans.get(effect.target, (0, 0))
        length = b - a
        start, end = sorted((effect.params["start"], effect.params["end"]))
        return a + round(length * start / 100.0), a + round(length * end / 100.0)

    # ------------------------------------------------------------------ rendering
    def render_raw(self) -> list[float]:
        """The composed points before the final ±1 limit (may exceed full scale)."""
        lo, hi = Limits.ARB_POINTS
        if not lo <= self.points <= hi:
            raise ValueError(f"A waveform needs between {lo} and {hi} points")
        values = [0.0] * self.points
        spans = self.spans()
        for block in self.segments:
            a, b = spans[block.uid]
            if b > a:
                values[a:b] = block.element.func(b - a, block.params)
        for effect in self.effects:
            a, b = self.region(effect, spans)
            if b > a:
                values[a:b] = effect.element.func(values[a:b], effect.params)
        return [v if math.isfinite(v) else 0.0 for v in values]

    def render(self) -> list[float]:
        return [clamp(v) for v in self.render_raw()]

    @staticmethod
    def count_clipped(raw: Sequence[float]) -> int:
        return sum(1 for v in raw if abs(v) > 1.0 + 1e-9)

    def to_waveform(self) -> ArbWaveform:
        return ArbWaveform(self.name, self.render(), self.frequency, self.amplitude, self.offset, self.description)

    # ------------------------------------------------------------------ storage
    def to_dict(self) -> dict[str, Any]:
        index = {b.uid: i for i, b in enumerate(self.segments)}
        return {
            "format": FILE_FORMAT,
            "version": FILE_VERSION,
            "name": self.name,
            "description": self.description,
            "frequency": self.frequency,
            "amplitude": self.amplitude,
            "offset": self.offset,
            "load": _load_to_json(self.load),
            "range_mode": self.range_mode,
            "level_unit": self.level_unit,
            "points": self.points,
            "segments": [{"kind": b.kind, "params": copy.deepcopy(b.params)} for b in self.segments],
            "effects": [{"kind": b.kind, "params": copy.deepcopy(b.params), "target": None if b.target is None else index.get(b.target)}
                        for b in self.effects],
        }

    @classmethod
    def from_dict(cls, data: object) -> "Composition":
        if not isinstance(data, dict) or cast(ParamDict, data).get("format") != FILE_FORMAT:
            raise SignalFileError("Not a signal-builder file")
        data = cast(ParamDict, data)
        if int(data.get("version", 0)) > FILE_VERSION:
            raise SignalFileError("This file was written by a newer version of the application")
        lo, hi = Limits.ARB_POINTS
        try:
            comp = cls(
                points=min(max(int(data.get("points", DEFAULT_POINTS)), lo), hi),
                name=str(data.get("name", "SIGNAL")),
                frequency=float(data.get("frequency", 1000.0)),
                amplitude=float(data.get("amplitude", 1.0)),
                offset=float(data.get("offset", 0.0)),
                description=str(data.get("description", "")),
                load=_load_from_json(data.get("load")),
            )
            if data.get("range_mode") in (RANGE_LEVELS, RANGE_AMPLITUDE):
                comp.range_mode = data["range_mode"]
            if data.get("level_unit") in (UNIT_VOLTS, UNIT_PERCENT):
                comp.level_unit = data["level_unit"]
            comp._load_blocks(data)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise SignalFileError(f"Corrupted signal file: {exc}") from exc
        return comp

    def _load_blocks(self, data: ParamDict) -> None:
        """Add the signal blocks, then the effects, described by a file's ``data``."""
        for item in data.get("segments", []):
            self.add_segment(str(item["kind"]), params=dict(item.get("params") or {}))
        for item in data.get("effects", []):
            target = item.get("target")
            target_uid = None if target is None else self.segments[int(target)].uid
            self.add_effect(str(item["kind"]), target_uid, params=dict(item.get("params") or {}))

    def clone(self) -> "Composition":
        return Composition.from_dict(self.to_dict())


def save_composition(comp: Composition, path: str | Path) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")     # never destroy an existing file on failure
    tmp.write_text(json.dumps(comp.to_dict(), indent=1), encoding="utf-8")
    tmp.replace(path)


def load_composition(path: str | Path) -> Composition:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise SignalFileError(f"Cannot read {path.name}: {exc}") from exc
    try:
        return Composition.from_dict(json.loads(text))
    except json.JSONDecodeError as exc:
        raise SignalFileError(f"{path.name} is not a valid signal file: {exc}") from exc


# --------------------------------------------------------------------------- model library
def model_name(text: str) -> str:
    """A user-typed model name made safe to use as a file name (may be empty)."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip().strip(".")[:64].strip()


def model_file(directory: str | Path, name: str) -> Path:
    return Path(directory) / (model_name(name) + FILE_SUFFIX)


def list_models(directory: str | Path) -> list[str]:
    """Names of the models saved in ``directory`` (alphabetical, case-insensitive)."""
    try:
        names = [p.stem for p in Path(directory).glob("*" + FILE_SUFFIX) if p.is_file()]
    except OSError:
        return []
    return sorted(names, key=str.casefold)


def save_model(comp: Composition, name: str, directory: str | Path) -> Path:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = model_file(directory, name)
    save_composition(comp, path)
    return path


def delete_model(directory: str | Path, name: str) -> None:
    model_file(directory, name).unlink(missing_ok=True)


# --------------------------------------------------------------------------- examples
def _preset_burst() -> Composition:
    c = Composition(name="BURST")
    c.add_segment("hold", params={"duration": 1})
    tone = c.add_segment("sine", params={"duration": 2, "cycles": 12})
    c.add_segment("hold", params={"duration": 1})
    c.add_effect("fade", tone.uid, params={"direction": "in", "curve": "smooth", "end": 30})
    c.add_effect("fade", tone.uid, params={"direction": "out", "curve": "smooth", "start": 70})
    return c


def _preset_heartbeat() -> Composition:
    c = Composition(name="HEART", frequency=1.2)
    pulses: tuple[tuple[str, dict[str, float]], ...] = (
        ("hold", {"duration": 1.0}),
        ("gaussian", {"duration": 1.0, "peak": 15, "width": 60}),        # P
        ("hold", {"duration": 0.5}),
        ("gaussian", {"duration": 0.2, "peak": -12, "width": 60}),       # Q
        ("gaussian", {"duration": 0.3, "peak": 100, "width": 55}),       # R
        ("gaussian", {"duration": 0.25, "peak": -25, "width": 60}),      # S
        ("hold", {"duration": 1.0}),
        ("gaussian", {"duration": 1.5, "peak": 30, "width": 70}),        # T
        ("hold", {"duration": 2.5}),
    )
    for kind, params in pulses:
        c.add_segment(kind, params=params)
    return c


def _preset_ringing() -> Composition:
    c = Composition(name="RINGING")
    c.add_segment("hold", params={"duration": 1, "level": -60})
    c.add_segment("trapezoid", params={"duration": 2, "rise": 5, "width": 85, "fall": 5, "low": -60, "high": 60})
    ring = c.add_segment("damped", params={"duration": 2, "cycles": 10, "decay": 6, "amplitude": 30, "offset": -60})
    c.add_segment("hold", params={"duration": 1, "level": -60})
    c.add_effect("smooth", ring.uid, params={"window": 5})
    return c


def _preset_staircase() -> Composition:
    c = Composition(name="STAIRS")
    c.add_segment("staircase", params={"duration": 3, "steps": 8, "from_level": -80, "to_level": 80})
    c.add_segment("hold", params={"duration": 0.5, "level": 80})
    c.add_segment("exponential", params={"duration": 1.5, "from_level": 80, "to_level": -80, "curvature": 6})
    c.add_effect("add_noise", params={"level": 3})
    return c


def _preset_chirp() -> Composition:
    c = Composition(name="CHIRP")
    c.add_segment("chirp", params={"duration": 1, "f_start": 2, "f_end": 40})
    c.add_effect("am", params={"cycles": 1, "depth": 60})
    return c


NTC_TAU_AIR = 2.0      # s, P25 thermoprobe thermal time constant, still air at 25 C (datasheet table A)
NTC_TAU_WATER = 0.023  # s, P25 thermoprobe thermal time constant, plunge into water


def _exact_exponential(duration: float, tau: float, start: float, target: float) -> dict[str, float]:
    """Parameters of an ``exponential`` block that follows the true first-order response
    ``start -> target`` with time constant ``tau`` (s) and is cut after ``duration`` (s).

    The element always ends on ``to_level``, so ``to_level`` is set to where the true response
    is at the cut: the curve is then exactly ``start + (target - start) * (1 - exp(-t / tau))``.
    """
    k = duration / tau
    return {"duration": duration, "from_level": start, "curvature": k,
            "to_level": target + (start - target) * math.exp(-k)}


def _preset_ntc_l2a() -> Composition:
    """NTC liquid -> air test signal for the ``L2ACheck`` bench state: two fronts exactly 10 s apart.

    Levels are linear in temperature: T_liq = 26 C -> -60 %, T_air = 34 C -> +60 % (dT = 8 C).
    Responses are the exact first-order ones of the P25 thermoprobe: liquid -> air rises toward
    T_air with tau = 2 s (still air), air -> liquid falls toward T_liq with tau = 23 ms (plunge
    into water). Front 1 is cut after 5 s (91.8 % of the step) to fit the 10 s interval; front 2 is
    identical over those 5 s and then runs on to T_air (16 s = 8 tau), so the period loops back
    straight into the first drop (no AIR plateau at the start).

    One point is 10 ms (100 Hz detector rate) and every block is a whole number of points. The
    34 s period is 1/34 Hz = 0.029412 Hz at the instrument's 10 uHz resolution (< 1 ppm off).
    """
    liquid, air = -60.0, 60.0
    front, drop, interval = 5.0, 0.2, 10.0     # s; the drop lasts 8.7 tau water (leaves < 0.02 %)

    rise1 = _exact_exponential(front, NTC_TAU_AIR, liquid, air)
    c = Composition(
        name="NTCL2A", points=3400, frequency=round(1 / 34, 6),
        description="NTC P25 L2ACheck: drop to LIQUID, LIQUID 8 s, front 5 s, LIQUID 5 s, front 16 s "
                    "(exact tau air 2 s, tau water 23 ms); interval between fronts = 10 s",
    )
    c.add_segment("exponential", params=_exact_exponential(drop, NTC_TAU_WATER, air, liquid))
    c.add_segment("hold", params={"duration": 8 - drop, "level": liquid})
    c.add_segment("exponential", params=rise1)                                            # front 1
    c.add_segment("exponential", params=_exact_exponential(drop, NTC_TAU_WATER, rise1["to_level"], liquid))
    c.add_segment("hold", params={"duration": interval - front - drop, "level": liquid})
    c.add_segment("exponential", params=_exact_exponential(16.0, NTC_TAU_AIR, liquid, air))   # front 2
    return c


PRESETS: dict[str, Callable[[], Composition]] = {
    "burst": _preset_burst,
    "heartbeat": _preset_heartbeat,
    "ringing": _preset_ringing,
    "staircase": _preset_staircase,
    "chirp": _preset_chirp,
    "ntc_l2a": _preset_ntc_l2a,
}
