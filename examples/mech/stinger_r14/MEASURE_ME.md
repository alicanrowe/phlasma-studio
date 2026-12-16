# Measuring the six Harold & Saxon chisels (for Stinger)

Tools: digital calipers (0.01 mm), a straightedge, feeler gauges, and a protractor or the angle gauge you already have. Write numbers in millimetres. Do this for each of the six (1/4, 3/8, 1/2, 5/8, 3/4, 1 in). Measure each dimension twice and write the average. Photo of each chisel on a ruler is a bonus.

| # | What | How |
|---|---|---|
| 1 | Blade width | across the blade at the edge, then 20 mm back from the edge (sides may taper) |
| 2 | Thickness at the edge | back face to bevel start, 10 mm behind the tip |
| 3 | Thickness at the shoulder | where the blade meets the ferrule/neck |
| 4 | Blade length | tip to the ferrule face |
| 5 | Overall length | tip to end cap |
| 6 | Handle length and max diameter | ferrule face to end cap; widest point |
| 7 | Primary bevel angle | protractor on the bevel against the back face |
| 8 | Secondary bevel angle and land width | the short second bevel, land measured along the blade |
| 9 | Side bevels (the sloped long edges) | width of the flat on the back face between the two side bevels |
| 10 | Back flatness | straightedge on the back near the edge, feeler gauge under it |
| 11 | Steel | the marking on the blade (Ultimax M2 HSS or Pro PM HSS, 64 to 66 HRC) |

Why each matters: the Lie-Nielsen guide projection (38.10 mm for 25 degrees) depends on edge thickness and bevel angle, the jaw clamp depends on the side-bevel lands, and the angle error budget (0.11 deg RSS) needs the real back flatness. Put the numbers straight into `chisel_params.json` (value and source) and tell me.

Also measure two things the design only assumes (stone drag on the chisel, and how fast the stone cuts steel): `BENCH_TESTS.md` has the bench protocol and `tools/bench_calc.py` turns the readings into the updated Y drive margin and honing time.
