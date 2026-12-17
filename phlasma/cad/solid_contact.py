"""Frictionless contact between two or more linear-elastic solid parts (SolidWorks "no penetration", NX surface-to-surface):
simulation only, nothing built.

Method (chosen 17 Dec 2026 after reading the sources in docs/benchmarks/solid_contact.md):
  * each part is meshed on its own (Netgen, 10-node P2 tetrahedra, scikit-fem), as in solid_fea; meshes need not match;
  * segment-to-segment MORTAR coupling: every slave triangle is clipped against the master triangles projected onto its plane
    (Puso & Laursen style), and the gap is integrated exactly over the clipped polygons; the multiplier (contact pressure) is
    piecewise LINEAR on the slave vertices while the displacement is quadratic (P2-P1: the multiplier basis has a positive local
    mean, the condition Wohlmuth, Popp, Gee & Wall 2012 give for quadratic contact elements); the patch test is passed exactly;
  * the inequality constraints (weighted gap >= 0, pressure >= 0, complementarity) are solved EXACTLY, no penalty stiffness:
    primal-dual active set = semi-smooth Newton (Hueber & Wohlmuth 2005) on the condensed contact problem, with a bounded
    least-squares (BVLS) fallback if the active set cycles;
  * small sliding, small strain, linear elastic: contact geometry is built once in the undeformed configuration.
Parts held only by contact get weak springs for the first active-set search; the springs are then removed and the active set is
re-solved exactly (the COMSOL "weak spring, then remove it" pattern), so they leave no force in the answer.

Units mm, N, MPa. Pressure is the multiplier value at each slave vertex (MPa). Gaps are linearised (n . (x_m + u_m - x_s - u_s)
along the slave facet normal); "penetration" is the largest negative pointwise gap at the integration and clip points.

Job (verb `solid_contact`):
  parts: [{name, geometry: path (.step/.stl) | {"box": [[x0,y0,z0],[x1,y1,z1]]} | {"cylinder": {"base", "axis", "radius", "height"}}
           | {"sphere": {"center", "radius"}} | {"slab": {"rect": [[x0,y0],[x1,y1]]} or {"circle": [cx,cy,r], "clip": [[x0,y0],[x1,y1]]},
           "thickness": t} (a one-layer extrusion in z, for plane-strain 2.5D models with z fixed on both faces),
           maxh_mm, refine: [{"point": [x,y,z], "h": h} | {"line": [[..],[..]], "h": h}], material | E_mpa + nu [+ yield_mpa],
           fixes: [...], loads: [...]}]  (fixes/loads/selectors exactly as solid_fea)
  contacts: [{"slave": {"part", "select"}, "master": {"part", "select"}}] or "auto" (facing boundary faces of different parts
            within search_mm; the finer side is the slave)
  search_mm: candidate distance (default 5 % of the model size), penetration_tol_mm: pass bar for the penetration check."""
import json
import math
import os

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

from . import solid_fea as SF

LABEL = SF.LABEL
SPRING_REL = 1e-8   # MY CHOICE: weak-spring stiffness for parts with free rigid-body modes, relative to mean diag(K); removed after
#                     the first active-set search
MIN_COVER = 0.01    # MY CHOICE: a slave vertex is a constraint only if >= 1 % of its multiplier support overlaps the master
# Dunavant degree-4, 6-point triangle rule (exact for the cubic psi * N products of the P2-P1 mortar integrals)
_QA, _QB = 0.445948490915965, 0.091576213509771
_QL = np.array([[_QA, _QA, 1 - 2 * _QA], [_QA, 1 - 2 * _QA, _QA], [1 - 2 * _QA, _QA, _QA],
                [_QB, _QB, 1 - 2 * _QB], [_QB, 1 - 2 * _QB, _QB], [1 - 2 * _QB, _QB, _QB]])
_QW = np.array([0.223381589678011] * 3 + [0.109951743655322] * 3)


def _p2(L):
    """P2 triangle shape functions at barycentric L (..., 3), node order [a, b, c, ab, bc, ca]."""
    L1, L2, L3 = L[..., 0], L[..., 1], L[..., 2]
    return np.stack([L1 * (2 * L1 - 1), L2 * (2 * L2 - 1), L3 * (2 * L3 - 1), 4 * L1 * L2, 4 * L2 * L3, 4 * L3 * L1], -1)


# ---------------------------------------------------------------- geometry and meshing
def _occ_shape(spec):
    from netgen.occ import Box, Cylinder, Sphere, Pnt, Vec, Axes
    if "box" in spec:
        lo, hi = spec["box"]
        return Box(Pnt(*map(float, lo)), Pnt(*map(float, hi)))
    if "cylinder" in spec:
        c = spec["cylinder"]
        return Cylinder(Axes(Pnt(*map(float, c["base"])), Vec(*map(float, c.get("axis", (0, 0, 1))))), float(c["radius"]), float(c["height"]))
    if "sphere" in spec:
        c = spec["sphere"]
        return Sphere(Pnt(*map(float, c["center"])), float(c["radius"]))
    raise ValueError(f"solid_contact: unknown primitive {spec!r}")


def _mp(maxh, grading, refine):
    import netgen.meshing as nm
    mp = nm.MeshingParameters(maxh=float(maxh), grading=float(grading))
    for r in refine or ():
        if "point" in r:
            x, y, z = map(float, r["point"])
            mp.RestrictH(x=x, y=y, z=z, h=float(r["h"]))
        elif "line" in r:
            a, b = r["line"]
            n = max(2, int(math.ceil(np.linalg.norm(np.subtract(b, a)) / float(r["h"]))) + 1)
            for s in np.linspace(0.0, 1.0, n):  # RestrictH at points along the line (RestrictHLine is not exposed for OCC meshes)
                x, y, z = (np.asarray(a, float) * (1 - s) + np.asarray(b, float) * s).tolist()
                mp.RestrictH(x=x, y=y, z=z, h=float(r["h"]))
        else:
            raise ValueError(f"solid_contact: refine entry needs point or line: {r!r}")
    return mp


def extrude(p2, tri, thickness):
    """one-layer extrusion of a 2D triangle mesh (points (n,2), triangles (m,3)) to tets in z in [0, thickness]: each prism -> 3 tets
    split by global vertex order, so neighbouring prisms share their quad-face diagonals (a conforming mesh)."""
    n = len(p2)
    P = np.vstack([np.c_[p2, np.zeros(n)], np.c_[p2, np.full(n, float(thickness))]])
    T = np.sort(np.asarray(tri, np.int64), axis=1)
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    tets = np.vstack([np.c_[a, b, c, c + n], np.c_[a, b, b + n, c + n], np.c_[a, a + n, b + n, c + n]])
    v = P[tets]
    det = np.einsum("ij,ij->i", np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), v[:, 3] - v[:, 0])
    tets[det < 0] = tets[det < 0][:, [0, 2, 1, 3]]
    return {"points": P, "tets": tets}


def slab_mesh(spec, maxh, grading=0.3, refine=None):
    """2D Netgen mesh of a rectangle or a clipped disk, extruded one layer in z (for plane-strain 2.5D models)."""
    from netgen.occ import WorkPlane, OCCGeometry
    if "rect" in spec:
        (x0, y0), (x1, y1) = spec["rect"]
        face = WorkPlane().MoveTo(float(x0), float(y0)).Rectangle(float(x1 - x0), float(y1 - y0)).Face()
    elif "circle" in spec:
        cx, cy, r = map(float, spec["circle"])
        face = WorkPlane().Circle(cx, cy, r).Face()
        if spec.get("clip"):
            (x0, y0), (x1, y1) = spec["clip"]
            face = face * WorkPlane().MoveTo(float(x0), float(y0)).Rectangle(float(x1 - x0), float(y1 - y0)).Face()
    else:
        raise ValueError(f"solid_contact: slab needs rect or circle: {spec!r}")
    ngm = OCCGeometry(face, dim=2).GenerateMesh(mp=_mp(maxh, grading, refine))
    p = np.asarray(ngm.Coordinates(), float)[:, :2]
    tri = np.asarray(ngm.Elements2D().NumPy()["nodes"], np.int64)[:, :3] - 1
    return extrude(p, tri, float(spec["thickness"]))


def mesh_part(geometry, maxh, grading=0.3, refine=None, base_dir=None):
    """tet mesh dict for a part: a file path, a primitive dict or a slab dict."""
    try:
        import OCP.TopoDS  # noqa: F401  OCP before Netgen's OpenCASCADE (see solid_fea.mesh_geometry)
    except ImportError:
        pass
    if isinstance(geometry, dict) and "slab" in geometry:
        return slab_mesh(geometry["slab"], maxh, grading, refine)
    if isinstance(geometry, (str, os.PathLike)):
        path = str(geometry)
        if base_dir and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        if not refine:
            return SF.mesh_geometry(path, maxh, grading=grading)
        from netgen.occ import OCCGeometry
        if path.lower().endswith(".stl"):
            from netgen.stl import STLGeometry
            geo = STLGeometry(path)
        else:
            geo = SF._glued(OCCGeometry(path))
    elif isinstance(geometry, dict):
        from netgen.occ import OCCGeometry
        geo = OCCGeometry(_occ_shape(geometry))
    else:
        return SF.mesh_geometry(geometry, maxh, grading=grading)
    p, t, f, fid = SF._netgen_mesh_to_arrays(geo.GenerateMesh(mp=_mp(maxh, grading, refine)))
    return {"points": p, "tets": t, "faces": f, "face_ids": fid}


# ---------------------------------------------------------------- parts
class Part:
    def __init__(self, name, mesh, E, nu, sy=None, fixes=(), loads=()):
        self.name, self.E, self.nu, self.sy = name, float(E), float(nu), sy
        self.M = SF.Model(mesh["points"], mesh["tets"], mesh.get("faces"), mesh.get("face_ids"))
        for fx in fixes:
            fx = dict(fx)
            self.M.fix(fx.pop("select"), **fx)
        for ld in loads:
            ld = dict(ld)
            self.M.load(ld.pop("select"), **ld)
        from skfem.models.elasticity import linear_elasticity, lame_parameters
        lam, mu = lame_parameters(self.E, self.nu)
        M = self.M
        M.E, M.nu, M.lam, M.mu = self.E, self.nu, lam, mu
        self.K = linear_elasticity(lam, mu).assemble(M.basis).tocsr()
        m = M.mesh
        self.nv = m.nvertices
        self.ekey = m.edges[0].astype(np.int64) * self.nv + m.edges[1]  # edges are stored sorted (checked against doflocs)
        self.N = M.basis.N
        self.D = np.array(sorted(M.fixed), dtype=np.int64)

    def free_rigid_modes(self):
        """number of rigid-body modes the fixes leave free (0 = held)."""
        X = self.M.basis.doflocs[:, self.D]
        comp = self.D % 3
        R = np.zeros((len(self.D), 6))
        for c in range(3):
            R[comp == c, c] = 1.0
        for k, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
            R[comp == a, 3 + k] = -X[b, comp == a]
            R[comp == b, 3 + k] = X[a, comp == b]
        return 6 - (np.linalg.matrix_rank(R, tol=1e-9 * max(1.0, np.abs(R).max())) if len(self.D) else 0)

    def surface(self, facets):
        """outward-oriented triangles of the given boundary facets: vertex ids (n,3), P2 node ids (n,6), normals (n,3)."""
        m = self.M.mesh
        tri = m.facets[:, facets].T.copy()
        P = m.p.T
        el = m.f2t[0, facets]
        opp = P[m.t[:, el].T].mean(axis=1)
        n = np.cross(P[tri[:, 1]] - P[tri[:, 0]], P[tri[:, 2]] - P[tri[:, 0]])
        flip = np.einsum("ij,ij->i", n, opp - P[tri[:, 0]]) > 0
        tri[flip] = tri[flip][:, [0, 2, 1]]
        n[flip] *= -1
        n /= np.linalg.norm(n, axis=1)[:, None]
        nodes = np.zeros((len(tri), 6), np.int64)
        nodes[:, :3] = tri
        for k, (i, j) in enumerate(((0, 1), (1, 2), (2, 0))):
            key = np.minimum(tri[:, i], tri[:, j]) * self.nv + np.maximum(tri[:, i], tri[:, j])
            order = np.argsort(self.ekey)
            pos = order[np.searchsorted(self.ekey, key, sorter=order)]
            assert np.all(self.ekey[pos] == key)
            nodes[:, 3 + k] = self.nv + pos
        return tri, nodes, n


# ---------------------------------------------------------------- mortar
def _clip(subj, clip):
    """Sutherland-Hodgman: convex polygon subj (k,2) clipped by CCW convex polygon clip (3,2)."""
    out = subj
    for i in range(len(clip)):
        if len(out) == 0:
            break
        a, b = clip[i], clip[(i + 1) % len(clip)]
        e = b - a
        d = e[0] * (out[:, 1] - a[1]) - e[1] * (out[:, 0] - a[0])
        inside = d >= -1e-12 * (abs(e).sum() ** 2)
        res = []
        for k in range(len(out)):
            j = (k + 1) % len(out)
            if inside[k]:
                res.append(out[k])
            if inside[k] != inside[j]:
                t = d[k] / (d[k] - d[j])
                res.append(out[k] + t * (out[j] - out[k]))
        out = np.array(res) if res else np.zeros((0, 2))
    return out


def _cross2(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _bary(T, q):
    """barycentric coordinates of 2D points q (n,2) in triangle T (3,2)."""
    A = np.array([[T[0, 0] - T[2, 0], T[1, 0] - T[2, 0]], [T[0, 1] - T[2, 1], T[1, 1] - T[2, 1]]])
    l12 = np.linalg.solve(A, (q - T[2]).T).T
    return np.c_[l12, 1 - l12.sum(1)]


def mortar(slave, sfac, master, mfac, search):
    """weighted-gap rows for one contact pair. Returns dict with per-slave-vertex rows (sparse in the pair's local dofs) and pointwise
    check rows. Columns: slave dofs then master dofs (offset by slave.N)."""
    from scipy.spatial import cKDTree
    st, sn, snorm = slave.surface(sfac)
    mt, mn, mnorm = master.surface(mfac)
    Ps, Pm = slave.M.mesh.p.T, master.M.mesh.p.T
    mcent = Pm[mt].mean(axis=1)
    mrad = np.linalg.norm(Pm[mt] - mcent[:, None], axis=2).max()
    tree = cKDTree(mcent)
    verts = np.unique(st)
    vidx = -np.ones(slave.nv, np.int64)
    vidx[verts] = np.arange(len(verts))
    nr = len(verts)
    rows, cols, vals = [], [], []
    g0 = np.zeros(nr)
    cover = np.zeros(nr)
    full = np.zeros(nr)
    prow, pcol, pval, pg0, pxyz = [], [], [], [], []
    npt = 0
    for e in range(len(st)):
        X = Ps[st[e]]
        n = snorm[e]
        t1 = (X[1] - X[0]) / np.linalg.norm(X[1] - X[0])
        t2 = np.cross(n, t1)
        S2 = np.c_[(X - X[0]) @ t1, (X - X[0]) @ t2]
        area = 0.5 * abs(_cross2(S2[1] - S2[0], S2[2] - S2[0]))
        full[vidx[st[e]]] += area / 3
        srad = np.linalg.norm(X - X.mean(0), axis=1).max()
        for f in tree.query_ball_point(X.mean(0), srad + mrad + search):
            if mnorm[f] @ n > -0.3:  # not facing
                continue
            Y = Pm[mt[f]]
            h = (Y - X[0]) @ n
            if h.min() > search or h.max() < -search:
                continue
            M2 = np.c_[(Y - X[0]) @ t1, (Y - X[0]) @ t2]
            if _cross2(M2[1] - M2[0], M2[2] - M2[0]) < 0:
                M2, Y, h, mnodes = M2[[0, 2, 1]], Y[[0, 2, 1]], h[[0, 2, 1]], mn[f][[0, 2, 1, 5, 4, 3]]
            else:
                mnodes = mn[f]
            poly = _clip(S2, M2)
            if len(poly) < 3:
                continue
            q, w = [], []
            for k in range(1, len(poly) - 1):
                tri = poly[[0, k, k + 1]]
                a = 0.5 * abs(_cross2(tri[1] - tri[0], tri[2] - tri[0]))
                if a <= 1e-14 * area:
                    continue
                q.append(_QL @ tri)
                w.append(_QW * a)
            if not q:
                continue
            q, w = np.vstack(q), np.concatenate(w)
            Ls, Lm = _bary(S2, q), _bary(M2, q)
            Ns, Nm = _p2(Ls), _p2(Lm)
            hq = Lm @ h  # gap along n at each point (master plane height above the slave plane)
            r = vidx[st[e]]
            cs = np.einsum("q,qj,qk->jk", w, Ls, Ns)
            cm = np.einsum("q,qj,ql->jl", w, Ls, Nm)
            g0[r] += np.einsum("q,qj,q->j", w, Ls, hq)
            cover[r] += w @ Ls
            for c in range(3):
                for j in range(3):
                    rows += [r[j]] * 12
                    cols += (3 * sn[e] + c).tolist() + (slave.N + 3 * mnodes + c).tolist()
                    vals += (-cs[j] * n[c]).tolist() + (cm[j] * n[c]).tolist()
            # pointwise gap check rows: the quadrature points and the clip-polygon corners
            cp = np.vstack([q, poly])
            Lsc, Lmc = _bary(S2, cp), _bary(M2, cp)
            Nsc, Nmc = _p2(np.clip(Lsc, 0, 1)), _p2(np.clip(Lmc, 0, 1))
            for i in range(len(cp)):
                for c in range(3):
                    prow += [npt + i] * 12
                    pcol += (3 * sn[e] + c).tolist() + (slave.N + 3 * mnodes + c).tolist()
                    pval += (-Nsc[i] * n[c]).tolist() + (Nmc[i] * n[c]).tolist()
            pg0 += (Lmc @ h).tolist()
            pxyz += (X[0] + cp[:, :1] * t1 + cp[:, 1:] * t2).tolist()
            npt += len(cp)
    ncol = slave.N + master.N
    B = sp.csr_matrix((vals, (rows, cols)), shape=(nr, ncol))
    keep = cover >= MIN_COVER * np.maximum(full, 1e-300)
    Bp = sp.csr_matrix((pval, (prow, pcol)), shape=(npt, ncol))
    # nodal slave normals (area-weighted) for reporting
    vn = np.zeros((nr, 3))
    for k in range(3):
        np.add.at(vn, vidx[st[:, k]], snorm)
    vn /= np.maximum(np.linalg.norm(vn, axis=1), 1e-300)[:, None]
    return {"B": B[keep], "g0": g0[keep], "verts": verts[keep], "xyz": Ps[verts[keep]], "support": full[keep], "cover": cover[keep],
            "normal": vn[keep], "Bp": Bp, "gp0": np.asarray(pg0), "pxyz": np.asarray(pxyz).reshape(-1, 3),
            "slave_tris": len(st), "master_tris": len(mt)}


def _max_edge(part, fac):
    P = part.M.mesh.p[:, part.M.mesh.facets[:, fac]]
    return float(max(np.linalg.norm(P[:, i] - P[:, (i + 1) % 3], axis=0).max() for i in range(3)))


def auto_pairs(parts, search):
    """facing boundary faces of different parts within `search`; the side with the smaller mean facet size is the slave."""
    from scipy.spatial import cKDTree
    pairs = []
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            A, B = parts[i], parts[j]
            fa, fb = A.M.bfacets, B.M.bfacets
            _, _, na = A.surface(fa)
            _, _, nb = B.surface(fb)
            ca = A.M.mesh.p[:, A.M.mesh.facets[:, fa]].mean(axis=1).T
            cb = B.M.mesh.p[:, B.M.mesh.facets[:, fb]].mean(axis=1).T
            ta, tb = cKDTree(ca), cKDTree(cb)
            ha = np.sqrt(A.M.area(fa) / len(fa))
            hb = np.sqrt(B.M.area(fb) / len(fb))
            la, lb = _max_edge(A, fa), _max_edge(B, fb)
            rad = search + la + lb
            sa = np.array([any(na[k] @ nb[q] < -0.3 for q in c) for k, c in enumerate(tb.query_ball_point(ca, rad))], dtype=bool)
            sb = np.array([any(nb[k] @ na[q] < -0.3 for q in c) for k, c in enumerate(ta.query_ball_point(cb, rad))], dtype=bool)
            if sa.sum() == 0 or sb.sum() == 0:
                continue
            if ha <= hb:
                pairs.append((i, fa[sa], j, fb[sb]))
            else:
                pairs.append((j, fb[sb], i, fa[sa]))
    return pairs


# ---------------------------------------------------------------- solve
def _lcp(S, r, maxit=60):
    """lambda >= 0, g = r + S lambda >= 0, lambda . g = 0. Primal-dual active set (semi-smooth Newton, Hueber & Wohlmuth 2005);
    BVLS fallback. Returns lambda, iterations, method."""
    n = len(r)
    if n == 0:
        return np.zeros(0), 0, "none"
    c = 1.0 / max(np.median(np.diag(S)), 1e-300)
    lam = np.zeros(n)
    A = r < 0
    for it in range(1, maxit + 1):
        lam = np.zeros(n)
        if A.any():
            lam[A] = np.linalg.solve(S[np.ix_(A, A)], -r[A])
        g = r + S @ lam
        A_new = (lam - c * g) > 0
        if np.array_equal(A_new, A):
            return lam, it, "primal-dual active set (semi-smooth Newton)"
        A = A_new
    from scipy.optimize import lsq_linear
    L = np.linalg.cholesky(0.5 * (S + S.T))
    res = lsq_linear(L.T, -np.linalg.solve(L, r), bounds=(0, np.inf), method="bvls", tol=1e-14)
    return res.x, maxit, "BVLS (active set cycled)"


class ContactModel:
    def __init__(self, parts, pairs, search):
        """pairs: list of (slave_index, slave_facets, master_index, master_facets)."""
        self.parts = parts
        self.off = np.cumsum([0] + [p.N for p in parts])
        self.n = int(self.off[-1])
        self.pairs = []
        for si, sf, mi, mf in pairs:
            if len(sf) == 0 or len(mf) == 0:
                raise ValueError("solid_contact: a contact selector picked no boundary faces")
            mo = mortar(parts[si], sf, parts[mi], mf, search)
            # local pair columns -> global
            def glob(Bl):
                Bl = Bl.tocoo()
                Ns = parts[si].N
                gc = np.where(Bl.col < Ns, self.off[si] + Bl.col, self.off[mi] + Bl.col - Ns)
                return sp.csr_matrix((Bl.data, (Bl.row, gc)), shape=(Bl.shape[0], self.n))
            mo["B"], mo["Bp"] = glob(mo["B"]), glob(mo["Bp"])
            mo["slave"], mo["master"] = si, mi
            self.pairs.append(mo)
        self.B = sp.vstack([p["B"] for p in self.pairs]).tocsr() if self.pairs else sp.csr_matrix((0, self.n))
        self.g0 = np.concatenate([p["g0"] for p in self.pairs]) if self.pairs else np.zeros(0)

    def solve(self):
        parts = self.parts
        K = sp.block_diag([p.K for p in parts]).tocsr()
        f = np.concatenate([p.M.f for p in parts])
        D = np.concatenate([p.D + self.off[i] for i, p in enumerate(parts)])
        I = np.setdiff1d(np.arange(self.n), D)
        spring = np.zeros(self.n)
        self.floating = []
        for i, p in enumerate(parts):
            k = p.free_rigid_modes()
            if k:
                self.floating.append({"part": p.name, "free_rigid_modes": int(k)})
                spring[self.off[i]:self.off[i + 1]] = SPRING_REL * p.K.diagonal().mean()
        Kc = K[I][:, I].tocsc()
        B = self.B[:, I].tocsr()
        fI = f[I]
        lu = splu((Kc + sp.diags(spring[I])).tocsc())
        u0 = lu.solve(fI)
        Z = lu.solve(B.T.toarray()) if B.shape[0] else np.zeros((len(I), 0))
        S = B @ Z
        r = self.g0 + B @ u0
        lam, its, meth = _lcp(S, r)
        uI = u0 + Z @ lam
        self.stage = {"method": meth, "iterations": its, "constraints": int(B.shape[0])}
        if self.floating and B.shape[0]:
            # remove the weak springs: exact KKT solves on the active set until it is stable
            ok = False
            A = lam > 0
            for it in range(1, 31):
                BA = B[A]
                KKT = sp.bmat([[Kc, -BA.T], [-BA, None]]).tocsc()
                try:
                    sol = splu(KKT).solve(np.concatenate([fI, self.g0[A]]))
                except RuntimeError:
                    break
                if not np.all(np.isfinite(sol)):
                    break
                uI2 = sol[:len(I)]
                lam2 = np.zeros(len(lam))
                lam2[A] = sol[len(I):]
                g = self.g0 + B @ uI2
                tol = 1e-9 * max(np.abs(self.g0).max(), np.abs(B @ uI2).max(), 1e-12)
                A_new = (lam2 > 0) | ((lam2 == 0) & (g < -tol))
                A_new &= ~((lam2 < 0))
                if np.array_equal(A_new, A) and lam2.min() >= 0:
                    ok = True
                    break
                A = A_new
            if ok:
                uI, lam = uI2, lam2
                spring[:] = 0.0
                self.stage["springs_removed"] = True
                self.stage["kkt_iterations"] = it
            else:
                self.stage["springs_removed"] = False
        u = np.zeros(self.n)
        u[I] = uI
        self.u, self.lam, self.K, self.f, self.D, self.spring = u, lam, K, f, D, spring
        self.fc = self.B.T @ lam
        for i, p in enumerate(parts):
            sl = slice(self.off[i], self.off[i + 1])
            p.M.u, p.M.K, p.M.D = u[sl], p.K, p.D
            p.M.solver = {"kind": "scipy SuperLU direct + mortar active set"}
        return u, lam

    # ---------------------------------------------------------------- results
    def summary(self):
        out = {"label": LABEL, "method": "mortar segment-to-segment, P2 displacement / P1 pressure, frictionless, exact active set",
               "solver": self.stage, "floating_parts": self.floating, "parts": [], "contacts": []}
        R = self.K @ self.u - self.f - self.fc - self.spring * self.u
        tot_app = np.zeros(3)
        tot_reac = np.zeros(3)
        for i, p in enumerate(self.parts):
            sl = slice(self.off[i], self.off[i + 1])
            s = p.M.summary(p.sy)
            fa = np.array([self.f[sl][c::3].sum() for c in range(3)])
            fc = np.array([self.fc[sl][c::3].sum() for c in range(3)])
            Rd = R[sl][p.D]
            fr = np.array([Rd[p.D % 3 == c].sum() for c in range(3)])
            fs = np.array([-(self.spring * self.u)[sl][c::3].sum() for c in range(3)])
            scale = max(np.linalg.norm(fa), np.linalg.norm(fc), np.linalg.norm(fr), 1e-30)
            tot_app += fa
            tot_reac += fr
            keep = {k: s[k] for k in ("nodes", "tets", "dofs", "element", "E_mpa", "nu", "max_von_mises_mpa", "max_von_mises_at",
                                      "max_von_mises_unaveraged_mpa", "max_displacement_mm", "max_displacement_at", "yield_mpa",
                                      "factor_of_safety_yield") if k in s}
            keep.update({"name": p.name, "applied_force_n": fa.tolist(), "contact_force_n": fc.tolist(), "reaction_force_n": fr.tolist(),
                         "spring_force_n": fs.tolist(), "equilibrium_rel_error": float(np.linalg.norm(fa + fc + fr + fs) / scale)})
            out["parts"].append(keep)
        k = 0
        maxpen = 0.0
        for mo in self.pairs:
            nr = len(mo["g0"])
            lam = self.lam[k:k + nr]
            k += nr
            gw = mo["g0"] + mo["B"] @ self.u
            gp = mo["gp0"] + mo["Bp"] @ self.u
            si = mo["slave"]
            sl = slice(self.off[si], self.off[si + 1])
            fvec = (mo["B"].T @ lam)[sl]
            act = lam > 0
            pen = float(max(0.0, -gp.min())) if len(gp) else 0.0
            maxpen = max(maxpen, pen)
            c = {"slave": self.parts[si].name, "master": self.parts[mo["master"]].name, "slave_vertices": int(nr),
                 "slave_tris": mo["slave_tris"], "master_tris": mo["master_tris"], "active_vertices": int(act.sum()),
                 "max_pressure_mpa": float(lam.max()) if nr else 0.0,
                 "max_pressure_at": mo["xyz"][int(lam.argmax())].tolist() if nr else None,
                 "min_pressure_mpa": float(lam.min()) if nr else 0.0,
                 "normal_force_n": float(lam @ mo["cover"]),
                 "force_on_slave_n": [float(fvec[c::3].sum()) for c in range(3)],
                 "contact_area_mm2_tributary": float(mo["cover"][act].sum()),
                 "max_penetration_mm": pen, "min_weighted_gap_ratio": float((gw / mo["cover"]).min()) if nr else None,
                 "max_open_gap_mm": float(gp.max()) if len(gp) else None}
            out["contacts"].append(c)
        out["max_penetration_mm"] = maxpen
        sc = max(np.linalg.norm(tot_app), 1e-30)
        out["applied_force_n"] = tot_app.tolist()
        out["reaction_force_n"] = tot_reac.tolist()
        out["equilibrium_rel_error"] = float(np.linalg.norm(tot_app + tot_reac) / sc)
        return out

    def pressure(self, k=0):
        """(xyz (n,3), pressure (n,)) at the slave vertices of pair k."""
        start = sum(len(p["g0"]) for p in self.pairs[:k])
        mo = self.pairs[k]
        return mo["xyz"], self.lam[start:start + len(mo["g0"])]

    def write(self, out):
        files = {}
        for p in self.parts:
            files.update({f"{p.name}_{k}": v for k, v in p.M.write(out, name=f"solid_contact_{p.name}").items()})
        k = 0
        arr = {}
        for i, mo in enumerate(self.pairs):
            nr = len(mo["g0"])
            arr[f"pair{i}_xyz"] = mo["xyz"]
            arr[f"pair{i}_pressure"] = self.lam[k:k + nr]
            arr[f"pair{i}_weighted_gap"] = mo["g0"] + mo["B"] @ self.u
            arr[f"pair{i}_point_xyz"] = mo["pxyz"]
            arr[f"pair{i}_point_gap"] = mo["gp0"] + mo["Bp"] @ self.u
            k += nr
        path = os.path.join(out, "solid_contact_pressure.npz")
        np.savez_compressed(path, **arr)
        files["contact_npz"] = path
        return files


def hertz_fit(x, p):
    """fit p = p0 sqrt(1 - x^2 / a^2) to (x, p) with p > 0: linear least squares of p^2 against x^2. Returns p0, a."""
    m = p > 0
    A = np.c_[np.ones(m.sum()), x[m] ** 2]
    c, *_ = np.linalg.lstsq(A, p[m] ** 2, rcond=None)
    p0 = math.sqrt(max(c[0], 0.0))
    return p0, (math.sqrt(-c[0] / c[1]) if c[1] < 0 else math.inf)


def build(parts_spec, contacts="auto", search=None, base_dir=None):
    parts = []
    for ps in parts_spec:
        mesh = ps.get("mesh") or mesh_part(ps["geometry"], float(ps["maxh_mm"]), ps.get("grading", 0.3), ps.get("refine"), base_dir)
        E, nu, sy, _ = SF.material_props(ps.get("material"), ps.get("E_mpa"), ps.get("nu"), ps.get("yield_mpa"))
        parts.append(Part(ps["name"], mesh, E, nu, sy, ps.get("fixes", ()), ps.get("loads", ())))
    if search is None:
        lo = np.min([p.M.mesh.p.min(axis=1) for p in parts], axis=0)
        hi = np.max([p.M.mesh.p.max(axis=1) for p in parts], axis=0)
        search = 0.05 * float(np.linalg.norm(hi - lo))
    names = {p.name: i for i, p in enumerate(parts)}
    if contacts == "auto":
        pairs = auto_pairs(parts, search)
    else:
        pairs = []
        for c in contacts:
            si, mi = names[c["slave"]["part"]], names[c["master"]["part"]]
            pairs.append((si, parts[si].M.facets(c["slave"]["select"]), mi, parts[mi].M.facets(c["master"]["select"])))
    if not pairs:
        raise ValueError("solid_contact: no contact pairs (give contacts or raise search_mm)")
    return ContactModel(parts, pairs, search)


def run(parts_spec, contacts="auto", search=None, base_dir=None):
    C = build(parts_spec, contacts, search, base_dir)
    C.solve()
    return C, C.summary()


def solid_contact(job, out, log, **opts):
    """frictionless contact between linear-elastic solid parts (mortar, exact active set, P2 tets): contact pressure, gap, penetration,
    von Mises, reactions; simulation only.

    job: {parts: [{name, geometry | mesh, maxh_mm, refine?, material | E_mpa + nu, fixes, loads}], contacts: "auto" | [{slave: {part,
          select}, master: {part, select}}], search_mm?, penetration_tol_mm?}. Selectors as solid_fea. See the module docstring."""
    from phlasma.core.jobs import BadJob
    if not job.get("parts") or len(job["parts"]) < 2:
        raise BadJob("solid_contact: job needs at least two parts")
    os.makedirs(out, exist_ok=True)
    try:
        C, s = run(job["parts"], job.get("contacts", "auto"), job.get("search_mm"), job.get("_dir"))
    except (ValueError, KeyError) as e:
        raise BadJob(f"solid_contact: {e}")
    files = C.write(out)
    log("solid_contact_solved", constraints=s["solver"]["constraints"], max_p=round(max(c["max_pressure_mpa"] for c in s["contacts"]), 3))
    path = os.path.join(out, "solid_contact.json")
    with open(path, "w") as f:
        json.dump(s, f, indent=1, default=float)
    tol = float(job.get("penetration_tol_mm", 1e-3 * max(p["max_displacement_mm"] for p in s["parts"]) + 1e-9))
    checks = {"equilibrium": {"pass": s["equilibrium_rel_error"] < 1e-6, "rel_error": s["equilibrium_rel_error"]},
              "penetration": {"pass": s["max_penetration_mm"] <= tol, "max_mm": s["max_penetration_mm"], "tol_mm": tol},
              "no_tensile_contact": {"pass": all(c["min_pressure_mpa"] >= 0 for c in s["contacts"])}}
    return {"outputs": {"summary": path, **files}, "checks": checks,
            "metrics": {"max_contact_pressure_mpa": max(c["max_pressure_mpa"] for c in s["contacts"]),
                        "max_von_mises_mpa": max(p["max_von_mises_mpa"] for p in s["parts"]), "label": LABEL}}
