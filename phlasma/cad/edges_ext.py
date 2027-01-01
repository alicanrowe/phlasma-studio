"""Edges found by what made them, when no sketch draws them: where two bodies meet, and the closed outline of a face. Used by features_ext (`meets`), brep (`meet`) and step_edit (`loop`).

Also `walls_beside`: which neighbours of a flat face do not run straight on when that face is moved (a fillet, a chamfer, a drafted wall), so that moving it alone leaves a step."""
import math

import numpy as np

TS = (0, .25, .5, .75, 1)


def _skin(body):
    """distance from a point to the surface of a body (0 on it, not inside it)"""
    from build123d import Vertex
    sh = body.shells()
    return lambda p: min(s.distance_to(Vertex(*[float(x) for x in p])) for s in sh)


def meeting(shape, a, b):
    """edges of shape that lie on the surface of both bodies a and b, over their whole length"""
    bb = shape.bounding_box().size
    tol = 1e-5 * max(bb.X, bb.Y, bb.Z) + 1e-6
    da, db = _skin(a), _skin(b)
    return [e for e in shape.edges() if all(d(p) <= tol for p in [np.array(tuple(e.position_at(t))) for t in TS] for d in (da, db))]


def beside(shape, face):
    """[(edge of face, the other face at it)]"""
    mine, out = list(face.edges()), []
    for f in shape.faces():
        if f.wrapped.IsSame(face.wrapped):
            continue
        for e in f.edges():
            out += [(m, f) for m in mine if m.wrapped.IsSame(e.wrapped)]
    return out


def walls_beside(shape, face, axis, tol=1e-3):
    """neighbours of a flat face that are not parallel to axis where they meet it: [{"at", "off_deg"}]. Moving the face along axis without them leaves a ledge, a groove or a kink there."""
    out = []
    for e, f in beside(shape, face):
        off = max(abs(float(np.array(tuple(f.normal_at(e.position_at(t)))) @ axis)) for t in (.1, .5, .9))
        if off > tol:
            out.append({"at": [round(float(x), 3) for x in e.position_at(.5)], "off_deg": round(math.degrees(math.asin(min(1.0, off))), 2), "kind": f.geom_type.name.lower()})
    return out


def loop_edges(shape, face, loop):
    """[{"edge", "p": its middle, "phi": angle of the metal (or the gap) between its two faces there}] round the outer or the inner outlines of a face"""
    wires = {"outer": lambda: [face.outer_wire()], "inner": lambda: list(face.inner_wires()), "all": lambda: list(face.wires())}[loop]()
    side = beside(shape, face)
    out = []
    for e in (e for w in wires for e in w.edges()):
        other = next((f for m, f in side if m.wrapped.IsSame(e.wrapped)), None)
        p = e.position_at(.5)
        n = [np.array(tuple(f.normal_at(p))) for f in (face, other)] if other is not None else None
        out.append({"edge": e, "p": np.array(tuple(p)), "phi": math.pi - math.acos(max(-1.0, min(1.0, float(n[0] @ n[1])))) if n else None})
    return out


def blend_gap(kind, r, phi):
    """how far the new surface is from the old edge: a rolling ball of radius r, or a chamfer with legs r, in a corner of angle phi"""
    return r * (1 / math.sin(phi / 2) - 1) if kind == "fillet" else r * math.cos(phi / 2)


def boxes_along(edge, pad, step):
    """small boxes strung along an edge, so that a check of "everything else" is not blind to the whole area an outline encloses"""
    n = max(1, min(400, math.ceil(edge.length / step)))
    P = [np.array(tuple(edge.position_at(i / n))) for i in range(n + 1)]
    return [(np.minimum(a, b) - pad, np.maximum(a, b) + pad) for a, b in zip(P, P[1:])]


def join(shape, tool, faces, add):
    """tool (the space a flat face of shape moves through) fused on or cut away, and the walls beside those faces joined up again, but no others. build123d's + and - merge every pair of matching
    faces in the whole part, which re-fits edges far from the edit: 10 mm3 of change on a casting where the edit itself was 95 mm3 (CADGenBench 243)"""
    from build123d import Compound, SkipClean
    from ._occ import occ
    with SkipClean():
        raw = shape + tool if add else shape - tool

    def key(e):
        return (*(round(float(v), 5) for v in e.position_at(.5)), round(e.length, 5))
    keep = {key(e) for e in shape.edges()} - {key(e) for x in faces for e in x.edges()} - {key(e) for x in faces for _, f in beside(shape, x) for e in f.edges()}
    u = occ("ShapeUpgrade").ShapeUpgrade_UnifySameDomain(raw.wrapped, True, True, True)
    u.AllowInternalEdges(False)
    for e in raw.edges():
        if key(e) in keep:
            u.KeepShape(e.wrapped)
    u.Build()
    got = Compound(u.Shape()).solids()
    return got[0] if len(got) == 1 else Compound(list(got))
