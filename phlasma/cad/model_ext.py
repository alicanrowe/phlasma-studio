"""Feature types features.py hands on: shell, draft and face names (skin_ext), sweep and the smooth loft (sweep_ext), fillet_rest (rounds_ext), pattern_group and mirror (groups_ext), fold (fold.py and
formed.py: a folded sheet as the body the rest goes on with).
Each of those modules states its format. Here only the job's fields are read and the right one called."""
from . import groups_ext, rounds_ext, skin_ext, sweep_ext
from .features_ext import ExtError, chain

KEYS = {"shell": {"t", "open", "walls"}, "draft": {"faces", "deg", "neutral", "pull"}, "sweep": {"sketch", "outer", "circle", "path", "corner", "mode"},
        "fillet_rest": {"r", "kind", "only", "except", "allow_left"}, "pattern_group": {"of", "count", "step", "axis", "at", "angle_deg", "uneven"}, "mirror": {"of", "plane", "at"},
        "fold": {"t", "k", "outline", "holes", "cutouts", "bends", "formed", "fixed", "allow_near_bend"}, "loft": {"sections", "mode", "smooth", "tangent", "pull"}}
TYPES = set(KEYS) - {"loft"}


def takes(f):
    return f.get("type") in TYPES or f.get("type") == "loft" and bool(f.get("smooth"))


def grouped(features):
    """features whose own effect a later group needs, so they may not be built in one go with others"""
    return {i for f in features if f.get("type") in ("pattern_group", "mirror") and isinstance(f.get("of"), (list, tuple)) for i in f["of"] if isinstance(i, str)}


def refs(f):
    """names a feature refers to, besides its own sketch and of"""
    L = lambda k: f[k] if isinstance(f.get(k), (list, tuple)) else []
    rows = [*L("open"), *L("faces"), *L("except"), *(w.get("face") for w in L("walls") if isinstance(w, dict)), f.get("path")]
    return [x for x in L("of") if isinstance(x, str)] + [q[k] for q in rows if isinstance(q, dict) for k in ("of", "meets", "hole", "sketch") if isinstance(q.get(k), str)]


def _outline(s, q, what):
    if ("outer" in q) == ("circle" in q):
        raise ExtError(f"{what}: give outer or circle")
    if "circle" in q:
        if q["circle"] not in s.circles:
            raise ExtError(f"{what}: the sketch has no circle {q['circle']!r}")
        return [(s.get(s.circles[q["circle"]][0]), s.r(q["circle"]))]
    return chain(s, q["outer"])


def _in_order(s, names):
    """the outline's segments beginning with the first one named, so that side k can face side k of another outline"""
    segs = chain(s, names)
    want = [s.get(p) for p in (s.lines[names[0]] if names[0] in s.lines else s.arcs[names[0]][1:])]
    ends = lambda g: (g[1], g[2]) if g[0] == "line" else (g[5], g[6])
    near = lambda p, q: abs(p[0] - q[0]) + abs(p[1] - q[1]) < 1e-9
    k = next(i for i, g in enumerate(segs) if all(any(near(p, q) for q in want) for p in ends(g)))
    return segs[k:] + segs[:k]


def leaned_by_side(s, f, h, deg):
    """an extrude whose sides lean by their own angles: {"*": the rest, side name: degrees}"""
    names = list(f.get("outer") or [])
    odd = sorted(set(deg) - set(names) - {"*"})
    if odd or not names:
        raise ExtError(f"draft_deg by side needs an outline and names its sides: {odd} are not in it")
    segs = chain(s, names)
    if len(segs) != len(names):
        raise ExtError("draft_deg by side: the outline does not have one piece for each name")
    mid = lambda n: _middle(s, n)
    return sweep_ext.leaned(segs, h, [deg.get(min(names, key=lambda n: abs(mid(n)[0] - m[0]) + abs(mid(n)[1] - m[1])), deg.get("*", 0.0)) for m in map(_mid, segs)])


def _mid(g):
    from math import cos, sin
    return ((g[1][0] + g[2][0]) / 2, (g[1][1] + g[2][1]) / 2) if g[0] == "line" else (g[1][0] + g[2] * cos(g[3] + g[4] / 2), g[1][1] + g[2] * sin(g[3] + g[4] / 2))


def _middle(s, n):
    from math import cos, radians, sin
    if n in s.lines:
        (a, b), (c, d) = (s.get(p) for p in s.lines[n])
        return (a + c) / 2, (b + d) / 2
    c, r, a0, a1 = s.arc_geom(n)
    w = radians(a0 + ((a1 - a0) % 360.0) / 2)
    return c[0] + r * cos(w), c[1] + r * sin(w)


def run(f, a, solid, sk, made, names, snaps):
    """("tool", solid, closed-form volume) for what is then added or cut, or ("body", new body, history fields)"""
    t = f["type"]
    if t == "loft":
        secs = []
        for q in f.get("sections") or []:
            s, pl = sk(q)
            secs.append((pl, _in_order(s, q["outer"]) if "outer" in q and "circle" not in q else _outline(s, q, "a loft section")))
        return ("tool", *sweep_ext.smooth(secs, f.get("tangent", ()), a.num("pull") if "pull" in f else 1.0))
    if t == "sweep":
        s, pl = sk(f)
        p = f.get("path")
        if isinstance(p, dict) and set(p) == {"points"} and isinstance(p["points"], list):
            way = sweep_ext.path_points([a._row(r, "path", 4 if isinstance(r, (list, tuple)) and len(r) == 4 else 3) for r in p["points"]])
        elif isinstance(p, dict) and set(p) == {"sketch", "along"} and p["along"]:
            way = sweep_ext.path_sketch(*sk(p), list(p["along"]))
        else:
            a.fail("path is {'sketch', 'along': [lines and arcs]} or {'points': [[x, y, z] or [x, y, z, bend radius], ...]}")
        return ("tool", *sweep_ext.swept(_outline(s, f, "sweep"), pl, way, f.get("corner")))
    if t == "fold":
        from . import fold
        words = {"id", "type", "dir", "bend", "line_at", "hem", "note", "allow_near_bend"}
        val = lambda k, v: v if k in words or isinstance(v, bool) else {q: val(q, w) for q, w in v.items()} if isinstance(v, dict) else [val(k, w) for w in v] if isinstance(v, (list, tuple)) else a._row([v], f"fold {k}", 1)[0]
        return ("tool", *fold.body({k: val(k, f[k]) for k in KEYS["fold"] if k in f}, names.setdefault(f["id"], {}).setdefault("not_checked", [])))
    if solid is None:
        a.fail(f"no body to {t}")
    num = lambda v: a._row([v], t, 1)[0]
    face = lambda q: skin_ext.named_faces(solid, {**q, "offset": num(q["offset"])} if isinstance(q, dict) and "offset" in q else q, made, names)
    if t == "shell":
        if not isinstance(f.get("open"), (list, tuple)):
            a.fail("open must list the faces to leave out ([] for a closed hollow)")
        walls = []
        for w in f.get("walls", []):
            if not isinstance(w, dict) or set(w) != {"face", "t"}:
                a.fail(f"walls: each is {{'face': face, 't': mm}}, got {w!r}")
            walls.append((face(w["face"]), num(w["t"])))
        return ("body", *skin_ext.shell(solid, a.num("t", positive=True), [x for q in f["open"] for x in face(q)], walls))
    if t == "draft":
        n = f.get("neutral")
        if not isinstance(n, dict) or set(n) != {"normal", "offset"}:
            a.fail("neutral is {'normal': direction, 'offset': mm}")
        if not isinstance(f.get("faces"), (list, tuple)) or not f["faces"]:
            a.fail("faces must list at least one face")
        N = skin_ext.direction(n["normal"], "neutral normal")
        return ("body", *skin_ext.draft(solid, [x for q in f["faces"] for x in face(q)], a.num("deg"), (N, num(n["offset"])), skin_ext.direction(f["pull"], "pull") if "pull" in f else N))
    if t == "fillet_rest":
        return ("body", *rounds_ext.fillet_rest(solid, f, a.num("r", positive=True), made, names, num))
    return ("body", *groups_ext.repeat(solid, f, a, snaps))
