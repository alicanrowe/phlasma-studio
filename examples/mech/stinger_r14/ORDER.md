# Stinger r15: what to order, from whom, in which order

# Checked in CAD on 2 Jan 2027, not built. Nothing ordered. Get live quotes and alican's yes before ordering.

Nothing has been bench tested. Most prices below are estimates or old quotes.

## Measure these on arrival, before you cut, drill or order what depends on them

| Measure first | Then release |
|---|---|
| The 20 drum discs, clamped in one stack | drum core (CNC), the two 5 mm rods, the six M6 rods |
| Rails: first hole from the end, spacing. Blocks: pattern and thread depth | base plate, Y plate, cross plate, Z carriage plate; tapping any rail hole |
| Lead screw nuts: flange, holes, barrel. Lead: 10 turns for 20 mm | Z nut block, `x_nut_block` print |
| Reducer: output threads and depth, bore, key, mass. Motor flange: M5 threads or plain holes | reducer flange plate (CNC), right yoke arm, the four motor screws |
| 6004, 6201 and 6002: outside diameter; inner corner of the 6002 | both yoke arms, cradle plates, trunnion drive shaft (CNC) |
| LMK8UU: hole pattern, 16.97 mm square | X plate |
| Load cell: hole pattern, which end is M4 | Z tongue, Z nut block |
| Springs: free length 32.0, closed 8.3 or less | bed assembly |
| One spring plunger in a reamed 8 H7 test hole | reaming the six guide wedges |
| Your six chisels: width, thickness, length | guide faces, guide wedges, jaws (CNC). Last of all |
| Pumps, relay board, servo, AS5600 board, float switches, Y idler | the prints that hold them |

`MEASURE_ME.md` has the sizes and how far off each may be.

Before you order anything, run this. It must say that the package matches its CAD:

```
python3 examples/mech/stinger_r14/tools/make_package.py --cad <CAD folder> --check
```

**Money, as of 1 Jan 2027: $7,318.49** in 242 rows, without shipping, tax and duty. Most of it is not a firm price:

| Price is | USD | Meaning |
|---|---|---|
| est. | $3,761.80 | estimate, nobody has quoted it |
| listed | $813.71 | price read on the seller's page |
| quote | $2,075.45 | old quote, for an earlier shape: quote again |
| seen | $667.53 | price seen in a search result or on an earlier day, not confirmed |

| Supplier | USD |
|---|---|
| SendCutSend | $2,905.45 |
| CNC shop | $1,440.00 |
| Amazon | $718.40 |
| McMaster-Carr | $401.90 |
| Lie-Nielsen | $252.00 |
| Adafruit | $233.85 |
| Sharpening Supplies | $227.99 |
| 3DJake | $120.82 |
| STEPPERONLINE | $116.24 |
| any | $115.00 |
| Kamoer | $108.00 |
| Zoro | $91.44 |
| Lee Spring | $90.00 |
| TAP Plastics | $66.00 |
| Pololu | $65.90 |
| TRC Electronics | $64.09 |
| DigiKey | $60.98 |
| norelem USA | $45.50 |
| SMKW | $43.99 |
| hardware store | $41.00 |
| Speedy Metals | $40.44 |
| Misumi | $22.00 |
| PiShop | $17.25 |
| Clippard | $9.00 |
| VXB | $8.99 |
| eBay | $7.31 |
| SparkFun | $4.95 |
| with the servo | $0.00 |

## The order of ordering

**Wave 1. Things that decide sizes. Order, measure, then go on.** Rails and blocks, the lead screws with their nuts, the Y idler, the reducer, all five motors, the load cell, the bearings, LMK8UU, the spring plungers (one extra), springs, pumps, relay, the magnet and the cable chain. Ask for the six custom springs now: they take longest. Also the 20 drum discs (`scs/drum_lamination_0.250in.dxf` x 6 and `scs/drum_lamination_open_0.250in.dxf` x 14), because the drum core's length follows their stack. Measure everything in `MEASURE_ME.md`. If a size differs from the CAD, change the CAD and make the package again before wave 2.

**Wave 2. Plates.** The rest of `scs/`. Ask SendCutSend's order review about each file; a person has not looked at them yet.

**Wave 3. CNC.** Send `CNC_RFQ.md` for quotes now if you like: a quote costs nothing. Release the drum core only after the disc stack is measured, and the drive shaft and the reducer flange plate only after the 6002 and the reducer are. Release the six jaws last, after the chisel widths are settled.

**Wave 4. Electronics, water, screws, consumables.** No sizes depend on them, except the controller board stack.

**Last.** The six guide faces, guide wedges and jaws: they depend on your chisels.

**Print any time.** But print the parts that hold a bought part (`x_motor_bracket`, `x_nut_block`, `encoder_bracket`, `pump_stand`, `camera_housing`) after you have measured that part.

## Recommended, not required: a second e-stop at the front

The e-stop sits in the lid of the controller box, at the back. Someone who loads chisels stands at the front and has to reach over the machine. A second latching button at the front, its NC contact **in series** with the first one in the relay's coil wire, costs about $12 with 2 m of cable. It is not in the BOM total and not in the CAD.

## Out of stock on 1 Jan 2027

- Ohishi waterstone 1,000 grit, 8 x 3 x 1 in (Lie-Nielsen): page read 11 Dec 2026: $65, not available. The address did not open on 1 Jan 2027. Same size from Classic Hand Tools (UK): classichandtools.com/japanese-waterstones-toishi-ohishi/p853, stock per grit not confirmed
- Ohishi waterstone 3,000 grit (Lie-Nielsen): 'not available' on the page; price from 11 Dec 2026
- Ohishi waterstone 10,000 grit (Lie-Nielsen): 'not available' on the page; price from 11 Dec 2026
- AS5600 magnetic angle sensor + 6 x 2.5 mm diametric magnet (Adafruit): board 20.32 x 12.70 hole pattern; another AS5600 board does not fit the bracket
- Raspberry Pi HQ Camera 12 MP (IMX477), C-mount (DigiKey / SparkFun): SparkFun's page shows $63.75
- Raspberry Pi Zero 2 W (camera node on the bridge) (PiShop / Adafruit): out of stock at Adafruit too ($19.80). Buy the one WITHOUT a soldered header. Fallback: Pi 4 and the _pi4 box and lid in print/
- 74AHCT125 level shifter (Zero GPIO18 to the 5 V ring data) (Adafruit / DigiKey): DigiKey has the bare 74AHCT125 chip

- Lie-Nielsen has had no Ohishi stones since at least 11 Dec. The machine is drawn for 205 x 75 x 25 mm stones. Another brand in that size fits the pan, but the honing numbers are for Ohishi.

## SendCutSend: $2,905.45

36 files, 60 pieces. **The CAD says 6061-T6 for every aluminium plate.** Most of the quotes of 3 Dec were for 5052-H32 and for older shapes, so **every line needs a new quote**. Upload the files as they are (millimetres). Order no tapping and no countersinking there: `DRILL_AND_TAP.md` has it all, and the holes that are missing in the files are meant to be missing (`drill_table.csv`, 37 holes).

Anodising is optional. Their limit is 23 x 23 in, so the base plate does not fit.

| File | Qty | Material and size | Unit | Total | Price is |
|---|---|---|---|---|---|
| `scs/6004_retainer_0.080in.dxf` | 1 | 6004 retainer, 6061-T6 aluminium 0.080 in (63 x 63 mm) | $4.00 | $4.00 | no quote: estimate of 1 Jan 2027 |
| `scs/X_bearing_retainer_0.080in.dxf` | 1 | X bearing retainer, 6061-T6 aluminium 0.080 in (36 x 24 mm) | $3.01 | $3.01 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/X_plate_0.250in.dxf` | 1 | X plate, 6061-T6 aluminium 0.250 in (200 x 270 mm) | $88.62 | $88.62 | SendCutSend quote of 3 Dec 2026 for the r14 shape in 5052-H32; the CAD says 6061-T6 |
| `scs/Y_plate_0.250in.dxf` | 1 | Y plate, 6061-T6 aluminium 0.250 in (400 x 160 mm) | $96.32 | $96.32 | SendCutSend quote of 3 Dec 2026 for the r14 shape in 5052-H32; the CAD says 6061-T6 |
| `scs/Z_bearing_retainer_0.080in.dxf` | 1 | Z bearing retainer, 6061-T6 aluminium 0.080 in (24 x 36 mm) | $3.01 | $3.01 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/Z_carriage_plate_0.250in.dxf` | 1 | Z carriage plate, 6061-T6 aluminium 0.250 in (104 x 100 mm) | $36.69 | $36.69 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/Z_nut_block_0.313in.dxf` | 1 | Z nut block, 6061-T6 aluminium 0.313 in (116 x 44 mm) | $20.00 | $20.00 | no quote: estimate of 1 Jan 2027 |
| `scs/Z_tongue_0.500in.dxf` | 1 | Z tongue, 6061-T6 aluminium 0.500 in (30 x 52 mm) | $18.00 | $18.00 | no quote: estimate of 1 Jan 2027 |
| `scs/back_tongue_0.250in.dxf` | 1 | back tongue, 4130 steel 0.250 in (244 x 127 mm) | $45.38 | $45.38 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/base_plate_0.250in.dxf` | 1 | base plate, 6061-T6 aluminium 0.250 in (520 x 848 mm) | $259.58 | $259.58 | SendCutSend quote of 3 Dec 2026 for the r14 shape in 5052-H32; the CAD says 6061-T6 |
| `scs/bed_plate_0.250in.dxf` | 1 | bed plate, 6061-T6 aluminium 0.250 in (300 x 435 mm) | $139.04 | $139.04 | SendCutSend quote of 3 Dec 2026 for the r14 shape in 5052-H32; the CAD says 6061-T6 |
| `scs/bridge_beam_0.500in.dxf` | 1 | bridge beam, 6061-T6 aluminium 0.500 in (300 x 140 mm) | $130.00 | $130.00 | no quote: estimate of 1 Jan 2027 (the r14 shape, smaller, was estimated at $115) |
| `scs/bridge_leg_0.250in.dxf` | 2 | bridge leg, 6061-T6 aluminium 0.250 in (90 x 251 mm) | $40.77 | $81.54 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/cradle_cheek_0.500in.dxf` | 2 | cradle cheek, 6061-T6 aluminium 0.500 in (184 x 134 mm) | $58.52 | $117.04 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/cradle_front_plate_0.500in.dxf` | 1 | cradle front plate, 6061-T6 aluminium 0.500 in (220 x 134 mm) | $131.06 | $131.06 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/cradle_rear_plate_0.500in.dxf` | 1 | cradle rear plate, 6061-T6 aluminium 0.500 in (220 x 134 mm) | $129.35 | $129.35 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/drawer_rail_0.063in.dxf` | 4 | drawer rail, 5052-H32 aluminium, bent 0.063 in | $12.00 | $48.00 | no quote: estimate of 1 Jan 2027 |
| `scs/drum_lamination_0.250in.dxf` | 6 | drum lamination, 6061-T6 aluminium 0.250 in (163 x 163 mm) | $26.44 | $158.64 | SendCutSend quote of 3 Dec 2026 for the r14 shape in 5052-H32; the CAD says 6061-T6 |
| `scs/drum_lamination_open_0.250in.dxf` | 14 | drum lamination open, 6061-T6 aluminium 0.250 in (161 x 162 mm) | $28.50 | $399.00 | no quote: estimate of 1 Jan 2027 |
| `scs/drum_motor_spacer_0.080in.dxf` | 1 | drum motor spacer, 6061-T6 aluminium 0.080 in (37 x 37 mm) | $3.72 | $3.72 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/flattening_carrier_0.500in.dxf` | 1 | flattening carrier, 6061-T6 aluminium 0.500 in (262 x 110 mm) | $115.08 | $115.08 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/geneva_crank_0.250in.dxf` | 1 | geneva crank, 4130 steel 0.250 in (24 x 51 mm) | $8.48 | $8.48 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/geneva_locking_disc_0.250in.dxf` | 1 | geneva locking disc, 4130 steel 0.250 in (46 x 34 mm) | $10.36 | $10.36 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/geneva_wheel_0.250in.dxf` | 1 | geneva wheel, 4130 steel 0.250 in (110 x 103 mm) | $40.45 | $40.45 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/guide_face_0_0.060in.dxf` | 1 | guide face 0, 304 stainless 0.060 in (18 x 36 mm) | $6.00 | $6.00 | no quote: estimate of 1 Jan 2027 |
| `scs/guide_face_1_0.060in.dxf` | 1 | guide face 1, 304 stainless 0.060 in (21 x 36 mm) | $6.00 | $6.00 | no quote: estimate of 1 Jan 2027 |
| `scs/guide_face_2_0.060in.dxf` | 1 | guide face 2, 304 stainless 0.060 in (24 x 36 mm) | $6.00 | $6.00 | no quote: estimate of 1 Jan 2027 |
| `scs/guide_face_3_0.060in.dxf` | 1 | guide face 3, 304 stainless 0.060 in (27 x 36 mm) | $6.00 | $6.00 | no quote: estimate of 1 Jan 2027 |
| `scs/guide_face_4_0.060in.dxf` | 1 | guide face 4, 304 stainless 0.060 in (31 x 36 mm) | $6.00 | $6.00 | no quote: estimate of 1 Jan 2027 |
| `scs/guide_face_5_0.060in.dxf` | 1 | guide face 5, 304 stainless 0.060 in (37 x 36 mm) | $6.00 | $6.00 | no quote: estimate of 1 Jan 2027 |
| `scs/stone_pan_304_0.048in.dxf` | 1 | stone pan, 304 stainless, four 90 degree bends 0.048 in | $55.00 | $55.00 | no quote: estimate of 1 Jan 2027 |
| `scs/tower_cross_plate_0.313in.dxf` | 1 | tower cross plate, 6061-T6 aluminium 0.313 in (132 x 505 mm) | $139.15 | $139.15 | SendCutSend quote of 3 Dec 2026 for the r14 shape in 5052-H32; the CAD says 6061-T6 |
| `scs/tower_upright_0.313in.dxf` | 2 | tower upright, 6061-T6 aluminium 0.313 in (154 x 505 mm) | $73.00 | $146.00 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `scs/yoke_arm_left_0.500in.dxf` | 1 | yoke arm left, 6061-T6 aluminium 0.500 in (241 x 184 mm) | $73.90 | $73.90 | SendCutSend quote of 3 Dec 2026 for the r14 shape, the one shared arm file |
| `scs/yoke_arm_right_0.500in.dxf` | 1 | yoke arm right, 6061-T6 aluminium 0.500 in (241 x 184 mm) | $73.90 | $73.90 | SendCutSend quote of 3 Dec 2026 for the r14 shape, the one shared arm file |
| `scs/yoke_beam_0.500in.dxf` | 1 | yoke beam, 6061-T6 aluminium 0.500 in (268 x 190 mm) | $175.13 | $175.13 | SendCutSend quote of 3 Dec 2026 for the r14 shape |
| `finish` | 1 | Black anodise on the frame plates (optional; the base and uprights are over their 23 x 23 in limit) | $120.00 | $120.00 | optional. Anodise adds about 0.01 to 0.02 mm a side: mask or ream the bearing seats after |

## CNC shop: $1,440.00, all estimates

16 parts, one of each. See `CNC_RFQ.md`.

## Your own machines

- **Laser (xTool P3, CO2, acrylic only):** `laser/drawers_sheet1_305x610.svg` and `laser/drawers_sheet2_305x610.svg` from 1/8 in, `laser/camera_window_2.0mm_acrylic.dxf` from 2 mm, and the 8 drilling jigs: `Y_plate_0.250in_jig.svg`, `base_plate_0.250in_half2_jig.svg`, `bridge_beam_0.500in_jig.svg`, `cradle_cheek_0.500in_jig.svg`, `cradle_front_plate_0.500in_jig.svg`, `cradle_rear_plate_0.500in_jig.svg`, `tower_cross_plate_0.313in_jig.svg`, `yoke_arm_left_0.500in_jig.svg`.
- **Printer:** 54 pieces, 2.55 kg. 0.2 mm layers, 40 % gyroid. ASA where water lands, PETG elsewhere.

| File | Qty | Material | Face on the bed | Supports | Walls | Grams each | After printing |
|---|---|---|---|---|---|---|---|
| air_jet_block.stl | 1 | ASA or PETG | mirror of the rinse block | under the block | 5 | 33.7 | tap 1/8 NPT and 10-32; two M4 inserts |
| air_pump_cradle.stl | 1 | PETG | base down | none | 4 | 9.5 |  |
| camera_back_plate.stl | 1 | ASA or PETG | outside face down | none | 4 | 18.5 |  |
| camera_bezel.stl | 1 | ASA or PETG | front face down | none | 4 | 22.0 |  |
| camera_bracket.stl | 1 | ASA or PETG | beam face down; 8 x M4 inserts | none | 4 | 32.9 |  |
| camera_cover.stl | 1 | ASA or PETG | front face down | none | 4 | 13.8 |  |
| camera_focus_cover.stl | 1 | ASA or PETG | flat | none | 4 | 6.3 |  |
| camera_housing.stl | 1 | ASA or PETG | front flange | in the servo pocket if needed | 4 | 88.7 | 4 x M3 and 4 x M4 inserts are in the joint table; tap the 2.5 holes M3 |
| camera_node_box.stl | 1 | ASA or PETG | floor down; 4 x M3 inserts; board posts: 4 x 2.05 for M2.5 x 6, 2 x 1.6 for M2 x 6, the screws cut their own thread | none | 4 | 56.1 |  |
| camera_node_box_pi4.stl | 0 | ASA or PETG | alternate, only if the Zero 2 W cannot be bought | none | 4 | 83.3 |  |
| camera_node_lid.stl | 1 | ASA or PETG | top down | none | 4 | 26.0 |  |
| camera_node_lid_pi4.stl | 0 | ASA or PETG | alternate | none | 4 | 36.9 |  |
| camera_window_spacer.stl | 1 | ASA or PETG | holds the window on its lip, drops in behind it | none | 4 | 1.4 |  |
| centre_cap.stl | 1 | PETG or ASA | bottom (-Z) face | none | 4 | 136.9 |  |
| controller_box.stl | 1 | ASA or PETG | floor down; 180 x 220 x 69; 4 x M3 inserts in the corner posts, 2 x M3 self-tapping bosses for the hood; board posts: 12 x 2.5 for M3 x 8 and 4 x 2.05 for M2.5 x 8, the screws cut their own thread | none | 4 | 366.8 |  |
| controller_lid.stl | 1 | ASA or PETG | top down | none | 4 | 187.2 |  |
| controller_vent_hood.stl | 1 | ASA or PETG | top down | none | 4 | 15.9 |  |
| encoder_bracket.stl | 1 | PETG or ASA | bottom (-Z) face | under the sensor shelf if your printer needs it | 4 | 10.5 |  |
| float_switch_bracket.stl | 2 | PETG | wall side down; bonded in each drawer with epoxy | none | 4 | 5.3 |  |
| foot.stl | 4 | PETG or ASA | bottom (-Z) face | none | 4 | 34.8 | tap the 5.0 hole M6 |
| geneva_sensor_pad.stl | 1 | PETG or ASA | largest flat face, sensor pocket up | none | 4 | 0.5 |  |
| guide_wedge_0.stl | 1 | PETG or ASA | front (+Y) face, the one towards the stones' bridge, flat on the bed | only in the plunger's access hole | 4 | 128.0 | two short M4 inserts from the slot side; ream the plunger bore 8 H7; press the plunger in; bond the steel face last |
| guide_wedge_1.stl | 1 | PETG or ASA | front (+Y) face, the one towards the stones' bridge, flat on the bed | only in the plunger's access hole | 4 | 128.8 | two short M4 inserts from the slot side; ream the plunger bore 8 H7; press the plunger in; bond the steel face last |
| guide_wedge_2.stl | 1 | PETG or ASA | front (+Y) face, the one towards the stones' bridge, flat on the bed | only in the plunger's access hole | 4 | 129.3 | two short M4 inserts from the slot side; ream the plunger bore 8 H7; press the plunger in; bond the steel face last |
| guide_wedge_3.stl | 1 | PETG or ASA | front (+Y) face, the one towards the stones' bridge, flat on the bed | only in the plunger's access hole | 4 | 130.1 | two short M4 inserts from the slot side; ream the plunger bore 8 H7; press the plunger in; bond the steel face last |
| guide_wedge_4.stl | 1 | PETG or ASA | front (+Y) face, the one towards the stones' bridge, flat on the bed | only in the plunger's access hole | 4 | 130.8 | two short M4 inserts from the slot side; ream the plunger bore 8 H7; press the plunger in; bond the steel face last |
| guide_wedge_5.stl | 1 | PETG or ASA | front (+Y) face, the one towards the stones' bridge, flat on the bed | only in the plunger's access hole | 4 | 131.2 | two short M4 inserts from the slot side; ream the plunger bore 8 H7; press the plunger in; bond the steel face last |
| manifold_strap.stl | 2 | ASA or PETG | manifold-side flat face down, same file both sides; 2 x M4 inserts each | none | 4 | 18.9 |  |
| mist_manifold.stl | 1 | ASA or PETG | back face down, 5 walls; 208 long; tap 3 x 1/8 NPT and 1 x 10-32 | none; the water channel must stay clear | 5 | 70.1 | tap 3 x 1/8 NPT and 1 x 10-32; blow it through |
| projection_jig_38_10.stl | 1 | PETG | deck | none | 4 | 41.5 | check the 38.10 from stop to shoulders with calipers and file until it is right |
| pump_drip_hood.stl | 1 | ASA or PETG | roof down | none | 4 | 89.0 |  |
| pump_stand.stl | 2 | PETG | on the back of the upright plate | none | 4 | 29.3 |  |
| rinse_nozzle_block.stl | 1 | ASA or PETG | beam face down, support under the block; tap 1/8 NPT and 10-32; 2 x M4 inserts | under the block | 5 | 33.7 | tap 1/8 NPT and 10-32; two M4 inserts |
| stone_stop.stl | 6 | PETG or ASA | largest flat face | none | 4 | 3.8 |  |
| sump_drawer_pull.stl | 1 | PETG or ASA | the face that is glued to the drawer | none | 4 | 9.9 |  |
| water_drawer_pull.stl | 1 | PETG or ASA | the face that is glued to the drawer | none | 4 | 9.9 |  |
| x_motor_bracket.stl | 1 | PETG or ASA | large flat face that stands across X | none | 5 | 20.2 | tap the 3.3 holes M4 |
| x_motor_splash_guard.stl | 1 | ASA or PETG | standing on its feet | none | 4 | 9.9 |  |
| x_nut_block.stl | 1 | PETG or ASA | large flat face that stands across X | none | 5 | 18.0 | tap the 2.5 holes M3 |
| x_riser.stl | 4 | PETG or ASA | on its side | none | 4 | 37.7 | tap the 2.5 holes M3 |
| x_screw_end_block.stl | 1 | PETG or ASA | large flat face that stands across X, bearing seat up | none | 5 | 11.7 | tap M4 from below and M3 for the retainer |
| y_belt_clamp.stl | 1 | PETG or ASA | bottom (-Z) face | none | 5 | 14.1 | tap the 3.3 holes M4 |

## Shops, line by line

"listed" was read on the seller's page. "seen" comes from a search result or an earlier day. "est." is a guess. Screws are bought in tens with a few spare.

### Amazon: $718.40

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| MGN12H rail 500 mm + 2 blocks (Y) | 2 | 2 | $60.00 | $120.00 | est. | [MGN12H-500](https://vxb.com/products/mgn12h-500mm-linear-rail-guide-kit-with-carriage-b) | not read; A rail sold with one block needs a second block: you need two per rail. Long block (MGN12H, 45.4 mm), not MGN12C. Measure the hole pattern before you tap: first hole 12.5 mm from the end is ASSUMED. VXB lists $88.88 with ONE block (1 Jan 2027) |
| MGN12H rail 400 mm + 2 blocks (X) | 2 | 2 | $55.00 | $110.00 | est. | [MGN12H-400](https://vxb.com/products/400mm-linear-rail-with-carriage-block-for-diy-3d-p) | not read; A rail sold with one block needs a second block: you need two per rail. Long block (MGN12H, 45.4 mm), not MGN12C. Measure the hole pattern before you tap: first hole 12.5 mm from the end is ASSUMED |
| MGN12H rail 350 mm + 2 blocks (Z) | 2 | 2 | $50.00 | $100.00 | est. | MGN12H-350 | not read; A rail sold with one block needs a second block: you need two per rail. Long block (MGN12H, 45.4 mm), not MGN12C. Measure the hole pattern before you tap: first hole 12.5 mm from the end is ASSUMED |
| GT2 16T 5 mm motor pulley, 16T toothed idler with 5 mm bore (9 mm high), 6 mm belt 2 m (Y) | 1 | 1 | $15.00 | $15.00 | est. | GT2-6mm | buy a spare pulley. Measure the idler: 5 bore, 9 high is ASSUMED |
| Tr8x2 lead screw 400 mm with flanged plain bronze nut, cut to 375 mm (X) and 325 mm (Z) | 2 | 2 | $18.00 | $36.00 | est. | Tr8x2, single start | 2 mm LEAD (single start), not the common 8 mm. Nut: plain bronze ONLY, 22 flange, 4 x 3.5 holes on a 16 circle. A PTFE-lined nut lets the head run down when the power is off |
| Flexible coupler 5 to 8 mm, 19 dia x 25 long | 2 | 2 | $4.00 | $8.00 | est. | D19L25 5-8 |  |
| LMK8UU square flange linear bearing 8 x 15 x 24 | 4 | 4 | $3.50 | $14.00 | est. | [LMK8UU](https://www.tuli.si/media/custom/upload/LMK-UU-Linear-Bearings.pdf) | not read; 25 x 25 flange, 4 x 3.4 holes, 16.97 mm square (on a 24 mm circle): check before drilling the X plate |
| Straight bar load cell 50 kg, 80 x 12.7 x 12.7, 2 x M4 and 2 x M5 (TAL220 pattern) | 1 | 1 | $14.00 | $14.00 | est. | [TAL220-50KG](https://cdn.sparkfun.com/datasheets/Sensors/ForceFlex/TAL220M4M5Update.pdf) | not read; SparkFun only sells the 10 kg one ($12.95), which is too weak: about 24 kg hangs on it. Check which end has the M4 holes |
| Countersunk neodymium magnet 8 x 3 with M3 hole, south face to the sensor | 1 | 2 (buy 2) | $1.00 | $2.00 | est. | 8x3 csk M3 |  |
| Vertical reed type, M10 stem with nut, closed while all is well: float switches | 2 | 2 | $4.00 | $8.00 | est. | vertical float switch | stem 36 mm or less under the shelf, float 17 mm or less: sizes ASSUMED, measure on arrival. Check with a meter; most can be turned over to change open to closed |
| 24 V coil 30 A relay module, 66 x 40 board, 4 holes (the e-stop contactor) | 1 | 1 | $8.00 | $8.00 | est. | SLA-24VDC-SL-C module | hole pattern 59 x 33 was read off a photo: measure on arrival |
| 22 mm latching e-stop, 1 NC | 1 | 1 | $8.00 | $8.00 | est. | XB2-BS542 class |  |
| M20 cable gland with multi-hole insert (4 x 4 to 5 mm) | 5 | 5 | $3.00 | $15.00 | est. | M20 multi-hole, IP67 |  |
| 3-pole IP68 inline connector + fused, switched mains cord, 3.15 A slow-blow | 1 | 1 | $16.00 | $16.00 | est. | inline IP68 3P |  |
| Inline blade fuse holder + 2 A fuse (Pi regulator feed, camera node feed) | 2 | 2 | $3.00 | $6.00 | est. | inline ATO + 2 A |  |
| 2-core 24 AWG cable, 8 m (end stops, floats, fan) | 1 | 1 | $8.00 | $8.00 | est. | 2 x 24 AWG |  |
| 2-core 20 AWG cable, 1 m (Pi regulator feed) | 1 | 1 | $2.00 | $2.00 | est. | 2 x 20 AWG |  |
| 2-core 22 AWG cable, 6 m (pumps, camera node 24 V) | 1 | 1 | $7.00 | $7.00 | est. | 2 x 22 AWG |  |
| 4-core 22 AWG shielded motor cable, 5 m (X, Y, Z, drum) | 1 | 1 | $14.00 | $14.00 | est. | 4 x 22 AWG shielded |  |
| 4-core 20 AWG shielded motor cable, 1.5 m (pitch) | 1 | 1 | $6.00 | $6.00 | est. | 4 x 20 AWG shielded |  |
| 2-core 14 AWG cable, 1.5 m (supply to relay to Octopus, motor and logic inputs) | 1 | 1 | $4.00 | $4.00 | est. | 2 x 14 AWG |  |
| 3-core 26 AWG cable, 2 m (hall sensor, servo, ring) | 1 | 1 | $4.00 | $4.00 | est. | 3 x 26 AWG |  |
| Ferrules, JST-XH 4-pin and 2-pin plugs, ring terminals, heat-shrink | 1 | 1 | $15.00 | $15.00 | est. | crimp kit |  |
| 10 x 15 cable chain, 1 m, with end brackets | 1 | 1 | $12.00 | $12.00 | est. | 10x15 cable chain 1 m | both end pieces are drilled 2.5 and tapped M3, with the brackets as guides |
| USB-A to USB-C cable 0.5 m, data, USB-C plug body 27 mm or shorter (Pi to Octopus) | 1 | 1 | $6.00 | $6.00 | est. | USB A-C short plug | a longer plug meets the wall of the controller box |
| 40 x 40 x 10 mm 24 V fan for the stepper drivers | 1 | 1 | $6.00 | $6.00 | est. | 4010 24 V |  |
| Shielded 4-core cable 1 m (HX711 to J43) | 1 | 1 | $6.00 | $6.00 | est. | 4 x 24 AWG shielded |  |
| Shielded twisted pair 1.5 m (AS5600 to the Pi) | 1 | 1 | $6.00 | $6.00 | est. | 2 x 2 x 24 AWG shielded |  |
| 24 V mini diaphragm air pump (edge dry) | 1 | 1 | $14.00 | $14.00 | est. | 24 V air pump | the cradle is drawn for the can size in the CAD: measure |
| Brass flat-fan nozzle 1/8 NPT male, about 1 mm orifice | 5 | 5 | $4.00 | $20.00 | est. | 1/8 NPT flat fan | 3 mist, 1 rinse, 1 air |
| Barb joiner, straight, for 2 mm bore tube (pump tube to suction line) | 2 | 10 (1 pack of 10) | $0.50 | $5.00 | est. | 2 mm barb joiner |  |
| silicone tube 2 x 4 mm, 10 m (mist, rinse, air, suction) | 1 | 1 | $12.00 | $12.00 | est. | 2 x 4 mm |  |
| Barb reducer 4 to 2 mm, with 0.1 m silicone tube 4 x 6 mm (air pump nipple to 2 x 4 tube) | 1 | 1 | $6.00 | $6.00 | est. | 4 to 2 mm | measure the nipple of the pump bought |
| Silicone tube 5 x 8 mm, 0.8 m (pan drain) | 1 | 1 | $4.00 | $4.00 | est. | 5 x 8 mm |  |
| P-clip for 8 mm tube, nylon, 3.4 hole | 2 | 10 (1 pack of 10) | $0.30 | $3.00 | est. | P-clip 8 mm |  |
| Rubber bumper 20.6 x 20.6 x 7.6, 3M SJ5023 (under the printed feet) | 4 | 4 | $0.60 | $2.40 | est. | SJ5023 |  |
| Felt 8 mm (camellia wipe, 34 x 40) and 2 to 3 mm EPDM sheet (three stone pads, 68 x 195) | 1 | 1 | $12.00 | $12.00 | est. | felt + EPDM | the CAD draws the pads 2.0 thick and 3 mm is the sheet named in the build notes: stone height is measured afterwards either way, but the same for all three |
| 3M VHB 5952 tape, 1 in wide (DMT plates, oil pad on the back tongue, drawer pulls) | 1 | 1 | $12.00 | $12.00 | est. | 5952 |  |
| Loctite 638 retaining compound, 10 ml (6004 x 2, 6201, 6002, crank pin) | 1 | 1 | $20.00 | $20.00 | est. | 638 |  |
| Loctite 243, 10 ml (metal threads) | 1 | 1 | $15.00 | $15.00 | est. | 243 | RS UK GBP 12.10, element14 AU 25.26 (1 Jan 2027) |
| Slow two-part epoxy, Devcon 2 Ton clear (guide faces, encoder magnet, Hall sensor, float switch brackets) | 1 | 1 | $9.00 | $9.00 | est. | Devcon 2 Ton |  |
| Feeler gauge set 0.05 to 1.00 mm | 1 | 1 | $8.00 | $8.00 | est. | feeler gauges | safety link gaps, Geneva gap. 1.5 mm: lay 1.00 and 0.50 together |

### Lie-Nielsen: $252.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Ohishi waterstone 1,000 grit, 8 x 3 x 1 in | 1 | 1 | $65.00 | $65.00 | seen 2026-12-11 | [2-OHISHI-1000](https://www.lie-nielsen.com/products/blade-sharpening-ohishi-waterstones-) | OUT OF STOCK; page read 11 Dec 2026: $65, not available. The address did not open on 1 Jan 2027. Same size from Classic Hand Tools (UK): classichandtools.com/japanese-waterstones-toishi-ohishi/p853, stock per grit not confirmed |
| Ohishi waterstone 3,000 grit | 1 | 1 | $60.00 | $60.00 | listed 2027-01-01 | [2-OHISHI-3000](https://www.lie-nielsen.com/products/2-ohishi-3000-ohishi-waterstone-1000) | OUT OF STOCK; 'not available' on the page; price from 11 Dec 2026 |
| Ohishi waterstone 10,000 grit | 1 | 1 | $115.00 | $115.00 | listed 2027-01-01 | [2-OHISHI-10000](https://www.lie-nielsen.com/products/2-ohishi-10000-ohishi-waterstone-1000) | OUT OF STOCK; 'not available' on the page; price from 11 Dec 2026 |
| Camellia oil 4 oz (for the felt wipe) | 1 | 1 | $12.00 | $12.00 | est. | camellia oil |  |

### Adafruit: $233.85

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| AS5600 magnetic angle sensor + 6 x 2.5 mm diametric magnet | 1 | 1 | $5.95 | $5.95 | listed 2027-01-01 | [6357](https://www.adafruit.com/product/6357) | OUT OF STOCK; board 20.32 x 12.70 hole pattern; another AS5600 board does not fit the bracket |
| 16 mm 10 MP telephoto lens for the HQ camera (f/1.4 to 16) | 1 | 1 | $77.50 | $77.50 | listed 2027-01-01 | [4562](https://www.adafruit.com/product/4562) | 56 in stock |
| Camera cable for Pi Zero, 22 to 15 pin, 300 mm | 1 | 1 | $6.00 | $6.00 | est. | FPC 22-15 300 mm |  |
| NeoPixel Ring 24 x 5050, OD 66 mm, ID 52 mm (ring light) | 1 | 1 | $16.95 | $16.95 | listed 2027-01-01 | [1586](https://www.adafruit.com/product/1586) | in stock |
| Micro servo SG90 class for the camera cover, with horn and its two horn screws | 1 | 1 | $5.95 | $5.95 | listed 2027-01-01 | [169 (SG92R)](https://www.adafruit.com/product/169) | in stock; the CAD is drawn for an SG90: same class, measure the ears |
| 74AHCT125 level shifter (Zero GPIO18 to the 5 V ring data) | 1 | 1 | $1.50 | $1.50 | listed 2027-01-01 | [1787](https://www.adafruit.com/product/1787) | OUT OF STOCK; DigiKey has the bare 74AHCT125 chip |
| Raspberry Pi 4 Model B, 4 GB (Klipper host) | 1 | 1 | $120.00 | $120.00 | listed 2027-01-01 | [4296](https://www.adafruit.com/product/4296) | in stock; PiShop's $100 one is out of stock since 12 Dec |

### Sharpening Supplies: $227.99

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| DMT Dia-Flat Plus lapping plate 10 x 4 in, 120 micron (flattens the stones, on the back of the cradle) | 1 | 1 | $227.99 | $227.99 | seen 2027-01-01 | [DIAFLAT-PLUS](https://www.sharpeningsupplies.com/products/dmt-dia-flat-plus-lapping-plate) | in stock (search result); the page itself refused the reader on 1 Jan 2027 |

### 3DJake: $120.82

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| BIGTREETECH Octopus V1.1 (STM32F446, 8 driver slots) | 1 | 1 | $58.21 | $58.21 | listed 2027-01-01 | [Octopus V1.1](https://www.3djake.com/bigtreetech/octopus) | 2 left, without VAT and shipping |
| TMC2209 driver modules with heatsink (X, Y, Geneva) | 3 | 3 | $6.17 | $18.51 | listed 2027-01-01 | [TMC2209 V1.3](https://www.3djake.com/bigtreetech/stepper-motor-driver) | back on 11 Jan 2027 |
| BIGTREETECH TMC5160T Pro V1.0 plug-in driver with heatsink (Z and pitch) | 2 | 2 | $22.05 | $44.10 | listed 2027-01-01 | [TMC5160T Pro V1.0](https://www.3djake.com/bigtreetech/stepper-motor-driver) | in stock; BIQU lists $18.99 |

### STEPPERONLINE: $116.24

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| NMRVS30 40:1 worm reducer, 17 N m, 14 mm hollow bore, NEMA 23 input | 1 | 1 | $34.02 | $34.02 | listed 2027-01-01 | [NMRVS30-G40-D11](https://www.omc-stepperonline.com/40-1-worm-gearbox-nmrv30-worm-gear-speed-reducer-11mm-input-shaft-diameter-nmrvs30-g40-d11) | in stock; weigh it on arrival: 1.2 kg assumed |
| Input sleeve 11 to 6.35 mm (goes in the reducer's input) | 1 | 1 | $3.79 | $3.79 | seen 2026-11-26 | [RV30-K11-D6.35](https://www.omc-stepperonline.com/40-1-worm-gearbox-nmrv30-worm-gear-speed-reducer-11mm-input-shaft-diameter-nmrvs30-g40-d11) | not read; price of 26 Nov 2026, sold beside the reducer |
| NEMA 23 stepper 1.9 N m, 2.8 A, 76.5 mm, 6.35 mm D shaft (tilt) | 1 | 1 | $18.26 | $18.26 | listed 2027-01-01 | [23HS30-2804S](https://www.omc-stepperonline.com/nema-23-bipolar-1-8deg-1-9nm-269oz-in-2-8a-3-2v-57x57x76mm-4-wires-23hs30-2804s) | in stock; weigh it on arrival: 1.2 kg assumed |
| NEMA 17 stepper 59 N cm, 2 A, 48 mm (Y stroke) | 1 | 1 | $9.62 | $9.62 | listed 2027-01-01 | [17HS19-2004S1](https://www.omc-stepperonline.com/nema-17-bipolar-59ncm-84oz-in-2a-42x48mm-4-wires-w-1m-cable-connector-17hs19-2004s1) | in stock |
| NEMA 17 stepper 59 N cm, 48 mm, 5 mm shaft (X shift) | 1 | 1 | $9.62 | $9.62 | listed 2027-01-01 | [17HS19-2004S1](https://www.omc-stepperonline.com/nema-17-bipolar-59ncm-84oz-in-2a-42x48mm-4-wires-w-1m-cable-connector-17hs19-2004s1) | in stock |
| Z motor: NEMA 17 stepper 65 to 76 N cm (two maker's sheets), 2.1 A, 42 x 42 x 60 mm, 5 mm D shaft x 24 long | 1 | 1 | $13.24 | $13.24 | listed 2027-01-01 | [17HS24-2104S](https://www.omc-stepperonline.com/nema-17-bipolar-1-8deg-65ncm-92oz-in-2-1a-3-36v-42x42x60mm-4-wires-17hs24-2104s) | in stock; 500 mm leads without a plug: extend to 1.05 m. 12 mm longer than the motor before it |
| Geared NEMA17, 5.18:1 planetary, 17HS15-1684S-PG5 (drum indexing) | 1 | 1 | $27.69 | $27.69 | listed 2027-01-01 | [17HS15-1684S-PG5](https://www.omc-stepperonline.com/nema-17-stepper-motor-bipolar-l-38mm-w-gear-ratio-5-1-planetary-gearbox-17hs15-1684s-pg5) | in stock |

### Kamoer: $108.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Peristaltic pump 24 V DC, 300 to 400 ml/min (stone spray, edge rinse) | 2 | 2 | $54.00 | $108.00 | seen 2027-01-01 | [KPHM400, 24 V, DC brush motor](https://www.ebay.com/itm/397732221758) | not read; NOT the -ST stepper version: HE0 and HE1 only switch 24 V. Flange hole spacing 62 is ASSUMED |

### Zoro: $91.44

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Set collar DIN 705 A 8 mm, 16 OD x 8 (screw ends) | 4 | 4 | $5.69 | $22.76 | seen 2026-12-02 | [705-8-E-NI](https://www.zoro.com/jw-winco-set-screw-shaft-collars-705-8-e-ni/i/G122731988/) | not read |
| 3M VHB adhesive transfer tape F9473PC, 0.26 mm, 1 in wide (pan to bed plate) | 1 | 2 (1 pack of 2) | $29.45 | $58.90 | seen 2027-01-01 | [F9473PC, 5 yd](https://www.zoro.com/3m-transfertape-transparent-5ydl-1inw-pk2-3m-f9473pc/i/G5742974) | not read; sold as a pack of two at $29.45 each, 1 in x 5 yd |
| 6004-2RS bearing 20 x 42 x 12 | 2 | 2 | $4.89 | $9.78 | seen 2026-12-02 | [6004-2RS](https://www.zoro.com/tritan-radial-ball-bearing-ps-20mm-6004-2rs-6004-2rsc3-prx/i/G0072740) | not read |

### Lee Spring: $90.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Compression spring, custom: free length 32.0 mm, 1.6 N/mm, ID 8.5 or more (over an 8 mm rod), OD 13 or less, solid height 8.3 mm or less, works down to 8.5 mm (bed 4, tongue 2) | 6 | 6 | $15.00 | $90.00 | est. | [custom, by this specification](https://www.mwcomponents.com/shop/s-1467cs) | No catalogue part found on 2 Jan 2027. The nearest, Century S-1467CS in the link, fits in size (OD 11.1, ID 9.02, free 31.75, 1.75 N/mm, solid 7.87), but its maker allows 14.2 mm of travel; this machine uses 16 mm at rest and 23.5 mm at most. Do not buy it. Example to give the maker: 1.1 mm music wire, OD 13, about 5.4 active and 7.4 total coils, ends closed and ground, solid 8.1. That is about 970 MPa at full travel, high for music wire: ask the maker to confirm it. Small-lot price is a guess. Measure the free length of all six |

### TAP Plastics: $66.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Clear acrylic 1/8 in, 12 x 24 in (two drawers) | 2 | 2 | $13.00 | $26.00 | est. | acrylic 12x24x1/8 | measure it: 3.175 thick |
| Clear or scrap acrylic 1/8 in for the spotting jigs, 24 x 48 in | 1 | 1 | $30.00 | $30.00 | est. | acrylic 24x48x1/8 |  |
| Acrylic cement (drawers) | 1 | 1 | $10.00 | $10.00 | est. | Weld-On 4 |  |

### Pololu: $65.90

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| 24 V to 5 V regulator for the camera node | 1 | 1 | $32.95 | $32.95 | listed 2027-01-01 | [2851 D24V50F5](https://www.pololu.com/product/2851) | rationed, backorders allowed |
| 24 V to 5 V 5 A regulator for the Pi 4 | 1 | 1 | $32.95 | $32.95 | listed 2027-01-01 | [2851 D24V50F5](https://www.pololu.com/product/2851) | rationed, backorders allowed |

### TRC Electronics: $64.09

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Mean Well HLG-185H-24A supply, 24 V 7.8 A, IP65 (228 x 68 x 38.8, the same case as the HLG-150H that the CAD draws) | 1 | 1 | $64.09 | $64.09 | seen 2027-01-01 | [HLG-185H-24A](https://www.trcelectronics.com/products/mean-well-hlg-185h-24a) | in stock (762, search result) |

### DigiKey: $60.98

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Hall switch, unipolar, open drain (Geneva home) | 1 | 2 (buy 2) | $1.74 | $3.48 | seen 2026-12-11 | [A1104LUA-T](https://www.digikey.com/en/products/detail/allegro-microsystems/A1104LUA-T/1005919) | in stock on 11 Dec 2026 |
| Omron SS-5GL limit switch, hinge lever (X, Y, Z; wired normally closed) | 3 | 3 | $2.50 | $7.50 | est. | [SS-5GL](https://docs.rs-online.com/8670/0900766b80356235.pdf) | not read |
| Raspberry Pi HQ Camera 12 MP (IMX477), C-mount | 1 | 1 | $50.00 | $50.00 | seen 2027-01-01 | [SC0261 / SEN-16760](https://www.digikey.com/en/products/detail/raspberry-pi/SC0261/12339164) | DigiKey 989 (search result); OUT OF STOCK at Adafruit and PiShop; SparkFun's page shows $63.75 |

### norelem USA: $45.50

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Spring plunger, smooth press-in, stroke 6.5 mm, 10.7 N extended, 17 N pushed in, 8 H7 bore | 6 | 7 (6 + 1 to try) | $6.50 | $45.50 | listed 2027-01-01 | [03077-08](https://www.norelemusa.com/en-us/Product-Overview/Flexible-standard-component-system/03000/Spring-plungers/Spring-plungers-smooth-version/Spring-plunger-Smooth-version-stainless-steel/p/03077-08) | in stock; try one in a reamed test hole before you ream all six |

### SMKW: $43.99

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| DMT Dia-Sharp 6 x 2 in extra-extra fine (backs, on the bridge tongue) | 1 | 1 | $43.99 | $43.99 | listed 2027-01-01 | [D6EE](https://smkw.com/dmt-6-in-dia-sharpr-bench-stone-extra-extra-fine) | in stock |

### Hardware store: $41.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Neutral-cure silicone sealant (four pan corners) | 1 | 1 | $8.00 | $8.00 | est. | neutral cure |  |
| 1 x 1 x 1/8 in 6061 angle, 16 mm long (chain bracket) | 1 | 1 | $2.00 | $2.00 | est. | 1x1x1/8 angle |  |
| Cable tie 4.8 mm (air pump to cradle) and small ties | 1 | 1 | $4.00 | $4.00 | est. | pack |  |
| Isopropyl alcohol, lint-free wipes (every bond) | 1 | 1 | $8.00 | $8.00 | est. | IPA 99 % |  |
| 240 grit paper, one sheet (scuffing before glue) | 1 | 1 | $1.00 | $1.00 | est. | 240 paper |  |
| PTFE thread tape, 1/2 in roll (nozzles) | 1 | 1 | $2.00 | $2.00 | est. | PTFE tape | for the pipe threads only |
| Lapping film or 600 / 1000 wet paper on glass (crank, disc rim, jaw faces) | 1 | 1 | $6.00 | $6.00 | est. | wet paper |  |
| ISO 32 machine oil (lead screws) and lithium grease (rails) | 1 | 1 | $10.00 | $10.00 | est. | ISO 32 oil, lithium grease | no PTFE oil, grease or spray on the Z screw: the head could run down without power |

### Speedy Metals: $40.44

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| 6061-T6 angle 1-1/2 x 1-1/2 x 1/4 in, 768 mm long (base edge stiffeners) | 2 | 2 | $20.22 | $40.44 | seen 2027-01-01 | [1.5 x 1.5 x 0.25, one 72 in length cuts both](https://speedymetals.com/p-2196-1-12-x-1-12-angle-6061-t6-aluminum-extruded.aspx) | not read; 72 in length $40.44, without shipping |

### Misumi: $22.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| 8 mm h6 rod 56 mm, one end tapped M4 x 14 deep (bed) | 4 | 4 | $4.00 | $16.00 | est. | stock/bed_rod.step |  |
| 8 mm rod for the back tongue: 49.3 long, one end tapped M4 x 12 deep | 2 | 2 | $3.00 | $6.00 | est. | stock/holder_rod.step |  |

### PiShop: $17.25

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Raspberry Pi Zero 2 W (camera node on the bridge) | 1 | 1 | $17.25 | $17.25 | listed 2027-01-01 | [SC1146](https://www.pishop.us/product/raspberry-pi-zero-2-w/) | OUT OF STOCK; out of stock at Adafruit too ($19.80). Buy the one WITHOUT a soldered header. Fallback: Pi 4 and the _pi4 box and lid in print/ |

### Clippard: $9.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| 10-32 UNF x 3/32 in ID hose barb, brass or nickel, with gasket | 9 | 10 (1 pack of 10) | $0.90 | $9.00 | est. | 11752 class | 6 in the left leg, 1 manifold, 2 jets |

### VXB: $8.99

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| 6201-2RS bearing 12 x 32 x 10 (left trunnion) | 1 | 1 | $5.99 | $5.99 | seen 2026-12-02 | [6201-2RS](https://vxb.com/) | not read; price of 2 Dec 2026 |
| 608-2RS bearing (screw thrust ends) | 2 | 2 | $1.50 | $3.00 | est. | 608-2RS |  |

### eBay: $7.31

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| 6002-2RS bearing 15 x 32 x 9 (right trunnion) | 1 | 1 | $7.31 | $7.31 | seen 2027-01-01 | [6002-2RS](https://www.ebay.com/itm/315636697930) | not read; Zoro has a General brand one at $13.39 |

### SparkFun: $4.95

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| HX711 load cell amplifier board, 4 corner holes | 1 | 1 | $4.95 | $4.95 | listed 2027-01-01 | [SEN-13879](https://www.sparkfun.com/sparkfun-load-cell-amplifier-hx711.html) | backorder (page shows it; not certain) |

### with the servo: $0.00

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| M1.2 horn screws, self-tapping (come in the servo's bag) | 2 | 0 | $0.00 | $0.00 | est. | in the bag | nothing to order |

### McMaster-Carr or any: $428.90

| Item | Need | Order | Unit | Total | Price is | Part, link | Note |
|---|---|---|---|---|---|---|---|
| Parallel key DIN 6885 A 5 x 5 x 40 (reducer), stainless | 1 | 1 | $3.00 | $3.00 | est. | DIN 6885 A 5x5x40 |  |
| Shim washer DIN 988 8 x 14 x 1 | 4 | 10 (1 pack of 10) | $0.30 | $3.00 | est. | DIN 988 8x14x1 |  |
| Aluminium spacer 6 OD x 3.4 ID x 50 (Z motor) | 4 | 4 | $1.20 | $4.80 | est. | M3 clearance, 50 long |  |
| 8 mm shaft collar, clamp type, 16 OD (top stops) | 6 | 6 | $4.00 | $24.00 | est. | 8 mm clamp collar |  |
| Clamp collar 20 bore, 32 OD, stainless, 10 wide at most | 1 | 1 | $12.00 | $12.00 | est. | 20 mm one-piece clamp collar | width 10 in the CAD: a wider one does not fit |
| Circlip DIN 471 20 x 1.2 stainless | 1 | 2 (buy 2) | $0.50 | $1.00 | est. | DIN 471-20 |  |
| Shim ring DIN 988 20 x 28 x 1 | 1 | 2 (buy 2) | $0.50 | $1.00 | est. | DIN 988 20x28x1 |  |
| O-ring 32 x 1.5 NBR (core to front flange) | 1 | 2 (buy 2) | $0.50 | $1.00 | est. | 32x1.5 |  |
| 5 mm h6 stainless rod, cut to stack + 10 (137) | 2 | 2 | $4.00 | $8.00 | est. | 5 h6 x 150 | cut only after the disc stack is measured |
| M6 threaded rod stainless, cut to 151 | 6 | 6 | $1.60 | $9.60 | est. | M6 x 1 | one 1 m length makes six; cut after the disc stack is measured |
| M6 hex nut stainless ISO 4032 (tie rods) | 6 | 6 | $0.15 | $0.90 | est. | ISO 4032 M6 |  |
| M6 washer ISO 7093 6.4 x 18 x 1.6 stainless | 6 | 6 | $0.15 | $0.90 | est. | ISO 7093 M6 |  |
| Dowel ISO 8734 8 x 12 m6 (Geneva crank pin) | 1 | 2 (buy 2) | $1.00 | $2.00 | est. | ISO 8734 8x12 |  |
| M5 washer 5.3 x 10 x 1.0 (Geneva shim) | 1 | 10 (buy 10 and pick one that measures 1.0 +-0.1) | $0.05 | $0.50 | est. | DIN 125 M5 |  |
| Aluminium spacer M4 clearance, 10 OD x 8 long (load cell to Z nut block) | 2 | 2 | $0.80 | $1.60 | est. | M4 x 8 spacer |  |
| 32 GB microSD card, class A1 (one for each Pi) | 2 | 2 | $9.00 | $18.00 | est. | microSD 32 GB A1 |  |
| Small microSD card, 32 GB or less, FAT32 (flashes the Octopus) | 1 | 1 | $6.00 | $6.00 | est. | microSD, 8 to 32 GB | only needed once. If a larger card is all you find, make one FAT32 partition on it |
| 2.54 mm jumper caps for the driver sockets: 4 each at MOTOR2_1 and MOTOR3 (SPI), 1 each at MOTOR0, 1, 4 (UART) | 11 | 11 | $0.00 | $0.00 | est. | 2.54 mm jumper | count them in the Octopus bag before you buy more |
| Acrylic disc 66.8 dia x 2 mm (splash window; laser cut) | 1 | 1 | $3.00 | $3.00 | est. | clear acrylic 2 mm |  |
| Aluminium spacer 10 OD x 4.5 ID x 8 (under the controller box) | 4 | 4 | $0.60 | $2.40 | est. | M4 x 8 spacer |  |
| M3 x 50 socket head stainless (drum drive through Geneva wheel and hub) | 3 | 3 | $0.30 | $0.90 | est. | A2 stainless |  |
| M3 washer 3.2 x 7 x 0.5 (under the drum drive screws) | 3 | 3 | $0.30 | $0.90 | est. | A2 stainless |  |
| M2.5 x 16 socket head (crank and locking disc to driver hub) | 2 | 2 | $0.30 | $0.60 | est. | A2 stainless |  |
| M3 x 6 grub screw (driver hub onto the motor shaft flat) | 1 | 1 | $0.30 | $0.30 | est. | A2 stainless |  |
| M5 x 8 set screw flat or cup point (Geneva hub) | 2 | 2 | $0.30 | $0.60 | est. | A2 stainless |  |
| M5 x 12 socket head (trunnion shaft flanges to cheeks) | 8 | 8 | $0.30 | $2.40 | est. | A2 stainless |  |
| M4 x 65 socket head stainless (guide dock screws) | 12 | 12 | $0.30 | $3.60 | est. | A2 stainless | 6 mm of thread in the flange |
| M4 x 10 low head DIN 7984 (jaw screws) | 12 | 12 | $0.30 | $3.60 | est. | A2 stainless | low head: an ISO 4762 head is too tall here |
| Short M4 heat-set insert, 4.0 mm long, for a 5.6 hole (jaw screws, in the guide wedges), e.g. CNC Kitchen M4 short | 12 | 12 | $0.30 | $3.60 | est. | brass | not drawn in the CAD. The long 8.1 mm M4 insert does not fit here |
| M6 x 50 socket head stainless (centre cap) | 1 | 1 | $0.30 | $0.30 | est. | A2 stainless |  |
| M3 x 10 socket head (6004 retainer) | 3 | 3 | $0.30 | $0.90 | est. | A2 stainless |  |
| M3 x 10 button head (sensor pad) | 1 | 1 | $0.30 | $0.30 | est. | A2 stainless |  |
| M3 x 6 countersunk (home magnet) | 1 | 1 | $0.30 | $0.30 | est. | A2 stainless | the magnet must be the kind with an M3 countersink |
| M3 x 18 socket head (drum motor: front plate and spacer into the gearbox) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M6 x 12 socket head (flange plate to gearbox) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless | thread depth 11 assumed from the Motovario sheet: check on arrival |
| M5 x 16 socket head (yoke arm into flange plate) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M2.5 x 8 pan or cap screw (AS5600 board) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M2.5 x 8 (HQ camera 4 + Pi 4 4) | 8 | 8 | $0.30 | $2.40 | est. | A2 stainless |  |
| M2.5 x 6 (Pi Zero) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M2 x 6 (regulators) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M2 x 6 pan head (SG90 servo ears) | 2 | 2 | $0.30 | $0.60 | est. | A2 stainless | 1.6 pilot in the print |
| M3 x 8 socket head (X motor) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M3 x 8 socket head (screw bearing retainers, X and Z) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M3 x 8 socket head (Octopus 4, relay 4, HX711 4) | 12 | 12 | $0.30 | $3.60 | est. | A2 stainless |  |
| M3 x 10 socket head (Y motor) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M3 x 60 socket head (Z motor) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M3 x 16 socket head (fan) + M3 nut | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M4 x 14 socket head + M4 nut (pump flanges) | 4 | 4 | $0.30 | $1.20 | est. | A2 stainless |  |
| M5 x 30 socket head + M5 nyloc nut + 3 washers 10 OD x 1 + 1 washer 15 OD (Y idler) | 1 | 1 | $1.50 | $1.50 | est. | A2 stainless |  |
| M5 x 50 hex head screw DIN 933, threaded to the head, A2-70 (safety link across the load cell) | 1 | 2 (1 and a spare) | $0.60 | $1.20 | est. | DIN 933 M5 x 50 A2-70 | must be threaded all the way to the head: a socket head M5 x 50 has only 22 mm of thread |
| M5 hex nut ISO 4032, A2 (clamps the safety screw to the tongue) | 1 | 10 (in tens, with spares) | $0.10 | $1.00 | est. | A2 stainless |  |
| M5 nyloc nut DIN 985, A2 (stops of the safety link) | 2 | 10 (in tens, with spares) | $0.15 | $1.50 | est. | A2 stainless |  |
| M5 washer ISO 7089 5.3 x 10 x 1, A2 (stops of the safety link) | 2 | 10 (in tens, with spares) | $0.05 | $0.50 | est. | A2 stainless |  |
| Spotting centre punch, cobalt drills 1.6, 2.5, 2.6, 3.3, 3.4, 4.2, 4.5, 5.0, 5.5, 5.8, 7.8 mm, 90 deg countersink, counterbores for M2.5 (5.0), M3 (6.5) and M5 (9.5) | 1 | 1 | $110.00 | $110.00 | est. | tool kit |  |
| Taps M2, M2.5, M3, M4, M5, M6, 10-32 UNF, 1/8 NPT | 1 | 1 | $50.00 | $50.00 | est. | taps |  |
| Hand reamer 8 H7 (crank pin hole, plunger bores) and 6 H7 (trunnion pilot holes) | 1 | 1 | $28.00 | $28.00 | est. | 8 H7 + 6 H7 |  |
| M3 hex nut ISO 4032 (captive joints) | 8 | 10 (in tens, with spares) | $0.05 | $0.50 | est. | A2 stainless |  |
| M4 hex nut ISO 4032 (captive joints) | 42 | 50 (in tens, with spares) | $0.05 | $2.50 | est. | A2 stainless |  |
| M5 hex nut ISO 4032 (captive joints) | 8 | 10 (in tens, with spares) | $0.05 | $0.50 | est. | A2 stainless |  |
| M3 heat-set insert, brass, 5.7 long, for a 4.0 printed hole (ruthex M3 x 5.7) | 12 | 20 (in tens, with spares) | $0.18 | $3.60 | est. | brass |  |
| M4 heat-set insert, brass, 8.1 long, for a 5.6 printed hole (ruthex M4 x 8.1) | 16 | 20 (in tens, with spares) | $0.18 | $3.60 | est. | brass |  |
| M2 x 10 socket head | 6 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless |  |
| M3 x 6 countersunk | 12 | 20 (in tens, with spares) | $0.12 | $2.40 | est. | A2 stainless |  |
| M3 x 6 socket head | 34 | 40 (in tens, with spares) | $0.12 | $4.80 | est. | A2 stainless |  |
| M3 x 8 socket head | 116 | 130 (in tens, with spares) | $0.12 | $15.60 | est. | A2 stainless |  |
| M3 x 10 socket head | 38 | 40 (in tens, with spares) | $0.12 | $4.80 | est. | A2 stainless |  |
| M3 x 12 socket head | 4 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless |  |
| M3 x 14 countersunk | 14 | 20 (in tens, with spares) | $0.12 | $2.40 | est. | A2 stainless |  |
| M3 x 14 socket head | 6 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless |  |
| M3 x 16 countersunk | 4 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless |  |
| M3 x 16 socket head | 4 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless |  |
| M3 x 20 socket head | 4 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless |  |
| M4 x 8 socket head | 7 | 10 (in tens, with spares) | $0.15 | $1.50 | est. | A2 stainless |  |
| M4 x 10 countersunk | 10 | 20 (in tens, with spares) | $0.15 | $3.00 | est. | A2 stainless |  |
| M4 x 10 socket head | 2 | 10 (in tens, with spares) | $0.15 | $1.50 | est. | A2 stainless |  |
| M4 x 12 socket head | 8 | 10 (in tens, with spares) | $0.15 | $1.50 | est. | A2 stainless |  |
| M4 x 16 countersunk | 14 | 20 (in tens, with spares) | $0.15 | $3.00 | est. | A2 stainless |  |
| M4 x 16 socket head | 4 | 10 (in tens, with spares) | $0.15 | $1.50 | est. | A2 stainless |  |
| M4 x 20 countersunk | 10 | 20 (in tens, with spares) | $0.15 | $3.00 | est. | A2 stainless |  |
| M4 x 20 socket head | 14 | 20 (in tens, with spares) | $0.15 | $3.00 | est. | A2 stainless |  |
| M4 x 22 socket head | 6 | 10 (in tens, with spares) | $0.15 | $1.50 | est. | A2 stainless |  |
| M4 x 25 socket head | 22 | 30 (in tens, with spares) | $0.15 | $4.50 | est. | A2 stainless |  |
| M5 x 12 countersunk | 16 | 20 (in tens, with spares) | $0.22 | $4.40 | est. | A2 stainless |  |
| M5 x 16 socket head | 4 | 10 (in tens, with spares) | $0.22 | $2.20 | est. | A2 stainless |  |
| M5 x 20 socket head | 12 | 20 (in tens, with spares) | $0.22 | $4.40 | est. | A2 stainless |  |
| M5 x 25 socket head | 2 | 10 (in tens, with spares) | $0.22 | $2.20 | est. | A2 stainless |  |
| M6 x 20 countersunk | 4 | 10 (in tens, with spares) | $0.35 | $3.50 | est. | A2 stainless |  |
| M3 x 12 socket head (added from the model's count) | 2 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless | type of head: see DRILL_AND_TAP.md |
| M3 x 8 socket head (added from the model's count) | 2 | 10 (in tens, with spares) | $0.12 | $1.20 | est. | A2 stainless | type of head: see DRILL_AND_TAP.md |
| M5 x 12 socket head (added from the model's count) | 4 | 10 (in tens, with spares) | $0.22 | $2.20 | est. | A2 stainless | type of head: see DRILL_AND_TAP.md |
