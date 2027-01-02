"""Causes of misses in the second half of the practice set (2 Jan 2027). Each test has a wrong part, or wrong words, that must still fail."""
import math

import numpy as np
import pytest

pytest.importorskip("build123d")
from build123d import Align, Axis, Box, Cylinder, Pos, Rot, fillet  # noqa: E402

from phlasma.request import factcheck as K  # noqa: E402
from phlasma.request import facts as FA  # noqa: E402
from phlasma.request import fem as F  # noqa: E402
from phlasma.request import judge as J  # noqa: E402
from phlasma.request import llm_spec as L  # noqa: E402
from phlasma.request import schema as S  # noqa: E402
from phlasma.request.measure import Measured  # noqa: E402

LOW = (Align.CENTER, Align.CENTER, Align.MIN)


def bad(part, text, *facts):
    f = FA.validate({"schema": "phlasma.facts/1", "facts": list(facts)}, text)
    return [r["name"] for r in K.fact_rows(part, f) if not r["ok"]]


def strut(b, t, h, force):
    s = Box(b, t, h, align=LOW)
    f = F.Fem(F.mesh_part(s, F.mesh_size(b * t * h, 2 * (b * t + (b + t) * h), 2000), 1.0, 0.35, []))
    f.support(f.flat(np.array([0, 0, -1.0]), 0.0), 1e7, ("x", 0))
    u = f.solve(70000.0, 0.33, [f.wrench(f.flat(np.array([0, 0, 1.0]), h), (0, 0, force))])
    return f.buckle(u[0])


@pytest.mark.parametrize("b,t,h", [(20, 4, 300), (10, 8, 120)])
def test_buckling_agrees_with_euler_and_a_pulled_bar_has_none(b, t, h):
    euler = math.pi ** 2 * 70000 * b * t ** 3 / 12 / (4 * h * h)
    assert strut(b, t, h, -100.0) == pytest.approx(euler / 100, rel=0.02)
    assert strut(b, t, h, 100.0) == math.inf


def test_a_wooden_strut_buckles_by_its_stiffness_along_the_grain():
    """steel's stiffness, or one stiffness for every direction, would be several times out. Shear takes a little off Euler's figure: P = Pe / (1 + 1.2 Pe / (G A))"""
    from phlasma.request.matdb import MATERIALS
    m, b, t, h = MATERIALS["white_oak"], 40, 12, 300
    s = Box(b, t, h, align=LOW)
    f = F.Fem(F.mesh_part(s, F.mesh_size(b * t * h, 2 * (b * t + (b + t) * h), 2000), 1.0, 0.35, []))
    f.wood = (m["grain"], (0.0, 0.0, 1.0))
    f.support(f.flat(np.array([0, 0, -1.0]), 0.0), 1e7, ("x", 0))
    u = f.solve(m["E"], 0.33, [f.wrench(f.flat(np.array([0, 0, 1.0]), h), (0, 0, -100.0))])
    pe = math.pi ** 2 * m["grain"]["EL"] * b * t ** 3 / 12 / (4 * h * h)
    assert f.buckle(u[0]) == pytest.approx(pe / (1 + 1.2 * pe / (m["grain"]["GLT"] * b * t)) / 100, rel=0.03)


def rod(d, kg):
    raw = {"schema": "phlasma.request/1", "name": "leg", "material": "6061_T6", "process": None, "dims": {"d": {"value": d, "quote": f"{d} mm diameter"}, "L": {"value": 700, "quote": "700 mm long"}},
           "solid": [{"id": "rod", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": "d", "length": "L", "quote": "round rod"}],
           "interfaces": [{"id": "floor", "role": "fixed", "kind": "region", "normal": "-z", "min": ["-d", "-d", -0.1], "max": ["d", "d", 0.1], "restraint": "clamped", "quote": "bottom end clamped"},
                          {"id": "top", "role": "load", "kind": "region", "normal": "+z", "min": ["-d", "-d", "L - 0.1"], "max": ["d", "d", "L + 0.1"], "quote": "on top"}],
           "loads": [{"on": "top", "force_n": [0, 0, -kg * 9.80665], "quote": f"{kg} kg on top"}], "text": f"round rod {d} mm diameter, 700 mm long, bottom end clamped, {kg} kg on top"}
    from phlasma.request.synth import described as D
    s = S.validate(raw)
    return {r["name"]: r for r in J.judge(s, D.make(s)[0], {}, "coarse")["rows"]}["buckling (main)"]


def test_a_thin_rod_under_a_heavy_load_fails_and_a_thick_one_passes():
    assert not rod(4, 50)["ok"]
    assert rod(30, 50)["ok"]


def test_a_hub_that_an_arm_runs_into_is_one_round():
    arm = Pos(40, 0, 14) * Box(80, 24, 10, align=LOW)
    text = "hub 32 OD x 38 long"
    fact = {"fact": "outer_d", "quote": text, "d_mm": 32, "length_mm": 38}
    assert not bad(Cylinder(16, 38, align=LOW) + Pos(40, 0, 14) * Box(80, 60, 10, align=LOW) + Pos(0, 0, 14) * Cylinder(30, 10, align=LOW), text, fact)
    assert bad(Cylinder(16, 30, align=LOW) + arm + Pos(0, 0, 14) * Cylinder(30, 10, align=LOW), text, fact)
    gap = Cylinder(16, 12, align=LOW) + Pos(0, 0, 26) * Cylinder(16, 12, align=LOW) + Pos(20, 0, 0) * Box(20, 8, 38, align=LOW)          # two short rounds with air between are not one long one
    assert bad(gap, text, fact)


def jaw(at, w=40):
    return Box(200, 90, 12, align=LOW) - Pos(at, 0, 0) * Cylinder(w / 2, 12, align=LOW) - Pos(at + 100, 0, 0) * Box(200, w, 12, align=LOW) - Pos(-80, 0, 0) * Cylinder(10, 12, align=LOW)


def test_the_centre_of_the_round_that_closes_a_jaw():
    text = "20 mm bore to centre of the jaw radius 110, jaw 40 wide"
    fact = {"fact": "distance", "quote": "bore to centre of the jaw radius 110", "mm": 110, "from": "bore", "to": "slot"}
    assert not bad(jaw(30), text, fact)
    assert bad(jaw(25), text, fact)


def ring(w=4, r=8):
    o, i = Box(80, 50, 3, align=LOW), Box(80 - 2 * w, 50 - 2 * w, 3, align=LOW)
    return Box(110, 80, 8, align=LOW) - (fillet(o.edges().filter_by(Axis.Z), r) - fillet(i.edges().filter_by(Axis.Z), r - w))


def test_a_groove_all_round_a_lid_is_one_groove():
    text = "a seal groove 4 wide, a rounded rectangle"
    fact = {"fact": "slot", "quote": "seal groove 4 wide", "count": 1, "w_mm": 4}
    assert not bad(ring(), text, fact)
    assert bad(ring(5), text, fact)
    two = Box(110, 80, 8, align=LOW) - Pos(-20, 0, 0) * Box(4, 40, 3, align=LOW) - Pos(20, 0, 0) * Box(4, 40, 3, align=LOW)
    assert bad(two, text, fact)
    across = Box(110, 80, 8, align=LOW) - Pos(-40, 0, 0) * Box(4, 40, 3, align=LOW) - Pos(20, 0, 0) * Box(40, 4, 3, align=LOW)          # two slots at right angles that do not meet
    assert bad(across, text, fact)


def test_the_thin_end_of_a_wedge():
    from build123d import BuildLine, BuildPart, BuildSketch, Plane, Polyline, extrude, make_face
    with BuildPart() as p:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline((0, 0), (80, 0), (80, 20), (0, 12), close=True)
            make_face()
        extrude(amount=30)
    text = "wedge 80 x 30, 12 thick at the thin end"
    assert not bad(p.part, text, {"fact": "edge", "quote": "12 thick at the thin end", "mm": 12})
    assert bad(p.part, text.replace("12", "14"), {"fact": "edge", "quote": "14 thick at the thin end", "mm": 14})


def test_a_bolt_of_three_quarters_has_a_hole_of_thirteen_sixteenths():
    text = "one hole for a 3/4 bolt through the back"
    fact = {"fact": "bore", "quote": "one hole for a 3/4 bolt", "d_min": 19.05, "d_max": 20.05, "why": "fit"}
    plate = lambda d: Box(80, 80, 20, align=LOW) - Cylinder(d / 2, 20, align=LOW)
    assert not bad(plate(20.64), text, fact)
    assert bad(plate(22.5), text, fact)


def test_weights_with_a_play():
    assert S.mass_band("has to weigh 150 g, give or take 5") == pytest.approx((145, 155))
    assert S.mass_band("to weigh 1 kg (3 percent either way is fine)") == pytest.approx((970, 1030))
    assert S.mass_band("must weigh under 2 lb, holds 5 kg") is None
    text = "steel block that weighs 150 g, give or take 5"
    f = FA.validate({"schema": "phlasma.facts/1", "facts": [{"fact": "limit", "quote": "weighs 150 g", "mass_g": 150}, {"fact": "material", "quote": "steel", "name": "steel"}]}, text)
    rows = lambda h: [r["name"] for r in K.fact_rows(Box(40, 40, h), f, spec={"material": "A36", "text": text, "limits": {"max_mass_g": 155}}) if not r["ok"]]
    assert not [n for n in rows(12) if "mass" in n]                          # 151 g
    assert [n for n in rows(10) if "mass" in n] and [n for n in rows(14) if "mass" in n]


@pytest.mark.parametrize("text,mm", [("One half inch hole", 12.7), ("a quarter mm gap all round", 0.25), ("three eighths inch plate", 9.525), ("half a mm clear", 0.5), ("six inch long", 152.4)])
def test_fractions_in_words(text, mm):
    assert [v for t in S.readings(text) if t["k"] == "L" for v in t["vals"]] == [pytest.approx(mm)]


def test_in_from_is_no_inch_in_a_request_in_mm():
    vals = lambda text: {round(v, 1) for t in S.readings(text) for v in t["vals"]}
    assert 13.0 in vals("10 mm pin hole, 13 in from the tip")
    assert 13.0 not in vals("hole 13 in from the tip")                       # no mm anywhere: thirteen inches


def test_turned_ninety_degrees_is_no_lathe():
    import re
    said = lambda text: [p for pat, p in FA.PROCESS if re.search(pat, text)]
    assert said("a turned bush") == ["cnc"]
    spec = {"schema": "phlasma.request/1", "name": "x", "material": "A36", "process": None, "dims": {"d": {"value": 20, "quote": "20 mm round"}, "L": {"value": 50, "quote": "50 long"}},
            "solid": [{"id": "a", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": "d", "length": "L", "quote": "20 mm round"}], "interfaces": [], "loads": [], "limits": {}}
    for text, want in (("steel 20 mm round 50 long, turned", "cnc"), ("steel 20 mm round 50 long, the ends turned 90 deg to each other", None)):
        s = S.validate({**spec, "text": text})
        was = s["process"]
        s["process"] = None
        hard, _ = L._words(s, text)
        assert not [h for h in hard if "process" in h] and s["process"] == want, was


def test_a_t_slot_is_cut_from_its_end_and_a_blind_one_is_not():
    block = Box(20, 24, 9, align=LOW)
    t = block - Pos(0, 0, 5.3) * Box(20, 18.7, 2.2, align=LOW) - Pos(0, 0, 5.3) * Box(20, 12.8, 4, align=LOW)
    M = Measured(t)
    assert [c for c in M.inside_corners()] and all(J._t_slot(M, c) for c in M.inside_corners())
    pocket = Measured(block - Pos(0, 0, 4) * Box(10, 10, 5, align=LOW))
    assert pocket.inside_corners() and not any(J._t_slot(pocket, c) for c in pocket.inside_corners())


def test_a_ring_shaped_fillet_is_found_and_a_rounded_rim_is_not():
    part = Box(60, 60, 8, align=LOW) + Cylinder(12, 40, align=LOW)
    root = [e for e in part.edges() if e.geom_type.name == "CIRCLE" and abs(e.center().Z - 8) < 1e-6]
    got = J._ring_fillets(Measured(fillet(root, 3)))
    assert len(got) == 1 and got[0]["r"] == pytest.approx(3) and len(got[0]["at"](1.0)) > 50
    top = [e for e in part.edges() if e.geom_type.name == "CIRCLE" and abs(e.center().Z - 40) < 1e-6]
    assert not J._ring_fillets(Measured(fillet(top, 3)))
