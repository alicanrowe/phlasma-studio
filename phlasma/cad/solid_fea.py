"""3D linear-elastic solid FEA of an arbitrary part (STEP, BREP, STL, a build123d shape or a raw tet mesh): simulation only, nothing built.

Pipeline: tet mesh -> 10-node quadratic tetrahedra (P2) -> linear elasticity -> fixed regions and loads picked by simple geometric
selectors -> max von Mises, max displacement, reaction balance, factor of safety against yield (materials.py).

Meshing is Netgen (`pip install netgen-mesher`, LGPL-2.1, release 6.2.2608, 2026; github.com/NGSolve/netgen), which reads STEP/BREP
through its own OpenCASCADE and STL natively, and keeps the CAD face numbers so loads can be put on a CAD face. It is an optional
runtime import, never vendored. Rejected: TetGen/meshpy (AGPL-3), gmsh (GPL-2+), pytetwild (MPL-2.0, but needs pyvista/VTK and
remeshes the surface so CAD faces are lost). The solver is scikit-fem (BSD-3) with scipy SuperLU for small systems and pyamg
(MIT) smoothed-aggregation preconditioned CG with the six rigid-body modes for large ones.

Units: mm, N, MPa. Stress is reported two ways: nodal-averaged (what most CAD simulators plot) and the raw element value at the
element corners (an upper bound on the averaged value). Geometry is straight-sided tets, so curved faces are faceted at the mesh
size; refine (or use `refine` to run a convergence row) before trusting a peak.

Selectors (all in mm):
  {"plane": "x"|"y"|"z", "at": v, "tol": t}           points with |coord - v| <= tol (tol default 1e-6 x part size)
  {"plane": {"point": [..], "normal": [..]}, "tol": t} points on a general plane
  {"box": [[xmin, ymin, zmin], [xmax, ymax, zmax]]}    points inside an axis-aligned box
  {"near": [x, y, z], "radius": r}                     points within r of a point
  {"cad_face": n}                                      boundary triangles on CAD face n (Netgen face number, 1-based)
  a Python callable f(x, y, z) -> bool array            (Python API only)
A boundary triangle is selected when all three corners satisfy the selector.
Fixes: {"select": sel, "dofs": "xyz" (default) or any subset, "on": "faces" (default) or "points"} -- "points" constrains every
P2 node the selector picks, for edge or point supports. Loads: {"select": sel, "force": [Fx, Fy, Fz]} (total force, spread as a
uniform traction over the selected area) or {"select": sel, "pressure": p} (p > 0 pushes into the surface)."""
import json
import math
import os
import tempfile

import numpy as np
from scipy.sparse.linalg import splu

LABEL = "simulation only, nothing built"
DIRECT_MAX_DOFS = 60000  # MY CHOICE: above this the pyamg iterative solver is used. Measured 17 Dec 2026 on NAFEMS LE10 at 71k dofs:
#                          SuperLU 71 s, pyamg SA+CG 11 s (37 iterations), same answer to 1e-12
AMG_MAXITER = 300        # MY CHOICE
MAX_TOL_REL = 0.02       # MY CHOICE: a selector tolerance above 2 % of the part size is a mistake (a tol of 290 mm on a 300 mm strut held all of it, 1 Jan 2027)


# ---------------------------------------------------------------- meshing
def _netgen_mesh_to_arrays(ngm):
    p = np.asarray(ngm.Coordinates(), dtype=float)
    t = np.asarray(ngm.Elements3D().NumPy()["nodes"], dtype=np.int64)[:, :4] - 1
    tri = ngm.Elements2D().NumPy()
    faces = np.asarray(tri["nodes"], dtype=np.int64)[:, :3] - 1
    fidx = np.asarray(tri["index"], dtype=np.int64)
    used = np.unique(t)
    remap = -np.ones(len(p), dtype=np.int64)
    remap[used] = np.arange(len(used))
    keep = np.all(remap[faces] >= 0, axis=1)
    return p[used], remap[t], remap[faces[keep]], fidx[keep]


def _glued(geo):
    """a multi-solid CAD file (a part split into regions) is glued so the solids share their touching faces and the mesh is conformal."""
    sh = getattr(geo, "shape", None)
    if sh is None or len(sh.solids) < 2:
        return geo
    from netgen.occ import OCCGeometry, Glue
    return OCCGeometry(Glue(list(sh.solids)))


def _mesh_here(src, maxh, grading, finer=()):
    """mesh a CAD file path or a netgen.occ shape in this process"""
    from netgen.occ import OCCGeometry
    if isinstance(src, str):
        ext = os.path.splitext(src)[1].lower()
        if ext == ".stl":
            from netgen.stl import STLGeometry
            geo = STLGeometry(src)
        elif ext in (".step", ".stp", ".brep", ".iges", ".igs"):
            geo = OCCGeometry(src)
        else:
            raise ValueError(f"solid_fea: unknown geometry file type {ext!r}")
    else:
        geo = OCCGeometry(src)
    from netgen.meshing import MeshingParameters
    mp = MeshingParameters(maxh=float(maxh), grading=float(grading))
    for x, y, z, h in finer:
        mp.RestrictH(x=float(x), y=float(y), z=float(z), h=float(h))
    p, t, f, fid = _netgen_mesh_to_arrays(_glued(geo).GenerateMesh(mp))
    if len(t) == 0:
        raise ValueError("solid_fea: the mesher produced no tetrahedra (is the geometry a closed solid?)")
    return {"points": p, "tets": t, "faces": f, "face_ids": fid}


_CHILD = """import importlib.util, json, sys
import numpy as np
spec = importlib.util.spec_from_file_location("solid_fea_mesher", sys.argv[1])          # by file: the package would load build123d
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
try:
    r = m._mesh_here(sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), json.loads(sys.argv[6]))
except Exception as e:
    sys.exit(f"{type(e).__name__}: {e}")
np.savez(sys.argv[5], **r)
"""


def _mesh_apart(path, maxh, grading, finer=()):
    """the same mesh from a process of its own. build123d and Netgen each bring a copy of OpenCASCADE and both name its classes (gp_Pnt) in one shared table:
    on macOS the second one loaded fails to import, and on Linux the wrong load order crashes the interpreter."""
    import importlib.util
    import json
    import subprocess
    import sys
    if importlib.util.find_spec("netgen") is None:
        raise ImportError("solid_fea needs Netgen for meshing: pip install netgen-mesher (LGPL-2.1)")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "mesh.npz")
        r = subprocess.run([sys.executable, "-c", _CHILD, os.path.abspath(__file__), os.path.abspath(path), repr(float(maxh)), repr(float(grading)), out, json.dumps([[float(c) for c in q] for q in finer])], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            raise ValueError("solid_fea: " + ((r.stderr.strip().splitlines() or [f"the mesher stopped with code {r.returncode}"])[-1]).replace("ValueError: solid_fea: ", ""))
        with np.load(out) as z:
            return {k: z[k] for k in ("points", "tets", "faces", "face_ids")}


def mesh_geometry(src, maxh, grading=0.3, finer=()):
    """tet-mesh a STEP/BREP/STL path, a build123d shape or a netgen.occ shape with Netgen. Returns dict(points, tets, faces, face_ids).
    Files and build123d shapes are meshed in a separate process (see _mesh_apart). `finer`: [(x, y, z, h)], points round which the mesh is no coarser than h."""
    if isinstance(src, (str, os.PathLike)):
        return _mesh_apart(str(src), maxh, grading, finer)
    if hasattr(src, "wrapped") and hasattr(src, "volume"):  # build123d shape: hand over through a STEP file
        from build123d import export_step
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "shape.step")
            export_step(src, path)
            return _mesh_apart(path, maxh, grading, finer)
    return _mesh_here(src, maxh, grading, finer)


# ---------------------------------------------------------------- selectors
def _predicate(sel, scale):
    if callable(sel):
        return lambda x: np.asarray(sel(x[0], x[1], x[2]), dtype=bool)
    if not isinstance(sel, dict):
        raise ValueError(f"solid_fea: bad selector {sel!r}")
    tol = float(sel.get("tol", 1e-6 * scale))
    if not 0 <= tol <= MAX_TOL_REL * scale:
        raise ValueError(f"solid_fea: selector tol {tol:g} mm is over {MAX_TOL_REL:.0%} of the part size ({scale:g} mm): it would pick far more than the face meant; use a box")
    if "plane" in sel:
        pl = sel["plane"]
        if isinstance(pl, str):
            ax = "xyz".index(pl)
            v = float(sel["at"])
            return lambda x: np.abs(x[ax] - v) <= tol
        p0 = np.asarray(pl["point"], float)[:, None]
        n = np.asarray(pl["normal"], float)
        n = (n / np.linalg.norm(n))[:, None]
        return lambda x: np.abs(np.sum((x - p0) * n, axis=0)) <= tol
    if "box" in sel:
        lo, hi = (np.asarray(b, float)[:, None] for b in sel["box"])
        return lambda x: np.all((x >= lo - tol) & (x <= hi + tol), axis=0)
    if "near" in sel:
        c = np.asarray(sel["near"], float)[:, None]
        r = float(sel["radius"])
        return lambda x: np.linalg.norm(x - c, axis=0) <= r + tol
    raise ValueError(f"solid_fea: selector needs plane, box, near or cad_face: {sel!r}")


class Model:
    """mesh + P2 vector basis + stiffness; select/fix/load/solve."""

    def __init__(self, points, tets, faces=None, face_ids=None):
        from skfem import MeshTet, Basis, ElementVector, ElementTetP2
        m = MeshTet(np.ascontiguousarray(np.asarray(points, float).T), np.ascontiguousarray(np.asarray(tets).T))
        self.mesh = m
        self.elem = ElementVector(ElementTetP2())
        self.basis = Basis(m, self.elem, intorder=2)
        self.scale = float(np.ptp(m.p, axis=1).max())
        self.bfacets = m.boundary_facets()
        self._face_of = None
        if faces is not None and face_ids is not None:
            key = {tuple(sorted(f)): int(i) for f, i in zip(np.asarray(faces), np.asarray(face_ids))}
            self._face_of = np.array([key.get(tuple(sorted(m.facets[:, f])), 0) for f in self.bfacets])
        self.fixed = {}
        self.f = np.zeros(self.basis.N)
        self.loads = []

    # boundary triangles picked by a selector
    def facets(self, sel):
        if isinstance(sel, dict) and "cad_face" in sel:
            if self._face_of is None:
                raise ValueError("solid_fea: cad_face needs a mesh made from CAD (STEP/BREP)")
            want = np.atleast_1d(sel["cad_face"]).astype(int)
            return self.bfacets[np.isin(self._face_of, want)]
        pred = _predicate(sel, self.scale)
        fv = self.mesh.facets[:, self.bfacets]
        ok = np.ones(fv.shape[1], dtype=bool)
        for k in range(3):
            ok &= pred(self.mesh.p[:, fv[k]])
        return self.bfacets[ok]

    def fix(self, select, dofs="xyz", on="faces"):
        comps = ["xyz".index(c) for c in dofs]
        if on == "points":
            pred = _predicate(select, self.scale)
            idx = np.nonzero(pred(self.basis.doflocs))[0]
        else:
            fac = self.facets(select)
            if len(fac) == 0:
                raise ValueError(f"solid_fea: fix selector {select!r} picked no boundary faces")
            idx = self.basis.get_dofs(fac).all()
        idx = idx[np.isin(idx % 3, comps)]  # ElementVector dofs are interleaved x, y, z at each node (checked against doflocs)
        if len(idx) == 0:
            raise ValueError(f"solid_fea: fix selector {select!r} picked no nodes")
        for i in idx:
            self.fixed[int(i)] = 0.0
        return len(idx)

    def _traction(self, fac, tfun):
        from skfem import FacetBasis, LinearForm
        fb = FacetBasis(self.mesh, self.elem, facets=fac, intorder=4)

        @LinearForm
        def lf(v, w):
            return sum(tfun(w)[i] * v[i] for i in range(3))
        return lf.assemble(fb)

    def area(self, fac):
        p = self.mesh.p[:, self.mesh.facets[:, fac]]
        return float(0.5 * np.linalg.norm(np.cross((p[:, 1] - p[:, 0]).T, (p[:, 2] - p[:, 0]).T), axis=1).sum())

    def load(self, select, force=None, pressure=None):
        fac = self.facets(select)
        if len(fac) == 0:
            raise ValueError(f"solid_fea: load selector {select!r} picked no boundary faces")
        if force is not None:
            t = np.asarray(force, float) / self.area(fac)
            fv = self._traction(fac, lambda w: t)
        elif pressure is not None:
            p = float(pressure)
            fv = self._traction(fac, lambda w: -p * w.n)
        else:
            raise ValueError("solid_fea: a load needs force or pressure")
        self.f += fv
        self.loads.append({"faces": int(len(fac)), "area_mm2": self.area(fac), "resultant_n": [float(fv[c::3].sum()) for c in range(3)]})
        return fv

    def solve(self, E, nu, solver="auto"):
        from skfem import BilinearForm, condense
        from skfem.models.elasticity import linear_elasticity, lame_parameters
        lam, mu = lame_parameters(float(E), float(nu))
        self.E, self.nu, self.lam, self.mu = float(E), float(nu), lam, mu
        K = linear_elasticity(lam, mu).assemble(self.basis).tocsr()
        if not self.fixed:
            raise ValueError("solid_fea: nothing is fixed; the part would float")
        D = np.array(sorted(self.fixed), dtype=np.int64)
        Kc, fc, x, I = condense(K, self.f, D=D)
        n = Kc.shape[0]
        use_amg = solver == "amg" or (solver == "auto" and n > DIRECT_MAX_DOFS)
        if use_amg:
            import pyamg
            X = self.basis.doflocs[:, I]
            comp = I % 3
            B = np.zeros((n, 6))
            for c in range(3):
                B[comp == c, c] = 1.0
            # rotations about x, y, z: u = w x r
            for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
                B[comp == a, 3 + k] = -X[b, comp == a]
                B[comp == b, 3 + k] = X[a, comp == b]
            ml = pyamg.smoothed_aggregation_solver(Kc, B=B, max_coarse=2000)
            res = []
            xi = ml.solve(fc, tol=1e-11, accel="cg", maxiter=AMG_MAXITER, residuals=res)
            rel = float(res[-1] / res[0]) if res else 0.0
            self.solver = {"kind": "pyamg SA + CG", "iterations": len(res), "rel_residual": rel}
            if rel > 1e-8:  # slender P2 parts (beams, thin plates) can stall smoothed aggregation: fall back to the direct solve
                xi = splu(Kc.tocsc()).solve(fc)
                self.solver = {"kind": "scipy SuperLU direct (pyamg stalled)", "amg_iterations": len(res), "amg_rel_residual": rel}
            x[I] = xi
        else:
            x[I] = splu(Kc.tocsc()).solve(fc)
            self.solver = {"kind": "scipy SuperLU direct"}
        self.K, self.D, self.u = K, D, x
        return x

    # ---------------------------------------------------------------- results
    def corner_stress(self):
        """stress tensor at each element's 4 corners from the P2 field: shape (3, 3, nelems, 4)."""
        from skfem import Basis
        X = np.array([[0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
        b = Basis(self.mesh, self.elem, quadrature=(X, np.full(4, 1.0 / 24)))
        G = b.interpolate(self.u).grad
        eps = 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))
        tr = eps[0, 0] + eps[1, 1] + eps[2, 2]
        s = 2 * self.mu * eps
        for i in range(3):
            s[i, i] += self.lam * tr
        return s

    @staticmethod
    def von_mises(s):
        return np.sqrt(0.5 * ((s[0, 0] - s[1, 1]) ** 2 + (s[1, 1] - s[2, 2]) ** 2 + (s[2, 2] - s[0, 0]) ** 2)
                       + 3 * (s[0, 1] ** 2 + s[1, 2] ** 2 + s[0, 2] ** 2))

    def nodal_stress(self):
        """nodal-averaged stress tensor at mesh vertices: shape (3, 3, nverts)."""
        if getattr(self, "_nodal", None) is None:
            s = self.corner_stress()
            t = self.mesh.t  # (4, nel)
            acc = np.zeros((3, 3, self.mesh.nvertices))
            cnt = np.zeros(self.mesh.nvertices)
            for k in range(4):
                np.add.at(cnt, t[k], 1.0)
                for i in range(3):
                    for j in range(3):
                        np.add.at(acc[i, j], t[k], s[i, j, :, k])
            self._nodal = acc / cnt
            self._corner = s
        return self._nodal

    def stress_at(self, points):
        """nodal-averaged stress tensor (linear interpolation of vertex values) at points (N x 3): shape (N, 3, 3)."""
        from skfem import Basis, ElementTetP1
        P = Basis(self.mesh, ElementTetP1()).probes(np.asarray(points, float).T)
        S = self.nodal_stress()
        return np.stack([np.stack([P @ S[i, j] for j in range(3)], -1) for i in range(3)], -2)

    def displacement_at(self, points):
        return (self.basis.probes(np.asarray(points, float).T) @ self.u).reshape(-1, 3)

    def summary(self, sy=None):
        S = self.nodal_stress()
        vm_n = self.von_mises(S)
        vm_c = self.von_mises(self._corner)
        U = self.u.reshape(-1, 3)
        um = np.linalg.norm(U, axis=1)
        r = self.K @ self.u - self.f
        applied = np.array([self.f[c::3].sum() for c in range(3)])
        reac = np.array([r[self.D][self.D % 3 == c].sum() for c in range(3)])
        scale = max(np.linalg.norm(applied), 1e-30)
        out = {"label": LABEL, "nodes": int(self.mesh.nvertices), "tets": int(self.mesh.nelements), "dofs": int(self.basis.N), "element": "10-node tetrahedron (P2)",
               "E_mpa": self.E, "nu": self.nu, "solver": self.solver,
               "max_von_mises_mpa": float(vm_n.max()), "max_von_mises_at": self.mesh.p[:, int(vm_n.argmax())].tolist(),
               "max_von_mises_unaveraged_mpa": float(vm_c.max()),
               "max_displacement_mm": float(um.max()), "max_displacement_at": self.basis.doflocs[:, 3 * int(um.argmax())].tolist(),
               "applied_force_n": applied.tolist(), "reaction_force_n": reac.tolist(),
               "equilibrium_rel_error": float(np.linalg.norm(applied + reac) / scale), "loads": self.loads, "fixed_dofs": int(len(self.D))}
        if sy:
            out["yield_mpa"] = float(sy)
            out["factor_of_safety_yield"] = float(sy / vm_n.max()) if vm_n.max() > 0 else math.inf
        return out

    def write(self, out, name="solid_fea"):
        os.makedirs(out, exist_ok=True)
        S = self.nodal_stress()
        vm = self.von_mises(S)
        U = self.u.reshape(-1, 3)[: self.mesh.nvertices]  # P2 dofs start with the vertex dofs in vertex order
        files = {}
        npz = os.path.join(out, name + ".npz")
        np.savez_compressed(npz, points=self.mesh.p.T, tets=self.mesh.t.T, displacement=U, von_mises=vm, stress=np.transpose(S, (2, 0, 1)))
        files["results_npz"] = npz
        try:
            import meshio
            vtu = os.path.join(out, name + ".vtu")
            meshio.write_points_cells(vtu, self.mesh.p.T, [("tetra", self.mesh.t.T)],
                                      point_data={"displacement": U, "von_mises": vm})
            files["results_vtu"] = vtu
        except ImportError:
            pass
        return files


# ---------------------------------------------------------------- high level
def material_props(name=None, E=None, nu=None, sy=None):
    """E (MPa), nu, yield (MPa) and where they came from. materials.py carries E in GPa and no Poisson ratio."""
    src = []
    if name:
        from .materials import MATERIALS
        m = MATERIALS[name]
        E = E if E is not None else m["E"] * 1000.0
        sy = sy if sy is not None else m.get("sy")
        if nu is None:
            nu = 0.29 if m.get("steel") else 0.33
            src.append(f"nu {nu} ASSUMED (textbook typical for {'steel' if m.get('steel') else 'aluminium'}; materials.py has none)")
        src.append(f"E, yield from materials.py {name}: {m['source']}")
    if E is None or nu is None:
        raise ValueError("solid_fea: give a material name or E_mpa and nu")
    return float(E), float(nu), (float(sy) if sy else None), src


def run(geometry=None, maxh=None, fixes=(), loads=(), material=None, E=None, nu=None, sy=None, mesh=None, grading=0.3, solver="auto"):
    """mesh (or take `mesh` = dict(points, tets[, faces, face_ids])), apply fixes and loads, solve. Returns (Model, summary dict)."""
    if mesh is None:
        mesh = mesh_geometry(geometry, maxh, grading=grading)
    M = Model(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"))
    for fx in fixes:
        fx = dict(fx)
        M.fix(fx.pop("select"), **fx)
    for ld in loads:
        ld = dict(ld)
        M.load(ld.pop("select"), **ld)
    E, nu, sy, src = material_props(material, E, nu, sy)
    M.solve(E, nu, solver=solver)
    s = M.summary(sy)
    s["material_source"] = src
    s["maxh_mm"] = maxh
    return M, s


def solid_fea(job, out, log, **opts):
    """3D linear-elastic FEA of a STEP/STL part with quadratic tets (Netgen mesh, scikit-fem solve): max von Mises, max displacement, reaction balance, factor of safety; simulation only.

    job: {geometry: path to .step/.stp/.brep/.stl, maxh_mm, material (materials.py name) or E_mpa + nu [+ yield_mpa],
          fixes: [{select, dofs?, on?}], loads: [{select, force: [Fx,Fy,Fz]} | {select, pressure}], refine: optional second maxh for a
          convergence row, min_factor_of_safety: optional pass bar}. Selectors: see the module docstring."""
    from phlasma.core.jobs import BadJob
    for k in ("geometry", "maxh_mm", "fixes", "loads"):
        if k not in job:
            raise BadJob(f"solid_fea: job needs {k!r}")
    geo = job["geometry"]
    if not os.path.isabs(geo) and job.get("_dir"):
        geo = os.path.join(job["_dir"], geo)
    os.makedirs(out, exist_ok=True)
    kw = dict(fixes=job["fixes"], loads=job["loads"], material=job.get("material"), E=job.get("E_mpa"), nu=job.get("nu"), sy=job.get("yield_mpa"))
    try:
        M, s = run(geo, float(job["maxh_mm"]), **kw)
    except (ValueError, KeyError) as e:
        raise BadJob(f"solid_fea: {e}")
    files = M.write(out)
    log("solid_fea_solved", dofs=s["dofs"], max_vm=round(s["max_von_mises_mpa"], 3))
    if job.get("refine"):
        _, s2 = run(geo, float(job["refine"]), **kw)
        s["convergence"] = {"maxh_mm": [s["maxh_mm"], s2["maxh_mm"]], "max_displacement_mm": [s["max_displacement_mm"], s2["max_displacement_mm"]],
                            "max_von_mises_mpa": [s["max_von_mises_mpa"], s2["max_von_mises_mpa"]],
                            "displacement_change": abs(s2["max_displacement_mm"] / s["max_displacement_mm"] - 1)}
    path = os.path.join(out, "solid_fea.json")
    with open(path, "w") as f:
        json.dump(s, f, indent=1, default=float)
    checks = {"equilibrium": {"pass": s["equilibrium_rel_error"] < 1e-6, "rel_error": s["equilibrium_rel_error"]}}
    if job.get("min_factor_of_safety") and "factor_of_safety_yield" in s:
        checks["factor_of_safety"] = {"pass": s["factor_of_safety_yield"] >= float(job["min_factor_of_safety"]),
                                      "value": s["factor_of_safety_yield"], "min": float(job["min_factor_of_safety"])}
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"max_von_mises_mpa": s["max_von_mises_mpa"], "max_displacement_mm": s["max_displacement_mm"],
                        "factor_of_safety_yield": s.get("factor_of_safety_yield"), "label": LABEL}}
