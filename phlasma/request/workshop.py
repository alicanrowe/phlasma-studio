"""What a workshop needs besides the shape of a requested part: its plain name, the stock it starts from, what to buy, what to do in which order, and the notes of
its drawing. Everything is read from the finished solid, the judged interfaces and the request; nothing here is checked, and nothing changes the part."""
import math
import re

from ..cad import blank, deliver as DL, fits
from . import timber

LENGTHS = (4, 5, 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120, 130, 140, 150, 160, 180, 200)          # mm, lengths a socket head cap screw is sold in: ISO 4762, as tabulated at fasten.it (the page synth/_shared.py reads its heads from)
LONG = 65.0           # mm of wood under the head past which its screw is hard to find. MY CHOICE
WIDEST = 200.0        # mm, the widest board most yards sell without asking. MY CHOICE
EDGE = 0.5            # mm taken off sharp edges, as on every other sheet here (ours)
PLASTIC = ("fdm",)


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


def _mm(v):
    from ..cad.sheet import _plain          # the same rounding as on the drawing
    return _plain(v, 2)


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
    q = {"stacks": stacks, "ext": ext, "process": proc, "threads": th, "mass": mass_g, "kg_mm3": mass_g / 1000.0 / solid.volume, "flat": flat, "volume": solid.volume, "material": spec.get("material")}
    k = "xyz".index(flat["normal"]) if flat else None
    q["t"] = ext[k] if flat else None
    q["round"] = not flat and S.look(solid, hs)[0] == "round"
    if proc == "sheet" and not flat:
        q["t"] = next((v for n, v in _numbers(cand).items() if n == "t"), None)
    q["sawn"] = blank.of(solid) if timber.sawn(spec) and proc == "cnc" else None          # one outline out of a board or a sheet, and round holes
    q["inner"] = sorted({round(r, 2) for _, _, r in S._fillets(solid) if r > 0.3})
    return q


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
        side = sorted((e for e in ext), reverse=True)
        a, b = math.ceil(side[0] + side[1]), math.ceil(side[1] if side[1] != side[0] else side[0])
        area = q["volume"] / t
        return {"shape": "sheet", "say": f"{_mm(t)} mm thick, about {area / 100:.0f} cm\u00b2 before bending", "kg": round(1.2 * q["volume"] * q["kg_mm3"], 3), "spare": f"A piece of {a} x {b} mm is enough for most ways of laying it out. The flat shape depends on your bending tools.", "sheet": f"{_mm(t)} mm sheet, bent"}
    if timber.plywood(spec) and q["sawn"] and not q["flat"]:
        t = q["sawn"]["t"]
        a, b = sorted((math.ceil(e + 2 * DL.SPARE - 1e-6) for k, e in zip("xyz", ext) if k != q["sawn"]["axis"]), reverse=True)
        say, glue = timber.glue_up(spec, t)
        n = (timber.sheets(t) or (t, 1))[1]
        return {"shape": "plywood", "say": f"{say}, {'each ' if n > 1 else ''}{a} x {b} mm", "kg": round(a * b * t * q["kg_mm3"], 3), "sheet": f"{_mm(t)} mm plywood" if n == 1 else f"{n} x {_mm(t / n)} mm plywood, glued",
                "spare": f"The size includes {DL.SPARE:g} mm to spare all round for sawing, our choice.", "glue": glue, "t": t, "n": n}
    if timber.solid(spec) and q["process"] != "laser":
        t, long, wide = timber.board(spec, ext)
        glue = " It is wider than most boards are sold: glue it up from narrower ones, with the grain of all of them running the same way." if wide > WIDEST else ""
        return {"shape": "board", "say": f"{_mm(t)} mm thick once planed, at least {math.ceil(long)} mm along the grain and {math.ceil(wide)} mm across it", "kg": round(t * long * wide * q["kg_mm3"], 3), "sheet": f"{_mm(t)} mm board",
                "spare": f"Choose a piece that is dry and has no knots: the strength is that of clear, straight-grained wood.{glue}", "t": t, "wide": wide}
    got = DL.stock(solid, name, q["t"] if q["flat"] else None, rho=q["kg_mm3"] * 1e9)
    if q["flat"]:
        sold = DL._sold(q["t"], name)
        word = "sheet" if q["t"] < 3 or not _metal(name) else "plate"
        got["sheet"] = f"{_mm(sold)} mm {word}" + (", milled" if sold > q["t"] + 1e-6 else "")
        got["shape"] = word
    elif got["shape"] == "round bar":
        got["sheet"] = f"{_mm(got['d'])} mm round bar" if got.get("d") else "Round bar"
    else:
        got["sheet"] = got["say"].replace("at least ", "")
    return got


def _metal(name):
    from .matdb import MATERIALS
    return (MATERIALS.get(name) or {}).get("family") == "metal"


def screws(spec, cand, q):
    """[{"screw", "count", "through" or "deep": mm of this part the screw passes or bites into, "head", "on": what it goes into}] of every screw pattern"""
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
        sunk = 0.0 if not mine or not i.get("counterbored") else max(n for dd, n, _ in mine[0]["steps"] if dd > mine[0]["d"] + 0.1) if len(mine[0]["steps"]) > 1 else 0.0
        fixed = i.get("role") == "fixed"
        wall = fixed and i["normal"][1] != "z"
        word = re.search(r"\b(wall|post|column|door|fence|ceiling|beam|bench|table|floor|frame|motor|plate)\b", str(spec.get("text") or ""), re.I)
        out.append({"screw": ws or i["screw"], "wood": bool(ws), "d": d, "count": int(i.get("count") or 1), "tapped": tapped, "grip": float(np.median([h["len"] for h in mine])) - sunk if mine else None, "head": "sunk" if i.get("countersunk") else "pocket" if i.get("counterbored") else "flat",
                    "on": ("the " + (word[1].lower() if word and word[1].lower() in ("wall", "post", "column", "door", "fence", "ceiling", "beam") else "wall") if wall else "what it is fixed to") if fixed else "the part that goes on it", "wall": wall, "tab": SCREWS.get(i.get("screw"))})
    return out


def _length(mm):
    return next((x for x in LENGTHS if x >= mm - 1e-6), None)


def buy(spec, q, got, sc):
    """the shopping list: the stock, and the screws as far as this part decides them"""
    n = material(spec.get("material"))
    rows = [{**DL.item({"filament": f"Filament, {n}", "plywood": n}.get(got["shape"], f"{got['shape'].capitalize()}, {n}"), 1, got["say"], f"The finished part weighs {DL.weight(q['mass'] / 1000)}." + (f" {got['spare']}" if got.get("spare") else "")), **({"kg": got["kg"]} if got.get("kg") else {})}]
    for s in sc:
        if s["grip"] is None:
            continue
        if s["wood"]:
            rows.append(DL.item(f"Wood screw {s['screw']}", s["count"], f"{s['screw']} wood screw, {_mm(s['d'])} mm thick at the shank", f"The first {_mm(s['grip'])} mm are used up by the part, so buy them that much longer than the thread needs in {s['on']}. What they bite into is not checked." + (" That is long for a wood screw: see that you can get them before you cut." if s["grip"] > LONG else "")))
            continue
        t, d = s["tab"] or {}, float(s["screw"][1:])
        g = _mm(s["grip"])
        if s["tapped"]:
            rows.append(DL.item(f"Screw {s['screw']}", s["count"], f"{s['screw']}, length: the thickness of what it holds plus {_mm(min(s['grip'], 1.5 * d))} mm", f"The thread here is {g} mm long. A longer screw runs out of thread or comes out at the back."))
            continue
        washer = s["head"] == "flat" and bool(t.get("washer"))
        grip = s["grip"] + (t["washer_t"] if washer else 0.0)
        long = _length(grip + d)
        kind = "countersunk head, ISO 10642" if s["head"] == "sunk" else "socket head, ISO 4762"
        rest = f"The first {_mm(grip)} mm are used up by the part" + (" and the washer" if washer else "") + "."
        into = f" If {s['on']} is steel with a tapped hole, {s['screw']} x {long} is the shortest that bites one diameter deep." if long else ""
        other = " A plaster, brick or wooden wall needs its own plug or wood screw of that thickness." if s["wall"] else ""
        rows.append(DL.item(f"Screw {s['screw']}", s["count"], f"{s['screw']}, {kind}, length depends on {s['on']}", rest + into + other))
        if washer:
            rows.append(DL.item(f"Washer {s['screw']}", s["count"], f"ISO 7089, {_mm(t['washer'])} mm across, {_mm(t['washer_t'])} mm thick", "One under each screw head. The strength check counts on them."))
    return rows


def _cuts(q, h):
    """the cutting file of a flat part makes this hole: it goes straight through the sheet, from face to face, and is not too small for the machine (cad/blank.py)"""
    return _marked(q, h, False)


def _marked(q, h, small=True):
    """the cutting file shows this hole only as a cross, to drill after: straight through, but narrower than a laser or a waterjet may cut in a sheet this thick"""
    return bool(q["flat"]) and h["through"] and blank.in_file(q.get("material"), q.get("t") or 0.0, h["d"]) != small and abs(h["axis"]["xyz".index(q["flat"]["normal"])]) > 0.999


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
        L.append("Print the part from the STL file, solid: 100% infill. The strength check counts on a solid part.")
        L.append("Lay it so that the load runs along the layers, not across them, where the shape allows it. The check used the weaker direction.")
    elif proc == "sheet" and not q["flat"]:
        L.append(f"Cut the flat shape from {_mm(q['t'])} mm sheet. Work its length out for your own bending tools, or ask the shop that bends it.")
        L.append("Drill or cut the holes before bending, and bend to the inside radius on the drawing.")
    elif got.get("shape") == "plywood":
        if got["glue"]:
            L.append(got["glue"])
        L.append("Draw the outline on the plywood from the drawing" + (", on the face of the glued piece." if got["n"] > 1 else "."))
        L.append("Saw it out a little outside the line, with a bandsaw or a jigsaw, then sand down to the line.")
    elif got.get("shape") == "board":
        thin = min(e for k, e in zip("xyz", ext) if k != spec.get("grain"))
        L.append(f"Plane the board to {_mm(thin)} mm and draw the outline on it from the drawing, with the grain running {timber.grain_words(spec)}.")
        L.append("Saw it out a little outside the line, with a bandsaw or a jigsaw, then plane or sand down to the line.")
        if q["sawn"] is None:
            L.append("Cut away the rest with a router and a chisel, to the sizes on the drawing.")
    elif q["flat"]:
        sold = DL._sold(q["t"], spec.get("material"))
        if sold > q["t"] + 1e-6:
            L.append(f"Mill the {_mm(sold)} mm plate down to {_mm(q['t'])} mm.")
        L.append("Cut the outline from the DXF cutting file with a laser, a waterjet or a router, or mark it out from the drawing and saw it." + _in_file(q))
    elif q["round"]:
        L.append(f"Saw the bar to {_mm(max(ext) + DL.FACING) if got.get('shape') == 'round bar' else 'length'} mm." if got.get("shape") == "round bar" else "Saw the piece to length, with a little over for facing.")
        L.append("Face both ends and turn the outside to the sizes on the drawing.")
    else:
        L.append(f"Saw a block that finishes at {box} mm, with {DL.FACING:g} mm over on each size.")
        L.append("Mill the outside square to size first: every size on the drawing is measured from these faces.")
        r = f" The rounded inside corners are {' and '.join(_mm(x) for x in inner[:3])} mm in radius: use a cutter no wider than {_mm(2 * inner[0])} mm there, or a ball end." if inner else ""
        L.append(("Mill away the inside and leave the ribs standing." if ribs else "Mill the rest of the shape from the drawing.") + r)
    plain, taps = {}, {}
    for h in q["stacks"]:
        t = next((t for t in q["threads"] if t["d"] and abs(t["d"] - h["d"]) < 0.06), None)
        (taps if t else plain).setdefault((round(h["d"], 2), h["through"], t["thread"] if t else None, _cuts(q, h) and got.get("shape") != "board", _marked(q, h), tuple(round(c, 1) for c in h["sunk"] or ())), []).append(h)
    reamed = [i for i in spec.get("interfaces") or [] if i.get("kind") == "bore" and i.get("fit") in ("H7", "press")]
    for (d, through, _, cut, cross, sunk), g in sorted(plain.items(), key=lambda q_: q_[0][0]):
        n, big = _n(len(g), "hole"), d > 13          # 13 mm: what an ordinary drill chuck holds (ours)
        fit = any(abs(float(i.get("d_mm") or 0) - d) < 0.01 for i in reamed)
        how = ("right through" + (", at the crosses the file marks" if cross and len(g) > 1 else ", at the cross the file marks" if cross else "")) if through else f"{_mm(g[0]['len'])} mm deep"
        if fit and cut:
            L.append(f"The file has the {_mm(d)} mm hole at its finished size. Have it cut a little under, then ream or bore it to the tolerance on the drawing.")
        elif fit:
            L.append(f"Drill the {_mm(d)} mm hole a little under size and ream or bore it to the tolerance on the drawing.")
        elif not cut and proc != "fdm":
            L.append(f"{'Bore' if big else 'Drill'} {n} {_mm(d)} mm across, {how}.")
        elif cut and proc == "cnc" and not big:
            L.append(f"If you saw the outline by hand, drill {n} {_mm(d)} mm across, {how}.")
        if sunk and proc != "fdm":
            L.append(f"Countersink {'it' if len(g) == 1 else 'them'} to {_mm(sunk[0])} mm across at {sunk[1]:.0f}\u00b0, so the screw heads sit flush.")
        for dd, deep, end in g[0]["steps"][1:]:
            if end and proc != "fdm":
                L.append(f"Counterbore {'it' if len(g) == 1 else 'them'} to {_mm(dd)} mm, {_mm(deep)} mm deep.")
    for (d, through, t, cut, cross, _), g in taps.items():
        how = ("right through" + (", at the crosses the file marks" if cross and len(g) > 1 else ", at the cross the file marks" if cross else "")) if through else f"{_mm(g[0]['len'])} mm deep"
        if cut and proc != "fdm":
            one = len(g) == 1
            L.append(f"The file makes {'the hole' if one else _n(len(g), 'hole')} {_mm(d)} mm across, the size to tap: tap {'it' if one else 'them'} {t}. If you saw the outline by hand, drill {'it' if one else 'them'} first.")
            continue
        L.append((f"Drill {_n(len(g), 'hole')} {_mm(d)} mm, {how}, and tap {'it' if len(g) == 1 else 'them'} {t}." if proc != "fdm" else f"Run an {t} tap through the {_n(len(g), 'hole')} marked {t}, slowly.") + ("" if through or proc == "fdm" else " The tap stops a little above the bottom of the hole."))
    L.append("Take off the supports and the brim, and clean the holes out with a drill turned by hand." if proc == "fdm" else "Round the edges lightly and smooth it with sandpaper, along the grain." if got.get("shape") == "board" else "Round the edges lightly and smooth it with sandpaper." if got.get("shape") == "plywood" else f"Take {EDGE:g} mm off every sharp edge with a file or a deburring tool" + (", inside the holes too." if q["stacks"] else "."))
    if sc and sc[0]["wall"] and not sc[0]["tapped"]:
        L.append(f"Hold the part against {sc[0]['on']}, level it, mark the holes through it and fix it with every screw. {sc[0]['on'][:1].upper() + sc[0]['on'][1:]} and its fixings are not checked.")
    if got.get("shape") == "board":
        L.append(timber.season(spec, got["wide"]))
    return L


def note(spec, q):
    """the workshop note of the drawing, in the same words as the other sheets"""
    if q["process"] == "fdm":
        return "3D print solid, 100% infill. Remove supports and brim."
    if timber.solid(spec) and q["process"] != "laser":
        return f"Grain runs {timber.grain_words(spec)}. Clear, straight-grained wood. Round edges lightly and sand along the grain."
    if timber.plywood(spec) and q["sawn"] and not q["flat"]:
        return "Saw from plywood with the layers in the plane of this outline. Round edges lightly and sand."
    bend = " Bend radii are inside radii." if q["process"] == "sheet" and not q["flat"] else ""
    return f"Break sharp edges {EDGE:g} mm. Finish as {'cut' if q['flat'] else 'machined' if not bend else 'bent'}, no coating.{bend}"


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
