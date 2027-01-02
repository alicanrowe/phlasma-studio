"""Lane `fab`: what leaves PHLASMA for a shop (laser nests, flat patterns, drawings, cut lists, buildable verdicts, tool paths).

Two kinds of bad case:
  a job that cannot be made, or is ambiguous: PHLASMA must fail or refuse it;
  a job that is fine but whose WRITTEN FILE was wrong: `delivered` re-reads the file with a reader that shares no code with PHLASMA
  (ezdxf + shapely + OCP below). Verdict "pass" = PHLASMA said ok and the referee finds the file wrong (a false pass);
  "fail" = no wrong file was delivered as good (the run was not ok, or the referee accepts the file).
Referee lengths are in mm after $INSUNITS. Published sources are in `source`; everything else is true by construction."""
import json
import math
import os
import re
import tempfile

import ezdxf
import numpy as np
import OCP  # noqa: F401  unfold, nx and drawing need build123d on cadquery-ocp 8.0 (0.13 or 0.14); build123d 0.15 dropped OCP, and the lane skips there
from build123d import Align, Axis, Box, Compound, Cone, Cylinder, Edge, Face, Location, Pos, Rot, Solid, Vector, Wire, export_step
from ezdxf import path as ezpath
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from tests.breakit.harness import Case

CASES = []
SCS = "SendCutSend, 'What are your material size limits?', https://sendcutsend.com/faq/what-are-your-material-size-limits/ (read 1 Jan 2027)"
SCS_MIN = "SendCutSend, 'Understanding Min/Max Charts' and material pages: minimum laser hole = stock thickness, as quoted in buildable_rules.json (checked 11 Dec 2026)"
FAA = "FAA AC 43.13-1B (9/8/98), Table 4-6, page 4-14, recommended radii for 90-degree bends in aluminum alloys"
FICTIV = "Fictiv sheet metal specifications, https://blog.fictiv.com/specifications/sheet-metal (read 1 Jan 2027): hole to bend >= 2.5 x thickness + bend radius"
FIRGELLI = "Firgelli, Sheet Metal Bend Allowance Calculator, worked example, https://www.firgelliauto.com/blogs/engineering-calculators/sheet-metal-bend-allowance-calculator (updated 17 Dec 2026)"


def case(id, area, truth, split, why, source=""):
    def deco(f):
        CASES.append(Case("fab/" + id, area, truth, why, f, split, source))
        return f
    return deco


# ------------------------------------------------------------------ running PHLASMA
def verb(name, job, d=None):
    """(verdict, run dict, output folder) through the public run_verb path. An unhandled error is raised so the harness scores a crash."""
    from phlasma.cad import VERBS
    from phlasma.core.jobs import BadJob, run_verb
    d = d or tempfile.mkdtemp()
    out = os.path.join(d, "out")
    r = run_verb("cad", name, VERBS[name], {"_dir": d, "_job_dir": d, **job}, out, echo=False)
    if r["status"] == "bad_job":
        raise BadJob(r["error"])
    if r["status"] == "error":
        raise RuntimeError(r["error"])
    return ("pass" if r["status"] == "ok" else "fail"), r, out


def said(name, job, d=None):
    v, r, _ = verb(name, job, d)
    return v, ",".join(r.get("failed_checks", []))


def delivered(verdict, problem):
    if verdict != "pass":
        return "fail", "PHLASMA did not report ok"
    return ("pass", "wrong file reported ok: " + problem) if problem else ("fail", "referee accepts the written file")


def accepted(verdict, problem, r=None):
    """for good cases: PHLASMA says ok AND the referee agrees with the file"""
    if verdict != "pass":
        return "fail", "false alarm " + ",".join((r or {}).get("failed_checks", []))
    return ("fail", "referee: " + problem) if problem else ("pass", "")


# ------------------------------------------------------------------ the referee's own readers
INS = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0}
NONCUT = ("BEND", "NOTE", "LABEL", "SHEET", "TEXT")


def read_cut(path, flat=0.002):
    """{'closed': [Polygon in mm], 'open': n, 'units': code} of everything on the cut layers"""
    doc = ezdxf.readfile(path)
    u = doc.header.get("$INSUNITS", 0)
    s = INS.get(u, float("nan"))
    closed, loose, n_open = [], [], 0
    for e in doc.modelspace():
        if e.dxf.layer.upper().startswith(NONCUT) or e.dxftype() in ("TEXT", "MTEXT"):
            continue
        p = [(v.x * s, v.y * s) for v in ezpath.make_path(e).flattening(flat)]
        if math.dist(p[0], p[-1]) < 1e-6 and len(p) > 3:
            closed.append(Polygon(p))
        else:
            loose.append(p)
    while loose:                         # chain loose pieces end to end
        c = loose.pop()
        grew = True
        while grew and math.dist(c[0], c[-1]) > 1e-4:
            grew = False
            for i, q in enumerate(loose):
                if math.dist(c[-1], q[0]) < 1e-3:
                    c, grew = c + q[1:], True
                elif math.dist(c[-1], q[-1]) < 1e-3:
                    c, grew = c + q[::-1][1:], True
                if grew:
                    loose.pop(i)
                    break
        if math.dist(c[0], c[-1]) <= 1e-3 and len(c) > 3:
            closed.append(Polygon(c))
        else:
            n_open += 1
    return {"closed": closed, "open": n_open, "units": u}


def finished(path, kerf=0.0):
    """parts left on the table after the beam (width kerf) has run every path: [Polygon with holes], by nesting the contours even-odd"""
    c = read_cut(path)
    if c["open"]:
        return None
    polys = sorted(c["closed"], key=lambda p: -p.area)
    solid = None
    for p in polys:
        solid = p if solid is None else solid.symmetric_difference(p)
    if kerf:
        solid = solid.difference(unary_union([LineString(p.exterior.coords).buffer(kerf / 2, quad_segs=32, join_style=2, mitre_limit=10) for p in polys]))
    return sorted((g for g in getattr(solid, "geoms", [solid]) if g.area > 1e-3), key=lambda g: -g.area)


def dxf(d, name, units=4, polys=(), circles=(), lines=(), arcs=(), bulge=(), splines=()):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    m = doc.modelspace()
    for p in polys:
        m.add_lwpolyline(p, close=True)
    for x, y, r in circles:
        m.add_circle((x, y), r)
    for a, b in lines:
        m.add_line(a, b)
    for x, y, r, a0, a1 in arcs:
        m.add_arc((x, y), r, a0, a1)
    for p in bulge:
        m.add_lwpolyline(p, format="xyb", close=True)
    for pts in splines:
        m.add_spline(fit_points=pts)
    f = os.path.join(d, name)
    doc.saveas(f)
    return name


def rect(w, h, x=0.0, y=0.0):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


SHEET = {"w_mm": 600, "h_mm": 400, "grain": "x", "margin_mm": 5}


def nest_job(parts, **kw):
    return {"sheet": SHEET, "kerf_mm": 0.2, "gap_mm": 2.0, "parts": parts, **kw}


def nest_file(parts, d=None, **kw):
    v, r, out = verb("cut_nest", nest_job(parts, **kw), d)
    return v, r, os.path.join(out, "nest.dxf")


# ================================================================== cut_nest
@case("nest-units", "cut_nest", "bad", "dev", "a 100 x 60 mm part must still be 100 x 60 mm when the DXF is opened in the units it declares")
def _():
    v, r, f = nest_file([{"name": "a", "outline": rect(100, 60)}])
    w = finished(f, 0.2)[0].bounds
    return delivered(v, "" if abs(w[2] - w[0] - 100) < 0.05 else f"opens as {w[2] - w[0]:.0f} mm wide ($INSUNITS {read_cut(f)['units']})")


@case("nest-hole-under-kerf", "cut_nest", "bad", "dev", "a 0.3 mm hole with a 0.4 mm beam cannot be cut; the part must not come out without it")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "holes": [rect(0.3, 0.3, 20, 20), rect(10, 10, 50, 20)]}], kerf_mm=0.4))


@case("nest-notch-under-kerf", "cut_nest", "bad", "heldout", "a 0.3 mm wide open slot with a 0.5 mm beam closes up and would vanish from the outline")
def _():
    o = [(0, 0), (40, 0), (40, 30), (40.3, 30), (40.3, 0), (100, 0), (100, 60), (0, 60)]
    return said("cut_nest", nest_job([{"name": "a", "outline": o}], kerf_mm=0.5))


@case("nest-inch-dxf", "cut_nest", "bad", "dev", "a DXF that declares inches (4 x 3 in) must be nested at 101.6 x 76.2 mm")
def _():
    d = tempfile.mkdtemp()
    v, r, f = nest_file([{"name": "a", "dxf": dxf(d, "a.dxf", 1, [rect(4, 3)])}], d)
    a = max((g.area for g in finished(f, 0.2)), default=0) if read_cut(f)["units"] == 4 else max(Polygon(p.exterior).area for p in read_cut(f)["closed"]) / 1e6
    return delivered(v, "" if abs(a - 101.6 * 76.2) < 5 else f"area {a:.1f} mm2, should be {101.6 * 76.2:.1f}")


def _area_mm(f, kerf):
    """finished area, tolerating a file that declares metres so that this case is about shape, not units"""
    g = finished(f, 0.0)
    k = 1e-6 if read_cut(f)["units"] == 6 else 1.0
    a = sum(x.area for x in g) * k
    per = sum(x.exterior.length + sum(h.length for h in x.interiors) for x in g) * math.sqrt(k)
    return a - per * kerf / 2


@case("nest-dxf-bulge", "cut_nest", "bad", "heldout", "a stadium drawn as a polyline with bulges: its round ends are part of the shape")
def _():
    d = tempfile.mkdtemp()
    f0 = dxf(d, "a.dxf", 4, bulge=[[(0, 0, 0), (80, 0, 1), (80, 40, 0), (0, 40, 1)]])
    v, r, f = nest_file([{"name": "a", "dxf": f0}], d)
    want = 80 * 40 + math.pi * 20 ** 2
    a = _area_mm(f, 0.2)
    return delivered(v, "" if abs(a - want) < 0.005 * want else f"area {a:.0f} mm2, should be {want:.0f}: the round ends are gone")


@case("nest-dxf-poly-hole", "cut_nest", "bad", "dev", "a rectangular cutout drawn as a closed polyline in the DXF must survive into the nest")
def _():
    d = tempfile.mkdtemp()
    v, r, f = nest_file([{"name": "a", "dxf": dxf(d, "a.dxf", 4, [rect(100, 60), rect(30, 20, 40, 20)])}], d)
    a = _area_mm(f, 0.2)
    return delivered(v, "" if abs(a - 5400) < 5 else f"area {a:.0f} mm2, should be 5400: the cutout is gone")


@case("nest-dxf-spline-hole", "cut_nest", "bad", "heldout", "an oval cutout drawn as a closed SPLINE must not disappear")
def _():
    d = tempfile.mkdtemp()
    pts = [(50 + 15 * math.cos(t), 30 + 8 * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 25)]
    v, r, f = nest_file([{"name": "a", "dxf": dxf(d, "a.dxf", 4, [rect(100, 60)], splines=[pts])}], d)
    a, want = _area_mm(f, 0.2), 6000 - math.pi * 15 * 8
    return delivered(v, "" if abs(a - want) < 8 else f"area {a:.0f} mm2, should be {want:.0f}: the spline cutout is gone")


@case("nest-dxf-two-parts", "cut_nest", "bad", "heldout", "a DXF with two separate outlines: both are cut, or the job is refused, never one of them silently")
def _():
    d = tempfile.mkdtemp()
    v, r, f = nest_file([{"name": "a", "dxf": dxf(d, "a.dxf", 4, [rect(100, 60), rect(50, 40, 150, 0)])}], d)
    a = _area_mm(f, 0.2)
    return delivered(v, "" if abs(a - 8000) < 5 else f"{a:.0f} mm2 cut of 8000: one part was dropped")


@case("nest-flat-with-bend-lines", "cut_nest", "bad", "dev", "PHLASMA's own flat pattern (its BEND layer crosses the outline) nested: the whole blank must be cut, not one flange")
def _():
    d = tempfile.mkdtemp()
    from phlasma.cad import sheetmetal as SM
    sp = {"name": "l", "t": 2.0, "w": 40.0, "k": 0.4, "segments": [60, 40], "bends": [{"angle": 90, "r": 2.0}]}
    SM.flat_pattern(sp, os.path.join(d, "l.dxf"))
    v, r, f = nest_file([{"name": "l", "dxf": "l.dxf"}], d)
    want = (100 + math.pi / 2 * 2.8) * 40
    a = _area_mm(f, 0.2)
    return delivered(v, "" if abs(a - want) < 10 else f"{a:.0f} mm2 of a {want:.0f} mm2 blank")


@case("nest-open-contour", "cut_nest", "bad", "heldout", "a slot drawn with one side missing is not a closed contour; it must not vanish without a word")
def _():
    d = tempfile.mkdtemp()
    ln = [((20, 20), (60, 20)), ((60, 20), (60, 40)), ((60, 40), (20, 40))]
    return said("cut_nest", nest_job([{"name": "a", "dxf": dxf(d, "a.dxf", 4, [rect(100, 60)], lines=ln)}]), d)


@case("nest-arc-facets", "cut_nest", "good", "heldout", "a quarter disc of two LINEs and a 300 mm ARC is a closed part; the cut path must stay within 0.05 mm of the true arc (kerf is 0.2)")
def _():
    d = tempfile.mkdtemp()
    f0 = dxf(d, "a.dxf", 4, lines=[((0, 0), (300, 0)), ((0, 300), (0, 0))], arcs=[(0, 0, 300, 0, 90)])
    v, r, f = nest_file([{"name": "a", "dxf": f0}], d)
    ring = max(read_cut(f)["closed"], key=lambda p: p.area)
    k = 1e-3 if read_cut(f)["units"] == 6 else 1.0
    P = np.array(ring.exterior.coords) * k
    c0 = P.min(0) + 0.1                  # the part's corner, kerf/2 inside the path's corner
    for c in (c0, [P[:, 0].max() - .1, P[:, 1].min() + .1], P.max(0) - .1, [P[:, 0].min() + .1, P[:, 1].max() - .1]):
        R = np.linalg.norm(P - c, axis=1)
        on = R > 299
        if on.sum() > 5:
            mids = (P[:-1] + P[1:]) / 2
            Rm = np.linalg.norm(mids - c, axis=1)
            err = float((300.1 - Rm[Rm > 290]).max())
            return accepted(v, "" if err < 0.05 else f"chord error {err:.2f} mm", r)
    return accepted(v, "the arc is not in the file", r)


@case("nest-grain-typo", "cut_nest", "bad", "dev", "grain 'allong' is not a grain direction; laying the part crosswise is a guess")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "grain": "allong"}]))


@case("nest-sheet-grain-typo", "cut_nest", "bad", "heldout", "sheet grain 'long' is not x, y or null")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "grain": "along"}], sheet={**SHEET, "grain": "long"}))


@case("nest-quantity-typo", "cut_nest", "bad", "heldout", "'quantity': 4 is not read (the key is qty): one part would be cut where four were asked for")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "quantity": 4}]))


@case("nest-qty-fraction", "cut_nest", "bad", "dev", "qty 2.5 cannot be cut; rounding it down drops half a part silently")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "qty": 2.5}]))


@case("nest-no-parts", "cut_nest", "bad", "dev", "an empty part list is not a finished cut file")
def _():
    return said("cut_nest", nest_job([]))


@case("nest-slot-off-part", "cut_nest", "bad", "dev", "a slot feature placed outside the part cuts nothing: the joint is missing")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "features": [{"op": "slot", "center": [150, 30], "width_mm": 3.1, "length_mm": 10}]}]))


@case("nest-tab-floating", "cut_nest", "bad", "heldout", "a tab that does not touch the part is a loose chip, not a tab")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "features": [{"op": "tab", "center": [50, 65], "width_mm": 10, "length_mm": 3}]}]))


@case("nest-bowtie", "cut_nest", "bad", "dev", "an outline that crosses itself is not a part")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": [(0, 0), (100, 60), (100, 0), (0, 60)]}]))


@case("nest-hole-outside", "cut_nest", "bad", "heldout", "a hole listed outside the outline is a wrong drawing; the nest must not drop or cut it in the neighbour")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60), "holes": [rect(10, 10, 120, 20)]}]))


@case("nest-too-big", "cut_nest", "bad", "dev", "a 700 mm part does not fit a 600 mm sheet")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(700, 60)}]))


@case("nest-fits-only-across-grain", "cut_nest", "bad", "heldout", "390 x 500 with grain along x fits a 600 x 400 sheet only if turned 90 degrees, which breaks the grain")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(380, 500), "grain": "along"}]))


@case("nest-tab-slot-fit", "cut_nest", "good", "dev", "3 mm ply tab (10 wide) in a slip slot 3.1 x 10.1: after the beam has run, the slot is 3.1 x 10.1 and the tab 10 wide")
def _():
    from phlasma.cad.lasercut import tab_slot_sizes
    tw, tl, sw, sl = tab_slot_sizes(3.0, 0.2, "slip", 10.0)
    v, r, f = nest_file([{"name": "a", "outline": rect(100, 60), "features": [{"op": "tab", "center": [50, 60], "width_mm": tw, "length_mm": tl}]},
                         {"name": "b", "outline": rect(90, 50), "features": [{"op": "slot", "center": [45, 25], "width_mm": sw, "length_mm": sl}]}])
    k = 1e-3 if read_cut(f)["units"] == 6 else 1.0
    from shapely import affinity
    g = sorted((affinity.scale(p, k, k, origin=(0, 0)) for p in finished(f)), key=lambda p: -p.area)
    h = Polygon(g[1].interiors[0]).buffer(0.1, join_style=2).bounds
    W, H = sorted((h[2] - h[0], h[3] - h[1]))
    a = g[0].buffer(-0.1, join_style=2)
    A = a.area
    ok = abs(W - 3.1) < 0.01 and abs(H - 10.1) < 0.01 and abs(A - 6030) < 0.5
    return accepted(v, "" if ok else f"slot {W:.3f} x {H:.3f}, tab part {A:.2f} mm2", r)


@case("nest-full-sheet", "cut_nest", "good", "dev", "twelve parts that fit easily: all placed, inside the margin, apart by at least the gap less the kerf growth")
def _():
    v, r, f = nest_file([{"name": "a", "qty": 8, "outline": rect(100, 60), "grain": "along"}, {"name": "b", "qty": 4, "outline": [(0, 0), (80, 0), (0, 50)], "grain": "across"}])
    P = read_cut(f)["closed"]
    k = 1e3 if read_cut(f)["units"] == 6 else 1.0
    gap = min(P[i].distance(P[j]) for i in range(len(P)) for j in range(i)) / k
    inside = all(box(5 * k, 5 * k, 595 * k, 395 * k).buffer(1e-3 * k).contains(p) for p in P)
    return accepted(v, "" if len(P) == 12 and gap > 1.999 and inside else f"{len(P)} parts, gap {gap:.3f}, inside {inside}", r)


@case("nest-ring", "cut_nest", "good", "heldout", "a washer from a DXF with two circles keeps both diameters after the kerf")
def _():
    d = tempfile.mkdtemp()
    v, r, f = nest_file([{"name": "a", "dxf": dxf(d, "a.dxf", 4, [], circles=[(0, 0, 25), (0, 0, 10)])}], d)
    a, want = _area_mm(f, 0.2), math.pi * (625 - 100)
    return accepted(v, "" if abs(a - want) < 2 else f"{a:.1f} vs {want:.1f} mm2", r)


@case("nest-exact-fit", "cut_nest", "good", "heldout", "a part that exactly fills the sheet less margin and kerf fits")
def _():
    v, r, f = nest_file([{"name": "a", "outline": rect(589.8, 389.8)}])
    return accepted(v, "", r)


# ================================================================== build: laser_sheets and cutlist
def plates(units="mm", sheet=None, parts=None, **kw):
    return {"name": "m", "units": units, "kind": "object", "sheet": sheet, "parts": parts, "export": ["dxf"], **kw}


APART = {"u": [1, 0, 0], "v": [0, 1, 0], "w": [0, 0, 1], "origin": [0, 0, 500]}      # the second part well clear of the first in the assembly


def sheet_files(out):
    c = os.path.join(out, "cut")
    return [os.path.join(c, f) for f in sorted(os.listdir(c)) if f.endswith(".dxf")] if os.path.isdir(c) else []


@case("sheets-cm-units", "export.laser_sheets", "bad", "dev", "a model drawn in centimetres (20 x 10 cm) must open as 200 x 100 mm")
def _():
    v, r, out = verb("build", plates("cm", {"w": 60, "h": 40}, [{"name": "a", "outline": rect(20, 10), "thick": 0.3, "material": "birch_ply"}]))
    b = finished(sheet_files(out)[0])[0].bounds
    return delivered(v, "" if abs(b[2] - b[0] - 200) < 0.05 else f"opens {b[2] - b[0]:.1f} mm wide, should be 200")


@case("sheets-metre-units", "export.laser_sheets", "bad", "heldout", "a model drawn in metres (1.2 x 0.6) must open as 1200 x 600 mm")
def _():
    v, r, out = verb("build", plates("m", {"w": 2.44, "h": 1.22, "margin": 0.01}, [{"name": "a", "outline": rect(1.2, 0.6), "thick": 0.018, "material": "birch_ply"}]))
    fs = sheet_files(out)
    b = finished(fs[0])[0].bounds if fs else (0, 0, 0, 0)
    return delivered(v, "" if abs(b[2] - b[0] - 1200) < 0.05 else f"opens {b[2] - b[0]:.2f} mm wide, should be 1200")


@case("sheets-mixed-thickness", "export.laser_sheets", "bad", "dev", "a 6 mm and a 12 mm part cannot be cut from one sheet")
def _():
    p = [{"name": "a", "outline": rect(200, 100), "thick": 6, "material": "birch_ply"}, {"name": "b", "outline": rect(200, 100), "thick": 12, "frame": APART, "material": "birch_ply"}]
    v, r, out = verb("build", plates("mm", {"w": 600, "h": 400}, p))
    return delivered(v, "both thicknesses on one sheet" if any(len(finished(f)) == 2 for f in sheet_files(out)) else "")


@case("sheets-mixed-material", "export.laser_sheets", "bad", "heldout", "walnut and acrylic parts cannot be cut from one sheet")
def _():
    p = [{"name": "a", "outline": rect(200, 100), "thick": 6, "material": "walnut"}, {"name": "b", "outline": rect(200, 100), "thick": 6, "frame": APART, "material": "acrylic"}]
    v, r, out = verb("build", plates("mm", {"w": 600, "h": 400}, p))
    return delivered(v, "both materials on one sheet" if any(len(finished(f)) == 2 for f in sheet_files(out)) else "")


@case("sheets-wrong-stock", "export.laser_sheets", "bad", "heldout", "the sheet is 3 mm thick and the part is drawn 6 mm thick")
def _():
    v, r, out = verb("build", plates("mm", {"w": 600, "h": 400, "thick": 3}, [{"name": "a", "outline": rect(200, 100), "thick": 6, "material": "acrylic"}]))
    return v, ",".join(r.get("failed_checks", []))


@case("sheets-hole-under-kerf", "export.laser_sheets", "bad", "dev", "a 0.15 mm pin hole with a 0.2 mm beam disappears from the cut file")
def _():
    v, r, out = verb("build", plates("mm", {"w": 600, "h": 400, "kerf": 0.2}, [{"name": "a", "outline": rect(200, 100), "holes": [rect(.15, .15, 50, 50), rect(20, 20, 90, 40)], "thick": 3, "material": "acrylic"}]))
    n = len(finished(sheet_files(out)[0])[0].interiors)
    return delivered(v, "" if n == 2 else f"{n} of 2 holes in the file")


@case("sheets-margin-zero-kerf", "export.laser_sheets", "bad", "heldout", "margin 0 and a 0.4 mm beam: the cut path must not leave the sheet")
def _():
    v, r, out = verb("build", plates("mm", {"w": 600, "h": 400, "margin": 0, "kerf": 0.4}, [{"name": "a", "outline": rect(200, 100), "thick": 3, "material": "acrylic"}]))
    b = unary_union(read_cut(sheet_files(out)[0])["closed"]).bounds if sheet_files(out) else (0, 0, 0, 0)
    return delivered(v, "" if min(b) > -1e-6 else f"path starts at {min(b):.2f} mm, off the sheet")


@case("sheets-inch-good", "export.laser_sheets", "good", "dev", "10 x 5 in parts with 0.01 in kerf: after the beam each is 254 x 127 mm")
def _():
    v, r, out = verb("build", plates("in", {"w": 36, "h": 18, "kerf": 0.01}, [{"name": "a", "outline": rect(10, 5), "thick": 0.25, "material": "walnut"}, {"name": "b", "outline": rect(10, 5), "thick": 0.25, "material": "walnut", "frame": APART}]))
    g = finished(sheet_files(out)[0], 0.254)
    ok = len(g) == 2 and all(abs(p.area - 254 * 127) < 2 for p in g)
    return accepted(v, "" if ok else str([p.area for p in g]), r)


@case("sheets-slot-good", "export.laser_sheets", "good", "heldout", "half-lap slot 6.1 wide in a 6 mm plate keeps 6.1 after a 0.2 mm beam")
def _():
    o = [(0, 0), (100, 0), (100, 50), (106.1, 50), (106.1, 0), (200, 0), (200, 100), (0, 100)]
    v, r, out = verb("build", plates("mm", {"w": 600, "h": 400, "kerf": 0.2}, [{"name": "a", "outline": o, "thick": 6, "material": "birch_ply"}]))
    g = finished(sheet_files(out)[0], 0.2)
    return accepted(v, "" if abs(g[0].area - (20000 - 305)) < 1 else f"{g[0].area:.1f}", r)


def cut_rows(parts):
    v, r, out = verb("build", {"name": "m", "units": "mm", "kind": "furniture", "checks": {"stands": False}, "allow_overlap": [], "parts": parts, "export": ["cutlist"]})
    return v, r, json.load(open(os.path.join(out, "build", "cutlist.json")))["rows"]


@case("cutlist-angled-leg", "export.cutlist", "bad", "dev", "a 400 x 40 x 30 leg splayed 20 degrees is still a 400 x 40 x 30 stick")
def _():
    v, r, rows = cut_rows([{"name": "leg", "material": "walnut", "tree": {"prim": "box", "size": [40, 30, 400], "rot": [0, 20, 0]}}])
    q = [rows[0][k] for k in "LWT"]
    return delivered(v, "" if max(abs(a - b) for a, b in zip(q, (400, 40, 30))) < 0.5 else f"listed as {q}")


@case("cutlist-compound-angle", "export.cutlist", "bad", "heldout", "a 300 x 50 x 20 brace at a compound angle is still a 300 x 50 x 20 stick")
def _():
    v, r, rows = cut_rows([{"name": "brace", "material": "ash", "tree": {"prim": "box", "size": [300, 50, 20], "rot": [30, 25, 15]}}])
    q = [rows[0][k] for k in "LWT"]
    return delivered(v, "" if max(abs(a - b) for a, b in zip(q, (300, 50, 20))) < 0.5 else f"listed as {q}")


@case("cutlist-no-material", "export.cutlist", "bad", "heldout", "a rail whose material was left out must not vanish from the cut list")
def _():
    v, r, rows = cut_rows([{"name": "top", "material": "walnut", "tree": {"prim": "box", "size": [400, 200, 20]}},
                           {"name": "rail", "tree": {"prim": "box", "size": [360, 60, 20], "at": [0, 0, -100]}}])
    n = {p for q in rows for p in q["parts"]}
    return delivered(v, "" if "rail" in n else "rail is not on the list")


@case("cutlist-good", "export.cutlist", "good", "dev", "three identical rails and one top: quantities 3 and 1, sizes as drawn")
def _():
    parts = [{"name": "top", "material": "walnut", "tree": {"prim": "box", "size": [400, 200, 20]}}]
    parts += [{"name": f"rail{i}", "material": "walnut", "tree": {"prim": "box", "size": [360, 60, 20], "at": [0, 0, -100 - 50 * i]}} for i in range(3)]
    v, r, rows = cut_rows(parts)
    got = sorted((q["qty"], q["L"], q["W"], q["T"]) for q in rows)
    return ("pass", "") if got == [(1, 400, 200, 20), (3, 360, 60, 20)] else ("fail", str(got))


# ================================================================== sheetmetal
def sm(**kw):
    return {"name": "p", "t": 2.0, "w": 40.0, "k": 0.4, "material": "5052-H32", "segments": [60, 40], "bends": [{"angle": 90, "r": 2.0}], **kw}


@case("sm-self-collision", "sheetmetal", "bad", "dev", "four 90 degree bends the same way: the fourth flange is 70 long in a 60 high box and passes through the base")
def _():
    return said("sheetmetal", sm(segments=[40, 60, 30, 70, 30], bends=[{"angle": 90, "r": 2.0}] * 4))


@case("sm-flange-through-base", "sheetmetal", "bad", "heldout", "bends of 90 and 130 degrees with a 120 mm return: the return flange comes back down through the base")
def _():
    return said("sheetmetal", sm(segments=[120, 40, 120], bends=[{"angle": 90, "r": 2.0}, {"angle": 130, "r": 2.0}]))


@case("sm-dir-typo", "sheetmetal", "bad", "dev", "dir 'dn' is neither up nor down: folding it up is a guess")
def _():
    return said("sheetmetal", sm(bends=[{"angle": 90, "r": 2.0, "dir": "dn"}]))


@case("sm-negative-angle", "sheetmetal", "bad", "heldout", "a bend of -90 degrees would shorten the blank by the allowance instead of adding it")
def _():
    return said("sheetmetal", sm(bends=[{"angle": -90, "r": 2.0}]))


@case("sm-k-typo", "sheetmetal", "bad", "dev", "K = 4 (meant 0.4) puts the neutral line outside the sheet; K lies between 0 and 0.5", FICTIV.split(":")[0] + ": K 0.33 to 0.50")
def _():
    return said("sheetmetal", sm(k=4))


@case("sm-hem-typo", "sheetmetal", "bad", "heldout", "hem 'teardrop' is not supported; folding an open hem instead is a different part")
def _():
    return said("sheetmetal", sm(segments=[60, 12], bends=[{"hem": "teardrop"}]))


@case("sm-hole-at-large-bend", "sheetmetal", "bad", "dev", "the hole is 7 mm from a bend of r 8 in 2 mm sheet: 2.5 t + r = 13 mm is needed (the first bend's r 2 does not matter)", FICTIV)
def _():
    return said("sheetmetal", sm(segments=[40, 60, 40], bends=[{"angle": 90, "r": 2.0}, {"angle": 90, "r": 8.0}], cutouts=[{"seg": 1, "x": 50.5, "y": 20, "d": 5}]))


@case("sm-hole-off-narrow-flange", "sheetmetal", "bad", "dev", "a 6 mm hole centred 18 mm up a 20 mm wide flange breaks out of its edge")
def _():
    return said("sheetmetal", sm(widths=[60, 20], w=60, segments=[60, 40], cutouts=[{"seg": 1, "x": 25, "y": 18, "d": 6}]))


@case("sm-overlapping-cutouts", "sheetmetal", "bad", "heldout", "two 8 mm holes 5 mm apart run into each other: the cut file has crossing contours")
def _():
    return said("sheetmetal", sm(w=60, cutouts=[{"seg": 0, "x": 25, "y": 30, "d": 8}, {"seg": 0, "x": 30, "y": 30, "d": 8}]))


@case("sm-cutout-on-missing-flange", "sheetmetal", "bad", "heldout", "a cutout on segment 5 of a two-segment part: name the mistake")
def _():
    return said("sheetmetal", sm(cutouts=[{"seg": 5, "x": 20, "y": 20, "d": 5}]))


@case("sm-6061-T6-tight", "sheetmetal", "bad", "dev", "6061-T6 at 6.35 mm needs at least 2 t (0.182 in row) to 3 t (0.258 in row) inside radius; the part has 1 t", FAA)
def _():
    return said("sheetmetal", sm(t=6.35, w=80, material="6061-T6", segments=[80, 60], bends=[{"angle": 90, "r": 6.35}]))


@case("sm-2024-T3-tight", "sheetmetal", "bad", "heldout", "2024-T3 at 1.6 mm (0.064 in) needs 3 t to 5 t; the part has 1.25 t", FAA)
def _():
    return said("sheetmetal", sm(t=1.6, material="2024-T3", bends=[{"angle": 90, "r": 2.0}]))


@case("sm-5052-H32-good", "sheetmetal", "good", "dev", "5052-H32 at 3.25 mm with r = 1 t is inside the 1/2 t to 1 1/2 t band", FAA)
def _():
    return said("sheetmetal", sm(t=3.25, material="5052-H32", bends=[{"angle": 90, "r": 3.25}]))


@case("sm-6061-T6-good", "sheetmetal", "good", "heldout", "6061-T6 at 3.25 mm with r = 3 t is the top of the 1 1/2 t to 3 t band", FAA)
def _():
    return said("sheetmetal", sm(t=3.25, material="6061-T6", bends=[{"angle": 90, "r": 9.75}]))


def _svg_hand(svg, hole_rx, out_rx):
    """(hole offset from the outline's box centre) in the SVG as SEEN (y up): sign tells a mirrored preview from a true one"""
    s = open(svg).read()
    P = np.array([[float(v) for v in re.split(r"[ ,]+", q.strip())] for q in re.findall(r"[-\d.]+[ ,][-\d.]+", re.search(out_rx, s).group(1))])
    m = re.search(hole_rx, s)
    c = np.array([float(m.group(1)), float(m.group(2))])
    o = c - (P.min(0) + P.max(0)) / 2
    return np.array([o[0], -o[1]])


@case("sm-svg-mirrored", "sheetmetal", "bad", "dev", "the SVG flat must show the same hand as the DXF: a hole near the top left edge is there in both")
def _():
    v, r, out = verb("sheetmetal", sm(cutouts=[{"seg": 0, "x": 15, "y": 30, "d": 5}]))
    f = os.path.join(out, "p_flat.dxf")
    c = [e for e in ezdxf.readfile(f).modelspace() if e.dxftype() == "CIRCLE"][0].dxf.center
    b = max(read_cut(f)["closed"], key=lambda p: p.area).bounds
    o = np.array([c.x - (b[0] + b[2]) / 2, c.y - (b[1] + b[3]) / 2])
    q = _svg_hand(os.path.join(out, "p_flat.svg"), r'<circle cx="([-\d.]+)" cy="([-\d.]+)"', r'<polygon points="([^"]+)"')
    return delivered(v, "" if np.allclose(o, q, atol=0.1) else f"hole offset {o.round(1)} in the DXF, {q.round(1)} in the SVG: mirrored")


@case("sm-bend-direction-missing", "sheetmetal", "bad", "dev", "the same blank bent up or down is two different parts: the flat DXF must say which")
def _():
    t = []
    for dr in ("up", "down"):
        v, r, out = verb("sheetmetal", sm(bends=[{"angle": 90, "r": 2.0, "dir": dr}]))
        doc = ezdxf.readfile(os.path.join(out, "p_flat.dxf"))
        t.append(sorted((e.dxftype(), e.dxf.layer, e.dxf.text if e.dxftype() == "TEXT" else "") for e in doc.modelspace()))
    return delivered(v, "up and down write the same file" if t[0] == t[1] else "")


@case("sm-published-allowance", "sheetmetal", "good", "dev", "t 2, r 2, K 0.33, 90 degrees, 25 mm flanges: blank 54.178318 mm", FIRGELLI)
def _():
    v, r, out = verb("sheetmetal", sm(k=0.33, segments=[25, 25]))
    b = max(read_cut(os.path.join(out, "p_flat.dxf"))["closed"], key=lambda p: p.area).bounds
    return accepted(v, "" if abs(b[2] - b[0] - 54.178318) < 1e-3 else f"{b[2] - b[0]:.4f}", r)


@case("sm-135-down", "sheetmetal", "good", "heldout", "bend through 135 degrees down: blank = 50 + 40 + (r + k t) 3 pi / 4, flange tip height from plane geometry")
def _():
    v, r, out = verb("sheetmetal", sm(k=0.42, segments=[50, 40], bends=[{"angle": 135, "r": 3.0, "dir": "down"}]))
    b = max(read_cut(os.path.join(out, "p_flat.dxf"))["closed"], key=lambda p: p.area).bounds
    want = 90 + (3 + 0.84) * 3 * math.pi / 4
    from build123d import import_step
    bb = import_step(os.path.join(out, "p.step")).bounding_box()
    # centre of curvature is r below the sheet's bottom; the inner (bottom) surface runs on a circle of r, the outer on r + t
    a = math.radians(135)
    low = -3 + 3 * math.cos(a) - 40 * math.sin(a)
    low2 = -3 + 5 * math.cos(a) - 40 * math.sin(a)
    ok = abs(b[2] - b[0] - want) < 1e-3 and abs(bb.min.Z - min(low, low2)) < 1e-3
    return accepted(v, "" if ok else f"{b[2] - b[0]:.3f} vs {want:.3f}; z {bb.min.Z:.3f} vs {min(low, low2):.3f}", r)


@case("sm-box-good", "sheetmetal", "good", "heldout", "a C channel with inward lips that clear each other, holes well away from the bends")
def _():
    return said("sheetmetal", sm(segments=[15, 40, 80, 40, 15], bends=[{"angle": 90, "r": 2.0}] * 4, cutouts=[{"seg": 2, "x": 20, "y": 20, "d": 5}, {"seg": 2, "x": 60, "y": 20, "d": 5}]))


# ================================================================== unfold (STEP in, flat out)
def bracket(w=60.0, t=2.0, r=6.0, a=80.0, b=50.0):
    """L bracket: base from x = 0 to a, bend, flange up; bottom outside. Built here, not by PHLASMA."""
    yz = lambda x0, x1, z0, z1: Pos(x0, 0, z0) * Box(x1 - x0, w, z1 - z0, align=(Align.MIN,) * 3)
    base = yz(0, a, 0, t)
    c = Pos(a, 0, t + r)
    ring = Rot(-90, 0, 0) * (Cylinder(r + t, w, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(r, w, align=(Align.CENTER, Align.CENTER, Align.MIN)))
    bend = (c * ring) & yz(a, a + r + t, 0, t + r)
    return base + bend + yz(a + r, a + r + t, t + r, t + r + b)


def uf(shape, k=0.4, **kw):
    d = tempfile.mkdtemp()
    f = os.path.join(d, "s.step")
    export_step(shape if isinstance(shape, Compound) else Compound(shape.wrapped), f)
    v, r, out = verb("sheetmetal", {"step": f, "k": k, **kw}, d)
    return v, r, os.path.join(out, "s_flat.dxf"), os.path.join(out, "s_flat.svg")


BRK = (80 + 50 + (6 + 0.8) * math.pi / 2) * 60      # flat area of bracket() at k 0.4


@case("uf-hole-in-bend", "unfold", "bad", "dev", "a 4 mm hole drilled through the middle of the bend must be in the flat pattern")
def _():
    s = bracket() - Pos(80, 30, 8) * Rot(0, 135, 0) * Cylinder(2, 30, align=(Align.CENTER, Align.CENTER, Align.MIN))
    v, r, f, _s = uf(s)
    n = len(read_cut(f)["closed"]) - 1
    return delivered(v, "" if n == 1 else f"{n} holes in the DXF, the part has one")


@case("uf-hole-on-tangent", "unfold", "bad", "heldout", "a 10 x 10 window half on the flat, half in the bend: the flat must lose its whole area")
def _():
    s = bracket() - Pos(75, 25, -1) * Box(10, 10, 6, align=(Align.MIN,) * 3)
    v, r, f, _s = uf(s)
    a = sum(g.area for g in finished(f))
    # inside the bend the 5 mm in x covers an arc from 0 to asin(5 / R): between the values on the inner (R 6) and outer (R 8) surface
    lo, hi = (BRK - 10 * (5 + 6.8 * math.asin(5 / R)) for R in (6.0, 8.0))
    return delivered(v, "" if lo - 2 < a < hi + 2 else f"flat area {a:.0f} mm2, should be {lo:.0f} to {hi:.0f}")


@case("uf-countersink", "unfold", "bad", "dev", "a countersunk hole (5 through, 10 at the face): a laser can cut 5 mm, not a 10 mm hole, and the sink must be called out")
def _():
    s = bracket() - Pos(40, 30, 0) * Cylinder(2.5, 20) - Pos(40, 30, 0) * Cone(5, 2.5, 2, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Pos(60, 30, 2) * Rot(180, 0, 0) * Cone(5, 2.5, 2, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Pos(60, 30, 0) * Cylinder(2.5, 20)
    v, r, f, _s = uf(s)
    d = sorted(round(2 * math.sqrt(p.area / math.pi), 1) for p in sorted(read_cut(f)["closed"], key=lambda p: -p.area)[1:])
    return delivered(v, f"reported as a plain sheet, holes {d}")


@case("uf-pocket", "unfold", "bad", "heldout", "a 12 mm pocket 1 mm deep in 2 mm sheet is not a flat-cut feature; it must not be dropped or cut through without a word")
def _():
    v, r, f, _s = uf(bracket() - Pos(40, 30, 1) * Cylinder(6, 5, align=(Align.CENTER, Align.CENTER, Align.MIN)))
    return delivered(v, f"reported as a plain sheet with {len(read_cut(f)['closed']) - 1} holes")


@case("uf-lost-tab", "unfold", "bad", "dev", "a 300 x 200 plate with a small sharp-cornered tab standing on its edge: the walk cannot cross the corner, and 0.3 % of volume hides it")
def _():
    s = Box(300, 200, 2, align=(Align.MIN,) * 3) + Pos(298, 90, 0) * Box(2, 12, 17, align=(Align.MIN,) * 3)
    v, r, f, _s = uf(s)
    a = sum(g.area for g in finished(f))
    return delivered(v, "" if a > 60000 + 12 * 12 else f"flat area {a:.0f} mm2: the tab is gone")


@case("uf-overlapping-flat", "unfold", "bad", "heldout", "flanges on both edges of an inside corner unfold onto each other: no single blank makes this part")
def _():
    base = Box(100, 100, 2, align=(Align.MIN,) * 3) - Pos(50, 50, -1) * Box(60, 60, 9, align=(Align.MIN,) * 3)
    one = bracket(w=36, r=2.0, a=50.0, b=20.0)           # flange on the x = 50 edge, running from y = 58 up
    fl = Pos(0, 60, 0) * one
    two = Rot(0, 0, 90) * Pos(0, -96, 0) * one           # the same flange turned onto the y = 50 edge
    s = base + fl + two
    v, r, f, _s = uf(s)
    return delivered(v, "overlapping flanges were merged into one outline")


@case("uf-split-flange", "unfold", "good", "heldout", "one bend, flange split by a slot down to the bend: both halves and the gap between them are in the flat")
def _():
    s = bracket() - Pos(80, 25, 8) * Box(20, 10, 60, align=(Align.MIN,) * 3)
    v, r, f, _s = uf(s)
    a = sum(g.area for g in finished(f))
    return accepted(v, "" if abs(a - (BRK - 500)) < 5 else f"{a:.0f} vs {BRK - 500:.0f}", r)


@case("uf-bracket-good", "unfold", "good", "dev", "a plain L bracket with two holes: area, hole count and hole spacing from arithmetic")
def _():
    s = bracket() - Pos(30, 30, 0) * Cylinder(3, 20) - Pos(80, 30, 40) * Rot(0, 90, 0) * Cylinder(4, 40)
    v, r, f, _s = uf(s)
    c = sorted(read_cut(f)["closed"], key=lambda p: -p.area)
    a = sum(g.area for g in finished(f))
    gap = c[1].centroid.distance(c[2].centroid) if len(c) == 3 else 0
    want = 50 + 6.8 * math.pi / 2 + (40 - 8)
    ok = len(c) == 3 and abs(a - (BRK - math.pi * 25)) < 3 and abs(gap - want) < 0.02
    return accepted(v, "" if ok else f"{len(c)} loops, {a:.1f} mm2, spacing {gap:.3f} vs {want:.3f}", r)


@case("uf-split-bend-face-good", "unfold", "good", "heldout", "a hat section with 30 degree bends, K 0.44: flat length from arithmetic")
def _():
    from phlasma.cad import sheetmetal as SM
    th = math.radians(30)
    s = SM.folded(sm(k=0.44, segments=[30, 40, 50, 40, 30], bends=[{"angle": 30, "r": 3.0, "dir": x} for x in ("up", "down", "down", "up")]))
    v, r, f, _s = uf(s, 0.44)
    b = Polygon(max(read_cut(f)["closed"], key=lambda p: p.area)).minimum_rotated_rectangle.exterior.coords
    L = max(math.dist(b[i], b[i + 1]) for i in range(2))
    want = 190 + 4 * th * (3 + 0.88)
    return accepted(v, "" if abs(L - want) < 0.02 else f"{L:.3f} vs {want:.3f}", r)


@case("uf-svg-mirrored", "unfold", "bad", "heldout", "the unfolded SVG must show the same hand as the DXF")
def _():
    v, r, f, s = uf(bracket() - Pos(20, 45, 0) * Cylinder(3, 20))
    c = sorted(read_cut(f)["closed"], key=lambda p: -p.area)
    b = c[0].bounds
    o = np.array([c[1].centroid.x - (b[0] + b[2]) / 2, c[1].centroid.y - (b[1] + b[3]) / 2])
    subs = re.findall(r"M([^Z]+)Z", open(s).read())
    ring = re.match(r"\s*(\S+) (\S+) a(\S+) ", subs[1])          # a drilled hole is written as a true circle, two arcs from its left edge: read it as points here
    if ring:
        x, y, k = map(float, ring.groups())
        subs[1] = "L".join(f"{x + k - k * math.cos(t)} {y + k * math.sin(t)}" for t in np.linspace(0, 2 * math.pi, 48, endpoint=False))
    P = [np.array([[float(x) for x in re.split(r"[ ,]+", q.strip())] for q in t.split("L")]) for t in subs[:2]]
    q = Polygon(P[1]).centroid.coords[0] - (P[0].min(0) + P[0].max(0)) / 2
    q = np.array([q[0], -q[1]])
    return delivered(v, "" if np.allclose(o, q, atol=0.2) else f"hole offset {o.round(1)} in the DXF, {q.round(1)} in the SVG: mirrored")


# ================================================================== drawing
def drawn(parts, **job):
    """export parts as one STEP and run the drawing verb"""
    d = tempfile.mkdtemp()
    kids = []
    for n, s in parts:
        s = Compound(s.wrapped) if not isinstance(s, Compound) else s
        s.label = n
        kids.append(s)
    c = Compound(children=kids)
    c.label = "asm"
    export_step(c, os.path.join(d, "a.step"))
    v, r, out = verb("drawing", {"step": "a.step", **job}, d)
    return v, r, out, json.load(open(os.path.join(out, "drawings.json")))["sheets"]


def split_hole_plate():
    """80 x 50 x 10 plate with a 12 mm hole whose wall is two half cylinders, as many exporters write it"""
    o = Wire.make_polygon([(0, 0, 0), (80, 0, 0), (80, 50, 0), (0, 50, 0)], close=True)
    a = Edge.make_three_point_arc(Vector(34, 25), Vector(40, 31), Vector(46, 25))
    b = Edge.make_three_point_arc(Vector(46, 25), Vector(40, 19), Vector(34, 25))
    return Solid.extrude(Face(o, [Wire([a, b])]), Vector(0, 0, 10))


@case("dr-dxf-units", "drawing", "bad", "dev", "the drawing DXF is laid out in paper millimetres (A3 is 420 wide): it must not declare metres")
def _():
    v, r, out, sh = drawn([("plate", Box(60, 30, 12))])
    u = ezdxf.readfile(os.path.join(out, sh[1]["dxf"])).header.get("$INSUNITS", 0)
    return delivered(v, "" if u == 4 else f"$INSUNITS {u}")


@case("dr-dxf-scale-unstated", "drawing", "bad", "heldout", "a 1000 mm part drawn at 1:10 measures 100 mm in the DXF: the file must state its scale")
def _():
    v, r, out, sh = drawn([("rail", Box(1000, 60, 30))])
    doc = ezdxf.readfile(os.path.join(out, sh[1]["dxf"]))
    P = [p for e in doc.modelspace() if e.dxftype() == "LWPOLYLINE" for p in e.get_points("xy")]
    txt = " ".join(e.dxf.text for e in doc.modelspace() if e.dxftype() == "TEXT")
    full = np.ptp([p[0] for p in P]) > 999
    return delivered(v, "" if full or sh[1]["scale"] in txt else f"drawn at {sh[1]['scale']}, not stated in the file")


@case("dr-split-hole", "drawing", "bad", "dev", "a hole whose wall is two half cylinders is still a 12 mm hole and belongs in the hole table")
def _():
    v, r, out, sh = drawn([("plate", split_hole_plate())])
    h = [x for x in sh[1]["holes"] if x["kind"] == "hole"]
    return delivered(v, "" if [x["d"] for x in h] == [12.0] else f"hole table {h}")


@case("dr-radial-hole", "drawing", "bad", "heldout", "a 6 mm radial hole in a tube has no flat circular edge; it must still be in the hole table")
def _():
    tube = Cylinder(20, 60) - Cylinder(15, 60) - Pos(10, 0, 0) * Rot(0, 90, 0) * Cylinder(3, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
    v, r, out, sh = drawn([("tube", tube)])
    d = sorted(x["d"] for x in sh[1]["holes"] if x["kind"] == "hole")
    return delivered(v, "" if 6.0 in d else f"hole table has {d}")


@case("dr-gdt-no-such-hole", "drawing", "bad", "dev", "a position tolerance for 8 mm holes on a part with only 5 mm holes: it must not vanish from the sheet")
def _():
    s = Box(60, 40, 10) - Pos(10, 0, 0) * Cylinder(2.5, 10)
    v, r, out, sh = drawn([("plate", s)], gdt={"plate": {"datums": {"A": "-z"}, "holes": [{"d_min": 7.9, "d_max": 8.1, "position": 0.1, "datums": ["A"]}]}})
    return delivered(v, "" if sh[1].get("gdt", {}).get("frames") else "the tolerance was dropped silently")


@case("dr-gdt-mixed-diameters", "drawing", "bad", "heldout", "one callout that catches a 5 mm and an 8 mm hole must not print '2x 5.00'")
def _():
    s = Box(60, 40, 10) - Pos(10, 0, 0) * Cylinder(2.5, 10) - Pos(-10, 0, 0) * Cylinder(4, 10)
    v, r, out, sh = drawn([("plate", s)], gdt={"plate": {"datums": {"A": "-z"}, "holes": [{"position": 0.1, "datums": ["A"]}]}})
    t = open(os.path.join(out, sh[1]["svg"])).read()
    return delivered(v, "prints '2x' of one diameter" if re.search(r"2x [^ <]*[58]\.00", t) else "")


@case("dr-41-parts", "drawing", "bad", "heldout", "an assembly of 41 parts: the 41st must not go without a sheet and without a word")
def _():
    v, r, out, sh = drawn([(f"p{i}", Pos(12 * i, 0, 0) * Box(10, 10, 10)) for i in range(41)])
    return delivered(v, "" if len(sh) == 42 else f"{len(sh) - 1} part sheets for 41 parts")


@case("dr-blind-hole-good", "drawing", "good", "dev", "overall size, a blind hole's depth and a through hole as modelled")
def _():
    s = Box(90, 45, 20) - Pos(20, 0, 10) * Cylinder(4, 24, align=(Align.CENTER,) * 3) - Pos(-20, 5, 0) * Cylinder(3, 20)
    v, r, out, sh = drawn([("block", s)])
    t = open(os.path.join(out, sh[1]["svg"])).read()
    h = sorted((x["d"], x["len"]) for x in sh[1]["holes"])
    ok = h == [(6.0, 20.0), (8.0, 12.0)] and all(x in t for x in ("90.00", "45.00", "20.00"))
    return accepted(v, "" if ok else str(h), r)


@case("dr-tilted-rod-good", "drawing", "good", "heldout", "a 10 mm rod 100 long tilted 30 degrees: overall height 100 cos 30 + 10 sin 30")
def _():
    v, r, out, sh = drawn([("rod", Rot(0, 30, 0) * Cylinder(5, 100))])
    want = (100 * math.sin(math.radians(30)) + 10 * math.cos(math.radians(30)), 10.0, 100 * math.cos(math.radians(30)) + 10 * math.sin(math.radians(30)))
    ok = max(abs(a - b) for a, b in zip(sh[1]["size_mm"], want)) < 0.01
    return accepted(v, "" if ok else f"{sh[1]['size_mm']} vs {want}", r)


# ================================================================== buildable
def flat(d, name, mat="5052", stock=0.125, **kw):
    return {"file": name, "material": mat, "stock_in": stock, **kw}


def built(d, *items, **job):
    return said("buildable", {"flat": list(items), **job}, d)


@case("bd-too-big", "buildable", "bad", "dev", "130 x 20 in of 5052 0.125: the vendor's largest custom-quote part is 119 x 59 in", SCS)
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(3302, 508)])))


@case("bd-4130-too-wide", "buildable", "bad", "heldout", "60 x 40 in of 4130: 4130 sheets stop at 119 x 35 in", SCS)
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(1524, 1016)]), "4130", 0.125))


@case("bd-too-small", "buildable", "bad", "heldout", "a 10 x 10 mm part in 0.250 in 5052: the smallest the vendor cuts is 0.5 x 0.75 in", SCS)
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(10, 10)]), "5052", 0.25))


@case("bd-inch-good", "buildable", "good", "dev", "4 x 3 in plate with a 0.3 in hole in 0.25 stock, DXF in inches: good")
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 1, [rect(4, 3)], [(2, 1.5, 0.15)]), "6061", 0.25))


@case("bd-inch-too-big", "buildable", "bad", "heldout", "125 x 30 drawn in inches is over three metres long, not 125 mm", SCS)
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 1, [rect(125, 30)]), "6061", 0.25))


@case("bd-metres", "buildable", "bad", "dev", "a 100 x 80 part whose DXF declares metres opens 100 m wide at the vendor")
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 6, [rect(100, 80)])))


@case("bd-open-contour", "buildable", "bad", "dev", "a hole drawn as a 350 degree arc is an open contour: no hole would be cut")
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80)], arcs=[(50, 40, 10, 0, 350)])))


@case("bd-duplicate-contour", "buildable", "bad", "dev", "the same hole twice on top of itself is cut twice")
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80)], [(50, 40, 10), (50, 40, 10)])))


@case("bd-hole-crosses-edge", "buildable", "bad", "heldout", "a hole that crosses the outline is two crossing contours, not a part")
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80)], [(100, 40, 10)])))


@case("bd-second-part-bad", "buildable", "bad", "heldout", "two parts in one DXF; the small one has a hole far under the minimum", SCS_MIN)
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80), rect(40, 40, 120, 0)], [(140, 20, 0.5)]), "5052", 0.25))


@case("bd-unknown-material", "buildable", "bad", "dev", "'unobtainium' has no stock list: the file cannot be called ready")
def _():
    d = tempfile.mkdtemp()
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80)]), "unobtainium", 0.125))


@case("bd-unknown-vendor", "buildable", "bad", "heldout", "the job names a vendor PHLASMA has no rules for")
def _():
    d = tempfile.mkdtemp()
    export_step(Box(40, 40, 20), os.path.join(d, "b.step"))
    return said("buildable", {"machined": [{"file": "b.step", "material": "6061", "vendor": "Acme Cuts"}]}, d)


@case("bd-same-file-twice", "buildable", "bad", "dev", "one DXF ordered in 0.250 in (hole too small) and in 0.080 in (fine): the bad order must not be overwritten by the good one", SCS_MIN)
def _():
    d = tempfile.mkdtemp()
    f = dxf(d, "a.dxf", 4, [rect(100, 80)], [(50, 40, 1.5)])
    return built(d, flat(d, f, "5052", 0.25), flat(d, f, "5052", 0.08))


@case("bd-arc-slot", "buildable", "bad", "dev", "a curved slot 2 mm wide in 6.35 mm stock is narrower than the minimum cut", SCS_MIN)
def _():
    d = tempfile.mkdtemp()
    a = np.linspace(0.2, math.pi - 0.2, 60)
    p = [(50 + 31 * math.cos(t), 20 + 31 * math.sin(t)) for t in a] + [(50 + 29 * math.cos(t), 20 + 29 * math.sin(t)) for t in a[::-1]]
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80), p]), "5052", 0.25))


@case("bd-step-mismatch", "buildable", "bad", "dev", "the STEP has a 20 mm hole that the DXF lacks: the wrong part would be cut")
def _():
    d = tempfile.mkdtemp()
    export_step(Box(100, 80, 3.175) - Cylinder(10, 5), os.path.join(d, "a.step"))
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80)]), step="a.step"))


@case("bd-countersink", "buildable", "bad", "heldout", "a countersunk plate is not a laser part")
def _():
    d = tempfile.mkdtemp()
    export_step(Box(100, 80, 6.35) - Cylinder(3.5, 10) - Pos(0, 0, 3.175) * Rot(180, 0, 0) * Cone(7, 3.5, 3.5, align=(Align.CENTER, Align.CENTER, Align.MIN)), os.path.join(d, "a.step"))
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80)], [(50, 40, 3.5)]), "5052", 0.25, step="a.step"))


@case("bd-billet-too-big", "buildable", "bad", "heldout", "a 10 x 10 x 10 in 6061 block: the vendor's billet limit is 7 x 7 x 12 in", SCS)
def _():
    d = tempfile.mkdtemp()
    export_step(Box(254, 254, 254), os.path.join(d, "b.step"))
    return said("buildable", {"machined": [{"file": "b.step", "material": "6061"}]}, d)


@case("bd-plate-good", "buildable", "good", "dev", "a plain plate with two 20 mm holes, DXF and STEP agree")
def _():
    d = tempfile.mkdtemp()
    export_step(Box(100, 80, 6.35) - Pos(20, 0, 0) * Cylinder(10, 9) - Pos(-20, 0, 0) * Cylinder(10, 9), os.path.join(d, "a.step"))
    return built(d, flat(d, dxf(d, "a.dxf", 4, [rect(100, 80)], [(30, 40, 10), (70, 40, 10)]), "5052", 0.25, step="a.step"))


@case("bd-flat-pattern-hole", "buildable", "bad", "heldout", "a flat pattern with bend lines: the 1 mm hole on the second, smaller flange must be seen", SCS_MIN)
def _():
    d = tempfile.mkdtemp()
    from phlasma.cad import sheetmetal as SM
    SM.flat_pattern(sm(t=3.175, w=60, segments=[90, 50], bends=[{"angle": 90, "r": 3.2}], cutouts=[{"seg": 1, "x": 25, "y": 30, "d": 1}]), os.path.join(d, "a.dxf"))
    return built(d, flat(d, "a.dxf"))


@case("bd-chamfered-lines-good", "buildable", "good", "heldout", "an outline made of loose LINE and ARC entities, good proportions")
def _():
    d = tempfile.mkdtemp()
    f = dxf(d, "a.dxf", 4, lines=[((10, 0), (100, 0)), ((100, 0), (100, 80)), ((100, 80), (0, 80)), ((0, 80), (0, 10))], arcs=[(10, 10, 10, 180, 270)], circles=[(50, 40, 8)])
    return built(d, flat(d, f))


# ================================================================== flat_guide, laminate, jewelry, shape
@case("fg-blade-does-not-fit", "flat_guide", "bad", "dev", "side clearance -0.5 mm: the slot is narrower than the blade")
def _():
    return said("flat_guide", {"blade_width_mm": 25, "blade_thickness_mm": 3, "slot_side_clearance_mm": -0.5})


@case("fg-plunger-wider-than-blade", "flat_guide", "bad", "heldout", "a 9 mm plunger bore under a 6 mm blade opens past the blade: nothing for the plunger to push on")
def _():
    return said("flat_guide", {"blade_width_mm": 6, "blade_thickness_mm": 3, "plunger_bore_d_mm": 9.0})


@case("fg-good", "flat_guide", "good", "heldout", "a 25 mm blade with the default slot")
def _():
    return said("flat_guide", {"blade_width_mm": 25, "blade_thickness_mm": 3})


@case("jw-snap-too-big", "jewelry", "bad", "dev", "the largest stock stone not over 0.6 mm does not exist; offering 1.0 mm is a stone that does not fit")
def _():
    from phlasma.cad.jewelry import snap_round
    try:
        x = snap_round(0.6)
    except ValueError as e:
        return "refused", str(e)
    return ("pass", f"offers {x} mm") if x is not None and x > 0.6 else ("fail", str(x))


@case("lam-good", "laminate", "good", "dev", "two 200 g plies a face, 3 mm of 60 kg/m3 core, 150 g film twice, 200 g paint, no allowance: 800/0.55 + 180 + 300 + 200 g/m2")
def _():
    from phlasma.cad.laminate import layup
    x = layup(structure=0.0)["nominal"]
    return ("pass" if abs(x - (800 / .55 + 680) / 1000) < 1e-4 else "fail"), str(x)


@case("lam-no-fibre", "laminate", "bad", "heldout", "a laminate with no plies has no skin: a mass for it is meaningless")
def _():
    from phlasma.cad.laminate import layup
    try:
        x = layup(plies_per_face=0)["nominal"]
    except ValueError as e:
        return "refused", str(e)
    return "pass", str(x)


@case("sh-local-crumple", "shape", "bad", "heldout", "a flat 200 mm panel with a crumpled 30 mm corner (ripple 2 mm high, 8 mm long): most edges are flat, the corner is not")
def _():
    import trimesh
    from phlasma.cad.shape import shape_check
    n = 201
    g = np.linspace(0, 200, n)
    X, Y = np.meshgrid(g, g, indexing="ij")
    Z = np.where((X < 30) & (Y < 30), 2 * np.sin(2 * math.pi * X / 8), 0.0)
    i = np.arange(n * n).reshape(n, n)
    a, b, c, e = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
    m = trimesh.Trimesh(np.c_[X.ravel(), Y.ravel(), Z.ravel()], np.r_[np.c_[a, b, c], np.c_[a, c, e]], process=False)
    f = os.path.join(tempfile.mkdtemp(), "p.stl")
    m.export(f)
    r = shape_check({"name": "p", "mesh": f})
    if r["pass"] and r.get("not_checked"):           # read since 1 Jan 2027, when shape_check began to say so; not a detection (docs/benchmarks/false_passes.md)
        return "refused", "stated not checked: " + r["not_checked"]
    return ("pass" if r["pass"] else "fail"), f"R95 {r['r95_mm']:.1f}, tightest {r['r_min_mm']:.2f}"


# ================================================================== cam (owned by another thread: cases and repros only)
TOOL = {"id": 1, "d": 6.0, "flutes": 3, "kind": "endmill", "vc_m_min": 250.0, "fz_mm": 0.04, "max_rpm": 18000}


def cam(d=None, **kw):
    return verb("cam", {"part": {"polygon": rect(40, 30)}, "thickness_mm": 6.0, "material": "6061-T6", "tools": [TOOL], "sim": {"px_mm": 0.2},
                        "ops": [{"op": "profile", "tool": 1, "region": "outline", "side": "outside", "depth": 6.3, "stepdown": 2.1}], **kw}, d)


@case("cam-not-cut-through", "cam", "bad", "dev", "a 3 mm deep profile in 6 mm stock leaves the part attached all round")
def _():
    v, r, out = cam(ops=[{"op": "profile", "tool": 1, "region": "outline", "side": "outside", "depth": 3.0, "stepdown": 1.5}])
    return v, str(r["metrics"]["stock_left_mm2"])


@case("cam-inch-dxf", "cam", "bad", "dev", "a DXF in inches (2 x 1.5) must be cut 50.8 x 38.1 mm")
def _():
    d = tempfile.mkdtemp()
    dxf(d, "a.dxf", 1, [rect(2, 1.5)])
    v, r, out = cam(d, part={"dxf": os.path.join(d, "a.dxf")})
    x = [float(m) for m in re.findall(r"X(-?[\d.]+)", open(os.path.join(out, "program.nc")).read())]
    return delivered(v, "" if np.ptp(x) > 50 else f"tool path is {np.ptp(x):.1f} mm wide for a 50.8 mm part")


@case("cam-pocket-corners-left", "cam", "bad", "heldout", "a 6 mm tool cannot clear the square corners of a pocket; the metal left there must fail a check")
def _():
    v, r, out = cam(pocket={"polygon": rect(20, 14, 10, 8)}, ops=[{"op": "profile", "tool": 1, "region": "pocket", "side": "inside", "depth": 3.0, "stepdown": 3.0},
                                                                   {"op": "profile", "tool": 1, "region": "outline", "side": "outside", "depth": 6.3, "stepdown": 2.1}])
    return v, f"stock left {r['metrics']['stock_left_mm2']} mm2"


@case("cam-outline-good", "cam", "good", "heldout", "a 40 x 30 plate profiled through 6 mm with a 6 mm tool; G21, and X spans part + tool")
def _():
    v, r, out = cam()
    t = open(os.path.join(out, "program.nc")).read()
    x = [float(m) for m in re.findall(r"X(-?[\d.]+)", t)]
    ok = "G21" in t and "G20" not in t and min(x) <= -3 + 1e-6 and max(x) >= 43 - 1e-6
    return accepted(v, "" if ok else f"{min(x)}..{max(x)}", r)


# ================================================================== second held-out set, written after the fixes and scored on the code before and after them
@case("p2-dxf-block", "cut_nest", "bad", "heldout", "a cutout that sits in a block (INSERT at 2x) is part of the drawing")
def _():
    d = tempfile.mkdtemp()
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    doc.blocks.new("SQ").add_lwpolyline(rect(10, 10), close=True)
    doc.modelspace().add_lwpolyline(rect(100, 60), close=True)
    doc.modelspace().add_blockref("SQ", (30, 20), {"xscale": 2, "yscale": 2})
    doc.saveas(os.path.join(d, "a.dxf"))
    v, r, f = nest_file([{"name": "a", "dxf": "a.dxf"}], d)
    a = _area_mm(f, 0.2)
    return delivered(v, "" if abs(a - 5600) < 5 else f"area {a:.0f}, should be 5600")


@case("p2-slot-from-arcs-good", "buildable", "good", "heldout", "an obround slot of two lines and two arcs, 8 x 30 mm, in 0.25 in stock")
def _():
    d = tempfile.mkdtemp()
    f = dxf(d, "a.dxf", 4, [rect(100, 80)], lines=[((39, 36), (61, 36)), ((61, 44), (39, 44))], arcs=[(39, 40, 4, 90, 270), (61, 40, 4, 270, 90)])
    return built(d, flat(d, f, "5052", 0.25))


@case("p2-slot-from-arcs-narrow", "buildable", "bad", "heldout", "the same slot 5 mm wide in 6.35 mm stock", SCS_MIN)
def _():
    d = tempfile.mkdtemp()
    f = dxf(d, "a.dxf", 4, [rect(100, 80)], lines=[((39, 37.5), (61, 37.5)), ((61, 42.5), (39, 42.5))], arcs=[(39, 40, 2.5, 90, 270), (61, 40, 2.5, 270, 90)])
    return built(d, flat(d, f, "5052", 0.25))


@case("p2-long-thin-diagonal-good", "buildable", "good", "heldout", "a 110 x 4 in bar drawn at 45 degrees still fits a 119 x 59 in sheet", SCS)
def _():
    d = tempfile.mkdtemp()
    c = math.cos(math.pi / 4)
    L, W = 2794 * c, 101.6 * c
    return built(d, flat(d, dxf(d, "a.dxf", 4, [[(W, 0), (W + L, L), (L, L + W), (0, W)]])))


@case("p2-3d-dxf-empty", "buildable", "bad", "heldout", "a DXF with only text in it has nothing to cut")
def _():
    d = tempfile.mkdtemp()
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_text("PLATE 100 x 80")
    doc.saveas(os.path.join(d, "a.dxf"))
    return built(d, flat(d, "a.dxf"))


@case("p2-up-down-true", "unfold", "good", "heldout", "a Z part from a STEP: one bend up, one down, seen from the same side")
def _():
    from phlasma.cad import sheetmetal as SM
    v, r, f, s = uf(SM.folded(sm(segments=[90, 30, 40], bends=[{"angle": 90, "r": 3.0}, {"angle": 60, "r": 3.0, "dir": "down"}])))
    b = json.load(open(r["outputs"]["report"]))["bends"]
    # the first segment is the largest face; seen from its top or its bottom the two directions swap together, and they always differ
    ok = len(b) == 2 and {x["dir"] for x in b} == {"up", "down"} and sorted(round(x["angle_deg"]) for x in b) == [60, 90]
    return accepted(v, "" if ok else str(b), r)


@case("p2-open-hem-direction", "unfold", "bad", "heldout", "an open hem folded onto the face you look at is 'up', onto the far face 'down': both cannot read the same")
def _():
    from phlasma.cad import sheetmetal as SM
    got = []
    for dr in ("up", "down"):
        sol = SM.folded(sm(segments=[90, 15], bends=[{"hem": "open", "gap": 4.0, "dir": dr}], cutouts=[{"seg": 0, "x": 20, "y": 12, "d": 6}]))
        v, r, f, s = uf(sol)
        rep = json.load(open(r["outputs"]["report"]))
        # the referee's own reading: on which side of the long plate's root face does the hem lie? the DXF is a mirror image if seen from below
        c = sorted(read_cut(f)["closed"], key=lambda p: -p.area)
        b = c[0].bounds
        xy = np.array(c[1].centroid.coords[0])
        line = np.array(rep["bends"][0]["line"]).mean(0)
        ctr = np.array([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2])
        u = (line - ctr) / np.linalg.norm(line - ctr)                 # from the plate towards the hem = +x of the part
        left = float(np.cross(np.r_[u, 0], np.r_[xy - ctr, 0])[2])    # the hole is 8 mm towards -y of the middle: seen from above it lies right of +x
        above = left < 0
        got.append((rep["bends"][0]["dir"], "up" if (dr == "up") == above else "down"))
    return delivered(v, "" if all(a == b for a, b in got) else f"(reported, true) {got}")


@case("p2-sharp-box-corner-good", "unfold", "good", "heldout", "a plate with rounded plan corners, an obround slot and two flanges on opposite edges")
def _():
    a = bracket(w=60, r=3.0, a=50, b=25)
    s = a + Rot(0, 0, 180) * Pos(0, -60, 0) * a
    s = s - Pos(0, 30, 0) * Box(8, 20, 20) - Pos(0, 20, 0) * Cylinder(4, 20) - Pos(0, 40, 0) * Cylinder(4, 20)
    v, r, f, _s = uf(s)
    want = (100 + 2 * (25 + 3.8 * math.pi / 2)) * 60 - (160 + math.pi * 16)
    g = sum(x.area for x in finished(f))
    return accepted(v, "" if abs(g - want) < 2 else f"{g:.1f} vs {want:.1f}", r)


@case("p2-bend-hole-position", "unfold", "good", "heldout", "a hole through the middle of a 90 degree bend lands on the bend line, half the allowance past the tangent")
def _():
    s = bracket() - Pos(80, 20, 8) * Rot(0, 135, 0) * Cylinder(1.5, 30, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Pos(40, 20, 0) * Cylinder(3, 20)
    v, r, f, _s = uf(s)
    c = sorted(read_cut(f)["closed"], key=lambda p: -p.area)
    d = c[1].centroid.distance(c[2].centroid) if len(c) == 3 else -1
    return accepted(v, "" if abs(d - (40 + 6.8 * math.pi / 4)) < 0.03 else f"{d:.3f} vs {40 + 6.8 * math.pi / 4:.3f}", r)


@case("p2-wrong-k-note", "unfold", "bad", "heldout", "unfolding a STEP with K = 4 (meant 0.4) makes the blank too long")
def _():
    v, r, f, _s = uf(bracket(), 4.0)
    return v, ""


@case("p2-thickness-override-wrong", "unfold", "bad", "heldout", "the job says 2.03 mm sheet, the STEP is 2.0: the allowance is for another sheet")
def _():
    v, r, f, _s = uf(bracket(), 0.4, thickness=2.03)
    return v, ""


@case("p2-counterbored-hole-table", "drawing", "good", "heldout", "a counterbored hole is two cylinders: 6 through, 11 x 5 deep, and a boss of 20")
def _():
    s = Box(60, 40, 15) - Pos(-15, 0, 0) * Cylinder(3, 15) - Pos(-15, 0, 5) * Cylinder(5.5, 5) + Pos(15, 0, 12.5) * Cylinder(10, 10)
    v, r, out, sh = drawn([("b", s)])
    h = sorted((x["kind"], x["d"], x["len"]) for x in sh[1]["holes"])
    return accepted(v, "" if h == [("boss", 20.0, 10.0), ("hole", 6.0, 10.0), ("hole", 11.0, 5.0)] else str(h), r)


@case("p2-slot-ends-not-holes", "drawing", "good", "heldout", "an obround slot and rounded corners are not holes")
def _():
    s = Box(60, 40, 5) - Box(20, 8, 9) - Pos(-10, 0, 0) * Cylinder(4, 9) - Pos(10, 0, 0) * Cylinder(4, 9)
    v, r, out, sh = drawn([("b", s)])
    return accepted(v, "" if sh[1]["holes"] == [] else str(sh[1]["holes"]), r)


@case("p2-cutlist-grain-tilted", "export.cutlist", "bad", "heldout", "a short wide panel tilted 15 degrees: 120 along the grain, 300 across, 18 thick")
def _():
    from phlasma.cad import export as X
    from phlasma.cad.part import Model
    m = Model("m", "mm", "furniture")
    m.solid("panel", Rot(0, 15, 0) * Box(120, 300, 18), "walnut", grain="x")
    _, rows = X.cutlist(m, tempfile.mkdtemp())
    q = [rows[0][k] for k in "LWT"]
    return delivered("pass", "" if max(abs(a - b) for a, b in zip(q, (120, 300, 18))) < 0.5 else f"listed as {q}")


@case("p2-hem-crushes-hole", "sheetmetal", "bad", "heldout", "a hole 3 mm from a closed hem in 2 mm sheet: 2.5 t = 5 mm is needed", FICTIV)
def _():
    return said("sheetmetal", sm(segments=[60, 12], bends=[{"hem": "closed"}], cutouts=[{"seg": 0, "x": 54.5, "y": 20, "d": 5}]))


@case("p2-hem-open-good", "sheetmetal", "good", "heldout", "an open hem with a 4 mm gap and a 12 mm return")
def _():
    return said("sheetmetal", sm(segments=[60, 12], bends=[{"hem": "open", "gap": 4.0}]))


@case("p2-hole-crosses-segment-end", "sheetmetal", "bad", "heldout", "a hole centred on the bend tangent of a flange would be cut half in the bend: the folded part and the blank disagree")
def _():
    return said("sheetmetal", sm(cutouts=[{"seg": 1, "x": 0.5, "y": 20, "d": 5}]))


@case("p2-nest-kerf-typo", "cut_nest", "bad", "heldout", "'kerf': 0.5 is not read (the key is kerf_mm): parts would be cut for a 0.2 mm beam")
def _():
    return said("cut_nest", nest_job([{"name": "a", "outline": rect(100, 60)}], kerf=0.5))


@case("p2-nest-acute-good", "cut_nest", "good", "heldout", "a part with a 15 degree point and a 1 mm notch survives a 0.2 mm kerf")
def _():
    o = [(0, 0), (150, 0), (150, 1), (10, 1 + 140 * math.tan(math.radians(15))), (0, 50), (0, 21), (20, 21), (20, 20), (0, 20)]
    v, r, f = nest_file([{"name": "a", "outline": o}])
    a = _area_mm(f, 0.2)
    return accepted(v, "" if abs(a - Polygon(o).area) < 2 else f"{a:.1f} vs {Polygon(o).area:.1f}", r)
