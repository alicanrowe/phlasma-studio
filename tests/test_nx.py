"""NX hand-off tests: AP242 assembly out, STEP in, and the checker catches planted mistakes. Run: python3 tests/test_nx.py"""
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


if __name__ == "__main__":
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith("t_"):
            v()
            n += 1
            print("ok", k)
    print(f"{n}/{n}")
