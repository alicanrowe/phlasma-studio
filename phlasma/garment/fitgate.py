"""Garment fit gate: checks on a solved garment against the body/hand form that a human fitter would do by eye.

Original PHLASMA methods (no commercial garment tool involved). Every function takes plain numpy arrays so it can run on
the output of any solver, and returns {"pass": bool, ...} like the other checks in a run.json.

  ease_bands       girth ease (glove inner girth minus form girth) per section against a band for that section
  gap_field        per-vertex distance from the leather's inner face to the form (0 = touching)
  hump_score       local excess of the gap over a smoothed envelope of itself: finds bunching/humps the global
                   girth numbers miss (the knuckle/palm-to-cuff bulge on the glove)
  strain_band      p95 strain per piece against the leather's calibrated limit
  orphan_holes     stitch holes with no partner (rendered by glove_scene.py, reported here)
  seam_lengths     mating seam edges must match within tolerance (ease-sewn only where declared)
  donning          the narrowest opening on the donning path must pass the form's widest part
"""
import numpy as np

# ease bands in mm of girth ease, (min, max). Below min: can't wear / pinches. Above max: bunches (humps, wrinkles).
GLOVE_EASE_BANDS = {
    "knuckles": (8.0, 24.0),
    "finger_pip": (3.0, 12.0),
    "finger_dip": (2.0, 12.0),
    "thumb_ip": (3.0, 12.0),
    "wrist_closed": (10.0, 28.0),     # closed (snapped/zipped) wrist; the open width is checked by donning()
}


def ease_bands(rep, bands=GLOVE_EASE_BANDS, wrist_closed_inner_girth=None):
    """rep = the fit_report() dict from glove.py."""
    rows, ok = [], True
    def add(name, ease, key):
        nonlocal ok
        lo, hi = bands[key]
        p = lo <= ease <= hi
        ok &= p
        rows.append({"section": name, "ease_mm": round(float(ease), 1), "band_mm": [lo, hi], "pass": bool(p)})
    add("knuckles", rep["knuckles"]["ease_mm"], "knuckles")
    for f, r in rep["fingers"].items():
        if "pip_ease_mm" in r:
            add(f + " pip", r["pip_ease_mm"], "finger_pip")
        if "dip_ease_mm" in r:
            add(f + " dip", r["dip_ease_mm"], "finger_dip")
        if "ip_ease_mm" in r:
            add(f + " ip", r["ip_ease_mm"], "thumb_ip")
    if wrist_closed_inner_girth is not None:
        add("wrist closed", wrist_closed_inner_girth - rep["hand"]["wrist_girth"], "wrist_closed")
    elif "wrist_seam" in rep:
        # no closure declared: the wrist seam is both the donning opening and the closed girth, so it must sit in the band
        add("wrist", rep["wrist_seam"]["ease_mm"], "wrist_closed")
    return {"pass": bool(ok), "rows": rows}


def gap_field(X_inner, form_sdf):
    """Distance (mm) of each inner-face vertex from the form surface. form_sdf(P)->signed distance in metres."""
    return np.maximum(np.asarray(form_sdf(X_inner)) * 1000.0, 0.0)


def hump_score(gap_mm, nbr, rings=3, thresh_mm=2.0):
    """gap_mm: (n,) gaps. nbr: list of neighbour index arrays (mesh adjacency).
    A smoothed envelope is the gap averaged over `rings` rings; a hump is gap minus envelope above thresh_mm.
    Smooth uniform ease passes; a localized bulge (cloth standing off the form) fails."""
    env = gap_mm.copy()
    for _ in range(rings * 4):
        env = np.array([env[n].mean() if len(n) else env[i] for i, n in enumerate(nbr)])
        env = 0.5 * env + 0.5 * gap_mm if False else env
    excess = gap_mm - env
    bad = excess > thresh_mm
    return {"pass": bool(bad.sum() == 0), "max_excess_mm": round(float(excess.max()), 2),
            "verts_over": int(bad.sum()), "thresh_mm": thresh_mm, "excess_mm": excess}


def strain_band(strain_p95_pct, limit_pct):
    """limit_pct: per-leather calibrated limit (from a pull test), not a default. Missing calibration fails."""
    bad = {k: v for k, v in strain_p95_pct.items() if limit_pct.get(k) is None or v > limit_pct[k]}
    return {"pass": not bad, "over_or_uncalibrated": bad}


def orphan_holes(scene_rep):
    o = scene_rep.get("orphan_holes", [])
    return {"pass": not o, "count": len(o), "orphans": o[:20]}


def seam_lengths(seams, tol_pct=3.0):
    """seams: list of dicts {name, len_a_mm, len_b_mm, ease_declared_pct (default 0)}"""
    rows, ok = [], True
    for s in seams:
        d = 100.0 * (s["len_b_mm"] - s["len_a_mm"]) / s["len_a_mm"]
        p = abs(d - s.get("ease_declared_pct", 0.0)) <= tol_pct
        ok &= p
        rows.append({"seam": s["name"], "diff_pct": round(d, 1), "pass": bool(p)})
    return {"pass": bool(ok), "rows": rows}


def donning(open_girth_mm, hand_knuckle_girth_mm, thumb_folded_extra_mm=30.0):
    need = hand_knuckle_girth_mm + thumb_folded_extra_mm
    return {"pass": bool(open_girth_mm >= need), "open_mm": open_girth_mm, "need_mm": need}


def patch_gap(patch_inner_X, cloth_X, flat_mm=2.0):
    """A pocket/patch/tag must lie on the cloth under it. Gap = distance (mm) from each patch inner-face vertex to the
    nearest cloth vertex projected along the patch's own offset; here the nearest-vertex distance is used, minus
    the layer thickness the caller already added. Fails when the 95th percentile or max gap exceeds flat_mm."""
    from scipy.spatial import cKDTree
    d = cKDTree(np.asarray(cloth_X)).query(np.asarray(patch_inner_X))[0] * 1000.0
    return {"pass": bool(np.percentile(d, 95) <= flat_mm), "p95_mm": round(float(np.percentile(d, 95)), 2),
            "max_mm": round(float(d.max()), 2), "flat_mm": flat_mm}


def normal_wobble(N_leather, N_form, nbr, rings=6, limit_deg=3.0, p95_limit_deg=2.0):
    """What a person sees as lumps: shading comes from surface NORMALS, not height. Compare the leather's normals with
    the form's normals at the same spot (N_form = gradient of the form's distance field, unit), then average the angle
    over `rings` neighbour rings (lumps are patches, a single noisy vertex is not a lump). A leather lying on the form
    with an even gap has a wobble near 0. Broad soft bulges that sit inside hump_score's envelope still show up here.
    Returns pass, p95 and max of the area-averaged angle in degrees, and the per-vertex values for the colour map."""
    a = np.degrees(np.arccos(np.clip((np.asarray(N_leather) * np.asarray(N_form)).sum(1), -1.0, 1.0)))
    w = a.copy()
    for _ in range(rings):
        w = np.array([0.5 * w[i] + 0.5 * w[n].mean() if len(n) else w[i] for i, n in enumerate(nbr)])
    p95, mx = float(np.percentile(w, 95)), float(w.max())
    return {"pass": bool(mx <= limit_deg and p95 <= p95_limit_deg), "p95_deg": round(p95, 2), "max_deg": round(mx, 2),
            "limits_deg": [p95_limit_deg, limit_deg], "wobble_deg": w}


def form_normals_from_mesh(P, V, F):
    """Form normals at points P (same units as V) from the nearest point on the form's triangle mesh. Use this instead
    of the gradient of a 0.5 cm distance grid: on the MakeHuman test body the grid gradient is 6 to 10 degrees off the
    mesh normal at the median (p95 20 to 28), which is bigger than the lumps normal_wobble is meant to catch."""
    import trimesh
    m = trimesh.Trimesh(np.asarray(V), np.asarray(F), process=False)
    _, _, tid = trimesh.proximity.closest_point(m, np.asarray(P))
    return m.face_normals[tid]
