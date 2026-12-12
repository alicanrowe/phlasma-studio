# Optimization: Stinger r14 with a 1.5 in chisel: cheapest change that restores pitch and Y stroke to 1.5x

Baseline rows below their need: drive pitch 1.43 (needs 1.5); drive ystage_stroke 1.22 (needs 1.5)

Searched 20 of 78 combinations of at most 3 changes, cheapest first.

**Cheapest passing change: pitch motor current 2.0 A + Y motor current 2.0 A (cost 0).** It rests on an assumption flagged on the option.

**Cheapest passing change that does not rest on an assumption: 2.5 kg counterweight 100 mm behind the trunnion + Y pulley 16T (32 mm per rev, from 40) (cost 14).**

| cost | changes | passes | weakest after | failing |
|---|---|---|---|---|
| 0 | pitch motor current 2.0 A | no | drive ystage_stroke: 1.22 | drive ystage_stroke 1.22 < 1.5 |
| 0 | Y motor current 2.0 A | no | drive pitch: 1.43 | drive pitch 1.43 < 1.5 |
| 0 | pitch motor current 2.0 A + Y motor current 2.0 A | yes | drive zcar: 1.74 | - |
| 6 | 2.5 kg counterweight 100 mm behind the trunnion | no | drive ystage_stroke: 1.22 | drive ystage_stroke 1.22 < 1.5 |
| 6 | 2.5 kg counterweight 100 mm behind the trunnion + pitch motor current 2.0 A | no | drive ystage_stroke: 1.22 | drive ystage_stroke 1.22 < 1.5 |
| 6 | 2.5 kg counterweight 100 mm behind the trunnion + Y motor current 2.0 A | yes | drive zcar: 1.51 | - |
| 6 | 2.5 kg counterweight 100 mm behind the trunnion + pitch motor current 2.0 A + Y motor current 2.0 A | yes | drive zcar: 1.51 | - |
| 8 | Y pulley 16T (32 mm per rev, from 40) | no | drive pitch: 1.43 | drive pitch 1.43 < 1.5 |
| 8 | Y pulley 12T (24 mm per rev) | no | drive pitch: 1.43 | drive pitch 1.43 < 1.5 |
| 8 | pitch motor current 2.0 A + Y pulley 16T (32 mm per rev, from 40) | yes | drive ystage_stroke: 1.52 | - |
| 8 | pitch motor current 2.0 A + Y pulley 12T (24 mm per rev) | yes | drive zcar: 1.74 | - |
| 8 | Y motor current 2.0 A + Y pulley 16T (32 mm per rev, from 40) | no | drive pitch: 1.43 | drive pitch 1.43 < 1.5 |
| 8 | Y motor current 2.0 A + Y pulley 12T (24 mm per rev) | no | drive pitch: 1.43 | drive pitch 1.43 < 1.5 |
| 8 | pitch motor current 2.0 A + Y motor current 2.0 A + Y pulley 16T (32 mm per rev, from 40) | yes | drive zcar: 1.74 | - |
| 8 | pitch motor current 2.0 A + Y motor current 2.0 A + Y pulley 12T (24 mm per rev) | yes | drive zcar: 1.74 | - |
| 9 | 4 kg counterweight 100 mm behind the trunnion | no | drive ystage_stroke: 1.22 | drive zcar 1.4 < 1.5; drive ystage_stroke 1.22 < 1.5 |
| 9 | 4 kg counterweight 100 mm behind the trunnion + pitch motor current 2.0 A | no | drive ystage_stroke: 1.22 | drive zcar 1.4 < 1.5; drive ystage_stroke 1.22 < 1.5 |
| 9 | 4 kg counterweight 100 mm behind the trunnion + Y motor current 2.0 A | no | drive zcar: 1.4 | drive zcar 1.4 < 1.5 |
| 9 | 4 kg counterweight 100 mm behind the trunnion + pitch motor current 2.0 A + Y motor current 2.0 A | no | drive zcar: 1.4 | drive zcar 1.4 < 1.5 |
| 14 | 2.5 kg counterweight 100 mm behind the trunnion + Y pulley 16T (32 mm per rev, from 40) | yes | drive zcar: 1.51 | - |

Costs are the study's own estimates; the search only orders by them. Nothing was built or tested.
Note: the counterweight option was written for r14. Stinger r14b already builds a counterweight (303 SS core, CoM 0.4 mm behind the trunnion), so a further 2.5 kg would be on top of it; the 1.5 in variant here is built from the r14 manifest as it stands, so read the counterweight rows as "the same kind of change", not as a drawing.
