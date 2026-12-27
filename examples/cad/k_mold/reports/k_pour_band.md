# K pour across the sourced band (21 Dec 2026)

> **27 Dec 2026:** the plan to follow is [k_pour_plan.md](k_pour_plan.md). The mix band below still stands. The fill margins and the 24-point plan below used an unrolled 1,960 mm ring; the real mouth ring is about 620 mm round.

This is a simulation only. Nothing was poured or measured. The run is `PYTHONPATH=. python3 -m phlasma --out OUT cad pour_flow examples/cad/k_mold/k_pour_flow.json`. It writes `OUT/pour_band.json`. The model is `band_sweep` in `phlasma/cad/rheology.py`. It is a static Bingham bound that leaves out the running pour and vibration.

Each number below carries one of three labels:
- **S**: sourced. The source is given with its URL and date. All sources were read on 21 Dec 2026.
- **D**: derived here.
- **A**: ASSUMED.

## The band

| Quantity | Worst / typical / best | Label and source |
|---|---|---|
| Slump flow right after mixing | 550 / 700 / 850 mm (grid 550 to 850 in 50 mm steps) | **S** EN 206-9 classes SF1 550-650, SF2 660-750 and SF3 760-850 mm, as listed in the [HK DevB EN 206 workshop slides](https://www.devb.gov.hk/filemanager/en/content_759/RevisionEN206P1.pdf), 4 Mar 2010 (now part of EN 206:2013+A2:2021). The cross-check is 650 to 790 mm (median 720) for 15 fibre SCC mixes in Ghodousian et al., *J. Build. Pathol. Rehabil.* 9:22 (2024), Table 4, [open copy](https://wrap.warwick.ac.uk/id/eprint/182347/7/s41024-023-00374-3.pdf). The typical value of 700 is **D** (the middle of SF2). No GFRC premix sheet gives a spread: neither the Trinic GFRC SCC TDS nor the Smooth-On Forton VF-774 or Buddy Rhodes GFRC sheets. |
| Slump-flow loss with time (min / median / max) | 20 min: 30 / 40 / 70 mm. 40 min: 60 / 90 / 230 mm. Between these it is interpolated linearly, and there is no extrapolation past 40 min. | **S** Ghodousian et al. 2024, Table 4, the 15 fibre mixes. **Caveat:** these were measured under continued mixing, not at rest. The binder-rich mixes (450-500 kg/m3), which are closest to a premix, lose fastest. |
| Lower limit of SCC behaviour | 500 mm | **S** Ghodousian 2024, Sect. 3.1.1 (they note that EFNARC uses 600 mm). Below this limit a case counts as FAIL. |
| Density | 2030 / 2190 / 2242 / 2283 kg/m3 | **S** Peter & Che, "Self-compacting premix", GRCA Congress 2008, [Table 11](https://www.grca.org.uk/pdf/congress-2008/009%20-%20Self-compacting%20premix.pdf), gives wet densities of 2.03 to 2.19 t/m3. **D** The [Trinic GFRC SCC TDS](https://cdn.shopify.com/s/files/1/0079/3906/3905/files/GFRC_SCC_TDS.pdf) (PDF dated 29 Sep 2021) gives 50 lb + 6-7 lb water per ~0.40 ft3, which works out to 2242 to 2283. |
| A_thix | 0.1 to 2.9 Pa/s (typical 0.5) | **S** El Bitouri & Azéma, *Eng* 3(4) 677, 14 Dec 2022, [Sect. 1](https://www.mdpi.com/2673-4117/3/4/46): "between 0.1 and 1.7 Pa/s". **S** Wilkes et al., [arXiv 2104.11792](https://arxiv.org/pdf/2104.11792), 23 Apr 2021, Table 1: 1.3, 1.8 and 2.9 Pa/s, with > 0.5 Pa/s counted as highly thixotropic. |
| t_final, pour rate 3 L/min, 980 mm path / 1960 mm ring, largest particle 2 mm | | **A** No source was found. |

**Density drops out of the fill margin (D).** tau0 from the spread is proportional to rho, and so is the driving head. The fill margin is therefore identical at every density in the band, and this is tested. Density changes only the form pressure: the full head at 489 mm is 9.7 to 10.9 kPa. A_thix does not enter the static fill check either. It enters only through pauses (see below) and the form-pressure margin.

## Fill margin across the band (margin ≥ 1 fills; time counted from the end of mixing)

| Gap case | t = 0 worst / typ / best | t = 10 min | t = 20 min | Cases passing at 0 / 10 / 20 min |
|---|---|---|---|---|
| Wall base, far side, 489 mm head, 1 point | 1.39 / 4.63 / 12.2 | 1.00 (0.997) / 4.00 / 11.2 | 0.70* / 3.45 / 10.2 | 100 % / 95 % / 90 % |
| Rim far side, 31.8 mm head, 1 point | 0.090 / 0.301 / 0.794 | 0.065 / 0.260 / 0.726 | 0.046* / 0.224 / 0.663 | 0 / 0 / 0 % |
| Rim far side, 31.8 mm head, 2 points | 0.180 / 0.602 / 1.588 | 0.130 / 0.520 / 1.453 | 0.091* / 0.448 / 1.327 | 29 / 24 / 14 % |

\* The spread here is 480 mm, which is below the 500 mm limit, so the mix is outside SCC behaviour and the case counts as FAIL in any event. At 30 and 40 min the worst spreads are 400 and 320 mm. The full table is in `pour_band.json`.

**Verdict (D):** with the existing 31.8 mm overfill and 1 or 2 pour points, the rim does not fill anywhere in the sourced band at the typical value. With 1 point it fails in every case.

## Robust plan: every case in the band passes (D, with inputs labelled A above)

The worst mix (SF 550, fastest loss) falls below the 500 mm limit about 14 min after mixing. **The pour must therefore END within 10 min of the end of mixing.** At 3 L/min (**A**) the pour takes 6.1 min, so it must start within 3.9 min. At 6 L/min (also **A**) it takes 3.0 min and must start within 7 min.

The table gives the head above the rim needed at the far side, in mm, for the worst case:

| Feed points evenly spaced on the 1960 mm ring | Pour ends at 7 min | Pour ends at 10 min | Pause budget at A_thix 2.9 Pa/s (7 / 10 min) | Form pressure vs today |
|---|---|---|---|---|
| 1 | 443 | 491 | none | not feasible |
| 2 | 222 | 245 | 10 / 7 s (with a 300 mm head) | +55 % |
| 4 | 111 | 123 | 10 / 7 s (with a 150 mm head) | +24 % |
| 6 | 74 | 82 | 0.4 / 7 s | +9 to 14 % |
| 8 | 55 | 61 | 10 / 7 s (with a 75 mm head) | +9 % |
| 12 | 37 | 41 | 10 / 7 s (with a 50 mm head) | +4 % |
| 16 | 27.7 | 30.7 | 4 / 1 s (at 31.8) | 0 |
| **24** | **18.5** | **20.4** | **21 / 18 s (at 31.8)** | **0** |

**Recommended (D):** keep the existing 31.8 mm overfill and do not add a collar.
- Feed the ring so that no point of the wall is more than 41 mm along the ring from fresh material (24 equivalent feed points). This means a continuous walking pour around the rim, or a multi-spout feeder.
- End the pour within 10 min of the end of mixing.
- Do not pause for more than about 15 s.

The fallback is 8 discrete spouts with a 75 mm sacrificial collar. That raises the form pressure by 9 %, to 11.9 kPa at 2283 kg/m3, and the rev d mold already fails KB3 deflection at 2260. So the fallback needs the mold check rerun.

**Not modelled (state honestly):**
- A ring tundish fed from one point does not level either. The same tilt law applied to a 50 mm deep open channel gives about 125 mm of tilt over half the ring (**D**). The spouts must therefore each be fed, or the pour must walk.
- Fibres (13 mm GRC strand) passing small spout holes.
- Cold joints between walked layers at high A_thix.

**Vibration or tapping (process, not a test):** with 1 point, the tau0 reduction needed is 91 % in the worst case and 70 % in the typical case. With 2 points it is 82 % worst and 40 % typical. A secondary claim says vibration roughly halves the yield stress (Hu & de Larrard, quoted by a 2024 *Constr. Build. Mater.* CFD-DEM paper, S0950061824010493). **Neither was read** (paywalled), so this is **A**. On that assumption, 2 points plus vibration would pass at the typical mix but not across the whole band. Vibration is not needed for the recommended plan.

## Open items
- Pot life: none of the maker sheets read gives one in minutes. The 20 min stand-in in `k_mold_revd.pour_plan.json`, attributed to a GRCA 2008 paper, was not found in the GRCA 2008 self-compacting premix paper. It is replaced by the 10 min fill window derived here.
