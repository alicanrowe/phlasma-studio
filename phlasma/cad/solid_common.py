"""What solid_modal, solid_buckling and solid_contact share: curved quadratic meshes and strict reading of a spec. Simulation only, nothing built.

A straight-sided tet beside a hole leaves material inside the hole, so a thin web next to it comes out far too stiff (2.7 x in frequency on a
0.4 mm web between two R8 holes, found in review 1 Jan 2027). Mid-edge nodes go onto the CAD surface here, and `curvature` scales Netgen's own
curvature rule so a second mesh is finer at curved faces too."""
import math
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


MIRROR_LOAD = 0.01         # MY CHOICE: a load with less than this share of its size along the normal of a cut counts as lying in it


def check_mirror(M, symmetry, where):
    """A face held only along its normal stands for the other half of the part, which then carries the mirror image of every load: what points along the normal is met by an equal push from
    the other side, and the plane swallows it. Half a bar with a side load into its cut passed at 10 x where the bar breaks at 0.8 x (2 Jan 2027). M: a model with its fixes and loads;
    symmetry: what the job says, None = nothing. BadJob where the loads cannot be the half of a symmetric set, or where it takes an answer to know:
      a force (or weight) on a face that runs on across the cut would have to turn round at the cut: only a real guide can take it;
      any load along the normal while another support holds the part that way too: a symmetric pinch, or a one-sided push that the cut hides."""
    if symmetry is False or not M.fixed and not getattr(M, "normal_fixes", ()):
        return
    from phlasma.core.jobs import BadJob
    X = M.basis.doflocs[:, ::3]
    scale = float(np.ptp(X, axis=1).max())
    planes = guide_planes(M.mesh, M.basis, M.fixed) if M.fixed else []
    planes += [{"label": "with normal (" + ", ".join(f"{v:.3g}" for v in n) + ")", "normal": np.asarray(n, float), "point": X[:, k[0]]} for k, n in getattr(M, "normal_fixes", ())]
    held = np.fromiter(M.fixed, dtype=np.int64)
    for q in planes:
        n = np.asarray(q["normal"], float)
        on = np.abs(n @ X - n @ np.asarray(q["point"], float)) < 1e-5 * scale
        if isinstance(M.fixed, dict) and any(M.fixed[int(i)] for i in held[on[held // 3] & (np.abs(n[held % 3]) > 0.5)]):
            continue  # a face that is moved by a given distance is a ram, not a cut
        other = bool((~on[held // 3] & (np.abs(n[held % 3]) > 0.5)).any()) or any(abs(n @ m) > 0.5 and not on[k].all() for k, m in getattr(M, "normal_fixes", ()))
        for j, (fac, fv, pressure) in enumerate(M.pushes):
            F = fv.reshape(-1, 3).sum(axis=0)
            if abs(F @ n) < MIRROR_LOAD * max(float(np.linalg.norm(F)), 1e-3 * float(np.abs(fv).sum()), 1e-300):
                continue
            across = fac is None or bool((on[M.basis.nodal_dofs[0][M.mesh.facets[:, fac]] // 3].sum(axis=0) >= 2).any())
            what = f"{where}: load {j + 1} has {abs(F @ n):.3g} N along the normal of the face {q['label']}, which is held only that way, as at a symmetry cut. "
            if across and not pressure:
                raise BadJob(what + "The load lies on both sides of that cut, and the mirrored half would be pushed the opposite way: the two halves cancel and the plane swallows the load. Model the whole part, or "
                             "(if a real guide or roller holds that face from both sides) say \"symmetry\": false")
            if other and not across and symmetry is None:
                raise BadJob(what + "Another support holds the part that way too, so the job must say what the face is: \"symmetry\": true if the same load pushes the missing half the opposite way (a pinch), "
                             "\"symmetry\": false if a real guide or roller takes it. If the load pushes one way only, model the whole part")


count_solids = SF.count_solids


def require_bonded(solids, bonded, where):
    """touching solids in one file are meshed as if glued; the spec has to say that they are"""
    from phlasma.core.jobs import BadJob
    if solids > 1 and not bonded:
        raise BadJob(f"{where}: the file holds {solids} solids, which would be welded together where they touch. Set \"bonded\": true if they really are one part, or use solid_contact")


# ---------------------------------------------------------------- mesh with mid-edge nodes on the CAD surface
_read = {}  # the last few STL files: surface found in them, or why none was


def stl_surface(path, real_flats=False):
    """the surface that the facets of an STL stand for, as solid_surface.Surface with .put; None (and the reason) when it cannot be used. Slivers, facets lower than SLIVER x the part,
    are taken out first, which moves the surface by less than that: .cleaned = (facets before, facets after, mm)"""
    from . import solid_surface as SS
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_mtime_ns, st.st_size, bool(real_flats))
    if key not in _read:
        while len(_read) >= 4:
            _read.pop(next(iter(_read)))
        try:
            _read[key] = SS.from_file(path, SLIVER, real_flats), ""
        except (ValueError, ImportError, np.linalg.LinAlgError) as e:
            _read[key] = None, str(e)
    return _read[key]


def stl_note(mesh):
    """what was changed in an STL before it was meshed, as a sentence for a row (a mesh from mesh_curved); empty if nothing"""
    S = mesh.get("surface")
    if S is None:
        why = mesh.get("surface_error")
        return f" The flat facets of the STL are judged as they are, no smooth surface was found behind them ({why})." if why else ""
    said, (before, after, limit) = "", S.cleaned
    if limit:
        said += f" The STL was cleaned of slivers: {before} facets became {after}, the skin moved by at most {limit:.2g} mm."
    if S.off_mm > 1e-4 * S.size / 10:
        r = sum(k[0] in ("round", "sphere") for k in S.kinds)
        said += f" {r} round face{'s' * (r != 1)} of the STL {'was' if r == 1 else 'were'} read back from {'its' if r == 1 else 'their'} facets" + (", and free form was rounded through the corners," if any(k[0] == "smooth" for k in S.kinds) else "") \
            + f" by at most {S.off_mm:.2g} mm; if the flats are meant, set stl_flats_are_real: true."
    return said


def _mesh_surface(path, maxh, grading, curvature, local, real_flats):
    """mesh of an STL on the surface its facets stand for, or None and the reason"""
    from . import solid_surface as SS
    S, why = stl_surface(path, real_flats)
    if S is None:
        return None, why
    try:
        V, T, face, mid = SS.remesh(S, maxh, curvature, grading, local)
        with tempfile.TemporaryDirectory() as tmp:
            f = os.path.join(tmp, "surface.npz")
            np.savez(f, V=V, T=T, face=face)
            m = SF.mesh_apart({"surface": f}, maxh, grading)
    except (ValueError, np.linalg.LinAlgError) as e:  # then not for the other sizes either: meshes of two different surfaces cannot be compared
        st = os.stat(path)
        _read[os.path.abspath(path), st.st_mtime_ns, st.st_size, bool(real_flats)] = None, str(e)
        return None, str(e)
    return {**m, "mid": mid, "solids": 1, "cad_volume": S.volume, "surface": S}, ""


def _mesh_once(src, maxh, grading, curvature, local, real_flats=False):
    if isinstance(src, (str, os.PathLike)) and str(src).lower().endswith(".stl") and os.path.isfile(src):
        require_closed(src)
        m, why = _mesh_surface(src, maxh, grading, curvature, local, real_flats)
        return m if m is not None else {**SF.mesh_apart(src, maxh, grading, local=[(*q, h) for q, h in local]), "surface_error": why}
    local = [(*q, h) for q, h in local]
    if isinstance(src, (str, os.PathLike)) and os.path.splitext(str(src))[1].lower() not in SF.CAD_FILES or type(src).__module__.startswith("netgen"):
        return SF.mesh_apart(src, maxh, grading, local=local)  # STL: facets are the geometry; an unknown file type raises there
    if isinstance(src, dict) and "slab" in src:
        raise ValueError("solid_common: a slab is for solid_contact only")
    return SF.mesh_apart(src, maxh, grading, curvature, local, mid=True)


def mesh_curved(src, maxh, grading=0.3, curvature=1.0, local=(), real_flats=False):
    """like solid_fea.mesh_geometry (curvature = Netgen `curvaturesafety`, more = finer on curved faces), plus `mid` = {(i, j): point} for the edges whose
    mid-node lies off the chord (curved CAD faces), `cad_volume`, and `maxh_used`: a mesh whose volume is off the CAD volume by more than
    MAX_VOLUME_ERROR is another part, so it is made again finer, and SolidError is raised if that does not help.
    `local` = [((x, y, z), h)]: element size at most h around that point.
    An STL is meshed on the smooth surface that its facets stand for (solid_surface.py), and then also has `surface`; where none can be found, on its flat facets as before.
    real_flats: the flats of the STL are the part, not the steps of a round."""
    h, tried = float(maxh), []
    for _ in range(6):
        m = _mesh_once(src, h, grading, curvature, local, real_flats)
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


OPEN_STL = 1e-3            # MY CHOICE: a gap in the skin of an STL that is longer than this share of the part is a hole; less than that is the rounding of the file
_closed = {}


def require_closed(path):
    """an STL with a hole in its skin has no inside: the mesher looked for one for 10 minutes and then asked for bigger elements. BadJob says where the holes are and how big"""
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    if key not in _closed:
        import trimesh
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        try:
            T = np.asarray(trimesh.load(str(path), file_type="stl", process=False).triangles, float)
        except Exception:  # noqa: BLE001 - not an STL at all: the mesher says so
            return
        if not len(T):
            return
        P = T.reshape(-1, 3)
        low, size = P.min(axis=0), max(float(np.ptp(P, axis=0).max()), 1e-300)
        V, F = np.unique(np.round((P - low) / (1e-5 * size)), axis=0, return_inverse=True)  # corners within the rounding of the file are one
        F = F.reshape(-1, 3)
        F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
        X = low + V * 1e-5 * size
        E, n = np.unique(np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1), axis=0, return_counts=True)
        E = E[n % 2 == 1]
        holes = []
        if len(E):
            lab = connected_components(coo_matrix((np.ones(len(E)), (E[:, 0], E[:, 1])), shape=(len(V), len(V))), directed=False)[1]
            for c in np.unique(lab[E[:, 0]]):
                e = E[lab[E[:, 0]] == c]
                P = X[np.unique(e)]
                if np.ptp(P, axis=0).max() > OPEN_STL * size:
                    holes.append((float(np.ptp(P, axis=0).max()), P.min(axis=0), P.max(axis=0), len(e)))
        while len(_closed) >= 8:
            _closed.pop(next(iter(_closed)))
        _closed[key] = sorted(holes, key=lambda h: -h[0])
    holes = _closed[key]
    if holes:
        from phlasma.core.jobs import BadJob
        at = lambda p: "(" + ", ".join(f"{v:.4g}" for v in np.round(p, 6) + 0.0) + ")"  # noqa: E731
        raise BadJob(f"the STL {os.path.basename(str(path))} is not closed, so it has no inside: " + "; ".join(f"an open edge of {k} sides runs from {at(a)} to {at(b)} mm" for _, a, b, k in holes[:3])
                     + (f"; and {len(holes) - 3} more" if len(holes) > 3 else "") + ". A face is missing or does not meet its neighbours there. Close the skin in the CAD program and export it again")


def stl_facts(path):
    """{"corners": inside edges of the file that turn by more than CORNER_FACETS, (m, 2, 3); "slivers": facets lower than SLIVER x the part; "thinnest_mm"}"""
    import trimesh
    require_closed(path)
    m = trimesh.load(str(path), file_type="stl", process=False)
    t = m.triangles
    high = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / np.maximum(np.linalg.norm(t - np.roll(t, 1, axis=1), axis=2).max(axis=1), 1e-300)
    limit = SLIVER * float(np.ptp(t.reshape(-1, 3), axis=0).max())
    m.merge_vertices()
    twice = len(m.faces) - len(np.unique(np.sort(m.faces, axis=1), axis=0))  # two closed shells that touch share these facets
    k = (m.face_adjacency_angles > math.radians(CORNER_FACETS)) & ~m.face_adjacency_convex
    # radius of the round that the narrow facets on either side of an inside edge stand for, at points along that edge
    q = (m.face_adjacency_angles > math.radians(1)) & (m.face_adjacency_angles <= math.radians(CORNER_FACETS)) & ~m.face_adjacency_convex
    ends, turn = m.vertices[m.face_adjacency_edges[q]], m.face_adjacency_angles[q]
    length = np.maximum(np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1), 1e-300)
    rad = (2 * m.area_faces[m.face_adjacency[q]] / length[:, None]).min(axis=1) / (2 * np.tan(turn / 2))
    n = np.clip(np.ceil(4 * length / np.maximum(rad, 1e-300)), 1, 40).astype(int)
    own = np.repeat(np.arange(len(n)), n)
    s = (np.arange(len(own)) - np.repeat(np.cumsum(n) - n, n) + 0.5) / n[own]
    return {"arcs": (ends[own, 0] + s[:, None] * (ends[own, 1] - ends[own, 0]), rad[own]), "corners": m.vertices[m.face_adjacency_edges[k]], "slivers": int((high < limit).sum()), "sliver_mm": limit, "thinnest_mm": float(high.min()), "pieces": 2 if twice else 1}


# ---------------------------------------------------------------- a model on a curved mesh, and where its stress is judged
CORNER_FLAT_CAD = 10.0         # degrees. MY CHOICE: two flat CAD faces that turn by more than this at an inside edge are a corner; its strength follows from the angle (corner_power)
CORNER_CAD = 25.0              # degrees. MY CHOICE: a fillet facet that spans 90 degrees still reads tangent to within 6 (120 degrees: 11), so more than this is a corner
CORNER_FACETS = 25.0           # degrees. MY CHOICE: facets of an STL or of a mesh that turn by more than this are a corner: a circle of fewer than 15 facets really has corners
# Known error of the peak stress after it is moved by the change between the two meshes, measured 1 Jan 2027 on parts with a known answer at 8-14 starting sizes each,
# the largest as big as the part (table in docs/benchmarks/solid_buckling.md). The peak is raised by it before it meets its limit; a spec may raise it, never lower it.
STRESS_BAND = 0.40             # STEP/BREP: worst 25.3 % low, true / judged 1.34 (0.4 mm web, 7 mm elements); holes, notches and fillets at worst 11.1 % low, 1.13
STRESS_BAND_FACETS = 0.50      # STL, whose flat facets leave out part of a fillet: worst 28.9 % low, true / judged 1.41 (hole d 8, elements as big as the part)
# The same once the spot itself is SETTLED: two layers of elements through the wall there, hollow surfaces followed in steps of at most MAX_TURN, and the peak changed by at most SETTLED since the mesh before.
STRESS_BAND_BLIND = 3.0        # and where the elements beside a hole or fillet are over BLIND x as long as the wall there is thick: an STL of a 0.4 mm web read 61 % low, true / judged 2.4
BLIND = 4.0
STRESS_BAND_SETTLED = 0.10
STRESS_BAND_FACETS_SETTLED = 0.20
FLAT = 2.0                     # see coarse()
MAX_TURN = 35.0                # degrees of a hollow surface (hole, fillet) that one element may span there
SETTLED = 0.10
CORNER_RAISE, CORNER_RAISE_COARSE = 1.8, 2.4  # measured 2 Jan 2027, turns of 15 to 120 degrees, r 0.4 and 1: mean stress of the corner elements x (size / radius)^corner_power was 0.59 to 1.14 of
#                                the true peak with elements under half the wall thickness, from 0.42 with bigger ones (docs/benchmarks/solid_fea.md)
ZONE, ZONE_FAR = 0.4, 1.0      # x wall thickness. Elastic stress is endless at the rim of a clamp and in a sharp corner. What the section there carries is read at 1 and 2 (and 2 and 4, if that gives less and the stress is level there, else the parabola through 1, 2 and 4; corners and short stubs: 0.4 and 1) thicknesses away
#                                and led back to the edge in a straight line, as the hot-spot stress of a weld toe is (IIW); nothing closer than that (on a fillet or hole: 0.4 of its radius, if less) is read by itself
LEVEL = 0.2                    # MY CHOICE: change of the stress from 2 to 4 wall thicknesses from a clamp, above which 2 and 4 do not replace 1 and 2. Without this rule a beam held at both ends read 53 % of its root stress, a square plate 74 % (2 Jan 2027)
SLIVER = 2e-4                  # MY CHOICE: an STL facet lower than this x the part size is called a sliver in a message


def corner_power(turn):
    """p of the stress ~ distance^-p at a sharp inside corner whose faces turn by `turn` degrees (array): the symmetric solution of Williams (1952), sin(l a) + l sin(a) = 0 with
    a = 180 degrees + turn, p = 1 - l. 90 degrees: 0.4555; a crack (180): 0.5"""
    a = np.radians(180.0 + np.clip(np.asarray(turn, float), 0.0, 180.0))
    lo, hi = np.full(a.shape, 0.5), np.ones(a.shape)
    for _ in range(50):
        m = 0.5 * (lo + hi)
        low = np.sin(m * a) + m * np.sin(a) > 0  # positive below the root, which lies between 0.5 and 1
        lo, hi = np.where(low, m, lo), np.where(low, hi, m)
    return 1.0 - 0.5 * (lo + hi)


def corner_raise(size, wall):
    """how much the mean stress of the elements at a sharp corner x (size / radius)^corner_power is raised to lie above the true peak at that radius; wall: thickness there, None if unknown"""
    return np.where(np.asarray(size) <= 0.5 * np.asarray(0.0 if wall is None else wall), CORNER_RAISE, CORNER_RAISE_COARSE)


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

    def __init__(self, points, tets, faces=None, face_ids=None, mid=None, cad_volume=None, stl_corners=None, stl_arcs=None, surface=None, **_):  # **_: so that a mesh dict can be passed whole
        super().__init__(points, tets, faces, face_ids)
        self._mid = mid or {}
        self.from_cad = cad_volume is not None and self._face_of is not None  # mesh_curved gives it for STEP/BREP only: face_ids are then real CAD faces
        if self.from_cad:  # an STL whose surface was found has faces as a CAD file has
            stl_corners = stl_arcs = None
        self.stl_corners, self.stl_arcs = stl_corners, stl_arcs
        self.free_faces = [] if surface is None else surface.free  # faces of an STL that fit no simple shape: rounded through their corners, so less sure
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
        if force is not None and len(fac):
            self._pulled = [*getattr(self, "_pulled", []), fac]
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
        self.pushes.append((fac, fv, force is None))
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
                M = N[:, i] / np.maximum(A, 1e-300)
                share, d = np.linalg.eigh(np.einsum("ij,kj,j->ik", M, M, A) / A.sum())
                wide = np.ptp(d.T @ P[:, np.unique(T[:, i])], axis=1)
                if (share > 0.1).sum() < 3 and wide[share > 0.1].min() > 2 * wide[share <= 0.1].max():  # the edge faces of a plate go round it, but it bends between them: a grip is deeper than it is wide
                    continue
                out = max(out, float(np.einsum("ij,ij->", x[:, i] - (x[:, i] @ A / A.sum())[:, None], N[:, i])) / 3)
        return out / float(w.sum())

    def sharp_corner_stress(self, u):
        """elements at sharp inside corners away from the supports: (mean stress (3, 3, n), place (3, n), element size (n,), turn of the corner in degrees (n,)); empty without such a corner"""
        e, t = self._at_corner(), self.mesh.t[:4]
        return (*self._means(u, e), self._corner_turn[t[:, e]].max(axis=0) if len(e) else np.zeros(0))

    def _at_corner(self):
        """elements at sharp inside corners away from the supports"""
        if getattr(self, "_cornered", None) is not None:
            return self._cornered
        at = np.zeros(self.mesh.nvertices, dtype=bool)
        at[self._sharp()[1]] = True
        held = np.zeros(self.basis.N, dtype=bool)
        held[self.D] = True
        t, P = self.mesh.t[:4], self.mesh.p
        edges = self._sharp()[1]
        here = np.ones(t.shape[1], dtype=bool)
        for fac in getattr(self, "_pulled", []) if len(edges) else []:  # a force spread evenly over the whole end of a bar or tube stands for a joint that the job does not
            T = self.mesh.facets[:, fac]                                # know: how it bends the walls right at that end is no property of the part (Saint-Venant)
            n = np.cross((P[:, T[1]] - P[:, T[0]]).T, (P[:, T[2]] - P[:, T[0]]).T)
            n /= np.linalg.norm(n, axis=1)[:, None]
            a = n[0] * (1.0 if n[0] @ (P[:, T[0, 0]] - P.mean(axis=1)) > 0 else -1.0)
            z = a @ P
            end = float(z[T].max())
            if np.abs(n @ a).min() < 0.9999 or z.max() > end + 1e-6 * self.scale or np.isin(self.bfacets[(z[self.mesh.facets[:, self.bfacets]] > end - 1e-6 * self.scale).all(axis=0)], fac, invert=True).any():
                continue
            d = P[:, edges[:, 1]] - P[:, edges[:, 0]]
            runs = np.zeros(self.mesh.nvertices, dtype=bool)
            other = runs.copy()
            k = np.abs(a @ d) > 0.99 * np.linalg.norm(d, axis=0)
            runs[edges[k]], other[edges[~k]] = True, True
            q = P[:, np.unique(T)] - np.outer(a, a @ P[:, np.unique(T)])
            reach = 0.5 * np.sort(np.ptp(np.linalg.svd(q - q.mean(axis=1, keepdims=True), full_matrices=False)[0].T @ q, axis=1))[1]
            here &= ~(runs[t].any(axis=0) & ~other[t].any(axis=0) & (z[t].mean(axis=0) > end - reach))
        zone = self._zones() if len(edges) else None
        if zone is not None and (zone["good"] & ~zone["corner"]).any():  # a corner line that runs out of a clamp: as everywhere else, nothing is judged in the squeeze beside the clamp,
            from scipy.spatial import cKDTree                            # the line is judged from twice as far out as a flat face, where that squeeze is gone
            g = np.nonzero(zone["good"] & ~zone["corner"])[0]
            near, i = cKDTree(zone["mid"][g]).query(P[:, t].mean(axis=1).T)
            d = (P[:, edges[:, 1]] - P[:, edges[:, 0]]).T
            d /= np.linalg.norm(d, axis=1)[:, None]
            away = zone["away"][g[cKDTree(zone["mid"][g]).query(P[:, edges].mean(axis=2).T)[1]]]
            runs = np.zeros(self.mesh.nvertices, dtype=bool)
            other = runs.copy()
            k = np.abs(np.einsum("ij,ij->i", d, away)) > 0.95
            runs[edges[k]], other[edges[~k]] = True, True
            here &= ~(runs[t].any(axis=0) & ~other[t].any(axis=0) & (near < 2 * zone["start"][g[i]] * zone["t"][g[i]]))
        self._cornered = np.nonzero(here & at[t].any(axis=0) & ~(held.reshape(-1, 3).sum(axis=1) >= 2)[t].any(axis=0))[0]
        return self._cornered

    def corner_opening(self, S, judge, size=None, turn=None, raised=1.0, radius=None):
        """of the mean stresses S from sharp_corner_stress, as judge reads them: (the part that grows without limit into the corner, the part that does not). Only stress ACROSS the edge line and
        shear along it grow; a pull along the edge, as in the inside corners of a bent box section, passes by it unraised.
        With the element sizes, turns, raise (corner_raise) and the radius there really is, a third array: the whole stress estimated at that radius. What opens the corner grows by corner_power, shear
        along the edge line by the power of the same wedge in longitudinal shear, pi / (pi + turn) - 1 = 1/3 at 90 degrees, and the pull along the edge stays; the sum is judged as one state of stress"""
        e, edges = self._at_corner(), self._sharp()[1]
        grows, rest, est = np.zeros(len(e)), np.zeros(len(e)), np.zeros(len(e))
        if not len(e):
            return (grows, rest) if size is None else (grows, rest, est)
        if size is not None:
            q = np.maximum(size / radius, 1.0)
            up, skew = raised * q ** corner_power(turn), raised * q ** (1 - 180.0 / (180.0 + turn))
        d = (self.mesh.p[:, edges[:, 1]] - self.mesh.p[:, edges[:, 0]]).T
        d /= np.linalg.norm(d, axis=1)[:, None]
        o = np.argsort(edges.T.ravel(), kind="stable")
        who, v = np.tile(np.arange(len(edges)), 2)[o], edges.T.ravel()[o]
        first = np.searchsorted(v, np.arange(self.mesh.nvertices + 1))
        t = self.mesh.t[:4, e]
        for i in range(4):  # every edge line that an element touches
            n = first[t[i] + 1] - first[t[i]]
            for q in range(int(n.max(initial=0))):
                k = np.nonzero(n > q)[0]
                a = d[who[first[t[i, k]] + q]]
                s = S[:, :, k]
                along = np.einsum("ni,ijn,nj->n", a, s, a)
                trace = s[0, 0] + s[1, 1] + s[2, 2] - along
                aa = np.einsum("ni,nj->ijn", a, a)
                flat = s - along * aa
                g = np.maximum(judge(flat), judge(flat + self.nu * trace * aa))  # free to narrow along the edge, or held by the metal beside it
                new = g > grows[k]
                grows[k[new]], rest[k[new]] = g[new], np.abs(along - self.nu * trace)[new]
                if size is not None:
                    shear = np.einsum("ijn,nj->in", s, a) - along * a.T
                    shear = np.einsum("in,nj->ijn", shear, a)
                    shear = shear + np.transpose(shear, (1, 0, 2))
                    full = along * aa + up[k] * (flat - shear) + skew[k] * shear
                    est[k] = np.maximum(est[k], np.maximum(judge(full), judge(full + self.nu * (up[k] - 1) * trace * aa)))
        return (grows, rest) if size is None else (grows, rest, est)

    def _corner_edges(self):
        """vertex pairs of the boundary edges that are sharp INSIDE corners, where elastic stress has no limit, as opposed to a fillet, where it has a
        value that must be counted however few elements there are around it.

        CAD: facets of two different CAD faces whose surface normals, taken at the shared edge from the true points of the CAD faces and not from the flat
        facets, turn by more than CORNER_CAD; a fillet is tangent there, a fillet facet of the same face never counts. Two flat CAD faces count from CORNER_FLAT_CAD, any
        other mesh from CORNER_FACETS, and an STL must itself have such an edge at that place. Anything else is counted in full.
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
        self._into = np.stack(tt)  # from the middle of each side of each boundary facet, along the CAD surface
        ed, own, nn, tt = (np.concatenate(q) for q in (ed, own, nn, tt))
        o = np.lexsort(ed.T)
        ed, own, nn, tt = ed[o], own[o], nn[o], tt[o]
        k = np.nonzero((ed[1:] == ed[:-1]).all(axis=1))[0]
        turn = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", nn[k], nn[k + 1]), -1, 1)))
        inside = (np.einsum("ij,ij->i", nn[k], tt[k + 1]) > 0) & (np.einsum("ij,ij->i", nn[k + 1], tt[k]) > 0)  # both: a flat facet beside a small hole can fold in its own plane
        f, g = own[k], own[k + 1]
        if self.from_cad:
            sharp = (self._face_of[f] != self._face_of[g]) & (turn > np.where(bent[f] | bent[g], CORNER_CAD, CORNER_FLAT_CAD))
        elif self.stl_corners is None:
            sharp = np.zeros(len(k), dtype=bool) if not self.exact_facets else turn > CORNER_FACETS
        else:
            a, b = P[ed[k, 0]], P[ed[k, 1]]
            sharp = turn > CORNER_FACETS - 10  # the facets beside it may cut the corner a little; the file decides
            sharp[sharp] = _on_segments(np.stack([a, 0.5 * (a + b), b])[:, sharp], self.stl_corners, 1e-3 * self.scale)
        hollow = np.zeros(nv, dtype=bool)
        flat = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
        flat *= (np.sign(np.einsum("ij,ij->i", flat, out)) / np.maximum(np.linalg.norm(flat, axis=1), 1e-300))[:, None]
        hollow[T[(np.einsum("fki,fi->fk", off, flat) < -1e-6 * self.scale).any(axis=1)]] = True  # the CAD face lies inside the chord: a hollow
        hollow[ed[k[inside & ~sharp & (turn > 2)]]] = True
        self._corner_turn = np.zeros(nv)
        for q in (0, 1):
            np.maximum.at(self._corner_turn, ed[k[sharp & inside], q], turn[sharp & inside])
        # how far one element edge goes round a hollow surface, in degrees: from the height of its arc on a CAD face, from the turn of the facets elsewhere
        h = np.maximum(-np.einsum("fki,fi->fk", off, flat), 0.0)
        L = np.stack([np.linalg.norm(P[T[:, b]] - P[T[:, a]], axis=1) for a, b, _ in sides], axis=1)
        arc = [(np.sort(T[:, [a, b]], axis=1), np.degrees(4 * np.arctan(2 * h[:, q] / L[:, q]))) for q, (a, b, _) in enumerate(sides)] + [(ed[k], np.where(inside & ~sharp, turn, 0.0))]
        self._arcs = np.concatenate([q[0] for q in arc]), np.concatenate([q[1] for q in arc])
        # radius of the hollow surface at its vertices, inf elsewhere. Between facets: width of the narrower one over their turn
        wide = np.where(inside & ~sharp & (turn > 2), 1.5 * np.minimum(*(np.abs(np.einsum("ij,ij->i", P[T[q]].mean(axis=1) - P[ed[k, 0]], tt[j])) for q, j in ((f, k), (g, k + 1)))) / np.radians(np.maximum(turn, 2)), np.inf)
        wide[bent[f] | bent[g]] = np.inf
        if self.stl_arcs is not None and len(self.stl_arcs[1]):  # the mesh cuts facets up, the file knows how wide they are
            from scipy.spatial import cKDTree
            j = np.nonzero(np.isfinite(wide))[0]
            wide[j] = self.stl_arcs[1][cKDTree(self.stl_arcs[0]).query(0.5 * (P[ed[k[j], 0]] + P[ed[k[j], 1]]))[1]]
        self._hollow_r = np.full(nv, np.inf)
        for (pair, deg), rad in zip(arc, [np.where(q[1] > 0.1, L[:, n] / np.radians(np.maximum(q[1], 0.1)), np.inf) for n, q in enumerate(arc[:3])] + [wide]):
            for q in (0, 1):
                np.minimum.at(self._hollow_r, pair[:, q], rad)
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
        return self._stress_points(u, sig)[:2]

    def _stress_points(self, u, sig=None):
        """stress_points, and for each place its element, or -1 - node; and which P2 nodes are among them"""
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
        nq = w.shape[1]
        who = np.concatenate([np.repeat(np.nonzero(~touch)[0], nq), -1 - np.nonzero(W > 0)[0], np.nonzero(touch)[0]])
        S = np.concatenate([sig[:, :, ~touch].reshape(3, 3, -1), avg, np.einsum("ijeq,eq->ije", sig[:, :, touch], w[touch]) / vol[touch]], axis=2)
        x = np.asarray(self.basis.global_coordinates())
        return S, np.concatenate([x[:, ~touch].reshape(3, -1), self.basis.doflocs[:, ::3][:, W > 0], np.einsum("ieq,eq->ie", x[:, touch], w[touch]) / vol[touch]], axis=1), who, W > 0

    def coarse(self):
        """(elements too coarse for a settled peak, size each should have): one goes right through the wall and is longer than FLAT x its thickness, or one spans more than MAX_TURN of a hole or fillet"""
        if getattr(self, "_coarse", None) is None:
            self._sharp()
            m = self.mesh
            nv, P, T = m.nvertices, m.p.T, m.facets[:, self.bfacets].T
            n = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
            n *= (np.sign(np.einsum("ij,ij->i", n, P[T].mean(axis=1) - P[m.t[:4, m.f2t[0, self.bfacets]].T].mean(axis=1))) / np.maximum(np.linalg.norm(n, axis=1), 1e-300))[:, None]
            E = np.sort(m.edges, axis=0)
            on = np.zeros(nv, dtype=bool)
            on[T] = True
            k = np.nonzero(on[E].all(axis=0))[0]
            d = P[E[1, k]] - P[E[0, k]]
            d /= np.linalg.norm(d, axis=1)[:, None]
            o = np.argsort(T.ravel(), kind="stable")
            first = np.concatenate([[0], np.cumsum(np.bincount(T.ravel(), minlength=nv))])
            through = np.ones(len(k), dtype=bool)
            for end, sign in ((0, -1.0), (1, 1.0)):  # the edge starts straight into the wall and comes out straight through the other side
                v = E[end, k]
                cnt = first[v + 1] - first[v]
                own = np.repeat(np.arange(len(k)), cnt)
                f = o[np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt) + np.repeat(first[v], cnt)] // 3
                best = np.full(len(k), -1.0)
                np.maximum.at(best, own, sign * np.einsum("ij,ij->i", n[f], d[own]))
                through &= best > 0.8
            thin = np.zeros(E.shape[1], dtype=bool)
            thin[k[through]] = True
            key = E[0].astype(np.int64) * nv + E[1]
            order = np.argsort(key)
            arc = np.zeros(E.shape[1])
            np.maximum.at(arc, order[np.searchsorted(key[order], self._arcs[0][:, 0].astype(np.int64) * nv + self._arcs[0][:, 1])], self._arcs[1])
            long = np.linalg.norm(P[E[1]] - P[E[0]], axis=1)
            L = np.where(thin, long, np.inf)[m.t2e].min(axis=0)
            # one layer of quadratic elements carries the bending of a flat wall exactly, if they are not much longer than the wall is thick
            L = np.where(long[m.t2e].max(axis=0) > FLAT * L, L, np.inf)
            bend = arc[m.t2e].max(axis=0)
            size = np.cbrt(6 * 2 ** 0.5 * self.basis.dx.sum(axis=1))
            if not self._mid:  # the facets of an STL can be far narrower than the elements behind them
                R = np.where(self._sharp()[2], self._hollow_r, np.inf)[m.t[:4]].min(axis=0)
                bend = np.maximum(bend, np.degrees(size / R))
            self.blind = np.isfinite(L) & self._sharp()[2][m.t[:4]].any(axis=0) & (long[m.t2e].max(axis=0) > BLIND * L)
            self._coarse = np.isfinite(L) | (bend > MAX_TURN), np.minimum(np.where(np.isfinite(L), np.minimum(0.8 * L, 0.7 * size), size), size * np.minimum(0.8 * MAX_TURN / np.maximum(bend, 1e-9), 1.0))
        return self._coarse

    def _through(self, f):
        """thickness of the wall under boundary facets f (indices into bfacets): straight in from the middle to the first facet on the far side; inf without one"""
        m = self.mesh
        P, T = m.p.T, m.facets[:, self.bfacets].T
        A, e1, e2 = P[T[:, 0]], P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]
        n = np.cross(e1, e2)
        c = P[T].mean(axis=1)
        n *= (np.sign(np.einsum("ij,ij->i", n, c - P[m.t[:4, m.f2t[0, self.bfacets]].T].mean(axis=1))) / np.maximum(np.linalg.norm(n, axis=1), 1e-300))[:, None]
        R = np.linalg.norm(P[T] - c[:, None], axis=2).max(axis=1)
        out = np.full(len(f), np.inf)
        for s in range(0, len(f), 100):
            g = f[s:s + 100]
            d = -n[g]
            along = d @ c.T - np.einsum("ij,ij->i", d, c[g])[:, None]
            gap = (c ** 2).sum(axis=1) + (c[g] ** 2).sum(axis=1)[:, None] - 2 * c[g] @ c.T - along ** 2
            i, j = np.nonzero((gap <= (1.01 * R) ** 2 + 1e-9 * self.scale ** 2) & (along > -R) & (d @ n.T > 0.3))
            h = np.cross(d[i], e2[j])
            det = np.einsum("ij,ij->i", e1[j], h)
            q = c[g][i] - A[j]
            w = np.cross(q, e1[j])
            u, v, t = np.einsum("ij,ij->i", q, h) / det, np.einsum("ij,ij->i", d[i], w) / det, np.einsum("ij,ij->i", e2[j], w) / det
            ok = (u > -1e-6) & (v > -1e-6) & (u + v < 1 + 1e-6) & (t > 1e-6 * self.scale)
            np.minimum.at(out, s + i[ok], t[ok])
        return out

    def _zones(self):
        """the edges where elastic stress is endless, away from which the stress of the section can be read. {"at": points along them, "of": edge of each point, "t": wall thickness per edge,
        "good": edges with a reading, "read": [(edge, element, weights of its 10 nodes)] x 2 for the near and the far point, "lead": how far the near one is led on}; None without any"""
        if getattr(self, "_zone", 0) != 0:
            return self._zone
        from scipy.spatial.distance import cdist
        self._zone = None
        sharp, corners, _ = self._sharp()
        m = self.mesh
        nv, P, T = m.nvertices, m.p.T, m.facets[:, self.bfacets].T
        held = np.zeros(self.basis.N, dtype=bool)
        held[self.D] = True
        hv = held[:3 * nv].reshape(-1, 3)
        two = hv.sum(axis=1) > 1
        ck = np.sort(corners[:, 0].astype(np.int64) * nv + corners[:, 1]) if len(corners) else np.zeros(0, np.int64)
        full = (hv[T].sum(axis=2) > 1).all(axis=1)  # facets inside a support
        ed, own, away = [], [], []
        for side, (a, b) in enumerate(((0, 1), (1, 2), (2, 0))):
            e = np.sort(T[:, [a, b]], axis=1)
            key = e[:, 0].astype(np.int64) * nv + e[:, 1]
            k = np.nonzero(~full & (two[e].all(axis=1) | np.isin(key, ck)))[0]
            ed.append(e[k])
            own.append(k)
            away.append(self._into[side, k])
        ed, own, away = np.concatenate(ed), np.concatenate(own), np.concatenate(away)
        if not len(ed):
            return None
        f, back = np.unique(own, return_inverse=True)
        t = self._through(f)[back]
        ok = np.isfinite(t)
        ed, own, away, t = ed[ok], own[ok], away[ok], t[ok]
        if not len(ed) or len(ed) > 6000:
            return None
        mid, c = P[ed].mean(axis=1), P[T].mean(axis=1)
        near = np.setdiff1d(np.nonzero((cdist(c, mid) < t).any(axis=1))[0], f)
        near = near[::max(1, len(near) // 1500)]
        for c, h in ((mid, t), (c[near], self._through(near))):  # the thinnest wall within its own thickness: where a shelf leaves a clamped back plate the shelf counts
            if len(h):
                t = np.minimum(t, np.maximum(cdist(mid, c), h[None]).min(axis=1))
        d = P[ed[:, 1]] - P[ed[:, 0]]
        d /= np.linalg.norm(d, axis=1)[:, None]
        away = away - np.einsum("ij,ij->i", away, d)[:, None] * d
        away /= np.linalg.norm(away, axis=1)[:, None]
        out = np.cross(d, away)
        out *= np.sign(np.einsum("ij,ij->i", out, P[T[own]].mean(axis=1) - P[m.t[:4, m.f2t[0, self.bfacets[own]]].T].mean(axis=1)))[:, None]
        top = self.basis.doflocs[:, ::3].T[nv + self._edge_index(ed)]  # the middle of the edge, on the CAD surface
        good, lead, start = np.zeros(len(ed), dtype=bool), np.zeros(len(ed)), np.zeros(len(ed))
        cell, W, more = np.zeros((4, len(ed)), dtype=np.int64), np.zeros((4, len(ed), 10)), np.zeros(len(ed), dtype=bool)
        cornered = np.isin(ed[:, 0].astype(np.int64) * nv + ed[:, 1], ck)

        def walk(k, q):
            """where the points q wall thicknesses away from edges k lie: as _find"""
            x = top[k] + q * t[k, None] * away[k]
            g = self._find(x)
            for deep in (0.01, 0.02, 0.04, 0.07):  # a flat facet points a little off a curved surface
                i = np.nonzero(~g[2])[0]
                if len(i):
                    g[0][i], g[1][:, i], g[2][i] = self._find(x[i] - deep * t[k][i, None] * out[k][i])
            return g
        for near, far in ((1.0, 2.0), (ZONE, ZONE_FAR), (ZONE, 0.7)):  # a clamp: what the section carries, without the squeeze of the clamp itself; a short stub and a corner: closer
            k = np.nonzero(~good & ~(cornered & (near > ZONE)))[0]
            if not len(k):
                break
            got = [walk(k, q) for q in (near, far)]
            in_ = got[0][2] & got[1][2]
            j = k[in_]
            good[j], lead[j], start[j] = True, near / (far - near), near
            for q in (0, 1):
                cell[q, j], W[q, j] = got[q][0][in_], self._shape10(got[q][1][:, in_]).T
            if near == 1.0 and len(j):  # the same from 2 and 4 thicknesses: a clamped tube or sheet has a ripple beside the clamp, whose slope means nothing at the root
                g = walk(j, 4.0)
                more[j[g[2]]] = True
                cell[2], W[2] = cell[1], W[1]
                cell[3, j[g[2]]], W[3, j[g[2]]] = g[0][g[2]], self._shape10(g[1][:, g[2]]).T
        # every edge on both sides must be read, or a side is not seen: the corner of an L has two legs
        key = ed[:, 0].astype(np.int64) * nv + ed[:, 1]
        _, e = np.unique(key, return_inverse=True)
        bad = np.zeros(e.max() + 1, dtype=bool)
        bad[e[~good]] = True
        good &= ~bad[e]
        s = (np.arange(5) + 0.5) / 5
        self._zone = {"at": (P[ed[:, 0], None] + s[None, :, None] * (P[ed[:, 1]] - P[ed[:, 0]])[:, None]).reshape(-1, 3), "of": np.repeat(np.arange(len(ed)), 5), "t": t, "good": good,
                      "cell": cell, "W": W, "lead": lead, "start": start, "more": more, "mid": mid, "away": away, "corner": np.isin(key, ck)}
        return self._zone

    def _edge_index(self, ed):
        E, nv = np.sort(self.mesh.edges, axis=0), self.mesh.nvertices
        key = E[0].astype(np.int64) * nv + E[1]
        o = np.argsort(key)
        return o[np.searchsorted(key[o], ed[:, 0].astype(np.int64) * nv + ed[:, 1])]

    def _find(self, x):
        """(element, local coordinates (3, n), found) for many points at once; a point up to 2 % of an element outside is taken into it"""
        from scipy.spatial import cKDTree
        k = min(16, self.mesh.nelements)
        near = cKDTree(self.mesh.p[:, self.mesh.t[:4]].mean(axis=1).T).query(x, k=k)[1].reshape(len(x), k)
        mp, cells = self.basis.mapping, near.ravel()
        X = np.repeat(x, k, axis=0).T[:, :, None]
        Y = np.full(X.shape, 0.25)
        for _ in range(8):
            Y = np.clip(Y + np.einsum("ijkl,jkl->ikl", mp.invDF(Y, cells), X - mp.F(Y, cells)), -2, 3)
        off = np.linalg.norm(mp.F(Y, cells) - X, axis=0)[:, 0].reshape(len(x), k)
        Y = Y[:, :, 0].reshape(3, len(x), k)
        inside = np.where(off < 1e-6 * self.scale, np.minimum(Y.min(axis=0), 1 - Y.sum(axis=0)), -9.0)
        b, i = inside.argmax(axis=1), np.arange(len(x))
        return near[i, b], Y[:, i, b], inside[i, b] > -0.02

    def judged_points(self, u):
        """what a verdict is based on: {"S": stress (3, 3, n), "x": places (3, n), "ok": settled there as far as the element sizes go, "e": an element at each,
        "R": radius of the hole or fillet it lies on, inf elsewhere}. As stress_points, but near the rim of a support and a sharp inside corner the stress is led back to the
        edge from 0.4 and 1.0 wall thicknesses away wherever that can be read, instead of counting elements that read more the smaller they are."""
        sig = self._stress_q(u)
        S, x, e, node = self._stress_points(u, sig)
        coarse = self.coarse()[0]
        means = np.zeros(len(e), dtype=bool)
        means[len(e) - int(self._sharp()[0][self.mesh.t].any(axis=0).sum()):] = True  # elements at an endless stress that count with their mean: never settled
        bad = np.zeros(len(node), dtype=bool)
        n10 = self._node10()
        bad[n10[coarse]] = True
        ok = np.where(e >= 0, ~coarse[np.maximum(e, 0)], ~bad[np.maximum(-e - 1, 0)]) & ~means
        some = np.zeros(len(node), dtype=np.int64)
        some[n10] = np.arange(len(n10))[:, None]
        some[n10[coarse]] = np.nonzero(coarse)[0][:, None]
        hollow = self._sharp()[2]
        ends, R = self.mesh.edges, np.where(hollow, self._hollow_r, np.inf)  # radius of the hole or fillet a place lies on
        nodeR = np.concatenate([R, np.where(hollow[ends].all(axis=0), R[ends].min(axis=0), np.inf)])
        t4 = self.mesh.t[:4, np.maximum(e, 0)]
        onR = np.where(e < 0, nodeR[np.maximum(-e - 1, 0)], np.where(hollow[t4].sum(axis=0) >= 2, R[t4].min(axis=0), np.inf))
        e = np.where(e >= 0, e, some[np.maximum(-e - 1, 0)])
        z = self._zones()
        if z is not None and z["good"].any():
            from scipy.spatial import cKDTree
            d, i = cKDTree(z["at"]).query(x.T)
            of = z["of"][i]
            keep = ~(z["good"][of] & (d < np.minimum(ZONE * onR, z["start"][of] * z["t"][of])))
            g = np.nonzero(z["good"])[0]
            N = self._node_mean(u)
            a, b, c, d = (np.einsum("ijnk,nk->ijn", N[:, :, n10[z["cell"][q, g]]], z["W"][q, g]) for q in range(4))
            led, far = a + (a - b) * z["lead"][g], 2 * c - d
            level = (self.von_mises(c - d) <= LEVEL * self.von_mises(c)) & (self.von_mises(a - b) <= self.von_mises(b) / 2)  # the second: 2 and 4 thicknesses can lie on both sides of the middle of a short beam. a ripple is over at 2 thicknesses and what the section carries is level there; the moment of a plate or a beam held at both ends is not
            bow = 8 / 3 * a - 2 * b + d / 3  # the parabola through 1, 2 and 4 thicknesses, at the edge
            led = np.where(z["more"][g] & ~level & (self.von_mises(bow) > self.von_mises(led)), bow, led)
            less = z["more"][g] & level & (self.von_mises(far) < self.von_mises(led))
            led = np.where(less, far, led)
            led = np.where(less & (self.von_mises(a) > self.von_mises(led)), a, led)
            S = np.concatenate([S[:, :, keep], led], axis=2)
            x = np.concatenate([x[:, keep], z["mid"][g].T], axis=1)
            ok = np.concatenate([ok[keep], ~coarse[z["cell"][:2, g]].any(axis=0)])
            e = np.concatenate([e[keep], np.where(coarse[z["cell"][0, g]], *z["cell"][:2, g])])
            onR = np.concatenate([onR[keep], np.full(len(g), np.inf)])
        return {"S": S, "x": x, "ok": ok, "e": e, "blind": self.blind[e], "free": self._at_free()[e], "R": onR}

    def _at_free(self):
        """elements with a corner on a free-form face of an STL"""
        at = np.zeros(self.mesh.nvertices, dtype=bool)
        if len(self.free_faces):
            at[self.mesh.facets[:, self.bfacets[np.isin(self._face_of, self.free_faces)]]] = True
        return at[self.mesh.t[:4]].any(axis=0)

    def unread_rim(self):
        """is the rim of some support not read from a distance, so that its elements count with their mean and have to be small?"""
        z = self._zones()
        return z is None or not z["good"][~z["corner"]].all()

    def corner_read(self):
        """wall thickness at the nearest sharp inside corner, as a function of places (3, n); None when it is not known"""
        from scipy.spatial import cKDTree
        z = self._zones()
        if z is None or not z["corner"].any():
            return None
        c = np.nonzero(z["corner"])[0]
        return lambda x: z["t"][c][cKDTree(z["mid"][c]).query(x.T)[1]]

    def _node_mean(self, u):
        """stress at all P2 nodes, averaged between elements, for any displacement"""
        keep = getattr(self, "u", None)
        self.u = u
        s, node = self.corner_stress(), self._node10().ravel()
        self.u = keep
        n = np.bincount(node)
        return np.stack([np.bincount(node, s[i, j].ravel()) / n for i in range(3) for j in range(3)]).reshape(3, 3, -1)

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


# ---------------------------------------------------------------- the peak stress of a verdict, and when it has settled
def read_peak(M, states, judge):
    """the stress to judge on one mesh, for displacement fields `states` (the largest of them counts at each place); judge: stress tensors (3, 3, n) -> (n,)"""
    J = None
    for u in states:
        q = M.judged_points(u)
        v = judge(q["S"])
        J = {**q, "v": v} if J is None else {**J, "v": np.maximum(J["v"], v)}
    k = int(J["v"].argmax())
    return {"v": J["v"], "x": J["x"], "ok": J["ok"], "blind": J["blind"], "free": J["free"], "e": J["e"], "S": J["S"], "peak": float(J["v"][k]), "at": J["x"][:, k].tolist()}


def _large_band(now, band):
    """band of every place while it is not settled"""
    band = np.where(now["free"], max(band, STRESS_BAND_FACETS), band)
    return np.where(now["blind"], np.maximum(band, STRESS_BAND_BLIND), band)


def judge_peak(now, before, settled_band, band):
    """{"moved": peak + change since the mesh before, "judged": that raised by the error band, "band": the band that came to, "settled"}. The small band is for places whose elements are fine
    enough (CurvedModel.coarse) once the peak has settled; every other place keeps the large one, so a coarse spot near the peak still governs."""
    shift = 0.0 if before is None else abs(now["peak"] - before["peak"])
    still = before is not None and shift <= SETTLED * now["peak"]
    v, ok = now["v"] + shift, now["ok"] & still
    small = np.where(now["free"], max(settled_band, STRESS_BAND_FACETS_SETTLED), settled_band)
    judged = float((v * (1 + np.where(ok, small, _large_band(now, band)))).max())
    return {"moved": now["peak"] + shift, "judged": judged, "band": judged / max(now["peak"] + shift, 1e-300) - 1, "settled": bool(still and judged <= (now["peak"] + shift) * (1 + float(small[int(v.argmax())])) * (1 + 1e-9))}


def finer_at(M, now, shift, limit, low, band):
    """[((x, y, z), size)] for a mesh that settles every place whose stress is over `limit` only because of the large error band, and how many elements that will make. Without such a place the
    change between the meshes stands in the way: then smaller elements at the peak"""
    e = np.unique(now["e"][~now["ok"] & ((now["v"] + shift) * (1 + _large_band(now, band)) > limit)])
    coarse, want = M.coarse()
    e = e[coarse[e]]
    size = np.cbrt(6 * 2 ** 0.5 * M.basis.dx[e].sum(axis=1))
    h = want[e]
    if not len(e):
        e = np.unique(now["e"][(now["v"] + shift) * (1 + (low if shift <= SETTLED * now["peak"] else band)) > limit])
        size = np.cbrt(6 * 2 ** 0.5 * M.basis.dx[e].sum(axis=1))
        h = 0.65 * size
    P = M.mesh.p[:, M.mesh.t[:4, e]]
    at = np.concatenate([P.mean(axis=1)[:, None], P], axis=1)  # middle and corners
    return [(at[:, q, k], h[k]) for k in range(len(e)) for q in range(5)], M.mesh.nelements + 1.5 * float((np.maximum(size / h, 1.0) ** 3 - 1).sum())
