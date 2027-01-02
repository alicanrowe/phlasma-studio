"""Names of ISO metric and inch threads -> major diameter and pitch, mm. Coarse pitches: ISO 261."""
from __future__ import annotations

import re

from ..core.jobs import BadJob

COARSE = {1.6: .35, 2: .4, 2.5: .45, 3: .5, 3.5: .6, 4: .7, 5: .8, 6: 1, 7: 1, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2, 16: 2, 18: 2.5, 20: 2.5, 22: 2.5, 24: 3, 27: 3, 30: 3.5, 33: 3.5, 36: 4, 39: 4, 42: 4.5, 48: 5}


def pitch_of(name):
    n = str(name).strip().replace("×", "x").replace(",", ".")
    m = re.match(r"M\s*(\d+(?:\.\d+)?)(?:\s*x\s*(\d+(?:\.\d+)?))?\b", n, re.I)
    if m:
        d = float(m[1])
        p = float(m[2]) if m[2] else COARSE.get(d)
        if p:
            return d, p
    m = re.match(r"(?:(\d+)[- ])?(\d+)/(\d+)\s*-\s*(\d+)", n) or re.match(r"(#)(\d+)()\s*-\s*(\d+)", n)
    if m:
        d = 25.4 * (0.06 + 0.013 * int(m[2])) if m[1] == "#" else 25.4 * (int(m[1] or 0) + int(m[2]) / int(m[3]))
        return round(d, 4), round(25.4 / int(m[4]), 5)
    raise BadJob(f"thread {name!r} is not read: give it as M20x1.5 or 1/2-20")
