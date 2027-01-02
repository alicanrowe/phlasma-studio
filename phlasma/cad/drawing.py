"""Dimensioned multi-view drawings from any STEP file or Mech, as SVG + DXF.

One sheet per part (and one for the whole assembly): front, top and right views in third-angle projection plus an isometric,
visible edges solid, hidden edges dashed, overall dimensions, a hole table (every full cylinder, diameter, depth, position),
a title block and a bill of parts. Dimensions come from the exact B-rep, so they are nominal.

Tolerances are NOT invented: every dimension carries "TBD" and the sheet says plainly that tolerances, fits and surface finish
are not set and need an engineer's review before anything is made from it. Nothing here is a released drawing.
"""
import math
import os

import numpy as np

SHEET = {"A3": (420.0, 297.0), "A4": (297.0, 210.0)}
VIEWS = {   # name: (viewport origin direction, up)  third angle: top above front, right of front on the right
    "front": ((0, -1, 0), (0, 0, 1)), "top": ((0, 0, 1), (0, 1, 0)), "right": ((1, 0, 0), (0, 0, 1)),
    "iso": ((1, -1, 0.8), (0, 0, 1)),
}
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


def _project_poly(shape, name, defl=0.4):
    """fast hidden-line removal on a mesh (OpenCascade's polygon HLR): straight edge pieces, quick on whole assemblies where the
    exact algorithm takes many minutes. Used for the assembly sheet; per-part sheets use the exact edges."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir
    from build123d import Shape
    d, up = VIEWS[name]
    d = np.array(d, float) / np.linalg.norm(d)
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


def _project(shape, name, fast=False):
    if fast:
        return _project_poly(shape, name)
    _safe_analytic()
    d, up = VIEWS[name]
    d = np.array(d, float) / np.linalg.norm(d)
    c = shape.bounding_box().center()
    org = (c.X + d[0] * 1e4, c.Y + d[1] * 1e4, c.Z + d[2] * 1e4)
    vis, hid = shape.project_to_viewport(org, up, (c.X, c.Y, c.Z))
    return vis, hid


def _gt(x):
    """geometry type name; build123d can raise on awkward B-spline edges, those are treated as free curves"""
    try:
        return x.geom_type.name
    except Exception:
        return "OTHER"


def _polys(edges, tol_pts=24):
    out = []
    for e in edges:
        n = 2 if _gt(e) == "LINE" else tol_pts
        pts = [e.position_at(i / (n - 1)) for i in range(n)]
        out.append([(p.X, p.Y) for p in pts])
    return out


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


def _dim_h(svg, x0, x1, y, text, off=8):
    yy = y + off
    svg.append(f'<line class="d" x1="{x0:.2f}" y1="{y + 1:.2f}" x2="{x0:.2f}" y2="{yy + 2:.2f}"/><line class="d" x1="{x1:.2f}" y1="{y + 1:.2f}" x2="{x1:.2f}" y2="{yy + 2:.2f}"/>')
    svg.append(f'<line class="d" x1="{x0:.2f}" y1="{yy:.2f}" x2="{x1:.2f}" y2="{yy:.2f}" marker-start="url(#a)" marker-end="url(#a)"/>')
    svg.append(f'<text class="t" x="{(x0 + x1) / 2:.2f}" y="{yy - 1.2:.2f}" text-anchor="middle">{text}</text>')


def _dim_v(svg, y0, y1, x, text, off=8):
    xx = x + off
    svg.append(f'<line class="d" x1="{x + 1:.2f}" y1="{y0:.2f}" x2="{xx + 2:.2f}" y2="{y0:.2f}"/><line class="d" x1="{x + 1:.2f}" y1="{y1:.2f}" x2="{xx + 2:.2f}" y2="{y1:.2f}"/>')
    svg.append(f'<line class="d" x1="{xx:.2f}" y1="{y0:.2f}" x2="{xx:.2f}" y2="{y1:.2f}" marker-start="url(#a)" marker-end="url(#a)"/>')
    svg.append(f'<text class="t" x="{xx + 1.5:.2f}" y="{(y0 + y1) / 2:.2f}" transform="rotate(-90 {xx + 1.5:.2f} {(y0 + y1) / 2:.2f})" text-anchor="middle">{text}</text>')


def sheet(shape, title, out_svg, out_dxf=None, size="A3", info=None, bom=None, fast=False, gdt=None):
    """one sheet for one shape. Returns {views, size_mm, holes}."""
    from build123d import Compound
    if not hasattr(shape, "project_to_viewport"):           # a generic Shape from a STEP read
        shape = Compound(shape.wrapped)
    W, H = SHEET[size]
    m = 12.0
    bb = shape.bounding_box()
    sx, sy, sz = bb.size.X, bb.size.Y, bb.size.Z
    proj = {}
    for v in ("front", "top", "right", "iso"):
        vis, hid = _project(shape, v, fast)
        proj[v] = (_polys(vis), _polys(hid))
    # third angle layout: top above front, right beside front; iso in the free corner
    gap = 30.0
    extent = {v: _bounds(proj[v][0] + proj[v][1]) for v in proj}
    wf, hf = extent["front"][2] - extent["front"][0], extent["front"][3] - extent["front"][1]
    wt, ht = extent["top"][2] - extent["top"][0], extent["top"][3] - extent["top"][1]
    wr, hr = extent["right"][2] - extent["right"][0], extent["right"][3] - extent["right"][1]
    area_w, area_h = W - 2 * m - 20, H - 2 * m - 50          # room under the title block, margin for dimensions
    s = min(area_w / max(wf + wr + gap * 1.5, 1e-6), area_h / max(hf + ht + gap * 1.5, 1e-6))
    s = _nice_scale(s)
    ox, oy = m + 12, m + 8                                   # top-left of the drawing area
    pos = {"top": (ox, oy), "front": (ox, oy + ht * s + gap), "right": (ox + wf * s + gap, oy + ht * s + gap)}
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{H}mm" viewBox="0 0 {W} {H}">',
           '<style>.v{stroke:#e8e8e8;stroke-width:.35;fill:none}.h{stroke:#8a8a8a;stroke-width:.2;fill:none;stroke-dasharray:2 1.2}'
           '.d{stroke:#6fd0c7;stroke-width:.18;fill:none}.t{font:3px monospace;fill:#6fd0c7}.k{font:3.2px monospace;fill:#e8e8e8}'
           '.w{font:3.2px monospace;fill:#ffb347}.b{stroke:#e8e8e8;stroke-width:.3;fill:none}</style>',
           '<defs><marker id="a" viewBox="0 0 6 4" refX="3" refY="2" markerWidth="4" markerHeight="3" orient="auto-start-reverse">'
           '<path d="M0 0L6 2L0 4z" fill="#6fd0c7"/></marker></defs>',
           f'<rect width="{W}" height="{H}" fill="#000"/>', f'<rect class="b" x="{m}" y="{m}" width="{W - 2 * m}" height="{H - 2 * m}"/>']
    dxf_lines = {"VISIBLE": [], "HIDDEN": []}

    def place(view, px, py):
        b = extent[view]
        vis, hid = proj[view]
        fx = lambda p: (px + (p[0] - b[0]) * s, py + (b[3] - p[1]) * s)
        for cls, pls in (("v", vis), ("h", hid)):
            for pl in pls:
                pts = [fx(p) for p in pl]
                svg.append(f'<polyline class="{cls}" points="' + " ".join(f"{x:.2f},{y:.2f}" for x, y in pts) + '"/>')
                dxf_lines["VISIBLE" if cls == "v" else "HIDDEN"].append([(x, H - y) for x, y in pts])
        return fx, b

    fxF, bF = place("front", *pos["front"])
    fxT, bT = place("top", *pos["top"])
    fxR, bR = place("right", *pos["right"])
    lab = lambda x, y, t: svg.append(f'<text class="k" x="{x:.2f}" y="{y:.2f}">{t}</text>')
    lab(pos["front"][0], pos["front"][1] - 3, "FRONT")
    lab(pos["top"][0], pos["top"][1] - 3, "TOP")
    lab(pos["right"][0], pos["right"][1] - 3, "RIGHT")
    # overall dimensions (nominal, tolerance TBD)
    fx0, fy1 = pos["front"][0], pos["front"][1] + hf * s
    tag = " (ISO 2768-m)" if gdt else " (TBD)"
    _dim_h(svg, fx0, fx0 + wf * s, fy1, f"{sx:.2f}{_tol(sx)}{tag}")
    _dim_v(svg, pos["front"][1], pos["front"][1] + hf * s, fx0 + wf * s, f"{sz:.2f}{_tol(sz)}{tag}", off=7)
    _dim_v(svg, pos["top"][1], pos["top"][1] + ht * s, pos["top"][0] + wt * s, f"{sy:.2f}{_tol(sy)}{tag}", off=7)
    gd = None
    if gdt:
        gd = _gdt_annotate(svg, gdt, shape, bb, s, pos, extent, (wf, hf, wt, ht), (fxF, fxT))
    # isometric in the top-right free corner, scaled to fit
    vis, hid = proj["iso"]
    bi = extent["iso"]
    wi, hi = bi[2] - bi[0], bi[3] - bi[1]
    ix0, iy0 = ox + wf * s + gap, oy
    si = min((W - m - ix0 - 10) / max(wi, 1e-6), (ht * s + gap - 8) / max(hi, 1e-6), s * 1.2)
    for cls, pls in (("v", vis), ("h", hid)):
        for pl in pls:
            pts = [(ix0 + (p[0] - bi[0]) * si, iy0 + (bi[3] - p[1]) * si) for p in pl]
            svg.append(f'<polyline class="{cls}" points="' + " ".join(f"{x:.2f},{y:.2f}" for x, y in pts) + '"/>')
            dxf_lines["VISIBLE" if cls == "v" else "HIDDEN"].append([(x, H - y) for x, y in pts])
    lab(ix0, iy0 - 3 + 2, "ISO")
    # hole table
    hs = holes(shape)
    ty = H - m - 44
    tx = W - m - 118
    svg.append(f'<text class="k" x="{tx}" y="{ty - 3}">HOLES AND BOSSES (' + ('framed: see notes' if gdt else 'nominal, tolerance TBD') + ')</text>')
    for i, h in enumerate(hs[:9]):
        svg.append(f'<text class="t" x="{tx}" y="{ty + 3.4 * i:.1f}">{i + 1}  {h["kind"]:<4} dia {h["d"]:.2f}{_tol(h["d"])}  len {h["len"]:.2f}  at {h["at"][0]:.1f},{h["at"][1]:.1f},{h["at"][2]:.1f}</text>')
    if len(hs) > 9:
        svg.append(f'<text class="t" x="{tx}" y="{ty + 3.4 * 9:.1f}">... {len(hs) - 9} more in the sidecar JSON</text>')
    # title block + warning
    svg.append(f'<text class="k" x="{m + 4}" y="{H - m - 18}">{_esc(title)}   scale {_scale_txt(s)}   units mm   third angle   sheet {size}</text>')
    if info:
        svg.append(f'<text class="t" x="{m + 4}" y="{H - m - 13}">{_esc(info)}</text>')
    n1, n2 = NOTE.split("+- VALUES")
    if gdt:
        svg.append(f'<text class="w" x="{m + 4}" y="{H - m - 7.5}">DATUMS, TOLERANCES AND GD&amp;T ARE THE DESIGN INTENT STATED IN THE JOB FILE (ASME Y14.5 SYMBOLS). NOT ENGINEER-REVIEWED. NOT A RELEASED DRAWING.</text>')
        svg.append(f'<text class="w" x="{m + 4}" y="{H - m - 3}">DIMENSIONS WITHOUT A STATED TOLERANCE KEEP THE ISO 2768-m GENERAL TOLERANCE AS A DEFAULT, NOT ENGINEER-SET.</text>')
    else:
        svg.append(f'<text class="w" x="{m + 4}" y="{H - m - 7.5}">{n1.strip()}</text>')
        svg.append(f'<text class="w" x="{m + 4}" y="{H - m - 3}">+- VALUES{n2}</text>')
    svg.append("</svg>")
    os.makedirs(os.path.dirname(os.path.abspath(out_svg)), exist_ok=True)
    open(out_svg, "w").write("\n".join(svg))
    if out_dxf:
        import ezdxf
        doc = ezdxf.new("R2010")
        doc.units = ezdxf.units.MM              # paper millimetres: the sheet is W x H, the part is drawn at the stated scale
        doc.layers.add("VISIBLE", color=7)
        doc.layers.add("HIDDEN", color=8, linetype="DASHED") if "DASHED" in doc.linetypes else doc.layers.add("HIDDEN", color=8)
        doc.layers.add("NOTE", color=2)
        msp = doc.modelspace()
        for layer, pls in dxf_lines.items():
            for pl in pls:
                msp.add_lwpolyline(pl, dxfattribs={"layer": layer})
        msp.add_text(NOTE, dxfattribs={"layer": "NOTE", "height": 3.0}).set_placement((m + 4, m + 4))
        msp.add_text(f"{title}   SCALE {_scale_txt(s)} (PAPER MM, SHEET {size}): DO NOT MEASURE OR CUT FROM THIS FILE WITHOUT SCALING IT BACK", dxfattribs={"layer": "NOTE", "height": 3.0}).set_placement((m + 4, m + 9))
        doc.saveas(out_dxf)
    return {"size_mm": [round(sx, 3), round(sy, 3), round(sz, 3)], "scale": _scale_txt(s), "holes": hs, **({"gdt": gd} if gd else {})}


_FACE = {"-x": ("front", "v", 0), "+x": ("front", "v", 1), "-z": ("front", "h", 0), "+z": ("front", "h", 1), "-y": ("top", "h", 0), "+y": ("top", "h", 1)}


def _fcf(svg, x, y, symbol, cells, h=5.0):
    """feature control frame: a symbol cell then text cells, drawn at (x, y) (top-left). Returns its right edge x."""
    cw = lambda t: max(6.0, 2.1 * len(t) + 3)
    x0 = x
    svg.append(f'<rect class="b" x="{x:.2f}" y="{y:.2f}" width="{h:.2f}" height="{h:.2f}"/>')
    cx, cy = x + h / 2, y + h / 2
    if symbol == "position":
        svg.append(f'<circle class="b" cx="{cx:.2f}" cy="{cy:.2f}" r="1.5"/><line class="b" x1="{cx - 2.4:.2f}" y1="{cy:.2f}" x2="{cx + 2.4:.2f}" y2="{cy:.2f}"/><line class="b" x1="{cx:.2f}" y1="{cy - 2.4:.2f}" x2="{cx:.2f}" y2="{cy + 2.4:.2f}"/>')
    elif symbol == "flatness":
        svg.append(f'<polygon class="b" points="{cx - 2.2:.2f},{cy + 1.1:.2f} {cx - 0.8:.2f},{cy - 1.1:.2f} {cx + 2.2:.2f},{cy - 1.1:.2f} {cx + 0.8:.2f},{cy + 1.1:.2f}"/>')
    elif symbol == "parallelism":
        svg.append(f'<line class="b" x1="{cx - 1.6:.2f}" y1="{cy + 1.8:.2f}" x2="{cx - 0.2:.2f}" y2="{cy - 1.8:.2f}"/><line class="b" x1="{cx + 0.2:.2f}" y1="{cy + 1.8:.2f}" x2="{cx + 1.6:.2f}" y2="{cy - 1.8:.2f}"/>')
    x += h
    for t in cells:
        w = cw(t)
        svg.append(f'<rect class="b" x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}"/><text class="k" x="{x + w / 2:.2f}" y="{y + h * 0.72:.2f}" text-anchor="middle">{_esc(t)}</text>')
        x += w
    return x


def _datum_flag(svg, x, y, label, dx, dy):
    """datum feature symbol: a filled triangle on the edge at (x, y) and a framed letter pushed out by (dx, dy)"""
    ex, ey = x + dx, y + dy
    svg.append(f'<line class="b" x1="{x:.2f}" y1="{y:.2f}" x2="{ex:.2f}" y2="{ey:.2f}"/>')
    ux, uy = (dx, dy) if (dx or dy) else (0, 1)
    n = math.hypot(ux, uy) or 1
    ux, uy = ux / n, uy / n
    px, py = -uy, ux
    svg.append(f'<polygon points="{x:.2f},{y:.2f} {x + ux * 2.6 + px * 1.6:.2f},{y + uy * 2.6 + py * 1.6:.2f} {x + ux * 2.6 - px * 1.6:.2f},{y + uy * 2.6 - py * 1.6:.2f}" fill="#e8e8e8"/>')
    svg.append(f'<rect class="b" x="{ex - 2.6:.2f}" y="{ey - 2.6 + (3.4 if dy > 0 else (-3.4 if dy < 0 else 0)):.2f}" width="5.2" height="5.2"/>'
               f'<text class="k" x="{ex:.2f}" y="{ey + 1.2 + (3.4 if dy > 0 else (-3.4 if dy < 0 else 0)):.2f}" text-anchor="middle">{_esc(label)}</text>')


def _zone(x):
    return f"{x:.2f}" if abs(round(x, 2) - x) < 1e-9 else f"{x:g}"          # 0.005 used to be drawn as 0.01


def _gdt_sane(g):
    """refuse a tolerance that cannot mean anything: a face that is not one of the six, a zone of zero or less, limits the wrong way round, a modifier that is none"""
    from ..core.jobs import BadJob

    def zone(x, what, zero_ok=False):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not (math.isfinite(x) and (x > 0 or zero_ok and x == 0)):
            raise BadJob(f"gdt: {what} must be a number above zero, got {x!r}" + ("" if zero_ok else " (a zero position zone needs modifier MMC or LMC)" if "position" in what else ""))
    for what, face in [*((f"datum {k}", v) for k, v in g.get("datums", {}).items()), *(("a face callout", s.get("face")) for s in g.get("faces", []))]:
        if face not in _FACE:
            raise BadJob(f"gdt: {what} is on face {face!r}; the faces are {', '.join(_FACE)}")
    for s in g.get("holes", []):
        odd = sorted(k for k in s if k not in ("d_min", "d_max", "size_tol", "modifier", "position", "datums", "note") and not k.startswith("_"))
        if odd:
            raise BadJob(f"gdt: a hole callout has {odd}, which nothing reads")
        mod = s.get("modifier", "RFS")
        if mod not in ("MMC", "LMC", "RFS"):
            raise BadJob(f"gdt: modifier {mod!r} is none of MMC, LMC, RFS")
        zone(s.get("position"), "the position zone", zero_ok=mod != "RFS")
        st = s.get("size_tol", [0.0, 0.0])
        if not isinstance(st, (list, tuple)) or len(st) != 2 or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in st) or st[0] > st[1]:
            raise BadJob(f"gdt: size_tol is [lower, upper] with the lower one first, got {st!r}")
    for s in g.get("faces", []):
        for k in ("flatness", "parallelism"):
            if k in s:
                zone(s[k], f"{k} of face {s['face']}")
        if "parallelism" in s and "datum" not in s:
            raise BadJob(f"gdt: parallelism of face {s['face']} needs a datum")


def _gdt_annotate(svg, g, shape, bb, s, pos, extent, wh, fxs):
    """datum symbols on the view edges, feature control frames for holes and faces, with leaders to the holes. g:
    {"datums": {"A": "-z", "B": "-x", "C": "-y"},
     "holes": [{"d_min", "d_max", "size_tol": [lo, hi], "modifier": "MMC"|"RFS"|"LMC", "position": zone, "datums": ["A","B","C"]}],
     "faces": [{"face": "-z", "flatness": 0.05} | {"face": "+z", "parallelism": 0.1, "datum": "A"}]}"""
    from ..core.jobs import BadJob
    wf, hf, wt, ht = wh
    fxF, fxT = fxs
    odd = sorted(set(g) - {"datums", "holes", "faces", "note"})
    if odd:
        raise BadJob(f"gdt: {odd} is not read; a block has datums, holes and faces")
    for spec in [*g.get("holes", []), *g.get("faces", [])]:
        for lab in [*spec.get("datums", []), *([spec["datum"]] if "datum" in spec else [])]:
            if lab not in g.get("datums", {}):
                raise BadJob(f"gdt: a callout refers to datum {lab!r}, which the drawing does not define (it has {sorted(g.get('datums', {}))})")
    _gdt_sane(g)
    placed = {}
    for lab, face in g.get("datums", {}).items():
        view, kind, hi = _FACE[face]
        if view == "front":
            x0, y0 = pos["front"]
            if kind == "v":
                x = x0 + (wf * s if hi else 0.0)
                _datum_flag(svg, x, y0 + hf * s * 0.55, lab, 9 if hi else -9, 0)
            else:
                y = y0 + (0.0 if hi else hf * s)
                _datum_flag(svg, x0 + wf * s * 0.3, y, lab, 0, -9 if hi else 9)
        else:
            x0, y0 = pos["top"]
            y = y0 + (0.0 if hi else ht * s)
            _datum_flag(svg, x0 + wt * s * 0.3, y, lab, 0, -9 if hi else 9)
        placed[lab] = face
    out = {"datums": placed, "frames": []}
    hs = [h for h in holes(shape) if h["kind"] == "hole"]
    ty = pos["front"][1] + hf * s + 34
    tx = pos["front"][0] + 10
    row = 0
    for spec in g.get("holes", []):
        sel = [h for h in hs if spec.get("d_min", 0) <= h["d"] <= spec.get("d_max", 1e9)]
        rng = f"d {spec.get('d_min', 0):g} to {spec.get('d_max', 1e9):g} mm"
        if not sel:
            raise BadJob(f"gdt: no hole of {rng} on this part (it has {sorted({h['d'] for h in hs})}): the position tolerance would be missing from the sheet")
        if max(h["d"] for h in sel) - min(h["d"] for h in sel) > 1e-3:
            raise BadJob(f"gdt: {rng} catches holes of different size {sorted({h['d'] for h in sel})}: one callout states one diameter, give each size its own row")
        lo, hi_ = spec.get("size_tol", [0.0, 0.0])
        d0 = sel[0]["d"]
        mod = spec.get("modifier", "RFS")
        cells = [f"⌀{_zone(spec['position'])}" + (" M" if mod == "MMC" else (" L" if mod == "LMC" else ""))] + list(spec.get("datums", []))
        txt = f"{len(sel)}x ⌀{d0:.2f} +{hi_:.2f}/{lo:+.2f}" if (lo or hi_) else f"{len(sel)}x ⌀{d0:.2f}"
        y = ty + 12 * row
        svg.append(f'<text class="t" x="{tx:.2f}" y="{y - 1.2:.2f}">{_esc(txt)}</text>')
        _fcf(svg, tx, y, "position", cells)
        for h in sel[:1]:                      # one leader per group; the 'nX' in the note says how many
            ax = [abs(c) for c in h["axis"]]
            if ax[2] > 0.9:
                px, py = fxT((h["at"][0], h["at"][1]))
            elif ax[1] > 0.9:
                px, py = fxF((h["at"][0], h["at"][2]))
            else:
                continue
            svg.append(f'<line class="d" x1="{tx:.2f}" y1="{y + 2.5:.2f}" x2="{px:.2f}" y2="{py:.2f}"/><circle class="d" cx="{px:.2f}" cy="{py:.2f}" r="0.8"/>')
        out["frames"].append({"feature": f"{len(sel)} holes d={d0}", "symbol": "position", "zone": spec["position"], "modifier": mod, "datums": spec.get("datums", []), "size_tol": [lo, hi_]})
        row += 1
    for spec in g.get("faces", []):
        view, kind, hi = _FACE[spec["face"]]
        y = ty + 12 * row
        sym = "flatness" if "flatness" in spec else "parallelism"
        if sym not in spec:
            raise BadJob(f"gdt: face {spec['face']}: only flatness and parallelism can be drawn, got {sorted(set(spec) - {'face', 'datum'})}")
        cells = [_zone(spec[sym])] + ([spec["datum"]] if sym == "parallelism" else [])
        svg.append(f'<text class="t" x="{tx:.2f}" y="{y - 1.2:.2f}">face {spec["face"]}</text>')
        _fcf(svg, tx, y, sym, cells)
        if view == "front":
            x0, y0 = pos["front"]
            ex = x0 + (wf * s if hi else 0.0) if kind == "v" else x0 + wf * s * 0.7
            ey = y0 + hf * s * 0.4 if kind == "v" else y0 + (0.0 if hi else hf * s)
        else:
            x0, y0 = pos["top"]
            ex, ey = x0 + wt * s * 0.7, y0 + (0.0 if hi else ht * s)
        svg.append(f'<line class="d" x1="{tx:.2f}" y1="{y + 2.5:.2f}" x2="{ex:.2f}" y2="{ey:.2f}" marker-end="url(#a)"/>')
        out["frames"].append({"feature": f"face {spec['face']}", "symbol": sym, "zone": spec[sym], "datum": spec.get("datum")})
        row += 1
    return out


def _nice_scale(s):
    """round the drawing scale down to a standard ratio (1:1, 1:2, 1:5, 1:10 ... or 2:1, 5:1)"""
    std = [50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100, 1 / 200, 1 / 500]
    for r in std:
        if r <= s:
            return r
    return std[-1]


def _scale_txt(s):
    return f"{s:g}:1" if s >= 1 else f"1:{round(1 / s):g}"


def _esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;")
