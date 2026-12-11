"""phlasma cad buildable: will a shop accept these files, and will the parts survive? Run it on the files that get sent out
(not on the model they came from). The rules are data (buildable_rules.json); each one is there because a real quote or a
person's eye caught the mistake (see LESSONS.md).

job: {"flat": [{"file": "a.dxf", "material": "6061", "stock_in": 0.25, "qty": 1, "step": "a.step" (optional)}],
      "machined": [{"file": "b.step", "material": "6061"}]}
"""
import json
import os

import numpy as np

from .drive import motor_margin

RULES = os.path.join(os.path.dirname(__file__), "buildable_rules.json")


def load_rules(path=RULES):
    with open(path) as f:
        return json.load(f)


def dxf_loops(path, tol=0.05):
    """closed loops of a DXF's cut geometry as point lists (circles, closed polylines, and chains of lines/arcs/splines)."""
    import ezdxf
    from ezdxf import path as ezpath
    from shapely.geometry import LineString
    from shapely.ops import polygonize, unary_union
    msp = ezdxf.readfile(path).modelspace()
    segs = []
    for e in msp:
        try:
            p = ezpath.make_path(e)
        except TypeError:
            continue
        pts = [(round(v.x, 4), round(v.y, 4)) for v in p.flattening(tol)]
        if len(pts) > 1:
            segs.append(LineString(pts))
    return list(polygonize(unary_union(segs))) if segs else []


def dxf_outline(path):
    """the part as one polygon with its holes: the largest loop minus every loop inside it."""
    from shapely.geometry import Polygon
    loops = dxf_loops(path)
    if not loops:
        return None
    shells = sorted((Polygon(p.exterior) for p in loops), key=lambda g: -g.area)
    outer = shells[0]
    holes = [s for s in shells[1:] if outer.contains(s.representative_point())]
    holes = [h for h in holes if not any(o is not h and o.contains(h) for o in holes)]
    return Polygon(outer.exterior, [h.exterior for h in holes])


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
    """narrowest width of one hole (diameter of a round hole, width of a slot), mm."""
    from shapely.geometry import Polygon
    xs = list(Polygon(ring).minimum_rotated_rectangle.exterior.coords)
    import math
    sides = [math.dist(xs[i], xs[i + 1]) for i in range(2)]
    return min(sides)


def smallest_hole(poly):
    ws = [hole_width(h) for h in poly.interiors]
    return min(ws) if ws else None


def check_flat(item, rules, base="."):
    r, bad, warn = rules["sheet"], [], []
    f = os.path.join(base, item["file"])
    mat, inch = item["material"], float(item["stock_in"])
    t = inch * 25.4
    stock = r["stock_in"].get(mat)
    if stock is None:
        warn.append(f"no stock list for {mat}: check the vendor has it")
    elif not any(abs(inch - s) < 0.002 for s in stock):
        bad.append(f"{mat} is not stocked at {inch} in (stocked: {stock})")
    poly = dxf_outline(f)
    if poly is None:
        return {"pass": False, "problems": ["no closed cut loop in the DXF"], "warnings": warn}
    x0, y0, x1, y1 = poly.bounds
    if max(x1 - x0, y1 - y0) < r["small_part_unit_guess_mm"]:
        warn.append("small part: the vendor may read the file as inches, check the units after upload")
    web = thinnest_web(poly, t)
    need = max(r["web_floor_mm"], r["web_frac_of_thickness"] * t)
    if web < need - 1e-3:
        bad.append(f"thinnest wall {web:.2f} mm, needs {need:.2f} mm in {t:.2f} mm stock")
    small = smallest_hole(poly)
    if small is not None and small < r["min_hole_frac_of_thickness"] * t - 1e-3:
        n = sum(1 for h in poly.interiors if hole_width(h) < r["min_hole_frac_of_thickness"] * t - 1e-3)
        bad.append(f"{n} hole(s) narrower than {r['min_hole_frac_of_thickness'] * t:.2f} mm (smallest {small:.2f} mm) in {t:.2f} mm stock: "
                   "the vendor's minimum laser hole is the stock thickness; drill or tap them after cutting")
    if item.get("step"):
        th, areas = section_areas(os.path.join(base, item["step"]))
        if abs(th - t) > r["thickness_tol_mm"]:
            bad.append(f"model is {th:.2f} mm thick, stock is {t:.2f} mm: the stack-up will be wrong")
        if max(areas) - min(areas) > r["section_area_tol_mm2"]:
            bad.append("cross-section changes through the thickness (counterbore, pocket or seat): machine it, do not laser it")
    else:
        warn.append("no STEP given: thickness and counterbores not checked")
    return {"pass": not bad, "web_mm": round(web, 2) if web < 1e8 else None, "need_mm": round(need, 2), "problems": bad, "warnings": warn}


def check_machined(item, rules, base="."):
    from build123d import import_step
    r, bad, warn = rules["machined"], [], []
    s = import_step(os.path.join(base, item["file"]))
    n = len(s.solids())
    if n != 1:
        bad.append(f"{n} solids in one file: a shop quotes one solid per file")
    vendors = [v for v, mats in r["vendors"].items() if item["material"] in mats]
    if not vendors:
        warn.append(f"no known instant-quote vendor machines {item['material']}: needs another shop")
    return {"pass": not bad, "vendors": vendors, "problems": bad, "warnings": warn}


def check_drive(d, minimum=2.0):
    """d: name, holding_nm (at the output, at rated current), rated_a, run_a, need_nm, optional derate."""
    try:
        m = motor_margin(d["holding_nm"], d["rated_a"], d["run_a"], d["need_nm"], d.get("derate", 1.0))
    except Exception as e:  # a drive with missing numbers has not been checked
        return {"pass": False, "problems": [repr(e)], "warnings": []}
    bad = [] if m >= minimum else [f"motor has {m:.2f} x the torque it needs, wants {minimum:g} x"]
    return {"pass": not bad, "problems": bad, "warnings": [], "margin": round(m, 2)}


def check(job, rules=None, base="."):
    rules = rules or load_rules()
    rep = {"flat": {}, "machined": {}, "drives": {}}
    for kind, fn in (("flat", check_flat), ("machined", check_machined)):
        for it in job.get(kind, []):
            try:
                rep[kind][it["file"]] = fn(it, rules, base)
            except Exception as e:  # a file that cannot be checked is not buildable
                rep[kind][it["file"]] = {"pass": False, "problems": [repr(e)], "warnings": []}
    for d in job.get("drives", []):                # every motor, torque-checked on every run
        rep["drives"][d["name"]] = check_drive(d)
    all_ = [kv for k in ("flat", "machined", "drives") for kv in rep[k].items()]
    rep["failed"] = [n for n, v in all_ if not v["pass"]]
    rep["ready"] = bool(all_) and not rep["failed"]
    return rep
