# Stinger r14 power budget (12 Dec 2026, desk calculation)

Supply: Mean Well HLG-150H-24A, 24 V 6.25 A = 150 W, IP65. Every figure below is a datasheet or listing value or a plain I^2R estimate; none is measured. Rows marked (est) need a bench check.

| Load | How I got it | 24 V side, W |
|---|---|---|
| X, Z stepper (17HS19-2004S1, 1.2 and 1.4 A, 1.4 ohm/phase) | 2 phases x I^2 x R at run current | 4.0 and 5.5 |
| Y stepper (same motor, 1.4 A) | same | 5.5 |
| Pitch stepper (23HS30-2804S, 1.5 A run, 1.0 A hold, about 0.9 ohm) | same | 4.1 run, 1.8 hold (est) |
| Geneva / drum stepper (17HS15-1684S-PG5, 1.2 A, about 1.65 ohm) | same | 4.8 (est) |
| TMC2209 drivers and Octopus | about 0.5 W each, board 2 W | 5 (est) |
| Two Kamoer KPHM400 pumps | about 10 W each at 24 V, listing | 20 (est) |
| 24 V air pump | about 8 W | 8 (est) |
| Raspberry Pi 4 on a 24 to 5.1 V 5 A buck | Pi 4 peak about 8 W (Pi 5 12 W), buck 90 % | 14 |
| Camera node on a 24 to 5 V 3 A buck: Pi Zero 2 W 0.6 A, 24-LED ring up to 1.44 A, servo 0.5 A stall | 2.5 A x 5 V at 90 % | 14 |
| 40 mm fan | listing | 3 |
| **Everything on at once** | sum | **about 88 W, 59 % of 150 W** |

Findings:
1. **Headroom is fine:** about 60 % load with every motor and pump running, and in practice the motors never all run at once (the plan runs one axis group at a time with the pump on for 0.8 s bursts).
2. **The camera node buck is tight, and the ring was wired wrong.** Zero + ring at full white + servo stall is 2.5 A of a 3 A module, and the old setup drove the 24-LED ring from the Octopus (chain_count was still 12, all channels at 80 %, 1.15 A from a header that cannot give it, with 3.3 V data over a 1.4 m wire). Fixed in firmware: the ring now hangs on the camera node (GPIO 18, rpi_ws281x, 50 % brightness, about 0.7 A, `/ring?on=1`), the servo moved to GPIO 13, `stinger_run.py` calls `ring()`, and `printer.cfg` says 24 LEDs for the CAMERA=csi fallback. Never hold the servo against its stop.
3. **The Pi needs the buck**, not the Octopus 5 V pin (the BOM already has this). Do not power the Pi from the Octopus.
4. **TMC2209 limits:** 2.0 A RMS per driver; the highest run current in `printer.cfg` is 1.5 A (pitch), so there is margin, but the pitch motor holds at 1.0 A for long periods with no airflow under the cover: keep the 40 mm fan on the driver stack.
5. **E-stop:** it cuts the 24 V contactor, so the two buck converters lose power too and the Pi dies with the e-stop. Either put the Pi buck ahead of the contactor, or accept a reboot after every e-stop. Recommend ahead of the contactor, so Klipper keeps its state and can report the e-stop. This changes the wiring: see `WIRING.md` line 14.
