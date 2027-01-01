# Stinger r14 power budget (12 Dec 2026, desk calculation)

Supply: Mean Well HLG-150H-24A, 24 V 6.3 A = 151 W, IP65. Every figure below is a datasheet or listing value or a plain I^2R estimate; none is measured. Rows marked (est) need a bench check.

| Load | How I got it | 24 V side, W |
|---|---|---|
| X, Z stepper (17HS19-2004S1, 1.2 and 1.8 A, 1.4 ohm/phase) | 2 phases x I^2 x R at run current | 4.0 and 9.1 |
| Y stepper (same motor, 1.8 A) | same | 9.1 |
| Pitch stepper (23HS30-2804S, 1.5 A run, 1.0 A hold, about 0.9 ohm) | same | 4.1 run, 1.8 hold (est) |
| Geneva / drum stepper (17HS15-1684S-PG5, 1.2 A, about 1.65 ohm) | same | 4.8 (est) |
| TMC2209 drivers and Octopus | about 0.5 W each, board 2 W | 5 (est) |
| Two Kamoer KPHM400 pumps | about 10 W each at 24 V, listing | 20 (est) |
| 24 V air pump | about 8 W | 8 (est) |
| Raspberry Pi 4 on a 5 V 5 A regulator (Pololu D24V50F5, 85 to 95 % efficient) | the Pi 4's supply rating of 3 A at 5 V, 88 % | 17 |
| Camera node on a second D24V50F5: Pi Zero 2 W 0.6 A, 24-LED ring up to 1.44 A, servo 0.5 A stall | 2.5 A x 5 V at 88 % | 14 |
| 40 mm fan | listing | 3 |
| **Everything on at once** | sum | **about 98 W, 65 % of 151 W** |

Findings:
1. **Headroom is fine:** about 65 % load with every motor and pump running, and in practice the motors never all run at once (the plan runs one axis group at a time with the pump on for 0.8 s bursts).
2. **The ring was wired wrong.** Zero + ring at full white + servo stall is 2.5 A, half of what the 5 A regulator gives (the 3 A module planned before was tight), and the old setup drove the 24-LED ring from the Octopus (chain_count was still 12, all channels at 80 %, 1.15 A from a header that cannot give it, with 3.3 V data over a 1.4 m wire). Fixed in firmware: the ring now hangs on the camera node (GPIO 18, rpi_ws281x, 50 % brightness, about 0.7 A, `/ring?on=1`), the servo moved to GPIO 13, `stinger_run.py` calls `ring()`, and the ring section is gone from `printer.cfg`. Never hold the servo against its stop.
3. **The Pi needs the buck**, not the Octopus 5 V pin (the BOM already has this). Do not power the Pi from the Octopus.
4. **TMC2209 limits:** 2.0 A RMS per driver; the highest run current in `printer.cfg` is 1.8 A (Y and Z), so there is margin, but the pitch motor holds at 1.0 A for long periods with no airflow under the cover: keep the 40 mm fan on the driver stack.
5. **E-stop:** it cuts the 24 V contactor. Both bucks are fed ahead of the contactor, each through its own 2 A fuse (0.7 A peak for the Pi buck at 24 V, 0.6 A for the camera buck), so the Pi, the AS5600 and the camera stay up. Wired this way in `WIRING.md` and the netlist.
