"""Parametric garment parts: generators that return clean 2D outlines with named edges, seams, notches and allowances.

`core` holds the piece, seam and allowance types. Simulation only, nothing built; cut files stay do-not-cut.
"""
from .core import Garment, Line, Notch, Part, Point, Seam, bezier, bounds, describe, par, polyline  # noqa: F401
