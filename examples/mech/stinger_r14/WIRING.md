# Stinger wiring map (BTT Octopus V1.1, Klipper), r15
Pins are those in `firmware/printer.cfg`; `tests/test_stinger_firmware.py` fails if this table, the netlist (`examples/elec/stinger_r14.json`) and the config disagree. Not tested on a real board.

| Socket | Motor or device | step / dir / enable | TMC uart, or chip select | driver | current A RMS | limit or sensor |
|---|---|---|---|---|---|---|
| MOTOR0 | X shift, 17HS19-2004S1 | PF13 / PF12 / PF14 | PC4 | TMC2209 | 1.2 | PG6 end stop (DIAG0), at X -111 |
| MOTOR1 | Y stroke, 17HS19-2004S1 | PG0 / PG1 / PF15 | PD11 | TMC2209 | 1.7 | PG9 end stop (DIAG1), at the FRONT, Y +122 |
| MOTOR2_1 | Z carriage, **17HS24-2104S** | PF11 / PG3 / PG5 | PC6 (CS) | **TMC5160T Pro** | 1.85 | PG10 end stop (DIAG2), at the top, Z 436 |
| MOTOR3 | pitch, 23HS30-2804S on NMRVS30 40:1 | PG4 / PC1 / PA0 | PC7 (CS) | **TMC5160T Pro** | 2.1 | none on the board; AS5600 on the Pi |
| MOTOR4 | Geneva, 17HS15-1684S-PG5 (5.18:1) | PF9 / PF10 / PG2 | PF2 | TMC2209 | 1.2 | PG12 hall A1104 (DIAG4) |

**Driver jumpers** (BTT Octopus manual, sections 3.2 and 3.3). The jumper block under each driver has four columns and three rows; jumpers join the two upper rows, the ones towards the motor plug.
- MOTOR2_1 and MOTOR3, TMC5160T Pro: **all four** columns (SPI). They share the board's SPI1 bus (PA5, PA6, PA7), which needs no wire.
- MOTOR0, MOTOR1, MOTOR4, TMC2209: **one** jumper, second column from the left (uart).
- Empty sockets: no jumpers.
- Check each TMC5160T Pro's direction by its pin names, not its heatsink: EN on the board's EN. A driver put in backwards burns when power comes on.
- Klipper reads a TMC5160 only while the 24 V is on. After an e-stop, switch the power back on first, then FIRMWARE_RESTART.

**Z motor lead.** The 17HS24-2104S comes with 500 mm of AWG 24 wire and no plug. Solder and sleeve it to the 22 AWG cable in the cable box, not inside the moving chain. Black A+, green A-, red B+, blue B-.

| Input or output | Pin | Wire |
|---|---|---|
| DIAG3 | PG11 | leave empty (the pitch flag was dropped) |
| Hall A1104 on the cradle front plate | PG12, DIAG4 | 5 V, GND, signal. Open drain, low at the magnet, so the config has `^!PG12` |
| Clean-water float | PG13, DIAG5 | closed while there is water; opens when low |
| Sump float | PG14, DIAG6 | closed while there is room; opens when full |
| E-stop sense | PG15, DIAG7 | second NC contact block of the e-stop, to GND |
| HX711 SCK / DT | PB7 / PB6 on the BL_Touch header J43 (not PROBE J40) | shielded 4-core, shield to ground at the board end only. Board 5 V. Leave the RATE jumper as shipped (10 per second) |
| Spray, rinse, air pumps | HE0 PA2, HE1 PA3, HE2 PB10 | 24 V |
| Driver fan, 24 V 40 mm | FAN0 PA8 | fan voltage jumper on 24 V |

**End stops and floats are normally-closed contacts to ground**: use C and NC on the microswitch. A broken or unplugged wire then reads as "tripped", never as "fine". On the sockets that share an end-stop pin with a driver's DIAG output (TMC2209 or TMC5160), take the DIAG jumper off.

**Camera node (on the bridge, its own 5 V buck):** ring data GPIO18 through a 74AHCT125, servo GPIO13. Nothing of the camera is wired to the Octopus. See `NODE_WIRING.md`.

**Power.** Mean Well HLG-185H-24A (24 V, 7.8 A). From its output:
- through the e-stop contactor to the Octopus motor and logic inputs (pumps and fan hang on those);
- before the contactor, 2 A fuse, to the Pi 4 regulator (Pololu D24V50F5, 5 V 5 A). Its 5 V and GND go to the Pi's GPIO header, pins 2 and 4 (5 V) and 6 (GND): no USB-C plug fits beside the Pi;
- before the contactor, 2 A fuse, to the camera node's regulator (a second D24V50F5). Both fuses sit at the supply end of their wire.

The e-stop therefore kills motors and pumps and leaves the Pi and its AS5600 running. The Z screw and the worm hold their place without power. The logic input only tells Klipper to forget its position; it is not the stop.

Before power: check coil pairs (each socket), pump polarity, that the e-stop cuts 24 V at the Octopus and not at the Pi, and read the labels of fuses F1 and F3 on the Octopus.
