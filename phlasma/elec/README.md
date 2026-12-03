# phlasma.elec

Electronics for any robot PHLASMA designs. A parts list and pin map in, out come a KiCad netlist, a power budget, a wiring and connector list with harness lengths taken from the CAD, and automatic checks.

```
phlasma elec schema                       # part types, motors, connectors it knows
phlasma elec build job.json --out run/    # netlist (.net), wiring.csv, power.json, electronics.md/.html, every check
phlasma elec check job.json --out run/    # checks only
```

Job: `parts[{ref,type,model?}]`, `nets{name:[REF.PIN]}`, `drivers[{motor,board,socket,type,run_current_a,klipper?}]`, `cables[{id,nets,awg,type,chain?,route}]`, `placements{ref:[x,y,z] mm}` (or `harness.placements_from_mech(mech, mounts, poses)` from a `phlasma.cad.mech.Mech`, longest over every pose), optional `klipper_cfg` and `bom_csv` for cross-checks. See `examples/elec/demo_two_axis.json`.

Checks (each exists because a real design failed that way; the planted-failure tests are in `tests/test_elec.py`): pins, klipper, flyback, drivers, buses (I2C capacitance and rise time, SPI, HX711 lengths), estop (contactor coverage, NC contact), connectors, power, wires (ampacity, voltage drop over the real length), fuses, levels, bom.

Every library number carries its source in `library.json`; values marked "est" are catalog typicals to confirm on the real part. The Octopus V1.1 data was read from BIGTREETECH's published schematic and manual (see docs/LICENSES.md); nothing was copied.

Adding a failure you found on real hardware: add the part data to `library.json` if missing, add a check function to `checks.py`, add a planted-failure test.
