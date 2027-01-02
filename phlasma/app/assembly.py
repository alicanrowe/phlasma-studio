"""A run's numbers and solids -> the whole thing in place: parts with poses, and the joints that move. Shape of both: CONTRACT.md.

Parts the run wrote as STEP are loaded from those files and drawn at exactly those sizes; the one thing added is the thread on a screw, which the files leave as
a plain rod at the same diameter. Everything the run asks someone to make is drawn from its file. What they buy (a bearing, a motor, a bolt, a guide block, a rail) is
drawn from the sizes the run used and the maker's or standard's dimensions (hardware.py); what of that no check sized is marked `shown="context"`, and NOTES says
the rest once in plain words. Rebuilding for a preview calls the same functions with new numbers and no STEP files (preview.py).

Nothing may sit inside anything else, beyond the fits named in OVERLAPS (tests/test_app_hardware.py measures it)."""
import math
import os

from . import hardware as H

NAMES = {"xcar": "X carriage", "ycar": "Y carriage", "base": "Base plate", "frame": "Frame", "screw": "Screw", "xmove": "X travel", "ymove": "Y travel", "base_bars": "Base bars", "screw_travel": "Screw travel", "pad": "Swivel pad", "handle_hub": "Handle hub", "handle_bar": "Handle bar"}
I4 = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def at(x=0.0, y=0.0, z=0.0, rot=None):
    """row-major 4x4: rot = 3x3 rows"""
    R = rot or ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    return [float(v) for r, t in zip(R, (x, y, z)) for v in (*r, t)] + [0.0, 0.0, 0.0, 1.0]


Z_TO_X = ((0, 0, 1), (0, 1, 0), (-1, 0, 0))        # turn a cylinder drawn along Z to lie along X
UPRIGHT = ((0, 0, 1), (0, -1, 0), (1, 0, 0))             # an outline drawn in the plane stands up, its thickness along X
TURN_OVER = ((1, 0, 0), (0, -1, 0), (0, 0, -1))


def spin(a):
    return ((math.cos(a), -math.sin(a), 0), (math.sin(a), math.cos(a), 0), (0, 0, 1))


def part(id_, name, solid, material, pose=None, step=None, **kw):
    return {"id": id_, "name": name, "solid": solid, "material": material, "pose": pose or I4, "step": step, **kw}


def joint(id_, name, kind, child, origin, axis, lo, hi, value=0.0, parent=None, **kw):
    return {"id": id_, "name": name, "kind": kind, "parent": parent, "child": child, "origin": [float(x) for x in origin], "axis": [float(x) for x in axis], "min": float(lo), "max": float(hi), "value": float(value), **kw}


class Files:
    """solids by name: from the run's STEP file when there is one, else made by the function given (the same shape the generator draws)"""

    def __init__(self, out=None):
        self.out = out

    def has(self, name):
        """the run's STEP file name for this part, or None"""
        return name + ".step" if self.out and os.path.exists(os.path.join(self.out, name + ".step")) else None

    def __call__(self, name, make):
        f = self.has(name)
        if f:
            from build123d import import_step
            return import_step(os.path.join(self.out, f)), f
        return make(), None


def rides(id_, child, lead, ratio=1.0, parent=None, **kw):
    """a joint that only follows `lead`: the same slide (ratio 1) for what is bolted to the moving part, or a turn of `ratio` degrees per mm or degree"""
    kw = {"kind": lead["kind"], "origin": lead["origin"], "axis": lead["axis"], **kw}
    lo, hi = sorted((ratio * lead["min"], ratio * lead["max"]))
    return joint(id_, _nice(id_), kw["kind"], child, kw["origin"], kw["axis"], lo, hi, ratio * lead["value"], parent=parent, ratio_of={"joint": lead["id"], "ratio": ratio})


def hardware(id_, name, mesh, material, pose=None, **kw):
    """a part drawn so the thing can be recognised: not in the sealed record"""
    return part(id_, name, mesh, material, pose, shown="context", **kw)


SECTION = {"pressure_vessel": {"label": "See inside", "on": False}, "shaft_bearing": {"label": "Cut the housing open", "on": True}, "shaft_key": {"label": "Cut the hub open", "on": True}}

# what may sit inside what, and why: {verb: [(part, part, why)]}
OVERLAPS = {"stage": [*((f"{a}_{k}", t if t in ("base", "ycar") else f"{a}_{t}", "screws in their tapped holes") for a, low in (("x", "ycar"), ("y", "base")) for k, t in (("rail_screws", low), ("fixings", low), ("fixings", "motor_ends"), ("carriage_screws", "blocks"), ("carriage_screws", "nut_bracket"), ("carriage_screws", "nut"))), ("base_bars", "bar_screws", "the same")],
            "clamp": [("frame", "screw", "the screw's thread in its tapped hole"), ("handle_hub", "screw", "the same thread in the hub"), ("handle_bar", "handle_balls", "the bar's ends screwed into the balls")],
            "screw_jack": [("nut", "screw", "the nut's file is bored to the core of the thread it is tapped with")],
            "shaft_bearing": [("housing", "bearing_1", "pressed in"), ("housing", "bearing_2", "pressed in")]}


def notes(verb, job, s):
    """the one quiet sentence about what is drawn but not checked"""
    if verb == "clamp":
        return "The pad and the handle have files, but they aren't checked. The whole opening is there with the pad on. The screw's file is a plain rod; cut the thread on it."
    if verb == "stage":
        return "Brackets, guides, couplings and screws are drawn at their makers' sizes and checked for clashes. Friction in the plastic screw supports, and wires, aren't counted."
    if verb == "spur_gear":
        solid = [k for k, w in (s.get("wheels") or {}).items() if w["kind"] == "shaft"]
        return ("The shafts are sized for twist only and drawn short." if not solid else f"The {' and the '.join(solid)} {'is' if len(solid) == 1 else 'are'} one piece with {'its' if len(solid) == 1 else 'their'} shaft: a hole for a shaft would leave too little metal. The shafts are sized for twist only.")
    return {"pressure_vessel": "The tube's file has its flanges, bolt holes and O-ring grooves. How the caps pry on the bolts isn't checked.",
            "screw_jack": "The screw's file is a plain rod; the nut's file is bored for tapping. The collar, the plate and posts over the motor, the coupling and the top support are drawn to show how it goes together; they aren't checked. The see-through frame stands for whatever holds the top support in your machine: it isn't designed here. Wear of the nut isn't checked either.",
            "shaft_bearing": "The bearings' hole, outside and width are checked; their balls and cage are only drawn. The housing's strength isn't checked.",
            "shaft_key": "Only the key is made here. The shaft's ends and the outside of the hub are drawn to show where it sits.",
            "spring": None}.get(verb)


# ---- designs built from a feature history (clamp, stage)
def from_design(design, params, out=None, verb=None, job=None, summary=None):
    from ..cad import design as DS
    mech, built = DS.build_design(design, params)
    W = mech.pose()
    parts = []
    for n in built:
        mat = design["parts"][n].get("material", "aluminium")
        if design["parts"].keys() >= {"xcar", "ycar"}:          # the stage's plates are checked with 6061-T6's stiffness
            mat = "6061_T6"
        parts.append(part(n, NAMES.get(n, _nice(n)), built[n]["solid"], mat, [float(x) for x in W[n].reshape(-1)], f"{n}.step" if out and os.path.exists(os.path.join(out, f"{n}.step")) else None))
    joints = []
    for j in mech.joints.values():
        if j.kind == "fixed":
            continue
        M = W[j.parent] @ j.origin
        axis = [round(float(x), 12) for x in M[:3, :3] @ j.axis]
        joints.append(joint(j.name, NAMES.get(j.name, _nice(j.name)), "revolute" if j.kind == "continuous" else j.kind, j.child, M[:3, 3], axis, j.limits[0] if j.limits else -180.0, j.limits[1] if j.limits else 180.0, j.home or 0.0, parent=j.parent))
    names = dict(mech._design_names)
    dress = {"clamp": _dress_clamp, "stage": _dress_stage}.get(verb)
    if dress and {p["id"] for p in parts} >= {"clamp": {"frame", "screw"}, "stage": {"base", "ycar", "xcar"}}[verb]:
        parts, joints = dress(parts, joints, names, summary or {}, Files(out))
    return parts, joints, names


def _by(items):
    return {x["id"]: x for x in items}


START = 0.0           # the clamp is shown wound right out, so the opening is measured between two things that are there: the lower jaw and the pad


def _dress_clamp(parts, joints, n, s, get):
    """the thread on the screw, the pad on its tip and the handle on its top. The pad slides; the screw and the handle turn in it."""
    from ..cad import clamp as C
    P, slide = _by(parts), joints[0]
    d, L, O = float(n["d"]), float(n["L"]), float(n["O"])
    pitch = (s.get("screw") or {}).get("pitch") or next(p for _, x, p, _ in C.ISO_COARSE if x == d)
    torque = float(n["Th"]) / 1000.0
    k = C.trim(d, torque)
    made = {}

    def fitting(name, key):
        """from its file, or made by the generator's own function; both are the same shape"""
        def make():
            made.update(made or C.fittings(d, torque))
            return made[key]
        return get(name, make)
    screw = P["screw"]
    low = k["lip"] + k["neck"]
    mesh = H.join(H.thread(d, pitch, k["lip"]), H.rod(k["neck_d"] / 2, k["lip"], low), H.move(H.thread(d, pitch, L - low), 0, 0, low))
    n["start"] = slide["value"] = -float(round(START * O)) + 0.0
    for q in parts:
        if q["id"] == "screw":
            q["pose"] = at_pose(q["pose"], z=slide["value"])
    screw.update(volume_mm3=float(screw["solid"].volume), solid=mesh, thread={"d": d, "pitch": pitch, "length": L}, finish="blackoxide")
    P["frame"].update(finish="plate", grain=[0, 1, 0] if n["H"] >= n["W"] else [1, 0, 0])
    hub_z, steel = L - k["hub_in"], "1018_cold_drawn"
    reach = k["bar_l"] / 2 + math.sqrt((k["ball"] / 2) ** 2 - (k["bar"] / 2) ** 2)
    balls = H.join(*[H.ball(k["ball"] / 2, x, 0, 0, 36) for x in (-reach, reach)])
    for id_, name, key, z, fin in (("pad", "Swivel pad", "pad", -k["floor"], "zinc"), ("handle_hub", "Handle hub", "hub", hub_z, "zinc"), ("handle_bar", "Handle bar", "bar", hub_z + k["bar_z"], "zinc")):
        solid, step = fitting(id_, key)
        parts.append(part(id_, name, solid, steel, at_pose(screw["pose"], z=z), step, finish=fin, **({"grain": [1, 0, 0]} if key == "bar" else {})))
    parts.append(hardware("handle_balls", "Ball knobs", balls, "black_plastic", at_pose(screw["pose"], z=hub_z + k["bar_z"]), finish="painted"))
    slide.update(child="pad", min=-O)
    turn = dict(kind="revolute", origin=slide["origin"], axis=slide["axis"])
    return parts, [slide, *[rides(j, c, slide, 360.0 / pitch, parent="pad", **turn) for j, c in (("screw_turn", "screw"), ("handle_turn", "handle_hub"), ("handle_bar_turn", "handle_bar"), ("handle_balls_turn", "handle_balls"))]]


def at_pose(pose, x=0.0, y=0.0, z=0.0):
    """a pose moved along its own axes"""
    p = list(pose)
    for r in range(3):
        p[4 * r + 3] += p[4 * r] * x + p[4 * r + 1] * y + p[4 * r + 2] * z
    return p


def _dress_stage(parts, joints, n, s, get):
    """what stands between the plates: guides, screws, motors, and the brackets, supports and fixings that hold them, each where cad/stage_parts.py puts it and drills for it"""
    if not s.get("chosen") or not s.get("rail_blocks") or "zy" not in n:
        return parts, joints
    from ..cad import stage_parts as SP
    from ..cad.stage import layout
    P, J = _by(parts), _by(joints)
    for k, cuts in (s.get("drill") or {}).items():          # a preview leaves the holes to here
        P[k]["solid"] = SP.drill(P[k]["solid"], cuts)
    lay = layout({"x_travel_mm": n["tx"], "y_travel_mm": n["ty"], "_yt_mm": n["yt"], "_xt_mm": n["xt"]}, s["rail_blocks"], {a: s["chosen"][a]["motor"] for a in "xy"}, n["bt"])
    n.update(rise_x=lay["x"]["gap"], rise_y=lay["y"]["gap"], screw_x=lay["x"]["axis"], screw_y=lay["y"]["axis"])
    for k, (w, d) in (("base", ("bw", "bd")), ("ycar", ("yw", "yd")), ("xcar", ("xw", "xd"))):
        P[k].update(finish="plate", mesh=(0.05, 0.3), grain=[1, 0, 0] if n[w] >= n[d] else [0, 1, 0])
    bars, held = SP.bars(lay)
    parts += [part("base_bars", "Base bars", bars, "6061_T6", step=get.has("base_bar"), copies=2, finish="ground", grain=[0, 1, 0]), hardware("bar_screws", "Base screws", held, "8.8_steel", finish="blackoxide")]
    for a in "yx":
        g, lead = lay[a], float(s["chosen"][a]["lead_mm"])
        rot, z0 = SP.pose(a, lay)
        pose, move = at(z=z0, rot=rot), J[a + "move"]
        for k, (name, mesh, material, finish, rides_on) in SP.meshes(a, g, lead).items():
            id_, grain = f"{a}_{k}", {"grain": [1, 0, 0]} if finish == "ground" else {}
            if k in ("spacer", "support_packer", "nut_bracket"):          # made here: there is a file for it
                parts.append(part(id_, name, mesh, material, pose, get.has(id_), copies={"spacer": 4, "support_packer": 2}.get(k), finish=finish, **grain))
            elif k == "screw":                                            # drawn along Z and laid along the stage
                u0, u1 = g["screw"]
                parts.append(hardware(id_, name, H.thread(8.0, 2.0, u1 - u0, "trap", max(1, round(lead / 2)), n=20), material, [float(v) for v in _turn(at_pose(pose, x=u0, z=g["axis"]), Z_TO_X)], finish=finish, thread={"d": 8.0, "pitch": 2.0, "length": u1 - u0}))
            else:
                parts.append(hardware(id_, name, mesh, material, pose, finish=finish, **grain))
            if rides_on == "carriage":
                joints.append(rides(f"{id_}_ride", id_, move, parent=move["parent"] if a == "x" else None))
            elif rides_on == "turn":
                joints.append(rides(f"{id_}_turn", id_, move, 360.0 / lead, parent="ycar" if a == "x" else None, kind="revolute", origin=[*(float(v) for v in SP.place(a, 0, 0)), z0 + g["axis"]], axis=[-float(v) for v in move["axis"]]))
            elif a == "x":
                joints.append(rides(f"{id_}_ride", id_, J["ymove"]))
    return parts, joints


def _turn(pose, R):
    """a pose with its own axes turned first"""
    import numpy as np
    M, T = np.array(pose).reshape(4, 4), np.eye(4)
    T[:3, :3] = R
    return (M @ T).reshape(-1)


def _nice(s):
    s = str(s).replace("_", " ").strip()
    return s[:1].upper() + s[1:]


# ---- the rest: from the numbers in the run's summary
def shaft_bearing(job, s, man, get):
    b, d, L = s["bearing_data"], float(s["shaft_diameter_mm"]), float(job["span_mm"])
    D, B = float(b["D"]), float(b["B"])
    from ..cad import shaft_bearing as SB
    Db = s.get("body_diameter_mm")
    h = SB.housing_size(b, L, max(d, float(Db or 0)))
    shaft, f1 = get("shaft", lambda: SB.shaft_solid(d, L, B, Db and float(Db), float(job.get("fillet_radius_mm") or 0), float(job.get("shoulder_offset_mm") or 10)))
    housing, f2 = get("housing", lambda: SB.housing_solid(h, L))
    ring, cage = H.bearing(float(b["d"]), D, B), H.cage(float(b["d"]), D, B)
    full = (D * D - float(b["d"]) ** 2) * math.pi / 4 * B
    lie = lambda x: at(x, rot=Z_TO_X)
    parts = [part("shaft", "Shaft", shaft, job.get("shaft_material", "1018_cold_drawn"), lie(0), f1, finish="ground", grain=[0, 0, 1]),
             part("bearing_1", f"Bearing {s['bearing']}, end 1", ring, "bearing_steel", lie(-L / 2), glb="bearing", finish="ground", volume_mm3=full), part("bearing_2", f"Bearing {s['bearing']}, end 2", ring, "bearing_steel", lie(L / 2), glb="bearing", finish="ground", volume_mm3=full),
             hardware("cage_1", "Ball cage, end 1", cage, "steel_zinc", lie(-L / 2), glb="cage", finish="zinc"), hardware("cage_2", "Ball cage, end 2", cage, "steel_zinc", lie(L / 2), glb="cage", finish="zinc"),
             part("housing", "Bearing housing", housing, "1018_cold_drawn", None, f2, context=True, finish="ground", grain=[1, 0, 0], cut=lambda: behind(housing))]
    clip, mid = H.snap_ring(D, h["ring_d"], h["ring_w"] - 0.1), h["length"] / 2 - h["edge"] - h["ring_w"] / 2
    # turned so that the gap between its lugs is at the back: cut open, the housing shows an unbroken ring
    parts += [hardware(f"ring_{i}", f"Retaining ring, end {i}", clip, "music_wire", at(x, rot=((0, 0, 1), (0, -1, 0), (1, 0, 0))), glb="ring", finish="blackoxide") for i, x in ((1, -mid), (2, mid))]
    return parts, [joint("turn", "Shaft", "revolute", "shaft", (0, 0, 0), (1, 0, 0), -180, 180)]


def behind(solid):
    """the half of a solid behind the plane y = 0: what a section view keeps"""
    from build123d import Align, Box, Pos
    b = solid.bounding_box()
    return solid & Pos((b.min.X + b.max.X) / 2, 0, (b.min.Z + b.max.Z) / 2) * Box(b.size.X + 2, b.max.Y + 1, b.size.Z + 2, align=(Align.CENTER, Align.MIN, Align.CENTER))


def but_front(solid):
    """a solid with its upper front quarter taken out (y under 0, z over 0): a hub opened this way is still seen to go round its shaft"""
    from build123d import Align, Box
    b = solid.bounding_box()
    return solid - Box(2 * b.size.X + 2, b.size.Y + 1, b.size.Z + 1, align=(Align.CENTER, Align.MAX, Align.MIN))


def screw_jack(job, s, man, get):
    from ..cad import screw_jack as SJ
    from ..cad.materials import MOTORS
    d, P, L, k, f = float(s["geometry"]["d"]), float(s["geometry"]["P"]), float(job["stroke_mm"]), SJ.nut_size(s["geometry"]["d"]), SJ.foot(s)
    b, c, q = f["bearing"], f["collar"], f["coupling"]
    long, low = SJ.rod_length(s, L), f["nut"] + k["length"] / 2                          # z = 0 is the top of the plate the bearing stands on; the screw reaches down through it into the coupling
    screw, f1 = get("screw", lambda: SJ.rod_solid(d, P, long))
    nut, f2 = get("nut", lambda: SJ.nut_solid(d, P))
    parts = [part("screw", f"{s['screw']} screw", H.thread(d, P, long, "trap"), job.get("screw_material", "1018_cold_drawn"), at(z=-f["below"]), f1, volume_mm3=float(screw.volume), finish="turned", thread={"d": d, "pitch": P, "length": long}),
             part("nut", "Nut", nut, job.get("nut", "bronze"), at(z=low), f2, finish="bronze", grain=[0, 0, 1]),
             part("thrust_bearing", f"Thrust bearing {b['name']}", H.thrust_bearing(b["bore"], b["outside"], b["height"]), "bearing_steel", finish="ground", volume_mm3=math.pi / 4 * (b["outside"] ** 2 - b["bore"] ** 2) * b["height"]),
             hardware("collar", "Collar on the screw", H.collar(d, c["od"], c["wide"]), "steel_zinc", at(z=b["height"] + c["wide"] / 2 + 0.02), finish="turned", grain=[0, 0, 1])]
    m = MOTORS.get(s["motor"])
    if m:
        frame, big = float(m["frame_mm"]), m["frame_mm"] > 50
        pin, post, out = (6.35 if big else 5.0) / 2, 4.0 if big else 2.5, 23.57 if big else 15.5          # the shaft, and posts on the motor's own four holes
        black, bells = H.motor(frame, m["body_mm"], pin)
        half, hole = max(frame, b["outside"] + 8) / 2, 0.5 * d + 1.0
        r = 0.06 * frame
        corner = [(half - r + r * math.cos(a), half - r + r * math.sin(a)) for a in (math.pi / 16 * i for i in range(9))]
        square = [p for n in range(4) for p in [((x, y), (-y, x), (-x, -y), (y, -x))[n] for x, y in corner]]
        q = {**q, "od": min(q["od"], 2 * (out * math.sqrt(2) - post - 1))}
        parts += [part("motor", f"Motor {s['motor']}", black, "motor", at(z=f["motor"]), finish="painted", volume_mm3=m["frame_mm"] ** 2 * m["body_mm"]), hardware("motor_ends", "Motor end bells", bells, "cast_aluminium", at(z=f["motor"]), finish="cast"),
                  hardware("foot_plate", "Plate under the bearing", H.sheet(square, [H.slot(0, 0, hole, n=32)], f["plate"]), "6061_T6", at(z=-f["plate"] - 0.02), finish="plate", grain=[1, 0, 0]),
                  hardware("posts", "Posts under the plate", H.join(*[H.move(H.lathe([(0, 0), (post, 0), (post, f["gap"] - 0.06), (0, f["gap"] - 0.06)], 32), x * out, y * out) for x in (-1, 1) for y in (-1, 1)]), "6061_T6", at(z=f["motor"] + 0.02), finish="turned", grain=[0, 0, 1]),
                  hardware("coupling", "Shaft coupling", H.join(H.coupling(q, d, 2 * pin), H.lathe([(0, -q["long"] / 2 - 1.9), (pin, -q["long"] / 2 - 1.9), (pin, -1.0), (0, -1.0)], 32)), "6061_T6", at(z=f["motor"] + 2 + q["long"] / 2), finish="turned", grain=[0, 0, 1])]
    room, D = SJ.END - 2.4, 2.5 * d                                                       # what fits between the top end and the nut at the end of its travel
    if job.get("end_condition", "pinned") != "fixed_free":
        top = long - f["below"] - SJ.END + 1.2
        parts += [hardware("top_support", "Support at the top", H.end_plate(d, D, room), "6061_T6", at(z=top), finish="plate", grain=[1, 0, 0]), hardware("top_bearing", "Bearing in the top support", H.bearing(d, D, room - 0.6), "bearing_steel", at(z=top + room / 2), finish="polished")]
        if m:          # what holds the top end up is the machine's own, and nobody has designed it: four corner posts and a plate, drawn see-through so that nothing hangs in the air
            rod, high, far = 0.07 * frame, 0.09 * frame, half - 0.075 * frame
            parts.append(part("guide_frame", "Frame round the screw, not designed here", H.join(*[H.move(H.lathe([(0, 0), (rod / 2, 0), (rod / 2, top + room - 0.02), (0, top + room - 0.02)], 32), x * far, y * far) for x in (-1, 1) for y in (-1, 1)], H.move(H.sheet(square, [H.slot(0, 0, 0.55 * D, n=32)], high), 0, 0, top + room)), "6061_T6", at(z=0.02), context=True, finish="plate", grain=[1, 0, 0]))
    turn = joint("turn", "Screw", "revolute", "screw", (0, 0, 0), (0, 0, -1), 0, 360 * L / P, ratio_of={"joint": "travel", "ratio": 360.0 / P})
    return parts, [joint("travel", "Nut travel", "prismatic", "nut", (0, 0, low), (0, 0, 1), 0, L), turn, *(rides(n + "_turn", n, turn) for n in ("collar", "coupling") if any(p["id"] == n for p in parts))]


def prism(outline, height, crease=0.5):
    """((vertices, faces, normals), volume) of an outline that every ray from the origin crosses once (a gear), given counter-clockwise and pulled up by `height`"""
    import numpy as np
    P = np.asarray(outline, float)
    n = len(P)
    nxt = np.roll(np.arange(n), -1)
    E = P[nxt] - P
    flat = np.c_[E[:, 1], -E[:, 0]] / np.linalg.norm(E, axis=1)[:, None]                       # the outward normal of each side
    V, F, N = [], [], []
    for z, nz in ((0.0, -1.0), (height, 1.0)):                                                 # the two faces, fanned from the centre
        k = sum(len(v) for v in V)
        V.append(np.r_[np.c_[P, np.full(n, z)], [[0, 0, z]]])
        N.append(np.tile([0, 0, nz], (n + 1, 1)))
        i = np.arange(n)
        F.append(k + (np.c_[np.full(n, n), i, nxt] if nz > 0 else np.c_[np.full(n, n), nxt, i]))
    prev = np.roll(flat, 1, 0)
    soft = (flat * prev).sum(1) > math.cos(crease)                                             # a shallow corner is a curve: share the normal across it
    mean = flat + prev
    mean /= np.linalg.norm(mean, axis=1)[:, None]
    start = np.where(soft[:, None], mean, flat)
    end = np.where(soft[nxt][:, None], mean[nxt], flat)
    k = sum(len(v) for v in V)
    for xy, nn in ((P, start), (P[nxt], end)):
        for z in (0.0, height):
            V.append(np.c_[xy, np.full(n, z)])
            N.append(np.c_[nn, np.zeros(n)])
    a, a1, b, b1 = (k + j * n + np.arange(n) for j in range(4))
    F += [np.c_[a, b, b1], np.c_[a, b1, a1]]
    area = 0.5 * float((P[:, 0] * P[nxt][:, 1] - P[nxt][:, 0] * P[:, 1]).sum())
    return (np.concatenate(V), np.concatenate(F), np.concatenate(N).astype(float)), area * height


PROUD = 1.3           # how far a gear's shaft is drawn past its face, in shaft radii


def spur_gear(job, s, man, get):
    from ..cad.gear_profile import cut_outline
    from ..cad.spur_gear import wheels
    m, n1, n2, F, C = float(s["module_mm"]), int(s["pinion_teeth"]), int(s["gear_teeth"]), float(s["face_width_mm"]), float(s["centre_distance_mm"])
    W = s.get("wheels") or wheels(job, m, n1, n2, F, float(job["torque_nm"]) if job.get("torque_nm") else 9549.3 * float(job["power_kw"]) / float(job["pinion_rpm"]))

    def wheel(name, n):
        # the same outline, width, bore and boss the run's files hold, as a mesh: reading a gear's STEP back takes about 10 ms a face, and a gear has thousands
        mesh, vol = toothed(cut_outline(m, n), F, W[name])
        return {"solid": mesh, "volume_mm3": vol, "step": get.has(name)}
    mat = job.get("material", "1018_cold_drawn")
    parts = [{**part("pinion", f"Small gear, {n1} teeth", None, mat), **wheel("pinion", n1)}, {**part("gear", f"Large gear, {n2} teeth", None, mat, at(C, rot=spin(math.pi - math.pi / n2))), **wheel("gear", n2)}]      # the same phase the run's mesh check used
    for p in parts:
        p.update(finish="ground")
    turn = [joint("pinion_turn", "Small gear", "revolute", "pinion", (0, 0, 0), (0, 0, 1), -180, 180), joint("gear_turn", "Large gear", "revolute", "gear", (C, 0, 0), (0, 0, 1), -180.0 * n1 / n2, 180.0 * n1 / n2, ratio_of={"joint": "pinion_turn", "ratio": -n1 / n2})]
    for p in (0, 1):
        name = parts[p]["id"]
        w = W[name]
        if w["kind"] != "bore":
            continue
        # the key fills its seats, and the shaft's own seat is closed just past it (DIN 6885-1 form A has a closed seat), so nothing is left standing open
        r, k, over = w["shaft_mm"] / 2, w["key"], 1.2 * w["shaft_mm"]
        up = F + w["hub_l"]
        lo, proud = up - k["L"], 0.12 * k["b"]
        parts.append(hardware(f"{name}_shaft", f"{name.capitalize()} shaft", H.move(keyed_bar(r, k, over + up + PROUD * r, over + lo - 0.1, over + up + proud + 0.1), 0, 0, -over), "1018_cold_drawn", parts[p]["pose"], finish="polished", grain=[0, 0, 1]))
        # the key stands a little out of the gear's face, so it is seen as a key in its seat
        y = r + k["t2"] - 0.1 - k["h"]                                                            # the key stands 0.1 mm clear of the top of its seat
        parts.append(hardware(f"{name}_key", f"{name.capitalize()} key, {k['b']:g} by {k['h']:g} by {k['L']:g}", H.box(-k["b"] / 2, k["b"] / 2, y, y + k["h"], lo + proud, up + proud, min(0.06 * r, 0.2)), "1018_cold_drawn", parts[p]["pose"], finish="ground", grain=[0, 0, 1]))
        turn += [rides(f"{name}_{q}_turn", f"{name}_{q}", turn[p]) for q in ("shaft", "key")]
    return parts, turn


def toothed(outline, F, w):
    """(mesh, volume) of a gear on z = 0 to F with its bore, key seat, recessed faces and boss, or in one piece with its shaft: the same solid the generator writes"""
    import numpy as np
    from ..cad.spur_gear import bore_outline
    teeth, rim, ends = tooth_ring(outline, F, w.get("tip") or 0.0)
    ring = lambda r, n=96: r * np.c_[np.cos(np.arange(n) * 2 * np.pi / n), np.sin(np.arange(n) * 2 * np.pi / n)]
    face = lambda loops, z, nz: H.flat(loops, (0, 0, nz), lambda q: np.c_[q, np.full(len(q), z)])
    area = lambda P: 0.5 * float((P[:, 0] * np.roll(P, -1, 0)[:, 1] - np.roll(P, -1, 0)[:, 0] * P[:, 1]).sum())
    r, vol = w["shaft_mm"] / 2, area(np.asarray(outline, float)) * F - ends
    if w["kind"] == "shaft":
        b, c = w["stub"], 0.06 * r
        stubs = [H.lathe([(r, F), (r, F + b - c), (r - c, F + b), (0, F + b)], 72), H.lathe([(0, -b), (r - c, -b), (r, -b + c), (r, 0)], 72)]
        return H.join(*teeth, face([rim, ring(r)], 0, -1), face([rim, ring(r)], F, 1), *stubs), vol + 2 * b * math.pi * r * r
    hole, hub, R, q = np.array(bore_outline(w)), w["hub_l"], w["hub_d"] / 2, w.get("web")
    out = [*teeth, well(hole, 0, F + hub)]
    if q:
        a, b, h, c = q["r_in"], q["r_out"], q["depth"], q["corner"]
        t = np.linspace(0, math.pi / 2, 7)
        floor = [(b, 0.0), *[(b - c + c * math.cos(x), h - c + c * math.sin(x)) for x in t], *[(a + c - c * math.sin(x), h - c + c * math.cos(x)) for x in t], (a, 0.0)]
        out += [H.lathe([(x, F - y) for x, y in floor], 96), H.lathe([(x, y) for x, y in floor[::-1]], 96), face([rim, ring(b)], 0, -1), face([rim, ring(b)], F, 1), face([ring(a), hole], 0, -1)]
        out += [face([ring(a), ring(R)], F, 1)] if hub and a > R + 1e-6 else [] if hub else [face([ring(a), hole], F, 1)]
        corner = c * c * (1 - math.pi / 4) * 2 * math.pi                                       # what one rounded corner leaves standing, by Pappus
        vol -= 2 * (math.pi * (b * b - a * a) * h - corner * (a + b))
    else:
        out += [face([rim, hole], 0, -1), face([rim, ring(R)] if hub else [rim, hole], F, 1)]
    if hub:
        out += [H.lathe([(R, F), (R, F + hub)], 96), face([ring(R), hole], F + hub, 1)]
    return H.join(*out), vol - area(hole) * (F + hub) + hub * math.pi * R * R


def tooth_ring(outline, F, c):
    """([meshes], rim, volume): the flanks of a gear's teeth with the tips broken by c at 45 degrees at both faces, the outline of the flat face that is left, and what the breaks took off"""
    import numpy as np
    P = np.asarray(outline, float)
    R = np.linalg.norm(P, axis=1)
    lim = R.max() - c
    if c:                                                                                      # a point where each flank crosses the circle the break starts on
        Q = []
        for p, q, a, b in zip(P, np.roll(P, -1, 0), R, np.roll(R, -1)):
            Q.append(p)
            if (a - lim) * (b - lim) < 0 and min(abs(a - lim), abs(b - lim)) > 1e-6:
                u, e = p, q - p
                k2, k1, k0 = e @ e, u @ e, u @ u - lim * lim
                t = [(-k1 + s * math.sqrt(k1 * k1 - k2 * k0)) / k2 for s in (1, -1)]
                Q.append(p + e * next(x for x in t if 0 <= x <= 1))
        P = np.array(Q)
        R = np.linalg.norm(P, axis=1)
    (V, T, N), _ = prism(P, F)
    n = len(P)
    T = T[~(T < 2 * (n + 1)).all(1)]
    low = np.maximum(0.0, R - lim)                                                             # how far the break has come down at each point
    k = 2 * (n + 1)
    nxt = np.roll(np.arange(n), -1)
    V = V.copy()
    for j, (drop, z) in enumerate(((low, 0), (low, F), (low[nxt], 0), (low[nxt], F))):
        V[k + j * n:k + (j + 1) * n, 2] = z + drop if z == 0 else z - drop
    rim = P * np.minimum(1.0, lim / R)[:, None]
    out = [(V[k:], T - k, N[k:])]
    if not c:
        return out, rim, 0.0
    up = low > 1e-9
    i = np.flatnonzero(up | up[nxt])
    j, slope, took = nxt[i], np.c_[P / R[:, None], np.ones(n)] / math.sqrt(2), 0.0
    for z, sgn in ((0.0, -1.0), (F, 1.0)):
        v = np.concatenate([np.c_[rim, np.full(n, z)], np.c_[P, z - sgn * low]])
        nn = np.tile(slope * (1, 1, sgn), (2, 1))
        out.append(H._face(v, np.concatenate([np.c_[i, i + n, j + n], np.c_[i, j + n, j]]), nn))
    for q in i:                                                                                # the wedge over each strip, its depth growing with the distance past the circle
        for tri in ((q, q + n, nxt[q] + n), (q, nxt[q] + n, nxt[q])):
            at = [(rim[x], 0.0) if x < n else (P[x - n], low[x - n]) for x in tri]
            (x0, d0), (x1, d1), (x2, d2) = at
            took += abs((x1[0] - x0[0]) * (x2[1] - x0[1]) - (x2[0] - x0[0]) * (x1[1] - x0[1])) / 2 * (d0 + d1 + d2) / 3
    return out, rim, 2 * took


def well(loop, z0, z1):
    """the inside wall of a hole, its outline counter-clockwise, smooth where it curves"""
    import numpy as np
    P, Q = loop, np.roll(loop, -1, 0)
    E = Q - P
    n = np.c_[-E[:, 1], E[:, 0]] / np.linalg.norm(E, axis=1)[:, None]                          # towards the middle
    last, nxt = np.roll(n, 1, 0), np.roll(n, -1, 0)
    a, b = ((np.where(((n * q).sum(1) > 0.9)[:, None], n + q, n)) for q in (last, nxt))
    k = len(P)
    V = np.concatenate([np.c_[xy, np.full(k, z)] for xy in (P, Q) for z in (z0, z1)])
    N = np.concatenate([np.c_[q / np.linalg.norm(q, axis=1)[:, None], np.zeros(k)] for q in (a, a, b, b)])
    i = np.arange(k)
    return H._face(V, np.concatenate([np.c_[i, i + 2 * k, i + 3 * k], np.c_[i, i + 3 * k, i + k]]), N)


def keyed_bar(r, k, length, lo, hi=None):
    """a shaft from z = 0, its key's seat cut from z = lo to hi, or out through the far end, both ends chamfered"""
    import numpy as np
    b, c, floor = k["b"] / 2 + 0.02, 0.06 * r, r + k["t2"] - 0.1 - k["h"] - 0.02
    a, a2, R = math.asin(b / r), math.asin(b / (r - c)), r - c
    arc = lambda q, r_: r_ * np.c_[np.cos(np.linspace(math.pi / 2 + q, 2.5 * math.pi - q, 73)), np.sin(np.linspace(math.pi / 2 + q, 2.5 * math.pi - q, 73))]
    top = np.linspace(math.pi / 2 - a, math.pi / 2 + a, 9)
    cap = np.c_[r * np.cos(top), r * np.sin(top)]
    body, end, ground = arc(a, r), arc(a2, R), [[b, floor], [-b, floor]]
    whole, seat = np.r_[body, cap[1:-1]], np.r_[body, ground]
    wall = lambda loop, z0, z1: well(loop[::-1], z0, z1)                                       # a hole's wall, turned inside out: the outside of a bar
    face = lambda loop, z, nz: H.flat([loop], (0, 0, nz), lambda q: np.c_[q, np.full(len(q), z)])

    def cone(p, q, z0, z1, nz, close):                                                         # p at z0 to q at z1
        n = len(p)
        i = np.arange(n if close else n - 1)
        j = (i + 1) % n
        out = np.c_[p / np.linalg.norm(p, axis=1)[:, None], np.full(n, nz)] / math.sqrt(2)
        return H._face(np.r_[np.c_[p, np.full(n, z0)], np.c_[q, np.full(n, z1)]], np.r_[np.c_[i, j, n + j], np.c_[i, n + j, n + i]], np.r_[out, out])
    if hi is not None:
        z = length - c
        return H.join(wall(whole, c, lo), wall(seat, lo, hi), wall(whole, hi, z), face(np.r_[ground[::-1], cap], lo, 1), face(np.r_[ground[::-1], cap], hi, -1), cone(whole * (1 - c / r), whole, 0.0, c, -1.0, True), cone(whole, whole * (1 - c / r), z, length, 1.0, True),
                      face(whole * (1 - c / r), 0, -1), face(whole * (1 - c / r), length, 1))
    z, y0, y1 = length - c, float(body[-1][1]), float(end[-1][1])                              # the last of the seat, where the chamfer cuts its sides
    side = lambda x, nx: H._face(np.array([[x, y0, z], [x, y1, length], [x, floor, length], [x, floor, z]], float), np.array([[0, 1, 2], [0, 2, 3]] if nx < 0 else [[0, 2, 1], [0, 3, 2]]), np.tile([float(nx), 0, 0], (4, 1)))
    sill = H._face(np.array([[-b, floor, z], [b, floor, z], [b, floor, length], [-b, floor, length]], float), np.array([[0, 2, 1], [0, 3, 2]]), np.tile([0, 1.0, 0], (4, 1)))
    return H.join(wall(whole, c, lo), wall(seat, lo, z), face(np.r_[ground[::-1], cap], lo, 1), cone(whole * (1 - c / r), whole, 0.0, c, -1.0, True), cone(body, end, z, length, 1.0, False),
                  side(b, -1), side(-b, 1), sill, face(whole * (1 - c / r), 0, -1), face(np.r_[end, ground], length, 1))


def pressure_vessel(job, s, man, get):
    from ..cad import pressure_vessel as PV
    ro, tc, tf, L, rbc, n, g = float(s["outer_radius_mm"]), float(s["cap_thickness_mm"]), float(s["flange_thickness_mm"]), float(job["length_mm"]), float(s["bolt_circle_radius_mm"]), int(s["bolts"]), s["seal"]
    bolt = (((man or {}).get("stages") or {}).get("bolted") or [{}])[0]
    d, pitch = float(bolt.get("d_mm", 6.0)), float(bolt.get("pitch_mm", 1.0))
    grip, lip, top = tc + tf, tf, L / 2
    made = {}

    def solid(k_):
        made.update(made or PV.solids(s, job))
        return made[k_]
    tube, f1 = get("tube", lambda: solid("tube"))
    cap, f2 = get("cap", lambda: solid("cap"))
    mat = job.get("material", "6061_T6")
    half = {"a0": 0.0, "a1": math.pi}
    rz = g["depth_mm"] / 2                                     # the O-ring squeezed to the groove's depth, its section kept, against the groove's outer wall as pressure holds it
    rr = min(g["cord_mm"] ** 2 / 4 / rz, 0.48 * g["width_mm"])
    seal = lambda **kw: H.torus(g["outer_radius_mm"] - rr - 0.02, rr, 0.99 * rz, top - rz, **kw)
    _, k, m, _, w = H.hexes(d)
    reach = grip + 2 * w + m + 2 * pitch                       # through both washers and the nut, two threads past it
    over = top + tc + w
    one = H.join(H.washer(d, top + tc), H.head(d, over), H.move(H.thread(d, pitch, reach, n=16), 0, 0, over - reach), H.washer(d, top - lip - w), H.nut(d, top - lip - w - m))

    def bolts(side=0):                                         # side: leave out the bolts in front of the cut, whole ones stay, as on a section drawing
        turns = [a for a in (2 * math.pi * i / n for i in range(n)) if side * math.sin(a) > -0.01]
        return H.join(*[H.move(one, rbc * math.cos(a), rbc * math.sin(a), 0, spin(a + math.pi / 6)) for a in turns])
    turned = lambda i: None if i == 1 else TURN_OVER
    parts = [part("tube", "Tube with flanges", tube, mat, None, f1, finish="turned", cut=lambda: behind(tube)),
             *[part(f"cap_{i}", f"End cap, {w}", cap, mat, at(z=z), f2, glb="cap", finish="turned", cut=lambda: behind(cap)) for i, w, z in ((1, "top", top + tc / 2), (2, "bottom", -top - tc / 2))],
             *[part(f"bolts_{i}", f"{w} bolts, {n} of M{d:g}", bolts(), "8.8_steel", at(rot=turned(i)), glb="bolts", finish="blackoxide", cut=(lambda: bolts(1)) if i == 1 else (lambda: bolts(-1)), cut_key=f"bolts_{i}") for i, w in ((1, "Top"), (2, "Bottom"))],
             *[hardware(f"seal_{i}", f"O-ring, {w}", seal(), "rubber", at(rot=turned(i)), glb="seal", finish="rubber", cut=(lambda: seal(**half)) if i == 1 else (lambda: seal(a0=math.pi, a1=2 * math.pi)), cut_key=f"seal_{i}") for i, w in ((1, "top"), (2, "bottom"))]]
    return parts, []


def key_room(job, s):
    """(shaft diameter, hub outside radius as drawn, shaft stub length): the last two are only what it takes to show the key's seat"""
    d, h, hub = float(job["shaft_diameter_mm"]), float(s["key_height_mm"]), float(job["hub_length_mm"])
    return d, d / 2 + 1.5 * h, hub + d


def shaft_key(job, s, man, get):
    from build123d import Axis, Box, Cylinder, Pos, chamfer
    b, h, L, hub = float(s["key_width_mm"]), float(s["key_height_mm"]), float(s["key_length_mm"]), float(job["hub_length_mm"])
    d, ro, stub = key_room(job, s)
    key, f = get("key", lambda: Box(L, b, h))
    seat = Pos(0, 0, d / 2)                                    # half the key in the shaft and half in the hub, as the crushing check takes it
    shaft = Cylinder(d / 2, stub).rotate(Axis.Y, 90) - seat * Box(L, b, h)
    # the hub of a wheel, drawn in proportion: a boss with its edges broken, and the root of the wheel's disc round its middle
    c, disc = 0.06 * ro, min(0.3 * hub, 0.5 * ro)
    boss = chamfer(Cylinder(ro, hub).edges(), c) + chamfer(Cylinder(1.3 * ro, disc).edges(), c / 2)
    ring = (boss - Cylinder(d / 2, hub + 2)).rotate(Axis.Y, 90) - seat * Box(hub + 2, b, h)
    parts = [part("key", "Key", key, job.get("key_material", "1018_cold_drawn"), at(z=d / 2), f, finish="ground", grain=[1, 0, 0]), hardware("shaft", "Shaft", shaft, job.get("shaft_material", "1018_cold_drawn"), finish="polished", grain=[1, 0, 0]),
             hardware("hub", "Hub, outside size not set", ring, job.get("hub_material", "1018_cold_drawn"), finish="turned", grain=[1, 0, 0], cut=lambda: but_front(ring))]
    return parts, []


def coil(d, D, Na, L, turns=60, around=28):
    """(vertices, faces, normals) of a closed and ground coil: one dead turn at the wire's own pitch at each end, the active turns between, the ends ground flat at 0 and L.
    Where the grinding takes part of the wire away, its round side stops exactly at the flat, which is a face of its own: round stays round and flat stays flat."""
    import numpy as np
    n = int(round((Na + 2) * turns))
    u = np.linspace(0, Na + 2, n + 1)
    rise = (L - 2 * d) / Na
    z = np.where(u < 1, d * u, np.where(u > Na + 1, L - d * (Na + 2 - u), d + rise * (u - 1)))
    a, r = 2 * np.pi * u, d / 2
    slope = np.gradient(z, a)
    c = np.c_[D / 2 * np.cos(a), D / 2 * np.sin(a), z]
    out = np.c_[np.cos(a), np.sin(a), 0 * a]
    tan = np.c_[-D / 2 * np.sin(a), D / 2 * np.cos(a), slope]
    tan /= np.linalg.norm(tan, axis=1)[:, None]
    up = np.cross(out, tan)
    up *= np.sign(up[:, 2:3])
    # how much of the circle is left: down to the angle where it meets the grinding plane, below (ends at w0) or above (ends at w1)
    lift = r * up[:, 2]
    w0 = -np.pi / 2 + np.pi * np.clip((u - 1) / Na, 0, 1)            # the grid's seam runs from the underside at the bottom to the top side at the top, where the flats open it
    w1 = w0 + 2 * np.pi
    low, high = z < lift, L - z < lift
    w0[low] = np.arcsin(np.clip(-z[low] / lift[low], -1, 1))
    w1[low] = np.pi - w0[low]
    e = np.arcsin(np.clip((L - z[high]) / lift[high], -1, 1))
    w0[high], w1[high] = np.pi - e, 2 * np.pi + e
    w = w0[:, None] + (w1 - w0)[:, None] * np.linspace(0, 1, around + 1)[None]
    N = out[:, None] * np.cos(w)[..., None] + up[:, None] * np.sin(w)[..., None]
    V = c[:, None] + r * N
    V[~(low | high), -1] = V[~(low | high), 0]
    grid = lambda m, k: np.concatenate([np.c_[p, p + m, p + 1] for p in [(np.arange(k)[:, None] * m + np.arange(m - 1)[None]).ravel()]] + [np.c_[p + 1, p + m, p + m + 1] for p in [(np.arange(k)[:, None] * m + np.arange(m - 1)[None]).ravel()]])
    vs, fs, ns, at_ = [V.reshape(-1, 3)], [grid(around + 1, n)], [N.reshape(-1, 3)], (n + 1) * (around + 1)

    def face(v, f, nn):
        nonlocal at_
        g = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        back = np.einsum("ij,j->i", g, nn) < 0
        f = f.copy()
        f[back] = f[back][:, ::-1]
        vs.append(v)
        fs.append(f + at_)
        ns.append(np.tile(np.asarray(nn, float), (len(v), 1)))
        at_ += len(v)
    for cut, nn in ((low, (0, 0, -1.0)), (high, (0, 0, 1.0))):      # the ground flats, as far as they run and out to a point
        k = np.flatnonzero(cut)
        k = np.append(k, k[-1] + 1) if nn[2] < 0 else np.append(k[0] - 1, k)
        v = np.stack([V[k, 0], V[k, -1]], 1).reshape(-1, 3)
        face(v, grid(2, len(k) - 1), nn)
    for i, s in ((0, -1.0), (n, 1.0)):                              # the two cut ends of the wire
        m = around + 1
        face(V[i].copy(), np.c_[np.zeros(m - 2, int), np.arange(1, m - 1), np.arange(2, m)], s * tan[i])
    V, F, N = np.concatenate(vs), np.concatenate(fs), np.concatenate(ns)
    k = len(fs[0])
    g = np.cross(V[F[:k, 1]] - V[F[:k, 0]], V[F[:k, 2]] - V[F[:k, 0]])
    back = np.einsum("ij,ij->i", g, N[F[:k]].sum(1)) < 0
    F[:k][back] = F[:k][back][:, ::-1]
    return V, F, N


def spring(job, s, man, get):
    d, D, Na, L0, y = float(s["wire_mm"]), float(s["mean_diameter_mm"]), float(s["active_coils"]), float(s["free_length_mm"]), float(job["deflection_mm"])
    vol = math.pi / 4 * d * d * math.pi * D * float(s["total_coils"])          # wire length by section, as the sizing takes it
    parts = [part("spring", "Spring", coil(d, D, Na, L0), "music_wire", None, get.has("spring"), volume_mm3=vol, blend=coil(d, D, Na, L0 - y), finish="turned")]
    return parts, [joint("squeeze", "Squeeze", "prismatic", "spring", (0, 0, L0), (0, 0, -1), 0, y, blend={"part": "spring", "glb": None})]


PLACED = {"shaft_bearing": shaft_bearing, "screw_jack": screw_jack, "spur_gear": spur_gear, "pressure_vessel": pressure_vessel, "shaft_key": shaft_key, "spring": spring}
