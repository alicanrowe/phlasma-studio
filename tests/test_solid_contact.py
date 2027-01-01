"""Judge for phlasma.cad.solid_contact (simulation only, nothing built). Deterministic, CPU only. Report: docs/benchmarks/solid_contact.md.

Published numbers, all read on 1 Jan 2027:
* NAFEMS R0094 (Konter 2006) benchmark 1, cylinder roller: geometry, load and NAFEMS-sourced reference values in Code_Aster V6.03.154
  (SSNP154) pages 2-7, 10, https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.03.154.pdf ; Hertz 3585 MPa and a = 6.21 mm in COMSOL "Cylinder Roller
  Contact" page 4; Code_Aster's own small-strain results (VALE_CALC) in gitlab.com/codeaster/src astest/ssnp154b.comm and ssnp154d.comm.
* NAFEMS R0094 benchmark 2, punch with rounded edge: Code_Aster V6.01.122 (SSNA122) pages 2-7, https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.01.122.pdf
* Two hemispheres: Code_Aster V6.04.104 (SSNV104) pages 2-5, https://ericca.uqtr.ca/fr13.6/man_v/v6/v6.04.104.pdf
* Hertz closed forms (sphere): https://en.wikipedia.org/wiki/Contact_mechanics, "Contact between a sphere and a half-space"."""
import json

import numpy as np
import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("netgen")
pytest.importorskip("skfem")

from phlasma.cad import solid_contact as SC  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

TH = np.radians(6.0)  # axisymmetric cases: a 6 degree sector, one element thick, symmetry (dofs "n") on both cut faces


# ---------------------------------------------------------------- one-layer meshes from a 2D Netgen mesh
def _tri2d(geo, maxh):
    m = geo.GenerateMesh(maxh=maxh, grading=0.25)
    p = np.asarray(m.Coordinates(), float)[:, :2]
    t = np.asarray(m.Elements2D().NumPy()["nodes"], np.int64)[:, :3] - 1
    u, inv = np.unique(t, return_inverse=True)
    return p[u], np.sort(inv.reshape(-1, 3), axis=1)


def _prisms(t, up):
    a, b, d = t.T
    T = np.vstack([np.c_[a, b, d, up[d]], np.c_[a, b, up[b], up[d]], np.c_[a, up[a], up[b], up[d]]])
    return T[[len(set(r)) == 4 for r in T.tolist()]]


def slab(geo, maxh, thick):
    p, t = _tri2d(geo, maxh)
    n = len(p)
    return {"points": np.vstack([np.c_[p, np.zeros(n)], np.c_[p, np.full(n, thick)]]), "tets": _prisms(t, np.arange(n) + n)}


def sector(geo, maxh):
    p, t = _tri2d(geo, maxh)
    n, ax = len(p), p[:, 0] < 1e-9
    up = np.where(ax, np.arange(n), n + np.cumsum(~ax) - 1)
    c, s, q = np.cos(TH / 2), np.sin(TH / 2), p[~ax]
    return {"points": np.vstack([np.c_[p[:, 0] * c, p[:, 1], -p[:, 0] * s], np.c_[q[:, 0] * c, q[:, 1], q[:, 0] * s]]), "tets": _prisms(t, up)}


SECTOR_FIX = [{"select": {"plane": {"point": [0, 0, 0], "normal": [np.sin(TH / 2), 0, sg * np.cos(TH / 2)]}, "tol": 1e-7}, "dofs": "n"} for sg in (1, -1)]


def outline(parts):
    """closed 2D outline: [(start point, arc centre or None, maxh)], exact circles as rational quadratics."""
    from netgen.geom2d import SplineGeometry
    g = SplineGeometry()
    V = [g.AppendPoint(*p[0]) for p in parts]
    for i, (p, c, h) in enumerate(parts):
        j = (i + 1) % len(parts)
        if c is None:
            g.Append(["line", V[i], V[j]], maxh=h)
        else:
            a, b, c = np.array(p), np.array(parts[j][0]), np.array(c)
            m = (a + b) / 2 - c
            k = g.AppendPoint(*(c + m * ((a - c) @ (a - c)) / (m @ m)))
            g.Append(["spline3", V[i], k, V[j]], maxh=h)
    return g


def vertex(body, pt):
    return int(np.linalg.norm(body.mesh.p.T - np.asarray(pt, float), axis=1).argmin())


def good(r):
    assert r["kkt"]["converged"] and r["kkt"]["max"] < 1e-9, r["kkt"]


# ---------------------------------------------------------------- blocks
def block(x, y, z0, z1):
    from netgen.occ import Box, Pnt
    return Box(Pnt(0, 0, z0), Pnt(x, y, z1))


def two_blocks(loads, fixes=(), friction=0.0, h=(5.0, 3.3), **contact):
    base = [{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xyz"]
    return {"name": "blocks", "bodies": {
        "top": {"geometry": block(10, 10, 10, 18), "maxh_mm": h[0], "E_mpa": 2e5, "nu": 0.3, "fixes": list(fixes), "loads": loads},
        "bottom": {"geometry": block(10, 10, 0, 10), "maxh_mm": h[1], "E_mpa": 7e4, "nu": 0.3, "fixes": base}},
        "contacts": [{"a": "top", "select_a": {"plane": "z", "at": 10.0}, "b": "bottom", "select_b": {"plane": "z", "at": 10.0}, "friction": friction, **contact}]}


@pytest.mark.parametrize("slave", ["a", "b"])
def test_contact_patch(slave):
    """100 MPa crosses a non-matching interface exactly; the top block is held by contact alone (6 rigid modes, no spring left)."""
    cm, r = SC.solve_spec(two_blocks([{"select": {"plane": "z", "at": 18.0}, "pressure": 100.0}], slave=slave))
    good(r)
    p = cm.pairs[0]
    assert p.S.name == {"a": "top", "b": "bottom"}[slave] and r["bodies"]["top"]["rigid_modes_held_by_contact"] == 6
    assert np.abs(p.nodal_p / 100 - 1).max() < 1e-9
    for b in cm.bodies.values():
        S = b.nodal_stress()
        S[2, 2] += 100
        assert np.abs(S).max() < 1e-7
    assert r["contacts"][0]["closed_fraction"] == pytest.approx(1.0)


def test_initial_gap_closed_form():
    """push the top face down 0.02 mm with a 0.005 mm clearance: p = (d - g) / (L1/E1 + L2/E2); with a 0.03 mm clearance nothing touches."""
    push = {"select": {"plane": "z", "at": 18.0}, "dofs": "z", "value_mm": -0.02}
    sides = [{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xy"]
    cm, r = SC.solve_spec(two_blocks([], [push] + sides, clearance_mm=0.005))
    good(r)
    assert np.abs(cm.pairs[0].nodal_p / (0.015 / (8 / 2e5 + 10 / 7e4)) - 1).max() < 1e-9
    _, r = SC.solve_spec(two_blocks([], [push] + sides, clearance_mm=0.03))
    assert r["kkt"]["converged"] and r["contacts"][0]["closed_fraction"] == 0 and r["contacts"][0]["peak_pressure_mpa"] == 0


def test_friction_holds_then_slides():
    """Coulomb's law: a block under 10 kN with mu 0.1 stays put under 980 N sideways and cannot be held against 1020 N."""
    def run(side):
        ld = [{"select": {"plane": "z", "at": 18.0}, "pressure": 100.0}, {"select": {"plane": "z", "at": 10.0}, "force": [side, 0, 0]}]
        return SC.solve_spec(two_blocks(ld, friction=0.1, h=(6.0, 5.0)))[1]
    r = run(980.0)
    good(r)
    assert r["contacts"][0]["force_on_slave_n"] == pytest.approx([980.0, 0, -1e4], abs=1e-3) or r["contacts"][0]["force_on_slave_n"] == pytest.approx(
        [-980.0, 0, 1e4], abs=1e-3)
    assert not run(1020.0)["kkt"]["max"] < 1e-3


# ---------------------------------------------------------------- Hertz and the two hemispheres
def ball(R, sgn, h0, zone, H):
    pt = lambda a: (R * np.sin(a), sgn * (R - R * np.cos(a)))  # noqa: E731
    al, c = zone / R, (0.0, sgn * R)
    parts = [(pt(0), c, h0), (pt(al), c, H / 2), (pt((al + np.pi / 2) / 2), c, H), (pt(np.pi / 2), None, H), (c, None, H), ((0.0, sgn * zone), None, h0)]
    if sgn < 0:  # keep the outline counter-clockwise
        q = [parts[0]] + parts[:0:-1]
        parts = [(q[i][0], parts[-1 - i][1], parts[-1 - i][2]) for i in range(len(q))]
    return sector(outline(parts), H)


def on_ball(R, sgn, zone):
    return lambda x, y, z: (np.abs(np.sqrt(x * x + z * z + (y - sgn * R) ** 2) - R) < 1e-5) & (np.hypot(x, z) < 2.2 * zone)


def test_hertz_ball_on_rigid_plane():
    R, F, E, Es = 20.0, 2000.0, 2e5, 2e5 / 0.91
    a = (3 * F * R / (4 * Es)) ** (1 / 3)
    p0 = 3 * F / (2 * np.pi * a ** 2)
    err = []
    for h in (0.25, 0.12):
        spec = {"bodies": {"ball": {"mesh": ball(R, 1, h * a, 1.5 * a, 3.0), "E_mpa": E, "nu": 0.3, "fixes": SECTOR_FIX,
                                    "loads": [{"select": {"plane": "y", "at": R}, "force": [0, -F * TH / (2 * np.pi), 0]}]}},
                "contacts": [{"a": "ball", "select_a": on_ball(R, 1, 1.5 * a), "surface_a": {"sphere": {"center": [0, R, 0], "radius": R}},
                              "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 1, 0]}}}]}
        _, r = SC.solve_spec(spec)
        good(r)
        c = r["contacts"][0]
        err.append((abs(c["peak_pressure_mpa"] / p0 - 1), abs((2 * c["closed_area_mm2"] / TH) ** 0.5 / a - 1)))
    assert err[1][0] < 0.01 and err[1][1] < 0.02 and err[1][0] < err[0][0], err
    v = r["bodies"]["ball"]  # the peak von Mises is below the surface, about half a contact radius down
    assert 0.4 < v["max_von_mises_at"][1] / a < 0.6 and 0.60 < v["max_von_mises_mpa"] / p0 < 0.64


def test_hertz_3d_ball_on_elastic_block():
    """full 3D tets from Netgen with local refinement, quarter model, both bodies elastic."""
    from netgen.occ import Box, Pnt, Sphere
    R, F, E, Es = 20.0, 2000.0, 2e5, 2e5 / 0.91 / 2
    a = (3 * F * R / (4 * Es)) ** (1 / 3)
    p0 = 3 * F / (2 * np.pi * a ** 2)
    sym = [{"select": {"plane": "x", "at": 0.0}, "dofs": "x"}, {"select": {"plane": "y", "at": 0.0}, "dofs": "y"}]
    near = lambda h: [{"near": [0, 0, 0], "radius": 1.3 * a, "maxh_mm": h * a}]  # noqa: E731
    err = []
    for h in (0.4, 0.25):
        spec = {"bodies": {
            "ball": {"geometry": Sphere(Pnt(0, 0, R), R) * Box(Pnt(0, 0, 0), Pnt(60, 60, R)), "maxh_mm": 5, "refine_at": near(h), "E_mpa": E, "nu": 0.3,
                     "fixes": sym, "loads": [{"select": {"plane": "z", "at": R}, "force": [0, 0, -F / 4]}]},
            "block": {"geometry": block(R, R, -R, 0), "maxh_mm": 5, "refine_at": near(1.15 * h), "E_mpa": E, "nu": 0.3,
                      "fixes": sym + [{"select": {"plane": "z", "at": -R}}]}},
            "contacts": [{"a": "ball", "b": "block", "select_b": {"plane": "z", "at": 0.0}, "surface_a": {"sphere": {"center": [0, 0, R], "radius": R}},
                          "select_a": lambda x, y, z: (np.abs(np.sqrt(x * x + y * y + (z - R) ** 2) - R) < 1e-5) & (np.hypot(x, y) < 6 * a)}]}
        _, r = SC.solve_spec(spec)
        good(r)
        err.append(abs(r["contacts"][0]["peak_pressure_mpa"] / p0 - 1))
    assert err[1] < 0.04 and err[1] < err[0], err


def test_ssnv104_two_hemispheres():
    """Code_Aster SSNV104: closed form -2798.3 MPa (its own 3D finite elements: -3176.3, accepted there at 14 %). The formula takes the 4 mm approach
    between far points of two half-spaces; here it is imposed 50 mm away and a/R = 0.2, so an accurate solution lies above it."""
    R, got = 50.0, []
    for h in (2.0, 1.0):
        b = lambda sg, f: {"mesh": ball(R, sg, h * f, 13.0, 8.0), "E_mpa": 2e4, "nu": 0.3,  # noqa: E731
                           "fixes": SECTOR_FIX + [{"select": {"plane": "y", "at": sg * R}, "dofs": "y", "value_mm": -2.0 * sg}]}
        s = lambda sg: {"sphere": {"center": [0, sg * R, 0], "radius": R}}  # noqa: E731
        cm, r = SC.solve_spec({"bodies": {"up": b(1, 1.0), "down": b(-1, 1.15)}, "contacts": [
            {"a": "up", "b": "down", "select_a": on_ball(R, 1, 13), "select_b": on_ball(R, -1, 13), "surface_a": s(1), "surface_b": s(-1), "search_mm": 39}]})
        good(r)
        B = cm.bodies["up"]
        got.append(float(B.nodal_stress()[1, 1, vertex(B, [0, 0, 0])]))
    assert abs(got[1] / got[0] - 1) < 0.01
    assert -3176.3 < got[1] < -2798.3 and abs(got[1] / -2798.3 - 1) < 0.08, got


# ---------------------------------------------------------------- NAFEMS R0094 benchmarks
def roller(h0, mu, t=2.0, H=12.0):
    """benchmark 1, half model, plane strain: cylinder d 100 (210 GPa) on a 200 x 200 block (70 GPa), 35 kN per mm."""
    R, c = 50.0, (0.0, 250.0)
    pt = lambda a: (R * np.sin(a), 250 - R * np.cos(a))  # noqa: E731
    cyl = outline([(pt(0), c, h0), (pt(0.18), c, H), (pt(np.pi / 2), c, H), (pt(np.pi - 0.1), c, 2.0), (pt(np.pi), None, H)])
    blk = outline([((0, 0), None, 2 * H), ((100, 0), None, 2 * H), ((100, 200), None, 2 * H), ((9, 200), None, h0), ((0, 200), None, 2 * H)])
    fix = [{"select": {"plane": "z", "at": v}, "dofs": "z"} for v in (0.0, t)] + [{"select": {"plane": "x", "at": 0.0}, "dofs": "x"}]
    arc = lambda x, y, z: np.abs(np.hypot(x, y - 250) - R) < 1e-6  # noqa: E731
    cm, r = SC.solve_spec({"load_steps": 4, "bodies": {
        "block": {"mesh": slab(blk, 2 * H, t), "E_mpa": 7e4, "nu": 0.3, "fixes": fix + [{"select": {"plane": "y", "at": 0.0}}]},
        "cylinder": {"mesh": slab(cyl, H, t), "E_mpa": 2.1e5, "nu": 0.3, "fixes": fix,
                     "loads": [{"select": lambda x, y, z: arc(x, y, z) & (y > 299.74), "force": [0, -17500.0 * t, 0]}]}},
        "contacts": [{"a": "cylinder", "select_a": lambda x, y, z: arc(x, y, z) & (y < 215), "b": "block", "select_b": {"plane": "y", "at": 200.0},
                      "slave": "b", "friction": mu, "surface_a": {"cylinder": {"point": [0, 250, 0], "axis": [0, 0, 1], "radius": R}}}]})
    good(r)
    B, p = cm.bodies["block"], cm.pairs[0]
    return float(B.u[3 * vertex(B, [0, 200, 0]) + 1]), float(p.nodal_p[p.S.mesh.p[0, p.nodes] < 1e-9].mean()), float(p.w[p.act].sum() / t)


# NAFEMS reference (Code_Aster models B, D: quadratic elements), then Code_Aster's own small-strain result: (DY at B mm, pressure at B MPa)
ROLLER = {0.0: ((-1.3080192, 3513.374), (-1.2742342, 3589.545)), 0.1: ((-1.3026356, 3542.688), (-1.2703110, 3643.562))}


@pytest.mark.parametrize("mu", [0.0, 0.1])
def test_nafems_cylinder_roller(mu):
    (ref_u, ref_p), (own_u, own_p) = ROLLER[mu]
    runs = [roller(h, mu) for h in (1.0, 0.25)]
    for u, p, _ in runs:
        assert abs(u / ref_u - 1) < 0.03 and abs(p / ref_p - 1) < 0.045  # Code_Aster accepts 2.6 % and 2.9 % against the same references
    u, p, a = runs[1]
    assert abs(u / own_u - 1) < 0.001 and abs(p / own_p - 1) < 0.002
    if mu == 0:
        assert abs(p / 3585 - 1) < 0.002 and abs(a / 6.21 - 1) < 0.02
        assert abs(runs[1][1] - runs[0][1]) / 3585 < 0.01


def punch(h0, H=10.0):
    """benchmark 2: punch r 50 (210 GPa), 10 mm edge radius, on a foundation r 100 x 200 (70 GPa), 100 MPa on top."""
    al, c = 0.15, (40.0, 10.0)
    pun = outline([((0, 0), None, max(4 * h0, 2)), ((40, 0), c, h0), ((40 + 10 * np.sin(al), 10 - 10 * np.cos(al)), c, 3), ((50, 10), None, H),
                   ((50, 100), None, H), ((0, 100), None, H)])
    fou = outline([((0, -200), None, 2 * H), ((100, -200), None, 2 * H), ((100, 0), None, H), ((42.5, 0), None, h0), ((38, 0), None, max(4 * h0, 2)),
                   ((0, 0), None, 2 * H)])
    cm, r = SC.solve_spec({"bodies": {
        "punch": {"mesh": sector(pun, H), "E_mpa": 2.1e5, "nu": 0.3, "fixes": SECTOR_FIX,
                  "loads": [{"select": {"plane": "y", "at": 100.0}, "force": [0, -100 * 1250 * TH, 0]}]},
        "base": {"mesh": sector(fou, 2 * H), "E_mpa": 7e4, "nu": 0.3, "fixes": SECTOR_FIX + [{"select": {"plane": "y", "at": -200.0}}]}},
        "contacts": [{"a": "punch", "select_a": lambda x, y, z: y < 2, "b": "base", "select_b": {"plane": "y", "at": 0.0}, "slave": "a"}]})
    good(r)
    B = cm.bodies["base"]
    k = vertex(B, [0, 0, 0])
    return float(B.u[3 * k + 1]), float(B.nodal_stress()[1, 1, k])


def test_nafems_punch():
    (u1, s1), (u2, s2) = punch(1.0), punch(0.25)
    ref_u, ref_s = -0.1329412, -94.1221  # SSNA122 model B, no friction
    assert abs(u2 / ref_u - 1) < 0.012 and abs(u2 / ref_u - 1) < abs(u1 / ref_u - 1)
    # the axis stress settles 7 % below the reference, which was made on 3.5-4 mm elements; see the report
    assert abs(s2 / ref_s - 1) < 0.08 and abs(s2 / s1 - 1) < 0.03


# ---------------------------------------------------------------- the check: accept, reject, fail loudly
def ball_on_block(tmp_path, **over):
    """rigid 40 mm ball pressed on a steel block with 2 kN (quarter model): Hertz p0 = 3602 MPa, peak von Mises about 0.62 p0."""
    path = tmp_path / "block.step"
    if not path.exists():
        bd.export_step(bd.Box(12, 12, 12, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MAX)), str(path))
    a = 0.515
    con = {"name": "ball", "a": "block", "select_a": {"plane": "z", "at": 0.0}, "rigid": {"sphere": {"center": [0, 0, 20.0], "radius": 20.0},
                                                                                         "move_mm": [0, 0, -0.0133]}, "max_pressure_mpa": 4000}
    con.update({k: over.pop(k) for k in list(over) if k in ("max_pressure_mpa", "must_stay_closed")})
    return {"name": "race", "bodies": {"block": {"geometry": "block.step", "maxh_mm": 4, "refine_at": [{"near": [0, 0, 0], "radius": 1.3 * a, "maxh_mm": 0.2 * a}],
                                                 "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 3000, "fixes": [
        {"select": {"plane": "x", "at": 0.0}, "dofs": "x"}, {"select": {"plane": "y", "at": 0.0}, "dofs": "y"}, {"select": {"plane": "z", "at": -12.0}}]}},
        "contacts": [con], "min_factor_of_safety": 1.1, "refine_factor": 1.3, **over}


@pytest.fixture(scope="module")
def ball_tmp(tmp_path_factory):
    return tmp_path_factory.mktemp("ball")


def test_check_accepts_and_writes(ball_tmp):
    job = ball_on_block(ball_tmp)
    job["_dir"] = str(ball_tmp)
    res = SC.solid_contact(job, str(ball_tmp / "out"), lambda *a, **k: None)
    s = json.load(open(res["outputs"]["summary"]))
    assert s["pass"] and all(c["pass"] for c in res["checks"].values()), [r["text"] for r in s["rows"]]
    assert s["result"]["label"] == "simulation only, nothing built"
    for r in s["rows"]:
        assert set(r) == {"text", "plain", "pass", "value", "limit", "op", "unit", "method", "assumes"}
    assert abs(res["metrics"]["peak_pressure_mpa"] / 3602 - 1) < 0.08


def test_check_rejects(ball_tmp):
    job = ball_on_block(ball_tmp, max_pressure_mpa=3000, min_factor_of_safety=1.6)
    job["bodies"]["block"]["refine_at"][0]["maxh_mm"] = 0.15  # coarser, for speed: the two strength rows fail by a wide margin
    res = SC.contact_check(job, str(ball_tmp))
    bad = [r["text"] for r in res["rows"] if not r["pass"]]
    assert not res["pass"] and "peak contact pressure" in bad[0] and "factor of safety" in bad[1], bad


def test_clamped_face_opens_under_eccentric_load():
    """a clamp load over the middle keeps the joint closed; the same load at the edge lifts the far side."""
    def check(x):
        s = two_blocks([{"select": {"box": [[x, 0, 18], [x + 2.5, 10, 18]]}, "force": [0, 0, -5000.0]}], must_stay_closed=0.95, h=(2.5, 3.0))
        s["bodies"]["top"]["geometry"] = pad(x)
        s["max_mesh_change"] = 0.1
        return SC.contact_check(s)

    def pad(x):  # an imprinted strip, so the load sits on whole facets
        from netgen.occ import Box, Glue, Pnt
        return Glue([block(10, 10, 10, 18), Box(Pnt(x, 0, 17), Pnt(x + 2.5, 10, 18))])
    ok, bad = check(3.75), check(7.5)
    assert ok["pass"], [r["text"] for r in ok["rows"]]
    row = next(r for r in bad["rows"] if r["unit"] == "fraction")
    assert not bad["pass"] and not row["pass"] and row["value"] < 0.9


def test_failure_paths(ball_tmp, monkeypatch):
    lift = two_blocks([{"select": {"plane": "z", "at": 18.0}, "force": [0, 0, 1000.0]}])
    res = SC.contact_check(lift)
    assert not res["pass"] and not res["rows"][0]["pass"] and "lifts off" in res["rows"][0]["text"]
    coarse = ball_on_block(ball_tmp)
    coarse["bodies"]["block"].pop("refine_at")
    res = SC.contact_check(coarse, str(ball_tmp))
    # the mesh is so coarse that BOTH runs miss the contact and agree on zero pressure: that must not read as a pass
    assert not res["pass"] and res["result"]["fine"]["contacts"][0]["closed_nodes"] == 0
    assert [r["pass"] for r in res["rows"][1:3]] == [False, False] and "nodes carry pressure" in res["rows"][1]["text"]
    coarse["bodies"]["block"]["refine_at"] = [{"near": [0, 0, 0], "radius": 0.67, "maxh_mm": 0.18}]
    res = SC.contact_check(coarse, str(ball_tmp))
    assert not res["pass"] and not res["rows"][-1]["pass"]  # unsettled mesh
    monkeypatch.setattr(SC, "MAX_ITER", 1)
    res = SC.contact_check(two_blocks([{"select": {"box": [[5, 0, 18], [10, 10, 18]]}, "force": [0, 0, -1000.0]}]))
    assert not res["pass"] and "NOT CONVERGED" in res["rows"][0]["text"]


def test_bad_input(ball_tmp):
    press = [{"select": {"plane": "z", "at": 18.0}, "pressure": 1.0}]
    side = press + [{"select": {"plane": "x", "at": 10.0}, "force": [5.0, 0, 0]}]

    def edit(f, **kw):
        s = two_blocks(press, **kw)
        f(s)
        return s
    cases = {"cannot resist": two_blocks(side), "is not a body": edit(lambda s: s["contacts"][0].update(a="nope")),
             "picked no boundary faces": edit(lambda s: s["contacts"][0].update(select_a={"plane": "z", "at": 3.0})),
             "at least one contact": edit(lambda s: s.update(contacts=[])), "needs bodies": {"contacts": [{}]},
             "no part of the two surfaces": two_blocks(press, clearance_mm=0.0, select_b={"plane": "z", "at": 0.0}),
             "needs a yield": edit(lambda s: s.update(min_factor_of_safety=2)), "off the stated surface": two_blocks(press, surface_a={
                 "sphere": {"center": [5, 5, 30], "radius": 20}}), "no such file": edit(lambda s: s["bodies"]["top"].update(geometry="missing.step")),
             "friction must be": two_blocks(press, friction=-0.1), "refine_factor": edit(lambda s: s.update(refine_factor=1.0))}
    for text, spec in cases.items():
        with pytest.raises(BadJob, match=text):
            SC.contact_check(spec, str(ball_tmp))
