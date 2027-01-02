"""phlasma cad buildable: will a shop accept these files, and will the parts survive? Run it on the files that get sent out
(not on the model they came from). The rules are data (buildable_rules.json); each one is there because a real quote or a
person's eye caught the mistake (see LESSONS.md).

job: {"flat": [{"file": "a.dxf", "material": "6061", "stock_in": 0.25, "qty": 1, "step": "a.step" (optional)}],
      "machined": [{"file": "b.step", "material": "6061"}]}
"""
import json
import math
import os

import numpy as np

from .drive import motor_margin

RULES = os.path.join(os.path.dirname(__file__), "buildable_rules.json")


def load_rules(path=RULES):
    with open(path) as f:
        return json.load(f)


UNIT_MM = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 8: 2.54e-5, 9: 0.0254, 10: 914.4, 13: 0.001, 14: 100.0}      # $INSUNITS codes of the DXF reference
NOT_CUT = ("BEND", "FOLD", "NOTE", "LABEL", "TEXT", "DIM", "CENTER", "HIDDEN", "SHEET", "ENGRAVE", "ETCH", "DEFPOINTS")      # layer names that start like this are never cut


def _entities(layout):
    for e in layout:
        if e.dxftype() == "INSERT":
            yield from _entities(e.virtual_entities())
        else:
            yield e


def read_cut_dxf(path, tol=0.005, join=0.01):
    """the parts in a cut file, in mm: {"parts": [Polygon with holes], "problems": [...], "insunits", "unit_mm"}. Arcs, bulges, ellipses, splines and blocks are
    read; loose lines and arcs are chained end to end (within `join` mm). A contour that does not close, crosses itself or another one, or lies on
    top of a copy of itself is named in problems: a cutter would leave metal, or cut it twice. Metres ($INSUNITS 6, what ezdxf writes when nobody set the
    units) are reported and read as mm; no units at all is read as mm."""
    import ezdxf
    from ezdxf import path as ezpath
    from scipy.spatial import cKDTree
    from shapely.geometry import Polygon
    doc = ezdxf.readfile(path)
    code = int(doc.header.get("$INSUNITS", 0))
    k, problems = UNIT_MM.get(code, 1.0), []
    if code not in UNIT_MM and code != 0:
        problems.append(f"the DXF declares {'metres' if code == 6 else f'unit code {code}'} ($INSUNITS {code}): a shop opens it at that size; set millimetres (4) or inches (1)")
    rings, loose = [], []
    for e in _entities(doc.modelspace()):
        if e.dxf.layer.upper().startswith(NOT_CUT):
            continue
        try:
            p = ezpath.make_path(e)
        except TypeError:                      # text, dimensions, points, hatches: nothing to cut
            continue
        for q in p.sub_paths() if p.has_sub_paths else [p]:
            pts = [(v.x * k, v.y * k) for v in q.flattening(tol / k)]
            if len(pts) < 2:
                continue
            (rings if len(pts) > 3 and math.dist(pts[0], pts[-1]) <= join else loose).append(pts)
    if loose:                                  # chain the loose pieces through shared end points
        ends = np.array([q for p in loose for q in (p[0], p[-1])])
        node = list(range(len(ends)))

        def find(a):
            while node[a] != a:
                node[a] = node[node[a]]
                a = node[a]
            return a
        for a, b in cKDTree(ends).query_pairs(join):
            node[find(a)] = find(b)
        at = {}
        for i in range(len(ends)):
            at.setdefault(find(i), []).append(i)
        left = set(range(len(loose)))
        for v in at.values():
            if len(v) != 2:
                x, y = ends[v[0]]
                problems.append(f"open contour: a line ends at {x:.2f}, {y:.2f}" if len(v) == 1 else f"{len(v)} lines meet at {x:.2f}, {y:.2f}: the contour branches")
        while left:
            i = left.pop()
            pts, tail, start = list(loose[i]), find(2 * i + 1), find(2 * i)
            while tail != start:
                nxt = [q for q in at[tail] if q // 2 in left]
                if not nxt:
                    break
                q = nxt[0]
                left.discard(q // 2)
                seg = loose[q // 2]
                pts += (seg if q % 2 == 0 else seg[::-1])[1:]
                tail = find(q ^ 1)
            if tail == start and len(pts) > 3:
                rings.append(pts)
    polys = []
    for pts in rings:
        g = Polygon(pts[:-1])
        if not g.is_valid:
            x, y = pts[0]
            problems.append(f"the contour through {x:.2f}, {y:.2f} crosses itself")
            continue
        if any(abs(g.area - o.area) < 1e-3 * g.area and g.symmetric_difference(o).area < 1e-3 * g.area for o in polys):
            problems.append(f"the contour round {g.centroid.x:.2f}, {g.centroid.y:.2f} is there twice: it would be cut twice")
            continue
        polys.append(g)
    polys.sort(key=lambda g: -g.area)
    for i, g in enumerate(polys):
        for o in polys[:i]:
            if g.boundary.intersects(o.boundary):
                problems.append(f"contours round {g.centroid.x:.2f}, {g.centroid.y:.2f} and {o.centroid.x:.2f}, {o.centroid.y:.2f} cross or touch")
    depth = [sum(o.contains(g.representative_point()) for o in polys[:i]) for i, g in enumerate(polys)]
    parts = []
    for i, g in enumerate(polys):
        if depth[i] % 2 == 0:
            parts.append(Polygon(g.exterior, [o.exterior for n, o in enumerate(polys) if depth[n] == depth[i] + 1 and g.contains(o)]))
    if not parts:
        problems.append("no closed cut loop in the DXF")
    return {"parts": parts, "problems": problems, "insunits": code, "unit_mm": k}


def dxf_outline(path):
    """the largest part of a DXF as one polygon with its holes, in mm (None if nothing closes). Problems are not raised here: check_flat reports them."""
    parts = read_cut_dxf(path)["parts"]
    return parts[0] if parts else None


def thinnest_web(poly, thickness):
    """smallest wall between any two cut edges, in mm (the inward-ray method of the assembly layer)."""
    import trimesh
    from .mech import _web_2d
    return _web_2d(trimesh.creation.extrude_polygon(poly, thickness))[0]


def section_areas(step, fracs=(0.08, 0.5, 0.92)):
    """(thickness, areas of slices through it) of a flat part's STEP: a laser or waterjet part has equal areas."""
    from build123d import Box, Plane, import_step
    s = import_step(step)
    bb = s.bounding_box()
    size = (bb.size.X, bb.size.Y, bb.size.Z)
    i = int(np.argmin(size))
    c = bb.center()
    lo = (bb.min.X, bb.min.Y, bb.min.Z)[i]
    areas = []
    for f in fracs:
        o = [c.X, c.Y, c.Z]
        o[i] = lo + f * size[i]
        n = [0, 0, 0]
        n[i] = 1
        pl = Plane(origin=tuple(o), x_dir=(0, 1, 0) if i == 0 else (1, 0, 0), z_dir=tuple(n))
        areas.append((s & (pl * Box(5000, 5000, 0.01))).volume / 0.01)
    return float(size[i]), areas


def hole_width(ring):
    """narrowest width of one hole (diameter of a round hole, width of a slot, straight or curved), mm."""
    from shapely import maximum_inscribed_circle
    from shapely.geometry import Polygon
    g = Polygon(ring)
    if 4 * math.pi * g.area / g.length ** 2 > 0.999:          # round: the flattened points lie on the circle, so across them is the true diameter (the box and the inscribed circle read a 1/4 in hole as 6.34)
        c = np.asarray(ring.coords if hasattr(ring, "coords") else ring)[:-1, :2]
        return 2 * float(np.hypot(*(c - c.mean(0)).T).max())
    xs = list(g.minimum_rotated_rectangle.exterior.coords)
    sides = [math.dist(xs[i], xs[i + 1]) for i in range(2)]
    # a curved slot has a wide bounding rectangle: the largest circle that fits in it is the cut's true width. 0.01: flattened arcs lie inside the true hole
    return min(*sides, 2 * maximum_inscribed_circle(g, tolerance=1e-3).length + 0.01)


def narrow_cuts(poly, kerf):
    """places where a cut runs into a crack narrower than `kerf`: [(width, length, (x, y))], longest first. A laser beam of that width cannot follow both sides,
    so the metal beside it is burnt away or the crack never opens. The sharp corner of a wide cut does not count, only a crack at least twice as long as the kerf."""
    import math
    gap = poly.buffer(kerf / 2, 32).buffer(-kerf / 2, 32).difference(poly)
    out = []
    for g in getattr(gap, "geoms", [gap]):
        if g.is_empty or g.buffer(-0.01).is_empty:            # only the facets of an arc
            continue
        xs = list(g.minimum_rotated_rectangle.exterior.coords)
        a, b = sorted(math.dist(xs[i], xs[i + 1]) for i in range(2))
        if b > 2 * kerf:
            out.append((a, b, (g.centroid.x, g.centroid.y)))
    return sorted(out, key=lambda r: -r[1])


def _row(table, mat, inch):
    """the last [stock, long, short] row at or below this stock thickness, or None"""
    rows = [r for r in (table or {}).get(mat, []) if r[0] <= inch + 0.002]
    return rows[-1][1:] if rows else None


def _vendor(item, known, bad):
    v = item.get("vendor")
    if v and not any(str(v).lower() in k.lower() for k in known):
        bad.append(f"no rules for vendor {v!r} (known: {', '.join(known)}): cannot be checked")


def check_flat(item, rules, base="."):
    r, bad, warn = rules["sheet"], [], []
    f = os.path.join(base, item["file"])
    mat, inch = item["material"], float(item["stock_in"])
    t = inch * 25.4
    stock = r["stock_in"].get(mat)
    if stock is None:
        bad.append(f"no stock list for material {mat!r} (known: {', '.join(r['stock_in'])}): cannot be checked")
    elif not any(abs(inch - s) < 0.002 for s in stock):
        bad.append(f"{mat} is not stocked at {inch} in (stocked: {stock})")
    _vendor(item, [r.get("vendor", "SendCutSend")], bad)
    cut = read_cut_dxf(f)
    bad += cut["problems"]
    parts = cut["parts"]
    if not parts:
        return {"pass": False, "problems": bad, "warnings": warn}
    if cut["insunits"] == 0:
        warn.append("the DXF states no units ($INSUNITS 0): read as mm, say so when you upload it")
    if len(parts) > 1:
        warn.append(f"{len(parts)} separate parts in one file: each was checked, a shop may want one file per part")
    need = max(r["web_floor_mm"], r["web_frac_of_thickness"] * t)
    hmin = r["min_hole_frac_of_thickness"] * t
    web = 1e9
    for poly in parts:
        x0, y0, x1, y1 = poly.bounds
        if max(x1 - x0, y1 - y0) < r["small_part_unit_guess_mm"]:
            warn.append("small part: the vendor may read the file as inches, check the units after upload")
        rect = list(poly.minimum_rotated_rectangle.exterior.coords)
        box = sorted((float(np.hypot(*np.subtract(rect[i + 1], rect[i]))) / 25.4 for i in range(2)), reverse=True)
        size = f"{box[0]:.2f} x {box[1]:.2f} in"
        lim = _row(r.get("max_part_in"), mat, inch)
        if lim and (box[0] > lim[0] + 0.005 or box[1] > lim[1] + 0.005):
            bad.append(f"part is {size}: larger than the vendor's largest {mat} part, {lim[0]} x {lim[1]} in")
        else:
            lim = _row(r.get("instant_part_in"), mat, inch)
            if lim and (box[0] > lim[0] + 0.005 or box[1] > lim[1] + 0.005):
                warn.append(f"part is {size}: over the instant-quote size {lim[0]} x {lim[1]} in, needs a custom quote")
        lim = _row(r.get("min_part_in"), mat, inch)
        if lim and (box[0] < lim[0] - 0.005 or box[1] < lim[1] - 0.005):
            bad.append(f"part is {size}: smaller than the vendor's smallest {mat} part at {inch} in, {lim[0]} x {lim[1]} in")
        w = thinnest_web(poly, t)
        web = min(web, w)
        if w < need - 1e-3:
            bad.append(f"thinnest wall {w:.2f} mm, needs {need:.2f} mm in {t:.2f} mm stock")
        thin = narrow_cuts(poly, r.get("kerf_mm", 0.5))
        if thin:
            bad.append(f"{len(thin)} crack(s) narrower than the laser's {r.get('kerf_mm', 0.5)} mm cut, the longest {thin[0][1]:.1f} mm at ({thin[0][2][0]:.1f}, {thin[0][2][1]:.1f}): widen or close")
        ws = [hole_width(h) for h in poly.interiors]
        small = [x for x in ws if x < hmin - 1e-3]
        if small:
            bad.append(f"{len(small)} hole(s) narrower than {hmin:.2f} mm (smallest {min(small):.2f} mm) in {t:.2f} mm stock: "
                       "the vendor's minimum laser hole is the stock thickness; drill or tap them after cutting")
    if item.get("step"):
        th, areas = section_areas(os.path.join(base, item["step"]))
        if abs(th - t) > r["thickness_tol_mm"]:
            bad.append(f"model is {th:.2f} mm thick, stock is {t:.2f} mm: the stack-up will be wrong")
        elif max(areas) - min(areas) <= r["section_area_tol_mm2"]:
            a = sum(p.area for p in parts)
            if abs(a - areas[1]) > r["section_area_tol_mm2"]:
                bad.append(f"the DXF cuts {a:.1f} mm2 of plate, the STEP is {areas[1]:.1f} mm2: they are not the same part (a hole or a side differs)")
        if max(areas) - min(areas) > r["section_area_tol_mm2"]:
            bad.append("cross-section changes through the thickness (counterbore, pocket or seat): machine it, do not laser it")
    else:
        warn.append("no STEP given: thickness and counterbores not checked")
    return {"pass": not bad, "web_mm": round(web, 2) if web < 1e8 else None, "need_mm": round(need, 2), "problems": bad, "warnings": warn}


def sharp_inside_corners(solid, reach=12):
    """[(edge length mm, blind, [x, y, z])] of straight inside corners between two flat walls that no end mill, ball or T-slot cutter leaves sharp. At an inside corner of walls A and B a round
    cutter leaves no radius only when its axis stands on A or on B. So from points in front of A and B, stepping away from the corner, a straight line along A's or B's normal (either way)
    must reach free space; where every one meets metal the tool can only come in along the corner itself and leaves its own radius there. `blind`: one end of the corner is closed."""
    from build123d import GeomType, Vector
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopAbs import TopAbs_IN
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    size = solid.bounding_box().diagonal
    cls, ray = BRepClass3d_SolidClassifier(solid.wrapped), IntCurvesFace_ShapeIntersector()
    ray.Load(solid.wrapped, 1e-6)

    def inside(p):
        cls.Perform(gp_Pnt(*p), 1e-7)
        return cls.State() == TopAbs_IN

    def hit(p, d):
        ray.Perform(gp_Lin(gp_Pnt(*p), gp_Dir(*d)), 0.0, 2 * size)
        return min((ray.WParameter(i) for i in range(1, ray.NbPnt() + 1)), default=None) if ray.IsDone() else None
    faces = {}
    for f in solid.faces():
        if f.geom_type == GeomType.PLANE:
            for e in f.edges():
                if e.geom_type == GeomType.LINE:
                    k = tuple(sorted(tuple(round(c, 4) for c in (v.X, v.Y, v.Z)) for v in e.vertices()))
                    faces.setdefault(k, (e, []))[1].append(f)
    out, eps = [], 1e-3 * max(size, 1.0)
    for e, fs in faces.values():
        if len(fs) != 2:
            continue
        m = np.array(tuple(e @ 0.5))
        nA, nB = (np.array(tuple(f.normal_at(Vector(*m)))) for f in fs)
        if abs(nA @ nB) > 0.9 or not inside(m + eps * (nA - nB)) or not inside(m + eps * (nB - nA)) or inside(m + eps * (nA + nB)):
            continue          # not an inside corner
        free = False
        for along, out_of in ((nB, nA), (nA, nB)):
            d0 = m + eps * (nA + nB)
            room = hit(d0, along) or size
            for s in np.linspace(0.0, 0.999 * room, reach):
                if any(hit(d0 + s * along, k * out_of) is None for k in (1, -1)):
                    free = True
                    break
            if free:
                break
        if not free:
            t = np.array(tuple(e % 0.5))
            ends = [hit(m + eps * (nA + nB), k * t) for k in (1, -1)]
            out.append((e.length, any(x is not None for x in ends), [round(float(c), 2) for c in m]))
    return out


def check_machined(item, rules, base="."):
    from build123d import import_step
    r, bad, warn = rules["machined"], [], []
    s = import_step(os.path.join(base, item["file"]))
    n = len(s.solids())
    if n != 1:
        bad.append(f"{n} solids in one file: a shop quotes one solid per file")
    corners = sharp_inside_corners(s)
    if any(b for _, b, _ in corners):
        bad.append(f"{sum(b for _, b, _ in corners)} sharp inside corner(s) in a blind pocket, first at {next(p for _, b, p in corners if b)}: a round cutter leaves its radius there; draw the radius, or relieve the corner")
    if any(not b for _, b, _ in corners):
        warn.append(f"{sum(not b for _, b, _ in corners)} sharp inside corner(s) in an opening that goes through: needs broaching or wire EDM, not a mill")
    _vendor(item, list(r["vendors"]), bad)
    vendors = [v for v, mats in r["vendors"].items() if item["material"] in mats]
    if not vendors:
        warn.append(f"no known instant-quote vendor machines {item['material']}: needs another shop")
    b = s.bounding_box().size
    dims = sorted((b.X / 25.4, b.Y / 25.4, b.Z / 25.4), reverse=True)
    for v in list(vendors):
        hi, lo = r.get("max_part_in", {}).get(v), r.get("min_part_in", {}).get(v)
        if (hi and any(d > m + 0.005 for d, m in zip(dims, hi))) or (lo and any(d < m - 0.005 for d, m in zip(dims, lo))):
            vendors.remove(v)
            bad.append(f"part is {' x '.join(f'{d:.2f}' for d in dims)} in: {v} machines {' x '.join(map(str, lo))} to {' x '.join(map(str, hi))} in")
    return {"pass": not bad, "vendors": vendors, "problems": bad, "warnings": warn}


def check_drive(d, minimum=2.0):
    """d: name, holding_nm (at the output, at rated current), rated_a, run_a, need_nm, optional derate."""
    try:
        m = motor_margin(d["holding_nm"], d["rated_a"], d["run_a"], d["need_nm"], d.get("derate", 1.0))
    except Exception as e:  # a drive with missing numbers has not been checked
        return {"pass": False, "problems": [repr(e)], "warnings": []}
    bad = [] if m >= minimum else [f"motor has {m:.2f} x the torque it needs, wants {minimum:g} x"]
    return {"pass": not bad, "problems": bad, "warnings": [], "margin": round(m, 2)}


def _free(d, name):
    """name, or "name (2)" if the job lists it again: a second row never replaces the first one's verdict"""
    n, k = name, 2
    while n in d:
        n, k = f"{name} ({k})", k + 1
    return n


def check(job, rules=None, base="."):
    rules = rules or load_rules()
    rep = {"flat": {}, "machined": {}, "drives": {}}
    for kind, key in (("flat", "file"), ("machined", "file"), ("drives", "name")):
        for i, it in enumerate(job.get(kind, [])):
            if not isinstance(it, dict) or not isinstance(it.get(key), str):
                from ..core.jobs import BadJob
                raise BadJob(f"buildable: {kind} [{i}] has no {key!r}")
    for kind, fn in (("flat", check_flat), ("machined", check_machined)):
        for it in job.get(kind, []):
            try:
                v = fn(it, rules, base)
            except Exception as e:  # a file that cannot be checked is not buildable
                v = {"pass": False, "problems": [repr(e)], "warnings": []}
            rep[kind][_free(rep[kind], it["file"])] = v
    for d in job.get("drives", []):                # every motor, torque-checked on every run
        rep["drives"][_free(rep["drives"], d["name"])] = check_drive(d)
    all_ = [kv for k in ("flat", "machined", "drives") for kv in rep[k].items()]
    rep["failed"] = [n for n, v in all_ if not v["pass"]]
    rep["ready"] = bool(all_) and not rep["failed"]
    return rep
