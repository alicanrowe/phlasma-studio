# Stinger electronics desk check (r15, 1 Jan 2027)
`phlasma elec build examples/elec/stinger_r14.json` runs all 12 checks on the whole netlist, now also against `firmware/printer.cfg` and `bom_v6.csv` (both were skipped in the 12 Dec run). All 12 pass. Outputs in `elec/`. Desk check only; nothing measured.

What the 1 Jan audit found in the wiring, and what changed:
1. **The netlist did not match the firmware.** Hall on DIAG3 (config: DIAG4), floats one socket off, HX711 DT and SCK swapped, end stops drawn normally open. All corrected, and `tests/test_stinger_firmware.py` compares netlist, config and `WIRING.md` pin by pin.
2. **End stops and floats are normally closed**, so a broken wire stops the machine instead of hiding a fault.
3. **The two bucks had no fuse** on the 24 V branch ahead of the contactor: 2 A each, at the supply end (22 AWG over 2.15 m to the camera node).
4. Parts named as bought: HLG-185H-24A (7.8 A, see Power below), Pi 4, and one Pololu D24V50F5 (5 V, 5 A) each for the Pi and the camera node.

5. **Z and pitch use TMC5160T Pro drivers** (SPI). The config check now wants the `[tmc5160]` section, the `cs_pin` of that socket, `spi_bus: spi1` and the module's 0.075 ohm sense resistor; a wrong one fails. Jumpers: `WIRING.md`.

Earlier findings that still hold: the ring data line needs a 74AHCT125 (3.3 V is below 0.7 x 5 V); the fan hangs on FAN0 so the on-board diode sees it; the HX711 takes 5 V from the Octopus.

6. **No e-stop sense wire.** The Octopus runs from the switched 24 V only (USB power jumper off), so it is dark when the button is pressed and could never report it. Input, wire and second contact block are gone.
7. **Z starts at 1.0 A** and gets 1.85 A only in a job. The netlist keeps 1.85 A for wires, supply and heat (`config_current_a` holds the start value). The config check now also warns when `[force_move]` is missing, because then no axis can be tried before homing.

Warnings:
- Power: typical 4.54 A of 7.8 A (58 %), all five axes starting together 7.03 A (90 %). The sum of every peak at once is 8.73 A (112 %). See `POWER_BUDGET.md`.
- Motor plugs: pitch at 2.1 A RMS is 2.96 A peak on a JST XH contact rated 3 A. Do not raise it.
- Camera node regulator: 2.49 A peak of 5 A (50 %).
- Fuse ratings on the Octopus are unknown until the fitted fuses are read.
- The AS5600 pull-up value is assumed.
- Stepper peak currents are taken per driver; cable lengths are the cut lengths of `cable_schedule.csv`, with the three end-stop rows borrowed from the motor beside them.

Where the camera node's regulator sits is in the CAD (node box on the bridge beam); it changed in r15.
