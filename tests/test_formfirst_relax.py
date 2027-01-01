"""relax(): double curvature comes out with little movement, developable shapes stay put, seams stay shut, folds stay sharp."""
import numpy as np
import pytest

pytest.importorskip("shapely")
from phlasma.garment.formfirst import relax as R
from phlasma.garment.formfirst.coat import Coat, Panel


def grid(f, nu=21, nv=21):
    """panel from f(u, v) on [0, 1]^2, edges left / right along v, faces outward (+y)"""
    u, v = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv)); i = np.arange(nu * nv).reshape(nv, nu)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel()
    return f(u.ravel(), v.ravel()), np.vstack([np.c_[a, c, b], np.c_[b, c, d]]), dict(left=i[:, 0], right=i[:, -1])


def coat(f, g=None, creases=None):
    c = Coat()
    c.add(Panel("a", *grid(f), meta=dict(creases=creases) if creases else {}))
    if g:
        c.add(Panel("b", *grid(g))); c.sew("a", "right", "b", "left")
    return c


def barrel(t0, t1, bulge):
    """200 mm radius, 240 mm tall; bulge = extra radius at mid height (0 = cylinder)"""
    def f(u, v):
        t = t0 + (t1 - t0) * u; r = 200 + bulge * np.sin(np.pi * v)
        return np.c_[r * np.sin(t), r * np.cos(t), 240 * v]
    return f


def worst(rep, when):
    return max(s["p95"] for s in rep["strain"][when].values()), max(s["max"] for s in rep["strain"][when].values())


def test_doubly_curved_pair_relaxes_with_small_move():
    c = coat(barrel(-.6, 0, 24), barrel(0, .6, 24)); V = c.panels["a"].V.copy()
    o, r = R.relax(c)
    assert worst(r, "before")[1] > 0.015
    assert r["ok"] and worst(r, "after")[0] < 0.01 and worst(r, "after")[1] < 0.02
    assert r["move"]["max"] < 6 and r["move"]["mean"] < 2
    assert r["seam_gap_mm"] == 0 and max(s["gap_max"] for s in o.seam_report()) == 0
    assert r["seam_2d"]["after"]["max_mm"] < 0.5
    assert np.array_equal(c.panels["a"].V, V)                # the target is left alone
    k = lambda q: sum(m["plus"] - m["minus"] for m in R.curvature_map(q).values())
    assert k(o) < k(c)
    # strain measured again from scratch on the returned coat
    assert max(np.percentile(R.strain(p.V, p.F, p.uv), 95) for p in o.panels.values()) < 0.01


def test_cylinder_does_not_move():
    o, r = R.relax(coat(barrel(-.6, 0, 0), barrel(0, .6, 0)))
    assert r["move"]["max"] < 0.05 and r["ok"]
    assert all(abs(m["net"]) < 1e-3 for m in R.curvature_map(o).values())


def test_named_crease_stays_sharp():
    def fold(u, v):                                          # 30 degree fold at u = .5 in a panel that is also barrelled
        x = 300 * (u - .5)
        return np.c_[x, -np.abs(x) * np.tan(np.radians(15)) + 12 * np.sin(np.pi * v) * (1 - (2 * u - 1) ** 2), 240 * v]
    mid = (np.arange(21) * 21 + 10).tolist()
    c = coat(fold, creases=[mid]); W = R.Weld(c)
    assert len(W.crease) == 20
    o, r = R.relax(c); assert r["ok"]
    q, _, ang, _ = R._hinges(o.panels["a"].V, o.panels["a"].F)
    on = np.isin(q[:, 0], mid) & np.isin(q[:, 1], mid)
    assert np.degrees(np.median(ang[on])) > 20 and np.degrees(np.percentile(ang[~on], 95)) < 6


def test_layers_keep_their_side():
    c = coat(barrel(-.5, .5, 0)); V, F, e = grid(barrel(-.4, .4, 12)); V = V + [0, 3, 0]
    c.add(Panel("over", V, F, e)); _, r = R.relax(c)
    assert r["penetration"]["after"]["checked"] > 100 and r["penetration"]["after"]["max_mm"] < 0.5


def test_curvature_matches_sphere():
    def cap(u, v):
        a, b = .5 * (u - .5), .5 * (v - .5)
        return 300 * np.c_[np.sin(a) * np.cos(b), np.cos(a) * np.cos(b), np.sin(b)]
    m = R.curvature_map(coat(cap))["a"]
    full = np.degrees(.5 * 2 * np.sin(.25))                  # solid angle of the patch
    assert .85 * full < m["net"] < full
