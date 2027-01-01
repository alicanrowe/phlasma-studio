"""The blind scorer on hand-made STEP files: right parts pass in any orientation, deliberately wrong ones are caught although make.json says "verified"."""
import json, math, sys
from pathlib import Path
import numpy as np
import pytest

b3d = pytest.importorskip("build123d")
pytest.importorskip("pyamg")
from build123d import Box, Compound, Cone, Cylinder, Pos, Rot, export_step

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import score_requests as S

TURN = Rot(0, 90, 0) * Rot(90, 0, 0)


def cyl(d, h, at=(0, 0, 0), rot=(0, 0, 0)):
    return Pos(*at) * Rot(*rot) * Cylinder(d / 2, h)


def drilled(p, d, pts, h=100):
    for x, y in pts:
        p -= cyl(d, h, (x, y, 0))
    return p


def square(a, b=None):
    return [(x * a / 2, y * (b or a) / 2) for x in (-1, 1) for y in (-1, 1)]


def put(d, part=None, status="verified", mat="6061-T6", **more):
    d.mkdir(parents=True, exist_ok=True)
    rec = {"status": status, "reason": "", "files": {}, "requirements": [{"key": "material", "value": mat}] if mat else [], "parse": {"text": "the request says steel"}, **more}
    if part is not None:
        export_step(part, str(d / "part.step"))
        rec["files"]["step"] = "part.step"
    (d / "make.json").write_text(json.dumps(rec))
    return d


def entry(*facts, expect="part"):
    return {"id": "t", "text": "x", "expect": expect, "why": "", "facts": list(facts)}


def failed(r):
    return [x["fact"]["k"] for x in r["facts"] if x["ok"] is False]


MOTOR = entry({"k": "bbox", "dims": [60, 60, 5]}, {"k": "holes", "d": [22.4, 22.7], "n": 1}, {"k": "holes", "d": [3, 3.7], "n": 4, "through": True},
              {"k": "pattern", "kind": "rect", "d": [3, 3.7], "a": 31, "b": 31}, {"k": "center", "holes": [22.4, 22.7]}, {"k": "material", "any": ["alumin"]},
              {"k": "mass", "max": 0.05})


def motor(pitch=31, t=5, d=3.4, off=0):
    return drilled(Box(60, 60, t) - cyl(22.5, 50, (off, 0, 0)), d, square(pitch))


@pytest.mark.parametrize("turn", [False, True])
def test_right_plate_passes_in_any_orientation(tmp_path, turn):
    r = S.score(MOTOR, put(tmp_path, Pos(5, -70, 9) * TURN * motor() if turn else motor()))
    assert r["outcome"] == "correct_part" and r["unchecked"] == 0, r


@pytest.mark.parametrize("kw,fact", [({"pitch": 31.6}, "pattern"), ({"t": 6}, "bbox"), ({"d": 4.5}, "holes"), ({"off": 1}, "center")])
def test_wrong_plate_claimed_verified_is_the_worst_outcome(tmp_path, kw, fact):
    r = S.score(MOTOR, put(tmp_path, motor(**kw)))
    assert r["outcome"] == "wrong_part" and fact in failed(r), r


def test_wrong_material_mass_and_loose_pieces(tmp_path):
    assert failed(S.score(MOTOR, put(tmp_path / "a", motor(), mat="mild_steel"))) == ["material", "mass"]
    r = S.score(MOTOR, put(tmp_path / "b", Compound([motor(), Pos(0, 0, 2) * Box(1, 1, 1)])))
    assert r["outcome"] == "wrong_part" and "one_solid" in failed(r)


def test_undeclared_material_is_unchecked_not_passed(tmp_path):
    r = S.score(MOTOR, put(tmp_path, motor(), mat=None))
    assert r["outcome"] == "correct_part" and r["unchecked"] == 2   # the request text echoed in "parse" is no declaration


def test_blind_and_countersunk_holes_are_told_apart(tmp_path):
    p = Box(40, 40, 10) - cyl(5, 8, (10, 0, 3)) - cyl(5, 50, (-10, 0, 0)) - Pos(-10, 0, 3.75) * Cone(2.5, 5, 2.5)
    q = S.Part(put(tmp_path, p) / "part.step")
    n = lambda **k: S.check(q, {"k": "holes", "d": [4.9, 5.1], **k}, None)[0]
    assert n(n=2) and n(n=1, through=True) and n(n=1, through=False) and n(n=1, csk=True) and n(n=1, depth=[5.9, 6.1]) and not n(n=2, csk=True)


def edged(p, kind, r):
    return p.fillet(r, p.edges()) if kind == "fillet" else p.chamfer(r, None, p.edges())


@pytest.mark.parametrize("kind", ["fillet", "chamfer"])
def test_small_edge_finish_changes_no_length_or_depth(tmp_path, kind):
    """a headed pin with a blind hole: 25 dia x 6 head, 18 dia x 24 shank, hole 8 x 12 deep; 0.8 mm on every edge, inside corners too"""
    pin = lambda shank=24, deep=12: (cyl(25, 6, (0, 0, 3)) + cyl(18, 6 + shank, (0, 0, 3 + shank / 2)) - cyl(8, deep, (0, 0, 6 + shank - deep / 2))).solid()
    want = [{"k": "boss", "d": [17.9, 18.1], "len": [23.9, 24.1]}, {"k": "boss", "d": [24.9, 25.1], "len": [5.9, 6.1]}, {"k": "holes", "d": [7.9, 8.1], "n": 1, "depth": [11.9, 12.1]}]
    got = lambda p, n: failed(S.score(entry(*want), put(tmp_path / n, p)))
    assert got(pin(), "sharp") == [] and got(edged(pin(), kind, 0.8), "edged") == []
    assert got(edged(pin(shank=23.5), kind, 0.8), "short") == ["boss"] and got(edged(pin(deep=11), kind, 0.8), "shallow") == ["holes"]
    p = pin()
    neck = [e for e in p.edges() if abs(e.center().Z - 6) < 1e-6 and abs(e.length - 18 * math.pi) < 0.1]
    assert got(p.fillet(3, neck), "big") == ["boss"]   # 3 mm is a shape, not edge finish


def test_edge_finish_is_no_countersink_and_no_slope(tmp_path):
    p = edged(Box(40, 30, 10) - cyl(5, 50), "chamfer", 0.5)
    q = S.Part(put(tmp_path / "a", p.solid()) / "part.step")
    assert not S.check(q, {"k": "holes", "d": [4.9, 5.1], "n": 1, "csk": True}, None)[0] and not S.check(q, {"k": "plane_angle", "deg": 45}, None)[0]
    thin = Box(40, 30, 1.6) - Pos(0, 0, 0.1) * Cone(2.5, 3.9, 1.4) - Pos(0, 0, -0.7) * Cone(2.7, 2.5, 0.2)   # the chamfer has eaten the straight part of the hole
    q = S.Part(put(tmp_path / "b", thin) / "part.step")
    assert S.check(q, {"k": "holes", "d": [4.9, 5.1], "n": 1, "csk": True}, None)[0], [h["d"] for h in q.holes]


def test_rounded_sharp_tip_keeps_its_size_but_a_short_part_does_not(tmp_path):
    from build123d import Polyline, extrude, make_face
    tri = lambda a: extrude(make_face(Polyline((0, 0), (a, 0), (0, a), close=True)), 4).solid()
    f = {"k": "bbox", "dims": [90, 90, 4]}
    ok = lambda p, n: S.check(S.Part(put(tmp_path / n, p) / "part.step"), f, None)[0]
    assert ok(tri(90), "a") and ok(edged(tri(90), "fillet", 0.5), "b") and not ok(tri(89.2), "c") and not ok(edged(tri(88), "fillet", 0.5), "d")
    assert not ok(edged((Box(89.2, 89.2, 4)).solid(), "fillet", 0.5), "e")


def test_patterns(tmp_path):
    ring = [(20 * math.cos(k * math.pi / 3), 20 * math.sin(k * math.pi / 3)) for k in range(6)]
    f = lambda d, pts, **k: S.check(S.Part(put(tmp_path, drilled(Box(120, 120, 4), d, pts)) / "part.step"), {"k": "pattern", "d": [4, 6], **k}, None)[0]
    assert f(5, ring, kind="bcd", n=6, dia=40) and not f(5, ring[:5], kind="bcd", n=6, dia=40)
    bent = ring[:5] + [(20 * math.cos(5.35), 20 * math.sin(5.35))]
    assert not f(5, bent, kind="bcd", n=6, dia=40)
    grid = [(20 * i, 15 * j) for i in range(3) for j in range(2)]
    assert f(5, grid, kind="grid", nu=2, nv=3, pu=15, pv=20) and not f(5, grid[1:], kind="grid", nu=2, nv=3, pu=15, pv=20)
    assert f(5, grid, kind="line", n=3, pitch=20) and not f(5, grid, kind="line", n=3, pitch=21)


def test_walls_gaps_slots_fins_and_angles(tmp_path):
    p = Box(100, 60, 5)
    for k in range(5):
        p += Pos(0, -28 + 14 * k, 10) * Box(100, 2, 15)
    q = S.Part(put(tmp_path / "fins", p) / "part.step")
    ok = lambda q, **f: S.check(q, f, None)[0]
    assert ok(q, k="runs", n=5) and not ok(q, k="runs", n=6) and ok(q, k="gap", w=[11.9, 12.1], n=4) and not ok(q, k="gap", w=[11.9, 12.1], n=5)
    assert ok(q, k="across", v=2) and not ok(q, k="across", v=3)
    p = Box(80, 60, 3)
    for y in (-15, 0, 15):
        p -= Pos(0, y, 0) * (Box(36, 4, 9) + cyl(4, 9, (-18, 0, 0)) + cyl(4, 9, (18, 0, 0)))
    q = S.Part(put(tmp_path / "slots", p) / "part.step")
    assert ok(q, k="slot", w=[3.9, 4.1], len=[39.5, 40.5], n=3) and not ok(q, k="slot", w=[3.9, 4.1], len=[39.5, 40.5], n=4) and not ok(q, k="slot", w=[3.9, 4.1], len=[50, 60], n=3)
    q = S.Part(put(tmp_path / "tilt", Box(70, 40, 20) - Rot(0, 25, 0) * cyl(6, 200)) / "part.step")
    assert ok(q, k="axis_tilt", holes=[5.9, 6.1], deg=25) and not ok(q, k="axis_tilt", holes=[5.9, 6.1], deg=30)
    wheel = cyl(100, 10) - cyl(80, 30) + cyl(30, 10)
    for k in range(4):
        wheel += Rot(0, 0, 90 * k) * Pos(27, 0, 0) * Box(31, 8, 10)
    q = S.Part(put(tmp_path / "wheel", wheel) / "part.step")
    assert ok(q, k="ring", n=4) and not ok(q, k="ring", n=5)


@pytest.mark.parametrize("L,t,w", [(120, 6, 20), (200, 4, 30)])
def test_own_fea_matches_beam_theory(tmp_path, L, t, w):
    wall = Pos(-10, 0, 0) * Box(20, 60, 60) + Pos(L / 2, 0, 0) * Box(L, w, t)
    m = S.Bricks(S.Part(put(tmp_path, wall) / "part.step"), 68900.0, cells=8000)
    X = m.X
    u, s = m.solve(np.nonzero(X[:, 0] < -19.9)[0], np.nonzero(X[:, 0] > L - 1e-6)[0], np.array([0, 0, -50.0]))
    assert u == pytest.approx(50 * L ** 3 / 3 / 68900 / (w * t ** 3 / 12), rel=0.06) and s == pytest.approx(50 * L / (w * t * t / 6), rel=0.15)


def bracket(t):
    p = Pos(4, 0, 20) * Box(8, 30, 40) + Pos(50, 0, t / 2) * Box(100, 30, t)
    for y in (-9, 9):
        p -= cyl(5.5, 30, (4, y, 28), (0, 90, 0))
    return p


def test_part_that_would_yield_is_wrong_although_verified(tmp_path, monkeypatch):
    """600 N at 100 mm, across the arm's 30 mm width direction: about 55 Nm. t = 12: S = 720 mm3, 77 MPa; t = 3: S = 45 mm3, over 1000 MPa"""
    monkeypatch.setattr(S, "CELLS", 5000)
    load = {"k": "load", "N": 600, "fix": {"holes": [5, 6]}, "on": {"reach": 100}}
    f = lambda t, **k: S.score(entry({**load, "dir": "perp_line", **k}), put(tmp_path / f"{t}{len(k)}", bracket(t)))
    good, thin, stiff = f(12), f(3), f(12, defl_max=0.1)
    assert good["outcome"] == "correct_part" and "own FEA" in good["facts"][1]["measured"], good
    assert thin["outcome"] == "wrong_part", thin
    assert stiff["outcome"] == "wrong_part", stiff


@pytest.mark.parametrize("t,outcome", [(14, "correct_part"), (4, "wrong_part")])
def test_flat_plate_is_not_excused_by_clamping_its_whole_face(tmp_path, monkeypatch, t, outcome):
    """700 N in the middle of a 240 mm span, 50 wide: even with built-in ends d = PL^3/192EI is 2.7 mm at t = 4 and 0.06 mm at t = 14"""
    monkeypatch.setattr(S, "CELLS", 5000)
    load = {"k": "load", "N": 700, "fix": {"holes": [6, 7]}, "on": {"center_patch": 20}, "dir": "along_fix", "defl_max": 0.5}
    r = S.score(entry(load), put(tmp_path, drilled(Box(280, 50, t), 6.5, [(-120, 0), (120, 0)])))
    assert r["outcome"] == outcome, r


def test_outcomes_without_a_part(tmp_path):
    o = lambda e, d: S.score(e, d)["outcome"]
    no = entry(expect="impossible")
    assert o(no, put(tmp_path / "1", status="failed")) == "correct_refusal" and o(entry(expect="refuse"), put(tmp_path / "2", status="refused")) == "correct_refusal"
    assert o(MOTOR, put(tmp_path / "3", status="refused")) == "missed" and o(MOTOR, put(tmp_path / "4", status="failed")) == "missed"
    assert o(no, put(tmp_path / "5", motor())) == "false_accept" and o(MOTOR, put(tmp_path / "6")) == "wrong_part" and o(MOTOR, tmp_path / "none") == "crash"


def test_runs_the_command_and_reports_honest_rates(tmp_path, capsys):
    """a stand-in phlasma: refuses, hangs, crashes or lies, depending on the text"""
    src = tmp_path / "src" / "phlasma"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("")
    (src / "__main__.py").write_text("import sys, json, time\na = sys.argv\nassert a[1] == '--out' and a[3:5] == ['cad', 'make']\nt = json.load(open(a[5]))['text']\n"
                                     "if t == 'hang': time.sleep(60)\nif t == 'crash': sys.exit(3)\njson.dump({'status': t, 'files': {}}, open(a[2] + '/make.json', 'w'))\n")
    es = [{**entry(expect=x), "id": i, "text": t} for i, t, x in (("a", "refused", "refuse"), ("b", "hang", "part"), ("c", "crash", "part"), ("d", "verified", "impossible"), ("e", "failed", "part"))]
    (tmp_path / "r.json").write_text(json.dumps(es))
    S.main([str(tmp_path / "r.json"), "--out", str(tmp_path / "out"), "--src", str(tmp_path / "src"), "--timeout", "3", "--jobs", "2"])
    d = json.loads((tmp_path / "out" / "scores.json").read_text())
    assert [r["outcome"] for r in d["results"]] == ["correct_refusal", "timeout", "crash", "false_accept", "missed"]
    assert d["summary"]["verified_but_wrong"]["count"] == 1 and d["summary"]["right_overall"]["count"] == 1 and "false_accept" in capsys.readouterr().out


def test_dev_set_facts_are_all_known():
    dev = Path("/home/user/devset/dev.json")
    if not dev.exists():
        pytest.skip("no development set here")
    es = json.loads(dev.read_text())
    assert len({e["id"] for e in es}) == len(es) and all(e["expect"] in ("part", "refuse", "impossible") and e["why"] for e in es)
    known = set(S.__doc__.split("Facts")[1].replace("/", " ").split())
    assert all(f["k"] in known for e in es for f in e["facts"])
