"""request/factcheck.py: the facts a careful reader would take from development requests (devset/dev2.json), held against hand-made parts. The right part passes lying any way round;
each wrong one fails on the fact it breaks and on no other."""
import math

import numpy as np
import pytest

pytest.importorskip("build123d")
from build123d import Box, Cone, Cylinder, Plane, Polyline, Pos, Rot, SlotOverall, export_step, extrude, make_face, RectangleRounded, RegularPolygon  # noqa: E402

from phlasma.request import judge as J, matdb  # noqa: E402
from phlasma.request.factcheck import screw_range  # noqa: E402

TURN = Pos(7, -40, 3) * Rot(31, 47, 12)


def drill(p, d, pts, h=400, rot=(0, 0, 0)):
    for q in pts:
        p -= Pos(*q) * Rot(*rot) * Cylinder(d / 2, h)
    return p


def rect(a, b, z=0):
    return [(x * a / 2, y * b / 2, z) for x in (-1, 1) for y in (-1, 1)]


def vesa(pitch=100, t=4, d=4.5, hole=35, off=0, r=10, w=120):
    p = extrude(RectangleRounded(120, w, r), t)
    return drill(drill(p, d, rect(pitch, pitch)), hole, [(off, off, 0)])


VESA = [dict(fact="size", mm=120, which="length"), dict(fact="size", mm=120, which="width"), dict(fact="thickness", mm=4), dict(fact="holes", count=4, screw="M4", through=True),
        dict(fact="spacing", screw="M4", pattern="rect", dx=100, dy=100), dict(fact="bore", d_mm=35), dict(fact="distance", mm=60, **{"from": "bore d=35", "to": "edge"})]


def nut(af=12, L=40, d=4.2, n=6, blind=False):
    p = extrude(RegularPolygon(af / 2, n, major_radius=False), L)
    return p - Pos(0, 0, L / 2 + (5 if blind else 0)) * Cylinder(d / 2, L)


NUT = [dict(fact="across_flats", mm=12, n=6), dict(fact="size", mm=40, which="length"), dict(fact="holes", count=1, screw="M5", thread="M5", through=True)]


def pillow(h=35, pitch=100, d=47, deep=14):
    p = Pos(0, 0, 10) * Box(130, 30, 20) + Pos(0, 0, h) * Rot(90, 0, 0) * Cylinder(32, 30) - Pos(0, 0, -50) * Box(200, 200, 100)
    return drill(p - Pos(0, 15 - deep / 2, h) * Rot(90, 0, 0) * Cylinder(d / 2, deep) - Pos(0, 0, h) * Rot(90, 0, 0) * Cylinder(20, 60), 11, [(-pitch / 2, 0, 0), (pitch / 2, 0, 0)])


PILLOW = [dict(fact="bore", d_mm=47, depth_mm=14), dict(fact="distance", mm=35, **{"from": "bore d=47", "to": "base"}), dict(fact="holes", count=2, screw="M10"), dict(fact="spacing", mm=100, screw="M10", pattern="pair")]


def strip(pitch=32, n=10, edge=37, t=6):
    return drill(Pos(0, 40 - edge, 0) * Box(340, 80, t), 5, [((i - (n - 1) / 2) * pitch, 0, 0) for i in range(n)])


STRIP = [dict(fact="holes", count=10, d_mm=5), dict(fact="spacing", mm=32, d_mm=5, pattern="row"), dict(fact="distance", mm=37, **{"from": "hole d=5", "to": "edge"}), dict(fact="thickness", mm=6)]


def hub(bcd=16, od=22, L=12, n=4):
    p = Cylinder(od / 2, L) - Cylinder(3, 50)
    p = drill(p, 2.5, [(bcd / 2 * math.cos(a), bcd / 2 * math.sin(a), 0) for a in np.arange(n) * 2 * math.pi / n])
    return p - Rot(0, 0, 45) * Pos(10, 0, 0) * Rot(0, 90, 0) * Cylinder(1.25, 20)


HUB = [dict(fact="bore", d_mm=6), dict(fact="outer_d", d_mm=22), dict(fact="holes", count=4, thread="M3"), dict(fact="spacing", thread="M3", pattern="circle", bcd_mm=16), dict(fact="holes", count=1, thread="M3"), dict(fact="size", mm=12, which="length"),
       dict(fact="angle", deg=90)]


def grommet(body=59.5, t=3, H=20, bore=50):
    return Pos(0, 0, H / 2) * Cylinder(body / 2, H) + Pos(0, 0, H - t / 2) * Cylinder(35, t) - Cylinder(bore / 2, 100)


GROMMET = [dict(fact="outer_d", d_mm=59.5), dict(fact="outer_d", d_mm=70, length_mm=3), dict(fact="bore", d_mm=50), dict(fact="size", mm=20, which="height"), dict(fact="size", mm=70, which="diameter")]


def box(w=100, l=60, h=40, t=2.5):
    return Pos(0, 0, (h + t) / 2) * Box(w + 2 * t, l + 2 * t, h + t) - Pos(0, 0, t + h / 2) * Box(w, l, h)


BOX = [dict(fact="pocket", w_mm=100, l_mm=60, depth_mm=40), dict(fact="thickness", mm=2.5)]


def cuvette(w=12.5, up=15, floor=5):
    p = Pos(0, 0, (35 + floor) / 2) * Box(25, 25, 35 + floor) - Pos(0, 0, floor + 17.5) * Box(w, w, 35)
    return p - Pos(0, 0, floor + up) * Rot(0, 90, 0) * Cylinder(3, 60)


CUV = [dict(fact="pocket", w_mm=12.5, l_mm=12.5, depth_mm=35), dict(fact="holes", count=1, d_mm=6, through=True), dict(fact="distance", mm=15, **{"from": "hole d=6", "to": "floor"})]


def comb(w=14, pitch=40, n=6, deep=30):
    p = Box(240, 50, 8)
    for i in range(n):
        x = (i - 2.5) * pitch
        p = p - Pos(x, 25 - (deep - w / 2) / 2, 0) * Box(w, deep - w / 2, 20) - Pos(x, 25 - deep + w / 2, 0) * Cylinder(w / 2, 20)
    return p


COMB = [dict(fact="slot", count=6, w_mm=14, l_mm=30), dict(fact="thickness", mm=8)]


def slotted(w=6.6, l=20, n=2):
    p = Box(80, 50, 6)
    for i in range(n):
        p -= Pos(0, (i * 2 - 1) * 12, -10) * extrude(SlotOverall(l, w), 20)
    return p


SLOTTED = [dict(fact="slot", count=2, w_mm=6.6, l_mm=20), dict(fact="thickness", mm_min=6)]


def guide(tilt=15, d=8):
    return Box(50, 50, 30) - Rot(0, tilt, 0) * Cylinder(d / 2, 200)


GUIDE = [dict(fact="size", mm=50, which="length"), dict(fact="size", mm=50, which="width"), dict(fact="size", mm=30, which="height"), dict(fact="holes", count=1, d_mm=8, through=True), dict(fact="angle", deg=15)]


def wedge(deg=15, thin=5):
    return extrude(Plane.XZ * make_face(Polyline((0, 0), (150, 0), (150, thin + 150 * math.tan(math.radians(deg))), (0, thin), close=True)), 100)


WEDGE = [dict(fact="size", mm=150), dict(fact="size", mm=100), dict(fact="angle", deg=15)]


def shaft(key=6, deep=3.5, hole=15, L=200, cone=True):
    p = Rot(0, 90, 0) * Cylinder(10, L) - Pos(-L / 2 + 20, 0, 10 - deep / 2) * Box(40, key, deep)
    p -= Pos(L / 2 - hole / 2, 0, 0) * Rot(0, 90, 0) * Cylinder(2.5, hole)
    return p - Pos(L / 2 - hole - 0.75, 0, 0) * Rot(0, 90, 0) * Cone(0.02, 2.5, 1.5) if cone else p


SHAFT = [dict(fact="outer_d", d_mm=20, length_mm=200), dict(fact="slot", count=1, w_mm=6, l_mm=40), dict(fact="holes", count=1, screw="M6", thread="M6", depth_mm=15, through=False)]


def crank(throw=20, t=10):
    return drill(Cylinder(30, t) - Cylinder(6, 50), 6, [(throw, 0, 0)])


CRANK = [dict(fact="size", mm=60, which="diameter"), dict(fact="thickness", mm=10), dict(fact="bore", d_mm=12), dict(fact="holes", count=1, d_mm=6), dict(fact="distance", mm=20, **{"from": "bore d=12", "to": "hole d=6"})]


def board(pu=25, nu=7, d=5.0, t=12.7):
    return drill(Box(200, 150, t), d, [((i - (nu - 1) / 2) * pu, (j - 2) * 25, 0) for i in range(nu) for j in range(5)])


BOARD = [dict(fact="size", mm=200), dict(fact="size", mm=150), dict(fact="size", mm=12.7, which="thickness"), dict(fact="holes", count=35, screw="M6", thread="M6"), dict(fact="spacing", mm=25, thread="M6", pattern="rect")]


def channel(w=50, t=2, h=30, r=2):
    o, i = RectangleRounded(w, 60, r + t), RectangleRounded(w - 2 * t, 60 - 2 * t, r)
    return extrude(o - i, 200) - Pos(0, h, 100) * Box(200, 60, 400)


CHANNEL = [dict(fact="size", mm=200, which="length"), dict(fact="size", mm=50, which="width"), dict(fact="size", mm=30, which="height"), dict(fact="thickness", mm=2)]


def collar(slit=2, od=28.575, w=10.32, bore=12.7):
    p = Cylinder(od / 2, w) - Cylinder(bore / 2, 50) - Pos(20, 0, 0) * Box(40, slit, 50)
    return p - Pos(10.5, 0, 0) * Rot(90, 0, 0) * Cylinder(1.8, 50)


COLLAR = [dict(fact="bore", d_mm=12.7), dict(fact="outer_d", d_mm=28.6), dict(fact="size", mm=10.32, which="width")]


def manifold(port=8.5, pitch=20, gallery=6.35):
    p = Box(101.6, 25.4, 25.4) - Rot(0, 90, 0) * Cylinder(gallery / 2, 300)
    return drill(p, port, [((i - 1.5) * pitch, 0, 7) for i in range(4)], h=14)


MANIFOLD = [dict(fact="size", mm=25.4, which="width"), dict(fact="size", mm=25.4, which="height"), dict(fact="size", mm=101.6, which="length"), dict(fact="bore", d_mm=6.35), dict(fact="holes", count=4, thread="1/8 NPT"), dict(fact="spacing", mm=20, thread="1/8 NPT", pattern="row")]


def cleat(deg=45, pitch=63.5, head=9):
    k = 6.35 / math.tan(math.radians(deg))
    p = Pos(-152.4, 0, 0) * extrude(Plane.YZ * make_face(Polyline((0, 0), (60, 0), (60 + k, 6.35), (0, 6.35), close=True)), 304.8)
    for i in range(5):
        p = p - Pos((i - 2) * pitch, 30, 0) * Cylinder(2.25, 50)
        p = p - Pos((i - 2) * pitch, 30, 6.35 - 1.2) * Cone(2.25, head / 2, 2.4) if head else p
    return p


CLEAT = [dict(fact="size", mm=304.8), dict(fact="thickness", mm=6.35), dict(fact="angle", deg=45), dict(fact="holes", count=5, screw="#8", countersunk=True), dict(fact="spacing", mm=63.5, screw="#8", pattern="row")]


def spanner(jaw=36.2):
    return Pos(60, 0, 0) * Box(130, 25, 5) + Cylinder(36, 5) - Pos(-30, 0, 0) * Box(60, jaw, 20)


SPANNER = [dict(fact="slot", count=1, w_mm=36.2), dict(fact="thickness", mm=5)]

CASES = {
    "board": (board, BOARD, [(dict(pu=24), "spacing"), (dict(nu=6), "holes"), (dict(d=6.5), "holes"), (dict(t=10), "size")]),
    "channel": (channel, CHANNEL, [(dict(w=46), "size"), (dict(t=3), "thickness"), (dict(h=28), "size")]),
    "collar": (collar, COLLAR, [(dict(bore=13.5), "bore"), (dict(od=30), "outer_d")]),
    "manifold": (manifold, MANIFOLD, [(dict(port=10.5), "holes"), (dict(pitch=22), "spacing"), (dict(gallery=5), "bore")]),
    "cleat": (cleat, CLEAT, [(dict(deg=60), "angle"), (dict(pitch=60), "spacing"), (dict(head=0), "holes")]),
    "spanner": (spanner, SPANNER, [(dict(jaw=32), "slot")]),
    "vesa": (vesa, VESA, [(dict(pitch=99.6), "spacing"), (dict(t=5), "thickness"), (dict(d=5.5), "holes"), (dict(off=1), "distance"), (dict(w=130), "size"), (dict(hole=34), "bore")]),
    "nut": (nut, NUT, [(dict(af=13), "across_flats"), (dict(n=4), "across_flats"), (dict(L=38), "size"), (dict(d=5.5), "holes"), (dict(blind=True), "holes")]),
    "pillow": (pillow, PILLOW, [(dict(h=36), "distance"), (dict(pitch=98), "spacing"), (dict(d=46), "bore"), (dict(deep=12), "bore")]),
    "strip": (strip, STRIP, [(dict(pitch=31.7), "spacing"), (dict(n=9), "holes"), (dict(edge=35), "distance"), (dict(t=5), "thickness")]),
    "hub": (hub, HUB, [(dict(bcd=15), "spacing"), (dict(od=24), "outer_d"), (dict(n=3), "holes"), (dict(L=14), "size")]),
    "grommet": (grommet, GROMMET, [(dict(body=60), "outer_d"), (dict(t=4), "outer_d"), (dict(H=22), "size"), (dict(bore=48), "bore")]),
    "box": (box, BOX, [(dict(w=98), "pocket"), (dict(h=38), "pocket"), (dict(t=3), "thickness")]),
    "cuvette": (cuvette, CUV, [(dict(w=13), "pocket"), (dict(up=12), "distance")]),
    "comb": (comb, COMB, [(dict(w=12), "slot"), (dict(n=5), "slot"), (dict(deep=25), "slot")]),
    "slotted": (slotted, SLOTTED, [(dict(w=5.5), "slot"), (dict(l=16), "slot"), (dict(n=1), "slot")]),
    "guide": (guide, GUIDE, [(dict(tilt=10), "angle"), (dict(d=9), "holes")]),
    "wedge": (wedge, WEDGE, [(dict(deg=12), "angle")]),
    "shaft": (shaft, SHAFT, [(dict(key=5), "slot"), (dict(hole=12), "holes"), (dict(hole=12, cone=False), "holes"), (dict(L=190), "outer_d")]),
    "crank": (crank, CRANK, [(dict(throw=18), "distance"), (dict(t=8), "thickness")]),
}


def bad(rows):
    return {r["name"].split()[2].rstrip(":") for r in rows if not r["ok"]}


def check(p, fs, **kw):
    return J.fact_rows(p.solid(), {"schema": "phlasma.facts/1", "facts": fs}, **kw)


@pytest.mark.parametrize("k", CASES)
def test_right_part_passes_any_way_round(k):
    make, fs, _ = CASES[k]
    for p in (make(), TURN * make()):
        rows = check(p, fs)
        assert not bad(rows), [(r["name"], r["method"]) for r in rows if not r["ok"]]
        assert {r["fact"] for r in rows} == set(range(len(fs)))                                       # every fact has a row


@pytest.mark.parametrize("k,kw,fact", [(k, kw, f) for k, (_, _, w) in CASES.items() for kw, f in w])
def test_wrong_part_fails_on_its_fact(k, kw, fact):
    make, fs, _ = CASES[k]
    rows = check(make(**kw), fs)
    assert fact in bad(rows), [(r["name"], r["method"]) for r in rows]
    assert all(r["margin"] < 1 for r in rows if not r["ok"])


def wheel(rim=10, hub=30, od=100):
    p = Cylinder(od / 2, 12) - Cylinder(od / 2 - rim, 12) + Cylinder(hub / 2, 12) - Cylinder(6, 12)
    for i in range(5):
        p += Rot(0, 0, 72 * i) * Pos((hub / 2 + od / 2 - rim) / 2, 0, 0) * Box(od / 2 - rim - hub / 2 + 3, 8, 12)
    return p - Cylinder(6, 12)


def wedge(edge=5.0, L=150):
    return extrude(make_face(Plane.XZ * Polyline((0, 0), (L, 0), (L, edge + L * math.tan(math.radians(15))), (0, edge), close=True)), 100)


def carriage(c=70, a=20, extra=()):
    return drill(Box(140, 40, 6), 3.4, [(x + s * c / 2, y, 0) for x, y, _ in rect(a, a) for s in (-1, 1)] + list(extra))


APART = [dict(fact="holes", count=8, screw="M3"), dict(fact="spacing", pattern="rect", dx=20, dy=20, screw="M3"), dict(fact="distance", mm=70, **{"from": "centre of one hole pattern", "to": "centre of the other hole pattern"})]
RIM = [dict(fact="distance", mm_min=8.5, mm_max=11.5, quote="rim roughly 10 mm wide", **{"from": "face", "to": "face"})]
THIN = [dict(fact="distance", mm=5, quote="thin edge 5 mm", **{"from": "edge", "to": "face"})]
LEFT = [dict(fact="distance", mm_min=2, **{"from": "hole edge", "to": "hole edge"})]


@pytest.mark.parametrize("make,fs,wrong", [
    (wheel, RIM, [dict(rim=5), dict(rim=14)]),                                       # with the hub's wall at 9 mm all the while
    (wedge, THIN, [dict(edge=8), dict(edge=3)]),
    (carriage, APART[1:], [dict(c=72), dict(c=68), dict(extra=[(65, 10, 0), (65, -10, 0)])]),      # three columns 20 apart: which two are the pattern cannot be told
    (lambda gap=3: drill(Box(60, 30, 5), 8, [(-20, 0, 0), (-20 + 8 + gap, 0, 0), (20, 0, 0)]), LEFT, [dict(gap=1)]),   # the far pair does not excuse the near one
])
def test_distances_by_their_own_words(make, fs, wrong):
    for p in (make(), TURN * make()):
        assert not bad(check(p, fs)), [(r["name"], r["method"]) for r in check(p, fs)]
    for kw in wrong:
        rows = check(make(**kw), fs)
        assert "distance" in bad(rows), (kw, [(r["name"], r["method"]) for r in rows])


def test_sticking_out_is_measured_from_the_wall():
    f = [dict(fact="size", mm=100, which="length", quote="sticks out 100 mm from the wall")]
    arm = lambda L: Pos(L / 2, 0, 0) * Box(L, 30, 10)
    at = lambda x: {"material": "6061_T6", "interfaces": [{"id": "wall", "role": "fixed", "kind": "pad", "normal": "-x", "at": [0, 0, 0], "w_mm": 30, "h_mm": 10}, {"id": "tip", "role": "load", "kind": "pad", "normal": "+z", "at": [x, 0, 5], "w_mm": 10, "h_mm": 10}],
                    "loads": [{"on": "tip", "force_n": [0, 0, -50]}]}
    ok = lambda L, x, g=f: not bad(J.fact_rows(arm(L), g, at(x)))
    assert ok(100, 95) and ok(106, 100)                                              # the end, or the load, is 100 mm out
    assert not ok(95, 90) and not ok(130, 100) and not ok(106, 101)                  # short, far past the load, a load somewhere else
    assert not ok(106, 100, [{**f[0], "quote": "100 mm long"}])                      # an overall length stays one


def test_two_equal_sizes_need_two_directions_and_repeats_need_one():
    p = Box(50, 30, 10)
    assert bad(check(p, [dict(fact="size", mm=50, which="length"), dict(fact="size", mm=50, which="width")])) == {"size"}
    assert not bad(check(p, [dict(fact="size", mm=50, which="length"), dict(fact="size", mm=50, which="length", quote="again")]))


def test_what_cannot_be_measured_fails():
    p = Box(50, 30, 10)
    for f in (dict(fact="colour", name="red"), dict(fact="size", which="length"), dict(fact="holes", count=1, screw="M7.3"), dict(fact="distance", mm=5, **{"from": "logo", "to": "edge"}), dict(fact="size", mm=50, finish="polished"),
              dict(fact="thickness", mm="thick"), dict(fact="spacing", pattern="spiral", mm=3), dict(fact="process", name="forging"), dict(fact="limit"), "text"):
        rows = check(p, [f])
        assert rows and any(not r["ok"] and "not measurable" in r["method"] for r in rows), f
    assert not check(p, [])[0]["ok"]
    assert not J.fact_rows(p, {"facts": [dict(fact="size", mm=50)], "contradictions": ["a"]})[0]["ok"]


SPEC = {"material": "6061_T6", "interfaces": [{"id": "wall", "role": "fixed", "kind": "pad", "normal": "-x", "at": [0, 0, 0], "w_mm": 30, "h_mm": 10}, {"id": "tip", "role": "load", "kind": "pad", "normal": "+z", "at": [100, 0, 5], "w_mm": 5, "h_mm": 5}],
        "loads": [{"on": "tip", "force_n": [0, 0, -98.1]}], "limits": {"max_deflection_mm": 0.5, "max_mass_g": 200}}


@pytest.mark.parametrize("f,ok", [
    (dict(fact="load", mass_kg=10, arm_mm=100, direction="down"), True), (dict(fact="load", mass_kg=12), False), (dict(fact="load", force_n=98, arm_mm=120), False), (dict(fact="load", force_n=98, direction="pull"), False),
    (dict(fact="load", force_n=98, direction="across"), True), (dict(fact="load", torque_nmm=9800), True), (dict(fact="load", torque_nmm=20000), False), (dict(fact="limit", deflection_mm=0.5), True), (dict(fact="limit", deflection_mm=0.3), False),
    (dict(fact="limit", mass_g=100), True), (dict(fact="limit", mass_g=70), False), (dict(fact="limit", safety_factor=2), True), (dict(fact="limit", safety_factor=3), False), (dict(fact="material", name="aluminium"), True),
    (dict(fact="material", name="steel or aluminium"), True), (dict(fact="material", name="steel"), False), (dict(fact="material", name="7075"), False)])
def test_loads_limits_and_material_as_applied(f, ok):
    assert (not bad(check(Pos(50, 0, 0) * Box(100, 30, 10), [f], spec=SPEC))) == ok


def test_a_dropped_load_and_an_unsolved_one_fail():
    p, f = Pos(50, 0, 0) * Box(100, 30, 10), [dict(fact="load", mass_kg=10)]
    assert bad(check(p, f, spec={**SPEC, "loads": []})) == {"load"}
    assert bad(check(p, f, spec=SPEC, result={"detail": {"fea_skipped": "the geometry misses"}})) == {"load"}
    assert not bad(check(p, f, spec=SPEC, result={"detail": {"fea": {"cases": {}}}}))


def test_a_step_file_reads_the_same(tmp_path):
    export_step(vesa().solid(), str(tmp_path / "p.step"))
    assert not bad(J.fact_rows(tmp_path / "p.step", {"facts": VESA}))


def test_screw_words():
    assert screw_range("M4")[0] == 4.3 and screw_range("4 mm") == screw_range("M4")
    assert abs(screw_range("#10")[0] - 0.196 * 25.4) < 1e-9 and screw_range("#10")[0] < 5.3 < screw_range("#10")[1] == 0.250 * 25.4 and abs(screw_range("5/16")[1] - 0.3125 * 25.4 - 2.0) < 1e-9
    assert screw_range("1/8 NPT", True)[0] < 0.332 * 25.4 < screw_range("1/8 NPT", True)[1]
    lo, hi, _ = screw_range("#8-32", True)
    assert lo < 0.136 * 25.4 < hi                                # its tap drill, efunda.com
    assert matdb.family("black ABS") == ["ABS", "abs_sheet"] and "A36" in matdb.family("steel") and "304_annealed" not in matdb.family("steel")


def test_a_slot_without_a_size_is_listed_as_not_checked():
    from phlasma.request import facts as FX
    t = "Heatsink 60 x 60 mm with ten straight fins 2 mm thick"
    f = FX.validate({"schema": "phlasma.facts/1", "facts": [{"fact": "slot", "count": 9, "quote": "ten straight fins"}, {"fact": "thickness", "mm": 2, "quote": "2 mm thick"}]}, t)
    assert [x["fact"] for x in f["facts"]] == ["thickness"] and f["unmeasured"][0]["quote"] == "ten straight fins"
