"""What was taken for granted in a made part, as a person would say it: what it is, what was picked, and why ("Material: 6061-T6 aluminium, because you didn't name one.").

The run's record keeps its own wording for an audit. `say(entry, spec)` turns one {"key", "value", "why"} of it into a line, or "" for what only matters inside. A reason this table doesn't
know is given in the record's words with the shop talk taken out, so nothing that was assumed is ever lost."""
import re

from ..request import timber

THE = {"mount": "screw", "holes": "screw", "load": "load", "bore": "hole", "held": "hole", "seat": "seat", "slot": "slot", "pocket": "pocket", "window": "opening", "lid": "lid screw", "peg": "peg"}
SIDE = {"wall": "a wall", "floor": "something flat under it", "ceiling": "a ceiling"}


def _mm(v):
    return f"{float(v):.{4 if abs(v) >= 100 else 3}g} mm" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


SCREW, EDGES, WOOD = {}, [False], [False]          # of the part that is being told about, set by `about`


def about(spec):
    """what the lines lean on besides their own entry: the size of each group of screws, and whether the request placed its holes from an edge or a corner"""
    SCREW.clear()
    WOOD[0] = timber.solid(spec)
    for f in spec.get("interfaces") or []:
        d = re.fullmatch(r"M([\d.]+)", str(f.get("screw") or ""))
        if d:
            SCREW[f.get("id")] = float(d[1])
    EDGES[0] = bool(re.search(r"\b(?:in |away )?from (?:(?:each|every|the|all|its|both|either)\s+)*(?:\w+\s+)?(?:edge|corner|side|end)s?\b|\b(?:in|at|near) (?:(?:each|every|the|all|its|both|either)\s+)+(?:\w+\s+)?(?:corner|end)s?\b", str(spec.get("text") or ""), re.I))


def _spaced(v, key):
    """how the space between two screws was come by: eight times their thickness, when it is, else as much of that as the part has room for"""
    d = SCREW.get(key.split(".")[-2]) if key.count(".") else None
    if not d or not isinstance(v, (int, float)):
        return ""
    return " That is 8 times the screw\u2019s thickness." if abs(v - 8 * d) < 1.6 else " There isn\u2019t room for the usual 8 times the screw\u2019s thickness." if v < 8 * d else ""


def _same(said, key):
    """whether what was written names the material in full: "white oak" leaves nothing open"""
    n = lambda w: re.sub(r"[\s_-]+", " ", str(w or "")).strip().lower()
    return n(said) == n(key) or n(said) == n(_material(key))


def _material(v):
    from .make_spec import material
    return material(v)


ROWS = [  # (key, words in the record's reason, the line: str.format with v (the value with mm), raw (as it is), m (the match in the reason)); "" says nothing
    (r"material$", r"names no material|no material stated", lambda v, m, k: f"Material: {_material(v)}, because you didn\u2019t name one." if v else ""),
    (r"material$", r"'(.+?)' is taken as", lambda v, m, k: "" if _same(m[1], v) else f"Material: {_material(v)}, because you said only \u201c{m[1]}\u201d."),
    (r"process$", r"one thickness throughout", lambda v, m, k: "How it\u2019s made: bent from sheet, because you didn\u2019t say and it is one thickness all over. Milling it from a block would turn most of the block into chips."),
    (r"process$", r"", lambda v, m, k: f"How it\u2019s made: {({'cnc': 'sawn and sanded' if WOOD[0] else 'machined', 'laser': 'laser cut', 'sheet': 'bent from sheet', 'fdm': '3D printed'}).get(v, v)}, because you didn\u2019t say."),
    (r"loads$|context\.things$|units$|orientation$|size\.order$|base\.\w$|context\.(?:grid|held_mm|length_meaning|screw_length|clears_mm|pivot|motor|bearing|\w+_screw(?:_mm)?)$|approximate$", r"", lambda v, m, k: ""),
    (r"^grain$", r"not stated", lambda v, m, k: "Grain: along the arm, because you didn\u2019t say. Wood is many times stronger that way, and the arm is the longest part that carries the load." if "part that carries" in m.string else "Grain: along the longest side, because you didn\u2019t say."),
    (r"context\.board$", r"is the board's", lambda v, m, k: f"Board: {_mm(v)} thick, as you said. The bracket is sawn from it in one piece, so that is how wide it is seen from the front."),
    (r"context\.board$", r"no thickness stated", lambda v, m, k: f"Board: {_mm(v)} thick, because you gave no thickness. It is the thinnest planed board that is an eighth of the bracket\u2019s depth or more, and holds the load without a back thicker than half that depth."),
    (r"size_mm\.y$", r"planed board", lambda v, m, k: ""),
    (r"\.d[xy]$", r"follow the height of the back", lambda v, m, k: f"Space between the screws: {_mm(v)}, because you didn\u2019t give one. Screws farther apart pull less, so they follow the height of the back."),
    (r"\.d[xy]$", r"stated height leaves room", lambda v, m, k: f"Space between the screws: {_mm(v)}, as far apart as the height you gave leaves room for."),
    (r"\.counterbored$", r"longest screw", lambda v, m, k: "Screw heads: sunk in a counterbore, because the back is too thick there for the longest screw of this size to reach deep enough into what is behind it."),
    (r"context\.behind$", r"", lambda v, m, k: "What the screws go into: a stud, as you said. It is taken as softwood, such as spruce or pine, with 12.7 mm of plasterboard in front of it." if str(v).startswith("stud") else "What the screws go into: timber, as you said. It is taken as softwood, such as spruce or pine." if str(v).startswith("timber") else ""),
    (r"context\.depth$", r"", lambda v, m, k: "Depth: the one length you gave, read as how far the bracket stands out from the wall."),
    (r"interfaces\.leg\.at$", r"up into the shelf", lambda v, m, k: f"Where the shelf screws go: {_mm(v)} out from the wall in the middle, toward the front of the arm, because you didn\u2019t say."),
    (r"interfaces\.leg\.layout$", r"", lambda v, m, k: ""),
    (r"interfaces\.leg\.screw$", r"", lambda v, m, k: f"Screws in the arm: {v}" + (" wood screws" if str(v).startswith("#") or "mm" in str(v) else "") + ", because you didn\u2019t name a size."),
    (r"interfaces\.leg\.dx$", r"into the shelf", lambda v, m, k: f"Space between the shelf screws: {_mm(v)}, because you didn\u2019t give one."),
    (r"\.screw$", r"a wood screw", lambda v, m, k: f"Screws: {v} wood screws, because you didn\u2019t name a size."),
    (r"\.d[xy]$", r"spacing not stated", lambda v, m, k: f"Space between the screws: {_mm(v)}, because you didn\u2019t give one." + _spaced(v, k) if "8 screw" in m.string else f"Space between the screws: {_mm(v)}, because you didn\u2019t give one."),
    (r"\.edge$", r"", lambda v, m, k: f"Holes to the edge: {_mm(v)}, because you didn\u2019t say. That is twice the hole\u2019s width."),
    (r"\.bcd_mm$", r"", lambda v, m, k: f"Circle the holes sit on: {_mm(v)} across, halfway between the hole in the middle and the rim, because you didn\u2019t give one."),
    (r"\.layout$", r"one above the other", lambda v, m, k: "Screws: one above the other, because that holds a load on the front best."),
    (r"\.layout$", r"direction of the row", lambda v, m, k: "Row of holes: along the longer side, because you didn\u2019t say which way."),
    (r"\.layout$", r"square", lambda v, m, k: "Four holes: in a square, because you gave one spacing."),
    (r"\.screw$", r"washer spreads the pull", lambda v, m, k: f"Screws: {v}, because you didn\u2019t name a size, and in wood a smaller screw\u2019s washer would press and pull too hard on the grain."),
    (r"\.screw$", r"no screw size", lambda v, m, k: f"Screws: {v}, because you didn\u2019t name a size."),
    (r"\.count$", r"not stated", lambda v, m, k: f"Number of screws: {v}, because you didn\u2019t say."),
    (r"\.count$", r"", lambda v, m, k: ""),
    (r"interfaces\.mount$", r"how it is fixed", lambda v, m, k: f"Held by: {v}, because you didn\u2019t say how."),
    (r"(?:^|\.)mount$", r"not stated", lambda v, m, k: f"Mounted on: {SIDE.get(v, v)}, because you didn\u2019t say what it goes on."),
    (r"(?:^|\.)mount$", r"", lambda v, m, k: ""),
    (r"hole_d$", r"^(M[\d.]+) clearance", lambda v, m, k: f"Holes for the {m[1]} screws: {_mm(v)}, the standard size that lets the screw slide through (ISO 273)."),
    (r"hole_d$", r"tap drill for (M[\d.]+)", lambda v, m, k: f"Holes to be threaded {m[1]}: drilled {_mm(v)}."),
    (r"csk_d$", r"", lambda v, m, k: f"Countersinks: {_mm(v)} across, to take the screw heads" + (" (ISO 10642)." if "ISO" in m.string else ".")),
    (r"loads\.\d+\.direction$", r"", lambda v, m, k: f"Direction of the load: {'straight down' if v == 'down' else v}, because you didn\u2019t say."),
    (r"load\.at(?:\.0)?$", r"end of the arm.*inside the lip", lambda v, m, k: f"Where the load sits: {_mm(v)} out, because the raised tip takes up the very end."),
    (r"load\.at(?:\.0)?$", r"end of the arm", lambda v, m, k: f"Where the load sits: {_mm(v)} out, at the far end, because that is the hardest on the part."),
    (r"load\.at(?:\.\w)?$", r"from the (?:wall|fixed face)", lambda v, m, k: f"Where the load hangs: {_mm(v)} out, because you didn\u2019t say."),
    (r"\.at\.[xyz]$", r"just clear of the screws", lambda v, m, k: "Height of the shelf face: just clear of the screws, so you can still turn them."),
    (r"\.[wlh]_mm$", r"acts at the very end", lambda v, m, k: ""),
    (r"\.[wlh]_mm$", r"loaded or touching face|contact size", lambda v, m, k: f"Patch the load rests on: about {_mm(v)} wide, because you didn\u2019t say." if v else ""),
    (r"\.d_mm$|\.bore_mm$", r"clearance on the ([\d.]+) mm", lambda v, m, k: f"Hole: {_mm(v)}, a little over the {m[1]} mm that goes through it."),
    (r"\.fit$", r"clearance", lambda v, m, k: "Fit: sliding, with a little room, because you didn\u2019t say."),
    (r"size\.meaning$", r"", lambda v, m, k: "Size of the box: measured on the outside. Say \u201cinside\u201d if you meant the room in it."),
    (r"wall_thickness$", r"", lambda v, m, k: f"Walls: {_mm(v)} thick, because you didn\u2019t say."),
    (r"inside\.(?:w_mm|l_mm|depth_mm)$", r"", lambda v, m, k: ""),
    (r"floor_thickness$", r"", lambda v, m, k: f"Floor: {_mm(v)}, as thick as the walls."),
    (r"pocket_corner_r$|corner_r$", r"cutter|milled", lambda v, m, k: f"Inside corners: rounded to {_mm(v)}, because a round cutter can\u2019t leave them square."),
    (r"outline_corner_r$", r"", lambda v, m, k: f"Outside corners: rounded to {_mm(v)}, so they aren\u2019t sharp."),
    (r"fillet_r$|features\.\d+\.value_mm$|chamfer$", r"without a size", lambda v, m, k: f"Rounded or bevelled edges: {_mm(v)}, because you gave no size."),
    (r"features\.\d+\.value_mm$", r"", lambda v, m, k: ""),
    (r"outline_centre$|\.at$|points$", r"centred|middle", lambda v, m, k: ("" if EDGES[0] else "Holes: centred on the part, because you didn\u2019t say where.") if "outline" in k or "other holes" in m.string or "grid" in m.string else "Load: in the middle of the top face." if "load" in k else "Hole: in the middle, because you didn\u2019t say where."),
    (r"min_thickness$|min_floor$", r"", lambda v, m, k: f"Thinnest it may be: {_mm(v)}, so it stays stiff in the hand, because you gave no load."),
    (r"shape\.hook$", r"", lambda v, m, k: "End of the hook: turned up, so that what hangs on it can\u2019t slide off."),
    (r"lip_mm$", r"", lambda v, m, k: f"Raised tip: {_mm(v)}, so that what hangs on it stays on."),
    (r"wall_height$", r"", lambda v, m, k: f"Height of the sides: {_mm(v)}, because you didn\u2019t say."),
    (r"context\.left_out$", r"", lambda v, m, k: ""),
    (r"context\.finish$", r"", lambda v, m, k: f"Finish: {v}. It is written down, and doesn\u2019t change the shape."),
    (r"quantity$", r"", lambda v, m, k: f"How many: {v:g}. This is one of them; they are all alike." if isinstance(v, (int, float)) else ""),
    (r"^t$", r"from stock", lambda v, m, k: f"Thickness: {_mm(v)}, a sheet that is sold." if v else ""),
    (r"start_angle_deg$|\.grid$|window\.depth_mm$|outline_[uv]$|\.at\.[xyz]$|\.along$", r"bolt circle on|square grid|pocket as deep|is taken along|taken as the origin|own face is the far one|slot direction|opening's axis", lambda v, m, k: ""),
    (r"\.at(?:\.[xyz])?$", r"in line with the first|set from|one in-plane", lambda v, m, k: "Place of the other end: in line with the first, because you didn\u2019t say."),
    (r"\.l_mm$", r"slot length", lambda v, m, k: f"Length of the slot: {_mm(v)}, three times its width, because you didn\u2019t say."),
    (r"slots\.pitch$|\.[a-z_]+$", r"slot (?:spacing|pitch)", lambda v, m, k: f"Space between the slots: {_mm(v)}, because you didn\u2019t say."),
    (r"standoff_height$", r"", lambda v, m, k: f"Height of the posts inside: {_mm(v)}, because you didn\u2019t say."),
    (r"\.posts$", r"", lambda v, m, k: f"Posts for the lid screws: {_mm(v)} across, standing in the corners and taking that much of the room inside."),
    (r"\.length_mm$", r"peg length", lambda v, m, k: f"Length of the peg: {_mm(v)}, as long as it is thick, because you didn\u2019t say."),
    (r"\.cbore$", r"", lambda v, m, k: f"Pockets for the screw heads: {_mm(v[0])} across and {_mm(v[1])} deep." if isinstance(v, (list, tuple)) and len(v) == 2 else "Pockets for the screw heads: to fit the standard head."),
    (r"^hubs$", r"", lambda v, m, k: "Round the holes: a raised ring, so that the plate itself can stay thin."),
    (r"held\.normal$", r"", lambda v, m, k: "Direction of what it holds: level" + (", along the wall." if "wall" in m.string else ".")),
    (r"load\.at\.0$", r"beside its only screw", lambda v, m, k: "Place of the hook: beside the screw, so a screwdriver can reach it."),
    (r"context\.spread$", r"", lambda v, m, k: "Spread load: worked out as if all of it sat in the middle.")]


def say(x):
    """one thing that was assumed, in a line; "" for what only matters inside the program"""
    key, why, v = str(x.get("key") or ""), str(x.get("why") or ""), x.get("value")
    for rx, said, line in ROWS:
        m = re.search(said, why)
        if re.search(rx, key) and m:
            return line(v, m, key)
    return _clean(why)


def _clean(why):
    """the record's own reason without its shop talk"""
    from .make_spec import plain
    w = re.sub(r"(?:[,;:]\s*)?\b(?:is )?MY CHOICE\b:?\s*", " ", why)
    w = plain(w)
    w = re.sub(r"(?:is |are )?not stated(?: in the request)?", "wasn\u2019t given", w)
    w = re.sub(r"\binterfaces?\b", "faces", w)
    w = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", w)).strip(" ,;:")
    return w[:1].upper() + w[1:] + ("" if not w or w.endswith((".", "?")) else ".")
