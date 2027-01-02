"""Package-wide OpenCascade bindings by module name. build123d up to 0.14 brings them as `OCP`; 0.15 replaced that package with `nanocct` (same module, class
and `_s` static names for everything used through here). occ("gp") returns the one build123d itself uses, so its shapes are accepted."""
import functools
import importlib


@functools.lru_cache(None)
def _root():
    from build123d import Solid
    return "nanocct" if "nanocct" in type(Solid.make_box(1, 1, 1).wrapped).__module__ else "OCP"


@functools.lru_cache(None)
def occ(name):
    return importlib.import_module(f"{_root()}.{name}")


STL_MM, STL_RAD = 0.05, 0.2
STL_STEPS = ((STL_MM, STL_RAD), (0.02, 0.2), (0.1, 0.5))      # MY CHOICE: when the mesh of the first setting does not close, the next is tried


def write_stl(solid, stl):
    """a closed binary STL: coarse first, finer until every edge is shared by two triangles. Returns the mesh read back; the caller checks `is_watertight`"""
    import trimesh
    BRepMesh_IncrementalMesh = occ("BRepMesh").BRepMesh_IncrementalMesh
    BRepTools = occ("BRepTools").BRepTools
    IMeshTools_Parameters = occ("IMeshTools").IMeshTools_Parameters
    StlAPI_Writer = occ("StlAPI").StlAPI_Writer
    for mm, rad in STL_STEPS:
        BRepTools.Clean_s(solid.wrapped)                          # a mesh left from judging or drawing would be used again, whatever is asked for here
        q = IMeshTools_Parameters()                               # not build123d's export_stl: its tolerance is RELATIVE to each edge, and with no least size the edges of gear flanks got points 0.01 mm apart
        q.Deflection, q.Angle, q.Relative, q.MinSize, q.InParallel = mm, rad, False, mm, False      # and triangles of no area, which share an edge four ways
        BRepMesh_IncrementalMesh(solid.wrapped, q)
        w = StlAPI_Writer()
        w.ASCIIMode = False
        if not w.Write(solid.wrapped, str(stl)):
            raise RuntimeError("the STL file could not be written")
        m = trimesh.load_mesh(stl)
        f = m.faces
        flat = (f[:, 0] == f[:, 1]) | (f[:, 1] == f[:, 2]) | (f[:, 2] == f[:, 0])          # where a face runs to a point (the corner ball of three fillets, a dome) OpenCascade writes a
        if flat.any():                                                                       # triangle with the same corner twice: no area, but it counts as two more uses of its one real edge
            m.update_faces(~flat)          # taking it out changes that count by two, so a mesh with a hole stays one with a hole
            m.export(stl, file_type="stl")
        if not m.is_watertight and (pairs := _back_to_back(m.faces)).any():          # where a round fades to a hair's breadth two triangles lie back to back on the same three corners: together they bound nothing
            m.update_faces(~pairs)                                                    # and count twice on each of their edges, so a mesh with a hole stays one with a hole
            m.export(stl, file_type="stl")
        if m.is_watertight:
            break
    return m


def _back_to_back(f):
    """which triangles have a partner on the same three corners, walked the other way round"""
    import numpy as np
    out, seen = np.zeros(len(f), bool), {}
    key = np.sort(f, axis=1)
    _, back, n = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    for i in np.flatnonzero(n[back.ravel()] > 1):
        a = tuple(int(v) for v in f[i])
        k = a.index(min(a))
        a = a[k:] + a[:k]
        b = (a[0], a[2], a[1])
        if seen.get(b):
            j = seen[b].pop()
            out[i] = out[j] = True
        else:
            seen.setdefault(a, []).append(i)
    return out
