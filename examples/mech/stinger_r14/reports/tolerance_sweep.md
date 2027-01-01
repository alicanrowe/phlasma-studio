# Stinger r15: drive margin sensitivity to assumed inputs (simulation only, one change at a time)

Requirement is 1.5x. Values under 1.5 are marked **LOW**.

| Case | geneva_crank | pitch | xstage_F1800 | ystage_stroke | zcar |
|---|---|---|---|---|---|
| baseline | 45.88 | 1.67 | 4.76 | 2.83 | 1.53 |
| worm efficiency 0.50 / 0.25 | 45.88 | **LOW** 1.20 | 4.76 | 2.83 | 1.53 |
| worm efficiency 0.70 / 0.45 | 45.88 | 2.15 | 4.76 | 2.83 | 1.53 |
| all moving masses +15 % | 39.90 | 1.62 | 4.56 | 2.72 | **LOW** 1.34 |
| all moving masses +5 % | 43.70 | 1.66 | 4.69 | 2.79 | **LOW** 1.46 |
| all moving masses -15 % | 53.98 | 1.73 | 4.98 | 2.96 | 1.80 |
| Z and X screw friction 0.20 (worn nut) | 45.88 | 1.67 | 4.54 | 2.83 | **LOW** 1.32 |
| Y stroke friction x2 (12 to 30 N) | 45.88 | 1.67 | 4.76 | 1.66 | 1.53 |
| Y belt efficiency 0.90 | 45.88 | 1.67 | 4.76 | 2.66 | 1.53 |
| pitch motor current 1.2 A (thermal derate) | 45.88 | **LOW** 1.34 | 4.76 | 2.83 | 1.53 |
| Z motor current 1.5 A (thermal derate) | 45.88 | 1.67 | 4.76 | 2.83 | **LOW** 1.35 |
| Y motor current 1.5 A (thermal derate) | 45.88 | 1.67 | 4.76 | 2.50 | 1.53 |
| Y friction x2, belt efficiency 0.90 | 45.88 | 1.67 | 4.76 | 1.55 | 1.53 |
| no chisels in the drum | 45.88 | 1.53 | 4.76 | 2.83 | 1.61 |
| no chisels, worm efficiency 0.50 / 0.25 | 45.88 | **LOW** 1.09 | 4.76 | 2.83 | 1.61 |
