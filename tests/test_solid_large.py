"""solid_fea beyond 0.1 x the part size: the solve on the bent shape against the elastica. Simulation only, nothing built.
Truth: inextensible cantilever with a tip load that keeps its direction, E I theta'' = -P cos(theta), theta(0) = 0, theta'(L) = 0 (Bisshopp and Drucker, Q. Appl. Math. 3 (1945) 272-276, solved
there with elliptic integrals); integrated here with scipy. Root moment = P x the height that the tip still stands out."""
import numpy as np
import pytest

bd = pytest.importorskip("build123d")
pytest.importorskip("netgen")
from phlasma.cad import solid_common as SC  # noqa: E402
from phlasma.cad import solid_fea as SF  # noqa: E402

LOW = (bd.Align.MIN,) * 3
L, B, T, E = 100.0, 10.0, 2.0, 2000.0
EI = E * B * T ** 3 / 12


def at(axis, v):
    return {"select": {"plane": axis, "at": v}}


def elastica(a):
    """(tip deflection, reach of the tip) / L for a = P L^2 / (E I)"""
    from scipy.integrate import solve_bvp
    s = np.linspace(0, 1, 50)
    r = solve_bvp(lambda s, y: [y[1], -a * np.cos(y[0]), np.sin(y[0]), np.cos(y[0])], lambda p, q: [p[0], q[1], p[2], p[3]], s, [a * s * (1 - s / 2), a * (1 - s), a * s ** 2 / 3, s], tol=1e-8)
    return r.y[2, -1], r.y[3, -1]


@pytest.fixture(scope="module")
def strip(tmp_path_factory):
    f = str(tmp_path_factory.mktemp("s") / "strip.step")
    bd.export_step(bd.Box(L, B, T, align=LOW), f)
    return f


@pytest.mark.parametrize("a", [0.3, 1.0, 3.0])
def test_tip_and_root_follow_the_elastica(strip, a):
    down, reach = elastica(a)
    P = a * EI / L ** 2
    r = SF.large_displacement(SC.mesh_curved(strip, 6), [at("x", 0)], [{**at("x", L), "force": [0, 0, -P]}], E, 0.0, 1.0, "ductile")
    assert r["reached"] == 1.0
    assert r["linear_mm"] == pytest.approx(a / 3 * L, rel=0.01)
    assert r["displacement_mm"] == pytest.approx(np.hypot(down, 1 - reach) * L, rel=0.01)
    assert r["raise"] == pytest.approx(reach, abs=0.03)  # the lever arm of the root shrinks


def test_a_load_that_gains_lever_arm_raises_the_stress(strip):
    """pressed end-on at 0.4 x its Euler load with a small side load: the moment grows by about tan(kL) / kL, which the straight shape does not show"""
    Pcr = np.pi ** 2 * EI / (4 * L ** 2)
    kL = np.pi / 2 * np.sqrt(0.4)
    side = 0.02 * Pcr
    r = SF.large_displacement(SC.mesh_curved(strip, 6), [at("x", 0)], [{**at("x", L), "force": [-0.4 * Pcr, 0, -side]}], E, 0.0, 1.0, "ductile")
    bend, press = 6 * side * L / (B * T ** 2), 0.4 * Pcr / (B * T)
    assert r["raise"] == pytest.approx((bend * np.tan(kL) / kL + press) / (bend + press), rel=0.04)


def test_soft_part_that_moves_far_is_judged_on_its_bent_shape(strip):
    """33 mm tip movement on 100 mm was refused as such. At 1.5 x the load the lever arm is shorter, so the small-displacement factor stands; a part that fails is not saved by it"""
    P = EI / L ** 2
    root = 6 * P * L / (B * T ** 2)
    job = {"geometry": strip, "maxh_mm": 6, "E_mpa": E, "nu": 0.3, "material_kind": "ductile", "fixes": [at("x", 0)], "loads": [{**at("x", L), "force": [0, 0, -P]}]}
    for margin, ok in ((2.0, True), (1.3, False)):
        r = SF.static_check({**job, "yield_mpa": margin * root}, "")
        q = dict(zip(r["result"]["row_names"], r["rows"]))
        assert r["pass"] == ok == q["large_displacement"]["pass"], [x["text"] for x in r["rows"] if not x["pass"]]
        assert q["factor_of_safety"]["value"] <= margin
        if ok:
            assert "no credit" in q["large_displacement"]["text"] and q["large_displacement"]["value"] == q["factor_of_safety"]["value"]
