"""design-from-the-goal: flattening is exact on developable shapes, seams close, FE matches the beam formula."""
import json
import numpy as np
from phlasma.design import flatten as fl, seamfit as sf, structure as st, targets, runlog


def _grid(f, nu=20, nv=20):
    u, v = np.meshgrid(np.linspace(0, 1, nu), np.linspace(0, 1, nv), indexing="ij")
    return f(u, v).reshape(-1, 3), targets._grid_faces(nu, nv)


def test_cylinder_flattens_without_stretch_sphere_cannot():
    V, F = _grid(lambda u, v: np.stack([100 * np.cos(1.5 * u), 100 * np.sin(1.5 * u), 200 * v], -1))
    assert fl.distortion(V, F, fl.arap(V, F, fl.lscm(V, F)))["strain_p95"] < 1e-6
    V, F = _grid(lambda u, v: np.stack([100 * np.sin(.2 + u) * np.cos(2 * v), 100 * np.sin(.2 + u) * np.sin(2 * v), 100 * np.cos(.2 + u)], -1))
    assert fl.distortion(V, F, fl.lscm(V, F))["strain_p95"] > 0.02  # a doubly curved patch has to stretch somewhere


def test_gradient_closes_seams():
    panels, seams = targets.torso_tube(cuts=(np.pi / 2, 3 * np.pi / 2))
    for p in panels:
        p["uv"] = fl.arap(p["V"], p["F"], fl.lscm(p["V"], p["F"]), iters=20)
    L = sf.Layout(panels, seams)
    before = L.seam_length_error(L.uv0).max()
    L.optimise(iters=300)
    assert L.seam_length_error(L.uv).max() < 0.3 * before


def test_more_panels_less_stretch():
    p95 = []
    for n in (2, 8):
        panels, seams = targets.torso_tube(cuts=tuple(2 * np.pi * np.arange(n) / n))
        for p in panels:
            p["uv"] = fl.arap(p["V"], p["F"], fl.lscm(p["V"], p["F"]), iters=20)
        p95.append(np.percentile(np.concatenate([fl.distortion(p["V"], p["F"], p["uv"])["strain"] for p in panels]), 95))
    assert p95[1] < 0.5 * p95[0]


def test_fe_matches_beam_formula():
    m = st.MATERIALS["6061-T6"]; G = m["E"] / (2 * (1 + m["nu"])); L, h, t = 180, 90, 6
    ana = 4 * L ** 3 / (m["E"] * t * h ** 3) + 1.2 * L / (G * t * h)
    r = st.topology(volfrac=1.0, iters=0, load=(1.0, 0.5, -1.0))
    assert abs(r["compliance_block"] / ana - 1) < 0.10


def test_topology_beats_plate_and_closed_box_beats_open():
    r = st.topology(nx=48, ny=24, size_mm=(96, 48), volfrac=0.4, load=(1.0, 0.5, -200.0), iters=40)
    assert r["stiffness_gain"] > 1.2
    tw = st.twist_open_vs_closed(3000, 70, 40, 30, 3)
    assert tw["closed_deg"] < 0.02 * tw["open_deg"]


def test_runlog_roundtrip(tmp_path):
    p = str(tmp_path / "r.jsonl")
    rid = runlog.record(p, "structure", {"a": {"b": 1}, "m": "6061"}, forward=None, passed=None)
    assert runlog.labelled(p) == []
    runlog.attach_forward(p, rid, {"sf": 2.4}, True)
    rows = runlog.labelled(p)
    assert len(rows) == 1 and rows[0]["inputs"] == {"a.b": 1, "m": "6061"} and rows[0]["pass"] is True
