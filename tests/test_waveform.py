"""Offline waveform model: generators, editing helpers, save / load."""

import json
import math
from pathlib import Path

import pytest

from hp33120a.core import waveform as wf


def test_generate_basic_shapes() -> None:
    for kind in wf.GENERATORS:
        points = wf.generate(kind, 128)
        assert len(points) == 128
        assert all(-1.0 <= p <= 1.0 for p in points), kind
    sine = wf.generate("sine", 64)
    assert sine[0] == pytest.approx(0.0)
    assert sine[16] == pytest.approx(1.0)
    assert wf.generate("sine", 100, cycles=2)[50] == pytest.approx(0.0, abs=1e-9)
    assert wf.generate("square", 100, duty=25).count(1.0) == 25


def test_generate_clamps_and_rejects_bad_size() -> None:
    assert max(wf.generate("sine", 64, amplitude=1.0, offset=0.5)) == 1.0
    with pytest.raises(ValueError):
        wf.generate("sine", 4)
    with pytest.raises(ValueError):
        wf.generate("sine", 20000)


def test_editing_helpers() -> None:
    assert wf.invert([0.5, -1.0]) == [-0.5, 1.0]
    assert wf.reverse([1, 2, 3]) == [3, 2, 1]
    assert max(wf.normalize([0.1, -0.25, 0.2])) == pytest.approx(0.8)
    assert len(wf.resample(wf.generate("sine", 100), 333)) == 333
    assert wf.resample([0.0, 1.0], 4) == pytest.approx([0.0, 0.5, 1.0, 0.5])
    assert wf.rotate([1, 2, 3, 4], 1) == [4, 1, 2, 3]
    flat = wf.smooth([0.0, 1.0] * 8, 2 * 4 + 1)
    assert max(flat) - min(flat) < 0.2


def test_name_validation() -> None:
    assert wf.is_valid_name("MYWAVE")
    assert wf.is_valid_name("a_1")
    assert not wf.is_valid_name("1ABC")
    assert not wf.is_valid_name("TOOLONGNAME")
    assert not wf.is_valid_name("")


def test_save_load_roundtrip(tmp_path: Path) -> None:
    wave = wf.ArbWaveform("TEST1", wf.generate("triangle", 200), 2500.0, 3.3, -0.5, "hello")
    path = tmp_path / "w.hpwf"
    wf.save_waveform(wave, path)
    loaded = wf.load_waveform(path)
    assert (loaded.name, loaded.frequency, loaded.amplitude, loaded.offset, loaded.description) == \
        ("TEST1", 2500.0, 3.3, -0.5, "hello")
    assert loaded.points == pytest.approx(wave.points, abs=1e-6)
    assert not list(tmp_path.glob("*.tmp"))


def test_csv_roundtrip_and_plain_csv(tmp_path: Path) -> None:
    wave = wf.ArbWaveform("CSVW", wf.generate("ramp", 64))
    path = tmp_path / "my wave-1.csv"
    wf.save_waveform(wave, path)
    loaded = wf.load_waveform(path)
    assert loaded.points == pytest.approx(wave.points, abs=1e-6)
    assert wf.is_valid_name(loaded.name)

    plain = tmp_path / "plain.csv"
    plain.write_text("\n".join(str(5 * math.sin(i / 3)) for i in range(40)), encoding="utf-8")
    scaled = wf.load_waveform(plain)
    assert len(scaled.points) == 40
    assert max(abs(p) for p in scaled.points) == pytest.approx(1.0)


@pytest.mark.parametrize("content", [
    "not json", "[]", json.dumps({"format": "other"}),
    json.dumps({"format": wf.FILE_FORMAT, "version": 1, "points": [0.0] * 3}),
    json.dumps({"format": wf.FILE_FORMAT, "version": 1, "points": ["a"] * 10}),
    json.dumps({"format": wf.FILE_FORMAT, "version": 99, "points": [0.0] * 10}),
])
def test_bad_files_raise_clean_errors(tmp_path: Path, content: str) -> None:
    path = tmp_path / "bad.hpwf"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(wf.WaveformFileError):
        wf.load_waveform(path)
    with pytest.raises(wf.WaveformFileError):
        wf.load_waveform(tmp_path / "missing.hpwf")


def test_save_rejects_invalid_waveform(tmp_path: Path) -> None:
    with pytest.raises(wf.WaveformFileError):
        wf.save_waveform(wf.ArbWaveform("BAD NAME", [0.0] * 16), tmp_path / "x.hpwf")
    assert not (tmp_path / "x.hpwf").exists()
