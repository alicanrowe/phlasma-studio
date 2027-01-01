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
import atexit
import json
import math
import os
import sys
import tempfile
import threading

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


CAD_FILES = (".step", ".stp", ".brep", ".iges", ".igs")
MESH_TIME_LIMIT_S = 600.0  # MY CHOICE: the meshes of the solid tests take under 3 s each, and verify stops a whole check after 1800 s
_NG_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))  # Netgen TET10 mid-node order, checked on a cylinder 1 Jan 2027
PRIMITIVES = {"cylinder": ({"base", "radius", "height"}, {"axis", "hole_radius"}), "sphere": ({"center", "radius"}, set()), "slab": ({"thickness"}, {"rect", "circle", "clip"})}


def _primitive(g):
    """a netgen.occ shape from plain JSON: {"box": [[x0,y0,z0],[x1,y1,z1]]} | {"cylinder": {"base", "axis" (default z), "radius", "height", "hole_radius" (a ring)}} |
    {"sphere": {"center", "radius"}} | {"fuse": [primitives that touch or overlap]}"""
    from netgen.occ import Axes, Box, Cylinder, Pnt, Sphere, Vec
    pnt = lambda p: Pnt(*map(float, p))  # noqa: E731
    k = next(iter(g)) if isinstance(g, dict) and len(g) == 1 else None
    if k not in ("box", "cylinder", "sphere", "fuse"):
        raise ValueError(f"solid_fea: geometry needs a file path or exactly one of box, cylinder, sphere, slab, fuse: {g!r}")
    c = g[k]
    if k in PRIMITIVES:
        need, may = PRIMITIVES[k]
        if not isinstance(c, dict) or need - set(c) or set(c) - need - may:
            raise ValueError(f"solid_fea: a {k} needs {sorted(need)} and may have {sorted(may)}: {g!r}")
    if k == "box":
        return Box(pnt(c[0]), pnt(c[1]))
    if k == "sphere":
        return Sphere(pnt(c["center"]), float(c["radius"]))
    if k == "cylinder":
        ax, hole = Axes(pnt(c["base"]), Vec(*map(float, c.get("axis", (0, 0, 1))))), float(c.get("hole_radius", 0))
        if not 0 <= hole < float(c["radius"]):
            raise ValueError(f"solid_fea: hole_radius must be smaller than radius: {g!r}")
        sh = Cylinder(ax, float(c["radius"]), float(c["height"]))
        return sh - Cylinder(ax, hole, float(c["height"])) if hole else sh
    if not c:
        raise ValueError("solid_fea: fuse needs at least one primitive")
    sh = _primitive(c[0])
    for q in c[1:]:
        sh = sh + _primitive(q)
    if len(sh.solids) != 1:
        raise ValueError(f"solid_fea: the fused primitives do not touch, they make {len(sh.solids)} solids: {g!r}")
    return sh


def _slab_face(g):
    from netgen.occ import WorkPlane

    def rect(r):
        (x0, y0), (x1, y1) = r
        return WorkPlane().MoveTo(float(x0), float(y0)).Rectangle(float(x1 - x0), float(y1 - y0)).Face()
    if "rect" in g:
        return rect(g["rect"])
    if "circle" in g:
        face = WorkPlane().Circle(*map(float, g["circle"])).Face()
        return face * rect(g["clip"]) if g.get("clip") else face
    raise ValueError(f"solid_fea: a slab needs rect or circle: {g!r}")


def _mid_nodes(ngm, tets):
    """(edges, points) of the mid-edge nodes that Netgen puts off the chord, on a curved CAD face"""
    ngm.SecondOrder()
    P = np.asarray(ngm.Coordinates(), float)
    el = np.asarray(ngm.Elements3D().NumPy()["nodes"], np.int64)[:, :10] - 1
    ij, xyz = [], []
    for k, (a, b) in enumerate(_NG_EDGES):
        pa, pb, pm = P[el[:, a]], P[el[:, b]], P[el[:, 4 + k]]
        off = np.linalg.norm(pm - 0.5 * (pa + pb), axis=1) > 1e-9 * np.linalg.norm(pb - pa, axis=1)
        ij.append(np.sort(tets[off][:, [a, b]], axis=1))
        xyz.append(pm[off])
    return np.vstack(ij), np.vstack(xyz)


def _mesh_here(src, maxh, grading, curvature=None, local=(), mid=False):
    """mesh a CAD file path, a primitive (see _primitive, and slab) or a netgen.occ shape in THIS process. local = [(x, y, z, h)]. Returns arrays only, so that they fit
    in an npz file: points, tets, faces, face_ids; with `mid` also mid_edges, mid_points, solids, cad_volume (CAD only); for a slab plane_points and plane_tris."""
    from netgen.meshing import MeshingParameters
    from netgen.occ import OCCGeometry
    slab, cad = isinstance(src, dict) and "slab" in src, True
    if slab:
        geo = OCCGeometry(_slab_face(src["slab"]), dim=2)
    elif isinstance(src, dict):
        geo = OCCGeometry(_primitive(src))
    elif isinstance(src, str):
        ext = os.path.splitext(src)[1].lower()
        if ext == ".stl":
            from netgen.stl import STLGeometry
            geo, cad = STLGeometry(src), False
        elif ext in CAD_FILES:
            geo = OCCGeometry(src)
        else:
            raise ValueError(f"solid_fea: unknown geometry file type {ext!r}")
    else:
        geo = OCCGeometry(src)
    solids = len(geo.shape.solids) if cad else 1
    if not slab:
        geo = _glued(geo)
    mp = MeshingParameters(maxh=float(maxh), grading=float(grading), **({} if curvature is None else {"curvaturesafety": float(curvature)}))
    for q in local:
        mp.RestrictH(*map(float, q))
    ngm = geo.GenerateMesh(mp=mp)
    if slab:
        return {"plane_points": np.asarray(ngm.Coordinates(), float)[:, :2], "plane_tris": np.asarray(ngm.Elements2D().NumPy()["nodes"], np.int64)[:, :3] - 1}
    p, t, f, fid = _netgen_mesh_to_arrays(ngm)
    if len(t) == 0:
        raise ValueError("solid_fea: the mesher produced no tetrahedra (is the geometry a closed solid?)")
    out = {"points": p, "tets": t, "faces": f, "face_ids": fid}
    if mid and cad:
        volume = float(sum(q.mass for q in geo.shape.solids))
        out["mid_edges"], out["mid_points"] = _mid_nodes(ngm, t)
        out.update(solids=solids, cad_volume=volume)
    return out


# build123d and Netgen each bring a copy of OpenCASCADE and both name its classes (gp_Pnt) in one shared table: on macOS the second one loaded fails to import, on Linux the
# wrong load order crashes the interpreter, and Netgen can abort on a bad part. So Netgen lives in a process of its own. It is started at the first mesh and kept for the next
# ones (several bodies, sizes and retries cost one start, about 0.4 s); it ends with this process.
_CHILD = """import importlib.util, sys
spec = importlib.util.spec_from_file_location("solid_fea_mesher", sys.argv[1])          # by file: the package would load build123d
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m._serve()
"""
_LOCK = threading.Lock()
_mesher = None  # (process, its stderr file, pid of the process that started it)


def _job(job):
    """one request, in the mesher process"""
    if job["do"] == "count":
        from netgen.occ import OCCGeometry
        return {"solids": len(OCCGeometry(job["src"]).shape.solids)}
    np.savez(job["out"], **_mesh_here(**job["args"]))
    return {}


def _serve():
    """the mesher process: one JSON request per line on stdin, one JSON answer per line on stdout, until stdin closes"""
    import faulthandler
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)  # whatever Netgen prints must not land between the answers
    for line in sys.stdin:
        job = json.loads(line)
        faulthandler.dump_traceback_later(job["limit_s"] + 30, exit=True)  # if the parent was killed while this hangs, nobody else stops it
        try:
            ans = _job(job)
        except Exception as e:
            ans = {"error": type(e).__name__, "text": str(e)}
        faulthandler.cancel_dump_traceback_later()
        out.write(json.dumps(ans) + "\n")
        out.flush()


def _stop_mesher():
    global _mesher
    m, _mesher = _mesher, None
    if m is None or m[2] != os.getpid():  # a fork must leave its parent's mesher alone
        return
    m[0].kill()
    m[0].wait()
    for f in (m[0].stdin, m[0].stdout, m[1]):
        try:
            f.close()
        except OSError:  # unsent bytes to a dead process
            pass


atexit.register(_stop_mesher)


def _start_mesher():
    global _mesher
    if _mesher is None or _mesher[2] != os.getpid() or _mesher[0].poll() is not None:
        import importlib.util
        import subprocess
        if importlib.util.find_spec("netgen") is None:
            raise ImportError("solid_fea needs Netgen for meshing: pip install netgen-mesher (LGPL-2.1)")
        _stop_mesher()
        err = tempfile.TemporaryFile()
        _mesher = (subprocess.Popen([sys.executable, "-c", _CHILD, os.path.abspath(__file__)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8", errors="replace"), err, os.getpid())
    return _mesher


def _ask_mesher(job, what, again=True):
    """send one request to the mesher process. A crash, an abort or a hang of Netgen is a ValueError that names the geometry; the next request gets a new process.
    Netgen crashes by chance on sound geometry: a plain rectangle with a refined corner ended in SIGSEGV 4 times in about 2300 meshes, otherwise meshed fine
    (Linux, 1 Jan 2027). So a crash is tried once more in a new process, with a warning; a second crash, a hang or a kill (no memory left) is final."""
    limit, late = MESH_TIME_LIMIT_S, []
    text = json.dumps({**job, "limit_s": limit}, default=lambda v: v.tolist()) + "\n"  # numpy arrays and numbers

    def stop():
        late.append(True)
        p.kill()
    with _LOCK:
        p, err, _ = _start_mesher()
        clock = threading.Timer(limit, stop)
        clock.daemon = True
        clock.start()
        try:
            try:
                p.stdin.write(text)
                p.stdin.flush()
                line = p.stdout.readline()
            except OSError:  # it died before it read the request
                line = ""
            clock.cancel()
            if not line.endswith("\n"):
                code = p.wait()
                err.seek(0)
                said = (err.read().decode("utf-8", "replace").strip().splitlines() or [""])[-1][:200]
        except BaseException:  # e.g. Ctrl-C: an answer still on its way would be taken for the next one
            _stop_mesher()
            raise
        finally:
            clock.cancel()
        if late or not line.endswith("\n"):
            _stop_mesher()
    if line.endswith("\n"):
        ans = json.loads(line)
        if "error" not in ans:
            return ans
        if ans["error"] in ("ImportError", "ModuleNotFoundError"):
            raise ImportError(f"solid_fea needs Netgen for meshing: {ans['text']}")
        if ans["error"] == "ValueError" and ans["text"].startswith("solid_fea: "):
            raise ValueError(f"{ans['text']} [{what}]")
        raise ValueError(f"solid_fea: {what} could not be meshed: {ans['error']}: {ans['text']}")
    if late:
        raise ValueError(f"solid_fea: no mesh of {what} after {limit:g} s, so the mesher was stopped. Use a larger maxh_mm, or look for tiny faces and slivers in the geometry")
    import signal
    if again and code != -getattr(signal, "SIGKILL", 9):
        import warnings
        warnings.warn(f"solid_fea: the mesher crashed on {what} (code {code}); trying once more in a new process", RuntimeWarning, stacklevel=2)
        return _ask_mesher(job, what, again=False)
    try:
        how = f"signal {signal.Signals(-code).name}" if code < 0 else f"exit code {code}"
    except ValueError:
        how = f"signal {-code}"
    hint = "it may have run out of memory: use a larger maxh_mm" if how.endswith("SIGKILL") else "try another maxh_mm (smaller or larger), check that the geometry is a closed solid, or export it again as STEP"
    raise ValueError(f"solid_fea: the mesher crashed on {what} ({how}{': ' + said if said else ''}); {hint}")


def mesh_apart(src, maxh, grading=0.3, curvature=None, local=(), mid=False):
    """_mesh_here in the mesher process, for a CAD file, a build123d shape (through a STEP file) or a primitive in plain JSON, so Netgen is never imported here.
    Only a netgen.occ shape, whose owner has Netgen loaded already, is meshed in this process. With `mid`: "mid" = {(i, j): point}, the mid-edge nodes off their chord."""
    args = {"maxh": float(maxh), "grading": float(grading), "curvature": curvature, "local": [[*map(float, q)] for q in local], "mid": bool(mid)}
    if type(src).__module__.split(".")[0] in ("netgen", "pyngcore"):
        m = _mesh_here(src, **args)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            what = repr(src)[:200]
            if hasattr(src, "wrapped") and hasattr(src, "volume"):
                from build123d import export_step
                what = f"the build123d {type(src).__name__}" + (f" {src.label!r}" if getattr(src, "label", "") else "")
                path = os.path.join(tmp, "shape.step")
                export_step(src, path)
                src = path
            elif isinstance(src, (str, os.PathLike)):
                src = os.path.abspath(os.fspath(src))
                what = src
                if not os.path.isfile(src):
                    raise ValueError(f"solid_fea: no such geometry file: {src}")
            elif not isinstance(src, dict):
                raise ValueError(f"solid_fea: geometry must be a file path, a build123d or netgen.occ shape or a primitive, not {what}")
            out = os.path.join(tmp, "mesh.npz")
            _ask_mesher({"do": "mesh", "args": {"src": src, **args}, "out": out}, what)
            with np.load(out) as z:
                m = {k: z[k] if z[k].ndim else z[k].item() for k in z.files}
    if "mid_edges" in m:
        m["mid"] = {(i, j): q for (i, j), q in zip(m.pop("mid_edges").tolist(), m.pop("mid_points"))}
    return m


def count_solids(path):
    """solids in a CAD file (1 for an STL, which cannot say)"""
    if os.path.splitext(str(path))[1].lower() not in CAD_FILES:
        return 1
    path = os.path.abspath(path)
    return _ask_mesher({"do": "count", "src": path}, path)["solids"]


def mesh_geometry(src, maxh, grading=0.3, finer=()):
    """tet-mesh a STEP/BREP/STL path, a build123d shape, a primitive or a netgen.occ shape with Netgen. Returns dict(points, tets, faces, face_ids). See mesh_apart.
    `finer`: [(x, y, z, h)], points round which the mesh is no coarser than h."""
    return mesh_apart(src, maxh, grading, local=finer)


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
