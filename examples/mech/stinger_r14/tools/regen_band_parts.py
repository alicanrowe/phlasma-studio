"""Regenerate the Stinger parts that the chisel bands changed (chisel_band_spec.json "design"), from a copy of the r13/r14b CAD source.

usage:  python3 tools/regen_band_parts.py <r13 source dir> <scratch dir> [--out <stinger_r14 dir>] [--clash]

The CAD source (stinger.py, kit/, make_cutfiles.py ...) is not in this repo. This script copies it to <scratch dir>, patches the constants the
band-tolerant design changes, and writes only the affected files:
  scs/drum_lamination_0.250in.dxf, scs/drum_lamination_open_0.250in.dxf      chamber bores 36 mm (BORE_R 18, was 17)
  scs/guide_face_<k>_0.060in.dxf                                             face sized for the band-hi blade
  cnc/drum_front_flange.step, cnc/drum_rear_plate.step                       36 mm chamber bores; flange dock holes moved out (see below)
  cnc/moving_jaw_<k>.step                                                    band-hi width/thickness, 0.3 mm jaw room, jaw clears the 0.5 mm slot floor
  print/guide_wedge_<k>.stl                                                  slot, plunger bore, jaw screw counterbores, dock holes
  drawings/<the STEP files above>.svg                                        shop drawings, with the source's drawings.py
Patches (each must match the source exactly once, else the script stops):
  - BORE_R 17 -> 18.
  - cartridge(i): w, t = band hi of width_mm and thickness_shoulder_mm (chisel_params.json); slot to w/2 + jw + 0.2 + jaw_room (0.3) and
    t + slot_depth_clearance (0.5) deep; jaw bottom 0.1 above the slot floor (it was -t-1.4, which would cut into a 0.5 mm-clearance floor).
  - spring plunger: norelem 03077-08 (smooth press-in, D 8, receiving hole 8 H7, stroke H 6.5). Dimensions read off norelem's 03077 datasheet drawing (PDF,
    27 Dec 2026): L = 18 is the whole body including the L1 = 1.1 collar, the pin stands H = 6.5 above the collar and goes flush with it, and
    L3 = 9.5 is only the necked part of the sleeve. So the sleeve below the collar is L - L1 = 16.9 (21 Dec took it as L3, 7.4 too short).
    Bore 8.0, 17.4 deep, below a collar counterbore 8.8 x 1.6 (collar 0.5 under the slot floor: 6.0 of pin reach above the floor).
  - plunger moved from u = -20 to -34: at -20 the 17.4 bore comes out through the wedge face over the stone; at -34 its floor stays 4.4 mm
    or more from the stone plane, under the reference face (u -4 to -40), its counterbore 3.6 mm ahead of the neck relief.
  - jaw push screws: r13 drilled 4.2 mm clearance holes right through the jaw on the push-screw axes, so a screw would pass into the
    jaw instead of pushing it. Now 2.0 mm deep blind pockets: the M4 tip bears on the pocket floor and stays captured in the pocket over
    the whole travel, so the loose jaw cannot slide out of the open slot end while the screws are backed off.
  - jaw inward travel: counterbore floor for the M4 jaw-screw head moved in to 6.0 mm from the slot wall (was 6.25) and the heat-set
    insert pocket to 5.9 deep (was 6.15), so an M4 x 10 low-head screw on the 2 mm pocket floor at the design width stands 1.7 mm off its
    seat: 1.7 mm inward travel (spec >= 1.5), and 0.3 mm of tip stays in the pocket when backed off by the full 1.7 mm.
  - dock holes (wedge and front flange) from 12.5 to 14.0 mm above the blade back: with 36 mm bores the M4 tapped flange holes at 12.5 left
    a 0.99 mm wall to the chamber bore (CNC note asks 2 mm); at 14.0 the wall is 2.06 mm.
The SendCutSend rule (hole < sheet thickness -> drill table) is applied to the written DXFs. Simulation only, nothing built.
"""
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # examples/mech/stinger_r14

PL = {"part": "norelem 03077-08", "D": 8.0, "D1": 6.2, "D2": 8.5, "L": 18.0, "L1": 1.1, "H": 6.5}          # datasheet drawing: L includes the collar L1, not the pin
COLLAR_RECESS = 0.5
PLUNGER_U = -34.0           # was -20: the 16.9 mm sleeve needs the depth
BORE_EXTRA = 0.5            # bore below the sleeve end
SCREW_SEAT = 6.0            # counterbore floor from the slot wall
INSERT_DEPTH = 5.0          # M4 x 4.0 insert + 1 mm; leaves a 1 mm shoulder to the counterbore, which takes the jaw load (was 5.9: 0.1 mm skin)
SCREW_SHANK = 10.0          # M4 x 10 low head
JAW_POCKET = 2.0            # blind 4.2 mm pocket in the jaw for each push-screw tip (was a 4.2 mm through hole)
DOCK_V = 14.0


def design_dims():
    params = json.load(open(HERE / "chisel_params.json"))["chisels"]
    spec = json.load(open(HERE / "chisel_band_spec.json"))["design"]
    return [{"w": c["width_mm"]["band"][1], "t": c["thickness_shoulder_mm"]["band"][1]} for c in params], spec


def patch(src_text, dims, spec):
    room, dclr = float(spec["jaw_room_mm"]["value"]), float(spec["slot_depth_clearance_mm"]["value"])
    bore_r = float(spec["bore_d_mm"]["value"]) / 2
    t = src_text
    def sub(old, new):
        nonlocal t
        n = t.count(old)
        if n != 1:
            raise SystemExit(f"patch target found {n} times: {old[:90]!r}")
        t = t.replace(old, new)
    sub("BORE_R = 17.0      # chamber bore for a 28.6 mm handle", f"BORE_R = {bore_r}      # band-tolerant: chamber bore 36 mm (chisel_band_spec.json bore_d_mm)")
    a = t.index("def cartridge(i):"); b = t.index("def drum(")
    cart = t[a:b]
    def csub(old, new):
        nonlocal cart
        n = cart.count(old)
        if n != 1:
            raise SystemExit(f"cartridge patch target found {n} times: {old[:90]!r}")
        cart = cart.replace(old, new)
    csub('d = chisel_dims(i); w, t = d["w"], d["t"]',
         f'_D = {json.dumps(dims)}[i]; w, t = _D["w"], _D["t"]          # band hi width and shoulder thickness (chisel_band_spec.json design)\n'
         f'    ROOM, DCLR = {room}, {dclr}')
    csub("slot = lb(-w / 2 - 0.05, w / 2 + jw + 0.25, -65, 1, -t - 1.5, 0.0)",
         "X0 = w / 2 + jw + 0.2 + ROOM                     # slot wall beyond the jaw\n    slot = lb(-w / 2 - 0.05, X0, -65, 1, -t - DCLR, 0.0)")
    csub("plunger_hole = cyl(3.05, (0, C(-20), -t - 1.5), (0, C(-20), -t - 14))",
         f"zc = -t - DCLR - {COLLAR_RECESS} - {PL['L1']}          # collar seat of the {PL['part']} plunger\n"
         f"    plunger_hole = cyl({(PL['D2'] + 0.3) / 2}, (0, C({PLUNGER_U}), -t - DCLR + 0.01), (0, C({PLUNGER_U}), zc)) + cyl({PL['D'] / 2}, (0, C({PLUNGER_U}), zc + 0.01), (0, C({PLUNGER_U}), zc - {PL['L'] - PL['L1'] + BORE_EXTRA:.2f}))")
    csub("body -= lcyl_x(3.6, uu, -t / 2, w / 2 + jw + 6.5, xs_out)", f"body -= lcyl_x(3.6, uu, -t / 2, X0 + {SCREW_SEAT}, xs_out)")
    csub("body -= lcyl_u(2.25, sx * 15, 12.5, -66, 1) + lcyl_u(4.1, sx * 15, 12.5, -6, 1)",
         f"body -= lcyl_u(2.25, sx * 15, {DOCK_V}, -66, 1) + lcyl_u(4.1, sx * 15, {DOCK_V}, -6, 1)")
    csub("jaw = lb(w / 2 + 0.05, w / 2 + jw + 0.2, -40, 0, -t - 1.4, -0.1)", "jaw = lb(w / 2 + 0.05, w / 2 + jw + 0.2, -40, 0, -t - DCLR + 0.1, -0.1)")
    csub("jaw -= Compound([lcyl_x(2.1, uu, -t / 2, w / 2, w / 2 + jw + 1) for uu in (-12, -32)])",
         f"jaw -= Compound([lcyl_x(2.1, uu, -t / 2, w / 2 + jw + 0.2 - {JAW_POCKET}, w / 2 + jw + 1) for uu in (-12, -32)])          # blind pockets: the screw tip bears on the floor")
    csub("screws = Compound([lcyl_x(2.0, uu, -t / 2, w / 2 + jw + 0.25, w / 2 + jw + 6.5) + lcyl_x(3.5, uu, -t / 2, w / 2 + jw + 6.5, w / 2 + jw + 9.5)\n"
         "                       - lcyl_x(1.3, uu, -t / 2, w / 2 + jw + 8, w / 2 + jw + 10) for uu in (-12, -32)])",
         f"_xh = w / 2 + jw + 0.2 - {JAW_POCKET} + {SCREW_SHANK}           # M4 x {SCREW_SHANK:g} on the floor of the {JAW_POCKET:g} mm jaw pocket at the design width; head {SCREW_SHANK:g} - {JAW_POCKET:g} - ROOM - {SCREW_SEAT} off its seat = inward travel\n"
         f"    screws = Compound([lcyl_x(2.0, uu, -t / 2, w / 2 + jw + 0.2 - {JAW_POCKET}, _xh) + lcyl_x(3.5, uu, -t / 2, _xh, _xh + 2.8)\n"
         "                       - lcyl_x(1.3, uu, -t / 2, _xh + 1.0, _xh + 3.0) for uu in (-12, -32)])")
    csub("dock = Compound([lcyl_u(1.65, sx * 15, 12.5, -75 + 0.0, U_FL1) + lcyl_u(2.0, sx * 15, 12.5, U_FL1, -6) + lcyl_u(4.0, sx * 15, 12.5, -6, -2.5) - lcyl_u(1.5, sx * 15, 12.5, -4, -2) for sx in (-1, 1)])",
         f"dock = Compound([lcyl_u(1.65, sx * 15, {DOCK_V}, -75 + 0.0, U_FL1) + lcyl_u(2.0, sx * 15, {DOCK_V}, U_FL1, -6) + lcyl_u(4.0, sx * 15, {DOCK_V}, -6, -2.5) - lcyl_u(1.5, sx * 15, {DOCK_V}, -4, -2) for sx in (-1, 1)])")
    csub("tp = t + 0.75", "tp = chisel_dims(i)[\"t\"] + 0.75          # the modelled blade (kit guess), not the slot design thickness")
    csub("plunger = cyl(3.0, (0, C(-20), -tp), (0, C(-20), -tp - 9.95)) + cyl(2.2, (0, C(-20), -tp - 9.95), (0, C(-20), -tp - 11.95))",
         f"ztop = min(-tp, zc + {PL['L1']} + {PL['H']}); rp = {PL['D1'] / 2}          # {PL['part']}: round-nosed pin, collar, sleeve\n"
         f"    plunger = cyl(rp, (0, C({PLUNGER_U}), ztop - rp), (0, C({PLUNGER_U}), zc)) + Pos(0, C({PLUNGER_U}), ztop - rp) * Sphere(rp) + cyl({PL['D2'] / 2 - 0.05}, (0, C({PLUNGER_U}), zc + {PL['L1']}), (0, C({PLUNGER_U}), zc + 0.01))"
         f" + cyl({PL['D'] / 2 - 0.01}, (0, C({PLUNGER_U}), zc), (0, C({PLUNGER_U}), zc - {PL['L'] - PL['L1']:.2f}))")
    csub("body -= lcyl_x(2.8, uu, -t / 2, w / 2 + jw + 0.25, w / 2 + jw + 6.4)", f"body -= lcyl_x(2.8, uu, -t / 2, X0, X0 + {INSERT_DEPTH})")
    t = t[:a] + cart + t[b:]
    sub("fl -= Compound([about_drum(lcyl_u(1.65, sx * 15, 12.5, U_FL0 - 1, U_FL1 + 1), 60 * k)",
        f"fl -= Compound([about_drum(lcyl_u(1.65, sx * 15, {DOCK_V}, U_FL0 - 1, U_FL1 + 1), 60 * k)")
    return t


def section_dxf(shape, ax, fn):
    """make_cutfiles.py: section at mid-thickness, lay flat, export mm"""
    from build123d import Plane, Box, Pos, ExportDXF, Unit
    sol = shape.solids()
    s = sol[0] if len(sol) > 1 else shape
    c = s.bounding_box().center()
    pl = Plane(origin=(c.X, c.Y, c.Z), x_dir=(1, 0, 0), z_dir=(0, 1, 0)) if ax == "u" else Plane(origin=(c.X, c.Y, c.Z), x_dir=(1, 0, 0), z_dir=(0, 0, 1))
    sec = s & (pl * Box(3000, 3000, 0.01))
    faces = [f for f in pl.to_local_coords(sec).faces() if abs(f.normal_at().Z) > 0.99]
    top = max(faces, key=lambda f: f.center().Z)
    top = Pos(0, 0, -top.center().Z) * top
    e = ExportDXF(unit=Unit.MM); e.add_layer("cut"); e.add_shape(top, layer="cut"); e.write(str(fn))
    b = top.bounding_box()
    return [round(b.size.X, 1), round(b.size.Y, 1)]


def scs_rule(fn):
    """holes under the sheet thickness come out of the DXF (stricter than tools/make_package.py since 27 Dec; these parts have none)"""
    import ezdxf
    t = float(re.search(r"_(\d\.\d+)in", fn.name).group(1)) * 25.4
    doc = ezdxf.readfile(fn); m = doc.modelspace()
    small = [e for e in m if e.dxftype() == "CIRCLE" and 2 * e.dxf.radius < t - 0.01]
    for e in small:
        m.delete_entity(e)
    doc.header["$INSUNITS"] = 4
    doc.saveas(fn)
    return len(small)


def main(argv):
    src, work = Path(argv[1]).resolve(), Path(argv[2]).resolve()
    out = Path(argv[argv.index("--out") + 1]).resolve() if "--out" in argv else HERE
    if not (work / "stinger.py").exists():
        shutil.copytree(src, work, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "out", "anim", "clip", "cut", "cnc", "print"))
        for sib in ("fea", "hs-src"):
            if (src.parent / sib).exists() and not (work.parent / sib).exists():
                os.symlink(src.parent / sib, work.parent / sib)
    dims, spec = design_dims()
    orig = (src / "stinger.py").read_text()
    (work / "stinger.py").write_text(patch(orig, dims, spec))
    sys.path[:0] = [str(work), str(work / "kit")]
    os.chdir(work)
    import stinger as S
    from build123d import export_step, export_stl
    for d in ("scs", "cnc", "print"):
        (out / d).mkdir(exist_ok=True)
    drum = S.drum(0)
    lam = [s for n, s, m in drum if n == "drum lamination"]
    dd = {n: s for n, s, m in drum}
    ch = {n: s for n, s, m in S.chambers(0, 25.0)}
    rep = {"dxf": {}, "step": {}, "stl": {}, "design": dims}
    for name, shape, ax in [("drum_lamination_0.250in", lam[0], "u"), ("drum_lamination_open_0.250in", lam[5], "u")] + \
            [(f"guide_face_{k}_0.060in", [s for n, s, m in S.cartridge(k) if n == "guide face"][0], "z") for k in range(6)]:
        fn = out / "scs" / f"{name}.dxf"
        rep["dxf"][name] = {"size_mm": section_dxf(shape, ax, fn), "holes_to_drill_table": scs_rule(fn)}
    for n in ("drum front flange", "drum rear plate"):
        export_step(dd[n], str(out / "cnc" / f"{n.replace(' ', '_')}.step")); rep["step"][n] = round(dd[n].volume, 1)
    rep["step"]["drum core (not written: does not carry the chamber bores)"] = round(dd["drum core"].volume, 1)
    world = {q.name: q.shape for q in S.build("hone", 0) if q.name in ("geneva driver hub", "tower top plate")}      # 27 Dec: tap-size holes; the top plate's six M4 holes were missing
    for n, q in world.items():
        export_step(q, str(out / "cnc" / f"{n.replace(' ', '_')}.step")); rep["step"][n] = round(q.volume, 1)
    for k in range(6):
        export_step(ch[f"moving jaw {k}"], str(out / "cnc" / f"moving_jaw_{k}.step")); rep["step"][f"moving jaw {k}"] = round(ch[f"moving jaw {k}"].volume, 1)
        export_stl(ch[f"guide wedge {k}"], str(out / "print" / f"guide_wedge_{k}.stl"), tolerance=0.05); rep["stl"][f"guide wedge {k}"] = round(ch[f"guide wedge {k}"].volume, 1)
    # shop drawings for the STEP files written above, with the source's drawings.py (its loop over every cnc/*.step is not run)
    code = (work / "drawings.py").read_text()
    code = code[:code.index('os.makedirs("drawings"')]
    ns = {}
    exec(compile(code, str(work / "drawings.py"), "exec"), ns)
    (out / "drawings").mkdir(exist_ok=True)
    for n in ["drum_front_flange", "drum_rear_plate", "geneva_driver_hub", "tower_top_plate", "reducer_flange_plate"] + [f"moving_jaw_{k}" for k in range(6)]:
        ns["draw"](str(out / "cnc" / f"{n}.step"), str(out / "drawings" / f"{n}.svg"))
    json.dump(rep, open(work / "regen_band_parts.json", "w"), indent=1)
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main(sys.argv)
