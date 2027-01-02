"""What solid_modal, solid_buckling and solid_contact share: curved quadratic meshes and strict reading of a spec. Simulation only, nothing built.

A straight-sided tet beside a hole leaves material inside the hole, so a thin web next to it comes out far too stiff (2.7 x in frequency on a
0.4 mm web between two R8 holes, found in review 1 Jan 2027). Mid-edge nodes go onto the CAD surface here, and `curvature` scales Netgen's own
curvature rule so a second mesh is finer at curved faces too."""
import math
import os

import numpy as np

from . import solid_fea as SF


class SolidError(RuntimeError):
    """a solve that did not give a usable answer: the check fails"""


def known_keys(d, allowed, where):
    """a misspelt key must never be dropped silently: a lost limit, fix or mass turns a failing part into a passing one"""
    from phlasma.core.jobs import BadJob
    if not isinstance(d, dict):
        raise BadJob(f"{where}: expected an object, got {d!r}")
    unknown = sorted(str(k) for k in set(d) - set(allowed))
    if unknown:
        raise BadJob(f"{where}: unknown keys {unknown}; known: {sorted(allowed)}")


SELECT_KEYS = {"plane", "at", "tol", "box", "near", "radius", "cad_face"}


def check_select(sel, where):
    from phlasma.core.jobs import BadJob
    if callable(sel):
        return
    known_keys(sel, SELECT_KEYS, where + " select")
    kinds = [k for k in ("plane", "box", "near", "cad_face") if k in sel]
    if len(kinds) != 1:
        raise BadJob(f"{where} select: give exactly one of plane, box, near, cad_face; got {kinds or 'none'}")


def without_private(job):
    """a job without the bookkeeping keys core.jobs.load_job adds (_job_dir, _path, ...); _dir stays, it locates the geometry"""
    return {k: v for k, v in job.items() if k == "_dir" or not str(k).startswith("_")}


E_RANGE_MPA = (1e-3, 1.5e6)    # MY CHOICE: soft gel to above diamond (about 1.1e6); outside it the unit is wrong (GPa or Pa typed as MPa)
MAX_YIELD_MPA = 1e4            # MY CHOICE: above any engineering metal; 250e6 is a yield typed in Pa
MAX_MESH_CHANGE = 0.3          # MY CHOICE: no spec may loosen a mesh-change limit beyond this; a row that allows more says nothing


def check_material(E, sy, where):
    """refuse a modulus or yield stress that can only be a unit slip: in Pa, both make a failing part pass by a factor of a million"""
    from phlasma.core.jobs import BadJob
    if not E_RANGE_MPA[0] <= E <= E_RANGE_MPA[1]:
        raise BadJob(f"{where}: E = {E:g} MPa is not a real material; E_mpa is in MPa (steel about 200000)")
    if sy is not None and not 0 < sy <= MAX_YIELD_MPA:
        raise BadJob(f"{where}: yield = {sy:g} MPa is not a real material; yield_mpa is in MPa (steel about 250)")


def loosened(value, default, what):
    """text for a row whose limit the spec set looser than this tool's default; empty when it did not"""
    return f" The {what} limit was loosened by the spec: {value:g} instead of {default:g}." if value > default else ""


def flag(d, key, default=False, where="spec"):
    """a real true/false: the string "false" is not true"""
    from phlasma.core.jobs import BadJob
    v = d.get(key, default)
    if not isinstance(v, bool):
        raise BadJob(f"{where}: {key} must be true or false, got {v!r}")
    return v


def read_lists(spec, tool, fix_lists, load_keys):
    """strict reading of fixes and loads: a misspelt or mistyped entry is refused, never dropped or guessed"""
    from phlasma.core.jobs import BadJob

    def numbers(v, n, what):
        v = [v] if n == 1 else v
        if not (isinstance(v, (list, tuple)) and len(v) == n and all(isinstance(q, (int, float)) and not isinstance(q, bool) and math.isfinite(q) for q in v)):
            raise BadJob(f"{tool}: {what} must be {'a finite number' if n == 1 else f'{n} finite numbers'}, got {v!r}")

    def selector(sel, where):
        check_select(sel, where)
        if isinstance(sel, dict) and isinstance(sel.get("plane"), dict):
            known_keys(sel["plane"], {"point", "normal"}, where + " select plane")
    for key in (*fix_lists, "loads"):
        if not isinstance(spec.get(key) or [], (list, tuple)):
            raise BadJob(f"{tool}: {key} must be a list")
    for key in fix_lists:
        for k, fx in enumerate(spec.get(key) or ()):
            where = f"{tool}: {key}[{k}]"
            known_keys(fx, {"select", "dofs", "on"}, where)
            selector(fx.get("select"), where)
            d = fx.get("dofs", "xyz")
            if not (isinstance(d, str) and d and set(d) <= set("xyz")):
                raise BadJob(f"{where}: dofs must be made of x, y and z, got {d!r}")
            if fx.get("on", "faces") not in ("faces", "points"):
                raise BadJob(f"{where}: on must be faces or points, got {fx['on']!r}")
    for k, ld in enumerate(spec.get("loads") or ()):
        where = f"{tool}: loads[{k}]"
        known_keys(ld, load_keys, where)
        for key, n in (("force", 3), ("pressure", 1), ("gravity", 3)):
            if ld.get(key) is not None:
                numbers(ld[key], n, f"loads[{k}] {key}")
        if ld.get("gravity") is None:
            selector(ld.get("select"), where)
        flag(ld, "constant", False, where)
        flag(ld, "follower", True, where)


GUIDE_COS = float(np.cos(np.radians(10)))  # MY CHOICE: held direction within 10 degrees of the face normal counts as "along its normal"


def guide_planes(mesh, basis, fixed):
    """flat boundary faces held in one direction only, and that direction (nearly) their normal: a symmetry cut, or a real two-sided guide.

    mesh, basis: of a solid_fea.Model (straight or curved); fixed: indices of the held dofs. Coplanar patches count as one plane.
    Returns [{"label": "y = 0", "axis": held axis 0-2, "normal": [..], "point": [..], "nodes": P2 node numbers (dof = 3 * node + axis)}]."""
    held = np.zeros(basis.N, dtype=bool)
    held[np.fromiter(fixed, dtype=np.int64)] = True
    held = held.reshape(-1, 3)
    X = basis.doflocs[:, ::3].T
    scale = float(np.ptp(X, axis=0).max())
    fac = mesh.boundary_facets()
    vert, edges = mesh.facets[:, fac], np.sort(mesh.edges, axis=0)
    nv = int(edges.max()) + 1
    key = edges[0].astype(np.int64) * nv + edges[1]
    order = np.argsort(key)
    mids = []
    for a, b in ((0, 1), (1, 2), (0, 2)):
        lo, hi = np.minimum(vert[a], vert[b]).astype(np.int64), np.maximum(vert[a], vert[b])
        mids.append(basis.edge_dofs[0][order[np.searchsorted(key[order], lo * nv + hi)]] // 3)
    nodes = np.vstack([basis.nodal_dofs[0][vert] // 3, *mids]).T  # facets x 6
    P = X[nodes]
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    n /= np.linalg.norm(n, axis=1)[:, None]
    flat = np.abs(np.einsum("fij,fj->fi", P - P[:, :1], n)).max(axis=1) < 1e-5 * scale
    out = []
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        h = held[nodes]
        left = np.nonzero(flat & (np.abs(n[:, a]) > GUIDE_COS) & h[:, :, a].all(axis=1) & ~h[:, :, b].all(axis=1) & ~h[:, :, c].all(axis=1))[0]
        while len(left):
            n0, p0 = n[left[0]] * np.sign(n[left[0], a]), P[left[0], 0]
            same = (np.abs(n[left] @ n0) > 1 - 1e-6) & (np.abs((P[left] - p0) @ n0).max(axis=1) < 1e-5 * scale)
            at = float(p0 @ n0)
            at = 0.0 if abs(at) < 1e-6 * scale else at
            out.append({"label": f"{'xyz'[a]} = {at:.6g}" if abs(n0[a]) > 1 - 1e-9 else "with normal (" + ", ".join(f"{v:.4g}" for v in n0) + f") at ({', '.join(f'{v:.4g}' for v in p0)})",
                        "axis": a, "normal": n0.tolist(), "point": p0.tolist(), "nodes": np.unique(nodes[left[same]])})
            left = left[~same]
    return out


count_solids = SF.count_solids


def require_bonded(solids, bonded, where):
    """touching solids in one file are meshed as if glued; the spec has to say that they are"""
    from phlasma.core.jobs import BadJob
    if solids > 1 and not bonded:
        raise BadJob(f"{where}: the file holds {solids} solids, which would be welded together where they touch. Set \"bonded\": true if they really are one part, or use solid_contact")


# ---------------------------------------------------------------- mesh with mid-edge nodes on the CAD surface
def _mesh_once(src, maxh, grading, curvature, local):
    local = [(*q, h) for q, h in local]
    if isinstance(src, (str, os.PathLike)) and os.path.splitext(str(src))[1].lower() not in SF.CAD_FILES or type(src).__module__.startswith("netgen"):
        return SF.mesh_apart(src, maxh, grading, local=local)  # STL: facets are the geometry; an unknown file type raises there
    if isinstance(src, dict) and "slab" in src:
        raise ValueError("solid_common: a slab is for solid_contact only")
    return SF.mesh_apart(src, maxh, grading, curvature, local, mid=True)


def mesh_curved(src, maxh, grading=0.3, curvature=1.0, local=()):
    """like solid_fea.mesh_geometry (curvature = Netgen `curvaturesafety`, more = finer on curved faces), plus `mid` = {(i, j): point} for the edges whose
    mid-node lies off the chord (curved CAD faces), `cad_volume`, and `maxh_used`: a mesh whose volume is off the CAD volume by more than
    MAX_VOLUME_ERROR is another part, so it is made again finer, and SolidError is raised if that does not help.
    `local` = [((x, y, z), h)]: element size at most h around that point."""
    h, tried = float(maxh), []
    for _ in range(6):
        m = _mesh_once(src, h, grading, curvature, local)
        m["maxh_used"] = h
        if not m.get("mid"):  # an STL (its facets are the geometry) or flat faces only
            return m
        err = volume_error(m)
        if err <= MAX_VOLUME_ERROR:
            return m
        tried.append(f"{100 * err:.2g} % at {h:.3g} mm")
        h, curvature = 0.75 * h, curvature / 0.75
    raise SolidError(f"the mesh does not fill the part to {100 * MAX_VOLUME_ERROR:g} % of its volume ({', '.join(tried)}): use a smaller maxh_mm")


def volume_error(m):
    """relative difference between the volume of the curved mesh of `m` (from mesh_curved) and the CAD volume"""
    from skfem import MeshTet
    c, _ = curve_mesh(MeshTet(m["points"].T, m["tets"].T), m["mid"])
    return abs(mesh_volume(c) / m["cad_volume"] - 1)


def mesh_volume(mesh2):
    """volume of a MeshTet2 (the local volume ratio is a cubic, so a rule of order 3 is exact)"""
    from skfem import Basis, ElementTetP0
    return float(Basis(mesh2, ElementTetP0(), intorder=3).dx.sum())


def _curved_mesh(X, t):
    """skfem MeshTet2 with a sturdier inverse map: skfem's own Newton starts outside the tet and clips to a cube, which cycles on elements
    that are strongly curved (seen 1 Jan 2027 on a cylinder with 6 elements around)."""
    from skfem import MeshTet2
    from skfem.mapping import MappingIsoparametric

    class Mapping(MappingIsoparametric):
        def invF(self, x, tind=None, newton_max_iters=50, newton_tol=1e-10):
            Y = np.full(x.shape, 0.25)
            for _ in range(newton_max_iters):
                d = np.einsum("ijkl,jkl->ikl", self.invDF(Y, tind), x - self.F(Y, tind))
                Y = Y + d
                if np.abs(d).max() < newton_tol:
                    return Y
            raise SolidError("curved element too distorted: use a smaller maxh_mm")
    m = MeshTet2(X, t)
    object.__setattr__(m, "_cached_mapping", Mapping(m, m.elem(), m.bndelem))
    return m


MAX_VOLUME_ERROR = 0.005   # the meshed volume may differ from the CAD volume by this much; more means the mesh is another part
MIN_JACOBIAN = 0.05        # smallest local volume ratio of a curved element to its straight tet, at the 10 nodes
_EDGES = ((0, 1), (1, 2), (0, 2), (0, 3), (1, 3), (2, 3))  # edge order of skfem MeshTet.t2e
_NODES10 = np.array([[0., 1, 0, 0, .5, .5, 0, 0, .5, 0], [0., 0, 1, 0, 0, .5, .5, 0, 0, .5], [0., 0, 0, 1, 0, 0, 0, .5, .5, .5]])


def _jacobians(V, off):
    """det of the quadratic map at the 10 nodes over that of the straight tet. V (ne, 4, 3) corners, off (ne, 6, 3) how far each mid-node is off its chord."""
    lam = np.vstack([1 - _NODES10.sum(axis=0), _NODES10])
    dlam = np.vstack([-np.ones(3), np.eye(3)])
    J0 = np.einsum("eni,nj->eij", V, dlam)
    bump = np.stack([4 * (lam[a][:, None] * dlam[b] + lam[b][:, None] * dlam[a]) for a, b in _EDGES])  # (6, 10, 3): gradient of 4 La Lb
    J = J0[:, None] + np.einsum("eki,kqj->eqij", off, bump)
    return np.linalg.det(J) / np.linalg.det(J0)[:, None]


def curve_mesh(mesh, mid):
    """put the mid-edge nodes in `mid` (from mesh_curved) onto the CAD surface. Returns (MeshTet2, number of elements with an edge that could not go
    all the way because the element would fold). Only the edge that folds an element is pulled back, and only as far as needed: putting whole elements
    back on their chords took 8 % off a 10 mm rod and filled in the holes beside a thin web (review 2, 1 Jan 2027)."""
    from skfem import Basis, ElementTetP2
    m = mesh
    edge = {(int(i), int(j)): e for e, (i, j) in enumerate(np.sort(m.edges, axis=0).T)}
    b2 = Basis(m, ElementTetP2(), intorder=2)
    X = b2.doflocs.copy()
    dof = b2.edge_dofs[0]
    idx = np.array([edge[k] for k in mid if k in edge], dtype=np.int64)
    off = np.zeros((m.edges.shape[1], 3))
    off[idx] = np.array([mid[k] for k in mid if k in edge]).reshape(-1, 3) - X[:, dof[idx]].T
    part = np.ones(len(off))  # how far each mid-node goes: 1 = on the surface
    V = np.moveaxis(m.p[:, m.t], 0, -1).transpose(1, 0, 2)
    touched = np.zeros(m.t.shape[1], bool)
    todo = np.arange(m.t.shape[1])

    def short(el, e, pt):
        """how far below MIN_JACOBIAN an element is, summed over its nodes"""
        return np.maximum(MIN_JACOBIAN - _jacobians(V[el], off[e] * pt[..., None]), 0).sum(axis=1)
    for _ in range(500):
        e = m.t2e[:, todo].T
        bad = short(todo, e, part[e]) > 0
        todo, e = todo[bad], e[bad]
        if len(todo) == 0:
            break
        touched[todo] = True
        left = np.stack([short(todo, e, part[e] * (1 - 0.15 * (np.arange(6) == k))) for k in range(6)], axis=1)
        worst = np.unique(e[np.arange(len(todo)), left.argmin(axis=1)])
        part[worst] *= 0.85
        part[worst[part[worst] < 0.05]] = 0.0
        todo = np.unique(np.concatenate([todo, np.nonzero(np.isin(m.t2e, worst).any(axis=0))[0]]))  # neighbours share the edge
    else:
        raise SolidError("curved elements still fold: use a smaller maxh_mm")
    X[:, dof] += (off * part[:, None]).T
    return _curved_mesh(X, m.t), int(touched.sum())


# ---------------------------------------------------------------- what an STL file itself says
def _on_segments(x, seg, tol):
    """for points x (k, n, 3): True for each n whose k points all lie within tol of some segment in seg (m, 2, 3)"""
    from scipy.spatial import cKDTree
    if len(seg) == 0 or x.shape[1] == 0:
        return np.zeros(x.shape[1], dtype=bool)
    a, d = seg[:, 0], seg[:, 1] - seg[:, 0]
    L = np.linalg.norm(d, axis=1)
    step = max(float(np.median(L)), tol)
    n = np.maximum(np.ceil(L / step).astype(int), 1)
    own = np.repeat(np.arange(len(seg)), n)
    t = (np.arange(len(own)) - np.repeat(np.cumsum(n) - n, n) + 0.5) / n[own]
    tree = cKDTree(a[own] + t[:, None] * d[own])
    ok = np.ones(x.shape[1], dtype=bool)
    for p in x:
        for i, near in enumerate(tree.query_ball_point(p, 0.5 * step + tol)):
            if ok[i]:
                j = np.unique(own[near]) if near else []
                ok[i] = bool(len(j)) and float(np.linalg.norm(p[i] - a[j] - np.clip(np.einsum("ij,ij->i", p[i] - a[j], d[j]) / L[j] ** 2, 0, 1)[:, None] * d[j], axis=1).min()) <= tol
    return ok


def stl_facts(path):
    """{"corners": inside edges of the file that turn by more than CORNER_FLAT, (m, 2, 3); "slivers": facets lower than SLIVER x the part; "thinnest_mm"}"""
    import trimesh
    m = trimesh.load(str(path), file_type="stl", process=False)
    t = m.triangles
    high = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / np.maximum(np.linalg.norm(t - np.roll(t, 1, axis=1), axis=2).max(axis=1), 1e-300)
    limit = SLIVER * float(np.ptp(t.reshape(-1, 3), axis=0).max())
    m.merge_vertices()
    k = (m.face_adjacency_angles > math.radians(CORNER_FLAT)) & ~m.face_adjacency_convex
    return {"corners": m.vertices[m.face_adjacency_edges[k]], "slivers": int((high < limit).sum()), "sliver_mm": limit, "thinnest_mm": float(high.min())}


# ---------------------------------------------------------------- a model on a curved mesh, and where its stress is judged
CORNER_CAD = 25.0              # degrees. MY CHOICE: a fillet facet that spans 90 degrees still reads tangent to within 6 (120 degrees: 11), so more than this is a corner
CORNER_FLAT = 75.0             # degrees. MY CHOICE: flat facets round a 90 degree fillet turn by at most 45 an edge, so only more than this is surely a corner; less counts in full
# Known error of the peak stress after it is moved by the change between the two meshes, measured 1 Jan 2027 on parts with a known answer at 8-14 starting sizes each,
# the largest as big as the part (table in docs/benchmarks/solid_buckling.md). The peak is raised by it before it meets its limit; a spec may raise it, never lower it.
STRESS_BAND = 0.40             # STEP/BREP: worst 25.3 % low, true / judged 1.34 (0.4 mm web, 7 mm elements); holes, notches and fillets at worst 11.1 % low, 1.13
STRESS_BAND_FACETS = 0.50      # STL, whose flat facets leave out part of a fillet: worst 28.9 % low, true / judged 1.41 (hole d 8, elements as big as the part)
SLIVER = 2e-4                  # MY CHOICE: an STL facet lower than this x the part size is called a sliver in a message


def rigid_modes(comp, x):
    B = np.zeros((len(comp), 6))
    for c in range(3):
        B[comp == c, c] = 1.0
    for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
        B[comp == a, 3 + k] = -x[b, comp == a]
        B[comp == b, 3 + k] = x[a, comp == b]
    return B


def no_area(mesh):
    """tets of a mesh that are flat to round-off, or have a face that is; they come from facets without area in an STL"""
    V = np.asarray(mesh["points"])[np.asarray(mesh["tets"])]
    size = np.linalg.norm(V[:, [0, 0, 0, 1, 1, 2]] - V[:, [1, 2, 3, 2, 3, 3]], axis=2).max(axis=1)
    vol = np.abs(np.linalg.det(V[:, 1:] - V[:, :1]))
    face = np.stack([np.linalg.norm(np.cross(V[:, b] - V[:, a], V[:, c] - V[:, a]), axis=1) for a, b, c in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))]).min(axis=0)
    return int(((vol < 1e-12 * size ** 3) | (face < 1e-9 * size ** 2)).sum())


class CurvedModel(SF.Model):
    """solid_fea.Model on a mesh from mesh_curved: mid-edge nodes on the CAD surface, stress at all 10 nodes of an element"""

    tool = "solid_fea"  # the name in front of its messages
    part_facets = False  # True: a load on part of a CAD face also covers the part of a triangle that its selector covers

    def __init__(self, points, tets, faces=None, face_ids=None, mid=None, cad_volume=None, stl_corners=None, **_):  # **_: so that a mesh dict can be passed whole
        super().__init__(points, tets, faces, face_ids)
        self._mid = mid or {}
        self.from_cad = cad_volume is not None and self._face_of is not None  # mesh_curved gives it for STEP/BREP only: face_ids are then real CAD faces
        self.stl_corners = stl_corners
        self.exact_facets = mid is None and faces is None  # a mesh built by hand, not by a mesher from a file: its facets are the part
        from skfem import Basis
        self.straightened, self.curved = 0, bool(mid)
        if mid:
            self.mesh, self.straightened = curve_mesh(self.mesh, mid)
        self.basis = Basis(self.mesh, self.elem, intorder=4 if mid else 3)  # straight tets: grad . sigma . grad is cubic

    def _check_held(self, D, what):
        X = self.basis.doflocs
        R = rigid_modes(D % 3, (X[:, D] - X.mean(axis=1, keepdims=True)) / self.scale) if len(D) else np.zeros((1, 6))
        if np.linalg.matrix_rank(R, tol=1e-6) < 6:
            raise ValueError(f"{self.tool}: the {what} leave the part free to move as a rigid body")

    def area(self, fac):
        """area of the curved faces: using the flat-triangle area would overload a round end face (4.6 % on a 12-sided cylinder mesh)."""
        from skfem import FacetBasis
        return float(FacetBasis(self.mesh, self.elem, facets=fac, intorder=4).dx.sum())

    def _strain_q(self, u, basis=None):
        G = np.asarray((basis or self.basis).interpolate(u).grad)
        return 0.5 * (G + np.transpose(G, (1, 0, 2, 3)))

    def _stress_q(self, u, basis=None):
        eps = self._strain_q(u, basis)
        s = 2 * self.mu * eps
        tr = self.lam * (eps[0, 0] + eps[1, 1] + eps[2, 2])
        for i in range(3):
            s[i, i] += tr
        return s

    def load(self, select, force=None, pressure=None):
        """as solid_fea.Model. With `part_facets`, triangles that straddle the edge of the selected area, on the CAD faces it lies on, are loaded as far as it covers them:
        left out, a pressure on the last 30 mm of a bar lost a third of its force on a coarse mesh."""
        fac = self.facets(select)
        if not self.part_facets or self._face_of is None or len(fac) == 0 or (isinstance(select, dict) and "cad_face" in select) or (force is None) == (pressure is None):
            return super().load(select, force=force, pressure=pressure)
        from skfem import FacetBasis, LinearForm
        rest = self.bfacets[np.isin(self._face_of, np.unique(self._face_of[np.isin(self.bfacets, fac)])) & ~np.isin(self.bfacets, fac)]
        on = None
        if len(rest):
            fb = FacetBasis(self.mesh, self.elem, facets=rest, intorder=12)
            x = np.asarray(fb.global_coordinates())
            on = SF._predicate(select, self.scale)(x.reshape(3, -1)).reshape(x.shape[1:]).astype(float)
            extra = float((on * fb.dx).sum())
        if on is None or extra < 1e-3 * self.area(fac):
            return super().load(select, force=force, pressure=pressure)
        area = self.area(fac) + extra
        t = np.zeros(3) if force is None else np.asarray(force, float) / area
        p = 0.0 if pressure is None else float(pressure)

        @LinearForm
        def lf(v, w):
            return w["on"] * sum((t[i] - p * w.n[i]) * v[i] for i in range(3))
        fv = self._traction(fac, lambda w: [t[i] - p * w.n[i] for i in range(3)]) + lf.assemble(fb, on=on)
        self.f += fv
        self.loads.append({"faces": int(len(fac)), "area_mm2": area, "resultant_n": [float(fv[c::3].sum()) for c in range(3)],
                           "magnitude_n": abs(p) * area if force is None else float(np.linalg.norm(t)) * area})
        return fv

    def bodies(self):
        """number of pieces that are not joined through the face of an element (an edge or a corner carries no moment)"""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        a, b = self.mesh.f2t[:, self.mesh.f2t[1] >= 0]
        n = self.mesh.nelements
        return int(connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(n, n)), directed=False)[0])

    def wrapped(self):
        """largest share of the part's volume that lies inside one support: enclosed by faces held in two directions or more, or held through and through. Nothing in there can bend"""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        held = np.zeros(self.basis.N, dtype=bool)
        held[np.fromiter(self.fixed, dtype=np.int64)] = True
        held = held.reshape(-1, 3).sum(axis=1) >= 2
        w = self.basis.dx.sum(axis=1)
        out = float(w[self._locked()].sum())
        T = self.mesh.facets[:, self.bfacets]
        k = held[T].all(axis=0)
        fac, T = self.bfacets[k], T[:, k]
        if len(fac):
            P, n = self.mesh.p, self.mesh.nvertices
            x = P[:, T].mean(axis=1)
            N = 0.5 * np.cross((P[:, T[1]] - P[:, T[0]]).T, (P[:, T[2]] - P[:, T[0]]).T).T
            N *= np.sign(np.einsum("ij,ij->j", N, x - P[:, self.mesh.t[:4, self.mesh.f2t[0, fac]]].mean(axis=1)))
            patch = connected_components(coo_matrix((np.ones(2 * len(fac)), (np.r_[T[0], T[1]], np.r_[T[1], T[2]])), shape=(n, n)), directed=False)[1][T[0]]
            for q in np.unique(patch):
                i, A = patch == q, np.linalg.norm(N[:, patch == q], axis=0)
                out = max(out, float(np.einsum("ij,ij->", x[:, i] - (x[:, i] @ A / A.sum())[:, None], N[:, i])) / 3)
        return out / float(w.sum())

    def sharp_corner_stress(self, u):
        """elements at sharp inside corners away from the supports: (mean stress (3, 3, n), place (3, n), element size (n,)); empty without such a corner"""
        _, edges, _ = self._sharp()
        at = np.zeros(self.mesh.nvertices, dtype=bool)
        at[edges] = True
        held = np.zeros(self.basis.N, dtype=bool)
        held[self.D] = True
        t = self.mesh.t[:4]
        e = np.nonzero(at[t].any(axis=0) & ~(held.reshape(-1, 3).sum(axis=1) >= 2)[t].any(axis=0))[0]
        return self._means(u, e)

    def _corner_edges(self):
        """vertex pairs of the boundary edges that are sharp INSIDE corners, where elastic stress has no limit, as opposed to a fillet, where it has a
        value that must be counted however few elements there are around it.

        CAD: facets of two different CAD faces whose surface normals, taken at the shared edge from the true points of the CAD faces and not from the flat
        facets, turn by more than CORNER_CAD; a fillet is tangent there, a fillet facet of the same face never counts. Two flat CAD faces (a part redrawn from
        facets) and any other mesh turn by more than CORNER_FLAT, and an STL must itself have such an edge at that place. Anything else is counted in full.
        Returns (those pairs, vertices on hollow surfaces: fillets, holes, and inside edges too blunt to be a corner)."""
        m, fac = self.mesh, self.bfacets
        nv, P, T = m.nvertices, m.p.T, m.facets[:, fac].T  # (facets, 3)
        sides = ((0, 1, 2), (1, 2, 0), (2, 0, 1))  # edge a b, far corner c
        off = np.zeros((len(fac), 3, 3))  # how far the CAD puts each mid-edge node off its chord, also where curve_mesh had to hold it back
        if self._mid:
            q = np.array(list(self._mid), dtype=np.int64)
            key = q[:, 0] * nv + q[:, 1]
            o = np.argsort(key)
            key, val = key[o], (np.array(list(self._mid.values())) - 0.5 * (P[q[:, 0]] + P[q[:, 1]]))[o]
            for k, (a, b, _) in enumerate(sides):
                want = np.minimum(T[:, a], T[:, b]).astype(np.int64) * nv + np.maximum(T[:, a], T[:, b])
                i = np.minimum(np.searchsorted(key, want), len(key) - 1)
                off[:, k] = np.where((key[i] == want)[:, None], val[i], 0.0)
        out = P[T].mean(axis=1) - P[m.t[:, m.f2t[0, fac]].T].mean(axis=1)
        bent = np.linalg.norm(off, axis=2).max(axis=1) > 1e-9 * self.scale
        ed, own, nn, tt = [], [], [], []
        for k, (a, b, c) in enumerate(sides):
            along = P[T[:, b]] - P[T[:, a]]
            into = P[T[:, c]] - 0.5 * (P[T[:, a]] + P[T[:, b]]) - 2 * off[:, k] + 2 * off[:, (k + 1) % 3] + 2 * off[:, (k + 2) % 3]  # of the quadratic facet
            n = np.cross(along, into)
            n /= np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]
            n[np.einsum("ij,ij->i", n, out) < 0] *= -1
            ed.append(np.sort(T[:, [a, b]], axis=1))
            own.append(np.arange(len(fac)))
            nn.append(n)
            tt.append(into / np.maximum(np.linalg.norm(into, axis=1), 1e-300)[:, None])
        ed, own, nn, tt = (np.concatenate(q) for q in (ed, own, nn, tt))
        o = np.lexsort(ed.T)
        ed, own, nn, tt = ed[o], own[o], nn[o], tt[o]
        k = np.nonzero((ed[1:] == ed[:-1]).all(axis=1))[0]
        turn = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", nn[k], nn[k + 1]), -1, 1)))
        inside = (np.einsum("ij,ij->i", nn[k], tt[k + 1]) > 0) & (np.einsum("ij,ij->i", nn[k + 1], tt[k]) > 0)  # both: a flat facet beside a small hole can fold in its own plane
        f, g = own[k], own[k + 1]
        if self.from_cad:
            sharp = (self._face_of[f] != self._face_of[g]) & (turn > np.where(bent[f] | bent[g], CORNER_CAD, CORNER_FLAT))
        elif self.stl_corners is None:
            sharp = np.zeros(len(k), dtype=bool) if not self.exact_facets else turn > CORNER_FLAT
        else:
            a, b = P[ed[k, 0]], P[ed[k, 1]]
            sharp = turn > CORNER_FLAT - 15  # the facets beside it may cut the corner a little; the file decides
            sharp[sharp] = _on_segments(np.stack([a, 0.5 * (a + b), b])[:, sharp], self.stl_corners, 1e-3 * self.scale)
        hollow = np.zeros(nv, dtype=bool)
        flat = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
        flat *= (np.sign(np.einsum("ij,ij->i", flat, out)) / np.maximum(np.linalg.norm(flat, axis=1), 1e-300))[:, None]
        hollow[T[(np.einsum("fki,fi->fk", off, flat) < -1e-6 * self.scale).any(axis=1)]] = True  # the CAD face lies inside the chord: a hollow
        hollow[ed[k[inside & ~sharp & (turn > 2)]]] = True
        return ed[k[sharp & inside]], hollow

    def _sharp(self):
        """(vertices where elastic stress has no limit: the rim of a held face, a point or line support, a sharp inside corner; of those the corner edges that are not held;
        vertices on hollow surfaces). See _corner_edges for what a sharp corner is."""
        if getattr(self, "_sharp_", None) is None:
            m = self.mesh
            T = m.facets[:, self.bfacets]
            sharp = np.zeros(m.nvertices, dtype=bool)
            held = np.zeros(self.basis.N, dtype=bool)
            held[self.D] = True
            hv = held[:3 * m.nvertices].reshape(-1, 3)
            for a in range(3):  # rim: a held vertex on a boundary facet that is not held itself, unless that only ends a symmetry plane
                part = ~hv[T, a].all(axis=0)
                rim = np.zeros(m.nvertices, dtype=bool)
                rim[T[:, part]] = True
                sharp |= rim & hv[:, a] & (hv.sum(axis=1) > 1)
                inner = np.zeros(m.nvertices, dtype=bool)
                inner[T[:, ~part]] = True
                sharp |= hv[:, a] & ~inner  # points and lines
            corners, hollow = self._corner_edges()
            sharp[corners] = True
            self._sharp_ = sharp, corners[~hv.all(axis=1)[corners].all(axis=1)], hollow
        return self._sharp_

    def stress_points(self, u, sig=None):
        """(stress tensors (3, 3, n), places (3, n)) where the peak is looked for: the quadrature points, and the 10 nodes of every element, averaged between the
        elements that meet there (one element alone overshoots by up to half on a coarse fillet). Elastic stress is infinite at the rim of a held face, at point
        supports and at sharp inside corners: nodes there are left out, and elements touching one count with their volume-mean stress, so a small member made only of
        them shows its load / area; but their nodes on a fillet or hole count where nothing else reaches them. See STRESS_BAND for how low this can come out."""
        from skfem import Basis
        m = self.mesh
        sig = self._stress_q(u) if sig is None else sig
        at = self._stress_q(u, Basis(m, self.elem, quadrature=(_NODES10, np.full(10, 1.0 / 60))))
        sharp, _, hollow = self._sharp()
        ends = np.array([[0, 1, 2, 3, 0, 1, 0, 0, 1, 2], [0, 1, 2, 3, 1, 2, 2, 3, 3, 3]])  # of the 10 nodes: corners, then edges in the order of t2e
        node = self._node10()
        skip = sharp[m.t[ends[0]].T] & sharp[m.t[ends[1]].T]
        touch = sharp[m.t].any(axis=0)
        clear = np.zeros(m.nvertices + m.edges.shape[1], dtype=bool)
        clear[node[~touch]] = True  # has an element without a sharp node: only those are averaged there
        w = self.basis.dx
        vol = w.sum(axis=1)
        fillet = (hollow[m.t[ends[0]].T] & hollow[m.t[ends[1]].T]) & ~skip & ~clear[node]  # no element there is free of sharp nodes, but a fillet is never left out
        e, q = np.nonzero(~touch[:, None] | fillet)
        W = np.bincount(node[e, q], vol[e], len(clear))
        avg = np.stack([np.bincount(node[e, q], at[i, j, e, q] * vol[e], len(clear))[W > 0] / W[W > 0] for i in range(3) for j in range(3)]).reshape(3, 3, -1)
        S = np.concatenate([sig[:, :, ~touch].reshape(3, 3, -1), avg, np.einsum("ijeq,eq->ije", sig[:, :, touch], w[touch]) / vol[touch]], axis=2)
        x = np.asarray(self.basis.global_coordinates())
        return S, np.concatenate([x[:, ~touch].reshape(3, -1), self.basis.doflocs[:, ::3][:, W > 0], np.einsum("ieq,eq->ie", x[:, touch], w[touch]) / vol[touch]], axis=1)

    def rim_elements(self, u):
        """elements at the rim of a support, whose stress counts with its mean only: (mean stress (3, 3, n), centre (3, n), size (n,)). As big as the part, they read its root
        stress a third too low, so a second mesh has to be finer there."""
        return self._means(u, self._at_rim())

    def _at_rim(self):
        sharp, edges, _ = self._sharp()
        rim = sharp.copy()
        rim[edges] = False
        return np.nonzero(rim[self.mesh.t[:4]].any(axis=0) & ~self._locked())[0]

    def _locked(self):
        """elements whose every node is held in two directions or more: they lie inside a support"""
        held = np.zeros(self.basis.N, dtype=bool)
        held[np.fromiter(self.fixed, dtype=np.int64)] = True
        return (held.reshape(-1, 3).sum(axis=1) >= 2)[self._node10()].all(axis=1)

    def rim_share(self):
        """share of the volume, outside the supports, in elements at the rim of a support"""
        w = self.basis.dx.sum(axis=1)
        return float(w[self._at_rim()].sum() / max(w[~self._locked()].sum(), 1e-300))

    def _means(self, u, e):
        w = self.basis.dx[e]
        vol = w.sum(axis=1)
        return np.einsum("ijeq,eq->ije", self._stress_q(u)[:, :, e], w) / vol, self.mesh.p[:, self.mesh.t[:4, e]].mean(axis=1), np.cbrt(6 * 2 ** 0.5 * vol)

    def _node10(self):
        """P2 node numbers of every element, in the order of _NODES10"""
        return np.concatenate([self.mesh.t.T, self.mesh.nvertices + self.mesh.t2e.T], axis=1)

    def corner_stress(self):
        """stress tensor at the 10 nodes of each element, unaveraged: (3, 3, nelems, 10). Linear from the four Gauss points, where a quadratic tet is most accurate;
        read at the nodes themselves the fillet of the stepped shaft in tools/bench_linear_static.py came out 3.5 % high instead of 0.6 %."""
        from skfem import Basis
        g = np.full((3, 4), (5 - 5 ** 0.5) / 20)
        g[0, 1] = g[1, 2] = g[2, 3] = (5 + 3 * 5 ** 0.5) / 20
        lin = lambda X: np.vstack([1 - X.sum(axis=0), X])  # noqa: E731
        s = self._stress_q(self.u, Basis(self.mesh, self.elem, quadrature=(g, np.full(4, 1.0 / 24))))
        return np.einsum("ijeg,gn->ijen", s, np.linalg.solve(lin(g), lin(_NODES10)))

    def nodal_stress(self):
        """nodal-averaged stress tensor at all P2 nodes, vertices first, in the order of basis.doflocs[:, ::3] (and of mesh.p on a curved mesh): (3, 3, nnodes)"""
        if getattr(self, "_nodal", None) is None:
            s, node = self.corner_stress(), self._node10().ravel()
            n = np.bincount(node)
            self._nodal = np.stack([np.bincount(node, s[i, j].ravel()) / n for i in range(3) for j in range(3)]).reshape(3, 3, -1)
            self._corner = s
        return self._nodal

    def _locate(self, points):
        """(element, local coordinates (3, n)) of points, which may sit on the surface: a point up to 2 % of an element outside is taken into it, because a coarse curved mesh misses the
        true surface by about that"""
        from scipy.spatial import cKDTree
        pts = np.asarray(points, float)
        mp, tree = self.basis.mapping, cKDTree(self.mesh.p[:, self.mesh.t[:4]].mean(axis=1).T)
        cell, X = np.zeros(len(pts), dtype=np.int64), np.zeros((3, len(pts)))
        for k, x in enumerate(pts):
            for n in (20, self.mesh.nelements):
                near = np.atleast_1d(tree.query(x, k=min(n, self.mesh.nelements))[1])
                y = self._local(x, near)
                inside = np.minimum(y.min(axis=0), 1 - y.sum(axis=0))
                if inside.max() > -0.02:
                    break
            else:
                raise ValueError(f"{self.tool}: point {x.tolist()} is outside the part")
            b = int(inside.argmax())
            cell[k], X[:, k] = near[b], y[:, b]
        return cell, X

    def _local(self, x, cells):
        """local coordinates of one point in each of the given elements (Newton; elements where it runs away are far from the point)"""
        mp, Y = self.basis.mapping, np.full((3, len(cells), 1), 0.25)
        for _ in range(20):
            Y = np.clip(Y + np.einsum("ijkl,jkl->ikl", mp.invDF(Y, cells), x[:, None, None] - mp.F(Y, cells)), -2, 3)
        return Y[:, :, 0]

    @staticmethod
    def _shape10(X):
        """the 10 quadratic shape functions at local points X (3, n), in the order of _NODES10"""
        L = np.vstack([1 - X.sum(axis=0), X])
        return np.vstack([L * (2 * L - 1), [4 * L[a] * L[b] for a, b in _EDGES]])

    def stress_at(self, points):
        """nodal-averaged stress tensor, quadratic between the 10 nodes of the element, at points (N x 3): (N, 3, 3)"""
        cell, X = self._locate(points)
        return np.einsum("ijnk,kn->nij", self.nodal_stress()[:, :, self._node10()[cell]], self._shape10(X))

    def displacement_at(self, points):
        cell, X = self._locate(points)
        return np.einsum("nkc,kn->nc", self.u.reshape(-1, 3)[self._node10()[cell]], self._shape10(X))
