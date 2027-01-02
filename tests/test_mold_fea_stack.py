"""The clamped stack of a mold (mold_fea_stack.py) against beams and by planted faults. Small invented shapes; simulation only, nothing built."""
import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")

from phlasma.cad import mold_fea_stack as S             # noqa: E402
from tests.test_mold_gates import _mold_on_bench, box   # noqa: E402

E = 2000.0


@pytest.mark.parametrize("deg", [0, 10, 25, 45])
@pytest.mark.parametrize("h", [6.35, 4.5])
def test_a_skin_that_runs_across_the_grid_bends_like_a_beam(deg, h):
    """6.35 x 40 mm strip, 120 mm cantilever, 20 N at the end"""
    from scipy.sparse.linalg import spsolve
    t, R = 6.35, trimesh.transformations.rotation_matrix(np.radians(deg), [0, 1, 0])
    m = trimesh.creation.box([150, 40, t]).subdivide_to_size(20)
    m.apply_transform(R)
    b = S.Body("x", m, h, E, 0.38)
    nn = len(b.X)
    K = S._assemble({"x": b}, nn).tocsr()
    fr = np.repeat(~((b.X @ R[:3, :3])[:, 0] < -60), 3)
    tip = np.array([[60.0, y, z] for y in np.linspace(-19, 19, 40) for z in np.linspace(-t / 2 + .1, t / 2 - .1, 8)]) @ R[:3, :3].T
    i, w = b.weights(tip, np.zeros_like(tip))
    f = np.zeros((nn, 3))
    for k in range(8):
        np.add.at(f, i[:, k], (R[:3, 2] * 20 / len(tip))[None] * w[:, k:k + 1])
    u = np.zeros(3 * nn)
    u[fr] = spsolve(K[fr][:, fr].tocsc(), f.ravel()[fr])
    U, I = u.reshape(-1, 3), 40 * t ** 3 / 12
    d = (w[:, :, None] * U[i]).sum(1).mean(0) @ R[:3, 2] / (20 * 120 ** 3 / 3 / E / I)
    x = ((b.lo + (b.el + .5) * h) @ R[:3, :3])[:, 0]
    s = b.stress(U)[np.abs(x + 20) < h].max() / (20 * 80 * t / 2 / I)
    assert 0.75 < d < 1.4 and 0.55 < s < 1.1, (d, s)


def _lp(**k):
    F = 5000.0
    return {"source": "^CAP", "sink": "^HD7", "bodies": {"^(CAP|K1|BASE)": {"E_MPa": E, "res": 6.35}, "^HD4": {"E_MPa": 6000, "res": 9.5}, "^HD7": {"E_MPa": 9000, "res": 9.5}},
            "push": [{"part": "^CAP", "box": [[-50, -50, 109], [50, 50, 115]], "force": [0, 0, -F]}, {"part": "^HD7", "box": [[-150, -19, -161], [150, 19, -159]], "force": [0, 0, F]}],
            "cases": {"tight": {"push": 1.0}}, **k}


def test_posts_on_air_break_the_plate_and_blocks_cure_it():
    out = {}
    for plug in (False, True):
        r = S.solve(_mold_on_bench(plug=plug), _lp(), 2300.0, 0.0)
        v = r["cases"]["tight"]
        out[plug] = v["BASE_base"]["stress_MPa"]
        assert abs(v["_vertical_n"]["K1/BASE"] if "K1/BASE" in v["_vertical_n"] else -v["_vertical_n"]["BASE/K1"]) == pytest.approx(5000, rel=0.03)      # the whole preload runs through the posts
        assert bool(S.judge(r, _lp())) == (not plug), out
    assert out[False] > 2.5 * out[True]


def test_a_slot_as_wide_as_a_bolt_hole_is_not_a_bolt_hole():
    """mold_fea once held a panel at a 7 mm feature that was no hole: 0.157 mm of sag instead of 0.36"""
    from phlasma.cad.mold_fea import hole_points
    plate = trimesh.creation.box([120, 60, 8])
    cut = lambda m, *t: trimesh.boolean.difference([m, *t], engine="manifold")
    at = lambda m, *p: m.apply_translation(p)
    slot = at(trimesh.creation.box([7.1, 30, 20]), 30, 0, 0)
    square = at(trimesh.creation.box([7.1, 7.1, 20]), 0, 0, 0)
    bolt = at(trimesh.creation.cylinder(3.55, 20, sections=48), -40, 10, 0)
    assert len(hole_points(cut(plate, slot, square).subdivide_to_size(6))) == 0
    p = hole_points(cut(plate, slot, square, bolt))
    assert len(p) and np.abs(np.hypot(p[:, 0] + 40, p[:, 1] - 10) - 3.55).max() < 0.05


def test_the_finest_mesh_clear_of_a_cut_judges_a_place():
    """three runs of one bar along x: coarse everywhere; fine, cut at x = 50; fine again, cut at x = 20"""
    def run(h, lo, hi, value, cut=None):
        x = np.arange(lo + h / 2, hi, h)
        c = np.c_[x, 0 * x, 0 * x]
        return c, np.array([value(a) for a in x]), np.abs(x - cut) < 10 if cut is not None else np.zeros(len(x), bool), h
    coarse = run(8.0, 0, 100, lambda x: 12.0 if 60 < x < 70 else 5.0)
    left = run(4.0, 0, 50, lambda x: 30.0 if x > 45 else 6.0, cut=50)          # 30 at its own cut
    right = run(4.0, 20, 100, lambda x: 7.0 if 60 < x < 70 else 4.0, cut=20)
    good, open_ = S.spots([coarse, left, right])
    assert good[0][0] == 7.0 and not open_                                     # the coarse 12 and the 30 at the cut are both judged by the finer run that has them clear
    good, open_ = S.spots([coarse, left])
    assert good[0][0] == 12.0 and open_[0][0] == 30.0                          # no finer run there: the coarse value stays, and the cut is named
    row = {"stress_MPa": 5.0, "allow_MPa": 10.0, "down_mm": 0.0, "unjudged_near_cut_MPa": 30.0, "unjudged_at_mm": [48, 0, 0]}
    assert S.judge({"cases": {"tight": {"K1": row}}}, {"source": "^CAP"})


def test_a_wall_that_only_touches_carries_nothing_and_a_pressed_one_mu_times_the_push():
    """faces that slide past each other were once held together by springs with no limit: a third of the preload went into the shell that way"""
    at = lambda s, *c: trimesh.creation.box(s, trimesh.transformations.translation_matrix(c))
    parts = {"K1_post": at([40, 40, 80], 0, 0, 40), "A1_wall": at([20, 40, 80], 30, 0, 40), "BASE_plate": at([120, 60, 20], 10, 0, -10)}
    F, bar = 2000.0, lambda x0, x1, f: {"part": "^K1" if f[2] < 0 else "^BASE", "box": [[x0, -20.1, 79.9], [x1, 20.1, 80.1]] if f[2] < 0 else [[-60, -31, -20.1], [71, 31, -19.9]], "force": f}
    lp = {"source": "^K1", "sink": "^BASE", "bodies": {"": {"E_MPa": E, "res": 20 / 3}}, "push": [bar(-20, 20, [0, 0, -F]), bar(0, 0, [0, 0, F])], "cases": {"tight": {"push": 1.0}}, "mu": 0.2}
    side = lambda P: sum(float(np.linalg.norm((T - (T * N).sum(1)[:, None] * N), axis=1).sum()) for p, X, N, g, T, on in P["_cut"]["tight"] if set(p) == {"K1_post", "A1_wall"})
    push = lambda P: sum(float(np.abs((T * N).sum(1)).sum()) for p, X, N, g, T, on in P["_cut"]["tight"] if set(p) == {"K1_post", "A1_wall"})
    r = S.solve(parts, lp, 2300.0, 0.0)
    assert side(r) <= 0.2 * push(r) * 1.1 + 1.0 and side(r) < 0.05 * F, (side(r), push(r))
    lp["push"] += [{"part": "^A1", "box": [[39.9, -20.1, 0], [40.1, 20.1, 80]], "force": [-1000.0, 0, 0]}, {"part": "^K1", "box": [[-20.1, -20.1, 0], [-19.9, 20.1, 80]], "force": [1000.0, 0, 0]}]
    r = S.solve(parts, lp, 2300.0, 0.0)
    assert 0.3 * push(r) * 0.2 < side(r) <= 0.2 * push(r) * 1.1, (side(r), push(r))


def test_a_gap_drawn_shut_by_bolts_presses_with_the_stiffness_of_the_stack(tmp_path):
    """a beam over two blocks with 0.5 mm of air above one of them: the bolt there pulls with what it takes to bend the beam down, whatever its torque"""
    at = lambda s, *c: trimesh.creation.box(s, trimesh.transformations.translation_matrix(c))
    L, b, t, d = 200.0, 30.0, 12.0, 0.5
    parts = {"CAP_beam": at([L + 30, b, t], 0, 0, t / 2), "D1_air": at([30, b, 30], L / 2, 0, -15 - d), "D2_far": at([30, b, 30], -L / 2, 0, -15), "BASE_p": at([L + 30, b, 20], 0, 0, -40 - d / 2)}
    parts["D2_far"] = at([30, b, 30 + d], -L / 2, 0, -15 - d / 2)
    parts["BASE_p"] = at([L + 30, b, 20], 0, 0, -40 - d)
    csvf = tmp_path / "b.csv"
    rows = [(x, 0.0, z) for x, z in ((L / 2, 0.0), (-L / 2, 0.0), (L / 2, -30 - d), (-L / 2, -30 - d))]
    csvf.write_text("x_mm,y_mm,z_mm,ax,ay,az,use\n" + "".join(f"{x},{y},{z},0,0,1,bolt\n" for x, y, z in rows))
    lp = {"source": "^CAP", "bodies": {"": {"E_MPa": E, "res": 6.0}}, "push": [], "bolts_csv": str(csvf), "tie_mm": 14.0, "cases": {"tight": {"shut": [{"a": "^CAP", "b": "^D1", "mm": d}]}}, "mu": 0.0}
    r = S.solve(parts, lp, 2300.0, 0.0)
    v = r["cases"]["tight"]
    assert 0.3 * d < v["CAP_beam"]["down_mm"] < 1.2 * d, v["CAP_beam"]                # the free end comes down by about the gap
    half = {"tight": {"shut": [{"a": "^CAP", "b": "^D1", "mm": d / 2}]}}
    w = S.solve(parts, {**lp, "cases": half}, 2300.0, 0.0)["cases"]["tight"]
    assert 0.4 < w["CAP_beam"]["down_mm"] / v["CAP_beam"]["down_mm"] < 0.6
    with pytest.raises(ValueError, match="no bolted point"):                          # a name that matches no bolt is not a pass
        S.solve(parts, {**lp, "cases": {"tight": {"shut": [{"a": "^CAP", "b": "^Z", "mm": d}]}}}, 2300.0, 0.0)
