"""Is this STEP the part the drawing states? A list of stated requirements, each measured on the file as re-read, never on the model that wrote it.

job: {"step": "part.step", "requirements": [ ... ]}. Each requirement is {"type", "id" (optional name), ...}; lengths in mm, or in inches with the same key ending in
_in (size_in, d_in, at_in). Positions are in the STEP's own coordinates. Every `tol_mm` is optional. The default is 0.05 on lengths and positions and 0.02 on diameters
and radii, but never more than 1 % of the stated length (of the part's largest size, for a position), so a part 1 mm across is not waved through.
  bbox      size_mm [x, y, z] (any_order: true compares sorted), and/or min_mm / max_mm corners
  volume    value_mm3 (tol_pct, default 0.1)
  bodies    count
  holes     d_mm; count and/or at [[x, y, z], ...] (a point anywhere on each axis); axis "x"|"y"|"z"|[vector]; through true|false; depth_mm (mouth to the end of the full
            diameter, a drill point not counted); opens "+z" (the way a blind hole or counterbore faces); side "+x" (which side of the part's middle the hole sits on)
            A hole drilled through a crossing bore may be counted as one or as the two lengths either side of it.
  bosses    d_mm; count / axis as for holes; length_mm; at: a point on the axis inside the boss's own length, best its middle or the centre of an end face (then its place along the axis is checked too).
            A point outside its length fails, except one at exactly 0 along the axis, which only says which axis and is listed under not_checked
  slots     width_mm, length_mm (overall); count / at (centre) / axis; through
  radius    r_mm; kind "concave"|"convex"; count (partial cylinders, torus fillets, spheres)
  plane     normal "+z", offset_mm (distance from the origin along the normal)
  distance  between [id, id] of holes / bosses / slots / plane requirements; value_mm
  wall      at [x, y, z] inside the wall, dir [x, y, z], t_mm
  dimension value "35.51" as printed, of [feature, feature] (or every [[..], ..]), kind length|diameter|radius|angle, along: one printed dimension between two named features, held to
            half its last printed digit. The way to put EVERY dimension of a sheet to the part; features and examples in stated_dims.py
  symmetry  plane "x"|"y"|"z" (the plane normal to that axis, through the middle of the bounding box or at offset_mm)
"sheet": "found.json" (beside "step"): the report of read_sheet with your readings. Then every reading must be the `reads` of a dimension requirement with the same number, or stand in
"left_out": {reading id: why}, and no dimension arrow found on the sheet may be unread: `sheet_dimensions_listed`. So a dimension nobody listed fails too. And every radius and chamfer callout of
the sheet must be on the part in all its places, "all outside edges" over the whole part: `edge_callouts_placed`, with "edge_places" and "edge_exempt". Formats: edge_rounds.py.
"overlay": "overlay_sheet.json", or a list of them (needs "sheet"; made with the same STEP and "sheet"): then the drawn views say what the unprinted faces should be, and nobody has to state a volume.
  coverage                  every face no requirement explains must be seen on the sheet: its lines drawn where the part has them, in a view where moving the face would move the line. One that is not stays
                            open. A volume settles this only with "printed": true, for a sheet that prints it
  views_laid_over           every overlay belongs to this STEP, its view is found at the printed scale, and every view of the sheet is among them
  unprinted_shape           where the part's lines and the drawn ones differ, with the mm. It fails where lines are plainly absent or plainly elsewhere and add up, in one view, to more than overlay_sheet's limit
                            (1.5 % of that view's lines, at least 3 mm). Plainly elsewhere means by more than the width of a drawn line on this sheet (`a_line_is_mm`): nearer than that the two strokes would still
                            touch. Everything less is listed, with its mm, and stays open
  as_drawn_in_every_place   drawn strokes that may be dimension ink or an edge. "explained": [{"view", "at_px", "is": "dimension line"|"extension line"|"centre line"|"hidden line"|"hatching"|"text"|"symbol"}] for a
                            drawn stroke that is no edge; an edge of the part that is not drawn can't be explained away
  arrows_followed           each counted radius or chamfer stands under its own arrow; on another size it fails `edge_callouts_placed`
  counts_met                "count" of a diameter in read_sheet ("4X dia 6") against the bores and shafts of that size. Fewer fail, unless the sheet itself draws that many; more stay open
  sheet_conflict            printed numbers that can't all be true, by id: against the drawing, in a chain, between the same lines of the part (the smallest set comes from `cad reconcile`), or a hair off centre
                            about a printed axis. A size the part misses for that reason, while it has the others or is as drawn, does not fail the part; the run ends as not_fully_checked
  edges_let_off             edges that "edge_exempt" takes out of a scope the sheet prints
  openings_are_open         read_sheet's "openings": no metal in the line of sight
"left_out" values: a reason in words; {"why", "kind": "thread"|"finish"|"tolerance"|"hardness"|"weight"}, what a STEP does not carry; {"same_as": id, "why"} for a size printed twice, whose twin is met. A reason in
words that starts with "thread", "M8", "finish" ... counts as such a kind. Any other size left out is measured between its arrows where that is possible; if not, `sizes_put_aside` is not_checked.
check_failed is kept for what is contradicted: a printed size, callout, count or opening, or a drawn line plainly absent or elsewhere. Arrows on the sheet that nobody read are open too, with "overlay".
`undecided` in the report lists everything open in order of size. A run where nothing fails and one of these rows still has `not_checked` ends as "not_fully_checked", never "ok".
"reconciled": "reconciled.json": the printed list of `cad reconcile`, put to this part as `dimension` rows with the same bands. One that could not be turned into a row fails unless it is in left_out.
Three rules keep a wrong part from passing. A requirement this file cannot measure (unknown type, unknown or misspelt key) is `not_checked` and FAILS the run. A hole, boss,
slot or body that is measured and that no requirement states FAILS the run (`unstated_features`). Without "overlay", faces no stated item explains FAIL the run unless a volume is stated,
which bounds what they can be (`coverage`): don't work one out from your own model to get past that, lay the views over. Not measured here: threads (a STEP carries the drilled hole, not the thread), surface finish, tolerances, GD&T."""
import json
import math
import os
import re

import numpy as np

from phlasma.core.jobs import BadJob
from ._occ import occ
from .volume import volume

TOL, TOL_D, ANG = 0.05, 0.02, 0.1           # mm, mm, degrees
DIRS = {s + a: np.eye(3)[i] * (1 if s != "-" else -1) for i, a in enumerate("xyz") for s in ("", "+", "-")}


# ------------------------------------------------------------------------------------------------ measuring
def read_step(path):
    from build123d import import_step
    try:
        s = import_step(path)
    except Exception as e:
        raise BadJob(f"cannot read STEP {path}: {str(e)[:120]}")
    return s


def _v(p):
    return np.array([p.X(), p.Y(), p.Z()], float)


def _canon(d):
    """a direction with its largest component positive, so parallel axes compare equal"""
    d = d / np.linalg.norm(d)
    return d if d[int(np.argmax(np.abs(d) > 0.7071 * np.abs(d).max()))] > 0 else -d


class _Hole(dict):
    """a hole row whose ends, through, depth_mm and opens are worked out when first read"""
    def __init__(self, row, ends):
        super().__init__(row)
        self._ends = ends

    def __missing__(self, k):
        if k not in ("ends", "through", "depth_mm", "opens"):
            raise KeyError(k)
        self.update(self._ends())
        return self[k]


class Inside:
    """point-in-solid on the exact B-rep"""
    def __init__(self, shape):
        self.cs = [occ("BRepClass3d").BRepClass3d_SolidClassifier(s.wrapped) for s in shape.solids()]
        self.pnt, self.IN = occ("gp").gp_Pnt, occ("TopAbs").TopAbs_State.TopAbs_IN

    def __call__(self, p):
        q = self.pnt(*[float(x) for x in p])
        for c in self.cs:
            c.Perform(q, 1e-7)
            if c.State() == self.IN:
                return True
        return False


def _ring(d):
    u = np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    return u, np.cross(d, u)


def _end(inside, c, d, r, n=12):
    """what lies past the end of a hole at axis point c, looking along d: 'open', 'bottom' (+ distance to it on the axis) or 'shoulder' (a smaller coaxial hole goes on)"""
    u, w = _ring(d)
    rim = [u * math.cos(2 * math.pi * k / n) + w * math.sin(2 * math.pi * k / n) for k in range(n)]
    steps = [0.005 * r] + [0.05 * r * k for k in range(1, 25)]
    for i, s in enumerate(steps):
        if inside(c + d * s) or sum(inside(c + d * s + 0.97 * r * q) for q in rim) >= n / 2:         # material closes in on the bore: a floor, a drill point or a step
            return next((("bottom", x) for x in steps[i:] if inside(c + d * x)), ("shoulder", None))
        if sum(inside(c + d * s + 1.01 * r * q) for q in rim) < n / 2:                                # the wall ends before anything closes the bore
            return "open", s
    return "open", None


def measure(shape):
    """every cylinder, plane, torus and sphere of a shape as features: holes, bosses, slots, radii, planes. Returns a dict of plain lists (see `holes` rows)."""
    A, G, R = occ("BRepAdaptor"), occ("GeomAbs").GeomAbs_SurfaceType, occ("TopAbs").TopAbs_Orientation.TopAbs_REVERSED
    gp = occ("gp")
    inside = Inside(shape)
    bb = shape.bounding_box()
    lo, hi = np.array([bb.min.X, bb.min.Y, bb.min.Z]), np.array([bb.max.X, bb.max.Y, bb.max.Z])
    cyl, planes, blends, cones, other = [], [], [], [], []
    for i, f in enumerate(shape.faces()):
        s = A.BRepAdaptor_Surface(f.wrapped)
        t = s.GetType()
        uv = (s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter())
        p, du, dv = gp.gp_Pnt(), gp.gp_Vec(), gp.gp_Vec()
        s.D1((uv[0] + uv[1]) / 2, (uv[2] + uv[3]) / 2, p, du, dv)
        nrm = np.cross(_v(du), _v(dv)) * (-1 if f.wrapped.Orientation() == R else 1)
        if t == G.GeomAbs_Plane:
            n = nrm / np.linalg.norm(nrm)
            planes.append({"face": i, "n": n, "offset": float(n @ _v(p)), "area": f.area, "c": np.array(tuple(f.center()))})
        elif t in (G.GeomAbs_Cylinder, G.GeomAbs_Cone):
            q = s.Cylinder() if t == G.GeomAbs_Cylinder else s.Cone()
            o, d0 = _v(q.Axis().Location()), _v(q.Axis().Direction())
            d = _canon(d0)
            rad = _v(p) - o
            rad = rad - (rad @ d) * d
            row = {"faces": [i], "d": d, "concave": bool(nrm @ rad < 0)}
            o = o - (o @ d) * d                  # the axis point nearest the origin
            if t == G.GeomAbs_Cylinder:
                e = []
                for v in uv[2:]:
                    s.D0(uv[0], v, p)
                    e.append(float(_v(p) @ d))
                u, w = _ring(d)
                bins = set()
                for k in range(145):
                    s.D0(uv[0] + (uv[1] - uv[0]) * (k + 0.5) / 145, uv[2], p)
                    a = _v(p) - o
                    bins.add(int((math.degrees(math.atan2(a @ w, a @ u)) % 360) / 5))
                cyl.append({**row, "p": o, "r": float(q.Radius()), "t": (min(e), max(e)), "bins": bins})
            else:
                e = []
                for v in uv[2:]:
                    s.D0(uv[0], v, p)
                    a = _v(p) - o
                    e.append((float(a @ d), float(np.linalg.norm(a - (a @ d) * d))))
                cones.append({**row, "p": o, "ends": sorted(e)})
        elif t == G.GeomAbs_Torus:
            q = s.Torus()
            c = _v(q.Axis().Location())
            s.D0((uv[0] + uv[1]) / 2, (uv[2] + uv[3]) / 2, p)
            d = _canon(_v(q.Axis().Direction()))
            a = _v(p) - c
            a = a - (a @ d) * d
            tube = c + a / max(np.linalg.norm(a), 1e-12) * q.MajorRadius()
            blends.append({"face": i, "r": float(q.MinorRadius()), "concave": bool(nrm @ (_v(p) - tube) < 0), "kind": "torus", "c": c, "d": d, "R": float(q.MajorRadius())})
        elif t == G.GeomAbs_Sphere:
            q = s.Sphere()
            blends.append({"face": i, "r": float(q.Radius()), "concave": bool(nrm @ (_v(p) - _v(q.Location())) < 0), "kind": "sphere", "c": _v(q.Location())})
        else:
            other.append(i)

    groups = []
    for c in sorted(cyl, key=lambda c: c["t"]):
        for g in groups:
            if (g["concave"] == c["concave"] and abs(g["r"] - c["r"]) < 1e-3 and np.linalg.norm(np.cross(g["d"], c["d"])) < 1e-4
                    and np.linalg.norm(g["p"] - c["p"]) < 1e-2 and c["t"][0] <= g["t"][1] + 1e-3):
                g["faces"] += c["faces"]
                g["bins"] |= c["bins"]
                g["t"] = (g["t"][0], max(g["t"][1], c["t"][1]))
                break
        else:
            groups.append({**c, "bins": set(c["bins"]), "faces": list(c["faces"])})

    def coax(x, g):
        return np.linalg.norm(np.cross(x["d"], g["d"])) < 1e-3 and np.linalg.norm(x.get("p", x.get("c")) - (x.get("p", x.get("c")) @ g["d"]) * g["d"] - g["p"]) < 1e-2

    def dress(g):
        """faces that belong to a cylinder's two ends: flat bottoms and shoulders, drill points, chamfers, fillets round it"""
        out = []
        for e in g["t"]:
            out += [q["face"] for q in planes if abs(abs(q["n"] @ g["d"]) - 1) < 1e-6 and abs(float(q["c"] @ g["d"]) - e) < 2e-2]
        for c in cones:
            if coax(c, g) and min(abs(a - b) for a in (c["ends"][0][0], c["ends"][1][0]) for b in g["t"]) < 1e-2:
                out += c["faces"]
        out += [b["face"] for b in blends if b["kind"] == "torus" and coax(b, g) and min(abs(float(b["c"] @ g["d"]) - e) for e in g["t"]) < b["r"] + 1e-2]
        return out

    def ends_of(g):
        """through or blind, depth and the way it opens: point tests on the solid, run only for the holes that are asked about"""
        t0, t1 = g["t"]
        e0, e1 = _end(inside, g["p"] + g["d"] * t0, -g["d"], g["r"]), _end(inside, g["p"] + g["d"] * t1, g["d"], g["r"])
        depth = t1 - t0
        for c in cones:                      # a countersink or chamfer at the mouth counts in the depth, as it is dimensioned; a drill point does not
            if c["concave"] and coax(c, g):
                (a0, r0), (a1, r1) = c["ends"]
                if (abs(a0 - t1) < 1e-2 and abs(r0 - g["r"]) < 1e-2 and r1 > r0 and e1[0] == "open") or (abs(a1 - t0) < 1e-2 and abs(r1 - g["r"]) < 1e-2 and r0 > r1 and e0[0] == "open"):
                    depth += a1 - a0
        for b in blends:                     # a fillet round the flat floor of a blind bore: the floor is the depth
            if b["kind"] == "torus" and b["concave"] and coax(b, g):
                h = float(b["c"] @ g["d"])
                if (abs(h - t0) < 1e-2 and e0[0] == "bottom") or (abs(h - t1) < 1e-2 and e1[0] == "bottom"):
                    depth += b["r"]
        return dict(ends=(e0[0], e1[0]), through=e0[0] == e1[0] == "open", depth_mm=depth,
                   opens=g["d"] if (e1[0] == "open" and e0[0] != "open") else -g["d"] if (e0[0] == "open" and e1[0] != "open") else None)

    holes, bosses, partial = [], [], []
    for g in groups:
        full = len(g["bins"]) >= 71
        t0, t1 = g["t"]
        mid = g["p"] + g["d"] * (t0 + t1) / 2
        row = {"d_mm": 2 * g["r"], "axis": g["d"], "point": mid, "length_mm": t1 - t0, "t": g["t"], "faces": g["faces"], "p": g["p"]}
        if not full:
            partial.append({**row, "concave": g["concave"], "sweep": 5 * len(g["bins"])})
            continue
        row["dress"] = dress(g)
        if not g["concave"]:
            bosses.append(row)
            continue
        row = _Hole(row, lambda g=g: ends_of(g))
        holes.append(row)

    slots, used = [], set()
    for i, a in enumerate(partial):
        for j in range(i + 1, len(partial)):
            b = partial[j]
            if i in used or j in used or not (a["concave"] and b["concave"] and abs(a["d_mm"] - b["d_mm"]) < 1e-3 and 170 <= a["sweep"] <= 190 and 170 <= b["sweep"] <= 190):
                continue
            gap = b["p"] - a["p"]
            if np.linalg.norm(np.cross(a["axis"], b["axis"])) > 1e-4 or abs(a["t"][0] - b["t"][0]) > 1e-2 or abs(a["t"][1] - b["t"][1]) > 1e-2 or np.linalg.norm(gap) < 1e-3:
                continue
            c, r, L = (a["point"] + b["point"]) / 2, a["d_mm"] / 2, np.linalg.norm(gap)
            side = np.cross(a["axis"], gap / L)
            walls = [q["face"] for q in planes if abs(abs(q["n"] @ side) - 1) < 1e-6 and abs(abs((q["c"] - c) @ side) - r) < 1e-2 and abs((q["c"] - c) @ (gap / L)) < L / 2]
            if len(walls) < 2 or inside(c):
                continue
            h = (a["t"][1] - a["t"][0]) / 2
            e = [inside(c + s * a["axis"] * (h + 1e-2 * r)) for s in (-1, 1)]
            floor = [q["face"] for q in planes if abs(abs(q["n"] @ a["axis"]) - 1) < 1e-6 and np.linalg.norm((q["c"] - c) - ((q["c"] - c) @ a["axis"]) * a["axis"]) < L / 2
                     and abs(abs((q["c"] - c) @ a["axis"]) - h) < 1e-2]
            slots.append({"width_mm": a["d_mm"], "length_mm": L + a["d_mm"], "axis": a["axis"], "point": c, "p": c - (c @ a["axis"]) * a["axis"], "through": not any(e), "depth_mm": 2 * h,
                          "faces": a["faces"] + b["faces"] + walls, "dress": floor})
            used |= {i, j}
    radii = [{"r_mm": q["d_mm"] / 2, "kind": "concave" if q["concave"] else "convex", "faces": q["faces"], "point": q["point"]} for k, q in enumerate(partial) if k not in used]
    radii += [{"r_mm": b["r"], "kind": "concave" if b["concave"] else "convex", "faces": [b["face"]], "point": b["c"]} for b in blends]
    return {"bbox": (lo, hi), "volume_mm3": shape.volume, "bodies": len(shape.solids()), "valid": bool(shape.is_valid), "faces": len(shape.faces()), "holes": holes, "bosses": bosses,
            "slots": slots, "radii": radii, "planes": planes, "cones": cones, "other_faces": other}


# ------------------------------------------------------------------------------------------------ requirements
KEYS = {"bbox": {"size_mm", "min_mm", "max_mm", "any_order"}, "volume": {"value_mm3", "tol_pct", "printed"}, "bodies": {"count"},
        "holes": {"d_mm", "count", "at", "axis", "through", "depth_mm", "opens", "side"}, "bosses": {"d_mm", "count", "at", "axis", "length_mm"},
        "slots": {"width_mm", "length_mm", "count", "at", "axis", "through", "depth_mm"}, "radius": {"r_mm", "kind", "count"}, "plane": {"normal", "offset_mm"},
        "distance": {"between", "value_mm"}, "wall": {"at", "dir", "t_mm"}, "dimension": {"value", "kind", "of", "every", "along", "reads"}, "symmetry": {"plane", "offset_mm"}}
NEED = {"volume": ["value_mm3"], "bodies": ["count"], "holes": ["d_mm"], "bosses": ["d_mm"], "slots": ["width_mm", "length_mm"], "radius": ["r_mm"], "plane": ["normal", "offset_mm"],
        "distance": ["between", "value_mm"], "wall": ["at", "dir", "t_mm"], "dimension": ["value"], "symmetry": ["plane"], "bbox": []}


def _bore_at(m, f, t):
    """the crossing bore that point t on the axis of hole f lies in, or None"""
    p = f["p"] + f["axis"] * t
    for c in m["holes"]:
        w = p - c["p"]
        s = float(w @ c["axis"])
        if np.linalg.norm(np.cross(c["axis"], f["axis"])) > 1e-3 and np.linalg.norm(w - s * c["axis"]) <= c["d_mm"] / 2 + 1e-2 and c["t"][0] - 1e-2 <= s <= c["t"][1] + 1e-2:
            return c
    return None


def _joined(m):
    """the holes as they were drilled: lengths of one size on one axis, with nothing between them but a bore that crosses both their ends, are one hole drilled through that bore"""
    runs = []
    for f in sorted(m["holes"], key=lambda f: f["t"]):
        for run in runs:
            g = run[-1]
            if (abs(g["d_mm"] - f["d_mm"]) < 2e-3 and np.linalg.norm(np.cross(g["axis"], f["axis"])) < 1e-4 and np.linalg.norm(g["p"] - f["p"]) < 1e-2
                    and _bore_at(m, f, g["t"][1]) is not None and _bore_at(m, f, g["t"][1]) is _bore_at(m, f, f["t"][0])):
                run.append(f)
                break
        else:
            runs.append([f])

    def ends(run):
        a, b = run[0]["ends"][0], run[-1]["ends"][1]
        return dict(ends=(a, b), through=a == b == "open", depth_mm=run[-1]["t"][1] - run[0]["t"][0] + sum(x["depth_mm"] - x["length_mm"] for x in (run[0], run[-1])),
                    opens=run[0]["axis"] if b == "open" and a != "open" else -run[0]["axis"] if a == "open" and b != "open" else None)
    out = []
    for run in runs:
        t = (run[0]["t"][0], run[-1]["t"][1])
        out.append(run[0] if len(run) == 1 else _Hole({**{k: run[0][k] for k in ("d_mm", "axis", "p")}, "point": run[0]["p"] + run[0]["axis"] * sum(t) / 2, "length_mm": t[1] - t[0], "t": t,
                                                       "faces": [x for h in run for x in h["faces"]], "dress": [x for h in run for x in h["dress"]]}, lambda run=run: ends(run)))
    return out


def _past(p, f):
    """how far point p lies beyond the ends of f, measured along f's axis (0: beside it, or f has no ends)"""
    return max(f["t"][0] - float(p @ f["axis"]), float(p @ f["axis"]) - f["t"][1], 0.0) if "t" in f else 0.0


def _dir(v, what):
    if isinstance(v, str):
        if v not in DIRS:
            raise BadJob(f"{what}: direction must be x, y, z with an optional sign, or a vector; got {v!r}")
        return DIRS[v]
    d = np.array(v, float)
    if d.shape != (3,) or not np.linalg.norm(d) > 0:
        raise BadJob(f"{what}: direction must have three numbers, not all zero")
    return d / np.linalg.norm(d)


def _inch(q):
    """keys ending _in are inches: size_in -> size_mm, at_in -> at"""
    out = {}
    for k, v in q.items():
        if k.endswith("_in") and k != "_in":
            m = k[:-3] if k[:-3] in ("at",) else k[:-3] + "_mm"
            if m in q:
                raise BadJob(f"requirement {q.get('id') or q.get('type')}: {k} and {m} both given")
            out[m] = (np.array(v, float) * 25.4).tolist()
        else:
            out[k] = v
    return out


def _say(f):
    """one measured feature in words, for a report"""
    w = [f"dia {f['d_mm']:.3f}" if "d_mm" in f else f"slot {f['width_mm']:.3f} x {f['length_mm']:.3f}", "axis " + str([round(float(x), 4) + 0.0 for x in f["axis"]]),
         "at " + str([round(float(x), 3) + 0.0 for x in f["point"]])]
    if isinstance(f, _Hole) or "depth_mm" in f:
        w.append("through" if f["through"] else f"depth {f['depth_mm']:.3f}")
    return " ".join(w)


def _count_at(q, pool, tol, want_pts):
    """(features matched, problem or None) for count / at"""
    if want_pts is None:
        n = q.get("count")
        return pool, None if n is None and pool or n == len(pool) else f"found {len(pool)}, stated {n if n is not None else 'at least 1'}"
    left, got, miss = list(pool), [], []
    for p in want_pts:
        d = [np.linalg.norm((p - f["p"]) - ((p - f["p"]) @ f["axis"]) * f["axis"]) for f in left]
        k = min(range(len(d)), key=lambda i: (d[i] > tol, _past(p, left[i]), d[i])) if d else -1          # of two on one axis, the one the point lies in
        if k >= 0 and d[k] <= tol:
            got.append(left.pop(k))
        else:
            miss.append(f"none at {[round(float(x), 3) for x in p]} (nearest axis {min(d):.3f} mm away)" if d else f"none at {[round(float(x), 3) for x in p]}")
    return got, "; ".join(miss) or None


def _tol(q, base, size):
    """the requirement's own tol_mm, else the default, capped at 1 % of the stated size"""
    return float(q["tol_mm"]) if "tol_mm" in q else np.minimum(base, 0.01 * np.abs(np.asarray(size, float)))


def _bad_ends(q, f):
    """what is wrong with one matched hole / slot / boss, in words"""
    out = []
    if "through" in q and bool(q["through"]) != f["through"]:
        out.append("blind" if q["through"] else "through")
    for k in ("depth_mm", "length_mm"):
        if k in q and "width_mm" not in q and abs(f[k] - q[k]) > _tol(q, TOL, q[k]):
            out.append(f"{k[:-3]} {f[k]:.3f}")
    if "width_mm" in q and "depth_mm" in q and abs(f["depth_mm"] - q["depth_mm"]) > _tol(q, TOL, q["depth_mm"]):
        out.append(f"depth {f['depth_mm']:.3f}")
    if "opens" in q:
        o = f["opens"] if isinstance(f, _Hole) else None
        if o is None or o @ _dir(q["opens"], "opens") < math.cos(math.radians(ANG)):
            out.append("opens " + ("both ways or neither" if o is None else str([round(float(x), 3) + 0.0 for x in o])))
    return out


def _intervals(shape, at, d):
    """parameters where the line at + s d crosses the surface"""
    it = occ("IntCurvesFace").IntCurvesFace_ShapeIntersector()
    it.Load(shape.wrapped, 1e-7)
    gp = occ("gp")
    it.Perform(gp.gp_Lin(gp.gp_Pnt(*[float(x) for x in at]), gp.gp_Dir(*[float(x) for x in d])), -1e5, 1e5)
    return sorted(it.WParameter(k) for k in range(1, it.NbPnt() + 1))


def _one(q, shape, m, found):
    """(met?, want, got, features) for one requirement of a known type with known keys"""
    t, (lo, hi) = q["type"], m["bbox"]
    tol = float(_tol(q, TOL, max(hi - lo)))           # for positions
    if t == "bbox":
        got = hi - lo
        ok = bool(set(q) & {"size_mm", "min_mm", "max_mm"})
        if "size_mm" in q:
            a, b = np.array(q["size_mm"], float), got
            if q.get("any_order"):
                a, b = np.sort(a), np.sort(b)
            ok &= bool(np.all(np.abs(a - b) <= _tol(q, TOL, a)))
        ok &= "min_mm" not in q or bool(np.all(np.abs(lo - q["min_mm"]) <= tol))
        ok &= "max_mm" not in q or bool(np.all(np.abs(hi - q["max_mm"]) <= tol))
        return ok, {k: q[k] for k in ("size_mm", "min_mm", "max_mm") if k in q}, {"size_mm": got.round(4).tolist(), "min_mm": lo.round(4).tolist(), "max_mm": hi.round(4).tolist()}, []
    if t == "volume":
        v, w = m["volume_mm3"], float(q["value_mm3"])
        return abs(v - w) <= float(q.get("tol_pct", 0.1)) / 100 * abs(w), w, round(v, 4), []
    if t == "bodies":
        return m["bodies"] == q["count"], q["count"], m["bodies"], []
    if t == "holes" and "joined" not in q:             # a hole drilled through a crossing bore is two cylinders and one hole: the drawing may count it either way
        first = _one({**q, "joined": False}, shape, m, found)
        return first if first[0] or len(_joined(m)) == len(m["holes"]) else max(_one({**q, "joined": True}, shape, m, found), first, key=lambda r: r[0])
    if t in ("holes", "bosses", "slots"):
        td = float(_tol(q, TOL_D, q["d_mm"] if t != "slots" else q["width_mm"]))
        pool = [f for f in (_joined(m) if q.get("joined") else m[t]) if (abs(f["d_mm"] - q["d_mm"]) <= td if t != "slots" else abs(f["width_mm"] - q["width_mm"]) <= td and abs(f["length_mm"] - q["length_mm"]) <= _tol(q, TOL, q["length_mm"]))]
        if "axis" in q:
            a = _dir(q["axis"], "axis")
            pool = [f for f in pool if np.linalg.norm(np.cross(a, f["axis"])) <= math.sin(math.radians(ANG))]
        if "side" in q:
            s = _dir(q["side"], "side")
            pool = [f for f in pool if (f["point"] - (lo + hi) / 2) @ s > tol]
        pts = q.get("at")
        if pts is not None:
            pts = [np.array(p, float) for p in pts]
            if "count" in q and q["count"] != len(pts):
                raise BadJob(f"requirement {q['id']}: count {q['count']} but {len(pts)} positions")
        got, why = _count_at(q, pool, tol, pts)
        wrong = [f"{_say(f)}: {', '.join(b)}" for f in got for b in [_bad_ends(q, f)] if b]
        out = {"found": [_say(f) for f in got]}
        notes = []
        for p, f in zip(pts or [], got if not why else []):           # where along its own axis: nothing used to look at it, and a shaft turned end for end passed
            s, (t0, t1) = float(p @ f["axis"]), f.get("t", (0.0, 0.0))
            if t == "bosses" and _past(p, f) > tol and s != 0:
                wrong.append(f"{_say(f)}: runs from {t0:.3f} to {t1:.3f} along its axis, and the stated point is at {s:.3f}; state a point inside its length")
            elif _past(p, f) > tol:                           # a boss stated at exactly 0 along its axis is taken as "on this axis": drawings give [x, y] and the third number is filled in
                notes.append(f"stated at {s:.3f} along its axis, and the {'hole' if t == 'holes' else t[:-2] if t == 'bosses' else 'slot'} runs from {t0:.3f} to {t1:.3f}: that reads as a point on the axis only, so where it lies along it was not checked")
            elif t == "bosses" and min(abs(s - t0), abs(s - t1), abs(s - (t0 + t1) / 2)) > tol:
                notes.append(f"the stated point lies inside the length {t0:.3f} to {t1:.3f} but is neither its middle nor an end, so a shift along the axis would not be seen")
        for f in got if t == "holes" and q.get("through") is True else []:
            g = next((g for g in _joined(m) if set(f["faces"]) <= set(g["faces"])), f)
            into = [c for c in (_bore_at(m, g, e) for e in g["t"]) if c is not None]
            if into:
                notes.append(f"stated through: {_say(g)} opens into the {into[0]['d_mm']:.3f} bore and goes no further on that side; whether that is the hole meant was not checked")
        if notes:
            out["not_checked"] = "; ".join(notes)
        if why:
            out["missing"] = why
        if wrong:
            out["wrong"] = wrong
        if pts is None:
            out["note"] = "position not stated, so not checked"
        return not why and not wrong, {k: v for k, v in q.items() if k not in ("type", "id", "joined")}, out, got
    if t == "radius":
        got = [f for f in m["radii"] if abs(f["r_mm"] - q["r_mm"]) <= _tol(q, TOL_D, q["r_mm"]) and q.get("kind", f["kind"]) == f["kind"]]
        return len(got) == q["count"] if "count" in q else bool(got), {k: q[k] for k in ("r_mm", "kind", "count") if k in q}, len(got), got
    if t == "plane":
        n = _dir(q["normal"], "normal")
        got = [f for f in m["planes"] if f["n"] @ n > math.cos(math.radians(ANG)) and abs(f["offset"] - q["offset_mm"]) <= tol]
        return bool(got), q["offset_mm"], sorted({round(f["offset"], 4) for f in m["planes"] if f["n"] @ n > math.cos(math.radians(ANG))}), [{"faces": [f["face"]], "plane": f} for f in got]
    if t == "distance":
        names = q["between"]
        if len(names) != 2 or any(n not in found for n in names):
            raise BadJob(f"requirement {q['id']}: between needs two ids of other requirements, got {names}")
        a, b = found[names[0]], found[names[1]]
        if not a or not b or any("axis" not in f and "plane" not in f for f in a + b):
            return False, q["value_mm"], f"{names[0] if not a else names[1]} was not found, so the distance was not measured", []
        ds = []
        for x in a:
            for y in b:
                if "plane" in x and "plane" in y:
                    ds.append(abs((y["plane"]["c"] - x["plane"]["c"]) @ x["plane"]["n"]))
                elif "plane" in x or "plane" in y:
                    pl, ax = (x["plane"], y) if "plane" in x else (y["plane"], x)
                    ds.append(abs(ax["point"] @ pl["n"] - pl["offset"]))
                else:
                    w, c = y["point"] - x["point"], np.cross(x["axis"], y["axis"])
                    ds.append(abs(w @ c) / np.linalg.norm(c) if np.linalg.norm(c) > 1e-3 else np.linalg.norm(w - (w @ x["axis"]) * x["axis"]))
        return all(abs(d - q["value_mm"]) <= (_tol(q, TOL, q["value_mm"]) if q["value_mm"] else tol) for d in ds), q["value_mm"], sorted({round(float(d), 4) for d in ds}), []
    if t == "wall":
        at, d = np.array(q["at"], float), _dir(q["dir"], "dir")
        w = _intervals(shape, at, d)
        if not Inside(shape)(at):
            return False, q["t_mm"], f"no material at {q['at']}", []
        th = min([x for x in w if x > 0]) - max([x for x in w if x < 0])
        return bool(abs(th - q["t_mm"]) <= _tol(q, TOL, q["t_mm"])), q["t_mm"], round(th, 4), []
    if t == "dimension":
        from .stated_dims import Part, dimension
        part = m.setdefault("_part", None) or m.update(_part=Part(shape)) or m["_part"]
        ok, want, got, faces = dimension(part, q, _dir)
        return ok, want, got, [{"faces": faces}]
    if t == "symmetry":
        from build123d import Plane, mirror
        n = _dir(q["plane"], "plane")
        c = n * float(q["offset_mm"]) if "offset_mm" in q else (lo + hi) / 2
        both = mirror(shape, about=Plane(origin=tuple(c), z_dir=tuple(n))) & shape
        parts = [] if both is None else both if isinstance(both, list) else [both]
        off = 1.0 - sum(volume(s, 1e-6)[0] for s in parts) / volume(shape, 1e-6)[0]
        return abs(off) <= 1e-5, "0 of the volume outside its mirror image", f"{off:.3e} of the volume outside its mirror image", []
    raise AssertionError(t)


def _same(f, g):
    """one feature before and after an edit"""
    w = "d_mm" if "d_mm" in f else "length_mm"
    return abs(f[w] - g[w]) < 1e-3 and np.linalg.norm(np.cross(f["axis"], g["axis"])) < 1e-4 and np.linalg.norm(f["point"] - g["point"]) < 1e-2 and abs(f["t"][0] - g["t"][0]) < 1e-2 if "t" in f \
        else abs(f[w] - g[w]) < 1e-3 and np.linalg.norm(f["point"] - g["point"]) < 1e-2


def check(shape, requirements, known=None, sheet=None, left_out=None, edge_places=None, edge_exempt=None, overlay=None, explained=None):
    """{"checks": one row per requirement + valid_solid, unstated_features, coverage; "measured": plain summary}.
    known: measure() of the part before an edit; features it already had are not news, and the faces are then the edit check's business"""
    if not isinstance(requirements, list) or not requirements or not all(isinstance(q, dict) for q in requirements):
        raise BadJob("requirements must be a list of at least one stated requirement: with none, nothing would be checked")
    qs, ids = [], set()
    for i, q in enumerate(requirements):
        q = _inch(q)
        q["id"] = str(q.get("id") or f"{q.get('type')}_{i + 1}")
        if q["id"] in ids or q["id"] in ("valid_solid", "unstated_features", "coverage", "sheet_dimensions_listed", "edge_callouts_placed", "sizes_put_aside", "views_laid_over", "openings_are_open", "arrows_followed", "edges_let_off", "as_drawn_in_every_place", "unprinted_shape", "sheet_conflict", "counts_met"):
            raise BadJob(f"requirement id {q['id']!r} is used twice or is reserved")
        ids.add(q["id"])
        qs.append(q)
    m = measure(shape)
    m["volume_mm3"] = volume(shape, 1e-5 if any(q.get("type") == "volume" for q in qs) else 1e-4)[0]        # OpenCascade's own `.volume` is off by up to 7 % on B-spline parts
    checks, found, claimed = {}, {}, set()
    checks["valid_solid"] = {"pass": m["valid"] and m["bodies"] >= 1 and m["volume_mm3"] > 0, "valid": m["valid"], "bodies": m["bodies"]}
    for q in sorted(qs, key=lambda q: q.get("type") == "distance"):       # distances last: they use what the others found
        t = q.get("type")
        if t not in KEYS:
            checks[q["id"]] = {"pass": False, "status": "not_checked", "why": f"no measurement for a requirement of type {t!r}; known: {sorted(KEYS)}"}
            continue
        odd = sorted(set(q) - KEYS[t] - {"type", "id", "tol_mm", "note"})
        gone = [k for k in NEED[t] if k not in q]
        if odd or gone or (t == "bbox" and not set(q) & {"size_mm", "min_mm", "max_mm"}):
            checks[q["id"]] = {"pass": False, "status": "not_checked", "why": f"{t}: unknown keys {odd}, missing keys {gone}; known: {sorted(KEYS[t])}"}
            continue
        try:
            ok, want, got, feats = _one(q, shape, m, found)
        except (TypeError, ValueError) as e:
            raise BadJob(f"requirement {q['id']}: {e}")
        found[q["id"]] = feats
        claimed |= {n for f in feats for n in f["faces"] + f.get("dress", [])}
        note = got.pop("not_checked", None) if isinstance(got, dict) else None
        checks[q["id"]] = {"pass": bool(ok), "status": "met" if ok else "not_met", "stated": want, "measured": got, **({"not_checked": note} if note else {})}
    told, views, must = set(), {}, []
    if sheet is not None:
        from . import sheet_evidence as EV
        from .stated_dims import against_sheet
        asked = [q for q in qs if q.get("type") == "dimension" and "value" in q]
        checks["sheet_dimensions_listed"] = against_sheet(sheet, asked, left_out or {})
        from .edge_rounds import Skin, against_edges
        with open(sheet) as fh:
            found_ = json.load(fh)
        under, at, sizes = None, None, {}
        if overlay is not None:
            views, stale, sizes = overlay
            S, rays = Skin(shape, {i for k in ("holes", "bosses") for f in m[k] for i in f["faces"]}), EV.Rays(shape)
            looks = [EV.Look(v["placing"], rays) for v in views.values() if v.get("image_sha256") in (None, found_.get("image_sha256"))]
            under = (looks, EV.Under(S, shape))
            unseen = EV.unseen_views(found_, views)
            wrong, doubt = list(stale), [f"views of the sheet nobody laid the part over: {', '.join(unseen)}"] if unseen else []
            for v in views.values():
                wrong += [f"{v['name']}: {w}" for w in [v["checks"]["views_found"]["wrong"].get(v["name"])] if w]
                w = v["checks"]["scale_holds"]["wrong"].get(v["name"])
                c = v["placing"]["box"]
                k = [found_["scales"][n]["px_per_unit"] for n, b in found_["views"].items() if n in found_.get("scales", {}) and b["box"][0] <= (c[0] + c[2]) / 2 <= b["box"][2] and b["box"][1] <= (c[1] + c[3]) / 2 <= b["box"][3]]
                if w:                                              # against a scale that the printed sizes of the view gave, the part is wrong; against one that was guessed, the guess may be
                    (wrong if any(abs(v["given_px_per_mm"] / s - 1) < 0.002 for s in k) else doubt).append(f"{v['name']}: {w}")
            checks["views_laid_over"] = {"pass": not wrong, "views": sorted(views), "wrong": wrong, **({"not_checked": doubt} if doubt else {})}
            D = EV.differences(views, explained or [])
            checks["unprinted_shape"] = {"pass": not D["wrong"], "limits": D["limits"], "wrong": D["wrong"], **({"not_checked": D["little"]} if D["little"] else {})}
            checks["as_drawn_in_every_place"] = {"pass": True, **({"explained": D["said"]} if D["said"] else {}), **({"not_checked": D["ink"]} if D["ink"] else {})}
            checks["openings_are_open"] = EV.look_through(found_, looks)
            at = lambda r: EV.round_at(S, under, r, m)
        checks["edge_callouts_placed"] = e = against_edges(shape, found_, m, claimed, edge_places, edge_exempt, under)
        if under:
            told = e.pop("_told", set())
            arrows, groups = e.pop("_arrows", []), e.pop("_groups", {})
            checks["arrows_followed"] = {"pass": True, **({"not_checked": arrows} if arrows else {})}
            if spared := e.pop("_spared", []):
                checks["edges_let_off"] = {"pass": True, "not_checked": spared}
        rows = {}
        for q in asked:
            for i in [q["reads"]] if isinstance(q.get("reads"), str) else q.get("reads") or []:
                rows.setdefault(i, []).append(checks[q["id"]]["pass"])
        clash = []
        if views:
            clash = EV.conflicts(found_, sizes, views)
            wrong, more, doubt = EV.counts(found_, m, _joined(m))
            clash += more
            checks["counts_met"] = {"pass": not wrong, "wrong": wrong, **({"not_checked": doubt} if doubt else {})}
            read = found_["readings"]
            good = lambda i: all(rows[i]) if i in rows else any(q["verdict"] == "met" for q in sizes.get(i, []))

            def fault(i, part):
                """why a printed size that the part misses is no fault of the part, or None"""
                like = EV.drawn_like(read[i], part)
                if like is True:
                    return f"{i} is printed {read[i]['read']:g} and drawn {read[i]['measures']:g}, and the part has {part:g}"
                return next((c["say"] for c in clash if i in c["ids"] and len(c["ids"]) > 1 and all(good(j) for j in c["ids"] if j != i)), None) if like is None else None
            for q in asked:
                i, c = q.get("reads"), checks[q["id"]]
                part = c["measured"].get("worst") if isinstance(c.get("measured"), dict) else None
                if isinstance(i, str) and i in read and not c["pass"] and isinstance(part, (int, float)) and (why := fault(i, part)):
                    checks[q["id"]] = {**c, "pass": True, "status": "sheet_conflict"}
                    if not any(i in x["ids"] for x in clash):
                        clash.append({"ids": [i], "say": why})
            unread = checks["sheet_dimensions_listed"]
            if not unread["pass"] and unread["spans_nobody_read"] and not (unread["never_asked"] or unread["different_number"] or unread["unknown_ids"]):
                checks["sheet_dimensions_listed"] = {**unread, "pass": True, "not_checked": [f"arrows on the sheet that nobody read: {', '.join(sorted(unread['spans_nobody_read']))}"]}
        if left_out:
            checks["sizes_put_aside"] = EV.put_aside(left_out, found_, rows, sizes, at, {i for i, d in (e.get("placed") or {}).items() if d.get("under_its_arrows", -1) == len((found_.get("edges") or {})[i].get("tips", []))}, *([fault] if views else []))
        if clash:
            checks["sheet_conflict"] = {"pass": True, "readings": sorted({i for c in clash for i in c["ids"]}), "not_checked": [f"{', '.join(c['ids'])}: {c['say']}" for c in clash]}
        must = ["sheet_dimensions_listed", "sheet_conflict", "counts_met", "unprinted_shape", "sizes_put_aside", "views_laid_over", "openings_are_open", "arrows_followed", "edges_let_off", "as_drawn_in_every_place"]
    elif edge_places or edge_exempt:
        raise BadJob("edge_places and edge_exempt speak of the callouts of a sheet: give 'sheet' too")
    extra = [f"{k[:-1] if k != 'bosses' else 'boss'}: {_say(f)}" for k in ("holes", "bosses", "slots") for f in m[k]
             if not set(f["faces"]) & claimed and not any(_same(f, g) for g in (known or {}).get(k, []))]
    if m["bodies"] > 1 and not any(q.get("type") == "bodies" for q in qs):
        extra.append(f"{m['bodies']} separate bodies")
    checks["unstated_features"] = {"pass": not extra, "found": extra[:40], "count": len(extra)}
    kinds = {q.get("type") for q in qs}
    if "bbox" in kinds:
        lo, hi = m["bbox"]
        claimed |= {p["face"] for p in m["planes"] for a in range(3) if abs(abs(p["n"][a]) - 1) < 1e-6 and abs(p["c"][a] - (hi if p["n"][a] > 0 else lo)[a]) < 1e-3}
    sure = "volume" in kinds and (not views or any(q.get("printed") is True for q in qs if q.get("type") == "volume"))          # with the sheet laid over, a volume counts only when the sheet prints it
    claimed |= told
    claimed |= EV.same_place(S, claimed) if views else set()
    loose = m["faces"] - len(claimed)
    checks["coverage"] = {"pass": loose == 0 or sure or known is not None, "faces": m["faces"], "faces_no_requirement_explains": loose,
                          "why": None if loose == 0 else "an edit: compared with the input by unchanged_elsewhere" if known is not None else "bounded only by the stated volume" if sure else
                          "these faces could be anything: state the volume, or the planes, radii and slots they belong to"}
    if views and not checks["coverage"]["pass"]:
        checks["coverage"] = EV.cover(S, m, [i for i in range(m["faces"]) if i not in claimed], views, rays, groups)
        must.append("coverage")
    lo, hi = m["bbox"]
    todo = []
    for k in must if views else []:
        for t in checks.get(k, {}).get("not_checked") or []:
            a = re.search(r"([\d.]+) mm2", t) if k == "coverage" else None
            if not (k == "coverage" and a is None):
                todo.append({"row": k, "mm": D["sizes"].get(t) if a is None else round(math.sqrt(float(a.group(1))), 1), "say": t})
    todo.sort(key=lambda q: -(math.inf if q["mm"] is None else q["mm"]))
    return {"checks": checks, "must_check": must, **({"undecided": todo} if views else {}), "measured": {"bbox_mm": (hi - lo).round(4).tolist(), "volume_mm3": round(m["volume_mm3"], 4), "bodies": m["bodies"], "faces": m["faces"],
                                           **{k: [_say(f) for f in m[k]] for k in ("holes", "bosses", "slots")},
                                           "radii_mm": sorted({(round(f["r_mm"], 4), f["kind"]) for f in m["radii"]})}}


def check_file(path, requirements, out, name="part_check.json", **more):
    """re-read a written STEP, check it, write the report. Returns (checks, report path, measured)"""
    r = check(read_step(path), requirements, **more)
    f = os.path.join(out, name)
    with open(f, "w") as fh:
        json.dump(r, fh, indent=1, default=lambda x: x.tolist() if hasattr(x, "tolist") else str(x))
    for k in r["must_check"]:
        r["checks"].get(k, {}).setdefault("must", True)
    return r["checks"], f, r["measured"]


def step_path(job, verb):
    p = job.get("step")
    if not p or not isinstance(p, str):
        raise BadJob(f"{verb}: job needs 'step': a STEP file path")
    p = p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p)
    if not os.path.exists(p):
        raise BadJob(f"step not found: {p}")
    return p


def part_check(job, out, log, **opts):
    """is this STEP the part the drawing states? Measures a list of stated requirements (bbox, volume, bodies, holes, bosses, slots, radii, planes, distances, wall, symmetry, and any printed dimension between two named features) on the re-read file;
    an unmet or unmeasurable requirement fails, and so does a hole, boss, slot or body nobody stated. job: {"step": "part.step", "requirements": [...]}; the types are in part_check.py.
    With "sheet" (read_sheet) and "overlay" (overlay_sheet) the drawn views vouch for the faces no number explains, no volume needed; what nothing vouches for ends as not_fully_checked."""
    odd = sorted(k for k in job if not k.startswith("_") and k not in ("step", "requirements", "name", "sheet", "left_out", "reconciled", "edge_places", "edge_exempt", "overlay", "explained"))
    if odd:
        raise BadJob(f"part_check: unknown keys {odd}; known: step, requirements, sheet, left_out, reconciled, edge_places, edge_exempt, overlay, explained")
    f = job.get("sheet")
    f = f if f is None or os.path.isabs(str(f)) else os.path.join(job.get("_dir", "."), str(f))
    reqs, extra = job.get("requirements"), {}
    if "reconciled" in job:
        from .stated_dims import from_reconciled
        more, extra = from_reconciled(os.path.join(job.get("_dir", "."), str(job["reconciled"])), job.get("left_out") or {})
        reqs = list(reqs or []) + more
    step, over = step_path(job, "part_check"), None
    if job.get("overlay"):
        if f is None:
            raise BadJob("part_check: 'overlay' needs 'sheet' too: the found.json that holds the sheet's views and arrows")
        from .sheet_evidence import reports
        o = job["overlay"] if isinstance(job["overlay"], list) else [job["overlay"]]
        over = reports([os.path.join(job.get("_dir", "."), str(p)) for p in o], step)
    checks, rep, measured = check_file(step, reqs, out, sheet=f, left_out=job.get("left_out"), edge_places=job.get("edge_places"), edge_exempt=job.get("edge_exempt"), overlay=over, explained=job.get("explained"))
    checks.update(extra)
    must = [k for k, c in checks.items() if c.pop("must", None)]
    log("part_check", "info", failed=[k for k, v in checks.items() if not v["pass"]])
    return {"outputs": {"report": rep}, "checks": checks, "must_check": must, "metrics": measured}
