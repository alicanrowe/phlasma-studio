"""Flattening of form-first panels. Run: PYTHONPATH=. python3 -m pytest tests/test_formfirst_flat.py -q"""
import json

import numpy as np
import pytest

from phlasma.garment import pattern
from phlasma.garment.formfirst import body, flat
from phlasma.garment.formfirst.coat import Coat, Panel


def grid(f, nu=31, nv=21):
    """surface patch f(u, v), u and v in 0..1, normals along f_u x f_v"""
    u, v = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv))
    V = np.stack(f(u.ravel(), v.ravel()), 1)
    i = np.arange(nu * nv).reshape(nv, nu)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel()
    return V, np.vstack([np.c_[a, b, d], np.c_[a, d, c]]), i


def worst(V, F, uv):
    t, c, _, bad = flat.strain(V, F, uv)
    assert not bad.any()
    return max(t.max(), -c.min())


def dist_err(uv, ref):
    """largest change of any vertex to vertex distance (so mirroring and position do not matter)"""
    k = np.arange(0, len(uv), 7)
    D = lambda X: np.linalg.norm(X[k, None] - X[None, k], axis=2)
    return np.abs(D(uv) - D(ref)).max()


def test_cylinder_is_exact():
    w = lambda u, v: (100 * np.sin(2 * u), 100 * np.cos(2 * u), 300 * v)
    V, F, i = grid(w)
    uv, _ = flat.flatten_panel(V, F)
    chord = 2 * 100 * np.sin(1 / 30)                       # the mesh is a prism: its facets are the chords
    ref = np.c_[np.tile(np.arange(31) * chord, 21), V[:, 2]]
    assert worst(V, F, uv) < 1e-6 and dist_err(uv, ref) < 1e-4


def test_cone_is_nearly_exact():
    V, F, _ = grid(lambda u, v: ((60 + 60 * v) * np.cos(2 * u), (60 + 60 * v) * np.sin(2 * u), -200 * v), 61, 41)
    uv, _ = flat.flatten_panel(V, F)
    assert worst(V, F, uv) < 2e-4
    s, a = np.hypot(60, 200), 60 / np.hypot(60, 200)       # developed cone: radius along the slant, angle * sin(half apex)
    r, th = np.hypot(V[:, 0], V[:, 1]) / 60 * s, np.arctan2(V[:, 1], V[:, 0]) * a
    assert dist_err(uv, np.c_[r * np.cos(th), r * np.sin(th)]) < 0.1


def turned_over(V, F):
    N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    return N[:, 1].min() < 0 < N[:, 1].max()


def test_sharp_slanted_crease_is_isometric():
    """a strip folded flat back on itself along a slanted line, like a lapel on its roll line"""
    n = np.array([300, -40.0]) / np.hypot(300, 40)         # normal of the fold line x = 100 + 40 (v - .5), z = 300 v
    flatxz = lambda u, v: (200 * u + 40 * (v - 0.5), 300 * v)
    def f(u, v):
        x, z = flatxz(u, v)
        d = np.maximum((x - 100 - 40 * (v - 0.5)) * n[0], 0)
        return x - 2 * d * n[0], 0.001 * d, z - 2 * d * n[1]
    V, F, i = grid(f, 41, 21)
    u, v = np.meshgrid(np.linspace(0, 1, 41), np.linspace(0, 1, 21))
    uv, _ = flat.flatten_panel(V, F)
    assert turned_over(V, F) and worst(V, F, uv) < 1e-4 and dist_err(uv, np.c_[flatxz(u.ravel(), v.ravel())]) < 0.01
    folds = flat._folds(Panel("p", V, F))
    assert set(map(tuple, folds)) == set(zip(i[:-1, 20], i[1:, 20]))


def test_rolled_crease_is_isometric():
    """the same turn-over round a 3 mm roll; mesh columns run along the roll, so the mesh itself is developable"""
    def f(u, v):
        s = 200 * u - 100
        a = np.clip(s / 3, 0, np.pi)
        return np.where(s < 0, s, 3 * np.sin(a) - np.maximum(s - 3 * np.pi, 0)), 3 * (1 - np.cos(a)), 300 * v
    V, F, i = grid(f, 201, 11)
    uv, _ = flat.flatten_panel(V, F)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(V[i[0]], axis=0), axis=1))]
    assert turned_over(V, F) and worst(V, F, uv) < 1e-6 and dist_err(uv, np.c_[np.tile(d, 11), V[:, 2]]) < 1e-3


def cap(R=100.0, a=0.7, sign=1):
    def f(u, v):
        x, y = 2 * u - 1, 2 * v - 1                        # square to disk, then on to the sphere
        px, py = x * np.sqrt(1 - y * y / 2), y * np.sqrt(1 - x * x / 2)
        r = np.hypot(px, py); k = np.where(r > 1e-12, np.sin(a * r) / np.maximum(r, 1e-12), a)
        return R * k * px, R * k * py, R * np.cos(a * r)
    return grid(f, 30, 30)


def test_spherical_cap_signs():
    """a dome: flat leather must stretch in the middle and shrink at the rim (Gauss: no isometry), well below LSCM's error"""
    V, F, _ = cap()
    uv, info = flat.flatten_panel(V, F)
    t, c, ar, bad = flat.strain(V, F, uv)
    r = np.linalg.norm(V[F].mean(1)[:, :2], axis=1)
    mid, rim = r < 15, r > 58
    assert not bad.any()
    assert t[mid].mean() > 0.01 and abs(c[mid].mean()) < 1e-3 and ar[mid].mean() < 0
    assert c[rim].mean() < -0.01 and ar[rim].mean() > 0
    assert worst(V, F, uv) < 0.6 * worst(V, F, flat.lscm(V, F))
    # the exact area strain is not free: it is set by the total curvature, 2 pi (1 - cos a); a flat disk cannot match it
    assert 0.02 < worst(V, F, uv) < 0.12


def test_tutte_start_reaches_the_same_answer():
    V, F, _ = cap(a=1.2)
    b = flat.tutte(V, F)
    assert (flat._area2(b, F) > 0).all()
    x, e, _ = flat._Solver(V, F).run(b)
    y, e2, _ = flat._Solver(V, F).run(flat.lscm(V, F))
    assert e == pytest.approx(e2, rel=1e-6) and dist_err(x, y) < 0.05


def test_gradient_matches_energy():
    V, F, i = cap()
    E = np.c_[i[0, :-1], i[0, 1:]]
    S = flat._Solver(V, F, E, np.full(len(E), 3.0)); T = np.full(len(E), 5.0)
    x = flat.lscm(V, F); rng = np.random.default_rng(1)
    for newton in (False, True):
        d, gd = S.step(x, T, newton)
        h = 1e-5
        assert gd < 0
        assert (S.energy(x + h * d, T) - S.energy(x - h * d, T)) / (2 * h) == pytest.approx(gd, rel=1e-4)
    # max_step: just before it nothing is flipped, just after it something is
    d = rng.normal(size=x.shape) * 3; t = S.max_step(x, d)
    assert flat._area2(x + 0.999 * t * d, F).min() > 0 > flat._area2(x + 1.001 * t * d, F).min()


def test_not_mirrored_and_grain_up():
    """patch on the front of the body: wearer's right (+x) is on the left when you look at it, up stays up"""
    V, F, _ = grid(lambda u, v: (100 * np.cos(0.5 + 2 * u), 100 * np.sin(0.5 + 2 * u), 300 * v))
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    F = F if (n * V[F[:, 0]] * [1, 1, 0]).sum() > 0 else F[:, ::-1]
    c = Coat(); c.add(Panel("p", V, F))
    flat.flatten_coat(c)
    uv = c.panels["p"].uv
    assert np.corrcoef(uv[:, 0], V[:, 0])[0, 1] < -0.9 and np.allclose(uv[:, 1], V[:, 2], atol=1e-3)
    assert (flat._area2(uv, F) > 0).all()


def test_grain_of_a_folded_collar_runs_across_it():
    """a curved band folded down on itself: vertical cancels out, yet the piece must lie level, not tilted"""
    def f(u, v):
        a, h = 4.0 * (u - 0.5), 100 * v
        r = 70 + np.where(h > 45, 3, 0)
        return r * np.sin(a), -r * np.cos(a), np.where(h > 45, 90 - h, h)
    V, F, i = grid(f, 41, 21)
    c = Coat(); c.add(Panel("collar", V, F))
    flat.flatten_coat(c)
    uv = c.panels["collar"].uv
    ends = uv[i[0, -1]] - uv[i[0, 0]]
    assert abs(ends[1]) < 0.02 * abs(ends[0])


@pytest.fixture(scope="module")
def coat():
    c = body.build()
    flat.flatten_coat(c)
    return c


def test_body_no_flips_and_seams_match(coat):
    r = flat.report(coat)
    assert r["flips"] == 0 and not any(q["overlaps_itself"] for q in r["panels"].values())
    assert r["seam_diff_max_mm"] <= flat.SEAM_LIMIT_MM and not r["seams_failing"]
    for s in r["seams"]:                                    # same numbers straight from the vertices
        a, b = s["seam"].split("|")
        L = []
        for q in (a, b):
            n, e = q.split(".")
            p = coat.panels[n]
            L.append(np.linalg.norm(np.diff(p.uv[p.edges[e]], axis=0), axis=1).sum())
        assert L[0] - L[1] == pytest.approx(s["diff_mm"]) and abs(L[0] - L[1]) <= 1.5
    # torso pieces are within the leather limit; the sleeves are reported, not asserted
    assert all(q["strain_p95"] < 0.03 for n, q in r["panels"].items() if not n.startswith("sleeve"))


def test_cap_ease_lowers_strain_and_is_reported(coat):
    c = body.build()
    flat.flatten_coat(c, cap_ease=0.04)
    r, r0 = flat.report(c), flat.report(coat)
    assert r["panels"]["sleeve_top_R"]["strain_p95"] < r0["panels"]["sleeve_top_R"]["strain_p95"]
    assert 2 < r["armhole_ease"]["R"]["ease_pct"] < 4.1 and abs(r0["armhole_ease"]["R"]["ease_mm"]) < 1.5
    assert not r["seams_failing"]


def test_job_builds_and_seams_land_on_each_other(coat, tmp_path):
    job = json.loads(json.dumps(flat.to_job(coat)))
    assert job["status"] == "DO NOT CUT" and not job["skipped_seams"]
    G = pattern.build(job, h=0.012, log=lambda *a, **k: None)
    assert [m["name"] for m in G["meshes"]] == list(coat.panels)
    for s, j in zip(G["seam_report"], job["seams"]):
        assert abs(s["La_mm"] - s["Lb_mm"]) < 1.5 and s["na"] == s["nb"], (s, j)
    X = np.vstack(flat.place_on_form(G["meshes"], coat)) * 1000
    gap = np.linalg.norm(X[G["pairs"][:, 0]] - X[G["pairs"][:, 1]], axis=1)
    assert np.percentile(gap, 95) < 3 and gap.max() < 8     # back on the form, sewn vertices meet
    zmin = min(X[v, 2] for v, w in G["pairs"] if job["seams"] and abs(X[v, 0]) < 1 and X[v, 1] < -90)
    assert zmin > 195                                       # the back vent is left open


def test_export_files(coat, tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    flat.export(coat, str(tmp_path))
    d = ezdxf.readfile(tmp_path / "coat_DO_NOT_CUT.dxf")
    assert {"DO_NOT_CUT", "SEWLINE", "TITLE"} <= {l.dxf.name for l in d.layers}
    P = [e for e in d.modelspace() if e.dxf.layer == "SEWLINE"]
    assert len(P) == len(coat.panels)
    assert sum(e.dxf.layer == "DO_NOT_CUT" for e in d.modelspace()) == len(P) + 1
    assert Coat.load(tmp_path / "coat_flat.npz").panels["yoke"].uv.shape[1] == 2
    for f in ("coat_layout.png", "coat_strain.png", "coat_job.json", "coat_report.json"):
        assert (tmp_path / f).stat().st_size > 1000
