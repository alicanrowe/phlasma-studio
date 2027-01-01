"""Second round on drawings and edit requests: what the fresh CADGenBench sample showed PHLASMA could not say, or said ok to without doing.

  move(...)   `step_edit` move_face on a wall or boss whose neighbours are fillets, chamfers or drafted walls. Only the flat face is pushed, so a groove, ridge or ledge is left where
              the neighbour was: not the edit anyone asks for ("bring the wall in by 3 mm", "make the boss 1 mm lower")
  rim(...)    `step_edit` fillet round a whole outline, not just a full circle
  foot(...)   `feature_tree` fillet on the edge where two features meet, which neither sketch draws
  wavy(...)   `part_check` volume of a strip with spline faces (added later in the round, frozen at de69d05). Shifting a curve sideways by t sweeps t times its width, whatever the curve
  fold(...)   `fold`: a flat pattern with bend lines, folded. Sizes come from plane trigonometry on the middle of the sheet, written here and not taken from PHLASMA
Before the round `rim`, `foot` and `fold` were all refused; the baseline records that."""
import math

import build123d as bd

from tests.breakit.cases_cadgen import call, stated, step_of
from tests.breakit.harness import Case

PI, K = math.pi, 0.33
CORNER = 1 - PI / 4                               # area of a fillet's corner piece over r^2
OFF = (10 - 3 * PI) / (12 - 3 * PI)               # its centroid's distance from the corner, over r


def edit(shape, ops, dv=None, reqs=None):
    return call("step_edit", {"step": step_of(shape), "ops": ops, **({"expect": {"volume_delta_mm3": dv}} if dv is not None else {}), **({"requirements": reqs} if reqs else {})})


# ------------------------------------------------------------------------------------------------ faces that do not stand alone
def block():
    return bd.Pos(0, 0, 10) * bd.Box(80, 60, 20)


def pocket(r):
    """a 40 x 30 pocket 12 deep in the top of the block, its four upright corners rounded r (0: square)"""
    p = bd.Pos(0, 0, 14) * bd.Box(40, 30, 12)
    return block() - (bd.fillet(p.edges().filter_by(bd.Axis.Z), r) if r else p)


def boss(rim=0.0, chamfer=0.0):
    b = bd.Pos(0, 0, 25) * bd.Box(30, 20, 10)
    top = b.edges().group_by(bd.Axis.Z)[-1]
    return block() + (bd.fillet(top, rim) if rim else bd.chamfer(top, chamfer) if chamfer else b)


WALL = lambda by: [{"op": "move_face", "select": {"normal": "-x", "offset_mm": -20}, "by_mm": by}]
TOP = lambda by: [{"op": "move_face", "select": {"normal": "+z", "offset_mm": 30}, "by_mm": by}]


def rib(r):
    """a rib 6 x 40 x 15 standing on the block, filleted r along both feet"""
    s = block() + bd.Pos(0, 0, 27.5) * bd.Box(6, 40, 15)
    return bd.fillet([e for e in s.edges().filter_by(bd.Axis.Y) if abs(abs(e.center().X) - 3) < 1e-6 and abs(e.center().Z - 20) < 1e-6], r)


def drafted():
    """a boss with 10 degree walls: raising its top straight up leaves a kink, not a taller drafted boss"""
    return block() + bd.extrude(bd.Pos(0, 0, 20) * bd.Rectangle(30, 20), 10, taper=10)


# ------------------------------------------------------------------------------------------------ the volume of spline faces
def wavy(t, hole=0.0):
    """a strip 40 wide, 10 deep, t thick (measured along y), both faces the same spline; volume 400 t, less pi d^2 / 4 t for a hole drilled along y"""
    P = [(x / 2, 2 * math.sin(x / 4)) for x in range(81)]
    a, b = bd.Spline(*P), bd.Spline(*[(x, y + t) for x, y in P])
    s = bd.extrude(bd.make_face(bd.Wire([a, bd.Line(a @ 1, b @ 1), b, bd.Line(b @ 0, a @ 0)])), 10)
    return s - bd.Pos(20, 0, 5) * bd.Rot(90, 0, 0) * bd.Cylinder(hole / 2, 40) if hole else s


def strip(t, says, hole=0.0):
    return stated(wavy(t, hole), [{"type": "volume", "value_mm3": says}, {"type": "bodies", "count": 1}] + ([{"type": "holes", "d_mm": hole, "count": 1, "through": True}] if hole else []))


# ------------------------------------------------------------------------------------------------ a whole outline
def lobed():
    """plate 10 thick, outline of arcs that run smoothly into each other: a dia 60 disc with two R8 ears at x = +-36, R12 blends between, and a dia 20 bore"""
    R, e, q, c = 30.0, 8.0, 12.0, 36.0
    d1, d2 = R + q, e + q                                          # blend centre: d1 from the disc's centre, d2 from the ear's
    x = (c * c + d1 * d1 - d2 * d2) / (2 * c)
    y = math.sqrt(d1 * d1 - x * x)
    t1, t2 = (R / d1 * x, R / d1 * y), (c + e / d2 * (x - c), e / d2 * y)
    pts = [(t2[0], -t2[1]), (c + e, 0), t2, (x - q * math.cos((math.atan2(y - t2[1], x - t2[0]) + math.atan2(y - t1[1], x - t1[0])) / 2),
                                            y - q * math.sin((math.atan2(y - t2[1], x - t2[0]) + math.atan2(y - t1[1], x - t1[0])) / 2)), t1, (0, R)]
    half = [*pts, *[(-a, b) for a, b in pts[-2::-1]]]              # the upper side from the right ear's foot to the left one's
    low = [(a, -b) for a, b in half[3:-3]][::-1]                   # the lower side from the left ear back
    ring = half + low
    arcs = [bd.Edge.make_three_point_arc(*[(*ring[(2 * k + j) % len(ring)], 0) for j in range(3)]) for k in range(len(ring) // 2)]
    wire = bd.Wire(arcs)
    plate = bd.extrude(bd.Face(wire), 10, dir=(0, 0, 1)) - bd.Pos(0, 0, 5) * bd.Cylinder(10, 10)
    return plate, wire.length


def rim(r=2, loop="outer", sel=None, by_hand=None):
    s, L = lobed()
    dv = -CORNER * r * r * (L - 2 * PI * OFF * r)                  # Pappus along a smooth closed outline that turns once
    return edit(s, [{"op": "fillet", "select": {"face": sel or {"normal": "+z", "offset_mm": 10}, "loop": loop}, "r_mm": r}], dv if by_hand is None else by_hand)


# ------------------------------------------------------------------------------------------------ edges made by two features
def disc(r, z0, h, sid, fid, **k):
    return [{"id": sid, "type": "sketch", "plane": "XY", "offset": z0, "points": {"c": [0, 0]}, "circles": {"o": ["c", r]}, "constraints": [{"type": "fix", "p": "c", "x": 0, "y": 0}, {"type": "radius", "circle": "o", "r": r}]},
            {"id": fid, "type": "extrude", "sketch": sid, "circle": "o", "depth": h, **k}]


def side_boss(r, h, x=0.0):
    """a dia 2r boss standing out of the side of the dia 60 disc, along +X from the axis, at height 10: the foot is a saddle curve"""
    return [{"id": "s3", "type": "sketch", "plane": "YZ", "offset": x, "points": {"c": [0, 10]}, "circles": {"o": ["c", r]}, "constraints": [{"type": "fix", "p": "c", "x": 0, "y": 10}, {"type": "radius", "circle": "o", "r": r}]},
            {"id": "side", "type": "extrude", "sketch": "s3", "circle": "o", "depth": h}]


def foot(feats, edges, r=2.0, vol=None, reqs=()):
    return call("feature_tree", {"name": "foot", "features": [*feats, {"id": "f", "type": "fillet", "edges": edges, "r": r}],
                                 "requirements": [{"type": "bodies", "count": 1}, *reqs, *([{"type": "volume", "value_mm3": vol, "tol_pct": 1e-4}] if vol else [])]})


TWO = disc(30, 0, 20, "s1", "base") + disc(10, 20, 15, "s2", "boss")
MEET = [{"of": "base", "meets": "boss"}]
TWO_V = PI * 900 * 20 + PI * 100 * 15
CYL = [{"type": "bosses", "d_mm": 60, "count": 1}, {"type": "bosses", "d_mm": 20, "count": 1}]


# ------------------------------------------------------------------------------------------------ folded sheet
def allow(r, t, deg):
    return (r + K * t) * math.radians(deg)


def fold(outline, t, bends, reqs, holes=(), fixed=(5, 5), **kw):
    return call("fold", {"name": "f", "t": t, "k": K, "outline": outline, "holes": list(holes), "bends": bends, "fixed": list(fixed), "requirements": [{"type": "bodies", "count": 1}, *reqs], **kw})


def rect(x, y):
    return [[0, 0], [x, 0], [x, y], [0, y]]


A90 = allow(3, 2, 90)
L1, L2 = 60 - A90 / 2, 40 - A90 / 2                                # an L from a 100 x 40 x 2 blank, bend centred at x = 60, R3 inside
L_V = 40 * 2 * (L1 + L2) + PI / 2 * 4 * 2 * 40
L_BOX = {"id": "size", "type": "bbox", "min_mm": [0, 0, 0], "max_mm": [L1 + 5, 40, 5 + L2]}
L_BEND = [{"id": "b1", "line": [[60, 0], [60, 40]], "angle": 90, "r": 3, "dir": "up"}]
VOL = lambda v: {"id": "volume", "type": "volume", "value_mm3": v, "tol_pct": 1e-4}


def bend(x, deg, r, way, y=30, **k):
    return {"id": f"b{x}", "line": [[x, 0], [x, y]], "angle": deg, "r": r, "dir": way, **k}


def jog():
    """120 x 30 x 3, up 30 degrees at 40 and down 30 at 80, R2: two level pieces and a slope"""
    a, s, c, m = allow(2, 3, 30), .5, math.cos(PI / 6), 2 + 1.5
    flat, mid = 40 - a / 2, 40 - a
    return [bend(40, 30, 2, "up"), bend(80, 30, 2, "down")], [
        {"id": "size", "type": "bbox", "min_mm": [0, 0, 0], "max_mm": [2 * flat + mid * c + 2 * m * s, 30, mid * s + 2 * m * (1 - c) + 3]}, VOL(30 * 3 * (2 * flat + mid) + 2 * PI / 6 * m * 3 * 30)]


def relief():
    """the L with a dia 6 relief hole centred on the bend line, so its edge runs over the bend: what is left of the bend is its blank area turned at the middle radius"""
    half = A90 / 2
    seg = lambda h: 9 * math.acos(h / 3) - h * math.sqrt(9 - h * h)               # area of the circle past the bend's tangent line
    in_bend = PI * 9 - 2 * seg(half)
    v = 2 * (40 * (L1 + L2) - 2 * seg(half)) + (40 * A90 - in_bend) * (PI / 2) / A90 * 4 * 2
    return fold(rect(100, 40), 2, L_BEND, [L_BOX, VOL(v)], [{"d": 6, "at": [60, 20]}])


CASES = [
    # ---- dev
    Case("cadgen2/pocket-wall-leaves-grooves", "step_edit", "bad", "a pocket wall between R6 corners is moved in 3: the flat part moves, the corners stay, and a groove is left at each end of the wall", lambda: edit(pocket(6), WALL(3))),
    Case("cadgen2/rounded-boss-becomes-a-crater", "step_edit", "bad", "a boss with an R2 rim is lowered 1: only the flat inside the rim goes down, and the rim stays as a ridge", lambda: edit(boss(rim=2), TOP(-1))),
    Case("cadgen2/good-square-pocket-wall", "step_edit", "good", "the same wall between square corners: 30 x 12 x 3 of metal is added", lambda: edit(pocket(0), WALL(3), 30 * 12 * 3)),
    Case("cadgen2/good-plain-boss-lower", "step_edit", "good", "a square boss lowered 1: 30 x 20 x 1 goes", lambda: edit(boss(), TOP(-1), -600)),
    Case("cadgen2/good-rim-of-arcs", "step_edit", "good", "R2 round the whole outline of a lobed plate, a smooth chain of arcs; volume by Pappus", lambda: rim()),
    Case("cadgen2/rim-on-the-wrong-loop", "step_edit", "bad", "the same request put on the bore instead of the outline: the stated volume is the outline's", lambda: rim(loop="inner")),
    Case("cadgen2/good-foot-of-a-boss", "feature_tree", "good", "R2 where a dia 20 boss stands on a dia 60 disc; volume by Pappus", lambda: foot(TWO, MEET, 2, TWO_V + 2 * PI * (10 + OFF * 2) * CORNER * 4, CYL + [{"type": "radius", "r_mm": 2, "kind": "concave", "count": 1}])),
    Case("cadgen2/foot-of-features-apart", "feature_tree", "bad", "a fillet asked for where two features meet that do not touch", lambda: foot(TWO + disc(3, 35, 5, "s4", "pin"), [{"of": "base", "meets": "pin"}], 1)),
    Case("cadgen2/good-fold-l", "fold", "good", "an L bracket from its flat pattern; size and volume by plane trigonometry", lambda: fold(rect(100, 40), 2, L_BEND, [L_BOX, VOL(L_V)])),
    Case("cadgen2/fold-the-other-way", "fold", "bad", "the same L bent down where the drawing says up", lambda: fold(rect(100, 40), 2, [{**L_BEND[0], "dir": "down"}], [L_BOX, VOL(L_V)])),
    Case("cadgen2/fold-line-stops-short", "fold", "bad", "a bend line that reaches half way across the sheet: nothing can fold there without tearing", lambda: fold(rect(100, 40), 2, [{**L_BEND[0], "line": [[60, 0], [60, 20]]}], [{"type": "bodies", "count": 1, "id": "one"}])),
    Case("cadgen2/good-fold-jog", "fold", "good", "a 30 degree jog, up then down", lambda: fold(rect(120, 30), 3, *jog())),
    # ---- held out
    Case("cadgen2/rib-thicker-leaves-ledges", "step_edit", "bad", "a rib with R2 feet is thickened 1 on one side: the face above the fillet moves and overhangs it", lambda: edit(rib(2), [{"op": "move_face", "select": {"normal": "+x", "offset_mm": 3}, "by_mm": 1}]), "heldout"),
    Case("cadgen2/chamfered-boss-gets-a-step", "step_edit", "bad", "a boss with a 2 mm chamfer is raised 5: a smaller block is set on top of the chamfer", lambda: edit(boss(chamfer=2), TOP(5)), "heldout"),
    Case("cadgen2/drafted-boss-gets-a-kink", "step_edit", "bad", "a boss with 10 degree walls is raised 5 with upright walls", lambda: edit(drafted(), TOP(5)), "heldout"),
    Case("cadgen2/good-shaft-longer", "step_edit", "good", "the end of a plain dia 20 shaft moved out 5", lambda: edit(bd.Cylinder(10, 50), [{"op": "move_face", "select": {"normal": "+z", "offset_mm": 25}, "by_mm": 5}], PI * 500), "heldout"),
    Case("cadgen2/good-rim-chamfer-square", "step_edit", "good", "1 x 45 round the top of a plain block: perimeter 280 x 1/2, less 1/3 at each mitred corner",
         lambda: edit(block(), [{"op": "chamfer", "select": {"face": {"normal": "+z", "offset_mm": 20}, "loop": "outer"}, "r_mm": 1}], -(280 * .5 - 4 / 3)), "heldout"),
    Case("cadgen2/rim-of-two-faces", "step_edit", "bad", "an outline fillet on a selection that fits both the top and the underside", lambda: rim(sel={"kind": "plane", "axis": "z"}, by_hand=-1), "heldout"),
    Case("cadgen2/good-saddle-foot", "feature_tree", "good", "R1 where a dia 12 boss stands out of the side of a dia 60 disc: no closed form, so only the sizes and the presence of one new blend are stated",
         lambda: foot(disc(30, 0, 20, "s1", "base") + side_boss(6, 45), [{"of": "side", "meets": "base"}], 1, None, [{"id": "ext", "type": "bbox", "min_mm": [-30, -30, 0], "max_mm": [45, 30, 20]}, {"type": "bosses", "d_mm": 12, "count": 1}, {"type": "bosses", "d_mm": 60, "count": 1}, {"type": "volume", "value_mm3": PI * 900 * 20 + PI * 36 * 15.45, "tol_pct": 0.2}]), "heldout"),
    Case("cadgen2/foot-with-the-wrong-radius", "feature_tree", "bad", "R3 is stated at the foot and R2 built", lambda: foot(TWO, MEET, 2, None, [*CYL, {"type": "radius", "r_mm": 3, "kind": "concave"}, {"type": "volume", "value_mm3": TWO_V, "tol_pct": 1}]), "heldout"),
    Case("cadgen2/good-fold-hole-in-the-flange", "fold", "good", "a dia 6 hole 20 mm up the blank's flange end comes out square to the flange at the height trigonometry gives",
         lambda: fold(rect(100, 40), 2, L_BEND, [L_BOX, VOL(L_V - 2 * PI * 9), {"type": "holes", "d_mm": 6, "through": True, "axis": "x", "at": [[L1 + 4, 15, 5 + 20 - A90 / 2]]}], [{"d": 6, "at": [80, 15]}]), "heldout"),
    Case("cadgen2/good-fold-relief-on-the-bend", "fold", "good", "a relief hole on the bend line itself", relief, "heldout"),
    Case("cadgen2/fold-into-itself", "fold", "bad", "three 90 degree bends 20 apart with a long last leg: it would pass through the first",
         lambda: fold(rect(120, 30), 2, [bend(30, 90, 2, "up"), bend(50, 90, 2, "up"), bend(70, 90, 2, "up")], []), "heldout"),
    Case("cadgen2/fold-lines-cross", "fold", "bad", "two bend lines that cross in the sheet", lambda: fold(rect(80, 80), 2, [{"id": "a", "line": [[40, 0], [40, 80]], "angle": 90, "r": 2, "dir": "up"}, {"id": "b", "line": [[0, 40], [80, 40]], "angle": 90, "r": 2, "dir": "up"}], []), "heldout"),
    Case("cadgen2/good-spline-strip-volume", "part_check", "good", "a wavy strip 0.5 thick: 40 x 10 x 0.5 = 200 mm3, as stated", lambda: strip(0.5, 200.0)),
    Case("cadgen2/spline-strip-too-thin", "part_check", "bad", "the strip should be 0.502 thick (200.94 mm3 stated) and is 0.5", lambda: strip(0.5, 200.94)),
    Case("cadgen2/good-drilled-spline-strip", "part_check", "good", "the strip 2 thick with a dia 6 hole: (400 - 9 pi) x 2 mm3, as stated", lambda: strip(2, (400 - 9 * PI) * 2, 6), "heldout"),
    Case("cadgen2/drilled-strip-too-thin", "part_check", "bad", "should be 2.011 thick and is 2", lambda: strip(2, (400 - 9 * PI) * 2.011, 6), "heldout"),
]
