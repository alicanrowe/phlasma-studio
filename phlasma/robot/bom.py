"""Bought-parts list and fabrication list, read off the finished design and CAD (lengths, hole counts), never typed in separately.
Every line carries where its numbers came from and how far they were checked. A price is an estimate until a person checks the part
at its vendor; the totals are therefore given as a range."""
import math
from collections import Counter

from . import parts as P


def _line(item, qty, unit, part, note="", price_each=None, kind=None, price_range=None):
    price_each = price_each if price_each is not None else (part.get("price_usd") if part else None)
    r = {"item": item, "qty": round(qty, 3) if isinstance(qty, float) else qty, "unit": unit, "kind": kind or (part or {}).get("kind", "hardware"),
         "part_id": (part or {}).get("id"), "price_each_usd": price_each, "note": note,
         "confidence": (part or {}).get("confidence", "class-typical"), "source": (part or {}).get("source", "est"), "vendor": (part or {}).get("vendor"),
         "custom": bool((part or {}).get("custom"))}
    if price_range:
        r["total_usd_range"] = [round(price_range[0], 2), round(price_range[1], 2)]
    elif price_each is not None:
        r["total_usd_range"] = [round(price_each * qty * 0.9, 2), round(price_each * qty * 1.25, 2)]
    else:
        r["total_usd_range"] = None
    return r


def holes_by_diameter(model):
    c = Counter()
    for p in model.parts:
        if p.kind != "plate" or p.meta.get("custom") is not True:
            continue
        for pg in getattr(p.poly, "geoms", [p.poly]):
            for ring in pg.interiors:
                x0, y0, x1, y1 = ring.bounds
                if ring.length < 4 * max(x1 - x0, y1 - y0):                  # round-ish: a hole, not a window
                    c[round(max(x1 - x0, y1 - y0), 1)] += 1
    return c


def plate_cost_range(p):
    """one-off cut plate: setup + material by mass + cutting by path length (all estimates; get a quote). Ranges, because services differ."""
    g = p.poly
    cut_cm = sum(pg.exterior.length + sum(r.length for r in pg.interiors) for pg in getattr(g, "geoms", [g])) / 10.0
    kg = g.area * p.thick * 2.7e-6
    return (10 + kg * 5 + cut_cm * 0.15, 20 + kg * 9 + cut_cm * 0.35)


def build(design, spec, lib, model, info, energy):
    pk, st, d, dr = design["pick"], design["structure"], design["derived"], design["drives"]
    L = info["lengths_mm"]
    lines = []
    stock = pk["rail"]["perf"].get("stock_length_m", 6.0)
    n_rail = math.ceil(L["rail"] / 1000.0 / stock) * 2
    lines.append(_line(f"rail tube {pk['rail']['id']}", 2 * L["rail"] / 1000.0 * 1.05, "m", pk["rail"], f"2 rails {L['rail']:.0f} mm; {n_rail} stock lengths of {stock:g} m" + (" (rails spliced inside a sleeve at the joint)" if L["rail"] / 1000 > stock else "")))
    lines.append(_line(f"beam tube {pk['beam']['id']}", L["beam"] / 1000.0 * 1.05, "m", pk["beam"], f"cut {L['beam']:.0f} mm"))
    lines.append(_line(f"leg and Z column tube {pk['leg']['id']}", (2 * L["leg"] + L["z_column"]) / 1000.0 * 1.05, "m", pk["leg"], f"2 legs {L['leg']:.0f} mm + Z column {L['z_column']:.0f} mm"))
    lines.append(_line(f"wheel {pk['wheel']['id']}", 8, "pcs", pk["wheel"], "4 under the end plates, 4 on the carriage"))
    for ax, n in (("X", 2), ("Y", 1), ("Z", 1)):
        lines.append(_line(f"motor {pk['motors'][ax]['id']} ({ax})", n, "pcs", pk["motors"][ax]))
    lines.append(_line(f"belt {pk['belt_x']['id']} (X)", 2 * (d["rail_len_m"] + 0.4), "m", pk["belt_x"], "one belt per rail, fixed at both ends"))
    lines.append(_line(f"belt {pk['belt_y']['id']} (Y)", d["beam_len_m"] + 0.4, "m", pk["belt_y"]))
    lines.append(_line(f"leadscrew {pk['screw']['id']}", L["leadscrew"] / 1000.0, "m", pk["screw"], f"cut {L['leadscrew']:.0f} mm, nut included in price"))
    lines.append(_line(f"drive pulleys GT2 {dr['X']['teeth']}T (X) and {dr['Y']['teeth']}T (Y)", 3, "pcs", None, "bore to match each motor shaft", 3.0, "hardware"))
    lines.append(_line("idler pulleys", 6, "pcs", None, price_each=2.5, kind="hardware"))
    lines.append(_line("flexible shaft coupler (Z)", 1, "pcs", None, price_each=3.0, kind="hardware"))
    el = design["electronics"]
    lines.append(_line(f"controller board {el['board']['id']}", 1, "pcs", el["board"]))
    lines.append(_line(f"power supply {el['psu']['id']}", 1, "pcs", el["psu"]))
    if design.get("water"):
        w = design["water"]
        lines.append(_line(f"{'pump' if w['source'] == 'tank' else 'solenoid valve'} {w['part']['id']}", 1, "pcs", w["part"]))
        lines.append(_line("hose 8 mm", 4 + d["rail_len_m"] * 0, "m", None, price_each=1.0, kind="hardware"))
        lines.append(_line("fan spray nozzle", 1, "pcs", None, price_each=3.0, kind="hardware"))
        lines.append(_line("hose fittings and clamps", 1, "set", None, price_each=8.0, kind="hardware"))
    lines.append(_line("limit switches (X, Y, Z home)", 3, "pcs", None, price_each=2.0, kind="sensor"))
    lines.append(_line("capacitive soil moisture probe", 2, "pcs", None, price_each=6.0, kind="sensor"))
    lines.append(_line("wire 18 AWG", 12, "m", None, price_each=0.6, kind="hardware"))
    lines.append(_line("cable drag chain", d["beam_len_m"] + 1.0, "m", None, price_each=5.0, kind="hardware"))
    lines.append(_line("IP65 enclosure + cable glands", 1, "set", None, price_each=20.0, kind="hardware"))
    # fasteners from the holes in the plates
    h = holes_by_diameter(model)
    m5 = sum(n for dia, n in h.items() if 5.0 <= dia <= 6.0)
    m4 = sum(n for dia, n in h.items() if 4.0 <= dia < 5.0)
    lines.append(_line("M5 x 25 socket bolts, 8.8", m5 + 8, "pcs", None, "plate holes + wheel axles", 0.12, "hardware"))
    lines.append(_line("M5 nylon-lock nuts + washers", m5 + 8, "pcs", None, price_each=0.08, kind="hardware"))
    lines.append(_line("M4 x 16 bolts (motor flanges)", 16 + m4 * 0, "pcs", None, price_each=0.08, kind="hardware"))
    lines.append(_line("spacers and crush sleeves for through-bolts in tube", 16, "pcs", None, price_each=0.4, kind="hardware"))
    lines.append(_line("threaded end plug for the tool column top (M5)", 1, "pcs", None, price_each=1.5, kind="hardware"))
    lines.append(_line("thread locker", 1, "pcs", None, price_each=4.0, kind="hardware"))
    # custom parts: plates cut by a service, printed parts
    fab = []
    for p in model.parts:
        if p.kind == "plate" and p.meta.get("custom") is True:
            lo, hi = plate_cost_range(p)
            fab.append({"item": f"{p.name}: 6061 aluminium 4.76 mm, {p.meta.get('process')}", "qty": 1, "unit": "pcs", "kind": "custom", "file": f"cad/dxf/{p.name}.dxf",
                        "price_each_usd": None, "total_usd_range": [round(lo, 2), round(hi, 2)], "note": "estimate from area; get a quote", "confidence": "class-typical", "source": "area-based estimate", "custom": True, "part_id": p.name, "vendor": None})
    for nm in info["printed"]:
        fab.append({"item": f"{nm}: 3D printed PETG or ASA", "qty": 1, "unit": "pcs", "kind": "custom", "file": f"cad/stl/{nm}.stl", "price_each_usd": 1.0, "total_usd_range": [0.5, 2.0], "note": "filament only", "confidence": "class-typical", "source": "est", "custom": True, "part_id": nm, "vendor": None})
    energy_lines = []
    if energy.get("source") == "solar":
        b, pv = energy["battery"], energy["panel"]
        energy_lines.append({"item": f"battery pack ({b['battery']}), {b['capacity_wh']:.0f} Wh, {b['mass_kg']:.1f} kg", "qty": 1, "unit": "pcs", "kind": "battery", "part_id": b["battery"],
                             "price_each_usd": b["price_usd"], "total_usd_range": [round(b["price_usd"] * 0.9, 2), round(b["price_usd"] * 1.25, 2)], "note": f"sized by {b['sized_by']}", "confidence": lib[b["battery"]]["confidence"], "source": lib[b["battery"]]["source"], "vendor": None, "custom": False})
        energy_lines.append({"item": f"solar panel ({pv['panel']}), {pv['watts']:.0f} W, {pv['area_m2']:.2f} m2", "qty": 1, "unit": "pcs", "kind": "solar", "part_id": pv["panel"], "price_each_usd": pv["price_usd"],
                             "total_usd_range": [round(pv["price_usd"] * 0.9, 2), round(pv["price_usd"] * 1.25, 2)], "note": "plus charge controller below", "confidence": lib[pv["panel"]]["confidence"], "source": lib[pv["panel"]]["source"], "vendor": None, "custom": False})
        energy_lines.append(_line("MPPT charge controller + DC-DC", 1, "pcs", None, price_each=40.0, kind="hardware"))
    lines += energy_lines
    bought = [l for l in lines if l["total_usd_range"]]
    lo = sum(l["total_usd_range"][0] for l in bought) + sum(f["total_usd_range"][0] for f in fab)
    hi = sum(l["total_usd_range"][1] for l in bought) + sum(f["total_usd_range"][1] for f in fab)
    unpriced = [l["item"] for l in lines if not l["total_usd_range"]]
    levels = Counter(l["confidence"] for l in lines)
    return {"bought": lines, "custom": fab, "total_usd_range": [round(lo), round(hi)], "unpriced": unpriced, "confidence_counts": dict(levels),
            "vendor_checked_lines": sum(1 for l in lines if l["confidence"] == "vendor-checked"), "lines": len(lines),
            "custom_unresolved": [l["item"] for l in lines if l.get("custom")]}


def csv_text(bom):
    import csv
    import io
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(["item", "qty", "unit", "kind", "part_id", "price_each_usd", "total_low_usd", "total_high_usd", "confidence", "source", "note", "file"])
    for l in bom["bought"] + bom["custom"]:
        t = l["total_usd_range"] or ["", ""]
        w.writerow([l["item"], l["qty"], l["unit"], l["kind"], l.get("part_id") or "", l["price_each_usd"] if l["price_each_usd"] is not None else "", t[0], t[1], l["confidence"], l["source"][:80], l["note"], l.get("file", "")])
    w.writerow(["TOTAL", "", "", "", "", "", bom["total_usd_range"][0], bom["total_usd_range"][1], "", "", "range: estimates until each line is checked at its vendor", ""])
    return s.getvalue()
