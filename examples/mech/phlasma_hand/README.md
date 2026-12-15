# PHLASMA hand 1: real assembly

Mech assembly of the single-motor underactuated hand from `experiments/open_hand/` (dims from the optimized design), built as parts with joints, mates, fits and function checks.

- 27 parts: palm, 3 x (clevis mount, proximal, distal, urethane pad, 2 bought pins), equalizer slider, 2 rockers (2:1 whiffletree), 2 pivot pins, motor bracket, XM540 envelope, spool.
- 26 joints: 10 moving (slide, eq1, eq2, motor shaft, 6 finger joints), the rest fixed. Names are the NX hand-off names.
- Declared: 14 mates, 7 fits, 2 function checks (equal-tension ratio, finger pose evaluates).

`python examples/mech/phlasma_hand.py` builds it; `Mech.check()` report is `check_report.json`.

## Result
Mobility, motion sweep (zero clashes, no too-tight pairs over 396 poses), limits, function, fits, walls, mates: pass.
**Purchasable: fails, on purpose.** Motor price and the pin part numbers are class estimates, not checked quotes, so `verified` is False. The report is not "ready" until a person confirms them.

## Limits
- The pin_r2 fit is not declared: the fit check measures the whole pin length, and that pin is longer than the rocker bore. Its mate is checked.
- Finger wrap check only confirms the pose evaluates; the force and hold numbers come from the sim in `open_hand/`, not from this model.
- Motor is a datasheet envelope, no internal geometry.
