"""request/judge.py, measure.py, fem.py and matdb.py against closed forms and hand-made feature trees.

`python tests/request/test_judge.py` prints the errors against the closed forms at both levels; judge.py's docstring holds those seen on 1 Jan 2027."""
import importlib.util
import math
import time

import numpy as np
import pytest

pytest.importorskip("build123d")
if importlib.util.find_spec("netgen") is None:  # not imported: on macOS it can't be loaded beside build123d
    pytest.skip("no netgen", allow_module_level=True)
pytest.importorskip("skfem")

from phlasma.cad import features as FT  # noqa: E402
from phlasma.request import fem, judge as J, matdb  # noqa: E402
from phlasma.request.measure import Measured, normal  # noqa: E402

E6, SY6 = 68900.0, 276.0


def pad(i, role, n, at, w, h, **kw):
    return {"id": i, "role": role, "kind": "pad", "normal": n, "at": at, "w_mm": w, "h_mm": h, **kw}


def spec(ifs, loads=(), **kw):
    return {"schema": "phlasma.request/1", "material": kw.pop("material", "6061_T6"), "process": kw.pop("process", "cnc"), "interfaces": ifs, "loads": list(loads), "limits": kw.pop("limits", {}), **kw}


def cand(features, params=None, ifs=None):
    return {"id": "t", "family": "t", "design": {"params": params or {}, "features": features}, "interfaces": ifs or {}}


def box(i, lo, size, mode="add"):
    return {"id": i, "type": "box", "min": lo, "size": size, "mode": mode}


def rows(r):
    return {x["name"]: x for x in r["rows"]}


def err(a, b):
    return a / b - 1


# ---------------------------------------------------------------- the closed forms: each returns {name: relative error}
def cantilever(level="coarse"):
    L, b, t, P = 100.0, 20.0, 8.0, 100.0
    s = spec([pad("root", "fixed", "-x", [0, 0, 0], b, t), pad("tip", "load", "+x", [L, 0, 0], b, t)], [{"on": "tip", "force_n": [0, 0, -P]}], limits={"max_deflection_mm": 5})
    r = J.judge(s, cand([box("a", [0, -b / 2, -t / 2], [L, b, t])]), None, level)
    R, I = rows(r), b * t ** 3 / 12
    G = E6 / (2 * 1.33)
    d = P * L ** 3 / (3 * E6 * I) + 1.2 * P * L / (G * b * t)               # Timoshenko
    e = 0.1 * math.sqrt(b * t)                                                   # the strength row reads the stress from the border of the zone left out
    hand = math.sqrt((6 * P * L / (b * t * t)) ** 2 + 3 * (1.5 * P / (b * t)) ** 2)
    return {"tip deflection": err(R["deflection (main)"]["value"], d), "bending stress": err(SY6 / R["strength (main)"]["value"], 6 * P * (L - e) / (b * t * t)),
            "fixed-face row": err(SY6 / R["root: strength at the fixed face"]["value"], hand)}, r


def plate_hole(level="coarse"):
    L, D, d, t, P = 160.0, 40.0, 12.0, 5.0, 4000.0
    s = spec([pad("a", "fixed", "-x", [-L / 2, 0, 0], D, t), pad("b", "load", "+x", [L / 2, 0, 0], D, t), {"id": "h", "role": "free", "kind": "bore", "normal": "+z", "at": [0, 0, t / 2], "d_mm": d, "fit": "plain"}],
             [{"on": "b", "force_n": [P, 0, 0]}])
    r = J.judge(s, cand([box("p", [-L / 2, -D / 2, -t / 2], [L, D, t]), {"id": "h", "type": "hole_at", "at": [0, 0, t / 2], "axis": "-z", "d": d, "through": True}]), None, level)
    x = d / D
    kt = 3.0 - 3.140 * x + 3.667 * x ** 2 - 1.527 * x ** 3                       # Pilkey 2005, on the net section, as printed at amesweb.info (read 1 Jan 2027)
    return {"peak stress (Kt %.3f)" % kt: err(r["detail"]["fea"]["cases"]["main"]["von_mises_mpa"], kt * P / ((D - d) * t))}, r


def l_bracket(level="coarse"):
    H, L, b, t, P, rf = 80.0, 100.0, 24.0, 6.0, 60.0, 4.0
    s = spec([pad("foot", "fixed", "-z", [t / 2, 0, 0], t, b), pad("tip", "load", "+x", [L, 0, H - t / 2], b, t)], [{"on": "tip", "force_n": [0, 0, -P]}], limits={"max_deflection_mm": 50})
    r = J.judge(s, cand([box("v", [0, -b / 2, 0], [t, b, H]), box("h", [t, -b / 2, H - t], [L - t, b, t]), {"id": "f", "type": "fillet", "r": rf, "edges": {"between": ["v", "h"]}}]), None, level)
    I, a = b * t ** 3 / 12, L - t / 2
    dz = P * a ** 3 / (3 * E6 * I) + P * a * a * (H - t / 2) / (E6 * I)          # two bars on their centre lines: the arm bends, and turns with the post's top
    dx = P * a * (H - t / 2) ** 2 / (2 * E6 * I)
    sf = P / (b * t) + P * a * 6 / (b * t * t)                                       # the post: N / A + M / S, the same all the way up
    return {"tip deflection": err(rows(r)["deflection (main)"]["value"], math.hypot(dz, dx)), "post bending, fixed-face row": err(SY6 / rows(r)["foot: strength at the fixed face"]["value"], sf),
            "peak over the post's nominal": r["detail"]["fea"]["cases"]["main"]["von_mises_mpa"] / sf - 1}, r


def lug(level="coarse"):
    D, d, t, L, e, P = 40.0, 16.0, 8.0, 80.0, 44.0, 6000.0                           # square end, e > D as the published fit needs
    s = spec([pad("root", "fixed", "-x", [-L, 0, 0], D, t), {"id": "pin", "role": "load", "kind": "bore", "normal": "+z", "at": [0, 0, t / 2], "d_mm": d, "fit": "plain"}], [{"on": "pin", "force_n": [P, 0, 0]}])
    r = J.judge(s, cand([box("b", [-L, -D / 2, -t / 2], [L + e, D, t]), {"id": "h", "type": "hole_at", "at": [0, 0, t / 2], "axis": "-z", "d": d, "through": True}]), None, level)
    R, x = rows(r), d / D
    kt = 12.882 - 52.714 * x + 89.762 * x ** 2 - 51.667 * x ** 3                 # Pilkey 2005, closely fitting pin, on the net section, as printed at amesweb.info pin-joint (read 1 Jan 2027)
    return {"bearing row": err(SY6 / R["pin: bore bearing"]["value"], P / (d * t)), "tear-out row": err(0.577 * SY6 / R["pin: bore tear-out"]["value"], P / (2 * (e - d / 2) * t)),
            "peak stress (Kt %.3f)" % kt: err(r["detail"]["fea"]["cases"]["main"]["von_mises_mpa"], kt * P / ((D - d) * t))}, r


CLOSED = (cantilever, plate_hole, l_bracket, lug)


TOLS = {          # (coarse, final): the largest error allowed; what was seen is in judge.py's docstring
    "tip deflection": (0.07, 0.06), "bending stress": (0.03, 0.03), "peak stress": (0.20, 0.08), "fixed-face row": (1e-3, 1e-3), "post bending": (1e-3, 1e-3), "bearing row": (1e-3, 1e-3), "tear-out row": (1e-3, 1e-3)}


@pytest.mark.parametrize("case", CLOSED, ids=lambda f: f.__name__)
def test_closed_form_coarse(case):
    e, r = case()
    for k, v in e.items():
        tol = next((t[0] for n, t in TOLS.items() if k.startswith(n)), None)
        if tol:
            assert abs(v) < tol, (k, v)
    assert r["detail"]["fea"]["cases"]["main"]["balance_error"] < 1e-5


def test_final_level_reopens_the_step_and_converges():
    e, r = plate_hole("final")
    assert abs(next(iter(e.values()))) < 0.05 and all(x["ok"] for x in r["rows"]), [x for x in r["rows"] if not x["ok"]]
    R = rows(r)
    assert R["mesh convergence (stress)"]["value"] < 0.1 and len(r["detail"]["fea"]["meshes"]) == 2


def test_stiffness_equals_scikit_fem():
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    f = fem.Fem(fem.mesh_part(FT.build({"features": [box("a", [0, 0, 0], [30, 20, 10])]})["solid"], 12))
    K, K2 = f.stiffness(7e4, 0.33), linear_elasticity(*lame_parameters(7e4, 0.33)).assemble(f.M.basis).tocsr()
    assert abs(K - K2).max() < 1e-12 * abs(K2).max()


def test_loads_have_the_asked_resultant():
    s = FT.build({"features": [box("a", [0, 0, 0], [40, 30, 10]), {"id": "h", "type": "hole_at", "at": [20, 15, 10], "axis": "-z", "d": 12, "through": True}]})["solid"]
    f = fem.Fem(fem.mesh_part(s, 8))
    sums = lambda v: (v.reshape(-1, 3).sum(0), np.cross(f.X, v.reshape(-1, 3)).sum(0))
    r = f.flat(normal("+z"), 10.0, lambda x: (x[:, 0] < 9.3) & (x[:, 1] > 4.7))           # a patch that fits no element edge
    F, M, at = np.array([3.0, -5, 11]), np.array([40.0, 7, -9]), np.array([4.0, 17, 10])
    got = sums(f.wrench(r, F, M, about=at))
    assert np.allclose(got[0], F) and np.allclose(got[1], M + np.cross(at, F), atol=1e-6)
    h = Measured(s).holes()[0]
    got = sums(f.bearing(f.round(h["at"], h["axis"], h["d"], h["lo"], h["hi"]), np.array([100.0, 0, 0])))
    assert abs(got[0][0] - 100) < 1e-6 and abs(got[0][1]) < 2 and abs(got[0][2]) < 1e-6


# ---------------------------------------------------------------- measuring
BLOCK = [box("b", [0, 0, 0], [100, 60, 20]), {"id": "h", "type": "hole_at", "at": [15, 15, 20], "axis": "-z", "d": 6.6, "through": True, "cbore": {"d": 11, "depth": 6}},
         {"id": "t", "type": "hole_at", "at": [85, 15, 20], "axis": "-z", "d": 5.0, "depth": 12}, box("c", [40, 20, 12], [24, 16, 8], "cut"),
         {"id": "s", "type": "hull_prism", "normal": "z", "circles": [[20, 45, 7], [38, 45, 7]], "from": 0, "depth": 20, "mode": "cut"}, {"id": "p", "type": "cylinder", "base": [85, 45, 20], "axis": "+z", "d": 9, "length": 14}]


@pytest.fixture(scope="module")
def block():
    b = FT.build({"features": BLOCK})
    assert b["ok"], b["error"]
    return b["solid"]


@pytest.mark.parametrize("reopened", [False, True])
def test_measured_reads_back_what_was_made(block, tmp_path, reopened):
    if reopened:
        from build123d import export_step
        export_step(block, str(tmp_path / "b.step"))
        M = Measured.from_step(tmp_path / "b.step")
    else:
        M = Measured(block)
    assert np.allclose(M.size, [100, 60, 34]) and M.bodies == 1 and M.valid
    hole = {round(h["d"], 3): h for h in M.holes()}
    assert set(hole) == {6.6, 11.0, 5.0} and "closed" in hole[5.0]["ends"] and "closed" not in hole[6.6]["ends"]
    assert abs(hole[5.0]["length"] - 12) < 1e-6 and M.sunk(hole[6.6])["cbore"] == pytest.approx(11)
    boss = [c for c in M.cyls if c["kind"] == "boss"]
    assert len(boss) == 1 and boss[0]["d"] == pytest.approx(9) and boss[0]["length"] == pytest.approx(14)
    s = M.slot_at(normal("+z"), [29, 45, 20], "u")
    assert s["w"] == pytest.approx(7, abs=1e-3) and s["l"] == pytest.approx(25, abs=1e-3) and s["through"]
    c = M.cavity_at(normal("+z"), [52, 28, 20])
    assert (c["u"], c["v"], c["depth"]) == pytest.approx((24, 16, 8), abs=1e-3)
    assert len(M.inside_corners()) == 4 and M.slot_at(normal("+z"), [70, 50, 20]) is None


def test_thin_web_beside_a_hole_is_found():
    M = Measured(FT.build({"features": [box("b", [0, 0, 0], [40, 30, 8]), {"id": "h", "type": "hole_at", "at": [20, 4, 8], "axis": "-z", "d": 6.6, "through": True}]})["solid"])
    assert M.min_wall()[0] == pytest.approx(0.7, abs=0.02)


def test_an_l_bracket_root_is_not_a_cutter_problem():
    M = Measured(FT.build({"features": [box("a", [0, 0, 0], [60, 30, 6]), box("b", [0, 0, 6], [6, 30, 40])]})["solid"])
    assert M.inside_corners() == [] and len(M.concave_edges()) == 1


# ---------------------------------------------------------------- interface rows: a right part passes, a wrong one fails on the right row
def plate(dx=40.0, d=5.5, t=6.0):
    return cand([box("p", [-40, -20, -t], [80, 40, t])] + [{"id": f"h{i}", "type": "hole_at", "at": [x, 0, 0], "axis": "-z", "d": d, "through": True} for i, x in enumerate((-dx / 2, dx / 2))])


BOLTS = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "+z", "at": [0, 0, 0], "screw": "M5", "hole": "clearance", "count": 2, "layout": "line", "dx": 40.0, "dy": None}


def bad(r):
    return {x["name"] for x in r["rows"] if not x["ok"]}


def test_bolt_pattern_rows():
    s = spec([BOLTS])
    assert bad(J.judge(s, plate())) == set()
    assert bad(J.judge(s, plate(dx=40.4))) == {"b: hole position error"}
    assert bad(J.judge(s, plate(d=6.6))) == {"b: hole diameter error"}
    r = J.judge(s, cand(plate()["design"]["features"][:2]))
    assert "b: holes found" in bad(r)
    assert "no load" in r["detail"]["fea_skipped"]


def test_nulls_come_from_the_candidate_and_stated_numbers_win():
    i = {**BOLTS, "at": [0, 0, None], "dx": 40.0}
    s, c = spec([i]), plate()
    c["interfaces"] = {"b": {**i, "at": ["e", 0, "-t + t"], "dx": 41}}
    c["design"]["params"] = {"t": 6, "e": 3}
    assert bad(J.judge(s, c)) == set()                                              # x = 0 and dx = 40 are the request's; only z was the candidate's to choose
    c["interfaces"]["b"]["at"] = [0, 0, None]
    with pytest.raises(ValueError, match="no position"):
        J.judge(s, c)


def test_sizes_stated_dims_keepout_and_mass():
    s = spec([BOLTS], size_mm={"x": {"eq": 80}, "y": {"max": 39}}, stated_dims=[{"what": "plate_thickness", "value": 6, "of": None}, {"what": "plate_thickness", "value": 7, "of": None}],
             keepouts=[{"min": [-50, -50, -10], "max": [-35, 50, 10], "why": "cable"}], limits={"max_mass_g": 40})
    assert bad(J.judge(s, plate())) == {"size y max", "plate_thickness 7", "keep-out 1: intrusion", "mass"}


def test_geometry_far_off_skips_the_fea_and_grades_it():
    i = {"id": "t", "role": "load", "kind": "pad", "normal": "-z", "at": [30, 0, -6], "w_mm": 10, "h_mm": 10}
    s = spec([BOLTS, i], [{"on": "t", "force_n": [0, 0, 50]}])
    a, b = (J.judge(s, plate(dx=x)) for x in (44.0, 41.0))
    sa, sb = rows(a)["strength (main)"], rows(b)["strength (main)"]
    assert "too much" in a["detail"]["fea_skipped"] and not sa["ok"] and 0 < sa["margin"] < sb["margin"] < 1
    assert {n for n in rows(a)} >= {"b: bolt bearing", "b: screw strength", "strength (main)"}


def test_a_bolted_plate_passes_and_scales_with_the_load():
    i = {"id": "t", "role": "load", "kind": "pad", "normal": "-z", "at": [0, 0, -6], "w_mm": 10, "h_mm": 10}
    go = lambda F: rows(J.judge(spec([BOLTS, i], [{"on": "t", "force_n": [0, 0, -F]}], limits={"max_deflection_mm": 1}), plate()))
    a, b = go(100.0), go(1000.0)
    assert a["strength (main)"]["value"] == pytest.approx(10 * b["strength (main)"]["value"], rel=1e-3)
    assert b["deflection (main)"]["value"] == pytest.approx(10 * a["deflection (main)"]["value"], rel=1e-3)
    assert a["b: head pull-through"]["ok"] and a["b: edge distance"]["ok"]


def test_cases_are_judged_apart():
    i = {"id": "t", "role": "load", "kind": "pad", "normal": "-z", "at": [0, 0, -6], "w_mm": 10, "h_mm": 10}
    R = rows(J.judge(spec([BOLTS, i], [{"on": "t", "force_n": [0, 0, -100], "case": "a"}, {"on": "t", "force_n": [0, 0, -200], "case": "b"}]), plate()))
    assert R["strength (a)"]["value"] == pytest.approx(2 * R["strength (b)"]["value"], rel=1e-3)


# ---------------------------------------------------------------- processes and materials
def test_process_rules():
    win = cand([box("p", [0, 0, 0], [60, 40, 3]), box("w", [20, 10, 0], [20, 20, 3], "cut")])
    assert "make (inside corners)" in bad(J.judge(spec([], process="cnc"), win))
    assert bad(J.judge(spec([], process="laser"), win)) == set()
    r = J.judge(spec([], process=None), win)
    assert r["detail"]["process"] == "laser" and bad(r) == set()                     # nothing stated: the process that suits the shape
    step = cand([box("p", [0, 0, 0], [60, 40, 3]), box("q", [0, 0, 3], [20, 40, 5])])
    assert "make (one flat profile)" in bad(J.judge(spec([], process="laser"), step))
    assert "minimum wall" in bad(J.judge(spec([], process="fdm", material="PLA"), cand([box("p", [0, 0, 0], [60, 40, 0.5])])))


def test_sheet_rules():
    from build123d import Axis, Box, Pos, fillet
    t, r = 2.0, 2.0
    L = (Pos(25, 15, 1) * Box(50, 30, t) + Pos(1, 15, 15) * Box(t, 30, 30)).solid()
    at = lambda x, z: [e for e in L.edges().filter_by(Axis.Y) if abs(e.center().X - x) < 1e-6 and abs(e.center().Z - z) < 1e-6]
    good = fillet(at(t, t), r)
    L = good
    good = fillet(at(0, 0), r + t).solid()
    s = spec([], process="sheet", material="5052_H32")
    assert bad(J.judge_solid(good, s, cand([]), {})) == set()
    assert bad(J.judge_solid(good, {**s, "material": "6061_T6"}, cand([]), {})) == {"make (bend radius)"}
    sharp = (Pos(25, 15, 1) * Box(50, 30, t) + Pos(1, 15, 15) * Box(t, 30, 30)).solid()
    assert "make (bend radius)" in bad(J.judge_solid(sharp, s, cand([]), {}))


def test_a_flat_perforated_sheet_is_one_thickness_and_a_step_is_not():
    s = spec([], process="sheet", material="5052_H32")
    flat = [box("b", [0, 0, 0], [70, 35, 3]), box("w", [15, 7, 0], [40, 21, 3], "cut")]
    assert bad(J.judge(s, cand(flat))) == set()
    assert "make (one thickness)" in bad(J.judge(s, cand(flat + [box("s", [0, 0, 3], [12, 35, 3])])))


def test_an_opening_is_a_cavity_as_deep_as_the_plate():
    cav = {"id": "w", "role": "mate", "kind": "cavity", "normal": "+z", "at": [0, 0, 3], "w_mm": 40.5, "l_mm": 20.5, "depth_mm": 3.0}
    own = lambda r: {x for x in bad(r) if x.startswith("w:")}                                      # its corners are sharp, which the cnc rule rightly fails
    part = lambda t, z: cand([box("b", [-35, -17.5, 3 - t], [70, 35, t]), box("w", [-20.25, -10.25, z], [40.5, 20.5, 3 - z], "cut")])
    assert own(J.judge(spec([cav]), part(3, 0))) == set()                                          # right through 3 mm
    assert own(J.judge(spec([cav]), part(6, 0))) == set()                                          # a 3 mm pocket in 6 mm
    assert own(J.judge(spec([cav]), part(6, -3))) == {"w: cavity depth error"}                       # right through 6 mm is not 3 mm deep
    assert own(J.judge(spec([{**cav, "w_mm": 41.0}]), part(3, 0))) == {"w: cavity width error"}


def region(i, role, n, lo, hi, **kw):
    return {"id": i, "role": role, "kind": "region", "normal": n, "min": lo, "max": hi, **kw}


def test_a_clamped_region_is_a_clamped_pad():
    part = cand([box("b", [0, -10, 0], [100, 20, 8])])
    tip = region("tip", "load", "+x", [100, -10, 0], [100, 10, 8])
    ls = [{"on": "tip", "force_n": [0, 0, -100]}]
    a = J.judge(spec([pad("w", "fixed", "-x", [0, 0, 4], 20, 8), tip], ls), part)
    b = J.judge(spec([region("w", "fixed", "-x", [0, -10, 0], [0, 10, 8], restraint="clamped"), tip], ls), part)
    A, B = (x["detail"]["fea"]["cases"]["main"] for x in (a, b))
    assert abs(A["deflection_mm"] / B["deflection_mm"] - 1) < 1e-3 and abs(A["von_mises_mpa"] / B["von_mises_mpa"] - 1) < 0.02 and not bad(b)
    assert abs(B["deflection_mm"] / (100 * 100 ** 3 / (3 * E6 * 20 * 8 ** 3 / 12)) - 1) < 0.05
    assert "w: surface in the region" in bad(J.judge(spec([region("w", "fixed", "-x", [-9, -10, 0], [-5, 10, 8]), tip], ls), part))


def shelf(force, t=10.0, rest=5.0):
    part = cand([box("b", [0, -25, 0], [300, 50, t])])
    ifs = [region(k, "fixed", "-z", [x, -25, 0], [x + rest, 25, 0], restraint="supported") for k, x in (("left", 0), ("right", 300 - rest))] + [region("mid", "load", "+z", [140, -25, t], [160, 25, t])]
    return J.judge(spec(ifs, [{"on": "mid", "force_n": force}], limits={"max_deflection_mm": 5}), part)


@pytest.mark.parametrize("rest", [5.0, 20.0])
def test_a_shelf_resting_on_two_ends_is_a_simple_beam_however_wide_the_rests(rest):
    d = shelf([0, 0, -500], rest=rest)["detail"]["fea"]["cases"]["main"]["deflection_mm"]
    L = 300 - 2 * rest                                           # it turns on the inner edges of its rests
    want = 500 * L ** 3 / (48 * E6 * 50 * 10 ** 3 / 12)
    assert -0.03 < d / want - 1 < 0.08, (d, want)                # never stiff; soft because a rest is patches some 5 mm wide, each pushing at its middle


def test_what_only_rests_cannot_be_pulled_up_or_pushed_aside():
    for F in ([0, 0, 500], [200, 0, -500]):
        assert "nowhere to go" in shelf(F)["detail"]["fea_skipped"]
    assert not bad(shelf([0, 0, -500]))


# ---------------------------------------------------------------- rules of thumb against the person's own numbers
def gear(**kw):
    return cand([{"id": "g", "type": "gear", "at": [0, 0, 0], "axis": "+z", "module": 2, "teeth": 24, "face": 12}, {"id": "b", "type": "hole_at", "at": [0, 0, 12], "axis": "-z", "d": 10, "through": True}, *kw.get("more", ())])


def test_gear_teeth_are_hobbed_not_milled():
    assert not bad(J.judge(spec([]), gear()))
    assert bad(J.judge(spec([], process="laser"), gear())) == {"make (narrowest web)"}  # the spline flanks are square to the sheet; 3.4 mm tooth tips in 12 mm plate are still too narrow
    assert "24 gear teeth" in rows(J.judge(spec([]), gear()))["make (inside corners)"]["method"]
    square = {**box("s", [-7, -7, 0], [14, 14, 12], "cut")}                              # a square broach through the same gear is still a cutter's problem, and the row says where
    r = rows(J.judge(spec([]), gear(more=[square])))["make (inside corners)"]
    assert not r["ok"] and "4 corners" in r["method"] and "at (" in r["method"]
    hexa = {"id": "x", "type": "regular_prism", "n": 6, "across_flats": 14, "at": [0, 0, 0], "axis": "+z", "length": 12, "mode": "cut"}      # repeats at every fourth tooth, and is no tooth
    assert "6 corners" in rows(J.judge(spec([]), gear(more=[hexa])))["make (inside corners)"]["method"]
    assert Measured(FT.build(gear()["design"], {})["solid"]).tooth_roots([]) == (set(), 0)


def test_a_through_hole_is_drilled_from_both_ends():
    bar = lambda f: J.judge(spec([]), cand([box("b", [0, 0, 0], [25.4, 25.4, 101.6]), {"id": "h", "type": "hole_at", "at": [12.7, 12.7, 101.6], "axis": "-z", "d": 6.35, **f}]))
    a, b = rows(bar({"through": True}))["make (hole depth)"], rows(bar({"depth": 90}))["make (hole depth)"]
    assert a["ok"] and abs(a["value"] - 8) < 0.01 and not b["ok"] and abs(b["value"] - 90 / 6.35) < 0.01


def corner_plate(force, size=True, t=8):
    b = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M8", "hole": "clearance", "count": 4, "layout": "rect", "dx": 180, "dy": 180}
    part = cand([box("p", [-100, -100, 0], [200, 200, t])] + [{"id": f"h{i}", "type": "hole_at", "at": [x, y, t], "axis": "-z", "d": 9, "through": True} for i, (x, y) in enumerate(((-90, -90), (90, -90), (-90, 90), (90, 90)))])
    return J.judge(spec([b, pad("l", "load", "+z", [0, 0, t], 40, 40)], [{"on": "l", "force_n": [0, 0, -force]}], size_mm={"x": {"eq": 200}, "y": {"eq": 200}} if size else {}), part)


def test_a_stated_edge_distance_warns_but_never_hides_physics():
    a = corner_plate(490)
    r = rows(a)["b: edge distance"]
    assert r["ok"] and r["value"] < r["limit"] and "180 mm apart" in r["warning"] and r["warning"] in a["detail"]["warnings"] and not bad(a)
    assert "b: edge distance" in bad(corner_plate(490, size=False))                     # the design chose the plate's size: no excuse
    weak = bad(corner_plate(60000))
    assert "strength (main)" in weak and "b: edge distance" in weak                     # a part that fails its physics keeps the rule too


def test_stated_wall_warns_and_an_assumed_one_fails():
    part = cand([box("p", [0, 0, 0], [60, 40, 0.5])])
    s = dict(process="fdm", material="PLA", stated_dims=[{"what": "thickness", "value": 0.5}])
    assert not bad(J.judge(spec([], **s), part)) and J.judge(spec([], **s), part)["detail"]["warnings"]
    assert "minimum wall" in bad(J.judge(spec([], limits={"min_wall_mm": 1.0}, **s), part))      # a limit the person set is no rule of thumb


def described(a=None, p=None, **kw):
    """the corner plate as a described solid: the numbers in dims, each with its quote"""
    dims = {"a": a or {"value": 200, "quote": "200 x 200 mm"}, "p": p or {"value": 180, "quote": "180 x 180"}, "t": {"value": 8, "why": "chosen"}}
    guess = [{"key": f"dims.{k}"} for k, d in dims.items() if d.get("why")]
    b = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M8", "hole": "clearance", "count": 4, "layout": "rect", "dx": 180, "dy": 180}
    part = cand([box("p", [-100, -100, 0], [200, 200, 8])] + [{"id": f"h{i}", "type": "hole_at", "at": [x, y, 8], "axis": "-z", "d": 9, "through": True} for i, (x, y) in enumerate(((-90, -90), (90, -90), (-90, 90), (90, 90)))])
    return J.judge(spec([b, pad("l", "load", "+z", [0, 0, 8], 40, 40)], [{"on": "l", "force_n": [0, 0, -490]}], dims=dims, assumed=guess, exprs={"interfaces.b.dx": "p", "interfaces.b.dy": "p", **kw}), part)


def test_a_described_solid_has_stated_numbers_too():
    assert not bad(described()) and "180 mm apart" in rows(described())["b: edge distance"]["warning"]
    assert "b: edge distance" in bad(described(a={"value": 200, "why": "size not given"}))
    assert "b: edge distance" in bad(described(p={"value": 180, "quote": "180 x 180", "why": "my reading"}))
    assert "b: edge distance" in bad(described(**{"interfaces.l.w_mm": "a / 5"}))    # 200 is some interface's number, so it is not known to be the plate's


def shim(t, process="cnc", assumed=True, said=True):
    d = {"t": {"value": t, **({"quote": f"{t} mm thick"} if said else {"why": "not given"})}}
    g = ([{"key": "process"}] if assumed else []) + ([] if said else [{"key": "dims.t"}])
    return J.judge(spec([], process=process, material="304_annealed", dims=d, assumed=g), cand([{"id": "c", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": 30, "length": t}, {"id": "h", "type": "hole_at", "at": [0, 0, t], "axis": "-z", "d": 20.1, "through": True}]))


def test_a_shim_is_sheet():
    r = shim(0.5, said=False)
    assert not bad(r) and not r["detail"]["warnings"] and r["detail"]["process"] == "laser" and r["detail"]["process_source"] == "assumed"
    assert not bad(shim(0.3)) and shim(0.3)["detail"]["warnings"]                    # thinner than the sheet on record, but asked for
    assert "minimum wall" in bad(shim(0.3, said=False)) and "minimum wall" in bad(shim(0.5, said=False, assumed=False))
    web = cand([box("p", [0, 0, 0], [60, 40, 3]), box("w", [10, 0.6, 0], [40, 20, 3], "cut")])
    assert "minimum wall" in bad(J.judge(spec([], process="laser"), web))            # a 0.6 mm strip in 3 mm plate is no sheet


def keyed(w=4, deep=7.8, L=12, wide=None):
    return cand([{"id": "c", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": 30, "length": 12}, {"id": "b", "type": "hole_at", "at": [0, 0, 12], "axis": "-z", "d": 12, "through": True}, box("k", [0, -w / 2, 12 - L], [deep, w, L], "cut")])


def test_a_keyway_is_broached():
    r = J.judge(spec([]), keyed())
    assert not bad(r) and "4 mm keyway" in r["detail"]["process_notes"][0]
    for kw in (dict(L=8), dict(w=8), dict(deep=12)):                                 # stops inside, too wide, deeper than wide
        assert bad(J.judge(spec([]), keyed(**kw))) == {"make (inside corners)"}, kw
    both = keyed()
    both["design"]["features"].append(box("x", [-13, -2, 0], [4, 4, 12], "cut"))      # a square hole beside the bore is not excused by the keyway in it
    assert "make (inside corners)" in bad(J.judge(spec([]), both))


def slow(s0, s1, tets=(3000, 7000), disp=0.01):
    r, w = [J.row("mesh convergence (stress)", abs(s1 / s0 - 1), 0.1, "<=")], []
    J._slow_peak(r, ({"c": {"von_mises_mpa": s0}}, {"tets": tets[0]}), ({"c": {"von_mises_mpa": s1}}, {"tets": tets[1]}), {"deflection": (disp, 0.05)}, 276.0, 2.0, ["c"], w)
    return r[0]["ok"]


def test_a_slow_peak_passes_only_with_room_for_all_that_can_come():
    assert slow(50, 58)                                              # 58 (1 + .16 / .326) = 86 MPa, factor 3.2
    assert not slow(100, 116)                                        # 276 / 116 = 2.4 passes now, 1.6 may be left
    assert not slow(50, 58, disp=0.06) and not slow(50, 58, (7000, 7100)) and not slow(150, 60)


def test_a_soft_shelf_on_two_rests_is_solved_not_called_sliding():
    part = cand([box("b", [-600, -150, 0], [1200, 300, 3])])
    ifs = [region(k, "fixed", "-z", [x - 10, -150, 0], [x + 10, 150, 0], restraint="supported") for k, x in (("a", -590), ("b", 590))] + [pad("m", "load", "+z", [0, 0, 3], 100, 100)]
    r = J.judge(spec(ifs, [{"on": "m", "force_n": [0, 0, -784.5]}], limits={"max_deflection_mm": 2}), part)
    d = rows(r)["deflection (main)"]
    assert not d["ok"] and abs(d["value"] / (784.5 * 1160 ** 3 / (48 * E6 * 675)) - 1) < 0.08


def test_cg_and_the_direct_solve_agree_and_a_stall_falls_back(monkeypatch):
    part = cand([box("p", [0, -15, 0], [60, 30, 14])])
    s = spec([pad("w", "fixed", "-x", [0, 0, 7], 30, 14), pad("t", "load", "+x", [60, 0, 7], 30, 14)], [{"on": "t", "force_n": [0, 0, -100]}], limits={"max_deflection_mm": 5})
    got = {}
    for k, v in (("direct", {}), ("cg", {"DIRECT_MAX": 10, "THIN": 2}), ("stalled", {"DIRECT_MAX": 10, "THIN": 2, "CG_MAX": 3})):
        with monkeypatch.context() as m:
            for a, b in v.items():
                m.setattr(fem, a, b)
            f = J.judge(s, part)["detail"]["fea"]
            got[k] = (f["cases"]["main"]["deflection_mm"], f["meshes"][0]["solver"])
    assert got["direct"][1] == "block Cholesky" and "CG" in got["cg"][1] and got["stalled"][1] == "block Cholesky, CG stalled"
    assert all(abs(d / got["direct"][0] - 1) < 1e-5 for d, _ in got.values())


def test_the_block_solve_is_superlus_answer_also_when_a_support_holds_one_direction(monkeypatch):
    """a spring on the mean movement of a region ties its nodes together in one direction only; the block solve once read the links from another direction's row and missed them"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import splu
    from phlasma.request.chol import Chol
    from build123d import Box, Pos
    f = fem.Fem(fem.mesh_part((Pos(30, 0, 5) * Box(60, 30, 10)).solid(), 8.0))
    f.support(f.flat(np.array([-1.0, 0, 0]), 0.0), 1e3, ("end", 0))
    g = np.where(f.X[:, 0] > 59.9, 1.0, 0.0)
    at = np.nonzero(g)[0]
    i, j = (x.ravel() for x in np.meshgrid(at, at))
    K = f.stiffness(69000.0, 0.33)
    for d in range(3):
        A = (K + 1e-2 * abs(K).max() * coo_matrix((np.ones(len(i)) / len(at), (3 * i + d, 3 * j + d)), shape=K.shape) + 1e-3 * coo_matrix((np.ones(K.shape[0]), (range(K.shape[0]),) * 2))).tocsc()
        b = np.random.default_rng(d).normal(size=(K.shape[0], 3))
        x = Chol(A, f.X).solve(b)
        assert np.abs(A @ x - b).max() < 1e-4 * np.abs(b).max() and np.allclose(x, splu(A).solve(b), rtol=1e-3, atol=1e-3 * np.abs(x).max())


def test_wall_push_against_mortar_contact():
    """An L bracket on a pin line through two holes side by side, pushed against a wall. cad/solid_contact.py (exact mortar contact, wall a 50 mm block of E 500 MPa, so 10 N/mm3; run 1 Jan 2027, 6 mm mesh):
    wall push 44.07 N, tip 0.1909 mm. The patches gave 43.1 N and 0.1931 mm: 2 % less push, 1 % more give"""
    from build123d import Box, Cylinder, Pos, Rot
    b = Pos(35, 0, 57) * Box(70, 60, 6) + Pos(3, 0, 30) * Box(6, 60, 60)
    for y in (15, -15):
        b -= Pos(3, y, 44) * Rot(0, 90, 0) * Cylinder(3.3, 20)
    f, X = fem.Fem(fem.mesh_part(b.solid(), 6.0)), np.eye(3)
    for y in (15.0, -15.0):
        for d in (1, 2):
            f.support(f.round(np.array([0, y, 44.0]), X[0], 6.6, 0, 6), 1e5, (y, d), X[d])
    f.support(f.where(lambda x: (np.abs(np.hypot(np.abs(x[:, 1]) - 15, x[:, 2] - 44) - 3.3) < 0.2) & (np.abs(x[:, 2] - 44) < 1)), 1e6, ("pin", 0), X[0])
    f.wall(-X[0], 0.0, None, J.WALL_K, ("wall", -1), J.WALL_CELLS)
    load = f.wrench(f.flat(X[0], 70.0), [0, 0, -100])
    got, big = [], fem.DIRECT_MAX
    for fem.DIRECT_MAX in (big, 1):                              # both solvers find the same contact
        u = f.solve(E6, 0.33, [load])[0]
        rc = f.reactions(u)
        assert np.linalg.norm(sum(r[1] for r in rc) + [0, 0, -100]) < 1e-3 and (f.pushes[0] >= 0).all() and (f.pushes[0] == 0).any()
        got.append((rc[-1][1][0], float(np.linalg.norm(u, axis=1).max())))
    fem.DIRECT_MAX = big
    assert np.allclose(got[0], got[1], rtol=1e-4)
    assert abs(got[0][0] / 44.07 - 1) < 0.05 and 0 < got[0][1] / 0.1909 - 1 < 0.03


def test_every_material_has_what_the_judge_needs():
    for k in matdb.MATERIALS:
        m = matdb.get(k)
        assert 0.1 < m["nu"] < 0.47 and (m["grain"]["EL"] > 5000 and 200 < m["E"] < m["grain"]["EL"] / 5 if m.get("grain") else m["E"] > 300) and 0.3 < m["sy"] <= m["sut"] and 0.3 < m["rho"] < 18 and m["source"] and m["nu_source"] and m["checked"] in ("read", "extract", "cad")
        assert m["isotropic"] or m["basis"]
    assert matdb.MATERIALS["PLA"]["layer_knockdown"] == pytest.approx(37.6 / 50.8, abs=1e-3)
    assert matdb.resolve("Stainless steel") == "304_annealed"
    with pytest.raises(KeyError, match="no material record"):
        matdb.get("unobtainium")


def test_a_shape_that_cannot_be_built_is_a_failed_row():
    r = J.judge(spec([]), cand([box("a", [0, 0, 0], [0, 5, 5])]))
    assert not r["rows"][0]["ok"] and r["mass_g"] is None and "could not be built" in r["rows"][0]["method"]


if __name__ == "__main__":
    fem.mesh_part(FT.build({"features": [box("a", [0, 0, 0], [9, 9, 9])]})["solid"], 9)
    for lv in ("coarse", "final"):
        for f in CLOSED:
            t0 = time.time()
            e, r = f(lv)
            print(lv, f.__name__, {k: round(v, 4) for k, v in e.items()}, f"{time.time() - t0:.1f} s", [m["tets"] for m in r["detail"]["fea"]["meshes"]], [(x["name"], x["value"]) for x in r["rows"] if not x["ok"]])


# ---------------------------------------------------------------- what is behind a bolted face
def four_bolts(backed, t=5.0, F=(0, 0, -490.33), lim=0.3, level="coarse"):
    """200 x 200 plate on four M8 at 180 x 180, loaded on a round 50 mm patch in the middle"""
    b = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M8", "hole": "clearance", "count": 4, "layout": "rect", "dx": 180, "dy": 180, "backed": backed}
    part = cand([box("p", [-100, -100, 0], [200, 200, t])] + [{"id": f"h{i}", "type": "hole_at", "at": [x, y, t], "axis": "-z", "d": 9, "through": True} for i, (x, y) in enumerate(((-90, -90), (90, -90), (-90, 90), (90, 90)))])
    return J.judge(spec([b, {"id": "l", "role": "load", "kind": "pad", "normal": "+z", "at": [0, 0, t], "d_mm": 50}], [{"on": "l", "force_n": list(F)}], limits={"max_deflection_mm": lim}), part, None, level)


def over_a_gap(backed, L=300.0, b=40.0, t=10.0, P=500.0, x=0.0):
    i = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M6", "hole": "clearance", "count": 2, "layout": "line", "dx": L, "dy": 0, "backed": backed}
    part = cand([box("p", [-L / 2 - 15, -b / 2, 0], [L + 30, b, t])] + [{"id": f"h{k}", "type": "hole_at", "at": [s * L / 2, 0, t], "axis": "-z", "d": 6.6, "through": True} for k, s in enumerate((-1, 1))])
    return J.judge(spec([i, pad("l", "load", "+z", [x, 0, t], 10, b)], [{"on": "l", "force_n": [0, 0, -P]}], limits={"max_deflection_mm": 5}), part)


def sag(r):
    return rows(r)["deflection (main)"]["value"]


def ritz_plate(a, c, t, P, patch, n=7):
    """largest sag of a free square plate, side a, on point supports at (+-c, +-c), load spread on a round patch in the middle: Kirchhoff energy over even polynomials, the supports as Lagrange conditions"""
    D, nu = E6 * t ** 3 / (12 * (1 - 0.33 ** 2)), 0.33
    g, w = np.polynomial.legendre.leggauss(24)
    X, Y = (v.ravel() * a / 2 for v in np.meshgrid(g, g))
    A = np.outer(w, w).ravel() * a * a / 4
    px = lambda p, x, k: np.prod([p - m for m in range(k)]) * x ** max(p - k, 0) if p >= k else 0 * x
    pq = [(2 * i, 2 * j) for i in range(n) for j in range(n - i)]
    s = 2 / a
    B = lambda x, y, i, j: np.array([px(p, x * s, i) * px(q, y * s, j) * s ** (i + j) for p, q in pq])
    xx, yy, xy = B(X, Y, 2, 0), B(X, Y, 0, 2), B(X, Y, 1, 1)
    K = D * ((xx * A) @ xx.T + (yy * A) @ yy.T + nu * ((xx * A) @ yy.T + (yy * A) @ xx.T) + 2 * (1 - nu) * (xy * A) @ xy.T)
    r, th = (v.ravel() for v in np.meshgrid((g + 1) * patch / 4, np.arange(32) * math.pi / 16))
    wr = np.tile(w * (g + 1), 32)
    f = P * (B(r * np.cos(th), r * np.sin(th), 0, 0) @ wr) / wr.sum()
    C = B(np.array([c]), np.array([c]), 0, 0)
    u = np.linalg.solve(np.block([[K, C], [C.T, np.zeros((1, 1))]]), np.append(f, 0))[:-1]
    return float(u @ B(np.zeros(1), np.zeros(1), 0, 0)[:, 0])


def test_plate_on_four_bolts_sags_like_a_plate_on_four_points():
    want = ritz_plate(200, 90, 5, 490.33, 50)
    assert ritz_plate(200, 90, 5, 490.33, 50, 6) == pytest.approx(want, rel=0.01)           # the series has settled
    for backed in (None, False):
        r = four_bolts(backed)
        assert sag(r) == pytest.approx(want, rel=0.03) and sag(r) > 0.6 and not rows(r)["deflection (main)"]["ok"]
        assert r["detail"]["fea"]["cases"]["main"]["ways"] == ["clamped by the washers", "free on the bolts"]
    r = four_bolts(True)
    assert sag(r) < 0.03 and rows(r)["deflection (main)"]["ok"]                              # flat on a bench the same plate is stiff enough


def test_beam_bolted_at_both_ends_over_a_gap():
    L, b, t, P = 300.0, 40.0, 10.0, 500.0
    want = P * L ** 3 / (48 * E6 * b * t ** 3 / 12)
    for backed in (None, False):
        r = over_a_gap(backed)
        assert sag(r) == pytest.approx(want, rel=0.03)
        assert SY6 / rows(r)["strength (main)"]["value"] == pytest.approx(P * (L - 5) / 4 / (b * t * t / 6), rel=0.03)          # the load lies on 10 mm of it: P (L - 10/2) / 4
    assert sag(over_a_gap(True)) < 0.05


def test_rows_say_what_is_behind_the_face():
    said = lambda r: rows(r)["strength (main)"]["assumes"]
    warned = lambda r: any("does not say that the whole face lies flat" in w for w in r["detail"]["warnings"])
    n, f, t = (over_a_gap(b) for b in (None, False, True))
    assert "does not say that the face lies flat on something solid" in said(n) and warned(n)
    assert "stands on its bolts or over a gap" in said(f) and not warned(f)
    assert "only pushes" in said(t) and "nothing behind" not in said(t) and not warned(t)


def test_bolts_on_their_own_carry_all_of_the_load():
    for b in (None, False):
        rc = over_a_gap(b)["detail"]["fea"]["reactions"]["main"]
        assert {x["n"] for x in rc} == {1, 2} and sum(x["force_n"][2] for x in rc) == pytest.approx(500, rel=1e-3)
    assert any(x["n"] == "wall" for x in over_a_gap(True)["detail"]["fea"]["reactions"]["main"])


def test_load_beside_a_line_of_bolts_needs_the_washers():
    """two bolts in one line and a load 15 mm beside it: without a moment at the washers the part would turn over, so only the clamped way is judged, and it says so"""
    i = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M6", "hole": "clearance", "count": 2, "layout": "line", "dx": 100, "dy": 0, "backed": False}
    part = cand([box("p", [-60, -20, 0], [120, 40, 8])] + [{"id": f"h{k}", "type": "hole_at", "at": [x, 0, 8], "axis": "-z", "d": 6.6, "through": True} for k, x in enumerate((-50, 50))])
    r = J.judge(spec([i, pad("l", "load", "+z", [0, 15, 8], 10, 10)], [{"on": "l", "force_n": [0, 0, -100]}]), part)
    assert r["detail"]["fea"]["cases"]["main"]["ways"] == ["clamped by the washers"] and "would let the part turn over" in rows(r)["strength (main)"]["assumes"]


def test_bracket_pulled_off_a_wall_keeps_its_wall():
    """an L bracket on a wall, weight on its arm: nothing presses it into the wall as a whole, so the wall it is pried against stays whether or not the request names it, and only backed false takes it away"""
    def L(backed):
        i = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-x", "at": [0, 0, 0], "screw": "M5", "hole": "clearance", "count": 2, "layout": "line", "dx": 30, "dy": 0, "backed": backed}
        part = cand([box("w", [0, -25, -30], [6, 50, 60]), box("a", [0, -25, -30], [60, 50, 6])] + [{"id": f"h{k}", "type": "hole_at", "at": [6, y, 10], "axis": "-x", "d": 5.5, "through": True} for k, y in enumerate((-15, 15))])
        i["at"] = [0, 0, 10]
        return J.judge(spec([i, pad("l", "load", "+z", [50, 0, -24], 10, 40)], [{"on": "l", "force_n": [0, 0, -100]}], limits={"max_deflection_mm": 2}), part)
    n, t, f = L(None), L(True), L(False)
    assert sag(n) == pytest.approx(sag(t), rel=1e-6) and sag(f) > sag(t)
    assert any(x["n"] == "wall" for x in n["detail"]["fea"]["reactions"]["main"])
    told = float(rows(n)["b: screw strength"]["method"].split(": ")[1].split(" N pull")[0])          # the rows about the screws may count on more than the figure for the plugs, and the record says how much
    assert told == pytest.approx(n["detail"]["pull"]["checked_n"], abs=1) and told >= n["detail"]["pull"]["each_n"]


def test_the_pull_told_for_wall_plugs_balances_the_load():
    """4,461 N of pull and 3,158 N of side force stood in a bracket that carries 588 N (judge, 2 Jan 2027): hole rims held fast push against each other. What is told for the plugs is balanced by the wall alone"""
    i = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-x", "at": [0, 0, 0], "screw": "M8", "hole": "clearance", "count": 2, "layout": "line", "dx": 0, "dy": 64, "backed": None}
    part = cand([box("w", [0, -48, -78], [12, 96, 200]), box("a", [0, -48, 110], [220, 96, 12])] + [{"id": f"h{k}", "type": "hole_at", "at": [12, 0, z], "axis": "-x", "d": 9, "through": True} for k, z in enumerate((-32, 32))])
    r = J.judge(spec([i, pad("l", "load", "+z", [210, 0, 122], 10, 90)], [{"on": "l", "force_n": [0, 0, -588]}]), part, level="final")
    p = r["detail"]["pull"]
    assert p["by"] == "balance" and p["side_n"] == pytest.approx(294, abs=0.1)
    assert p["total_n"] == pytest.approx(p["push_n"], rel=0.01)
    assert max(p["each"]) * p["below_mm"] == pytest.approx(588 * 210, rel=0.02)          # by hand: one screw pulls, so pull times its height above the wall's push is the load's moment
    assert 588 * 210 / 110 < p["each_n"] < p["checked_n"]          # no lower than with the push at the leg's foot. How near the screw the push comes depends on the wall: 56, 49 and 38 mm below it at 5, 10 and 50 N/mm3


def test_pillow_block_flat_on_a_bench():
    """a bearing block bolted down, shaft load straight down: on a bench (backed true) it is a block in compression, hardly moving; the same words without the bench are judged on the two bolts"""
    def block(backed):
        i = {"id": "b", "role": "fixed", "kind": "bolt_pattern", "normal": "-z", "at": [0, 0, 0], "screw": "M8", "hole": "clearance", "count": 2, "layout": "line", "dx": 80, "dy": 0, "backed": backed}
        part = cand([box("foot", [-55, -15, 0], [110, 30, 12]), box("body", [-25, -15, 0], [50, 30, 55]), {"id": "bore", "type": "hole_at", "at": [0, 15, 30], "axis": "-y", "d": 22, "through": True}]
                    + [{"id": f"h{k}", "type": "hole_at", "at": [x, 0, 12], "axis": "-z", "d": 9, "through": True} for k, x in enumerate((-40, 40))])
        return J.judge(spec([i, {"id": "s", "role": "load", "kind": "bore", "normal": "+y", "at": [0, 0, 30], "d_mm": 22, "fit": "plain"}], [{"on": "s", "force_n": [0, 0, -2000]}], limits={"max_deflection_mm": 0.1}), part)
    t, n = block(True), block(None)
    got = t["detail"]["fea"]["reactions"]["main"]
    wall = sum(x["force_n"][2] for x in got if x["n"] == "wall")                             # small: the clamped rings under the washers press on the bench too and are far stiffer than WALL_K
    assert wall > 50 and sum(x["force_n"][2] for x in got) == pytest.approx(2000, rel=1e-3)
    assert not any(x["n"] == "wall" for x in n["detail"]["fea"]["reactions"]["main"])
    assert rows(t)["deflection (main)"]["ok"] and sag(n) > 1.5 * sag(t)


def test_a_face_that_stands_on_posts_is_not_held_all_over():
    def go(backed):
        return J.judge(spec([pad("f", "fixed", "-z", [0, 0, 0], 100, 60, backed=backed), pad("l", "load", "+z", [0, 0, 5], 20, 20)], [{"on": "l", "force_n": [0, 0, -100]}]), cand([box("p", [-50, -30, 0], [100, 60, 5])]))
    r = go(False)
    assert "does not say where it touches" in r["detail"]["fea_skipped"] and not rows(r)["strength (main)"]["ok"]
    assert rows(go(True))["strength (main)"]["ok"] and "as if glued" in rows(go(None))["strength (main)"]["assumes"]


def test_the_pull_on_wall_screws_is_a_moment_balance_about_the_edge_that_presses():
    """by hand: 250 N at 100 mm out is 25 N m; screws 40 and 10 mm above the lower edge of the back: T = M d / sum d^2 = 25000 * 40 / 1700 = 588 N on the upper one"""
    import numpy as np
    from shapely.geometry import box
    from phlasma.request import judge as J
    n = np.array([-1.0, 0, 0])
    u, v = J.basis(n)
    at = np.array([0.0, 0, 25])
    corners = [np.array([0.0, y, z]) for y in (-20, 20) for z in (0, 60)]
    a, b = [c @ u for c in corners], [c @ v for c in corners]
    M = type("M", (), {"planes": [{"n": n, "w": 0.0, "poly": box(min(a), min(b), max(a), max(b))}]})()
    W = {"m": {"kind": "bolt_pattern", "n": n, "at": at, "screw": "M6"}, "l": {"kind": "pad", "n": np.array([0, 0, 1.0]), "at": np.array([100.0, 0, 60])}}
    found = {"m": [{"at": np.array([0.0, 0, 10])}, {"at": np.array([0.0, 0, 40])}]}
    p = J.pull(M, W, found, ["m"], {"main": [{"on": "l", "force_n": [0, 0, -250.0]}]})
    assert abs(p["each_n"] - 25000 * 40 / 1700) < 0.1 and p["arm_mm"] == 40 and p["hardest"] == 1
    W["l"]["at"] = np.array([100.0, 0, 30])
    q = J.pull(M, W, found, ["m"], {"main": [{"on": "l", "force_n": [300.0, 0, 0]}]})          # pulled straight off, 5 mm above the middle of the screws: nothing presses, so 300 / 2 + 300 * 5 * 15 / (2 * 15^2) = 200
    assert abs(q["each_n"] - 200) < 0.1


def test_a_pocket_between_two_gussets_is_judged_from_the_side_a_cutter_comes_from():
    """38 mm deep with sharp or 3 mm corners passed as ten times the rule, because each corner was looked at without the third wall"""
    from build123d import Axis, Box, Pos, fillet
    block = Pos(30, 0, 20) * Box(60, 50, 40) - Pos(33.5, 0, 24) * Box(53, 30, 40) - Pos(60, 0, 20) * Box(20, 30, 60)          # a back, a floor and two sides; open above and in front
    M = Measured(block)
    assert M.inside_corners() == []
    got = M.pocket_corners()
    assert len(got) == 2 and all(c["r"] == 0 and c["depth"] == pytest.approx(36, abs=0.1) for c in got)
    up = [e for e in block.edges().filter_by(Axis.Z) if abs(e.center().X - 7) < 0.1 and abs(abs(e.center().Y) - 15) < 0.1]
    got = Measured(fillet(up, 4)).pocket_corners()
    assert len(got) == 2 and all(c["r"] == pytest.approx(4) and 36 <= c["depth"] <= 40.1 for c in got)          # judged along the rounded edges, the kindest way in


def test_a_socket_that_was_asked_for_is_broached():
    sock = lambda af, deep, n=6: cand([{"id": "b", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": 30, "length": 60}, {"id": "s", "type": "regular_prism", "mode": "cut", "n": n, "across_flats": af, "at": [0, 0, 61], "axis": "-z", "length": deep + 1}])
    asked = {**spec([], process="cnc"), "text": "a 30 mm steel bar with a socket for a hex key in the end"}
    for n in (6, 4):
        r = rows(J.judge(asked, sock(12, 16, n)))["make (inside corners)"]
        assert r["ok"] and "broached" in r["method"]
    assert "make (inside corners)" in bad(J.judge(asked, sock(12, 30)))                         # deeper than a broach goes
    assert "make (inside corners)" in bad(J.judge(spec([], process="cnc"), sock(12, 16)))        # nobody asked for a socket


def test_an_edge_asked_to_be_sharp_may_be_thin():
    import math
    blade = cand([{"id": "b", "type": "prism", "normal": "x", "points": [[0, 0], [60, 0], [60, 3], [3 / math.tan(math.radians(6)), 3]], "from": 0, "depth": 100}])
    S0 = spec([], process="cnc")
    assert "minimum wall" in {r["name"] for r in J.judge({**S0, "text": "a blade 100 x 60 x 3"}, blade)["rows"] if not r["ok"]}
    assert "minimum wall" not in bad(J.judge({**S0, "text": "a blade 100 x 60 x 3, long edge ground sharp"}, blade))


def test_a_wall_the_person_gave_is_no_fault():
    bob = cand([{"id": "b", "type": "revolve", "axis": "z", "at": [0, 0, 0], "profile": [[3, 0], [10.15, 0], [10.15, 1], [4.5, 1], [4.5, 10], [10.15, 10], [10.15, 11], [3, 11]]}])
    s = {**spec([], process="cnc", material="POM_C"), "dims": {"ft": {"value": 1.0, "quote": "1 mm thik"}}}
    assert "minimum wall" not in bad(J.judge(s, bob)) and "minimum wall" in bad(J.judge({**s, "dims": {}}, bob))
