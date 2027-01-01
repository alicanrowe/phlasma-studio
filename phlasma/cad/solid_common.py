"""What solid_modal, solid_buckling and solid_contact share: curved quadratic meshes and strict reading of a spec. Simulation only, nothing built.

A straight-sided tet beside a hole leaves material inside the hole, so a thin web next to it comes out far too stiff (2.7 x in frequency on a
0.4 mm web between two R8 holes, found in review 1 Jan 2027). Mid-edge nodes go onto the CAD surface here, and `curvature` scales Netgen's own
curvature rule so a second mesh is finer at curved faces too."""
import os
import tempfile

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


def count_solids(path):
    """solids in a CAD file (1 for an STL, which cannot say)"""
    if os.path.splitext(str(path))[1].lower() not in (".step", ".stp", ".brep", ".iges", ".igs"):
        return 1
    try:
        import OCP.TopoDS  # noqa: F401  before netgen: see solid_fea.mesh_geometry
    except ImportError:
        pass
    from netgen.occ import OCCGeometry
    return len(OCCGeometry(str(path)).shape.solids)


def require_bonded(solids, bonded, where):
    """touching solids in one file are meshed as if glued; the spec has to say that they are"""
    from phlasma.core.jobs import BadJob
    if solids > 1 and not bonded:
        raise BadJob(f"{where}: the file holds {solids} solids, which would be welded together where they touch. Set \"bonded\": true if they really are one part, or use solid_contact")


# ---------------------------------------------------------------- mesh with mid-edge nodes on the CAD surface
_NG_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))  # Netgen TET10 mid-node order, checked on a cylinder 1 Jan 2027


def _mesh_once(src, maxh, grading, curvature, local):
    try:
        import OCP.TopoDS  # noqa: F401  before netgen: see solid_fea.mesh_geometry
    except ImportError:
        pass
    from netgen.occ import OCCGeometry
    def generate(geo, **kw):
        if not len(local):
            return geo.GenerateMesh(maxh=float(maxh), grading=float(grading), **kw)
        from netgen.meshing import MeshingParameters
        mp = MeshingParameters(maxh=float(maxh), grading=float(grading), **kw)
        for q, h in local:
            mp.RestrictH(float(q[0]), float(q[1]), float(q[2]), float(h))
        return geo.GenerateMesh(mp=mp)
    tmp = None
    if hasattr(src, "wrapped") and hasattr(src, "volume"):
        from build123d import export_step
        fd, tmp = tempfile.mkstemp(suffix=".step")
        os.close(fd)
        export_step(src, tmp)
        src = tmp
    try:
        if os.path.splitext(str(src))[1].lower() not in (".step", ".stp", ".brep", ".iges", ".igs"):
            if len(local) and str(src).lower().endswith(".stl"):
                from netgen.stl import STLGeometry
                p, t, f, fid = SF._netgen_mesh_to_arrays(generate(STLGeometry(str(src))))
                if len(t) == 0:
                    raise ValueError("solid_common: the mesher produced no tetrahedra (is the geometry a closed solid?)")
                return {"points": p, "tets": t, "faces": f, "face_ids": fid}
            return SF.mesh_geometry(src, maxh, grading)  # STL: facets are the geometry; anything else raises there
        geo = OCCGeometry(str(src))
        solids = len(geo.shape.solids)
        geo = SF._glued(geo)
        volume = float(sum(q.mass for q in geo.shape.solids))
        ngm = generate(geo, curvaturesafety=float(curvature))
    finally:
        if tmp is not None:
            os.unlink(tmp)
    p, t, f, fid = SF._netgen_mesh_to_arrays(ngm)
    if len(t) == 0:
        raise ValueError("solid_common: the mesher produced no tetrahedra (is the geometry a closed solid?)")
    ngm.SecondOrder()
    P = np.asarray(ngm.Coordinates(), float)
    el = np.asarray(ngm.Elements3D().NumPy()["nodes"], np.int64)[:, :10] - 1
    mid = {}
    for k, (a, b) in enumerate(_NG_EDGES):
        pa, pb, pm = P[el[:, a]], P[el[:, b]], P[el[:, 4 + k]]
        off = np.linalg.norm(pm - 0.5 * (pa + pb), axis=1) > 1e-9 * np.linalg.norm(pb - pa, axis=1)
        for e in np.nonzero(off)[0]:
            i, j = sorted((int(t[e, a]), int(t[e, b])))
            mid[i, j] = pm[e]
    return {"points": p, "tets": t, "faces": f, "face_ids": fid, "mid": mid, "solids": solids, "cad_volume": volume}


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
