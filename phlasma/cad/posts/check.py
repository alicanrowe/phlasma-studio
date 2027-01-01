"""validate(text, controller) -> list of {"line", "code", "msg"} ([] = nothing found). Line rules first (characters, length, known codes, decimal points, offsets,
frame), then the text is read back and every arc is held against the control's start/end radius limit. A clean result means "follows the rules in the facts table",
not "safe to run": clamps, tool lengths, travel limits and the control's own settings are not seen."""
from __future__ import annotations

import re

from .facts import CONTROLLERS, arc_limit, resolve
from .read import read_back
from .write import DISCLAIMER

CODES = {"charset", "lower_case", "line_length", "unknown_g", "unknown_m", "missing_decimal", "missing_tool_offset", "offset_mismatch", "frame", "line_number",
         "two_m_codes", "no_disclaimer", "arc_radius", "units", "read", "comment", "program_end"}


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
    back = read_back(text, cid)
    for e in back["errors"]:
        m = re.match(r"line (\d+): (.*)", e)
        add(int(m[1]) if m else len(lines), "read", m[2] if m else e)
    for m in back["moves"]:
        if m["type"] == "arc":
            lim, mis = arc_limit(cid, m["r_start"]), abs(m["r_start"] - m["r_end"])
            if mis > lim + 1e-9:
                add(m["line"], "arc_radius", f"start radius {m['r_start']:.4f}, end radius {m['r_end']:.4f}: difference {mis:.4f} mm, limit {lim:.4f}")
    return sorted(out, key=lambda p: p["line"])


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
