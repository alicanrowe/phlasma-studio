# stinger_r14: electronics report

Supply PSU: typical 4.54 A (58%), sum of peaks 8.73 A (112%) of 7.8 A.

## pins: PASS
_every net pin exists, no pin on two nets, every power input is wired (Stinger pin map had never met a board)_
- **info** U1.PB6: BL_Touch header J43, direct to MCU (5 V tolerant pin)
- **info** U1.PB7: BL_Touch header J43; same net has the PROBE opto output with a 1k pull-up (sheet 2, U16 EL357C). Use J43, not the PROBE port J40

## klipper: PASS
_a config pin the board cannot reach, a wire the config never uses, or step/dir/enable/uart on the wrong driver socket_
- **info** klipper: every config pin matches a socket and a wire

## flyback: PASS
_inductive load on a switched output needs a clamp: on-board diode, or one fitted across the load (pump-on-heater-output suspicion, 3 Dec)_
- **info** P_MIST: U1.HE0- has an on-board flyback diode to HE+ (sheet 3: Q1 HY1904C low-side, D7 SS54 drain to V_FUSED); no external diode needed
- **info** P_RINSE: U1.HE1- has an on-board flyback diode to HE+ (sheet 3: Q3 HY1904C, D8 SS54); no external diode needed
- **info** P_AIR: U1.HE2- has an on-board flyback diode to HE+ (sheet 3: Q6 HY1904C, D10 SS54); no external diode needed
- **info** FAN1: U1.FAN0- has an on-board flyback diode to FAN0+ (sheet 3: Q5 ES3400 low-side, D15 SS54 to V_FAN0; manual 'flyback protection on each fan port'; 1 A is a conservative est); no external diode needed

## drivers: PASS
_driver current over its rating, or over the motor's; output FET over its rating; coils on the wrong socket_
- **info** M_X: driver cooling by FAN1: fan wired to a switched output and listed in the config's controller_fan
- **info** M_Y: driver cooling by FAN1: fan wired to a switched output and listed in the config's controller_fan
- **info** M_Z: driver cooling by FAN1: fan wired to a switched output and listed in the config's controller_fan
- **info** M_P: driver cooling by FAN1: fan wired to a switched output and listed in the config's controller_fan
- **info** M_G: driver cooling by FAN1: fan wired to a switched output and listed in the config's controller_fan

## buses: PASS
_I2C over a cable chain (AS5600 on the Pi) was unproven; clocked sensor lines need a length limit_
- **info** I2C_SDA: 1.30 m (typed), 98 pF, pull-up 1525 ohm, rise 127 ns at 100 kHz (limit 1000 ns, 400 pF)
- **warn** I2C_SDA: a pull-up value is assumed (breakout board); measure it with the board on the bench
- **info** I2C_SCL: 1.30 m (typed), 98 pF, pull-up 1525 ohm, rise 127 ns at 100 kHz (limit 1000 ns, 400 pF)
- **warn** I2C_SCL: a pull-up value is assumed (breakout board); measure it with the board on the bench
- **info** LC_DT: HX711 line 0.75 m (typed); limit 2.0 m shielded
- **info** LC_SCK: HX711 line 0.75 m (typed); limit 2.0 m shielded

## estop: PASS
_e-stop must cut every actuator supply by hardware, not by firmware (Klipper M112 needs a live MCU)_
- **info** K1: coil fed through a normally-closed e-stop contact

## connectors: PASS
_connector pin carrying more than its contact is rated for_
- **info** U1.MOTOR_PWR+: 3.96 A steady, 7.26 A peak on a screw_5.08 contact rated 10.0 A
- **info** U1.LOGIC_PWR+: 3.96 A steady, 7.26 A peak on a screw_5.08 contact rated 10.0 A
- **info** U1.HE0-: 0.49 A steady, 0.70 A peak on a screw_5.08 contact rated 10.0 A
- **info** U1.HE1-: 0.49 A steady, 0.70 A peak on a screw_5.08 contact rated 10.0 A
- **info** U1.HE2-: 0.49 A steady, 0.70 A peak on a screw_5.08 contact rated 10.0 A
- **info** U1.FAN0-: 0.49 A steady, 0.70 A peak on a dupont_2.54 contact rated 1.0 A
- **info** M_X on M0: 1.2 A RMS (1.69 A peak) on a jst_xh contact rated 3.0 A
- **info** M_Y on M1: 1.7 A RMS (2.40 A peak) on a jst_xh contact rated 3.0 A
- **info** M_Z on M2: 1.85 A RMS (2.61 A peak) on a jst_xh contact rated 3.0 A
- **info** M_P on M3: 2.1 A RMS (2.96 A peak) on a jst_xh contact rated 3.0 A
- **info** M_G on M4: 1.2 A RMS (1.69 A peak) on a jst_xh contact rated 3.0 A

## power: PASS
_supply sized for typical load with margin; regulators and the board's 5 V rail within their ratings_
- **warn** ENC.VIN: is fed from another part's output whose input share is not modelled: its current is missing from the budget
- **warn** PSU: typical 4.54 A (58%), sum of peaks 8.73 A (112%) of 7.8 A; rule: typical at most 80%. 109.1 W, 1.01 A from 115 VAC
- **info** BK_PI: 3.00 A peak of 5 A at 5.0 V
- **info** BK_CAM: 2.49 A peak of 5 A at 5.0 V
- **info** U1.5V: 0.01 A peak of 4.0 A usable

## wires: PASS
_wire gauge against current (ampacity) and voltage drop over the real harness length_
- **info** Camera node supply: 22 AWG 2.15 m (typed), 0.60 A peak, ampacity 4.0 A, drop 0.14 V (0.6%)
- **info** Pi buck feed: 20 AWG 0.50 m (typed), 0.72 A peak, ampacity 7.5 A, drop 0.02 V (0.1%)

## fuses: PASS
_fuse above the wire's ampacity protects nothing; below the load's peak it blows in normal use_
- **info** F_PI: 2 A for 0.72 A peak
- **info** F_CAM: 2 A for 0.60 A peak
- **info** INL: mains fuse 3.15 A slow-blow for 1.01 A typical at 115 VAC (PSU full load 2.1 A)
- **warn** U1 F1 motor power: installed fuse rating unknown: MCCQ-122-4P holder (sheet 4); read the installed fuse label
- **warn** U1 F3 logic/HE power: installed fuse rating unknown: carries pumps, 12 V/5 V bucks and the board; read the installed fuse label

## levels: PASS
_a 5 V output into a 3.3 V-only input, or a high level too low to be read_

## bom: PASS
_the wiring map named a 23HS30 motor while the BOM bought a 23HS22 (a pin map and a BOM drifted apart)_
