"""Requirements in, a verified pressure tube with two bolted flat end caps out.
Requirements (JSON): pressure_mpa (internal gauge pressure), inner_diameter_mm, length_mm (between the caps), material (default 6061_T6; any in materials.py),
yield_factor (default 2.0, a chosen factor on yield, NOT a code factor), bolt_d_mm / bolt_pitch_mm (default M6 x 1.0, class 8.8), min_wall_mm (default 2.0, a manufacturing choice), n_bolts (default: smallest even count >= 4 that passes), name.
Steps: (1) wall from the Lame thick-wall equations for a closed cylinder (inner-wall hoop sigma_t = p (ro^2 + ri^2) / (ro^2 - ri^2), axial sigma_a = p ri^2 / (ro^2 - ri^2), radial -p),
the smallest wall in 0.5 mm steps whose von Mises stress at the bore is within yield / yield_factor; (2) cap thickness from the simply supported flat circular plate under uniform pressure,
loaded inside the bore and held at the bolt circle outside the tube (cap_stress), the thinnest that is sold;
(3) bolts: the end force p pi ri^2 shared by n bolts, preload from torque, VDI 2230 simplified rows (the existing bolted stage); (4) a verify manifest with the formulas and bolted stages, sealed with explain.md;
(5) STEP files and drawings of the tube (one piece with its flanges, an O-ring groove in each face, bolt holes) and the cap (bolt holes), a shopping list and what is left to do.
Flange: starts at 8 mm and grows in 1 mm steps until a strip of it, as long as the tube's outside is round, holds its share of the end force as a cantilever from the tube to the bolt circle,
and until the wall, bent where the flange meets it (wall_bend), stays within the same yield / yield_factor. A thicker wall is tried too, and the lightest tube of the two kept.
Room: the wall, cap, flange and bolts are sized for 1.1 times what each strength row needs where that can be had (ROOM, a choice made here); what passes stays as it was. The cap is cut from a
plate thickness that is sold (clamp.PLATE), or to the whole millimetre above 40.
Seal: the largest O-ring cord that fits between the bore and the bolt holes, in the groove Parker's O-Ring Handbook (ORD 5700, Design Chart 4-3, face seals, liquids) gives for it. The pressure
is taken to act out to the groove's outer edge, not only over the bore, for the cap and for the bolts.
Limits: static pressure only (no fatigue from pressure cycling, no thermal stress), the force to squeeze the O-ring and prying at the bolts not taken, no
stress concentration at the flange root or bolt holes, no buckling under external pressure, no code (ASME, PED)
compliance or hydrostatic test: this is a screen from textbook equations, nothing is built or tested, and it must not be used to rate a real pressure vessel."""
import json
import math
import os

from ..core.jobs import BadJob
from . import deliver as DL, generator_contract as GC


# O-ring cord -> gland depth, groove width and groove corner radius, mm: the middle of each range in Parker O-Ring Handbook ORD 5700, Design Chart 4-3 (face seal glands, liquids), read 1 Jan 2027
GLANDS = {3.53: (2.64, 4.62, 0.4), 2.62: (1.96, 3.53, 0.25), 1.78: (1.32, 2.64, 0.25)}
ROOM = 1.1
LAND = 1.0                  # mm of flat face left on each side of the groove, a layout choice


def gland(ri, bolt_edge):
    """the largest cord whose groove fits between the bore and the bolt holes -> its sizes, or None"""
    for cord, (depth, width, rad) in GLANDS.items():
        if ri + LAND + width + LAND <= bolt_edge + 1e-9:
            a = ri + LAND
            return {"cord_mm": cord, "depth_mm": depth, "width_mm": width, "corner_mm": rad, "inner_radius_mm": a, "outer_radius_mm": a + width, "ring_inside_mm": round(2 * (a + width - cord), 1)}
    return None


def bolt_circle(ri, ro, d, hole):
    """radius of the bolt circle: 1.5 bolt diameters outside the tube, or as far as the smallest O-ring needs"""
    return max(ro + 1.5 * d, ri + 2 * LAND + GLANDS[1.78][1] + hole / 2)


def flange_stress(F, ro, rbc, tf):
    """bending of the flange where it meets the tube: F spread round the tube's outside (2 pi ro), arm out to the bolt circle, sigma = 6 M / (b tf^2). The ring's own stiffness is left out."""
    return 6.0 * F * (rbc - ro) / (2 * math.pi * ro * tf * tf)


def wall_bend(p, ri, ro, F, rbc, tf, rc, free, E, nu, seal=None, hole=0.0, at=None):
    """{"mpa", "axial", "hoop", "turn_deg", "from_flange_mm"}: the highest von Mises stress in the tube's wall where the bolts, pulling outside the wall, turn the flange and bend the wall with it.

    The flange is a ring that turns without changing its section: its resistance per radian is E sum(h^3 ln(r2 / r1)) / 12, the ring term of k_g1 in eq. 2 of "Variants for evaluating the
    rigidity of flat ring flanges", Journal of Engineering Studies and Research 29 (2023) no. 1, jesr.ub.ro/1/article/download/365/345. Taken through a bolt hole and the O-ring groove, where it is weakest.
    The wall is a cylinder bent by a moment and a shear at its edges: beta = [3 (1 - nu^2) / (R^2 t^2)]^(1/4), D = E t^3 / (12 (1 - nu^2)), surface stress 6 M / t^2: ASME III appendix A, article A-2000
    (A-2120, A-2240, A-2260), as copied at ocw.mit.edu, course 22.314J. Solved here for a tube of any length with the same flange at both ends, so a short one is not taken for a long one.
    Left out, each on the safe side: the rounded corner at the flange, the cap's own stiffness. Left out, on the other side: prying at the bolts. A test solves the same tube with finite elements.
    free: mm of plain wall between the two flanges. at: the outside of the wall this far from the flange, in place of the worst spot."""
    import numpy as np
    t, rm, h, l = ro - ri, (ri + ro) / 2, tf / 2, free / 2
    D, b = E * t ** 3 / (12 * (1 - nu * nu)), (3 * (1 - nu * nu) / (rm * t) ** 2) ** 0.25
    I = tf ** 3 * math.log(rc / ri)
    if seal:
        I -= (tf ** 3 - (tf - seal["depth_mm"]) ** 3) * math.log(seal["outer_radius_mm"] / seal["inner_radius_mm"])
    if hole:
        I -= tf ** 3 * math.log((rbc + hole / 2) / (rbc - hole / 2))
    axial = F / (2 * math.pi * rm * t)
    free_w = rm * (p * rm / t - nu * axial) / E                       # how far the pressure would push the wall out with no flange there

    def shape(y):          # w = a f + b g, even about the middle of the tube, and its derivatives by y; scaled so that the ends are of order one
        up, dn = np.exp(b * (y - l)), np.exp(-b * (y + l))
        ch, sh, c, s = up + dn, up - dn, np.cos(b * y), np.sin(b * y)
        f, g, df, dg = ch * c, sh * s, b * (sh * c - ch * s), b * (ch * s + sh * c)
        return (f, g), (df, dg), (-2 * b * b * g, 2 * b * b * f), (-2 * b * b * dg, 2 * b * b * df)
    w0, w1, w2, w3 = (np.array(q) for q in shape(np.float64(l)))
    # the edge follows the flange turning by q about its own middle: w = q h, and its slope, away from the flange, is q. The flange: bolt couple = its own resistance + what the wall gives back
    A = np.array([[w0[0], w0[1], -h], [-w1[0], -w1[1], -1.0], [*(rm * D * (-w2 - h * w3)), E * I / 12]])
    a, g, q = np.linalg.solve(A, [-free_w, 0.0, F * (rbc - rm) / (2 * math.pi)])
    y = l - (np.linspace(0.0, min(l, 4 / b), 400) if at is None else np.array([float(at)]))
    (f0, g0), _, (f2, g2), _ = shape(y)
    w, curl = a * f0 + g * g0 + free_w, a * f2 + g * g2
    best = {"mpa": -1.0}
    for side, sr in ((1, 0.0), (-1, -p))[:2 if at is None else 1]:                             # outside and inside surface: 6 M / t^2 = E t w'' / (2 (1 - nu^2))
        bend = -side * E * t / (2 * (1 - nu * nu)) * curl
        sx = axial + bend
        st = E * w / rm + nu * axial + nu * bend
        vm = np.sqrt(0.5 * ((sx - st) ** 2 + (st - sr) ** 2 + (sr - sx) ** 2))
        k = int(np.argmax(vm))
        if vm[k] > best["mpa"]:
            best = {"mpa": float(vm[k]), "axial": float(sx[k]), "hoop": float(st[k]), "turn_deg": math.degrees(float(q)), "from_flange_mm": float(l - y[k])}
    return best


def nut_room(d, pitch):
    """length under a flange for a washer, a nut and two threads past it, and as much again to get the nut on"""
    return 2 * (1.0 * d + 2 * pitch) + 0.2 * d


def solids(s, job):
    """{"tube", "cap"} at the sizes of a summary, each centred on its own axis"""
    from build123d import Axis, Cylinder, Pos, chamfer, fillet
    ro, t, tc, tf, rb, rc, L = (float(x) for x in (s["outer_radius_mm"], s["wall_mm"], s["cap_thickness_mm"], s["flange_thickness_mm"], s["bolt_circle_radius_mm"], s["cap_radius_mm"], job["length_mm"]))
    g, n, hole = s["seal"], int(s["bolts"]), float(s["bolt_hole_mm"])
    import math as M

    def ends(solid, r, z):
        return solid.edges().filter_by(lambda e: e.geom_type.name == "CIRCLE" and abs(e.radius - r) < 1e-6 and any(abs(e.center().Z - q) < 1e-6 for q in z))
    tube = Cylinder(ro, L)
    for z in (1, -1):
        tube = tube + Pos(0, 0, z * (L - tf) / 2) * Cylinder(rc, tf)
    root = s["flange_root_mm"]
    tube = fillet(ends(tube, ro, (L / 2 - tf, tf - L / 2)), root)
    tube = chamfer(ends(tube, rc, (L / 2, L / 2 - tf, tf - L / 2, -L / 2)), 0.5) - Cylinder(ro - t, L + 2)
    for z in (1, -1):
        tube = tube - Pos(0, 0, z * (L / 2 - g["depth_mm"] / 2)) * (Cylinder(g["outer_radius_mm"], g["depth_mm"]) - Cylinder(g["inner_radius_mm"], g["depth_mm"]))
    cap = Cylinder(rc, tc)
    cap = chamfer(ends(cap, rc, (tc / 2, -tc / 2)), min(0.5, tc / 4))
    drill = [Pos(rb * M.cos(2 * M.pi * i / n), rb * M.sin(2 * M.pi * i / n), 0) * Cylinder(hole / 2, L + 2) for i in range(n)]
    return {"tube": tube - drill, "cap": cap - drill}


def lame(p, ri, ro):
    k = ro * ro - ri * ri
    st = p * (ro * ro + ri * ri) / k
    sa = p * ri * ri / k
    sr = -p
    vm = math.sqrt(0.5 * ((st - sa) ** 2 + (sa - sr) ** 2 + (sr - st) ** 2))
    return st, sa, sr, vm


def cap_stress(p, c, a, t, nu):
    """centre bending stress of a flat plate simply supported at radius a, pressure p on r < c only: sigma = 6 M / t^2,
    M = (P / 4 pi) [(1 + nu) ln(a / c) + 1 - (1 - nu) c^2 / (4 a^2)], P = pi c^2 p. Integrated from the plate equation D d/dr[(1/r) d(r phi)/dr] = -Q; a test repeats the integration
    numerically, and c = a gives back the fully loaded plate 3 (3 + nu) p a^2 / (8 t^2)."""
    M = c * c * p / 4.0 * ((1.0 + nu) * math.log(a / c) + 1.0 - (1.0 - nu) * c * c / (4.0 * a * a))
    return 6.0 * M / (t * t)


def pressure_vessel(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("pressure_mpa", "inner_diameter_mm", "length_mm"):
        if k not in req:
            raise BadJob(f"pressure_vessel: requirements need {k!r}")
    GC.check_requirements("pressure_vessel", req, positive=("pressure_mpa", "inner_diameter_mm", "length_mm", "min_wall_mm", "bolt_d_mm", "bolt_pitch_mm", "bolt_proof_mpa", "bolt_torque_nm"), factors=("yield_factor",), known=("material", "n_bolts", "poisson",))
    os.makedirs(out, exist_ok=True)
    p, ri, L = float(req["pressure_mpa"]), float(req["inner_diameter_mm"]) / 2, float(req["length_mm"])
    mat = req.get("material", "6061_T6")
    m = MAT.MATERIALS[mat]
    nf = float(req.get("yield_factor", 2.0))
    allow = m["sy"] / nf
    nu = float(req.get("poisson", 0.33 if not m["steel"] else 0.29))
    t = float(req.get("min_wall_mm", 2.0))       # a stated manufacturing minimum, not a strength result
    t0 = t
    for room in (ROOM, 1.0):
        t = t0
        while lame(p, ri, ri + t)[3] * room > allow and t <= 2 * ri:
            t += 0.5
        if lame(p, ri, ri + t)[3] * room <= allow:
            break
    else:
        raise BadJob("pressure_vessel: no wall within twice the bore holds this pressure in this material")
    d_b = float(req.get("bolt_d_mm", 6.0))
    pitch = float(req.get("bolt_pitch_mm", 1.0))
    hole = DL.clearance(int(d_b) if d_b == int(d_b) else d_b)
    E = m["E"] * 1000.0

    def ends(t):
        """the flange for this wall: {ro, rbc, seal, F, tf, bend, kg-like volume}, or the reason there is none"""
        ro = ri + t
        rbc = bolt_circle(ri, ro, d_b, hole)          # the cap is taken as simply supported at this radius
        seal = gland(ri, rbc - hole / 2)
        F = p * math.pi * seal["outer_radius_mm"] ** 2          # pressure can reach this far out between the cap and the flange
        rc, tf = rbc + 1.5 * d_b, 8.0
        while flange_stress(F, ro, rbc, tf) * ROOM > allow:
            tf += 1.0
        least, room_for = tf, (L - 2 * nut_room(d_b, pitch)) / 2
        bend = None
        while tf <= room_for + 1e-9 and tf <= 4 * least:          # past four times what its own strength asks for, a thicker wall is the better answer (a choice made here)
            bend = wall_bend(p, ri, ro, F, rbc, tf, rc, L - 2 * tf, E, nu, seal, hole)
            if bend["mpa"] * ROOM <= allow:
                return {"t": t, "ro": ro, "rbc": rbc, "seal": seal, "F": F, "tf": tf, "bend": bend, "mm3": math.pi * ((ro ** 2 - ri ** 2) * (L - 2 * tf) + 2 * (rc ** 2 - ri ** 2) * tf)}
            tf += 1.0
        return {"least": least, "short": room_for < least}
    tried = [ends(t + 0.5 * i) for i in range(int(4 * ri) + 1) if i < 40]          # up to 20 mm more wall
    good = [q for q in tried if "bend" in q]
    if not good and tried[0]["short"]:
        raise BadJob(f"pressure_vessel: length_mm = {L:g} leaves no room for the nuts between the two {tried[0]['least']:g} mm flanges; it must be at least {math.ceil(2 * tried[0]['least'] + 2 * nut_room(d_b, pitch)):g}")
    if not good:
        raise BadJob("pressure_vessel: no wall and flange that fit keep the wall from bending too far where the flange meets it, in this material; lower the pressure or the inner diameter, or make the tube longer")
    pick = min(good, key=lambda q: q["mm3"])
    t, ro, rbc, seal, F_end, tf, bend, root = pick["t"], pick["ro"], pick["rbc"], pick["seal"], pick["F"], pick["tf"], pick["bend"], 2.0
    rs = seal["outer_radius_mm"]
    st, sa, sr, vm = lame(p, ri, ro)
    from .clamp import PLATE
    sold = iter([*PLATE, *range(int(PLATE[-1]) + 1, 1000)])
    tc = next(sold)
    while cap_stress(p, rs, rbc, tc, nu) * ROOM > allow:       # loaded out to the seal, held at the bolts: taking the bore as the span left a 2.0 factor at 1.3
        tc = float(next(sold))
    sp = float(req.get("bolt_proof_mpa", MAT.MATERIALS["8.8_steel"]["sp"]))
    sy_b = MAT.MATERIALS["8.8_steel"]["sy"]
    n = int(req.get("n_bolts", 0)) or None
    bolted = []
    from . import lifecycle as LC
    for room in (ROOM, 1.0):
        for nb in ([n] if n else range(4, 33, 2)):
            if 2 * math.pi * rbc / nb < 3 * d_b:          # the record's own layout row: bolts closer than 3 diameters do not fit
                break
            spec = {"name": f"cap bolt M{d_b:g} x {nb}", "d_mm": d_b, "pitch_mm": pitch, "grade_sp_mpa": sp, "grade_sy_mpa": sy_b, "grip_mm": tc + tf, "torque_nm": float(req.get("bolt_torque_nm", 6.0)),
                    "axial_n": F_end / nb, "shear_n": 0.0, "E_plate_gpa": m["E"]}
            r = LC.bolted_joint(spec)
            if r["pass"] and all(q["value"] >= q["need"] * room for q in r["rows"].values()):
                bolted = [spec]
                break
        if bolted:
            break
    if not bolted:
        raise BadJob("pressure_vessel: no bolt count that fits the bolt circle (3 diameters apart, at most 32) passes the bolted-joint rows; use a larger bolt or torque")
    spec = bolted[0]
    log("picked", wall_mm=t, cap_mm=tc, bolts=int(spec["name"].split("x")[-1]))
    man = {"name": req.get("name", "pressure_vessel"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {
               "bolted": bolted,
               "formulas": [
                   {"name": "tube von Mises stress at the bore against yield over the factor", "expr": f"{allow} / {vm}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"Lame thick-wall closed cylinder (Shigley ch. 3), p {p:g} MPa, ri {ri:g}, ro {ro:g} mm: hoop {st:.2f}, axial {sa:.2f}, radial {sr:.2f} MPa; Sy {m['sy']} MPa ({mat}, materials.py) over the chosen factor {nf:g}"},
                   {"name": "flat cap bending stress against yield over the factor", "expr": f"{allow} / {cap_stress(p, rs, rbc, tc, nu)}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"circular plate simply supported at the bolt circle {rbc:g} mm, pressure out to the seal at radius {rs:g} mm: M = c^2 p / 4 [(1 + nu) ln(a / c) + 1 - (1 - nu) c^2 / (4 a^2)], sigma = 6 M / t^2, nu {nu:g}, t {tc:g} mm; no fixity credit, no hole or corner concentration"},
                   {"name": "flanges hold the end force", "expr": f"{allow} / {flange_stress(F_end, ro, rbc, tf)}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"cantilever strip from the tube's outside ({ro:g} mm) to the bolt circle ({rbc:g} mm), as wide as the tube is round: M = F (rbc - ro), sigma = 6 M / (2 pi ro tf^2), F {F_end:.0f} N, tf {tf:g} mm (Shigley ch. 3, sigma = M c / I); the ring's own stiffness is left out, prying at the bolts is not checked"},
                   {"name": "tube wall holds where the flange bends it", "expr": f"{allow} / {bend['mpa']}", "limit": 1.0, "op": ">=", "unit": "x",
                    "source": f"the bolts pull {rbc - (ri + ro) / 2:g} mm outside the wall and turn the flange {bend['turn_deg']:.2f} degrees: ring of {tf:g} mm, weakest through a bolt hole and the O-ring groove (J. Eng. Studies and Research 29 (2023) 1, eq. 2), on a cylinder bent at its edge (ASME III appendix A, A-2240); {bend['from_flange_mm']:.1f} mm from the flange the wall has {bend['axial']:.1f} MPa along it and {bend['hoop']:.1f} MPa round it, von Mises {bend['mpa']:.1f} MPa against Sy {m['sy']} MPa over the chosen factor {nf:g}; the rounded corner and the cap's stiffness are left out, prying at the bolts is not checked"},
                   {"name": "bolt count fits on the bolt circle", "expr": f"{2 * math.pi * rbc} / {spec['name'].split('x')[-1].strip()}", "limit": 3 * d_b, "op": ">=", "unit": "mm",
                    "source": f"bolt circle radius {rbc:g} mm (at least ro + 1.5 d); centre spacing against 3 bolt diameters, a stated layout rule"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    nb_used = int(spec["name"].split("x")[-1])
    summary = {"requirements": req, "wall_mm": t, "outer_radius_mm": ro, "stresses_mpa": {"hoop": st, "axial": sa, "radial": sr, "von_mises": vm, "allowed": allow},
               "cap_thickness_mm": tc, "cap_stress_mpa": cap_stress(p, rs, rbc, tc, nu), "end_force_n": F_end, "bolts": nb_used, "bolt_circle_radius_mm": rbc,
               "flange_thickness_mm": tf, "flange_root_mm": root, "flange_stress_mpa": flange_stress(F_end, ro, rbc, tf), "wall_bend_mpa": bend["mpa"], "flange_turn_deg": bend["turn_deg"], "cap_radius_mm": rbc + 1.5 * d_b, "bolt_hole_mm": hole, "seal": seal,
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"],
               "scope": "screen from textbook equations; not a code-compliant design and not tested"}
    json.dump(summary, open(os.path.join(out, "pressure_vessel.json"), "w"), indent=1, default=float)
    files = _deliver(summary, req, mat, d_b, pitch, out, log)
    return {"outputs": {"summary": os.path.join(out, "pressure_vessel.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"wall_mm": t, "cap_mm": tc, "bolts": nb_used, "verified": summary["verified"]}}


def _deliver(s, req, mat, d, pitch, out, log):
    S, L = DL.size, float(req["length_mm"])
    ro, ri, tc, tf, rb, rc, n, g, hole = s["outer_radius_mm"], s["outer_radius_mm"] - s["wall_mm"], s["cap_thickness_mm"], s["flange_thickness_mm"], s["bolt_circle_radius_mm"], s["cap_radius_mm"], s["bolts"], s["seal"], s["bolt_hole_mm"]
    z = L / 2
    dims = {"tube": [S("Length", L, (rc, 0, -z), (rc, 0, z), "right"), S("Bore", 2 * ri, (-ri, 0, z), (ri, 0, z), "diameter"), S("Tube outside", 2 * ro, (-ro, 0, 0), (ro, 0, 0), "diameter"), S("Flange", tf, (-rc, 0, z - tf), (-rc, 0, z), "left"),
                     S("Flange outside", 2 * rc, (-rc, 0, z), (rc, 0, z), "diameter"), S("Bolt circle", 2 * rb, (-rb, 0, z), (rb, 0, z), "diameter"), S("Groove inside", 2 * g["inner_radius_mm"], (-g["inner_radius_mm"], 0, z), (g["inner_radius_mm"], 0, z), "diameter"),
                     S("Groove depth", g["depth_mm"], (g["outer_radius_mm"], 0, z - g["depth_mm"]), (g["outer_radius_mm"], 0, z), "right")],
            "cap": [S("Thickness", tc, (rc, 0, -tc / 2), (rc, 0, tc / 2), "right"), S("Outside", 2 * rc, (-rc, 0, tc / 2), (rc, 0, tc / 2), "diameter"), S("Bolt circle", 2 * rb, (-rb, 0, tc / 2), (rb, 0, tc / 2), "diameter")]}
    files, made = {}, solids(s, req)
    for nm, title, info in (("tube", "Pressure tube", f"{n} holes {hole:g} mm through each flange. O-ring groove in both end faces, {g['width_mm']:g} wide, {g['depth_mm']:g} deep, corners R{g['corner_mm']:g}, smooth to Ra 0.8."),
                            ("cap", "End cap", f"{n} holes {hole:g} mm. The inside face seals: keep it flat and smooth.")):
        f, rep = DL.part(out, nm, made[nm], title, dims[nm], info=info, log=log, material=mat, **({"thickness": tc, "quantity": 2} if nm == "cap" else {}))
        files.update(f)
    long = tc + tf + 2 * 0.3 * d + 0.9 * d + 2 * pitch
    files.update(DL.lists(out, [
        DL.item(f"Hex bolt M{d:g}, class 8.8", 2 * n, f"M{d:g} x {pitch:g}, {5 * math.ceil(long / 5):g} mm long", f"{n} per cap. Tighten to {float(req.get('bolt_torque_nm', 6.0)):g} N m."),
        DL.item(f"Hex nut M{d:g}, class 8", 2 * n, f"M{d:g} x {pitch:g}"), DL.item(f"Washer M{d:g}", 4 * n, "ISO 7089", "One under each head and each nut."),
        DL.item("O-ring", 2, f"{g['cord_mm']:g} mm cord, about {g['ring_inside_mm']:g} mm inside", "Pick the nearest standard size that is no bigger, in a rubber that suits what is inside.")],
        ["Make the tube and its flanges from one piece, or weld the flanges on. A weld needs its own check.", "Tighten the bolts a little at a time, across from each other.",
         "Nothing here makes this a rated pressure vessel. Test it with water, never air, before you trust it."]))
    return files
