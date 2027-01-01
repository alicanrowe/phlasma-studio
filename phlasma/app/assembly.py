"""A run's numbers and solids -> the whole thing in place: parts with poses, and the joints that move. Shape of both: CONTRACT.md.

Parts the run wrote as STEP are loaded from those files and drawn at exactly those sizes; the one thing added is the thread on a screw, which the files leave as
a plain rod at the same diameter. Everything the run asks someone to make is drawn from its file. What they buy (a bearing, a motor, a bolt, a guide block, a rail) is
drawn from the sizes the run used and the maker's or standard's dimensions (hardware.py); what of that no check sized is marked `shown="context"`, and NOTES says
the rest once in plain words. Rebuilding for a preview calls the same functions with new numbers and no STEP files (preview.py).

Nothing may sit inside anything else, beyond the fits named in OVERLAPS (tests/test_app_hardware.py measures it)."""
import math
import os

from . import hardware as H

NAMES = {"xcar": "X carriage", "ycar": "Y carriage", "base": "Base plate", "frame": "Frame", "screw": "Screw", "xmove": "X travel", "ymove": "Y travel", "screw_travel": "Screw travel", "pad": "Swivel pad", "handle_hub": "Handle hub", "handle_bar": "Handle bar"}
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
OVERLAPS = {"clamp": [("frame", "screw", "the screw's thread in its tapped hole"), ("handle_hub", "screw", "the same thread in the hub"), ("handle_bar", "handle_balls", "the bar's ends screwed into the balls")],
            "screw_jack": [("nut", "screw", "the nut's file is bored to the core of the thread it is tapped with")],
            "shaft_bearing": [("housing", "bearing_1", "pressed in"), ("housing", "bearing_2", "pressed in")]}


def notes(verb, job, s):
    """the one quiet sentence about what is drawn but not checked"""
    if verb == "clamp":
        return "The pad and the handle have files, but they aren't checked. The whole opening is there with the pad on. The screw's file is a plain rod; cut the thread on it."
    if verb == "stage":
        up = sum(H.RAIL[s["rail_blocks"][x]][0] for x in "xy") if s.get("rail_blocks") else 0
        return f"The guide blocks and motors are the sizes the checks chose. The plates have the holes for the rails and blocks. Screw supports and motor mounts are drawn to fit and have no holes yet. Rails and blocks lift the top by {up:g} mm."
    if verb == "spur_gear":
        solid = [k for k, w in (s.get("wheels") or {}).items() if w["kind"] == "shaft"]
        return ("The shafts are sized for twist only and drawn short." if not solid else f"The {' and the '.join(solid)} {'is' if len(solid) == 1 else 'are'} one piece with {'its' if len(solid) == 1 else 'their'} shaft: a bore would leave too little metal. The shafts are sized for twist only.")
    return {"pressure_vessel": "The tube's file has its flanges, bolt holes and O-ring grooves. The flange check is a simple one; how the flange bends the thin wall isn't checked.",
            "screw_jack": "The screw's file is a plain rod; the thread is drawn to its real size. The nut's file is bored for tapping. Wear of the nut isn't checked.",
            "shaft_bearing": "The bearings' bore, outside and width are checked; their balls and cage are only drawn. The housing's strength isn't checked.",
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


START = 0.35          # the clamp is shown with its screw this far down the opening: it reads as a clamp, and fills less of the window than one wound right out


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
    n["start"] = slide["value"] = -round(START * O)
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
    """rails, blocks, lead screws and motors between the plates, at the sizes the run chose. The plates move up by the height of the guides; their own sizes stay."""
    if not s.get("chosen") or not s.get("rail_blocks"):
        return parts, joints
    from ..cad.materials import MOTORS
    from ..cad.stage import drill, guides
    P, J = _by(parts), _by(joints)
    for k, holes in (s.get("drill") or {}).items():          # a preview leaves the holes to here
        P[k]["solid"] = drill(P[k]["solid"], holes)
    up = {a: float(H.RAIL[s["rail_blocks"][a]][0]) for a in "xy"}
    at_ = guides(tuple(float(n[k]) for k in ("bd", "yw", "yd", "xw", "xd")), s["rail_blocks"])          # where the generator put the holes
    n.update(rise_x=up["x"], rise_y=up["y"])
    for k, dz in (("ycar", up["y"]), ("xcar", up["y"] + up["x"])):
        P[k]["pose"] = at_pose(P[k]["pose"], z=dz)
    J["ymove"]["origin"][2] += up["y"]
    J["xmove"]["origin"][2] += up["y"] + up["x"]
    for k, (w, d) in (("base", ("bw", "bd")), ("ycar", ("yw", "yd")), ("xcar", ("xw", "xd"))):
        P[k].update(finish="plate", grain=[1, 0, 0] if n[w] >= n[d] else [0, 1, 0])
    for a, run in (("y", float(n["bd"])), ("x", float(n["yw"]))):
        size, c, lead = s["rail_blocks"][a], s["chosen"][a], float(s["chosen"][a]["lead_mm"])
        h = H.RAIL[size][0]
        z0 = float(n["bt"]) if a == "y" else float(n["bt"] + n["yt"]) + up["y"]                     # the face the rails are bolted to
        under = float(n["bt"]) if a == "y" else float(n["yt"])
        reach, side = at_[a]["reach"], at_[a]["side"]
        rot = ((0, -1, 0), (1, 0, 0), (0, 0, 1)) if a == "y" else ((-1, 0, 0), (0, -1, 0), (0, 0, 1))  # drawn along +X with the motor at that end; Y's motor goes to the back, X's to the left
        pose = at(z=z0, rot=rot)
        rail, screws = H.rail(size, run - 10)
        steel, caps = H.block(size)
        two = lambda m: H.join(*[H.move(m, 0, y) for y in (-side, side)])
        four = lambda m: H.join(*[H.move(m, x, y) for x in (-reach, reach) for y in (-side, side)])
        hc, M = h / 2, MOTORS[c["motor"]]
        f = M["frame_mm"]
        around = lambda w, lo, hi, t, x, r=4.15: H.move(H.polygon([(lo, -w), (hi, -w), (hi, w), (lo, w)], t, hole=r, c=0.4), x, 0, hc, UPRIGHT)
        end, A = run / 2, a.upper()
        plate = 5.0
        low_edge = -min(f / 2, hc + under)
        mount = H.join(around(13, -hc, max(hc - 1, 4.7), 10, -end + 1), around(13, -hc, max(hc - 1, 4.7), 10, end - 11), around(f / 2, low_edge, f / 2, plate, end, 19.2 if f > 50 else 11.15))
        black, bells = H.motor(f, M["body_mm"], 4.15)
        lie_m = ((0, 0, -1), (0, 1, 0), (1, 0, 0))                                                   # the motor's shaft points back along -X, into the stage
        put = lambda m: H.move(m, end + plate, 0, hc, lie_m)
        nut = H.move(H.polygon([(-hc + 0.5, -12), (hc, -12), (hc, 12), (-hc + 0.5, 12)], 20, hole=4.02, c=0.3), -10, 0, hc, UPRIGHT)
        starts = max(1, round(lead / 2))
        parts += [hardware(f"{a}_rails", f"{A} rails, {size[:-1]}", two(rail), "rail_steel", pose, finish="ground", grain=[1, 0, 0]), hardware(f"{a}_rail_screws", f"{A} rail screws", two(screws), "8.8_steel", pose, finish="blackoxide"),
                  hardware(f"{a}_blocks", f"{A} guide blocks, {size}", four(steel), "rail_steel", pose, finish="ground", grain=[1, 0, 0]), hardware(f"{a}_block_ends", f"{A} block end caps", four(caps), "black_plastic", pose, finish="painted"),
                  hardware(f"{a}_screw", f"{A} lead screw, 8 mm with {lead:g} mm lead", H.thread(8.0, 2.0, run + plate - 2, "trap", starts, n=20), "304_annealed", at_pose(pose, x=-end + 2, z=hc), finish="turned", thread={"d": 8.0, "pitch": 2.0, "length": run + plate - 2}),
                  hardware(f"{a}_nut", f"{A} nut", nut, "bronze", pose, finish="bronze"), hardware(f"{a}_mounts", f"{A} screw supports and motor mount", mount, "6061_T6", pose, finish="ground", grain=[0, 1, 0]),
                  hardware(f"{a}_motor", f"{A} motor, {c['motor']}", put(black), "motor", pose, finish="painted"), hardware(f"{a}_motor_ends", f"{A} motor end bells", put(bells), "cast_aluminium", pose, finish="cast")]
        # a part drawn along Z and laid along the stage
        parts[-5]["pose"] = [float(v) for v in _turn(parts[-5]["pose"], Z_TO_X)]
        move = J[a + "move"]
        for k in ("blocks", "block_ends", "nut"):
            joints.append(rides(f"{a}_{k}_ride", f"{a}_{k}", move, parent=move["parent"] if a == "x" else None))
        if a == "x":
            for k in ("rails", "rail_screws", "mounts", "motor", "motor_ends"):
                joints.append(rides(f"x_{k}_ride", f"x_{k}", J["ymove"]))
        ax = [float(v) for v in move["axis"]]
        joints.append(rides(f"{a}_screw_turn", f"{a}_screw", move, 360.0 / lead, parent="ycar" if a == "x" else None, kind="revolute", origin=[0, 0, z0 + hc], axis=[-v for v in ax]))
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
    parts += [hardware(f"ring_{i}", f"Retaining ring, end {i}", clip, "music_wire", lie(x), glb="ring", finish="blackoxide") for i, x in ((1, -mid), (2, mid))]
    return parts, [joint("turn", "Shaft", "revolute", "shaft", (0, 0, 0), (1, 0, 0), -180, 180)]


def behind(solid):
    """the half of a solid behind the plane y = 0: what a section view keeps"""
    from build123d import Align, Box, Pos
    b = solid.bounding_box()
    return solid & Pos((b.min.X + b.max.X) / 2, 0, (b.min.Z + b.max.Z) / 2) * Box(b.size.X + 2, b.max.Y + 1, b.size.Z + 2, align=(Align.CENTER, Align.MIN, Align.CENTER))


def screw_jack(job, s, man, get):
    from ..cad import screw_jack as SJ
    from ..cad.materials import MOTORS
    d, P, L = float(s["geometry"]["d"]), float(s["geometry"]["P"]), float(job["stroke_mm"])
    long, low = SJ.rod_length(d, L), SJ.END + SJ.nut_size(d)["length"] / 2
    screw, f1 = get("screw", lambda: SJ.rod_solid(d, P, long))                          # drawn standing on the motor's face, with its thread
    nut, f2 = get("nut", lambda: SJ.nut_solid(d, P))
    parts = [part("screw", f"{s['screw']} screw", H.thread(d, P, long, "trap"), job.get("screw_material", "1018_cold_drawn"), None, f1, volume_mm3=float(screw.volume), finish="turned", thread={"d": d, "pitch": P, "length": long}),
             part("nut", "Nut", nut, job.get("nut", "bronze"), at(z=low), f2, finish="bronze", grain=[0, 0, 1])]
    m = MOTORS.get(s["motor"])
    if m:
        black, bells = H.motor(m["frame_mm"], m["body_mm"], d / 2)
        parts += [part("motor", f"Motor {s['motor']}", black, "motor", finish="painted", volume_mm3=m["frame_mm"] ** 2 * m["body_mm"]), hardware("motor_ends", "Motor end bells", bells, "cast_aluminium", finish="cast")]
    return parts, [joint("travel", "Nut travel", "prismatic", "nut", (0, 0, low), (0, 0, 1), 0, L), joint("turn", "Screw", "revolute", "screw", (0, 0, 0), (0, 0, -1), 0, 360 * L / P, ratio_of={"joint": "travel", "ratio": 360.0 / P})]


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


def spur_gear(job, s, man, get):
    from ..cad.gear_profile import tooth_outline
    from ..cad.spur_gear import wheels
    m, n1, n2, F, C = float(s["module_mm"]), int(s["pinion_teeth"]), int(s["gear_teeth"]), float(s["face_width_mm"]), float(s["centre_distance_mm"])
    W = s.get("wheels") or wheels(job, m, n1, n2, F, float(job["torque_nm"]) if job.get("torque_nm") else 9549.3 * float(job["power_kw"]) / float(job["pinion_rpm"]))

    def wheel(name, n):
        # the same outline, width, bore and boss the run's files hold, as a mesh: reading a gear's STEP back takes about 10 ms a face, and a gear has thousands
        mesh, vol = toothed(tooth_outline(m, n), F, W[name])
        return {"solid": mesh, "volume_mm3": vol, "step": get.has(name)}
    mat = job.get("material", "1018_cold_drawn")
    parts = [{**part("pinion", f"Pinion, {n1} teeth", None, mat), **wheel("pinion", n1)}, {**part("gear", f"Gear, {n2} teeth", None, mat, at(C, rot=spin(math.pi - math.pi / n2))), **wheel("gear", n2)}]      # the same phase the run's mesh check used
    for p in parts:
        p.update(finish="ground")
    turn = [joint("pinion_turn", "Pinion", "revolute", "pinion", (0, 0, 0), (0, 0, 1), -180, 180), joint("gear_turn", "Gear", "revolute", "gear", (C, 0, 0), (0, 0, 1), -180.0 * n1 / n2, 180.0 * n1 / n2, ratio_of={"joint": "pinion_turn", "ratio": -n1 / n2})]
    for p in (0, 1):
        name = parts[p]["id"]
        w = W[name]
        if w["kind"] != "bore":
            continue
        r, k, over = w["shaft_mm"] / 2, w["key"], 1.2 * w["shaft_mm"]
        up = F + w["hub_l"]
        c = 0.06 * r
        parts.append(hardware(f"{name}_shaft", f"{name.capitalize()} shaft", H.move(keyed_bar(r, k, up + 2 * over, over, up), 0, 0, -over), "1018_cold_drawn", parts[p]["pose"], finish="ground", grain=[0, 0, 1]))
        y = r + k["t2"] - 0.1 - k["h"]                                                            # the key stands 0.1 mm clear of the top of its seat
        parts.append(hardware(f"{name}_key", f"{name.capitalize()} key, {k['b']:g} by {k['h']:g} by {k['L']:g}", H.box(-k["b"] / 2, k["b"] / 2, y, y + k["h"], up / 2 - k["L"] / 2, up / 2 + k["L"] / 2, min(c, 0.2)), "1018_cold_drawn", parts[p]["pose"], finish="ground", grain=[0, 0, 1]))
        turn += [rides(f"{name}_{q}_turn", f"{name}_{q}", turn[p]) for q in ("shaft", "key")]
    return parts, turn


def toothed(outline, F, w):
    """(mesh, volume) of a gear on z = 0 to F with its bore, key seat and boss, or in one piece with its shaft: the same solid the generator writes"""
    import numpy as np
    from ..cad.spur_gear import bore_outline
    (V, T, N), vol = prism(outline, F)
    sides = (T < 2 * (len(outline) + 1)).all(1)                                                # the two fanned faces go: they get a hole
    teeth = V, T[~sides], N
    ring = lambda r, n=72: r * np.c_[np.cos(np.arange(n) * 2 * np.pi / n), np.sin(np.arange(n) * 2 * np.pi / n)]
    face = lambda loops, z, nz: H.flat(loops, (0, 0, nz), lambda q: np.c_[q, np.full(len(q), z)])
    r = w["shaft_mm"] / 2
    if w["kind"] == "shaft":
        b, c = w["stub"], 0.06 * r
        ends = [H.lathe([(r, F), (r, F + b - c), (r - c, F + b), (0, F + b)], 72), H.lathe([(0, -b), (r - c, -b), (r, -b + c), (r, 0)], 72)]
        return H.join(teeth, face([outline, ring(r)], 0, -1), face([outline, ring(r)], F, 1), *ends), vol + 2 * b * math.pi * r * r
    hole, hub, R = np.array(bore_outline(w)), w["hub_l"], w["hub_d"] / 2
    out = [teeth, face([outline, hole], 0, -1), well(hole, 0, F + hub), face([outline, ring(R)] if hub else [outline, hole], F, 1)]
    if hub:
        out += [H.lathe([(R, F), (R, F + hub)], 72), face([ring(R), hole], F + hub, 1)]
    P, Q = hole, np.roll(hole, -1, 0)
    area = 0.5 * float((P[:, 0] * Q[:, 1] - Q[:, 0] * P[:, 1]).sum())
    return H.join(*out), vol - area * (F + hub) + hub * math.pi * R * R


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


def keyed_bar(r, k, length, z0, up):
    """a shaft from z = 0 with the seat for its key cut in, the key centred on a hub that runs from z0 to z0 + up"""
    import numpy as np
    b, c, mid = k["b"] / 2, 0.06 * r, z0 + up / 2
    lo, hi, floor = mid - k["L"] / 2 - 0.1, mid + k["L"] / 2 + 0.1, r + k["t2"] - 0.1 - k["h"] - 0.02
    b += 0.02
    a = math.asin(b / r)
    arc = np.linspace(math.pi / 2 + a, 2.5 * math.pi - a, 73)
    open_ = np.c_[r * np.cos(arc), r * np.sin(arc)]
    top = np.linspace(math.pi / 2 - a, math.pi / 2 + a, 9)
    cap = np.c_[r * np.cos(top), r * np.sin(top)]
    whole = np.r_[open_, cap[1:-1]]
    seat = np.r_[open_, [[b, floor], [-b, floor]]]

    wall = lambda loop, z0, z1: well(loop[::-1], z0, z1)                                       # a hole's wall, turned inside out: the outside of a bar
    face = lambda loop, z, nz: H.flat([loop], (0, 0, nz), lambda q: np.c_[q, np.full(len(q), z)])
    plug = np.r_[[[-b, floor], [b, floor]], cap]
    tip = whole * (1 - c / r)
    k = len(whole)
    i = np.arange(k)
    cone = [H._face(np.r_[np.c_[p, np.full(k, z0)], np.c_[q, np.full(k, z1)]], np.r_[np.c_[i, np.roll(i, -1), k + np.roll(i, -1)], np.c_[i, k + np.roll(i, -1), k + i]], np.tile(np.c_[whole / r, np.full(k, nz)] / math.hypot(1, nz), (2, 1)))
            for p, q, z0, z1, nz in ((tip, whole, 0.0, c, -1.0), (whole, tip, length - c, length, 1.0))]
    return H.join(wall(whole, c, lo), wall(seat, lo, hi), wall(whole, hi, length - c), face(plug, lo, 1), face(plug, hi, -1), *cone, face(tip, 0, -1), face(tip, length, 1))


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
    from build123d import Box, Cylinder, Pos, Axis
    b, h, L, hub = float(s["key_width_mm"]), float(s["key_height_mm"]), float(s["key_length_mm"]), float(job["hub_length_mm"])
    d, ro, stub = key_room(job, s)
    key, f = get("key", lambda: Box(L, b, h))
    seat = Pos(0, 0, d / 2)                                    # half the key in the shaft and half in the hub, as the crushing check takes it
    shaft = Cylinder(d / 2, stub).rotate(Axis.Y, 90) - seat * Box(L, b, h)
    ring = (Cylinder(ro, hub) - Cylinder(d / 2, hub + 2)).rotate(Axis.Y, 90) - seat * Box(hub + 2, b, h)
    parts = [part("key", "Key", key, job.get("key_material", "1018_cold_drawn"), at(z=d / 2), f, finish="ground", grain=[1, 0, 0]), hardware("shaft", "Shaft", shaft, job.get("shaft_material", "1018_cold_drawn"), finish="turned", grain=[1, 0, 0]),
             hardware("hub", "Hub, outside size not set", ring, job.get("hub_material", "1018_cold_drawn"), finish="turned", grain=[1, 0, 0], cut=lambda: behind(ring))]
    return parts, []


def coil(d, D, Na, L, turns=48, around=20):
    """(vertices, faces, normals) of a closed and ground coil: one dead turn at the wire's own pitch at each end, the active turns between, the ends cut flat at 0 and L"""
    import numpy as np
    n = int(round((Na + 2) * turns))
    u = np.linspace(0, Na + 2, n + 1)
    rise = (L - 2 * d) / Na
    z = np.where(u < 1, d * u, np.where(u > Na + 1, L - d * (Na + 2 - u), d + rise * (u - 1)))
    a = 2 * np.pi * u
    slope = np.gradient(z, a)
    c = np.c_[D / 2 * np.cos(a), D / 2 * np.sin(a), z]
    out = np.c_[np.cos(a), np.sin(a), 0 * a]
    tan = np.c_[-D / 2 * np.sin(a), D / 2 * np.cos(a), slope]
    tan /= np.linalg.norm(tan, axis=1)[:, None]
    up = np.cross(out, tan)
    up *= np.sign(up[:, 2:3])
    w = np.linspace(0, 2 * np.pi, around, endpoint=False)
    N = out[:, None] * np.cos(w)[None, :, None] + up[:, None] * np.sin(w)[None, :, None]
    V = c[:, None] + d / 2 * N
    low, high = V[..., 2] < 0, V[..., 2] > L
    V[..., 2] = np.clip(V[..., 2], 0, L)
    N[low], N[high] = (0, 0, -1), (0, 0, 1)
    i, k = np.meshgrid(np.arange(n), np.arange(around), indexing="ij")
    p, q = i * around + k, i * around + (k + 1) % around
    F = np.concatenate([np.stack([p, p + around, q], -1).reshape(-1, 3), np.stack([q, p + around, q + around], -1).reshape(-1, 3)])
    V, N = V.reshape(-1, 3), N.reshape(-1, 3)
    ends = []
    for ring, flip in ((0, False), (n, True)):                 # the cut faces at the two wire ends
        r = ring * around + np.arange(1, around - 1)
        t = np.c_[np.full(around - 2, ring * around), r, r + 1]
        ends.append(t[:, ::-1] if flip else t)
    F = np.concatenate([F, *ends])
    tri = V[F]
    if np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() < 0:
        F = F[:, ::-1]
    return V, F, N


def spring(job, s, man, get):
    d, D, Na, L0, y = float(s["wire_mm"]), float(s["mean_diameter_mm"]), float(s["active_coils"]), float(s["free_length_mm"]), float(job["deflection_mm"])
    vol = math.pi / 4 * d * d * math.pi * D * float(s["total_coils"])          # wire length by section, as the sizing takes it
    parts = [part("spring", "Spring", coil(d, D, Na, L0), "music_wire", None, get.has("spring"), volume_mm3=vol, blend=coil(d, D, Na, L0 - y), finish="turned")]
    return parts, [joint("squeeze", "Squeeze", "prismatic", "spring", (0, 0, L0), (0, 0, -1), 0, y, blend={"part": "spring", "glb": None})]


PLACED = {"shaft_bearing": shaft_bearing, "screw_jack": screw_jack, "spur_gear": spur_gear, "pressure_vessel": pressure_vessel, "shaft_key": shaft_key, "spring": spring}
