# Experiment: does the physics judge agree with five open robots? (3 Dec 2026)

**Question.** Fed only published numbers, does `phlasma cad judge` pass what the vendors say works and flag what they say fails, and when it does not, can the simulator's parameters be calibrated (step 6) without adding a rule?

**Designs.** PAROL6, Annin AR4, SO-ARM101, OpenMANIPULATOR-X, OpenArm 2.0 (sources and licences in `sources.md`). One joint per arm carries the arm and the payload at the worst posture (stretched out). Self torque and reach come from the published URDFs for PAROL6, SO-101 and AR4 (CAD masses), from the OpenArm docs plus our own estimate for OpenArm, and from the e-Manual plus our own estimate for OpenMANIPULATOR-X. Uncertainty not measured is passed to the judge per joint (`extra_uncertainty`: self-weight part x 0.10 for CAD masses or 0.30 for our estimates, payload arm x 0.03).

**Ground truth, and its limits.** The vendor's own rating (a design rated for X works at X) or documented behaviour (AR4 J2 gearbox permissible 25 N.m; XM430 stall 4.1 N.m; PAROL6 "payload over the limit loses steps"). This is evidence grade B: published claims, not our measurements and not an independent build history. Expectations were committed before the first run (`expected.json`). Two cases are predictions with no ground truth and are not scored.

**Runs.**
1. First run, estimated masses: 4 of 8 ground-truth cases right. Every miss was a false fail (the judge too cautious).
2. After replacing estimated masses by URDF-derived ones where they exist, and computing the extra uncertainty per joint by the rule above (this rule was set after seeing run 1; both runs are kept in `results_*.json`): still 4 of 8.
3. Calibration, no new rule:
   * New physics for a load held for a limited time (`peak_nm`, `hold_s`, parameter `drive.thermal_tau_s`, a first-order winding heating model with its own analytic benchmark). It changes nothing for drives that do not give a peak torque.
   * `drive.need_error` for CAD-derived static holds bounded by the vendor ratings: largest sd (0.11) at which PAROL6, SO-101, OpenMANIPULATOR-X and AR4 still pass at 99 %. It is a bound, not a measurement, and is written to `calibration_cad_static.json` only. The product default (0.25) is unchanged.
   * Result: **7 of 8** ground-truth cases right.

**Leave-one-robot-out check of the bound.** Fitting on three robots and testing on the fourth: AR4, OpenMANIPULATOR-X and SO-101 held out all correct. PAROL6 held out is not: the bound from the other three (0.17) fails PAROL6 at its rating. PAROL6 has the thinnest margin (1.35x) and alone sets the bound, so the bound is not shown to generalize beyond these four.

**Open miss.** OpenArm at its 4.1 kg nominal rating: P(pass) 0.84, median margin 1.18x, so the judge says "not proven to 99 %" where the vendor says it holds for a minute. Its pass hangs on two assumptions the study cannot check (motor thermal time constant, arm mass beyond the shoulder). Fixing it by shrinking uncertainty would be tuning to the answer; it needs a measured hold test. Left open.

**Known weak spots flagged.** AR4 J2 at 2.2x payload: the 25 N.m gearbox cap is reached (P 0.52, margin 1.01). OpenMANIPULATOR-X at 2x payload: stall exceeded (P 0.31). PAROL6 at 2x payload: margin 1.07, flagged only marginally; the static judge cannot see the dynamic limit the docs rate, which is a model gap. SO-101 7.4 V: passes bare (margin 1.5) but leaves room for only about 0.02 kg at 99 %, which is a prediction, not a verified weak spot.

**What this does and does not show.** The judge reproduces vendor-rated pass/fail at the worst posture for four of five robots after one structural fix and one bounded parameter. It does not show the judge is right about hardware, because the ground truth is published ratings. The next evidence that counts is a measured test (Stinger staged tests).

Files: `robots.py` (sourced inputs), `expected.json` (pre-registered), `run.py`, `calibrate_need_error.py`, `report.py`, `page.py`, `results_*.json`, `summary.json`, `figures/`, `evidence/`, `index.html`.
