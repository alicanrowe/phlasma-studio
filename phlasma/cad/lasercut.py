"""Verb `cut_nest`: laser-cut parts with kerf, tab-and-slot joints, and a sheet nest that respects grain. Simulation only; nothing is cut.
Job: {"sheet": {"w_mm", "h_mm", "grain": "x"|"y"|null, "margin_mm"}, "kerf_mm", "gap_mm", "parts": [{"name", "qty", "outline": [[x,y],...] | "dxf": path,
      "holes": [[[x,y],...]], "grain": "along"|"across"|"free", "features": [{"op": "tab"|"slot", ...}]}]}
Algorithms: kerf compensation by mitred polygon offset (outer contour out by kerf/2, holes in by kerf/2: the beam removes kerf/2 each side of the path, so the
PATH sits kerf/2 outside the finished edge); tab and slot sized from material thickness and a stated slip fit; nesting by bottom-left-fill over the allowed rotations
(grain "along" = the part's x axis lies along the sheet grain, so only 0 and 180 degrees; "across" = 90 and 270; "free" = any multiple of 90) with candidate positions
from the corners of placed parts, parts sorted by area. A greedy nest, not an optimum: utilisation and unplaced parts are reported, nothing is claimed about optimality."""
import itertools
import json
import math
import os

from ..core.jobs import BadJob


def load_dxf_polygon(path):
    """outer contour and holes from a DXF made of LINE, LWPOLYLINE, CIRCLE, ARC entities (closed loops)."""
    import ezdxf
    from shapely.geometry import LineString, Point
    from shapely.ops import unary_union, polygonize
    doc = ezdxf.readfile(path)
    lines, circles = [], []
    for e in doc.modelspace():
        t = e.dxftype()
        if t == "LINE":
            lines.append(LineString([(round(e.dxf.start.x, 4), round(e.dxf.start.y, 4)), (round(e.dxf.end.x, 4), round(e.dxf.end.y, 4))]))
        elif t == "LWPOLYLINE":
            pts = [(round(p[0], 4), round(p[1], 4)) for p in e.get_points()]
            if e.closed:
                pts.append(pts[0])
            lines.append(LineString(pts))
        elif t == "CIRCLE":
            circles.append(Point(e.dxf.center.x, e.dxf.center.y).buffer(e.dxf.radius, 64))
        elif t == "ARC":
            a0, a1 = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
            if a1 <= a0:
                a1 += 2 * math.pi
            n = max(8, int((a1 - a0) / math.radians(5)))
            lines.append(LineString([(e.dxf.center.x + e.dxf.radius * math.cos(a0 + (a1 - a0) * i / n), e.dxf.center.y + e.dxf.radius * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]))
    polys = list(polygonize(unary_union(lines))) if lines else []
    if not polys:
        raise BadJob(f"lasercut: no closed outline in {path}")
    outer = max(polys, key=lambda p: p.area)
    holes = [p for p in polys if p is not outer and outer.contains(p)] + [c for c in circles if outer.contains(c)]
    from shapely.geometry import Polygon
    return Polygon(outer.exterior.coords, [h.exterior.coords for h in holes])


def part_polygon(spec, base="."):
    from shapely.geometry import Polygon
    if spec.get("dxf"):
        p = spec["dxf"] if os.path.isabs(spec["dxf"]) else os.path.join(base, spec["dxf"])
        poly = load_dxf_polygon(p)
    else:
        poly = Polygon(spec["outline"], spec.get("holes", []))
    from shapely.geometry import box
    from shapely import affinity
    for f in spec.get("features", []):
        op = f["op"]
        if op in ("tab", "slot"):
            c = f["center"]
            w, l = float(f["width_mm"]), float(f["length_mm"])        # width along the edge, length = how far it sticks out (tab) or goes in (slot)
            r = box(-w / 2, -l / 2, w / 2, l / 2) if op == "slot" else box(-w / 2, 0.0, w / 2, l)
            r = affinity.translate(affinity.rotate(r, float(f.get("angle_deg", 0.0)), origin=(0, 0)), c[0], c[1])
            poly = poly.difference(r) if op == "slot" else poly.union(r)
        else:
            raise BadJob(f"lasercut: unknown feature {op}")
    return poly


def tab_slot_sizes(thickness_mm, kerf_mm, fit="slip", tab_width_mm=10.0):
    """(tab_width, tab_length, slot_width, slot_length) for a plate of the given thickness. The cut path sits kerf/2 outside every finished edge, so a slot is cut smaller
    on the path by the kerf and a tab larger: the designed slot is thickness + clearance and the path slot is thickness + clearance - kerf. clearance: press 0.0, slip 0.1, loose 0.25."""
    clr = {"press": 0.0, "slip": 0.1, "loose": 0.25}[fit]
    return tab_width_mm, thickness_mm, thickness_mm + clr, tab_width_mm + clr


def kerf_path(poly, kerf_mm):
    """the path the laser centre follows: outer contour offset out by kerf/2, holes offset into the hole (hole shrinks on the path), mitred corners"""
    from shapely.geometry import Polygon
    k = kerf_mm / 2.0
    outer = Polygon(poly.exterior).buffer(k, join_style=2, mitre_limit=10.0)
    holes = [Polygon(h).buffer(-k, join_style=2, mitre_limit=10.0) for h in poly.interiors]
    return Polygon(outer.exterior.coords, [h.exterior.coords for h in holes if not h.is_empty])


def _angles(grain, sheet_grain):
    if sheet_grain is None or grain == "free":
        return (0, 90, 180, 270)
    along = (0, 180) if sheet_grain == "x" else (90, 270)          # part x axis along the grain
    across = (90, 270) if sheet_grain == "x" else (0, 180)
    return along if grain == "along" else across


def nest(parts, sheet, kerf_mm, gap_mm):
    """parts: [{"name", "poly" (path polygons, kerf already applied), "grain"}] already expanded by quantity. Returns placements and unplaced."""
    from shapely import affinity
    from shapely.geometry import box
    from shapely.prepared import prep
    W, H, m = float(sheet["w_mm"]), float(sheet["h_mm"]), float(sheet.get("margin_mm", 5.0))
    avail = box(m, m, W - m, H - m)
    pav = prep(avail)
    placed, unplaced = [], []
    for p in sorted(parts, key=lambda q: -q["poly"].area):
        best = None
        for ang in _angles(p.get("grain", "free"), sheet.get("grain")):
            g = affinity.rotate(p["poly"], ang, origin=(0, 0))
            minx, miny, _, _ = g.bounds
            g = affinity.translate(g, -minx, -miny)
            cand = {(m, m)}
            for q in placed:
                x0, y0, x1, y1 = q["geom"].bounds
                cand |= {(x1 + gap_mm, y0), (x0, y1 + gap_mm), (x1 + gap_mm, m), (m, y1 + gap_mm)}
            for (cx, cy) in sorted(cand, key=lambda c: (c[1], c[0])):
                t = affinity.translate(g, cx, cy)
                if not pav.contains(t):
                    continue
                if any(t.intersection(q["geom"]).area > 1e-9 or t.distance(q["geom"]) < gap_mm - 1e-9 for q in placed):
                    continue
                score = (t.bounds[3], t.bounds[2])                 # lowest top edge, then leftmost
                if best is None or score < best[0]:
                    best = (score, t, ang)
                break
        if best is None:
            unplaced.append(p["name"])
        else:
            placed.append({"name": p["name"], "geom": best[1], "angle_deg": best[2]})
    used = sum(q["geom"].area for q in placed)
    return placed, unplaced, used / (W * H)


def cut_nest(job, out, log, **opts):
    from shapely.geometry import box
    base = job.get("_dir", ".")
    sheet = job["sheet"]
    kerf, gap = float(job.get("kerf_mm", 0.2)), float(job.get("gap_mm", 2.0))
    os.makedirs(out, exist_ok=True)
    flat = []
    meta = {}
    for sp in job["parts"]:
        poly = part_polygon(sp, base)
        path = kerf_path(poly, kerf)
        meta[sp["name"]] = {"finished_area_mm2": round(poly.area, 2), "path_area_mm2": round(path.area, 2), "grain": sp.get("grain", "free")}
        for i in range(int(sp.get("qty", 1))):
            flat.append({"name": sp["name"] + (f"_{i + 1}" if int(sp.get("qty", 1)) > 1 else ""), "poly": path, "grain": sp.get("grain", "free"), "base": sp["name"]})
    placed, unplaced, util = nest(flat, sheet, kerf, gap)
    # self-check: inside the sheet, no overlaps, grain-allowed angles
    W, H, mg = float(sheet["w_mm"]), float(sheet["h_mm"]), float(sheet.get("margin_mm", 5.0))
    inside = all(box(mg - 1e-6, mg - 1e-6, W - mg + 1e-6, H - mg + 1e-6).contains(q["geom"]) for q in placed)
    overlaps = [(a["name"], b["name"]) for a, b in itertools.combinations(placed, 2) if a["geom"].intersection(b["geom"]).area > 1e-6]
    bad_grain = [q["name"] for q in placed if q["angle_deg"] not in _angles(next(f["grain"] for f in flat if f["name"] == q["name"]), sheet.get("grain"))]
    import ezdxf
    doc = ezdxf.new("R2010")
    doc.layers.add("CUT")
    doc.layers.add("SHEET")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (W, 0), (W, H), (0, H)], close=True, dxfattribs={"layer": "SHEET"})
    for q in placed:
        g = q["geom"]
        msp.add_lwpolyline(list(g.exterior.coords)[:-1], close=True, dxfattribs={"layer": "CUT"})
        for h in g.interiors:
            msp.add_lwpolyline(list(h.coords)[:-1], close=True, dxfattribs={"layer": "CUT"})
    dxf = os.path.join(out, "nest.dxf")
    doc.saveas(dxf)
    rep = {"sheet": sheet, "kerf_mm": kerf, "gap_mm": gap, "parts": meta, "placed": [{"name": q["name"], "angle_deg": q["angle_deg"], "bounds": [round(v, 2) for v in q["geom"].bounds]} for q in placed],
           "unplaced": unplaced, "utilisation": round(util, 4), "note": "greedy bottom-left nest, not an optimum; the path polygons already include the kerf offset"}
    json.dump(rep, open(os.path.join(out, "nest.json"), "w"), indent=1)
    return {"outputs": {"dxf": dxf, "report": os.path.join(out, "nest.json")},
            "checks": {"all_parts_placed": {"pass": not unplaced, "unplaced": unplaced}, "inside_sheet": {"pass": inside}, "no_overlaps": {"pass": not overlaps, "pairs": overlaps},
                       "grain_respected": {"pass": not bad_grain, "parts": bad_grain}},
            "metrics": {"utilisation": rep["utilisation"], "placed": len(placed), "unplaced": len(unplaced)}}
