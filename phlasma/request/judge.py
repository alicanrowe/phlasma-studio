"""Judge one candidate against the request: geometry read back from the finished solid (measure.py), rules of the process, and linear-elastic FEA (fem.py), as rows.

    judge(spec, cand, params=None, level="coarse"|"final") -> {"rows", "mass_g", "solid", "objectives", "detail"}        (CONTRACT.md section 4)
    judge_solid(solid, spec, cand, P, level)                                                                        the same for a solid that already exists

Everything is "simulation only, nothing built". `final` writes the solid to STEP, opens the file again, measures and meshes THAT, and solves on two meshes.

ORDER. Cheap rows first (build, interfaces, sizes, process: about 0.2 s). When an interface row, the body row or a size row misses by more than SKIP_BELOW the FEA is skipped and its rows
are returned failed with a margin that follows the worst geometry margin, so that an optimizer still sees which way is better.

HOW INTERFACES BECOME SUPPORTS AND LOADS
  bolt pattern, fixed   Each screw clamps a washer-sized ring of the contact face: outside diameter ISO 7089 (2 d where the table stops), inside the hole. The ring is held by springs in all three
                        directions whose total stiffness is the clamped members' of Shigley eq. 8-20 (30 degree frusta, as in lifecycle.bolted_joint), grip = twice the local thickness: the part and an
                        equal wall of the same material. The springs (and a load's traction) fall to nothing at the washer's rim as 1 - (r / R)^2, MY CHOICE: a clamp's pressure does fade outwards, and a
                        step there would be a singularity of its own. 
                        Outside the rings the wall pushes back where the part is pressed into it and lets go where the part lifts (no friction): WALL_CELLS patches of the contact face on springs of
                        WALL_K, solved exactly. Against cad/solid_contact.py's mortar contact the push is 2 % low and the give 1 % high (tests). The wall is taken flat and as large as the face. It is
                        as soft as softwood: a harder one gives less movement (7 % less on a 60 mm aluminium bracket) but up to 10 % more pull on screws set one above the other.
                        WHAT IS BEHIND THE FACE, key `backed`: true = it lies flat on something solid, which may carry load. false = it stands on bolts, posts or rails or spans a gap: no wall at all.
                        null = not said: no wall in any load case that presses the part into that face (more than PRESS of the force along the normal), so that ground nobody mentioned never does the part's
                        work; the wall stays where a bracket is pulled off it and pried against it. Without the wall a case is solved twice, with every bolt as a spring on its washer ring's mean
                        movement (it holds, and lets the part tilt: no moment) and with the rings clamped as above, and every figure is the worse of the two. Bolts in one line cannot hold an
                        unbalanced load without a moment: then only the clamped rings are judged, and the row says so. A fixed pad is held all over; with backed false it is not judged.
                        Against a Ritz plate on four points and P L^3 / 48 E I the free way is within 2 % (tests); the clamped way alone gives half the sag.
  wood screw, fixed     Its thread is in the wall, so the part is held along the screw under its head, on the far side, and sideways by its shank on the first SHANK diameters of the hole. Nothing is
                        clamped to the wall round the hole: wood shrinks away from a clamp. `grain` turns the whole solve to wood with its grain (grain.py).
  bolt pattern, loaded  The force and its moment about the pattern's centre act on the same rings as one linear traction field with exactly that resultant.
  bore, boss            Sideways force: cosine pressure over the half of the wall that faces it, uniform along the length, resultant at mid length. Force along the axis, and moments: traction over the wall.
                        Fixed: the whole wall is held (a clamped or keyed shaft). A plain running fit would not hold a moment; the row says so.
  pad                   Load: linear traction over the stated outline with exactly the asked resultant at the pad's centre. Fixed: the outline is held almost rigidly (a glued or welded face).
  slot, window          Sideways force on the wall that faces it; force along the normal on a ring half a slot width wide around it. Fixed: that ring is held.
  region                Clamped: the surface inside the box is held almost rigidly, all directions. Supported: that surface can only push along the normal, in REST_CELLS patches, and may lift or turn on
                        its edge. A part that only rests is refused when a load would slide, tip or lift it. Load: linear traction over the surface with the asked resultant at the box's centre (or `at`).
  cavity                Without a floor (an opening as deep as the plate is thick): as a window. Otherwise force along the normal on the floor; sideways on the wall that faces it; pressure on floor and walls.
  `mate` and `free` interfaces carry nothing.
Not modelled: friction, contact other than the wall's, preload stress, self weight (reported in detail when it exceeds 5 % of the load), yielding together with buckling, fatigue, impact, creep.

SOLID WOOD is solved and judged with its grain (grain.py): it runs as the request says (`grain`: "x", "y" or "z"), else as the candidate says (`grain`, the arm of a bracket), else along the part's
longest side. "von Mises" is then the pull across the grain that would use up as much of the wood, held to its tension strength across the grain; the hand rows take the strength of their own
direction. Averages of clear wood for a short test: what a load left on for ten years takes off (to 60 %, FPL-GTR-282 page 5-38) and the spread between boards are for the safety factor to cover.

STRESS NEAR AN IDEALISED SUPPORT. The FEA number there depends on the idealisation, not on the part. These zones are left out of the strength row and the raw maximum is reported beside it in `detail`:
  under a washer        radius of the washer, through the local thickness     -> covered by the rows "bolt bearing", "bolt tear-out", "head pull-through" and "screw strength"
  a fixed pad           within 10 % of sqrt(its area) of the face             -> covered by "strength at the fixed face": N/A + M c/I + 1.5 V/A on the face's own section, from the FEA reactions
  a clamped region      as a fixed pad when it is a flat face; otherwise nothing is left out, and the rim's peak counts
  a fixed bore or boss  within 10 % of its diameter of the wall               -> covered by "bearing" (force / (d L))
  a sharp inside corner within CORNER of the local wall, 0.5 to 2 mm          -> NOT covered by a hand row. An elastic sharp corner has no finite stress; for a ductile metal under a steady load it
                        yields locally and sheds the peak. For brittle or repeatedly loaded parts it matters: give the corner a radius. `detail` counts these edges.
The zone sizes are MY CHOICE. The strength row is factor = strength / highest node-averaged von Mises outside the zones, their borders included.

ROWS THAT PASS AS WARNINGS (ok, margin 1, a "warning" text in the row and in detail["warnings"]; value and limit stay). Two kinds only, and never a row of physics:
  a rule of thumb that the request's own numbers break whatever the design does, while every physics row passes   -> _soften, _edge_given
  a stress peak still moving between the final meshes, when strength passes with room for all that could still come -> _slow_peak

THE PEAK BESIDE A WASHER does not fall to nothing in a thick part. It follows the pull on that screw (moment / screw spacing), not the thickness: an 80 mm nylon finger on two M3 screws 10 mm apart reads
19, 6.0, 3.2, 2.9, 2.5 MPa at 5, 10, 15, 20, 30 mm. Holding the part under the screw's head instead of at its contact face gives the same floor (2.5 MPa), so it is no artefact of the support.

Measured against closed forms, 1 Jan 2027 (`python tests/request/test_judge.py` prints them again). Error of the judge, coarse / final:
  cantilever plate      tip deflection -1.4 / -1.1 %     bending stress -0.7 / +1.3 %     fixed-face row 0
  plate with a hole     peak stress +1.7 / -0.7 %        Kt 2.347
  L bracket             tip deflection -5.5 / -5.1 %     fixed-face row 0. The centre-line theory knows neither the root fillet nor the stiff corner; no closed form for the peak
  pin-loaded lug        peak stress -13 / -6.4 %         Kt 2.852      bearing and tear-out rows 0
So a coarse strength factor can be about 15 % too good at a pin-loaded hole. Accept a part on `final`."""
import itertools
import math
import os
import re
import tempfile
import time

import numpy as np

from ..cad.design import _num as _dnum
from . import grain as GR, matdb, timber
from .measure import Measured, basis, normal
from .timber import HEAD as WOOD_HEAD, SCREWS as WOOD_SCREWS

LABEL = "simulation only, nothing built"
TOL = 0.05                # mm: how far a measured size or position may be from a stated one. MY CHOICE: half of the +-0.1 mm a general machine shop holds, so a nominal model always passes and a wrong one never does
SKIP_BELOW = 0.8          # geometry margin under which the FEA is skipped. MY CHOICE
# (target tets, Netgen curvature safety, element size at a washer's rim over its radius, elements per radius on holes and inside fillets that no washer covers, and
# the most element faces to spend on those, Netgen grading: how fast elements may grow). MY CHOICE: coarse for speed.
# The last one matters most: with Netgen's own sizing at curvature 1 the peak beside a 12 mm hole read 36 % low
MESH = {"coarse": ((1300, 0.7, None, 2.5, 220, 0.7),), "final": ((3000, 1.5, 0.35, 3.5, 600, 0.35), (7000, 2.3, 0.22, 5.0, 1500, 0.35))}
MORE, MORE_MAX = (16000, 3.2, 0.14, 7.0, 3500, 0.35), 20000          # a third mesh, when everything passes but the peak has not settled, for parts whose second mesh has no more tets than this. MY CHOICE
OVER = 2.5                                                  # a mesh with more than this many times its target is made again, coarser. MY CHOICE
CONV_STRESS, CONV_DISP = 0.10, 0.05                         # largest change between the two final meshes. MY CHOICE
CORNER = 0.25
WALL, WALL_CELLS, WALL_K = -1, 40, 10.0                     # the wall behind a bolted part, N/mm3: a softwood stud, about 0.5 GPa across the grain and 50 mm deep. MY CHOICE, on the soft side: masonry, steel and aluminium help more
E_SCREW = 210000.0                                          # MPa, EN 1993-1-1 clause 3.2.6
REST_CELLS = 40
DRIFT = 0.01                                                # share of the load the weak springs may carry. MY CHOICE
PRESS = 0.05                                                # share of a load that pushes a bolted part onto its base from which the base is not taken for granted. MY CHOICE
WEAK = 1e-8                                                 # of a support's stiffness, for parts that only rest. MY CHOICE
STEEL_CLASS = ("8.8", 640.0)                                # MY CHOICE when a screw size is named without a class: ISO 898-1 class 8.8, yield 640 MPa (cad/materials.py 8.8_steel)
WOOD_RINGS = (1.5, 0.75)                                    # elements at a wood screw, at the wall and under its head, over those at a washer: the head is where wood is worked hardest, the wall end only takes the load sideways. MY CHOICE
WOOD_QUICK = 0.45                                           # elements at a wood screw in the quick check, over the head's radius: without them it counted an oak bracket 28% weaker than the final check did, and with them 3% stronger (2 Jan 2027). MY CHOICE
WOOD_MESH = 1.5                                             # a wood screw has two ends where it loads the part, and a small head: for each of them so many times the elements before they are coarsened. MY CHOICE
WOOD_EDGE = 1.5                                             # the same distance in wood: FPL-GTR-282 page 8-16, bolts at least 1.5 diameters from an edge; asked of wood screws too, MY CHOICE
EDGE_MIN = 1.2                                              # EN 1993-1-8 table 3.3, minimum end and edge distance 1.2 d0 (read in secondary sources: eurocodeapplied.com, sdcverifier.com). A steel rule, applied to every material

# ISO 273 clearance holes (fine, medium, coarse): amesweb.info metric clearance hole chart (read). Coarse pitch: ISO 261 (standard values, not re-read).
# Washer outside diameter: ISO 7089, M3 to M12 from the omdl table (extract); None -> 2 d, which is that table's own ratio from M5 up (MY CHOICE)
SCREWS = {2: (2.2, 2.4, 2.6, 0.4, None), 2.5: (2.7, 2.9, 3.1, 0.45, None), 3: (3.2, 3.4, 3.6, 0.5, 7), 4: (4.3, 4.5, 4.8, 0.7, 9), 5: (5.3, 5.5, 5.8, 0.8, 10), 6: (6.4, 6.6, 7.0, 1.0, 12),
          8: (8.4, 9.0, 10.0, 1.25, 16), 10: (10.5, 11.0, 12.0, 1.5, 20), 12: (13.0, 13.5, 14.5, 1.75, 24), 14: (15.0, 15.5, 16.5, 2.0, None), 16: (17.0, 17.5, 18.5, 2.0, None), 20: (21.0, 22.0, 24.0, 2.5, None)}

SHEET_MIN = (0.5, "the sheet itself is the thinnest wall; laser-cut sheet is quoted from 0.5 mm, xometry.eu/en/laser-cutting (stainless 304, extract)")
HUBS = "hubs.com/knowledge-base/how-design-parts-cnc-machining (read)"
SCS = "sendcutsend.com laser guidelines (extract): smallest hole and bridge half the thickness"


# ---------------------------------------------------------------- rows
def row(name, value, limit, op, unit="", source="rule", method="", assumes="", plain="", ok=None):
    v, l = float(value), float(limit)
    if not math.isfinite(v):
        v = 1e9 if v > 0 else -1e9
    good = v >= l * (1 - 1e-9) if op == ">=" else v <= l * (1 + 1e-9)
    num, den = (v, l) if op == ">=" else (l, v)
    m = 1000.0 if den <= 0 else min(1000.0, max(0.0, num / den))
    return {"name": name, "value": _sig(v), "limit": _sig(l), "op": op, "unit": unit, "ok": bool(good if ok is None else ok), "margin": round(m, 5), "required": 1.0, "source": source,
            "method": method, "assumes": assumes, "plain": plain}


def _sig(v):
    return float(f"{v:.6g}")


def _skipped(name, unit, limit, op, worst, why, source):
    m = min(0.95, 0.9 * max(worst, 0.0))
    return {"name": name, "value": None, "limit": limit, "op": op, "unit": unit, "ok": False, "margin": round(m, 5), "required": 1.0, "source": source, "method": "not run: " + why,
            "assumes": "", "plain": "Not worked out, because the shape itself does not fit the request yet."}


# ---------------------------------------------------------------- what each interface should be
def _val(v, P):
    if isinstance(v, str):
        try:
            return _dnum(v.replace("$", ""), {"pi": math.pi, **P})
        except Exception:
            return v                        # a word such as "M5" or "rect"
    if isinstance(v, (list, tuple)):
        return [_val(x, P) for x in v]
    return v


_WORDS = ("id", "role", "kind", "normal", "screw", "hole", "layout", "fit", "along", "restraint", "backed", "wood_screw")


def wanted(spec, cand, P):
    """each interface with the request's own numbers first and the candidate's resolved value only where the request left a null. Nulls left by both raise"""
    out = {}
    for s in spec["interfaces"]:
        c = {k: v if k in _WORDS else _val(v, P) for k, v in (cand.get("interfaces", {}).get(s["id"]) or {}).items()}
        w = {**c, **{k: v if k in _WORDS else _val(v, P) for k, v in s.items() if v is not None}}
        at = [a if a is not None else b for a, b in zip(s.get("at") or [None] * 3, c.get("at") or [None] * 3)]
        if s["kind"] == "region":                                # the contract lets every value be an expression over the spec's dims; a null side is open
            lo, hi = ([(-1e6 if k == "min" else 1e6) if x is None else float(x) for x in _val(s.get(k) or [None] * 3, P)] for k in ("min", "max"))
            w["lo"], w["hi"] = np.minimum(lo, hi), np.maximum(lo, hi)
            at = [(a + b) / 2 if x is None else x for x, a, b in zip(at, w["lo"], w["hi"])]
        if any(a is None for a in at):
            raise ValueError(f"interface {s['id']}: no position ('at') from the request or the candidate")
        w["at"], w["n"] = np.array(_val(at, P), float), normal(w["normal"])
        out[s["id"]] = w
    return out


def _size(w):
    return float(str(w["screw"])[1:]) if w.get("screw") else None


def _points(w):
    """hole centres wanted, or None for a circle (whose start angle is free)"""
    u, v = basis(w["n"])
    n, dx, dy = int(w.get("count") or 1), w.get("dx"), w.get("dy")
    lay = w.get("layout") or ("points" if w.get("points") else "circle" if w.get("bcd_mm") else "single" if n == 1 else "rect" if dx and dy else "line")
    if lay == "circle":
        return None
    if lay == "points":
        uv = w["points"]
    elif lay == "single":
        uv = [(0, 0)]
    elif lay == "rect":
        uv = [(a * dx / 2, b * dy / 2) for a in (-1, 1) for b in (-1, 1)]
    else:
        uv = [((i - (n - 1) / 2) * (dx or 0), (i - (n - 1) / 2) * (dy or 0)) for i in range(n)]
    return [w["at"] + a * u + b * v for a, b in uv]


def _hole_range(w):
    """(low, high, words) for the measured hole diameter"""
    d = _size(w)
    if w.get("hole") == "plain" or d is None:
        return w["d_mm"], w["d_mm"], f"{w['d_mm']:g} mm as stated"
    if d not in SCREWS:
        raise ValueError(f"no hole table entry for M{d:g}")
    fine, med, coarse, pitch, _ = SCREWS[d]
    if w["hole"] == "tapped":
        return d - 1.0825 * pitch, d - 0.9 * pitch, f"M{d:g} x {pitch:g} tapping drill, d - pitch (ISO 68-1 minor diameter d - 1.0825 P at the least)"
    return fine, coarse, f"M{d:g} clearance, ISO 273 fine {fine:g} to coarse {coarse:g}, medium {med:g}"


def _off(v, lo, hi):
    return max(lo - v, v - hi, 0.0)


def _bolts(M, w, iid):
    n, at = w["n"], w["at"]
    lo, hi, words = _hole_range(w)
    plane = float(at @ n)
    mouth = [h for h in M.holes() if abs(h["axis"] @ n) > 1 - 1e-6 and abs(M.mouth(h, n) - plane) < TOL]
    ctr = lambda h: h["at"] + n * (plane - h["at"] @ n)
    if w.get("countersunk") or w.get("counterbored"):                # the through hole is the smallest of a coaxial run
        mouth = [h for h in mouth if not any(g is not h and g["d"] < h["d"] - 1e-3 and np.linalg.norm(ctr(g) - ctr(h)) < 0.02 for g in M.holes() if abs(g["axis"] @ n) > 1 - 1e-6)]
        mouth += [h for h in M.holes() if abs(h["axis"] @ n) > 1 - 1e-6 and not any(h is m for m in mouth) and any(np.linalg.norm(ctr(h) - ctr(m)) < 0.02 for m in mouth)]
    near = sorted(mouth, key=lambda h: _off(h["d"], lo, hi))
    pts, N, found, err = _points(w), int(w.get("count") or 1), [], 0.0
    if pts is None:
        R = w["bcd_mm"] / 2
        ring = sorted(near, key=lambda h: (_off(h["d"], lo, hi) > 0.5, abs(np.linalg.norm(ctr(h) - at) - R)))[:N]
        found = [h for h in ring if abs(np.linalg.norm(ctr(h) - at) - R) < max(2.0, 0.1 * R)]
        err = max((abs(np.linalg.norm(ctr(h) - at) - R) for h in found), default=1e3)
        if len(found) == N > 1:
            u, v = basis(n)
            a = np.sort([math.atan2((ctr(h) - at) @ v, (ctr(h) - at) @ u) for h in found])
            err = max(err, R * float(np.abs(np.diff(np.append(a, a[0] + 2 * math.pi)) - 2 * math.pi / N).max()))
    else:
        left = list(near)
        for p in pts:
            if left:
                h = min(left, key=lambda h: np.linalg.norm(ctr(h) - p) + 0.2 * _off(h["d"], lo, hi))
                e = float(np.linalg.norm(ctr(h) - p))
                err = max(err, e)
                if e < max(2.0, h["d"] / 2):
                    found.append(h)
                    left = [x for x in left if x is not h]
            else:
                err = max(err, 1e3)
    src = "stated"
    d_err = max((_off(h["d"], lo, hi) for h in found), default=max(lo, 1.0))
    rows = [row(f"{iid}: holes found", len(found), N, ">=", "", src, "round holes that open on the contact face, read from the solid", "", f"Are all {N} holes there?"),
            row(f"{iid}: hole diameter error", d_err, TOL, "<=", "mm", src, f"measured {', '.join(sorted({format(round(h['d'], 3), 'g') for h in found})) or 'none'} against {words}", "", "Are the holes the right size?"),
            row(f"{iid}: hole position error", err, TOL, "<=", "mm", src, "largest distance of a measured hole centre from its asked place" + ("" if pts else "; the circle's start angle is free"), "",
                "Are the holes in the right places?")]
    if w.get("countersunk") or w.get("counterbored"):
        key = "csk" if w.get("countersunk") else "cbore"
        k = min((M.sunk(h)[key] for h in found), default=0.0)
        lim = 1.6 * (_size(w) or lo)
        rows.append(row(f"{iid}: {'countersink' if key == 'csk' else 'counterbore'} width", k, lim, ">=", "mm", src, "largest cone or coaxial hole on each hole's axis",
                        "MY CHOICE: a screw head is at least 1.6 d wide", "Does the screw head sink in?"))
    if w["hole"] != "tapped" and pts is not None or w["hole"] == "clearance":
        blind = sum("closed" in h.get("ends", ()) for h in found)
        if w["hole"] == "clearance":
            rows.append(row(f"{iid}: holes go through", len(found) - blind, N, ">=", "", src, "both ends of each hole open", "", "Do the screws pass through?"))
    return rows, found


def _bore(M, w, iid):
    n, at, d = w["n"], w["at"], w["d_mm"]
    fit = w.get("fit") or "plain"
    lo, hi = {"H7": (d, d), "plain": (d, d), "clearance": (d, 1.03 * d + 0.3), "press": (d - 0.005 * d, d)}[fit]
    hs = [h for e, h in M.holes_near(n, at, max(2.0, 0.1 * d)) if _off(h["d"], lo, hi) < max(1.0, 0.1 * d)]
    hs += [c for c in M.cyls if c["kind"] == "hole" and 175 <= c["arc_deg"] <= 350 and abs(c["axis"] @ n) > 1 - 1e-6 and _off(c["d"], lo, hi) < TOL
           and np.linalg.norm(np.cross(c["at"] - at, n)) < max(2.0, 0.1 * d)] if not hs else []
    hs.sort(key=lambda h: _off(h["d"], lo, hi))
    hs = [h for h in hs if abs(h["d"] - hs[0]["d"]) < 2e-3]
    L = sum(h["length"] for h in hs)
    err = _off(hs[0]["d"], lo, hi) if hs else d
    pos = max((float(np.linalg.norm(np.cross(h["at"] - at, n))) for h in hs), default=d)
    rows = [row(f"{iid}: bore diameter error", err, TOL if fit == "clearance" else 0.02, "<=", "mm", "stated", f"measured {hs[0]['d']:.3f} mm for {d:g} {fit}" if hs else "no round hole there",
                "the model is at nominal size; the tolerance zone goes on the drawing" if fit in ("H7", "press") else "", "Is the bore the right size?"),
            row(f"{iid}: bore position error", pos, TOL, "<=", "mm", "stated", "distance of the measured axis from the asked one", "", "Is the bore where it should be?")]
    if w.get("min_length_mm"):
        rows.append(row(f"{iid}: bore length", L, w["min_length_mm"] - 1e-3, ">=", "mm", "stated", "summed length of the wall on that axis", "", "Is the bore long enough?"))
    return rows, hs


def _boss(M, w, iid):
    n, at, d = w["n"], w["at"], w["d_mm"]
    cs = [c for c in M.cyls if c["kind"] == "boss" and c["arc_deg"] > 180 and abs(c["axis"] @ n) > 1 - 1e-6 and np.linalg.norm(np.cross(c["at"] - at, n)) < max(2.0, 0.1 * d) and abs(c["d"] - d) < 0.1 * d + 1]
    cs.sort(key=lambda c: (abs(c["d"] - d), min(abs(s * e - at @ n) for s in (float(c["axis"] @ n),) for e in (c["lo"], c["hi"]))))
    c = cs[:1]
    rows = [row(f"{iid}: boss diameter error", abs(c[0]["d"] - d) if c else d, TOL, "<=", "mm", "stated", f"measured {c[0]['d']:.3f} mm" if c else "no such cylinder", "", "Is the peg the right size?"),
            row(f"{iid}: boss position error", float(np.linalg.norm(np.cross(c[0]["at"] - at, n))) if c else d, TOL, "<=", "mm", "stated", "distance of the measured axis from the asked one", "", "Is the peg where it should be?")]
    if w.get("length_mm"):
        rows.append(row(f"{iid}: boss length", c[0]["length"] if c else 0.0, w["length_mm"] - TOL, ">=", "mm", "stated", "straight length of the cylinder", "a root fillet shortens it", "Is the peg long enough?"))
    return rows, c


def _pad_shape(w):
    from shapely.geometry import Point, box
    u, v = basis(w["n"])
    a, b = float(w["at"] @ u), float(w["at"] @ v)
    if w.get("d_mm"):
        return Point(a, b).buffer(w["d_mm"] / 2, 64)
    if w.get("w_mm") and w.get("h_mm"):
        return box(a - w["w_mm"] / 2, b - w["h_mm"] / 2, a + w["w_mm"] / 2, b + w["h_mm"] / 2)
    return None


def _pad(M, w, iid):
    sh = _pad_shape(w)
    # a round outline is tried 0.5 % smaller: both circles are polygons, and a pad as big as the part's own round face must not miss it by a chord's height
    r = M.pad_at(w["n"], w["at"], sh.buffer(-0.0025 * w["d_mm"]) if sh is not None and w.get("d_mm") else sh)
    src = "stated" if sh is not None else "assumed"
    name = f"{iid}: flat face there"
    if r is None:
        gap = min((abs(p["w"] - w["at"] @ w["n"]) for p in M.planes if p["n"] @ w["n"] > 1 - 1e-6), default=1e3)
        return [row(name, 1 / (1 + gap), 0.999, ">=", "", src, f"no flat face at that height; the nearest is {gap:.3g} mm away", "", "Is the flat face there?")], None
    c = r["covered"] if sh is not None else 1.0 / (1.0 + r["off_mm"])
    return [row(name, c, 0.999, ">=", "", src, f"share of the asked outline that lies on a flat face; the face measures {r['w']:.2f} x {r['h']:.2f} mm", "screw holes inside the outline count as face", "Is the flat face there and big enough?")], r


def _slot(M, w, iid):
    r = M.slot_at(w["n"], w["at"], w.get("along") or "u")
    e = abs(r["w"] - w["w_mm"]) if r else w["w_mm"]
    rows = [row(f"{iid}: slot width error", e, TOL, "<=", "mm", "stated", f"measured {r['w']:.3f} mm" if r else "no opening there", "", "Is the slot the right width?")]
    if w.get("l_mm"):
        rows.append(row(f"{iid}: slot length error", abs(r["l"] - w["l_mm"]) if r else w["l_mm"], TOL, "<=", "mm", "stated", f"measured {r['l']:.3f} mm overall" if r else "no opening there", "", "Is the slot the right length?"))
    rows.append(row(f"{iid}: slot goes through", 1 if r and r["through"] else 0, 1, ">=", "", "stated", "a ray down its middle leaves the part", "", "Does the slot go right through?"))
    rows.append(row(f"{iid}: slot position error", r["off_mm"] if r else w["w_mm"], TOL, "<=", "mm", "stated", "centre of the opening against the asked centre", "", "Is the slot where it should be?"))
    return rows, r


def _cavity(M, w, iid):
    r = M.cavity_at(w["n"], w["at"])
    if w.get("d_mm"):                                    # a round one is a hole with a floor or a shoulder, so that a bearing seat with a smaller hole on through is found too
        p = float(w["at"] @ w["n"])
        hs = []
        for e, h in M.holes_near(w["n"], w["at"], 2.0):
            s = float(h["axis"] @ w["n"])
            if abs(max(s * h["lo"], s * h["hi"]) - p) < TOL and set(h["ends"]) & {"closed", "step"}:
                hs.append((abs(h["d"] - w["d_mm"]), e, h))
        if hs:
            _, e, h = min(hs, key=lambda x: x[:2])
            r = {"u": h["d"], "v": h["d"], "d": h["d"], "depth": h["length"], "closed": True, "off_mm": e}
    rows, dims = [], [("d", w.get("d_mm"), "diameter")] if w.get("d_mm") else [("u", w.get("w_mm"), "width"), ("v", w.get("l_mm"), "length")]
    if r and not w.get("d_mm") and w.get("w_mm") and w.get("l_mm") and abs(r["u"] - w["w_mm"]) + abs(r["v"] - w["l_mm"]) > abs(r["v"] - w["w_mm"]) + abs(r["u"] - w["l_mm"]):
        r = {**r, "u": r["v"], "v": r["u"]}              # w and l are not tied to an axis by the contract: take the better match
    for k, want, nm in dims:
        if want:
            got = (r or {}).get(k)
            rows.append(row(f"{iid}: cavity {nm} error", abs(got - want) if got else want, TOL, "<=", "mm", "stated", f"measured {got:.3f} mm at half depth" if got else "no such pocket there", "", f"Is the pocket the right {nm}?"))
    if w.get("depth_mm"):
        rows.append(row(f"{iid}: cavity depth error", abs(r["depth"] - w["depth_mm"]) if r else w["depth_mm"], TOL, "<=", "mm", "stated", f"measured {r['depth']:.3f} mm {'right through' if r.get('through') else 'to the floor'}" if r else "no floor below that point", "",
                        "Is the pocket the right depth?"))
    rows.append(row(f"{iid}: cavity position error", r["off_mm"] if r else 1e3, TOL, "<=", "mm", "stated", "centre of the opening against the asked centre", "", "Is the pocket where it should be?"))
    return rows, r


def _window(M, w, iid):
    """a rectangular through opening, w_mm along u and h_mm along v (schema.py)"""
    r = M.slot_at(w["n"], w["at"], "v")                      # "v": its w runs along u, its l along v
    rows = [row(f"{iid}: window {nm} error", abs(r[k] - w[key]) if r else w[key], TOL, "<=", "mm", "stated", f"measured {r[k]:.3f} mm" if r else "no opening there", "", f"Is the window the right {nm}?")
            for k, key, nm in (("w", "w_mm", "width"), ("l", "h_mm", "height")) if w.get(key)]
    rows.append(row(f"{iid}: window goes through", 1 if r and r["through"] else 0, 1, ">=", "", "stated", "a ray through its middle leaves the part", "", "Is the window open right through?"))
    rows.append(row(f"{iid}: window position error", r["off_mm"] if r else w["w_mm"], TOL, "<=", "mm", "stated", "centre of the opening against the asked centre", "", "Is the window where it should be?"))
    return rows, r


def _region_face(w):
    """True when the region's box is flat along its normal: then only faces that look that way are meant"""
    k = int(np.argmax(np.abs(w["n"])))
    return w["hi"][k] - w["lo"][k] <= 2 * TOL


def _inside(w, grow=0.0):
    return lambda x: ((x >= w["lo"] - TOL - grow) & (x <= w["hi"] + TOL + grow)).all(1)


def _region(M, w, iid):
    """the surface inside a box: its area, cut out of the part's own faces"""
    from build123d import Align, Box, Pos
    lo, hi = np.maximum(w["lo"] - TOL, M.bbox[0] - 1), np.minimum(w["hi"] + TOL, M.bbox[1] + 1)
    area, polys, flat = 0.0, [], True
    if (hi > lo).all():
        cutter = Pos(*lo) * Box(*(hi - lo), align=(Align.MIN,) * 3)
        for f in M.faces:
            b = f.bounding_box()
            if (np.array([*b.min]) > hi).any() or (np.array([*b.max]) < lo).any():
                continue
            n = f.normal_at(f.center()) if f.geom_type.name == "PLANE" else None
            n = None if n is None else np.array([*n])
            if _region_face(w) and (n is None or n @ w["n"] < 0.7):
                continue
            g = f & cutter
            a = sum(x.area for x in g.faces()) if g is not None else 0.0
            if a > 1e-3:
                area += a
                flat &= n is not None and n @ w["n"] > 1 - 1e-6
    return [row(f"{iid}: surface in the region", area, 1.0, ">=", "mm2", "stated", "area of the part's surface inside the region's box; 1 mm2 at least, MY CHOICE", "", "Is there material where it is held or loaded?")], {"area": area, "flat": bool(flat and area > 0)}


_KIND = {"region": _region, "bolt_pattern": _bolts, "bore": _bore, "boss": _boss, "pad": _pad, "slot": _slot, "window": _window, "cavity": _cavity}


# ---------------------------------------------------------------- sizes, stated dims, features, keep-outs
def _sizes(M, spec):
    rows = []
    for k, c in (spec.get("size_mm") or {}).items():
        got = float(M.size["xyz".index(k)])
        for op, v in (c or {}).items():
            if v is None:
                continue
            if op == "eq":
                rows.append(row(f"size {k} error", abs(got - v), TOL, "<=", "mm", "stated", f"bounding box {got:.3f} mm for {v:g}", "", f"Is it {v:g} mm in {k}?"))
            else:
                rows.append(row(f"size {k} {op}", got, v + (TOL if op == "max" else -TOL), "<=" if op == "max" else ">=", "mm", "stated", "bounding box", "", f"Is it {'at most' if op == 'max' else 'at least'} {v:g} mm in {k}?"))
    return rows


def _lengths(M, W):
    """every plain length of the part: box, flat-to-flat distances, round diameters and lengths, hole-to-hole and interface-to-interface distances"""
    L = [*M.size]
    for i, p in enumerate(M.planes):
        for q in M.planes[i + 1:]:
            c = p["n"] @ q["n"]
            if abs(c) > 1 - 1e-6:
                L.append(abs(p["w"] - c * q["w"]))
    full = [c for c in M.cyls if c["arc_deg"] > 350]
    L += [x for c in full for x in (c["d"], c["length"])]
    for i, a in enumerate(full):
        for b in full[i + 1:]:
            if abs(a["axis"] @ b["axis"]) > 1 - 1e-6:
                L.append(float(np.linalg.norm(a["at"] - b["at"])))
        for p in M.planes:
            if abs(p["n"] @ a["axis"]) < 1e-6:
                L.append(abs(float(p["w"] - p["n"] @ a["at"])))
    ws = list(W.values())
    L += [abs(float(x)) for i, a in enumerate(ws) for b in ws[i + 1:] for x in (*(a["at"] - b["at"]), np.linalg.norm(a["at"] - b["at"]))]
    return np.array([x for x in L if x > 1e-6])


def _stated(M, spec, W):
    rows, used = [], {}
    for s in spec.get("stated_dims") or []:
        what, v, op = str(s["what"]), float(s["value"]), s.get("op", "eq")
        low = what.lower()
        if "thick" in low or "wall" in low:
            w = M.walls() + M.round_walls()
            pool, how = np.array([x["t"] for x in w]), "thickness between opposed flat faces or coaxial round ones"
            main = max(w, key=lambda x: x["area"])["t"] if w else None
        elif low.endswith("_r") or "radius" in low or "fillet" in low or "round" in low:
            pool, how, main = np.array([r for r, _ in M.radii()]), "radii of partial round faces", None
        elif "diam" in low or low in ("od", "id", "outer_d", "outside_d", "inner_d"):
            pool, how = np.array([c["d"] for c in M.cyls if c["arc_deg"] > 150]), "diameters of round faces of 150 degrees and over (an arm or a split takes the rest of an eye)"
            main = max((c["d"] for c in M.cyls if c["kind"] == "boss" and c["arc_deg"] > 150), default=None)
        elif "count" in low or low.startswith("n_") or low.startswith("number"):
            pool, how, main = np.array([]), "a count cannot be read from a length", None
        else:
            pool, how, main = _lengths(M, W), "the nearest of all lengths in the part, matched by size only, not by name", None
        name = f"{what} {v:g}" + (f" ({used[(what, v)] + 1})" if (what, v) in used else "")
        used[(what, v)] = used.get((what, v), 0) + 1
        if not len(pool):
            rows.append(row(name, 1e3, TOL, "<=", "mm", "stated", "nothing of that kind in the part" if "count" not in how else how, "", f"Is the {what.replace('_', ' ')} {v:g} mm?"))
        elif op == "eq":
            got = float(pool[np.abs(pool - v).argmin()])
            rows.append(row(name, abs(got - v), TOL, "<=", "mm", "stated", f"measured {got:.3f} mm; {how}", "", f"Is the {what.replace('_', ' ')} {v:g} mm?"))
        else:
            got = main if main is not None else float(pool[np.abs(pool - v).argmin()])
            rows.append(row(f"{what} {op} {v:g}", got, v + (TOL if op == "max" else -TOL), "<=" if op == "max" else ">=", "mm", "stated", how + (", the one with the largest area" if main is not None else ""), "",
                            f"Is the {what.replace('_', ' ')} {'at most' if op == 'max' else 'at least'} {v:g} mm?"))
    return rows


def _features(M, spec, cand, used_holes):
    rows = []
    for i, f in enumerate(spec.get("features") or []):
        k, v, nm = f["kind"], f.get("value_mm"), f"feature {i + 1}: {f['kind']}"
        if k in ("fillet", "corner_radius"):
            rr = [r for r, _ in M.radii()]
            got = min((abs(r - v) for r in rr), default=1e3) if v else (0.0 if rr else 1e3)
            rows.append(row(nm, got, TOL, "<=", "mm", "stated", f"nearest radius in the part against {v:g} mm" if v else "any rounded edge", "", "Are the rounded edges there?"))
        elif k == "chamfer":
            sl = [p for p in M.planes if 0.1 < np.abs(p["n"]).max() < 0.99] + [c for c in M.cones]
            rows.append(row(nm, len(sl), 1, ">=", "", "stated", "slanting flat or conical faces", "its size is not measured", "Is the bevel there?"))
        elif k == "rib":
            t = [w["t"] for w in M.walls()]
            if v:
                rows.append(row(nm, min((abs(x - v) for x in t), default=1e3), TOL, "<=", "mm", "stated", "nearest wall thickness in the part", "", "Is the rib there and as thick as asked?"))
            else:
                ids = [g.get("id", "") for g in cand.get("design", {}).get("features", []) if any(s in str(g.get("id", "")).lower() for s in ("rib", "gusset", "web"))]
                rows.append(row(nm, len(ids), 1, ">=", "", "stated", "BY NAME ONLY: the feature tree has a feature called rib, gusset or web; not measured on the solid", "", "Is there a rib?"))
        else:
            n = sum(len(p["poly"].interiors) for p in M.planes) / 2
            rows.append(row(nm, n - used_holes, 0.5, ">=", "", "stated", "openings in flat faces beyond the interfaces' own holes", "its size is not measured", "Is the opening there?"))
    return rows


def _keepouts(M, spec):
    from build123d import Align, Box, Pos
    rows = []
    for i, k in enumerate(spec.get("keepouts") or []):
        lo, hi = np.maximum(k["min"], M.bbox[0] - 1), np.minimum(k["max"], M.bbox[1] + 1)
        vol = 0.0
        if (hi > lo).all():
            r = M.solid & (Pos(*lo) * Box(*(hi - lo), align=(Align.MIN,) * 3))
            vol = float(sum(s.volume for s in r.solids())) if r is not None else 0.0
        rows.append(row(f"keep-out {i + 1}: intrusion", max(vol, 0.0) ** (1 / 3), 0.05, "<=", "mm", "stated", "cube root of the volume inside the keep-out box " + str(k.get("why", "")), "", "Does it stay out of the reserved space?"))
    return rows


# ---------------------------------------------------------------- process rules
def _rule(key, value, limit, op, unit, method, plain, given=""):
    """given: why the value follows from the request's own numbers alone, so that no design could do better; see _soften"""
    return dict(key=key, value=value, limit=limit, op=op, unit=unit, method=method, plain=plain, given=given)


def _xyz(p):
    return "(" + ", ".join(f"{float(x):.1f}" for x in p) + ")"


class _Given:
    """the numbers the person gave: nothing the reader assumed, nothing the design chose. They stand in size_mm, stated_dims and the interfaces, or, for a described solid, in `dims`: a dim
    counts when it has a quote and is not in `assumed` (a dim that needed a `why` is)"""

    def __init__(self, spec, size=None):
        self.spec, self.guess = spec, {str(a.get("key", "")) for a in spec.get("assumed") or []}
        D = spec.get("dims") or {}
        self.named = {k: d for k, d in D.items() if isinstance(d, dict) and isinstance(d.get("value"), (int, float)) and d.get("quote") and not d.get("why") and f"dims.{k}" not in self.guess}
        self.all, self.exprs = set(D), spec.get("exprs") or {}
        self.dims = [(str(d["what"]).lower(), float(d["value"])) for d in spec.get("stated_dims") or [] if d.get("op", "eq") == "eq"]
        self.dims += [(f"{k} {d['quote']}".lower(), float(d["value"])) for k, d in self.named.items()]
        self.size = {k: float(c["eq"]) for k, c in (spec.get("size_mm") or {}).items() if c and c.get("eq") is not None and not any(g.startswith(f"size_mm.{k}") for g in self.guess) and self._own(f"size_mm.{k}.eq")}
        self.itf = {i["id"]: i for i in spec.get("interfaces") or []}
        # a described solid has no size_mm: an overall size that is one of the person's numbers, and not one that an interface uses (a hole spacing), is theirs
        used = {w for k, e in self.exprs.items() if k.startswith("interfaces.") and not re.search(r"\.(at|min|max)\.", k) for w in re.findall(r"[A-Za-z_]\w*", str(e))}          # where a face sits ("half its height") is no spacing
        free = [float(d["value"]) for k, d in self.named.items() if k not in used]
        for k, v in zip("xyz", size if size is not None else ()):
            if k not in self.size and any(abs(v - w) < TOL for w in free):
                self.size[k] = float(v)

    def _own(self, path):
        """False when the value at this place of the spec was worked out from a dim the person did not give"""
        return not any(w in self.all and w not in self.named for w in re.findall(r"[A-Za-z_]\w*", str(self.exprs.get(path, ""))))

    def of(self, iid, *keys):
        """True when every one of these values of an interface is the person's own number"""
        i = self.itf.get(iid) or {}
        return all(isinstance(i.get(k), (int, float, list)) and f"interfaces.{iid}.{k}" not in self.guess and self._own(f"interfaces.{iid}.{k}") and not any(q.startswith(f"interfaces.{iid}.{k}[") and not self._own(q) for q in self.exprs) for k in keys)

    def spaced(self, iid):
        """True when the distances between the holes of a pattern are all given"""
        i = self.itf.get(iid) or {}
        lay, n = i.get("layout"), int(i.get("count") or 1)
        if self.of(iid, "points"):
            return True
        if i.get("bcd_mm") is not None or lay == "circle":
            return self.of(iid, "bcd_mm")
        return n == 1 or (self.of(iid, "dx", "dy") if lay == "rect" else self.of(iid, "dx") or self.of(iid, "dy"))

    def _dim(self, v, words):
        return any(abs(x - v) < TOL and re.search(words, w) for w, x in self.dims)

    def bore(self, d):
        return self._dim(d, r"diam|dia\b|hole|bore|drill|ø|\bid\b|^d\b") or any(self.of(i, "d_mm") and abs(x["d_mm"] - d) < TOL for i, x in self.itf.items())

    def value(self, v, tol=TOL):
        """True when v is one of the person's numbers or follows from them alone"""
        return any(abs(x - v) < tol for _, x in self.dims) or any(abs(x - v) < tol for x in self._worked())

    def _worked(self):
        if not hasattr(self, "_w"):
            from . import schema as S
            D, self._w = self.spec.get("dims") or {}, []
            try:
                vals = S.env(self.spec)
                self._w = [float(vals[k]) for k, d in D.items() if isinstance(d, dict) and d.get("expr") and not any("value" in D[n] and n not in self.named or "free" in D[n] for n in S._needs(D, k) if n != k)]
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        return self._w

    def along(self, L, axis):
        k = int(np.argmax(np.abs(axis)))
        return abs(axis[k]) > 1 - 1e-6 and abs(self.size.get("xyz"[k], -1) - L) < TOL or self._dim(L, r"thick|length|long|depth|deep|height|tall|high")

    def spans(self, L):
        """True when a length is a sum of two or three of the person's own numbers, one of them perhaps twice: "100 between the shoulders, both ends 6 long" is 112 """
        v = sorted({round(x, 6) for w, x in self.dims if x > 0})
        return any(abs(a + k * b - L) < TOL for a in v for b in v if a != b for k in (1, 2)) or any(abs(a + b + c - L) < TOL for a, b, c in itertools.combinations(v, 3))

    def wall(self, t):
        d = [v for _, v in self.dims]
        return any(abs(v - t) < TOL for v in self.size.values()) or any(abs(v - t) < TOL for v in d) or any(abs(abs(a - b) / 2 - t) < 0.02 for a, b in itertools.combinations(d, 2))          # a flange "1 mm thik"; a sleeve of 41 bored 40.1

    def radius(self, r):
        return self._dim(r, r"rad|bend|round|fillet|^\w*_r\b|^r\b|\br\s?\d") or any(f.get("kind") in ("fillet", "corner_radius") and f.get("value_mm") and abs(f["value_mm"] - r) < TOL for f in self.spec.get("features") or [])


_PHYSICS = ("bearing", "tear-out", "pull-through", "screw strength", "screw withdrawal", "fixed face", "thread length")


def _soften(rows, warn):
    """A rule of thumb cannot fail what the person asked for. A failed rule row whose value follows from the request's own numbers alone ("given") becomes a warning: it passes with margin 1,
    keeps its value and limit, and says so. Only when every row of physics in the same judgement passes, and physics rows themselves (strength, movement, bearing, tear-out) are never touched"""
    sound = all(r["ok"] for r in rows if r["name"].startswith(("strength (", "deflection (", "buckling (")) or any(r["name"].endswith(k) for k in _PHYSICS))
    for r in rows:
        why = r.pop("given", "")
        if why and not r["ok"] and r["source"] == "rule" and sound:
            r["ok"], r["margin"], r["warning"] = True, 1.0, f"{r['name']}: {r['value']:g} {r['unit']} against the rule's {r['limit']:g}; {why}" + ("" if "drilled after" in why else ", so no design could meet the rule")
            r["method"] = ("WARNING: " if "drilled after" in why else "WARNING, passed because the request's own sizes decide it: ") + r["method"]
            warn.append(r["warning"])


BEND_T = {"6061_T6": (3.0, "MY CHOICE: 3 t for 6061-T6, between the 2 to 4 t of Aircraft Spruce's cold-bend chart (extract)"), "7075_T6": (6.0, "MY CHOICE: 7075-T6 is normally not bent cold"),
          "304_annealed": (1.0, "fictiv.com sheet metal table, stainless 304 1.0 to 2.0 t (extract)"), "304L_annealed": (1.0, "as 304, fictiv.com (extract)"), "5052_H32": (1.0, "sendcutsend.com 5052 page, as low as 1 t (extract)")}

# plate and flat bar of A36 over 6 mm, where the sheet tables above stop: 1.5 t up to 3/4 in, whichever way the bend lies. AISI RP98-1, Fabrication Guidelines for Cold Bending, Table 7, "Suggested Minimum Inside Bend Radii for Cold
# Forming" (buildusingsteel.org, republished May 2022; read 2 Jan 2027)
BAR_BEND = (1.5, "AISI RP98-1 Table 7, A36 plate up to 3/4 in: 1.5 t")


def _wall_limit(mat, process, spec):
    lim = (spec.get("limits") or {}).get("min_wall_mm")
    plast = mat["family"] != "metal"
    rule, why = {"cnc": (1.5 if plast else 0.8, f"recommended 0.8 mm metal, 1.5 mm plastic, {HUBS}; wood taken as plastic (MY CHOICE)"), "fdm": (0.8, "hubs.com FDM guide (extract): walls of 0.8 mm and over"),
                 "laser": (1.0, "cad/buildable_rules.json web_floor_mm"), "sheet": (0.5, "MY CHOICE: thinnest common gauge")}[process]
    return (max(lim, rule) if lim else rule), ("stated" if lim and lim >= rule else "rule"), why


_STOCK = r"\b(?:tub(?:e|ing)|pipe|box section|hollow section|channel|angle iron|extrusions?|extruded|profile|rhs|shs|chs)\b"


def _t_slot(M, c):
    """does this inside corner run along the wide lower part of a T-slot that is open at both ends? A T-slot cutter goes in from the end and cuts both its corners square"""
    e = np.asarray(c["dir"], float)
    if c["depth"] < 0.98 * M.extent(e):
        return False
    at, gaps = np.asarray(c["at"], float), [g for g in M.gaps() if abs(g["n"] @ e) < 1e-6]
    for g, h in itertools.permutations(gaps, 2):          # g: floor to lips, h: the mouth between the lips
        if abs(g["n"] @ h["n"]) > 1e-6 or abs(abs((at - g["at"]) @ g["n"]) - g["w"] / 2) > 0.1:
            continue
        wide = next(g[k][1] for k in "ab" if abs(g[k][0] @ h["n"]) > 0.9)
        if g["w"] >= 1.5 and h["w"] < 2 * abs((at - h["at"]) @ h["n"]) - 0.05 and h["w"] > 0.3 * 2 * abs((at - h["at"]) @ h["n"]) and wide > 0 and abs((h["at"] - g["at"]) @ g["n"]) > g["w"] / 2:
            return True
    return False


BROACH = "polygonsolutions.com Rotary Broaching Basics (extract): deepest 2 times the size across the flats"


SOCKET = re.compile(r"\bhex\w*|\ballen\b|\bsockets?\b|\bbroach\w*|\bsquare (?:\w+ )?(?:hole|drive|bore|recess|opening|key)|\bdrive square|\ba/?f\b|\bacross (?:the )?flats\b", re.I)


def _sockets(M, corners):
    """[(centre, axis, across flats, depth)] of hex and square sockets with sharp corners: 6 or 4 sharp upright edges of one length, evenly spaced on a circle. They are broached, not milled. Up to 25.4 mm across (MY CHOICE), twice that deep"""
    out, left = [], [c for c in corners if c["r"] < 0.05]
    while left:
        a = left[0]
        e = np.asarray(a["dir"], float)
        same = [c for c in left if abs(np.asarray(c["dir"], float) @ e) > 1 - 1e-6 and abs(c["depth"] - a["depth"]) < 0.02]
        p = np.array([np.asarray(c["at"], float) - (np.asarray(c["at"], float) @ e) * e for c in same])
        for n in (6, 4):
            for pick in ([list(range(n))] if len(same) == n else itertools.combinations(range(len(same)), n) if n < len(same) <= 12 else []):
                q = p[list(pick)]
                mid = q.mean(0)
                R = np.linalg.norm(q - mid, axis=1)
                step = sorted(np.linalg.norm(q - q[0], axis=1))[1]
                if 0 in pick and R.min() > 0.5 and np.ptp(R) < 0.02 and abs(step - 2 * R[0] * math.sin(math.pi / n)) < 0.02 and all(abs(sorted(np.linalg.norm(q - x, axis=1))[1] - step) < 0.02 for x in q):
                    af = 2 * R[0] * math.cos(math.pi / n)
                    if af <= 25.4 + 1e-6 and a["depth"] <= 2 * af + 1e-6:
                        out.append((mid, e, af, a["depth"], n, R[0]))
                    break
            else:
                continue
            break
        left = [c for c in left if not any(c is x for x in same)]
    return out


def _process(M, mat, process, spec, cand):
    """the rules of one process as a fixed set of keys, so that the rows keep their names whatever the shape"""
    t, where, nray = M._mw
    holes = M.holes()
    small = min(holes, key=lambda h: h["d"], default=None)
    dmin = small["d"] if small else math.inf
    G, out = _Given(spec, M.size), []
    asked = f"the {dmin:g} mm hole was asked for" if small and G.bore(dmin) else ""
    if process == "cnc":
        out.append(_rule("hole size", dmin, 1.0, ">=", "mm", f"smallest round hole; feasible from 1 mm, {HUBS}", "Can the holes be drilled?", asked))
        deep = max(holes, key=lambda h: M.drill_depth(h) / h["d"], default=None)
        both = deep is not None and M.drill_depth(deep) < deep["length"]
        out.append(_rule("hole depth", M.drill_depth(deep) / deep["d"] if deep else 0.0, 10.0, "<=", "x d", f"deepest drilling over its diameter; typical limit 10 d, {HUBS}" + ("; open at both ends, so drilled half way from each" if both else ""),
                         "Can a normal drill reach?", f"the hole's {deep['d']:g} mm and its {deep['length']:g} mm length were asked for" if deep and G.bore(deep["d"]) and (G.along(deep["length"], deep["axis"]) or G.value(deep["length"], deep["d"] / 2) or both and G.spans(deep["length"])) else ""))
        ic = M.inside_corners()
        roots, teeth = M.tooth_roots(ic)
        ways = M.keyways([c for i, c in enumerate(ic) if i not in roots])
        ic = [c for i, c in enumerate(ic) if i not in roots and not any(c is k["corner"] for k in ways)]
        bar = [c for c in ic if re.search(_STOCK, str(spec.get("text") or "") + " " + " ".join(str(f.get("quote") or "") for f in (spec.get("solid") or [])), re.I) and c["depth"] > 0.98 * M.extent(np.asarray(c["dir"], float))]
        ic = [c for c in ic if not any(c is b for b in bar)]          # the corners inside a tube came with the tube
        under = [c for c in ic if _t_slot(M, c)]
        ic = [c for c in ic if not any(c is b for b in under)]
        need = lambda c: max(c["depth"] / 12.0, 0.5)
        if mat["family"] != "wood":                               # a wooden gusset is sawn and glued in, not cut out of a block
            ic += M.pocket_corners()
        socks = _sockets(M, ic) if mat["family"] in ("metal", "plastic") and SOCKET.search(str(spec.get("text") or "")) else []          # only where the request asks for one: any other sharp window gets round corners
        ic = [c for c in ic if c["r"] >= 0.05 or not any(np.linalg.norm(np.cross(np.asarray(c["at"], float) - m, e)) < R + 0.15 for m, e, _, _, _, R in socks)]
        tight = min(ic, key=lambda c: c["r"] / need(c), default=None)
        where = f"; the tightest is at {_xyz(tight['at'])}: radius {tight['r']:.2f} mm, {tight['depth']:.1f} mm deep, needs {need(tight):.2f} mm" if tight else ""
        hob = f"; the {len(roots)} corners at the roots of {teeth} gear teeth are left out, they are hobbed or wire cut" if roots else ""
        if bar:
            hob += f"; {len(bar)} corners that run the whole length of the part are left out, they come with the tube or profile it is cut from"
        if under:
            hob += f"; {len(under)} corners of a T-slot open at both ends are left out, a T-slot cutter leaves them sharp"
        if ways:
            hob += f"; {len(ways)} corners of a {min(k['w'] for k in ways):.3g} mm groove along the whole {ways[0]['d']:.3g} mm bore are left out, a keyway is broached or wire cut"
        if socks:
            hob += f"; the corners of {len(socks)} hex or square sockets are left out, they are broached; {BROACH}"
        M.process_notes = [x for x in (*(f"the {af:.3g} mm {'hex' if n == 6 else 'square'} socket, {d:.3g} mm deep, is broached: drill a little deeper than the socket first" for _, _, af, d, n, _ in socks), "cut from stock tube or profile, whose inside corners are as it is sold" if bar else "", f"the {teeth} gear teeth are hobbed or wire cut" if roots else "", f"the {min(k['w'] for k in ways):.3g} mm keyway in the {ways[0]['d']:.3g} mm bore is broached or wire cut" if ways else "") if x]
        out.append(_rule("inside corners", tight["r"] / need(tight) if tight else 10.0, 1.0, ">=", "x need", f"{len(ic)} corners only an upright cutter can reach, each from the kindest side it can come from{where}{hob}; radius needed = depth / 12 (cutter 1/6 of the depth across, where {HUBS} begins to call a cavity deep), and 0.5 mm at least (MY CHOICE)",
                         "Can a round cutter make the inside corners?"))
    elif process == "fdm":
        out.append(_rule("hole size", dmin, 2.0, ">=", "mm", "smallest round hole; ultimaker.com and Univ. Zurich FDM guides, 2 mm (extract)", "Will the holes print open?", asked))
        pins = min((c["d"] for c in M.cyls if c["kind"] == "boss" and c["arc_deg"] > 350), default=math.inf)
        out.append(_rule("pin size", pins, 3.0, ">=", "mm", "thinnest round peg; Univ. Zurich FDM guide, 3 mm (extract)", "Will the pegs print?"))
    elif process == "laser":
        n, T, flat = _flatness(M)
        out.append(_rule("one flat profile", flat, 0.999, ">=", "", "share of the surface that is either the two sheet faces or a wall square to them (countersinks allowed as a second step)", "Can it be cut from one flat sheet?"))
        out.append(_rule("hole size", dmin / T if T else 0.0, 0.5, ">=", "x t", SCS, "Are the holes big enough for the laser?", asked if asked and G.wall(T) else ""))
        out.append(_rule("narrowest web", t / T if T else 0.0, 0.5, ">=", "x t", SCS, "Are the strips between cuts wide enough?"))
        if T:
            out.append(_rule("sheet thickness", T, 25.0 if mat["family"] == "metal" else 20.0, "<=", "mm", "MY CHOICE: thicker stock is not normally laser or router cut to size", "Is the sheet thin enough to cut?"))
    else:
        w = M.walls()
        T = max(w, key=lambda x: x["area"])["t"] if w else 0.0
        inner = [c for c in M.cyls if c["kind"] == "hole" and c["arc_deg"] < 350]
        bends = [c for c in inner if any(g["kind"] == "boss" and g["arc_deg"] < 350 and abs(g["d"] / 2 - c["d"] / 2 - T) < 0.02 and abs(g["axis"] @ c["axis"]) > 1 - 1e-6 and np.linalg.norm(g["at"] - c["at"]) < 0.02 for g in M.cyls)]
        sharp = [e for e in M.concave_edges() if e["straight"] and e["length"] > 2 * T]
        K, why = BEND_T.get(mat["key"], (1.0, "fictiv.com sheet metal table, cold rolled steel and 5052 0.5 to 1.0 t (extract); the cautious end, and MY CHOICE for metals it does not list"))
        if mat["key"] == "A36" and T > 6.0 + 1e-6:
            K, why = BAR_BEND
        even = sum(x["area"] for x in w if abs(x["t"] - T) < 0.02) * 2
        from shapely.geometry import Polygon
        # a sheet edge is a strip T wide, straight or L-shaped: L T / (L + T) < T. Holes are ignored, or a perforated face would look like a strip
        edge = sum(p["area"] for p in M.planes if 2 * Polygon(p["poly"].exterior).area / p["poly"].exterior.length < T)
        big = sum(p["area"] for p in M.planes) - edge
        out.append(_rule("one thickness", min(1.0, even / big) if big > 0 else 0.0, 0.98, ">=", "", f"share of the flat faces (sheet edges left out) that have the sheet's thickness, {T:.2f} mm, behind them", "Is it one thickness of sheet throughout?"))
        r = 0.0 if sharp else min((c["d"] / 2 for c in bends), default=math.inf)
        out.append(_rule("bend radius", r / T if T else 0.0, K, ">=", "x t", f"smallest inside bend radius over thickness; {why}", "Will it bend without cracking?", f"the {r:g} mm bend and the {T:g} mm sheet were asked for" if not sharp and G.radius(r) and G.wall(T) else ""))
        gap = near = math.inf
        for h in holes:
            for b in bends:
                c = np.cross(h["axis"], b["axis"])
                if np.linalg.norm(c) > 0.99:              # nearest distance between the hole's axis and the bend's axis, less the hole's radius
                    off = abs(float((h["at"] - b["at"]) @ c)) - h["d"] / 2
                    gap, near = min(gap, off / (2.5 * T + b["d"] / 2)), min(near, off)
        out.append(_rule("hole to bend", gap, 1.0, ">=", "x need", "hole edge to bend centre line over 2.5 t + r, fictiv.com sheet metal table (extract)", "Are the holes clear of the bends?",
                         "the holes stay out of the bend itself and have to be drilled after it is made" if near >= 0 else ""))
    return out


def _flatness(M):
    """(normal, thickness, share of the surface that fits a flat cut part) for the best of the directions of the large faces"""
    best = (None, 0.0, 0.0)
    for p in sorted(M.planes, key=lambda p: -p["area"])[:3]:
        n = p["n"]
        lev = sorted({round(float(q["w"] * (q["n"] @ n)), 3) for q in M.planes if abs(q["n"] @ n) > 1 - 1e-6})
        lo, hi = lev[0], lev[-1]
        good = sum(q["area"] for q in M.planes if abs(q["n"] @ n) < 1e-6 or (abs(q["n"] @ n) > 1 - 1e-6 and min(abs(q["w"] * (q["n"] @ n) - lo), abs(q["w"] * (q["n"] @ n) - hi)) < 2e-3))
        good += sum(float(f.area) for c in M.cyls if abs(c["axis"] @ n) > 1 - 1e-6 for f in c["faces"])
        for f in M.faces:                                    # cones are countersinks; any other curved wall (a gear's flank, a spline) has to stand square to the sheet all over
            k = f.geom_type.name
            if k == "CONE" or k not in ("PLANE", "CYLINDER") and max(abs(np.array([*f.normal_at(f.position_at(a, b))]) @ n) for a in (0.1, 0.5, 0.9) for b in (0.1, 0.5, 0.9)) < 2e-3:
                good += float(f.area)
        if good / M.area > best[2] + 1e-9:
            best = (n, hi - lo, good / M.area)
    return best


def _process_open(spec):
    """True when nobody said how the part is made: none named, or the one in the spec is somebody's assumption"""
    return not spec.get("process") or any(a.get("key") == "process" for a in spec.get("assumed") or [])


SHARP = re.compile(r"\b(?:ground|sharpen\w*|honed) (?:\w+ )?sharp\b|(?<!no )(?<!any )(?<!the )\bsharp(?:ened)? (?:\w+ )?(?:edge|point|blade|tip)\b|\b(?:knife|cutting|feather|scraper|blade) edge\b|\b(?:to|comes to|down to) (?:a |an |nothing|zero)\s?(?:sharp |knife )?(?:edge|point|nothing|zero)?\b(?<! a )|\b(?:edge|end) ground (?:\w+ )?sharp\b", re.I)


def _wedge(M):
    """two flat faces that meet in an edge sharper than 45 degrees with metal between them"""
    return any(-1 + 1e-6 < p["n"] @ q["n"] < -math.cos(math.radians(45)) and p["poly"].area > 1 and q["poly"].area > 1 for p, q in itertools.combinations(M.planes, 2))


def _make_rows(M, mat, spec, cand):
    """rows for the stated process, or for the one of the material's usual processes that this shape suits best"""
    stated, open_ = spec.get("process"), _process_open(spec)
    options = [stated] if stated and not open_ else [p for p in matdb.PROCESSES[mat["family"]] if p != "sheet" or "sheet" in (stated, cand.get("process"))]
    options.sort(key=lambda p: p != stated)                  # the assumed one first: another is taken only when it suits the shape better
    best = None
    for p in options:
        lim, src, why = _wall_limit(mat, p, spec)
        if p == "laser" and mat["family"] == "metal" and src == "rule" and M._mw[0] < lim:
            _, T, flat = _flatness(M)                        # the thinnest wall is the sheet itself: what counts is which sheet is sold and cut, not how wide a web has to be
            if flat > 0.999 and abs(T - M._mw[0]) < 0.02 and T < lim:
                lim, why = SHEET_MIN
        rows = [row("minimum wall", M._mw[0], lim, ">=", "mm", src, f"thinnest of the opposed flat faces and {M._mw[2]} rays; {why}", "", "Is every wall thick enough to make?")]
        rows[0]["given"] = f"the {M._mw[0]:.3g} mm wall was asked for" if _Given(spec, M.size).wall(M._mw[0]) else ""
        if not rows[0]["ok"] and not rows[0]["given"] and SHARP.search(str(spec.get("text") or "")) and _wedge(M):          # "ground sharp": a wedge is as thin as one likes at its edge
            walls = [w["t"] for w in M.walls()]
            if min(walls, default=0.0) >= lim:
                rows[0]["given"] = f"the sharp edge was asked for; the thinnest wall with parallel faces is {min(walls):.3g} mm"
        rows += [{**row(f"make ({r['key']})", r["value"], r["limit"], r["op"], r["unit"], "rule", f"{p}: {r['method']}", "", r["plain"]), "given": r["given"]} for r in _process(M, mat, p, spec, cand)]
        if p == "laser" and p != stated and best is not None and (_flatness(M)[2] < 0.95 or _flatness(M)[1] > 20):
            continue                                             # not a flat part at all: its laser rows would only hide what is wrong with it
        k = (round(min(1.0 if r["given"] else min(r["margin"], 1.0) for r in rows), 9), round(min(min(r["margin"], 1.0) for r in rows), 9))      # a process that needs no excuse goes before one that does
        if best is None or k > best[0]:
            best = (k, p, rows)
    return best[1], best[2]


# ---------------------------------------------------------------- FEA
SHANK = 4.0          # a wood screw presses sideways on this many shank diameters of its hole, hardest at the wall and not at all at the end of them: farther in it bends instead. MY CHOICE


def washer_d(w, hole_d):
    if w.get("wood_screw"):
        return WOOD_HEAD * WOOD_SCREWS[w["wood_screw"]]
    d = _size(w)
    return float((SCREWS.get(d) or (0,) * 5)[4] or 2 * d) if d else 2.0 * hole_d


def _stiff(mat, n):
    """the modulus in the direction n: wood's own there"""
    return GR.at_angle(mat["grain"]["EL"], mat["grain"]["ET"], GR.AXES[mat["runs"]], n) if mat.get("grain") else mat["E"]


def runs(spec, cand, M, mat):
    """which way the grain of a solid wood part runs, or None for anything else: as asked, as its shape wants it, or along its longest side"""
    if not mat.get("grain"):
        return None
    a = spec.get("grain") or cand.get("grain")
    return a if a in GR.AXES else "xyz"[int(np.argmax(np.round(M.size, 3)))]


def _member_k(E, d, D, t):
    """Shigley eq. 8-20, 30 degree frusta in one material: N/mm, grip = 2 t"""
    L = 2 * t
    D = max(D, 1.2 * d)
    return 0.5774 * math.pi * E * d / math.log((1.155 * L + D - d) * (D + d) / ((1.155 * L + D + d) * (D - d)))


class _Parts:
    """the surface regions of each interface on one mesh"""

    def __init__(self, fem, M, W, found):
        self.f, self.M, self.W, self.found = fem, M, W, found

    def ring(self, w, h):
        n = w["n"]
        plane = float(w["at"] @ n)
        R = washer_d(w, h["d"]) / 2
        r = self.f.flat(n, plane, lambda x: np.linalg.norm(np.cross(x - h["at"], n), axis=1) < R, tol=TOL)
        if not len(r.w):
            raise ValueError(f"{w['id']}: no flat face under a washer")
        return r.taper(lambda x: 1.0 - (np.linalg.norm(np.cross(x - h["at"], n), axis=1) / R) ** 2), R

    def under_head(self, w, h):
        """the ring the head of a wood screw presses on, at the far end of its hole, or None when there is no flat face"""
        s = h["at"] + h["axis"] * (h["lo"] if h["axis"] @ w["n"] > 0 else h["hi"])
        R = washer_d(w, h["d"]) / 2
        r = self.f.flat(-w["n"], float(-s @ w["n"]), lambda x: np.linalg.norm(np.cross(x - h["at"], w["n"]), axis=1) < R, tol=TOL)
        return r.taper(lambda x: 1.0 - (np.linalg.norm(np.cross(x - h["at"], w["n"]), axis=1) / R) ** 2) if len(r.w) else None

    def shank(self, w, h):
        """the wall of a wood screw's hole next to the face it is screwed to, SHANK shank diameters deep, or None when the mesh has none of it"""
        from .fem import Region
        g = self.f.round(h["at"], h["axis"], h["d"], h["lo"], h["hi"])
        if not len(g.w):
            return None
        plane, deep = float(w["at"] @ w["n"]), SHANK * h["d"]
        r = Region(self.f, g.facets, lambda x: x @ w["n"] > plane - deep)
        return r.taper(lambda x: 1.0 - (plane - x @ w["n"]) / deep) if len(r.w) else None

    def whole(self, iid, pull=None):
        """the one region that takes a force or a moment (bolt rings together, pad outline, round wall, slot ring, cavity floor)"""
        from shapely import contains_xy
        w, got, f = self.W[iid], self.found[iid], self.f
        n = w["n"]
        u, v = basis(n)
        k = w["kind"]
        if k == "bolt_pattern":
            return _join([self.ring(w, h)[0] for h in got])
        if k == "region":
            return f.where(_inside(w), (lambda N: N @ n > 0.7) if _region_face(w) else (lambda N: N @ n > 0.3) if w.get("restraint") == "supported" else None)
        if k == "pad":
            sh = _pad_shape(w)
            sh = got["outline"] if sh is None else sh
            return f.flat(n, float(w["at"] @ n), lambda x: contains_xy(sh.buffer(1e-6), x @ u, x @ v), tol=TOL)
        if k in ("bore", "boss"):
            return _join([f.round(c["at"], c["axis"], c["d"], c["lo"], c["hi"]) for c in got])
        void = self.M.gap_at(n, float(w["at"] @ n) - 0.05, w["at"])["void"]
        if void is None:
            raise ValueError(f"{iid}: an opening without closed sides cannot carry a load here")
        if k in ("slot", "window") or got.get("through"):
            zone = void.buffer(w["w_mm"] / 2 if k == "slot" else min(void.bounds[2] - void.bounds[0], void.bounds[3] - void.bounds[1]) / 2)
            return f.flat(n, float(w["at"] @ n), lambda x: contains_xy(zone, x @ u, x @ v), tol=TOL)
        return f.flat(n, float(w["at"] @ n) - got["depth"], lambda x: contains_xy(void.buffer(0.01), x @ u, x @ v), tol=TOL)

    def sides(self, iid):
        """the walls around a slot or a cavity"""
        from shapely import contains_xy
        from .fem import Region
        w, f = self.W[iid], self.f
        n = w["n"]
        u, v = basis(n)
        void = self.M.gap_at(n, float(w["at"] @ n) - 0.05, w["at"])["void"]
        depth = self.found[iid].get("depth", 1e9)
        skin = void.boundary.buffer(0.05)
        c = f.p[f.bf]
        s = c @ n - w["at"] @ n
        ok = (np.abs(f.fnormal @ n) < 0.05) & (s < TOL).all(1) & (s > -depth - TOL).all(1) & np.array([contains_xy(skin, c[:, i] @ u, c[:, i] @ v) for i in range(3)]).all(0)
        return Region(f, np.nonzero(ok)[0])

    def load(self, L):
        """-> (nodal load vector, {"force", "hole_forces"})"""
        iid, f = L["on"], self.f
        w, got = self.W[iid], self.found[iid]
        k, n = w["kind"], w["n"]
        if L.get("pressure_mpa") is not None:
            if k == "cavity" and got.get("through"):          # no floor to press on
                return f.pressure(self.sides(iid), L["pressure_mpa"])
            v = f.pressure(self.whole(iid), L["pressure_mpa"])
            return v + (f.pressure(self.sides(iid), L["pressure_mpa"]) if k == "cavity" else 0)
        F, Mo = np.array(L.get("force_n") or (0, 0, 0), float), np.array(L.get("moment_nmm") or (0, 0, 0), float)
        ax = n * (F @ n)
        side = F - ax
        if k in ("bolt_pattern", "pad", "region"):
            return f.wrench(self.whole(iid), F, Mo, about=w["at"])
        out = np.zeros(3 * f.nn)
        if np.linalg.norm(side) > 1e-9:
            out += f.bearing(self.whole(iid) if k in ("bore", "boss") else self.sides(iid), side)
        if np.linalg.norm(ax) > 1e-9 or np.linalg.norm(Mo) > 1e-9:
            r = self.whole(iid)
            out += f.wrench(r, ax, Mo)
        return out


def _join(rs):
    a = rs[0]
    for b in rs[1:]:
        for k in ("x", "n", "w", "nodes", "N", "s"):
            setattr(a, k, np.concatenate([getattr(a, k), getattr(b, k)]))
    a.area = float(a.w.sum())
    return a


def _zones(M, W, found, fixed, loads, tw):
    """predicates p (N, 3) -> bool for the nodes left out of the strength row, and how many sharp inside edges"""
    Z = []
    for iid in {*fixed, *(l["on"] for l in loads)}:
        w, got = W[iid], found[iid]
        if w["kind"] == "bolt_pattern":
            for h in got:
                R = washer_d(w, h["d"]) / 2 + 1e-6
                Z.append(lambda p, h=h, R=R: (np.linalg.norm(np.cross(p - h["at"], h["axis"]), axis=1) <= R) & (p @ h["axis"] > h["lo"] - 0.1) & (p @ h["axis"] < h["hi"] + 0.1))
        elif iid in fixed and w["kind"] == "region":
            if _flat_clamp(w, got):
                e = 0.1 * math.sqrt(got["area"])
                Z.append(lambda p, w=w, e=e: (np.abs(p @ w["n"] - w["at"] @ w["n"]) <= e) & _inside(w, e)(p))
        elif iid in fixed and w["kind"] == "pad":
            e = 0.1 * math.sqrt(got["outline"].area if _pad_shape(w) is None else _pad_shape(w).area)
            Z.append(lambda p, w=w, e=e: np.abs(p @ w["n"] - w["at"] @ w["n"]) <= e)
        elif iid in fixed and w["kind"] in ("bore", "boss"):
            for c in got:
                e = 0.1 * c["d"]
                Z.append(lambda p, c=c, e=e: (np.abs(np.linalg.norm(np.cross(p - c["at"], c["axis"]), axis=1) - c["d"] / 2) <= e) & (p @ c["axis"] > c["lo"] - e) & (p @ c["axis"] < c["hi"] + e))
    sharp = M.concave_edges()
    if sharp:
        from scipy.spatial import cKDTree
        T, r = cKDTree(np.vstack([e["p"] for e in sharp])), min(2.0, max(0.5, CORNER * tw))
        Z.append(lambda p: T.query(p)[0] <= max(r, 0.51))
    return Z, len(sharp)


FIELD = None          # {case: the stress on the surface}, while run.py asks for it to be kept


def _ring_fillets(M):
    """the rounded inside corners that run round something, where a hub, a tube or a peg stands on a plate or a shaft steps: [{"r", "area", "at": spacing -> points on it}]. On a mesh that
    doesn't know them the peak there still climbed 14 to 60 % at the finest step (a clutch fork, a winch bar, 2 Jan 2027)"""
    if hasattr(M, "_rings"):
        return M._rings
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    M._rings = []
    for f in M.faces:
        if f.geom_type.name != "TORUS":
            continue
        s = BRepAdaptor_Surface(f.wrapped)
        T = s.Torus()
        r, R, c, a = T.MinorRadius(), T.MajorRadius(), T.Location(), T.Axis().Direction()
        c, a = np.array([c.X(), c.Y(), c.Z()]), np.array([a.X(), a.Y(), a.Z()])
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
        pt = lambda u, v: np.array([(q := s.Value(u, v)).X(), q.Y(), q.Z()])
        p = pt((u0 + u1) / 2, (v0 + v1) / 2)
        e = (p - c) - a * ((p - c) @ a)
        mid = c + R * e / max(np.linalg.norm(e), 1e-9)       # the middle of the tube: in air when the round is an inside one
        if M.inside(p + 0.05 * r * (mid - p) / max(np.linalg.norm(mid - p), 1e-9)):
            continue
        M._rings.append({"r": r, "area": float(f.area), "at": lambda e, pt=pt, r=r, R=R, b=(u0, u1, v0, v1): [pt(u, v) for v in np.linspace(b[2], b[3], 2 + int((b[3] - b[2]) * r / (1.5 * e))) for u in np.linspace(b[0], b[1], 3 + int((b[1] - b[0]) * R / (1.5 * e)))]})
    return M._rings


def _fea(src, M, W, found, mat, cases, fixed, target, ease=1.0, stalled=False, straight=None):
    from . import fem as F
    t0 = time.time()
    h = F.mesh_size(M.volume, M.area, target[0])
    near, held = [], {*fixed, *(l["on"] for ls in cases.values() for l in ls)}
    under = [x for iid in held if W[iid]["kind"] == "bolt_pattern" for x in found[iid]]
    if target[2] is None and any(W[iid].get("wood_screw") for iid in held):
        target = (*target[:2], WOOD_QUICK, *target[3:])
    if target[2]:
        for iid in held:
            w = W[iid]
            if w["kind"] == "bolt_pattern":
                u, v = basis(w["n"])
                for hl in found[iid]:
                    Rw = washer_d(w, hl["d"]) / 2
                    c = hl["at"] + w["n"] * (w["at"] @ w["n"] - hl["at"] @ w["n"])
                    near += [(c + Rw * (math.cos(a) * u + math.sin(a) * v) - w["n"] * s, target[2] * Rw * g) for s, g in (((0.0, WOOD_RINGS[0]), (hl["length"], WOOD_RINGS[1])) if w.get("wood_screw") else ((0.0, 1.0),)) for a in np.linspace(0, 2 * math.pi, 16, endpoint=False)]          # a wood screw presses under its head as well
    curved = [c for c in M.cyls if c["kind"] == "hole" and not any(np.linalg.norm(np.cross(c["at"] - x["at"], x["axis"])) < 0.02 and abs(c["axis"] @ x["axis"]) > 0.999 for x in under)]
    fine = [max(c["d"] / 2 / target[3], h / 6) for c in curved]
    rings = [(t, max(t["r"] / target[3], h / 6)) for t in _ring_fillets(M)]
    spend = sum(math.radians(c["arc_deg"]) * c["d"] / 2 * c["length"] / e ** 2 for c, e in zip(curved, fine)) + sum(t["area"] / e ** 2 for t, e in rings)
    for c, e in zip(curved, fine):
        e *= max(1.0, math.sqrt(spend / target[4]))
        if e < h:
            half, t = math.radians(c["arc_deg"] / 2), np.cross(c["axis"], c["mid"])
            near += [(c["at"] + c["axis"] * z + c["d"] / 2 * (math.cos(a) * c["mid"] + math.sin(a) * t), e)
                     for z in np.linspace(c["lo"], c["hi"], 2 + int(min(c["length"] / (2 * e), 20))) for a in np.linspace(-half, half, 3 + int(half * c["d"] / (1.5 * e)))]
    for t, e in rings:
        e *= max(1.0, math.sqrt(spend / target[4]))
        if e < h:
            near += [(q, e) for q in t["at"](e)]
    for _ in range(3):                                       # thin bends, outside rounds and many screws can take five times the elements that were meant: coarsen every local size alike and try again. Curvature safety stays at 0.7 or more: at 0.4 Netgen crashed or hung on a pocketed plate
        m = F.mesh_part(src, h, max(min(0.7, target[1]), target[1] / ease), target[5], [(q, e * ease ** 0.5) for q, e in near])
        over = len(m["tets"]) / (1.5 * target[0] * max(1.0, WOOD_MESH * sum(len(found[i]) for i in held if W[i].get("wood_screw"))))
        if over < OVER / 1.5:
            break
        ease *= over
    f = F.Fem(m)
    f.stalled = stalled
    f.wood = mat.get("grain") and (mat["grain"], GR.AXES[mat["runs"]])
    t1 = time.time()
    R = _Parts(f, M, W, found)
    vecs = {c: np.asarray(sum(R.load(L) for L in ls), float) for c, ls in cases.items()}
    worlds = {}                                              # {(patterns without ground, free on their bolts?): [cases]}
    for c, v in list(vecs.items()):
        open_ = _no_ground(W, fixed, v.reshape(-1, 3).sum(0))
        worlds.setdefault((open_, False), []).append(c)
        if open_:
            line = _tilt(f, v, W, found, fixed, open_)
            if line is not None:
                vecs[c, "free"] = v if line is True else v + f.wrench(_join([R.ring(W[i], h)[0] for i in sorted(open_) for h in found[i]]), (0, 0, 0), line)
                worlds.setdefault((open_, True), []).append(c)
    solved = {}
    for (open_, free), names in worlds.items():
        slack, firm = _hold(f, R, W, found, mat, fixed, open_, free)
        vs, ls = [vecs[c, "free"] if free else vecs[c] for c in names], [cases[c] for c in names]
        U = f.solve(mat["E"], mat["nu"], vs)
        if slack and not firm and max(_drift(f, u, ci, l, ap) for ci, (u, l, ap) in enumerate(zip(U, ls, f.applied))) > DRIFT:
            f.springs = [(r, k * 1e-2, n) if n[0] == "drift" else (r, k, n) for r, k, n in f.springs]
            U = f.solve(mat["E"], mat["nu"], vs)             # on a very soft part the weak springs themselves carry something: weaker ones then carry less. A load with nowhere to go stays
        for ci, (c, u, ap) in enumerate(zip(names, U, f.applied)):
            rc = _gather(f.reactions(u, ci))
            if free:                                         # the side load stands on one or two bolts there only to keep the sum simple: for the hand rows they share it
                for iid in open_:
                    n, mine = W[iid]["n"], [x for x in rc if x[0][0] == iid]
                    side = sum(x[1] - n * (x[1] @ n) for x in mine) / len(mine)
                    rc = [(x[0], n * (x[1] @ n) + side, *x[2:]) if x[0][0] == iid else x for x in rc]
            solved.setdefault(c, []).append((u, ap, rc, _drift(f, u, ci, cases[c], ap), open_, free, (straight or {}).get(c) or _buckles(f, M, mat, u, ci)))
    Z, nsharp = _zones(M, W, found, fixed, [l for ls in cases.values() for l in ls], M.volume * 2 / M.area)
    inz = lambda p: np.any([z(p) for z in Z], axis=0) if Z else np.zeros(len(p), bool)
    out = inz(f.p)
    ea, eb = f.mesh.edges                                # edges that leave a zone: the stress where they cross its border counts too, so the answer does not hang on where nodes fall
    cross = out[ea] != out[eb]
    ei, eo = np.where(out[ea], ea, eb)[cross], np.where(out[ea], eb, ea)[cross]
    lo, hi = np.zeros(len(ei)), np.ones(len(ei))         # bisect for the border, 0 = inside end
    for _ in range(12):
        m = (lo + hi) / 2
        q = inz(f.p[ei] + m[:, None] * (f.p[eo] - f.p[ei]))
        lo, hi = np.where(q, m, lo), np.where(q, hi, m)
    res = {}
    for name in cases:
        for u, ap, rc, lost, open_, free, buckling in solved[name]:
            if lost > DRIFT:
                raise ValueError(f"the part only rests on its supports and nothing stops it from sliding, tipping or lifting off: {100 * lost:.3g} % of the load has nowhere to go")
            vm, raw = f.von_mises(u)
            keep = np.where(out, 0.0, vm)
            i, d = int(keep.argmax()), np.linalg.norm(u, axis=1)
            at_ = i
            peak, where = float(keep[i]), f.p[i]
            if len(ei):
                b = vm[ei] + hi * (vm[eo] - vm[ei])
                j = int(b.argmax())
                if b[j] > peak:
                    peak, where, at_ = float(b[j]), f.p[ei[j]] + hi[j] * (f.p[eo[j]] - f.p[ei[j]]), int(eo[j] if hi[j] > 0.5 else ei[j])
            one = {"buckling": buckling, "von_mises_mpa": peak, "at": where.tolist(), "raw_max_mpa": float(vm.max()), "raw_at": f.p[int(vm.argmax())].tolist(), "raw_element_max_mpa": raw, **({"mode": GR.mode(f.sig[:, at_], *f.wood)} if f.wood else {}),
                   "deflection_mm": float(d.max()), "deflection_at": f.X[int(d.argmax())].tolist(), "reactions": rc, "applied_n": ap.tolist(),
                   "balance_error": float(np.linalg.norm(ap + sum(r[1] for r in rc)) / max(np.linalg.norm(ap), 1e-9)) if np.linalg.norm(ap) > 1e-9 else 0.0}
            if FIELD is not None and not (name in FIELD and FIELD[name]["tets"] == len(f.conn) and FIELD[name]["peak"] >= peak):          # of a case held two ways, the worse one
                skin = np.unique(f.bf)
                FIELD[name] = {"p": f.p[skin], "tri": np.searchsorted(skin, np.where(f.sign[:, None] > 0, f.bf, f.bf[:, ::-1])), "vm": vm[skin], "s": f.sig[:, skin].T, "u": u[skin], "peak": peak, "at": np.asarray(where, float), "tets": len(f.conn), "out": out[skin], "disp": float(d.max())}
            if name not in res:
                res[name] = {**one, "no_ground": sorted(open_), "ways": ["clamped by the washers" if open_ else "as held"], "also": []}
                continue
            r = res[name]                                    # held two ways: every figure is the worse one
            r["ways"].append("free on the bolts")
            r["also"].append(rc)
            if one["von_mises_mpa"] > r["von_mises_mpa"]:
                r.update({k: one[k] for k in ("von_mises_mpa", "at", "raw_max_mpa", "raw_at", "raw_element_max_mpa", "mode") if k in one})
            if one["deflection_mm"] > r["deflection_mm"]:
                r.update({k: one[k] for k in ("deflection_mm", "deflection_at")})
            r["buckling"] = min(r["buckling"], one["buckling"])
            r["balance_error"] = max(r["balance_error"], one["balance_error"])
    sec = {n: _section_props(r, W[n[0]], found[n[0]]) for r, _, n in f.springs if n[0] in W and (W[n[0]]["kind"] == "pad" or _flat_clamp(W[n[0]], found[n[0]]))}
    return res, {"tets": len(f.conn), "unknowns": int(3 * f.nn), "maxh_mm": round(h, 3), "mesh_s": round(t1 - t0, 2), "solve_s": round(time.time() - t1, 2), "solver": f.solver, "cg_stalled": f.stalled, "sharp_inside_edges": nsharp,
                 "nodes_left_out": int(out.sum()), "local_sizes_x": round(ease ** 0.5, 3)}, sec


def _gather(rc):
    """a wood screw holds in two places: its forces are added up, at the place where it leaves the wall"""
    out = {}
    for n, F, Mo, c in rc:
        if n in out and n[1] != WALL:
            _, F0, M0, c0 = out[n]
            out[n] = (n, F0 + F, M0 + Mo + (np.cross(c0 - c, F0) if F0 @ F0 else 0), c)
        else:
            out[n if n[1] != WALL else (n, len(out))] = (n, F, Mo, c)
    return list(out.values())


SLENDER = 20.0           # a part that could only buckle at this many times its load or more isn't worked out. MY CHOICE
BUCKLE_MIN = 2.0         # the least buckling factor, when the request asks for less than that against yield: a real bar is never quite straight, and the linear factor knows nothing of it. MY CHOICE


def _straight(res):
    """{case: its buckling answer} where a mesh has already found the part nowhere near buckling: the next one need not work it out again. The factor moves by a few percent between meshes, and on a fine mesh of wood this takes longer than all the rest"""
    return {c: r["buckling"] for c, r in res.items() if r["buckling"][1] and r["buckling"][0] >= SLENDER}


def _buckles(f, M, mat, u, case):
    """(factor on the load at which the part buckles, was it worked out). First a floor that costs nothing: the largest stress anywhere against Euler's for a strut as thin as the part's thinnest wall,
    as long as the part's diagonal and free at one end, pi^2 E / 12 (t / 2 L)^2. Only when that is under SLENDER is the eigenvalue solved"""
    size = np.asarray(M.size, float)
    t = min([float(size.min())] + ([float(M._mw[0])] if getattr(M, "_mw", None) and M._mw[0] else []))
    from . import fem as F
    top = float(f.von_mises(u)[0].max())
    if f.wood:                                               # worth() is a pull across the grain, far below the stress along it: take the stress itself, beside the softest modulus
        top = float(F._vm(f.sig).max())
    floor = math.pi ** 2 * mat["E"] / 12 * (t / (2 * float(np.linalg.norm(size)))) ** 2 / max(top, 1e-9)
    if floor >= SLENDER:
        return (min(floor, 1e6), False)
    v = f.buckle(u, case)
    return (-1.0, False) if v is None else (min(v, 1e6), True)


def _no_ground(W, fixed, F):
    """the bolted faces that have nothing behind them in a case with this resultant. `backed` true: the face lies flat on something solid, which may carry the load. false: it never does. Not said:
    it does not when the load presses the part into it (PRESS of the force along the normal), because that ground would then do the part's work; a wall a bracket is pulled off and pried
    against stays"""
    size = float(np.linalg.norm(F))
    return frozenset(i for i in fixed if W[i]["kind"] == "bolt_pattern" and W[i].get("backed") is not True
                     and (W[i].get("backed") is False or size > 0 and float(F @ W[i]["n"]) > PRESS * size))


def _behind(W, fixed, r):
    """what stands behind the bolted faces in this case, in words for the row's `assumes`"""
    ps, out = [i for i in fixed if W[i]["kind"] == "bolt_pattern"], ""
    gone = r["no_ground"]
    if gone:
        unsaid = [i for i in gone if W[i].get("backed") is None]
        why = "the request does not say that the face lies flat on something solid, so" if unsaid else "the face stands on its bolts or over a gap, so"
        out += f"; {why} nothing behind {', '.join(gone)} carries any of this load. Worked out " + ("twice, with the bolts free to tilt and with them clamped by their washers; the worse figure counts" if len(r["ways"]) > 1
                else "with the bolts clamped by their washers, because bolts in one line without that would let the part turn over")
    if set(ps) - set(gone):
        out += f"; the wall behind {', '.join(i for i in ps if i not in gone)} is flat, covers the whole face and only pushes, as soft as softwood" + ("" if all(W[i].get("backed") for i in ps if i not in gone) else " (not said in the request; this load does not press the part onto it)")
    pads = [i for i in fixed if W[i]["kind"] == "pad" and W[i].get("backed") is None and np.asarray(r["applied_n"]) @ W[i]["n"] > PRESS * np.linalg.norm(r["applied_n"])]
    if pads:
        out += f"; the whole of {', '.join(pads)} is held as if glued to something solid, which the request does not say"
    return out


def _tilt(f, v, W, found, fixed, open_):
    """can bolts that carry no moment hold this load? True: three or more, not in one line, or something else holds too. Bolts in one line let the part turn about it: then only a load
    balanced over that line, and the small moment that evens it out comes back for the washers to carry. None: it would turn, so only the clamped washers hold it"""
    if any(i not in open_ and W[i].get("restraint") != "supported" for i in fixed):
        return True
    P = np.array([h["at"] + W[i]["n"] * (W[i]["at"] @ W[i]["n"] - h["at"] @ W[i]["n"]) for i in sorted(open_) for h in found[i]])
    if len(P) < 2:
        return None
    c = P.mean(0)
    _, s, E = np.linalg.svd(P - c)
    if len(s) > 1 and s[1] > 0.05 * s[0]:
        return True
    Fn = v.reshape(-1, 3)
    M = float(np.cross(f.X - c, Fn).sum(0) @ E[0])
    return -M * E[0] if abs(M) <= 0.01 * np.linalg.norm(Fn.sum(0)) * np.ptp(P @ E[0]) else None


def _hold(f, R, W, found, mat, fixed, open_, free):
    """put the supports on the mesh. open_: patterns with no ground behind them; free: their bolts hold without a moment. -> (regions that only rest, is anything held firmly)"""
    f.clear()
    slack, rings = [], []
    on = lambda w, h: h["at"] + w["n"] * (w["at"] @ w["n"] - h["at"] @ w["n"])
    for iid in fixed:
        w = W[iid]
        if w["kind"] == "bolt_pattern":
            for i, hl in enumerate(found[iid]):
                r, Rw = R.ring(w, hl)
                k = _member_k(_stiff(mat, w["n"]), hl["d"], 2 * Rw, hl["length"])
                if free and iid in open_:
                    # along its axis every bolt holds. Sideways only what fixes the part's place: the first bolt both ways, the one farthest from it across the line between them. Bolts that
                    # pin the underside sideways would make an arch of a sagging plate (half the sag of one that stands freely), and nobody can count on that in a clearance hole
                    far = max(range(len(found[iid])), key=lambda m: np.linalg.norm(on(w, found[iid][m]) - on(w, found[iid][0])))
                    e = np.cross(w["n"], on(w, found[iid][far]) - on(w, found[iid][0]))
                    f.hold(r, k, (iid, i), on(w, hl), [w["n"], *(basis(w["n"]) if i == 0 else [e / np.linalg.norm(e)] if i == far else [])])
                    rings.append(r)
                elif w.get("wood_screw") and (head := R.under_head(w, hl)) is not None:          # its head presses the wood from the far side, and its shank stops it sideways where it leaves the wall
                    f.support(head, k / head.area, (iid, i), w["n"])
                    for e in basis(w["n"]):
                        side = R.shank(w, hl) or R.ring(w, hl)[0]
                        f.support(side, k / side.area, (iid, i), e)
                else:
                    f.support(r, k / r.area, (iid, i))
        else:
            r = R.whole(iid)
            if not len(r.w):
                raise ValueError(f"{iid}: nothing to hold on that face")
            k = _stiff(mat, w["n"]) / (0.01 * math.sqrt(r.area))
            if w["kind"] == "region" and w.get("restraint") == "supported":
                f.push(r, k, (iid, 0), REST_CELLS, w["n"])       # it can lift and it can turn on its support's edge: held both ways, a wide support would act as a clamp
                slack.append(r)
            else:
                f.support(r, k, (iid, 0))
    firm = len(slack) + (len(open_) if free else 0) < len(fixed)
    loose = [] if firm else slack + rings                    # resting, or bolts that let it tilt: weak springs in every direction stop it from drifting, and what they carry is checked
    for r in loose:
        f.support(r, WEAK * mat["E"] / (0.01 * math.sqrt(r.area)), ("drift", 0))
    for iid in fixed:
        w = W[iid]
        if w["kind"] == "bolt_pattern" and iid not in open_:     # the wall behind the part: pushes, never pulls. The washers' rings are left to the clamp
            n, cs = w["n"], [(hl["at"], washer_d(w, hl["d"]) / 2) for hl in found[iid]]
            f.wall(n, float(w["at"] @ n), lambda x: np.all([np.linalg.norm(np.cross(x - a, n), axis=1) >= R_ for a, R_ in cs], axis=0), WALL_K, (iid, WALL), WALL_CELLS)
    return loose, firm


def _drift(f, u, ci, ls, ap):
    """share of a load case that the weak springs of a part that only rests have to carry"""
    size = sum(np.linalg.norm(L.get("force_n") or 0) for L in ls) or float(np.linalg.norm(ap))
    return max((float(np.linalg.norm(F)) for (iid, _), F, _, _ in f.reactions(u, ci) if iid == "drift"), default=0.0) / max(size, 1e-9)


def _flat_clamp(w, got):
    return w["kind"] == "region" and w.get("restraint") != "supported" and bool(got and got["flat"]) and _region_face(w)


def _section_props(r, w, got):
    """area, second moments about the centroid and extreme fibres of the held face, in its (u, v)"""
    c, n = r.centroid(), w["n"]
    u, v = basis(n)
    a, b = (r.x - c) @ u, (r.x - c) @ v
    if w["kind"] == "region":                                # the outermost points of the held surface, a little inside its true edge: 48 points a triangle
        x0, x1, y0, y1 = float((r.x @ u).min()), float((r.x @ u).max()), float((r.x @ v).min()), float((r.x @ v).max())
        return {"n": n, "A": r.area, "Iu": float((r.w * b * b).sum()), "Iv": float((r.w * a * a).sum()), "cu": 1.04 * max(x1 - c @ u, c @ u - x0), "cv": 1.04 * max(y1 - c @ v, c @ v - y0)}
    sh = _pad_shape(w)
    x0, y0, x1, y1 = (got["face"] if sh is None else got["face"].intersection(sh)).bounds
    return {"n": n, "A": r.area, "Iu": float((r.w * b * b).sum()), "Iv": float((r.w * a * a).sum()), "cu": float(max(x1 - c @ u, c @ u - x0)), "cv": float(max(y1 - c @ v, c @ v - y0))}


# ---------------------------------------------------------------- hand calculations at the supports
def _joint_loads(W, found, fixed, cases, res):
    """every loaded round hole: [(interface, hole index, case, force on the part [3], moment [3])]. Fixed holes from the FEA reactions, loaded ones by the same linear sharing the FEA load uses"""
    out = []
    for case, ls in cases.items():
        for (iid, i), F, Mo, _ in [x for rc in (res[case]["reactions"], *res[case]["also"]) for x in rc]:
            if iid in W and i != WALL and W[iid]["kind"] in ("bolt_pattern", "bore"):
                out.append((iid, i, case, F, Mo))
        for L in ls:
            w = W[L["on"]]
            if L.get("pressure_mpa") is not None or w["kind"] not in ("bolt_pattern", "bore"):
                continue
            F, Mo = np.array(L.get("force_n") or (0, 0, 0), float), np.array(L.get("moment_nmm") or (0, 0, 0), float)
            if w["kind"] == "bore":
                out.append((L["on"], 0, case, F, Mo))
                continue
            n, hs = w["n"], found[L["on"]]
            c = np.array([h["at"] + n * (w["at"] @ n - h["at"] @ n) for h in hs])
            d = c - c.mean(0)
            J = np.einsum("qk,qk->", d, d) * np.eye(3) - d.T @ d
            b = np.linalg.lstsq(J, Mo, rcond=1e-9)[0]
            left = Mo - J @ b
            out += [(L["on"], i, case, F / len(hs) + np.cross(b, d[i]), left / len(hs)) for i in range(len(hs))]
    return out


def _prised(w, d, N, Mo):
    """the pull on one screw, N: the force along it, and the moment under its washer taken as a pull with the washer's radius as lever arm (MY CHOICE, cautious: in reality the part also leans on the wall)"""
    n = w["n"]
    return abs(N) + float(np.linalg.norm(Mo - n * (Mo @ n))) / (washer_d(w, d) / 2)


def _hand(M, W, found, mat, joints, sf, sf_src, secs, cases, res, least=None, spec=None):
    """`least` {interface: N}: the pull leverage alone gives its hardest-pulled screw; no screw there is checked for less"""
    worst, held = {}, {}

    def put(name, factor, method, plain, assumes=""):
        if name not in worst or factor < worst[name][0]:
            worst[name] = (factor, method, plain, assumes)
    sy, ty = mat["sy"], 0.577 * mat["sy"]                 # shear yield by the distortion energy rule, 0.577 Sy (Shigley ch. 5)
    g, run = mat.get("grain"), GR.AXES.get(mat["runs"])
    for iid, i, case, F, Mo in joints:
        w = W[iid]
        n = w["n"]
        hs = [found[iid][i]] if w["kind"] == "bolt_pattern" else found[iid]
        d, t = hs[0]["d"], sum(h["length"] for h in hs)
        shank = min(d, WOOD_SCREWS.get(w.get("wood_screw"), d))          # a wood screw presses with its shank, not with the hole's width
        N, V = float(F @ n), F - n * (F @ n)
        Vm = float(np.linalg.norm(V))
        lab = "bolt" if w["kind"] == "bolt_pattern" else "bore"
        if Vm > 1e-6:
            e = V / Vm
            sb = Vm / (shank * t)
            sc = GR.at_angle(g["crush"], g["crush_across"], run, e) if g else sy
            put(f"{iid}: {lab} bearing", sc / sb, f"{Vm:.0f} N on {shank:.2f} x {t:.2f} mm = {sb:.1f} MPa against {sc:.4g} (" + ("the wood's crushing strength in the direction of the push, by Hankinson's formula, FPL-GTR-282 eq. 5-2, n = 2" if g else "Shigley ch. 8, bearing on the members: F / (t d)") + f"); case {case}", "Will the hole be crushed?",
                "the whole side load goes through the hole wall, as if friction had slipped")
            o = [h["at"] + h["axis"] * (h["lo"] + h["hi"]) / 2 + e * d / 2 for h in hs]
            lc = min(M.extent_hit(x + e * 0.02, e) + 0.02 for x in o)
            tau = Vm / (2 * lc * t)
            across = g and abs(e @ np.array(run)) < 0.5
            tt = (g["tension_across"] if across else g["shear"]) if g else ty
            put(f"{iid}: {lab} tear-out", tt / tau, f"two shear planes {lc:.2f} mm long (clear distance to the edge, as AISC's tear-out measures it) x {t:.2f} mm: {tau:.1f} MPa against "
                + (f"{tt:g}, the wood's " + ("strength across the grain, because a push that way opens it (MY CHOICE, cautious)" if across else "shear strength along the grain") if g else f"0.577 x {sy:g}") + f"; case {case}",
                "Will the hole rip out to the edge?")
        if w["kind"] != "bolt_pattern":
            continue
        D = washer_d(w, d)
        T = max(_prised(w, d, N, Mo), (least or {}).get(iid, 0.0))
        tau = T / (math.pi * D * t)
        if g:                                                # either the plug under the head shears out, or the head sinks into the wood
            tt, sc, press = (g["shear"] if abs(n @ np.array(run)) > 0.5 else g["shear_across"]), GR.at_angle(g["crush"], g["crush_across"], run, n), T / (math.pi / 4 * (D * D - d * d))
            f_, m_ = min((tt / max(tau, 1e-9), f"a {D:g} mm ring x {t:.2f} mm: {tau:.2g} MPa shear against {tt:g}, the wood's shear strength that way"),
                         (sc / max(press, 1e-9), f"the {D:g} mm head or washer less its {d:g} mm hole: {press:.2g} MPa against {sc:.4g}, where the wood starts to crush that way (Hankinson, FPL-GTR-282 eq. 5-2)"))
            put(f"{iid}: head pull-through", f_, f"{T:.0f} N on {m_}; case {case}", "Will the screw head pull through?", "the larger of two: the wood under the head shears out, or the head sinks in")
        else:
            put(f"{iid}: head pull-through", ty / max(tau, 1e-9), f"{T:.0f} N on a {D:g} mm ring x {t:.2f} mm: {tau:.1f} MPa shear against 0.577 x {sy:g}; case {case}", "Will the screw head pull through?",
                "the ring's share of the moment is taken as a pull with the washer's radius as lever arm (MY CHOICE, cautious: in reality the part also leans on the wall)")
        st = timber.stud_screw(spec, {**w, "id": iid}, t, T) if spec and w.get("role") == "fixed" else None
        if st:
            k_ = st["holds_n"] / max(T, 1e-9)
            if f"{iid}: screw withdrawal" not in worst or k_ < worst[f"{iid}: screw withdrawal"][0]:
                worst[f"{iid}: screw withdrawal"] = (k_, f"{T:.0f} N pull on a {st['name']} screw {st['length']:.4g} mm long with {st['deep']:.1f} mm of its thread in the wood: {st['holds_n']:.0f} N is allowed, {'1800 G^1.5 D^0.75, NDS 2015 eq. 12.2-1' if st['name'] in timber.LAGS else '2850 G^2 D lb/in, NDS 2015 eq. 12.2-2'}"
                                                     f"{', a fifth of what the average screw held in tests (commentary C12.2.2.1)' if st['name'] not in timber.LAGS else ''}, with G = {timber.STUD_G} and 0.9 for a load that stays; case {case}", "Do the screws hold in the wood behind?",
                                                     f"softwood of specific gravity {timber.STUD_G} (spruce-pine-fir), {'%.1f mm of plasterboard before it, ' % st['gap'] if st['gap'] else ''}the screw in the middle of the timber's face, not in its end grain")
                held[f"{iid}: screw withdrawal"] = {**st, "pull_n": float(T)}
        if w.get("screw"):
            sz = _size(w)
            As = math.pi / 4 * (sz - 0.9382 * SCREWS[sz][3]) ** 2              # ISO 898-1 tensile stress area, as cad/fits.py
            s = math.hypot(T / As, math.sqrt(3) * Vm / As)
            put(f"{iid}: screw strength", STEEL_CLASS[1] / max(s, 1e-9), f"M{sz:g}: {T:.0f} N pull and {Vm:.0f} N shear on {As:.1f} mm2 = {s:.0f} MPa von Mises against class {STEEL_CLASS[0]} yield {STEEL_CLASS[1]:g}; case {case}",
                "Are the screws strong enough?", f"class {STEEL_CLASS[0]} steel screws; tightening preload not added; what the screw holds in (wall plug, wood) is not checked")
    for (iid, _), s in secs.items():
        for case in cases:
            u, v = basis(s["n"])
            for F, Mo in [(r[1], r[2]) for rc in (res[case]["reactions"], *res[case]["also"]) for r in rc if r[0] == (iid, 0)]:
                sig = abs(F @ s["n"]) / s["A"] + abs(Mo @ u) * s["cv"] / s["Iu"] + abs(Mo @ v) * s["cu"] / s["Iv"]
                tau = 1.5 * float(np.linalg.norm(F - s["n"] * (F @ s["n"]))) / s["A"]
                vm = math.sqrt(sig ** 2 + 3 * tau ** 2)
                if g:
                    sn = GR.at_angle(g["crush"], g["tension_across"], run, s["n"])          # pushed or pulled: the lower strength each way
                    k_ = math.hypot(sig / sn, tau / g["shear"])
                    put(f"{iid}: strength at the fixed face", 1 / max(k_, 1e-9), f"N/A + M c/I = {sig:.1f} MPa against {sn:.4g}, and 1.5 V/A = {tau:.1f} MPa against {g['shear']:g}, both together; case {case}", "Is it strong enough where it is held?", "twist of the section is not included")
                    continue
                put(f"{iid}: strength at the fixed face", sy / max(vm, 1e-9), f"N/A + M c/I = {sig:.1f} MPa and 1.5 V/A = {tau:.1f} MPa on the face's own section, {vm:.1f} MPa against {sy:g}; case {case}", "Is it strong enough where it is held?",
                    "twist of the section is not included")
    return [row(k, f, 1.0, ">=", "x", "rule", m, a, p) | {"screw": held[k]} if k.endswith(": screw withdrawal") else row(k, f, sf, ">=", "x", sf_src, m, a, p) for k, (f, m, p, a) in worst.items()]


def _names(W, fixed, cases, lim, level):
    """the FEA rows that will exist, for the skipped case: (name, unit, limit, op)"""
    out = []
    for c in cases:
        out.append((f"strength ({c})", "x", None, ">="))
        if lim.get("max_deflection_mm"):
            out.append((f"deflection ({c})", "mm", lim["max_deflection_mm"], "<="))
        out.append((f"buckling ({c})", "x", None, ">="))
    for iid in dict.fromkeys([*fixed, *(l["on"] for ls in cases.values() for l in ls)]):
        k = W[iid]["kind"]
        if k == "bolt_pattern":
            out += [(f"{iid}: {x}", "x", None, ">=") for x in ("bolt bearing", "bolt tear-out", "head pull-through") + (("screw strength",) if W[iid].get("screw") else ())]
        elif k == "bore":
            out += [(f"{iid}: {x}", "x", None, ">=") for x in ("bore bearing", "bore tear-out")]
        elif (k == "pad" or k == "region" and _region_face(W[iid]) and W[iid].get("restraint") != "supported") and iid in fixed:
            out.append((f"{iid}: strength at the fixed face", "x", None, ">="))
    return out


def pull(M, W, found, fixed, cases):
    """how hard each screw of the one screwed-on face is pulled, by leverage alone: the part is taken as stiff and tips about the edge of its mounting face that the load presses on, so each screw's pull goes with
    its distance from that edge (moment balance about that edge; the same share as for a bolted plate that opens like a book). Where the face comes clear of the wall altogether the pull is shared as direct load and
    moment about the middle of the screws. None when there is no such face, or a pressure loads it. Information for choosing plugs, no check: what the screws hold in isn't known here"""
    ps = [i for i in fixed if W[i]["kind"] == "bolt_pattern"]
    if len(ps) != 1 or len(fixed) != 1 or not found.get(ps[0]):
        return None
    w = W[ps[0]]
    n, u, v = w["n"], *basis(w["n"])
    flat = [np.array(p["poly"].exterior.coords) for p in M.planes if p["n"] @ n > 1 - 1e-6 and abs(p["w"] - w["at"] @ n) < TOL]
    H = np.array([h["at"] for h in found[ps[0]]], float)
    if not flat:
        return None
    face, o, worst = np.vstack(flat), H.mean(0), None
    for case, ls in cases.items():
        F, Mo = np.zeros(3), np.zeros(3)
        for L in ls:
            if L.get("pressure_mpa") is not None:
                return None
            f = np.array(L.get("force_n") or (0, 0, 0), float)
            F, Mo = F + f, Mo + np.cross(W[L["on"]]["at"] - o, f) + np.array(L.get("moment_nmm") or (0, 0, 0), float)
        m, P = Mo - n * (Mo @ n), -float(F @ n)
        size = float(np.linalg.norm(m))
        e = np.cross(m / size, n) if size > 1e-9 else u          # across the face, toward the side that lifts
        edge = float((face[:, 0] * (u @ e) + face[:, 1] * (v @ e)).min())
        d, y = H @ e - edge, (H - o) @ e
        T = np.maximum(0.0, size + P * (float(o @ e) - edge)) * d / float(d @ d)
        if T.sum() < P:
            T = np.maximum(0.0, P / len(H) + (size * y / float(y @ y) if float(y @ y) > 1e-9 else 0.0))
        if worst is None or T.max() > worst["each_n"]:
            worst = {"on": ps[0], "case": case, "each_n": round(float(T.max()), 1), "total_n": round(float(T.sum()), 1), "screws": len(H), "hardest": int((T > 0.98 * T.max()).sum()), "arm_mm": round(float(d.max()), 2), "across": [round(float(x), 6) for x in e], "side_n": round(float(np.linalg.norm(F - n * (F @ n))) / len(H), 1),
                     "moment_nmm": round(size, 1), "screw": w.get("screw"), "by": "leverage"}
    return worst if worst and worst["each_n"] >= 1.0 else None


def _balance(src, M, W, found, mat, cases, p):
    """`p` from pull(), with the screws' pull worked out on the part as it bends: a second, quick solve in which every screw only pulls, sideways only what fixes the part's place is held, and the wall only pushes,
    under the washers as well. So the pulls and the wall's push are all there is, and by hand they balance the load: sum of pull times height above the line where the wall pushes = the load's moment about it. This is
    how anchor programs work: the wall a compression spring, each anchor a tension spring, the plate free to bend (Hilti, "Technical background on the advanced baseplate feature", part 1, read). MY CHOICES: the
    wall is WALL_K, as in the strength rows; a screw is as stiff as its steel alone over twice the local thickness. A plastic plug gives far more, which moves the push lower and eases the pull; a wall
    hard as concrete brings the push closer and raises it. Tried 2 Jan 2027 on a 12 mm steel and a 4 mm aluminium leg, N a screw: this way 2,097 and 385; concrete (300 N/mm3) with a plug of 10 kN/mm 1,184 and 396;
    concrete with a screw as stiff as its steel 3,002 and 806, which is what the window's "up to twice" for a metal anchor in concrete is.
    The rings of the strength solve are not used for this: they hold the rims of the holes against each other, and pairs of side forces many times the load came out of it (3,158 and 2,570 N under 588 N)"""
    from . import fem as F
    iid = p["on"]
    w, hs = W[iid], found[iid]
    n, names = w["n"], [c for c, ls in cases.items() if not _no_ground(W, [iid], sum(np.array(L.get("force_n") or (0, 0, 0), float) for L in ls))]
    if not names or w.get("backed") is False:
        return p
    f = F.Fem(F.mesh_part(src, F.mesh_size(M.volume, M.area, MESH["coarse"][0][0]), 0.7, 0.7, []))
    f.wood = mat.get("grain") and (mat["grain"], GR.AXES[mat["runs"]])
    R = _Parts(f, M, W, found)
    on = [h["at"] + n * (w["at"] @ n - h["at"] @ n) for h in hs]
    far = max(range(len(on)), key=lambda i: np.linalg.norm(on[i] - on[0]))
    f.clear()
    for i, h in enumerate(hs):
        r, _ = R.ring(w, h)
        k = E_SCREW * math.pi / 4 * (_size(w) or min(h["d"], WOOD_SCREWS.get(w.get("wood_screw"), h["d"]))) ** 2 / (2 * h["length"])
        f.support(r, 10.0 / r.area, ("drift", 0))                 # 10 N/mm: nothing beside the screw, and it keeps the solve well posed before anything touches
        side = basis(n) if i == 0 else [np.cross(n, on[far] - on[0]) / np.linalg.norm(on[far] - on[0])] if i == far else []
        if side:
            f.hold(r, k, ("side", i), on[i], side)
        f.pull(r, k, (iid, i), n, on[i])
    f.wall(n, float(w["at"] @ n), None, WALL_K, (iid, WALL), 4 * WALL_CELLS)
    vs = [np.asarray(sum(R.load(L) for L in cases[c]), float) for c in names]
    best = None
    for ci, (c, u, ap) in enumerate(zip(names, f.solve(mat["E"], mat["nu"], vs), f.applied)):
        rc = f.reactions(u, ci)
        if sum(float(np.linalg.norm(x[1])) for x in rc if x[0][0] == "drift") > DRIFT * max(float(np.linalg.norm(ap)), 1e-9) * len(hs):
            raise ValueError("the part does not stand on its screws and the wall")
        T = [abs(float(x[1] @ n)) for x in rc if x[0][0] == iid and x[0][1] != WALL]
        push = next((x for x in rc if x[0] == (iid, WALL)), None)
        if best is None or max(T) > max(best[1]):
            best = (c, T, push)
    c, T, push = best
    top = max(T)
    if top < p["each_n"]:                                         # never less than a stiff part that bears right at its edge
        return {**p, "settled": True}
    e, i = np.array(p["across"]), T.index(top)
    out = {**p, "each_n": round(top, 1), "case": c, "by": "balance", "total_n": round(sum(T), 1), "each": [round(x, 1) for x in T], "hardest": sum(x > 0.9 * top for x in T)}
    if push is not None and np.linalg.norm(push[1]) > 1:
        out.update(push_n=round(float(np.linalg.norm(push[1])), 1), below_mm=round(float((on[i] - push[3]) @ e), 1))
    return out


def balance(spec, cand, params, p):
    """`p` from a quick judgement with the screws' pull as the final one works it out"""
    from ..cad import features as FT
    b = FT.build(cand["design"], dict(params), fast=True)
    solid, M, W = b["solid"], Measured(b["solid"]), wanted(spec, cand, b["params"])
    mat = matdb.get(spec.get("material") or matdb.default_for(spec.get("process")))
    mat["runs"] = runs(spec, cand, M, mat)
    cases = {}
    for L in spec.get("loads") or []:
        cases.setdefault(L.get("case") or "main", []).append(L)
    return _balance(solid, M, W, {i: _KIND[w["kind"]](M, w, i)[1] for i, w in W.items()}, mat, cases, p)


# ---------------------------------------------------------------- the judge
def judge(spec, cand, params=None, level="coarse"):
    from ..cad import features as FT
    t0 = time.time()
    b = FT.build(cand["design"], dict(params or {}), fast=level == "coarse")
    if not b["ok"] or b["solid"] is None:
        r = row("one valid body", 0, 1, ">=", "", "rule", f"the shape could not be built: {b['error']}", "", "Is it one solid piece?")
        return {"rows": [r], "mass_g": None, "solid": None, "objectives": [1e9], "detail": {"label": LABEL, "error": b["error"], "params": b["params"], "level": level}}
    out = judge_solid(b["solid"], spec, cand, b["params"], level)
    out["detail"]["seconds"]["build"] = round(time.time() - t0 - out["detail"]["seconds"]["total"], 2)
    out["detail"]["seconds"]["total"] = round(time.time() - t0, 2)
    return out


def judge_solid(solid, spec, cand, P, level="coarse"):
    """judge a solid that is already built; `cand` needs only "interfaces" (and "design" for a rib asked without a thickness)"""
    if level not in MESH:
        raise ValueError("level is coarse or final")
    t0 = time.time()
    tmp = None
    try:
        if level == "final":
            from build123d import export_step
            fd, tmp = tempfile.mkstemp(suffix=".step")
            os.close(fd)
            export_step(solid, tmp)
            M = Measured.from_step(tmp)
        else:
            M = Measured(solid)
        return _judge(solid, M, tmp or solid, spec, cand, P, level, t0)
    finally:
        if tmp:
            os.unlink(tmp)


def _judge(solid, M, src, spec, cand, P, level, t0):
    process = spec.get("process")
    key = spec.get("material") or matdb.default_for(process)
    mat = matdb.get(key)
    mat["runs"] = runs(spec, cand, M, mat)
    W = wanted(spec, cand, P)
    lim = {k: v for k, v in (spec.get("limits") or {}).items() if v is not None}
    warn, rows, found = [], [], {}
    good = M.valid and M.bodies == 1
    rows.append(row("one valid body", 1 if good else 1 / (1 + M.bodies), 1, ">=", "", "rule", f"{M.bodies} bodies, OpenCascade validity {M.valid}", "", "Is it one solid piece?"))
    for iid, w in W.items():
        r, found[iid] = _KIND[w["kind"]](M, w, iid)
        rows += r
    rows += _sizes(M, spec)
    gate = [r for r in rows]
    rows += _stated(M, spec, W) + _features(M, spec, cand, sum(len(f) for i, f in found.items() if isinstance(f, list)) + sum(W[i]["kind"] in ("slot", "window", "cavity") for i in W)) + _keepouts(M, spec)
    M._mw = M.min_wall()
    used, make = _make_rows(M, mat, spec, cand)
    rows += make
    mass = M.volume * mat["rho"] / 1000.0
    if lim.get("max_mass_g"):
        rows.append(row("mass", mass, lim["max_mass_g"], "<=", "g", "stated", f"{M.volume:.0f} mm3 of {key} at {mat['rho']:g} g/cm3", "" if spec.get("material") else "material not stated", "Is it light enough?"))
    t1 = time.time()
    sf, sf_src = (lim["min_safety_factor"], "stated") if lim.get("min_safety_factor") else (mat["sf"], "assumed")
    if any(a.get("key", "").endswith("min_safety_factor") for a in spec.get("assumed") or []):
        sf_src = "assumed"
    fixed = [i for i, w in W.items() if w.get("role") == "fixed"]
    cases = {}
    for L in spec.get("loads") or []:
        if L["on"] not in W:
            raise ValueError(f"a load is on {L['on']!r}, which is no interface")
        cases.setdefault(L.get("case") or "main", []).append(L)
    detail = {"label": LABEL, "level": level, "params": dict(P), "material": {k: mat[k] for k in ("key", "E", "nu", "sy", "rho", "basis", "source", "nu_source", "checked")}, "process": used,
              "process_source": "assumed" if _process_open(spec) else "stated", "geometry": M.summary(), "min_wall": {"mm": M._mw[0], "at": M._mw[1]}, "warnings": warn}
    if mat.get("layer_knockdown"):
        detail["material"]["layer_knockdown"] = mat["layer_knockdown"]
    if mat["runs"]:
        detail["material"].update(grain=mat["runs"], grain_asked=bool(spec.get("grain")))
    if used == "cnc" and getattr(M, "process_notes", None):
        detail["process_notes"] = M.process_notes
    _advice(M, W, found, mat, cases, fixed, rows, warn)
    if cases and (p := pull(M, W, found, fixed, cases)):
        detail["pull"] = {**p, "lever_n": p["each_n"]}            # by leverage alone, as if the face were stiff and bore on the wall right to its edge: the least it can be
    base = (f"linear elastic, solved with the grain of the wood along {mat['runs']}: {mat['grain']['EL']:g} MPa stiff along it and {mat['grain']['ET']:g} across; strengths {mat['grain']['tension']:g} MPa in bending, {mat['grain']['crush']:g} crushed "
            f"along, {mat['grain']['shear']:g} sheared along, {mat['grain']['tension_across']:g} pulled apart across and {mat['grain']['crush_across']:g} crushed across, put together by the Tsai-Hill criterion" if mat["runs"] else f"linear elastic, one material strength in every direction ({mat['basis']} {mat['sy']:g} MPa" + (", the value ACROSS the printed layers" if mat["family"] == "printed" else ", the value across the face grain" if mat["family"] == "wood" else "") + ")")
    base = (base + "; steady load, no self weight" + ("" if spec.get("material") else f"; material not stated, {key} assumed") + ("" if sf_src == "stated" else f"; factor {sf:g} is the usual one for this material"))
    worst = min((r["margin"] for r in gate), default=1.0)
    if cases:
        skip = None
        if not fixed:
            skip, worst = "the request fixes the part nowhere", 0.0
        elif gap := [i for i in fixed if W[i]["kind"] == "pad" and W[i].get("backed") is False]:      # a fixed pad is held all over: on posts or over a gap that would be a false pass
            skip, worst = f"{', '.join(gap)} stands on something or spans a gap, and the request does not say where it touches: name the bolts or the patches it stands on", 0.0
        elif worst < SKIP_BELOW:
            skip = "the geometry misses the request by too much"
        if skip is None:
            try:
                rows += _strength(src, M, W, found, mat, cases, fixed, lim, sf, sf_src, base, level, detail, spec)
            except Exception as e:                      # a mesh or a region that fails is a failed design, with the reason
                skip, worst = f"{type(e).__name__}: {str(e)[:160]}", min(worst, 1.0) * 0.5
        if skip:
            detail["fea_skipped"] = skip
            rows += [_skipped(n, u, sf if l is None else l, op, worst, skip, sf_src if l is None else "stated") for n, u, l, op in _names(W, fixed, cases, lim, level)]
    else:
        detail["fea_skipped"] = "the request states no load, so strength and stiffness were not checked"
    for L in (spec.get("loads") or []):
        f = np.linalg.norm(L.get("force_n") or 0)
        if f and mass * 9.81e-3 > 0.05 * f:
            warn.append(f"the part's own weight, {mass * 9.81e-3:.2f} N, is more than 5 % of the {f:.3g} N load and is not in the strength rows")
    _soften(rows, warn)
    detail["seconds"] = {"geometry": round(t1 - t0, 2), "fea": round(time.time() - t1, 2), "total": round(time.time() - t0, 2)}
    return {"rows": rows, "mass_g": round(mass, 4), "solid": M.solid if level == "final" else solid, "objectives": [mass], "detail": detail}


def _strength(src, M, W, found, mat, cases, fixed, lim, sf, sf_src, base, level, detail, spec):
    runs, rough = [], None
    for target in MESH[level]:
        res, info, sec = _fea(src, M, W, found, mat, cases, fixed, target, *((runs[-1][1]["local_sizes_x"] ** 2, runs[-1][1]["cg_stalled"], _straight(runs[-1][0])) if runs else ()))
        runs.append((res, info, sec))
    if level == "final" and runs[-1][1]["tets"] <= MORE_MAX and all(mat["sy"] / max(r["von_mises_mpa"], 1e-9) >= sf and not (lim.get("max_deflection_mm") or math.inf) < r["deflection_mm"] for r in runs[-1][0].values()) \
            and max(abs(runs[-1][0][c]["von_mises_mpa"] / max(runs[-2][0][c]["von_mises_mpa"], 1e-12) - 1) for c in cases) > CONV_STRESS:
        runs.append(_fea(src, M, W, found, mat, cases, fixed, MORE, runs[-1][1]["local_sizes_x"] ** 2, runs[-1][1]["cg_stalled"], _straight(runs[-1][0])))
        runs = runs[-2:]
    res, info, sec = runs[-1]
    detail["fea"] = {"meshes": [r[1] for r in runs], "cases": {c: {k: v for k, v in r.items() if k not in ("reactions", "also")} for c, r in res.items()},
                     "reactions": {c: [{"at": n[0], "n": n[1] + 1 if n[1] != WALL else "wall", "force_n": np.round(F, 3).tolist(), "moment_nmm": np.round(Mo, 2).tolist()} for n, F, Mo, _ in r["reactions"]] for c, r in res.items()}}
    joints, p = _joint_loads(W, found, fixed, cases, res), detail.get("pull")
    if p and level == "final":
        try:
            p = detail["pull"] = _balance(src, M, W, found, mat, cases, p)
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as e:          # then what leverage gives, or the strength solve's own pull where that is more
            detail["pull_note"] = str(e)[:160]
    if p and p["by"] != "balance" and not p.pop("settled", None):
        for c, r in res.items():
            N = [abs(float(F @ W[iid]["n"])) for rc in (r["reactions"], *r["also"]) for (iid, i), F, _, _ in rc if iid == p["on"] and i != WALL]
            if N and max(N) > p["each_n"]:
                p.update(each_n=round(max(N), 1), case=c, by="simulation", hardest=sum(x > 0.98 * max(N) for x in N[:p["screws"]]))
    if p:                                                         # what the rows about the screws count on: never less than the above, and with the rims of the holes held fast a good deal more
        mine = [(i, F, Mo) for iid, i, c, F, Mo in joints if iid == p["on"] and i < len(found[iid])]
        if mine:
            n = W[p["on"]]["n"]
            p.update(checked_n=round(max(p["each_n"], *(_prised(W[p["on"]], found[p["on"]][i]["d"], float(F @ n), Mo) for i, F, Mo in mine)), 1), checked_side_n=round(max(float(np.linalg.norm(F - n * (F @ n))) for _, F, _ in mine), 1))
    rows = []
    for c, r in res.items():
        s, held = r["von_mises_mpa"], base + _behind(W, fixed, r)
        rows.append(row(f"strength ({c})", mat["sy"] / max(s, 1e-9), sf, ">=", "x", sf_src,
                        f"FEA, {info['tets']} tets: {'the strain on the wood put together by the Tsai-Hill criterion, as a pull across the grain, in the place of' if mat.get('grain') else 'highest'} von Mises {s:.2f} MPa outside the support zones at {_xyz(r['at'])} against {mat['sy']:g} MPa{_at_washer(W, found, r)}{'; there ' + r['mode'] if r.get('mode') else ''}; raw maximum with them {r['raw_max_mpa']:.2f} MPa", held, "Is it strong enough?"))
        if lim.get("max_deflection_mm"):
            rows.append(row(f"deflection ({c})", r["deflection_mm"], lim["max_deflection_mm"], "<=", "mm", "stated", f"FEA: largest movement of any point, give at the supports included", held, "Is it stiff enough?"))
        q = [x[0][c]["buckling"] for x in runs if x[0][c]["buckling"][0] >= 0]
        if not q:                                            # too many elements for the factor this needs: the quick mesh of the search answers it, to a few percent
            rough = rough or _fea(src, M, W, found, mat, cases, fixed, MESH["coarse"][-1])[0]
            q = [x for x in [rough[c]["buckling"]] if x[0] >= 0]
        if not q:
            raise ValueError("the part is too large for the buckling check")
        k, done = min(q)
        rows.append(row(f"buckling ({c})", k, max(sf, BUCKLE_MIN), ">=", "x", sf_src if sf >= BUCKLE_MIN else "rule",
                        "FEA: lowest factor on the load at which the part buckles, linear, the lower of the meshes; the limit is the safety factor asked for and at least 2 (MY CHOICE)" if done else
                        "not slender: even a strut as thin as its thinnest wall and as long as the whole part, free at one end, would take this many times the largest stress in it (Euler)", held + "; perfect shape, load keeps its direction", "Does it stay straight under the load?"))
        if any(W[i].get("backed") is None for i in r["no_ground"]):
            detail["warnings"].append(f"{c}: this load presses the part onto what it is bolted to. The request does not say that the whole face lies flat on something solid, so no ground was counted on; say so if it does, and a lighter part may do")
        if r["balance_error"] > 1e-3:
            raise ValueError(f"forces and reactions differ by {r['balance_error']:.1e}")
    rows += _hand(M, W, found, mat, joints, sf, sf_src, sec, cases, res, {p["on"]: p.get("checked_n") or p["each_n"]} if p else None, spec)
    for iid in dict.fromkeys([*fixed, *(l["on"] for ls in cases.values() for l in ls)]):
        if W[iid]["kind"] == "bolt_pattern":
            k, why, n = math.inf, "", W[iid]["n"]
            u, v = basis(n)
            for h in found[iid]:
                th = np.linspace(0, 2 * math.pi, 48, endpoint=False)
                D = np.cos(th)[:, None] * u + np.sin(th)[:, None] * v
                d, _ = M.rays(h["at"] + h["axis"] * (h["lo"] + h["hi"]) / 2 + D * (h["d"] / 2 + 0.02), D, tmin=1e-3)
                q = _true_edge(M, h, D[int(d.argmin())], float(d.min()) + 0.02 + h["d"] / 2) / h["d"]
                if q < k:
                    k, why = q, _edge_given(M, _Given(spec, M.size), W[iid], found[iid], h, D[int(d.argmin())], float(d.min()) + 0.02 + h["d"] / 2)
            least, by, held = (WOOD_EDGE, "FPL-GTR-282 Wood Handbook page 8-16, 1.5 diameters", "a rule for bolts, used for wood screws too") if mat.get("grain") else (EDGE_MIN, "EN 1993-1-8 table 3.3 minimum 1.2 d0", "a steel rule used for every material")
            rows.append({**row(f"{iid}: edge distance", k, least, ">=", "x d", "rule", f"hole centre to the nearest edge or hole wall over the hole diameter; {by}", held, "Are the holes far enough from the edges?"), "given": why})
    if level == "final":
        (a, b), conv = runs, {}
        for what, k, tol in (("stress", "von_mises_mpa", CONV_STRESS), ("deflection", "deflection_mm", CONV_DISP)):
            ch = max(abs(b[0][c][k] / max(a[0][c][k], 1e-12) - 1) for c in cases)
            conv[what] = (ch, tol)
            rows.append(row(f"mesh convergence ({what})", ch, tol, "<=", "", "rule", f"largest change from {a[1]['tets']} to {b[1]['tets']} tets; limit MY CHOICE", "", "Does the answer hold on a finer mesh?"))
        _slow_peak(rows, a, b, conv, mat["sy"], sf, cases, detail["warnings"])
    return rows


def _at_washer(W, found, r):
    """a peak on a washer's rim comes from the pull on that screw, and a thicker part hardly lowers it: say so"""
    for (iid, i), F, _, _ in r["reactions"]:
        if iid in W and i != WALL and W[iid]["kind"] == "bolt_pattern":
            h, n = found[iid][i], W[iid]["n"]
            R, N = washer_d(W[iid], h["d"]) / 2, abs(float(F @ n))
            if np.linalg.norm(np.cross(np.array(r["at"]) - h["at"], n)) < 1.25 * R and N > 0.3 * np.linalg.norm(F):
                return f" (beside the washer of screw {i + 1} of {iid}, which carries {N:.0f} N along its axis; there the stress follows that force more than the thickness: set the screws farther apart or use more)"
    return ""


def _true_edge(M, h, D, e):
    """the distance e from a hole's centre to an edge in direction D, met on facets, put right where that edge is a round one: flat facets cut a few hundredths of a millimetre off it"""
    a = h["axis"]
    for c in M.cyls:
        if abs(c["axis"] @ a) > 1 - 1e-6:
            q = h["at"] - c["at"]
            q = q - a * (q @ a)
            b, k = float(q @ D), float(q @ q) - c["d"] ** 2 / 4          # |q + D t| = R
            if b * b > k:
                for t in (-b - math.sqrt(b * b - k), -b + math.sqrt(b * b - k)):
                    if abs(t - e) < 0.004 * c["d"] + 0.02:
                        return t
    return e


def _edge_given(M, G, w, holes, h, D, e):
    """why the distance e from hole h to the edge in direction D follows from the request's own numbers, or "". An edge of the overall size counts when even a centred pattern in a
    part of that size, with the smallest hole the screw passes, would break the rule; a neighbour of the same pattern when the spacing is given"""
    a, mid = h["axis"], (h["lo"] + h["hi"]) / 2
    for c in M.cyls:          # the round edge of a flange, the bore inside a bolt circle
        if abs(c["axis"] @ a) < 1 - 1e-6 or not min(c["lo"] * (c["axis"] @ a), c["hi"] * (c["axis"] @ a)) - TOL <= mid <= max(c["lo"] * (c["axis"] @ a), c["hi"] * (c["axis"] @ a)) + TOL:
            continue
        q = c["at"] - h["at"]
        L, R = float(np.linalg.norm(q - a * (q @ a))), c["d"] / 2
        if min(abs(abs(L - R) - e), abs(L + R - e)) < 0.02 * R + TOL and (G.value(2 * R) or G.value(R)) and (L < TOL or G.value(L) or G.value(2 * L)):
            return f"the {2 * R:.4g} mm round and the hole's place were asked for" if L < TOL else f"the {2 * R:.4g} mm round and the holes {L:.4g} mm from its centre were asked for"
    if not G.spaced(w["id"]):
        return ""
    lo = _hole_range(w)[0]
    k = int(np.argmax(np.abs(D)))
    p = h["at"] + h["axis"] * (h["lo"] + h["hi"]) / 2
    c = [float(x["at"][k]) for x in holes]
    best = (G.size.get("xyz"[k], math.inf) - (max(c) - min(c))) / 2
    if abs(D[k]) > 1 - 1e-6 and min(abs(p[k] + D[k] * e - M.bbox[i][k]) for i in (0, 1)) < TOL and best / lo < EDGE_MIN:
        return f"{G.size['xyz'[k]]:g} mm overall with holes {max(c) - min(c):g} mm apart leaves {best:.3g} mm"
    for o in holes:
        a = o["at"] - h["at"]
        a = a - h["axis"] * (a @ h["axis"])
        L = float(np.linalg.norm(a))
        if o is not h and a @ D > 0.98 * L and abs(L - o["d"] / 2 - e) < 0.05 * L and (L - lo / 2) / lo < EDGE_MIN:
            return f"the holes were asked for {L:.3g} mm apart"
    return ""


def _slow_peak(rows, a, b, conv, sy, sf, cases, warn):
    """A stress peak that has not settled does not block a part that has room for it. Needed: the strength rows pass on BOTH meshes, the movement (the whole field) has settled, and every case still
    passes with the finer mesh's peak raised by change / (r - 1), r = the ratio of the element sizes. That is Richardson's estimate of everything still to come when the error falls only in
    proportion to the element size. The peak's error falls faster than that wherever the stress is finite, because the elements are quadratic, so the raised figure is above the true one; where it
    is not finite (a sharp inside corner), the corner's own zone is left out of the row on every mesh. The row keeps its value and passes as a warning; the strength row itself is never changed"""
    r = next((x for x in rows if x["name"] == "mesh convergence (stress)"), None)
    if r is None or r["ok"] or conv["deflection"][0] > conv["deflection"][1]:
        return
    grow = (b[1]["tets"] / a[1]["tets"]) ** (1 / 3) - 1
    if grow < 0.1:                                           # two meshes this alike say nothing about the rest
        return
    worst = math.inf
    for c in cases:
        s0, s1 = a[0][c]["von_mises_mpa"], b[0][c]["von_mises_mpa"]
        worst = min(worst, sy / max(s0, 1e-9), sy / max(s1 * (1 + abs(s1 / max(s0, 1e-12) - 1) / grow), 1e-9))
    if worst >= sf:
        r["ok"], r["margin"] = True, 1.0
        r["warning"] = f"the stress peak still moves {100 * r['value']:.0f} % between the meshes; raised by all that could still come (Richardson, first order) the strength factor is {worst:.2f}, and {sf:g} is needed"
        r["method"] = f"WARNING, passed with room to spare: {r['warning']}. " + r["method"]
        warn.append(r["warning"])


def _advice(M, W, found, mat, cases, fixed, rows, warn):
    """thread engagement: a row when the screws carry load, a warning when they do not"""
    loaded = {*fixed, *(l["on"] for ls in cases.values() for l in ls)} if cases else set()
    for iid, w in W.items():
        if w["kind"] == "bolt_pattern" and w.get("hole") == "tapped" and found[iid]:
            d, L = _size(w), min(h["length"] for h in found[iid])
            steel = mat["E"] > 150000
            need, why = (1.0, "nord-lock.com, 1 d in steel (extract)") if steel else (1.5, "Univ. Wisconsin shop FAQ, 1.5 d (extract); Nord-Lock asks 2 d in aluminium") if mat["family"] == "metal" else (2.5, "projectmaterials.com, 2.5 d in plastic (extract)")
            if iid in loaded:
                rows.append(row(f"{iid}: thread length", L / d, need, ">=", "x d", "rule", why, "", "Is there enough thread?"))
            elif L / d < need:
                warn.append(f"{iid}: only {L / d:.2f} d of thread; {why}")


def fact_rows(solid_or_step, facts, spec=None, cand=None, params=None, result=None):
    """the second reading of the request against the part: request/factcheck.py"""
    from .factcheck import fact_rows as f
    return f(solid_or_step, facts, spec, cand, params, result)


def verdict(rows):
    """(all ok, the worst row)"""
    bad = [r for r in rows if not r["ok"]]
    return not bad, min(bad or rows, key=lambda r: r["margin"]) if rows else None
