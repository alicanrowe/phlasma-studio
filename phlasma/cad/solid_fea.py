"""3D linear-elastic solid FEA of an arbitrary part (STEP, BREP, STL, a build123d shape or a raw tet mesh): simulation only, nothing built.

Pipeline: tet mesh -> 10-node quadratic tetrahedra (P2) -> linear elasticity -> fixed regions and loads picked by simple geometric
selectors -> max von Mises, max displacement, reaction balance, factor of safety against yield (materials.py).

Meshing is Netgen (`pip install netgen-mesher`, LGPL-2.1, release 6.2.2608, 2026; github.com/NGSolve/netgen), which reads STEP/BREP
through its own OpenCASCADE and STL natively, and keeps the CAD face numbers so loads can be put on a CAD face. It is an optional
runtime import, never vendored. Rejected: TetGen/meshpy (AGPL-3), gmsh (GPL-2+), pytetwild (MPL-2.0, but needs pyvista/VTK and
remeshes the surface so CAD faces are lost). The solver is scikit-fem (BSD-3) with scipy SuperLU for small systems and pyamg
(MIT) smoothed-aggregation preconditioned CG with the six rigid-body modes for large ones.

Units: mm, N, MPa. Two ways in:
  run()            one solve, no verdict: nodal-averaged stress (what most CAD simulators plot) and the raw element value. Straight-sided tets unless curved=True
  static_check()   the verdict, also behind the verb `solid_fea`: two or three curved meshes, peak stress moved by the mesh change and raised by a measured error band,
                   sharp inside corners, buckling under compression, how deep the supports reach. Measured errors and limits: docs/benchmarks/solid_fea.md

Selectors (all in mm):
  {"plane": "x"|"y"|"z", "at": v, "tol": t}           points with |coord - v| <= tol (tol default 1e-6 x part size)
  {"plane": {"point": [..], "normal": [..]}, "tol": t} points on a general plane
  {"box": [[xmin, ymin, zmin], [xmax, ymax, zmax]]}    points inside an axis-aligned box
  {"near": [x, y, z], "radius": r}                     points within r of a point
  {"cad_face": n}                                      boundary triangles on CAD face n (Netgen face number, 1-based)
  a Python callable f(x, y, z) -> bool array            (Python API only)
A boundary triangle is selected when all three corners satisfy the selector; static_check also loads the covered part of a triangle that straddles its edge.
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
CURVATURE = 2.0          # Netgen's own default for its curvature rule (curvaturesafety)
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
            fv, size = self._traction(fac, lambda w: t), float(np.linalg.norm(np.asarray(force, float)))
        elif pressure is not None:
            p = float(pressure)
            fv, size = self._traction(fac, lambda w: -p * w.n), abs(p) * self.area(fac)
        else:
            raise ValueError("solid_fea: a load needs force or pressure")
        self.f += fv
        self.loads.append({"faces": int(len(fac)), "area_mm2": self.area(fac), "resultant_n": [float(fv[c::3].sum()) for c in range(3)], "magnitude_n": size})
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
        scale = max(np.linalg.norm(applied), sum(ld.get("magnitude_n", 0.0) for ld in self.loads), 1e-30)  # loads that balance each other have no net force
        out = {"label": LABEL, "nodes": int(self.mesh.nvertices), "tets": int(self.mesh.nelements), "dofs": int(self.basis.N), "element": "10-node tetrahedron (P2)",
               "E_mpa": self.E, "nu": self.nu, "solver": self.solver,
               "max_von_mises_mpa": float(vm_n.max()), "max_von_mises_at": self.basis.doflocs[:, 3 * int(vm_n.argmax())].tolist(),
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
        nv = self.mesh.nvertices  # vertices come first in every array: the files hold straight-sided tets
        S = self.nodal_stress()[:, :, :nv]
        vm = self.von_mises(S)
        U, P = self.u.reshape(-1, 3)[:nv], self.mesh.p[:, :nv].T
        files = {}
        npz = os.path.join(out, name + ".npz")
        np.savez_compressed(npz, points=P, tets=self.mesh.t.T, displacement=U, von_mises=vm, stress=np.transpose(S, (2, 0, 1)))
        files["results_npz"] = npz
        try:
            import meshio
            vtu = os.path.join(out, name + ".vtu")
            meshio.write_points_cells(vtu, P, [("tetra", self.mesh.t.T)],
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


def run(geometry=None, maxh=None, fixes=(), loads=(), material=None, E=None, nu=None, sy=None, mesh=None, grading=0.3, solver="auto", curved=False, curvature=CURVATURE):
    """mesh (or take `mesh` = dict(points, tets[, faces, face_ids, mid])), apply fixes and loads, solve. Returns (Model, summary dict).
    No verdict here: that is static_check. curved: put the mid-edge nodes of a mesh made here on the CAD surface, which peak stress at a hole or fillet needs; straight by default, as published in docs."""
    from . import solid_common as SC
    if mesh is None:
        mesh = SC.mesh_curved(geometry, maxh, grading, curvature) if curved else mesh_geometry(geometry, maxh, grading)
    M = SC.CurvedModel(**mesh) if curved or mesh.get("mid") else Model(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"))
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


DEFAULT_MIN_FACTOR = 1.5   # MY CHOICE, used (and labelled) when the job gives none; not from a standard
DEFAULT_MESH_CHANGE = 0.15 # MY CHOICE: largest change of the peak stress between the two meshes; the judged factor is moved by the whole change anyway
MAX_YIELD_STRAIN = 0.2     # MY CHOICE: yield / E above this is a unit slip (GPa typed as MPa); a soft polyethylene has 0.03
MAX_MOVE = 0.1             # MY CHOICE: displacement / part size above which small-displacement theory does not hold
MAX_WRAP = 0.4             # MY CHOICE: a support that encloses more of the part than this hides the part instead of holding it. A clamp open at one end measures low: 60 % of a bar reads 0.50
MAX_LOAD_HELD = 0.5        # MY CHOICE: a load with more than this share of its force on held nodes loads the clamp, not the part
DUCTILE_TENSION = 2.0      # MY CHOICE: von Mises is zero under equal pull on all sides, so a ductile part also keeps its largest tension under 2 x yield / factor
CORNER_RADIUS_MM = 0.2     # MY CHOICE: radius a "sharp" inside corner really has when the job does not say; the stress there grows without limit as it shrinks
CORNER_POWER = 0.4555      # stress near a 90 degree inside corner goes with distance^-0.4555 (Williams 1952); less steep for a blunter one
CORNER_RAISE = 1.8         # measured 1 Jan 2027: mean stress of the corner elements x (size / radius)^CORNER_POWER was 0.58 to 1.14 of the true peak at r 0.4 and 1 (docs/benchmarks/solid_fea.md)
BUCKLING_MARGIN = 0.9      # MY CHOICE: one mesh only, and a coarse one reads buckling loads up to 7 % high
RIM_HOT, RIM_FINER = 0.5, 0.5  # MY CHOICE: where the rim of a support carries over half of the peak stress, the next mesh has elements half as big there
MAX_RIM_SHARE = 0.15       # MY CHOICE: of the volume of the first mesh, in elements at the rim of a support; at 0.25 to 0.8 a short stub read its root stress 27 to 52 % low
MAX_MESHES, MAX_ADAPT_DOFS = 3, 100000  # MY CHOICE: a third mesh when the peak has not settled, unless the second is this big already
_KEYS = {"name", "geometry", "maxh_mm", "refine", "material", "material_kind", "E_mpa", "nu", "yield_mpa", "fixes", "loads", "min_factor_of_safety", "stress_error_band", "max_mesh_change",
         "symmetry", "bonded", "deep_support", "corner_radius_mm", "grading", "solver", "_dir", "kind", "type", "verb", "check", "stage", "out", "note"}


def _judged_stress(M, S, kind):
    """(stress to hold against the strength, what it is) for stress tensors (3, 3, n)"""
    p = np.linalg.eigvalsh(np.moveaxis(S, 2, 0)) if S.shape[2] else np.zeros((0, 3))
    if kind == "brittle":
        return np.abs(p).max(axis=1, initial=0.0), "largest principal stress (brittle)"
    return np.maximum(M.von_mises(S), p[:, 2] / (DUCTILE_TENSION if kind == "ductile" else 1.0)), (
        f"von Mises stress, or largest tension / {DUCTILE_TENSION:g} if that is more" if kind == "ductile" else "larger of von Mises stress and largest tension, because the job does not say material_kind: ductile or brittle")


def static_check(spec, base):
    """static strength of one part on two meshes. Returns {"name", "pass", "rows", "result"}; bad input raises BadJob. spec: see solid_fea."""
    return _check(spec, base)[0]


def _check(spec, base):
    from phlasma.core.jobs import BadJob
    from . import solid_buckling as SB
    from . import solid_common as SC
    from .solid_contact import FAR_MARGIN, PEAK_MARGIN
    if not isinstance(spec, dict):
        raise BadJob("solid_fea: the job must be an object")
    spec = {k: v for k, v in SC.without_private(spec).items() if v is not None}
    SC.known_keys(spec, _KEYS, "solid_fea")
    for k in ("geometry", "maxh_mm", "fixes", "loads"):
        if not spec.get(k):
            raise BadJob(f"solid_fea: job needs {k!r}")
    SC.read_lists(spec, "solid_fea", ("fixes",), {"select", "force", "pressure"})

    def number(key, default, lo, hi=math.inf):
        v = spec.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (math.isfinite(v) and lo <= v <= hi):
            raise BadJob(f"solid_fea: {key} must be a number from {lo:g}{'' if hi == math.inf else f' to {hi:g}'}, got {v!r}")
        return float(v)
    for k, ld in enumerate(spec["loads"]):
        if ("force" in ld) == ("pressure" in ld):
            raise BadJob(f"solid_fea: loads[{k}] needs force or pressure, and not both")
        if not np.any(np.asarray(ld.get("force", ld.get("pressure")), float)):
            raise BadJob(f"solid_fea: loads[{k}] is zero, so it tests nothing")
    geo = spec["geometry"]
    if isinstance(geo, (str, os.PathLike)):
        geo = os.path.join(base or "", geo)
        if not os.path.isfile(geo):
            raise BadJob(f"solid_fea: no such geometry file: {geo}")
    stl = str(geo).lower().endswith(".stl")
    h1 = number("maxh_mm", None, 1e-9)
    h2 = number("refine", h1 / 1.5, 1e-9)
    if h2 > 0.9 * h1:
        raise BadJob("solid_fea: refine must be at most 0.9 x maxh_mm, or the second mesh shows nothing")
    bar = number("min_factor_of_safety", DEFAULT_MIN_FACTOR, 1.0)
    tol = number("max_mesh_change", DEFAULT_MESH_CHANGE, 1e-6, SC.MAX_MESH_CHANGE)
    least = SC.STRESS_BAND_FACETS if stl else SC.STRESS_BAND
    band = number("stress_error_band", least, least, 10.0)  # a spec may only raise it
    radius = number("corner_radius_mm", CORNER_RADIUS_MM, 0.01)
    grading = number("grading", 0.3, 0.01, 1.0)
    flags = {k: SC.flag(spec, k, where="solid_fea") for k in ("symmetry", "bonded", "deep_support")}
    kind = spec.get("material_kind", "ductile" if spec.get("material") else None)
    if kind not in (None, "ductile", "brittle"):
        raise BadJob(f"solid_fea: material_kind must be ductile or brittle, got {kind!r}")
    if spec.get("solver", "auto") not in ("auto", "direct", "amg"):
        raise BadJob("solid_fea: solver must be auto, direct or amg")
    for k in ("E_mpa", "nu", "yield_mpa"):
        if k in spec:
            number(k, None, -math.inf)
    try:
        E, nu, sy, src = material_props(spec.get("material"), spec.get("E_mpa"), spec.get("nu"), spec.get("yield_mpa"))
    except KeyError as e:
        raise BadJob(f"solid_fea: unknown material {e}")
    except (ValueError, TypeError) as e:
        raise BadJob(str(e))
    sy = spec.get("yield_mpa", sy)
    SC.check_material(E, sy, "solid_fea")
    if not -1 < nu < 0.5:
        raise BadJob(f"solid_fea: nu = {nu:g} is not possible for a solid: it lies between -1 and 0.5")
    if sy is not None and sy / E > MAX_YIELD_STRAIN:
        raise BadJob(f"solid_fea: yield {sy:g} MPa on E {E:g} MPa means a strain of {sy / E:.2g} at yield; both are in MPa (steel: E about 200000)")
    facts = SC.stl_facts(geo) if stl else None

    def solved(h, local=()):
        mesh = SC.mesh_curved(geo, h, grading, CURVATURE * h1 / h, local)
        if facts:
            mesh["stl_corners"] = facts["corners"]
        if "bonded" in spec:
            SC.require_bonded(mesh.get("solids", 1), flags["bonded"], "solid_fea")
        return mesh

    def model(mesh):
        M = SB.BucklingModel(**mesh)
        M.tool, M.part_facets = "solid_fea", True
        if M.bodies() > 1:
            raise BadJob(f"solid_fea: the file holds {M.bodies()} bodies that are not joined through a face, so they are not one part: remove the loose ones, or use solid_contact")
        for fx in spec["fixes"]:
            M.fix(**fx)
        D = np.array(sorted(M.fixed), dtype=np.int64)
        total = 0.0
        for k, ld in enumerate(spec["loads"]):
            f = np.abs(M.load(**ld))
            total += f.sum()
            if f[D].sum() > MAX_LOAD_HELD * f.sum():
                raise BadJob(f"solid_fea: {100 * f[D].sum() / f.sum():.0f} % of loads[{k}] sits on held nodes, so it loads the clamp and not the part")
        if np.abs(np.delete(M.f, D)).sum() < 1e-6 * total:
            raise BadJob("solid_fea: the loads cancel each other node by node, so nothing is loaded")
        M._check_held(D, "fixes")
        M.D = D
        return M
    runs, models, fail, h, local = [], [], None, h1, []
    try:
        while True:
            mesh = solved(h, local)
            for _ in range(6):  # small features can set the mesh size instead of maxh: force a mesh that is really finer
                if not runs or len(mesh["tets"]) >= 1.5 * runs[-1]["tets"]:
                    break
                h *= 0.75
                mesh = solved(h, local)
            else:
                raise SC.SolidError("could not make a finer mesh with at least 1.5 x the elements: use a smaller maxh_mm")
            if SC.no_area(mesh):
                raise SC.SolidError("some mesh elements have no volume or a face without area: repair the file")
            M = model(mesh)
            if not runs and len(mesh["tets"]) < 10000 and M.rim_share() > MAX_RIM_SHARE:  # elements as big as the part: nothing is free of the support's rim
                h *= 0.7
                continue
            M.solve(E, nu, solver=spec.get("solver", "auto"))
            r = M.summary(sy)
            S, X = M.stress_points(M.u)
            v, what = _judged_stress(M, S, kind)
            k = int(v.argmax())
            cs, cx, size = M.sharp_corner_stress(M.u)
            cv = CORNER_RAISE * np.maximum(size / radius, 1.0) ** CORNER_POWER * _judged_stress(M, cs, kind)[0]
            size_n = max(sum(ld["magnitude_n"] for ld in M.loads), 1e-300)
            r["round_off"] = min(np.finfo(float).eps * float(np.linalg.norm(abs(M.K) @ np.abs(M.u))) / size_n, 1e-4)
            r.update(maxh_mm=mesh.get("maxh_used", h), solids=mesh.get("solids", 1), judged_stress_mpa=float(v[k]), judged_stress_at=X[:, k].tolist(), max_von_mises_mpa=float(M.von_mises(S).max()),
                     max_von_mises_at=X[:, int(M.von_mises(S).argmax())].tolist(), compression_mpa=float(-np.linalg.eigvalsh(np.moveaxis(S, 2, 0))[:, 0].min()), wrapped=M.wrapped(),
                     corner_stress_mpa=float(cv.max()) if len(cv) else None, corner_at=cx[:, int(cv.argmax())].tolist() if len(cv) else None)
            runs.append(r)
            models.append(M)
            x, y = (q["judged_stress_mpa"] for q in (runs * 2)[-2:])
            hopeless = bool(sy) and sy / (v[k] * (1 + band)) < bar  # finer value + change >= this value, so no finer mesh can turn it into a pass
            if hopeless and len(runs) == 1 or (r["wrapped"] > MAX_WRAP and not flags["deep_support"]):
                break
            if len(runs) == MAX_MESHES or (len(runs) > 1 and (abs(x / max(y, 1e-300) - 1) <= tol or r["dofs"] > MAX_ADAPT_DOFS)):
                break
            rs, rx, size = M.rim_elements(M.u)
            hot = np.nonzero(_judged_stress(M, rs, kind)[0] > RIM_HOT * v[k])[0]
            local = [(q, 1.2 * RIM_FINER * d) for q, d in zip(rx[:, hot].T, size[hot])]  # Netgen's elements come out at about 0.8 x the size asked for
            h = min(h2, h / 1.5)
    except SC.SolidError as e:
        fail = str(e)
    except (ValueError, KeyError, TypeError, IndexError) as e:
        raise BadJob(str(e) if str(e).startswith("solid_") else f"solid_fea: {e!r}")
    name, rows, names = spec.get("name", "strength"), [], []
    asm = f"linear elastic, small displacement, one piece; {LABEL}"

    def row(key, text, plain, ok, value, limit, op, unit, assumes=asm):
        names.append(key)
        rows.append({"text": text, "plain": plain, "pass": bool(ok), "value": None if value is None else float(value), "limit": float(limit), "op": op, "unit": unit,
                     "method": "3D linear static FEA (solid_fea.py, quadratic tets on the CAD surface, at least two meshes unless the first one fails clearly)", "assumes": assumes})
    res = {"label": LABEL, "material_source": src, "runs": runs, "error": fail, "row_names": names}
    default = "" if "min_factor_of_safety" in spec else f" The limit {bar:g} is this tool's default, the job gives no min_factor_of_safety."
    if fail:
        row("factor_of_safety", f"The factor of safety must be at least {bar:g}: NOT FOUND ({fail}).{default}", "Is it strong enough?", False, None, bar, ">=", "x load")
        return {"name": name, "pass": False, "rows": rows, "result": res}, (models or [None])[-1]
    a, b = (runs * 2)[-2:]
    once = len(runs) == 1
    M = models[-1]
    at = lambda x: "(" + ", ".join(f"{q:.4g}" for q in x) + ")"  # noqa: E731
    peak, moved = b["judged_stress_mpa"], b["judged_stress_mpa"] + abs(b["judged_stress_mpa"] - a["judged_stress_mpa"])
    alone = sy / max(moved, 1e-12 * sy) if sy else None
    fos = alone / (1 + band) if sy else None
    note = f" The {b['solids']} solids of the file are taken as one piece where they touch." if b["solids"] > 1 else ""
    if b["wrapped"] > 0.1:
        note += f" At least {100 * b['wrapped']:.0f} % of the part lies inside a support" + (" (the job says deep_support: true)" if flags["deep_support"] else "") + "; nothing is judged in there."
    row("factor_of_safety", (f"The factor of safety must be at least {bar:g}: it is {fos:.3g}. Peak stress {peak:.4g} MPa at {at(b['judged_stress_at'])} "
                             + ("on the first mesh (the verdict is clear, so no finer one was made)" if once else f"on the finer mesh, moved up by the change between the meshes to {moved:.4g}")
                             + f", raised by the {100 * band:g} % error band, against {sy:g} MPa."
                             + (f" Without the band it would pass ({alone:.3g}), so the margin is INSIDE the known error: not shown to be safe." if fos < bar <= alone else "")
                             if sy else f"The factor of safety must be at least {bar:g}: NOT JUDGED, the job has no yield_mpa (peak stress {peak:.4g} MPa).") + default + note,
        "Is it strong enough?", sy is not None and fos >= bar, fos, bar, ">=", "x load",
        f"{what}, at nodes and quadrature points. Support rims, point supports and sharp inside corners count with the mean stress of their elements. Error band: "
        + ("set in the job" if band > least else "the worst this stress was measured low on parts with a known answer, plus an allowance; docs/benchmarks/solid_buckling.md") + f". {asm}")
    if b["corner_stress_mpa"] is not None and sy:
        v = max(a["corner_stress_mpa"], b["corner_stress_mpa"])
        row("sharp_corners", f"A sharp inside corner must keep a factor of at least {bar:g}: {sy / max(v, 1e-12 * sy):.3g}, an estimate of {v:.4g} MPa at {at(b['corner_at'])} for a corner radius of {radius:g} mm"
            + (" (from the job)." if "corner_radius_mm" in spec else " (assumed: a sharp corner has no finite stress; give corner_radius_mm, or better draw the real fillet)."),
            "Will it crack at an inside corner?", sy / max(v, 1e-12 * sy) >= bar, sy / max(v, 1e-12 * sy), bar, ">=", "x load",
            f"mean stress of the elements at the corner x {CORNER_RAISE:g} x (element size / radius)^{CORNER_POWER:g}; {asm}")
    if not once:
        change = abs(a["judged_stress_mpa"] / max(peak, 1e-300) - 1)
        dmove = abs(a["max_displacement_mm"] / max(b["max_displacement_mm"], 1e-300) - 1)
        res["mesh_change"], res["displacement_change"] = change, dmove
        far = PEAK_MARGIN if change <= SC.MAX_MESH_CHANGE else FAR_MARGIN  # the rule of solid_contact
        spared = bool(tol < change and sy and sy / ((1 + band) * (peak + far * abs(peak - a["judged_stress_mpa"]))) >= bar)
        worst = dmove if spared else max(change, dmove)
        row("mesh_convergence", f"Going from {a['tets']} to {b['tets']} elements must change peak stress and largest displacement by at most {100 * tol:g} %: {100 * change:.2g} % and {100 * dmove:.2g} %."
            + (f" The peak is not counted: moved by {far:g} x its change it still keeps the factor of safety." if spared else "")
            + SC.loosened(100 * tol, 100 * DEFAULT_MESH_CHANGE, "mesh-change"), "Is the mesh fine enough to trust the number?", worst <= tol, 100 * worst, 100 * tol, "<=", "%")
    w = max(runs, key=lambda r: r["equilibrium_rel_error"] / max(1e-6, r["round_off"]))
    err, most = w["equilibrium_rel_error"], max(1e-6, w["round_off"])
    row("equilibrium", f"Support forces must balance the loads to {most:.1e} of their size: {err:.1e}." + (" The limit is the round-off of this very slender part." if most > 1e-6 else ""), "Did the solver finish?",
        err < most, err, most, "<=", "relative", "the size of the loads is the sum of their magnitudes, so loads that balance each other are judged too")
    if max(r["compression_mpa"] for r in runs) > 0.02 * peak:
        _buckling_row(row, res, models[0], E, nu, sy, kind, bar, spec, flags["symmetry"])
    move = b["max_displacement_mm"] / M.scale
    if move > MAX_MOVE:
        row("small_displacement", f"The part may move by at most {MAX_MOVE:g} x its size: it moves {b['max_displacement_mm']:.4g} mm, {move:.2g} x, so its shape changes too much for this method.",
            "Does it bend so far that the sums no longer hold?", False, move, MAX_MOVE, "<=", "part sizes")
    if b["wrapped"] > MAX_WRAP and not flags["deep_support"]:
        row("support_reach", f"A support may enclose at most {100 * MAX_WRAP:g} % of the part: it encloses at least {100 * b['wrapped']:.0f} %, and whatever breaks in there is not seen. Hold only the faces that are really "
            "clamped, or set deep_support: true if it really is held that deep.", "Does the clamp hide the spot that would break?", False, b["wrapped"], MAX_WRAP, "<=", "of the volume")
    res["judged"] = {"factor_of_safety": fos, "before_band": alone, "stress_error_band": band}
    return {"name": name, "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}, M


def _buckling_row(row, res, M, E, nu, sy, kind, bar, spec, symmetry):
    """does a part under compression buckle first? Linear buckling on the first mesh, through the column curve that also covers yield; solid_buckling does it in full."""
    from . import solid_buckling as SB
    from . import solid_common as SC
    planes = [q["label"] for q in M.symmetry_planes(M.D)]
    both = bool(planes) and (symmetry or "symmetry" not in spec)  # unanswered, a face held along its normal only is read as a symmetry cut: the unsafe case
    fail = None
    try:
        kw = dict(modes=1, bound=SB.PROOF_SPAN * bar, sy=sy, reverse=False)
        try:
            r = M.buckle(E, nu, symmetry=both, **kw)
        except ValueError as e:
            if not both or "not square" not in str(e):
                raise
            both, r = False, M.buckle(E, nu, **kw)
        lam = r["factors"][0] if r["factors"] else None
        el = BUCKLING_MARGIN * (r["no_buckling_below"] if lam is None else lam)
        shell = r["thin_curved"]
        if shell:
            el *= SB.cylinder_knockdown(min(shell["radius_over_thickness"], 1499.0), 1.0)
        v = SB.column_curve(M.yield_factor(sy, 1), el) if sy and kind != "brittle" else el
    except SC.SolidError as e:
        fail, v, el, lam, shell = str(e), None, None, None, None
    res["buckling"] = {"elastic": lam, "judged": v, "symmetry_planes": planes, "error": fail}
    row("buckling", f"A part under compression must carry at least {bar:g} x the load before it buckles: " + (f"NOT FOUND ({fail})." if fail else f"it carries {v:.3g} x"
        + (f" (elastic buckling at {lam:.3g} x)." if lam is not None else " at least; no elastic buckling found up to there.") + (" Thin curved wall: lowered for small dents (NASA SP-8007)." if shell else "")
        + (f" Modes that bend the other way across {', '.join(planes)} were counted too; if a real guide holds that face from both sides, set symmetry: false." if both and v < bar else "")
        + (" solid_buckling gives the full answer." if v < bar else "")),
        "Does it stay straight under the load?", not fail and v >= bar, v, bar, ">=", "x load",
        f"linear buckling on the first mesh only, x {BUCKLING_MARGIN:g}, AISC 360 E3 column curve; imperfect real parts buckle lower")


def solid_fea(job, out, log, **opts):
    """3D linear-elastic FEA of a STEP/STL part with quadratic tets on two meshes: peak stress, factor of safety, sharp corners, buckling under compression, displacement, reaction balance; simulation only.

    job: {geometry: path to .step/.stp/.brep/.stl, maxh_mm, refine?: second maxh (default maxh_mm / 1.5), material (materials.py name) or E_mpa + nu + yield_mpa,
          material_kind?: ductile (von Mises) | brittle (largest principal stress against yield_mpa = its breaking strength); not given for a hand-typed material: both,
          fixes: [{select, dofs?, on?}], loads: [{select, force: [Fx,Fy,Fz]} | {select, pressure}], min_factor_of_safety? (1.5, said in the result when it is the default),
          stress_error_band? (0.4, STL 0.5; can only be raised), max_mesh_change? (0.15, at most 0.3), corner_radius_mm? (0.2: what a sharp inside corner really has),
          symmetry?: false if a face held along its normal only is a real guide and not a symmetry cut, deep_support?: true if a clamp really encloses over 40 % of the part,
          bonded?: false refuses a file with several solids, grading?, solver?}. Unknown keys are refused. Selectors: see the module docstring."""
    job = {**job, **opts}
    res, M = _check(job, job.get("_dir") or "")
    os.makedirs(out, exist_ok=True)
    files, runs = (M.write(out) if M is not None else {}), res["result"]["runs"]
    s = dict(runs[-1]) if runs else {"label": LABEL}
    s["material_source"] = res["result"]["material_source"]
    fos = res["result"].get("judged", {}).get("factor_of_safety")
    s["factor_of_safety_yield"] = fos
    if len(runs) > 1:
        s["convergence"] = {k: [r[q] for r in runs] for k, q in (("maxh_mm", "maxh_mm"), ("max_displacement_mm", "max_displacement_mm"), ("max_von_mises_mpa", "max_von_mises_mpa"))}
        s["convergence"]["displacement_change"] = res["result"]["displacement_change"]
    path = os.path.join(out, "solid_fea.json")
    with open(path, "w") as f:
        json.dump({**s, "pass": res["pass"], "rows": res["rows"], "result": res["result"]}, f, indent=1, default=float)
    log("solid_fea_solved", ok=res["pass"], dofs=s.get("dofs"), max_vm=s.get("max_von_mises_mpa"), factor=fos)
    checks = {n: {"pass": r["pass"], "value": r["value"], "limit": r["limit"], "min" if r["op"] == ">=" else "max": r["limit"], "text": r["text"]} for n, r in zip(res["result"]["row_names"], res["rows"])}
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"max_von_mises_mpa": s.get("max_von_mises_mpa"), "max_displacement_mm": s.get("max_displacement_mm"), "factor_of_safety_yield": fos, "label": LABEL}}
