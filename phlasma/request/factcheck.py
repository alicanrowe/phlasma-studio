"""The second reading held against the finished part (CONTRACT.md section 6): every fact becomes at least one row, measured on the solid, whichever way the part lies.

    fact_rows(solid_or_step, facts, spec, cand, params, result=None) -> rows        also as judge.fact_rows

Geometry facts see only the solid: never the feature tree, the parameters or the spec. The one exception is a bore that the spec calls a clearance fit, which may be larger than its nominal size by the
judge's own allowance; the row says so. Load, limit, material and process facts are compared with what the judge was given to apply (`spec`, and `result`, the judge's answer, when there is one): a load
that was dropped, made smaller, put nearer or turned the wrong way fails. A fact of an unknown kind, a key this module does not know, and a size word without a table are failed rows that say "not
measurable". Nothing is skipped in silence.

What a row cannot know: that the hole of the right size is the one the writer meant. Facts are matched by size, count and arrangement, not by name. And "60 mm from the
edge" is met when any edge is 60 mm away: a hole off centre in one direction only still has such an edge in the other. The facts have no word for "centred"."""
import itertools
import math
import re

import numpy as np

from ..cad.threads import tap_drill
from . import matdb
from . import schema as S
from .measure import Measured, basis

FTOL = 0.1                # mm. MY CHOICE: the judge's 0.05 plus 0.05 for a reader who rounds an inch size to one decimal
ATOL = 0.5                # degrees, MY CHOICE
WIDE = 0.03               # a wall counts for a `thickness` fact when its two faces are at least this share of the part's surface. MY CHOICE: a lip or a rib's end is not "the thickness"

# major diameter, threads per inch (coarse, fine): en.wikipedia.org/wiki/Unified_Thread_Standard (read 1 Jan 2027). Then the clearance hole from the tightest close fit to the widest loose fit, inch.
# Upper end up to 1/4: ASME B18.2.8, largest hole of the loose class, omnicalculator.com/construction/clearance-hole (read; the standard itself was not); 1/4 agrees with eng-tips.com thread 523458 (extract).
# Lower end: efunda.com/designstandards/screws/tapdrill.cfm (read), close drills, a little tighter than B18.2.8's close class (#10 .206, 1/4 .266).
# Over 1/4 no inch table could be read, for the wide end: None takes the clearance of the nearest ISO 273 size, fine to coarse. MY CHOICE
INCH = {"#2": (.086, (56, 64), .089, .126), "#4": (.112, (40, 48), .116, .156), "#5": (.125, (40, 44), .1285, .184), "#6": (.138, (32, 40), .144, .197), "#8": (.164, (32, 36), .1695, .225),
        "#10": (.190, (24, 32), .196, .250), "#12": (.216, (24, 28), .221, None), "1/4": (.25, (20, 28), .257, .311), "5/16": (.3125, (18, 24), .323, .373), "3/8": (.375, (16, 24), .386, .438),
        "7/16": (.4375, (14, 20), .4531, .5), "1/2": (.5, (13, 20), .5305, .625), "5/8": (.625, (11, 18), .6562, .754), "3/4": (.75, (10, 16), .7812, .926), "7/8": (.875, (9, 14), .9062, 1.051),
        "1": (1.0, (8, 12), 1.0312, 1.181)}          # the close column: tap-drill charts, and from 1/2 up the size and 1/32 in, as shops drill it. The last: INCH_ROOM's loosest
# smallest and largest hole of the close, normal and loose class, inch: ASME B18.2.8-1999 (R2017), Table 1a in Machinery's Handbook 31, p. 1741, online.flippingbook.com/view/954046886/284 (read 2 Jan 2027)
INCH_ROOM = {"#2": ((.094, .098), (.102, .108), (.116, .126)), "#4": ((.120, .124), (.128, .135), (.144, .156)), "#5": ((.141, .146), (.156, .163), (.172, .184)), "#6": ((.154, .159), (.170, .177), (.185, .197)),
             "#8": ((.180, .185), (.196, .203), (.213, .225)), "#10": ((.206, .211), (.221, .228), (.238, .250)), "1/4": ((.266, .272), (.281, .290), (.297, .311)),
             "5/16": ((.328, .334), (.344, .354), (.359, .373)), "3/8": ((.391, .397), (.406, .416), (.422, .438)), "7/16": ((.453, .460), (.469, .479), (.484, .500)), "1/2": ((.531, .538), (.562, .572), (.609, .625)),
             "5/8": ((.656, .663), (.688, .698), (.734, .754)), "3/4": ((.781, .789), (.812, .824), (.906, .926)), "7/8": ((.906, .914), (.938, .950), (1.031, 1.051)), "1": ((1.031, 1.039), (1.094, 1.106), (1.156, 1.181))}

FLAT = 0.35               # a part is a flat one when its thickness is at most this share of its width. MY CHOICE
REACH_OVER = 0.10         # MY CHOICE
_OUT = re.compile(r"\b(stick\w*|stuck|stand\w*|project\w*|protrud\w*|reach\w*|extend\w*|hang\w*|jut\w*)\b.{0,20}?\bout\b|\b(projects?|projecting|protrudes?|protruding|reach(es|ing)?|overhang\w*)\b|\bout from\b|\b(from|off) (the|a|an|its) (\w+ )?wall\b", re.I)
_FOR = re.compile(r"\bfor (a|an|the|my|our|its)?\s?(?:[\w./\"-]+ ){0,3}?(pins?|balls?|rods?|shafts?|bolts?|screws?|dowels?|axles?|studs?|magnets?|pipes?|tubes?|cables?|rope|spindle|shackles?|clevis)\b|\b(split|cotter|hitch|clevis|shackle) ?pins?\b", re.I)
_GROUP = re.compile(r"\b(pattern|group|set|block|cluster)s?\b")


class Unmeasurable(Exception):
    pass


def _f(v):
    return f"{v:.4g}"


# ---------------------------------------------------------------- what a size word means
def screw_range(word, thread=False):
    """(low, high, words) for the hole of a screw named in a request: clearance, or the plain hole a thread is modelled as"""
    from .judge import SCREWS
    if thread:
        try:                                                     # a full callout: the drill cad/threads.py gives the modeller, and the plain hole at the thread's minor diameter
            t = tap_drill(word)
        except ValueError:
            t = None                                             # "#8" or "1/4" without threads per inch: below
        if t:
            pipe = bool(re.search(r"npt|^(g|r)", str(word).strip(), re.I))
            a, d, p = t["major_mm"], t["drill_mm"], t["pitch_mm"]
            return d - 0.15 if pipe else min(a - 1.0825 * p, d), d + 0.1 if pipe else max(a - 0.85 * p, d), f"{t['callout']} tapping drill"
    w = str(word).strip().lower().replace("″", '"').replace(" ", "")
    m = re.match(r"m(\d+(?:\.\d+)?)(?:x(\d+(?:\.\d+)?))?", w)
    if m:
        d = float(m[1])
        if thread:
            raise Unmeasurable(f"no thread pitch on record for {word!r}")
        if d not in SCREWS:
            raise Unmeasurable(f"no clearance hole on record for M{d:g}")
        return SCREWS[d][0], SCREWS[d][2], f"M{d:g} clearance, ISO 273 fine to coarse"
    if (g := re.match(r"(\d{1,2})-(\d\d)$", w)) and (g[1], g[2]) in {("2", "56"), ("4", "40"), ("5", "40"), ("6", "32"), ("8", "32"), ("8", "36"), ("10", "24"), ("10", "32"), ("12", "24"), ("12", "28")}:          # "10-32" is number ten, not one inch
        w = "#" + w
    m = re.match(r"(#\d+|\d+/\d+|1)(?:\"|in|inch)?(?:-(\d+))?", w if w.startswith("#") or "/" in w else ("#" + w.removeprefix("no.")) if w.startswith("no.") else w)
    if m and m[1] in INCH:
        D, tpi, close, free = INCH[m[1]]
        if thread:
            n = [int(m[2])] if m[2] else tpi                     # pitch coarse or fine when none is named
            return min(D - 1.0825 / k for k in n) * 25.4, max(D - 0.85 / k for k in n) * 25.4, f"{m[1]} tapping drill"
        near = min(SCREWS, key=lambda k: abs(k - D * 25.4))
        lo = close * 25.4 if close else D * 25.4 + SCREWS[near][0] - near
        hi = free * 25.4 if free else D * 25.4 + SCREWS[near][2] - near
        return lo, hi, f"{m[1]} clearance, close to loose fit, " + ("ASME B18.2.8" if free else f"the clearance ISO 273 gives M{near:g}")
    m = re.match(r"(\d+(?:\.\d+)?)(?:mm)?$", w)
    if m and not thread:                                         # "4 mm screws"
        return screw_range("M" + m[1])
    raise Unmeasurable(f"no hole size on record for {word!r}")


def _range(f, key="mm", tol=FTOL):
    """(low, high, words) of a value or a range in a fact"""
    v, a, b = f.get(key), f.get(key + "_min", f.get(key.replace("_mm", "") + "_min")), f.get(key + "_max", f.get(key.replace("_mm", "") + "_max"))
    if v is not None:
        return float(v) - tol, float(v) + tol, f"{_f(float(v))} mm"
    if b is not None and a and str(f.get("why") or "").strip().lower() == "fit":          # the size of the thing that goes in, or over, and the play the reader was told to allow: a bigger thing takes more. MY CHOICE
        if re.search(r"\bstraddl\w*|\bclears?\b|\bclearance\b|\bbridg\w*|\bspans?\b|\bgo(es)? (over|round|around)\b|\bhooks? (over|on)\b", str(f.get("quote") or ""), re.I):
            b = max(float(b), 1.25 * float(a) + 1)
        b = max(float(b), 1.05 * float(a) + 0.5)
        if re.search(r"\b(bolts?|cap screws?|screws?|studs?)\b", str(f.get("quote") or ""), re.I):          # the usual clearance hole: 1/16 in over an inch bolt, a tenth over a metric one. MY CHOICE
            b = max(float(b), float(a) + 1.65, 1.1 * float(a))
    if a is None and b is None:
        return None
    return (-math.inf if a is None else float(a) - tol), (math.inf if b is None else float(b) + tol), ("at least " + _f(a) if b is None else "at most " + _f(b) if a is None else f"{_f(a)} to {_f(b)}") + " mm"


def _hole_size(f):
    r = _range(f, "d_mm") if f.get("d_mm") is not None or f.get("d_min") is not None or f.get("d_max") is not None else None
    th = f.get("thread")
    if th and str(th).lower() not in ("none", "false", "no"):
        t = str(th) if re.search(r"\d", str(th)) else f.get("screw")
        if t:
            lo, hi, w = screw_range(t, True)
            return lo - 0.03, hi + 0.03, w
        if r is None:
            raise Unmeasurable("a thread without a size")
    if r:
        return r
    if f.get("screw"):
        lo, hi, w = screw_range(f["screw"])
        return lo - 0.03, hi + 0.03, w
    return None


# ---------------------------------------------------------------- reading the part
class _Part:
    def __init__(self, M):
        self.M = M
        self.runs = self._runs()

    def _runs(self):
        """holes as a person counts them: one per axis and diameter. Pieces of one bolt line (the prongs of a clevis) are kept in `n`"""
        out = []
        for h in self.M.holes():
            for r in out:
                if abs(h["d"] - r["d"]) < 2e-3 and abs(h["axis"] @ r["axis"]) > 1 - 1e-6 and np.linalg.norm(h["at"] - r["at"]) < 0.02:
                    r["n"].append(h)
                    break
            else:
                out.append({"d": h["d"], "axis": h["axis"], "at": h["at"], "n": [h]})
        return out

    def holes(self, rng):
        return [r for r in self.runs if rng is None or rng[0] <= r["d"] <= rng[1]]

    def opened(self, rng):
        """round holes that a slot has broken into (a keyhole, a hole with a slit): more than a half round, so the round end of a slot is not one"""
        return [{"d": c["d"], "axis": c["axis"], "at": c["at"], "n": [c]} for c in self.M.cyls if c["kind"] == "hole" and 185 < c["arc_deg"] <= 350 and (rng is None or rng[0] <= c["d"] <= rng[1])]

    def through(self, r):
        """every piece ends in the open: looked at together with the smaller or larger holes it runs into"""
        M, ok = self.M, True
        line = [c for c in M.holes() if abs(c["axis"] @ r["axis"]) > 1 - 1e-6 and np.linalg.norm(c["at"] - r["at"]) < 0.02]
        for h in r["n"]:
            joined = [h]
            grew = True
            while grew:
                more = [c for c in line if not any(c is j for j in joined) and any(min(abs(c["lo"] - j["hi"]), abs(c["hi"] - j["lo"])) < max(c["d"], j["d"]) / 2 for j in joined)]
                grew = bool(more)
                joined += more
            ok &= not any("closed" in (c.get("ends") or [M._end(c, c["lo"], -1), M._end(c, c["hi"], 1)]) for c in joined)
        return ok

    def length(self, r):
        return max(h["length"] for h in r["n"])

    def bores(self):
        """round inside faces of a half round and over, and holes with flats: arcs about one axis, 90 degrees in all, that face each other"""
        out = []
        for c in self.M.cyls:
            if c["kind"] != "hole":
                continue
            ok = c["arc_deg"] >= 180
            if not ok and c["arc_deg"] >= 90 and len(c["faces"]) > 1:
                mids = [np.array(tuple(f.position_at(0.5, 0.5)), float) - c["at"] for f in c["faces"]]
                mids = [m - c["axis"] * (m @ c["axis"]) for m in mids]
                ok = any(a @ b < -0.9 * np.linalg.norm(a) * np.linalg.norm(b) for a, b in itertools.combinations(mids, 2))
            if ok:
                out.append(c)
        return out

    def rounds(self):
        """outside diameters: a round of 150 degrees and over, or the outermost round faces about an axis (the tips of a gear, a wheel's rim cut by slots)"""
        bs = [c for c in self.M.cyls if c["kind"] == "boss"]
        out = [b for b in bs if b["arc_deg"] >= 150]
        for b in bs:
            if b["arc_deg"] < 150:
                u, v = basis(b["axis"])
                if all(abs(self.M.extent(e) - b["d"]) < max(FTOL, 0.01 * b["d"]) for e in (u, v)):
                    out.append(b)
        return out

    def taper_ends(self):
        """the diameters at the two ends of outside tapers: "50 mm at the fat end, 30 mm at the other" """
        return [d for c in self.M.cones if c.get("outside") for d in (c["d_max"], c["d_min"]) if d > 0]

    def balls(self):
        """the diameters of outside faces that bulge: a ball, a knob"""
        out = []
        for f in self.M.faces:
            if f.geom_type.name in ("SPHERE", "REVOLUTION", "TORUS"):
                s = sorted(tuple(f.bounding_box().size), reverse=True)
                if abs(s[0] - s[1]) < 0.02:
                    out.append(s[0])
        return out

    def ring_slots(self):
        """curved slots: an inner and an outer round wall about one axis that face each other across air, neither going all round -> [{"w", "r" (centre line), "axis", "at"}]"""
        out = []
        for a, b in itertools.product([c for c in self.M.cyls if c["kind"] == "hole" and c["arc_deg"] < 350], [c for c in self.M.cyls if c["kind"] == "boss" and c["arc_deg"] < 350]):
            w = (a["d"] - b["d"]) / 2
            if w > 0.5 and abs(a["axis"] @ b["axis"]) > 1 - 1e-6 and np.linalg.norm(a["at"] - b["at"]) < 0.02 and min(a["hi"], b["hi"]) - max(a["lo"], b["lo"]) > 0.1:
                r, m = (a["d"] + b["d"]) / 4, a["mid"] + b["mid"]
                if np.linalg.norm(m) < 0.5:
                    continue
                m, z = m / np.linalg.norm(m), (max(a["lo"], b["lo"]) + min(a["hi"], b["hi"])) / 2
                p = a["at"] + a["axis"] * (z - float(a["at"] @ a["axis"]))
                if [self.M.inside(p + m * x) for x in (r, r + w / 2 + 0.05, r - w / 2 - 0.05)] == [False, True, True]:
                    out.append({"w": w, "r": r, "axis": a["axis"], "at": a["at"]})
        return out

    def round_lengths(self, b, groove=False):
        """a round's own length, and its length up to the flat ends past an edge break of 3 mm at most"""
        ends = [[], []]
        for p in self.M.planes:
            c = float(p["n"] @ b["axis"])
            if abs(c) > 1 - 1e-6:
                w = p["w"] * c
                for k, e in enumerate((b["lo"], b["hi"])):
                    if 0 <= (w - e) * (1 if k else -1) <= 3:
                        ends[k].append(w)
        out = [b["length"]] + [y - x for x in ends[0] + [b["lo"]] for y in ends[1] + [b["hi"]]]
        same = [c for c in self.M.cyls if c["kind"] == b["kind"] and abs(c["d"] - b["d"]) < 2e-3 and c["arc_deg"] > 350 and abs(c["axis"] @ b["axis"]) > 1 - 1e-6 and np.linalg.norm(np.cross(c["at"] - b["at"], b["axis"])) < 0.02]
        if len(same) > 1:                                        # a hub that an arm runs into: it stands out on both sides and is one round through the arm
            z = sorted(x for c in same for x in (float(c["at"] @ b["axis"]) + s * float(c["axis"] @ b["axis"]) for s in (c["lo"] - float(c["at"] @ c["axis"]), c["hi"] - float(c["at"] @ c["axis"]))))
            u, v = basis(b["axis"])
            foot = b["at"] - b["axis"] * float(b["at"] @ b["axis"])
            r, line = b["d"] / 2 - 0.1, np.linspace(z[0] + 0.1, z[-1] - 0.1, 9)
            if all(self.M.inside(foot + b["axis"] * t + r * (math.cos(a) * u + math.sin(a) * v)) for t in line for a in (0.4, 2.5, 4.6)):
                out.append(z[-1] - z[0])
            elif groove:
                out.append(z[-1] - z[0])                         # "7/8 OD, 1/2 long, groove round the middle": the groove does not make it two rounds
        return out

    def walls(self):
        """{thickness: share of the part's surface}, equal ones added up"""
        out = {}
        for w in self.M.walls() + self.M.round_walls():
            k = next((t for t in out if abs(t - w["t"]) < 0.02), w["t"])
            out[k] = out.get(k, 0.0) + 2 * w["area"] / self.M.area
        return out

    def frames(self):
        D = self.M.directions()
        fr = [(np.eye(3)[0], np.eye(3)[1], np.eye(3)[2])]
        lone = list(D)
        for i, j in itertools.combinations(range(len(D)), 2):
            a, b = D[i], D[j]
            if abs(a @ b) < 1e-6:
                fr.append((a, b, np.cross(a, b)))
                lone = [x for x in lone if x is not a and x is not b]
        fr += [(a, *basis(a)) for a in lone]                     # a turned part has one direction of its own
        return fr


# ---------------------------------------------------------------- the rows
class _Checker:
    def __init__(self, M, facts, spec, cand, params, result):
        self.P, self.M, self.facts, self.spec, self.cand, self.params, self.result = _Part(M), M, facts, spec or {}, cand or {}, {**(((result or {}).get("detail") or {}).get("params") or {}), **(params or {})}, result          # the family's own fixed sizes too: where a load acts may be worked out from them
        self.rows = []

    def add(self, f, name, ok, value, limit, op, unit, method, plain, assumes=""):
        from .judge import row
        r = row(f"{self.tag(f)}: {name}", value, limit, op, unit, "fact", method, assumes, plain, ok=ok)
        if not r["ok"] and r["margin"] >= 1:
            r["margin"] = 0.0
        self.put(f, r)

    def near(self, f, name, got, rng, method, plain, unit="mm", assumes=""):
        """a row for the candidate value nearest to a (low, high, words) range. got: list of measured values"""
        lo, hi, words = rng
        if not len(got):
            return self.add(f, name, False, 0, 1, ">=", "", f"wanted {words}; nothing of that kind in the part. {method}", plain, assumes)
        off = [max(lo - g, g - hi, 0.0) for g in got]
        k = int(np.argmin(off))
        # the value shown is the distance from the middle of a two-sided range, else the value itself
        if math.isfinite(lo) and math.isfinite(hi):
            mid, half = (lo + hi) / 2, (hi - lo) / 2
            self.add(f, name, off[k] <= 1e-9, abs(got[k] - mid), half, "<=", unit, f"measured {_f(got[k])} for {words}. {method}", plain, assumes)
        else:
            self.add(f, name, off[k] <= 1e-9, got[k], lo if math.isfinite(lo) else hi, ">=" if math.isfinite(lo) else "<=", unit, f"wanted {words}. {method}", plain, assumes)

    def cannot(self, f, why):
        self.add(f, "not measurable", False, 0, 1, ">=", "", "not measurable: " + why, "Could this be checked?")

    def put(self, f, r):
        names = {x["name"] for x in self.rows}
        base, k = r["name"], 2
        while r["name"] in names:
            r["name"], k = f"{base} ({k})", k + 1
        r["quote"], r["fact"] = f.get("quote"), f.get("_i")
        r["fact_plain"] = f.get("_say")
        self.rows.append(r)

    def tag(self, f):
        return f"fact {f['_i'] + 1} {f['_kind']}"

    # ---- run
    def run(self):
        d = self.facts if isinstance(self.facts, dict) else {"facts": self.facts}
        fs = d.get("facts")
        for k, say in (("contradictions", "the facts reading found a contradiction"), ("vague", "the facts reading calls the request vague"), ("not_one_part", "the facts reading does not see one part")):
            if d.get(k):
                self.add({"_i": -1, "_kind": k}, "none", False, 0, 1, ">=", "", f"{say}: {d[k]}", "Does the request describe one clear part?")
        if not isinstance(fs, list) or not fs:
            self.add({"_i": -1, "_kind": "list"}, "facts were read", False, 0, 1, ">=", "", "the facts reading holds no facts, so the part cannot be held against it", "Was the request read a second time?")
            return self.rows
        self.fs = []
        for i, f in enumerate(fs):
            if not isinstance(f, dict):
                self.cannot({"_i": i, "_kind": "?"}, "not an object")
                continue
            f = dict(f)
            f["_kind"] = str(f.get("fact") or f.get("kind") or "?")
            f["_i"] = i
            f["_say"] = f["_kind"] + ": " + ", ".join(f"{k} {v}" for k, v in f.items() if k not in ("fact", "kind", "quote") and not k.startswith("_") and v is not None)
            self.fs.append(f)
        done, sizes = [], [f for f in self.fs if f["_kind"] == "size"]
        for f in self.fs:
            k, n0 = f["_kind"], len(self.rows)
            same = next((g for g in done if all(g.get(a) == f.get(a) for a in {*g, *f} if a not in ("quote", "_i"))), None)
            if same is not None:
                self.add(f, "said twice", True, 1, 1, ">=", "", f"the same as fact {same['_i'] + 1}, checked there", "Is this covered?")
                continue
            done.append(f)
            odd = sorted(a for a, v in f.items() if v is not None and not a.startswith("_") and a not in KEYS.get(k, ()) + ("fact", "kind", "quote", "why", "note"))
            try:
                if k not in KEYS:
                    raise Unmeasurable(f"no check for a fact of kind {k!r}")
                if k == "size":
                    if f is sizes[0]:
                        self.sizes(sizes)
                else:
                    getattr(self, "f_" + k)(f)
            except Unmeasurable as e:
                self.cannot(f, str(e))
            except (TypeError, ValueError, KeyError, AttributeError) as e:
                self.cannot(f, f"the fact does not have the form of CONTRACT.md section 6 ({type(e).__name__}: {str(e)[:120]})")
            if odd:
                self.cannot(f, f"no check for {', '.join(odd)}")
            if len(self.rows) == n0 and k != "size":
                self.cannot(f, "nothing was checked")
        for f in sizes:
            if not any(r["fact"] == f["_i"] for r in self.rows):
                self.cannot(f, "nothing was checked")
        return self.rows

    # ---- geometry
    def sizes(self, fs):
        """overall sizes, all at once: length, width and height have to be three different directions of one frame, or 50 x 50 would pass on a 50 x 30 part"""
        M, box, twice = self.M, [], []
        for f in fs:
            rng, which = _range(f), str(f.get("which") or "any")
            if rng is None:
                self.cannot(f, "a size without a value")
            elif which == "diameter":
                self.near(f, "overall diameter", [b["d"] for b in self.P.rounds()] + self.P.taper_ends(), rng, "outside round faces", f"Is it {rng[2]} across?")
            elif which == "thickness" and any(rng[0] <= t <= rng[1] and a >= WIDE for t, a in self.P.walls().items()):
                self.near(f, "overall thickness", [t for t, a in self.P.walls().items() if a >= WIDE], rng, "walls of the part", f"Is it {rng[2]} thick?")
            elif self._reach(f, rng):
                continue
            elif any((rng, which) == (b[1], b[2]) and which != "any" for b in box):
                twice.append(f)
            else:
                box.append((f, rng, which))
        for f in twice:
            self.add(f, "said twice", True, 1, 1, ">=", "", "the same size under the same name is checked once", "Is this covered?")
        if not box:
            return
        best = None
        for fr in self.P.frames():
            E = [M.extent(d) for d in fr]
            if len(box) <= 3:
                picks = itertools.permutations(range(3), len(box))
            else:                                                # more sizes than directions: each alone
                picks = [[int(np.argmin([max(r[0] - e, e - r[1], 0.0) for e in E])) for _, r, _ in box]]
            for pk in picks:
                off = [max(r[0] - E[i], E[i] - r[1], 0.0) for (_, r, _), i in zip(box, pk)]
                # a length at least as long as a width where both are named: only a tie-break, people swap the words
                s = (sum(o > 1e-9 for o in off), sum(off))
                if best is None or s < best[0]:
                    best = (s, [E[i] for i in pk])
            if best[0][0] == 0:
                break
        for (f, r, which), e in zip(box, best[1]):
            self.near(f, f"overall {which if which != 'any' else 'size'}", [e], r, "extent of the whole part along one of its own directions; different sizes are held against different directions" if len(box) <= 3 else
                      "extent of the whole part along one of its own directions; more than three sizes were named, so two may share a direction", f"Is it {r[2]} overall?")

    def _reach(self, f, rng):
        """"sticks out 18 inches from the wall" is a length from the held face to where the load hangs or to the end, not the overall size. Adds the row and returns True when that reading
        holds; otherwise the fact is measured as an overall size like any other. The spec names the held face and the load's place; the part's own reach is read from the solid. The part may go
        past a load that sits at the stated distance, because the load needs a seat, but by REACH_OVER at most"""
        mm = f.get("mm")
        if mm is None or not _OUT.search(str(f.get("quote") or "")) or not self.spec.get("interfaces"):
            return False
        from .judge import wanted
        try:
            W = list(wanted(self.spec, self.cand, self.params).values())
        except (ValueError, KeyError, TypeError):
            return False
        held = [w for w in W if w.get("role") == "fixed"]
        on = {L.get("on") for L in self.spec.get("loads") or []}
        V = np.vstack(self.M.tri[:3])
        for w in held:
            n = w["n"]
            P = float(w["at"] @ n - (V @ n).min())
            at = [float((w["at"] - x["at"]) @ n) for x in W if x.get("id") in on]
            if abs(P - mm) <= FTOL or P > mm and P <= mm * (1 + REACH_OVER) and any(abs(a - mm) <= FTOL for a in at):
                self.add(f, f"reach {_f(mm)} mm from the held face", None, P, mm - FTOL, ">=", "mm", f"the part reaches {_f(P)} mm out from the held face" + ("" if abs(P - mm) <= FTOL else f", and the load acts {_f(mm)} mm out; {100 * REACH_OVER:g} % past the load is allowed for its seat (MY CHOICE)"),
                         "Does it stick out as far as asked?", "which face is held and where the load hangs are taken from the spec")
                return True
        return False

    def f_thickness(self, f):
        rng = _range(f)
        if rng is None:
            raise Unmeasurable("a thickness without a value")
        W = self.P.walls()
        big = {t: a for t, a in W.items() if a >= WIDE}
        if not big:
            raise Unmeasurable("the part has no pair of parallel flat or coaxial round faces with metal between them")
        how = f"distance between faces with metal between them, walls of at least {100 * WIDE:g} % of the surface"
        if f.get("mm") is not None:
            if not any(rng[0] <= t <= rng[1] for t in big):          # a bar with a window and a bore has little left of its faces, but is as thick as its two outer faces are apart
                outer = [t for t in W if any(abs(t - self.M.extent(p["n"])) < 0.02 for p in self.M.planes)]
                if any(rng[0] <= t <= rng[1] for t in outer):
                    return self.near(f, "thickness over all", outer, rng, "distance between the outermost parallel faces, with metal between them", f"Is it {rng[2]} thick?")
                floor = [t for t in W if W[t] >= WIDE / 6] if re.search(r"\b(?:floor|bottom|base|web|lip|rim)\b", str(f.get("quote") or ""), re.I) else []
                if any(rng[0] <= t <= rng[1] for t in floor):          # a floor with a large hole in it is a small part of the surface, and was named
                    return self.near(f, "floor thickness", floor, rng, how + ", smaller ones too since the words name one", f"Is it {rng[2]} thick?")
            return self.near(f, "wall thickness", list(big), rng, how, f"Is it {rng[2]} thick?")
        main = max(big, key=big.get)
        if math.isfinite(rng[0]):
            self.near(f, "thinnest wall", [min(big)], (rng[0], math.inf, f"at least {_f(rng[0] + FTOL)} mm"), how, f"Is it {rng[2]} thick everywhere?")
        if math.isfinite(rng[1]):
            self.near(f, "main wall", [main], (-math.inf, rng[1], f"at most {_f(rng[1] - FTOL)} mm"), "the wall with the largest faces", f"Is it {rng[2]} thick?")

    def _others(self, f, hs):
        """how many holes the other facts ask for among these same holes"""
        n = 0
        for g in self.fs:
            if g is f or g["_kind"] not in ("holes", "bore"):
                continue
            try:
                r = _hole_size(g)
                got = self.P.holes(r)
            except (Unmeasurable, TypeError, ValueError):
                continue
            if r and any(x is y for x in got for y in hs):
                n += int(g.get("count") or g.get("count_min") or 1) if g["_kind"] == "holes" else 1
        return n

    def f_holes(self, f):
        rng = _hole_size(f)
        rng, hs = self._played(f, rng)
        words = rng[2] if rng else "of any size"
        n = f.get("count")
        near = ", ".join(sorted({_f(h["d"]) for h in self.P.runs})) or "none"
        note = f"round holes read from the solid; sizes in the part: {near}"
        pieces = sum(len(h["n"]) for h in hs)
        if n is not None:
            n, broken = int(n), self.P.opened(rng) if len(hs) < int(n) else []
            if len(hs) + len(broken) == n:
                hs, pieces = hs + broken, pieces + len(broken)
                note += f"; {len(broken)} of them opened by a slot"
            more = self._others(f, hs)
            ok = len(hs) == n or pieces == n or len(hs) == n + more or pieces == n + more
            got = n if ok else len(hs)
            self.add(f, f"{n} holes {words}", ok, abs(got - n), 0.5, "<=", "", f"{len(hs)} found" + (f" in {pieces} pieces" if pieces != len(hs) else "") + (f", other facts ask for {more} more of this size" if more else "") + f"; {note}",
                     f"Are there {n} holes of {words}?")
        else:
            n = int(f.get("count_min") or 1)
            self.add(f, f"at least {n} holes {words}", None, max(len(hs), pieces), n, ">=", "", note, f"Are there at least {n} holes of {words}?")
        if f.get("through") is not None and hs:
            inner = not f["through"] and re.search(r"\b(into|meets?|joins?|connects?|intersects?|breaks? into|feeds?)\b", str(f.get("quote") or ""), re.I)
            k = sum(self.P.through(h) == bool(f["through"]) or bool(inner) and self._ends_inside(h) for h in hs)
            self.add(f, "go through" if f["through"] else "stay blind", None, k, min(n, len(hs)), ">=", "", f"{k} of {len(hs)} holes of this size {'are open at both ends' if f['through'] else 'have a floor'}", "Do the holes go through?" if f["through"] else "Do the holes stop inside?")
        if f.get("depth_mm") is not None and hs:
            d = float(f["depth_mm"])
            more = min(max(0.5 * hs[0]["d"], 2.5), 6.0) if f.get("thread") else 0.0          # the drill goes on past the last thread. MY CHOICE: half a diameter, 2.5 mm at least and 6 at most
            good = sum(any(-FTOL <= x - d <= FTOL + more for x in self._depths(h)) for h in hs)
            self.add(f, f"{_f(d)} mm deep", None, good, min(n, len(hs)), ">=", "", f"straight length of the hole, or from its mouth: {', '.join(sorted({_f(self.P.length(h)) for h in hs}))} mm", "Are the holes deep enough?")
        for k, key, what in (("countersunk", "csk", "countersunk"), ("counterbored", "cbore", "counterbored")):
            if f.get(k) is not None and hs:
                c = sum((self.M.sunk(h["n"][0])[key] > 0) == bool(f[k]) for h in hs)
                self.add(f, what if f[k] else "not " + what, None, c, min(n, len(hs)), ">=", "", "a cone or a larger hole on the same axis", "Do the heads sink in?")
        if f.get("thread"):
            self.rows[-1]["assumes"] = "the thread is not modelled; only its drill size is measured"

    def _played(self, f, rng):
        """(range, holes): a hole told by the thing that goes through it may have that thing's play; a thread for a wire insert is cut larger"""
        hs, said = self.P.holes(rng), str(f.get("quote") or "")
        if not hs and rng and not f.get("thread") and f.get("d_mm") and _FOR.search(said):          # "5/8 hole for the hitch pin": the pin has to go in
            play = (rng[0], float(f["d_mm"]) * 1.02 + 0.3 + FTOL, rng[2] + " and a little play")
            if self.P.holes(play):
                return play, self.P.holes(play)
        if not hs and rng and f.get("thread") and re.search(r"\binserts?\b|\bheli-?coils?\b", str(self.spec.get("text") or ""), re.I):
            m = re.match(r"m(\d+(?:\.\d+)?)", str(f["thread"]), re.I)
            if m:
                wide = (float(m[1]) + FTOL / 2, 1.12 * float(m[1]) + 0.1, f"{f['thread']} drilled for a wire insert")          # DIN 8140: M5 is drilled 5.2, M6 6.3, M8 8.4
                if self.P.holes(wide):
                    return wide, self.P.holes(wide)
        return rng, hs

    def _depths(self, h):
        M, out = self.M, []
        for p in h["n"]:
            line = [c for c in M.holes() if abs(c["axis"] @ p["axis"]) > 1 - 1e-6 and np.linalg.norm(c["at"] - p["at"]) < 0.02 and c["d"] >= p["d"] - 1e-3]
            out += [p["length"], max(c["hi"] for c in line) - p["lo"], p["hi"] - min(c["lo"] for c in line)]
        return out

    def f_spacing(self, f):
        """a distance told without a size may be that of the slots or grooves told just before: read as holes first, then as those"""
        n = len(self.rows)
        self._spacing(f)
        if len(self.rows) > n and not self.rows[-1]["ok"] and _hole_size(f) is None and any(g["_kind"] == "slot" for g in self.fs):
            first = self.rows[n:]
            del self.rows[n:]
            try:
                self._spacing(f, slots=True)
            except Unmeasurable:
                pass
            if len(self.rows) == n or not self.rows[-1]["ok"]:
                self.rows[n:] = first

    def _spacing(self, f, slots=False):
        rng = _hole_size(f)
        rng, hs = self._played(f, rng)
        hs = hs + (self.P.opened(rng) if rng and not slots else [])          # two bores joined by a slit are still two bores
        if slots or rng is None and re.search(r"\bgrooves?\b|\bsaddles?\b|\bcradles?\b|\bhalf[- ]rounds?\b|\bscallops?\b|\bslots?\b|\bnotch(es)?\b", str(f.get("quote") or ""), re.I):          # not holes at all
            hs = [{"d": c["d"], "axis": c["axis"], "at": c["at"], "n": [c]} for c in self.M.cyls if c["kind"] == "hole" and 30 <= c["arc_deg"] <= 350] + [
                {"d": g["w"], "axis": g[k][0], "at": g["at"] - g[k][0] * (g["at"] @ g[k][0]), "n": [g]} for g in self.M.gaps() for k in "ab"]
        pat = str(f.get("pattern") or ("circle" if f.get("bcd_mm") else "rect" if f.get("dx") and f.get("dy") else "pair"))
        words = f"holes of {rng[2]}" if rng else "holes"
        mm = f.get("mm")
        counts = []
        for g in self.fs:
            if g["_kind"] == "holes" and (g.get("count") or g.get("count_min")):
                try:
                    got = self.P.holes(_hole_size(g))
                except Unmeasurable:
                    continue
                if any(x is y for x in got for y in hs):
                    counts.append(int(g.get("count") or g["count_min"]))
        alike = 0
        for g in self.fs:                                        # "200 x 100 and 75 x 75, all M4": the count is of both patterns together, and its own fact holds the part to it
            if g["_kind"] == "spacing" and hs:
                try:
                    alike += any(x is y for x in self.P.holes(_hole_size(g)) for y in hs)
                except Unmeasurable:
                    pass
        need = lambda least: least if alike > 1 else min([c for c in counts if c >= least], default=least)
        # sets of parallel holes, as points in the plane across them
        sets = []
        for h in hs:
            for s in sets:
                if abs(s[0]["axis"] @ h["axis"]) > 1 - 1e-6:
                    s.append(h)
                    break
            else:
                sets.append([h])
        pts = []
        for s in sets:
            u, v = basis(s[0]["axis"])
            pts.append(np.array([[h["at"] @ u, h["at"] @ v] for h in s]))
        best, how, want = (0, 1e3), "", 2
        if pat == "pair":
            if mm is None:
                raise Unmeasurable("a pair without a distance")
            d = [float(np.linalg.norm(a - b)) for p in pts for a, b in itertools.combinations(p, 2)]
            return self.near(f, f"two {words} {_f(mm)} apart", d, (mm - FTOL, mm + FTOL, f"{_f(mm)} mm"), "distance between the axes of parallel holes", f"Are two holes {_f(mm)} mm apart?")
        if pat == "row":
            if mm is None:
                raise Unmeasurable("a row without a pitch")
            want, how = need(2), f"longest straight row of holes {_f(mm)} mm apart"
            for p in pts:
                rows = []
                for i, j in itertools.permutations(range(len(p)), 2):
                    e = p[j] - p[i]
                    if abs(np.linalg.norm(e) - mm) <= FTOL:
                        k = 2
                        while (np.linalg.norm(p - (p[i] + k * e / np.linalg.norm(e) * mm), axis=1) <= FTOL * 1.5).any():
                            k += 1
                        best = max(best, (k, 0))
                        rows.append((k, frozenset(int(np.linalg.norm(p - (p[i] + m * e), axis=1).argmin()) for m in range(k))))
                two = {s for k, s in rows if k == best[0]}
                if best[0] < want and best[0] > 2 and len(two) > 1 and re.search(r"\brows\b|\bline[sd] of\b|\beach (?:side|edge|long)|\bboth (?:sides|edges)|\btop\b.{0,40}\bbottom\b", " ".join([str(self.spec.get("text") or ""), *(str(g.get("quote") or "") for g in self.fs if g["_kind"] in ("holes", "spacing"))]), re.I):          # "three along the top and three along the bottom": the count is of all the rows, which share no hole
                    best = (len(frozenset().union(*two)), 0) if sum(map(len, two)) == len(frozenset().union(*two)) else best
        elif pat == "rect":
            a, b = f.get("dx") or mm, f.get("dy") or mm or f.get("dx")
            if not a or not b:
                raise Unmeasurable("a rectangle without its two distances")
            want, how = need(4), f"holes that are corners of a {_f(a)} x {_f(b)} mm rectangle of holes"
            for p in pts:
                on = set()
                for i, j in itertools.permutations(range(len(p)), 2):
                    e = p[j] - p[i]
                    if abs(np.linalg.norm(e) - a) <= FTOL:
                        q = np.array([-e[1], e[0]]) / np.linalg.norm(e) * b
                        k = [int(np.linalg.norm(p - x, axis=1).argmin()) for x in (p[i] + q, p[j] + q)]
                        if all(np.linalg.norm(p[m] - x) <= 1.5 * FTOL for m, x in zip(k, (p[i] + q, p[j] + q))):
                            on |= {i, j, *k}
                            mid = int(np.linalg.norm(p - (p[i] + p[j] + q) / 2, axis=1).argmin()) if want % 4 == 1 else None
                            if mid is not None and np.linalg.norm(p[mid] - (p[i] + p[j] + q) / 2) <= 1.5 * FTOL:          # "one dead centre and four around it"
                                on.add(mid)
                best = max(best, (len(on), 0))
        elif pat == "circle":
            D = f.get("bcd_mm") or mm
            if not D:
                raise Unmeasurable("a bolt circle without its diameter")
            want, how = need(3 if not counts or max(counts) > 2 else 2), f"evenly spaced holes on a circle of {_f(D)} mm"
            for s, p in zip(sets, pts):
                u, v = basis(s[0]["axis"])
                cs = [np.array([c["at"] @ u, c["at"] @ v]) for c in self.M.cyls if abs(c["axis"] @ s[0]["axis"]) > 1 - 1e-6] + [p.mean(0)] + [(a + b) / 2 for a, b in itertools.islice(itertools.combinations(p, 2), 60)]
                for a, b in itertools.islice(itertools.combinations(p, 2), 200):        # the two centres of a circle of this size through two holes
                    e = b - a
                    L = np.linalg.norm(e)
                    if 1e-6 < L <= D:
                        h = math.sqrt(max(D * D / 4 - L * L / 4, 0.0))
                        cs += [(a + b) / 2 + s2 * h * np.array([-e[1], e[0]]) / L for s2 in (1, -1)]
                for c in cs:
                    r = np.linalg.norm(p - c, axis=1)
                    on = p[np.abs(r - D / 2) <= FTOL]
                    if len(on) >= 2:
                        t = np.sort(np.arctan2(*(on - c).T[::-1]))
                        gap = np.diff(np.append(t, t[0] + 2 * math.pi))
                        uneven = float(np.abs(gap - 2 * math.pi / len(on)).max()) * D / 2
                        if uneven >= 0.3 and len(on) > 2 and re.search(r"\bhalf\b|\bhalves\b|\bsegment|\bsector|\bquarter\b|\barc\b", str(self.spec.get("text") or ""), re.I):          # holes along a part of the circle: equal steps, and one wide gap
                            g = np.sort(gap)[:-1]
                            uneven = float(np.ptp(g)) * D / 2
                        if uneven < 0.3:
                            best = max(best, (len(on), -uneven))
        else:
            raise Unmeasurable(f"no check for the pattern {pat!r}")
        self.add(f, f"{pat} of {words}", None, best[0], want, ">=", "", f"{how}: {best[0]} found, {want} wanted ({'the count another fact gives' if counts else 'the least that makes the pattern'}); {len(hs)} holes of that size in the part",
                 "Are the holes the right distance apart?")

    def _fits(self, d):
        """a bore the spec calls a clearance fit may be larger (judge._bore's own range)"""
        for i in self.spec.get("interfaces") or []:
            if i.get("kind") == "bore" and i.get("fit") == "clearance" and isinstance(i.get("d_mm"), (int, float)) and abs(i["d_mm"] - d) < FTOL:
                return 1.03 * d + 0.3
        return d

    def f_bore(self, f):
        rng = _range(f, "d_mm")
        if rng is None:
            raise Unmeasurable("a bore without a diameter")
        note = "round inside faces of 180 degrees and over, or opposite arcs about one axis (a hole with two flats)"
        if f.get("d_mm") is not None and self._fits(f["d_mm"]) > f["d_mm"]:
            rng = (rng[0], self._fits(f["d_mm"]) + FTOL, rng[2] + " clearance")
            note += "; the spec calls it a clearance fit, so up to 3 % + 0.3 mm over counts"
        hs = self.P.bores()
        self.near(f, "bore diameter", [h["d"] for h in hs], rng, note, f"Is there a {rng[2]} bore?")
        if f.get("depth_mm") is not None:
            hs = [h for h in hs if rng[0] <= h["d"] <= rng[1]]
            d = float(f["depth_mm"])
            self.near(f, "bore depth", [x for h in hs for x in ([h["length"]] + (self._depths({"n": [h]}) if "ends" in h else []))], (d - FTOL, d + FTOL, f"{_f(d)} mm"), "length of the bore's wall, or from its mouth", f"Is the bore {_f(d)} mm deep?")

    def f_outer_d(self, f):
        rng = _range(f, "d_mm")
        if rng is None:
            raise Unmeasurable("an outside diameter without a value")
        bs = self.P.rounds()
        self.near(f, "outside diameter", [b["d"] for b in bs] + self.P.taper_ends() + self.P.balls(), rng, "outside round faces of 150 degrees and over, or the outermost ones about an axis, and the ends of tapers", f"Is there a round of {rng[2]}?")
        if f.get("length_mm") is not None:
            L = float(f["length_mm"])
            self.near(f, "length of that round", [x for b in bs if rng[0] <= b["d"] <= rng[1] for x in self.P.round_lengths(b, bool(re.search(r"\bgroove\w*|\bundercut|\brelief|\bneck", str(self.spec.get("text") or ""), re.I)))], (L - FTOL, L + FTOL, f"{_f(L)} mm"), "its straight length, an edge break of 3 mm at most added", f"Is that round {_f(L)} mm long?")

    def _ring_grooves(self):
        """grooves that run all round a shaft or a bore, in the form of M.gaps(): two flat ring faces that face each other, with the round floor of the groove between them"""
        out = []
        for c in self.M.cyls:
            if c["arc_deg"] < 350:
                continue
            lo, hi, rc = None, None, 0.0          # the walls stand at the two ends of the floor and look at each other, a cutter's corner radius out when there is one
            corner = max((x["r"] for x in self.M.tori if x["r"] and x["r"] < c["length"]), default=0.0)
            for p in self.M.planes:
                s = float(p["n"] @ c["axis"])
                if abs(s) > 1 - 1e-6:
                    near = lambda x: min((abs(x - r), r) for r in (0.0, corner))
                    a, b = near(c["lo"] - p["w"]), near(-p["w"] - c["hi"])
                    if s > 0 and a[0] < 0.02 and (lo is None or p["w"] > lo["w"]):
                        lo, rc = p, max(rc, a[1])
                    if s < 0 and b[0] < 0.02 and (hi is None or p["w"] > hi["w"]):
                        hi, rc = p, max(rc, b[1])
            if lo is None or hi is None:
                continue
            u, v = basis(c["axis"])
            r, w = c["d"] / 2 + (1 if c["kind"] == "boss" else -1) * (0.05 + rc), -hi["w"] - lo["w"] if rc else c["length"]
            mid = c["at"] + c["axis"] * ((lo["w"] - hi["w"]) / 2 - float(c["at"] @ c["axis"]))
            steps = [(mid + r * (math.cos(t) * u + math.sin(t) * v) + c["axis"] * k) for t in (0.3, 2.4, 4.5) for k in (0, w / 2 + 0.05, -w / 2 - 0.05)]
            if [self.M.inside(x) for x in steps] == [False, True, True] * 3:          # air over the floor, metal beyond both walls
                out.append({"w": float(w), "at": mid, "n": c["axis"], "area": float(lo["area"]), "a": (u, math.pi * c["d"], 0), "b": (v, math.pi * c["d"], 0)})
        return out

    def f_slot(self, f):
        w = _range(f, "w_mm")
        if w is None and f.get("screw"):
            lo, hi, words = screw_range(f["screw"])
            w = lo - 0.03, hi + 0.03, words
        elif w is None and f.get("l_mm") is None:
            raise Unmeasurable("a slot without a width or a length")
        w = w or (0, math.inf, "of any width")
        rings = self._ring_grooves()          # the walls of a deep one are seen by gaps() as well: one groove, counted once
        gs = [g for g in rings + [g for g in self.M.gaps() if not any(abs(g["w"] - r["w"]) < 0.02 and abs(g["n"] @ r["n"]) > 1 - 1e-6 and abs((g["at"] - r["at"]) @ r["n"]) < 0.02 for r in rings)] if w[0] <= g["w"] <= w[1]]
        n = int(f.get("count") or f.get("count_min") or 1)
        L = _range(f, "l_mm")
        if not gs and L is None and re.search(r"\b(?:space|room|gap|clear\w*|apart|open)\b", str(f.get("quote") or ""), re.I):          # "1-3/4 of space between them", of two round pegs
            free = self._between()
            if any(w[0] <= x <= w[1] for x in free):
                return self.near(f, "space between two round pegs", free, w, "air between the walls of two parallel rounds", f"Are they {w[2]} apart?")
        bent = [g for g in self.P.ring_slots() if w[0] <= g["w"] <= w[1]]
        good = [g for g in gs if L is None or any(L[0] <= g[k][1] <= L[1] for k in "ab")]
        if len(good) < n and bent:
            good += bent                                         # a curved slot; its length along the arc is not measured
        if not good and L is None and re.search(r"\bround\w*|\bgrooves?\b|\bseats?\b|\bcradles?\b|\bsaddles?\b|\bscallops?\b", str(f.get("quote") or ""), re.I):          # half round grooves have no flat walls: as wide as their round, or as their mouth where they are cut less deep
            good = self._seats(w, f)
        if f.get("count") and len(good) > n:                     # one slot straight across a bored face is cut in two by the bore
            lines = []
            for g in good:
                if not any("n" in g and "n" in h and abs(g["n"] @ h["n"]) > 1 - 1e-6 and abs((g["at"] - h["at"]) @ g["n"]) < 0.02 and any(abs(g[k][0] @ h[j][0]) > 1 - 1e-6 and np.linalg.norm(np.cross(g["at"] - h["at"], g[k][0])) < 0.05 for k in "ab" for j in "ab") for h in lines):
                    lines.append(g)
            good = lines if len(lines) == n else good
        if f.get("count") and len(good) > n:                     # a seal groove round a lid, a throat and its mouth: one opening that turns a corner
            one = self._joined(good)
            good = one if len(one) == n else good
        seen = ", ".join(f"{_f(g['w'])} x {_f(max(g['a'][1], g['b'][1]))}" for g in self.M.gaps()[:8]) or "none"
        exact = f.get("count") is not None
        self.add(f, f"{n} slots {w[2]} wide" + (f", {L[2]} long" if L else ""), len(good) == n if exact else len(good) >= n, abs(len(good) - n) if exact else len(good), 0.5 if exact else n, "<=" if exact else ">=", "",
                 f"{len(good)} found; round grooves, or openings between two flat walls that face each other, round ends counted in the length: {seen}; grooves all round: {', '.join(_f(g['w']) for g in rings) or 'none'}", "Are the slots there and the right size?")

    def _between(self):
        """air between the walls of two parallel rounds"""
        free = [float(np.linalg.norm(np.cross(a["at"] - b["at"], a["axis"]))) - (a["d"] + b["d"]) / 2 for a, b in itertools.combinations(self.P.rounds(), 2) if abs(a["axis"] @ b["axis"]) > 1 - 1e-6 and min(a["hi"] - a["lo"], b["hi"] - b["lo"]) > 0]
        return [x for x in free if x > 0.05]

    def _seats(self, w=None, f=None):
        """round grooves open on one side. One made "for 8 mm tubes" may be as much wider as any other fit. MY CHOICE, as in _range"""
        hi = w and (max(w[1], 1.05 * float(f["w_mm"]) + 0.5) if f.get("w_mm") and re.search(r"\bfor\b", str(f.get("quote") or ""), re.I) else w[1])
        return [c for c in self.M.cyls if c["kind"] == "hole" and 30 <= c["arc_deg"] <= 300 and (w is None or any(w[0] <= x <= hi for x in (c["d"], c["d"] * math.sin(math.radians(min(c["arc_deg"], 180) / 2)))))]

    def _open(self, c):
        """the way a round groove is open: away from the middle of its metal"""
        d = np.sum([np.array(tuple(x.center())) - c["at"] for x in c["faces"]], axis=0)
        d = d - (d @ c["axis"]) * c["axis"]
        return -d / max(float(np.linalg.norm(d)), 1e-9)

    def _joined(self, gs):
        """slots of one width that run into each other round a corner, each such chain given once: an end of the one and an end of the other, and no third, at most three widths apart, across each other, with air between"""
        if not all("a" in g for g in gs):
            return gs
        ends = []          # (slot, direction, places of this end: where its round begins and where it is closed)
        for n, g in enumerate(gs):
            k = max("ab", key=lambda k: g[k][1])
            ends += [(n, g[k][0], [g["at"] + s * g[k][0] * max(g[k][1] - c, 0) / 2 for c in (g["w"], 0)]) for s in (1, -1)]
        lo, hi = np.asarray(self.M.bbox, float)
        meets = {i: [] for i in range(len(ends))}
        for (i, (m, e, p)), (j, (n, q, r)) in itertools.combinations(enumerate(ends), 2):
            if m == n or abs(e @ q) > 0.7:
                continue
            for d, a, b in sorted(((float(np.linalg.norm(a - b)), a, b) for a, b in itertools.product(p, r)), key=lambda x: x[0]):
                if d <= 3 * gs[m]["w"] and all((x > lo + 1e-3).all() and (x < hi - 1e-3).all() and not self.M.inside(x) for x in (a + t * (b - a) for t in np.linspace(0.1, 0.9, 7 if d > 0.1 else 1))):
                    meets[i].append((d, j))
                    meets[j].append((d, i))
                    break
        for i, js in meets.items():                              # a short throat: both its ends lie near the mouth, and the nearer one is the corner
            best = {}
            for d, j in sorted(js):
                best.setdefault(ends[j][0], j)
            meets[i] = list(best.values())
        meets = {i: [j for j in js if i in meets[j]] for i, js in meets.items()}
        group = list(range(len(gs)))
        for i, js in meets.items():
            if len(js) == 1 and len(meets[js[0]]) == 1:          # a corner is two ends that meet; where more meet, slots cross
                a, b = group[ends[i][0]], group[ends[js[0]][0]]
                group = [a if x == b else x for x in group]
        return [gs[group.index(g)] for g in dict.fromkeys(group)]

    def f_pocket(self, f):
        dep = f.get("depth_mm")
        if f.get("d_mm") is not None:
            r = _range(f, "d_mm")
            hs = [h for h in self.M.holes() if r[0] <= h["d"] <= r[1]]
            self.near(f, "round pocket", [h["d"] for h in self.M.holes()], r, "round holes", f"Is there a round pocket of {r[2]}?")
            if dep is not None:
                self.near(f, "pocket depth", [x for h in hs for x in self._depths({"n": [h]})] + (self._floors() if hs else []), (dep - FTOL, dep + FTOL, f"{_f(dep)} mm"), "length of its wall, or from its mouth, or from the face round it down to its floor", f"Is the pocket {_f(dep)} mm deep?")
            return
        w, l = f.get("w_mm"), f.get("l_mm")
        want = [float(x) for x in (w, l, dep) if x is not None]
        if not want:
            raise Unmeasurable("a pocket without a size")
        if w is None and l is None:                              # only how deep: a blind opening, flat-walled or round, whose wall is that long with a floor at one end
            deep = [g[k][1] for g in self.M.gaps() for k in "ab" if g[k][2] == 1] + [x for h in self.P.runs if not self.P.through(h) for x in self._depths(h)] + self._floors()
            if not any(abs(x - dep) <= FTOL for x in deep):          # a round seat for a pipe: how far its lowest line lies under the flat face it is cut into
                for c in self.M.cyls:
                    if c["kind"] == "hole" and c["arc_deg"] < 330:
                        deep += [float(p["w"] - c["at"] @ p["n"]) + c["d"] / 2 for p in self.M.planes if abs(p["n"] @ c["axis"]) < 1e-6 and -c["mid"] @ p["n"] > 0.7 and abs(float(p["w"] - c["at"] @ p["n"])) < c["d"] / 2 - 1e-3]
            return self.near(f, "pocket depth", deep, (dep - FTOL, dep + FTOL, f"{_f(dep)} mm"), "length of the walls of openings with one open end and a floor", f"Is the pocket {_f(dep)} mm deep?")
        miss = [(max(abs(a - b) for a, b in zip(pk, want)), pk) for g in self.M.gaps() for pk in itertools.permutations((g["w"], g["a"][1], g["b"][1]), len(want))]
        if re.search(r"\bsockets?\b", str(f.get("quote") or ""), re.I) and w is not None and w == l:          # a drive goes in: as much wider as any socket is made, never narrower. MY CHOICE
            miss += [(max(0.0 if 0 <= a - b <= 0.02 * b + 0.1 and k < 2 else abs(a - b) for k, (a, b) in enumerate(zip(pk, want))), pk) for _, pk in list(miss)]
        e, pk = min(miss, key=lambda x: x[0], default=(1e3, ()))
        self.add(f, "pocket " + " x ".join(map(_f, want)), None, e, FTOL, "<=", "mm", f"nearest opening with flat walls that face each other: {' x '.join(map(_f, pk)) or 'none'} mm (width, length, depth from rays between its walls)", "Is the pocket the right size?")

    def _sockets(self):
        """(centre, axis, None) of openings with flats and no round wall, a hex or a square: pairs of facing walls equally far apart whose middles cross in one line"""
        out, G = [], self.M.gaps()
        for a, b in itertools.combinations(G, 2):
            x = np.cross(a["n"], b["n"])
            if np.linalg.norm(x) < 0.1 or abs(a["w"] - b["w"]) > 0.02:
                continue
            x = x / np.linalg.norm(x)
            c = np.linalg.solve(np.array([a["n"], b["n"], x]), [a["at"] @ a["n"], b["at"] @ b["n"], a["at"] @ x])
            if any(abs(p[1] @ x) > 1 - 1e-6 and np.linalg.norm(np.cross(p[0] - c, x)) < 0.05 for p in out) or max(np.linalg.norm(np.cross(g["at"] - c, x)) for g in (a, b)) > 0.05:
                continue
            out.append((c, x, None))
        return out

    def _ends_inside(self, h):
        """a hole that runs into another one and no farther: straight on from one of its ends there is metal again"""
        for c in h["n"]:
            a = [c["at"] + c["axis"] * (w + s * 0.05) for w, s in ((c["lo"], -1), (c["hi"], 1))]
            d, _ = self.M.rays(a, [-c["axis"], c["axis"]])
            if sum(np.isfinite(d)) == 1:
                return True
        return False

    def _floors(self):
        """how deep each flat floor lies under the flat face whose opening it fills, with or without a smaller hole in it"""
        from shapely.geometry import Polygon
        out, A = [], self.M.planes
        for o in A:
            for g in getattr(o["poly"], "geoms", [o["poly"]]):
                for ring in g.interiors:
                    hole = Polygon(ring).buffer(0.02)
                    out += [float(o["w"] - p["w"]) for p in A if p["n"] @ o["n"] > 1 - 1e-6 and o["w"] - p["w"] > 1e-3 and p["area"] > 0.25 and hole.contains(p["poly"])]
        return out

    def f_across_flats(self, f):
        rng = _range(f)
        if rng is None:
            raise Unmeasurable("no distance across the flats")
        n = int(f.get("n") or 2)
        found, A = 0, self.M.planes
        for sgn in (1, -1):                                      # outside flats, then a socket's
            dirs = [(_line(p["n"]), p["poly"]) for p, q in itertools.combinations(A, 2) if p["n"] @ q["n"] < -1 + 1e-6 and rng[0] <= sgn * (p["w"] + q["w"]) <= rng[1] and p["poly"].intersection(q["poly"]).area > 0.05 * min(p["area"], q["area"])]
            uniq = []
            for d, _ in dirs:
                if not any(abs(d @ e) > 1 - 1e-6 for e in uniq):
                    uniq.append(d)
            step = math.pi / max(n // 2, 1)
            for a in uniq:
                if n < 4:
                    found = max(found, 1)
                    continue
                for b in uniq:
                    ax = np.cross(a, b)
                    if np.linalg.norm(ax) < 1e-3:
                        continue
                    ax /= np.linalg.norm(ax)
                    c = np.cross(ax, a)
                    found = max(found, sum(any(abs(abs((math.cos(i * step) * a + math.sin(i * step) * c) @ e) - 1) < 1e-5 for e in uniq) for i in range(n // 2)))
        self.add(f, f"{n} flats {rng[2]} across", None, 2 * found, n if n % 2 == 0 else n - 1, ">=", "", f"pairs of parallel flats that distance apart, at equal angles about one axis: {found}", f"Is it {rng[2]} across the flats?")

    def f_angle(self, f):
        rng = _range(f, "deg", ATOL)
        if rng is None:
            raise Unmeasurable("an angle without a value")
        ps = [p["n"] for p in self.M.planes if p["area"] > 0.003 * self.M.area]
        hs = [h["axis"] for h in self.P.runs]
        deg = lambda c: math.degrees(math.acos(max(-1.0, min(1.0, float(c)))))
        turned = []
        if re.search(r"\bclock\w*|\brotat\w*|\bturned\b|\boffset\b|\bround (it|the)\b|\bstagger\w*|\bapart\b|\bcent(er|re)s?\b|\bspaced\b|\b(?:arms?|legs?|levers?|ends|holes|ones)\b", str(f.get("quote") or ""), re.I):          # one ring of holes turned against another, two holes round a centre
            for o in self.M.cyls:
                if any(abs(h["d"] - o["d"]) < 2e-3 and abs(h["axis"] @ o["axis"]) > 1 - 1e-6 and np.linalg.norm(h["at"] - o["at"]) > 0.02 for h in self.P.runs):
                    continue                                     # one of a pattern is not its centre
                at = [h["at"] - o["at"] for h in self.P.runs if abs(h["axis"] @ o["axis"]) > 1 - 1e-6]
                at = [a - o["axis"] * (a @ o["axis"]) for a in at]
                at = [a / np.linalg.norm(a) for a in at if np.linalg.norm(a) > 0.5]
                turned += [deg(a @ b) for a, b in itertools.combinations(at[:40], 2)] if len(turned) < 5000 else []
                if re.search(r"\bfrom the\b|\boff the\b|\babove the\b", str(f.get("quote") or ""), re.I):          # "the outer ones 22.5 deg up from the parting face"
                    turned += [90 - deg(abs(a @ p)) for a in at[:40] for p in ps if abs(p @ o["axis"]) < 1e-6] if len(turned) < 5000 else []
        A = turned + [x for a, b in itertools.combinations(ps, 2) for x in (deg(a @ b), 180 - deg(a @ b))]
        A += [x for h in hs for p in ps for x in (deg(abs(h @ p)), 90 - deg(abs(h @ p)))] + [x for a, b in itertools.combinations(hs, 2) for x in (deg(abs(a @ b)), 180 - deg(abs(a @ b)))]
        for c in self.M.faces:
            if c.geom_type.name == "CONE":
                from OCP.BRepAdaptor import BRepAdaptor_Surface
                s = abs(math.degrees(BRepAdaptor_Surface(c.wrapped).Cone().SemiAngle()))
                A += [s, 2 * s, 90 - s]          # a taper is told from the axis or from the face
        if not any(rng[0] <= x <= rng[1] for x in A) and re.search(r"\b(?:windows?|slots?|notch\w*|vees?|teeth|tooth|openings?|cut-?outs?|sectors?|segments?)\b", str(f.get("quote") or ""), re.I):          # the sides of a window in a thin disc are small faces
            tiny = [p["n"] for p in self.M.planes if p["area"] > 0.25]
            A += [x for a, b in itertools.combinations(tiny[:60], 2) for x in (deg(a @ b), 180 - deg(a @ b))]
        if not any(rng[0] <= x <= rng[1] for x in A) and re.search(r"\bpitch\b|\bapart\b|\bspac\w+|\bevery\b|\beach\b", str(f.get("quote") or ""), re.I):          # "on 60 deg pitch": the step between equal openings round a centre
            tiny = [p for p in self.M.planes if p["area"] > 0.25]
            A += [deg(p["n"] @ q["n"]) for p, q in itertools.combinations(tiny[:60], 2) if abs(p["area"] - q["area"]) < 1e-3 * p["area"]]
        rng = (rng[0], rng[1], rng[2].replace(" mm", " deg"))
        self.near(f, "angle", A, rng, "angles between flat faces (either side), between a hole's axis and a face or another hole, and of cones", f"Is the {rng[2]} angle there?", "deg",
                  "a right angle is in almost every part, so this proves little for 90" if abs((f.get("deg") or 0) - 90) < 1 else "")

    def _things(self, s):
        """(lines, planes) a word of a distance fact names"""
        t = str(s).strip().lower()
        m = re.search(r"(?:d|dia|diameter|ø)?\s*=?\s*(\d+(?:\.\d+)?)", t) if re.search(r"d\s*=|\d", t) else None
        kind = re.match(r"[a-z]+", re.sub(r"^(the )?((threaded|tapped|clearance) )?", "", t))
        kind = kind[0] if kind else ""
        scr = re.search(r"(?<![\w#])(m\d+(?:\.\d+)?|#\d+|\d+/\d+)", t)
        C = self.M.cyls
        if _GROUP.search(t):
            return [(c, a, None) for c, a in self._groups()], []
        if kind in ("hole", "holes", "bore", "bores", "screw", "bolt", "dowel", "pin"):
            r = self._screw_hole(scr[1], t) if scr else (float(m[1]) - FTOL, float(m[1]) + FTOL) if m else None
            if r and not scr and m and kind.startswith("bore"):
                r = (r[0], self._fits(float(m[1])) + FTOL)
            if r and not scr and m and not any(r[0] <= c["d"] <= r[1] for c in C if c["kind"] == "hole"):          # the hole was made with the play its pin needs; whether that is right is the other fact's business
                r = (r[0], float(m[1]) * 1.02 + 0.3 + FTOL)
            return [(c["at"], c["axis"], None) for c in (self.P.bores() if kind.startswith("bore") else [c for c in C if c["kind"] == "hole" and c["arc_deg"] >= 330]) if (r is None or r[0] <= c["d"] <= r[1])] or [(c["at"], c["axis"], None) for c in C if r is not None and c["kind"] == "hole" and c["arc_deg"] >= 200 and r[0] <= c["d"] <= r[1]] or (self._sockets() if r is None or kind.startswith("bore") else []), []
        if kind in ("boss", "od", "outer", "round", "shaft", "peg"):
            return [(c["at"], c["axis"], None) for c in self.P.rounds() if m is None or abs(c["d"] - float(m[1])) <= FTOL], []
        if kind in ("edge", "edges", "face", "wall", "side", "base", "bottom", "top", "end", "floor", "back", "front", "foot", "plate", "flange"):
            return [(c["at"], c["axis"], c["d"] / 2) for c in self.P.rounds()] if kind in ("edge", "edges", "side") else [], [p for p in self.M.planes if p["area"] > 0.003 * self.M.area]
        if kind in ("slot", "gap", "notch", "pocket"):
            gs = [g for g in self.M.gaps() if m is None or any(abs(x - float(m[1])) <= FTOL for x in (g["w"], g["a"][1], g["b"][1]))]
            if re.search(r"\b(floor|bottom|root)\b", t):          # the flat face that closes it, seen from its middle
                low = []
                for g in gs:
                    for e in (s * g[k][0] for k in "ab" for s in (1, -1)):
                        d, n = self.M.rays([g["at"]], [e])
                        if np.isfinite(d[0]):
                            low += [p for p in self.M.planes if p["n"] @ e < -1 + 1e-6 and abs(p["w"] - (g["at"] + d[0] * e) @ p["n"]) < 0.02 and not any(p is q for q in low)]
                for g, p in itertools.product(gs, self.M.planes):          # an opening in the wall of a cup: its floor is a small face between its two sides, and its middle is over the hollow
                    if p["area"] > 0.25 and abs(p["n"] @ g["n"]) < 1e-6 and not any(p is q for q in low):
                        u, v = basis(p["n"])
                        x = [c[0] * (u @ g["n"]) + c[1] * (v @ g["n"]) for h in getattr(p["poly"], "geoms", [p["poly"]]) for c in h.exterior.coords]
                        if abs(min(x) - (g["at"] @ g["n"] - g["w"] / 2)) < 0.02 and abs(max(x) - (g["at"] @ g["n"] + g["w"] / 2)) < 0.02:
                            low.append(p)
                if low:
                    return [], low
            return [(g["at"], g[k][0], None) for g in gs for k in "ab"], []
        raise Unmeasurable(f"cannot tell what {s!r} is in the part")

    def _screw_hole(self, word, t):
        """(low, high) of the hole a distance fact calls by its screw. "the M6 hole" of a tapped hole is as small as its drill: the words of the fact that gives the hole itself say which"""
        said = {bool(g.get("thread")) for g in self.fs if g["_kind"] == "holes" and word in str(g.get("thread") or g.get("screw") or "").lower()} or {False}
        both = {True} if re.search(r"tap|thread", t) else said
        r = [screw_range(word, x) for x in both]
        return min(x[0] for x in r), max(x[1] for x in r)

    def _groups(self):
        """[(centre, axis)] of the hole patterns the spacing facts describe, when the holes of that size fall into such patterns in exactly one way"""
        out = []
        for g in self.fs:
            a, b, pat = g.get("dx") or g.get("mm"), g.get("dy") or g.get("mm") or g.get("dx"), g.get("pattern") or ("rect" if g.get("dx") and g.get("dy") else "pair")
            if g["_kind"] != "spacing" or pat not in ("rect", "pair") or not a:
                continue
            hs = self.P.holes(_hole_size(g))
            if not hs:
                continue
            ax = hs[0]["axis"]
            hs = [h for h in hs if abs(h["axis"] @ ax) > 1 - 1e-6]
            u, v = basis(ax)
            p = np.array([[h["at"] @ u, h["at"] @ v] for h in hs])
            sets = set()
            for i, j in itertools.permutations(range(len(p)), 2):
                e = p[j] - p[i]
                if abs(np.linalg.norm(e) - a) > FTOL:
                    continue
                if pat == "pair":
                    sets.add(frozenset((i, j)))
                    continue
                q = np.array([-e[1], e[0]]) / np.linalg.norm(e) * b
                k = [int(np.linalg.norm(p - x, axis=1).argmin()) for x in (p[i] + q, p[j] + q)]
                if all(np.linalg.norm(p[m] - x) <= 1.5 * FTOL for m, x in zip(k, (p[i] + q, p[j] + q))):
                    sets.add(frozenset((i, j, *k)))
            covers, todo = [], [(frozenset().union(*sets), ())] if sets else []
            while todo and len(covers) < 2:
                left, got = todo.pop()
                if not left:
                    covers.append(got)
                    continue
                first = min(left)
                todo += [(left - s, got + (s,)) for s in sets if first in s and s <= left]
            if len(covers) == 1:
                out += [(p[sorted(s)].mean(0) @ np.array([u, v]), ax) for s in covers[0]]
        if not out:
            raise Unmeasurable("the holes do not fall into the patterns the spacing facts describe in one clear way, so a pattern has no centre to measure from")
        return out

    def _edge_heights(self):
        """short sides of the flat faces that are strips, at least three times as long as wide: how high an edge is"""
        out = []
        for p in self.M.planes:
            r = p["poly"].minimum_rotated_rectangle
            if r.geom_type == "Polygon" and p["area"] > 0.9 * r.area:
                c = np.array(r.exterior.coords)
                a, b = sorted((np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1])))
                if b >= 3 * a:
                    out.append(float(a))
        return out

    def f_edge(self, f):
        rng = _range(f)
        if rng is None:
            raise Unmeasurable("an edge without a height")
        if re.search(r"\b(lips?|flanges?|returns?|hems?|turn(ed|s)?[- ]?(up|down|in|out))\b", str(f.get("quote") or ""), re.I) and self._flanges():          # a folded lip is measured from its end to the face it is folded from, not by its flat part alone
            return self.near(f, "folded edge", self._flanges() + self._edge_heights(), rng, "from the end face of a strip one thickness wide to the face it stands on, inside and outside; and the short side of narrow flat faces", f"Is the lip {rng[2]} high?")
        got = self._edge_heights()
        if not any(rng[0] <= x <= rng[1] for x in got) and re.search(r"\b(thick|thin|high|tall|deep)\b.*\bend\b|\bend\b.*\b(thick|thin|high|tall)\b", str(f.get("quote") or ""), re.I):          # the end face of a wedge is no strip
            got = got + [float(min(s)) for p in self.M.planes for r in [p["poly"].minimum_rotated_rectangle] if r.geom_type == "Polygon" and p["area"] > 0.9 * r.area for c in [np.array(r.exterior.coords)]
                         for s in [(np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1]))] if max(s) >= 1.5 * min(s)]
        self.near(f, "narrow end face", got, rng, "short side of the flat faces that are strips, at least three times as long as wide", f"Is the edge {rng[2]} high?")

    def _flanges(self):
        """heights of folded edges: from each end face, a strip one thickness wide, to the face it is folded up from, seen from outside and from inside"""
        A, out = self.M.planes, []
        big = max(p["area"] for p in A) if A else 0
        t = min((p["w"] + q["w"] for p, q in itertools.combinations(A, 2) if p["n"] @ q["n"] < -1 + 1e-6 and p["w"] + q["w"] > 1e-3 and p["area"] > 0.02 * big and p["poly"].intersection(q["poly"]).area > 0.5 * min(p["area"], q["area"])), default=None)
        if t is None:
            return []
        for e in A:
            r = e["poly"].minimum_rotated_rectangle
            if r.geom_type != "Polygon":
                continue
            c = np.array(r.exterior.coords)
            if abs(min(np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1])) - t) > 0.02:
                continue                                         # not the cut edge of the sheet
            wide = [p for p in A if p["area"] > 3 * e["area"]]
            outer = [float(e["w"] + p["w"]) for p in wide if p["n"] @ e["n"] < -1 + 1e-6 and e["w"] + p["w"] > t + 0.02]
            if outer:
                h = min(outer)
                out += [h] + [x for p in wide if p["n"] @ e["n"] > 1 - 1e-6 for x in [float(e["w"] - p["w"])] if abs(x - (h - t)) < 0.02]
        return out

    def _legs(self):
        """lengths of the legs of an angle: from a narrow end face to the line where a wide face of its leg meets a wide face of the other, drawn on past the bend"""
        A, out = self.M.planes, []
        big = max((p["area"] for p in A), default=0.0)
        wide = [p for p in A if p["area"] > 0.15 * big]
        for e in A:
            if e["area"] > 0.3 * big:
                continue
            for q in wide:
                if abs(q["n"] @ e["n"]) > 1e-6:
                    continue
                for p in wide:
                    x = np.cross(q["n"], p["n"])
                    if np.linalg.norm(x) < 0.05 or abs(x @ e["n"]) > 1e-6:
                        continue
                    c = np.linalg.solve(np.array([q["n"], p["n"], x / np.linalg.norm(x)]), [q["w"], p["w"], 0.0])
                    out.append(float(e["w"] - c @ e["n"]))
        return [d for d in out if d > 1e-3]

    def f_distance(self, f):
        rng = _range(f)
        if rng is None or not f.get("from") or not f.get("to"):
            raise Unmeasurable("a distance needs mm, from and to")
        floor = re.search(r"\b(?:open|cut|goes|going|runs?|reach\w*|down) (?:\w+ ){0,5}?(?:down )?to (?:within )?\d[\d./ ]*(?:mm|cm|in\w*|\")? ?(?:above|from|off|over|of) (?:the )?(?:base|floor|bottom|foot|root|end)\b|\b(floor|bottom|root) of (the |a |an |its )?(\w+ )?(slot|gap|notch|pocket)\b|\b(slot|gap|notch|pocket) (floor|bottom)\b", str(f.get("quote") or ""), re.I)          # measured to its floor, not to its middle
        (la, pa), (lb, pb) = (self._things(str(e) + (" floor" if floor and re.match(r"(the )?(slot|gap|notch|pocket)\b", str(e).strip(), re.I) else "")) for e in (f["from"], f["to"]))
        D = []
        for a, b in itertools.product(la, lb):
            if abs(a[1] @ b[1]) > 1 - 1e-6:
                e = float(np.linalg.norm(np.cross(a[0] - b[0], a[1])))
                r = a[2] if a[2] is not None else b[2]
                D += [e] if r is None else [abs(r - e), r + e]   # to the near and to the far side of a round edge
            elif a[2] is None and b[2] is None:                 # crossing axes: their shortest distance
                c = np.cross(a[1], b[1])
                D.append(abs(float((a[0] - b[0]) @ c / np.linalg.norm(c))))
        for e, L in ((f["to"], la), (f["from"], lb)):            # a curved slot lies as far from a hole as its centre line
            if re.match(r"(the )?slot\b", str(e).strip(), re.I):
                D += [s["r"] for s in self.P.ring_slots() for a in L if abs(a[1] @ s["axis"]) > 1 - 1e-6 and np.linalg.norm(np.cross(a[0] - s["at"], s["axis"])) < 0.05]
        if re.search(r"\bcent(er|re)s?\b|\bradius\b|\bmiddle\b", str(f.get("quote") or ""), re.I):          # to the centre of the round that closes a jaw or a throat
            for e, L in ((f["to"], la), (f["from"], lb)):
                if re.match(r"(the )?(slot|gap|notch|pocket|jaw|throat|fork)\b", str(e).strip(), re.I):
                    for g, c in itertools.product(self.M.gaps(), self.M.cyls):
                        if c["kind"] == "hole" and 80 <= c["arc_deg"] < 350 and abs(c["d"] - g["w"]) < 0.02 and abs(c["axis"] @ g["n"]) < 1e-6 and abs((c["at"] - g["at"]) @ g["n"]) < 0.02:
                            D += [float(np.linalg.norm(np.cross(a[0] - c["at"], c["axis"]))) for a in L if abs(a[1] @ c["axis"]) > 1 - 1e-6]
        if re.search(r"\b(start|begin)(s|ing)?\b", str(f.get("quote") or ""), re.I):          # "starting 3 in from one end": to the slot's near wall, not its middle
            for e, L, Q in ((f["to"], la, pa), (f["from"], lb, pb)):
                if re.match(r"(the )?(slot|gap|notch|pocket|groove|channel)\b", str(e).strip(), re.I):
                    D += [abs(float(p["w"] - g["at"] @ p["n"])) - g["w"] / 2 for g in self.M.gaps() for p in Q if abs(g["n"] @ p["n"]) > 1 - 1e-6]
        if re.search(r"\b(lowest|deepest|highest|nearest|closest|furthest|farthest)\b|\b(bottom|end|root|floor|tip)\b", str(f.get("quote") or ""), re.I):          # to the end of a slot, not its middle
            if re.search(r"\bcop\w+|\bsaddle\w*|\bcradle\w*|\bseat\w*|\bgroove\w*|\bnotch\w*|\bcurve\w*|\bround\w*|\bhollow\w*", str(f.get("quote") or ""), re.I):          # the lowest line of a round saddle
                D += [abs(float(p["w"] - c["at"] @ p["n"]) + s * c["d"] / 2) for c in self._seats() for p in (pa or pb or self.M.planes) for s in (1, -1) if abs(p["n"] @ c["axis"]) < 1e-6]
            for e, L in ((f["to"], la), (f["from"], lb)):
                if re.match(r"(the )?(slot|gap|notch|pocket)\b", str(e).strip(), re.I):
                    for g in self.M.gaps():
                        for E in (s * g[k][0] for k in "ab" for s in (1, -1)):
                            d, _ = self.M.rays([g["at"]], [E])
                            D += [abs(float((g["at"] + d[0] * E - a[0]) @ E)) for a in L if np.isfinite(d[0]) and abs(a[1] @ E) < 1e-6]
        for L, Q in ((la, pb), (lb, pa)):
            D += [abs(float(p["w"] - a[0] @ p["n"])) for a in L if a[2] is None for p in Q if abs(a[1] @ p["n"]) < 1e-6]
        if re.search(r"\b(?:space|room|gap|air|clear\w*) (?:\w+ )?between\b", str(f.get("quote") or ""), re.I):          # two round pegs have no flat faces
            D += self._between()
        D += [abs(float(p["w"] - (p["n"] @ q["n"]) * q["w"])) for p in pa for q in pb if abs(p["n"] @ q["n"]) > 1 - 1e-6]
        note = f"between axes and parallel faces of those kinds, {len(D)} distances in the part"
        ends = [str(f[k]).strip().lower() for k in ("from", "to")]
        if pa and pb and not la and not lb:                  # "face" to "face" across a round wall: a rim, a tube
            ring = self.M.round_walls()
            if re.search(r"\brim\b", " ".join([str(f.get("quote") or ""), *ends]), re.I) and ring:
                big = max([c["d"] for c in self.P.rounds()], default=0.0)
                D, note = [w["t"] for w in ring if abs(w["outer"] - big) < 0.02], "the rim: metal inside the part's largest round"      # not the hub's wall
            else:
                D += [w["t"] for w in ring]
                note += ", walls between round faces on one axis included"
        if any(e.startswith("edge") for e in ends) and pa and pb and re.search(r"\bedge\b", str(f.get("quote") or ""), re.I):
            D += self._edge_heights()                        # "thin edge 5 mm" is how high the edge is
            note += ", and the heights of narrow edge faces"
        if pa and pb and re.search(r"\b(legs?|arms?|wings?|flanges?|sides?)\b", str(f.get("quote") or ""), re.I):
            D += self._legs()                                    # "each leg 60 long" of a bent strip, whatever the angle: from its end to where the faces of the two legs would meet
            note += ", and the legs of an angle from end to corner"
        if (pa or pb) and not any(rng[0] <= d <= rng[1] for d in D):          # "15 mm each end", "between the grooves": to small faces too, a shoulder or the wall of a groove
            tiny = [p for p in self.M.planes if 0.25 < p["area"] <= 0.003 * self.M.area]
            D += [abs(float(p["w"] - a[0] @ p["n"])) for a in la + lb if a[2] is None for p in tiny if abs(a[1] @ p["n"]) < 1e-6]
            if pa and pb:
                D += [abs(float(p["w"] - (p["n"] @ q["n"]) * q["w"])) for p in tiny for q in self.M.planes if p is not q and abs(p["n"] @ q["n"]) > 1 - 1e-6]
        if pa and pb and not any(rng[0] <= d <= rng[1] for d in D) and re.search(r"\b(?:mouth|opening|open|wide at|across the top)\b", str(f.get("quote") or ""), re.I):          # "30 wide at the mouth": the gap a notch leaves in the face it is cut into
            A = self.M.planes
            D += [float(p["poly"].distance(q["poly"])) for p, q in itertools.combinations(A, 2) if p["n"] @ q["n"] > 1 - 1e-6 and abs(p["w"] - q["w"]) < 1e-3]
            note += ", and the gaps a notch leaves between two pieces of one face"
        rims = [e for e in ends if re.match(r"(hole|bore)\w*\s+(edge|rim|wall)", e)]
        if len(rims) == 2:                                   # metal left between two holes, not the distance of their centres
            rs = [(c["at"], c["axis"], c["d"] / 2) for c in self.M.cyls if c["kind"] == "hole" and c["arc_deg"] >= 330]
            D = [float(np.linalg.norm(np.cross(a[0] - b[0], a[1]))) - a[2] - b[2] for a, b in itertools.combinations(rs, 2) if abs(a[1] @ b[1]) > 1 - 1e-6 and np.linalg.norm(np.cross(a[0] - b[0], a[1])) > 0.02]
            note = "metal between the walls of two parallel holes that do not share an axis"
            if f.get("mm") is None and f.get("mm_min") is not None and D:
                D, note = [min(D)], note + ", the thinnest"
            return self.near(f, f"{f['from']} to {f['to']}", D, rng, note, f"Is there {rng[2]} of metal between the holes?")
        self.near(f, f"{f['from']} to {f['to']}", [d for d in D if d > 1e-3], rng, note, f"Is it {rng[2]} from {f['from']} to {f['to']}?")

    def f_centred(self, f):
        """"dead centre", "centred on the width", "down the middle": the thing lies halfway between the two ends of the whole part, one way or both ways square to its own axis"""
        what, both = str(f["what"]).strip(), f.get("on") == "both"
        V = np.vstack(self.M.tri[:3])
        full = [(c["at"] + t * c["axis"], c["axis"], c["d"] / 2) for c in self.M.cyls if c["kind"] != "hole" and c["arc_deg"] > 359 for t in (c["lo"], c["hi"])]          # a round edge is drawn with corners that stop short of it

        mass = np.array(tuple(self.M.solid.center())) if hasattr(self.M, "solid") else None

        def mid(e):
            x = [(float(a @ e), r * math.sqrt(max(0.0, 1 - float(ax @ e) ** 2))) for a, ax, r in full]
            return (min([float((V @ e).min()), *(a - r for a, r in x)]) + max([float((V @ e).max()), *(a + r for a, r in x)])) / 2
        if re.match(r"(the )?(slot|gap|notch|pocket|window|groove|channel)s?\b", what, re.I):
            m = re.search(r"\d+(?:\.\d+)?", what)
            gs = [g for g in self.M.gaps() if m is None or any(abs(x - float(m[0])) <= FTOL for x in (g["w"], g["a"][1], g["b"][1]))]
            sets = [([g["at"]], [g["n"], *([g[k][0] for k in "ab" if g[k][2] == 0] if both else [])]) for g in gs]          # across its width; "both": also along it, the way it is closed at both ends
            sets += [([h["at"] for h in gs if abs(h["n"] @ g["n"]) > 1 - 1e-6 and abs(h["w"] - g["w"]) < 0.02], [g["n"]]) for g in gs if not both]
            if not gs:
                S = self._seats((float(m[0]) - FTOL, float(m[0]) + FTOL), {**f, "w_mm": float(m[0])}) if m else self._seats()
                for c in S:
                    E = [e for e in np.eye(3) if abs(e @ c["axis"]) < 1e-6 and abs(self._open(c) @ e) < 0.5]          # across it, not up out of it
                    E = [e for e in E if all(abs((h["at"] - c["at"]) @ e) < 1e-6 or abs(h["d"] - c["d"]) < 0.02 for h in S)]
                    sets += [(at, [e]) for e in E for at in ([c["at"]], [h["at"] for h in S if abs(h["d"] - c["d"]) < 0.02 and abs(h["axis"] @ c["axis"]) > 1 - 1e-6])]
        else:
            L, _ = self._things(what)
            L = [(a[0], a[1]) for a in L if a[2] is None]
            sets = []
            for at, ax in L:
                fr = next(([d for d in F if abs(d @ ax) < 1e-6] for F in self.P.frames() if any(abs(d @ ax) > 1 - 1e-6 for d in F)), None) or list(basis(ax))
                group = [b for b, bx in L if abs(bx @ ax) > 1 - 1e-6]
                sets += [([at], fr)] + ([(group, fr)] if len(group) > 1 else [])
                row = group[-1] - group[0]
                row = row - (row @ ax) * ax
                if not both and np.linalg.norm(row) > 0.1 and _MIDLINE.search(str(f.get("quote") or "")) and all(np.linalg.norm(np.cross(g - group[0] - ((g - group[0]) @ ax) * ax, row)) < 0.05 * np.linalg.norm(row) for g in group):
                    sets = [(group, [np.cross(ax, row / np.linalg.norm(row))])]          # "two holes down the middle": the line they stand on, not the point between them
                    break
        if not sets:
            return self.add(f, f"{what} centred", False, 0, 1, ">=", "", f"no {what} found in the part", f"Is the {what} in the middle?")
        off = [(max if both else min)(abs(float(np.mean([a @ e for a in at]) - mid(e))) for e in E) for at, E in sets if E]
        if both and mass is not None:                            # a triangular flange: its middle is not halfway between its ends
            off += [max(abs(float(np.mean([a @ e for a in at]) - mass @ e)) for e in E) for at, E in sets if E]
        self.add(f, f"{what} centred" + (" both ways" if both else ""), None, min(off, default=1e3), FTOL, "<=", "mm", "distance of its middle, or of the middle of a group of equal ones, from halfway between the two ends of the whole part" + ("" if both else ", the better of the two ways across it"), f"Is the {what} in the middle?")

    # ---- what the judge applied
    def _loads(self):
        """[(case, force, moment about the fixed centre, lever arm, direction from the fixed centre, normal at the fixed face, where)] : each load alone and each case's sum"""
        from .judge import _points, wanted
        if not self.spec.get("loads"):
            return []
        W = wanted(self.spec, self.cand, self.params)
        rows = []
        for w in W.values():
            if w["kind"] == "bolt_pattern" and int(w.get("count") or 1) > 1:
                p = _points(w)
                if p is not None and w.get("layout") != "rect":
                    d = p[-1] - p[0]
                    if all(np.linalg.norm(np.cross(x - p[0], d)) < 1e-3 * max(d @ d, 1e-9) for x in p):
                        rows.append(d / max(np.linalg.norm(d), 1e-9))
        fix = [w for w in W.values() if w.get("role") == "fixed"]
        c0 = np.mean([w["at"] for w in fix], axis=0) if fix else None
        cases = {}
        for L in self.spec["loads"]:
            F, Mo, at = np.array(L.get("force_n") or (0, 0, 0), float), np.array(L.get("moment_nmm") or (0, 0, 0), float), W[L["on"]]["at"]
            w = W[L["on"]]
            if L.get("pressure_mpa") is not None:
                a = w["w_mm"] * (w.get("h_mm") or w.get("l_mm")) if w.get("w_mm") and (w.get("h_mm") or w.get("l_mm")) else math.pi / 4 * w["d_mm"] ** 2 if w.get("d_mm") else 0.0
                F = F - w["n"] * L["pressure_mpa"] * a
            cases.setdefault(L.get("case") or "main", []).append((F, Mo, at, L["on"]))
        out = []
        for c, ls in cases.items():
            for g in ([x] for x in ls) if len(ls) == 1 else [[x] for x in ls] + [ls]:
                F = sum(x[0] for x in g)
                m = sum(np.linalg.norm(x[0]) for x in g)
                at = sum(np.linalg.norm(x[0]) * x[2] for x in g) / m if m > 1e-9 else g[0][2]
                T = sum(x[1] for x in g) + (sum(np.cross(x[2] - c0, x[0]) for x in g) if c0 is not None else 0)
                out.append({"case": c, "F": F, "T": np.asarray(T, float), "M": sum(x[1] for x in g), "r": at - c0 if c0 is not None else None, "n": fix[0]["n"] if fix else None, "around": max((float(np.linalg.norm(w["at"] - c0)) + (float(w["bcd_mm"]) / 2 if w.get("bcd_mm") and int(w.get("count") or 1) > 2 else min(float(w["dx"]), float(w["dy"])) / 2 if w["kind"] == "bolt_pattern" and w.get("dx") and w.get("dy") and int(w.get("count") or 1) > 3 and w.get("layout") == "rect" else 0.0) for w in fix), default=0.0), "rows": rows, "on": "+".join(x[3] for x in g)})
        return out

    def f_load(self, f):
        want = float(f["force_n"]) if f.get("force_n") is not None else float(f["mass_kg"]) * 9.80665 if f.get("mass_kg") is not None else None
        tq = f.get("torque_nmm")
        if want is None and tq is None:
            raise Unmeasurable("a load without a force, a mass or a torque")
        Ls = self._loads()
        if not Ls:
            return self.add(f, "load applied", False, 0, want if want is not None else tq, ">=", "N" if want is not None else "N mm", "the spec the judge was given has no load", "Was the load put on the part?")
        ran = ""
        if self.result is not None:
            d = self.result.get("detail") or {}
            if not d.get("fea"):
                self.add(f, "load was solved", False, 0, 1, ">=", "", f"the judge did not solve any load case: {d.get('fea_skipped')}", "Was the load worked through?")
            else:
                ran = "; the judge solved it"
        size = (lambda L: np.linalg.norm(L["F"])) if want is not None else (lambda L: max(np.linalg.norm(L["M"]), np.linalg.norm(L["T"])))
        target = (want if want is not None else float(tq)) * (1 - 0.005)
        arm, way = f.get("arm_mm"), str(f.get("direction") or "any")

        def turned(L):
            """a knock "at 25 mm height" is across the part wherever its feet are: level with the held face, and as far up as was said"""
            if way == "along" and L["rows"] and size(L) > 0 and re.search(r"\b(line|row)\b.{0,20}\b(holes?|bolts?|screws?|pins?)\b", str(f.get("quote") or ""), re.I):          # "along the line of the holes" says which line
                return bool(max(abs(float(L["F"] @ r)) for r in L["rows"]) > math.cos(math.radians(25)) * size(L))
            if way == "down" and re.search(r"\b(on|per|each|every|under) (\w+ )?(caster|castor|wheel|foot|leg|jack|support)s?\b", str(f.get("quote") or ""), re.I) and self._way(L, "up"):
                return True                                  # the floor's push on a wheel: the same pair of forces, seen from the held plate
            way_ok = self._way(L, way) or self._by_shape(L, way)
            if not way_ok and way == "along" and size(L) > 0 and re.search(r"\b(along|in line with|down) (the |its )?(\w+ )?(screw|shaft|spindle|axis|bore|hole|rod|pin|bolt|axle)\b", str(f.get("quote") or ""), re.I):          # the line that was named: an axis of a bore in the part
                return any(abs(float(L["F"] @ h["axis"])) > math.cos(math.radians(5)) * size(L) for h in self.P.bores())
            return way_ok or (way == "across" and arm is not None and L["n"] is not None and size(L) > 0 and want is not None and abs(float(L["F"] @ L["n"])) < math.cos(math.radians(65)) * size(L)
                              and abs(float(L["r"] @ L["n"])) >= float(arm) - FTOL) or way_ok

        def score(L):
            a = self._arm(L) if arm is not None else 0.0
            t = turned(L)
            return int(size(L) >= target) + int(arm is None or a >= arm - FTOL) + int(t is None or bool(t)), float(size(L))          # int: two numpy truths add up to one
        L = max(Ls, key=score)
        self.add(f, "load applied", None, size(L), target, ">=", "N" if want is not None else "N mm",
                 f"largest fitting load in the spec: on {L['on']}, case {L['case']}, force {np.round(L['F'], 2).tolist()} N" + ("" if want is not None else f", moment about the held place {np.round(L['T'], 1).tolist()} N mm") + f"; 0.5 % less is allowed for rounding{ran}", "Was the whole load put on the part?")
        if arm is not None:
            self.add(f, "load arm", None, self._arm(L), float(arm) - FTOL, ">=", "mm", "distance from the centre of the held interfaces to the line of the force, as the judge applied it", "Does the load act as far out as asked?")
        ok = turned(L)
        if way != "any":
            if ok is None:
                raise Unmeasurable(f"no meaning for the direction {way!r} here")
            self.add(f, f"load direction {way}", ok, 1 if ok else 0, 1, ">=", "", {"down": "within 30 degrees of -Z, the contract's gravity", "up": "within 30 degrees of +Z", "horizontal": "within 25 degrees of level", "along": "within 25 degrees of the line from the held place to the load, or of the held face's normal",
                     "across": "more than 65 degrees from that line; square to the held face when the load sits in the middle of what holds it, or level with that face at the height asked for", "pull": "away from the held place"}[way] + ("; the plate is drawn lying flat and the force is in its plane, so it is taken to stand upright in use" if getattr(self, "stands", False) else ""), "Does the load push the right way?")

    def _by_shape(self, L, way):
        """the words as the facts prompt puts them: along the part's length, across its length or its flat face. And a flat plate is drawn lying down, whichever way it hangs: a force in its
        plane may be the "up" or "down" of a plate that stands (the row says so)"""
        m = float(np.linalg.norm(L["F"]))
        if m < 1e-9 or way not in ("along", "across", "up", "down", "horizontal"):
            return False
        e, fr = L["F"] / m, min(self.P.frames(), key=lambda fr: np.prod([self.M.extent(d) for d in fr]))
        x = sorted(((self.M.extent(d), i) for i, d in enumerate(fr)))
        (thin, k), (mid, _), (long_, j) = x
        if way in ("along", "across") and long_ > 1.5 * mid:
            c = abs(float(e @ fr[j]))
            return bool(c > math.cos(math.radians(25)) if way == "along" else c < math.cos(math.radians(65)))
        if thin > FLAT * mid:
            return False
        if way in ("up", "down", "horizontal"):
            self.stands = abs(float(e @ fr[k])) < 0.05 and abs(fr[k][2]) > 1 - 1e-6 and L["n"] is not None and abs(float(L["n"] @ fr[k])) > 1 - 1e-6
            return self.stands
        return bool(abs(float(e @ fr[k])) > math.cos(math.radians(25))) if way == "across" else False

    @staticmethod
    def _arm(L):
        m = np.linalg.norm(L["F"])
        if L["r"] is None:
            return 0.0
        return float(np.linalg.norm(np.cross(L["r"], L["F"])) / m) if m > 1e-9 else float(np.linalg.norm(L["r"]))

    @staticmethod
    def _way(L, way):
        """True, False, or None when the word or the load gives nothing to compare"""
        m = np.linalg.norm(L["F"])
        if way == "any":
            return True
        if way not in ("down", "up", "horizontal", "along", "across", "pull") or m < 1e-9:
            return None
        e = L["F"] / m
        if way == "up":
            return bool(e[2] > math.cos(math.radians(30)))
        if way == "horizontal":
            return bool(abs(e[2]) < math.sin(math.radians(25)))
        if way == "down":
            return bool(e[2] < -math.cos(math.radians(30)))
        ax = [x for x in ((L["r"] / np.linalg.norm(L["r"])) if L["r"] is not None and np.linalg.norm(L["r"]) > 1 else None, -L["n"] if L["n"] is not None else None) if x is not None]
        if not ax:
            return None
        c = [float(e @ a) for a in ax]
        if way == "pull":
            return bool(max(c) > math.cos(math.radians(25)))
        return bool(max(map(abs, c)) > math.cos(math.radians(25))) if way == "along" else bool(abs(c[0]) < math.cos(math.radians(65)) or (len(ax) == 1 or L.get("around", 0) > np.linalg.norm(L["r"]) and abs(ax[0] @ ax[1]) > 0.9) and abs(c[-1]) > math.cos(math.radians(25)))          # held all round the load: the part lies between the two, so square to the held face is across it

    def f_limit(self, f):
        lim = self.spec.get("limits") or {}
        n = 0
        if f.get("mass_g") is not None:
            n += 1
            if self._mat() is None:
                raise Unmeasurable("no material on record, so no mass")
            g = self.M.volume * matdb.get(self._mat())["rho"] / 1000
            band = S.mass_band(str(self.spec.get("text") or ""))
            band = band if band and band[0] - 1e-6 <= float(f["mass_g"]) <= band[1] + 1e-6 else None
            self.add(f, "mass", None, g, (band[1] if band else float(f["mass_g"])) * 1.001, "<=", "g", f"{self.M.volume:.0f} mm3 of {self._mat()}", "Is it light enough?")
            if band:
                self.add(f, "mass, the least", None, g, band[0] * 0.999, ">=", "g", "the request gives the weight with a play either way", "Is it heavy enough?")
        for k, key, op, unit in (("deflection_mm", "max_deflection_mm", "<=", "mm"), ("safety_factor", "min_safety_factor", ">=", "x")):
            if f.get(k) is not None:
                n += 1
                v = lim.get(key)
                if k == "safety_factor" and v is None and self._mat():
                    v = matdb.get(self._mat())["sf"]           # the judge's default when the spec states none
                if v is None:
                    self.add(f, f"{k} limit applied", False, 0, 1, ">=", "", f"the spec the judge was given has no {key}", "Was the limit used?")
                else:
                    self.add(f, f"{k} limit applied", None, v, float(f[k]), op, unit, f"the limit the judge held the part to ({key}); whether it is met is the judge's own row", "Was a limit at least this strict used?")
                if not self.spec.get("loads"):
                    self.add(f, "limit has a load", False, 0, 1, ">=", "", "the spec has no load, so this limit was never tested", "Was there a load to test it with?")
        if not n:
            raise Unmeasurable("a limit without deflection_mm, mass_g or safety_factor")

    def _mat(self):
        k = ((self.result or {}).get("detail") or {}).get("material", {}).get("key") or self.spec.get("material")
        return matdb.resolve(k) if k else None

    def f_material(self, f):
        name = str(f.get("name") or "")
        used = self._mat()
        if not used or not self.spec.get("material"):
            return self.add(f, "material", False, 0, 1, ">=", "", f"the request names {name!r} and the spec states no material", "Is it the right material?")
        opts, why = [], []
        for part in re.split(r"\s+or\s+|\s*/\s*|,", name):
            try:
                opts += matdb.family(part)
            except KeyError as e:
                why.append(str(e.args[0]))
        if not opts:
            raise Unmeasurable("; ".join(why) or "no name")
        self.add(f, f"material {name}", used in opts, used in opts, 1, ">=", "", f"the judge used {used}; {name!r} allows {', '.join(opts)}", "Is it the right material?")

    def f_process(self, f):
        name = str(f.get("name") or "").lower()
        hit = [p for pat, ps in PROCESS_WORDS for p in ps if re.search(pat, name)]
        used = ((self.result or {}).get("detail") or {}).get("process") or self.spec.get("process")
        if re.search(r"\b(?:is|are|would be|'s) (?:fine|ok|okay|good|possible|allowed|alright|all right)\b|\bif you (?:like|want|prefer)\b|\bup to you\b", str(f.get("quote") or ""), re.I):
            return self.add(f, f"process {name}", True, 1, 1, ">=", "", f"allowed, not asked for; the judge used the rules of {used or 'no process'}", "Is it made the right way?")
        if not hit:
            raise Unmeasurable(f"no rules for the process {name!r}")
        if not used:
            return self.add(f, "process", False, 0, 1, ">=", "", f"the request says {name!r} and the spec states no process", "Is it made the right way?")
        self.add(f, f"process {name}", used in hit, used in hit, 1, ">=", "", f"the judge used the rules of {used}", "Is it made the right way?")


PROCESS_WORDS = ((r"\bedm\b|erod|erosion", ("laser", "cnc")), (r"laser|water ?jet|plasma", ("laser",)), (r"^(?!.*(?:laser|water|plasma)).*cut", ("laser", "cnc")), (r"print|fdm|fff", ("fdm",)), (r"mill|cnc|machin|turn|lathe|drill|bored", ("cnc",)), (r"bend|bent|fold|sheet|press|brake|form", ("sheet",)))
_MIDLINE = re.compile(r"\b(?:down|along|on) (?:the |its )?(?:middle|cent(?:er|re)(?: ?line)?)\b|\bcent(?:er|re) ?line\b|\b(?:of|on|in) (?:the |its )?(?:\w+ of (?:the )?)?width\b|\bwidthways?\b", re.I)
KEYS = {"size": ("mm", "mm_min", "mm_max", "which"), "thickness": ("mm", "mm_min", "mm_max"), "holes": ("count", "count_min", "d_mm", "d_min", "d_max", "screw", "through", "thread", "depth_mm", "countersunk", "counterbored"),
        "spacing": ("mm", "d_mm", "d_min", "d_max", "screw", "thread", "pattern", "dx", "dy", "bcd_mm"), "bore": ("d_mm", "d_min", "d_max", "depth_mm"), "outer_d": ("d_mm", "d_min", "d_max", "length_mm"),
        "slot": ("count", "count_min", "w_mm", "l_mm", "screw"), "edge": ("mm", "mm_min", "mm_max"), "pocket": ("w_mm", "l_mm", "d_mm", "depth_mm"), "across_flats": ("mm", "n"), "angle": ("deg",), "distance": ("mm", "mm_min", "mm_max", "from", "to"), "centred": ("what", "on"),
        "load": ("force_n", "mass_kg", "torque_nmm", "arm_mm", "direction"), "limit": ("deflection_mm", "mass_g", "safety_factor"), "material": ("name",), "process": ("name",)}

FORMS = ("edge", "slot.screw", "slot.open", "pocket.depth", "distance.pattern")          # ways to state a fact beyond the plain ones; facts.form names them, and one that is missing here goes to `unmeasured`


def _line(d):
    return d if d[int(np.argmax(np.abs(d) > 1e-6))] > 0 else -d


def fact_rows(solid_or_step, facts, spec=None, cand=None, params=None, result=None):
    """rows for every fact of the second reading. solid_or_step: a build123d solid, a STEP path or a Measured. result: judge()'s answer for the same part, when there is one"""
    M = solid_or_step if isinstance(solid_or_step, Measured) else Measured.from_step(solid_or_step) if isinstance(solid_or_step, str) or hasattr(solid_or_step, "__fspath__") else Measured(solid_or_step)
    return _Checker(M, facts, spec, cand, params, result).run()
