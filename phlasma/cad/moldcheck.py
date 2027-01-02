"""phlasma cad moldcheck: will a multi-part concrete (GFRC) mold pour, hold, and let the casting out? Deterministic checks, each with a
named method. No model in the loop. Run it on the mold files (one closed STL per part, assembled, named `..._pull_<deg>_deg`).

Geometry (voxel method, after the parity ray fill of Nooruddin & Turk 2003, "Simplification and repair of polygonal models
using volumetric techniques"; distance-transform wall thickness after Hildebrand & Rueegsegger 1997):
  hygiene, interference, pour_path, leak, floods, unfilled, air_trap, undercut / low_draft (draft angle against the pull
  direction, the usual injection-mold definition), thin_wall.
Physics (closed form, each cited):
  form_pressure     fluid pressure p = rho g h for flowable premix (ACI 347R-14 s.5, fluid limit; GFRC premix is poured and
                    vibrated, so the fluid assumption is the safe one). Sums to the push-off along every part's pull and the core uplift.
  seals             job "parts" role "seal": gasket cord, clay or tape as solids of their own. They close the seams for the fill and are left out of every
                    other check. A seam that is open in the STLs and has no seal part still leaks, and fails.
  shell_plate       a mold wall between bolts, as a rectangular plate with fixed edges under uniform pressure (Roark's Formulas
                    for Stress and Strain 8th ed., Table 11.4 case 8a, long-side coefficients), max deflection and stress.
  bolts_missing     the bolts counted for a piece are not drilled in its STL (through holes from the Euler characteristic).
  bracing           job "braced_groups": ["core"]: a piece of that group is held by the neighbours the pressure pushes it into, so it needs no
                    bolts if the contact bearing stress x safety stays under braced_bearing_mpa. Without the key every piece needs bolts.
  bolt_pullout      the pieces' push-off against the 1/4-20 joints (printed-thread pull-out strength is an input, to be
                    calibrated by one pull test).
  holddown          2x bridge bending (simple beam, centre load), rod tension on the tensile stress area (ASME B1.1), washer bearing
                    perpendicular to grain (NDS 2018 table 4A, SPF No.2 Fc_perp = 425 psi), end distance of the rod hole (NDS 12.5.1);
                    then the rest of the loop in mold_gates.py: rod yield, preload, bench member, cap, rod length and holes from the model.
  load path         every piece that carries the rod preload is in the FEA of the stack (job "load_path", cad mold_fea), and no post, plate or bolt stands on air.
  joints, bolts, clearance, pull features: mold_gates.py (its docstring lists the job keys).
  shrink_grip       drying/autogenous shrinkage restrained by the core: hoop stress sigma = phi E_eff eps (PCI MNL-128 GFRC
                    shrinkage 0.05 to 0.10 %, ACI 209R creep reduction), thin ring interface pressure p = sigma t / r, demold force
                    F = mu p A. A model for ranking the pieces and setting the demold window, not a prediction: calibrate it with
                    one pull test on a cast sample.
  release           demold force needed along the pull = mu_release * (grip pressure) * area; mu from the release agent (input).

job: {"mold": "folder of STL" , "units": "mm", "up": "z", "wall": 19.0, "pour": [x, y, z], "fill_level": z, "rim": z,
      "density": 2100, "min_draft": 1.0, "groups": {"core": "^K[A-D]\\\\d"}, "parts": {regex: {"role", "pull"}},
      "physics": {see DEFAULTS}, "res": 3.0, "braced_groups"?: ["core"], "count_holes"?: true}
"""
import math
import os
import re

import numpy as np

from . import mold_gates as MG
from .mold import PETG_E_MPA, _roark, skin_thickness

G = 9.81

DEFAULTS = {
    "print_E_mpa": PETG_E_MPA,      # one value for every mold check (mold.py); job "pet": {"E_MPa"} changes it everywhere
    "print_flex_mpa": 50.0,         # PETG flexural strength
    "shell_span_mm": 120.0,         # unsupported span between bolts / ribs, long side
    "shell_span_short_mm": 60.0,
    "thread_pullout_n": 450.0,      # one 1/4-20 bolt in a printed boss, to calibrate with one pull test
    "bolts_per_piece": {"shell": 3, "core": 2, "base": 6},
    "safety": 2.0,
    "braced_bearing_mpa": 10.0,     # MY CHOICE: the panel stress limit of mold.py, a fifth of the PETG flexural strength
    "gfrc_E_mpa": 10000.0,          # young concrete, 1 day
    "shrink_strain": 0.0005,        # 0.05 % in the first days (PCI MNL-128 lower end)
    "restraint": 0.3,               # fraction of the free shrinkage the mold prevents
    "gfrc_tensile_early_mpa": 1.5,  # early-age flexural/tensile crack limit
    "shrink_margin": 1.25,          # MY CHOICE: every input above is assumed, so equality is not a pass
    "mu_release": 0.35,             # printed PETG sealed with XTC-3D and wax / Formcoat
    "rods": {"count": 2, "d_mm": 9.525, "area_mm2": 50.0, "fy_mpa": 250.0, "x_mm": 380.0, "parts": "(?i)_rod", "nut_mm": 8.6, "pitch_mm": 1.5875, "threads_past": 2},
    "bridge": {"b_mm": 38.0, "h_mm": 140.0, "length_mm": 820.0, "span_mm": 760.0, "E_mpa": 9000.0, "fb_mpa": 9.0},
    "washer": {"od_mm": 25.4, "id_mm": 9.9, "fc_perp_mpa": 2.93},
}


# a flag of one of these kinds fails the mold; the rest are warnings
BLOCKING = {"hygiene", "interference", "no_pour_path", "leak", "floods", "unfilled", "air_trap", "undercut", "shell_stress", "bolt_pullout", "bolts_missing",
            "holddown_bearing", "holddown_end_distance", "holddown_bridge", "shrink_crack", "holddown_no_core", "holddown_rod", "holddown_rod_length", "holddown_rod_hole",
            "holddown_preload", "holddown_unchecked", "holddown_bench", "holddown_cap", "bolt_room", "unfastened_pair", "no_clearance", "joint_lift", "pull_feature", "puller", "demold_order", "fea_missing_part", "fea_stack", "air_gap",
            "holddown_tie", "holddown_float", "bolt_torque"}


def _deep(d, u):
    out = dict(d)
    for k, v in (u or {}).items():
        out[k] = _deep(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


# ------------------------------------------------------------------ closed-form physics
def form_pressure(rho, depth_m):
    return rho * G * np.clip(depth_m, 0, None)               # Pa


def plate_fixed_uniform(p_mpa, a_mm, b_mm, t_mm, E_mpa):
    """Roark Table 11.4 case 8a (rectangle, all edges fixed, uniform pressure). a long side, b short side, t thick.
    sigma_max = beta q b^2 / t^2 at the middle of the long edge, y_max = alpha q b^4 / (E t^3). Coefficients: the one table in mold.py."""
    beta, alpha = _roark(a_mm / b_mm)
    return {"stress_mpa": beta * p_mpa * b_mm ** 2 / t_mm ** 2, "deflection_mm": alpha * p_mpa * b_mm ** 4 / (E_mpa * t_mm ** 3)}


def beam_centre(P, L, E, b, h):
    I = b * h ** 3 / 12.0
    return {"moment_nmm": P * L / 4.0, "stress_mpa": (P * L / 4.0) / (b * h * h / 6.0), "deflection_mm": P * L ** 3 / (48 * E * I)}


def thickness_of(mesh, wet_area_mm2):
    """a printed piece's mean wall: volume over (wet face + the same area on the back). Reports if the part is solid."""
    return abs(mesh.volume) / max(wet_area_mm2, 1.0)


def skin_of(mesh, axis=None, z_max=None):
    """the skin measured as mold.py does: 10th percentile of the sheet thickness, flange depth (12 mm and up) left out."""
    t = skin_thickness(mesh, axis=axis, z_max=z_max if z_max is not None and mesh.bounds[0][2] < z_max - 1 else None)
    if not len(t):
        return None
    return float(np.percentile(t[t < 12.0], 10)) if (t < 12.0).any() else float(np.percentile(t, 10))


def shrink_grip(E, eps, phi, t_mm, r_mm, mu, area_mm2):
    sigma = phi * E * eps                                    # MPa hoop stress held by the mold
    p = sigma * t_mm / r_mm                                  # thin ring interface pressure, MPa
    return {"hoop_mpa": sigma, "interface_mpa": p, "demold_n": mu * p * area_mm2}


# ------------------------------------------------------------------ geometry
def _largest_enclosed(thin, outside):
    from scipy import ndimage
    lab, n = ndimage.label(thin & ~outside)
    if not n:
        return np.zeros_like(thin)
    sz = np.bincount(lab.ravel()); sz[0] = 0
    return lab == sz.argmax()


def bolt_holes(mesh):
    """through holes in a closed solid, from the Euler characteristic (each hole adds one to the genus)."""
    return int(round(mesh.body_count - mesh.euler_number / 2.0))


def bracing(mesh, force, others, gap=0.4, n=6000):
    """how a piece is held against a net force by the pieces it is pushed INTO: contact area facing the force (mm2, projected on it) and the mean
    bearing stress (MPa). others: the neighbouring meshes. Contact = surface samples within gap mm of a neighbour whose face looks back at it."""
    import trimesh
    F = float(np.linalg.norm(force))
    if F < 1e-6 or not others:
        return {"area_mm2": 0.0, "bearing_mpa": float("inf")}
    pts, fi = trimesh.sample.sample_surface(mesh, n, seed=5)
    nrm = mesh.face_normals[fi]
    cosf = nrm @ (np.asarray(force, float) / F)
    k = cosf > 0.3                                           # MY CHOICE: faces within about 70 degrees of the push
    pts, nrm, cosf = pts[k], nrm[k], cosf[k]
    hit = np.zeros(len(pts), bool)
    for m in others:
        near = np.all((pts > m.bounds[0] - 1) & (pts < m.bounds[1] + 1), 1) & ~hit
        if near.any():
            i = np.nonzero(near)[0]
            _, d, tri = trimesh.proximity.closest_point(m, pts[i])
            hit[i] = (d < gap) & ((nrm[i] * m.face_normals[tri]).sum(1) < -0.9)
    area = float(cosf[hit].sum()) * float(mesh.area) / n
    return {"area_mm2": round(area), "bearing_mpa": F / area if area > 0 else float("inf")}


def _push(m, grid, cast, res, h, rho):
    """(force N, moment N mm about the origin) of the pour on one body"""
    ms = m if m.edges_unique_length.max() <= 6 * res else m.subdivide_to_size(max_edge=6 * res, max_iter=8)
    c, n, A = ms.triangles_center, ms.face_normals, ms.area_faces
    i = np.floor((c + n * 0.75 * res - grid.lo) / res).astype(int)
    ok = np.all((i >= 0) & (i < grid.n), 1)
    wet = np.zeros(len(c), bool)
    wet[ok] = cast[i[ok, 2], i[ok, 1], i[ok, 0]]
    F = -n[wet] * (form_pressure(rho, (h - c[wet, 2]) / 1000.0) * A[wet] / 1e6)[:, None]
    return F.sum(0), np.cross(c[wet], F).sum(0)


def analyse(job, log=lambda *a, **k: None, keep=None):
    """keep: an optional dict that receives the voxel fill (cast, solid, grid, izh) for pour_fill.py, and
    stops there (no draft, thickness or force work)."""
    import trimesh
    from scipy import ndimage
    from .assemble import _voxel as vx
    P = _deep(DEFAULTS, job.get("physics"))
    if "E_MPa" in job.get("pet", {}):
        P["print_E_mpa"] = float(job["pet"]["E_MPa"])
    units, up = job.get("units", "mm"), job.get("up", "z")
    sp = job.get("parts", {})
    wall = float(job.get("wall", 19.0))
    res = float(job.get("res", 3.0))
    min_draft = float(job.get("min_draft", 1.0))
    rho = float(job.get("density", 2100))
    h, rim = job.get("fill_level"), job.get("rim")
    parts = vx.load_parts(job["mold"], units)
    vx.to_z_up(parts, up)
    names = [n for n in parts if vx.role_of(n, sp) != "ignore"]
    flags, rep = [], {"parts": {}, "res_mm": res, "physics_inputs": P}

    def flag(kind, where, msg, **kw):
        flags.append({"kind": kind, "where": where, "msg": msg, **kw})

    # voxel solid from the printed mold parts only (hold-down hardware is not mold)
    mold_names = [n for n in names if vx.role_of(n, sp) not in ("hardware",)]
    lo = np.min([parts[n].bounds[0] for n in mold_names], 0)
    hi = np.max([parts[n].bounds[1] for n in mold_names], 0)
    grid = vx.Grid(lo, hi, res, pad=max(3 * res, 2 * wall))
    nz, ny, nx = grid.n[2], grid.n[1], grid.n[0]
    solid = np.zeros((nz, ny, nx), bool)
    for n in mold_names:
        m = parts[n]
        ok = m.is_watertight and m.is_winding_consistent and m.volume > 0
        rep["parts"][n] = {"closed_solid": bool(ok), "volume_cm3": round(float(abs(m.volume)) / 1000, 1)}
        if not ok:
            flag("hygiene", n, "not a closed, outward-wound solid")
            continue
        occ, _ = vx.rasterize(m, grid)
        solid |= occ
    # what the builder puts in the seams (cord, clay, tape) is a part of its own with role "seal": it stops the pour, it is not a mold piece
    seals = [n for n in mold_names if vx.role_of(n, sp) == "seal"]
    mold_names = [n for n in mold_names if n not in seals]
    if seals:
        rep["seals"] = {"count": len(seals), "volume_cm3": round(sum(rep["parts"][n]["volume_cm3"] for n in seals), 1), "not_closed": [n for n in seals if not rep["parts"][n]["closed_solid"]]}
        for n in seals:
            rep["parts"].pop(n)
    empty = ~solid
    r_big = 0.75 * wall
    de = ndimage.distance_transform_edt(empty, sampling=res)
    big = (ndimage.distance_transform_edt(~(de > r_big), sampling=res) <= r_big + 0.5 * res) & empty
    thin = empty & ~big
    lab, _ = ndimage.label(big)
    border = np.unique(np.concatenate([lab[0].ravel(), lab[-1].ravel(), lab[:, 0].ravel(), lab[:, -1].ravel(), lab[:, :, 0].ravel(), lab[:, :, -1].ravel()]))
    outside = np.isin(lab, border[border > 0]); del lab, de
    cavity = _largest_enclosed(thin, outside)
    # gravity fill from the pour point (leaks and the pour path)
    pour = job.get("pour")
    fill = None
    izh = int(np.floor((h - grid.lo[2]) / res - 0.5))
    ix, iy = int((pour[0] - grid.lo[0]) / res), int((pour[1] - grid.lo[1]) / res)
    iz = min(int((pour[2] - grid.lo[2]) / res), nz - 1)
    while iz > 0 and empty[iz - 1, iy, ix]:
        iz -= 1
    if iz > izh:
        flag("no_pour_path", "pour", f"the pour lands at z {grid.z_of(iz):.0f}, above the fill level {h}: nothing reaches the cavity")
    else:
        low = big.copy(); low[izh + 1:] = False
        lab, _ = ndimage.label(low)
        sides = np.concatenate([lab[0].ravel(), lab[:, 0].ravel(), lab[:, -1].ravel(), lab[:, :, 0].ravel(), lab[:, :, -1].ravel()])
        out_low = np.isin(lab, np.unique(sides[sides > 0])); del lab, low
        below = empty & ~out_low; below[izh + 1:] = False
        if out_low[iz, iy, ix] or not below[iz, iy, ix]:
            flag("no_pour_path", "pour", "the pour lands on a surface open to the outside and spills off")
        else:
            lab, _ = ndimage.label(below)
            fill = lab == lab[iz, iy, ix]; del lab
            if not (fill & cavity).any():
                flag("no_pour_path", "pour", "the pour never reaches the wall cavity"); fill = None
            else:
                edge = ndimage.binary_dilation(fill) & out_low
                if edge.any():
                    ev = np.argwhere(edge)
                    at = [[round(float(grid.lo[0] + (i[2] + 0.5) * res), 1), round(float(grid.lo[1] + (i[1] + 0.5) * res), 1), round(float(grid.lo[2] + (i[0] + 0.5) * res), 1)] for i in ev[:: max(1, len(ev) // 5)][:5]]
                    flag("leak", "cavity", f"the pour runs out below the fill level ({int(edge.sum())} voxels), first at {at[0]} mm", at_mm=at)
                bigfill = fill & big
                if bigfill.sum() > 0.05 * max(1, (fill & thin).sum()):
                    flag("floods", "cavity", f"the pour also fills {bigfill.sum() * res ** 3 / 1000:.0f} cm3 of non-wall space")
                un = ndimage.binary_opening(cavity & ~fill & (np.arange(nz)[:, None, None] <= izh))
                if un.sum() * res ** 3 > 2000:
                    flag("unfilled", "cavity", f"{un.sum() * res ** 3 / 1000:.0f} cm3 of wall cavity the pour does not reach")
    cast = fill if fill is not None else cavity
    if keep is not None:
        keep.update({"cast": cast, "solid": solid, "grid": grid, "izh": izh, "poured": fill is not None})
        return rep
    izr = int(np.floor((rim - grid.lo[2]) / res - 0.5)) if rim is not None else nz
    rep["cast_l_below_rim"] = round(float(cast[:izr + 1].sum()) * res ** 3 / 1e6, 2)
    rep["cast_kg"] = round(rep["cast_l_below_rim"] * rho / 1000, 1)
    # air: a voxel vents if it can move sideways in its layer to a voxel whose upper neighbour vents
    if fill is not None:
        vent = np.zeros_like(fill); vent[izh] = fill[izh]
        for k in range(izh - 1, -1, -1):
            layer = fill[k]
            if not layer.any():
                continue
            seeds = layer & vent[k + 1]
            if seeds.any():
                lab2, _ = ndimage.label(layer)
                ids = np.unique(lab2[seeds]); vent[k] = np.isin(lab2, ids[ids > 0])
        trap = ndimage.binary_opening(fill & ~vent)
        if trap.sum() * res ** 3 > 200:
            lab3, n3 = ndimage.label(trap)
            sizes = ndimage.sum(trap, lab3, range(1, n3 + 1)) * res ** 3 / 1000
            coms = ndimage.center_of_mass(trap, lab3, range(1, n3 + 1))
            for k in np.argsort(sizes)[::-1][:5]:
                zz, yy, xx = coms[k]
                p = grid.lo + (np.array([xx, yy, zz]) + 0.5) * res
                flag("air_trap", "cavity", f"{sizes[k]:.1f} cm3 of air cannot rise to the free surface", at_mm=[round(float(v), 1) for v in p])
    # wall thickness: where it is thinner than the design limit in two-sided places, and where the minimum is
    d = ndimage.distance_transform_edt(cast, sampling=res)
    ridge = cast & (d >= ndimage.maximum_filter(d, size=3) - 1e-6) & (d >= res - 1e-6)
    t = 2 * d[ridge]
    rep["wall_mm"] = {q: round(float(np.percentile(t, q)), 1) for q in (1, 5, 50, 95)}
    rep["wall_floor_mm"] = round(float(t.min()), 1)
    # thin spots: ridge voxels under 0.6 x wall, grouped; the floor relief (logo, feet, below z_floor) is intended and listed apart
    thin_r = ridge & (2 * d < 0.6 * wall)
    lab4, n4 = ndimage.label(ndimage.binary_dilation(thin_r) & cast)
    spots = []
    for k, (sz, com) in enumerate(zip(ndimage.sum(thin_r, lab4, range(1, n4 + 1)), ndimage.center_of_mass(thin_r, lab4, range(1, n4 + 1)))):
        if sz < 3:
            continue
        zz, yy, xx = com
        p_ = grid.lo + (np.array([xx, yy, zz]) + 0.5) * res
        loc = lab4 == k + 1
        spots.append({"voxels": int(sz), "at_mm": [round(float(v), 1) for v in p_], "angle_deg": round(math.degrees(math.atan2(p_[1], p_[0])) % 360, 1),
                      "r_mm": round(float(math.hypot(p_[0], p_[1])), 1), "min_wall_mm": round(float(2 * d[loc & ridge].min()), 1)})
    rep["thin_spots"] = sorted(spots, key=lambda x: -x["voxels"])[:12]
    for sp_ in rep["thin_spots"]:
        if sp_["at_mm"][2] > float(job.get("floor_relief_z", -415)):
            flag("thin_wall", "cast", f"cast is {sp_['min_wall_mm']} mm thick near {sp_['at_mm']} ({sp_['angle_deg']} deg, r {sp_['r_mm']}); design wall {wall}", **sp_)

    # per part: wet face, form pressure force, draft/undercut, piece thickness
    groups = job.get("groups", {})
    gforce = {g: np.zeros(3) for g in groups}
    force, moment, pulls = {}, {}, {}
    over = trimesh.util.concatenate([parts[n] for n in seals if rep["seals"]["not_closed"].count(n) == 0]) if seals else None
    bears = {n: next((p for p in mold_names if re.search(vx.cfg_of(n, sp).get("on", "^$"), p)), None) for n in seals}        # a soft insert or sleeve hands the pour on to the piece it sits in
    for n in mold_names + [n for n in seals if bears[n]]:
        m = parts[n]
        if n in seals:
            f, t = _push(m, grid, cast, res, h, rho)
            own = bears[n]
            force[own], moment[own] = force.get(own, np.zeros(3)) + f, moment.get(own, np.zeros(3)) + t
            rep["parts"][own]["force_n"] = [round(float(v), 1) for v in force[own]]
            if own in pulls:
                rep["parts"][own]["push_off_n"] = round(max(0.0, float(np.dot(force[own], pulls[own]))), 1)
            for g, pat in groups.items():
                if re.search(pat, own):
                    gforce[g] += f
            continue
        if not rep["parts"][n]["closed_solid"]:
            continue
        ms = m if m.edges_unique_length.max() <= 6 * res else m.subdivide_to_size(max_edge=6 * res, max_iter=8)   # long thin triangles would sample the wrong side
        c, nrm, A = ms.triangles_center, ms.face_normals, ms.area_faces
        idx = np.floor((c + nrm * 0.75 * res - grid.lo) / res).astype(int)
        ok = np.all((idx >= 0) & (idx < grid.n), 1)
        wet = np.zeros(len(c), bool)
        wet[ok] = cast[idx[ok, 2], idx[ok, 1], idx[ok, 0]]
        if over is not None and wet.any():                     # a face under cord, clay or a soft insert is not wet, whatever the voxel in front of it says
            i = np.flatnonzero(wet)
            loc, ri, _ = over.ray.intersects_location(c[i] - 0.3 * nrm[i], nrm[i], multiple_hits=False)
            near = ((loc - c[i[ri]]) * nrm[i[ri]]).sum(1) < 0.7
            loc2, rj, _ = over.ray.intersects_location(c[i] + 0.7 * nrm[i], nrm[i], multiple_hits=True)
            inside = np.bincount(rj, minlength=len(i)) % 2 == 1
            wet[i[ri[near]]] = False
            wet[i[inside]] = False
        info = rep["parts"][n]
        info["wet_cm2"] = round(float(A[wet].sum()) / 100, 1)
        if not wet.any():
            continue
        pres = form_pressure(rho, (h - c[wet, 2]) / 1000.0)
        dF = -nrm[wet] * (pres * A[wet] / 1e6)[:, None]
        F = dF.sum(0)
        force[n], moment[n] = F, np.cross(c[wet], dF).sum(0)
        info["pressure_kpa_max"] = round(float(pres.max()) / 1000, 1)
        info["force_n"] = [round(float(v), 1) for v in F]
        for g, pat in groups.items():
            if re.search(pat, n):
                gforce[g] += F
        info["mean_wall_mm"] = round(thickness_of(m, float(A[wet].sum())), 1)
        info["skin_mm"] = round(skin_of(m, job.get("skin_axis"), job.get("skin_z_max")) or info["mean_wall_mm"], 2)
        dpull = vx.pull_of(n, sp)
        if dpull is None:
            continue
        info["pull"] = [round(float(v), 3) for v in dpull]
        pulls[n] = dpull
        info["push_off_n"] = round(max(0.0, float(np.dot(F, dpull))), 1)
        w2 = wet & (c[:, 2] <= (rim if rim is not None else 1e9) + 0.5 * res)
        if not w2.any():
            continue
        s = nrm[w2] @ dpull
        ang = np.degrees(np.arcsin(np.clip(-s, -1, 1)))
        aw = A[w2]
        und, lowd = ang < -0.5, (ang >= -0.5) & (ang < min_draft)
        info["draft_pct"] = {"undercut": round(100 * float(aw[und].sum() / aw.sum()), 1), "low": round(100 * float(aw[lowd].sum() / aw.sum()), 1)}
        if aw[und].sum() > 50:
            flag("undercut", n, f"{aw[und].sum() / 100:.1f} cm2 locks against the pull (worst {ang[und].min():.0f} deg)")
        if aw[lowd].sum() > 0.02 * aw.sum() and aw[lowd].sum() > 100:
            flag("low_draft", n, f"{aw[lowd].sum() / 100:.1f} cm2 ({100 * aw[lowd].sum() / aw.sum():.0f} %) under {min_draft} deg draft; use release and pull it straight")
    rep["group_force_n"] = {g: [round(float(v), 1) for v in f] for g, f in gforce.items()}

    # ---- physics on the geometry
    E, safety = P["print_E_mpa"], P["safety"]
    closed = [n for n in mold_names if rep["parts"][n]["closed_solid"]]
    core = {n for n in closed if groups.get("core") and re.search(groups["core"], n)}

    def cast_at(p):
        i = np.floor((np.asarray(p) - grid.lo) / res).astype(int)
        return bool(np.all(i >= 0) and np.all(i < grid.n) and cast[i[2], i[1], i[0]])
    solid_parts = {n: parts[n] for n in names if n in closed or vx.role_of(n, sp) == "hardware"}
    rep["assembly"], cons, bolts = MG.joint_gates(job, solid_parts, closed, core, force, moment, P, flag, cast_at)
    # 1. shell plate between bolts, and bolt pull-out per piece
    pmax = max((v.get("pressure_kpa_max", 0) for v in rep["parts"].values()), default=0) / 1000.0
    rep["pressure_max_kpa"] = round(pmax * 1000, 1)
    plate_rows = {}
    for n, v in rep["parts"].items():
        if "mean_wall_mm" not in v:
            continue
        role = vx.role_of(n, sp)
        pl = plate_fixed_uniform(v["pressure_kpa_max"] / 1000.0, P["shell_span_mm"], P["shell_span_short_mm"], v["skin_mm"], E)
        v["plate"] = {k: round(x, 3) for k, x in pl.items()}
        kind = "base" if role == "base" else ("core" if re.search(groups.get("core", "^$"), n) else "shell")
        nb = P["bolts_per_piece"].get(kind, 3)
        for pat, cnt in (P.get("bolts_per_part") or {}).items():       # per-part override, e.g. {"^K[BC][23]$": 3}: the bolts really drilled
            if re.search(pat, n):
                nb = int(cnt)
        holes = bolt_holes(parts[n])
        v["bolt_holes"] = holes
        by = [b["pair"] for b in bolts if n in (b["a"], b["b"])]
        v["bolts_by_joint"] = {q: by.count(q) for q in sorted(set(by))}
        grp = next((g for g in job.get("braced_groups", []) if re.search(groups[g], n)), None)
        if grp:
            br = bracing(parts[n], v["force_n"], [parts[q] for q in mold_names + [s for s in solid_parts if job.get("shims") and re.search(job["shims"], s)] if q != n])
            v["braced"] = {k: round(float(x), 3) for k, x in br.items()}
            if br["bearing_mpa"] * safety <= P["braced_bearing_mpa"]:
                nb = 0
        if job.get("count_holes", False) and len(by) < nb and v.get("push_off_n", 0) > 0:       # a hole with no partner in the next piece is not a bolt
            flag("bolts_missing", n, f"{nb} bolts counted, {len(by)} found in its joints ({holes} holes in the STL)")
        cap = nb * P["thread_pullout_n"]
        v["bolt_capacity_n"] = cap
        v["bolt_margin"] = round(cap / max(v.get("push_off_n", 0), 1e-6), 2) if nb else None      # None: braced, no bolts needed
        plate_rows[n] = pl
        if pl["stress_mpa"] * safety > P["print_flex_mpa"]:
            flag("shell_stress", n, f"mold wall {v['skin_mm']} mm: plate stress {pl['stress_mpa']:.1f} MPa x{safety} over {P['print_flex_mpa']} MPa")
        if pl["deflection_mm"] > 0.5:
            flag("shell_deflection", n, f"mold wall bows {pl['deflection_mm']:.2f} mm under pour: the wall of the pot goes out of thickness")
        if v.get("push_off_n", 0) * safety > cap and not (grp and nb == 0):
            need = math.ceil(v["push_off_n"] * safety / P["thread_pullout_n"])
            flag("bolt_pullout", n, f"push-off {v['push_off_n']:.0f} N x{safety} over {nb} bolts ({cap:.0f} N); needs {need} bolts or clamps + clay", need_bolts=need)
    # 2. hold-down
    if not core and not job.get("no_core"):
        afloat = sorted((MG.code(n) for n in force if force[n][2] > 0), key=str)
        flag("holddown_no_core", "core", f"no part matches the core group {groups.get('core')!r}, so the uplift is unknown, not zero (parts pushed up: {', '.join(afloat) or 'none'}); fix groups.core or say why in no_core")
    hurt = [MG.code(n) for n in mold_names if n not in closed and groups.get("core") and re.search(groups["core"], n)]
    dry_core = bool(core) and not any(n in force for n in core)
    if hurt or dry_core:
        flag("holddown_no_core", "core", f"the uplift cannot be worked out: {'core pieces that are not closed solids: ' + ', '.join(hurt) if hurt else 'no core piece touches the pour'}")
    up = float(sum(force[n][2] for n in core if n in force)) if core and not hurt and not dry_core else None
    R = P["rods"]
    rep["holddown"] = {"core_uplift_n": None if up is None else round(up, 1), "design_load_n": None if up is None else round(safety * up, 1)}
    tie = P.get("tie")
    if up is not None and up > 0 and tie:
        rep["holddown"].update(MG.tie_gate(up, P, solid_parts, bolts, force, moment, flag))
    elif up is not None and up > 0:
        more, load = MG.holddown(up, P, solid_parts, flag)
        sigma_rod = safety * up / R["count"] / R["area_mm2"]
        W = P["washer"]
        a_w = MG.washer_area(W)
        Bm = P["bridge"]
        bm = beam_centre(R["count"] * load, Bm["span_mm"], Bm["E_mpa"], Bm["b_mm"], Bm["h_mm"])
        if Bm.get("part"):                                   # a tube or a pair of planks: the section is measured on the part, not typed
            m_ = next((solid_parts[n] for n in solid_parts if re.search(Bm["part"], n)), None)
            sec = MG.beam_section(m_) if m_ is not None else None
            if sec is None:
                flag("holddown_unchecked", "bridge", f"no part {Bm['part']!r} to measure the bridge section on")
            else:
                M_ = bm["moment_nmm"]
                bm = {"moment_nmm": M_, "stress_mpa": M_ / sec["S_mm3"], "deflection_mm": R["count"] * load * Bm["span_mm"] ** 3 / (48 * Bm["E_mpa"] * sec["I_mm4"]), **sec}
        end = (Bm["length_mm"] - 2 * R["x_mm"]) / 2.0
        rep["holddown"].update({"rod_stress_mpa": round(sigma_rod, 1), "rod_yield_margin": round(R["fy_mpa"] / sigma_rod, 2),
                                "washer_bearing_mpa": round(load / a_w, 2), "washer_allow_mpa": W["fc_perp_mpa"],
                                "bridge_bending": {k: round(x, 3) for k, x in bm.items()}, "bridge_end_distance_mm": end,
                                "end_distance_needed_mm": round(7 * R["d_mm"], 1), **more})
        if load / a_w > W["fc_perp_mpa"]:
            flag("holddown_bearing", "bridge", f"washer crushes the bridge: {load / a_w:.1f} MPa over {W['fc_perp_mpa']} MPa (SPF Fc_perp); use a steel plate")
        if end < 7 * R["d_mm"]:
            flag("holddown_end_distance", "bridge", f"rod hole is {end:.0f} mm from the bridge end; {7 * R['d_mm']:.0f} mm needed (7 d, NDS) before it splits")
        if bm["stress_mpa"] > Bm["fb_mpa"]:
            flag("holddown_bridge", "bridge", f"bridge bending {bm['stress_mpa']:.1f} MPa over {Bm['fb_mpa']} MPa")
    # 2b. the preload: who carries it, is each of them in the FEA of the stack, and does any of them stand on air
    rods_in = [n for n in solid_parts if re.search(R["parts"], n)]
    if (rods_in or tie) and up is not None and up > 0:
        stack = {n: m for n, m in solid_parts.items() if n not in rods_in}
        sc = MG.contacts(stack)
        rep["load_path"] = MG.load_path_gate(job, stack, sc, rods_in, flag, job.get("_hashes"), tie)
        rep["air_gaps"] = MG.air_gaps(job, stack, sc, flag, bolts, (rep["load_path"] or {}).get("in_fea", ()))
    # 3. shrink grip on the core, per piece (demold force along the pull)
    grip = {}
    if core:
        for n, v in rep["parts"].items():
            if n not in core or "wet_cm2" not in v:
                continue
            r_mm = float(np.hypot(*parts[n].centroid[:2])) + 1.0
            g = shrink_grip(P["gfrc_E_mpa"], P["shrink_strain"], P["restraint"], wall, max(r_mm, 80.0), P["mu_release"], v["wet_cm2"] * 100.0)
            v["grip"] = {k: round(x, 2) for k, x in g.items()}
            grip[n] = g
        if grip:
            hoop = next(iter(grip.values()))["hoop_mpa"]
            rep["shrink"] = {"hoop_mpa": round(hoop, 2), "early_tensile_mpa": P["gfrc_tensile_early_mpa"],
                             "total_core_demold_n": round(sum(g["demold_n"] for g in grip.values()), 0)}
            rep["shrink"]["margin"], rep["shrink"]["margin_wanted"] = round(P["gfrc_tensile_early_mpa"] / hoop, 2), P["shrink_margin"]
            if not hoop * P["shrink_margin"] < P["gfrc_tensile_early_mpa"]:
                flag("shrink_crack", "pot", f"not proven: restrained shrinkage puts {hoop:.2f} MPa of hoop stress in the wall against {P['gfrc_tensile_early_mpa']} MPa early tensile strength, "
                     f"margin {P['gfrc_tensile_early_mpa'] / hoop:.2f} where more than {P['shrink_margin']} is wanted (all inputs assumed: measure them, or free the core earlier)")
            MG.shrink_gate(job, rep["shrink"], flag, job.get("_hashes"))
            rows = MG.release_gate(set(grip), cons, pulls, {n: g["demold_n"] for n, g in grip.items()}, MG.ring_layers(cast, grid.lo, res), res, wall, P["mu_release"], hoop, job,
                                   {n: bolt_holes(parts[n]) for n in grip}, safety, flag)
            for n, v in rows.items():
                rep["parts"][n]["release"] = v
    dry = [MG.code(n) for n in force if n not in core and vx.role_of(n, sp) != "base"]
    if dry:
        flag("release_unmodelled", "shell", f"sticking of {len(dry)} outer pieces is not modelled (shrinkage pulls the casting off them): prove it on a trial piece")
    rep["flags"] = flags
    return rep


def run(job, out, log, **opts):
    import json
    base = job.get("_dir", ".")
    j = dict(job)
    if not os.path.isabs(j["mold"]):
        j["mold"] = os.path.join(base, j["mold"])
    import glob
    j["_hashes"] = {MG.code(os.path.splitext(os.path.basename(p))[0]): MG.file_hash(p) for p in glob.glob(os.path.join(j["mold"], "*.stl"))}
    rep = analyse(j, log)
    path = os.path.join(out, "mold_report.json")
    with open(path, "w") as f:
        json.dump(rep, f, indent=1, default=float)
    bad = [f for f in rep["flags"] if f["kind"] in BLOCKING]
    return {"outputs": {"report": path},
            "checks": {"mold_ok": {"pass": not bad, "blocking": [f"{f['kind']}:{f['where']}" for f in bad][:40],
                                   "warnings": sorted({f['kind'] for f in rep['flags']} - BLOCKING)}},
            "metrics": {"cast_l": rep["cast_l_below_rim"], "cast_kg": rep["cast_kg"], "wall_floor_mm": rep["wall_floor_mm"], "flags": len(rep["flags"])}}
