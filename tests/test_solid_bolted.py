"""solid_bolted_fe.py: bolted joints with preload. Published joints first (numbers read at the source, see docs/benchmarks/solid_bolted.md), then what must be refused or rejected.
Simulation only, nothing built."""
import json
import math
import os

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


def test_member_stiffness_against_wileman():
    """two steel plates, l/d 2: Wileman's fit k = 0.78952 E d exp(0.62914 d / l) (SAND2008-0371 eq. 19). Ours is softer: the fit has a rigid washer, we press evenly"""
    d, L, R = 16.0, 16.0, 56.0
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
    assert (b["F_min_n"], b["F_max_n"]) == pytest.approx((hand["F_V_min_n"], hand["F_V_max_n"]))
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
    job.write_text(json.dumps(plates()))
    assert main(["cad", "solid_bolted", str(job), "--out", str(folder / "out")]) in (0, None)
    with open(os.path.join(folder, "out", "solid_bolted.json")) as f:
        res = json.load(f)
    assert res["pass"] and all(r["pass"] for r in res["rows"])
    assert all(set(r) >= {"text", "plain", "pass", "value", "limit", "op", "unit", "method", "assumes"} for r in res["rows"])
    b = res["result"]["fine"]["bolts"]["b1"]
    assert b["F_min_n"] == pytest.approx(2 * 25000 / 2.6) and b["F_max_n"] == pytest.approx(40000)
    assert 0 < b["clamp_left"] < 1 and b["bolt_force_service_n"] == pytest.approx(4e4, rel=0.02)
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
    for t in ("loosened by the spec: 0.01 instead of 0.5", "pressure limit was loosened by the spec: 2999", "scatter of 1 is the spec's claim", "Friction 0.9 is the spec's claim", "embedding below the 11 um"):
        assert t in text, t


def test_too_loose_and_too_tight_in_one_run():
    """a scatter so wide that the loose bolt opens and the tight one is overstressed: both ends are judged"""
    res, bad, _ = judged(lambda s: (s["bolts"][0].pop("preload_n"), s["bolts"][0].update(preload_range_n=[2300, 60000])))
    assert not res["pass"] and "0 % of the smallest preload is left" in bad and "on its stress area" in bad


def test_not_converged_never_passes(monkeypatch):
    monkeypatch.setattr(SC, "MAX_ITER", 1)
    res, bad, _ = judged(lambda s: None)
    assert not res["pass"] and "NOT CONVERGED" in bad
