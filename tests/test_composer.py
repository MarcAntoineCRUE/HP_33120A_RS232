"""Signal builder model: catalog, layout, effects, formula sandbox, storage."""

import math
from pathlib import Path

import pytest

from hp33120a.core import composer as cp
from hp33120a.core import waveform as wf

DURATION = "duration"
LEVEL_KEY = "level"
SIGNAL_FORMAT = "hp33120a-signal"


def param_of(kind: str, name: str) -> cp.Param:
    """The named parameter of an element; the test fails if the element has no such parameter."""
    found = cp.ELEMENTS[kind].param(name)
    assert found is not None, (kind, name)
    return found


def test_catalog_is_consistent() -> None:
    assert set(cp.SIGNAL_KINDS).isdisjoint(cp.EFFECT_KINDS)
    for kind, element in cp.ELEMENTS.items():
        defaults = element.defaults()
        for param in element.params:
            assert param.coerce(defaults[param.name]) == defaults[param.name], (kind, param.name)
        preview = element.preview(32)
        assert len(preview) == 32, kind
        assert all(-1.0 <= v <= 1.0 for v in preview), kind
        if element.category == cp.SIGNAL:
            assert element.params[0].name == DURATION
        else:
            assert {"start", "end"} <= {p.name for p in element.params}


def test_every_element_renders_alone_and_as_effect() -> None:
    for kind in cp.SIGNAL_KINDS:
        comp = cp.Composition(points=257)
        comp.add_segment(kind)
        points = comp.render()
        assert len(points) == 257, kind
        assert all(math.isfinite(v) and -1 <= v <= 1 for v in points), kind
    for kind in cp.EFFECT_KINDS:
        comp = cp.Composition(points=100)
        comp.add_segment("sine")
        comp.add_effect(kind)
        assert len(comp.render()) == 100, kind


def test_param_coercion() -> None:
    p = param_of("square", "duty")
    assert p.coerce(150) == 99.0
    assert p.coerce("abc") == 50.0
    assert p.coerce(float("nan")) == 50.0
    steps = param_of("staircase", "steps")
    assert steps.coerce(4.6) == 5
    assert isinstance(steps.coerce(4.6), int)
    assert param_of("fade", "direction").coerce("sideways") == "in"
    block = cp.Composition().add_segment("sine", params={"cycles": -3, "unknown": 1})
    assert block.params["cycles"] == 0.25
    assert "unknown" not in block.params


def test_spans_share_points_exactly() -> None:
    comp = cp.Composition(points=1000)
    a = comp.add_segment("hold", params={DURATION: 1})
    b = comp.add_segment("hold", params={DURATION: 1})
    c = comp.add_segment("hold", params={DURATION: 1})
    spans = comp.spans()
    assert spans[a.uid][0] == 0
    assert spans[c.uid][1] == 1000
    assert spans[a.uid][1] == spans[b.uid][0]
    assert spans[b.uid][1] == spans[c.uid][0]
    assert sorted(e - s for s, e in spans.values()) == [333, 333, 334]


def test_timeline_levels_and_order() -> None:
    comp = cp.Composition(points=100)
    comp.add_segment("hold", params={DURATION: 1, LEVEL_KEY: 50})
    comp.add_segment("hold", params={DURATION: 3, LEVEL_KEY: -50})
    points = comp.render()
    assert points[:25] == [0.5] * 25
    assert points[25:] == [-0.5] * 75
    comp.move(comp.segments[1].uid, 0)
    assert comp.render()[:75] == [-0.5] * 75


def test_effect_targets_and_regions() -> None:
    comp = cp.Composition(points=100)
    first = comp.add_segment("hold", params={LEVEL_KEY: 50})
    comp.add_segment("hold", params={LEVEL_KEY: 50})
    comp.add_effect("invert", first.uid)
    points = comp.render()
    assert points[:50] == [-0.5] * 50
    assert points[50:] == [0.5] * 50

    comp.add_effect("gain", None, params={"factor": 200, "start": 75, "end": 100})
    points = comp.render()
    assert points[74] == 0.5
    assert points[75:] == [1.0] * 25
    assert comp.region(comp.effects[1]) == (75, 100)


def test_clipping_is_reported_and_normalize_fixes_it() -> None:
    comp = cp.Composition(points=64)
    comp.add_segment("sine")
    comp.add_effect("gain", params={"factor": 300})
    assert cp.Composition.count_clipped(comp.render_raw()) > 0
    assert max(comp.render()) == 1.0
    comp.add_effect("normalize", params={"peak": 80})
    assert cp.Composition.count_clipped(comp.render_raw()) == 0
    assert max(abs(v) for v in comp.render()) == pytest.approx(0.8)


def apply_effect(kind: str, data: list[float], **settings: object) -> list[float]:
    """Run one effect function directly on ``data`` with the given (coerced) settings."""
    element = cp.ELEMENTS[kind]
    return element.func(data, element.coerce_params(dict(settings)))


def test_individual_effects() -> None:
    ramp = [i / 10 - 0.5 for i in range(10)]
    assert apply_effect("reverse", ramp) == ramp[::-1]
    assert apply_effect("clip", ramp, low=-20, high=20) == pytest.approx(
        [max(min(v, 0.2), -0.2) for v in ramp])
    assert apply_effect("rectify", [-0.5, 0.5], mode="half") == [0.0, 0.5]
    assert apply_effect("quantize", [0.1, 0.9], levels=3) == pytest.approx([0.0, 1.0])
    fade = apply_effect("fade", [1.0] * 5, direction="in")
    assert fade[0] == 0.0
    assert fade[-1] == 1.0
    assert apply_effect("repeat", [float(i) for i in range(6)], count=2) == [0, 2, 4, 0, 2, 4]
    smooth = apply_effect("smooth", [0.0, 0.0, 1.0, 0.0, 0.0], window=3)
    assert smooth == pytest.approx([0.0, 1 / 3, 1 / 3, 1 / 3, 0.0])


def test_move_boundary_keeps_total() -> None:
    comp = cp.Composition()
    for _ in range(3):
        comp.add_segment("hold", params={DURATION: 2})
    comp.move_boundary(0, 0.5)
    weights = [b.params[DURATION] for b in comp.segments]
    assert sum(weights) == pytest.approx(6)
    assert weights[0] == pytest.approx(3)
    assert weights[2] == 2
    comp.move_boundary(1, 2.0)                        # beyond the end: stays inside its pair
    assert comp.segments[2].params[DURATION] >= cp.MIN_DURATION


def test_remove_and_duplicate_take_effects_along() -> None:
    comp = cp.Composition()
    seg = comp.add_segment("sine")
    comp.add_effect("fade", seg.uid)
    comp.add_effect("gain")
    copy_ = comp.duplicate(seg.uid)
    assert copy_ is not None
    assert comp.segments[1] is copy_
    assert len(comp.effects_on(copy_.uid)) == 1
    comp.remove(seg.uid)
    assert [e.kind for e in comp.effects] == ["fade", "gain"]
    assert comp.effects[0].target == copy_.uid
    with pytest.raises(ValueError):
        comp.add_effect("fade", target=9999)
    with pytest.raises(ValueError):
        comp.add_segment("fade")


def test_formula_sandbox() -> None:
    code = cp.compile_formula("1 if t < 0.5 else -1")
    assert cp.evaluate_formula(code, 0.2) == 1.0
    assert cp.evaluate_formula(code, 0.7) == -1.0
    assert cp.evaluate_formula(cp.compile_formula("log(t)"), 0.0) == 0.0          # math error -> 0
    assert cp.evaluate_formula(cp.compile_formula("9**9**9"), 0.5) == 0.0          # overflow, no hang
    for bad in ('__import__("os")', "t.real", "x + 1", "'text'", "lambda: 1", "[1, 2]", "", "sin(t, k=1)"):
        with pytest.raises(cp.FormulaError):
            cp.compile_formula(bad)
    comp = cp.Composition(points=8)
    comp.add_segment("formula", params={"expression": "not valid ("})
    assert comp.render() == [0.0] * 8


def test_presets_render_within_range() -> None:
    for name, factory in cp.PRESETS.items():
        comp = factory()
        assert comp.segments, name
        assert cp.Composition.count_clipped(comp.render_raw()) == 0, name
        comp.to_waveform().validate()


AIR, LIQUID, STEP, DT = 0.6, -0.6, 1.2, 0.01


def check_liquid_to_air_fronts(pts: list[float]) -> None:
    """Liquid -> air fronts: exact tau = 2 s response, identical over the 5 s of front 1."""
    for start in (800, 1800):
        for i in range(500):
            assert pts[start + i] == pytest.approx(LIQUID + STEP * (1 - math.exp(-i * DT / 2.0)), abs=1e-9)
        k = next(i for i in range(start, start + 500) if pts[i] >= LIQUID + 0.25 * STEP)
        assert k - start == 58                                                     # 25 % at 2 ln(4/3) = 0.575 s


def check_air_to_liquid_drops(pts: list[float]) -> None:
    """Air -> liquid drops: exact tau = 23 ms response, from wherever the signal was."""
    front_1_cut_at_5_s = LIQUID + STEP * (1 - math.exp(-5.0 / 2.0))
    for start, top in ((0, AIR), (1300, front_1_cut_at_5_s)):
        for i in range(20):
            assert pts[start + i] == pytest.approx(LIQUID + (top - LIQUID) * math.exp(-i * DT / 0.023), abs=1e-9)


def test_ntc_l2a_preset_matches_the_l2acheck_signal() -> None:
    comp = cp.PRESETS["ntc_l2a"]()
    spans = [comp.spans()[b.uid] for b in comp.segments]
    assert spans == [(0, 20), (20, 800), (800, 1300), (1300, 1320), (1320, 1800), (1800, 3400)]
    assert comp.frequency == 0.029412                                               # 34 s at the 10 uHz resolution
    assert (1800 - 800) / comp.points / comp.frequency == pytest.approx(10.0, abs=1e-3)   # interval between fronts
    pts = comp.render()
    assert pts[0] == pytest.approx(AIR)
    assert pts[500] == pytest.approx(LIQUID)
    check_liquid_to_air_fronts(pts)
    check_air_to_liquid_drops(pts)
    assert pts[1319] == pytest.approx(LIQUID, abs=1e-3)                              # settled before the hold
    assert pts[3399] == pytest.approx(AIR, abs=1e-3)                                 # loops straight into the first drop


def test_save_load_roundtrip(tmp_path: Path) -> None:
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


def test_load_rejects_bad_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.hpsig"
    for text in ("not json", '{"format": "other"}',
                 f'{{"format": "{SIGNAL_FORMAT}", "segments": [{{"kind": "warp"}}]}}',
                 f'{{"format": "{SIGNAL_FORMAT}", "segments": [], "effects": [{{"kind": "gain", "target": 3}}]}}',
                 f'{{"format": "{SIGNAL_FORMAT}", "version": 99}}'):
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(cp.SignalFileError):
            cp.load_composition(bad)
    assert issubclass(cp.SignalFileError, wf.WaveformFileError)


def test_output_range_conversions() -> None:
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
    assert units[("hold", LEVEL_KEY)] == cp.LEVEL
    assert units[("sine", "amplitude")] == cp.VPP
    assert units[("add_tone", LEVEL_KEY)] == cp.VPP
    assert units[("square", "duty")] == ""


def test_output_problems() -> None:
    assert cp.output_problems(5.0, 2.5, cp.LOAD_50) == []            # exactly at the 5 V limit
    assert cp.output_problems(5.0, 2.5, cp.LOAD_HIGH_Z) == []
    assert [c for c, _ in cp.output_problems(6.0, 2.5, cp.LOAD_50)] == ["peak"]
    assert [c for c, _ in cp.output_problems(12.0, 0.0, cp.LOAD_50)] == ["amplitude_high", "peak"]
    assert [c for c, _ in cp.output_problems(0.06, 0.0, cp.LOAD_HIGH_Z)] == ["amplitude_low"]
    assert cp.output_problems(0.0, 0.0, cp.LOAD_50) == [("order", {})]


def test_load_and_display_options_are_saved(tmp_path: Path) -> None:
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
