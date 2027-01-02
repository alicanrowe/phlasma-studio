"""Is a part one outline, sawn or cut straight through a board, a sheet or a plate, with nothing more to do than drill round holes? And which of those holes may the cutting machine make itself?
One answer for the cutting file (request/files.py), the list of work (request/workshop.py) and "How to make it" (cad/howto.py), so that the three agree. Simulation only, nothing built."""
import math

CROSS = "CENTRE"          # layer of the crosses that mark a hole to drill. buildable.py and every shop's nesting program take it as not to be cut
CHUCK = 13.0          # mm, the largest drill an ordinary chuck holds (ours)


def least_hole(material, t):
    """mm, the smallest hole a laser or a waterjet is asked to make in a sheet this thick; 0 where that rule says nothing (wood, plastics). buildable_rules.json: for metal, as wide as the sheet is thick"""
    from ..request.matdb import MATERIALS
    from .buildable import load_rules
    if (MATERIALS.get(material) or {}).get("family") != "metal":
        return 0.0
    return load_rules()["sheet"]["min_hole_frac_of_thickness"] * float(t)


def in_file(material, t, d):
    """may the cutting file make a round hole of this size?"""
    return d >= least_hole(material, t) - 1e-3


def round_wire(w):
    """(x, y, z, diameter) of a closed wire that is one circle, in one piece or several, else None"""
    from build123d import GeomType
    es = w.edges()
    if not es or any(e.geom_type != GeomType.CIRCLE for e in es):
        return None
    c, r = es[0].arc_center, es[0].radius
    return (c.X, c.Y, c.Z, 2 * r) if all(abs(e.radius - r) < 1e-4 and (e.arc_center - c).length < 1e-3 for e in es) else None


def _plane(solid, k, f):
    from build123d import Plane
    bb = solid.bounding_box()
    o, lo, hi = list(bb.center()), tuple(bb.min)[k], tuple(bb.max)[k]
    o[k] = lo + f * (hi - lo)
    return Plane(origin=tuple(o), x_dir=(0, 1, 0) if k == 0 else (1, 0, 0), z_dir=tuple(float(i == k) for i in range(3)))


def outline(solid, axis, at=(0.5, 0.02, 0.98)):
    """(section, plane) with the most material near either face or half way, so that neither a countersink nor a hole drilled in from an edge takes a bite out of it"""
    from build123d import section
    best = None
    for f in at:
        pl = _plane(solid, "xyz".index(axis), f)
        s = section(solid, section_by=pl)
        if best is None or s.area > best[0].area * (1 + 1e-9):
            best = (s, pl)
    return best


def of(solid, axes=None, share=4e-3):
    """{"axis", "t", "holes": [as sheet._stacks gives them]} when the part is one outline straight through along one of `axes` (thinnest first when left out) less round holes, drilled, countersunk or
    counterbored from any side; else None. `share`: what may be left over, of the part's volume, for lightly rounded edges (ours)"""
    from build123d import Cylinder, Plane, Vector, extrude
    from .drawing import holes
    from .sheet import _stacks
    bb = solid.bounding_box()
    size, vol = {a: float(v) for a, v in zip("xyz", bb.size)}, solid.volume
    hs = _stacks([h for h in holes(solid) if h["kind"] == "hole"], solid)
    for a in axes or sorted("xyz", key=lambda q: size[q]):
        k = "xyz".index(a)
        s, _ = outline(solid, a, (0.5, 0.02, 0.98, 0.25, 0.75))
        if s.area * size[a] < vol * (1 - 1e-4):          # wider somewhere else
            continue
        if s.area * size[a] - vol > share * vol:
            up, rest = tuple(float(i == k) for i in range(3)), None
            for f in s.faces():
                z = list(f.center())[k]
                lo, hi = float(tuple(bb.min)[k]) - z, float(tuple(bb.max)[k]) - z
                p = extrude(f, amount=hi, dir=up) + extrude(f, amount=-lo, dir=tuple(-x for x in up))
                rest = p if rest is None else rest + p
            rest = rest - solid
            for h in hs:
                d = max([h["d"], *(q[0] for q in h["steps"]), *((h["sunk"][0],) if h.get("sunk") else ())])
                rest = rest - Plane(origin=Vector(*map(float, h["at"])), z_dir=Vector(*map(float, h["axis"]))) * Cylinder(d / 2 + 0.01, h["len"] + 0.1)
            left = sum(x.volume for x in rest.solids()) if rest is not None else 0.0
            if left > share * vol:
                continue
        return {"axis": a, "t": size[a], "holes": hs} if all(open_to_drill(h, solid) for h in hs) else None
    return None


def open_to_drill(h, solid):
    """can a straight drill come in along the hole's own axis, from one end or the other, with no metal of the part in its way? A closed void, or a hole behind another wall, says no"""
    from build123d import Vector
    ax, at, far = Vector(*map(float, h["axis"])), Vector(*map(float, h["at"])), solid.bounding_box().diagonal
    return any(_clear(solid, at, a, h, far) for a in (ax, -ax))


def _clear(solid, at, ax, h, far):
    from build123d import Cylinder, Plane
    way = Plane(origin=at + ax * (h["len"] / 2 + 0.05 + far / 2), z_dir=ax) * Cylinder(h["d"] / 2 * 0.98, far)
    got = way & solid
    return got is None or sum(s.volume for s in got.solids()) < 1e-3 * h["d"] ** 3


def along(h, axis):
    return abs(h["axis"]["xyz".index(axis)]) > 0.999


def drilled(b, material):
    """the holes of a part `of` found that its cutting file does not make: too small for the machine, not straight through, or from another side"""
    return [h for h in b["holes"] if not (along(h, b["axis"]) and h["through"] and in_file(material, b["t"], h["d"]))]


def file(solid, axis, path, material=None):
    """the cutting file: true lines and arcs on layer CUT, and a cross on layer CENTRE for every round hole the machine can't make (`in_file`), to drill after. -> mm2 inside the cut lines"""
    import ezdxf
    from build123d import ExportDXF, Unit
    s, pl = outline(solid, axis)
    t = float(tuple(solid.bounding_box().size)["xyz".index(axis)])
    local, edges, marks, area = pl.to_local_coords(s), [], [], float(s.area)
    for f in local.faces():
        edges += f.outer_wire().edges()
        for w in f.inner_wires():
            c = round_wire(w)
            if c and not in_file(material, t, c[3]):
                marks.append(c)
                area += math.pi * c[3] ** 2 / 4
            else:
                edges += w.edges()
    ex = ExportDXF(unit=Unit.MM)
    ex.add_layer("CUT")
    ex.add_shape(edges, layer="CUT")
    ex.write(path)
    if marks:
        doc = ezdxf.readfile(path)
        doc.layers.add(CROSS, color=8)
        for x, y, _, d in marks:
            c = max(1.5, d / 2)
            doc.modelspace().add_line((x - c, y), (x + c, y), dxfattribs={"layer": CROSS})
            doc.modelspace().add_line((x, y - c), (x, y + c), dxfattribs={"layer": CROSS})
        doc.saveas(path)
    return area


def pattern(solid, b, path):
    """the outline of a part `of` found at full size, with a cross on every hole drilled through the face and a centre line where one runs in from an edge (layer CENTRE)"""
    import ezdxf
    from build123d import Vector
    file(solid, b["axis"], path)
    _, pl = outline(solid, b["axis"])
    doc = ezdxf.readfile(path)
    doc.layers.add(CROSS, color=8)
    msp = doc.modelspace()
    for h in b["holes"]:
        at, ax = Vector(*map(float, h["at"])), Vector(*map(float, h["axis"]))
        if along(h, b["axis"]):
            c, r = pl.to_local_coords(at), h["d"] / 2 + 2
            ends = (((c.X - r, c.Y), (c.X + r, c.Y)), ((c.X, c.Y - r), (c.X, c.Y + r)))
        else:
            half = h["len"] / 2 + 5
            ends = (tuple((q.X, q.Y) for q in (pl.to_local_coords(at - ax * half), pl.to_local_coords(at + ax * half))),)
        for p, q in ends:
            msp.add_line(p, q, dxfattribs={"layer": CROSS})
    doc.saveas(path)
    return path
