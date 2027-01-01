# STINGER r14 order package (11 Dec 2026)

Nothing here has been ordered, built or bench tested. This folder is the r13 design turned into files you can send to a shop, plus honest notes on what is still unconfirmed. Read `OPEN_ITEMS.md` before paying for anything.

## What changed from r13 (and why)
**Use only the cut files dated 27 Dec 2026 or later.** The 12 Dec cradle front plate, cradle rear plate and flattening carrier have windows that cut through the screw joints (`OPEN_ITEMS.md` item 23).

r13 had 88 holes smaller than the sheet is thick, which SendCutSend's general guidance calls the minimum. Their published limits per material are smaller, so since 27 Dec most of them are laser cut again:
- `scs/*.dxf`: every hole at or above SendCutSend's recommended minimum for that exact sheet, and far enough from an edge, is in the file. Their order review has not seen these files yet.
- `drill_table.csv`: the 22 hole positions that stay hand drilled, with X/Y from the plate's lower-left corner, drill diameter, plate thickness. Every position on the cheek sheet is drilled in both cheeks; the two M3 encoder bracket holes (2.5 mm) go only in the yoke arm on the encoder side (-X), as in `DRILL_AND_TAP.md`.
- `jigs/*.svg`: xTool P3 files for 1/8 in acrylic spotting jigs for the six plates still drilled. Lay the jig flush on the plate edges, clamp, centre-punch through each hole, then drill, tap and counterbore per `DRILL_AND_TAP.md` in the private CAD repo. `jigs/superseded/` holds the jigs for plates that no longer need one; do not cut them.
- `laser/drawers_sheet1_305x610.svg`, `laser/drawers_sheet2_305x610.svg`: water and sump drawers in 1/8 in acrylic (180 x 300 x 46 mm, butt joints, solvent weld). Two 12 x 24 in sheets.
- `bom_v5.csv`: BOM with a confidence column. Gussets removed (merged into the uprights in r13), CNC wedges replaced by printed wedges plus six laser-cut sheet faces, jig acrylic and a drilling kit added.

## What goes where
The xTool P3 is a CO2 laser. It cuts acrylic and wood, not aluminium or steel. So:
| Where | What |
|---|---|
| SendCutSend (one cart) | the files in `scs/` (table below). Add black anodise to the frame plates if wanted. 4130 steel parts for Geneva and back tongue. |
| xTool P3 | `jigs/*.svg` and `laser/*.svg` (1/8 in acrylic) |
| CNC shop (Xometry / PCBWay) | `cnc/*.step` with `drawings/*.svg`: six moving jaws (303 SS), drum axle, two trunnion shafts, two Geneva hubs, drum front flange, drum rear plate, tower top plate, gearbox flange plate, and the 303 stainless drum core (pitch counterweight). 16 parts, one RFQ. |
| Your printer | `print/*.stl`, PETG or ASA, 4 walls, 40 % gyroid (31 r13 files, 42 pieces including six guide wedges, plus the r14 camera, hood and controller files; only the r14 files are in this folder's `print/`, the r13 ones are in the private CAD repo `r13/print/`) |
| Vendors | `bom_v5.csv` |

## SendCutSend cart
| Part | Qty | Spec | File (use the scs/ copy) | Quote 3 Dec (USD, total) |
|---|---|---|---|---|
| drum lamination, closed ring | 6 | 5052-H32 aluminium 0.250 in (163 x 163 mm) | `scs/drum_lamination_0.250in.dxf` | 158.64 |
| drum lamination, sight windows | 14 | 5052-H32 aluminium 0.250 in | `scs/drum_lamination_open_0.250in.dxf` | 399.00 (est.) |
| geneva wheel | 1 | 4130 steel 0.250 in,  laser cut | `scs/geneva_wheel_0.250in.dxf` | 40.45 |
| geneva locking disc | 1 | 4130 steel 0.250 in,  laser cut | `scs/geneva_locking_disc_0.250in.dxf` | 10.36 |
| geneva crank | 1 | 4130 steel 0.250 in,  laser cut | `scs/geneva_crank_0.250in.dxf` | 8.48 |
| cradle front plate | 1 | 6061-T6 aluminium 0.500 in (220 x 134 mm) | `scs/cradle_front_plate_0.500in.dxf` | 131.06 |
| cradle rear plate | 1 | 6061-T6 aluminium 0.500 in (220 x 134 mm) | `scs/cradle_rear_plate_0.500in.dxf` | 129.35 |
| base plate | 1 | 5052-H32 aluminium 0.250 in (520 x 848 mm) | `scs/base_plate_0.250in.dxf` | 259.58 |
| Y plate | 1 | 5052-H32 aluminium 0.250 in (400 x 160 mm) | `scs/Y_plate_0.250in.dxf` | 96.32 |
| X plate | 1 | 5052-H32 aluminium 0.250 in (200 x 270 mm) | `scs/X_plate_0.250in.dxf` | 88.62 |
| tower upright | 2 | 6061-T6 aluminium 0.313 in (154 x 505 mm) | `scs/tower_upright_0.313in.dxf` | 146.00 |
| tower cross plate | 1 | 5052-H32 aluminium 0.313 in (132 x 505 mm) | `scs/tower_cross_plate_0.313in.dxf` | 139.15 |
| Z carriage plate | 1 | 6061-T6 aluminium 0.250 in (104 x 100 mm) | `scs/Z_carriage_plate_0.250in.dxf` | 36.69 |
| cradle cheek | 2 | 6061-T6 aluminium 0.500 in (184 x 134 mm) | `scs/cradle_cheek_0.500in.dxf` | 117.04 |
| flattening carrier | 1 | 6061-T6 aluminium 0.500 in (262 x 110 mm) | `scs/flattening_carrier_0.500in.dxf` | 115.08 |
| yoke arm | 2 | 6061-T6 aluminium 0.500 in (241 x 184 mm) | `scs/yoke_arm_0.500in.dxf` | 147.80 |
| yoke beam | 1 | 6061-T6 aluminium 0.500 in (268 x 190 mm) | `scs/yoke_beam_0.500in.dxf` | 175.13 |
| X bearing retainer | 1 | 6061-T6 aluminium 0.080 in (36 x 24 mm) | `scs/X_bearing_retainer_0.080in.dxf` | 3.01 |
| Z bearing retainer | 1 | 6061-T6 aluminium 0.080 in (24 x 36 mm) | `scs/Z_bearing_retainer_0.080in.dxf` | 3.01 |
| bed plate | 1 | 5052-H32 aluminium 0.250 in (300 x 435 mm) | `scs/bed_plate_0.250in.dxf` | 139.04 |
| bridge leg | 2 | 6061-T6 aluminium 0.250 in (90 x 255 mm) | `scs/bridge_leg_0.250in.dxf` | 81.54 |
| bridge beam | 1 | 6061-T6 aluminium 0.500 in (293 x 121 mm) | `scs/bridge_beam_0.500in.dxf` | 115.00 |
| back tongue | 1 | 4130 steel 0.250 in (244 x 127 mm) | `scs/back_tongue_0.250in.dxf` | 45.38 |
| drum motor spacer | 1 | 6061-T6 aluminium 0.080 in,  laser cut | `scs/drum_motor_spacer_0.080in.dxf` | 3.72 |
| guide face | 6 | 304 stainless 0.060 in,  lasered (glued to the printed wedge; 6 different widths) | `scs/guide_face_0..5_0.060in.dxf` | 36 |

Plus `scs/stone_pan_304_0.048in.dxf` (304 stainless 0.048 in, four 90 degree bends, bend layer in the file, about $55 est.).

## Firmware
`firmware/` is Klipper for a Pi 4 (a Pi 5 also works) and a BTT Octopus V1.1: `printer.cfg` (r13), `macros.cfg`, `stinger_run.py` job runner, `poses.json`, `calibration.json`, plus `WIRING.md`. Checked here: the config parses, no pin is used twice, and `stinger_run.py --dry` runs the chamber and flatten sequences. Not checked: any real board (pins untested), the Klipper `[load_cell]` HX711 section needs a Klipper build from 2025 or later.

## Build guide
Use `BUILD_R14.md` (with `BUILD_r13_base.md`). Summary of the changes: (1) before assembly, spot and drill the 22 positions in `drill_table.csv` with the six jigs; (2) guide wedges are printed, with the lasered sheet face bonded on; (3) the drawers are the acrylic ones in `laser/`.
