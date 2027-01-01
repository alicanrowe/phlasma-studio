"""Form-first garments: the finished 3D coat surface is built from a photo's measured outlines, cut along its real seam
lines, and flattened to pattern pieces. (The other route, 2D pattern first then drape, is garment/drape.py.)

  frame.py    photo pixels <-> garment millimetres, one scale fixed by the size chart
  coat.py     Panel / Coat data model (shared by every module here)
  body.py     torso and sleeve surfaces, seam curves, panel cutting
Simulation only, nothing built. Patterns from here are do-not-cut until a toile confirms them.
"""
