"""Stress simulations of a finished run: the same part, loads and supports as the generator's own manifest, solved with solid_fea (Netgen tets,
scikit-fem) and written as a GLB the window can colour. Shape: see Sim in CONTRACT.md.

The verdict never waits for this. view.py puts a placeholder (`state: "running"`) in view.json, the worker reports the run finished, and only
then `stress(root)` solves and replaces each placeholder. Nothing here changes a check: a simulation is set beside the sealed record's own
hand calculation and the ratio between the two is reported as it came out.

What is modelled, per verb:
  clamp            frame, held in the screw's thread, the clamp force pressed on the lower jaw under the screw axis. Half model (plate mid-plane).
  pressure_vessel  tube: pressure on the bore and the end pull of a closed cylinder. Cap: pressure over the bore, held on a line at the bore edge
                   (the manifest's support) and, for comparison, at the bolt circle. Eighth and quarter models.
  shaft_bearing    shaft: load between the bearings balanced by the two bearing reactions, and the torque if any. Whole part.
  stage            base plate: the manifest's centre load across the plate, resting on its two far edges. Quarter model."""
import json
import math
import os
import time

from . import nearest
from .runs import _read, _write

MAX_TETS = 9000       # keeps one solve to a few seconds on one core (about 45 000 unknowns)
ROOT = 5.0            # elements to the rounded corner where a tube meets its flange
FINE = 8.0            # elements to a corner radius at the two places a clamp frame is stressed most
STALE_S = 180.0       # a placeholder older than this has lost its worker


# ---------------------------------------------------------------- solving and writing
def _size(want, volume):
    """mesh size: the wanted one unless it would make more than MAX_TETS (a regular tet of edge h holds h^3 / (6 sqrt 2))"""
    return max(want, (volume * 6 * math.sqrt(2) / MAX_TETS) ** (1 / 3))


def _model(shape, h, scale_r=None, finer=()):
    from ..cad import solid_fea as SF
    m = SF.mesh_geometry(shape, h, finer=finer)
    if scale_r:       # straight-sided tets cut the corners off a round bar: widen it until the mesh holds the bar's true volume
        import numpy as np
        p, t = m["points"], m["tets"]
        vol = abs(np.einsum("ij,ij->i", np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]), p[t[:, 3]] - p[t[:, 0]])).sum() / 6
        p[:, :2] *= math.sqrt(scale_r / vol)
    return SF.Model(m["points"], m["tets"], m["faces"], m["face_ids"])


def _push(M, sel, fun, axis, total):
    """put a force of `total` N along `axis` on the selected faces, spread by fun(x, y, z) -> traction shape"""
    f = M._traction(M.facets(sel), lambda w: [fun(*w.x) if i == axis else 0 * w.x[0] for i in range(3)])
    M.f += f * (total / f[axis::3].sum())


def _pin(M, point, dofs):
    """hold single directions of the mesh vertex nearest `point`: only to stop a balanced part from drifting, so it carries no load"""
    import numpy as np
    v = int(np.linalg.norm(M.mesh.p.T - np.asarray(point, float), axis=1).argmin())
    for c in dofs:
        M.fixed[3 * v + "xyz".index(c)] = 0.0


def _results(M):
    """von Mises stress and displacement at the mesh vertices"""
    return M.von_mises(M.nodal_stress()), M.u.reshape(-1, 3)[:M.mesh.nvertices].copy()


def _mises(s):
    """von Mises stress of tensors written as (n, 6): xx, yy, zz, xy, yz, xz"""
    x, y, z, a, b, c = s.T
    return (0.5 * ((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2) + 3 * (a * a + b * b + c * c)) ** 0.5


def _six(t):
    """(3, 3, n) -> (n, 6) for _mises"""
    import numpy as np
    return np.stack([t[0, 0], t[1, 1], t[2, 2], t[0, 1], t[1, 2], t[0, 2]], 1)


def between(p, tri, vm, u, six, near=0.02, passes=2, figure=_mises):
    """put points on the edges where the stress between two solved points is not what a straight blend of their two figures gives. A bent plate is squeezed on one face and stretched
    on the other: its edge reads high, nothing, high, and a mesh with no point halfway would be painted high all the way through. Each part of the stress does run straight across one of the
    solver's elements, so it is that which is blended, and the von Mises figure is worked out from it (`figure`: another one, for wood). `near`: what may be left as it is, of the highest stress.
    -> p, tri, vm, u, six and, for every point, the two it came from (a solved point names itself twice)"""
    import numpy as np
    from_ = np.stack([np.arange(len(p))] * 2, 1)
    for _ in range(passes):
        e = np.sort(tri[:, [[0, 1], [1, 2], [2, 0]]], axis=2)
        edges, at = np.unique(e.reshape(-1, 2), axis=0, return_inverse=True)
        a, b = edges.T
        six2 = (six[a] + six[b]) / 2
        mid = figure(six2)
        cut = np.abs(mid - (vm[a] + vm[b]) / 2) > near * vm.max()
        if not cut.any():
            break
        new = np.where(cut, len(p) + np.cumsum(cut) - 1, -1)[at.reshape(-1, 3)]
        p, u, vm, six, from_ = np.vstack([p, (p[a] + p[b])[cut] / 2]), np.vstack([u, (u[a] + u[b])[cut] / 2]), np.concatenate([vm, mid[cut]]), np.vstack([six, six2[cut]]), np.vstack([from_, edges[cut]])
        out = [tri[(new < 0).all(1)]]
        for k in range(3):                                          # every pattern of cut edges, turned so that it starts at the same corner
            t, n = np.roll(tri, -k, 1), np.roll(new, -k, 1)
            one = (n[:, 0] >= 0) & (n[:, 1] < 0) & (n[:, 2] < 0)
            two = (n[:, 0] >= 0) & (n[:, 1] >= 0) & (n[:, 2] < 0)
            out += [np.stack(q, 1) for m, qs in ((one, lambda t, n: [(t[:, 0], n[:, 0], t[:, 2]), (n[:, 0], t[:, 1], t[:, 2])]), (two, lambda t, n: [(n[:, 0], t[:, 1], n[:, 1]), (t[:, 0], n[:, 0], n[:, 1]), (t[:, 0], n[:, 1], t[:, 2])])) if m.any() for q in qs(t[m], n[m])]
        m = (new >= 0).all(1)
        t, n = tri[m], new[m]
        out += [np.stack(q, 1) for q in ((t[:, 0], n[:, 0], n[:, 2]), (n[:, 0], t[:, 1], n[:, 1]), (n[:, 2], n[:, 1], t[:, 2]), (n[:, 0], n[:, 1], n[:, 2]))]
        tri = np.vstack(out)
    return p, tri, vm, u, six, from_


def surface(M, vm, u, mirror=(), narrow=1.0, six=None):
    """outer skin of the solved mesh -> points, triangles, von Mises, displacement. `mirror` = [(axis, at)]: unfold a symmetric model into the whole part.
    `six`: the stress behind `vm`, when it isn't the solver's own (_even_round)"""
    import numpy as np
    m = M.mesh
    tri = m.facets[:, M.bfacets].T
    opp = m.p[:, m.t[:, m.f2t[0, M.bfacets]]].mean(axis=1).T       # middle of the tet behind each face: tells which way is out
    p = m.p.T * (narrow, narrow, 1.0)          # a round bar widened for the solver (_model) goes back to its drawn size
    n = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    inward = np.einsum("ij,ij->i", n, p[tri].mean(1) - opp) < 0
    tri[inward] = tri[inward][:, ::-1]
    tol = 1e-6 * float(np.ptp(p, axis=0).max())
    for ax, at in mirror:
        tri = tri[~np.all(np.abs(p[tri][:, :, ax] - at) < tol, axis=1)]
    used, tri = np.unique(tri, return_inverse=True)
    p, tri, vm, u, *_ = between(p[used], tri.reshape(-1, 3), vm[used], u[used], (_six(M.nodal_stress()) if six is None else six)[used])
    for ax, at in mirror:
        off = np.abs(p[:, ax] - at) >= tol
        new = np.where(off, len(p) + np.cumsum(off) - 1, np.arange(len(p)))
        q, w = p[off].copy(), u[off].copy()
        q[:, ax], w[:, ax] = 2 * at - q[:, ax], -w[:, ax]
        p, vm, u, tri = np.vstack([p, q]), np.concatenate([vm, vm[off]]), np.vstack([u, w]), np.vstack([tri, new[tri][:, ::-1]])
    return p, tri, vm, u


def write_glb(path, p, tri, vm, u, crease_deg=35.0):
    """GLB with normals split at creases and the per-vertex results `_VON_MISES` (MPa) and `_DISP` (mm)"""
    import numpy as np
    import trimesh
    fn = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    un = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-30)
    corner_v, corner_f = tri.reshape(-1), np.repeat(np.arange(len(tri)), 3)
    order = np.argsort(corner_v, kind="stable")
    count = np.bincount(corner_v, minlength=len(p))
    start = np.concatenate([[0], np.cumsum(count)[:-1]])
    k = count[corner_v]                                             # every corner meets every face around its vertex
    a = np.repeat(np.arange(len(corner_v)), k)
    b = corner_f[order[np.repeat(start[corner_v], k) + np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)]]
    near = np.einsum("ij,ij->i", un[corner_f[a]], un[b]) > math.cos(math.radians(crease_deg))
    nrm = np.zeros((len(corner_v), 3))
    np.add.at(nrm, a[near], fn[b[near]])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-30)
    _, first, inv = np.unique(np.column_stack([corner_v, np.round(nrm * 500)]).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    v = corner_v[first]
    m = trimesh.Trimesh(p[v], inv.reshape(-1, 3), vertex_normals=nrm[first], process=False,
                        vertex_attributes={"_VON_MISES": vm[v].astype(np.float32), "_DISP": u[v].astype(np.float32)})
    m.export(path, include_normals=True)


def _material(name):
    from ..cad import solid_fea as SF
    return SF.material_props("6061_T6" if name == "aluminium" else name)[:3]


def _agree(ratio):
    d = round(abs(ratio - 1) * 100)
    return "they agree to within 1%" if d < 1 else f"the simulation is {d}% {'higher' if ratio > 1 else 'lower'}"


def _done(M, vm, u, mirror, max_mpa, sy, loads, fixed, compare, note, solid=None, narrow=1.0, six=None, **kw):
    """`solid`: the shape that was solved, unfolded like the results, so the picture's curves and edges are its own and not the mesh's"""
    import numpy as np
    if max_mpa > sy:
        note += f" The {max_mpa:.0f} MPa found here is over the {sy:g} MPa this metal takes before it stays bent, so the real part would not spring back."
    return {"surface": surface(M, vm, u, mirror, narrow, six), "solid": solid, "max_mpa": round(float(max_mpa), 2), "yield_mpa": sy, "max_disp_mm": round(float(np.linalg.norm(u, axis=1).max()), 5),
            "loads": loads, "fixed": fixed, "compare": {**compare, "ratio": round(compare["simulated"] / compare["formula"], 4)}, "note": note, "elements": int(M.mesh.nelements), **kw}


# ---------------------------------------------------------------- one function per part: (job, out, summary, mesh size factor) -> result
def _clamp_frame(job, out, s, k=1.0):
    import numpy as np
    from build123d import Box, Pos, import_step
    from ..cad.clamp import K_CORNER, LIFT, ROUND
    from ..cad.design import build_design
    d = next(f for f in sorted(os.listdir(out)) if f.endswith(".design.json"))
    P = _read(os.path.join(out, d))
    a, t, G, T, F, sd = (float(x) for x in (s["rounded"]["a"], s["rounded"]["t"], s.get("jaw_gap_mm") or float(job["opening_mm"]) + s["trim"]["pad_h"] + LIFT, P["params"]["T"], P["params"]["F"], P["params"]["d"]))
    E, nu, sy = _material(P["parts"]["frame"]["material"])
    xs, big = a + T, 4 * (G + T + 2 * a)
    step = os.path.join(out, "frame.step")          # a frame that failed has no file to cut from (nearest.py): the same solid, from its design
    half = (import_step(step) if os.path.exists(step) else build_design(P, {"a": a, "t": t})[1]["frame"]["solid"]) & Pos(0, 0, t / 4) * Box(big, big, t / 2)
    r = ROUND * a
    fine = k * r / FINE          # the worst stress sits in the two inside corners: small elements there, coarse ones where nothing changes quickly
    arc = [(a + r * (1 - math.cos(q)), (a + r * (1 - math.sin(q))) if low else (a + G - r * (1 - math.sin(q))), z) for low in (True, False) for q in (math.pi / 2 * i / 6 for i in range(7)) for z in (0.0, t / 4, t / 2)]
    M = _model(half, max(k * min(a / 3.5, t / 3.5), (half.volume * 6 * math.sqrt(2) / (0.7 * MAX_TETS)) ** (1 / 3)), finer=[(*q, fine) for q in arc])
    M.fix({"plane": "z", "at": t / 2}, "z")
    rb = sd / 2                                                      # the hole is drawn at the tap drill size, a little under this
    M.fix(lambda x, y, z: (y > a + G - 0.01) & (np.hypot(x - xs, z - t / 2) < rb + 0.01) & (np.hypot(x - xs, z - t / 2) > 0.7 * rb))
    pad = min(sd, t / 2)
    _push(M, {"plane": "y", "at": a}, lambda x, y, z: np.maximum(0.0, 1 - ((x - xs) ** 2 + (z - t / 2) ** 2) / pad ** 2), 1, -F / 2)
    M.solve(E, nu)
    vm, u = _results(M)
    x, y, z = M.mesh.p
    at_thread = (y > a + G - 0.01) & (np.hypot(x - xs, z - t / 2) < rb + 0.25 * sd)          # the thread's own first turn is held rigid here, which makes a false peak at its rim
    top = vm[~at_thread].max()
    fea = float(M.stress_at([[a - 0.01, a + G / 2, t / 2 - 0.01]])[0, 1, 1])
    spread = -float(M.displacement_at([[xs, a - 0.01, t / 2 - 0.01]])[0, 1])
    bend = 6 * F * (T + a / 2) / (t * a * a)
    hand, corner = F / (a * t) + bend, F / (a * t) + K_CORNER * bend          # the manifest's spine row, and its inside corners
    hard = float(s["screw"]["f_hand_n"])
    note = (f"At the inside of the spine the simulation gives {fea:.0f} MPa and the hand calculation gives {hand:.0f} MPa: {_agree(fea / hand)}. "
            f"The stress is highest in the rounded inside corners: {top:.0f} MPa here, {corner:.0f} MPa by the hand calculation, which takes the bending out to the middle of the spine. The higher one counts. "
            f"The jaws open by about {spread:.1f} mm at the screw under the full force" + (f", and {spread * hard / F:.1f} mm if the screw is turned as hard as a hand can, which puts {hard:,.0f} N on it." if hard > 1.02 * F else "."))
    return _done(M, vm, u, [(2, t / 2)], top, sy, [{"at": [xs, a, t / 2], "vec": [0, -F, 0], "label": f"Clamp force, {F:g} N"}], [{"at": [xs, a + G + a / 2, t], "label": "Held by the screw thread"}],
                 {"label": "Stress at the inside of the spine", "unit": "MPa", "simulated": fea, "formula": hand}, note, peak_mpa=round(float(vm.max()), 2), peak_at=[round(float(c), 2) for c in M.mesh.p[:, int(vm.argmax())]],
                 disp={"label": "Jaws open at the screw", "value": round(spread, 3), "unit": "mm"}, cases=_cases(F, hard, max(top, corner), sy), governs=_governs(corner, top, "it takes the bending out to the middle of the frame's back"), corner={"simulated": round(float(top), 2), "formula": round(corner, 2)})


def _governs(check, seen, why):
    """the one number that stands for a place that both the record's formula and the picture measure: the higher of the two, with a line on why they differ"""
    return {"mpa": round(float(max(check, seen)), 2), "from": "check" if check >= seen else "picture",
            "reason": f"This is the check's number, a little harsher than the picture: {why}." if check >= seen else "This is the picture's number, which is higher than the check's own formula gives here."}


def _cases(F, hard, top, sy):
    """the same linear field at the loads a clamp really sees: {"id", "label", "scale", "max_mpa"}; scale multiplies stress and movement alike"""
    out = [{"id": "asked", "label": f"Your {F:,.0f} N", "scale": 1.0}]
    if hard > 1.02 * F:
        out.append({"id": "hand", "label": f"Over-tightened by hand, {hard:,.0f} N", "scale": round(hard / F, 4)})
    return [{**c, "max_mpa": round(float(top) * c["scale"], 1), "holds": bool(top * c["scale"] <= sy)} for c in out]


def _vessel(job, s):
    from ..cad import materials as MAT
    mat = job.get("material", "6061_T6")
    E, _, sy = _material(mat)
    nu = float(job.get("poisson", 0.29 if MAT.MATERIALS[mat]["steel"] else 0.33))      # as the generator sets it
    return float(job["pressure_mpa"]), float(job["inner_diameter_mm"]) / 2, float(s["outer_radius_mm"]), float(job["length_mm"]), E, nu, sy


def _tube(job, out, s, k=1.0):
    import numpy as np
    from build123d import Align, Cylinder, Pos, fillet
    p, ri, ro, L, E, nu, sy = _vessel(job, s)
    tf, rb, R, F = float(s["flange_thickness_mm"]), float(s["bolt_circle_radius_mm"]), float(s["cap_radius_mm"]), float(s["end_force_n"])
    c = (Align.CENTER, Align.CENTER, Align.MIN)
    half = Cylinder(ro, L / 2, align=c) + Pos(0, 0, L / 2 - tf) * Cylinder(R, tf, align=c)
    half = fillet(half.edges().filter_by(lambda e: e.geom_type.name == "CIRCLE" and abs(e.radius - ro) < 1e-6 and abs(e.center().Z - L / 2 + tf) < 1e-6), float(s["flange_root_mm"]))
    part = _quarter(half - Cylinder(ri, L / 2, align=c), R, L)
    area, root = math.pi * ri * L / 4, float(s["flange_root_mm"])
    fine = max(k * root / ROOT, 0.02 * ro)          # the wall bends most where the flange's rounded corner runs out into it: small elements all the way round there
    ring = [(ro * math.cos(q), ro * math.sin(q), L / 2 - tf - f * root, fine) for q in (math.pi / 2 * i / 24 for i in range(25)) for f in (0.3, 1.0)]
    M = _model(part, max(k * min(math.sqrt(0.16 * ri * (ro - ri)), ri / 4, L / 6), math.sqrt(4.5 * area / (0.43 * MAX_TETS))), finer=ring)
    for ax in "xyz":
        M.fix({"plane": ax, "at": 0.0}, ax)
    M.load(lambda x, y, z: np.hypot(x, y) < ri + 0.3 * (ro - ri), pressure=p)
    w = 0.9 * float(job.get("bolt_d_mm", 6.0))                       # the nuts pull on the back of the flange, in a band as wide as a washer
    _push(M, {"plane": "z", "at": L / 2 - tf}, lambda x, y, z: np.maximum(0.0, 1 - ((np.hypot(x, y) - rb) / w) ** 2), 2, F / 4)
    M.solve(E, nu)
    vm, u = _results(M)
    bore = (np.hypot(M.mesh.p[0], M.mesh.p[1]) < ri + 1e-3) & (M.mesh.p[2] < L / 4)
    fea, hand = float(vm[bore].mean()), float(s["stresses_mpa"]["von_mises"])
    note = (f"At the bore the simulation gives {fea:.1f} MPa and the thick-wall formula gives {hand:.1f} MPa: {_agree(fea / hand)}. "
            f"The nuts pull the flanges out as the pressure pushes the caps, and that bends the wall where each flange meets it: {{most}}, which the checks don't cover. "
            "The cap is left out, so the flange bends more here than it would bolted up. Bolt holes and the O-ring groove are not modelled.")
    rough = float(vm.max())
    vm, u, six = _even_round(M, u, 0.25 * (ro - ri))
    note = note.replace("{most}", f"{vm.max():.0f} MPa there (single points of the mesh read up to {rough:.0f})")
    bent = float(s.get("wall_bend_mpa") or 0)          # absent in runs made before the check
    if bent:
        note = note.replace("which the checks don't cover", f"where the check counts on {bent:.0f} MPa")
    return _done(M, vm, u, [(0, 0.0), (2, 0.0)], vm.max(), sy, [{"at": [ri, 0, 0], "vec": [1, 0, 0], "label": f"Pressure inside, {p:g} MPa", "kind": "pressure"}, {"at": [-ri, 0, 0], "vec": [-1, 0, 0], "label": "", "kind": "pressure"}, {"at": [rb, 0, L / 2 - tf], "vec": [0, 0, F], "label": f"Bolts pull, {F:.0f} N"},
                 {"at": [rb, 0, tf - L / 2], "vec": [0, 0, -F], "label": f"Bolts pull, {F:.0f} N"}], [], {"label": "Stress at the inside of the wall", "unit": "MPa", "simulated": fea, "formula": hand}, note, cut=True, six=six, look={"at": [ro, 0.0, L / 2 - tf - root], "label": "See where it bends"}, solid=_behind(part, 2),
                 **({"governs": _governs(bent, float(vm.max()), "it takes the flange where a bolt hole and the O-ring groove make it weakest, and leaves out the rounded corner, which stiffens the wall")} if bent else {}))


def _behind(quarter, folds):
    """a solved quarter as the half that is shown: mirrored to the other side, and for 2 folds down as well"""
    from build123d import Plane, mirror
    s = quarter + mirror(quarter, about=Plane.YZ)
    return s + mirror(s, about=Plane.XY) if folds == 2 else s


def _even_round(M, u, h):
    """results of a part that is round and loaded evenly all the way round: every point gets the value its distance from the axis and its height have (a straight-line fit
    through the solved points within `h` of it in that plane). The mesh is not round, and its scatter would show as specks."""
    import numpy as np
    from scipy.spatial import cKDTree
    x, y, z = M.mesh.p
    r = np.hypot(x, y)
    c, s = np.where(r > 1e-9, x / np.maximum(r, 1e-9), 1.0), np.where(r > 1e-9, y / np.maximum(r, 1e-9), 0.0)
    P = np.c_[r, z]
    t, o = M.nodal_stress(), np.zeros(len(r))
    R = np.array([[c, s, o], [-s, c, o], [o, o, o + 1]])            # into the directions out, round and along, in which an evenly loaded round part has the same stress all the way round
    t = np.einsum("ikn,kln,jln->ijn", R, t, R)
    V = np.c_[_six(t), c * u[:, 0] + s * u[:, 1], u[:, 2]]
    out = V.copy()
    for i, near in enumerate(cKDTree(P).query_ball_point(P, h)):
        if len(near) < 6:
            continue
        d = P[near] - P[i]
        w = np.sqrt(np.maximum(1e-6, 1 - (d ** 2).sum(1) / (h * h)))[:, None]
        A = np.c_[np.ones(len(near)), d] * w
        fit = np.linalg.lstsq(A, V[near] * w, rcond=1e-3)[0][0]
        out[i] = np.clip(fit, V[near].min(0), V[near].max(0))
    xx, yy, zz, xy, yz, xz = out[:, :6].T
    back = _six(np.einsum("kin,kln,ljn->ijn", R, np.array([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]]), R))
    return _mises(back), np.c_[c * out[:, 6], s * out[:, 6], out[:, 7]], back


def _quarter(shape, r, h):
    from build123d import Align, Box
    return shape & Box(2 * r, 2 * r, 2 * h, align=(Align.MIN, Align.MIN, Align.CENTER))


def _cap(job, out, s, k=1.0):
    import numpy as np
    from build123d import Compound, Cylinder
    p, ri, ro, _, E, nu, sy = _vessel(job, s)
    t, rbc = float(s["cap_thickness_mm"]), float(s["bolt_circle_radius_mm"])
    R, rs = float(s["cap_radius_mm"]), float(s["seal"]["outer_radius_mm"])          # pressure reaches the O-ring, as the record takes it
    rings = [(0.0, rs), (rs, rbc), (rbc, R)]
    part = Compound([_quarter(Cylinder(b, t) - Cylinder(a, 2 * t) if a else Cylinder(b, t), R, t) for a, b in rings])      # cut at the O-ring and the bolt circle so the mesh has nodes there
    h = _size(k * min(1.2 * t, ri / 5), math.pi * R * R * t / 4)

    M = _model(part, h)
    M.fix({"plane": "x", "at": 0.0}, "x")
    M.fix({"plane": "y", "at": 0.0}, "y")
    M.fix(lambda x, y, z: (np.abs(np.hypot(x, y) - rbc) < 0.02 * ri) & (z > t / 2 - 1e-6), "z", on="points")
    M.load(lambda x, y, z: (z < -t / 2 + 1e-6) & (np.hypot(x, y) < rs + 1e-3), pressure=p)
    M.solve(E, nu)
    vm, u = _results(M)
    fea = float(vm[np.hypot(M.mesh.p[0], M.mesh.p[1]) < ri / 2].max())          # the peak of the plate formula is at the middle; the thin line support has its own false peak
    hand = float(s["cap_stress_mpa"])
    note = (f"At the middle of the cap the simulation gives {fea:.0f} MPa and the plate formula gives {hand:.0f} MPa: {_agree(fea / hand)}. Both hold the cap along the circle of bolts. "
            "The simulation also has the rim outside the bolts, which stiffens it a little. Bolt holes are not modelled.")
    vm, u, six = _even_round(M, u, 0.5 * t)
    return _done(M, vm, u, [(0, 0.0)], fea, sy, [{"at": [0, 0, -t / 2], "vec": [0, 0, 1], "label": f"Pressure, {p:g} MPa", "kind": "pressure"}], [{"at": [rbc, 0, t / 2], "label": "Held at the bolts"}],
                 {"label": "Stress at the middle of the cap", "unit": "MPa", "simulated": fea, "formula": hand}, note, governs=_governs(hand, fea, "it leaves out the rim beyond the bolts, which stiffens the cap"), cut=True, six=six, solid=_behind(_quarter(Cylinder(R, t), R, t), 1))


def _shaft(job, out, s, k=1.0):
    import numpy as np
    from build123d import Compound, Cylinder, Pos
    F, L, a = float(job["radial_load_n"]), float(job["span_mm"]), float(job.get("load_position", 0.5))
    T, d, B = float(job.get("torque_nm", 0.0)) * 1000.0, float(s["shaft_diameter_mm"]), float(s["bearing_data"]["B"])
    if s.get("body_diameter_mm"):
        raise ValueError("the stepped shaft is not drawn, so it is not simulated")
    E, nu, sy = _material(job.get("shaft_material", "1018_cold_drawn"))
    zl, half, r = (a - 0.5) * L, L / 2 + B + 5, d / 2
    gap = min(a, 1 - a) * L                                          # the load and the nearer bearing must not overlap
    w = min(0.5 * d, gap)
    b = min(B, max(0.4 * gap, 2 * (gap - w / 2) * 0.9))
    cuts = sorted({-half, -L / 2 - b / 2, -L / 2 + b / 2, zl - w / 2, zl + w / 2, L / 2 - b / 2, L / 2 + b / 2, half})
    part = Compound([Pos(0, 0, (z0 + z1) / 2) * Cylinder(r, z1 - z0) for z0, z1 in zip(cuts, cuts[1:]) if z1 - z0 > 1e-6])
    vol = math.pi * r * r * 2 * half
    M = _model(part, _size(k * d / 6, vol), scale_r=vol)

    def band(z0, width):
        return lambda x, y, z: (np.abs(z - z0) < width / 2 + 1e-4) & (np.hypot(x, y) > 0.9 * r)

    def even(x, y, z):
        return 1 + 0 * x
    R1, R2 = s["reactions_n"]
    _push(M, band(zl, w), even, 0, F)                                # +x in the shaft's own frame
    _push(M, band(-L / 2, b), even, 0, -R1)
    _push(M, band(L / 2, b), even, 0, -R2)
    if T:                                                            # in at the far end from bearing 2, out at the load
        for sel, sgn in (({"plane": "z", "at": -half}, 1.0), (band(zl, w), -1.0)):
            f = M._traction(M.facets(sel), lambda q: [-q.x[1], q.x[0], 0 * q.x[0]])
            X = M.basis.doflocs
            M.f += f * (sgn * T / float((X[0, 1::3] * f[1::3] - X[1, 0::3] * f[0::3]).sum()))
    _pin(M, (0, -r, -half), "xyz")
    _pin(M, (0, -r, half), "xy")
    _pin(M, (0, r, -half), "x")
    M.solve(E, nu)
    vm, u = _results(M)
    z = M.mesh.p[2]
    for c in (0, 1):                                                 # measure the bend from the two bearings, which stay put
        e1, e2 = (u[np.abs(z - q) < b / 2 + 1e-4, c].mean() for q in (-L / 2, L / 2))
        u[:, c] -= e1 + (e2 - e1) * (z + L / 2) / L
    near = np.abs(z - zl) < w / 2 + 1e-4
    sz, x = M.nodal_stress()[2, 2][near], M.mesh.p[0][near]          # bending stress grows evenly across the bar: fit that line, which a single noisy node cannot move
    fea, hand = abs(float(np.polyfit(x, sz, 1)[0])) * r, float(s["bending_stress_mpa"])
    spread = F * w / 6 / (F * a * (1 - a) * L)                       # beam theory: a load spread over w lowers the mean moment under it by F w / 6
    sag, sag_hand = float(u[near, 0].mean()), float(s["deflection_mm"])
    note = (f"Under the load the simulation gives {fea:.1f} MPa of bending stress and the hand calculation gives {hand:.1f} MPa: {_agree(fea / hand)}. "
            + (f"The hand calculation puts the load on a single point; here it is spread over {w:.1f} mm, which accounts for {100 * spread:.0f}%. " if spread > 0.01 else "") + f"The shaft bends {sag:.3f} mm there in the simulation and {sag_hand:.3f} mm by hand" + (". On a shaft this short and thick, shear adds bend that the hand formula leaves out" if sag / sag_hand > 1.1 else "") + (". The load sits within a shaft's width of a bearing, where the hand formula is only rough" if gap < d else "") + f". A plain rod: no shoulder, keyway or groove is modelled, and each of those raises the stress where it is cut.")
    loads = [{"at": [-r, 0, zl], "vec": [F, 0, 0], "label": f"Load, {F:g} N"}]
    if T:
        loads.append({"at": [0, 0, -half], "vec": [0, 0, T / 1000.0], "label": f"Torque, {T / 1000:g} N m", "kind": "torque"})
    return _done(M, vm, u, [], vm.max(), sy, loads, [{"at": [0, 0, -L / 2], "label": f"Bearing, carries {R1:.0f} N"}, {"at": [0, 0, L / 2], "label": f"Bearing, carries {R2:.0f} N"}],
                 {"label": "Bending stress under the load", "unit": "MPa", "simulated": fea, "formula": hand}, note, compare_disp={"simulated": sag, "formula": sag_hand, "ratio": round(sag / sag_hand, 4)}, solid=Cylinder(r, 2 * half), narrow=r / float(np.hypot(*M.mesh.p[:2]).max()))


def _base_plate(job, out, s, k=1.0):
    import numpy as np
    from build123d import Align, Box, Compound, Pos
    d = next(f for f in sorted(os.listdir(out)) if f.endswith(".design.json"))
    P = _read(os.path.join(out, d))["params"]
    bw, bd_, t = 180.0 + float(job["x_travel_mm"]), float(P["yd"]) + 20.0 + float(job["y_travel_mm"]), float(P["bt"])
    E, nu, sy = _material("aluminium")
    F = sum(float(v) for v in s["masses_kg"].values()) * 9.81 + float(job.get("process_force_n", 0.0)) + 0.625 * float(s.get("base_own_weight_n", 0.0))          # as the check counts the plate's own weight (cad/stage.py)
    ax = 0 if bw >= bd_ else 1                                       # the manifest spans the longer side
    span, width = max(bw, bd_), min(bw, bd_)
    c = (Align.MIN, Align.MIN, Align.MIN)

    def block(lo, hi):
        return Pos(*((lo, 0, 0) if ax == 0 else (0, lo, 0))) * Box(*((hi - lo, width / 2, t) if ax == 0 else (width / 2, hi - lo, t)), align=c)
    M = _model(Compound([block(0, t / 2), block(t / 2, span / 2)]), _size(k * 0.8 * t, span * width * t / 4))
    M.fix({"plane": "x", "at": 0.0}, "x")
    M.fix({"plane": "y", "at": 0.0}, "y")
    M.fix(lambda *q: (np.abs(q[ax] - span / 2) < 1e-4) & (np.abs(q[2]) < 1e-4), "z", on="points")
    _push(M, lambda *q: (np.abs(q[2] - t) < 1e-4) & (q[ax] < t / 2 + 1e-4), lambda x, y, z: 1 + 0 * x, 2, -F / 4)
    M.solve(E, nu)
    vm, u = _results(M)
    under = (M.mesh.p[ax] < 1e-4) & (M.mesh.p[2] < 1e-4)
    fea = float(-u[under, 2].mean())
    hand = F * span ** 3 / (48 * E * float(s.get("base_beam_width_mm", width)) * t ** 3 / 12)
    lim = float(job.get("max_plate_deflection_mm", job.get("resolution_mm") or 0.01))
    note = (f"The middle of the plate sags {fea * 1000:.1f} thousandths of a mm in the simulation and {hand * 1000:.1f} by the beam formula: {_agree(fea / hand)}. "
            "The plate rests on its two far edges only, which is the worst case. Halfway through its thickness a bent plate is neither squeezed nor stretched, so its edge is grey there. Stress is tiny here; how far the plate bends is what sets its thickness. Rails are not modelled.")
    edge = [span / 2, 0, 0] if ax == 0 else [0, span / 2, 0]
    return _done(M, vm, u, [(0, 0.0), (1, 0.0)], vm.max(), sy, [{"at": [0, 0, t], "vec": [0, 0, -F], "label": f"Everything it carries{' and its own weight' if s.get('base_own_weight_n') else ''}, {F:.0f} N"}], [{"at": edge, "label": "Resting edge"}, {"at": [-v for v in edge], "label": "Resting edge"}],
                 {"label": "Sag at the middle", "unit": "mm", "simulated": fea, "formula": hand}, note, disp_limit_mm=lim, solid=Box(bw, bd_, t, align=(Align.CENTER, Align.CENTER, Align.MIN)))


STRESS = {  # verb -> [(sim id, title, part id, solver)]
    "clamp": [("frame-stress", "Stress in the frame", "frame", _clamp_frame)],
    "pressure_vessel": [("cap-stress", "Stress in the cap", "cap_1", _cap), ("tube-stress", "Stress in the tube", "tube", _tube)],
    "shaft_bearing": [("shaft-stress", "Stress in the shaft", "shaft", _shaft)],
    "stage": [("base-stress", "Bend of the base plate", "base", _base_plate)]}


# ---------------------------------------------------------------- the run folder
def pending(verb, parts):
    """placeholders for the simulations that are about to run"""
    have = {p["id"] for p in parts}
    return [{"id": i, "kind": "stress", "title": title, "part": part, "state": "running", "started": time.time()} for i, title, part, _ in STRESS.get(verb, []) if part in have]


def solve(verb, sim_id, job, out, path, k=1.0):
    """one simulation -> finished Sim; the GLB goes to `path`"""
    sid, title, part, fn = next(x for x in STRESS[verb] if x[0] == sim_id)
    t0 = time.time()
    r = fn({x: v for x, v in job.items() if v is not None}, out, _read(os.path.join(out, verb + ".json"), {}), k)
    write_glb(path, *r.pop("surface"))
    solid = r.pop("solid", None)
    if solid is not None:
        from .view import glb
        glb(solid, path[:-4] + "-solid.glb")
    return {"id": sid, "kind": "stress", "title": title, "part": part, "state": "done", **r, "seconds": round(time.time() - t0, 1)}


def _put(root, sim):
    path = os.path.join(root, "view", "view.json")
    v = _read(path)
    if v is None:
        return
    i = next((i for i, s in enumerate(v["sims"]) if s["id"] == sim["id"]), None)
    v["sims"] = v["sims"] + [sim] if i is None else v["sims"][:i] + [sim] + v["sims"][i + 1:]
    _write(path, v)


def stress(root):
    """solve every stress simulation of a finished run, one after the other, putting each in view.json as it lands"""
    a, v = _read(os.path.join(root, "app.json"), {}), _read(os.path.join(root, "view", "view.json"), {})
    if a.get("verb") == "make":          # its picture is the final check's own; only a design that fails has none yet
        for p in [s for s in v.get("sims") or [] if s.get("state") == "running"]:
            try:
                from . import make_view
                for s in make_view.stress(root):
                    _put(root, s)
                got = _read(os.path.join(root, "view", "view.json"))
                got["sims"] = [s for s in got["sims"] if s.get("state") != "running"]
                _write(os.path.join(root, "view", "view.json"), got)
            except Exception as e:  # noqa: BLE001 - the verdict stands without it
                _put(root, failed(p, repr(e)))
        return
    for p in pending(a.get("verb"), v.get("parts", [])):
        try:
            sim = solve(a["verb"], p["id"], a["job"], nearest.folder(root), os.path.join(root, "view", p["id"] + ".glb"))
            sim["glb"] = f"view/{p['id']}.glb"
            if os.path.exists(os.path.join(root, "view", p["id"] + "-solid.glb")):
                sim["solid_glb"] = f"view/{p['id']}-solid.glb"
        except Exception as e:  # noqa: BLE001 - a simulation that fails is shown as failed; it never touches the verdict
            sim = failed(p, repr(e))
        _put(root, sim)


def failed(sim, why=""):
    return {**{k: sim[k] for k in ("id", "kind", "title", "part")}, "state": "failed", "note": "This simulation did not finish. The checks above do not depend on it.", "error": why}


def live(v):
    """True while a simulation of this view is still being solved"""
    return any(s.get("state") == "running" for s in (v or {}).get("sims", []))


def settle(v, gone=False):
    """a view whose worker has gone (or has been silent too long) must not say "running" for ever"""
    for i, s in enumerate((v or {}).get("sims", [])):
        if s.get("state") == "running" and (gone or time.time() - s.get("started", 0) > STALE_S):
            v["sims"][i] = failed(s, "the worker stopped")
    return v


if __name__ == "__main__":      # python -m phlasma.app.sims RUN_ROOT [mesh size factor ...]: solve at several mesh sizes and print the numbers
    import sys
    import tempfile
    A = _read(os.path.join(sys.argv[1], "app.json"))
    import build123d  # noqa: F401 - before Netgen, and not part of the time
    for name, *_ in STRESS[A["verb"]]:
        for factor in [float(x) for x in sys.argv[2:]] or [1.0]:
            MAX_TETS = 9000 / factor ** 3
            r_ = solve(A["verb"], name, A["job"], nearest.folder(sys.argv[1]), os.path.join(tempfile.gettempdir(), name + ".glb"), factor)
            print(json.dumps({"sim": name, "mesh_factor": factor, **{k: r_.get(k) for k in ("elements", "seconds", "max_mpa", "peak_mpa", "max_disp_mm", "compare", "compare_disp")}}))
