# Stinger r15: build guide

**Checked in CAD on 2 Jan 2027, not built. Nothing ordered. Get live quotes and alican's yes before ordering.** `ORDER.md` says in which order to buy, and what to measure before you cut. Nothing in this guide has been bench tested. The order of work was replayed in the CAD: every part has a way in at its step, and every screw a tool that reaches it.

This is the only build guide. The older ones are in `superseded/`. It is made by `tools/make_package.py`, and its screw counts are read from the CAD model, so do not edit it by hand: change `tools/docs/BUILD.md`.

## 1. How to read this guide

- **Front** is the bridge and camera side (+Y). **Back** is the tower side. You stand at the back and look to the front: **left** is -X, **right** is +X.
- Screws are written as **count x size head** (key, torque, threadlocker). All screws are A2 stainless. There are 503 of them; section 16 lists every joint.
- **All torques are ASSUMED.** They are about half of what the screw can take, and far less where a printed part is in the joint. Nobody has tested them. Stop when the joint is closed and the screw does not turn with light pressure.
- Threadlocker: Loctite 243 on a screw in metal. None on a screw that touches a printed part: it can crack plastic. Loctite 638 (retaining compound) only where the text names it.
- A number marked **ASSUMED** was never measured or published. Measure it on your part before you rely on it. `MEASURE_ME.md` has them all in one list.
- **Check** lines are gates. Do not go on until the check passes.
- Guide numbering: guide faces (`guide_face_0` to `guide_face_5`) count from the narrow end: 0 is 1/4 in, 5 is 1 in. Guide wedges and jaws count the other way, by drum chamber: 0 holds the 1 in chisel, 5 the 1/4 in. The 1/2 in chisel takes `guide_face_2`, `guide_wedge_3` and `moving_jaw_3`.

Safety: **a wood block goes under the head before your hands do**, also with the power off: until the hold test (step 15.3) nobody knows that the Z screw holds the 22 kg head by itself. Unplug the machine before you work on it. The e-stop cuts the motors and pumps, not the two Raspberry Pi boards. Wear gloves when you handle the laser-cut plates before deburring, and when you handle a chisel.

## 2. Parts and tools

| What | Where |
|---|---|
| Laser-cut and bent metal, 36 files | `scs/` |
| Turned and milled parts, 16 files | `cnc/`, drawings in `drawings/` |
| Bars, rods and angles you saw to length | `stock/STOCK.csv` |
| Prints, 42 files, 54 pieces | `print/PRINTS.csv` has material, face on the bed and what to do after printing |
| Acrylic drawers, camera window, 8 drilling jigs | `laser/`, `jigs/` |
| Everything you buy | `bom_v6.csv` |

Tools: metric hex keys 1.5 to 5 mm with ball ends, torque driver 0.1 to 6 N m, drill press, centre punch, drills 1.6, 2.5, 2.6, 3.3, 3.4, 4.0, 4.2, 4.5, 5.0, 5.5, 5.8 and 7.8 mm, 90 degree countersink, counterbores for M3 (6.5), M5 (9.5) and M2.5 (5.0), taps M2, M2.5, M3, M4, M5, M6, 10-32 UNF and 1/8 NPT, reamers 6 H7 and 8 H7, calipers, micrometer, feeler gauges, dial indicator, machinist's square, digital angle gauge (0.05 degree), soldering iron with an insert tip, crimper, multimeter, a 1 kg and a 5 kg weight, two 8 mm spanners, 240 paper, PTFE thread tape, a wood block about as high as the gap under the head.

## 3. Hand work on the parts

Do all of this before you assemble anything. `DRILL_AND_TAP.md` lists every operation by part and face. Mark the front face of each part first.

1. **Drill what the laser cannot.** 37 holes are not in the cut files, because they are smaller or closer to an edge than SendCutSend cuts. Lay the acrylic jig on the plate, flush with its edges, clamp it, and centre-punch through each hole. Then drill on a drill press. `drill_table.csv` has the coordinates. The holes of the cradle cheek are per plate: drill both cheeks alike. Use the lead screw nut itself as the jig for the four holes of the Z nut block.

| Plate | Holes by hand |
|---|---|
| Y_plate_0.250in | 2 x 1.6 |
| Z_nut_block_0.313in | 4 x 2.5 |
| Z_tongue_0.500in | 1 x 5.5 |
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
6. **Prints.** Tap the holes that `PRINTS.csv` names. The small posts under the circuit boards need no tap: drive each screw in once by hand, straight, before the board goes on (`DRILL_AND_TAP.md` lists them). Melt the heat-set inserts in with the iron at about 230 C, flush or 0.2 mm below the face. Let them cool before you touch them.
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
6. Screw the magnet to the Geneva wheel, **south face outward to the sensor**: **1 x M3 x 6 countersunk** (2 mm key, 0.8 N m, Loctite 243). Use a 1.5 mm feeler (1.00 and 0.50 together) later to see that it clears.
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
10. **Safety link and load cell.** The link is a loose bolt beside the load cell. It catches the head if the cell breaks.
   - Push the hex screw **up** through the tongue's 5.5 hole: **1 x M5 x 50 hex head** with nut (8 mm spanner, 3.5 N m, Loctite 243). Run its plain nut down on the tongue and tighten it. Then run the first nyloc nut down and lay a washer on it.
   - Lower the load cell with the nut block over the screw and onto the tongue, arrow down. Screw the cell on from below: **2 x M5 x 20 socket head** (4 mm key, 3.5 N m, Loctite 243).
   - Put the second washer and nyloc nut on top. Leave both nyloc nuts loose, about 1 mm away from the nut block. Step 15.4 sets the gaps: 0.20 mm above, 0.80 mm below.

   While both gaps are open, only the cell joins the carriage to the screw. If anything else touches, the cell reads wrong.
11. Screw the cable chain's fixed bracket to the right upright on the bench: **2 x M4 x 10 countersunk** (2.5 mm key, 1.8 N m, Loctite 243). Do it before the chain links go in.
12. Push the right upright in from the right, over the tab of the nut block. Fit its screws. Put the top plate on: **6 x M4 x 20 socket head** with nut (3 mm key, 1.8 N m, Loctite 243).
13. **Z screw.** From below, on the screw: lower collar, lower shim, then up through the 608 bearing in the top plate. Close it with the retainer: **2 x M3 x 8 socket head** (2.5 mm key, 0.8 N m, Loctite 243). Then the upper shim and the upper collar. Push the two collars together until the screw has no play, and tighten them.
14. Fit the coupler, the four 50 mm spacers and the Z motor (17HS24-2104S, the 60 mm long one): **4 x M3 x 60 socket head** (2.5 mm key, 0.8 N m, Loctite 243).
15. Put one drop of ISO 32 machine oil on the **bronze** nut. A dry nut can stall the motor. No PTFE oil, grease or spray, and no PTFE-lined nut: the head would run down when the power is off.
16. Screw the yoke beam to the carriage plate: **4 x M5 x 16 socket head** (4 mm key, 3.5 N m, Loctite 243).

**Check:** turn the coupler by hand from the bottom to the top. The carriage runs free, and the Z end stop clicks before the nut block meets the end of its slot.

## 8. Cradle into the yoke

Get a second person, or stand the cradle on a box. The chisel guides stay off.

1. Slide the drum on the axle from the front until the Geneva wheel meets the crank pin. Turn the crank until the drum sits. Then tighten the two set screws of the hub on the flats of the axle: **2 x M5 x 8 set screw** (2.5 mm key, 3.5 N m, Loctite 243).
2. Push the 6201 bearing into the left arm with Loctite 638, flush with the inside face. Screw the arm to the left end of the beam: **4 x M4 x 25 socket head** with nut (3 mm key, 1.8 N m, Loctite 243).
3. Lift the cradle level and slide its left shaft into the bearing.
4. **Bench.** Screw the reducer to its flange plate: **4 x M6 x 12 socket head** (5 mm key, 6 N m, Loctite 243). The thread depth of 11 mm in the reducer is **ASSUMED**: measure it first. Then screw the right arm to the flange plate from the inside: **4 x M5 x 16 socket head** (4 mm key, 3.5 N m, Loctite 243).
5. Put Loctite 638 on the outer ring of the 6002. Slide the right arm with the reducer over the key and the bearing, and screw it to the beam: **4 x M4 x 25 socket head** with nut (3 mm key, 1.8 N m, Loctite 243).
6. Put the input sleeve (11 to 6.35 mm) in the reducer. Put the motor's shaft in it and turn the motor by hand until the cradle is level. Screw the NEMA 23 to the input flange from the motor's side, past its corners: **4 x M5 x 12 socket head** (4 mm key, 3.5 N m, Loctite 243). You need a hex key with a 74 mm arm. **Look at the real flange first.** The CAD takes it as threaded M5 (**ASSUMED**); if its holes are plain, use M5 x 16 with washers and nuts.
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
4. Fix the four rods under the bed plate with their springs: **4 x M4 x 16 countersunk** (2.5 mm key, 1.8 N m, Loctite 243). Measure the springs first: free length 32.0 mm, all equal within 0.3 mm, and closed up they must be 8.3 mm or shorter.

Leave the bed off until the bridge is complete (step 11.10).

## 11. Bridge and camera

1. **Manifold.** Screw three flat-fan nozzles (1/8 NPT, two turns of PTFE tape) and one 10-32 barb into the manifold. Blow through it. Screw the two straps on: **4 x M3 x 16 socket head** (2.5 mm key, 0.4 N m). Put it between the legs: **4 x M4 x 16 socket head** (3 mm key, 0.8 N m). Screw six barbs with gaskets into the left leg.
2. **Camera housing.** Screw the housing to its bracket, from the inside: **4 x M4 x 12 socket head** (3 mm key, 0.8 N m). Fit the servo in its pocket: **2 x M2 x 6 socket head** (1.5 mm key, 0.1 N m).
3. Put the LED ring, the spacer ring and the 2 mm window in the bezel, and screw it on: **4 x M3 x 16 countersunk** (2 mm key, 0.4 N m).
4. Put the splash cover on the servo's horn with the two screws that came with the servo. Do not press the horn on yet: step 14.7 sets its angle.
5. Screw the HQ camera to the back plate: **4 x M2.5 x 8 socket head** (2 mm key, 0.2 N m). Fit the 16 mm lens. Push it into the housing: **4 x M3 x 10 socket head** (2.5 mm key, 0.4 N m). Fit the focus cover last: **2 x M3 x 10 socket head** (2.5 mm key, 0.4 N m).
6. **Jets.** Screw a nozzle (PTFE tape) and a barb into the rinse block and into the air block.
7. **Node box.** On the beam: **4 x M3 x 10 socket head** (2.5 mm key, 0.4 N m). Pi Zero: **4 x M2.5 x 6 socket head** (2 mm key, 0.2 N m). Regulator: **2 x M2 x 6 socket head** (1.5 mm key, 0.1 N m). Solder the wires by `NODE_WIRING.md`; no pin header fits. Close the lid: **4 x M3 x 10 socket head** (2.5 mm key, 0.4 N m).
8. **Back tongue, before the camera and the jets.** Stick the DMT 6 in plate under the tongue, diamond face down, and the 8 mm felt beside it, both with VHB 5952. Screw in the two holder rods with their springs: **2 x M4 x 16 countersunk** (2.5 mm key, 1.8 N m, Loctite 243). Lower the beam over the rods and put a clamp collar on each.
9. Hang the camera: **2 x M4 x 22 socket head** (3 mm key, 0.8 N m) and **2 x M4 x 25 socket head** (3 mm key, 0.8 N m). Hang the two jets: **4 x M4 x 22 socket head** (3 mm key, 0.8 N m). Put the beam on the legs: **4 x M3 x 20 socket head** with nut (2.5 mm key, 0.8 N m, Loctite 243).
10. **Bed on.** Lower the bed's rods through the bearings. Put a clamp collar on each rod, and push it up until the spring is 16 mm long (**ASSUMED**: this sets about 5 N of preload for the whole bed). All four alike.
11. **Tubes on the bridge**, silicone 2 x 4. The three ports in the left leg are, from the back (tower side): mist, rinse, air. Inside the leg: back port to the manifold, middle port to the rinse jet (left), front port to the air jet (right, up and along the beam). Tie them to the beam with small cable ties, loose enough that the tube stays round. Blow through each from the outer barb: air comes out of the right nozzle only.

**Check:** press the middle of the bed with 30 N (3 kg). It goes down about 4 mm and comes back level. About 4 N lifts it off its stops.

## 12. Pan and stones

1. Clean the pan's underside and the bed with isopropyl alcohol. Stick the pan down with the F9473PC film. Seal the four open corners with neutral-cure silicone. Wait a day.
2. Lay in the three rubber pads, the stones and the six printed stops. Front to back order: see `firmware/poses.json`; stone 0 is the 1,000.
3. Push the drain hose on the pan's outlet, through its two clips, to the sump.

## 13. Electronics

Follow `WIRING.md` for every pin. It is checked against the firmware. Cable lengths are in `cable_schedule.csv`.

1. Screw the supply to the base: **4 x M4 x 8 socket head** (3 mm key, 1.8 N m, Loctite 243). Check its label: HLG-185H-**24A**.
2. Screw the controller box on its four 8 mm spacers: **4 x M4 x 16 countersunk** (2.5 mm key, 0.8 N m). Its vents face away from the stones. Fit the fan: **4 x M3 x 16 socket head** with nut (2.5 mm key, 0.4 N m), and the hood: **2 x M3 x 10 socket head** (2.5 mm key, 0.4 N m).
3. Set the driver jumpers **before** the Octopus goes in: four under the Z and the pitch driver (TMC5160T Pro, SPI), one under X, Y and Geneva (TMC2209, UART). Take the DIAG jumpers off. **USB power jumper ("MCU power jumper", Octopus manual 4.3): take the cap off and leave it off.** With it on, the board stays alive from the Pi when you press the e-stop. Push the drivers in. **Read the pin names: a driver put in backwards burns.** Stick the heatsinks on.
4. Plug the USB-C lead into the Octopus now. There is no room afterwards. Its plug may be 27 mm long at most.
5. Screw the boards in. Octopus: **4 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). Pi 4: **4 x M2.5 x 8 socket head** (2 mm key, 0.2 N m). Relay: **4 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). HX711: **4 x M3 x 8 socket head** (2.5 mm key, 0.4 N m). Regulator: **2 x M2 x 6 socket head** (1.5 mm key, 0.1 N m).
6. Fit the five M20 glands and the e-stop in the lid.
7. Fit the pump stands first: **8 x M4 x 10 countersunk** (2.5 mm key, 0.8 N m), then the pumps: **4 x M4 x 14 socket head** with nut (3 mm key, 1.8 N m, Loctite 243). Screw down the air pump's cradle: **2 x M4 x 10 socket head** (3 mm key, 0.8 N m), and tie the air pump in. Put the drip hood over them: **3 x M4 x 8 socket head** (3 mm key, 0.8 N m).
   **Tubes, silicone 2 x 4.** First mark each pump and its tube: mist, rinse, air. Suction: put a barb joiner in the inlet side of each water pump and run a tube from it over the supply, down through the hole above the water drawer. Delivery: run a tube from each pump to the outer barb with the same name on the left leg. The air pump's nipple is about 4.8 mm thick: join it with the 4 to 2 mm reducer and a short piece of 4 x 6 tube. A water pump drives its inlet or its outlet by its polarity: step 15.10 shows if one runs backwards; then swap its two wires.
   Leave enough slack: move the table by hand to all four corners. No tube may pull, kink or touch a stone.
8. Hang the cable chain: one end piece under the shelf of its bracket, the other under the tab of the Z nut block: **2 x M3 x 8 socket head** (2.5 mm key, 0.4 N m) and **2 x M3 x 12 socket head** (2.5 mm key, 0.4 N m). Drill the end pieces 2.5 and tap them M3, with the bracket and the block as the guides. Lead all cables of the head and the table through it. Move the head and the table by hand to every end: no cable may pull.
9. **Supply wiring.** Mains goes to the supply through the fused inline connector, never into the box. 24 V goes to the relay, then to the Octopus. The Pi regulator and the camera node branch off **before** the relay, each with its own 2 A fuse.
10. Close the lid: **4 x M3 x 12 socket head** (2.5 mm key, 0.4 N m).

**Check before power, with a multimeter:** each motor has two coils of 1 to 3 ohm and no contact between them or to the case. Plus and minus 24 V are not shorted. Sump float: closed while it hangs down. Water float: **open** while the drawer is empty, closed when you lift it by hand. The end stops are closed when free (contacts C and NC). The e-stop opens the relay's coil circuit.

**Check at first power, motor connectors out:** the supply shows 24.0 V. Each regulator shows 5.0 to 5.2 V. Press the e-stop: the Octopus goes dark, the Pi stays on. If the Octopus stays lit, its USB power jumper is still on. Then switch off, wait until the supply's light is out, and plug the motors in. Never plug or unplug a motor with the power on: it kills the driver.

## 14. Firmware

1. **Pi 4.** Write Raspberry Pi OS Lite (64 bit) to the card with Raspberry Pi Imager. Install Klipper, Moonraker and Mainsail with KIAUH. Klipper must be from 2025 or later, because it needs `[load_cell]`.
2. **Octopus.** On the Pi: `cd ~/klipper && make menuconfig`. Choose STM32, STM32F446, 32 KiB bootloader, 12 MHz crystal, USB on PA11/PA12. Run `make`. Copy `out/klipper.bin` to an empty FAT32 card as `firmware.bin`. Put the card in the Octopus and switch it on. After ten seconds the file is called `FIRMWARE.CUR`.
3. `ls /dev/serial/by-id/` shows the board's name. Write it in `printer.cfg` at `serial:`.
4. Copy everything in `firmware/` to `~/printer_data/config/`. Copy `firmware/stinger_guard.py` also to `~/klipper/klippy/extras/`: without it Klipper stops with a config error. The positions in `poses.json` belong to one version of the CAD; the package script checked that they match. Run `pip install requests smbus2 pillow numpy`. Switch I2C on with `sudo raspi-config`.
5. Restart Klipper. Mainsail must show no error. After every press of the e-stop: release it, run `FIRMWARE_RESTART`, and home again. Klipper says that it lost the board; that is normal.
6. **Camera node.** Write Raspberry Pi OS Lite to the second card, host name `stinger-cam`, with your WiFi. Install `python3-picamera2`, `gpiozero` and `rpi_ws281x`. Run `camera_node.py` as root from a systemd unit.
7. Switch the node on. The servo turns to -50 degrees. Now push the horn on so that the flap covers the window, and put its screw in. Open `http://stinger-cam.local:8080/cover?state=open`: the flap must swing clear of the window.
8. Dry run on the Pi, no motion: `python3 stinger_run.py --chambers 0-5 --dry`.

Motor currents, already set: X 1.2 A, Y 1.7 A, pitch 2.1 A, Geneva 1.2 A. Z has two: **1.0 A** for start, jogs and homing, and 1.85 A, which only `stinger_run.py` switches on for a job. Do not raise any of them: at 1.85 A the Z winding is calculated at 124 C of its 130 C limit.

## 15. Calibration and the first wet test

Steps 1 to 10 **without chisels**. Keep one hand on the e-stop. **Never put a hand under the head without a wood block there.**

1. **Load cell alive.** With the head hanging free, run `LOAD_CELL_DIAGNOSTIC`. It must count samples, without errors. From here on the firmware stops everything when the load on the head changes by more than 150 N.
2. **Directions and end stops.** Motors off. Turn the Z screw by hand until the head hangs at least 30 mm above everything. Put a wood block under it with 10 mm of air. Push the table to the middle. The cradle still stands level from step 8.6. If it does not, run `MANUAL_STEPPER STEPPER=pitch SET_POSITION=0` and `MANUAL_STEPPER STEPPER=pitch MOVE=5 SPEED=2` (or -5) until it does. Then run `python3 stinger_run.py --check-directions`.
   It moves one axis at a time, slowly: Z 2 mm, Y and X 5 mm, pitch 5 degrees, drum one step. Each time it asks which way it went. **Say what you saw, not what you think is right.** Then it asks you to hold each end stop with a finger. If an axis is reversed, it names the line in `printer.cfg`: add or remove the `!`. Then run `FIRMWARE_RESTART` and start this step again.
   `G28` is locked until everything passes. It locks again if you change one of those pins. The sign of the pitch encoder is found and saved here too.
3. **E-stop hold test.** Head hanging free, block 5 mm under it. Draw one pencil line across the Z coupler and the motor face. Press the e-stop. Tap the tower ten times with a screwdriver handle. Wait ten minutes. **The line must not have moved at all.** If it has: stop, and change the nut or the oil. Do this test again after step 12, with the six chisels in, and after every change of nut or oil. Release the e-stop, run `FIRMWARE_RESTART`.
4. **Safety link gaps.** The link is the M5 x 50 screw beside the load cell (step 7.9). The head is complete and hangs free on the screw. Hold the nuts with two 8 mm spanners and set:
   - **Above: 0.20 mm** between the upper nyloc nut and the washer that lies on the nut block. A 0.15 feeler goes in, a 0.25 does not.
   - **Below: 0.80 mm** between the nut block and the washer that lies on the lower nyloc nut. A 0.75 feeler goes in, a 0.85 does not.

   Run `LOAD_CELL_DIAGNOSTIC` before and after: the reading must not change when you turn the nuts. Then push the head up and pull it down by hand: both gaps stay open. In a hard jam the link takes the load before the cell breaks. Its stiffness is calculated, not measured (**ASSUMED**).
   Only when steps 3 and 4 are good, set `z_hold_tested` to `true` in `calibration.json`. Until then the firmware only homes, with Z at 1.0 A; every other job refuses.
5. **Homing.** `G28`. The order is Y to the front, Z up, then X. Ends: X -111, Y 122, Z 436 mm. If Z stops on the way with "No trigger", the nut is too stiff for 1.0 A: oil it and look for rubbing. Do not raise the current.
6. **Load cell.** Head hanging free: `LOAD_CELL_CALIBRATE`, then `TARE`. Hang 5 kg on the yoke, `CALIBRATE GRAMS=5000`, `ACCEPT`, `SAVE_CONFIG`. Klipper restarts: run `G28` again. Check with 1 kg: within 10 g. Then push **up** under the cradle by hand (block in place): the force must read **positive**. If not, change `sensor_orientation`.
7. **Pitch zero.** Make guide 0 ready first, without its jaw: step 11, first three points. **The glue under its steel face must be hard.** Put it in chamber 0. Lay the angle gauge on the base and zero it, then lay it on the guide's steel face. Turn the pitch with `MANUAL_STEPPER STEPPER=pitch SET_POSITION=0` and then `MANUAL_STEPPER STEPPER=pitch MOVE=1 SPEED=2` (other numbers as needed, counted from where the cradle stood) until the gauge reads 0.00. Run `python3 stinger_run.py --encoder` and write the angle it prints as `as5600_zero` in `calibration.json`. Turn to 25 and 30 degrees in the same way: `--encoder` must agree with the gauge within 0.1. Write what is left under `pose_trim_deg`: `hone` is 25 degrees, `micro` is 30.
8. **Safe start.** `python3 stinger_run.py --home`. It homes, sets the pitch and finds drum chamber 0 with the Hall sensor.
9. **Drawers and water.** Slide the sump drawer in from the front. Lift the two suction tubes 45 mm, slide the water drawer in from the back, and push the tubes down until they hang 4 mm over its floor. Put the drain hose over the sump. Plug in both floats. Fill the water drawer until its float lifts. Run `RESUME_JOB` once: it refuses while a float still reads wrong.
10. **Splash test.** Lay paper over the camera window, the vents of the controller box, the X motor and the supply. Run `SPRAY` twenty times and `RINSE_DRY` five times. **Check:** no wet paper, no drop under the base, the pan drains into the sump. Pull the sump drawer out a little and lift its float with a finger: Mainsail must say that the sump is full. Let it down, push the drawer in and run `RESUME_JOB`.
11. **Guides, on the bench.** For each of the six:
   - Melt in two short M4 inserts from the slot side (the 4.0 mm long ones; the usual 8 mm ones do not fit).
   - Ream the plunger bore 8 H7 from the inner arc through the 9.2 hole. Push the plunger in the same way. Try one before you ream all six: the plunger's outside tolerance is not published.
   - Scuff the steel face's back with 240 paper. Slide it in **from the front** and bond it with slow epoxy (Devcon 2 Ton). It covers the plunger's hole. Wait until it is hard.
   - Lay in the chisel, back on the steel face. Set 38.10 mm from the edge to the guide with the printed jig. Put in the jaw with its **two slots up, towards the chisel's back**: **12 x M4 x 10 low head** (2.5 mm key, 0.5 N m). **0.5 N m and not more:** the plastic behind the insert is 1 mm thick. No packing is needed for any blade thickness.

   A chisel may be 273 mm long at most.
12. Screw the centre cap on: **1 x M6 x 50 socket head** (5 mm key, 2.5 N m). Then put the six guides in from the front: **12 x M4 x 65 socket head** (3 mm key, 0.8 N m). **Do the hold test of step 3 again now.** Then run `python3 stinger_run.py --home`.
13. **Stones.** `python3 stinger_run.py --touch-stones`. It uses the 1 in chisel in chamber 0. The three heights should be within 0.5 mm of each other.
14. **Chisels.** `python3 stinger_run.py --calibrate --chambers 0-5`. It measures how each chisel sits and stops if one sits badly.
15. **Camera scale.** Open the cover and switch the ring on: `http://stinger-cam.local:8080/cover?state=open` and `http://stinger-cam.local:8080/ring?on=1`. Take the focus cover off. Hold a steel ruler square to the lens, about 205 mm in front of it: that is where a chisel's edge stands. Look at `http://stinger-cam.local:8080/still.jpg`, turn the focus ring until the ruler is sharp, lock the ring and put the cover back. The picture should be about 84 mm wide. Write the real width in mm as `frame_width_mm` in `calibration.json`.
16. **First wet hone.** Z runs at 1.85 A during a job. In a hard jam on metal it can pull up to about 1,100 N, and the firmware's guard is too slow for that: only the safety link holds. **Do not reach into the machine during a job.** Use the 1 in chisel, and a cheap one: `python3 stinger_run.py --chambers 0`. Stay with it. Stop if the force swings by more than 5 N, if a stone moves, or if anything sounds wrong.
17. **Camera limits.** The run prints `edge_score`, and keeps it in the `runs` folder. Look at that edge with a loupe. Then repeat the run with a copy of `stinger_run.py` in which only the first line of `PLAN` is left (the 1,000 stone): that gives the score of an unfinished edge. Set `EDGE_LIMIT` in `stinger_run.py` between the two. If both scores are alike, change `GLINT_LEVEL` first. Both are guesses until then.
18. **Removal rate.** Weigh that chisel before and after a counted number of strokes and put the result in `tools/cycle_time.py`. Until then the time per chisel is unknown: 2 to 180 minutes.

### Speeds to avoid

Calculated, not measured: at these speeds a motor shakes a plate near its own frequency.

| Axis | Avoid | Use |
|---|---|---|
| X | 12.5 to 40 mm/s | the firmware's 30 is tolerable, because the moves are short and the blade is off the stone. 12 or less if it shakes |
| Y | 4 to 25.7 and 36 to 85 mm/s | **26 to 35 mm/s (F1600 to F2100)** |
| Z | 0.3 to 1.7 and 11.3 to 18 mm/s | 2, or 10 |
| Pitch | 1.1 to 7.2 and 10.1 to 20 degrees/s | 7.5 to 10, or 1 and less |
| Drum (motor crank) | 9 to 55 degrees/s | 56 to 60 |

The firmware hones at 60 mm/s (`F3600`), travels at 50 (`F3000`) and wipes at 20 (`F1200`): all three are in the range to avoid. Try the first hone as it is, with a hand on the base plate. If it shakes or hums, write `F2100` for `F3600` and `F1800` for `F1200` in `stinger_run.py`. Honing then takes about 1.7 times as long.

### Use and service

- Turn a chamber to the **top** to take its guide out: pitch 0, table at Y 122. Undo its two M4 x 65 screws and pull it straight forward. The jaw screws can only be reached with the guide off.
- **Before the water drawer comes out, lift the two suction tubes 45 mm.** They reach down into it and stop it. The sump drawer comes out to the front at any time.
- **If `stinger_run.py` is killed during a job,** Z stays at 1.85 A. Run `FIRMWARE_RESTART` or `G28` before you touch anything.
- Soak the 1,000 stone ten minutes. The other two need a splash.
- A stone that has lost 9 mm is finished. The firmware refuses it.
- Every set: empty the sump, wipe the pan. Every 20 hours: a drop of oil on both lead screws. Every 10 sets: `--flatten`. Every 50 sets: belt, dock screws, play in drum and trunnions. Every half year: steps 15.3, 15.4, 15.6 and 15.7 again.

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
| Z nut block + Z tongue | 1 x M5 x 50 hex head + nut | 8 | 3.5 | Loctite 243 |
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
| guide wedge 0 | 2 x M4 x 10 low head | 2.5 | 0.5 | none |
| guide wedge 1 | 2 x M4 x 10 low head | 2.5 | 0.5 | none |
| guide wedge 2 | 2 x M4 x 10 low head | 2.5 | 0.5 | none |
| guide wedge 3 | 2 x M4 x 10 low head | 2.5 | 0.5 | none |
| guide wedge 4 | 2 x M4 x 10 low head | 2.5 | 0.5 | none |
| guide wedge 5 | 2 x M4 x 10 low head | 2.5 | 0.5 | none |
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
