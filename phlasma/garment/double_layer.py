"""Where a garment is two sheets thick without the second one being simulated: a welt, and the facing stitched round a zip opening.

Job sim key bend_G_double [N*m] gives these parts their own flexural rigidity (needs bend_G). Without it they bend like one bare sheet, and once
the cross springs are dropped (bend_release) nothing else holds them: on a fine coat the side zip ran 3.3 % short of its length and a welt 1.8 %
(1 Jan 2027). Two equal sheets are 2 times as stiff as one if they slide on each other and 8 times if they are bonded; the value to use between
those is an ASSUMPTION of the job, no measurement of a stitched facing is behind it. The zip's own tape and teeth are not counted.
"""
import numpy as np


def doubled(meshes, lines, pid, uv, welts=("pocket_welt",)):
    """Mask of the vertices on doubled parts: every vertex of a welt, and those of a piece inside its stitched boxes (job lines named box_...,
    closed outlines in pattern mm)."""
    from .drape import _in_poly
    spec = [M["piece"].spec for M in meshes]
    out = np.isin(pid, [i for i, s in enumerate(spec) if s.get("base") in welts])
    for h in lines or []:
        if str(h.get("name", "")).startswith("box_"):
            box = np.asarray(h["pts"], float) * ([-1.0, 1.0] if h.get("side") == "R" else [1.0, 1.0])  # lines are written for the left piece
            own = np.flatnonzero(np.isin(pid, [i for i, s in enumerate(spec) if s.get("base") == h["piece"] and s.get("side") == h.get("side")]))
            out[own[_in_poly(np.asarray(uv)[own] * 1000.0, box)]] = True
    return out
