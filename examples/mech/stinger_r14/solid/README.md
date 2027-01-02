# Stinger: modal, buckling, contact, yield and bolted-joint checks on stinger.py's own shapes

Simulation only, nothing built. This is not a verdict on the machine.

    PYTHONPATH=. python examples/mech/stinger_r14/solid/run.py --source RENDER_FARM/tower-results/stinger_r13/r13 --out /tmp/stinger_solid

`--source` is the folder with `stinger.py`; it is copied first, nothing is written there. `shapes.py` builds the parts and measures them (bores, seats, holes, masses) into `dims.json`;
`checks.py` turns those sizes into specs, so a moved bolt or a new bore needs no edit here; `run.py` runs each spec by itself through `cad verify` and writes `table.json`.
`stinger_solid.verify.json` is what `run.py --manifest` last wrote: it names STEP files in the work folder, which are not in this repo. About 90 minutes with one process; up to 8 GB for the base plate
and bearing seat checks, so run one at a time (`-j 1`).

## Where the numbers come from
| Number | Source |
|---|---|
| Z motor 450 rpm, pitch 100 rpm, X 1500 to 1800 rpm, Y 90 rpm; Z force 174.4 N; X torque 0.0244 N m | `examples/mech/stinger_r14/reports/stinger_r14_drives.json` |
| Y 112.5 rpm | `bom_v5.csv` (16T pulley, 32 mm a turn) at 60 mm/s |
| Pitching mass and balance | `balance_r15.json` next to `stinger.py` |
| Drum, tower and bridge masses | volumes of `stinger.py`'s shapes x the package's densities |
| Holding torque 8.0 N m, gearbox rating 17 N m | `HOLDING_TORQUE.md` |
| Blade thickness bands | `chisel_params.json` (nothing measured with calipers yet) |
| 416 stainless, annealed: yield 276 MPa (typical) | Atlas Steels data sheet for 416 |
| 416 stainless, hardened and tempered: yield 586 MPa (85 ksi) | North American Stainless data sheet for 416 |

The order does not say which condition the shaft's 416 is in, so both are checked.
A full step is 1/200 turn. "Motor step rate" is that at the top speed above; a slower move or a ramp passes through every lower rate.

ASSUMED, each also named in the check's own note: motor masses, gearbox and motor 1.8 to 2.8 kg, how each plate is held, 1000 N a jaw screw, 304 stainless for the axle, M5 x 16 class 8.8 at 4 N m.
Limits that are MY CHOICE: lowest frequency 30 Hz (4 x the Z screw's 7.5 turns/s), 20 % clear of each motor rate (the module's default), load factor 3 (the module's default), jaw closed over 80 % (flat plate) or
50 % (real blade edge), contact factors of safety 3 (bearings) and 1.5 (jaws, drum), 1.5 x to collapse and 1 % plastic strain.

## Notes
* **PROVISIONAL rows.** `solid_plastic` and `solid_bolted_fe` have open findings, so those rows only show that the joint and the shaft can be modelled.
* **Drum on its axle.** The core's blind bore is 20.4 mm on a 20 mm axle. With the hub and rear plate bored 20 H7 over 44 mm the drum tilts at most 0.034 mm over 44 mm, about 0.05 mm at the axle's end,
  less than the core's 0.2 mm gap: the core does not touch. So the joint that carries the drum is the hub and rear plate on the axle. With the whole drum mount it needs more than 15 GB;
  the half model here has the real bore, no screw holes, and a tube that carries the drum's weight at its real distance. It finishes in 2 minutes.
* **Peaks at the edge of a contact.** `solid_contact` divides such a factor of safety by 8 until the mesh resolves the edge. The CAD edges are sharp, so they never resolve: the bearing seat and the drum rows say "not proven", not "breaks".
* **Base, Y and bed plates.** Their screw holes up to 3.6 mm radius are filled before meshing. With them the base plate needs more than 10 GB. The plates come out slightly too stiff and heavy.
