# Stinger r14: chisel width sweep (simulation only, nothing built)

Only the hone force (30 N per inch of width) and the stone friction force scale with width. Chamber bore, wedge, jaw and chisel mass are NOT re-checked.

| Width (in) | Hone force (N) | Rows failing |
|---|---|---|
| 0.25 | 7.5 | 1 of 28: zcar: the motor (17HS19-2004S1) delivers at least 1.5 times  (1.41 vs 1.5) |
| 0.5 | 15.0 | 1 of 28: zcar: the motor (17HS19-2004S1) delivers at least 1.5 times  (1.47 vs 1.5) |
| 0.75 | 22.5 | 0 of 28 |
| 1.0 | 30.0 | 0 of 28 |
| 1.25 | 37.5 | 1 of 28: ystage_stroke: the motor (17HS19-2004S1) delivers at least 1 (1.38 vs 1.5) |
| 1.5 | 45.0 | 2 of 28: pitch: the motor (23HS30-2804S) delivers at least 1.5 times  (1.43 vs 1.5); ystage_stroke: the motor (17HS19-2004S1) delivers at least 1 (1.22 vs 1.5) |
| 2.0 | 60.0 | 3 of 28: Every driven joint can hold its static load with the require (0.0 vs 1.0); pitch: the motor (23HS30-2804S) delivers at least 1.5 times  (1.07 vs 1.5); ystage_stroke: the motor (17HS19-2004S1) delivers at least 1 (0.99 vs 1.5) |
