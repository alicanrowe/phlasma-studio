# Chisel numbers: calipers no longer needed

(21 Dec) The six Harold & Saxon chisels no longer need measuring by hand. `chisel_params.json` now gives every dimension as a band [lo, hi], each with a source URL and the date it was read. Each value is published (the Heartwood Tools Ultimax listing), derived from a product photo scaled on the published lengths, or ASSUMED and bounded by published factory specs. `stinger_chisel_band.py` checks the design at every lo/hi corner for all six chisels, and the results are in `reports/chisel_band.md`. The design was changed so that every check passes across the bands:

- **Bevel angle.** Each chisel's back tilt is found automatically, which replaces the angle gauge on each guide. Run `python3 firmware/stinger_run.py --calibrate --chambers 0-5` once after loading. It sweeps the pitch at the back pose, writes `chamber_trim_deg`, and stops if the chisel is badly seated.
- **Projection.** The same run touches off at the hone pose, measures the real projection and stops if it is more than 1 mm off 38.10. The camera band follows the measured error.
- **Guide, jaw and slot.** These are sized from the band (widest and thickest blade) in `chisel_band_spec.json`. That also means a long-stroke spring plunger and 36 mm chamber bores.

Still open: the drum cut files (laminations, rear plate, front flange) and the six guides and jaws have to be regenerated with the spec values in the CAD kit. The angle check passes by only 0.003 deg at the worst corner (a 0.1 mm bow on the 1 in chisel). The stone drag and cut rate in `BENCH_TESTS.md` are unrelated to chisel size and are still assumed.

Simulation only, nothing built.
