"""Masses behind stinger_r14.verify.json, read from the CAD solids (the private CAD repo's tower-results/stinger_r13/r13 folder).
usage: PYTHONPATH=<this repo> python3 tools/cad_masses.py <CAD folder> [out.json]
Density by material, printed parts at 45 % of solid. What the CAD has as a bare solid takes a listing or an assumed mass (GIVEN).
What rides on what is found by moving each axis in the CAD and seeing which solids follow. Simulation only, nothing was weighed."""
import json, math, re, sys

CAD = sys.argv[1]
sys.path[:0] = [CAD, CAD + "/kit"]
import stinger as S
from build123d import CenterOf

PETG, PLASTIC = 1.27 * 0.45, 1.2
RHO = {"alu": 2.70, "alu_black": 2.70, "alu_hard": 2.70, "stainless": 8.0, "steel": 7.85, "steel_dark": 7.85, "black_steel": 7.85, "hss": 7.85, "brass": 8.5, "gidgee": 1.15, "nylon": PETG, "nylon_grey": PETG,
       "black": 7.85, "diamond": 7.85, "rubber": 1.2, "ohishi_1000": 1.9, "ohishi_3000": 1.9, "ohishi_10000": 1.9, "silicone": 1.15, "felt": 0.3, "lens": 2.5, "acrylic": 1.19, "ink": 0.0}
PCB = 1.9                                       # boards; every material not named here counts as plastic (1.2)
GIVEN = [(r"geneva stepper", 0.46, "listing"), (r"NMRVS30", 1.2, "ASSUMED, weigh it"), (r"NEMA 23 motor", 1.2, "ASSUMED, weigh it"), (r"Z load cell", 0.03, "ASSUMED"), (r"X stepper", 0.39, "ASSUMED, 48 mm NEMA 17 class")]


def solids(items):
    """[name, kg, (x, y, z), (Ixx, Iyy, Izz) about its own centre, kg mm2]"""
    rows = []
    for n, s, m in items:
        if m.startswith("ext|"):
            continue
        m = m.split("|")[-1]
        d = (PCB if m.startswith("pcb") else RHO.get(m, PLASTIC)) * 1e-6
        c, I = s.center(CenterOf.MASS), s.matrix_of_inertia
        rows.append([n, s.volume * d, (c.X, c.Y, c.Z), [I[i][i] * d for i in range(3)]])
    for pat, kg, _ in GIVEN:
        g = [r for r in rows if re.search(pat, r[0])]
        k = kg / sum(r[1] for r in g) if g else 1
        for r in g:
            r[1] *= k; r[3] = [i * k for i in r[3]]
    return rows


def total(rows):
    M = sum(r[1] for r in rows)
    return M, [sum(r[1] * r[2][i] for r in rows) / M for i in range(3)]


def riders(a, b, axis, d):
    """rows of `a` that moved by d along axis in `b`"""
    assert [r[0] for r in a] == [r[0] for r in b]
    return [x for x, y in zip(a, b) if abs(y[2][axis] - x[2][axis] - d) < 0.05]


def main():
    p, tz = S.pose("hone")[:2]; L = S.L_pose(p, tz); out = {}
    at_hone = lambda items: solids([(n, L * s, m) for n, s, m in items])
    pitching = at_hone(S.drum(0) + S.chambers(0, 25.0) + S.cradle(0, 90.0))
    for name, rows in (("pitching", pitching), ("pitching_no_chisels", [r for r in pitching if not r[0].startswith(("chisel", "gidgee"))])):
        M, c = total(rows)
        out[name] = dict(mass_kg=round(M, 2), cg_y=round(c[1], 2), cg_z=round(c[2], 2), rg_mm=round(math.sqrt(sum(r[1] * ((r[2][1] - S.T_Y) ** 2 + (r[2][2] - tz) ** 2) for r in rows) / M), 1),
                         gravity_moment_nm=round(M * 9.80665 * (c[1] - S.T_Y) / 1000, 2))
    d = solids(S.drum(0) + S.chambers(0, 25.0))
    M, c = total(d)
    J = sum(r[3][1] + r[1] * ((r[2][0]) ** 2 + (r[2][2] - S.RC) ** 2) for r in d)
    out["drum"] = dict(mass_kg=round(M, 2), inertia_about_axis_kgm2=round(J * 1e-6, 4), rg_mm=round(math.sqrt(J / M), 1))
    z = riders(solids(S.frame(p, tz)), solids(S.frame(p, tz + 10)), 2, 10)
    M, c = total(z)
    out["z_carriage_without_pitching"] = dict(mass_kg=round(M, 2), cg_y=round(c[1], 1), cg_z=round(c[2], 1))
    nut = [r for r in z if r[0].startswith("Z T8 nut")][0]
    blk = sorted({round(r[2][2], 1) for r in z if re.fullmatch(r"Z rail \d\|MGN12 block", r[0])})
    out["z_nut_axis_y"], out["z_block_spacing_mm"] = round(nut[2][1], 1), round(blk[-1] - blk[0], 1)
    table = lambda sx=0.0, sy=0.0, drop=0.0: solids(S.stone_table(sx_mm=sx, sy_mm=sy, drop=drop) + S.y_drive(sy))
    t0 = table()
    for name, t, ax, dist in (("x_carriage", table(sx=10.0), 0, 10), ("y_table", table(sy=10.0), 1, 10), ("floating_bed", table(drop=5.0), 2, -5)):
        r = riders(t0, t, ax, dist)
        out[name] = dict(mass_kg=round(total(r)[0], 2), of_which_stones_kg=round(sum(q[1] for q in r if q[0].startswith("Ohishi")), 2))
        if "-v" in sys.argv:
            for q in sorted(r, key=lambda q: -q[1])[:25]: print(f"   {name} {q[1]:6.3f} {q[0]}")
    print(json.dumps(out, indent=1))
    if len(sys.argv) > 2 and sys.argv[2] != "-v":
        json.dump(out, open(sys.argv[2], "w"), indent=1)


if __name__ == "__main__":
    main()
