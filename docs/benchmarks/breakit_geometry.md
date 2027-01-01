# Breaking the CAD checks: geometry, mechanisms, STEP

Wrong geometry with a known truth is put through the real verbs (build, check, check_mesh, remesh, nx_import, mech, mech_mates); a bad part that
passes is a false pass, a sound part that is refused is a false alarm. 111 cases in `tests/breakit/cases_geometry.py`, truth by construction or
closed form, stated in each case. Simulation only: nothing here was made or measured.

    PYTHONPATH=. python -m tests.breakit.harness geometry      # needs build123d with OCP (see "Environment")
    PYTHONPATH=. python tools/bench_nist_step.py /somewhere/outside/the/repo --out scores.json

## Score

The baseline was frozen and committed before any fix. Fixes were made against the dev cases.

| split | cases (bad / good) | false pass before | after | false alarm before | after | crash before | after |
|---|---|---|---|---|---|---|---|
| dev | 56 (42 / 14) | 34 | 0 | 2 | 0 | 5 | 0 |
| held out | 55 (39 / 16) | 29 | 5 | 2 | 0 | 5 | 0 |

**How to read "after".** A bad case counts as caught if the verdict fails, or if the run says in `not_checked` that the very check the case is about
was not done. The second is honest, not a detection. 11 of the 42 dev and 6 of the 39 held-out bad cases are caught only that way:

- dev: walls-misspelt-metal, walls-object-thin-tube, mesh-inch-read-as-mm, remesh-drops-a-body, laser-no-sheet, build-with-checks-off,
  step-leaves-out-a-part, fixed-joint-in-the-air, thin-part-no-process, two-arms-meet, mates-sweep-off
- held out: walls-asked-on-mesh, allow-overlap-swallows, object-floating-bolt, remesh-smoothed-away, step-not-written, mates-mobility-off

So real failures are raised on 31 of 42 dev and 28 of 39 held-out bad cases.

**Two weak points in the held-out number.** The cases and the fixes have one author, so "held out" means not tuned to, not unseen. And one held-out
case was changed after the freeze: `pocket-floor-thin` had been credited through an unrelated message, so its part was given a process and now
counts as a false pass. That made the score worse. One held-out case (`flat-plate-tabs`, good) was broken by a fix on the way and led to a change in
that fix.

Closed afterwards, and no longer held out: `laser-thin-tooth`, `cnc-narrow-notch`, `rail-shoulder-gap`, `pocket-floor-thin` now fail; `fit-bell-mouth` is listed as not checked. See [false_passes.md](false_passes.md).

## "Not checked" is now a stated result

`run.json` and the MCP summary have a `not_checked` list: every check that was skipped, switched off, or had nothing to work on, with the reason.
`status` is unchanged, so consumers of `ok` / `check_failed` still work; a reader who wants a clean pass must ask for `ok` **and** an empty
`not_checked`. (`phlasma/core/jobs.py: not_checked`.)

## What was wrong

| where | what passed (or broke) | now |
|---|---|---|
| `checks.py` clash | inverted, open or self-crossing bodies gave no overlap, so no clash; role `host` hid any clash; a part smaller than the tolerance could be swallowed whole | unsound bodies fail; host excuses layers only; tolerance is the smaller of 0.001 mm3 and 1 % of the smaller part |
| `checks.py` solids | empty model, self-crossing tube or spindle torus, body inside itself | fail, with the reason |
| `checks.py` attached | a furniture leg hanging in the air | fails at the gap limit already used (0.3 mm); other kinds are listed as not judged |
| `checks.py` walls | small thin spots averaged away; unknown metals skipped in silence; stainless unknown; deep drill floor | measured on the surface; unknown listed |
| `checks.py` laser, cnc | short thin bars, slots and holes narrower than the tool | found by opening the 2D outline |
| `checks.py` stands | balance by volume, not mass | by density |
| `checks.py` ring size | size 0 read as "no size given" | valid size |
| `model.py`, `part.py` | NaN hung the CAD kernel for ever; bow-tie outline repaired in silence; scaled, skewed or mirrored frames; zero thickness | refused |
| `export.py` | STEP never read back; an inch model scaled about each part's own centre; `/` in a name crashed | `step_readback` compares the file with the model; parts left out are listed |
| `nx.py` import | open shell imported as a part; file that no longer matches its `.nx.json` | fails `solids`; `sidecar` check (moved more than 0.01 mm, resized, missing, extra) |
| `verbs.py` | GLB in metres read as mm; GLB instances placed twice or overlapping not seen; remesh that loses surface; input errors shown as crashes | GLB is metres (glTF 2.0), placed instances are checked; lost surface is listed; bad input is a bad job |
| `joinery.py` | tenon that stops short of the mortise floor | flagged above 1/16 in |
| `mech.py` | thin blade passing through a pin between two sampled poses; reversed limits, home outside limits, follower past its limit; zero axis; mimic loops; joints that scale or mirror | the sweep is refined between poses until the gap is larger than the travel; the rest fail or are refused |
| `step_mates.py` | nested fillets taken for a pin in a hole; planes that share no area taken for contact | need 170 degrees of wrap, and a common area |

Numbers chosen here, not from a standard: a small thin web **fails** under half the wall floor and is **listed** between half and the full floor; 1 %
of the smaller part as clash tolerance; 170 degrees of wrap; travel step 0.05 mm in the refined sweep. None loosens an earlier limit.

## Published geometry: NIST MBE PMI test cases

NIST, "Download Free CAD Models, STEP Files, and Test Results"
(https://www.nist.gov/ctl/smart-connected-systems-division/smart-connected-manufacturing-systems-group/mbe-pmi-0, read 1 Jan 2027): "The test cases, CAD
models, and STEP files can be used without any restrictions". Zip SHA-256 `8fa78429e6d8d9b0d7681d223b6aa9ec98c3772185c55b1a0e3679b21c181911`, 33 STEP
files of 11 parts. NIST gives no volumes, so the truth is agreement between independent exports of one part. This is our own protocol, not a NIST score.

| test | score |
|---|---|
| import finds a sound solid | 32 / 33 |
| same volume (0.1 %) and box (0.05 mm) as the AP203 file of that part | 31 / 33 |
| sound part passes check_mesh | 11 / 11 |
| STEP written and read back | 11 / 11 |
| damage refused: inside out, triangle missing, overlapping copy, moved 0.5 mm, scaled 1 % | 11 / 11 each |

Misses: `nist_ftc_08_asme1_ap242-e1-tg.stp` is read with a negative volume and refused; `nist_ftc_11_asme1_ap242-e2.stp` differs by 0.11 % in volume.
The NIST parts found two faults while the fixes were being written (collinear triangles dropped on CTC-04, a false alarm on CTC-05), so this is a
development set, not a blind one. No score was taken before the fixes.

## Not run

- BenchCAD (CC BY 4.0): supplies CadQuery programs but no volumes or STEP; using it means running the dataset's code.
- ABC: the archive server answered 503.
- Limited joints are swept one at a time; pairs of them are tried at their end stops only and listed as not checked beyond that.
- Runs the caller supplies are not refined between poses (listed in `not_checked`).

## Environment

build123d 0.15.0 no longer brings OCP, which `part.py`, `nx.py`, `step_mates.py` and others import. With it, STEP work fails and this lane skips.
Everything above ran with build123d 0.14.0 and cadquery-ocp-novtk 8.0.1.2.0. `pyproject.toml` does not pin it yet.
