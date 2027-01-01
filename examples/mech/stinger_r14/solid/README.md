# Stinger r14: modal, buckling and contact checks on the order files

Simulation only, nothing built. This is not a verdict on the machine.

    PYTHONPATH=. python examples/mech/stinger_r14/solid/run.py --geometry examples/mech/stinger_r14 --out /tmp/stinger_solid

`--geometry` is any folder with `cnc/*.step` and `scs/*.dxf`. Point it at corrected files and run again; nothing else changes. A separate
right arm (`yoke_arm_right_0.500in.dxf`) is picked up. `run.py` pulls the DXF plates up to solids, makes the two bought lead screws (5.5 mm core) and the
strut rod as plain cylinders, and runs each check of `stinger_solid.verify.json` by itself through `cad verify`. About 30 minutes with one process;
the arm and base plate checks need about 3 GB each.

## Where the numbers come from
| Number | Source |
|---|---|
| Z motor 450 rpm, pitch 100 rpm, X 1500 to 1800 rpm, Y 90 rpm; Z force 174.4 N; X torque 0.0244 N m | `reports/stinger_r14_drives.json` |
| Y 112.5 rpm | `bom_v5.csv` (16T pulley, 32 mm a turn) at 60 mm/s |
| Pitching assembly 16.16 kg, radius of gyration 108.9 mm | `BALANCE.md`, `reports/stinger_r14_balance_inputs.json` |
| Drum 8.85 kg, stages 11.4 kg, stones 0.7 kg each | `STAGE_LOADS.md` (stones are an estimate there) |
| Holding torque 8.0 N m, gearbox rating 17 N m | `HOLDING_TORQUE.md` |
| Blade thickness bands | `chisel_params.json` (nothing measured with calipers yet) |
| 158.475 N, 93 N, 5.5 mm screw core | `stinger_r14.verify.json` |

A full step is 1/200 turn. "Motor step rate" is that at the top speed above; a slower move or a ramp passes through every lower rate.

ASSUMED, each also named in the check's own note: motor masses, gearbox and motor 1.8 to 2.8 kg, tower 6 to 12 kg, how each plate is held, 1000 N a jaw screw,
304 stainless where the order says only "steel or stainless", 5052-H32 constants. Required values that are MY CHOICE: lowest frequency 30 Hz (4 x the Z screw's
7.5 turns/s), 20 % clear of each motor rate (the module's default), load factor 3 (the module's default), jaw closed over 80 % (flat plate) or 50 % (real blade edge).

## By hand, not in the manifest
* **Drum on its axle.** The axle reaches 20 mm into the core with 0.2 mm radial gap and nothing fixes it. So the drum can tilt 0.4 / 20 = 0.02 rad = 1.1 degrees,
  and its far end (127.6 mm core) can drop about 2.5 mm. With the 8 mm rear plate bolted on, 28 mm of engagement: 0.8 degrees, 1.9 mm. A contact solve of this joint
  ran out of memory; it would only add the stress.
* **Bed on its springs.** Four springs of 1.6 N/mm under about 4.3 kg (plate 2.2, stones 2.1) bounce at about 6 Hz.

## Solver notes
* A body that can move freely and starts with a gap to its support is reported as "slides or lifts off" although it would land: a 10 mm aluminium cube 0.02 mm above a floor under 10 N fails,
  at 0.001 mm it passes. So the 6201 bearing starts seated on the bottom of its bore here. It fails closed, never open.
* Sharp inside corners in the CAD (shaft shoulder, keyway) give a stress peak that grows with every finer mesh.
