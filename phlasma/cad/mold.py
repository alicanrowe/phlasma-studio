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
PETG_E_MPA = 1500.0     # the one PETG modulus of the mold checks (printed, below the 2.0 to 2.1 GPa of datasheets: safe side for deflection)
# THE plate table of every mold check: rectangular plate, all edges fixed, uniform load, nu 0.3. a/b -> (beta: stress at the long-edge centre, alpha: deflection).
# Source: Roark's Formulas for Stress and Strain, 8th ed., Table 11.4 case 8a. The book was not open when this was written; the values are re-derived
# by a finite-difference solution of the clamped plate in tests/test_mold_gates.py (agreement within 0.5 %).
_ROARK = [(1.0, 0.3078, 0.0138), (1.2, 0.3834, 0.0188), (1.4, 0.4356, 0.0226), (1.6, 0.4680, 0.0251), (1.8, 0.4872, 0.0267), (2.0, 0.4974, 0.0277)]
_ROARK_LONG = (0.5000, 0.0284)     # a/b over 2: the infinite strip, exact (q b^2 / 12, q b^4 / 384 D)


def _roark(ratio):
    if ratio > 2.0:
        return _ROARK_LONG
    r = [x[0] for x in _ROARK]
    return float(np.interp(ratio, r, [x[1] for x in _ROARK])), float(np.interp(ratio, r, [x[2] for x in _ROARK]))


def load_parts(job):
    import trimesh
    d = job["mold"]
    parts = {}
    seal = [k for k, v in job.get("parts", {}).items() if v.get("role") == "seal"]
    for p in sorted(glob.glob(os.path.join(d, "*.stl"))):
        if any(re.search(k, os.path.basename(p)) for k in seal):
            continue                  # cord, clay, tape: stops the pour in moldcheck, carries nothing here
        parts[os.path.basename(p).split("_")[0]] = trimesh.load(p)
    return parts


def skin_samples(mesh, n=2500, seed=1, axis=None, radial_min=0.5, z_max=None):
    """(points, thickness, area_per_sample): the same samples skin_thickness uses, with where they are."""
    import trimesh
    pts, fi = trimesh.sample.sample_surface(mesh, n * (3 if axis is not None else 1), seed=seed)
    area = float(mesh.area) / len(pts)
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
    return pts[ri], np.linalg.norm(hit - o[ri], axis=1), area


def skin_thickness(mesh, n=2500, seed=1, axis=None, radial_min=0.5, z_max=None):
    """thickness of the sheet at sample points: ray from the surface inward along the normal to the far side.
    axis: optional axis [x, y, z] of a vessel of revolution. With it only the skin is sampled: faces whose normal has a radial
    component above radial_min about that axis. Flange plates, seam faces and floors (normals along the axis or tangential) are not
    the pressure panel (z_max also leaves out a riser collar above the rim), and without this their 6 mm plate thickness sets the 10th percentile of a part whose skin is thicker."""
    return skin_samples(mesh, n, seed, axis, radial_min, z_max)[1]


def _clusters(pts, radius):
    """connected components of points closer than radius (single linkage); returns a label per point"""
    from scipy.spatial import cKDTree
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    pr = cKDTree(pts).query_pairs(radius, output_type="ndarray")
    n = len(pts)
    g = coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(n, n))
    return connected_components(g, directed=False)[1]


def thin_patches(pts, t, area, t_skin, frac=0.9, min_area=400.0, link=None, sliver_frac=0.5):
    """Patches of skin thinner than frac * the typical skin that cover at least min_area mm2. A 10th percentile hides a thin strip
    that is under a tenth of the panel (an oblique collar, a chamfer run-out) however long and real it is; this reports it.
    Samples under sliver_frac of the skin are knife-edge at a seam, not a panel, and are ignored. Returns [{area_mm2, t_mm (median of the patch), at}], thinnest first."""
    sel = (t < frac * t_skin) & (t > sliver_frac * t_skin)
    if sel.sum() < 3:
        return []
    P, T = pts[sel], t[sel]
    link = link or 2.5 * math.sqrt(area)
    lab = _clusters(P, link)
    out = []
    for k in np.unique(lab):
        i = lab == k
        if i.sum() * area >= min_area:
            out.append({"area_mm2": round(float(i.sum() * area)), "t_mm": round(float(np.median(T[i])), 2),
                        "at": [round(float(v)) for v in P[i].mean(0)]})
    return sorted(out, key=lambda r: r["t_mm"])


def _flanked_by_skin(pts, t, Q, kind, t_skin, r, c0, near=8.0, far=35.0):
    """A rib is a ridge: on BOTH sides of it, within a few cm, the sheet drops back to skin thickness. A seam flange, a collar or an
    edge taper has skin on one side only (the other side is the part's edge), so it is never credited as a rib."""
    arc = lambda P: ((np.arctan2(P[:, 1], P[:, 0]) - c0 + np.pi) % (2 * np.pi) - np.pi) * r
    aq, zq = arc(Q), Q[:, 2]
    ap, zp = arc(pts), pts[:, 2]
    skin = t < 1.3 * t_skin
    if kind == "v":
        span = (zp > zq.min()) & (zp < zq.max())
        d = ap - np.median(aq)
        half = np.ptp(aq) / 2
    else:
        span = (ap > aq.min()) & (ap < aq.max())
        d = zp - np.median(zq)
        half = np.ptp(zq) / 2
    ok = []
    for sgn in (-1, 1):
        band = span & (sgn * d > half + near) & (sgn * d < half + far)
        ok.append(band.sum() >= 3 and float(np.mean(skin[band])) > 0.7)
    return all(ok)


def find_ribs(mesh, pts, t, t_skin, bounds_margin=15.0, max_width=25.0, max_height=25.0):
    """Ribs seen in the geometry: runs of samples where the sheet is much thicker than the skin (1.6x the skin, at most max_height of rib above it; a 36 mm run is a seam flange wedge, not a rib) that are narrow
    (under max_width) and run most of the panel's height (vertical rib) or width (horizontal rib). Returns (n_vertical, n_horizontal).
    A rib is only counted if it is part of the mesh, so a declared-but-absent rib never helps."""
    hi = (t > 1.6 * t_skin) & (t < t_skin + max_height)
    if hi.sum() < 5:
        return 0, 0
    # edge exclusion: the seam flanges and edge tapers are not ribs. Only z and the arc coordinate are trimmed, never radius
    allp = mesh.vertices
    za, zb = allp[:, 2].min() + bounds_margin, allp[:, 2].max() - bounds_margin
    ang_all = np.arctan2(allp[:, 1], allp[:, 0])
    r_all = float(np.hypot(allp[:, 0], allp[:, 1]).mean())
    c0 = float(np.arctan2(np.sin(ang_all).mean(), np.cos(ang_all).mean()))          # circular mean = the part's centre angle
    rel = lambda a: (a - c0 + np.pi) % (2 * np.pi) - np.pi
    half = float(np.abs(rel(ang_all)).max())
    ang_p = rel(np.arctan2(pts[:, 1], pts[:, 0]))
    inside = (pts[:, 2] > za) & (pts[:, 2] < zb) & (np.abs(ang_p) < half - bounds_margin / r_all)
    P = pts[hi & inside]
    if len(P) < 5:
        return 0, 0
    lab = _clusters(P, 12.0)
    ext = mesh.extents
    found = []          # (kind, z centre, arc centre): both faces of a rib read thick, so one rib shows up twice and is merged
    for k in np.unique(lab):
        Q = P[lab == k]
        dz = np.ptp(Q[:, 2]); ang = np.arctan2(Q[:, 1], Q[:, 0]); r = np.hypot(Q[:, 0], Q[:, 1]).mean()
        da = float(np.ptp(np.unwrap(ang))) * r
        kind = "v" if (dz >= 0.7 * ext[2] and da <= max_width) else "h" if (da >= 0.63 * max(ext[0], ext[1]) and dz <= max_width) else None
        if kind and _flanked_by_skin(pts, t, Q, kind, t_skin, r, c0):
            zc, ac = float(Q[:, 2].mean()), float(np.unwrap(ang).mean()) * r
            if not any(kd == kind and abs(zc - z0) < 15.0 and abs(ac - a0) < 15.0 for kd, z0, a0 in found):
                found.append((kind, zc, ac))
    return sum(1 for f in found if f[0] == "v"), sum(1 for f in found if f[0] == "h")


def pressure_kpa(job, zmin):
    head = max(0.0, (job["fill_level"] - zmin)) / 1000.0
    return job.get("density", 2100.0) * G * head / 1000.0


def _plate(t, b, a, p_mpa, E):
    """Roark case 8 stress (MPa) and deflection (mm) for a t-thick plate, short side b, long side a, load p (MPa)"""
    beta, alpha = _roark(max(a, b) / min(a, b))
    b = min(a, b)
    return beta * p_mpa * b * b / (t * t), alpha * p_mpa * b ** 4 / (E * t ** 3)


def panel_fix(t, b, a, p_kpa, E=PETG_E_MPA, allow=10.0, sdef=1.9):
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
    E = pet.get("E_MPa", PETG_E_MPA); allow = pet.get("allow_MPa", 10.0); sdef = job.get("max_deflection_mm", 1.9)
    rows = {}
    for name, m in parts.items():
        if not re.match(job.get("skin_parts", r"^K?[A-D]\d$"), name):
            continue
        pts, tt, area = skin_samples(m, n=int(job.get("skin_samples", 2500)), axis=job.get("skin_axis"), radial_min=job.get("skin_radial_min", 0.5), z_max=job.get("skin_z_max"))
        t = float(np.percentile(tt[tt < 12.0], 10)) if (tt < 12.0).any() else float(np.percentile(tt, 10))   # skin, not flange depth
        t_skin = t
        patches = thin_patches(pts, tt, area, job.get("skin_nominal_mm") or (float(np.median(tt[tt < 12.0])) if (tt < 12.0).any() else t),
                               frac=job.get("thin_patch_frac", 0.9), min_area=job.get("thin_patch_area_mm2", 400.0))
        if patches:
            t = min(t, patches[0]["t_mm"])     # a real thin strip governs even when it is under a tenth of the panel
        nv, nh = find_ribs(m, pts, tt, t_skin) if job.get("ribs_seen", True) else (0, 0)
        ext = sorted(m.extents.tolist())
        zext = m.extents[2]
        # panel = the two largest extents excluding the through-thickness one; height is z, width the larger horizontal
        horiz = sorted(m.extents[:2].tolist(), reverse=True)
        b = min(zext, horiz[0]); a = max(zext, horiz[0])
        zs, hs = zext / (nh + 1), horiz[0] / (nv + 1)      # ribs split the panel they cross; the edges stay fixed
        b, a = min(zs, hs), max(zs, hs)
        p = pressure_kpa(job, float(m.bounds[0][2])) / 1000.0          # MPa
        beta, alpha = _roark(a / b)
        sig = beta * p * b * b / (t * t)
        defl = alpha * p * b ** 4 / (E * t ** 3)
        rows[name] = {"t_mm": round(t, 2), "panel_mm": [round(b), round(a)], "ribs_seen": [nv, nh], "thin_patches": patches[:3], "p_kPa": round(p * 1000, 1), "stress_MPa": round(sig, 2), "defl_mm": round(defl, 2)}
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
    With "fea": {...} in the job, a panel that fails the flat-plate screen is solved on its real shape (mold_fea.py) and that result decides.
    job: {"mold": dir of STLs, "fill_level": mm, "wall": mm, "apertures": [[x,y,z],..] (optional), ...}; "geometry": false skips moldcheck.
    `phlasma cad moldcheck` is kept as an alias for the geometry half."""
    import json
    parts = load_parts(job)
    panel = check_panels(job, parts, log)
    if job.get("fea") and panel["failing"]:       # the rectangle screen failed: solve those pieces on their real shape, against the same limits
        from . import mold_fea as FE
        rows = FE.run_parts(job, panel["failing"])
        still = FE.judge(rows, job)
        panel.update({"failing_plate_screen": panel["failing"], "fea": rows, "failing": still, "pass": not still})
    checks = {"panel": panel, "heat": check_heat(job, log), "fasteners": check_fasteners(job, parts, log)}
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
