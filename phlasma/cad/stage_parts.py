"""Everything that goes between the three plates of `phlasma cad stage`: which bought brackets, supports, collars, couplings and screws, where they sit, the holes they need in the
plates, the small parts someone has to make, a collision check of all of it through the travel, and the lists.

Each axis is worked out in its own frame: u along the axis towards its motor, v across, w up from the top face of the plate that carries it. The Y motor is at the back of the base, the X
motor at the left of the middle plate.

Where the hole patterns come from (all read on 1 Jan 2027)
  Motor brackets  Pololu 2266, NEMA 17 (pololu.com/file/0J785/2266-dimension-diagram.pdf, 22 Jul 2014) and 2258, NEMA 23 (pololu.com/file/0J858/2258-dimension-diagram.pdf, 18 Aug 2015);
                  slot places measured on Pololu's own STEP models of both, which agree with the drawings.
  Screw supports  igus igubal KSTM-08 (igus.co.uk/en/kstm, catalogue page 53.5): bore 8, foot to centre 10, height 20, length 47, two 4.5 x 7 slots 33 apart, foot 6 thick and 9 wide,
                  bearing 12 wide. Axial static strength 800 N (same catalogue, technical data).
  Nut             Pololu 2688, Tr8x8(P2): flange 22 x 3.5 with four M3 threads on an 11.5 mm square, body 10, 11.5 long (drawing in pololu.com/file/0J715/SY42STH38-1684A.pdf).
  Collars         Ruland MCL-8-F: 8 bore, 18 outside, 9 wide, 22.4 swept by its screw (docs.rs-online.com/09ba/0900766b816574f5.pdf).
  Coupling        Ruland FCMR19: 19.1 outside, 31.8 long (motion.com/products/sku/03640504, FCMR19-8-5-A).
  Motors          StepperOnline drawings A0842 (17HS19-2004S1: shaft 5 x 24, M3 holes 4.5 deep on 31 mm, 390 g) and A1214 (23HS30-2804S: shaft 6.35 x 21, 5.2 mm holes on 47.14 mm, 1200 g).
  Guides          HIWIN MG series 2025 (s3.amazonaws.com/www.motionusa.com/hiwin/2025/MG%20Series-2025.pdf): block threads M3 x 3, 3.5 and 4 deep, rail bolts M3 x 8, 8 and 10.
  Screws          ISO 4762 heads; clearance holes ISO 273 medium; tap drills D - P (ISO 68-1); washers ISO 7089. The lengths listed are common ones.
Ours, not a maker's: spacer, packer and nut bracket sizes, the 1.5 mm gap over the collars, and how far in from the plate's end each support sits."""
import functools
import math

from ..core.jobs import BadJob

# block: W, L, steel length L1, holes B across and C along, rail pitch P, counterbore D, height of block and rail H, rail height HR, depth h of the counterbore, thread depth, rail bolt length, rail kg/m
GUIDES = {"MGN9C": (20, 28.9, 18.9, 15, 10, 20, 6.0, 10, 6.5, 3.5, 3.0, 8, 0.38), "MGN9H": (20, 39.9, 29.9, 15, 16, 20, 6.0, 10, 6.5, 3.5, 3.0, 8, 0.38),
          "MGN12C": (27, 34.7, 21.7, 20, 15, 25, 6.0, 13, 8.0, 4.5, 3.5, 8, 0.65), "MGN12H": (27, 45.4, 32.4, 20, 20, 25, 6.0, 13, 8.0, 4.5, 3.5, 8, 0.65),
          "MGN15C": (32, 42.1, 26.7, 25, 20, 40, 6.0, 16, 10.0, 4.5, 4.0, 10, 1.06), "MGN15H": (32, 58.8, 43.4, 25, 25, 40, 6.0, 16, 10.0, 4.5, 4.0, 10, 1.06)}
# by the motor's frame. foot: how far it reaches in from the upright's inner face; axis: the shaft's height over the foot's underside, lowest and highest the slots allow; gap: upright to
# the plate's end, room for the motor screws' heads; screws: places in the foot's slots, from the upright's inner face
BRACKET = {42: {"name": "Pololu 2266", "what": "NEMA 17 L bracket", "wide": 41.3, "foot": 32.0, "high": 51.0, "axis": (28.4, 30.4), "gap": 4.0, "screws": ((11.29, 6.35), (23.99, 15.88)), "motor": (3, 6, 15.5), "opening": 16.0},
           57: {"name": "Pololu 2258", "what": "NEMA 23 L bracket", "wide": 65.0, "foot": 65.0, "high": 68.0, "axis": (39.0, 39.0), "gap": 6.0, "screws": ((24.0, 20.0), (37.0, 20.0)), "motor": (5, 16, 23.57), "opening": 19.05,
                "gusset": (30.0, 32.5, 19.13, 29.7)}}
SHAFT = {"17HS19-2004S1": (5.0, 24.0, 0.390), "23HS30-2804S": (6.35, 21.0, 1.200)}          # diameter, length, weight in kg
PILLOW = {"bore": 8.0, "h": 10.0, "high": 20.0, "long": 47.0, "holes": 33.0, "foot": 6.0, "wide": 9.0, "bearing": 12.0, "axial_n": 800.0}
NUT = {"flange": 22.0, "t": 3.5, "body": 10.0, "long": 11.5, "holes": 11.5}
COLLAR = {"od": 18.0, "wide": 9.0, "sweep": 22.4}
COUPLING = {"od": 19.1, "long": 31.8}
T = 3.0                                                    # both brackets are 3 mm thick
TAP = {3: 2.5, 4: 3.3, 5: 4.2}
CLEAR = {3: 3.4, 4: 4.5, 5: 5.5}                             # ISO 273 medium
BORE = {3: 6.5, 4: 8.0, 5: 10.0}                             # counterbore for an ISO 4762 head of 1.8 d and up
WASHER = {3: 0.5, 4: 0.8, 5: 1.0}                          # ISO 7089
LENGTHS = {3: (6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50), 4: (8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50), 5: (10, 12, 16, 20, 25, 30, 35, 40, 45, 50)}
XW, YT, XT, SEAT = 120.0, 12.0, 10.0, 15.0                 # the top plate, the two carriages' thickness, and the metal left over the Y bracket's foot
NEAR, FAR = 42.0, 25.0                                   # each screw support's middle, in from its end of the plate
NUT_T, NUT_W, DROP = 12.0, 32.0, 10.0                      # the nut bracket: along the screw, across, and how far it goes below the screw's middle
BAR = (20.0, 12.0)                                         # the two bars the base stands on
CLEARANCE = 1.5
RHO = {"steel": 7.85e-6, "aluminium": 2.7e-6, "bronze": 8.8e-6, "plastic": 1.5e-6}          # kg/mm3


def threaded(d, plate):
    """(full thread, drill depth), mm, of a blind M`d` thread in a plate this thick; None: thinner than that needs, so it goes right through.
    An aluminium thread needs about 2 d to match its screw (Nord-Lock, nord-lock.com/insights/bolting-tips/2015/the-experts-thread-engagement-in-a-tapped-hole, read 2 Jan 2027): 3 d here, one more for a longer
    screw. The drill goes 4 pitches further: a form C tap, the one for blind holes, cuts no full thread over its first 2 to 3 (voelkel.com/en/blog/form-b-or-form-c-machine-taps, same day), and one is clearance (ours).
    Under 1 d left below the drill is not worth leaving closed (ours)."""
    from .sheet import COARSE
    full, deep = 3.0 * d, math.ceil(2 * (3.0 * d + 4 * COARSE[d])) / 2
    return (full, deep) if plate - deep >= d else None


def frame_of(motor):
    from .materials import MOTORS
    f = int(MOTORS[motor]["frame_mm"])
    if f not in BRACKET or motor not in SHAFT:
        raise BadJob(f"stage: no bracket with a maker's drawing is listed for motor {motor}")
    return f


def _axis(a, run, across, plate, t_low, t_up, motor, size):
    """one axis: run = length of the plate that carries it, across = width between its sides, plate = length of the carriage, both mm"""
    W, L, L1, B, C, P, D, H, HR, deep, thread, rail_bolt, _ = GUIDES[size]
    f = frame_of(motor)
    b = BRACKET[f]
    seat = min(t_low, SEAT)
    packer = math.floor(b["axis"][1] - T - seat - PILLOW["h"] + 1e-9)
    axis = packer + PILLOW["h"]
    bite = thread - 0.3
    got = None
    for s in range(max(8, math.ceil(axis + COLLAR["sweep"] / 2 + CLEARANCE - H)), 60):          # the lowest spacer that puts a common screw's head just under the plate's top
        got = next(((s, n, round(t_up + s - n + bite, 2)) for n in LENGTHS[3] if 3.4 <= t_up + s - n + bite <= 4.5), None)
        if got:
            break
    spacer, block_screw, sink = got
    n = max(1, int((run - 10 - 1.2 * D) // P) + 1)
    side, reach = across / 2 - W / 2 - (8 if a == "y" else 3), plate / 2 - L / 2 - 2
    E = run / 2
    ds, ls, _ = SHAFT[motor]
    tip = E + b["gap"] + T - ls
    return {"axis": axis, "packer": packer, "spacer": spacer, "gap": H + spacer, "seat": seat, "E": E, "run": run, "side": side, "reach": reach, "size": size, "motor": motor, "frame": f, "t_low": t_low, "t_up": t_up, "block_screw": block_screw, "sink": sink,
            "rail_screw": rail_bolt, "length": run - 10, "rail": [((i - (n - 1) / 2) * P, sy * side) for sy in (-1, 1) for i in range(n)], "screw": [-E + FAR - PILLOW["bearing"] / 2 - COLLAR["wide"] - 4, tip - 1],
            "near": E - NEAR, "far": -E + FAR, "foot": [(E + b["gap"] - x, s * y) for x, y in b["screws"] for s in (-1, 1)], "support_screw": _length(4, PILLOW["foot"] + WASHER[4] + packer, t_low - 1), "foot_screw": _length(4, T + WASHER[4], seat - 1),
            "nut_h": H + spacer - axis + DROP, "shaft_d": ds, "shaft_l": ls, "tip": tip, "blocks": None}


def _length(d, through, room):
    """the longest common screw that stays inside `room` of thread (3 d of it, as deep as `threaded` taps)"""
    n = [x for x in LENGTHS[d] if 1.5 * d <= x - through <= min(room, 3.0 * d)]
    if not n:
        raise BadJob(f"stage: no common M{d} screw holds {through:g} mm onto {room:g} mm of plate")
    return n[-1]


def _blocks(g, reach):
    _, _, _, B, C, *_ = GUIDES[g["size"]]
    return [(sx * reach + i * C / 2, sy * g["side"] + k * B / 2) for sx in (-1, 1) for sy in (-1, 1) for i in (-1, 1) for k in (-1, 1)]


def layout(tx, ty, motors, rails, bt, yt=YT, xt=XT):
    """{"x": axis, "y": axis, "plates": {...}}. `yt`, `xt`: how thick the middle and the top plate are. The middle plate is 140 mm deep, or as much deeper as its guide blocks need to clear the X motor's bracket under it."""
    yw = tx + XW + 20
    x = _axis("x", yw, XW, XW, yt, xt, motors["x"], rails["x"])
    x["blocks"] = _blocks(x, x["reach"])
    for yd in range(140, 300, 10):
        bd = ty + yd + 20
        y = _axis("y", bd, yw, float(yd), bt, yt, motors["y"], rails["y"])
        half = GUIDES[y["size"]][2] / 2
        keep = BRACKET[x["frame"]]["wide"] / 2 + 1.0
        others = [*x["rail"], *[(u, s * PILLOW["holes"] / 2) for u in (x["near"], x["far"]) for s in (-1, 1)], *x["foot"]]
        others = [(-u, -v) for u, v in others]                   # in the plate's own x, y
        # the blocks go as far out as they can while their screws miss every other hole in the middle plate
        y["reach"] = next((r for r in (y["reach"] - i for i in range(60)) if r - half >= keep and all(math.hypot(-v - p, u - q) >= (BORE[3] + TAP[4]) / 2 + 1.0 for u, v in _blocks(y, r) for p, q in others)), None)
        if y["reach"]:
            break
    else:
        raise BadJob("stage: the Y guide blocks and the X motor's bracket don't fit under the middle plate")
    y["blocks"] = _blocks(y, y["reach"])
    return {"x": x, "y": y, "plates": {"bw": yw + 40, "bd": bd, "bt": bt, "yw": yw, "yd": float(yd), "yt": yt, "xw": XW, "xd": XW, "xt": xt}}


# ---- the plates' holes
def place(a, u, v):
    """a point of an axis's frame in the plates' own x, y"""
    return (-v, u) if a == "y" else (-u, -v)


def bar_screws(p):
    """(x, y) of the screws that hold the base to its two bars, and their length"""
    return [(s * (p["bw"] / 2 - BAR[0] / 2), y) for s in (-1, 1) for y in (-(p["bd"] / 2 - 25), 0.0, p["bd"] / 2 - 25)], int(p["bt"] + 5)


def cuts(lay):
    """{plate: [cut]}: a cut is {"id", "at": [(x, y)], "d", "z0", "depth" (None: right through)} or {"id", "boxes": [(x0, x1, y0, y1)], "z0", "depth"}"""
    p, out = lay["plates"], {"base": [], "ycar": [], "xcar": []}
    for a, low, up, t_low, t_up in (("y", "base", "ycar", p["bt"], p["yt"]), ("x", "ycar", "xcar", p["yt"], p["xt"])):
        g, b = lay[a], BRACKET[lay[a]["frame"]]
        put = lambda pts: [place(a, u, v) for u, v in pts]
        box = lambda u0, u1, v0, v1: (lambda q: (min(q[0][0], q[1][0]), max(q[0][0], q[1][0]), min(q[0][1], q[1][1]), max(q[0][1], q[1][1])))(put([(u0, v0), (u1, v1)]))
        hold = [(u, s * PILLOW["holes"] / 2) for u in (g["near"], g["far"]) for s in (-1, 1)]
        blind = lambda d: (lambda t: {"z0": t_low - t[1], "depth": t[1]} if t else {"z0": 0.0, "depth": None})(threaded(d, t_low))          # from the top face, where the rails and supports stand
        out[low] += [{"id": f"{a}_rail_holes", "at": put(g["rail"]), "d": TAP[3], **blind(3)}]
        if t_low > g["seat"]:
            inner = g["E"] + b["gap"] - b["foot"] - 1.0
            out[low].append({"id": f"{a}_bracket_seat", "boxes": [box(inner, g["E"] + 1, -b["wide"] / 2 - 1, b["wide"] / 2 + 1)], "z0": 0.0, "depth": t_low - g["seat"]})
        if "gusset" in b:
            v0, v1, deep, _ = b["gusset"]
            out[low].append({"id": f"{a}_bracket_notches", "boxes": [box(g["E"] + b["gap"] - deep - 1, g["E"] + 1, lo, hi) for lo, hi in ((v0 - 0.7, v1 + 0.7), (-v1 - 0.7, -v0 + 0.7))], "z0": 0.0, "depth": None})
        out[low] += [{"id": f"{a}_support_holes", "at": put(hold), "d": TAP[4], **blind(4)}, {"id": f"{a}_bracket_holes", "at": put(g["foot"]), "d": TAP[4], "z0": 0.0, "depth": None}]
        nut = [(0.0, -11.0), (0.0, 11.0)]
        out[up] += [{"id": f"{a}_block_holes", "at": put(g["blocks"]), "d": CLEAR[3], "z0": 0.0, "depth": None}, {"id": f"{a}_block_heads", "at": put(g["blocks"]), "d": BORE[3], "z0": t_up - g["sink"], "depth": g["sink"]},
                    {"id": f"{a}_nut_holes", "at": put(nut), "d": CLEAR[4], "z0": 0.0, "depth": None}, {"id": f"{a}_nut_heads", "at": put(nut), "d": BORE[4], "z0": t_up - 4.4, "depth": 4.4}]
    at, _ = bar_screws(p)
    out["base"] += [{"id": "bar_holes", "at": at, "d": CLEAR[5], "z0": 0.0, "depth": None}, {"id": "bar_heads", "at": at, "d": BORE[5], "z0": p["bt"] - 5.7, "depth": 5.7}]
    return out


def features(cs):
    """the cuts as sketches and features of a design's history"""
    out = []
    for c in cs:
        n, how = c["id"], {"through": True} if c["depth"] is None else {"depth": c["depth"] + (1.0 if c["z0"] > 0 else 0.0)}
        if "at" in c:
            k = {f"{n}{i}": [round(v, 4) for v in xy] for i, xy in enumerate(c["at"])}
            out += [{"id": "s_" + n, "type": "sketch", "plane": "XY", "offset": c["z0"], "points": k, "circles": {"k" + q: [q, c["d"] / 2] for q in k},
                     "constraints": [q for i, (x, y) in k.items() for q in ({"type": "fix", "p": i, "x": x, "y": y}, {"type": "radius", "circle": "k" + i, "r": c["d"] / 2})]},
                    {"id": n, "type": "hole", "sketch": "s_" + n, "circles": ["k" + q for q in k], **how}]
            continue
        for i, (x0, x1, y0, y1) in enumerate(c["boxes"]):
            m = f"{n}_{i}"
            pts = dict(zip("abcd", ([x0, y0], [x1, y0], [x1, y1], [x0, y1])))
            out += [{"id": "s_" + m, "type": "sketch", "plane": "XY", "offset": c["z0"], "points": pts, "lines": {"ab": ["a", "b"], "bc": ["b", "c"], "cd": ["c", "d"], "da": ["d", "a"]}, "constraints": [{"type": "fix", "p": q, "x": x, "y": y} for q, (x, y) in pts.items()]},
                    {"id": m, "type": "extrude", "sketch": "s_" + m, "outer": ["ab", "bc", "cd", "da"], "mode": "cut", **how}]
    return out


def drill(solid, cs):
    """the same cuts all in one go: what a preview does, several times quicker than feature by feature"""
    from build123d import Align, Box, Cylinder, Pos
    low, tools = (Align.CENTER, Align.CENTER, Align.MIN), []
    for c in cs:
        z, h = (-1.0, 1e3) if c["depth"] is None else (c["z0"], c["depth"] + 1) if c["z0"] > 0 else (-1.0, c["depth"] + 1)
        tools += [Pos(x, y, z) * Cylinder(c["d"] / 2, h, align=low) for x, y in c.get("at", ())] + [Pos((x0 + x1) / 2, (y0 + y1) / 2, z) * Box(x1 - x0, y1 - y0, h, align=low) for x0, x1, y0, y1 in c.get("boxes", ())]
    return solid.cut(*tools) if tools else solid


# ---- the small parts someone makes, each in its own frame, flat on z = 0
def _drilled(w, d, h, holes):
    from build123d import Align, Box, Cylinder, Pos
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    return Box(w, d, h, align=low).cut(*[Pos(x, y, -1) * Cylinder(r, h + 2, align=low) for x, y, r in holes])


NUT_DEEP = threaded(4, math.inf)


def spacer_solid(size, high):
    W, _, L1, B, C, *_ = GUIDES[size]
    return _drilled(L1, W, high, [(i * C / 2, k * B / 2, CLEAR[3] / 2) for i in (-1, 1) for k in (-1, 1)])


def packer_solid(high):
    return _drilled(PILLOW["bearing"], PILLOW["long"], high, [(0, s * PILLOW["holes"] / 2, CLEAR[4] / 2) for s in (-1, 1)])


def nut_bracket_solid(high):
    """standing as it hangs: z = 0 at its foot, the screw's hole DROP up, along X; two M4 threads in its top"""
    from build123d import Align, Axis, Box, Cylinder, Pos
    low, h = (Align.CENTER, Align.CENTER, Align.MIN), NUT["holes"] / 2
    lie = lambda r, y, z: Pos(0, y, z) * Cylinder(r, NUT_T + 2).rotate(Axis.Y, 90)
    return Box(NUT_T, NUT_W, high, align=low).cut(lie(NUT["body"] / 2 + 0.25, 0, DROP), *[lie(CLEAR[3] / 2, i * h, DROP + k * h) for i in (-1, 1) for k in (-1, 1)],
                                                  *[Pos(0, y, high - NUT_DEEP[1]) * Cylinder(TAP[4] / 2, NUT_DEEP[1] + 1, align=low) for y in (-11, 11)])


def bar_solid(p):
    at, _ = bar_screws(p)
    return _drilled(BAR[0], p["bd"], BAR[1], [(0, y, TAP[5] / 2) for x, y in at if x > 0])


def made(lay):
    """{file name: (title, solid maker, how many, material, note, sizes)}: parts that are alike on both axes are one file"""
    from . import deliver as DL
    S, out = DL.size, {}
    x, y = lay["x"], lay["y"]
    for a, g in (("x", x), ("y", y)):
        W, _, L1, B, C, *_ = GUIDES[g["size"]]
        A = a.upper()
        h, s, q = g["nut_h"], g["spacer"], g["packer"]
        out[f"{a}_spacer"] = (f"{A} block spacer", functools.partial(spacer_solid, g["size"], s), 4, "Mill all four together, so the plate sits flat.",
                              [S("Length", L1, (-L1 / 2, -W / 2, s), (L1 / 2, -W / 2, s), "bottom"), S("Width", W, (L1 / 2, -W / 2, s), (L1 / 2, W / 2, s), "right"), S("Thickness", s, (-L1 / 2, -W / 2, 0), (-L1 / 2, -W / 2, s), "left")], s)
        out[f"{a}_support_packer"] = (f"{A} support packer", functools.partial(packer_solid, q), 2, "Goes under the screw support.",
                                      [S("Width", 12, (-6, -23.5, q), (6, -23.5, q), "bottom"), S("Length", 47, (6, -23.5, q), (6, 23.5, q), "right"), S("Thickness", q, (-6, -23.5, 0), (-6, -23.5, q), "left")], q)
        out[f"{a}_nut_bracket"] = (f"{A} nut bracket", functools.partial(nut_bracket_solid, h), 1, f"Drill the two holes in the top {NUT_DEEP[1]:g} mm deep and tap them M4, {NUT_DEEP[0]:g} mm of full thread.",
                                   [S("Width", NUT_W, (6, -NUT_W / 2, 0), (6, NUT_W / 2, 0), "bottom"), S("Height", h, (6, NUT_W / 2, 0), (6, NUT_W / 2, h), "right"), S("Screw height", DROP, (6, -NUT_W / 2, 0), (6, 0, DROP), "left"), S("Thickness", NUT_T, (-6, -NUT_W / 2, 0), (6, -NUT_W / 2, 0), "bottom")], None)
    p = lay["plates"]
    out["base_bar"] = ("Base bar", functools.partial(bar_solid, p), 2, "Tap the three holes M5 through.", [S("Width", BAR[0], (-BAR[0] / 2, -p["bd"] / 2, BAR[1]), (BAR[0] / 2, -p["bd"] / 2, BAR[1]), "bottom"), S("Length", p["bd"], (BAR[0] / 2, -p["bd"] / 2, BAR[1]), (BAR[0] / 2, p["bd"] / 2, BAR[1]), "right"),
                                                                                                                S("Thickness", BAR[1], (-BAR[0] / 2, -p["bd"] / 2, 0), (-BAR[0] / 2, -p["bd"] / 2, BAR[1]), "left")], BAR[1])
    return out


# ---- screws
def screws(a, g):
    """every screw of one axis: {"set", "d", "L", "at": under its head (u, v, w), "dir": where it points, "washer", "nut", "through": [parts], "into": part}"""
    W, _, _, _, _, _, _, H, HR, deep, *_ = GUIDES[g["size"]]
    b, up = BRACKET[g["frame"]], g["gap"] + g["t_up"]
    d, n, pcd = b["motor"]
    low = {"y": "base", "x": "ycar"}[a]
    face, out = g["E"] + b["gap"], []
    add = lambda group, d, L, pts, dir_, into, washer=False, nut=False: out.extend({"set": group, "d": d, "L": L, "at": q, "dir": dir_, "into": into, "washer": washer, "nut": nut} for q in pts)
    down, rise = (0, 0, -1), (0, 0, 1)
    add("rail_screws", 3, g["rail_screw"], [(u, v, HR - deep) for u, v in g["rail"]], down, low)
    add("block_screws", 3, g["block_screw"], [(u, v, up - g["sink"]) for u, v in g["blocks"]], down, f"{a}_blocks")
    add("support_screws", 4, g["support_screw"], [(u, s * PILLOW["holes"] / 2, g["packer"] + PILLOW["foot"] + WASHER[4]) for u in (g["near"], g["far"]) for s in (-1, 1)], down, low, washer=True)
    add("bracket_screws", 4, g["foot_screw"], [(u, v, -g["seat"] - T - WASHER[4]) for u, v in g["foot"]], rise, low, washer=True)
    add("motor_screws", d, n, [(face, i * pcd, g["axis"] + k * pcd) for i in (-1, 1) for k in (-1, 1)], (1, 0, 0), None if d == 5 else f"{a}_motor_ends", nut=d == 5)
    add("nut_bracket_screws", 4, _length(4, g["t_up"] - 4.4, NUT_DEEP[0]), [(0, v, up - 4.4) for v in (-11, 11)], down, f"{a}_nut_bracket")
    h = NUT["holes"] / 2
    add("nut_screws", 3, 16, [(-NUT_T / 2, i * h, g["axis"] + k * h) for i in (-1, 1) for k in (-1, 1)], (1, 0, 0), f"{a}_nut")
    return out


SAY = {"rail_screws": "rails to the plate", "block_screws": "carriage and spacers to the guide blocks", "support_screws": "screw supports and packers to the plate", "bracket_screws": "motor bracket, from under the plate", "motor_screws": "motor to its bracket",
       "nut_bracket_screws": "carriage to the nut bracket", "nut_screws": "nut to its bracket"}
MOVING = ("block_screws", "nut_bracket_screws", "nut_screws")


# ---- meshes
def _aim(m, at, dir_):
    """a mesh that stands on z = 0 with its screw pointing down, put where the screw goes"""
    from ..app import hardware as H
    R = {(0, 0, -1): None, (0, 0, 1): ((1, 0, 0), (0, -1, 0), (0, 0, -1)), (1, 0, 0): ((0, 0, -1), (0, 1, 0), (1, 0, 0))}[dir_]
    return H.move(m, *at, R)


def screw_mesh(q, shank_only=False):
    from ..app import hardware as H
    return H.move(_screw(q["d"], q["L"], q["dir"], q["washer"], q["nut"], shank_only), *q["at"])


@functools.lru_cache(maxsize=64)
def _screw(d, L, dir_, washer, nut, shank_only):
    """one screw with its head's seat at the origin: equal screws are made once"""
    from ..app import hardware as H
    rod = H.rod(d / 2, -L, 0.0, 0.1 * d, 20)
    if shank_only:
        return _aim(rod, (0, 0, 0), dir_)
    got = [H.move(rod, 0, 0, -0.001), H.socket_screw(float(d))]
    if washer:
        got.append(H.pipe(CLEAR[d] / 2, 1.125 * d + 0.0, -WASHER[d], -0.002, 0.0, 28))
    if nut:
        got.append(H.move(H.nut(d), 0, 0, -T - 5.0 - H.hexes(d)[2]))
    return _aim(H.join(*got), (0, 0, 0), dir_)


def meshes(a, g, lead):
    """{id: (name, mesh, material, finish, moves)} of one axis in its own frame; moves: "plate", "carriage" or "turn" (the lead screw and what is clamped to it)"""
    from ..app import hardware as H
    from .materials import MOTORS
    W, _, L1, *_ = GUIDES[g["size"]]
    b, A, c, M = BRACKET[g["frame"]], a.upper(), g["axis"], MOTORS[g["motor"]]
    face = g["E"] + b["gap"]
    lie = ((0, 0, 1), (0, 1, 0), (-1, 0, 0))                                   # what is drawn along z goes along u
    back = ((0, 0, -1), (0, 1, 0), (1, 0, 0))
    two = lambda m: H.join(*[H.move(m, 0, s * g["side"]) for s in (-1, 1)])
    four = lambda m: H.join(*[H.move(m, x, s * g["side"]) for x in (-g["reach"], g["reach"]) for s in (-1, 1)])
    rail, _ = H.rail(g["size"], g["length"])
    steel, caps = H.block(g["size"])
    black, bells = H.motor(g["frame"], M["body_mm"], g["shaft_d"] / 2)
    motor = lambda m: H.move(m, face + T, 0, c, back)
    all_ = screws(a, g)
    sets = {k: H.join(*[screw_mesh(q) for q in all_ if q["set"] == k]) for k in SAY}
    u0, u1 = g["screw"]
    starts = max(1, round(lead / 2))
    near, far = g["near"], g["far"]
    half = PILLOW["bearing"] / 2 + COLLAR["wide"] / 2 + 0.2
    collar = H.move(H.collar(8.0, COLLAR["od"], COLLAR["wide"]), rot=lie)
    support = H.pillow_block(PILLOW)
    shaft = H.move(H.rod(g["shaft_d"] / 2, 0.1, g["shaft_l"], 0.4, 32), rot=back)
    up = g["packer"]
    from_z = lambda s: _tess(s)
    out = {"rails": (f"{A} rails, {g['size'][:-1]}", two(rail), "rail_steel", "ground", "plate"), "rail_screws": (f"{A} rail screws", sets["rail_screws"], "8.8_steel", "blackoxide", "plate"),
           "blocks": (f"{A} guide blocks, {g['size']}", four(steel), "rail_steel", "ground", "carriage"), "block_ends": (f"{A} block end caps", four(caps), "black_plastic", "painted", "carriage"),
           "spacer": (f"{A} block spacers", four(H.move(from_z(spacer_solid(g["size"], g["spacer"])), 0, 0, GUIDES[g["size"]][7])), "6061_T6", "ground", "carriage"),
           "support_packer": (f"{A} support packers", H.join(*[H.move(from_z(packer_solid(up)), u) for u in (near, far)]), "6061_T6", "ground", "plate"),
           "supports": (f"{A} screw supports, igus KSTM-08", H.join(*[H.move(support, u, 0, up) for u in (near, far)]), "black_plastic", "painted", "plate"),
           "nut_bracket": (f"{A} nut bracket", H.move(from_z(nut_bracket_solid(g["nut_h"])), 0, 0, c - DROP), "6061_T6", "ground", "carriage"),
           "nut": (f"{A} nut", H.move(H.flange_nut(NUT, 4.02), NUT_T / 2, 0, c, lie), "bronze", "bronze", "carriage"),
           "collars": (f"{A} shaft collars", H.join(*[H.move(collar, far + s * half, 0, c) for s in (-1, 1)]), "8.8_steel", "blackoxide", "turn"),
           "coupling": (f"{A} coupling", H.move(H.coupling(COUPLING, g["shaft_d"], 8.0), g["tip"] - 0.5, 0, c, lie), "6061_T6", "turned", "turn"),
           "bracket": (f"{A} motor bracket, {b['name']}", H.move(H.l_bracket(b, T), face, 0, -g["seat"] - T), "black_plastic" if g["frame"] == 57 else "6061_T6", "painted" if g["frame"] == 57 else "ground", "plate"),
           "motor": (f"{A} motor, {g['motor']}", motor(black), "motor", "painted", "plate"), "motor_ends": (f"{A} motor ends and shaft", H.join(motor(bells), H.move(shaft, face + T, 0, c)), "cast_aluminium", "cast", "plate"),
           "screw": (f"{A} lead screw, 8 mm with {lead:g} mm lead", H.move(H.thread(8.0, 2.0, u1 - u0, "trap", starts, n=20), u0, 0, c, lie), "304_annealed", "turned", "turn")}
    fixed = H.join(*[sets[k] for k in SAY if k not in MOVING and k != "rail_screws"])
    out["fixings"] = (f"{A} bracket, support and motor screws", fixed, "8.8_steel", "blackoxide", "plate")
    out["carriage_screws"] = (f"{A} carriage and nut screws", H.join(*[sets[k] for k in MOVING]), "8.8_steel", "blackoxide", "carriage")
    return out


def _tess(solid, tol=0.02, ang=0.2):
    """a flat-sided or round solid as (vertices, faces, normals), sharp edges kept sharp"""
    import numpy as np
    V, F, N, k = [], [], [], 0
    for face in solid.faces():
        v, f = face.tessellate(tol, ang)
        v, f = np.array([[q.X, q.Y, q.Z] for q in v]), np.array(f, int).reshape(-1, 3)
        g = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        n = np.zeros_like(v)
        for i in range(3):
            np.add.at(n, f[:, i], g)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        V.append(v), F.append(f + k), N.append(n)
        k += len(v)
    return np.concatenate(V), np.concatenate(F), np.concatenate(N)


def pose(a, lay):
    """rotation rows and height of an axis's frame in the world"""
    p = lay["plates"]
    return (((0, -1, 0), (1, 0, 0), (0, 0, 1)), p["bt"]) if a == "y" else (((-1, 0, 0), (0, -1, 0), (0, 0, 1)), p["bt"] + lay["y"]["gap"] + p["yt"])


def bars(lay):
    """(bars, their screws) as meshes in the base's frame"""
    from ..app import hardware as H
    p = lay["plates"]
    at, n = bar_screws(p)
    bar = H.move(_tess(bar_solid(p)), 0, 0, -BAR[1])
    return H.join(*[H.move(bar, s * (p["bw"] / 2 - BAR[0] / 2)) for s in (-1, 1)]), H.join(*[screw_mesh({"d": 5, "L": n, "at": (x, y, p["bt"] - 5.7), "dir": (0, 0, -1), "washer": False, "nut": False}) for x, y in at])


# ---- what it weighs
def weight_kg(a, g, moves):
    """of one axis's hardware that rides on its carriage ("carriage") or sits on its plate ("plate", with the screw and what is clamped to it). Meshes times density; motors, rails and blocks by their makers"""
    from ..app import hardware as H
    from . import vendor as V
    kind = {"8.8_steel": "steel", "304_annealed": "steel", "rail_steel": "steel", "6061_T6": "aluminium", "cast_aluminium": "aluminium", "bronze": "bronze", "black_plastic": "plastic"}
    parts = meshes(a, g, 8.0)
    skip = ("motor", "motor_ends", "rails", "blocks", "block_ends", "bracket")
    kg = sum(H.volume(m) * RHO[kind[mat]] for k, (_, m, mat, _, mv) in parts.items() if k not in skip and (mv == "carriage") == (moves == "carriage"))
    if moves == "carriage":
        return kg + 4 * V.RAIL_BLOCKS[g["size"]]["block_kg"]
    return kg + SHAFT[g["motor"]][2] + 2 * g["length"] / 1000 * GUIDES[g["size"]][12] + H.volume(parts["bracket"][1]) * RHO["steel" if g["frame"] == 57 else "aluminium"]


# ---- does anything touch
LIMIT = 0.1          # mm3 two parts may share: what round things drawn with flat sides cost


def _man(m):
    import manifold3d as M3
    import numpy as np
    import trimesh
    t = trimesh.Trimesh(m[0], m[1], process=False)
    t.merge_vertices(merge_norm=True, merge_tex=True, digits_vertex=5)
    s = M3.Manifold(M3.Mesh(np.asarray(t.vertices, np.float32), np.asarray(t.faces, np.uint32)))
    if s.status() != M3.Error.NoError:
        raise ValueError(f"not a closed solid: {s.status()}")
    return s


def fit(lay, leads, plates, steps=5):
    """Every part against every other, at `steps` places along both travels, and every screw in its hole.
    plates: {"base", "ycar", "xcar"}: solids, or (vertices, faces), in their own frames. -> {"worst": [mm3, part, part], "pairs", "screws", "in_their_holes", "astray": [...]}"""
    import numpy as np
    p, half = lay["plates"], {"x": lay["tx"] / 2, "y": lay["ty"] / 2}
    z = {"base": 0.0, "ycar": p["bt"] + lay["y"]["gap"]}
    z["xcar"] = z["ycar"] + p["yt"] + lay["x"]["gap"]
    rides, body = {"base": "base", "ycar": "ycar", "xcar": "xcar"}, {}
    for k, s in plates.items():
        body[k] = _man(s if isinstance(s, tuple) else _tess(s)).translate((0, 0, z[k]))
    for k, m in zip(("base_bars", "bar_screws"), bars(lay)):
        body[k], rides[k] = _man(m), "base"
    shanks, kinds = [], {}
    for a, low, up in (("y", "base", "ycar"), ("x", "ycar", "xcar")):
        R, z0 = pose(a, lay)
        world = np.c_[np.array(R, float), [0, 0, z0]]
        g = lay[a]
        for k, (_, m, _, _, mv) in meshes(a, g, leads[a]).items():
            if k in ("rail_screws", "fixings", "carriage_screws"):
                continue                                       # one by one below
            body[f"{a}_{k}"], rides[f"{a}_{k}"] = _man(m).transform(world), up if mv == "carriage" else low
        for i, q in enumerate(screws(a, g)):                       # equal screws are made once and put in their places
            k, same = f"{a}_{q['set']}_{i}", (q["d"], q["L"], q["dir"], q["washer"], q["nut"])
            if same not in kinds:
                kinds[same] = [_man(screw_mesh({**q, "at": (0, 0, 0)}, only)) for only in (False, True)]
            whole, shank = (m.translate(tuple(map(float, q["at"]))).transform(world) for m in kinds[same])
            body[k], rides[k] = whole, up if q["set"] in MOVING else low
            shanks.append((k, q, shank))
    into = {k: q["into"] for k, q, _ in shanks}
    box = {k: np.array(m.bounding_box()).reshape(2, 3) for k, m in body.items()}
    worst, pairs = (0.0, "", ""), 0
    place_ = {"base": lambda i, j: np.zeros(3), "ycar": lambda i, j: np.array([0, i, 0.0]), "xcar": lambda i, j: np.array([j, i, 0.0])}
    names = list(body)
    along = np.linspace(-1, 1, steps)
    B = np.array([box[k] for k in names])
    far = {"base": np.zeros(3), "ycar": np.array([0, half["y"], 0.0]), "xcar": np.array([half["x"], half["y"], 0.0])}
    lo, hi = (B[:, e] + s * np.array([far[rides[k]] for k in names]) for e, s in ((0, -1), (1, 1)))          # the room each part sweeps through
    for n, k in enumerate(names):
        pairs += len(names) - n - 1
        for m in n + 1 + np.flatnonzero((lo[n] < hi[n + 1:]).all(1) & (lo[n + 1:] < hi[n]).all(1)):
            q = names[m]
            if into.get(k) == q or into.get(q) == k or {k, q} == {"bar_screws", "base_bars"}:
                continue
            ra, rb = rides[k], rides[q]
            ys = along * half["y"] if (ra == "base") != (rb == "base") else (0.0,)
            xs = along * half["x"] if (ra == "xcar") != (rb == "xcar") else (0.0,)
            for i in ys:
                for j in xs:
                    d = place_[rb](i, j) - place_[ra](i, j)
                    if (box[k][0] < box[q][1] + d).all() and (box[q][0] + d < box[k][1]).all():
                        v = (body[k] ^ body[q].translate(tuple(d))).volume()
                        if v > worst[0]:
                            worst = (v, k, q)
    good, astray = 0, []
    for k, q, m in shanks:                                        # in a made part the thread's share of the screw is what is left outside the tap drill
        t = q["into"]
        ok = True
        if t:
            v = (m ^ body[t]).volume()
            ok = v > 0.01
            if t in ("base", "ycar", "xcar") or t.endswith("nut_bracket"):
                share = 1 - (TAP[q["d"]] / q["d"]) ** 2
                bite = v / (math.pi / 4 * q["d"] ** 2 * share)
                ok = 1.0 * q["d"] <= bite <= 0.95 * q["L"] * 1.15
                if (m - body[t]).is_empty():
                    ok = False
        good += ok
        if not ok:
            astray.append(k)
    return {"worst": [round(worst[0], 3), worst[1], worst[2]], "pairs": pairs, "screws": len(shanks), "in_their_holes": good, "astray": astray}


# ---- lists
def buy(lay, chosen):
    from . import deliver as DL
    out, count = [], {}
    for a in "xy":
        g, c, A = lay[a], chosen[a], a.upper()
        b, size = BRACKET[g["frame"]], g["size"]
        L = g["screw"][1] - g["screw"][0]
        out += [DL.item(f"{A} motor", 1, f"StepperOnline {c['motor']}, with a driver set to {c['run_current_a']:g} A"), DL.item(f"{A} motor bracket", 1, f"{b['name']}, {b['what']}"),
                DL.item(f"{A} guide rail", 2, f"HIWIN {size[:-1]}R, {g['length']:g} mm long"), DL.item(f"{A} guide block", 4, f"HIWIN {size}", "Two on each rail."),
                DL.item(f"{A} lead screw", 1, f"Tr8, {c['lead_mm']:g} mm lead, cut to {L:g} mm"),
                DL.item(f"{A} nut", 1, "Pololu 2688, Tr8 with 8 mm lead" if c["lead_mm"] == 8 else f"Bronze Tr8, {c['lead_mm']:g} mm lead, 22 mm flange, four holes on an 11.5 mm square",
                        "" if c["lead_mm"] == 8 else "The maker's drawing we used is for the 8 mm lead. Check the one you buy before you drill its bracket."),
                DL.item(f"{A} coupling", 1, f"Ruland {'FCMR19-8-5-A' if g['shaft_d'] == 5 else 'FCMR19 size'}, {g['shaft_d']:g} to 8 mm, 19.1 mm across, 31.8 mm long")]
    out += [DL.item("Screw support", 4, "igus KSTM-08", "Two for each screw."), DL.item("Shaft collar", 4, "Ruland MCL-8-F, 8 mm", "One each side of the far support on each screw: they take the push and pull.")]
    for a in "xy":
        for q in screws(a, lay[a]):
            k = (q["d"], q["L"])
            count.setdefault(k, {}).setdefault(SAY[q["set"]], [0, 0, 0])
            r = count[k][SAY[q["set"]]]
            r[0] += 1
            r[1] += q["washer"]
            r[2] += q["nut"]
    at, n = bar_screws(lay["plates"])
    count.setdefault((5, n), {})["base to its bars"] = [len(at), 0, 0]
    for (d, n), use in sorted(count.items()):
        say = "; ".join(f"{r[0]} for the {w}" if not w.startswith(("carriage", "base")) else f"{r[0]}, {w}" for w, r in use.items())
        out.append(DL.item(f"Cap screw M{d} x {n}", sum(r[0] for r in use.values()), f"ISO 4762, M{d} x {n}", say[:1].upper() + say[1:] + "."))
    w = sum(r[1] for use in count.values() for r in use.values())
    out.append(DL.item("Washer M4", w, "ISO 7089, M4", "Under the heads on the supports and motor brackets."))
    m5 = sum(r[2] for use in count.values() for r in use.values())
    if m5:
        out.append(DL.item("Nut M5", m5, "ISO 4032, M5", "Behind the NEMA 23 motor's flange."))
    return out


def todo(lay):
    p, x, y = lay["plates"], lay["x"], lay["y"]
    out = ["Drill and tap the plates after cutting. The cutting files hold the outlines; the solids and drawings have every hole."]
    deep = [f"M{d} {t[1]:g} mm for {t[0]:g} mm of full thread" for d in (3, 4) for t in [threaded(d, p["bt"])] if t]
    if deep:
        out.append(f"In the base, the rails' and screw supports' threads stop inside the plate. Drill {' and '.join(deep)}, and use a form C tap, the kind for blind holes.")
    if p["bt"] > SEAT:
        out.append(f"Mill the seat for the Y motor bracket in the underside of the base, {p['bt'] - SEAT:g} mm deep.")
    if p["yt"] > SEAT:
        out.append(f"Mill the seat for the X motor bracket in the underside of the middle plate, {p['yt'] - SEAT:g} mm deep.")
    return [*out, "Screw each motor to its bracket first, then the bracket to the plate from below.", "Fix the Y spacers and blocks to the middle plate before its X rails: the rails cover some of the screws.",
            f"Slide the motor brackets until the screw turns freely, then tighten. The screws sit {y['axis']:g} mm above the base and {x['axis']:g} mm above the middle plate.", "Set each pair of rails parallel before you tighten them fully.",
            "Clamp one collar on each side of the far screw support, with no end play."]
