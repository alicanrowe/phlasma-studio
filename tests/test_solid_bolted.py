"""solid_bolted_fe.py: bolted joints with preload. Published joints first (numbers read at the source, see docs/benchmarks/solid_bolted.md), then what must be refused or rejected.
Simulation only, nothing built."""
import json
import math
import os
import subprocess
import sys

import numpy as np
import pytest

pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("skfem")
pytest.importorskip("netgen.occ")
from netgen.occ import Axes, Axis, Box, Cylinder, Pnt, Vec, WorkPlane  # noqa: E402

from phlasma.cad import solid_bolted_fe as SB  # noqa: E402
from phlasma.cad import solid_contact as SC  # noqa: E402
from phlasma.cad.lifecycle import bolted_joint  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

STEEL = {"E_mpa": 205e3, "nu": 0.3, "yield_mpa": 355}


def at(axis, v):
    return {"plane": axis, "at": float(v)}


def cyl(r, z0, z1, x=0.0, y=0.0):
    return Cylinder(Axes(Pnt(x, y, z0), Vec(0, 0, 1)), r, z1 - z0)


def box(*v):
    return Box(Pnt(*v[:3]), Pnt(*v[3:]))


def one(spec, scale=1.0):
    con, own, bolts, _, _ = SB._normalise(spec)
    bm, r = SB.solve(con, own, bolts, ".", scale)
    assert r["converged"] and r["kkt_max"] < 1e-6
    return bm, r, r["bolts"][bolts[0].name]


# ---------------------------------------------------------------- published
def test_ansys_vm_pretension_cut():
    """Ansys Verification Manual VM-WB-MECH-028: half round bar d 50 x 1000, both ends held, preload 19.635 N, E 2e5, nu 0: adjustment 1e-4 mm, stress 0.02 MPa"""
    b = SB.BoltBody("bar", SC.mesh_body(cyl(25, 0, 1000) * box(-30, 0, -1, 30, 30, 1001), 20), 2e5, 0.0, 1.0)
    for z in (0, 1000):
        b.fix(at("z", z))

    class Axis_:
        a, pn, grip = np.array([0, 0, 1.0]), np.zeros(3), 1000.0
    b.cut(Axis_)
    SC.Body.prepare(b)
    b.Kw = b.K @ b.w
    s = 19.635 / float(b.w @ (b.K @ (b.w - b.kplus(b.Kw))))
    b.u, b.s = b.kplus(s * b.Kw), s
    assert s == pytest.approx(1e-4, rel=1e-3)
    assert np.allclose(b.nodal_stress()[2, 2], 0.02, rtol=2e-3)


def strathclyde(model):
    """Williams, Anley, Nash, Gray: a 6.35 mm bolt through two d 44 x 15 discs with a d 18 wall, 6 kN preload, 4.2 kN pull on the last 5 mm of the wall"""
    hole = (6.35 + 1.5) / 2
    m = {"E_mpa": 205e3, "nu": 0.3, "yield_mpa": 880, "maxh_mm": 6}
    wall = lambda s: (lambda x, y, z: (np.abs(np.hypot(x, y) - 9.5) < 1e-3) & (s * z > 25 - 1e-6))  # noqa: E731
    return {"bodies": {"top": {"geometry": cyl(22, 0, 30) - cyl(9, 15, 31) - cyl(hole, -1, 16) - cyl(9.5, 25, 31), **m, "loads": [{"select": wall(1), "force": [0, 0, 4200]}]},
                       "bot": {"geometry": cyl(22, -30, 0) - cyl(9, -31, -15) - cyl(hole, -16, 1) - cyl(9.5, -31, -25), **m, "loads": [{"select": wall(-1), "force": [0, 0, -4200]}],
                               "fixes": [{"select": lambda x, y, z: np.sqrt((x - 22) ** 2 + y ** 2 + (z + 30) ** 2) < 5, "on": "points"}]}},
            "contacts": [{"name": "joint", "a": "top", "select_a": at("z", 0), "b": "bot", "select_b": at("z", 0), "friction": 0.42}], "bolt_mesh_mm": 3.2,
            "bolts": [{"name": "b", "d_mm": 6.35, "pitch_mm": 0.907, "bearing_d_mm": 11.2, "proof_mpa": 590, "yield_mpa": 590, "head_type": "socket", "shank_mm": 30, "E_mpa": 201e3, "embedding_um": 0,
                       "head": {"body": "top", "at": [0, 0, 15]}, "nut": {"body": "bot", "at": [0, 0, -15]}, "preload_range_n": [6000, 6000], "model": model, **({"head_friction": 0.42} if model == "solid" else {})}]}


def test_strathclyde_joint():
    b = one(strathclyde("solid"))[2]
    total = 1 / (1 / b["k_bolt_n_per_mm"] + 1 / b["k_members_n_per_mm"])
    assert total == pytest.approx(1 / (1 / 0.18e6 + 1 / 0.90e6), rel=0.07)          # their table 4, preload stage
    assert b["k_bolt_n_per_mm"] == pytest.approx(0.18e6, rel=0.02)
    assert b["load_factor"] == pytest.approx(0.0163, rel=0.02)                       # my own axisymmetric model, separate code (see the report)
    assert b["bolt_force_service_n"] / 6000 == pytest.approx(1.0113, abs=0.003)      # their "advanced" model, figure 6; their simple model reads 1.0205, their test 1.0275


def revolved(pts, ang=24.0):
    wp = WorkPlane(Axes(Pnt(0, 0, 0), n=Vec(0, -1, 0), h=Vec(1, 0, 0)))
    wp.MoveTo(*pts[0])
    for q in pts[1:]:
        wp.LineTo(*q)
    wp.Close()
    ax = Axis(Pnt(0, 0, 0), Vec(0, 0, 1))
    return wp.Face().Revolve(ax, ang).Rotate(ax, -ang / 2)


def cern_flange():
    """J. Apeland, CERN-THESIS-2018-006, appendix C: blind flange under 22 MPa (after VDI 2230 example B5), one M16 12.9 of fifteen in a 24 degree sector"""
    cap = revolved([(0, 15), (39, 15), (65, 0), (95, 0), (95, 30), (60, 30), (46, 38), (0, 38)]) - cyl(8.75, -1, 31, 80)
    body = revolved([(65, -130), (80, -130), (80, -66), (95, -40), (95, 0), (66, 0), (65, -1)]) - cyl(13.55 / 2, -35, 1, 80)
    a = math.radians(12)
    side = [{"select": {"plane": {"point": [0, 0, 0], "normal": [math.sin(a), -s * math.cos(a), 0]}}, "dofs": "n"} for s in (1, -1)]
    m = {"E_mpa": 205e3, "nu": 0.3, "yield_mpa": 325, "maxh_mm": 10}
    under = lambda x, y, z: (np.hypot(x, y) < 65.001) & (np.abs(z - np.where(np.hypot(x, y) < 39, 15, 15 * (65 - np.hypot(x, y)) / 26)) < 0.35)  # noqa: E731
    bore = lambda x, y, z: np.abs(np.hypot(x, y) - 65) < 1e-3  # noqa: E731
    return {"bodies": {"cap": {"geometry": cap, **m, "fixes": side, "loads": [{"select": under, "pressure": 22.0}]},
                       "cyl": {"geometry": body, **m, "fixes": side + [{"select": at("z", -130), "dofs": "z"}], "loads": [{"select": bore, "pressure": 22.0}]}},
            "contacts": [{"name": "joint", "a": "cap", "select_a": at("z", 0), "b": "cyl", "select_b": at("z", 0), "friction": 0.2}], "bolt_mesh_mm": 6.0,
            "bolts": [{"name": "b", "size": "M16", "class": "12.9", "head_type": "socket", "bearing_d_mm": 22.0, "head": {"body": "cap", "at": [80, 0, 30]},
                       "thread": {"body": "cyl", "at": [80, 0, 0], "length_mm": 30}, "preload_range_n": [89e3, 142.5e3], "embedding_um": 0}]}


@pytest.mark.parametrize("scale,moment_tol", [(1.0, 0.15), (1 / 1.5, 0.05)])
def test_cern_flange(scale, moment_tol):
    b = one(cern_flange(), scale)[2]
    assert b["bolt_force_service_n"] == pytest.approx(143.7e3, rel=1e-3)
    assert b["load_factor"] == pytest.approx(0.062, rel=0.09)
    assert b["clamp_left_n_min"] == pytest.approx(70.8e3, rel=3e-3)
    assert b["bending_moment_nmm"] == pytest.approx(7500, rel=moment_tol)


@pytest.mark.parametrize("ld", [2, 4])   # 4: one node sits exactly between stick and slip and used to flip until MAX_ITER
def test_member_stiffness_against_wileman(ld):
    """two steel plates: Wileman's fit k = 0.78952 E d exp(0.62914 d / l) (SAND2008-0371 eq. 19). Ours is softer: the fit has a rigid washer, we press evenly"""
    d, L, R = 16.0, 8.0 * ld, 56.0
    m = {"E_mpa": 207e3, "nu": 0.3, "yield_mpa": 400, "maxh_mm": 12}
    s = {"bodies": {"top": {"geometry": cyl(R, 0, L) - cyl(d / 2, -1, L + 1), **m},
                    "bot": {"geometry": cyl(R, -L, 0) - cyl(d / 2, -L - 1, 1), **m, "fixes": [{"select": lambda x, y, z: np.hypot(x - R, z + L) + abs(y) < 6, "on": "points"}]}},
         "tightening_only": True, "contacts": [{"name": "joint", "a": "top", "select_a": at("z", 0), "b": "bot", "select_b": at("z", 0), "friction": 0.2}],
         "bolts": [{"name": "b", "d_mm": d, "pitch_mm": 2, "bearing_d_mm": 24, "class": "8.8", "head": {"body": "top", "at": [0, 0, L]}, "nut": {"body": "bot", "at": [0, 0, -L]},
                    "preload_range_n": [2e4, 2e4], "embedding_um": 0}]}
    k = one(s)[2]["k_members_n_per_mm"]
    ref = 0.78952 * 207e3 * d * math.exp(0.62914 * d / (2 * L))
    assert 0.80 * ref < k < ref


# ---------------------------------------------------------------- closed form and the hand check
def puck(where="head", P=8000.0, Q=0.0, mu=0.15):
    """M12 through two d 42 x 16 pucks, pulled at the heads (r < 11.5) or near the interface"""
    m = {"E_mpa": 207e3, "nu": 0.3, "yield_mpa": 355, "maxh_mm": 6}
    L = 16.0
    if where == "head":
        g = [cyl(19, 0, 15) + cyl(11.5, 15, 16) - cyl(6.75, -1, 17), cyl(19, -15, 0) + cyl(11.5, -16, -15) - cyl(6.75, -17, 1)]
        sel = lambda s: at("z", s * L)  # noqa: E731
    else:
        g = [cyl(21, 0, 4) + cyl(19, 4, 16) - cyl(6.75, -1, 17), cyl(21, -4, 0) + cyl(19, -16, -4) - cyl(6.75, -17, 1)]
        sel = lambda s: (lambda x, y, z: (np.abs(np.hypot(x, y) - 21) < 1e-3) & (s * z > -1e-6))  # noqa: E731
    return {"bodies": {"top": {"geometry": g[0], **m, "loads": [{"select": sel(1), "force": [Q, 0, P]}]},
                       "bot": {"geometry": g[1], **m, "loads": [{"select": sel(-1), "force": [-Q, 0, -P]}], "fixes": [{"select": lambda x, y, z: np.sqrt((x - 19) ** 2 + y ** 2 + (z + L) ** 2) < 7 if where != "head"
                                                                                                                  else np.sqrt((x - 19) ** 2 + y ** 2 + (z + 15) ** 2) < 7, "on": "points"}]}},
            "contacts": [{"name": "joint", "a": "top", "select_a": at("z", 0), "b": "bot", "select_b": at("z", 0), "friction": mu}],
            "bolts": [{"name": "b", "size": "M12", "class": "8.8", "bearing_d_mm": 18, "E_mpa": 207e3, "head": {"body": "top", "at": [0, 0, L]}, "nut": {"body": "bot", "at": [0, 0, -L]}, "torque_nm": 60, "embedding_um": 0}]}


def test_against_the_hand_formula():
    """lifecycle.bolted_joint assumes the pull acts right under the heads. There the FE load factor is two thirds of its value (longer bolt with head, nut; softer parts); near the interface it is almost nothing"""
    hand = bolted_joint({"name": "r", "d_mm": 12, "pitch_mm": 1.75, "grade_sp_mpa": 580, "grade_sy_mpa": 640, "grip_mm": 32, "washer_d_mm": 18, "torque_nm": 60, "axial_n": 8000})
    b = one(puck("head"))[2]
    assert b["F_min_n"] == pytest.approx(hand["F_V_min_n"]) and b["F_max_n"] == pytest.approx(1.6 * b["F_min_n"])
    assert hand["F_V_max_n"] == pytest.approx(1.3 * b["F_max_n"])   # the hand formula takes alpha_A x the NOMINAL preload as its maximum: max / min = 2.08, not the 1.6 of VDI 2230
    assert b["load_factor"] == pytest.approx(0.64 * hand["phi"], rel=0.05)
    assert 0.9 * hand["F_K_n"] < b["clamp_left_n_min"] < hand["F_K_n"]   # less clamp left than the hand formula: the unsafe side of the formula
    assert one(puck("low"))[2]["load_factor"] < 0.01


def test_friction_saturates_at_mu_n():
    """closed form: past the slip load the faces pass exactly mu N and the bolt takes the rest"""
    bm, r, b = one(puck("low", P=0.0, Q=6000.0))
    assert r["pairs"]["joint"]["friction_use"] == pytest.approx(6000 / (0.15 * b["clamp_left_n_min"]), rel=1e-3)
    assert r["pairs"]["joint"]["friction_use"] > 1 and b["slip_mm"] > 0.05
    lo = bm.run([b["F_min_n"]], [0.0], 4)[1]
    f = np.linalg.norm(lo["pairs"]["joint"]["force"].sum(axis=0)[:2])
    assert f == pytest.approx(0.15 * np.sum(bm.pairs[0].qw * lo["pairs"]["joint"]["p"]), rel=2e-3)
    assert np.hypot(*lo["bolts"]["b"][1:3]) == pytest.approx(6000 - f, rel=1e-3)


def test_bolt_group_against_the_elastic_method():
    """three bolts in a row 50 mm apart, load 201 mm from the middle one: Shigley 11th ed. solution 8-76 gives the outer bolt 2.343 F, and by the same formula 0.333 F and 1.677 F for the others.
    Without friction our worst bolt takes 7 % less, because tied bolts also resist by their own twist; with that twist added the moment balances"""
    t, m = 20.0, {**STEEL, "maxh_mm": 16}
    g = [box(-75, -40, 0, 201, 40, t), box(-110, -40, -t, 75, 40, 0)]
    for x in (-50, 0, 50):
        g = [q - cyl(5.25, -t - 1, t + 1, x) for q in g]
    bm, r, _ = one({"bodies": {"up": {"geometry": g[0], **m, "loads": [{"select": at("x", 201), "force": [0, 1000, 0]}]}, "dn": {"geometry": g[1], **m, "fixes": [{"select": at("x", -110)}]}},
                    "contacts": [{"name": "c", "a": "up", "select_a": at("z", 0), "b": "dn", "select_b": at("z", 0), "friction": 0.0}], "bolt_mesh_mm": 5,
                    "bolts": [{"name": n, "size": "M10", "class": "8.8", "head": {"body": "up", "at": [x, 0, t]}, "nut": {"body": "dn", "at": [x, 0, -t]}, "preload_n": 15000} for n, x in (("A", -50), ("B", 0), ("C", 50))]})
    f = {n: d["bolt_shear_n"] for n, d in r["bolts"].items()}
    assert f["C"] == pytest.approx(2343, rel=0.09) and f["C"] < 2343 and f["B"] == pytest.approx(333, rel=0.02) and f["A"] == pytest.approx(1677, rel=0.12)
    twist = sum(abs(bm.states[-1]["bolts"][n][3]) for n in "ABC")
    assert 50 * (f["A"] + f["C"]) + twist == pytest.approx(201e3, rel=0.01)


@pytest.mark.parametrize("d, pitch, Le, wall, tau, area, force, c1, c3", [(8, 1.25, 16, 20, (410, 504), 269.3, 100.05e3, 1.0, 0.906), (6, 1.0, 9, 10, (207, 600), 109.7, 21.48e3, 0.95, 1.0)])
def test_thread_stripping_against_vdi_2230(d, pitch, Le, wall, tau, area, force, c1, c3):
    """VDI 2230 R11 as worked through in CERN-THESIS-2018-006, appendices D-2 (M8 in titanium) and F (M6)"""
    s = plates(size=f"M{d}", nut=None, thread={"body": "bot", "at": [0, 0, 0], "length_mm": Le}, preload_n=3000)
    b = SB.Bolt(s["bolts"][0], 0, s["bodies"])
    assert b.pitch == pitch
    F, A, k1, k3 = SB.strip_force(b, *tau, wall)
    assert A == pytest.approx(area, rel=0.03) and F == pytest.approx(force, rel=0.03) and (k1, k3) == pytest.approx((c1, c3), abs=0.006)


def light(gap, preload, **kw):
    """an M4 through two 40 x 40 x 10 plates that start `gap` apart; the upper one is held by the bolt alone"""
    m = {**STEEL, "maxh_mm": 10}
    return {"bodies": {"up": {"geometry": box(-20, -20, gap, 20, 20, 10 + gap) - cyl(2.25, -1, 12), **m, "loads": [{"select": at("x", 20), "force": [0, 0, 20]}]},
                       "dn": {"geometry": box(-20, -20, -10, 20, 20, 0) - cyl(2.25, -11, 1), **m, "fixes": [{"select": at("x", v)} for v in (20, -20)]}},
            "contacts": [{"name": "c", "a": "up", "select_a": at("z", gap), "b": "dn", "select_b": at("z", 0), "friction": 0.15, "search_mm": 1.0}],
            "bolts": [{"name": "b", "size": "M4", "class": "8.8", "head": {"body": "up", "at": [0, 0, 10 + gap]}, "nut": {"body": "dn", "at": [0, 0, -10]}, "preload_n": preload, **kw}]}


def test_parts_that_start_apart_are_pulled_together():
    """the start-up spring (8200 N/mm here) would hold a 0.8 mm gap open against a 3 kN bolt; it is softened until the faces meet, and nothing of it is left in the answer"""
    a, b = one(light(0.0, 3000)), one(light(0.8, 3000))
    assert b[0].start_springs > 1
    for r in (a[1], b[1]):
        assert r["artificial_hold_rel"] < 1e-9
    assert b[2]["bolt_force_service_n"] == pytest.approx(a[2]["bolt_force_service_n"], rel=1e-4) and b[2]["clamp_left"] == pytest.approx(a[2]["clamp_left"], rel=0.05)


def test_only_a_real_slide_is_called_a_slide(monkeypatch):
    """a solid bolt in a clearance hole and 6 kN sideways against 2.9 kN of friction in the joint and 1.9 kN under the head: nothing stops the plate. Cut short by MAX_ITER, a sound joint is called unsettled, not sliding"""
    s = plates(model="solid", head_friction=0.1)
    s["bolt_mesh_mm"] = 7
    for b, z in (("top", 0), ("bot", -16)):
        s["bodies"][b]["geometry"] = plate(z)
    s["bodies"]["top"]["loads"] = [{"select": at("x", 30), "force": [6000, 0, 0]}]
    con, own, bolts, _, _ = SB._normalise(s)
    r = SB.solve(con, own, bolts, ".")[1]
    assert not r["converged"] and "slides or opens without limit" in r["why"]
    monkeypatch.setattr(SC, "MAX_ITER", 3)
    con, own, bolts, _, _ = SB._normalise(puck("low", P=2000.0))
    r = SB.solve(con, own, bolts, ".")[1]
    assert not r["converged"] and "still changing" in r["why"] and "slides" not in r["why"]


# ---------------------------------------------------------------- metal inside the bolt zones, pressed edges
def standoff(D, H, sy, **part):
    """M12 tapped through a steel post D x 48 held at its foot, a plate on top pushed sideways 68 mm above the foot"""
    m = {"E_mpa": 205e3, "nu": 0.3, "ductile": True, **part}
    return {"bodies": {"arm": {"geometry": box(-15, -15, 0, 15, 15, 20) - cyl(6.5, -1, 21), "maxh_mm": 8, **m, "yield_mpa": 640, "loads": [{"select": at("z", 20), "force": [0, H, 0]}]},
                       "stand": {"geometry": cyl(D / 2, -48, 0) - cyl(5.1, -49, 1), "maxh_mm": 5, **m, "yield_mpa": sy, "fixes": [{"select": at("z", -48)}]}},
            "contacts": [{"name": "joint", "a": "arm", "select_a": at("z", 0), "b": "stand", "select_b": at("z", 0), "friction": 0.2}],
            "bolts": [{"name": "b", "size": "M12", "class": "8.8", "head": {"body": "arm", "at": [0, 0, 20]}, "thread": {"body": "stand", "at": [0, 0, 0], "length_mm": 48}, "preload_n": 18000}]}


def row_of(res, text):
    return next(r for r in res["rows"] if text in r["text"])


@pytest.mark.parametrize("D", [17.8, 20, 24])
def test_tapped_standoff_section_stress(D):
    """bending at the foot 32 M D / (pi (D^4 - d^4)) with the thread cut out to d = 12: 263, 169 and 91 MPa for 1700 N. The smallest post lies in the thread's zone altogether"""
    b = one(standoff(D, 1700.0, 400))[1]["bodies"]["stand"]
    want = 32 * 1700 * 68 * D / (math.pi * (D ** 4 - 12 ** 4))
    assert b["section"]["mpa"] == pytest.approx(want, rel=0.05)
    assert (b["section_in_bolt_zone"] or {"mpa": 0})["mpa"] == (b["section"]["mpa"] if D < 18 else pytest.approx(0, abs=0.4 * want))
    assert b["von_mises_mpa"] > 0.9 * want   # the peak is looked for on the post's outside as well, not read from mesh node 0


def test_standoffs_pass_and_fail_by_name():
    bad = SB.bolted_fe_check(standoff(17.8, 1700.0, 150))
    for t in ("factor of safety against yield", "flat cuts"):
        r = row_of(bad, t)
        assert not r["pass"] and r["value"] < 0.75 and "'stand' 0." in r["text"] and "'arm' " in r["text"]
    good = SB.bolted_fe_check(standoff(17.8, 800.0, 355))
    assert good["pass"] and "Whole sections lie in metal round a bolt" in row_of(good, "flat cuts")["text"]


def test_one_swallowed_section_of_a_bar():
    """a 17 x 20 bar pulled by 12 kN across its tapped hole: every node of the section through the hole lies in the thread's zone. Net stress 88 MPa, peak about 2.1 x that (Peterson, d / w = 0.6),
    above a yield of 150; the nodes outside the zone show less than 130"""
    m = {"E_mpa": 205e3, "nu": 0.3, "ductile": True}
    res = SB.bolted_fe_check({
        "bodies": {"pad": {"geometry": box(-8.4, -8.4, 0, 8.4, 8.4, 12) - cyl(6.5, -1, 13), "maxh_mm": 6, **m, "yield_mpa": 355, "loads": [{"select": at("z", 12), "force": [0, 0, 150]}]},
                   "bar": {"geometry": box(-60, -8.5, -20, 60, 8.5, 0) - cyl(5.1, -21, 1), "maxh_mm": 7, **m, "yield_mpa": 150, "fixes": [{"select": at("x", -60)}], "loads": [{"select": at("x", 60), "force": [12000, 0, 0]}]}},
        "contacts": [{"name": "joint", "a": "pad", "select_a": at("z", 0), "b": "bar", "select_b": at("z", 0), "friction": 0.2}], "bolt_mesh_mm": 3,
        "bolts": [{"name": "b", "size": "M12", "class": "8.8", "bearing_d_mm": 16.5, "head": {"body": "pad", "at": [0, 0, 12]}, "thread": {"body": "bar", "at": [0, 0, 0], "length_mm": 20}, "preload_n": 9000}]})
    b = res["result"]["fine"]["bodies"]["bar"]
    assert b["von_mises_mpa"] < 130 and 150 < b["section_in_bolt_zone"]["mpa"] < 2.2 * 88.2 and abs(b["section"]["normal"][0]) > 0.9
    assert not row_of(res, "flat cuts")["pass"]


def test_pressed_edge_is_named_and_needs_a_ductile_part():
    s = standoff(24, 800.0, 355)
    del s["bodies"]["stand"]["ductile"]
    res = SB.bolted_fe_check(s)
    r = row_of(res, "LEFT OUT")
    assert r["pass"] and "within 1.2 mm" in r["text"] and 60 < r["value"] < 250
    assert [q["text"] for q in res["rows"] if not q["pass"]] == [row_of(res, "a dent at a pressed edge")["text"]] and "body 'stand' has to say" in row_of(res, "a dent at")["text"]
    with pytest.raises(BadJob, match="brittle part is not covered"):
        SB.bolted_fe_check(standoff(24, 800.0, 355, ductile=False))
    for k, v in (("edge_indentation", "accept"), ("edge_radius_mm", 0.2), ("may_stay_open", True)):
        s = standoff(24, 800.0, 355)
        s["contacts"][0][k] = v
        with pytest.raises(BadJob, match=f"{k} is not read by this check"):
            SB.bolted_fe_check(s)


def test_contact_away_from_the_bolts_is_judged():
    """a 10 x 10 prop under the free end of a bolted arm takes some 36 kN: 353 MPa on a yield of 235"""
    m = {"E_mpa": 205e3, "nu": 0.3, "ductile": True}
    res = SB.bolted_fe_check({
        "bodies": {"arm": {"geometry": box(-20, -15, 0, 90, 15, 12) - cyl(6.75, -1, 13), "maxh_mm": 9, **m, "yield_mpa": 355, "loads": [{"select": at("x", 90), "force": [0, 0, -30000]}]},
                   "base": {"geometry": box(-20, -20, -20, 30, 20, 0) - cyl(6.75, -21, 1), "maxh_mm": 12, **m, "yield_mpa": 355, "fixes": [{"select": at("z", -20)}]},
                   "prop": {"geometry": box(75, -5, -20, 85, 5, 0), "maxh_mm": 5, **m, "yield_mpa": 235, "fixes": [{"select": at("z", -20)}]}},
        "contacts": [{"name": n, "a": "arm", "select_a": at("z", 0), "b": n2, "select_b": at("z", 0), "friction": 0.15} for n, n2 in (("joint", "base"), ("prop", "prop"))],
        "bolts": [{"name": "b", "size": "M12", "class": "8.8", "head": {"body": "arm", "at": [0, 0, 12]}, "nut": {"body": "base", "at": [0, 0, -20]}, "preload_n": 25000}]})
    r = row_of(res, "no bolt crosses this contact")
    assert not r["pass"] and r["value"] > 300 and "'prop'" in row_of(res, "factor of safety against yield")["text"]


def test_edge_pressure_is_taken_over_the_same_strip_on_every_mesh():
    """two plates 40 x 10 lapped with two M8 (blind case bol_r02): a strip of three facets reached 13 mm in on the first mesh and 6 on the second, and the edge pressure moved by 82 %"""
    m = {**STEEL, "maxh_mm": 6}
    lap = lambda x, y, z: (abs(z) < 0.01) & (abs(x) < 30.1)  # noqa: E731
    top, bot = box(-30, -20, 0, 80, 20, 10), box(-80, -20, -10, 30, 20, 0)
    for x in (-15, 15):
        top, bot = top - cyl(4.5, -1, 11, x), bot - cyl(4.5, -11, 1, x)
    r = one({"bodies": {"top": {"geometry": top, **m, "loads": [{"select": at("x", 80), "force": [1000, 0, 0]}]}, "bot": {"geometry": bot, **m, "fixes": [{"select": at("x", -80)}]}},
             "contacts": [{"name": "joint", "a": "top", "select_a": lap, "b": "bot", "select_b": lap, "friction": 0.2}],
             "bolts": [{"name": n, "size": "M8", "class": "10.9", "head": {"body": "top", "at": [x, 0, 10]}, "nut": {"body": "bot", "at": [x, 0, -10]}, "preload_n": 12000} for n, x in (("A", -15), ("B", 15))]})[1]
    assert r["edges"] and all(0 < e["strip_mm"] <= 8 and e["mean_pressure_mpa"] < 80 for e in r["edges"].values())


def short_thread(yield_mpa, preload):
    """M6 in 3 mm of thread, hole 4 mm deep (blind case bol_w04)"""
    m = {"E_mpa": 205e3, "nu": 0.3, "yield_mpa": yield_mpa, "ductile": True, "maxh_mm": 5}
    return {"bodies": {"top": {"geometry": box(-15, -15, 0, 15, 15, 15) - cyl(3.3, -1, 16), **m, "loads": [{"select": at("x", 15), "force": [60, 0, 0]}]},
                       "bot": {"geometry": box(-15, -15, -20, 15, 15, 0) - cyl(2.5, -4, 1), **m, "fixes": [{"select": at("z", -20)}]}},
            "contacts": [{"name": "joint", "a": "top", "select_a": at("z", 0), "b": "bot", "select_b": at("z", 0), "friction": 0.15}],
            "bolts": [{"name": "b", "size": "M6", "class": "8.8", "head": {"body": "top", "at": [0, 0, 15]}, "thread": {"body": "bot", "at": [0, 0, 0], "length_mm": 3}, "preload_n": preload}]}


def test_stripping_is_judged_before_meshing(tmp_path, monkeypatch):
    """0.75 pi d L x 0.577 x 276 = 6.8 kN at most against F_max 11.1 kN"""
    monkeypatch.setattr(SB, "solve", lambda *a, **k: pytest.fail("meshed"))
    res = SB.bolted_fe_check(short_thread(276, 9000))
    assert not res["pass"] and len(res["rows"]) == 1 and "STRIPS" in res["rows"][0]["text"] and 5000 < res["rows"][0]["limit"] < 6800
    out = SB.solid_bolted(short_thread(276, 9000), str(tmp_path), lambda *a, **k: None)   # the verb writes its summary without a mesh as well
    assert not out["checks"]["row1"]["pass"] and os.path.exists(out["outputs"]["summary"])


def test_coarse_threaded_hole_is_meshed_finer_by_itself():
    """the first mesh shows 88 % of the 3 mm of thread; that is the mesh, not the hole"""
    con, own, bolts, _, _ = SB._normalise(short_thread(355, 3500))
    with pytest.raises(SB.CoarseHole):
        SB.solve(con, own, bolts, ".")
    res = SB.bolted_fe_check(short_thread(355, 3500))
    assert res["result"]["fine"]["converged"] and row_of(res, "it strips at")["pass"]


def test_open_joint_has_no_nan_in_its_text():
    res, bad, text = judged(lambda s: [q.update(force=[0, 0, 15000]) for q in s["bodies"]["top"]["loads"]])
    assert not res["pass"] and "nan" not in text and "0 % of the smallest preload is left" in bad


# ---------------------------------------------------------------- the check, through the CLI and the manifest
def plates(**bolt):
    """M12 8.8 through two 60 x 60 x 16 plates as plain JSON (STEP files are written by the fixture), 4 kN pulling the upper one off"""
    b = {"name": "b1", "size": "M12", "class": "8.8", "head": {"body": "top", "at": [0, 0, 16]}, "nut": {"body": "bot", "at": [0, 0, -16]}, "preload_n": 25000, **bolt}
    m = {**STEEL, "maxh_mm": 12}
    return {"name": "j", "bodies": {"top": {"geometry": "top.step", **m, "loads": [{"select": at("x", s * 30), "force": [0, 0, 2000]} for s in (1, -1)]},
                                    "bot": {"geometry": "bot.step", **m, "fixes": [{"select": at("x", s * 30)} for s in (1, -1)]}},
            "contacts": [{"name": "joint", "a": "top", "select_a": at("z", 0), "b": "bot", "select_b": at("z", 0), "friction": 0.15}], "bolts": [{k: v for k, v in b.items() if v is not None}]}


def plate(z, hole=13.5, x=0.0):
    g = box(-30, -30, z, 30, 30, z + 16)
    return g - cyl(hole / 2, z - 1, z + 17, x) if hole else g


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    d = tmp_path_factory.mktemp("bolted")
    plate(0).WriteStep(str(d / "top.step"))
    plate(-16).WriteStep(str(d / "bot.step"))
    return d


def test_good_joint_passes_through_the_cli(folder):
    from phlasma.core.cli import main
    job = folder / "job.json"
    job.write_text(json.dumps({**plates(), "bolt_mesh_mm": 6}))
    assert main(["cad", "solid_bolted", str(job), "--out", str(folder / "out")]) in (0, None)
    with open(os.path.join(folder, "out", "solid_bolted.json")) as f:
        res = json.load(f)
    assert res["pass"] and all(r["pass"] for r in res["rows"])
    assert all(set(r) >= {"text", "plain", "pass", "value", "limit", "op", "unit", "method", "assumes"} for r in res["rows"])
    b = res["result"]["fine"]["bolts"]["b1"]
    assert b["F_min_n"] == pytest.approx(2 * 25000 / 2.6) and b["F_max_n"] == pytest.approx(1.6 * 50000 / 2.6)
    assert 0 < b["clamp_left"] < 1 and b["bolt_force_service_n"] == pytest.approx(30769, rel=0.02)
    assert "simulation" in res["result"]["label"]


def test_overloaded_joint_is_rejected_in_a_manifest(folder):
    """6 kN sideways against 2.4 kN of friction, through `phlasma verify`'s stage bolted_fe"""
    from phlasma.cad import verify
    s = {**plates(), "bolt_mesh_mm": 7}
    s["bodies"]["top"]["loads"] = [{"select": at("x", 30), "force": [6000, 0, 0]}]
    res = verify._solid_check("bolted_fe", s, str(folder))
    bad = [r["text"] for r in res["rows"] if not r["pass"]]
    assert not res["pass"] and any("slip " in t for t in bad) and any("friction can hold 0.4" in t for t in bad)
    assert "bolted_fe" in verify.SOLID_STAGES and "bolted" in verify.KEYS


def test_whole_manifest(folder, tmp_path):
    """`phlasma verify` itself, in its own solver process: one good joint and one with a hole in the wrong place cannot both be verified"""
    from phlasma.cad.verify import verify
    good = {**plates(), "bolt_mesh_mm": 7}
    rec = verify({"name": "m", "revision": "A", "signer": "t", "_dir": str(folder), "stages": {"bolted_fe": [good]}}, str(tmp_path / "a"), lambda *a, **k: None)
    assert json.dumps(rec, default=str).count("verified") and os.path.exists(os.path.join(tmp_path, "a", "work", "bolted_fe.json"))
    with open(os.path.join(tmp_path, "a", "work", "bolted_fe.json")) as f:
        assert json.load(f)[0]["pass"]
    bad = plates(head={"body": "top", "at": [5, 0, 16]}, nut={"body": "bot", "at": [5, 0, -16]})
    with pytest.raises(BadJob, match="no hole for it"):
        verify({"name": "m", "revision": "A", "signer": "t", "_dir": str(folder), "stages": {"bolted_fe": [bad]}}, str(tmp_path / "b"), lambda *a, **k: None)


def test_no_netgen_in_the_process_of_a_check(tmp_path):
    """plates as JSON rings, a solid bolt: Netgen must stay in the mesher process"""
    code = """import sys
from phlasma.cad.solid_bolted_fe import bolted_fe_check
ring = lambda z: {"cylinder": {"base": [0, 0, z], "radius": 21, "height": 16, "hole_radius": 6.75}}
m = {"maxh_mm": 12, "E_mpa": 205e3, "nu": 0.3, "yield_mpa": 355}
at = lambda z: {"plane": "z", "at": z}
ok = []
for model in ("solid",):
    r = bolted_fe_check({"bolt_mesh_mm": 10, "bodies": {"top": {"geometry": ring(0), **m, "loads": [{"select": at(16), "force": [0, 0, 3000]}]}, "bot": {"geometry": ring(-16), **m, "fixes": [{"select": at(-16)}]}},
        "contacts": [{"name": "j", "a": "top", "select_a": at(0), "b": "bot", "select_b": at(0), "friction": 0.15}],
        "bolts": [{"name": "b", "size": "M12", "class": "8.8", "head": {"body": "top", "at": [0, 0, 16]}, "nut": {"body": "bot", "at": [0, 0, -16]}, "preload_n": 25000, "model": model}]})
    ok.append("NOT CONVERGED" not in r["rows"][0]["text"] and r["result"]["fine"]["bolts"]["b"]["bolt_force_service_n"] > 30000)
print(ok, [k for k in sys.modules if k.split(".")[0] in ("netgen", "pyngcore")])
"""
    env = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(os.path.dirname(SB.__file__)))}
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "[True] []"


def refused(match, s=None, top=None, bot=None, folder=".", **bolt):
    s = s or plates(**bolt)
    s.setdefault("bolt_mesh_mm", 7)
    s["bodies"]["top"]["geometry"] = top if top is not None else plate(0)
    s["bodies"]["bot"]["geometry"] = bot if bot is not None else plate(-16)
    with pytest.raises(BadJob, match=match):
        SB.bolted_fe_check(s)


@pytest.mark.parametrize("match,kw", [
    ("no hole for it in body 'top'", lambda: {"top": plate(0, hole=0)}),
    ("no hole for it in body 'bot'", lambda: {"bot": plate(-16, x=4)}),
    ("hole too tight", lambda: {"top": plate(0, hole=11.8)}),
    ("only .* of the head's bearing ring", lambda: {"top": plate(0) - box(7.5, -20, -1, 29, 20, 17)}),       # breaks out at an edge
    ("only .* of the head's bearing ring", lambda: {"top": plate(0) - box(-25, -6.75, -1, 0, 6.75, 17)}),   # a slot
    ("no room for the head", lambda: {"top": plate(0) + box(9, -29, 16, 29, 29, 30)}),
    ("no room for the nut", lambda: {"bot": plate(-16) + box(9, -29, -30, 29, 29, -16)}),
], ids=["no hole", "hole beside", "tight", "edge", "slot", "head room", "nut room"])
def test_bolt_with_no_metal_to_hold_it(match, kw):
    refused(match, **kw())


def threaded(block, length=14):
    s = plates(size="M8", nut=None, thread={"body": "bot", "at": [0, 0, 0], "length_mm": length}, preload_n=8000)
    s["bodies"]["bot"]["maxh_mm"] = 14
    return {"s": s, "top": plate(0, hole=9), "bot": block}


@pytest.mark.parametrize("match,kw", [
    ("no hole for its thread", lambda: threaded(plate(-16, hole=0))),
    ("no metal to hold the thread", lambda: threaded(plate(-16, hole=9.4))),
    ("breaks out", lambda: threaded(plate(-16, hole=6.8) - box(4.6, -20, -17, 29, 20, 1))),
    ("no hole for its thread|no metal to hold the thread", lambda: threaded(plate(-16, hole=0) - cyl(3.4, -8, 1))),
    ("only 3 mm of engaged thread", lambda: threaded(plate(-16, hole=6.8), length=3)),
], ids=["no hole", "too large", "break-out", "too shallow", "too short"])
def test_thread_with_no_metal_round_it(match, kw):
    refused(match, **kw())


def change(f):
    s = plates()
    f(s)
    return s


@pytest.mark.parametrize("match,s", [
    ("unknown keys", lambda: plates(preloadn=3)),
    ("finite number", lambda: plates(preload_n="25000")),
    ("finite number", lambda: plates(preload_n=float("nan"))),
    ("exactly one of preload_n", lambda: plates(torque_nm=60)),
    ("not a bolt material", lambda: plates(E_mpa=205)),
    ("beyond any bolt", lambda: plates(**{"class": None, "proof_mpa": 5800.0, "yield_mpa": 6400.0})),
    ("needs class", lambda: plates(**{"class": None})),
    ("longer than the grip", lambda: plates(shank_mm=500)),
    ("at most 2.2 d", lambda: plates(bearing_d_mm=40)),
    ("no service load", lambda: change(lambda s: s["bodies"]["top"].pop("loads"))),
    ("carry loads", lambda: change(lambda s: s.update(tightening_only=True))),
    ("must be true or false", lambda: change(lambda s: s.update(tightening_only="yes"))),
    ("nothing is fixed", lambda: change(lambda s: s["bodies"]["bot"].pop("fixes"))),
    ("same place", lambda: change(lambda s: s["bolts"].append({**s["bolts"][0], "name": "b2"}))),
    ("at least one contact", lambda: change(lambda s: s.update(contacts=[]))),
    ("needs bolts", lambda: change(lambda s: s.update(bolts=[]))),
    ("max_mesh_change", lambda: change(lambda s: s.update(max_mesh_change=5))),
    ("refine_factor", lambda: change(lambda s: s.update(refine_factor=1.0))),
    ("needs a yield strength", lambda: change(lambda s: s["bodies"]["top"].pop("yield_mpa"))),
    ("pressure_error_band is not read", lambda: change(lambda s: s.update(pressure_error_band=0.1))),
    ("not judged here", lambda: change(lambda s: s["contacts"][0].update(must_stay_closed=0.9))),
])
def test_bad_input(match, s):
    refused(match, s())


def judged(f):
    """the rows for a spec changed by f, on one coarse mesh pair"""
    s = change(f)
    s["bolt_mesh_mm"] = 7
    for b in s["bodies"].values():
        b["maxh_mm"] = 15
    s["bodies"]["top"]["geometry"], s["bodies"]["bot"]["geometry"] = plate(0), plate(-16)
    res = SB.bolted_fe_check(s)
    return res, " | ".join(r["text"] for r in res["rows"] if not r["pass"]), " | ".join(r["text"] for r in res["rows"])


def test_scrap_of_contact_counts_as_open_and_claims_are_named():
    """the contact is declared on part of the faces only; every softened limit and optimistic input shows in the rows"""
    def f(s):
        s["contacts"][0]["select_a"] = lambda x, y, z: (abs(z) < 1e-6) & (x > 5)
        s.update(min_closed_fraction=0.01, bearing_limit_mpa={"top": 2999.0, "bot": 2999.0})
        s["contacts"][0]["friction"] = 0.9
        s["bolts"][0].update(tightening_scatter=1.0, embedding_um=0)
    res, bad, text = judged(f)
    assert not res["pass"] and "of the clamped face" in text and "LIFT" in bad
    assert res["result"]["fine"]["bolts"]["b1"]["closed_fraction"] < 0.1
    for t in ("loosened by the spec: 0.01 instead of 0.6", "pressure limit was loosened by the spec: 2999", "scatter of 1 is the spec's claim", "Friction 0.9 is the spec's claim", "embedding below the 11 um"):
        assert t in text, t


def test_too_loose_and_too_tight_in_one_run():
    """a scatter so wide that the loose bolt opens and the tight one is overstressed: both ends are judged"""
    res, bad, _ = judged(lambda s: (s["bolts"][0].pop("preload_n"), s["bolts"][0].update(preload_range_n=[2300, 60000])))
    assert not res["pass"] and "0 % of the smallest preload is left" in bad and "on its stress area" in bad


def test_not_converged_never_passes(monkeypatch):
    monkeypatch.setattr(SC, "MAX_ITER", 1)
    res, bad, _ = judged(lambda s: None)
    assert not res["pass"] and "NOT CONVERGED" in bad
