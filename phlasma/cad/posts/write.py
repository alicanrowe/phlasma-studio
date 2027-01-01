"""Writers: one cam.Program -> text for one controller. One class per syntax (Iso for the RS274 and FANUC types, Siemens, Klartext, Marlin) on a shared walk over
the move list. The walk keeps the position the CONTROL will have (rounded numbers, not the program's), so incremental arc centres and the start/end radius
mismatch are computed from what is really in the file.

Arc rule: start and end points are rounded to the post's grid; the centre is then picked from the grid points within ARC_SEARCH steps of the true centre so that
|r_start - r_end| stays under half the allowed mismatch (min(documented limit, ARC_BUDGET)). An arc that cannot meet it becomes a straight line if its sagitta is
below LINE_TOL, else PostError: a bad arc in the program is refused, not hidden. Near-full circles and full-turn helices are written as two halves."""
from __future__ import annotations

import math
import re

from .facts import ARC_BUDGET, CONTROLLERS, arc_limit, resolve, unverified

DISCLAIMER = "NOT RUN ON ANY MACHINE"
ARC_SEARCH = 3          # grid steps searched around the true arc centre, per axis
LINE_TOL = 1e-3         # mm: an unusable arc flatter than this is written as a line
TWO_PI = 2 * math.pi


class PostError(ValueError):
    pass


DEFAULTS = dict(
    title="phlasma cam", program_number=1001, name="PHLASMA", wcs="G54", origin="X0 Y0 Z0 of the CAM model", stock=None, material=None,
    coolant=None,                       # None | "flood" | "mist"
    spindle_dwell=2.0,                  # s after spindle start, in the air (own choice; 0 = none)
    tool_change=None,                   # None = the controller's own | "pause" (grbl types, marlin): M0 between tools of equal preset length
    retract=None,                       # None = the controller's own | "safe": G0 to safe Z | "machine"
    line_numbers=False,                 # ISO types: N10 N20 ...
    surface="auto",                     # "auto": smoothing mode only when the program holds 3D moves | True | False
    tol_rough=0.05, tol_finish=0.01,    # mm, smoothing tolerances (own choice, not sourced)
    aicc=False,                         # fanuc: G05.1 Q1 around the cutting (format unverified)
    rapid_feed=3000.0,                  # marlin: F on G0 (own choice)
    preset=None,                        # heidenhain: CYCL DEF 247 preset number
    safe_z=None,
)


def _is3d(prog):
    """a program with slanted cutting lines other than helices and ramps of 2.5D entries: more than 20 of them"""
    return sum(1 for m in prog.moves if m["type"] == "line" and abs(m["end"][2] - m["start"][2]) > 1e-9 and math.dist(m["end"][:2], m["start"][:2]) > 1e-9) > 20


def surf_mode(tag):
    t = (tag or "").lower()
    return "finish" if "finish" in t else "rough"


def check_program(prog):
    """refuse programs no post may turn into code: gaps, non-numbers, cutting without tool or feed, tool change below safe Z"""
    pos, tool = None, None
    for k, m in enumerate(prog.moves):
        if m["type"] == "tool":
            tool = m["tool"]
            if pos is not None and pos[2] < prog.safe_z - 1e-6:
                raise PostError(f"move {k}: tool change at Z{pos[2]:.3f}, below safe Z{prog.safe_z}")
            continue
        if tool is None:
            raise PostError(f"move {k}: motion before the first tool")
        if m["type"] == "cycle":
            if m["code"] not in (81, 83):
                raise PostError(f"move {k}: cycle G{m['code']} is not supported")
            if not m["feed"] or m["feed"] <= 0 or not m["points"] or (m["code"] == 83 and not (m["q"] and m["q"] > 0)) or m["z"] >= m["r"]:
                raise PostError(f"move {k}: cycle needs points, feed > 0, Z below R and Q > 0 for pecking")
            vals = [v for p in m["points"] for v in p] + [m["z"], m["r"], m["feed"]]
            pos = (*m["points"][-1], prog.safe_z if pos is None else pos[2])
        else:
            vals = [*m["start"], *m["end"], *m.get("center", ())]
            if pos is not None and math.dist(pos, m["start"]) > 1e-6:
                raise PostError(f"move {k}: starts at {m['start']}, the previous move ended at {pos}")
            if m["type"] != "rapid" and not (m["feed"] and m["feed"] > 0):
                raise PostError(f"move {k}: {m['type']} without a feed")
            pos = m["end"]
        if not all(math.isfinite(v) and abs(v) < 99999 for v in vals):
            raise PostError(f"move {k}: a coordinate is not a usable number")


def sweep_of(s, e, c, cw):
    a0, a1 = math.atan2(s[1] - c[1], s[0] - c[0]), math.atan2(e[1] - c[1], e[0] - c[0])
    w = ((a0 - a1) if cw else (a1 - a0)) % TWO_PI
    return w if 1e-9 < w < TWO_PI - 1e-9 else TWO_PI


class Post:
    ext_note = ()

    def __init__(self, prog, cid, **opts):
        bad = set(opts) - set(DEFAULTS)
        if bad:
            raise TypeError(f"unknown options: {sorted(bad)}")
        self.o = {**DEFAULTS, **opts}
        self.p, self.cid, self.c = prog, cid, CONTROLLERS[cid]["cfg"]
        self.out, self.cur, self.dirty, self.motion, self.F, self.center = [], None, True, None, None, None
        self.safe_z = prog.safe_z if self.o["safe_z"] is None else self.o["safe_z"]
        self.stats = {"dropped_moves": 0, "arcs_as_lines": 0, "arcs_split": 0, "max_arc_mismatch": 0.0, "arcs": 0}
        self.is3d = {"auto": _is3d(prog), True: True, False: False}[self.o["surface"]]
        self.smooth = None
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,23}", self.o["name"]):
            raise PostError("name: 2 to 24 characters A-Z 0-9 _, starting with a letter")

    # numbers
    def q(self, v):
        v = round(v, self.c["dec"])
        return 0.0 if v == 0 else v

    def f(self, v, dec=None):
        s = f"{v:.{self.c['dec'] if dec is None else dec}f}"
        s = s.rstrip("0")
        if not self.c.get("point"):
            s = s.rstrip(".")
        return s.replace("-0", "0", 1) if float(s) == 0 and s.startswith("-") else s

    def ff(self, feed):
        fr = round(feed, 1)
        if fr <= 0:
            raise PostError(f"feed {feed} rounds to zero")
        return self.f(fr, 1)

    # lines
    def put(self, s):
        self.out.append(s)

    def text(self, s):
        """comment text in the character set every control here takes: printable ASCII without brackets, ; or ~"""
        s = re.sub(r"[()\[\]{};~%]", " ", str(s).replace("'", "")).encode("ascii", "replace").decode().replace("?", ".")
        s = re.sub(r"\s+", " ", s).strip()
        return s.upper() if self.c["upper"] else s

    def comment(self, s, width=68):
        s, line = self.text(s), ""
        for w in s.split(" "):
            if line and len(line) + 1 + len(w) > width:
                self.put(self.wrap(line))
                line = w
            else:
                line = f"{line} {w}".strip()
        if line:
            self.put(self.wrap(line))

    def wrap(self, s):
        return f"({s})" if self.c["comment"] == "()" else f"; {s}"

    def header_lines(self):
        o, p = self.o, self.p
        name = CONTROLLERS[self.cid]["name"]
        yield f"{o['title']} for {name}"
        yield f"{DISCLAIMER}. Simulation only, nobody has cut a part with this output. Check it on your control, in the air, before cutting."
        yield f"UNITS mm, feed mm/min. WCS {'active preset' if self.cid == 'heidenhain' else 'axes zeroed by hand' if self.cid == 'marlin' else o['wcs']}, origin {o['origin']}"
        yield f"SAFE Z {self.f(self.safe_z)}"
        b = self.stock()
        yield ("STOCK " if o["stock"] else "STOCK not given, box of the tool positions ") + " ".join(f"{a}{self.f(b[i])} to {self.f(b[i + 3])}" for i, a in enumerate("XYZ"))
        if o["material"]:
            yield f"MATERIAL {o['material']}"
        used = self.used_tools()
        for t in p.tools.values():
            if t.id in used:
                cr = f" CR{t.corner_r:g}" if getattr(t, "corner_r", 0) else ""
                yield f"TOOL T{t.id} D{t.d:g} FL{t.flutes} {t.kind}{cr}"
        un = unverified(self.cid)
        if un:
            yield "UNVERIFIED, no maker text confirms these fields, check before use - " + ", ".join(un)
        yield from self.ext_note

    def used_tools(self):
        return {m["tool"] for m in self.p.moves if m["type"] == "tool"}

    def stock(self):
        if self.o["stock"]:
            b = [float(v) for v in self.o["stock"]]
            if len(b) != 6 or any(b[i] >= b[i + 3] for i in range(3)):
                raise PostError("stock = (x0, y0, z0, x1, y1, z1) with each minimum below its maximum")
            return b
        pts = [q for m in self.p.moves if m["type"] in ("line", "arc") for q in (m["start"], m["end"])]
        pts += [(*q, z) for m in self.p.moves if m["type"] == "cycle" for q in m["points"] for z in (m["z"], m["r"])]
        if not pts:
            return [0.0, 0.0, -1.0, 1.0, 1.0, 0.0]
        lo, hi = [min(q[i] for q in pts) for i in range(3)], [max(q[i] for q in pts) for i in range(3)]
        return lo + [h if h > a + 1e-3 else a + 1.0 for a, h in zip(lo, hi)]

    # arcs
    def snap_center(self, s, e, c):
        """grid point near c whose distances to s and e agree: nearest one under half the allowed mismatch, else the best one"""
        u = 10.0 ** -self.c["dec"]
        best = None
        r = math.dist(s[:2], c)
        goal = 0.5 * min(arc_limit(self.cid, r), ARC_BUDGET)
        for i in range(-ARC_SEARCH, ARC_SEARCH + 1):
            for j in range(-ARC_SEARCH, ARC_SEARCH + 1):
                k = self.center_grid(s, c, i * u, j * u)
                mis = abs(math.dist(s[:2], k) - math.dist(e[:2], k))
                key = (0, math.dist(k, c)) if mis <= goal else (1, mis)
                if best is None or key < best[0]:
                    best = (key, k, mis)
        return best[1], best[2], r

    def center_grid(self, s, c, di, dj):
        """centres the syntax can express: incremental from the (rounded) start"""
        return s[0] + self.q(c[0] - s[0] + di), s[1] + self.q(c[1] - s[1] + dj)

    def do_arc(self, m, depth=0):
        s, e, c, cw = m["start"], m["end"], m["center"], m["cw"]
        sw = sweep_of(s, e, c, cw)
        eq = tuple(self.q(v) for v in e)
        if math.dist(s[:2], c) < 1e-6:
            raise PostError(f"arc with zero radius at {s}")
        flat = eq[2] == self.cur[2]
        full = sw >= TWO_PI - 1e-9
        if depth == 0 and ((full and not flat) or (not full and sw > TWO_PI - 0.1)):
            self.stats["arcs_split"] += 1
            r, a = math.dist(s[:2], c), math.atan2(s[1] - c[1], s[0] - c[0]) + (-0.5 if cw else 0.5) * sw
            mid = (c[0] + r * math.cos(a), c[1] + r * math.sin(a), 0.5 * (s[2] + e[2]))
            self.do_arc({**m, "end": mid}, 1)
            self.do_arc({**m, "start": mid}, 1)
            return
        if full:
            eq = (self.cur[0], self.cur[1], eq[2])
        k, mis, r = self.snap_center(self.cur, eq, c)
        lim = min(arc_limit(self.cid, r), ARC_BUDGET)
        sw2 = TWO_PI if full else sweep_of(self.cur, eq, k, cw)
        if mis > lim or abs(sw2 - sw) > 0.5 or math.dist(self.cur[:2], k) < self.c.get("min_r", 0.0):
            sag = r * (1 - math.cos(0.5 * sw)) if sw < math.pi else r
            if sag <= LINE_TOL:
                self.stats["arcs_as_lines"] += 1
                self.do_line(m)
                return
            raise PostError(f"arc {s} -> {e}, centre {c}: start and end radius differ by {abs(math.dist(s[:2], c) - math.dist(e[:2], c)):.4f} mm in the program, "
                            f"{mis:.4f} mm after rounding; {self.cid} allows {lim:.4f} mm here")
        self.stats["arcs"] += 1
        self.stats["max_arc_mismatch"] = max(self.stats["max_arc_mismatch"], mis)
        self.arc(eq, k, cw, sw2, m)

    def do_line(self, m):
        eq = tuple(self.q(v) for v in m["end"])
        if eq == self.cur and not self.dirty:
            self.stats["dropped_moves"] += 1
            return
        (self.rapid if m["type"] == "rapid" else self.line)(eq, m)
        self.cur, self.dirty = eq, False

    # walk
    def run(self):
        check_program(self.p)
        if all(m["type"] == "tool" for m in self.p.moves):
            raise PostError("the program has no moves")
        self.begin()
        tag, first, mv = None, True, self.p.moves
        for k, m in enumerate(mv):
            if m["type"] == "tool":
                nxt = next((n for n in mv[k + 1:] if n["type"] != "tool"), None)
                if nxt is None:
                    continue                                   # a tool nobody uses
                if k + 1 < len(mv) and mv[k + 1]["type"] == "tool":
                    continue
                at = nxt["start"] if nxt["type"] != "cycle" else (*nxt["points"][0], max(self.safe_z, nxt["r"]))
                at = tuple(self.q(v) for v in at)
                if at[2] < self.safe_z - 1e-6:
                    raise PostError(f"move {k}: first move with T{m['tool']} starts at Z{at[2]}, below safe Z{self.safe_z}")
                self.tool(m, at, first)
                self.cur, self.dirty, first, tag = at, False, False, None
                continue
            if m.get("tag") != tag:
                tag = m.get("tag")
                self.put(self.wrap(self.text(f"tag {tag}")))
                if self.is3d and m["type"] != "rapid" and self.smooth != surf_mode(tag):
                    self.smooth = surf_mode(tag)
                    self.smoothing(self.smooth, self.o["tol_" + self.smooth])
            if m["type"] == "cycle":
                if self.cur[2] < self.q(m["r"]) - 1e-9:
                    raise PostError(f"move {k}: drilling starts at Z{self.cur[2]}, below its R plane {m['r']}")
                if self.c["cycles"]:
                    self.cycle(m)
                else:
                    self.expand(m)
                self.cur, self.dirty = (self.q(m["points"][-1][0]), self.q(m["points"][-1][1]), self.cur[2]), False
            elif m["type"] == "arc":
                self.do_arc(m)
            else:
                self.do_line(m)
        self.put(self.wrap(self.text("end")))
        if self.cur[2] < self.safe_z - 1e-9:
            self.rapid((self.cur[0], self.cur[1], self.q(self.safe_z)), {"type": "rapid"})
        self.end()
        return "\n".join(self.out) + "\n"

    def expand(self, m):
        """G81/G83 as plain moves for controls without cycles: rapid over at the height we are at, down to R, peck by Q with full retracts to R, back to that height"""
        z0, clear = self.cur[2], self.c["peck_clear"]
        for x, y in m["points"]:
            go = lambda kind, z: self.do_line({"type": kind, "end": (x, y, z), "feed": m["feed"]})
            go("rapid", z0)
            go("rapid", m["r"])
            d = m["r"]
            while d > m["z"] + 1e-9:
                n = max(m["z"], d - m["q"]) if m["q"] else m["z"]
                if d < m["r"] - 1e-9:
                    go("rapid", min(m["r"], d + clear))
                go("line", n)
                go("rapid", m["r"])
                d = n
            go("rapid", z0)

    def smoothing(self, mode, tol):
        pass

    def dwell(self):
        if self.o["spindle_dwell"]:
            self.put(self.c["dwell"].format(self.o["spindle_dwell"]))


class Iso(Post):
    """Grbl types, LinuxCNC, PathPilot, Mach3/4, FANUC, Haas"""

    def begin(self):
        c, o = self.c, self.o
        if not re.fullmatch(r"G5[4-9](\.[1-3])?", o["wcs"]) or (o["wcs"][1:] and float(o["wcs"][1:]) not in c["g_ok"]):
            raise PostError(f"work offset {o['wcs']} is not available on {self.cid}")
        if c["percent"]:
            n = int(o["program_number"])
            if not 1 <= n < 10 ** c["o_digits"]:
                raise PostError(f"program number must have at most {c['o_digits']} digits")
            self.put("%")
            self.put(f"O{n:0{c['o_digits']}d} ({self.text(o['name'].replace('_', ' '))})")
        if o["tool_change"] not in (None, "pause") or (o["tool_change"] and c["m6"]):
            raise PostError("tool_change='pause' exists only for controls without a tool changer code")
        if not c["m6"] and len(self.used_tools()) > 1 and o["tool_change"] != "pause":
            raise PostError(f"{self.cid} has no tool change: use post_files() for one file per tool, or tool_change='pause' with tools of equal preset length")
        for s in self.header_lines():
            self.comment(s)
        if c["surface"] == "g64_inch":                                        # PathPilot: G64 takes inches only
            self.put("G20")
            self.put(f"G64 P{o['tol_finish'] / 25.4:.5f} Q{o['tol_finish'] / 25.4:.5f}")
        elif c["surface"] == "g64_plain":
            self.put("G64")
        self.put(self.g("G21 G17 G90 G94"))
        if c["ij_code"]:
            self.put(c["ij_code"])
        self.put(self.g("G40 G49 G80") if c["cycles"] else "G40 G49")
        self.put(self.o["wcs"])
        if c["surface"] == "g64":
            self.put(f"G64 P{self.f(o['tol_finish'])} Q{self.f(o['tol_finish'])}")

    def g(self, s):
        return s

    def how(self):
        h = self.o["retract"] or ("machine" if self.c["retract"] else "safe")
        if h not in ("safe", "machine"):
            raise PostError("retract is 'safe' or 'machine'")
        return h

    def retract(self):
        if self.how() == "safe":
            self.put(f"{self.gc(0)} Z{self.f(self.safe_z)}")
        elif self.c["retract"] == "G28":
            self.put("G91 G28 Z0.")
            self.put("G90")
        else:
            self.put(self.c["retract"] or "G53 G0 Z-1")
        self.motion = None

    def gc(self, n):
        return f"G{n:02d}" if self.c["two_digit"] else f"G{n}"

    def mc(self, n):
        return f"M{n:02d}" if self.c["two_digit"] else f"M{n}"

    def stop_spindle(self):
        if self.o["coolant"]:
            self.put(self.mc(9))
        self.put(self.mc(5))

    def tool(self, m, at, first):
        o, c, t = self.o, self.c, m["tool"]
        if not first:
            self.aicc(False)
            self.retract()
            self.stop_spindle()
        elif self.how() == "machine":
            self.retract()
        if c["m6"]:
            self.put(f"T{t} {self.mc(6)}")
            self.put(f"G90 G17 {o['wcs']}")                                    # a restart at a tool change finds its modes set
        else:
            if not first:
                self.comment(f"change to T{t}, same preset length as the tool before, then cycle start")
                self.put("M0")
            self.put(f"T{t}")
        self.put(f"S{int(m['rpm'])} {self.mc(3)}")
        self.dwell()
        if o["coolant"]:
            self.put({"flood": c["flood"], "mist": c["mist"]}[o["coolant"]].replace("M", "M0" if c["two_digit"] else "M"))
        if not c["g43"]:
            self.put(f"{self.gc(0)} Z{self.f(at[2])}")
        self.put(f"{self.gc(0)} X{self.f(at[0])} Y{self.f(at[1])}")
        if c["g43"]:
            self.put(f"G43 H{t:02d} Z{self.f(at[2])}" if c["two_digit"] else f"G43 H{t} Z{self.f(at[2])}")
        self.motion, self.F = "G0", None
        self.aicc(True)

    def aicc(self, on):
        if self.cid == "fanuc" and self.o["aicc"]:
            self.put(f"G05.1 Q{int(on)}")

    def smoothing(self, mode, tol):
        if self.c["surface"] == "g187":
            self.put(f"G187 P{3 if mode == 'finish' else 1} E{self.f(tol)}")

    def words(self, e, force=""):
        return [f"{a}{self.f(e[i])}" for i, a in enumerate("XYZ") if self.dirty or a in force or e[i] != self.cur[i]]

    def emit(self, code, words, feed):
        w = [] if code == self.motion and code not in ("G2", "G3") else [code if not self.c["two_digit"] else f"G{int(code[1:]):02d}"]
        self.motion = code
        w += words
        if feed is not None:
            fs = self.ff(feed)
            if fs != self.F:
                w.append("F" + fs)
                self.F = fs
        self.put(" ".join(w))

    def rapid(self, e, m):
        self.emit("G0", self.words(e), None)

    def line(self, e, m):
        self.emit("G1", self.words(e), m["feed"])

    def arc(self, e, k, cw, sw, m):
        s = self.cur
        self.emit("G2" if cw else "G3", self.words(e, "XY") + [f"I{self.f(k[0] - s[0])}", f"J{self.f(k[1] - s[1])}"], m["feed"])
        self.cur, self.dirty = e, False

    def cycle(self, m):
        x, y = (self.f(v) for v in m["points"][0])
        fs = self.ff(m["feed"])
        q = f" Q{self.f(m['q'])}" if m["q"] else ""
        self.put(f"G98 G{m['code']} X{x} Y{y} Z{self.f(m['z'])} R{self.f(m['r'])}{q} F{fs}")
        for p in m["points"][1:]:
            self.put(f"X{self.f(p[0])} Y{self.f(p[1])}")
        self.put("G80")
        self.motion, self.F = None, fs

    def end(self):
        self.aicc(False)
        if self.is3d and self.c["surface"] == "g187":
            self.put("G187")
        self.stop_spindle()
        self.retract()
        self.put(self.c["end"])
        if self.c["percent"] or self.cid == "mach4":
            self.put("%")

    def run(self):
        t = super().run()
        if self.o["line_numbers"]:
            n, lines = 0, []
            for s in t.splitlines():
                if s in ("%",) or s.startswith(("O", "(")):
                    lines.append(s)
                    continue
                n += 10
                if self.c["n_max"] and n > self.c["n_max"]:
                    n = 10
                lines.append(f"N{n} {s}")
            t = "\n".join(lines) + "\n"
        return t


class Siemens(Post):
    def begin(self):
        if not re.fullmatch(r"G5[4-7]|G5(0[5-9]|[1-9]\d)", self.o["wcs"]):
            raise PostError("SINUMERIK work offsets are G54 to G57 and G505 to G599")
        for s in self.header_lines():
            self.comment(s)
        self.put("G17 G90 G94 G710 G40")
        self.put(self.o["wcs"])
        self.put("G64")

    def tool(self, m, at, first):
        if not first:
            self.stop()
        self.put("G0 G53 Z0 D0")
        self.put(f"T{m['tool']} M6")
        self.put("D1")
        self.put(f"S{int(m['rpm'])} M3")
        if self.o["spindle_dwell"]:
            self.put(f"G4 F{self.o['spindle_dwell']:g}")
        if self.o["coolant"]:
            self.put({"flood": "M8", "mist": "M7"}[self.o["coolant"]])
        self.put(f"G0 X{self.f(at[0])} Y{self.f(at[1])}")
        self.put(f"Z{self.f(at[2])}")
        self.motion, self.F = "G0", None

    def stop(self):
        if self.o["coolant"]:
            self.put("M9")
        self.put("M5")

    def smoothing(self, mode, tol):
        self.put(f"CYCLE832({self.f(tol)},{'_FINISH' if mode == 'finish' else '_ROUGH'},1)")
        self.motion = None

    def emit(self, code, e, extra, feed):
        arc = code in ("G2", "G3")
        w = [code] if arc or code != self.motion else []
        self.motion = code
        w += [f"{a}{self.f(e[i])}" for i, a in enumerate("XYZ") if self.dirty or e[i] != self.cur[i] or (arc and i < 2)] + extra
        if feed is not None and self.ff(feed) != self.F:
            self.F = self.ff(feed)
            w.append("F" + self.F)
        self.put(" ".join(w))

    def rapid(self, e, m):
        self.emit("G0", e, [], None)

    def line(self, e, m):
        self.emit("G1", e, [], m["feed"])

    def arc(self, e, k, cw, sw, m):
        self.emit("G2" if cw else "G3", e, [f"I{self.f(k[0] - self.cur[0])}", f"J{self.f(k[1] - self.cur[1])}"], m["feed"])
        self.cur, self.dirty = e, False

    def cycle(self, m):
        """RTP = the height we are at (retraction plane), RFP + SDIS = R. CYCLE83: VARI 1 = chip removal (full retract), FDPR = Q, no degression"""
        sd = min(self.p.clear_z, 1.0) or 1.0
        rtp, rfp, z = self.f(self.cur[2]), self.f(self.q(m["r"]) - sd), self.f(m["z"])
        self.F = self.ff(m["feed"])
        x, y = m["points"][0]
        self.put(f"G0 X{self.f(x)} Y{self.f(y)}")
        self.put(f"F{self.F}")
        if m["q"]:
            self.put(f"MCALL CYCLE83({rtp},{rfp},{self.f(sd)},{z},,,{self.f(m['q'])},0,0,0,1,1,0,0,0,0,0)")
        else:
            self.put(f"MCALL CYCLE81({rtp},{rfp},{self.f(sd)},{z},,0)")
        for x, y in m["points"]:
            self.put(f"X{self.f(x)} Y{self.f(y)}")
        self.put("MCALL")
        self.motion = None

    def end(self):
        if self.smooth:
            self.put("CYCLE832(0,_OFF,1)")
        self.stop()
        self.put("G0 G53 Z0 D0")
        self.put("M30")


class Klartext(Post):
    def f(self, v, dec=None):
        s = super().f(v, dec)
        return s if s.startswith("-") else "+" + s

    def ff(self, feed):
        return super().ff(feed).lstrip("+")

    def center_grid(self, s, c, di, dj):
        return self.q(c[0] + di), self.q(c[1] + dj)           # CC is absolute

    def text(self, s):
        return super().text(s).replace("+", "")

    def begin(self):
        b = self.stock()
        self.put(f"BEGIN PGM {self.o['name']} MM")
        self.put("BLK FORM 0.1 Z " + " ".join(f"{a}{self.f(v)}" for a, v in zip("XYZ", b[:3])))
        self.put("BLK FORM 0.2 " + " ".join(f"{a}{self.f(v)}" for a, v in zip("XYZ", b[3:])))
        for s in self.header_lines():
            self.comment(s)
        if self.o["preset"] is not None:
            self.put(f"CYCL DEF 247 PRESETTING ~\n     Q339=+{int(self.o['preset'])}                  ;PRESET NUMBER")

    def back(self):
        self.put(f"L X{self.f(self.cur[0])} Y{self.f(self.cur[1])} R0 FMAX M140 MB MAX")

    def tool(self, m, at, first):
        if not first:
            self.back()
            self.stop()
        self.put(f"TOOL CALL {m['tool']} Z S{int(m['rpm'])}")
        self.put(f"L X{self.f(at[0])} Y{self.f(at[1])} R0 FMAX M3")
        if self.o["spindle_dwell"]:
            self.put("CYCL DEF 9.0 DWELL TIME")
            self.put(f"CYCL DEF 9.1 DWELL {self.o['spindle_dwell']:g}")
        cool = {None: "", "flood": " M8", "mist": " M7"}[self.o["coolant"]]
        if cool == " M7":
            raise PostError("no mist coolant code in the TNC 640 M function list")
        self.put(f"L Z{self.f(at[2])} R0 FMAX{cool}")
        self.F, self.center = None, None

    def stop(self):
        if self.o["coolant"]:
            self.put("M9")
        self.put("M5")

    def smoothing(self, mode, tol):
        self.put("CYCL DEF 32.0 TOLERANCE")
        self.put(f"CYCL DEF 32.1 T{tol:g}")
        self.put(f"CYCL DEF 32.2 HSC-MODE:{0 if mode == 'finish' else 1}")

    def feed(self, m):
        fs = self.ff(m["feed"])
        if fs == self.F:
            return ""
        self.F = fs
        return " F" + fs

    def xyz(self, e):
        return " ".join(f"{a}{self.f(e[i])}" for i, a in enumerate("XYZ") if self.dirty or e[i] != self.cur[i])

    def rapid(self, e, m):
        self.put(f"L {self.xyz(e)} R0 FMAX")

    def line(self, e, m):
        self.put(f"L {self.xyz(e)}{self.feed(m)}")

    def arc(self, e, k, cw, sw, m):
        dr = "DR-" if cw else "DR+"
        if k != self.center:
            self.put(f"CC X{self.f(k[0])} Y{self.f(k[1])}")
            self.center = k
        if e[2] == self.cur[2]:
            self.put(f"C X{self.f(e[0])} Y{self.f(e[1])} {dr}{self.feed(m)}")
            self.cur, self.dirty = e, False
            return
        ipa = round(math.degrees(-sw if cw else sw), 4)                       # helix: the end point is start angle + IPA on the start radius
        iz = self.q(e[2] - self.cur[2])
        self.put(f"CP IPA{self.f(ipa)} IZ{self.f(iz)} {dr}{self.feed(m)}")
        a = math.atan2(self.cur[1] - k[1], self.cur[0] - k[0]) + math.radians(ipa)
        r = math.dist(self.cur[:2], k)
        self.cur, self.dirty = (k[0] + r * math.cos(a), k[1] + r * math.sin(a), e[2]), True

    def cycle(self, m):
        """Q203 (surface) + Q200 (set-up clearance) = R; Q203 + Q204 = the height we are at"""
        sd = min(self.p.clear_z, 1.0) or 1.0
        surf = self.q(m["r"]) - sd
        depth, feed, up = self.q(m["z"] - surf), self.q(round(m["feed"], 1)), self.q(self.cur[2] - surf)
        if depth >= 0:
            raise PostError("drilling depth must be negative: R minus the clearance lies below Z")
        if m["q"]:
            rows = [("Q200", sd, "SET-UP CLEARANCE"), ("Q201", depth, "DEPTH"), ("Q206", feed, "FEED RATE FOR PLNGNG"), ("Q202", m["q"], "PLUNGING DEPTH"),
                    ("Q203", surf, "SURFACE COORDINATE"), ("Q204", up, "2ND SET-UP CLEARANCE"), ("Q212", 0, "DECREMENT"), ("Q205", 0, "MIN. PLUNGING DEPTH"),
                    ("Q258", self.c["peck_clear"], "UPPER ADV STOP DIST"), ("Q259", self.c["peck_clear"], "LOWER ADV STOP DIST"), ("Q257", 0, "DEPTH FOR CHIP BRKNG"),
                    ("Q256", 0.2, "DIST FOR CHIP BRKNG"), ("Q211", 0, "DWELL TIME AT DEPTH"), ("Q379", 0, "STARTING POINT"), ("Q253", 750, "F PRE-POSITIONING"),
                    ("Q208", 99999, "RETRACTION FEED RATE"), ("Q395", 0, "DEPTH REFERENCE"), ("Q373", 0, "FEED AFTER REMOVAL")]
            head = "CYCL DEF 205 UNIVERSAL PECKING"
        else:                                                                 # Q202 larger than depth + clearance: one cut
            rows = [("Q200", sd, "SET-UP CLEARANCE"), ("Q201", depth, "DEPTH"), ("Q206", feed, "FEED RATE FOR PLNGNG"),
                    ("Q202", self.q(2 * (sd - depth)), "PLUNGING DEPTH"), ("Q210", 0, "DWELL TIME AT TOP"), ("Q203", surf, "SURFACE COORDINATE"),
                    ("Q204", up, "2ND SET-UP CLEARANCE"), ("Q211", 0, "DWELL TIME AT DEPTH"), ("Q395", 0, "DEPTH REFERENCE")]
            head = "CYCL DEF 200 DRILLING"
        self.put(" ~\n".join([head] + [f"     {n}={self.f(v):<20s};{t}" for n, v, t in rows]))
        for x, y in m["points"]:
            self.put(f"L X{self.f(x)} Y{self.f(y)} R0 FMAX M99")

    def end(self):
        if self.smooth:
            self.put("CYCL DEF 32.0 TOLERANCE")
            self.put("CYCL DEF 32.1")
        self.back()
        self.stop()
        self.put("M30")
        self.put(f"END PGM {self.o['name']} MM")

    def run(self):
        super().run()
        return "\n".join(f"{n} {s}" for n, s in enumerate(self.out)) + "\n"


class Marlin(Post):
    ext_note = ("NEEDS in Configuration_adv.h - ARC_SUPPORT, SPINDLE_FEATURE, CUTTER_POWER_UNIT RPM. The default unit is PWM 0 to 255 and would misread S.",
                "ZERO X Y Z on the work before starting. Rapids run at the F written on each G0 line.")

    def begin(self):
        if len(self.used_tools()) > 1 and self.o["tool_change"] != "pause":
            raise PostError("marlin has no tool change: use post_files() for one file per tool, or tool_change='pause' with tools of equal preset length")
        if self.o["retract"] not in (None, "safe"):
            raise PostError("marlin: only retract='safe', G28 would home the machine")
        for s in self.header_lines():
            self.comment(s)
        self.put("G90")

    def tool(self, m, at, first):
        rf = f"F{self.ff(self.o['rapid_feed'])}"
        if not first:
            self.stop()
            self.put(f"M0 Change to T{m['tool']}")
        self.put(f"; USE T{m['tool']}")
        self.put(f"G0 Z{self.f(at[2])} {rf}")
        self.put(f"M3 S{int(m['rpm'])}")
        if self.o["spindle_dwell"]:
            self.put(f"G4 S{self.o['spindle_dwell']:g}")
        if self.o["coolant"]:
            self.put({"flood": "M8", "mist": "M7"}[self.o["coolant"]])
        self.put(f"G0 X{self.f(at[0])} Y{self.f(at[1])} {rf}")
        self.F = self.o["rapid_feed"]

    def stop(self):
        if self.o["coolant"]:
            self.put("M9")
        self.put("M5")

    def emit(self, code, e, extra, feed):
        arc = code in ("G2", "G3")
        w = [code] + [f"{a}{self.f(e[i])}" for i, a in enumerate("XYZ") if self.dirty or e[i] != self.cur[i] or (arc and i < 2)] + extra
        fs = self.ff(feed)
        if fs != self.F:
            w.append("F" + fs)
            self.F = fs
        self.put(" ".join(w))

    def rapid(self, e, m):
        self.emit("G0", e, [], self.o["rapid_feed"])

    def line(self, e, m):
        self.emit("G1", e, [], m["feed"])

    def arc(self, e, k, cw, sw, m):
        self.emit("G2" if cw else "G3", e, [f"I{self.f(k[0] - self.cur[0])}", f"J{self.f(k[1] - self.cur[1])}"], m["feed"])
        self.cur, self.dirty = e, False

    def end(self):
        self.stop()


WRITERS = {"rs274": Iso, "fanuc": Iso, "siemens": Siemens, "klartext": Klartext, "marlin": Marlin}


def post_ex(prog, controller, **opts):
    """(text, stats): stats = dropped_moves (shorter than the number grid), arcs, arcs_as_lines, arcs_split, max_arc_mismatch"""
    cid = resolve(controller)
    w = WRITERS[CONTROLLERS[cid]["family"]](prog, cid, **opts)
    return w.run(), w.stats


def post(prog, controller, **opts):
    """text of `prog` for `controller` (see CONTROLLERS, DEFAULTS). Raises PostError for anything the control would refuse or misread; a control without tool
    change raises for several tools unless tool_change='pause': use post_files() there."""
    return post_ex(prog, controller, **opts)[0]


def split_tools(prog):
    """one Program per tool change, in order; each starts at safe Z where the previous one ended"""
    from ..cam import Program
    runs, pos = [], (0.0, 0.0, prog.safe_z)
    for m in prog.moves:
        if m["type"] == "tool":
            q = Program(prog.safe_z, prog.clear_z)
            q.tools, q.pos = {m["tool"]: prog.tools[m["tool"]]}, pos
            runs.append(q)
        elif not runs:
            raise PostError("motion before the first tool")
        runs[-1].moves.append(m)
        if m["type"] == "cycle":
            pos = (*m["points"][-1], pos[2])
        elif m["type"] != "tool":
            pos = m["end"]
        runs[-1].pos = pos
    return [q for q in runs if len(q.moves) > 1]


def post_files(prog, controller, **opts):
    """{file name: text}: one file per tool change on controls without one, else one file"""
    cid = resolve(controller)
    cfg, name = CONTROLLERS[cid]["cfg"], opts.get("name", DEFAULTS["name"])
    if cfg["m6"] or opts.get("tool_change") == "pause":
        return {name + cfg["ext"]: post(prog, cid, **opts)}
    runs = split_tools(prog)
    out = {}
    for k, q in enumerate(runs, 1):
        t = next(iter(q.tools))
        out[f"{name}_{k}_T{t}{cfg['ext']}"] = post(q, cid, **{**opts, "title": f"{opts.get('title', DEFAULTS['title'])}, file {k} of {len(runs)}, tool T{t}"})
    return out
