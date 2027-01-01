"""Adversarial review of solid_plastic, solid_bolted_fe and the error band of solid_contact, 1 Jan 2027. Every test states the RIGHT answer and fails today (strict xfail): remove the
mark with the fix. Simulation only, nothing built."""
import math

import numpy as np
import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("skfem")
pytest.importorskip("netgen.occ")
from netgen.occ import Axes, Box, Cylinder, Pnt, Vec  # noqa: E402

from phlasma.cad import solid_bolted_fe as SB  # noqa: E402
from phlasma.cad import solid_contact as SC  # noqa: E402
from phlasma.cad import solid_plastic as SP  # noqa: E402

MIN3 = (bd.Align.MIN,) * 3


def at(axis, v):
    return {"plane": axis, "at": float(v)}


def box(*v):
    return Box(Pnt(*v[:3]), Pnt(*v[3:]))


def rod(r, z0, z1, x=0.0):
    return Cylinder(Axes(Pnt(x, 0, z0), Vec(0, 0, 1)), r, z1 - z0)


# ---------------------------------------------------------------- solid_plastic
@pytest.mark.xfail(strict=True, reason="finding 1: the buckling screen leaves out the growth of bending by the axial load")
@pytest.mark.parametrize("bar, pcr_over_p, side", [(1.0, 1.62, 250.0), (1.5, 2.35, 170.0)])
def test_1_strut_with_side_load_is_past_collapse(tmp_path, bar, pcr_over_p, side):
    """cantilever 20 x 10 x 300, axial P and side load H at the tip. Elastic beam-column: root moment = H tan(kL) / k, which at `bar` x the load is above the full plastic moment"""
    L, E, sy = 300.0, 205e3, 250.0
    EI = E * 20 * 10 ** 3 / 12
    P = math.pi ** 2 * EI / (4 * L ** 2) / pcr_over_p
    k = math.sqrt(bar * P / EI)
    assert bar * side * math.tan(k * L) / k > 1.3 * sy * 20 * 10 ** 2 / 4
    bd.export_step(bd.Box(20, 10, L, align=MIN3), str(tmp_path / "s.step"))
    r = SP.plastic_check({"geometry": "s.step", "maxh_mm": 15, "E_mpa": E, "nu": 0.3, "yield_mpa": sy, "min_collapse_factor": bar, "fixes": [{"select": at("z", 0)}],
                          "loads": [{"select": at("z", L), "force": [0, side, -P]}]}, str(tmp_path))
    assert not r["pass"]


@pytest.mark.xfail(strict=True, reason="finding 4: the mesh change of the plastic strain is never held to a limit")
def test_4_strain_at_a_sharp_corner_does_not_pass(tmp_path):
    """perfectly sharp inside corner: strain grows with every finer mesh (0.0049 at 0.8 mm, 0.0088 at 0.4 mm elements in the corner); at 8 mm the check says 0.0005 and passes a limit of 0.001"""
    bd.export_step(bd.Box(40, 10, 8, align=MIN3) + bd.Box(8, 10, 40, align=MIN3), str(tmp_path / "L.step"))
    r = SP.plastic_check({"geometry": "L.step", "maxh_mm": 8, "E_mpa": 205e3, "nu": 0.3, "yield_mpa": 250, "min_collapse_factor": 1.1, "max_plastic_strain": 0.001,
                          "fixes": [{"select": at("x", 0)}], "loads": [{"select": at("x", 40), "force": [0, 0, -800.0]}]}, str(tmp_path))
    a, b = (q["service"]["max_plastic_strain"] for q in r["result"]["runs"][-2:])
    assert b > 1.5 * a  # far from settled
    assert not r["pass"]


# ---------------------------------------------------------------- solid_contact
def test_2_punch_with_a_small_edge_radius():
    """steel block 10 wide with 0.2 mm edge radii pressed by 40 MPa on a wide steel base (half model, plane strain). Converged peak von Mises in the base 359 MPa (separate 2D code, linear
    triangles 0.00125 to 0.00016 mm at the edge: 310, 343, 354, 359), so the factor at yield 200 is 0.56"""
    r = 0.2
    pun = box(0, 0, 0, 5 - r, 1, 8) + box(0, 0, r, 5, 1, 8) + Cylinder(Axes(Pnt(5 - r, 0, r), Vec(0, 1, 0)), r, 1)
    hold = [{"select": at("x", 0), "dofs": "x"}, {"select": at("y", 0), "dofs": "y"}, {"select": at("y", 1), "dofs": "y"}]
    m = {"maxh_mm": 3, "E_mpa": 2e5, "nu": 0.3}
    res = SC.contact_check({"min_factor_of_safety": 1, "bodies": {"punch": {"geometry": pun, **m, "yield_mpa": 5000, "fixes": hold, "loads": [{"select": at("z", 8), "pressure": 40}]},
                                                                  "base": {"geometry": box(0, 0, -10, 12, 1, 0), **m, "yield_mpa": 200, "fixes": hold + [{"select": at("z", -10)}]}},
                            "contacts": [{"name": "c", "a": "punch", "select_a": lambda x, y, z: z < 0.35 * r, "b": "base", "select_b": at("z", 0)}]})
    assert not res["pass"]
    text = next(q["text"] for q in res["rows"] if "factor of safety" in q["text"])
    assert all(w in text for w in ("edge of 'punch' at (4.8,", "radius 0.2 mm as drawn", "elements of 0.00", "along this edge"))


# ---------------------------------------------------------------- solid_bolted_fe
def joint(top, load, maxh=12.0, preload=20000.0, **kw):
    """M12 8.8 through a 60 x 60 x 16 steel plate and `top`, which has a 16 mm thick pad round the bolt"""
    m = {"E_mpa": 205e3, "nu": 0.3, "yield_mpa": 355, "maxh_mm": maxh}
    b = {"name": "b", "size": "M12", "class": "8.8", "head": {"body": "top", "at": [0, 0, 16]}, "nut": {"body": "bot", "at": [0, 0, -16]}, "preload_n": preload}
    b.update(kw.pop("bolt", {}))
    s = {"name": "j", "bodies": {"top": {"geometry": top - rod(6.75, -1, 17), **m, "loads": load}, "bot": {"geometry": box(-30, -30, -16, 30, 30, 0) - rod(6.75, -17, 1), **m,
                                                                                                          "fixes": [{"select": at("x", v)} for v in (30, -30)]}},
         "contacts": [{"name": "joint", "a": "top", "select_a": at("z", 0), "b": "bot", "select_b": at("z", 0), "friction": 0.15}], "bolts": [{k: v for k, v in b.items() if v is not None}]}
    s["bodies"]["top"].update(kw.pop("part", {}))
    return {**s, **kw}


PAD = (-30, -30, 0, 30, 30, 16)


@pytest.mark.xfail(strict=True, reason="finding 3: bolted_fe judges part stress without solid_contact's error band, and excuses a 22 % mesh change")
def test_3_thin_ligaments_past_yield():
    """an arm with two r 9.6 holes in 20 mm width (0.4 mm ligaments), 400 N: converged peak 159 MPa (0.6 / 0.4 / 0.28 mm elements: 158.7, 158.4, 159.3), yield 125: factor 0.79"""
    arm = box(29, -10, 0, 85, 10, 6) - rod(9.6, -1, 7, 47.2) - rod(9.6, -1, 7, 66.8)
    res = SB.bolted_fe_check(joint(box(*PAD) + arm, [{"select": at("x", 85), "force": [400, 0, 0]}], 9, 10000, part={"yield_mpa": 125}, bearing_limit_mpa={"top": 250.0}))
    assert not res["pass"]


@pytest.mark.xfail(strict=True, reason="finding 5: tightening with friction creeps and hits MAX_ITER when a part is long")
def test_5_joint_with_an_arm_is_solved():
    """20 N on a 20 x 3 arm 100 mm long: 2.6 Nm against a 19 kN clamp, 67 MPa in the arm. Sound, but 'NOT CONVERGED: the joint slides or opens without limit'"""
    s = joint(box(*PAD) + box(29, -10, 0, 130, 10, 3), [{"select": at("x", 130), "force": [0, 0, 20]}])
    con, own, bolts, _, _ = SB._normalise(s)
    assert SB.solve(con, own, bolts, ".")[1]["converged"]


@pytest.mark.xfail(strict=True, reason="finding 6: scatter 1.6 is applied as max / min = 2.08")
def test_6_tightening_factor_is_max_over_min():
    """VDI 2230 alpha_A = F_max / F_min. 85 Nm on M12 8.8 (35.4 kN, about 75 % of proof) gives 27.2 to 43.6 kN, which passes when typed as preload_range_n"""
    s = joint(box(*PAD), [{"select": at("x", v), "force": [0, 0, 2000]} for v in (30, -30)], bolt={"preload_n": None, "torque_nm": 85, "tightening_scatter": 1.6})
    b = SB.Bolt(s["bolts"][0], 0, s["bodies"])
    assert b.Fmin == pytest.approx(27244, rel=1e-3) and np.isclose(b.Fmax / b.Fmin, 1.6)


@pytest.mark.xfail(strict=True, reason="finding 7: a load typed in kN leaves no trace in the rows")
def test_7_a_load_that_does_nothing_is_named():
    """2 N instead of 2 kN on an M12 joint passes, and no row says that the load is next to nothing (solid_plastic has a warning, outside its rows)"""
    res = SB.bolted_fe_check(joint(box(*PAD), [{"select": at("x", 30), "force": [0, 0, 2.0]}], bolt_mesh_mm=7))
    text = " ".join(r["text"] for r in res["rows"])
    assert not res["pass"] or "forces are in N" in text
