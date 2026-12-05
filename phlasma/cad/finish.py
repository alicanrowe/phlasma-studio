"""Finishes for vehicles: parts made of several solids, each with its own paint, and paint masks (stripes, lines, sides).

A finish is (renderer material, linear RGB). A paint mask is a list of functions phi(V, N) -> signed values over points and
normals in the part's own frame (mm); the coat covers where every phi < 0. phlasma.cad.mech_render cuts the mesh cleanly
along the masks, so colour breaks are crisp and need no extra geometry. Geometry, judge and STEP are not changed by paint.
"""
import numpy as np

# finishes: (renderer material, linear RGB)
BODY = ("paint", (0.125, 0.135, 0.15))
UNDER = ("paint", (0.03, 0.033, 0.038))
RADOME = ("matte", (0.028, 0.03, 0.034))
GLASS = ("gloss", (0.02, 0.02, 0.022))
SIGNAL = ("paint", (0.80, 0.13, 0.024))
LINE = ("matte", (0.02, 0.02, 0.021))
ALU = ("metal", (0.74, 0.76, 0.79))
ANOD = ("anod", (0.085, 0.09, 0.10))
STRUT = ("anod", (0.42, 0.44, 0.47))
TYRE = ("rubber", (0.021, 0.021, 0.022))
CARBON = ("matte", (0.022, 0.023, 0.026))
BLADE = ("anod", (0.30, 0.31, 0.33))



def band(axis, at, w=1.6):
    """paint mask: a stripe w wide across one axis"""
    return [lambda V, N: V[:, axis] - at - w / 2, lambda V, N: at - w / 2 - V[:, axis]]


def seg(A, B, w=1.6, ext=0.0):
    """paint mask: a straight line from A to B seen from above (a vertical wall of paint w wide)"""
    A, B = np.asarray(A, float)[:2], np.asarray(B, float)[:2]
    d = (B - A) / np.linalg.norm(B - A)
    n = np.array([-d[1], d[0]])
    L = float(np.linalg.norm(B - A))
    return [lambda V, N: (V[:, :2] - A) @ n - w / 2, lambda V, N: -((V[:, :2] - A) @ n) - w / 2,
            lambda V, N: -((V[:, :2] - A) @ d) - ext, lambda V, N: (V[:, :2] - A) @ d - L - ext]


_TESS = {}


def add(m, name, subs, tol=0.04, ang=0.1, jtol=0.08, jang=0.18, **kw):
    """a part made of several solids, each with its own finish. subs = [(solid or [solids], look, paint or None), ...].
    The renderer gets each solid finely meshed with its finish; the judge gets one watertight union of them (coarser, exact
    booleans on the meshes); the STEP gets the solids fused in the kernel (or side by side in one compound if a fuse fails)."""
    import manifold3d as mf
    import trimesh
    from build123d import Compound
    from phlasma.cad.mech import _tess
    solids, rsubs, man = [], [], None

    def tess(g, a, b):
        k = (id(g), a, b)
        if k not in _TESS:
            _TESS[k] = (g, _tess(g, a, b))
        return _TESS[k][1]
    subs = [s for s in subs if not (s[0] is None or (isinstance(s[0], list) and not s[0]))]
    for s in subs:               # judge meshes first: the kernel keeps the finest mesh it has made of a shape
        for g in (s[0] if isinstance(s[0], list) else [s[0]]):
            jm = tess(g, jtol, jang)
            one = mf.Manifold(mf.Mesh(vert_properties=np.asarray(jm.vertices, np.float32), tri_verts=np.asarray(jm.faces, np.uint32)))
            if one.is_empty():
                raise ValueError(f"{name}: a constituent solid did not mesh watertight")
            man = one if man is None else man + one
    man = man.simplify(0.15)
    for s in subs:
        group = s[0] if isinstance(s[0], list) else [s[0]]
        solids += group
        rsubs.append((trimesh.util.concatenate([tess(g, tol, ang) for g in group]) if len(group) > 1 else tess(group[0], tol, ang), s[1], s[2] if len(s) > 2 else None))
    mm = man.to_mesh()
    mesh = trimesh.Trimesh(np.asarray(mm.vert_properties, float)[:, :3], np.asarray(mm.tri_verts, int), process=False)
    pt = m.add(name, mesh=mesh, **kw)
    shape = None
    for order in (solids, solids[::-1]):          # a kernel fuse can come out invalid in one order and clean in the other
        try:
            sh = order[0]
            for g in order[1:]:
                sh = sh + g
            if sh.is_valid:
                shape = sh
                break
        except Exception:
            pass
    if shape is None:
        shape = Compound(solids)
    pt.shape = shape
    pt.meta["subs"] = rsubs
    return pt


