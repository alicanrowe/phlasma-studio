"""The PHLASMA jobs an agent (Claude) wrote for CADTestBench v1.2 detailed prompts. Each entry was written from the prompt alone. No prompt is quoted here; `reading` says how an unclear or
contradictory prompt was taken. A table is never edited after it has been scored: a second attempt is a new table.

Every job carries the stated dimensions as part_check requirements, with the volume worked out by hand from the same numbers, so PHLASMA gives its own verdict before the benchmark does.
One unit of the prompt is written as 1 mm."""
import math

PI = math.pi


def box(x, y, z, at=(0, 0, 0)):
    """centred in x and y, standing on z = at[2]"""
    return {"prim": "box", "size": [x, y, z], "at": [at[0], at[1], at[2] + z / 2]}


def cyl(d, h, at=(0, 0, 0)):
    return {"prim": "cylinder", "r": d / 2, "h": h, "at": list(at)}


def ext(pts, h, at=(0, 0, 0)):
    return {"prim": "extrude", "outline": [[float(a), float(b)] for a, b in pts], "h": h, "at": list(at)}


def cut(*n):
    return {"op": "cut", "items": list(n)}


def add(*n):
    return {"op": "union", "items": list(n)}


def put(n, rot=(0, 0, 0), at=(0, 0, 0)):
    """a finished body turned, then moved"""
    return {"op": "union", "items": [n], "rot": list(rot), "at": list(at)}


def drill(d, h, at=(0, 0, 0)):
    """a cutter that runs past both faces of a plate from at[2] to at[2] + h"""
    return cyl(d, 3 * h, (at[0], at[1], at[2] - h))


def area(p):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))) / 2


def job(i, tree, size, vol, more=(), reading=None):
    """size [x, y, z] of the finished part, vol worked out by hand, more: extra requirements. Tolerance: a thousandth of the largest size."""
    t = 1e-3 * max(size)
    req = [{"id": "size", "type": "bbox", "size_mm": list(size), "tol_mm": t}, {"id": "volume", "type": "volume", "value_mm3": vol}, {"id": "one body", "type": "bodies", "count": 1}]
    return {"verb": "build", "reading": reading, "job": {"name": f"c{i}", "kind": "object", "units": "mm", "export": ["step"], "parts": [{"name": "part", "material": "steel", "tree": tree}],
                                                         "requirements": req + [{"tol_mm": t, **m} for m in more]}}


def hole(d, at, axis="z", **k):
    return {"id": k.pop("id", f"hole {d}"), "type": "holes", "d_mm": d, "at": [list(p) for p in at], "axis": axis, **k}


def boss(d, length, axis="z", **k):
    return {"id": k.pop("id", f"cylinder {d}"), "type": "bosses", "d_mm": d, "length_mm": length, "axis": axis, **k}


def round_box_end(w, l):
    """filled U: a w x l rectangle above y = 0 with a half disc of diameter w below"""
    return [[-w / 2, 0], [w / 2, 0], [w / 2, l], [-w / 2, l]]


def first():
    J = {}

    def put_job(i, *a, **k):
        J[i] = job(i, *a, **k)
    c = lambda d: PI * d * d / 4
    # ---- plates, blocks, holes
    put_job("00000633", cut(box(.75, .1875, .00391), drill(.12512, .00391)), [.75, .1875, .00391], (.75 * .1875 - c(.12512)) * .00391, [hole(.12512, [(0, 0, 0)], through=True)])
    put_job("00007362", {"prim": "box", "size": [.75, .06429, .03929]}, [.75, .06429, .03929], .75 * .06429 * .03929,
            [{"id": "centred", "type": "bbox", "min_mm": [-.375, -.032145, -.019645], "max_mm": [.375, .032145, .019645]}])
    put_job("00008597", box(1.5, 1.5, .75), [1.5, 1.5, .75], 1.5 * 1.5 * .75)
    put_job("00520974", box(.25, .25, .5), [.25, .25, .5], .25 * .25 * .5)
    put_job("00672804", cut(box(1.5, 1.5, .1125), drill(.15, .1125)), [1.5, 1.5, .1125], (2.25 - c(.15)) * .1125, [hole(.15, [(0, 0, 0)], through=True)])
    put_job("00672352", cut(box(.75, .375, .015611), drill(.09375, .015611, (.3125, .125, 0))), [.75, .375, .015611], (.75 * .375 - c(.09375)) * .015611, [hole(.09375, [(.3125, .125, 0)], through=True)],
            reading="padding runs from the plate edge to the rim of the hole")
    inner = 1.5 - 2 * .17649
    put_job("00038614", cut(box(1.5, 1.5, .00265), box(inner, inner, .0106, (0, 0, -.004))), [1.5, 1.5, .00265], (2.25 - inner ** 2) * .00265)
    r = .046875 / 2
    hp = [(-.75 + .242188 + r, 0, 0), (.75 - .242228 - r, .203125 - .039062 - r, 0), (.75 - .242228 - r, -(.203125 - .039062 - r), 0)]
    put_job("00996473", cut(box(1.5, .40625, .023438), *[drill(2 * r, .023438, p) for p in hp]), [1.5, .40625, .023438], (1.5 * .40625 - 3 * c(2 * r)) * .023438, [hole(2 * r, hp, through=True)],
            reading="left and right padding set the distance from the two short ends, width padding from the long edges; a fourth value, the side padding, has no edge left to belong to")
    put_job("00684686", put(cut(box(.231564, .028954, .926255), box(.12897, .1, .479215, (0, 0, .005463))), at=(-.050509, -.014477, .286873)), [.231564, .028954, .926255],
            (.231564 * .926255 - .12897 * .479215) * .028954)
    put_job("00997068", cut(box(.00875, .74801, .03125), box(.1, .1625, .0125 + .01, (0, .374005 - .08125 + 0, -.01))), [.00875, .74801, .03125], (.74801 * .03125 - .1625 * .0125) * .00875,
            reading="a corner notch: .01875 is what is left of the .03125 side, so the cut reaches that edge")
    f = .077855
    put_job("00681463", put({"op": "fillet", "item": box(1.5, .720946, .004152, (0, 0, -.002076)), "r": f, "edges": "|Z"}, rot=(90, 0, 0)), [1.5, .004152, .720946],
            (1.5 * .720946 - (4 - PI) * f * f) * .004152, [{"id": "corners", "type": "radius", "r_mm": f, "kind": "convex", "count": 4}])
    # ---- stacked blocks
    a = 1.5 - 2 * .05625
    put_job("00676218", add(box(1.5, 1.5, .023438), box(a, a, .023438, (0, 0, .023438))), [1.5, 1.5, .046876], (2.25 + a * a) * .023438)
    put_job("00984833", add(box(.475652, .198188, .317101), box(.475652, .049547, .317101, (0, 0, .317101))), [.475652, .198188, .634202], .475652 * (.198188 + .049547) * .317101,
            reading="the prompt calls .198188 smaller than .049547; the narrower one is put on top, as its last sentence asks")
    put_job("00520130", add(box(1.05, .375, .9), box(.6, .15, .9, (0, .2625, 0)), box(.6, .15, .9, (0, -.2625, 0))), [1.05, .675, .9], (1.05 * .375 + 2 * .6 * .15) * .9,
            reading="the small blocks sit on the two long sides: .6 does not fit on the .375 ends")
    x = .75 - .055864 - .35911 / 2
    put_job("00997677", put(add(box(1.5, .75, .034954), *[box(.35911, .581568, .699153, (s * x, 0, .034954)) for s in (1, -1)]), at=(0, 0, -.034954)), [1.5, .75, .734107],
            1.5 * .75 * .034954 + 2 * .35911 * .581568 * .699153, reading="columns stand on the plate and rise .699153 above it")
    y = [[-.375, 0], [.375, 0], [.375, .5], [.25, .5], [.25, 1.0], [.125, 1.0], [.125, 1.5], [-.125, 1.5], [-.125, 1.0], [-.25, 1.0], [-.25, .5], [-.375, .5]]
    put_job("00682075", put(ext(y, .25), at=(.375, -.25, -.020659)), [.75, 1.5, .25], 1.5 * .5 * .25, reading="literal: each rectangle of the profile is .5 tall, the profile is extruded .25")
    put_job("00986814", add(box(.25, .75, .02), *[cyl(.07, .04, (s * .05, .315, .02)) for s in (1, -1)]), [.25, .75, .06], .25 * .75 * .02 + 2 * c(.07) * .04, [boss(.07, .04, count=2)])
    put_job("00009998", add(box(.333333, .066667, .083333), cyl(.044444, .666667, (.133333, 0, .083333))), [.333333, .066667, .75], .333333 * .066667 * .083333 + c(.044444) * .666667,
            [boss(.044444, .666667, at=[[.133333, 0, .4]])], reading="the cylinder is as far from the end as from the two sides")
    # ---- turned parts
    z = [.248985, .248985 + .220645, .539891]
    put_job("00003763", cut(add(cyl(.192096, .248985), cyl(.13302, .220645, (0, 0, z[0])), cyl(.250707, .070261, (0, 0, z[1]))), cyl(.098666, .8, (0, 0, -.1))), [.250707, .250707, .539891],
            c(.192096) * .248985 + c(.13302) * .220645 + c(.250707) * .070261 - c(.098666) * .539891,
            [hole(.098666, [(0, 0, 0)], through=True, depth_mm=.539891), boss(.192096, .248985, count=1), boss(.13302, .220645, count=1), boss(.250707, .070261, count=1)])
    put_job("00003801", cut(cyl(1.5, .09494), drill(.93038, .09494)), [1.5, 1.5, .09494], (c(1.5) - c(.93038)) * .09494, [hole(.93038, [(0, 0, 0)], through=True), boss(1.5, .09494, count=1)])
    put_job("00521217", add(cyl(.059646, .750036), cyl(.029823, 3.75018, (0, 0, -3.75018))), [.059646, .059646, 4.500216], c(.059646) * .750036 + c(.029823) * 3.75018,
            [boss(.059646, .750036, count=1), boss(.029823, 3.75018, count=1)])
    d = 1.5 - 2 * .203459
    put_job("00680715", put(cut(cyl(1.5, .00656, (0, 0, -.00328)), drill(d, .00656, (0, 0, -.00328))), rot=(0, 90, 0)), [.00656, 1.5, 1.5], (c(1.5) - c(d)) * .00656,
            [hole(d, [(0, 0, 0)], "x", through=True), boss(1.5, .00656, "x", count=1)])
    put_job("00039681", cut(cyl(.75, .563711), cyl(.332143, 1, (0, 0, -.2)), cyl(.728571, 1, (0, 0, .242143))), [.75, .75, .563711],
            c(.75) * .563711 - c(.332143) * .242143 - c(.728571) * .321568, [hole(.332143, [(0, 0, 0)], depth_mm=.242143), hole(.728571, [(0, 0, 0)], depth_mm=.321568), boss(.75, .563711, count=1)],
            reading="no outer diameter is given; .75 is taken, the usual full size in these prompts and just over the larger hole")
    o = .75 - .375 - .0562 - .041187
    hx = [(o, 0), (0, o), (-o, 0), (0, -o)]
    put_job("00034243", put(cut(cyl(1.5, .1, (0, 0, -.05)), *[drill(.1124, .1, (*p, -.05)) for p in hx]), rot=(0, 90, 0)), [.1, 1.5, 1.5], (c(1.5) - 4 * c(.1124)) * .1,
            [hole(.1124, [(0, p[1], -p[0]) for p in hx], "x", through=True), boss(1.5, .1, "x", count=1)], reading="literal: half the radius less half the hole less the padding, .277613 from the centre")
    R = .470339 / 2
    e = -(.247881 + .152542 / 2 - R)
    put_job("00670268", put(add(cyl(.470339, .75), cyl(.152542, .082627, (e, 0, .75)), cyl(.075981, .190678, (e, 0, .832627))), rot=(0, -90, 0)), [1.023305, .470339, .470339],
            c(.470339) * .75 + c(.152542) * .082627 + c(.075981) * .190678, [boss(.470339, .75, "x", count=1), boss(.152542, .082627, "x", at=[(-.79, 0, e)]), boss(.075981, .190678, "x", at=[(-.9, 0, e)])],
            reading="the padding runs from the far rim of the large cylinder to the near rim of the second, which puts it just below the centre")
    put_job("00672355", add(cyl(.95, .475), box(.76, .0275, .2375, (0, 0, .475))), [.95, .95, .7125], c(.95) * .475 + .76 * .0275 * .2375, [boss(.95, .475, count=1)],
            reading="a thin upright fin .76 x .0275; the second length, .7, is not used (a .76 x .7 block would overhang the cylinder)")
    R, w, m = .651607 / 2, .325804, .01
    hs = .065161 - m
    seg = (R * R * math.acos((R - hs) / R) - (R - hs) * math.sqrt(2 * R * hs - hs * hs)) / 2
    put_job("00689273", add(put(cyl(2 * R, w, (0, 0, -w / 2)), rot=(90, 0, 0)), {"prim": "box", "size": [.839006, .201998, .065161], "at": [.419503, 0, R + m - .065161 / 2]}),
            [R + .839006, w, 2 * R + m], PI * R * R * w + .201998 * (.839006 * .065161 - seg), reading="the mouthpiece starts over the axis and runs off along the tangent, .01 proud of the top")
    # ---- drawn outlines
    t = [[0, 0], [1.04094, 0], [0, .465517]]
    put_job("00006136", ext(t, .75), [1.04094, .465517, .75], area(t) * .75)
    s = .32592
    q = [[0, 0], [s, 0], [s, s], [0, 2 * s]]
    put_job("00672359", ext(q, .023387), [s, 2 * s, .023387], 1.5 * s * s * .023387)
    W = .75
    put_job("00031303", cut(add(ext(round_box_end(W, W), .16071), cyl(W, .16071)), drill(.267857, .16071)), [W, 1.125, .16071], (W * W + c(W) / 2 - c(.267857)) * .16071,
            [hole(.267857, [(0, 0, 0)], through=True)], reading="the stated .267857 is used for the hole, not the quarter of .75 the prompt also names")
    W = .86802
    put_job("00984488", add(ext([[-W / 2, -W], [W / 2, -W], [W / 2, 0], [-W / 2, 0]], .152284), cyl(W, .152284)), [W, 1.5 * W, .152284], (W * W + c(W) / 2) * .152284)
    w, h1, h2, b, h = 1.30586 / 2, .616516, 1.25576, .019678, .101205
    p = [[-w + b, 0], [w - b, 0], [w, h], [w, h1], [0, h2], [-w, h1], [-w, h]]
    put_job("00997616", put(ext(p, .023051, (0, 0, -.0115255)), rot=(0, 0, -90), at=(.605354 - h2 / 2, -.75, 0)), [h2, 2 * w, .023051], (2 * w * h1 + w * (h2 - h1) - b * h) * .023051)
    p = [[0, .204477], [-.1174205 + .004644, 0], [-.05871 + .002349, -.279461], [.05871 + .002349, -.279461], [.1174205 + .004644, 0]]
    put_job("00998398", ext(p, .75), [.234841, .483938, .75], (.234841 * .204477 / 2 + (.234841 + .11742) / 2 * .279461) * .75)
    b, k = .628103 / 2, .240157 / 2
    put_job("00999141", put(ext([[-b, 0], [b, 0], [.009237 + k, .722001], [.009237 - k, .722001]], .011084), at=(-.018474, 0, 0)), [2 * b, .722001, .011084], (b + k) * .722001 * .011084)
    A, r = .929516, .619677 / 2
    H = A * math.sqrt(3) / 2
    put_job("00998714", cut(ext([[0, 0], [A / 2, H], [-A / 2, H]], .3), drill(2 * r, .3)), [A, H - r * math.sqrt(3) / 2, .3], (A * H / 2 - PI * r * r / 6) * .3, [{"id": "arc", "type": "radius", "r_mm": r, "kind": "concave", "count": 1}],
            reading="a round cut centred on the lower corner")
    L, D, y1, y2 = .75, .664347, .562673, .280836
    p = [[0, 0], [L + .374227, 0], [L + .374227, y2], [L, y1], [L, D], [0, D]]
    put_job("00675498", ext(p, .664347), [L + .374227, D, .664347], (L * D + (y1 + y2) / 2 * .374227) * .664347, reading="the trapezoid's square side is flush with one long side of the rectangle")
    T1 = [[0, 0], [1.11043, 0], [.55953, .625913], [0, .625913]]
    T2 = [[0, 0], [1.27908, 0], [.619642, .75], [0, .75]]
    d = (.75 - .625913) / 2
    put_job("00523882", put(add(ext(T1, 1.0011, (d, d, 0)), ext(T2, .201835, (0, 0, 1.0011))), rot=(90, 0, 0)), [1.27908, 1.202935, .75], area(T1) * 1.0011 + area(T2) * .201835,
            reading="the thin one is a flange on the end of the long one, with the same margin below, above and beside the square corner")
    L, t, al = .46077, .048077, math.radians(15)
    leaf = lambda s: [[0, 0], [s * L * math.cos(al), L * math.sin(al)], [s * (L * math.cos(al) - t * math.sin(al)), L * math.sin(al) + t * math.cos(al)], [-s * t * math.sin(al), t * math.cos(al)]]
    put_job("00681053", put(add(ext(leaf(1), .75), ext(leaf(-1), .75)), rot=(90, 0, 0)), [2 * L * math.cos(al), .75, L * math.sin(al) + t * math.cos(al)], (2 * L * t - t * t / math.tan(math.radians(75))) * .75,
            reading="leaves at 150 degrees, sharing the outer edge of the spine; they overlap inside so the book is one body")
    a, b = .0915065, .125
    p = [[-.25 + a, -.2165065], [.25 - a, -.2165065], [.25, -b], [.25, b], [.25 - a, .2165065], [-.25 + a, .2165065], [-.25, b], [-.25, -b]]
    hexa = lambda x: [[x + .25 * math.cos(math.radians(30 + 60 * k)), .25 * math.sin(math.radians(30 + 60 * k))] for k in range(6)]
    X = .25 + .25 * math.cos(math.radians(30))
    put_job("00998698", add(ext(p, .125), ext(hexa(X), .75), ext(hexa(-X), .75)), [2 * X + .433013, .5, .75], area(p) * .125 + 2 * area(hexa(0)) * .75,
            reading="each hexagon shares one full side (.25) with an end of the octagon; all three start on one plane")
    w = .3
    put_job("00034256", add(ext([[0, -.15], [.6, -.15], [.6, .15], [0, .15]], .15), cyl(.3, .15, (.6, 0, 0)), box(.15, .75, .45, (.075, 0, 0))), [.75, .75, .45],
            (.6 * .3 + c(.3) / 2) * .15 - .15 * .3 * .15 + .15 * .75 * .45, reading="a round-ended tongue .75 long, .3 wide, .15 thick, closed at its open end by an upright .75 wide, .15 deep and .45 high; the prompt does not fix this part")
    return J


TABLES = {"A1": ("A", first)}
