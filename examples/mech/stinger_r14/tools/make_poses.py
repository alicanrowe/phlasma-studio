#!/usr/bin/env python3
"""Writes firmware/poses.json, the one file the runner, the simulator and the clash sweep take positions from. Every number is measured from the CAD
solids (the CAD itself is private and is given by path), or solved from them:

  python3 tools/make_poses.py --cad <folder with stinger.py> [--bridge-points bridge_points.json]

Stage X/Y of the camera, oil and back steps come from where the lens, felt and diamond plate really are, so moving one of them in the CAD and rerunning this
moves the firmware with it. --bridge-points takes the bridge's own points file (lens, felt and plate, stage at X 0 Y 0) instead of the solids here.
Simulation only, nothing built."""
import argparse, hashlib, json, math, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SENSOR_MM = (6.287, 4.712)        # Sony IMX477 active area, Raspberry Pi HQ Camera product brief (datasheets.raspberrypi.com/hq-camera)
LENS_F = 16.0                     # mm, the C-mount lens in the BOM


def measure(S):
    """named points from the solids, stage at X 0, Y 0."""
    items = {}
    for n, s, m in S.stone_table(0, 0, 0, 0, 0):
        items.setdefault(n, []).append(s)
    def box(n):
        b = [s.bounding_box() for s in items[n]]
        return [round(f(getattr(getattr(q, a), c) for q in b), 3) for a, f in (("min", min), ("max", max)) for c in "XYZ"]
    stones = [box(f"Ohishi {g} stone") for g in ("1,000", "3,000", "10,000")]
    glass = next(v for k, v in items.items() if k.endswith("camera|lens glass"))[0]
    face = max(glass.faces(), key=lambda f: (round(f.area, 1), -f.center().Y))          # the larger flat; the front one of a tie
    n = face.normal_at(); c = face.center(); sg = -1.0 if n.Y > 0 else 1.0
    return {"stones": stones, "back_plate": box("DMT Dia-Sharp 6 EE|diamond face"), "felt": box("camellia felt"),
            "lens_front": [round(v, 3) for v in (c.X, c.Y, c.Z)], "lens_axis": [round(sg * v, 5) for v in (n.X, n.Y, n.Z)]}


def build(S, pts, src):
    P = {m: [round(v, 3) for v in S.pose(m)] for m in S.POSE}
    tip = lambda p, tz: S.world_of(p, tz, S.PROJ, 0.0)
    # inspect: keep the CAD height (the clear one), put the edge on the lens axis
    p, tz = P["inspect"][:2]
    y, z = tip(p, tz)
    (lx, ly, lz), (ax, ay, az) = pts["lens_front"], pts["lens_axis"]
    d = (z - lz) / az
    P["inspect"][4] = round(y - (ly + d * ay), 3)
    P["inspect"].append(round(0.0 - lx - d * ax, 3))
    fw = pts.pop("frame_width", None) or round(SENSOR_MM[0] * (d - LENS_F) / LENS_F, 2)       # thin-lens estimate; replaced by frame_width_mm in calibration.json once measured
    fh = round(fw * SENSOR_MM[1] / SENSOR_MM[0], 2)
    # oil: the felt centred over the firing chisel, its last 27 mm of back under it, pressed until the back is level with the diamond face beside it
    f = pts["felt"]
    oil_touch = S.tz_for(0.0, S.PROJ, 0.0, f[2])
    P["oil"] = [0.0, round(oil_touch + pts["back_plate"][2] - f[2], 3), 0.0, 0.0, P["back"][4], round(-(f[0] + f[3]) / 2, 3)]
    b = pts["back_plate"]
    P["back"].append(round(-(b[0] + b[3]) / 2, 3))
    top = min(s[5] for s in pts["stones"])
    fl = S.pose("flatten", comp=0.0)
    return {
        "_about": "written by tools/make_poses.py from the CAD; do not edit by hand. mode: [pitch deg, trunnion z, bed drop, holder rise, table y, (table x)]. Simulation only, nothing built.",
        "_source": src, **P,
        "swing": {"z": S.Z_SWING, "y": S.SY_SWING},
        "home": {"z": 436.0, "y": 122.0, "x": -111.0},
        "contact_z": {"hone": round(S.pose("hone", comp=0.0)[1], 3), "micro": round(S.pose("micro", comp=0.0)[1], 3), "back": round(S.pose("back", comp=0.0)[1], 3),
                      "flatten": round(fl[1], 3), "oil": round(oil_touch, 3)},
        "stone_x": [round(-(s[0] + s[3]) / 2, 3) for s in pts["stones"]],
        "camera": {"distance_mm": round(d, 2), "frame_mm": [fw, fh], "image_shift_per_mm": round(math.sin(math.radians(p) + math.asin(-az)), 4)},
        "geometry": {"trunnion_y": round(S.T_Y, 4), "u_t": S.U_T, "v_t": S.V_T, "proj": S.PROJ, "u_flat_plate": S.U_DF, "stone_top": round(top, 3), "stone_half": [S.ST_W / 2, S.ST_L / 2]},
        "points": pts,
    }


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--cad", required=True); ap.add_argument("--bridge-points"); ap.add_argument("--out", default=str(HERE.parent / "firmware" / "poses.json"))
    a = ap.parse_args()
    cad = Path(a.cad).resolve(); sys.path[:0] = [str(cad), str(cad / "kit")]
    import os; out = Path(a.out).resolve(); bp = a.bridge_points and json.load(open(a.bridge_points)); os.chdir(cad)
    import stinger as S
    pts = measure(S)
    if bp:
        r = lambda d, z0, z1: [d["bed_local_x"][0], d["bed_local_y"][0], z0, d["bed_local_x"][1], d["bed_local_y"][1], z1]
        pts.update(lens_front=bp["inspect"]["camera_axis_bed_local_point"], lens_axis=bp["inspect"]["camera_axis_dir"], frame_width=bp["inspect"]["field_width_mm_nominal"],
                   back_plate=r(bp["back_plate_DMT"], bp["back_plate_DMT"]["face_z_world_at_rest"], pts["back_plate"][5]), felt=r(bp["felt"], bp["felt"]["face_z_world"], pts["felt"][5]))
    src = {"stinger.py sha256": hashlib.sha256((cad / "stinger.py").read_bytes()).hexdigest()[:16], "bridge_points": bool(bp)}
    doc = json.loads(json.dumps(build(S, pts, src)).replace("-0.0,", "0.0,").replace("-0.0]", "0.0]"))
    out.write_text("{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v)}" for k, v in doc.items()) + "\n}\n")
    print(out, {k: doc[k] for k in ("inspect", "oil", "back", "camera", "contact_z")})


if __name__ == "__main__":
    main()
