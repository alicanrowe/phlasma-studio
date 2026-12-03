# Mechanism heat maps

Before and after maps of where a design failed a check and what changed, for a reader with no engineering background.
The data files carry geometry and numbers only. `heat.html` does all colour and text, on black.

First use: Stinger. `export.py`, `motors.py` and `pack.py` still name Stinger's parts, versions and drives.
For another mechanism change `PLATES`, `GROUPS`, the pose list in `clear()` and the drive rows in `motors.py`.

1. Inside a design version folder: `python export.py walls|machine|tilt|clear OUT.json`
   (`tilt` reads the design's `tiltload.py`; set `TILTLOAD` to point at another copy).
2. `PYTHONPATH=<phlasma-studio> python motors.py > motors.json`
3. `python pack.py` writes `site/`. Copy `heat.html` there as `index.html`.

Zero-volume stand-in parts (`ext|` materials) must be left out of clearance, or they report a false 0 mm.
