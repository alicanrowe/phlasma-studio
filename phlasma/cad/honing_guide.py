"""`phlasma cad honing_guide requirements.json`: a honing guide's roller geometry from a stated projection table, built, verified, drawn and cut-ready, with no hand edits.

A honing guide holds a chisel so that its bevel meets the stone at a set angle; the angle is chosen by how far the blade projects beyond the jaw face. This verb takes that table
(blade projection in mm for each angle, e.g. Lie-Nielsen's published table for their guide), and
  1. fits the roller centre (ou, ov) in the blade frame (u along the blade toward the edge, v up from the chisel's back, jaw front face at u = 0) by least squares on the plane equation
     m . O = m . E + R for every row of the table, with m = (-sin t, cos t) the stone line's normal, E = (P, 0) the edge and R the roller radius (trust-region least squares;
     the same model as stinger/ln_fit2.py, whose published residuals are reproduced by the test);
  2. builds the guide from a feature tree: a cheek plate whose outline is the box clipped by a half-plane for every stone line plus the stone clearance (shapely), with the axle hole at
     (ou, ov); a roller on an axle; the blade at the set angle's projection;
  3. verifies on the built solids: the roller radius, the projection at the set angle, the roller clear of the blade, the axle in its hole (a measured fit), every table row reproduced
     within the angle tolerance (closed form: A sin t + B cos t = R with A = P - ou, B = ov, so t = asin(R / sqrt(A^2 + B^2)) - atan2(B, A)), and the cheek on the blade side of every
     stone line by the clearance;
  4. writes STEP files, a drawing with GD&T and a DXF cut file of the cheek.
It does not model the clamping jaws, the clamp screw or the stone's wear: the equivalent geometry reproduces the published table, it is not Lie-Nielsen's actual jaw. Simulation only."""
import json
import math
import os

from ..core.jobs import BadJob
from . import generator_contract as GC


def fit_roller(table, R):
    """least-squares roller centre (ou, ov) for the projection table {angle_deg: P_mm} and radius R (scipy trust-region reflective)"""
    import numpy as np
    from scipy.optimize import least_squares

    def resid(x):
        out = []
        for th, P in table.items():
            t = math.radians(float(th))
            m = np.array([-math.sin(t), math.cos(t)])
            out.append(m @ np.array(x) - (m @ np.array([float(P), 0.0]) + R))
        return out
    r = least_squares(resid, [-10.0, -15.0])
    return float(r.x[0]), float(r.x[1])


def angle_for(P, ou, ov, R):
    """the angle at which a blade projecting P rests the roller on the stone: A sin t + B cos t = R, A = P - ou, B = ov"""
    A, B = P - ou, ov
    return math.degrees(math.asin(R / math.hypot(A, B)) - math.atan2(B, A))


def cheek_outline(table, clearance, L=70.0, top=14.0, low=-45.0):
    """the cheek's outline: the box [-L, 0] x [low, top] clipped to the blade side of every stone line, offset by the clearance. Returns the vertices, counter-clockwise."""
    from shapely.geometry import Polygon
    poly = Polygon([(-L, low), (0.0, low), (0.0, top), (-L, top)])
    for th, P in table.items():
        t = math.radians(float(th))
        n = (-math.sin(t), math.cos(t))
        d = (math.cos(t), math.sin(t))
        e = (float(P) + (clearance + 0.01) * n[0], (clearance + 0.01) * n[1])      # 0.01 mm over the stated clearance covers the rounding of the vertices
        half = Polygon([(e[0] - 400 * d[0], e[1] - 400 * d[1]), (e[0] + 400 * d[0], e[1] + 400 * d[1]),
                        (e[0] + 400 * d[0] + 400 * n[0], e[1] + 400 * d[1] + 400 * n[1]), (e[0] - 400 * d[0] + 400 * n[0], e[1] - 400 * d[1] + 400 * n[1])])
        poly = poly.intersection(half)
    from shapely.geometry.polygon import orient
    pts = [(round(x, 3), round(y, 3)) for x, y in list(orient(poly, 1.0).exterior.coords)[:-1]]
    return pts


def build_jobs(req, ou, ov):
    table = {str(k): float(v) for k, v in req["projection_table_mm"].items()}
    R = float(req["roller_radius_mm"])
    ct, rw = float(req.get("cheek_thickness_mm", 4.0)), float(req.get("roller_width_mm", 12.0))
    bw, bt = float(req.get("blade_width_mm", 25.4)), float(req.get("blade_thickness_mm", 6.0))
    clr = float(req.get("stone_clearance_mm", 1.0))
    tol = float(req.get("angle_tol_deg", 0.7))
    th0 = str(req.get("setup_angle_deg", 30))
    if th0 not in table:
        raise BadJob(f"honing_guide: setup_angle_deg {th0} is not a row of projection_table_mm")
    from . import fits as FI
    fz = FI.fit(6.0, "H7/g6")        # the axle: ISO 286 H7 hole, g6 shaft; the solids are drawn at the middle of each band, the fit row checks the measured gap against the band's limits
    ra, rh = fz["shaft_mid_mm"] / 2, fz["hole_mid_mm"] / 2
    pts = cheek_outline(table, clr)
    from shapely.geometry import Point, Polygon
    if not Polygon(pts).buffer(0).contains(Point(ou, ov).buffer(rh + 1.0)):
        raise BadJob("honing_guide: the axle hole does not fit inside the stone-clearance outline with a 1 mm web")
    names = [f"q{i}" for i in range(len(pts))]
    lines = {f"m{i}": [names[i], names[(i + 1) % len(pts)]] for i in range(len(pts))}
    cheek_sk = {"id": "s1", "type": "sketch", "plane": "XY", "points": {n: list(p) for n, p in zip(names, pts)}, "lines": lines,
                "constraints": [{"type": "fix", "p": n, "x": p[0], "y": p[1]} for n, p in zip(names, pts)]}

    def circ(id_, off, cx, cy, r):
        c = {"id": id_, "type": "sketch", "plane": "XY", "points": {"o": [0, 0], "c": [0, 0]}, "circles": {"k": ["c", 3]},
             "constraints": [{"type": "fix", "p": "o", "x": 0, "y": 0}, {"type": "fix", "p": "c", "x": cx, "y": cy}, {"type": "radius", "circle": "k", "r": r}]}
        if off is not None:
            c["offset"] = off
        return c
    cheek = {"params": {}, "features": [cheek_sk, {"id": "plate", "type": "extrude", "sketch": "s1", "outer": list(lines), "depth": "$ct"},
                                        circ("s2", 0, "$ou", "$ov", "$rh"), {"id": "axle_hole", "type": "hole", "sketch": "s2", "circles": ["k"], "through": True}]}
    roller = {"params": {}, "features": [circ("s1", "$ct", 0, 0, "$R"), {"id": "wheel", "type": "extrude", "sketch": "s1", "circles": ["k"], "depth": "$rw"},
                                         circ("s2", 0, 0, 0, "$ra"), {"id": "axle", "type": "extrude", "sketch": "s2", "circles": ["k"], "depth": "$ct"}]}
    bl = {"id": "s1", "type": "sketch", "plane": "XY", "points": {"a": [-60, 0], "b": [30, 0], "c": [30, 6], "d": [-60, 6]}, "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]},
          "constraints": [{"type": "fix", "p": "a", "x": "-$Lb", "y": 0}, {"type": "horizontal", "a": "ab"}, {"type": "vertical", "a": "bc"}, {"type": "horizontal", "a": "cd"}, {"type": "vertical", "a": "da"},
                          {"type": "length", "line": "ab", "d": "$Lbt"}, {"type": "length", "line": "bc", "d": "$bt"}]}
    blade = {"params": {}, "features": [bl, {"id": "blade", "type": "extrude", "sketch": "s1", "outer": ["ab", "bc", "cd", "da"], "depth": "$bw"}]}
    design = {"name": req.get("name", "honing_guide"),
              "params": {"ou": ou, "ov": ov, "R": R, "ra": ra, "rh": rh, "ct": ct, "rw": rw, "bw": bw, "bt": bt, "Pset": table[th0], "Lb": 60.0, "Lbt": "Lb + Pset"},
              "parts": {"cheek": {"features": cheek, "material": "6061_T6"}, "roller": {"features": roller, "material": "1018_cold_drawn"}, "blade": {"features": blade, "material": "1018_cold_drawn"}},
              "joints": [{"name": "roller_spin", "kind": "revolute", "parent": "cheek", "child": "roller", "origin": ["ou", "ov", 0], "axis": [0, 0, 1]},
                         {"name": "blade_seat", "kind": "fixed", "parent": "cheek", "child": "blade", "origin": [0, 0, "ct"]}]}
    F = [{"name": "roller radius as built", "expr": "(roller.ymax - roller.ymin) / 2", "limit": "R - 0.001", "op": ">=", "as": "Rm", "unit": "mm", "source": "measured on the roller solid"},
         {"name": "blade projection at the set angle", "expr": "abs(blade.xmax - cheek.xmax - Pset)", "limit": 0.01, "op": "<=", "unit": "mm", "source": "measured: blade tip beyond the jaw face"},
         {"name": "roller top clear of the blade's back", "expr": "-(ov + Rm)", "limit": 2.0, "op": ">=", "unit": "mm", "source": "geometry, stated margin"}]
    for th, P in table.items():
        F.append({"name": f"table row {th} deg reproduced within {tol} deg", "expr": f"abs(asind(Rm / sqrt(({P} - ou) ** 2 + ov ** 2)) - atan2d(ov, {P} - ou) - {th})", "limit": tol, "op": "<=", "unit": "deg",
                  "source": f"closed form A sin t + B cos t = R against the published projection {P} mm; table: {req.get('table_source', 'as given')}"})
    planes = []
    for th, P in table.items():
        t = math.radians(float(th))
        planes.append({"label": f"stone at {th} deg", "point": [P, 0.0], "normal": [-math.sin(t), math.cos(t)], "min_mm": clr})
    man = {"name": design["name"], "revision": "r1", "design": f"{design['name']}.design.json", "requirements": [],
           "stages": {"clash": {"n": 9,
                                "fits": [{"shaft": "roller", "bore": "cheek", "axis": 2, "lo": fz["radial_min_mm"], "hi": fz["radial_max_mm"],
                                          "why": f"ISO 286 6 H7/g6: hole {fz['hole'][0]:.3f} to {fz['hole'][1]:.3f}, axle {fz['shaft'][0]:.3f} to {fz['shaft'][1]:.3f}; radial clearance {fz['radial_min_mm']:.3f} to {fz['radial_max_mm']:.3f} mm, measured on the solids drawn at the band middles"}],
                                "allow": [{"a": "cheek", "b": "blade", "max_mm3": 0.0, "why": "the blade lies flat against the cheek"},
                                          {"a": "cheek", "b": "roller", "max_mm3": 0.0, "why": "the roller's shoulder lies flat against the cheek face (the axle is in the hole, with clearance)"}]},
                      "formulas": F, "halfplane": [{"name": "cheek stays on the blade side of every stone line", "part": "cheek", "planes": planes}]}}
    return design, man, {"points": cheek_sk["points"], "lines": lines, "names": names, "pts": pts, "ct": ct, "rh": rh, "hole_limits": fz["hole"]}, table, R, tol


def honing_guide(job, out, log, **opts):
    from . import design as DS, drawing as DR, verify as VF, verbs as VB
    os.makedirs(out, exist_ok=True)
    base = job.get("_dir", ".")
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("roller_radius_mm", "projection_table_mm"):
        if k not in req:
            raise BadJob(f"honing_guide: requirements need {k!r}")
    GC.check_requirements("honing_guide", req, positive=("roller_radius_mm", "cheek_thickness_mm", "roller_width_mm", "blade_width_mm", "blade_thickness_mm", "angle_tol_deg"), zero_ok=("stone_clearance_mm",), known=("projection_table_mm", "setup_angle_deg", "reference_fit",))
    GC.check_requirements("honing_guide", {f"projection at {k} deg": v for k, v in req["projection_table_mm"].items()}, positive=[f"projection at {k} deg" for k in req["projection_table_mm"]])
    if len(req["projection_table_mm"]) < 2:
        raise BadJob("honing_guide: projection_table_mm needs at least two angles to place the roller")
    R = float(req["roller_radius_mm"])
    ou, ov = fit_roller({k: float(v) for k, v in req["projection_table_mm"].items()}, R)
    log("fit", ou=round(ou, 3), ov=round(ov, 3), R=R)
    design, man, sk, table, R, tol = build_jobs(req, ou, ov)
    json.dump(design, open(os.path.join(out, man["design"]), "w"), indent=1)
    json.dump(man, open(os.path.join(out, design["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify({**man, "_dir": out}, os.path.join(out, "verify"), log)
    mech, built = DS.build_design(design)
    names = mech._design_names
    from build123d import export_step
    files = {}
    for pn in ("cheek", "roller", "blade"):
        export_step(built[pn]["solid"], os.path.join(out, f"{pn}.step"))
        files[f"{pn}_step"] = os.path.join(out, f"{pn}.step")
    G = {"datums": {"A": "-z", "B": "-x"}, "holes": [{"d_min": sk["hole_limits"][0], "d_max": sk["hole_limits"][1], "size_tol": [0.0, sk["hole_limits"][1] - sk["hole_limits"][0]], "modifier": "MMC", "position": 0.1, "datums": ["A", "B"]}],
         "faces": [{"face": "-z", "flatness": 0.05}]}
    try:
        sh = DR.sheet(built["cheek"]["solid"], f"{design['name']} cheek", os.path.join(out, "cheek.svg"), os.path.join(out, "cheek.dxf"), gdt=G)
        files["cheek_drawing"] = os.path.join(out, "cheek.svg")
    except Exception as e:
        sh = {"error": str(e)[:200]}
    cut = {"points": {**sk["points"], "c": [ou, ov]}, "lines": sk["lines"], "circles": {"k": ["c", sk["rh"]]},
           "constraints": [{"type": "fix", "p": n, "x": p[0], "y": p[1]} for n, p in zip(sk["names"], sk["pts"])] + [{"type": "fix", "p": "c", "x": ou, "y": ov}, {"type": "radius", "circle": "k", "r": sk["rh"]}],
           "profile": {"outer": list(sk["lines"]), "holes": ["k"], "thickness_mm": sk["ct"]}}
    os.makedirs(os.path.join(out, "cut"), exist_ok=True)
    skr = VB.sketch(cut, os.path.join(out, "cut"), log)
    files.update({f"cut_{k}": v for k, v in skr["outputs"].items() if k.startswith("profile")})
    Rm = (built["roller"]["solid"].bounding_box().max.Y - built["roller"]["solid"].bounding_box().min.Y) / 2
    errs = {th: round(angle_for(P, ou, ov, Rm) - float(th), 2) for th, P in table.items()}
    pub = None
    if req.get("reference_fit"):                      # the published fit (ln_fit.json) for the same roller radius: same numbers to 0.02 degree
        rp = req["reference_fit"] if os.path.isabs(req["reference_fit"]) else os.path.join(base, req["reference_fit"])
        if os.path.exists(rp):
            ref = json.load(open(rp))["fits"].get(str(R))
            if ref:
                pub = {str(int(t)): e for t, e in ref["errs"]}
    agree = None if pub is None else max(abs(errs[t] - pub[t]) for t in errs if t in pub)
    ok = bool(ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"] and skr["checks"]["sketch"]["pass"])
    summary = {"requirements": req, "roller_centre_mm": {"ou": round(ou, 3), "ov": round(ov, 3)}, "angle_error_deg": errs, "published_fit_error_deg": pub, "max_difference_to_published_deg": agree,
               "max_abs_error_deg": max(abs(v) for v in errs.values()), "verified": ok, "drawing": sh if "error" in sh else {"holes": len(sh.get("holes", []))}, "files": files, "verify_outputs": ver["outputs"]}
    json.dump(summary, open(os.path.join(out, "honing_guide.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "honing_guide.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": {"drawing_written": {"pass": "error" not in sh, **({"error": sh["error"]} if "error" in sh else {})}, "guide_verified": {"pass": ok}, "table_within_tolerance": {"pass": summary["max_abs_error_deg"] <= tol}, "cut_sketch_fully_constrained": skr["checks"]["sketch"],
                       **({"matches_published_fit": {"pass": bool(agree <= 0.02)}} if agree is not None else {})},
            "metrics": {"ou": round(ou, 3), "ov": round(ov, 3), "max_abs_error_deg": summary["max_abs_error_deg"], "max_difference_to_published_deg": agree}}
