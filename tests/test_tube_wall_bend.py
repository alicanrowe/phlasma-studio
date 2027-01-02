"""The bend a bolted flange puts into a tube's wall (cad/pressure_vessel.wall_bend), against finite elements of the same tube: a section turned round the axis, written here with nothing from the
code it checks. The two formulas behind it are the flange as a ring (J. Eng. Studies and Research 29 (2023) 1, eq. 2) and the wall as a cylinder bent at its edge (ASME III appendix A, A-2240)."""
import json
import math
import os

import numpy as np
import pytest

from phlasma.cad import pressure_vessel as PV

skfem = pytest.importorskip("skfem")


def solved(p, ri, ro, F, rbc, tf, rc, free, E, nu, at, n=5):
    """(stress along the outside of the wall `at` mm from the flange, degrees the flange turns from bore to rim, highest von Mises stress in the wall) from axisymmetric finite elements; half the tube, z = 0 at its middle"""
    from skfem import Basis, BilinearForm, ElementQuad2, ElementVector, FacetBasis, LinearForm, MeshQuad, condense, solve
    from skfem.helpers import grad
    l, t = free / 2, ro - ri
    near = np.r_[np.linspace(0, l - 6 * t, 30)[:-1], np.linspace(l - 6 * t, l, 6 * n + 1)] if l > 6 * t else np.linspace(0, l, 40)
    zs = np.r_[near, np.linspace(l, l + tf, 2 * n + 1)[1:]]
    rs = np.r_[np.linspace(ri, ro, n + 1), np.linspace(ro, rc, 3 * n + 1)[1:]]
    m = MeshQuad.init_tensor(rs, zs)
    mid = m.p[:, m.t].mean(axis=1)
    m = m.remove_elements(np.nonzero((mid[0] > ro) & (mid[1] < l))[0])
    B = Basis(m, ElementVector(ElementQuad2()), intorder=4)
    lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))

    @BilinearForm
    def a(u, v, w):
        r, g, h = w.x[0], grad(u), grad(v)
        e, d = (g[0, 0], g[1, 1], u[0] / r), (h[0, 0], h[1, 1], v[0] / r)
        return r * (lam * sum(e) * sum(d) + 2 * mu * sum(x * y for x, y in zip(e, d)) + mu * (g[0, 1] + g[1, 0]) * (h[0, 1] + h[1, 0]))

    bore = FacetBasis(m, B.elem, facets=m.facets_satisfying(lambda x: (abs(x[0] - ri) < 1e-9) & (x[1] < l)), intorder=4)
    back = FacetBasis(m, B.elem, facets=m.facets_satisfying(lambda x: (abs(x[1] - l) < 1e-9) & (x[0] > ro)), intorder=8)
    band = lambda r: np.maximum(0.0, 1 - ((r - rbc) / 5.0) ** 2)
    total = 2 * math.pi * LinearForm(lambda v, w: w.x[0] * band(w.x[0]) * v[1]).assemble(back)
    share = F / total.sum()
    f = LinearForm(lambda v, w: p * w.x[0] * v[0]).assemble(bore) + share * LinearForm(lambda v, w: w.x[0] * band(w.x[0]) * v[1]).assemble(back)
    u = solve(*condense(a.assemble(B), f, D=B.get_dofs(lambda x: abs(x[1]) < 1e-9).all("u^2")))
    far = np.linspace(0.5 * t, min(l, 12 * t) - 0.02, 60)          # nearer the flange than half a wall, the sharp corner has no true stress of its own
    x = np.r_[far, at]

    def surface(r, press, side):
        """(along, round, through) stress at the distances x, on the surface at radius r"""
        q = B.probes(np.array([np.r_[np.full(len(x), r), np.full(2 * len(x), r - side * 1e-3)], np.r_[l - x, l - x - 0.01, l - x + 0.01]]))
        v = (q @ u).reshape(2, 3, -1)
        ez, et = (v[1, 2] - v[1, 1]) / 0.02, v[0, 0] / r
        er = (-press - lam * (ez + et)) / (lam + 2 * mu)
        return [lam * (ez + et + er) + 2 * mu * e for e in (ez, et, er)]
    mises = lambda s: np.sqrt(0.5 * ((s[0] - s[1]) ** 2 + (s[1] - s[2]) ** 2 + (s[2] - s[0]) ** 2))
    out, inn = surface(ro, 0.0, 1), surface(ri, p, -1)
    rim = (B.probes(np.array([[rc, ri], [l + tf / 2] * 2])) @ u).reshape(2, -1)
    return float(out[0][-1]), math.degrees((rim[1, 0] - rim[1, 1]) / (rc - ri)), float(max(mises(out)[:-1].max(), mises(inn)[:-1].max()))


TUBES = [dict(p=1.0, ri=30.0, ro=32.0, F=3986.0, rbc=41.0, tf=8.0, rc=50.0, free=134.0, E=68900.0, nu=0.33), dict(p=1.0, ri=50.0, ro=52.0, F=9700.0, rbc=61.0, tf=12.0, rc=70.0, free=276.0, E=68900.0, nu=0.33),
         dict(p=3.0, ri=20.0, ro=23.0, F=6200.0, rbc=32.0, tf=8.0, rc=41.0, free=104.0, E=193000.0, nu=0.29), dict(p=1.0, ri=150.0, ro=154.0, F=75000.0, rbc=163.0, tf=20.0, rc=172.0, free=40.0, E=68900.0, nu=0.33),
         dict(p=5.0, ri=50.0, ro=52.0, F=48500.0, rbc=61.0, tf=24.0, rc=70.0, free=252.0, E=68900.0, nu=0.33)]


@pytest.mark.parametrize("k", TUBES, ids=["example", "wide", "small steel", "short", "thick flange"])
def test_the_wall_bends_as_finite_elements_say(k):
    mine, (along, turn, worst) = PV.wall_bend(**k), solved(**k, at=k["ro"] - k["ri"])
    assert 0.98 * worst < mine["mpa"] < 1.7 * worst          # the number the check judges: never under the finite elements by more than their mesh is good for
    assert 0.75 * turn < mine["turn_deg"] < 1.1 * turn
    if k["tf"] < 10 * (k["ro"] - k["ri"]):          # by a flange as thick as ten walls, the wall bends more from the pressure than from the bolts
        assert 0.98 * along < PV.wall_bend(**k, at=k["ro"] - k["ri"])["axial"] < 1.3 * along


def test_the_check_is_in_the_record_and_every_tube_made_passes_it(tmp_path):
    for i, job in enumerate(({"pressure_mpa": 1.0, "inner_diameter_mm": 60, "length_mm": 150}, {"pressure_mpa": 3, "inner_diameter_mm": 40, "length_mm": 120})):
        out = tmp_path / str(i)
        PV.pressure_vessel(job, str(out), lambda *a, **k: None)
        s = json.load(open(out / "pressure_vessel.json"))
        assert s["verified"] and s["wall_bend_mpa"] * PV.ROOM <= s["stresses_mpa"]["allowed"]
        rows = json.load(open(out / "verify" / "seal" / "sealed_record.json"))["requirements"]
        row = next(r for r in rows if "flange bends it" in r["text"])
        assert row["status"].startswith("verified")
        assert os.path.exists(out / "tube.step")


def test_weak_flange_bends_the_wall_more():
    k = TUBES[0]
    plain = PV.wall_bend(**k)["mpa"]
    groove = {"depth_mm": 2.64, "inner_radius_mm": 31.0, "outer_radius_mm": 35.62}
    assert PV.wall_bend(**k, seal=groove, hole=6.6)["mpa"] > 1.2 * plain
    assert PV.wall_bend(**{**k, "tf": 14.0})["mpa"] < 0.7 * plain
