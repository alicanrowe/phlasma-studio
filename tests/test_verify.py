import json
import re
import os
import math
import pytest

from phlasma.cad import gdt as G


def test_bonus_and_virtual_condition_closed_forms():
    # hole 10.0 (MMC) to 10.2 (LMC), position zone 0.2 at MMC: bonus up to the whole size tolerance 0.2, so the zone grows to 0.4 at LMC
    assert G.bonus_tolerance("RFS", 10.0, 10.2) == 0.0
    assert G.bonus_tolerance("MMC", 10.0, 10.2) == pytest.approx(0.2)
    assert G.bonus_tolerance("MMC", 10.0, 10.2, actual=10.1) == pytest.approx(0.1)
    assert G.virtual_condition("hole", 10.0, 0.2) == pytest.approx(9.8)
    assert G.virtual_condition("pin", 10.0, 0.2) == pytest.approx(10.2)
    with pytest.raises(ValueError):
        G.bonus_tolerance("xx", 1, 2)


def test_chain_stack_worst_case_and_rss():
    spec = {"name": "t", "limit": 0.5, "links": [
        {"name": "a", "type": "size", "nominal": 20.0, "tol": 0.1, "datum": "A"},
        {"name": "b", "type": "position", "nominal": -5.0, "zone": 0.2, "modifier": "MMC", "mmc": 10.0, "lmc": 10.2, "datum": "B"},
        {"name": "c", "type": "form", "zone": 0.1, "datum": "A"}]}
    r = G.chain_stack(spec)
    assert r["worst_case"] == pytest.approx(0.1 + 0.2 + 0.05)         # position (0.2 + 0.2 bonus) / 2 = 0.2
    assert r["rss"] == pytest.approx(math.sqrt(0.1 ** 2 + 0.2 ** 2 + 0.05 ** 2))
    assert r["pass"] is True
    spec["limit"] = 0.3
    assert G.chain_stack(spec)["pass"] is False


def test_verify_manifest_runs_recorded_rows_and_seals(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.core.jobs import run_verb
    from phlasma.cad import verify as V
    man = {"name": "t", "revision": "r1", "stages": {"tolerance": [{"name": "stack", "limit": 0.5, "links": [
        {"name": "a", "type": "size", "nominal": 10.0, "tol": 0.1}]}]},
        "recorded": [{"text": "x within 2", "value": 1.0, "limit": 2.0, "op": "<=", "unit": "mm", "from": "elsewhere"},
                     {"text": "y within 2", "value": 3.0, "limit": 2.0, "op": "<=", "unit": "mm", "from": "elsewhere"}]}
    r = V.verify({**man, "_dir": str(tmp_path)}, str(tmp_path / "o"), lambda *a, **k: None)
    assert r["metrics"]["counts"]["failed"] == 1            # the recorded 3.0 > 2.0 shows as failed, not hidden
    assert r["checks"]["no_requirement_failed"]["pass"] is False
    assert r["checks"]["sealed_and_accepted"]["pass"] is True
    assert os.path.exists(r["outputs"]["sealed_record"])


def test_verify_needs_model_for_mechanism_stages(tmp_path):
    from phlasma.cad import verify as V
    from phlasma.core.jobs import BadJob
    with pytest.raises(BadJob):
        V.verify({"stages": {"clash": {}}, "_dir": str(tmp_path)}, str(tmp_path / "o"), lambda *a, **k: None)


def test_explain_reads_a_record_and_lists_weakest_margins():
    from phlasma.cad.explain import explain_record
    rec = {"design": {"name": "m", "revision": "r1"}, "status": "failed", "counts": {"verified_imported": 1, "failed": 1},
           "requirements": [
               {"id": "R1", "text": "a", "plain": "Is a ok?", "status": "verified_imported", "method": "m1",
                "result": {"value": 1.6, "limit": 1.5, "op": ">=", "unit": "x margin", "this_run": True, "from": "work/a.json (this run)", "assumes": "x"}, "safety": {"margin": 1.07}},
               {"id": "R2", "text": "b", "plain": "Is b ok?", "status": "failed", "result": {"value": 3.0, "limit": 2.0, "op": "<=", "unit": "mm", "this_run": False, "from": "tower"}, "safety": {"margin": 0.67}}],
           "limits_of_this_record": ["not a bench test"]}
    t = explain_record(rec)
    assert "Is a ok?" in t and "recorded from an earlier run, not re-run" in t and "FAILED" in t and "not a bench test" in t
    assert t.index("b: 3") < t.index("a: 1.6")     # smallest margin first


def _hinge_step(path):
    """two leaves stacked on one pin (0.1 mm radial clearance in both), a cap bolted flat to the big leaf"""
    from build123d import Box, Cylinder, Pos
    from phlasma.cad.mech import Mech
    from phlasma.cad import nx
    base = Pos(0, 0, 5) * (Box(60, 40, 10) - Cylinder(5.1, 10))
    leaf = Pos(10, 0, 15) * (Box(30, 20, 10) - Pos(-10, 0, 0) * Cylinder(5.1, 10))       # stacked on the base, hole at the origin
    pin = Pos(0, 0, 10) * Cylinder(5.0, 24)
    cap = Pos(35, 0, 5) * Box(10, 40, 10)                        # flat against the base's +x face
    m = Mech("t")
    for n_, s_ in (("base", base), ("leaf", leaf), ("pin", pin), ("cap", cap)):
        m.add(n_, shape=s_)
    m.fixed("a", "base", "pin")
    m.fixed("b", "base", "leaf")
    m.fixed("c", "base", "cap")
    nx.export_mech(m, path)


def test_step_mates_infers_a_revolute_and_a_planar_fixed(tmp_path):
    pytest.importorskip("OCP")
    from phlasma.cad import step_mates as SM
    p = str(tmp_path / "a.step")
    _hinge_step(p)
    mech, inf = SM.mech_from_step(p)
    kinds = {frozenset((m["a"], m["b"])): m["kind"] for m in inf["mates"]}
    assert kinds[frozenset(("leaf", "pin"))] == "revolute" and kinds[frozenset(("base", "pin"))] == "fixed"    # the pin is held by the big leaf, the other leaf turns on it
    assert kinds[frozenset(("base", "cap"))] == "fixed"
    assert frozenset(("base", "leaf")) not in kinds                      # the leaves touch face to face but that is a sliding contact, not a mate
    assert inf["ground"] == "base" and not inf["unmated"] and not inf["loops"]
    assert sorted(j.kind for j in mech.joints.values()) == ["continuous", "fixed", "fixed"]
    r = [m for m in inf["mates"] if m["kind"] == "revolute"][0]
    assert abs(abs(r["axis"][2]) - 1.0) < 1e-6 and abs(r["gap_mm"] - 0.1) < 1e-6


def test_step_mates_press_fit_is_fixed_and_a_floating_part_is_reported(tmp_path):
    pytest.importorskip("OCP")
    from build123d import Box, Cylinder, Pos
    from phlasma.cad.mech import Mech
    from phlasma.cad import nx, step_mates as SM
    base = Pos(0, 0, 5) * (Box(60, 40, 10) - Cylinder(5.0, 10))
    pin = Pos(0, 0, 8) * Cylinder(5.0, 20)                       # no clearance: press fit
    far = Pos(200, 0, 5) * Box(10, 10, 10)                       # touches nothing
    m = Mech("t")
    for n, s in (("base", base), ("pin", pin), ("far", far)):
        m.add(n, shape=s)
    m.fixed("a", "base", "pin")
    m.fixed("b", "base", "far")
    p = str(tmp_path / "b.step")
    nx.export_mech(m, p)
    _, inf = SM.mech_from_step(p)
    assert [x["kind"] for x in inf["mates"]] == ["fixed"] and "press fit" in inf["mates"][0]["basis"]
    assert inf["unmated"] == ["far"]


def test_thermal_and_fatigue_closed_forms():
    import math
    from phlasma.cad import lifecycle as L
    assert L.restrained_stress(200e3, 12e-6, 50) == pytest.approx(120.0)             # steel bar, 50 K, fully restrained
    assert L.growth(23.6e-6, 1000.0, 10) == pytest.approx(0.236)                       # aluminium metre bar, 10 K
    assert L.fit_change(23.6e-6, 11.7e-6, 10.0, 40) == pytest.approx(0.004760, rel=1e-3)
    assert L.steady_rise(5.0, 10.0, 0.05) == pytest.approx(10.0)
    tau, bi = L.lumped_time_constant(2700, 900, 1e-6, 10.0, 6e-4, 237)
    assert tau == pytest.approx(2700 * 900 * 1e-6 / (10 * 6e-4)) and bi < 0.1
    assert L.safety_factor("goodman", 100, 100, 200, 400) == pytest.approx(1 / (0.5 + 0.25))
    assert L.safety_factor("soderberg", 100, 100, 200, 400, sy=300) == pytest.approx(1 / (0.5 + 1 / 3))
    assert L.safety_factor("gerber", 100, 0, 200, 400) == pytest.approx(2.0)
    se, k = L.marin_endurance_limit(600.0, "machined", 10.0)
    assert k["ka"] == pytest.approx(3.04 * 600 ** -0.217) and k["kb"] == pytest.approx(1.24 * 10 ** -0.107) and se == pytest.approx(k["ka"] * k["kb"] * 300.0)
    assert L.basquin_life(1.0, 600, 250) == math.inf
    assert L.basquin_life(0.9 * 600, 600, 250) == pytest.approx(1e3, rel=1e-6)           # the line passes through (1e3, 0.9 Sut)
    assert L.basquin_life(250.0000001, 600, 250) == pytest.approx(1e6, rel=1e-3)
    assert L.miner([(1e5, 1e6), (5e5, 1e6)]) == pytest.approx(0.6)
    assert L.fatigue_notch_factor(2.5, 0.8) == pytest.approx(2.2)


def test_verify_on_an_imported_step_assembly(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import verify as V
    p = tmp_path / "h.step"
    _hinge_step(str(p))
    man = {"name": "hinge", "revision": "r1", "step": "h.step", "stages": {"clash": {"n": 5}, "thermal": [{"name": "pin fit at +40 K", "kind": "fit", "alpha_hole": 23.6e-6, "alpha_pin": 11.7e-6, "radius_mm": 5.0, "dT_k": 40, "gap_mm": 0.1, "min_gap_mm": 0.05}],
                                                                       "fatigue": [{"name": "pin", "sut_mpa": 600, "diameter_mm": 10, "finish": "machined", "required_n": 1.5, "loads": [{"name": "swing", "max_n": 200, "min_n": -200, "cycles": 1e6}]}]},
           "_dir": str(tmp_path)}
    r = V.verify(man, str(tmp_path / "o"), lambda *a, **k: None)
    assert r["checks"]["no_requirement_failed"]["pass"] and r["checks"]["sealed_and_accepted"]["pass"]
    assert os.path.exists(tmp_path / "o" / "explain.md")


def test_step_mates_threaded_engagement_and_override(tmp_path):
    pytest.importorskip("OCP")
    from build123d import Box, Cylinder, Pos
    from phlasma.cad.mech import Mech
    from phlasma.cad import nx, step_mates as SM
    base = Pos(0, 0, 5) * (Box(60, 40, 10) - Cylinder(4.7, 10))
    pin = Pos(0, 0, 8) * Cylinder(5.0, 20)                       # drawn at the thread's major diameter in a tap-size hole: 0.3 mm interference
    m = Mech("t")
    m.add("base", shape=base)
    m.add("pin", shape=pin)
    m.fixed("a", "base", "pin")
    p = str(tmp_path / "c.step")
    nx.export_mech(m, p)
    _, inf = SM.mech_from_step(p)
    assert inf["mates"][0]["kind"] == "fixed" and "threaded" in inf["mates"][0]["basis"]
    _, inf2 = SM.mech_from_step(p, overrides={"base|pin": "revolute"})
    assert inf2["mates"][0]["kind"] == "revolute" and "set by hand" in inf2["mates"][0]["basis"]


def test_optimize_patches_and_order():
    from phlasma.cad import optimize as O
    m = {"loads": [{"force": [0, 0, -100.0]}], "stages": {"drives": [{"name": "a", "motor": {"current_a": 1.5}, "lumped": [{"mass_kg": 5}]}, {"name": "b"}]}}
    O.apply_patch(m, {"path": "stages.drives[name=a].motor.current_a", "op": "set", "value": 2.0})
    O.apply_patch(m, {"path": "loads[0].force[2]", "op": "mul", "value": 0.5})
    O.apply_patch(m, {"path": "stages.drives[name=a].lumped", "op": "append", "value": {"mass_kg": 1}})
    assert m["stages"]["drives"][0]["motor"]["current_a"] == 2.0 and m["loads"][0]["force"][2] == -50.0 and len(m["stages"]["drives"][0]["lumped"]) == 2
    with pytest.raises(Exception):
        O.apply_patch(m, {"path": "stages.drives[name=zzz].x", "op": "set", "value": 1})


def test_drawing_gdt_frames_and_datums(tmp_path):
    pytest.importorskip("build123d")
    from build123d import Box, Cylinder, Pos
    from phlasma.cad import drawing as DR
    plate = Pos(0, 0, 5) * Box(80, 50, 10)
    for x, y in ((-30, -15), (30, -15), (-30, 15), (30, 15)):
        plate = plate - Pos(x, y, 5) * Cylinder(2.1, 10)
    g = {"datums": {"A": "-z", "B": "-x", "C": "-y"},
         "holes": [{"d_min": 4.0, "d_max": 4.4, "size_tol": [0.0, 0.1], "modifier": "MMC", "position": 0.2, "datums": ["A", "B", "C"]}],
         "faces": [{"face": "-z", "flatness": 0.05}]}
    r = DR.sheet(plate, "plate", str(tmp_path / "p.svg"), gdt=g)
    assert r["gdt"]["datums"] == {"A": "-z", "B": "-x", "C": "-y"}
    syms = [f["symbol"] for f in r["gdt"]["frames"]]
    assert syms == ["position", "flatness"] and r["gdt"]["frames"][0]["feature"].startswith("4 holes")
    svg = open(tmp_path / "p.svg").read()
    assert "⌀0.20 M" in svg and "4x ⌀4.20" in svg and "NOT ENGINEER-REVIEWED" in svg
    assert all(h["axis"] for h in r["holes"])


def test_infer_limits_sweeps_to_first_contact(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("manifold3d")
    from build123d import Box, Cylinder, Pos
    from phlasma.cad.mech import Mech
    from phlasma.cad import nx, step_mates as SM
    plate = Pos(0, 0, -2) * Box(120, 80, 4) - Pos(0, 0, -2) * Cylinder(5.0, 4)     # press-fit hole for the pin
    base = Pos(-26.5, 0, 5) * Box(37, 60, 10)                                     # stop block, face at x = -8, stands on the plate
    pin = Pos(0, 0, 5) * Cylinder(5.0, 14)                                        # z -2 .. 12
    flap = Pos(17.5, 0, 7) * Box(45, 20, 10) - Pos(0, 0, 7) * Cylinder(5.1, 10)   # x from -5 to 40, z 2 .. 12, hole at the origin, floats 2 mm above the plate
    m = Mech("t")
    for n_, s_ in (("plate", plate), ("base", base), ("pin", pin), ("flap", flap)):
        m.add(n_, shape=s_)
    m.fixed("a", "plate", "pin")
    m.fixed("b", "plate", "base")
    m.fixed("c", "plate", "flap")
    p = str(tmp_path / "l.step")
    nx.export_mech(m, p)
    mech, inf = SM.mech_from_step(p, ground="plate", overrides={"flap|pin": "revolute"})     # one part on the pin: a person confirms it is a hinge
    for mt in inf["mates"]:
        mech.allow(mt["a"], mt["b"], 0.0, "mated")
    assert [j.kind for j in mech.joints.values()].count("continuous") == 1
    lim = SM.infer_limits(mech, step_deg=2.0, tol_mm3=0.01)
    (name, r), = lim.items()
    # the corner (-5, 10) reaches the base face x = -8 where 5 cos t + 10 sin t = 8, t = 63.43 - 44.3 = 19.1 degrees, both ways
    assert not r["free"] and abs(r["hi"] - 19.1) < 0.5 and abs(r["lo"] + 19.1) < 0.5
    assert mech.joints[name].kind == "revolute"


def test_section_props_and_checks_closed_form():
    trimesh = pytest.importorskip("trimesh")
    pytest.importorskip("shapely")
    from phlasma.cad import lifecycle as LC
    box = trimesh.creation.box(extents=(20.0, 100.0, 40.0))              # x 20, y 100, z 40: cut by y, u = x, v = z
    sp = LC.section_props(box, "y", 0.0)
    assert sp["area_mm2"] == pytest.approx(800.0, rel=1e-6)
    assert sp["Iu_mm4"] == pytest.approx(20 * 40 ** 3 / 12, rel=1e-6)      # Iu = integral of v^2 dA
    assert sp["Iv_mm4"] == pytest.approx(40 * 20 ** 3 / 12, rel=1e-6)
    rows = LC.eval_formulas([{"name": "x", "expr": "2 * a + 1", "limit": 5, "op": ">=", "as": "xx"}, {"name": "y", "expr": "xx / 2", "limit": "a", "op": "<="}], {"a": 3.0})
    assert rows[0]["value"] == 7.0 and rows[0]["pass"] and rows[1]["value"] == 3.5 and not rows[1]["pass"]


def test_design_derived_parameters_and_clamp_end_to_end(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    pytest.importorskip("scipy")
    from phlasma.cad import clamp as CL, design as DS
    req = {"name": "c_clamp", "opening_mm": 60, "throat_mm": 40, "force_n": 1500, "hand_torque_nm": 4}
    sc = CL.pick_screw(1500, 4)
    assert sc["name"] == "M6"                                   # F = T/(K d) = 4000/(0.2 * 6) = 3333 N >= 1500; at the root, 4.773 mm, pull 186 and twist 187 MPa make 374 MPa von Mises, 1.71 under 640
    with pytest.raises(Exception):
        CL.pick_screw(9000, 2)                                  # 2 N m cannot make 9 kN on any of the four threads
    r = CL.clamp(req, str(tmp_path / "o"), lambda *a, **k: None)
    assert r["checks"]["clamp_verified"]["pass"] and r["checks"]["search_feasible"]["pass"] and r["checks"]["cut_sketch_fully_constrained"]["pass"]
    a, t = r["metrics"]["a_mm"], r["metrics"]["t_mm"]
    assert a % 0.5 == 0 and t in CL.PLATE
    # the verify row for the spine against the hand calculation: sigma = F/A + F (T + a/2) (a/2) / (t a^3 / 12), n = Sy / sigma
    sec = json.load(open(tmp_path / "o" / "verify" / "work" / "section.json"))
    spine = [s for s in sec if "spine" in s["name"]][0]
    sig = 1500 / (a * t) + 1500 * (40 + a / 2) * (a / 2) / (t * a ** 3 / 12)
    assert spine["safety_factor"] == pytest.approx(276.0 / sig, rel=0.02) and spine["safety_factor"] >= 2.0
    # a smaller arm than the search's optimum must fail the same judge: the search is not leaving margin on the table by accident
    # (the rounded inside corners govern now, held as curved beams, so the spine alone would still pass: work the corner by hand, Winkler with ri = 0.4 a)
    def corner(a_):
        ri, rn = 0.4 * a_, a_ / math.log(1.4 / 0.4)
        M, e = 1500 * (40 + a_ / 2), 0.9 * a_ - rn
        return 276.0 / (1500 / (a_ * t) + M * (rn - ri) / (a_ * t * e * ri))
    need = CL.ROOM * max(2.0, 4000 / 1.2 / 1500)          # twice the clamping force, or once the 3333 N of a hard twist (2.22 times 1500): the twist asks for more here, and 1.15 times it is left where it is free
    assert corner(a) >= need > corner(a - 0.5) and 2.0 > corner(a - 3.5)
    mech, _ = DS.build_design(json.load(open(tmp_path / "o" / "c_clamp.design.json")), {"a": a - 3.0, "t": t})
    from phlasma.cad import optimize as OP
    man = json.load(open(tmp_path / "o" / "c_clamp.verify.json"))
    low = {r["name"]: r for r in OP.evaluate({**man, "_dir": str(tmp_path / "o")}, mech, set())}
    assert low["formula inside corners hold the load"]["margin"] * 2.0 == pytest.approx(corner(a - 3.0), rel=2e-3)
    assert os.path.exists(tmp_path / "o" / "cut" / "profile.dxf") and os.path.exists(tmp_path / "o" / "frame.svg")
    # every hole that is tapped is cut at its tap drill in the STEP file (M6: 5.0, M3: 2.5, ISO 2306), and the drawing names both the drill and the thread
    from build123d import GeomType, import_step
    bores = lambda part: {round(2 * f.radius, 2) for f in import_step(r["outputs"][f"step_{part}"] if f"step_{part}" in r["outputs"] else str(tmp_path / "o" / f"{part}.step")).faces() if f.geom_type == GeomType.CYLINDER}
    assert 5.0 in bores("handle_hub") and 6.0 not in bores("handle_hub") and 5.0 in bores("frame") and 2.5 in bores("pad")
    for part in ("frame", "handle_hub"):
        text = open(tmp_path / "o" / f"{part}.svg").read()
        assert "tap it M6 x 1" in text and ("hole 5 and" in text or "hole 5 through" in text)
    # the frame chart plots whichever corner check is nearer its limit: here the hard twist, and for a clamp that is barely over-tightened the plain load
    from phlasma.app import charts
    summ = json.load(open(tmp_path / "o" / "clamp.json"))
    assert charts.clamp(req, str(tmp_path / "o"), summ)[0]["title"].startswith("How strong the inside corners are, over-tightened")
    soft = json.loads(json.dumps(summ))
    soft["screw"]["f_hand_n"] = 2900.0          # under 2 x 1500 N
    from unittest import mock
    with mock.patch.object(charts, "_same"):          # the made-up force isn't the record's
        assert "over-tightened" not in charts.clamp(req, str(tmp_path / "o"), soft)[0]["title"]


def test_declared_function_and_fit_rows_fail_on_substance_and_clash_is_in_the_search_loop(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    pytest.importorskip("scipy")
    from phlasma.cad import clamp as CL, optimize as OP, verify as V
    req = {"name": "c", "opening_mm": 50, "throat_mm": 30, "force_n": 1000, "hand_torque_nm": 3}
    sc = CL.pick_screw(1000, 3)
    design, man, study, _, _ = CL.build_jobs(req, sc)
    out = tmp_path
    json.dump(design, open(out / man["design"], "w"))
    man["params"] = {"a": 20.0, "t": 14.0}
    # 1. the function rows measure the geometry: the opening reads 50 mm, and a manifest that declares 60 mm fails
    ok = V.verify({**man, "_dir": str(out)}, str(out / "v1"), lambda *a, **k: None)
    assert ok["checks"]["no_requirement_failed"]["pass"]
    c = json.load(open(out / "v1" / "work" / "clash.json"))["checks"]
    assert c["function"]["checks"]["workpiece of the full opening fits under the retracted screw"]["measured_mm"] == pytest.approx(52.5, abs=0.01)          # to the screw's tip, which stands 2.5 mm above the pad's face: 50 mm is left under the pad
    assert c["fits"]["fits"]["screw/frame"]["max_gap_mm"] == pytest.approx(-0.5, abs=0.02)      # half of 6 less its 5.0 mm tap drill, measured on the built solids
    bad = json.loads(json.dumps(man))
    bad["stages"]["clash"]["function"][0]["expect"] = [59.95, 60.05]
    r = V.verify({**bad, "_dir": str(out)}, str(out / "v2"), lambda *a, **k: None)
    assert not r["checks"]["no_requirement_failed"]["pass"]
    # 2. clash inside the optimizer loop: with a screw too fat for its hole, no (a, t) is feasible and the report names the pair
    fat = json.loads(json.dumps(design))               # a screw drawn 0.5 mm too fat for its hole: about 10 mm3 per mm of arm
    fat["params"]["rd"] = "d / 2 + 0.5"
    json.dump(fat, open(out / man["design"], "w"))
    strict = json.loads(json.dumps(man))
    assert strict["stages"]["clash"]["allow"][0]["max_mm3"] == "ring * a * 1.1"      # the thread ring, from the design names
    strict.pop("params")
    json.dump(strict, open(out / study["manifest"], "w"))
    sr = OP.free_search({**study, "max_evaluations": 20, "_dir": str(out)}, str(out / "s"), lambda *a, **k: None)
    assert not sr["checks"]["feasible_optimum"]["pass"]
    rep = json.load(open(out / "s" / "optimize_free.json"))
    assert any("clash frame/screw" in b["row"] for e in rep["edges"].values() for b in e["breaks"]) or any("clash" in r_["name"] and not r_["ok"] for r_ in rep["rows"])


def test_honing_guide_reproduces_the_published_projection_fit(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    pytest.importorskip("shapely")
    from phlasma.cad import honing_guide as HG
    here = os.path.join(os.path.dirname(__file__), "..", "examples", "cad", "honing_guide")
    req = json.load(open(os.path.join(here, "guide.req.json")))
    req["reference_fit"] = os.path.join(here, "ln_fit.json")
    # the closed form: the roller placed by the fit puts the 30 degree row's blade at 30 degrees to within the published residual
    ou, ov = HG.fit_roller({k: float(v) for k, v in req["projection_table_mm"].items()}, 6.35)
    assert (ou, ov) == pytest.approx((-15.69, -18.27), abs=0.01)
    r = HG.honing_guide(dict(req), str(tmp_path / "o"), lambda *a, **k: None)
    assert r["checks"]["guide_verified"]["pass"] and r["checks"]["table_within_tolerance"]["pass"] and r["checks"]["matches_published_fit"]["pass"]
    assert r["metrics"]["max_difference_to_published_deg"] <= 0.02 and r["metrics"]["max_abs_error_deg"] == pytest.approx(0.59, abs=0.02)
    # the same requirements with a tolerance tighter than the equivalent geometry can meet must fail the same judge
    tight = dict(req, angle_tol_deg=0.4)
    r2 = HG.honing_guide(tight, str(tmp_path / "o2"), lambda *a, **k: None)
    assert not r2["checks"]["guide_verified"]["pass"] and not r2["checks"]["table_within_tolerance"]["pass"]
    # 3/4 inch roller: the published fit for that radius is reproduced too
    big = dict(req, roller_radius_mm=9.525, name="g2")
    ou2, ov2 = HG.fit_roller({k: float(v) for k, v in big["projection_table_mm"].items()}, 9.525)
    errs = {t: HG.angle_for(float(P), ou2, ov2, 9.525) - float(t) for t, P in big["projection_table_mm"].items()}
    pub = {str(int(t)): e for t, e in json.load(open(big["reference_fit"]))["fits"]["9.525"]["errs"]}
    assert max(abs(errs[t] - pub[t]) for t in errs) < 0.01


def test_rod_pressed_into_one_part_and_carrying_another_is_a_candidate_not_a_fastener(tmp_path):
    pytest.importorskip("OCP")
    from build123d import Box, Cylinder, Pos
    from phlasma.cad.mech import Mech
    from phlasma.cad import nx, step_mates as SM
    body = Pos(0, 0, 5) * (Box(40, 40, 10) - Cylinder(3.0, 10))                       # the rod is pressed in here
    rod = Pos(0, 0, 20) * Cylinder(3.0, 40)                                         # 40 mm long, no head
    jaw = Pos(0, 0, 25) * (Box(20, 20, 8) - Cylinder(3.1, 8))                       # rides on the rod with 0.1 mm clearance, above the body
    m = Mech("t")
    for n, s in (("body", body), ("rod", rod), ("jaw", jaw)):
        m.add(n, shape=s)
    m.fixed("a", "body", "rod")
    m.fixed("b", "rod", "jaw")
    p = str(tmp_path / "r.step")
    nx.export_mech(m, p)
    _, inf = SM.mech_from_step(p)
    jm = [x for x in inf["mates"] if "jaw" in (x["a"] + x["b"])]
    assert jm and jm[0]["kind"] == "fixed" and jm[0].get("candidate_revolute")        # asserted fixed, flagged for a person


def test_stage_generator_sizes_drives_from_the_charts(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import stage as ST, vendor as V
    req = {"name": "s", "x_travel_mm": 100, "y_travel_mm": 80, "payload_kg": 2.0, "max_speed_mm_s": 60, "accel_mm_s2": 500, "process_force_n": 20, "resolution_mm": 0.01}
    r = ST.stage(req, str(tmp_path / "o"), lambda *a, **k: None)
    assert r["checks"]["stage_verified"]["pass"]
    s = json.load(open(tmp_path / "o" / "stage.json"))
    cand = json.load(open(tmp_path / "o" / "stage_candidates.json"))
    x = s["chosen"]["x"]
    assert x["margin"] >= 1.5 and x["within_chart"]
    # a 2 mm lead at 60 mm/s needs 1800 rpm, past the end of the 17HS19 chart (1200 rpm): it must be rejected, not extrapolated
    assert all(not c["pass"] for c in cand if c["axis"] == "x" and c["lead_mm"] == 2.0 and c["motor"] == "17HS19-2004S1")
    # hand check of the chosen axis: F = m a + process + rolling, T = F (d2/2) (l + pi mu d2) / (pi d2 - mu l) with mu 0.23 (dry steel on bronze, worst end of friction_data), available = chart torque at the rpm x current ratio
    import math
    m = s["masses_kg"]["xcar"] + 2.0
    F = m * 0.5 + 20.0 + 0.004 * m * 9.80665
    lead, d2, mu = x["lead_mm"], 7.0, 0.23
    T = F * d2 / 2 * (lead + math.pi * mu * d2 / math.cos(math.radians(15))) / (math.pi * d2 - mu * lead / math.cos(math.radians(15))) / 1000.0
    rpm = 60.0 / lead * 60.0 / 1.0
    avail = V.pullout_nm(x["motor"], rpm, x["run_current_a"])
    assert x["margin"] == pytest.approx(avail / T, rel=0.15)
    # plate stiffness rows: d = F L^3 / (48 E I) for the 120 x 120 x 10 mm X carriage plate under the 20 N process force, worked by hand
    fm = {f["name"]: f for f in json.load(open(tmp_path / "o" / "verify" / "work" / "formulas.json"))} if (tmp_path / "o" / "verify" / "work" / "formulas.json").exists() else {}
    d_hand = 20.0 * 120 ** 3 / (48 * 68900.0 * (120 * 10 ** 3 / 12))
    assert d_hand == pytest.approx(0.001045, rel=1e-3)
    if fm:
        # the carriage is judged under its own weight, its hardware and the payload as well as the process force, and the sheet says its own width and thickness
        row = fm["x carriage plate sag under what it carries"]
        W, L, E, b, t = (float(v) for v in re.match(r"([\d.]+) \* ([\d.]+) \*\* 3 / \(48 \* ([\d.]+) \* \(([\d.]+) \* ([\d.]+) \*\* 3 / 12\)\)$", row["expr"]).groups())
        assert W == pytest.approx(20.0 + (2.0 + s["masses_kg"]["xcar"] + s["masses_kg"]["hardware_x"]) * 9.81, rel=1e-3) and L == 120 and E == pytest.approx(68900.0)
        assert row["value"] == pytest.approx(d_hand * W / 20.0 * (120 / b) * (10 / t) ** 3, rel=1e-6)
        # base plate: weights of both carriages and the payload plus the process force on the longer span, same beam formula
        bn = "base plate sag under carriages, payload and process force"
        assert bn in fm and fm[bn]["value"] > 0
        W = (sum(s["masses_kg"][k] for k in ("xcar", "ycar", "hardware_x", "hardware_y")) + 2.0) * 9.81 + 20.0          # with the brackets, motors and screws that ride on the plates
        W += 5 / 8 * s["base_own_weight_n"]          # and its own weight, spread evenly: 5 W L^3 / (384 E I) against W L^3 / (48 E I) for a load in the middle
        assert s["base_own_weight_n"] > 20
        ex = fm[bn]["expr"].split("*")[0]
        assert float(ex) == pytest.approx(W, rel=1e-3)


def test_verify_bearing_and_bolted_stages(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import verify as V
    man = {"name": "b", "revision": "r1", "_dir": str(tmp_path), "stages": {
        "bearing": [{"name": "lead screw support 608", "kind": "ball", "C_n": 3250.0, "Fr_n": 120.0, "Fa_n": 60.0, "X": 0.56, "Y": 1.6, "rpm": 450.0, "required_h": 20000.0}],
        "bolted": [{"name": "plate bolt M6", "d_mm": 6.0, "pitch_mm": 1.0, "grade_sp_mpa": 600.0, "grade_sy_mpa": 640.0, "grip_mm": 12.0, "torque_nm": 6.0, "axial_n": 800.0, "shear_n": 300.0}]}}
    r = V.verify(man, str(tmp_path / "o"), lambda *a, **k: None)
    assert r["checks"]["no_requirement_failed"]["pass"]
    d = json.load(open(tmp_path / "o" / "work" / "bearing_bolted.json"))
    assert d["bearing"][0]["P_n"] == pytest.approx(0.56 * 120 + 1.6 * 60) and d["bolted"][0]["pass"]
    man["stages"]["bearing"][0]["required_h"] = 1e9
    r2 = V.verify(man, str(tmp_path / "o2"), lambda *a, **k: None)
    assert not r2["checks"]["no_requirement_failed"]["pass"]


def test_name_hints_and_motion_hints():
    from phlasma.cad import step_mates as SM
    assert SM.name_class("NAUO1 SG-ZIJI_15^STS3215_Servo") == "actuator"
    assert SM.name_class("NAUO2 SO102.02.060 Bottom servo holder") is None      # a holder is not the servo
    assert SM.name_class("socket head cap screw_din_DIN 912 M2 x 8") == "fastener"
    assert SM.name_class("P13A_Shoulder_Pin") == "pivot"
    mates = [{"a": "s", "b": "h", "kind": "fixed", "basis": "planar contact (x)", "axis": [0, 0, 1]},
             {"a": "s", "b": "k", "kind": "fixed", "basis": "planar contact (x)", "axis": [0, 0, 1]},
             {"a": "p", "b": "q", "kind": "fixed", "basis": "planar contact (x)", "axis": [1, 0, 0]}]
    labels = {"s": "s Servo", "h": "h Horn", "k": "k M3 screw", "p": "p Plate", "q": "q Link"}
    SM.apply_hints(mates, [{"a": "Plate", "b": "Link", "kind": "prismatic", "axis": [0, 1, 0]}], labels)
    assert mates[0].get("candidate_revolute") and mates[0]["kind"] == "fixed"         # a candidate, not an assertion
    assert not mates[1].get("candidate_revolute")                                      # a screw is never an output
    assert mates[2]["kind"] == "prismatic" and mates[2]["axis"] == [0, 1, 0] and mates[2]["hint"].startswith("stated")



def test_flat_guide_builds_and_scales_with_blade_width(tmp_path):
    pytest.importorskip("OCP")
    from phlasma.cad import flat_guide as FG
    vols = []
    for w, t in ((6.35, 3.6), (25.4, 4.6)):
        r = FG.flat_guide({"blade_width_mm": w, "blade_thickness_mm": t}, str(tmp_path / f"w{int(w)}"), lambda *a, **k: None)
        assert all(c["pass"] for c in r["checks"].values())
        vols.append(r["metrics"]["volume_mm3"])
    assert vols[1] < vols[0]            # a wider blade takes a wider slot out of the same wedge
    assert 150000 < vols[0] < 185000    # the sector body is about 170 cm3 before the slot, as in the hand-built r14 wedges (168 to 175 cm3)


def test_verify_cache_replays_unchanged_stages_and_misses_on_a_change(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import verify as V
    _hinge_step(str(tmp_path / "h.step"))
    man = {"name": "hinge", "revision": "r1", "step": "h.step", "cache_dir": str(tmp_path / "cache"), "_dir": str(tmp_path), "stages": {"clash": {"n": 5}}}
    nop = lambda *a, **k: None
    V.verify(dict(man), str(tmp_path / "o1"), nop)
    r2 = V.verify(dict(man), str(tmp_path / "o2"), nop)
    t2 = json.load(open(tmp_path / "o2" / "verify_timing.json"))
    assert t2["from_cache"] == ["clash"] and r2["checks"]["sealed_and_accepted"]["pass"]
    man["stages"] = {"clash": {"n": 7}}                           # a changed stage config must miss
    V.verify(dict(man), str(tmp_path / "o3"), nop)
    assert json.load(open(tmp_path / "o3" / "verify_timing.json"))["from_cache"] == []
    V.verify(dict(man, no_cache=True), str(tmp_path / "o4"), nop)
    assert json.load(open(tmp_path / "o4" / "verify_timing.json"))["from_cache"] == []


def test_what_if_reports_rows_that_move_and_newly_failing(tmp_path):
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import what_if as WI
    man = {"name": "t", "revision": "r1", "cache_dir": str(tmp_path / "c"), "stages": {"tolerance": [{"name": "stack", "limit": 0.5, "links": [
        {"name": "a", "type": "size", "nominal": 10.0, "tol": 0.1}, {"name": "b", "type": "size", "nominal": 5.0, "tol": 0.1}]}]}}
    (tmp_path / "m.verify.json").write_text(json.dumps(man))
    job = {"manifest": "m.verify.json", "_dir": str(tmp_path), "title": "t", "changes": [{"path": "stages.tolerance[0].links[0].tol", "op": "mul", "value": 4.0, "why": "looser part a"}],
           "generators": [{"verb": "flat_guide", "job": {"blade_width_mm": 25.4, "blade_thickness_mm": 4.6}, "override": {"blade_width_mm": 45.0}, "why": "wider"}]}
    r = WI.what_if(job, str(tmp_path / "o"), lambda *a, **k: None)
    d = json.load(open(tmp_path / "o" / "what_if.json"))
    assert d["rows_changed"] and r["metrics"]["rows_moved"] >= 1
    assert d["generators"][0]["changed"]["checks"]["jaw_side_wall_at_least_1p5_mm"] is False      # 45 mm blade leaves no wall beside the jaw
    assert d["generators"][0]["base"]["checks"]["jaw_side_wall_at_least_1p5_mm"] is True


def test_servo_pieces_are_grouped_into_one_actuator_each():
    from phlasma.cad import step_mates as SM
    mates = [{"a": "s1a", "b": "s1b"}, {"a": "s1b", "b": "s1c"}, {"a": "s2a", "b": "s2b"}, {"a": "s1a", "b": "link1"}, {"a": "s2a", "b": "link1"}, {"a": "s2b", "b": "link2"}, {"a": "s1c", "b": "m3 screw"}]
    labels = {n: n + " STS3215_Servo" for n in ("s1a", "s1b", "s1c", "s2a", "s2b")}
    labels.update({"link1": "link1 Upper arm", "link2": "link2 Wrist", "m3 screw": "m3 screw DIN 912"})
    g = SM.servo_groups(mates, labels)
    assert [len(x["parts"]) for x in g] == [3, 2]                      # two servos, three and two pieces
    assert g[0]["attached_to"] == ["link1"] and g[1]["attached_to"] == ["link1", "link2"]     # the screw is not an attachment


def test_lasercut_kerf_tab_slot_and_grain_nest(tmp_path):
    pytest.importorskip("shapely")
    pytest.importorskip("ezdxf")
    from phlasma.cad import lasercut as LC
    from shapely.geometry import Polygon
    sq = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])
    assert LC.kerf_path(sq, 0.2).area == pytest.approx(100.2 ** 2)                    # mitred offset of a square by kerf/2 each side: (L + kerf)^2 exactly
    ring = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)], [[(40, 40), (60, 40), (60, 60), (40, 60)]])
    assert LC.kerf_path(ring, 0.2).area == pytest.approx(100.2 ** 2 - 19.8 ** 2)       # the hole shrinks on the path
    tw, tl, sw, sl = LC.tab_slot_sizes(3.0, 0.2, "slip")
    assert (tl, sw) == (3.0, 3.1)
    # four 100 mm squares fit a 210 x 210 sheet with 5 mm margin only if the gap is small; a fifth does not fit
    job = {"sheet": {"w_mm": 215, "h_mm": 215, "margin_mm": 5.0, "grain": "x"}, "kerf_mm": 0.0, "gap_mm": 0.0,
           "parts": [{"name": "sq", "qty": 4, "outline": [[0, 0], [100, 0], [100, 100], [0, 100]], "grain": "free"}]}
    r = LC.cut_nest(job, str(tmp_path / "n"), lambda *a, **k: None)
    assert r["checks"]["all_parts_placed"]["pass"] and r["checks"]["no_overlaps"]["pass"] and r["checks"]["inside_sheet"]["pass"]
    assert r["metrics"]["utilisation"] == pytest.approx(40000 / 215 ** 2, rel=1e-3)
    job["parts"][0]["qty"] = 5
    assert not LC.cut_nest(job, str(tmp_path / "n2"), lambda *a, **k: None)["checks"]["all_parts_placed"]["pass"]
    # grain: a 150 x 40 strip that must lie along an x grain cannot be turned 90 degrees into a 100 mm tall sheet
    job2 = {"sheet": {"w_mm": 200, "h_mm": 60, "margin_mm": 5.0, "grain": "x"}, "kerf_mm": 0.0, "gap_mm": 1.0,
            "parts": [{"name": "a", "qty": 1, "outline": [[0, 0], [150, 0], [150, 40], [0, 40]], "grain": "along"}, {"name": "b", "qty": 1, "outline": [[0, 0], [150, 0], [150, 40], [0, 40]], "grain": "across"}]}
    r2 = LC.cut_nest(job2, str(tmp_path / "n3"), lambda *a, **k: None)
    assert r2["checks"]["grain_respected"]["pass"] and r2["checks"]["all_parts_placed"]["pass"] is False      # b needs 90 degrees: 150 mm tall does not fit 60 mm


def _strip_mesh(path, amp, R=100.0, n=1.5, wl=12.0):
    import numpy as np
    import trimesh
    half = 60.0 / R  # 120 mm arc
    nu, nv = int(120 / n) + 1, int(60 / n) + 1
    th = np.linspace(-half / 2 * 1.0, half / 2 * 1.0, nu) * 1.0
    th = np.linspace(-60.0 / R, 60.0 / R, nu)
    z = np.linspace(0, 60, nv)
    T, Z = np.meshgrid(th, z, indexing="ij")
    r = R + amp * np.sin(2 * np.pi * Z / wl)
    V = np.c_[(r * np.sin(T)).ravel(), (r * np.cos(T)).ravel() - R, Z.ravel()]
    F = []
    for i in range(nu - 1):
        for j in range(nv - 1):
            a = i * nv + j
            F += [[a, a + nv, a + 1], [a + 1, a + nv, a + nv + 1]]
    trimesh.Trimesh(V, F, process=False).export(path)


def test_shape_check_separates_smooth_from_ruffled(tmp_path):
    from phlasma.cad.shape import shape_check
    _strip_mesh(str(tmp_path / "smooth.stl"), 0.0)
    _strip_mesh(str(tmp_path / "ruffle.stl"), 1.0)
    s = shape_check({"name": "s", "mesh": "smooth.stl", "min_r95_mm": 20}, str(tmp_path))
    r = shape_check({"name": "r", "mesh": "ruffle.stl", "min_r95_mm": 20}, str(tmp_path))
    # a cylinder of R 100 mm has bend radius 100 mm; discretisation and boundary shrink it, never below 50 here
    assert 50 < s["r95_mm"] <= 105 and s["pass"]
    # ruffle peak curvature radius is wl^2/(4 pi^2 amp) = 3.65 mm; the 95th percentile must be far below the limit
    assert r["r95_mm"] < 10 and not r["pass"]


def test_shape_check_relative_limits_follow_mesh_and_reference(tmp_path):
    from phlasma.cad.shape import shape_check
    _strip_mesh(str(tmp_path / "smooth.stl"), 0.0, n=3.0)
    _strip_mesh(str(tmp_path / "coarse_ruffle.stl"), 1.0, n=3.0)
    # a 3 mm mesh of the smooth R100 strip has R95 well above the mesh edge; both limits agree it is smooth
    s = shape_check({"name": "s", "mesh": "smooth.stl", "min_r95_over_spacing": 5}, str(tmp_path))
    assert s["pass"] and s["r95_over_spacing"] > 5 and s["mean_spacing_mm"] == pytest.approx(1.95, rel=0.1)
    # ruffle (12 mm wavelength, 3 mm edges = 4 edges per wave): R95 collapses to a few edges
    r = shape_check({"name": "r", "mesh": "coarse_ruffle.stl", "min_r95_over_spacing": 5}, str(tmp_path))
    assert not r["pass"]
    # reference region: lower half of the strip (z < 30) ruffled against the same mesh's smooth half is not constructible here, so compare a mesh with itself: ratio 1
    ref = [[-1e3, -1e3, -1e3], [1e3, 1e3, 1e3]]
    t = shape_check({"name": "t", "mesh": "smooth.stl", "min_ratio_to_reference": 0.9, "reference_region": ref}, str(tmp_path))
    assert t["ratio_to_reference"] == pytest.approx(1.0) and t["pass"]


def test_stage_picks_guide_blocks_by_static_rating(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import vendor as V
    import subprocess
    import sys
    job = {"name": "xy", "x_travel_mm": 200, "y_travel_mm": 150, "payload_kg": 2.0, "max_speed_mm_s": 60, "accel_mm_s2": 500, "process_force_n": 20, "resolution_mm": 0.01}
    (tmp_path / "j.json").write_text(json.dumps(job))
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "stage", str(tmp_path / "j.json")], cwd=str(tmp_path), env={**os.environ, "PYTHONPATH": root}, check=True, capture_output=True)
    s = json.load(open(tmp_path / "o" / "stage.json"))
    fm = {f["name"]: f for f in json.load(open(tmp_path / "o" / "verify" / "work" / "formulas.json"))}
    for ax in ("x", "y"):
        blk = s["rail_blocks"][ax]
        row = fm[f"{ax} guide block static utilisation ({blk})"]
        M = s["masses_kg"]
        W = (M["xcar"] + M["hardware_x"] + (M["ycar"] + M["hardware_y"] if ax == "y" else 0.0) + 2.0) * 9.81 + 20.0
        assert row["value"] == pytest.approx(W / 4 * 2.0 / (V.RAIL_BLOCKS[blk]["C0_kN"] * 1000.0), rel=1e-3)
        assert row["pass"]
    # HIWIN catalogue G99TE24-2410 values for MGN12H
    assert V.RAIL_BLOCKS["MGN12H"]["C0_kN"] == 5.88 and V.RAIL_BLOCKS["MGN12H"]["C_kN"] == 3.72


def test_stage_block_moment_row_matches_hand_calculation(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import vendor as V
    import subprocess
    import sys
    job = {"name": "xy", "x_travel_mm": 200, "y_travel_mm": 150, "payload_kg": 2.0, "max_speed_mm_s": 60, "accel_mm_s2": 500, "process_force_n": 20, "resolution_mm": 0.01, "process_force_height_mm": 60}
    (tmp_path / "j.json").write_text(json.dumps(job))
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "stage", str(tmp_path / "j.json")], cwd=str(tmp_path), env={**os.environ, "PYTHONPATH": root}, check=True, capture_output=True)
    s = json.load(open(tmp_path / "o" / "stage.json"))
    fm = {f["name"]: f for f in json.load(open(tmp_path / "o" / "verify" / "work" / "formulas.json"))}
    blk = s["rail_blocks"]["x"]
    row = fm[f"x guide block static pitch moment ({blk})"]
    # 20 N at 60 mm = 1.2 N m against 4 x MP / 2
    assert row["value"] == pytest.approx(1.2 / (4 * V.RAIL_BLOCKS[blk]["MP_nm"] / 2.0), rel=1e-9) and row["pass"]


def test_shaft_bearing_generator_matches_hand_calculations(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    import subprocess
    import sys
    job = {"name": "sb", "radial_load_n": 800, "load_position": 0.4, "span_mm": 120, "rpm": 1500, "required_life_h": 20000, "torque_nm": 4, "min_bore_mm": 10, "max_slope_rad": 0.003}      # slope limit at the loose end of the range so this keeps the bearing-life hand calculation
    (tmp_path / "j.json").write_text(json.dumps(job))
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "shaft_bearing", str(tmp_path / "j.json")], cwd=str(tmp_path), env={**os.environ, "PYTHONPATH": root}, check=True, capture_output=True)
    s = json.load(open(tmp_path / "o" / "shaft_bearing.json"))
    # the life asked for is given 1.1 times over where a listed bearing has it, so 22 kh is looked for. Larger reaction 800 x 0.6 = 480 N; 6000 (C 5050 N) gives (5050/480)^3 x 1e6 / (60 x 1500) = 12.9 kh, 6001 (5600) 17.8 kh, both under 20 kh; 6002 uses the lower SKF rating 5850 (NSK 6150): 20.1 kh, passes with nothing to spare, so 6003 is taken
    from phlasma.cad.shaft_bearing import design_cr
    assert s["bearing"] == "6003" and s["reactions_n"] == [480.0, 320.0]
    assert s["L10h"] == pytest.approx((design_cr("6003") / 480.0) ** 3 * 1e6 / (60 * 1500), rel=1e-9) and s["L10h"] >= 22000
    # M = F a (1 - a) L = 800 x 0.24 x 120 = 23040 N mm on a 17 mm rod: 32 M / (pi d^3) = 47.8 MPa
    assert s["bending_stress_mpa"] == pytest.approx(32 * 23040 / (math.pi * 17 ** 3), rel=1e-9)
    assert s["shear_stress_mpa"] == pytest.approx(16 * 4000 / (math.pi * 17 ** 3), rel=1e-9)
    assert s["verified"] is True and (tmp_path / "o" / "shaft.step").exists() and (tmp_path / "o" / "housing.step").exists()
    # a life no listed bearing reaches must fail loudly, not pick the biggest
    job["required_life_h"] = 1e9
    (tmp_path / "j2.json").write_text(json.dumps(job))
    r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o2"), "cad", "shaft_bearing", str(tmp_path / "j2.json")], cwd=str(tmp_path), env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    assert "no listed bearing" in (r.stdout + r.stderr)


def test_pressure_vessel_screen_matches_lame_and_plate_hand_calculations(tmp_path):
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    import subprocess
    import sys
    from phlasma.cad.pressure_vessel import lame, cap_stress
    job = {"name": "pv", "pressure_mpa": 3.0, "inner_diameter_mm": 60, "length_mm": 150, "material": "6061_T6"}
    (tmp_path / "j.json").write_text(json.dumps(job))
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "pressure_vessel", str(tmp_path / "j.json")], cwd=str(tmp_path), env={**os.environ, "PYTHONPATH": root}, check=True, capture_output=True)
    s = json.load(open(tmp_path / "o" / "pressure_vessel.json"))
    # Lame by hand at p 3 MPa, ri 30, wall t: hoop = p (ro^2 + ri^2) / (ro^2 - ri^2), axial = p ri^2 / (ro^2 - ri^2)
    t = s["wall_mm"]
    ro = 30 + t
    assert s["stresses_mpa"]["hoop"] == pytest.approx(3.0 * (ro ** 2 + 900) / (ro ** 2 - 900), rel=1e-9)
    assert s["stresses_mpa"]["axial"] == pytest.approx(3.0 * 900 / (ro ** 2 - 900), rel=1e-9)
    # thin-wall check: hoop is within 5 % of p ri / t + p/2 for a thin tube; here the von Mises fits yield / 2 = 138 MPa and the next thinner step would not
    assert s["stresses_mpa"]["von_mises"] <= 138.0 and (t == 2.0 or lame(3.0, 30, 30 + t - 0.5)[3] > 138.0)
    # the cap: simply supported on the bolt circle a, pressure out to the O-ring's outer edge c, which it can reach. Centre moment (c^2 p / 4) [1.33 ln(a/c) + 1 - 0.67 c^2 / (4 a^2)], stress 6 M / t^2;
    # the older 3 (3 + nu) p c^2 / (8 t^2) put the support at the bore, which the bolts do not do, and read low
    a = s["bolt_circle_radius_mm"]
    c = s["seal"]["outer_radius_mm"]
    assert 30 < s["seal"]["inner_radius_mm"] < c < a - 3.3          # the groove lies between the bore and the bolt holes
    M = c * c * 3.0 / 4 * (1.33 * math.log(a / c) + 1 - 0.67 * c * c / (4 * a * a))
    assert s["cap_stress_mpa"] == pytest.approx(6 * M / s["cap_thickness_mm"] ** 2, rel=1e-9)
    assert s["cap_stress_mpa"] > 3 * 3.33 * 3.0 * 900 / (8 * s["cap_thickness_mm"] ** 2)
    from phlasma.cad.clamp import PLATE
    thinner = max(x for x in PLATE if x < s["cap_thickness_mm"])          # a thickness that is sold, the thinnest with 1.1 times what it needs
    assert s["cap_thickness_mm"] in PLATE and s["cap_stress_mpa"] * 1.1 <= 138.0 < 1.1 * cap_stress(3.0, c, s["bolt_circle_radius_mm"], thinner, 0.33)
    assert s["end_force_n"] == pytest.approx(3.0 * math.pi * c * c, rel=1e-9)
    # the flange: a strip 2 pi ro long, its arm out to the bolts
    tf = s["flange_thickness_mm"]
    assert s["flange_stress_mpa"] == pytest.approx(6 * s["end_force_n"] * (a - ro) / (2 * math.pi * ro * tf * tf), rel=1e-9) and s["flange_stress_mpa"] <= 138.0
    assert s["verified"] is True and (tmp_path / "o" / "tube.step").exists()
    # a pressure no wall can hold fails loudly
    job["pressure_mpa"] = 5000.0
    (tmp_path / "j2.json").write_text(json.dumps(job))
    r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o2"), "cad", "pressure_vessel", str(tmp_path / "j2.json")], cwd=str(tmp_path), env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    assert "no wall" in (r.stdout + r.stderr)


def test_screw_jack_matches_hand_calculation_and_fails_loudly(tmp_path):
    import math
    import subprocess, sys
    from phlasma.cad import friction as FR, friction_data as FD, materials as MAT
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "PYTHONPATH": root}

    def run(req):
        (tmp_path / "j.json").write_text(json.dumps(req))
        return subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "screw_jack", str(tmp_path / "j.json")],
                              cwd=str(tmp_path), env=env, capture_output=True, text=True)
    r = run({"name": "jack", "load_n": 500, "stroke_mm": 150, "speed_mm_s": 5, "end_condition": "pinned"})
    assert r.returncode == 0, r.stdout[-400:]
    s = json.load(open(tmp_path / "o" / "screw_jack.json"))
    assert s["screw"] == "Tr10x2" and s["verified"]
    d2, d3 = 9.0, 7.5
    T = FR.power_screw_torque(500, 2, d2, FD.mu_range("steel", "bronze", "oiled")[1])
    assert s["raising_torque_nm"] == pytest.approx(T, rel=1e-9)
    E = MAT.MATERIALS["1018_cold_drawn"]["E"] * 1000.0
    Pcr = math.pi ** 2 * E * (math.pi * d3 ** 4 / 64) / 150.0 ** 2
    assert s["buckling_load_n"] == pytest.approx(Pcr, rel=1e-9)
    assert s["motor_torque_nm"] >= 1.5 * T
    assert run({"name": "jack", "load_n": 2000, "stroke_mm": 200, "speed_mm_s": 5}).returncode != 0


def test_spring_generator_matches_hand_calculation_and_fails_loudly(tmp_path):
    import subprocess, sys
    from phlasma.cad import spring as SP
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "PYTHONPATH": root}

    def run(req):
        (tmp_path / "j.json").write_text(json.dumps(req))
        return subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "spring", str(tmp_path / "j.json")],
                              cwd=str(tmp_path), env=env, capture_output=True, text=True)
    r = run({"name": "s", "force_n": 40, "deflection_mm": 15, "max_od_mm": 20, "min_id_mm": 8})
    assert r.returncode == 0, r.stdout[-400:]
    s = json.load(open(tmp_path / "o" / "spring.json"))
    d, D, Na = s["wire_mm"], s["mean_diameter_mm"], s["active_coils"]
    assert s["verified"]
    assert s["rate_n_per_mm"] == pytest.approx(76850 * d ** 4 / (8 * D ** 3 * Na), rel=1e-9)     # middle of the 72 / 81.7 GPa band
    lo, hi = s["rate_band_n_per_mm"]
    assert lo == pytest.approx(72000 * d ** 4 / (8 * D ** 3 * Na), rel=1e-9) and hi == pytest.approx(81700 * d ** 4 / (8 * D ** 3 * Na), rel=1e-9)
    assert 0.9 <= lo * 15 / 40 and hi * 15 / 40 <= 1.1
    assert s["solid_length_mm"] == pytest.approx((Na + 2) * d)
    assert s["free_length_mm"] == pytest.approx(s["solid_length_mm"] + 1.15 * 15)
    C = D / d
    assert s["shear_solid_mpa"] == pytest.approx((1 + 0.5 / C) * 8 * s["force_at_solid_n"] * D / (math.pi * d ** 3), rel=1e-9)
    # a tolerance tighter than the band (+-6 %) refuses instead of picking
    assert run({"name": "s", "force_n": 40, "deflection_mm": 15, "max_od_mm": 20, "rate_tolerance": 0.03}).returncode != 0
    # the same job with a measured modulus passes inside the tight tolerance
    assert run({"name": "s", "force_n": 40, "deflection_mm": 15, "max_od_mm": 20, "rate_tolerance": 0.03, "g_gpa": 79.0}).returncode == 0
    off = {"name": "s", "force_n": 40, "deflection_mm": 15, "max_od_mm": 20, "g_gpa": 84.0}
    assert run(off).returncode == 2 and run({**off, "g_gpa_source": "torsion test on this coil, 84 GPa"}).returncode == 0          # outside the published band only with a stated origin
    # fatigue: Gerber on Zimmerli unpeened, recomputed by hand
    assert run({"name": "s", "force_n": 40, "min_force_n": 10, "deflection_mm": 15, "max_od_mm": 20, "min_id_mm": 8, "cycles": 1e7}).returncode == 0
    f = json.load(open(tmp_path / "o" / "spring.json"))
    d2, D2 = f["wire_mm"], f["mean_diameter_mm"]
    C2 = D2 / d2
    Kb = (4 * C2 + 2) / (4 * C2 - 3)
    ssu = 0.67 * SP.sut(d2)
    sse = 241.0 / (1 - (379.0 / ssu) ** 2)
    ta = Kb * 8 * 15 * D2 / (math.pi * d2 ** 3) * 1.0
    tm = Kb * 8 * 25 * D2 / (math.pi * d2 ** 3)
    ta, tm = ta * (81.7 / 76.85), tm * (81.7 / 76.85)
    n = 0.5 * (ssu / tm) ** 2 * (ta / sse) * (-1 + math.sqrt(1 + (2 * tm * sse / (ssu * ta)) ** 2))
    assert n >= 1.5 and f["verified"]
    assert SP.fatigue_n({"d": d2, "D": D2, "Kb": Kb}, 40, 10, 81.7 / 76.85) == pytest.approx(n, rel=1e-9)
    assert D + d <= 20 and D - d >= 8
    # the fit is inside the ASTM A228 bands read from the standard's preview
    assert 2150 <= SP.sut(1.0) <= 2400 and 1950 <= SP.sut(2.0) <= 2200
    assert run({"name": "s", "force_n": 400, "deflection_mm": 15, "max_od_mm": 12}).returncode != 0
    # surge: natural frequency recomputed by hand from the summary, at the soft end of the modulus band
    assert run({"name": "s", "force_n": 40, "deflection_mm": 15, "max_od_mm": 20, "min_id_mm": 8, "forcing_hz": 30}).returncode == 0
    sg = json.load(open(tmp_path / "o" / "spring.json"))
    m_kg = 7850.0 * (math.pi * sg["wire_mm"] ** 2 / 4) * (math.pi * sg["mean_diameter_mm"] * sg["active_coils"]) * 1e-9
    f_hand = 0.5 * math.sqrt(sg["rate_band_n_per_mm"][0] * 1000.0 / m_kg)
    assert sg["natural_frequency_hz_soft_end"] == pytest.approx(f_hand, rel=1e-9) and f_hand >= 15 * 30 and sg["verified"]
    assert run({"name": "s", "force_n": 40, "deflection_mm": 15, "max_od_mm": 20, "forcing_hz": 5000}).returncode != 0


def test_clamp_pick_screw_skips_a_screw_that_fails_fatigue():
    from phlasma.cad import clamp as CL
    assert CL.pick_screw(3000, 4)["name"] == "M6"                              # the overload test alone accepts M6 (Goodman 1.49 on 0 to 3000 N)
    assert CL.pick_screw(3000, 4.9, fatigue_force_n=3000)["name"] == "M8"
    assert CL.pick_screw(2000, 4, fatigue_force_n=2000)["name"] == "M6"        # 2.23 by hand


def test_clamp_screw_holds_pull_and_twist_and_does_not_bow():
    """against the C-clamp of Shigley 11th ed. problem 8-7 (solutions, Oakland ME 4300): 3/4-6 Acme, root 0.5833 in, 237.7 lbf in, 1542 lbf, 1006 CD 41 kpsi, 8 in long, C = 1.2"""
    from phlasma.cad import clamp as CL
    assert CL.screw_mises(1542, 237.7, 0.5833) == pytest.approx(math.hypot(5.77, math.sqrt(3) * 6.10) * 1e3, rel=2e-3)          # parts (c): the axial and torsional stress in the screw's body
    P, kind = CL.column_load(0.5833, 8.0, 41e3, 30e6, 1.2)
    assert kind == "Johnson" and P == pytest.approx(9995, rel=1e-3)                                                               # part (d)
    # M6 at 5 N m, by hand: 4167 N on a 4.773 mm root is 232.9 MPa, the torque 234.2 MPa of shear, together 467.7: 1.37 on 640, so M8 is asked for
    d3 = CL.root_d(6, 1)
    assert CL.screw_mises(5000 / 1.2, 5000, d3) == pytest.approx(math.sqrt(232.9 ** 2 + 3 * 234.2 ** 2), rel=1e-3) and 640 / CL.screw_mises(5000 / 1.2, 5000, d3) == pytest.approx(1.37, abs=0.01)
    assert CL.pick_screw(2000, 5)["name"] == "M8"
    # and as a pinned column 110 mm long it bows at pi^2 207000 (pi 4.773^4 / 64) / 110^2 = 4302 N
    P, kind = CL.column_load(d3, 110, 640, 207e3)
    assert kind == "Euler" and P == pytest.approx(math.pi ** 2 * 207e3 * 25.48 / 110 ** 2, rel=1e-3) and P == pytest.approx(4302, rel=2e-3)
    a, b = (CL.column_load(d3, L, 640, 207e3)[0] for L in (95.32, 95.34))                                                         # the two curves meet at the tangent point, (l / k) = 79.9
    assert a == pytest.approx(b, rel=1e-3)
    assert CL.pick_screw(1500, 3)["name"] == CL.pick_screw(1500, 3, opening_mm=60)["name"] == "M6" and CL.pick_screw(1500, 3, opening_mm=110)["name"] == "M8"          # a long opening drives the size
    with pytest.raises(Exception, match="without bowing"):
        CL.pick_screw(4000, 10, opening_mm=900)


def test_gears_are_held_to_tooth_face_wear_and_springs_fill_their_hole():
    from phlasma.cad import spring as SP, spur_gear as SG
    assert SG.soft_steel_strength(126) == pytest.approx((41.5 + 0.6) * 9.80665) and SG.soft_steel_strength(210) == pytest.approx(52.5 * 9.80665)          # KHK Gear Guide table 10.12
    with pytest.raises(Exception):
        SG.soft_steel_strength(95)
    # a coil whose ends are free, shut: one turn of wire, pi D by p, keeps its length
    c = {"d": 1.5, "D": 13.7, "Na": 7.0}
    wide, p = SP.shut_od(c, 17.25) - 1.5, 1.5 + 17.25 / 7
    assert math.hypot(math.pi * wide, 1.5) == pytest.approx(math.hypot(math.pi * 13.7, p), rel=1e-12) and 0 < wide - 13.7 < 0.1


def test_grid_search_finds_what_trying_every_size_finds():
    from phlasma.cad.optimize import _grid
    import random
    rng = random.Random(3)
    for _ in range(200):
        need, A, B = rng.uniform(5, 9000), [12 + 0.5 * i for i in range(67)], [12.0, 15.0, 16.0, 20.0, 25.0, 30.0, 40.0]
        fits = lambda a, b: a * a * b >= need * (60 + a / 2) / 20 and a >= b
        mass = lambda a, b: b * (160 * a + 2 * a * a)
        every = [(mass(a, b), a, b) for a in A for b in B if fits(a, b)]
        tried = []
        got = _grid(A, B, lambda a, b: (tried.append(1) or fits(a, b), mass(a, b)))
        assert (got is None and not every) or mass(*got) == min(every)[0]
        assert len(tried) < 90


def test_shaft_bearing_never_returns_a_part_that_fails_its_own_record(tmp_path):
    """found by tools/sweep_generators.py: 71 of 162 swept cases picked the first bearing that met the life and returned a shaft that failed static or fatigue rows."""
    import subprocess, sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "PYTHONPATH": root}
    n_ok = n_refused = 0
    for load, span, tq in ((100, 60, 30), (800, 120, 30), (3000, 250, 4)):          # each failed its record before the fix
        (tmp_path / "j.json").write_text(json.dumps({"name": "sb", "radial_load_n": load, "span_mm": span, "rpm": 1500, "required_life_h": 5000, "torque_nm": tq, "min_bore_mm": 10}))
        r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "shaft_bearing", str(tmp_path / "j.json")], cwd=str(tmp_path), env=env, capture_output=True, text=True)
        if r.returncode != 0:
            assert "bad_job" in r.stdout + r.stderr
            n_refused += 1
        else:
            assert json.load(open(tmp_path / "o" / "shaft_bearing.json"))["verified"]
            n_ok += 1
    assert n_ok + n_refused == 3


def test_shaft_key_matches_hand_calculation_and_refuses_when_nothing_fits(tmp_path):
    import subprocess, sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "PYTHONPATH": root}

    def run(req):
        (tmp_path / "j.json").write_text(json.dumps(req))
        return subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "shaft_key", str(tmp_path / "j.json")],
                              cwd=str(tmp_path), env=env, capture_output=True, text=True)
    r = run({"name": "k", "shaft_diameter_mm": 25, "torque_nm": 60, "hub_length_mm": 40})
    assert r.returncode == 0, r.stdout[-300:]
    s = json.load(open(tmp_path / "o" / "shaft_key.json"))
    assert (s["key_width_mm"], s["key_height_mm"]) == (8, 7)                 # DIN 6885-1: over 22 to 30 mm shaft
    # shortest preferred length passing shear 0.577 Sy / 2 = 106.7 MPa and crushing Sy / 2 = 185 MPa (Sy 370):
    # tau = 2 T / (d b L) -> L >= 2 * 60000 / (25 * 8 * 106.7) = 5.6 ; sigma = 4 T / (d h L) -> L >= 4 * 60000 / (25 * 7 * 185) = 7.4; 8 mm leaves 1.08, so with 1.1 times to spare -> 10 mm
    assert s["key_length_mm"] == 10
    assert s["shear_mpa"] == pytest.approx(2 * 60000 / (25 * 8 * 10)) and s["crushing_mpa"] == pytest.approx(4 * 60000 / (25 * 7 * 10))
    assert s["verified"]
    assert run({"name": "k", "shaft_diameter_mm": 25, "torque_nm": 5000, "hub_length_mm": 30}).returncode != 0
    assert run({"name": "k", "shaft_diameter_mm": 70, "torque_nm": 10, "hub_length_mm": 60}).returncode != 0


def test_shoulder_fillet_kt_matches_hand_calculation_and_stepped_shaft_passes_its_record(tmp_path):
    import subprocess, sys
    from phlasma.cad.stress_concentration import kt_shoulder_bending, kt_shoulder_bending_band, kt_shoulder_torsion
    # D/d 1.5, r/d 0.15: h/r = 1.6667, sqrt 1.29099, 2h/D = 1/3 (hand arithmetic from the published coefficients)
    s = math.sqrt(5 / 3)
    c = (0.927 + 1.149 * s - 0.086 * 5 / 3, 0.015 - 3.281 * s + 0.837 * 5 / 3, 0.847 + 1.716 * s - 0.506 * 5 / 3, -0.790 + 0.417 * s - 0.246 * 5 / 3)
    x = 1 / 3
    lo, hi = kt_shoulder_bending_band(15, 10, 1.5)
    assert lo == pytest.approx(c[0] + c[1] * x + c[2] * x ** 2 + c[3] * x ** 3, rel=1e-12) and lo == pytest.approx(1.547, abs=0.001)
    # second published coefficient set (amesweb.info / Pilkey), same arithmetic by hand
    d_ = ((0.947, 1.206, -0.131), (0.022, -3.405, 0.915), (0.869, 1.777, -0.555), (-0.810, 0.422, -0.260))
    cb = [a + b * s + cc * 5 / 3 for a, b, cc in d_]
    assert hi == pytest.approx(cb[0] + cb[1] * x + cb[2] * x ** 2 + cb[3] * x ** 3, rel=1e-12) and hi == pytest.approx(1.559, abs=0.001)
    assert kt_shoulder_bending_band(15, 10, 1.5) == (lo, hi) and hi / lo < 1.01          # the two handbook sets agree within 1 %
    from phlasma.cad.stress_concentration import kt_shoulder_bending_noda
    # Noda Table 4 grid points are reproduced exactly: D 1, d 0.7 (2h/D 0.3), r 0.05 (2r/D 0.1) -> 2.067; r 0.1 (0.2) -> 1.632
    assert kt_shoulder_bending_noda(1.0, 0.7, 0.05) == pytest.approx(2.067, abs=1e-4) and kt_shoulder_bending_noda(1.0, 0.7, 0.1) == pytest.approx(1.632, abs=1e-4)
    # at D/d 1.5, r/d 0.15 the body force value (1.618) is 3.8 % above the handbook band top (1.559) and is the one used
    assert kt_shoulder_bending_noda(15, 10, 1.5) == pytest.approx(1.618, abs=0.002) and kt_shoulder_bending(15, 10, 1.5) == kt_shoulder_bending_noda(15, 10, 1.5)
    from phlasma.cad.stress_concentration import kt_shoulder_torsion_noda, kt_shoulder_torsion_handbook
    # Noda Table 5 grid point (D 1, d 0.7, r 0.025 so 2r/D 0.05) = 1.753, and h/r 5 (D 15, d 10, r 0.5) is now answered by the Noda table although the Roark fit stops at 4
    assert kt_shoulder_torsion_noda(1.0, 0.7, 0.025) == pytest.approx(1.753, abs=1e-4)
    assert kt_shoulder_torsion(15, 10, 0.5) == pytest.approx(kt_shoulder_torsion_noda(15, 10, 0.5), rel=1e-12)
    # the handbook torsion fit and Noda agree within 5 percent where both exist (34 grid points: -4.1 to +1.7 percent)
    assert kt_shoulder_torsion_handbook(1.0, 0.6, 0.1) == pytest.approx(kt_shoulder_torsion_noda(1.0, 0.6, 0.1), rel=0.05)
    with pytest.raises(ValueError):
        kt_shoulder_bending_noda(15, 10, 0.1)              # 2r/D = 0.013, outside the table

    assert lo == pytest.approx(0.93232 * 0.15 ** -0.25759, rel=0.03)         # independent recalled fit, within 3 %
    t_ = ((0.905, 0.783, -0.075), (-0.437, -1.969, 0.553), (1.557, 1.073, -0.578), (-1.061, 0.171, 0.086))
    ct = [a + b * s + cc * 5 / 3 for a, b, cc in t_]
    assert kt_shoulder_torsion(15, 10, 1.5) == pytest.approx(ct[0] + ct[1] * x + ct[2] * x ** 2 + ct[3] * x ** 3, rel=1e-12) and kt_shoulder_torsion(15, 10, 1.5) == pytest.approx(1.299, abs=0.001)
    # Roark Table 6-1 II-2b high range (h/r 2 to 20): D 15, d 10, r 1.0 -> h/r 2.5, same hand arithmetic
    hi_ = ((1.232, 0.832, -0.008), (-3.813, 0.968, -0.260), (7.423, -4.868, 0.869), (-3.839, 3.070, -0.600))
    s2, x2 = math.sqrt(2.5), 1 / 3
    c2 = [a + b * s2 + cc * 2.5 for a, b, cc in hi_]
    assert kt_shoulder_bending_band(15, 10, 1.0)[1] == pytest.approx(c2[0] + c2[1] * x2 + c2[2] * x2 ** 2 + c2[3] * x2 ** 3, rel=1e-12)
    # the two ranges meet at h/r = 2 within 1 percent (D 30, d 20, r 2.5 vs 2.4988)
    assert kt_shoulder_bending_band(30, 20, 5 / 1.999)[1] == pytest.approx(kt_shoulder_bending_band(30, 20, 5 / 2.001)[1], rel=0.01)
    with pytest.raises(ValueError):
        kt_shoulder_bending(15, 10, 0.1)                  # h/r = 25
    with pytest.raises(ValueError):
        kt_shoulder_torsion(15, 10, 0.1)                  # h/r = 25 and 2r/D = 0.013: outside both the fit and the Noda table
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    (tmp_path / "j.json").write_text(json.dumps({"name": "st", "radial_load_n": 800, "load_position": 0.4, "span_mm": 120, "rpm": 1500, "required_life_h": 20000, "torque_nm": 4,
                                                 "min_bore_mm": 10, "body_diameter_mm": 25, "fillet_radius_mm": 2}))
    r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "shaft_bearing", str(tmp_path / "j.json")], cwd=str(tmp_path),
                       env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-300:]
    res = json.load(open(tmp_path / "o" / "shaft_bearing.json"))
    assert res["verified"] and res["body_diameter_mm"] == 25 and res["shaft_diameter_mm"] < 25


def test_screw_jack_never_returns_non_locking_screw(tmp_path):
    """Hard grid found Tr14x4 returned at 20 N / 1500 mm fixed_free with a failing self-lock row."""
    from phlasma.cad.generator_contract import run_case
    for sp in (0.5, 60):
        r = run_case("screw_jack", {"name": "j", "end_condition": "fixed_free", "load_n": 20, "stroke_mm": 1500, "speed_mm_s": sp})
        assert r[0] in ("verified", "refused"), r


def test_bearing_rating_band_uses_the_lower_maker_value():
    from phlasma.cad import shaft_bearing as SB
    assert SB.design_cr("6000") == 4750.0 and SB.design_cr("6004") == 9950.0
    assert SB.design_cr("6001") == SB.BEARINGS["6001"]["Cr"]      # no SKF value read, NSK alone
    assert all(SB.design_cr(n) <= SB.BEARINGS[n]["Cr"] for n in SB.BEARINGS)


def test_spur_gear_matches_shigley_example_14_1_and_refuses_an_impossible_load(tmp_path):
    import subprocess, sys
    from phlasma.cad.spur_gear import bending_stress, lewis_y
    # Shigley example 14-1 as worked in the lecture set: P 8 (m 3.175 mm), F 38.1, 16 teeth, Y 0.296, 1200 rpm, milled profile, AISI 1020 Sy 207 MPa, factor 3 -> Wt 1620 N, 6.93 hp
    assert lewis_y(16) == 0.296 and lewis_y(25) == pytest.approx(0.3415, abs=1e-9)
    m, F, N, n = 25.4 / 8, 38.1, 16, 1200
    V = math.pi * m * N / 1000 * n / 60
    assert V == pytest.approx(3.19, abs=0.02) and (6.1 + V) / 6.1 == pytest.approx(1.525, abs=0.01)
    wt = (207 / 3) * F * m * 0.296 / ((6.1 + V) / 6.1)
    assert wt == pytest.approx(1620, rel=0.01) and wt * V / 1000 / 0.746 == pytest.approx(6.93, rel=0.02)     # N x m/s = W, hp = W / 746
    assert bending_stress(wt, F, m, 0.296, V, 6.1) == pytest.approx(207 / 3, rel=1e-9)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def run(job, name):
        (tmp_path / (name + ".json")).write_text(json.dumps(job))
        return subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / name), "cad", "spur_gear", str(tmp_path / (name + ".json"))], cwd=str(tmp_path),
                              env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    r = run({"name": "g", "torque_nm": 20, "pinion_rpm": 600, "ratio": 3.0}, "ok")
    assert r.returncode == 0, r.stdout[-300:] + r.stderr[-300:]
    s = json.load(open(tmp_path / "ok" / "spur_gear.json"))
    assert s["verified"] and s["gear_teeth"] / s["pinion_teeth"] == pytest.approx(3.0, rel=0.03) and max(s["bending_stress_mpa"]) <= s["allowable_mpa"]
    assert 3 * math.pi * s["module_mm"] <= s["face_width_mm"] <= 5 * math.pi * s["module_mm"]
    r = run({"name": "g", "torque_nm": 5e6, "pinion_rpm": 600, "ratio": 3.0}, "bad")
    assert "no module" in (r.stdout + r.stderr)


def test_noda_comparison_script_reproduces_the_quoted_ranges():
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "tools"))
    import kt_noda_compare as K
    from phlasma.cad import stress_concentration as S
    b = K.compare(S.NODA_KT, lambda D, d, r: S.kt_shoulder_bending_band(D, d, r)[1])
    t = K.compare(S.NODA_KT_TORSION, S.kt_shoulder_torsion_handbook)
    assert len(b) == 52 and len(t) == 34
    assert b[0][0] == pytest.approx(-5.1, abs=0.05) and b[-1][0] == pytest.approx(12.6, abs=0.05)
    assert t[0][0] == pytest.approx(-4.1, abs=0.05) and t[-1][0] == pytest.approx(1.7, abs=0.05)


def test_spur_gear_contact_matches_shigley_example_14_3_and_gates_the_pick(tmp_path):
    import subprocess, sys
    from phlasma.cad.spur_gear import elastic_coefficient, contact_stress
    # Shigley example 14-3 (US units, the formulas are unit-free): steel pinion 30 Mpsi 0.292 on cast iron 14.5 Mpsi 0.211, Wt 380 lbf, F 1.5 in, Kv 1.525, dP 2 in, dG 6.25 in
    Cp = elastic_coefficient(30e6, 0.292, 14.5e6, 0.211)
    assert Cp == pytest.approx(1817, rel=0.001)
    assert contact_stress(380, 1.5, 2.0, 6.25, 1.525, Cp) == pytest.approx(72400, rel=0.002)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def run(job, name):
        (tmp_path / (name + ".json")).write_text(json.dumps(job))
        return subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / name), "cad", "spur_gear", str(tmp_path / (name + ".json"))], cwd=str(tmp_path),
                              env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    base = {"name": "g", "torque_nm": 20, "pinion_rpm": 600, "ratio": 3.0}
    s0 = json.load(open(tmp_path / "b" / "spur_gear.json")) if run(base, "b").returncode == 0 else None
    assert s0["surface_strength_mpa"] == pytest.approx(42.1 * 9.80665) and s0["surface_strength_mpa"] / s0["contact_stress_mpa"] >= 1.15 * 1.1 ** 0.5          # 1018 is held to its own hardness when nothing is given
    p0 = json.load(open(tmp_path / "p" / "spur_gear.json")) if run({**base, "yield_mpa": 370}, "p").returncode == 0 else None
    assert p0 is not None and p0["contact_stress_mpa"] is None and p0["module_mm"] < s0["module_mm"]          # a bare yield strength says nothing about the surface
    s0 = p0
    r = run({**base, "allowable_contact_mpa": 700}, "c")
    assert r.returncode == 0, r.stdout[-300:] + r.stderr[-300:]
    s = json.load(open(tmp_path / "c" / "spur_gear.json"))
    assert s["verified"] and (700 / s["contact_stress_mpa"]) ** 2 >= 3.0 - 1e-9
    assert s["module_mm"] >= s0["module_mm"]              # contact can only make the pick larger
    r = run({**base, "allowable_contact_mpa": 5}, "d")
    assert "no module" in (r.stdout + r.stderr)


def test_spur_gear_surface_strength_from_hardness_and_its_limits(tmp_path):
    import subprocess, sys
    from phlasma.cad.spur_gear import surface_strength_from_hardness as S
    assert S(240) == pytest.approx(2.22 * 240 + 200) and S(300, 2) == pytest.approx(2.41 * 300 + 237)
    assert S(240) * 0.145038 == pytest.approx(322 * 240 / 1000 + 29.1, rel=0.01)       # the US form 322 HB + 29100 psi, kpsi
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def run(job, name):
        (tmp_path / (name + ".json")).write_text(json.dumps(job))
        return subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / name), "cad", "spur_gear", str(tmp_path / (name + ".json"))], cwd=str(tmp_path),
                              env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    base = {"name": "g", "torque_nm": 20, "pinion_rpm": 600, "ratio": 3.0}
    r = run({**base, "hardness_hb": 300}, "h")
    assert r.returncode == 0, r.stdout[-300:] + r.stderr[-300:]
    s = json.load(open(tmp_path / "h" / "spur_gear.json"))
    assert s["surface_strength_mpa"] == pytest.approx(2.22 * 300 + 200) and s["verified"] and (s["surface_strength_mpa"] / s["contact_stress_mpa"]) ** 2 >= 3.0 - 1e-9
    assert "between 180 and 400" in (lambda x: x.stdout + x.stderr)(run({**base, "hardness_hb": 100}, "lo"))


def test_gear_profile_geometry_meshes_without_overlap_and_exports_both_gears(tmp_path):
    import subprocess, sys
    from shapely.geometry import Polygon
    from phlasma.cad import gear_profile as GP
    # contact ratio vs a hand calculation: m 3, 17/51 teeth, 20 deg (Shigley eq. 13-12)
    assert GP.contact_ratio(3, 17, 51) == pytest.approx(1.636, abs=0.002)
    for m, n in [(2, 17), (2, 22), (3, 12 + 5), (1, 24), (5, 40)]:
        pts = GP.tooth_outline(m, n)
        assert Polygon(pts).is_valid and min(math.dist(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))) > 1e-3
        r = m * n / 2
        ring = Polygon([(r * math.cos(t), r * math.sin(t)) for t in [2 * math.pi * k / 720 for k in range(720)]]).exterior
        # the pitch circle runs inside the tooth for pi m / 2 per tooth (zero backlash)
        inside = Polygon(pts).intersection(ring).length / n
        assert inside == pytest.approx(math.pi * m / 2, rel=0.005)
    # 17/51 meshed over one pitch: no overlap, near-zero gap
    from phlasma.cad.spur_gear import mesh_check
    mc = mesh_check(3, 17, 51)
    assert mc["max_overlap_fraction"] < 0.01
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    (tmp_path / "j.json").write_text(json.dumps({"name": "g", "torque_nm": 20, "pinion_rpm": 600, "ratio": 3.0, "hardness_hb": 300}))
    r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "spur_gear", str(tmp_path / "j.json")], cwd=str(tmp_path),
                       env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-300:] + r.stderr[-300:]
    s = json.load(open(tmp_path / "o" / "spur_gear.json"))
    assert s["verified"] and s["contact_ratio"] >= 1.2
    for f in ("pinion.dxf", "gear.dxf", "pinion.step", "gear.step"):
        assert (tmp_path / "o" / f).stat().st_size > 1000, f


def test_keyseat_kt_matches_the_peterson_values_quoted_by_two_sources():
    from phlasma.cad.stress_concentration import kt_keyseat_bending as B, kt_keyseat_torsion as T
    assert T(25, 0.5) == pytest.approx(2.62, abs=0.01) and B(25, 0.5) == pytest.approx(2.14, rel=0.04)     # r/d 0.02
    assert T(25, 0.25) > T(25, 0.5) > T(25, 1.0) and B(25, 0.25) > B(25, 1.0)                              # sharper fillet, higher factor
    with pytest.raises(ValueError):
        T(25, 0.1)


def test_shaft_slope_matches_the_closed_form_and_drives_the_pick(tmp_path):
    import subprocess, sys
    from phlasma.cad.shaft_bearing import beam_deflection, slope_limit
    F, a, L, E = 800.0, 0.4, 120.0, 207000.0
    for d in (15.0, 20.0):
        I = math.pi * d ** 4 / 64
        b = (1 - a) * L
        s1, s2, y = beam_deflection(F, a, L, E, [(0, L, d)])
        assert s1 == pytest.approx(F * b * (L * L - b * b) / (6 * L * E * I), rel=1e-4)
        assert s2 == pytest.approx(F * a * L * (L * L - (a * L) ** 2) / (6 * L * E * I), rel=1e-4)
        assert y == pytest.approx(F * (a * L) ** 2 * b ** 2 / (3 * E * I * L), rel=1e-3)
    # a stiffer middle section lowers the slope; a thinner one raises it
    assert beam_deflection(F, a, L, E, [(0, 10, 15), (10, 110, 25), (110, 120, 15)])[0] < beam_deflection(F, a, L, E, [(0, L, 15)])[0]
    assert slope_limit() == 0.001
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    job = {"name": "sb", "radial_load_n": 800, "load_position": 0.4, "span_mm": 120, "rpm": 1500, "required_life_h": 20000, "torque_nm": 4, "min_bore_mm": 10}
    (tmp_path / "j.json").write_text(json.dumps(job))
    r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / "o"), "cad", "shaft_bearing", str(tmp_path / "j.json")], cwd=str(tmp_path), env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-300:] + r.stderr[-300:]
    s = json.load(open(tmp_path / "o" / "shaft_bearing.json"))
    # the 15 mm rod of the 6002 slopes 1.43e-3 rad at the left bearing, over 1e-3: the pick moves to the 17 mm bore
    assert s["bearing"] == "6003" and max(s["slope_rad"]) <= 0.001 and s["verified"]


def test_pour_plan_matches_hand_calculations_and_fails_bad_plans(tmp_path):
    import subprocess, sys
    from phlasma.cad.pour_plan import equivalent_age_h, demold_time_h, vent_backpressure_pa
    # Arrhenius equivalent age: at the reference temperature the age is the clock time; 10 C colder with Ea 40 kJ/mol is slower by exp(Ea/R (1/283.15 - 1/293.15))
    assert equivalent_age_h(10, 16.7) == pytest.approx(10.0)
    assert equivalent_age_h(1, 20) / equivalent_age_h(1, 10) == pytest.approx(math.exp(40000 / 8.314 * (1 / 283.15 - 1 / 293.15)), rel=1e-9)
    assert demold_time_h(16.7) == pytest.approx(16.0) and demold_time_h(30) < 16.0 < demold_time_h(10)
    # 3 L/min through one 20 mm hole: Q = 5e-5 m3/s, A = 3.1416e-4 m2, v = Q/(Cd A) = 0.265 m/s, dp = 0.6 x v^2 = 0.0422 Pa
    assert vent_backpressure_pa(3.0, math.pi * 100) == pytest.approx(0.6 * (5e-5 / (0.6 * math.pi * 1e-4)) ** 2, rel=1e-9)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    base = {"name": "p", "cavity_volume_l": 18.24, "fill_height_mm": 489, "pour_rate_l_min": 3.0, "mix_pot_life_min": 30, "vent_diameters_mm": [20, 20], "cure_temperature_c": 20, "demold_after_h": 18}

    def run(job, name):
        (tmp_path / (name + ".json")).write_text(json.dumps(job))
        r = subprocess.run([sys.executable, "-m", "phlasma", "--out", str(tmp_path / name), "cad", "pour_plan", str(tmp_path / (name + ".json"))], cwd=str(tmp_path),
                           env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
        return r, (json.load(open(tmp_path / name / "pour_plan.json")) if (tmp_path / name / "pour_plan.json").exists() else None)
    r, s = run(base, "ok")
    assert r.returncode == 0 and s["plan_passes"] and s["fill_time_min"] == pytest.approx(18.24 / 3.0)
    assert s["rise_rate_m_h"] == pytest.approx(0.489 / (18.24 / 3.0 / 60.0))
    for bad in ({"mix_pot_life_min": 8}, {"vent_diameters_mm": [0.3]}, {"cure_temperature_c": 5}, {"demold_after_h": 10}):
        assert run({**base, **bad}, "bad")[1]["plan_passes"] is False, bad
    assert "needs vents" in (lambda x: x[0].stdout + x[0].stderr)(run({k: v for k, v in base.items() if k != "vent_diameters_mm"}, "nv"))


def test_a_generator_whose_drawing_fails_says_so(tmp_path, monkeypatch):
    """The clamp's frame drawing used to fail (or lose its position callout) with the run still reported as clean."""
    pytest.importorskip("OCP")
    pytest.importorskip("skfem")
    pytest.importorskip("pyamg")
    from phlasma.cad import clamp as CL, drawing as DR
    req = {"name": "c_clamp", "opening_mm": 60, "throat_mm": 40, "force_n": 1500, "hand_torque_nm": 4}
    r = CL.clamp(req, str(tmp_path / "a"), lambda *a, **k: None)
    assert r["checks"]["drawings_written"]["pass"] and "4.9" in open(tmp_path / "a" / "frame.svg").read()

    def broken(*a, **k):
        raise ValueError("no projection")
    monkeypatch.setattr(DR, "sheet", broken)
    r = CL.clamp(req, str(tmp_path / "b"), lambda *a, **k: None)
    assert not r["checks"]["drawings_written"]["pass"] and "no projection" in r["checks"]["drawings_written"]["errors"]["frame"]


def test_clamp_frame_repeated_use_follows_the_published_6061_curve():
    """G. T. Yahr, ORNL, "Fatigue design curves for 6061-T6 aluminum", table 1, zero mean stress (https://digital.library.unt.edu/ark:/67531/metadc1385799/)"""
    from phlasma.cad import clamp as C, design as DS, lifecycle as LC
    for n, mpa in ((1e4, 120.66), (2e4, 99.46), (5e4, 80.64), (1e5, 71.15), (1e6, 55.50), (1e8, 48.99)):
        assert C.frame_repeats("6061_T6", n)[0] == pytest.approx(mpa, rel=0.01)
    req = {"opening_mm": 80, "throat_mm": 60, "force_n": 2000, "hand_torque_nm": 5}
    design, man, *_ = C.build_jobs(req, C.screw_for(req))
    a, t, F, T = 27.5, 16.0, 2000.0, 60.0
    mech, _ = DS.build_design(design, {"a": a, "t": t})
    row = next(r for r in LC.eval_formulas(man["stages"]["formulas"], mech._design_names) if r["name"].startswith("frame, 0 to"))
    peak = F / (a * t) + C.K_CORNER * 6 * F * (T + a / 2) / (t * a * a)
    assert peak == pytest.approx(123.8, abs=0.3)
    assert row["value"] == pytest.approx(99.46 * (1 - (peak / 2 / 290) ** 2) / (peak / 2), rel=0.01) and row["limit"] == 1.0 and row["pass"]
    worn = C.build_jobs({**req, "tighten_cycles": 1e7}, C.screw_for(req))[1]
    assert not next(r for r in LC.eval_formulas(worn["stages"]["formulas"], mech._design_names) if r["name"].startswith("frame, 0 to"))["pass"]          # used ten million times, this frame would crack
    s, su, n, p, _ = C.frame_repeats("1018_cold_drawn", 1e6, 20.0)
    assert (su, n, p) == (440.0, 1.5, 1) and 100 < s < 220 * 0.82          # 0.5 Sut, less the machined surface and the size
