"""Lathe programs: writing the moves of turn.py as text, and reading that text back into moves for turn_sim.py. X is a diameter, Z = 0 the finished front face, feeds are mm per turn.

Two dialects. LinuxCNC: G33 with K for threads, G96 with D for the top speed (G-code manual, linuxcnc.org, read 2 Jan 2027). FANUC-style turning code as Haas teaches it: G50 S for the top speed, G32 with F for threads, G99 feed per turn, T0101,
G28 U0 and W0 to the tool change (Haas SL-10 programming workbook, web.mae.ufl.edu/designlab, read 2 Jan 2027). Arcs are written with R, each under half a turn. NOT RUN ON ANY MACHINE."""
from __future__ import annotations

import math
import re

from ..core.jobs import BadJob

LINUXCNC = "LinuxCNC G-code manual, linuxcnc.org/docs/stable/html/gcode/g-code.html (read 2 Jan 2027)"
HAAS = "Haas SL-10 programming workbook, web.mae.ufl.edu/designlab/TA/Manuals (read 2 Jan 2027)"
POSTS = {"linuxcnc": {"name": "LinuxCNC lathe", "ext": ".ngc", "source": LINUXCNC}, "fanuc_lathe": {"name": "FANUC-style lathe (Haas ST)", "ext": ".nc", "source": HAAS}}


def _n(v, k=3):
    s = f"{v:.{k}f}".rstrip("0").rstrip(".")
    s = "0" if s in ("-0", "") else s
    return s if "." in s else s + "."


def _clean(t):
    return re.sub(r"[^A-Za-z0-9 .,:/+-]", "", str(t))


def write(moves, tools, post, title, setup, notes=()):
    lin = post == "linuxcnc"
    out = ["%"] if not lin else []
    if not lin:
        out.append(f"O{1000 + setup:04d}")
    out += [f"({_clean(title)})", "(NOT RUN ON ANY MACHINE: SIMULATED ONLY)", "(MACHINE, TOOLS AND CUTTING DATA ARE ASSUMED: CHECK THEM FIRST)", "(X = DIAMETER, Z0 = FINISHED FRONT FACE, MM)", *[f"({_clean(n)})" for n in notes]]
    out.append("G21 G90 G18 G40 G80 G7" if lin else "G21 G18 G40 G80 G99")
    if lin:
        out.append("G54 G94")
    at, tid = None, None
    for m in moves:
        k = m["type"]
        if k == "tool":
            if tid is not None:
                out += (["G53 G0 X0", "G53 G0 Z0", "M5"] if lin else ["G28 U0", "G28 W0", "M05"])
            tid, at = m["tool"], None
            t = tools[tid]
            out.append(f"(T{t['no']}: {_clean(t['name'])})")
            if t["kind"] == "part":
                out.append("(PARTING: CATCH THE PART)")
            out.append(f"T{t['no']} M6 G43" if lin else f"G54 T{t['no']:02d}{t['no']:02d}")
        elif k == "spindle":
            if m["mode"] == "css":
                out.append(f"G96 D{m['max']} S{m['s']} M3" if lin else f"G50 S{m['max']}\nG96 S{m['s']} M03")
            else:
                out.append(f"G97 S{m['s']} M3" if lin else f"G97 S{m['s']} M03")
            out.append("M8" if lin else "M08")
            if lin:
                out.append("G95 F0.1")
        else:
            x, z = f"X{_n(2 * m['r'])}", f"Z{_n(m['z'])}"
            if k == "rapid":
                if at is None:                                      # from the tool change: along Z first, then down
                    out += [f"G0 {z}", f"G0 {x}"]
                else:
                    w = [a for a, b, c in ((x, m["r"], at[1]), (z, m["z"], at[0])) if abs(b - c) > 1e-6]
                    if w:
                        out.append("G0 " + " ".join(w))
            elif k == "line":
                w = [a for a, b, c in ((x, m["r"], at[1]), (z, m["z"], at[0])) if abs(b - c) > 1e-6]
                if w:
                    out.append("G1 " + " ".join(w) + f" F{_n(m['f'], 4)}")
            elif k == "arc":
                r = 0.5 * (math.dist(m["c"], at) + math.dist(m["c"], (m["z"], m["r"])))
                out.append(f"{'G3' if m['ccw'] else 'G2'} {x} {z} R{_n(r, 4)} F{_n(m['f'], 4)}")
            elif k == "thread":
                out.append(f"G33 {z} K{_n(m['pitch'], 5)}" if lin else f"G32 {z} F{_n(m['pitch'], 5)}")
            at = (m["z"], m["r"])
    out += ["G53 G0 X0", "G53 G0 Z0", "M9", "M5", "M2"] if lin else ["G28 U0", "G28 W0", "M09", "M05", "M30", "%"]
    return "\n".join(out) + "\n"


def read(text, post, number):
    """program text -> moves as turn_sim.replay takes them. number: {tool number in the text: tool id}. What it does not know it refuses"""
    lin = post == "linuxcnc"
    mot, feed, x, z, out, top, css, diam, per_turn = None, None, None, None, [], None, False, not lin, not lin
    for no, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"\([^)]*\)", "", raw).strip().upper()
        if not line or line == "%" or re.fullmatch(r"O\d+", line):
            continue
        W = re.findall(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))", line)
        if re.sub(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))|\s", "", line):
            raise BadJob(f"line {no} of the program is not read: {raw}")
        G = [float(v) for a, v in W if a == "G"]
        V = {a: float(v) for a, v in W if a not in "GMN"}
        M = [float(v) for a, v in W if a == "M"]
        bad = [g for g in G if g not in ((0, 1, 2, 3, 7, 18, 21, 33, 40, 43, 53, 54, 80, 90, 94, 95, 96, 97) if lin else (0, 1, 2, 3, 18, 21, 28, 32, 40, 50, 54, 80, 96, 97, 99))]
        if bad or any(v not in (2, 3, 5, 6, 8, 9, 30) for v in M):
            raise BadJob(f"line {no} has a code this reader does not know: {raw}")
        if 7 in G:
            diam = True
        if 94 in G:
            per_turn = False
        if 95 in G:
            per_turn = True
        if "T" in V:
            n = int(V["T"]) if lin else int(V["T"]) // 100
            if n not in number:
                raise BadJob(f"line {no} calls tool {n}, which is not in the list")
            out.append({"type": "tool", "tool": number[n]})
            x = z = mot = None
            continue
        if 50 in G:
            top = V["S"]
            continue
        if 96 in G:
            out.append({"type": "spindle", "mode": "css", "s": V["S"], "max": V["D"] if lin else top, "line": no})
            continue
        if 97 in G:
            out.append({"type": "spindle", "mode": "rpm", "s": V["S"], "max": V["S"], "line": no})
            continue
        if 53 in G or 28 in G:                                      # to the tool change, X before Z
            x = z = None
            continue
        g = [v for v in G if v in (0, 1, 2, 3, 32, 33)]
        mot = g[-1] if g else mot
        if "F" in V and mot not in (32, 33):
            feed = V["F"]
        if not ("X" in V or "Z" in V):
            continue
        if not diam:
            raise BadJob(f"line {no}: X is read before diameter mode is on")
        if x is None or z is None:
            if mot != 0:
                raise BadJob(f"line {no} cuts before the tool has been placed")
            x, z = V.get("X", 2 * x if x is not None else None), V.get("Z", z)
            x = x / 2 if x is not None else None
            if x is not None and z is not None:
                out.append({"type": "rapid", "z": z, "r": x, "line": no})
            continue
        nx, nz = V["X"] / 2 if "X" in V else x, V.get("Z", z)
        if mot == 0:
            out.append({"type": "rapid", "z": nz, "r": nx, "line": no})
        elif mot == 1:
            out.append({"type": "line", "z": nz, "r": nx, "f": feed if per_turn else None, "line": no})
        elif mot in (2, 3):
            R, a, b = V["R"], (z, x), (nz, nx)
            d = math.dist(a, b)
            if d > 2 * R + 2e-3 or d < 1e-9:
                raise BadJob(f"line {no}: no arc of that radius joins the two points")
            h = math.sqrt(max(0.0, R * R - d * d / 4))
            mid, u = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), ((b[0] - a[0]) / d, (b[1] - a[1]) / d)
            s = 1 if mot == 3 else -1                               # the centre lies to the left of the way for a G3 under half a turn
            out.append({"type": "arc", "z": nz, "r": nx, "c": [mid[0] - s * h * u[1], mid[1] + s * h * u[0]], "ccw": mot == 3, "f": feed if per_turn else None, "line": no})
        elif mot in (32, 33):
            out.append({"type": "thread", "z": nz, "r": nx, "pitch": V["K"] if lin else V["F"], "line": no})
        else:
            raise BadJob(f"line {no} moves without a motion code: {raw}")
        x, z = nx, nz
    return out
