"""Tapped holes: a thread callout -> the drill that goes before the tap. Threads are modelled as that plain hole and called out on the drawing.

    tap_drill("M5") -> {"callout": "M5x0.8", "drill_mm": 4.2, "major_mm": 5.0, "pitch_mm": 0.8}

Metric: drill = diameter - pitch, the ISO 2306 rule also used in request/synth/_shared.py. Coarse pitches: ISO 262, https://en.wikipedia.org/wiki/ISO_metric_screw_thread (read 2027-01).
Inch (UNC, UNF): drill sizes at about 75 % thread, https://en.wikipedia.org/wiki/Drill_and_tap_size_chart (read 2027-01; the page is marked disputed, so the test recomputes the thread depth of
every row from the pitch); major diameters and threads per inch agree with https://www.engineeringtoolbox.com/unified-screw-threads-unc-unf-d_1809.html, whose drills are 0.0 to 0.3 mm larger.
NPT: drill without a taper reamer, https://bl831.als.lbl.gov/~gmeigs/scripting_help/NPT_tap_size.htm; pipe outside diameters, https://en.wikipedia.org/wiki/National_pipe_thread (read 2027-01).
That page drills 1/8 NPT 8.61 mm (letter R) where the first says 8.43 (letter Q). Letter drills D = 0.246, Q = 0.332 in: the drill size chart above."""
import re
from fractions import Fraction

COARSE = {1.6: 0.35, 2: 0.4, 2.5: 0.45, 3: 0.5, 3.5: 0.6, 4: 0.7, 5: 0.8, 6: 1, 7: 1, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2, 16: 2, 18: 2.5, 20: 2.5, 22: 2.5, 24: 3, 27: 3, 30: 3.5,
          33: 3.5, 36: 4, 39: 4, 42: 4.5, 48: 5}
UNC = {"#1": (64, .0595), "#2": (56, .070), "#3": (48, .0785), "#4": (40, .089), "#5": (40, .1015), "#6": (32, .1065), "#8": (32, .136), "#10": (24, .1495), "#12": (24, .177),
       "1/4": (20, .201), "5/16": (18, .257), "3/8": (16, .3125), "7/16": (14, .368), "1/2": (13, 27 / 64), "9/16": (12, 31 / 64), "5/8": (11, 17 / 32), "3/4": (10, 21 / 32), "7/8": (9, 49 / 64), "1": (8, .875)}
UNF = {"#0": (80, 3 / 64), "#1": (72, .0595), "#2": (64, .070), "#3": (56, .082), "#4": (48, .0935), "#5": (44, .104), "#6": (40, .113), "#8": (36, .136), "#10": (32, .159),
       "1/4": (28, .213), "5/16": (24, .272), "3/8": (24, .332), "7/16": (20, 25 / 64), "1/2": (20, 29 / 64), "9/16": (18, 33 / 64), "5/8": (18, 37 / 64), "3/4": (16, 11 / 16), "7/8": (14, 13 / 16), "1": (12, 59 / 64)}
NPT = {"1/16": (27, .246, .3125), "1/8": (27, .332, .405), "1/4": (18, 7 / 16, .540), "3/8": (18, 37 / 64, .675), "1/2": (14, 23 / 32, .840), "3/4": (14, 59 / 64, 1.050), "1": (11.5, 1 + 5 / 32, 1.315),
       "1 1/4": (11.5, 1.5, 1.660), "1 1/2": (11.5, 1 + 47 / 64, 1.900), "2": (11.5, 2 + 7 / 32, 2.375)}          # threads per inch, drill, pipe outside diameter

# G (ISO 228, parallel; drill for 80 % thread) and R, Rc, Rp (ISO 7; 95 %): https://en.wikipedia.org/wiki/British_Standard_Pipe (read 2027-01). threads per inch, major mm, G drill, R drill
BSP = {"1/8": (28, 9.728, 8.8, 8.6), "1/4": (19, 13.157, 11.8, 11.5), "3/8": (19, 16.662, 15.3, 15.0), "1/2": (14, 20.955, 19.1, 18.7), "3/4": (14, 26.441, 24.6, 24.2), "1": (11, 33.249, 30.9, 30.4),
       "1 1/4": (11, 41.910, 39.5, 39.1), "1 1/2": (11, 47.803, 45.4, 45.0), "2": (11, 59.614, 57.2, 56.8)}


def _inch(size):
    return 0.060 + 0.013 * int(size[1:]) if size[0] == "#" else float(Fraction(size))      # numbered screws: 0.060 in + 0.013 in per number


def _out(callout, drill, major, pitch):
    return {"callout": callout, "drill_mm": round(drill, 4), "major_mm": round(major, 4), "pitch_mm": round(pitch, 4)}


def tap_drill(name):
    """-> the tapping drill for a thread callout; ValueError, in one sentence, for a thread this table does not hold"""
    s = re.sub(r"\s+", " ", str(name).replace("\u00d7", "x").replace("\u2013", "-").replace('"', "").strip())
    m = re.fullmatch(r"M ?(\d+(?:\.\d+)?)(?: ?[xX] ?(\d+(?:\.\d+)?))?(?: ?-? ?\d[GH])?", s, re.I)
    if m:
        d, p = float(m[1]), float(m[2]) if m[2] else COARSE.get(float(m[1]))
        if d not in COARSE or not 0 < p <= COARSE[d]:
            raise ValueError(f"thread {name!r}: not an ISO metric size with a pitch up to its coarse one")
        return _out(f"M{d:g}x{p:g}", d - p, d, p)
    m = re.fullmatch(r"(\d+(?:[ -]\d+/\d+)?|\d+/\d+) ?(?:- ?(\d+(?:\.5| 1/2)?) ?)?NPT", s, re.I)
    if m:
        size = m[1].replace("-", " ")
        if size not in NPT or m[2] and float(m[2].replace(" 1/2", ".5")) != NPT[size][0]:
            raise ValueError(f"thread {name!r}: no such NPT size in the table ({', '.join(NPT)})")
        tpi, dr, od = NPT[size]
        return _out(f"{size}-{tpi:g} NPT", dr * 25.4, od * 25.4, 25.4 / tpi)
    m = re.fullmatch(r"(G|Rp|Rc|R) ?(\d+(?:[ -]\d+/\d+)?|\d+/\d+)", s, re.I)
    if m:
        size = m[2].replace("-", " ")
        if size not in BSP:
            raise ValueError(f"thread {name!r}: no such pipe size in the table ({', '.join(BSP)})")
        tpi, major, g, r = BSP[size]
        return _out(f"{m[1][0].upper()}{m[1][1:].lower()} {size}", g if m[1].upper() == "G" else r, major, 25.4 / tpi)
    m = re.fullmatch(r"(?:#|no\.? ?)?(\d+/\d+|\d+) ?(?:- ?(\d+))? ?(UNC|UNF)?(?: ?-? ?\d[AB])?", s, re.I)
    if m:
        hit = []
        for size in {m[1], "#" + m[1]} if "/" not in m[1] else {m[1]}:
            if size[0] != "#" and re.match(r"#|no", s, re.I) or size == "1" and not m[2] and not m[3]:
                continue
            for kind, T in (("UNC", UNC), ("UNF", UNF)):
                if size in T and (m[2] and int(m[2]) == T[size][0] or not m[2] and m[3]) and (not m[3] or m[3].upper() == kind):
                    hit.append((size, kind, *T[size]))
        if len(hit) == 1:
            size, kind, tpi, dr = hit[0]
            return _out(f"{size}-{tpi} {kind}", dr * 25.4, _inch(size) * 25.4, 25.4 / tpi)
        size = m[1] if "/" in m[1] else None
        if not hit and size and m[2] and 8 <= int(m[2]) <= 40 and 0.15 < _inch(size) <= 2 and 0.5 < _inch(size) * int(m[2]) and m[3] is None:          # a special: 5/8-27 on a microphone stand, 3/8-32 on a pot
            tpi = int(m[2])
            return _out(f"{size}-{tpi} UNS", (_inch(size) - 0.75 * 1.299 / tpi) * 25.4, _inch(size) * 25.4, 25.4 / tpi)          # 75 % thread: the formula of the drill chart named above
        raise ValueError(f"thread {name!r}: give an inch thread as size-threads per inch, such as #8-32 or 1/4-20 UNC")
    raise ValueError(f"thread {name!r} is not understood (M5, M10x1.25, #8-32, 1/4-20 UNC, 1/8 NPT, G 1/4)")
