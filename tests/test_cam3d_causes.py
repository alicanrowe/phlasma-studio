"""cam3d_causes and the exact reach test of the judge against closed forms: slots round the cutter's width, internal corners, shank and holder. Simulation only."""
import math

import numpy as np
import pytest
import trimesh
from shapely.geometry import LineString, Point, box

from phlasma.cad import cam3d_causes as K, cam_finish as F, cam_sim3d as S
from phlasma.cad.cam3d_core import Tool3

PX = 0.1


def flat(d=3.0, **kw):
    return Tool3(1, d, kind="flat", **{"flute_len": 20.0, **kw})


def pocketed(hole, depth=2.0, half=(8.0, 5.0), under=3.0):
    """block with its top at 0 and a pocket with vertical walls"""
    up = trimesh.creation.extrude_polygon(box(-half[0], -half[1], half[0], half[1]).difference(hole), depth)
    up.apply_translation([0, 0, -depth])
    low = trimesh.creation.box((2 * half[0], 2 * half[1], under))
    low.apply_translation([0, 0, -depth - 0.5 * under])
    return trimesh.boolean.union([up, low], engine="manifold")


def cut(mesh, tool, path=(), px=PX, top=0.0, off=0.013):
    """replay of straight feeds through `path` from the block; no path: one move in the air. The grid is off the walls by `off`"""
    lo, hi = mesh.bounds
    st = S.box_stock((lo[0] - off, lo[1] - off, lo[2], hi[0], hi[1], top), px)
    st.z[:, st.xc < lo[0]] = lo[2]
    st.z[st.yc < lo[1]] = lo[2]
    pts = [(0.0, 0.0, 9.0)] + [tuple(map(float, p)) for p in path or [(0, 0, 8)]] + [(float(path[-1][0]) if path else 0.0, float(path[-1][1]) if path else 0.0, 9.0)]
    mv = [{"type": "line", "start": a, "end": b, "feed": 300.0, "rpm": 9000.0, "tool": 1, "line": i + 1} for i, (a, b) in enumerate(zip(pts, pts[1:]))]
    return S.simulate3(mv, {1: tool} if isinstance(tool, Tool3) else tool, st, bottom=float(lo[2]), target=mesh)


def kinds(cs):
    return {c["cause"] for c in cs}


@pytest.mark.parametrize("w", [2.7, 2.8, 2.9, 2.95, 2.99, 3.0, 3.01, 3.05, 3.1, 3.3])
@pytest.mark.parametrize("px", [0.1, 0.17])
def test_slot_label(w, px):
    """a 3.0 mm flat, slot of width w, not cut yet: it fits from w = 3.0 up, except the four square corners"""
    sim = cut(pocketed(box(-5, -w / 2, 5, w / 2)), flat(), px=px)
    v, old = S.verdict(sim), S.verdict(sim, reach="pixel")
    a, b = v["leftover_reachable"]["area_mm2"], v["leftover_unreachable"]["area_mm2"]
    assert v["reach_test"] == "exact" and a + b == pytest.approx(old["leftover"]["area_mm2"]) and v["pass"] is old["pass"] is False
    if w < 3.0:
        assert a == 0 and b > 0.9 * 10 * (w - 2 * px)
        assert w < 2.9 or old["leftover_reachable"]["area_mm2"] > 5            # what was wrong: 2.9 mm counted as wide enough
    else:
        assert a > 0.9 * 10 * (w - 2 * px) - 4 * (1 - math.pi / 4) * 1.5 ** 2 and b < 1.3 * 4 * (1 - math.pi / 4) * 1.5 ** 2


@pytest.mark.parametrize("w", [2.2, 2.9])
def test_slot_cause(w):
    sim = cut(pocketed(box(-5, -w / 2, 5, w / 2).union(Point(-5, 0).buffer(w / 2, 32)).union(Point(5, 0).buffer(w / 2, 32))), flat())
    c, = K.causes(None, sim, S.verdict(sim))
    assert c["cause"] == "tool_too_big" and 0.985 * w < c["flat_d_mm"] <= w and c["reach_mm"] == pytest.approx(2.0) and "judge_said" not in c
    assert c["needs"] == f"flat cutter of {math.floor(100 * c['flat_d_mm']) / 100:.2f} mm diameter or less, reach 2.0 mm"
    st = [S.fits(sim.target.tri, flat(d), [[1.0, 0.0]], [0.0], [-1.95], -5.0)[0][0] for d in (w - 0.02, w + 0.02)]
    assert st == [1, 0]
    assert K.smallest_change(None, sim, S.verdict(sim))["cutter"]["d_mm"] == pytest.approx(c["flat_d_mm"], rel=0.02)


def _pocket_loop(a, b, r, z=-2.0):
    x, y = a - r, b - r
    p = [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z), (-x, -y, z)]
    return p + [(u, v, z) for v in np.arange(-y, y + 1.0, 1.0) for u in ((-x, x) if int(round((v + y))) % 2 else (x, -x)) if v <= y]


def _corner_size(c):
    """never too large; the 5 um search in both walls costs up to 2 * 0.005 / (sqrt 2 - 1), and steps are 1 %"""
    q = np.array([4.0, 3.0]) - np.abs(c["_points"][0])
    assert (q.min(1) > 0.05).all()
    s = q.sum(1) - F.RIM
    exact = 2 * (s + np.sqrt(s ** 2 - (q ** 2).sum(1) + F.RIM ** 2)).min()
    assert exact - 0.05 < c["flat_d_mm"] <= exact + 1e-3


def test_square_corner_and_small_radius():
    """4 x 3 mm (half) pocket finished by a 3 mm flat. Square: a cutter of radius r covers the pixel at (u, v) from the walls iff r <= u + v + sqrt(2 u v);
    with the outermost e = 5 um of the cutter not counted (cam_finish.RIM): r = s + sqrt(s^2 - u^2 - v^2 + e^2), s = u + v - e"""
    sim = cut(pocketed(box(-4, -3, 4, 3)), flat(), _pocket_loop(4, 3, 1.5))
    v = S.verdict(sim)
    assert v["leftover_reachable"]["area_mm2"] == 0 and v["leftover_unreachable"]["islands"] == 4
    cs = K.causes(None, sim, v, detail=True)
    assert kinds(cs) == {"sharp_internal_corner"} and len(cs) == 4 and all("judge_said" not in c for c in cs)
    for c in cs:
        _corner_size(c)
        assert "corner radius" in c["needs"]
    for R in (1.0, 0.5):                                             # a real radius, however small, is not a sharp corner; a cutter wider than it stands on the same two walls
        sim = cut(pocketed(box(-4 + R, -3 + R, 4 - R, 3 - R).buffer(R, quad_segs=8)), flat(), _pocket_loop(4, 3, 1.5))
        cs = K.causes(None, sim, S.verdict(sim), detail=True)
        assert kinds(cs) == {"tool_too_big"} and len(cs) == 4
        for c in cs:
            _corner_size(c)
            assert c["flat_d_mm"] > 2 * R


def test_nose_and_rest():
    hole = Point(0, 0).buffer(3.0, 64)
    ring = [(1.5 * math.cos(a), 1.5 * math.sin(a), -2.0) for a in np.linspace(0, 2 * math.pi, 181)] + [(0, 0, -2)]
    sim = cut(pocketed(hole), Tool3(1, 3.0, kind="bull", corner_r=0.5), ring)
    c = [c for c in K.causes(None, sim, S.verdict(sim)) if c["area_mm2"] > 0.1]
    assert kinds(c) == {"tool_too_big"} and "nose of tool 1" in c[0]["needs"] and c[0]["flat_d_mm"] > 3.0 > c[0]["ball_d_mm"]
    sim = cut(pocketed(hole), flat(), ring[:90])                     # half the ring: the tool fits and did not go there
    c, = K.causes(None, sim, S.verdict(sim))
    assert c["cause"] == "rest_missing" and c["tools"] == [1]
    x, y, z = c["centre"]
    assert math.hypot(x, y) <= 1.5 + 2e-3 and z == pytest.approx(-2.0) and math.hypot(x - c["where"][0], y - c["where"][1]) <= 1.5
    assert S.verdict(sim)["checks"]["leftover_unreachable"] and not S.verdict(sim)["pass"]


def test_shank_and_holder():
    """6 mm deep pocket, 20 mm wide: what limits is the wall beside the cutter, closed form: free length >= 6"""
    mesh = pocketed(box(-6, -4, 6, 4), depth=6.0, half=(9, 7))
    ask = lambda t: kinds_of(mesh, t)

    def kinds_of(m, t):
        sim = cut(m, t, px=0.15)
        v = S.verdict(sim)
        return {c["cause"]: c for c in K.causes(None, sim, v)[::-1]}, v
    near = np.array([[0.0, 3.9]])
    for t, ok in ((flat(flute_len=6.5), True), (flat(flute_len=4.0), False), (flat(flute_len=4.0, shank_d=2.4), True), (flat(flute_len=4.0, shank_d=4.0), False),
                  (flat(flute_len=7.0, holder=[[7.0, 30.0, 12.0]]), True), (flat(flute_len=5.0, shank_d=2.4, holder=[[5.5, 30.0, 12.0]]), False)):
        st, at = S.fits(mesh.triangles, t, near, [0.0], [-5.95], -9.0, 0.15)
        assert st[0] == ok, t
        got, v = ask(t)
        assert ("too_deep" in got) is (not ok)
        if not ok:
            c = got["too_deep"]
            assert c["short"][0]["needs_mm"] == pytest.approx(6.0, abs=1e-6) and "6.00 mm needed" in c["needs"]
            assert c["short"][0]["part"] == ("holder" if t.holder else "shank")
            assert v["leftover_unreachable"]["area_mm2"] >= c["area_mm2"] - c.get("pass_missing_too", {"area_mm2": 0})["area_mm2"] - 1e-6
    assert S.fits(mesh.triangles, flat(flute_len=4.0), near, [0.0], [-5.95], -9.0, 0.0)[0][0] == 1      # exactly touching: only the replay's pixel rule forbids it


def test_label_never_changes_the_verdict():
    """same leftover, same pass or fail as with the old pixel test; "report" mode, where a label decides, is the old one bit for bit"""
    for w in (2.5, 2.9, 3.2):
        for path in ((), [(-3.5, 0, -2), (3.5, 0, -2)]):
            sim = cut(pocketed(box(-5, -w / 2, 5, w / 2)), flat(), path if w > 3 else ())
            new, old = S.verdict(sim), S.verdict(sim, reach="pixel")
            assert new["pass"] == old["pass"] and new["leftover"] == old["leftover"] and new["gouge"] == old["gouge"]
            assert (new["_maps"]["left"] == old["_maps"]["left"]).all() and not (new["_maps"]["stuck"] & ~new["_maps"]["left"]).any()
            a, b = (S.verdict(sim, unreachable="report", reach=r) for r in ("exact", "pixel"))
            assert a["reach_test"] == "pixel" and a["checks"] == b["checks"] and (a["_maps"]["stuck"] == b["_maps"]["stuck"]).all()
    with pytest.raises(ValueError):
        S.verdict(sim, reach="guess")


def test_hidden_faces_drill_and_bugs():
    mesh = trimesh.creation.box((6, 6, 2))
    mesh.apply_translation([0, 0, -1])
    bar = trimesh.creation.cylinder(1.0, 20, sections=32)
    bar.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    bar.apply_translation([0, 0, -1.0])
    part = trimesh.boolean.union([mesh, trimesh.creation.box((2, 2, 1), trimesh.transformations.translation_matrix([4, 0, -0.5]))], engine="manifold")
    a, at = K.hidden_faces(part)
    assert a == pytest.approx(4.0, abs=0.01) and at[2] == pytest.approx(-1.0) and at[0] > 3      # underside of the 2 x 2 mm shelf

    class Up:
        def to_setup(self, q):
            return q

    class Down:
        def to_setup(self, q):
            return q * [1, -1, -1]
    assert K.hidden_faces(part, [Up(), Down()])[0] == pytest.approx(0.0, abs=1e-9) and K.hidden_faces(part, [Up()])[0] == pytest.approx(40.0, abs=0.01)
    sim = cut(part, flat(), [(-9, 0, -2)])
    sim.hf.z[:] = sim.target.T
    assert kinds(K.causes(part, sim, S.verdict(sim))) == {"wall_hidden"} and K.causes(None, sim, S.verdict(sim)) == []
    deep = cut(mesh, flat(), [(0, 0, 1), (0, 0, -0.5)])
    c = [c for c in K.causes(None, deep, S.verdict(deep)) if c["cause"] == "planner_bug"]
    assert c and "cuts into the part" in c[0]["needs"] and c[0]["depth_mm"] == pytest.approx(0.5)
    hole = pocketed(Point(0, 0).buffer(1.25, 32))
    drill, mill = Tool3(1, 2.5, kind="drill", flute_len=20.0), Tool3(2, 6.0, kind="flat", flute_len=20.0)
    sim = cut(hole, {1: drill, 2: mill}, [(0, 0, -2)])
    X, Y = np.meshgrid(sim.hf.xc, sim.hf.yc)
    r = np.hypot(X, Y)
    sim.hf.z[:] = np.where(r < 1.25, np.maximum(sim.hf.z, -2 + r / math.tan(math.radians(59))), sim.hf.z)        # 118 deg point, tip on the floor
    c, = [c for c in K.causes(None, sim, S.verdict(sim)) if c["area_mm2"] > 0.1]
    assert c["cause"] == "drill_point" and c["area_mm2"] == pytest.approx(math.pi * (1.2 ** 2 - (0.05 * math.tan(math.radians(59))) ** 2), rel=0.1)


def test_fits_agrees_with_dense_search():
    """random places in a part with slanted and vertical walls: no centre on a fine grid may beat a proof of "impossible", and every centre named must work"""
    part = pocketed(LineString([(-4, -2), (3, 1)]).buffer(1.6, 8).union(Point(2, 1).buffer(2.4, 12)))
    g, tri, n = np.random.default_rng(5), part.triangles, [0, 0]
    for t in (flat(3.0), Tool3(1, 3.0, kind="ball"), Tool3(1, 4.0, kind="bull", corner_r=0.6)):
        sf = F.Surface(tri, t, 0.0, -5.0)
        P = g.uniform((-5, -3.5), (4.5, 3.5), (40, 2))
        need = g.uniform(-2.0, -1.0, 40)
        st, at = S.fits(tri, t, P, np.zeros(40), need, -5.0)
        C = np.stack(np.meshgrid(np.arange(-7, 7, 0.04), np.arange(-6, 6, 0.04)), -1).reshape(-1, 2)
        z = sf.z(C)
        for p, nd, s, c in zip(P, need, st, at):
            r = np.hypot(*(C - p).T)
            ok = r <= t.r - F.RIM
            best = (z[ok] + t.profile(r[ok])).min()
            n[int(s == 1)] += 1
            assert s != 0 or best > nd
            if s == 1:
                assert c[2] == pytest.approx(sf.z(c[None, :2])[0]) and c[2] + t.profile(math.hypot(*(c[:2] - p))) <= nd + 1e-6
    assert min(n) > 10


def test_reach_finds_a_hole_hardly_wider_than_the_cutter():
    """planner side: a 3.000 mm flat in round holes, drawn 3.004 (inscribed: a few um less) and 2.99 mm. The search used to stop at 6 um and leave the hole full"""
    for d, hit in ((3.02, True), (3.004, True), (2.99, False)):
        m = pocketed(Point(0.0123, -0.0071).buffer(d / 2, 128))
        P = np.array([[0.0, 0.0], [0.5, 0.5]])
        C, h = F.reach(F.Mesh(m.triangles), flat(), P, np.zeros(2), np.full(2, -2.0), -5.0, lambda k, z: z + 2.0, 0.045)
        assert (h < -1.95).all() == hit, d
        assert not hit or len(C) and math.hypot(C[0][0] - 0.0123, C[0][1] + 0.0071) <= 0.5 * (d - 3.0) + 1e-6
