"""Readers: controller text -> the structure cam.parse_gcode returns ({"moves", "tools", "errors"}) plus "events". One reader per dialect family, written from the
control's rules, not from the writer: each has its own tokenizer and its own idea of modality, units and number format, so a writer mistake shows up as a wrong
position or an error instead of cancelling out.

Moves carry type, start, end, feed, rpm (0 while the spindle is off), tool, tag, line; arcs also center, cw, r_start, r_end. Extra flags: drill=True (from a cycle,
expanded like cam.parse_gcode: full retract to R after each peck), machine=True (retract to machine zero: its height is unknown in work coordinates, `home_z`
stands in), approach=True (a move made before X, Y and Z are all known again after the start or a tool change; known = which of them were at its start, high = Z is
unknown but at machine zero or the tool change height).

Strict on purpose: a G or M code that a reader does not act on is an error, never skipped (it may shift, mirror, compensate or call something), blocks after the
program end are errors, and units, plane, absolute mode and feed per minute must be set in the file before the first move: what the last program left is unknown."""
from __future__ import annotations

import math
import re

from .facts import CONTROLLERS, resolve


class State:
    def __init__(self, home_z, peck_clear):
        self.pos, self.known = [0.0, 0.0, home_z], [False, False, False]
        self.home_z, self.peck_clear = home_z, peck_clear
        self.feed, self.rpm, self.on, self.tool, self.tag, self.line = None, 0.0, False, None, None, 0
        self.high, self.plane, self.unset = False, 17, []
        self.moves, self.tools, self.errors, self.events = [], {}, [], []

    def err(self, s):
        self.errors.append(f"line {self.line}: {s}")

    def late(self):
        """a block after M30: the control never runs it, so the file is not what it looks like (said once)"""
        if not self.errors or not self.errors[-1].endswith("code after the program end"):
            self.err("code after the program end")

    def event(self, kind, **kw):
        self.events.append(dict(kw, event=kind, line=self.line))

    def modes(self, g):
        """plane, and which of the modes a file has to set itself are still open"""
        for v in g:
            if v in (17, 18, 19):
                self.plane = v
        self.unset = [u for u in self.unset if not any(f"G{v:g}" in u.split(" or ") for v in g)]

    def only(self, word, codes, known):
        for v in codes:
            if v not in known:
                self.err(f"{word}{v:g} is not understood by this reader")

    def add(self, kind, end, **kw):
        ap = not all(self.known)
        if self.unset:
            self.err("motion before " + ", ".join(self.unset) + " is set: depends on what ran before")
            self.unset = []
        if kind != "rapid" and not kw.get("machine"):
            if not self.feed or self.feed <= 0:
                self.err("cutting move without a feed")
            if not self.on:
                self.err("cutting move with the spindle off")
            if ap:
                self.err("cutting move from an unknown position")
        m = dict(type=kind, start=tuple(self.pos), end=tuple(float(v) for v in end), feed=self.feed, rpm=self.rpm if self.on else 0.0, tool=self.tool,
                 tag=self.tag, line=self.line, **kw)
        if ap:
            m.update(approach=True, known=tuple(self.known), high=self.high)
        if kind == "arc" or math.dist(m["start"], m["end"]) > 1e-12:
            self.moves.append(m)
        self.pos = list(m["end"])

    def goto(self, kind, axes, **kw):
        end = list(self.pos)
        for i, v in axes.items():
            end[i] = v
        self.add(kind, end, **kw)
        for i in axes:
            self.known[i] = True
        if 2 in axes:
            self.high = False

    def arc(self, axes, c, cw):
        end = list(self.pos)
        for i, v in axes.items():
            end[i] = v
        rs, re_ = math.dist(self.pos[:2], c), math.dist(end[:2], c)
        if self.plane != 17:
            self.err(f"arc while G{self.plane:g} is active: not in the XY plane")
        if rs < 1e-9:
            self.err("arc centre equals its start point")
        self.add("arc", end, center=(float(c[0]), float(c[1])), cw=cw, r_start=rs, r_end=re_)

    def to_machine_zero(self):
        self.known[2] = True
        if self.pos[2] != self.home_z:
            self.add("rapid", (self.pos[0], self.pos[1], self.home_z), machine=True)
        self.known[2], self.high = False, True

    def change(self, t, high=True):
        """high: the control goes to its tool change height by itself; else the tool stays where it is"""
        self.tool, self.on, self.known, self.high = t, False, [False, False, False], high or self.high
        self.event("tool", tool=t)

    def spindle(self, on, ccw=False):
        self.on = on
        self.event("spindle", on=on, rpm=self.rpm if on else 0.0, ccw=ccw)

    def drill(self, x, y, r, z, q, back):
        """one hole: over at the present height, down to R, pecks of q (None = one cut) with full retracts to R, up to `back`"""
        if z >= r:
            self.err("drilling depth is not below the R plane")
            return
        top = max(self.pos[2], r)
        for p in ((x, y, top), (x, y, r)):
            self.add("rapid", p, drill=True)
        d = r
        while d > z + 1e-9:
            n = max(z, d - q) if q else z
            if d < r - 1e-9:
                self.add("rapid", (x, y, min(r, d + self.peck_clear)), drill=True)
            self.add("line", (x, y, n), drill=True)
            self.add("rapid", (x, y, r), drill=True)
            d = n
        self.add("rapid", (x, y, back), drill=True)
        self.known = [True, True, True]

    def note(self, c):
        m = re.match(r"\s*TOOL T(\d+) D([\d.]+) FL(\d+) (\w+)", c, re.I)
        if m:
            self.tools[int(m[1])] = {"d": float(m[2]), "flutes": int(m[3]), "kind": m[4].lower()}
        m = re.match(r"\s*tag (\S+)\s*$", c, re.I)
        if m:
            self.tag = None if m[1].lower() == "none" else m[1]
        elif c.strip().lower() == "end":
            self.tag = None

    def result(self):
        return {"moves": self.moves, "tools": self.tools, "errors": self.errors, "events": self.events}


def _strip_parens(st, raw):
    """code of a line with ( ) comments taken out; reports nesting and missing brackets"""
    code, depth, buf = [], 0, []
    for ch in raw:
        if ch == "(":
            if depth:
                st.err("nested comment")
            depth, buf = 1, []
        elif ch == ")":
            if not depth:
                st.err("')' without '('")
            else:
                st.note("".join(buf))
            depth = 0
        else:
            (buf if depth else code).append(ch)
    if depth:
        st.err("comment not closed")
    return "".join(code)


def _num_words(st, s, integer_scale=None):
    """letter-number words by scanning; integer_scale: FANUC rule, a number without a point on a dimension word counts in 0.001 mm"""
    out, i, n = [], 0, len(s)
    while i < n:
        a = s[i]
        if a in " \t":
            i += 1
            continue
        if not a.isalpha():
            st.err(f"cannot read {s[i:i + 12]!r}")
            break
        j = i + 1
        while j < n and s[j] in " \t":
            j += 1
        k = j
        while k < n and (s[k].isdigit() or s[k] in "+-."):
            k += 1
        try:
            v = float(s[j:k])
        except ValueError:
            st.err(f"word {a} has no number")
            i = max(k, i + 1)
            continue
        if integer_scale and "." not in s[j:k] and a.upper() in integer_scale:
            v *= integer_scale[a.upper()]
        out.append((a.upper(), v))
        i = k
    return out


# ---------------------------------------------------------------- RS274 types: Grbl, LinuxCNC, PathPilot, Mach

_MOTION = {0, 1, 2, 3, 80, 81, 83}
_WCS = {54, 55, 56, 57, 58, 59, 59.1, 59.2, 59.3}
_G_RS274 = _MOTION | _WCS | {4, 17, 18, 19, 20, 21, 40, 43, 49, 53, 64, 90, 91, 91.1, 94, 98, 99}
_M_READ = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 30}


def read_rs274(text, cid, home_z, peck_clear):
    st = State(home_z, peck_clear)
    has_m6 = CONTROLLERS[cid]["cfg"]["m6"]
    unit, mode, inc, ret, cyc, t_word, done = 1.0, None, False, 98, {}, None, False
    st.unset = ["G20 or G21", "G17", "G90 or G91", "G94"] + [q for q in [CONTROLLERS[cid]["cfg"]["ij_code"]] if q]
    for st.line, raw in enumerate(text.splitlines(), 1):
        if raw.strip() == "%":
            continue
        if done:
            if re.sub(r"\([^)]*\)|;.*", "", raw).strip():
                st.late()
            continue
        if ";" in re.sub(r"\([^)]*\)", "", raw):
            head, _, tail = raw.partition(";")
            st.note(tail)
            raw = head
        ws = _num_words(st, _strip_parens(st, raw))
        if not ws:
            continue
        gs, ms, w = [v for a, v in ws if a == "G"], [v for a, v in ws if a == "M"], {}
        for a, v in ws:
            if a in "GM":
                continue
            if a in w:
                st.err(f"word {a} twice")
            w[a] = v
        st.only("G", gs, _G_RS274)
        st.only("M", ms, _M_READ)
        for a in w.keys() - set("XYZIJRQFSTHPN"):
            st.err(f"word {a} is not understood by this reader")
        st.modes(gs)
        if 20 in gs or 21 in gs:
            new = 25.4 if 20 in gs else 1.0
            if st.feed and new != unit:
                st.feed = None                                     # do not trust a feed across a unit change
            unit = new
        if 90 in gs:
            inc = False
        if 91 in gs:
            inc = True
        for v in gs:
            if v in (98, 99):
                ret = v
        if "F" in w:
            st.feed = w["F"] * unit
        if "S" in w:
            st.rpm = w["S"]
        if "T" in w:
            t_word = int(w["T"])
            if not has_m6:
                st.change(t_word, high=False)
        if 6 in ms:
            if t_word is None:
                st.err("M6 without T")
            st.change(t_word)
        for v in ms:
            if v in (3, 4):
                st.spindle(True, v == 4)
            elif v == 5:
                st.spindle(False)
            elif v in (7, 8, 9):
                st.event("coolant", code=int(v))
            elif v == 0:
                st.event("stop")
            elif v in (2, 30):
                st.event("end")
                done = True
        if 4 in gs:
            st.event("dwell", s=w.get("P"))
            continue
        if 64 in gs:
            st.event("path", p=w.get("P", 0.0) * unit)
            continue
        if 43 in gs:
            st.event("length_offset", h=int(w.get("H", -1)))
        if any(v in (10, 28, 30, 92) for v in gs):
            continue                                                # reported above
        for v in gs:
            if v in _MOTION:
                mode = None if v == 80 else v
                if v in (81, 83):
                    cyc = {"back": st.pos[2]}
        ax = {i: w[a] * unit for i, a in enumerate("XYZ") if a in w}
        if 53 in gs:
            if set(ax) != {2} or mode != 0 or not -1.0 <= ax[2] <= 0.0 or inc:
                st.err("G53 is read only as a retract with G0 to machine Z0 (or Z-1)")
                continue
            st.to_machine_zero()
            continue
        if mode in (81, 83):
            for a in "ZRQ":
                if a in w:
                    cyc[a] = w[a] * unit
            if ax.keys() & {0, 1}:
                if not {"Z", "R"} <= cyc.keys() or (mode == 83 and not cyc.get("Q", 0) > 0):
                    st.err("cycle without Z, R or Q")
                    continue
                st.drill(ax.get(0, st.pos[0]), ax.get(1, st.pos[1]), cyc["R"], cyc["Z"], cyc["Q"] if mode == 83 else None, cyc["back"] if ret == 98 else cyc["R"])
            continue
        if not ax and not ("I" in w or "J" in w):
            continue
        if inc:
            ax = {i: v + st.pos[i] for i, v in ax.items()}
        if mode is None:
            st.err("axis words with no motion mode active")
        elif mode in (2, 3):
            if "I" not in w and "J" not in w:
                st.err("arc without I or J")
                continue
            st.arc(ax, (st.pos[0] + w.get("I", 0.0) * unit, st.pos[1] + w.get("J", 0.0) * unit), mode == 2)
        else:
            st.goto("rapid" if mode == 0 else "line", ax)
    return st.result()


# ---------------------------------------------------------------- FANUC type: FANUC, Haas

_G_FANUC = _MOTION | _WCS | {4, 5.1, 17, 18, 19, 20, 21, 28, 40, 43, 49, 53, 90, 91, 94, 98, 99, 103, 187}


def read_fanuc(text, cid, home_z, peck_clear):
    """FANUC rules: % and O frame, a dimension word without a decimal point counts least input increments (IS-B: 0.001 mm), G91 G28 Z0. = to machine zero"""
    st = State(home_z, peck_clear)
    least = dict.fromkeys("XYZIJKRQF", 1e-3) | {"F": 1.0}
    motion, absolute, level, hole, started, ended = None, True, 98, {}, False, False
    nxt, over = None, False
    st.unset = ["G20 or G21", "G17", "G90 or G91", "G94"]
    for st.line, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s == "%":
            ended, started = started, True
            continue
        if ended or not s:
            continue
        block = _strip_parens(st, s).strip().rstrip(";").strip()
        if not block:
            continue
        if block[0] == "O":
            st.event("program", number=block[1:].strip())
            continue
        if over:
            st.late()
            continue
        g, m, v = set(), [], {}
        for a, x in _num_words(st, block, least):
            if a == "G":
                g.add(round(x, 1))
            elif a == "M":
                m.append(int(x))
            else:
                v[a] = x
        st.only("G", sorted(g), _G_FANUC)
        st.only("M", m, _M_READ)
        for a in v.keys() - set("XYZIJRQFSTHPEN"):
            st.err(f"word {a} is not understood by this reader")
        st.modes(g)
        g1 = g & {0, 1, 2, 3, 80, 81, 83}
        if len(g1) > 1:
            st.err("two motion codes in one block")
        st.feed = v.get("F", st.feed)
        st.rpm = v.get("S", st.rpm)
        nxt = int(v["T"]) if "T" in v else nxt
        if g & {90, 91}:
            absolute = 90 in g
        if g & {98, 99}:
            level = 98 if 98 in g else 99
        if 20 in g:
            st.err("inch input is not read for this control")
        if 6 in m:
            st.change(nxt)
        if 3 in m or 4 in m:
            st.spindle(True, 4 in m)
        if 5 in m:
            st.spindle(False)
        for c in {7, 8, 9} & set(m):
            st.event("coolant", code=c)
        if 0 in m or 1 in m:
            st.event("stop")
        if 30 in m or 2 in m:
            st.event("end")
            over = True
        if 4 in g:
            st.event("dwell", s=v.get("X", v.get("P")))
            continue
        if g & {5.1, 187, 103}:
            st.event("path", code=sorted(g)[0], **{k.lower(): x for k, x in v.items()})
            continue
        if 43 in g:
            st.event("length_offset", h=int(v.get("H", -1)))
        if 28 in g or 53 in g:
            if set(v) & {"X", "Y"} or "Z" not in v or abs(v["Z"]) > 1e-9 or (28 in g and absolute):
                st.err("G28/G53 is read only as a pure Z retract (G91 G28 Z0. or G53 Z0.)")
                continue
            st.to_machine_zero()
            continue
        for c in g1:
            motion = c
            if c in (81, 83):
                hole = {"initial": st.pos[2]}
            if c == 80:
                motion = None
        xyz = {i: v[a] if absolute else v[a] + st.pos[i] for i, a in enumerate("XYZ") if a in v}
        if motion in (81, 83):
            hole.update({a: v[a] for a in "ZRQ" if a in v})
            if 0 in xyz or 1 in xyz:
                if "Z" not in hole or "R" not in hole or (motion == 83 and "Q" not in hole):
                    st.err("drilling cycle lacks Z, R or Q")
                else:
                    st.drill(xyz.get(0, st.pos[0]), xyz.get(1, st.pos[1]), hole["R"], hole["Z"], hole["Q"] if motion == 83 else None,
                             hole["initial"] if level == 98 else hole["R"])
            continue
        if motion in (2, 3) and ("I" in v or "J" in v):
            st.arc(xyz, (st.pos[0] + v.get("I", 0.0), st.pos[1] + v.get("J", 0.0)), motion == 2)
        elif xyz:
            if motion in (2, 3):
                st.err("arc block without centre")
            elif motion is None:
                st.err("axis words after G80 without G00/G01")
            else:
                st.goto("rapid" if motion == 0 else "line", xyz)
    if not ended:
        st.errors.append("program is not closed by a second %")
    return st.result()


# ---------------------------------------------------------------- SINUMERIK

_G_SIEMENS = {0, 1, 2, 3, 4, 17, 18, 19, 40, 53, 54, 55, 56, 57, 64, 71, 90, 91, 94, 153, 710} | set(range(505, 600))


def read_siemens(text, cid, home_z, peck_clear):
    """G710 programs with incremental I J, CYCLE81/83 under MCALL, CYCLE832. CYCLE83's own peck split and re-entry height are not documented: equal pecks assumed"""
    st = State(home_z, peck_clear)
    path, modal, sel, in_mm, over = None, None, None, False, False
    st.unset = ["G17", "G90", "G94"]
    for st.line, raw in enumerate(text.splitlines(), 1):
        code, _, com = raw.partition(";")
        if com:
            st.note(com)
        code = code.strip()
        if not code:
            continue
        if over:
            st.late()
            continue
        call = re.fullmatch(r"(MCALL\s*)?(CYCLE\d+)\s*\((.*)\)", code)
        if call or code == "MCALL":
            if code == "MCALL":
                modal = None
                continue
            args = [a.strip() for a in call[3].split(",")]
            num = lambda k: float(args[k]) if k < len(args) and args[k] else None
            if call[2] == "CYCLE832":
                st.event("path", tol=num(0), technology=args[1] if len(args) > 1 else None)
            elif call[2] in ("CYCLE81", "CYCLE83") and call[1]:
                rtp, rfp, sdis, dp = (num(k) for k in range(4))
                if None in (rtp, rfp, sdis, dp):
                    st.err(f"{call[2]} without RTP, RFP, SDIS or DP")
                    continue
                q = None
                if call[2] == "CYCLE83":
                    q = num(6) if num(6) is not None else (None if num(5) is None else rfp - num(5))
                    if not q or num(11) != 1:
                        st.err("CYCLE83 is read only with FDPR/FDEP and VARI = 1 (chip removal)")
                        continue
                modal = (rtp, rfp + sdis, dp, q)
            else:
                st.err(f"{call[0]} is not read")
            continue
        w = {}
        for tok in code.split():
            m = re.fullmatch(r"([A-Z]+)(?:=)?([-+]?\d*\.?\d+|[-+]?\d+\.)", tok)
            if not m or (len(m[1]) > 1 and "=" not in tok):
                st.err(f"cannot read {tok!r}")
                continue
            w.setdefault(m[1], []).append(float(m[2]))
        g, mm = w.pop("G", []), w.pop("M", [])
        st.only("G", g, _G_SIEMENS)
        st.only("M", mm, _M_READ | {17})
        for a in w.keys() - set("XYZIJFSTDN"):
            st.err(f"word {a} is not understood by this reader")
        for a, q in w.items():
            if len(q) > 1:
                st.err(f"word {a} twice")
        st.modes(g)
        one = {k: v[0] for k, v in w.items()}
        if 710 in g or 71 in g:
            in_mm = True
        if 4 in g:
            st.event("dwell", s=one.get("F"))
            continue
        if "F" in one:
            st.feed = one["F"]
        if "S" in one:
            st.rpm = one["S"]
        if "T" in one:
            sel = int(one["T"])
        if 6 in mm:
            st.change(sel)
        if "D" in one:
            st.event("length_offset", h=int(one["D"]))
        for c in mm:
            if c in (3, 4):
                st.spindle(True, c == 4)
            elif c == 5:
                st.spindle(False)
            elif c in (7, 8, 9):
                st.event("coolant", code=int(c))
            elif c in (2, 30, 17):
                st.event("end")
                over = True
        for c in g:
            if c in (0, 1, 2, 3):
                path = int(c)
            elif c == 91:
                st.err("G91 is not read")
        xyz = {i: one[a] for i, a in enumerate("XYZ") if a in one}
        if not xyz and "I" not in one and "J" not in one:
            continue
        if not in_mm:
            st.err("motion before G710")
            in_mm = True
        if 53 in g or 153 in g:
            if set(xyz) != {2} or one.get("D") != 0:
                st.err("G53 is read only as a Z retract with D0")
            elif path != 0 or not -1.0 <= xyz[2] <= 0.0:
                st.err("G53 is read only as a retract with G0 to machine Z0")
            st.to_machine_zero()
        elif modal and xyz:
            rtp, r, z, q = modal
            st.drill(xyz.get(0, st.pos[0]), xyz.get(1, st.pos[1]), r, z, q, rtp)
        elif path in (2, 3):
            st.arc(xyz, (st.pos[0] + one.get("I", 0.0), st.pos[1] + one.get("J", 0.0)), path == 2)
        elif path is None:
            st.err("axis words with no G0/G1 active")
        else:
            st.goto("rapid" if path == 0 else "line", xyz)
    return st.result()


# ---------------------------------------------------------------- HEIDENHAIN Klartext

def read_klartext(text, cid, home_z, peck_clear):
    """L, CC, C, CP, CYCL DEF 200/205 with M99, TOOL CALL. FMAX holds for its block only, CC is an absolute centre, CP turns by IPA degrees about it"""
    st = State(home_z, peck_clear)
    blocks, k = [], 0
    lines = text.splitlines()
    while k < len(lines):                                            # join ~ continuations
        n, s = k + 1, lines[k]
        while s.rstrip().endswith("~") and k + 1 < len(lines):
            k += 1
            s = s.rstrip()[:-1].split(";")[0] + " " + lines[k].split(";")[0] + (" ~" if lines[k].rstrip().endswith("~") else "")
        blocks.append((n, s))
        k += 1
    cc, hole, want = None, None, 0
    over = False

    def block(s):
        nonlocal cc, hole, want, over
        m = re.match(r"\s*(\d+)\s+(.*)$", s)
        if not m:
            if s.strip():
                st.err("block without a number")
            return
        if int(m[1]) != want:
            st.err(f"block number {m[1]}, expected {want}")
        want = int(m[1]) + 1
        body, _, com = m[2].partition(";")
        st.note(com)
        t = body.split()
        if not t or t[0] in ("BEGIN", "END", "BLK"):
            return
        if over:
            st.late()
            return
        if t[:2] == ["TOOL", "CALL"]:
            st.change(int(t[2]))
            if t[3] != "Z":
                st.err("tool axis is not Z")
            for x in t[4:]:
                if x[0] == "S":
                    st.rpm = float(x[1:])
                elif x[0] == "F":
                    st.feed = float(x[1:])
                else:
                    st.err(f"{x} in TOOL CALL is not read")
            return
        if t[:2] == ["CYCL", "DEF"]:
            num = t[2]
            qs = {int(a): float(b) for a, b in re.findall(r"Q(\d+)\s*=\s*([-+]?[\d.]+)", body)}
            if num in ("200", "205"):
                need = {200, 201, 202, 203, 204, 206}
                if not need <= qs.keys():
                    st.err(f"cycle {num} lacks Q{sorted(need - qs.keys())}")
                    return
                if num == "205" and (qs.get(212) or qs.get(257) or qs.get(379)):
                    st.err("cycle 205 with decrement, chip breaking or deepened start is not read")
                hole = (num, qs)
            elif num.startswith("32."):
                m2 = re.match(r"T([\d.]+)", t[3]) if len(t) > 3 else None
                if m2:
                    st.event("path", tol=float(m2[1]))
            elif num == "9.1":
                st.event("dwell", s=float(t[4]))
            elif num not in ("9.0", "247"):
                st.err(f"cycle {num} is not read")
            return
        ax, inc, flag, ipa, rapid, fword, ms = {}, {}, None, None, False, None, []
        kind = t[0] if t[0] in ("L", "CC", "C", "CP") else None
        i = 1 if kind else 0
        while i < len(t):
            x = t[i]
            n = re.fullmatch(r"(I?)([XYZ])([-+]?[\d.]+)", x)
            if n:
                (inc if n[1] else ax)["XYZ".index(n[2])] = float(n[3])
            elif x.startswith("IPA"):
                ipa = float(x[3:])
            elif x in ("DR+", "DR-"):
                flag = x[2]
            elif x == "FMAX":
                rapid = True
            elif x[0] == "F":
                fword = float(x[1:])
            elif x in ("R0", "RL", "RR"):
                if x != "R0":
                    st.err("radius compensation is not read")
            elif re.fullmatch(r"M\d+", x):
                ms.append(int(x[1:]))
            elif x in ("MB", "MAX"):
                pass
            else:
                st.err(f"cannot read {x!r}")
            i += 1
        if fword is not None:
            st.feed = fword
        st.only("M", ms, {0, 1, 2, 3, 4, 5, 8, 9, 13, 14, 30, 99, 140})
        for c in ms:
            if c in (3, 4, 13, 14):
                st.spindle(True, c in (4, 14))
            if c in (8, 13, 14):
                st.event("coolant", code=8)
            if c == 9:
                st.event("coolant", code=9)
            if c == 5:
                st.spindle(False)
            if c in (2, 30):
                st.event("end")
                over = True
        if kind == "CC":
            cc = (ax.get(0, st.pos[0]), ax.get(1, st.pos[1]))
        elif kind == "L":
            ax.update({a: st.pos[a] + v for a, v in inc.items()})
            if 140 in ms:
                if any(abs(st.pos[a] - v) > 2e-3 for a, v in ax.items()):
                    st.err("M140 in a block that also moves")
                st.to_machine_zero()
                return
            if 99 in ms:
                if not hole:
                    st.err("M99 without a cycle")
                    return
                num, qs = hole
                f0, st.feed = st.feed, qs[206]
                r, z = qs[203] + qs[200], qs[203] + qs[201]
                q = qs[202] if qs[202] < qs[200] - qs[201] - 1e-9 else None
                st.peck_clear = qs[200] if num == "200" else qs.get(258, 0.0)
                st.drill(ax.get(0, st.pos[0]), ax.get(1, st.pos[1]), r, z, q, max(r, qs[203] + qs[204]))
                st.feed = f0
                return
            if ax:
                st.goto("rapid" if rapid else "line", ax)
        elif kind == "C":
            if cc is None or flag is None or not ax:
                st.err("C without CC, DR or end point")
                return
            st.arc(ax, cc, flag == "-")
        elif kind == "CP":
            if cc is None or flag is None or ipa is None or ipa == 0 or (ipa > 0) != (flag == "+"):
                st.err("CP without CC, or IPA and DR disagree in sign")
                return
            r, a0 = math.dist(st.pos[:2], cc), math.atan2(st.pos[1] - cc[1], st.pos[0] - cc[0])
            a1 = a0 + math.radians(ipa)
            end = {0: cc[0] + r * math.cos(a1), 1: cc[1] + r * math.sin(a1)}
            if 2 in inc:
                end[2] = st.pos[2] + inc[2]
            elif 2 in ax:
                end[2] = ax[2]
            if abs(ipa) > 360 + 1e-6:
                st.err("CP of more than one turn is not read")
            st.arc(end, cc, flag == "-")
    for st.line, s in blocks:
        try:
            block(s)
        except (ValueError, IndexError, KeyError, TypeError) as e:
            st.err(f"cannot read this block ({e})")
    return st.result()


# ---------------------------------------------------------------- Marlin

def read_marlin(text, cid, home_z, peck_clear):
    """every line starts with its own code, motion is not modal, G0 and G1 share F, unknown commands are errors, M30 would delete a file"""
    st = State(home_z, peck_clear)
    rel = False
    st.unset = ["G90 or G91"]
    for st.line, raw in enumerate(text.splitlines(), 1):
        cmd, _, com = raw.partition(";")
        st.note(com)
        m = re.match(r"\s*USE T(\d+)", com)
        if m:
            st.change(int(m[1]), high=False)
        cmd = cmd.strip()
        if not cmd:
            continue
        m = re.match(r"([GMT])(\d+)(?:\s+(.*))?$", cmd)
        if not m:
            st.err(f"unknown command {cmd[:20]!r}")
            continue
        op, rest = m[1] + m[2], m[3] or ""
        if op in ("M0", "M1"):
            st.event("stop", text=rest)
            continue
        par = {}
        for x in rest.split():
            if not re.fullmatch(r"[A-Z][-+]?(\d+\.?\d*|\.\d+)?", x):
                st.err(f"cannot read parameter {x!r}")
                continue
            if len(x) == 1 and op in ("G0", "G1", "G2", "G3"):
                st.err(f"word {x} has no number")
                continue
            par[x[0]] = float(x[1:]) if len(x) > 1 else 0.0
        if op in ("G0", "G1", "G2", "G3"):
            if "F" in par:
                st.feed = par["F"]
            ax = {i: par[a] + (st.pos[i] if rel else 0.0) for i, a in enumerate("XYZ") if a in par}
            if op == "G0" and not st.feed:
                st.err("G0 before any F")
            if op in ("G0", "G1"):
                st.goto("rapid" if op == "G0" else "line", ax)
            elif "I" in par or "J" in par:
                st.arc(ax, (st.pos[0] + par.get("I", 0.0), st.pos[1] + par.get("J", 0.0)), op == "G2")
            else:
                st.err("arc without I or J")
        elif op in ("M3", "M4"):
            st.rpm = par.get("S", st.rpm)
            st.spindle(True, op == "M4")
        elif op == "M5":
            st.spindle(False)
        elif op in ("M7", "M8", "M9"):
            st.event("coolant", code=int(op[1:]))
        elif op == "G4":
            st.event("dwell", s=par["S"] if "S" in par else par.get("P", 0.0) / 1000)
        elif op in ("G90", "G91"):
            rel = op == "G91"
            st.modes([int(op[1:])])
        elif op not in ("M400", "M117"):
            st.err(f"{op} is not a command this reader accepts")
    return st.result()


READERS = {"rs274": read_rs274, "fanuc": read_fanuc, "siemens": read_siemens, "klartext": read_klartext, "marlin": read_marlin}


def read_back(text, controller, home_z=100.0, peck_clear=None):
    """text of one file -> {"moves", "tools", "errors", "events"}. home_z: work height used for machine zero. peck_clear: re-entry distance above the last peck
    (default: the controller's documented value, 0.2 mm where none was found)"""
    cid = resolve(controller)
    c = CONTROLLERS[cid]
    return READERS[c["family"]](text, cid, home_z, c["cfg"]["peck_clear"] if peck_clear is None else peck_clear)


def program_moves(parsed):
    """the moves that belong to the CAM program. Approach moves and machine-zero retracts are left out of the list but not lost: they hang on their neighbour as
    m["before"] / m["after"], and cam_sim3d.simulate3 judges them"""
    out, held = [], []
    for m in parsed["moves"]:
        if m.get("approach") or m.get("machine"):
            held.append(m)
            continue
        out.append(dict(m, before=held) if held else m)
        held = []
    if held and out:
        out[-1] = dict(out[-1], after=held)
    return out
