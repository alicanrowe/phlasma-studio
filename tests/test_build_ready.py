"""build_ready: every rule fails on its planted fault and passes once that fault is fixed. The faults are miniatures of ones found on a real machine on 1 Jan 2027
(invented sizes, no private geometry). Simulation only, nothing built."""
import json

import numpy as np
import pytest

mf = pytest.importorskip("manifold3d")
from phlasma.cad import build_ready as B
from phlasma.cad.build_ready import Assembly, Part, run
from phlasma.core.jobs import BadJob

X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)


def box(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def cyl(p, d, r, L, r0=0):
    return B.tube(p, d, r0, r, L, 64)


def cap(p, d, m, L):
    """cap screw, head seat at p, shank along d, drawn at the tap radius like most CAD does"""
    r = {3: 1.25, 4: 1.65, 5: 2.1, 6: 2.5}[m]
    p, d = np.array(p, float), np.array(d, float)
    return cyl(p, d, r, L) + cyl(p, -d, 0.85 * m, m)


def P(name, kind, man, **k):
    return Part(name, kind, man=man, **k)


def check(asm, rule, word=None):
    r = run(asm, [rule])["rules"][rule]
    if word is None:
        assert r["status"] == "PASS", (r["findings"], r.get("why"))
        assert r["checked"] > 0
    else:
        assert r["status"] == "FAIL"
        assert any(word in f["msg"] for f in r["findings"]), r["findings"]
    return r


def plates(holes=True, top_d=3.4, tap=2.5, m=3, L=10, gap=0.0, depth=None, head_hole=None, x=0.0, **kw):
    """a 6 mm plate screwed down onto a 20 mm block"""
    top, low = box(-30, 30, -20, 20, 20 + gap, 26 + gap), box(-30, 30, -20, 20, 0, 20)
    if holes:
        top -= cyl((x, 0, 10), Z, (head_hole or top_d) / 2, 30)
        low -= cyl((x, 0, 20 - (depth or 19)), Z, tap / 2, 30)
    return [P("plate", "made", top, **kw), P("block", "made", low), P("screw", "fastener", cap((x, 0, 26 + gap), (0, 0, -1), m, L), m=m)]


def test_cylinders_from_a_mesh():
    c = B.mesh_cylinders(*(lambda p: (p.V, p.F))(P("a", "made", box(0, 20, 0, 20, 0, 5) - cyl((5, 5, -1), Z, 2, 9) + cyl((14, 14, 4), Z, 3, 6))))
    hole = [x for x in c if x[3]]
    pin = [x for x in c if not x[3]]
    assert len(hole) == len(pin) == 1
    assert hole[0][2] == pytest.approx(2, abs=0.01) and hole[0][4] == pytest.approx(5)
    assert pin[0][2] == pytest.approx(3, abs=0.01) and pin[0][4] == pytest.approx(5)


def test_rule_1_belt_clamp_with_no_screw():
    ps = plates()
    clamp = box(15, 27, -10, 10, 26, 34)
    check(Assembly(ps + [P("belt clamp", "printed", clamp)]), 1, "no joint")
    ps = plates()
    ps[0] = P("plate", "made", ps[0].man - cyl((21, 0, 19), Z, 1.25, 9))
    fixed = [P("belt clamp", "printed", clamp - cyl((21, 0, 20), Z, 1.7, 20)), P("clamp screw", "fastener", cap((21, 0, 34), (0, 0, -1), 3, 13), m=3)]
    check(Assembly(ps + fixed), 1)


def test_rule_1_declared_joints_are_measured():
    bond = [{"a": "pad", "b": "block", "type": "bond", "note": "silicone, step 4"}]
    far, near = box(-5, 5, -5, 5, 30, 32), box(-5, 5, -5, 5, 26, 28)
    check(Assembly(plates() + [P("pad", "bought", far)], joints=[{**bond[0], "b": "plate"}]), 1, "mm apart")
    check(Assembly(plates() + [P("pad", "bought", near)], joints=[{**bond[0], "b": "plate"}]), 1)
    with pytest.raises(BadJob):
        Assembly(plates(), joints=[{"a": "plate", "b": "block", "type": "bond"}])          # no note: how is it held?


def rail(holes):
    pat = [{"name": "rail", "holes": [[x, 0, 0] for x in (-25, 0, 25)], "out": [0, 0, -1], "dia": 3, "type": "through"}]
    base = box(-40, 40, -20, 20, -6, 0)
    for x in (-25, 0, 25) if holes else ():
        base -= cyl((x, 0, -7), Z, 1.25, 9)
    return [P("base", "made", base), P("rail", "bought", box(-40, 40, -6, 6, 0, 8), patterns=pat)]


def test_rule_2_rail_without_holes_in_the_plate():
    r = check(Assembly(rail(False)), 2, "3 of 3")
    assert r["findings"][0]["at"] == [-25, 0, 0]
    check(Assembly(rail(True)), 2)


def test_rule_2_modelled_hole_opens_onto_solid_metal():
    ps = plates(holes=False)[:2]
    br = box(0, 20, -5, 5, 26, 30) - cyl((10, 0, 25), Z, 1.7, 9)
    check(Assembly(ps + [P("bracket", "printed", br)]), 2, "no partner hole")
    ps[0] = P("plate", "made", ps[0].man - cyl((10, 0, 19), Z, 1.25, 9))
    ps[1] = P("block", "made", ps[1].man - cyl((10, 0, 9), Z, 1.25, 19))
    check(Assembly(ps + [P("bracket", "printed", br)]), 2)


def arm(x, extra):
    a = box(x, x + 12, -20, 60, 0, 40) - cyl((x - 1, 0, 20), X, 8, 20)
    for z in (4, 36) if extra else ():
        a -= cyl((x - 1, 30, z), X, 2.75, 20)
    return a


def test_rule_3_two_arms_one_file(tmp_path):
    import trimesh

    def write(p, name):
        trimesh.Trimesh(p.V, p.F).export(tmp_path / name)
    L, R = P("left arm", "made", arm(-50, False), file="arm.stl"), P("right arm", "made", arm(50, True), file="arm.stl")
    write(L, "arm.stl")
    write(R, "right.stl")
    check(Assembly([L, R], base=str(tmp_path)), 3, "not the same part")
    R.file = "right.stl"
    check(Assembly([L, R], base=str(tmp_path)), 3)
    check(Assembly([L, R], base=str(tmp_path), files=["arm.stl", "right.stl", "old.stl"]), 3, "no part in the model")
    L.file = None
    check(Assembly([L, R], base=str(tmp_path)), 3, "has no file")


def test_rule_3_mirror_image_is_another_part(tmp_path):
    a = box(0, 40, 0, 20, 0, 5) + box(0, 10, 0, 20, 5, 15) + box(0, 10, 0, 6, 15, 22)
    b = a.mirror((0, 1, 0)).translate((100, 0, 0))
    c = a.rotate((0, 0, 90)).translate((100, 0, 0))
    V = lambda m: (lambda p: (p.V, p.F))(P("x", "made", m))
    assert "mirrored" in B.same_shape(V(a), V(b))
    assert B.same_shape(V(a), V(c)) is None


def test_rule_3_cut_file_misses_four_holes(tmp_path):
    import ezdxf
    for name, holes in (("old.dxf", 0), ("new.dxf", 1)):
        d = ezdxf.new()
        d.modelspace().add_lwpolyline([(0, 0), (80, 0), (80, 40), (0, 40)], close=True)
        d.modelspace().add_circle((20, 20), 8)
        for z in (4, 36) if holes else ():
            d.modelspace().add_circle((50, z), 2.75)
        d.saveas(tmp_path / name)
    p = P("right arm", "made", arm(0, True), file="old.dxf", process="laser", t=12)
    check(Assembly([p], base=str(tmp_path)), 3, "holes differ")
    p.file = "new.dxf"
    check(Assembly([p], base=str(tmp_path)), 3)


def tie(d, L=26.0):
    """a tie rod through a back plate (nut) into a front flange"""
    back, front = box(-20, 20, -20, 20, 0, 8) - cyl((0, 0, -1), Z, 3.2, 12), box(-20, 20, -20, 20, 18, 26) - cyl((0, 0, 17), Z, d / 2, 12)
    return [P("back", "made", back), P("flange", "made", front), P("spacer", "made", cyl((0, 0, 8), Z, 12, 10, 3.3)), P("rod", "fastener", cyl((0, 0, -6), Z, 3.0, L + 6), type="rod", m=6),
            P("nut", "fastener", mf.Manifold.cylinder(5, 5.7, 5.7, 6).translate((0, 0, -5)) - cyl((0, 0, -6), Z, 3.02, 8), type="nut", m=6)]


def test_rule_4_tie_rod_in_a_clearance_hole():
    check(Assembly(tie(6.0)), 4, "M6 needs 4.92")
    check(Assembly(tie(5.0)), 4)


FAULTS = {"head over air": (dict(head_hole=6), "nothing solid under it"), "under 1 d": (dict(L=8.5), "under 1 d"), "bottoms": (dict(L=12, depth=5), "bottoms out"),
          "no thread": (dict(tap=3.4), "no thread and no nut"), "no hole": (dict(holes=False), "runs through solid"), "hole too small": (dict(top_d=3.0), "neither a clearance"),
          "3 mm gap under a wedge": (dict(gap=3.0, L=13), "open gap of 3.0"), "two taps": (dict(top_d=2.5), "two parts at once")}


@pytest.mark.parametrize("k", FAULTS)
def test_rule_4_screw_faults(k):
    kw, word = FAULTS[k]
    check(Assembly(plates(**kw)), 4, word)


def test_rule_4_good_screw():
    check(Assembly(plates()), 4)


def test_rule_4_way_in_tool_and_neighbours():
    roof = P("roof", "made", box(-30, 30, -20, 20, 34, 40))
    check(Assembly(plates() + [roof]), 4, "no straight way in")
    shelf = P("shelf", "made", box(-30, 30, -20, 20, 43, 48))                              # the screw goes in, no key does
    check(Assembly(plates() + [shelf]), 4, "no hex key")
    check(Assembly(plates() + [P("shelf", "made", box(4, 30, -20, 20, 40, 48))]), 4)
    order = [{"step": "1", "add": ["block", "plate", "screw"]}, {"step": "2", "add": ["roof"]}]
    check(Assembly(plates() + [roof], build_order=order), 4)                               # fitted after the screw: fine
    check(Assembly(plates() + [P("cross screw", "fastener", cap((30, 0, 23), (-1, 0, 0), 3, 32), m=3)]), 4, "hits fastener")


def test_rule_4_nut_room():
    def nut(wall):
        ps = [P("a", "made", box(-20, 20, -20, 20, 0, 5) - cyl((0, 0, -1), Z, 1.7, 9)), P("b", "made", box(-20, 20, -20, 20, 5, 10) - cyl((0, 0, 4), Z, 1.7, 9) + wall),
              P("bolt", "fastener", cap((0, 0, 0), Z, 3, 14), m=3), P("nut", "fastener", mf.Manifold.cylinder(2.4, 3.1, 3.1, 6).translate((0, 0, 10)) - cyl((0, 0, 9), Z, 1.26, 5), type="nut", m=3)]
        return Assembly(ps)
    check(nut(box(2, 8, -20, 20, 9, 30)), 4, "no room for the nut")
    check(nut(box(12, 20, -20, 20, 9, 30)), 4)


def drum(collars):
    """a drum with an 8.1 bore turning on a fixed 8 mm axle"""
    ps = [P("frame", "made", box(-40, -30, -20, 20, -20, 20)), P("axle", "made", cyl((-30, 0, 0), X, 4, 60)), P("drum", "made", cyl((-10, 0, 0), X, 15, 20, 4.05))]
    ps += [P(f"collar {i}", "fastener", cyl((x, 0, 0), X, 8, 5, 3.99), type="collar") for i, x in enumerate((-15.5, 10.5)[:collars])]
    return Assembly(ps, rotating=[{"name": "drum", "ids": ["drum"], "axis": X}])


def test_rule_5_drum_slides_off_its_axle():
    r = check(drum(1), 5, "no stop")
    assert len(r["findings"]) == 1 and "(1.00" in r["findings"][0]["msg"]                 # held by the collar one way only
    check(drum(2), 5)


def test_rule_6_bearing_trapped_between_flange_and_journal():
    brg = P("6201", "bought", cyl((0, 0, 0), X, 16, 10, 6.05))
    shaft = cyl((-11, 0, 0), X, 18, 11) + cyl((-1, 0, 0), X, 6, 16)
    check(Assembly([brg, P("shaft", "made", shaft + cyl((14, 0, 0), X, 7, 50))]), 6, "trapped")
    check(Assembly([brg, P("shaft", "made", shaft + cyl((14, 0, 0), X, 6, 50))]), 6)


def core(d, L=25.0, n=4):
    ps = [P("core", "made", cyl((0, 0, 0), Z, d / 2, L, 10), process="cnc", tol={"shaft": [-0.1, 0]})]
    ps += [P(f"disc {i}", "made", cyl((0, 0, i * 6.35), Z, 50, 6.3, 34.0), process="laser", t=6.35) for i in range(n)]
    return ps


def test_rule_7_core_as_big_as_its_bore():
    check(Assembly(core(68.0)), 7, "worst-case")
    check(Assembly(core(67.7)), 7)


def test_rule_8_core_longer_than_the_stack():
    def stack(L):
        top = max(L, 4 * 6.35 - 0.05)
        return Assembly(core(67.7, L) + [P("rear", "made", cyl((0, 0, -8), Z, 50, 8)), P("front", "made", cyl((0, 0, top), Z, 50, 8))])
    check(stack(26.0), 8, "loose")
    check(stack(25.2), 8)


def test_rule_9_spring_falls_through_the_plate():
    def seat(hole):
        return Assembly([P("low", "made", box(-20, 20, -20, 20, -6, 0)), P("bed", "made", box(-20, 20, -20, 20, 20, 26) - cyl((0, 0, 19), Z, hole / 2, 9)),
                         P("spring", "bought", cyl((0, 0, 0.05), Z, 6.5, 19.9, 5.3), role="spring")])
    check(seat(15.2), 9, "falls through")
    check(seat(4.5), 9)


def test_rule_10_bearing_housing_with_a_rod_bore():
    cav = [{"part": "housing", "item": "LM8UU", "d": 15, "L": 24, "source": "test"}]
    check(Assembly([P("housing", "printed", cyl((0, 0, 0), Z, 12, 24, 4.05))], cavities=cav), 10, "largest bore here is 8.10")
    check(Assembly([P("housing", "printed", cyl((0, 0, 0), Z, 12, 24, 7.6))], cavities=cav), 10)
    v = {"size": [228, 68, 38.8], "source": "test"}
    check(Assembly([P("supply", "bought", box(0, 244, 0, 68, 0, 38.8), vendor=v)]), 10, "vendor")
    check(Assembly([P("supply", "bought", box(0, 228, 0, 68, 0, 38.8), vendor=v)]), 10)


def test_rule_11_solid_manifold():
    body, ports = box(0, 100, 0, 16, 0, 16), [[0.5, 8, 8], [50, 8, 0.5]]
    check(Assembly([P("manifold", "printed", body, fluid={"ports": ports})]), 11, "body is solid")
    dead = body - cyl((-1, 8, 8), X, 2.5, 30) - cyl((50, 8, -1), Z, 1.5, 9)
    check(Assembly([P("manifold", "printed", dead, fluid={"ports": ports})]), 11, "no open path")
    check(Assembly([P("manifold", "printed", body - cyl((-1, 8, 8), X, 2.5, 80) - cyl((50, 8, -1), Z, 1.5, 9), fluid={"ports": ports})]), 11)


def test_rule_12_narrow_rib_and_bends_without_relief():
    def rib(w):
        return Assembly([P("carrier", "made", box(0, 100, 0, 60, 0, 12) - box(10, 48, 10, 50, -1, 13) - box(48 + w, 90, 10, 50, -1, 13), process="laser", t=12, min_bridge=4.83)])
    r = check(rib(4.0), 12, "under 4.83")
    assert r["findings"][0]["bridges"][0][0] == pytest.approx(4.0, abs=0.02)
    check(rib(5.5), 12)

    def pan(n):
        o = [[n, 0], [100 - n, 0], [100 - n, n], [100, n], [100, 60], [0, 60], [0, n], [n, n]]
        b = {"lines": [[[n, 10], [100 - n, 10]], [[10, n], [10, 60]]], "r": 2.0, "k": 0.36, "outline": o}
        return Assembly([P("pan", "made", box(0, 80, 0, 50, 0, 1.2), process="laser", t=1.2, bends=b)])
    check(pan(9.4), 12, "no relief")
    check(pan(12.5), 12)


def test_rule_13_block_between_two_fitted_posts():
    ps = [P("base", "made", box(-50, 50, -20, 20, -6, 0)), P("left", "made", box(-40, -30, -20, 20, 0, 100)), P("right", "made", box(30, 40, -20, 20, 0, 100) - box(29, 41, -6, 6, 40, 60)),
          P("nut block", "printed", box(-30, 45, -5, 5, 41, 59)), P("cover", "made", box(-29, 29, -19, -15, 0, 100))]
    bad = [{"step": "1", "add": ["base", "left", "right", "cover"]}, {"step": "2", "add": ["nut block"]}]
    shut = box(30, 40, -20, 20, 0, 100)
    ps2 = ps[:2] + [P("right", "made", shut - box(29, 41, -6, 6, 40, 60)), ps[3], ps[4]]
    ps2[3] = P("nut block", "printed", box(-30, 45, -5, 5, 41, 59) + box(-29, 29, 5, 19, 41, 59) + box(41, 46, -18, 18, 41, 59))
    check(Assembly(ps2, build_order=bad), 13, "no straight way in")
    good = [{"step": "1", "add": ["base", "left", "nut block"]}, {"step": "2", "add": ["cover"]}]
    ps3 = ps2[:2] + [P("right", "made", box(30, 40, -20, 20, 0, 100) - box(29, 41, -6, 6, 40, 101)), ps2[3], ps2[4]]
    ps3[3] = P("nut block", "printed", box(-30, 45, -5, 5, 41, 59))
    check(Assembly(ps3, build_order=good + [{"step": "3", "add": ["re:^right$"]}]), 13)
    check(Assembly(ps3, build_order=good), 13, "no build step")


def test_rule_13_bench_subassembly():
    ps = [P("base", "made", box(-50, 50, -20, 20, -6, 0)), P("pin", "made", box(-5, 5, -5, 5, 0, 20)), P("sleeve", "made", box(-9, 9, -9, 9, 0, 20) - box(-5, 5, -5, 5, -1, 21)), P("lid", "made", box(-9, 9, -9, 9, 20, 24))]
    order = [{"step": "1", "space": "bench", "add": ["sleeve", "lid"]}, {"step": "2", "add": ["base", "pin"]}, {"step": "3", "join": "bench"}]
    check(Assembly(ps, build_order=order), 13)
    check(Assembly(ps, build_order=order[:2]), 13, "never joined")


def tongue(leg, **k):
    ps = [P("base", "made", box(-50, 50, -100, 100, -6, 0)), P("tongue", "made", box(-20, 20, 40, 60, 30, 36), group="table"), P("chisel", "bought", box(-5, 5, -30, 20, 28, 40), group="drum")]
    return Assembly(ps, moves=[{"name": "to the back pose", "legs": leg}], **k)


def test_rule_14_collision_between_two_clear_poses():
    r = check(tongue([{"groups": ["table"], "by": [0, -100, 0]}]), 14, "hits chisel after 20.0 of 100.0")
    assert r["findings"][0]["with"] == "chisel"
    up = [{"groups": ["drum"], "by": [0, 0, 12]}, {"groups": ["table"], "by": [0, -40, 0]}]
    check(tongue(up + [{"groups": ["drum"], "by": [0, 0, -2]}]), 14)
    check(tongue(up + [{"groups": ["drum"], "by": [0, 0, -9]}]), 14, "leg 3: hits tongue after 4.0 of 9.0")      # legs start where the last one ended
    turn = [{"groups": ["drum"], "rot": {"axis": X, "point": [0, -30, 34], "deg": 40}}]
    check(tongue(turn), 14)


def test_rule_14_rubbing_faces():
    def wheel(gap):
        return Assembly([P("plate", "made", box(-30, 30, -30, 30, 0, 6)), P("wheel", "made", cyl((0, 0, 6 + gap), Z, 20, 6) - box(5, 15, -3, 3, 0, 20), group="w")],
                        moves=[{"name": "index", "legs": [{"groups": ["w"], "rot": {"axis": Z, "point": [0, 0, 0], "deg": 60}}]}])
    check(wheel(0.0), 14, "they rub")
    assert check(wheel(0.3), 14)["listed"][0]["gap_mm"] == pytest.approx(0.3, abs=0.01)


def test_rule_15_collar_count():
    bom = [{"item": "8 mm collar", "qty": 2, "match": "^collar"}]
    a = drum(1)
    a.bom = bom
    check(a, 15, "BOM 2, model 1")
    b = drum(2)
    b.bom = bom
    check(b, 15)
    b.bom = []
    check(b, 15, "no BOM row")


def test_rule_16_overlap_hidden_by_a_name_prefix():
    a, b = P("camera|housing", "printed", box(0, 40, 0, 40, 0, 40)), P("camera|bracket", "printed", box(30, 60, 10, 20, 10, 20))
    check(Assembly([a, b]), 16, "overlap of 1000")
    check(Assembly([a, b], exempt=[{"a": "camera|", "b": "camera|", "volume": 1000, "reason": "same camera"}]), 16, "not a pattern")
    ex = {"a": "camera|housing", "b": "camera|bracket", "volume": 1000, "reason": "one print, glued in CAD"}
    check(Assembly([a, b], exempt=[ex]), 16)
    check(Assembly([a, b], exempt=[{**ex, "volume": 20}]), 16, "was expected")
    check(Assembly([a, P("camera|bracket", "printed", box(40, 60, 10, 20, 10, 20))]), 16)
    with pytest.raises(BadJob):
        P("camera|housing", "printed", box(0, 1, 0, 1, 0, 1), unit="camera")               # one unit name would hide the overlap


def test_rule_16_threads_need_no_exemption():
    check(Assembly(plates()), 16)
    ps = plates()
    ps[2] = P("screw", "fastener", cyl((0, 0, 26), (0, 0, -1), 1.5, 10) + cyl((0, 0, 26), Z, 2.75, 3), m=3)      # drawn at the major diameter
    check(Assembly(ps), 16)


def test_no_data_is_not_a_pass():
    rep = run(Assembly(plates()))
    assert not rep["ready"] and 15 in rep["not_checked"] and 13 in rep["not_checked"]
    with pytest.raises(BadJob):
        run(Assembly(plates(), not_applicable={"15": " "}))


def test_manifest_round_trip_and_verb(tmp_path):
    from phlasma.cad.verbs import VERBS
    a = Assembly(plates(top_d=3.0), name="demo", bom=[{"item": "M3 x 10", "qty": 1, "match": "^screw$"}], not_applicable={"11": "no fluid", "5": "nothing turns", "14": "nothing moves"})
    job = json.load(open(B.save(a, str(tmp_path / "m"))))
    job["_dir"] = str(tmp_path / "m")
    r = VERBS["build_ready"](job, str(tmp_path), lambda *a, **k: None)
    assert r["metrics"]["solids"] == 3 and 4 in r["metrics"]["failed_rules"]
    assert json.load(open(r["outputs"]["report"]))["rules"]["15"]["status"] == "PASS"
    assert "NOT READY" in open(r["outputs"]["text"]).read()


def test_folder_of_stls_loads(tmp_path):
    import trimesh
    (tmp_path / "f").mkdir()
    for p in plates()[:2]:
        trimesh.Trimesh(p.V, p.F).export(tmp_path / "f" / f"{p.name}.stl")
    a = B.load({"folder": "f", "not_applicable": {}}, str(tmp_path))
    assert sorted(a.by) == ["block", "plate"]
    assert run(a, [3])["rules"][3]["status"] == "PASS"
    assert run(a, [1])["rules"][1]["status"] == "FAIL"                                     # the screw is not in the folder
