"""Red team for the 3-axis chain: damages posted files, random moves, random parts. Simulation only, nothing here ran on a machine.

    PYTHONPATH=. python tools/fuzz_cam3d.py damage --n 500 --seed 0 [--cid haas]     damaged files: harmful ones that pass = ESCAPE; good ones that fail = FALSE ALARM
    PYTHONPATH=. python tools/fuzz_cam3d.py sweep --n 300 --seed 0                   cam_sim3d against a point-sampled replay
    PYTHONPATH=. python tools/fuzz_cam3d.py plan --n 60 --seed 0 [--what rough]      random parts and tools through cam3d.plan, post and judge
    PYTHONPATH=. python tools/fuzz_cam3d.py auto --n 25 --seed 3                     random parts through cam3d_auto.solve; every "impossible" is tested again here
    PYTHONPATH=. python tools/fuzz_cam3d.py engage --n 100 --seed 0 [--kinds ball]   roughing alone: engagement between the planner's heights, descents into stock

The truth is made here and shares nothing with the library: `Control` reads the text as the control would (a code it does not know is a hazard, a mode nobody
set is a hazard), `stamp` replays samples 0.1 mm apart on a 0.1 mm grid. "Harmful" needs more than the judge's stated tolerance, so that a verdict on the edge
counts neither way. Damage is one edit of one line (or one line lost, doubled, swapped), which is how a writer bug or a torn file looks."""
from __future__ import annotations

import argparse
import collections
import math
import os
import re
import sys
import tempfile

if "numba" not in sys.modules:                                      # it must not change under a numba that runs already
    os.environ.setdefault("NUMBA_NUM_THREADS", "1")
import numba as nb  # noqa: E402
import numpy as np  # noqa: E402

from phlasma.cad import cam3d as M, cam_posts as P, cam_sim3d as S  # noqa: E402
from phlasma.cad.cam3d_core import Tool3, grid_for  # noqa: E402

HIGH = 200.0                                                        # stands for "machine zero / tool change height"
GPX, DS = 0.1, 0.1


# ---------------------------------------------------------------- the control, as its manual describes it (one class for all dialects, strict)

class Control:
    """text -> moves (kind, a, b, centre, cw, feed, rpm, spin, tool, line) and hazards [(line, why)]; stops at the first block the control would refuse"""
    OK_G = {0, 1, 2, 3, 4, 17, 21, 40, 49, 53, 54, 64, 80, 90, 94, 98, 91.1, 43, 28, 91, 710, 187}

    def __init__(self, text, cid):
        self.fam, self.cid = P.CONTROLLERS[cid]["family"], cid
        self.m6 = P.CONTROLLERS[cid]["cfg"]["m6"]
        self.p, self.moves, self.hz, self.alarm = [None, None, None], [], [], None
        self.home = False                                           # Z unknown but at the top of the travel
        self.feed = self.rpm = self.spin = self.tool = self.mo = self.cc = self.pick = None
        self.h = None
        self.set = dict(unit=None, plane=None, abs=None, fm=None) if self.fam != "klartext" and self.fam != "marlin" else dict(unit=1, plane=17, abs=None, fm=94)
        if self.fam == "klartext":
            self.set["abs"] = 90
        self.scale, self.wcs, self.ended = 1.0, None, False
        for self.ln, raw in enumerate(text.splitlines(), 1):
            try:
                (self.klar if self.fam == "klartext" else self.iso)(raw)
            except (ValueError, IndexError, TypeError) as e:
                self.alarm = (self.ln, str(e))
            if self.alarm or self.ended:
                break

    def bad(self, why):
        self.hz.append((self.ln, why))

    def go(self, kind, ax, c=None, cw=None, turn=None):
        b = list(self.p)
        for i, v in ax.items():
            b[i] = v
        if None in self.set.values():
            self.bad("mode not set: " + ",".join(k for k, v in self.set.items() if v is None))
            self.set = {k: v or {"unit": 1, "plane": 17, "abs": 90, "fm": 94}[k] for k, v in self.set.items()}
        if kind != "rapid" and None in self.p:
            self.bad("cut from an unknown place")
        if b[2] is None and not self.home and (0 in ax or 1 in ax):
            self.bad("travel in XY at an unknown height")
        za = HIGH if self.p[2] is None else self.p[2]
        a = (self.p[0], self.p[1], za)
        e = (b[0], b[1], HIGH if b[2] is None else b[2])
        if None in a[:2] and None not in e[:2]:                     # from anywhere: a long line in
            if e[2] < HIGH:
                self.moves.append(dict(kind=kind, blind=True, a=(e[0], e[1], e[2]), b=e, feed=self.feed, rpm=self.rpm, spin=self.spin, tool=self.tool, line=self.ln))
            a = (e[0], e[1], a[2])
        if None not in e[:2] and (a != e or kind == "arc"):
            self.moves.append(dict(kind=kind, a=a, b=e, c=c, cw=cw, turn=turn, feed=self.feed, rpm=self.rpm, spin=self.spin, tool=self.tool, line=self.ln))
        if 2 in ax:
            self.home = False
        self.p = b

    def up(self):
        if None not in self.p:
            self.moves.append(dict(kind="rapid", a=tuple(self.p), b=(self.p[0], self.p[1], HIGH), feed=None, rpm=self.rpm, spin=self.spin, tool=self.tool, line=self.ln))
        self.p[2], self.home = None, True

    def change(self, t):
        if t is None:
            raise ValueError("no tool")
        if self.p[2] is not None:
            self.moves.append(dict(kind="change", a=(self.p[0] or 0, self.p[1] or 0, self.p[2]), tool=t, line=self.ln))
        self.tool, self.h = t, None
        if self.m6:
            self.p, self.spin, self.home = [None, None, None], None, True
        else:
            self.p = [None, None, None]

    def iso(self, raw):
        fam = self.fam
        if fam in ("rs274", "fanuc"):
            s = re.sub(r"\([^()]*\)", "", raw)
            if "(" in s:
                s = s[:s.index("(")]                                # Grbl drops the rest of the line; others alarm: same effect or safer
            s = s.partition(";")[0]
        else:
            s = raw.partition(";")[0]
            m = re.match(r" USE T(\d+)", raw.partition(";")[2])
            if m and fam == "marlin":
                self.change(int(m[1]))
        s = s.strip().upper()
        if not s or s == "%" or (fam == "fanuc" and s[0] == "O"):
            return
        if fam == "siemens" and s.startswith("CYCLE832"):
            return
        ws, rest = re.findall(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))", s), re.sub(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))", "", s).strip()
        if rest:
            raise ValueError(f"cannot read {rest}")
        g, mm, w = [float(v) for a, v in ws if a == "G"], [int(float(v)) for a, v in ws if a == "M"], {}
        for a, v in ws:
            if a not in "GM":
                if a in w:
                    raise ValueError("word twice")
                w[a] = float(v) * (0.001 if fam == "fanuc" and "." not in v and a in "XYZIJKR" else 1)
        for v in g:
            if v in (20, 70):
                self.set["unit"], self.scale = 1, 25.4
            elif v in (21, 710):
                self.set["unit"], self.scale = 1, 1.0
            elif v in (17, 18, 19):
                self.set["plane"] = v
            elif v in (90, 91):
                self.set["abs"] = v
            elif v in (93, 94, 95):
                self.set["fm"] = v
            elif 54 <= v < 60:
                if self.wcs not in (None, v) or v != 54:
                    self.bad("another work offset")
                self.wcs = v
            elif v not in self.OK_G:
                self.bad(f"G{v:g} does something else")
        k = self.scale
        if 64 in g:
            return
        if "F" in w and 4 not in g:
            self.feed = w["F"] * k
        if "S" in w and 4 not in g:
            self.rpm = w["S"]
        if "T" in w:
            self.pick = int(w["T"])
            if not self.m6:
                self.change(self.pick)
        for v in mm:
            if v == 6:
                self.change(self.pick)
            elif v in (3, 4):
                self.spin = "cw" if v == 3 else "ccw"
            elif v == 5:
                self.spin = None
            elif v in (2, 30):
                self.ended = True
            elif v not in (0, 1, 7, 8, 9, 400, 117):
                self.bad(f"M{v} does something else")
        if 43 in g:
            self.h = w.get("H", -1)
            if self.h != self.tool:
                self.bad("length of another tool")
        if "D" in w and fam == "siemens":
            self.h = self.tool if w["D"] == 1 else None
        for v in g:
            if v in (0, 1, 2, 3):
                self.mo = int(v)
            if v == 80:
                self.mo = None
        if 4 in g or 187 in g:
            return
        ax = {i: w[a] * k for i, a in enumerate("XYZ") if a in w}
        if 28 in g or 53 in g:
            if set(ax) != {2} or (28 in g and self.set["abs"] != 91) or (53 in g and not -1.0 <= ax[2] <= 0.0):
                self.bad("machine-frame move that is not a retract to the top")
                return
            self.up()
            return
        ij = "I" in w or "J" in w
        if not ax and not ij:
            return
        if self.set["abs"] == 91:
            ax = {i: v + (self.p[i] or 0) for i, v in ax.items()}
        if fam == "marlin" and not any(v in (0, 1, 2, 3) for v in g):
            raise ValueError("no command")
        if self.mo is None:
            raise ValueError("no motion mode")
        if 2 in ax and self.m6 and fam != "marlin" and self.h is None and self.tool is not None:
            self.bad("no tool length")
        if self.mo in (2, 3):
            if not ij:
                raise ValueError("arc without centre")
            if self.set["plane"] != 17:
                self.bad("arc in another plane")
            if None in self.p:
                raise ValueError("arc from nowhere")
            c = (self.p[0] + w.get("I", 0) * k, self.p[1] + w.get("J", 0) * k)
            self.arc(ax, c, self.mo == 2)
        else:
            self.go("rapid" if self.mo == 0 else "line", ax)

    def arc(self, ax, c, cw, turn=None):
        e = [ax.get(i, self.p[i]) for i in (0, 1)]
        r0, r1 = math.dist(self.p[:2], c), math.dist(e, c)
        if abs(r0 - r1) > 0.005 and abs(r0 - r1) > 0.001 * r0 or r0 < 1e-9:
            raise ValueError("arc radius error")
        self.go("arc", ax, c, cw, turn)

    def klar(self, raw):
        s = raw.partition(";")[0].split()
        if not s:
            return
        if int(s[0]) != self.ln - 1:
            raise ValueError("block number")
        s = s[1:]
        if not s or s[0] in ("BEGIN", "END", "BLK", "CYCL"):
            if s and s[0] == "BEGIN" and s[-1] != "MM":
                self.bad("not mm")
            return
        if s[0] == "TOOL":
            self.change(int(s[2]))
            self.h = self.tool
            self.rpm = None
            for x in s[4:]:
                if x[0] == "S":
                    self.rpm = float(x[1:])
            return
        ax, inc, fmax, dr, ipa, m = {}, {}, False, None, None, []
        for x in s[1 if s[0] in ("L", "C", "CC", "CP") else 0:]:
            n = re.fullmatch(r"(I?)([XYZ])([-+]?[\d.]+)", x)
            if n:
                (inc if n[1] else ax)["XYZ".index(n[2])] = float(n[3])
            elif x == "FMAX":
                fmax = True
            elif x[0] == "F":
                self.feed = float(x[1:])
            elif x[:3] == "IPA":
                ipa = float(x[3:])
            elif x in ("DR+", "DR-"):
                dr = x[2]
            elif x[0] == "M" and x[1:].isdigit():
                m.append(int(x[1:]))
            elif x not in ("R0", "MB", "MAX"):
                raise ValueError("cannot read " + x)
        for v in m:
            if v in (3, 4):
                self.spin = "cw" if v == 3 else "ccw"
            elif v == 5:
                self.spin = None
            elif v in (2, 30):
                self.ended = True
            elif v not in (0, 1, 8, 9, 140):
                self.bad(f"M{v}")
        if 140 in m:
            if ax:
                self.go("rapid" if fmax else "line", ax)
            self.up()
        elif s[0] == "CC":
            self.cc = (ax.get(0, self.p[0]), ax.get(1, self.p[1]))
        elif s[0] == "L" and (ax or inc):
            self.go("rapid" if fmax else "line", {**ax, **{i: self.p[i] + v for i, v in inc.items()}})
        elif s[0] == "C":
            self.arc(ax, self.cc, dr == "-")
        elif s[0] == "CP":
            r, a = math.dist(self.p[:2], self.cc), math.atan2(self.p[1] - self.cc[1], self.p[0] - self.cc[0]) + math.radians(ipa)
            self.go("arc", {0: self.cc[0] + r * math.cos(a), 1: self.cc[1] + r * math.sin(a), 2: self.p[2] + inc.get(2, 0)}, self.cc, dr == "-", abs(math.radians(ipa)))


# ---------------------------------------------------------------- point-sampled replay

@nb.njit(cache=True)
def _stamp(Q, r, rc, body, H, T, x0, y0, px, out, rim=0.05):
    """out per sample: depth of material taken more than `rim` inside the rim, deepest height difference there, shank / holder overlap"""
    ny, nx = H.shape
    high = max(H.max(), T.max())
    for n in range(Q.shape[0]):
        x, y, z = Q[n]
        R = r
        for b in range(body.shape[0]):
            if z + body[b, 0] < high:
                R = max(R, body[b, 1])
        for j in range(max(0, int((y - R - y0) / px)), min(ny, int((y + R - y0) / px) + 1)):
            for i in range(max(0, int((x - R - x0) / px)), min(nx, int((x + R - x0) / px) + 1)):
                d = math.hypot(x0 + (i + 0.5) * px - x, y0 + (j + 0.5) * px - y)
                top = max(H[j, i], T[j, i])
                for b in range(body.shape[0]):
                    if d < body[b, 1] - rim and top > z + body[b, 0]:
                        out[n, 1] = max(out[n, 1], top - z - body[b, 0])
                if d <= r:
                    q = max(0.0, d - r + rc)
                    h = z + rc - math.sqrt(max(0.0, rc * rc - q * q))
                    if h < H[j, i]:
                        if d < r - rim:
                            out[n, 0] = max(out[n, 0], H[j, i] - h)
                        H[j, i] = h


def sample(m, ds=DS):
    a, b = np.array(m["a"], float), np.array(m["b"], float)
    if m["kind"] != "arc":
        return a + (b - a) * np.linspace(0, 1, max(1, math.ceil(math.dist(a, b) / ds)) + 1)[:, None]
    c, s = np.array(m["c"]), -1 if m["cw"] else 1
    a0, a1 = math.atan2(*(a[:2] - c)[::-1]), math.atan2(*(b[:2] - c)[::-1])
    w = m.get("turn") or (s * (a1 - a0)) % (2 * math.pi)
    w = 2 * math.pi if math.dist(a[:2], b[:2]) < 1e-9 else w
    r0, r1 = math.dist(a[:2], c), math.dist(b[:2], c)
    t = np.linspace(0, 1, max(2, math.ceil(math.hypot(w * max(r0, r1), b[2] - a[2]) / ds)) + 1)
    r = r0 + (r1 - r0) * t
    return np.stack([c[0] + r * np.cos(a0 + s * w * t), c[1] + r * np.sin(a0 + s * w * t), a[2] + (b[2] - a[2]) * t], 1)


def replay(moves, tools, box, f=None, fixtures=(), px=GPX, feed_of=None, rpm_of=None, lim=None):
    """-> (stock, {why: worst}) ; feed_of(line), rpm_of(line): what the undamaged file has there"""
    x0, y0, nx, ny = grid_for((box[0], box[1], box[3], box[4]), px)
    X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * px, y0 + (np.arange(ny) + 0.5) * px)
    H, T = np.full((ny, nx), float(box[5])), f(X, Y) if f else np.full((ny, nx), -1e9)
    why = collections.defaultdict(float)
    for m in moves:
        t = tools.get(m["tool"])
        if m["kind"] == "change":
            if m["a"][2] < box[5]:
                why["tool change in the work"] = box[5] - m["a"][2]
            continue
        if t is None:
            why["no such tool"] = 9
            continue
        if m.get("blind"):
            if m["b"][2] < max([box[5]] + [b[5] for b in fixtures]) + 0.0:
                why["comes in low from anywhere"] = 1
            continue
        lo = min(m["a"][2], m["b"][2])
        Q = sample(m)
        for bx in fixtures:
            for z0, r in [(0.0, t.r)] + [(z, r) for z, r, _ in t.body()]:
                d = np.hypot(np.maximum(np.maximum(bx[0] - Q[:, 0], Q[:, 0] - bx[3]), 0), np.maximum(np.maximum(bx[1] - Q[:, 1], Q[:, 1] - bx[4]), 0))
                hit = (d < r - 0.05) & (Q[:, 2] + z0 < bx[5] - 0.05)
                if hit.any():
                    why["fixture"] = max(why["fixture"], float((bx[5] - Q[hit, 2] - z0).max()))
        if lo > box[5]:
            continue
        Q, out = Q[Q[:, 2] <= box[5] + 0.01] if m["kind"] != "arc" else Q, None
        out = np.zeros((len(Q), 2))
        _stamp(Q, t.r, t.corner_r, np.array([[z, r] for z, r, n in t.body() if r > t.r + 1e-9 or n == "holder"], float).reshape(-1, 2), H, T, x0, y0, px, out)
        bite = float(out[:, 0].max(initial=0))
        if out[:, 1].max(initial=0) > 0.05:
            why["shank or holder"] = max(why["shank or holder"], float(out[:, 1].max()))
        if bite > 0.05:
            if m["kind"] == "rapid":
                why["rapid in material"] = max(why["rapid in material"], bite)
            if m["spin"] != "cw" or not m["rpm"]:
                why["spindle"] = 1
            if m["kind"] != "rapid" and feed_of and m["feed"] and m["feed"] > 1.5 * feed_of(m["line"]):
                why["feed"] = max(why["feed"], m["feed"] / feed_of(m["line"]))
            if rpm_of and m["rpm"] and not 0.6 < m["rpm"] / rpm_of(m["line"]) < 1.6:
                why["rpm"] = m["rpm"] / rpm_of(m["line"])
    for m in moves:
        for e in sample(m, 0.5) if lim and m["kind"] == "arc" else [m["b"]] if lim and "b" in m and m["b"][2] < HIGH else []:
            over = max(lim[0] - e[0], lim[1] - e[1], lim[2] - e[2], e[0] - lim[3], e[1] - lim[4], e[2] - lim[5])
            if over > 0.01:
                why["travel limit"] = max(why["travel limit"], over)
    last = [m for m in moves if "b" in m]
    if last and last[-1]["b"][2] < box[5]:
        why["ends in the work"] = 1
    if f:
        def shifted(tol, sg):
            """the target moved by tol along its normal, in (-1) or out (+1): min / max over a sphere"""
            out = T + sg * tol
            for rr in (0.35, 0.7, 0.9, 1.0):
                for a in np.arange(12) * math.pi / 6:
                    v = f(X + tol * rr * math.cos(a), Y + tol * rr * math.sin(a)) + sg * tol * math.sqrt(1 - rr * rr)
                    out = np.minimum(out, v) if sg < 0 else np.maximum(out, v)
            return np.maximum(out, box[2])
        low, high = shifted(0.05, -1) - H, H - shifted(0.1, 1)
        if (low > 0).sum() * px * px > 0.04:
            why["gouge"] = float(low.max()) + 0.05
        if (high > 0).sum() * px * px > 0.04:
            why["left"] = float(high.max()) + 0.1
    return H, dict(why)


# ---------------------------------------------------------------- parts

def _solid(f, half, n, base):
    """watertight mesh of z = f over a rectangle, down to base"""
    import trimesh
    nx, ny = n
    X, Y = np.meshgrid(np.linspace(-half[0], half[0], nx), np.linspace(-half[1], half[1], ny))
    V = np.stack([X, Y, f(X, Y)], -1).reshape(-1, 3)
    W = V * [1, 1, 0] + [0, 0, base]
    i = np.arange(nx * ny).reshape(ny, nx)
    a, b, c, d = (q.ravel() for q in (i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]))
    top = np.r_[np.c_[a, b, c], np.c_[a, c, d]]
    N = nx * ny
    rim = np.r_[i[0, :-1], i[:-1, -1], i[-1, :0:-1], i[:0:-1, 0]]
    nxt = np.roll(rim, -1)
    wall = np.r_[np.c_[rim, rim + N, nxt + N], np.c_[rim, nxt + N, nxt]]
    return trimesh.Trimesh(np.r_[V, W], np.r_[top, top[:, ::-1] + N, wall], process=False)


def smooth_part(g, half, depth, base):
    """random waves, steepest about 60 deg, top at 0"""
    k = g.normal(0, 1, (6, 2))
    k *= g.uniform(0.15, 0.6, (6, 1)) / np.linalg.norm(k, axis=1)[:, None]
    am, ph = g.uniform(0.3, 1.0, 6), g.uniform(0, 6.28, 6)
    raw = lambda x, y: sum(a * np.sin(u[0] * x + u[1] * y + p) for a, u, p in zip(am, k, ph))
    n = [int(4 * h / 0.5) + 1 for h in half]
    X, Y = np.meshgrid(np.linspace(-half[0], half[0], n[0]), np.linspace(-half[1], half[1], n[1]))
    Z = raw(X, Y)
    lo, hi = Z.min(), Z.max()
    Z = (Z - hi) / max(hi - lo, 1e-9) * depth
    from scipy.interpolate import RegularGridInterpolator
    F = RegularGridInterpolator((Y[:, 0], X[0]), Z, bounds_error=False, fill_value=None)
    g_ = lambda x, y: F((np.clip(y, -half[1], half[1]), np.clip(x, -half[0], half[0])))
    return {"mesh": _solid(lambda x, y: g_(x, y), half, n, base), "f": g_, "half": half}


def block_part(g, half, depth, base):
    """bosses, pockets, islands and thin walls with vertical sides: a stack of prisms, off the pixel grid"""
    import trimesh
    from shapely.geometry import Point, box
    from shapely import affinity, contains_xy
    plate = -g.uniform(0.4, 1.0) * depth
    shapes = []                                                     # (polygon, top): later ones win
    kind = g.choice(["boss", "pocket", "wall", "mixed"])
    lim = min(half)
    rnd = lambda s: s.buffer(-0.12 * lim).buffer(0.12 * lim) if g.random() < 0.5 and not s.buffer(-0.12 * lim).is_empty else s
    full = box(-half[0], -half[1], half[0], half[1])
    if kind in ("pocket", "mixed"):
        shapes.append((full, 0.0))
        s = rnd(affinity.rotate(box(-g.uniform(0.4, 0.8) * half[0], -g.uniform(0.4, 0.8) * half[1], g.uniform(0.4, 0.8) * half[0], g.uniform(0.4, 0.8) * half[1]), g.uniform(-15, 15)))
        shapes.append((s, plate))
        if g.random() < 0.6:
            shapes.append((Point(*(g.uniform(-0.2, 0.2, 2) * lim)).buffer(g.uniform(0.08, 0.25) * lim), g.uniform(0.0, 0.8) * plate))
    else:
        shapes.append((full, plate))
    if kind in ("boss", "mixed"):
        for _ in range(int(g.integers(1, 4))):
            c = g.uniform(-0.6, 0.6, 2) * half
            shapes.append((Point(*c).buffer(g.uniform(0.1, 0.35) * lim) if g.random() < 0.5 else
                           rnd(affinity.rotate(box(*(c - g.uniform(0.1, 0.4, 2) * lim), *(c + g.uniform(0.1, 0.4, 2) * lim)), g.uniform(0, 90))), g.uniform(0, 0.7) * plate))
    if kind == "wall":
        w = g.uniform(0.3, 1.5)
        shapes.append((affinity.rotate(box(-0.7 * half[0], -w / 2, 0.7 * half[0], w / 2), g.uniform(0, 180)).intersection(full), 0.0))
    shapes = [(s.simplify(0.003).intersection(full), z) for s, z in shapes]
    tops = max(z for _, z in shapes)
    shapes = [(s, z - tops) for s, z in shapes]
    left, solid = full, []
    for s, z in shapes[::-1]:
        p = s.intersection(left)
        left = left.difference(s)
        for q in getattr(p, "geoms", [p]):
            if q.geom_type == "Polygon" and q.area > 1e-3:
                e = trimesh.creation.extrude_polygon(q, z - base)
                e.apply_translation([0, 0, base])
                solid.append(e)

    def f(x, y):
        z = np.full(np.broadcast(x, y).shape, base, float)
        for s, h in shapes:
            z[contains_xy(s, np.clip(x, -half[0], half[0]), np.clip(y, -half[1], half[1]))] = h
        return z
    return {"mesh": trimesh.boolean.union(solid, engine="manifold"), "f": f, "half": half, "kind": str(kind)}


def job_for(part, tools, ops, path, **kw):
    part["mesh"].export(path)
    return {"mesh": path, "stock": {"margin_mm": 0.0, "top_mm": kw.pop("top", 0.5)}, "tools": tools, "ops": ops, "sim": {"px_mm": kw.pop("px", 0.1)}, **kw}


# ---------------------------------------------------------------- cam_sim3d against samples

def random_tool(g, tid=1):
    d = float(g.choice([1.0, 2.0, 3.0, 6.0, 9.7]))
    kind = str(g.choice(["flat", "ball", "bull"]))
    fl = float(g.uniform(1.0, 8.0))
    hold = [[fl + float(g.uniform(0, 3)), 60.0, d + float(g.uniform(1, 12))]] if g.random() < 0.7 else []
    return Tool3(tid, d, 2, kind, corner_r=float(g.uniform(0.05, 0.45)) * d if kind == "bull" else 0.0, flute_len=fl, shank_d=d * float(g.choice([0.7, 1.0, 1.5])), holder=hold)


def random_moves(g, n, half, r):
    """lines, rapids, plunges, level arcs, helices over or under the top of a block whose top is 0"""
    p, out = (float(g.uniform(-half, half)), float(g.uniform(-half, half)), 3.0), []
    pt = lambda: (float(g.uniform(-half - r, half + r)), float(g.uniform(-half - r, half + r)))
    for _ in range(n):
        u, z = g.random(), float(g.uniform(-5, 1.5))
        m = {"type": "line", "start": p, "feed": 300.0, "rpm": 9000.0, "tool": 1, "line": len(out) + 1}
        if u < 0.35:
            m["end"] = (*pt(), z if g.random() < 0.6 else p[2])
        elif u < 0.5:
            m["end"] = (p[0], p[1], z)
        elif u < 0.65:
            m["end"], m["type"] = (*pt(), float(g.uniform(-2, 3))), "rapid"
        else:
            a, rr = g.uniform(0, 6.28), float(g.choice([0.3, 1.0, 4.0, 15.0])) * float(g.uniform(0.7, 1.3))
            c = (p[0] + rr * math.cos(a), p[1] + rr * math.sin(a))
            b = a + math.pi + g.uniform(0, 6.28) if g.random() < 0.8 else a + math.pi
            m.update(type="arc", center=c, cw=bool(g.random() < 0.5), end=(c[0] + rr * math.cos(b), c[1] + rr * math.sin(b), p[2] if g.random() < 0.5 else z))
            if b == a + math.pi:
                m["end"] = (p[0], p[1], m["end"][2])
        p = m["end"]
        out.append(m)
    return out


def run_sweep(n, seed, log=print):
    """-> (Counter, worst): stock heights of cam_sim3d held between two sampled replays with the cutter 3 um thinner and thicker; rapids, shank and holder hits
    that the samples see clearly must be events, and events must be visible to samples without any margin"""
    g, tally, worst = np.random.default_rng(seed), collections.Counter(), {"over": 0.0, "under": 0.0}
    for k in range(n):
        t, px, half = random_tool(g), float(g.choice([0.1, 0.17, 0.25])), float(g.uniform(3, 8))
        mv, box = random_moves(g, int(g.integers(3, 14)), half, t.r), (-half, -half, -6.0, half, half, 0.0)
        s = S.simulate3(mv, {1: t}, box, px=px)
        X, Y = s.hf.z.shape
        bod = np.array([[z, r] for z, r, nm in t.body() if nm == "holder" or r > t.r + 1e-9], float).reshape(-1, 2)
        H, seen = {}, {}
        for dr, rim in ((-0.003, 0.05), (0.003, -0.01)):
            h, T = s.stock.z.copy(), np.full((X, Y), -1e9)
            for i, m in enumerate(mv):
                Q = sample(dict(kind=m["type"], a=m["start"], b=m["end"], c=m.get("center"), cw=m.get("cw")), 0.02)
                out = np.zeros((len(Q), 2))
                _stamp(Q, t.r + dr, t.corner_r, bod, h, T, s.hf.x0, s.hf.y0, px, out, rim)
                h = np.maximum(h, box[2])
                seen[dr, i] = out.max(0) * (m["type"] == "rapid", 1)
            H[dr] = h
        over, under = float((s.hf.z - H[-0.003]).max()), float((H[0.003] - s.hf.z).max())
        worst["over"], worst["under"] = max(worst["over"], over), max(worst["under"], under)
        tally["programs"] += 1
        tally["moves"] += len(mv)
        if over > 1e-3 or under > 0.03:
            tally["HEIGHTS DIFFER"] += 1
            log("HEIGHTS DIFFER", seed, k, t, over, under)
        ev = {(e["move"], e["check"] == "rapid") for e in s.events if e["check"] in ("rapid", "holder", "shank")}
        rub = {(e["move"], False) for e in s.events if e["check"] == "shank"} if t.shank_d <= t.d + 1e-9 else set()
        for i in range(len(mv)):
            for c, rap in ((0, True), (1, False)):
                if seen[-0.003, i][c] > 0.06:
                    tally["hits"] += 1
                    if (i, rap) not in ev:
                        tally["MISSED HIT"] += 1
                        log("MISSED HIT", seed, k, i, mv[i], t, "rapid" if rap else "body", seen[-0.003, i][c])
                elif (i, rap) in ev and seen[0.003, i][c] <= 1e-3 and (i, rap) not in rub:
                    tally["event no sample sees"] += 1
    return tally, worst


# ---------------------------------------------------------------- damage

CLAMP = [13.2, -4.0, -6.0, 20.0, 4.0, 4.0]


def damage_base(tmp, seed=3):
    """a 16 x 12 mm wavy part, 3 mm flat and 3 mm ball, a clamp beside it that the program passes over at safe Z only"""
    g = np.random.default_rng(seed)
    part = smooth_part(g, np.array([8.0, 6.0]), 2.5, -4.0)
    hold = [[14.0, 40.0, 20.0]]
    tools = [{"id": 1, "d": 3.0, "flutes": 2, "kind": "flat", "vc_m_min": 150, "fz_mm": 0.03, "max_rpm": 18000, "flute_len": 10.0, "holder": hold},
             {"id": 2, "d": 3.0, "flutes": 2, "kind": "ball", "vc_m_min": 150, "fz_mm": 0.03, "max_rpm": 18000, "flute_len": 10.0, "holder": hold}]
    ops = [{"op": "rough", "tool": 1, "stepdown": 1.2, "stepup": 0.6, "max_engagement_deg": 90.0, "leave": 0.15}, {"op": "finish", "tool": 2, "scallop": 0.008}]
    job = job_for(part, tools, ops, os.path.join(tmp, "part.stl"), fixtures=[CLAMP], floor_mm=-2.5, limits=[-20, -20, -5, 20, 20, 60])
    return {"job": job, "pl": M.plan(job), "part": part}


def _num(s, a, fn):
    return re.sub(rf"(?<![A-Z]){a}([-+]?\d*\.?\d+\.?)", lambda m: a + fn(float(m[1]), m[1]), s, count=1)


def _fmt(v, old):
    s = f"{v:.4f}".rstrip("0")
    return ("+" if old.startswith("+") and v >= 0 else "") + (s if "." in old else s.rstrip("."))


def _sub(a, b):
    return lambda g, s: re.sub(a, b, s, count=1)


LINE = {  # one line, edited
    "z shift": lambda g, s: _num(s, "Z", lambda v, o: _fmt(v + g.choice([-3, -1, -0.3, 0.3, 1]), o)),
    "xy shift": lambda g, s: _num(s, g.choice(["X", "Y"]), lambda v, o: _fmt(v + g.choice([-5, -1, -0.3, 0.3, 1, 5]), o)),
    "sign": lambda g, s: _num(s, g.choice(list("XYZ")), lambda v, o: _fmt(-v, o)),
    "digit": lambda g, s: (lambda k: s[:k] + str(g.integers(0, 10)) + s[k + 1:] if k is not None else s)(next(iter(g.permutation([i for i, c in enumerate(s) if c.isdigit()])), None)),
    "ij sign": lambda g, s: _num(s, g.choice(["I", "J"]), lambda v, o: _fmt(-v, o)),
    "swap g0 g1": lambda g, s: re.sub(r"G0?0(?!\d)", "G01", s) if re.search(r"G0?0(?!\d)", s) else re.sub(r"G0?1(?!\d)", "G00", s) if re.search(r"G0?1(?!\d)", s) else
        s.replace(" FMAX", "") if "FMAX" in s else re.sub(r" F\d\S*", " FMAX", s),
    "swap g2 g3": lambda g, s: re.sub(r"G(0?)([23])(?!\d)", lambda m: f"G{m[1]}{5 - int(m[2])}", s) if "DR" not in s else s.replace("DR+", "DR#").replace("DR-", "DR+").replace("DR#", "DR-"),
    "no g word": _sub(r"G\d+(\.\d+)? ?", ""),
    "no m word": _sub(r" ?M\d+", ""),
    "no feed": _sub(r" F\d[\d.]*", ""),
    "feed x10": lambda g, s: _num(s, "F", lambda v, o: _fmt(v * 10, o)),
    "rpm": lambda g, s: _num(s, "S", lambda v, o: _fmt(round(v * g.choice([0.1, 2.0])), o)),
    "other tool": lambda g, s: re.sub(r"(?<![A-Z])T([12])(?!\d)", lambda m: f"T{3 - int(m[1])}", s) if "CALL" not in s else re.sub(r"CALL (\d)", lambda m: f"CALL {3 - int(m[1])}", s),
    "other length": _sub(r"H0?\d", "H7"),
    "inch": lambda g, s: re.sub(r"G21", "G20", re.sub(r"G710", "G700", s)).replace(" MM", " INCH"),
    "incremental": _sub(r"G90", "G91"),
    "plane": lambda g, s: re.sub(r"G17", f"G{g.choice([18, 19])}", s),
    "feed mode": lambda g, s: re.sub(r"G94", f"G{g.choice([93, 95])}", s),
    "offset": lambda g, s: re.sub(r"G54", "G55", s),
    "spindle reverse": _sub(r"M(0?)3(?!\d)", r"M\g<1>4"),
    "retract depth": lambda g, s: re.sub(r"(G53|G28)(.*)Z-?[\d.]+", r"\1\2Z-250.", s),
    "truncate": lambda g, s: s[:int(g.integers(1, max(2, len(s))))],
    "comment out": lambda g, s: f"({s})",
    "decimal comma": lambda g, s: s.replace(".", ",", 1),
    "add g": lambda g, s: f"G{g.choice([18, 41, 42, 52, 68, 92, 91, 20, 55, 93, 82, 85, 73, 51, 10, 16, 61, 90.1, 43.1, 5])} {s}",
    "add m": lambda g, s: f"M{g.choice([4, 5, 19, 97, 98, 0, 30])}\n{s}",
}
FILE = ["drop", "double", "swap lines", "cut short", "drop block"]
RARE = re.compile(r"[FSTMHD]\d|G(?!0?[0123]\b)\d|TOOL|MB MAX")


def damage(g, text, kind, fam):
    """-> (new text, map new line number -> old one) or None when this line has nothing to damage"""
    L = text.splitlines()
    code = [i for i, s in enumerate(L) if s.strip() and not s.startswith(("(", ";", "%", "O")) and not re.match(r"\d+ (;|BLK|END)", s)]
    num = fam == "klartext"
    strip = lambda s: re.sub(r"^\d+ ", "", s) if num else s
    idx = list(range(len(L)))
    if kind in LINE:
        rare = [i for i in code if RARE.search(L[i]) or i - code[0] < 25]
        for _ in range(60):
            i = int(g.choice(rare if g.random() < 0.6 else code))
            s = strip(L[i])
            n = LINE[kind](g, s)
            if n != s:
                break
        else:
            return None
        L[i:i + 1] = n.split("\n")
        k = n.count("\n")
        idx[i:i + 1] = [i] * (k + 1)
    else:
        rare = [i for i in code if RARE.search(L[i])]
        i = int(g.choice(rare if g.random() < 0.6 else code))
        if kind == "drop":
            del L[i], idx[i]
        elif kind == "double":
            L.insert(i, L[i]), idx.insert(i, i)
        elif kind == "swap lines":
            if i + 1 >= len(L):
                return None
            L[i], L[i + 1], idx[i], idx[i + 1] = L[i + 1], L[i], idx[i + 1], idx[i]
        elif kind == "cut short":
            L, idx = L[:i], idx[:i]
        else:
            n = int(g.integers(2, 30))
            del L[i:i + n], idx[i:i + n]
    if num:                                                         # a dialect with block numbers: a writer bug would still count right
        L = [f"{k} {strip(s)}" for k, s in enumerate(L)]
    return "\n".join(L) + "\n", {k + 1: o + 1 for k, o in enumerate(idx)}


def truth(files, cid, base, maps=None, ref=None, tools=None):
    """-> (set of harms, alarm) for files in running order"""
    job, pl = base["job"], base["pl"]
    moves, hz, alarm, k = [], [], None, 0
    for name, text in files.items():
        c = Control(text, cid)
        for m in c.moves:
            m["line"] = (k, (maps or {}).get(name, {}).get(m["line"], m["line"]))
        moves += c.moves
        hz += c.hz
        k += 1
        if c.alarm:
            alarm = c.alarm
            break
        if not c.ended and P.CONTROLLERS[cid]["family"] != "marlin":
            hz.append((0, "no program end"))
    feed = (lambda ln: ref["feed"].get(ln, 1e9)) if ref else None
    rpm = (lambda ln: ref["rpm"].get(ln, 1e9)) if ref else None
    H, why = replay(moves, tools or pl["tools"], pl["box"], base["part"]["f"] if base["part"] else None, job.get("fixtures", ()), feed_of=feed, rpm_of=rpm, lim=job.get("limits"))
    if ref is None:
        base["ref"] = {"feed": {m["line"]: m["feed"] for m in moves if m.get("feed")}, "rpm": {m["line"]: m["rpm"] for m in moves if m.get("rpm")}}
    for _, w in hz:
        why.setdefault(w, 1)
    return why, alarm


def judged(files, cid, base):
    rep = M.judge_files(files, cid, base["pl"], base["job"])[0]
    bad = [k for k, v in rep["checks"].items() if v != "pass"] + [q["code"] for q in rep["controller_rules"]]
    return bad, rep


def run_damage(n, seed, cids, base, log=print):
    """-> Counter; prints every escape and false alarm"""
    g, tally, kinds = np.random.default_rng(seed), collections.Counter(), list(LINE) + FILE
    esc, fa = [], []
    good = {}
    for cid in cids:
        files = P.post_files(base["pl"]["prog"], cid, stock=base["pl"]["box"])
        base.pop("ref", None)
        why, alarm = truth(files, cid, base)
        bad, _ = judged(files, cid, base)
        tally["good"] += 1
        if why or alarm or bad:
            log("GOOD FILE", cid, why, alarm, bad)
            fa.append((cid, "good", why, bad))
        plan = P.same_program(base["pl"]["prog"], files, cid)
        if plan:
            fa.append((cid, "good", "same_program", plan))
            log("GOOD FILE, same_program says", cid, plan[:3])
        good[cid] = files, base["ref"]
    done = 0
    while done < n:
        cid, kind = str(g.choice(cids)), kinds[done % len(kinds)]
        files, ref = good[cid]
        name = str(g.choice(list(files)))
        r = damage(g, files[name], kind, P.CONTROLLERS[cid]["family"])
        done += 1
        if r is None or r[0] == files[name]:
            tally["nothing to damage"] += 1
            continue
        fs = {**files, name: r[0]}
        try:
            why, alarm = truth(fs, cid, base, {name: r[1]}, ref)
        except Exception as e:
            log("TRUTH CRASH", cid, kind, repr(e))
            raise
        try:
            bad, rep = judged(fs, cid, base)
        except Exception as e:                                      # the chain died on it: not an escape, but not an answer either
            bad = ["crash"]
            tally["judge crash"] += 1
            log("CRASH", cid, kind, repr(e)[:200], diff(files[name], r[0]))
        tally["run"] += 1
        if why or alarm:
            tally["harmful" if why else "refused by the control"] += 1
            plan = P.same_program(base["pl"]["prog"], fs, cid) if not bad else []
            if not bad:
                what = ("caught only by same_program" if plan else "ESCAPE") if why else "passes but the control refuses it"
                tally[what] += 1
                esc.append((what, cid, kind, {k: round(v, 3) for k, v in why.items()}, alarm, diff(files[name], r[0])))
                log(*esc[-1])
        else:
            tally["harmless"] += 1
            if bad:
                tally["harmless, judge says no"] += 1
                fa.append((cid, kind, bad, diff(files[name], r[0])))
    return tally, esc, fa


def diff(a, b):
    a, b = a.splitlines(), b.splitlines()
    i = next((k for k, (p, q) in enumerate(zip(a, b)) if p != q), min(len(a), len(b)))
    return f"line {i + 1}: {' | '.join(a[i:i + 2])} -> {' | '.join(b[i:i + 2])}"


# ---------------------------------------------------------------- planners

def random_job(g, path, what="both", told=False):
    """a random part, tools and operations as a cam3d job -> (job, part, label). told: the finish op is given the stock height that roughing can leave"""
    half = g.uniform(3, 11, 2)
    if g.random() < 0.1:
        half = g.uniform(1.0, 2.0, 2)                               # smaller than the tool
    depth = float(g.uniform(1.0, 6.0))
    base = -depth - 1.0
    smooth = g.random() < 0.5
    part = (smooth_part if smooth else block_part)(g, half, depth, base)
    d1, d2 = float(g.choice([3.0, 4.0, 6.0, 10.0])), float(g.choice([2.0, 3.0, 4.0]))
    k1, k2 = str(g.choice(["flat", "bull", "ball"])), str(g.choice(["ball", "ball", "bull", "flat"]))
    fl = [float(g.choice([20.0, 8.0, 0.6 * depth])) if g.random() < 0.3 else 20.0 for _ in range(2)]
    tool = lambda i, d, k, f: {"id": i, "d": d, "flutes": 2, "kind": k, "corner_r": round(float(g.uniform(0.1, 0.35)) * d, 2) if k == "bull" else 0.0, "vc_m_min": 150.0, "fz_mm": 0.03,
                               "max_rpm": 18000, "flute_len": f, "holder": [[f + 2.0, 60.0, 25.0]]}
    lim = float(g.choice([60.0, 80.0, 110.0]))
    r1 = {"op": "rough", "tool": 1, "stepdown": float(min(g.choice([1.0, 2.0, 3.0]), fl[0])), "max_engagement_deg": lim, "leave": float(g.choice([0.1, 0.3]))}
    if g.random() < 0.5:
        r1["stepup"] = 0.5 * r1["stepdown"]
    ops = [r1]
    if d2 < d1 and g.random() < 0.3 and what != "rough":
        ops.append({**r1, "tool": 2, "stepdown": min(r1["stepdown"], 1.5, fl[1])})
    if what != "rough":
        ops.append({"op": "finish", "tool": 2, "scallop": 0.02, **({"stock": r1["stepdown"] + r1["leave"] + 1.0} if told else {})})
    job = job_for(part, [tool(1, d1, k1, fl[0]), tool(2, d2, k2, fl[1])], ops, path, top=float(g.choice([0.2, 1.0])), px=float(g.choice([0.1, 0.15, 0.2])),
                  plan_px_mm=float(g.choice([0.15, 0.25, 0.35])), floor_mm=-depth if smooth else base + 0.01,
                  **({"safe_above_stock_mm": 8.0} if told else {}))
    return job, part, f"{'smooth' if smooth else part['kind']} {2 * half[0]:.1f}x{2 * half[1]:.1f}x{depth:.1f} T1 {k1} {d1:g} T2 {k2} {d2:g} px {job['plan_px_mm']}"


FAULTS = ("rapid", "shank", "holder", "gouge", "toolchange", "table", "fixture", "program", "flute")


def run_plan(n, seed, what="both", log=print, only=None, told=False):
    """-> (Counter, cases): plan, post, judge. A planner may leave material (that is reported, not hidden) but must not gouge, rapid through stock, or hit with the
    shank or the holder; and the samples must agree with the judge on the finished stock"""
    import time
    tally, cases = collections.Counter(), []
    with tempfile.TemporaryDirectory() as tmp:
        for k in range(n):
            if only is not None and k != only:
                continue
            g, t0 = np.random.default_rng([seed, k]), time.time()
            job, part, label = random_job(g, os.path.join(tmp, "p.stl"), what, told)
            tally["parts"] += 1
            try:
                pl = M.plan(job)
            except Exception as e:
                tally["refused" if type(e).__name__ in ("BadJob", "ValueError") else "PLANNER CRASH"] += 1
                cases.append((seed, k, label, type(e).__name__ + ": " + str(e)[:160]))
                log(*cases[-1])
                continue
            cid = str(g.choice(list(P.CONTROLLERS)))
            try:
                files = P.post_files(pl["prog"], cid, stock=pl["box"])
            except P.PostError as e:
                tally["POST REFUSES"] += 1
                cases.append((seed, k, label, cid, str(e)[:200]))
                log(*cases[-1])
                continue
            rep = M.judge_files(files, cid, pl, job)[0]
            bad = {c: (rep["events"].get(c, {}).get("worst") or rep.get(c)) for c in FAULTS if rep["checks"].get(c, "pass") != "pass"}
            plan = P.same_program(pl["prog"], files, cid)
            if plan or rep["controller_rules"]:
                tally["TEXT IS NOT THE PLAN"] += 1
                log(seed, k, label, cid, plan[:2], rep["controller_rules"][:2])
            for c in bad:
                tally["FAULT " + c] += 1
            if rep["checks"]["leftover_reachable"] != "pass" and what != "rough":
                tally["leftover reachable"] += 1
            ok = not bad
            tally["clean" if ok else "FAULTY"] += 1
            tally["moves"] += len(pl["prog"].moves)
            cases.append((seed, k, label, cid, bad, round(time.time() - t0, 1), rep["program_errors"][:2]))
            if bad:
                log(seed, k, label, cid, {c: (v if not isinstance(v, dict) else {q: v[q] for q in ("depth_mm", "pos", "at", "tag", "type", "line", "move", "area_mm2") if q in v}) for c, v in bad.items()},
                    rep["program_errors"][:2])
    return tally, cases


@nb.njit(cache=True)
def _descend(Q, kind, H, x0, y0, px, r, rc, out):
    """out: stock under the cutter, more than 0.02 mm inside its rim, on rapids (0) and straight descents (2)"""
    ny, nx = H.shape
    for n in range(Q.shape[0]):
        x, y, z = Q[n]
        for j in range(max(0, int((y - r - y0) / px)), min(ny, int((y + r - y0) / px) + 1)):
            for i in range(max(0, int((x - r - x0) / px)), min(nx, int((x + r - x0) / px) + 1)):
                d = math.hypot(x0 + (i + 0.5) * px - x, y0 + (j + 0.5) * px - y)
                if d <= r:
                    q = max(0.0, d - r + rc)
                    h = z + rc - math.sqrt(max(0.0, rc * rc - q * q))
                    if h < H[j, i]:
                        if d <= r - 0.02 and kind[n] != 1 and h < H[j, i] - 1e-3:
                            out[n] = max(out[n], H[j, i] - h)
                        H[j, i] = h


def run_engage(n, seed, kinds=("bull", "ball"), log=print):
    """cam_rough alone, limit 80 deg, replayed with the engagement count of tests/test_cam_rough.py at seven heights from the cusp height up. -> Counter"""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
    import test_cam_rough as TR
    from phlasma.cad import cam, cam3d_core as K, cam_rough as R
    tally, worst = collections.Counter(), 0.0
    for k in range(n):
        g = np.random.default_rng([seed, k, 7])
        half, depth = g.uniform(4, 9, 2), float(g.uniform(1.5, 5))
        smooth = g.random() < 0.6
        part = (smooth_part if smooth else block_part)(g, half, depth, -depth - 1)
        lo, hi = part["mesh"].bounds
        b, d, kind = (lo[0], lo[1], hi[0], hi[1]), float(g.choice([3.0, 4.0, 6.0])), str(g.choice(kinds))
        t = Tool3(1, d, 2, kind, 150, 0.03, corner_r=float(g.uniform(0.12, 0.35)) * d if kind == "bull" else 0.0)
        px, top = float(g.choice([0.15, 0.25])), 0.4
        kw = dict(stepdown=float(g.choice([1.0, 2.0, 3.0])), max_engagement_deg=80.0, leave=0.2)
        if g.random() < 0.6:
            kw["stepup"] = kw["stepdown"] / 2
        pr = cam.Program(safe_z=6)
        s = R.rough(pr, K.height_field(part["mesh"].triangles.astype(float), b, px, -depth - 1), top, t, **kw)
        label = f"{seed}/{k} {'smooth' if smooth else part['kind']} {kind} d{d:g} rc{t.corner_r:.2f} px{px} {kw}"
        if not any(m["type"] in ("line", "arc") for m in pr.moves):
            tally["nothing cut"] += 1
            continue
        tally["parts"] += 1
        Q, mk, tag = TR.samples(pr.moves)
        x0, y0, nx, ny = K.grid_for(b, 0.06)
        H, out = np.full((ny, nx), top), np.zeros(len(Q))
        X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * 0.06, y0 + (np.arange(ny) + 0.5) * 0.06)
        H[(X > b[2]) | (Y > b[3])] = -99.0
        _descend(Q, mk, H, x0, y0, 0.06, t.r, t.corner_r, out)
        if out.max() > 0:
            tally["DESCENT INTO STOCK"] += 1
            log("DESCENT INTO STOCK", label, out.max(), Q[int(out.argmax())], tag[int(out.argmax())])
        cusp = 0.25 * min(t.corner_r, kw.get("stepup") or kw["stepdown"])
        hs = [0.0] if kind == "flat" else np.linspace(cusp + 0.02, max(cusp + 0.05, min(t.corner_r, max(q["ap"] for q in s["levels"]))), 7)
        x0, y0, nx, ny = K.grid_for(b, TR.FINE)
        on, e = (mk == 1) & np.isin(tag, ("rough", "rough_wall", "rough_link")), []
        for h in hs:
            o = np.zeros(len(Q))
            TR._engagement(Q, mk, np.full((ny, nx), top), x0, y0, TR.FINE, t.r, t.corner_r, np.array([h]), max(1, len(Q) // 12000), o)
            e.append(float(o[on].max(initial=0)))
        worst = max(worst, max(e))
        for lim in (84, 90):
            tally[f"over {lim} deg"] += max(e) > lim
        if max(e) > 84:
            log("over", label, " ".join(f"{h:.2f}:{v:.0f}" for h, v in zip(hs, e)))
    log("worst", worst)
    return tally


# ---------------------------------------------------------------- planning without a planner

@nb.njit(cache=True)
def _room(C, S, r, ball, slack):
    """of the cutter places C (n, 3: tip, tool frame) the first whose cutter, endless upward and `slack` thinner all round, holds no point of S; -1 none"""
    for n in range(C.shape[0]):
        x, y, z = C[n]
        for k in range(S.shape[0]):
            d2 = (S[k, 0] - x) ** 2 + (S[k, 1] - y) ** 2
            if d2 < (r - slack) ** 2:
                low = z + r - math.sqrt(max((r - slack) ** 2 - d2, 0.0)) if ball else z + slack
                if S[k, 2] > low:
                    break
        else:
            return n
    return -1


def surface_cloud(mesh, q, near=2.0, fine=0.03, coarse=0.2):
    """points on the surface, `fine` apart within `near` of q, `coarse` elsewhere"""
    import trimesh
    t = mesh.triangles
    d = np.linalg.norm(np.maximum(np.maximum(t.min(1) - q, q - t.max(1)), 0), axis=1)
    out = []
    for m, h in ((d <= near, fine), (d > near, coarse)):
        if m.any():
            v, f = trimesh.remesh.subdivide_to_size(t[m].reshape(-1, 3), np.arange(3 * m.sum()).reshape(-1, 3), h if h == coarse else 0.25, max_iter=14)
            if h == fine:
                c = v[f]
                k = np.linalg.norm(c.mean(1) - q, axis=1) < near
                v2, _ = trimesh.remesh.subdivide_to_size(c[k].reshape(-1, 3), np.arange(3 * k.sum()).reshape(-1, 3), h, max_iter=14)
                v = np.r_[v, v2]
            out.append(v)
    return np.concatenate(out)


def second_opinion(mesh, spot, flat_d, ball_d, step=0.02):
    """can a bare cutter of these sizes, from any of the 26 axis, edge and corner directions of a cube, take the point `spot` and hold no point of the part's surface?
    Shares nothing with cam3d_auto: a cloud of surface points, cutter places tried one by one on a `step` grid. A bigger flat (ball) holds a smaller one that also takes the
    point, so the smallest of each kind speaks for all. -> "confirmed" (none, not even 0.01 mm thinner), "refuted" (one fits as it is, direction), "on the edge" """
    import itertools
    q, edge, fine = np.asarray(spot, float), False, None
    S = surface_cloud(mesh, q)
    for u in itertools.product((0, 1, -1), repeat=3):
        if not any(u):
            continue
        z = np.array(u, float) / math.sqrt(sum(map(abs, u)))
        x = np.cross(z, np.eye(3)[int(np.argmin(np.abs(z)))])
        x /= np.linalg.norm(x)
        R = np.array([x, np.cross(z, x), z])
        P, p = S @ R.T, R @ q
        for d, ball in ((flat_d, False), (ball_d, True)):
            r = 0.5 * d
            g = np.arange(-r, r + 1e-9, step)
            X, Y = np.meshgrid(g, g)
            k = np.hypot(X, Y) <= r
            a = np.column_stack([X[k], Y[k]])
            tip = -(r - np.sqrt(np.maximum(r * r - (a ** 2).sum(1), 0))) if ball else np.zeros(len(a))
            C = np.column_stack([p[0] + a[:, 0], p[1] + a[:, 1], p[2] + tip])
            N = P[(np.abs(P[:, :2] - p[:2]).max(1) < 2 * r) & (P[:, 2] > p[2] - 2 * r)]
            k = _room(C, N, r, ball, 0.0)
            if k >= 0:                                              # what stands between the points of the cloud can only speak against it: ask again, denser
                if fine is None:
                    fine = surface_cloud(mesh, q, 2.2 * r, 0.01) @ R.T, tuple(u)
                F = fine[0] if fine[1] == tuple(u) else surface_cloud(mesh, q, 2.2 * r, 0.01) @ R.T
                F = F[(np.abs(F[:, :2] - p[:2]).max(1) < 2 * r) & (F[:, 2] > p[2] - 2 * r)]
                if _room(C, F, r, ball, 0.0) >= 0:
                    return "refuted", u
            edge |= k >= 0 or _room(C, N, r, ball, 0.01) >= 0
    return ("on the edge" if edge else "confirmed"), None


def run_auto(n, seed, log=print, only=None, crib=None):
    """random parts of random_job (the part only) through cam3d_auto.solve, blank = the part's own box with 0.5 mm on top. -> Counter"""
    import time
    from phlasma.cad import cam3d_auto as A
    tally = collections.Counter()
    for k in range(n):
        if only is not None and k != only:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            t0, path = time.time(), os.path.join(tmp, "p.stl")
            _, part, label = random_job(np.random.default_rng([seed, k]), path)
            label = label.split(" T1")[0]
            tally["parts"] += 1
            try:
                r = A.solve(path, os.path.join(tmp, "out"), crib, stock={"margin_mm": 0.0, "top_mm": 0.5, "bottom_mm": 0.0})
            except Exception as e:
                tally["CRASH"] += 1
                log(seed, k, label, "CRASH", type(e).__name__, str(e)[:200])
                continue
            tally[r["result"]] += 1
            log(seed, k, label, r["result"].upper() if r["result"] == "fail" else r["result"], f"{len(r['job']['setups'])} setups, {len(r['tools'])} tools, {time.time() - t0:.0f} s")
            mills = [t for t in (crib or A.default_crib()) if t["kind"] in ("flat", "ball")]
            small = {q: min([t["d"] for t in mills if t["kind"] == q], default=1e-3) for q in ("flat", "ball")}
            said = [c for c in r["causes"] if not c["possible"]]
            for c in said if r["result"] == "impossible" else ():
                if c["cause"] == "too_deep":
                    v, u = "not tested here (reach)", None
                else:
                    v, u = second_opinion(r["plan"].mesh, c["spot"], small["flat"], small["ball"])
                c["second"] = v
                tally["claim " + v] += 1
                log("     ", c["text"], f"[{c['cause']}, {c['depth_mm']:.3f} left] second opinion: {v}" + (f" from {u}" if u else ""))
            if r["result"] == "impossible":
                if not any(c["second"] in ("confirmed", "on the edge") for c in said):
                    tally["IMPOSSIBLE NOT CONFIRMED"] += 1
                tally["impossible part, planner also missed places"] += any(c["possible"] for c in r["causes"])
            if r["result"] == "fail":
                for line in A.explain(r)[1:6]:
                    log("     ", line)
    return tally


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("mode", choices=["damage", "sweep", "plan", "engage", "auto"])
    a.add_argument("--n", type=int, default=100)
    a.add_argument("--seed", type=int, default=0)
    a.add_argument("--cid", action="append", choices=list(P.CONTROLLERS))
    a.add_argument("--what", choices=["rough", "both"], default="both")
    a.add_argument("--kinds", default="bull,ball", help="engage: cutter kinds")
    a.add_argument("--told", action="store_true", help="plan: give the finish op the stock height roughing can leave")
    a.add_argument("--only", type=int, help="plan, auto: this case of the seed alone")
    o = a.parse_args()
    if o.mode == "damage":
        with tempfile.TemporaryDirectory() as tmp:
            tally, esc, fa = run_damage(o.n, o.seed, o.cid or list(P.CONTROLLERS), damage_base(tmp))
        for f in fa:
            print("harmless, judge says no:", *f)
        bad = tally["ESCAPE"]
    elif o.mode == "sweep":
        tally, worst = run_sweep(o.n, o.seed)
        print(worst)
        bad = tally["HEIGHTS DIFFER"] + tally["MISSED HIT"]
    elif o.mode == "auto":
        tally = run_auto(o.n, o.seed, only=o.only)
        bad = tally["fail"] + tally["CRASH"] + tally["IMPOSSIBLE NOT CONFIRMED"]
    elif o.mode == "engage":
        tally = run_engage(o.n, o.seed, o.kinds.split(","))
        bad = tally["DESCENT INTO STOCK"]
    else:
        tally, _ = run_plan(o.n, o.seed, o.what, only=o.only, told=o.told)
        bad = tally["FAULTY"] + tally["PLANNER CRASH"] + tally["POST REFUSES"]
    print(dict(tally))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
