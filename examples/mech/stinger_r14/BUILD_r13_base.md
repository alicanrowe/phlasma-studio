# STINGER v2 build guide

A six-chamber revolver that sharpens the whole Harold & Saxon set (1/4, 3/8, 1/2, 5/8, 3/4 and 1 in) on Lie-Nielsen
Ohishi 1,000 / 3,000 / 10,000 waterstones. It does a 25° primary bevel, a 30° microbevel, the back on a diamond plate,
a camera check of the edge and a camellia-oil wipe. It also flattens its own stones. A set takes about 50 minutes,
at about 8 minutes per chisel.

Everything here is generated from the CAD (`stinger.py`). Re-run the scripts after any change, and the files, the
BOM and the checks update together.

## 1. What to order (about 3 weeks lead)

| Order | Files | Where | Lead |
|---|---|---|---|
| Flat parts: 25 plates, 6061 1/4, 5/16 and 1/2 in, 4130 for the Geneva and the back tongue, 304 for the pan | `cut/*.dxf` (`cut/cut_list.json` lists stock and qty) | SendCutSend: upload all DXFs in one cart. Ask for tapping where the drawing shows M4/M5, and deburring | 5-8 days |
| CNC: six guide wedges (6061, hard anodise black) and six jaws (303) | `cnc/guide_wedge_*.step`, `cnc/moving_jaw_*.step` | Xometry or PCBWay CNC. Tolerance on the slot's top reference face: flat 0.02 mm, square to the bore axis 0.05° | 10-15 days |
| Turned parts: drum axle, 2 trunnion pins, keyed drive journal, Geneva hubs | `cnc/*.step` | same order | same |
| Prints: 21 parts | `print/*.stl` | your printer, PETG or ASA, 4 walls, 40 % gyroid | 2 days |
| Drawers | the drawer outline in the CAD | your xTool P3, 1/8 in clear acrylic, solvent-welded | 1 day |
| Bought parts | `bom.csv` (links, qty, listed or est. price) | STEPPERONLINE, Adafruit, Lie-Nielsen, DMT dealers, McMaster, Amazon | 2-10 days |

Budget: $3,743 of parts plus 10 % contingency comes to about $4,117, plus roughly $150-250 shipping. Read 22 % of
that off sellers' pages on 25-26 Nov 2026. The rest are typical prices, and the SendCutSend and CNC lines are
estimates until you upload the files.

## 2. Tools you need

Metric hex keys, a torque driver (2-6 N m), an M4/M5 tap set, a 60° machinist's square, a digital angle gauge
(0.05° resolution), a 1 kg and a 5 kg test weight, feeler gauges, a dial indicator on a magnetic base, a
multimeter, a soldering iron, crimpers for JST-XH and Dupont, Loctite 243, and Super Lube or another PTFE grease.

## 3. Assembly order

1. **Base.** Bolt the four feet to the base plate. Fit the drawer rails under it and slide in the water and sump
   drawers with their float switches. Level the base to 0.1 mm/m; everything else references it.
2. **Y stage.** Fit the two MGN12 500 rails at x ±150, parallel to within 0.02 mm along their length. Use a dial
   indicator off one rail while you snug the other. Fit the Y plate, then the Y motor under the base, the idler and
   the belt clamp. Tension the belt until it twangs at about 80 Hz over its free span.
3. **X stage.** Fit the X rails on the Y plate, the risers, the X plate, then the X motor with its Tr8x2 screw, the
   KFL08 end bearing and the nut block. The nut must turn freely by hand along the whole stroke. If it binds,
   shim the end block.
4. **Floating bed.** Press the LM8UU bearings into their printed housings and bolt the housings under the X plate.
   Push the 8 mm rods up through them into the bed plate, and put a spring over each rod. Clamp the collars under
   the housings so the bed sits on them with the springs preloaded (16 mm installed length). Check that pressing
   the bed centre with 30 N moves it about 4 mm and that it comes back level.
5. **Pan and stones.** Seat the stainless pan, the EPDM pads, the stones and the nylon stops. Connect the pan drain
   hose to the sump drawer.
6. **Bridge.** Fit the two legs and the beam to the front of the bed. Slide the back tongue onto the holder rods,
   with springs above and collars on top. Bond the DMT 6 in plate under the tongue with 3M VHB 5952, diamond face
   down, then fit the camellia felt beside it. Fit the camera housing, the NeoPixel ring and the three spray
   nozzles plus the rinse and air jets on the manifold.
7. **Tower.** Bolt the uprights, cross plate, gussets and top plate. Square the cross plate to the base with the
   machinist's square to within 0.05 mm over its height. Fit the Z rails, then the carriage plate, the Z motor and
   screw and the nut block. There is no gas strut (r15).
8. **Load cell.** Mount the cell between the Z tongue (carriage side) and the nut block (screw side), with the
   arrow pointing down. Nothing else may connect the carriage to the screw, or the cell reads wrong.
9. **Yoke.** Bolt the yoke beam and the two arms to the carriage, then press the 6201 bearings into the arms.
10. **Drum and cradle.** Stack the 20 laminations on the M6 tie rods with the front flange and rear plate, and
    torque them to 4 N m in a cross pattern. Fit the 6004 bearings, axle and collar into the cradle plates, then
    the Geneva wheel, the locking disc, the crank and its motor. Turn the crank by hand: the drum must lock solid
    between steps and index exactly 60°.
11. **Cradle into the yoke.** Lift the cradle into the arms, slide the trunnion pins through, and fit the spacers.
    Slide the NMRVS30 onto the keyed drive journal, then bolt its flange plate to the right arm and the NEMA 23 to
    its input sleeve. Fit the AS5600 bracket on the left arm, centred 2 mm from the magnet.
12. **Flattening plate.** Bolt the DMT Dia-Flat Plus carrier to the back of the cradle rear plate.
13. **Guides.** Fit each CNC wedge into its chamber, with the spring plunger and the jaw on two screws.
14. **Electronics.** See section 4. Route the cradle wiring (Geneva motor, hall sensor) through the drag chain
    from the yoke to the controller box.
15. **Water.** Run silicone tube from the water drawer to the spray pump, then to the manifold. Run a second line
    from the drawer to the rinse pump, then to the rinse jet. The air pump feeds the air jet.

## 4. Wiring (BTT Octopus V1.1)

| Function | Octopus port | Klipper name | Notes |
|---|---|---|---|
| X stone shift, NEMA 17 + Tr8x2 | MOTOR_0 | stepper_x | TMC2209 UART, 1.2 A |
| Y stroke, NEMA 17 + GT2 | MOTOR_1 | stepper_y | 1.7 A, spreadCycle |
| Z carriage, NEMA 17 + Tr8x2 | MOTOR_2 | stepper_z | 1.7 A |
| Pitch, NEMA 23 on the NMRVS30 40:1 | MOTOR_3 | manual_stepper pitch | 23HS30-2804S, 1.5 A. Heatsink on this driver and the driver fan running |
| Geneva crank, NEMA 17 | MOTOR_4 | manual_stepper geneva | 17HS15-1684S-PG5, 1.2 A |
| X / Y / Z end stops | DIAG0 / DIAG1 / DIAG2 (PG6 / PG9 / PG10) | | microswitches, NC |
| Pitch zero flag | DIAG3 (PG11) | | slotted optical; the fine zero comes from the AS5600 |
| Geneva locked (hall) | DIAG4 (PG12) | | A1104 on the cradle front plate; magnet on the Geneva wheel |
| Water low / sump full | DIAG5 / DIAG6 (PG13 / PG14) | gcode_button | float switches |
| E-stop loop | DIAG7 (PG15) | gcode_button → M112 | also cuts 24 V through the contactor |
| Load cell, HX711 | PB7 (SCK), PB6 (DOUT) on the BL_Touch header J43, not the PROBE port J40 (it has an optocoupler) | load_cell | shielded 4-core (the run is about 0.7 m), shield to ground at the board end only |
| Spray pump / rinse pump / air pump | HE0 / HE1 / HE2 | output_pin | 24 V, PWM for the pumps |
| NeoPixel ring | RGB header (PB0) | neopixel ring | 5 V from the Octopus |
| AS5600 | Pi 5 I2C-1 (GPIO 2/3), 3.3 V | read by stinger_run.py | shielded twisted pair to the left arm, shield to ground at one end; it shares the cable chain with motor wires |
| Driver cooling fan, 24 V 40 mm, over the TMC2209s | FAN0 (PA8), fan voltage jumper on 24 V | controller_fan | runs with the motors |
| Before power | | | read the fitted F1 and F3 fuse labels; set the pull-up check on the AS5600 board |
| Camera Module 3 | Pi 5 CAM0 | Picamera2 | 300 mm FPC |
| Octopus ↔ Pi | USB-C | /dev/serial/by-id/... | |
| 24 V | Mean Well HLG-185H-24A → Octopus power in and motor power in | | 7.8 A max; typical 4.3 A, five axes starting together 6.3 A |
| Pi 4 power | 24 V → 5.1 V 5 A buck → USB-C | | |

## 5. Software

1. Flash Raspberry Pi OS Lite (64-bit) and install Klipper, Moonraker and Mainsail with KIAUH. You need a Klipper
   build that has `[load_cell]` (2025 or later).
2. Build the Klipper firmware for the STM32F446 (32 KiB bootloader, USB on PA11/PA12) and flash the Octopus from
   the SD card.
3. Copy `firmware/printer.cfg`, `macros.cfg`, `poses.json` and `stinger_run.py` to `~/printer_data/config/`. Set the
   serial id in `printer.cfg`.
4. Run `pip install requests smbus2 picamera2 numpy` and enable I2C with `raspi-config`.
5. Run `python3 stinger_run.py --chambers 0-5 --dry` to print the whole job's G-code without moving anything.

## 6. Calibration (do these in order)

1. **Rails and squareness.** X and Y travel must be parallel to the base within 0.02 mm over the stroke. Check
   with a dial indicator on the bed.
2. **Homing.** `G28`. Check the X, Y and Z limits against `printer.cfg`. Jog each axis to both ends slowly.
3. **Load cell.** With the carriage hanging free, run `LOAD_CELL_CALIBRATE`. Tare, hang the 5 kg weight from the
   yoke, and enter 5000 g. Check with the 1 kg weight: it should read within 10 g.
4. **Pitch zero.** At swing height, set the pitch to 0. Put the digital angle gauge on the slot reference face of
   chamber 0 (the jaw removed) and zero the gauge on the base. Jog the pitch until the face reads 0.00°. Write the
   AS5600 reading into `calibration.json` as `as5600_zero`.
5. **Pitch scale.** Command 25° and 30°, then read the gauge. They should match within 0.1°. If they don't, check
   the encoder magnet's centring.
6. **Stone touch-off.** Put the 1 in chisel in chamber 0, at 38.10 mm projection set on the projection jig. Run
   `TOUCH_OFF STONE=0`, then 1, then 2. The heights should agree with the CAD (`poses.json`, within 0.5 mm).
7. **Camera.** Hone the 1 in chisel by hand on the 1,000 stone only, so the edge is deliberately dull. Run the
   inspect pose with the ring on and adjust the band in `edge_check()` until the dull edge's glint sits inside it.
   Then hone it properly and confirm the score drops below `EDGE_LIMIT`.
8. **Dish map.** Run `python3 stinger_run.py --flatten --dry`, then the real run. New stones should read under
   0.05 mm.
9. **First set.** Load all six chisels at 38.10 mm projection and run `--chambers 0-5`. Check each bevel with a
   protractor and the angle gauge. Paper-test each edge.

## 7. Using it

- **Loading.** Set each chisel's projection on the jig (38.10 mm, the same as a Lie-Nielsen guide at 25°), slide it
  into its chamber with the back on the reference face, and tighten the jaw. The spring plunger holds it while you
  do.
- **Water.** Fill the clean-water drawer (about 1.8 l, enough for 7 sets). Empty the sump drawer when its float
  trips; the job pauses itself.
- **Stones.** Soak the 1,000 for 10 minutes before a run. The 3,000 and 10,000 are splash-and-go.
- **Flatten.** The runner flattens automatically when the dish map passes 0.05 mm. Retire a stone at 13 mm (the
  pan rim and stops are designed to that).

## 8. Maintenance

| Every | Do |
|---|---|
| Set | Empty the sump, wipe the bed and the pan |
| 10 sets | Run `--flatten`, check the DMT plates for loading, and clean them with water and a nylon brush |
| 50 sets | Grease the Z screw and the X screw. Check the belt tension and the trunnion bearing play |
| 6 months | Re-check pitch zero (calibration step 4) and the load cell (step 3) |
| Stone at 13 mm | Replace it and re-run touch-off |

## 9. What the simulations say (sim/)

- **v1 fails.** `sim/v1_rocking.json`: the old free hinge and roller rock under stroke friction in every case,
  which would round the bevel.
- **Clearance.** `sim/sweep*_out.txt` covers 60+ poses: all six chambers, worn stones (12 mm), the extremes of the
  stroke and the shift, the back, inspect, flatten and the swings between them. All are clear, with 0 clashes.
- **Forces and accuracy.** `sim/v2_report.json`:
  - The cradle balances to 1.1 N m (full set) and 5.3 N m (empty).
  - The honing moment peaks at 7.4 N m against the reducer's 17 N m. In every mode the load stays in one direction,
    so the worm's backlash can't flip the angle.
  - Z needs 0.19 N m from a 0.55 N m motor, and the screw is self-locking.
  - Bed springs: 24 N preload and 1.6 N/mm.
  - All six chisels land flat on the stone, and the guide wedge clears it by 2 mm.
  - Angle error is about 0.11° RSS (0.26° worst case).
  - About 8 minutes per chisel and 39 ml of water.

## Desk fixes, 2 Dec (do these during calibration)

1. Set each pose (hone, micro, back) with the digital angle gauge on the cradle, and write measured error into
   `pose_trim_deg` in `firmware/calibration.json`. The raw AS5600 can be 1 deg out.
2. Measure each of the six guides with the gauge and write its error into `chamber_trim_deg`.
3. (r10) The drum now has a geared motor, so any loading can be indexed.
4. Drum motor (r10): spacer plate on the back of the front plate, 4 x M3 x 18 from the front, leads toward the open side.
   Fit motor, then hub (nose through the plate, grub on the shaft flat), then disc and crank on the hub spigot.
5. (r11) Any loading is within the tilt gearbox's rating with 2 x to spare, so no loading rule is needed.
