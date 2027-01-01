"""Verb `cam`: 2.5D milling CAM. From a part's 2D regions (shapely polygons, a build123d planar face or a DXF) it makes profile passes with
tool-radius offset, lead arcs, tabs and depth steps; pockets by contour-parallel offsets or by an adaptive pass that bounds the tool's engagement angle;
G81/G83 drilling; feeds and speeds from surface speed and chip load with radial chip thinning; a GRBL/LinuxCNC-style G-code writer and parser
(G21 G17 G90, G2/G3 with I J); a distance-field dexel simulator that replays the G-code to find stock left, gouges, the engagement angle of every
move and a Kienzle cutting force; and a cycle time with acceleration limits. Simulation only, nothing cut; check on your machine's controller
before running.

Sources (see docs/benchmarks/cam.md): chip thinning from the Harvey Performance HEM Guidebook (2017) and Tormach (2024); Kienzle constants from the
ISCAR material group table (2021); the adaptive pass is this module's own engagement search (the idea of bounding engagement is the one behind
FreeCAD CAM Adaptive by Kresimir Tusek, LGPL-2.1; no code is taken from it). Offsets use shapely/GEOS, already a core dependency.
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass

import numpy as np

NOTE = "simulation only, nothing cut; check on your machine's controller before running"

# Kienzle constants kc1.1 (N/mm^2, at h = b = 1 mm) and mc. Only cited table rows; scatter between tables is large (see the two aluminium rows).
MATERIALS = {
    "6061-T6": {"kc11_N_mm2": 800.0, "mc": 0.25, "hardness_HB": 100,
                "source": "ISCAR 'Materials and grades: material groups' (DIN/ISO 513, VDI 3323), group 22 Aluminum-wrought alloy, hardenable; "
                          "https://www.iscar.com/lms/wp-content/uploads/2021/04/Materials-group.pdf (PDF created 2021-04-08)"},
    "aluminium-wrought-suhner": {"kc11_N_mm2": 600.0, "mc": 0.25,
                                 "source": "SUHNER machining formula sheet, 'Aluminum wrought alloys <450'; "
                                           "https://www.suhner-machining.com/fileadmin/user_upload/Machining-Spindeln/MACH-Formeln-Kalkulator_EN.pdf"},
}


# ---------------------------------------------------------------- feeds, speeds, chip thinning, Kienzle

def engagement_deg(ae, d):
    """tool engagement angle (deg) of a peripheral cut of radial width ae with a cutter of diameter d: acos(1 - 2 ae / d), 180 at ae >= d"""
    if ae >= d:
        return 180.0
    return math.degrees(math.acos(1.0 - 2.0 * ae / d))


def ae_for_engagement(phi_deg, d):
    """radial width that gives an engagement angle phi on a straight wall"""
    return 0.5 * d * (1.0 - math.cos(math.radians(min(phi_deg, 180.0))))


def chip_thinning_factor(ae, d):
    """radial chip thinning factor: feed per tooth / max chip thickness = d / (2 sqrt(d ae - ae^2)) for ae < d/2, else 1 (Harvey HEM Guidebook form)"""
    if ae >= 0.5 * d:
        return 1.0
    return d / (2.0 * math.sqrt(d * ae - ae * ae))


def adjusted_chipload(ct, ae, d, cap=4.0):
    """feed per tooth that keeps the max chip thickness at ct when the radial width is ae (factor capped at `cap`)"""
    return ct * min(chip_thinning_factor(ae, d), cap)


def spindle_rpm(vc_m_min, d):
    return 1000.0 * vc_m_min / (math.pi * d)


def kienzle_kc(h, kc11, mc):
    """specific cutting force kc = kc1.1 * h^-mc (N/mm^2, h in mm)"""
    return kc11 * h ** (-mc)


def kienzle_fc(h, b, kc11, mc):
    """tangential cutting force on one edge: Fc = kc1.1 * b * h^(1 - mc) (N)"""
    return kc11 * b * h ** (1.0 - mc) if h > 0 else 0.0


@dataclass
class Tool:
    id: int
    d: float
    flutes: int = 3
    kind: str = "endmill"          # endmill | drill
    vc_m_min: float = 0.0          # surface speed: from your tool maker's chart
    fz_mm: float = 0.0             # chip load per tooth at >= 50 % radial engagement (endmill)
    fn_mm: float = 0.0             # feed per revolution (drill)
    max_rpm: float = 24000.0

    @property
    def r(self):
        return 0.5 * self.d

    @property
    def rpm(self):
        return min(spindle_rpm(self.vc_m_min, self.d), self.max_rpm) if self.vc_m_min > 0 else self.max_rpm

    def feed(self, ae=None):
        """mm/min at radial width ae (chip-thinning adjusted); drill: rpm * fn"""
        if self.kind == "drill":
            return self.rpm * self.fn_mm
        fz = self.fz_mm if ae is None else adjusted_chipload(self.fz_mm, ae, self.d)
        return self.rpm * self.flutes * fz


# ---------------------------------------------------------------- regions in

def regions_from(src, tol=0.01):
    """shapely Polygon/MultiPolygon, [[x, y], ...], {"polygon", "holes"}, a build123d Face, or a DXF path -> shapely (Multi)Polygon"""
    from shapely.geometry import Polygon, MultiPolygon
    from shapely.geometry.base import BaseGeometry
    if isinstance(src, BaseGeometry):
        return src
    if isinstance(src, dict):
        if "dxf" in src:
            return regions_from(src["dxf"], tol)
        return Polygon(src["polygon"], src.get("holes", []))
    if isinstance(src, str):
        return _dxf_regions(src, tol)
    if isinstance(src, (list, tuple)):
        return Polygon(src)
    if hasattr(src, "outer_wire"):                      # build123d Face on a plane parallel to XY
        def wire_pts(w):
            pts = []
            for e in w.edges():
                n = max(2, int(e.length / 0.25) + 1) if e.geom_type != "LINE" else 2
                ps = [e.position_at(t) for t in np.linspace(0, 1, n)]
                pts += [(p.X, p.Y) for p in ps[:-1]]
            return pts
        return Polygon(wire_pts(src.outer_wire()), [wire_pts(w) for w in src.inner_wires()])
    raise TypeError(f"cannot read regions from {type(src).__name__}")


def _dxf_regions(path, tol):
    """every closed part in the file, in mm whatever unit the DXF declares; a contour that does not close or crosses itself is refused by name"""
    from shapely.ops import unary_union
    from ..core.jobs import BadJob
    from .buildable import UNIT_MM, read_cut_dxf
    r = read_cut_dxf(path, tol=min(tol, 0.005))
    bad = [q for q in r["problems"] if "$INSUNITS" not in q]
    if r["insunits"] not in (0, 6, *UNIT_MM):
        bad += r["problems"]
    if bad or not r["parts"]:
        raise BadJob(f"cam: {path}: " + ("; ".join(bad[:5]) or "no closed contour"))
    return unary_union(r["parts"])


def demo_bracket():
    """a generic 80 x 50 x 6 mm plate bracket: rounded outline, a 40 x 20 lightening pocket 4 mm deep, four 5.5 mm holes (not any private design)"""
    from shapely.geometry import box, Point
    outline = box(-36, -21, 36, 21).buffer(4, quad_segs=16)                      # 80 x 50 with R4 corners
    pocket = box(-16, -6, 16, 6).buffer(4, quad_segs=16)                         # 40 x 20 with R4 corners
    holes = [(-30.0, -15.0), (30.0, -15.0), (-30.0, 15.0), (30.0, 15.0)]
    return outline, pocket, holes


# ---------------------------------------------------------------- geometry: arcs from polylines

def _circle3(a, b, c):
    ax, ay = a
    bx, by = b
    cx, cy = c
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)


def fit_arcs(pts, tol=0.01, min_pts=4, rmax=2000.0, max_turn=math.radians(25)):
    """greedy fit of a polyline into lines and circular arcs: an arc is kept while every vertex lies within tol of the circle through the run's
    first, middle and last points, no chord's sagitta exceeds tol, and the run turns one way only, by at most max_turn per vertex. Returns [{"k": "L"|"A", "a", "b", "c", "ccw"}]."""
    p = np.asarray(pts, float)
    n = len(p)
    out, i = [], 0
    while i < n - 1:
        best = None
        j = i + min_pts - 1
        while j < n:
            seg = p[i:j + 1]
            c = _circle3(seg[0], seg[len(seg) // 2], seg[-1])
            if c is None or c[2] > rmax:
                break
            if np.abs(np.hypot(seg[:, 0] - c[0], seg[:, 1] - c[1]) - c[2]).max() > tol:
                break
            v = np.diff(seg, axis=0)
            if (np.einsum("ij,ij->i", v, v)).max() / (8.0 * c[2]) > tol:      # a chord's sagitta: the arc must stay within tol of the polyline
                break
            cr = v[:-1, 0] * v[1:, 1] - v[:-1, 1] * v[1:, 0]
            if not (np.all(cr > 0) or np.all(cr < 0)):
                break
            dt = np.arctan2(cr, (v[:-1] * v[1:]).sum(1))
            if np.abs(dt).max() > max_turn or abs(dt.sum()) > 2 * math.pi - 0.3:
                break
            best = (j, c, bool(cr[0] > 0))
            j += 1
        if best:
            j, c, ccw = best
            out.append({"k": "A", "a": tuple(p[i]), "b": tuple(p[j]), "c": (c[0], c[1]), "ccw": ccw})
            i = j
        else:
            out.append({"k": "L", "a": tuple(p[i]), "b": tuple(p[i + 1])})
            i += 1
    return out


def _prim_len(q):
    if q["k"] == "L":
        return math.dist(q["a"], q["b"])
    return _arc_r(q) * _arc_sweep(q)


def _arc_r(q):
    return math.dist(q["a"], q["c"])


def _arc_sweep(q):
    a0 = math.atan2(q["a"][1] - q["c"][1], q["a"][0] - q["c"][0])
    a1 = math.atan2(q["b"][1] - q["c"][1], q["b"][0] - q["c"][0])
    s = (a1 - a0) % (2 * math.pi) if q["ccw"] else (a0 - a1) % (2 * math.pi)
    return s if s > 1e-9 else 2 * math.pi


def _prim_at(q, t):
    """point at fraction t of primitive q"""
    if q["k"] == "L":
        return (q["a"][0] + t * (q["b"][0] - q["a"][0]), q["a"][1] + t * (q["b"][1] - q["a"][1]))
    a0 = math.atan2(q["a"][1] - q["c"][1], q["a"][0] - q["c"][0])
    ang = a0 + (1 if q["ccw"] else -1) * t * _arc_sweep(q)
    r = _arc_r(q)
    return (q["c"][0] + r * math.cos(ang), q["c"][1] + r * math.sin(ang))


def _split_prim(q, t0, t1):
    a, b = _prim_at(q, t0), _prim_at(q, t1)
    return dict(q, a=a, b=b)


def _ring_start_on_longest_edge(coords, ccw):
    """closed ring -> open point list starting and ending at the middle of its longest straight edge, oriented ccw or cw"""
    c = np.asarray(coords, float)
    if math.dist(c[0], c[-1]) < 1e-9:
        c = c[:-1]
    area2 = np.sum(c[:, 0] * np.roll(c[:, 1], -1) - np.roll(c[:, 0], -1) * c[:, 1])
    if (area2 > 0) != ccw:
        c = c[::-1]
    e = np.hypot(*(np.roll(c, -1, 0) - c).T)
    k = int(np.argmax(e))
    mid = 0.5 * (c[k] + c[(k + 1) % len(c)])
    c = np.roll(c, -(k + 1), axis=0)
    return np.vstack([mid, c, mid])


# ---------------------------------------------------------------- move list

def _mv(kind, a, b, feed=None, tag="cut", **kw):
    d = {"type": kind, "start": tuple(map(float, a)), "end": tuple(map(float, b)), "feed": feed, "tag": tag}
    d.update(kw)
    return d


class Program:
    """an ordered list of moves (rapid / line / arc / cycle / tool) that the writer turns into G-code"""

    def __init__(self, safe_z=5.0, clear_z=1.0):
        self.moves, self.tools, self.pos = [], {}, (0.0, 0.0, safe_z)
        self.safe_z, self.clear_z, self.tool = safe_z, clear_z, None

    def use(self, tool):
        if self.tool is not tool:
            self.tools[tool.id] = tool
            self.moves.append({"type": "tool", "tool": tool.id, "rpm": round(tool.rpm)})
            self.tool = tool

    def rapid(self, x=None, y=None, z=None, tag="rapid"):
        x = self.pos[0] if x is None else x
        y = self.pos[1] if y is None else y
        z = self.pos[2] if z is None else z
        if math.dist(self.pos, (x, y, z)) > 1e-9:
            self.moves.append(_mv("rapid", self.pos, (x, y, z), tag=tag))
            self.pos = (x, y, z)

    def line(self, x, y, z, feed, tag="cut"):
        if math.dist(self.pos, (x, y, z)) > 1e-9:
            self.moves.append(_mv("line", self.pos, (x, y, z), feed, tag))
            self.pos = (float(x), float(y), float(z))

    def arc(self, x, y, z, cx, cy, ccw, feed, tag="cut"):
        self.moves.append(_mv("arc", self.pos, (x, y, z), feed, tag, center=(float(cx), float(cy)), cw=not ccw))
        self.pos = (float(x), float(y), float(z))

    def prims(self, prims, z, feed, tag="cut"):
        for q in prims:
            if q["k"] == "L":
                self.line(q["b"][0], q["b"][1], z, feed, tag)
            else:
                self.arc(q["b"][0], q["b"][1], z, q["c"][0], q["c"][1], q["ccw"], feed, tag)

    def go_to(self, x, y, z_cut, plunge_feed, tag="plunge"):
        """retract, rapid over, rapid down to clearance, feed down"""
        if math.dist(self.pos[:2], (x, y)) > 1e-9:
            self.rapid(z=self.safe_z)
            self.rapid(x, y)
        self.rapid(z=max(self.clear_z, z_cut + self.clear_z) if self.pos[2] > z_cut + self.clear_z else self.pos[2])
        self.line(x, y, z_cut, plunge_feed, tag)

    def helix(self, cx, cy, rh, z_from, z_to, feed, ramp_deg=3.0, tag="entry"):
        """helical entry: half-circle G3 arcs descending at ramp_deg, then one flat circle at z_to"""
        sx, sy = cx + rh, cy
        self.go_to(sx, sy, z_from, feed, tag)
        drop_per_half = math.pi * rh * math.tan(math.radians(ramp_deg))
        z, side = z_from, 1
        while z > z_to + 1e-9:
            z = max(z_to, z - drop_per_half)
            side = -side
            self.arc(cx + side * rh, cy, z, cx, cy, True, feed, tag)
        for _ in range(2):
            side = -side
            self.arc(cx + side * rh, cy, z_to, cx, cy, True, feed, tag)


# ---------------------------------------------------------------- operations

def _levels(z_top, z_bottom, stepdown):
    n = max(1, math.ceil((z_top - z_bottom) / stepdown - 1e-9))
    return [z_top - (z_top - z_bottom) * (k + 1) / n for k in range(n)]


def _lead(prims, lr, outside_ok):
    """tangent quarter-arc lead in/out on the left of travel; returns (lead_in_prim, lead_out_prim) or (None, None)"""
    p = np.array(prims[0]["a"])
    q0 = prims[0]
    t = np.array(_prim_at(q0, 1e-3)) - p
    t /= np.linalg.norm(t)
    n = np.array([-t[1], t[0]])
    while lr > 0.2:
        c = p + n * lr
        if outside_ok(c, lr):
            s, e = c - t * lr, c + t * lr
            return ({"k": "A", "a": tuple(s), "b": tuple(p), "c": tuple(c), "ccw": True},
                    {"k": "A", "a": tuple(p), "b": tuple(e), "c": tuple(c), "ccw": True})
        lr *= 0.7
    return None, None


def _tab_split(prims, n_tabs, tab_len):
    """split prims so each of n_tabs evenly spaced windows of length tab_len is its own run; returns [(prim, in_tab)]"""
    lens = [_prim_len(q) for q in prims]
    total = sum(lens)
    if n_tabs <= 0:
        return [(q, False) for q in prims]
    starts = np.concatenate([[0.0], np.cumsum(lens)[:-1]])
    lines = sorted((i for i, q in enumerate(prims) if q["k"] == "L" and lens[i] >= 1.5 * tab_len), key=lambda i: -lens[i])[:n_tabs]
    if len(lines) == n_tabs:                                     # tabs in the middle of the longest straight edges
        centres = [starts[i] + 0.5 * lens[i] for i in lines]
    else:                                                        # else evenly spaced
        centres = [(k + 0.5) * total / n_tabs for k in range(n_tabs)]
    wins = [(c - tab_len / 2, c + tab_len / 2) for c in centres]
    out, s0 = [], 0.0
    for q, L in zip(prims, lens):
        cuts = {0.0, 1.0}
        for a, b in wins:
            for s in (a, b):
                if s0 < s < s0 + L:
                    cuts.add((s - s0) / L)
        cuts = sorted(cuts)
        for t0, t1 in zip(cuts[:-1], cuts[1:]):
            mid = s0 + 0.5 * (t0 + t1) * L
            out.append((_split_prim(q, t0, t1) if (t0, t1) != (0.0, 1.0) else q, any(a <= mid <= b for a, b in wins)))
        s0 += L
    return out


def profile(prog, region, tool, side="outside", z_top=0.0, z_bottom=-6.0, stepdown=2.0, lead_r=None, tabs=0, tab_w=4.0, tab_h=1.5,
            tab_top=None, ae=None, fit_tol=0.01, tag="profile"):
    """contour pass around a region with tool-radius offset (climb: CW outside, CCW inside), lead arcs, depth steps and tabs"""
    from shapely.geometry import Point
    r = tool.r
    off = region.buffer(r if side == "outside" else -r, quad_segs=16)
    polys = list(getattr(off, "geoms", [off]))
    feed = tool.feed(ae if ae is not None else tool.d)
    plunge = 0.3 * feed
    lead_r = r if lead_r is None else lead_r
    tab_top = (z_bottom + tab_h) if tab_top is None else tab_top
    stats = {"loops": 0, "plunges": 0}
    for poly in polys:
        rings = [poly.exterior] if side == "outside" else [poly.exterior]
        for ring in rings:
            pts = _ring_start_on_longest_edge(ring.coords, ccw=(side != "outside"))
            prims = fit_arcs(pts, fit_tol)
            if side == "outside":                                # the tool swept around the lead circle may touch the part only at the start point
                ok = lambda c, lr: (not region.contains(Point(*c))) and region.distance(Point(*c)) >= lr + r - 1e-3
            else:
                ok = lambda c, lr: region.contains(Point(*c)) and region.boundary.distance(Point(*c)) >= lr + r - 1e-3
            lin, lout = _lead(prims, lead_r, ok)
            for z in _levels(z_top, z_bottom, stepdown):
                start = lin["a"] if lin else prims[0]["a"]
                prog.go_to(start[0], start[1], z, plunge, "plunge")
                stats["plunges"] += 1
                if lin:
                    prog.prims([lin], z, feed, tag)
                pieces = _tab_split(prims, tabs if z < tab_top - 1e-9 else 0, tab_w + tool.d)
                for q, in_tab in pieces:
                    zz = max(z, tab_top) if in_tab else z
                    if abs(prog.pos[2] - zz) > 1e-9:
                        prog.line(q["a"][0], q["a"][1], zz, plunge, "tab")
                    prog.prims([q], zz, feed, "tab" if in_tab else tag)
                if abs(prog.pos[2] - z) > 1e-9:
                    prog.line(prog.pos[0], prog.pos[1], z, plunge, "tab")
                if lout:
                    prog.prims([lout], z, feed, tag)
                stats["loops"] += 1
    prog.rapid(z=prog.safe_z)
    return stats


def _helix_site(feasible, r_tool):
    from shapely.ops import polylabel
    from shapely.geometry import Point
    polys = sorted(getattr(feasible, "geoms", [feasible]), key=lambda g: -g.area)
    g = polys[0]
    c = polylabel(g, 0.05)
    room = g.exterior.distance(c)
    for h in g.interiors:
        room = min(room, h.distance(c))
    rh = max(0.0, min(0.5 * r_tool, room - 0.05))
    return (c.x, c.y), rh


def pocket_offset(prog, region, tool, z_top=0.0, z_bottom=-4.0, stepdown=None, stepover=None, fit_tol=0.01, tag="pocket_offset"):
    """contour-parallel pocket: offsets of the region by r + k * stepover, cut from the inside out (climb), helical entry"""
    from shapely.geometry import LineString
    r = tool.r
    stepover = 0.4 * tool.d if stepover is None else stepover
    stepdown = (z_top - z_bottom) if stepdown is None else stepdown
    feasible = region.buffer(-r, quad_segs=16)
    loops = []
    k = 0
    while True:
        g = region.buffer(-(r + k * stepover), quad_segs=16)
        if g.is_empty:
            break
        loops.append([p for p in getattr(g, "geoms", [g])])
        k += 1
    feed = tool.feed(stepover)
    plunge = 0.3 * feed
    z_prev = z_top
    for z in _levels(z_top, z_bottom, stepdown):
        (cx, cy), rh = _helix_site(region.buffer(-(r + (len(loops) - 1) * stepover), quad_segs=16), r)
        if rh > 0.05:
            prog.helix(cx, cy, rh, z_prev + 0.5, z, plunge)
        else:
            prog.go_to(cx, cy, z, plunge)
        z_prev = z
        for li, polys in list(enumerate(loops))[::-1]:
            for poly in polys:
                for ring, ccw in [(poly.exterior, True)] + [(h, False) for h in poly.interiors]:
                    pts = _ring_start_on_longest_edge(ring.coords, ccw)
                    prims = fit_arcs(pts, fit_tol)
                    a = prims[0]["a"]
                    if LineString([prog.pos[:2], a]).within(feasible.buffer(1e-6)) and abs(prog.pos[2] - z) < 1e-9:
                        prog.line(a[0], a[1], z, feed, "link")
                    else:
                        prog.go_to(a[0], a[1], z, plunge)
                    prog.prims(prims, z, feed, f"{tag}_L{li}")
    prog.rapid(z=prog.safe_z)
    return {"loops": sum(len(p) for p in loops), "stepover": stepover}


# ---------------------------------------------------------------- distance-field dexel model (shared by the adaptive planner and the simulator)

class Dexels:
    """2.5D stock as one signed clearance field per cut level: S_l(x) = min over tool centres at level l of (|x - c| - r_tool); material at
    (x, z) is present iff x is in the stock outline and S_l(x) > eps for every level l <= z. Exact capsule sweeps, sub-pixel boundaries."""

    BIG = 1.0e6

    def __init__(self, bounds, px, stock=None, z_top=0.0, eps=3e-3):
        from shapely import contains_xy
        x0, y0, x1, y1 = bounds
        self.px, self.x0, self.y0 = px, x0, y0
        self.nx, self.ny = int(math.ceil((x1 - x0) / px)), int(math.ceil((y1 - y0) / px))
        self.xc = x0 + (np.arange(self.nx) + 0.5) * px
        self.yc = y0 + (np.arange(self.ny) + 0.5) * px
        self.z_top, self.eps = z_top, eps
        if stock is None:
            self.stock = np.ones((self.ny, self.nx), bool)
            self.stock_sdf = None
        else:
            import shapely
            X, Y = np.meshgrid(self.xc, self.yc)
            self.stock = contains_xy(stock, X, Y)
            sdf = np.where(self.stock, self.BIG, -self.BIG).astype(np.float32)   # exact signed distance near the outline, sub-pixel edges
            near = contains_xy(stock.boundary.buffer(3 * px), X, Y)
            d = shapely.distance(stock.boundary, shapely.points(X[near], Y[near]))
            sdf[near] = np.where(self.stock[near], d, -d)
            self.stock_sdf = sdf
        self.levels = {}
        self.H = np.full((self.ny, self.nx), z_top, np.float32)   # lowest cut over each pixel centre
        self.bbox = {}                                            # carved extent per level, to skip fields that cannot matter

    def level(self, z, create_exact=False, quantum=0.5):
        """field for the level that a cut at z carves into: exact for flat cuts; for ramps the nearest existing level at or above z,
        else a new level rounded up to `quantum` (less removal, never more)"""
        zk = round(z, 4)
        if create_exact:
            if zk not in self.levels:
                self.levels[zk] = np.full((self.ny, self.nx), self.BIG, np.float32)
            return zk
        above = [l for l in self.levels if l >= zk - 1e-6]
        if above:
            return min(above)
        zq = round(math.ceil(zk / quantum - 1e-9) * quantum, 4)
        if zq >= self.z_top:
            return None
        return self.level(zq, True)

    def carve(self, zl, a, b, r):
        if zl is None:
            return
        S = self.levels[zl]
        lo_x, hi_x = min(a[0], b[0]) - r - self.px, max(a[0], b[0]) + r + self.px
        lo_y, hi_y = min(a[1], b[1]) - r - self.px, max(a[1], b[1]) + r + self.px
        i0, i1 = max(0, int((lo_x - self.x0) / self.px)), min(self.nx, int((hi_x - self.x0) / self.px) + 1)
        j0, j1 = max(0, int((lo_y - self.y0) / self.px)), min(self.ny, int((hi_y - self.y0) / self.px) + 1)
        if i0 >= i1 or j0 >= j1:
            return
        X = self.xc[i0:i1][None, :]
        Y = self.yc[j0:j1][:, None]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        if L2 < 1e-18:
            d = np.hypot(X - a[0], Y - a[1])
        else:
            t = np.clip(((X - a[0]) * dx + (Y - a[1]) * dy) / L2, 0.0, 1.0)
            d = np.hypot(X - a[0] - t * dx, Y - a[1] - t * dy)
        np.minimum(S[j0:j1, i0:i1], (d - r).astype(np.float32), out=S[j0:j1, i0:i1])
        bb = self.bbox.get(zl)
        self.bbox[zl] = (lo_x, lo_y, hi_x, hi_y) if bb is None else (min(bb[0], lo_x), min(bb[1], lo_y), max(bb[2], hi_x), max(bb[3], hi_y))
        Hw = self.H[j0:j1, i0:i1]
        Hw[(d <= r) & (Hw > zl)] = zl

    def _sample(self, F, x, y):
        from scipy.ndimage import map_coordinates
        return map_coordinates(F, [(np.asarray(y) - self.y0) / self.px - 0.5, (np.asarray(x) - self.x0) / self.px - 0.5], order=1, mode="nearest")

    def in_stock(self, x, y):
        if self.stock_sdf is not None:
            return self._sample(self.stock_sdf, x, y) > 0
        i = np.clip(((np.asarray(x) - self.x0) / self.px).astype(int), 0, self.nx - 1)
        j = np.clip(((np.asarray(y) - self.y0) / self.px).astype(int), 0, self.ny - 1)
        return self.stock[j, i]

    def margin(self, x, y, z):
        """continuous material indicator: > 0 where material is present at (x, y) above z (mm of clearance to the nearest cut or edge)"""
        x, y = np.asarray(x, float), np.asarray(y, float)
        if z >= self.z_top - 1e-9:
            return np.full(x.shape, -1.0)
        g = self._sample(self.stock_sdf, x, y) if self.stock_sdf is not None else np.full(x.shape, self.BIG)
        if x.size:
            qx0, qx1, qy0, qy1 = x.min(), x.max(), y.min(), y.max()
        for zl, F in self.levels.items():
            bb = self.bbox.get(zl)
            if zl <= z + 1e-6 and bb is not None and bb[0] <= qx1 and qx0 <= bb[2] and bb[1] <= qy1 and qy0 <= bb[3]:
                g = np.minimum(g, self._sample(F, x, y) - self.eps)
        return g

    def material(self, x, y, z):
        return self.margin(x, y, z) > 0

    def top(self, x, y, z):
        """height of the material above the tool tip where material is present at (x, y, z): the lowest cut over that point (no level at or
        below z cut it there, else there would be no material), nearest pixel"""
        i = np.clip(((np.asarray(x) - self.x0) / self.px).astype(int), 0, self.nx - 1)
        j = np.clip(((np.asarray(y) - self.y0) / self.px).astype(int), 0, self.ny - 1)
        return np.maximum(self.H[j, i], z)

    def height(self):
        h = np.where(self.stock, self.z_top, np.nan)
        for zl, F in self.levels.items():
            h = np.where((F <= 0) & self.stock, np.fmin(h, zl), h)
        return h


N_ARC = 361                                                    # engagement samples on the front half of the cutter: 0.5 deg apart
_ALPHA = np.linspace(-0.5 * math.pi, 0.5 * math.pi, N_ARC)
_DA = math.pi / (N_ARC - 1)


def engaged(dex, p, heading, r, z):
    """material margin on the front half of the cutter at p moving along heading (rad); > 0 = engaged"""
    ang = heading + _ALPHA
    return dex.margin(p[0] + r * np.cos(ang), p[1] + r * np.sin(ang), z)


def arc_measure(g, f=None):
    """engaged angle (deg) from margins g sampled on the front half (last axis), with each sample interval split where the linear interpolant
    of g crosses zero; with f also the integral of f over the engaged part (per radian)."""
    g0, g1 = g[..., :-1], g[..., 1:]
    with np.errstate(divide="ignore", invalid="ignore"):
        tc = np.clip(np.where(g0 != g1, g0 / (g0 - g1), 0.5), 0.0, 1.0)
    both = (g0 > 0) & (g1 > 0)
    first = (g0 > 0) & ~(g1 > 0)
    last = ~(g0 > 0) & (g1 > 0)
    w = np.where(both, 1.0, np.where(first, tc, np.where(last, 1.0 - tc, 0.0)))
    deg = w.sum(-1) * math.degrees(_DA)
    if f is None:
        return deg
    f0, f1 = f[..., :-1], f[..., 1:]
    fm = np.where(both, 0.5 * (f0 + f1), np.where(first, f0 + (f1 - f0) * 0.5 * tc, f0 + (f1 - f0) * 0.5 * (1.0 + tc)))
    return deg, (w * fm).sum(-1) * _DA


def engagement_of(g):
    return float(arc_measure(np.asarray(g, float)))


# ---------------------------------------------------------------- adaptive clearing (own algorithm)

def adaptive(prog, region, tool, z_top=0.0, z_bottom=-4.0, stepdown=None, max_engagement_deg=70.0, margin_deg=5.0, stock_to_leave=0.2,
             step=None, px=0.1, min_engagement_deg=2.0, tag="adaptive", max_steps=200000):
    """engagement-bounded clearing. At each step the heading is searched from 'into the cleared side' towards 'into the material' and set where
    the engagement measured on a distance-field model of the stock first reaches (limit - margin); bisection keeps the chosen heading below it.
    Material stays on the right (climb with M3). Restarts are placed in cleared air next to the material that is left. One helix per level."""
    from shapely import contains_xy
    from shapely.prepared import prep
    from scipy.ndimage import distance_transform_edt
    r = tool.r
    step = 0.08 * tool.d if step is None else step
    target = max_engagement_deg - margin_deg
    stepdown = (z_top - z_bottom) if stepdown is None else stepdown
    feasible = region.buffer(-(r + stock_to_leave), quad_segs=16)
    if feasible.is_empty:
        return {"error": "region too small for the tool"}
    pf = prep(feasible)
    ae = ae_for_engagement(target, tool.d)
    feed = tool.feed(ae)
    plunge = 0.3 * feed
    xb = region.bounds
    stats = {"chains": 0, "steps": 0, "target_engagement_deg": target, "limit_deg": max_engagement_deg, "ae_equiv_mm": round(ae, 3),
             "feed_mm_min": round(feed, 1), "levels": []}
    goal = region.buffer(-stock_to_leave - 2 * px, quad_segs=16)
    for z in _levels(z_top, z_bottom, stepdown):
        dex = Dexels((xb[0] - r - 2, xb[1] - r - 2, xb[2] + r + 2, xb[3] + r + 2), px, None, z_top)
        zl = dex.level(z, create_exact=True)
        X, Y = np.meshgrid(dex.xc, dex.yc)
        goal_mask = contains_xy(goal, X, Y)
        feas_mask = contains_xy(feasible.buffer(-px), X, Y)
        (cx, cy), rh = _helix_site(feasible, r)
        prog.helix(cx, cy, rh, z_top + 0.5 if not stats["levels"] else z + stepdown + 0.2, z, plunge)
        n_seg = 48
        for k in range(n_seg):
            a0, a1 = 2 * math.pi * k / n_seg, 2 * math.pi * (k + 1) / n_seg
            dex.carve(zl, (cx + rh * math.cos(a0), cy + rh * math.sin(a0)), (cx + rh * math.cos(a1), cy + rh * math.sin(a1)), r)
        p, hd = np.array([cx + rh, cy]), 0.5 * math.pi
        ignore = np.zeros_like(goal_mask)
        restarts, level_steps = 0, 0
        while True:
            # ---- one chain
            chain = [tuple(p)]
            cut, idle, last_prog = 0, 0, 0
            idle_max = max(3, int(2.5 * tool.d / step))
            while level_steps < max_steps:
                th = np.radians(np.arange(150, -151, -10.0))
                cand = p[None, :] + step * np.stack([np.cos(hd + th), np.sin(hd + th)], 1)
                feas = contains_xy(feasible, cand[:, 0], cand[:, 1])
                ang = (hd + th)[:, None] + _ALPHA[None, :]
                pts_x = cand[:, 0:1] + r * np.cos(ang)
                pts_y = cand[:, 1:2] + r * np.sin(ang)
                e = arc_measure(dex.margin(pts_x.ravel(), pts_y.ravel(), z).reshape(pts_x.shape))
                e = np.where(feas, e, np.inf)
                if e[0] >= target:
                    break                                           # squeezed: even turning hard left is too much
                hit = np.nonzero(e >= target)[0]
                if len(hit):
                    lo, hi = th[hit[0] - 1], th[hit[0]]
                    for _ in range(7):
                        mid = 0.5 * (lo + hi)
                        q = p + step * np.array([math.cos(hd + mid), math.sin(hd + mid)])
                        if not pf.contains_properly(_pt(q)):
                            hi = mid
                            continue
                        em = engagement_of(engaged(dex, q, hd + mid, r, z))
                        if em >= target:
                            hi = mid
                        else:
                            lo = mid
                    t_sel = lo
                else:
                    ef = np.where(np.isfinite(e), e, -1)
                    if ef.max() < min_engagement_deg:
                        break                                       # nothing left to cut here
                    t_sel = th[int(np.argmax(ef))]
                q = p + step * np.array([math.cos(hd + t_sel), math.sin(hd + t_sel)])
                if not pf.contains_properly(_pt(q)):
                    break
                ang = hd + t_sel + _ALPHA                           # progress: material inside the goal region (not the stock to leave)
                gx, gy = q[0] + r * np.cos(ang), q[1] + r * np.sin(ang)
                gi = np.clip(((gx - dex.x0) / px).astype(int), 0, dex.nx - 1)
                gj = np.clip(((gy - dex.y0) / px).astype(int), 0, dex.ny - 1)
                if engagement_of(np.where(goal_mask[gj, gi], dex.margin(gx, gy, z), -1.0)) < min_engagement_deg:
                    idle += 1
                    if idle >= idle_max:
                        break
                else:
                    idle = 0
                    last_prog = len(chain)
                dex.carve(zl, p, q, r)
                hd += t_sel
                p = q
                chain.append(tuple(p))
                cut += 1
                level_steps += 1
            if len(chain) > 1:
                prog.line(chain[0][0], chain[0][1], z, feed, tag) if math.dist(prog.pos[:2], chain[0]) > 1e-9 else None
                for c in chain[1:]:
                    prog.line(c[0], c[1], z, feed, tag)
                stats["chains"] += 1
                stats["steps"] += len(chain) - 1
            # ---- restart in air next to material that is left
            mat = dex.stock & (dex.levels[zl] > dex.eps)
            left = mat & goal_mask & ~ignore
            if left.sum() * px * px < 0.05 or restarts > 400:
                break
            d_all = distance_transform_edt(~mat) * px
            d_left, ind = distance_transform_edt(~left, return_indices=True)
            d_left *= px
            cand = feas_mask & (d_all > r + 1.5 * px) & (d_left < r + 4 * px)
            if not cand.any():
                break
            jj, ii = np.nonzero(cand)
            dist = np.hypot(dex.xc[ii] - p[0], dex.yc[jj] - p[1])
            k = int(np.argmin(dist))
            q = np.array([dex.xc[ii[k]], dex.yc[jj[k]]])
            tj, ti = ind[0][jj[k], ii[k]], ind[1][jj[k], ii[k]]
            v = np.array([dex.xc[ti] - q[0], dex.yc[tj] - q[1]])
            hd = math.atan2(v[1], v[0]) + 0.5 * math.pi
            if last_prog == 0:
                ignore |= np.hypot(X - chain[0][0], Y - chain[0][1]) < r + 2 * step     # no progress from this start: do not try that patch again
            prog.go_to(q[0], q[1], z, plunge, "link")
            p = q
            restarts += 1
        mat = dex.stock & (dex.levels[zl] > dex.eps)
        stats["levels"].append({"z": z, "restarts": restarts, "left_mm2_in_goal": round(float((mat & goal_mask).sum()) * px * px, 3)})
    prog.rapid(z=prog.safe_z)
    return stats


def _pt(q):
    from shapely.geometry import Point
    return Point(float(q[0]), float(q[1]))


def drill(prog, tool, points, z_bottom, z_top=0.0, peck=None, r_plane=1.0, tag="drill"):
    """G81 (peck None) or G83 cycle over points"""
    prog.use(tool)
    prog.rapid(z=prog.safe_z)
    prog.moves.append({"type": "cycle", "code": 83 if peck else 81, "points": [tuple(map(float, p)) for p in points], "z": float(z_bottom),
                       "r": float(z_top + r_plane), "q": peck, "feed": tool.feed(), "tag": tag})
    prog.pos = (points[-1][0], points[-1][1], prog.safe_z)
    return {"holes": len(points), "cycle": "G83" if peck else "G81"}


# ---------------------------------------------------------------- G-code writer and parser

def _f(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def write_gcode(prog, title="phlasma cam"):
    out = [f"({title})", f"({NOTE})", "(units mm, XY plane, absolute, arcs centre I J incremental from the arc start)"]
    for t in prog.tools.values():
        out.append(f"(T{t.id} D={_f(t.d)} Z={t.flutes} kind={t.kind})")
    out += ["G21 G17 G90 G94", "G40 G49 G80", f"G0 Z{_f(prog.safe_z)}"]
    tag, F, motion = None, None, None
    for m in prog.moves:
        if m["type"] == "tool":
            out += [f"T{m['tool']} M6", f"S{m['rpm']} M3"]
            motion = None
            continue
        if m.get("tag") != tag:
            tag = m.get("tag")
            out.append(f"(tag {tag})")
        if m["type"] == "cycle":
            p0 = m["points"][0]
            q = f" Q{_f(m['q'])}" if m["q"] else ""
            out.append(f"G98 G{m['code']} X{_f(p0[0])} Y{_f(p0[1])} Z{_f(m['z'])} R{_f(m['r'])}{q} F{_f(round(m['feed'], 1))}")
            out += [f"X{_f(p[0])} Y{_f(p[1])}" for p in m["points"][1:]]
            out.append("G80")
            motion, F = None, round(m["feed"], 1)
            continue
        s, e = m["start"], m["end"]
        words = []
        code = {"rapid": "G0", "line": "G1"}.get(m["type"]) or ("G2" if m["cw"] else "G3")
        if code != motion or code in ("G2", "G3"):
            words.append(code)
            motion = code
        for ax, i in (("X", 0), ("Y", 1), ("Z", 2)):
            if _f(e[i]) != _f(s[i]) or (code in ("G2", "G3") and ax != "Z"):
                words.append(f"{ax}{_f(e[i])}")
        if m["type"] == "arc":
            sx, sy = float(_f(s[0])), float(_f(s[1]))
            words += [f"I{_f(m['center'][0] - sx)}", f"J{_f(m['center'][1] - sy)}"]
        if m["type"] != "rapid" and m["feed"] is not None and (F is None or abs(m["feed"] - F) > 1e-6):
            words.append(f"F{_f(round(m['feed'], 1))}")
            F = round(m["feed"], 1)
        if len(words) > (1 if words and words[0].startswith("G") else 0):
            out.append(" ".join(words))
    if not prog.moves or prog.pos[2] < prog.safe_z - 1e-9:
        out.append(f"G0 Z{_f(prog.safe_z)}")
    out += ["M5", "M30"]
    return "\n".join(out) + "\n"


_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")


def parse_gcode(text):
    """own parser for the dialect above: G0/G1/G2/G3 (I J incremental, optional Z = helix), G81/G83 with G98/G99 R Q expanded into moves,
    G20/G21, T M6, S, F, '(tag x)' comments. Returns {"moves", "tools", "errors"}; moves carry start, end, centre, feed, rpm, tool, tag, line."""
    st = {"pos": [0.0, 0.0, 0.0], "motion": None, "F": None, "S": 0.0, "T": None, "tag": None, "scale": 1.0, "ret": 98, "cyc": {}, "abs": True}
    moves, tools, errors = [], {}, []
    for ln, raw in enumerate(text.splitlines(), 1):
        comments = re.findall(r"\(([^)]*)\)", raw)
        for c in comments:
            mt = re.match(r"\s*T(\d+)\s+D=([\d.]+)\s+Z=(\d+)\s+kind=(\w+)", c)
            if mt:
                tools[int(mt.group(1))] = {"d": float(mt.group(2)), "flutes": int(mt.group(3)), "kind": mt.group(4)}
            mg = re.match(r"\s*tag\s+(\S+)", c)
            if mg:
                st["tag"] = mg.group(1)
        line = re.sub(r"\([^)]*\)", "", raw).split(";")[0].upper().strip()
        if not line:
            continue
        words = [(a, float(b)) for a, b in _WORD.findall(line)]
        g = [int(round(v)) if abs(v - round(v)) < 1e-9 else v for a, v in words if a == "G"]
        w = {a: v for a, v in words if a != "G"}
        for code in g:
            if code == 20:
                st["scale"] = 25.4
            elif code == 21:
                st["scale"] = 1.0
            elif code == 91:
                errors.append(f"line {ln}: G91 not supported")
            elif code in (98, 99):
                st["ret"] = code
            elif code in (0, 1, 2, 3, 80, 81, 83):
                st["motion"] = None if code == 80 else code
        sc = st["scale"]
        if "F" in w:
            st["F"] = w["F"] * sc
        if "S" in w:
            st["S"] = w["S"]
        if "T" in w:
            st["T"] = int(w["T"])
        axes = {k: w[k] * sc for k in "XYZ" if k in w}
        if not axes or st["motion"] is None:
            continue
        base = {"feed": st["F"], "rpm": st["S"], "tool": st["T"], "tag": st["tag"], "line": ln}
        mo = st["motion"]
        if mo in (81, 83):
            cy = st["cyc"]
            for k in ("Z", "R", "Q"):
                if k in w:
                    cy[k] = w[k] * sc
            x, y = axes.get("X", st["pos"][0]), axes.get("Y", st["pos"][1])
            z_init = st["pos"][2] if "init" not in cy or "R" in w else cy["init"]
            cy["init"] = z_init
            seq = [("rapid", (x, y, z_init)), ("rapid", (x, y, cy["R"]))]
            if mo == 81 or not cy.get("Q"):
                seq.append(("line", (x, y, cy["Z"])))
            else:
                d = cy["R"]
                while d > cy["Z"] + 1e-9:
                    d_new = max(cy["Z"], d - cy["Q"])
                    if d < cy["R"] - 1e-9:
                        seq.append(("rapid", (x, y, d + 0.2)))
                    seq.append(("line", (x, y, d_new)))
                    seq.append(("rapid", (x, y, cy["R"])))
                    d = d_new
            seq.append(("rapid", (x, y, z_init if st["ret"] == 98 else cy["R"])))
            for kind, e in seq:
                if math.dist(st["pos"], e) > 1e-12:
                    moves.append(dict(base, type=kind, start=tuple(st["pos"]), end=tuple(e), drill=True))
                    st["pos"] = list(e)
            continue
        end = [axes.get("X", st["pos"][0]), axes.get("Y", st["pos"][1]), axes.get("Z", st["pos"][2])]
        if mo in (2, 3):
            if "I" not in w and "J" not in w:
                errors.append(f"line {ln}: arc without I/J")
                continue
            c = (st["pos"][0] + w.get("I", 0.0) * sc, st["pos"][1] + w.get("J", 0.0) * sc)
            rs, re_ = math.dist(st["pos"][:2], c), math.dist(end[:2], c)
            moves.append(dict(base, type="arc", start=tuple(st["pos"]), end=tuple(end), center=c, cw=(mo == 2), r_start=rs, r_end=re_))
        elif math.dist(st["pos"], end) > 1e-12:
            moves.append(dict(base, type="rapid" if mo == 0 else "line", start=tuple(st["pos"]), end=tuple(end)))
        st["pos"] = end
    return {"moves": moves, "tools": tools, "errors": errors}


def arc_points(m, max_seg):
    """points along a parsed arc (incl. start and end), z linear in angle"""
    c, s, e = m["center"], m["start"], m["end"]
    r = m.get("r_start", math.dist(s[:2], c))
    a0 = math.atan2(s[1] - c[1], s[0] - c[0])
    a1 = math.atan2(e[1] - c[1], e[0] - c[0])
    sw = (a0 - a1) % (2 * math.pi) if m["cw"] else (a1 - a0) % (2 * math.pi)
    if sw < 1e-9:
        sw = 2 * math.pi
    n = max(1, int(math.ceil(r * sw / max_seg)))
    t = np.linspace(0, 1, n + 1)
    ang = a0 + (-1 if m["cw"] else 1) * sw * t
    re_ = m.get("r_end", r)
    rr = r + (re_ - r) * t
    pts = np.stack([c[0] + rr * np.cos(ang), c[1] + rr * np.sin(ang), s[2] + (e[2] - s[2]) * t], 1)
    pts[-1] = e
    return pts


def move_length(m):
    if m["type"] == "arc":
        p = arc_points(m, 0.05)
        return float(np.sum(np.linalg.norm(np.diff(p, axis=0), axis=1)))
    return math.dist(m["start"], m["end"])


# ---------------------------------------------------------------- simulator

def simulate(parsed, stock, z_top=0.0, px=0.1, sub=None, kc11=800.0, mc=0.25, margin=2.0, skip_tags=()):
    """replay parsed G-code on a Dexels model. Per cutting move: max engagement (deg, front half of the cutter), mean and peak tangential
    force (Kienzle, straight flutes, b = local axial depth), removed area. Flat-bottom tools only (drill points modelled flat)."""
    tools = parsed["tools"]
    rmax = max(t["d"] for t in tools.values()) / 2 if tools else 3.0
    x0, y0, x1, y1 = stock.bounds
    dex = Dexels((x0 - rmax - margin, y0 - rmax - margin, x1 + rmax + margin, y1 + rmax + margin), px, stock, z_top)
    for m in parsed["moves"]:                                      # flat cutting levels first, exact
        if m["type"] in ("line", "arc") and abs(m["start"][2] - m["end"][2]) < 1e-9 and m["end"][2] < z_top - 1e-9:
            dex.level(m["end"][2], create_exact=True)
    sub = px * 1.25 if sub is None else sub
    per_move = []
    for idx, m in enumerate(parsed["moves"]):
        t = tools.get(m["tool"], {"d": 2 * rmax, "flutes": 2})
        r, z_fl = t["d"] / 2, t.get("flutes", 2)
        if m["type"] == "arc":
            pts = arc_points(m, sub)
        else:
            L = math.dist(m["start"], m["end"])
            n = max(1, int(math.ceil(L / sub)))
            pts = np.array(m["start"])[None, :] + np.linspace(0, 1, n + 1)[:, None] * (np.array(m["end"]) - np.array(m["start"]))[None, :]
        rec = {"i": idx, "line": m["line"], "tag": m["tag"], "type": m["type"], "eng_max": 0.0, "f_mean_max": 0.0, "f_peak_max": 0.0}
        fz = (m["feed"] or 0.0) / max(1e-9, m["rpm"] * z_fl) if m["type"] != "rapid" else 0.0
        for a, b in zip(pts[:-1], pts[1:]):
            zc = max(a[2], b[2])
            if zc >= z_top - 1e-9:
                continue
            vertical = math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-9
            flat = abs(a[2] - b[2]) < 1e-9
            zl = None if m["type"] == "rapid" else dex.level(min(a[2], b[2]) if vertical else zc, create_exact=flat or vertical)   # a flat tool plunging straight down cuts to its tip
            dxy = b[:2] - a[:2]
            if m["type"] != "rapid" and np.hypot(*dxy) > 1e-9:
                hd = math.atan2(dxy[1], dxy[0])
                ang = hd + _ALPHA
                qx, qy = b[0] + r * np.cos(ang), b[1] + r * np.sin(ang)
                g = dex.margin(qx, qy, b[2])
                mask = g > 0
                if mask.any():
                    ap = dex.top(qx, qy, b[2]) - b[2]
                    h = fz * np.cos(_ALPHA)
                    f = kc11 * ap * np.clip(h, 0, None) ** (1 - mc)
                    e, fi = arc_measure(g, f)
                    f_mean = z_fl / (2 * math.pi) * float(fi)
                    f = np.where(mask, f, 0.0)
                    rec["eng_max"] = max(rec["eng_max"], float(e))
                    rec["f_mean_max"] = max(rec["f_mean_max"], f_mean)
                    rec["f_peak_max"] = max(rec["f_peak_max"], _peak_force(f, z_fl))
            elif m["type"] == "rapid" and zc < z_top - 1e-9:
                ang = np.linspace(0, 2 * math.pi, 73)
                if dex.material(np.r_[b[0], b[0] + 0.98 * r * np.cos(ang)], np.r_[b[1], b[1] + 0.98 * r * np.sin(ang)], min(a[2], b[2])).any():
                    rec["rapid_into_material"] = True
            if m["type"] != "rapid":                                # rapids are checked for collisions above, not cut
                dex.carve(zl, a[:2], b[:2], r)
        per_move.append(rec)
    return dex, per_move


def _peak_force(f_front, z):
    """max over cutter rotation of the summed tangential force of z evenly spaced edges; f_front sampled on the front half (0.5 deg)"""
    full = np.zeros(720)
    full[:N_ARC] = f_front                                         # index 0 = -90 deg; 360 samples = 180 deg
    idx = (np.arange(720)[:, None] + _pitch_idx(z)[None, :]) % 720
    return float(full[idx].sum(1).max())


_PITCH = {}


def _pitch_idx(z):
    if z not in _PITCH:
        _PITCH[z] = np.round(np.arange(z) * 720 / z).astype(int)
    return _PITCH[z]


def check_region(dex, expected, tol_xy):
    """compare the simulated height map with an expected-floor function. expected: list of (shapely geom, floor z); outside all of them the
    floor is z_top. Pixels within tol_xy of any boundary are not judged. Returns gouge and stock-left pixel counts and areas."""
    from shapely import contains_xy
    X, Y = np.meshgrid(dex.xc, dex.yc)
    h = dex.height()
    exp = np.full(h.shape, dex.z_top)
    band = np.zeros(h.shape, bool)
    for g, zf in expected:
        exp = np.where(contains_xy(g, X, Y), np.minimum(exp, zf) if zf is not None else -np.inf, exp)
        band |= contains_xy(g.boundary.buffer(tol_xy), X, Y)
    judged = dex.stock & ~band
    gouge = judged & np.isfinite(exp) & (h < exp - 1e-6)
    left = judged & np.isfinite(exp) & (exp < dex.z_top) & (h > exp + 1e-6)
    a = dex.px * dex.px
    return {"gouge_px": int(gouge.sum()), "stock_left_px": int(left.sum()), "gouge_mm2": round(float(gouge.sum()) * a, 4),
            "stock_left_mm2": round(float(left.sum()) * a, 4), "px_mm": dex.px, "boundary_band_mm": tol_xy}


# ---------------------------------------------------------------- cycle time

def cycle_time(parsed, accel=500.0, rapid=5000.0, jd=0.01, chord_tol=0.002):
    """estimates in seconds: 'feed_only' = sum(length / feed); 'stop_each_move' = trapezoid from rest to rest per move;
    'junction' = GRBL-style planner: arcs cut into chords (chord_tol), corner speed limit v^2 = a * jd * s / (1 - s) with s = sin(theta/2),
    theta the angle between the two segment directions' reversal, then forward and backward acceleration passes. Single vector accel limit."""
    segs = []                                                          # (length, v_nominal mm/s, unit vector)
    for m in parsed["moves"]:
        v = (rapid if m["type"] == "rapid" else (m["feed"] or rapid)) / 60.0
        if m["type"] == "arc":
            r = max(1e-6, m.get("r_start", 1.0))
            dth = 2 * math.acos(max(-1.0, 1 - chord_tol / r))
            pts = arc_points(m, max(0.01, r * dth))
        else:
            pts = np.array([m["start"], m["end"]])
        for a, b in zip(pts[:-1], pts[1:]):
            L = float(np.linalg.norm(b - a))
            if L > 1e-9:
                segs.append((L, v, (b - a) / L))
    t_feed = sum(L / v for L, v, _ in segs)
    t_stop = 0.0
    for m in parsed["moves"]:
        L = move_length(m)
        v = (rapid if m["type"] == "rapid" else (m["feed"] or rapid)) / 60.0
        t_stop += _trap_time(L, 0.0, v, 0.0, accel)
    n = len(segs)
    vj = np.zeros(n + 1)
    for k in range(1, n):
        u0, u1 = segs[k - 1][2], segs[k][2]
        cos_t = float(-np.dot(u0, u1))
        if cos_t > 0.999999:
            vj[k] = 0.0
        elif cos_t < -0.999999:
            vj[k] = min(segs[k - 1][1], segs[k][1])
        else:
            s = math.sqrt(0.5 * (1 - cos_t))
            vj[k] = min(math.sqrt(accel * jd * s / (1 - s)), segs[k - 1][1], segs[k][1])
    for k in range(1, n + 1):                                          # forward pass
        vj[k] = min(vj[k], math.sqrt(vj[k - 1] ** 2 + 2 * accel * segs[k - 1][0]))
    vj[n] = 0.0
    for k in range(n - 1, -1, -1):                                     # backward pass
        vj[k] = min(vj[k], math.sqrt(vj[k + 1] ** 2 + 2 * accel * segs[k][0]))
    t_j = sum(_trap_time(L, vj[k], v, vj[k + 1], accel) for k, (L, v, _) in enumerate(segs))
    return {"feed_only_s": float(t_feed), "stop_each_move_s": float(t_stop), "junction_s": float(t_j), "segments": n,
            "accel_mm_s2": accel, "rapid_mm_min": rapid, "junction_deviation_mm": jd}


def _trap_time(L, v0, v, v1, a):
    """time to cover L starting at v0, cruise cap v, ending at v1, accel a (v0, v1 already reachable)"""
    if L <= 0:
        return 0.0
    v0, v1 = min(v0, v), min(v1, v)
    d_acc = (v * v - v0 * v0) / (2 * a)
    d_dec = (v * v - v1 * v1) / (2 * a)
    if d_acc + d_dec <= L:
        return (v - v0) / a + (v - v1) / a + (L - d_acc - d_dec) / v
    vp = math.sqrt(max(0.0, (2 * a * L + v0 * v0 + v1 * v1) / 2))
    return (vp - v0) / a + (vp - v1) / a


# ---------------------------------------------------------------- verb

def demo_job():
    """the generic bracket. Tool data are assumed demo inputs, not recommendations: take vc and fz from your tool maker's chart."""
    return {"part": "demo_bracket", "thickness_mm": 6.0, "material": "6061-T6",
            "tools": [{"id": 1, "d": 6.0, "flutes": 3, "kind": "endmill", "vc_m_min": 250.0, "fz_mm": 0.04, "max_rpm": 18000},
                      {"id": 2, "d": 5.5, "flutes": 2, "kind": "drill", "vc_m_min": 80.0, "fn_mm": 0.10}],
            "ops": [{"op": "drill", "tool": 2, "holes": "demo", "z": -6.8, "peck": 1.5},
                    {"op": "adaptive", "tool": 1, "region": "pocket", "depth": 4.0, "max_engagement_deg": 70.0, "stock_to_leave": 0.2},
                    {"op": "profile", "tool": 1, "region": "pocket", "side": "inside", "depth": 4.0, "stepdown": 4.0, "ae": 0.2, "tag": "finish"},
                    {"op": "profile", "tool": 1, "region": "outline", "side": "outside", "depth": 6.3, "stepdown": 2.1, "tabs": 4, "tab_w": 4.0, "tab_h": 1.5}],
            "machine": {"accel_mm_s2": 500.0, "rapid_mm_min": 5000.0, "junction_deviation_mm": 0.01}, "sim": {"px_mm": 0.1},
            "assumed_inputs": "vc, fz, fn, accel, rapid and junction deviation are assumed demo inputs, not sourced recommendations"}


def _cut_free(dex, outline, ops, tools, thick):
    """is the slot round the part open through the plate, except at the tabs asked for? Walks the simulated stock along the middle of the slot. None = no op cuts the outline"""
    ops = [o for o in ops if o.get("side", "outside") == "outside"]
    if not ops:
        return None
    o = max(ops, key=lambda q: q["depth"])
    d, n_tab = tools[o["tool"]].d, int(o.get("tabs", 0))
    ring = outline.buffer(0.5 * d, quad_segs=16).exterior
    s = np.arange(0.0, ring.length, 0.5 * dex.px)
    p = np.array([ring.interpolate(v).coords[0] for v in s])
    i, j = ((p[:, 0] - dex.x0) / dex.px).astype(int), ((p[:, 1] - dex.y0) / dex.px).astype(int)
    h = dex.height()[j, i]
    held = h > -thick + 1e-6                                     # nan (no stock there) is open
    uncut, allowed = float(held.mean() * ring.length), n_tab * (o.get("tab_w", 4.0) + d + 2 * dex.px)
    high = float(h[held].max() + thick) if held.any() else 0.0
    return {"uncut_mm": round(uncut, 2), "tabs_allow_mm": round(allowed, 2), "metal_left_mm": round(high, 3), "tab_h_mm": o.get("tab_h", 1.5) if n_tab else 0.0,
            "pass": uncut <= allowed and high <= (o.get("tab_h", 1.5) if n_tab else 0.0) + 1e-6}


def run_job(job, out=None, log=None):
    log = log or (lambda *a, **k: None)
    from shapely.geometry import box, Point
    thick = float(job.get("thickness_mm", 6.0))
    if job.get("part", "demo_bracket") == "demo_bracket":
        outline, pocket, holes = demo_bracket()
    else:
        part = regions_from(job["part"])
        outline = part if part.geom_type == "Polygon" else max(part.geoms, key=lambda g: g.area)
        pocket = regions_from(job["pocket"]) if job.get("pocket") else None
        holes = [tuple(p) for p in job.get("holes", [])]
    regions = {"outline": outline, "pocket": pocket}
    mat = MATERIALS[job.get("material", "6061-T6")] if isinstance(job.get("material", "6061-T6"), str) else job["material"]
    tools = {t["id"]: Tool(**{k: v for k, v in t.items() if k in Tool.__dataclass_fields__}) for t in job["tools"]}
    prog = Program(safe_z=float(job.get("safe_z", 5.0)))
    op_stats = []
    for op in job["ops"]:
        tool = tools[op["tool"]]
        prog.use(tool)
        kind = op["op"]
        if kind == "drill":
            pts = holes if op.get("holes", "demo") in ("demo", "part") else op["holes"]
            st = drill(prog, tool, pts, op["z"], peck=op.get("peck"))
        elif kind == "adaptive":
            st = adaptive(prog, regions[op["region"]], tool, z_bottom=-op["depth"], max_engagement_deg=op.get("max_engagement_deg", 70.0),
                          stock_to_leave=op.get("stock_to_leave", 0.2), stepdown=op.get("stepdown"))
        elif kind == "pocket_offset":
            st = pocket_offset(prog, regions[op["region"]], tool, z_bottom=-op["depth"], stepover=op.get("stepover"), stepdown=op.get("stepdown"))
        elif kind == "profile":
            st = profile(prog, regions[op["region"]], tool, side=op.get("side", "outside"), z_bottom=-op["depth"], stepdown=op.get("stepdown", 2.0),
                         tabs=op.get("tabs", 0), tab_w=op.get("tab_w", 4.0), tab_h=op.get("tab_h", 1.5), ae=op.get("ae"),
                         tab_top=(-thick + op.get("tab_h", 1.5)) if op.get("tabs") else None, tag=op.get("tag", "profile"))
        else:
            raise ValueError(f"unknown op {kind}")
        op_stats.append({"op": kind, **{k: v for k, v in st.items() if k != "levels"}, **({"levels": st["levels"]} if "levels" in st else {})})
        log("cam_op", op=kind)
    text = write_gcode(prog, "phlasma cam: " + str(job.get("part", "part")))
    parsed = parse_gcode(text)
    px = float(job.get("sim", {}).get("px_mm", 0.1))
    stock = outline.buffer(8, join_style=2) if job.get("stock") is None else regions_from(job["stock"])
    dex, per = simulate(parsed, stock, px=px, kc11=mat["kc11_N_mm2"], mc=mat["mc"])
    expected = [(outline, 0.0)]
    if pocket is not None:
        expected.append((pocket, -next(o["depth"] for o in job["ops"] if o.get("region") == "pocket")))
    drills = [o for o in job["ops"] if o["op"] == "drill"]
    for h in holes:                                              # a hole no op drills is expected through the plate, so it shows as stock left
        o = next((o for o in drills if o.get("holes", "demo") in ("demo", "part") or any(math.dist(h, q) < 1e-6 for q in o["holes"])), None)
        expected.append((Point(h).buffer(tools[o["tool"]].d / 2 if o else max(1.0, 4 * px), quad_segs=32), o["z"] if o else -thick))
    from shapely.geometry import Polygon
    outside = stock.difference(outline)
    chk = check_region(dex, expected + [(outside, None)], tol_xy=2 * px)
    free = _cut_free(dex, outline, [o for o in job["ops"] if o["op"] == "profile" and o.get("region") == "outline"], tools, thick)
    arcs = [m for m in parsed["moves"] if m["type"] == "arc"]
    arc_err = max((abs(m["r_start"] - m["r_end"]) for m in arcs), default=0.0)
    mach = job.get("machine", {})
    ct = cycle_time(parsed, mach.get("accel_mm_s2", 500.0), mach.get("rapid_mm_min", 5000.0), mach.get("junction_deviation_mm", 0.01))
    by_tag = {}
    for r in per:
        d = by_tag.setdefault(r["tag"] or "none", {"moves": 0, "eng_max_deg": 0.0, "f_mean_max_N": 0.0, "f_peak_max_N": 0.0})
        d["moves"] += 1
        d["eng_max_deg"] = round(max(d["eng_max_deg"], r["eng_max"]), 2)
        d["f_mean_max_N"] = round(max(d["f_mean_max_N"], r["f_mean_max"]), 1)
        d["f_peak_max_N"] = round(max(d["f_peak_max_N"], r["f_peak_max"]), 1)
    rep = {"note": NOTE, "material": mat, "tools": {k: {**vars(t), "rpm": round(t.rpm)} for k, t in tools.items()}, "ops": op_stats,
           "gcode_lines": text.count("\n"), "parse_errors": parsed["errors"], "arcs": len(arcs), "arc_radius_mismatch_max_mm": arc_err,
           "sim": chk, "cut_free": free, "by_tag": by_tag, "rapids_into_material": sum(1 for r in per if r.get("rapid_into_material")), "cycle_time": ct,
           "assumed_inputs": job.get("assumed_inputs", "")}
    outs = {}
    if out:
        os.makedirs(out, exist_ok=True)
        outs["gcode"] = os.path.join(out, "program.nc")
        with open(outs["gcode"], "w") as f:
            f.write(text)
        outs["report"] = os.path.join(out, "cam_report.json")
        with open(outs["report"], "w") as f:
            json.dump(rep, f, indent=1, default=float)
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots(figsize=(8, 5.5))
            im = ax.imshow(dex.height(), origin="lower", extent=(dex.x0, dex.x0 + dex.nx * px, dex.y0, dex.y0 + dex.ny * px), cmap="viridis")
            fig.colorbar(im, ax=ax, label="height mm")
            ax.set_title("simulated stock height: " + NOTE, fontsize=8)
            outs["preview"] = os.path.join(out, "sim_height.png")
            fig.savefig(outs["preview"], dpi=110)
            plt.close(fig)
        except Exception as e:                                       # preview is optional
            log("cam_preview_failed", "warn", error=str(e))
    return rep, outs, text


def cam(job, out, log, **opts):
    """verb: {"part": "demo_bracket" | {"polygon", "holes"} | {"dxf"}, "pocket", "holes", "tools", "ops": [drill | adaptive | pocket_offset | profile], "material", "machine"} -> G-code, simulation report, height preview (simulation only)"""
    if job.get("demo") or not job.get("ops"):
        job = {**demo_job(), **{k: v for k, v in job.items() if k != "demo"}}
    rep, outs, _ = run_job(job, out, log)
    checks = {"no_gouge": {"pass": rep["sim"]["gouge_px"] == 0, "gouge_mm2": rep["sim"]["gouge_mm2"]},
              "gcode_parses": {"pass": not rep["parse_errors"], "errors": rep["parse_errors"][:5]},
              "arcs_consistent": {"pass": rep["arc_radius_mismatch_max_mm"] < 1e-3, "max_mm": rep["arc_radius_mismatch_max_mm"]},
              "no_stock_left": {"pass": rep["sim"]["stock_left_px"] == 0, "stock_left_mm2": rep["sim"]["stock_left_mm2"]},
              "part_cut_free": {"pass": rep["cut_free"] is None or rep["cut_free"]["pass"], **(rep["cut_free"] or {"note": "no op cuts the outline"})},
              "no_rapid_into_material": {"pass": rep["rapids_into_material"] == 0}}
    return {"outputs": outs, "checks": checks, "metrics": {"stock_left_mm2": rep["sim"]["stock_left_mm2"], "cycle_time_s": rep["cycle_time"]["junction_s"],
                                                          "note": NOTE}}
