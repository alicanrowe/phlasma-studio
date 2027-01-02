"""T bracket: a plate screwed to a wall, with a shelf standing out from its middle, so that the screws sit above and below the shelf and both share the load. Built only when the request says T: for
anything else an L is the lighter way to hold the same thing."""
import math
import re

from ..judge import washer_d
from ._shared import SCREWS
from .angle import LEG_MIN

NAMED = re.compile(r"\bT[- ]?(?:shaped? |section )?(?:bracket|plate|profile|section|bar)\b|\btee[- ]bracket\b", re.I)
PAD = 20.0          # mm, the loaded face when its size is not stated, as in the other families. MY CHOICE


def _faces(spec):
    fs = spec.get("interfaces") or []
    return [f for f in fs if f.get("role") == "fixed"], [f for f in fs if f.get("role") == "load"], fs


def match(spec):
    text = str(spec.get("text") or "")
    if not NAMED.search(text):
        return "the request does not ask for a T"
    hold, load, fs = _faces(spec)
    if len(hold) != 1 or len(load) != 1 or len(fs) != 2:
        return "a T bracket here has one screwed face and one loaded face"
    h, w = hold[0], load[0]
    if h["kind"] != "bolt_pattern" or h["normal"] != "-x" or h.get("screw") not in SCREWS or h.get("hole") != "clearance" or h.get("countersunk") or h.get("counterbored"):
        return "a T bracket here is held to a wall by plain screws through its plate"
    if h.get("layout") not in ("line", "rect") or not isinstance(h.get("dy"), (int, float)):
        return "a T bracket needs screws above and below its shelf"
    if h.get("layout") == "line" and h.get("count") != 2 or h.get("layout") == "rect" and h.get("count") != 4:
        return "a T bracket here has two or four screws"
    if w["kind"] != "pad" or w["normal"] != "+z" or not isinstance(w["at"][0], (int, float)) or w["at"][0] <= 0:
        return "the load on a T bracket rests on its shelf, at a stated distance from the wall"
    if spec.get("process") in ("laser", "sheet"):
        return "a T is not one flat sheet, and not one sheet bent"
    if spec.get("stated_dims") or spec.get("features") or any("eq" not in s for s in (spec.get("size_mm") or {}).values()):
        return "a T bracket here takes its overall size, its screws and its load, and works out the thicknesses"
    return None


def make(spec):
    (h,), (w,), _ = _faces(spec)
    d = float(SCREWS[h["screw"]]["hole"])
    size = {a: s["eq"] for a, s in (spec.get("size_mm") or {}).items()}
    head = washer_d({**h, "d_mm": d}, d) / 2 + 0.5          # half a washer and the 0.5 mm of room the other families leave
    dx, dy, L = float(h.get("dx") or 0), float(h["dy"]), float(w["at"][0])
    pw, pl = float(w.get("w_mm") or PAD), float(w.get("h_mm") or PAD)
    edge = max(2 * d, head)
    low = {"fdm": 2.0, "laser": 1.5, "sheet": 1.5}.get(spec.get("process"), LEG_MIN)          # a T is milled unless the request says otherwise
    top = round(min(0.5 * (dy - 2 * head) * 0.6, max(8.0, 0.2 * L)), 3)
    if top <= low or L - pl / 2 <= 0:
        return []
    edge = math.ceil(edge - 1e-6)
    wide0 = math.ceil(max(dx + 2 * edge, pw) - 1e-6)
    free = {"t_wall": [low, max(6.0, min(20.0, 0.16 * L + 3))], "t_shelf": [low, top], "r": [1.0, max(1.5, round(0.5 * (dy - 2 * head) - top / 2, 1))]}
    P = {k: round(sum(v) / 2, 3) for k, v in free.items()}
    for name, axis, least in (("wide", "y", wide0), ("tall", "z", dy + 2 * edge), ("out", "x", L + pl / 2)):
        if axis in size:
            if size[axis] < least - 1e-6:
                return []
            P[name] = size[axis]
        elif name == "wide":
            free[name], P[name] = [least, math.ceil(1.8 * least)], round(1.3 * least, 3)
        else:
            P[name] = round(least, 3)
    at = {"at": [L, w["at"][1] or 0, "t_shelf/2"], "w_mm": pl, "h_mm": pw}
    pts = [[x, y] for x in ([-dx / 2, dx / 2] if h["layout"] == "rect" else [0.0]) for y in (-dy / 2, dy / 2)]
    solid = [{"id": "wall_plate", "type": "box", "min": [0, "-wide/2", "-tall/2"], "size": ["t_wall", "wide", "tall"]},
             {"id": "shelf", "type": "box", "min": [0, "-wide/2", "-t_shelf/2"], "size": ["out", "wide", "t_shelf"], "allow_overlap": True},
             {"id": "blend", "type": "fillet", "r": "r", "edges": {"between": ["wall_plate", "shelf"]}, "optional": True}]
    holes = [{"id": f"hole{i}", "type": "hole_at", "at": ["t_wall", x, y], "axis": "-x", "d": d, "depth": "t_wall + 1"} for i, (x, y) in enumerate(pts)]
    said = [{"key": "mount.hole_d", "value": d, "why": f"{h['screw']} clearance hole, normal series (ASME B18.2.8, which agrees with ISO 273 medium)"}]
    if not w.get("w_mm"):
        said.append({"key": "load.w_mm", "value": PAD, "why": "size of the loaded or touching face not stated; MY CHOICE 20 mm"})
    faces = {h["id"]: {**h, "d_mm": d, "points": pts}, w["id"]: {**w, **at}}
    return [{"id": "tee_plain", "family": "tee", "why": "a shelf standing out from the middle of a wall plate, with the screws above and below it", "design": {"params": P, "features": solid + holes}, "free": free,
             "interfaces": faces, "walls": ["t_wall", "t_shelf"], "flat": None, "assumed": said}]
