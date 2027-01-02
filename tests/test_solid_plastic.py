"""Judge for phlasma.cad.solid_plastic (simulation only, nothing built). Deterministic, CPU only.

Published targets, all read on 1 Jan 2027 on the pages named (the NAFEMS report R0049 itself was not read):
1. NAFEMS R0049 PL-3, 3D plasticity, prescribed strains. Case: https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/ans_vm/vmr049pl3.html . Targets: the
   TARGETX/Y/Z/EF lines of .../vmr049pl3a187txt.html (perfectly plastic) and .../vmr049pl3b190txt.html (isotropic hardening, ET = E / 5).
2. Deep double-edge-notched bar, plane strain, limit 2.97 x yield on the ligament: Nagtegaal, Parks, Rice, CMAME 4 (1974) 153, eq. (5.2), p. 171,
   http://esag.harvard.edu/rice/050_NagtegaalParksRice_FE_CMAME74.pdf
3. Thick tube, a 100, b 200, yield 240 MPa: limit 0.19209 GPa (footnote 2, p. 12, after de Souza Neto), plastic front at 186.67 mm for 0.19 GPa (p. 13):
   https://arxiv.org/pdf/2405.04970
4. Tube a 4, b 10, yield 10: front at 6.86 for p = 9.29 (section 8.4); sphere a 4, b 10: front at 7.047 for p = 15.66 (8.5); simply supported circular plate,
   limit pressure 0.2609 in theory, 0.2594 in that paper (8.6): L. L. Yaw, https://arxiv.org/pdf/2312.01559
5. Rectangular beam in bending, rotation 0.01200, 0.01469, 0.02078 at M / M_yield = 1, 1.1666, 1.3333, limit 1.5: Ansys VM24 (Timoshenko),
   https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/ans_vm/Hlp_V_VM24.html
6. Second order (equilibrium of the bent shape): cantilever with axial and side load, AISC 360-16 commentary Fig. C-C2.3, benchmark problem Case 2, values without shear:
   base moment 336, 469, 598, 848 kip-in and tip deflection 0.901, 1.33, 1.75, 2.56 in at 0, 100, 150, 200 kips, https://enme.umd.edu/~ccfu/ref/a360-16-spec-and-commentary.pdf
Closed form: residual stress of the tube after unloading, from eqs. (2.1)-(2.5) and the elastic unloading of Trojnacki and Krasinski, J. Theor. Appl. Mech. 52 (2014) 731,
   https://yadda.icm.edu.pl/baztech/element/bwmeta1.element.baztech-01f925fd-bf0a-404b-96d7-3b6308142434/c/DL_trojnacki-krasinski.pdf"""
import json
import math
import os

import numpy as np
import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("netgen")
pytest.importorskip("skfem")

from phlasma.cad import solid_common as SC  # noqa: E402
from phlasma.cad import solid_plastic as SP  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

MIN3 = (bd.Align.MIN,) * 3
MINZ = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)


def quiet(*a, **k):
    pass


def block(xs, ys, zs):
    """structured mesh, six tets per brick"""
    X = np.array([[x, y, z] for x in xs for y in ys for z in zs], float)
    ny, nz, T = len(ys), len(zs), []
    for a in range(len(xs) - 1):
        for b in range(ny - 1):
            for c in range(nz - 1):
                v = [(a + (k >> 2 & 1)) * ny * nz + (b + (k >> 1 & 1)) * nz + c + (k & 1) for k in range(8)]
                for p, q in ((4, 2), (4, 1), (2, 4), (2, 1), (1, 4), (1, 2)):
                    t = [v[0], v[p], v[p + q], v[7]]
                    T.append(t if np.linalg.det(X[t[1:]] - X[t[0]]) > 0 else [t[0], t[2], t[1], t[3]])
    return {"points": X, "tets": np.array(T)}


def plane(a, v):
    return {"plane": a, "at": float(v)}


def at(a, v, dofs="xyz"):
    return {"select": plane(a, v), "dofs": dofs}


# ---------------------------------------------------------------- material point
def test_return_map_tangent_and_consistency():
    """tangent against finite differences, stress on the yield surface, both hardening kinds at once and a table"""
    rng = np.random.default_rng(0)
    for mat in (SP.Material(2e5, 0.3, 200), SP.Material(2e5, 0.3, 200, hardening=3000, kinematic=5000), SP.Material(2e5, 0.3, 200, table=[[0, 200], [1e-3, 250], [4e-3, 260]])):
        eps, ep = rng.normal(0, 3e-3, (40, 6)), rng.normal(0, 1e-4, (40, 6))
        ep[:, :3] -= ep[:, :3].mean(1)[:, None]
        p = np.abs(rng.normal(0, 1e-3, 40))
        s, ep2, p2, data = mat.update(eps, ep, p)
        assert data[0].sum() > 30
        back = 2 * mat.C / 3 * ep2 * np.array([1, 1, 1, .5, .5, .5])
        assert np.allclose(SP.von_mises(s - back)[data[0]], mat.flow(p2)[0][data[0]], rtol=1e-10) and np.allclose(ep2[:, :3].sum(1), 0, atol=1e-12)
        D = mat.tangent(data, mix=0.0)
        for k in range(6):
            d = np.zeros(6)
            d[k] = 1e-8
            fd = (mat.update(eps + d, ep, p)[0] - mat.update(eps - d, ep, p)[0]) / 2e-8
            assert np.abs(fd - D[..., k]).max() < 1e-4 * mat.E, k


def test_uniaxial_cycle_isotropic_and_kinematic():
    """bar pulled to 1 % plastic strain and pushed back: isotropic hardening yields at -(sy + H p), kinematic at 2 sy below the peak (closed form)"""
    for kw, back in (({"hardening": 2000.0}, -220.0), ({"kinematic": 2000.0}, -180.0)):
        mat = SP.Material(2e5, 0.3, 200, **kw)
        M = SP.PlasticModel(block([0, 1], [0, 1], [0, 1]), mat)
        for a in "xyz":
            M.fix(plane(a, 0), a)
        M.fix(plane("x", 1), "x")
        M.start()
        X = M.basis.doflocs
        end = (X[0] > 0.999) & (np.arange(M.basis.N) % 3 == 0)
        s = M.virgin()
        s = M.step(s, lam=0.0, held=np.where(end, 220 / 2e5 + 0.01, 0))
        assert s.stress[..., 0] == pytest.approx(220, rel=1e-6) and s.p == pytest.approx(0.01, rel=1e-6)
        s = M.step(s, lam=0.0, held=np.where(end, 220 / 2e5 + 0.01 - (220 - back) / 2e5 - 0.001 * (1 + 2000 / 2e5), 0))
        assert s.stress[..., 0] == pytest.approx(back - 2000 * 0.001, rel=1e-5)


# ---------------------------------------------------------------- published cases; each function returns our number(s)
PL3A = [[7.5, 2.5, 2.5, 5.0], [16.365, 19.692, 13.942, 5.0], [17.595, 21.766, 23.138, 5.0], [8.710, 5.277, 11.013, 5.0], [2.747, 0.262, -3.009, 5.0]]
PL3B = [[7.5, 2.5, 2.5, 5.0], [16.894, 20.218, 12.886, 6.359], [16.291, 22.236, 23.972, 6.976], [6.934, 4.459, 13.606, 8.195], [1.934, -0.541, -1.393, 2.994]]


def pl3(n, H):
    R = 2.5e-5
    M = SP.PlasticModel(block(*[np.linspace(0, 1, n + 1)] * 3), SP.Material(250e3, 0.25, 5, hardening=H))
    for a in "xyz":
        M.fix(plane(a, 0), a)
        M.fix(plane(a, 1), a)
    M.start()
    X, N, s, d, out = M.basis.doflocs, np.arange(M.basis.N), M.virgin(), np.zeros(3), []
    for a, sign in ((0, 1), (0, 1), (1, 1), (1, 1), (2, 1), (2, 1), (0, -1), (0, -1), (1, -1), (1, -1), (2, -1), (2, -1)):
        for _ in range(10):
            d[a] += sign * R / 10
            s = M.step(s, lam=0.0, held=np.where(X[N % 3, N] > 0.999, d[N % 3], 0))
        assert np.ptp(s.stress, axis=(0, 1)).max() < 1e-3
        out.append([*s.stress[0, 0, :3], SP.von_mises(s.stress)[0, 0]])
    return np.array(out)[[0, 3, 6, 9, 11]]  # the listing's rows 1, 4, 7, 10 and the end (its row "13" is the last step)


def den(n, volumetric="linear"):
    """quarter of the bar, W / b = 10, H / W = 3, a slice held in z; returns net stress at the limit over yield"""
    xs = np.r_[1 - np.linspace(1, 0, n + 1) ** 1.5, 1 + 9 * np.linspace(0, 1, n + 3)[1:] ** 2.2]
    M = SP.PlasticModel(block(xs, 30 * np.linspace(0, 1, 2 * n + 1) ** 3, [0, 0.3]), SP.Material(1000, 0.3, 1.0), volumetric)
    for f in ((plane("x", 0), "x"), (plane("z", 0), "z"), (plane("z", 0.3), "z"), ({"box": [[0, 0, 0], [1, 0, 0.3]]}, "y")):
        M.fix(*f)
    M.load(plane("y", 30), force=[0, 0.3, 0])
    M.start()
    r = M.trace()
    assert r["end"] == "plateau"
    return r["last"].lam


def tube(a, b, t, h, E, sy, **mat):
    """quarter tube in plane strain under 1 MPa inside"""
    g = (bd.Cylinder(b, t, align=MINZ) - bd.Cylinder(a, t, align=MINZ)) & bd.Box(2 * b, 2 * b, t, align=MIN3)
    M = SP.PlasticModel(SC.mesh_curved(g, h), SP.Material(E, 0.3, sy, **mat))
    for f in (at("x", 0, "x"), at("y", 0, "y"), at("z", 0, "z"), at("z", t, "z")):
        M.fix(**f)
    M.load(lambda x, y, z: np.hypot(x, y) < a * 1.0001, pressure=1.0)
    M.start()
    return M


def front(M, s, a, t):
    """radius of the plastic front from the yielded volume of a quarter tube"""
    return math.sqrt(a * a + 4 * M.w[s.p > 1e-7].sum() / (math.pi * t))


def sphere(h):
    g = (bd.Sphere(10) - bd.Sphere(4)) & bd.Box(20, 20, 20, align=MIN3)
    M = SP.PlasticModel(SC.mesh_curved(g, h), SP.Material(1000, 0.3, 10))
    for a in "xyz":
        M.fix(plane(a, 0), a)
    M.load(lambda x, y, z: np.sqrt(x * x + y * y + z * z) < 4.001, pressure=1.0)
    M.start()
    s = M.trace(cap=16, marks=(15.66,))["states"][15.66]
    return (64 + 6 * M.w[s.p > 1e-6].sum() / math.pi) ** (1 / 3)


def plate(h, volumetric="linear"):
    """quarter of the circular plate, rim held in z over its height; returns the limit pressure"""
    g = bd.Cylinder(10, 1, align=MINZ) & bd.Box(20, 20, 1, align=MIN3)
    M = SP.PlasticModel(SC.mesh_curved(g, h), SP.Material(1e4, 0.24, 16.0), volumetric)
    M.fix(plane("x", 0), "x")
    M.fix(plane("y", 0), "y")
    M.fix(lambda x, y, z: np.hypot(x, y) > 9.99, "z")
    M.load(plane("z", 1), pressure=1.0)
    M.start()
    r = M.trace()
    assert r["end"] == "plateau"
    return r["last"].lam


def beam(n):
    """half of the 10 in beam, 1 x 2 in, rotation prescribed at the end; returns M / M_yield at the published rotations, and far into the plastic range"""
    M = SP.PlasticModel(block(np.linspace(0, 5, 2 * n + 2), np.linspace(-1, 1, 2 * n + 1), np.linspace(0, 1, n + 1)), SP.Material(30e6, 0.3, 36000.0))
    M.fix(plane("x", 0), "x")
    M.fix(plane("x", 5), "x")
    M.fix({"box": [[0, 0, 0], [0, 0, 1]]}, "y", on="points")
    for x in (0, 5):
        M.fix({"box": [[x, 0, 0], [x, 0, 0]]}, "z", on="points")
    M.start()
    X = M.basis.doflocs
    end = (X[0] > 4.999) & (np.arange(M.basis.N) % 3 == 0)
    s, out, last = M.virgin(), [], 0.0
    for th in (0.0120, 0.01469, 0.02078, 0.1185):
        for v in np.linspace(last, th, 4)[1:]:
            s = M.step(s, lam=0.0, held=np.where(end, -v / 2 * X[1], 0))
        last = th
        out.append(-float((M.internal(s.stress) * X[1])[end].sum()) / 24000)
    return out


def residual(M, p, a, b, sy, t):
    """(largest error of the residual hoop and radial stress over sy, error of the hoop stress at the bore) after loading to p and unloading, against Hill + Lame"""
    r = M.trace(cap=p * 1.01, marks=(p,))
    s1 = r["states"][p]
    s0 = M.to_load(s1, 0.0)
    from skfem import Basis, ElementTetP1
    x = np.asarray(Basis(M.mesh, ElementTetP1(), intorder=SP.ORDER).global_coordinates())
    rr, k = np.hypot(x[0], x[1]), 2 * sy / math.sqrt(3)
    from scipy.optimize import brentq
    c = brentq(lambda c: k * (math.log(c / a) + 0.5 * (1 - c * c / b / b)) - p, a, b)
    inner = rr < c
    sr = np.where(inner, k * (-0.5 - np.log(c / np.minimum(rr, c)) + c * c / 2 / b / b), k * c * c / 2 / b / b * (1 - b * b / rr ** 2))
    st = np.where(inner, k * (0.5 - np.log(c / np.minimum(rr, c)) + c * c / 2 / b / b), k * c * c / 2 / b / b * (1 + b * b / rr ** 2))
    q = p * a * a / (b * b - a * a)
    sr, st = sr - q * (1 - b * b / rr ** 2), st - q * (1 + b * b / rr ** 2)
    n = np.stack([x[0] / rr, x[1] / rr])
    S = np.moveaxis(s0.stress, -1, 0)
    fr = S[0] * n[0] ** 2 + S[1] * n[1] ** 2 + 2 * S[3] * n[0] * n[1]
    ft = S[0] * n[1] ** 2 + S[1] * n[0] ** 2 - 2 * S[3] * n[0] * n[1]
    i = rr.argmin()
    rms = math.sqrt(float((M.w * ((fr - sr) ** 2 + (ft - st) ** 2)).sum() / M.w.sum())) / sy
    return rms, float(ft.flat[i]), float(st.flat[i]), s1, s0


# ---------------------------------------------------------------- tests of the published cases
@pytest.mark.parametrize("H,target", [(0.0, PL3A), (250e3 * 50e3 / 200e3, PL3B)])
def test_nafems_pl3(H, target):
    for n in (1, 2):
        assert np.abs(pl3(n, H) - np.array(target)).max() < 2e-3  # the targets are printed to 0.001


def test_notched_bar_limit_and_no_locking():
    ref = (2 + math.pi) / math.sqrt(3)
    e = [den(n) / ref - 1 for n in (2, 4)]
    assert 0 < e[1] < e[0] < 0.1 and e[1] < 0.03, e
    assert den(4, "full") / ref - 1 > 2.5 * e[1]  # the plain P2 tet locks here


def test_tube_limit_front_and_partly_plastic():
    for h in (60, 30):
        M = tube(100, 200, 20, h, 210e3, 240)
        r = M.trace(marks=(190.0,))
        assert r["end"] == "plateau" and abs(r["last"].lam / 192.09 - 1) < 0.003
        assert abs(front(M, r["states"][190.0], 100, 20) / 186.67 - 1) < 0.02


def test_tube_residual_stress_after_unloading():
    e = []
    for h in (3, 1.2):
        M = tube(4, 10, 1, h, 1000, 10)
        rms, bore, exact, s1, s0 = residual(M, 9.29, 4, 10, 10, 1)
        assert abs(front(M, s1, 4, 1) / 6.86 - 1) < 0.04
        assert np.abs(s0.p - s1.p).max() < 1e-9  # unloading is elastic below twice the first-yield pressure (9.70) ...
        e.append(rms)
    assert e[1] < e[0] and e[1] < 0.02 and abs(bore / exact - 1) < 0.03, (e, bore, exact)
    s1 = M.trace(cap=10.4, marks=(10.35,))["states"][10.35]
    assert (M.to_load(s1, 0.0).p - s1.p).max() > 1e-5  # ... and not above it


def test_iterative_route_gives_the_same_answer(monkeypatch):
    M = tube(100, 200, 20, 60, 210e3, 240)
    want = M.trace(cap=185)["curve"]
    monkeypatch.setattr(SP, "DIRECT_MAX_SEPARATOR", 0)
    M = tube(100, 200, 20, 60, 210e3, 240)
    assert "pyamg" in M.lin.kind and np.allclose(M.trace(cap=185)["curve"], want, rtol=1e-4)


def test_sphere_front():
    assert abs(sphere(1.5) / 7.047 - 1) < 0.02


def test_circular_plate_limit():
    p = [plate(h) for h in (3, 1.5)]
    assert all(abs(v / 0.2609 - 1) < 0.03 for v in p), p


def test_beam_moment_rotation():
    m = beam(2)
    assert np.allclose(m[:3], [1, 1.1666, 1.3333], rtol=5e-3) and 1.47 < m[3] < 1.5, m  # at ten times the yield rotation; the limit itself needs infinite rotation


# ---------------------------------------------------------------- second order
def cantilever(P, H, sy, h=30.0):
    """20 x 10 x 300 standing bar, root held flat but free to widen, axial load P and side load H at the top"""
    M = SP.SecondOrder(SC.mesh_curved(bd.Box(20, 10, 300, align=MIN3), h), SP.Material(205e3, 0.3, sy))
    M.fix(plane("z", 0), "z")
    M.fix({"box": [[0, 0, 0], [0, 10, 0]]}, "x", "points")
    M.fix({"box": [[0, 0, 0], [20, 0, 0]]}, "y", "points")
    M.load(plane("z", 300), force=[0, H, -P])
    M.start()
    return M


AISC = ((0, 336, 0.901), (100, 469, 1.33), (150, 598, 1.75), (200, 848, 2.56))  # kips, kip-in, in


def aisc_case2(h=30.0):
    """(moment, deflection) over their values without axial load, ours and published, at the same P L^2 / E I (W14x48: L 336 in, E 29000 ksi, I 484 in4, as the 0.901 in confirm)"""
    EI, out, d0 = 205e3 * 20 * 10 ** 3 / 12, [], None
    for kips, moment, tip in AISC:
        P = kips * 336.0 ** 2 / (29000 * 484) * EI / 300 ** 2
        r = cantilever(P, 2.0, 9000.0, h).climb(1.0, 0.5)
        assert r["end"] == "cap"
        d = np.abs(r["last"].u.reshape(-1, 3)[:, 1]).max()
        d0 = d0 or d
        out.append((1 + P * d / 600, d / d0, moment / 336, tip / 0.901))
    return np.array(out)


def test_aisc_beam_column_benchmark():
    v = aisc_case2()
    assert np.allclose(v[:, 0], v[:, 2], rtol=0.005) and np.allclose(v[:, 1], v[:, 3], rtol=0.005), v  # AISC asks for 3 % and 5 %


def test_second_order_collapse_of_a_beam_column():
    """loads at which a separate beam integration (elastic-plastic rectangle, equilibrium on the bent shape) collapses at 1.0; the unchanged shape carries 1.5 times as much"""
    r = cantilever(3593.6, 237.25, 250.0, 15.0).climb(1.5, 0.4)
    assert r["end"] == "limit" and 0.97 < r["factor"] < 1.02, r["factor"]


def test_follower_pressure_and_tangent():
    """quarter ring under outside pressure buckles at 3 E I / R^3 when the pressure turns with the surface, at 4 E I / R^3 when it does not; and the Newton matrix is the derivative of the residual"""
    def cyl(r):
        return bd.Cylinder(r, 3, align=MINZ)
    M = SP.SecondOrder(SC.mesh_curved((cyl(51) - cyl(49)) & bd.Box(99, 99, 3, align=MIN3), 6), SP.Material(2e5, 0.0, 2000.0))
    for a in "xyz":
        M.fix(plane(a, 0), a)
    M.load(lambda x, y, z: np.hypot(x, y) > 50.98, pressure=3 * 2e5 * (8 / 12) / 50 ** 3 * 50 / 51)
    M.start()
    f = M.climb(2.0, 0.3)["factor"]
    assert 0.98 < f < 1.05, f
    M.mat.s = np.array([1e9])
    rng = np.random.default_rng(0)
    u, d = rng.normal(size=(2, M.basis.N))
    u[M.D], d[M.D] = 0, 0
    old, e, q = M.virgin(), 1e-6, M.lin.q
    M.balance(1e-3 * u, 0.5, old, True)
    K = M.lin._times(d[q])
    fd = (M.balance(1e-3 * u - e * d, 0.5, old)[0] - M.balance(1e-3 * u + e * d, 0.5, old)[0])[q] / (2 * e)
    assert np.linalg.norm(K - fd) < 1e-5 * np.linalg.norm(fd)


def test_snap_through_is_not_jumped_over():
    """shallow clamped two-bar arch: beyond its snap load (93.9 N for the symmetric shape, separate shallow-arch solution) there is a stable upside-down shape, which must not count"""
    with bd.BuildPart() as bp:
        with bd.BuildSketch(bd.Plane.XZ):
            with bd.BuildLine():
                bd.Polyline((-100, 0), (0, 6), (100, 0), (100, 1), (0, 7), (-100, 1), close=True)
            bd.make_face()
        bd.extrude(amount=10)
    M = SP.SecondOrder(SC.mesh_curved(bp.part, 12), SP.Material(205e3, 0.3, 900.0))
    for x in (-100, 100):
        M.fix(plane("x", x))
    M.load({"box": [[-15, -20, 5], [15, 20, 8]]}, force=[0, 0, -93.9])
    M.start()
    r = M.climb(4.0, 0.3)
    assert r["end"] == "limit" and r["factor"] < 1.15, r["factor"]


# ---------------------------------------------------------------- the check
@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    d = tmp_path_factory.mktemp("plastic")

    def put(name, shape):
        bd.export_step(shape, str(d / (name + ".step")))
    put("bar", bd.Box(60, 10, 10, align=MIN3))
    put("strut", bd.Box(6, 6, 300, align=MIN3))
    put("tube", (bd.Cylinder(200, 40, align=MINZ) - bd.Cylinder(100, 40, align=MINZ)) & bd.Box(300, 300, 40, align=MIN3))
    web = bd.Box(120, 20, 3, align=MIN3)
    for x in (50.2, 69.8):
        web -= bd.Pos(x, 10, 0) * bd.Cylinder(9.6, 10)
    put("web", web)
    b = bd.Box(60, 40, 6, align=MIN3) + bd.Box(6, 40, 60, align=MIN3)
    b = bd.fillet([e for e in b.edges().filter_by(bd.Axis.Y) if abs(e.center().X - 6) < 1e-6 and abs(e.center().Z - 6) < 1e-6], 5)
    for y in (10, 30):
        b -= bd.Pos(40, y, 0) * bd.Cylinder(3.3, 20)
    put("bracket", b)
    put("two", bd.Compound([bd.Box(10, 10, 10, align=MIN3), bd.Pos(10, 0, 0) * bd.Box(10, 10, 10, align=MIN3)]))
    return str(d)


def pull(x, *f):
    return {"select": plane("x", x), "force": [float(v) for v in (*f, 0, 0)[:3]]}


def spec(**k):
    """10 x 10 bar, 60 long, in tension at 1 / 2 of yield"""
    s = {"name": "bar", "geometry": "bar.step", "maxh_mm": 20, "E_mpa": 70e3, "nu": 0.3, "yield_mpa": 250, "fixes": [at("x", 0)], "loads": [pull(60, 12500)], "min_collapse_factor": 1.5}
    return {q: v for q, v in {**s, **k}.items() if v is not None}


def rows_of(r):
    return dict(zip(r["result"]["row_names"], r["rows"]))


def test_bar_passes_and_overloaded_bar_is_rejected(parts):
    r = SP.plastic_check(spec(), parts)
    assert r["pass"] and "LOWER BOUND" in r["rows"][0]["text"] and "yield 250 MPa set by the spec" in r["rows"][0]["text"]
    r = SP.plastic_check(spec(loads=[pull(60, 30000)], max_plastic_strain=0.01, max_permanent_set_mm=0.1, repeated=True), parts)  # cannot even reach the service load
    c = rows_of(r)["collapse"]
    assert not r["pass"] and c["value"] == pytest.approx(25000 / 30000, rel=0.01) and "gives way at" in c["text"]
    assert not any(rows_of(r)[k]["pass"] for k in ("collapse", "plastic_strain", "permanent_set", "repeated"))


def test_strain_and_set_limits(parts):
    """cantilever at 1.3 x first yield: holds at 1.05, but bends for good"""
    s = spec(loads=[pull(60, 0, 0, -900)], min_collapse_factor=1.05, max_plastic_strain=0.05, max_permanent_set_mm=1.0)
    r = SP.plastic_check(s, parts)
    c = rows_of(r)
    sv = r["result"]["runs"][-1]["service"]
    assert r["pass"], [q["text"] for q in r["rows"] if not q["pass"]]
    assert sv["permanent_set_mm"] > 0.005 and sv["max_plastic_strain"] > 5e-4 and sv["residual_von_mises_mpa"] > 20
    assert c["permanent_set"]["value"] >= sv["permanent_set_mm"] and c["plastic_strain"]["value"] >= sv["max_plastic_strain"]
    r = SP.plastic_check({**s, "max_plastic_strain": 1e-4, "max_permanent_set_mm": 0.001}, parts)
    assert not r["pass"] and rows_of(r)["collapse"]["pass"] and not rows_of(r)["plastic_strain"]["pass"] and not rows_of(r)["permanent_set"]["pass"]


def test_margin_is_judged_to_two_percent(parts):
    """tube at 1.45 and 1.53 times its published limit load, limit 1.5: the first must fail, the second pass, even on a coarse mesh"""
    s = spec(geometry="tube.step", maxh_mm=100, E_mpa=210e3, yield_mpa=240, symmetry=True, fixes=[at("x", 0, "x"), at("y", 0, "y"), at("z", 0, "z"), at("z", 40, "z")])
    for k, ok in ((1.45, False), (1.53, True)):
        r = SP.plastic_check({**s, "loads": [{"select": {"near": [0, 0, 20], "radius": 103}, "pressure": 192.09 / k}]}, parts)
        assert r["pass"] is ok and r["rows"][0]["value"] == pytest.approx(k, rel=0.005) and "symmetry plane" in r["rows"][0]["text"]
    r = SP.plastic_check({**{k: v for k, v in s.items() if k != "symmetry"}, "loads": [{"select": {"near": [0, 0, 20], "radius": 103}, "pressure": 80.0}]}, parts)
    assert not r["pass"] and not rows_of(r)["symmetry_given"]["pass"]


def test_ordinary_bracket_passes_at_default_settings(parts):
    r = SP.plastic_check({"name": "bracket", "geometry": "bracket.step", "maxh_mm": 6, "material": "6061_T6", "fixes": [at("x", 0)], "loads": [pull(60, 0, 0, -400)], "min_collapse_factor": 2,
                          "max_plastic_strain": 0.002, "max_permanent_set_mm": 0.05}, parts)
    assert r["pass"], [q["text"] for q in r["rows"] if not q["pass"]]
    assert "materials.py (6061_T6; a typical value, not a guaranteed minimum)" in r["rows"][0]["text"]


# ---------------------------------------------------------------- ways past the check
def test_strain_and_set_come_from_the_bent_shape(parts):
    """axial 4130 N and side 178 N on a 20 x 10 x 300 cantilever: the unchanged shape stays elastic at the service load, the bent one yields"""
    bd.export_step(bd.Box(20, 10, 300, align=MIN3), os.path.join(parts, "post.step"))
    s = spec(geometry="post.step", maxh_mm=30, E_mpa=205e3, fixes=[at("z", 0)], loads=[{"select": plane("z", 300), "force": [0, 182, -4210]}], min_collapse_factor=1.0, max_plastic_strain=0.02, max_permanent_set_mm=5)
    r = SP.plastic_check(s, parts)
    c, two = rows_of(r), r["result"]["second_order"]
    assert r["result"]["runs"][-1]["service"]["max_plastic_strain"] == 0 and two[-1]["service"]["max_plastic_strain"] > 1e-5
    assert c["plastic_strain"]["value"] >= two[-1]["service"]["max_plastic_strain"] and c["permanent_set"]["value"] >= two[-1]["service"]["permanent_set_mm"] > 0 and "bent shape" in c["plastic_strain"]["text"]


def test_warnings_are_in_the_rows(parts):
    r = SP.plastic_check(spec(loads=[pull(60, 12.5)]), parts)  # 12.5 kN typed as 12.5
    assert "check that forces are in N" in r["rows"][0]["text"]
    r = SP.plastic_check(spec(yield_mpa=2600), parts)
    assert "above nearly every metal" in r["rows"][0]["text"] and "nothing yields at the required" in r["rows"][0]["text"]


def test_slim_strut_is_not_passed_on_strength(parts):
    """collapse at 47 x, Euler buckling at 1.2 x"""
    r = SP.plastic_check(spec(geometry="strut.step", fixes=[at("z", 0)], loads=[{"select": plane("z", 300), "force": [0, 0, -math.pi ** 2 * 7e4 * 108 / (4 * 300 ** 2) / 1.2]}]), parts)
    c = rows_of(r)
    assert c["collapse"]["pass"] and not c["buckling"]["pass"] and r["result"]["buckling_factor"] == pytest.approx(1.2, rel=0.02)


def test_thin_web_is_found_by_the_second_mesh(parts):
    """two 0.4 mm ligaments beside each hole: 600 N at most. The first mesh (20 mm) alone passes"""
    r = SP.plastic_check(spec(geometry="web.step", maxh_mm=25, loads=[pull(120, 600 / 1.25)]), parts)
    assert r["result"]["runs"][0]["collapse_factor"] > 1.5 and not r["pass"] and not r["rows"][0]["pass"]


def test_unconverged_is_unsolved_not_collapse(parts, monkeypatch):
    def stop(self, *a, **k):
        raise SP.PlasticError("made to fail")
    monkeypatch.setattr(SP.PlasticModel, "step", stop)
    r = SP.plastic_check(spec(loads=[pull(60, 20000)]), parts)
    assert not r["pass"] and "UNSOLVED" in r["rows"][0]["text"] and "gives way at" not in r["rows"][0]["text"]
    monkeypatch.setattr(SP.PlasticModel, "start", stop)
    r = SP.plastic_check(spec(), parts)
    assert not r["pass"] and "NOT SOLVED" in r["rows"][0]["text"]


def test_support_or_load_that_hides_the_part(parts):
    r = SP.plastic_check(spec(maxh_mm=20, fixes=[at("x", 0), at("y", 0), at("y", 10), at("z", 0)], loads=[pull(60, 1000)]), parts)
    assert not r["pass"] and not rows_of(r)["support_size"]["pass"]
    r = SP.plastic_check(spec(maxh_mm=20, fixes=[{"select": {"box": [[0, 0, 0], [50, 10, 0]]}}], loads=[{"select": plane("z", 0), "force": [0, 0, 500]}]), parts)  # mostly pushes on its own support
    assert not r["pass"] and not rows_of(r)["load_reaches_part"]["pass"]
    with pytest.raises(BadJob, match="held in its direction"):
        SP.plastic_check(spec(loads=[pull(60, 12500), pull(0, 100)]), parts)


def test_rubber_is_outside_the_method(parts):
    r = SP.plastic_check(spec(E_mpa=5.0, yield_mpa=10, loads=[pull(60, 30)]), parts)
    assert not r["pass"] and not rows_of(r)["small_strain"]["pass"]


def test_no_requirement_fails(parts):
    r = SP.plastic_check(spec(min_collapse_factor=None), parts)
    assert not r["pass"] and not rows_of(r)["requirement_given"]["pass"] and r["rows"][0]["limit"] == 1.75 and "default, not a standard" in r["rows"][0]["assumes"]


@pytest.mark.parametrize("change", [
    {"typo": 1}, {"fixes": [{**at("x", 0), "dof": "x"}]}, {"loads": [{**pull(60, 1), "scale": 2}]}, {"loads": [pull(60, 0)]}, {"loads": [{"select": plane("x", 60), "force": [1, 0, 0], "pressure": 1}]},
    {"loads": [pull(60, float("nan"))]}, {"fixes": [{"select": {"plane": "x", "at": 0, "near": [0, 0, 0]}}]}, {"fixes": [at("x", 0, "q")]}, {"refine": 20}, {"min_collapse_factor": 0.9},
    {"min_collapse_factor": "2"}, {"max_plastic_strain": 0.2}, {"max_mesh_change": 0.5}, {"E_mpa": 70e9}, {"yield_mpa": 250e6}, {"yield_mpa": None}, {"nu": 0.5}, {"symmetry": True}, {"symmetry": "false"},
    {"repeated": "yes"}, {"geometry": "none.step"}, {"geometry": "two.step", "loads": [pull(20, 1)]}, {"material": "unobtainium"}, {"material": "6061_T6", "yield_mpa": 900},
    {"hardening_mpa": 5000}, {"hardening_mpa": 5000, "ultimate_mpa": 300}, {"kinematic_mpa": 5000, "ultimate_mpa": 300}, {"ultimate_mpa": 300}, {"stress_strain": [[0, 500], [0.1, 600]], "ultimate_mpa": 700},
    {"stress_strain": [[0, 250], [10, 260]], "ultimate_mpa": 400}, {"stress_strain": [[0, 250], [0.05, 240]], "ultimate_mpa": 400}, {"fixes": [at("x", 0, "xy")]}])
def test_bad_input(parts, change):
    with pytest.raises(BadJob):
        SP.plastic_check(spec(**change), parts)


def test_hardening_is_used_and_said(parts):
    """tension bar: 250 MPa yield, table to 300 MPa; 28 000 N is beyond the perfectly plastic bar and within the hardened one"""
    s = spec(loads=[pull(60, 28000)], min_collapse_factor=1.0, stress_strain=[[0, 250], [0.02, 290], [0.1, 300]], ultimate_mpa=300)
    r = SP.plastic_check(s, parts)
    assert r["rows"][0]["pass"] and "stress-strain table of 3 points from the spec" in r["rows"][0]["text"]
    assert r["result"]["runs"][-1]["service"]["max_plastic_strain"] > 0.014


def test_verb_through_the_cli(parts, tmp_path, capsys):
    from phlasma.core.cli import main

    def cli(job, name):
        path = os.path.join(parts, name + ".json")
        with open(path, "w") as f:
            json.dump(job, f)
        code = main(["cad", "solid_plastic", path, "--out", str(tmp_path / name), "--json"])
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    code, run = cli(spec(), "good")
    assert code == 0 and run["status"] == "ok", run
    s = json.load(open(run["outputs"]["summary"]))
    assert s["label"] == "simulation only, nothing built"
    code, run = cli(spec(min_collapse_factor=None), "none")
    assert code != 0 and run["status"] == "check_failed" and not run["checks"]["requirement_given"]["pass"]
    code, run = cli(spec(min_colapse_factor=9), "typo")
    assert run["status"] == "bad_job" and "min_colapse_factor" in json.dumps(run)


def test_verify_stage_seals_a_bad_part_as_failed(parts, tmp_path):
    from phlasma.cad import verify as V
    two = [spec(), spec(name="overloaded", loads=[pull(60, 0, 0, -2000)])]
    r = V.verify({"name": "t", "_dir": parts, "no_cache": True, "stages": {"plastic": two}}, str(tmp_path), quiet)
    rec = json.load(open(r["outputs"]["sealed_record"]))
    assert (rec.get("record") or rec)["status"] == "failed" and not r["checks"]["no_requirement_failed"]["pass"]
    good = json.load(open(tmp_path / "work" / "plastic.json"))
    assert [q["pass"] for q in good] == [True, False]


if __name__ == "__main__":  # the numbers of docs/benchmarks/solid_plastic.md
    import time

    def show(name, ref, fn, *args):
        for a in args:
            t = time.time()
            v = fn(a)
            print(f"{name} | {a} | {ref} | {v:.5g} | {100 * (v / ref - 1):+.2f} % | {time.time() - t:.1f} s", flush=True)
    for H, T in ((0.0, PL3A), (62500.0, PL3B)):
        for n in (1, 2):
            print("PL3", H, n, np.abs(pl3(n, H) - np.array(T)).max())
    show("DEN", (2 + math.pi) / math.sqrt(3), den, 3, 6, 10)
    show("DEN plain", (2 + math.pi) / math.sqrt(3), lambda n: den(n, "full"), 3, 6, 10)
    show("DEN mean", (2 + math.pi) / math.sqrt(3), lambda n: den(n, "mean"), 3, 6)
    show("tube limit", 192.09, lambda h: tube(100, 200, 20, h, 210e3, 240).trace()["last"].lam, 60, 30, 15)

    def fr(h):
        M = tube(100, 200, 20, h, 210e3, 240)
        return front(M, M.trace(cap=191, marks=(190.0,))["states"][190.0], 100, 20)
    show("tube front", 186.67, fr, 60, 30, 15)

    def fy(h):
        M = tube(4, 10, 1, h, 1000, 10)
        return front(M, M.trace(cap=9.4, marks=(9.29,))["states"][9.29], 4, 1)
    show("Yaw front", 6.86, fy, 3, 1.2, 0.8)
    show("sphere front", 7.047, sphere, 3, 1.5, 1)
    show("plate", 0.2609, plate, 3, 1.5, 0.8)
    show("plate mean", 0.2609, lambda h: plate(h, "mean"), 3, 0.8)
    for n in (1, 2, 3):
        print("beam", n, beam(n))
    for h in (60, 30, 15):
        print("AISC case 2", h, aisc_case2(h).round(4).tolist())
    for h in (3, 1.2, 0.8):
        print("residual", h, residual(tube(4, 10, 1, h, 1000, 10), 9.29, 4, 10, 10, 1)[:3])
