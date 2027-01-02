"""cam_finish: drop-cutter against closed forms, and finishing paths judged by an independent replay of their own G-code against the ANALYTIC surface
(not the mesh the planner saw). Simulation only, nothing cut."""
import math

import numpy as np
import pytest

nb = pytest.importorskip("numba")
pytest.importorskip("shapely")
import shapely  # noqa: E402

from phlasma.cad import cam as C  # noqa: E402
from phlasma.cad import cam3d_core as K  # noqa: E402
from phlasma.cad import cam_finish as F  # noqa: E402


def tool(d=6.0, kind="ball", rc=0.0, i=1):
    return K.Tool3(i, d, 3, kind=kind, corner_r=rc, vc_m_min=200.0, fz_mm=0.03)     # assumed demo inputs, not recommendations


# ---------------------------------------------------------------- independent checker: analytic surface points against the swept cutter

@nb.njit(cache=True)
def _ball_replay(S, R, x0, y0, px, Z, out):
    """out = min over path segments of (distance of each surface point to the swept ball + shaft) : > 0 stock left, < 0 gouge, along the normal"""
    ny, nx = Z.shape
    for k in range(S.shape[0]):
        a, b = S[k, 0], S[k, 1]
        u0, u1, u2 = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        L2, H2 = u0 * u0 + u1 * u1 + u2 * u2, u0 * u0 + u1 * u1
        m = R + 0.3
        i0, i1 = max(0, int((min(a[0], b[0]) - m - x0) / px)), min(nx, int((max(a[0], b[0]) + m - x0) / px) + 2)
        j0, j1 = max(0, int((min(a[1], b[1]) - m - y0) / px)), min(ny, int((max(a[1], b[1]) + m - y0) / px) + 2)
        for j in range(j0, j1):
            for i in range(i0, i1):
                p0, p1, p2 = x0 + i * px - a[0], y0 + j * px - a[1], Z[j, i] - a[2] - R
                t = min(max((p0 * u0 + p1 * u1 + p2 * u2) / L2, 0.0), 1.0) if L2 > 0 else 0.0
                d = math.sqrt((p0 - t * u0) ** 2 + (p1 - t * u1) ** 2 + (p2 - t * u2) ** 2)
                t = min(max((p0 * u0 + p1 * u1) / H2, 0.0), 1.0) if H2 > 0 else (0.0 if u2 > 0 else 1.0)
                if p2 > t * u2:                                     # beside the shaft above the ball centre
                    d = min(d, math.sqrt((p0 - t * u0) ** 2 + (p1 - t * u1) ** 2))
                if d - R < out[j, i]:
                    out[j, i] = d - R


@nb.njit(cache=True)
def _profile_replay(P, R, rc, x0, y0, px, Z, cs, out):
    ny, nx = Z.shape
    for k in range(P.shape[0]):
        x, y, z = P[k]
        for j in range(max(0, int((y - R - y0) / px)), min(ny, int((y + R - y0) / px) + 2)):
            for i in range(max(0, int((x - R - x0) / px)), min(nx, int((x + R - x0) / px) + 2)):
                r = math.sqrt((x0 + i * px - x) ** 2 + (y0 + j * px - y) ** 2)
                if r <= R:
                    q = max(r - (R - rc), 0.0)
                    e = (z + rc - math.sqrt(max(rc * rc - q * q, 0.0)) - Z[j, i]) * cs[j, i]
                    if e < out[j, i]:
                        out[j, i] = e


def replay(prog, t, fz, half, px=0.1, edit=None):
    """G-code out, parsed back, every move (rapids too) swept over surface points (px apart): (X, Y, signed leftover along the normal, parsed moves)"""
    g = C.parse_gcode(C.write_gcode(prog))
    assert not g["errors"]
    mv = [dict(m) for m in g["moves"]][1:]                           # the first move comes from the parser's made-up start at 0, 0, 0
    if edit:
        edit(mv)
    ax = np.arange(-half, half + 1e-9, px)
    X, Y = np.meshgrid(ax, ax)
    Z = fz(X, Y)
    e = 1e-5
    cs = 1 / np.sqrt(1 + ((fz(X + e, Y) - fz(X - e, Y)) / 2 / e) ** 2 + ((fz(X, Y + e) - fz(X, Y - e)) / 2 / e) ** 2)
    out = np.full(X.shape, 99.0)
    if t.kind == "ball":
        S = []
        for m in mv:
            p = C.arc_points(m, 0.05) if m["type"] == "arc" else np.array([m["start"], m["end"]])
            S += list(zip(p[:-1], p[1:]))
        _ball_replay(np.array(S, float), t.r, -half, -half, px, Z, out)
    else:
        P = []
        for m in mv:
            p = C.arc_points(m, 0.05) if m["type"] == "arc" else np.array([m["start"], m["end"]])
            n = int(math.dist(p[0], p[-1]) / 0.05) + 2 if len(p) == 2 else 0
            P.append(np.linspace(p[0], p[1], n) if n else p)
        _profile_replay(np.vstack(P), t.r, t.corner_r, -half, -half, px, Z, cs, out)
    return X, Y, out, mv


def grid_mesh(fz, half, n):
    g = np.linspace(-half, half, n + 1)
    X, Y = np.meshgrid(g, g)
    P = np.stack([X, Y, fz(X, Y)], -1)
    a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
    return np.concatenate([np.stack([a, b, c], 2).reshape(-1, 3, 3), np.stack([a, c, d], 2).reshape(-1, 3, 3)])


def revolve(prof, n=512):
    """surface of revolution from (r, z) points, inside out"""
    a = np.linspace(0, 2 * math.pi, n + 1)
    T = []
    for (r0, z0), (r1, z1) in zip(prof[:-1], prof[1:]):
        A = np.stack([r0 * np.cos(a), r0 * np.sin(a), np.full(n + 1, z0)], 1)
        B = np.stack([r1 * np.cos(a), r1 * np.sin(a), np.full(n + 1, z1)], 1)
        T.append(np.stack([A[:-1], B[:-1], B[1:]], 1))
        if r0 > 0:
            T.append(np.stack([A[:-1], B[1:], A[1:]], 1))
    return np.concatenate(T)


def box_tris(x0, y0, x1, y1, z0, z1):
    """a block: top and four walls"""
    p = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    T = [[(*p[0], z1), (*p[1], z1), (*p[2], z1)], [(*p[0], z1), (*p[2], z1), (*p[3], z1)]]
    for a, b in zip(p, p[1:] + p[:1]):
        T += [[(*a, z0), (*b, z0), (*b, z1)], [(*a, z0), (*b, z1), (*a, z1)]]
    return np.array(T, float)


def quad(x0, y0, x1, y1, z=0.0):
    return np.array([[(x0, y0, z), (x1, y0, z), (x1, y1, z)], [(x0, y0, z), (x1, y1, z), (x0, y1, z)]], float)


# ---------------------------------------------------------------- drop-cutter against closed forms

TOOLS = [("ball", 0.0), ("flat", 0.0), ("bull", 1.0), ("bull", 0.2)]
TOL = 1e-6


@pytest.mark.parametrize("kind,rc", TOOLS)
def test_drop_plane(kind, rc):
    """facet contact: tip = plane + rf tan(a) + rc (1/cos(a) - 1), normal = plane normal"""
    t = tool(6, kind, rc)
    for deg, az in ((0, 0), (12, 33), (45, 200), (80, 301)):
        a, b = math.radians(deg), math.radians(az)
        g = math.tan(a) * np.array([math.cos(b), math.sin(b)])
        q = quad(-40, -40, 40, 40)
        q[..., 2] = q[..., :2] @ g + 2
        xy = np.random.default_rng(1).uniform(-5, 5, (40, 2))
        z, n, p, ty = F.drop_cutter(q, t, xy)
        want = xy @ g + 2 + (t.r - t.corner_r) * math.tan(a) + t.corner_r * (1 / math.cos(a) - 1)
        assert np.abs(z - want).max() < TOL
        if deg:
            assert np.abs(n - np.array([-g[0], -g[1], 1]) * math.cos(a)).max() < 1e-6 and np.abs(p[:, 2] - p[:, :2] @ g - 2).max() < TOL


@pytest.mark.parametrize("kind,rc", TOOLS)
def test_drop_vertex_and_edge(kind, rc):
    t = tool(6, kind, rc)
    f = lambda r: float(t.profile(r))  # noqa: E731
    down = [(0, 0, 5), (30, 1, -900), (30, -1, -900)]                # one sharp vertex: its edges fall away too steeply to touch
    for r in (0.0, 1.3, 2.4, 2.95):
        z, _, _, ty = F.drop_cutter([down], t, [[-r, 0.0]])
        assert abs(z[0] - (5 - f(r))) < TOL and ty[0] == 3
    for m in (0.0, 0.4, 3.0):                                        # an edge along x with slope m, its facet vertical below it
        e = [(-40, 0, -40 * m), (40, 0, 40 * m), (40, 0, -500)]
        for d in (0.0, 0.7, 2.2, 2.9):
            z, n, p, ty = F.drop_cutter([e], t, [[1.0, d]])
            s = np.linspace(0, math.sqrt(9 - d * d), 200001)
            brute = (m * (1 + s) - t.profile(np.hypot(s, d) * (1 - 1e-12))).max()
            want = m * 1 + math.sqrt(9 - d * d) * math.sqrt(1 + m * m) - 3 if kind == "ball" else m * (1 + math.sqrt(9 - d * d)) if kind == "flat" else brute
            assert abs(z[0] - want) < TOL, (m, d)
            assert abs(n[0] @ [1, 0, m]) < 1e-6                      # the normal is square to the edge
    assert F.drop_cutter([down], t, [[-3.01, 0]])[0][0] == F.NONE


def test_drop_sphere():
    """on a faceted sphere of radius 20 the ball's tip is the offset sphere, to the facets' own chord error; halving the facets quarters the error"""
    t, xy = tool(), np.random.default_rng(2).uniform(-7, 7, (400, 2))
    f = lambda x, y: np.sqrt(400 - x * x - y * y)  # noqa: E731
    want = np.sqrt(23.0 ** 2 - (xy ** 2).sum(1)) - 3
    err = [np.abs(F.drop_cutter(grid_mesh(f, 12, n), t, xy)[0] - want).max() for n in (60, 120, 240)]
    assert err[2] < 2e-4 and err[0] / err[2] > 10                    # largest facet error 0.1^2 / 4 / (20 cos^3) = 1.7e-4


def test_drop_matches_brute_force_on_triangle_soup():
    """many random triangles through the grid = max over single triangles without it; and no dense point of any triangle is inside the cutter"""
    rng = np.random.default_rng(3)
    T = rng.uniform(-8, 8, (120, 1, 3)) + rng.uniform(-3, 3, (120, 3, 3))
    xy = rng.uniform(-12, 12, (60, 2))
    w = rng.dirichlet([1, 1, 1], 3000)
    for kind, rc in TOOLS:
        t = tool(5, kind, rc)
        z = F.drop_cutter(T, t, xy)[0]
        assert np.array_equal(z, F.Surface(F.Mesh(T, cell=0.7), t, z_floor=F.NONE).z(xy))
        assert np.abs(z - np.max([F.drop_cutter(q[None], t, xy)[0] for q in T], 0)).max() < 1e-9
        P = (w @ T).reshape(-1, 3)
        r = np.hypot(P[:, None, 0] - xy[:, 0], P[:, None, 1] - xy[:, 1])
        assert (np.where(r <= t.r, P[:, None, 2] - t.profile(r), -np.inf) <= z + 1e-9).all()


def test_effective_diameter():
    """Harvey Performance 15 deg tilt table (inches, same page as the formula): 1/2 at .050 -> .393, 1 at .010 -> .446, 1/4 at .020 -> .185, 1/8 at .050 -> .125"""
    for d, ap, want in ((0.5, 0.05, 0.393), (1, 0.01, 0.446), (0.25, 0.02, 0.185), (0.125, 0.05, 0.125)):
        assert abs(F.ball_effective_diameter(d, ap, 15) - want) < 6e-4
    assert abs(F.ball_effective_diameter(6, 0.1) - 2 * math.sqrt(0.1 * 5.9)) < 1e-12 and F.ball_effective_diameter(6, 3) == 6
    assert abs(F.scallop_height(3, F.stepover_for_scallop(3, 0.01)) - 0.01) < 1e-12


# ---------------------------------------------------------------- raster

def test_raster_scallop_on_a_plane_matches_theory():
    """plane tilted 25 deg across the feed, 0.5 mm stepover in XY: cusps of R - sqrt(R^2 - (s/2)^2) with s = 0.5 / cos 25"""
    a = math.radians(25)
    f = lambda x, y: y * math.tan(a)  # noqa: E731
    p, t = C.Program(safe_z=15), tool()
    st = F.raster(p, grid_mesh(f, 10, 1), t, stepover=0.5, tol=0.002, z_floor=-20)
    X, Y, e, _ = replay(p, t, f, 9.5, 0.05)
    want = F.scallop_height(3, st["step_max"] / math.cos(a))
    assert e.min() > -1e-3 and abs(e.max() - want) < 2.2e-3 and e.max() > 0.9 * want
    assert p.moves[-1]["end"][2] == 15 and p.moves[1]["start"][2] == 15


K0 = 2 * math.pi / 20


def sine(x, y):
    return 3.0 * np.sin(K0 * x) * np.sin(K0 * y)                     # slopes to 43 deg, saddles, smallest radius 3.4 mm


@pytest.fixture(scope="module")
def egg():
    t, tri = tool(4), grid_mesh(sine, 9, 180)
    p = C.Program(safe_z=10)
    return t, tri, p, F.raster(p, tri, t, scallop=0.01, tol=0.005, angle=30)


def inner(X, Y, h=8.5):
    return np.maximum(abs(X), abs(Y)) < h


def test_raster_sine_surface(egg):
    t, tri, p, st = egg
    X, Y, e, _ = replay(p, t, sine, 9)
    m = inner(X, Y)
    assert e[m].min() > -1.5e-3 and e[m].max() < 0.01 + 0.005 + 1e-3      # gouge: mesh error 0.1^2 / 8 / 3.4; leftover: scallop + tol
    assert e[m].max() > 0.008 and st["retracts"] == 1
    assert F.check_moves(p, tri, t, tol=0.005 / 8)["bad"] == 0       # the planner's own promise: tol / 8 between samples


def test_checkers_catch_broken_paths(egg):
    t, tri, p, _ = egg

    def dip(mv):
        k = len(mv) // 2
        mv[k]["end"] = mv[k + 1]["start"] = tuple(np.array(mv[k]["end"]) - [0, 0, 0.05])

    def skip(mv):                                                    # lift a stretch of the path: a strip stays uncut
        for m in mv[len(mv) // 2:len(mv) // 2 + 60]:
            m["start"], m["end"] = (*m["start"][:2], 9.0), (*m["end"][:2], 9.0)
    X, Y, e, _ = replay(p, t, sine, 9, edit=dip)
    assert e[inner(X, Y)].min() < -0.03
    X, Y, e, _ = replay(p, t, sine, 9, edit=skip)
    assert e[inner(X, Y)].max() > 0.02
    q = C.Program(safe_z=10)
    q.moves, q.pos = [dict(m) for m in p.moves], p.pos
    dip(q.moves)
    assert F.check_moves(q, tri, t, tol=0.01)["bad"] >= 1


def test_leave_and_boundary_and_floor():
    t, tri = tool(4), grid_mesh(sine, 9, 90)
    p = C.Program(safe_z=10)
    F.raster(p, tri, t, scallop=0.02, leave=0.3, boundary=(-5, -5, 5, 5), overrun=0.0, z_floor=-1.0)
    X, Y, e, mv = replay(p, t, sine, 9)
    assert e.min() > 0.29                                            # 0.3 stays on, minus the mesh error
    m = inner(X, Y, 4.0) & (sine(X, Y) > 0.0)
    assert e[m].max() < 0.3 + 0.02 + 0.01 + 1e-3
    E = np.array([q["end"] for q in mv])
    assert abs(E[:, :2]).max() < 5 + 1e-4 and E[:, 2].min() >= -1 - 1e-4
    p = C.Program(safe_z=10)                                         # over the edge of a plate 8 mm thick: stops at the floor given
    F.raster(p, box_tris(-5, -5, 5, 5, -8, 0), t, stepover=1.0, z_floor=-0.5)
    E = np.array([q["end"] for q in p.moves if q["type"] != "tool"])
    assert abs(E[:, 2].min() + 0.5) < 1e-9 and abs(E[:, 0]).max() > 7
    with pytest.raises(ValueError):
        F.raster(C.Program(safe_z=1), tri, t, stepover=1.0)
    with pytest.raises(ValueError):
        F.raster(p, tri, t)


# ---------------------------------------------------------------- waterline, steep/shallow

W = math.radians(75)
R1 = 4 + 8 / math.tan(W)


def cone(x, y):
    return np.clip((R1 - np.hypot(x, y)) * math.tan(W), 0, 8)


@pytest.fixture(scope="module")
def cone_tri():
    return revolve([(0, 8), (4, 8), (R1, 0), (16, 0)], 720)          # facet sagitta 6e-5 mm


def reachable(X, Y, rc):
    """the floor/wall corner (105 deg) keeps the cutter's fillet: tangent length rc / tan(52.5)"""
    q, f = R1 - np.hypot(X, Y), rc / math.tan(math.radians(52.5))
    return (q > f * math.cos(W) + 0.01) | (q < -f - 0.01)


def test_waterline_contour_accuracy(cone_tri):
    """on a 75 deg cone the tool centre runs on circles of radius R1 - (z + R) / tan W + R / sin W: every point of every line and arc within 0..tol"""
    t, p = tool(), C.Program(safe_z=12)
    st = F.waterline(p, cone_tri, t, stepdown=1.0, z_top=6.0, z_bottom=1.0, tol=0.01, boundary=(-10, -10, 10, 10))
    assert st["levels"] == 5 and st["arcs"] >= 10
    n = 0
    for m in C.parse_gcode(C.write_gcode(p))["moves"]:
        if m["tag"] == "finish_waterline":
            P = C.arc_points(m, 0.05) if m["type"] == "arc" else np.linspace(m["start"], m["end"], 50)
            off = np.hypot(P[:, 0], P[:, 1]) - (R1 - (P[:, 2] + 3) / math.tan(W) + 3 / math.sin(W))
            assert -3e-4 < off.min() and off.max() < 0.01
            a, b = P[0], P[1]
            assert a[0] * b[1] - a[1] * b[0] < 0                     # clockwise round an island: climb
            n += 1
    assert n > 10


@pytest.mark.parametrize("kind,rc", [("ball", 0.0), ("bull", 1.0)])
def test_finish_cone_no_gap(cone_tri, kind, rc):
    """scallop 0.01 + tol 0.01 holds on top, wall, floor and where the two strategies meet"""
    t, p = tool(6, kind, rc), C.Program(safe_z=12)
    st = F.finish(p, cone_tri, t, scallop=0.01, tol=0.01, boundary=(-9, -9, 9, 9))
    X, Y, e, mv = replay(p, t, cone, 9)
    m = reachable(X, Y, t.corner_r)
    assert e[m].min() > -1e-3 and e[m].max() < 0.01 + 0.01 + 1e-3
    tags = {q["tag"] for q in mv}
    assert {"finish_waterline", "finish_raster", "finish_raster_outline"} <= tags and st["waterline"]["arcs"] > 0
    assert F.check_moves(p, cone_tri, t, tol=5e-4)["bad"] == 0
    half = [q for q in p.moves if not str(q.get("tag")).startswith("finish_waterline")]      # without the waterlines the wall is not done
    p.moves = half
    assert replay(p, t, cone, 9)[2][m].max() > 0.1


def test_entries_are_gentle(cone_tri):
    """a plunge ends clear of the part all round, rapids keep 1 mm (`stock`) off it, the last bit is a ramp or a tangent arc"""
    t, p = tool(), C.Program(safe_z=12)
    F.finish(p, cone_tri, t, scallop=0.05, boundary=(-9, -9, 9, 9))
    sf, far = F.Surface(cone_tri, t), F.Surface(cone_tri, t, leave=0.99)
    n = 0
    for a, b in zip(p.moves, p.moves[1:]):
        if a.get("tag") == "plunge":
            n += 1
            assert a["end"][2] - sf.z([a["end"][:2]])[0] > 0.15 and b["tag"] in ("lead", "entry")
        if a["type"] == "rapid":
            assert far.clearance([a["start"], a["end"]]) > -1e-6 or a["end"][2] > a["start"][2]
        if a.get("tag") == "lead" and a["end"][2] < a["start"][2]:
            assert a["type"] == "arc"
    assert n >= 2


def test_finish_demo_dome():
    """cap R 30 on a plate. The crease at r 22.36 is jagged in this mesh, and the ball keeps a fillet between r 21.51 and 23.67: that ring is not judged"""
    t, p, tri = tool(10), C.Program(safe_z=15), K.demo_dome()
    st = F.finish(p, tri, t, scallop=0.02, split_deg=40)
    f = lambda x, y: np.maximum(np.sqrt(np.maximum(900 - x * x - y * y, 0)) - 20, 0)  # noqa: E731
    X, Y, e, _ = replay(p, t, f, 30, 0.2)
    c = math.sqrt(35.0 ** 2 - 25.0 ** 2)                             # ball centre touching both
    r = np.hypot(X, Y)
    m = (r < c * 30 / 35 - 0.02) | (r > c + 0.02)
    assert e[m].min() > -1.5e-3 and e[m].max() < 0.02 + 0.01 + 1e-3
    assert st["waterline"]["levels"] > 3


# ---------------------------------------------------------------- rest, pencil

def corner():
    return np.concatenate([quad(-10, -10, 6, 6), box_tris(6, -10, 10, 10, 0, 5), box_tris(-10, 6, 6, 10, 0, 5)])


def test_flat_cutter_walls_and_floor():
    """flat end mill, square corner: floor exact, walls 0..tol, never in them"""
    f = lambda x, y: np.where((x >= 6) | (y >= 6), 5.0, 0.0)  # noqa: E731
    t, tri, p = tool(6, "flat"), corner(), C.Program(safe_z=12)
    F.finish(p, tri, t, scallop=0.05, tol=0.01)
    X, Y, e, mv = replay(p, t, f, 9.9)
    edge = np.minimum(abs(X - 6), abs(Y - 6)) < 0.02                 # not judged: on the step itself, and the round that a 3 mm radius leaves in the corner
    round_ = (X > 3) & (Y > 3) & (X < 6) & (Y < 6) & (np.hypot(X - 3, Y - 3) > 3 - 0.02)
    assert abs(e[~edge & ~round_]).max() < 1e-4                      # wall tops and floor
    P = np.array([m["end"] for m in mv if m["end"][2] < 4.99 and min(m["end"][:2]) > -9])
    gap = np.minimum(3 - P[:, 0], 3 - P[:, 1])[(P[:, 0] < 6) & (P[:, 1] < 6)]
    assert -1e-4 < gap.min() < 0.01                                  # the wall passes stand 0..tol off


def test_rest_and_pencil_reach_the_corner():
    """floor with two walls: after a 10 mm ball, a 4 mm ball cuts only near the walls and leaves no more on the floor than its own fillet + scallop + tol"""
    f = lambda x, y: np.where((x >= 6) | (y >= 6), 5.0, 0.0)  # noqa: E731
    big, sm, tri = tool(10), tool(4, i=2), corner()
    p = C.Program(safe_z=12)
    st = F.rest(p, tri, sm, big, scallop=0.01)
    X, Y, e, mv = replay(p, sm, f, 9.9)
    floor = (X < 5.99) & (Y < 5.99)
    best = lambda r: np.sqrt((X - np.minimum(X, 6 - r)) ** 2 + (Y - np.minimum(Y, 6 - r)) ** 2 + r * r) - r  # noqa: E731
    need = floor & (np.minimum(6 - X, 6 - Y) < 4.0)
    assert e.min() > -1e-3
    e = np.minimum(e, best(5.0))                                     # the big tool's pass at its best
    assert (e - best(2.0))[floor].max() < 0.02 + 0.01 + 0.01 and (best(5.0) - best(2.0))[need].max() > 1.0
    assert 20 < st["rest_area"] < 120 and st["pencil"]["creases"] >= 1
    far = [q for q in mv if "rest" in str(q["tag"]) and max(q["end"][:2]) < 0.0]
    assert not far                                                   # open floor is left alone
    q = C.Program(safe_z=12)
    F.pencil(q, tri, sm)
    on = [m["end"] for m in q.moves if m.get("tag") == "finish_pencil" and m["end"][2] < 0.05 and min(m["end"][:2]) > -10]
    assert len(on) >= 2 and all(min(abs(a[0] - 4), abs(a[1] - 4)) < 0.04 for a in on)
    same = C.Program(safe_z=12)
    assert F.rest(same, grid_mesh(lambda x, y: 0 * x, 8, 4), sm, big)["loops"] == 0        # nothing to do on a plate
    with pytest.raises(ValueError):
        F.rest(p, tri, big, sm)


def test_quick_searches_give_the_plain_answer():
    """binned _useful, _serve and highest() against one look at every pair; z(most) against z(); squeeze() with a lower bound for the shank against without"""
    from phlasma.cad.cam3d_core import HeightField
    g = np.random.default_rng(0)
    for t in range(40):
        n, m, W, R = int(g.integers(1, 120)), int(g.integers(1, 400)), g.uniform(0.2, 20, 2), g.uniform(0.2, 6)
        rc, grow = R * g.choice([0, 0.3, 1.0]), g.uniform(0, 0.1)
        P, C, zc = g.random((n, 2)) * W, np.round(g.random((m, 2)) * W, 1), np.round(g.uniform(-3, 3, m), 1)        # rounded: equals occur
        h = g.uniform(-2, 4, n)
        need = h - g.uniform(-0.2, 2, n)
        d = np.hypot(*(C[:, None] - P[None]).transpose(2, 0, 1))
        f = lambda x: np.where(x <= R - rc, 0.0, rc - np.sqrt(np.maximum(rc ** 2 - np.maximum(x - R + rc, 0) ** 2, 0)))  # noqa: E731
        e = np.maximum(d - grow, 0)
        out = np.zeros(m, bool)
        F._useful(*F._cells(P, need), C, zc, grow, R, rc, out)
        assert np.array_equal(out, ((e <= R - F.RIM) & (zc[:, None] + f(e) <= need)).any(1))
        H, pick, V = h.copy(), [], np.where(d <= R - F.RIM, zc[:, None] + f(d), np.inf)
        for q in np.argsort(-h):
            if H[q] > need[q] and V[:, q].min() < need[q] + 1e-9:
                pick.append(int(V[:, q].argmin()))
                H = np.minimum(H, V[pick[-1]])
        got = h.copy()
        assert F._serve(P, need, got, C, zc, R, rc).tolist() == pick and np.allclose(got, H, atol=1e-12)
    z = np.round(np.cumsum(g.normal(size=(300, 260)), 1), 1)
    hf, P = HeightField(0.0, 0.0, 0.1, z), g.uniform(-3, 30, (3000, 2))
    for r in (1.5, 4.0):
        a = np.empty(len(P))
        F._highest(z, 0.0, 0.0, 0.1, P, r, a)
        assert np.array_equal(F.highest(hf, P, r), a)
    import trimesh
    a, b = trimesh.creation.box((20, 16, 8)), trimesh.creation.box((6, 3.0, 6))
    b.apply_translation([0, 0, 3])
    sf = F.Surface(F.Mesh(trimesh.boolean.difference([a, b], engine="manifold").triangles), K.Tool3(1, 2.99, 1, "flat"))
    P = g.uniform(-9, 9, (2000, 2))
    w = sf.z(P)
    for most in (np.full(2000, 3.0), w, w - 1e-6):
        q = sf.z(P, most)
        assert np.array_equal(q[w <= most], w[w <= most]) and (q[w > most] > most[w > most]).all()

    def lift(p):
        return np.where(p[:, 0] > 0.5, 2.0, -9.0)
    X, Y = np.meshgrid(np.linspace(-2.9, 2.9, 20), np.linspace(-1.4, 1.4, 8))
    P, h = np.column_stack([X.ravel(), Y.ravel()]), np.full(X.size, 4.0)
    plain = F.squeeze(sf.mesh, sf.tool, P, h, h * 0 + 0.05, -4.0, lift)

    def bounded(p):
        return lift(p)
    bounded.low = lambda p, d: np.where(p[:, 0] - d > 0.5, 2.0, -9.0)
    quick = F.squeeze(sf.mesh, sf.tool, P, h, h * 0 + 0.05, -4.0, bounded)
    assert len(plain[0]) and np.array_equal(plain[0], quick[0]) and np.array_equal(plain[1], quick[1]) and 0 < (plain[1] > 1).sum() < len(P)
