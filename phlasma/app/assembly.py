"""A run's numbers and solids -> the whole thing in place: parts with poses, and the joints that move. Shape of both: CONTRACT.md.

Parts the run wrote as STEP are loaded from those files and drawn at exactly those sizes; the one thing added is the thread on a screw, which the files leave as
a plain rod at the same diameter. Parts the run only sized (a bearing, a motor, a bolt, a guide block) are drawn from the sizes it used and the maker's or
standard's dimensions (hardware.py). Whatever is there only so that the thing can be recognised (a handle, a pad, hubs, flanges, rails) is marked
`shown="context"`, and NOTES says it once in plain words. Rebuilding for a preview calls the same functions with new numbers and no STEP files (preview.py).

Nothing may sit inside anything else, beyond the fits named in OVERLAPS (tests/test_app_hardware.py measures it)."""
import math
import os

from . import hardware as H

NAMES = {"xcar": "X carriage", "ycar": "Y carriage", "base": "Base plate", "frame": "Frame", "screw": "Screw", "xmove": "X travel", "ymove": "Y travel", "screw_travel": "Screw travel"}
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
OVERLAPS = {"clamp": [("frame", "screw", "the screw's thread in its tapped hole")],
            "pressure_vessel": [("cap_1", "bolts_1", "the cap's file has no bolt holes"), ("cap_2", "bolts_2", "the cap's file has no bolt holes"),
                                ("flange_1", "bolts_1", "drawn without the holes the bolts fill"), ("flange_2", "bolts_2", "drawn without the holes the bolts fill")],
            "shaft_bearing": [("housing", "bearing_1", "pressed in"), ("housing", "bearing_2", "pressed in")]}


def notes(verb, job, s):
    """the one quiet sentence about what is drawn but not checked"""
    if verb == "clamp":
        d = float((s.get("screw") or {}).get("d", 6))
        return f"The handle and swivel pad are drawn for scale and aren't checked. This pad would take {H.swivel_pad(d)[1]:.0f} mm of the opening. The screw's file is a plain rod; cut the thread on it."
    if verb == "stage":
        up = sum(H.RAIL[s["rail_blocks"][x]][0] for x in "xy") if s.get("rail_blocks") else 0
        return f"The guide blocks and motors are the sizes the checks chose. Rails, lead screws and mounts are drawn to fit them and aren't checked; the rails lift the top by {up:g} mm."
    return {"spur_gear": "The hubs and shafts are drawn for scale and aren't checked. The gear files are solid discs with no bore: cut it to fit your shaft.",
            "pressure_vessel": "The bolt check counts on a flange at each end. The tube and cap files don't have the flanges, bolt holes or the seal drawn here.",
            "screw_jack": "The screw's file is a plain rod; the thread is drawn to its real size. The nut is drawn as a plain block.",
            "shaft_bearing": "The bearings' bore, outside and width are checked; their balls and cage are only drawn. The housing has 1 mm of air round the shaft and no mounting holes yet.",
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
        parts, joints = dress(parts, joints, names, summary or {})
    return parts, joints, names


def _by(items):
    return {x["id"]: x for x in items}


def _dress_clamp(parts, joints, n, s):
    """the thread on the screw, a sliding T-bar at its top and a pad that swivels at its tip. The pad slides; the screw and the bar turn in it."""
    from ..cad.clamp import ISO_COARSE
    P, slide = _by(parts), joints[0]
    d, L, O = float(n["d"]), float(n["L"]), float(n["O"])
    pitch = (s.get("screw") or {}).get("pitch") or next(p for _, x, p, _ in ISO_COARSE if x == d)
    screw = P["screw"]
    screw.update(volume_mm3=float(screw["solid"].volume), solid=H.thread(d, pitch, L), thread={"d": d, "pitch": pitch, "length": L}, finish="blackoxide")
    P["frame"].update(finish="plate", grain=[0, 1, 0] if n["H"] >= n["W"] else [1, 0, 0])
    pad, h = H.swivel_pad(d)
    parts += [hardware("handle", "T-bar handle", H.handle(d, 12 * d), "steel_zinc", at_pose(screw["pose"], z=L), finish="zinc"), hardware("pad", "Swivel pad", pad, "steel_zinc", list(screw["pose"]), finish="zinc")]
    slide.update(child="pad", min=-(O - h))
    turn = dict(kind="revolute", origin=slide["origin"], axis=slide["axis"])
    return parts, [slide, rides("screw_turn", "screw", slide, 360.0 / pitch, parent="pad", **turn), rides("handle_turn", "handle", slide, 360.0 / pitch, parent="pad", **turn)]


def at_pose(pose, x=0.0, y=0.0, z=0.0):
    """a pose moved along its own axes"""
    p = list(pose)
    for r in range(3):
        p[4 * r + 3] += p[4 * r] * x + p[4 * r + 1] * y + p[4 * r + 2] * z
    return p


def _dress_stage(parts, joints, n, s):
    """rails, blocks, lead screws and motors between the plates, at the sizes the run chose. The plates move up by the height of the guides; their own sizes stay."""
    if not s.get("chosen") or not s.get("rail_blocks"):
        return parts, joints
    from ..cad.materials import MOTORS
    P, J = _by(parts), _by(joints)
    up = {a: float(H.RAIL[s["rail_blocks"][a]][0]) for a in "xy"}
    n.update(rise_x=up["x"], rise_y=up["y"])
    for k, dz in (("ycar", up["y"]), ("xcar", up["y"] + up["x"])):
        P[k]["pose"] = at_pose(P[k]["pose"], z=dz)
    J["ymove"]["origin"][2] += up["y"]
    J["xmove"]["origin"][2] += up["y"] + up["x"]
    for k, (w, d) in (("base", ("bw", "bd")), ("ycar", ("yw", "yd")), ("xcar", ("xw", "xd"))):
        P[k].update(finish="plate", grain=[1, 0, 0] if n[w] >= n[d] else [0, 1, 0])
    for a, low, top, run, across in (("y", "base", "ycar", float(n["bd"]), float(n["yw"])), ("x", "ycar", "xcar", float(n["yw"]), float(n["xd"]))):
        size, c, lead = s["rail_blocks"][a], s["chosen"][a], float(s["chosen"][a]["lead_mm"])
        h, _, W, _, Lb, *_ = H.RAIL[size]
        z0 = float(n["bt"]) if a == "y" else float(n["bt"] + n["yt"]) + up["y"]                     # the face the rails are bolted to
        under = float(n["bt"]) if a == "y" else float(n["yt"])
        reach = float(n["yd"] if a == "y" else n["xw"]) / 2 - Lb / 2 - 2                         # blocks sit just inside the plate's ends
        side = across / 2 - W / 2 - (8 if a == "y" else 5)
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
    from build123d import Box, Cylinder, Pos, Axis
    b, d, L = s["bearing_data"], float(s["shaft_diameter_mm"]), float(job["span_mm"])
    D, B = float(b["D"]), float(b["B"])
    bore = float(s.get("body_diameter_mm") or d) + 2          # 1 mm of air round the shaft, as the generator cuts it

    def block():
        h = Box(L + 2 * B + 20, D + 16, D + 16)
        for x in (-L / 2, L / 2):
            h = h - Pos(x, 0, 0) * Cylinder(D / 2, B).rotate(Axis.Y, 90)
        return h - Cylinder(bore / 2, L + 2 * B + 30).rotate(Axis.Y, 90)
    shaft, f1 = get("shaft", lambda: Cylinder(d / 2, L + 2 * B + 10))
    housing, f2 = get("housing", block)
    ring, cage = H.bearing(float(b["d"]), D, B), H.cage(float(b["d"]), D, B)
    full = (D * D - float(b["d"]) ** 2) * math.pi / 4 * B
    lie = lambda x: at(x, rot=Z_TO_X)
    parts = [part("shaft", "Shaft", shaft, job.get("shaft_material", "1018_cold_drawn"), lie(0), f1, finish="ground", grain=[0, 0, 1]),
             part("bearing_1", f"Bearing {s['bearing']}, end 1", ring, "bearing_steel", lie(-L / 2), glb="bearing", finish="ground", volume_mm3=full), part("bearing_2", f"Bearing {s['bearing']}, end 2", ring, "bearing_steel", lie(L / 2), glb="bearing", finish="ground", volume_mm3=full),
             hardware("cage_1", "Ball cage, end 1", cage, "steel_zinc", lie(-L / 2), glb="cage", finish="zinc"), hardware("cage_2", "Ball cage, end 2", cage, "steel_zinc", lie(L / 2), glb="cage", finish="zinc"),
             part("housing", "Housing block", housing, "1018_cold_drawn", None, f2, context=True, finish="ground", grain=[1, 0, 0], cut=lambda: behind(housing))]
    return parts, [joint("turn", "Shaft", "revolute", "shaft", (0, 0, 0), (1, 0, 0), -180, 180)]


def behind(solid):
    """the half of a solid behind the plane y = 0: what a section view keeps"""
    from build123d import Align, Box, Pos
    b = solid.bounding_box()
    return solid & Pos((b.min.X + b.max.X) / 2, 0, (b.min.Z + b.max.Z) / 2) * Box(b.size.X + 2, b.max.Y + 1, b.size.Z + 2, align=(Align.CENTER, Align.MIN, Align.CENTER))


def screw_jack(job, s, man, get):
    from build123d import Box, Cylinder
    from ..cad.materials import MOTORS
    d, P, L = float(s["geometry"]["d"]), float(s["geometry"]["P"]), float(job["stroke_mm"])
    long = L + 40
    screw, f1 = get("screw", lambda: Cylinder(d / 2, long))                          # drawn standing on the motor's face, with its thread
    nut, f2 = get("nut", lambda: Box(2.5 * d, 2.5 * d, 1.5 * d) - Cylinder(d / 2, 1.5 * d + 2))
    parts = [part("screw", f"{s['screw']} screw", H.thread(d, P, long, "trap"), job.get("screw_material", "1018_cold_drawn"), None, f1, volume_mm3=float(screw.volume), finish="turned", thread={"d": d, "pitch": P, "length": long}),
             part("nut", "Nut", nut, job.get("nut", "bronze"), at(z=(long - L) / 2), f2, finish="bronze", grain=[0, 0, 1])]
    m = MOTORS.get(s["motor"])
    if m:
        black, bells = H.motor(m["frame_mm"], m["body_mm"], d / 2)
        parts += [part("motor", f"Motor {s['motor']}", black, "motor", finish="painted", volume_mm3=m["frame_mm"] ** 2 * m["body_mm"]), hardware("motor_ends", "Motor end bells", bells, "cast_aluminium", finish="cast")]
    return parts, [joint("travel", "Nut travel", "prismatic", "nut", (0, 0, (long - L) / 2), (0, 0, 1), 0, L), joint("turn", "Screw", "revolute", "screw", (0, 0, 0), (0, 0, -1), 0, 360 * L / P, ratio_of={"joint": "travel", "ratio": 360.0 / P})]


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
    m, n1, n2, F, C = float(s["module_mm"]), int(s["pinion_teeth"]), int(s["gear_teeth"]), float(s["face_width_mm"]), float(s["centre_distance_mm"])

    def wheel(name, n):
        # the same outline and width the run's files hold, as a mesh: reading a gear's STEP back takes about 10 ms a face, and a gear has thousands
        mesh, vol = prism(tooth_outline(m, n), F)
        return {"solid": mesh, "volume_mm3": vol, "step": get.has(name)}
    mat = job.get("material", "1018_cold_drawn")
    parts = [{**part("pinion", f"Pinion, {n1} teeth", None, mat), **wheel("pinion", n1)}, {**part("gear", f"Gear, {n2} teeth", None, mat, at(C, rot=spin(math.pi - math.pi / n2))), **wheel("gear", n2)}]      # the same phase the run's mesh check used
    for p in parts:
        p.update(finish="ground")
    turn = [joint("pinion_turn", "Pinion", "revolute", "pinion", (0, 0, 0), (0, 0, 1), -180, 180), joint("gear_turn", "Gear", "revolute", "gear", (C, 0, 0), (0, 0, 1), -180.0 * n1 / n2, 180.0 * n1 / n2, ratio_of={"joint": "pinion_turn", "ratio": -n1 / n2})]
    for p, n in ((0, n1), (1, n2)):
        root = m * (n / 2 - 1.25)
        R = min(0.66 * root, root - 1.5 * m) if n == min(n1, n2) else min(0.5 * root, 0.9 * m * (min(n1, n2) / 2 - 1.25))      # the large gear's shaft is a little stouter than the small one's
        name = parts[p]["id"]
        parts.append(hardware(f"{name}_hub", f"{name.capitalize()} hub and shaft", gear_hub(R, F), mat, parts[p]["pose"], finish="turned"))
        turn.append(rides(f"{name}_hub_turn", f"{name}_hub", turn[p]))
    return parts, turn


def gear_hub(R, F):
    """a hub and its shaft as they show outside a gear's two faces (the gear itself is a solid disc), a set screw in the hub"""
    r, h = 0.58 * R, 0.4 * F
    c = 0.05 * R
    front = H.lathe([(0, F), (R, F), (R, F + h - c), (R - c, F + h), (r + c, F + h), (r, F + h - c), (r, F + h + 0.35 * F - c), (r - c, F + h + 0.35 * F), (0, F + h + 0.35 * F)], 64)
    back = H.lathe([(0, -0.4 * F), (r - c, -0.4 * F), (r, -0.4 * F + c), (r, 0), (0, 0)], 64)
    return H.join(front, back)


def pressure_vessel(job, s, man, get):
    from build123d import Cylinder
    ro, t, tc, L, rbc, n = float(s["outer_radius_mm"]), float(s["wall_mm"]), float(s["cap_thickness_mm"]), float(job["length_mm"]), float(s["bolt_circle_radius_mm"]), int(s["bolts"])
    bolt = (((man or {}).get("stages") or {}).get("bolted") or [{}])[0]
    d, pitch, grip = float(bolt.get("d_mm", 6.0)), float(bolt.get("pitch_mm", 1.0)), float(bolt.get("grip_mm", tc + 8.0))
    rc, lip = rbc + 1.5 * d, grip - tc                         # the bolt check clamps the cap to this much more metal: a flange the tube's own file does not have
    tube, f1 = get("tube", lambda: Cylinder(ro, L) - Cylinder(ro - t, L + 2))
    cap, f2 = get("cap", lambda: Cylinder(rc, tc))
    mat = job.get("material", "6061_T6")
    half = {"a0": 0.0, "a1": math.pi}
    top = L / 2
    seal, cs = ro + 0.5 * (rbc - 0.55 * d - ro), 1.5            # an O-ring between the wall and the bolts: 3 mm cord, squeezed a fifth into its groove
    cs = min(cs, 0.35 * (rbc - 0.55 * d - ro), 0.35 * lip if lip > 0 else 0.0)

    def flange(**kw):
        g, deep = 1.15 * cs, 1.6 * cs
        return H.lathe([(ro, top - lip), (rc - 0.5, top - lip), (rc, top - lip + 0.5), (rc, top), (seal + g, top), (seal + g, top - deep), (seal - g, top - deep), (seal - g, top), (ro, top)], 96, closed=True, **kw)
    _, k, m, _, w = H.hexes(d)
    reach = grip + 2 * w + m + 2 * pitch                       # through both washers and the nut, two threads past it
    over = top + tc + w
    one = H.join(H.washer(d, top + tc), H.head(d, over), H.move(H.thread(d, pitch, reach, n=16), 0, 0, over - reach), H.washer(d, top - lip - w), H.nut(d, top - lip - w - m))

    def bolts(side=0):                                         # side: leave out the bolts in front of the cut, whole ones stay, as on a section drawing
        turns = [a for a in (2 * math.pi * i / n for i in range(n)) if side * math.sin(a) > -0.01]
        return H.join(*[H.move(one, rbc * math.cos(a), rbc * math.sin(a), 0, spin(a + math.pi / 6)) for a in turns])
    parts = [part("tube", "Tube", tube, mat, None, f1, finish="turned", cut=lambda: H.pipe(ro - t, ro, -top, top, n=96, **half)),
             *[part(f"cap_{i}", f"End cap, {w}", cap, mat, at(z=z), f2, glb="cap", finish="turned", cut=lambda: H.lathe([(0, -tc / 2), (rc, -tc / 2), (rc, tc / 2), (0, tc / 2)], 96, **half)) for i, w, z in ((1, "top", top + tc / 2), (2, "bottom", -top - tc / 2))],
             *[part(f"bolts_{i}", f"{w} bolts, {n} of M{d:g}", bolts(), "8.8_steel", at(rot=r), glb="bolts", finish="blackoxide", cut=(lambda: bolts(1)) if i == 1 else (lambda: bolts(-1)), cut_key=f"bolts_{i}") for i, w, r in ((1, "Top", None), (2, "Bottom", TURN_OVER))]]
    if lip > 0:
        ring = H.torus(seal, 1.05 * cs, 0.79 * cs, top - 0.8 * cs)
        parts += [hardware(f"flange_{i}", f"Flange the bolts need, {w}", flange(), mat, at(rot=r), glb="flange", finish="turned", cut=(lambda: flange(**half)) if i == 1 else (lambda: flange(a0=math.pi, a1=2 * math.pi)), cut_key=f"flange_{i}") for i, w, r in ((1, "top", None), (2, "bottom", TURN_OVER))]
        parts += [hardware(f"seal_{i}", f"O-ring, {w}", ring, "rubber", at(rot=r), glb="seal", finish="rubber", cut=(lambda: H.torus(seal, 1.05 * cs, 0.79 * cs, top - 0.8 * cs, **half)) if i == 1 else (lambda: H.torus(seal, 1.05 * cs, 0.79 * cs, top - 0.8 * cs, a0=math.pi, a1=2 * math.pi)), cut_key=f"seal_{i}") for i, w, r in ((1, "top", None), (2, "bottom", TURN_OVER))]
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
