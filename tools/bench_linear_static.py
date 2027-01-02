"""solid_fea against published linear static cases, each at two mesh sizes, on the curved mesh that its check uses. Simulation only, nothing built.

    PYTHONPATH=. python tools/bench_linear_static.py [--out results.json] [--only le1 ...]

Every target below was read at the page named with it on 1 Jan 2027. NAFEMS LE10 is in tests/test_solid_fea.py. Modal, buckling and contact cases are not here."""
import argparse
import json
import math
import time

import build123d as bd
import numpy as np

from phlasma.cad import solid_fea as SF

LOW = (bd.Align.MIN,) * 3
MID = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)


def at(axis, v, **kw):
    return {"select": {"plane": axis, "at": v}, **kw}


def solve(shape, h, fixes, loads, E, nu, curved=True):
    M, s = SF.run(shape, h, fixes=fixes, loads=loads, E=E, nu=nu, curved=curved)
    return M, s


def first_principal(S):
    return float(np.linalg.eigvalsh(S)[-1])


def le1(h):
    """NAFEMS LE1 as a 100 mm thick solid. Quadrant of the ring between (x/2)^2 + y^2 = 1 and (x/3.25)^2 + (y/2.75)^2 = 1 (metres), 10 MPa outward on the outer edge."""
    t = 100.0
    ring = bd.extrude(bd.Ellipse(3250, 2750), t) - bd.extrude(bd.Ellipse(2000, 1000), t)
    q = ring & bd.Box(4000, 4000, t, align=LOW)
    outer = lambda x, y, z: np.abs((x / 3250) ** 2 + (y / 2750) ** 2 - 1) < 1e-4
    M, s = solve(q, h, [at("x", 0, dofs="x"), at("y", 0, dofs="y"), at("z", 0, dofs="z")], [{"select": outer, "pressure": -10.0}], 210e3, 0.3)
    return s, {"stress yy at D, MPa": (float(M.stress_at([[2000, 0, z] for z in (0, t / 2, t)])[:, 1, 1].mean()), 92.7)}


def vm38(h):
    """Ansys VM38: thick cylinder a 4, b 8 in, 12 990 psi inside, ends free. Inches and psi throughout (the solver only needs consistent units)."""
    c = (bd.Cylinder(8, 1, align=MID) - bd.Cylinder(4, 1, align=MID)) & bd.Box(9, 9, 1, align=LOW)
    bore = lambda x, y, z: np.abs(np.hypot(x, y) - 4) < 1e-4
    M, s = solve(c, h, [at("x", 0, dofs="x"), at("y", 0, dofs="y"), at("z", 0, dofs="z")], [{"select": bore, "pressure": 12990.0}], 30e6, 0.3)
    u = np.array([math.cos(math.pi / 4), math.sin(math.pi / 4), 0])
    v = np.array([-u[1], u[0], 0])
    a, b = M.stress_at([4.4 * u + [0, 0, .5], 7.6 * u + [0, 0, .5]])
    return s, {"radial at 4.4 in, psi": (float(u @ a @ u), -9984.0), "hoop at 4.4 in, psi": (float(v @ a @ v), 18645.0),
               "radial at 7.6 in, psi": (float(u @ b @ u), -468.0), "hoop at 7.6 in, psi": (float(v @ b @ v), 9128.0)}


def hole(h):
    """Ansys VM-WB-MECH-086 (VM142): 12 in wide, 1 in thick plate, 1 in hole, 1000 psi; quarter model 18 in long, as on that page."""
    q = bd.Box(18, 6, 1, align=LOW) - bd.Cylinder(0.5, 1, align=MID)
    M, s = solve(q, h, [at("x", 0, dofs="x"), at("y", 0, dofs="y"), at("z", 0, dofs="z")], [at("x", 18, pressure=-1000.0)], 30e6, 0.3)
    return s, {"largest equivalent stress, psi": (s["max_von_mises_mpa"], 3018.0)}


def cook(h):
    """Cook's membrane, linear, plane stress, E 1, nu 0.333, t 1, unit shear on the free end; displacement of the middle of that end."""
    p = bd.extrude(bd.make_face(bd.Polyline((0, 0), (48, 44), (48, 60), (0, 44), close=True)), 1)
    M, s = solve(p, h, [at("x", 0, dofs="xy"), at("z", 0, dofs="z")], [at("x", 48, force=[0, 1.0, 0])], 1.0, 0.333, curved=False)  # flat faces only
    sA, sB = M.stress_at([[24, 22, .5], [24, 52, .5]])
    return s, {"uy at C": (float(M.displacement_at([[48, 52, .5]])[0, 1]), 23.9), "first principal at A": (first_principal(sA), 0.236), "second principal at B": (float(np.linalg.eigvalsh(sB)[0]), -0.201)}


def shaft(h):
    """Shaft 30 to 20 mm with a 2 mm fillet, bent by 500 N at 100 mm. Target = Kt x 32 M / (pi d^3) with the published curve fit for bending, 2 <= h/r <= 20."""
    D, d, r, F, L = 30.0, 20.0, 2.0, 500.0, 100.0
    t = (D - d) / 2
    q, x = t / r, 2 * t / D
    k = [1.232 + .832 * q ** .5 - .008 * q, -3.813 + .968 * q ** .5 - .260 * q, 7.423 - 4.868 * q ** .5 + .869 * q, -3.839 + 3.070 * q ** .5 - .600 * q]
    Kt = k[0] + k[1] * x + k[2] * x ** 2 + k[3] * x ** 3
    with bd.BuildPart() as b:
        with bd.BuildSketch(bd.Plane.XZ):
            with bd.BuildLine():
                bd.Polyline((0, 0), (0, -40), (D / 2, -40), (D / 2, 0), (d / 2 + r, 0))
                bd.RadiusArc((d / 2 + r, 0), (d / 2, r), r)
                bd.Polyline((d / 2, r), (d / 2, L), (0, L), (0, 0))
            bd.make_face()
        bd.revolve(axis=bd.Axis.Z)
    half = b.part & bd.Box(60, 30, 300, align=(bd.Align.CENTER, bd.Align.MIN, bd.Align.CENTER))
    assert abs(half.volume / (math.pi / 8 * (D * D * 40 + d * d * L)) - 1) < 0.01, "the fillet is on the wrong side"
    M, s = solve(half, h, [at("z", -40), at("y", 0, dofs="y")], [at("z", L, force=[F / 2, 0, 0])], 207e3, 0.29)
    P = M.mesh.p
    near = (np.abs(P[2] - r / 2) < 2 * r) & (P[0] < 0)
    got = max(first_principal(S) for S in np.transpose(M.nodal_stress(), (2, 0, 1))[near])
    return s, {f"largest principal stress at the fillet, MPa (Kt {Kt:.3f})": (got, Kt * 32 * F * L / (math.pi * d ** 3))}


CASES = {
    "le1": (le1, (300, 100), "NAFEMS LE1, 92.7 MPa. Target: Abaqus Benchmarks Guide, LE1 (docs.software.vt.edu/abaqusv2025 .../simabmk-c-le1.htm); ellipses and 0.1 m thickness: Autodesk Fusion, Static stress 01"),
    "vm38": (vm38, (1.5, 0.5), "Ansys Mechanical APDL Verification Manual 2026 R1, VM38 (Timoshenko, Strength of Materials II, art. 70)"),
    "hole": (hole, (2.0, 0.8), "Ansys Workbench Verification Manual 2026 R1, VM-WB-MECH-086 (Roark, 4th ed.)"),
    "cook": (cook, (12, 4), "ENERCALC 3D verification C-04 (Bergan and Felippa 1985): media.enercalc.com/ec3d_verification/c-04-(cook-membrane-problem).htm"),
    "shaft": (shaft, (10, 3), "curve fit for a shoulder fillet in bending (Pilkey 2005) as printed at amesweb.info/StressConcentrationFactor/SteppedShaftWithShoulderFillet.aspx"),
}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--out")
    a.add_argument("--only", nargs="*", default=list(CASES))
    o = a.parse_args()
    rows = []
    for n in o.only:
        fn, sizes, src = CASES[n]
        for h in sizes:
            t = time.time()
            s, got = fn(h)
            for q, (v, target) in got.items():
                rows.append({"case": n, "maxh": h, "dofs": s["dofs"], "quantity": q, "value": v, "target": target, "error_pct": 100 * (v / target - 1), "equilibrium": s["equilibrium_rel_error"], "seconds": round(time.time() - t, 1), "source": src})
                print(f"{n:6s} maxh {h:<5g} dofs {s['dofs']:<7d} {q:60s} {v:12.5g} target {target:10.5g}  {rows[-1]['error_pct']:+.2f} %  {rows[-1]['seconds']} s", flush=True)
    if o.out:
        json.dump(rows, open(o.out, "w"), indent=1)


if __name__ == "__main__":
    main()
