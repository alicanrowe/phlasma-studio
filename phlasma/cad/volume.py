"""The volume of a solid, and the change between two, to a known error.

build123d's `.volume` is OpenCascade's fixed-order integral, with no error estimate. On faces that are B-splines, or trimmed by them, it can be well off: 7 % on one 4555 mm3 part of
CADGenBench (edit 204), 0.5 % on a wavy strip whose volume is known. OpenCascade's adaptive variant is no cure, it reports convergence at a wrong value on piecewise splines. Its
Gauss-Kronrod one is right and its estimate honest, but slow. So: face by face, the two quick rules are compared, and where they disagree Gauss-Kronrod decides."""
from ._occ import occ

AGREE = 1e-8


def _flux(f, at, rel):
    """(mm3, error estimate): volume of the cone from a point to this face, signed"""
    M, o = occ("BRepGProp"), occ("gp").gp_Pnt(*at)
    face = lambda: (M.BRepGProp_Face(f.wrapped), M.BRepGProp_Domain(f.wrapped))
    a, b = M.BRepGProp_Vinert(*face(), o, o).Mass(), M.BRepGProp_Vinert(*face(), o, o, 1e-5).Mass()
    if abs(a - b) <= AGREE * abs(f.area) ** 1.5 + 1e-9:
        return a, abs(a - b)
    g = M.BRepGProp_VinertGK(*face(), o, o, rel)
    if g.GetErrorReached() < 0:
        raise ValueError("the volume integral failed on a face")
    return g.Mass(), abs(g.GetErrorReached() * g.Mass())


def _sum(faces, at, rel):
    v = [_flux(f, at, rel) for f in faces]
    return sum(x for x, _ in v), sum(e for _, e in v)


def _mid(shape):
    c = shape.bounding_box().center()
    return c.X, c.Y, c.Z


def volume(shape, rel=1e-4):
    """(mm3, error estimate). rel is the error allowed on each hard face; the sum is usually far better"""
    at = _mid(shape)
    return _sum([f for s in shape.solids() for f in s.faces()], at, rel)


def volume_change(old, new, rel=1e-5):
    """(mm3, error estimate) of new minus old. Faces both have cancel and are not integrated, so a small edit of a large casting is not read through the noise of the whole"""
    at = _mid(old)

    def key(f):
        c, n = f.center(), f.normal_at()
        return f.geom_type.name, len(f.edges()), *(round(x, 5) for x in (c.X, c.Y, c.Z)), *(round(x, 4) + 0.0 for x in (n.X, n.Y, n.Z)), round(f.area, 4)
    pool = {}
    for f in old.faces():
        pool.setdefault(key(f), []).append(f)
    fresh = []
    for f in new.faces():
        same = pool.get(key(f))
        if same:
            same.pop()
        else:
            fresh.append(f)
    (a, ea), (b, eb) = _sum(fresh, at, rel), _sum([f for v in pool.values() for f in v], at, rel)
    return a - b, ea + eb
