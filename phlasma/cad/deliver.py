"""What a generator hands over besides the checked part: the STEP file and drawing of everything it asks someone to make, `buy.json` for what they order and
`todo.json` for the work the files do not do for them. Nothing here is checked; a size that is, has its row in the verify manifest.

buy.json   [{"name", "qty", "spec", "note"}]
todo.json  ["Do this.", ...]
driving    [{"label", "value", "from": [x, y, z], "to": [x, y, z], "unit", "side", "basic"?: an exact size, in a box}]: the sizes that make the part, in its own frame, for the drawing (drawing.sheet)"""
import json
import math
import os
import re

CLEARANCE = {3: 3.4, 4: 4.5, 5: 5.5, 6: 6.6, 8: 9.0, 10: 11.0, 12: 13.5, 16: 17.5, 20: 22.0, 24: 26.0}      # ISO 273, medium series: hole for a screw of this size


def clearance(d):
    """hole diameter for a screw to pass through (ISO 273 medium); between the listed sizes, a tenth over, which is never tighter than the series"""
    return CLEARANCE.get(d, round(1.1 * d + 0.3, 1))


def drills(m):
    """the two diameters a tapped hole of this size is drawn at: the tap drill D - P, and the thread's minor diameter D - 1.0825 P (ISO 68-1, coarse pitch)"""
    from .sheet import COARSE
    p = COARSE.get(m)
    return (round(m - p, 3), round(m - 1.0825 * p, 3)) if p else ()


# ---------------------------------------------------------------- stock: what the made parts are cut from
# Round bar a stockist cuts to length, mm. Steel: bright EN1A, metric, themetalstore.co.uk/products/en1a-mild-steel-round-bar-metric (8 to 50), with 6 from RS PRO's list
# (uk.rs-online.com 4243380 and its neighbours) and 15 from bmsteel.co.uk/15mm-bright-round-bar. Aluminium: the stock list at 1stchoicemetals.co.uk/category/aluminium/round-bar
# (metric sizes, and the inch ones over 40). Read from those pages on 1 Jan 2027. Other metals: no list was read, so the size is given as "at least".
BARS = {"steel": (6, 8, 10, 12, 15, 16, 20, 25, 30, 40, 45, 50), "aluminium": (10, 12, 15, 20, 25, 30, 40, 44.45, 50.8, 57.15, 63.5, 69.85, 76.2, 82.55, 88.9, 101.6, 114.3, 127, 139.7, 152.4, 177.8, 203.2)}
# The same for a part in inches, inches: sizes that stand both under "Aluminum Rounds, 6061-T6511" (page 6-20) and under "Cold Finished - Rounds", 1018 steel (pages 1-3 to 1-6), of the Alro Metals Guide
# (alro.com/resources/webresources/alrocom/metalsguidecatalog/pdfs/Alro-Metals-Guide-FULL.pdf, read 2 Jan 2027). Its sixteenths and its sizes over 6 in are left out, OUR CHOICE
BARS_IN = (0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1, 1.125, 1.25, 1.375, 1.5, 1.625, 1.75, 1.875, 2, 2.125, 2.25, 2.375, 2.5, 2.625, 2.75, 2.875, 3, 3.25, 3.5, 3.75, 4, 4.25, 4.5, 4.75, 5, 5.25, 5.5, 5.75, 6)
FACING = 3.0          # mm added to a bar's length for sawing and facing both ends, and to each side of a block (ours)
TURNING = 2.0          # mm added to a bar's diameter when the part's outside is turned true to its bore, 1 mm a side for the skin and the run-out in the chuck (ours)
SPARE = 10.0          # mm of plate left all round a part that is cut from it, for the clamps and the lead-in of the cut (ours)
PINS = (4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 36, 40, 45, 50)          # lengths of slotted spring pins, ISO 8752 (fasteners.eu/standards/ISO/8752)
DENSITY = {"bronze": 8800.0}          # kg/m3, tin bronze, a rounded handbook figure used for the weight on the shopping list only; the rest are in materials.py


def spring_pin(d, across):
    """(length, what to do with it): the longest listed pin that does not stand out of a hub this wide"""
    L = max((x for x in PINS if x <= across), default=PINS[0])
    return L, f"The longest that stays inside the {across:g} mm hub."


def _metal(material):
    m = str(material or "")
    return "aluminium" if m.startswith(("6", "alu")) else "steel" if m[:4] in ("1018", "8.8_") else ""


def _sold(thickness, material):
    """the plate to buy for this thickness: itself, or the next one sold when the metal is aluminium and the list has one (clamp.PLATE)"""
    from .clamp import PLATE
    t = float(thickness)
    return t if _metal(material) != "aluminium" else next((p for p in PLATE if p >= t - 1e-6), t)


def stock(shape, material, thickness=None, rho=None, turned=False, sold=None, inch=False):
    """{"shape", "say", "kg"} of the piece of metal a part is cut from: plate when it has a thickness, bar when it is round, else a block. `turned`: the outside is turned all over, so the bar is larger.
    `sold`: the thickness of the plate to buy, where the caller knows the list it is on. `inch`: bar comes in inch sizes, and is sawn to an eighth of an inch"""
    from .drawing import holes
    from .materials import MATERIALS
    from .sheet import _plain, look
    fig = lambda v: _plain(v, 2)          # always mm: the window puts a list into inches
    hs = holes(shape)
    bb = shape.bounding_box()
    ext = [bb.size.X, bb.size.Y, bb.size.Z]
    rho = rho if rho else MATERIALS[material]["rho"] if material in MATERIALS else DENSITY.get(str(material))
    kg = lambda mm3: round(mm3 * 1e-9 * rho, 3) if rho else None
    if thickness:
        k = min(range(3), key=lambda i: abs(ext[i] - float(thickness)))
        w, h = sorted((e for i, e in enumerate(ext) if i != k), reverse=True)
        t, sold = float(thickness), sold or _sold(thickness, material)
        w, h = math.ceil(w + 2 * SPARE - 1e-6), math.ceil(h + 2 * SPARE - 1e-6)
        return {"shape": "plate", "say": f"{fig(sold)} mm thick, {w} x {h} mm", "kg": kg(w * h * sold), "spare": (f"Mill it down to {fig(t)} mm. " if sold > t else "") + f"The size includes {SPARE:g} mm to spare all round for cutting, our choice."}
    for i in range(3):
        o = [j for j in range(3) if j != i]
        D = max(ext[j] for j in o)
        if abs(ext[o[0]] - ext[o[1]]) < 0.01 * D and any(h["kind"] == "boss" and abs(h["axis"][i]) > 0.999 and abs(h["d"] - D) < 0.02 for h in hs):
            D += TURNING if turned else 0.0
            got = next((b for b in ([25.4 * x for x in BARS_IN] if inch and _metal(material) else BARS.get(_metal(material), ())) if b >= D - 0.01), None)
            L = math.ceil((ext[i] + FACING) / 3.175 - 1e-6) * 3.175 if inch else math.ceil(ext[i] + FACING)
            return {"shape": "round bar", "say": f"{_plain(got, 3 if inch else 2)} mm across, {_plain(L, 3)} mm long" if got else f"at least {fig(D)} mm across, {L:g} mm long", "kg": kg(math.pi / 4 * (got or D) ** 2 * L), "d": got, "long": L, **({"spare": f"The size includes at least {TURNING:g} mm for turning the outside true, our choice."} if turned else {})}
    a, b, c = (math.ceil(e + FACING - 1e-6) for e in sorted(ext, reverse=True))
    return {"shape": "block", "say": f"at least {fig(a)} x {fig(b)} x {fig(c)} mm", "kg": kg(a * b * c), "spare": f"The size includes {FACING:g} mm on each size for facing, our choice."}


def item(name, qty, spec, note=""):
    return {"name": name, "qty": int(qty), "spec": spec, "note": note}


def size(label, value, a, b, side="", unit="mm"):
    return {"label": label, "value": round(float(value), 3), "from": [float(x) for x in a], "to": [float(x) for x in b], "unit": unit, "side": side}


def _bar(mine, material):
    """one row for everything sawn from round bar of one size: the length to buy, and what each piece of it becomes"""
    from .sheet import _plain
    d, n = mine[0]["stock"]["d"], sum(m["quantity"] for m in mine)
    say = lambda m: f"{m['quantity']} x {m['title'][:1].lower() + m['title'][1:] if m['title'][1:2].islower() else m['title']}, {m['stock']['long']:g} mm" + (" each" if m["quantity"] > 1 else "")
    kg = [m["stock"]["kg"] * m["quantity"] for m in mine if m["stock"].get("kg")]
    return {**item(f"Round bar, {material(mine[0]['material'])}", 1, f"{_plain(d, 2)} mm across, {sum(m['stock']['long'] * m['quantity'] for m in mine):g} mm long",
                   f"One length, sawn into {n} pieces: {'; '.join(map(say, mine))}. Each piece includes {FACING:g} mm for the saw and for facing its ends, our choice."), **({"kg": round(sum(kg), 3)} if len(kg) == len(mine) else {})}


def lists(out, buy, todo):
    """write both lists -> {"buy": path, "todo": path}. The metal for every part made here (made.json, from `part`) comes first, then what the generator names; equal rows become one"""
    from .sheet import material
    try:
        with open(os.path.join(out, "made.json"), encoding="utf-8") as f:
            made = json.load(f)
    except (OSError, ValueError):
        made = {}
    rows, bars = [], {}
    for m in made.values():
        if (m.get("stock") or {}).get("d") and m["stock"].get("long"):          # round bar of one size is bought as one length, and the pieces are sawn from it
            bars.setdefault((material(m["material"]), m["stock"]["d"]), []).append(m)
    for m in made.values():
        if m.get("stock"):
            mine = bars.get((material(m["material"]), m["stock"].get("d")), [])
            if sum(x["quantity"] for x in mine) > 1:
                if m is mine[0]:
                    rows.append(_bar(mine, material))
                continue
            q, t = m["stock"], m["title"]
            rows.append({**item(f"{q['shape'].capitalize()}, {material(m['material'])}", m["quantity"], q["say"], f"For the {t[:1].lower() + t[1:] if t[1:2].islower() else t}." + (f" {'Each' if m['quantity'] > 1 else 'It'} weighs {weight(m['kg'])} when finished." if m.get("kg") else "") + (f" {q['spare']}" if q.get("spare") else "")), **({"kg": round(q["kg"] * m["quantity"], 3)} if q.get("kg") else {})})
    for r in buy:
        same = next((x for x in rows if (x["name"], x["spec"], x["note"]) == (r["name"], r["spec"], r["note"])), None)
        if same:
            same["qty"] += r["qty"]
        else:
            rows.append(dict(r))
    files = {}
    for k, v in (("buy", rows), ("todo", todo)):
        files[k] = os.path.join(out, k + ".json")
        with open(files[k], "w") as f:
            json.dump(v, f, indent=1)
    return files


def weight(kg):
    """a part's weight, written one way on the page, the drawing and the shopping list"""
    return f"{1000 * kg:.1f} g" if kg < 0.00995 else f"{1000 * kg:.0f} g" if kg < 0.9995 else f"{kg:.2f} kg" if kg < 100 else f"{kg:.0f} kg"


# ---------------------------------------------------------------- STEP
def step(shape, path, name):
    """one part as STEP, in mm, under its own name: a shape of one solid is written as that solid, so it opens as a part and not as an assembly holding a "COMPOUND\""""
    from build123d import Compound, Solid
    got = list(shape.solids())
    if len(got) == 1:
        s = Solid(_still(got[0].wrapped))
        s.label = name
    else:
        for i, q in enumerate(got, 1):
            q.label = f"{name} {i}"
        s = Compound(children=got, label=name)
    _write_step(s, path, name)
    from OCP.BinTools import BinTools
    BinTools.Write_s(s.wrapped, os.path.splitext(path)[0] + ".brep")
    return path


def read_step(path):
    """the solids of a STEP file written here, from the kernel's own copy beside it (reading a gear back from STEP takes 20 s, the copy 0.1 s)"""
    from build123d import Shape
    from OCP.BinTools import BinTools
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopoDS import TopoDS_Shape
    own = os.path.splitext(path)[0] + ".brep"
    if os.path.exists(own) and os.path.getmtime(own) >= os.path.getmtime(path):
        s = TopoDS_Shape()
        if BinTools.Read_s(s, own):
            return Shape.cast(s)
    r = STEPControl_Reader()
    r.ReadFile(path)
    r.TransferRoots()
    return Shape.cast(r.OneShape())


def _still(shape):
    """a shape with its placement worked into its geometry: with one left on it, the writer makes an assembly of one part"""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.TopLoc import TopLoc_Location
    at = shape.Location()
    return shape if at.IsIdentity() else BRepBuilderAPI_Transform(shape.Located(TopLoc_Location()), at.Transformation(), True).Shape()


def assembly(path, name, parts):
    """every part in its place, as one STEP file. parts: [(name, solid, 4 x 4 pose, row by row in one list)]; the same part twice is one part placed twice"""
    from build123d import Compound, Location, Solid
    from OCP.gp import gp_Trsf
    kids = []
    for n, solid, pose in parts:
        t = gp_Trsf()
        t.SetValues(*[float(x) for x in pose[:12]])
        for q in solid.solids():
            s = Solid(q.wrapped).moved(Location(t))
            s.label = n
            kids.append(s)
    return _write_step(Compound(children=kids, label=name), path, name)


def _write_step(shape, path, name):
    from build123d import export_step
    export_step(shape, path)
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        text = f.read()
    safe = name.encode("ascii", "replace").decode().replace("'", "''")
    head, sep, rest = text.partition("ENDSEC;")          # the header's own words: what it is and what wrote it, not "Open CASCADE Shape Model" by "Author"
    head = head.replace("'Open CASCADE Model'", f"'{safe}, millimetres'").replace("'Open CASCADE Shape Model'", f"'{safe}'").replace("('Author')", "('PHLASMA')")
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(head + sep + rest)
    return path


def cut_file(path, loops):
    """closed outlines at full size, in mm, as one DXF. loops: [(points, layer)]; holes on CUT_INNER, so a machine can cut them first.
    A point of three numbers carries the bulge of the edge after it, for a true arc"""
    import ezdxf
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    doc.layers.add("CUT_INNER", color=5), doc.layers.add("CUT_OUTER", color=1)
    for pts, layer in sorted(loops, key=lambda q: q[1]):
        doc.modelspace().add_lwpolyline([(*map(float, p), 0.0)[:3] for p in pts], format="xyb", close=True, dxfattribs={"layer": layer})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc.saveas(path)
    return path


def hole_marks(path, solid, to, normal="z"):
    """a second file beside a plate's cutting file, for marking out: its outline with the holes on DRILL (a circle at the drill's size) and CENTRE (a cross to punch, or the
    line of a hole that runs in from an edge). The cutting file itself holds nothing but what is cut"""
    import ezdxf
    from .drawing import holes
    doc, k = ezdxf.readfile(path), "xyz".index(normal)
    i, j = [q for q in range(3) if q != k]
    doc.layers.add("DRILL", color=3), doc.layers.add("CENTRE", color=8)
    msp, n, seen = doc.modelspace(), 0, {}
    for h in holes(solid):
        if h["kind"] != "hole":
            continue
        x, y = h["at"][i], h["at"][j]
        if abs(h["axis"][k]) > 0.999:
            at = (round(x, 2), round(y, 2))
            seen[at] = min(seen.get(at, 1e9), h["d"])          # a counterbored hole is drilled at its smallest size
        else:
            u, v, half = h["axis"][i], h["axis"][j], h["len"] / 2 + 3
            msp.add_line((x - u * half, y - v * half), (x + u * half, y + v * half), dxfattribs={"layer": "CENTRE"})
            n += 1
    for (x, y), d in sorted(seen.items()):
        msp.add_circle((x, y), d / 2, dxfattribs={"layer": "DRILL"})
        c = max(1.5, d / 2 + 1)
        msp.add_line((x - c, y), (x + c, y), dxfattribs={"layer": "CENTRE"}), msp.add_line((x, y - c), (x, y + c), dxfattribs={"layer": "CENTRE"})
    doc.saveas(to)
    return n + len(seen)


# ---------------------------------------------------------------- one part
def threads(text):
    """({drawn diameter of a tapped hole: thread}, {outside diameter: thread}) that a part's own words name: "Tap the hole M6", "Thread both ends M4", "then tap Tr10x2\""""
    size_ = r"((?:M\d+(?:\.\d+)?|Tr\d+ ?x ?\d+))\b"
    text = str(text or "")
    tap, rod = (set(re.findall(r"\b" + w + r"\b[^.;]*?\b" + size_, text)) for w in ("[Tt]ap", "[Tt]hread"))
    holes_, rods = {}, {}
    for t in tap:
        if t[0] == "M":
            holes_.update({d: t for d in drills(float(t[1:]))})
        else:
            d, p = map(float, re.findall(r"\d+", t))
            holes_[d - p] = f"Tr{d:g} \u00d7 {p:g}"          # the nut's minor diameter is d - P (ISO 2904)
    for t in rod:
        n = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)]
        rods[n[0]] = t if t[0] == "M" else f"Tr{n[0]:g} \u00d7 {n[1]:g}"
    return holes_, rods


def part(out, name, solid, title, driving=(), info=None, gdt=None, draw=None, log=None, bought=False, **kw):
    """<name>.step, and <name>.svg and .dxf of `draw` (the solid itself when left out) -> (files, sheet report). A drawing that fails is reported, never hidden.
    finish="profile": an outline cut from plate whose edges may stay as cut, save the ones `fine` names.
    bought: the metal for it is already on the generator's own shopping list. data, rings: a gear's table and circles (drawing.sheet)"""
    from . import drawing as DR
    from .materials import MATERIALS
    files = {f"{name}_step": step(solid, os.path.join(out, name + ".step"), title)}
    svg, dxf = (os.path.join(out, name + x) for x in (".svg", ".dxf"))
    shape, mat, qty = draw if draw is not None else solid, kw.get("material"), int(kw.get("quantity") or 1)
    meta = {"part": title, "note": info, **{k: kw[k] for k in ("material", "thickness", "quantity") if kw.get(k) is not None}, "finish": kw.get("finish") or ("cut" if mat in MATERIALS or mat in DENSITY else None), "fine": kw.get("fine")}
    got = None
    try:
        got = None if bought or not mat else stock(shape, mat, kw.get("thickness"), turned=bool(kw.get("turned")))
        if got and got["shape"] == "round bar" and got.get("d"):
            meta["thickness"] = f"{got['d']:g} mm round bar"
        if got and got["shape"] == "plate" and _sold(kw["thickness"], mat) > float(kw["thickness"]) + 1e-6:
            meta["thickness"] = f"{_sold(kw['thickness'], mat):g} mm plate, milled"
        path = os.path.join(out, "made.json")
        made = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                made = json.load(f)
        made[name] = {"title": title, "material": mat, "quantity": qty, "kg": round(float(solid.volume) * 1e-9 * MATERIALS[mat]["rho"], 4) if mat in MATERIALS else None, "stock": got}
        meta["place"] = list(made).index(name) + 1          # its place in the set, for the drawing number
        with open(path, "w", encoding="utf-8") as f:
            json.dump(made, f, indent=1)
    except Exception as e:  # noqa: BLE001 - a shopping row is not worth a part
        if log:
            log("stock_failed", part=name, error=str(e)[:200])
    tapped, rods = threads(info)          # the part's own text names its threads; the holes that have their drill's size are those
    if kw.get("tapped"):          # a part that says it has one thread may draw that hole at the thread's own size
        m = str(kw["tapped"])
        tapped.update({d: m for d in drills(float(m[1:]))})
        tapped.setdefault(float(m[1:]), m)
    if kw.get("tapped") and gdt and gdt.get("holes"):          # the sheet names the thread, not the drill
        gdt = {**gdt, "holes": [{**h, "tapped": h.get("tapped", kw["tapped"])} for h in gdt["holes"]]}
    try:
        rep = DR.sheet(shape, title, svg, dxf, gdt=gdt, driving=[dict(x) for x in driving], meta=meta, tapped=tapped, threads=rods, data=kw.get("data"), rings=kw.get("rings"), picture=solid if draw is not None else None, notes=kw.get("notes"), zones=kw.get("zones"))
        files[f"{name}_drawing"] = svg
    except Exception as e:  # noqa: BLE001 - see above
        rep = {"error": str(e)[:200]}
        if log:
            log("drawing_failed", part=name, error=rep["error"])
    return files, rep
