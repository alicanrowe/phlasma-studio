# Garment path: which wrong garments PHLASMA accepts

Simulation only, nothing built or measured. 1 Jan 2027, warp-lang 1.20.1 on CPU. Cases: `tests/breakit/cases_garment.py` (52: 30 dev, 22 held out),
garments: `tests/breakit/garments.py` (own patterns: pullover with sleeves and stand collar, vest, pinned skirt; 35 mm mesh), prototype:
`tools/garment_truth_check.py`. The text below describes PHLASMA before the fix.

**Since then (1 Jan 2027, later the same day):** the prototype is `phlasma/garment/truth_check.py` and runs inside every `drape`; put what was asked for under `"spec"` in the job. All 26 open garment
cases are closed (25 drapes and one loose-tile surface in `phlasma.cad.shape`), with no false alarm on the 7 good drapes. Differences from the prototype: the settled check reads the
last 0.25 s of the run itself (limit 25 mm/s p95, set after seeing both splits: good garments 1 to 17, falling 450); one piece passing through another is a new check; seam lengths and unsewn lines are
judged only against a stated seam list; the depth limit between vertices follows the mesh size. Without a spec 9 of 40 wrong drapes still pass, listed under `not_checked`.
On three fine-mesh coats (25,000 vertices) the checks take under a second and fail all three, on peak stretch and on sleeve undersides passing through the body at the armpit.

### A blind set of 63 more garments (1 Jan 2027)

`tests/breakit/cases_blind.py`: 51 wrong and 12 good, written by an author who had not seen the checks. First run, on commit 0d8ec8a, nothing changed for it:

| | first run | after the changes below |
|---|---|---|
| wrong garments caught | 47 of 51 | 51 of 51 |
| good garments passed | 8 of 12 | 8 of 12 as written; 11 of 12 with a longer or finer solve |

After this use the set is no longer blind, so the second column says only that the holes are closed, not how the next set would score.

* **Missed at first:** a vest worn inside out with the names tidied, a front asked face down and made face up, a skirt a quarter turn round, a skirt back to front.
  Now `faces` checks that each piece shows the side asked for (the pieces sewn together answer as one, by area, since the inner half of a sleeve is nearest the ribs), and `sides` also
  checks that a piece named or stated front or back lies there.
* **Good ones that fail:** an open-front vest still swinging after 0.35 s (ok after 1.5 s), eased sleeves with a seam gap of exactly 3.0 mm (ok with 20 iterations), a large top at 3.6 mm
  (ok with 30 iterations), and a turned-down collar that really does end up through the fronts. That last one is a fault of the simulation, kept open in `open.json`.
* **Nothing stated is no longer ok.** If nothing fails but the job leaves out the piece list, the seams, a measurement, the collar or the wearer's sides, the run ends `not_fully_checked` (exit code 5) and
  `must_state` names what is missing. Before, such a run said ok, and 9 of 40 wrong drapes got through that way.
* **Stretch:** no edge over 25 % and at most 0.1 % of edges over 10 %. The 25 % is a margin chosen here, two thirds of the 37 % at which cowhide breaks along the backbone
  (Marcinkowska & Zielinska 2018, JALCA 113:163, Table II). It is not a published limit for garments.
* A finished edge in `openings` ends where it meets an edge listed in `open_edges`, so an open front no longer joins hem and neck into one loop.

## What "ok" means today

`drape` returns ok when three numbers pass (`drape.py:453-461`): seam gap p95 < 3 mm, under 0.5 % of cloth **vertices** more than 0.5 mm inside the body,
and edge stretch p95 < 3 %. `glove` has the same form (p95 1 mm, 0.5 %, 3 %) plus a clipping gate. So ok says "most sewn pairs are closed, most vertices are outside,
most edges are not stretched". It does not say which garment this is, that it is worn, or that it has stopped moving.

* The maxima are written into the result and limited by nothing. Just under 5 % of sewn pairs may gape by any amount (a 60 mm tear passed),
  0.5 % of vertices may be any depth in the body (113 mm passed), and 5 % of edges may be stretched any amount (260 % passed).
* `job` keys that `drape` does not know are ignored in silence. There is no place to say what was asked for.
* A seam length mismatch over 4 % writes a `warn` line in the log and changes no verdict (`drape.py:256`).
* Outside the body counts as good at any distance, so a garment on the floor or in mid-air passes the penetration check. Nothing else asks whether it is worn.
* Edges under 2 mm are left out of the stretch number (`sim_xpbd.py:360`). If all are, the strain is set to zero and passes. Squashed edges are never looked at.
* When a pattern corner over 25 degrees falls inside a seam, the two sides can get different vertex counts. One vertex is then sewn to two, and the gap
  opens to 15-25 mm. The pattern comment says this mismatch is reported; it is only in `seams[].na/nb`, never a check. 1 of 40 real patterns had it.

## PHLASMA's verdicts

| | bad cases | false passes | good cases | false alarms | crashes |
|---|---|---|---|---|---|
| dev, before | 25 | 18 | 5 | 0 | 0 |
| dev, after the shape fix | 25 | 17 | 5 | 0 | 0 |
| held out, before and after | 18 | 9 | 4 | 0 | 0 |

"Before" is the frozen baseline. `garment/collar-flopped` was added and frozen later than the rest (still before any garment change, but after the shape fix, which does not touch it).
Shape cases are `phlasma.cad.shape`: 2 bad dev, 1 bad held out. The drape verb alone: 17 of 23 dev and 8 of 17 held out.

| planted error | PHLASMA said | seam gap p95 / max mm | note |
|---|---|---|---|
| one front panel missing | **ok** | 1.2 / 1.7 | |
| one sleeve missing (held out) | fail | 3.05 / 4.3 | accident: limit 3.0; an earlier trial with a longer sew phase passed at 2.58 |
| left and right labels swapped | **ok** | 0.9 / 2.7 | |
| sleeve sewn in by its cuff | fail | 19 / 35 | |
| sleeves in the wrong armholes (held out) | fail | 98 / 251 | |
| two left sleeves (held out) | fail | 13 / 24 | |
| panel cut mirror-image | fail | 7.8 / 20 | |
| side seam 38.5 mm out of register | **ok** | 1.2 / 4.1 | |
| sleeve turned 64 mm in its armhole (held out) | fail | 3.7 / 7.7 | thin margin |
| 5 % length mismatch eased in silence | **ok** | 2.9 / 4.2 | log warning only |
| 12 % sleeve cap ease (held out) | fail | 5.3 / 11 | |
| seam sewn end for end: skirt, sleeve (held out) | fail, fail | 29 / 39, 13 / 27 | |
| 100 mm too long; sleeves 80 mm short (held out) | **ok**, **ok** | 0.8 / 3.8, 2.4 / 3.7 | |
| 90 mm collar for a 45 mm stand | **ok** | 2.97 / 3.9 | thin margin; it stood up, so only its height is wrong |
| stand collar lying turned down | **ok** | 2.6 / 4.8 | the wrong-coat failure in small |
| no collar (held out) | fail | 3.2 / 4.4 | accident, thin margin |
| three sizes up; three sizes down (held out) | **ok**, **ok** | 0.4 / 1.9, 2.6 / 3.7 | |
| every piece face down (inside out) | **ok** | 0.9 / 3.5 | |
| cm read as mm; m read as mm (held out) | **ok**, **ok** | 0.05 / 0.06, 0.1 / 0.1 | a 6 cm vest; the second has no measured edge at all |
| density 10 times too high | **ok** | 0.8 / 3.0 | |
| stopped while moving; caught falling (held out) | **ok**, **ok** | 1.5 / 5.2, 0.05 / 0.06 | |
| skirt fell to the ankles | **ok** | 0.2 / 0.5 | |
| floating 0.9 m away; on the floor (held out) | **ok**, **ok** | 0.9 / 2.7 | |
| 4 % of pairs torn by 60 mm | **ok** | 2.6 / 60 | |
| whole collar seam half open by 25 mm (held out) | fail | 4.3 / 25 | |
| 4 vertices 113 mm inside the torso | **ok** | 2.6 / 4.8 | |
| cloth face through the forearm (held out) | **ok** | 0.9 / 2.7 | vertices are all outside |
| patch pulled into a 120 mm spike | **ok** | 0.9 / 2.7 | |
| hem folded up (held out) | fail | 0.9 / 2.7 | stretch at the fold |
| one NaN vertex; no steps run; no seams | fail, fail, fail | | NaN is caught only because NaN < limit is false |
| side seam left out; unasked pocket (held out) | **ok**, **ok** | 0.7 / 1.4, 1.3 / 3.3 | |

Repro for any row: `PYTHONPATH=. python3 -c "from tests.breakit import cases_garment as c; print(c.execute('garment/torn-4pct')[:2])"`.
All accepted cases are in `tests/breakit/open.json` with the owner. Verdicts marked "thin margin" can flip with the machine or the sew time, and a strict xfail would then report it.

## Proposal: say what was asked for, then check it

The prototype reads the job, the run folder and a `spec`, and returns ok, check_failed or **unproven**. A check without evidence is `not_checked`, is listed, lowers
`checked_pct`, and blocks ok when it is a required one.

1. Piece list, exact, with the wearer's side of each piece confirmed on the draped mesh.
2. Seam graph, exact. Length difference at most 3 mm or 1 %, unless the request states an ease range for that seam. No part of a sewn line left out.
3. Seam direction: no seam twisted, no piece face down against its neighbours (sign of each outline at the seam, two-coloured over the graph).
4. Finished measurements on the draped cloth: length through a piece, girth at a height, finished edges (hem, cuffs), collar height, and collar type from how far its free edge rises over its seam.
5. Settled: the run is resumed for 0.25 s from drape's own checkpoint. p95 movement at most 8 mm/s, max 40 mm/s.
6. Seam gap, stretch and penetration with a max as well as the percentile, plus each seam's own median, squashed edges, unmeasured edges, and edge midpoints and face centres for penetration.
7. Worn: garment centre near the body's centre, top and bottom in the stated height range, off the floor.
8. Simulated fabric numbers equal to the ones asked for.

Inside `drape` this needs: a `spec` key, the final velocity or a second state saved, and a max limit beside each p95. The limits are in `LIMITS`; apart from PHLASMA's own three and the
37 % break elongation (source in the file) they were **chosen here**, on dev cases with a 35 mm mesh. They need checking on a fine-mesh coat before use as a gate.

### Prototype score (drape cases only)

| | false passes | false alarms |
|---|---|---|
| dev | 0 of 23 | 0 of 4 |
| held out, run once, no change afterwards | 0 of 17 | 0 of 3 |

Read this with care. The same author wrote the cases and the tool, and knew the held-out list while writing it, so it is held out from tuning but not blind. Every case came with a full spec.
With no spec, the checks that need none still find 17 of 23 dev and 15 of 17 held out. They miss swapped labels, inside out, wrong length, wrong size, wrong collar height and wrong density.
Good cases number only 7, so the false alarm rate is poorly known.

### Real patterns: GarmentCodeData v2

Korosteleva et al., ECCV 2024, https://doi.org/10.3929/ethz-b-000690432, licence CC BY 4.0 (record's `dc.rights.license`), 368 GB. The first 400 MB of batch 0's default-body and random-body
archives were streamed: 272 and 275 patterns, 8501 and 8866 seams. Nothing of it is in this repo. Only the pattern-side checks ran (`tools/bench_gcd_patterns.py`), on dev = default body, held out = random body.
The two hold the same designs on other bodies, so the second is not independent.

| | default body | random body |
|---|---|---|
| seams equal within 1 % | 67.5 % | 67.2 % |
| seams over max(3 mm, 1 %) | 27.1 % | 26.2 % |
| seams over PHLASMA's warning, max(3 mm, 4 %) | 25.9 % | 24.7 % |
| patterns as drawn, ease stated: false alarms | 1 of 272 | 1 of 275 |
| panel missing / one seam forgotten: found | 272, 272 of 272 | 275, 275 of 275 |
| two seams swap partners: found | 256 of 272 | 259 of 275 |
| one panel 5 % taller: found | 219 of 272 | 228 of 275 |
| cm read as mm, from the pattern alone: found | 231 of 272 | 233 of 275 |

* A quarter of real seams are gathered or eased on purpose. So a fixed length limit cannot replace a stated ease, and PHLASMA's 4 % warning would fire on most real patterns.
* Misses: swaps between mirror-image edges of equal length, 5 % of a small piece (under 3 mm), and floor-length panels that still look like a small piece at a tenth of the size.
* The false alarm is a real 80 mm long skirt of 14 small panels, under the 100 mm size floor.
* The dataset gives no seam direction, so the direction check was not tested on it. Its draped meshes were not used.

### Cusick drape coefficient (calibration)

Yun & Yun 2023, Fashion and Textiles 10:35, https://doi.org/10.1186/s40691-023-00355-7, CC BY 4.0, Table 1(a): 9 fabrics with measured drape coefficient (ISO 9073-9, 15 cm specimen on a 9 cm disk),
weight and cantilever overhang (ISO 9073-7). The overhang's unit is not printed; mm is inferred. `tools/bench_cusick.py`, h = 10 mm:

| fabric | R1 | R2 | R3 | R4 | R5 | R12 | R23 | R34 | R45 |
|---|---|---|---|---|---|---|---|---|---|
| measured % | 21.9 | 34.7 | 47.8 | 78.4 | 94.7 | 26.7 | 37.5 | 52.7 | 86.4 |
| sim, quadratic bending | 43.7 | 50.5 | 66.4 | 90.5 | 78.6 | 65.5 | 75.6 | 75.4 | 78.0 |
| sim, drape's default (cross springs) | 89.6 | | | | 89.6 | | | | |

* The default bending gives the same answer for a 63 g/m2 and a 305 g/m2 cloth. A default drape says nothing about the fabric, which is why the density case cannot show in the result.
* With `bend_G` the mean absolute error is 21 points. At h = 7.5 mm R1 and R5 move by about 1 point, so mesh size does not explain it. Woven cloth shears easily and this model does not; that is a likely cause, not a tested one.
* These are woven fabrics. No drape coefficient for leather was found, so this says nothing direct about the coat.

## What no numeric check here can decide

* Whether the garment looks like the photo: silhouette, lapel roll, collar style beyond height and stand or fall, or any proportion nobody put a number on. Another thread scores silhouette; a person still has to look.
* Whether the spec itself describes the right coat. A wrong spec passes perfectly.
* How the drape looks (folds, sheen, stitching), how it feels to wear, and anything about the real hide.

## Not done

* FreeSewing patterns were not used and their licence was not checked. No fine-mesh coat was run through the prototype. The glove verb was read, not run against wrong gloves.
* `phlasma.cad.shape`: a surface with no shared edge used to pass with an infinite radius and now fails. Held out and still open: loose flat tiles. Also seen: faces with NaN corners are dropped on load without a word, so a surface with holes passes.
* The lane takes about 4.5 minutes here (52 cases, longest 15 s; over the two-minute target, mostly the 36 real drapes) and skips where warp-lang or scikit-image is missing.
