"""Sheet metal: a folded part and its flat pattern from ONE description, so the two can never disagree.

A part is a chain of flat segments joined by straight bends, all one width and thickness:
  {"name", "t": 2.0, "w": 40.0, "k": 0.4, "material": "5052-H32",
   "segments": [60, 40, 25],                                     flat length of each segment, measured between bend tangent lines
   "bends": [{"angle": 90, "r": 2.0}, {"angle": 90, "r": 2.0, "dir": "down"}],   one fewer than segments; dir "up" (default) or "down"
   "cutouts": [{"seg": 0, "x": 20, "y": 20, "d": 5}, {"seg": 1, "x": 20, "y": 10, "w": 8, "h": 4}]}   circles (d) or rectangles (w, h) in segment coordinates
Optional: "widths": [w0, w1, ...] one width per segment (centred; where two neighbours differ the wider one gets a relief notch beside the
bend, depth "relief" (default t + r), and the bend itself is as wide as the narrower one); a bend may be a hem: {"hem": "closed"} (180 degrees,
radius 0, K 0.5 unless the part sets one) or {"hem": "open", "gap": 3.0} (180 degrees with that much air between the layers).
Flat length = sum of segments + sum of bend allowances (r + k t) * angle. The flat pattern comes out as DXF (CUT_OUTER, CUT_INNER and a BEND
layer with the bend lines) plus an SVG preview; the folded part as STEP/GLB-ready build123d solid.

This builds parts from a description. To unfold an arbitrary STEP see unfold.py. K-factor and radii are the description's numbers, not a
manufacturer's: every sheet says so, and the checks that follow are advisory rules of thumb that need an engineer's review.
"""
import math
import os
import re

import numpy as np


def _rot(phi):
    c, s = math.cos(phi), math.sin(phi)
    return np.array([[c, -s], [s, c]])


def widths(spec):
    n = len(spec["segments"])
    ws = [float(x) for x in spec.get("widths", [spec["w"]] * n)]
    if len(ws) != n:
        raise ValueError(f"{n} segments need {n} widths, got {len(ws)}")
    return ws


def _bend(b, t):
    """a bend dict with hems turned into angle and radius"""
    b = dict(b)
    if b.get("hem"):
        b["angle"] = 180.0
        b["r"] = 0.0 if b["hem"] == "closed" else float(b.get("gap", 2 * t)) / 2
    return b


# lowest recommended inside radius over thickness for a 90 degree bend: FAA AC 43.13-1B (9/8/98), Table 4-6, page 4-14, low end of each band.
# columns: sheet thickness in inches. The maker's chart still decides; below these numbers a bend is expected to crack.
MIN_R_T_IN = (0.016, 0.032, 0.064, 0.128, 0.182, 0.258)
MIN_R_OVER_T = {"2024-T3": (1.5, 2, 3, 4, 4, 5), "2024-T61": (2, 3, 3, 4, 5, 6), "5052-H32": (0, 0, .5, .5, .5, .5), "5052-H34": (0, 0, .5, 1.5, 1.5, 2),
                "5052-H36": (0, .5, 1, 1.5, 2, 2), "5052-H38": (.5, 1, 1.5, 2, 3, 4), "6061-T4": (0, 0, .5, 1, 1.5, 2.5), "6061-T6": (0, .5, 1, 1.5, 2, 3),
                "7075-T6": (2, 3, 4, 5, 5, 6)}


def min_radius(material, t):
    """(smallest inside radius in mm, why): at least the thickness; for the tempers in the FAA table the value read between its two columns (the next thinner column alone
    let 1/8 in 6061-T6, 0.003 in short of the 0.128 column, be bent at 1 t instead of 1.5), whichever is more"""
    m = str(material or "").upper().replace(" ", "-")
    for name, row in MIN_R_OVER_T.items():
        if name in m:
            x = float(np.interp(t / 25.4, MIN_R_T_IN, row))
            if x > 1.0:
                return x * t, f"{name} at {t:g} mm: at least {x:.3g} t (FAA AC 43.13-1B, Table 4-6)"
    return t, "inside radius >= thickness (soft alloys), thicker/harder needs the maker's chart"


# a word or alloy number that says which metal it is; with none of them the bend radius rule has nothing to stand on
METAL = re.compile(r"steel|stainless|galvan|inox|\b(crs|hrs|hrpo|crca|dc0[1-6]|dx5\d|s235\w*|s275\w*|s355\w*|a36|spcc|secc|sus ?\d+)\b|alumin|copper|brass|bronze|titanium|nickel|zinc|\b(1\d{3}|[2-7]\d{3}|30[1-9]|31[0-9]|321|347|4[1-4]\d)(l|h)?\b", re.I)
SPEC_KEYS = {"name", "t", "w", "k", "material", "segments", "bends", "cutouts", "widths", "relief", "note", "title"}
BEND_KEYS = {"angle", "r", "dir", "k", "hem", "gap", "note"}
CUT_KEYS = {"seg", "x", "y", "d", "w", "h", "note"}


def validate(spec):
    """raise ValueError for a description that cannot mean one part: a misspelt direction or hem, an angle, K-factor or flange number out of range"""
    t, n = float(spec["t"]), len(spec["segments"])
    for what, d, known in [("the part", spec, SPEC_KEYS), *[(f"bend {i}", b, BEND_KEYS) for i, b in enumerate(spec.get("bends", []), 1)], *[(f"cutout {i}", c, CUT_KEYS) for i, c in enumerate(spec.get("cutouts", []), 1)]]:
        odd = sorted(k for k in d if k not in known and not k.startswith("_"))
        if odd:
            raise ValueError(f"{what} has {', '.join(map(repr, odd))}, which nothing reads; known: {', '.join(sorted(known))}")
    if t <= 0:
        raise ValueError(f"thickness must be positive, got {t}")
    for i, L in enumerate(spec["segments"]):
        if float(L) <= 0:
            raise ValueError(f"segment {i} has length {L}: it must be positive")
    for kk in [spec.get("k", 0.4)] + [b["k"] for b in spec.get("bends", []) if "k" in b]:
        if not 0 < float(kk) <= 0.5:
            raise ValueError(f"K-factor {kk}: the neutral line lies between the inside face and the middle of the sheet, so 0 < K <= 0.5")
    for i, b in enumerate(spec.get("bends", []), 1):
        if b.get("dir", "up") not in ("up", "down"):
            raise ValueError(f"bend {i}: dir is up or down, got {b['dir']!r}")
        if b.get("hem"):
            if b["hem"] not in ("closed", "open"):
                raise ValueError(f"bend {i}: hem is closed or open, got {b['hem']!r}")
            if b["hem"] == "open" and float(b.get("gap", 2 * t)) <= 0:
                raise ValueError(f"bend {i}: an open hem needs a gap above 0")
        elif not 0 < float(b["angle"]) <= 180:
            raise ValueError(f"bend {i}: angle {b['angle']} must be above 0 and at most 180 degrees; use dir to bend the other way")
        elif float(b["r"]) < 0:
            raise ValueError(f"bend {i}: inside radius {b['r']} is negative")
    for c in spec.get("cutouts", []):
        if c["seg"] not in range(n):
            raise ValueError(f"cutout on segment {c['seg']}: the part has segments 0 to {n - 1}")


def _sections(items, t):
    """the part's side view: one polygon per segment and bend, in order along the sheet"""
    from shapely.geometry import Polygon
    out = []
    for it in items:
        o, xd, zd = it["o"], it["xd"], it["zd"]
        if it["kind"] == "seg":
            out.append(Polygon([o, o + xd * it["len"], o + xd * it["len"] + zd * t, o + zd * t]))
            continue
        phi = math.radians(it["angle"]) * (1 if it["up"] else -1)
        v0, v1 = o - it["C"], o + zd * t - it["C"]
        R = [_rot(phi * i / 48) for i in range(49)]
        out.append(Polygon([it["C"] + m @ v0 for m in R] + [it["C"] + m @ v1 for m in R[::-1]]).buffer(0))
    return out


def layout(spec):
    """frames and flat positions for every segment and bend: [{kind, ...}] plus the total flat length"""
    validate(spec)
    t, k = float(spec["t"]), float(spec.get("k", 0.4))
    segs, bends = list(spec["segments"]), [_bend(b, t) for b in spec.get("bends", [])]
    ws = widths(spec)
    if len(bends) != len(segs) - 1:
        raise ValueError(f"{len(segs)} segments need {len(segs) - 1} bends, got {len(bends)}")
    items, flat_x = [], 0.0
    o, xd, zd = np.array([0.0, 0.0]), np.array([1.0, 0.0]), np.array([0.0, 1.0])     # frame origin and axes in the XZ plane, bottom surface
    for i, L in enumerate(segs):
        items.append({"kind": "seg", "i": i, "len": float(L), "w": ws[i], "flat_x0": flat_x, "o": o.copy(), "xd": xd.copy(), "zd": zd.copy()})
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
            kk = float(b.get("k", 0.5 if b.get("hem") == "closed" else k))
            ba = (r + kk * t) * th
            items.append({"kind": "bend", "i": i, "angle": float(b["angle"]), "r": r, "up": up, "ba": ba, "w": min(ws[i], ws[i + 1]), "hem": b.get("hem"), "flat_x0": flat_x,
                          "o": o.copy(), "xd": xd.copy(), "zd": zd.copy(), "C": C})
            flat_x += ba
            o, xd, zd = o_next, xd_n, zd_n
    return items, flat_x


def folded(spec):
    """the folded part as one build123d solid (X along the first segment, Y the width, Z up, bottom of segment 0 at z = 0)"""
    from build123d import Box, Edge, Face, Solid, Vector, Wire, Align, Location
    t, w = float(spec["t"]), max(widths(spec))
    items, _ = layout(spec)
    ws = widths(spec)
    solid = None
    for it in items:
        o, xd, zd = it["o"], it["xd"], it["zd"]
        # local solid in a frame with bottom-start at the origin, x along the sheet, z up (normal)
        if it["kind"] == "seg":
            sw = it["w"]
            loc_solid = Box(it["len"], sw, t, align=(Align.MIN, Align.MIN, Align.MIN))
            loc_solid = loc_solid.moved(Location((0, (w - sw) / 2, 0)))
            for nb in _neighbour_notches(spec, it, items, t):
                loc_solid = loc_solid - nb
            for c in [c for c in spec.get("cutouts", []) if c["seg"] == it["i"]]:
                tool = _cutter(dict(c, y=float(c["y"]) + (w - sw) / 2), t)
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
            if r < 1e-9:      # closed hem: no inner arc, the outer arc closes on the centre line
                e3 = Edge.make_three_point_arc(V(b1[1]), V(b1[0]), V(p_bot))
                e2 = Edge.make_line(V(p_bot), V(b1[1]))
                face = Face(Wire([e3, e2]))
            else:
                e1 = Edge.make_three_point_arc(V(p_top), V(a1[0]), V(a1[1]))
                e2 = Edge.make_line(V(a1[1]), V(b1[1]))
                e3 = Edge.make_three_point_arc(V(b1[1]), V(b1[0]), V(p_bot))
                e4 = Edge.make_line(V(p_bot), V(p_top))
                face = Face(Wire([e1, e2, e3, e4]))
            bw = it["w"]
            loc_solid = Solid.extrude(face, Vector(0, bw, 0)).moved(Location((0, (w - bw) / 2, 0)))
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


def _relief_depth(spec, r, t):
    return float(spec.get("relief", t + r))


def _neighbour_notches(spec, it, items, t):
    """relief notches cut from a segment that is wider than the segment across a bend"""
    from build123d import Box, Pos, Align
    W = max(widths(spec))
    out = []
    for nb, at_end in ((it["i"] + 1, True), (it["i"] - 1, False)):
        if not 0 <= nb < len(widths(spec)):
            continue
        nw = widths(spec)[nb]
        if nw >= it["w"] - 1e-9:
            continue
        bend = [b for b in items if b["kind"] == "bend" and b["i"] == (it["i"] if at_end else nb)][0]
        dep = min(_relief_depth(spec, bend["r"], t), it["len"])
        side = (it["w"] - nw) / 2
        x0 = it["len"] - dep if at_end else 0.0
        y_off = (W - it["w"]) / 2
        for y0 in (y_off, y_off + it["w"] - side):
            out.append(Pos(x0, y0, -1) * Box(dep, side, t + 2, align=(Align.MIN, Align.MIN, Align.MIN)))
    return out


def _cutter(c, t):
    from build123d import Cylinder, Box, Pos, Align
    if "d" in c:
        return Pos(float(c["x"]), float(c["y"]), t / 2) * Cylinder(float(c["d"]) / 2, t * 3)
    return Pos(float(c["x"]), float(c["y"]), t / 2) * Box(float(c["w"]), float(c["h"]), t * 3)


def _outline(spec, items, t, W):
    """flat outline polygon (list of points): segments and bends at their own widths, wider segments notched beside narrower neighbours"""
    from shapely.geometry import box
    from shapely.ops import unary_union
    parts = []
    for it in items:
        if it["kind"] == "seg":
            x0 = it["flat_x0"]
            y0 = (W - it["w"]) / 2
            parts.append(box(x0, y0, x0 + it["len"], y0 + it["w"]))
        else:
            y0 = (W - it["w"]) / 2
            parts.append(box(it["flat_x0"], y0, it["flat_x0"] + it["ba"], y0 + it["w"]))
    poly = unary_union(parts)
    segs = [i for i in items if i["kind"] == "seg"]
    for it in segs:
        for nb, at_end in ((it["i"] + 1, True), (it["i"] - 1, False)):
            if not 0 <= nb < len(segs) or segs[nb]["w"] >= it["w"] - 1e-9:
                continue
            bend = [b for b in items if b["kind"] == "bend" and b["i"] == (it["i"] if at_end else nb)][0]
            dep = min(_relief_depth(spec, bend["r"], t), it["len"])
            side = (it["w"] - segs[nb]["w"]) / 2
            xe = it["flat_x0"] + (it["len"] if at_end else 0.0)
            xa, xb = (xe - dep, xe) if at_end else (xe, xe + dep)
            y0 = (W - it["w"]) / 2
            for ya in (y0, y0 + it["w"] - side):
                poly = poly.difference(box(xa, ya, xb, ya + side))
    return list(poly.simplify(1e-6).exterior.coords)[:-1]


def flat_pattern(spec, out_dxf, out_svg=None):
    """flat pattern DXF (+ SVG): outline, holes and slots, bend lines. Returns the report."""
    import ezdxf
    t, w = float(spec["t"]), max(widths(spec))
    items, L = layout(spec)
    outline = _outline(spec, items, t, w)
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    for nm, col in (("CUT_OUTER", 1), ("CUT_INNER", 5), ("BEND", 3), ("NOTE", 7)):
        doc.layers.add(nm, color=col)
    msp = doc.modelspace()
    msp.add_lwpolyline(outline, close=True, dxfattribs={"layer": "CUT_OUTER"})
    Y = lambda y: w - y             # SVG counts y downwards: flip it, or the preview is the mirror image of the part
    svg = [f'<polygon points="{" ".join(f"{x:.3f},{Y(y):.3f}" for x, y in outline)}" fill="none" stroke="#e8e8e8" stroke-width=".5"/>']
    cuts, bendtab = [], []
    for it in items:
        if it["kind"] == "bend":
            x = it["flat_x0"] + it["ba"] / 2
            msp.add_line((x, -3), (x, w + 3), dxfattribs={"layer": "BEND", "linetype": "CONTINUOUS"})
            # a blank looks the same bent either way: the file itself has to say which. UP = toward the reader
            msp.add_text(f"{'UP' if it['up'] else 'DOWN'} {it['angle']:g} R{it['r']:g}", dxfattribs={"layer": "NOTE", "height": 2.5, "rotation": 90}).set_placement((x + 1, w + 4))
            bendtab.append({"bend": it["i"] + 1, "x_mm": round(x, 3), "angle": it["angle"], "dir": "up" if it["up"] else "down",
                            "r": it["r"], "allowance_mm": round(it["ba"], 3)})
            svg.append(f'<line x1="{x:.2f}" y1="-3" x2="{x:.2f}" y2="{w + 3:.2f}" stroke="#6fd0c7" stroke-width=".4" stroke-dasharray="3 1.5"/>')
    for c in spec.get("cutouts", []):
        seg = [i for i in items if i["kind"] == "seg" and i["i"] == c["seg"]][0]
        cx, cy = seg["flat_x0"] + float(c["x"]), float(c["y"]) + (w - seg["w"]) / 2
        if "d" in c:
            msp.add_circle((cx, cy), float(c["d"]) / 2, dxfattribs={"layer": "CUT_INNER"})
            svg.append(f'<circle cx="{cx:.2f}" cy="{Y(cy):.2f}" r="{float(c["d"]) / 2:.2f}" fill="none" stroke="#e8e8e8" stroke-width=".4"/>')
        else:
            hw, hh = float(c["w"]) / 2, float(c["h"]) / 2
            msp.add_lwpolyline([(cx - hw, cy - hh), (cx + hw, cy - hh), (cx + hw, cy + hh), (cx - hw, cy + hh)], close=True, dxfattribs={"layer": "CUT_INNER"})
            svg.append(f'<rect x="{cx - hw:.2f}" y="{Y(cy) - hh:.2f}" width="{2 * hw:.2f}" height="{2 * hh:.2f}" fill="none" stroke="#e8e8e8" stroke-width=".4"/>')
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
            f'{body}'
            f'<text x="0" y="{w + 8:.2f}" font-family="monospace" font-size="2.6" fill="#ffb347">{note[:note.index("BEND ALLOWANCE")].strip()}</text>'
            f'<text x="0" y="{w + 12:.2f}" font-family="monospace" font-size="2.6" fill="#ffb347">{note[note.index("BEND ALLOWANCE"):]}</text></svg>')
    return {"flat_length_mm": round(L, 3), "width_mm": w, "bends": bendtab, "cutouts": cuts, "note": note}


def checks(spec):
    """advisory rules of thumb (they need a manufacturer's review): minimum flange, bend radius, hole-to-bend and hole-to-edge distances"""
    t = float(spec["t"])
    items, L = layout(spec)
    out = {}
    segs = [i for i in items if i["kind"] == "seg"]
    bends = [i for i in items if i["kind"] == "bend"]
    short = [s["i"] for s in segs if s["len"] < 4 * t and len(segs) > 1]
    out["min_flange"] = {"pass": not short, "need_mm": 4 * t, "short_segments": short}
    rmin, why = min_radius(spec.get("material"), t)
    smallr = [b["i"] + 1 for b in bends if b["r"] < rmin - 1e-9 and not b.get("hem")]
    out["bend_radius"] = {"pass": not smallr, "rule": why, "need_mm": round(rmin, 2), "too_tight": smallr}
    if bends and not METAL.search(str(spec.get("material") or "")):
        out["bend_radius"]["not_checked"] = f"material {spec.get('material')!r} is not a sheet metal known here, so whether it cracks at these radii was not judged"
    sec = _sections(items, t)
    hit = [[f"{items[i]['kind']} {items[i]['i']}", f"{items[j]['kind']} {items[j]['i']}"] for i in range(len(sec)) for j in range(i + 2, len(sec))
           if sec[i].intersection(sec[j]).area > 1e-3 * t * t]
    out["self_collision"] = {"pass": not hit, "rule": "no flange may pass through another (side view, widths and cutouts not considered)", "pairs": hit[:6]}
    deep = [{"base_segment": s["i"], "base_mm": s["len"], "shorter_leg_mm": min(segs[s["i"] - 1]["len"], segs[s["i"] + 1]["len"])} for s in segs[1:-1]
            if bends[s["i"] - 1]["up"] == bends[s["i"]]["up"] and min(bends[s["i"] - 1]["angle"], bends[s["i"]]["angle"]) >= 75 and s["len"] < min(segs[s["i"] - 1]["len"], segs[s["i"] + 1]["len"])
            and not (bends[s["i"] - 1].get("hem") or bends[s["i"]].get("hem"))]
    out["channel_depth"] = {"pass": not deep, "rule": "a U channel's base is at least as long as its shorter leg, or the leg already bent meets the punch on the second bend; SendCutSend asks for 2 to 1", "too_deep": deep}
    bad = []
    for c in spec.get("cutouts", []):
        seg = [s for s in segs if s["i"] == c["seg"]][0]
        half = float(c["d"]) / 2 if "d" in c else float(c["w"]) / 2
        halfy = float(c["d"]) / 2 if "d" in c else float(c["h"]) / 2
        left = float(c["x"]) - half
        right = seg["len"] - (float(c["x"]) + half)
        for dist, b in ((left, c["seg"] - 1), (right, c["seg"])):           # each side against the radius of the bend on that side
            if 0 <= b < len(bends) and dist < 2.5 * t + bends[b]["r"]:
                bad.append({"cutout": c, "to_bend_mm": round(dist, 2), "need_mm": round(2.5 * t + bends[b]["r"], 2)})
        edge = min(float(c["y"]) - halfy, seg["w"] - (float(c["y"]) + halfy), (left if c["seg"] == 0 else 1e9), (right if c["seg"] == len(segs) - 1 else 1e9))
        if edge < 1.5 * t:
            bad.append({"cutout": c, "to_edge_mm": round(edge, 2), "need_mm": round(1.5 * t, 2)})
    from shapely.geometry import Point, box
    shp = [(c["seg"], Point(float(c["x"]), float(c["y"])).buffer(float(c["d"]) / 2) if "d" in c else
            box(float(c["x"]) - float(c["w"]) / 2, float(c["y"]) - float(c["h"]) / 2, float(c["x"]) + float(c["w"]) / 2, float(c["y"]) + float(c["h"]) / 2)) for c in spec.get("cutouts", [])]
    web = max(1.0, 0.5 * t)                                                      # buildable_rules.json: web_floor_mm, web_frac_of_thickness
    for i in range(len(shp)):
        for j in range(i):
            if shp[i][0] == shp[j][0] and shp[i][1].distance(shp[j][1]) < web:
                bad.append({"cutouts": [j, i], "between_mm": round(shp[i][1].distance(shp[j][1]), 2), "need_mm": web})
    out["hole_distances"] = {"pass": not bad, "bad": bad}
    ws = widths(spec)
    rel = []
    for b in bends:
        if ws[b["i"]] != ws[b["i"] + 1] and _relief_depth(spec, b["r"], t) < t + b["r"]:
            rel.append({"bend": b["i"] + 1, "relief_mm": _relief_depth(spec, b["r"], t), "need_mm": round(t + b["r"], 2)})
    out["bend_reliefs"] = {"pass": not rel, "rule": "relief depth >= thickness + bend radius where neighbouring widths differ", "short": rel}
    hem = [{"bend": b["i"] + 1, "return_mm": segs[b["i"] + 1]["len"], "need_mm": round(4 * t, 2)} for b in bends
           if b.get("hem") and segs[b["i"] + 1]["len"] < 4 * t]
    out["hems"] = {"pass": not hem, "rule": "hem return length >= 4 t; open hem gap >= t", "short": hem}
    out["advisory"] = {"pass": True, "note": "rules of thumb only; K-factor, radii, tooling and tolerances need the manufacturer's review"}
    return out


def history(spec):
    """the part as an ordered feature list, the way a sheet metal package keeps it: base flange, then (bend + flange) pairs, then reliefs and
    cutouts. replay(history(spec)) gives the same spec back, so the list is a true parametric record and not a log."""
    t = float(spec["t"])
    ws, segs, bends = widths(spec), list(spec["segments"]), [_bend(b, t) for b in spec.get("bends", [])]
    feats = [{"n": 1, "op": "base_flange", "t": t, "material": spec.get("material", "TBD"), "k": float(spec.get("k", 0.4)), "length": float(segs[0]),
              "width": ws[0]}]
    for i, b in enumerate(spec.get("bends", [])):
        bb = {"op": "hem" if b.get("hem") else "bend", **({"hem": b["hem"], **({"gap": b["gap"]} if "gap" in b else {})} if b.get("hem")
                                                           else {"angle": float(b["angle"]), "r": float(b["r"]), "dir": b.get("dir", "up")}),
              **({"k": b["k"]} if "k" in b else {})}
        feats.append({"n": len(feats) + 1, **bb})
        feats.append({"n": len(feats) + 1, "op": "flange", "length": float(segs[i + 1]), "width": ws[i + 1]})
    if "relief" in spec:
        feats.append({"n": len(feats) + 1, "op": "relief", "depth": float(spec["relief"])})
    for c in spec.get("cutouts", []):
        feats.append({"n": len(feats) + 1, "op": "hole" if "d" in c else "slot", **{k: c[k] for k in ("seg", "x", "y", "d", "w", "h") if k in c}})
    return {"name": spec.get("name", "part"), "features": feats,
            "note": "feature order is the build order; reliefs and hems are simplified (see sheetmetal.py); K-factor and radii need maker review"}


def replay(hist):
    """spec from a history()"""
    f = hist["features"]
    base = f[0]
    spec = {"name": hist.get("name", "part"), "t": base["t"], "material": base["material"], "k": base["k"], "w": base["width"],
            "segments": [base["length"]], "widths": [base["width"]], "bends": [], "cutouts": []}
    for x in f[1:]:
        if x["op"] in ("bend", "hem"):
            b = ({"hem": x["hem"], **({"gap": x["gap"]} if "gap" in x else {})} if x["op"] == "hem" else {"angle": x["angle"], "r": x["r"], "dir": x["dir"]})
            if "k" in x:
                b["k"] = x["k"]
            spec["bends"].append(b)
        elif x["op"] == "flange":
            spec["segments"].append(x["length"])
            spec["widths"].append(x["width"])
        elif x["op"] == "relief":
            spec["relief"] = x["depth"]
        elif x["op"] in ("hole", "slot"):
            spec["cutouts"].append({k: x[k] for k in ("seg", "x", "y", "d", "w", "h") if k in x})
    spec["w"] = max(spec["widths"])
    return spec
