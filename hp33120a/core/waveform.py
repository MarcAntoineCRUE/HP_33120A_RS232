"""Arbitrary waveform model: generators, editing helpers and file storage.

No GUI and no instrument access here, so a waveform can be prepared, saved and
loaded with no instrument connected (and tested without Qt).

A waveform is a list of normalized points (-1.0 ... +1.0) covering exactly one
period, as expected by ``DATA VOLATILE`` on the 33120A.
"""

from __future__ import annotations

import csv
import json
import math
import random
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence, cast

from .instrument import Limits

FILE_FORMAT = "hp33120a-arb"
FILE_VERSION = 1
FILE_SUFFIX = ".hpwf"
DEFAULT_POINTS = 256

_NAME_RE = re.compile(r"^[A-Za-z]\w{0,7}$", re.ASCII)


class WaveformFileError(ValueError):
    """The file is not a valid waveform file."""


def is_valid_name(name: str) -> bool:
    """33120A names: up to 8 characters, a letter first, then letters, digits or ``_``."""
    return bool(_NAME_RE.match(name))


def clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


# --------------------------------------------------------------------------- generators
# Each generator maps a phase 0 <= x < 1 (and the "symmetry / duty" percentage) to a value in -1 ... +1.
Generator = Callable[[float, float], float]


def _phase_only(func: Callable[[float], float]) -> Generator:
    """Adapt a generator that does not depend on the duty parameter."""
    def generator(x: float, *_duty: float) -> float:
        return func(x)
    return generator


def _sine(x: float) -> float:
    return math.sin(2 * math.pi * x)


def _square(x: float, duty: float) -> float:
    return 1.0 if x < duty / 100.0 else -1.0


def _triangle(x: float, duty: float) -> float:
    s = min(max(duty / 100.0, 1e-6), 1 - 1e-6)   # position of the peak
    return -1 + 2 * x / s if x < s else 1 - 2 * (x - s) / (1 - s)


def _ramp(x: float) -> float:
    return 2 * x - 1


def _pulse(x: float, duty: float) -> float:
    return 1.0 if x < duty / 100.0 else 0.0


def _gaussian(x: float, duty: float) -> float:
    sigma = max(duty, 1.0) / 100.0 / 4
    return 2 * math.exp(-((x - 0.5) ** 2) / (2 * sigma ** 2)) - 1


def _sinc(x: float) -> float:
    t = (x - 0.5) * 16
    return 1.0 if t == 0 else math.sin(math.pi * t) / (math.pi * t)


def _exp_rise(x: float) -> float:
    return 2 * (1 - math.exp(-5 * x)) / (1 - math.exp(-5)) - 1


def _exp_fall(x: float) -> float:
    return 2 * (math.exp(-5 * x) - math.exp(-5)) / (1 - math.exp(-5)) - 1


def _flat(*_args: float) -> float:
    return 0.0


GENERATORS: dict[str, Generator] = {
    "sine": _phase_only(_sine),
    "square": _square,
    "triangle": _triangle,
    "ramp": _phase_only(_ramp),
    "pulse": _pulse,
    "gaussian": _gaussian,
    "sinc": _phase_only(_sinc),
    "exp_rise": _phase_only(_exp_rise),
    "exp_fall": _phase_only(_exp_fall),
    "noise": _flat,       # handled in generate() (needs a random generator)
    "flat": _flat,
}

#: generators for which the "symmetry / duty" parameter is meaningful
USES_DUTY = ("square", "triangle", "pulse", "gaussian")


def generate(kind: str, points: int = DEFAULT_POINTS, cycles: float = 1.0,
             amplitude: float = 1.0, offset: float = 0.0, duty: float = 50.0,
             seed: int = 33120) -> list[float]:
    """Build one period of ``kind`` repeated ``cycles`` times, scaled and clamped to -1 ... +1."""
    if kind not in GENERATORS:
        raise ValueError(f"Unknown waveform kind: {kind}")
    lo, hi = Limits.ARB_POINTS
    if not lo <= points <= hi:
        raise ValueError(f"A waveform needs between {lo} and {hi} points")
    rng = random.Random(seed)
    result: list[float] = []
    for i in range(points):
        phase = (i / points) * cycles
        value = rng.uniform(-1, 1) if kind == "noise" else GENERATORS[kind](phase % 1.0, duty)
        result.append(clamp(offset + amplitude * value))
    return result


# --------------------------------------------------------------------------- editing helpers
def resample(values: Sequence[float], count: int) -> list[float]:
    """Linear resampling of one period to ``count`` points."""
    if count < 1:
        raise ValueError("count must be positive")
    n = len(values)
    if n == 0:
        return [0.0] * count
    if n == 1:
        return [values[0]] * count
    out: list[float] = []
    for i in range(count):
        pos = i * n / count          # periodic: point n is point 0 again
        j = int(pos)
        frac = pos - j
        a, b = values[j % n], values[(j + 1) % n]
        out.append(a + (b - a) * frac)
    return out


def normalize(values: Sequence[float]) -> list[float]:
    """Scale so that the largest excursion reaches exactly ±1 (offset is kept)."""
    peak = max((abs(v) for v in values), default=0.0)
    return list(values) if peak == 0 else [v / peak for v in values]


def invert(values: Sequence[float]) -> list[float]:
    return [-v for v in values]


def reverse(values: Sequence[float]) -> list[float]:
    return list(reversed(values))


def smooth(values: Sequence[float], window: int = 5) -> list[float]:
    """Circular moving average."""
    n = len(values)
    if n == 0 or window <= 1:
        return list(values)
    half = window // 2
    return [sum(values[(i + k) % n] for k in range(-half, half + 1)) / (2 * half + 1) for i in range(n)]


def rotate(values: Sequence[float], shift: int) -> list[float]:
    n = len(values)
    if n == 0:
        return []
    shift %= n
    return list(values[-shift:]) + list(values[:-shift]) if shift else list(values)


def estimate_download_seconds(points: int, baud_rate: int = 9600) -> float:
    """Time to send ``points`` values (about 7 characters each, 10 bits per character)."""
    return points * 7 * 10 / baud_rate


# --------------------------------------------------------------------------- model
@dataclass
class ArbWaveform:
    """A named waveform plus the output settings it was designed for."""

    name: str = "MYWAVE"
    points: list[float] = field(default_factory=lambda: generate("sine"))
    frequency: float = 1000.0      # Hz, for the preview / when sent to the instrument
    amplitude: float = 1.0         # Vpp
    offset: float = 0.0            # V
    description: str = ""

    def validate(self, check_name: bool = True) -> None:
        lo, hi = Limits.ARB_POINTS
        if check_name and not is_valid_name(self.name):
            raise WaveformFileError(
                "Invalid name: up to 8 characters, starting with a letter (letters, digits, _)")
        if not lo <= len(self.points) <= hi:
            raise WaveformFileError(f"A waveform needs between {lo} and {hi} points, got {len(self.points)}")
        if not all(math.isfinite(p) for p in self.points):
            raise WaveformFileError("The waveform contains invalid (NaN/infinite) values")

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": FILE_FORMAT,
            "version": FILE_VERSION,
            "name": self.name,
            "description": self.description,
            "frequency": self.frequency,
            "amplitude": self.amplitude,
            "offset": self.offset,
            "points": [round(clamp(p), 6) for p in self.points],
        }

    @classmethod
    def from_dict(cls, data: object) -> "ArbWaveform":
        fields = _as_fields(data)
        if fields is None or fields.get("format") != FILE_FORMAT:
            raise WaveformFileError("Not a 33120A waveform file")
        if int(fields.get("version", 0)) > FILE_VERSION:
            raise WaveformFileError("This file was written by a newer version of the application")
        try:
            wave = cls(
                name=str(fields.get("name", "MYWAVE")),
                points=[float(p) for p in fields["points"]],
                frequency=float(fields.get("frequency", 1000.0)),
                amplitude=float(fields.get("amplitude", 1.0)),
                offset=float(fields.get("offset", 0.0)),
                description=str(fields.get("description", "")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise WaveformFileError(f"Corrupted waveform file: {exc}") from exc
        wave.points = [clamp(p) for p in wave.points]
        wave.validate()
        return wave


def _as_fields(data: object) -> dict[str, Any] | None:
    """``data`` as a string-keyed mapping, or None when it is not a dict."""
    if isinstance(data, dict):
        return cast("dict[str, Any]", data)
    return None


# --------------------------------------------------------------------------- files
def save_waveform(wave: ArbWaveform, path: str | Path) -> None:
    """Write ``wave`` to ``path``: ``.csv`` gives one value per line, anything else gives JSON."""
    wave.validate()
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["index", "value"])
            for i, p in enumerate(wave.points):
                writer.writerow([i, f"{clamp(p):.6f}"])
        return
    # write to a temporary file first so that a failure never destroys an existing file
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(wave.to_dict(), indent=1), encoding="utf-8")
    tmp.replace(path)


def load_waveform(path: str | Path) -> ArbWaveform:
    """Read a waveform saved by ``save_waveform`` (or a plain CSV of values)."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise WaveformFileError(f"Cannot read {path.name}: {exc}") from exc
    name = re.sub(r"\W", "", path.stem, flags=re.ASCII)[:8]
    if not name or not name[0].isalpha():
        name = ("W" + name)[:8]
    if path.suffix.lower() == ".csv":
        return _parse_csv(text, name)
    try:
        return ArbWaveform.from_dict(json.loads(text))
    except json.JSONDecodeError as exc:
        raise WaveformFileError(f"{path.name} is not a valid waveform file: {exc}") from exc


def _parse_csv(text: str, name: str) -> ArbWaveform:
    """Accept one value per line, or ``index,value`` rows (header optional)."""
    values: list[float] = []
    for row in csv.reader(text.splitlines()):
        row = [c.strip() for c in row if c.strip()]
        if not row:
            continue
        try:
            values.append(float(row[-1]))
        except ValueError:
            if values:
                raise WaveformFileError(f"Invalid value in CSV: {row[-1]!r}") from None
            continue   # header line
    peak = max((abs(v) for v in values), default=0.0)
    if peak > 1.0:      # not normalized: scale to full range instead of clipping
        values = [v / peak for v in values]
    wave = ArbWaveform(name=name, points=values)
    wave.validate()
    return wave
