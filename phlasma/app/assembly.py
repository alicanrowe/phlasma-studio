"""A run's numbers and solids -> the whole thing in place: parts with poses, and the joints that move. Shape of both: CONTRACT.md.

Parts the run wrote as STEP are loaded from those files. Parts the run only sized (a bearing, a motor, a bolt) are drawn from the sizes it used, as plain
envelopes. Nothing is drawn whose size the run does not give, with two exceptions that carry it in their name or are see-through context parts: the
outside of a hub and the ends of a shaft stub, which only show where a key sits. Rebuilding for a preview calls the same functions with new numbers and
no STEP files (preview.py)."""
import math
import os

NAMES = {"xcar": "X carriage", "ycar": "Y carriage", "base": "Base plate", "frame": "Frame", "screw": "Screw", "xmove": "X travel", "ymove": "Y travel", "screw_travel": "Screw travel"}
I4 = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def at(x=0.0, y=0.0, z=0.0, rot=None):
    """row-major 4x4: rot = 3x3 rows"""
    R = rot or ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    return [float(v) for r, t in zip(R, (x, y, z)) for v in (*r, t)] + [0.0, 0.0, 0.0, 1.0]


Z_TO_X = ((0, 0, 1), (0, 1, 0), (-1, 0, 0))        # turn a cylinder drawn along Z to lie along X
FLIP = ((1, 0, 0), (0, -1, 0), (0, 0, -1))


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


# ---- designs built from a feature history (clamp, stage)
def from_design(design, params, out=None):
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
    return parts, joints, dict(mech._design_names)


def _nice(s):
    s = str(s).replace("_", " ").strip()
    return s[:1].upper() + s[1:]


# ---- the rest: from the numbers in the run's summary
def shaft_bearing(job, s, man, get):
    from build123d import Box, Cylinder, Pos, Axis
    b, d, L = s["bearing_data"], float(s["shaft_diameter_mm"]), float(job["span_mm"])
    D, B = float(b["D"]), float(b["B"])

    def block():
        h = Box(L + 2 * B + 20, D + 16, D + 16)
        for x in (-L / 2, L / 2):
            h = h - Pos(x, 0, 0) * Cylinder(D / 2, B).rotate(Axis.Y, 90)
        return h
    shaft, f1 = get("shaft", lambda: Cylinder(d / 2, L + 2 * B + 10))
    housing, f2 = get("housing", block)
    ring = Cylinder(D / 2, B) - Cylinder(b["d"] / 2, B + 2)
    lie = lambda x: at(x, rot=Z_TO_X)
    parts = [part("shaft", "Shaft", shaft, job.get("shaft_material", "1018_cold_drawn"), lie(0), f1),
             part("bearing_1", f"Bearing {s['bearing']}, end 1", ring, "bearing_steel", lie(-L / 2), glb="bearing"), part("bearing_2", f"Bearing {s['bearing']}, end 2", ring, "bearing_steel", lie(L / 2), glb="bearing"),
             part("housing", "Housing block, shaft hole not cut", housing, "1018_cold_drawn", None, f2, context=True)]
    return parts, [joint("turn", "Shaft", "revolute", "shaft", (0, 0, 0), (1, 0, 0), -180, 180)]


def screw_jack(job, s, man, get):
    from build123d import Box, Cylinder
    from ..cad.materials import MOTORS
    d, P, L = float(s["geometry"]["d"]), float(s["geometry"]["P"]), float(job["stroke_mm"])
    long = L + 40
    screw, f1 = get("screw", lambda: Cylinder(d / 2, long))
    nut, f2 = get("nut", lambda: Box(2.5 * d, 2.5 * d, 1.5 * d) - Cylinder(d / 2, 1.5 * d + 2))
    parts = [part("screw", f"{s['screw']} screw", screw, job.get("screw_material", "1018_cold_drawn"), at(z=long / 2), f1), part("nut", "Nut", nut, job.get("nut", "bronze"), at(z=(long - L) / 2), f2)]
    m = MOTORS.get(s["motor"])
    if m:
        parts.append(part("motor", f"Motor {s['motor']}", Box(m["frame_mm"], m["frame_mm"], m["body_mm"]), "motor", at(z=-m["body_mm"] / 2)))
    return parts, [joint("travel", "Nut travel", "prismatic", "nut", (0, 0, (long - L) / 2), (0, 0, 1), 0, L), joint("turn", "Screw", "revolute", "screw", (0, 0, 0), (0, 0, 1), 0, 360 * L / P, ratio_of={"joint": "travel", "ratio": 360.0 / P})]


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
    return parts, [joint("pinion_turn", "Pinion", "revolute", "pinion", (0, 0, 0), (0, 0, 1), -180, 180), joint("gear_turn", "Gear", "revolute", "gear", (C, 0, 0), (0, 0, 1), -180.0 * n1 / n2, 180.0 * n1 / n2, ratio_of={"joint": "pinion_turn", "ratio": -n1 / n2})]


def pressure_vessel(job, s, man, get):
    from build123d import Compound, Cylinder, Pos
    ro, t, tc, L, rbc, n = float(s["outer_radius_mm"]), float(s["wall_mm"]), float(s["cap_thickness_mm"]), float(job["length_mm"]), float(s["bolt_circle_radius_mm"]), int(s["bolts"])
    bolt = (((man or {}).get("stages") or {}).get("bolted") or [{}])[0]
    d, pitch, grip = float(bolt.get("d_mm", 6.0)), float(bolt.get("pitch_mm", 1.0)), float(bolt.get("grip_mm", tc + 8.0))
    rc, lip = rbc + 1.5 * d, grip - tc                         # the bolt check clamps the cap to this much more metal: a flange the tube's own file does not have
    tube, f1 = get("tube", lambda: Cylinder(ro, L) - Cylinder(ro - t, L + 2))
    cap, f2 = get("cap", lambda: Cylinder(rc, tc))
    mat = job.get("material", "6061_T6")
    reach = grip + 2 * pitch                                   # one thread pitch past each face
    mid = L / 2 + tc + pitch - reach / 2
    bolts = Compound(children=[Pos(rbc * math.cos(2 * math.pi * i / n), rbc * math.sin(2 * math.pi * i / n), mid) * Cylinder(d / 2, reach) for i in range(n)])
    flange = Pos(0, 0, L / 2 - lip / 2) * (Cylinder(rc, lip) - Cylinder(ro, lip + 2))
    parts = [part("tube", "Tube", tube, mat, None, f1), part("cap_1", "End cap, top", cap, mat, at(z=L / 2 + tc / 2), f2, glb="cap"), part("cap_2", "End cap, bottom", cap, mat, at(z=-L / 2 - tc / 2), f2, glb="cap"),
             part("bolts_1", f"Top bolts, {n} of M{d:g}", bolts, "8.8_steel", glb="bolts"), part("bolts_2", f"Bottom bolts, {n} of M{d:g}", bolts, "8.8_steel", at(rot=FLIP), glb="bolts")]
    if lip > 0:
        parts += [part("flange_1", "Flange the bolts need, top", flange, mat, glb="flange", context=True), part("flange_2", "Flange the bolts need, bottom", flange, mat, at(rot=FLIP), glb="flange", context=True)]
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
    parts = [part("key", "Key", key, job.get("key_material", "1018_cold_drawn"), at(z=d / 2), f), part("shaft", "Shaft", shaft, job.get("shaft_material", "1018_cold_drawn"), context=True),
             part("hub", "Hub, outside size not set", ring, job.get("hub_material", "1018_cold_drawn"), context=True)]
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
    parts = [part("spring", "Spring", coil(d, D, Na, L0), "music_wire", None, get.has("spring"), volume_mm3=vol, blend=coil(d, D, Na, L0 - y))]
    return parts, [joint("squeeze", "Squeeze", "prismatic", "spring", (0, 0, L0), (0, 0, -1), 0, y, blend={"part": "spring", "glb": None})]


PLACED = {"shaft_bearing": shaft_bearing, "screw_jack": screw_jack, "spur_gear": spur_gear, "pressure_vessel": pressure_vessel, "shaft_key": shaft_key, "spring": spring}
