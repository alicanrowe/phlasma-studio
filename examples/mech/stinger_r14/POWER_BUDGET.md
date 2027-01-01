# Stinger r15 power budget (1 Jan 2027, desk calculation)

Supply: Mean Well HLG-185H-24A, 24 V 7.8 A = 187 W, IP65, case 228 x 68 x 38.8 mm. Every figure below is a datasheet or listing value or a plain I^2R estimate; none is measured. Rows marked (est) need a bench check.

| Load | How I got it | 24 V side, W |
|---|---|---|
| X stepper (17HS19-2004S1, 1.2 A, 1.6 ohm/phase) | 2 phases x I^2 x R at run current | 4.6 |
| Z stepper (17HS24-2104S, 1.85 A in a job, 1.0 A otherwise, 1.6 ohm/phase, datasheet) | same | 11.0 |
| Y stepper (17HS19-2004S1, 1.7 A) | same | 9.2 |
| Pitch stepper (23HS30-2804S, 2.1 A run, 1.0 A hold, 1.17 ohm, datasheet) | same | 10.3 run, 2.3 hold |
| Geneva / drum stepper (17HS15-1684S-PG5, 1.2 A, about 1.65 ohm) | same | 4.8 (est) |
| Three TMC2209, two TMC5160T Pro and the Octopus | about 0.5 W per TMC2209, 1.5 W per TMC5160T Pro, board 2 W | 7 (est) |
| Two Kamoer KPHM400 pumps | about 10 W each at 24 V, listing | 20 (est) |
| 24 V air pump | about 8 W | 8 (est) |
| Raspberry Pi 4 on a 5 V 5 A regulator (Pololu D24V50F5, 85 to 95 % efficient) | the Pi 4's supply rating of 3 A at 5 V, 88 % | 17 |
| Camera node on a second D24V50F5: Pi Zero 2 W 0.6 A, 24-LED ring up to 1.44 A, servo 0.5 A stall | 2.5 A x 5 V at 88 % | 14 |
| 40 mm fan | listing | 3 |
| **Everything on at once** | sum | **about 109 W, 58 % of 187 W** |

Findings:
1. **Headroom does not depend on the firmware.** The netlist check takes 2.5 x the copper loss for a motor that starts. All five axes starting together, on top of everything else at its typical draw, need **7.03 A, 90 % of 7.8 A** (6.31 A before the Z and pitch upgrade). `axes_moving_together` is not set: the job runner never moves more than X and Y together, but a person can jog anything from Mainsail. Every load at its peak in the same instant would be 8.73 A, 112 %: the check reports that as a warning. The 3.15 A slow-blow mains fuse covers the supply's 2.1 A at 115 V. **Any further load on the 24 V needs this sum done again: 0.77 A is left.**
2. **The ring was wired wrong.** Zero + ring at full white + servo stall is 2.5 A, half of what the 5 A regulator gives (the 3 A module planned before was tight), and the old setup drove the 24-LED ring from the Octopus (chain_count was still 12, all channels at 80 %, 1.15 A from a header that cannot give it, with 3.3 V data over a 1.4 m wire). Fixed in firmware: the ring now hangs on the camera node (GPIO 18, rpi_ws281x, 50 % brightness, about 0.7 A, `/ring?on=1`), the servo moved to GPIO 13, `stinger_run.py` calls `ring()`, and the ring section is gone from `printer.cfg`. Never hold the servo against its stop.
3. **The Pi needs the buck**, not the Octopus 5 V pin (the BOM already has this). Do not power the Pi from the Octopus.
4. **Drivers.** TMC2209: 2.0 A RMS limit, highest use 1.7 A (Y). TMC5160T Pro (Z 1.85 A, pitch 2.1 A): 3.1 A RMS limit. Its heat at 2.1 A is about 1.5 W: 1.0 W in the 0.075 ohm sense resistors and the MOSFETs (taken as 20 mohm each, ASSUMED), 0.5 W for switching and logic (est). Keep the 40 mm fan blowing along the drivers.
5. **E-stop:** it cuts the 24 V contactor. Both bucks are fed ahead of the contactor, each through its own 2 A fuse (0.7 A peak for the Pi buck at 24 V, 0.6 A for the camera buck), so the Pi, the AS5600 and the camera stay up. Wired this way in `WIRING.md` and the netlist.
