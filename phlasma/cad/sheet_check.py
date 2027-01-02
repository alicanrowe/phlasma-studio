"""Can the part be made from its drawing alone? Reads the finished SVG back, as someone in a workshop would, and asks of every face of the solid
whether the sizes printed there fix it: a flat face by a chain of sizes from the rest of the part, a sloped one by two places on it, a hole by its note
and the place of its middle, a rounded corner by its radius and what it touches.

`missing` names what can't be found; an empty list means the sheet is complete. Every number is read from the printed text and compared with the solid, so a
size that was lost, moved or misprinted counts as missing. A free-form face has no size a sheet could give: it needs the sheet's own note that sends the reader
to the STEP file."""
import html
import math
import re

import numpy as np

NEAR = 0.02          # mm: two places this close are the same place (sizes are printed to 0.01)
AXES = "xyz"
NUM = r"\d+(?:\.\d+)?"


# ---------------------------------------------------------------- the sheet
def read(svg):
    """what a finished sheet says, from the file"""
    notes = {}
    for m in re.finditer(r"<text ([^>]*)>([^<]*)</text>", svg):
        at = dict(re.findall(r'data-([\w-]+)="([^"]*)"', m[1]))
        if at:
            t, tag = notes.setdefault(at.get("note") or f"_{len(notes)}", ([], {}))
            t.append(html.unescape(m[2]))
            tag.update({k: html.unescape(v) for k, v in at.items() if k != "note"})
    out = gather(("\n".join(t), tag) for t, tag in notes.values())
    out["wrong"] += [f"a sign the sheet can't print, in {t!r}" for t in blanks(svg)]
    return out


def blanks(svg):
    """every text of a finished sheet with a character its typefaces don't have"""
    from .sheet import unprintable
    return [t for w, t in ((m[1], html.unescape(m[2])) for m in re.finditer(r"<text ([^>]*)>([^<]*)</text>", svg)) if unprintable(t, "font-weight" in w)]


def gather(notes):
    """[(printed text, {what it stands on})] as {"sizes": [{axis, at: [places], dia, text}], "holes": [{axis, at: [points], text}], "arcs": [...], "bevels": [...],
    "rings": [centre], "free": is there a note that sends to the STEP file, "wrong": [texts whose number isn't the distance they stand on]}"""
    out = {"sizes": [], "holes": [], "arcs": [], "bevels": [], "rings": [], "free": False, "wrong": []}
    for t, n in notes:
        t = metric(t)
        if "size" in n:
            ax, *c = n["size"].split()
            c = [float(x) for x in c]
            if _says(t, c):
                out["sizes"].append({"axis": AXES.index(ax), "at": c, "dia": "\u00d8" in t or bool(re.match(r"\(?(M|Tr)\d", t)), "text": t})
            else:
                out["wrong"].append(t)
        if "also" in n:          # "2\u00d7 5": the second place the same view shows that thickness
            ax, *c = n["also"].split()
            c = [float(x) for x in c]
            if _says(t, c) and ("sheet" in n or re.match(r"2\u00d7 ", t)):          # a bent sheet has one thickness and says it once
                out["sizes"].append({"axis": AXES.index(ax), "at": c, "dia": False, "text": t})
            else:
                out["wrong"].append(t)
        if "row" in n:          # a line of the hole table: places from the corner marked 0
            ax, zero, *c = n["row"].split()
            zero, c = float(zero), [float(x) for x in c]
            got = _row(t)
            if len(got) == len(c) and all(abs(abs(a - zero) - b) < NEAR for a, b in zip(c, got)):
                out["sizes"].append({"axis": AXES.index(ax), "at": [zero, *c], "dia": False, "text": t})
            else:
                out["wrong"].append(t)
        for k in ("holes", "arcs", "bevels"):
            if k in n:
                P = [[float(x) for x in q.split()] for q in n[k].split(";")]
                out[k].append({"axis": P[0], "at": P[1:], "text": t, **({"sheet": float(n["sheet"])} if k == "arcs" and "sheet" in n else {})})
        m = re.search(rf"equally spaced on \u00d8({NUM})", t)
        if "ring" in n and m:
            c = [float(x) for x in n["ring"].split()]
            if abs(float(m[1]) - c[3]) < NEAR:
                out["rings"].append(c[:3])
        out["free"] |= "free" in n and "STEP" in t
    for a in out["arcs"]:          # a bend names its inside radius: the outside is that and the thickness, when the sheet says the thickness
        if "sheet" in a and any(len(q["at"]) == 2 and abs(abs(q["at"][1] - q["at"][0]) - a["sheet"]) < NEAR for q in out["sizes"]):
            a["text"] += "".join(f" R{float(x) + a['sheet']:.3f}" for x in re.findall(rf"R({NUM})", a["text"]))
    return out


def metric(text):
    """a note of a sheet in inches, "4\u00d7 \u00d80.375 [9.53] through", as the millimetres in its brackets say it. An inch figure that is not its millimetres over 25.4 stays as it
    is printed, so that it counts as wrong"""
    def one(m):
        a, b = float(m[1]), float(m[2])
        return m[2] if abs(a * 25.4 - b) < 0.0125 + 0.006 else m[0]          # half of the last place of either
    return re.sub(rf"({NUM})\s\[({NUM})\]", one, re.sub(rf"(?:\d+ )?\d+/\d+ \(({NUM})\)(?= \[)", r"\1", text))          # a wooden part's "5 1/2 (5.5) [139.7]" says its fraction first


def tag(axis, points):
    """a direction and places, as a note carries them"""
    return ";".join(" ".join(f"{float(c) + 0.0:.3f}" for c in p) for p in (axis, *points))


def _row(text):
    """the places a line of the hole table names: "20, 60" or "20, then 3 \u00d7 40 = 120" """
    t = " ".join(text.split())
    m = re.fullmatch(rf"({NUM}), then (\d+) \u00d7 ({NUM}) = {NUM}", t)
    return [float(m[1]) + i * float(m[3]) for i in range(int(m[2]) + 1)] if m else [float(x) for x in re.findall(NUM, t)]


def _says(text, c):
    """does the printed size give these places? "40", "\u00d824", "(60 throat)", "15 \u00d7 20 = 300" """
    d = np.abs(np.diff(c))
    m = re.search(rf"(\d+) \u00d7 ({NUM}) = ({NUM})", text)
    if m:
        return len(d) == int(m[1]) and bool((np.abs(d - float(m[2])) < NEAR).all()) and abs(d.sum() - float(m[3])) < NEAR
    if re.match(r"\(?(M|Tr)\d", text):          # a thread stands on its own diameter, or on the drill's
        return len(d) == 1
    m = re.search(NUM, re.sub(r"^2\u00d7 ", "", text))
    return bool(m) and len(d) == 1 and abs(d[0] - float(m[0])) < NEAR


# ---------------------------------------------------------------- the solid
def faces(shape):
    """every face as the numbers that fix it, with its neighbours"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    xyz = lambda p: np.array([p.X(), p.Y(), p.Z()])
    out, meets = [], {}
    for i, face in enumerate(shape.faces()):
        s = BRepAdaptor_Surface(face.wrapped, True)
        kind = str(s.GetType()).rsplit("_", 1)[-1].upper()
        q = {"kind": kind, "near": set(), "pts": [np.array([v.X, v.Y, v.Z]) for v in face.vertices()]}
        for e in face.edges():
            meets.setdefault(e, set()).add(i)
        if kind == "PLANE":
            q["n"], q["p"] = xyz(s.Plane().Axis().Direction()), xyz(s.Plane().Location())
        elif kind == "CYLINDER":
            c = s.Cylinder()
            q.update(n=xyz(c.Axis().Direction()), p=xyz(c.Location()), r=c.Radius(), turn=s.LastUParameter() - s.FirstUParameter())
            q["ends"] = sorted(float(xyz(s.Value(s.FirstUParameter(), v)) @ q["n"]) for v in (s.FirstVParameter(), s.LastVParameter()))
            m = face.position_at(0.5, 0.5)
            w, m = face.normal_at(m), np.array([m.X, m.Y, m.Z])
            q["out"] = float((m - q["p"]) @ np.array([w.X, w.Y, w.Z])) > 0          # a boss, not a hole
            q["mid"] = xyz(s.Value((s.FirstUParameter() + s.LastUParameter()) / 2, (s.FirstVParameter() + s.LastVParameter()) / 2))
        elif kind == "CONE":
            c = s.Cone()
            q.update(n=xyz(c.Axis().Direction()), p=xyz(c.Location()), rims=[])
            for v in (s.FirstVParameter(), s.LastVParameter()):
                w = xyz(s.Value(s.FirstUParameter(), v))
                a = float((w - q["p"]) @ q["n"])
                q["rims"].append((q["p"] + a * q["n"], float(np.linalg.norm(w - q["p"] - a * q["n"]))))
        elif kind == "TORUS":
            c = s.Torus()
            q.update(n=xyz(c.Axis().Direction()), p=xyz(c.Location()), r=c.MinorRadius(), R=c.MajorRadius())
        elif kind == "SPHERE":
            c = s.Sphere()
            q.update(p=xyz(c.Location()), r=c.Radius())
        if kind in ("TORUS", "SPHERE"):
            q["ring"] = [xyz(s.Value(s.FirstUParameter() + (s.LastUParameter() - s.FirstUParameter()) * i / 24, (s.FirstVParameter() + s.LastVParameter()) / 2)) for i in range(25)]
        out.append(q)
    for js in meets.values():
        for a in js:
            out[a]["near"] |= js - {a}
    return out


def _along(n):
    """0, 1 or 2 when a direction is the x, y or z axis, else None"""
    k = int(np.argmax(np.abs(n)))
    return k if abs(n[k]) > 0.99999 else None


class Known:
    """which places along x, y and z the sizes tie together"""

    def __init__(self, sizes):
        self.g = [[], [], []]
        for s in sizes:
            self.tie(s["axis"], s["at"])

    def tie(self, k, places):
        """these places hang together"""
        mine, rest = set(), []
        new = [float(x) for x in places]
        for group in self.g[k]:
            if any(abs(a - b) < NEAR for a in group for b in new):
                mine |= set(group)
            else:
                rest.append(group)
        self.g[k] = [*rest, sorted(mine | set(new))]

    def base(self, k):
        return max(self.g[k], key=len, default=[])

    def has(self, k, c):
        return any(abs(c - b) < NEAR for b in self.base(k))


def _printed(text, d):
    """is this diameter printed in the note: as \u00d8d, as the thread whose drill it is, or as the thread itself?"""
    from .deliver import drills
    if any(abs(float(x) - d) < NEAR for x in re.findall(rf"\u00d8({NUM})", text)):
        return True
    return any(abs(d - q) < 0.1 for m in re.findall(rf"\bM({NUM})", text) for q in (*drills(float(m)), float(m))) or any(abs(d - q) < 0.1 for m, p in re.findall(rf"\bTr({NUM}) \u00d7 ({NUM})", text) for q in (float(m), float(m) - float(p)))


def missing(shape, said, fs=None):
    """[{"what": in plain words, "at": point, "need": [(axis, place)]}] for every face the sheet doesn't fix. said: from `read`, or the same from a plan"""
    fs = fs or faces(shape)
    K, wide = Known(said["sizes"]), set()          # wide: the round faces whose diameter stands on the sheet as a size
    on = lambda p, a, c: float(np.linalg.norm(np.cross(np.asarray(p) - c, a))) < NEAR          # is p on the line through c along a?
    cross = lambda n: [k for k in range(3) if k != _along(n)]
    every = lambda key, f: [q for q in said[key] if abs(abs(float(np.dot(q["axis"][:3], f["n"]))) - 1) < 1e-4 and any(on(p[:3], f["n"], f["p"]) for p in q["at"])]
    listed = lambda key, f: next(iter(every(key, f)), None)
    for s in said["sizes"]:          # a diameter also says where the middle is, and it is as wide the other way
        if s["dia"] and len(s["at"]) == 2:
            c, r = sum(s["at"]) / 2, abs(s["at"][1] - s["at"][0]) / 2
            K.tie(s["axis"], [*s["at"], c])
            for f in fs:
                if f["kind"] in ("CYLINDER", "CONE") and _along(f["n"]) not in (None, s["axis"]) and abs(f["p"][s["axis"]] - c) < NEAR and (any(abs(q - r) < NEAR for q in ([f["r"]] if "r" in f else [w[1] for w in f["rims"]])) or "M" in s["text"] or "Tr" in s["text"]):
                    o = next(k for k in cross(f["n"]) if k != s["axis"])
                    K.tie(o, [f["p"][o] - r, f["p"][o], f["p"][o] + r])
                    wide.add(id(f))
    for c in said["rings"]:
        for h in said["holes"] + said["arcs"]:
            if "equally spaced" in h["text"]:
                k = _along(np.array(h["axis"][:3]))
                if k is not None and all(K.has(j, c[j]) for j in range(3) if j != k):
                    for p in h["at"]:
                        for j in range(3):
                            if j != k:
                                K.tie(j, [c[j], p[j]])
    said["known"] = K
    done = [False] * len(fs)

    def points(f):
        return sum(all(K.has(j, p[j]) for j in cross(f["n"])) for p in _apart(f["pts"], f["n"]))

    def touch(f, among=("PLANE", "CYLINDER")):
        """how many known neighbours it runs into without a corner"""
        n = 0
        for i in f["near"]:
            g = fs[i]
            if not done[i] or g["kind"] not in among:
                continue
            if g["kind"] == "PLANE" and f["kind"] == "CYLINDER":
                n += abs(float(g["n"] @ f["n"])) < 1e-4 and abs(abs(float((f["p"] - g["p"]) @ g["n"])) - f["r"]) < NEAR
            elif g["kind"] == "CYLINDER" and f["kind"] == "PLANE":
                n += abs(float(g["n"] @ f["n"])) < 1e-4 and abs(abs(float((g["p"] - f["p"]) @ f["n"])) - g["r"]) < NEAR
            elif g["kind"] == f["kind"] == "CYLINDER" and abs(float(g["n"] @ f["n"])) > 0.9999:
                d = float(np.linalg.norm(np.cross(f["p"] - g["p"], f["n"])))
                n += d > NEAR and min(abs(d - f["r"] - g["r"]), abs(d - abs(f["r"] - g["r"]))) < NEAR
        return n

    def fixed(f):
        kind = f["kind"]
        if kind == "PLANE":
            k = _along(f["n"])
            if k is not None:
                return K.has(k, f["p"][k]) or any(_bottom(f, fs[i], done[i], every) for i in f["near"])
            if (b := listed("bevels", {**f, "n": f["n"], "p": f["p"]})):
                return bool(re.search(rf"{NUM} \u00d7 {NUM}\u00b0", b["text"]))
            flat = next((j for j in range(3) if abs(f["n"][j]) < 1e-5), None)          # seen edge on along this axis
            if flat is None:
                return sum(all(K.has(j, p[j]) for j in range(3)) for p in _apart(f["pts"])) >= 3
            e = np.eye(3)[flat]
            return sum(all(K.has(j, p[j]) for j in range(3) if j != flat) for p in _apart(f["pts"], e)) + touch(f) >= 2
        if kind == "CYLINDER":
            k = _along(f["n"])
            if k is None:
                return said["free"]
            if any(re.search(rf"through|{NUM} deep|boss", h["text"]) and _printed(h["text"], 2 * f["r"]) for h in every("holes", f)):
                return all(K.has(j, f["p"][j]) for j in cross(f["n"]))
            r = id(f) in wide or any(abs(float(x) - f["r"]) < NEAR for a in every("arcs", f) for x in re.findall(rf"R({NUM})", a["text"]))
            got = sum(K.has(j, f["p"][j]) for j in cross(f["n"])) if r or f["turn"] < 6.2 else 0
            if id(f) in wide:
                return got == 2
            return got + touch(f) + (0 if f["turn"] > 6.2 else min(points(f), 2)) >= (2 if r else 3)
        if kind == "CONE":
            k = _along(f["n"])
            b = listed("bevels", f) or next((h for h in every("holes", f) if "countersink" in h["text"]), None)
            if b or k is None:
                return bool(b) or said["free"]
            return all(K.has(k, c[k]) and all(K.has(j, c[j]) and (r < NEAR or K.has(j, c[j] + r) or K.has(j, c[j] - r)) for j in cross(f["n"])) for c, r in f["rims"])
        if kind in ("TORUS", "SPHERE"):
            return said["free"] or any(abs(float(x) - f["r"]) < NEAR for a in said["arcs"] if any(np.linalg.norm(np.array(p[:3]) - f["p"]) < NEAR for p in a["at"]) for x in re.findall(rf"R({NUM})", a["text"]))
        return said["free"]
    again = True
    while again:
        again = False
        for i, f in enumerate(fs):
            if not done[i] and fixed(f):
                done[i] = again = True
    return [_tell(f, K) for i, f in enumerate(fs) if not done[i]]


def _bottom(f, h, known, every):
    """is this flat face the floor of a hole or a counterbore whose note says how deep it goes?"""
    if not known or h["kind"] != "CYLINDER" or h["turn"] < 6.2 or h["out"] or abs(float(h["n"] @ f["n"])) < 0.9999:
        return False
    deep = h["ends"][1] - h["ends"][0]
    return any(abs(float(x) - deep) < NEAR for q in every("holes", h) for x in re.findall(rf"({NUM})\]? (?:deep|of wood left)", q["text"]))


def _apart(pts, n=None):
    """the different points, seen along n when it is given"""
    out = []
    for p in pts:
        q = p if n is None else p - n * float(p @ n)
        if not any(np.linalg.norm(q - (o if n is None else o - n * float(o @ n))) < NEAR for o in out):
            out.append(p)
    return out


def _tell(f, K):
    """one unfixed face in words, and the places a size could still be given for"""
    mm = lambda v: f"{v:.2f}".rstrip("0").rstrip(".") if abs(v) > 0.004 else "0"
    k = _along(f["n"]) if "n" in f else None
    at = f.get("p", [0.0] * 3) if f["kind"] != "PLANE" else np.mean(f["pts"], 0) if f["pts"] else f["p"]
    need, kind = [], f["kind"]
    if kind == "PLANE" and k is not None:
        what, need = f"the flat face at {AXES[k]} = {mm(f['p'][k])}", [(k, float(f["p"][k]))]
    elif kind == "PLANE":
        what = "the sloped face from " + " to ".join(f"({', '.join(mm(c) for c in p)})" for p in (f["pts"][0], f["pts"][-1])) if f["pts"] else "a sloped face"
        need = [(j, float(p[j])) for p in _apart(f["pts"]) for j in range(3) if abs(f["n"][j]) > 1e-5 and not K.has(j, p[j])]
    elif kind == "CYLINDER":
        what = f"the {'round hole or boss' if f['turn'] > 6.2 else 'rounded wall'} of {'diameter ' + mm(2 * f['r']) if f['turn'] > 6.2 else 'radius ' + mm(f['r'])} about ({', '.join(mm(c) for c in f['p'])})"
        need = [(j, float(f["p"][j])) for j in range(3) if j != k and not K.has(j, f["p"][j])] if k is not None else []
    elif kind == "CONE":
        what = f"the cone from diameter {mm(2 * f['rims'][0][1])} to {mm(2 * f['rims'][1][1])}"
        need = [(k, float(c[k])) for c, _ in f["rims"] if k is not None and not K.has(k, c[k])]
    elif kind in ("TORUS", "SPHERE"):
        what = f"the rounded edge of radius {mm(f['r'])}"
    else:
        what = "a free-form face"
    return {"what": what, "kind": kind, "at": [float(x) for x in at], "need": need, "face": f}


def check(shape, svg_path):
    """-> {"faces", "fixed", "missing": [words], "wrong": [texts]} of a finished sheet on disk"""
    with open(svg_path, encoding="utf-8") as f:
        said = read(f.read())
    fs = faces(shape)
    gone = missing(shape, said, fs)
    return {"faces": len(fs), "fixed": len(fs) - len(gone), "missing": list(dict.fromkeys(g["what"] for g in gone)), "wrong": said["wrong"]}
