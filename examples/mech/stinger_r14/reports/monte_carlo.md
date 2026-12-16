# Stinger r14b: Monte Carlo on assumed drive inputs (48 samples, simulation only)

Inputs and ranges: see `stinger_monte_carlo.py`. Requirement 1.5x.

| Drive | P(margin >= 1.5) | min | median |
|---|---|---|---|
| pitch | 100% | 1.59 | 1.97 |
| zcar | 92% | 1.43 | 1.84 |
| xstage_F1800 | 100% | 4.70 | 5.20 |
| ystage_stroke | 50% | 1.11 | 1.54 |
| geneva_crank | 100% | 9.23 | 10.40 |

All drives pass together in 44% of samples.
