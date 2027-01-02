"""Facts -> spec: one frame per named part. A frame takes the facts it can turn into an interface, a size, a stated dimension or a load and marks them used; what it leaves behind is refused by parse.py.

Axes: Z up. A wall is at x < 0 and its interface looks along -x; a floor or table looks along -z; a ceiling along +z. Plates lie flat (normal z), x is the first size named."""
import math
import re

from .lexicon import BEARING_SOURCE, BEARINGS, NEMA, NEMA_SOURCE
from . import timber as TB
from .units import G0, LBF, SCREWS

AX = {"x": 0, "y": 1, "z": 2}
UV = {"x": ("y", "z"), "y": ("x", "z"), "z": ("x", "y")}
WOODS = ("oak", "white oak", "birch ply", "birch plywood", "plywood", "ply", "wood")
TIP = 12.0          # mm from the tip of an arm that ends in a lip to the middle of a load at its end: half of a 16 mm wide contact and 4 mm for the lip. MY CHOICE. Without a lip the load sits at the tip itself


def g(x):
    return f"{round(float(x), 6):.9g}"


def grid(pat):
    return [[round((i - (pat["nu"] - 1) / 2) * pat["d"], 6), round((j - (pat["nv"] - 1) / 2) * pat["d"], 6)] for i in range(pat["nu"]) for j in range(pat["nv"])]


def spacing(d, full=None, gaps=1, corner=0.0):
    """the distance between screws of size d when nobody gives one: 8 diameters, less when the stated size leaves no room for 2 diameters to each edge and for the `corner` of a bracket. MY CHOICE"""
    return round(min(8 * d, max(2.5 * d, math.floor((full - 4 * d - corner) / gaps) if corner else (full - 4 * d) / gaps)) if full else 8 * d, 3)


def corner(process, material=None, t=None):
    """what the other leg of a bracket takes of the leg on the wall: its thickness and the corner; bent from sheet, the bend with the clear 2.5 t + r a hole needs beside it (judge.py "hole to bend")"""
    from .synth._build import bend_least
    t = t or 3.0          # a common thickness for a small bracket, when it isn't said. MY CHOICE
    return (3.5 + 2 * bend_least({"material": material})) * t if process == "sheet" else t + max(3.0, t / 2) + 2.0


class Frame:
    def __init__(self, p):
        self.p, self.ifs, self.loads, self.size, self.dims, self.feats, self.limits = p, [], [], {}, [], [], {}
        self.reach = None

    # ---- small helpers
    def take(self, t, **k):
        f = next(iter(self.p.find(t, **k)), None)
        if f:
            f.used = True
        return f

    def dim(self, *names, of=(None,)):
        for f in self.p.find("dim"):
            if f.a in names and f.of in of:
                f.used = True
                return f
        return None

    def stated(self, what, f, of=None):
        d = {"what": what, "value": f["v"] if isinstance(f, dict) else f, "of": of}
        if isinstance(f, dict) and f.op in ("max", "min"):
            d["op"] = f.op
        self.dims.append(d)

    def set_size(self, axis, v, op="eq"):
        c = self.size.setdefault(axis, {})
        if op in c and abs(c[op] - v) > 1e-6:
            self.p.unsupported.append(f"two different sizes along {axis} ({g(c[op])} and {g(v)} mm)")
        c[op] = v

    def size_dim(self, axis, *names, of=(None,)):
        f = self.dim(*names, of=of)
        if f:
            self.set_size(axis, f["v"], f.op or "eq")
        return f

    def add(self, **k):
        self.ifs.append({key: v for key, v in k.items() if v is not None or key in ("screw",)})
        return self.ifs[-1]

    # ---- holes
    def screw(self, f, iid, default=None):
        """-> (keys of the interface for the hole itself, nominal diameter)"""
        p = self.p
        out = {}
        if f.get("csk"):
            out["countersunk"] = True
        if f.get("cbore"):
            out["counterbored"] = True
        if f.get("nominal"):
            m = min(SCREWS, key=lambda s: abs(s - f["nominal"]))
            if abs(m - f["nominal"]) < 0.02:
                f["screw"] = f"M{m:g}"
                p.assume(f"interfaces.{iid}.screw", f["screw"], f"a {g(f['nominal'])} mm screw is read as {f['screw']}")
                p.assume(f"context.{iid}_screw_mm", f["nominal"], "stated screw diameter")
            else:
                f["usc"] = str(f["nominal"] / 25.4)
                p.assume(f"context.{iid}_screw_mm", f["nominal"], "stated screw diameter")
        if f.get("usc"):
            u = f["usc"]
            m = re.match(r"#\s?(\d+)", u)
            inch = 0.060 + 0.013 * int(m[1]) if m else (lambda a: float(a.split("/")[0]) / float(a.split("/")[1]) if "/" in a else float(a))(re.match(r"[\d./]+", u)[0])          # ASME B1.1 / B18.6.1: numbered screws have a major diameter of 0.060 + 0.013 n inch
            if f["tap"]:
                p.unsupported.append(f"inch thread {u} (only metric threads are in the screw table)")
            if abs(inch - 0.25) < 1e-6:
                d, why = 0.281 * 25.4, "1/4 in screw: 0.281 in (9/32 drill), ASME B18.2.8 normal fit as quoted at eng-tips.com/threads/523458"
            elif m and "#" + m[1] in TB.BITS:
                d, why = TB.HOLES["#" + m[1]], f"{u} screw, {inch:.3f} in across: its hole is drilled with a {TB.BITS['#' + m[1]]} in bit, MY CHOICE"
            else:
                d, why = inch * 25.4 * 1.1, f"{u} screw, {inch:.3f} in across: its hole is a tenth wider, MY CHOICE"
            d = round(d, 3 if m else 2)
            p.assume(f"interfaces.{iid}.d_mm", d, why)
            p.assume(f"context.{iid}_screw", f"{u}", "inch screw, its hole is a plain hole in the spec")
            return {**out, "hole": "plain", "d_mm": d, "screw": None}, inch * 25.4
        if f.get("screw"):
            size = float(f["screw"][1:])
            if size not in SCREWS:
                p.unsupported.append(f"screw {f['screw']} (not an ISO size)")
            if f.get("d"):
                out.update(hole="plain", d_mm=f["d"], screw=None)
                p.assume(f"context.{iid}_screw", f["screw"], "the stated hole diameter is used for this screw")
                return out, size
            return {**out, "screw": f["screw"], "hole": "tapped" if f["tap"] else "clearance"}, size
        if f.get("d"):
            if f["tap"]:
                p.unsupported.append(f"tapped hole {g(f['d'])} mm without a thread size")
            return {**out, "hole": "plain", "d_mm": f["d"], "screw": None}, f["d"]
        if default is None:
            p.ask(f"interfaces.{iid}.screw", "What screw size or hole diameter?")
            return {**out, "hole": "clearance", "screw": "M5"}, 5.0
        p.assume(f"interfaces.{iid}.screw", default, f"no screw size stated: {default} is MY CHOICE" + ("" if default == "M5" or not any(x["word"].lower() in WOODS for x in p.find("material")) else ", the smallest whose washer spreads the pull of this load enough for wood"))
        return {**out, "screw": default, "hole": "tapped" if f["tap"] else "clearance"}, float(default[1:])

    def bolts(self, f, iid, role, normal, at, host=None, bcd=None, direction=None, default=None):
        """one hole group -> bolt_pattern. host = (size along u, size along v) when the plate is known, bcd = (outer, inner) diameters of a round part"""
        p = self.p
        f.used = True
        hole, nom = self.screw(f, iid, default)
        pat, n = f.get("pat"), f.get("n")
        key = f"interfaces.{iid}"
        k = {"id": iid, "role": role, "kind": "bolt_pattern", "normal": normal, "at": at, **hole}
        if f.get("depth") and pat and pat["k"] == "grid" and hole["hole"] == "plain":          # blind round pockets in a grid
            for i, (x, y) in enumerate(grid(pat)):
                self.add(id=f"{iid}{i + 1}", role="mate", kind="cavity", normal="+z", at=[x, y, None], d_mm=hole["d_mm"], depth_mm=f["depth"])
                p.assume(f"interfaces.{iid}{i + 1}.at", [x, y], "the grid is centred on the part")
                if f.get("held"):
                    p.assume(f"interfaces.{iid}{i + 1}.d_mm", hole["d_mm"], f"what it holds is {g(f['held'])} mm across; 0.5 mm clearance, MY CHOICE")
            if f.get("held"):
                p.assume("context.held_mm", f["held"], "stated diameter of what the pockets hold")
            if n != pat["nu"] * pat["nv"]:
                p.unsupported.append(f"{n} holes in a {pat['nu']} x {pat['nv']} grid")
            p.assume("context.grid", [pat["nu"], pat["nv"], pat["d"]], "rows, columns and pitch of the pocket grid")
            return None
        if f.get("depth"):
            p.unsupported.append(f"threaded hole depth {g(f['depth'])} mm")
        if n is None and pat and pat["k"] == "grid":
            n = pat["nu"] * pat["nv"]
            p.derive(key + ".count", n, f"{pat['nu']}*{pat['nv']}", "holes in the grid")
        if n is None:
            if f.get("corners") or pat and pat["k"] == "rect":
                n = 4
                p.assume(key + ".count", 4, "a rectangular pattern has four holes")
            elif f.get("ends"):
                n = 2
                p.assume(key + ".count", 2, "one at each end")
            elif pat and pat["k"] == "pair" or default:
                n = 2
                p.assume(key + ".count", 2, "the number of screws is not stated: two, MY CHOICE")
            else:
                p.ask(key + ".count", "How many holes?")
                n = 1
        elif f.get("corners") == "each" and n == 1:
            n = 4
            p.assume(key + ".count", 4, "one in each corner")
        elif f.get("corners") == "the" and n == 1:
            p.unsupported.append("one hole in one corner (say from which edges)")
        elif f.get("ends") and n == 1:
            n = 2
            p.assume(key + ".count", 2, "one at each end")
        k["count"] = n
        u, v = UV[normal[1]]
        if pat and pat["k"] == "grid":
            pts = grid(pat)
            if n != len(pts):
                p.unsupported.append(f"{n} holes in a {pat['nu']} x {pat['nv']} grid")
            k.update(layout="points", points=pts, count=len(pts))
            p.assume(key + ".points", pts, "the grid is centred on the part")
            p.assume("context.grid", [pat["nu"], pat["nv"], pat["d"]], "rows, columns and pitch of the hole grid")
        elif pat and pat["k"] == "bcd":
            k.update(layout="circle", bcd_mm=pat["d"])
        elif pat and pat["k"] == "rect":
            if n != 4:
                p.unsupported.append(f"{n} holes on a {g(pat['a'])} x {g(pat['b'])} pattern (a rectangular pattern has 4)")
                k["count"] = 4
            a, b = pat["a"], pat["b"]
            k.update(layout="rect", dx=a, dy=b)
        elif pat and n == 4 and not f.get("line"):
            k.update(layout="rect", dx=pat["d"], dy=pat["d"])
            p.assume(key + ".layout", "rect", "four holes with one spacing are read as a square")
        elif pat and n == 3 and f.get("shape") == "ring":
            p.unsupported.append("three holes in a ring by spacing (give the bolt circle)")
        elif pat and n > 1:
            o = pat.get("o") or (f.get("line") if f.get("line") in ("h", "v") else None)
            way = {"h": "dx", "v": "dy"}.get(o) or direction or ("dx" if not host or host[0] is None or host[1] is None or host[0] >= host[1] else "dy")
            k.update(layout="line", **{way: pat["d"]})
            if not o:
                p.assume(key + ".layout", f"line along {u if way == 'dx' else v}", "the direction of the row is not stated: " + ("one above the other carries the overhang better" if way == "dy" and normal[1] != "z" else "along the longer side or across the part") + ", MY CHOICE")
        elif n == 1:
            k["layout"] = "single"
        elif bcd and bcd[0]:
            mid = round((bcd[0] + (bcd[1] or 0)) / 2, 3)
            k.update(layout="circle", bcd_mm=mid)
            p.assume(key + ".bcd_mm", mid, "bolt circle not stated: midway between bore and rim, MY CHOICE")
        elif host and all(host) and n in (2, 4):
            e = f.get("edge")
            f["edge_used"] = True
            inset = e[0] if e else round(2 * nom, 3)
            if not e:
                p.assume(f"{key}.edge", inset, "hole centres 2 screw diameters from the edges, MY CHOICE" + ("" if f.get("corners") or f.get("ends") else "; holes near the corners or ends because no spacing is stated"))
            elif e[1] not in (None, "side", "nearest", "near"):
                p.unsupported.append(f"holes measured from the {e[1]} edge only")
            d = [round(h - 2 * inset, 6) for h in host]
            if min(d if n == 4 else [max(d)]) <= 0:
                p.unsupported.append(f"holes {g(inset)} mm from the edges do not fit on {g(host[0])} x {g(host[1])} mm")
                d = [1.0, 1.0]
            if n == 4:
                k.update(layout="rect", dx=d[0], dy=d[1])
                p.derive(key + ".dx", d[0], f"{g(host[0])} - 2*{g(inset)}", "hole centres in from both edges")
                p.derive(key + ".dy", d[1], f"{g(host[1])} - 2*{g(inset)}", "hole centres in from both edges")
            else:
                w = {"h": 0, "v": 1}.get(f.get("line"), 0 if host[0] >= host[1] else 1)
                k.update(layout="line", **{("dx", "dy")[w]: d[w]})
                p.derive(key + (".dx", ".dy")[w], d[w], f"{g(host[w])} - 2*{g(inset)}", "hole centres in from both ends")
        elif n in (2, 3, 4):
            sq = n == 4
            way = {"h": "dx", "v": "dy"}.get(f.get("line")) or direction or "dx"

            def space(w):          # 8 diameters, less when the stated size leaves no room for 2 diameters to each edge
                full = self.size.get(u if w == "dx" else v, {})
                full = full.get("eq") or full.get("max")
                made, of = self.p.find("process"), self.p.find("material")
                t = next((x["v"] for x in self.p.find("dim") if x.a == "thickness"), next((x["value"] for x in self.dims if "thick" in x["what"]), None))
                return spacing(nom, full, 1 if sq else n - 1, corner(made[0]["v"] if made else None, of[0]["v"] if of else None, t) if self.p.frame in ("bracket", "hook") and w == "dy" and normal == "-x" else 0.0)
            k.update(layout="rect" if sq else "line", **({"dx": space("dx"), "dy": space("dy")} if sq else {way: space(way)}))
            for w in ("dx", "dy") if sq else (way,):
                p.assume(f"{key}.{w}", k[w], "hole spacing not stated: 8 screw diameters, or what the stated size leaves with 2 diameters to each edge, MY CHOICE")
        else:
            p.ask(key + ".spacing", f"Where do the {n} holes go (bolt circle or spacing)?")
            k.update(count=1, layout="single")
        if f.get("edge") and not f.get("edge_used"):
            f["edge_left"] = True
        if f.get("shape") == "square" and k["layout"] == "rect" and k.get("dx") != k.get("dy") or f.get("shape") in ("circle", "ring") and k["layout"] != "circle":
            p.unsupported.append(f"holes in a {f['shape']}")
        return self.add(**k)

    def edge_at(self, f, host):
        """a single hole `12 mm from the left edge` on a plate host = (X, Y) -> [x, y, None]"""
        e, off = f.get("edge"), [0, 0]
        if f.get("off"):
            v, w = f["off"]
            way = {"up": (1, 1), "above": (1, 1), "down": (1, -1), "below": (1, -1), "left": (0, -1), "right": (0, 1)}.get(w)
            if way is None:
                self.p.ask("hole.position", f"In which direction is the hole {g(v)} mm from the centre (left, right, up or down)?")
                return [0, 0, None]
            off[way[0]] = way[1] * v
            return [*off, None]
        if not e:
            return [0, 0, None]
        ax = {"left": (0, -1), "right": (0, 1), "top": (1, 1), "upper": (1, 1), "back": (1, 1), "bottom": (1, -1), "lower": (1, -1), "front": (1, -1)}.get(e[1])
        if ax is None and host[0] and host[1] and e[1] in ("short",):
            ax = (0 if host[0] >= host[1] else 1, 1)
        if ax is None or not host or not host[ax[0]]:
            self.p.ask("hole.position", f"From which edge is the hole {g(e[0])} mm?")
            return [0, 0, None]
        off[ax[0]] = round(ax[1] * (host[ax[0]] / 2 - e[0]), 6)
        self.p.derive(f"interfaces.{f['iid']}.at", off[ax[0]], f"{'-' if ax[1] < 0 else ''}({g(host[ax[0]])}/2 - {g(e[0])})", "measured from the plate's centre")
        return [*off, None]

    def bore(self, f, iid, role, normal, at, fit=None, **extra):
        f.used = True
        bare = f.get("own") and f["what"] in ("hole", "bore", "id") and not f.get("clears") and not f.get("pass_")          # "a 30 mm hole": the hole's own size and nothing about what goes in it, so no fit is made up
        want = f.get("fit") or ("plain" if bare else fit or "clearance")
        if not f.get("fit") and want in ("clearance", "H7") and f["what"] != "hole":
            self.p.assume(f"interfaces.{iid}.fit", want, f"fit not stated for the {f['what']}: {want}, MY CHOICE")
        if f.get("blind") or f.get("depth"):
            if not f.get("depth"):
                self.p.ask(f"interfaces.{iid}.depth_mm", f"How deep is the {g(f['d'])} mm blind hole?")
                return None
            return self.add(id=iid, role=role, kind="cavity", normal=normal, at=at, d_mm=f["d"], depth_mm=f["depth"])
        return self.add(id=iid, role=role, kind="bore", normal=normal, at=at, d_mm=f["d"], fit=want, **extra)

    # ---- loads
    def load(self, f, on, basis, axis=None, default="down", plain="straight down", count=1):
        """basis: word -> unit vector; a force without a direction takes `default`"""
        p, n = self.p, len(self.loads)
        f.used = True
        v, kind = f["v"], f["kind"]
        mult = 1
        if f.get("each") and count > 1:
            mult = count
        if kind == "P":
            self.loads.append({"on": on, "pressure_mpa": v})
            return
        if kind == "T":
            a = axis or "+z"
            vec = [0.0, 0.0, 0.0]
            vec[AX[a[1]]] = float(v)
            f["dirs"] = [d for d in f["dirs"] if d not in ("axial",)]
            if f["dirs"]:
                p.unsupported.append(f"direction of the moment ({', '.join(f['dirs'])})")
            self.loads.append({"on": on, "moment_nmm": vec})
            p.assume(f"loads.{n}.axis", a, "the moment turns about this axis, its sense is not stated")
            return
        F = v if kind == "F" else v / 1000 * G0
        if kind == "K":
            p.derive(f"loads.{n}.force_n", round(F * mult, 4), f"{g(v / 1000)}*9.80665" + (f"*{mult}" if mult > 1 else ""), "weight of the stated mass")
        elif mult > 1:
            p.derive(f"loads.{n}.force_n", round(F * mult, 4), f"{g(F)}*{mult}", "per screw or hole, all together")
        F = round(F * mult, 4)
        dirs = f.get("dirs") or []
        if "down" in dirs and len(dirs) > 1 and any(d in ("radial", "perp", "side") for d in dirs):
            dirs = [d for d in dirs if d not in ("radial", "perp")]
        if "down" in dirs and "away" in dirs and kind == "K":
            dirs = ["down"]
        multi = {"any": [("+x", (1, 0, 0)), ("-x", (-1, 0, 0)), ("+y", (0, 1, 0)), ("-y", (0, -1, 0)), ("+z", (0, 0, 1)), ("-z", (0, 0, -1))]}
        if "any" in dirs:
            for name, w in multi["any"]:
                self.loads.append({"on": on, "force_n": [F * c for c in w], "case": name})
            return
        both = "both" in dirs
        dirs = [d for d in dirs if d != "both"]
        if kind == "K" and not dirs:
            dirs = ["down"]
        if not dirs:
            dirs = [default]
            p.assume(f"loads.{n}.direction", default, f"the direction of {g(v)} N is not stated: {plain}")
        if len(dirs) > 1:
            p.unsupported.append(f"a load with two directions ({' and '.join(dirs)})")
        w = basis.get(dirs[0])
        if w and dirs[0] in ("side", "horizontal"):
            p.assume(f"loads.{n}.sideways", "along " + "xyz"[[abs(c) for c in w].index(1)], f"{dirs[0]}ways".replace("horizontalways", "horizontal") + " can mean two directions on this part")
        if w is None:
            p.unsupported.append(f"load direction {dirs[0]!r} on this part")
            w = (0, 0, -1)
        for s, case in ((1, "one way"), (-1, "other way")) if both else ((1, None),):
            self.loads.append({"on": on, "force_n": [float(s * F * c) for c in w], **({"case": case} if case else {})})

    def no_load(self):
        if not self.loads:
            self.p.assume("loads", None, "no load is stated, so strength and stiffness are not checked against one")

    def features(self):
        for f in self.p.find("feature"):
            f.used = True
            self.feats.append({"kind": f["kind"], "value_mm": f["v"], "of": None})
            if f["v"] is None and f["kind"] != "rib":
                self.p.assume(f"features.{len(self.feats) - 1}.value_mm", None, f"{f['kind']} size not stated: free")

    def outer(self, axes=("x", "y", "z")):
        """a plain `fits in A x B x C` envelope"""
        for b in self.p.find("box", op="max"):
            b.used = True
            for a, v in zip(axes, b["v"]):
                self.set_size(a, v, "max")

    def spec(self):
        return {"interfaces": self.ifs, "loads": self.loads, "size_mm": self.size, "stated_dims": self.dims, "features": self.feats, "limits": self.limits}


BASIS = {"down": (0, 0, -1), "up": (0, 0, 1), "side": (0, 1, 0), "horizontal": (0, 1, 0)}


def mount_of(fr, default):
    """-> (normal, outward unit vector, side)"""
    m = fr.p.find("mount")
    for x in m:
        x.used = True
    if not m:
        w = next((w for w in ("ceiling", "wall", "table", "bench", "floor") if re.search(rf"\b{w}\b", fr.p.head["word"])), None)
        m = [{"side": w if w in ("ceiling", "wall") else "floor", "word": w}] if w else m
    if not m:          # "80 mm above the table" also says what it stands on
        for x in fr.p.facts:
            if x["t"] == "dist" and (x["ref"] in ("wall", "table", "bench", "floor", "ground", "ceiling", "desk") or x["above"] or x["below"]):
                m = [{"side": "ceiling" if x["ref"] == "ceiling" or x["below"] else "wall" if x["ref"] == "wall" else "floor", "word": x["ref"]}]
    if any(x["side"] == "wall" for x in m):          # "the side of a machine ... on the machine side"
        up = {x["word"] for x in m if x["side"] == "wall"}
        m = [x for x in m if x["side"] == "wall" or x["word"] not in up]
    if fr.p.frame == "hook":          # a hook under a beam, not standing on it
        m = [{**x, "side": "ceiling"} if x["side"] == "floor" and x["word"] in ("beam", "joist", "girder", "rafter", "frame", "rail") else x for x in m]
    sides = {x["side"] for x in m}
    if len(sides) > 1:
        fr.p.unsupported.append("fixed to two different surfaces (" + ", ".join(sorted(x["word"] for x in m)) + ")")
    side = m[0]["side"] if m else default
    if not m:
        fr.p.assume("mount", side, f"what it is fixed to is not stated: a {side}")
    odd = next((x["word"] for x in m if x["word"] in ("machine", "extrusion", "post", "column", "beam", "frame", "rail", "profile", "cabinet", "box", "down", "joist", "girder", "rafter")), None)
    if odd and not any(x["side"] == side and x["word"] in ("wall", "ceiling", "floor", "table", "bench", "desk") for x in m):
        fr.p.assume("mount", side, f"fixed to the {odd}: read as a {side}" if odd != "down" else "bolted down: read as a floor")
    normal = {"wall": "-x", "floor": "-z", "ceiling": "+z"}[side]
    out = {"wall": (1, 0, 0), "floor": (0, 0, 1), "ceiling": (0, 0, -1)}[side]
    return normal, out, side


def fixed_group(fr):
    """the hole group that holds the part: the one named with a mount verb, else the first"""
    hs = fr.p.find("holes")
    if not hs:
        return None
    first = [h for h in hs if h.get("legs") in (None, False, "both", "wall", "vertical", "back", "one", "first", "base", "bottom", "lower")]
    return (first or hs)[0]


# ================================================================ frames
def split_boxes(p):
    """`50 mm OD x 12 mm wide` is a diameter and a width, not a rectangle"""
    for b in p.find("box", op="eq"):
        if b.names and {"od", "id", "diameter"} & set(b.names) and all(b.names):
            b.used = True
            for n, v in zip(b.names, b["v"]):
                f = type(b)("dim" if n != "id" else "bore", **({"a": n, "of": None, "op": "eq", "v": v} if n != "id" else {"d": v, "what": "id", "own": True}))
                f.at = set(b.at)
                p.facts.append(f)


def plate(fr, round_=False):
    p = fr.p
    split_boxes(p)
    if p.find("nema"):
        stated_face(fr)
    X = Y = None
    T = None
    for b in p.find("box", op="eq"):
        if b.inner or len(b["v"]) > 3 or X or b.of == "arm":
            continue
        b.used = True
        v, names = list(b["v"]), b.names
        if names and any(names):
            by = {n: x for n, x in zip(names, v) if n}
            rest = [x for n, x in zip(names, v) if not n]
            T = by.get("thickness") or (by.get("depth") or by.get("height")) if len(v) == 3 else by.get("thickness")
            X = by.get("length") or by.get("width") or (rest.pop(0) if rest else by.get("height"))
            Y = next((x for n, x in zip(names, v) if x not in (X, T) or v.count(x) > 1), None) if len(v) >= 2 else None
        else:
            X, Y = v[0], v[1]
            T = v[2] if len(v) == 3 else None
    if p.frame == "plate" and X and T and T > min(X, Y):          # 6 x 100 x 60: the thinnest number is the thickness
        v = sorted([X, Y, T])
        T, (X, Y) = v[0], [x for x in (X, Y, T) if x != v[0]][:2] if [X, Y, T].count(v[0]) == 1 else (v[2], v[1])
    od = fr.dim("od", "diameter") or (fr.dim("radius", "width") if round_ else None)          # a round plate 120 mm across
    if od:
        D = od["v"] * (2 if od.a == "radius" else 1)
        if od.a == "radius":
            p.derive("size_mm", D, f"2*{g(od['v'])}", "diameter from the radius")
            p.derive("stated_dims.0.value", D, f"2*{g(od['v'])}", "diameter from the radius")
        X = Y = D
        fr.stated("outer_diameter", D)
        if not round_:
            round_ = True
    if X:
        fr.set_size("x", X)
        fr.set_size("y", Y)
    else:
        l, w = fr.dim("length"), fr.dim("width")
        if l is None and w and p.find("dim", a="thickness"):          # an upright plate: 200 tall, 100 wide, 5 thick
            l = fr.dim("height")
        for a, f in (("x", l), ("y", w)):
            if f:
                fr.set_size(a, f["v"], f.op)
        X, Y = (l["v"] if l and l.op == "eq" else None), (w["v"] if w and w.op == "eq" else None)
    if T:
        fr.set_size("z", T)
    else:
        t = fr.dim("thickness", of=(None, "plate")) or fr.dim("height", "depth", *(("length", "width") if round_ else ()))
        if t:
            fr.set_size("z", t["v"], t.op)
    fr.outer()
    host = (X, Y) if X and Y else None
    m = [x for x in p.find("mount")]
    for x in m:
        x.used = True
    groups = p.find("holes")
    nema = fr.take("nema")
    if nema and nema.get("pilot"):
        nema["pilot"].used = True
    bores = p.find("bore")
    inner = None
    for b in bores:
        if b["d"] and (b.get("center") or len(bores) == 1):
            inner = b["d"]
    rnd = (X, inner) if round_ and X else None
    main = fixed_group(fr)
    for i, h in enumerate(sorted(groups, key=lambda h: h is not main)):
        iid = "mount" if h is main else f"holes{i + 1}"
        h["iid"] = iid
        single = (h.get("n") or (1 if not h.get("pat") and not h.get("corners") and not rnd and h.get("center") else None)) == 1 and not h.get("ends") and not h.get("corners")
        at = [0, 0, 0] if h is main else [0, 0, None]
        if single and h.get("edge"):
            if h is main:
                p.unsupported.append(f"a single fixing hole {g(h['edge'][0])} mm from an edge") if not host else None
            at = fr.edge_at(h, host)
            h["edge_used"] = True
        role = "fixed" if h is main else "mate"
        if h is main and at != [0, 0, 0]:
            role = "mate"
        fr.bolts(h, iid, role, "-z" if h is main else "+z", at, host=host if not rnd else None, bcd=rnd)
        if h is not main and not h.get("edge") and not h.get("center"):
            p.assume(f"interfaces.{iid}.at", "centred", "position not stated: centred on the other holes")
    if nema:
        face(fr, nema, "+z" if main else "-z", [0, 0, None] if main else [0, 0, 0], "mate" if main else "fixed")
    for i, b in enumerate(bores):
        b["iid"] = iid = "bore" if i == 0 else f"bore{i + 1}"
        at = fr.edge_at(b, host) if b.get("edge") or b.get("off") else [0, 0, None]
        if i and not b.get("edge") and not b.get("off"):
            p.ask(f"interfaces.{iid}.at", f"Where is the {g(b['d'])} mm hole?")
        if not b.get("edge") and not b.get("center") and not b.get("off") and not round_:
            p.assume(f"interfaces.{iid}.at", "centred", "position not stated: in the middle")
        fr.bore(b, iid, "mate", "+z", at, fit="clearance")
    b = fr.take("bearing")
    if b:
        flat_seat(fr, b)
    slots(fr)
    ld = p.find("load")
    if ld:
        on = None
        if len(fr.ifs) > 1 and main:
            on = fr.ifs[1]["id"]
        if on is None or any(f.get("on") in ("center", "middle", "top", "plate", "face", "top face") or f.get("spread") for f in ld):
            fr.add(id="load", role="load", kind="pad", normal="+z", at=[0, 0, None])
            on = "load"
            p.assume("interfaces.load.at", "centred", "the load acts in the middle of the top face")
        if not any(f["role"] == "fixed" for f in fr.ifs):
            p.ask("mount", "What holds the plate (which screws, where)?")
        for f in ld:
            f["reach"] = f.get("reach") if f.get("reach") and False else f.get("reach")
            if f.get("reach"):
                continue
            fr.load(f, on, {**BASIS, "away": (0, 0, 1), "into": (0, 0, -1), "axial": (0, 0, -1), "radial": (1, 0, 0), "horizontal": (1, 0, 0), "side": (1, 0, 0), "tension": (1, 0, 0), "compression": (-1, 0, 0)})
            if f.get("on") or f.get("tip"):
                f["placed"] = True
    if not fr.size.get("x") and not any(f["kind"] == "bolt_pattern" and f["layout"] != "single" or f["kind"] == "cavity" and len(fr.ifs) > 3 for f in fr.ifs):
        p.ask("size", "How big is the plate (length x width x thickness)?")
    elif not fr.size.get("z") and p.frame in ("disc", "flange", "block", "plate") and not fr.loads:
        p.ask("thickness", "How thick is it?")


def face(fr, nema, normal, at, role):
    """a NEMA motor face: pilot bore and four screws"""
    p, n = fr.p, nema["size"]
    d = NEMA.get(n)
    if not d:
        p.unsupported.append(f"NEMA {n} (motor faces known here: {', '.join(map(str, NEMA))})")
        return
    why = f"NEMA {n} face: {NEMA_SOURCE}"
    fr.add(id="motor", role=role, kind="bolt_pattern", normal=normal, at=at, screw=d["screw"], hole="clearance", count=4, layout="rect", dx=d["square"], dy=d["square"])
    own = nema.get("pilot")
    if own:
        own.used = True
        fr.add(id="pilot", role="mate", kind="bore", normal=normal, at=[*at], d_mm=own["d"], fit="plain")
    else:
        fr.add(id="pilot", role="mate", kind="bore", normal=normal, at=[*at], d_mm=d["pilot"], fit="clearance")
    for k, v in (("motor.screw", d["screw"]), ("motor.count", 4), ("motor.dx", d["square"]), ("motor.dy", d["square"]), ("pilot.d_mm", None if own else d["pilot"])):
        if v is not None:
            p.assume(f"interfaces.{k}", v, why)


def flat_seat(fr, b):
    """a bearing pressed into a pocket from the top face"""
    p, d = fr.p, BEARINGS.get(b["code"])
    od, w = b.get("od") or d and d[1], b.get("w") or d and d[2]
    if not od:
        p.ask("bearing", f"What are the outside diameter and width of bearing {b['code']}?")
        return
    if d and (abs(od - d[1]) > 0.01 or abs(w - d[2]) > 0.01):
        p.unsupported.append(f"a {b['code']} bearing is {d[1]} x {d[2]} mm, not {g(od)} x {g(w)} mm")
    fr.add(id="seat", role="mate", kind="cavity", normal="+z", at=[0, 0, None], d_mm=float(od), depth_mm=float(w))
    p.assume("context.bearing", b["code"], f"seat for a {b['code']} bearing; the spec has no fit for a blind seat, so the press fit is not applied")
    if not b.get("od"):
        p.assume("interfaces.seat.d_mm", float(od), BEARING_SOURCE)
        p.assume("interfaces.seat.depth_mm", float(w), BEARING_SOURCE)


def slots(fr):
    """slots and windows in a flat part: about the centre, slots spread evenly along y"""
    p = fr.p
    for i, w in enumerate(p.find("window")):
        w.used = True
        if i:
            p.ask("window", "Where do the windows go?")
            break
        t = fr.size.get("z", {}).get("eq") if p.frame in ("plate", "disc", "flange", "motor") else None
        if t is None and not w.get("depth"):
            p.ask("plate_thickness", "How thick is the plate with the rectangular opening?")
            break
        deep = w.get("depth")
        fr.add(id="pocket" if deep else "window", role="mate", kind="cavity", normal="+z", at=[0, 0, None], w_mm=w["a"], l_mm=w["b"], depth_mm=deep or t)
        if deep:
            if not w.get("center"):
                p.assume("interfaces.pocket.at", "centred", "position not stated: in the middle")
            continue
        p.assume("interfaces.window.depth_mm", t, "a rectangular opening is a pocket as deep as the plate is thick")
        if not w.get("center"):
            p.assume("interfaces.window.at", "centred", "position not stated: in the middle")
    for s in p.find("slot"):
        s.used = True
        pitch = 0
        if s.get("pat"):          # on a circle: the middle of each slot stands on it
            D, n = s["pat"]["d"], s["n"]
            out = s.get("way") != "round"
            if not s.get("way"):
                p.assume("slots.along", "radial", "which way the slots run is not stated: each points at the middle, MY CHOICE")
            if n > 1:
                p.assume("slots.start_angle_deg", 0.0, "the first slot stands on the x axis and the rest follow evenly")
            for i in range(n):
                a = 360.0 * i / n
                fr.add(id=f"slot{i + 1}" if n > 1 else "slot", role="mate", kind="slot", normal="+z", at=[round(D / 2 * math.cos(math.radians(a)), 6) + 0.0, round(D / 2 * math.sin(math.radians(a)), 6) + 0.0, None], w_mm=s["w"], l_mm=s["l"],
                       along=round((a if out else a + 90) % 180, 6))
                if i:
                    p.assume(f"interfaces.{fr.ifs[-1]['id']}.at", fr.ifs[-1]["at"][:2], f"evenly on the {g(D)} mm circle")
                else:
                    p.derive(f"interfaces.{fr.ifs[-1]['id']}.at.0", round(D / 2, 6), f"{g(D)}/2", "the middle of the slot stands on the stated circle")
                p.assume(f"interfaces.{fr.ifs[-1]['id']}.along", fr.ifs[-1]["along"], "follows from the circle")
            continue
        if s["n"] > 1:
            pitch = round(2 * s["w"], 3)
            p.assume("slots.pitch", pitch, "slot spacing not stated: twice the slot width between centres, MY CHOICE")
        for i in range(s["n"]):
            y = round((i - (s["n"] - 1) / 2) * pitch, 6)
            iid = f"slot{i + 1}" if s["n"] > 1 else "slot"
            fr.add(id=iid, role="mate", kind="slot", normal="+z", at=[0, y, None], w_mm=s["w"], l_mm=s["l"], along="u")
            if y:
                p.assume(f"interfaces.{iid}.at", [0, y], "slots are stacked about the centre")


def disc(fr):
    p = fr.p
    if not p.find("dim", a="diameter") and not p.find("dim", a="od"):          # "100 mm across" or "100 mm wide" can only be the diameter of something round
        for f in p.find("dim", a="width")[:1]:
            f["a"] = "diameter"
    plate(fr, round_=True)


def flange(fr):
    p = fr.p
    for b in p.find("bore"):
        b["center"] = True
    plate(fr, round_=True)
    if not any(f["kind"] == "bore" for f in fr.ifs) and "blind" not in p.head["word"]:          # a blind flange has none
        p.ask("bore", "What does the flange fit on (bore diameter)?")


def spacer(fr):
    p = fr.p
    split_boxes(p)
    if not p.find("dim", a="diameter") and not p.find("dim", a="od") and p.find("dim", a="length"):          # "30 mm across, 40 mm long": as for a disc, across can only be its diameter
        for f in p.find("dim", a="width")[:1]:
            f["a"] = "diameter"
    od = fr.dim("od", "diameter")
    bores = p.find("bore")
    idd = bores[0] if bores else None
    if not od and len(bores) == 2 and bores[1].get("own") and False:
        od = None
    hs = p.find("holes")
    sz = [b for b in p.find("box", op="eq")]
    for b in sz:          # "20 x 10 x 5 spacer": OD x ID x length
        v = b["v"]
        if len(v) == 3 and not od and (hs or idd or v[1] >= v[0] or "block" in p.head["word"]):
            b.used = True
            for a, x in zip("xyz", v):
                fr.set_size(a, x)
        elif len(v) == 3 and not od:
            b.used = True
            s = sorted(v[:2], reverse=True)
            fr.stated("outer_diameter", s[0])
            for a in "xy":
                fr.set_size(a, s[0])
            fr.set_size("z", v[2])
            fr.add(id="bore", role="mate", kind="bore", normal="+z", at=[0, 0, None], d_mm=s[1], fit="plain")
            p.assume("size.order", "outer x inner x length", "three numbers for a round spacer are read in this order")
        elif len(v) == 2 and not od:
            b.used = True
            fr.stated("outer_diameter", v[0])
            for a in "xy":
                fr.set_size(a, v[0])
            fr.set_size("z", v[1])
            p.assume("size.order", "outer diameter x length", "two numbers for a round spacer are read in this order")
    if od:
        for a in "xy":
            fr.set_size(a, od["v"], od.op)
        fr.stated("outer_diameter", od)
    L = fr.dim("length", "height", "thickness", "width") or next((x for x in p.find("dist") if x["ref"] in ("wall", "surface", "panel", "plate", "board")), None)          # holds something 20 mm off the wall
    if L and L["t"] == "dist":
        L.used, L["op"] = True, "eq"
    if L:
        fr.set_size("z", L["v"], L.op)
    wall = fr.dim("thickness", of=("wall",))
    if wall:
        fr.stated("wall_thickness", wall)
    if idd:
        fr.bore(idd, "bore", "mate", "+z", [0, 0, None], fit="clearance")
    for i, h in enumerate(hs):
        if (h.get("n") or 1) > 1 and not h.get("ends"):
            X, Y = (fr.size.get(a, {}).get("eq") for a in "xy")
            fr.bolts(h, f"holes{i + 1}", "mate", "+z", [0, 0, None], host=(X, Y) if X and Y and not od else None, bcd=(X, idd["d"] if idd else None) if od and X else None)
            continue
        if h.get("n") in (None, 1) or h.get("ends"):
            h["n"], h["ends"] = 1, None
            fr.bolts(h, "bore" if not idd and not i else f"hole{i + 1}", "mate", "+z", [0, 0, None])
    fr.outer()
    if p.head["word"].split()[-1] in ("collar",) and fr.p.find("holes"):
        p.unsupported.append("set screw")
    if not fr.size.get("z"):
        p.ask("length", "How long is it?")
    if not any(f["kind"] in ("bore", "bolt_pattern") for f in fr.ifs) and not (fr.size.get("x") and wall):
        p.ask("bore", "What is the hole diameter (or the screw that goes through)?")
    elif not any(f["kind"] in ("bore", "bolt_pattern") for f in fr.ifs):
        d = fr.size["x"].get("eq", 0) - 2 * wall["v"]
        fr.add(id="bore", role="mate", kind="bore", normal="+z", at=[0, 0, None], d_mm=d, fit="plain")
        p.derive("interfaces.bore.d_mm", d, f"{g(fr.size['x']['eq'])} - 2*{g(wall['v'])}", "outside diameter less two walls")
    fr_axial(fr, "bore")


def fr_axial(fr, _on):
    """a compressive load on a spacer: held at the bottom face, pressed on the top one"""
    ld = fr.p.find("load")
    if not ld:
        return
    fr.ifs.insert(0, {"id": "foot", "role": "fixed", "kind": "pad", "normal": "-z", "at": [0, 0, 0]})
    fr.add(id="top", role="load", kind="pad", normal="+z", at=[0, 0, None])
    for f in ld:
        fr.load(f, "top", {**BASIS, "compression": (0, 0, -1), "axial": (0, 0, -1), "into": (0, 0, -1), "tension": (0, 0, 1)}, plain="along the axis, pressing down")


def link(fr, lever=False):
    """two eyes in a flat bar: z is the pin axis, x joins the eyes"""
    p = fr.p
    bores = p.find("bore")
    hs = p.find("holes")
    pair = next((f for f in p.facts if f["t"] == "pat" and f["k"] == "pair" and not f.used), None)
    if pair is None:
        for h in hs:
            if h.get("pat") and h["pat"]["k"] == "pair":
                pair = h["pat"]
    L = pair["d"] if pair else None
    if pair:
        pair.used = True
    if L is None:
        f = fr.dim("length", of=(None, "arm")) or fr.dim("reach")
        if f:
            L = f["v"]
            p.assume("context.length_meaning", f["v"], "the stated length is taken between the two hole centres, MY CHOICE")
    ends = []          # [("bore", fact) or ("holes", fact)]
    for b in bores:
        twice = b.get("ends") or len(bores) == 1 and not hs and not lever
        if twice and not b.get("ends"):
            p.assume("interfaces.end", "same as the first", "one hole size is stated: used at both ends")
        ends += [("bore", b)] * (2 if twice else 1)
    for h in hs:
        if h.get("d") and not any(h.get(k) for k in ("screw", "usc", "nominal", "tap", "csk", "cbore")):          # plain round eyes are bores
            b = type(p.head)("bore", d=h["d"], what="hole", own=True, end=h.get("end"))
            h.used = True
            ends += [("bore", b)] * (2 if h.get("n") == 2 or h.get("ends") or h.get("n") is None and len(hs) == 1 and not bores else 1)
            continue
        ends += [("holes", h)] * (2 if h.get("n") == 2 or h.get("ends") or h.get("n") is None and len(hs) == 1 and not bores else 1)
    if len(ends) == 1 and lever and not p.find("load"):
        ends = ends + []
    piv = [e for e in ends if e[1].get("end") == "pivot" or e[1].get("pivot")]
    if piv and ends and ends[0] is not piv[0]:
        ends = piv[:1] + [e for e in ends if e is not piv[0]]
    if len(ends) < 2 and not (lever and len(ends) == 1):
        p.ask("holes", "What hole goes at each end?")
    if len(ends) > 2:
        p.unsupported.append(f"{len(ends)} holes in a two-ended part")
    if not L:
        p.ask("length", "How far apart are the two hole centres?")
        L = 1.0
    names = ("pivot", "end")
    for i, (kind, f) in enumerate(ends[:2]):
        at = [0, 0, 0] if i == 0 else [L, 0, None]
        role = "fixed" if i == 0 else "load"
        if kind == "bore":
            fr.bore(f, names[i], role, "+z", at, fit="clearance")
        else:
            save = dict(f)
            f.update(n=1, pat=None, ends=None, corners=None)
            fr.bolts(f, names[i], role, "+z", at)
            f.update(save)
    if lever and len(ends) == 1:
        p.ask("end", "What is at the other end of the lever (a hole and its diameter)?")
    for i, f in enumerate(("width",)):
        w = fr.dim(f, of=(None, "arm"))
        if w:
            fr.stated("width", w)
            fr.set_size("y", w["v"], w.op)
    t = fr.dim("thickness", of=(None, "plate", "arm"))
    if t:
        fr.set_size("z", t["v"], t.op)
    for b in p.find("box", op="eq"):
        if len(b["v"]) == 2:
            b.used = True
            a, c = sorted(b["v"])
            fr.set_size("z", a)
            fr.set_size("y", c)
            fr.stated("width", c)
    for m in p.find("mount"):
        m.used = m["word"] == "down" and False
    if fr.take("rigid"):
        p.assume("context.pivot", "held rigidly", "the pivot is taken as clamped solid on its shaft; no keyway is cut")
    fr.outer()
    dflt = ("perp", "square to the lever, in its plane") if lever else ("tension", "a link is pulled along its length")
    B = {**BASIS, "tension": (1, 0, 0), "compression": (-1, 0, 0), "perp": (0, 1, 0), "side": (0, 1, 0), "horizontal": (0, 1, 0), "down": (0, -1, 0), "up": (0, 1, 0), "away": (1, 0, 0), "axial": (0, 0, 1), "radial": (1, 0, 0) if not lever else (0, 1, 0)}
    for f in p.find("load"):
        if f["kind"] == "T":
            if lever:          # a torque at the pivot is a force at the end
                F = f["v"] / L
                f.used = True
                n = len(fr.loads)
                fr.loads.append({"on": "end" if len(ends) > 1 else "pivot", "force_n": [0.0, round(F, 4), 0.0]})
                p.derive(f"loads.{n}.force_n", round(F, 4), f"{g(f['v'])}/{g(L)}", "the torque about the pivot as a force at the other end")
            continue
        if f.get("reach"):
            continue
        fr.load(f, "end" if len(ends) > 1 else "pivot", B, default=dflt[0], plain=dflt[1])
        f["placed"] = True


def lever(fr):
    link(fr, lever=True)


def arm_load(fr, normal, out, side, reach_dim=None, name="load", lip=False):
    """loads on a cantilever bracket: a pad whose centre is at the stated reach, or at the very end of the arm (the judge lays the contact over what metal is there and keeps the force's line at the end)"""
    p = fr.p
    ld = p.find("load")
    reach, key = None, f"interfaces.{name}.at"
    rs = {f["reach"] for f in ld if f.get("reach")}
    if len(rs) > 1:
        p.unsupported.append("loads at different distances")
    if any(f.get("spread") for f in ld) and reach_dim and not rs:
        reach = reach_dim / 2
        p.derive(key, reach, f"{g(reach_dim)}/2", "a load spread along the arm acts at its middle")
        p.assume("context.spread", "resultant", "the spread load is applied as its sum at the middle of the arm")
    elif rs and rs != {reach_dim}:
        reach = rs.pop()
    elif reach_dim:
        said = any(f.get("tip") for f in ld)
        if lip:
            reach = round(reach_dim - min(TIP, reach_dim / 4), 6)
            p.assume(key, reach, ("load at the end of the arm, as stated" if said else "the load acts at the end of the arm (the worst place)") + f"; it sits just inside the lip, its middle {g(reach_dim - reach)} mm in, MY CHOICE")
        elif said:
            reach = reach_dim
            p.derive(key, reach, g(reach_dim), "load at the end of the arm, as stated")
        else:
            reach = reach_dim
            p.assume(key, reach, "the load acts at the end of the arm (the worst place)")
    for f in ld:
        f["placed"] = True
    if reach is None:
        return None
    return reach


RIM = 3.2              # in wood: the peak stress beside a washer, over the hand-worked pull on its screw divided by the washer's width squared. Fitted to the judge on an oak bracket (40 kg, 191 mm out, three screws):
# M5 to M10 came out at 0.9 to 2.1, and the final mesh reads up to 1.4 times the quick one. MY CHOICE, and it only chooses the screw the search starts from; the judge decides whether it holds


def wall_screw(fr, f, R, side):
    """the screw for a request that names none: M5, and in a wooden part the smallest whose washer spreads the pull enough, because wood gives way across the grain beside a small washer"""
    from .matdb import MATERIALS, resolve
    p = fr.p
    try:
        m = MATERIALS[resolve(p.find("material")[0]["word"])]
    except (IndexError, KeyError):
        return "M5"
    ld = [x for x in p.find("load") if x["kind"] in ("F", "K")]
    if m["family"] != "wood" or not ld or any(f.get(k) for k in ("screw", "usc", "nominal", "d")):
        return "M5"
    from .synth._shared import SCREWS as tab
    F, arm, n = sum(x["v"] if x["kind"] == "F" else x["v"] / 1000 * G0 for x in ld), max((x.get("reach") or 0 for x in ld), default=0) or (R if R else 0), max(1, f.get("n") or 2)
    pat = f.get("pat") or {}
    for s in ("M5", "M6", "M8", "M10", "M12"):
        d = tab[s]["d"]
        up = [3 * d + i * (pat.get("d") or 8 * d) for i in range(n)]          # of each screw over the lower edge the part turns about: one above the other, the lowest three diameters in
        pull = F * arm * up[-1] / sum(y * y for y in up) if side == "wall" else F / n
        if RIM * pull / tab[s]["washer"] ** 2 <= m["sy"] / m["sf"]:
            break
    return s


def legs(fr):
    """outer sizes of an angle: (out from the fixed face, along it, width, thickness)"""
    p = fr.p
    R = H = W = T = None
    for b in p.find("box", op="eq"):
        if b.inner:
            continue
        v = list(b["v"])
        names = b.names or []
        if b.of in ("plate", "base") and len(v) in (2, 3):
            b.used = True
            H, W = v[0], v[1]
            T = v[2] if len(v) == 3 else T
            p.assume("plate.order", "height x width", "the back plate's two numbers are read as height then width")
            continue
        if b.of == "arm":
            continue
        b.used = True
        if any(names):
            by = dict(zip(names, v))
            R, W, H, T = by.get("depth") or by.get("length"), by.get("width"), by.get("height"), by.get("thickness")
            left = [x for n, x in zip(names, v) if not n]
            for x in left:
                if R is None:
                    R = x
                elif H is None:
                    H = x
        elif len(v) == 4:
            R, H, W, T = v[0], v[1], v[2], v[3]
            if T > 0.5 * min(v[:3]):
                p.unsupported.append("four sizes without a thin one")
        elif len(v) == 3:
            if v[2] <= 0.35 * min(v[:2]):
                R, H, T = v
            else:
                R, H, W = v
        elif len(v) == 2:
            R, H = v
        elif b.square:
            R = H = v[0]
    lf = fr.dim("length", "width", of=("leg",))
    if lf and not (R and H):
        R = H = lf["v"]
    return R, H, W, T


def lip(fr, always=False):
    """the edge turned up at the end of an arm, in stated_dims as `lip_height`: a hook always has one, a bracket when it is asked for"""
    p = fr.p
    got = p.find("lip")
    if not got and not always:
        return
    for f in got:
        f.used = True
    vs = {f["v"] for f in got if f["v"]}
    if len(vs) > 1:
        p.unsupported.append("two heights for the lip")
    deep = (fr.size.get("x") or {}).get("eq") or 40.0
    fr.stated("lip_height", vs.pop() if vs else float(max(10, min(20, round(deep / 5)))))
    if not any(f["v"] for f in got):
        p.assume(f"stated_dims.{len(fr.dims) - 1}", fr.dims[-1]["value"], "height of the lip not stated: a fifth of the depth, between 10 and 20 mm, so that what hangs there stays on, MY CHOICE")


def bracket(fr):
    p = fr.p
    word = p.head["word"]
    bores = [b for b in p.find("bore")]
    if p.find("nema"):
        return motor(fr)
    for b in [b for b in bores if b.clears and not b.own]:          # room beside a pipe is not a hole for it
        b.used = True
        bores.remove(b)
        p.assume("context.clears_mm", b["d"], f"the {b['what']} that the part must stay clear of")
        p.ask("keepout", f"Where does the {g(b['d'])} mm {b['what']} run: how far from the fixed face and from the screws, or does it go through a hole in the part?")
    if (bores or p.find("bearing")) and not re.search("shelf", word):
        return holder(fr)
    normal, out, side = mount_of(fr, "wall")
    R, H, W, T = legs(fr)
    two = bool(re.search(r"(?:^| )(?:l|angle|corner|right-angle|90|l-shape|l-bracket|angle-bracket)(?: |$|-)", word + " ")) or bool(re.search("angle|corner", word))
    hs = p.find("holes")
    both = next((h for h in hs if h.get("legs") == "both"), None)
    second = next((h for h in hs if p.shelf and h.get("legs") == "upper"), None) or next((h for h in hs if h is not both and h.get("legs") in ("other", "second", "horizontal", "top", "upper", "long") or h is not hs[0] and not both), None) if hs else None
    main = both or next((h for h in hs if h is not second), None)
    ld = p.find("load")
    arm = fr.dim("length", of=("arm",)) or fr.dim("reach", "depth", *(() if R and H else ("length",)), of=(None, "arm"))
    if arm and R is None:
        R = arm["v"]
    w = fr.dim("width", of=(None, "arm", "plate", "leg")) or (fr.dim("length") if R and H else None)          # an angle 50 x 50, 80 long
    h = fr.dim("height", of=(None, "plate"))
    t = fr.dim("thickness", of=(None, "plate", "leg", "arm"))
    fr.outer()
    horiz = {"wall": ("x", "z"), "floor": ("z", "x"), "ceiling": ("z", "x")}[side]
    if R and not (arm and side != "wall" and False):
        fr.set_size(horiz[0], R, arm.op if arm and arm["v"] == R else "eq")
    for v, op, ax in ((H, "eq", horiz[1]), (h and h["v"], h and h.op, horiz[1] if side == "wall" else "z"), (W, "eq", "y"), (w and w["v"], w and w.op, "y")):
        if v:
            fr.set_size(ax, v, op)
    for v in (T, t):
        if v:
            fr.stated("plate_thickness", v)
    # the fixed face
    base = {"n": None, "screw": None}
    if main is None:
        main = type(p.head)("holes", n=None, tap=False, csk=False, cbore=False)
        p.assume("interfaces.mount", "two screws", "how it is fixed is not stated: two screws, MY CHOICE")
    del base
    direction = {"wall": "dx" if two or both else "dy", "floor": "dy", "ceiling": "dy"}[side]
    iid = "mount"
    dflt = wall_screw(fr, main, R, side)
    fr.bolts(main, iid, "fixed", normal, [0, 0, 0], direction=direction, default=dflt)
    # what the other side carries
    up = "+z" if side == "wall" else "+x"
    tgt = None
    if both or second:
        src = both or second
        cp = type(p.head)("holes", **{k: v for k, v in src.items() if k != "t"})
        leg = R if R else None
        at = [None, 0, None]
        rs = [f["reach"] for f in ld if f.get("reach")]
        if rs:
            at[AX[horiz[0]]] = rs[0] if side != "ceiling" else -rs[0]
        on_top = bool(p.shelf)          # screws that only hold the shelf down: what it carries stays at the full depth, or where the request puts it
        if on_top:
            at[AX[horiz[0]]] = None
            cp["n"] = cp.n or (1 if cp.one else 2)
            if cp["n"] > 1 and R and not cp.get("pat"):
                step = 12.7 if p.default != 1.0 else 5.0
                d = round(max(1, round(0.25 * R / (cp["n"] - 1) / step)) * step, 3)
                cp["pat"] = type(p.head)("pat", k="pair", d=d, o=None)
                p.assume("interfaces.leg.dx", d, "spacing of the screws into the shelf not stated: spread over a quarter of the bracket's depth, MY CHOICE")
            if R and side == "wall" and not rs:          # toward the front, clear of the corner, which is thick where the arm is heavily loaded
                at[AX[horiz[0]]] = round(0.75 * R, 3)
                p.assume("interfaces.leg.at", at[AX[horiz[0]]], "where the screws go up into the shelf not stated: toward the front, MY CHOICE")
        fr.bolts(cp, "leg", "load" if ld and not on_top else "mate", up, at, direction="dx" if on_top else "dy", default="M5" if on_top else dflt)
        src.used = True
        tgt = None if on_top else "leg"
        if both:
            for a in [x for x in p.assumed if x["key"].startswith("interfaces.mount.")]:
                p.assume(a["key"].replace("mount", "leg"), a["value"], a["why"])
        del leg
    if ld:
        reach = arm_load(fr, normal, out, side, None if tgt else R, name=tgt or "load", lip=bool(p.find("lip")))
        if reach is None and tgt is None:
            p.ask("load.reach", "How far from the fixed face does the load act?")
            reach = 1.0
        if tgt is None:
            hang = any(re.search("hang|hung", f["words"]) for f in ld)
            at = [None, 0, None]
            at[AX[horiz[0]]] = reach if side != "ceiling" else -reach
            pn = ("-z" if hang else "+z") if side == "wall" else {"floor": "+z", "ceiling": "-z"}[side]
            fr.add(id="load", role="load", kind="pad", normal=pn, at=at)
            tgt = "load"
        for f in ld:
            fr.load(f, tgt, {**BASIS, "away": out, "into": tuple(-c for c in out), "horizontal": (0, 1, 0), "perp": (0, 0, -1), "radial": (0, 0, -1), "compression": tuple(-c for c in out), "tension": out}, axis={"wall": "+x", "floor": "+z", "ceiling": "+z"}[side])
    elif tgt is None:
        if not (R or H):
            p.ask("load", "What does it carry (a weight or force), and how far out?")
        else:
            at = [None, 0, None]
            fr.add(id="load", role="mate", kind="pad", normal=up, at=at)
            p.assume("interfaces.load", "the free leg", "nothing is said about the other leg: a plain face")
    slots(fr)
    lip(fr)


def holder(fr):
    """something round held at a distance from a wall, floor or ceiling"""
    p = fr.p
    bores = p.find("bore")
    bearing = fr.take("bearing")
    b = bores[0] if bores else None
    if b is None and bearing is None:
        p.ask("bore", "What diameter does it hold?")
        return
    normal, out, side = mount_of(fr, "wall" if p.frame != "pillow" else "floor")
    if re.search(r"clamp|clip", p.head["word"]):
        p.unsupported.append(f"{p.head['word']} (a part that tightens or springs onto the tube; a plain hole is what this can make)")
    off = None
    f = fr.take("dim", a="center_height") or next((f for f in p.find("dim") if f.a == "height" and side == "floor" and re.search("center|axis|centerline", f.get("word") or "")), None)
    if f:
        f.used = True
        off = f["v"]
    so = fr.take("dist")
    if so:
        off = so["v"]
    reach = {x["reach"] for x in p.find("load") if x.get("reach")}
    if off is None and len(reach) == 1:
        off = reach.pop()
    elif off is not None and reach - {off}:
        p.unsupported.append("the load acts away from the held axis")
    for x in p.find("load"):
        x["placed"] = True
    ax = b.get("axis") if b else None
    sent = p.text.lower()
    if ax is None and re.search(r"vertical (?:\w+ )*?(?:" + (b["what"] if b else "shaft") + ")", sent):
        ax = "vertical"
    axis = "+z" if ax == "vertical" and side == "wall" else "+y"
    if ax == "vertical" and side != "wall":
        axis = "+z"
    if ax is None:
        p.assume("interfaces.held.normal", axis, f"the held axis is taken horizontal and {'parallel to the wall' if side == 'wall' else 'level'}")
    at = [0, 0, 0]
    k = {"wall": 0, "floor": 2, "ceiling": 2}[side]
    at[AX[axis[1]]] = None if AX[axis[1]] != k else None
    at = [0 if i != k else (None if off is None else (off if side != "ceiling" else -off)) for i in range(3)]
    at[AX[axis[1]]] = None if axis == "+z" and side == "floor" else at[AX[axis[1]]]
    hs = p.find("holes")
    main = fixed_group(fr)
    if main is None:
        main = type(p.head)("holes", n=None, tap=False, csk=False, cbore=False)
        p.assume("interfaces.mount", "two screws", "how it is fixed is not stated: two screws, MY CHOICE")
    blank = not main.get("pat") and main.get("n") in (None, 2)
    if blank and b and side != "wall":          # bolts either side of a bore: spacing must clear it
        nom = float(main["screw"][1:]) if main.get("screw") else main.get("d") or 5.0
        s = round(b["d"] + 6 * nom, 3)
        main["pat"] = type(p.head)("pat", k="pair", d=s, o=None)
        p.assume("interfaces.mount.dx", s, "bolt spacing not stated: held diameter + 6 screw diameters, MY CHOICE")
    fr.bolts(main, "mount", "fixed", normal, [0, 0, 0], direction="dy" if side == "wall" and axis == "+y" else "dx", default="M5")
    extra = {}
    L = fr.dim("length", "width", of=(None,))
    if b:
        fit = "H7" if p.frame == "pillow" else "clearance"
        fr.bore(b, "held", "load" if p.find("load") else "mate", axis, at, fit=fit, **extra)
    else:
        seat(fr, bearing, axis, at, "load" if p.find("load") else "mate")
    if L:
        fr.set_size(axis[1], L["v"], L.op)
    h = fr.dim("height")
    if h:
        fr.set_size("z", h["v"], h.op)
    t = fr.dim("thickness", of=(None, "plate", "base"))
    if t:
        fr.stated("plate_thickness", t)
    wt = fr.dim("thickness", of=("wall",))
    if wt:
        fr.stated("wall_thickness", wt)
    for x in p.find("box", op="eq"):
        if len(x["v"]) == 3 and not x.inner:
            x.used = True
            for a, v in zip("xyz", x["v"]):
                fr.set_size(a, v)
    fr.outer()
    for i, h2 in enumerate(p.find("holes")):
        if h2.get("n") in (None, 1) and p.frame == "pillow":
            p.unsupported.append("a second hole group on this part")
    for f in p.find("load"):
        fr.load(f, "held", {**BASIS, "away": out, "into": tuple(-c for c in out), "radial": (0, 0, -1), "axial": (0, 1, 0) if axis == "+y" else (0, 0, -1), "side": (0, 1, 0) if axis != "+y" else (1, 0, 0), "horizontal": (1, 0, 0), "perp": (0, 0, -1)}, axis=axis)
    del hs


def seat(fr, bearing, axis, at, role):
    """a bearing number -> a seat of its outside diameter"""
    p, code = fr.p, bearing["code"]
    d = BEARINGS.get(code)
    if not d:
        p.ask("bearing", f"What are the outside diameter and width of bearing {code}?")
        return
    fr.add(id="held", role=role, kind="bore", normal=axis, at=at, d_mm=d[1], fit="H7")
    p.assume("interfaces.held.d_mm", float(d[1]), f"seat for a {code} bearing, {d[0]} x {d[1]} x {d[2]} mm ({BEARING_SOURCE})")
    p.assume("context.bearing", code, f"bearing {code}")
    p.assume("interfaces.held.fit", "H7", "bearing seat H7, MY CHOICE")


def clevis(fr):
    """two ears on a base, pin along y"""
    p = fr.p
    bores = p.find("bore")
    b = bores[0] if bores else None
    hs = p.find("holes")
    normal, out, side = mount_of(fr, "floor")
    main = fixed_group(fr)
    if b is None:
        pinhole = next((h for h in hs if h is not main), None)
        if pinhole is None:
            p.ask("pin", "What pin diameter goes through the ears?")
            return
        b = type(p.head)("bore", d=pinhole.get("d") or float(pinhole["screw"][1:]), what="pin", own=True)
        if pinhole.get("screw"):
            pinhole["as_pin"] = True
        pinhole.used = True
    if main is None:
        main = type(p.head)("holes", n=4, tap=False, csk=False, cbore=False)
        p.assume("interfaces.mount.count", 4, "how the base is fixed is not stated: four screws, MY CHOICE")
    base = next((x for x in p.find("box", op="eq") if x.of in ("base", "plate", None) and len(x["v"]) in (2, 3)), None)
    host = None
    if base:
        base.used = True
        host = (base["v"][0], base["v"][1])
        a = ("x", "y") if side != "wall" else ("y", "z")
        for ax, v in zip(a, base["v"]):
            fr.set_size(ax, v)
        if len(base["v"]) == 3:
            fr.stated("base_thickness", base["v"][2])
    fr.bolts(main, "mount", "fixed", normal, [0, 0, 0], host=host, default="M6")
    off = fr.take("dist") or fr.dim("center_height", "height")
    reach = [x["reach"] for x in p.find("load") if x.get("reach")]
    o = off["v"] if off else reach[0] if reach else None
    k = {"wall": 0, "floor": 2, "ceiling": 2}[side]
    at = [0, 0, 0]
    at[k] = None if o is None else (-o if side == "ceiling" else o)
    fr.bore(b, "pin", "load" if p.find("load") else "mate", "+y", at, fit="clearance")
    gap = fr.dim("gap") or fr.dim("width", of=("gap",))
    if gap:
        fr.stated("gap", gap)
    else:
        p.ask("gap", "How wide is the gap between the two ears?")
    for of, what in (("ear", "ear_thickness"), ("base", "base_thickness"), ("plate", "base_thickness"), (None, "ear_thickness")):
        t = fr.dim("thickness", of=(of,))
        if t:
            fr.stated(what, t)
    w = fr.dim("width")
    if w:
        fr.set_size("x" if side != "wall" else "z", w["v"], w.op)
    fr.outer()
    for f in p.find("load"):
        f["placed"] = True
        fr.load(f, "pin", {**BASIS, "away": out, "into": tuple(-c for c in out), "tension": out, "compression": tuple(-c for c in out), "radial": out, "axial": (0, 1, 0), "side": (1, 0, 0) if side != "wall" else (0, 1, 0), "horizontal": (1, 0, 0), "perp": out},
                default="away", plain="pulling straight away from the base")


def channel(fr):
    """a U: floor fixed, two walls up"""
    p = fr.p
    if p.find("bore") or p.find("dim", a="gap") and len(p.find("holes")) > 1:
        return clevis(fr)
    normal, out, side = mount_of(fr, "floor")
    v = None
    for b in p.find("box", op="eq"):
        if len(b["v"]) >= 3 and not b.inner:
            b.used = True
            v = b["v"]
            for a, x in zip("xyz", v[:3]):
                fr.set_size(a, x)
            if len(v) == 4:
                fr.stated("plate_thickness", v[3])
    for a, n in (("x", "length"), ("y", "width"), ("z", "height")):
        fr.size_dim(a, n)
    t = fr.dim("thickness", of=(None, "plate", "wall"))
    if t:
        fr.stated("plate_thickness", t)
    gap = fr.dim("gap")
    if gap:
        fr.stated("gap", gap)
    elif not fr.size.get("y"):
        p.ask("gap", "How wide is the channel inside?")
    hs = p.find("holes")
    main = fixed_group(fr)
    if main:
        fr.bolts(main, "mount", "fixed", normal, [0, 0, 0], default="M5")
    for i, h in enumerate([h for h in hs if h is not main]):
        fr.bolts(h, f"side{i or ''}", "load" if p.find("load") else "mate", "+y", [None, None, None])
    fr.outer()
    ld = p.find("load")
    if not ld and len(fr.ifs) < 2:
        y = round(gap["v"] / 2 + t["v"], 6) if gap and t else None
        for n, i in (("-y", 1), ("+y", 2)):
            fr.add(id=f"side{i}", role="mate", kind="pad", normal=n, at=[None, y and (-y if i == 1 else y), None])
            if y:
                p.derive(f"interfaces.side{i}.at.1", -y if i == 1 else y, f"{'-' if i == 1 else ''}({g(gap['v'])}/2 + {g(t['v'])})", "outer face of the wall: half the inside width and the sheet")
        p.assume("interfaces.side", "two plain walls", "nothing is said about the sides of the channel: plain faces")
    if ld:
        if len(fr.ifs) < 2:
            fr.add(id="load", role="load", kind="pad", normal="+z", at=[0, None, None])
        for f in ld:
            f["placed"] = True
            fr.load(f, fr.ifs[-1]["id"], {**BASIS, "away": out, "into": tuple(-c for c in out), "side": (0, 1, 0)})


def hook(fr):
    p = fr.p
    normal, out, side = mount_of(fr, "wall")
    main = fixed_group(fr) or type(p.head)("holes", n=None, tap=False, csk=False, cbore=False)
    b = fr.take("bore")
    R = fr.dim("reach", "length", "depth", of=(None, "arm"))
    fr.bolts(main, "mount", "fixed", normal, [0, 0, 0], direction="dy", default=wall_screw(fr, main, R["v"] if R else None, side))
    o = fr.dim("gap") or b and {"v": b["d"], "a": "gap", "op": "eq"}
    ld = p.find("load")
    if not ld:
        p.ask("load", "How much weight hangs on the hook?")
    r = arm_load(fr, normal, out, side, R["v"] if R else None, lip=True)
    if r is None:
        r = round(o["v"] / 2 + 10, 3) if o else 30.0
        p.assume("interfaces.load.at", r, ("half the opening plus 10 mm from the fixed face" if o else "30 mm from the wall, room for a strap or coat loop") + ", MY CHOICE")
    if R:
        fr.set_size({"wall": "x"}.get(side, "z"), R["v"], R.get("op") or "eq")
    if o:
        fr.stated("hook_opening", o["v"])
    k = {"wall": 0, "floor": 2, "ceiling": 2}[side]
    at = [None, 0, None]
    at[k] = r if side != "ceiling" else -r
    if side == "ceiling" and not any(b.get("bcd_mm") or b.get("dx") for b in fr.ifs):          # under a single screw the hook would block the driver
        at[0] = round(r / 2 + 10, 3)
        p.assume("interfaces.load.at.0", at[0], "the hook hangs beside its only screw so that a driver reaches the screw, MY CHOICE")
    fr.add(id="load", role="load", kind="pad", normal="+z", at=at)
    for a, n in (("y", "width"), ("z", "height")):
        fr.size_dim(a, n)
    t = fr.dim("thickness", of=(None, "plate"))
    if t:
        fr.stated("plate_thickness", t)
    if side == "wall":
        lip(fr, always=True)
    p.assume("shape.hook", "upturned end", "a hook keeps the load from sliding off; the load pad stands for the inside of the hook")
    fr.outer()
    for f in ld:
        fr.load(f, "load", {**BASIS, "away": out, "side": (0, 1, 0), "into": tuple(-c for c in out)})


def peg(fr):
    p = fr.p
    d = fr.dim("diameter", "od")
    L = fr.dim("length", "reach", "height", of=(None, "arm"))
    b = p.find("bore")
    if d is None and b and not b[0].get("own"):
        d = b[0]
        d.used = True
        d["v"] = d["d"]
    normal, out, side = mount_of(fr, "wall")
    main = fixed_group(fr)
    for bx in p.find("box", op="eq"):
        if len(bx["v"]) == 2 and not d and not L:
            bx.used = True
            a, c = sorted(bx["v"])
            d, L = {"v": a}, {"v": c}
            p.assume("size.order", "diameter x length", "the smaller number is the peg's diameter")
    if not d or not L:
        p.ask("peg", "What are the peg's diameter and length?")
        return
    if main is None:
        main = type(p.head)("holes", n=None, tap=False, csk=False, cbore=False)
    fr.bolts(main, "mount", "fixed", normal, [0, 0, 0], direction="dy", default="M5")
    pn = {"wall": "+x", "floor": "+z", "ceiling": "-z"}[side]
    at = [None if c == pn[1] else 0 for c in "xyz"]
    fr.add(id="peg", role="load", kind="boss", normal=pn, at=at, d_mm=d["v"], length_mm=L["v"])
    for bx in p.find("box", op="eq"):
        if len(bx["v"]) in (2, 3):
            bx.used = True
            for a, v in zip(("y", "z") if side == "wall" else ("x", "y"), bx["v"]):
                fr.set_size(a, v)
            if len(bx["v"]) == 3:
                fr.stated("plate_thickness", bx["v"][2])
    t = fr.dim("thickness", of=(None, "plate", "base"))
    if t:
        fr.stated("plate_thickness", t)
    fr.outer()
    for f in p.find("load"):
        if f.get("reach"):
            p.unsupported.append("a load at a stated distance along the peg")
        f["placed"] = True
        fr.load(f, "peg", {**BASIS, "away": out, "side": (0, 1, 0), "into": tuple(-c for c in out), "axial": tuple(-c for c in out), "radial": (0, 0, -1) if side == "wall" else (1, 0, 0), "horizontal": (1, 0, 0)})


def enclosure(fr):
    p = fr.p
    inner = next((b for b in p.find("box", op="eq") if b.inner), None)
    outer = next((b for b in p.find("box", op="eq") if not b.inner and len(b["v"]) == 3), None)
    wall = fr.dim("thickness", of=("wall",)) or fr.dim("thickness")
    floor = fr.dim("thickness", of=("floor", "base"))
    if wall:
        fr.stated("wall_thickness", wall)
    if floor:
        fr.stated("floor_thickness", floor)
    if inner and len(inner["v"]) == 3:
        inner.used = True
        l, w, d = inner["v"]
    elif outer and outer["v"]:
        outer.used = True
        x, y, z = outer["v"]
        for a, v in zip("xyz", outer["v"]):
            fr.set_size(a, v)
        if not outer.outer:
            p.assume("size.meaning", "outside", "the box size is taken as the outside size; say `inside` for the cavity")
        t = wall["v"] if wall else 2.5
        if not wall:
            p.assume("stated_dims.wall_thickness", 2.5, "wall thickness not stated: 2.5 mm, MY CHOICE")
        f_ = floor["v"] if floor else t
        l, w, d = x - 2 * t, y - 2 * t, z - f_
        if min(l, w, d) <= 0:
            p.unsupported.append("walls thicker than the box")
            l = w = d = 1.0
        if not wall:
            for k, v in (("w_mm", l), ("l_mm", w), ("depth_mm", d)):
                p.assume(f"interfaces.inside.{k}", v, "outside size less the 2.5 mm walls")
        else:
            p.derive("interfaces.inside.w_mm", l, f"{g(x)} - 2*{g(t)}", "outside less two walls")
            p.derive("interfaces.inside.l_mm", w, f"{g(y)} - 2*{g(t)}", "outside less two walls")
            p.derive("interfaces.inside.depth_mm", d, f"{g(z)} - {g(f_)}", "outside less the floor")
    else:
        p.ask("size", "What are the inside (or outside) length, width and depth?")
        return
    hs = p.find("holes")
    main = next((h for h in hs if p.find("mount")), None)
    lid = [h for h in hs if h is not main]
    fixed = bool(p.find("mount"))
    if fixed:
        normal, out, side = mount_of(fr, "floor")
        if side != "floor":
            p.assume("orientation", "floor of the box against the surface", "the box is modelled with its floor down; the wall is under the floor")
    if main:
        fr.bolts(main, "mount", "fixed", "-z", [0, 0, 0], host=(l, w))
    fr.add(id="inside", role="mate", kind="cavity", normal="+z", at=[0, 0, None], w_mm=l, l_mm=w, depth_mm=d)
    for i, h in enumerate(lid):
        if h.get("screw") and not h["tap"]:
            h["tap"] = True
            p.assume(f"interfaces.lid{i or ''}.hole", "tapped", "lid screws go into the box")
        fr.bolts(h, f"lid{i or ''}", "mate", "+z", [0, 0, None], host=(l, w))
    fr.outer()


def cap(fr):
    """a plug or a cap: a round blind pocket"""
    p = fr.p
    b = fr.take("bore")
    d = b["d"] if b else None
    od, dp = fr.dim("od", "diameter"), fr.dim("depth", "length", "height") or (b and b.get("depth") and {"v": b["depth"]})
    if d is None and od:
        d, od = od["v"], None
    if re.search("plug|bung", p.head["word"]):
        p.unsupported.append("plug (a solid spigot that fits inside a tube)")
    if d is None or dp is None:
        p.ask("cap", "What diameter does the cap fit over, and how deep?")
        return
    fr.add(id="socket", role="mate", kind="cavity", normal="+z", at=[0, 0, None], d_mm=d, depth_mm=dp["v"])
    if od:
        fr.stated("outer_diameter", od)
        for a in "xy":
            fr.set_size(a, od["v"], od.op)
    for f, what in ((fr.dim("thickness", of=("wall",)) or fr.dim("thickness"), "wall_thickness"),):
        if f:
            fr.stated(what, f)


def motor(fr):
    p = fr.p
    n = fr.take("nema")
    flat = "plate" in p.head["word"] and not p.find("holes", legs="base")
    if n is None:
        if p.head["word"].endswith("plate"):
            return plate(fr)
        pats = [h for h in p.find("holes") if h.get("pat") and h["pat"]["k"] in ("rect", "bcd")]
        if not pats:
            p.ask("motor", "Which motor (NEMA 14, 17 or 23), or what bolt pattern and pilot diameter?")
            return
        return plate(fr)
    if flat:
        n.used = False
        return plate(fr)
    normal, out, side = mount_of(fr, "floor")
    hs = p.find("holes")
    dup = [h for h in hs if h.get("screw") == NEMA.get(n["size"], {}).get("screw") and h.get("n") == 4 and len(hs) > 1]
    for h in dup[:1]:
        h.used = True
    main = fixed_group(fr) or type(p.head)("holes", n=4, tap=False, csk=False, cbore=False)
    R, H, W, T = legs(fr)
    fr.bolts(main, "mount", "fixed", normal, [0, 0, 0], default="M5")
    up = fr.dim("center_height", "height") or fr.take("dist")
    at = [None, 0, None]
    fn = "+x"
    if side == "wall":
        fn = "+y"
        at = [None, None, 0]
    if up:
        at[2 if side != "wall" else 0] = up["v"] if side != "ceiling" else -up["v"]
    if (R or H or W) and side == "floor":
        for a, v in zip("xzy", (R, H, W)):
            if v:
                fr.set_size(a, v)
    t = fr.dim("thickness", of=(None, "plate"))
    if T or t:
        fr.stated("plate_thickness", T or t)
    face(fr, n, fn, at, "load")
    for f in p.find("load"):
        fr.load(f, "motor", {**BASIS, "away": out, "axial": (1, 0, 0), "radial": (0, 0, -1)}, axis=fn)
    fr.outer()


def stated_face(fr):
    """holes the text spells out for a NEMA motor replace the table's: the four screws on the motor's square, and a pilot hole up to 15 % larger than the pilot (MY CHOICE)"""
    p, n = fr.p, fr.p.find("nema")[0]
    d = NEMA.get(n["size"])
    if not d:
        return
    same = [h for h in p.find("holes") if h.get("pat") and h["pat"]["k"] == "rect" and abs(h["pat"]["a"] - d["square"]) < 0.3 and abs(h["pat"]["b"] - d["square"]) < 0.3]
    big = [b for b in p.find("bore") if d["pilot"] <= b["d"] <= 1.15 * d["pilot"]]
    if same:
        n.used = True
        p.assume("context.motor", f"NEMA {n['size']}", f"the stated holes are this motor's face ({NEMA_SOURCE})")
        if not big:
            fr.add(id="pilot", role="mate", kind="bore", normal="+z", at=[0, 0, None], d_mm=d["pilot"], fit="clearance")
            p.assume("interfaces.pilot.d_mm", d["pilot"], f"pilot of a NEMA {n['size']} face: {NEMA_SOURCE}")
    elif big:
        n["pilot"] = big[0]


def pillow(fr):
    holder(fr)


def shaft(fr):
    """a stepped shaft along x: the body is the size, turned-down ends are bosses"""
    p = fr.p
    ds = [f for f in p.find("dim") if f.a in ("diameter", "od")]
    L = fr.dim("length")
    ends = [f for f in p.find("step")]
    if not ds or not L:
        p.ask("shaft", "What are the shaft's diameter and length?")
        return
    ds[0].used = True
    fr.set_size("x", L["v"])
    for a in "yz":
        fr.set_size(a, ds[0]["v"])
    fr.stated("outer_diameter", ds[0])
    for f in ends:
        f.used = True
        for n, (nm, x) in enumerate((("-x", 0), ("+x", 1))):
            if x and not f.get("both"):
                continue
            fr.add(id=f"end{n + 1}", role="mate", kind="boss", normal=nm, at=[None, 0, 0], d_mm=f["d"], length_mm=f["l"])
    if not ends:
        p.unsupported.append("a plain round bar (nothing to design)")


def block(fr):
    plate(fr)


FRAMES = {k: v for k, v in globals().items() if k in ("plate", "disc", "flange", "spacer", "link", "lever", "bracket", "holder", "clevis", "channel", "hook", "peg", "enclosure", "cap", "motor", "pillow", "shaft", "block")}
