"""The second CADGenBench sample (seed 20270103, the first 16 tasks excluded): jobs and dimension lists, used by bench_cadgenbench.py --sample fresh.

Written by an agent (Claude) that read the drawings and the edit requests. FIRST holds the one-shot answers: they were committed before they were run and are not edited afterwards.
Nothing of the benchmark's is stored here: no drawing, no input file, no prompt text beyond a short description of the reading."""
import math

from bench_cadgenbench import E, face, round_

R2 = math.sqrt(0.5)
DEG = math.pi / 180


def polar(r, deg, c=(0.0, 0.0)):
    return c[0] + r * math.cos(deg * DEG), c[1] + r * math.sin(deg * DEG)


def sketch(sid, loops, plane="XY", offset=None, attempt=2):
    """a fully constrained sketch from known coordinates. loops: {prefix: [(x, y) or (x, y, (cx, cy), +1 | -1), ...]}; a third item makes the segment leaving that corner an arc about that centre
    (+1 counter-clockwise). Corners are fixed; of an arc's centre one coordinate is fixed and the other follows from the two ends. Returns (feature, {prefix: [names]})"""
    P, L, A, C, names = {}, {}, {}, [], {}
    for pre, pts in loops.items():
        names[pre] = []
        for k, p in enumerate(pts):
            P[f"{pre}{k}"] = [float(p[0]), float(p[1])]
            C.append({"type": "fix", "p": f"{pre}{k}", "x": float(p[0]), "y": float(p[1])})
        for k, p in enumerate(pts):
            a, b, n = f"{pre}{k}", f"{pre}{(k + 1) % len(pts)}", f"{pre}_{k}"
            names[pre].append(n)
            if len(p) == 2:
                L[n] = [a, b]
                continue
            q, (c, turn) = pts[(k + 1) % len(pts)], p[2:]
            P[n + "c"] = [float(c[0]), float(c[1])]
            A[n] = [n + "c"] + ([a, b] if turn > 0 else [b, a])
            up = abs(q[1] - p[1]) > abs(q[0] - p[0])
            if attempt == 1:                # the first attempt's mistake: fix with one coordinate pins the other too, so the arc's own equation was one too many and PHLASMA refused the sketch
                C.append({"type": "fix", "p": n + "c", **({"x": float(c[0])} if up else {"y": float(c[1])})})
                continue
            P[n + "g"] = [float(c[0]), float(c[1]) + 1] if up else [float(c[0]) + 1, float(c[1])]
            C += [{"type": "fix", "p": n + "g", "x": P[n + "g"][0], "y": P[n + "g"][1]}, {"type": "vertical" if up else "horizontal", "a": n + "c", "b": n + "g"}]
    f = {"id": sid, "type": "sketch", "plane": plane, "points": P, "lines": L, "arcs": A, "constraints": C}
    if offset:
        f["offset"] = offset
    return f, names


# ------------------------------------------------------------------------------------------------ 128: stepped hub
def g128(attempt=2):
    """axis z, open face at z = 0, small end at the top; seen from the small end, x right, y up, as in the left-hand view"""
    prof = [(184, 0), (365, 0), (365, 60), (305, 60), (305, 90), (275, 111.01), (275, 164.99), (225, 200), (225, 300), (125, 370.02), (50, 370.02), (50, 320.02), (120, 320.02), (120, 200), (184, 200)]
    # the revolve turns about a line of the sketch; the sketch is on XZ, so x is the radius and y the height
    s, n = sketch("profile", {"p": prof}, "XZ", attempt=attempt)
    s["points"].update(ax0=[0, 0], ax1=[0, 100])
    s["lines"]["axis"] = ["ax0", "ax1"]
    s["constraints"] += [{"type": "fix", "p": "ax0", "x": 0, "y": 0}, {"type": "fix", "p": "ax1", "x": 0, "y": 100}]
    F = [s, {"id": "body", "type": "revolve", "sketch": "profile", "outer": n["p"], "axis": "axis"}]
    a0, sweep, O = 28.68, 30.14, (0.0, 0.0)
    for k in range(8):
        a, b = a0 + 45 * k, a0 + 45 * k + sweep
        q, m = sketch(f"slot{k}s", {"q": [(*polar(347, a), O, 1), (*polar(347, b), polar(335, b), 1), (*polar(323, b), O, -1), (*polar(323, a), polar(335, a), 1)]}, attempt=attempt)
        F += [q, {"id": f"slot{k}", "type": "extrude", "sketch": q["id"], "outer": m["q"], "depth": 60, "mode": "cut"}]
    floor = math.sqrt(365 ** 2 - 18 ** 2) - 19.56
    for k, a in enumerate((21.66, 201.66)):
        d, t = polar(1, a), polar(1, a + 90)
        q, m = sketch(f"notch{k}s", {"q": [(r * d[0] + w * t[0], r * d[1] + w * t[1]) for r, w in ((floor, -18), (400, -18), (400, 18), (floor, 18))]})
        F += [q, {"id": f"notch{k}", "type": "extrude", "sketch": q["id"], "outer": m["q"], "depth": 60, "mode": "cut"}]
    frustum = lambda r, s, h: math.pi * h * (r * r + r * s + s * s) / 3
    body = frustum(365, 365, 60) + frustum(305, 305, 30) + frustum(305, 275, 21.01) + frustum(275, 275, 53.98) + frustum(275, 225, 35.01) + frustum(225, 225, 100) + frustum(225, 125, 70.02)
    body -= frustum(184, 184, 200) + frustum(120, 120, 120.02) + frustum(50, 50, 50)
    slot = 335 * 24 * sweep * DEG + math.pi * 144
    notch = 18 * math.sqrt(365 ** 2 - 18 ** 2) + 365 ** 2 * math.asin(18 / 365) - 36 * floor
    vol = body - 60 * (8 * slot + 2 * notch)
    hole = lambda i, d, depth, z, **k: {"id": i, "type": "holes", "d_mm": d, "depth_mm": depth, "axis": "z", "at": [[0, 0, z]], **k}
    boss = lambda d, L: {"id": f"step {d}", "type": "bosses", "d_mm": d, "length_mm": L, "axis": "z", "at": [[0, 0, 0]]}
    reqs = [{"id": "height", "type": "bbox", "size_mm": [730, 730, 370.02]}, {"type": "bodies", "count": 1}, {"id": "volume by hand", "type": "volume", "value_mm3": vol},
            hole("bore 368", 368, 200, 100), hole("bore 240", 240, 120.02, 260), hole("bore 100", 100, 50, 345),
            boss(610, 30), boss(550, 53.98), boss(450, 100), {"id": "flange 730", "type": "radius", "r_mm": 365, "kind": "convex"},
            {"id": "slot ends R12", "type": "radius", "r_mm": 12, "kind": "concave", "count": 16}, {"id": "slot outer R347", "type": "radius", "r_mm": 347, "kind": "concave"}, {"id": "slot inner R323", "type": "radius", "r_mm": 323, "kind": "convex"},
            *[{"id": f"plane {n} {o}", "type": "plane", "normal": n, "offset_mm": o} for n, o in (("+z", 60), ("+z", 370.02), ("-z", 0), ("-z", -200), ("-z", -320.02))]]
    c35, s35 = math.cos(35 * DEG), math.sin(35 * DEG)
    cone = lambda r0, z0, t: [q for a in (0, 77, 200) for q in face((*polar(r0 - t, a), z0 + t * math.tan(35 * DEG)), (*polar(s35, a), c35))]
    sl = [a0 + 45 * k for k in range(8)]
    probes = [("370.02 over all", face((90, 0, 370.02), (0, 0, 1)) + face((250, 0, 0), (0, 0, -1))), ("320.02", face((80, 0, 320.02), (0, 0, -1))), ("200 (bore 368)", face((150, 0, 200), (0, 0, -1))),
              ("300 and 250, 35 deg", cone(225, 300, 2) + cone(225, 300, 98)), ("200 and 450, 35 deg", cone(275, 164.99, 2) + cone(275, 164.99, 48)), ("90, 111.01, 35 deg", cone(305, 90, 1) + cone(305, 90, 29)),
              ("60", face((315, 0, 60), (0, 0, 1))), ("dia 730", round_(0, 0, 30, 365, True, a0=35)), ("dia 610", round_(0, 0, 75, 305, True)), ("dia 550", round_(0, 0, 140, 275, True)), ("dia 450", round_(0, 0, 250, 225, True)),
              ("dia 250 at the top", [(*polar(125 - 1.5, 40), 370.0, True), (*polar(125 + 1.5, 40), 370.0, False)]),
              ("dia 100", round_(0, 0, 345, 50, False)), ("dia 240", round_(0, 0, 260, 120, False)), ("dia 368", round_(0, 0, 100, 184, False)),
              ("8 slots on dia 670, R12 (width 24)", [q for a in sl for z in (1, 59) for s, r in ((1, 347), (-1, 323)) for q in ((*polar(r - s * E, a + 15), z, False), (*polar(r + s * E, a + 15), z, True))]),
              ("slots start at 28.68 deg and 45 apart", [q for a in sl for q in ((*polar(335, a - (12 - E) / 335 / DEG), 30, False), (*polar(335, a - (12 + 2 * E) / 335 / DEG), 30, True))]),
              ("slots 30.14 deg long, 14.86 between", [q for a in sl for q in ((*polar(335, a + sweep + (12 - E) / 335 / DEG), 30, False), (*polar(335, a + sweep + (12 + 2 * E) / 335 / DEG), 30, True))]),
              ("slot at 31.18 deg from the vertical", [(*polar(335, 270 - 31.18 + 1.9), 30, False), (*polar(335, 270 - 31.18 + 2.2), 30, True)]),
              ("2 notches 36 wide at 21.66 deg", [(*[r * d + w * t for d, t in zip(polar(1, a), polar(1, a + 90))], z, s) for a in (21.66, 201.66) for z in (1, 59) for r in (355,) for w, s in ((18 - E, False), (18 + E, True), (-18 + E, False), (-18 - E, True))]),
              ("notches 19.56 deep", [(*polar(floor + e, a), 30, s) for a in (21.66, 201.66) for e, s in ((E, False), (-E, True))]),
              ("R68: no drawn edge has this radius", [])]
    return {"verb": "feature_tree", "job": {"name": "g128", "features": F, "requirements": reqs}, "probes": probes,
            "uncertain": "the sheet carries a dimension R68.00 whose arrow ends 68 mm from the axis where no line is drawn, and neither the section nor the shaded views show such an edge; left out of the part",
            "unstated": "19.56 is taken to the corner of the notch (that puts its floor at radius 345.00)"}


FIRST = {128: lambda: g128(1)}
SECOND = {128: g128}          # after PHLASMA's own error messages, same dimension list
NOT_BUILT = {
    111: "not attempted to the end. Arc outlines exist now, but the depth of some 30 kidney grooves, the lugs of details B and C and the oil groove of the side view cannot be read with certainty from this sheet, and nothing was submitted",
    113: "formed sheet metal given as a flat pattern with bend lines: 45 and 90 degree bends, a 180 degree R2 hem and three indented gussets. No verb folds a flat pattern",
    120: "thin-walled housing (1.5 mm wall following a drafted, filleted outside): no shell, and fillets where features meet cannot be named",
    127: "casting with a blended transition from a rectangular box to a round neck (smooth loft), shell, and fillets where features meet",
    129: "flat pattern with ten bend lines, two of them at 30 degrees: no verb folds a flat pattern",
    145: "not attempted to the end: the eight roller seats are dimensioned in an unrotated pictorial view (27.32, 8.76, 2.50, 16.32 and 139.09 degrees) and could not be read with certainty",
    147: "impeller: a 2 mm fillet where each blade meets the domed disc (an edge made by two features, which has no name), and 2 degree draft on a blade outline with sharp corners at arcs, which draft refuses"}


# ------------------------------------------------------------------------------------------------ the 8 edits, first attempt
def edits_first():
    h, x0 = 8.0, 6.928203230275
    hexagon = [[h * math.sin(60 * k * DEG), -69.5 + h * math.cos(60 * k * DEG)] for k in range(6)]
    prism = {"op": "fillet", "r": 1, "edges": ">Z", "item": {"op": "fillet", "r": 1, "edges": "|Z", "item": {"prim": "extrude", "outline": hexagon, "h": 1.205980500731}}, "at": [0, 0, 29.5]}
    hole = lambda z: {"select": {"d_mm": 5, "at": [61.257, 31, z], "axis": "y"}}
    return {
        204: {"ops": [{"op": "move_hole", **hole(12), "by": [0, 0, 3]}, {"op": "move_hole", **hole(-12), "by": [0, 0, -3]}], "dv": 0.0, "no_expect": True,
              "probes": [("holes 30 apart", [q for z in (15, -15) for q in round_(61.257, 31.0, z, 2.5, False, "y")]), ("old holes filled", [(61.257, 31.0, s * 10.5, True) for s in (1, -1)])],
              "reading": "the two holes at the far end are 24 mm apart in the file, not 20 as the request says; moved to the 30 asked for, 3 mm each. Uncertain: '+10' would give 34"},
        211: {"ops": [{"op": "move_face", "select": {"normal": "+z", "offset_mm": 90.4636, "within": [[-60, -48, 90.4], [81, 73, 90.5]]}, "by_mm": 10}], "dv": 5523.1936 * 10,
              "probes": [("top at +10", face((10, 12.45, 100.4636), (0, 0, 1)) + face((10, 47.5, 100.4636), (0, 0, 1))), ("pockets carried up", [(10, 30, 95, False), (10, -5, 95, False)])], "reading": ""},
        215: {"ops": [{"op": "move_face", "select": {"normal": "-y", "offset_mm": 32.0243, "within": [[-19, -32.1, -14], [10, -32, 14]]}, "by_mm": 1}], "dv": math.pi * 13.852759 ** 2,
              "probes": [("disc face out 1", face((6, -33.0243, 0), (0, -1, 0))), ("disc dia kept", round_(-4.2273, -32.5, 0, 13.85276, True, "y")), ("neck kept", [(-4.2273 + 12.5, -30, 0, False)])],
              "reading": "thickened outward (towards -Y); inward would cover 1 mm of the neck instead"},
        246: {"ops": [{"op": "cut", "tree": {"prim": "box", "size": [16, 17, 4], "at": [0, -69.5, 31.5]}}, {"op": "add", "tree": prism}], "dv": -(3 * math.sqrt(3) / 2 * 64 - 6 * (math.tan(math.pi / 6) - math.pi / 6)),
              "probes": [("top down 1", face((0, -69.5, 30.706), (0, 0, 1))), ("R1 rim kept", face((x0 - 1 + R2, -69.5, 29.706 + R2), (R2, 0, R2)) + face((-(x0 - 1 + R2), -69.5, 29.706 + R2), (-R2, 0, R2))),
                         ("sides kept", face((x0, -69.5, 29.45), (1, 0, 0)) + face((x0, -69.5, 29.55), (1, 0, 0))), ("lower blend kept", [(0, -69.5, 29.5, True)])],
              "reading": "the boss is cut off at 29.5 and its top rebuilt 1 mm lower with the same R1 rim"}}


EDIT_NOT_BUILT = {
    201: "the pocket walls end in R6 corners, an R3 roof fillet and an R1 mouth fillet, and one wall of each is a cylinder: move_face pushes the flat face out alone and would leave grooves beside it",
    203: "an evenly spaced 5-blade wheel from a 7-blade one: blades can be removed but not re-spaced (no operation repeats an existing feature)",
    212: "the flange outline is 30 arcs; step_edit fillets full circles only",
    249: "each rib is blended into a curved floor by B-spline fillets and has an R2 edge below; move_face would leave steps beside them"}


def outline_probes(src, at, r):
    """two points on every edge of the outline of the face at `at`, moved to where a ball of radius r leaves the surface. Read from the input with OpenCascade, no PHLASMA code"""
    from build123d import Vector, import_step
    s = import_step(src).solids()[0]
    f = min((x for x in s.faces() if abs(x.center().Z - at[2]) < 1e-3 and x.area > 5000), key=lambda x: abs(x.normal_at().Z - 1))
    out = []
    for e in f.outer_wire().edges():
        for t in (0.3, 0.7):
            p, d = e.position_at(t), e.tangent_at(t)
            n = Vector(d.Y, -d.X, 0).normalized()
            n = n if f.is_inside(p - n * 0.05) else -n
            u = (n + Vector(0, 0, 1)).normalized()
            out += face(tuple(p - (n + Vector(0, 0, 1)) * r + u * r), tuple(u))
    return out


def edits_after():
    """212 once step_edit could round a whole outline. The outline is 40 arcs that run into each other, so Pappus gives the metal removed: (1 - pi/4) r^2 (L - 2 pi e), e = r (10 - 3 pi) / (12 - 3 pi)"""
    z, r, L = 40.678467, 2.0, 786.9930177572      # L: the length of the outline in the input file
    e = r * (10 - 3 * math.pi) / (12 - 3 * math.pi)
    at = [-39.655, -111.089, z]
    return {212: {"ops": [{"op": "fillet", "select": {"face": {"kind": "plane", "normal": "+z", "offset_mm": z, "within": [[-126, -116, 40.6], [126, 125, 40.7]], "at": at}, "loop": "outer"}, "r_mm": r}],
                  "dv": -(1 - math.pi / 4) * r * r * (L - 2 * math.pi * e),
                  "probes": lambda src: [("R2 all along the outline", outline_probes(src, at, r))], "reading": "+Y of the request is +Z in the file"}}
