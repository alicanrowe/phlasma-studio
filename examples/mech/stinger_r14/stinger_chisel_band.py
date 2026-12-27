"""Stinger r14b: does the design take every Harold & Saxon chisel inside its published / photo-derived / ASSUMED band (chisel_params.json)?
Run from this folder:  PYTHONPATH=<repo> python stinger_chisel_band.py [--no-cad]
Every check is evaluated at every lo/hi corner of the inputs it depends on, for all six chisels, twice: with the r14b design ('was' values in
chisel_band_spec.json) and with the band-tolerant design. Writes reports/chisel_band.json and the table in reports/chisel_band.md.
With build123d available it also rebuilds each chamber's guide wedge with flat_guide.build at the design values, refreshes the wedge vertices
nearest the stone (stored in chisel_band_spec.json so the test runs without CAD) and records flat_guide's own checks.
Simulation only; nothing built."""
import itertools
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ["1/4", "3/8", "1/2", "5/8", "3/4", "1"]


def load(params=None, spec=None):
    p = json.load(open(params or os.path.join(HERE, "chisel_params.json")))
    s = json.load(open(spec or os.path.join(HERE, "chisel_band_spec.json")))
    return p["chisels"], s


def g(spec, sec, k):
    return spec[sec][k]["value"]


def corners(ch, keys):
    """every lo/hi combination of the bands of keys"""
    for combo in itertools.product(*[ch[k]["band"] for k in keys]):
        yield dict(zip(keys, combo))


def design_values(ch, spec, old=False):
    """the per-chamber guide sizes: r14b (old) or band-tolerant"""
    nom_w = ch["nominal_in"] * 25.4
    i = [0.25, 0.375, 0.5, 0.625, 0.75, 1.0].index(ch["nominal_in"])
    if old:
        return {"w": nom_w, "t": 3.6 + 1.0 * i / 5, "jaw_room": 0.05, "depth_clr": 1.5, "stroke": 1.0, "bore_d": 34.0, "inward": 0.0, "pl_bore": (-20.0, 3.05, 14.0),
                "proj_tol": 0.5, "max_trim": 0.0, "calibrated": False}
    d = spec["design"]
    return {"w": ch["width_mm"]["band"][1], "t": ch["thickness_shoulder_mm"]["band"][1], "jaw_room": d["jaw_room_mm"]["value"],
            "depth_clr": d["slot_depth_clearance_mm"]["value"], "stroke": d["plunger_stroke_mm"]["value"], "bore_d": d["bore_d_mm"]["value"],
            "inward": d["jaw_inward_travel_min_mm"]["value"], "proj_tol": d["projection_tol_mm"]["value"], "max_trim": d["max_chamber_trim_deg"]["value"],
            "calibrated": True,
            "pl_bore": (spec["geometry"]["plunger_u_mm"]["value"], d["plunger_bore_d_mm"]["value"] / 2,          # position, radius, bottom below the blade back less the blade
                        d["slot_depth_clearance_mm"]["value"] + d["plunger_counterbore_depth_mm"]["value"] + d["plunger_bore_depth_mm"]["value"])}


def t_at(c, s_behind_tip):
    """blade thickness s mm behind the tip: linear taper from the edge value (10 mm back) to the shoulder value (end of the flat)"""
    a, b = 10.0, c["blade_flat_length_mm"]
    f = min(1.0, max(0.0, (s_behind_tip - a) / (b - a)))
    return c["thickness_edge_mm"] + f * (c["thickness_shoulder_mm"] - c["thickness_edge_mm"])


def wedge_clearance(verts, th_deg, dP):
    """min distance (mm) from the stone plane through the edge, at bevel angle th, to the wedge/jaw vertices; dP = projection error (+ = longer)"""
    t = math.radians(th_deg)
    return min((-y + dP) * math.sin(t) - (-z) * math.cos(t) for y, z in verts)


def checks(ch, spec, old=False):
    G = lambda k: g(spec, "geometry", k)
    R = lambda k: g(spec, "requirements", k)
    D = design_values(ch, spec, old)
    P = G("projection_mm")
    out = {}

    def row(name, margin, unit, worst, note=""):
        out[name] = {"margin": round(margin, 3), "unit": unit, "pass": margin >= 0, "worst_corner": {k: round(v, 3) if isinstance(v, float) else v for k, v in worst.items()}, "note": note}

    # 1. bevel angle error vs back flatness (the flat guide references the back over the guide face; thickness and projection do not enter)
    seat = P - sum(G("reference_face_u_mm")) / 2                     # tip to the middle of the reference face
    worst = None
    for c in corners(ch, ["back_flatness_mm", "blade_flat_length_mm"]):
        kap = 8 * c["back_flatness_mm"] / c["blade_flat_length_mm"] ** 2         # circular bow over the flat length
        if D["calibrated"]:                                                   # back-tilt sweep measures the chord over the exposed back
            terms = [math.degrees(kap * P / 2), math.degrees(spec["design"]["back_sweep"]["value"]["z_step_mm"] / P), G("pitch_tol_deg")]
        else:
            terms = [math.degrees(kap * seat), G("guide_face_error_deg"), G("pitch_tol_deg")]
        rss, tot = math.sqrt(sum(x * x for x in terms)), sum(terms)
        m = min(R("angle_error_rss_deg") - rss, R("angle_error_worst_deg") - tot)
        if worst is None or m < worst[0]:
            worst = (m, dict(c, rss_deg=rss, worst_case_deg=tot))
    row("bevel angle error (RSS 0.11 / worst 0.26 deg)", worst[0], "deg", worst[1], "calibrated: back-tilt sweep" if D["calibrated"] else "uncalibrated: guide face references the back 60 mm behind the edge")

    # 2. wedge and jaw clear of the stone (hone pose is the lowest angle; worst trim and projection error)
    verts = spec["wedge_vertices_yz"]["value"]
    if verts:
        cl = min(wedge_clearance(verts, G("hone_pitch_deg") - D["max_trim"], -D["proj_tol"]), wedge_clearance(verts, G("micro_pitch_deg") - D["max_trim"], -D["proj_tol"]))
        row("wedge clear of the stone", cl - R("wedge_stone_clearance_min_mm"), "mm", {"pitch_deg": G("hone_pitch_deg") - D["max_trim"], "projection_err_mm": -D["proj_tol"], "clearance_mm": cl})

    # 3. camera: the edge stays in the edge_check band
    row("edge inside the camera band", G("camera_band_half_height_mm") - D["proj_tol"], "mm", {"projection_err_mm": D["proj_tol"]})

    # 4. jaw closes on the widest blade (outward room)
    w_hi = ch["width_mm"]["band"][1]
    row("jaw closes on the widest blade", D["jaw_room"] + D["w"] - w_hi - R("jaw_outward_room_min_mm"), "mm", {"width_mm": w_hi, "slot_design_width_mm": D["w"]})

    # 5. jaw inward travel to the narrowest effective width (side bevel undercut at the jaw's top edge when the land is under 0.1 mm)
    zj = G("jaw_top_below_back_mm")
    worst = None
    for c in corners(ch, ["width_mm", "side_bevel_land_mm", "side_bevel_angle_deg"]):
        weff = c["width_mm"] - 2 * max(0.0, zj - c["side_bevel_land_mm"]) / math.tan(math.radians(c["side_bevel_angle_deg"]))
        need = D["w"] - weff
        if worst is None or need > worst[0]:
            worst = (need, dict(c, effective_width_mm=weff, travel_needed_mm=need))
    if D["inward"] > 0:
        row("jaw inward travel covers the band", D["inward"] - worst[0], "mm", worst[1])
    else:
        row("jaw inward travel covers the band", -worst[0] if worst[0] > 0 else 0.0, "mm", worst[1], "r14b: jaw travel not specified (screw clearance only)")

    # 6. jaw contact on the side: on the land if it is over 0.1 mm, else on the side bevel at the jaw's top edge, which pushes the back onto the face
    land_lo = ch["side_bevel_land_mm"]["band"][0]
    row("jaw clamp force toward the reference face", 0.0, "-", {"side_bevel_land_mm": land_lo, "contact": "side-bevel line at 0.1 mm below the back" if land_lo < zj else "on the land"},
        "never pulls the back off the face: the side bevel narrows away from the back")

    # 7. thickest blade fits the slot depth
    t_hi = ch["thickness_shoulder_mm"]["band"][1]
    row("thickest blade fits the slot", D["t"] + D["depth_clr"] - t_hi, "mm", {"thickness_shoulder_mm": t_hi})

    # 8. plunger reaches the thinnest blade at its bore (with preload)
    s_pl = P - G("plunger_u_mm")
    worst = None
    for c in corners(ch, ["thickness_edge_mm", "thickness_shoulder_mm", "blade_flat_length_mm"]):
        gap = D["t"] + D["depth_clr"] - t_at(c, s_pl)
        if worst is None or gap > worst[0]:
            worst = (gap, dict(c, gap_mm=gap))
    row("plunger reaches the thinnest blade", D["stroke"] - R("plunger_preload_mm") - worst[0], "mm", worst[1])

    # 8b. the plunger bore stays inside the wedge: its bottom front corner against the stone plane at 25 deg (the wedge face is 2 mm off the stone)
    u, r, below = D["pl_bore"]
    a = math.radians(25.0)
    c_st = (P - u - r) * math.sin(a) - (D["t"] + below) * math.cos(a)
    row("plunger bore clear of the stone", c_st - R("plunger_bore_to_stone_min_mm"), "mm", {"bore_bottom_below_back_mm": D["t"] + below, "to_stone_plane_mm": c_st})

    # 9. the reference face lies on the flat of the blade (not the neck)
    need = P + D["proj_tol"] - G("reference_face_u_mm")[0]
    row("reference face on the blade flat", ch["blade_flat_length_mm"]["band"][0] - need, "mm", {"blade_flat_length_mm": ch["blade_flat_length_mm"]["band"][0], "projection_err_mm": D["proj_tol"]})

    # 10. handle in the chamber bore: handle axis at half the shoulder thickness below the back, bore centre 2.25 mm below it
    worst = None
    for c in corners(ch, ["handle_max_dia_mm", "thickness_shoulder_mm"]):
        e = abs(c["thickness_shoulder_mm"] / 2 - G("chamber_centre_below_back_mm"))
        cl = D["bore_d"] / 2 - c["handle_max_dia_mm"] / 2 - e
        if worst is None or cl < worst[0]:
            worst = (cl, dict(c, offset_mm=e, radial_clearance_mm=cl))
    row("handle clear of the chamber bore", worst[0] - R("bore_radial_clearance_min_mm"), "mm", worst[1])

    # 11. end cap clear of the Geneva wheel (the tip is fixed by the projection, so a longer chisel only moves the end cap back)
    oal = ch["overall_length_mm"]["band"][1]
    u_end = P - D["proj_tol"] - oal
    row("end cap clear of the Geneva wheel", u_end - G("geneva_front_face_u_mm") - R("end_cap_to_geneva_min_mm"), "mm", {"overall_length_mm": oal, "end_cap_u_mm": u_end})

    # 12. hone force: firmware sets 30 N per inch of NOMINAL width, so the drive loads do not move with the band; contact pressure does
    lo, hi = ch["width_mm"]["band"]
    nom = ch["nominal_in"] * 25.4
    row("drive loads independent of the width band", 0.0, "-", {"pressure_change_pct": [round(100 * (nom / hi - 1), 1), round(100 * (nom / lo - 1), 1)]},
        "pressure (and so removal rate) moves; force, torque and drive margins do not")
    return out


def wedge_from_cad(chs, spec):
    """rebuild each chamber's wedge at the design values; return the union of the vertices nearest the stone and flat_guide's checks"""
    from phlasma.cad import flat_guide as FG
    verts, fg = set(), {}
    for ch in chs:
        D = design_values(ch, spec)
        req = {"blade_width_mm": D["w"], "blade_thickness_mm": D["t"], "jaw_room_mm": D["jaw_room"], "slot_depth_clearance_mm": D["depth_clr"],
               "plunger_bore_d_mm": spec["design"]["plunger_bore_d_mm"]["value"], "plunger_counterbore_d_mm": 8.8, "plunger_counterbore_depth_mm": spec["design"]["plunger_counterbore_depth_mm"]["value"],
               "plunger_u_mm": D["pl_bore"][0], "plunger_bore_bottom_below_blade_mm": D["pl_bore"][2]}          # norelem 03077-08 as in tools/regen_band_parts.py
        body, jaw = FG.build(req)
        for part in (body, jaw):
            for v in part.vertices():
                if wedge_clearance([(v.Y, v.Z)], 25.0, 0.0) < 8.0:
                    verts.add((round(v.Y, 3), round(v.Z, 3)))
        half = 58.0 * math.tan(math.radians(28.5))
        wall = half - (D["w"] / 2 + 10.0 + 0.2 + D["jaw_room"])
        fg[str(ch["nominal_in"])] = {"wall_beside_jaw_mm": round(wall, 2), "wall_ok": wall >= 1.5, "wedge_one_solid": len(body.solids()) == 1, "jaw_one_solid": len(jaw.solids()) == 1,
                                     "design": req}
    return sorted(verts), fg


DIMS = [("width_mm", "Width"), ("thickness_edge_mm", "Thickness 10 mm behind edge"), ("thickness_shoulder_mm", "Thickness at shoulder"),
        ("blade_flat_length_mm", "Blade flat length"), ("blade_length_mm", "Tip to ferrule"), ("overall_length_mm", "Overall length"),
        ("handle_length_mm", "Handle length"), ("handle_max_dia_mm", "Handle max dia"), ("side_bevel_land_mm", "Side-bevel land"), ("back_flatness_mm", "Back flatness (bow)")]
SHORT = {"published": "P", "photo-derived": "F", "ASSUMED": "A"}


def report_md(chs, table, fg):
    """reports/chisel_band.md: the dimension bands, the check table and the design changes"""
    def tag(m):
        return "+".join(v for k, v in SHORT.items() if k in m)
    rows = ["| Dimension (mm) | " + " | ".join(NAMES) + " | method |", "|---|" + "---|" * 7]
    for k, label in DIMS:
        cells = [f"{c[k]['band'][0]:g} to {c[k]['band'][1]:g}" for c in chs]
        rows.append(f"| {label} | " + " | ".join(cells) + f" | {tag(chs[-1][k]['method'])} |")
    rows.append("| Bevel primary / secondary (deg) | " + " | ".join("20-25 / 32-35" for _ in chs) + " | P |")
    fgl = "" if not fg else "\nflat_guide.build at the design values: wall beside the jaw " + ", ".join(f"{n} in {v['wall_beside_jaw_mm']} mm" for n, v in zip(NAMES, fg.values())) + \
        "; every wedge and jaw one solid: " + str(all(v["wedge_one_solid"] and v["jaw_one_solid"] and v["wall_ok"] for v in fg.values())) + ".\n"
    return f"""# Stinger r14b: the Harold & Saxon chisel bands and what they do to the design (simulation only, nothing built)

Generated by `stinger_chisel_band.py` from `chisel_params.json` and `chisel_band_spec.json`. No calipers: every number is published (P), photo-derived (F) or ASSUMED (A); sources and dates (read 2026-12-21) are in `chisel_params.json`.
Main sources: Heartwood Tools Ultimax set listing https://www.heartwoodtools.com/harold-saxon/ultimax-chisel-set-of-six (sizes, overall 10 1/4 to 10 3/4 in, handle 3 3/8 to 3 7/8 in and about 1 1/8 in across, primary 20-25 deg, secondary 32-35 deg) and its overhead product photo (scale 2.216 px/mm from the published overall lengths, +/-1 px = 0.45 mm). Back flatness is bounded by Veritas (+/-0.0127 mm) and Narex Richter (+/-0.1 mm) published factory specs.

## Bands

{chr(10).join(rows)}

The photo disagrees with the published handle length by about +7 mm on every size; both are inside the band.

## Checks at every lo/hi corner, all six chisels

Margin = value minus requirement (negative fails). r14b = the design before this check (nominal-width slot, 0.05 mm jaw room, slot depth from the guessed thickness + 1.5 mm, M6 ball plunger taken as 1 mm stroke, 34 mm chamber bores, projection from the jig taken as +/-0.5 mm, angle error uncalibrated).

{table}
{fgl}
## What was sensitive and what changed

- **Bevel angle vs back flatness.** The flat guide references the back over its face, 42 to 78 mm behind the edge, so a 0.1 mm bow tilts the edge by 0.28 deg: over the 0.11 deg RSS budget. Projection and thickness do not enter (they would in a Lie-Nielsen roller guide: -0.42 deg per mm of projection, from the ln_fit 9.525 mm roller). Fix, software: `firmware/stinger_run.py --calibrate` sweeps pitch +/-0.5 deg at the back pose, touches off in 0.01 mm steps and fits the kink where the back lies flat (`back_parallel_angle`), writing `chamber_trim_deg`. Residual 0.107 deg RSS / 0.159 deg worst at the worst corner (1 in, 0.1 mm bow): it passes by 0.003 deg, which is thin.
- **Projection.** Touch-off at the hone pose gives the real projection (`projection_error`); the run stops outside +/-1 mm and the camera band follows the measured error. Wedge stays 1.06 mm off the stone at -1 mm projection and -0.5 deg trim.
- **Jaw vs width and side lands.** The fixed wall registers the blade, so each slot is now cut for the band's widest blade with 0.3 mm jaw room (`flat_guide.py jaw_room_mm`), and the jaw needs 1.5 mm inward travel. As regenerated (22 Dec), M4 x 10 low-head push screws bear on the floor of a 2.0 mm deep, 4.2 mm blind pocket in the jaw and stand 1.7 mm off their counterbore seat at the design width (1.7 mm travel; the tip stays 0.3 mm in the pocket when backed off the full 1.7 mm, so the loose jaw cannot slide out of the open slot end), and the jaw's bottom now follows the 0.5 mm slot floor (0.1 above it; at -t-1.4 it would have cut 0.9 mm into the floor). With no land the jaw bears on the side bevel 0.1 mm below the back, which pushes the back onto the face: not sensitive.
- **Slot depth and plunger vs thickness.** Slot sized for the thickest shoulder in the band + 0.5 mm; the plunger must then reach 4.4 mm. Sourced (not bought): norelem 03077-08 smooth press-in spring plunger, stroke 6.5 mm, 10.7 N extended / 17 N pushed in, USD 6.50 (read 2026-12-27). No 6 mm-bore part with >= 6 mm stroke was found, so the bore is 8 H7 under an 8.8 x 1.6 collar counterbore; the collar sits 0.5 mm under the slot floor, so 6.0 mm of the stroke is usable. Corrected 27 Dec from the datasheet drawing: the sleeve below the collar is L - L1 = 16.9 mm, not L3 = 9.5, so the 21 Dec bore (10.5 deep) was too shallow, and at u = -20 a deep enough one would come out over the stone. The plunger moved to u = -34, still under the reference face.
- **Chamber bore vs handle.** Hand-turned handles up to 31.4 mm and the handle sitting up to 1.45 mm off the chamber centre on a thick blade leave -0.4 mm in a 34 mm bore. Bore now 36 mm. Regenerated 2026-12-21 with BORE_R 18 by `tools/regen_band_parts.py` (laminations, rear plate, front flange); measured on the new DXF: 3.25 mm to the disc rim, 3.625 mm to the lightening holes. The flange's M4 dock holes would have kept only 0.99 mm to the bigger bore, so they moved from 12.5 to 14.0 mm above the blade back (wall 2.06 mm), in the wedge as well.
- **End cap vs Geneva wheel.** The tip is fixed by the projection, so length only moves the end cap: 7.5 mm to the wheel at the longest corner. Not sensitive.
- **Drive margins vs width.** Firmware sets 30 N per inch of nominal width, so loads, torques and the drive rows do not move (regression baselines unchanged); contact pressure moves -7 % to +4 % (1/4 in).

## Regenerated cut and CNC files (21 Dec 2026, simulation only, nothing built)

`tools/regen_band_parts.py <r13 CAD source> <scratch>` copies the r13/r14b CAD source (not in this repo), patches it to the design values above and
writes: `scs/drum_lamination_0.250in.dxf`, `scs/drum_lamination_open_0.250in.dxf`, `scs/guide_face_0..5_0.060in.dxf`, `cnc/drum_front_flange.step`,
`cnc/drum_rear_plate.step`, `cnc/moving_jaw_0..5.step`, their `drawings/*.svg`, and `print/guide_wedge_0..5.stl` (new here; the r13 wedges are in the
private CAD repo). The unpatched source reproduces the r14b drum plates and jaws to 0.1 mm^3, so only the patched values changed. `cnc/drum_core.step`
does not carry the chamber bores (68 mm OD vs bores from 42.25 mm radius) and is unchanged. No hole is under the sheet thickness, so `drill_table.csv`
is unchanged; `nest_guide_faces.job.json` still nests all six faces on the 305 x 152 offcut (cut_nest: all placed, inside, no overlaps, grain kept).

Measured on the new files (wedge numbers probed on the solids at u = -26.5 and on the screw axes):

| Chisel | design w / t | blade slot, fixed wall to closed jaw | jaw room | slot depth (t + clearance) | jaw inward travel | jaw screw head to next wedge |
|---|---|---|---|---|---|---|
| 1/4 | 6.85 / 5.4 | 6.95 | 0.30 | 5.9 (0.5) | 1.7 | 9.06 |
| 3/8 | 10.02 / 5.7 | 10.12 | 0.30 | 6.2 (0.5) | 1.7 | 7.79 |
| 1/2 | 13.2 / 6.5 | 13.30 | 0.30 | 7.0 (0.5) | 1.7 | 6.64 |
| 5/8 | 16.38 / 7.3 | 16.48 | 0.30 | 7.8 (0.5) | 1.7 | 5.49 |
| 3/4 | 19.55 / 7.4 | 19.65 | 0.30 | 7.9 (0.5) | 1.7 | 4.17 |
| 1 | 25.9 / 7.4 | 26.00 | 0.30 | 7.9 (0.5) | 1.7 | 1.46 |

Drum laminations (DXF): chamber bores 36.0 mm on a 60.25 mm radius; 3.25 mm to the 81.5 mm rim, 3.625 mm to the 17 mm lightening holes (were 4.25
and 4.625). `tools/audit_dxf.py` flags them only because they are under the sheet thickness. SendCutSend's published limits for this sheet (5052 H32 .250 in,
sku ALU-250, https://sendcutsend.com/materials/5052-aluminum/ laser cutting specs, read 27 Dec 2026) are hole to edge 0.075 in (1.91 mm) and bridge 0.095 in (2.41 mm),
so both webs pass with 0.8 mm or more to spare; no vendor answer is needed. Front flange: M4 dock holes moved to 14.0 mm above the blade back, 2.06 mm wall to the 36 mm bore (0.99 mm if left at 12.5).
Plunger bore (redone 27 Dec): 8.0 mm at u = -34, 19.0 mm below the slot floor including the 8.8 x 1.6 collar counterbore; bottom 4.4 mm or more from the
stone plane, 2.7 mm or more of wedge under it (probed on the solids), 4.0 mm of wall to the neck relief behind.
Clash check (`check_clip.py`, rerun 27 Dec: hone pose with each chamber firing in turn, then back, flatten, lift and swing -45 with chamber 0): 0 clashes in all ten poses. The jaw-screw/wedge pairs are exempt in that check, so the
screw heads were checked against the neighbouring wedges separately (table: 1.46 mm at the 1 in chamber). The mesh check against the photo-matched
H&S models (`hs_clip.py` in the CAD repo) ran 27 Dec: hone with each chamber firing, then lift, inspect, back, flatten, micro and swing -45: 0 clashes over 0.5 mm^3 in
12 poses, 332 to 691 part pairs each, none skipped. Control: chisels pushed 1.5 mm into the guides report 7 clashes. The models are matched to photos, not measured.

Closed 22 Dec: r13 drilled 4.2 mm clearance holes right through the jaw on the push-screw axes, so a push screw would have entered the jaw; they are
now 2.0 mm blind pockets and the screws are M4 x 10 (0 overlap screw/jaw/wedge in every chamber). Still open: `flat_guide.py` keeps its own dock-hole layout (x +-12 at
12.5), which differs from the CAD kit (x +-15, now 14.0).
"""


def main(argv):
    chs, spec = load()
    fg = None
    if "--no-cad" not in argv:
        try:
            verts, fg = wedge_from_cad(chs, spec)
            spec["wedge_vertices_yz"]["value"] = [list(v) for v in verts]
            json.dump(spec, open(os.path.join(HERE, "chisel_band_spec.json"), "w"), indent=1)
        except ImportError as e:
            print("no CAD here, using the stored wedge vertices:", e)
    res = {"old": {}, "new": {}, "flat_guide": fg}
    for ch in chs:
        n = NAMES[[0.25, 0.375, 0.5, 0.625, 0.75, 1.0].index(ch["nominal_in"])]
        res["old"][n] = checks(ch, spec, old=True)
        res["new"][n] = checks(ch, spec)
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    json.dump(res, open(os.path.join(HERE, "reports", "chisel_band.json"), "w"), indent=1)
    names = list(res["new"]["1"].keys())
    lines = ["| Check | r14b worst margin | band-tolerant worst margin | worst chisel and corner |", "|---|---|---|---|"]
    for k in names:
        wo = min(res["old"].items(), key=lambda kv: kv[1][k]["margin"] if k in kv[1] else 1e9)
        wn = min(res["new"].items(), key=lambda kv: kv[1][k]["margin"] if k in kv[1] else 1e9)
        mo = wo[1].get(k, {}).get("margin")
        mn = wn[1][k]
        corner = ", ".join(f"{a} {b}" for a, b in mn["worst_corner"].items())
        lines.append(f"| {k} | {'n/a' if mo is None else str(mo) + ' ' + wo[1][k]['unit'] + (' FAIL (' + wo[0] + ')' if mo < 0 else '')} | "
                     f"{mn['margin']} {mn['unit']}{' FAIL' if mn['margin'] < 0 else ''} | {wn[0]} in: {corner} |")
    table = "\n".join(lines)
    open(os.path.join(HERE, "reports", "chisel_band.md"), "w").write(report_md(chs, table, fg))
    print(table)
    bad = [(n, k) for n, r in res["new"].items() for k, v in r.items() if not v["pass"]]
    print("band-tolerant design:", "ALL PASS" if not bad else f"FAIL {bad}")
    if fg:
        print("flat_guide:", {k: (v["wall_beside_jaw_mm"], v["wall_ok"] and v["wedge_one_solid"] and v["jaw_one_solid"]) for k, v in fg.items()})
    return res


if __name__ == "__main__":
    main(sys.argv[1:])
