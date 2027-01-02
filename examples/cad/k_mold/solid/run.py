#!/usr/bin/env python3
"""Panel stiffness, buckling and seam contact on the K mold pieces: simulation only, nothing built.

usage: run.py [--mold DIR_OR_ZIP] [--job k_mold_reve.job.json] [--bolts bolt_schedule.csv] [--out DIR] [--only TEXT] [-j 1] [--list]
  --mold  the assembled-position STLs: a folder, or the repo's k-mold-reve-assembled-stl.zip. Default: $PHLASMA_KMOLD, else the zip in
          /home/user/concrete-mold-casting. The files are only read and copied to OUT; they never go into this repo (it is public).
  --job   the mold job (density, fill level, skin). Default: $PHLASMA_KMOLD_JOB, else k_mold_reve.job.json two folders above the zip.
  --bolts the mold's bolt schedule: where a bolt really goes in (a pull-only hole holds nothing). Default: bolt_schedule.csv next to the job.
k_mold_solid.json lists the checks. Python instead of a plain verify manifest, because a manifest has no way to say "the wet face" of an STL: here the wet
faces are found with the ray test `mold_fea` uses, and handed to solid_fea / solid_buckling / solid_contact as functions.
Each check runs in its own process (Netgen can crash on an STL), and prints value, limit, verdict and time. OUT/table.json holds everything."""
import argparse
import concurrent.futures as cf
import csv
import glob
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "/home/user/concrete-mold-casting/examples/k-concrete-vessels/rev-e"
TOLS = (0.1, 0.06, 0.03, 0.15, 0.2, 0.3)       # mm: STL clean-up tried in this order until Netgen accepts the piece
G = 9.80665
TAPE_GAP = 0.15                                # mm: faces closer than this carry load. Side seams are 0.10 apart and taped shut, keys are 0.20 apart and not taped (rev e README)
WASHER_R = 8.0                                 # 1/4 in flat washer, 5/8 in OD (seam_bolts.py WASHER_R)


# ---------------------------------------------------------------- pieces
def unpack(src, dst):
    os.makedirs(dst, exist_ok=True)
    for f in glob.glob(os.path.join(dst, "*.stl")):
        os.remove(f)
    if os.path.isdir(src):
        got = {os.path.basename(f): open(f, "rb").read() for f in glob.glob(os.path.join(src, "**", "*.stl"), recursive=True)}
    else:
        z = zipfile.ZipFile(src)
        got = {os.path.basename(n): z.read(n) for n in z.namelist() if n.lower().endswith(".stl")}
    sha = {}
    for n, b in got.items():
        open(os.path.join(dst, n), "wb").write(b)
        sha[n.split("_")[0]] = hashlib.sha256(b).hexdigest()[:12]
    return sha


def load(out, name):
    import trimesh
    f = glob.glob(os.path.join(out, "stl", name + "_*.stl"))
    if len(f) != 1:
        raise SystemExit(f"no piece {name} in {out}/stl")
    return trimesh.load(f[0])


def _mesh_try(f, h, out):
    """Netgen in its own process: a crash costs one try"""
    code = ("import sys,numpy as np; from phlasma.cad import solid_fea as S; m=S.mesh_geometry(sys.argv[1],float(sys.argv[2]));"
            "np.savez(sys.argv[3],**{k:m[k] for k in ('points','tets','faces','face_ids')})")
    return subprocess.run([sys.executable, "-c", code, f, str(h), out], capture_output=True, timeout=300).returncode == 0


def _wild(m, h, out):
    """tets from fTetWild (pytetwild, MPL 2.0, optional: pip install pytetwild, or a folder in $PHLASMA_TETWILD), which takes the STLs that Netgen's crashes on.
    Surface kept within 0.15 mm. It makes coarse elements smaller where walls are thin, so the finer mesh asks for 0.7 x the edge."""
    import importlib
    import types
    for p in [os.environ.get("PHLASMA_TETWILD")] + sys.path:
        if p and os.path.isdir(os.path.join(p, "pytetwild")):
            pkg = types.ModuleType("pytetwild")                                          # its __init__ wants pyvista, which only plots
            pkg.__path__ = [os.path.join(p, "pytetwild")]
            sys.modules["pytetwild"] = pkg
            break
    else:
        return False
    was = os.getcwd()
    os.chdir(os.path.dirname(out))                                                       # it drops __tracked_surface.stl, the mold's shape, where it runs
    W, L = importlib.import_module("pytetwild.PyfTetWildWrapper"), float(np.linalg.norm(m.extents))
    v, c = W.tetrahedralize_mesh(np.ascontiguousarray(m.vertices, np.float64), np.ascontiguousarray(m.faces, np.uint32), True, False, h / L, 0.0, 0.15 / L, 10.0, False, 2, 80, 6, True, False, False,
                                 np.zeros((0, 3)), np.zeros((0, 4), np.int32), np.zeros(0))
    os.chdir(was)
    a = v[c[:, 0]]
    six = np.einsum("ij,ij->i", np.cross(v[c[:, 1]] - a, v[c[:, 2]] - a), v[c[:, 3]] - a)
    c[six < 0] = c[six < 0][:, [0, 2, 1, 3]]
    if abs(abs(six).sum() / 6 / m.volume - 1) > 0.01:
        return False
    used, back = np.unique(c, return_inverse=True)
    np.savez(out, points=v[used], tets=back.reshape(c.shape), by="fTetWild")
    return True


def _whole(m):
    """fTetWild can leave a few elements that hang on nothing, or on one edge: a loose crumb makes the static answer meaningless. Keep the one body joined face to face"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    t = m["tets"]
    F = np.sort(t[:, [[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]]].reshape(-1, 3), axis=1)
    o = np.lexsort(F.T)
    k = (F[o[1:]] == F[o[:-1]]).all(1)
    lab = connected_components(coo_matrix((np.ones(k.sum()), (o[1:][k] // 4, o[:-1][k] // 4)), shape=(len(t),) * 2), directed=False)[1]
    n = np.bincount(lab)
    if n.max() < 0.999 * len(t):
        raise RuntimeError(f"the mesh is in pieces of {sorted(n.tolist())[-3:]} elements")
    used, back = np.unique(t[lab == n.argmax()], return_inverse=True)
    return {"points": m["points"][used], "tets": back.reshape(-1, 4)}


def tets(out, name, h, only_wild=False):
    """tet mesh of a piece at size h; the STL is cleaned by at most tol first (edges shorter than that, flat spots), which real exports need"""
    import manifold3d as mf
    import trimesh
    npz = os.path.join(out, "mesh", f"{name}_{h:g}{'w' * only_wild}.npz")
    os.makedirs(os.path.dirname(npz), exist_ok=True)
    wild = os.path.join(out, "mesh", name + ".wild")                                     # Netgen gave up on this piece before
    if not os.path.exists(npz):
        m = load(out, name)
        M = mf.Manifold(mf.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))
        for tol in () if only_wild or os.path.exists(wild) else TOLS:
            o = M.simplify(tol).to_mesh()
            f = os.path.join(out, "mesh", f"{name}_{tol:g}.stl")
            trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts)).export(f)
            if _mesh_try(f, h, npz):
                break
        else:
            if not _wild(m, h if h > 10 else 0.7 * h, npz):
                raise RuntimeError(f"Netgen cannot mesh {name} at {h:g} mm with any clean-up from {min(TOLS)} to {max(TOLS)} mm, and fTetWild is not there or failed")
            if not only_wild:
                open(wild, "w").close()
    d = np.load(npz)
    m = {k: d[k] for k in d.files if k != "by"}
    return m if "faces" in m else _whole(m)


# ---------------------------------------------------------------- where the concrete presses, and what holds the piece
class Skin:
    """a surface as evenly spread points with normals, about one every `step` mm. trimesh's own ray test needs all 15 GB here (no embree)"""

    def __init__(self, m, step):
        import trimesh
        from scipy.spatial import cKDTree
        self.p, f = trimesh.sample.sample_surface(m, int(4 * m.area / step ** 2), seed=6)
        self.n, self.tree, self.step = m.face_normals[f], cKDTree(self.p), step

    def ahead(self, P, n, first, last):
        """distance along n to this surface, to about one step; 1e9 if none between first and last"""
        d = np.full(len(P), 1e9)
        for s in np.arange(first, last + 1e-9, self.step):
            k = np.nonzero(d > 1e8)[0]
            q = self.tree.query(P[k] + s * n[k], distance_upper_bound=self.step)[0]
            d[k[np.isfinite(q)]] = s
        return d

    def on(self, P, off, side=2.5):
        """is P on this surface: within off along its normal and side across it"""
        ok = np.zeros(len(P), bool)
        d, i = self.tree.query(P, distance_upper_bound=side)
        k = np.isfinite(d)
        ok[k] = np.abs(((P[k] - self.p[i[k]]) * self.n[i[k]]).sum(1)) < off
        return ok


class Piece:
    def __init__(self, out, job, name, c_gap=TAPE_GAP):
        import trimesh
        from scipy.spatial import cKDTree
        self.name, self.m = name, load(out, name)
        names = [os.path.basename(f).split("_")[0] for f in glob.glob(os.path.join(out, "stl", "*.stl"))]
        core = re.compile(job["groups"]["core"])
        self.core = bool(core.match(name))
        near, far = [], []
        for n in names:
            x = load(out, n) if n != name and not n.startswith("HD") else None
            if x is not None and np.all(x.bounds[0] < self.m.bounds[1] + 40) and np.all(x.bounds[1] > self.m.bounds[0] - 40):
                (near if bool(core.match(n)) == self.core else far).append(x)
        s = self.m.subdivide_to_size(max_edge=7.5, max_iter=12)
        c, n, A = s.triangles_center, s.face_normals, s.area_faces
        d = Skin(trimesh.util.concatenate(far), 2.0).ahead(c, n, 4.0, 35.0)
        d[Skin(trimesh.util.concatenate(near), 2.0).ahead(c, n, 2.0, 35.0) < d - 2.0] = 1e9   # a neighbour is in between: not the wall gap
        self.top = min(float(job["fill_level"]), float(job.get("skin_z_max", 1e9)))
        wet = (d > 8.0) & (d < 35.0) & (c[:, 2] < self.top)                                     # the wall is 19 mm: mold_fea's window
        self.wet, self.H, self.rho = s.submesh([np.nonzero(wet)[0]], append=True), float(job["fill_level"]), float(job["density"])
        self.wet_skin = Skin(self.wet, 1.0)
        p = self.rho * G * (self.H - c[:, 2]) * 1e-9
        self.push = -(n * (p * A)[:, None])[wet].sum(0)
        self.bolts = [b for b in job["_bolts_in"] if name in b["pieces"]]
        self.touch = None
        if self.core:                                                                           # held where it is pressed into its neighbours, as in mold_fea
            P, fi = trimesh.sample.sample_surface(self.m, 20000, seed=6)
            pn = self.m.face_normals[fi]
            k = pn @ (self.push / np.linalg.norm(self.push)) > 0.1
            on = Skin(trimesh.util.concatenate(near), 1.0).on(P[k], c_gap)
            self.touch_cm2 = float(on.sum() * self.m.area / 20000 / 100)
            self.touch = cKDTree(P[k][on]) if on.sum() > 3 else None

    def p_at(self, z):
        return self.rho * G * max(self.H - z, 0.0) * 1e-9

    def is_wet(self, x, y, z, zmax=1e9, zmin=-1e9):
        P = np.stack([np.ravel(x), np.ravel(y), np.ravel(z)], 1)
        ok = (P[:, 2] <= zmax) & (P[:, 2] >= zmin) & self.wet_skin.on(P, 0.4)                    # the clean-up moves a face by up to 0.3 mm
        return ok.reshape(np.shape(x))

    def loads(self, n=6):
        """fluid pressure as a staircase: step k presses dp on every wet face below z_k (at most dp/2 off the true pressure)"""
        lo, hi = float(self.wet.bounds[0][2]), min(float(self.wet.bounds[1][2]), self.top)
        zs = np.linspace(hi, lo, n + 1)
        out, last = [], 0.0
        for a, b in zip(zs[:-1], zs[1:]):
            p = self.p_at(0.5 * (a + b))
            out.append({"select": (lambda x, y, z, a=a: self.is_wet(x, y, z, zmax=a + 1e-6)), "pressure": p - last})
            last = p
        return out

    def held(self, x, y, z, skip=None):
        """under the bolts' washers (5 mm round each 7.1 mm hole, mold_fea's rule); a core piece also on the faces that the push presses on a neighbour"""
        P = np.stack([np.ravel(x), np.ravel(y), np.ravel(z)], 1)
        ok = np.zeros(len(P), bool)
        for b in self.bolts:
            if skip is None or not skip(b):
                Q = P - b["at"]
                a = Q @ b["axis"]
                ok |= (np.linalg.norm(Q - a[:, None] * b["axis"], axis=1) < 3.55 + 5.0) & (np.abs(a) < b["grip"] + 1.0)
        if self.touch is not None:
            ok |= np.isfinite(self.touch.query(P, distance_upper_bound=2.7)[0])
        return ok.reshape(np.shape(x))


def row(name, text, value, op, limit, unit):
    ok = bool(math.isfinite(value) and (value >= limit if op == ">=" else value <= limit))
    return {"text": f"{name}: {text}", "value": float(value), "op": op, "limit": limit, "unit": unit, "pass": ok}


# ---------------------------------------------------------------- the checks
def stiffness(c, out, job):
    """static bending of one piece under the full liquid head; deflection and stress judged on the finer mesh moved by the mesh change"""
    from scipy.spatial import cKDTree
    from phlasma.cad import solid_fea as SF
    P, res = Piece(out, job, c["piece"]), []
    if c.get("hold") == "bolts":
        P.touch = None
    for h in c["h_mm"]:
        m = tets(out, c["piece"], h)
        M = SF.Model(m["points"], m["tets"])
        M.fix(P.held)
        fac = M.facets(P.is_wet)
        M.f += M._traction(fac, lambda w: -P.rho * G * np.clip(P.H - w.x[2], 0, None) * 1e-9 * w.n)
        force = np.array([M.f[k::3].sum() for k in range(3)])
        M.solve(c["E_mpa"], c.get("nu", 0.38))
        vm, U = M.von_mises(M.nodal_stress()), np.linalg.norm(M.u.reshape(-1, 3), axis=1)
        X = M.mesh.p.T
        fixed = np.unique(np.array(list(M.fixed)) // 3)
        far = cKDTree(M.basis.doflocs[:, 3 * fixed].T).query(X)[0] > 6.0             # mold_fea's support_clear_mm
        res.append({"h_mm": h, "dofs": int(M.basis.N), "load_n": float(np.linalg.norm(force)), "load_from_stl_n": float(np.linalg.norm(P.push)), "defl_mm": float(U.max()),
                    "stress_mpa": float(vm[far].max()), "stress_at": X[far][int(vm[far].argmax())].round(1).tolist(), "stress_at_supports_mpa": float(vm.max())})
    a, b = res[0], res[-1]
    w, s = (b[k] + abs(b[k] - a[k]) for k in ("defl_mm", "stress_mpa"))
    lim = c["limits"]
    return [row(c["name"], f"panel moves {w:.3g} mm at most ({b['defl_mm']:.3g} on the finer mesh)", w, "<=", lim["deflection_mm"], "mm"),
            row(c["name"], f"bending stress {s:.3g} MPa ({b['stress_mpa']:.3g} on the finer mesh), more than 6 mm from a support", s, "<=", lim["stress_mpa"], "MPa"),
            row(c["name"], "load on the mesh against the load on the STL", abs(b["load_n"] / b["load_from_stl_n"] - 1), "<=", 0.05, "relative"),
            row(c["name"], "deflection change between the meshes", abs(b["defl_mm"] - a["defl_mm"]) / b["defl_mm"], "<=", 0.1, "relative")], res


def buckling(c, out, job):
    """linear buckling of one piece under the full liquid head.
    The print's strength stands in for a yield stress; the 10 MPa panel limit is judged in the stiffness check, which leaves out the peaks at the supports' edges."""
    from phlasma.cad import solid_buckling as B
    P = Piece(out, job, c["piece"])
    h1, h2 = c["h_mm"]
    ms = {h: tets(out, c["piece"], h, c.get("mesher") == "fTetWild") for h in (h1, h2)}
    B.SC.mesh_curved = lambda src, h, *a, **k: {"maxh_used": h, "solids": 1, **ms[h]}        # the spec can only name a file: hand over the meshes made above
    stl = glob.glob(os.path.join(out, "stl", c["piece"] + "_*.stl"))[0]
    t, R = c["skin_mm"], c["radius_mm"]
    spec = {"name": c["name"], "geometry": stl, "maxh_mm": h1, "refine": h2, "E_mpa": c["E_mpa"], "nu": c.get("nu", 0.38), "yield_mpa": c["limits"]["strength_mpa"], "min_peak_yield_factor": 1.0,
            "fixes": [{"select": P.held}], "loads": P.loads(), "min_load_factor": c["min_load_factor"], "knockdown": round(B.cylinder_knockdown(R, t), 3), "max_mesh_change": c.get("max_mesh_change", 0.1)}
    r = B.buckling_check(spec, "")
    return [{k: q[k] for k in ("text", "value", "op", "limit", "unit", "pass")} for q in r["rows"]], r.get("result")


def rod(c, out, job):
    """a plain bar or beam from two numbers, for the hold-down; loads in N, mm"""
    from build123d import Box, Cylinder, export_step
    from phlasma.cad import solid_buckling as B
    f = os.path.join(out, "mesh", re.sub(r"\W+", "_", c["name"]) + ".step")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    s = c["shape"]
    export_step(Cylinder(s["d_mm"] / 2, s["length_mm"]) if "d_mm" in s else Box(s["length_mm"], s["b_mm"], s["h_mm"]), f)
    r = B.buckling_check({"name": c["name"], "geometry": f, **c["spec"]}, "")
    return [{k: q[k] for k in ("text", "value", "op", "limit", "unit", "pass")} for q in r["rows"]], r.get("result")


def seam_plane(c, job):
    """normal and a point of a flat seam, from the schedule's bolts through it"""
    b = [b for b in job["_bolts_in"] if b["pieces"] == set(c["seam"])]
    if not b:
        raise SystemExit(f"no bolt between {c['seam']} in the schedule")
    n = b[0]["axis"] * np.sign(b[0]["axis"][np.argmax(np.abs(b[0]["axis"]))])
    return n, np.mean([q["at"] for q in b], axis=0)


def seam_gap(P, n, p0):
    """how far the piece's seam face is from the seam plane (the seams are cut 0.1 mm apart)"""
    k = np.abs(P.m.face_normals @ n) > 0.999
    d = (P.m.triangles_center[k] - p0) @ n
    w = P.m.area_faces[k]
    k = np.abs(d) < 0.35
    return float(abs((d[k] * w[k]).sum() / w[k].sum()))


def seam(c, out, job):
    """two real pieces (or one against a rigid plane) pressed together by their bolts while the concrete pushes them: does a gap run through the flange?"""
    from phlasma.cad import solid_contact as C
    n, p0 = seam_plane(c, job)
    here = [b for b in job["_bolts_in"] if b["pieces"] == set(c["seam"])]
    on = lambda b: b["pieces"] == set(c["seam"])  # noqa: E731       the bolts through this seam
    bolts, bodies = [b["at"] for b in here], {}
    pcs = []
    for nm in c["pieces"]:
        P = Piece(out, job, nm)
        pcs.append(P)

        def washer(x, y, z, b=None):
            Q = np.stack([x, y, z], -1) - b
            a = Q @ n
            return (np.linalg.norm(Q - a[..., None] * n, axis=-1) < WASHER_R + 1.0) & (np.abs(a) > 5.0) & (np.abs(a) < 12.0)
        others = (lambda x, y, z, P=P: P.held(x, y, z, skip=on) & (np.abs((np.stack([x, y, z], -1) - p0) @ n) > 14.0))
        b = {"mesh": (lambda scale, nm=nm: tets(out, nm, round(c["h_mm"][0] * scale, 2))), "E_mpa": c["E_mpa"], "nu": c.get("nu", 0.38), "yield_mpa": c["limits"]["stress_mpa"],
             "fixes": [{"select": others}], "loads": P.loads(4)}
        side = float(np.sign((P.m.centroid - p0) @ n))
        for q in bolts:
            sel = lambda x, y, z, q=q: washer(x, y, z, q)  # noqa: E731
            if c["preload_n"] is None:
                b["fixes"].append({"select": sel})
            else:
                b["loads"].append({"select": sel, "force": (-side * n * c["preload_n"]).tolist()})
        bodies[nm] = b
    plane = {"plane": {"point": p0.tolist(), "normal": n.tolist()}, "tol": 0.25}
    a = c["pieces"][0]
    gap = sum(seam_gap(q, n, p0) for q in pcs)
    k = {"name": "seam", "a": a, "select_a": plane, "search_mm": 3.0, "must_stay_closed": 0.01, "clearance_mm": -gap}   # tape fills the gap: the seam starts shut
    k.update({"b": c["pieces"][1], "select_b": plane} if len(c["pieces"]) > 1 else
             {"rigid": {"plane": {"point": p0.tolist(), "normal": (n * np.sign((Piece(out, job, a).m.centroid - p0) @ n)).tolist()}}})
    spec = {"name": c["name"], "bodies": bodies, "contacts": [k]}
    along = np.array(c["along"], float)
    runs = []
    for scale in (1.0, 1 / 1.5):
        cm, r = C.solve_spec(C._normalise(spec), "", scale)
        p = cm.pairs[0]
        X, g = p.S.mesh.p[:, p.nodes].T, np.maximum(p.nodal_g, 0.0)
        g = np.where(p.act, 0.0, g)
        s = X @ along
        lo, hi = c["span"]
        st = np.arange(lo, hi + 1e-9, c.get("station_mm", 10.0))
        mid = 0.5 * (st[:-1] + st[1:])
        through = np.array([g[(s >= a_) & (s < b_)].min() if ((s >= a_) & (s < b_)).any() else np.nan for a_, b_ in zip(st[:-1], st[1:])])
        runs.append({"kkt": r["kkt"], "dofs": {q: v["dofs"] for q, v in r["bodies"].items()}, "contact": {q: r["contacts"][0][q] for q in ("closed_fraction", "normal_force_n", "peak_pressure_mpa", "slave_nodes")},
                     "max_von_mises_mpa": {q: [v["max_von_mises_mpa"], v["max_von_mises_at"]] for q, v in r["bodies"].items()}, "station_mm": mid.round(1).tolist(), "through_gap_mm": through.round(4).tolist(),
                     "worst_gap_mm": float(np.nanmax(through)), "widest_gap_mm": float(g.max())})
    a_, b_ = runs
    w = b_["worst_gap_mm"] + abs(b_["worst_gap_mm"] - a_["worst_gap_mm"])
    return [row(c["name"], "the contact solution settles and balances", max(float(b_["kkt"]["max"]), float(a_["kkt"]["max"])), "<=", 1e-6, "relative"),
            row(c["name"], f"gap that runs right through the flange between the bolts: {w:.3g} mm ({b_['worst_gap_mm']:.3g} on the finer mesh)", w, "<=", c["limits"]["leak_gap_mm"], "mm")], runs


def faces(P, out, gap=0.6):
    """flat faces of a core piece that lie within `gap` of a neighbour: area, real gap, and whether they face the push (+1) or look away from it (-1)"""
    import trimesh
    p, f = trimesh.sample.sample_surface(P.m, 60000, seed=6)
    N, cm2, u, got = P.m.face_normals[f], P.m.area / 60000 / 100, P.push / np.linalg.norm(P.push), []
    for path in sorted(glob.glob(os.path.join(out, "stl", "*.stl"))):
        n = os.path.basename(path).split("_")[0]
        x = trimesh.load(path) if n != P.name and not n.startswith("HD") else None
        if x is None or np.any(x.bounds[0] > P.m.bounds[1] + 1) or np.any(x.bounds[1] < P.m.bounds[0] - 1):
            continue
        S = Skin(x, 1.0)
        d, i = S.tree.query(p, distance_upper_bound=2.5)
        ok = np.nonzero(np.isfinite(d))[0]
        g = ((S.p[i[ok]] - p[ok]) * N[ok]).sum(1)
        ok, g = (q[((S.n[i[ok]] * N[ok]).sum(1) < -0.95) & (np.abs(g) < gap)] for q in (ok, g))
        for q in np.unique(N[ok].round(1), axis=0):
            k = (N[ok].round(1) == q).all(1)
            if k.sum() * cm2 > 0.3:
                got.append({"neighbour": n, "normal": (q + 0.0).tolist(), "cm2": round(k.sum() * cm2, 2), "gap_mm": round(float(np.median(g[k])), 3), "faces_push": round(float((N[ok][k] @ u).mean()), 3)})
    return got


def support(c, out, job):
    """what really holds a core key against the concrete: the faces near a neighbour, and the clamp its bolts need if they alone hold the push along `direction` by friction"""
    P, v = Piece(out, job, c["piece"]), np.array(c["direction"], float)
    f = abs(float(P.push @ v / np.linalg.norm(v)))
    across = [b for b in P.bolts if abs(b["axis"] @ v) < 0.5 * np.linalg.norm(v)]           # a bolt along the push clamps nothing against it
    need = f / max(len(across), 1) / c["friction"]
    return [row(c["name"], f"its {len(across)} bolts across the push need {need:.3g} N of clamp each to hold {f:.3g} N of inward push by friction {c['friction']:g}", need, "<=", c["preload_n"], "N")], \
        {"push_n": P.push.round(1).tolist(), "bolts": [b["id"] for b in P.bolts], "faces": faces(P, out)}


def rests(c, out, job):
    """a neck key as it really sits: hung on its two key bolts as a hinge (their friction cannot hold the turning moment), turned by the concrete until its bottom
    lands on the piece below. That gap is measured on the STLs; the sides, 0.2 mm off and looking away from the push, never touch."""
    from phlasma.cad import solid_contact as C
    P = Piece(out, job, c["piece"])
    low = [q for q in faces(P, out) if q["neighbour"] == c["on"] and q["normal"][2] < -0.95][0]
    z0 = float(P.m.bounds[0][2])
    hinge = lambda x, y, z: np.any([(np.linalg.norm(np.stack([x, y, z]) - (b["at"] + (np.stack([x, y, z], -1) - b["at"]) @ b["axis"][:, None] * b["axis"]).T, axis=0) < 3.9) & (np.abs((np.stack([x, y, z], -1) - b["at"]) @ b["axis"]) < b["grip"]) & (z > b["at"][2] + 2.9) for b in P.bolts], axis=0)  # noqa: E731
    spec = {"name": c["name"], "bodies": {c["piece"]: {"mesh": lambda s: tets(out, c["piece"], c["h_mm"][0 if s == 1 else 1]), "E_mpa": c["E_mpa"], "nu": 0.38, "yield_mpa": c["limits"]["stress_mpa"],
            "fixes": [{"select": hinge, "on": "points"}], "loads": P.loads(6)}},
            "contacts": [{"name": "bottom", "a": c["piece"], "select_a": {"plane": "z", "at": z0, "tol": 0.3}, "rigid": {"plane": {"point": [0, 0, z0 - max(low["gap_mm"], 0)], "normal": [0, 0, 1]}}, "search_mm": 3.0, "must_stay_closed": 0.001}]}
    runs = []
    for k in (1.0, 1 / 1.5):
        cm, r = C.solve_spec(C._normalise(spec), "", k)
        B = cm.bodies[c["piece"]]
        vm, U = B.von_mises(B.nodal_stress()), np.linalg.norm(np.asarray(B.u).reshape(-1, 3), axis=1)
        X = B.mesh.p.T
        far = np.min([np.linalg.norm(X - b["at"] - ((X - b["at"]) @ b["axis"])[:, None] * b["axis"], axis=1) for b in P.bolts], axis=0) > 3.55 + 5 + 6
        runs.append({"kkt": r["kkt"]["max"], "defl_mm": float(U.max()), "stress_mpa": float(vm[far].max()), "stress_at": X[far][vm[far].argmax()].round(1).tolist(), "on_bottom_n": r["contacts"][0]["normal_force_n"], "closed": r["contacts"][0]["closed_fraction"], "gap_mm": low["gap_mm"]})
    a, b = runs
    w, t = (b[q] + abs(b[q] - a[q]) for q in ("defl_mm", "stress_mpa"))
    return [row(c["name"], "the contact solution settles and balances", max(a["kkt"], b["kkt"]), "<=", 1e-6, "relative"),
            row(c["name"], f"moves {w:.3g} mm at most ({b['defl_mm']:.3g} on the finer mesh), {b['on_bottom_n']:.3g} N on {c['on']}", w, "<=", c["limits"]["deflection_mm"], "mm"),
            row(c["name"], f"bending stress {t:.3g} MPa ({b['stress_mpa']:.3g} on the finer mesh), more than 6 mm from the bolts", t, "<=", c["limits"]["stress_mpa"], "MPa")], runs


def bearing(P, b, n, side):
    """where the piece's flat face under this washer really is, along n from the bolt's middle"""
    X, k = P.m.triangles_center - b["at"], P.m.face_normals @ n * side > 0.999
    a = X @ n
    k &= (np.linalg.norm(P.m.vertices[P.m.faces] - b["at"] - ((P.m.vertices[P.m.faces] - b["at"]) @ n)[..., None] * n, axis=2).min(1) < WASHER_R) & (np.abs(a * side - b["grip"] / 2) < 1.0)
    if not k.any():
        raise RuntimeError(f"no flat face of {P.name} under the washer of {b['id']}")
    return float((a[k] * P.m.area_faces[k]).sum() / P.m.area_faces[k].sum())


def flattened(m, here, at, n):
    """fTetWild keeps a face within 0.15 mm; solid_bolted_fe wants the one under a washer within 0.02: move those nodes onto it"""
    X = m["points"].copy()
    for b in here:
        Q = X - b["at"]
        a = Q @ n
        k = (np.linalg.norm(Q - a[:, None] * n, axis=1) < WASHER_R + 4) & (np.abs(a - at[b["id"]]) < 0.2)
        X[k] += (at[b["id"]] - a[k])[:, None] * n
    return {**m, "points": X}


def bolted(c, out, job):
    """a seam with real bolts (solid_bolted_fe): preload, slip, bearing under the washers. PROVISIONAL: that module has open findings."""
    from phlasma.cad import solid_bolted_fe as BF
    n, p0 = seam_plane(c, job)
    here = [b for b in job["_bolts_in"] if b["pieces"] == set(c["seam"])]
    bodies, pcs = {}, [Piece(out, job, q) for q in c["pieces"]]
    s = {P.name: float(np.sign((P.m.centroid - p0) @ n)) for P in pcs}
    at = {P.name: {b["id"]: bearing(P, b, n, s[P.name]) for b in here} for P in pcs}
    for P in pcs:
        others = lambda x, y, z, P=P: P.held(x, y, z, skip=lambda b: b["pieces"] == set(c["seam"]))  # noqa: E731
        bodies[P.name] = {"mesh": (lambda scale, nm=P.name: flattened(tets(out, nm, round(c["h_mm"][0] * scale, 2), True), here, at[nm], n)), "E_mpa": c["E_mpa"], "nu": c.get("nu", 0.38), "yield_mpa": c["limits"]["strength_mpa"], "fixes": [{"select": others}], "loads": P.loads(4)}
    plane = {"plane": {"point": p0.tolist(), "normal": n.tolist()}, "tol": 0.25}
    a, b = c["pieces"]
    spec = {"name": c["name"], "bodies": bodies, "contacts": [{"name": "seam", "a": a, "select_a": plane, "b": b, "select_b": plane, "search_mm": 3.0, "friction": c["friction"], "clearance_mm": -sum(seam_gap(q, n, p0) for q in pcs)}],
            "bolts": [{"name": q["id"], "d_mm": 6.35, "pitch_mm": 1.27, "bearing_d_mm": 11.11, "proof_mpa": c["bolt_proof_mpa"], "yield_mpa": c["bolt_yield_mpa"], "washer": {"d_mm": 15.875, "t_mm": 1.6}, "preload_n": c["preload_n"],
                       "head": {"body": a, "at": (q["at"] + n * at[a][q["id"]]).tolist()}, "nut": {"body": b, "at": (q["at"] + n * at[b][q["id"]]).tolist()}} for q in here], **c.get("spec", {})}
    r = BF.bolted_fe_check(spec, "")
    return [{k: q[k] for k in ("text", "value", "op", "limit", "unit", "pass")} for q in r["rows"]], r.get("result")


KINDS = {"stiffness": stiffness, "buckling": buckling, "rod": rod, "seam": seam, "support": support, "bolted": bolted, "rests": rests}


def child(path):
    q = json.load(open(path))
    q["job"]["_bolts_in"] = [{"id": b["id"], "pieces": set(b["pieces"].split("/")), "at": np.array([float(b[k]) for k in ("x_mm", "y_mm", "z_mm")]), "axis": (lambda v: v / np.linalg.norm(v))(np.array([float(b[k]) for k in ("ax", "ay", "az")])),
                              "grip": float(b["grip_mm"])} for b in q["job"]["_schedule"]]
    rows, detail = KINDS[q["case"]["kind"]](q["case"], q["out"], q["job"])
    json.dump({"rows": rows, "detail": detail}, open(path + ".out", "w"), default=float)


def one(task):
    c, out, job = task
    f = os.path.join(out, "runs", re.sub(r"[^A-Za-z0-9]+", "_", c["name"]) + ".json")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    json.dump({"case": c, "out": out, "job": job}, open(f, "w"))
    if os.path.exists(f + ".out"):
        os.remove(f + ".out")
    t = time.time()
    try:
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", f], capture_output=True, text=True, timeout=float(c.get("time_limit_s", 1800)), env={**os.environ, "OPENBLAS_NUM_THREADS": "1"})
        err = None if p.returncode == 0 else f"exit {p.returncode}: {p.stderr.strip()[-500:]}"
    except subprocess.TimeoutExpired:
        err = "time limit"
    r = json.load(open(f + ".out")) if err is None else {"rows": [], "detail": None}
    return {"name": c["name"], "kind": c["kind"], "note": c.get("note"), "seconds": round(time.time() - t, 1), "pass": bool(r["rows"]) and all(q["pass"] for q in r["rows"]), "error": err, **r}


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        return child(sys.argv[2])
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mold", default=os.environ.get("PHLASMA_KMOLD") or os.path.join(REPO, "stl", "k-mold-reve-assembled-stl.zip"))
    ap.add_argument("--job", default=os.environ.get("PHLASMA_KMOLD_JOB") or os.path.join(REPO, "k_mold_reve.job.json"))
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "k_mold_solid"))
    ap.add_argument("--only", default="")
    ap.add_argument("-j", type=int, default=1)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--bolts", default=None)
    a = ap.parse_args()
    man = json.load(open(os.path.join(HERE, "k_mold_solid.json")))
    cases = [{**man["defaults"], **c} for c in man["checks"] if a.only in c["name"]]
    if a.list:
        print(*(f"{c['kind']:<10}{c['name']}" for c in cases), sep="\n")
        return 0
    out = os.path.abspath(a.out)
    if out.startswith(os.path.abspath(os.path.join(HERE, *[".."] * 4))):
        raise SystemExit("--out must be outside this repo: it receives copies of the mold's STLs")
    sha = unpack(a.mold, os.path.join(out, "stl"))
    stamp, mark = json.dumps(sha, sort_keys=True), os.path.join(out, "mesh", "from.json")
    if not os.path.exists(mark) or open(mark).read() != stamp:                       # other STLs: old meshes are of no use
        for f in glob.glob(os.path.join(out, "mesh", "*")):
            os.remove(f)
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        open(mark, "w").write(stamp)
    job, res = json.load(open(a.job)), []
    sched = a.bolts or os.path.join(os.path.dirname(os.path.abspath(a.job)), "bolt_schedule.csv")
    job["_schedule"] = [q for q in csv.DictReader(open(sched)) if q["use"] == "bolt"]
    with cf.ThreadPoolExecutor(a.j) as ex:
        for r in ex.map(one, [(c, out, job) for c in cases]):
            res.append(r)
            print(f"{'PASS' if r['pass'] else 'FAIL'}  {r['kind']:<10}{r['name']}  ({r['seconds']:.0f} s)", *("      " + ("" if q["pass"] else "FAIL ") + f"{q['text']} (limit {q['op']} {q['limit']:g} {q['unit']})" for q in r["rows"]),
                  *(["      " + r["error"]] if r["error"] else []), sep="\n", flush=True)
    json.dump({"mold": os.path.abspath(a.mold), "sha256_12": sha, "checks": res, "simulation_only": True}, open(os.path.join(out, "table.json"), "w"), indent=1)
    print(f"{sum(r['pass'] for r in res)} of {len(res)} checks pass; table: {out}/table.json. Simulation only, nothing built.")
    return 0 if all(r["pass"] for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
