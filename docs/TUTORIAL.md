# Tutorial: one requirement to a checked part, a sealed record and a cut file

Simulation only; nothing here was built. This walks the C-clamp generator end to end. Every number below is from a real run on 13 Dec 2026 (about 33 s).

## 1. Set up

```
pip install build123d manifold3d trimesh scipy shapely ezdxf scikit-fem pyamg rtree networkx
git clone https://github.com/alicanrowe/phlasma-studio && cd phlasma-studio
```

## 2. Write the requirement

`examples/cad/clamp/clamp.req.json`:

```json
{"name":"c_clamp","opening_mm":80,"throat_mm":60,"force_n":2000,"hand_torque_nm":5}
```

An 80 mm opening, 60 mm throat, 2000 N clamp force, and a hand that can turn the screw with 5 N m.

## 3. Run the generator

```
cd examples/cad/clamp
PYTHONPATH=../../.. python -m phlasma --out /tmp/clamp cad clamp clamp.req.json
```

What it does, in order (details and sources in `docs/ALGORITHMS.md`):

1. Picks the smallest ISO coarse screw that makes the force with the stated hand torque (T = K F d, K = 0.2) and a 1.5 times proof margin: **M6**.
2. Builds the C frame as a constrained sketch plus a feature history (`features.py`).
3. Searches arm width and plate thickness for the least mass with every check passing (differential evolution, `optimize.py`): 171 evaluations, optimum a 23.27 mm, t 12.38 mm, rounded up to **23.5 and 12.5 mm**, frame **0.2605 kg** in 6061-T6.
4. Runs `phlasma verify` on the result (below).
5. Writes STEP, drawings with GD&T, and a DXF.

## 4. Read what came out

| File | What |
|---|---|
| `clamp.json` | the summary: screw, search result, `verified` |
| `frame.step`, `screw.step` | solids for any CAD tool |
| `frame.svg`, `screw.svg` | drawings with datums and feature control frames (design intent, not engineer-reviewed) |
| `cut/profile.dxf` | the frame outline for a laser or waterjet, with no hand edits |
| `c_clamp.verify.json` | the manifest the generator wrote: every requirement as data |
| `verify/explain.md` | the plain-English account: 17 requirements, each as a question, the number against its limit, how it was checked, what it assumes |
| `verify/seal/sealed_record.json` | the sealed evidence record (hash of the manifest, the results and the code) |
| `search/optimize_free.md` | what the search tried and what breaks just below the optimum |

Open `verify/explain.md` first. Anything marked recorded was not re-run; anything with an assumption says so.

## 5. Change a requirement and look again

Raise the force to 3000 N and run again: the generator now picks an M8 (M6 passes proof but its fatigue factor over 20,000 tightenings is 1.49 against 1.5; an earlier version picked the M6 and the run failed its own record, which is why the pick now also tests fatigue) and the frame mass rises from 0.26 to 0.38 kg. Ask for something that cannot be done, for example 20,000 N from 5 N m, and the generator stops with `no M6-M12 screw makes 20000.0 N from 5.0 N m and survives the hand overload at 1.5x proof`; it does not return a part.

## 6. Re-check by hand

The checks are plain formulas. For the screw: proof load = 0.9 x yield x tensile stress area. The test `tests/test_verify.py` recomputes the screw pick and the spine bending stress independently. If your own calculation disagrees with a row, the row's `source` field says which formula and which constants it used.

## 7. Where to go next

- Other generators: `cad stage`, `cad shaft_bearing`, `cad screw_jack`, `cad spring`, `cad pressure_vessel`, `cad honing_guide`, `cad flat_guide`. All are listed in `docs/VERBS.md`.
- A verify manifest you write yourself: copy `examples/mech/stinger_r14/stinger_r14.verify.json` and read its `stages`.
- The honest limits of every algorithm: the last column of `docs/ALGORITHMS.md`.

---

# Tutorial 2: from the clamp's cut file to a nested sheet

Continue from tutorial 1. The clamp run wrote `cut/profile.dxf`, the frame outline (a cut path with no hand edits). To cut four frames from one sheet, nest them with `cut_nest`.

`examples/cad/clamp/nest_frames.job.json`:

```json
{"sheet": {"w_mm": 300, "h_mm": 250, "grain": null, "margin_mm": 5.0}, "kerf_mm": 0.2, "gap_mm": 3.0,
 "parts": [{"name": "clamp_frame", "qty": 4, "dxf": "cut/profile.dxf", "grain": "free"}]}
```

Copy it next to the clamp's output folder (the `dxf` path is relative to where you run it) and run:

```
cd /tmp/clamp
cp <repo>/examples/cad/clamp/nest_frames.job.json .
PYTHONPATH=<repo> python -m phlasma --out nest cad cut_nest nest_frames.job.json
```

What happens (`phlasma/cad/lasercut.py`, row in `docs/ALGORITHMS.md`):

1. The outline is read from the DXF and the cut path is moved half a kerf (0.1 mm) outside the finished edge, so the part comes out at the drawn size.
2. The four frames are placed bottom-left-fill. Each is 127 x 107 mm; they are turned 90 degrees and fit two by two. Utilisation is 0.37 of the sheet, written to `nest/nest.json` with each part's angle and bounds.
3. Checks: every part placed, inside the sheet, no overlaps, grain respected. All pass.
4. `nest/nest.dxf` is the file for the cutter.

Try a 300 x 200 sheet: only two fit, the run reports `clamp_frame_3` and `clamp_frame_4` as unplaced and fails the `all_parts_placed` check instead of squeezing them in. The nest is greedy, not optimal: a smarter layout might fit a fifth part, and nothing here says it does not. Material, kerf and sheet size are your inputs; none was measured on a cutter, and nothing was cut.
