# False-pass score: known-wrong parts PHLASMA used to accept (1 Jan 2027)

Simulation only, nothing built. `tests/breakit/` holds 437 cases whose truth is known by construction, closed form or a published number. A **false pass** is a wrong part that PHLASMA's own
checks accept. "Before" is frozen in `tests/breakit/baseline.json`; "open" is what still passes today, each with its reason in `tests/breakit/open.json`. Reproduce: `PYTHONPATH=. python -m tests.breakit.harness`.

| Area | dev: bad cases | false passes before | crashes before | open now | held out: bad cases | false passes before | crashes before | open now |
|---|---|---|---|---|---|---|---|---|
| Parts, assemblies, STEP and mesh files | 42 | 34 | 5 | 0 | 39 | 29 | 5 | 5 |
| Engineering checks and generators | 40 | 32 | 1 | 0 | 41 | 28 | 5 | 1 |
| Laser, sheet metal, drawing and cut files | 41 | 40 | 0 | 2 | 53 | 42 | 2 | 3 |
| Feature history, part checks and edits | 19 | 13 | 4 | 0 | 12 | 2 | 9 | 1 |
| Garment drape | 25 | 18 | 0 | 17 | 18 | 9 | 0 | 9 |
| **Total** | **167** | **137** | **10** | **19** | **163** | **110** | **21** | **19** |

How to read it
- The cases were written by reading the code to find weak spots, so the "before" share is not a failure rate for ordinary jobs.
- One author wrote each lane's cases and fixes. Held-out cases were not used to design fixes, with these exceptions: 19 fabrication cases (`p2-`) were written after the fixes, one of them led to a further fix, and
  two geometry cases influenced a fix (see `breakit_geometry.md`). Held out here means untuned, not blind.
- In geometry, 11 dev and 6 held-out cases count as caught because the run now lists the check under `not_checked`. A clean result is `status: ok` AND an empty `not_checked`.
- The garment code was not changed: its open cases belong to the jacket work. No numeric check here can say whether a coat looks like the photo.

Published benchmarks: [CADGenBench](cadgenbench.md) (16 of 81 tasks, not the official score). CADTestBench, CADAgentBench and MUSE: not run yet. Details per area: `breakit_geometry.md`, `breakit_verifier.md`, `breakit_fab.md`, `breakit_garment.md`.
