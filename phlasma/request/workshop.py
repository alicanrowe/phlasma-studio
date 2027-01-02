"""What a workshop needs besides the shape of a requested part: its plain name, the stock it starts from, what to buy, what to do in which order, and the notes of
its drawing. Everything is read from the finished solid, the judged interfaces and the request; nothing here is checked, and nothing changes the part."""
import math
import re
from collections import Counter

from ..cad import blank as BL, deliver as DL, fits
from . import timber, ways

LENGTHS = (4, 5, 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120, 130, 140, 150, 160, 180, 200)          # mm, lengths a socket head cap screw is sold in: ISO 4762, as tabulated at fasten.it (the page synth/_shared.py reads its heads from)
WIDEST = 200.0        # mm, the widest board most yards sell without asking. MY CHOICE
EDGE = 0.5            # mm taken off sharp edges, as on every other sheet here (ours)
PLASTIC = ("fdm",)
K_FACTOR = 0.4        # where the sheet keeps its length in a bend, as a share of its thickness: the flat length follows from it. MY CHOICE, as in cad/howto.py and unfold.py
GRADE = "class 8.8"   # the strength class of the metal screws the checks count on (judge.STEEL_CLASS, ISO 898-1)


def title(spec):
    """the part's name as the window says it: "l-bracket" is an L bracket"""
    try:
        from ..app.make_spec import title as named
        return named(spec)
    except ImportError:
        from ..cad.sheet import _tidy
        return _tidy(str(spec.get("name") or "part").replace("-", " "))


def material(key):
    try:
        from ..app.make_spec import material as named
        t = named(key)
    except ImportError:
        t = str(key or "").replace("_", " ")
    return t[:1].upper() + t[1:]


def _mm(v, places=2):
    from ..cad.sheet import _plain          # the same rounding as on the drawing
    return _plain(v, places)


def _n(n, one):
    return f"{n} {one if n == 1 else one + 's'}"


def look(solid, spec, cand, mass_g, th, flat=None):
    """the facts the rest is written from"""
    from ..cad import sheet as S
    from ..cad.drawing import holes
    hs = holes(solid)
    stacks = S._stacks([h for h in hs if h["kind"] == "hole"], solid)
    bb = solid.bounding_box()
    ext = [float(v) for v in bb.size]
    proc = spec.get("process") or "cnc"
    if flat and proc == "cnc" and not timber.sawn(spec) and S.look(solid, hs)[0] == "round":          # a long round part has a flat end too, but it comes from bar on a lathe, not out of a thick plate
        flat = None
    q = {"stacks": stacks, "ext": ext, "process": proc, "threads": th, "mass": mass_g, "kg_mm3": mass_g / 1000.0 / solid.volume, "flat": flat, "volume": solid.volume, "material": spec.get("material")}
    k = "xyz".index(flat["normal"]) if flat else None
    q["t"] = ext[k] if flat else None
    q["round"] = not flat and S.look(solid, hs)[0] == "round"
    q["outside"] = sorted({round(h["d"], 2) for h in hs if h["kind"] == "boss"})
    if proc == "sheet" and not flat:
        q["t"] = next((v for n, v in _numbers(cand).items() if n == "t"), None)
        q["blank"] = blank(solid, q["t"])
    q["plate"] = None if flat or q["round"] else ways.sheet_of(solid, spec, q)          # not flat to the eye, because a screw hole runs across it: an L cut out of a 20 mm plate
    if q["plate"]:
        q["t"] = q["plate"]["t"]
    q["face"] = flat["normal"] if flat else q["plate"]["axis"] if q["plate"] else None          # the face its cutting file is drawn on
    q["sold"] = _sold(q["t"], spec) if q["face"] else None
    q["sawn"] = BL.of(solid) if timber.sawn(spec) and proc == "cnc" else None          # one outline out of a board or a sheet, and round holes
    q["inner"] = sorted({round(r, 2) for _, _, r in S._fillets(solid) if r > 0.3})
    q["way"] = ways.choose(solid, spec, q, stock(solid, spec, q))
    return q


def blank(solid, t=None):
    """the sheet a bent part is cut from, before bending: what unfold.py gives, with "long" and "wide" in mm. None where it does not unfold. The list, the drawing and the steps all read this one"""
    from ..cad.unfold import unfold
    r = unfold(solid, K_FACTOR, t)
    if not r["ok"] or not r["bends"]:
        return None
    a, b, c, d = r["polygon"].bounds
    wide, long = sorted((c - a, d - b))
    return {**r, "long": long, "wide": wide}


def _sold(t, spec):
    """the sheet or plate to buy for this thickness: the next one on the list the search picks from, in inches for a request in inches"""
    from .run import stock_mm
    row = stock_mm(spec.get("material"), spec.get("grid") == "in")[0]
    return next((x for x in row if x >= t - 0.02), None) or DL._sold(t, spec.get("material"))


def _numbers(cand, params=None):
    from ..cad.design import _num
    P = {}
    for k, v in {**cand["design"].get("params", {}), **(params or cand.get("_at") or {})}.items():
        try:
            P[k] = float(_num(v, {**P, "pi": math.pi}))
        except Exception:  # noqa: BLE001 - not a number
            continue
    return P


def stock(solid, spec, q):
    """{"shape", "say", "kg", "spare"?, "sheet": what the title block says} of what the part starts from"""
    name, ext, mat = spec.get("material"), q["ext"], material(spec.get("material"))
    if q["process"] == "fdm":
        return {"shape": "filament", "say": f"at least {max(1, math.ceil(q['mass'] * 1.1)):g} g", "kg": None, "spare": "For a solid print: the weight of the part and a tenth over for the first lines and the brim, our choice.", "sheet": "3D printed, solid"}
    if q["process"] == "sheet" and q["t"]:
        t = q["t"]
        f = q.get("blank")
        if f:
            a, b = timber.tape(spec, f["long"]), timber.tape(spec, f["wide"])
            bar = t > ways.BAR + 1e-6          # too thick for what is sold as sheet
            return {"shape": "flat bar or plate" if bar else "sheet", "say": f"{_mm(t)} mm thick, {_mm(a)} x {_mm(b)} mm before bending", "kg": round(a * b * t * q["kg_mm3"], 3), "sheet": f"{round(t, 3):g} mm {'bar or plate' if bar else 'sheet'}, {_mm(a)} x {_mm(b)} mm flat",
                    "spare": f"That is the finished flat shape, as on the drawing: ask for a little more if you cut it yourself. It is worked out with a K-factor of {K_FACTOR:g}, our choice, and a bending shop may correct it for its own tools."}
        a, b = math.ceil(sum(sorted(ext)[1:])), math.ceil(sorted(ext)[1])
        return {"shape": "sheet", "say": f"{_mm(t)} mm thick, {a} x {b} mm", "kg": round(a * b * t * q["kg_mm3"], 3), "sheet": f"{_mm(t)} mm sheet, bent",
                "spare": "That is enough for most ways of laying it out. Its flat shape was not worked out, and depends on your bending tools."}
    if timber.plywood(spec) and q["sawn"] and not q["flat"]:
        t = q["sawn"]["t"]
        a, b = sorted((math.ceil(e + 2 * DL.SPARE - 1e-6) for k, e in zip("xyz", ext) if k != q["sawn"]["axis"]), reverse=True)
        say, glue = timber.glue_up(spec, t)
        n = (timber.sheets(t) or (t, 1))[1]
        return {"shape": "plywood", "say": f"{say}, {'each ' if n > 1 else ''}{a} x {b} mm", "kg": round(a * b * t * q["kg_mm3"], 3), "sheet": f"{_mm(t)} mm plywood" if n == 1 else f"{n} x {_mm(t / n)} mm plywood, glued",
                "spare": f"The size includes {DL.SPARE:g} mm to spare all round for sawing, our choice.", "glue": glue, "t": t, "n": n}
    if timber.solid(spec) and q["process"] != "laser":
        b = timber.rough(spec, ext)
        t, (L, W) = b["t"], b["rough"]
        glue = " It is wider than most boards are sold: glue it up from narrower ones, with the grain of all of them running the same way." if W > WIDEST else ""
        return {**b, "shape": "board", "say": f"{'a sawn board' if b['sawn'] else 'a planed board'} at least {_mm(b['sawn'] or t)} x {_mm(L)} x {_mm(W)} mm, the length along the grain" + (f", to plane to {_mm(t)} mm thick" if b["sawn"] else ""),
                "kg": round((b["sawn"] or t) * L * W * q["kg_mm3"], 3), "sheet": f"{_mm(t)} mm board",
                "spare": f"The board is {_mm(b['over'][0])} mm longer and {_mm(b['over'][1])} mm wider than the part, our choice. Choose a piece that is dry and has no knots: the strength is that of clear, straight-grained wood.{glue}"}
    got = DL.stock(solid, name, q["t"] if q["face"] else None, rho=q["kg_mm3"] * 1e9, sold=q["sold"], turned=spec.get("grid") == "in", inch=spec.get("grid") == "in")          # in mm the bar sold in that very size is used as it is
    if q["face"]:
        sold = q["sold"]
        word = "sheet" if q["t"] < 3 or not _metal(name) else "plate"
        got["sheet"] = f"{_mm(sold)} mm {word}" + (", milled" if sold > q["t"] + 0.02 else "")
        got["shape"] = word
    elif got["shape"] == "round bar":
        got["sheet"] = f"{_mm(got['d'], 3)} mm round bar" if got.get("d") else "Round bar"
    else:
        got["sheet"] = got["say"].replace("at least ", "")
    return got


def _metal(name):
    from .matdb import MATERIALS
    return (MATERIALS.get(name) or {}).get("family") == "metal"


def screws(spec, cand, q, rows=None):
    """[{"screw", "count", "through" or "deep": mm of this part the screw passes or bites into, "head", "on": what it goes into}] of every screw pattern. `rows`: the judge's, which say what length was counted on where the screws go into a stud"""
    import numpy as np
    from .synth._shared import SCREWS
    out = []
    for i in (cand.get("interfaces") or {}).values():
        asked = next((f for f in spec.get("interfaces") or [] if f.get("id") == i.get("id")), {})
        ws = i.get("wood_screw") or asked.get("wood_screw")
        if i.get("kind") != "bolt_pattern" or not (i.get("screw") or ws):
            continue
        k, tapped = "xyz".index(i["normal"][1]), i.get("hole") == "tapped"
        d = next((t["d"] for t in q["threads"] if t["thread"] == i["screw"] and t["d"]), None) if tapped else i.get("d_mm")
        mine = [h for h in q["stacks"] if abs(h["axis"][k]) > 0.999 and d and any(abs(float(s[0]) - d) < 0.06 for s in h["steps"])]
        bored = lambda h: max([n for dd, n, _ in h["steps"] if dd > h["d"] + 0.1], default=0.0) if i.get("counterbored") else 0.0
        fixed = i.get("role") == "fixed"
        wall = fixed and i["normal"][1] != "z"
        word = re.search(r"\b(wall|post|column|door|fence|ceiling|beam|bench|table|floor|frame|motor|plate)\b", str(spec.get("text") or ""), re.I)
        stud = next((r["screw"] for r in rows or [] if r.get("name") == f"{i.get('id')}: screw withdrawal" and r.get("screw")), None)
        shelf = bool(ws) and not fixed and i["normal"][1] == "z"
        out.append({"stud": stud, "shelf": shelf, "behind": timber.behind(spec), "screw": ws or i["screw"], "wood": bool(ws), "d": d, "count": int(i.get("count") or 1), "tapped": tapped, "grip": float(np.median([h["len"] - bored(h) for h in mine])) if mine else None, "thin": min((h["len"] - bored(h) for h in mine), default=None), "head": "sunk" if i.get("countersunk") else "pocket" if i.get("counterbored") else "flat",
                    "on": ("the " + (word[1].lower() if word and word[1].lower() in ("wall", "post", "column", "door", "fence", "ceiling", "beam") else "wall") if wall else "what it is fixed to") if fixed else "the part that goes on it", "wall": wall, "tab": SCREWS.get(i.get("screw"))})
    return out


def _length(mm):
    return next((x for x in LENGTHS if x >= mm - 1e-6), None)


def buy(spec, q, got, sc):
    """the shopping list: the stock, and the screws as far as this part decides them"""
    n = material(spec.get("material"))
    rows = [{**DL.item({"filament": f"Filament, {n}", "plywood": n}.get(got["shape"], f"{got['shape'].capitalize()}, {n}"), 1, got["say"], f"The finished part weighs {DL.weight(q['mass'] / 1000)}." + (f" {got['spare']}" if got.get("spare") else "")), **({"kg": got["kg"]} if got.get("kg") else {})}]
    held = bool(spec.get("loads"))          # a load was checked, and the screws and washers with it
    grade = f", {GRADE}" if held else ""          # said of metal screws alone: a wood screw has no such class
    for s in sc:
        if s["grip"] is None:
            continue
        if s["wood"]:
            G, what = (f"{_mm(s['thin'])} mm to " if _mm(s.get("thin", s["grip"])) != _mm(s["grip"]) else "") + _mm(s["grip"]), "Shelf screw" if s.get("shelf") else "Wall screw" if s["wall"] and any(x.get("shelf") for x in sc) else "Wood screw"
            if s.get("stud"):
                st = s["stud"]
                behind = s["behind"][1] or "the stud"
                rows.append(DL.item(f"{what} {s['screw']}", s["count"], f"{s['screw']} wood screw, {_mm(st['length'])} mm long", f"The first {G} mm are used up by the part" + (f" and {_mm(st['gap'])} mm by the plasterboard" if st["gap"] else "") + f". The strength check counts on the rest holding in {re.sub('^an? ', 'the ', behind)}."))
                continue
            if s.get("shelf"):
                rows.append(DL.item(f"{what} {s['screw']}", s["count"], f"{s['screw']} wood screw, {G} mm longer than two thirds of the shelf's thickness", f"The first {G} mm are used up by the arm. The rest must not come out of the top of the shelf."))
                continue
            n = timber.screw_length(s["screw"], s["grip"])
            bite = _mm(n - s["grip"]) if n else ""
            rows.append(DL.item(f"{what} {s['screw']}", s["count"], f"{s['screw']} wood screw, {_mm(n)} mm long" if n else f"{s['screw']} wood screw, at least {_mm(s['grip'] + timber.BITE * s['d'])} mm long",
                                f"The first {G} mm are used up by the part" + (f", which leaves {bite} mm for {s['on']}." if n else f". That is longer than this screw is usually sold in: see that you can get it before you cut.") + " What the screw bites into is not checked."))
            continue
        t, d = s["tab"] or {}, float(s["screw"][1:])
        g = _mm(s["grip"])
        if s["tapped"]:
            rows.append(DL.item(f"Screw {s['screw']}", s["count"], f"{s['screw']}{grade}, length: the thickness of what it holds plus {_mm(min(s['grip'], 1.5 * d))} mm", f"The thread here is {g} mm long. A longer screw runs out of thread or comes out at the back."))
            continue
        washer = s["head"] == "flat" and bool(t.get("washer"))
        grip = s["grip"] + (t["washer_t"] if washer else 0.0)
        long = _length(grip + d)
        kind = "countersunk head, ISO 10642" if s["head"] == "sunk" else "socket head, ISO 4762"
        rest = f"The first {_mm(grip)} mm are used up by the part" + (" and the washer" if washer else "") + "."
        into = f" If {s['on']} is steel with a tapped hole, {s['screw']} x {long} is the shortest that bites one diameter deep." if long else ""
        other = "" if not s["wall"] or (s.get("behind") or [None])[0] in ("stud", "timber", "post") else " A plaster, brick or wooden wall needs its own plug or wood screw of that thickness."
        rows.append(DL.item(f"Screw {s['screw']}", s["count"], f"{s['screw']}{grade}, {kind}, length depends on {s['on']}", rest + into + other))
        if washer:
            rows.append(DL.item(f"Washer {s['screw']}", s["count"], f"ISO 7089, {_mm(t['washer'])} mm across, {_mm(t['washer_t'])} mm thick", "One under each screw head." + (" The strength check counts on them." if held else "")))
    return rows


def _cuts(q, h):
    """the cutting file of a flat part makes this hole: it goes straight through the sheet, from face to face, and is not too small for the machine (cad/blank.py)"""
    if q.get("blank"):
        return h["through"] and any(x["round"] and abs(x["d"] - h["d"]) < 0.02 for x in q["blank"]["holes"])
    return _marked(q, h, False)


def _marked(q, h, small=True):
    """the cutting file shows this hole only as a cross, to drill after: straight through, but narrower than a laser or a waterjet may cut in a sheet this thick"""
    face = q.get("face") or (q.get("flat") or {}).get("normal")
    return bool(face) and h["through"] and BL.in_file(q.get("material"), q.get("t") or 0.0, h["d"]) != small and abs(h["axis"]["xyz".index(face)]) > 0.999


def _in_file(q):
    n, of = sum(_cuts(q, h) for h in q["stacks"]), len(q["stacks"])
    if not n:
        small = sum(_marked(q, h) for h in q["stacks"])
        if small and small == of:
            return " The hole is only a cross in the file, because it is narrower than the sheet is thick: drill it." if of == 1 else f" The {of} holes are only crosses in the file, because they are narrower than the sheet is thick: drill them."
        return " The file is the outline alone: drill from the drawing." if of else ""
    small = sum(_marked(q, h) for h in q["stacks"])
    if small:
        return f" {'The larger hole is' if n == 1 else f'The {n} larger holes are'} in the file. " + ("A small one is only a cross" if small == 1 else f"The {small} small ones are only crosses") + (", because it is narrower than the sheet is thick: drill it." if small == 1 else ", because they are narrower than the sheet is thick: drill them.")
    return " " + ("The hole is" if of == 1 else "Every hole is" if n == of else f"{n} of the {of} holes {'is' if n == 1 else 'are'}") + " in the file."


def steps(spec, cand, q, got, sc):
    """what to do, in order, one sentence or two each"""
    ext, proc, L = q["ext"], q["process"], []
    box = " x ".join(_mm(v) for v in sorted(ext, reverse=True))
    inner = q["inner"]
    ribs = any(f.get("id", "").startswith(("rib", "gusset")) for f in cand["design"]["features"])
    if proc == "fdm":
        L.append("Print the part from the STL file, solid: 100% infill." + (" The strength check counts on a solid part." if spec.get("loads") else ""))
        if spec.get("loads"):
            L.append("Lay it so that the load runs along the layers, not across them, where the shape allows it. The check used the weaker direction.")
    elif proc == "sheet" and not q["flat"]:
        f = q.get("blank")
        if f:
            n, of = sum(h["round"] for h in f["holes"]), len(q["stacks"])
            L.append(f"Cut the flat shape, {_mm(timber.tape(spec, f['long']))} x {_mm(timber.tape(spec, f['wide']))} mm, from {_mm(q['t'])} mm {'flat bar or plate' if q['t'] > ways.BAR + 1e-6 else 'sheet'}: with a laser or a waterjet from the DXF cutting file, or by hand from the flat pattern on the drawing." + (" The holes are in the file." if n == of > 1 else " The hole is in the file." if n == of == 1 else ""))
            b = f["bends"]
            L.append(" ".join(f"Bend {'it' if len(b) == 1 else f'line {i}'} {x['dir']} by {x['angle_deg']:.4g}\u00b0 to an inside radius of {_mm(x['r_inner'])} mm." for i, x in enumerate(b, 1)) + " Up is towards you, seen as the flat pattern is drawn. Drill or cut every hole before you bend.")
        else:
            L.append(f"Cut the flat shape from {_mm(q['t'])} mm sheet. Work its length out for your own bending tools, or ask the shop that bends it.")
            L.append("Drill or cut the holes before bending, and bend to the inside radius on the drawing.")
    elif got.get("shape") == "plywood":
        if got["glue"]:
            L.append(got["glue"])
        L.append("Draw the outline on the plywood from the drawing" + (", on the face of the glued piece." if got["n"] > 1 else "."))
        L.append("Saw it out a little outside the line, with a bandsaw or a jigsaw, then sand down to the line.")
    elif got.get("shape") == "board":
        L.append((f"Plane the board from {_mm(got['sawn'])} mm down to {_mm(got['t'])} mm thick" if got["sawn"] else f"Start from a board planed to {_mm(got['t'])} mm") + f", and draw the outline on it from the drawing, with the grain running {timber.grain_words(spec)}.")
        L.append("Saw it out a little outside the line, with a bandsaw or a jigsaw, then plane or sand down to the line.")
        if q["sawn"] is None:
            L.append("Cut away the rest with a router and a chisel, to the sizes on the drawing.")
    elif q["face"]:
        sold, metal = q["sold"], _metal(spec.get("material"))
        if sold > q["t"] + 0.02:
            L.append(f"Mill the {_mm(sold)} mm plate down to {_mm(q['t'])} mm.")
        if q["way"]["way"] == "mill":
            L.append("Mark the outline out on the plate from the drawing, or stick a full-size print of the DXF file on it, and saw it out a little outside the line.")
            r = f" The rounded inside corners are {' and '.join(_mm(x) for x in inner[:3])} mm in radius: use a cutter no wider than {_mm(2 * inner[0])} mm there." if inner else ""
            L.append("Mill the edges to the sizes on the drawing." + r)
        else:
            L.append(f"Have the outline cut from the DXF cutting file with a laser{' or a waterjet' if metal else ' or a router'}, or mark it out from the drawing and saw it." + _in_file(q))
    elif q["round"]:
        L.append(f"Saw the bar to {_mm(got['long'], 3)} mm: the ends are faced after that." if got.get("shape") == "round bar" else "Saw the piece to length, with a little over for facing.")
        L.append("Face both ends. The outside stays as the bar is sold." if got.get("d") and len(q["outside"]) == 1 and abs(got["d"] - q["outside"][0]) < 0.02 else "Face both ends and turn the outside to the sizes on the drawing.")
    else:
        L.append(f"Saw a block that finishes at {box} mm, with {DL.FACING:g} mm over on each size.")
        L.append("Mill the outside square to size first: every size on the drawing is measured from these faces.")
        r = f" The rounded inside corners are {' and '.join(_mm(x) for x in inner[:3])} mm in radius: use a cutter no wider than {_mm(2 * inner[0])} mm there, or a ball end." if inner else ""
        L.append(("Mill away the inside and leave the ribs standing." if ribs else "Mill the rest of the shape from the drawing.") + r)
    plain, taps = {}, {}
    for h in q["stacks"]:
        t = next((t for t in q["threads"] if t["d"] and abs(t["d"] - h["d"]) < 0.06), None)
        (taps if t else plain).setdefault((round(h["d"], 2), h["through"], t["thread"] if t else None, _cuts(q, h) and got.get("shape") != "board", _marked(q, h), tuple(round(c, 1) for c in h["sunk"] or ()), len(h["steps"]) > 1 and got.get("shape") == "board"), []).append(h)
    reamed = [i for i in spec.get("interfaces") or [] if i.get("kind") == "bore" and i.get("fit") in ("H7", "press")]
    for (d, through, _, cut, cross, sunk, _), g in sorted(plain.items(), key=lambda q_: q_[0][0]):
        n, big = _n(len(g), "hole"), d > 13          # 13 mm: what an ordinary drill chuck holds (ours)
        fit = any(abs(float(i.get("d_mm") or 0) - d) < 0.01 for i in reamed)
        how = ("right through" + (", at the crosses the file marks" if cross and len(g) > 1 else ", at the cross the file marks" if cross else "")) if through else f"{_mm(g[0]['len'])} mm deep"
        if got.get("shape") == "board":          # the wide hole first: once the narrow one is there its bit has nothing to centre on
            for dd, deep, end in g[0]["steps"][1:]:
                if end:
                    left = next((s_["grip"] for s_ in sc if s_["d"] and abs(s_["d"] - d) < 0.06 and s_["grip"]), None) if len({round(h["steps"][-1][1], 1) for h in g}) > 1 or any(f.get("id") == "corner" for f in cand["design"]["features"]) else None
                    each = sorted(((h["at"][2], h["len"] - h["steps"][-1][1]) for h in g), reverse=True) if left else []          # a slope's low holes go deeper, so that their heads too have a flat seat: then one figure would spoil them
                    if len({_mm(x) for _, x in each}) > 1:
                        left = None
                        runs_ = []
                        for _, x in each:
                            if runs_ and runs_[-1][0] == _mm(x):
                                runs_[-1][1] += 1
                            else:
                                runs_.append([_mm(x), 1])
                        where = [("the top" if k == 0 else "the bottom" if k == len(runs_) - 1 else "the next") + (f" {c}" if c > 1 else " one") for k, (_, c) in enumerate(runs_)]
                        stops = ", ".join(f"{x} mm at {w}" for (x, _), w in zip(runs_, where))
                        L.append(f"Bore {n} {_mm(dd)} mm across for the screw heads, with a flat-bottomed bit, from the sloping edge, with the back flat on the table of a drill press. Stop where this much wood is left: {stops}.")
                        how += f", in the middle of {'that one' if len(g) == 1 else 'those'}"
                        continue
                    L.append(f"Bore {n} {_mm(dd)} mm across for the screw heads, with a flat-bottomed bit, " + (f"from the sloping edge, with the back flat on the table of a drill press. Stop where {_mm(left)} mm of wood is left." if left else f"{_mm(deep)} mm deep."))
                    how += f", in the middle of {'that one' if len(g) == 1 else 'those'}"
        if fit and cut:
            L.append(f"The file has the {_mm(d)} mm hole at its finished size. Have it cut a little under, then ream or bore it to the tolerance on the drawing.")
        elif fit:
            L.append(f"Drill the {_mm(d)} mm hole a little under size and ream or bore it to the tolerance on the drawing.")
        elif not cut and proc != "fdm":
            bit = next((timber.BITS[s_["screw"]] for s_ in sc if s_["wood"] and s_["screw"] in timber.BITS and s_["d"] and abs(s_["d"] - d) < 0.06), None)
            if got.get("shape") == "board" and any(x.get("shelf") for x in sc):          # two rows: which one this is
                n = _n(len(g), "shelf screw hole" if abs(g[0]["axis"][2]) > 0.999 else "wall screw hole")
            L.append(f"{'Bore' if big else 'Drill'} {n} " + (f"with a {bit} in bit, {how}." if bit else f"{_mm(d)} mm across, {how}.") + (f" {wide(d, through)}" if big and got.get("shape") not in ("board", "plywood") else ""))
        elif cut and q["way"]["way"] == "mill":
            L.append(f"{'Bore' if big else 'Drill'} {n} {_mm(d)} mm across, {how}." + (f" {wide(d, through)}" if big else ""))
        elif cut and proc in ("cnc", "laser"):
            L.append(f"If you saw the outline by hand, {'make' if big else 'drill'} {f'the {_mm(d)} mm hole' if len(g) == 1 else f'{n} {_mm(d)} mm across'}, {how}." + (f" {wide(d, through)}" if big else ""))
        if sunk and proc != "fdm":
            L.append(f"Countersink {'it' if len(g) == 1 else 'them'} to {_mm(sunk[0])} mm across at {sunk[1]:.0f}\u00b0, so the screw heads sit flush.")
        for (dd, deep, end), k in Counter((a, round(b, 2), c) for a, b, c in g[0]["steps"][1:]).items():
            if end and proc != "fdm" and got.get("shape") != "board":
                L.append(f"Counterbore {'it' if len(g) == 1 else 'them'} to {_mm(dd)} mm, {_mm(deep)} mm deep{', from both faces' if k == 2 else ''}.")
    for (d, through, t, cut, cross, _, _), g in taps.items():
        how = ("right through" + (", at the crosses the file marks" if cross and len(g) > 1 else ", at the cross the file marks" if cross else "")) if through else f"{_mm(g[0]['len'])} mm deep"
        if cut and proc != "fdm":
            one = len(g) == 1
            L.append(f"The file makes {'the hole' if one else _n(len(g), 'hole')} {_mm(d)} mm across, the size to tap: tap {'it' if one else 'them'} {t}. If you saw the outline by hand, drill {'it' if one else 'them'} first.")
            continue
        L.append((f"Drill {_n(len(g), 'hole')} {_mm(d)} mm, {how}, and tap {'it' if len(g) == 1 else 'them'} {t}." if proc != "fdm" else f"Run an {t} tap through the {_n(len(g), 'hole')} marked {t}, slowly.") + ("" if through or proc == "fdm" else " The tap stops a little above the bottom of the hole."))
    L.append("Take off the supports and the brim, and clean the holes out with a drill turned by hand." if proc == "fdm" else "Round the edges lightly and sand it to 180 grit, along the grain." if got.get("shape") == "board" else "Round the edges lightly and sand it to 180 grit." if got.get("shape") == "plywood" else f"Take {EDGE:g} mm off every sharp edge with a file or a deburring tool" + (", inside the holes too." if q["stacks"] else "."))
    if sc and sc[0]["wall"] and not sc[0]["tapped"]:
        st, (kind, behind) = sc[0].get("stud"), sc[0].get("behind") or (None, "")
        into = re.sub("^an? ", "the ", behind or "") or "the stud"
        pin = timber.pilot(st["name"]) if st and st.get("name") else None
        if pin:          # from the face the part lies on, so the gauge on the drill is set once
            far = math.floor((st["length"] - min(x for x in (sc[0]["thin"], sc[0]["grip"]) if x is not None)) / (3.175 if spec.get("grid") == "in" else 1.0) + 1e-6) * (3.175 if spec.get("grid") == "in" else 1.0)
            L.append(f"Hold the part against {sc[0]['on']}, level it and mark the holes through it. Find the middle of {into} first: every screw has to go into it.")
            L.append(f"Take the part away and drill a pilot hole at each mark with a {pin[1]} bit, {_mm(far, 3)} mm deep from the face of {sc[0]['on']}. That is what the Wood Handbook asks for in softwood, so that the screw holds and doesn't split {into}.")
            L.append("Screw it on with every screw, turned in and not hammered.")
        tail = (f" Every one has to go into the middle of {into}, so find it first." if st else "" if kind in ("stud", "timber", "post") else f" {sc[0]['on'][:1].upper() + sc[0]['on'][1:]} and its fixings are not checked.")
        if not pin:
            L.append(f"Hold the part against {sc[0]['on']}, level it, mark the holes through it and screw it on with every screw.{tail}")
    if any(x.get("shelf") for x in sc):
        L.append("Lay the shelf on the arm and drive the shelf screws up into it from below.")
    if got.get("shape") == "board":
        L.append(timber.season(spec, got["wide"]))
    return L


STEP_DRILL = 30.0          # mm: the widest hole a stepped or blacksmith's drill makes in a pillar drill (ours)
HOLE_SAW = 150.0          # mm: about the widest hole saw a tool shop keeps (ours)


def wide(d, through):
    """how to make a hole that no ordinary drill makes, by its size"""
    if not through:
        return "Mill it, or use a boring head on a milling machine."
    if d <= STEP_DRILL:
        return "Drill it in steps with a large drill in a pillar drill, or bore it on a milling machine."
    if d <= HOLE_SAW:
        return "Use a hole saw just under that size and file or bore it out to the line, or a boring head on a milling machine."
    return "Drill a hole inside the line, saw round with a jigsaw and a metal blade, and file to the line. A boring head on a milling machine makes it truly round."


def finish(spec, q):
    """how the sheet speaks of surfaces and tolerances (sheet._block): "profile" for a metal part cut from sheet or plate, whose edges may stay as cut, "cut" for one machined all over, "wood" in a woodworker's words"""
    if q["process"] == "fdm":
        return None
    if timber.solid(spec) and q["process"] != "laser":
        return "wood"
    return None if not _metal(spec.get("material")) else "profile" if q["process"] == "sheet" or q["way"]["way"] == "laser" and q["face"] else "cut"


def _pilots(sc):
    """the holes to drill in the stud, for the drawing's notes, "" when no screw goes into one"""
    st = next((s["stud"] for s in sc if s.get("stud")), None)
    pin = timber.pilot(st["name"]) if st and st.get("name") else None
    return f" Pilot holes in the stud: {pin[1]} drill." if pin else ""


def note(spec, q, sc=()):
    """the workshop note of the drawing, in the same words as the other sheets"""
    if q["process"] == "fdm":
        return "3D print solid, 100% infill. Remove supports and brim."
    if timber.solid(spec) and q["process"] != "laser":
        return f"Grain runs {timber.grain_words(spec)}. Clear, straight-grained wood. Round edges lightly and sand along the grain." + _pilots(sc)
    if timber.plywood(spec) and q["sawn"] and not q["flat"]:
        return "Saw from plywood with the layers in the plane of this outline. Round edges lightly and sand." + _pilots(sc)
    bend = " Bend radii are inside radii." + (f" The flat pattern takes a K-factor of {K_FACTOR:g}, our choice." if q.get("blank") else "") if q["process"] == "sheet" and not q["flat"] else ""
    way = q["way"]["way"]
    start = f"Laser or waterjet the outline from {_mm(q['t'])} mm {'sheet' if q['t'] < 3 else 'plate'}. " if way == "laser" and q["face"] and _metal(spec.get("material")) else ""
    return f"{start}Break sharp edges {EDGE:g} mm. Finish as {'bent' if bend else 'cut' if way == 'laser' else 'turned' if way == 'turn' else 'machined'}, no coating.{bend}"


def callouts(spec, solid, q):
    """(tapped: {drawn diameter: thread}, hole tolerances for the sheet) as far as the request gives them"""
    tapped = {}
    for t in q["threads"]:
        same = [h for h in q["stacks"] if t["d"] and any(abs(s[0] - t["d"]) < 0.02 for s in h["steps"])]
        if same and len(same) <= sum(o["count"] for o in q["threads"] if o["d"] == t["d"] and o["thread"] == t["thread"]):          # a plain hole of the same size makes it unsure which is threaded
            tapped[t["d"]] = t["thread"]
    tol = []
    for i in spec.get("interfaces") or []:
        if i.get("kind") != "bore" or not i.get("d_mm"):
            continue
        d = float(i["d_mm"])
        at = {h["d"] for h in q["stacks"] if (-0.01 < h["d"] - d <= 0.03 * d + 0.31 if i.get("fit") == "clearance" else abs(h["d"] - d) < 0.01)}          # a sliding hole may be drawn with its room already in it (judge._bore)
        got = fits.bore(i.get("fit"), min(at, key=lambda x: abs(x - d))) if at else None
        if got:          # past the table: the note says the fit and the shop looks it up
            drawn = min(at, key=lambda x: abs(x - d))
            tol.append({"d_min": drawn - 0.01, "d_max": drawn + 0.01, "size_tol": [round(got[1] - drawn, 3), round(got[2] - drawn, 3)], "class": got[0]})
    return tapped, tol


PLACE = 0.4            # mm: how far a hole that no screw of this part decides may stand from its exact place, as the width of a zone (ours: what ISO 2768-m already allows over 30 to 120 mm is 0.3 each way)


def datums(solid, spec, cand, q, tol):
    """the tolerance block of the sheet: the face the part is laid or screwed on is A, and the two edges its holes are measured from are B and C; on a round plate B is its outside.
    Every hole gets a position zone. For a hole a screw passes, or a thread it goes into, that is half the play between the screw and its clearance hole, so that two parts made to
    the same rule always go together (ASME Y14.5-2009 appendix B, fixed fastener: T = (H - F) / 2). None for wood and prints, and where a face to measure from is missing:
    then only the fits in `tol` are on the sheet"""
    from ..cad.drawing import _gt
    plain = {"holes": tol} if tol else None
    if not _metal(spec.get("material")) or q["process"] == "fdm" or not q["stacks"]:
        return plain
    faces_ = {k: v for k, v in (cand.get("interfaces") or {}).items() if v.get("kind") == "bolt_pattern"}
    fixed = next((i["normal"] for i in faces_.values() if i.get("role") == "fixed" and i.get("normal")), None)
    k = "xyz".index(q["flat"]["normal"]) if q["flat"] else "xyz".index(fixed[-1]) if fixed else None
    if k is None:
        return plain
    bb = solid.bounding_box()
    lo, hi, mid = ([c.X, c.Y, c.Z] for c in (bb.min, bb.max, bb.center()))
    flat_at = lambda face: any(_gt(f) == "PLANE" and abs([f.normal_at().X, f.normal_at().Y, f.normal_at().Z]["xyz".index(face[1])] - (1 if face[0] == "+" else -1)) < 1e-6 and abs([f.center().X, f.center().Y, f.center().Z]["xyz".index(face[1])] - (hi if face[0] == "+" else lo)["xyz".index(face[1])]) < 1e-3 for f in solid.faces())
    a = fixed if fixed and not q["flat"] else "-" + "xyz"[k]
    u, v = [i for i in range(3) if i != k]
    mine = [h for h in q["stacks"] if abs(h["axis"][k]) > 0.999]
    if not mine or not flat_at(a) or len({round(h["d"], 2) for h in mine}) > 4 or len(mine) >= 12 and q["flat"]:          # past a dozen a table gives the places
        return plain
    side = [("+" if view(solid, spec, q) == "x" and "xyz"[i] == "x" else "-") + "xyz"[i] for i in (u, v)]          # the left and the lower edge of the view that sees the holes
    size = [hi[i] - lo[i] for i in range(3)]
    disc = abs(size[u] - size[v]) < 0.01 * size[u] and not flat_at(side[0])
    if disc:
        out, at = [0.0] * 3, list(mid)
        out[u], out[v] = -math.sqrt(0.5), math.sqrt(0.5)
        at[u], at[v] = mid[u] + out[u] * size[u] / 2, mid[v] + out[v] * size[v] / 2
        D = {"A": a, "B": {"at": at, "out": out}}
    elif all(map(flat_at, side)):
        D = {"A": a, "B": side[0], "C": side[1]}
    else:
        return plain
    rows = []
    for d in sorted({h["d"] for h in mine}):
        i = next((i for i in faces_.values() if i.get("screw") and re.fullmatch(r"M\d+", str(i["screw"])) and (abs(float(i.get("d_mm") or 0) - d) < 0.06 or i.get("hole") == "tapped" and any(t["thread"] == i["screw"] and t["d"] and abs(t["d"] - d) < 0.06 for t in q["threads"]))), None)
        m = float(i["screw"][1:]) if i else None
        play = (DL.clearance(m) if i.get("hole") == "tapped" else d) - m if i else None
        zone = max(0.1, math.floor(play / 2 * 20 + 1e-6) / 20) if play else PLACE
        fit = next((t for t in tol if t["d_min"] <= d <= t["d_max"]), {})
        only = disc and len(mine) > 1 and sum(h["d"] == d for h in mine) == 1 and math.dist([next(h for h in mine if h["d"] == d)["at"][j] for j in (u, v)], [mid[u], mid[v]]) < 0.01
        rows.append({"d_min": d - 0.01, "d_max": d + 0.01, **fit, "position": zone, "datums": list(D), "_boxed": not disc, **({"note": "on the middle"} if only else {})})
    return {"datums": D, "holes": rows}


def view(solid, spec, q):
    """the axis the main view looks along: a part that hangs on a wall is drawn as it hangs, seen from beside it. None: the sheet chooses"""
    if q["flat"] or q["round"]:
        return None
    for i in spec.get("interfaces") or []:
        n = str(i.get("normal") or "")[-1:]
        if i.get("role") == "fixed" and n in ("x", "y"):
            return "y" if n == "x" else "x"
    return None
