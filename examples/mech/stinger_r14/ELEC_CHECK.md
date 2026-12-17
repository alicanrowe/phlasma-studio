# STINGER r14 electronics desk check (12 Dec 2026)
`phlasma elec build examples/elec/stinger_r14.json` runs all 12 checks on a full r14 netlist: PSU, e-stop and contactor, Octopus with five TMC2209 motors, three pumps, fan, three limit switches, Geneva hall, two float switches, Pi on its own buck, AS5600, HX711, camera node (Zero, 24 LED ring, servo) on its own 3 A buck. Outputs in `elec/` (KiCad netlist, wiring.csv, power.json, electronics.md). Library parts added with sources: 24 LED ring, 3 A buck, Zero 2 W, SG90, 74AHCT125. The Pi 5 library part stands in for the Pi 4 (both 5.1 V, 3 A peak). Desk check only; nothing measured.

What it found, and the fix:
1. **Ring data level (real).** The Zero's 3.3 V GPIO cannot drive a WS2812 on 5 V; it needs 0.7 x 5 = 3.5 V high. Fix: a 74AHCT125 between GPIO18 and the ring (BOM line added, $1.50 est). `camera_node.py` is unchanged; only the wiring changes. A test pins this.
2. **Fan wiring slip.** The 40 mm fan was on the switched 24 V rather than the Octopus fan port, so the on-board flyback diode did not see it. Fixed in the netlist: fan + to FAN0+, - to FAN0-.
3. **HX711 had no power connection** in the first draft; it takes 5 V from the Octopus, data on PB7 and clock on PB6 (J43).

Passes, with warnings you should know about:
- Driver: the pitch motor at 1.5 A is above 70 % of the TMC2209 limit; it needs the heatsink and airflow already in the BOM.
- Power: typical 4.09 A of 6.5 A (63 %); sum of every peak at once 7.36 A (113 %), which does not happen in the run plan (one axis group at a time).
- Camera buck: 2.49 A peak of 3 A (83 %): tight but inside.
- Fuse ratings on the Octopus are unknown until the installed fuses are read.
- Buses: no cable lengths in the job, so I2C length is unchecked; the AS5600 cable is 1.0 m in `cable_schedule.csv`.
- Not modelled: the Pi to Octopus USB link, the e-stop ahead-of-Pi-buck change from `POWER_BUDGET.md` (the netlist already puts both bucks on the unswitched 24 V).

Camera node buck placement (CAD, the private CAD repo): the module (43 x 21 x 14, LM2596 class, size is typical not a purchased part) sits on four posts above the Zero; the box is 69 x 34 x 30 (was 16). A side bay clashed with the air and rinse lines, so it goes up. Clash sweep, 5 poses x X of -111, 0, +111: clean.
