# Stinger r15: Monte Carlo on assumed drive inputs (48 samples, simulation only)

Inputs and ranges: see `stinger_monte_carlo.py`. Requirement 1.5x.

| Drive | P(margin >= 1.0), never stalls | P(margin >= 1.5) | min | median |
|---|---|---|---|---|
| pitch | 100% | 100% | 1.70 | 2.19 |
| zcar | 100% | 98% | 1.42 | 1.96 |
| xstage_F1800 | 100% | 100% | 4.23 | 4.72 |
| ystage_stroke | 100% | 69% | 1.28 | 1.76 |
| geneva_crank | 100% | 100% | 38.35 | 43.23 |

All drives pass together in 67% of samples.
