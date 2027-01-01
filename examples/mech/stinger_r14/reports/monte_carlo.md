# Stinger r15: Monte Carlo on assumed drive inputs (48 samples, simulation only)

Inputs and ranges: see `stinger_monte_carlo.py`. Requirement 1.5x.

| Drive | P(margin >= 1.5) | min | median |
|---|---|---|---|
| pitch | 52% | 1.22 | 1.56 |
| zcar | 46% | 1.08 | 1.49 |
| xstage_F1800 | 100% | 4.23 | 4.72 |
| ystage_stroke | 69% | 1.28 | 1.76 |
| geneva_crank | 100% | 38.35 | 43.23 |

All drives pass together in 25% of samples.
