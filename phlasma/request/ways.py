"""The one way a finished part is made. Chosen once, when its files are written, and kept in make.json as `way`: the word in the sentence, the stock on the shopping list, the steps, the note of the
drawing and "How to make it" all follow it. Nothing here changes the part or its checks.

{"way": "laser"|"bend"|"mill"|"turn"|"saw"|"bench"|"print", "process": the value of the sentence's own word, "word"?: what that word says where it isn't the usual one, "headline", "why": [sentence],
 "machine": {"name", "source"} or None, "also"?: "cnc3", "p3" or "turn" when a milling program, a laser file or a lathe program can be asked for}"""
import os
import tempfile

from ..cad import blank as BL, deliver as DL
from . import timber

VENDOR = "SendCutSend's published limits, read December 2026"
# The thickest metal a second cutting service takes on its lasers, mm, for sheet sold in whole millimetres, which SendCutSend doesn't keep: "Carbon steel < 25 mm, Stainless steel < 15 mm, Aluminum < 15 mm", the largest part
# 1.5 x 3 m. rapiddirect.com/services/laser-cutting (read 2 Jan 2027). A sheet has to be thinner than this
SECOND, SECOND_SOURCE, SECOND_MM = {"steel": 25.0, "stainless": 15.0, "aluminium": 15.0}, "RapidDirect's published limits for laser cutting, read 2 January 2027", (3000.0, 1500.0)
BAR = 6.0          # mm: thicker than this it is flat bar that is bent, not sheet (the limit of synth/angle.py)


def _metal(key):
    """"steel", "stainless" or "aluminium" for a metal the second service lists, else None"""
    from .matdb import GROUPS
    return next((k for k, word in (("aluminium", "aluminium"), ("stainless", "stainless"), ("steel", "steel")) if key in (GROUPS.get(word) or ())), None)


def carried(material, t, size=None):
    """who cuts a sheet of this metal this thick with a laser, as the source to name, or None: no list that was read has it. `size`: the outline's (long, short) in mm"""
    from ..cad.buildable import load_rules
    from ..cad.howto import SHOP
    from .run import stock_mm
    if any(abs(25.4 * s - t) <= 0.05 for s in load_rules()["sheet"]["stock_in"].get(SHOP.get(material, material), [])):
        return VENDOR
    m = _metal(material)
    if m is None or t >= SECOND[m] or size and (max(size) > SECOND_MM[0] or min(size) > SECOND_MM[1]):
        return None
    return SECOND_SOURCE if any(abs(s - t) <= 0.02 for s in stock_mm(material)[0]) else None


def sheet_of(solid, spec, q):
    """{"axis", "t", "holes"} when a metal or plastic part is one outline straight through a plate that is sold in just its thickness, with no more to do than drill: then it starts from that plate and not from a block"""
    from .run import stock_mm
    if timber.solid(spec) or timber.plywood(spec) or q["process"] in ("fdm", "sheet"):
        return None
    got = BL.of(solid)
    if got is None:
        return None
    row = stock_mm(spec.get("material"), spec.get("grid") == "in")[0] or stock_mm(spec.get("material"), True)[0]
    return got if any(abs(s - got["t"]) <= 0.02 for s in row) else None


def _rules(solid, axis, t, material):
    """what the cutting rules say against this outline, [] when nothing"""
    from ..cad import howto as H
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.dxf")
        BL.file(solid, axis, path, material)
        return H._shop({"material": material}, path, t, d, step=False)[0]


def _after(q, got):
    """", then drill 3 holes of 5.5 mm": what the cutting machine leaves, or "\""""
    from ..cad.howto import _mm
    later = BL.drilled(got, q.get("material"))
    if not later:
        return ""
    ds = sorted({round(h["d"], 2) for h in later})
    n = len(later)
    return f", then drill {f'the {n} holes' if len(ds) > 1 else f'{n} holes of {_mm(ds[0])} mm' if n > 1 else f'the {_mm(ds[0])} mm hole'}"


def choose(solid, spec, q, got):
    """`q`, `got`: the facts and the stock of workshop.py"""
    from ..cad.howto import P3_MM, _mm
    from .workshop import material
    key, asked = spec.get("material"), not any(isinstance(a, dict) and a.get("key") == "process" for a in spec.get("assumed") or [])
    name, mill = material(key), {"name": "Milling machine, by hand or computer controlled", "source": ""}
    out = lambda way, process, headline, why=(), machine=None, **k: {"way": way, "process": process, "headline": headline, "why": list(why), "machine": machine, **k}
    if q["process"] == "fdm":
        return out("print", "fdm", f"Print it in {name}.", machine={"name": "Filament printer", "source": ""})
    if q["process"] == "sheet" and not q["flat"]:
        t = q["t"] or 0.0
        who = carried(key, t)
        bar = t > BAR + 1e-6
        return out("bend", "sheet", f"Cut it flat from {_mm(t)} mm {name}{' flat bar' if bar else ' sheet'}, then bend it.", ["Every hole is made before the bend."],
                   {"name": "Metal-cutting laser at a cutting service, and a press brake", "source": who} if who else {"name": "Saw and drill, and a press brake", "source": ""}, **({"word": "bent from flat bar"} if bar else {}))
    if timber.solid(spec) and q["process"] != "laser":
        return out("saw", "cnc", "Saw it from a board" + (", then drill the holes." if q["stacks"] else ".")) if q["sawn"] else out("bench", "cnc", "Saw the outline from a board, then cut the rest with a router and a chisel.")
    if timber.plywood(spec) and q["sawn"] and q["process"] == "cnc":
        return out("saw", "cnc", "Saw it from plywood" + (", then drill the holes." if q["stacks"] else "."))
    if q["round"]:
        return out("turn", "cnc", "Turn it on a lathe from round bar.", machine={"name": "Lathe", "source": ""}, word="turned", also="turn")
    sheet = q.get("plate") or BL.of(solid) if q["flat"] or q.get("plate") else None
    if sheet and (q["process"] == "laser" or not asked):
        t, later = sheet["t"], _after(q, sheet)
        size = sorted((e for k, e in zip("xyz", q["ext"]) if k != sheet["axis"]), reverse=True)
        cut = f"Laser cut {'the outline' if later else 'it'} from {_mm(t)} mm {name}{later}."
        if key in P3_MM:
            if t <= P3_MM[key][1]:
                return out("laser", "laser", cut, machine={"name": "Laser cutter for plastic and plywood, such as the xTool P3", "source": "xTool's own claim of what the P3 cuts, read 2 January 2027"}, also="p3")
        else:
            who = carried(key, t, size)
            bad = _rules(solid, sheet["axis"], t, key) if who else []
            if who and not bad:
                return out("laser", "laser", cut, ["Every wall and every cut hole passes the cutting rules.", "A waterjet can cut the outline just as well."], {"name": "Metal-cutting laser at a cutting service", "source": who}, also="cnc3")
        if q["process"] == "laser" and asked:          # asked for, so it is said, with what stands against it
            return out("laser", "laser", cut, [f"No price list that was read has {_mm(t)} mm {name} for a laser. Ask a shop before you order, or ask for a thinner sheet."], {"name": "Laser or waterjet at a shop that stocks it", "source": ""})
    if sheet:
        t, later = sheet["t"], _after(q, sheet) if q.get("plate") or BL.drilled(sheet, key) else ""
        why = [] if asked and q["process"] == "cnc" or carried(key, t) else [f"No laser service read here lists {_mm(t)} mm of this metal. A waterjet can cut the outline too: ask a shop."] if _metal(key) else []
        return out("mill", "cnc", f"Saw it from {_mm(q['sold'] or t)} mm {name}{' plate' if _metal(key) else ''} and mill the outline{later}.", why, mill, also="cnc3")
    return out("mill", "cnc", f"Mill it from {'a block of ' if got.get('shape') == 'block' else ''}{name}.", machine=mill, also="cnc3")
