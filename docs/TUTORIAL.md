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
