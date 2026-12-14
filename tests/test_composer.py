"""Signal builder model: catalog, layout, effects, formula sandbox, storage."""

import math

import pytest

from hp33120a.core import composer as cp
from hp33120a.core import waveform as wf


def test_catalog_is_consistent():
    assert set(cp.SIGNAL_KINDS).isdisjoint(cp.EFFECT_KINDS)
    for kind, element in cp.ELEMENTS.items():
        defaults = element.defaults()
        for param in element.params:
            assert param.coerce(defaults[param.name]) == defaults[param.name], (kind, param.name)
        preview = element.preview(32)
        assert len(preview) == 32 and all(-1.0 <= v <= 1.0 for v in preview), kind
        if element.category == cp.SIGNAL:
            assert element.params[0].name == "duration"
        else:
            assert {"start", "end"} <= {p.name for p in element.params}


def test_every_element_renders_alone_and_as_effect():
    for kind in cp.SIGNAL_KINDS:
        comp = cp.Composition(points=257)
        comp.add_segment(kind)
        points = comp.render()
        assert len(points) == 257 and all(math.isfinite(v) and -1 <= v <= 1 for v in points), kind
    for kind in cp.EFFECT_KINDS:
        comp = cp.Composition(points=100)
        comp.add_segment("sine")
        comp.add_effect(kind)
        assert len(comp.render()) == 100, kind


def test_param_coercion():
    p = cp.ELEMENTS["square"].param("duty")
    assert p.coerce(150) == 99.0 and p.coerce("abc") == 50.0 and p.coerce(float("nan")) == 50.0
    steps = cp.ELEMENTS["staircase"].param("steps")
    assert steps.coerce(4.6) == 5 and isinstance(steps.coerce(4.6), int)
    assert cp.ELEMENTS["fade"].param("direction").coerce("sideways") == "in"
    block = cp.Composition().add_segment("sine", params={"cycles": -3, "unknown": 1})
    assert block.params["cycles"] == 0.25 and "unknown" not in block.params


def test_spans_share_points_exactly():
    comp = cp.Composition(points=1000)
    a = comp.add_segment("hold", params={"duration": 1})
    b = comp.add_segment("hold", params={"duration": 1})
    c = comp.add_segment("hold", params={"duration": 1})
    spans = comp.spans()
    assert spans[a.uid][0] == 0 and spans[c.uid][1] == 1000
    assert spans[a.uid][1] == spans[b.uid][0] and spans[b.uid][1] == spans[c.uid][0]
    assert sorted(e - s for s, e in spans.values()) == [333, 333, 334]


def test_timeline_levels_and_order():
    comp = cp.Composition(points=100)
    comp.add_segment("hold", params={"duration": 1, "level": 50})
    comp.add_segment("hold", params={"duration": 3, "level": -50})
    points = comp.render()
    assert points[:25] == [0.5] * 25 and points[25:] == [-0.5] * 75
    comp.move(comp.segments[1].uid, 0)
    assert comp.render()[:75] == [-0.5] * 75


def test_effect_targets_and_regions():
    comp = cp.Composition(points=100)
    first = comp.add_segment("hold", params={"level": 50})
    comp.add_segment("hold", params={"level": 50})
    comp.add_effect("invert", first.uid)
    points = comp.render()
    assert points[:50] == [-0.5] * 50 and points[50:] == [0.5] * 50

    comp.add_effect("gain", None, params={"factor": 200, "start": 75, "end": 100})
    points = comp.render()
    assert points[74] == 0.5 and points[75:] == [1.0] * 25
    assert comp.region(comp.effects[1]) == (75, 100)


def test_clipping_is_reported_and_normalize_fixes_it():
    comp = cp.Composition(points=64)
    comp.add_segment("sine")
    comp.add_effect("gain", params={"factor": 300})
    assert cp.Composition.count_clipped(comp.render_raw()) > 0
    assert max(comp.render()) == 1.0
    comp.add_effect("normalize", params={"peak": 80})
    assert cp.Composition.count_clipped(comp.render_raw()) == 0
    assert max(abs(v) for v in comp.render()) == pytest.approx(0.8)


def test_individual_effects():
    ramp = [i / 10 - 0.5 for i in range(10)]
    fx = {k: cp.ELEMENTS[k] for k in cp.EFFECT_KINDS}
    params = lambda k, **kw: fx[k].coerce_params(kw)                     # noqa: E731
    assert fx["reverse"].func(ramp, params("reverse")) == ramp[::-1]
    assert fx["clip"].func(ramp, params("clip", low=-20, high=20)) == pytest.approx(
        [max(min(v, 0.2), -0.2) for v in ramp])
    assert fx["rectify"].func([-0.5, 0.5], params("rectify", mode="half")) == [0.0, 0.5]
    assert fx["quantize"].func([0.1, 0.9], params("quantize", levels=3)) == pytest.approx([0.0, 1.0])
    fade = fx["fade"].func([1.0] * 5, params("fade", direction="in"))
    assert fade[0] == 0.0 and fade[-1] == 1.0
    assert fx["repeat"].func(list(range(6)), params("repeat", count=2)) == [0, 2, 4, 0, 2, 4]
    smooth = fx["smooth"].func([0.0, 0.0, 1.0, 0.0, 0.0], params("smooth", window=3))
    assert smooth == pytest.approx([0.0, 1 / 3, 1 / 3, 1 / 3, 0.0])


def test_move_boundary_keeps_total():
    comp = cp.Composition()
    for _ in range(3):
        comp.add_segment("hold", params={"duration": 2})
    comp.move_boundary(0, 0.5)
    weights = [b.params["duration"] for b in comp.segments]
    assert sum(weights) == pytest.approx(6) and weights[0] == pytest.approx(3) and weights[2] == 2
    comp.move_boundary(1, 2.0)                        # beyond the end: stays inside its pair
    assert comp.segments[2].params["duration"] >= cp.MIN_DURATION


def test_remove_and_duplicate_take_effects_along():
    comp = cp.Composition()
    seg = comp.add_segment("sine")
    comp.add_effect("fade", seg.uid)
    comp.add_effect("gain")
    copy_ = comp.duplicate(seg.uid)
    assert comp.segments[1] is copy_ and len(comp.effects_on(copy_.uid)) == 1
    comp.remove(seg.uid)
    assert [e.kind for e in comp.effects] == ["fade", "gain"] and comp.effects[0].target == copy_.uid
    with pytest.raises(ValueError):
        comp.add_effect("fade", target=9999)
    with pytest.raises(ValueError):
        comp.add_segment("fade")


def test_formula_sandbox():
    code = cp.compile_formula("1 if t < 0.5 else -1")
    assert cp.evaluate_formula(code, 0.2) == 1.0 and cp.evaluate_formula(code, 0.7) == -1.0
    assert cp.evaluate_formula(cp.compile_formula("log(t)"), 0.0) == 0.0          # math error -> 0
    assert cp.evaluate_formula(cp.compile_formula("9**9**9"), 0.5) == 0.0          # overflow, no hang
    for bad in ('__import__("os")', "t.real", "x + 1", "'text'", "lambda: 1", "[1, 2]", "", "sin(t, k=1)"):
        with pytest.raises(cp.FormulaError):
            cp.compile_formula(bad)
    comp = cp.Composition(points=8)
    comp.add_segment("formula", params={"expression": "not valid ("})
    assert comp.render() == [0.0] * 8


def test_presets_render_within_range():
    for name, factory in cp.PRESETS.items():
        comp = factory()
        assert comp.segments, name
        assert cp.Composition.count_clipped(comp.render_raw()) == 0, name
        comp.to_waveform().validate()


def test_ntc_l2a_preset_matches_the_l2acheck_signal():
    comp = cp.PRESETS["ntc_l2a"]()
    spans = [comp.spans()[b.uid] for b in comp.segments]
    assert spans == [(0, 600), (600, 620), (620, 1400), (1400, 1900), (1900, 1920), (1920, 2400), (2400, 4000)]
    assert comp.frequency == 0.025                                                  # 40 s, exact on the instrument
    assert (2400 - 1400) / comp.points / comp.frequency == pytest.approx(10.0, abs=1e-12)  # interval between fronts
    pts = comp.render()
    air, liquid, step, dt = 0.6, -0.6, 1.2, 0.01
    assert pts[0] == pytest.approx(air) and pts[1000] == pytest.approx(liquid)
    # liquid -> air fronts: exact tau = 2 s response, identical over the 5 s of front 1
    for start in (1400, 2400):
        for i in range(500):
            assert pts[start + i] == pytest.approx(liquid + step * (1 - math.exp(-i * dt / 2.0)), abs=1e-9)
        k = next(i for i in range(start, start + 500) if pts[i] >= liquid + 0.25 * step)
        assert k - start == 58                                                     # 25 % at 2 ln(4/3) = 0.575 s
    # air -> liquid drops: exact tau = 23 ms response, from wherever the signal was
    for start, top in ((600, air), (1900, liquid + step * (1 - math.exp(-5.0 / 2.0)))):   # front 1 cut at 5 s
        for i in range(20):
            assert pts[start + i] == pytest.approx(liquid + (top - liquid) * math.exp(-i * dt / 0.023), abs=1e-9)
    assert pts[1919] == pytest.approx(liquid, abs=1e-3)                              # settled before the hold
    assert pts[3999] == pytest.approx(air, abs=1e-3)                                 # loops onto the AIR plateau


def test_save_load_roundtrip(tmp_path):
    comp = cp.PRESETS["ringing"]()
    comp.add_effect("add_noise", comp.segments[0].uid, params={"seed": 7})
    comp.frequency, comp.description = 2500.0, "notes"
    path = tmp_path / "s.hpsig"
    cp.save_composition(comp, path)
    loaded = cp.load_composition(path)
    assert loaded.render() == comp.render()
    assert (loaded.frequency, loaded.description, loaded.points) == (2500.0, "notes", comp.points)
    assert loaded.effects[-1].target == loaded.segments[0].uid
    assert not list(tmp_path.glob("*.tmp"))


def test_load_rejects_bad_files(tmp_path):
    bad = tmp_path / "bad.hpsig"
    for text in ("not json", '{"format": "other"}',
                 '{"format": "hp33120a-signal", "segments": [{"kind": "warp"}]}',
                 '{"format": "hp33120a-signal", "segments": [], "effects": [{"kind": "gain", "target": 3}]}',
                 '{"format": "hp33120a-signal", "version": 99}'):
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(cp.SignalFileError):
            cp.load_composition(bad)
    assert issubclass(cp.SignalFileError, wf.WaveformFileError)


def test_output_range_conversions():
    assert cp.levels_to_amplitude(0.0, 5.0) == (5.0, 2.5)
    assert cp.amplitude_to_levels(5.0, 2.5) == (0.0, 5.0)
    amp, off = 5.0, 2.5                                      # 0 V ... 5 V
    assert cp.percent_to_volts(cp.LEVEL, -100, amp, off) == 0.0
    assert cp.percent_to_volts(cp.LEVEL, 100, amp, off) == 5.0
    assert cp.volts_to_percent(cp.LEVEL, 3.3, amp, off) == pytest.approx(32.0)
    assert cp.percent_to_volts(cp.VPP, 50, amp, off) == 2.5
    assert cp.percent_to_volts(cp.DELTA, 20, amp, off) == 0.5
    for unit in (cp.LEVEL, cp.VPP, cp.DELTA):
        assert cp.volts_to_percent(unit, cp.percent_to_volts(unit, 37.0, amp, off), amp, off) == pytest.approx(37.0)
    with pytest.raises(ValueError):
        cp.volts_to_percent(cp.LEVEL, 1.0, 0.0, 0.0)
    units = {(e.kind, p.name): p.unit for e in cp.ELEMENTS.values() for p in e.params}
    assert units[("hold", "level")] == cp.LEVEL and units[("sine", "amplitude")] == cp.VPP
    assert units[("add_tone", "level")] == cp.VPP and units[("square", "duty")] == ""


def test_output_problems():
    assert cp.output_problems(5.0, 2.5, cp.LOAD_50) == []            # exactly at the 5 V limit
    assert cp.output_problems(5.0, 2.5, cp.LOAD_HIGH_Z) == []
    assert [c for c, _ in cp.output_problems(6.0, 2.5, cp.LOAD_50)] == ["peak"]
    assert [c for c, _ in cp.output_problems(12.0, 0.0, cp.LOAD_50)] == ["amplitude_high", "peak"]
    assert [c for c, _ in cp.output_problems(0.06, 0.0, cp.LOAD_HIGH_Z)] == ["amplitude_low"]
    assert cp.output_problems(0.0, 0.0, cp.LOAD_50) == [("order", {})]


def test_load_and_display_options_are_saved(tmp_path):
    comp = cp.PRESETS["burst"]()
    comp.load, comp.range_mode, comp.level_unit = cp.LOAD_HIGH_Z, cp.RANGE_AMPLITUDE, cp.UNIT_PERCENT
    path = tmp_path / "z.hpsig"
    cp.save_composition(comp, path)
    assert '"load": "highz"' in path.read_text(encoding="utf-8")       # valid JSON, no Infinity
    loaded = cp.load_composition(path)
    assert (loaded.load, loaded.range_mode, loaded.level_unit) == (cp.LOAD_HIGH_Z, cp.RANGE_AMPLITUDE,
                                                                    cp.UNIT_PERCENT)
    data = comp.to_dict()
    for key in ("load", "range_mode", "level_unit"):                    # files from the first version
        del data[key]
    old = cp.Composition.from_dict(data)
    assert (old.load, old.range_mode, old.level_unit) == (cp.LOAD_50, cp.RANGE_LEVELS, cp.UNIT_VOLTS)
