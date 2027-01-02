"""Dimensioned multi-view drawings from any STEP file or Mech, as SVG + DXF.

`sheet` is the entry: one white sheet per part (SVG, a PDF beside it, DXF when asked); cad/sheet.py lays it out. Sizes come from the exact B-rep, so they are nominal.

Tolerances are NOT invented: the sheet says plainly which are the design's own, that the rest is the ISO 2768-m default, and that no engineer has
reviewed it. Nothing here is a released drawing.
"""
import math
import os

import numpy as np

NOTE = ("TOLERANCES, FITS AND FINISH NOT SET (TBD): NEEDS ENGINEER REVIEW BEFORE ANY USE. NOMINAL DIMENSIONS FROM CAD. NOT A RELEASED DRAWING. "
        "+- VALUES ARE THE ISO 2768-m GENERAL TOLERANCE SHOWN AS A DEFAULT, NOT ENGINEER-SET.")


def _tol(v):
    from .nx import iso2768_m
    t = iso2768_m(abs(float(v)))
    return f" +-{t:.2f}" if t is not None else ""


def _safe_analytic():
    """build123d's hidden-line step converts spline edges to lines/circles/ellipses and raises on some awkward splines
    (IndexError in common_plane). A spline that cannot be simplified is still a perfectly good edge: keep it as it is."""
    from build123d import Edge
    if getattr(Edge, "_phlasma_safe", False):
        return
    orig = Edge.to_analytic

    def safe(self, *a, **k):
        try:
            return orig(self, *a, **k)
        except (IndexError, ValueError):
            return self
    Edge.to_analytic = safe
    Edge._phlasma_safe = True


def _project_poly_dir(shape, d, up, defl=0.4):
    """fast hidden-line removal on a mesh (OpenCascade's polygon HLR): straight edge pieces, quick on whole assemblies where the
    exact algorithm takes many minutes. Used for the assembly sheet; per-part sheets use the exact edges."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir
    from build123d import Shape
    d, up = np.array(d, float), np.array(up, float)
    c = shape.bounding_box().center()          # before meshing: bounding_box() cleans the triangulation off the shape
    BRepMesh_IncrementalMesh(shape.wrapped, defl, False, 0.5, True)
    ax = gp_Ax2(gp_Pnt(c.X, c.Y, c.Z), gp_Dir(*[float(x) for x in d]), gp_Dir(*[float(x) for x in np.cross(up, d)]))
    algo = HLRBRep_PolyAlgo()
    algo.Load(shape.wrapped)
    algo.Projector(HLRAlgo_Projector(ax))
    algo.Update()
    out = HLRBRep_PolyHLRToShape()
    out.Update(algo)
    vis, hid = [], []
    for fn, lst in ((out.VCompound, vis), (out.Rg1LineVCompound, vis), (out.OutLineVCompound, vis),
                    (out.HCompound, hid), (out.Rg1LineHCompound, hid), (out.OutLineHCompound, hid)):
        sh = fn()
        if not sh.IsNull():
            lst.extend(Shape.cast(sh).edges())
    return vis, hid


def _gt(x):
    """geometry type name; build123d can raise on awkward B-spline edges, those are treated as free curves"""
    try:
        return x.geom_type.name
    except Exception:
        return "OTHER"


def _bounds(polys):
    xs = [p[0] for pl in polys for p in pl]
    ys = [p[1] for pl in polys for p in pl]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 1, 1)


def holes(shape, min_d=0.5):
    """full cylinders (holes and bosses): diameter, length along the axis, centre and axis. A wall written as two half cylinders counts as one, and the
    ends need not be flat circles (a radial hole in a tube, a hole through a sloped face: the length is then the longest line of the wall).
    Cylinder faces that never close the circle (fillets, slot ends) are skipped."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    found = []
    for f in shape.faces():
        if _gt(f) != "CYLINDER":
            continue
        s = BRepAdaptor_Surface(f.wrapped, True)          # True: the parameter range of this face, not of the endless cylinder
        cyl = s.Cylinder()
        r, p, d = cyl.Radius(), cyl.Location(), cyl.Axis().Direction()
        if 2 * r < min_d:
            continue
        P, D = np.array([p.X(), p.Y(), p.Z()]), np.array([d.X(), d.Y(), d.Z()])
        if D[int(np.argmax(np.abs(D)))] < 0:
            D = -D
        u = s.LastUParameter() - s.FirstUParameter()
        va, vb = sorted(float((np.array([q.X(), q.Y(), q.Z()]) - P) @ D) for q in (s.Value(s.FirstUParameter(), v) for v in (s.FirstVParameter(), s.LastVParameter())))
        foot = P - D * (P @ D)
        va, vb = va + float(P @ D), vb + float(P @ D)
        q = f.position_at(0.5, 0.5)
        n = f.normal_at(q)
        q, n = np.array([q.X, q.Y, q.Z]), np.array([n.X, n.Y, n.Z])
        hole = float((foot + D * (q @ D) - q) @ n) > 0          # the outward normal of a hole's wall points at the axis
        for g in found:                                        # the other half of a split wall: same axis, radius and side, overlapping along the axis
            if g["hole"] == hole and abs(g["r"] - r) < 1e-4 and np.linalg.norm(g["foot"] - foot) < 1e-3 and np.linalg.norm(g["D"] - D) < 1e-6 and va < g["b"] - 1e-6 and vb > g["a"] + 1e-6:
                g["u"], g["a"], g["b"] = g["u"] + u, min(g["a"], va), max(g["b"], vb)
                break
        else:
            found.append({"r": r, "foot": foot, "D": D, "a": va, "b": vb, "u": u, "hole": hole})
    out = []
    for g in found:
        if g["u"] < 2 * math.pi - 1e-3:
            continue
        cen = g["foot"] + g["D"] * (g["a"] + g["b"]) / 2
        out.append({"d": round(2 * g["r"], 3), "len": round(g["b"] - g["a"], 3), "kind": "hole" if g["hole"] else "boss",
                    "at": [round(float(x), 2) for x in cen], "axis": [round(float(x), 4) for x in g["D"]]})
    return out


def sheet(shape, title, out_svg, out_dxf=None, size=None, info=None, bom=None, fast=False, gdt=None, driving=None, meta=None, main=None, data=None, out_pdf=None, tapped=None, threads=None, rings=None, picture=None, notes=None, zones=None, inch=None):
    """One sheet for one shape (A4 when it fits there at full size, else A3; `size` says which): out_svg, the same page as a PDF beside it, and out_dxf when asked. -> {size_mm, scale, holes, views, sizes, driving, clear, pdf, gdt?}

    gdt: {"datums": {"A": "-z", ...}, "holes": [{d_min, d_max, size_tol, class: "H7", modifier, position, datums, tapped: "M6"}], "faces": [{face, flatness} | {face, parallelism, datum}]}
    driving: the generator's own sizes, drawn first: [{label, value, from, to, side?, text?, dia?}], points in the part's frame; side is left, right, top or bottom
    meta: {part, material, thickness, quantity, date, note, number, revision, place, finish: "cut" for the surface symbol with its Ra} in plain words for the title block; main: "x", "y" or "z" to force the axis the main view looks along
    tapped: {drawn diameter: "M3"}, for holes that get a thread; a thread is never guessed from a diameter
    threads: {outside diameter: "M6"}, for a shaft that is threaded; rings: [(diameter, "c" or "d")] circles a gear's sheet shows, its pitch and root; picture: the shape for the small picture, when the views show a simpler one
    notes: [{text, at: [points], out: the way out of the part there, frames: [(symbol, [(what, modifier)])], side}] on the main view; zones: [(from, to, out)], a thick dash-dot line beside the stretch of surface a note speaks of
    inch: sizes in inches with millimetres in brackets; left out, the app says so for a run (sheet.UNITS)
    data: [(name, value)] rows for a small table, such as a gear's tooth data. `clear` is False when something had no free place at any scale."""
    from . import sheet as S
    if not hasattr(shape, "project_to_viewport"):           # a generic Shape from a STEP read
        from build123d import Compound
        shape = Compound(shape.wrapped)
    was = S.INCH.set(("wood" if (meta or {}).get("finish") == "wood" else True) if (S._inch() if inch is None else inch) else False)          # wood is measured with a tape: fractions too
    wood = S.WOOD.set((meta or {}).get("finish") == "wood")
    try:
        inched = bool(S._inch())
        pg, out, s = S.compose(shape, title, size, info, fast, gdt, driving, meta, main, data, tapped, threads, rings, picture, notes, zones)
    finally:
        S.WOOD.reset(wood)
        S.INCH.reset(was)
    os.makedirs(os.path.dirname(os.path.abspath(out_svg)), exist_ok=True)
    with open(out_svg, "w", encoding="utf-8") as f:
        f.write(S.svg(pg, (meta or {}).get("part") or title, _said(out, gdt, inched)))
    out["pdf"] = out_pdf or os.path.splitext(out_svg)[0] + ".pdf"
    with open(out["pdf"], "wb") as f:
        f.write(S.pdf(pg, (meta or {}).get("part") or title))
    if out_dxf:
        S.dxf(pg, out_dxf, s)
    return out


def _said(out, gdt, inch=False):
    """the sheet in words, for a program or a screen reader: the overall sizes with their general tolerance, the frames, and what has not been decided"""
    tag = "ISO 2768-m" if gdt else "TBD"
    L = ["Views: FRONT, TOP, RIGHT and ISO where drawn. Overall " + (", ".join(f"{v / 25.4:.3f} in" for v in out["size_mm"]) if inch else ", ".join(f"{v:.2f}{_tol(v)} ({tag})" for v in out["size_mm"])) + "."]
    for f in (out.get("gdt") or {}).get("frames", []):
        if f["symbol"] == "position":
            n, _, d = f["feature"].partition(" holes d=")
            L.append(f"{n}x \u2300{float(d):.2f}: position \u2300{f['zone']:.2f}{ {'MMC': ' M', 'LMC': ' L'}.get(f['modifier'], '')} to {' '.join(f['datums'])}.")
        else:
            L.append(f"{f['feature']}: {f['symbol']} {f['zone']:.2f}.")
    if inch:          # an inch sheet has the inch tolerance of its own note (sheet.INCH_TOL)
        return " ".join(L + ["DATUMS, TOLERANCES AND GD&T ARE THE DESIGN'S OWN. OTHER SIZES: THE INCH TOLERANCE IN THE NOTES. NOT ENGINEER-REVIEWED. NOT A RELEASED DRAWING."])
    return " ".join(L + ["DATUMS, TOLERANCES AND GD&T ARE THE DESIGN'S OWN. NOT ENGINEER-REVIEWED. NOT A RELEASED DRAWING. OTHER SIZES: ISO 2768-m DEFAULT." if gdt else NOTE])
