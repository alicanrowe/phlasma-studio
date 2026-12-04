"""Judge-side mass budget for a printed + off-the-shelf hand, read from a bill of materials.
Reads the reference hand's STL files only to take a volume (a number); no geometry is kept or written.
usage: python3 mass_model.py <path to openhand-hardware clone>"""
import sys, json, struct, numpy as np, os
def stl_volume_cm3(path):
    b = open(path, "rb").read(); n = struct.unpack("<I", b[80:84])[0]
    if 84 + 50 * n != len(b): raise ValueError("not binary STL: " + path)
    a = np.frombuffer(b[84:], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n)["v"].astype(float)
    return abs(np.einsum("ij,ij->i", a[:, 0], np.cross(a[:, 1], a[:, 2])).sum() / 6.0) / 1000.0     # mm3 -> cm3
RHO_ABS, FILL, STEEL, URE = 1.04, 0.5, 7.85, 1.04
PARTS = {"a1_o": 1, "a2_o": 1, "a3_o": 1, "a4_coupling_o": 1, "b1_o": 3, "b2_o": 1, "b3_o": 2, "c1_o": 3, "c2_left_o": 1, "c2_right_o": 1, "finger_pf_torsion_o": 3}   # Fabrication guide v2.0 (XM430 build), pivot-flexure fingers
cyl = lambda d_mm, l_mm: np.pi * (d_mm / 20) ** 2 * (l_mm / 10) * STEEL
OTS = {   # (qty, each g) ; dimensions from the OTS parts list, steel unless noted; fasteners are catalog-class estimates
 "dynamixel_xm430_w350": (4, 82.0), "standoff_1/4x2in (hollow steel est.)": (4, 0.7 * cyl(6.35, 50.8)),
 "dowel_1/4x1-1/4": (6, cyl(6.35, 31.75)), "dowel_1/8x1-1/4": (3, cyl(3.175, 31.75)), "dowel_1/8x5/8": (6, cyl(3.175, 15.9)),
 "bolt_8-32x3/4": (8, 2.4), "bolt_M2_5mm_3mm": (8, 0.3), "heat_set_insert_4-40": (17, 0.2), "screw_4-40": (12, 0.5),
 "torsion_spring": (3, 1.0), "tendon_spectra": (1, 1.0),
 "urethane_flexures_and_pads (est.)": (1, 15.0), "palm_pad_vytaflex (est. 38 cm3)": (1, 38 * URE)}
def run(root):
    d = os.path.join(root, "model o", "XM430", "stl"); rows = []; vol = 0.0
    for p, q in PARTS.items():
        v = stl_volume_cm3(os.path.join(d, p + ".STL")); vol += v * q; rows.append((p, q, round(v, 2)))
    ots = sum(q * g for q, g in OTS.values())
    out = dict(printed_volume_cm3=round(vol, 1), printed_g_at={f: round(vol * RHO_ABS * f, 1) for f in (0.35, 0.5, 0.65, 1.0)}, ots_g=round(ots, 1),
               ots_breakdown={k: round(q * g, 1) for k, (q, g) in OTS.items()},
               total_g={f: round(vol * RHO_ABS * f + ots, 1) for f in (0.35, 0.5, 0.65, 1.0)}, parts=rows)
    return out
if __name__ == "__main__":
    o = run(sys.argv[1]); json.dump(o, open("mass_result.json", "w"), indent=1); print(json.dumps({k: v for k, v in o.items() if k != "parts"}, indent=1))
