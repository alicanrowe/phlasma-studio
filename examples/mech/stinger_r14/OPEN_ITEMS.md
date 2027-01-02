# Stinger r15: what is open

**Checked in CAD on 2 Jan 2027, not built. Nothing ordered. Get live quotes and alican's yes before ordering.** Simulation and geometry checks only, nothing bench tested. The history up to r14 is in `superseded/OPEN_ITEMS_r14.md`.

## 1. Checks on this package

PHLASMA build_ready on this package: **21 of 21 rules pass**. That says the files, the model and the lists agree. It does not say that the machine works.

The package's own checks (file against model, SendCutSend limits, counts, guide against screws) all pass.

What the package script noticed and changed:

- BOM: the NEMA 23's screws are in the model now, the hand row was left out
- BOM: 2 x M3x12 added, the model has 6
- BOM: 2 x M3x8 added, the model has 138
- BOM: 4 x M5x12 added, the model has 28

## 2. Before you order

1. The CAD is frozen. If it changes, run `tools/make_package.py` once more: `--check` refuses the package until then.
2. **No price for a made part is valid.** The SendCutSend quotes are from 3 Dec, for older shapes and partly for another alloy (5052-H32; the CAD says 6061-T6). The CNC prices are estimates. SendCutSend's order review has not seen a file.
3. **Out of stock:** see `ORDER.md`. The three stones are the hard ones.
4. The NEMA 23 is drawn on M5 threads in the reducer's input flange. Nobody has confirmed that the real flange is threaded.
5. SendCutSend states no distance between a hole and a bend. In the drawer rail the 3.4 mm holes stand 4.3 mm from the bend line: ask them.
6. **The six springs are custom parts.** No catalogue spring was found that fits and may be pressed that far. The example in the BOM works at about 970 MPa, which is high: the maker has to confirm it.

## 3. Only a real part can answer these

- **Everything in `MEASURE_ME.md`.** The heaviest: rail holes, disc stack, masses of reducer and NEMA 23.
- **Friction of the lead screw nuts and of the stones, and the worm's starting efficiency.** The drive margins rest on guesses for all three. `BENCH_TESTS.md` measures the first two for about $15. Margins are in `reports/` and `BALANCE.md`.
- **The Y drive.** Its margin is 2.83 at the nominal friction, but only 82 % of the sampled friction values keep 1.5 times the needed torque. None of them stalls. Measure the stone friction first. Z keeps 1.5 times in 94 %, pitch in all. Source: `margin_upgrade.md`.
- **Motor temperature.** Z is calculated at 124 C and Y at 123 C, at a limit of 130 C, in a room of 35 C. Measure both on the first long run.
- **The e-stop hold test.** The Z screw holds the head without power only while the nut's friction is 0.09 or more. An oiled bronze nut is 0.10 to 0.16 in textbooks. `BUILD.md` step 15.3 decides.
- **The safety link's stiffness.** Its gaps (0.20 and 0.80 mm) come from a calculated stiffness. If the real one is 20 % higher, a full jam puts 598 to 641 N on the cell, more than the 588 N it is safe to. Read the cell while you close a gap.
- **How the jaws clamp thin blades.** The contact sums for the 1/4, 3/8 and 1/2 in chisels at their thinnest were not settled: 7 to 14 % between two meshes.
- **Shaking.** `BUILD.md` lists speeds to avoid. The firmware's honing, travel and wiping speeds of the table are among them. Z stays at 10 mm/s in jobs and 11 at most: a check of the tower's top plate with the longer motor (`examples/cad/solid_checks`) puts one of its frequencies at 1187 Hz, 7 % above the motor's 1100 steps a second at 11 mm/s. It asks for 10 %. The motor is mounted more simply there than in the machine.
- **Honing time.** 2 to 180 minutes per chisel until the removal rate is measured.
- **Torques in `BUILD.md`, and the strength of inserts in prints.** No published pull-out load was found for the short M4 insert in PETG or ASA.
- **The camera's limits** (`EDGE_LIMIT`, `GLINT_LEVEL`) are guesses until there are real pictures.
- **Splash.** Jets and covers were only checked as geometry. The paper test in `BUILD.md` step 15.10 decides.
- **No board has run this firmware.** It was run against a simulator and against Klipper's own parser.
- **The Octopus's fitted fuses and the AS5600 board's pull-ups** are unknown until you read them.

## 4. Known weak points, accepted for now

- The bevel angle check passes by 0.003 degree at the worst corner (a 0.1 mm bow in the 1 in chisel).
- The locked drum can rock by about 0.44 degree. Nobody wrote down a limit; 0.5 was chosen.
- Some clearances are small by design: 0.3 mm in the tightest firmware move on worn stones.
- Hand-drilled holes: an acrylic jig places them within about 0.2 mm. The 4130 parts need a drill press.
- The e-stop is hard to reach from the front. A second one is recommended (`ORDER.md`).
- In a hard jam Z can pull about 1,100 N at its job current. The load cell is safe to 588 N and breaks at 735 N. The firmware cannot stop a jam on metal in time. The safety link has to catch it.
- With a 1 1/2 in chisel the Y drive keeps 1.5 times the needed torque in only 46 % of the samples, and it can stall.
- Cables, hoses and the belt are not checked for a clear path in motion.
