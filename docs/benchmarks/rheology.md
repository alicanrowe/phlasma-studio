# Fresh-concrete rheology (`cad pour_flow`, `phlasma/cad/rheology.py`)

Simulation only, nothing poured. Judge: `tests/test_rheology.py` (deterministic, 25 tests, about 10 s on one core). Sources were read on 17 Dec 2026, and the band sources on 21 Dec 2026.

## What it computes

| Step | Model | Source (what was actually read) |
|---|---|---|
| Yield stress from slump-flow spread | tau0 = 225 rho g V^2 / (128 pi^2 R^5), R = final radius | Roussel & Coussot 2005, J. Rheol. 49(3) 705 (paywalled, not read). The formula and its validity conditions are as printed in Tan, Bernal & Provis 2017, Mater. Struct. 50:235, [open access copy](https://eprints.whiterose.ac.uk/135510/1/10.1617_s11527-017-1103-x.pdf). The test also re-derives it from the stopped shallow layer h dh/dr = -tau0/(rho g). |
| Yield stress from cone slump | Pashias force balance written for any axisymmetric mould. Final height = z0 + (c tau0/(rho g)) ln(V/V(z0)). c = 2 (Tresca) or sqrt 3 (von Mises, the default). | Pashias et al. 1996, J. Rheol. 40(6) 1179, [copy](https://web.mit.edu/nnf/education/Summer2009/Boger_50c_rheometer_JRheol.pdf), Eq. 11. The general-mould form is derived here, and for a cylinder it equals Eq. 11 exactly. |
| Yield stress from the unyielded top height | tau0 = rho g h0 / sqrt 3 | White & Lees 2025, Constr. Build. Mater., [Cambridge repository](https://www.repository.cam.ac.uk/bitstreams/1bcfcb1f-4856-424f-969d-ba81bbb23e64/download), Eq. 1 (about 15 % against an ICAR vane) |
| Viscosity from time to final spread | mu/tau0 = 0.00641 T_f - 0.00194 | Tregger et al. 2008, as quoted by White & Lees 2025 Eq. 3. It was fitted on mini-slump flow, so treat it as indicative. |
| Viscosity from T500 or V-funnel | **No trustworthy universal correlation found.** mu = k t is fitted only from (t, mu) pairs that the user supplies for the same mix family. | In the data of Cai et al. 2025 ([TU Delft copy](https://repository.tudelft.nl/file/File_c0ef76eb-cdfa-4f07-b260-66dda4c872cf), Tables 4 and 5), mu/T500 runs from 11.5 to 13.3 Pa s/s for one mix family only. Do not use that ratio for K. |
| Filling of thin gaps | A plug stops when rho g dH < tau0 L P/A. For a plane slot P/A = 2/w. This gives w_min = 2 tau0 L /(rho g dH) and a free-surface tilt of 2 tau0 L/(rho g w). | Bingham statics derived here. It is the same plug-friction balance as the LCPC-box / channel formula in Yan et al. 2017 ([ACG](https://papers.acg.uwa.edu.au/d/1752_10_Yan/10_Yan.pdf), Eq. 2 to 4). |
| Thixotropic form pressure | sigma = K z (rho g - z A_thix/(e R)), clipped to [0, rho g z] | Ovarlez & Roussel 2006 (paywalled, not read), as restated in Gamil et al. 2021, Materials 14:4767, [open access](https://www.mdpi.com/1996-1944/14/16/4767/pdf), Eq. 16. The test re-derives it from vertical equilibrium. **Reported as a margin only. The design pressure stays the full head rho g H**, which is the practice for SCC described in that review (ACI 347, DIN 18218). |
| Simulation | An axisymmetric thin-film Bingham spread (exact plug flux q = rho g S Y^2 (3h - Y)/(6 mu)), explicit finite volume, run to stoppage | Derived here. With the exact Bingham law in the reduced model, no Papanastasiou regularisation is needed. |

## Benchmarks

| Case | Published | Ours | Error | Source |
|---|---|---|---|---|
| Mini-slump paste (100 % slag, w/b 0.40, 4 % activator), 72.5 mm spread, 19/38/57 mm cone | 74.6 Pa | 75.2 Pa at rho 1894 (density not printed: computed from the formulation with slag SG 2.90 and metasilicate SG 2.61, MY CHOICE) | +0.7 % | Tan et al. 2017, Sect. 3.2, read 17 Dec 2026 |
| Tremie mix A, slump flow 590 mm, rheometer tau0 | 54 Pa | 54.3 Pa (rho 2300, MY CHOICE) | +0.6 % | Wilkes et al. 2021, [arXiv 2104.11792](https://arxiv.org/pdf/2104.11792) Table 1, read 17 Dec 2026 |
| Tremie mix B, 550 mm | 61 Pa | 77.2 Pa | +27 % | same |
| Tremie mix C, 500 mm | 130 Pa | 124.3 Pa | -4 % | same |
| Pashias Eq. 11, cylinder, tau' 0.05 to 0.45 | closed form | general-mould form | < 1e-9 | Pashias et al. 1996 |
| Thin-film sim vs closed-form spread, tau0 20 / 55 / 120 Pa | 720.6 / 588.6 / 503.6 mm | 717.4 / 586.0 / 501.3 mm | -0.4 to -0.5 % (test tolerance 2 %) | this module |
| Limits | tau0 -> 0: unbounded spread, full slump, every gap fills and levels. A_thix -> 0 or a very fast pour: full head. | all pass | | tests |

**Disagreement (documented, not tested):** Cai et al. 2025 (ICAR rheometer, Bingham fit) report tau0 = 271 Pa at a 665 mm slump flow. The spread formula gives 31 Pa at rho 2400. Rheometers disagree with each other on absolute yield stress: RILEM TC 266-MRP, Mater. Struct. 56 (2023), found that different rheometers give different absolute values. The spread formula is a gravity-flow measurement and is the right one for a gravity-filled mold.

**Not reproduced:** for the L-box rows in Yan et al. 2017 Table 2, their own Eq. 4 gives 158 Pa against the 212 Pa they print for row 1, and 15 Pa against 69 Pa for row 5. Their table was not used.

## K mold example, first run with PLACEHOLDER mix values (superseded by the band section below)

The run uses a placeholder slump flow of 650 mm and a density of 2260 kg/m3 (the density the Trinic sheet implies). That gives tau0 = 33 Pa and a yield length k = 1.5 mm.

- **Wall bottom, far side** (19 mm slot, 980 mm path, 489 mm head): fills, with a margin of 3.2x. The thinnest slot that would still fill is 6 mm.
- **Rim, far side, with only 32 mm of overfill head**: does **not** fill (margin 0.21). The static free surface tilts about 150 mm over half the ring with one pour point, and about 77 mm with two pour points.
- **What this means:** with this mix, the vessel will not self-level around a 19 mm wall by gravity alone. It needs vibration or tapping (normal GFRC practice), a lower yield stress, or more pour points.
- **Limits of this check:** it is a static bound. It ignores the pour still running and vibration, both of which help.
- **Form pressure:** at A_thix = 0.2 Pa/s (PLACEHOLDER) and a rise of 4.8 m/h in a 19 mm wall, the thixotropic peak is 0.83 of the full head, a margin of 1.21x. The mold check keeps the full head of 10.8 kPa.

## Cheap site tests (one slump cone, a board, a phone; optional, since the band below makes the plan robust without them)

1. **Density.** Weigh a known volume, such as a 1 L or 5 L container struck off level. This gives `density_kg_m3`.
2. **Slump flow** (EN 12350-8 / ASTM C1611). Fill the cone on a wet, level, non-absorbent board in one go and lift it in about 2 s. Measure two perpendicular diameters and average them. This gives `slump_flow_mm`, and from it tau0.
3. **T500 and the time to final spread.** Film the slump flow with a phone (30 fps or more) next to a 500 mm ring marked on the board. T500 is the time from lift to touching the ring. `t_final_s` is the time when the edge stops moving. Record both. Only `t_final_s` is converted, and only indicatively.
4. **Spread after rest** (thixotropy). Fill the cone, leave it undisturbed for 10 to 15 min, then lift it. Record `rest_spread: {"minutes", "slump_flow_mm"}`. A_thix ~ (tau0_rest - tau0_0)/t_rest. Lifting the cone re-shears the mix, so this tends to under-estimate A_thix. That is the safe direction for form pressure, because the design uses the full head anyway.
5. **Largest particle and fibre length.** Take these from the premix sheet. The spread is only valid when the pat is at least 5 times thicker than the largest particle.
6. **Optional, for a slump (not flowing) mix: unyielded height.** Measure the height of the flat-topped cone of material left on top of the slump, h0.
7. **Repeat** tests 2 to 4 at three times across the pot life (0, 10 and 20 min). The yield stress rises with time, and the rim check should use the last value.

## K pour across the sourced band, 21 Dec 2026

Simulation only, nothing poured. The full report is `examples/cad/k_mold/reports/k_pour_band.md`. The job is `examples/cad/k_mold/k_pour_flow.json`, block `band`, and every source in it carries its URL and date. The code is `band_sweep`, `ring_margin`, `head_needed_mm` and `slump_loss_mm` in `rheology.py`, and it runs when the job has a `band` block.

- **The band (sourced).**
  - Slump flow is 550 to 850 mm: EN 206-9 classes SF1 to SF3, with 700 mm as typical.
  - The slump-flow loss is 30/40/70 mm after 20 min and 60/90/230 mm after 40 min (min/median/max). These are fibre SCC mixes in Ghodousian et al. 2024, Table 4, measured under continued mixing.
  - Density is 2030 to 2283 kg/m3: GRCA 2008 Table 11, plus a value derived from the Trinic TDS.
  - A_thix is 0.1 to 2.9 Pa/s: El Bitouri & Azéma 2022, and Wilkes et al. 2021 Table 1.
  - t_final, the pour rate and the ring path stay ASSUMED.
- **Derived: density cancels out of every fill margin.** tau0 from the spread and the driving head both scale with rho. Density sets only the form pressure, which is 9.7 to 10.9 kPa at the 489 mm head.
- **Rim, 31.8 mm head, 1 pour point:** margin 0.090 worst / 0.301 typical / 0.794 best at t = 0. It fails in every case in the band.
- **Rim with 2 points:** 0.180 / 0.602 / 1.588. 29 % of the cases pass.
- **Base, full head:** 1.39 / 4.63 / 12.2 at t = 0. The worst case drops to 0.997 at 10 min.
- **Robust plan (every case in the band passes).**
  - End the pour within 10 min of the end of mixing. Beyond that the worst mix falls below the 500 mm SCC limit at about 14 min.
  - Keep the existing 31.8 mm head and feed the ring from at least 24 equivalent points, no more than 41 mm apart along the ring: a walking pour or a multi-spout feeder.
  - Pause no longer than about 18 s at A_thix 2.9 Pa/s.
  - Alternatives: 12 points with a 50 mm head, 8 with 75 mm, or 4 with 150 mm. Each of these sacrificial collars raises the form pressure by 4 to 24 %.
- **Vibration (ASSUMED effect, source not read):** 1 point needs a tau0 reduction of 70 % (typical) to 91 % (worst). 2 points need 40 % to 82 %.

## Leads not read (paywalled or blocked)

These were not used for any number in this module:

- Roussel 2006 (thixotropy model)
- Ovarlez & Roussel 2006 (original paper)
- Roussel 2007 (casting predictions)
- Perrot et al. 2015 (low casting rates; the abstract says the linear build-up holds for about 1 h at rest)
- RILEM TC 266-MRP SOTA chapter 6 (empirical tests)
- "Identifying Bingham parameters from the video of mini-slump flow" (Mater. Struct. 2026). This is the modern route to viscosity from a phone video, and it is worth reading next.
- Hu & de Larrard (vibrated concrete yield stress roughly halved), seen only as a quote in a 2024 Constr. Build. Mater. CFD-DEM paper (S0950061824010493, paywalled). This is the only lead found for the size of the vibration effect.

## K pour on the real cavity, 27 Dec 2026

`cad pour_fill` replaces the unrolled ring with the shortest flow path through the voxelised cavity (Dijkstra on |grad T| = 2/w), and adds a sealed-air check. Closed-form cases in `tests/test_pour_fill.py`: a flat slot matches the plug formula within 2 %, the yield capacity of a slot within 3 %, an evenly fed disc floor seals its middle and a one-sided feed does not. The K result and plan are in `examples/cad/k_mold/reports/k_pour_plan.md`.

`cad mold_fea` (voxel bricks with incompatible modes) gives 0.0762 mm for a clamped 100 x 100 x 5 mm plate against Roark's 0.0736 mm (thin plate, no shear).
