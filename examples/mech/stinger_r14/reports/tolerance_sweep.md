# Stinger r15: drive margin sensitivity to assumed inputs (simulation only, one change at a time)

Requirement is 1.5x. Values under 1.5 are marked **LOW**.

| Case | geneva_crank | pitch | xstage_F1800 | ystage_stroke | zcar |
|---|---|---|---|---|---|
| baseline | 45.88 | 2.34 | 4.76 | 2.83 | 2.02 |
| worm efficiency 0.50 / 0.25 | 45.88 | 1.67 | 4.76 | 2.83 | 2.02 |
| worm efficiency 0.70 / 0.45 | 45.88 | 3.01 | 4.76 | 2.83 | 2.02 |
| all moving masses +15 % | 39.90 | 2.27 | 4.56 | 2.72 | 1.76 |
| all moving masses +5 % | 43.70 | 2.32 | 4.69 | 2.79 | 1.92 |
| all moving masses -15 % | 53.98 | 2.42 | 4.98 | 2.96 | 2.36 |
| Z and X screw friction 0.20 (worn nut) | 45.88 | 2.34 | 4.54 | 2.83 | 1.73 |
| Y stroke friction x2 (12 to 30 N) | 45.88 | 2.34 | 4.76 | 1.66 | 2.02 |
| Y belt efficiency 0.90 | 45.88 | 2.34 | 4.76 | 2.66 | 2.02 |
| pitch motor current x0.8 = 1.68 A (thermal derate) | 45.88 | 1.87 | 4.76 | 2.83 | 2.02 |
| Z motor current x0.88 = 1.63 A (thermal derate) | 45.88 | 2.34 | 4.76 | 2.83 | 1.78 |
| Z motor on the maker's older half-step chart | 45.88 | 2.34 | 4.76 | 2.83 | 1.94 |
| Y motor current 1.5 A (thermal derate) | 45.88 | 2.34 | 4.76 | 2.50 | 2.02 |
| Y friction x2, belt efficiency 0.90 | 45.88 | 2.34 | 4.76 | 1.55 | 2.02 |
| no chisels in the drum | 45.88 | 2.14 | 4.76 | 2.83 | 2.12 |
| no chisels, worm efficiency 0.50 / 0.25 | 45.88 | 1.53 | 4.76 | 2.83 | 2.12 |
