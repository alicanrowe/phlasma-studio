"""What a finished run hands over: its files under the names and headings a person looks for, the shopping list as a spreadsheet, and the check report as a page.

Each file gets `group`: "cut" (goes straight to a laser, waterjet, router or knife), "send" (what a machine shop asks for), "print" (to lay on
the table), "buy", "proof" (the check report) or "more" (the same again in other formats, and the record for a computer), with a plain `label`, `about` in one sentence and the name to save it under."""
import os
import re

from . import catalog, units
from .runs import _obj, _read

GROUPS = ["cut", "send", "print", "buy", "proof", "more"]
FOLDER = {"cut": "Cut it", "send": "Send to a shop", "print": "Print at home", "buy": "Buy", "proof": "Keep with it", "more": "More formats"}          # inside export.zip, numbered by `folders`
NAMES = {"xcar": "X carriage", "ycar": "Y carriage", "base": "Base plate", "nut": "Nut", "screw": "Screw", "frame": "Frame", "housing": "Bearing housing", "cap": "End cap", "tube": "Tube", "key": "Key", "pinion": "Pinion", "gear": "Gear", "shaft": "Shaft", "spring": "Spring", "pad": "Swivel pad"}
RANK = ["DXF pattern to cut", "DXF pattern, full size", "DXF cutting file", "DXF tooth outline", "G-code toolpath", "STEP solid", "STEP made parts in place", "PDF drawing", "PDF pattern to print", "PDF pattern for a copy shop", "CSV shopping list", "HTML check report", "STL mesh", "SVG drawing", "SVG pattern", "DXF drawing", "GLB 3D model"]
ONE = {  # files with a name of their own -> (part, group, label, about)
    "pattern.dxf": ("Pattern pieces", "cut", "DXF pattern to cut", "Every piece at full size, in mm, for a laser or knife cutter. Cut lines, stitch lines and marks are on layers of their own."),
    "pattern.svg": ("Pattern pieces", "more", "SVG pattern", "The same pieces at full size, black on white."),
    "garment.glb": ("Whole garment", "more", "GLB 3D model", "The draped shape, for a viewer or a render."),
    "assembly.step": ("Made parts, in place", "send", "STEP made parts in place", "Every part you make, named and in its place. Bought parts aren't in it."),
    "buy.csv": ("To buy", "buy", "CSV shopping list", "Everything to buy, with how many, what size and, for metal, what it weighs. Opens in a spreadsheet."),
    "sealed_record.json": ("Check data", "more", "JSON check data", "The same record for a computer to read, with a seal that shows if it was altered.")}
KIND = {  # ending -> (group, label, about)
    ".step": ("send", "STEP solid", "The part itself, in mm. What a machine shop or another CAD program asks for."), ".pdf": ("send", "PDF drawing", "Views, sizes and notes on one sheet. Send it with the solid."), ".nc": ("cut", "G-code toolpath", "For the machine it was made for. Read it through before running it."),
    ".stl": ("more", "STL mesh", "For a 3D printer."), ".svg": ("more", "SVG drawing", "The drawing again, for a web page or a vector program."), ".dxf": ("more", "DXF drawing", "The drawing again, to scale, for a CAD program. Not a cutting file."),
    ".glb": ("more", "GLB 3D model", "For a viewer or a render."), ".html": ("proof", "HTML check report", "Every check with its numbers, method and source, to print or read.")}


def folders(groups):
    """{group: folder in export.zip}, numbered from 1 over the groups this run has, so no number is missing"""
    groups = set(groups)
    have = [g for g in GROUPS if g in groups]
    return {g: FOLDER[g] if g == "more" else f"{i} {FOLDER[g]}" for i, g in enumerate(have, 1)}


def _nice(s):
    s = re.sub(r"[_-]+", " ", s).strip()
    return s[:1].upper() + s[1:]


def wooden(v):
    """is this part of solid wood?"""
    from ..request import timber
    return timber.solid({"material": next((i["value"] for i in v.get("inputs") or [] if i["key"] == "material"), None)})


def _lacks(v, part):
    """what a cutting file leaves out, in a sentence. A clamp's or a stage's outline holds no holes at all; a plate's holds every hole that goes straight through, and what it can't is a step of its own in the list of work"""
    if v.get("verb") in ("clamp", "stage"):
        return "The holes aren\u2019t in it: drill them from the drawing."
    if v.get("verb") != "make" or v.get("way") == "saw":          # a pattern marks every hole
        return ""
    got = [m for m in (re.match(r"(?:Drill|Bore) (?:(\d+) holes? |the )", str(t)) for t in v.get("todo") or [] if "right through, and tap" not in str(t)) if m]          # older lists say that of a hole the file does make
    n = sum(int(m[1] or 1) for m in got)
    if n and n == sum(int(m[1] or 1) for m in got if " the file marks" in m.string):
        return "One small hole is only marked with a cross: drill it after cutting." if n == 1 else f"{n} small holes are only marked with crosses: drill them after cutting."
    return "" if not n else "One hole isn\u2019t in it: drill it from the drawing." if n == 1 else f"{n} holes aren\u2019t in it: drill them from the drawing."


def files(v):
    """the view's files again, grouped, named and in the order to show. A version that fails has nothing to cut or send: its drawings stay, under "more\""""
    out, failed = [], v.get("status") == "failed" and v.get("verb") in catalog.CATALOG
    for f in v.get("files") or []:
        path, (stem, ext) = f["path"], os.path.splitext(f["name"])
        part = "Proof" if ext == ".html" else NAMES.get(stem, _nice(stem))
        group, label, about = KIND.get(ext, ("more", f.get("label") or _nice(stem), ""))
        if f["name"] in ONE:
            part, group, label, about = ONE[f["name"]]
            if f["name"] == "buy.csv" and v.get("verb") in ("vest", "skirt"):
                about = "Everything to buy, with how much and what size. Opens in a spreadsheet."
        elif f["name"] in ("pattern.pdf", "pattern-letter.pdf", "pattern-a4.pdf"):
            n, size = f.get("sheets"), {"letter": "US Letter"}.get(f.get("paper"), f.get("paper") or "A4")
            part, group, label, about = "Pattern pieces", "print", f"PDF pattern to print at home, {n} {size} sheets" if n else "PDF pattern to print at home", f"Full size on {size} paper, to tape together. Print at 100%, then measure the square on the first sheet."
            if v.get("verb") == "make":
                part, about = v.get("title") or "Part", f"The outline at full size on {size} paper, to tape together and stick on the board. Print at 100%, then measure the square on the first sheet."
        elif f["name"] == "pattern-large.pdf":
            n = f.get("sheets") or 1
            part, group, label, about = "Pattern pieces", "print", f"PDF pattern for a copy shop, {n} {'sheet' if n == 1 else 'sheets'}", f"Full size on {f.get('paper') or 'A0'}, nothing to tape. Ask for it at 100%, then measure the square on it."
        elif v.get("verb") == "make":
            part, now = (v.get("title") or "Part") if ext != ".html" else "Proof", next((i["value"] for i in v.get("inputs") or [] if i["key"] == "process"), None)
            if ext == ".dxf" and not stem.endswith(".drawing"):
                if v.get("way") == "turn":          # an older run wrote one: a laser can't make a part that is turned from bar
                    continue
                group, label, about = "cut", "DXF cutting file", "The flat sheet before bending, at full size, in mm, for a laser or waterjet. The bend lines are on a layer of their own: don\u2019t cut them." if any(str(t).startswith("Bend ") for t in v.get("todo") or []) else "The outline at full size, in mm, to print and stick on the board as a pattern to saw along. Crosses and dashed lines show the holes." if v.get("way") == "saw" or wooden(v) else "The outline at full size, in mm, to print and stick on the plate, or for a waterjet." if v.get("way") == "mill" else "The outline at full size, in mm, for a laser, waterjet or router."
                label = "DXF pattern, full size" if v.get("way") == "saw" else label
            elif ext == ".stl" and now == "fdm":
                group, label, about = "print", "STL for a 3D printer", "The part itself, in mm. Open it in your printer\u2019s slicer."
        elif "/cut/" in path and ext == ".dxf":
            inner = path.split("/cut/")[1].split("/")
            part = NAMES.get(inner[0], _nice(inner[0])) if len(inner) > 1 else "Frame" if v["verb"] == "clamp" else v["title"]
            group, label, about = ("send", "DXF tooth outline", "The true teeth and hole at full size, in mm, for reference: have the teeth hobbed or wire cut.") if v["verb"] == "spur_gear" else ("cut", "DXF cutting file", "The outline at full size, in mm, for a laser, waterjet or router.")
        elif stem.endswith(".holes"):
            part = NAMES.get(stem[:-6], _nice(stem[:-6]))
            label, about = "DXF hole guide", "The outline with every drill size and centre line, for marking out. Not a cutting file."
        elif f["name"] == f"{v.get('verb')}.json":
            part, group, label, about = "Check data", "more", "JSON measurements and checks", "Every size measured on the finished garment, for a computer to read."
        if failed and group in ("cut", "send", "buy"):
            if ext != ".pdf":
                continue          # a part that fails its checks is there to be looked at, not to be made
            group, about = "more", "Views and sizes, to look at. It fails a check, so don't make it from this."
        what = re.sub(r", \d+ sheets?.*", "", re.sub(r" at home(?:, \d+ (.+) sheets)?", lambda m: f" {m[1]}" if m[1] else "", label.split(" ", 1)[-1]))
        lacks = _lacks(v, part) if group == "cut" else ""
        out.append({**f, **({"lacks": lacks} if lacks else {}), "part": part, "group": group, "label": label, "about": about, "save_as": re.sub(r"\W+", "-", (f"{part} " if part not in ("Proof", "Check data", "To buy", "Pattern pieces", "Made parts, in place") else "") + what).lower() + ext})          # the ending says the format
    order = {p: i for i, p in enumerate(dict.fromkeys([*(NAMES.get(p["id"], p["name"]) for p in v.get("parts") or []), *(f["part"] for f in out)]))}
    first = {"PDF drawing": -1} if v.get("way") == "turn" else {}          # whoever stands at a lathe reads the drawing; the solid is for the program
    rank = lambda f: first.get(f["label"]) or next((i for i, r in enumerate(RANK) if f["label"].startswith(r)), 99)
    return sorted(out, key=lambda f: (GROUPS.index(f["group"]), f["part"] in ("Made parts, in place", "Proof", "Check data", "To buy"), order[f["part"]], rank(f)))


def _plain(t):
    """"1 1/4" as 1.25: a file's name can't hold a slash"""
    return f"{sum(float(a) / float(b or 1) for a, b in re.findall(r'([0-9.]+)(?:/([0-9]+))?', t)):.6g}"


def zip_name(v, info):
    """what the folder with everything is called on someone's disk: the part, its sizes as they were asked for, and the version after the first"""
    said = [x.strip() for x in (info.get("summary") or "").split(", ") if re.search(r"\d", x)]
    sizes = [m for m in (re.fullmatch(r"(?:length|width|depth|height|thickness) ([\d. /]+) (mm|cm|in)", x) for x in said) if m]
    if len(sizes) > 1 and len({m[2] for m in sizes}) == 1 and v.get("module") != "garment":
        what = " x ".join(sorted((_plain(m[1]) for m in sizes), key=float, reverse=True)) + f" {sizes[0][2]}"
    else:
        what = ", ".join(re.sub(r"(?:\d+ )?\d+/\d+(?= in)", lambda m: _plain(m[0]), x) for x in said[:2])
    n = info.get("version") or 1
    return re.sub(r"[/\\:*?\"<>|]", "-", ", ".join(x for x in (v.get("title") or _nice(str(v.get("verb"))), what, f"version {n}" if n > 1 else "") if x)) + ".zip"


def seen(path):
    """a DXF as an SVG on white paper, each layer's lines as they are, for the window; None when it is not one that can be drawn"""
    if not path.endswith(".dxf"):
        return None
    try:
        import ezdxf
        from ezdxf import path as EP
        doc = ezdxf.readfile(path)
        runs_ = []
        for e in doc.modelspace().query("LINE ARC CIRCLE LWPOLYLINE POLYLINE SPLINE ELLIPSE"):
            p = [(q.x, q.y) for q in EP.make_path(e).flattening(0.02)]
            if len(p) > 1:
                runs_.append((e.dxf.layer, p))
        if not runs_:
            return None
        xs, ys = [q[0] for _, p in runs_ for q in p], [q[1] for _, p in runs_ for q in p]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        big = max(x1 - x0, y1 - y0, 1e-6)
        m, by = 0.06 * big, {}
        for layer, p in runs_:
            thin = layer.upper().startswith(("CENTRE", "GUIDE", "SCORE", "BEND"))
            by.setdefault(thin, []).append("M" + " ".join(f"{x - x0 + m:.3f} {y1 - y + m:.3f}" for x, y in p))
        t = 0.0022 * big
        dash = f' stroke-dasharray="{6 * t:.2f} {3 * t:.2f}"'
        body = "".join(f'<path d="{" ".join(d)}" stroke-width="{t * (0.5 if thin else 1):.3f}"{dash if thin else ""}/>' for thin, d in by.items())
        w, h = x1 - x0 + 2 * m, y1 - y0 + 2 * m
        k = 1600 / max(w, h)
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w * k:.0f}" height="{h * k:.0f}" viewBox="0 0 {w:.3f} {h:.3f}"><rect width="100%" height="100%" fill="#fff"/><g fill="none" stroke="#111" stroke-linejoin="round" stroke-linecap="round">{body}</g></svg>'
    except Exception:  # noqa: BLE001 - a file that can't be drawn can still be saved
        return None


def to_buy(out, unit=None):
    """the rows of buy.json. A generator marks a figure of its own with "(ours)", which is for whoever reads the source, not for whoever goes shopping"""
    rows = [r for r in _read(os.path.join(out, "buy.json"), []) or [] if isinstance(r, dict) and r.get("name")]
    say = lambda k, w: units.work(w.replace(" (ours)", ""), unit, up=True) if k in ("spec", "note") else w.replace(" (ours)", "")
    return [{k: say(k, w) if isinstance(w, str) else w for k, w in r.items()} for r in rows]


def _table(rows, unit=None):
    """the shopping list as the text of a spreadsheet"""
    import csv
    import io
    heavy, f = any(r.get("kg") for r in rows), io.StringIO()
    pounds = units.system_of(unit) == "in"
    w = csv.writer(f)
    w.writerow(("What", "How many", "Size and type", *((f"Weight, {'lb' if pounds else 'kg'}",) if heavy else ()), "Note"))
    w.writerows([r["name"], r.get("qty", 1), r.get("spec", ""), *((f"{r['kg'] / units.SCALE['kg']['lb']:.3g}" if r.get("kg") and pounds else f"{r['kg']:g}" if r.get("kg") else "",) if heavy else ()), r.get("note", "")] for r in rows)
    return "\ufeff" + f.getvalue()          # the mark at the start makes Excel read \u00b2 and \u00d7 as they are


def asked_in(root):
    """the units a run was asked for in"""
    return units.of_run(_obj(os.path.join(root, "app.json")))


def own(root, path):
    """a file as its person reads it, made when it is asked for, or None for one that is handed over as it lies: the check report in today's words, and the shopping list in the units of the request"""
    if path.endswith("report.html"):
        return report(root)
    if path.endswith("buy.csv"):
        unit = asked_in(root)
        rows = to_buy(os.path.dirname(path), unit) if units.length_of(unit) != "mm" or units.system_of(unit) == "in" else None
        return _table(rows, unit) if rows else None
    return None


def packed(root, v):
    """every file of export.zip: [(name in it, file on disk)], so the window's count is the folder's own. A way of making it that was worked out goes in with the files it belongs to"""
    from . import howto
    got = [(f["group"], f["save_as"], f["path"]) for f in files(v)]
    more = [] if v.get("status") == "failed" else howto.files(root)
    if any(g == "cut" and n.endswith(".dxf") for g, n, _ in got):          # each outline once: the one worked out for "How to make it" is the same again
        more = [(n, p) for n, p in more if not n.endswith(".dxf")]
    where, out, used = folders({g for g, _, _ in got} | {"more"}), [], set()
    for folder, name, path in [*((where[g], n, p) for g, n, p in got), *(("How to make it", n, p) for n, p in more), (where["more"], "job.json", "app.json")]:
        name = f"{folder}/{name}"
        while name in used:
            name = f"{name.rpartition('/')[0]}/_{name.rpartition('/')[2]}"
        if os.path.isfile(os.path.join(root, *path.split("/"))):
            used.add(name)
            out.append((name, path))
    return out


def shopping(out):
    """a generator's buy.json [{name, qty, spec, note, kg?}] as buy.csv beside it; -> the rows"""
    rows = to_buy(out)
    path = os.path.join(out, "buy.csv")
    if rows and not os.path.exists(path):
        with open(path + ".part", "w", newline="", encoding="utf-8") as f:
            f.write(_table(rows))
        os.replace(path + ".part", path)
    return rows


# ---------------------------------------------------------------- the check report
def report(root):
    """the run's check report as one HTML page, from the same checks, names and numbers the window shows; None when there is nothing to report or it can't be made (the file the run wrote still stands)"""
    from ..assure import report as R
    from . import nearest, runs, view, words
    v = _obj(os.path.join(root, "view", "view.json"))
    if not v.get("checks"):
        return None
    try:
        v = view.working(words.dress(v, root), root)
        out = nearest.folder(root)
        rec = {**_obj(os.path.join(out, "seal", "sealed_record.json")), **unsealed(v)} if v.get("verb") == "make" else _obj(os.path.join(out, "verify", "seal", "sealed_record.json")) or unsealed(v)
        found = _read(os.path.join(out, "verify", "verify", "verification.json"), None)
        found = found if isinstance(found, list) else found.get("findings") if isinstance(found, dict) else None
        page = R.to_html(rec, found or None, run=out, rows=v["checks"], about=(v.get("title"), v.get("request")), shot=runs.thumb(root), lines=_text(os.path.join(root, "view", "lines.svg")), unchecked=v.get("unchecked"), uncovered=v.get("uncovered") or (v.get("record") or {}).get("limits"))
        bits = re.split(r"(<style.*?</style>|<script.*?</script>|<[^>]*>)", page, flags=re.S)          # an apostrophe is printed curly; what is inside a tag is left alone
        return "".join(x if k % 2 else R.readable(re.sub(r"(?<=[A-Za-z])(?:'|&#x27;|&#39;)(?=[a-z\s.,;:)]|$)", "\u2019", x)) for k, x in enumerate(bits))
    except (ImportError, KeyError, TypeError, ValueError, OSError, AttributeError) as e:
        import sys
        print(f"report of {os.path.basename(root)}: {e!r}", file=sys.stderr, flush=True)
        return None


def _measured(c):
    """how a garment's check was measured, and what it came to"""
    from .words import num, with_unit
    said, v, lim = str(c.get("method") or "").strip(), c.get("value"), c.get("limit")
    if not said or c.get("told") or not isinstance(v, (int, float)):
        return ""
    u = c.get("unit") or ""
    v, lim = with_unit(num(v, 3), u), with_unit(num(lim, 3), u) if isinstance(lim, (int, float)) else ""
    got = f"It is {v} from what was asked" if "asked" in c["name"] else f"Here it is {v}"
    return f"{said.rstrip('.')}. {got}" + (f", and {'at least' if str(c.get('op')).startswith('>') else 'at most'} {lim} is allowed." if lim else ".")


def unsealed(v):
    """a garment's checks in the shape of a record: the drape's own measurements, which nobody has sealed"""
    st = {"pass": "verified_simulated", "fail": "failed"}
    return {"design": {"name": v.get("verb"), "date": "", "revision": ""}, "status": v.get("status"), "limits_of_this_record": [v["note"]] if v.get("note") else [],
            "requirements": [{"id": c["id"], "text": c["name"], "status": st.get(c["status"], "unverified"), "method": _measured(c), "result": {k: c.get(k) for k in ("value", "limit", "op", "unit", "assumes")}} for c in v["checks"]]}


def _text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def eye(verb, size, low=False):
    """(towards the eye, up) for the line picture: the same side the window shows a part from (viewFor in static/js/view3d/viewer.js)"""
    import math
    flat = size[2] < 0.4 * max(size[:2])
    az, el = {"clamp": (-math.pi / 2 - 0.5, 0.2), "stage": (-2.15, 0.48), "make": (-0.98, -0.34 if low else 0.72 if flat else 0.36)}.get(verb, (-2.0, 0.75 if flat else 0.32))
    a, b, c = math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el)
    return ((a, c, -b), (0, 1, 0)) if verb == "clamp" else ((a, b, c), (0, 0, 1))


def lines(specs, verb, low=False):
    """everything the window shows solid, bought parts and fittings too, where it stands, as one line drawing"""
    import numpy as np
    from ..cad import sheet as S
    M = []
    for p in specs:
        if p.get("context"):
            continue
        if isinstance(p["solid"], tuple):
            v, f = np.asarray(p["solid"][0], float), np.asarray(p["solid"][1])
        else:
            v, f = p["solid"].tessellate(0.05, 0.12)
            v, f = np.array([[q.X, q.Y, q.Z] for q in v]), np.array(f)
        T = np.array(p["pose"], float).reshape(4, 4)
        M.append((v @ T[:3, :3].T + T[:3, 3], f, bool(p.get("thread")) or "thread" in p["id"]))
    P = np.vstack([v for v, _, _ in M])
    return S.picture(M, *eye(verb, P.max(0) - P.min(0), low))


def deliver(root, specs, title, out, verb="make", low=False):
    """after a view's parts are placed: out/assembly.step, and view/lines.svg for the printed report"""
    from ..cad import deliver as DL
    made = []
    for p in specs:
        if p.get("step") and not p.get("shown"):
            solid = p["solid"] if not isinstance(p["solid"], tuple) else DL.read_step(os.path.join(out, p["step"]))          # a mesh stands in for it in the window: the file is the part
            made.append((NAMES.get(os.path.splitext(p["step"])[0], p["name"].split(",")[0]), solid, p["pose"]))
    if not made:
        return
    if len(made) > 1:
        DL.assembly(os.path.join(out, "assembly.step"), title, made)
    with open(os.path.join(root, "view", "lines.svg"), "w", encoding="utf-8") as f:
        f.write(lines(specs, verb, low))
