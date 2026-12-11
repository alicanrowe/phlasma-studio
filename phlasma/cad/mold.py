"""phlasma cad mold: will a printed multi-part concrete/GFRC mold survive the pour, and can a person build it?

Deterministic, named checks on the mold STLs (one per part, assembled, mm). Nothing is learned; every number is a formula
with a reference, and every limit is in the job so a reviewer can change it.

  pressure   p = rho g h, full liquid head (ACI 347R-14 sec 5.2: vibrated or self-levelling mixes act as a liquid)
  panel      every skin panel as a rectangular plate, edges fixed on the flanges: stress and deflection
             (Roark's Formulas for Stress and Strain 8th ed., table 11.4 case 8, a/b coefficients interpolated).
             Flat plate = conservative: the real skin is curved, which only stiffens it.
  heat       1-D transient conduction through PETG | concrete | PETG with cement hydration heat
             (Schindler and Folliard 2005, ACI 207.2R-based: Hu, tau, beta, alpha_u, Arrhenius maturity). Peak temperature at the
             PETG face vs its heat deflection limit (ASTM D648 0.45 MPa, about 70 C for PETG) and glass transition (80 C).
  fastener   bolt length vs the stack it must clear (flanges + washers + lock washer + nut + 2 threads), and spring-clamp
             jaw opening vs the flange pair, both measured from the STL flanges at every seam.
  reach      every seam inside the core is within arm reach of an opening (95th-percentile adult male arm,
             reach_mm measured from the aperture centre), anthropometry per ANSUR II / DIN 33402.
  fibre      wall gap vs AR glass fibre length: closed poured GFRC wants gap >= gap_per_fibre x fibre length
             (PCI MNL-128 premix, ACI 544.3R) and gap >= 3 x largest aggregate (ACI 304R)."""
import glob, math, os, re
import numpy as np

G = 9.80665
# Roark table 11.4 case 8 (rectangular plate, all edges fixed, uniform load): a/b -> (beta stress at long-edge centre, alpha deflection)
_ROARK = [(1.0, 0.308, 0.0138), (1.2, 0.383, 0.0188), (1.4, 0.436, 0.0226), (1.6, 0.468, 0.0251), (1.8, 0.487, 0.0267), (2.0, 0.497, 0.0277), (99.0, 0.500, 0.0284)]


def _roark(ratio):
    r = [x[0] for x in _ROARK]
    return float(np.interp(ratio, r, [x[1] for x in _ROARK])), float(np.interp(ratio, r, [x[2] for x in _ROARK]))


def load_parts(job):
    import trimesh
    d = job["mold"]
    parts = {}
    for p in sorted(glob.glob(os.path.join(d, "*.stl"))):
        parts[os.path.basename(p).split("_")[0]] = trimesh.load(p)
    return parts


def skin_thickness(mesh, n=2500, seed=1, axis=None, radial_min=0.5, z_max=None):
    """thickness of the sheet at sample points: ray from the surface inward along the normal to the far side.
    axis: optional axis [x, y, z] of a vessel of revolution. With it only the skin is sampled: faces whose normal has a radial
    component above radial_min about that axis. Flange plates, seam faces and floors (normals along the axis or tangential) are not
    the pressure panel (z_max also leaves out a riser collar above the rim), and without this their 6 mm plate thickness sets the 10th percentile of a part whose skin is thicker."""
    import trimesh
    pts, fi = trimesh.sample.sample_surface(mesh, n * (3 if axis is not None else 1), seed=seed)
    if z_max is not None:         # a riser collar above the rim carries a few cm of head, not the pour: not part of the panel
        k0 = pts[:, 2] < z_max
        pts, fi = pts[k0], fi[k0]
    if axis is not None:
        a = np.asarray(axis, float); a /= np.linalg.norm(a)
        c = pts - np.outer(pts @ a, a)
        rad = c / np.maximum(np.linalg.norm(c, axis=1, keepdims=True), 1e-9)
        keep = np.abs((mesh.face_normals[fi] * rad).sum(1)) > radial_min
        if keep.mean() >= 0.2:        # a floor piece has no radial skin: it is measured on all its faces
            pts, fi = pts[keep], fi[keep]
    nr = mesh.face_normals[fi]
    o = pts - nr * 0.05
    hit, ri, _ = mesh.ray.intersects_location(o, -nr, multiple_hits=False)
    return np.linalg.norm(hit - o[ri], axis=1)


def pressure_kpa(job, zmin):
    head = max(0.0, (job["fill_level"] - zmin)) / 1000.0
    return job.get("density", 2100.0) * G * head / 1000.0


def _plate(t, b, a, p_mpa, E):
    """Roark case 8 stress (MPa) and deflection (mm) for a t-thick plate, short side b, long side a, load p (MPa)"""
    beta, alpha = _roark(max(a, b) / min(a, b))
    b = min(a, b)
    return beta * p_mpa * b * b / (t * t), alpha * p_mpa * b ** 4 / (E * t ** 3)


def panel_fix(t, b, a, p_kpa, E=1500.0, allow=10.0, sdef=1.9):
    """smallest change that meets BOTH limits for one panel: the skin thickness alone (stress ~ 1/t^2, deflection ~ 1/t^3,
    found by bisection on the same plate formula), or 0, 1, 2 ribs across the long side (each rib splits the long side, the
    plate keeps its edges fixed, skin unchanged). Returns {'t_needed_mm', 'ribs_needed'}; ribs_needed is None if 2 is not enough."""
    p = p_kpa / 1000.0

    def ok(tt, bb, aa):
        s_, d_ = _plate(tt, bb, aa, p, E)
        return s_ <= allow and d_ <= sdef
    lo, hi = t, t
    while not ok(hi, b, a) and hi < 60.0:
        hi *= 1.1
    if hi >= 60.0:
        t_need = None
    else:
        lo = hi / 1.1 if hi > t else hi
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if ok(mid, b, a) else (mid, hi)
        t_need = math.ceil((hi if hi > t else t) * 100) / 100   # round up: never below the limit
    ribs = next((n for n in (0, 1, 2) if ok(t, b, a / (n + 1))), None)
    return {"t_needed_mm": t_need, "ribs_needed": ribs}


def check_panels(job, parts, log):
    pet = job.get("pet", {})
    E = pet.get("E_MPa", 1500.0); allow = pet.get("allow_MPa", 10.0); sdef = job.get("max_deflection_mm", 1.9)
    rows = {}
    for name, m in parts.items():
        if not re.match(job.get("skin_parts", r"^K?[A-D]\d$"), name):
            continue
        t = skin_thickness(m, axis=job.get("skin_axis"), radial_min=job.get("skin_radial_min", 0.5), z_max=job.get("skin_z_max"))
        t = float(np.percentile(t[t < 12.0], 10)) if (t < 12.0).any() else float(np.percentile(t, 10))   # skin, not flange depth
        ext = sorted(m.extents.tolist())
        zext = m.extents[2]
        # panel = the two largest extents excluding the through-thickness one; height is z, width the larger horizontal
        horiz = sorted(m.extents[:2].tolist(), reverse=True)
        b = min(zext, horiz[0]); a = max(zext, horiz[0])
        p = pressure_kpa(job, float(m.bounds[0][2])) / 1000.0          # MPa
        beta, alpha = _roark(a / b)
        sig = beta * p * b * b / (t * t)
        defl = alpha * p * b ** 4 / (E * t ** 3)
        rows[name] = {"t_mm": round(t, 2), "panel_mm": [round(b), round(a)], "p_kPa": round(p * 1000, 1), "stress_MPa": round(sig, 2), "defl_mm": round(defl, 2)}
    worst_s = max(rows.values(), key=lambda r: r["stress_MPa"]); worst_d = max(rows.values(), key=lambda r: r["defl_mm"])
    bad = [k for k, r in rows.items() if r["stress_MPa"] > allow]
    badd = [k for k, r in rows.items() if r["defl_mm"] > sdef]
    # deflection is gated like stress: the limit is the surface tolerance on the cast face, and a flat fixed-edge plate is the
    # stated model. (It is conservative, since a curved skin stiffens and large-deflection membrane action helps, so a real
    # water-fill test can show margin; that is a calibration, not a reason to waive the limit.) `watch` = within 20% of a limit.
    watch = [k for k, r in rows.items() if k not in bad and k not in badd and (r["stress_MPa"] > 0.8 * allow or r["defl_mm"] > 0.8 * sdef)]
    for k in set(bad) | set(badd):
        r = rows[k]
        r["fix"] = panel_fix(r["t_mm"], *r["panel_mm"], r["p_kPa"], E, allow, sdef)
        r["w_over_t"] = round(r["defl_mm"] / r["t_mm"], 2)   # above 0.5 small-deflection plate theory overstates deflection
    return {"pass": not bad and not badd, "failing": sorted(set(bad) | set(badd)), "failing_stress": bad, "failing_deflection": badd,
            "watch": watch, "limit_stress_MPa": allow, "limit_defl_mm": sdef, "worst_stress_MPa": worst_s["stress_MPa"],
            "worst_defl_mm": worst_d["defl_mm"], "parts": rows, "ref": "ACI 347R-14 5.2 liquid head; Roark 8th ed. table 11.4 case 8"}


def hydration_peak(Tamb=20.0, cement=750.0, wall_mm=19.0, t_pet_mm=6.35, h=8.0, blanket_R=0.0, hrs=30.0,
                   Hu=460e3, tau=14.0, beta=0.9, au=0.85, Ea=40000.0, kc=1.8, Cc=2.1e6, pk=0.2, pC=1270.0 * 1200.0):
    """peak temperature (C) in the concrete and on the PETG face; explicit finite differences, stable by construction."""
    npet, nc = 2, 10
    dx = np.r_[[t_pet_mm / 1e3 / npet] * npet, [wall_mm / 1e3 / nc] * nc, [t_pet_mm / 1e3 / npet] * npet]
    k = np.r_[[pk] * npet, [kc] * nc, [pk] * npet]; C = np.r_[[pC] * npet, [Cc] * nc, [pC] * npet]
    sl = slice(npet, npet + nc)
    cond = 2.0 / (dx[:-1] / k[:-1] + dx[1:] / k[1:])
    dt = 0.9 * 0.5 * float(np.min(C * dx / np.r_[cond[0], cond[:-1] + cond[1:], cond[-1]] ))
    dt = min(dt, 1.0)
    Rout = 1.0 / h + blanket_R
    T = np.full(len(dx), float(Tamb)); te = 0.0; R = 8.314; tr = 293.15
    pk_c = pk_f = Tamb; Q = np.zeros(len(dx))
    steps = int(hrs * 3600 / dt)
    for s in range(steps):
        ae = np.exp(Ea / R * (1 / tr - 1 / (T[sl] + 273.15)))
        te = max(te + float(ae.mean()) * dt / 3600.0, 0.05)
        da = au * math.exp(-(tau / te) ** beta) * beta * (tau / te) ** beta / te / 3600.0
        Q[sl] = Hu * cement * da * ae * dx[sl]
        f = cond * (T[1:] - T[:-1]); net = Q.copy(); net[:-1] += f; net[1:] -= f
        net[0] += (Tamb - T[0]) / Rout; net[-1] += (Tamb - T[-1]) / Rout
        T = T + dt * net / (C * dx)
        if s % 300 == 0:
            pk_c = max(pk_c, float(T[sl].max())); pk_f = max(pk_f, float(T[npet - 1]))
    return pk_c, pk_f


def check_heat(job, log):
    # "pour" is a point [x, y, z] for the geometry check and a dict of pour conditions for this one; "pour_heat" wins and is unambiguous
    h = job.get("pour_heat") or (job["pour"] if isinstance(job.get("pour"), dict) else {})
    lim = job.get("pet", {}).get("hdt_C", 70.0)
    cases = {}
    for label, Ta, R in (("bare, shop at ambient", h.get("ambient_C", 20.0), 0.0),
                         ("wrapped in poly + blanket (R 0.5)", h.get("ambient_C", 20.0), 0.5),
                         ("hot shop 30 C, bare", 30.0, 0.0),
                         ("hot shop 30 C, wrapped", 30.0, 0.5)):
        c, f = hydration_peak(Ta, h.get("cement_kg_m3", 750.0), job.get("wall", 19.0), blanket_R=R)
        cases[label] = {"concrete_peak_C": round(c, 1), "pet_face_peak_C": round(f, 1)}
    worst = max(v["pet_face_peak_C"] for v in cases.values())
    planned = [k for k in cases if ("wrapped" in k) == bool(h.get("wrapped", False))]
    pw = max(cases[k]["pet_face_peak_C"] for k in planned)
    return {"pass": pw < lim - 5.0, "planned_wrapped": bool(h.get("wrapped", False)), "planned_worst_pet_face_C": pw,
            "worst_any_case_C": worst, "limit_C": lim, "cases": cases,
            "ref": "Schindler & Folliard 2005 (ACI 207.2R); PETG HDT ~70 C at 0.45 MPa (ASTM D648), Tg ~80 C"}


def _flange_thickness(parts, rx):
    import trimesh
    from scipy.spatial import cKDTree
    names = [n for n in parts if re.match(rx, n)]
    S = {n: trimesh.sample.sample_surface(parts[n], 8000, seed=2) for n in names}
    T = {n: cKDTree(S[n][0]) for n in names}
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            d, _ = T[b].query(S[a][0]); sel = d < 0.8
            if sel.sum() < 15:
                continue
            pts = S[a][0][sel]; nr = parts[a].face_normals[S[a][1][sel]]
            hit, ri, _ = parts[a].ray.intersects_location(pts - nr * 0.05, -nr, multiple_hits=False)
            if len(ri):
                out.append((a, b, float(np.median(np.linalg.norm(hit - (pts - nr * 0.05)[ri], axis=1)))))
    return out


def check_fasteners(job, parts, log):
    bolt = job.get("bolt", {"len_mm": 25.4, "nut_mm": 5.6, "washer_mm": 1.6, "lock_mm": 1.6, "pitch_mm": 1.27, "threads_past": 2})
    clamp = job.get("clamp", {"jaw_mm": 25.0})
    sh = _flange_thickness(parts, job.get("shell_regex", r"^[A-D]\d$"))
    co = _flange_thickness(parts, job.get("core_regex", r"^K[A-D]\d$"))
    ts = float(np.median([x[2] for x in sh])) if sh else 0.0
    tc = float(np.median([x[2] for x in co])) if co else 0.0
    stack = 2 * ts + bolt["washer_mm"] + bolt["lock_mm"] + bolt["nut_mm"] + bolt["threads_past"] * bolt["pitch_mm"]
    spare = bolt["len_mm"] - stack
    pair_core = 2 * tc
    return {"pass": spare >= 0.0 and pair_core <= clamp["jaw_mm"],
            "shell_flange_mm": round(ts, 2), "core_flange_mm": round(tc, 2),
            "bolt_len_mm": bolt["len_mm"], "bolt_stack_to_clear_mm": round(stack, 1), "bolt_spare_mm": round(spare, 1),
            "shortest_ok_bolt_in": next((l for l in (1.0, 1.25, 1.5, 1.75, 2.0) if l * 25.4 >= stack), None),
            "clamp_pair_mm": round(pair_core, 1), "clamp_jaw_mm": clamp["jaw_mm"],
            "ref": "ASME B18.2.2 (nut and washer heights); 1/4-20 UNC pitch 1.27 mm; two full threads past the nut"}


def check_reach(job, parts, log):
    import trimesh
    from scipy.spatial import cKDTree
    rx = job.get("core_regex", r"^K[A-D]\d$")
    names = [n for n in parts if re.match(rx, n)]
    S = {n: trimesh.sample.sample_surface(parts[n], 20000, seed=3)[0] for n in names}
    T = {n: cKDTree(S[n]) for n in names}
    ap = np.array(job["apertures"], float); reach = job.get("reach_mm", 500.0)
    worst = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            d, _ = T[b].query(S[a]); s = S[a][d < 1.0]
            if len(s) > 30:
                dd = np.min([np.linalg.norm(s - c, axis=1) for c in ap], axis=0)
                worst.append((a + "/" + b, float(dd.max()), float(dd.min())))
    far = sorted(worst, key=lambda x: -x[1])
    out = [x for x in far if x[2] > reach]
    return {"pass": not out, "reach_mm": reach, "seams": len(worst), "farthest_seam_mm": round(far[0][1]) if far else 0,
            "farthest": [(x[0], round(x[1])) for x in far[:5]], "out_of_reach": [x[0] for x in out],
            "ref": "95th-pct male shoulder-to-grip reach about 750 mm, less 250 mm for an aperture the shoulder cannot enter (ANSUR II)"}


def check_fibre(job, log):
    f = job.get("mix", {"fibre_mm": 13.0, "sand_mm": 1.2, "gap_per_fibre": 1.5, "gap_per_aggregate": 3.0})
    gap = job.get("wall", 19.0)
    need = max(f["fibre_mm"] * f["gap_per_fibre"], f["sand_mm"] * f["gap_per_aggregate"])
    longest = gap / f["gap_per_fibre"]
    return {"pass": gap >= f["fibre_mm"], "advisory_short_fibre": gap < need, "gap_mm": gap, "needed_mm": round(need, 1), "longest_fibre_mm": round(longest, 1),
            "ref": "ACI 544.3R, PCI MNL-128 (premix GFRC), ACI 304R (gap >= 3 x aggregate)"}


def mold(job, out, log, **opts):
    """ONE concrete-mold verb. Geometry and structure (moldcheck.py: pour path, leaks, air, draft, undercuts, push-off, bolts,
    hold-down, shrink grip) plus the physics sheet here (panel stress and deflection with the fix per failing panel, hydration
    heat, bolt stack and clamp fit, arm reach if the job lists apertures, fibre vs gap). Same job, one run folder, one report.
    job: {"mold": dir of STLs, "fill_level": mm, "wall": mm, "apertures": [[x,y,z],..] (optional), ...}; "geometry": false skips moldcheck.
    `phlasma cad moldcheck` is kept as an alias for the geometry half."""
    import json
    parts = load_parts(job)
    checks = {"panel": check_panels(job, parts, log), "heat": check_heat(job, log), "fasteners": check_fasteners(job, parts, log)}
    if job.get("apertures"):
        checks["reach"] = check_reach(job, parts, log)
    checks["fibre"] = check_fibre(job, log)
    for k, v in checks.items():
        log(k, "info" if v["pass"] else "warn", ok=v["pass"])
    outputs, metrics = {}, {"parts": len(parts)}
    if job.get("geometry", True):
        from . import moldcheck as G
        g = G.run(job, out, log, **opts)
        clash = sorted(set(g.get("checks", {})) & set(checks))
        if clash:
            raise ValueError(f"moldcheck and mold both produce checks named {clash}")
        checks.update(g.get("checks", {}))
        outputs.update({f"geometry_{k}": v for k, v in (g.get("outputs") or {}).items()})
        metrics["geometry"] = g.get("metrics", {})
    p = os.path.join(out, "mold_physics.json")      # moldcheck keeps mold_report.json (geometry, flags, per-part forces)
    with open(p, "w") as f:
        json.dump({k: v for k, v in checks.items() if k != "mold_ok"}, f, indent=1, default=float)
    outputs["physics_report"] = p
    return {"outputs": outputs, "checks": checks, "metrics": metrics}
