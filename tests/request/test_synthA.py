"""plate, round, link and box families: every candidate is built at the low end, middle and high end of its free ranges and every interface is measured
back from the solid (not read from the features); what a family cannot do comes back as a reason that names the key."""
import math
import random

import pytest
pytest.importorskip("build123d")
from build123d import GeomType, Vector

from phlasma.cad import features as FT
from phlasma.request import schema
from phlasma.request.synth import _shared as S
from phlasma.request.synth import box, link, plate
from phlasma.request.synth import round as turned

FAMILIES = {"plate": plate, "round": turned, "link": link, "box": box}
N = None


def I(iid, kind, normal="-z", at=(0, 0, 0), role="free", **k):
    return dict(id=iid, kind=kind, normal=normal, at=list(at), role=role, **k)


def load(on, f):
    return [dict(on=on, force_n=f)]


def dim(what, value, **k):
    return dict(what=what, value=value, **k)


def eq(**k):
    return {a: {"eq": v} for a, v in k.items()}


CASES = {
    # --- plates
    "motor_plate": ("plate", dict(process="laser", size_mm=eq(x=60, y=60, z=5), interfaces=[I("m", "bolt_pattern", role="fixed", screw="M3", count=4, dx=31, dy=31), I("b", "bore", "+z", [0, 0, N], d_mm=22.5)])),
    "adapter_loaded": ("plate", dict(interfaces=[I("m", "bolt_pattern", role="fixed", screw="M6", count=4, dx=80, dy=80), I("c", "bolt_pattern", "+z", [0, 0, N], "load", screw="M4", hole="tapped", count=4, dx=50, dy=50)],
                                     loads=load("c", [0, 0, -500]))),
    "wall_plate": ("plate", dict(interfaces=[I("m", "bolt_pattern", "-x", role="fixed", screw="M5", count=4, dx=100, dy=60, countersunk=True), I("p", "pad", "+x", [N, 10, 0], "load", w_mm=30, h_mm=20),
                                             I("b", "bore", "+x", [N, -30, -10], d_mm=8, min_length_mm=20)], loads=load("p", [-500, 0, 0]))),
    "peg_plate": ("plate", dict(interfaces=[I("m", "bolt_pattern", "+y", role="fixed", screw="M5", count=4, bcd_mm=60), I("p", "boss", "-y", [0, N, 0], "load", d_mm=12, length_mm=15)], loads=load("p", [0, 0, -200]),
                                features=[dict(kind="chamfer", value_mm=0.5)])),
    "window_plate": ("plate", dict(size_mm=eq(x=70, y=35, z=3), interfaces=[I("m", "bolt_pattern", role="fixed", screw="M4", count=4, dx=49.5, dy=10), I("w", "cavity", "+z", [0, 0, N], w_mm=40.5, l_mm=20.5, depth_mm=3)])),
    "slotted_cover": ("plate", dict(size_mm=eq(x=120, y=80), stated_dims=[dim("plate_thickness", 2), dim("corner_radius", 5)], interfaces=[
        I("m", "bolt_pattern", role="fixed", screw="M3", count=4, dx=110, dy=70), *[I(f"v{n}", "slot", "+z", [0, 8 * n - 16, N], w_mm=3, l_mm=40) for n in range(5)]])),
    "blank": ("plate", dict(size_mm=eq(x=100, y=100, z=10))),
    "counterbored_two_faces": ("plate", dict(interfaces=[I("m", "bolt_pattern", "-z", role="fixed", screw="M6", count=2, dx=90, counterbored=True), I("t", "pad", "+z", [0, 0, 14], "load", d_mm=30)], loads=load("t", [0, 0, -900]))),
    "vial_block": ("plate", dict(size_mm=eq(z=30), interfaces=[I(f"v{a}{b}", "cavity", "+z", [20 * a, 20 * b, N], d_mm=15.5, depth_mm=25) for a in range(3) for b in range(2)])),
    "keepout_plate": ("plate", dict(size_mm=eq(x=100, y=60, z=6), interfaces=[I("m", "bolt_pattern", role="fixed", screw="M5", count=4, dx=80, dy=40)], keepouts=[dict(min=[-10, 20, -5], max=[10, 50, 20])])),
    # --- turned
    "tube": ("round", dict(size_mm=eq(x=20, y=20, z=35), stated_dims=[dim("outer_diameter", 20)], interfaces=[I("b", "bore", d_mm=8.2)])),
    "shaft_flange": ("round", dict(size_mm=eq(z=12.7), stated_dims=[dim("outer_diameter", 101.6)], interfaces=[I("b", "bore", d_mm=25.4), I("m", "bolt_pattern", role="fixed", screw="M6", count=6, bcd_mm=76.2)])),
    "flanged_bush": ("round", dict(interfaces=[I("m", "bolt_pattern", "-x", role="fixed", screw="M6", count=6, bcd_mm=76.2, countersunk=True), I("b", "bore", "+x", [40, N, N], "load", d_mm=25.4, min_length_mm=30)], loads=load("b", [0, 0, -900]))),
    "spool": ("round", dict(interfaces=[I("m", "bolt_pattern", "+y", role="fixed", screw="M6", count=6, bcd_mm=70), I("n", "bolt_pattern", "-y", [0, -50, 0], "load", screw="M5", count=4, bcd_mm=50, countersunk=True)], loads=load("n", [0, 0, -900]))),
    "tapped_standoff": ("round", dict(size_mm=eq(z=30), interfaces=[I("m", "bolt_pattern", role="fixed", screw="M5", hole="tapped"), I("n", "bolt_pattern", "+z", [0, 0, N], "load", screw="M4", hole="tapped")], loads=load("n", [100, 0, 0]))),
    "stepped_shaft": ("round", dict(size_mm=eq(z=150), stated_dims=[dim("diameter", 12)], interfaces=[I("a", "boss", d_mm=8, length_mm=20), I("b", "boss", "+z", [0, 0, N], d_mm=8, length_mm=20)])),
    "bearing_seat": ("round", dict(size_mm=eq(z=12), stated_dims=[dim("outer_diameter", 50)], interfaces=[I("a", "bore", d_mm=18), I("s", "cavity", "+z", [0, 0, N], d_mm=22, depth_mm=7)])),
    "spacer_loaded": ("round", dict(interfaces=[I("a", "pad", role="fixed", d_mm=24), I("h", "bore", d_mm=8), I("s", "pad", "+z", [0, 0, 40], "load", d_mm=24)], loads=load("s", [0, 0, -5000]))),
    "cap": ("round", dict(stated_dims=[dim("wall_thickness", 2), dim("floor_thickness", 3)], interfaces=[I("c", "cavity", "-z", d_mm=40, depth_mm=12)])),
    # --- links
    "lever": ("link", dict(stated_dims=[dim("arm_length", 120)], interfaces=[I("a", "bore", role="fixed", d_mm=12), I("b", "bore", "-z", [120, 0, 0], "load", d_mm=8)], loads=load("b", [0, 400, 0]))),
    "crank_pin": ("link", dict(stated_dims=[dim("arm_length", 80)], interfaces=[I("a", "bore", "-x", role="fixed", d_mm=12, min_length_mm=25), I("b", "boss", "+x", [N, N, N], "load", d_mm=8, length_mm=20)], loads=load("b", [0, 0, -300]))),
    "bell_crank": ("link", dict(interfaces=[I("a", "bore", "+y", role="fixed", d_mm=12), I("b", "bore", "+y", [60, 0, 10], "load", d_mm=8), I("c", "bolt_pattern", "+y", [5, 0, 55], screw="M6")], loads=load("b", [0, 0, -300]))),
    "laser_link": ("link", dict(process="laser", size_mm=eq(x=114, y=24, z=5), stated_dims=[dim("eye_diameter", 24)], interfaces=[I("a", "bore", role="fixed", d_mm=10), I("b", "bore", "-z", [90, 0, N], "load", d_mm=10)], loads=load("b", [500, 0, 0]))),
    # --- boxes
    "tray": ("box", dict(interfaces=[I("c", "cavity", "+z", [0, 0, N], w_mm=80, l_mm=50, depth_mm=20)])),
    "enclosure": ("box", dict(size_mm=eq(x=100, y=60, z=30), stated_dims=[dim("wall_thickness", 3)], interfaces=[
        I("m", "bolt_pattern", role="fixed", screw="M4", count=4, dx=60, dy=30), I("c", "cavity", "+z", [0, 0, N], w_mm=94, l_mm=54, depth_mm=27),
        I("lid", "bolt_pattern", "+z", [0, 0, N], screw="M3", hole="tapped", count=4, dx=86, dy=46), I("cab", "bore", "+x", [N, N, N], d_mm=12)])),
    "pcb_case": ("box", dict(interfaces=[I("m", "bolt_pattern", role="fixed", screw="M4", count=4, dx=130, dy=40), I("c", "cavity", "+z", [0, 0, N], w_mm=94, l_mm=54, depth_mm=27),
                                         I("pcb", "bolt_pattern", "+z", [0, 0, N], screw="M3", hole="tapped", count=4, dx=60, dy=30), I("usb", "slot", "-y", [0, N, N], w_mm=6, l_mm=12, along="u"),
                                         I("vent", "slot", "+z", [0, 0, N], w_mm=4, l_mm=30)], loads=load("pcb", [0, 0, -20]))),
    "wall_bin": ("box", dict(interfaces=[I("m", "bolt_pattern", "-x", role="fixed", screw="M4", count=2, layout="line", dx=40), I("c", "cavity", "+z", [N, 0, N], w_mm=60, l_mm=80, depth_mm=40)])),
    "two_bins": ("box", dict(interfaces=[I("m", "pad", "-y", role="fixed"), I("c", "cavity", "+y", [-22, N, 0], "load", w_mm=40, l_mm=80, depth_mm=20), I("d", "cavity", "+y", [22, N, 0], w_mm=40, l_mm=80, depth_mm=20)], loads=load("c", [0, -100, 0]))),
}


def measure(cand, params):
    """problems found when every interface is looked for in the finished solid"""
    r = FT.build(cand["design"], params, fast=True)
    assert r["ok"], f"{cand['id']} {params}: {r['error']}"
    solid, P, bad = r["solid"], {**cand["design"]["params"], **params}, []
    cyl = []
    for f in solid.faces():
        if f.geom_type == GeomType.CYLINDER:
            ax = f.axis_of_rotation
            cyl.append((ax.position, ax.direction, f.radius, f.bounding_box()))
    body = solid.solids()[0]
    full = lambda p: body.is_inside(Vector(*p), 1e-5)
    ev = lambda x: S.evaluate(x, P)
    for iid, i in cand["interfaces"].items():
        k, s = S.parse_normal(i)
        u, v = S.UV[k]
        at = [ev(x) for x in i["at"]]

        def pt(du, dv, out):
            p = list(at)
            p[u] += du
            p[v] += dv
            p[k] += s * out
            return p

        def round_face(du, dv, d):
            """(low, high) along the axis of each cylinder face of diameter d centred there"""
            c, hit = pt(du, dv, 0), []
            for pos, di, rad, bb in cyl:
                q = [pos.X, pos.Y, pos.Z]
                if abs([di.X, di.Y, di.Z][k]) > 0.999 and abs(rad - d / 2) < 1e-4 and abs(q[u] - c[u]) < 1e-4 and abs(q[v] - c[v]) < 1e-4:
                    hit.append(([bb.min.X, bb.min.Y, bb.min.Z][k], [bb.max.X, bb.max.Y, bb.max.Z][k]))
            return hit
        if i["kind"] in ("bolt_pattern", "bore"):
            for a, b in i["points"]:
                hit = round_face(a, b, i["d_mm"])
                if not hit:
                    bad.append(f"{iid}: no {i['d_mm']:g} mm hole at {a:g}, {b:g}")
                elif i.get("min_length_mm") and max(h[1] for h in hit) - min(h[0] for h in hit) < i["min_length_mm"] - 1e-3:
                    bad.append(f"{iid}: bore too short")
                elif full(pt(a, b, -0.3)):
                    bad.append(f"{iid}: hole at {a:g}, {b:g} is filled")
                elif not i.get("countersunk") and not any(min(abs(h[0] - at[k]), abs(h[1] - at[k])) < 0.6 for h in hit):          # 0.6: a chamfered rim starts half a millimetre in
                    bad.append(f"{iid}: hole does not open at its contact face")
        elif i["kind"] == "boss":
            hit = [h for h in round_face(0, 0, i["d_mm"]) if h[0] - 1e-3 <= at[k] <= h[1] + 1e-3]
            far = [(h[1] - at[k] if s > 0 else at[k] - h[0]) for h in hit]
            bored = any(x["kind"] in ("bore", "bolt_pattern") for x in cand["interfaces"].values())          # the tip's centre may be drilled
            if not hit or abs(max(far) - i["length_mm"]) > 1e-3 or not bored and not full(pt(0, 0, i["length_mm"] - 0.01)) or full(pt(0, 0, i["length_mm"] + 0.01)):
                bad.append(f"{iid}: peg is not {i['d_mm']:g} x {i['length_mm']:g}")
        elif i["kind"] == "pad":
            h = [i["d_mm"] / 2] * 2 if i.get("d_mm") else [i["w_mm"] / 2, i["h_mm"] / 2]
            ring = [(h[0] * 0.995 * math.cos(t), h[1] * 0.995 * math.sin(t)) for t in [x * math.pi / 4 + 0.1 for x in range(8)]]
            if sum(full(pt(a, b, -0.01)) for a, b in ring) < 3 or any(full(pt(a, b, 0.01)) for a, b in ring):
                bad.append(f"{iid}: the face is not flat and full at its place")
        elif i["kind"] in ("slot", "cavity"):
            w, l = (i["d_mm"] / 2, i["d_mm"] / 2) if i.get("d_mm") else (i["w_mm"] / 2, i["l_mm"] / 2)
            if i["kind"] == "slot" and i["along"] == "u":
                w, l = l, w
            dep = i.get("depth_mm") or 0.5
            for a, b in ((w, 0), (-w, 0), (0, l), (0, -l)):
                e = 0.01 / math.hypot(a, b)
                if full(pt(a * (1 - e), b * (1 - e), -dep + 0.01)) or not full(pt(a * (1 + e), b * (1 + e), -dep + 0.01)):
                    bad.append(f"{iid}: edge not at {a:g}, {b:g}")
    return bad, solid


@pytest.fixture(scope="module")
def made():
    return {n: FAMILIES[f].make(schema.validate(s)) for n, (f, s) in CASES.items() if FAMILIES[f].match(schema.validate(s)) is None}


@pytest.mark.parametrize("name", list(CASES))
def test_every_candidate_realises_every_interface(name, made):
    fam, spec = CASES[name]
    assert FAMILIES[fam].match(schema.validate(spec)) is None
    for c in made[name]:
        assert set(c["interfaces"]) == {i["id"] for i in spec.get("interfaces", [])}
        for where in (0.0, 0.5, 1.0) if c["free"] else (0.5,):
            bad, solid = measure(c, S.at_range(c, where))
            assert not bad, f"{c['id']} at {where}: {bad}"
            bb = solid.bounding_box().size
            for a, v in spec.get("size_mm", {}).items():
                if "eq" in v:
                    assert getattr(bb, a.upper()) == pytest.approx(v["eq"], abs=1e-3), (c["id"], a)


def test_thin_light_and_heavy_are_both_in_reach(made):
    for n in ("adapter_loaded", "lever", "flanged_bush"):
        for c in made[n]:
            v = [FT.build(c["design"], S.at_range(c, w))["solid"].volume for w in (0.0, 1.0)]
            assert v[1] > 4 * v[0], c["id"]


def test_loads_bring_more_topologies_and_a_fully_stated_part_has_one(made):
    ids = {n: [c["id"] for c in cs] for n, cs in made.items()}
    assert ids["motor_plate"] == ["plate_solid"] and ids["tube"] == ["round_straight"] and ids["laser_link"] == ["link_solid"]
    assert ids["adapter_loaded"] == ["plate_solid", "plate_hull", "plate_pocketed", "plate_frame"]
    assert ids["lever"] == ["link_solid", "link_waisted", "link_ibeam", "link_slotted"]
    adapter = CASES["adapter_loaded"][1]
    for change in (dict(size_mm=eq(z=8)), dict(loads=[])):          # a stated thickness, or nothing to carry: no pocket is milled in
        assert "plate_pocketed" not in [c["id"] for c in plate.make(schema.validate({**adapter, **change}))]
    assert ids["spool"] == ["round_straight", "round_spool"] and "round_tapered" in ids["flanged_bush"]


def test_stated_dimensions_are_pinned_and_guesses_recorded(made):
    c = made["slotted_cover"][0]
    assert c["design"]["params"]["t"] == 2 and "t" not in c["free"] and c["flat"] == {"normal": "z", "thickness": "t"}
    c = made["cap"][0]
    assert not c["free"] and c["design"]["params"]["OD"] == 44 and c["design"]["params"]["L"] == 15
    keys = {a["key"] for a in made["pcb_case"][0]["assumed"]}
    assert {"pcb.standoff_height", "mounting_flange", "usb.at.z"} <= keys
    assert all({"key", "value", "why"} <= set(a) for cs in made.values() for c in cs for a in c["assumed"])


PLATE = [I("m", "bolt_pattern", role="fixed", screw="M5", count=4, dx=40, dy=40)]
LINK = [I("a", "bore", role="fixed", d_mm=10), I("b", "bore", "-z", [90, 0, N], d_mm=10)]
CAV = [I("c", "cavity", "+z", [0, 0, N], w_mm=80, l_mm=50, depth_mm=20)]


@pytest.mark.parametrize("mod,spec,words", [
    (plate, dict(interfaces=PLATE, size_mm=eq(x=30, y=60)), "outline is 30 mm"),
    (plate, dict(interfaces=PLATE + [I("w", "pad", "+x")]), "parallel faces"),
    (plate, dict(interfaces=PLATE, stated_dims=[dim("arm_width", 7)]), "arm_width of 7"),
    (plate, dict(interfaces=PLATE + [I("p", "pad", "+z", [0, 0, 8])], stated_dims=[dim("thickness", 6)]), "thickness is 6 mm but"),
    (plate, dict(interfaces=PLATE, features=[dict(kind="cutout", value_mm=9)]), "cutout"),
    (plate, dict(interfaces=PLATE + [I("b", "bore", "+z", [18, 18, N], d_mm=12)]), "cut into each other"),
    (plate, dict(interfaces=[{**PLATE[0], "countersunk": True}], stated_dims=[dim("thickness", 2)]), "screw head needs"),
    (plate, dict(interfaces=PLATE, keepouts=[dict(min=[15, 15, -5], max=[25, 25, 5], why="a pipe")]), "a pipe"),
    (plate, dict(process="laser", interfaces=PLATE + [I("p", "boss", "+z", [0, 0, N], d_mm=8, length_mm=9)]), "laser"),
    (turned, dict(interfaces=[I("b", "bore", d_mm=10), I("c", "bore", "-z", [12, 0, 0], d_mm=3)], size_mm=eq(z=9)), "off the axis"),
    (turned, dict(interfaces=[I("b", "bore", d_mm=10)], size_mm=eq(x=20, y=30), stated_dims=[dim("outer_diameter", 20)]), "not round"),
    (turned, dict(interfaces=[I("b", "bore", d_mm=10)], size_mm=eq(x=20, y=20)), "no diameter"),
    (link, dict(interfaces=LINK, size_mm=eq(x=120, y=20, z=5)), "rectangular bar"),
    (turned, dict(interfaces=[I("b", "bore", d_mm=10)], stated_dims=[dim("outer_diameter", 11)]), "diameter of 13 mm"),
    (link, dict(interfaces=[LINK[0], {**LINK[1], "at": [N, N, N]}]), "distance from a to b is not stated"),
    (link, dict(interfaces=LINK, stated_dims=[dim("arm_length", 80)]), "80 mm is not the distance"),
    (link, dict(interfaces=LINK[:1]), "here there is one"),
    (link, dict(interfaces=LINK, features=[dict(kind="fillet", value_mm=2)]), "fillet"),
    (box, dict(interfaces=CAV, size_mm=eq(x=80)), "0 mm of wall"),
    (box, dict(interfaces=CAV, size_mm=eq(z=20)), "0 mm floor"),
    (box, dict(interfaces=CAV, process="sheet"), "sheet"),
    (box, dict(interfaces=CAV + [I("m", "bolt_pattern", screw="M4", count=2, dx=81)]), "under a wall"),
    (box, dict(interfaces=CAV + [I("b", "bore", "+x", [N, 0, N], d_mm=25)]), "floor"),
    (box, dict(interfaces=PLATE), "no cavity"),
])
def test_what_cannot_be_done_is_named(mod, spec, words):
    spec = schema.validate(spec)
    why = mod.match(spec)
    assert why and words in why, why
    with pytest.raises(S.No):
        mod.make(spec)


def test_no_key_is_silently_ignored():
    """every stated dimension under a name nobody knows, every feature and every size is either used or named in the reason"""
    for n, (fam, spec) in CASES.items():
        s = schema.validate({**spec, "stated_dims": spec.get("stated_dims", []) + [dim("wobble", 3)]})
        assert "wobble" in (FAMILIES[fam].match(s) or ""), n


def test_screw_table():
    for k, r in S.SCREWS.items():
        assert r["d"] < r["hole"] < r["washer"] and r["head"] <= r["washer"] and r["d"] == float(k[1:]) and r["head_h"] == r["d"]
    a = S.Ask({})
    assert S.hole_dia({"id": "h", "kind": "bolt_pattern", "screw": "M5", "hole": "tapped"}, a) == (4.2, "M5") and a.assumed
    assert S.hole_dia({"id": "h", "kind": "bolt_pattern", "screw": "M8", "hole": "clearance"}, a) == (9.0, "M8")


def fuzz_spec(rng):
    """a random, mostly sensible spec on parallel faces"""
    n = rng.choice(["+x", "-x", "+y", "-y", "+z", "-z"])
    far = ("-" if n[0] == "+" else "+") + n[1]
    k = "xyz".index(n[1])
    u, v = S.UV[k]

    def at(a, b, w=N):
        p = [w] * 3
        p[u], p[v] = a, b
        return p
    fix = rng.choice([dict(count=4, dx=rng.randint(20, 120), dy=rng.randint(20, 90)), dict(count=rng.randint(2, 8), bcd_mm=rng.randint(30, 90)), dict(count=1)])
    ifs = [I("m", "bolt_pattern", n, role="fixed", screw=rng.choice(["M3", "M5", "M8"]), hole=rng.choice(["clearance", "tapped"]), **fix)]
    more = [lambda j: I(f"b{j}", "bore", rng.choice([n, far]), at(rng.choice([0, rng.randint(-60, 60)]), rng.choice([0, rng.randint(-40, 40)])), d_mm=rng.randint(4, 30), min_length_mm=rng.choice([N, N, 20])),
            lambda j: I(f"p{j}", "pad", far, at(0, 0), "load", d_mm=rng.choice([N, 15, 40])),
            lambda j: I(f"g{j}", "boss", far, at(rng.randint(-20, 20), 0), d_mm=rng.randint(4, 20), length_mm=rng.randint(3, 30)),
            lambda j: I(f"c{j}", "cavity", far, at(0, 0), w_mm=rng.randint(20, 120), l_mm=rng.randint(20, 90), depth_mm=rng.randint(5, 40)),
            lambda j: I(f"s{j}", "slot", far, at(rng.randint(-20, 20), rng.randint(-20, 20)), w_mm=5, l_mm=rng.randint(6, 30), along=rng.choice("uv"))]
    ifs += [rng.choice(more)(j) for j in range(rng.randint(0, 3))]
    spec = dict(interfaces=ifs, process=rng.choice([N, "cnc", "fdm", "laser"]))
    if len(ifs) > 1 and rng.random() < 0.6:
        spec["loads"] = load(ifs[-1]["id"], [0, 50, -100])
    if rng.random() < 0.4:
        spec["size_mm"] = {"xyz"[rng.choice([u, v, k])]: {rng.choice(["eq", "max", "min"]): rng.randint(5, 150)}}
    return spec


def check_fuzz(seed):
    spec = schema.validate(fuzz_spec(random.Random(seed)))
    got = 0
    for f in FAMILIES.values():
        why = f.match(spec)                       # anything but None or a reason is a bug, an exception too
        if why is not None:
            assert isinstance(why, str) and len(why) > 10
            continue
        for c in f.make(spec):
            for w in (0.0, 1.0):
                bad, solid = measure(c, S.at_range(c, w))
                assert not bad, f"seed {seed} {c['id']} at {w}: {bad}"
                for a, lim in spec["size_mm"].items():
                    x = getattr(solid.bounding_box().size, a.upper())
                    assert lim.get("min", 0) - 1e-3 <= x <= lim.get("max", 1e9) + 1e-3 and abs(x - lim.get("eq", x)) < 1e-3, f"seed {seed} {c['id']} at {w}: {a} is {x}, {lim}"
            got += 1
    return got


def test_random_specs_build_or_say_why():
    assert sum(check_fuzz(s) for s in range(12)) > 3
