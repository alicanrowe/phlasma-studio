"""What a maker in solid wood takes for granted, put into a request that leaves it open: which way the grain runs, that a wall bracket is sawn from one board lying on its side, how far apart its screws
sit and that they are wood screws. Only what was not stated is filled in, each with its reason in `assumed`. `settle` is called on a fresh request (parse.py) and again when one of its sizes is changed
(app/make_spec.py)."""
import math
import re

from .grain import AXES

HANDBOOK = "FPL-GTR-282 Wood Handbook"
# shank diameter in mm by gauge, table 8-9 (chapter 8, research.fs.usda.gov/treesearch/62253, read 2 Jan 2027); only the gauges sold everywhere. A wood screw in mm is named by its shank
SCREWS = {"#6": 3.51, "#8": 4.17, "#10": 4.83, "#12": 5.49, "#14": 6.15, "4 mm": 4.0, "5 mm": 5.0, "6 mm": 6.0, "8 mm": 8.0}
# the hole each one slides through, mm: for a gauge the next bit in 1/64 in steps that is a little over the shank (9/64, 11/64, 13/64, 7/32 and 1/4 in), for a screw in mm half a millimetre more. OUR CHOICE
BITS = {"#6": "9/64", "#8": "11/64", "#10": "13/64", "#12": "7/32", "#14": "1/4"}
HOLES = {k: round(25.4 * int(BITS[k].split("/")[0]) / int(BITS[k].split("/")[1]), 3) if k in BITS else d + 0.5 for k, d in SCREWS.items()}
HEAD = 2.0          # the head of a wood screw over its shank. MY CHOICE: a little under what flat and round heads measure
# what a board of each nominal thickness measures once planed, mm: hardwood, surfaced two sides, table 6-4; softwood, dressed dry, table 6-6 (chapter 6, research.fs.usda.gov/treesearch/62245, read 2 Jan 2027)
HARD = (14.3, 20.6, 27.0, 33.3, 38.1, 44.5, 57.2, 69.9)          # 9/16, 13/16, 1 1/16, 1 5/16, 1 1/2, 1 3/4, 2 1/4, 2 3/4 in
SOFT = (19.05, 25.4, 31.75, 38.1, 50.8, 63.5)                     # 3/4, 1, 1 1/4, 1 1/2, 2, 2 1/2 in
# birch plywood: sheet thicknesses a mill lists, mm, and sheets glued face to face where one is too thin. Riga Ply data sheet 10/2025, "Standard thicknesses" (finieris.com/wp-content/uploads/2025/10/
# Riga-Ply-datasheet-EN.pdf, read 2 Jan 2027); thinner and thicker ones are on the same list, but are seldom kept by a shop. At most three sheets, MY CHOICE
PLY = (12.0, 15.0, 18.0, 21.0, 24.0, 27.0, 30.0)
GLUED = {**{t: (t, 1) for t in PLY}, **{n * t: (t, n) for n in (2, 3) for t in PLY if 30 < n * t <= 72 and t >= 18}}
HOOK = 20.0         # mm, the least a small hook is wide: it is sawn from the next board or sheet on the list. MY CHOICE: more than the 16 mm a strap is given (synth/peg.py)
# what each of them starts from as it is sawn, mm (inches at the yard): hardwood from the same table 6-4, its 2 1/2 in by the same step; pine is sold planed already, so it has no entry
SAWN = {14.3: 19.05, 20.6: 25.4, 27.0: 31.75, 33.3: 38.1, 38.1: 44.45, 44.5: 50.8, 57.2: 63.5, 69.9: 76.2}
OVER_LONG, OVER_WIDE = (25.0, 25.4), (12.0, 12.7)          # mm to spare on a rough board, along the grain for split ends and across it for the saw and the plane, in a request in mm and in inches. MY CHOICE
# lengths wood screws are sold in, mm. By gauge: Home Depot, flat head wood screws; 5 and 6 mm: Screwfix and TBS, Spax and TurboGold; 8 mm: IronmongeryDirect, Spax washer head (all read 2 Jan 2027)
# #8: Home Depot, Everbilt flat head, read 2 Jan 2027
LENGTHS = {"#8": (31.75, 38.1, 44.45, 50.8, 63.5), "#10": (50.8, 63.5, 76.2, 88.9), "#12": (50.8, 76.2, 88.9), "#14": (31.75, 38.1, 50.8, 63.5, 76.2, 88.9, 101.6), "5 mm": (40, 45, 50, 70, 80, 90, 100),
           "6 mm": (60, 80, 100, 120, 140, 150, 180), "8 mm": (80, 100, 120, 140, 160)}
# lag screws: diameter and length of the tapered tip, mm, by size; lengths, and the thread of each, NDS 2015 table L2 (awc.org/codes-standards)
LAGS = {"1/4": (6.35, 3.97), "5/16": (7.94, 4.76), "3/8": (9.525, 5.56)}
LAG_LENGTHS = tuple(25.4 * x for x in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8))
# what a stud holds. NDS 2015 (National Design Specification for Wood Construction), eq. 12.2-2: a wood screw in side grain is allowed 2850 G^2 D lb for each inch of thread in the wood, a fifth of what the
# average one held in tests (commentary C12.2.2.1; the test formula is eq. 8-10 of the Wood Handbook, chapter 8). Lag screws: eq. 12.2-1, 1800 G^(3/2) D^(3/4), without the tip. Table L3: two thirds of
# a wood screw is thread. Table 2.3.2: a load that stays, as what stands on a shelf does, is allowed 0.9 of it
STUD_G = 0.42       # specific gravity of spruce-pine-fir, NDS 2015 table 12.3.3A: the wood most studs are sawn from. Which one stands in a wall isn't known, OUR CHOICE
LASTING = 0.9
BOARD = 12.7        # mm of plasterboard between the bracket and the stud: the thread in it holds nothing. Half an inch is the usual sheet, OUR CHOICE
STUD_SPARE = 1.25   # the length is chosen so that the screw holds this many times what pulls on it, where one is sold so long. OUR CHOICE
NDS = "NDS 2015 eq. 12.2-2"
STUD_PRY = 2.5      # the simulation reads 2.5 to 2.8 times what leverage alone gives on the top screw of an oak bracket whose corner is filled (254 mm deep, 2 Jan 2027). Only chooses how deep the heads are sunk
LEFT = 25.4         # mm of wood that stays under the head of a screw that is sunk to reach a stud. OUR CHOICE
BITE = 6.0          # shank diameters a wood screw goes into what is behind the part, at least. MY CHOICE: what holds there is not checked
SLIM = 8.0          # a bracket's reach over the thickness of its board, at most, so that it doesn't twist. MY CHOICE
STOCKY = 0.5        # and its back is at most this share of its reach thick. MY CHOICE
SPAN = 0.55         # the screws of a wall bracket take up this share of its reach up the wall, when its height is open. MY CHOICE: with the arm above them the back is then about three quarters as tall as the bracket is deep
INCH, METRIC = ("#10", "#12", "#14"), ("5 mm", "6 mm", "8 mm")          # the ones chosen from
RIM = 0.27          # the pull at the edge of a round patch over the pressure on it, (1 - 2 nu) / 2 with nu 0.23: Johnson, Contact Mechanics, section 3.4. Across the grain this splits the wood round a screw's head
PRY = 1.5           # a back that bends pries on its top screw: the simulation reads 1.4 to 1.6 times what leverage alone gives (oak, 254 mm deep, 2 Jan 2027). Only chooses the screw
END = 4.0           # shank diameters from a screw to the end of its board: what the handbook asks of a bolt on the side it is pushed to (page 8-16). Used to lay them out
WHY = {"grain": "which way the grain runs is not stated: along the longest part that carries the load, as a maker would run it",
       "flat": "which way the grain runs is not stated: along the longest side",
       "said": "the stated thickness is the board's: the bracket is sawn from it in one piece",
       "board": "no thickness stated: the thinnest planed board that is at least an eighth of the bracket's depth and holds the load with a back no thicker than half of it, MY CHOICE",
       "sheet": "no thickness stated: the thinnest sheet, or two or three glued together, that is at least an eighth of the bracket's depth and holds the load with a back no thicker than half of it, MY CHOICE",
       "hook": "no width stated: sawn in one piece from a board or a sheet this thick, wide enough for a strap, MY CHOICE",
       "dy": "hole spacing not stated: the screws follow the height of the back, about half the bracket's depth in all, MY CHOICE",
       "room": "hole spacing not stated: as far apart as the stated height leaves room for, MY CHOICE",
       "screw": "no screw size stated: a wood screw, MY CHOICE",
       "pocket": "the back is thicker than the longest screw of this size can pass and still bite: its head is sunk in a counterbore, MY CHOICE"}
GRAIN = re.compile(r"[,;]?\s*(?:\b(?:and|but|with|please|so)\s+)*(?:\b(?:run|running|have|keep|put|turn|make)\s+)?(?:\bthe\s+|\bits\s+)?\bgrain\b(?:\s+(?:running|runs?|to run|should run|goes|going|go|is|lies|laid))*"
                   r"\s+(?P<how>along|up and down|up|down|across|with|parallel to|in line with|over)?\s*(?:the\s+|its\s+)?(?P<what>arm|depth|shelf|reach|load|back|wall|height|length|width|long way|long side|longest side|short side|vertical(?:ly)?|horizontal(?:ly)?|upright|sideways)?\b", re.I)


def solid(spec):
    from .matdb import MATERIALS
    return bool((MATERIALS.get((spec or {}).get("material")) or {}).get("grain"))


def plywood(spec):
    return (spec or {}).get("material") == "birch_ply"


def sawn(spec):
    """is this part cut out of a board or a sheet, in one thickness?"""
    return solid(spec) or plywood(spec)


def sheets(t):
    """(thickness of the sheet, how many are glued together) of a plywood part this thick; None when it is not sold so"""
    return next((v for k, v in sorted(GLUED.items(), key=lambda q: q[1][1]) if abs(k - t) < 0.3), None)


def board_list(spec):
    """thicknesses in mm; the exact sixteenths of an inch where the request is in inches. Plywood is sold in mm everywhere"""
    if plywood(spec):
        return sorted(GLUED)
    row = SOFT if "pine" in str(spec["material"]) else HARD
    return [round(b / 1.5875) * 1.5875 for b in row] if spec.get("grid") == "in" else list(row)


def asked(text):
    """(how the text says the grain should run: "arm", "back", "width", "long" or None, the text without those words)"""
    m = GRAIN.search(text or "")
    if not m or not (m["how"] or m["what"]):
        return None, text
    how, what = (m["how"] or "").lower(), (m["what"] or "").lower()
    if how == "across" and what or what in ("width", "sideways", "short side"):
        way = "width"
    elif what in ("arm", "depth", "shelf", "reach", "load") or what.startswith("horizontal"):
        way = "arm"
    elif what in ("back", "wall", "height", "upright") or what.startswith("vertical") or how in ("up", "down", "up and down"):
        way = "back"
    elif what:
        way = "long"
    else:
        return None, text
    return way, (text[:m.start()] + " " + text[m.end():]).strip()


def _fixed(spec):
    return next((f for f in spec.get("interfaces") or [] if f.get("role") == "fixed" and f.get("normal")), None)


def is_bracket(spec):
    return bool(re.search("bracket|hook|peg|holder", str(spec.get("name")))) and _fixed(spec) is not None


def way(spec, word=None):
    """the axis the grain runs along. `word`: as `asked` gives it"""
    f, size = _fixed(spec), {a: (v.get("eq") or v.get("max") or 0) for a, v in (spec.get("size_mm") or {}).items()}
    if is_bracket(spec):
        out = f["normal"][1]
        back = "z" if out != "z" else "x"
        return {"back": back, "width": next(a for a in "xyz" if a not in (out, back))}.get(word, back if word is None and (size.get(back) or 0) > 1.2 * _reach(spec) else out)
    flat = sorted("xyz", key=lambda a: -size.get(a, 0)) if size else ["x", "y", "z"]
    return flat[1] if word == "width" else "z" if word == "back" and f is not None and f["normal"][1] != "z" else flat[0]


def _reach(spec):
    """how far a wall bracket stands out, or how far out its load is"""
    f = _fixed(spec)
    k = f["normal"][1]
    s = (spec.get("size_mm") or {}).get(k) or {}
    return float(s.get("eq") or s.get("max") or max([abs(i["at"]["xyz".index(k)] or 0) for i in spec.get("interfaces") or [] if i is not f and isinstance(i.get("at"), list) and not isinstance(i["at"]["xyz".index(k)], str)] + [0.0]))


def _pull(spec, f):
    """N on the screw that is pulled hardest, by leverage about the lower end of the back: a hand rule that only chooses the screw"""
    F, arm, n = sum(math.hypot(*w["force_n"]) for w in spec.get("loads") or [] if w.get("force_n")), _reach(spec), int(f.get("count") or 1)
    up = [25.0 + i * (f.get("dy") or 25.0) for i in range(n)]
    return F * arm * up[-1] / sum(y * y for y in up) if f["normal"][1] == "x" else F / n


def _back(spec, wide):
    """mm, how thick the leg that bends across the grain has to be in a board this thick: bending at the corner by hand, and half as much again for the hole in it (the simulation asked for 1.3 to 1.5 times
    the hand figure on oak, beech and pine brackets, 2 Jan 2027). Only chooses the board"""
    from .matdb import MATERIALS
    m = MATERIALS[spec["material"]]
    F = sum(math.hypot(*w["force_n"]) for w in spec.get("loads") or [] if w.get("force_n"))
    if plywood(spec):
        return 1.5 * math.sqrt(6 * F * _reach(spec) / (wide * m["sy"] / ((spec.get("limits") or {}).get("min_safety_factor") or m["sf"])))
    return 1.5 * math.sqrt(6 * F * _reach(spec) / (wide * m["grain"]["tension_across"] / ((spec.get("limits") or {}).get("min_safety_factor") or m["sf"])))


def _bored(spec, wide, inch):
    """the same back where it is thicker than the longest screw passes: the counterbore takes the width of its rim out of the board as well"""
    b, name = _back(spec, wide), (INCH if inch else METRIC)[-1]
    return b if b <= under_head(name, spec) else _back(spec, wide - (pocket(spec, name)[0] - SCREWS[name]))


def screw(spec, f, inch):
    """the smallest usual wood screw whose head presses the wood no harder than it may"""
    from .grain import at_angle
    from .matdb import MATERIALS
    m = MATERIALS[spec["material"]]
    sf = (spec.get("limits") or {}).get("min_safety_factor") or m["sf"]
    if plywood(spec):          # no weak way in the plane of the sheet: one strength for the press of the head and the pull at its edge
        most = m["sy"] / sf
    else:
        g = m["grain"]
        most = at_angle(g["crush"], g["crush_across"], AXES[spec["grain"]], AXES[f["normal"][1]]) / sf
        most = min(most, g["tension_across"] / sf / RIM)
    N = PRY * _pull(spec, f)
    return next((s for s in INCH if N / (math.pi / 4 * (HEAD ** 2 - 1) * SCREWS[s] ** 2) <= most), INCH[-1]) if inch else next((s for s in METRIC if N / (math.pi / 4 * (HEAD ** 2 - 1) * SCREWS[s] ** 2) <= most), METRIC[-1])


# how much a board of each wood grows across its grain for every point its moisture rises, as a share of its width: the larger, tangential coefficient, table 13-5 (chapter 13, treesearch/62261, read 2 Jan 2027)
SWELL = {"white_oak": 0.00376, "red_oak": 0.00304, "ash": 0.00274, "walnut": 0.00274, "hard_maple": 0.00353, "cherry": 0.00248, "beech": 0.00431, "yellow_pine": 0.00259, "white_pine": 0.00212}
POINTS = 4.0        # points of moisture a board indoors goes through between a heated winter and a damp summer. MY CHOICE


def board(spec, ext):
    """(thickness of the planed board a part is cut from, its length along the grain, its width across it), mm. The part lies in the board with its thinnest side across the grain"""
    g = "xyz".index(spec.get("grain") or "xyz"[max(range(3), key=lambda k: ext[k])])
    t, w = sorted(ext[k] for k in range(3) if k != g)
    return next((b for b in board_list(spec) if b >= t - 0.2), math.ceil(t)), ext[g], w


def tape(spec, v):
    """up to the next whole millimetre, or the next sixteenth of an inch for a request in inches"""
    return math.ceil(v / 1.5875 - 0.01) * 1.5875 if spec.get("grid") == "in" else math.ceil(v - 0.01)


def rough(spec, ext):
    """the board of a part, once for the list, the drawing and the steps, all mm: {"t", "long", "wide": planed and cut to size, "sawn": its thickness from the saw or None where it is sold planed,
    "rough": (length, width) to buy}"""
    t, long, wide = board(spec, ext)
    row = {} if "pine" in str(spec["material"]) else SAWN
    near = min(row, key=lambda k: abs(k - t), default=None)
    sawn = tape(spec, row[near]) if near and abs(near - t) < 1.0 else tape(spec, t + 5.0) if row else None          # a thickness that is on no list: 5 mm to plane off, MY CHOICE
    a, b = (q[spec.get("grid") == "in"] for q in (OVER_LONG, OVER_WIDE))
    return {"t": t, "long": long, "wide": wide, "sawn": sawn, "over": (a, b), "rough": (tape(spec, long + a), tape(spec, wide + b))}


def screw_length(name, grip):
    """the shortest length in mm a wood screw is sold in that passes `grip` mm of the part and still bites, or None"""
    d = SCREWS.get(name)
    return next((x for x in LENGTHS.get(name, ()) if d and x >= grip + BITE * d - 0.5), None)


def behind(spec):
    """("stud"|"timber"|"plugs"|"post", what the request calls it) the screws of a wall part go into, as the request says; (None, "") when it says nothing of it"""
    a = next((a for a in (spec or {}).get("assumed") or [] if isinstance(a, dict) and a.get("key") == "context.behind"), None)
    kind, _, said = str(a["value"]).partition(": ") if a else ("", "", "")
    return (kind, said) if kind in ("stud", "timber", "plugs", "post") else (None, "")


def gauge(spec, i):
    """the name of the screw that goes into the wood behind: "#10", "5 mm", "1/4"; None when it is no wood screw"""
    if i.get("wood_screw"):
        return i["wood_screw"]
    say = next((str(a.get("value")) for a in (spec or {}).get("assumed") or [] if isinstance(a, dict) and a.get("key") == f"context.{i.get('id')}_screw"), "").replace(" ", "")
    m = re.match(r"(#\d+|\d+/\d+)", say)
    return m[1] if m and (m[1] in SCREWS or m[1] in LAGS) else None


def pilot(name):
    """(mm, as a drill is sold) of the hole drilled into a softwood stud for a wood screw or a lag screw, or None. Wood Handbook, chapter 8 (treesearch/62253, read 2 Jan 2027): about 70 % of the core of the thread in
    softwood, and the core averages two thirds of the shank; for a lag screw 60 % of the shank, which is in its ranges for both the light and the denser softwoods. To the nearest 1/64 in or half millimetre"""
    d = 0.6 * LAGS[name][0] if name in LAGS else 0.7 * 2 / 3 * SCREWS[name] if name in SCREWS else None
    if d is None:
        return None
    if name.endswith("mm"):
        v = round(2 * d) / 2
        return v, f"{v:g} mm"
    n = round(d / 25.4 * 64)
    k = math.gcd(n, 64)
    return 25.4 * n / 64, f"{n // k}/{64 // k} in"


def holds(name, length, grip, gap):
    """(N one screw of this length may carry pulled out of a softwood stud, mm of its thread that is in the stud), by the NDS. `grip` mm of it are in the part, `gap` in what stands before the stud"""
    lag = name in LAGS
    d, tip = LAGS[name] if lag else (SCREWS[name], 0.0)
    thread = min(6 * 25.4, length / 2 + 12.7) if lag else 2 / 3 * length
    deep = max(0.0, min(length - grip - gap, thread) - tip)
    w = 1800 * STUD_G ** 1.5 * (d / 25.4) ** 0.75 if lag else 2850 * STUD_G ** 2 * d / 25.4          # lb for each inch
    return LASTING * w * 4.44822 * deep / 25.4, deep


def stud_screw(spec, i, grip, pull):
    """{"name", "length", "gap", "deep", "holds_n"} of the shortest screw sold that holds this pull with something to spare, or the longest there is; None when nothing says that the screws go into timber"""
    kind, _ = behind(spec)
    name = gauge(spec, i) if kind in ("stud", "timber") else None
    row = LAG_LENGTHS if name in LAGS else LENGTHS.get(name)
    if not row:
        return None
    gap = BOARD if kind == "stud" else 0.0
    d = LAGS[name][0] if name in LAGS else SCREWS[name]
    fits = [x for x in row if x >= grip + gap + BITE * d - 0.5] or [row[-1]]
    n = next((x for x in fits if holds(name, x, grip, gap)[0] >= STUD_SPARE * pull), fits[-1])
    may, deep = holds(name, n, grip, gap)
    return {"name": name, "length": n, "gap": gap, "deep": deep, "holds_n": may}


def under_head(name, spec=None):
    """mm of wood the longest screw of this gauge can have under its head and still bite: a thicker back gets a counterbore. Where the request says that there is a stud behind, it has to bite deep enough to
    hold the pull on it as well, and at least LEFT stays under the head"""
    if name not in LENGTHS:
        return None
    bite, f = BITE * SCREWS[name], _fixed(spec) if spec else None
    kind = behind(spec)[0] if f else None
    if kind not in ("stud", "timber"):
        return LENGTHS[name][-1] - bite
    gap = BOARD if kind == "stud" else 0.0
    n = holds(name, 2 * LENGTHS[name][-1], LENGTHS[name][-1], 0.0)          # N for each mm of thread
    return max(LEFT, LENGTHS[name][-1] - gap - max(bite, STUD_SPARE * STUD_PRY * _pull(spec, f) / (n[0] / n[1])))


def pocket(spec, name):
    """(diameter of the counterbore of a wood screw, the wood left under its head), mm, both as a drill and a tape read them"""
    inch = spec.get("grid") == "in"
    step = 1.5875 if inch else 1.0
    return math.ceil((HEAD * SCREWS[name] + 1.0) / step - 1e-6) * step, math.floor(under_head(name, spec) / step + 1e-6) * step          # 1 mm of room round the head, MY CHOICE


def grain_words(spec):
    """"along the arm": which way the grain runs, by the name of what it runs along"""
    g, f = spec.get("grain"), _fixed(spec)
    if is_bracket(spec) and g:
        out = f["normal"][1]
        return "along the arm" if g == out else "up the back" if g == ("z" if out != "z" else "x") else "across the width"
    size = {a: v.get("eq") or v.get("max") or 0 for a, v in (spec.get("size_mm") or {}).items()}
    big = sorted((a for a in size), key=lambda a: -size[a])
    return "along the length" if not g or not big or g == big[0] else "across the width" if len(big) > 1 and g == big[1] else "through the thickness"


def glue_up(spec, t):
    """(what to buy, what to do first) of a plywood part this thick, as sentences"""
    got, f = sheets(t), lambda v: f"{v:.2f}".rstrip("0").rstrip(".")
    if got is None:
        near = sorted(GLUED, key=lambda b: abs(b - t))[:2]
        return f"{f(t)} mm thick", f"{f(t)} mm is not a thickness birch plywood is usually sold in. The nearest are {f(min(near))} and {f(max(near))} mm: ask for the part again in one of them, or find a sheet that measures {f(t)} mm."
    sheet, n = got
    if n == 1:
        return f"{f(sheet)} mm thick", ""
    return f"{f(sheet)} mm thick, {n} pieces to glue together", f"Glue {n} pieces of {f(sheet)} mm plywood face to face with wood glue, clamp them all over and let the glue dry. Together they are {f(t)} mm thick."


def season(spec, wide):
    """a sentence on how much the part moves with the seasons"""
    v = wide * SWELL.get(spec["material"], 0.0035) * POINTS
    v = f"{max(1, round(v / 1.5875)) * 1.5875:g}" if spec.get("grid") == "in" else f"{v:.1f}"
    return f"Wood moves with the seasons: across its grain this part is about {v} mm wider in a damp summer than in a heated winter, and along its grain it hardly changes."


def moves(spec, n):
    """[(name, from, [to], change(spec, to))]: what may be tried when the screws of a wall bracket are what fails, cheapest first. Wider apart, one more, the next size up, a thicker board. Each is put in the way the
    window puts an edit in, so what was seen to pass is what the person gets"""
    f, out = spec["interfaces"][n], []
    who = f"interfaces.{f['id']}"

    def put(*keys):
        def change(s, to, key=keys[0]):
            (s["size_mm"]["y"] if key == "size_mm.y" else s["interfaces"][n]).__setitem__("eq" if key == "size_mm.y" else key.split(".")[-1], to)
            if key.endswith(".wood_screw"):
                s["interfaces"][n]["d_mm"] = HOLES[to]
            s["assumed"] = [a for a in s.get("assumed") or [] if a.get("key") not in keys[1:]]
            settle(s)
        return change
    if f.get("dy") and f.get("layout") == "line":
        step = 12.7 if spec.get("grid") == "in" else 10.0
        tos = [round(math.ceil(f["dy"] * k / step - 1e-9) * step, 3) for k in (1.25, 1.5)]
        high = (spec.get("size_mm") or {}).get("z") or {}
        high = high.get("eq") or high.get("max")
        tos = [v for v in tos if not high or v * (f["count"] - 1) <= high - corner(spec, f) - 2 * END * (f.get("d_mm") or float(str(f["screw"])[1:]))]
        if tos:
            out.append((f"interfaces.{n}.dy", f["dy"], tos, put(f"interfaces.{n}.dy", f"{who}.dy")))
        if f["count"] < 4:
            out.append((f"interfaces.{n}.count", f["count"], [f["count"] + 1], put(f"interfaces.{n}.count", f"{who}.count", f"{who} two screws")))
    if f.get("wood_screw"):                                        # run.py offers the larger machine screws
        row = next((r for r in (INCH, METRIC) if f["wood_screw"] in r), INCH if f["wood_screw"].startswith("#") else METRIC)
        big = [s for s in row if SCREWS[s] > SCREWS[f["wood_screw"]]][:2]
        if big:
            out.append((f"interfaces.{n}.wood_screw", f["wood_screw"], big, put(f"interfaces.{n}.wood_screw", f"{who}.screw", f"context.{f['id']}_screw")))
    t = ((spec.get("size_mm") or {}).get("y") or {}).get("eq")
    if t and is_bracket(spec):
        up = [b for b in board_list(spec) if t * 1.1 < b <= 2 * t][:2]
        if up:
            out.append(("size_mm.y", t, up, put("size_mm.y", "size_mm.y", "context.board")))
    return out


def tougher(spec):
    """("white_oak",) when that is harder to pull apart across the grain than the wood that was asked for, by the same table: the one sold nearly everywhere. MY CHOICE of wood"""
    from .matdb import MATERIALS
    across = lambda k: MATERIALS[k]["grain"]["tension_across"]
    return ("white_oak",) if solid(spec) and across("white_oak") > 1.1 * across(spec["material"]) else ()


def unsettle(spec):
    """wood screws and the board taken back out of a part that is no longer of solid wood"""
    keep = spec.get("assumed") or []
    board = next((a for a in keep if a.get("key") == "context.board"), None)
    if board and (spec.get("size_mm") or {}).get("y", {}).get("eq") == board["value"]:
        del spec["size_mm"]["y"]
        if board["why"] == WHY["said"]:
            spec.setdefault("stated_dims", []).append({"what": "plate_thickness", "value": board["value"], "of": None, "op": "eq"})
    gone = {"context.board", "size_mm.y", "grain"} if board else {"grain"}
    for i in spec.get("interfaces") or []:
        if i.get("wood_screw"):
            d = i["d_mm"]
            m = min((4, 5, 6, 8), key=lambda q: (q < d - 0.2, q))
            i.update(screw=f"M{m}", hole="clearance", d_mm=None, wood_screw=None)
            keep = [{**a, "value": f"M{m}", "why": f"no screw size stated: M{m} is MY CHOICE"} if a.get("key") == f"interfaces.{i['id']}.screw" else a for a in keep]
            if not any(a.get("key") == f"interfaces.{i['id']}.screw" for a in keep):
                keep.append({"key": f"interfaces.{i['id']}.screw", "value": f"M{m}", "why": "the machine screw nearest to the wood screw that was asked for"})
    spec["assumed"] = [a for a in keep if a.get("key") not in gone]
    spec["grain"] = None
    return spec


def corner(spec, f):
    """what the arm and the curve under it take of the back: a quarter of the reach, MY CHOICE"""
    return 0.25 * _reach(spec)


def spread(spec, f):
    """-> (spacing of a row of screws up the back of a wall bracket, its reason)"""
    gaps, d = max(1, int(f.get("count") or 2) - 1), f.get("d_mm") or 5.0
    step = 12.7 if spec.get("grid") == "in" else 10.0
    size = (spec.get("size_mm") or {}).get("z") or {}
    high = size.get("eq") or size.get("max")
    if high:
        v, why = (high - corner(spec, f) - 2 * END * d) / gaps, "room"
    else:
        v, why = SPAN * _reach(spec) / gaps, "dy"
    step = step if v > 3 * step else step / 4
    return round(max(math.floor(v / step + (0.5 if why == "dy" else 1e-9)) * step, 2.5 * d), 3), WHY[why]


def _along(i, f):
    """do these screws stand in one line along the arm, or is there just the one? Then they fit in the thickness of a board"""
    return i.get("layout") in ("single", None) or i.get("layout") == "line" and not i.get("dy") and str(i.get("normal"))[1:] == "z" and f["normal"][1] == "x"


def settle(spec, text=None, word=None):
    """the same spec with the open points of a part in solid wood filled in (in place). Nothing stated is touched, and another material is left alone"""
    if not sawn(spec) or spec.get("solid"):
        return unsettle(spec) if (spec.get("grain") or any(a.get("key") == "context.board" for a in spec.get("assumed") or [] if isinstance(a, dict))) and any(i.get("wood_screw") for i in spec.get("interfaces") or []) else spec
    told = spec.setdefault("assumed", [])
    why = {str(a.get("key")): a for a in told if isinstance(a, dict)}
    drop = lambda *keys: [told.remove(why.pop(k)) for k in keys if k in why]

    def assume(key, value, reason):
        drop(key)
        why[key] = {"key": key, "value": value, "why": reason}
        told.append(why[key])
    text = str(spec.get("text") or "") if text is None else text
    inch = spec.get("grid") == "in" or bool(re.search(r"\d\s*(?:in\b|inch|\"|\u201d)|#\s?\d", text))
    bracket, f = is_bracket(spec), _fixed(spec)
    if plywood(spec):
        spec["grain"] = None          # its layers run both ways
        drop("grain")
    elif word:
        spec["grain"] = way(spec, word)
        drop("grain")
    elif not spec.get("grain") or "grain" in why:
        spec["grain"] = way(spec)
        assume("grain", spec["grain"], WHY["grain" if bracket else "flat"])
    rows = [i for i in spec.get("interfaces") or [] if i.get("kind") == "bolt_pattern"]
    wall = bracket and f["normal"] == "-x" and re.search("bracket", str(spec.get("name"))) and f["kind"] == "bolt_pattern"
    if wall and f.get("layout") in ("line", "single", None) and not f.get("dx") and not any(i is not f and not _along(i, f) for i in rows):
        size, dims = spec.setdefault("size_mm", {}), spec.get("stated_dims") or []
        t = next((d for d in dims if d["what"] in ("thickness", "plate_thickness") and d.get("op", "eq") == "eq" and d.get("of") is None and isinstance(d["value"], (int, float))), None)
        if t and "y" not in size and t["value"] >= 12.0:
            dims.remove(t)
            size["y"] = {"eq": t["value"]}
            assume("context.board", t["value"], WHY["said"])
        elif not t and ("y" not in size or "size_mm.y" in why):
            lst = board_list(spec)
            v = next((b for b in lst if b >= _reach(spec) / SLIM and b >= (18.0 if plywood(spec) else 19.0) and (_back(spec, b) if plywood(spec) else _bored(spec, b, inch)) <= STOCKY * _reach(spec)), lst[-1])
            size["y"] = {"eq": v}
            reason = WHY["sheet" if plywood(spec) else "board"]
            assume("size_mm.y", v, reason)
            assume("context.board", v, reason)
    hook = bracket and not wall and f["normal"][1] == "x" and f.get("kind") == "bolt_pattern" and not f.get("dx") and f.get("layout") in ("line", "single", None) and re.search("hook|peg", str(spec.get("name")))
    if hook and "y" not in spec.setdefault("size_mm", {}) and not any(d["what"] in ("width", "arm_width", "plate_width") for d in spec.get("stated_dims") or []):
        v = next(b for b in board_list(spec) if b >= HOOK)
        spec["size_mm"]["y"] = {"eq": v}
        for k in ("size_mm.y", "context.board"):
            assume(k, v, WHY["hook"])
    for i in rows:
        key, iid = f"interfaces.{i['id']}", i["id"]
        gauge = re.match(r"#\s?(\d+)", str((why.get(f"context.{iid}_screw") or {}).get("value")))
        metric = (why.get(f"context.{iid}_screw_mm") or {}).get("value") if re.search(r"\bwood\s?screws?\b|^(?:stud|timber|plugs):", f"{(why.get('context.behind') or {}).get('value') or text}\n{text}", re.I) else None
        said = i.get("wood_screw") or ("#" + gauge[1] if gauge and i.get("hole") == "plain" else f"{metric:g} mm" if metric and f"{metric:g} mm" in SCREWS else None)
        open_ = key + ".screw" in why and "no screw size" in str(why[key + ".screw"]["why"])
        ours = i is f and wall and i.get("layout") == "line" and (key + ".dy" in why and str(why[key + ".dy"]["why"]).startswith("hole spacing not stated"))
        if said in SCREWS and not open_:
            if i.get("wood_screw") != said or i.get("d_mm") != HOLES[said]:
                i.update(wood_screw=said, screw=None, hole="plain", d_mm=HOLES[said])
            drop(key + ".d_mm", *([key + ".screw"] if metric else []))
        elif open_ and i.get("hole") != "tapped" and (not i.get("counterbored") or key + ".counterbored" in why) and not i.get("countersunk") and i.get("role") == "fixed":
            s = screw(spec, i, inch)
            if i is f and wall and ours:          # under a stated height a large screw may leave the others no room: the largest that stays clear of its neighbour
                row = INCH if inch else METRIC
                s = next((q for q in reversed(row[:row.index(s) + 1]) if spread(spec, {**i, "d_mm": HOLES[q]})[0] >= END * SCREWS[q]), row[0])
            i.update(wood_screw=s, screw=None, hole="plain", d_mm=HOLES[s])
            assume(key + ".screw", s, WHY["screw"])
        elif open_ and i.get("role") == "mate" and i is not f and wall and _along(i, f) and i.get("hole") == "clearance":          # up into the shelf: they hold it down and carry nothing
            s = (INCH if inch else METRIC)[0]
            i.update(wood_screw=s, screw=None, hole="plain", d_mm=HOLES[s])
            assume(key + ".screw", s, WHY["screw"])
        if i is f and wall and i.get("wood_screw") and not i.get("countersunk") and (not i.get("counterbored") or key + ".counterbored" in why):
            most = under_head(i["wood_screw"], spec)
            i["counterbored"] = bool(most and _back(spec, spec["size_mm"]["y"].get("eq") or spec["size_mm"]["y"].get("max") or HARD[0]) > most) if "y" in spec["size_mm"] else False
            drop(key + ".counterbored")
            if i["counterbored"]:
                assume(key + ".counterbored", True, WHY["pocket"])
        if ours:
            i["dy"], reason = spread(spec, i)
            assume(key + ".dy", i["dy"], reason)
    return spec
