# Stinger r14 bench tests: measure the two biggest guesses (Dec 2026)

Nothing here needs the Stinger built. Two numbers in the design are assumed, not measured:

1. **How hard the stone drags on the chisel** during a honing stroke. The Y stroke drive is checked against 6, 9 and 15 N (friction coefficient 0.2 to 0.5 times a 30 N hone force). No one publishes it for HSS on an Ohishi stone. (`STAGE_LOADS.md`, `stinger_r14.verify.json`)
2. **How fast the stone removes steel.** Nobody publishes it, so `CYCLE_TIME.md` can only say 2 to 180 minutes per chisel.

Tests 1 and 2 pin those down. Test 3 (optional) checks the lead screw nuts. The calculator `tools/bench_calc.py` turns your readings into an updated Y drive margin and a cycle time (see the end of each test and "Using the calculator").

## Shopping list (under $30, nothing ordered)

| Item | Cost | Notes |
|---|---|---|
| Hanging (luggage) scale, 0 to 50 kg, 10 g steps | about $15 | A kitchen scale with a hook also works. A peak-hold or "max" button helps but is not needed. |
| 3 kg of weight | $0 | Three 1 L water bottles or a 3 L jug on a kitchen scale (3.06 kg = 30 N, 1.02 kg = 10 N) |
| String, a scrap of wood about 100 x 40 x 20 mm, two hose clamps or a clamp and rubber band | under $10 | The "sled" that holds the chisel or offcut and takes the weight |
| Stopwatch (phone) | $0 | |

You already own: the Ohishi-class stone (1,000 grit; the one the Stinger will use), a chisel (or a same-steel offcut), water, and the 0.01 g scale.

Converting: **newtons = kilograms x 9.81.** A scale reading 0.61 kg is 6.0 N.

---

# Test 1: pull-force of a loaded chisel on a wet stone (friction)

**Answers:** the real stroke friction on the Y drive. Replaces the assumed 6 / 9 / 15 N.

**Setup**
1. Stone flat on the bench, held so it cannot slide (wet cloth under it, or a stop block). Wet the surface with a spray or a dribble; keep it visibly wet (a thin film, not a puddle) for every pull.
2. Lay the chisel on the stone **bevel down at the honing angle** (25 degrees: slide a 25 degree wedge or a stack of cards under the back end, or just hold the handle at that angle by eye, the contact is only the bevel). Clamp it to the wood sled so the sled can ride on the chisel without tilting.
3. Put the weight on the sled: first 3.06 kg (30 N), later 1.02 kg (10 N). Weigh the **sled plus weights plus chisel** on the kitchen scale so the normal load is known to about 0.1 N. The load must press on the chisel, not on the stone.
4. Hook the hanging scale to a string tied to the sled, pulling **level with the stone surface**, along the chisel's direction of travel (the Stinger strokes along the blade).

**Procedure**
1. Pull the sled at a slow steady walking speed, about 60 mm per second (140 mm in 2 to 3 seconds, the Stinger's stroke). Watch the scale while it slides.
2. Write down the number **while it is steadily sliding** (not the first jerk that starts it moving, though write that down too as the "breakaway").
3. Do 5 pulls forward and 5 backward at 30 N, then 5 and 5 at 10 N. Re-wet between sets. Use the same spot of stone, and then repeat once on a fresh area.
4. Average the steady-slide readings. Convert kilograms to newtons.

**Record**
| Normal load N | Pull force N (average steady) | Breakaway N | mu = pull / load |
|---|---|---|---|
| 30 | | | |
| 10 | | | |

**How to read it**
- The Y drive is sized for the **30 N** result. Use that one.
- If mu at 10 N is much higher than at 30 N the contact is not behaving like a simple Coulomb friction; tell me both numbers.
- If mu is above about 0.6 or the stone is gummy (slurry, loaded stone), flatten the stone first and retest. If the chisel gouges, lower the weight and say so.
- The old assumption was mu 0.2 to 0.5 (6 to 15 N at 30 N).

**Feed it to the calculator**
`python3 tools/bench_calc.py --pull-n 9.6 --normal-n 30` (or `--mu 0.32`).

---

# Test 2: weigh-in removal rate (how fast the stone cuts)

**Answers:** how many microns of steel one stroke removes, which sets honing time per chisel (`CYCLE_TIME.md`).

**Why a flat offcut:** the real honing contact is a 2 mm strip, so the weight loss from a whole chisel is under a hundredth of a gram and would hide in the scale noise. A small flat face of the **same steel** pressed on the stone loses enough to weigh. If you only have chisels, hone the *back face* or a flat bevel of one chisel and say so.

**Setup**
1. Pick a flat offcut or chisel face with a contact patch of about **6 x 8 mm** (48 mm2). At 30 N that is about 0.6 MPa, the same pressure the 1 in chisel's bevel sees in the Stinger plan. Measure the patch with calipers (width and length, mm).
2. Stone: the **1,000 grit** Ohishi, flat and wet, same as Test 1. (If you test a finer stone, the calculator's answer is for that stone, not the 1,000.)
3. Load: 3.06 kg (30 N) on the sled as in Test 1. Hand-stroke exactly **140 mm** (mark it on the stone edge with tape), about 2 seconds per stroke, back and forth counts as 2 strokes.

**Procedure**
1. Clean and dry the offcut: wipe, then let it sit 10 minutes on a dry towel. Weigh it on the 0.01 g scale three times, write the average. This is **mass before**.
2. Do **N strokes** (the target is a loss of at least 0.10 g, ten times the scale's step). First guess **400 strokes**; if the loss is under 0.10 g, use more. Re-wet the stone every 20 strokes and rinse the slurry off the stone with a splash now and then, not wiping the steel.
3. Rinse the offcut, dry it exactly the same way (towel, same 10 minutes), weigh three times. This is **mass after**.
4. Loss = before minus after. Do the whole run **twice** and use the average. Weigh a second untouched offcut the same way each time as a "control" so you can see if humidity or drying time moved the numbers.

**Record:** steel type (M2 or PM HSS, or "other"), contact width mm, contact length mm, load N, stroke length mm, strokes N, mass before g, mass after g.

**Rough sizing:** loss in grams about = 0.0081 x patch area (mm2) x (microns per stroke / 1000) x strokes. At 48 mm2, 1 micron per stroke and 400 strokes the loss is about 0.16 g.

**Feed it to the calculator**
```
python3 tools/bench_calc.py --mass-loss-g 0.16 --strokes 400 \
  --contact-width-mm 6 --contact-length-mm 8 --test-force-n 30 --density 8.1
```
It converts the loss to depth per stroke, scales it by the Preston law (depth grows with pressure and stroke length) to the plan's reference (30 N on a 1 in wide chisel, 2 mm contact, 140 mm stroke), and runs `tools/cycle_time.py` with the HSS factor set to 1 because you measured the real steel.

---

# Test 3 (optional): lead-screw nut breakaway

**Answers:** whether the Z and X screws (`tolerance sweep` assumes friction 0.16 to 0.20) start moving with the motor torque the drive tables allow.

**Setup:** motor and coupler disconnected (or the stepper unpowered so it spins freely; steppers have detent torque, so disconnect the coupler if you can). Carriage mounted with its real load (a Z carriage with the head, X with the stage). Fix a lever to the screw end: a 100 mm stick on a clamp collar works. A slim drill bit chuck is not needed.

**Procedure**
1. Hook the hanging scale to the lever tip, pulling at 90 degrees to the lever, 100 mm from the screw axis.
2. Pull slowly until the screw **just starts to turn** (breakaway) and keep pulling slowly; also note the force while it keeps turning (running).
3. 3 turns each way, at three places along the screw (near each end and the middle). Warm up the nut with 20 passes first, then do the oiled and dry cases separately if you will use oil.
4. Torque in newton-metres = pull force N x 0.100 m.

**Record:** screw (Z or X), direction, breakaway N, running N, lever length mm.

**How to read it:** compare against the motor torque in `HOLDING_TORQUE.md` and the drive margin table (`reports/`). To back out a friction coefficient: lift torque T = W x r x tan(lead angle + friction angle), where W is the load along the screw, r the mean thread radius, lead angle = atan(lead / (2 pi r)), friction angle = atan(mu / cos 14.5 degrees) for an ACME thread. If the result is much higher than 0.16 to 0.20, tell me the torque and I will rerun the drive model. This test is not wired into the calculator.

---

# Using the calculator

`tools/bench_calc.py` reads your numbers and prints (a) the **Y stroke drive margin** (patches `stages.drives[3].transmission.extra_force_n` to mu x 30 N in memory, then runs `phlasma.cad.verify.VF.verify` on the drives stage only, about 40 seconds on one core) and (b) the **cycle time per chisel**. Margin below 1.5 is flagged LOW. It does not edit `stinger_r14.verify.json` or any file.

```
cd examples/mech/stinger_r14
PYTHONPATH=../../.. python3 tools/bench_calc.py --pull-n 9.6 --normal-n 30 --um-per-stroke 0.4
PYTHONPATH=../../.. python3 tools/bench_calc.py --mu 0.32 --no-cycle       # friction only
PYTHONPATH=../../.. python3 tools/bench_calc.py --um-per-stroke 0.4 --no-verify   # removal rate only, instant
```
Friction: `--mu` or `--pull-n` (+ `--normal-n`). Removal: `--um-per-stroke` (already a depth per stroke at the reference conditions, or add `--test-force-n --contact-width-mm --contact-length-mm` to scale it) or the weigh-in set shown in Test 2.

Write the readings back into `STAGE_LOADS.md` and `CYCLE_TIME.md` after you have them.
