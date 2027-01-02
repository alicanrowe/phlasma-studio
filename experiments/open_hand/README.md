# OpenHand Model O as a calibration reference for the judge (4 Dec 2026)

**Licence line.** The OpenHand hardware files are CC BY-NC 3.0 (non-commercial). They are used here only as a reference to check PHLASMA's judge, the same way the five open arms were. `mass_model.py` reads the reference STL files at run time to take a volume (one number per part) and keeps no geometry. The hand in `hand_env.py` is original: own rounded dimensions, topology taken from the published description (3 fingers, 2 phalanges, one tendon each, return springs). Nothing from the reference ships in a PHLASMA product or bundle, and this folder must stay out of any commercial bundle.

**Published figures checked** (Yale Model O page, vendor claims, evidence grade B): 750 g, 3 fingers, 4 actuators (XM430), holding force 11 to 13 N ("holding force" is not defined on the page). Rule and assumptions were committed first in `expected.json`.

## Step 1: what the judge predicts
| quantity | prediction | published | verdict (rule in expected.json) |
|---|---|---|---|
| mass | 676 g (627 to 725 g for print fill 0.35 to 0.65) | 750 g | **pass**, -10 % |
| holding force | sim ceiling: 95 % of randomized objects held at 18 N weight at full stall (4.1 N.m); 78 % at 24 N | 11 to 13 N | **miss as a point prediction** (about +50 to +100 %); consistent as a ceiling only |

Mass: 4 x XM430-W350 (82 g each, datasheet) + 315 cm3 of printed parts x 1.04 g/cm3 x 0.5 fill + fasteners, pins, standoffs from the OTS list + estimated urethane pads. It under-predicts by about 75 g, the right sign: wiring, the controller board and print overfill are not in the budget. The fill factor of 0.5 was set before running and was not tuned; 0.65 would sit inside 3 % but that would be tuning to the answer.

Force: the real hand's 11 to 13 N is far below what the motors and tendon can deliver, so it is set by something the published specs do not give (current limit in software, finger structure, pad friction). In the sim the same grasp succeeds at about 23 % at 12 N when the motors are limited to 40 % of stall, 75 % at 70 %, 97 % at 100 %; the published figure is therefore consistent with a current limit somewhere between 40 % and 70 % of stall, but that is a fit, not a prediction. Step 6 (calibrate from a measured hold test) is what would close it.

## Step 2: grasp sim (MuJoCo, original 3-finger tendon hand)
Randomized: object radius 22 to 36 mm, friction 0.4 to 1.2, 4 mm placement error, joint noise. Task: close, lift 4 cm, hold 1 s. Held-out episodes: 40 per cell (`hold_sweep.json`). Success by object weight, constant maximum squeeze:

| motor limit | 1 N | 4 N | 8 N | 12 N | 18 N | 24 N |
|---|---|---|---|---|---|---|
| 0.41 N.m (10 %) | 0.28 | 0.05 | 0 | 0 | 0 | 0 |
| 1.64 N.m (40 %) | 0.72 | 0.65 | 0.35 | 0.23 | 0.10 | 0.03 |
| 2.87 N.m (70 %) | 0.97 | 0.95 | 0.88 | 0.75 | 0.60 | 0.35 |
| 4.10 N.m (100 %) | 1.00 | 0.97 | 0.97 | 0.97 | 0.95 | 0.78 |

Design sensitivity (`design_sweep.json`, 40 % of stall, 8 N): distal-joint moment arm 3 / 6 / 8 mm gives 0.17 / 0.30 / 0.47 success; the return-spring stiffness (0.01 to 0.06 N.m/rad) changes nothing. So the judge can rank this design choice from the sim; the static judge cannot see it.

Learning: I did not train a policy here. With one scalar command per finger and a motor already saturated at the limit, a learned squeeze has no headroom over "squeeze fully"; learning only pays off with something to decide (abduction of two fingers to switch between spherical and power grasp as the real Model O does, or gaiting as in Model Q). That is the next experiment, not a result.

## Limits
* Sim only; nothing measured. Reference figures are vendor claims.
* Pulley radius (12 mm), phalanx lengths, moment arms (8 mm and 3 to 8 mm), springs, pad friction and contact softness are my assumptions from published overall dimensions, not the real hand's values. XM430 current limit unknown.
* The mass pass depends on estimated urethane (about 55 g) and fastener masses; the fill factor is a generic guess.
* Model T (single motor, pulley differential) and Model Q (finger gaiting) are not modeled yet.

Files: `expected.json`, `mass_model.py`, `mass_result.json`, `hand_env.py`, `hold_sweep.py`, `hold_sweep.json`, `design_sweep.py`, `design_sweep.json`. Run: `python3 mass_model.py <openhand-hardware clone>`, `python3 hold_sweep.py`, `python3 design_sweep.py`.

## Step 3: PHLASMA generates its own underactuated hand from a requirement (`own_hand.py`, `judge_hand.py`, `rating.py`)
**Requirement** (`own_hand_evidence.json`): three fingers, one actuator (equal-tension differential), hold a 10 N cylinder of 40 to 72 mm diameter with surface friction 0.4 to 1.2 and 4 mm placement error at 95 % success, at most 600 g, FDM printable. Original design, no reference geometry.
**Method (fixed approach, no hard rules):** goal-backwards search (CEM, 8 generations x 32 candidates x 16 randomized episodes) over moment arms, phalanx lengths, finger width and pulley radius; the MuJoCo hold sim is the judge; the motor is chosen by trying the lightest first; the motor is also judged by `phlasma.cad.judge.drive_judge` (need = 3 x tendon force x pulley radius, calibrated need error, 99 % confidence). Held-out 100 episodes per verdict.

| motor (stall, mass) | sim hold at 10 N, designed | same, reference-like geometry | tendon N available / needed (95 %) | drive judge | mass | verdict |
|---|---|---|---|---|---|---|
| XL430-W250 (1.5 N.m, 57 g) | 0.08 | 0.00 | 46 / 208 | fail, P 0.001 | 337 g | fail |
| XM430-W350 (4.1 N.m, 82 g) | 0.63 | 0.07 | 131 / 254 | fail, P 0.03 | 363 g | fail |
| XM540-W270 (10.6 N.m, 165 g) | **0.99** | 0.72 | 418 / 317 | fail, P 0.886, margin 1.31 | 430 g | **fail at the 99 % bar** |

Designed XM540 hand (mm): moment arms 7.3 / 6.9, phalanges 55.9 / 50.9, finger width 12.7, pulley radius 4.2.

**Result, stated plainly.** The sim says the XM540 design holds 10 N objects in 99 % of held-out randomized cases, but the motor judge does not certify it at the project's 99 % bar (margin 1.31 x). Its rating by `rating.py`: needed tendon force barely falls with weight (268 N at 5 N, 317 N at 10 N) because the worst-case objects (low friction, small radius, placement error) set it, not the weight. Drive-judge P(pass) is 0.98 at 5 N and 0.95 at 7 N, so the design is rated **about 7 N at 95 % motor confidence, not 10 N at 99 %**. The optimizer maximised hold success at the available force; it did not minimise the needed force. The next step is to optimise to margin (minimise needed force subject to the hold), or re-state the requirement.
Also: the search improves a reference-like geometry (0.72 to 0.99 on the 165 g motor; 0.07 to 0.63 on the 82 g motor), a real design gain. A single-motor hand needs a very small pulley (4 to 5 mm) and about two motor turns of travel, which is an assumption not yet checked against a real build.

Limits: same as above; additionally the motor hold derate (0.5), travel limit (2 turns), the 3 x equal-tension differential with no friction loss, 3-contact power grasp only, and no printed-part strength check. No CAD of this hand was generated yet, so nothing here is printable as is.

### Optimize to margin (second round, same requirement)
The first round maximised hold success at the full available force. The second round searches with only a fraction of the available tendon force (`MARGIN_F`), so a design that holds there has headroom.

| search force | design | held-out hold at full force | needed tendon force (95 %) / available | drive judge P (99 % bar) | mass |
|---|---|---|---|---|---|
| 100 % (round 1) | moment arms 7.3 / 6.9 mm, rp 4.2 mm | 0.99 | 317 / 418 N (1.32x) | 0.886 | 430 g |
| 55 % | moment arms 8.7 / 8.6 mm, phalanges 59.7 / 51.7, width 19.2, rp 5.1 mm | **1.00** | **244 / 343 N (1.41x)** | **0.939** | 447 g |
| 40 % | similar | 0.97 | 264 / 348 N (1.32x) | lower | 445 g |

Best design now clears the sim hold at 100 % of held-out cases and the motor judge at P 0.939, which is **still below the 95 % and 99 % bars** (this judge uses the product default 25 % need error, uncalibrated; I did not shrink it to pass). Searching with less force did not help further (40 % is worse), so on this requirement (friction down to 0.4, 4 mm placement error, 40 to 72 mm objects) the plateau is about 1.4x motor margin. To clear the bar: a higher torque or lower-travel pulley (3 turns instead of 2 is an unchecked assumption), a tighter requirement (friction at least 0.5 or a tighter placement error), or a measured need error from a hold test. `own_hand_XM540-W270_margin055.json` is the best design; `..._margin040.json` the negative result.

## Clearing the 99% motor bar (5 Dec): a reduction stage, same judge
`reduction.py` / `reduction.json`. The grasp sim need (243.8 tendon N at 95% hold) and the judge (confidence 0.99, need_error sd 0.25) are unchanged. The only change is hardware: a reduction stage of ratio N between the motor and the spool, eta 0.9 and +60 g (both estimates). Motor-side need = 3 F rp / (N eta).

| ratio | motor need N.m | P pass | pass at 99% | mass g |
|---|---|---|---|---|
| 1.0 | 3.76 | 0.939 | no | 447 |
| 1.2 | 3.49 | 0.974 | no | 507 |
| 1.3 | 3.22 | 0.9935 | yes (barely) | 507 |
| 1.5 | 2.79 | 0.9998 | yes | 507 |
| 2.0 | 2.09 | 1.000 | yes | 507 |

Suggested: 1.5:1 (leaves real margin). Costs: backlash, closing speed lower by 1/N, one more part to build. A smaller spool was not used: it needs a stronger cable and a tighter bend radius, and that limit is not modelled, so shrinking rp would only look better on paper. Simulation and a datasheet only; nothing built or measured.

## Cable and spool sized (5 Dec, `cable_spool.py` / `cable_spool.json`)
The reduction study above ignored the cable. Adding it (class estimates: UHMWPE break 800 N/mm2 x d2, 30% lost at a 6 d spool bend, safety factor 3, motor current limit set at 1.5 x the need) changes the answer, because the cable diameter sets the smallest spool, and the spool radius sets the motor torque:

| falls | reduction | cable mm | spool radius mm | motor need N.m | P pass | mass g |
|---|---|---|---|---|---|---|
| 1 | 1:1 | 2.42 | 7.3 | 5.32 | 0.49 | 447 |
| 1 | 1.5:1 | 2.42 | 7.3 | 3.94 | 0.91 | 507 |
| 1 | 2:1 | 2.42 | 7.3 | 2.95 | 0.9988 | 507 |
| 2 | 1:1 | 1.71 | 5.1 | 1.98 | 1.000 | 455 |
| 3 | 1:1 | 1.40 | 4.2 | 1.13 | 1.000 | 463 |

So the 1.5:1 suggestion above is withdrawn: with a real cable it only reaches 0.91. Simplest passing option: a 2-fall block (cable runs over a pulley on the equalizer slider), no gearbox, 455 g, P 1.000. Cost: 1.86 spool turns (inside the 2-turn travel assumption, thin), cable and pulley friction (0.95 per pulley) are assumed. Nothing built or measured.

## Braided-tendon finger drive: stretch and creep (6 Dec, `tendon_hand.py`, `tendon_compare.py`, `tendon_creep.sealed_record.json`)
Original model: each finger cable is a MuJoCo spring tendon (pulls, never pushes) from a force-limited spool, with axial stiffness EA/L and log-time creep that lengthens the cable permanently. All cable numbers (EA 28 kN, 0.25 m path, 1150 N break, creep constant 0.02) are class estimates. No vendor figures are used as inputs; claims made by others about braided-tendon hands are unverified and not relied on.

Needed tension for 10 N at 95%, same design and objects (24 episodes per bisection step, so about +/-10%):

| drive | needed tension N | spool travel mm (of 30) |
|---|---|---|
| rigid ideal tendon | 238 | 0 |
| stretch only, current-limited spool | 238 | 4 |
| stretch + creep, 1 h hold, current-limited | 219 to 241 | 7 to 12 |
| stretch only, spool locked | 251 | 4 |
| locked, creep, 1 min hold | 432 | 8 |
| locked, creep, 1 h hold | none up to 700 | 8 |

A current-limited spool keeps the hold margin of the rigid version and pays in travel; a locked spool loses tension as the cable creeps, so it needs a retension loop or tensioner. The record is sealed (SHA-256, unsigned). Simulation only.

### Retension schedule (`tendon_hand.py` retension_s, `tendon_retension.py`, `tendon_retension.sealed_record.json`)
Locked spool, 300 N per finger cap, one real hour of hold, creep constant 0.02 (assumed): no retension 0/24 holds; every 60 min 0/24; every 30 min 0/24; every 15 min 2/24; every 5 min 24/24; every 1 min 24/24. An always-pulling servo spool holds 24/24 at 16 mm of travel. So a locked drive needs a retension about every 5 minutes, or a current-limited spool. Estimates for the creep constant and stiffness; simulation only; sealed unsigned.

## Closed-loop retension (6 to 8 Dec)

`tendon_retension_closed.py` retensions when sensed cable tension (load cell or motor current) falls below a fraction of its lift-off value, instead of on a timer. Same assumed creep (0.02), EA 28 kN, 300 N cap, 1 hour hold, 24 episodes per row. Simulation only; every number rests on assumed creep and sensing.

| Trigger | Sensing noise | Success | Retensions per hour |
|---|---|---|---|
| 95% of lift-off tension | 0 | 1.00 | 9.4 |
| 90% | 0 | 1.00 | 5.2 |
| 80% | 0 | 1.00 | 3.1 |
| 90% | 5% | 1.00 | 8.9 |
| 90% | 15% | 1.00 | 17.2 |

Fixed timers (tendon_retension.json) needed 300 s (17 per hour) to hold; 900 s and slower failed. Triggering on tension holds the load with about 3 to 5 retensions an hour because creep is fastest early and the loop follows it. Noisy sensing costs retensions (15% noise is as many as the best timer), not success. The 80% trigger was not tested for tension margin at a heavier load.
