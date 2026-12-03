# Prioritized improvement backlog

Order: robotics first, then anything that unblocks a sale, then garment. Each item names the check that proves it.
Take one at a time: change, check, PR. Do not start anything marked blocked.

## Robotics and mechanisms (first)
| # | Item | Done when | Blocked by |
|---|---|---|---|
| R1 | Commit the stress solver (`tiltload.py`, mesh step) as `phlasma/cad/stress/` with a test reproducing the yoke catch | test passes on the public repo | file transfer from tower over a private path |
| R2 | `fasteners` check in `cad buildable` (every touching structural pair has a drawn screw) | planted-mistake test; Stinger fails it until holes exist | none |
| R3 | Add screw holes and fasteners to Stinger plates, apply full-height yoke beam, re-run walls, drives, clearance, tilt | all checks pass; heat maps regenerated; new quote | R1, R2, alican's yes on 0.8 kg and cost |
| R4 | Model joints in the stress solver (bolted, not rigid) | tilt result shown with joint stiffness stated | R1 |
| R5 | Generalize heat-map export (`PLATES`, `GROUPS`, poses as job data) so any mechanism gets a before/after | second mechanism renders without editing scripts | merge `cad-heatmaps` |
| R6 | Quadruped: calibrate against published open-robot data (Solo, Mini Cheetah, Doggo); no hardware purchase | model reproduces published numbers within stated error | none |
| R7 | VEIN (Flipper-class multi-tool, under $5k, sub-GHz receive only): build the same checks | buildable + stress + heat maps pass | R1 |
| R8 | Every new catch becomes a check automatically: `phlasma lessons add` writes the catches.json entry, LESSONS.md row and a test stub | one command, validated JSON | none |

## Sale readiness (licences)
| # | Item | Done when |
|---|---|---|
| L1 | Replace Gmsh (P3) | stress solver runs with no GPL mesher |
| L2 | Finish PR 26 glove comparison and merge | before/after glove solve on the tower within tolerance |
| L3 | Keep `credits.json` in step with every new dependency | CI check that every `pyproject` dependency appears in credits |

## Optimizer and learning
| # | Item | Done when |
|---|---|---|
| O1 | Run PR 25 on the tower for the glove; record what it finds | study report in the repo; v7 hump 2.18 mm reduced under 2 mm without moving a limit |
| O2 | Robot shaft and plate sizing from loads, using the 2x drive rule | optimizer finds a passing design for the Stinger drives |
| O3 | Grow the dataset ([dataset/README.md](dataset/README.md)) from every new run; hold out the last month for evaluation | `build_dataset.py` run in CI |

## Garment (after robotics)
| # | Item | Done when |
|---|---|---|
| G1 | Glove humps below 2 mm with donning margin at least 1 (P5) | fit report passes both |
| G2 | IKIYA jacket detail and heat-map views (P7) | target views agreed with alican, then rendered |
| G3 | Jacket batch with clipping gate on tower | `queue_jackets.txt` all `ok` |

## Housekeeping
Untrack `build/lib/`; keep `jobs/`, renders and unreleased patterns out of this public repo; one PR per change; commits
as Alican Rowe with no trailers.

## Guardrails when working unsupervised
Tests first, one change per PR, no loosened limits, no deletions, no public pushes of private material, say calculated
vs measured, and stop and ask alican before anything that spends money, orders parts, or changes production.
