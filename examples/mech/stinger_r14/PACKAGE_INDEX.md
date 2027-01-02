# Stinger r15 order package: what is in this folder

Read in this order: `OPEN_ITEMS.md`, `ORDER.md`, `MEASURE_ME.md`, `BUILD.md`. **Checked in CAD on 2 Jan 2027, not built. Nothing ordered. Get live quotes and alican's yes before ordering.** The folder keeps its old name, `stinger_r14`; the contents are r15.

| What | Where | Goes to |
|---|---|---|
| Laser-cut and bent plates, 36 files | `scs/` | SendCutSend |
| Turned and milled parts, 16 | `cnc/*.step` with `drawings/*.pdf` (the same as `.svg`), `CNC_RFQ.md` | one CNC shop |
| Laser-cut Geneva parts as STEP | `cnc/check/` | nobody, for checking |
| Bars, rods and angles | `stock/*.step`, `stock/STOCK.csv` | your saw |
| Prints, 42 files, 54 pieces | `print/*.stl`, `print/PRINTS.csv` | your printer |
| Drawers, camera window | `laser/` | xTool P3 |
| Spotting jigs, 8 | `jigs/` with `drill_table.csv` | xTool P3, then your drill press |
| All hand work on the parts | `DRILL_AND_TAP.md` | you |
| Bill of materials | `bom_v6.csv`, totals in `bom_v6_total.json` | shops |
| Build guide | `BUILD.md` | you |
| Wiring, cables, power | `WIRING.md`, `NODE_WIRING.md`, `cable_schedule.csv`, `POWER_BUDGET.md`, `ELEC_CHECK.md` | you |
| Firmware | `firmware/` | Octopus, Pi 4, Pi Zero 2 W |
| Bench tests, design records | `BENCH_TESTS.md`, `BALANCE.md`, `STAGE_LOADS.md`, `HOLDING_TORQUE.md`, `CYCLE_TIME.md`, `CAMERA_AND_SPLASH.md`, `reports/` | reference |
| What the package was made from | `package_lock.json` | the check |
| Everything that is no longer used | `superseded/` | nobody. Do not order from it |

Made by one command, from the CAD folder:

```
python3 examples/mech/stinger_r14/tools/make_package.py --cad <CAD folder>
```

The documents, tables and files in the first ten rows are output. Change their sources in `tools/` (`docs/`, `bom_parts.csv`, `made_prices.csv`, `print_settings.json`) or the CAD, then run it again. `python3 -m phlasma.cad.package_lock examples/mech/stinger_r14 --cad <CAD folder>` refuses the package when the CAD or a file has changed since.
