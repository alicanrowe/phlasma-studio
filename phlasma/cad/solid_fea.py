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
  static_check()   the verdict, also behind the verb `solid_fea`: two or more curved meshes, peak stress with the bending that compression adds, moved by the mesh change and raised by a measured error band,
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
import logging
import math
import os
import sys
import tempfile
import threading

import numpy as np
from scipy.sparse.linalg import splu

LABEL = "simulation only, nothing built"
logging.getLogger("skfem.mesh.mesh").addFilter(lambda r: "C_CONTIGUOUS" not in r.getMessage())  # says nothing about the part, and came with every mesh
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


def _filled(path, maxh, grading):
    """tets inside a closed surface mesh: an npz file with V, T and the group of each triangle. The corners of the surface keep their numbers"""
    from netgen.meshing import FaceDescriptor, Mesh
    with np.load(path) as z:
        V, T, face = z["V"], z["T"], z["face"]
    ngm = Mesh()
    ngm.dim = 3
    for i in range(int(face.max()) + 1):
        ngm.Add(FaceDescriptor(surfnr=i + 1, domin=1, bc=i + 1))
    ngm.AddPoints(V)
    for i in np.unique(face):
        ngm.AddElements(dim=2, index=int(i) + 1, data=T[face == i].astype(np.int32), base=0)
    ngm.GenerateVolumeMesh(maxh=float(maxh), grading=float(grading))
    p, t, f, fid = _netgen_mesh_to_arrays(ngm)
    if len(t) == 0 or len(f) != len(T) or not np.array_equal(p[:len(V)], V):
        raise ValueError("solid_fea: the mesher could not fill the surface")
    return {"points": p, "tets": t, "faces": f, "face_ids": fid}


def _mesh_here(src, maxh, grading, curvature=None, local=(), mid=False):
    """mesh a CAD file path, a primitive (see _primitive, and slab) or a netgen.occ shape in THIS process. local = [(x, y, z, h)]. Returns arrays only, so that they fit
    in an npz file: points, tets, faces, face_ids; with `mid` also mid_edges, mid_points, solids, cad_volume (CAD only); for a slab plane_points and plane_tris."""
    from netgen.meshing import MeshingParameters
    from netgen.occ import OCCGeometry
    if isinstance(src, dict) and "surface" in src:
        return _filled(src["surface"], maxh, grading)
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
        self.loads, self.pushes = [], []  # pushes: (boundary facets, load vector, is it a pressure) of each load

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
                raise ValueError(f"solid_fea: fix selector {select!r} picked no boundary faces; {self.extent()}")
            idx = self.basis.get_dofs(fac).all()
        idx = idx[np.isin(idx % 3, comps)]  # ElementVector dofs are interleaved x, y, z at each node (checked against doflocs)
        if len(idx) == 0:
            raise ValueError(f"solid_fea: fix selector {select!r} picked no nodes; {self.extent()}")
        for i in idx:
            self.fixed[int(i)] = 0.0
        return len(idx)

    def extent(self):
        """where the part is, for messages"""
        return "the part spans " + ", ".join(f"{c} {a:.6g} to {b:.6g}" for c, a, b in zip("xyz", self.mesh.p.min(axis=1), self.mesh.p.max(axis=1))) + " mm"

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
            raise ValueError(f"solid_fea: load selector {select!r} picked no boundary faces; {self.extent()}")
        if force is not None:
            t = np.asarray(force, float) / self.area(fac)
            fv, size = self._traction(fac, lambda w: t), float(np.linalg.norm(np.asarray(force, float)))
        elif pressure is not None:
            p = float(pressure)
            fv, size = self._traction(fac, lambda w: -p * w.n), abs(p) * self.area(fac)
        else:
            raise ValueError("solid_fea: a load needs force or pressure")
        self.f += fv
        self.pushes.append((fac, fv, force is None))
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
class UnknownMaterial(KeyError):
    """a name that materials.py does not have; its text lists those it has"""

    def __str__(self):
        from .materials import MATERIALS
        return f"{self.args[0]!r}; materials.py has {', '.join(sorted(MATERIALS))}"
    __repr__ = __str__


TYPED_OVER = 1.1           # MY CHOICE: a typed yield or E may lie this much above that of the material named beside it


def material_props(name=None, E=None, nu=None, sy=None, stated=None):
    """E (MPa), nu, yield (MPa) and where they came from. materials.py carries E in GPa and no Poisson ratio. A typed E or yield more than 10 % above that of the named material is refused
    (7075's yield beside 6061 passed a bar that breaks, 2 Jan 2027) unless `stated` says where it comes from."""
    src, typed = [], []
    if name:
        from .materials import MATERIALS
        if name not in MATERIALS:
            raise UnknownMaterial(name)
        m, taken = MATERIALS[name], []
        for what, v, known in (("yield", sy, m.get("sy")), ("E", E, m["E"] * 1000.0)):
            if v is None:
                taken += [what] if known is not None else []
            elif isinstance(v, (int, float)) and known and v > TYPED_OVER * known and not (isinstance(stated, str) and stated.strip()):
                raise ValueError(f"{what} {v:g} MPa is typed beside material {name}, whose {what} in materials.py is {known:g} MPa: that is not {name} but another metal, or the number is wrong. Remove the number or name the "
                                 "right material; if the number is right, say where it comes from in values_from, e.g. \"mill certificate 1234\"")
            else:
                typed.append(f"{what} {v:g} MPa" if isinstance(v, (int, float)) else what)
        E = E if E is not None else m["E"] * 1000.0
        sy = sy if sy is not None else m.get("sy")
        if nu is None:
            nu = 0.29 if m.get("steel") else 0.33
            src.append(f"nu {nu} ASSUMED (textbook typical for {'steel' if m.get('steel') else 'aluminium'}; materials.py has none)")
        if taken:
            src.append(f"{', '.join(sorted(taken))} from materials.py {name}: {m['source']}")
    else:
        typed = [f"{k} {v:g} MPa" for k, v in (("E", E), ("yield", sy)) if isinstance(v, (int, float))]
    if typed:
        src.append(f"{', '.join(sorted(typed))} typed in the job" + (f", from: {stated}" if stated else ", source not given"))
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
LARGE_STRAIN = 0.05        # MY CHOICE: yield / E above which the solve on the deformed shape, whose strains are small, is not used
MAX_WRAP = 0.4             # MY CHOICE: a support that encloses more of the part than this hides the part instead of holding it. A clamp open at one end measures low: 60 % of a bar reads 0.50
MAX_LOAD_HELD = 0.5        # MY CHOICE: a load with more than this share of its force on held nodes loads the clamp, not the part
DUCTILE_TENSION = 2.0      # MY CHOICE: von Mises is zero under equal pull on all sides, so a ductile part also keeps its largest tension under 2 x yield / factor
CORNER_RADIUS_MM = 0.2     # MY CHOICE: radius a "sharp" inside corner really has when the job does not say; the stress there grows without limit as it shrinks
CORNER_RAISE = 1.8         # measured 1 Jan 2027: mean stress of the corner elements x (size / radius)^CORNER_POWER was 0.58 to 1.14 of the true peak at r 0.4 and 1 (docs/benchmarks/solid_fea.md)
CORNER_ZONE = 0.25         # MY CHOICE: an accepted corner may yield over this much of the wall thickness, at min_factor_of_safety x the load
BUCKLING_MARGIN = 0.9      # MY CHOICE: on top of the change between two meshes
BUCKLING_CHANGE = 0.10     # MY CHOICE: the buckling factor must settle to this, unless moved by 3 x its change it still passes
FLAT_ELEMENT = 4.0         # MY CHOICE: one mesh is enough for buckling only when it is 10 x away and under 5 % of the part is in elements longer than 4 x their height
HOPELESS = 0.75            # a first mesh this far under the limit, even with the small error band, is not followed by a finer one: no peak was seen to fall by more than 15 % on a finer mesh
MAX_BUCKLING_TETS = 40000  # MY CHOICE: of a mesh made for the buckling row alone
MAX_EARN_TETS = 40000      # MY CHOICE: no mesh above this size only to earn the smaller error band
RIM_HOT, RIM_FINER = 0.5, 0.5  # MY CHOICE: where the rim of a support carries over half of the peak stress, the next mesh has elements half as big there
MAX_RIM_SHARE = 0.15       # MY CHOICE: of the volume of the first mesh, in elements at the rim of a support; at 0.25 to 0.8 a short stub read its root stress 27 to 52 % low
MAX_MESHES, MAX_ADAPT_DOFS = 5, 100000  # MY CHOICE: a third mesh when the peak has not settled, unless the second is this big already; two more, finer at the peak only, to earn the smaller error band
_KEYS = {"name", "geometry", "maxh_mm", "refine", "material", "material_kind", "E_mpa", "nu", "yield_mpa", "compressive_mpa", "fixes", "loads", "min_factor_of_safety", "stress_error_band", "max_mesh_change",
         "symmetry", "bonded", "deep_support", "corner_radius_mm", "corner_yielding", "stl_flats_are_real", "values_from", "grading", "solver", "_dir", "kind", "type", "verb", "check", "stage", "out", "note"}


BRITTLE_RATIO = 3.0        # compressive over tensile strength of a brittle part whose job states none: the low end for gray cast iron, "3 to 4" (Cankaya Univ. MECE 307, Failure Theories II);
#                            class 50 iron has 164 / 52.5 ksi = 3.1 (WPI ME 3320, lecture 10-11). Taken for ceramics and glass too, MY CHOICE. A brittle plastic must state it
BRITTLE_STIFF = 47e3       # MPa: E from which that ratio is taken: glass and up (materials.E_CLASS_GPA)


def _judged_stress(M, S, kind, weak=1 / BRITTLE_RATIO):
    """(stress to hold against the strength, what it is) for stress tensors (3, 3, n). weak: tensile over compressive strength of a brittle material"""
    p = np.linalg.eigvalsh(np.moveaxis(S, 2, 0)) if S.shape[2] else np.zeros((0, 3))
    if kind == "brittle":
        t, c = p[:, 2], p[:, 0]  # modified Mohr (Dowling): 1 / n = s1 / St while |s3| <= s1, then (Sc s1 - St (s1 + s3)) / (St Sc); pure compression comes out as |s3| / Sc
        return np.maximum(np.maximum(t, t - weak * (t + c)), 0.0), (f"brittle, modified Mohr: largest tension against the tensile strength, compression against {1 / weak:.3g} x that")
    return np.maximum(M.von_mises(S), p[:, 2] / (DUCTILE_TENSION if kind == "ductile" else 1.0)), (
        f"von Mises stress, or largest tension / {DUCTILE_TENSION:g} if that is more" if kind == "ductile" else "larger of von Mises stress and largest tension, because the job does not say material_kind: ductile or brittle")


def large_displacement(mesh, fixes, loads, E, nu, n, kind, weak=1 / BRITTLE_RATIO):
    """equilibrium on the deformed shape at n x the load, elastic (solid_plastic.SecondOrder: Green-Lagrange strain, pressures turn with their face, only stable states count), against the
    small-displacement answer on the same mesh. Returns {"raise": how much higher the largest judged stress is, "displacement_mm", "linear_mm", "reached": load factor, "why": what stopped it}"""
    from . import solid_plastic as SP
    M = SP.SecondOrder(mesh, SP.Material(E, nu, 1e6 * E))
    for fx in fixes:
        M.fix(**fx)
    for ld in loads:
        M.load(**ld)
    M.start()
    r = M.climb(n, 0.25 * n)
    full = lambda s: np.moveaxis(s.mean(axis=1)[:, [0, 3, 5, 3, 1, 4, 5, 4, 2]].reshape(-1, 3, 3), 0, 2)  # noqa: E731 - mean of each element
    straight = (M._strain_of(1e-3 * M.u_el) - M._strain_of(-1e-3 * M.u_el)) / 2e-3 @ M.mat.De  # the small-displacement stress: the squares cancel
    away = ~np.isin(M.nodes, np.unique(M.D // 3)).any(axis=1)  # once with the elements at the supports, once without
    a, b = (_judged_stress(Model, full(s), kind, weak)[0] for s in (r["last"].stress, straight))
    up = max(float(a[k].max()) / max(r["factor"] * float(b[k].max()), 1e-300) for k in (away, slice(None)) if b[k].size)
    far = lambda u: float(np.linalg.norm(u.reshape(-1, 3), axis=1).max())  # noqa: E731
    return {"raise": up, "displacement_mm": far(r["last"].u), "linear_mm": r["factor"] * far(M.u_el), "reached": r["factor"], "why": r["why"], "tets": int(len(M.nodes))}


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
    low = band if "stress_error_band" in spec else SC.STRESS_BAND_FACETS_SETTLED if stl else SC.STRESS_BAND_SETTLED
    radius = number("corner_radius_mm", CORNER_RADIUS_MM, 0.01)
    grading = number("grading", 0.3, 0.01, 1.0)
    flags = {k: SC.flag(spec, k, where="solid_fea") for k in ("symmetry", "bonded", "deep_support", "stl_flats_are_real")}
    kind = spec.get("material_kind", "ductile" if spec.get("material") else None)
    if kind not in (None, "ductile", "brittle"):
        raise BadJob(f"solid_fea: material_kind must be ductile or brittle, got {kind!r}")
    yielding = spec.get("corner_yielding")
    if yielding not in (None, "accept"):
        raise BadJob(f'solid_fea: corner_yielding can only be "accept", got {yielding!r}')
    if yielding and kind != "ductile":
        raise BadJob('solid_fea: corner_yielding needs a ductile material: a metal by name, or material_kind: "ductile"')
    if spec.get("solver", "auto") not in ("auto", "direct", "amg"):
        raise BadJob("solid_fea: solver must be auto, direct or amg")
    for k in ("E_mpa", "nu", "yield_mpa"):
        if k in spec:
            number(k, None, -math.inf)
    try:
        E, nu, sy, src = material_props(spec.get("material"), spec.get("E_mpa"), spec.get("nu"), spec.get("yield_mpa"), spec.get("values_from"))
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
    crush = number("compressive_mpa", None, 1e-9) if "compressive_mpa" in spec else None
    if crush and (kind != "brittle" or not sy or crush < sy):
        raise BadJob("solid_fea: compressive_mpa is the crushing strength of a brittle material: it needs material_kind: \"brittle\" and is at least yield_mpa, the strength in tension")
    weak = sy / crush if crush else 1 / BRITTLE_RATIO
    facts = SC.stl_facts(geo) if stl else None
    if facts:  # before the mesher sees it: two shells on top of each other can take all its memory
        SC.require_bonded(facts["pieces"], flags["bonded"], "solid_fea")

    said, meshes = "", []  # what was changed in an STL
    flat = False  # True once an STL had to be meshed on its flat facets

    def solved(h, local=()):
        nonlocal band, low, flat, said
        mesh = SC.mesh_curved(geo, h, grading, CURVATURE * h1 / h, local, flags["stl_flats_are_real"])
        flat = flat or stl and "surface" not in mesh
        said = SC.stl_note(mesh)
        meshes.append(mesh)
        if "stress_error_band" not in spec:  # on the surface that the facets stand for an STL is as good as a CAD file, on its flats it is not
            band, low = (SC.STRESS_BAND_FACETS, SC.STRESS_BAND_FACETS_SETTLED) if flat else (SC.STRESS_BAND, SC.STRESS_BAND_SETTLED)
        if facts:
            mesh["stl_corners"], mesh["stl_arcs"] = facts["corners"], facts["arcs"]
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
        SC.check_mirror(M, spec.get("symmetry"), "solid_fea")
        M.D = D
        return M
    runs, models, fail, h, local, peaks, buckles = [], [], None, h1, [], [], []
    judge = lambda S: _judged_stress(M, S, kind, weak)[0]  # noqa: E731
    solver, both, ask, earning = spec.get("solver", "auto"), None, None, False

    def buckling(M):
        """lowest buckling factor on this mesh, kept for the row"""
        nonlocal both
        both, q = _buckle(M, E, nu, sy, bar, spec, flags["symmetry"], both)
        buckles.append(q)
        return q["elastic"]
    try:
        while True:
            mesh = solved(h, local)
            for _ in range(6):  # small features can set the mesh size instead of maxh: force a mesh that is really finer
                if not runs or len(mesh["tets"]) >= (1.1 if earning else 1.5) * runs[-1]["tets"]:
                    break
                h *= 0.75
                mesh = solved(h, local)
            else:
                raise SC.SolidError("could not make a finer mesh with at least 1.5 x the elements: use a smaller maxh_mm")
            if earning and len(mesh["tets"]) > 1.5 * MAX_EARN_TETS:  # far more than foreseen: judge what there is
                break
            if SC.no_area(mesh):
                raise SC.SolidError("some mesh elements have no volume or a face without area: repair the file")
            M = model(mesh)
            if not runs and len(mesh["tets"]) < 10000 and M.rim_share() > MAX_RIM_SHARE:  # elements as big as the part: nothing is free of the support's rim
                h *= 0.7
                continue
            M.solve(E, nu, solver=solver)
            r = M.summary(sy)
            first = SC.read_peak(M, [M.u], judge)
            squeeze = float(-np.linalg.eigvalsh(np.moveaxis(first["S"], 2, 0))[:, 0].min())
            if squeeze > 0.02 * first["peak"] and not buckles:
                ask = buckling(M)
            states, grow = M.grown(bar, ask)
            now = first if len(states) == 1 else SC.read_peak(M, states, judge)
            if grow != 1:
                now["v"], now["peak"] = now["v"] * grow, now["peak"] * grow
            J = SC.judge_peak(now, peaks[-1] if peaks else None, low, band)
            peaks.append(now)
            vm = M.von_mises(now["S"])
            cs, cx, size, turn = M.sharp_corner_stress(M.u)
            p = SC.corner_power(turn)
            z = M.corner_read() if len(size) else None
            wall = z(cx) if z else None
            raw, _, cv = (q * grow for q in M.corner_opening(cs, judge, size, turn, SC.corner_raise(size, wall), radius))
            if yielding and sy and len(cv):  # how far the elastic stress of the corner stays above yield at the required load
                cz = size * (bar * raw / sy) ** (1 / p)
                r["corner_zone"] = float((cz / wall).max()) if z else None
            size_n = max(sum(ld["magnitude_n"] for ld in M.loads), 1e-300)
            r["round_off"] = min(np.finfo(float).eps * float(np.linalg.norm(abs(M.K) @ np.abs(M.u))) / size_n, 1e-4)
            r.update(maxh_mm=mesh.get("maxh_used", h), solids=mesh.get("solids", 1), judged_stress_mpa=now["peak"], judged_stress_at=now["at"], max_von_mises_mpa=float(vm.max()), **{k: J[k] for k in ("moved", "judged", "band", "settled")},
                     max_von_mises_at=now["x"][:, int(vm.argmax())].tolist(), compression_mpa=squeeze, wrapped=M.wrapped(), grown=now["peak"] / max(first["peak"], 1e-300),
                     corner_stress_mpa=float(cv.max()) if len(cv) else None, corner_at=cx[:, int(cv.argmax())].tolist() if len(cv) else None, corner_turn=float(turn[int(cv.argmax())]) if len(cv) else None)
            runs.append(r)
            models.append(M)
            x, y = (q["judged_stress_mpa"] for q in (runs * 2)[-2:])
            sure = now["ok"][int(now["v"].argmax())]  # a peak on elements that are too coarse may still fall a lot
            hopeless = bool(sy) and sy / (now["peak"] * (1 + low)) < (HOPELESS if sure else 0.0 if now["blind"].any() else 0.4) * bar
            if hopeless and len(runs) == 1 or (r["wrapped"] > MAX_WRAP and not flags["deep_support"]):
                break
            change = abs(x / max(y, 1e-300) - 1)
            shift = J["moved"] - now["peak"]
            if len(runs) > 1 and sy and J["judged"] > sy / bar and sy / (now["peak"] * (1 + low)) >= (0.97 if sure else HOPELESS) * bar and band > low and len(runs) < MAX_MESHES and r["dofs"] <= MAX_ADAPT_DOFS:
                more, n = SC.finer_at(M, now, shift, sy / bar, low, band)  # the large band alone stands in the way: show that the peak has settled
                if more and n <= MAX_EARN_TETS:
                    local, earning = local + more, True
                    continue
            if len(runs) > 1 and sy and not yielding and wall is not None and len(cv) and len(runs) < MAX_MESHES and r["dofs"] <= MAX_ADAPT_DOFS and cv.max() > sy / bar:
                big = (size > 0.5 * wall) & (cv > sy / bar)  # only the larger allowance for big elements at a corner stands in the way
                n = M.mesh.nelements + 1.5 * float(((size[big] / (0.35 * wall[big])) ** 3).sum())
                if big.any() and (cv * np.where(size > 0.5 * wall, SC.CORNER_RAISE / SC.CORNER_RAISE_COARSE, 1.0)).max() <= sy / bar and n <= MAX_EARN_TETS:
                    local, earning = local + [(q, 0.35 * w) for q, w in zip(cx[:, big].T, wall[big])], True
                    continue
            earning = False
            if len(runs) >= 3 or (len(runs) > 1 and (change <= tol or r["dofs"] > MAX_ADAPT_DOFS)):
                break
            rs, rx, size = M.rim_elements(M.u)
            hot = np.nonzero(_judged_stress(M, rs, kind, weak)[0] > RIM_HOT * now["peak"])[0] if M.unread_rim() else []
            local = [(q, 1.2 * RIM_FINER * d) for q, d in zip(rx[:, hot].T, size[hot])]  # Netgen's elements come out at about 0.8 x the size asked for
            h = min(h2, h / 1.5)
        if buckles and not (len(runs) == 1 and hopeless):
            _settle_buckling(buckles, buckling, models, bar, lambda q: model(solved(q)), min(q["maxh_mm"] for q in runs[:2]))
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
    _, what = _judged_stress(M, np.zeros((3, 3, 0)), kind, weak)
    at = lambda x: "(" + ", ".join(f"{q:.4g}" for q in x) + ")"  # noqa: E731
    peak, moved = b["judged_stress_mpa"], b["moved"]
    alone = sy / max(moved, 1e-12 * sy) if sy else None
    fos = sy / max(b["judged"], 1e-12 * sy) if sy else None
    note = f" The {b['solids']} solids of the file are taken as one piece where they touch (bonded: true)." if b["solids"] > 1 else ""
    note += said
    if kind == "brittle" and sy:
        press = max(q["compression_mpa"] for q in (a, b))
        if not crush and E >= BRITTLE_STIFF and press > sy / bar:
            note += f" Compression reaches {press:.4g} MPa; the job states no compressive_mpa, so {BRITTLE_RATIO:g} x the tensile strength is ASSUMED, the low end for gray cast iron."
    if b["wrapped"] > 0.1:
        note += f" At least {100 * b['wrapped']:.0f} % of the part lies inside a support" + (" (the job says deep_support: true)" if flags["deep_support"] else "") + "; nothing is judged in there."
    if b["grown"] > 1.01:
        note += f" The stress is {100 * (b['grown'] - 1):.0f} % higher than on the straight shape, because compression makes the bending grow at {bar:g} x the load."
    why = "" if b["settled"] or "stress_error_band" in spec else (f" The band is the large one: the place is not shown to have settled (no element right through a wall and longer than {SC.FLAT:g} x its thickness, "
           f"at most {SC.MAX_TURN:g} degrees of a hole or fillet per element, under {100 * SC.SETTLED:g} % change between the meshes); a smaller maxh_mm may show it.")
    row("factor_of_safety", (f"The factor of safety must be at least {bar:g}: it is {fos:.3g}. Peak stress {peak:.4g} MPa at {at(b['judged_stress_at'])} "
                             + ("on the first mesh (the verdict is clear, so no finer one was made)" if once else f"on the finer mesh, moved up by the change between the meshes to {moved:.4g}")
                             + f", raised by the {100 * b['band']:.3g} % error band, against {sy:g} MPa."
                             + (f" Without the band it would pass ({alone:.3g}), so the margin is INSIDE the known error: not shown to be safe.{why}" if fos < bar <= alone else "")
                             if sy else f"The factor of safety must be at least {bar:g}: NOT JUDGED, the job has no yield_mpa (peak stress {peak:.4g} MPa).") + default + note,
        "Is it strong enough?", sy is not None and fos >= bar, fos, bar, ">=", "x load",
        f"{what}, at nodes and quadrature points. At the rim of a support and a sharp inside corner, where elastic stress is endless, the stress of the section is led back to the edge from 1 and 2 wall "
        f"thicknesses away (corners and short stubs: {SC.ZONE:g} and {SC.ZONE_FAR:g}, the hot-spot rule for welds); where that cannot be read, and at point supports, elements count with their mean stress. Error band: "
        + ("set in the job" if "stress_error_band" in spec else f"{100 * low:.3g} % where the peak has settled, {100 * band:.3g} % elsewhere, measured on parts with a known answer; docs/benchmarks/solid_fea.md") + f". {asm}")
    if kind == "brittle" and sy and not crush and E < BRITTLE_STIFF and press * (1 + b["band"]) > sy / bar:
        row("compressive_strength", f"Compression reaches {press:.4g} MPa (+ {100 * b['band']:.3g} % error band). The job gives only the tensile strength, {sy:g} MPa, and for a brittle plastic the compressive strength does not follow "
            "from it: NOT JUDGED. Give compressive_mpa.", "Is it crushed anywhere?", False, None, bar, ">=", "x load")
    if b["corner_stress_mpa"] is not None and sy:
        w = max((a, b), key=lambda q: q["corner_stress_mpa"])
        v = w["corner_stress_mpa"]
        f = sy / max(v, 1e-12 * sy)
        est = f"an estimate of {v:.4g} MPa at {at(b['corner_at'])} for a corner radius of {radius:g} mm"
        if yielding and f < bar:
            zone = b.get("corner_zone")
            row("sharp_corners", f"Accepted in the job (corner_yielding): a sharp inside corner yields locally, by {est}. At {bar:g} x the load the yielded spot may reach over at most {100 * CORNER_ZONE:g} % of the wall: "
                + ("NOT FOUND, no wall thickness there." if zone is None else f"{100 * zone:.2g} %. The section beside the corner is judged with the factor of safety.")
                + " Good for ductile metal under a load that stays still: not for loads that repeat, cold brittle steel or welds of unknown quality.",
                "Does only a small spot at the inside corner yield?", zone is not None and zone <= CORNER_ZONE, zone, CORNER_ZONE, "<=", "of the wall",
                f"elastic stress ~ distance^-p (Williams 1952, p = {float(SC.corner_power(b['corner_turn'])):.3g} here), cut off at yield; section stress within yield in equilibrium with the load means no collapse. {asm}")
        else:
            row("sharp_corners", f"A sharp inside corner must keep a factor of at least {bar:g}: {f:.3g}, {est}"
                + (" (from the job)." if "corner_radius_mm" in spec else " (assumed: a sharp corner has no finite stress; give corner_radius_mm, or better draw the real fillet).")
                + (' Or, if this is ductile metal under a load that does not repeat and a small yielded spot is acceptable, set corner_yielding: "accept"; the section beside the corner is then judged.' if f < bar else ""),
                "Will it crack at an inside corner?", f >= bar, f, bar, ">=", "x load",
                f"mean stress of the elements at the corner x {SC.CORNER_RAISE:g} ({SC.CORNER_RAISE_COARSE:g} where they are over half the wall) x (element size / radius)^{float(SC.corner_power(b['corner_turn'])):.3g}, the power from the angle of the corner (Williams 1952), for what opens the corner; shear along it grows by pi / (pi + turn) - 1, a pull along it not at all; {asm}")
    if not once:
        change = abs(a["judged_stress_mpa"] / max(peak, 1e-300) - 1)
        dmove = abs(a["max_displacement_mm"] / max(b["max_displacement_mm"], 1e-300) - 1)
        res["mesh_change"], res["displacement_change"] = change, dmove
        far = PEAK_MARGIN if change <= SC.MAX_MESH_CHANGE else FAR_MARGIN  # the rule of solid_contact
        spared = bool(tol < change and sy and sy / ((1 + b["band"]) * (peak + far * abs(peak - a["judged_stress_mpa"]))) >= bar)
        worst = dmove if spared else max(change, dmove)
        row("mesh_convergence", f"Going from {a['tets']} to {b['tets']} elements must change peak stress and largest displacement by at most {100 * tol:g} %: {100 * change:.2g} % and {100 * dmove:.2g} %."
            + (" A displacement that changes this much usually means that a selector of a fix or load catches extra faces, more of them on one mesh than on the other: pick the face with plane or cad_face, or a tighter box." if dmove > tol else "")
            + (f" The peak is not counted: moved by {far:g} x its change it still keeps the factor of safety." if spared else "")
            + SC.loosened(100 * tol, 100 * DEFAULT_MESH_CHANGE, "mesh-change"), "Is the mesh fine enough to trust the number?", worst <= tol, 100 * worst, 100 * tol, "<=", "%")
    w = max(runs, key=lambda r: r["equilibrium_rel_error"] / max(1e-6, r["round_off"]))
    err, most = w["equilibrium_rel_error"], max(1e-6, w["round_off"])
    row("equilibrium", f"Support forces must balance the loads to {most:.1e} of their size: {err:.1e}." + (" The limit is the round-off of this very slender part." if most > 1e-6 else ""), "Did the solver finish?",
        err < most, err, most, "<=", "relative", "the size of the loads is the sum of their magnitudes, so loads that balance each other are judged too")
    if buckles:
        _buckling_row(row, res, buckles, sy, kind, bar, flags["symmetry"], "symmetry" in spec)
    move = b["max_displacement_mm"] / M.scale
    if move > MAX_MOVE and sy:
        far, text = None, f"The part moves by {b['max_displacement_mm']:.4g} mm, {move:.2g} x its size; above {MAX_MOVE:g} x the sums for small displacements need a check on the bent shape. "
        if sy / E > LARGE_STRAIN:
            text += f"NOT JUDGED: with yield / E = {sy / E:.2g} the strains are too large for that solve."
        elif not all(r["pass"] for r in rows):
            text += "Not done, because the part already fails."
        else:
            from .solid_plastic import PlasticError
            try:
                far = res["large_displacement"] = large_displacement(min(meshes, key=lambda q: len(q["tets"])), spec["fixes"], spec["loads"], E, nu, bar, kind, weak)
            except (PlasticError, MemoryError) as e:
                text += f"NOT FOUND ({e})."
        got = None
        if far and far["reached"] < bar:
            got = far["reached"]
            text += f"On the bent shape the part carries only {got:.3g} x the load ({far['why']})."
        elif far:
            got = fos / max(far["raise"], 1.0)
            text += (f"Equilibrium on the bent shape at {bar:g} x the load: the largest stress is {far['raise']:.3g} x the small-displacement one, the part moves {far['displacement_mm']:.4g} instead of "
                     f"{far['linear_mm']:.4g} mm. The factor of safety becomes {got:.3g}" + (", no credit is taken for the lower stress." if far["raise"] < 1 else "."))
        row("large_displacement", text, "Does it still hold when it bends this far?", got is not None and got >= bar, got, bar, ">=", "x load",
            "elastic, strains small, displacements and turns of any size (solid_plastic.SecondOrder), load raised in steps through stable states; on the coarsest mesh of this check, as a ratio; forces keep their direction, pressures turn "
            f"with the face. {LABEL}")
    elif move > MAX_MOVE:
        row("large_displacement", f"The part moves by {move:.2g} x its size: NOT JUDGED without yield_mpa.", "Does it still hold when it bends this far?", False, None, bar, ">=", "x load")
    if b["wrapped"] > MAX_WRAP and not flags["deep_support"]:
        row("support_reach", f"A support may enclose at most {100 * MAX_WRAP:g} % of the part: it encloses at least {100 * b['wrapped']:.0f} %, and whatever breaks in there is not seen. Hold only the faces that are really "
            "clamped, or set deep_support: true if it really is held that deep.", "Does the clamp hide the spot that would break?", False, b["wrapped"], MAX_WRAP, "<=", "of the volume")
    res["judged"] = {"factor_of_safety": fos, "before_band": alone, "stress_error_band": b["band"], "settled": b["settled"]}
    return {"name": name, "pass": all(r["pass"] for r in rows), "rows": rows, "result": res}, M


def _buckle(M, E, nu, sy, bar, spec, symmetry, both):
    """lowest linear buckling factor of one model. Returns (were the other modes across a symmetry cut counted, {"elastic", "below", "tets", "shell", "squash", "planes", "error"})"""
    from . import solid_buckling as SB
    from . import solid_common as SC
    planes = [q["label"] for q in M.symmetry_planes(M.D)]
    if both is None:
        both = bool(planes) and (symmetry or "symmetry" not in spec)  # unanswered, a face held along its normal only is read as a symmetry cut: the unsafe case
    out = {"elastic": None, "below": None, "tets": int(M.mesh.nelements), "shell": None, "squash": None, "planes": planes, "error": None, "flat": _flat_share(M)}
    keep = getattr(M, "u", None)
    try:
        kw = dict(modes=1, bound=SB.PROOF_SPAN * bar, sy=sy, reverse=False)
        try:
            r = M.buckle(E, nu, symmetry=both, **kw)
        except ValueError as e:
            if not both or "not square" not in str(e):
                raise
            both, r = False, M.buckle(E, nu, **kw)
        out.update(elastic=r["factors"][0] if r["factors"] else None, below=r["no_buckling_below"], shell=r["thin_curved"], squash=M.yield_factor(sy, 1) if sy else None)
    except SC.SolidError as e:
        out["error"] = str(e)
    if keep is not None:
        M.u = keep
    return both, out


def _flat_share(M):
    """share of the volume in elements longer than FLAT_ELEMENT x their height: in a thin wall they read bending far too stiff"""
    P = M.mesh.p[:, M.mesh.t[:4]].transpose(2, 1, 0)
    vol = np.abs(np.linalg.det(P[:, 1:] - P[:, :1]))
    face = np.stack([np.linalg.norm(np.cross(P[:, b] - P[:, a], P[:, c] - P[:, a]), axis=1) for a, b, c in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))]).max(axis=0)
    long = np.stack([np.linalg.norm(P[:, a] - P[:, b], axis=1) for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))]).max(axis=0)
    return float(vol[long * face > FLAT_ELEMENT * vol].sum() / vol.sum())


def _settle_buckling(buckles, buckling, models, bar, finer, h):
    """solve buckling on finer meshes until the factor has settled or is clearly too low; meshes made for the stress first, then others"""
    far = lambda q: q["elastic"] is None or q["elastic"] >= 10 * bar  # noqa: E731
    if buckles[0]["error"] or BUCKLING_MARGIN * (buckles[0]["elastic"] or math.inf) < bar or far(buckles[0]) and buckles[0]["flat"] < 0.05:
        return
    ready = [M for M in models[1:] if M.mesh.nelements >= 1.3 * buckles[0]["tets"]][:1]
    while len(buckles) < 6:
        if ready:
            M = ready.pop(0)
        else:
            h /= 1.5
            M = finer(h)
            if M.mesh.nelements < 1.3 * buckles[-1]["tets"]:
                continue
            if M.mesh.nelements > MAX_BUCKLING_TETS:
                return
        buckling(M)
        a, b = buckles[-2:]
        if b["error"] or a["elastic"] is None and b["elastic"] is None or b["elastic"] is not None and (BUCKLING_MARGIN * b["elastic"] < bar or a["elastic"] is not None and abs(a["elastic"] / b["elastic"] - 1) <= BUCKLING_CHANGE):
            return


def _buckling_row(row, res, buckles, sy, kind, bar, symmetry, answered):
    """does a part under compression buckle first? Linear buckling, moved by the change between two meshes, through the column curve that also covers yield; solid_buckling does it in full."""
    from . import solid_buckling as SB
    a, b = (buckles * 2)[-2:]
    planes, both = b["planes"], bool(b["planes"]) and (symmetry or not answered)
    fail, lam, v, shell, note = b["error"], b["elastic"], None, b["shell"], ""
    if not fail:
        low = b["below"] if lam is None else lam
        if len(buckles) > 1 and lam is not None and BUCKLING_MARGIN * lam >= bar:
            shift = abs((a["elastic"] if a["elastic"] is not None else a["below"]) - lam)
            if shift > BUCKLING_CHANGE * lam and BUCKLING_MARGIN * (lam - 3 * shift) < bar:
                fail = f"it is {lam:.3g} x with {b['tets']} elements but was {lam + shift:.3g} x with {a['tets']}, so it has not settled: the mesh is too coarse for a wall this thin, use a smaller maxh_mm"
            low = max(lam - shift, 0.0)
            note = f", {low:.3g} after the change between two meshes"
        elif len(buckles) == 1 and b["flat"] > 0.05 and BUCKLING_MARGIN * low >= bar:
            fail = "the elements are too flat for a wall this thin, and a finer mesh would be too big: use solid_buckling"
        el = BUCKLING_MARGIN * low
        if shell:
            el *= SB.cylinder_knockdown(min(shell["radius_over_thickness"], 1499.0), 1.0)
        v = SB.column_curve(b["squash"], el) if sy and kind != "brittle" else el
    res["buckling"] = {"elastic": lam, "judged": None if fail else v, "symmetry_planes": planes, "error": fail, "meshes": [[q["tets"], q["elastic"]] for q in buckles]}
    row("buckling", f"A part under compression must carry at least {bar:g} x the load before it buckles: " + (f"NOT FOUND ({fail})." if fail else f"it carries {v:.3g} x"
        + (f" (elastic buckling at {lam:.3g} x{note})." if lam is not None else " at least; no elastic buckling found up to there.") + (" Thin curved wall: lowered for small dents (NASA SP-8007)." if shell else "")
        + (f" Modes that bend the other way across {', '.join(planes)} were counted too; if a real guide holds that face from both sides, set symmetry: false." if both and v < bar else "")
        + (" solid_buckling gives the full answer." if v < bar else "")),
        "Does it stay straight under the load?", not fail and v >= bar, None if fail else v, bar, ">=", "x load",
        f"linear buckling on {'two meshes, moved by the change between them' if len(buckles) > 1 else 'the first mesh'}, x {BUCKLING_MARGIN:g}, AISC 360 E3 column curve; imperfect real parts buckle lower")


def solid_fea(job, out, log, **opts):
    """3D linear-elastic FEA of a STEP/STL part with quadratic tets on two meshes: peak stress, factor of safety, sharp corners, buckling under compression, displacement, reaction balance; simulation only.

    job: {geometry: path to .step/.stp/.brep/.stl, maxh_mm, refine?: second maxh (default maxh_mm / 1.5), material (materials.py name) or E_mpa + nu + yield_mpa,
          material_kind?: ductile (von Mises) | brittle (modified Mohr: largest tension against yield_mpa = its breaking strength in tension, compression against compressive_mpa, 3 x that when not given); not given for a hand-typed material: both,
          fixes: [{select, dofs?, on?}], loads: [{select, force: [Fx,Fy,Fz]} | {select, pressure}], min_factor_of_safety? (1.5, said in the result when it is the default),
          values_from?: where a typed E or yield comes from, needed when it is over 10 % above the named material, stl_flats_are_real?: true if the flats of an STL are the part and not the steps of a round,
          stress_error_band? (0.4, and 0.1 where the peak has settled; 0.5 and 0.2 for an STL whose smooth surface is not found; given, it holds everywhere and can only be raised), max_mesh_change? (0.15, at most 0.3), corner_radius_mm? (0.2: what a sharp inside corner really has),
          symmetry?: false if a face held along its normal only is a real guide and not a symmetry cut, deep_support?: true if a clamp really encloses over 40 % of the part,
          corner_yielding?: "accept" if a small yielded spot at a sharp inside corner is acceptable (ductile metal, load that does not repeat),
          bonded: true is needed for a file with several solids that touch and really are one piece, grading?, solver?}. Unknown keys are refused. Selectors: see the module docstring."""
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
