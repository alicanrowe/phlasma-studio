"""The Stinger checks as verify specs, with every position, bore and seat read from dims.json (shapes.py). Simulation only, nothing built.
build(d) -> {"stages": {...}}. Loads, masses and speeds come from the files named in the notes; what no file states is marked ASSUMED."""
import math

AL = {"material": "6061_T6"}
AL5 = {"E_mpa": 70300, "nu": 0.33, "rho_kg_m3": 2680}
S304 = {"material": "304_annealed"}
S416 = {"annealed": {"E_mpa": 200000, "nu": 0.29, "yield_mpa": 276}, "hardened and tempered": {"E_mpa": 200000, "nu": 0.29, "yield_mpa": 586}}
N416 = ("416 stainless (drawings.py); the order does not say which condition. Yield 276 MPa annealed (Atlas Steels 416 data sheet, April 2021, typical), 586 MPa hardened and tempered at 1200 F "
        "(North American Stainless 416 data sheet). ASSUMED E 200000, nu 0.29.")
G = 9.80665
PITCH_BEARING_N = 93                       # N a bearing, examples/mech/stinger_r14/stinger_r14.verify.json
SPEED = {"Z": [{"hz": 7.5, "why": "Z screw turns/s at 450 rpm (reports/stinger_r14_drives.json zcar motor_rpm_max)"}, {"hz": 375, "why": "Z motor electrical cycles/s (full steps / 4)"},
               {"hz": 1500, "why": "Z motor full steps/s at 450 rpm, 200 a turn"}],
         "P": [{"hz": 1.667, "why": "pitch motor turns/s = worm mesh, 100 rpm (stinger_r14_drives.json pitch)"}, {"hz": 83.4, "why": "pitch motor electrical cycles/s"},
               {"hz": 333.5, "why": "pitch motor full steps/s at 100 rpm"}],
         "Y": [{"hz": [1.5, 1.875], "why": "Y motor turns/s: 90 rpm in stinger_r14_drives.json, 112.5 rpm with the 16T pulley (stinger.py BELT_R, 60 mm/s)"}, {"hz": [300, 375], "why": "Y motor full steps/s, same two pulleys"},
               {"hz": [75, 94], "why": "Y motor electrical cycles/s"}],
         "X": [{"hz": [25, 30], "why": "X screw turns/s at 1500 to 1800 rpm (stinger_r14_drives.json xstage)"}, {"hz": [1250, 1500], "why": "X motor electrical cycles/s"}],
         "G": [{"hz": 0.86, "why": "Geneva motor turns/s: crank 10 rpm x 5.18 (PG5 gearbox)"}, {"hz": 172.7, "why": "Geneva motor full steps/s"}, {"hz": 43.2, "why": "Geneva motor electrical cycles/s"}]}


def box(x0, y0, z0, x1, y1, z1):
    return {"box": [[round(min(a, b), 3) for a, b in ((x0, x1), (y0, y1), (z0, z1))], [round(max(a, b), 3) for a, b in ((x0, x1), (y0, y1), (z0, z1))]]}


def round_(c, grow=0.25):
    """box round a cylinder face"""
    b = c["box"]
    return box(*(v - grow for v in b[:3]), *(v + grow for v in b[3:]))


def cyls(part, axis, r=None, near=None, tol=0.02):
    k = "xyz".index(axis)
    out = [c for c in part["cylinders"] if c["axis"][k] > 0.999 and (r is None or abs(c["r"] - r) < tol)]
    if near is not None:
        out.sort(key=lambda c: math.dist([v for i, v in enumerate(c["at"]) if i != k], near))
    if not out:
        raise SystemExit(f"no bore of radius {r} along {axis}: the part changed, look at checks.py")
    return out


def plane(axis, at, tol=0.05):
    return {"plane": axis, "at": round(at, 4), "tol": tol}


def build(d):
    n, P, W = d["numbers"], d["parts"], d["lumps"]
    bal = d.get("balance") or {"mass_kg": 16.03, "cg_y": -161.9, "cg_z": 339.21, "rg_mm": 104.1}
    M, drum = bal["mass_kg"], W["drum_cradle_frame"]
    ty, tz = n["T_Y"], d["pose_hone"][1]
    modal, buck, con, plastic, bolted = [], [], [], [], []

    # ---------------------------------------------------------------- modes
    p = P["tower_top_plate"]
    b = p["box"]
    screws = [c for c in cyls(p, "z", 2.25)]
    zx, zy = cyls(p, "z", 11.005)[0]["at"][:2]                                                   # the 608's seat is on the screw's axis

    def top(tag, m, z, why):
        modal.append({"name": f"tower top plate, Z motor {tag}", "geometry": "geometry/tower_top_plate.step", "maxh_mm": 10, "refine": 5, "grading": 0.95, **AL, "fixes": [{"select": round_(c)} for c in screws],
                      "masses": [{"select": box(zx - 21.2, zy - 21.2, b[5] - 0.1, zx + 21.2, zy + 21.2, b[5] + 0.1), "mass_kg": m, "at": [zx, zy, z], "inertia_kg_mm2": [round(340 * m), round(340 * m), round(295 * m)]}],
                      "modes": 4, "min_hz": 30, "avoid": SPEED["Z"], "note": f"ASSUMED: motor mass {m} kg (in no package file); {why}; the {len(screws)} M4 screw holes held rigidly."})
    for tag, m in (("0.30 kg (low)", 0.30), ("0.40 kg (high)", 0.40)):
        top(tag, m, b[5] + 24, "motor straight on the plate, without its 50 mm spacers (same model as for the 27 Dec files)")
    top("0.40 kg, at its CAD height", 0.40, b[5] + 50 + 24, "motor at its height on the 50 mm spacers, the spacers themselves rigid")

    def bolts_m4(name):
        return [{"select": round_(c)} for c in cyls(P[name], "x", 2.25)]

    def arm(name, tag, parts, mass, fixes, why):
        q = P["yoke_arm_right" if mass else "yoke_arm_left"]
        bore = cyls(q, "x", near=(ty, tz), r=16.05)[0]
        ms = [{"select": plane("x", P["reducer_flange_plate"]["box"][3]), "mass_kg": mass, "at": [185.7, ty - 9, tz + 26.4], "inertia_kg_mm2": [round(2500 * mass), round(2000 * mass), round(1500 * mass)]}] if mass else []
        ms.append({"select": round_(bore), "mass_kg": round(M / 2, 3), "at": [(q["box"][0] + q["box"][3]) / 2, ty, tz]})
        modal.append({"name": tag, "geometry": f"geometry/{name}.step", "maxh_mm": 12, "refine": 7, "grading": 0.7, **({"bonded": True} if mass else {}), **AL, "fixes": fixes, "masses": ms, "modes": 4 if mass else 3,
                      "min_hz": 30, "avoid": SPEED["P"] + SPEED["Z"][:2],
                      "note": (f"ASSUMED: gearbox and NEMA 23 together {mass} kg and their centre; arm and flange plate act as one piece. " if mass else "")
                      + f"Half the {M} kg pitching assembly (BALANCE_r15.md) as a point on the bearing bore; {why}."})
    rear = [{"select": plane("y", P["yoke_arm_right"]["box"][1])}]
    soft, stiff = "held only in the four M4 screw holes (soft end)", "whole rear edge clamped (stiff end)"
    arm("gearbox_arm", "gearbox arm, held at its four screws, 1.8 kg drive", 2, 1.8, bolts_m4("yoke_arm_right"), soft)
    arm("gearbox_arm", "gearbox arm, held at its four screws, 2.8 kg drive", 2, 2.8, bolts_m4("yoke_arm_right"), soft)
    arm("gearbox_arm", "gearbox arm, whole edge clamped, 1.8 kg drive", 2, 1.8, rear, stiff)
    arm("yoke_arm_left", "encoder arm with half the cradle", 1, None, bolts_m4("yoke_arm_left"), soft)
    arm("yoke_arm_left", "encoder arm with half the cradle, whole edge clamped", 1, None, rear, stiff)

    p = P["cradle_front_plate"]
    b, bore = p["box"], cyls(p, "y", 21.05)[0]
    gz = n["RC"] + n["G_A"]
    for tag, fixes, why in (("side edges clamped", [{"select": plane("x", b[k])} for k in (0, 3)], "both side edges clamped to the cheeks (stiff end)"),
                            ("side edges hinged", [{"select": box(b[k] - 0.05, b[1] - 0.05, b[2], b[k] + 0.05, b[1] + 0.05, b[5]), "on": "points"} for k in (0, 3)], "side edges held along one line only, free to hinge (soft end)")):
        modal.append({"name": f"cradle front plate, drum and Geneva motor, {tag}", "geometry": "geometry/cradle_front_plate.step", "maxh_mm": 12, "refine": 7, "grading": 0.7, **AL, "fixes": fixes,
                      "masses": [{"select": round_(bore, 0.1), "mass_kg": drum["kg"], "at": [0, (b[1] + b[4]) / 2, n["RC"]]},
                                 {"select": box(-21, b[1] - 0.05, gz - 21, 21, b[1] + 0.05, gz + 21), "mass_kg": 0.46, "at": [0, d["geneva_motor_at"][1], gz]}],
                      "modes": 3, "min_hz": 30, "avoid": SPEED["G"] + SPEED["P"],
                      "note": f"Drum {drum['kg']} kg (volumes of stinger.py, densities of balance_r15.py) as a point in the front bearing bore, Geneva motor 0.46 kg at its CAD centre. ASSUMED: {why}; the rear plate's help is not counted."})

    b = P["base_plate"]["box"]
    up, cp = P["tower_upright"]["box"], P["tower_cross_plate"]["box"]
    foot = box(-up[3] - 0.5, up[1] - 0.5, b[5] - 0.05, up[3] + 0.5, up[4] + 0.5, b[5] + 0.05)
    blk = n["Y_BLK"] + 33
    y0 = d["pose_hone"][4]
    for tag, mm in (("low", round(W["tower_and_yoke"]["kg"] + 1.8 + 0.3, 1)), ("high", round(W["tower_and_yoke"]["kg"] + 2.8 + 0.4 + 1.5, 1))):
        modal.append({"name": f"base plate with the whole machine on it, tower {mm} kg ({tag})", "geometry": "geometry/base_plate.step", "maxh_mm": 25, "refine": 14, "grading": 0.7, **AL5,
                      "fixes": [{"select": box(sx * 240 - 16, y - 16, b[2] - 0.05, sx * 240 + 16, y + 16, b[2] + 0.05), "on": "points"} for sx in (-1, 1) for y in (n["BASE_Y0"] + 20, n["BASE_Y1"] - 20)],
                      "masses": [{"select": foot, "mass_kg": mm, "at": [0] + W["tower_and_yoke"]["at"][1:]}, {"select": foot, "mass_kg": M, "at": [0, bal["cg_y"], bal["cg_z"]], "inertia_kg_mm2": [round(M * bal["rg_mm"] ** 2)] * 3}]
                      + [{"select": box(sx * 105, y0 - blk, b[5] - 0.05, sx * 195, y0 + blk, b[5] + 0.05), "mass_kg": 5.7, "at": [sx * 75, y0, b[5] + 54]} for sx in (-1, 1)]
                      + [{"select": box(-21.2, 236 - 21.2, b[2] - 0.05, 21.2, 236 + 21.2, b[2] + 0.05), "mass_kg": 0.4, "at": [0, 236, b[2] - 24]}],
                      "modes": 6, "min_hz": 30, "avoid": SPEED["Y"] + SPEED["X"][:1] + SPEED["Z"][:1],
                      "note": f"Pitching assembly {M} kg, radius of gyration {bal['rg_mm']} mm (BALANCE_r15.md), stages 11.4 kg (STAGE_LOADS.md, r14). Tower and yoke {W['tower_and_yoke']['kg']} kg from stinger.py volumes, plus ASSUMED "
                      "1.8 to 2.8 kg pitch drive, 0.3 to 0.4 kg Z motor and up to 1.5 kg of cables and covers, tied to the whole tower footprint. ASSUMED: Y motor 0.4 kg; feet are rigid 32 mm pads (real ones are prints on rubber, softer); "
                      "controller box and supply left out; 5052-H32 E 70300, density 2680 (ASM values, not in the package)."})

    b = P["Y_plate"]["box"]
    modal.append({"name": "Y plate with the X motor and X carriage", "geometry": "geometry/Y_plate.step", "maxh_mm": 15, "refine": 8, "grading": 0.7, **AL5,
                  "fixes": [{"select": box(x - 20, y0 + y - 20, b[2] - 0.05, x + 20, y0 + y + 20, b[2] + 0.05)} for x in (-150, 150) for y in (-n["Y_BLK"], n["Y_BLK"])],
                  "masses": [{"select": box(170, y0 - 40, b[5] - 0.05, b[3] + 0.1, y0 + 40, b[5] + 0.05), "mass_kg": 0.4, "at": [221, y0, b[5] + 25]}]
                  + [{"select": box(x - 32, y0 + y - 26, b[5] - 0.05, x + 32, y0 + y + 26, b[5] + 0.05), "mass_kg": 2.4, "at": [x, y0 + y, b[5] + 19]} for x in (-60, 60) for y in (-50, 50)],
                  "modes": 4, "min_hz": 30, "avoid": SPEED["X"] + SPEED["Y"],
                  "note": "X motor full steps (5000 to 6000 a second) left out: thirty-odd modes lie below them. X carriage and stones 9.6 kg (STAGE_LOADS.md, r14) split over its four blocks. ASSUMED: motor 0.4 kg, its bracket rigid; "
                  "Y blocks hold rigid 32 x 28 mm pads; 5052-H32 constants as for the base plate; the X rails, which would stiffen the plate, left out."})

    b = P["bed_plate"]["box"]
    stones = [{"select": box(x - n["ST_W"] / 2, y0 - n["ST_L"] / 2, b[5] - 0.05, x + n["ST_W"] / 2, y0 + n["ST_L"] / 2, b[5] + 0.05), "mass_kg": 0.7, "at": [x, y0, b[5] + 18]} for x in (-n["STONE_PITCH"], 0, n["STONE_PITCH"])]
    br = W["bridge"]
    legs = [{"select": box(s * 130, y0 + n["Y_B"] - 46, b[5] - 0.05, s * 150.1, y0 + n["Y_B"] + 46, b[5] + 0.05), "mass_kg": round(br["kg"] / 2, 3), "at": [s * 143.2, br["at"][1], br["at"][2]]} for s in (-1, 1)]
    for tag, ms, why in (("stones only", stones, "the bridge that stands on its front left out (as for the 27 Dec files)"),
                         ("stones and bridge", stones + legs, f"the bridge on its front ({br['kg']} kg, volumes and densities as above) as half its mass on each leg's foot, without the stiffness of legs and beam")):
        modal.append({"name": f"bed plate on soft springs, {tag}", "geometry": "geometry/bed_plate.step", "maxh_mm": 16, "refine": 9, "grading": 0.7, **AL5, "free": True, "masses": ms, "modes": 3, "min_hz": 30,
                      "avoid": SPEED["Y"][:2] + SPEED["X"][:1], "note": f"The plate floats on four soft springs, so it is solved free; {why}. Stones 0.7 kg each (STAGE_LOADS.md, estimated), spread over their own area."})

    # ---------------------------------------------------------------- buckling
    sc = d["screws"]
    Lz = sc["Z collar"][5] - sc["Z lead screw"][2]
    Lx = sc["X lead screw"][3] - (sc["X 608"][0] + sc["X 608"][3]) / 2
    d["cores"] = {"z_screw_core": round(Lz, 2), "x_screw_core": round(Lx, 2)}                      # run.py makes the rods

    def col(name, geo, L, F, fixes, note, mat=S304, h=6, r=3):
        buck.append({"name": name, "geometry": f"geometry/{geo}.step", "maxh_mm": h, "refine": r, **mat, "fixes": fixes, "loads": [{"select": plane("z", L), "force": [0, 0, -F]}], "min_load_factor": 3, "note": note})
    bot, core = {"select": plane("z", 0)}, "ASSUMED: 304 stainless; core 5.5 mm as in the package's fatigue stage."
    col("Z lead screw, free bottom end", "z_screw_core", round(Lz, 2), 174.4, [bot], "Peak Z force 174.4 N (stinger_r14_drives.json zcar). WORST CASE: a push on the far end, no side help from the nut, although the weight hangs on the screw. " + core)
    col("Z lead screw, nut guided sideways", "z_screw_core", round(Lz, 2), 174.4, [bot, {"select": plane("z", Lz), "dofs": "xy"}], "As above with the nut held sideways by the carriage on its rails (what the CAD shows). " + core)
    col("X lead screw over its whole length", "x_screw_core", round(Lx, 2), 76.7, [bot, {"select": plane("z", Lx), "dofs": "xy"}],
        "Force = 2 pi x 0.0244 N m / 2 mm = 76.7 N from the torque in stinger_r14_drives.json (screw friction not taken off). ASSUMED: both ends held sideways, thrust end square. " + core)
    for name, part, F, h, r, why in (("tower upright", "tower_upright", 90, 14, 8, "Half of the 174.4 N Z peak plus the motor on one upright. WORST CASE: top end free, no help from the cross plate."),
                                     ("bridge leg", "bridge_leg", 50, 12, 7, "ASSUMED 50 N a leg. WORST CASE: top end free.")):
        b = P[part]["box"]
        buck.append({"name": name, "geometry": f"geometry/{part}.step", "maxh_mm": h, "refine": r, **AL, "fixes": [{"select": plane("z", b[2])}], "loads": [{"select": plane("z", b[5]), "force": [0, 0, -F]}], "min_load_factor": 3, "note": why})
    ax, hb = P["drum_axle"]["box"], P["drum_mount"]["box"]
    f0, r1 = n["U_P0"] - 38.1, n["U_Q1"] - 38.1                                                     # cradle frame y of the two 6004 bearings (12 wide): C(u) = u - PROJ
    seats = [(f0, f0 + 12.0), (r1 - 12.0, r1)]
    F = round(M * G, 1)
    buck.append({"name": "drum axle, whole pitching weight end-on", "geometry": "geometry/drum_axle.step", "maxh_mm": 4, "refine": 2.5, **S304, "fixes": [{"select": plane("y", ax[1])}], "loads": [{"select": plane("y", ax[4]), "force": [0, -F, 0]}],
                 "min_load_factor": 3, "note": f"{F} N = {M} kg. WORST CASE: all of it along the axle, far end free. ASSUMED 304 (order says precision shaft)."})
    W_ = round(drum["kg"] * G, 1)

    # trunnion drive shaft
    s = P["trunnion_drive_shaft"]["box"]
    sh = P["trunnion_drive_shaft"]
    seat = [c for c in cyls(sh, "x") if c["box"][0] > n["ARM_X0"] - 0.5 and c["box"][0] < n["ARM_X1"]][0]
    jour = [c for c in cyls(sh, "x") if c["box"][0] > seat["box"][0] + 5][0]
    key = cyls(sh, "z", 2.5)
    ky, kz, kx0, kx1 = key[0]["at"][1], key[0]["at"][2], min(c["box"][0] for c in key), max(c["box"][3] for c in key)
    wall_top = math.sqrt(jour["r"] ** 2 - 2.5 ** 2)
    lever = ((kz - jour["at"][2]) + wall_top) / 2                                                    # middle of the key wall above the shaft's axis
    fl = [c for c in cyls(sh, "x", 20.0)][0]["box"][0]

    def shaft_loads(T):
        F = round(T * 1000 / lever, 1)
        x, z = (kx0 + kx1) / 2, jour["at"][2]
        return F, [{"select": box(kx0 + 2, ky + 2.49, kz - 0.1, kx1 - 2, ky + 2.51, z + jour["r"]), "force": [0, F, 0]},
                   {"select": box(x - 24, ky - jour["r"] - 0.1, z - 4.2, x + 24, ky + jour["r"] + 0.1, z + 4.2), "force": [0, -F, 0]},
                   {"select": round_(seat, 0.05), "force": [0, 0, -PITCH_BEARING_N]}]
    for tag, T in (("8.0 N m holding peak", 8.0), ("17 N m gearbox rating", 17.0)):
        for cond, mat in S416.items():
            F, ld = shaft_loads(T)
            buck.append({"name": f"trunnion drive shaft, {tag}, {cond}", "geometry": "geometry/trunnion_drive_shaft.step", "maxh_mm": 2.2, "refine": 1.3, **mat, "fixes": [{"select": plane("x", fl)}], "loads": ld,
                         "min_load_factor": 3, "min_peak_yield_factor": 1.0,
                         "note": f"{tag} (HOLDING_TORQUE.md / NMRVS30 rating) as a push of {F:g} N on the key wall {lever:.2f} mm above the axis, the opposite push in the reducer's bore through the axis; radial {PITCH_BEARING_N} N on the "
                         f"{2 * seat['r']:g} mm seat. ASSUMED: torque spread evenly along the key, flange held all over. {N416}"})
        F, ld = shaft_loads(T)
        plastic.append({"name": f"PROVISIONAL trunnion drive shaft past yield, {tag}, annealed", "geometry": "geometry/trunnion_drive_shaft.step", "maxh_mm": 3.6, "refine": 2.4, **S416["annealed"], 
                        "fixes": [{"select": plane("x", fl)}], "loads": ld, "min_collapse_factor": 1.5, "max_plastic_strain": 0.01,
                        "note": "PROVISIONAL: solid_plastic has open findings (no error band on stress, plastic strain not mesh checked). Loads as in the buckling stage; perfectly plastic; 1.5x to collapse and 1 % plastic strain are MY CHOICE. " + N416})

    # ---------------------------------------------------------------- contact
    for i, F in ((5, 1000), (0, 1000)):
        j = P[f"moving_jaw_{i}"]
        x, inch = j["box"][0], {5: "1 in", 0: "1/4 in"}[i]
        at = [(c["box"][0], c["at"][1], c["at"][2]) for c in cyls(j, "x", 2.1)]
        jw = lambda t=None: {"geometry": f"geometry/moving_jaw_{i}.step", "maxh_mm": 2 if i == 5 else 1.6, **S304, "loads": [{"select": {"near": [round(v, 3) for v in q], "radius": 2.2}, "force": [-F, 0, 0]} for q in at]}  # noqa: B023,E731
        pl = {"plane": {"point": [round(x, 3), -58, -2], "normal": [1, 0, 0]}}
        con.append({"name": f"moving jaw for the {inch} chisel on a flat edge, {F} N a screw", "bodies": {"jaw": jw()},
                    "contacts": [{"name": "jaw face on blade edge", "a": "jaw", "select_a": plane("x", x), "rigid": pl, "must_stay_closed": 0.8}], "min_factor_of_safety": 1.5,
                    "note": f"ASSUMED: {F} N a screw (no clamp force or torque in the package), blade edge flat and rigid, no friction. 0.8 of the face closed is MY CHOICE."})
        if i != 5:
            continue
        for tag, t in (("thinnest", 3.45), ("middle", 4.8), ("thickest", 6.15)):
            con.append({"name": f"moving jaw on a 1 in blade, {tag} ({t} mm)", "bodies": {"jaw": jw(), "blade": {"geometry": {"box": [[round(x - 8, 3), -77.5, -t], [round(x, 3), -38.7, 0]]}, "maxh_mm": 2, "E_mpa": 205000, "nu": 0.29, "yield_mpa": 1500,
                        "fixes": [{"select": plane("x", x - 8)}]}},
                        "contacts": [{"name": "blade edge on jaw face", "a": "blade", "select_a": plane("x", x), "b": "jaw", "select_b": plane("x", x), "must_stay_closed": 0.5}], "min_factor_of_safety": 1.5,
                        "note": f"Blade {t} mm thick, the mean of the edge and shoulder bands for 1 in in chisel_params.json (3.2 to 4.9 and 3.7 to 7.4; not measured). The screws act {-at[0][2]:.1f} mm below the blade's back. ASSUMED: {F} N a screw, "
                        "one even thickness, tool steel E 205000, yield 1500, no friction. Half of the blade edge closed is MY CHOICE."})
    X = [1, 0, 0]
    q = P["yoke_arm_right"]
    bore = cyls(q, "x", near=(ty, tz), r=16.05)[0]
    bb, R = bore["box"], bore["r"]
    con.append({"name": "6002 bearing in the right yoke arm's bore", "bodies": {"arm": {"geometry": "geometry/yoke_arm_right.step", "maxh_mm": 20, "grading": 0.8, **AL,
                "refine_at": [{"line": [[bb[0], ty, tz - R], [bb[3], ty, tz - R]], "maxh_mm": 0.5}], "fixes": [{"select": rear[0]["select"], "dofs": "xy"}], "loads": [{"select": rear[0]["select"], "force": [0, 0, PITCH_BEARING_N]}]}},
                "contacts": [{"name": "outer ring in bore", "a": "arm", "select_a": box(bb[0] - 0.1, ty - 9, tz - R - 0.1, bb[3] + 0.1, ty + 9, tz - R + 3.5), "surface_a": {"cylinder": {"point": [140, ty, tz], "axis": X, "radius": R}},
                              "rigid": {"cylinder": {"point": [140, ty, tz], "axis": X, "radius": 16.0}}}], "min_factor_of_safety": 3,
                "note": f"Pitch bearing load {PITCH_BEARING_N} N (package) between the 32.0 mm ring and the {2 * R:g} mm bore, starting centred with the {R - 16:.2f} mm gap open. ASSUMED: ring rigid, square and as wide as the plate (the real one is 9 mm), "
                "no friction, the bonding compound carries nothing."})
    sb = seat["box"]
    sx, sy, sz = sb[0], seat["at"][1], seat["at"][2]
    con.append({"name": f"trunnion drive shaft's {2 * seat['r']:g} mm seat in the 6002 bearing", "bodies": {"shaft": {"geometry": "geometry/trunnion_drive_shaft.step", "maxh_mm": 5, "grading": 0.5, **S416["annealed"],
                "refine_at": [{"line": [[sx, sy, sz - seat["r"]], [sb[3], sy, sz - seat["r"]]], "maxh_mm": 0.5}], "fixes": [{"select": plane("x", fl), "dofs": "xy"}], "loads": [{"select": plane("x", fl), "force": [0, 0, -PITCH_BEARING_N]}]}},
                "contacts": [{"name": "seat in inner ring", "a": "shaft", "select_a": {"cad_face": seat["cad_face"]}, "surface_a": {"cylinder": {"point": [140, sy, sz], "axis": X, "radius": seat["r"]}},
                              "rigid": {"cylinder": {"point": [140, sy, sz - 0.01], "axis": X, "radius": seat["r"] + 0.01}, "inside": True}}], "min_factor_of_safety": 3,
                "note": f"{PITCH_BEARING_N} N on the whole seat (the ring covers 9 mm of it); 0.02 mm diametral clearance ASSUMED. Annealed 416. {N416}"})
    zc_, cy = n["RC"], drum["at"][1]
    ds, da, gap = P["drum_seat_half"], P["drum_axle_half"], 0.017
    hb = cyls(ds, "y", 10.0)[0]["box"]
    mid = (hb[1] + hb[4]) / 2
    ax = max(cyls(da, "y", 10.0), key=lambda c: c["box"][4] - c["box"][1])
    cyl = {"cylinder": {"point": [0, 0, zc_], "axis": [0, 1, 0], "radius": 10.0}}
    cut = {"select": plane("x", 0), "dofs": "x"}
    con.append({"name": "drum on its axle: hub and rear plate bores", "bodies": {
        "drum": {"geometry": "geometry/drum_seat_half.step", "maxh_mm": 12, "grading": 0.5, **AL, "fixes": [cut], "loads": [{"select": plane("y", ds["box"][4]), "force": [0, 0, round(-W_ / 2, 3)]}],
                 "refine_at": [{"line": [[0.1, y, zc_ + e * 10], [0.1, y + 5, zc_ + e * 10]], "maxh_mm": 0.7} for y, e in ((hb[1], -1), (hb[4] - 5, 1))]},
        "axle": {"geometry": "geometry/drum_axle_half.step", "maxh_mm": 4, **S304, "fixes": [cut] + [{"select": box(-0.1, a - 0.1, zc_ - 10.1, 10.1, e + 0.1, zc_ + 10.1)} for a, e in seats]}},
        "contacts": [{"name": "20 H7 bore on 20 mm axle", "a": "drum", "select_a": {"cad_face": cyls(ds, "y", 10.0)[0]["cad_face"]}, "b": "axle", "select_b": {"cad_face": ax["cad_face"]}, "surface_a": cyl, "surface_b": cyl, "clearance_mm": gap}],
        "min_factor_of_safety": 1.5,
        "note": f"Half model. Drum {drum['kg']} kg = {W_} N at its centre, {cy - mid:.1f} mm from the middle of the bore, level drum (worst). {gap} mm radial clearance: bore 20 H7 at its largest, axle h6 at its smallest (ISO 286). "
        "Hub and rear plate as one piece with the real bore, without screw holes and arms; a tube on the plate carries the weight to its real place. Axle held in both 6004 bearings. ASSUMED: axle 304, set screws carry nothing, no friction. "
        "The core does not touch the axle: its bore is 20.4. The first try, with the whole drum mount, ran out of 15 GB."})

    # ---------------------------------------------------------------- bolted joint
    fp, a_ = P["reducer_flange_plate"], P["yoke_arm_right"]
    cb = cyls(a_, "x", 4.75)
    m6 = cyls(fp, "x", 3.3)
    xj, x1 = fp["box"][0], fp["box"][3]
    for tag, T in (("8.0 N m holding peak", 8.0), ("17 N m gearbox rating", 17.0)):
        mg, arm_ = 2.8 * G, 185.7 - x1
        L = []
        for c in m6:
            dy, dz = c["at"][1] - ty, c["at"][2] - tz
            r = math.hypot(dy, dz)
            t = T * 1000 / (4 * r)
            fx = mg * arm_ / (2 * r) * dz / r                                                       # the drive's weight hangs out: top screws pulled, bottom ones pushed
            L.append({"select": round_(c, 0.05), "force": [round(fx, 2), round(-t * dz / r, 2), round(t * dy / r - mg / 4, 2)]})
        bolted.append({"name": f"PROVISIONAL reducer plate on the right yoke arm, 4 M5, {tag}", "bodies": {
            "arm": {"geometry": "geometry/yoke_arm_right.step", "maxh_mm": 16, "grading": 0.6, **AL, "fixes": rear}, "plate": {"geometry": "geometry/reducer_flange_plate.step", "maxh_mm": 6, **AL, "loads": L,
                      "refine_at": [{"line": [[xj, c["at"][1], c["at"][2]], [xj + 7, c["at"][1], c["at"][2]]], "maxh_mm": 0.7} for c in cb]}},
            "contacts": [{"name": "plate on arm", "a": "plate", "select_a": plane("x", xj), "b": "arm", "select_b": plane("x", xj), "friction": 0.15}],
            "bolts": [{"name": f"M5 at y {c['at'][1]:.0f}, z {c['at'][2]:.0f}", "size": "M5", "class": "8.8", "head_type": "socket", "head": {"body": "arm", "at": [c["box"][3], c["at"][1], c["at"][2]]},
                       "thread": {"body": "plate", "at": [xj, c["at"][1], c["at"][2]], "length_mm": round(16 - (xj - c["box"][3]), 2)}, "torque_nm": 4.0} for c in cb],
            "note": "PROVISIONAL: solid_bolted_fe has open findings. Torque and the weight of a 2.8 kg drive (ASSUMED, high end) enter at the four M6 threads. ASSUMED: class 8.8, 4 N m (inside the 2 to 6 N m driver of BUILD.md), K 0.2, friction 0.15, "
            "screws M5 x 16 as in stinger.py."})
    return {"name": "stinger_solid", "_doc": "Written by run.py from checks.py and the shapes it was given. Simulation only, nothing built; not a verdict on the machine. Every note says which values are ASSUMED; README.md lists the sources.",
            "stages": {"modal": modal, "buckling": buck, "contact": con, "plastic": plastic, "bolted_fe": bolted}}
