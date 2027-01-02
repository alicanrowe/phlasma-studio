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


def test_cylinders_from_a_cad_solid_with_rounded_corners():
    """a rounded corner is no pin and no hole; leaving it out must not give the next hole some other face's area (holes behind it got lost on a real part)"""
    bd = pytest.importorskip("build123d")
    b = bd.Box(60, 40, 10)
    b = bd.fillet(b.edges().filter_by(bd.Axis.Z), 8)
    want = []
    for i, (x, r) in enumerate([(-20, 4.0), (-8, 1.25), (4, 2.25), (16, 2.25)]):
        b -= bd.Pos(x, 0, 0) * bd.Cylinder(r, 30)
        want.append((x, r))
    got = B.brep_cylinders(b)
    assert sorted((round(float(c[0][0]), 3), round(c[2], 3)) for c in got) == sorted(want)
    assert all(c[3] and c[4] == pytest.approx(10) for c in got)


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


def test_rule_3_hole_that_is_reamed_after_cutting(tmp_path):
    import ezdxf
    d = ezdxf.new()
    d.modelspace().add_lwpolyline([(0, 0), (80, 0), (80, 40), (0, 40)], close=True)
    d.modelspace().add_circle((20, 20), 7.8)
    for z in (4, 36):
        d.modelspace().add_circle((50, z), 2.75)
    d.saveas(tmp_path / "small.dxf")
    p = lambda ream: Assembly([P("right arm", "made", arm(0, True), file="small.dxf", process="laser", t=12, ream=ream)], base=str(tmp_path))
    check(p(None), 3, "holes differ")                           # 15.6 in the file, 16 in the model, and nobody says it is reamed
    check(p([[15.6, 16.0]]), 3)
    check(p([[15.6, 16.5]]), 3, "holes differ")                 # opened to the wrong size
    check(p([[15.0, 16.0]]), 3, "not in the file")
    with pytest.raises(BadJob):
        check(p([[16.0, 15.6]]), 3)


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


# ------------------------------------------------------------------ joints that no screw makes
def seat(z, **j):
    """a block over a plate with a lid above it"""
    ps = [P("plate", "made", box(-20, 20, -20, 20, -6, 0)), P("pad", "bought", box(-5, 5, -5, 5, z, z + 5)), P("lid", "made", box(-20, 20, -20, 20, 5, 9))]
    return Assembly(ps, joints=[{"a": "pad", "b": "plate", **j}, {"a": "lid", "b": "pad", "type": "bond", "note": "test"}])


def test_gravity_and_clamped_seats_need_a_reason_and_are_measured():
    with pytest.raises(BadJob):
        run(seat(0, type="gravity"), [1])
    check(seat(0, type="gravity", note="lies in the tray"), 1)
    check(seat(0.1, type="clamped", note="between plate and lid"), 1)
    floats = [P("plate", "made", box(-20, 20, -20, 20, -6, 0)), P("pad", "bought", box(20.05, 30, -5, 5, -5, 0))]              # beside the plate, nothing below it
    check(Assembly(floats, joints=[{"a": "pad", "b": "plate", "type": "gravity", "note": "lies on it"}]), 1, "the way down is free")
    check(Assembly([P("plate", "made", box(-20, 20, -20, 20, -6, 0)), P("pad", "bought", box(-5, 5, -5, 5, 0, 5))], joints=[{"a": "pad", "b": "plate", "type": "clamped", "note": "squeezed"}]), 1, "declared clamped")


def test_gravity_seat_does_not_hold_a_rotating_part():
    a = Assembly([P("disc", "made", cyl((0, 0, 0), Z, 20, 5), group="w"), P("weight", "bought", box(-3, 3, -3, 3, 5, 9), group="w")], joints=[{"a": "weight", "b": "disc", "type": "gravity", "note": "lies there"}],
                 rotating=[{"name": "wheel", "ids": ["weight"], "axis": Z}])
    check(a, 5, "no stop")


def test_declared_thread_needs_a_round_seat():
    def port(d, long=8):
        return Assembly([P("block", "made", box(-10, 10, -10, 10, 0, 20) - cyl((0, 0, 20 - long), Z, d / 2, 30)), P("barb", "bought", cyl((0, 0, 20 - long + 0.5), Z, 4.5, long + 8))], joints=[{"a": "barb", "b": "block", "type": "thread", "note": "10-32, tapped"}])
    check(port(9.0), 1)
    check(port(12.0), 1, "declared thread")


def test_press_in_part_whose_maker_names_only_the_hole():
    def fit(tol, **j):
        return Assembly([P("wedge", "printed", box(-10, 10, -10, 10, 0, 20) - cyl((0, 0, -1), Z, 4.0, 30), tol={"hole": tol}), P("plunger", "bought", cyl((0, 0, 1), Z, 3.99, 16))], joints=[{"a": "plunger", "b": "wedge", "type": "press", "note": "press in", **j}])
    maker = {"hole": [8.0, 8.015], "source": "maker's page"}
    check(fit([0, 0.015]), 1, "loose")
    check(fit([0, 0.015], **maker), 1)
    check(fit([-0.2, 0.2], **maker), 1, "the maker asks for")                       # a printed hole that nobody reams
    with pytest.raises(BadJob):
        run(fit([0, 0.015], hole=[8.0, 8.015]), [1])


def test_same_fault_on_twenty_parts_is_one_finding_with_every_place():
    r = check(Assembly([P("plate", "made", box(-200, 200, -20, 20, -6, 0), ground=True)] + [Part("foot", "bought", man=box(20 * i, 20 * i + 9, 30, 39, 0, 9), id=f"foot #{i}") for i in range(8)]), 1, "no joint")
    f = [f for f in r["findings"] if f["part"].startswith("foot")]
    assert len(f) == 1 and f[0]["n"] == 8 and len(f[0]["more"]) == 7


# ------------------------------------------------------------------ 4, 7, 8, 12, 13, 15: fewer false alarms, same faults
def test_rule_4_gap_carried_by_a_washer():
    ps = plates(gap=1.0, L=12)
    check(Assembly(ps), 4, "open gap of 1.00")
    r = check(Assembly(ps + [P("shim", "bought", cyl((0, 0, 20), Z, 7, 1.0, 1.7))]), 4)
    assert not any("open gap" in f["msg"] for f in r["findings"])


def test_rule_7_heat_set_insert_forms_its_own_hole():
    def ins(**j):
        return Assembly([P("print", "printed", box(-10, 10, -10, 10, 0, 20) - cyl((0, 0, 10), Z, 2.8, 30)), P("insert", "bought", cyl((0, 0, 12), Z, 2.8, 8))], joints=[{"a": "insert", "b": "print", "type": "bond", "note": "melted in", **j}])
    check(ins(), 7, "worst-case")
    assert run(ins(formed=True), [7])["rules"][7]["status"] == "PASS"


def test_hex_head_screw_is_measured_from_under_its_head():
    """a hex head has no round face: it was read as countersunk, so an M5 x 50 came out 53.5 long"""
    hexa = mf.Manifold.cylinder(3.5, 4.62, 4.62, 6).translate((0, 0, 50))
    p = P("M5x50", "fastener", cyl((0, 0, 0), Z, 2.5, 50.1) + hexa)
    s = B.screw(p)
    assert s["type"] == "screw" and abs(s["L"] - 50) < 0.01 and abs(B.length(p) - 50) < 0.01
    p = P("M5x20", "fastener", cyl((0, 0, 0), Z, 2.5, 20) + mf.Manifold.cylinder(2.5, 2.5, 5, 48).translate((0, 0, 17.5)))
    s = B.screw(p)
    assert s["type"] == "csk" and abs(s["L"] - 20) < 0.01


def test_rule_12_crack_narrower_than_the_laser_cut(tmp_path):
    """two prongs side by side with a wedge-shaped crack between them (the Stinger upright: a rounded corner and a 4 mm strip added in front of it)"""
    ezdxf = pytest.importorskip("ezdxf")
    from phlasma.cad.buildable import check_flat, load_rules

    def asm(pts, k):
        doc = ezdxf.new(); doc.units = 4
        doc.modelspace().add_lwpolyline(pts, close=True)
        doc.saveas(tmp_path / f"{k}.dxf")
        return Assembly([P("upright", "made", box(0, 60, 0, 40, 0, 8), process="laser", t=8, file=f"{k}.dxf")], base=str(tmp_path))
    good = [(0, 0), (60, 0), (60, 40), (0, 40)]
    crack = [(0, 0), (60, 0), (60, 40), (50.4, 40), (50, 36), (50, 40), (0, 40)]
    wide = [(0, 0), (60, 0), (60, 40), (53, 40), (53, 30), (50, 30), (50, 40), (0, 40)]
    check(asm(good, "a"), 12)
    check(asm(wide, "b"), 12)
    check(asm(crack, "c"), 12, "a crack")
    rules = load_rules()
    bad = lambda k: [m for m in check_flat(dict(file=f"{k}.dxf", material="6061", stock_in=0.313), rules, str(tmp_path))["problems"] if "crack" in m]
    assert bad("c") and not bad("a") and not bad("b")


def test_rule_12_measures_the_cut_file(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")

    def job(holes):
        doc = ezdxf.new()
        m = doc.modelspace()
        m.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True)
        for x, r in holes:
            m.add_circle((x, 20), r)
        doc.saveas(tmp_path / "p.dxf")
        solid = box(0, 60, 0, 40, 0, 12.7) - cyl((20, 20, -1), Z, 10, 20) - cyl((34, 20, -1), Z, 1.25, 20)
        return Assembly([P("plate", "made", solid, process="laser", t=12.7, min_bridge=4.83, file="p.dxf")], base=str(tmp_path))
    check(job([(20, 10), (34, 1.25)]), 12, "narrowest about 2.75")
    check(job([(20, 10)]), 12)                                  # the small hole is drilled later, it is not in the cut file


def test_rule_13_a_ray_does_not_see_the_next_ray():
    """a tube open at one end: its bottom must not count as an obstacle for the way out at the top"""
    cup = box(-40, 40, -40, 40, 0, 60) - box(-20, 20, -20, 20, 5, 61)
    ps = [P("cup", "made", cup), P("roof", "made", box(-40, -21, -40, 40, 300, 310)), P("core", "made", box(-19, 19, -19, 19, 6, 40))]
    check(Assembly(ps, build_order=[{"step": "1", "add": ["cup", "roof"]}, {"step": "2", "add": ["core"]}]), 13)
    ps[1] = P("roof", "made", box(-40, 40, -40, 40, 61, 70))
    check(Assembly(ps, build_order=[{"step": "1", "add": ["cup", "roof"]}, {"step": "2", "add": ["core"]}]), 13, "stopped by roof")


def test_rule_13_pin_drawn_with_the_diameter_of_its_bore():
    def press(slot):
        """a plunger that goes up into the slot before it can go down its bore"""
        b = box(-20, 20, -20, 20, 0, 60) - cyl((0, 0, 5), Z, 4, 30) - box(-12, 12, -21, 21, 30, 30 + slot)
        return Assembly([P("wedge", "made", b), P("plunger", "bought", cyl((0, 0, 10), Z, 4, 20))], build_order=[{"step": "1", "add": ["wedge"]}, {"step": "2", "add": ["plunger"]}])
    check(press(40), 13)
    check(press(10), 13, "stopped by wedge")


def test_rule_13_back_off_then_sideways():
    wall = P("wall", "made", box(-5, 5, -40, 40, 0, 80) - box(-6, 6, -5, 5, 20, 30))
    plug = P("plug", "bought", box(-4, 12, -4, 4, 21, 29) + box(5.1, 12, -8, 8, 18, 32))
    far = P("rack", "made", box(60, 66, -40, 40, 0, 80))
    order = [{"step": "1", "add": ["wall", "rack"]}, {"step": "2", "add": ["plug"]}]
    check(Assembly([wall, plug, far], build_order=order), 13)
    near = P("rack", "made", box(13, 20, -40, 40, 0, 80))
    check(Assembly([wall, plug, near], build_order=order), 13, "no straight way in")


# ------------------------------------------------------------------ 17 to 21
def test_rule_17_block_runs_off_its_rail():
    def rail(t, margin=0):
        return Assembly([P("rail", "bought", box(0, 200, 0, 12, 0, 8)), P("block", "bought", box(80, 125, -8, 20, 3, 13))], slides=[{"name": "X", "rail": "rail", "ids": ["block"], "axis": X, "travel": t, "margin": margin}])
    r = check(rail([-60, 90]), 17, "15.0 mm past the end")
    assert r["findings"][0]["room_mm"] == -15.0
    check(rail([-60, 70]), 17)
    check(rail([-60, 70], 10), 17, "only 5.0 mm")
    a = rail([-60, 70])
    a.slides[0]["ids"] = ["nobody"]
    check(a, 17, "not in the model")


def test_rule_18_index_lock_play():
    def lock(w, limit=0.5):
        slot = cyl((0, 0, 0), Z, 40, 6) - box(30, 41, -5, 5, -1, 7)
        return Assembly([P("wheel", "made", slot), P("pawl", "made", box(32, 50, -w / 2, w / 2, 0, 6))], locks=[{"name": "index", "turn": ["wheel"], "against": ["pawl"], "axis": Z, "point": [0, 0, 0], "limit": limit, "why": "edge moves 0.3 mm"}])
    r = check(lock(9.0), 18, "rocks")
    assert r["findings"][0]["play_deg"] == pytest.approx(2 * np.degrees(0.5 / 40), rel=0.1)       # 0.5 mm each side at the 40 mm rim
    check(lock(9.9), 18)
    check(lock(10.4), 18, "already run into each other")


def test_rule_19_bought_length():
    def rod(L, **k):
        return Assembly([P("lead screw", "bought", cyl((0, 0, 0), X, 4, 375))], bom=[{"item": "Tr8x2 x " + str(L), "qty": 1, "match": "^lead screw", "length": L, **k}])
    check(rod(350), 19, "375.0 mm long in the model")
    check(rod(375), 19)
    check(rod(500, cut=True), 19)
    check(rod(350, cut=True), 19, "too short")
    check(Assembly([P("M4x25", "fastener", cap((0, 0, 0), Z, 4, 20), m=4)]), 19, "called M4x25")
    check(Assembly([P("M4x20", "fastener", cap((0, 0, 0), Z, 4, 20), m=4)]), 19)


def test_rule_20_sensor_named_but_not_modelled():
    def has(ps, **k):
        return Assembly(ps, named=[{"name": "float switch", "source": "printer.cfg [gcode_button sump]", "match": "float switch", "per": 2, **k}])
    one, two = P("water float switch", "bought", box(0, 9, 0, 9, 0, 9)), P("sump float switch", "bought", box(20, 29, 0, 9, 0, 9))
    check(has([one]), 20, "1 of 2 in the model")
    check(has([one, two]), 20)
    assert check(has([one], absent="in the hose, no mount"), 20)["listed"]
    check(Assembly([one], named=[{"name": "buzzer", "source": "wiring"}]), 20, "nobody says")


def test_rule_21_notes_against_the_holes():
    def flange(text, pcd=55, n=4, depth=7):
        b = cyl((0, 0, 0), Z, 40, 7)
        for k in range(n):
            a = 2 * np.pi * k / n
            b -= cyl((pcd / 2 * np.cos(a), pcd / 2 * np.sin(a), 7 - depth), Z, 1.65, 9)
        return Assembly([P("flange", "made", b)], notes=[{"part": "flange", "text": text, "source": "flange.svg"}])
    say = "4 x dia 3.3 through, TAP M4 through on 55 PCD"
    check(flange(say), 21)
    check(flange(say, pcd=52), 21, "not 55")
    check(flange(say, n=3), 21, "3 hole(s)")
    check(flange("4 x dia 4.2 through on 55 PCD"), 21, "0 hole(s)")
    check(flange("4 x dia 3.3 x 5 deep"), 21, "depth is 7.00")
    check(flange("4 x dia 4.2, TAP M4 through"), 21, "M4 needs a")


def test_rule_21_does_not_take_a_dxf_for_a_solid(tmp_path):
    (tmp_path / "a.dxf").write_text("")
    with pytest.raises(BadJob):
        run(Assembly([P("a", "made", box(0, 9, 0, 9, 0, 9))], notes=[{"part": "a", "text": "2 x dia 3.3", "source": "a.svg", "file": "a.dxf"}], base=str(tmp_path)), [21])


def test_new_rules_without_data_are_not_a_pass():
    r = run(Assembly([P("a", "made", box(0, 9, 0, 9, 0, 9))]), [17, 18, 19, 20, 21])
    assert r["not_checked"] == [17, 18, 19, 20, 21] and not r["ready"]
