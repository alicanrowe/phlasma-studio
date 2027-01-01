"""`phlasma cad stage requirements.json`: a two-axis screw-driven stage from plain requirements, with each axis's motor and screw chosen against the vendor's speed-torque chart.

requirements: {"name", "x_travel_mm", "y_travel_mm", "payload_kg", "max_speed_mm_s", "accel_mm_s2", "process_force_n", "resolution_mm", "required_margin": 1.5,
               "motors": ["17HS19-2004S1", "23HS30-2804S"], "run_current_fraction": 0.7, "screw_nut": ["steel", "bronze", "dry"], "rolling_mu": 0.004}
Steps:
  1. a feature-tree design: base plate, Y carriage, X carriage (aluminium plates sized from the travels), two prismatic joints with limits at plus and minus half the travel;
  2. for each axis, every (motor, lead screw) candidate is run through drives.check_drive on the built mechanism (inertia from the CAD masses plus the payload, the process force,
     rolling friction, power-screw torque for both nut friction values, and the motor's pull-out torque at the speed the move needs, from vendor.py's chart, scaled to the run current).
     Motors are tried smallest first; among the screws that pass, the one with the best margin is chosen. A candidate past the end of the chart fails;
  3. verify on the chosen design: clash over both travels, the chosen drives, motor winding heat, and the step resolution;
  4. STEP files and drawings of the three plates with the holes for the chosen rails and blocks, cut files (DXF) of their outlines, a shopping list, what is left to do, and a table of every candidate's margins.
Simulation only: nothing is built; nut friction and rolling friction are the stated assumptions (the same as the Stinger drive checks), torque scales linearly with current, and no
bearing, coupling or frame stiffness is modelled."""
import copy
import json
import math
import os

from ..core.jobs import BadJob
from . import deliver as DL, generator_contract as GC

LEADS = [(2.0, 2.0), (4.0, 2.0), (8.0, 2.0)]      # (lead mm, thread pitch mm): T8x2, T8x4 (P2), T8x8 (P2); pitch diameter from vendor.trapezoidal_pitch_diameter_mm


def _rect(sid, w, d, hw, hd):
    pts = {"a": [-20, -10], "b": [20, -10], "c": [20, 10], "d": [-20, 10]}
    return {"id": sid, "type": "sketch", "plane": "XY", "points": pts, "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]},
            "constraints": [{"type": "fix", "p": "a", "x": f"-${hw}", "y": f"-${hd}"}, {"type": "horizontal", "a": "ab"}, {"type": "vertical", "a": "bc"}, {"type": "horizontal", "a": "cd"}, {"type": "vertical", "a": "da"},
                            {"type": "length", "line": "ab", "d": f"${w}"}, {"type": "length", "line": "bc", "d": f"${d}"}]}


def _plate(prefix):
    return {"params": {}, "features": [_rect("s1", prefix + "w", prefix + "d", prefix + "hw", prefix + "hd"), {"id": "plate", "type": "extrude", "sketch": "s1", "outer": ["ab", "bc", "cd", "da"], "depth": f"${prefix}t"}]}


# HIWIN MG blocks and rails (MG series catalogue; the same rows as app/hardware.py, which draws them): block width W and length L; the block's M3 holes, B across and C along (HIWIN's B x C
# pattern as listed by Oyostepper's MGN manual and NJSKT, read 1 Jan 2027); the rail's hole pitch P and counterbore D.
GUIDES = {"MGN9C": (20, 28.9, 15, 10, 20, 6.0), "MGN9H": (20, 39.9, 15, 16, 20, 6.0), "MGN12C": (27, 34.7, 20, 15, 25, 6.0), "MGN12H": (27, 45.4, 20, 20, 25, 6.0), "MGN15C": (32, 42.1, 25, 20, 40, 6.0), "MGN15H": (32, 58.8, 25, 25, 40, 6.0)}
TAP_M3, CLEAR_M3, BORE_M3, SINK_M3 = 2.5, 3.4, 6.5, 3.4          # M3: tap drill (ISO 68-1, 0.5 mm pitch), ISO 273 medium hole, counterbore for an ISO 4762 head (5.5 wide, 3 high)


def guides(sizes, rails):
    """{"x": {...}, "y": {...}}: where the rails and blocks sit and every hole they need, as (x, y) in the plates' own frames. `sizes`: the plates' (bd, yw, yd, xw, xd)."""
    bd, yw, yd, xw, xd = sizes
    out = {}
    for a, run, across, plate in (("x", yw, xd, xw), ("y", bd, yw, yd)):
        W, L, B, C, P, D = GUIDES[rails[a]]
        length = run - 10
        n = max(1, int((length - 1.2 * D) // P) + 1)
        side, reach = across / 2 - W / 2 - (8 if a == "y" else 5), plate / 2 - L / 2 - 2
        out[a] = {"length": length, "side": side, "reach": reach, "B": B, "C": C, "rail": [((i - (n - 1) / 2) * P, sy * side) for sy in (-1, 1) for i in range(n)]}
    for a in "xy":
        g = out[a]
        while True:                                          # on the middle plate one axis's rail holes must miss the other's block holes: move the blocks in until they do
            g["block"] = [(sx * g["reach"] + i * g["C"] / 2, sy * g["side"] + k * g["B"] / 2) for sx in (-1, 1) for sy in (-1, 1) for i in (-1, 1) for k in (-1, 1)]
            if a == "x" or all(math.hypot(-y - u, x - v) >= (BORE_M3 + TAP_M3) / 2 + 1.0 for x, y in g["block"] for u, v in out["x"]["rail"]) or g["reach"] < 20:
                break
            g["reach"] -= 1.0
    for k in ("rail", "block"):
        out["y"][k] = [(-y, x) for x, y in out["y"][k]]      # the Y axis lies along the plates' Y
    return out


def _holes(name, pts, dia, **how):
    """a sketch of equal holes and the cut that makes them"""
    k = {f"{name}{i}": xy for i, xy in enumerate(pts)}
    return [{"id": "s_" + name, "type": "sketch", "plane": "XY", "offset": how.get("offset", 0.0), "points": {c: list(xy) for c, xy in k.items()}, "circles": {"k" + c: [c, dia / 2] for c in k},
             "constraints": [q for c, (x, y) in k.items() for q in ({"type": "fix", "p": c, "x": x, "y": y}, {"type": "radius", "circle": "k" + c, "r": dia / 2})]},
            {"id": name, "type": "hole", "sketch": "s_" + name, "circles": ["k" + c for c in k], **({"depth": how["depth"]} if "depth" in how else {"through": True})}]


def build_design(req, rails=None):
    """`rails`: {"x": block, "y": block}, once they are chosen: the plates then get the holes those need"""
    tx, ty = float(req["x_travel_mm"]), float(req["y_travel_mm"])
    xw = xd = 120.0
    P = {"tx": tx, "ty": ty, "xw": xw, "xd": xd, "xt": 10.0, "yw": "tx + xw + 20", "yd": 140.0, "yt": 12.0, "bw": "yw + 40", "bd": "ty + yd + 20", "bt": float(req.get("_base_thickness_mm", 15.0))}
    for p, (w, d) in (("x", ("xw", "xd")), ("y", ("yw", "yd")), ("b", ("bw", "bd"))):
        P[p + "hw"], P[p + "hd"] = f"{w} / 2", f"{d} / 2"
    F = {"base": _plate("b"), "ycar": _plate("y"), "xcar": _plate("x")}
    if rails:
        yw = tx + xw + 20
        g = guides((ty + 160.0, yw, 140.0, xw, xd), rails)
        sunk = lambda n, pts, t: _holes(n, pts, CLEAR_M3) + _holes(n + "_heads", pts, BORE_M3, offset=t - SINK_M3, depth=SINK_M3 + 1)
        F["base"]["features"] += _holes("y_rail_holes", g["y"]["rail"], TAP_M3)
        F["ycar"]["features"] += sunk("y_block_holes", g["y"]["block"], P["yt"]) + _holes("x_rail_holes", g["x"]["rail"], TAP_M3)
        F["xcar"]["features"] += sunk("x_block_holes", g["x"]["block"], P["xt"])
    return {"name": req.get("name", "xy_stage"), "params": P,
            "parts": {k: {"features": F[k], "material": "aluminium"} for k in ("base", "ycar", "xcar")},
            "joints": [{"name": "ymove", "kind": "prismatic", "parent": "base", "child": "ycar", "origin": [0, 0, "bt"], "axis": [0, 1, 0], "limits": [-ty / 2, ty / 2]},
                       {"name": "xmove", "kind": "prismatic", "parent": "ycar", "child": "xcar", "origin": [0, 0, "yt"], "axis": [1, 0, 0], "limits": [-tx / 2, tx / 2]}]}


def undrilled(design):
    """-> (the same plates without their holes, {plate: [(x, y, z0, depth, radius)]}): a preview cuts all of a plate's holes in one go, several times quicker than feature by feature"""
    parts, holes = {}, {}
    for n, p in design["parts"].items():
        job = p["features"]
        cut = {f["sketch"]: f for f in job["features"] if f["type"] == "hole"}
        parts[n] = {**p, "features": {**job, "features": [f for f in job["features"] if f["type"] != "hole" and f["id"] not in cut]}}
        holes[n] = [(*f["points"][c], f["offset"], cut[f["id"]].get("depth"), r) for f in job["features"] if f["id"] in cut for c, r in f["circles"].values()]
    return {**design, "parts": parts}, holes


def drill(solid, holes):
    from build123d import Cylinder, Pos
    if not holes:
        return solid
    return solid.cut(*(Pos(x, y, z if d is None else z + d / 2) * Cylinder(r, d or 1e3) for x, y, z, d, r in holes))


def _spec(req, axis, motor, lead, pitch, moving_parts, payload, mass_moving, cur):
    from . import vendor as V
    from . import friction_data as FD
    tr = {"kind": "screw", "lead_mm": lead, "pitch_dia_mm": V.trapezoidal_pitch_diameter_mm(8.0, pitch),
          "mu": list(req.get("friction_mu", FD.mu_range(*req.get("screw_nut", ["steel", "bronze", "dry"])))),
          "mu_source": "friction_data.py: steel screw on bronze nut, dry (Shigley 8th ed. / Rothbart via amesweb); give friction_mu or screw_nut to change",
          "rolling_mu": float(req.get("rolling_mu", FD.ROLLING_MU)), "moving_mass_kg": mass_moving}
    f = float(req.get("process_force_n", 0.0))
    ax = [f, 0, 0] if axis == "x" else [0, f, 0]
    half = float(req[f"{axis}_travel_mm"]) / 2
    return {"name": f"{axis}_axis", "joint": f"{axis}move", "profile": {"from": -half, "to": half, "accel": float(req["accel_mm_s2"]), "vmax": float(req["max_speed_mm_s"])},
            "parts": moving_parts, "lumped": [{"part": "xcar", "mass_kg": payload, "point": [0, 0, 0], "rg_mm": 60.0}],
            "loads": [{"part": "xcar", "world_point": [0, 0, 0], "force": ax}] if f else [], "motor": {"name": motor, "current_a": cur}, "transmission": tr}


def stage(job, out, log, **opts):
    from . import design as DS, drives as DR, mates as MT, verify as VF, verbs as VB, vendor as V
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("x_travel_mm", "y_travel_mm", "payload_kg", "max_speed_mm_s", "accel_mm_s2"):
        if k not in req:
            raise BadJob(f"stage: requirements need {k!r}")
    GC.check_requirements("stage", req, positive=("x_travel_mm", "y_travel_mm", "max_speed_mm_s", "accel_mm_s2", "max_plate_deflection_mm"), zero_ok=("payload_kg", "process_force_n", "process_force_height_mm", "resolution_mm", "rolling_mu"),
                          factors=("required_margin", "rail_static_factor"), fractions=("run_current_fraction",))
    unknown = [k for k in req.get("motors", []) if k not in V.PULLOUT]
    if unknown or not req.get("motors", ["x"]):
        raise BadJob(f"stage: motors must be named in the vendor chart table {sorted(V.PULLOUT)}; unknown: {unknown or 'none given'}")
    os.makedirs(out, exist_ok=True)
    design = build_design(req)
    mech, built = DS.build_design(design)
    payload = float(req["payload_kg"])
    m_x, m_y = MT.part_mass_kg(mech, "xcar"), MT.part_mass_kg(mech, "ycar")
    # base plate thickness: smallest of 15, 20, 25, 30 mm whose sag (simply supported on its long edges, see below) is within the limit; the load does not include the base's own weight, so the choice does not depend on it
    from . import materials as MAT0
    E0 = MAT0.MATERIALS["6061_T6"]["E"] * 1000.0
    Fp0 = float(req.get("process_force_n", 0.0))
    res0 = float(req.get("resolution_mm", 0.0))
    dmax0 = float(req.get("max_plate_deflection_mm", res0 if res0 else 0.01))
    bw0, bd0 = 120.0 + float(req["x_travel_mm"]) + 20.0 + 40.0, float(req["y_travel_mm"]) + 140.0 + 20.0
    sp0, wd0 = max(bw0, bd0), min(bw0, bd0)
    W0 = (m_x + m_y + payload) * 9.81 + Fp0
    bt0 = next((t for t in (15.0, 20.0, 25.0, 30.0) if W0 * sp0 ** 3 / (48 * E0 * (wd0 * t ** 3 / 12)) <= dmax0), None)
    if bt0 is None:          # it used to go on with 30 mm and return a design that fails its own record
        raise BadJob(f"stage: even a 30 mm base plate sags more than {dmax0:g} mm between its edges under {W0:.0f} N; shorten the travels, lower the payload or allow more with max_plate_deflection_mm")
    if bt0 != 15.0:
        req = {**req, "_base_thickness_mm": bt0}
        design = build_design(req)
        mech, built = DS.build_design(design)
        m_x, m_y = MT.part_mass_kg(mech, "xcar"), MT.part_mass_kg(mech, "ycar")
    need = float(req.get("required_margin", 1.5))
    motors = req.get("motors", ["17HS19-2004S1", "23HS30-2804S"])
    frac = float(req.get("run_current_fraction", 0.7))
    table, chosen = [], {}
    for axis, parts, mass in (("x", ["xcar"], m_x + payload), ("y", ["ycar", "xcar"], m_x + m_y + payload)):
        best = None
        for mi, motor in enumerate(motors):
            cur = round(frac * V.PULLOUT[motor]["rated_a"], 2)
            cands = []
            for lead, pitch in LEADS:
                spec = _spec(req, axis, motor, lead, pitch, parts, payload, mass, cur)
                try:
                    r = DR.check_drive(mech, spec)
                    row = {"axis": axis, "motor": motor, "lead_mm": lead, "run_current_a": cur, "margin": float(r["margin"]), "within_chart": bool(r.get("within_chart", False)), "rpm_max": r.get("motor_rpm_max"), "spec": spec, "margin_exact": float(r.get("margin_exact", r["margin"]))}
                except Exception as e:
                    row = {"axis": axis, "motor": motor, "lead_mm": lead, "run_current_a": cur, "margin": 0.0, "within_chart": False, "error": str(e)[:100], "spec": spec}
                row["pass"] = bool(row["within_chart"] and row.get("margin_exact", 0.0) >= need)
                table.append(row)
                log("drive_tried", axis=axis, motor=motor, lead=lead, margin=row["margin"], passes=row["pass"])
                cands.append(row)
            ok = [c for c in cands if c["pass"]]
            if ok:
                best = max(ok, key=lambda c: c["margin"])
                break
        if best is None:
            raise BadJob(f"stage: no listed motor and screw drives the {axis} axis at {need}x margin; see the candidate table in stage_candidates.json")
        chosen[axis] = best
        log("axis", axis=axis, motor=best["motor"], lead=best["lead_mm"], margin=round(best["margin"], 2))
    res = float(req.get("resolution_mm", 0.0))
    formulas = []
    for axis, c in chosen.items():
        ppr = V.PULLOUT[c["motor"]]["ppr"]
        formulas.append({"name": f"{axis} step resolution", "expr": f"{c['lead_mm']} / {ppr}", "limit": res if res else 1.0, "op": "<=", "unit": "mm", "source": f"lead / driver pulses per rev ({ppr}, vendor.py); no backlash or lead error included"})
    # frame stiffness: each carriage plate is treated as a simply supported beam between its two guide blocks, centre load (Euler-Bernoulli: d = F L^3 / (48 E I), I = b t^3 / 12).
    # The guide blocks sit at the plate edges (rails are not modelled), so this is an upper bound on the plate's own sag, not the rail or block deflection.
    from . import materials as MAT
    E_mpa = MAT.MATERIALS["6061_T6"]["E"] * 1000.0
    Fp = float(req.get("process_force_n", 0.0))
    dmax = float(req.get("max_plate_deflection_mm", res if res else 0.01))
    P = design["params"]
    plates = (("x", float(P["xd"]), float(P["xw"]), float(P["xt"])), ("y", float(P["yd"]), 120.0 + float(req["x_travel_mm"]) + 20.0, float(P["yt"])))
    for nm, span, width, thick in plates:
        formulas.append({"name": f"{nm} carriage plate sag under the process force", "expr": f"{Fp} * {span} ** 3 / (48 * {E_mpa} * ({width} * {thick} ** 3 / 12))", "limit": dmax, "op": "<=", "unit": "mm",
                         "source": f"simply supported beam, centre load, 6061-T6 E {E_mpa / 1000:g} GPa, span {span:g} mm, width {width:g} mm, thickness {thick:g} mm; plate only, guides and blocks not modelled"})
    # base plate: carries both carriages, the payload and the process force, simply supported along its two long edges (span = the longer side, the conservative choice)
    bw, bd, bt = 120.0 + float(req["x_travel_mm"]) + 20.0 + 40.0, float(req["y_travel_mm"]) + float(P["yd"]) + 20.0, float(P["bt"])   # same expressions as build_design
    span, width = max(bw, bd), min(bw, bd)
    Wb = (m_x + m_y + payload) * 9.81 + Fp
    formulas.append({"name": "base plate sag under carriages, payload and process force", "expr": f"{Wb} * {span} ** 3 / (48 * {E_mpa} * ({width} * {bt} ** 3 / 12))", "limit": dmax, "op": "<=", "unit": "mm",
                     "source": f"simply supported beam, centre load {Wb:.1f} N (weights of both carriages and the payload plus the process force), 6061-T6, span {span:g} mm, width {width:g} mm, thickness {bt:g} mm; the base is assumed supported only at its long edges (a table or frame under it would stiffen it)"})
    # linear guide blocks: two rails with two blocks each on both axes (the rails are not drawn); smallest HIWIN MG block whose static rating covers the load times the chosen factor.
    # Load per block = (weight carried + process force) / 4, no moment (the force's height above the rail is not known here), so this is a screen, not a guide selection.
    fs = float(req.get("rail_static_factor", 2.0))
    rails = {}
    for ax, carried in (("x", (m_x + payload) * 9.81 + Fp), ("y", (m_x + m_y + payload) * 9.81 + Fp)):
        P_blk = carried / 4.0
        Mproc = Fp * float(req.get("process_force_height_mm") or 0.0) / 1000.0
        pick = next((k for k in ("MGN9C", "MGN9H", "MGN12C", "MGN12H", "MGN15C", "MGN15H")
                     if P_blk * fs <= V.RAIL_BLOCKS[k]["C0_kN"] * 1000.0 and Mproc <= 4 * min(V.RAIL_BLOCKS[k]["MP_nm"], V.RAIL_BLOCKS[k]["MR_nm"]) / fs), "MGN15H")
        rails[ax] = pick
        h_mm = req.get("process_force_height_mm")
        if h_mm:
            # process force acting horizontally at h above the rail tops, along the axis (pitch moment on the blocks) or across it (roll): the pair of blocks on one rail shares the moment as a
            # couple over the block spacing, which is unknown here, so the whole moment is compared with the four blocks' summed static pitch/roll ratings (a loose bound, stated)
            for mk, mname in (("MP_nm", "pitch"), ("MR_nm", "roll")):
                M = Fp * float(h_mm) / 1000.0
                lim = 4 * V.RAIL_BLOCKS[pick][mk] / fs
                formulas.append({"name": f"{ax} guide block static {mname} moment ({pick})", "expr": f"{M} / {lim}", "limit": 1.0, "op": "<=", "unit": "",
                                 "source": f"process force {Fp:g} N at {float(h_mm):g} mm above the rail gives {M:.3f} N m, against the four blocks' summed static {mname} rating {V.RAIL_BLOCKS[pick][mk]} N m each (HIWIN G99TE24-2410) divided by the chosen factor {fs:g}; a loose bound (couple over the block spacing not used)"})
        formulas.append({"name": f"{ax} guide block static utilisation ({pick})", "expr": f"{P_blk} * {fs} / {V.RAIL_BLOCKS[pick]['C0_kN'] * 1000.0}", "limit": 1.0, "op": "<=", "unit": "",
                         "source": f"HIWIN {pick} basic static load rating C0 {V.RAIL_BLOCKS[pick]['C0_kN']} kN (catalogue G99TE24-2410) against {P_blk:.1f} N per block (4 blocks) times a chosen static factor {fs:g}; the factor is not from the catalogue, moments and life are not checked"})
    design = build_design(req, rails)                        # the same plates with their holes. The weights above leave the holes out, which is the heavy side
    mech, built = DS.build_design(design)
    man = {"name": design["name"], "revision": "r1", "design": design["name"] + ".design.json", "requirements": [],
           "stages": {"clash": {"n": 9, "allow": [{"a": "base", "b": "ycar", "max_mm3": 0.0, "why": "the Y carriage rides on the base plate (no rails modelled)"}, {"a": "ycar", "b": "xcar", "max_mm3": 0.0, "why": "the X carriage rides on the Y carriage"}]},
                      "drives": [chosen[a]["spec"] for a in ("x", "y")],
                      "thermal": [{"name": f"{a} motor winding at {chosen[a]['run_current_a']} A", "kind": "motor_winding", "motor": chosen[a]["motor"], "current_a": chosen[a]["run_current_a"], "ambient_c": 35} for a in ("x", "y")
                                  if chosen[a]["motor"] in __import__("phlasma.cad.materials", fromlist=["MOTORS"]).MOTORS],
                      "formulas": formulas}}
    json.dump(design, open(os.path.join(out, man["design"]), "w"), indent=1)
    json.dump(man, open(os.path.join(out, design["name"] + ".verify.json"), "w"), indent=1)
    json.dump([{k: v for k, v in r.items() if k != "spec"} for r in table], open(os.path.join(out, "stage_candidates.json"), "w"), indent=1)
    ver = VF.verify({**man, "_dir": out}, os.path.join(out, "verify"), log)
    files = {}
    gd = guides(tuple(float(mech._design_names[k]) for k in ("bd", "yw", "yd", "xw", "xd")), rails)
    what = {"base": f"Tap {len(gd['y']['rail'])} holes M3 for the Y rails.", "ycar": f"{len(gd['y']['block'])} holes {CLEAR_M3:g} mm, counterbored {BORE_M3:g} by {SINK_M3:g} deep, for the Y blocks. Tap {len(gd['x']['rail'])} holes M3 for the X rails.",
            "xcar": f"{len(gd['x']['block'])} holes {CLEAR_M3:g} mm, counterbored {BORE_M3:g} by {SINK_M3:g} deep, for the X blocks."}
    for pn in built:
        nm = mech._design_names
        w, d, t_ = (float(nm[pn[0] + k]) for k in "wdt")
        dims = [DL.size("Width", w, (-w / 2, -d / 2, t_), (w / 2, -d / 2, t_), "bottom"), DL.size("Depth", d, (w / 2, -d / 2, t_), (w / 2, d / 2, t_), "right"), DL.size("Thickness", t_, (-w / 2, -d / 2, 0), (-w / 2, -d / 2, t_), "left")]
        if pn != "xcar":
            a, flip = ("y", True) if pn == "base" else ("x", False)
            sd, pts = gd[a]["side"], sorted(gd[a]["rail"])
            dims.append(DL.size(f"Between {a.upper()} rails", 2 * sd, (-sd, pts[0][1], t_) if flip else (pts[0][0], -sd, t_), (sd, pts[0][1], t_) if flip else (pts[0][0], sd, t_), "top" if flip else "left"))
        f, _ = DL.part(out, pn, built[pn]["solid"], {"base": "Base plate", "ycar": "Y carriage", "xcar": "X carriage"}[pn], dims, info=what[pn] + " Break sharp edges 0.5 mm.", log=log, material="6061_T6", thickness=t_)
        files.update(f)
        names = mech._design_names
        w, d = names[pn[0] + "w"], names[pn[0] + "d"]
        sk = {"points": {"a": [-w / 2, -d / 2], "b": [w / 2, -d / 2], "c": [w / 2, d / 2], "d": [-w / 2, d / 2]}, "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]},
              "constraints": [{"type": "fix", "p": "a", "x": -w / 2, "y": -d / 2}, {"type": "horizontal", "a": "ab"}, {"type": "vertical", "a": "bc"}, {"type": "horizontal", "a": "cd"}, {"type": "vertical", "a": "da"},
                              {"type": "length", "line": "ab", "d": w}, {"type": "length", "line": "bc", "d": d}], "profile": {"outer": ["ab", "bc", "cd", "da"], "thickness_mm": names[pn[0] + "t"]}}
        os.makedirs(os.path.join(out, "cut", pn), exist_ok=True)
        r = VB.sketch(sk, os.path.join(out, "cut", pn), log)
        files[f"{pn}_cut_dxf"] = r["outputs"].get("profile_dxf")
    files.update(_lists(out, chosen, rails, gd, mech._design_names))
    ok = bool(ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"])
    summary = {"requirements": req, "chosen": {a: {k: v for k, v in c.items() if k != "spec"} for a, c in chosen.items()}, "rail_blocks": rails, "masses_kg": {"xcar": round(m_x, 3), "ycar": round(m_y, 3), "payload": payload},
               "verified": ok, "files": files, "verify_outputs": ver["outputs"], "candidates": len(table)}
    json.dump(summary, open(os.path.join(out, "stage.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "stage.json"), "candidates": os.path.join(out, "stage_candidates.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": {"stage_verified": {"pass": ok}}, "metrics": {a: f"{c['motor']} lead {c['lead_mm']} margin {c['margin']:.2f}" for a, c in chosen.items()}}


def _lists(out, chosen, rails, gd, n):
    buy = []
    for a in "xy":
        A, size, c, run = a.upper(), rails[a], chosen[a], gd[a]["length"] + 10
        buy += [DL.item(f"{A} guide rail {size[:-1]}", 2, f"HIWIN {size[:-1]}R, {gd[a]['length']:g} mm long"), DL.item(f"{A} guide block {size}", 4, f"HIWIN {size}", "Two on each rail."),
                DL.item(f"{A} lead screw", 1, f"Tr8, {c['lead_mm']:g} mm lead, about {run + 3:g} mm long"), DL.item(f"{A} lead screw nut", 1, f"Tr8, {c['lead_mm']:g} mm lead, bronze"), DL.item(f"{A} motor", 1, f"{c['motor']}, with a driver set to {c['run_current_a']:g} A"),
                DL.item(f"{A} motor bracket, screw supports and nut bracket", 1, f"for that motor and an 8 mm screw {float(_rise(size)) / 2:g} mm above the plate"), DL.item(f"{A} shaft coupling", 1, "motor shaft to 8 mm"),
                DL.item("Cap screw M3, for the rails", len(gd[a]["rail"]), "M3 x 10, ISO 4762"), DL.item("Cap screw M3, for the blocks", 16, f"M3 x {10 if a == 'x' else 12}, ISO 4762", "Check they stop short of the bottom of the block's holes.")]
    todo = ["Drill and tap the plates after cutting: the cutting files hold the outlines only, the solids and drawings have the holes.", "Drill the plates for the motor brackets, screw supports and nut brackets you buy. Their hole patterns are not in these files.",
            "Fix the Y blocks to the middle plate first, then the X rails on top of it: the rails cover some of the screws.", "Set each pair of rails parallel before you tighten them fully."]
    return DL.lists(out, buy, todo)


def _rise(size):
    return {"MGN9": 10, "MGN12": 13, "MGN15": 16}[size[:-1]]          # height of block and rail together, HIWIN MG catalogue
