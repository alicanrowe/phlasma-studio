"""How to make a finished part: the right way is chosen, files are only handed over when they pass, and a refusal names the spot in the part's own coordinates"""
import json
import os
import subprocess
import sys
import time

import numpy as np
import pytest

pytest.importorskip("build123d")
from build123d import Axis, Box, BuildPart, BuildSketch, Cylinder, Hole, Locations, Mode, Plane, Rectangle, export_step, extrude, fillet  # noqa: E402

from phlasma.cad import howto as H  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

QUIET = lambda *a, **k: None  # noqa: E731
FEW = [{"kind": "flat", "d": 6.0, "flute_len": 20.0, "flutes": 3, "vc_m_min": 200.0, "fz_mm": 0.04, "name": "flat 6", "max_rpm": 24000.0},
       {"kind": "flat", "d": 3.0, "flute_len": 12.0, "flutes": 2, "vc_m_min": 200.0, "fz_mm": 0.02, "name": "flat 3", "max_rpm": 24000.0}]


def step(tmp_path, part, name="p"):
    f = str(tmp_path / f"{name}.step")
    export_step(part, f)
    return f


def ask(tmp_path, part, material, **job):
    out = str(tmp_path / "out")
    r = H.howto({"step": step(tmp_path, part), "material": material, **job}, out, QUIET)
    with open(os.path.join(out, "howto.json")) as f:
        d = json.load(f)
    assert d["label"] == H.LABEL and "nothing has been cut" in d["label"]
    assert all(os.path.getsize(os.path.join(out, f["path"])) for f in d["files"])
    assert r["checks"]["a_way_to_make_it"]["pass"] == (d["result"] != "refused") == bool(d["files"])
    return d


def plate(t=6.0, hole=8.0, L=80, W=50):
    with BuildPart() as b:
        Box(L, W, t)
        with Locations((-25, 0), (25, 0)):
            Hole(hole / 2)
    return b.part


def test_steel_plate_goes_to_the_laser_and_says_who_stocks_it(tmp_path):
    from phlasma.cad.buildable import dxf_outline
    d = ask(tmp_path, plate(), "A36")
    assert d["result"] == "laser" and "RapidDirect" in d["machine"]["source"] and d["stock_checked"]          # SendCutSend has no 6 mm
    assert dxf_outline(str(tmp_path / "out" / "cut.dxf")).area == pytest.approx(80 * 50 - 2 * np.pi * 16, rel=1e-3)
    assert ask(tmp_path, plate(6.35), "A36")["stock_checked"]


def test_plywood_goes_to_the_p3_and_thick_plywood_does_not(tmp_path):
    d = ask(tmp_path, plate(), "birch_ply")
    assert d["result"] == "laser" and d["files"][0]["name"].endswith(".svg") and any("0.2 mm wide" in a for a in d["assumes"])
    from build123d import import_step
    r = H.by_laser({"material": "birch_ply", "step": step(tmp_path, plate(24.0), "thick"), "threads": [], "fits": []}, str(tmp_path / "out"), import_step(str(tmp_path / "thick.step")))
    assert not r["ok"] and "20 mm the maker claims" in r["why"][0]


def test_small_holes_in_a_plate_are_drilled_after_the_laser(tmp_path):
    """narrower than the sheet is thick: a cross in the cutting file, and a step. Milling is the second choice"""
    import ezdxf
    from phlasma.cad.buildable import read_cut_dxf
    d = ask(tmp_path, plate(6.35, 3.0), "A36", process="laser")
    assert d["result"] == "laser" and d["headline"].endswith("then drill 2 holes of 3 mm.") and d["also"] == "cnc3"
    f = str(tmp_path / "out" / "cut.dxf")
    cut = read_cut_dxf(f)
    assert not cut["problems"] and cut["parts"][0].area == pytest.approx(80 * 50, rel=1e-6)
    marks = [e for e in ezdxf.readfile(f).modelspace() if e.dxf.layer == "CENTRE"]
    assert sorted({round((e.dxf.start.x + e.dxf.end.x) / 2, 3) for e in marks}) == [-25, 25] and len(marks) == 4
    assert any("only crosses" in x for x in d["steps"]) and any(x.startswith("Drill 2 holes 3 mm across, right through, at the crosses") for x in d["steps"])


def bracket(t=36.0):
    """an L sawn from a board `t` thick, with two screw holes that run in from its back"""
    with BuildPart() as b:
        with BuildSketch(Plane.XZ):
            with Locations((75, 90)):
                Rectangle(150, 20)
            with Locations((15, 50)):
                Rectangle(30, 100)
        extrude(amount=t / 2, both=True)
        for z in (20, 60):
            with Locations(Plane((15, 0, z), z_dir=(1, 0, 0)).location):
                Cylinder(2.5, 40, mode=Mode.SUBTRACT)
    return b.part


@pytest.mark.parametrize("material", ["walnut", "birch_ply"])
def test_wood_in_one_thickness_is_sawn_and_drilled(tmp_path, material):
    import ezdxf
    from phlasma.cad.buildable import read_cut_dxf
    d = ask(tmp_path, bracket(), material)
    assert d["result"] == "saw" and "milled" not in json.dumps(d["headline"]) and not d["suggest"]
    assert any(x.startswith("Saw it out") for x in d["steps"]) and any(x.startswith("Drill 2 holes 5 mm across, right through") for x in d["steps"])
    if material == "birch_ply":
        assert "18 mm thick, 2 pieces to glue together" in d["start"]["spec"] and d["steps"][0].startswith("Glue 2 pieces of 18 mm plywood")
    f = str(tmp_path / "out" / "pattern.dxf")
    cut = read_cut_dxf(f)
    assert not cut["problems"] and cut["parts"][0].area == pytest.approx(150 * 20 + 30 * 80, rel=1e-6)
    lines = [e for e in ezdxf.readfile(f).modelspace() if e.dxf.layer == "CENTRE"]
    assert len(lines) == 2 and all(abs(e.dxf.start.y - e.dxf.end.y) < 1e-6 for e in lines)


def test_wood_that_nothing_makes_is_not_sent_to_a_metal_printer():
    a = H.suggest({"material": "white_oak"}, {"spots": [{"kind": "deep narrow place"}]})
    assert "metal" not in " ".join(a) and "plastic" not in " ".join(a)


def test_a_round_part_is_turned(tmp_path):
    with BuildPart() as b:
        Cylinder(15, 40)
        Hole(5)
    d = ask(tmp_path, b.part, "6061_T6")
    assert d["result"] == "turn" and "30 mm across" in d["start"]["spec"] and (d.get("steps") or any(f["label"].startswith("Lathe program") for f in d["files"]))


def test_a_closed_void_is_never_a_hole_to_drill():
    from phlasma.cad import blank, howto_setups as HS
    from phlasma.cad.drawing import holes
    from phlasma.cad.sheet import _stacks
    with BuildPart() as b:
        Box(30, 30, 40)
        with Locations((5, 0, 0)):
            Cylinder(2, 36, mode=Mode.SUBTRACT)
    hs = _stacks([h for h in holes(b.part) if h["kind"] == "hole"], b.part)
    assert hs and not HS.plug(b.part, hs)[1] and blank.of(b.part) is None


def test_a_filled_hole_gives_back_exactly_its_own_metal():
    from phlasma.cad import howto_setups as HS
    from phlasma.cad.drawing import holes
    from phlasma.cad.sheet import _stacks
    p = bracket()
    got, done = HS.plug(p, _stacks([h for h in holes(p) if h["kind"] == "hole"], p))
    assert len(done) == 2 and got.volume == pytest.approx((150 * 20 + 30 * 80) * 36, rel=1e-6) and HS.drill_lines(done) == ["Drill 2 holes 5 mm across, right through. The program leaves them out."]


def angle(hole_at, r=3.0, t=3.0):
    """two flanges of 40 mm, `hole_at` from the outer corner along the lower one"""
    with BuildPart() as b:
        with BuildSketch(Plane.XZ):
            with Locations((20, t / 2)):
                Rectangle(40, t)
            with Locations((t / 2, 20)):
                Rectangle(t, 40)
        extrude(amount=30)
        e = b.edges().filter_by(Axis.Y)
        at = lambda x, z: [q for q in e if abs(q.center().X - x) < 1e-6 and abs(q.center().Z - z) < 1e-6]  # noqa: E731
        fillet(at(t, t), r)
        fillet(at(0, 0) or [q for q in b.edges().filter_by(Axis.Y) if abs(q.center().X) < 1e-6 and abs(q.center().Z) < 1e-6], r + t)
        with Locations((hole_at, -15, 0)):
            Cylinder(2.5, 20, mode=Mode.SUBTRACT)
    return b.part


def test_a_bent_part_is_unfolded_and_a_hole_in_the_bend_is_refused(tmp_path):
    d = ask(tmp_path, angle(28), "304_annealed", process="sheet")
    assert d["result"] == "bend" and "1 bend" in d["why"][1] and "90 degrees" in d["why"][1] and any("K-factor" in a for a in d["assumes"])
    d = ask(tmp_path, angle(11), "304_annealed", process="sheet")
    assert d["result"] == "refused" and d["because"] == "shape" and "from the start of bend 1" in d["why"][0] and not d["files"]


def test_a_tight_bend_in_6061_is_refused(tmp_path):
    d = ask(tmp_path, angle(28), "6061_T6", process="sheet")
    assert d["result"] == "refused" and "inside radius" in d["why"][0]


def test_a_small_part_is_milled_and_the_program_is_there(tmp_path):
    with BuildPart() as b:
        Box(24, 18, 6)
        with Locations((0, 0, 3)):
            Cylinder(5, 4, mode=Mode.SUBTRACT)
    d = ask(tmp_path, b.part, "6061_T6", process="cnc", crib=FEW)
    assert d["result"] == "cnc3" and d["machine"]["source"] == "assumed" and {t["source"] for t in d["tools"]} == {"given"}
    from phlasma.cad import deliver
    top = d["setups"][0]
    assert top["name"] == "Top side" and [f["name"] for f in d["files"]][0] == "top-side.nc" and top["cutters"] and top["hold"] and "stock" in top["zero"]
    size = sorted(b - a for a, b in zip(top["block"][:3], top["block"][3:]))
    assert deliver.stock(b.part, "6061_T6")["say"] == "at least 27 x 21 x 9 mm" and size == pytest.approx([9, 21, 27], abs=0.01)          # the stock of the shopping list
    assert [f for f in d["files"] if f["group"] == "cut"] and any("Nothing holds the part" in a for a in d["assumes"])
    assert d["block"]["size_mm"][0] >= 24 and d["block"]["size_mm"][2] >= 6 and d["block"]["text"] == d["assumes"][0] and "chips" not in d["assumes"][0]


def test_a_refusal_names_the_spot_in_the_coordinates_of_the_step(tmp_path):
    """the planner turns a slanted part square first, so its own coordinates are not the part's"""
    with BuildPart() as b:
        Box(30, 30, 40)
        with Locations((5, 0, 0)):
            Cylinder(0.6, 36, mode=Mode.SUBTRACT)                   # closed in on all sides
    turned = b.part.rotate(Axis.X, 30).rotate(Axis.Z, 20).moved(__import__("build123d").Location((100, -40, 7)))
    d = ask(tmp_path, turned, "6061_T6", process="cnc")
    assert d["result"] == "refused" and d["because"] == "unreachable" and d["spots"] and any("PETG" in s for s in d["suggest"])
    from scipy.spatial.transform import Rotation
    R = Rotation.from_euler("xz", [30, 20], degrees=True).as_matrix()
    assert not any(" x " in s["text"] and ", y " in s["text"] for s in d["spots"])          # the window shows the place; its numbers say nothing to a reader
    for s in d["spots"]:
        q = R.T @ (np.array(s["at"]) - [100, -40, 7])
        assert abs(np.hypot(q[0] - 5, q[1]) - 0.6) < 0.1 or abs(abs(q[2]) - 18) < 0.1, q


def test_time_runs_out(tmp_path):
    d = ask(tmp_path, angle(28), "6061_T6", process="cnc", minutes=0.02)
    assert d["because"] == "time" and not d["files"]


def test_what_is_left_to_do_by_hand():
    p = {"threads": [{"thread": "M5", "d": 4.2, "count": 2, "depth": 12}], "fits": [{"d": 10, "fit": "H7"}]}
    a = H.after(p, "cnc3")
    assert a[0].startswith("Tap 2 holes M5, 12 mm deep") and "4.2 mm" in a[0] and "H7" in a[1] and "not proved" in a[1]


@pytest.mark.parametrize("material, d, rpm, feed_per_tooth", [("A36", 6.0, 250 * 304.8 / (np.pi * 6), 0.05), ("304_annealed", 6.0, 200 * 304.8 / (np.pi * 6), 0.025), ("white_oak", 6.0, 18000, 0.22), ("6061_T6", 6.0, 600 * 304.8 / (np.pi * 6), 0.05)])
def test_speeds_follow_the_charts(material, d, rpm, feed_per_tooth):
    from phlasma.cad.cam3d_auto import _tool
    crib, *_ = H.crib_for(material)
    t = next(t for t in crib if t["name"] == f"flat {d:g}")
    assert _tool(t).rpm == pytest.approx(rpm, rel=1e-3) and t["fz_mm"] == pytest.approx(feed_per_tooth, rel=1e-3)


def test_an_inch_job_names_inch_cutters():
    crib, *_ = H.crib_for("6061_T6", inch=True)
    from phlasma.app import howto, units
    names = [howto._cutter(H.tool_name(t["name"]), units.Units(common={"mm": "in"})) for t in crib]
    assert "1/4 in flat end mill" in names and "1/8 in ball end mill, long flutes" in names and "17/64 in drill" in names and not any("mm" in n for n in names if "mill," in n)


def test_every_material_has_speeds_or_is_printed_or_says_so():
    from phlasma.request.matdb import MATERIALS
    none = {k for k, v in MATERIALS.items() if v["family"] != "printed" and H.crib_for(k) is None}
    from phlasma.request.matdb import COMMON
    assert none & set(COMMON) == {"cfrp_plate"}
    assert not none & set(H.GROUP)


def test_for_make_never_raises_and_reads_the_record_it_is_given(tmp_path):
    f = step(tmp_path, plate())
    doc = {"status": "verified", "files": {"step": f}, "spec": {"material": "A36"}, "process": "cnc", "threads": [], "assumed": [{"key": "process", "value": "cnc"}]}
    assert H.for_make(str(tmp_path), doc)["result"] == "laser"
    assert H.for_make(str(tmp_path), {"status": "failed"})["because"] == "fault"
    with pytest.raises(BadJob):
        H.howto({"run": str(tmp_path)}, str(tmp_path / "o"), QUIET)


@pytest.mark.skipif(sys.platform == "win32", reason="a parent's end cannot be seen this way there")
def test_ending_it_leaves_no_planner_running_and_no_answer(tmp_path):
    f, out = step(tmp_path, angle(28)), str(tmp_path / "o")
    code = f"from phlasma.cad.howto import howto\nhowto({{'step': {f!r}, 'material': '6061_T6', 'process': 'cnc'}}, {out!r}, lambda *a, **k: None)"
    q = subprocess.Popen([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": os.getcwd()})
    job = os.path.join(out, "mill", "auto_job.json")
    for _ in range(300):
        if os.path.exists(job):
            break
        time.sleep(0.1)
    time.sleep(1.0)
    q.kill()
    q.wait()
    for _ in range(60):
        left = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
        if job not in left:
            break
        time.sleep(0.1)
    assert job not in left and not os.path.exists(os.path.join(out, "howto.json"))


def test_the_examples_give_one_of_each_answer(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("howto_examples", os.path.join(os.path.dirname(__file__), "..", "tools", "howto_examples.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for name, d in m.make(str(tmp_path)).items():
        with open(os.path.join(d, "howto", "howto.json")) as f:
            r = json.load(f)
        assert r["result"] == name, r["why"]
        assert r["machine"]["source"] if name != "refused" else r["spots"]
        assert all(len(x) < 170 for x in [r["headline"], *r["why"], *r["assumes"], *r["suggest"], *(s["text"] for s in r["spots"])])


def test_a_sheet_the_vendor_does_not_list_names_the_next_one_it_does():
    assert H.thicker("6061_T6", 4.0) == 4.75 and H.thicker("A36", 12.0) == 12.7 and H.thicker("A36", 13.0) is None and H.thicker("7075_T6", 4.0) is None


def test_thick_plate_is_not_sent_to_a_laser(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "by_mill", lambda *a, **k: {"ok": False, "because": "planner", "why": ["not tried"]})
    d = ask(tmp_path, Box(60, 40, 30), "A36")
    assert "12.7 mm" in next(t for t in d["tried"] if t["way"] == "laser")["why"][0]


@pytest.mark.parametrize("gap", [39.7, 7.0])
def test_a_u_with_equal_legs_unfolds(tmp_path, gap):
    t, h, w = 3.0, 60.0, 40.0
    with BuildPart() as b:
        Box(gap + 2 * t, w, h)
        with Locations((0, 0, t)):
            Box(gap, w, h, mode=Mode.SUBTRACT)
        lo = b.edges().filter_by(Axis.Y).filter_by(lambda e: e.center().Z < -h / 2 + t + 1e-3)
        fillet(lo.filter_by(lambda e: e.center().Z > -h / 2 + 1e-3), t)
        fillet(b.edges().filter_by(Axis.Y).filter_by(lambda e: abs(e.center().Z + h / 2) < 1e-3), 2 * t)
    d = ask(tmp_path, b.part, "A36", process="sheet")
    assert d["result"] == "bend" and "2 bends" in d["why"][1], d["why"]


def test_a_round_part_is_told_from_one_with_a_hole_beside_the_middle():
    from build123d import Cone
    with BuildPart() as b:
        Cylinder(20, 10)
        with Locations((0, 0, 10)):
            Cone(20, 8, 10)
        Cylinder(4, 40, mode=Mode.SUBTRACT)
    assert H.turned(b.part) and "lathe" in H.suggest({"material": "A36"}, {}, b.part)[0]
    with BuildPart() as c:
        Cylinder(20, 10)
        with Locations((9, 0, 0)):
            Cylinder(3, 40, mode=Mode.SUBTRACT)
    assert not H.turned(c.part) and not H.turned(Box(5, 5, 5))


def test_a_failed_program_names_the_metal_it_leaves(tmp_path, monkeypatch):
    """not a proof, so it is said apart; the place is given on the part, not in the planner's own frame"""
    with BuildPart() as b:
        Box(20, 20, 30)
    part = b.part.moved(__import__("build123d").Location((50, 60, 70)))           # its middle sits at 50, 60, 70
    real = H._run_auto

    def fails(job, out, minutes, log):
        r, e = real(job, out, minutes, log)
        rep = json.load(open(r["outputs"]["auto_report"]))
        rep["left_by_the_planner"] = [[0.0, 0.0, 0.0]]
        json.dump(rep, open(r["outputs"]["auto_report"], "w"))
        r["checks"] = {**r["checks"], "leftover": False}
        return r, e
    monkeypatch.setattr(H, "_run_auto", fails)
    d = ask(tmp_path, part, "6061_T6", process="cnc")
    assert d["because"] == "planner" and d["files"] == [] and d["spots"][0]["kind"] == "place left uncut"
    x, y, z = d["spots"][0]["at"]
    assert 40 <= x <= 60 and 50 <= y <= 70 and 55 <= z <= 85, d["spots"]
    assert d["spots"][0]["text"].startswith("The simulated cut leaves metal at x ")
