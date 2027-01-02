"""Helpers every part family uses: screw hole sizes, edge distances, interface resolution, the face frame, and the bookkeeping that stops a
family from ignoring anything in the spec. `Ask` hands out the spec's keys and `done()` raises `No` for each key nobody asked for, so
match() (which runs the same plan as make()) returns that as its reason.

Frame: a family builds in (u, v, q): u, v are the face axes of CONTRACT.md and q is the depth into the part from the reference face
(q = 0), so the same code works for a part that hangs on a wall or stands on a floor. Every coordinate may be a number or an expression
string of the design's params."""
import math

from ..schema import turn

# Clearance hole: normal series of ASME B18.2.8, read at https://amesweb.info/Screws/Metric-Clearance-Hole-Chart.aspx. Machinery's Handbook 31st ed.
# says its metric clearance holes agree with ISO 273, whose medium series this is; ISO 273 itself (paywalled) was not read.
# pitch, head (dk max plain), head_h (k max): ISO 4762 as tabulated at https://fasten.it/norms/norm/din_en_iso_4762
# washer (d2), washer_t (h): ISO 7089 as tabulated at https://www.westfieldfasteners.co.uk/Standards/Washer-ISO7089-M.html
# csk (theoretical max dk, 90 deg head): ISO 10642 at https://westfieldfasteners.co.uk/Standards/ScrewBolt-SHCsk-M.html (M3 and up; None = not in it)
_COLS = ("d", "hole", "pitch", "head", "head_h", "washer", "washer_t", "csk")
SCREWS = {k: dict(zip(_COLS, v)) for k, v in {
    "M1.6": (1.6, 1.8, 0.35, 3.0, 1.6, 4.0, 0.3, None),
    "M2": (2.0, 2.4, 0.4, 3.8, 2.0, 5.0, 0.3, None),
    "M2.5": (2.5, 2.9, 0.45, 4.5, 2.5, 6.0, 0.5, None),
    "M3": (3.0, 3.4, 0.5, 5.5, 3.0, 7.0, 0.5, 6.72),
    "M4": (4.0, 4.5, 0.7, 7.0, 4.0, 9.0, 0.8, 8.96),
    "M5": (5.0, 5.5, 0.8, 8.5, 5.0, 10.0, 1.0, 11.20),
    "M6": (6.0, 6.6, 1.0, 10.0, 6.0, 12.0, 1.6, 13.44),
    "M8": (8.0, 9.0, 1.25, 13.0, 8.0, 16.0, 1.6, 17.92),
    "M10": (10.0, 11.0, 1.5, 16.0, 10.0, 20.0, 2.0, 22.40),
    "M12": (12.0, 13.5, 1.75, 18.0, 12.0, 24.0, 2.5, 26.88),
    "M14": (14.0, 15.5, 2.0, 21.0, 14.0, 28.0, 2.5, 30.8),
    "M16": (16.0, 17.5, 2.0, 24.0, 16.0, 30.0, 3.0, 33.60),
    "M20": (20.0, 22.0, 2.5, 30.0, 20.0, 37.0, 3.0, 40.32),
    "M24": (24.0, 26.0, 3.0, 36.0, 24.0, 44.0, 4.0, None)}.items()}
CBORE_GAP = 1.0      # MY CHOICE: counterbore = head + 1.0 mm in diameter (DIN 974-1 has the real table; it could not be read), 0.5 mm deeper than the head
CBORE_SINK = 0.5
CSK_LAND = 0.5       # MY CHOICE: straight hole left under a countersink, so its edge is not a knife
EDGE_D0 = 1.2        # smallest edge distance e1, e2 = 1.2 d0 from the hole centre: EN 1993-1-8 Table 3.3 as reproduced at https://eurocodeapplied.com/design/en1993/bolt-design-properties
DEFAULT_SCREW = "M5"  # MY CHOICE when the request names no screw

# Thinnest wall each process is offered, mm. MY CHOICE, except laser: 1.0 mm is the thinnest 6061 and 5052 stock (0.040 in) in cad/buildable_rules.json.
MIN_WALL = {"cnc": 1.5, "laser": 1.0, "sheet": 1.0, "fdm": 1.2, None: 1.5}
MAX_LASER_T = 19.05  # 0.750 in, the thickest sheet in cad/buildable_rules.json
TOOL_R = 3.0         # MY CHOICE: inside corners of milled pockets, a 6 mm end mill
FLAT = ("laser", "sheet")
AXES = "xyz"
UV = {0: (1, 2), 1: (0, 2), 2: (0, 1)}      # face axes (u, v) by normal axis
EPS = 1e-6


class No(Exception):
    """this family cannot do the request; the text is the reason"""


# ---------------------------------------------------------------------------------------------------------------- expressions

def isnum(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _s(x):
    if isnum(x):
        x = round(float(x), 9) + 0.0
        return f"({x!r})" if x < 0 else repr(x)
    return f"({x})"


def add(*xs):
    """sum of numbers and expression strings, constants folded"""
    c, e = sum(x for x in xs if isnum(x)), [x for x in xs if not isnum(x)]
    if not e:
        return round(c, 9) + 0.0
    return " + ".join(([_s(c)] if abs(c) > 1e-12 else []) + [x if x.isidentifier() else _s(x) for x in e])


def mul(k, x):
    if isnum(x):
        return round(k * x, 9) + 0.0
    return x if k == 1 else f"{_s(k)} * {_s(x)}"


def sub(a, b):
    return add(a, mul(-1, b))


def emax(*xs):
    c, e = [x for x in xs if isnum(x)], [x for x in xs if not isnum(x)]
    return max(c) if not e else e[0] if not c and len(e) == 1 else f"max({', '.join(([_s(max(c))] if c else []) + e)})"


def emin(*xs):
    c, e = [x for x in xs if isnum(x)], [x for x in xs if not isnum(x)]
    return min(c) if not e else e[0] if not c and len(e) == 1 else f"min({', '.join(([_s(min(c))] if c else []) + e)})"


class Pars:
    """the params of one candidate: pinned numbers, free ranges and expressions of earlier ones"""

    def __init__(self):
        self.p, self.free = {}, {}

    def pin(self, name, v):
        self.p[name] = round(v, 9) if isnum(v) else v
        return name

    def range(self, name, lo, hi, integer=False):
        if hi < lo - EPS:
            raise No(f"{name} would have to be at least {lo:g} mm, but what is stated leaves at most {hi:g} mm")
        if hi - lo < 1e-3:
            return self.pin(name, lo)
        self.p[name] = lo if integer else round((lo + hi) / 2, 6)
        self.free[name] = {"low": int(lo), "high": int(hi), "int": True} if integer else [round(lo, 6), round(hi, 6)]
        return name

    def copy(self):
        q = Pars()
        q.p, q.free = dict(self.p), dict(self.free)
        return q


def evaluate(x, params):
    """an expression's value with every param resolved in order (as the judge does it)"""
    from ...cad.design import _num
    P = {}
    for k, v in params.items():
        P[k] = _num(v, P)
    return _num(x, P)


def at_range(pars, where):
    """param values with every free one at its low (0), middle (0.5) or high (1)"""
    out = {}
    for k, r in pars["free"].items() if isinstance(pars, dict) else pars.free.items():
        lo, hi = (r["low"], r["high"]) if isinstance(r, dict) else r
        v = lo + where * (hi - lo)
        out[k] = int(round(v)) if isinstance(r, dict) and r.get("int") else v
    return out


# ---------------------------------------------------------------------------------------------------------------- reading the spec

class Ask:
    """the spec, with a record of which keys were used"""

    def __init__(self, spec):
        self.spec = spec
        self.ifaces = spec.get("interfaces") or []
        self.process = spec.get("process")
        self.limits = {k: v for k, v in (spec.get("limits") or {}).items() if v is not None}
        self.dims = [d for d in spec.get("stated_dims") or [] if d.get("value") is not None]
        self.feats = list(spec.get("features") or [])
        self.sizes = {a: {k: v for k, v in (s or {}).items() if v is not None} for a, s in (spec.get("size_mm") or {}).items()}
        self._used, self.assumed, self._seen = set(), [], set()
        self.loads = spec.get("loads") or []
        # the thinnest wall: the process's, or the stated minimum when that is larger
        self.wall = max(MIN_WALL.get(self.process, 1.5), self.limits.get("min_wall_mm") or 0.0)

    def assume(self, key, value, why):
        if key not in self._seen:
            self._seen.add(key)
            self.assumed.append({"key": key, "value": value, "why": why})

    def dim(self, *names, of=None):
        """the stated dimension with one of these names (of = interface id to restrict to), or None; two different values are a contradiction"""
        hit = [(i, d) for i, d in enumerate(self.dims) if d["what"] in names and d.get("op", "eq") == "eq" and (of is None or d.get("of") == of)]
        if not hit:
            return None
        vals = {round(float(d["value"]), 6) for _, d in hit}
        if len(vals) > 1:
            raise No(f"{' and '.join(sorted({d['what'] for _, d in hit}))} are stated as {' and '.join(f'{v:g}' for v in sorted(vals))} mm; this family has one such dimension")
        self._used |= {("dim", i) for i, _ in hit}
        return float(hit[0][1]["value"])

    def bounds(self, *names, of=None):
        """(low, high) from stated dimensions given as "at least" or "at most\""""
        lo, hi = 0.0, math.inf
        for i, d in enumerate(self.dims):
            if d["what"] in names and d.get("op", "eq") != "eq" and (of is None or d.get("of") == of):
                self._used.add(("dim", i))
                lo, hi = (max(lo, d["value"]), hi) if d["op"] == "min" else (lo, min(hi, d["value"]))
        return lo, hi

    def feature(self, *kinds, many=False):
        hit = [(i, f) for i, f in enumerate(self.feats) if f.get("kind") in kinds]
        if len(hit) > 1 and not many:
            raise No(f"{len(hit)} separate {kinds[0]} features are stated; this family places one")
        self._used |= {("feat", i) for i, _ in hit}
        return [f for _, f in hit] if many else (hit[0][1] if hit else None)

    def size(self, axis):
        """{"eq"|"min"|"max"} of an overall dimension (axis 0, 1, 2); an eq outside its own min or max is a contradiction"""
        a = AXES[axis]
        self._used.add(("size", a))
        s = self.sizes.get(a, {})
        if s.get("min", 0) > s.get("max", math.inf) or not s.get("min", -math.inf) <= s.get("eq", s.get("min", 0)) <= s.get("max", math.inf):
            raise No(f"size {a} contradicts itself: {s}")
        return s

    def done(self):
        for i, d in enumerate(self.dims):
            if ("dim", i) not in self._used:
                raise No(f"the stated {d['what']} of {d['value']:g} mm{' on ' + d['of'] if d.get('of') else ''} is not a dimension this family has")
        for i, f in enumerate(self.feats):
            if ("feat", i) not in self._used:
                raise No(f"a stated {f.get('kind')} feature is not something this family makes")
        for a, s in self.sizes.items():
            if s and ("size", a) not in self._used:
                raise No(f"the overall size along {a} is not something this family sets")


def parse_normal(i):
    n = i.get("normal") or ""
    if len(n) != 2 or n[0] not in "+-" or n[1] not in AXES:
        raise No(f"interface {i.get('id')}: normal {n!r} is not one of +x -x +y -y +z -z")
    return AXES.index(n[1]), 1 if n[0] == "+" else -1


def screw_of(i, ask):
    """the screw row of a bolt pattern, or None for a plain hole of stated diameter"""
    s = i.get("screw")
    if s in SCREWS:
        return s
    if i.get("d_mm"):
        return None
    if s:
        raise No(f"interface {i['id']}: screw {s} is not in the screw table ({', '.join(SCREWS)}) and no hole diameter is given")
    if i.get("hole") == "plain":
        raise No(f"interface {i['id']}: a plain hole needs its diameter")
    ask.assume(f"{i['id']}.screw", DEFAULT_SCREW, "no screw size in the request; M5 is this generator's default")
    return DEFAULT_SCREW


def hole_dia(i, ask):
    """(diameter to drill, screw name or None). clearance: ISO 273 medium; tapped: tap drill = d - pitch, the usual rule for coarse metric threads"""
    if i["kind"] == "bore":
        if not i.get("d_mm"):
            raise No(f"interface {i['id']}: the bore diameter is not stated")
        return float(i["d_mm"]), None
    s = screw_of(i, ask)
    if i.get("d_mm"):
        return float(i["d_mm"]), s
    r, tap = SCREWS[s], i.get("hole") == "tapped"
    d = round(r["d"] - r["pitch"], 3) if tap else r["hole"]
    ask.assume(f"{i['id']}.hole_d", d, f"tap drill for {s} x {r['pitch']:g}: thread diameter minus pitch" if tap else f"{s} clearance hole, normal series (ASME B18.2.8, which agrees with ISO 273 medium)")
    return d, s


def head_of(i, d, screw, ask):
    """{"cbore": ..|None, "csk": ..|None} sunk in the face the screw head sits on (opposite the contact face), and the sunk diameter and depth"""
    if i.get("countersunk"):
        D = SCREWS[screw]["csk"] if screw else None
        if D is None:
            D = round(2.0 * d, 3)
            ask.assume(f"{i['id']}.csk_d", D, "MY CHOICE: countersink twice the hole diameter, no head size for this screw in the table")
        else:
            ask.assume(f"{i['id']}.csk_d", D, f"ISO 10642 {screw} head, 90 degree countersink")
        return {"csk": {"d": D, "angle_deg": 90}, "cbore": None}, D, (D - d) / 2
    if i.get("counterbored"):
        if screw:
            D, h = SCREWS[screw]["head"] + CBORE_GAP, SCREWS[screw]["head_h"] + CBORE_SINK
            ask.assume(f"{i['id']}.cbore", [D, h], f"ISO 4762 {screw} head plus {CBORE_GAP:g} mm in diameter and {CBORE_SINK:g} mm in depth")
        else:
            D, h = round(1.8 * d, 3), round(d, 3)
            ask.assume(f"{i['id']}.cbore", [D, h], "MY CHOICE: counterbore 1.8 x the hole diameter and one diameter deep, no screw is named")
        return {"csk": None, "cbore": {"d": D, "depth": h}}, D, h
    return {"csk": None, "cbore": None}, 0.0, 0.0


def points(i, ask, reach=None):
    """hole centres relative to the pattern centre, [[u, v], ...]. dx and dy are the distance between neighbouring holes along u and v; a bolt
    circle starts on +u. reach = (half u, half v) that an unstated spacing may use."""
    n, lay, iid = int(i.get("count") or 1), i.get("layout") or ("single" if (i.get("count") or 1) == 1 else None), i["id"]
    if lay == "single":
        if n != 1:
            raise No(f"interface {iid}: layout single but {n} holes")
        return [[0.0, 0.0]]
    d = i.get("d_mm") or SCREWS.get(i.get("screw") or DEFAULT_SCREW, SCREWS[DEFAULT_SCREW])["hole"]

    def spacing(key, m, half):
        v = i.get(key)
        if v:
            return float(v)
        if half:
            v = round(2 * half / max(m - 1, 1), 2)
            why = "spacing not stated; the holes go to the edge of the stated size"
        else:
            v, why = round(6 * d, 1), "MY CHOICE: spacing not stated, six hole diameters"
        ask.assume(f"{iid}.{key}", v, why)
        return v
    if lay == "points":
        pts = [[float(a), float(b)] for a, b in i.get("points") or []]
        if len(pts) != n:
            raise No(f"interface {iid}: {n} holes but {len(pts)} points")
        return pts
    if lay == "circle":
        b = i.get("bcd_mm")
        if not b:
            b = spacing("bcd_mm", 2, min(reach) if reach else None)
        ask.assume(f"{iid}.start_angle_deg", 0.0, "first hole of the bolt circle on the face's u axis")
        return [[round(b / 2 * math.cos(2 * math.pi * k / n), 6) + 0.0, round(b / 2 * math.sin(2 * math.pi * k / n), 6) + 0.0] for k in range(n)]
    if lay == "line":
        along_v = bool(i.get("dy")) and not i.get("dx")
        s = float(i["dy"]) if along_v else spacing("dx", n, reach[0] if reach else None)
        line = [round((k - (n - 1) / 2) * s, 6) for k in range(n)]
        return [[0.0, c] if along_v else [c, 0.0] for c in line]
    if lay == "rect":
        nu = nv = None
        best = None
        for a in range(2, n + 1):           # the most square grid; the longer side along the larger spacing
            if n % a == 0 and n // a >= 2 and (best is None or abs(a - n // a) < best):
                best, nu, nv = abs(a - n // a), a, n // a
        if nu is None:
            raise No(f"interface {iid}: {n} holes do not make a rectangular pattern")
        if nu != nv:
            ask.assume(f"{iid}.grid", [nu, nv], "the most square grid with this many holes, more holes along v when that is the longer way")
        du, dv = spacing("dx", nu, reach[0] if reach else None), spacing("dy", nv, reach[1] if reach else None)
        return [[round((a - (nu - 1) / 2) * du, 6), round((b - (nv - 1) / 2) * dv, 6)] for b in range(nv) for a in range(nu)]
    raise No(f"interface {iid}: hole layout {lay!r} is not known")


def edge_min(d, screw, wall, seat=True):
    """smallest distance from a hole's centre to the edge a family starts from: 1.2 d0 (and 0.05 mm, so a measurement does not land just under it), room
    for the washer, and a wall, rounded up to half a millimetre"""
    return 0.5 * math.ceil(2 * max(EDGE_D0 * d + 0.05 if screw or not seat else 0.0, SCREWS[screw]["washer"] / 2 if screw and seat else 0.0, d / 2 + wall) - 1e-6)


def slot_circles(u, v, w, l, along):
    (c, s), h = turn(along), (l - w) / 2
    return [[u - h, v, w], [u + h, v, w]] if along == "u" else [[u, v - h, w], [u, v + h, w]] if along == "v" else [[u - h * c, v - h * s, w], [u + h * c, v + h * s, w]]


def milled_r(dims, depth, process):
    """radius of the inside corners of an opening: none for print, laser and sheet; for a cutter 3 mm or a twelfth of the depth (a cutter six times as deep
    as wide), and never more than a fifth of the opening"""
    if process in ("fdm", *FLAT):
        return 0.0
    return emin(0.2 * min(dims), emax(TOOL_R, mul(1 / 11.5, depth)))


def cell(lo, hi, r, seats=()):
    """circles whose hull is the rectangle lo..hi with corners rounded to r, each corner that holds a seat cut across so that the seat stays whole.
    seats: {(0|1, 0|1): (centre u, centre v, k)}: the cut runs at 45 degrees, k = reach(...) from the seat's centre. One convex cut, so a cutter
    of radius r can make every corner of it."""
    out = []
    for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
        su, sv = (1, -1)[a], (1, -1)[b]                       # direction from this corner into the cell
        cu, cv = add((lo, hi)[a][0], mul(su, r)), add((lo, hi)[b][1], mul(sv, r))
        s = dict(seats).get((a, b))
        if s is None:
            out.append([cu, cv, mul(2, r)])
            continue
        hu, hv = mul(su, sub(cu, s[0])), mul(sv, sub(cv, s[1]))     # from the seat to the corner circle, measured into the cell
        out.append([cu, add(s[1], mul(sv, emax(hv, sub(s[2], hu)))), mul(2, r)])
        out.append([add(s[0], mul(su, emax(hu, sub(s[2], hv)))), cv, mul(2, r)])
    return out


def reach(seat, r):
    """how far along u + v from the seat's centre a cut has to stay: seat = radius, or [half u, half v] of a rectangle"""
    flat = add(*seat) if isinstance(seat, (list, tuple)) else mul(math.sqrt(2), seat)
    return add(flat, mul(math.sqrt(2), r))


# ---------------------------------------------------------------------------------------------------------------- face frame and features

class Frame:
    """axis k (0, 1, 2), sign s of the reference face's outward normal, w0 = that face's coordinate. q = depth into the part."""

    def __init__(self, k, s, w0=0.0):
        self.k, self.s, self.w0 = k, s, w0
        self.u, self.v = UV[k]
        self.n = AXES[k]

    def w(self, q):
        return add(self.w0, mul(-self.s, q))

    def xyz(self, u, v, w):
        p = [0.0, 0.0, 0.0]
        p[self.u], p[self.v], p[self.k] = u, v, w
        return p

    def _from(self, q0, depth):
        return self.w(q0) if self.s < 0 else self.w(add(q0, depth))

    def box(self, id, u0, v0, du, dv, q0, depth, mode="add", **kw):
        return {"id": id, "type": "box", "min": self.xyz(u0, v0, self._from(q0, depth)), "size": self.xyz(du, dv, depth), "mode": mode, **kw}

    def hull(self, id, circles, q0, depth, mode="add", **kw):
        return {"id": id, "type": "hull_prism", "normal": self.n, "circles": circles, "from": self._from(q0, depth), "depth": depth, "mode": mode, **kw}

    def rrect(self, id, cu, cv, du, dv, r, q0, depth, mode="add", **kw):
        """rectangle du x dv centred at (cu, cv), corners rounded to r (a number 0 = square)"""
        if isnum(r) and r <= 0:
            return self.box(id, sub(cu, mul(0.5, du)), sub(cv, mul(0.5, dv)), du, dv, q0, depth, mode, **kw)
        a, b = sub(mul(0.5, du), r), sub(mul(0.5, dv), r)
        return self.hull(id, [[f(cu, a), g(cv, b), mul(2, r)] for f, g in ((sub, sub), (add, sub), (add, add), (sub, add))], q0, depth, mode, **kw)

    def cyl(self, id, u, v, d, q0, depth, mode="add", **kw):
        """cylinder from q0 into the part"""
        return {"id": id, "type": "cylinder", "base": self.xyz(u, v, self.w(q0)), "axis": ("-" if self.s > 0 else "+") + self.n, "d": d, "length": depth, "mode": mode, **kw}

    def hole(self, id, u, v, d, entry_q, into=1, depth=None, head=None):
        """hole drilled from the face at entry_q; into = +1 along growing q, -1 back towards the reference face; depth None = through"""
        return {"id": id, "type": "hole_at", "at": self.xyz(u, v, self.w(entry_q)), "axis": ("-" if self.s * into > 0 else "+") + self.n, "d": d,
                **({"through": True} if depth is None else {"depth": depth}), "cbore": (head or {}).get("cbore"), "csk": (head or {}).get("csk")}


# ---------------------------------------------------------------------------------------------------------------- parts made of parallel faces

class Stack:
    """The interfaces of a part whose faces are all parallel (plate, round, link): which face is q = 0, what is on it, what is on the opposite face,
    and how thick the part has to be. Attributes: frame, items (resolved interfaces), t_pin (thickness or None), t_lo, holes, regions."""

    def __init__(self, ask, what, thick_names, keep_null=()):
        self.ask = ask
        ks = {}
        for i in ask.ifaces:
            ks.setdefault(parse_normal(i)[0], []).append(i["id"])
        if len(ks) > 1:
            raise No(f"{what} has all its interfaces on parallel faces, but " + " and ".join(f"{', '.join(v)} face{'s' * (len(v) == 1)} along {AXES[k]}" for k, v in sorted(ks.items())))
        if ks:
            k = next(iter(ks))
        else:                                # a bare blank: the thinnest stated size is the thickness
            eq = {a: s["eq"] for a, s in ask.sizes.items() if "eq" in s}
            k = AXES.index(min(eq, key=lambda a: (eq[a], a != "z"))) if len(eq) == 3 else 2
        solid = [i for i in ask.ifaces if i["kind"] in ("pad", "boss", "bolt_pattern", "cavity")]
        fixed = [i for i in ask.ifaces if i.get("role") == "fixed"]
        ref = next((i for i in fixed if i in solid), next(iter(fixed or solid or ask.ifaces), None))
        s = parse_normal(ref)[1] if ref else -1
        w0 = self._at(ref)[k] if ref else 0.0
        if w0 is None:
            w0 = 0.0
            ask.assume(f"{ref['id']}.at.{AXES[k]}", 0.0, "height of the contact face not stated, taken as the origin")
        self.frame, self.k, self.s, self.ref = Frame(k, s, float(w0)), k, s, ref
        # thickness from the opposite face
        gap = None
        for i in ask.ifaces:
            w = self._at(i)[k]
            if w is None:
                continue
            q, same = -s * (w - w0), parse_normal(i)[1] == s
            thru = i["kind"] in ("bore", "slot", "bolt_pattern") and i.get("hole") != "tapped" and not i.get("depth_mm")
            if abs(q) < EPS and (same or thru):
                if not same:
                    ask.assume(f"{i['id']}.at.{AXES[k]}", "the opposite face", f"{i['id']} goes right through, so its own face is the far one")
                continue
            if same and not (thru and q > EPS):
                raise No(f"{what} has one flat face per side, but {i['id']} sits {abs(q):g} mm {'inside' if q > 0 else 'outside'} the face of {ref['id']}")
            if q <= EPS:
                raise No(f"{i['id']} faces {i['normal']} but sits {abs(q):g} mm on the wrong side of {ref['id']}")
            if gap is not None and abs(gap[0] - q) > 1e-3:
                raise No(f"{i['id']} is {q:g} mm from the face of {ref['id']} but {gap[1]} is {gap[0]:g} mm from it; {what} has one thickness")
            gap = (q, i["id"])
        self.gap = gap
        self.items = []
        st, lim = ask.dim(*thick_names), ask.bounds(*thick_names)
        self.t_stated = st is not None
        self.boss_len = {True: 0.0, False: 0.0}         # material standing out of the same (True) and the opposite face
        for i in ask.ifaces:
            if i["kind"] == "boss":
                if not i.get("d_mm"):
                    raise No(f"interface {i['id']}: the boss diameter is not stated")
                L = i.get("length_mm")
                if not L:
                    L = float(i["d_mm"])
                    ask.assume(f"{i['id']}.length_mm", L, "MY CHOICE: peg length not stated, one diameter")
                same = parse_normal(i)[1] == s
                self.boss_len[same] = max(self.boss_len[same], float(L))
        sz = ask.size(k)
        extra = self.boss_len[True] + self.boss_len[False]
        self.size_k = sz
        t = st
        for v, name in ((gap and gap[0], f"the distance between {ref['id'] if ref else ''} and {gap[1] if gap else ''}"),):
            if v:
                if t is not None and abs(t - v) > 1e-3:
                    raise No(f"the stated thickness is {t:g} mm but {name} is {v:g} mm")
                t = v
        self.total = sz.get("eq")
        if t is None and self.total is not None:
            t = self.total - extra
            if t <= 0:
                raise No(f"the overall {AXES[k]} size of {self.total:g} mm leaves nothing after {extra:g} mm of bosses")
        self.t_pin, self.extra = t, extra
        self.t_max = min(sz.get("max", math.inf) - extra, lim[1])
        self.t_min = max(sz.get("min", 0.0) - extra, lim[0])
        if t is not None and (t > self.t_max + EPS or t < self.t_min - EPS):
            raise No(f"a thickness of {t:g} mm{f' plus {extra:g} mm of bosses' if extra else ''} is outside what is allowed ({max(self.t_min, 0):g} to {self.t_max:g} mm)")
        self._resolve(keep_null)

    @staticmethod
    def _at(i):
        a = list(i.get("at") or [None, None, None])
        return a + [None] * (3 - len(a))

    def _resolve(self, keep_null):
        """fill in-plane positions and sizes, list the holes (self.holes) and the material each interface needs (self.regions)"""
        ask, F = self.ask, self.frame
        c0 = [0.0, 0.0]
        if self.ref is not None:
            a = self._at(self.ref)
            c0 = [a[F.u] or 0.0, a[F.v] or 0.0]
        self.holes, self.regions = [], []
        eq = [ask.sizes.get(AXES[x], {}).get("eq") or ask.sizes.get(AXES[x], {}).get("max") for x in (F.u, F.v)]
        for i in ask.ifaces:
            r = dict(i)
            a, null = self._at(i), []
            uv = []
            for ax, c in zip((F.u, F.v), c0):
                if a[ax] is None:
                    null.append(ax)
                    if (i["id"], ax) not in keep_null:
                        ask.assume(f"{i['id']}.at.{AXES[ax]}", c, "position not stated, in line with the first interface")
                uv.append(c if a[ax] is None else float(a[ax]))
            same = parse_normal(i)[1] == self.s
            kind, wall = i["kind"], ask.wall
            it = {"i": r, "id": i["id"], "kind": kind, "same": same, "uv": uv, "null": null, "role": i.get("role")}
            if kind in ("bolt_pattern", "bore"):
                d, scr = hole_dia(i, ask)
                half = [e / 2 - edge_min(d, scr, wall) for e in eq] if all(eq) else None
                pts = points(i, ask, half if half and min(half) > 0 else None) if kind == "bolt_pattern" else [[0.0, 0.0]]
                head, D, hd = head_of(i, d, scr, ask)
                r.update(d_mm=d, points=pts, screw=scr or i.get("screw"))
                it.update(d=d, screw=scr, pts=pts, head=head, head_d=D, head_h=hd, depth=i.get("depth_mm"), tapped=i.get("hole") == "tapped")
                near = max(edge_min(d, scr, wall), D / 2 + wall if D else 0.0)
                hard = max(d, D) / 2 + wall
                for n, p in enumerate(pts):
                    self._hole(it, n, uv[0] + p[0], uv[1] + p[1])
                    self.regions.append({"id": i["id"], "c": [uv[0] + p[0], uv[1] + p[1]], "r": near, "hard": hard, "hole": True})
            elif kind == "boss":
                r["length_mm"] = float(i.get("length_mm") or i["d_mm"])
                it.update(d=float(i["d_mm"]), length=r["length_mm"])
                self.regions.append({"id": i["id"], "c": uv, "r": it["d"] / 2, "hard": it["d"] / 2, "hole": False})
            elif kind == "pad":
                if i.get("d_mm"):
                    self.regions.append({"id": i["id"], "c": uv, "r": i["d_mm"] / 2, "hard": i["d_mm"] / 2, "hole": False})
                else:
                    it["pad_null"] = [not i.get("w_mm"), not i.get("h_mm")]
                    if not any(it["pad_null"]):
                        self.regions.append({"id": i["id"], "c": uv, "half": [i["w_mm"] / 2, i["h_mm"] / 2], "hole": False})
            elif kind == "slot":
                w, l = i.get("w_mm"), i.get("l_mm")
                if not w:
                    raise No(f"interface {i['id']}: the slot width is not stated")
                if not l:
                    l = round(3 * w, 2)
                    ask.assume(f"{i['id']}.l_mm", l, "MY CHOICE: slot length not stated, three widths")
                if l < w:
                    raise No(f"interface {i['id']}: a slot {l:g} mm long cannot be {w:g} mm wide")
                al = i.get("along") or "u"
                if not i.get("along"):
                    ask.assume(f"{i['id']}.along", "u", "slot direction not stated")
                r.update(w_mm=w, l_mm=l, along=al)
                n, pts = int(i.get("count") or 1), [[0.0, 0.0]]
                if n > 1:                  # a row of slots: side by side unless the layout says otherwise
                    if i.get("points") or i.get("layout") in ("rect", "circle", "points"):
                        pts = points({**i, "d_mm": w}, ask)
                    else:
                        side = "dy" if al == "u" else "dx"
                        p = i.get(side) or i.get("dx") or i.get("dy")
                        if not p:
                            p = round(2 * w + wall, 2)
                            ask.assume(f"{i['id']}.{side}", p, "MY CHOICE: slot pitch not stated, two slot widths plus a wall")
                        pts = [[0.0, (j - (n - 1) / 2) * p] if side == "dy" else [(j - (n - 1) / 2) * p, 0.0] for j in range(n)]
                r["points"] = pts
                it.update(w=w, l=l, along=al, pts=pts, depth=i.get("depth_mm"))
                for p in pts:
                    c = [uv[0] + p[0], uv[1] + p[1]]
                    hu, hv = (abs(q) * (l - w) / 2 + w / 2 for q in turn(al))
                    self.regions.append({"id": i["id"], "c": c, "half": [hu + wall, hv + wall], "open": [hu, hv], "hole": True})
            elif kind == "cavity":
                it["depth"] = i.get("depth_mm")
                if i.get("d_mm"):
                    self.regions.append({"id": i["id"], "c": uv, "r": i["d_mm"] / 2 + wall, "hard": i["d_mm"] / 2 + wall, "hole": True})
                    it["d"] = float(i["d_mm"])
                else:
                    if not (i.get("w_mm") and i.get("l_mm")):
                        raise No(f"interface {i['id']}: the cavity needs its width and length")
                    it.update(w=float(i["w_mm"]), l=float(i["l_mm"]))
                    self.regions.append({"id": i["id"], "c": uv, "half": [it["w"] / 2 + wall, it["l"] / 2 + wall], "open": [it["w"] / 2, it["l"] / 2], "hole": True})
            else:
                raise No(f"interface {i['id']}: kind {kind!r} is not known")
            self.items.append(it)
        self._clashes()

    def _hole(self, it, n, u, v):
        """one drilled hole; a hole already on that centre with the same diameter is the same hole seen from the other face"""
        h = {"it": it, "u": u, "v": v, "d": it["d"], "depth": it["depth"], "n": n, "others": []}
        for o in self.holes:
            if math.hypot(o["u"] - u, o["v"] - v) < 1e-3:
                blind = o["depth"] or h["depth"]
                if abs(o["d"] - h["d"]) < 1e-3 and not blind:
                    o["others"].append(it)
                    return
                if not blind and not (o["it"]["tapped"] and it["tapped"] and o["it"]["same"] != it["same"]):
                    raise No(f"{o['it']['id']} ({o['d']:g} mm) and {it['id']} ({it['d']:g} mm) are both through holes on the same centre")
                h["stacked"] = o["stacked"] = True
        self.holes.append(h)

    def _clashes(self):
        """two openings that break into each other are a contradiction, unless they share a centre (stepped holes)"""
        cav = [(it, [it["d"] / 2] * 2 if "d" in it else [it["w"] / 2, it["l"] / 2]) for it in self.items if it["kind"] == "cavity"]
        for a, ha in cav:
            for b, hb in cav:
                if a is not b and a["same"] == b["same"] and (a["depth"] or 1e9) <= (b["depth"] or 1e9) and all(abs(a["uv"][j] - b["uv"][j]) + ha[j] <= hb[j] + EPS for j in (0, 1)):
                    raise No(f"the pocket {a['id']} lies wholly inside {b['id']}, which is deeper")
        R = [r for r in self.regions if r["hole"]]

        def half(r):
            return r["open"] if "open" in r else [r["hard"] - self.ask.wall] * 2
        for a in range(len(R)):
            for b in range(a):
                p, q = R[a], R[b]
                du, dv = abs(p["c"][0] - q["c"][0]), abs(p["c"][1] - q["c"][1])
                if math.hypot(du, dv) < 1e-3:
                    if "open" in p and "open" in q and not (all(x <= y for x, y in zip(p["open"], q["open"])) or all(x >= y for x, y in zip(p["open"], q["open"]))):
                        raise No(f"{p['id']} and {q['id']} cross each other on one centre")
                    continue
                if "r" in p and "r" in q:
                    hit = math.hypot(du, dv) < half(p)[0] + half(q)[0] - EPS
                else:
                    hp, hq = half(p), half(q)
                    gu, gv = du - hp[0] - hq[0], dv - hp[1] - hq[1]
                    round_ = [x for x in (p, q) if "r" in x]
                    if round_:                     # round against rectangle: distance from the centre to the rectangle
                        rr = half(round_[0])[0]
                        gu, gv = max(gu + rr, 0.0), max(gv + rr, 0.0)
                        hit = math.hypot(gu, gv) < rr - EPS
                    else:
                        hit = gu < -EPS and gv < -EPS
                if hit:
                    raise No(f"{p['id']} and {q['id']} cut into each other at ({p['c'][0]:g}, {p['c'][1]:g})")

    def _face_clashes(self):
        """pegs and contact faces need their own room: a peg beside an opening or another peg, a flat face under a peg or mostly cut away"""
        opening = [(r["id"], r["c"], r["open"] if "open" in r else [r["hard"] - self.ask.wall] * 2, "r" in r) for r in self.regions if r["hole"]]
        pegs = [it for it in self.items if it["kind"] == "boss"]
        for n, b in enumerate(pegs):
            R = b["d"] / 2
            for o in pegs[:n]:
                if o["same"] == b["same"] and math.hypot(o["uv"][0] - b["uv"][0], o["uv"][1] - b["uv"][1]) < R + o["d"] / 2:
                    raise No(f"the pegs {o['id']} and {b['id']} stand in the same place")
            for iid, c, h, rnd in opening:
                du, dv = abs(c[0] - b["uv"][0]), abs(c[1] - b["uv"][1])
                if max(du, dv) < 1e-3 and rnd:
                    if h[0] + self.ask.wall > R + EPS:
                        raise No(f"{iid} leaves no {self.ask.wall:g} mm wall in the peg {b['id']}")
                elif math.hypot(du, dv) < h[0] + R if rnd else math.hypot(max(du - h[0], 0), max(dv - h[1], 0)) < R:
                    raise No(f"{iid} cuts into the peg {b['id']}")
        for a in [it for it in self.items if it["kind"] == "pad"]:
            i = a["i"]
            h = [i["d_mm"] / 2] * 2 if i.get("d_mm") else [i["w_mm"] / 2, i["h_mm"] / 2]
            for b in pegs:
                du, dv, R = abs(a["uv"][0] - b["uv"][0]), abs(a["uv"][1] - b["uv"][1]), b["d"] / 2
                within = math.hypot(du, dv) + R < h[0] if i.get("d_mm") else du + R < h[0] and dv + R < h[1]
                apart = math.hypot(du, dv) >= h[0] + R if i.get("d_mm") else math.hypot(max(du - h[0], 0), max(dv - h[1], 0)) >= R
                if b["same"] == a["same"] and not within and not apart:
                    raise No(f"the peg {b['id']} stands in the contact face {a['id']}")
            n = lost = 0
            for x in range(-10, 11):
                for y in range(-10, 11):
                    if i.get("d_mm") and x * x + y * y > 100:
                        continue
                    n, q = n + 1, (a["uv"][0] + x / 10 * h[0], a["uv"][1] + y / 10 * h[1])
                    lost += any(math.hypot(q[0] - c[0], q[1] - c[1]) < g[0] if rnd else abs(q[0] - c[0]) < g[0] and abs(q[1] - c[1]) < g[1] for _, c, g, rnd in opening)
            if lost > 0.6 * n:                # MY CHOICE: a contact face with more than 60 % of it cut away is a contradiction
                raise No(f"the openings take {100 * lost / n:.0f} % of the contact face {a['id']}")

    def fill_pads(self, full):
        """sizes for pads the request leaves open. full = (w, h, centre) of a stated outline, or None"""
        for it in self.items:
            if it["kind"] != "pad" or "pad_null" not in it or not any(it["pad_null"]):
                continue
            whole = full and it["role"] != "load" and len(it["null"]) == 2
            for key, null, j in (("w_mm", it["pad_null"][0], 0), ("h_mm", it["pad_null"][1], 1)):
                if null:
                    v = full[j] if whole else min(20.0, full[j]) if full else 20.0
                    it["i"][key] = round(v, 4)
                    self.ask.assume(f"{it['id']}.{key}", round(v, 4), "contact size not stated, the whole stated face" if whole else "MY CHOICE: contact size not stated, 20 mm or the whole face if that is smaller")
            if whole:
                it["uv"] = list(full[2])
            self.regions.append({"id": it["id"], "c": it["uv"], "half": [it["i"]["w_mm"] / 2, it["i"]["h_mm"] / 2], "hole": False})
        self._face_clashes()

    def extent(self, key="r"):
        """(u0, v0, u1, v1) of the material the interfaces need; key "hard" = the least that still leaves a wall"""
        B = [(r["c"][0] - h[0], r["c"][1] - h[1], r["c"][0] + h[0], r["c"][1] + h[1]) for r in self.regions for h in [r["half"] if "half" in r else [r[key]] * 2]]
        return (min(b[0] for b in B), min(b[1] for b in B), max(b[2] for b in B), max(b[3] for b in B)) if B else None

    def thin(self, span):
        """(lowest, highest) thickness worth searching, from walls, screw heads, threads and, with no load stated, handling stiffness"""
        ask = self.ask
        lo = max(ask.wall, self.t_min)
        for it in self.items:
            if it.get("head_h"):
                lo = max(lo, it["head_h"] + (ask.wall if it["head"]["cbore"] else CSK_LAND))
            if it.get("tapped") and it.get("screw"):
                lo = max(lo, 0.8 * SCREWS[it["screw"]]["d"])      # MY CHOICE: 0.8 d of thread, about the height of a plain nut
            if it.get("depth"):
                lo = max(lo, it["depth"] + ask.wall)
        if not ask.loads and self.t_pin is None:
            h = round(span / 50, 2)
            if h > lo:
                lo = h
                ask.assume("min_thickness", h, "MY CHOICE: no load stated, so at least 1/50 of the span to stay stiff in handling")
        hi = min(max(12.0, 3 * lo, min(0.4 * span, 60.0)), self.t_max)
        if ask.process in FLAT:
            hi = min(hi, MAX_LASER_T)
        return lo, hi

    def bore_need(self, it):
        """thickness a bore's stated length asks for: a pocket over it takes its depth away from the bore"""
        L = it["i"].get("min_length_mm") if it["kind"] == "bore" else None
        if not L:
            return 0.0
        over = 0.0
        for c in self.items:
            if c["kind"] == "cavity" and c["depth"]:
                h = [c["d"] / 2] * 2 if "d" in c else [c["w"] / 2, c["l"] / 2]
                if all(abs(c["uv"][j] - it["uv"][j]) < h[j] for j in (0, 1)):
                    over += c["depth"]
        return float(L) + over

    def check_pinned(self, t):
        """a stated thickness that the screw heads or blind holes do not fit in"""
        for it in self.items:
            if it.get("head_h", 0) > t - 0.1:
                raise No(f"{it['id']}: the screw head needs {it['head_h']:g} mm of depth but the part is {t:g} mm thick")
            if it.get("depth") and it["depth"] > t + EPS:
                raise No(f"{it['id']}: {it['depth']:g} mm deep does not fit in {t:g} mm")

    def cuts(self, t, total_q=None, layer=None):
        """hole_at, slot and pocket features for everything that is cut, with t the thickness (number or expression). total_q(item) gives the far
        end of a hub at a hole's own centre when it is thicker than the part; layer(hole, item) the (q, thickness) of the flange a hole goes through
        when that is not the whole part."""
        F, out = self.frame, []
        for h in self.holes:
            it, top, low = h["it"], (total_q(h) if total_q else t), 0.0
            for b in self.items:                              # a hole on the axis of a peg starts at the tip of the peg
                if b["kind"] == "boss" and math.hypot(b["uv"][0] - h["u"], b["uv"][1] - h["v"]) < 1e-3:
                    top, low = (top, -b["length"]) if b["same"] else (add(top, b["length"]), low)
                    if any(x["head_h"] for x in [it] + h["others"]):
                        raise No(f"{it['id']}: a sunk screw head on the axis of the peg {b['id']}")
            sunk = [x for x in [it] + h["others"] if x["head_h"]]
            hid = f"{it['id']}_{h['n']}"
            if layer and not h["depth"] and layer(h, it):
                for x in {id(x): x for x in [it] + h["others"]}.values():
                    lo, dq = layer(h, x)
                    out.append(F.hole(hid if x is it else f"{x['id']}_{h['n']}", h["u"], h["v"], h["d"], add(lo, dq) if x["same"] else lo, -1 if x["same"] else 1, dq, x["head"]))
                continue
            if h["depth"]:
                out.append(F.hole(hid, h["u"], h["v"], h["d"], low if it["same"] else top, 1 if it["same"] else -1, h["depth"]))
            elif h.get("stacked") and it["tapped"]:           # two threads meeting on one axis: each goes half way, less a wall
                out.append(F.hole(hid, h["u"], h["v"], h["d"], low if it["same"] else top, 1 if it["same"] else -1, emin(2 * h["d"], sub(mul(0.5, t), self.ask.wall / 2))))
            else:
                hd = sunk[0] if sunk else it                  # the head is on the face away from the contact face
                out.append(F.hole(hid, h["u"], h["v"], h["d"], top if hd["same"] else low, -1 if hd["same"] else 1, None, hd["head"]))
        for it in self.items:
            if it["kind"] == "slot":
                dp = it["depth"] or t
                q0 = 0.0 if it["same"] else sub(t, dp)
                for n, p in enumerate(it["pts"]):
                    out.append(F.hull(f"{it['id']}_{n}", slot_circles(it["uv"][0] + p[0], it["uv"][1] + p[1], it["w"], it["l"], it["along"]), q0, dp, "cut"))
            if it["kind"] == "cavity":
                dp = it["depth"] or t
                q0 = 0.0 if it["same"] else sub(t, dp)
                if "d" in it:
                    out.append(F.hull(it["id"], [[*it["uv"], it["d"]]], q0, dp, "cut"))
                else:
                    r = 0.0 if it["depth"] in (None, t) and self.ask.process != "cnc" else milled_r((it["w"], it["l"]), dp, self.ask.process)
                    if r:
                        self.ask.assume(f"{it['id']}.corner_r", r, "inside corners of a milled opening")
                    out.append(F.rrect(it["id"], *it["uv"], it["w"], it["l"], r, q0, dp, "cut"))
        return out

    def faces(self, t, hubs=None):
        """{id: resolved interface with normal and at} for the candidate; hubs {id: q of its far face}"""
        out = {}
        for it in self.items:
            q = 0.0 if it["same"] else (hubs or {}).get(it["id"], t)
            out[it["id"]] = {**it["i"], "at": self.frame.xyz(it["uv"][0], it["uv"][1], self.frame.w(q))}
        return out


def keepout_cuts(ask, frame, u0, v0, u1, v1, q1, regions):
    """boxes to cut where a keep-out crosses the part's block (u0..u1, v0..v1, q 0..q1, numbers or expressions); skipped where they miss. A keep-out
    on material an interface needs cannot be met."""
    out = []
    for n, kb in enumerate(ask.spec.get("keepouts") or []):
        lo, hi = [min(a, b) for a, b in zip(kb["min"], kb["max"])], [max(a, b) for a, b in zip(kb["min"], kb["max"])]
        a, b = (lo[frame.u], lo[frame.v]), (hi[frame.u], hi[frame.v])
        q = sorted((-frame.s * (lo[frame.k] - frame.w0), -frame.s * (hi[frame.k] - frame.w0)))
        if q[1] <= EPS:
            continue
        for r in regions:
            h = r.get("half") or [r["hard"]] * 2
            if q[0] < ask.wall and all(r["c"][j] - h[j] < b[j] - EPS and r["c"][j] + h[j] > a[j] + EPS for j in (0, 1)):
                raise No(f"keep-out {n + 1}{' (' + kb['why'] + ')' if kb.get('why') else ''} covers material that {r['id']} needs")
        gap = emin(sub(emin(u1, b[0]), emax(u0, a[0])), sub(emin(v1, b[1]), emax(v0, a[1])), sub(emin(q1, q[1]), max(q[0], 0.0)))
        if isnum(gap) and gap <= EPS:
            continue
        q0 = max(q[0], 0.0)
        r = 0.0 if ask.process in ("fdm", *FLAT) else max(TOOL_R, (q[1] - q0 if isnum(q1) and q[1] < q1 else q1 if isnum(q1) else 12.0) / 11.5)
        g = 0.3 * r                   # rounded by r and grown by 0.3 r, so that no material is left in the corners of the keep-out
        out.append(frame.rrect(f"keepout_{n}", (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, max(b[0] - a[0], 2 * r) + 2 * g, max(b[1] - a[1], 2 * r) + 2 * g, r, q0, q[1] - q0, "cut", **({} if isnum(gap) else {"skip_if": gap})))
    return out


def outline_rounding(ask):
    """(corner radius or None, edge chamfer or None) from the stated corner radius, fillet and chamfer"""
    f = ask.feature("corner_radius", "fillet")
    r = [x for x in (ask.dim("corner_radius"), ask.dim("fillet_r", "fillet_radius"), f.get("value_mm") if f else None) if x]
    if f and not r:
        r = [2.0]
        ask.assume("fillet_r", 2.0, "MY CHOICE: fillet stated without a size")
    if len({round(x, 6) for x in r}) > 1:
        raise No(f"a corner radius and a fillet of different sizes ({' and '.join(f'{x:g}' for x in r)} mm) are stated; this family has one corner radius")
    c = ask.feature("chamfer")
    ch = [x for x in (ask.dim("chamfer"), c.get("value_mm") if c else None) if x]
    if c and not ch:
        ch = [0.5]
        ask.assume("chamfer", 0.5, "MY CHOICE: chamfer stated without a size")
    if r:
        ask.assume("corner_radius_on", "the outline corners", "which edges the radius goes on is not stated")
    return (r[0] if r else None), (ch[0] if ch else None)


LEAN = ("W", "H", "OD", "e")          # an outline stays as small as what it carries allows, and only the thickness is searched, unless nothing holds there (run.py, climb)
CUTOUTS = {"plate_pocketed": 1.25, "plate_frame": 1.25, "plate_hull": 1.1}          # milled: what pockets or windows must save in weight to be worth cutting. MY CHOICE


def candidate(cid, family, why, pars, features, interfaces, walls, flat, ask, extra=()):
    lean = {k: pars.free[k][0] for k in LEAN if isinstance(pars.free.get(k), list)} if set(pars.free) - set(LEAN) and family in ("plate", "round") else {}
    return {**({"lean": lean} if lean else {}), **({"effort": CUTOUTS[cid]} if cid in CUTOUTS and ask.process in ("cnc", None) else {}), "id": cid, "family": family, "why": why, "design": {"params": dict(pars.p), "features": features}, "free": dict(pars.free), "interfaces": interfaces,
            "walls": list(walls), "flat": flat, "assumed": list(ask.assumed) + list(extra)}


def reason(plan, spec):
    """match() for a family whose plan(spec) raises No"""
    try:
        plan(spec)
    except No as e:
        return str(e)
    return None
