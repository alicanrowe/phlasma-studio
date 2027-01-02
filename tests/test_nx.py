"""NX hand-off tests: AP242 assembly out, STEP in, and the checker catches planted mistakes. Run: python3 tests/test_nx.py"""
import pytest
import json, os, re, sys, tempfile
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from build123d import Box, Cylinder
from phlasma.cad import nx
from phlasma.cad.mech import Mech, T


def machine():
    m = Mech("nx-test")
    m.add("base", shape=Box(40, 40, 6), material="aluminium")
    m.add("arm", shape=Box(30, 6, 4), material="steel")
    m.add("arm2", shape=Box(30, 6, 4), material="steel")
    m.add("pin", shape=Cylinder(2, 12), material="steel", look=("metal", (0.9, 0.3, 0.03)))
    m.revolute("hinge", "base", "arm", origin=T(0, 0, 8), limits=(-90.0, 90.0))
    m.fixed("f2", "base", "arm2", origin=T(0, 10, 8))
    m.fixed("fp", "base", "pin", origin=T(15, 15, 0, 0, 20, 30))
    return m


def export(m, d):
    parts, joints, extra = nx.from_mech(m)
    f = os.path.join(d, "t.step")
    return f, parts, nx.write_assembly(parts, f, m.name, joints, extra)


def t_ap242_assembly_roundtrip():
    d = tempfile.mkdtemp()
    f, parts, rep = export(machine(), d)
    s = nx.part21_summary(f)
    assert s["is_ap242"] and s["units"] == ["mm"] and not s["dangling_refs"] and s["instances"] == 4, s
    chk = nx.check_step(f, parts)
    assert chk["pass"], chk
    a = nx.read_assembly(f)
    assert sorted(p["name"] for p in a["parts"]) == ["arm", "arm2", "base", "pin"]
    pin = [p for p in a["parts"] if p["name"] == "pin"][0]
    assert pin["color"] and abs(pin["color"][0] - 0.9) < 1e-3 and pin["material"] == "steel"
    assert np.allclose(pin["M"][:3, 3], (15, 15, 0), atol=1e-6)
    side = json.load(open(os.path.splitext(f)[0] + ".nx.json"))
    assert [j["name"] for j in side["joints"]] == ["hinge", "f2", "fp"] and side["joints"][0]["limits"] == [-90.0, 90.0]


def t_import_reads_foreign_step():
    """a plain single-solid STEP (what a one-part NX export looks like) reads with its units in mm"""
    from build123d import export_step
    d = tempfile.mkdtemp()
    f = os.path.join(d, "one.step")
    export_step(Box(10, 20, 30), f)
    a = nx.read_assembly(f)
    assert len(a["parts"]) >= 1
    assert abs(nx._shape_props(a["parts"][0]["shape"])["volume_mm3"] - 6000) < 1e-3


def t_planted_inch_file_is_flagged():
    d = tempfile.mkdtemp()
    f, parts, _ = export(machine(), d)
    t = open(f, encoding="latin-1").read().replace(".MILLI.,.METRE.", "$,.METRE.")
    g = os.path.join(d, "m.step")
    open(g, "w", encoding="latin-1").write(t)
    assert not nx.check_step(g)["units"]["pass"]


def t_planted_dangling_reference_and_old_schema():
    d = tempfile.mkdtemp()
    f, parts, _ = export(machine(), d)
    t = open(f, encoding="latin-1").read()
    g = os.path.join(d, "bad.step")
    open(g, "w", encoding="latin-1").write(t.replace("#31 =", "#9999999 =", 1))
    assert nx.part21_summary(g)["dangling_refs"] and not nx.check_step(g)["part21"]["pass"]
    h = os.path.join(d, "old.step")
    open(h, "w", encoding="latin-1").write(re.sub(r"FILE_SCHEMA\(\(.*?\)\);", "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", t, flags=re.S))
    assert not nx.check_step(h)["schema"]["pass"]


def t_planted_duplicate_names_are_made_unique_and_bad_chars_cleaned():
    m = Mech("dup")
    m.add("a/b", shape=Box(5, 5, 5), material="steel")
    m.add("a_b", shape=Box(6, 5, 5), material="steel")
    d = tempfile.mkdtemp()
    f, parts, _ = export(m, d)
    names = sorted(p["name"] for p in nx.read_assembly(f)["parts"])
    assert names == ["a_b", "a_b_2"], names


def t_planted_missing_part_is_caught_by_roundtrip():
    d = tempfile.mkdtemp()
    f, parts, _ = export(machine(), d)
    chk = nx.check_step(f, parts + [{**parts[0], "name": "ghost"}])
    assert not chk["roundtrip"]["pass"] and "ghost" in chk["roundtrip"]["missing_in_file"]


def t_duct_housing_is_one_valid_solid_with_sane_volume():
    """regression: the duct profile used to cross itself (invalid solid, volume a sixth of the real one)"""
    from phlasma.cad import surface as S
    from OCP.BRepCheck import BRepCheck_Analyzer
    for fc in (None, -16.5):
        h, _ = S.duct(r_in=105.0, length=130.0, lip=15.0, wall=3.0, hub_r=30.0, hub_len=80.0, vanes=5, fan_clear=fc)
        assert BRepCheck_Analyzer(h.wrapped).IsValid() and len(h.solids()) == 1 and h.volume > 5e5, (fc, h.volume)


def t_empty_joint_list_fails_and_floating_part_fails():
    m = Mech("loose")
    m.add("a", shape=Box(10, 10, 10), material="steel")
    m.add("b", shape=Box(10, 10, 10), material="steel")
    c = m.check_constraints()
    assert not c["pass"] and "no joints" in c["why"], c
    d = tempfile.mkdtemp()
    f, parts, rep = export(m, d)
    chk = nx.check_step(f, parts, [], [])
    assert not chk["constraints"]["pass"] and not chk["pass"]
    m.fixed("ab", "a", "b")
    assert m.check_constraints()["pass"]
    m.add("c", shape=Box(5, 5, 5), material="steel")                    # joined to nothing: floats
    c = m.check_constraints()
    assert not c["pass"] and "float" in c["why"], c


def t_step_without_sidecar_is_unconstrained_and_connectors_are_written():
    d = tempfile.mkdtemp()
    f, parts, rep = export(machine(), d)
    assert nx.check_step(f, parts)["constraints"]["pass"]               # sidecar sits next to the STEP
    cs = rep["connectors"]
    assert [c["name"] for c in cs] == ["hinge", "f2", "fp"] and cs[0]["motion"].startswith("rotate") and cs[0]["limits"] == [-90.0, 90.0]
    os.remove(os.path.splitext(f)[0] + ".nx.json")
    assert not nx.check_step(f)["constraints"]["pass"]


def t_drawing_sheet_dimensions_holes_and_tbd_tolerances():
    from build123d import Align, Pos
    from phlasma.cad import drawing as D
    import ezdxf
    b = Box(60, 30, 12) - Pos(15, 0, 0) * Cylinder(4, 12) - Pos(-15, 0, 0) * Cylinder(3, 12)
    d = tempfile.mkdtemp()
    r = D.sheet(b, "T", os.path.join(d, "t.svg"), os.path.join(d, "t.dxf"))
    assert r["size_mm"] == [60.0, 30.0, 12.0]
    assert sorted((h["kind"], h["d"], h["len"]) for h in r["holes"]) == [("hole", 6.0, 12.0), ("hole", 8.0, 12.0)], r["holes"]
    svg = open(os.path.join(d, "t.svg")).read()
    for want in ("60.00 +-0.30 (TBD)", "30.00 +-0.20 (TBD)", "12.00 +-0.20 (TBD)", "ISO 2768-m", "NEEDS ENGINEER REVIEW", "FRONT", "TOP", "RIGHT", "ISO", "stroke-dasharray"):
        assert want in svg, want
    doc = ezdxf.readfile(os.path.join(d, "t.dxf"))
    assert {"VISIBLE", "HIDDEN"} <= {l.dxf.name for l in doc.layers}
    assert len(doc.modelspace().query("LWPOLYLINE")) > 10


def t_drawing_verb_on_a_step_assembly():
    from phlasma.core.jobs import run_verb
    from phlasma.cad import VERBS
    d = tempfile.mkdtemp()
    f, parts, _ = export(machine(), d)
    o = tempfile.mkdtemp()
    r = run_verb("cad", "drawing", VERBS["drawing"], {"step": f}, o, echo=False)
    assert r["status"] == "ok", r
    idx = json.load(open(os.path.join(o, "drawings.json")))
    assert [s["name"] for s in idx["sheets"]] == ["assembly", "base", "arm", "arm2", "pin"] and "ENGINEER REVIEW" in idx["note"]


def t_sheetmetal_folded_matches_flat_and_checks_catch_mistakes():
    import math
    from phlasma.cad import sheetmetal as SM
    spec = {"name": "z", "t": 2.0, "w": 30.0, "k": 0.4, "segments": [30, 30, 30],
            "bends": [{"angle": 90, "r": 2.0}, {"angle": 90, "r": 2.0, "dir": "down"}], "cutouts": [{"seg": 0, "x": 15, "y": 15, "d": 5}]}
    f = SM.folded(spec)
    bb = f.bounding_box()
    assert len(f.solids()) == 1 and abs(bb.max.X - 66) < 1e-6 and abs(bb.max.Z - 38) < 1e-6, (bb.max.X, bb.max.Z)
    exp = 90 * 30 * 2 - math.pi * 2.5 ** 2 * 2 + sum(30 * (math.pi / 2) / 2 * ((2 + 2) ** 2 - 2 ** 2) for _ in range(2))
    assert abs(f.volume - exp) < 0.5, (f.volume, exp)                       # solid, bends and hole all agree with the maths
    d = tempfile.mkdtemp()
    rep = SM.flat_pattern(spec, os.path.join(d, "z.dxf"), os.path.join(d, "z.svg"))
    assert abs(rep["flat_length_mm"] - (90 + 2 * (2 + 0.8) * math.pi / 2)) < 1e-3
    import ezdxf
    doc = ezdxf.readfile(os.path.join(d, "z.dxf"))
    assert {"CUT_OUTER", "CUT_INNER", "BEND"} <= {l.dxf.name for l in doc.layers}
    assert len(doc.modelspace().query('LINE[layer=="BEND"]')) == 2 and len(doc.modelspace().query("CIRCLE")) == 1
    assert all(v["pass"] for v in SM.checks(spec).values())
    bad = {**spec, "segments": [30, 5, 30], "cutouts": [{"seg": 0, "x": 28, "y": 15, "d": 5}], "bends": [{"angle": 90, "r": 0.5}, {"angle": 90, "r": 2.0}]}
    ck = SM.checks(bad)
    assert not ck["min_flange"]["pass"] and not ck["bend_radius"]["pass"] and not ck["hole_distances"]["pass"]


def t_sheetmetal_verb():
    from phlasma.core.jobs import run_verb
    from phlasma.cad import VERBS
    job = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "cad", "sheetmetal_bracket.job.json")))
    o = tempfile.mkdtemp()
    r = run_verb("cad", "sheetmetal", VERBS["sheetmetal"], job, o, echo=False)
    assert r["status"] == "ok", r.get("checks")
    assert os.path.exists(os.path.join(o, "bracket_L_flat.dxf")) and os.path.exists(os.path.join(o, "bracket_L.step"))



def t_sheetmetal_unfold_roundtrip_and_hems():
    """fold a described part, unfold the STEP, and get the described flat length back; reliefs and hems build valid solids"""
    from build123d import export_step
    from phlasma.cad import sheetmetal as SM, unfold as UF
    cases = [
        {"name": "z", "t": 2, "w": 30, "k": 0.4, "segments": [30, 20, 30], "bends": [{"angle": 90, "r": 3}, {"angle": 90, "r": 3, "dir": "down"}]},
        {"name": "u", "t": 1.5, "w": 25, "k": 0.4, "segments": [20, 50, 20], "bends": [{"angle": 90, "r": 2}, {"angle": 90, "r": 2}],
         "cutouts": [{"seg": 1, "x": 25, "y": 12.5, "d": 6}]},
        {"name": "open_hem", "t": 1.5, "w": 40, "k": 0.4, "segments": [50, 30, 12], "widths": [40, 24, 24], "bends": [{"angle": 90, "r": 1.5}, {"hem": "open", "gap": 3}]},
    ]
    for sp in cases:
        sol = SM.folded(sp)
        assert sol.is_valid
        _, L = SM.layout(sp)
        res = UF.unfold(sol, k=sp["k"])
        assert res["ok"], res["reason"]
        minx, miny, maxx, maxy = res["bounds"]
        assert abs(max(maxx - minx, maxy - miny) - L) < 0.1, (sp["name"], res["bounds"], L)
        assert len(res["bends"]) == len(sp["bends"])
    assert [h["d"] for h in UF.unfold(SM.folded(cases[1]))["holes"]] == [6.0]
    # a closed hem builds and is flagged as not unfoldable rather than guessed
    hem = {"name": "closed", "t": 1.5, "w": 30, "segments": [40, 20, 10], "bends": [{"angle": 90, "r": 1.5}, {"hem": "closed"}]}
    assert SM.folded(hem).is_valid
    assert not UF.unfold(SM.folded(hem))["ok"]
    # relief too short is caught
    bad = dict(cases[2], relief=0.5)
    assert not SM.checks(bad)["bend_reliefs"]["pass"] and SM.checks(cases[2])["bend_reliefs"]["pass"]


def t_sheetmetal_verb_unfolds_a_step():
    from build123d import export_step
    from phlasma.cad import sheetmetal as SM
    from phlasma.cad.verbs import VERBS
    sp = {"name": "brk", "t": 2, "w": 40, "k": 0.4, "segments": [60, 40], "bends": [{"angle": 90, "r": 2}], "cutouts": [{"seg": 0, "x": 20, "y": 20, "d": 5}]}
    with tempfile.TemporaryDirectory() as d:
        step = os.path.join(d, "brk.step")
        export_step(SM.folded(sp), step)
        out = VERBS["sheetmetal"]({"step": step, "k": 0.4}, d, lambda *a, **k: None)
        assert out["checks"]["unfold"]["pass"] and out["metrics"]["bends"] == 1 and out["metrics"]["holes"] == 1
        assert os.path.exists(out["outputs"]["flat_dxf"]) and "ENGINEER" in open(out["outputs"]["flat_svg"]).read()


def t_pmi_diameters_roundtrip_with_tbd_tolerance():
    """AP242 semantic size dimensions are written for holes, read back, and every one says its tolerance is TBD"""
    from build123d import Pos
    sh = Box(40, 30, 10) - Pos(10, 0, 0) * Cylinder(4, 20) - Pos(-10, 0, 0) * Cylinder(2.5, 20)
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "a.step")
        rep = nx.write_assembly([{"name": "plate", "shape": sh, "M": np.eye(4), "material": "6061"}], f, "asm")
        assert sorted(p["value_mm"] for p in rep["parts"][0]["pmi"]) == [5.0, 8.0]
        txt = open(f).read()
        assert "DIMENSIONAL_SIZE" in txt and "TBD" in txt
        back = nx.read_assembly(f)["pmi"]
        assert sorted(x["value_mm"] for x in back) == [5.0, 8.0] and all("TBD" in x["descriptions"][0] for x in back)
        ck = nx.check_step(f)
        assert ck["pmi"]["pass"] and ck["units"]["pass"] and ck["pmi"]["read"] == 2
        assert ck["pmi"]["not_in_geometry"] == [] and ck["pmi"]["tolerance_not_default"] == []
        assert nx.iso2768_m(8.0) == 0.2 and nx.iso2768_m(5.0) == 0.1 and nx.iso2768_m(150) == 0.5 and nx.iso2768_m(5000) is None
        assert {(x["value_mm"], x["upper_tol_mm"], x["lower_tol_mm"]) for x in back} == {(8.0, 0.2, 0.2), (5.0, 0.1, 0.1)}
        assert "needs_engineer" in json.load(open(os.path.join(d, "a.nx.json")))
        bent = os.path.join(d, "stale.step")       # planted: a dimension that no longer matches the geometry
        t8 = re.sub(r"(MEASURE_REPRESENTATION_ITEM\([^;]*?LENGTH_MEASURE\()8\.?0*(\))", r"\g<1>9.\2", txt, count=1, flags=re.S)
        assert t8 != txt
        open(bent, "w").write(t8)
        assert not nx.check_step(bent)["pmi"]["pass"] and nx.check_step(bent)["pmi"]["not_in_geometry"] == [9.0]
        off = nx.write_assembly([{"name": "plate", "shape": sh, "M": np.eye(4), "pmi": False}], os.path.join(d, "b.step"), "asm")
        assert off["parts"][0]["pmi"] == []


def t_sheetmetal_history_replays_to_the_same_part():
    from phlasma.cad import sheetmetal as SM
    sp = {"name": "tab", "t": 1.5, "w": 40, "k": 0.4, "material": "5052", "segments": [50, 30, 12], "widths": [40, 24, 24],
          "bends": [{"angle": 90, "r": 1.5}, {"hem": "open", "gap": 3}], "relief": 4.0, "cutouts": [{"seg": 0, "x": 20, "y": 20, "d": 5}, {"seg": 1, "x": 12, "y": 12, "w": 8, "h": 3}]}
    h = SM.history(sp)
    assert [f["op"] for f in h["features"]] == ["base_flange", "bend", "flange", "hem", "flange", "relief", "hole", "slot"]
    sp2 = SM.replay(h)
    a, b = SM.folded(sp), SM.folded(sp2)
    assert abs(a.volume - b.volume) < 1e-6 and abs(SM.layout(sp)[1] - SM.layout(sp2)[1]) < 1e-9


if __name__ == "__main__":
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith("t_"):
            v()
            n += 1
            print("ok", k)
    print(f"{n}/{n}")


def test_a_file_that_refers_to_what_it_does_not_hold_never_reaches_the_kernel(tmp_path):
    """the kernel read such a file most times, and now and then ended the whole process with a segmentation fault (2 Jan 2027)"""
    import re
    from build123d import Box, export_step
    from phlasma.cad import nx
    from phlasma.core.jobs import BadJob
    f = tmp_path / "q.step"
    export_step(Box(40, 30, 10), str(f))
    s = f.read_text()
    f.write_text(s.replace("PRODUCT('", "PRODUCT('screw #99999 it''s ", 1))          # a number in a name is no reference
    assert "#99999" in f.read_text() and len(nx.read_assembly(str(f))["parts"]) == 1
    f.write_text(re.sub(r"#\d+ = CARTESIAN_POINT\([^;]*;\n", "", s, count=1))
    with pytest.raises(BadJob, match="damaged: it refers to #"):
        nx.read_assembly(str(f))
