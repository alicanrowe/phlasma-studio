"""`phlasma cad clamp requirements.json`: plain requirements in, a verified C-clamp out, with no hand edits.

requirements: {"name", "opening_mm": widest workpiece, "throat_mm": depth from the spine to the screw axis, "force_n": clamp force wanted,
               "hand_torque_nm": what a hand can put on the screw, "frame_material": "6061_T6", "a_mm": [lo, hi], "t_mm": [lo, hi]}
Steps, each one a named method with its source:
  1. screw: the smallest ISO coarse thread (M6 to M12) whose proof load (class 8.8, ISO 898-1) is still 1.5x the force the hand torque can make, T = K F d with K = 0.2
     (Shigley 10th ed. eq. 8-27, Table 8-15) and whose torque can make the force wanted.
  2. the frame is a feature tree (features.py): a fully constrained 8-point C outline of arm width `a`, extruded to plate thickness `t`, and a hole for the screw cut in the
     top arm. Dimensions are expressions of the requirements, so the history rebuilds for any (a, t).
  3. free search (optimize.py, differential evolution, seeded) over (a, t) for the least mass with every row of the manifest passing: spine bending (sigma = F/A + M c/I, n >= 2 on yield),
     arm bending, thread stripping in the frame, screw proof, wall beside the hole, and a waterjet web rule. a and t are then rounded UP to 0.5 mm.
  4. verify (verify.py) on the rounded design: clash over the screw travel, the same rows, one sealed record with explain.md.
  5. drawings with datums and feature control frames, STEP files, and the flat cut file (DXF) from the solved sketch.
Simulation only: nothing is built. The screw is a plain rod (no handle, pad or thread form); the thread is modelled at its nominal diameter; the frame is checked statically at the rated
force (no fatigue). The hole's thread strength assumes full engagement over the arm thickness."""
import copy
import json
import math
import os

from ..core.jobs import BadJob
from . import generator_contract as GC

# ISO 261 coarse threads: (name, d mm, pitch mm, tensile stress area mm2, ISO 898-1 / Shigley Table 8-1)
ISO_COARSE = [("M6", 6.0, 1.0, 20.1), ("M8", 8.0, 1.25, 36.6), ("M10", 10.0, 1.5, 58.0), ("M12", 12.0, 1.75, 84.3)]
K_TORQUE = 0.2            # Shigley 10th ed. Table 8-15, "non-plated, black finish": K = 0.30; "zinc-plated" 0.20; "lubricated" 0.18; 0.2 is the commonly used mean value (eq. 8-27)
SP_88 = 600.0             # MPa proof strength, ISO 898-1 class 8.8


def pick_screw(force_n, torque_nm, proof_factor=1.5, fatigue_force_n=None, fatigue_factor=1.5):
    """smallest coarse thread that (a) can make `force_n` from `torque_nm`, T = K F d, and (b) whose proof load is >= proof_factor x the force the hand could make."""
    T = torque_nm * 1000.0
    for name, d, pitch, At in ISO_COARSE:
        f_hand = T / (K_TORQUE * d)
        if f_hand >= force_n and SP_88 * At >= proof_factor * f_hand:
            if fatigue_force_n:          # the fatigue stage would fail a screw the proof test accepts (3000 N on M6 gave Goodman 1.49): skip it here instead
                from .lifecycle import safety_factor
                from .materials import MATERIALS
                half = fatigue_force_n / 2.0 / At
                if safety_factor("goodman", half, half, 129.0, MATERIALS["8.8_steel"]["sut"]) < fatigue_factor:
                    continue
            return {"name": name, "d": d, "pitch": pitch, "At": At, "f_hand_n": f_hand, "proof_n": SP_88 * At}
    raise BadJob(f"clamp: no M6-M12 screw makes {force_n} N from {torque_nm} N m and survives the hand overload at {proof_factor}x proof")


def _frame_features(h_hole_depth="$a"):
    names = ["p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8"]
    pts = {"p1": [0, 0], "p2": [60, 0], "p3": [60, 12], "p4": [12, 12], "p5": [12, 92], "p6": [60, 92], "p7": [60, 104], "p8": [0, 104]}
    lines = {f"l{i + 1}{(i + 1) % 8 + 1}": [names[i], names[(i + 1) % 8]] for i in range(8)}
    L = list(lines)
    cons = [{"type": "fix", "p": "p1", "x": 0, "y": 0},
            {"type": "horizontal", "a": L[0]}, {"type": "vertical", "a": L[1]}, {"type": "horizontal", "a": L[2]}, {"type": "vertical", "a": L[3]},
            {"type": "horizontal", "a": L[4]}, {"type": "vertical", "a": L[5]}, {"type": "horizontal", "a": L[6]}, {"type": "vertical", "a": L[7]},
            {"type": "length", "line": L[0], "d": "$W"}, {"type": "length", "line": L[1], "d": "$a"}, {"type": "length", "line": L[2], "d": "$XS"},
            {"type": "length", "line": L[3], "d": "$O"}, {"type": "length", "line": L[4], "d": "$XS"}, {"type": "length", "line": L[5], "d": "$a"}]
    s1 = {"id": "s1", "type": "sketch", "plane": "XY", "points": pts, "lines": lines, "constraints": cons}
    s2 = {"id": "s2", "type": "sketch", "plane": "XZ", "offset": "-$H", "points": {"o": [0, 0], "c": [48, 6]},
          "circles": {"k": ["c", 3]},
          "constraints": [{"type": "fix", "p": "o", "x": 0, "y": 0}, {"type": "fix", "p": "c", "x": "$XS", "y": "$tz"}, {"type": "radius", "circle": "k", "r": "$rh"}]}
    return {"params": {}, "features": [s1, {"id": "frame", "type": "extrude", "sketch": "s1", "outer": L, "depth": "$t"}, s2,
                                        {"id": "tap", "type": "hole", "sketch": "s2", "circles": ["k"], "depth": h_hole_depth}]}, s1, L


def _handle_rows(req):
    """optional T handle: with `hand_force_n` (the force the user's hand puts at the bar's end, a requirement, no default) the bar's lever arm is Th / F_hand and it must not
    yield in bending at the screw under the hand-torque load. The bar is taken as a plain rod of the screw's diameter in 1018 cold drawn; it is not drawn or built."""
    if not req.get("hand_force_n"):
        return []
    from .materials import MATERIALS
    Fh = float(req["hand_force_n"])
    sy = MATERIALS["1018_cold_drawn"]["sy"]
    rows = []
    if req.get("max_handle_mm"):
        rows.append({"name": "handle bar length for the hand force", "expr": f"Th / {Fh}", "limit": float(req["max_handle_mm"]), "op": "<=", "unit": "mm",
                     "source": f"lever arm = hand torque / hand force ({Fh:g} N, a requirement of the user, no published default used) against the longest bar the user allows"})
    rows.append({"name": "handle bar bending at the screw", "expr": f"{sy} * pi * d ** 3 / 32 / Th", "limit": 1.5, "op": ">=", "unit": "x",
             "source": "round bar of the screw diameter d, bending moment = hand torque, section modulus pi d^3 / 32, 1018 cold drawn yield (materials.py); factor 1.5 chosen"})
    return rows


def build_jobs(req, screw):
    """-> (design json, verify manifest, study json) for the requirements and the chosen screw"""
    from . import fits as FI
    th = FI.thread(screw["d"], screw["pitch"], "g")       # the hole is drawn at the tap drill size D1, the screw at its major diameter: the overlap is the thread engagement, not a plug number
    ff, s1, L = _frame_features()
    mat = req.get("frame_material", "6061_T6")
    sc = {"params": {}, "features": [
        {"id": "s", "type": "sketch", "plane": "XY", "points": {"o": [0, 0], "c": [0, 0]}, "circles": {"k": ["c", 3]},
         "constraints": [{"type": "fix", "p": "o", "x": 0, "y": 0}, {"type": "fix", "p": "c", "x": 0, "y": 0}, {"type": "radius", "circle": "k", "r": "$rd"}]},
        {"id": "rod", "type": "extrude", "sketch": "s", "circles": ["k"], "depth": "$L"}]}
    a_lo, a_hi = req.get("a_mm", [1.5 * screw["d"], 30.0])
    t_lo, t_hi = req.get("t_mm", [2.0 * screw["d"], 40.0])
    design = {
        "name": req.get("name", "c_clamp"),
        "params": {"a": 0.5 * (a_lo + a_hi), "t": 0.5 * (t_lo + t_hi), "O": float(req["opening_mm"]), "T": float(req["throat_mm"]), "d": screw["d"],
                   "F": float(req["force_n"]), "Th": float(req["hand_torque_nm"]) * 1000.0, "At": screw["At"], "Sp": SP_88,
                   "Sy_frame": None, "XS": "a + T", "W": "2*a + T", "H": "O + 2*a", "tz": "t / 2", "rd": "d / 2", "D1": th["D1"], "rh": "D1 / 2",
                   "ring": "pi / 4 * (d ** 2 - D1 ** 2)", "L": "O + a + 25"},
        "parts": {"frame": {"features": ff, "material": mat}, "screw": {"features": sc, "material": "8.8_steel"}},
        "joints": [{"name": "screw_travel", "kind": "prismatic", "parent": "frame", "child": "screw", "origin": ["a + T", "O + a", "t / 2", -90, 0, 0], "axis": [0, 0, 1],
                    "limits": [-(float(req["opening_mm"]) - 1.0), 0.0]}]}
    from .materials import MATERIALS
    design["params"]["Sy_frame"] = MATERIALS[mat]["sy"]
    n_frame = float(req.get("n_frame", 2.0))
    req_open = float(req["opening_mm"])
    man = {
        "name": design["name"], "revision": "r1", "design": f"{design['name']}.design.json",
        "stages": {
            "clash": {"n": 9,
                  "fits": [{"shaft": "screw", "bore": "frame", "axis": 1, "nearest": True, "lo": -(screw["d"] - th["D1"]) / 2 - 0.03, "hi": -(screw["d"] - th["D1"]) / 2 + 0.03,
                            "why": f"tapped hole drawn at the ISO 68-1 tap drill size D1 = {th['D1']:.3f} mm, screw at its {screw['d']} mm major diameter: the radial overlap is the thread depth 0.541 P = {(screw['d'] - th['D1']) / 2:.3f} mm"}],
                  "function": [
                      {"name": "workpiece of the full opening fits under the retracted screw", "kind": "ray_gap", "at": {"screw_travel": 0.0}, "part": "screw", "from": "min", "axis": "y", "to": "frame", "expect": [req_open - 0.05, req_open + 0.05]},
                      {"name": "screw closes to within 1 mm of the lower jaw", "kind": "ray_gap", "at": {"screw_travel": -(req_open - 1.0)}, "part": "screw", "from": "min", "axis": "y", "to": "frame", "expect": [0.95, 1.05]}],
                  "allow": [{"a": "frame", "b": "screw", "max_mm3": "ring * a * 1.1", "why": "the screw is in its tapped hole: the allowed overlap is the thread engagement ring pi/4 (d^2 - D1^2) over the arm thickness a, plus 10 % for the tessellation"}]},
            "section": [
                {"name": "spine bending at rated force", "part": "frame", "axis": "y", "at": "H / 2", "load_n": "F", "arm_mm": "T + a / 2", "bend_about": "v", "material": mat, "required_n": n_frame},
                # the hand can pull harder than the rated force (the screw and its thread are already held to that): the frame must not bend for good when it does
                {"name": "spine at the force the full hand torque makes", "part": "frame", "axis": "y", "at": "H / 2", "load_n": "Th / (0.2 * d)", "arm_mm": "T + a / 2", "bend_about": "v", "material": mat, "required_n": 1.0}],
            "fatigue": [{"name": "clamp screw, 0 to rated force each time it is tightened", "material": "8.8_steel", "area_mm2": screw["At"], "se_corrected_mpa": 129.0, "required_n": 1.5, "criterion": "goodman",
                         "se_source": "ISO class 8.8 bolts M5 to M36, rolled threads, fully corrected endurance strength 129 MPa (Shigley Table 8-17; the 129 MPa for class 8.8 is the value used in Shigley's published solutions manual, read from a search snippet of the Oakland University copy; the textbook table itself was not opened); includes the thread stress concentration",
                         "loads": [{"name": "tighten and release", "max_n": float(req["force_n"]), "min_n": 0.0, "cycles": float(req.get("tighten_cycles", 20000))}]}],
            "formulas": [
                {"name": "top arm bending at rated force", "expr": "Sy_frame * t * a ** 2 / (6 * F * (T - 1))", "limit": n_frame, "op": ">=", "unit": "x",
                 "source": "cantilever from the spine, one arm of width a and thickness t bent in the plane of the C: sigma = M c / I = 6 F (T - 1) / (t a^2) at 1 mm from the spine (the hole's own width left out: it sits at the load, where the moment is zero)"},
                {"name": "top arm at the force the full hand torque makes", "expr": "Sy_frame * t * a ** 2 / (6 * (Th / (0.2 * d)) * (T - 1))", "limit": 1.0, "op": ">=", "unit": "x", "source": "the same cantilever at F = T / (0.2 d): the frame must not bend for good"},
                {"name": "hand torque makes the force wanted", "expr": "Th / (0.2 * d)", "limit": "F", "op": ">=", "as": "Fh", "unit": "N", "source": "Shigley 10th ed. eq. 8-27, T = K F d, K = 0.2"},
                {"name": "screw proof load over the hand-torque force", "expr": "Sp * At / Fh", "limit": 1.5, "op": ">=", "unit": "x", "source": "ISO 898-1 class 8.8 proof strength 600 MPa times the tensile stress area (Shigley Table 8-1)"},
                {"name": "thread stripping in the frame at the hand-torque force", "expr": "0.577 * Sy_frame * 0.5 * pi * d * a / Fh", "limit": 1.5, "op": ">=", "unit": "x",
                 "source": "shear area about 0.5 pi d L_e over the arm thickness; shear yield 0.577 Sy (distortion energy; Shigley ch. 5)"},
                {"name": "wall beside the screw hole", "expr": "(t - d) / 2", "limit": "0.5 * d", "op": ">=", "unit": "mm", "source": "stated design rule of thumb (boss wall at least half the screw diameter), not a standard"},
                {"name": "arm wide enough to cut from plate", "expr": "a", "limit": "t", "op": ">=", "unit": "mm", "source": "waterjet and laser rule used by the sketch verb: no web narrower than the plate thickness"},
                *_handle_rows(req),
                {"name": "screw reaches the full opening", "expr": "L - a", "limit": "O", "op": ">=", "unit": "mm", "source": "geometry: rod length less the arm it passes through"}]},
        "requirements": []}
    study = {"manifest": man["name"] + ".verify.json", "free": {"a": [a_lo, a_hi], "t": [t_lo, t_hi]}, "margin_floor": 1.0, "seed": int(req.get("seed", 0)),
             "max_evaluations": int(req.get("max_evaluations", 120)), "clash_n": 5, "popsize": 6, "polish_rounds": 3, "name": design["name"]}
    return design, man, study, s1, L


def _round_up(x, step=0.5):
    return math.ceil(x / step - 1e-9) * step


def clamp(job, out, log, **opts):
    from . import design as DS, optimize as OP, verify as VF, drawing as DR, verbs as VB
    os.makedirs(out, exist_ok=True)
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("opening_mm", "throat_mm", "force_n", "hand_torque_nm"):
        if k not in req:
            raise BadJob(f"clamp: requirements need {k!r}")
    GC.check_requirements("clamp", req, positive=("opening_mm", "throat_mm", "force_n", "hand_torque_nm", "hand_force_n", "max_handle_mm", "tighten_cycles"), factors=("n_frame",), known=("frame_material", "seed", "max_evaluations",), ranges=("a_mm", "t_mm"))
    screw = pick_screw(float(req["force_n"]), float(req["hand_torque_nm"]), fatigue_force_n=float(req["force_n"]))
    log("screw", **screw)
    design, man, study, s1, L = build_jobs(req, screw)
    dp, mp = (os.path.join(out, man["design"]), os.path.join(out, study["manifest"]))
    json.dump(design, open(dp, "w"), indent=1)
    json.dump(man, open(mp, "w"), indent=1)
    sr = OP.free_search({**study, "_dir": out}, os.path.join(out, "search"), log)
    opt = sr["metrics"]["optimum"]
    if not sr["checks"]["feasible_optimum"]["pass"]:          # it used to go on and return a frame that fails its own record
        low = [r["name"] for r in json.load(open(sr["outputs"]["json"]))["rows"] if r["margin"] < r["required"] or not r["ok"]]
        raise BadJob(f"clamp: no frame with arm a {study['free']['a']} mm and thickness t {study['free']['t']} mm passes; at the nearest point these fail: {'; '.join(low[:4]) or 'see search/optimize_free.md'}. "
                     "Widen a_mm or t_mm, or lower the force or the throat")
    a, t = _round_up(opt["a"]), _round_up(opt["t"])
    man["params"] = {"a": a, "t": t}          # the rounded values go in the manifest, so the record is of the part that would be cut
    json.dump(man, open(mp, "w"), indent=1)
    ver = VF.verify({**man, "_dir": out}, os.path.join(out, "verify"), log)
    mech, built = DS.build_design(design, man["params"])
    names = mech._design_names
    files = {}
    from build123d import export_step
    for pn in ("frame", "screw"):
        export_step(built[pn]["solid"], os.path.join(out, f"{pn}.step"))
        files[f"{pn}_step"] = os.path.join(out, f"{pn}.step")
    d1 = names["D1"]          # the frame's hole is drawn at the tap drill size, not the screw's major diameter: asking for d left the position callout off the sheet
    G_frame = {"datums": {"A": "-z", "B": "-x"},
               "holes": [{"d_min": d1 - 0.01, "d_max": d1 + 0.01, "size_tol": [0.0, 0.2], "modifier": "MMC", "position": 0.3, "datums": ["A", "B"]}],
               "faces": [{"face": "-z", "flatness": 0.1}, {"face": "+z", "parallelism": 0.2, "datum": "A"}]}
    G_screw = {"datums": {"A": "-z"}, "faces": [{"face": "+z", "parallelism": 0.1, "datum": "A"}]}
    sheets = {}
    for pn, G in (("frame", G_frame), ("screw", G_screw)):
        svg, dxf = os.path.join(out, f"{pn}.svg"), os.path.join(out, f"{pn}.dxf")
        try:
            sheets[pn] = DR.sheet(built[pn]["solid"], f"{design['name']} {pn} ({screw['name']}, a {a} t {t})", svg, dxf, gdt=G)
            files[f"{pn}_drawing"] = svg
        except Exception as e:                 # a drawing failure is reported, not hidden
            sheets[pn] = {"error": str(e)[:200]}
    sk = {"params": {k: names[k] for k in ("a", "t", "O", "T", "W", "XS", "H")}, "points": s1["points"], "lines": s1["lines"], "constraints": s1["constraints"],
          "profile": {"outer": L, "thickness_mm": t}}
    os.makedirs(os.path.join(out, "cut"), exist_ok=True)
    skr = VB.sketch(sk, os.path.join(out, "cut"), log)
    files.update({f"cut_{k}": v for k, v in skr["outputs"].items() if k.startswith("profile")})
    rows = ver["metrics"] if isinstance(ver.get("metrics"), dict) else {}
    ok = bool(ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"] and skr["checks"]["sketch"]["pass"])
    summary = {"requirements": req, "screw": screw, "search": sr["metrics"], "rounded": {"a": a, "t": t}, "frame_mass_kg": round(OP.part_mass_kg(mech, None), 4),
               "verified": ok, "drawings": {k: ({"holes": len(v.get("holes", []))} if "error" not in v else v) for k, v in sheets.items()}, "files": files, "verify_outputs": ver["outputs"]}
    json.dump(summary, open(os.path.join(out, "clamp.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "clamp.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": {"clamp_verified": {"pass": ok}, "search_feasible": sr["checks"]["feasible_optimum"], "cut_sketch_fully_constrained": skr["checks"]["sketch"],
                       "drawings_written": {"pass": not any("error" in v for v in sheets.values()), "errors": {k: v["error"] for k, v in sheets.items() if "error" in v}}},
            "metrics": {"screw": screw["name"], "a_mm": a, "t_mm": t, "mass_kg": summary["frame_mass_kg"], "evaluations": sr["metrics"]["evaluations"]}}
