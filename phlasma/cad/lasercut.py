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


PART_KEYS = {"name", "qty", "outline", "holes", "dxf", "grain", "features", "note"}
JOB_KEYS = {"sheet", "kerf_mm", "gap_mm", "parts", "name", "title", "note"}
SHEET_KEYS = {"w_mm", "h_mm", "grain", "margin_mm", "name", "material", "thickness_mm", "note"}


def load_dxf_polygon(path):
    """the one part of a cut file with its holes, in mm (buildable.read_cut_dxf reads units, arcs, splines and blocks and skips bend and note layers)"""
    from .buildable import read_cut_dxf
    r = read_cut_dxf(path)
    if r["problems"]:
        raise BadJob(f"lasercut: {path}: " + "; ".join(r["problems"]))
    if len(r["parts"]) != 1:
        raise BadJob(f"lasercut: {path} holds {len(r['parts'])} separate parts: give each its own file and name")
    return r["parts"][0]


def part_polygon(spec, base="."):
    from shapely import affinity
    from shapely.geometry import Polygon, box
    name = spec.get("name", "part")
    if spec.get("dxf"):
        if spec.get("outline") or spec.get("holes"):
            raise BadJob(f"lasercut: part {name}: give a dxf or an outline with holes, not both")
        p = spec["dxf"] if os.path.isabs(spec["dxf"]) else os.path.join(base, spec["dxf"])
        poly = load_dxf_polygon(p)
    else:
        poly = Polygon(spec["outline"], spec.get("holes", []))
        if not poly.is_valid or poly.area <= 0:
            from shapely.validation import explain_validity
            raise BadJob(f"lasercut: part {name}: the outline and holes do not make one part ({explain_validity(poly)})")
    for f in spec.get("features", []):
        op = f["op"]
        if op in ("tab", "slot"):
            lack = [k for k in ("center", "width_mm", "length_mm") if k not in f]
            if lack:
                raise BadJob(f"lasercut: part {name}: the {op} needs {', '.join(lack)}")
            c = f["center"]
            w, l = float(f["width_mm"]), float(f["length_mm"])        # width along the edge, length = how far it sticks out (tab) or goes in (slot)
            r = box(-w / 2, -l / 2, w / 2, l / 2) if op == "slot" else box(-w / 2, 0.0, w / 2, l)
            r = affinity.translate(affinity.rotate(r, float(f.get("angle_deg", 0.0)), origin=(0, 0)), c[0], c[1])
            new = poly.difference(r) if op == "slot" else poly.union(r)
            if abs(new.area - poly.area) < 1e-6:
                raise BadJob(f"lasercut: part {name}: the {op} at {c[0]}, {c[1]} {'misses the part' if op == 'slot' else 'adds nothing to the part'}")
            if new.geom_type != "Polygon":
                raise BadJob(f"lasercut: part {name}: the {op} at {c[0]}, {c[1]} {'cuts the part in two' if op == 'slot' else 'does not touch the part'}")
            poly = new
        else:
            raise BadJob(f"lasercut: unknown feature {op}")
    return poly


def tab_slot_sizes(thickness_mm, kerf_mm, fit="slip", tab_width_mm=10.0):
    """(tab_width, tab_length, slot_width, slot_length) for a plate of the given thickness. The cut path sits kerf/2 outside every finished edge, so a slot is cut smaller
    on the path by the kerf and a tab larger: the designed slot is thickness + clearance and the path slot is thickness + clearance - kerf. clearance: press 0.0, slip 0.1, loose 0.25."""
    clr = {"press": 0.0, "slip": 0.1, "loose": 0.25}[fit]
    return tab_width_mm, thickness_mm, thickness_mm + clr, tab_width_mm + clr


def kerf_losses(poly, kerf_mm):
    """what the beam cannot cut: [[x, y], ...], one point in every hole or open notch that is narrower than the kerf somewhere. Offsetting the path and
    offsetting it back must give the same contour; where it does not, the cut closes up and the feature (or part of it) leaves the file."""
    from shapely.geometry import Polygon
    k, out = kerf_mm / 2.0, []
    if k <= 0:
        return out
    back = lambda g, d: g.buffer(d, join_style=2, mitre_limit=10.0).buffer(-d, join_style=2, mitre_limit=10.0)
    lost = [(Polygon(h), Polygon(h).difference(back(Polygon(h), -k))) for h in poly.interiors]
    ext = Polygon(poly.exterior)
    lost.append((None, back(ext, k).difference(ext)))
    for hole, gone in lost:
        for g in getattr(gone, "geoms", [gone]):
            if not g.is_empty and (g.area > kerf_mm ** 2 or (hole is not None and g.area > 0.5 * hole.area)):
                p = g.representative_point()
                out.append([round(p.x, 3), round(p.y, 3)])
    return out


def kerf_path(poly, kerf_mm):
    """the path the laser centre follows: outer contour offset out by kerf/2, holes offset into the hole (hole shrinks on the path), mitred corners"""
    from shapely.geometry import Polygon
    k = kerf_mm / 2.0
    lost = kerf_losses(poly, kerf_mm)
    if lost:
        raise BadJob(f"lasercut: a {kerf_mm} mm kerf is wider than the hole or slot at {lost[:4]}: it cannot be cut and would be missing from the file")
    outer = Polygon(poly.exterior).buffer(k, join_style=2, mitre_limit=10.0)
    holes = [Polygon(h).buffer(-k, join_style=2, mitre_limit=10.0) for h in poly.interiors]
    return Polygon(outer.exterior.coords, [h.exterior.coords for h in holes])


def _angles(grain, sheet_grain):
    if grain not in ("along", "across", "free") or sheet_grain not in ("x", "y", None):
        raise BadJob(f"lasercut: part grain is along, across or free and sheet grain x, y or null, got {grain!r} on {sheet_grain!r}")
    if sheet_grain is None or grain == "free":
        return (0, 90, 180, 270)
    along = (0, 180) if sheet_grain == "x" else (90, 270)          # part x axis along the grain
    across = (90, 270) if sheet_grain == "x" else (0, 180)
    return along if grain == "along" else across


def nest(parts, sheet, kerf_mm, gap_mm):
    """the greedy nest below, placing each part lowest first; if something is left over, leftmost first as well, and the one that places more wins"""
    a = _nest(parts, sheet, gap_mm, lambda b: (b[3], b[2]))
    if a[1]:
        b = _nest(parts, sheet, gap_mm, lambda b: (b[2], b[3]))
        if len(b[1]) < len(a[1]):
            return b
    return a


def _nest(parts, sheet, gap_mm, order):
    """parts: [{"name", "poly" (path polygons, kerf already applied), "grain"}] already expanded by quantity. Returns placements and unplaced."""
    from shapely import affinity
    from shapely.geometry import box
    from shapely.prepared import prep
    W, H, m = float(sheet["w_mm"]), float(sheet["h_mm"]), float(sheet.get("margin_mm", 5.0))
    avail = box(m - 1e-6, m - 1e-6, W - m + 1e-6, H - m + 1e-6)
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
                score = order(t.bounds)
                if best is None or score < best[0]:
                    best = (score, t, ang)
                break
        if best is None:
            unplaced.append(p["name"])
        else:
            placed.append({"name": p["name"], "geom": best[1], "angle_deg": best[2]})
    used = sum(q["geom"].area for q in placed)
    return placed, unplaced, used / (W * H)


def _known(d, keys, what):
    odd = sorted(k for k in d if k not in keys and not k.startswith("_"))
    if odd:
        raise BadJob(f"lasercut: {what}: unknown key {', '.join(odd)} (known: {', '.join(sorted(keys))})")


def cut_nest(job, out, log, **opts):
    from shapely.geometry import box
    base = job.get("_dir", ".")
    for k in ("sheet", "parts"):
        if k not in job:
            raise BadJob(f"lasercut: job needs {k!r}")
    sheet = job["sheet"]
    _known(job, JOB_KEYS, "job")
    _known(sheet, SHEET_KEYS, "sheet")
    if not job["parts"]:
        raise BadJob("lasercut: no parts to cut")
    kerf, gap = float(job.get("kerf_mm", 0.2)), float(job.get("gap_mm", 2.0))
    if kerf < 0 or gap < 0:
        raise BadJob("lasercut: kerf_mm and gap_mm cannot be negative")
    os.makedirs(out, exist_ok=True)
    flat, thin = [], []
    meta = {}
    need = None
    if sheet.get("thickness_mm") is not None:          # the same wall rule as the cut file check (buildable_rules.json)
        from .buildable import load_rules, thinnest_web
        r, t = load_rules()["sheet"], float(sheet["thickness_mm"])
        if not t > 0:
            raise BadJob(f"lasercut: sheet thickness_mm {t:g} must be above zero")
        need = max(r["web_floor_mm"], r["web_frac_of_thickness"] * t)
    for sp in job["parts"]:
        _known(sp, PART_KEYS, f"part {sp.get('name')}")
        qty = sp.get("qty", 1)
        if isinstance(qty, bool) or qty != int(qty) or qty < 1:
            raise BadJob(f"lasercut: part {sp.get('name')}: qty must be a whole number of at least 1, got {qty}")
        if sp["name"] in meta:
            raise BadJob(f"lasercut: two parts are called {sp['name']}")
        poly = part_polygon(sp, base)
        path = kerf_path(poly, kerf)
        if need is not None and (web := thinnest_web(poly, t)) < need - 1e-3:
            thin.append({"part": sp["name"], "web_mm": round(web, 2), "need_mm": round(need, 2)})
        meta[sp["name"]] = {"finished_area_mm2": round(poly.area, 2), "path_area_mm2": round(path.area, 2), "grain": sp.get("grain", "free")}
        for i in range(int(sp.get("qty", 1))):
            flat.append({"name": sp["name"] + (f"_{i + 1}" if int(sp.get("qty", 1)) > 1 else ""), "poly": path, "grain": sp.get("grain", "free"), "base": sp["name"]})
    placed, unplaced, util = nest(flat, sheet, kerf, gap)
    # self-check: inside the sheet, no overlaps, grain-allowed angles
    W, H, mg = float(sheet["w_mm"]), float(sheet["h_mm"]), float(sheet.get("margin_mm", 5.0))
    inside = all(box(mg - 1e-6, mg - 1e-6, W - mg + 1e-6, H - mg + 1e-6).contains(q["geom"]) for q in placed)
    overlaps = [(a["name"], b["name"]) for a, b in itertools.combinations(placed, 2) if a["geom"].intersection(b["geom"]).area > 1e-6]
    tight = [(a["name"], b["name"]) for a, b in itertools.combinations(placed, 2) if a["geom"].distance(b["geom"]) < gap - 1e-6]
    bad_grain = [q["name"] for q in placed if q["angle_deg"] not in _angles(next(f["grain"] for f in flat if f["name"] == q["name"]), sheet.get("grain"))]
    import ezdxf
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    doc.layers.add("CUT")
    doc.layers.add("SHEET")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (W, 0), (W, H), (0, H)], close=True, dxfattribs={"layer": "SHEET"})
    for q in placed:
        g = q["geom"]
        for h in [*g.interiors, g.exterior]:            # holes first: once the outline is cut the part can shift
            msp.add_lwpolyline(list(h.coords)[:-1], close=True, dxfattribs={"layer": "CUT"})
    dxf = os.path.join(out, "nest.dxf")
    doc.saveas(dxf)
    rep = {"sheet": sheet, "kerf_mm": kerf, "gap_mm": gap, "parts": meta, "placed": [{"name": q["name"], "angle_deg": q["angle_deg"], "bounds": [round(v, 2) for v in q["geom"].bounds]} for q in placed],
           "unplaced": unplaced, "utilisation": round(util, 4), "note": "greedy bottom-left nest, not an optimum; the path polygons already include the kerf offset"}
    json.dump(rep, open(os.path.join(out, "nest.json"), "w"), indent=1)
    return {"outputs": {"dxf": dxf, "report": os.path.join(out, "nest.json")},
            "checks": {"all_parts_placed": {"pass": not unplaced, "unplaced": unplaced}, "inside_sheet": {"pass": inside}, "no_overlaps": {"pass": not overlaps, "pairs": overlaps},
                       "gap_respected": {"pass": not tight, "pairs": tight},
                       "webs": {"pass": not thin, "thin": thin, **({} if need is not None else {"skipped": "sheet.thickness_mm not given: thin strips between cuts were not looked at"})},
                       "grain_respected": {"pass": not bad_grain, "parts": bad_grain}},
            "metrics": {"utilisation": rep["utilisation"], "placed": len(placed), "unplaced": len(unplaced)}}
