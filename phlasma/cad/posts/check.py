"""validate(text, controller) -> list of {"line", "code", "msg"} ([] = nothing found). Line rules first (characters, length, known codes, decimal points, offsets,
frame), then the text is read back and every arc is held against the control's start/end radius limit. A clean result means "follows the rules in the facts table",
not "safe to run": clamps, tool lengths, travel limits and the control's own settings are not seen."""
from __future__ import annotations

import math
import re

from .facts import CONTROLLERS, arc_limit, resolve
from .read import read_back
from .write import DISCLAIMER

CODES = {"charset", "lower_case", "line_length", "unknown_g", "unknown_m", "missing_decimal", "missing_tool_offset", "offset_mismatch", "frame", "line_number",
         "two_m_codes", "no_disclaimer", "arc_radius", "units", "read", "comment", "program_end",
         "work_offset", "spindle_reverse", "not_the_plan"}


def _word_re(a):
    return re.compile(rf"(?<![A-Z]){a}\s*([-+]?\d*\.?\d*)")


_G, _M, _H, _T = (_word_re(a) for a in "GMHT")


def validate(text, controller):
    cid = resolve(controller)
    fam, c = CONTROLLERS[cid]["family"], CONTROLLERS[cid]["cfg"]
    out = []
    add = lambda ln, code, msg: out.append({"line": ln, "code": code, "msg": msg})
    lines = text.splitlines()
    if DISCLAIMER not in "\n".join(lines[:15]).upper():
        add(1, "no_disclaimer", f"the header does not say {DISCLAIMER}")
    tool, offset, feed_inch, ended = None, None, False, False
    for n, raw in enumerate(lines, 1):
        if not raw.isascii() or any(ord(ch) < 32 and ch != "\t" for ch in raw):
            add(n, "charset", "character outside printable ASCII")
        paren = fam in ("rs274", "fanuc")
        code = re.sub(r"\([^)]*\)?", "", raw) if paren else raw
        if ";" in code and fam != "fanuc":
            if c.get("no_semicolon"):
                add(n, "comment", "';' should not be used on this control")
            code = code.partition(";")[0]
        if not paren and "(" in code and not (fam == "siemens" and re.search(r"CYCLE\d+\s*\(", code)):
            add(n, "comment", "( ) is not a comment on this control")
        length = len(re.sub(r"\s", "", code)) if c.get("count_code_only") else len(raw)
        if length > c["line_max"]:
            add(n, "line_length", f"{length} characters, limit {c['line_max']}")
        code = code.strip()
        body = raw if fam == "fanuc" else code
        if not c["lower_ok"] and re.search(r"[a-z]", body) and not re.match(r"M0 |M117 ", code):
            add(n, "lower_case", "lower-case letters")
        if not code:
            continue
        up = code.upper()
        if fam == "klartext":
            _klartext_line(up, n, add)
            continue
        if code == "%":
            if c.get("no_percent"):
                add(n, "frame", "'%' should not be used on this control")
            continue
        if fam == "fanuc" and re.match(r"O\d", up):
            continue
        m = re.match(r"N\s*(\d+)", up)
        if m:
            if fam == "marlin":
                add(n, "line_number", "N belongs to the serial checksum protocol")
            elif c["n_max"] and int(m[1]) > c["n_max"]:
                add(n, "line_number", f"N{m[1]} above {c['n_max']}")
            up = up[m.end():]
        if fam == "siemens" and "CYCLE" in up:
            continue
        gs, ms = [float(v) for v in _G.findall(up) if v not in ("", ".")], [float(v) for v in _M.findall(up) if v not in ("", ".")]
        if "MCALL" in up:
            ms = []
        for v in gs:
            if v not in c["g_ok"]:
                add(n, "unknown_g", f"G{v:g} is not available on {cid}")
        for v in ms:
            if v not in c["m_ok"]:
                add(n, "unknown_m", "M30 deletes an SD file on Marlin" if fam == "marlin" and v == 30 else f"M{v:g} is not available on {cid}")
        if c.get("one_m") and len(ms) > 1:
            add(n, "two_m_codes", "only one M code per block")
        if 30 in ms or 2 in ms:
            ended = True
        if c.get("point"):
            for a, v in re.findall(r"([XYZIJKRQFE])\s*([-+]?\d+(?:\.\d*)?|[-+]?\.\d+)", up):
                if "." not in v and not (5.1 in gs and a == "Q"):
                    add(n, "missing_decimal", f"{a}{v} has no decimal point" + (": read as least input increments" if fam == "fanuc" else ""))
        if 20 in gs:
            feed_inch = True
        if 21 in gs:
            feed_inch = False
        if cid == "pathpilot" and 64 in gs and not feed_inch:
            add(n, "units", "G64 must be given in inch units (between G20 and G21)")
        if 6 in ms:
            t = _T.search(up)
            tool, offset = (int(float(t[1])) if t and t[1] else tool if tool is not None else -1), None
        if 43 in gs:
            h = _H.search(up)
            offset = int(float(h[1])) if h and h[1] else tool if cid in ("linuxcnc", "pathpilot") else -1
            if tool is not None and offset != tool:
                add(n, "offset_mismatch", f"G43 H{offset} with tool T{tool}")
        if 49 in gs:
            offset = None
        if fam == "siemens" and re.search(r"(?<![A-Z])D[1-9]", up):
            offset = tool
        if tool is not None and offset is None and re.search(r"Z", up) and not ({28, 53, 30} & set(gs)) and (c["g43"] or fam == "siemens"):
            add(n, "missing_tool_offset", f"Z move after T{tool} without " + ("D1" if fam == "siemens" else "G43 H"))
            offset = -1                                               # once per tool
    _frame(lines, fam, cid, c, ended, add)
    _offsets(lines, fam, add)
    back = read_back(text, cid)
    for e in back["errors"]:
        m = re.match(r"line (\d+): (.*)", e)
        add(int(m[1]) if m else len(lines), "read", m[2] if m else e)
    for e in back["events"]:
        if e["event"] == "spindle" and e["ccw"]:
            add(e["line"], "spindle_reverse", "M4: every cutter here turns clockwise")
    for m in back["moves"]:
        if m["type"] == "arc":
            lim, mis = arc_limit(cid, m["r_start"]), abs(m["r_start"] - m["r_end"])
            if mis > lim + 1e-9:
                add(m["line"], "arc_radius", f"start radius {m['r_start']:.4f}, end radius {m['r_end']:.4f}: difference {mis:.4f} mm, limit {lim:.4f}")
    return sorted(out, key=lambda p: p["line"])


def _offsets(lines, fam, add):
    """one work offset in the whole file, the one its header names: the judge works in that frame and cannot see a shift to another"""
    if fam not in ("rs274", "fanuc", "siemens"):
        return
    m = re.search(r"WCS\s+(G5[\d.]+)", "\n".join(lines[:25]).upper())
    want = m[1].rstrip(".") if m else None
    for n, raw in enumerate(lines, 1):
        code = re.sub(r"\([^)]*\)?", "", raw).partition(";")[0].upper() if fam != "siemens" else raw.partition(";")[0].upper()
        for v in re.findall(r"(?<![A-Z])G\s*(5[4-9](?:\.\d)?|5\d\d)(?![\d])", code):
            v, want = f"G{v}", want or f"G{v}"
            if v.removesuffix(".0") != want:
                add(n, "work_offset", f"{v} in a program for {want}")


def same_program(prog, files, controller, tol=2e-3, max_problems=20):
    """Is the posted text the planned program? files {name: text} in running order are read back and followed along prog.moves: kind, end point, centre, direction,
    feed, spindle speed and tool of every move. -> problems as validate() gives them, with "file" ([] = the same). This sees what a replay of the text alone cannot:
    a wrong feed or speed, and damage that happens to leave a good-looking surface. It does not judge the plan."""
    cid = resolve(controller)
    got, out = [], []
    for name, text in files.items():
        got += [(name, m) for m in read_back(text, cid)["moves"] if not m.get("approach") and not m.get("machine")]
    k, add = 0, lambda q, s: out.append({"file": q[0], "line": q[1]["line"], "code": "not_the_plan", "msg": s})
    last = got[-1] if got else (next(iter(files), ""), {"line": 0})
    clear, sz = CONTROLLERS[cid]["cfg"]["peck_clear"], prog.safe_z
    for p in _plain(prog, clear, sz):
        if len(out) >= max_problems:
            return out
        small = math.dist(p["start"], p["end"]) <= tol and p["type"] != "arc"
        n = 0
        while True:                                                       # a full turn is written as two arcs, a flat one as a line, a tiny one not at all
            q = got[k] if k < len(got) else None
            if q is None or (small and (math.dist(q[1]["end"], p["end"]) > tol or q[1]["type"] != p["type"] or (p["feed"] and abs(q[1]["feed"] - p["feed"]) > 0.051))):
                break                                                     # a step under the number grid that was left out; the move here belongs to a later one
            m, done = q[1], math.dist(q[1]["end"], p["end"]) <= tol
            if m["type"] != p["type"] and not (p["type"] == "arc" and m["type"] == "line" and done):
                break
            if m["tool"] != p["tool"] or m["rpm"] != p["rpm"]:
                add(q, f"T{m['tool']} S{m['rpm']:g}, planned T{p['tool']} S{p['rpm']:g}")
            if m["type"] != "rapid" and abs(m["feed"] - p["feed"]) > 0.051:
                add(q, f"feed {m['feed']:g}, planned {p['feed']:g}")
            if m["type"] == "arc":
                # a centre is only as good as the arc is long: compare the point half way round
                if m["cw"] != p["cw"] or abs(math.dist(m["end"][:2], p["center"]) - math.dist(p["start"][:2], p["center"])) > 2 * tol:
                    add(q, "another arc than planned")
                elif abs(_sweep(m["start"], m["end"], m["center"], m["cw"]) - _sweep(m["start"], m["end"], p["center"], m["cw"])) > 0.5:
                    add(q, "arc sweep differs from the plan")
                elif math.dist(_half(m, m["center"]), _half(m, p["center"])) > 2 * tol:
                    add(q, "arc centre differs from the plan")
            k, n = k + 1, n + 1
            if done or n == 2:
                break
        if small or (n and math.dist(got[k - 1][1]["end"], p["end"]) <= tol):
            continue
        e = ", ".join(f"{v:.3f}" for v in p["end"])
        add(q or last, f"planned {p['type']} to ({e}) is " + ("missing: the text ends" if q is None else "not what the text does here"))
        return out                                                        # from here on everything would differ
    if k < len(got):
        add(got[k], f"{len(got) - k} moves more than planned")
    return out


def _sweep(s, e, c, cw):
    w = (math.atan2(e[1] - c[1], e[0] - c[0]) - math.atan2(s[1] - c[1], s[0] - c[0])) * (-1 if cw else 1) % (2 * math.pi)
    return 2 * math.pi if w < 1e-9 or math.dist(s[:2], e[:2]) < 1e-9 else w


def _half(m, c):
    w = 0.5 * _sweep(m["start"], m["end"], c, m["cw"]) * (-1 if m["cw"] else 1)
    a, r = math.atan2(m["start"][1] - c[1], m["start"][0] - c[0]) + w, math.dist(m["start"][:2], c)
    return c[0] + r * math.cos(a), c[1] + r * math.sin(a)


def _plain(prog, clear, safe_z):
    """prog.moves with tool and speed on every move and the cycles written out: over, down to R, pecks with full retracts to R, back up"""
    tool, rpm, pos = None, None, None
    for m in prog.moves:
        if m["type"] == "tool":
            tool, rpm, pos = m["tool"], m["rpm"], None                  # the approach goes straight to the first hole
        elif m["type"] != "cycle":
            pos = m["end"]
            yield dict(m, tool=tool, rpm=rpm)
        else:
            z0 = pos[2] if pos else max(safe_z, m["r"])
            pos = pos or (*m["points"][0], z0)
            for x, y in m["points"]:
                seq, d = [("rapid", z0), ("rapid", m["r"])], m["r"]
                while d > m["z"] + 1e-9:
                    n = max(m["z"], d - m["q"]) if m["q"] else m["z"]
                    seq += ([("rapid", min(m["r"], d + clear))] if d < m["r"] - 1e-9 else []) + [("line", n), ("rapid", m["r"])]
                    d = n
                for kind, z in seq + [("rapid", z0)]:
                    if math.dist(pos, (x, y, z)) > 1e-9:
                        yield {"type": kind, "start": pos, "end": (x, y, z), "feed": m["feed"], "tool": tool, "rpm": rpm}
                    pos = (x, y, z)


def _klartext_line(up, n, add):
    for v in re.findall(r"(?<![A-Z])M(\d+)", up):
        if int(v) not in {0, 1, 2, 3, 4, 5, 6, 8, 9, 13, 14, 30, 89, 91, 92, 99, 126, 128, 129, 140}:
            add(n, "unknown_m", f"M{v} is not in the function list this module knows")
    if re.match(r"\d+\s+[GXYZ]\d", up):
        add(n, "unknown_g", "ISO block in a Klartext program")


def _frame(lines, fam, cid, c, ended, add):
    body = [s.strip() for s in lines if s.strip()]
    if not body:
        add(1, "frame", "empty file")
        return
    n = len(lines)
    if fam == "fanuc":
        if body[0] != "%" or body[-1] != "%":
            add(1, "frame", "program must start and end with %")
        if len(body) < 2 or not re.match(rf"O\d{{{c['o_digits']}}}\b", body[1]):
            add(2, "frame", f"program number O with {c['o_digits']} digits expected on the second line")
    if fam == "klartext":
        a, b = re.match(r"0\s+BEGIN PGM (\S+) MM$", body[0]), re.match(r"\d+\s+END PGM (\S+) MM$", body[-1])
        if not a or not b or a[1] != b[1]:
            add(1, "frame", "BEGIN PGM name MM and END PGM name MM must match")
        ended = any(re.match(r"\d+\s+(.*\s)?M(2|30)\b", s) for s in body)
    if not ended and fam != "marlin":
        add(n, "program_end", "no M30 or M2")
