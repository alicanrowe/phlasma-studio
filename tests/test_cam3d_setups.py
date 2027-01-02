"""Setups at any angle: the judge of the finished part against closed forms, the stock a later setup finds, and the chain plan -> post -> replay -> judge with the
faults that several setups add (tilt, zero, order, a setup left out). Simulation only, nothing run on a machine."""
import copy
import json
import math
import os

import numpy as np
import pytest

pytest.importorskip("numba")
trimesh = pytest.importorskip("trimesh")
from phlasma.cad import cam3d as M, cam3d_parts as Q, cam3d_setups as S  # noqa: E402
from phlasma.cad.cam3d_core import HeightField  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

LOG = lambda *a, **k: None  # noqa: E731
INF = np.inf


def _field(setup, block, px, f):
    """HeightField of a closed form f(x, y) in the setup"""
    x0, y0, nx, ny, _, _ = S.frame(setup, block, px)
    h = HeightField(x0, y0, px, np.zeros((ny, nx)))
    return h.like(f(*np.meshgrid(h.xc, h.yc)))


def _judge(mesh, block, done, px=0.1, **kw):
    return S.judge_all(mesh, block, done, px, lattice=3e5, **kw)


# ---------------------------------------------------------------- poses

def test_poses_turn_there_and_back():
    for u in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 2, 0.3), (0.5, 0, 0.8660254)):
        s = S.orient(u, 17.0, (1.0, -2.0, 3.0))
        p = np.random.default_rng(1).normal(size=(50, 3)) * 20
        assert np.allclose(s.to_part(s.to_setup(p)), p, atol=1e-12) and np.allclose(s.to_setup(s.origin), 0)
        assert np.allclose(s.to_setup(s.origin + np.array(u) / np.linalg.norm(u)), [0, 0, 1])
    assert np.array_equal(S.orient((0, 0, 1)).R, np.eye(3)) and np.allclose(S.orient((0, 0, -1)).R, np.diag([1, -1, -1]))
    with pytest.raises(ValueError):
        S.orient((0, 0, 0))
    with pytest.raises(ValueError):
        S.Setup(np.diag([1, 1, -1.0]))


# ---------------------------------------------------------------- judge, closed forms

R0, BALL = 6.0, (-7.0, -7.0, -7.0, 7.0, 7.0, 7.0)
SIX = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]


def _ball(ups, half_deg, r=R0, shift=0.0):
    """every setup takes all but a sphere of radius r down to half_deg from its pole. Six caps of 56 deg cover the sphere (the corner of a cube is 54.74 deg off its axes)"""
    a = math.radians(half_deg)

    def cap(X, Y):
        q = np.hypot(X - shift, Y)
        return np.where(q < r * math.sin(a), np.sqrt(np.maximum(r * r - q * q, 0)), r * math.cos(a))
    return [(S.orient(u), _field(S.orient(u), BALL, 0.1, cap)) for u in ups]


@pytest.fixture(scope="module")
def sphere():
    return trimesh.creation.icosphere(5, R0)


@pytest.mark.parametrize("ups,half", [(SIX[4:], 90.0), (SIX, 56.0)])
def test_sphere_from_two_and_from_six_setups(sphere, ups, half):
    r = _judge(sphere, BALL, _ball(ups, half))
    assert r["pass"] and r["worst_above"]["mm"] < 0.005 and r["worst_below"]["mm"] < 0.005, (r["gouge"], r["leftover"])
    assert abs(r["volume_mm3"] - 4 / 3 * math.pi * R0 ** 3) < 8.0
    big = _judge(sphere, BALL, _ball(ups, half, R0 + 0.08))                       # 0.08 mm too much everywhere, limit 0.05
    assert not big["pass"] and big["gouge"]["depth_mm"] == 0 and abs(big["leftover"]["depth_mm"] - 0.08) < 0.02
    small = _judge(sphere, BALL, _ball(ups, half, R0 - 0.05))
    assert not small["pass"] and abs(small["gouge"]["depth_mm"] - 0.05) < 0.003


def test_sphere_with_caps_that_do_not_meet_keeps_eight_corners(sphere):
    """caps of 50 deg: along (1, 1, 1) the stock reaches sqrt(3) R cos 50, and there are eight such corners"""
    r = _judge(sphere, BALL, _ball(SIX, 50.0))
    assert len(r["leftover"]["islands"]) == 8 and r["gouge"]["depth_mm"] == 0
    assert abs(r["leftover"]["depth_mm"] - R0 * (math.sqrt(3) * math.cos(math.radians(50)) - 1)) < 0.03 + 0.15
    r = _judge(sphere, BALL, _ball(SIX, 56.0)[:5])                                   # one setup left out: the far pole, block face 7 - 6 = 1 and corners beyond
    assert r["leftover"]["islands"][0]["depth_mm"] > 1.0


def _hole_box(deg=30.0, r=2.5):
    """20 x 16 x 8 box, a round hole through its middle tilted by deg about Y, and the direction of that hole"""
    b, c = trimesh.creation.box((20, 16, 8)), trimesh.creation.cylinder(radius=r, height=40, sections=256)
    c.apply_transform(trimesh.transformations.rotation_matrix(math.radians(deg), [0, 1, 0]))
    return trimesh.boolean.difference([b, c], engine="manifold"), (-10.0, -8.0, -4.0, 10.0, 8.0, 4.0), (math.sin(math.radians(deg)), 0, math.cos(math.radians(deg)))


def _hole(up, block, r=2.5, origin=(0, 0, 0), down=-INF):
    s = S.orient(up, 0.0, origin)
    return s, _field(s, block, 0.05, lambda X, Y: np.where(np.hypot(X, Y) < r, down, INF))


def test_tilted_hole_in_a_finished_block_closed_form():
    m, B, up = _hole_box()
    good = _judge(m, B, [_hole(up, B)], 0.2)
    assert good["pass"] and abs(good["volume_mm3"] - m.volume) < 3.0, good
    t = math.radians(30.5)
    bad = _judge(m, B, [_hole((math.sin(t), 0, math.cos(t)), B)], 0.2)              # 0.5 deg too far: at the rims 4 / cos 30 from the middle
    assert not bad["pass"] and bad["gouge"]["depth_mm"] == pytest.approx(4 / math.cos(math.radians(30)) * math.radians(0.5), abs=0.06)
    off = _judge(m, B, [_hole(up, B, origin=(0.0, 0.1, 0.0))], 0.2)                  # zero 0.1 mm off
    assert not off["pass"] and 0.05 < off["gouge"]["depth_mm"] <= 0.101
    thin = _judge(m, B, [_hole(up, B, r=2.3)], 0.2)                                  # 0.2 mm left on the wall: over the stated skin of limit + 1.41 px
    assert thin["hidden"]["skin_mm"] < 0.2 and not thin["pass"] and thin["leftover"]["depth_mm"] == pytest.approx(0.2, abs=0.08) and thin["gouge"]["depth_mm"] == 0
    none = _judge(m, B, [], 0.2)
    assert not none["pass"] and none["leftover"]["depth_mm"] == pytest.approx(2.5, abs=0.25)
    blind = _judge(m, B, [_hole(up, B, down=-1.0)], 0.2)                             # stops inside
    assert not blind["pass"] and blind["gouge"]["depth_mm"] == 0


def test_cut_through_a_wall_into_a_cavity_is_a_gouge():
    """the cut ends in the air of a cavity: its end is near the surface, the wall it went through is 3 mm thick"""
    a, b = trimesh.creation.box((20, 16, 12)), trimesh.creation.box((30, 8, 6))
    m, B = trimesh.boolean.difference([a, b], engine="manifold"), (-10, -8, -6, 10, 8, 6)
    side = S.orient((1, 0, 0))
    slot = (side, _field(side, B, 0.1, lambda X, Y: np.where((abs(X) < 4) & (abs(Y) < 3), -INF, INF)))
    assert _judge(m, B, [slot])["pass"]
    up = S.orient((0, 0, 1))
    r = _judge(m, B, [slot, (up, _field(up, B, 0.1, lambda X, Y: np.where(np.hypot(X, Y) < 2, 2.99, INF)))])
    assert not r["pass"] and r["gouge"]["islands"][0]["setup"] == 2 and r["gouge"]["depth_mm"] == pytest.approx(1.5, abs=0.1)


def test_prism_from_four_setups():
    """square prism turned 45 deg in its block: four setups, each one of the slanted faces, closed form in every detail"""
    h, L = 5.0, 12.0
    m = trimesh.creation.box((2 * h, L, 2 * h))
    m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 4, [0, 1, 0]))
    w = h * math.sqrt(2)
    B = (-w, -L / 2, -w, w, L / 2, w)
    c = math.sqrt(0.5)
    done = [(S.orient(u), _field(S.orient(u), B, 0.1, lambda X, Y: np.full(X.shape, h))) for u in ((c, 0, c), (-c, 0, -c), (-c, 0, c), (c, 0, -c))]
    r = _judge(m, B, done)
    assert r["pass"] and r["worst_above"]["mm"] < 1e-6 and abs(r["volume_mm3"] - m.volume) < 6.0
    left = _judge(m, B, done[:3])["leftover"]
    assert left["depth_mm"] == pytest.approx(w * math.sqrt(2) - h, abs=0.1) and len(left["islands"]) == 1 and left["volume_mm3"] == pytest.approx((8 * h * h - 4 * h * h) / 4 * L, rel=0.05)
    assert _judge(m, B, [(s.at(0.03 * s.up), hf) for s, hf in done])["pass"] and not _judge(m, B, [(s.at(-0.03 * s.up), hf) for s, hf in done])["pass"]


# ---------------------------------------------------------------- what a later setup finds

@pytest.mark.parametrize("film,ok", [(0.0, True), (4e-4, True), (-4e-4, True), (1.1e-3, False), (0.01, False), (0.06, False)])
@pytest.mark.parametrize("up", [(0, 0, 1), (0, 0, -1), (1, 0, 0)])
def test_film_on_the_face_of_the_block(film, ok, up):
    """plate flush with the block's face away from the tool, cut round down to `film` above that face. Under FILM = 0.001 mm the cut is through (G-code is written to
    0.0001); anything thicker is a sheet of stock that reaches 2 sqrt 2 mm from the part's corners, whatever its thickness"""
    assert S.FILM == 1e-3
    s = S.orient(up)
    mesh = trimesh.creation.box((10, 10, 5))
    mesh.apply_transform(np.vstack([np.column_stack([s.R.T, [0, 0, 0]]), [0, 0, 0, 1]]))
    c = s.to_part(np.array([[-7, -7, -2.5], [7, 7, 2.5]], float))
    block = (*c.min(0), *c.max(0))
    f = _field(s, block, 0.1, lambda X, Y: np.where(np.maximum(abs(X), abs(Y)) < 5, 2.5, -2.5 + film))
    r = _judge(mesh, block, [(s, f)])
    assert r["pass"] == ok and not r["gouge"]["islands"], r["leftover"]
    if not ok:
        assert r["leftover"]["depth_mm"] == pytest.approx(2 * math.sqrt(2), abs=0.15)
    both = [(s, _field(s, block, 0.1, lambda X, Y: np.where(np.maximum(abs(X), abs(Y)) < 5, 2.5, 0.0))),                 # the same film between two setups
            (S.orient(-np.array(up)), _field(S.orient(-np.array(up)), block, 0.1, lambda X, Y: np.where(np.maximum(abs(X), abs(Y)) < 5, 2.5, film)))]
    assert _judge(mesh, block, both)["pass"] == ok


def test_what_is_empty_from_below():
    """first setup from +z to z = -1 on the right half; seen from -z the right half is empty under z' = 1, the rest holds stock; a cut from the side counts for nothing"""
    B, a, b, c = (-4, -4, -3, 4, 4, 3), S.orient((0, 0, 1)), S.orient((0, 0, -1)), S.orient((1, 0, 0))
    half = (a, _field(a, B, 0.1, lambda X, Y: np.where(X > 0, -1.0, INF)))
    side = (c, _field(c, B, 0.1, lambda X, Y: 0 * X))
    u = S.stock_under(b, [half, side], B, 0.1)
    hf = S.stock_top(b, [half], B, 0.1)
    x = b.to_part(np.column_stack([hf.xc, 0 * hf.xc, 0 * hf.xc]))[:, 0]
    assert np.allclose(u[:, x > 0.06], 1.0) and np.isneginf(u[:, x < -0.01]).all()
    assert (hf.z == 3).all() and np.isneginf(S.stock_under(b, [side], B, 0.1)).all()


def test_stock_seen_by_a_later_setup():
    B = (-10.0, -8.0, -4.0, 10.0, 8.0, 4.0)
    c = math.radians(30)
    tilt = S.orient((math.sin(c), 0, math.cos(c)))
    h = S.stock_top(tilt, [], B, 0.1)                                                 # the bare block: max over its corners' edges, closed form
    X, _ = np.meshgrid(h.xc, h.yc)
    xe = 10 * math.cos(c) - 4 * math.sin(c)                                           # the edge x = 10, z = 4
    top = np.where(X <= xe, (4 + X * math.sin(c)) / math.cos(c), (10 - X * math.cos(c)) / math.sin(c))
    lowest = h.z.min()
    on = (np.abs(X) < 10 * math.cos(c) + 4 * math.sin(c) - 0.05) & (np.abs(_) < 8)
    assert np.abs(h.z - top)[on].max() < 1e-9 and (h.z[~on & (np.abs(X) > 10.7)] == lowest).all()
    up, dn = S.orient((0, 0, 1)), S.orient((0, 0, -1))
    pocket = (up, _field(up, B, 0.1, lambda X, Y: np.where((abs(X - 2) < 3) & (abs(Y) < 2), -1.0, INF)))
    h = S.stock_top(up, [pocket], B, 0.1)                                             # same direction: the same map
    X, Y = np.meshgrid(h.xc, h.yc)
    assert np.array_equal(h.z, np.where((abs(X - 2) < 3) & (abs(Y) < 2), -1.0, 4.0))
    assert (S.stock_top(dn, [pocket], B, 0.1).z == 4.0).all()                          # from behind it is not seen
    hole = (up, _field(up, B, 0.1, lambda X, Y: np.where(np.hypot(X, Y) < 2, -INF, INF)))
    assert (S.stock_top(dn, [hole], B, 0.1).z < -3.99).sum() * 0.01 == pytest.approx(4 * math.pi, rel=0.02)
    both = (dn, _field(dn, B, 0.1, lambda X, Y: np.where((abs(X - 2) < 3) & (abs(Y) < 2), 1.0, INF)))
    h = S.stock_top(up, [pocket, both], B, 0.1)                                       # two pockets that meet at z = -1: nothing between them
    assert (h.z[(abs(X - 2) < 2.9) & (abs(Y) < 1.9)] == h.z.min()).all()
    side = S.orient((1, 0, 0))
    wall = S.stock_top(side, [hole], B, 0.1)
    assert (wall.z == 10.0).all() and S.stock_has(np.array([[0, 0, 0], [5, 0, 0.0]]), B, [hole]).tolist() == [False, True]


def test_holding_reports_the_cut_free_part():
    m = trimesh.creation.box((10, 10, 4))
    B = (-7, -7, -4, 7, 7, 3)
    up, dn = S.orient((0, 0, 1)), S.orient((0, 0, -1))
    ring = lambda z: lambda X, Y: np.where(np.maximum(abs(X), abs(Y)) < 5, INF, z)  # noqa: E731
    one = [(up, _field(up, B, 0.1, ring(-2.0)))]
    a, b = S.holding(m, B, one), S.holding(m, B, [*one, (dn, _field(dn, B, 0.1, ring(1.0)))])
    assert a["pass"] and a["raw_faces_mm2"]["-z"] == pytest.approx(196, rel=0.03) and a["through_mm"] >= 2
    c = S.holding(m, B, [*one, (dn, _field(dn, B, 0.1, ring(2.0)))])                    # nothing left round it, its own top and bottom are still raw
    assert b["raw_faces_mm2"]["-x"] == c["raw_faces_mm2"]["-x"] == 0 and c["raw_faces_mm2"]["-z"] == pytest.approx(100, rel=0.05)
    free = S.holding(m, B, [(up, _field(up, B, 0.1, lambda X, Y: np.where(np.maximum(abs(X), abs(Y)) < 5, 2.0, -2.1))), (dn, _field(dn, B, 0.1, lambda X, Y: 0 * X + 2.0))])
    assert not free["pass"] and free["through_mm"] == 0


# ---------------------------------------------------------------- the whole chain

def _tool(i, kind, d, fl, **k):
    return {"id": i, "d": d, "flutes": 2, "kind": kind, "vc_m_min": 100.0, **({"fn_mm": 0.05, "point_deg": 118.0} if kind == "drill" else {"fz_mm": 0.03}), "max_rpm": 18000, "flute_len": fl, **k}


def _tilt_job(path):
    """box with two holes at 30 deg: the holes first, in the whole block, then top and underside"""
    b = trimesh.creation.box((24, 14, 8))
    c = []
    for x in (-6, 6):
        q = trimesh.creation.cylinder(radius=2.5, height=40, sections=128)
        q.apply_transform(trimesh.transformations.rotation_matrix(math.radians(30), [0, 1, 0]))
        q.apply_translation([x, 0, 0])
        c.append(q)
    trimesh.boolean.difference([b, *c], engine="manifold").export(path / "tilt.stl")
    at, a = [[-6, 0, -4], [6, 0, -4]], math.radians(30)
    hold = [[30.0, 60.0, 30.0]]
    return {"_dir": str(path), "mesh": "tilt.stl", "controller": "linuxcnc", "stock": {"margin_mm": 1.0, "top_mm": 0.5, "bottom_mm": 1.0},
            "tools": [_tool(1, "flat", 6.0, 20.0, holder=hold), _tool(2, "drill", 4.2, 32.0), _tool(3, "flat", 3.0, 24.0, holder=hold)],
            "setups": [{"up": [math.sin(a), 0, math.cos(a)], "ops": [{"op": "drill", "tool": 2, "holes": at, "peck": 2.0}, {"op": "bore", "tool": 3, "holes": at, "pitch": 0.5}]},
                       {"up": [0, 0, 1], "ops": [{"op": "rough", "tool": 1, "stepdown": 4.0, "leave": 0.2}, {"op": "finish", "tool": 1, "scallop": 0.02}]},
                       {"up": [0, 0, -1], "ops": [{"op": "rough", "tool": 1, "stepdown": 2.0, "leave": 0.2}, {"op": "finish", "tool": 1, "scallop": 0.02}]}],
            "sim": {"px_mm": 0.15, "gouge_tol_mm": 0.02, "leftover_limit_mm": 0.05}}


@pytest.fixture(scope="module")
def tilted(tmp_path_factory):
    """the job, its result, and per setup what a replay needs: (pose, plan, posted text, removal)"""
    path = tmp_path_factory.mktemp("tilt")
    job, seen, swept = _tilt_job(path), [], S.swept
    keep, plan, replay = [], M.plan, M.replay
    mp = pytest.MonkeyPatch()
    mp.setattr(M, "plan", lambda j, s=None, p=None: (seen.append([p, j, plan(j, s, p)]), seen[-1][2])[1])
    mp.setattr(M, "replay", lambda f, *a: (seen[-1].append(f), replay(f, *a))[1])
    mp.setattr(S, "swept", lambda *a: (keep.append(swept(*a)), keep[-1])[1])
    res = M.cam3d(copy.deepcopy(job), str(path / "out"), LOG)
    mp.undo()
    return job, res, seen, keep


def test_tilted_holes_pass_and_the_report_says_where_it_stands(tilted):
    job, res, seen, _ = tilted
    assert all(c["pass"] for c in res["checks"].values()), {k: c for k, c in res["checks"].items() if not c["pass"]}
    rep = json.load(open(res["outputs"]["report"]))
    a, b, c = rep["setups"]
    assert rep["pass"] and a["pose"]["tilt_from_part_z_deg"] == 30.0 and c["pose"]["up"] == [0, 0, -1] and "NOT RUN ON ANY MACHINE" in rep["note"]
    bore = a["ops"][1]["holes"][0]
    wall = 4 / math.cos(math.radians(30)) + 2.5 * math.tan(math.radians(30))          # lowest point of the hole's wall below the middle of the part, along the hole
    z_mid = S.Setup(S.orient(a["pose"]["up"]).R, a["pose"]["program_zero_in_part"]).to_setup([-6, 0, -4])[2]
    assert bore["floor_z"] == pytest.approx(z_mid - wall - 0.2, abs=0.01)                # 0.2 mm out of the part, stated
    assert a["holds_part_after"]["pass"] and b["holds_part_after"]["raw_faces_mm2"]["-z"] > 300 and "3" in a["reach"] and a["reach"]["3"]["stickout_over_d"] == 10.0
    assert "gouge_mm" in rep["finished_part"]["hidden"] and rep["finished_part"]["volume_mm3"] == pytest.approx(rep["finished_part"]["part_mm3"], rel=0.01)


def _again(tilted, order=(0, 1, 2), twist=None):
    """replay the posted text in another order or pose, each setup on the stock that is then there. -> (events per setup, judge)"""
    job, _, seen, keep = tilted
    mesh = M.load_part(job)[1]
    block, done, ev = M.block_of(job, mesh), [], []
    for k in order:
        pose, j, pl, files = seen[k]
        real = twist(pose) if twist and k == 0 else pose
        stock = S.stock_top(real, done, block, pl["px"])
        box = (stock.x0, stock.y0, S.frame(real, block, pl["px"])[4], *pl["box"][3:])
        pl = {**pl, "stock": stock, "box": box}
        sim, _, mv = M.replay(files, "linuxcnc", pl, j)
        ev.append(sorted({e["check"] for e in sim.events}))
        done.append((real, S.swept(mv, pl["tools"], pl["points"], real, block, pl["px"])))
    return ev, S.judge_all(mesh, block, done, pl["px"], 0.02, 0.05, lattice=3e5)


def test_faults_between_setups_are_caught(tilted):
    ev, v = _again(tilted)
    assert ev == [[], [], []] and v["pass"]
    t = math.radians(30.5)
    _, v = _again(tilted, twist=lambda p: S.Setup(S.orient((math.sin(t), 0, math.cos(t))).R, p.origin))         # half a degree
    assert not v["pass"] and v["gouge"]["depth_mm"] > 0.05 and {q["setup"] for q in v["gouge"]["islands"]} == {1}
    _, v = _again(tilted, twist=lambda p: p.at(p.origin + [0, 0.1, 0]))                                        # zero 0.1 mm off
    assert not v["pass"] and v["gouge"]["depth_mm"] == pytest.approx(0.1, abs=0.04)
    for gone in range(3):                                                                                      # a setup left out
        _, v = _again(tilted, [k for k in range(3) if k != gone])
        assert not v["pass"] and v["leftover"]["depth_mm"] > 0.9, gone


def test_setups_in_the_wrong_order_collide(tmp_path):
    """a hole at the bottom of a step 12 mm deep: after the step a short drill reaches it, before it the holder runs into the block"""
    a, b, c = trimesh.creation.box((16, 12, 16)), trimesh.creation.box((8, 20, 12)), trimesh.creation.cylinder(radius=1.5, height=40, sections=96)
    b.apply_translation([6, 0, 2 + 6 - 4])
    c.apply_translation([5, 0, 0])
    m = trimesh.boolean.difference([a, b, c], engine="manifold")
    m.export(tmp_path / "step.stl")
    step = {"up": [0, 1, 0], "cleanup": False, "ops": [{"op": "rough", "tool": 1, "stepdown": 6.0, "leave": 0.2}]}
    hole = {"up": [0, 0, 1], "region": {"holes": "auto"}, "ops": [{"op": "drill", "tool": 2}]}
    job = {"_dir": str(tmp_path), "mesh": "step.stl", "controller": "linuxcnc", "stock": {"margin_mm": 1.0, "top_mm": 1.0, "bottom_mm": 1.0}, "sim": {"px_mm": 0.25},
           "tools": [_tool(1, "flat", 5.0, 20.0, holder=[[22.0, 50.0, 25.0]]), _tool(2, "drill", 3.0, 15.0, holder=[[15.5, 50.0, 4.0]])], "hold_min_mm": 0.0}
    good = M.cam3d({**job, "setups": [step, hole]}, str(tmp_path / "a"), LOG)["checks"]
    bad = M.cam3d({**job, "setups": [hole, step]}, str(tmp_path / "b"), LOG)["checks"]
    assert good["setup2_holder"]["pass"] and good["setup2_shank"]["pass"] and not bad["setup1_holder"]["pass"]


def test_region_keeps_the_rest_of_the_block(tmp_path):
    """pocket with a region round it: nothing outside is cut, though the whole top is over the part"""
    a, b = trimesh.creation.box((20, 16, 8)), trimesh.creation.box((8, 6, 6))
    b.apply_translation([0, 0, 4])
    trimesh.boolean.difference([a, b], engine="manifold").export(tmp_path / "p.stl")
    job = {"_dir": str(tmp_path), "mesh": "p.stl", "controller": "linuxcnc", "stock": {"margin_mm": 1.0, "top_mm": 1.0, "bottom_mm": 1.0}, "sim": {"px_mm": 0.15},
           "tools": [_tool(1, "flat", 2.0, 8.0)],
           "setups": [{"up": [0, 0, 1], "region": {"facets": [[0, 0, -3]]}, "floor_mm": -4.0,
                       "ops": [{"op": "rough", "tool": 1, "stepdown": 2.0, "leave": 0.15}, {"op": "finish", "tool": 1, "scallop": 0.02}]}]}
    r = M.cam3d(job, str(tmp_path / "o"), LOG)
    rep = json.load(open(r["outputs"]["report"]))
    assert rep["setups"][0]["removed_mm3"] == pytest.approx(8 * 6 * 4, abs=8) and r["checks"]["gouge"]["pass"] and not r["checks"]["leftover"]["pass"]
    part = M.load_part(job)[1]
    assert S.region({"box": [-4, -3, 4, 3]}, part, M.pose_of(job["setups"][0], part)).area == 48.0
    with pytest.raises(BadJob, match="off the part"):
        M.cam3d({**job, "setups": [{**job["setups"][0], "region": {"facets": [[0, 0, 5]]}}]}, str(tmp_path / "q"), LOG)


def test_added_rough_after_a_rough_with_a_region(tmp_path):
    """the finishing ball is too short for the stock beside it, so a rough op with it is added; the op it is modelled on has a region, which is no option of rough()"""
    a, b = trimesh.creation.box((20, 16, 12)), trimesh.creation.box((12, 10, 10))
    b.apply_translation([0, 0, 2])
    trimesh.boolean.difference([a, b], engine="manifold").export(tmp_path / "p.stl")
    short = {**_tool(2, "flat", 2.0, 3.0), "holder": [[9.5, 40.0, 10.0]]}
    job = {"_dir": str(tmp_path), "mesh": "p.stl", "controller": "linuxcnc", "stock": {"margin_mm": 0.0, "top_mm": 0.0}, "sim": {"px_mm": 0.15}, "tools": [_tool(1, "flat", 4.0, 14.0), short],
           "setups": [{"up": [0, 0, 1], "floor_mm": -9.0, "ops": [{"op": "rough", "tool": 1, "stepdown": 2.0, "leave": 0.15, "region": {"box": [-6, -5, 0, 5]}},
                                                                  {"op": "finish", "tool": 2, "scallop": 0.02}]}]}
    r = M.cam3d(job, str(tmp_path / "o"), LOG)
    ops = json.load(open(r["outputs"]["report"]))["setups"][0]["ops"]
    assert [o["op"] for o in ops][:2] == ["rough", "rough"] and "out of reach" in ops[1]["added"], ops


# ---------------------------------------------------------------- bore

def _bore_part(path):
    """plate with a flat-bottom hole d 5, 6 deep, and a through hole d 9"""
    b, c, d = trimesh.creation.box((24, 14, 8)), trimesh.creation.cylinder(radius=2.5, height=6, sections=128), trimesh.creation.cylinder(radius=4.5, height=20, sections=128)
    c.apply_translation([-6, 0, 1])
    d.apply_translation([5, 0, 0])
    trimesh.boolean.difference([b, c, d], engine="manifold").export(path / "bore.stl")


def _bore_run(path, out, ops, tools):
    job = {"_dir": str(path), "mesh": "bore.stl", "controller": "linuxcnc", "stock": {"top_mm": 0.0}, "floor_mm": -8.0, "ops": ops, "tools": tools, "sim": {"px_mm": 0.1}}
    return M.cam3d(job, str(path / out), LOG)["checks"]


def test_bore_makes_flat_floors_and_leaves_no_core(tmp_path):
    _bore_part(tmp_path)
    T = [_tool(1, "flat", 3.0, 12.0), _tool(2, "drill", 4.2, 20.0), _tool(3, "flat", 5.0, 12.0)]
    drill, small, big = {"op": "drill", "tool": 2, "holes": [[-6, 0]]}, {"op": "bore", "tool": 1, "holes": [[-6, 0]]}, {"op": "bore", "tool": 1, "holes": [[5, 0]]}
    good = _bore_run(tmp_path, "a", [drill, small, big], T)
    assert all(c["pass"] for c in good.values()), good
    assert all(c["pass"] for c in _bore_run(tmp_path, "b", [{"op": "bore", "tool": 3, "d": 5.0}, big], T).values())         # as wide as the hole: straight down
    left = _bore_run(tmp_path, "c", [drill, big], T)
    assert not (left["leftover_reachable"]["pass"] and left["leftover_unreachable"]["pass"])                       # the drill's cone alone
    deep = _bore_run(tmp_path, "d", [drill, {**small, "z": -6.1, "d": 5.0}, big], T)
    assert not deep["gouge"]["pass"]
    with pytest.raises(BadJob, match="wider than the hole"):
        _bore_run(tmp_path, "e", [{"op": "bore", "tool": 3, "holes": [[-6, 0]], "z": -6.0, "d": 4.0}], T)


def test_stepped_hole_stops_at_the_step(tmp_path):
    a, b, c = trimesh.creation.box((16, 12, 10)), trimesh.creation.cylinder(radius=4, height=6, sections=128), trimesh.creation.cylinder(radius=2, height=30, sections=128)
    b.apply_translation([0, 0, 5])
    m = trimesh.boolean.difference([a, b, c], engine="manifold")
    m.apply_translation([0, 0, -5])
    h = {round(q["d"]): q for q in Q.find_holes(m)}
    assert h[8]["through"] and h[8]["z_flat"] == -3.0 and h[8]["chord"] == pytest.approx(4 * (1 - math.cos(math.pi / 128)), rel=0.02)
    prog = M.Program(safe_z=10.0)
    r = Q.bore_op(prog, M.Tool3(1, 3.0, 2, "flat", vc_m_min=100, fz_mm=0.02, flute_len=12), {"op": "bore", "tool": 1, "d": 8.0}, m, 0.0, -10.0)
    assert r["holes"][0]["floor_z"] == -3.0 and min(q["end"][2] for q in prog.moves if "end" in q) == -3.0


# ---------------------------------------------------------------- against the two-sided judge, and refusals

def _plate(path, square=True):
    a, c = trimesh.creation.box((24, 18, 6)), trimesh.creation.cylinder(radius=3, height=6, sections=64)
    b = trimesh.creation.box((12, 8, 6)) if square else trimesh.creation.cylinder(radius=4, height=6, sections=64)
    b.apply_translation([-3, 0, 4])
    c.apply_translation([7, 0, -4])
    trimesh.boolean.difference([a, b, c], engine="manifold").export(path / "plate.stl")


def _plate_checks(tmp_path, first, second, last):
    """one job, its second setup written as `last` -> (all checks passed, metrics, report)"""
    job = {"_dir": str(tmp_path), "mesh": "plate.stl", "controller": "linuxcnc", "stock": {"margin_mm": 1.0, "top_mm": 0.5, "bottom_mm": 0.5}, "sim": {"px_mm": 0.2, "gouge_tol_mm": 0.02},
           "tools": [_tool(1, "flat", 3.0, 12.0)], "cleanup": False}
    r = M.cam3d({**job, "setups": [{**({"up": [0, 0, 1]} if "up" in last else {}), "ops": first}, {**last, "floor_mm": -4.0, "ops": second}]}, str(tmp_path / "o"), LOG)
    return all(c["pass"] for c in r["checks"].values()), r["metrics"], json.load(open(r["outputs"]["report"]))


OPS = [{"op": "rough", "tool": 1, "stepdown": 2.0, "leave": 0.2}, {"op": "finish", "tool": 1, "scallop": 0.02}]


@pytest.mark.parametrize("second,good", [(OPS, True), (OPS[:1], False)])
def test_same_answer_as_the_two_sided_judge(tmp_path, second, good):
    _plate(tmp_path, False)
    old, new = [_plate_checks(tmp_path, OPS, second, q) for q in ({"flip": "x"}, {"up": [0, 0, -1]})]
    assert old[0] == new[0] == good, (old[2]["checks"], new[2]["checks"])
    for k in ("worst_below_mm", "worst_above_mm"):
        assert new[1][k] == pytest.approx(old[1][k], abs=0.01 if good else 0.1)


def test_sharp_pocket_corners_are_named_as_such(tmp_path):
    """3 mm cutter in square corners: (sqrt 2 - 1) 1.5 mm stays, in four places, and no cutter is small enough"""
    _plate(tmp_path)
    ok, _, rep = _plate_checks(tmp_path, OPS, OPS, {"up": [0, 0, -1]})
    left = rep["finished_part"]["leftover"]["islands"]
    assert not ok and len(left) == 4 and {q["cause"] for q in left} == {"sharp_internal_corner"} and all(0.2 < q["depth_mm"] < 0.63 for q in left)
    assert all(c["pass"] for k, c in rep["checks"].items() if k != "leftover")


@pytest.mark.parametrize("edit,msg", [({"up": [0, 0, 0]}, "direction"), ({"flip": "x"}, "takes"), ({"region": {"x": 1}}, "region takes"), ({"floor_mm": -99.0}, "floor_mm")])
def test_bad_setups_are_refused(tmp_path, edit, msg):
    _plate(tmp_path)
    job = {"_dir": str(tmp_path), "mesh": "plate.stl", "controller": "linuxcnc", "sim": {"px_mm": 0.3}, "tools": [_tool(1, "flat", 3.0, 12.0)]}
    with pytest.raises(BadJob, match=msg):
        M.cam3d({**job, "setups": [{"up": [0, 0, 1], "ops": [{"op": "rough", "tool": 1, "stepdown": 2.0, "leave": 0.2}], **edit}]}, str(tmp_path / "x"), LOG)
    with pytest.raises(BadJob, match="1 to 6"):
        M.cam3d({**job, "setups": [{"up": [0, 0, 1], "ops": [1]}] * 7}, str(tmp_path / "x"), LOG)
    assert os.path.exists(tmp_path / "plate.stl")


# ---------------------------------------------------------------- thinner than a pixel: points asked at the moves themselves

def _ell(turn=0.0):
    """an L, 2 mm thick, turned about Z: one sharp inside corner at (4, 4)"""
    c = np.array([(4, 4), (4, 8), (0, 8), (0, 0), (10, 0), (10, 4)], float)
    a = math.radians(turn)
    c = c @ np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])
    v = np.vstack([np.column_stack([c, np.full(6, z)]) for z in (0.0, 2.0)])
    f = [(6, 6 + i, 7 + i) for i in range(1, 5)] + [(0, 1 + i, i) for i in range(1, 5)]
    f += [q for i in range(6) for j in [(i + 1) % 6] for q in ((i, j, 6 + j), (i, 6 + j, 6 + i))]
    m = trimesh.Trimesh(v, f)
    assert m.is_watertight and m.volume == pytest.approx(112.0)
    return m, lambda p: np.column_stack([p, np.zeros(len(p))]) @ np.array([[math.cos(a), math.sin(a), 0], [-math.sin(a), math.cos(a), 0], [0, 0, 1]])


def _notch(d, turn):
    """the L with its notch cleared by a flat end mill of diameter d that runs along both walls: (mesh, block, done, paths)"""
    from phlasma.cad.cam3d_core import Tool3
    mesh, put = _ell(turn)
    r, rows = 0.5 * d, []
    for k, y in enumerate(np.arange(4 + r, 9, 0.35)):
        rows += [(4 + r, y), (11, y)][:: 1 if k % 2 else -1]
    rows += [(4 + r, 9), (4 + r, 4 + r), (11, 4 + r)]
    p = put(np.array(rows, float)) + [0, 0, -2.0]
    mv = [{"type": "line", "start": tuple(a), "end": tuple(b), "tool": 1, "feed": 100.0} for a, b in zip(p[:-1], p[1:])]
    s, t = S.Setup(np.eye(3), (0, 0, 2.0)), {1: Tool3(1, d, 2, "flat", flute_len=5)}
    block = (*mesh.bounds[0], *mesh.bounds[1] + [0, 0, 0])
    return mesh, block, [(s, S.swept(mv, t, {}, s, block, 0.1))], [S.Path(s, mv, t)]


@pytest.mark.parametrize("turn", [0.0, 13.0, 31.0])
def test_a_strip_thinner_than_a_pixel_in_an_inside_corner_is_found(turn):
    """a cutter of radius r leaves, in a square corner, stock up to r (1 - 1 / sqrt 2) from both walls: 0.0732 mm for 0.5 mm, in a strip 0.03 mm wide over the 0.05 limit"""
    mesh, block, done, paths = _notch(0.5, turn)
    box = [{"name": "corner", "box": (mesh.vertices[6] + [-0.3, -0.3, -2.1]).tolist() + (mesh.vertices[6] + [0.3, 0.3, 0.1]).tolist()}]
    r = _judge(mesh, block, done, paths=paths, names=box)
    q = [i for i in r["leftover"]["islands"] if i.get("name") == "corner"]
    assert not r["pass"] and q and 0.06 <= q[0]["depth_mm"] <= 0.0733, r["leftover"]
    mesh, block, done, paths = _notch(0.32, turn)                                 # 0.0469 mm: inside the limit, and nothing is made up
    r = _judge(mesh, block, done, paths=paths, names=box)
    assert not [i for i in r["leftover"]["islands"] if i.get("name") == "corner"], r["leftover"]


def test_path_says_what_the_pixels_say_at_their_centres():
    """lines, slanted lines, level and helical arcs, ball, bull and flat, a drill's cone: 0.001 mm above the replayed height is gone, 0.003 below it is not"""
    from phlasma.cad.cam3d_core import Tool3
    t = {1: Tool3(1, 2.0, 2, "flat"), 2: Tool3(2, 2.0, 2, "ball"), 3: Tool3(3, 3.0, 2, "bull", corner_r=0.5), 4: Tool3(4, 2.0, 2, "drill")}
    line = lambda k, a, b: {"type": "line", "start": a, "end": b, "tool": k, "feed": 100.0}  # noqa: E731
    arc = lambda k, a, b, c, cw: {"type": "arc", "start": a, "end": b, "center": c, "cw": cw, "tool": k, "feed": 100.0}  # noqa: E731
    mv = [line(1, (1, 1, 5), (1, 1, -1)), line(1, (1, 1, -1), (8, 3, -2)), line(2, (2, 8, -1), (9, 9, -3)), line(3, (3, 12, -2), (12, 11, -0.5)),
          arc(2, (14, 5, -1), (18, 5, -1), (16, 5), True), arc(3, (14, 14, -1), (14, 14, -3), (16, 14), False), line(4, (6, 17, 5), (6, 17, -3))]
    s, block = S.Setup(np.eye(3)), (0, 0, -5.0, 20, 20, 0.0)
    hf, path = S.swept(mv, t, {4: 118}, s, block, 0.1), S.Path(s, mv, t, {4: 118})
    j, i = np.nonzero(np.isfinite(hf.z))
    xy, z = np.column_stack([hf.xc[i], hf.yc[j]]), hf.z[j, i]
    assert len(z) > 5000 and np.abs(path.height(xy) - z).max() < 6e-4
    assert path.took(np.column_stack([xy, z + 0.001])).all() and not path.took(np.column_stack([xy, z - 0.003])).any()
    j, i = np.nonzero(~np.isfinite(hf.z))
    assert not np.isfinite(path.height(np.column_stack([hf.xc[i], hf.yc[j]]))).any()
