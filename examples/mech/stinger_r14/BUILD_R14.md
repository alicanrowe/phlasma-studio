# STINGER r14 build guide

Read this first. It is the r13 guide (`BUILD_r13_base.md`, kept unchanged next to it, sections 1 to 9) with the r14 steps below spliced in. Nothing has been built or bench tested; every "check" below is a thing to verify on the bench.

## Before you start: the chisel numbers
No calipers (21 Dec): `chisel_params.json` holds sourced bands and `chisel_band_spec.json` the band-sized guide, jaw, plunger and 36 mm bore values (`MEASURE_ME.md`, `reports/chisel_band.md`); build the guides from those, and run `firmware/stinger_run.py --calibrate` after loading. The cut and CNC files here were regenerated to those values on 21 Dec by `tools/regen_band_parts.py` (drum plates with 36 mm bores, guide faces, wedges, jaws; spring plunger norelem 03077-08 in an 8 H7 bore); the CAD folder's own `stinger.py` still has the r14b constants, so rerun `regen_band_parts.py`, not a bare `apply_chisels.py`, or the drum and guides go back to r14b. If you ever do measure a chisel, put it in `chisel_params.json` with `source` set to `measured <date>` and, from the CAD folder, run `python3 tools/apply_chisels.py`. It checks the numbers, rebuilds only what depends on them and clash-checks all six chambers. Only these files change: the guide-face DXFs, the guide-wedge STLs and the moving-jaw STEP files. Order those last. The drum, cradle, stages and electronics do not depend on chisel size, as long as every handle is under 33 mm across (the tool stops if not).
File numbering: a chisel's guide face is `guide_face_<i>` where i = 0 for 1/4 in up to 5 for 1 in, but its guide wedge and moving jaw are `<k>` = 5 - i (chamber 0 holds the 1 in chisel). So the 1/2 in chisel uses `guide_face_2`, `guide_wedge_3`, `moving_jaw_3`.

## r14 changes to the r13 steps
1. **Plates (r13 step 1).** Spot and drill the plates first with the xTool acrylic jigs and `drill_table.csv` (88 holes). Use a drill press for the Geneva parts and the M5 taps.
2. **Guide wedges.** Print the wedge, bond the lasered stainless face to it (CA glue or epoxy), then fit.
3. **Drawers.** Acrylic water and sump drawers from `laser/`, solvent-weld the butt joints.
4. **Controller box.** The lid has no slots and a drip skirt; the vents are on the rear wall under the printed hood. Mount the box with the vents facing away from the stones. Fit the e-stop in the lid hole (22 mm), glands in the two M16 holes on the right wall. Wiring: put the Pi 5 buck **ahead of the e-stop contactor** so a stop does not reboot the Pi (`POWER_BUDGET.md`).
5. **Power supply.** Mean Well HLG-150H-24A (IP65), long axis along the base's front-left corner at x -215, y -440. Its ears take four M4 screws into the base.
6. **Camera (replaces the r13 camera step).** Print `camera_housing`, `camera_bezel`, `camera_servo_stand`, `camera_cover`, `camera_bracket`, `camera_node_box`. Assemble: Pi HQ camera + 16 mm lens in the housing, 24-LED ring in the bezel, 2 mm acrylic window in the bezel, SG90 on the stand (shaft toward the front), cover arm on the servo, bracket to the bridge mount plate, node box on top of the plate with the Pi Zero 2 W and a 24 to 5 V 3 A buck. Flash `camera_node.py` (needs picamera2, gpiozero, rpi_ws281x; run as root for the LEDs). Ring on GPIO 18, servo on GPIO 13. The cover is closed at rest.
7. **Jets.** Rinse and air nozzles hang 50 mm either side of the lens and point at the edge 155 mm away. Aim them by eye with water on paper before the first run.
8. **Drip hoods.** Pump hood over the three pumps on the base (screw to the pump brackets); X-motor guard between the coupler and the motor bracket.
9. **Firmware.** `stinger_run.py` scales honing force with chisel width (30 N per inch, 5 N floor) and opens the camera cover only for the picture.
10. **First run: measure the removal rate.** Hone one chisel for a counted number of strokes at a known force, weigh before and after, and put the result in `tools/cycle_time.py` (`CYCLE_TIME.md`). Until you do, the cycle time is unknown (2 to 180 minutes per chisel).
11. **Water test.** Run the spray with paper over the camera window, the controller box vents and the X motor. Any wet paper means move or shield that part.

## r14b: drum core (12 Dec)
Before stacking the laminations, press the 303 stainless drum core (`cnc/drum_core.step`, 68.0 mm OD) into the stack: it goes through the 20 laminations (6 closed rings at the two ends, 14 window discs between) and stops against the rear plate; the 20 mm axle and the six M6 tie rods pass through its holes. It is the pitch counterweight, so do not leave it out. The two-end closed rings are discs 1, 2 and 17 to 20; discs 3 to 16 are `drum_lamination_open`. Cut files changed: plates and carrier windows are larger, see `BALANCE.md`.

## Lead screw nuts must be lubricated (12 Dec, from `phlasma verify`)
The Z carriage drive clears its 1.5x torque requirement (1.75x with the Z motor at 1.8 A and no credit for the stone push-up) only with an oiled bronze or brass nut, or a PTFE-lined one (friction 0.10 to 0.16 on a steel screw). Run dry (0.15 to 0.23) it falls to 1.36x, below the requirement. So: buy the Tr8x2 nuts as oil-impregnated bronze or PTFE-lined, put a drop of light machine oil on each screw at assembly, and re-oil every 20 hours of running. Same for the X screws (they have margin, 5.2x, but the same rule keeps wear down).

**Z motor current (13 Dec).** Set `run_current: 1.8` for `[tmc2209 stepper_z]` in `firmware/printer.cfg` (already done). The 17HS19-2004S1 is rated 2.0 A, so the Octopus Z driver needs its heatsink and the controller-box fan.
