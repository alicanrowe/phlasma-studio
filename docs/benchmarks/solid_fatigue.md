# solid_fatigue accuracy report (simulation only, nothing built)

`phlasma.cad.solid_fatigue` (verb `solid_fatigue`, verify stage `fatigue_fe`): elastic FEA of each load case on two meshes or more -> stress at every place for every state of a cycle, read as
`solid_fea.static_check` reads it -> largest equivalent fully reversed stress over all cutting planes -> S-N curve from tests at a stated reliability -> Miner. The result is a factor on
ALL loads, not a life, because lives scatter far more than stresses. Numbers below come from `tests/test_solid_fatigue.py` (the data tables are in it) and are of 2 Jan 2027. All sources read that day.

## Results

Ratio = predicted / measured strength at the same life, with the median curve and no factor: **above 1 is unsafe**. Closed form stress (table Kt x nominal) unless "FE" is said.

| tests | values | lowest | median | highest |
|---|---|---|---|---|
| NACA TN 2639, 2024-T3 sheet, Kt 1.5 / 2 / 4 / 5, mean stress 0 to 30 ksi, 5e3 to 1e7 cycles [a] | 112 | 0.29 | 0.74 | 1.03 |
| same, 7075-T6 | 96 | 0.36 | 0.85 | **1.18** (Kt 1.5, mean 0, 1e7) |
| same, 4130 normalized | 88 | 0.35 | 0.67 | 0.94 |
| the same three with `support: "fkm"`: 2024-T3 | 112 | 0.37 | 0.87 | 1.15 |
| 7075-T6 | 96 | 0.44 | 0.94 | **1.28** (Kt 4, mean 10, 1e6) |
| 4130 normalized | 88 | 0.42 | 0.73 | 1.13 |
| NACA TN 2924, 76S-T61, bending, torsion and five mixtures, with mean stress, 3e4 to 1e8 cycles [b] | 69 | 0.68 | 0.95 | 1.10 |

The lowest ratios are sharp notches under high mean stress: the real notch yields once and sheds the mean stress, which elastic stress does not know. That error is on the safe side.

Lives, same predictions, where the unnotched curve covers the stress (life predicted / measured):

| tests | values | lowest | median | highest | over 3 x too long |
|---|---|---|---|---|---|
| NACA TN 2639 without support | 151 | 0.002 | 0.04 to 0.37 by material | 10 | 2 |
| with support | 173 | 0.001 | 0.07 to 0.77 by material | 11 | 11 |
| NACA TN 2924 | 55 | 0.003 | 0.55 | 9.8 | 2 |

So a predicted life can be ten times too long where the curve is flat. A factor of 2 to 3 is normal even between equal specimens: one standard deviation of life in the MIL-HDBK-5 series used here is a factor of
2.1 to 3.7. **Do not use the printed life as a promise; the verdict is on the load factor.** The default `min_factor` of 1.3 is above the worst ratio of all 365 values (1.28), and the 99 % curve comes on top.

| other checks | published | ours |
|---|---|---|
| rainflow, ASTM E1049-85 example [c] | ranges 3 4 6 8 8 9 as halves, 4 as a whole | same; means of the smallest two also |
| FKM worked example, grooved shaft, axial [d]: C_R, K_R, n, endurance limit | 0.843, 0.823, 1.142, 202 MPa | 0.843, 0.823, 1.142, 202 MPa (formula chain with its Kt 2.598) |
| fatigue limit estimated from Rm (0.425 Rm push-pull, at most 595 MPa) / tests at 1e7: 4130 normalized, 4340 at 125 / 150 / 200 ksi [a], [e] | 324, 327, 445, 460 MPa | median 343, 366, 463, 595: +6, +12, +4, **+29 %**; at 99 %: -14, -9, -15, +5 % |

FE, stress concentration on the net section, two meshes each (elements in brackets), against the value the test report or handbook gives:

| specimen | given | FE |
|---|---|---|
| TN 2639 edge notch r 0.76 in | 1.5 | 1.625 / 1.625 (690, 1315) |
| TN 2389 edge notch r 0.3175 in | 2.0 | 2.19 / 2.19 (510, 1188) |
| TN 2389 hole r 1.5 in in 4.5 in | 2.0 | 2.13 / 2.13 (1185, 2418) |
| TN 2389 edge notch r 0.057 in | 4.0 | 4.42 / 4.52 (806, 1725) |
| MIL-HDBK-5 round bar, groove r 0.100 / 0.032 / 0.010 in | 1.6 / 2.4 / 3.4 | 1.65 / 2.62 / 3.67 (r 0.100 drawn as a U) |
| shaft of [d], groove r 1.28, axial | 2.598 (FKM), 2.50 (Peterson), both in [d] | 2.56 / 2.64 (1545, 4268) |

Ours are 3 to 13 % above the old rounded values of the specimens (1.5 % above FKM's formula), so with FE stress the ratios of the first table fall by about that much. We did not find out which
part is the formulas of the time and which is the middle of a 2.3 mm thick sheet, where the 3D stress is a little higher; the error band does not take credit for it.

## What is judged

1. `fatigue_factor`: largest 1/n over the part, moved up by the change between the meshes, then by the error band of `solid_fea` (40 % until the place has settled, then 10 %; STL 50 and 20 %).
2. `no_yielding`: von Mises in every state below yield, moved the same way. S-N data say nothing about a part that yields.
3. `sharp_corners`: a sharp inside corner fails without `corner_radius_mm`.
4. `mesh_convergence`, `equilibrium`, and, when they apply, `small_displacement`, `support_reach`.

Method in detail:
- **Mean stress**: Walker, s_ar = s_max^(1-m) s_a^m, which is MIL-HDBK-5's S_max (1-R)^m. m comes from the tests, or 0.5 (Smith-Watson-Topper; [d] calls it a good choice for general use). No credit for compression, and above the
  largest tested R the cycle is taken at that R (own choices, safe side).
- **Multiaxial**: on every plane the larger of that normal stress and Findley's shear, t_a + k s_n,max. k 0.157 from torsion / bending = 0.577 (FKM for steel and aluminium). The 76S-T61 tests gave 0.63 and the common
  metals in NACA TN 3495 fig. 4 [f] lie from just over 0.5 to 0.94, so cast iron type behaviour is on the safe side and the lowest metal there up to 15 % on the unsafe side in pure torsion. `torsion_ratio` sets it.
- **Out-of-phase loads**: the shear path counts with the radius of a circle round it. Against 4000 directions and random paths the plane search reads 1.1 % low to 8.5 % high.
  No out-of-phase TEST data were compared; only proportional ones were.
- **Reliability**: 99 % by default. A curve is moved by z standard errors of log life and by 1 - 0.08 z in strength, and the lower of the two counts: where a curve is flat, its spread of life says nothing. Estimates: 1 - 0.08 z.
  `endless` on an own curve is believed only with points up to 1e6 cycles or more.
- **Order of the cycles**: the entries of `cycles` are taken in their worst order, so the swing from one entry to another counts. Loads that change in step: highest peak with lowest valley, then the next. Else: the
  rarest entry takes part, as often as it happens, in a cycle through its own states and those of all others, then the next one with the rest. Against 1500 random sets of entries in random orders, rainflow over the
  whole life: never too little for two or three load cases; for one load case up to 8 % in stress too little at a slope of 4 and 0.2 % at 6 (mean stress makes two middling cycles worse than a large and a small one), which
  the Miner sum of 0.3 covers. `separate_blocks: true` switches it off, and the verdict says so. Starts from rest count only if they are listed.
- **Paths** are counted by rainflow when their loads change in step. Otherwise the whole path counts as often as its busiest sum of loads swings (swings under 1 % left out): safe, and too much for long mixed paths.
- **Joints**: a file of several solids is refused without `joint: {what, fat_mpa, source}`. The whole part is then also held to range = FAT (2e6 / N)^(1/3), no credit for mean stress, Tresca range for mixed stress. FAT
  is the range that 95 % survive at 2e6 cycles, slope 3, finite life 1e4 to 5e6 [g]. Own choices: 0.3 standard deviation of log life from 95 to 99 %, the line falls on to 1e8, nothing for ever, steel only.
- **Names and numbers**: `sut_mpa` or `yield_mpa` over 10 % above the named material, and a modulus that is not that of the metal family (steel 180 to 220 GPa, aluminium 65 to 80), are refused (own limits).
- **Surface**: FKM K_R from Rz; for a named steel finish Shigley's k_a where lower. Without `surface` the part is taken as machined, Rz 100 um, and the verdict says so. `rz_um` is for cut surfaces: never better than the named finish of that roughness, and from 200 um a steel skin has to be named. **Size**: Shigley eq. 6-20, for aluminium too (own choice).
- **Support** (off by default): FKM n from the smaller of 2 / r and the fall of stress read from the FE field under the surface, so a bore pulled along its axis gets none (checked: 1.000).
  Where two symmetry planes meet on a notch it is partly lost, which is safe.
- **Miner**: allowed sum 0.3 (FKM) as soon as there is more than one kind of cycle, and the curve then keeps falling below the limit. Failures were seen at sums from 0.15 to 1.06 [d], so 0.3 is no lower bound.

## Data

`FATIGUE` holds eight MIL-HDBK-5G curves [e] with page and number of tests. 4340 at 125 and 150 ksi rest on 9 tests each; the handbook itself says that is too few. 4340 curves end at 1e7 cycles, where they are taken as the limit.
Steel without tests: `"estimate"` from Rm. Anything else needs the job's own curve with source, tensile strength and spread. Aluminium is refused for infinite life and beyond the last tested life.

## Tried against it

Each is a test or was run by hand: misspelt keys at every level; a cycle that does not change; a load case in no cycle; counts mixed with "infinite"; aluminium for ever, or 1e9 cycles; steel data on aluminium; a curve without source or spread,
or above its own tensile strength; a history whose largest cycle spans the end of one pass and the start of the next (counted whole); one load split over two cases (same answer); a turning load against its worst direction held
(0 to 6 % above, by the polygon round the circle and the shear circle); small cycles under the limit beside big ones (counted); compression only (no credit); a steady torque under a turning load; an STL of the same plate (1.54 against 1.89, by its bands);
a bore with no gradient and `support: "fkm"`.

A second reader attacked it on 2 Jan 2027 and found nine holes, all closed (`tests/test_solid_attack4.py`): swings between entries, paths that swing many times, `endless` from 1e4 cycles, a fatigue limit that ignored the
reliability, aluminium called steel, a load case left out of a cycle, a tensile strength against the named material, `bonded` joints as strong as the bar, and a surface nobody stated. His sound parts (pin, spring tab, strap with
a hole, stepped bar, bracket, bolted bracket, hook, fork, link, lever, turning shaft), sized by hand formulas to a factor of 2.1: 11 of 11 pass. Sized to 1.8: 8 of 11; bracket 1.23, bolted bracket 1.30 and link 1.18 fail.
A sound part therefore needs about 2.1 by hand formulas to pass here with certainty.

## Known limits

- Welds only by the nominal class of a stated joint: no hot-spot or notch method, no aluminium welds, no thickness factor, no check that the class fits the joint, and nothing notices a weld that is drawn as one solid. No threads, fretting at clamps, bearings and press fits, corrosion, temperature, residual stress, shot peening, castings, prints or plastics. The tool sees a sharp corner, but **not that a smooth shape is a weld, a thread or a casting**: that is for the job's author.
- Elastic stress only: no low-cycle fatigue, no crack growth, no damage tolerance.
- Bending that grows under compression is not in the stress: run `buckling` too.
- A history can move one load case; several loads that change at different times have to be given as a path or as explicit cycles.
- Two load cases are read one by one and then added. At the rim of a clamp the hot-spot reading picks the safer of its rules per case, so a mixture there may differ slightly from one combined solve.
- Notched comparisons are of thin sheet; no notched multiaxial set (SAE shaft) was compared, because no table of it could be read.

Run times (one core, 2 Jan 2027): plate with a hole 2 to 4 s, bracket under a history 11 s, shaft with a fillet under a turning load 33 s.

## Sources

- [a] NACA TN 2639 (1952), tables 5-7, https://archive.org/details/NASA_NTRS_Archive_19930083512 ; geometry also from TN 2389, figs. 1-2, https://archive.org/details/NASA_NTRS_Archive_19930083340 , and TN 2390, https://archive.org/details/NASA_NTRS_Archive_19930083075
- [b] W. N. Findley, NACA TN 2924 (1953), table II, https://archive.org/details/NASA_NTRS_Archive_19930083649 (nominal mean stresses used, not corrected for yielding)
- [c] The standard was not read. Its example as printed by COMSOL, https://doc.comsol.com/6.4/doc/com.comsol.help.models.fatigue.cycle_counting_benchmark/models.fatigue.cycle_counting_benchmark.pdf , tables 1-2; the amplitude of the one whole cycle is misprinted there as 1 MPa
- [d] McKelvey, Lee, Barkey, J. Fail. Anal. Prev. 12 (2012) 445-484, https://mbarkey.eng.ua.edu/courses/AEM649/McKelvey-Lee-Barkey-2012.pdf ; the FKM guideline itself was not read
- [e] MIL-HDBK-5G vol. 1 (1994), https://archive.org/details/DTIC_ADA295150 , pages in `FATIGUE`
- [f] G. Sines, NACA TN 3495 (1955), fig. 4, https://archive.org/details/NASA_NTRS_Archive_19930087814
- [g] Bartsch et al., Steel Construction 13 (2020) 280-281 and tab. 3, https://publikationen.bibliothek.kit.edu/1000136968/136587964 ; EN 1993-1-9 and the IIW recommendations themselves were not read
- Shigley's factors: as in `lifecycle.py`; 0.77 Rm at 1000 cycles is the lowest value in the Oakland University solutions to his chapter 6, https://www.secs.oakland.edu/~latcha/ME4300/SM_PDF/CH6.pdf
