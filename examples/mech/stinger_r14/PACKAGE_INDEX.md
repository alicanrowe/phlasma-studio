# STINGER r14 package index (12 Dec 2026)

Nothing here has been ordered, built or bench tested. Order of reading: `OPEN_ITEMS.md`, `ORDER.md`, `BUILD_R14.md`.

| What | Where | Goes to |
|---|---|---|
| Laser cut files, inside SendCutSend's published limits per sheet (27 Dec) | `scs/*.dxf` + `drill_table.csv` | SendCutSend (cart in `ORDER.md`) |
| Drilling jigs (six plates), drawers | `jigs/*.svg` (not `jigs/superseded/`), `laser/*.svg` | xTool P3, 1/8 in acrylic |
| CNC parts (16) | `cnc/*.step`, `drawings/*.svg`, `CNC_RFQ.md` | one RFQ to a CNC shop (not sent). No drawing for `drum_core` (dimensions are in `CNC_RFQ.md`) |
| Printed parts (31 r13 files, 42 pieces, plus r14 camera, hoods, controller) | `print/*.stl` (this folder holds only the r14 files, plus the band-sized `guide_wedge_0..5.stl` regenerated 21 Dec by `tools/regen_band_parts.py`; the other r13 files are in the private CAD repo `r13/print/`) | your printer |
| Bill of materials with confidence | `bom_v5.csv`, `bom_v5_total.json` | vendors |
| Cables | `cable_schedule.csv`, `WIRING.md` | wiring |
| Firmware | `firmware/` (Klipper, `stinger_run.py`, `camera_node.py`) | Pi 4 (or Pi 5) and Pi Zero 2 W |
| Power | `POWER_BUDGET.md` | wiring |
| Camera and splash | `CAMERA_AND_SPLASH.md` | design record |
| Honing time | `CYCLE_TIME.md`, `tools/cycle_time.py` | first-run test |
| Bench tests (stone friction, removal rate, screw nut) | `BENCH_TESTS.md`, `tools/bench_calc.py` | bench, about $15 of parts |
| Chisel numbers | `MEASURE_ME.md`, `chisel_params.json`, `tools/apply_chisels.py` | caliper this weekend |
| Build guide | `BUILD_R14.md` + `BUILD_r13_base.md` | assembly |

CAD source (parametric, build123d): the private CAD repo `tower-results/stinger_r13/r13` (also in phlasma-studio `examples/mech/stinger_r14` as the motion model). Motion Mech with limits: `stinger_r14_motion.py`.
