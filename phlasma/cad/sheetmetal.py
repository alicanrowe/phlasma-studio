"""Sheet metal: a folded part and its flat pattern from ONE description, so the two can never disagree.

A part is a chain of flat segments joined by straight bends, all one width and thickness:
  {"name", "t": 2.0, "w": 40.0, "k": 0.4, "material": "5052-H32",
   "segments": [60, 40, 25],                                     flat length of each segment, measured between bend tangent lines
   "bends": [{"angle": 90, "r": 2.0}, {"angle": 90, "r": 2.0, "dir": "down"}],   one fewer than segments; dir "up" (default) or "down"
   "cutouts": [{"seg": 0, "x": 20, "y": 20, "d": 5}, {"seg": 1, "x": 20, "y": 10, "w": 8, "h": 4}]}   circles (d) or rectangles (w, h) in segment coordinates
Flat length = sum of segments + sum of bend allowances (r + k t) * angle. The flat pattern comes out as DXF (CUT_OUTER, CUT_INNER and a BEND
layer with the bend lines) plus an SVG preview; the folded part as STEP/GLB-ready build123d solid.

This builds parts from a description. It does not unfold an arbitrary STEP. K-factor and radii are the description's numbers, not a
manufacturer's: every sheet says so, and the checks that follow are advisory rules of thumb that need an engineer's review.
"""
import math
import os

import numpy as np


def _rot(phi):
    c, s = math.cos(phi), math.sin(phi)
    return np.array([[c, -s], [s, c]])


def layout(spec):
    """frames and flat positions for every segment and bend: [{kind, ...}] plus the total flat length"""
    t, k = float(spec["t"]), float(spec.get("k", 0.4))
    segs, bends = list(spec["segments"]), list(spec.get("bends", []))
    if len(bends) != len(segs) - 1:
        raise ValueError(f"{len(segs)} segments need {len(segs) - 1} bends, got {len(bends)}")
    items, flat_x = [], 0.0
    o, xd, zd = np.array([0.0, 0.0]), np.array([1.0, 0.0]), np.array([0.0, 1.0])     # frame origin and axes in the XZ plane, bottom surface
    for i, L in enumerate(segs):
        items.append({"kind": "seg", "i": i, "len": float(L), "flat_x0": flat_x, "o": o.copy(), "xd": xd.copy(), "zd": zd.copy()})
        flat_x += float(L)
        o = o + xd * float(L)
        if i < len(bends):
            b = bends[i]
            th = math.radians(float(b["angle"]))
            r = float(b["r"])
            up = b.get("dir", "up") != "down"
            # centre of curvature and the vector from it to the bottom-surface start point (local frame -> world via xd, zd)
            if up:
                cl, vb, phi = np.array([0.0, t + r]), np.array([0.0, -(r + t)]), th
            else:
                cl, vb, phi = np.array([0.0, -r]), np.array([0.0, r]), -th
            to_w = lambda p: o + xd * p[0] + zd * p[1]
            C = to_w(cl)
            R = _rot(phi)
            # rotate the frame axes (given in world) by phi in the world XZ plane via the local basis
            vb_w = xd * vb[0] + zd * vb[1]
            o_next = C + R @ vb_w
            xd_n, zd_n = R @ xd, R @ zd
            ba = (r + k * t) * th
            items.append({"kind": "bend", "i": i, "angle": float(b["angle"]), "r": r, "up": up, "ba": ba, "flat_x0": flat_x,
                          "o": o.copy(), "xd": xd.copy(), "zd": zd.copy(), "C": C})
            flat_x += ba
            o, xd, zd = o_next, xd_n, zd_n
    return items, flat_x


def folded(spec):
    """the folded part as one build123d solid (X along the first segment, Y the width, Z up, bottom of segment 0 at z = 0)"""
    from build123d import Box, Edge, Face, Solid, Vector, Wire, Align
    t, w = float(spec["t"]), float(spec["w"])
    items, _ = layout(spec)
    solid = None
    for it in items:
        o, xd, zd = it["o"], it["xd"], it["zd"]
        # local solid in a frame with bottom-start at the origin, x along the sheet, z up (normal)
        if it["kind"] == "seg":
            loc_solid = Box(it["len"], w, t, align=(Align.MIN, Align.MIN, Align.MIN))
            for c in [c for c in spec.get("cutouts", []) if c["seg"] == it["i"]]:
                tool = _cutter(c, t)
                loc_solid = loc_solid - tool
        else:
            r, th, up = it["r"], math.radians(it["angle"]), it["up"]
            phi = th if up else -th
            cl = np.array([0.0, t + r]) if up else np.array([0.0, -r])
            # inner and outer radius points at the start, measured from the centre
            r_in, r_out = r, r + t
            sgn = -1.0 if up else 1.0
            p_top = cl + np.array([0.0, sgn * (r_in if up else r_out)])        # top surface point at the start
            p_bot = cl + np.array([0.0, sgn * (r_out if up else r_in)])        # bottom surface point at the start
            def pt(rad, ang, sg):
                v = _rot(ang) @ np.array([0.0, sg * rad])
                return cl + v
            rad_top, rad_bot = (r_in, r_out) if up else (r_out, r_in)
            a1 = (pt(rad_top, phi / 2, sgn), pt(rad_top, phi, sgn))
            b1 = (pt(rad_bot, phi / 2, sgn), pt(rad_bot, phi, sgn))
            V = lambda p: Vector(float(p[0]), 0.0, float(p[1]))
            e1 = Edge.make_three_point_arc(V(p_top), V(a1[0]), V(a1[1]))
            e2 = Edge.make_line(V(a1[1]), V(b1[1]))
            e3 = Edge.make_three_point_arc(V(b1[1]), V(b1[0]), V(p_bot))
            e4 = Edge.make_line(V(p_bot), V(p_top))
            face = Face(Wire([e1, e2, e3, e4]))
            loc_solid = Solid.extrude(face, Vector(0, w, 0))
        # place: local x -> world xd, local z -> world zd (world XZ plane), y stays
        M = np.eye(4)
        M[0, 0], M[2, 0] = xd[0], xd[1]
        M[0, 2], M[2, 2] = zd[0], zd[1]
        M[0, 3], M[2, 3] = o[0], o[1]
        from phlasma.cad.nx import _loc_from
        s = loc_solid.moved(_loc_from(M))
        solid = s if solid is None else solid + s
    solid = solid.clean() if hasattr(solid, "clean") else solid
    return solid


def _cutter(c, t):
    from build123d import Cylinder, Box, Pos, Align
    if "d" in c:
        return Pos(float(c["x"]), float(c["y"]), t / 2) * Cylinder(float(c["d"]) / 2, t * 3)
    return Pos(float(c["x"]), float(c["y"]), t / 2) * Box(float(c["w"]), float(c["h"]), t * 3)


def flat_pattern(spec, out_dxf, out_svg=None):
    """flat pattern DXF (+ SVG): outline, holes and slots, bend lines. Returns the report."""
    import ezdxf
    t, w = float(spec["t"]), float(spec["w"])
    items, L = layout(spec)
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    for nm, col in (("CUT_OUTER", 1), ("CUT_INNER", 5), ("BEND", 3), ("NOTE", 7)):
        doc.layers.add(nm, color=col)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (L, 0), (L, w), (0, w)], close=True, dxfattribs={"layer": "CUT_OUTER"})
    svg = []
    cuts, bendtab = [], []
    for it in items:
        if it["kind"] == "bend":
            x = it["flat_x0"] + it["ba"] / 2
            msp.add_line((x, -3), (x, w + 3), dxfattribs={"layer": "BEND", "linetype": "CONTINUOUS"})
            bendtab.append({"bend": it["i"] + 1, "x_mm": round(x, 3), "angle": it["angle"], "dir": "up" if it["up"] else "down",
                            "r": it["r"], "allowance_mm": round(it["ba"], 3)})
            svg.append(f'<line x1="{x:.2f}" y1="-3" x2="{x:.2f}" y2="{w + 3:.2f}" stroke="#6fd0c7" stroke-width=".4" stroke-dasharray="3 1.5"/>')
    for c in spec.get("cutouts", []):
        seg = [i for i in items if i["kind"] == "seg" and i["i"] == c["seg"]][0]
        cx, cy = seg["flat_x0"] + float(c["x"]), float(c["y"])
        if "d" in c:
            msp.add_circle((cx, cy), float(c["d"]) / 2, dxfattribs={"layer": "CUT_INNER"})
            svg.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{float(c["d"]) / 2:.2f}" fill="none" stroke="#e8e8e8" stroke-width=".4"/>')
        else:
            hw, hh = float(c["w"]) / 2, float(c["h"]) / 2
            msp.add_lwpolyline([(cx - hw, cy - hh), (cx + hw, cy - hh), (cx + hw, cy + hh), (cx - hw, cy + hh)], close=True, dxfattribs={"layer": "CUT_INNER"})
            svg.append(f'<rect x="{cx - hw:.2f}" y="{cy - hh:.2f}" width="{2 * hw:.2f}" height="{2 * hh:.2f}" fill="none" stroke="#e8e8e8" stroke-width=".4"/>')
        cuts.append({"seg": c["seg"], "flat_x": round(cx, 3), "y": round(cy, 3), **{k: c[k] for k in ("d", "w", "h") if k in c}})
    note = (f"{spec.get('name', 'part')}  t {t} mm  {spec.get('material', 'material TBD')}  K {spec.get('k', 0.4)} (assumed, not the maker's)  "
            "BEND ALLOWANCE, K-FACTOR AND RADII NEED ENGINEER / MAKER REVIEW")
    msp.add_text(note, dxfattribs={"layer": "NOTE", "height": 2.5}).set_placement((0, -12))
    doc.saveas(out_dxf)
    if out_svg:
        pad = 14
        body = "\n".join(svg)
        open(out_svg, "w").write(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-pad} {-pad} {max(L + 2 * pad, 150):.2f} {w + 2 * pad + 12:.2f}" width="{max(L + 2 * pad, 150):.2f}mm" height="{w + 2 * pad + 12:.2f}mm">'
            f'<rect x="{-pad}" y="{-pad}" width="{max(L + 2 * pad, 150):.2f}" height="{w + 2 * pad + 12:.2f}" fill="#000"/>'
            f'<rect x="0" y="0" width="{L:.2f}" height="{w}" fill="none" stroke="#e8e8e8" stroke-width=".5"/>{body}'
            f'<text x="0" y="{w + 8:.2f}" font-family="monospace" font-size="2.6" fill="#ffb347">{note[:note.index("BEND ALLOWANCE")].strip()}</text>'
            f'<text x="0" y="{w + 12:.2f}" font-family="monospace" font-size="2.6" fill="#ffb347">{note[note.index("BEND ALLOWANCE"):]}</text></svg>')
    return {"flat_length_mm": round(L, 3), "width_mm": w, "bends": bendtab, "cutouts": cuts, "note": note}


def checks(spec):
    """advisory rules of thumb (they need a manufacturer's review): minimum flange, bend radius, hole-to-bend and hole-to-edge distances"""
    t, w = float(spec["t"]), float(spec["w"])
    items, L = layout(spec)
    out = {}
    segs = [i for i in items if i["kind"] == "seg"]
    bends = [i for i in items if i["kind"] == "bend"]
    short = [s["i"] for s in segs if s["len"] < 4 * t and len(segs) > 1]
    out["min_flange"] = {"pass": not short, "need_mm": 4 * t, "short_segments": short}
    smallr = [b["i"] + 1 for b in bends if b["r"] < t]
    out["bend_radius"] = {"pass": not smallr, "rule": "inside radius >= thickness (soft alloys), thicker/harder needs the maker's chart", "too_tight": smallr}
    bad = []
    for c in spec.get("cutouts", []):
        seg = [s for s in segs if s["i"] == c["seg"]][0]
        half = float(c["d"]) / 2 if "d" in c else float(c["w"]) / 2
        halfy = float(c["d"]) / 2 if "d" in c else float(c["h"]) / 2
        left = float(c["x"]) - half
        right = seg["len"] - (float(c["x"]) + half)
        near_bend = (left if c["seg"] > 0 else 1e9, right if c["seg"] < len(segs) - 1 else 1e9)
        need = 2.5 * t + (bends[0]["r"] if bends else 0)
        if min(near_bend) < need:
            bad.append({"cutout": c, "to_bend_mm": round(min(near_bend), 2), "need_mm": round(need, 2)})
        edge = min(float(c["y"]) - halfy, w - (float(c["y"]) + halfy), (left if c["seg"] == 0 else 1e9), (right if c["seg"] == len(segs) - 1 else 1e9))
        if edge < 1.5 * t:
            bad.append({"cutout": c, "to_edge_mm": round(edge, 2), "need_mm": round(1.5 * t, 2)})
    out["hole_distances"] = {"pass": not bad, "bad": bad}
    out["advisory"] = {"pass": True, "note": "rules of thumb only; K-factor, radii, tooling and tolerances need the manufacturer's review"}
    return out
