"""Red team for the 3-axis chain, fixed seeds, short version of tools/fuzz_cam3d.py (run that for more): damaged files against the judge, cam_sim3d against
point samples, random parts through the planners. Simulation only, nothing run on a machine."""
import math
import pathlib
import re
import sys

import numpy as np
import pytest

for _m in ("numba", "contourpy", "manifold3d", "trimesh"):
    pytest.importorskip(_m)
from phlasma.cad import cam, cam3d as M, cam3d_core as K, cam_posts as P, cam_rough as R, cam_sim3d as S  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "tools"))         # a plain import: numba's cache needs the module's name
import fuzz_cam3d as Z  # noqa: E402


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    return Z.damage_base(str(tmp_path_factory.mktemp("fuzz")))


def post(base, cid, edit=None):
    f = P.post_files(base["pl"]["prog"], cid, stock=base["pl"]["box"])
    if edit:
        k = list(f)[-1]
        new = edit(f[k])
        assert new != f[k], "the edit changed nothing"
        f[k] = new
    return f


# ---------------------------------------------------------------- damaged files

def test_random_damage_does_not_get_past_the_judge(base):
    tally, esc, fa = Z.run_damage(20, 5, ["haas", "heidenhain"], base)
    print(dict(tally), esc)
    assert tally["ESCAPE"] == 0 and tally["passes but the control refuses it"] == 0 and tally["judge crash"] == 0
    assert tally["harmful"] >= 5 and not [f for f in fa if f[1] == "good"]


@pytest.mark.parametrize("cid", list(P.CONTROLLERS))
def test_good_files_pass(base, cid):
    f = post(base, cid)
    bad, rep = Z.judged(f, cid, base)
    assert not bad and P.same_program(base["pl"]["prog"], f, cid) == []
    if P.CONTROLLERS[cid]["cfg"]["m6"]:
        assert any("unknown here and not judged" in n for n in rep["notes"])                 # the report says what it cannot see


# each of these passed before: a harmful edit, found by the fuzzer or by reading. (Losing G90 or G17 from the first line alone is harmless where the block
# after the tool change sets them again.)
HOLES = [("linuxcnc", "G90 G17 G54", "G90 G18 G54"), ("linuxcnc", "G21 G17", "G17"), ("grbl", "G17 G90 G94", "G17 G94"), ("mach3", " G94", " G93"), ("mach3", "G91.1\n", ""),
         ("linuxcnc", "G90 G17 G54", "G90 G17 G55"), ("siemens", "G54", "G55"), ("haas", "G53 G00 Z0.", "G53 G00 Z-250."), ("linuxcnc", "G53 G0 Z0", "G53 G0 Z-250"),
         ("linuxcnc", "M3", "M4"), ("heidenhain", "FMAX M3", "FMAX M4"), ("linuxcnc", "(tag finish_raster)\n", "G41\n"), ("mach4", "(tag finish_raster)\n", "G52\n"),
         ("fanuc", "(TAG FINISH_RASTER)\n", "G68\n"), ("grbl", "(tag finish_raster)\n", "G43.1\n"), ("mach4", "(tag finish_raster)\n", "M98\n"),
         ("linuxcnc", "(tag finish_raster)\n", "G90.1\n"), ("heidenhain", "TOOL CALL 2 Z", "TOOL CALL 2 Z DL-1"), ("linuxcnc", "S15915", "S31830")]


@pytest.mark.parametrize("cid,a,b", HOLES, ids=[f"{c} {a.strip()} to {b.strip()}" for c, a, b in HOLES])
def test_what_the_reader_does_not_act_on_is_an_error(base, cid, a, b):
    bad, _ = Z.judged(post(base, cid, lambda t: t.replace(a, b, 1)), cid, base)
    assert bad


def test_program_end_in_the_middle(base):
    for cid, m in (("haas", "M30\n"), ("siemens", "M30\n")):
        tag = "(TAG FINISH_RASTER)\n" if cid == "haas" else "; tag finish_raster\n"
        assert Z.judged(post(base, cid, lambda t: t.replace(tag, m, 1)), cid, base)[0]


def test_a_word_cut_off_before_its_number():
    for cid in ("marlin", "linuxcnc", "haas", "siemens", "heidenhain"):
        line = {"heidenhain": "9 L X+1 Y F100", "siemens": "G1 X1 Y F100"}.get(cid, "G1 X1. Y F100.")
        assert any("number" in e or "cannot read" in e for e in P.read_back(f"G90 \n{line}\n", cid)["errors"]), cid


def test_wrong_feed_needs_the_plan(base):
    """a feed is not a geometry error: the replay passes it, same_program does not"""
    f = post(base, "linuxcnc", lambda t: t.replace("F954.9", "F9549", 1))
    rep = M.judge_files(f, "linuxcnc", base["pl"], base["job"])[0]
    assert rep["pass"] and {q["code"] for q in rep["controller_rules"]} == {"not_the_plan"}       # geometry is fine; only the comparison with the plan objects
    bad = P.same_program(base["pl"]["prog"], f, "linuxcnc")
    assert bad and bad[0]["code"] == "not_the_plan" and "9549" in bad[0]["msg"]
    f = post(base, "linuxcnc", lambda t: "\n".join(t.splitlines()[:-400]))
    assert "missing" in P.same_program(base["pl"]["prog"], f, "linuxcnc")[-1]["msg"]


def test_same_program_with_cycles_helices_and_tiny_steps():
    """what the writers change on purpose is no difference: cycles, full turns in halves, steps under the number grid; a hole moved by 0.01 mm is one"""
    p = cam.Program(safe_z=6.0)
    p.use(K.Tool3(1, 3.0, 2, "flat", 150.0, 0.03))
    p.rapid(3.0, 0.0)
    p.rapid(z=0.5)
    p.line(3.0, 0.0, 0.0, 100.0)
    p.arc(3.0, 0.0, -0.5, 0.0, 0.0, True, 150.0)
    p.arc(3.0, 0.0, -0.5, 0.0, 0.0, False, 300.0)
    p.line(3.00001, 0.0, -0.5, 777.0)
    p.line(6.0, 0.0, -0.5, 300.0)
    p.rapid(z=6.0)
    for tid, q in ((2, 1.0), (3, None)):
        d = cam.Tool(tid, 2.0, 2, "drill", 60.0, fn_mm=0.05)
        cam.drill(p, d, [(-4.0, 2.0), (4.0, 2.0)], -4.0, peck=q)
    for cid in P.CONTROLLERS:
        f = P.post_files(p, cid)
        assert P.same_program(p, f, cid) == [], cid
        k = list(f)[-1]
        new = {**f, k: re.sub(r"X(\+?)4\.?(?=\s)", r"X\g<1>4.01", f[k])}
        assert new != f and P.same_program(p, new, cid), cid


# ---------------------------------------------------------------- approach and machine-zero moves

def test_approach_moves_are_judged(base):
    bad, _ = Z.judged(post(base, "linuxcnc", lambda t: t.replace("G43 H2 Z5.5", "G43 H2 Z-1.5")), "linuxcnc", base)
    assert "rapid" in bad                                                                    # dropped into the part right after the tool change
    k = list(post(base, "grbl"))[-1]
    for a, b, msg in (("G0 Z5.5\n", "", "before the height is known"), ("G0 Z5.5\n", "G0 Z2\n", "from an unknown place")):
        f = post(base, "grbl", lambda t: t.replace(a, b, 1))
        rep = Z.judged(f, "grbl", base)[1]
        assert any(msg in e for e in rep["program_errors"]), (k, rep["program_errors"])


def test_approach_over_a_fixture():
    """tool change, then straight down beside the stock: into a clamp, or past it"""
    head, tail = "(NOT RUN ON ANY MACHINE)\nG21 G17 G90 G94\nG91.1\nG54\nG53 G0 Z0\nT1 M6\nS9000 M3\n", "G1 X5 F300\nG0 Z5\nM5\nG53 G0 Z0\nM30\n"
    t = {1: K.Tool3(1, 3.0, 2, "flat")}
    for x, hit in ((-16.0, True), (-12.0, False)):
        rb = P.read_back(f"{head}G0 X{x} Y0\nG43 H1 Z-1\n{tail}", "linuxcnc")
        assert not rb["errors"]
        mv = P.program_moves(rb)
        sim = S.simulate3({"moves": mv}, t, (-10, -5, -4, 10, 5, 0), px=0.2, fixtures=[(-22, -3, -4, -17, 3, 9)])
        ev = [e for e in sim.events if e["check"] == "fixture"]
        assert bool(ev) == hit and not sim.errors
        assert len(sim.vol) == len(mv) == len(sim.moves) and sim.last.max() < len(mv)        # indices are those of the list that went in
        assert all(e["move"] < len(mv) for e in sim.events)


# ---------------------------------------------------------------- cam_sim3d against samples

def test_sweep_against_samples():
    tally, worst = Z.run_sweep(60, 9)
    print(dict(tally), worst)
    assert tally["HEIGHTS DIFFER"] == tally["MISSED HIT"] == 0 and tally["hits"] > 15
    assert worst["over"] < 1e-3 and worst["under"] < 0.03
    keep = S._prof
    t = K.Tool3(1, 6.0, 2, "ball")
    mv = [{"type": "line", "start": (-9.0, 0.0, -2.0), "end": (9.0, 0.5, -1.0), "feed": 300.0, "rpm": 1.0, "tool": 1, "line": 1}]
    sim = S.simulate3(mv, {1: t}, (-5, -5, -6, 5, 5, 0), px=0.2)
    h = np.zeros_like(sim.hf.z)
    Z._stamp(Z.sample(dict(kind="line", a=mv[0]["start"], b=mv[0]["end"]), 0.02), 3.05, 3.05, np.zeros((0, 2)), h, h - 99, -5.0, -5.0, 0.2, np.zeros((10 ** 4, 2)))
    assert np.abs(h - sim.hf.z).max() > 0.03 and keep is S._prof                            # a cutter 0.1 mm too big would be seen


# ---------------------------------------------------------------- planners

def test_random_parts_rough():
    tally, cases = Z.run_plan(6, 21, "rough")
    print(dict(tally))
    assert tally["FAULTY"] == tally["PLANNER CRASH"] == tally["TEXT IS NOT THE PLAN"] == 0 and tally["clean"] >= 4, cases


def test_shank_stays_off_walls_taller_than_the_flutes(tmp_path):
    """seed 2 case 2 of the fuzzer: a shank as wide as the cutter used to rub along a wall above the flutes (0.84 mm of overlap in height)"""
    tally, cases = Z.run_plan(3, 2, "rough", only=2)
    assert tally["clean"] == 1, cases
    job, *_ = Z.random_job(np.random.default_rng([2, 2]), str(tmp_path / "p.stl"), "rough")
    pl = M.plan(job)
    for t in pl["tools"].values():
        t.flute_len = 0.5                                                                    # broken input: shorter flutes than planned
    rep = M.judge_files(P.post_files(pl["prog"], "haas", stock=pl["box"]), "haas", pl, job)[0]
    assert rep["checks"]["shank"] == "FAIL"


def _load_rough_tests():
    import importlib.util
    spec = importlib.util.spec_from_file_location("cam_rough_replay", pathlib.Path(__file__).with_name("test_cam_rough.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _engaged(prog, tool, box, top, heights):
    """largest engagement of the roughing moves at each height above the tip, by the replay of tests/test_cam_rough.py"""
    TR = _load_rough_tests()
    x0, y0, nx, ny = K.grid_for(box, TR.FINE)
    pts, kind, tag = TR.samples(prog.moves)
    on, out = (kind == 1) & np.isin(tag, ("rough", "rough_wall", "rough_link")), []
    for h in heights:
        o = np.zeros(len(pts))
        TR._engagement(pts, kind, np.full((ny, nx), float(top)), x0, y0, TR.FINE, tool.r, tool.corner_r, np.array([h]), 1, o)
        out.append(float(o[on].max()))
    return out


def test_ball_engagement_between_the_checked_heights(monkeypatch):
    """material between two heights the planner looks at: 0.6 mm apart (the old spacing) lets webs through, 0.15 mm does not"""
    part = Z.smooth_part(np.random.default_rng(1), np.array([5.0, 4.0]), 2.5, -4.0)
    box, t = (-5.0, -4.0, 5.0, 4.0), K.Tool3(1, 3.0, 2, "ball", 150.0, 0.03)
    hf, got = K.height_field(part["mesh"].triangles.astype(float), box, 0.25, -4.0), {}
    for ring in (0.6, 0.15):
        monkeypatch.setattr(R, "RING", ring)
        pr = cam.Program(safe_z=6.0)
        R.rough(pr, hf, 0.4, t, stepdown=1.0, stepup=0.5, max_engagement_deg=80.0, leave=0.2)
        got[ring] = max(_engaged(pr, t, box, 0.4, (0.25, 0.3, 0.35)))
    print(got)
    assert got[0.15] <= 84.0 and got[0.6] > 95.0                                            # 84: the limit of 80 and the replay's own 4 deg


def test_truth_reader_agrees_with_closed_form():
    """the fuzzer's own ground truth: a slot of known depth, a rapid into the block, a mode nobody set"""
    ok = "G21 G17 G90 G94\nG91.1\nG54\nG53 G0 Z0\nT1 M6\nS9000 M3\nG0 X-9 Y0\nG43 H1 Z5\nZ-1\nG1 X9 F300\nG0 Z5\nG53 G0 Z0\nM30\n"
    t, box = {1: K.Tool3(1, 3.0, 2, "flat")}, (-5, -5, -4, 5, 5, 0)
    c = Z.Control(ok, "linuxcnc")
    H, why = Z.replay(c.moves, t, box)
    assert not c.hz and not c.alarm and not why and abs((0 - H).sum() * Z.GPX ** 2 - 30.0) < 1.5
    _, why = Z.replay(Z.Control(ok.replace("G1 X9 F300", "X9"), "linuxcnc").moves, t, box)
    assert math.isclose(why["rapid in material"], 1.0, abs_tol=1e-6)
    assert Z.Control(ok.replace("G90 ", ""), "linuxcnc").hz and Z.Control(ok.replace("Z-1", "Z-1,5"), "linuxcnc").alarm
