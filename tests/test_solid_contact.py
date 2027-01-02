"""Judge for phlasma.cad.solid_contact (simulation only, nothing built). Deterministic, CPU only. Report: docs/benchmarks/solid_contact.md.

Published numbers, all read on 1 Jan 2027:
* NAFEMS R0094 (Konter 2006) benchmark 1, cylinder roller: geometry, load and NAFEMS-sourced reference values in Code_Aster V6.03.154
  (SSNP154) pages 2-7, 10, https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.03.154.pdf ; Hertz 3585 MPa and a = 6.21 mm in COMSOL "Cylinder Roller
  Contact" page 4; Code_Aster's own small-strain results (VALE_CALC) in gitlab.com/codeaster/src astest/ssnp154b.comm and ssnp154d.comm.
* NAFEMS R0094 benchmark 2, punch with rounded edge: Code_Aster V6.01.122 (SSNA122) pages 2-7, https://ericca.uqtr.ca/fr14.4/man_v/v6/v6.01.122.pdf
* Two hemispheres: Code_Aster V6.04.104 (SSNV104) pages 2-5, https://ericca.uqtr.ca/fr13.6/man_v/v6/v6.04.104.pdf
* Hertz closed forms: https://en.wikipedia.org/wiki/Contact_mechanics, "Contact between a sphere and a half-space" and "... two cylinders with
  parallel axes" (p0 = sqrt(E* F / (pi L R))).

The section "cases and bars of the 17 Dec 2026 version" keeps every case and every limit of the frictionless solver this module replaced, run
through its own job vocabulary (`parts`, `slave`/`master`, `refine`)."""
import json
import math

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
        "contacts": [{"a": "top", "select_a": {"plane": "z", "at": 10.0}, "b": "bottom", "select_b": {"plane": "z", "at": 10.0}, "friction": friction,
                      "max_pressure_mpa": 1e5, **contact}]}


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


# ---------------------------------------------------------------- cases and bars of the 17 Dec 2026 version, in its vocabulary
R1, FL, T1, H1 = 50.0, 35e3, 1.0, 0.25  # roller radius mm, line load N/mm, slab thickness mm, mesh size along the contact mm
PLANE = [{"select": {"plane": "z", "at": 0.0}, "dofs": "z"}, {"select": {"plane": "z", "at": T1}, "dofs": "z"}, {"select": {"plane": "x", "at": 0.0}, "dofs": "x"}]


def roller_part(**kw):
    return {"name": "roller", "geometry": {"slab": {"circle": [0, R1, R1], "clip": [[0, 0], [R1, R1]], "thickness": T1}}, "maxh_mm": 5.0, "E_mpa": 210e3,
            "nu": 0.3, "refine": [{"line": [[0, 0, 0], [12, 1.5, 0]], "h": H1}], "fixes": PLANE,
            "loads": [{"select": {"plane": "y", "at": R1}, "force": [0, -FL / 2 * T1, 0]}], **kw}


def block_part(**kw):
    return {"name": "block", "geometry": {"slab": {"rect": [[0, -100], [100, 0]], "thickness": T1}}, "maxh_mm": 10.0, "E_mpa": 70e3, "nu": 0.3,
            "refine": [{"line": [[0, 0, 0], [12, 0, 0]], "h": H1}], "fixes": PLANE + [{"select": {"plane": "y", "at": -100.0}, "dofs": "y"}], **kw}


ON_ROLLER = {"box": [[0, -1, -1], [20, 5, 2]]}


def line_profile(p):
    x = p.S.mesh.p[:, p.nodes]
    m = np.nonzero(x[2] < 1e-9)[0]
    m = m[np.argsort(x[0, m])]
    return x[0, m], p.nodal_p[m]


def hertz_fit(x, p):
    """p = p0 sqrt(1 - x^2 / a^2), least squares of p^2 against x^2: (p0, a)."""
    m = p > 0
    c = np.linalg.lstsq(np.c_[np.ones(m.sum()), x[m] ** 2], p[m] ** 2, rcond=None)[0]
    return math.sqrt(c[0]), math.sqrt(-c[0] / c[1])


def test_old_roller_bars():
    cm, r = SC.solve_spec({"parts": [roller_part(), block_part()], "contacts": [
        {"slave": {"part": "roller", "select": ON_ROLLER}, "master": {"part": "block", "select": {"plane": "y", "at": 0.0}}}]})
    Es = 1 / (0.91 / 210e3 + 0.91 / 70e3)
    b = math.sqrt(4 * FL * R1 / (math.pi * Es))
    p0 = 2 * FL / (math.pi * b)
    assert abs(b - 6.21) < 0.01 and abs(p0 - 3585) < 1  # the published targets
    xs, ps = line_profile(cm.pairs[0])
    assert abs(ps.max() / p0 - 1) < 0.01
    p0_fit, b_fit = hertz_fit(xs, ps)
    assert abs(p0_fit / p0 - 1) < 0.01 and abs(b_fit / b - 1) < 0.02
    last = np.nonzero(ps > 0)[0].max()
    assert xs[last] <= b <= xs[last + 1]
    c, k = r["contacts"][0], r["kkt"]
    assert c["max_penetration_mm"] < 0.02 * H1
    assert k["converged"] and k["global_force_error_rel"] < 1e-6 and k["body_force_moment_error_rel"] < 1e-6 and k["out_of_balance_rel"] < 1e-6
    assert r["bodies"]["roller"]["rigid_modes_held_by_contact"] == 1  # and no spring exists that could carry a part of the load
    assert abs(c["force_on_slave_n"][1] - FL / 2 * T1) < 1e-6 * FL and ps.min() >= 0


def old_blocks(upper_loads, upper_fixes=None):
    roll = [{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xy"]
    return [{"name": "lower", "geometry": {"box": [[0, 0, 0], [10, 10, 5]]}, "maxh_mm": 2.5, "E_mpa": 200e3, "nu": 0.3,
             "fixes": [{"select": {"plane": "z", "at": 0.0}, "dofs": "z"}] + roll},
            {"name": "upper", "geometry": {"box": [[0, 0, 5], [10, 10, 10]]}, "maxh_mm": 1.7, "E_mpa": 70e3, "nu": 0.33, "fixes": upper_fixes or roll,
             "loads": upper_loads}]


PRESS = [{"select": {"plane": "z", "at": 10.0}, "pressure": 10.0}]


def test_old_patch_bars_with_auto_pairs():
    cm, r = SC.solve_spec({"parts": old_blocks(PRESS), "contacts": "auto"})
    c, k = r["contacts"][0], r["kkt"]
    assert len(r["contacts"]) == 1 and c["slave_body"] == "upper" and c["master_body"] == "lower"  # the finer side is the slave
    assert np.abs(cm.pairs[0].nodal_p / 10 - 1).max() < 0.01 and abs(c["normal_force_n"] - 1000) < 1e-3
    assert c["max_penetration_mm"] < 1e-9 and k["global_force_error_rel"] < 1e-6 and k["body_force_moment_error_rel"] < 1e-6
    assert np.allclose(r["fix_reaction_n"], [0, 0, 1000], atol=1e-3)


def test_old_gap_opens_without_tension():
    def run(f):
        return SC.solve_spec({"parts": old_blocks([{"select": {"plane": "z", "at": 5.0}, "force": [0, 0, f]}], [{"select": {"plane": "z", "at": 10.0}}]),
                              "contacts": [{"slave": {"part": "upper", "select": {"plane": "z", "at": 5.0}},
                                            "master": {"part": "lower", "select": {"plane": "z", "at": 5.0}}}]})
    cm, r = run(500.0)
    p = cm.pairs[0]
    assert np.all(p.nodal_p == 0) and r["contacts"][0]["closed_nodes"] == 0 and p.nodal_g.min() > 0 and r["kkt"]["global_force_error_rel"] < 1e-6
    cm, r = run(-500.0)
    p = cm.pairs[0]
    assert p.nodal_p.min() >= 0 and p.nodal_p.max() > 0 and r["contacts"][0]["max_penetration_mm"] < 1e-6 and r["kkt"]["global_force_error_rel"] < 1e-6


def test_old_job_writes_outputs(tmp_path):
    parts = [{**p, "maxh_mm": 5} for p in old_blocks(PRESS)]
    res = SC.solid_contact({"parts": parts, "contacts": "auto"}, str(tmp_path), lambda *a, **k: None)
    assert [k for k, c in res["checks"].items() if not c["pass"]] == ["requirement_given"], res["checks"]  # solved, but never a silent pass
    assert "NOT judged" in json.dumps(res["checks"])  # no yield strength given
    assert abs(res["metrics"]["max_contact_pressure_mpa"] - 10) < 1e-5 and res["metrics"]["requirement_given"] is False
    assert {"equilibrium", "penetration", "no_tensile_contact"} <= set(res["checks"])  # the old version's check names
    assert set(res["checks"]["equilibrium"]) == {"pass", "rel_error"} and set(res["checks"]["penetration"]) == {"pass", "max_mm", "tol_mm"}
    f = np.load(res["outputs"]["contact_npz"])
    assert np.abs(f["pair0_pressure"] - 10).max() < 1e-6 and f["pair0_xyz"].shape == (len(f["pair0_pressure"]), 3) and len(f["pair0_point_gap"]) > 0
    for body in ("upper", "lower"):
        u = np.load(res["outputs"][f"{body}_results_npz"])
        assert u["displacement"].shape == u["points"].shape and np.abs(u["von_mises"] - 10).max() < 1e-6
        if f"{body}_results_vtu" in res["outputs"]:  # written when meshio is installed
            assert open(res["outputs"][f"{body}_results_vtu"], "rb").read(5) == b"<?xml" or open(res["outputs"][f"{body}_results_vtu"]).read(4) == "<VTK"


def test_mixed_vocabulary_is_refused():
    P, C = old_blocks(PRESS), [{"slave": {"part": "upper", "select": {"plane": "z", "at": 5.0}}, "master": {"part": "lower", "select": {"plane": "z", "at": 5.0}}}]
    cases = {"keep 'bodies'": {"parts": P, "bodies": {}, "contacts": C}, "refine_factor": {"parts": P, "contacts": C, "refine": 1.5},
             "refine_at": {"parts": [{**P[0], "refine": 1.0}, P[1]], "contacts": C}, "'select_a'": {"parts": P, "contacts": [{**C[0], "a": "upper"}]},
             "same name": {"parts": [P[0], P[0]], "contacts": C}, "keep 'max_penetration_mm'": {"parts": P, "contacts": C, "penetration_tol_mm": 1, "max_penetration_mm": 1},
             "list that contact by name": {"parts": P, "contacts": "auto", "auto_contact": {"must_stay_closed": 0.9}}, "found no facing": {
                 "parts": [P[0], {**P[1], "loads": [], "geometry": {"box": [[0, 0, 15], [10, 10, 20]]}}], "contacts": "auto"},
             "cannot be refined": {"parts": [{**P[0], "mesh": {"points": [], "tets": []}}, P[1]], "contacts": C}}
    for text, spec in cases.items():
        with pytest.raises(BadJob, match=text):
            SC.contact_check({"min_factor_of_safety": 1, **spec})


# ---------------------------------------------------------------- rigid cylinder, outside and bore
@pytest.mark.parametrize("bore", [False, True])
def test_rigid_cylinder_line_contact(bore):
    """a rigid r 50 cylinder on an elastic block, and an elastic r 50 roller in a rigid r 100 bore: Hertz p0 = sqrt(E* F / (pi R)), 1/R = 1/R1 - 1/R2.
    The block case runs at half the NAFEMS line load: the rigid cylinder pushes along its own normal, which Hertz ignores, and the peak then
    sits below Hertz by about 0.1 a/R at every mesh size (-1.1 % at 35 kN/mm, -0.4 % at 4.4; see the report)."""
    F = FL if bore else FL / 2
    if bore:
        bodies, E, R = {"roller": roller_part()}, 210e3, 100.0
        sel = lambda x, y, z: (np.abs(np.hypot(x, y - R1) - R1) < 1e-5) & (x < 20)  # noqa: E731  only the round face
        rigid = {"cylinder": {"point": [0, 100, 5], "axis": [0, 0, 2], "radius": 100}, "inside": True}
        extra = {"surface_a": {"cylinder": {"point": [0, R1, 0], "axis": [0, 0, 1], "radius": R1}}}
    else:
        push = {"fixes": PLANE, "loads": [{"select": {"plane": "y", "at": -100.0}, "force": [0, F / 2 * T1, 0]}]}  # held up against the cylinder
        bodies, sel, E, R, extra = {"block": block_part(**push)}, {"plane": "y", "at": 0.0}, 70e3, R1, {}
        rigid = {"cylinder": {"point": [0, R1, 0], "axis": [0, 0, 1], "radius": R1}}
    cm, r = SC.solve_spec({"bodies": bodies, "contacts": [{"a": list(bodies)[0], "select_a": sel, "rigid": rigid, **extra}]})
    good(r)
    p0 = math.sqrt(E / 0.91 * F / (math.pi * R))
    xs, ps = line_profile(cm.pairs[0])
    p0_fit, a_fit = hertz_fit(xs, ps)
    assert abs(ps.max() / p0 - 1) < 0.01 and abs(a_fit / (2 * F / (math.pi * p0)) - 1) < 0.02, (ps.max() / p0, p0_fit / p0, a_fit)
    assert abs(r["rigid_surface_force_n"][1]) == pytest.approx(F / 2 * T1, rel=1e-9)


# ---------------------------------------------------------------- the check: accept, reject, fail loudly
def ball_on_block(tmp_path, **over):
    """rigid 40 mm ball pressed on a steel block with 2 kN (quarter model): Hertz p0 = 3602 MPa, peak von Mises about 0.62 p0."""
    path = tmp_path / "block.step"
    if not path.exists():
        bd.export_step(bd.Box(12, 12, 12, align=(bd.Align.MIN, bd.Align.MIN, bd.Align.MAX)), str(path))
    a = 0.515
    con = {"name": "ball", "a": "block", "select_a": {"plane": "z", "at": 0.0}, "rigid": {"sphere": {"center": [0, 0, 20.0], "radius": 20.0},
                                                                                         "move_mm": [0, 0, -0.0133]}, "max_pressure_mpa": 4500}
    con.update({k: over.pop(k) for k in list(over) if k in ("max_pressure_mpa", "must_stay_closed")})
    return {"name": "race", "bodies": {"block": {"geometry": "block.step", "maxh_mm": 4, "refine_at": [{"near": [0, 0, 0], "radius": 1.05 * a, "maxh_mm": 0.24 * a}],
                                                 "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 3500, "fixes": [
        {"select": {"plane": "x", "at": 0.0}, "dofs": "x"}, {"select": {"plane": "y", "at": 0.0}, "dofs": "y"}, {"select": {"plane": "z", "at": -12.0}}]}},
        "contacts": [con], "min_factor_of_safety": 1.1, **over}


@pytest.fixture(scope="module")
def ball_tmp(tmp_path_factory):
    return tmp_path_factory.mktemp("ball")


@pytest.fixture(scope="module")
def solve_once():
    """the same bodies judged against other limits: solve_spec runs once per mesh, for speed."""
    kept, real = {}, SC.solve_spec

    def solve(spec, base=".", scale=1.0, hot=None, most=math.inf):
        key = (json.dumps(spec["bodies"], default=repr), scale, most, sum(float(np.sum(h[1])) for h in (hot or {}).values()))
        if key not in kept:
            kept[key] = real(spec, base, scale, hot, most), spec  # the spec keeps its shapes alive, whose addresses are in the key
        (cm, res), _ = kept[key]
        for p, c in zip(cm.pairs, spec["contacts"]):
            p.spec = {**p.spec, **c}  # where the limits are read
        return cm, res
    return solve


def test_check_accepts_and_writes(ball_tmp, solve_once, monkeypatch):
    monkeypatch.setattr(SC, "solve_spec", solve_once)
    job = ball_on_block(ball_tmp)
    job["_dir"] = str(ball_tmp)
    res = SC.solid_contact(job, str(ball_tmp / "out"), lambda *a, **k: None)
    s = json.load(open(res["outputs"]["summary"]))
    assert s["pass"] and all(c["pass"] for c in res["checks"].values()), [r["text"] for r in s["rows"]]
    assert s["result"]["label"] == "simulation only, nothing built"
    for r in s["rows"]:
        assert set(r) == {"text", "plain", "pass", "value", "limit", "op", "unit", "method", "assumes"}
    assert abs(res["metrics"]["peak_pressure_mpa"] / 3602 - 1) < 0.08


def test_check_rejects(ball_tmp, solve_once, monkeypatch):
    monkeypatch.setattr(SC, "solve_spec", solve_once)
    job = ball_on_block(ball_tmp, max_pressure_mpa=3000, min_factor_of_safety=1.6)
    res = SC.contact_check(job, str(ball_tmp))
    bad = [r["text"] for r in res["rows"] if not r["pass"]]
    assert not res["pass"] and "peak contact pressure" in bad[0] and "factor of safety" in bad[1], bad


def test_clamped_face_opens_under_eccentric_load():
    """a clamp load over the middle keeps the joint closed; the same load at the edge lifts the far side."""
    def check(x):
        s = two_blocks([{"select": {"box": [[x, 0, 18], [x + 2.5, 10, 18]]}, "force": [0, 0, -5000.0]}], must_stay_closed=0.95, h=(2.5, 4.0))
        s["bodies"]["top"].update(geometry=pad(x), bonded=True)
        s["max_mesh_change"] = 0.1
        return SC.contact_check(s)

    def pad(x):  # an imprinted strip, so the load sits on whole facets
        from netgen.occ import Box, Glue, Pnt
        return Glue([block(10, 10, 10, 18), Box(Pnt(x, 0, 17), Pnt(x + 2.5, 10, 18))])
    ok, bad = check(3.75), check(7.5)
    assert ok["pass"], [r["text"] for r in ok["rows"]]
    row = next(r for r in bad["rows"] if r["unit"] == "fraction")
    assert not bad["pass"] and not row["pass"] and row["value"] < 0.9


def test_default_overlap_limit_on_touching_faces():
    """faces that touch from the start: the gap hardly changes, so 5 % of it is nanometres; the pressure-based floor must take over."""
    from netgen.occ import Box, Glue, Pnt
    s = two_blocks([{"select": {"box": [[3.75, 0, 18], [6.25, 10, 18]]}, "force": [0, 0, -5000.0]}], h=(2.5, 3.0))
    s["bodies"]["top"].update(geometry=Glue([block(10, 10, 10, 18), Box(Pnt(3.75, 0, 17), Pnt(6.25, 10, 18))]), bonded=True)
    cm, r = SC.solve_spec(s)
    c = r["contacts"][0]
    change = np.abs(cm.pairs[0].qg - cm.pairs[0].q_gap).max()
    lim = SC._overlap_limit(cm.pairs[0], c["peak_pressure_mpa"])
    assert 0.05 * change < c["max_penetration_mm"] < 0.1 * lim and lim < 1e-3
    assert SC._overlap_limit(cm.pairs[0], 0.0) < 0.06 * change  # no pressure, no floor: a missed contact stays rejected (test_failure_paths)


def test_failure_paths(ball_tmp, monkeypatch):
    lift = two_blocks([{"select": {"plane": "z", "at": 18.0}, "force": [0, 0, 1000.0]}])
    res = SC.contact_check(lift)
    assert not res["pass"] and not res["rows"][0]["pass"] and "lifts off" in res["rows"][0]["text"]
    monkeypatch.setattr(SC, "LOCAL_MAX_DOFS", 1000)  # two meshes only, for speed
    coarse = ball_on_block(ball_tmp)
    coarse["bodies"]["block"].pop("refine_at")
    res = SC.contact_check(coarse, str(ball_tmp))
    # the mesh is so coarse that BOTH runs miss the contact and agree on zero pressure: that must not read as a pass
    assert not res["pass"] and res["result"]["fine"]["contacts"][0]["closed_nodes"] == 0
    assert [r["pass"] for r in res["rows"][1:3]] == [False, False] and "nodes carry pressure" in res["rows"][1]["text"]
    coarse["bodies"]["block"]["refine_at"] = [{"near": [0, 0, 0], "radius": 0.67, "maxh_mm": 0.18}]
    res = SC.contact_check(coarse, str(ball_tmp))
    row = rows_with(res, "refining the mesh")[0]
    assert not res["pass"] and not row["pass"] and "peak pressure" in row["text"].split(";")[0]  # a contact that is found, with a peak that has not settled
    monkeypatch.setattr(SC, "MAX_ITER", 0)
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
             "at least one contact": edit(lambda s: s.update(contacts=[])), "needs bodies": {"contacts": [{}], "min_factor_of_safety": 1},
             "no part of the two surfaces": two_blocks(press, clearance_mm=0.0, select_b={"plane": "z", "at": 0.0}),
             "needs a yield": edit(lambda s: s.update(min_factor_of_safety=2)), "off the stated surface": two_blocks(press, surface_a={
                 "sphere": {"center": [5, 5, 30], "radius": 20}}), "no such file": edit(lambda s: s["bodies"]["top"].update(geometry="missing.step")),
             "friction must be": two_blocks(press, friction=-0.1), "refine_factor": edit(lambda s: s.update(refine_factor=1.0))}
    for text, spec in cases.items():
        with pytest.raises(BadJob, match=text):
            SC.contact_check(spec, str(ball_tmp))


# ---------------------------------------------------------------- false passes found in review, 1 Jan 2027
def rows_with(res, text):
    got = [r for r in res["rows"] if text in r["text"]]
    assert got, [r["text"] for r in res["rows"]]
    return got


def test_misspelt_or_odd_keys_are_refused():
    """a dropped `min_factor_of_saftey` let a part at 0.43 through: no key may be ignored at any level."""
    import copy
    z = lambda v: {"plane": "z", "at": v}  # noqa: E731
    base = {"min_factor_of_safety": 1.0, "bodies": {"p": {"geometry": {"box": [[0, 0, 0], [1, 1, 1]]}, "maxh_mm": 1, "E_mpa": 1e5, "nu": 0.3, "yield_mpa": 1,
                                                          "refine_at": [{"near": [0, 0, 0], "radius": 1, "maxh_mm": 1}],
                                                          "fixes": [{"select": z(1.0)}], "loads": [{"select": z(1.0), "force": [0, 0, -1]}]}},
            "contacts": [{"a": "p", "select_a": z(0.0), "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}},
                          "surface_a": {"sphere": {"center": [0, 0, 0], "radius": 1}}}]}

    def at(s, path):
        for k in path:
            s = s[k]
        return s
    body, pair = ("bodies", "p"), ("contacts", 0)
    for path in ((), body, body + ("geometry",), body + ("refine_at", 0), body + ("fixes", 0), body + ("fixes", 0, "select"), body + ("loads", 0),
                 body + ("loads", 0, "select"), pair, pair + ("select_a",), pair + ("rigid",), pair + ("rigid", "plane"), pair + ("surface_a",),
                 pair + ("surface_a", "sphere")):
        s = copy.deepcopy(base)
        at(s, path)["min_factor_of_saftey"] = 2
        with pytest.raises(BadJob, match="min_factor_of_saftey"):
            SC.contact_check(s)
    for path, key, val in (((), "min_factor_of_safety", "2"), ((), "min_factor_of_safety", float("nan")), ((), "max_mesh_change", 9), (body, "bonded", "false"),
                           (pair, "may_stay_open", 1), (pair, "must_stay_closed", 80), (body + ("fixes", 0), "dofs", "zn"), (body + ("fixes", 0), "on", "nodes"),
                           (body + ("loads", 0), "pressure", 1), (body + ("loads", 0), "force", [0, 0, float("inf")]), (pair + ("select_a",), "box", [[0, 0, 0], [1, 1, 1]]),
                           (pair + ("rigid",), "sphere", {"center": [0, 0, 0], "radius": 1}), ((), "refine_factor", 1.0001)):
        s = copy.deepcopy(base)
        at(s, path)[key] = val
        with pytest.raises(BadJob):
            SC.contact_check(s)
    with pytest.raises(BadJob, match="min_factor_of_saftey"):
        SC.contact_check({**base, "contacts": "auto", "auto_contact": {"min_factor_of_saftey": 1}})
    del base["min_factor_of_safety"]
    with pytest.raises(BadJob, match="nothing to judge"):
        SC.contact_check(base)


def cube(x, y, z0, z1, x0=0.0, h=5.0, **kw):
    return {"geometry": {"box": [[x0, 0, z0], [x0 + x, y, z1]]}, "maxh_mm": h, "E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250, **kw}


Z = lambda v: {"plane": "z", "at": v}  # noqa: E731


def test_block_slid_off_its_support_is_refused():
    """moved 12 mm off a 10 mm support, every node still found its first partner and carried 20 MPa."""
    roll = [{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xyz"]
    s = {"min_factor_of_safety": 1.2, "max_mesh_change": 0.1, "bodies": {
        "top": cube(10, 10, 10, 18, fixes=[{"select": Z(18.0), "dofs": "xy", "value_mm": [12, 0, 0]}], loads=[{"select": Z(18.0), "pressure": 20}]),
        "bottom": cube(10, 10, 0, 10, fixes=roll)},
        "contacts": [{"a": "top", "select_a": Z(10.0), "b": "bottom", "select_b": Z(10.0), "must_stay_closed": 0.9, "max_pressure_mpa": 50}]}
    res = SC.contact_check(s)
    bad = [r for r in res["rows"] if not r["pass"]]
    assert "faces slide 12 mm" in bad[0]["text"] and bad[0]["limit"] == pytest.approx(0.5, rel=0.02)
    s["bodies"]["top"]["fixes"][0]["value_mm"] = [0.05, 0, 0]
    res = SC.contact_check(s)  # they ended together; now each has an edge that presses 0.05 mm inside the other's
    assert [("PERFECTLY SHARP" in r["text"]) for r in res["rows"] if not r["pass"]] == [True, True]
    s["contacts"][0].update(edge_radius_mm=0.5, max_pressure_mpa=200)
    res = SC.contact_check(s)
    assert res["pass"], [r["text"] for r in res["rows"]]
    edge = res["result"]["fine"]["contacts"][0]["edges"][0]
    assert edge["overhang"] == pytest.approx(0.05, rel=0.2) and 50 < rows_with(res, "peak contact pressure")[0]["value"] < 200


def test_tip_through_a_ledge_beyond_the_search_is_refused():
    """the seat is watched, the ledge 6 mm under the tip is not (search 5 mm): the tip went 2 mm into it unnoticed."""
    stop = block(30, 10, 0, 10) + block(100, 10, 0, 2)
    from netgen.occ import Box, Pnt
    stop = stop + Box(Pnt(70, 0, 0), Pnt(100, 10, 4))
    s = {"contacts": [{"a": "strip", "select_a": Z(10.0), "b": "stop", "select_b": {"box": [[0, 0, 3.9], [100, 10, 10.01]]}, "max_pressure_mpa": 1e5}], "bodies": {
        "strip": cube(100, 10, 10, 14, loads=[{"select": {"plane": "x", "at": 100.0}, "force": [0, 0, -900]}], fixes=[
            {"select": {"plane": "x", "at": 0.0}, "dofs": "xy"}, {"select": {"box": [[0, 0, 13.9], [31, 10, 14.1]]}, "dofs": "z", "value_mm": -0.02}]),
        "stop": {**cube(1, 1, 0, 1), "geometry": stop, "fixes": [{"select": Z(0.0)}]}}}
    res = SC.contact_check(s)
    r = rows_with(res, "goes")[0]
    assert not res["pass"] and not r["pass"] and "mm into" in r["text"] and r["value"] > 1
    assert not rows_with(res, "largest rotation")[0]["pass"]


def test_bodies_without_a_declared_contact():
    """a block pushed 0.05 mm sideways into a neighbour 0.01 mm away that no contact mentions; 0.005 mm stays clear."""
    def run(dx):
        return SC.solve_spec({"bodies": {"a": cube(10, 10, 0, 10, fixes=[{"select": Z(10.0), "dofs": "xy", "value_mm": [dx, 0, 0]}], loads=[{"select": Z(10.0), "pressure": 1}]),
                                         "b": cube(10, 10, -1, 11, x0=10.01, fixes=[{"select": Z(-1.0)}])},
                              "contacts": [{"a": "a", "select_a": Z(0.0), "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}}}]})[0].collisions()
    deep, _, text = run(0.05)
    assert deep == pytest.approx(0.04, rel=0.02) and "goes" in text
    assert run(0.005)[2] == ""


def test_closed_fraction_counts_the_whole_selected_face():
    """a 20 mm pad on a 12 mm seat reported 100 % closed, because the other 8 mm lay beyond the search distance."""
    seat = block(20, 10, 0, 8) + block(12, 10, 0, 10)
    s = {"bodies": {"pad": cube(20, 10, 10, 18, h=4, loads=[{"select": Z(18.0), "force": [0, 0, -1000]}],
                                fixes=[{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xy"]),
                    "seat": {**cube(1, 1, 0, 1, h=4), "geometry": seat, "fixes": [{"select": Z(0.0)}]}},
         "contacts": [{"a": "pad", "select_a": Z(10.0), "b": "seat", "select_b": {"box": [[0, 0, 7.9], [20, 10, 10.1]]}, "must_stay_closed": 0.9}]}
    c = SC.solve_spec(s)[1]["contacts"][0]
    assert c["closed_fraction_of"] == "pad" and c["selected_area_mm2"] == pytest.approx(200) and c["closed_fraction"] <= 0.61


def test_same_contact_listed_twice_is_refused():
    s = two_blocks([{"select": Z(18.0), "pressure": 100.0}])
    c = s["contacts"][0]
    for twin in ({**c}, {"a": c["b"], "select_a": c["select_b"], "b": c["a"], "select_b": c["select_a"], "slave": "b"}):
        with pytest.raises(BadJob, match="list each contact once"):
            SC.contact_check({**s, "contacts": [c, {**twin, "name": "again"}]})
    rigid = {"a": "top", "select_a": Z(10.0), "rigid": {"plane": {"point": [0, 0, 10], "normal": [0, 0, 1]}}}
    one = {"min_factor_of_safety": 1, "bodies": {"top": {**s["bodies"]["top"], "yield_mpa": 250}}, "contacts": [rigid, {**rigid, "friction": 0.0}]}
    with pytest.raises(BadJob, match="list each contact once"):
        SC.contact_check(one)


def test_second_mesh_must_be_finer_and_strain_small():
    def one(maxh, E, mesh=None):
        b = cube(10, 10, 0, 10, h=maxh, loads=[{"select": Z(10.0), "pressure": 10}])
        b["E_mpa"] = E
        if mesh:
            b.pop("geometry")
            b["mesh"] = mesh
        return SC.contact_check({"min_factor_of_safety": 1, "bodies": {"a": b}, "contacts": [
            {"a": "a", "select_a": Z(0.0), "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}}}]})
    same = SC.mesh_body({"box": [[0, 0, 0], [10, 10, 10]]}, 5)
    res = one(5, 2e5, lambda scale: same)
    assert [r["pass"] for r in res["rows"]].count(False) == 1 and not rows_with(res, "second mesh has 1.00x")[0]["pass"]
    assert one(5, 2e5)["pass"]
    res = one(5, 100.0)  # 10 MPa on E = 100 MPa: 10 % strain
    assert not rows_with(res, "largest strain")[0]["pass"] and rows_with(res, "largest strain")[0]["value"] == pytest.approx(0.1, rel=1e-3)


def test_bonded_solids_and_curved_faces(tmp_path):
    two = bd.Compound([bd.Box(5, 5, 5), bd.Pos(5, 0, 0) * bd.Box(5, 5, 5)])
    bd.export_step(two, str(tmp_path / "two.step"))
    s = {"min_factor_of_safety": 1, "bodies": {"a": {**cube(1, 1, 0, 1), "geometry": "two.step", "loads": [{"select": Z(2.5), "pressure": 1}]}},
         "contacts": [{"a": "a", "select_a": Z(-2.5), "rigid": {"plane": {"point": [0, 0, -2.5], "normal": [0, 0, 1]}}}]}
    with pytest.raises(BadJob, match="bonded"):
        SC.contact_check(s, str(tmp_path))
    s["bodies"]["a"]["bonded"] = True
    assert SC.contact_check(s, str(tmp_path))["pass"]
    rod = {"cylinder": {"base": [0, 0, 0], "radius": 5, "height": 10}}
    assert len(SC.mesh_body(rod, 20, scale=0.5)["tets"]) > 1.5 * len(SC.mesh_body(rod, 20)["tets"])  # finer at curved faces, maxh alone would not do it


def test_shrink_fit_lame():
    """0.01 mm interference, shaft r 10 in a 10/20 hub, plane stress: p = E d (c^2 - b^2) / (2 b c^2) = 75 MPa (Lame, same material), with the exact
    surfaces and with the curved meshes alone."""
    fix = [{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xyz"]
    on = lambda x, y, z: np.abs(np.hypot(x, y) - 10) < 1e-3  # noqa: E731
    cyl = {"cylinder": {"point": [0, 0, 0], "axis": [0, 0, 1], "radius": 10}}
    from netgen.occ import Axes, Box, Cylinder, Pnt, Vec
    q, rod = Box(Pnt(0, 0, 0), Pnt(50, 50, 5)), lambda r: Cylinder(Axes(Pnt(0, 0, 0), Vec(0, 0, 1)), r, 5)  # noqa: E731
    s = {"min_factor_of_safety": 1, "bodies": {n: {**cube(1, 1, 0, 1, h=3), "yield_mpa": 900, "geometry": g, "fixes": fix} for n, g in (
        ("shaft", rod(10) * q), ("hub", (rod(20) - rod(10)) * q))}}
    for exact in ({}, {"surface_a": cyl, "surface_b": cyl}):
        res = SC.contact_check({**s, "contacts": [{"a": "shaft", "select_a": on, "b": "hub", "select_b": on, "clearance_mm": -0.01, **exact}]})
        c = res["result"]["fine"]["contacts"][0]
        assert res["pass"] and abs(c["normal_force_n"] / c["facing_area_mm2"] / 75 - 1) < 0.01, [r["text"] for r in res["rows"]]
        assert c["facing_area_mm2"] == pytest.approx(math.pi / 2 * 10 * 5, rel=1e-4)  # the true curved area


# ---------------------------------------------------------------- second review, 1 Jan 2027
def pressed(size_top, size_bottom, pressure, top=(20, 20), **kw):
    """a block pressed on the middle of a wider one: the edge of the pad is sharp, so its peak stress never settles."""
    from netgen.occ import Box, Pnt
    a, b = ((40 - v) / 2 for v in top)
    return {"bodies": {
        "pad": {**cube(1, 1, 0, 1, h=size_top), "geometry": Box(Pnt(a, b, 20), Pnt(40 - a, 40 - b, 30)), "loads": [{"select": Z(30.0), "pressure": pressure}],
                "fixes": [{"select": {"plane": "x", "at": a}, "dofs": "x"}, {"select": {"plane": "y", "at": b}, "dofs": "y"}]},
        "jaw": cube(40, 40, 0, 20, h=size_bottom, fixes=[{"select": Z(0.0)}])},
        "contacts": [{"a": "pad", "select_a": Z(20.0), "b": "jaw", "select_b": Z(20.0), **kw}]}


def test_job_file_through_the_command_line(tmp_path):
    """load_job adds _job_dir and _path, and the strict keys refused every job file."""
    from phlasma.core.cli import main
    job = {"bodies": {"a": cube(10, 10, 0, 10, loads=[{"select": Z(10.0), "pressure": 10}])}, "min_factor_of_safety": 2,
           "contacts": [{"a": "a", "select_a": Z(0.0), "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}}}]}
    def run(name):
        (tmp_path / f"{name}.json").write_text(json.dumps(job))
        code = main(["cad", "solid_contact", str(tmp_path / f"{name}.json"), "--out", str(tmp_path / name)])
        return code, json.load(open(tmp_path / name / "solid_contact.json"))
    code, res = run("good")
    assert code == 0 and res["pass"]
    del job["min_factor_of_safety"]  # 10 MPa on 250: fine, but nobody asked
    code, res = run("unasked")
    assert code != 0 and res["pass"]


def test_known_yield_is_always_judged():
    """300 MPa on a yield of 250 was verified when only must_stay_closed was asked."""
    s = two_blocks([{"select": Z(18.0), "pressure": 300}], h=(5.0, 5.0), must_stay_closed=0.5)
    assert "Strength was NOT judged" in json.dumps(SC.contact_check(s)["rows"])
    s["bodies"]["top"]["yield_mpa"] = 250
    res = SC.contact_check(s)
    row = rows_with(res, "factor of safety")[0]
    assert not res["pass"] and not row["pass"] and row["limit"] == 1 and row["value"] == pytest.approx(250 / 300 / (1 + SC.STRESS_BAND), rel=1e-3) and "NOT judged for 'bottom'" in row["text"]


@pytest.mark.parametrize("h, sizes", [(3, 1.5)])
def test_thin_web_between_round_holes(h, sizes):
    """a 0.4 mm web between two r 9.6 holes, 167 MPa nominal: straight-sided tets filled in the holes and reported 100 MPa. Yield 130, so factor 0.8 at best."""
    from netgen.occ import Axes, Box, Cylinder, Pnt, Vec
    col = Box(Pnt(0, 0, 0), Pnt(20, 3, 60))
    for z in (20.2, 39.8):
        col = col - Cylinder(Axes(Pnt(10, -1, z), Vec(0, 1, 0)), 9.6, 5)
    s = {"min_factor_of_safety": 1, "max_mesh_change": 0.3, "refine_factor": sizes, "bodies": {
        "cap": cube(20, 3, 60, 68, h=h, loads=[{"select": Z(68.0), "force": [0, 0, -200]}], fixes=[{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xy"]),
        "col": {**cube(1, 1, 0, 1, h=h), "geometry": col, "yield_mpa": 130, "fixes": [{"select": Z(0.0)}]}},
        "contacts": [{"a": "cap", "select_a": Z(60.0), "b": "col", "select_b": Z(60.0)}]}
    res = SC.contact_check(s)
    assert not rows_with(res, "factor of safety")[0]["pass"] and res["result"]["fine"]["bodies"]["col"]["max_von_mises_mpa"] > 125


def test_sharp_contact_edge_needs_a_radius(solve_once, monkeypatch):
    """a perfectly sharp edge has no finite peak: refused by default, judged by the closed form for a rounded punch edge when the spec gives the radius."""
    monkeypatch.setattr(SC, "solve_spec", solve_once)
    part = pressed(6, 8, 2)
    check = lambda p, sf, **kw: SC.contact_check({**part, "contacts": [{**part["contacts"][0], "max_pressure_mpa": p, **kw}], "min_factor_of_safety": sf})  # noqa: E731
    res = check(250, 2)
    bad = [r["text"] for r in res["rows"] if not r["pass"]]
    assert len(bad) == 2 and all("PERFECTLY SHARP" in t and "edge_radius_mm" in t and "'pad' at (" in t for t in bad) and "pressure" in bad[0] and "yield" in bad[1]
    assert all(t.startswith("not judged: edge drawn sharp") and '"edge_indentation": "accept"' in t and "at an edge)" not in t for t in bad)  # both ways out, no made-up peak
    assert all(r["value"] == 1 and r["limit"] == 0 for r in res["rows"] if not r["pass"])
    res = check(250, 2, edge_radius_mm=1)
    assert res["pass"] and "radius 1 mm stated by the spec" in rows_with(res, "factor of safety")[0]["text"], [r["text"] for r in res["rows"]]
    peak = rows_with(res, "peak contact pressure")[0]["value"]
    assert peak == pytest.approx(155, rel=0.1) and peak > 5 * res["result"]["fine"]["contacts"][0]["peak_pressure_mpa"]  # which the mesh alone does not show
    res = check(0.97 * peak, 2, edge_radius_mm=1)
    bad = [r["text"] for r in res["rows"] if not r["pass"]]
    assert len(bad) == 1 and "peak contact pressure" in bad[0] and "NOT PROVEN" in bad[0] and "elements of" in bad[0] and res["result"]["meshes"] == 2
    for v in (0, -1, "1"):
        with pytest.raises(BadJob, match="edge_radius_mm"):
            check(250, 2, edge_radius_mm=v)


def dented(top, bottom, load, hold=(), foot=None, sf=2, h=(3, 3), **kw):
    """`top` pressed on `bottom` at z = 0 with the dent at its edges accepted."""
    m = {"E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250, "ductile": True}
    return {"min_factor_of_safety": sf, "bodies": {"pad": {**m, "geometry": {"fuse": [{"box": b} for b in top]} if len(top) > 1 else {"box": top[0]}, "maxh_mm": h[0], "loads": [load], "fixes": list(hold)},
                                                   "base": {**m, "geometry": {"box": bottom}, "maxh_mm": h[1], "fixes": foot or [{"select": Z(bottom[0][2])}]}},
            "contacts": [{"name": "c", "a": "pad", "select_a": Z(0.0), "b": "base", "select_b": Z(0.0), "edge_indentation": "accept", **kw}]}


def strip_punch(pressure, sf=2):
    """half of a 10 mm wide square punch on a wide, 20 mm deep block, plane strain"""
    sides = [{"select": {"plane": "y", "at": v}, "dofs": "y"} for v in (0.0, 2.0)] + [{"select": {"plane": "x", "at": 0.0}, "dofs": "x"}]
    return dented([[[0, 0, 0], [5, 2, 8]]], [[0, 0, -20], [40, 2, 0]], {"select": Z(8.0), "pressure": pressure}, sides, sides + [{"select": Z(-20.0)}], sf)


def thin_flange(pressure):
    """pad on a 2 mm flange that is held at x = 0 and sticks out 20 mm"""
    return dented([[[10, 0, 0], [18, 10, 8]]], [[0, 0, -2], [20, 10, 0]], {"select": Z(8.0), "pressure": pressure}, [{"select": Z(8.0), "dofs": "xy"}],
                  [{"select": {"plane": "x", "at": 0.0}}], h=(2, 2))


def dent_rows(res):
    return [r for r in res["rows"] if "edge indentation accepted" in r["text"]]


def test_accepted_edge_indentation_is_judged_by_four_rows():
    """limit load of this punch by solid_plastic: 288.6 MPa, where the punch itself is squeezed flat (1.154 x yield); 721 MPa for the block (Prandtl: 2.97 x yield = 742). Factor 2 asked."""
    res = SC.contact_check(strip_punch(40))
    rows = dent_rows(res)
    assert res["pass"] and len(rows) == 4, [r["text"] for r in res["rows"] if not r["pass"]]
    assert rows[0]["value"] == pytest.approx(42, rel=0.01) and rows[0]["limit"] == 125
    assert 2.05 * 40 < rows[1]["value"] < 125  # a rigid punch has 2.05 x the mean pressure over the outer tenth of its width
    assert 0.02 < rows[2]["value"] < 0.1 and "contact width" in rows[2]["text"]
    assert all(w in rows[3]["text"] for w in ("fatigue", "fretting", "brittle", "hardened", "sealing"))
    bad = dent_rows(SC.contact_check(strip_punch(225, 1)))  # mean pressure at 90 % of yield
    assert [r["pass"] for r in bad] == [True, False, False, True]


def test_accepted_dent_zone_against_the_punch_solution():
    """elastic zone beyond yield under a rigid sharp punch, from its closed-form pressure: 0.0336 mm at 40 MPa, half-width 5 mm, yield 200; yielding doubles it."""
    K = 400 / math.pi / math.sqrt(10)
    x = -5 * np.cos((np.arange(100000) + 0.5) / 1e5 * np.pi)
    far = 0.0
    for r in np.linspace(0.02, 0.05, 61):
        for t in np.radians(np.arange(60, 121, 6)):
            X, y = 5 + r * math.cos(t), r * math.sin(t)
            d, q = X - x, 2 * y / math.pi * 400 / 1e5 / ((X - x) ** 2 + y * y) ** 2
            sx, sy, txy = np.sum(q * d ** 2), np.sum(q * y * y), np.sum(q * d * y)
            sz = 0.3 * (sx + sy)
            if math.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * txy ** 2) >= 200:
                far = max(far, r)
    assert SC._dent_zone(K, 200) == pytest.approx(2 * far, rel=0.03)


def test_accepted_edge_indentation_opens_no_hole():
    ok = SC.contact_check(thin_flange(0.4))
    assert ok["pass"], [r["text"] for r in ok["rows"] if not r["pass"]]
    res = SC.contact_check(thin_flange(1.0))  # the flange bends: limit load 2.7 MPa by solid_plastic
    assert all(r["pass"] for r in dent_rows(res)) and not rows_with(res, "factor of safety")[0]["pass"] and "'base'" in rows_with(res, "factor of safety")[0]["text"]
    guide = [{"select": {"plane": "y", "at": v}, "dofs": "y"} for v in (0.0, 10.0)]
    boss = lambda x: dented([[[0, 0, 0], [20, 10, 10]], [[x, 0, 10], [x + 2, 10, 14]]], [[-20, 0, -20], [40, 10, 0]], {"select": Z(14.0), "force": [0, 0, -2000]}, guide, h=(4, 4), friction=0.3)  # noqa: E731
    res = SC.contact_check(boss(18))  # carries on one edge
    assert not dent_rows(res)[1]["pass"] and not dent_rows(res)[2]["pass"]
    knife = dented([[[-0.25, 0, 0], [0.25, 4, 4]], [[-5, 0, 4], [5, 4, 10]]], [[-10, 0, -10], [10, 4, 0]], {"select": Z(10.0), "force": [0, 0, -300]}, [{"select": Z(10.0), "dofs": "xy"}])
    assert [r["pass"] for r in dent_rows(SC.contact_check(knife))][:3] == [False, False, False]


def test_edge_indentation_needs_a_ductile_part_of_known_yield():
    s = strip_punch(40)
    def spoil(**kw):
        return {**s, "bodies": {**s["bodies"], "base": {k: v for k, v in {**s["bodies"]["base"], **kw}.items() if v is not None}}}
    for kw, text in (({"ductile": None}, "ductile"), ({"ductile": False}, "brittle"), ({"yield_mpa": None}, "yield strength"), ({"yield_mpa": 1500}, "hardened")):
        with pytest.raises(BadJob, match=text):
            SC.contact_check(spoil(**kw))
    with pytest.raises(BadJob, match="edge_indentation"):
        SC.contact_check({**s, "contacts": [{**s["contacts"][0], "edge_indentation": True}]})


def washer(a, w, h, hole, pressure=20, t=8, groove=None, **kw):
    """square washer, half-width w with a hole of half-width a, pressed on a wide plate that has the same hole (and a groove under the washer, x from..to)"""
    from netgen.occ import Box, Pnt
    sq = lambda r, lo, hi: Box(Pnt(-r, -r, lo), Pnt(r, r, hi))  # noqa: E731
    plate = sq(3 * w, -12, 0) - sq(hole, -13, 1)
    if groove:
        plate = plate - Box(Pnt(groove[0], -9 * w, -1), Pnt(groove[1], 9 * w, 1))
    m = {"E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250}
    return {"min_factor_of_safety": 2, "bodies": {
        "ring": {**m, "geometry": sq(w, 0, t) - sq(a, -1, t + 1), "maxh_mm": h, "fixes": [{"select": Z(t), "dofs": "xy"}], "loads": [{"select": Z(t), "pressure": pressure}]},
        "plate": {**m, "geometry": plate, "maxh_mm": 100, "fixes": [{"select": Z(-12.0)}]}},
        "contacts": [{"name": "c", "a": "ring", "select_a": Z(0.0), "b": "plate", "select_b": Z(0.0), **kw}]}


def rim(s, w, scale=1.0):
    """(edges of the washer's outer rim that the check knows, all of them, largest K)"""
    cm, r = SC.solve_spec(s, ".", scale)
    outer = lambda e: e["body"] == "ring" and max(abs(e["at"][0]), abs(e["at"][1])) > 0.98 * w  # noqa: E731
    got = [e for e in r["contacts"][0]["edges"] if outer(e)]
    every = [e for e in SC._convex_edges(cm.bodies["ring"], np.unique(cm.pairs[0].qf["ring"])) if outer({**e, "body": "ring"})]
    return len(got), len(every), max((0.5 * e["pressure"] * math.sqrt(e["strip"]) for e in got), default=0.0)


@pytest.mark.parametrize("a, w, h", [(2, 5, 20), (2, 5, 3), (3, 4, 20), (8, 12, 4)])
def test_rim_of_a_small_ring_is_found_on_every_mesh(a, w, h):
    """the plate's hole began again on the far side, within three coarse facets of the rim, and that was taken for a flush end: the 2-5 mm washer with its sharp rim PASSED at h 20."""
    found = [rim(washer(a, w, h, a), w, sc) for sc in (1, 1 / 1.5, 1 / 2.25)]
    assert all(n == m > 0 for n, m, _ in found), found
    K = [k for *_, k in found]
    assert max(K) < 1.05 * min(K)


def test_small_ring_with_a_sharp_rim_is_refused():
    res = SC.contact_check(washer(2, 5, 20, 2))
    assert not res["pass"] and any("edge drawn sharp" in r["text"] and "'ring'" in r["text"] for r in res["rows"] if not r["pass"])
    n, m, _ = rim(washer(3, 9, 20, 3, groove=(6.5, 7.5)), 9)  # a groove under the ring, closer to the rim than one facet, is no end of the plate either
    assert n == m > 0


def lapped(h):
    """two 6 mm plates lapped over 30 mm, pressed together in the middle of the lap only: both ends of the lap stand open"""
    from netgen.occ import Box, Pnt
    m = {"E_mpa": 2e5, "nu": 0.3, "yield_mpa": 250, "maxh_mm": h}
    up = Box(Pnt(0, 0, 0), Pnt(90, 20, 6)) + Box(Pnt(12, 0, 6), Pnt(18, 20, 10))
    return {"min_factor_of_safety": 2, "bodies": {
        "low": {**m, "geometry": Box(Pnt(-60, 0, -6), Pnt(30, 20, 0)), "fixes": [{"select": Z(-6.0)}]},
        "up": {**m, "geometry": up, "fixes": [{"select": {"plane": "y", "at": 0.0}, "dofs": "y"}, {"select": Z(10.0), "dofs": "x"}], "loads": [{"select": Z(10.0), "force": [0, 0, -300]}]}},
        "contacts": [{"name": "c", "a": "up", "select_a": Z(0.0), "b": "low", "select_b": Z(0.0)}]}


def test_open_ends_of_lapped_plates_are_no_pressed_edges():
    """the strip inside an open end reached the metal that does touch, and a sound lap was refused for a sharp edge that carries nothing"""
    res = SC.contact_check(lapped(4))
    c = res["result"]["fine"]["contacts"][0]
    assert res["pass"] and c["edges"] == [] and 0 < c["closed_fraction"] < 0.3, [r["text"] for r in res["rows"] if not r["pass"]]


def punch_on_half_plane(R, P, h, sy, E1=9e5, E2=7e4):
    """flat punch, half-width 10 mm, edge radius R, on a deep block (half model, 2 mm slice), P N per mm of length."""
    from netgen.occ import Axes, Box, Cylinder, Pnt, Vec
    pun = Box(Pnt(0, 0, 0), Pnt(10, 20, 2)) + Box(Pnt(10, R, 0), Pnt(10 + R, 20, 2)) + Cylinder(Axes(Pnt(10, R, 0), Vec(0, 0, 1)), R, 2) * Box(Pnt(10, 0, 0), Pnt(10 + R, R, 2))
    guide = [{"select": {"plane": "z", "at": v}, "dofs": "z"} for v in (0.0, 2.0)] + [{"select": {"plane": "x", "at": 0.0}, "dofs": "x"}]
    top = {"select": {"plane": "y", "at": 20.0}, "force": [0, -P, 0]}
    return {"min_factor_of_safety": 1, "bodies": {
        "punch": {"geometry": pun, "maxh_mm": h, "E_mpa": E1, "nu": 0.3, "yield_mpa": sy, "fixes": guide, "loads": [top]},
        "base": {"geometry": Box(Pnt(0, -100, 0), Pnt(100, 0, 2)), "maxh_mm": 2 * h, "E_mpa": E2, "nu": 0.3, "yield_mpa": sy, "fixes": guide + [{"select": {"plane": "y", "at": -100.0}}]}},
        "contacts": [{"name": "c", "a": "punch", "select_a": lambda x, y, z: y < 2.0, "b": "base", "select_b": {"plane": "y", "at": 0.0}, "search_mm": 2.0}]}


def test_contact_edge_is_resolved_where_a_mesh_can():
    """edge radius 10 mm: the peak sits in 0.94 mm, so finer meshes at the edge settle it. Half-plane integral: von Mises 1328.1 MPa (docs/benchmarks/solid_contact.md)."""
    res = SC.contact_check(punch_on_half_plane(10, 20000, 4, 1.4 * 1328.1))
    assert res["pass"] and res["result"]["meshes"] == 4, [r["text"] for r in res["rows"] if not r["pass"]]
    assert all(e["facet"] < 0.94 / SC.EDGE_RESOLVED for e in res["result"]["fine"]["contacts"][0]["edges"])
    assert 1328.1 * 0.99 < max(b["max_von_mises_mpa"] for b in res["result"]["fine"]["bodies"].values()) < 1328.1 * 1.25
    assert not SC.contact_check(punch_on_half_plane(10, 20000, 4, 0.99 * 1328.1))["pass"]


def test_ordinary_block_on_block_passes_with_its_edge_radius():
    s = {**pressed(5, 8, 10, top=(10, 10), edge_radius_mm=1), "min_factor_of_safety": 1.2}
    res = SC.contact_check(s)
    assert res["pass"], [r["text"] for r in res["rows"]]


def test_sizes_larger_than_the_part_still_give_a_finer_second_mesh():
    """maxh 20 and 13 mm on a 10 mm pad gave the same mesh twice, which refused a sound part."""
    res = SC.contact_check({**pressed(20, 10, 10, top=(10, 10), edge_radius_mm=1), "min_factor_of_safety": 1.2})
    assert res["pass"], [r["text"] for r in res["rows"]]


def test_slips_of_unit_and_loosened_limits():
    s = {**pressed(6, 8, 10), "min_factor_of_safety": 2}
    def spoil(f):
        import copy
        t = {**s, "bodies": {n: dict(b) for n, b in s["bodies"].items()}, "contacts": copy.deepcopy(s["contacts"])}
        f(t)
        return t
    for text, f in {"friction": lambda t: t["contacts"][0].update(friction=30), "yield_mpa is in MPa": lambda t: t["bodies"]["pad"].update(yield_mpa=250e6),
                    "E_mpa is in MPa": lambda t: t["bodies"]["pad"].update(E_mpa=2e11), "max_mesh_change": lambda t: t.update(max_mesh_change=0.5),
                    "min_factor_of_safety": lambda t: t.update(min_factor_of_safety=0.5), "refine_factor": lambda t: t.update(refine_factor=1.2)}.items():
        with pytest.raises(BadJob, match=text):
            SC.contact_check(spoil(f))
    res = SC.contact_check(spoil(lambda t: t.update(max_mesh_change=0.2, max_penetration_mm=1.0)))
    for text in ("refining the mesh", "local overlap"):
        assert "loosened by the spec" in rows_with(res, text)[0]["text"]
    assert "folding onto itself is NOT checked" in rows_with(res, "no body ends up")[0]["text"]


# ---------------------------------------------------------------- the known error of a peak is part of the check
def test_margin_inside_the_error_band_is_refused(solve_once, monkeypatch):
    """100 MPa on a limit of 103 clears it, but by less than peaks are known to be wrong."""
    monkeypatch.setattr(SC, "solve_spec", solve_once)
    s = two_blocks([{"select": Z(18.0), "pressure": 100}], h=(8.0, 8.0))

    def check(limit=200, sy=250, **kw):
        bodies = {**s["bodies"], "top": {**s["bodies"]["top"], "yield_mpa": sy}}
        return SC.contact_check({**s, "bodies": bodies, "contacts": [{**s["contacts"][0], "max_pressure_mpa": limit}], **kw})
    for kw, text in (({"limit": 103}, "peak contact pressure"), ({"sy": 110}, "factor of safety")):
        res = check(**kw)
        assert [r["text"] for r in res["rows"] if not r["pass"]] == [rows_with(res, text)[0]["text"]]
        assert all(w in rows_with(res, text)[0]["text"] for w in ("INSIDE the known error band", "What would clear it", "no peak to refine"))
    assert check(limit=106, sy=121)["pass"]
    assert not check(limit=106, pressure_error_band=0.1)["pass"] and not check(sy=121, stress_error_band=0.5)["pass"]
    for kw in ({"pressure_error_band": 0.01}, {"stress_error_band": 0}):
        with pytest.raises(BadJob, match="error_band"):
            check(**kw)


def test_a_finer_mesh_at_the_peak_settles_a_narrow_margin():
    """stepped flat bar, r 2.5 between widths 30 and 20, 40 MPa: converged peak von Mises 84.5 MPa (Kt by handbook 2.08, 83 MPa). Two meshes give 78."""
    from netgen.occ import Axes, Box, Cylinder, Pnt, Vec
    bar = Box(Pnt(0, 0, 0), Pnt(15, 2, 40)) + Box(Pnt(0, 0, 40), Pnt(10, 2, 80)) + Box(Pnt(10, 0, 40), Pnt(12.5, 2, 42.5))
    bar = bar - Cylinder(Axes(Pnt(12.5, -1, 42.5), Vec(0, 1, 0)), 2.5, 5)
    guide = [{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in "xy"]
    def check(sy):
        return SC.contact_check({"min_factor_of_safety": 1, "bodies": {
            "cap": cube(10, 2, 80, 88, h=5, fixes=guide, loads=[{"select": Z(88.0), "pressure": 40}]),
            "bar": {**cube(1, 1, 0, 1, h=5), "geometry": bar, "yield_mpa": sy, "fixes": guide + [{"select": Z(0.0), "dofs": "z"}]}},
            "contacts": [{"a": "cap", "select_a": Z(80.0), "b": "bar", "select_b": Z(80.0)}]})
    res = check(1.12 * 84.5)  # true factor 1.12; below it the judged value is on the safe side
    row = rows_with(res, "factor of safety")[0]
    assert res["pass"] and res["result"]["meshes"] > 2 and "Judged on mesh" in row["text"] and 1 < row["value"] < 1.12, [r["text"] for r in res["rows"]]


# ---------------------------------------------------------------- bodies that start clear of their support
FLOOR = {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}}


def on_floor(gap, force, mu=0.0, rigid=FLOOR, held="", **kw):
    """a 10 mm aluminium cube `gap` above a rigid floor, pushed on top. 10 N bends it by 1e-5 mm, so any gap is large."""
    guide = [{"select": {"plane": a, "at": 0.0}, "dofs": a} for a in held or ("" if mu else "xy")]
    return {"bodies": {"b": cube(10, 10, gap, 10 + gap, h=4, E_mpa=69e3, fixes=guide, loads=[{"select": Z(10.0 + gap), "force": force}])},
            "contacts": [{"name": "floor", "a": "b", "select_a": Z(gap), "rigid": rigid, "friction": mu, "must_stay_closed": 0.9, "search_mm": 1}], **kw}


def no_spring_left(res):
    """recomputed from the pressures: what the contact carries is the load, so nothing else holds the body."""
    for r in (res["result"]["coarse"], res["result"]["fine"]):
        assert r["kkt"]["artificial_hold_rel"] < 1e-9 and r["kkt"]["body_force_moment_error_rel"] < 1e-9
        assert np.linalg.norm(np.sum([r["applied_force_n"], r["rigid_surface_force_n"], r["fix_reaction_n"]], axis=0)) < 1e-6


@pytest.mark.parametrize("gap", [0.0, 0.001, 0.02, 0.5])
def test_a_gap_closes_before_the_contact_is_judged(gap):
    """the start-up spring let 10 N move the cube 0.015 mm, so it never met a floor 0.02 mm away and was called lifted off."""
    res = SC.contact_check(on_floor(gap, [0, 0, -10], note="bought-in cube"))
    assert res["pass"], [r["text"] for r in res["rows"] if not r["pass"]]
    assert res["result"]["note"] == "bought-in cube"
    no_spring_left(res)
    res = SC.contact_check(on_floor(gap, [1, 0, -10], mu=0.3))  # nothing but the floor holds it: friction against the side load
    assert res["pass"], [r["text"] for r in res["rows"] if not r["pass"]]
    no_spring_left(res)
    assert abs(res["result"]["fine"]["rigid_surface_force_n"][0]) == pytest.approx(1, rel=1e-6)


def test_gaps_in_a_stack_and_under_a_tilted_face_close():
    s = on_floor(0.02, [0, 0, 0])
    s["bodies"]["b"]["loads"] = []
    s["bodies"]["top"] = on_floor(10.05, [0, 0, -10])["bodies"]["b"]
    s["contacts"].append({"name": "joint", "a": "top", "select_a": Z(10.05), "b": "b", "select_b": Z(10.02), "search_mm": 1})
    res = SC.contact_check(s)
    assert res["pass"] and [c["normal_force_n"] for c in res["result"]["fine"]["contacts"]] == pytest.approx([10, 10]), [r["text"] for r in res["rows"] if not r["pass"]]
    no_spring_left(res)
    tilted = {"plane": {"point": [0, 0, -0.02], "normal": [math.sin(0.002), 0, math.cos(0.002)]}}  # the cube has to turn as well; that is not sliding
    res = SC.contact_check(on_floor(0.0, [0, 0, -10], mu=0.3, rigid=tilted, held="y"))
    assert res["pass"] and res["result"]["fine"]["contacts"][0]["peak_pressure_mpa"] < 0.2, [r["text"] for r in res["rows"] if not r["pass"]]
    no_spring_left(res)


@pytest.mark.parametrize("gap", [0.0, 0.02])
def test_bodies_that_leave_their_support_still_fail(gap):
    def leaves(s):
        res = SC.contact_check(s)
        assert not res["pass"] and not res["rows"][0]["pass"] and "slides or lifts off" in res["rows"][0]["text"], res["rows"][0]["text"]
        assert res["result"]["fine"]["kkt"]["artificial_hold_rel"] > 0.01

    def on_ledge(width):  # the load acts at x = 5
        s = on_floor(gap, [0, 0, -10], mu=0.3)
        s["bodies"]["ledge"] = cube(width, 10, -10, 0, h=3, fixes=[{"select": Z(-10.0)}])
        c = s["contacts"][0]
        del c["rigid"]
        c.update(a="ledge", select_a=Z(0.0), b="b", select_b=Z(gap), must_stay_closed=0.3)
        return s
    leaves(on_floor(gap, [0, 0, 10]))           # pushed away
    leaves(on_floor(gap, [0, 0, 10], mu=0.3))
    leaves(on_floor(gap, [4, 0, -10], mu=0.3))  # slid: friction holds 3 N
    leaves(on_ledge(4))                    # tips off
    leaves(on_ledge(5))                    # balanced on the edge
    assert SC.contact_check(on_ledge(8))["pass"]
    with pytest.raises(BadJob, match="direction that contact cannot resist"):
        SC.contact_check(on_floor(gap, [1, 0, -10], held="y"))


def test_gap_wider_than_the_search_and_odd_notes_are_refused():
    with pytest.raises(BadJob, match="within search_mm"):
        SC.contact_check(on_floor(1.5, [0, 0, -10]))
    with pytest.raises(BadJob, match="note must be text"):
        SC.contact_check(on_floor(0.0, [0, 0, -10], note=3))


# ---------------------------------------------------------------- everyday contacts, after the blind set of 1 Jan 2027 (docs/benchmarks/blind_solid.md)
def _everyday(name, *more):
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).parent / "breakit"))
    try:
        import contact_everyday as E
    finally:
        sys.path.pop(0)
    make, args, margin = E.CASES[name]
    return make(*args, *more), margin


@pytest.mark.parametrize("name,size", [("lug", ()), ("foot", ()), ("stack", ()), ("press", ()), ("clamp", ()), ("roller", (0.13,)), ("dome", (0.45,))])
def test_everyday_sound_contact_passes(name, size):
    """not one of these passed before: support points and flush ends were taken for pressed edges, and a narrow line contact was read off three facets"""
    job, margin = _everyday(name, *size)
    res = SC.contact_check(job)
    assert margin > 2 and res["pass"], [r["text"] for r in res["rows"] if not r["pass"]]
    if size:  # the peak is Hertz's, for the force found
        h = res["result"]["fine"]["contacts"][0]["hertz"]
        assert abs(h["pressure"] / {"roller": 1400.9, "dome": 469.3}[name] - 1) < 0.05


@pytest.mark.parametrize("name,size", [("lug_x", ()), ("clamp_x", ()), ("roller_x", (0.13,)), ("dome_x", (0.45,))])
def test_everyday_wrong_contact_is_refused(name, size):
    job, margin = _everyday(name, *size)
    res = SC.contact_check(job)
    assert margin < 0.8 and not res["pass"] and [r for r in res["rows"] if "factor of safety against yield" in r["text"] and not r["pass"]]


def _cantilever(k):
    """10 x 10 beam clamped at one end, pushed at its tip through a block that ends flush with it: root stress F arm / W = k x yield"""
    F = k * 235 * (1000 / 6) / 50
    st = {"E_mpa": 210000, "nu": 0.3, "yield_mpa": 235, "ductile": True, "maxh_mm": 5}
    return {"bodies": {"beam": {"geometry": {"box": [[0, -5, -10], [55, 5, 0]]}, **st, "fixes": [{"select": {"plane": "x", "at": 0}}]},
                       "block": {"geometry": {"box": [[45, -5, 0], [55, 5, 10]]}, **st, "fixes": [{"select": {"plane": "z", "at": 10}, "dofs": "xy"}], "loads": [{"select": {"plane": "z", "at": 10}, "force": [0, 0, -F]}]}},
            "contacts": [{"name": "tip", "a": "block", "select_a": {"plane": "z", "at": 0}, "b": "beam", "select_b": {"plane": "z", "at": 0}, "edge_indentation": "accept"}], "min_factor_of_safety": 1}


def test_stress_at_the_rim_of_a_clamp_is_led_back_not_dropped():
    ok, bad = SC.contact_check(_cantilever(0.4)), SC.contact_check(_cantilever(1.02))
    assert ok["pass"] and not bad["pass"]
    b = bad["result"]["fine"]["bodies"]["beam"]
    assert b["at_support_rim"] and abs(b["max_von_mises_mpa"] / (1.02 * 235) - 1) < 0.05  # bending closed form


def test_too_big_a_job_is_refused_before_it_is_solved():
    job, _ = _everyday("foot")
    job["bodies"]["plate"]["maxh_mm"] = 0.5
    with pytest.raises(BadJob, match="coarser maxh_mm"):
        SC.contact_check(job)
    K = SC.sp.eye(3 * 1000, format="csr")
    was, SC.MAX_FACTOR_GB = SC.MAX_FACTOR_GB, 1e-6
    try:
        with pytest.raises(SC.TooLarge, match="Nothing was solved"):
            SC._Factor(K, np.arange(3000), np.repeat(np.random.default_rng(0).random((3, 1000)), 3, axis=1), name="part")
    finally:
        SC.MAX_FACTOR_GB = was


def test_only_motion_that_nothing_drives_is_left_out():
    """a hub may spin on its shaft as the mesh likes; a block that a side load pushes along is not idle"""
    job, _ = _everyday("press")
    cm, res = SC.solve_spec(job)
    b = cm.bodies["hub"]
    X = b.basis.doflocs[:, ::3].T
    b.u = b.u + 0.1 * np.stack([-X[:, 1], X[:, 0], 0 * X[:, 0]], -1).ravel() / 20  # spin it by hand
    left, gone = cm.idle("hub")
    assert gone > 0.09 and left < 0.02
    cm, _ = SC.solve_spec(SC._normalise(on_floor(0.0, [1, 0, -10], mu=0.3)))
    b = cm.bodies["b"]
    b.u = b.u + np.tile([0.1, 0.0, 0.0], len(b.u) // 3)
    assert cm.idle("b")[0] > 0.09
