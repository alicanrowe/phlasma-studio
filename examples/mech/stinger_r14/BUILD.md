# Stinger r15: build guide

**Do not order or cut anything yet.** `ORDER.md` says what has to happen first. Nothing in this guide has been built or bench tested. The order of work was replayed in the CAD: every part has a way in at its step, and every screw a tool that reaches it.

This is the only build guide. The older ones are in `superseded/`. It is made by `tools/make_package.py`, and its screw counts are read from the CAD model, so do not edit it by hand: change `tools/docs/BUILD.md`.

## 1. How to read this guide

- **Front** is the bridge and camera side (+Y). **Back** is the tower side. You stand at the back and look to the front: **left** is -X, **right** is +X.
- Screws are written as **count x size head** (key, torque, threadlocker). All screws are A2 stainless. There are 502 of them; section 16 lists every joint.
- **All torques are ASSUMED.** They are about half of what the screw can take, and far less where a printed part is in the joint. Nobody has tested them. Stop when the joint is closed and the screw does not turn with light pressure.
- Threadlocker: Loctite 243 on a screw in metal. None on a screw that touches a printed part: it can crack plastic. Loctite 638 (retaining compound) only where the text names it.
- A number marked **ASSUMED** was never measured or published. Measure it on your part before you rely on it. `MEASURE_ME.md` has them all in one list.
- **Check** lines are gates. Do not go on until the check passes.
- Guide numbering: a guide face file `guide_face_i` counts from the narrow end (0 = 1/4 in, 5 = 1 in). A guide wedge and a jaw count the other way, by drum chamber (`k` = 5 - `i`; 0 holds the 1 in chisel). The 1/2 in chisel takes `guide_face_2`, `guide_wedge_3` and `moving_jaw_3`.

Safety: unplug the machine before you put a hand under the head. The e-stop cuts the motors and pumps, not the two Raspberry Pi boards. Wear gloves when you handle the laser-cut plates before deburring, and when you handle a chisel.

## 2. Parts and tools

| What | Where |
|---|---|
| Laser-cut and bent metal, 36 files | `scs/` |
| Turned and milled parts, 16 files | `cnc/`, drawings in `drawings/` |
| Bars, rods and angles you saw to length | `stock/STOCK.csv` |
| Prints, 42 files, 54 pieces | `print/PRINTS.csv` has material, face on the bed and what to do after printing |
| Acrylic drawers, camera window, 8 drilling jigs | `laser/`, `jigs/` |
| Everything you buy | `bom_v6.csv` |

Tools: metric hex keys 1.5 to 5 mm with ball ends, torque driver 0.1 to 6 N m, drill press, centre punch, drills 1.6, 2.5, 2.6, 3.3, 3.4, 4.0, 4.2, 4.5, 5.0, 5.5, 5.8 and 7.8 mm, 90 degree countersink, counterbores for M3 (6.5), M5 (9.5) and M2.5 (5.0), taps M2, M2.5, M3, M4, M5, M6, 10-32 UNF and 1/8 NPT, reamers 6 H7 and 8 H7, calipers, micrometer, feeler gauges, dial indicator, machinist's square, digital angle gauge (0.05 degree), soldering iron with an insert tip, crimper, multimeter, a 1 kg and a 5 kg weight.

## 3. Hand work on the parts

Do all of this before you assemble anything. `DRILL_AND_TAP.md` lists every operation by part and face. Mark the front face of each part first.

1. **Drill what the laser cannot.** 36 holes are not in the cut files, because they are smaller or closer to an edge than SendCutSend cuts. Lay the acrylic jig on the plate, flush with its edges, clamp it, and centre-punch through each hole. Then drill on a drill press. `drill_table.csv` has the coordinates. Holes of the cheek and the tower upright are per plate: drill both plates alike.

| Plate | Holes by hand |
|---|---|
| Y_plate_0.250in | 2 x 1.6 |
| Z_nut_block_0.313in | 4 x 2.5 |
| base_plate_0.250in | 2 x 1.6 |
| bridge_beam_0.500in | 4 x 2.5, 4 x 3.4 |
| cradle_cheek_0.500in | 4 x 4.2 |
| cradle_front_plate_0.500in | 1 x 2.5, 4 x 3.4 |
| cradle_rear_plate_0.500in | 3 x 2.5, 4 x 4.2 |
| tower_cross_plate_0.313in | 2 x 1.6 |
| yoke_arm_left_0.500in | 2 x 2.5 |

2. **Ream.**

- `cradle_cheek_0.500in`: laser cut 5.5, ream 6 (6 H7). drill 5.8, ream; the trunnion shaft's 6 h7 pilot sets the axis. Both cheeks
- `geneva_crank_0.250in`: laser cut 7.8, ream 8 (8 H7). ream; press the 8 x 12 m6 dowel with Loctite 638

3. **Tap, countersink and counterbore** by `DRILL_AND_TAP.md`. Before you tap a rail hole, lay the rail you bought on the plate: the first hole is taken as 12.5 mm from the rail end (**ASSUMED**). If yours differ, mark the holes from the rail.
4. **Edge angles.** Saw the two angles to 768 mm. Clamp them under the base plate, flush with the long edges. Drill 4.2 mm through the plate's 5.5 mm holes, take them apart, and tap M5.
5. **Rods.** Saw and tap the bed rods and the holder rods:

| Part | Qty | Cut from | Length mm | What to do |
|---|---|---|---|---|
| base stiffener | 2 | 6061-T6 angle 1-1/2 x 1-1/2 x 1/4 in | 768.0 | 768 long, both the same; drill 4.2 through with the base plate as the jig, tap M5, 8 holes |
| bed rod | 4 | 8 mm h6 linear rod | 56.0 | 56.0 long; drill 3.3 x 18 in the top end, tap M4 x 14 |
| drum alignment rod | 2 | 5 mm h6 stainless rod | 137.0 | 137.0 long (disc stack + 10.0), ends broken 0.3 |
| drum tie rod | 6 | M6 stainless threaded rod | 151.5 | cut to length, ends deburred; the model draws it plain |
| holder rod | 2 | 8 mm h6 linear rod | 49.3 | drill 3.3 x 16 in the bottom end, tap M4 x 12 |
| X lead screw | 1 | Tr8x2 lead screw | 375.0 | 375 long; the model draws it plain |
| Z cable chain fixed bracket | 1 | 6061 angle 1 x 1 x 1/8 in | 25.4 | 16 long; drill 2 x 4.5 and countersink; 2 x 3.4 in the shelf, from the chain's end piece you bought |
| Z lead screw | 1 | Tr8x2 lead screw | 325.0 | 325 long; the model draws it plain |

   Do not cut the drum rods yet: their length follows the disc stack (step 5.1).
6. **Prints.** Tap the holes that `PRINTS.csv` names. Melt the heat-set inserts in with the iron at about 230 C, flush or 0.2 mm below the face. Let them cool before you touch them.
7. **Deburr** every edge and hole. Put each screw once through its hole by hand.
8. **Wash** the plates with isopropyl alcohol. Every bonded face has to be free of oil.

**Check:** each tapped hole takes its screw by hand for at least four turns.

## 4. Acrylic

1. Cut `laser/drawers_sheet1_305x610.svg` and `laser/drawers_sheet2_305x610.svg` from 1/8 in clear acrylic, and `laser/camera_window_2.0mm_acrylic.dxf` from 2 mm.
2. Glue the two drawers (180 x 300 x 46 mm) with acrylic cement. Fill them with water for an hour on a paper towel. A wet towel means another run of cement.
3. Scuff the inside of each drawer's left wall and the back of the float switch bracket with 240 paper. Glue the bracket in with slow epoxy (Devcon 2 Ton). Push the switch through the shelf and put its nut on top. Wait 24 hours before the first fill.
4. Stick the pulls on with VHB 5952 tape: the water drawer's on its back face, the sump drawer's on its front face.

## 5. Drum (on the bench)

1. **Measure first.** Clamp the 20 discs in one stack and measure it at three places. The drum core must be the stack minus 1.0 mm. Only now release the core at the CNC shop, and cut the two 5 mm rods to the stack plus 10 mm and the six M6 rods to the stack plus 24 mm (nominal 137 and 151).
2. Lay the front flange face down. Put the two 5 mm rods in their blind holes.
3. Stack the discs over the rods, from the front flange: **4 closed, 14 open, 2 closed**.
4. Lay the O-ring (32 x 1.5) on the flange, lower the core in with its blind bore up, and put the rear plate on.
5. Screw the six M6 rods through into the flange. Add a washer (18 mm) and a nut to each. Tighten in a cross pattern to 4 N m (**ASSUMED**).
6. Screw the magnet to the Geneva wheel, **south face outward to the sensor**: **1 x M3 x 6 countersunk** (2 mm key, 0.8 N m, Loctite 243). Use a 1.5 mm feeler later to see that it clears.
7. Put the Geneva hub and the wheel on the rear plate, with a washer under each head: **3 x M3 x 50 socket head** (2.5 mm key, 0.8 N m, Loctite 243). They cannot be reached later.

**Check:** the axle slides through the hub without force. The wheel's face runs true within 0.1 mm.

## 6. Cradle (on the bench)

1. **Rear plate.** Wipe Loctite 638 on the outer ring of one 6004 bearing and push it into the rear plate. Screw the retainer over it: **3 x M3 x 10 socket head** (2.5 mm key, 0.8 N m, Loctite 243).
2. Push the axle through. Spread the circlip into its groove behind the bearing. In front of the bearing put the 1 mm shim ring and the clamp collar. Push them together, then tighten the collar.
3. **Front plate.** Lay the spacer plate and the geared motor on the back of the front plate, leads to the open side: **4 x M3 x 18 socket head** (2.5 mm key, 0.8 N m, Loctite 243).
4. Lay the Hall sensor in the pocket of its pad, marked face out, its leads out of the open side, and fix it with slow epoxy (Devcon 2 Ton). When it is hard, screw the pad on: **1 x M3 x 10 socket head** (2.5 mm key, 0.4 N m).
5. **Crank stack.** Put the driver hub, the locking disc, the 1.0 mm washer and the crank together: **2 x M2.5 x 16 socket head** (2 mm key, 0.35 N m, Loctite 243). Slide the stack on the motor shaft and tighten the grub screw on the shaft's flat: **1 x M3 x 6 set screw** (1.5 mm key, 0.8 N m, Loctite 243).
6. Push the second 6004 into the front plate with Loctite 638.
7. Lower the front plate over the axle from the front. Put both cheeks on. Nuts go into their slots first: **10 x M4 x 25 socket head** with nut (3 mm key, 1.8 N m, Loctite 243) and **2 x M5 x 25 socket head** with nut (4 mm key, 3.5 N m, Loctite 243).
8. **Carrier.** Screw the flattening carrier to the back: **4 x M5 x 20 socket head** (4 mm key, 3.5 N m, Loctite 243) and **6 x M5 x 20 socket head** with nut (4 mm key, 3.5 N m, Loctite 243). Tighten all ten now: the diamond plate covers them.
9. Stick the DMT Dia-Flat plate on the carrier with VHB 5952. Press for a minute.
10. **Shafts.** Screw the plain trunnion shaft to the outside of the left cheek and the keyed one to the right cheek: **8 x M5 x 12 socket head** (4 mm key, 3.5 N m, Loctite 243).
11. On the right, push the **6002 bearing over the journal first, then the key** into its slot. The other way round does not go.

**Check:** turn the crank by hand. It turns freely, and the locking disc does not touch the front plate.

## 7. Base and tower

1. Turn the base plate upside down on two blocks. Screw the two edge angles on, screws from the top face: **16 x M5 x 12 countersunk** (3 mm key, 3.5 N m, Loctite 243).
2. Screw the four feet on and stick a rubber bumper under each: **4 x M6 x 20 countersunk** (4 mm key, 2.5 N m).
3. Screw the four drawer rails on: **12 x M3 x 6 countersunk** (2 mm key, 0.8 N m, Loctite 243). Leave the drawers out.
4. Put the left upright and the cross plate on, screws from under the base, nuts in their slots: **10 x M4 x 20 countersunk** with nut (2.5 mm key, 1.8 N m, Loctite 243) (this count is for both uprights and the cross plate), and between the uprights and the cross plate **8 x M4 x 20 socket head** with nut (3 mm key, 1.8 N m, Loctite 243).
5. Square the cross plate to the base within 0.05 mm over its height.
6. Put the two Z rails on the cross plate. Lay a dial indicator on one and set the other parallel within 0.02 mm: **28 x M3 x 8 socket head** (2.5 mm key, 0.8 N m, Loctite 243). Slide the blocks on with their grease nipples outward.
7. Fix the Z end stop: **2 x M2 x 10 socket head** (1.5 mm key, 0.15 N m, Loctite 243).
8. **Bench.** Screw the Z tongue to the Z carriage plate: **2 x M4 x 16 countersunk** (2.5 mm key, 1.8 N m, Loctite 243). Put the plate on the Z blocks with the tongue through the slot: **16 x M3 x 6 socket head** (2.5 mm key, 0.8 N m, Loctite 243). These go only 3.0 mm into the block. A screw that bottoms does not hold.
9. **Bench.** Screw the lead screw nut to the Z nut block: **4 x M3 x 10 socket head** (2.5 mm key, 0.8 N m, Loctite 243). Screw the block and its two spacers to the load cell's M4 end: **2 x M4 x 25 socket head** (3 mm key, 1.8 N m, Loctite 243).
10. Hang the load cell on the tongue from below, arrow down: **2 x M5 x 20 socket head** (4 mm key, 3.5 N m, Loctite 243). Nothing else may join the carriage to the screw, or the cell reads wrong.
11. Screw the cable chain's fixed bracket to the right upright on the bench: **2 x M4 x 10 countersunk** (2.5 mm key, 1.8 N m, Loctite 243). Do it before the chain links go in.
12. Push the right upright in from the right, over the tab of the nut block. Fit its screws. Put the top plate on: **6 x M4 x 20 socket head** with nut (3 mm key, 1.8 N m, Loctite 243).
13. **Z screw.** From below, on the screw: lower collar, lower shim, then up through the 608 bearing in the top plate. Close it with the retainer: **2 x M3 x 8 socket head** (2.5 mm key, 0.8 N m, Loctite 243). Then the upper shim and the upper collar. Push the two collars together until the screw has no play, and tighten them.
14. Fit the coupler, the four 50 mm spacers and the Z motor (17HS24-2104S, the 60 mm long one): **4 x M3 x 60 socket head** (2.5 mm key, 0.8 N m, Loctite 243).
15. Put one drop of light machine oil on the nut. A dry nut takes Z under its margin.
16. Screw the yoke beam to the carriage plate: **4 x M5 x 16 socket head** (4 mm key, 3.5 N m, Loctite 243).

**Check:** turn the coupler by hand from the bottom to the top. The carriage runs free, and the Z end stop clicks before the nut block meets the end of its slot.

## 8. Cradle into the yoke

Get a second person, or stand the cradle on a box. The chisel guides stay off.

1. Slide the drum on the axle from the front until the Geneva wheel meets the crank pin. Turn the crank until the drum sits. Then tighten the two set screws of the hub on the flats of the axle: **2 x M5 x 8 set screw** (2.5 mm key, 3.5 N m, Loctite 243).
2. Push the 6201 bearing into the left arm with Loctite 638, flush with the inside face. Screw the arm to the left end of the beam: **4 x M4 x 25 socket head** with nut (3 mm key, 1.8 N m, Loctite 243).
3. Lift the cradle level and slide its left shaft into the bearing.
4. **Bench.** Screw the reducer to its flange plate: **4 x M6 x 12 socket head** (5 mm key, 6 N m, Loctite 243). The thread depth of 11 mm in the reducer is **ASSUMED**: measure it first. Then screw the right arm to the flange plate from the inside: **4 x M5 x 16 socket head** (4 mm key, 3.5 N m, Loctite 243).
5. Put Loctite 638 on the outer ring of the 6002. Slide the right arm with the reducer over the key and the bearing, and screw it to the beam: **4 x M4 x 25 socket head** with nut (3 mm key, 1.8 N m, Loctite 243).
6. Put the input sleeve (11 to 6.35 mm) in the reducer. Screw the NEMA 23 to the input flange from the motor's side, past its corners: **4 x M5 x 12 socket head** (4 mm key, 3.5 N m, Loctite 243). You need a hex key with a 74 mm arm. **Look at the real flange first.** The CAD takes it as threaded M5 (**ASSUMED**); if its holes are plain, use M5 x 16 with washers and nuts.
7. Glue the encoder magnet to the middle of the left shaft's end face with slow epoxy (Devcon 2 Ton), within 0.25 mm of the centre. Wait until it is hard. Screw on the encoder bracket: **2 x M3 x 14 socket head** (2.5 mm key, 0.4 N m), and the AS5600 board: **4 x M2.5 x 8 socket head** (2 mm key, 0.2 N m). Set the gap between chip and magnet to 1.5 mm with a feeler. 0.5 to 3 mm works (AS5600 data sheet).

**Check:** power off, push the cradle by hand. It does not turn: the worm holds it. With the crank parked, rocking the drum moves it less than 0.5 degree. Pull the drum forward: it does not slide. Use a 0.1 mm feeler all round between the wheel, the hub, the disc and the crank: nothing rubs. Aim for 0.5 mm on each side of the wheel.

## 9. Y drive and table

1. On the base, screw the Y motor under the plate: **4 x M3 x 10 socket head** (2.5 mm key, 0.8 N m, Loctite 243). Put the 16-tooth pulley on.
2. Fit the idler with its bolt, washers and nyloc nut, finger tight: **1 x M5 x 30 socket head** with nut (4 mm key, 3.5 N m, Loctite 243). Order of washers: as drawn in the CAD, 1 mm washers either side of the idler, the 15 mm one under the slot.
3. Screw on the Y end stop: **2 x M2 x 10 socket head** (1.5 mm key, 0.15 N m, Loctite 243), and the two hose clips: **2 x M3 x 6 socket head** (2.5 mm key, 0.8 N m, Loctite 243).
4. Screw the two Y rails down, parallel within 0.02 mm: **40 x M3 x 8 socket head** (2.5 mm key, 0.8 N m, Loctite 243). Slide the blocks on.
5. Lay the belt round pulley and idler, with both ends up.
6. **Bare Y plate, on the bench.** Screw on the X motor bracket and the X end block from below: **4 x M4 x 12 socket head** (3 mm key, 0.8 N m). Fit the X motor: **4 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). Then drop the splash guard over its shaft: **2 x M3 x 10 socket head** (2.5 mm key, 0.4 N m). Fit the X end stop: **2 x M2 x 10 socket head** (1.5 mm key, 0.15 N m, Loctite 243).
7. Clip the belt ends into the printed clamp. Lower the Y plate on the blocks: **16 x M3 x 6 socket head** (2.5 mm key, 0.8 N m, Loctite 243), and close the clamp: **2 x M4 x 16 countersunk** (2.5 mm key, 0.8 N m). Tighten now: the X rails cover half of these.
8. Slide the idler back until the belt is tight, and tighten its nut. The belt should ring at about 80 Hz over its free length (**ASSUMED**).
9. Screw the X rails to the Y plate: **32 x M3 x 8 socket head** (2.5 mm key, 0.8 N m, Loctite 243). Put the four risers on the X blocks: **16 x M3 x 8 socket head** (2.5 mm key, 0.4 N m).
10. **X screw.** Screw the nut into its block: **4 x M3 x 14 socket head** (2.5 mm key, 0.4 N m). From the end block: 608 bearing, shims and collars as on Z, then the retainer: **2 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). Fit the coupler.

**Check:** push the Y plate over its whole travel (-189 to 122 mm in the firmware). It runs free. Turn the X screw by hand from end to end: no stiff place.

## 10. Bed

1. On the bench, screw the four LMK8UU bearings under the X plate: **16 x M3 x 10 socket head** (2.5 mm key, 0.8 N m, Loctite 243).
2. Put the X plate on the risers and the nut block: **10 x M3 x 14 countersunk** (2 mm key, 0.4 N m).
3. Screw the two bridge legs to the bed plate on the bench, nuts in their slots: **4 x M3 x 14 countersunk** with nut (2 mm key, 0.8 N m, Loctite 243). The left leg is the one with the 10-32 tube ports.
4. Fix the four rods under the bed plate with their springs: **4 x M4 x 16 countersunk** (2.5 mm key, 1.8 N m, Loctite 243). Measure the springs first: all four must be equal within 0.3 mm.

Leave the bed off until the bridge is complete (step 11.8).

## 11. Bridge and camera

1. **Manifold.** Screw three flat-fan nozzles (1/8 NPT, two turns of PTFE tape) and one 10-32 barb into the manifold. Blow through it. Screw the two straps on: **4 x M3 x 16 socket head** (2.5 mm key, 0.4 N m). Put it between the legs: **4 x M4 x 16 socket head** (3 mm key, 0.8 N m). Screw six barbs with gaskets into the left leg.
2. **Camera housing.** Screw the housing to its bracket, from the inside: **4 x M4 x 12 socket head** (3 mm key, 0.8 N m). Fit the servo in its pocket: **2 x M2 x 6 socket head** (1.5 mm key, 0.1 N m).
3. Put the LED ring, the spacer ring and the 2 mm window in the bezel, and screw it on: **4 x M3 x 16 countersunk** (2 mm key, 0.4 N m).
4. Put the splash cover on the servo's horn with the two screws that came with the servo. Do not press the horn on yet: step 14.7 sets its angle.
5. Screw the HQ camera to the back plate: **4 x M2.5 x 8 socket head** (2 mm key, 0.2 N m). Fit the 16 mm lens. Push it into the housing: **4 x M3 x 10 socket head** (2.5 mm key, 0.4 N m). Fit the focus cover last: **2 x M3 x 10 socket head** (2.5 mm key, 0.4 N m).
6. **Jets.** Screw a nozzle and a barb into the rinse block and into the air block.
7. **Node box.** On the beam: **4 x M3 x 10 socket head** (2.5 mm key, 0.4 N m). Pi Zero: **4 x M2.5 x 6 socket head** (2 mm key, 0.2 N m). Regulator: **2 x M2 x 6 socket head** (1.5 mm key, 0.1 N m). Solder the wires by `NODE_WIRING.md`; no pin header fits. Close the lid: **4 x M3 x 10 socket head** (2.5 mm key, 0.4 N m).
8. **Back tongue, before the camera and the jets.** Stick the DMT 6 in plate under the tongue, diamond face down, and the 8 mm felt beside it, both with VHB 5952. Screw in the two holder rods with their springs: **2 x M4 x 16 countersunk** (2.5 mm key, 1.8 N m, Loctite 243). Lower the beam over the rods and put a clamp collar on each.
9. Hang the camera: **2 x M4 x 22 socket head** (3 mm key, 0.8 N m) and **2 x M4 x 25 socket head** (3 mm key, 0.8 N m). Hang the two jets: **4 x M4 x 22 socket head** (3 mm key, 0.8 N m). Put the beam on the legs: **4 x M3 x 20 socket head** with nut (2.5 mm key, 0.8 N m, Loctite 243).
10. **Bed on.** Lower the bed's rods through the bearings. Put a clamp collar on each rod, and push it up until the spring is 16 mm long (**ASSUMED**: this sets about 5 N of preload for the whole bed). All four alike.

**Check:** press the middle of the bed with 30 N (3 kg). It goes down about 4 mm and comes back level. About 4 N lifts it off its stops.

## 12. Pan and stones

1. Clean the pan's underside and the bed with isopropyl alcohol. Stick the pan down with the F9473PC film. Seal the four open corners with neutral-cure silicone. Wait a day.
2. Lay in the three rubber pads, the stones and the six printed stops. Front to back order: see `firmware/poses.json`; stone 0 is the 1,000.
3. Push the drain hose on the pan's outlet, through its two clips, to the sump.

## 13. Electronics

Follow `WIRING.md` for every pin. It is checked against the firmware. Cable lengths are in `cable_schedule.csv`.

1. Screw the supply to the base: **4 x M4 x 8 socket head** (3 mm key, 1.8 N m, Loctite 243). Check its label: HLG-185H-**24A**.
2. Screw the controller box on its four 8 mm spacers: **4 x M4 x 16 countersunk** (2.5 mm key, 0.8 N m). Its vents face away from the stones. Fit the fan: **4 x M3 x 16 socket head** with nut (2.5 mm key, 0.4 N m), and the hood: **2 x M3 x 10 socket head** (2.5 mm key, 0.4 N m).
3. Set the driver jumpers **before** the Octopus goes in: four under the Z and the pitch driver (TMC5160T Pro, SPI), one under X, Y and Geneva (TMC2209, UART). Take the DIAG jumpers off. Push the drivers in. **Read the pin names: a driver put in backwards burns.** Stick the heatsinks on.
4. Plug the USB-C lead into the Octopus now. There is no room afterwards. Its plug may be 27 mm long at most.
5. Screw the boards in. Octopus: **4 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). Pi 4: **4 x M2.5 x 8 socket head** (2 mm key, 0.2 N m). Relay: **4 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). HX711: **4 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). Regulator: **2 x M2 x 6 socket head** (1.5 mm key, 0.1 N m).
6. Fit the five M20 glands and the e-stop in the lid.
7. Fit the pump stands first: **8 x M4 x 10 countersunk** (2.5 mm key, 0.8 N m), then the pumps: **4 x M4 x 14 socket head** with nut (3 mm key, 1.8 N m, Loctite 243). Screw down the air pump's cradle: **2 x M4 x 10 socket head** (3 mm key, 0.8 N m), and tie the air pump in. Put the drip hood over them: **3 x M4 x 8 socket head** (3 mm key, 0.8 N m).
8. Hang the cable chain: one end piece under the shelf of its bracket, the other under the tab of the Z nut block: **2 x M3 x 8 socket head** (2.5 mm key, 0.4 N m) and **2 x M3 x 12 socket head** (2.5 mm key, 0.4 N m). Drill the end pieces 2.5 and tap them M3, with the bracket and the block as the guides. Lead all cables of the head and the table through it. Move the head and the table by hand to every end: no cable may pull.
9. **Supply wiring.** Mains goes to the supply through the fused inline connector, never into the box. 24 V goes to the relay, then to the Octopus. The Pi regulator and the camera node branch off **before** the relay, each with its own 2 A fuse.
10. Close the lid: **4 x M3 x 12 socket head** (2.5 mm key, 0.4 N m).

**Check before power, with a multimeter:** each motor has two coils of 1 to 3 ohm and no contact between them or to the case. Plus and minus 24 V are not shorted. Both float switches are closed (closed = all is well). The end stops are closed when free (contacts C and NC). The e-stop opens the relay's coil circuit.

**Check at first power, motor connectors out:** the supply shows 24.0 V. Each regulator shows 5.0 to 5.2 V. Press the e-stop: the Octopus goes dark, the Pi stays on.

## 14. Firmware

1. **Pi 4.** Write Raspberry Pi OS Lite (64 bit) to the card with Raspberry Pi Imager. Install Klipper, Moonraker and Mainsail with KIAUH. Klipper must be from 2025 or later, because it needs `[load_cell]`.
2. **Octopus.** On the Pi: `cd ~/klipper && make menuconfig`. Choose STM32, STM32F446, 32 KiB bootloader, 12 MHz crystal, USB on PA11/PA12. Run `make`. Copy `out/klipper.bin` to an empty FAT32 card as `firmware.bin`. Put the card in the Octopus and switch it on. After ten seconds the file is called `FIRMWARE.CUR`.
3. `ls /dev/serial/by-id/` shows the board's name. Write it in `printer.cfg` at `serial:`.
4. Copy everything in `firmware/` to `~/printer_data/config/`. Run `pip install requests smbus2 pillow numpy`. Switch I2C on with `sudo raspi-config`.
5. Restart Klipper. Mainsail must show no error. With the e-stop pressed it cannot read the two TMC5160 drivers: that is normal. Release it and run `FIRMWARE_RESTART`.
6. **Camera node.** Write Raspberry Pi OS Lite to the second card, host name `stinger-cam`, with your WiFi. Install `python3-picamera2`, `gpiozero` and `rpi_ws281x`. Run `camera_node.py` as root from a systemd unit.
7. Switch the node on. The servo turns to -50 degrees. Now push the horn on so that the flap covers the window, and put its screw in. Open `http://stinger-cam.local:8080/cover?state=open`: the flap must swing clear of the window.
8. Dry run on the Pi, no motion: `python3 stinger_run.py --chambers 0-5 --dry`.

Motor currents, already in `printer.cfg`: X 1.2 A, Y 1.7 A, Z 1.85 A, pitch 2.1 A, Geneva 1.2 A. Do not raise them: the Z winding is calculated at 124 C of its 130 C limit.

## 15. Calibration and the first wet test

Steps 1 to 6 **without chisels**. Keep one hand on the e-stop.

1. **Directions.** In Mainsail set the speed to 10 %. Jog X, Y and Z by 1 mm each, pitch by 1 degree, and one `INDEX`. Each must go the way the screen says. To swap one, add or remove the `!` on its `dir_pin`. Then set `directions_checked` to `true` in `calibration.json`.
2. **End stops.** Press each by hand and run `QUERY_ENDSTOPS`. Free is open, pressed is triggered. Pull a plug: it must read triggered.
3. **Homing.** `G28`. The order is Y to the front, Z up, then X. Ends: X -111, Y 122, Z 436 mm.
4. **Load cell.** Head hanging free: `LOAD_CELL_CALIBRATE`, then `TARE`. Hang 5 kg on the yoke, `CALIBRATE GRAMS=5000`, `ACCEPT`, `SAVE_CONFIG`. Check with 1 kg: within 10 g. Then push **up** under the cradle by hand: the force must read **positive**. If not, change `sensor_orientation`.
5. **Pitch zero.** Put one empty guide without its jaw in chamber 0. Lay the angle gauge on the base and zero it, then on the guide's steel face. Jog the pitch until it reads 0.00. Write the AS5600 angle as `as5600_zero` in `calibration.json`. Command 25 and 30 degrees: within 0.1. Write what is left as `pose_trim_deg`.
6. **Safe start.** `python3 stinger_run.py --home`. It homes, sets the pitch and finds drum chamber 0 with the Hall sensor.
7. **Guides, on the bench.** For each of the six:
   - Two short M4 inserts from the slot side (the 4.0 mm long ones; the usual 8 mm ones do not fit).
   - Ream the plunger bore 8 H7 from the inner arc through the 9.2 hole. Push the plunger in the same way. Try one before you ream all six: the plunger's outside tolerance is not published.
   - Slide the steel face in **from the front** and bond it with epoxy. It covers the plunger's hole.
   - Lay in the chisel, back on the steel face. Set 38.10 mm from the edge to the guide with the printed jig. Put in the jaw: **12 x M4 x 10 low head** (2.5 mm key, 0.8 N m).
   A chisel may be 273 mm long at most.
8. Screw the centre cap on: **1 x M6 x 50 socket head** (5 mm key, 2.5 N m). Then put the six guides in from the front: **12 x M4 x 65 socket head** (3 mm key, 0.8 N m).
9. **Stones.** `python3 stinger_run.py --touch-stones`. The three heights should be within 0.5 mm of each other.
10. **Chisels.** `python3 stinger_run.py --calibrate --chambers 0-5`. It measures how each chisel sits and stops if one sits badly.
11. **Camera.** Photograph a ruler at the edge position and write its width in mm as `frame_width_mm`. Hone the 1 in chisel on the 1,000 stone only, look at the score, then finish it and look again. Set `EDGE_LIMIT` and `GLINT_LEVEL` in `stinger_run.py` between the two. Both are guesses until then.
12. **Water, without chisels.** Fill the water drawer. Lay paper over the camera window, the vents of the controller box, the X motor and the supply. Run `SPRAY` twenty times and `RINSE_DRY` five times. **Check:** no wet paper, no drop under the base, the pan drains into the sump. Lift the sump float: the job must pause.
13. **First wet hone.** One chisel, the cheapest: `python3 stinger_run.py --chambers 0`. Stay with it. Stop if the force swings by more than 5 N, if a stone moves, or if anything sounds wrong.
14. **Removal rate.** Weigh that chisel before and after a counted number of strokes and put the result in `tools/cycle_time.py`. Until then the time per chisel is unknown: 2 to 180 minutes.

Last: **drawers.** Slide the sump drawer in from the front. Lift the two suction tubes 45 mm, slide the water drawer in from the back, and push the tubes down until they hang 4 mm over its floor. Before the water drawer comes out, lift them again: they stop it.

### Use and service

- Turn a chamber to the **top** to take its guide out: pitch 0, table at Y 122. Undo its two M4 x 65 screws and pull it straight forward. The jaw screws can only be reached with the guide off.
- Soak the 1,000 stone ten minutes. The other two need a splash.
- A stone that has lost 9 mm is finished. The firmware refuses it.
- Every set: empty the sump, wipe the pan. Every 20 hours: a drop of oil on both lead screws. Every 10 sets: `--flatten`. Every 50 sets: belt, dock screws, play in drum and trunnions. Every half year: steps 4 and 5 again.

## 16. Every screwed joint

| Joint | Screws | Key mm | Torque N m | Lock |
|---|---|---|---|---|
| 24 V relay board + controller box | 4 x M3 x 8 socket head | 2.5 | 0.4 | none |
| 24 V mounting ears + base plate | 4 x M4 x 8 socket head | 3 | 1.8 | Loctite 243 |
| 6004 retainer + cradle rear plate | 3 x M3 x 10 socket head | 2.5 | 0.8 | Loctite 243 |
| AS5600 encoder board + encoder bracket | 4 x M2.5 x 8 socket head | 2 | 0.2 | none |
| HQ camera board + camera back plate | 4 x M2.5 x 8 socket head | 2 | 0.2 | none |
| HX711 board + controller box | 4 x M3 x 8 socket head | 2.5 | 0.4 | none |
| Octopus board + controller box | 4 x M3 x 8 socket head | 2.5 | 0.4 | none |
| Pi Zero 2 W board + node box | 4 x M2.5 x 6 socket head | 2 | 0.2 | none |
| Pi regulator board + controller box | 2 x M2 x 6 socket head | 1.5 | 0.1 | none |
| Raspberry Pi 4 board + controller box | 4 x M2.5 x 8 socket head | 2 | 0.2 | none |
| SG90 servo case + camera housing | 2 x M2 x 6 socket head | 1.5 | 0.1 | none |
| X T8 nut + X nut block | 4 x M3 x 14 socket head | 2.5 | 0.4 | none |
| X bearing retainer + X screw end block | 2 x M3 x 8 socket head | 2.5 | 0.4 | none |
| X limit switch case + Y plate | 2 x M2 x 10 socket head | 1.5 | 0.15 | Loctite 243 |
| X motor bracket + X stepper stepper face + X stepper stepper front cap | 4 x M3 x 8 socket head | 2.5 | 0.4 | none |
| X motor bracket + Y plate | 2 x M4 x 12 socket head | 3 | 0.8 | none |
| X motor splash guard + Y plate | 2 x M3 x 10 socket head | 2.5 | 0.4 | none |
| X nut block + X plate | 2 x M3 x 14 countersunk | 2 | 0.4 | none |
| X plate + X riser | 8 x M3 x 14 countersunk | 2 | 0.4 | none |
| X plate + bed bearing LMK8UU | 16 x M3 x 10 socket head | 2.5 | 0.8 | Loctite 243 |
| X rail 0 MGN12 block + X riser | 8 x M3 x 8 socket head | 2.5 | 0.4 | none |
| X rail 0 MGN12 rail + Y plate | 16 x M3 x 8 socket head | 2.5 | 0.8 | Loctite 243 |
| X rail 1 MGN12 block + X riser | 8 x M3 x 8 socket head | 2.5 | 0.4 | none |
| X rail 1 MGN12 rail + Y plate | 16 x M3 x 8 socket head | 2.5 | 0.8 | Loctite 243 |
| X screw end block + Y plate | 2 x M4 x 12 socket head | 3 | 0.8 | none |
| Y GT2 idler | 1 x M5 x 30 socket head + nut | 4 | 3.5 | Loctite 243 |
| Y belt clamp + Y plate | 2 x M4 x 16 countersunk | 2.5 | 0.8 | none |
| Y limit switch case + base plate | 2 x M2 x 10 socket head | 1.5 | 0.15 | Loctite 243 |
| Y plate + Y rail 0 MGN12 block | 8 x M3 x 6 socket head | 2.5 | 0.8 | Loctite 243 |
| Y plate + Y rail 1 MGN12 block | 8 x M3 x 6 socket head | 2.5 | 0.8 | Loctite 243 |
| Y rail 0 MGN12 rail + base plate | 20 x M3 x 8 socket head | 2.5 | 0.8 | Loctite 243 |
| Y rail 1 MGN12 rail + base plate | 20 x M3 x 8 socket head | 2.5 | 0.8 | Loctite 243 |
| Y stepper stepper face + Y stepper stepper front cap + base plate | 4 x M3 x 10 socket head | 2.5 | 0.8 | Loctite 243 |
| Z T8 nut + Z nut block | 4 x M3 x 10 socket head | 2.5 | 0.8 | Loctite 243 |
| Z bearing retainer + tower top plate | 2 x M3 x 8 socket head | 2.5 | 0.8 | Loctite 243 |
| Z cable chain end pieces + Z cable chain fixed bracket | 2 x M3 x 8 socket head | 2.5 | 0.4 | none |
| Z cable chain end pieces + Z nut block | 2 x M3 x 12 socket head | 2.5 | 0.4 | none |
| Z cable chain fixed bracket + tower upright | 2 x M4 x 10 countersunk | 2.5 | 1.8 | Loctite 243 |
| Z carriage plate + Z rail 0 MGN12 block | 8 x M3 x 6 socket head | 2.5 | 0.8 | Loctite 243 |
| Z carriage plate + Z rail 1 MGN12 block | 8 x M3 x 6 socket head | 2.5 | 0.8 | Loctite 243 |
| Z carriage plate + Z tongue | 2 x M4 x 16 countersunk | 2.5 | 1.8 | Loctite 243 |
| Z carriage plate + yoke beam | 4 x M5 x 16 socket head | 4 | 3.5 | Loctite 243 |
| Z limit switch case + tower cross plate | 2 x M2 x 10 socket head | 1.5 | 0.15 | Loctite 243 |
| Z load cell load cell body + Z nut block + load cell spacer | 2 x M4 x 25 socket head | 3 | 1.8 | Loctite 243 |
| Z load cell load cell body + Z tongue | 2 x M5 x 20 socket head | 4 | 3.5 | Loctite 243 |
| Z motor spacers 50 + Z stepper stepper face + Z stepper stepper front cap + tower top plate | 4 x M3 x 60 socket head | 2.5 | 0.8 | Loctite 243 |
| Z rail 0 MGN12 rail + tower cross plate | 14 x M3 x 8 socket head | 2.5 | 0.8 | Loctite 243 |
| Z rail 1 MGN12 rail + tower cross plate | 14 x M3 x 8 socket head | 2.5 | 0.8 | Loctite 243 |
| air jet holder + bridge beam + heat-set inserts M4 | 2 x M4 x 22 socket head | 3 | 0.8 | none |
| air pump cradle + base plate | 2 x M4 x 10 socket head | 3 | 0.8 | none |
| back tongue + holder rod + holder spring | 2 x M4 x 16 countersunk | 2.5 | 1.8 | Loctite 243 |
| base plate | 10 x M4 x 20 countersunk + nut | 2.5 | 1.8 | Loctite 243 |
| base plate + base stiffener | 16 x M5 x 12 countersunk | 3 | 3.5 | Loctite 243 |
| base plate + controller box + controller box spacers | 4 x M4 x 16 countersunk | 2.5 | 0.8 | none |
| base plate + drain hose clip | 2 x M3 x 6 socket head | 2.5 | 0.8 | Loctite 243 |
| base plate + foot | 4 x M6 x 20 countersunk | 4 | 2.5 | none |
| base plate + mist pump stand | 4 x M4 x 10 countersunk | 2.5 | 0.8 | none |
| base plate + pump drip hood | 3 x M4 x 8 socket head | 3 | 0.8 | none |
| base plate + rinse pump stand | 4 x M4 x 10 countersunk | 2.5 | 0.8 | none |
| base plate + sump drawer rail | 6 x M3 x 6 countersunk | 2 | 0.8 | Loctite 243 |
| base plate + water drawer rail | 6 x M3 x 6 countersunk | 2 | 0.8 | Loctite 243 |
| bed plate | 4 x M3 x 14 countersunk + nut | 2 | 0.8 | Loctite 243 |
| bed plate + bed rod + bed spring | 4 x M4 x 16 countersunk | 2.5 | 1.8 | Loctite 243 |
| bridge beam | 4 x M3 x 20 socket head + nut | 2.5 | 0.8 | Loctite 243 |
| bridge beam + camera bracket + heat-set inserts M4 | 2 x M4 x 22 socket head | 3 | 0.8 | none |
| bridge beam + camera bracket + heat-set inserts M4 | 2 x M4 x 25 socket head | 3 | 0.8 | none |
| bridge beam + heat-set inserts M4 + rinse jet holder | 2 x M4 x 22 socket head | 3 | 0.8 | none |
| bridge beam + node box | 4 x M3 x 10 socket head | 2.5 | 0.4 | none |
| bridge leg + heat-set inserts M4 + manifold bracket | 4 x M4 x 16 socket head | 3 | 0.8 | none |
| camera back plate + camera housing + heat-set inserts M3 | 4 x M3 x 10 socket head | 2.5 | 0.4 | none |
| camera bezel + camera housing | 4 x M3 x 16 countersunk | 2 | 0.4 | none |
| camera bracket + camera housing + heat-set inserts M4 | 4 x M4 x 12 socket head | 3 | 0.8 | none |
| camera focus cover + camera housing | 2 x M3 x 10 socket head | 2.5 | 0.4 | none |
| centre cap + drum front flange | 1 x M6 x 50 socket head | 5 | 2.5 | none |
| controller box + controller fan frame | 4 x M3 x 16 socket head + nut | 2.5 | 0.4 | none |
| controller box + controller lid + heat-set inserts M3 | 4 x M3 x 12 socket head | 2.5 | 0.4 | none |
| controller box + controller vent hood | 2 x M3 x 10 socket head | 2.5 | 0.4 | none |
| cradle cheek | 10 x M4 x 25 socket head + nut | 3 | 1.8 | Loctite 243 |
| cradle cheek | 2 x M5 x 25 socket head + nut | 4 | 3.5 | Loctite 243 |
| cradle cheek + trunnion drive shaft | 4 x M5 x 12 socket head | 4 | 3.5 | Loctite 243 |
| cradle cheek + trunnion idle shaft | 4 x M5 x 12 socket head | 4 | 3.5 | Loctite 243 |
| cradle front plate + drum motor spacer + geneva stepper stepper face | 4 x M3 x 18 socket head | 2.5 | 0.8 | Loctite 243 |
| cradle front plate + geneva sensor pad | 1 x M3 x 10 socket head | 2.5 | 0.4 | none |
| cradle rear plate + flattening carrier | 4 x M5 x 20 socket head | 4 | 3.5 | Loctite 243 |
| drum front flange + guide wedge 0 | 2 x M4 x 65 socket head | 3 | 0.8 | none |
| drum front flange + guide wedge 1 | 2 x M4 x 65 socket head | 3 | 0.8 | none |
| drum front flange + guide wedge 2 | 2 x M4 x 65 socket head | 3 | 0.8 | none |
| drum front flange + guide wedge 3 | 2 x M4 x 65 socket head | 3 | 0.8 | none |
| drum front flange + guide wedge 4 | 2 x M4 x 65 socket head | 3 | 0.8 | none |
| drum front flange + guide wedge 5 | 2 x M4 x 65 socket head | 3 | 0.8 | none |
| drum rear plate + geneva hub + geneva wheel | 3 x M3 x 50 socket head | 2.5 | 0.8 | Loctite 243 |
| encoder bracket + yoke arm left | 2 x M3 x 14 socket head | 2.5 | 0.4 | none |
| flattening carrier | 6 x M5 x 20 socket head + nut | 4 | 3.5 | Loctite 243 |
| geneva crank + geneva driver hub + geneva locking disc | 2 x M2.5 x 16 socket head | 2 | 0.35 | Loctite 243 |
| geneva driver hub | 1 x M3 x 6 set screw | 1.5 | 0.8 | Loctite 243 |
| geneva home magnet 8x3 + geneva wheel | 1 x M3 x 6 countersunk | 2 | 0.8 | Loctite 243 |
| geneva hub | 2 x M5 x 8 set screw | 2.5 | 3.5 | Loctite 243 |
| guide wedge 0 + moving jaw 0 | 2 x M4 x 10 low head | 2.5 | 0.8 | none |
| guide wedge 1 + moving jaw 1 | 2 x M4 x 10 low head | 2.5 | 0.8 | none |
| guide wedge 2 + moving jaw 2 | 2 x M4 x 10 low head | 2.5 | 0.8 | none |
| guide wedge 3 + moving jaw 3 | 2 x M4 x 10 low head | 2.5 | 0.8 | none |
| guide wedge 4 + moving jaw 4 | 2 x M4 x 10 low head | 2.5 | 0.8 | none |
| guide wedge 5 + moving jaw 5 | 2 x M4 x 10 low head | 2.5 | 0.8 | none |
| heat-set inserts M3 + node box + node box lid | 4 x M3 x 10 socket head | 2.5 | 0.4 | none |
| manifold bracket + mist manifold | 4 x M3 x 16 socket head | 2.5 | 0.4 | none |
| mist pump pump flange | 2 x M4 x 14 socket head + nut | 3 | 1.8 | Loctite 243 |
| node box + node regulator board | 2 x M2 x 6 socket head | 1.5 | 0.1 | none |
| pitch worm drive NEMA 23 motor motor front cap + pitch worm drive NMRVS30 40:1 reducer motor adapter flange | 4 x M5 x 12 socket head | 4 | 3.5 | Loctite 243 |
| pitch worm drive NMRVS30 40:1 reducer housing + reducer flange plate | 4 x M6 x 12 socket head | 5 | 6 | Loctite 243 |
| reducer flange plate + yoke arm right | 4 x M5 x 16 socket head | 4 | 3.5 | Loctite 243 |
| rinse pump pump flange | 2 x M4 x 14 socket head + nut | 3 | 1.8 | Loctite 243 |
| tower top plate | 6 x M4 x 20 socket head + nut | 3 | 1.8 | Loctite 243 |
| tower upright | 8 x M4 x 20 socket head + nut | 3 | 1.8 | Loctite 243 |
| yoke arm left | 4 x M4 x 25 socket head + nut | 3 | 1.8 | Loctite 243 |
| yoke arm right | 4 x M4 x 25 socket head + nut | 3 | 1.8 | Loctite 243 |
