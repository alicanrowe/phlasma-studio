"""A plate with five holes drawn with datums A, B, C and feature control frames (position at MMC, flatness, parallelism).
Run: PYTHONPATH=<repo> python3 gdt_plate_drawing.py out.svg  (the same `gdt` block goes in a `cad drawing` job, keyed by part name)."""
import sys
from build123d import Box, Cylinder, Pos
from phlasma.cad import drawing as DR

plate = Pos(0, 0, 5) * Box(80, 50, 10)
for x, y in ((-30, -15), (30, -15), (-30, 15), (30, 15)):
    plate = plate - Pos(x, y, 5) * Cylinder(2.1, 10)
plate = plate - Pos(0, 0, 5) * Cylinder(5.05, 10)
G = {"datums": {"A": "-z", "B": "-x", "C": "-y"},
     "holes": [{"d_min": 4.0, "d_max": 4.4, "size_tol": [0.0, 0.1], "modifier": "MMC", "position": 0.2, "datums": ["A", "B", "C"]},
               {"d_min": 10, "d_max": 10.2, "size_tol": [0.0, 0.05], "position": 0.1, "datums": ["A"]}],
     "faces": [{"face": "-z", "flatness": 0.05}, {"face": "+z", "parallelism": 0.1, "datum": "A"}]}
if __name__ == "__main__":
    print(DR.sheet(plate, "plate with GD&T", sys.argv[1] if len(sys.argv) > 1 else "gdt_plate.svg", gdt=G)["gdt"])
