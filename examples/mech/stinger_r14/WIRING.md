# Stinger r13 wiring map (BTT Octopus V1.1, Klipper). Pins read from firmware/printer.cfg
| Socket | Motor / device | step / dir / enable | TMC uart | current A | limit or sensor |
|---|---|---|---|---|---|
| MOTOR0 | X shift, NEMA 17 | PF13 / PF12 / PF14 | PC4 | 1.2 | PG6 end stop |
| MOTOR1 | Y stroke, 17HS19-2004S1 | PG0 / PG1 / PF15 | PD11 | 1.4 | PG9 end stop |
| MOTOR2_1 | Z carriage, NEMA 17 | PF11 / PG3 / PG5 | PC6 | 1.4 | PG10 end stop |
| MOTOR3 | pitch, 23HS30-2804S on NMRVS30 40:1 | PG4 / PC1 / PA0 | PC7 | 1.5 | PG11 flag; AS5600 on the Pi |
| MOTOR4 | Geneva, 17HS15-1684S-PG5 (5.18:1, 1.68 A) | PF9 / PF10 / PG2 | PF2 | 1.2 | PG12 hall A1104 on the cradle front plate (5 V, open drain, pull-up on); magnet on the Geneva wheel |
| HE0 / HE1 / HE2 outputs | spray, rinse, air pumps (24 V) | PA2 / PA3 / PB10 | | | |
| NeoPixel | camera ring light | PB0 | | | |
| PB7 / PB6 on BL_Touch header J43 (not PROBE J40) | HX711 load cell (SCK / DOUT), shielded 4-core, shield to ground at the board end | | | | |
| FAN0 (PA8), fan voltage jumper on 24 V | stepper driver fan, 24 V 40 mm; heatsink on the pitch driver | PA8 | | | controller_fan driver_fan |
| PG13 / PG14 / PG15 | water low, sump full, e-stop loop | | | | |
Power: LRS-150-24 to Octopus motor and logic inputs; Raspberry Pi 4 from a 24 V to 5.1 V buck (5 A part kept, Pi 4 needs 3 A).
Check on the bench before power: motor coil pairs (each driver socket), pump polarity, e-stop cuts the 24 V contactor.
Pins have NOT been tested on a real board.
