"""request/grain.py and the solve of solid wood with its grain, against closed forms for a beam along the grain and across it."""
import importlib.util
import math

import numpy as np
import pytest

pytest.importorskip("build123d")
if importlib.util.find_spec("netgen") is None:
    pytest.skip("no netgen", allow_module_level=True)
pytest.importorskip("skfem")

from phlasma.cad import features as FT  # noqa: E402
from phlasma.request import fem, grain as GR, matdb  # noqa: E402

OAK = matdb.get("white_oak")
G = OAK["grain"]
LB = (160.0, 20.0, 10.0)          # length, width, height


@pytest.fixture(scope="module")
def beam():
    L, b, t = LB
    return fem.mesh_part(FT.build({"features": [{"id": "a", "type": "box", "min": [0, -b / 2, -t / 2], "size": [L, b, t], "mode": "add"}]})["solid"], 5)


def bend(mesh, axis, P=20.0):
    """a cantilever held stiffly at x = 0 -> (tip movement, stress six at mid length on the pulled face, the figure it is judged by there)"""
    L, b, t = LB
    f = fem.Fem(mesh)
    f.wood = (G, GR.AXES[axis])
    f.support(f.flat(np.array([-1.0, 0, 0]), 0.0), 1e6, ("root", 0))
    u = f.solve(OAK["E"], OAK["nu"], [f.wrench(f.flat(np.array([1.0, 0, 0]), L), (0, 0, -P))])[0]
    vm, _ = f.von_mises(u)
    tip = -float(u[: f.nv][f.p[:, 0] > L - 1e-6][:, 2].mean())
    top = (np.abs(f.p[:, 0] - L / 2) < 12) & (f.p[:, 2] > t / 2 - 1e-6) & (np.abs(f.p[:, 1]) < b / 2 - 1)
    arm = L - f.p[top, 0]
    return tip, float((f.sig[0, top] / arm).mean() * L / 2), float((vm[top] / arm).mean() * L / 2)


@pytest.mark.parametrize("axis, E, strength", [("x", G["EL"], G["tension"]), ("z", G["ET"], G["tension_across"]), ("y", G["ET"], G["tension_across"])])
def test_a_beam_along_the_grain_and_across_it_bends_as_timoshenko_says(beam, axis, E, strength):
    L, b, t = LB
    P, I = 20.0, b * t ** 3 / 12
    shear = {"x": G["GLT"], "z": G["GLT"], "y": G["ET"] / (2 * (1 + G["nuTT"]))}[axis]          # the shear modulus of the plane it bends in
    d = P * L ** 3 / (3 * E * I) + 1.2 * P * L / (shear * b * t)
    tip, along, worth = bend(beam, axis, P)
    hand = 6 * P * (L / 2) / (b * t * t)          # across the grain the held end, which cannot narrow as its Poisson's ratio of 0.62 asks, makes it up to 4 % stiffer than the theory of a slender beam
    assert tip == pytest.approx(d, rel=0.02 if axis == "x" else 0.04) and along == pytest.approx(hand, rel=0.03)
    assert worth / OAK["sy"] == pytest.approx(hand / strength, rel=0.04)          # the share of the wood's own strength that way that is used up


def test_across_the_grain_it_is_far_weaker_and_softer(beam):
    a, b = bend(beam, "x"), bend(beam, "z")
    assert b[0] > 10 * a[0] and b[2] > 15 * a[2]


@pytest.mark.parametrize("axis", ["x", "y", "z", (1, 2, -1)])
def test_stiffness_gives_back_the_moduli(axis):
    C = GR.stiffness(G, GR.AXES.get(axis, axis))
    assert np.allclose(C, C.transpose(1, 0, 2, 3)) and np.allclose(C, C.transpose(2, 3, 0, 1))
    S, T = np.linalg.inv(C.transpose(0, 1, 2, 3).reshape(9, 9) + 1e5 * _skew()), GR.turn(GR.AXES.get(axis, axis))
    for way, E in ((T[0], G["EL"]), (T[1], G["ET"]), (T[1] + T[2], G["ET"])):          # every way across is alike
        n = way / np.linalg.norm(way)
        e = (S @ np.outer(n, n).ravel()).reshape(3, 3)
        assert 1 / (n @ e @ n) == pytest.approx(E, rel=1e-6)


def _skew():
    """gives the three turns, which strain no stress, a stiffness so that the matrix can be inverted"""
    M = np.zeros((9, 9))
    for a, b in ((0, 1), (1, 2), (0, 2)):
        v = np.zeros((3, 3))
        v[a, b], v[b, a] = 1, -1
        M += np.outer(v.ravel(), v.ravel())
    return M


def test_isotropic_figures_give_the_plain_matrix(beam):
    f = fem.Fem(beam)
    K = f.stiffness(1000.0, 0.3)
    f.wood = ({**G, "EL": 1000.0, "ET": 1000.0, "GLT": 1000 / 2.6, "nuLT": 0.3, "nuTT": 0.3}, (0, 0, 1))
    assert abs(K - f.stiffness(1000.0, 0.3)).max() < 1e-9 * abs(K).max()


def test_a_pull_at_an_angle_is_near_hankinson():
    """FPL-GTR-282 eq. 5-2 with n from 1.5 to 2 for tension"""
    for deg in range(0, 91, 5):
        n = np.array([math.cos(math.radians(deg)), math.sin(math.radians(deg)), 0])
        m = np.outer(n, n)
        s = OAK["sy"] / GR.worth(np.array([[m[a, b]] for a, b in GR.SIX]), G, (1, 0, 0))[0]
        lo, hi = (GR.at_angle(G["tension"], G["tension_across"], (1, 0, 0), n, k) for k in (1.5, 2.0))
        assert 0.97 * lo <= s <= 1.03 * hi, (deg, lo, s, hi)


def test_figures_are_the_handbooks():
    """three rows of FPL-GTR-282 table 5-3a at 12 % moisture, kPa as printed"""
    for key, row in {"white_oak": (105000, 12300, 51300, 7400, 13800, 5500), "walnut": (101000, 11600, 52300, 7000, 9400, 4800), "cherry": (85000, 10300, 49000, 4800, 11700, 3900)}.items():
        g = matdb.get(key)["grain"]
        assert (g["tension"] * 1e3, g["EL"], g["crush"] * 1e3, g["crush_across"] * 1e3, g["shear"] * 1e3, g["tension_across"] * 1e3) == pytest.approx(row)
