# Honing cycle time on HSS (11 Dec 2026)

**Short answer: the 8 min per chisel in the plan is not supported by any data, and the fixed 86-stroke plan only works if the stones cut HSS at about 1 micron per stroke or better.** Nobody publishes a removal rate for PM HSS or M2 (64 to 66 HRC) on Ohishi waterstones. The only public numbers are relative: Lee Valley's "ease of sharpening" score puts O1 at 10 and A2 at 6 (leevalley.com, PM-V11 testing, vendor-run), and Norton says its stones cut A2 and M2 about 40 % faster than King stones. So `tools/cycle_time.py` does not invent a rate. It uses the Preston law (removal depth per stroke is proportional to contact pressure and sliding distance) and turns an assumed rate into strokes and minutes.

Plan (stinger_run.py): 40 strokes at 1,000, 30 at 3,000, 16 at 10,000 micro = 86 strokes, about 3.8 min of stroking (140 mm strokes at 60 mm/s plus turn-around), then rinse, camera and felt. Depth to remove per stage assumed 40, 8 and 2 microns.

| O1 rate at 1,000 grit, 30 N, 1 in wide (microns per stroke) | strokes needed, 1/4 in chisel | 1 in chisel | minutes of stroking, 1/4 in to 1 in |
|---|---|---|---|
| 1.0 (HSS at half of it) | 60 | 206 | 2.3 to 9.0 |
| 0.2 | 257 | 1,029 | 11 to 45 |
| 0.05 | 1,029 | 4,114 | 45 to 181 |

What this means:
1. **Measure the rate once.** Hone one chisel for a counted number of strokes at a known force and weigh it on a 0.01 g scale before and after. Pass the result as `--um-per-stroke-ref`. Until then the cycle time is a range of 2 to 180 minutes per chisel, not 8.
2. **Force should follow width.** At a fixed 30 N the 1/4 in chisel sees four times the pressure of the 1 in one, so it cuts four times faster and gouges more easily, while the 1 in chisel is slow. The plan should scale force with width (about 30 N per inch of width), and the 1 in chisel is the one that sets the cycle time.
3. If the measured rate is low, the fix is more strokes (the stroke count is a plan number, not a hardware limit) and a coarser first stone, not more force: the worm drive limit is about 330 N of honing moment, and force only helps linearly in this model.

Assumptions in the tool (all flagged in the file): 2 mm of bevel in contact, HSS cutting half as fast as O1, the 3,000 and 10,000 stones removing 35 % and 12 % of the 1,000 per stroke. None is measured.

## 12 Dec check of published data
Searched again for stroke counts or timed 1,000 grit tests on PM-V11, M2, A2 and O1. None are published. What exists is Lee Valley's relative ease score (O1 10, PM-V11 6.5, A2 6), plus forum anecdotes that disagree with each other. Lee Valley says the scores are not ratios, so the HSS factor stays an assumption: read as a ratio, PM/HSS cuts at 0.4 to 0.65 of O1 (the tool uses 0.5, inside that band). Nothing published fixes the O1 rate itself, so the 2 to 180 minute range cannot honestly be narrowed. The only thing that narrows it is the one-chisel weigh test described above; `MEASURE_ME.md` already asks for it.
