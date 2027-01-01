# Stinger r15: chisel width sweep (simulation only, nothing built)

Only the hone force (30 N per inch of width) and the stone friction force scale with width. Chamber bore, wedge, jaw and chisel mass are NOT re-checked.

| Width (in) | Hone force (N) | Rows failing |
|---|---|---|
| 0.25 | 7.5 | 0 of 30 |
| 0.5 | 15.0 | 0 of 30 |
| 0.75 | 22.5 | 0 of 30 |
| 1.0 | 30.0 | 0 of 30 |
| 1.25 | 37.5 | 1 of 30: pitch: the motor (23HS30-2804S) delivers at least 1.5 times  (1.39 vs 1.5) |
| 1.5 | 45.0 | 1 of 30: pitch: the motor (23HS30-2804S) delivers at least 1.5 times  (1.20 vs 1.5) |
| 2.0 | 60.0 | 2 of 30: Every driven joint can hold its static load with the require (0.0 vs 1.0); pitch: the motor (23HS30-2804S) delivers at least 1.5 times  (0.93 vs 1.5) |
