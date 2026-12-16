# Stinger r14b: drive margin sensitivity to assumed inputs (simulation only, one change at a time)

Requirement is 1.5x. Values under 1.5 are marked **LOW**.

| Case | geneva_crank: the motor (17HS15-1684S-PG5) deliv | pitch: the motor (23HS30-2804S) delivers at leas | xstage_F1800: the motor (17HS19-2004S1) delivers | ystage_stroke: the motor (17HS19-2004S1) deliver | zcar: the motor (17HS19-2004S1) delivers at leas |
|---|---|---|---|---|---|
| baseline | 11.04 | 2.13 | 5.22 | 1.59 | 1.75 |
| worm efficiency 0.50 / 0.25 | 11.04 | 1.52 | 5.22 | 1.59 | 1.75 |
| worm efficiency 0.70 / 0.45 | 11.04 | 2.73 | 5.22 | 1.59 | 1.75 |
| all moving masses +15 % | 9.6 | 2.12 | 5.03 | 1.51 | 1.75 |
| all moving masses -15 % | 12.99 | 2.13 | 5.43 | 1.68 | 1.76 |
| Z and X screw friction 0.20 (worn nut) | 11.04 | 2.13 | 5.0 | 1.59 | 1.51 |
| Y stroke friction x2 (12 to 30 N) | 11.04 | 2.13 | 5.22 | **LOW** 0.99 | 1.75 |
| Y belt efficiency 0.90 | 11.04 | 2.13 | 5.22 | **LOW** 1.49 | 1.75 |
| pitch motor current 1.2 A (thermal derate) | 11.04 | 1.7 | 5.22 | 1.59 | 1.75 |
| Z motor current 1.5 A (thermal derate) | 11.04 | 2.13 | 5.22 | 1.59 | **LOW** 1.46 |
| Y friction x2, Y motor 1.8 A | 11.04 | 2.13 | 5.22 | **LOW** 1.28 | 1.75 |
| Y friction x2, Y motor 1.8 A, stroke 40 mm/s | 11.04 | 2.13 | 5.22 | **LOW** 1.28 | 1.75 |
| Y friction x2, Y motor 1.8 A, stroke 40 mm/s, accel 400 | 11.04 | 2.13 | 5.22 | **LOW** 1.44 | 1.75 |
| Y 1.8 A, belt eff 0.90, stroke 40 mm/s | 11.04 | 2.13 | 5.22 | 1.92 | 1.75 |
