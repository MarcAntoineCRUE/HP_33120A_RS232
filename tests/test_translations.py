"""Every translation key used in the code exists in every language file."""

import json
import re
from pathlib import Path

from hp33120a.core import composer
from hp33120a.gui import tour

ROOT = Path(__file__).resolve().parents[1] / "hp33120a"
LOCALES = ROOT / "i18n" / "locales"

# keys built at runtime (f-strings)
DYNAMIC = {
    *(f"shape.{s}" for s in ("sine", "square", "triangle", "ramp", "noise", "dc", "user")),
    *(f"modshape.{s}" for s in ("sine", "square", "triangle", "ramp", "noise", "user")),
    *(f"serial.frame.{s}" for s in ("none8", "even7", "odd7")),
    *(f"serial.flow.{s}" for s in ("none", "dtr_dsr", "rts_cts", "xon_xoff")),
    *(f"conn.state.{s}" for s in ("disconnected", "connecting", "connected")),
    *(f"mod.tab.{s}" for s in ("am", "fm", "fsk", "burst", "sweep")),
    *(f"sys.idn.{s}" for s in ("manufacturer", "model", "serial", "firmware", "scpi")),
    *(f"editor.kind.{s}" for s in ("sine", "square", "triangle", "ramp", "pulse", "gaussian", "sinc",
                                   "exp_rise", "exp_fall", "noise", "flat")),
    *(f"editor.op.{s}" for s in ("normalize", "invert", "reverse", "smooth", "resample")),
    "menu.theme.dark", "menu.theme.light",
    *(f"builder.el.{k}" for k in composer.ELEMENTS),
    *(f"builder.el.{k}.desc" for k in composer.ELEMENTS),
    *(f"builder.param.{p}" for p in composer.PARAM_NAMES),
    *(f"builder.choice.{c}" for c in composer.CHOICES),
    *(f"builder.preset.{k}" for k in composer.PRESETS),
    *(f"builder.limit.{c}" for c in ("order", "amplitude_low", "amplitude_high", "peak")),
    *(f"tour.{s.key}.{part}" for s in tour.STEPS for part in ("title", "text")),
}

KEY_RE = re.compile(r'"((?:common|nav|menu|conn|serial|status|shape|modshape|preview|panel|wave|mod|trig|arb|editor|builder|sys|term|help|tour)'
                    r'\.[a-z0-9_.]+)"')


def load(code: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{code}.json").read_text(encoding="utf-8"))


def used_keys() -> set[str]:
    keys = set(DYNAMIC)
    for path in ROOT.rglob("*.py"):
        keys.update(KEY_RE.findall(path.read_text(encoding="utf-8")))
    return keys


def test_all_used_keys_exist() -> None:
    for code in ("en", "fr"):
        missing = sorted(used_keys() - set(load(code)))
        assert not missing, f"{code}.json missing: {missing}"


def test_languages_have_same_keys() -> None:
    assert set(load("en")) == set(load("fr"))


def test_placeholders_match() -> None:
    en, fr = load("en"), load("fr")
    for key, text in en.items():
        assert set(re.findall(r"{(\w+)}", text)) == set(re.findall(r"{(\w+)}", fr[key])), key
