#!/usr/bin/env python3
"""Solids and sizes for the Stinger checks, taken from the machine's own CAD program: simulation only, nothing built.

usage: shapes.py SOURCE OUT
  SOURCE  the folder with stinger.py (render-farm tower-results/stinger_r13/r13). It is copied to OUT/source and imported there.
  OUT     gets one STEP a part and dims.json: box, cylinder faces (bores, seats, holes), volume and mass of each part, and the program's own numbers

Machine parts come in world coordinates in the honing pose (stinger.build). Parts of the pitching cradle come in the cradle's own frame (x across, y along the
drum, z up; drum axis z = RC), so that the drum is not tilted. Cut files are not read: on 1 Jan 2027 those of the base, Y and bed plates were older than stinger.py."""
import json
import os
import re
import shutil
import sys

WORLD = {"tower_top_plate": "tower top plate", "yoke_arm_right": "yoke arm right", "yoke_arm_left": "yoke arm left", "reducer_flange_plate": "reducer flange plate", "base_plate": "base plate",
         "Y_plate": "Y plate", "bed_plate": "bed plate", "tower_upright": "tower upright", "bridge_leg": "bridge leg", "tower_cross_plate": "tower cross plate"}
CRADLE = {"cradle_front_plate": "cradle front plate", "drum_axle": "drum axle", "drum_core": "drum core", "drum_rear_plate": "drum rear plate", "geneva_hub": "geneva hub",
          "trunnion_drive_shaft": "trunnion drive shaft", "trunnion_idle_shaft": "trunnion idle shaft"}
NUMBERS = "T_Y U_T V_T RC G_A U_P0 U_P1 U_Q0 U_Q1 U_B0 U_R0 U_R1 U_G0 U_G1 U_FL0 U_FL1 ARM_X0 ARM_X1 CHEEK_X0 CHEEK_X1 yT FOOT Z_BASE Z_YP0 Z_YP1 Z_S Z_BED1 Y_BLK Y_B BASE_Y0 BASE_Y1 STONE_PITCH ST_W ST_L TR_PCD_R".split()
PETG = 1.27 * 0.45          # the package's own densities, g/cm3 (balance_r15.py RHO)
RHO = {"alu": 2.70, "alu_black": 2.70, "stainless": 8.0, "steel": 7.85, "steel_dark": 7.85, "black_steel": 7.85, "hss": 7.85, "brass": 8.5, "gidgee": 1.15, "nylon": PETG, "nylon_grey": PETG,
       "black": 7.85, "diamond": 7.85, "rubber": 1.2}
DRUM = ("drum ", "centre cap", "cap screw", "core O-ring", "tie rod", "geneva home magnet", "geneva magnet screw", "geneva wheel", "geneva hub", "hub set screws", "chisel", "gidgee", "guide ", "moving jaw",
        "jaw screws", "dock screws", "spring plunger")
NOT_DRUM = ("drum axle", "drum motor spacer", "geneva hub screws")
TOWER = ("tower ", "Z rail", "Z carriage", "yoke ", "6201", "6002", "reducer ", "plate screws", "Z tongue", "Z load cell", "load cell spacer", "Z T8", "Z nut", "Z lead", "Z coupler", "Z 608", "Z bearing", "Z shaft")
BRIDGE = ("bridge ", "holder ", "back tongue", "DMT Dia-Sharp", "node box", "mist manifold", "manifold bracket")


def without_small_holes(s, r_max=3.6):
    """a flat plate (thickness along z) with its screw holes filled: the base plate alone has over a hundred, and a mesh that follows them all needs more than 10 GB"""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from build123d import GeomType, Plane, Solid
    b, at = s.bounding_box(), {}
    for f in s.faces():
        if f.geom_type in (GeomType.CYLINDER, GeomType.CONE):
            g = BRepAdaptor_Surface(f.wrapped)
            q = g.Cylinder() if f.geom_type == GeomType.CYLINDER else g.Cone()
            r = f.bounding_box().size.X / 2
            if abs(q.Axis().Direction().Z()) > 0.999 and f.bounding_box().size.X > 0.99 * f.bounding_box().size.Y:
                p = q.Axis().Location()
                at.setdefault((round(p.X(), 2), round(p.Y(), 2)), []).append((r, f.geom_type))
    for (x, y), rs in at.items():
        if min(r for r, _ in rs) <= r_max and max(r for r, _ in rs) < 7.0:
            s = s + Solid.make_cylinder(max(r for r, _ in rs) + 0.05, b.size.Z, Plane(origin=(x, y, b.min.Z)))
    s = s.clean()
    return max(s.solids(), key=lambda q: q.volume)


def describe(s):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from build123d import GeomType
    b = s.bounding_box()
    cyl = []
    for i, f in enumerate(s.faces(), 1):
        if f.geom_type == GeomType.CYLINDER:
            g = BRepAdaptor_Surface(f.wrapped).Cylinder()
            a, p, q = g.Axis().Direction(), g.Axis().Location(), f.bounding_box()
            cyl.append({"cad_face": i, "r": round(g.Radius(), 4), "axis": [round(abs(v), 4) for v in (a.X(), a.Y(), a.Z())], "at": [round(v, 4) for v in (p.X(), p.Y(), p.Z())],
                        "box": [round(v, 3) for v in (q.min.X, q.min.Y, q.min.Z, q.max.X, q.max.Y, q.max.Z)]})
    return {"box": [round(v, 4) for v in (b.min.X, b.min.Y, b.min.Z, b.max.X, b.max.Y, b.max.Z)], "volume_mm3": round(s.volume, 1), "cylinders": cyl}


def lump(rows):
    """mass and its centre of (name, shape, material) rows; what the density list does not know (motor bodies, boards) is left out"""
    from build123d import CenterOf
    m = [(RHO.get(mt.split("|")[-1], 0.0) * s.volume * 1e-6, s.center(CenterOf.MASS)) for _, s, mt in rows]
    t = sum(q[0] for q in m)
    return {"kg": round(t, 3), "at": [round(sum(q[0] * getattr(q[1], k) for q in m) / t, 2) for k in "XYZ"]}


def main(src, out):
    os.makedirs(out, exist_ok=True)
    copy = os.path.join(out, "source")                                                     # a copy: importing the program rewrites its __pycache__
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(src, copy, ignore=shutil.ignore_patterns("renders", "sim", "web", "anim", "print", "__pycache__", "*.glb", "*.mp4", "*.png"))
    sys.path.insert(0, copy)
    import stinger as S
    from build123d import Compound, export_step, import_step
    world = [(p.name, p.shape, p.mat) for p in S.build("hone")]
    local = S.drum(0.0) + S.chambers(0.0, 25.0) + S.cradle(0.0, S.geneva_drive(0.0))
    d = {"numbers": {k: getattr(S, k) for k in NUMBERS}, "parts": {}, "pose_hone": list(S.pose("hone"))}
    right = lambda s: s.bounding_box().center().X > 0  # noqa: E731

    def put(name, s):
        export_step(s, os.path.join(out, name + ".step"))
        d["parts"][name] = describe(import_step(os.path.join(out, name + ".step")))              # as read back: the face numbers are then Netgen's
    for rows, want in ((world, WORLD), (local, CRADLE)):
        for name, tag in want.items():
            c = [s for n, s, _ in rows if n == tag]
            s = c[0] if len(c) == 1 else next(q for q in c if right(q))                    # pairs: the one at +x
            k = s.solids()
            s = k[0] if len(k) == 1 else s
            put(name, without_small_holes(s) if name in ("base_plate", "Y_plate", "bed_plate") else s)
    get = {n: s for n, s, _ in world}
    export_step(Compound(children=[get["yoke arm right"], get["reducer flange plate"]]), os.path.join(out, "gearbox_arm.step"))
    loc = {n: s for n, s, _ in local}
    drum_mount = (loc["geneva hub"] + loc["drum rear plate"]).clean()                       # screwed together with three M3 x 50: one body here
    put("drum_mount", drum_mount)
    from build123d import Box, Location, Plane, Solid
    ring = lambda r, r0, y0, y1: Solid.make_cylinder(r, y1 - y0, Plane(origin=(0, y0, S.RC), z_dir=(0, 1, 0))) - Solid.make_cylinder(r0, y1 - y0, Plane(origin=(0, y0, S.RC), z_dir=(0, 1, 0)))  # noqa: E731
    h_, p_, cg = d["parts"]["geneva_hub"]["box"], d["parts"]["drum_rear_plate"]["box"], lump([r for r in local if r[0].startswith(DRUM) and not r[0].startswith(NOT_DRUM)])["at"][1]
    half = Location((250, 0, 0)) * Box(500, 2000, 2000)
    put("drum_seat_half", (ring(h_[3], 10.0, h_[1], h_[4]) + ring(30.0, 10.0, p_[1], p_[4]) + ring(h_[3], 10.2, p_[4], cg)) & half)   # the bore as it is, no screw holes, and a tube that carries the drum's weight at its real distance
    put("drum_axle_half", loc["drum axle"] & half)
    for i in (0, 5):                                                                        # smallest and largest chisel, each in the firing chamber
        put(f"moving_jaw_{i}", next(s for n, s, _ in S.cartridge(i) if n == "moving jaw"))
        f = d["parts"][f"moving_jaw_{i}"]
        f["face_x"] = f["box"][0]
    pick = lambda rows, a, b=(): [r for r in rows if r[0].startswith(a) and not r[0].startswith(b)]  # noqa: E731
    gm = [r for r in local if r[0].startswith("geneva stepper")]
    v = sum(r[1].volume for r in gm)
    from build123d import CenterOf
    d["geneva_motor_at"] = [round(sum(r[1].volume * getattr(r[1].center(CenterOf.MASS), k) for r in gm) / v, 2) for k in "XYZ"]
    d["lumps"] = {"drum_cradle_frame": lump(pick(local, DRUM, NOT_DRUM)), "tower_and_yoke": lump(pick(world, TOWER)), "bridge": lump(pick(world, BRIDGE))}
    sc = d["screws"] = {"Z lead screw": describe(get["Z lead screw"])["box"], "X lead screw": describe(get["X lead screw"])["box"]}
    sc["Z collar"], sc["X 608"] = (describe(get[k])["box"] for k in ("Z shaft collar 8 lower", "X 608 bearing"))
    b = os.path.join(src, "balance_r15.json")
    if os.path.exists(b):
        d["balance"] = next(c for c in json.load(open(b))["cases"] if re.search(r"six chisels, PETG", c["name"]))
    d["jaw_screws"] = {i: [[round(v, 3) for v in ((q.min.X), (q.min.Y + q.max.Y) / 2, (q.min.Z + q.max.Z) / 2)] for q in
                           (k.bounding_box() for k in next(s for n, s, _ in S.cartridge(i) if n == "jaw screws").solids())] for i in (0, 5)}
    json.dump(d, open(os.path.join(out, "dims.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
