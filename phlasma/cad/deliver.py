"""What a generator hands over besides the checked part: the STEP file and drawing of everything it asks someone to make, `buy.json` for what they order and
`todo.json` for the work the files do not do for them. Nothing here is checked; a size that is, has its row in the verify manifest.

buy.json   [{"name", "qty", "spec", "note"}]
todo.json  ["Do this.", ...]
driving    [{"label", "value", "from": [x, y, z], "to": [x, y, z], "unit", "side"}]: the sizes that make the part, in its own frame, for the drawing (drawing.sheet)"""
import inspect
import json
import os

CLEARANCE = {3: 3.4, 4: 4.5, 5: 5.5, 6: 6.6, 8: 9.0, 10: 11.0, 12: 13.5, 16: 17.5, 20: 22.0, 24: 26.0}      # ISO 273, medium series: hole for a screw of this size


def clearance(d):
    """hole diameter for a screw to pass through (ISO 273 medium); between the listed sizes, a tenth over, which is never tighter than the series"""
    return CLEARANCE.get(d, round(1.1 * d + 0.3, 1))


def item(name, qty, spec, note=""):
    return {"name": name, "qty": int(qty), "spec": spec, "note": note}


def size(label, value, a, b, side="", unit="mm"):
    return {"label": label, "value": round(float(value), 3), "from": [float(x) for x in a], "to": [float(x) for x in b], "unit": unit, "side": side}


def lists(out, buy, todo):
    """write both lists -> {"buy": path, "todo": path}"""
    files = {}
    for k, v in (("buy", buy), ("todo", todo)):
        files[k] = os.path.join(out, k + ".json")
        with open(files[k], "w") as f:
            json.dump(v, f, indent=1)
    return files


def part(out, name, solid, title, driving=(), info=None, gdt=None, draw=None, log=None, **kw):
    """<name>.step, and <name>.svg and .dxf of `draw` (the solid itself when left out) -> (files, sheet report). A drawing that fails is reported, never hidden."""
    from build123d import export_step
    from . import drawing as DR
    files = {f"{name}_step": os.path.join(out, name + ".step")}
    export_step(solid, files[f"{name}_step"])
    svg, dxf = (os.path.join(out, name + x) for x in (".svg", ".dxf"))
    known = inspect.signature(DR.sheet).parameters
    more = {k: v for k, v in {"driving": [dict(x) for x in driving], **kw}.items() if k in known}
    try:
        rep = DR.sheet(draw if draw is not None else solid, title, svg, dxf, info=info, gdt=gdt, **more)
        files[f"{name}_drawing"] = svg
    except Exception as e:  # noqa: BLE001 - see above
        rep = {"error": str(e)[:200]}
        if log:
            log("drawing_failed", part=name, error=rep["error"])
    return files, rep
