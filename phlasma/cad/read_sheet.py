"""Read an engineering drawing (PNG, JPG or a PDF page) without misreading it: large clean crops to read from, and a check of what was read against what is drawn.

job: {"image": "sheet.png"}                              first run: crops, cards and everything found in the pixels. Nothing has been read yet, and the run says so
     {"image": ..., "dimensions": [...], "measure": [...]}  second run: your readings checked against the drawing itself
Optional: "page" (PDF, from 1), "dpi" (PDF, 300), "views": {"A": [x0, y0, x1, y1], ...} (px; replaces the automatic split), "ignore": {"s12": "why"} (a span that is not a dimension),
"sums": [{"total": id, "parts": [ids]}, {"equal": [ids]}] (what you know belongs together although no drawn line joins it: lengths in two views that make up a third, a size printed twice. They must add
up or agree within rounding; this is the one way to catch a wrong last digit across views), "tile_px" (width of the piece of sheet on one crop, 480).
"edges": [...], "general_notes": [...]: every radius and chamfer callout with how far it reaches, and every note in the margins and the title block. Formats: edge_notes.py. Until both are there, `edge callouts`
stands under not_checked and part_check will not pass the part.

"openings": [{"id": "window", "at": [x, y], "text": "THRU"}, ...]: a place on the sheet where one looks right through the part, called THRU or seen open in a pictorial view ("text" or "drawn" says which).
part_check then looks along that view through the part there: metal in the way fails.

A dimension is {"id", "value", "kind", and where it is}:
  kind       length | diameter | radius | angle
  value      as printed, best as a string: "36.20" says it is given to 0.01. mm (or whatever the sheet uses) or degrees
  where      "span": "s12" (from found.json and the cards), or "from": [x, y], "to": [x, y] = the two arrow tips in sheet pixels (the rulers on the crops; they are pulled to the nearest tip
             or crossing within 8 px). An angle needs a span on an arc, or from, to and "vertex". A radius or diameter on a leader: "at": [x, y] = the arrow tip on the circle, or "leader": "h7"
  optional   "exact": true (from, to are not pulled anywhere: for crowded places where the wrong tip is nearest), "view" (else the box it lies in), "nts": true (marked not to scale on the sheet: not compared), "note"
measure: [{"id", "span"} | {"id", "from", "to"} | {"id", "at"} ...] sizes the sheet does not state, worked out from the scale and always labelled as scaled.

What is checked, without any model: in each view all lengths must share one scale (found by consensus, so one wrong number cannot drag it); a reading that does not fit is named with what
it measures at that scale; readings that start and end on the same drawn lines must add up, within rounding; an angle must be the drawn angle; a radius or diameter must be that of a circle at
the arrow tip; a reading must lie on something drawn; every dimension span found must have been read (`spans_read`), or be listed in "ignore" with a reason.
What is not: this cannot tell 36.2 from 36.3 when that is less than a pixel (each reading says its `resolution`), it does not read text, it does not find every small arrowhead, and a sheet with
fewer than three readings in a view has no scale to check them by. The `not_checked` list says which readings that leaves open.
Needs scikit-image (BSD); PDF input needs pypdfium2 (Apache-2.0 / BSD)."""
import json
import math
import os
import re

import numpy as np

from phlasma.core.jobs import BadJob

KEYS = {"image", "page", "dpi", "views", "dimensions", "measure", "ignore", "sums", "tile_px", "edges", "general_notes", "openings", "name", "note"}
DIM = {"id", "value", "kind", "span", "from", "to", "vertex", "at", "leader", "view", "nts", "exact", "note", "count"}
KINDS = ("length", "diameter", "radius", "angle")
SNAP = 8.0


# ------------------------------------------------------------------------------------------------ the page
def load(path, page=1, dpi=300):
    """grey page, 0 (black) .. 255, as float"""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 200_000_000
    try:
        if path.lower().endswith(".pdf"):
            try:
                import pypdfium2
            except ImportError:
                raise BadJob("read_sheet: a PDF needs pypdfium2 (pip install pypdfium2); or hand in the page as PNG")
            pdf = pypdfium2.PdfDocument(path)
            if not 1 <= page <= len(pdf):
                raise BadJob(f"read_sheet: page {page} of a {len(pdf)} page PDF")
            im = pdf[page - 1].render(scale=dpi / 72).to_pil()
        else:
            im = Image.open(path)
            im.load()
    except BadJob:
        raise
    except Exception as e:
        raise BadJob(f"read_sheet: cannot read {path}: {str(e)[:120]}")
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    a = np.asarray(im.convert("L"), float)
    if min(a.shape) < 60:
        raise BadJob(f"read_sheet: the page is only {a.shape[1]} x {a.shape[0]} px")
    return a


def ink_of(a):
    """0 paper .. 1 black, for scans with an uneven or grey background too"""
    from scipy import ndimage as nd
    if np.median(a) > 250:
        return np.clip(1 - a / 255, 0, 1)
    small = nd.zoom(a, 1 / 8, order=1)
    bg = nd.zoom(nd.gaussian_filter(nd.percentile_filter(small, 85, 9), 3), np.array(a.shape) / np.array(small.shape), order=1)
    v = 1 - a / np.maximum(bg, 30)
    noise = 1.4826 * np.median(np.abs(v - np.median(v)))
    return np.clip((v - 3 * noise) / (1 - 3 * noise), 0, 1)


def stretch(ink):
    """every stroke brought to full black whatever its grey, soft edges kept"""
    from scipy import ndimage as nd
    top = nd.maximum_filter(ink, 7)
    top = np.maximum(nd.uniform_filter(top, 5), ink)
    gain = np.where(top > 0.06, 1 / np.maximum(top, 0.06), 0)
    return np.clip(ink * gain, 0, 1) ** 0.85


def frame(mask):
    """(x0, y0, x1, y1) inside the sheet's border, and the mask with border and title block taken off; the whole page when there is no border"""
    from scipy import ndimage as nd
    H, W = mask.shape
    lab, n = nd.label(mask, np.ones((3, 3)))
    box = [0, 0, W, H]
    out = mask.copy()
    for i, s in enumerate(nd.find_objects(lab)):
        h, w = s[0].stop - s[0].start, s[1].stop - s[1].start
        if h < 0.75 * H or w < 0.75 * W:
            continue
        m = lab[s] == i + 1
        rows, cols = np.nonzero(m.sum(1) > 0.9 * w)[0], np.nonzero(m.sum(0) > 0.9 * h)[0]
        if not (len(rows) and len(cols) and rows.min() < 0.15 * h and rows.max() > 0.85 * h and cols.min() < 0.15 * w and cols.max() > 0.85 * w):
            continue
        out[s] &= ~m
        y0, x0 = s[0].start, s[1].start
        box = [max(box[0], x0 + cols[cols < w / 2].max() + 1), max(box[1], y0 + rows[rows < h / 2].max() + 1), min(box[2], x0 + cols[cols > w / 2].min()), min(box[3], y0 + rows[rows > h / 2].min())]
        # inside the border: whatever sits in the cells of the title block is not a view
        inner = nd.label(~m)[0]
        big = np.bincount(inner[inner > 0]).argmax() if (inner > 0).any() else 0
        cell = (inner != big)
        out[s] &= ~cell
    keep = np.zeros_like(out)
    keep[box[1]:box[3], box[0]:box[2]] = True
    return [int(v) for v in box], out & keep


def split(mask, strokes):
    """boxes of what stands apart on the sheet, largest first; a box with hardly any straight stroke in it is called text"""
    from scipy import ndimage as nd
    H, W = mask.shape
    k = 8
    small = nd.maximum_filter(mask, k)[::k, ::k]
    g = max(1, round(0.011 * max(H, W) / k))
    lab, n = nd.label(nd.binary_dilation(small, np.ones((2 * g + 1, 2 * g + 1))))
    out = []
    for i, s in enumerate(nd.find_objects(lab)):
        m = (lab[s] == i + 1) & small[s]
        ys, xs = np.nonzero(m)
        if not len(ys):
            continue
        x0, y0, x1, y1 = (s[1].start + xs.min()) * k - k // 2, (s[0].start + ys.min()) * k - k // 2, (s[1].start + xs.max()) * k + k, (s[0].start + ys.max()) * k + k
        if max(x1 - x0, y1 - y0) < 0.02 * max(H, W):
            continue
        L = [f for f in strokes if np.hypot(*(f["b"] - f["a"])) > 40 and x0 <= (f["a"][0] + f["b"][0]) / 2 <= x1 and y0 <= (f["a"][1] + f["b"][1]) / 2 <= y1]
        out.append(([int(max(0, x0)), int(max(0, y0)), int(min(W, x1)), int(min(H, y1))], len(L)))
    out.sort(key=lambda b: -(b[0][2] - b[0][0]) * (b[0][3] - b[0][1]))
    return {f"V{i + 1}": {"box": b, "kind": "drawing" if n >= 4 else "text"} for i, (b, n) in enumerate(out)}


# ------------------------------------------------------------------------------------------------ pictures to read from
def _font(px):
    from PIL import ImageFont
    try:
        import matplotlib
        return ImageFont.truetype(os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf"), px)
    except Exception:
        return ImageFont.load_default()


def crop(pic, box, k, f, title=""):
    """a piece of the sheet k times enlarged, with rulers in sheet pixels along the top and the left side"""
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = box
    M = 46
    im = Image.new("RGB", (int((x1 - x0) * k) + M, int((y1 - y0) * k) + M), (255, 255, 255))
    im.paste(pic.crop(box).resize((int((x1 - x0) * k), int((y1 - y0) * k)), Image.LANCZOS).convert("RGB"), (M, M))
    d = ImageDraw.Draw(im)
    for axis, a, b in ((0, x0, x1), (1, y0, y1)):
        for v in range(math.ceil(a / 10) * 10, b, 10):
            p, big = M + (v - a + 0.5) * k, v % 50 == 0
            d.line([(p, M - (12 if big else 5)), (p, M)] if axis == 0 else [(M - (12 if big else 5), p), (M, p)], fill=(0, 90, 200), width=2 if big else 1)
            if big:
                d.text((p - 16, 14) if axis == 0 else (2, p - 8), str(v), fill=(0, 90, 200), font=f)
    d.text((2, 0), title, fill=(0, 90, 200), font=f)
    return im


def tiles(box, W, H, w, h, over=70):
    """overlapping pieces w x h that cover the box"""
    def cuts(a, b, n):
        m = max(1, math.ceil((b - a - over) / (n - over)))
        return [round(a + i * max(0, b - a - n) / max(1, m - 1)) for i in range(m)]
    x0, y0, x1, y1 = max(0, box[0] - 12), max(0, box[1] - 12), min(W, box[2] + 12), min(H, box[3] + 12)
    return [[x, y, min(x1, x + w), min(y1, y + h)] for y in cuts(y0, y1, h) for x in cuts(x0, x1, w)]


def cards(pic, items, out, f):
    """one small upright picture per dimension span or leader, many to a sheet"""
    from PIL import Image, ImageDraw
    W, H, files = 460, 170, []
    for n in range(0, len(items), 28):
        part = items[n:n + 28]
        S = Image.new("RGB", (W * 4, H * math.ceil(len(part) / 4)), (255, 255, 255))
        d = ImageDraw.Draw(S)
        for i, it in enumerate(part):
            hw, hh = it["half"]
            k = min((W - 8) / (2 * hw), (H - 26) / (2 * hh))
            r = int(math.hypot(hw, hh)) + 3
            c = it["centre"]
            x, y = int(round(c[0])), int(round(c[1]))
            q = pic.crop((x - r, y - r, x + r, y + r)).resize((int(2 * r * k),) * 2, Image.LANCZOS).rotate(it["turn"], Image.BICUBIC, fillcolor=255)
            m = q.width / 2
            q = q.crop((int(m - hw * k), int(m - hh * k), int(m + hw * k), int(m + hh * k)))
            X, Y = W * (i % 4), H * (i // 4)
            S.paste(q.convert("RGB"), (X + 4, Y + 22))
            d.rectangle([X, Y, X + W - 1, Y + H - 1], outline=(170, 190, 220))
            d.text((X + 6, Y + 2), f"{it['id']}  {it['text']}", fill=(0, 90, 200), font=f)
        files.append(os.path.join(out, f"cards_{len(files) + 1}.png"))
        S.save(files[-1])
    return files


def _upright(v):
    """the turn (degrees, anticlockwise) that lays direction v level with its text the right way up (drawings are read from below and from the right)"""
    a = math.degrees(math.atan2(v[1], v[0]))
    a = (a + 90) % 180 - 90
    return a if a < 80 else a - 180          # a line that runs (nearly) straight up is read from the right: its text runs upwards


# ------------------------------------------------------------------------------------------------ what was found, as plain numbers
def found(ink, job):
    from . import sheet_trace as T
    H, W = ink.shape
    box, body = frame(T.drawn(ink))
    from scipy import ndimage as nd
    r = T.trace(ink * nd.binary_dilation(body, np.ones((5, 5))))
    views = split(body, r["lines"])
    where = lambda p: view_of(views, p)
    sp, paired = [], set()
    for s in r["spans"]:
        L = [r["heads"][i]["len"] for i in s["heads"]]
        # a span whose heads touch nothing and are not alike is a coincidence of dark strokes
        touch = sum(r["heads"][i].get("touches") is not None for i in s["heads"])
        mid = (s["from"] + s["to"]) / 2
        if s["kind"] == "arc":
            a = (s["from"] + s["to"]) / 2 - s["centre"]
            mid = s["centre"] + s["r"] * (a / max(1e-9, np.hypot(*a))) * (1 if s["deg"] <= 180 else -1)
        if touch == 0 or views.get(where(mid), {}).get("kind") != "drawing":
            continue
        paired.update(s["heads"])
        sp.append({"kind": "length" if s["kind"] == "line" else "angle", "from": s["from"], "to": s["to"], "px": s["px"], "deg": s.get("deg"), "centre": s.get("centre"), "mid": mid, "view": where(mid),
                   "head_px": float(np.mean(L)), "inside": s["inside"], "touches": [r["heads"][i].get("touches") for i in s["heads"]], "on": r["heads"][s["heads"][0]]["on"]})
    sp.sort(key=lambda s: (round(s["mid"][1] / 20), s["mid"][0]))
    ld = []
    for i, h in enumerate(r["heads"]):
        if i in paired or h["on"][0] != "line" or h.get("touches") is None or views.get(where(h["tip"]), {}).get("kind") != "drawing":
            continue
        f = r["lines"][h["on"][1]]
        tail = max((f["a"], f["b"]), key=lambda e: np.hypot(*(e - h["tip"])))
        if np.hypot(*(tail - h["tip"])) > 2.2 * h["len"] and (tail - h["tip"]) @ h["dir"] < 0:
            ld.append({"tip": h["tip"], "tail": tail, "view": where(h["tip"]), "head_px": h["len"]})
    ld.sort(key=lambda s: (round(s["tip"][1] / 20), s["tip"][0]))
    spare = {}
    if job.get("views"):
        auto, views = views, {}
        for k, b in job["views"].items():
            if not (isinstance(b, list) and len(b) == 4 and b[0] < b[2] and b[1] < b[3]):
                raise BadJob(f"view {k}: a box is [x0, y0, x1, y1] in px")
            views[k] = {"box": [int(v) for v in b], "kind": "drawing"}
        for s in sp:                       # the names s1, h1 stay what they were on the automatic split
            s["view"] = view_of(views, s["mid"])
        for s in ld:
            s["view"] = view_of(views, s["tip"])
        # a part of the sheet that looks like a view and that the job's own list leaves out
        over = lambda a, b: max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
        size = lambda a: (a[2] - a[0]) * (a[3] - a[1])
        spare = {k: v["box"] for k, v in auto.items() if v["kind"] == "drawing" and not any(over(v["box"], w["box"]) > 0.3 * min(size(v["box"]), size(w["box"])) for w in views.values())}
    return {"spare": spare, "size": [W, H], "frame": box, "views": views, "trace": r, "spans": {f"s{i + 1}": s for i, s in enumerate(sp)}, "leaders": {f"h{i + 1}": s for i, s in enumerate(ld)}}


def view_of(views, p, slack=12):
    hit = [(v["kind"] != "drawing", (v["box"][2] - v["box"][0]) * (v["box"][3] - v["box"][1]), k) for k, v in views.items()
           if v["box"][0] - slack <= p[0] <= v["box"][2] + slack and v["box"][1] - slack <= p[1] <= v["box"][3] + slack]
    return min(hit)[2] if hit else None


# ------------------------------------------------------------------------------------------------ checking what was read
def number(v, what):
    """(value, half a unit of its last printed digit)"""
    s = str(v).strip().replace(",", ".")
    try:
        x = float(s)
    except ValueError:
        raise BadJob(f"{what}: value {v!r} is not a number; leave R, the diameter sign and units out")
    if not math.isfinite(x) or x <= 0:
        raise BadJob(f"{what}: value {v!r} must be above zero")
    d = len(s.split(".")[1]) if "." in s and "e" not in s.lower() else 0
    return x, 0.5 * 10 ** -d


def point(p, what):
    try:
        q = np.array([float(p[0]), float(p[1])])
        assert len(p) == 2 and np.isfinite(q).all()
        return q
    except (TypeError, ValueError, AssertionError, IndexError, KeyError):
        raise BadJob(f"{what}: a place is [x, y] in sheet pixels, got {p!r}")


def snap(p, F, tab, reach=SNAP):
    """(place, what it was pulled to, drawn strokes through it)"""
    H = F["trace"]["heads"]
    d = [np.hypot(*(h["tip"] - p)) for h in H]
    if d and min(d) < min(reach, 4.0):
        h = H[int(np.argmin(d))]
        return h["tip"], "arrow tip", h.get("touches")
    from .sheet_trace import crossings
    best = None
    for a in (0, 90, 45, 135):                          # the nearest stroke along each of four directions, then the nearest crossing of two strokes
        u = np.array([math.cos(math.radians(a)), math.sin(math.radians(a))])
        for t, w in crossings(p, u, *tab, SNAP, SNAP):
            q = p + t * u
            v = tab[0]["u"][w[1]] if w[0] == "line" else None
            for t2, w2 in crossings(q, v, *tab, SNAP, SNAP) if v is not None else []:
                e = q + t2 * v
                if np.hypot(*(e - p)) < reach and (best is None or np.hypot(*(e - p)) < np.hypot(*(best[0] - p))):
                    best = (e, "crossing", w if tab[0]["len"][w[1]] > 30 else w2)
    if d and min(d) < reach and (best is None or min(d) < np.hypot(*(best[0] - p))):
        h = H[int(np.argmin(d))]
        return h["tip"], "arrow tip", h.get("touches")
    return best or (p, "as given", None)


def consensus(L, V, tol):
    """px per unit that most readings agree on -> (scale, which agree)"""
    best = None
    for l, v in zip(L, V):
        k = l / v
        ok = np.abs(L - k * V) <= tol
        for _ in range(3):
            if not ok.any():
                break
            k = float((L[ok] * V[ok]).sum() / (V[ok] ** 2).sum())
            ok = np.abs(L - k * V) <= tol
        # spread counts as well as number: ten short lengths fit many scales, one long one does not
        s = (int(ok.sum()), float((V * ok).sum()))
        if ok.any() and (best is None or s > best[0]):
            best = (s, k, ok)
    return best[1], best[2]


def apart(G, ok, rest, ok2):
    """(0 | 1, px): an upright or level line with the readings of one scale on one side and those of the other on the other side, or None"""
    a = [R for R, o in zip(G, ok) if o]
    b = [R for R, o in zip([R for R, r in zip(G, rest) if r], ok2) if o]
    best = None
    for ax in (0, 1):
        span = lambda S: (min(min(R["a"][ax], R["b"][ax]) for R in S), max(max(R["a"][ax], R["b"][ax]) for R in S))
        (p, q), (r, t) = sorted((span(a), span(b)))
        if r > q and (best is None or r - q > best[0]):
            best = (r - q, ax, (q + r) / 2)
    return best[1:] if best else None


def longer(F, R, k, tol):
    """another arrow on the dimension's own straight line that would make the reading right: [x, y] or None"""
    u = (R["b"] - R["a"]) / max(1e-9, R["px"])
    for p, q in ((R["a"], R["b"]), (R["b"], R["a"])):
        for h in F["trace"]["heads"]:
            v = h["tip"] - p
            if abs(v[0] * u[1] - v[1] * u[0]) < 2.0 and abs(h["dir"] @ u) > 0.99 and np.hypot(*(h["tip"] - q)) > 3 and abs(np.hypot(*v) / k - R["len"]) <= tol:
                return [round(float(p[0]), 1), round(float(p[1]), 1)], [round(float(c), 1) for c in h["tip"]]
    return None


def check(F, dims, ignore, ink, job_views=(), sums=()):
    from .sheet_trace import tables
    tab = tables(F["trace"]["lines"], F["trace"]["arcs"])
    arcs, rows, used, ids = F["trace"]["arcs"], [], set(), set()
    for n, d in enumerate(dims):
        if not isinstance(d, dict):
            raise BadJob("dimensions: each one is an object")
        i = str(d.get("id", f"d{n + 1}"))
        odd = sorted(set(d) - DIM)
        if odd or i in ids:
            raise BadJob(f"dimension {i}: " + (f"unknown keys {odd}; known: {sorted(DIM)}" if odd else "this id is used twice"))
        ids.add(i)
        if d.get("kind", "length") not in KINDS:
            raise BadJob(f"dimension {i}: kind {d.get('kind')!r} is not one of {KINDS}")
        val, half = number(d.get("value"), f"dimension {i}")
        if "count" in d and (d.get("kind") != "diameter" or not isinstance(d["count"], int) or isinstance(d["count"], bool) or d["count"] < 1):
            raise BadJob(f"dimension {i}: 'count' is the 4 of \"4X\", for a diameter; a radius has its count in 'edges'")
        R = {"id": i, "value": val, "half": half, "kind": d.get("kind", "length"), "nts": bool(d.get("nts")), "count": d.get("count")}
        sp = F["spans"].get(d.get("span")) if "span" in d else None
        if "span" in d and sp is None:
            raise BadJob(f"dimension {i}: there is no span {d['span']!r}; spans found: s1 to s{len(F['spans'])}")
        if "leader" in d:
            if d["leader"] not in F["leaders"]:
                raise BadJob(f"dimension {i}: there is no leader {d['leader']!r}; leaders found: h1 to h{len(F['leaders'])}")
            d = {**d, "at": list(F["leaders"][d["leader"]]["tip"])}
        if sp is not None:
            used.add(d["span"])
            R.update(a=sp["from"], b=sp["to"], hold=["arrow tip"] * 2, lines=sp["touches"], deg=sp["deg"], place=sp["mid"], **({"vertex": sp["centre"]} if sp["kind"] == "angle" else {}))
        elif "from" in d and "to" in d:
            ends = [point(d[k], f"dimension {i} {k}") for k in ("from", "to")]
            if np.hypot(*(ends[1] - ends[0])) < 2:
                raise BadJob(f"dimension {i}: from and to are the same place")
            reach = min(SNAP, 0.35 * float(np.hypot(*(ends[1] - ends[0]))))           # never so far that both ends land on one tip
            (a, ha, la), (b, hb, lb) = ((p, "as given", None) if d.get("exact") else snap(p, F, tab, reach) for p in ends)
            R.update(a=a, b=b, hold=[ha, hb], lines=[la, lb], place=(a + b) / 2)
            for k, s in F["spans"].items():
                if min(np.hypot(*(s["from"] - a)) + np.hypot(*(s["to"] - b)), np.hypot(*(s["from"] - b)) + np.hypot(*(s["to"] - a))) < 6:
                    used.add(k)
                    R["deg"] = s["deg"]
            if "vertex" in d:
                v = snap(point(d["vertex"], f"dimension {i} vertex"), F, tab)[0]
                R["vertex"] = v
                x = [math.atan2(*(p - v)[::-1]) for p in (a, b)]
                R["deg"] = abs(math.degrees((x[1] - x[0] + math.pi) % (2 * math.pi) - math.pi))
                R["arm"] = min(np.hypot(*(a - v)), np.hypot(*(b - v)))
        elif "at" in d:
            p = point(d["at"], f"dimension {i} at")
            R.update(at=p, place=p)
            if R["kind"] not in ("radius", "diameter"):
                raise BadJob(f"dimension {i}: 'at' is for a radius or diameter on a leader; a {R['kind']} needs a span, or from and to")
        else:
            raise BadJob(f"dimension {i}: say where it is: span, or from and to, or at (or leader)")
        R["view"] = d.get("view") or view_of(F["views"], R["place"]) or "off the views"
        if d.get("view") and d["view"] not in F["views"]:
            raise BadJob(f"dimension {i}: there is no view {d['view']!r}; views: {sorted(F['views'])}")
        if "a" in R:
            R["px"] = float(np.hypot(*(R["b"] - R["a"])))
            # what the two ends are worth, in px: a tip on a drawn line, a bare tip, a crossing, or a place read off the rulers
            R["tol"] = 0.7 + sum({"arrow tip": 0.5 if t else 1.3, "crossing": 1.0, "as given": 3.5}[h] for h, t in zip(R["hold"], R["lines"]))
            R["alts"] = [[q for h in F["trace"]["heads"] if np.hypot(*(h["tip"] - p)) < 0.5 for q in h.get("others", [])] if not d.get("exact") else [] for p in (R["a"], R["b"])]
        rows.append(R)

    near = lambda p, r=4: ink[max(0, int(p[1]) - r):int(p[1]) + r + 1, max(0, int(p[0]) - r):int(p[0]) + r + 1]
    empty = [R["id"] for R in rows for p in ([R["a"], R["b"]] if "a" in R else [R["at"]]) if not near(p).size or near(p).max() < 0.06]
    checks = {"readings_on_something_drawn": {"pass": not empty, "nothing_there": sorted(set(empty))}}
    not_checked, readings, scales = [], {}, {}
    for R in rows:
        v = R.get("vertex")
        readings[R["id"]] = {"read": R["value"], "kind": R["kind"], "view": R["view"], "half": min(R["half"], 0.1 if R["kind"] == "angle" else 0.05), **({"nts": True} if R["nts"] else {}), **({"count": R["count"]} if R["count"] else {}),
                             **{k: [round(float(c), 2) for c in q] for k, q in (("a", R.get("a")), ("b", R.get("b")), ("at", R.get("at")), ("vertex", v)) if q is not None}}

    # one scale per view. Only lengths and diameters or radii drawn between two arrows say anything about it
    views = {}
    for R in rows:
        if R["kind"] != "angle" and "a" in R and not R["nts"]:
            R["len"] = R["value"] * (1.0 if R["kind"] != "radius" else 1.0)
            views.setdefault(R["view"], []).append(R)
    thin, split_, todo = [], {}, list(views.items())
    while todo:
        v, G = todo.pop(0)
        L, V, T = (np.array([R[k] for R in G]) for k in ("px", "len", "tol"))
        T = T + 0.003 * L
        k, ok = consensus(L, V, T)
        if ok.sum() >= 3 and ok.sum() > 0.5 * len(G):
            scales[v] = {"px_per_unit": k, "readings": len(G), "agree": int(ok.sum())}
            rest = ~ok
            if rest.sum() >= 3:
                k2, ok2 = consensus(L[rest], V[rest], T[rest])
                cut = apart(G, ok, rest, ok2) if ok2.sum() >= 3 and v not in job_views else None
                if cut:                        # two views taken for one, and a straight line between them: they are checked as two
                    del scales[v]
                    A, B = ([R for R in G if (R["place"][cut[0]] < cut[1]) == side] for side in (True, False))
                    for w, H in ((v + "a", A), (v + "b", B)):
                        for R in H:
                            R["view"] = readings[R["id"]]["view"] = w
                        split_[w] = {"of": v, "axis": cut[0], "at": cut[1], "first": w[-1] == "a"}
                        todo.append((w, H))
                    for R in rows:             # angles and leaders go with the side they lie on
                        if R["view"] == v:
                            R["view"] = readings[R["id"]]["view"] = v + ("a" if R["place"][cut[0]] < cut[1] else "b")
                    continue
                if ok2.sum() >= 3:
                    scales[v]["second_scale"] = {"px_per_unit": round(k2, 4), "ids": [R["id"] for R, r in zip(np.array(G, object)[rest], ok2) if r],
                                                 "why": "these agree among themselves on another scale: a detail or a second view inside this box. Give the boxes in 'views'"}
        else:
            thin.append((v, G, int(ok.sum())))
    unsettled = []
    for v, G, n in thin:
        # too few to settle a scale: they may still share another view's
        L, V, T = (np.array([R[k] for R in G]) for k in ("px", "len", "tol"))
        fit = [(w, s["px_per_unit"]) for w, s in scales.items() if "borrowed" not in s and (np.abs(L - s["px_per_unit"] * V) <= T + 0.003 * L).all() and (L / V).size and L.max() > 25]
        if fit:
            scales[v] = {"px_per_unit": fit[0][1], "readings": len(G), "agree": len(G), "borrowed": fit[0][0]}
        elif len(G) >= 3:
            unsettled.append({"view": v, "readings": {R["id"]: round(R["px"] / R["len"], 4) for R in G}, "why": f"no one scale fits more than {n} of {len(G)}: these are px per unit, reread the odd ones, or split the view"})
        else:
            not_checked.append({"check": f"scale of {v}", "why": f"only {len(G)} length(s) read there, and they do not fit another view's scale: {', '.join(R['id'] for R in G)} unchecked"})
    checks["one_scale_per_view"] = {"pass": not unsettled and not any("second_scale" in s for s in scales.values()), "unsettled": unsettled}

    wrong = []
    for R in rows:
        out, s = readings[R["id"]], scales.get(R["view"])
        if R["nts"]:
            not_checked.append({"check": R["id"], "why": "marked not to scale on the sheet"})
            continue
        if R["kind"] == "angle":
            if R.get("deg") is None:
                not_checked.append({"check": R["id"], "why": "no dimension arc found at this angle: give 'vertex'"})
                continue
            tol = 1.0 + R["half"] + math.degrees(sum({"arrow tip": 1.0}.get(h, 3.0) for h in R["hold"]) / max(20.0, R.get("arm", R["px"])))
            got = R["deg"]
            out.update(drawn_deg=round(got, 2), resolution=round(tol, 2))
            if min(abs(got - R["value"]), abs(360 - got - R["value"])) > tol:
                also = " (its supplement is as read: the arrows may sit on the other side)" if abs(180 - got - R["value"]) < tol else ""
                wrong.append({"id": R["id"], "read": R["value"], "drawn": round(got, 1), "say": f"{R['value']:g} degrees here is drawn as {got:.1f}{also}: reread"})
            continue
        if not s:
            if "at" in R:
                not_checked.append({"check": R["id"], "why": f"{R['view']} has no scale yet: a leader needs one"})
            continue
        k = s["px_per_unit"]
        if "a" in R:
            got = R["px"] / k
            tol = (R["tol"] + 0.003 * R["px"]) / k + R["half"]
            out.update(measures=round(got, 3), resolution=round(tol, 3))
            if abs(got - R["len"]) > tol:
                hint = ""
                for name, g in (("half: a radius read as a diameter, or the other way", got * 2), ("double: a diameter read as a radius, or the other way", got / 2), ("ten times out: the decimal point", got * 10), ("ten times out: the decimal point", got / 10)):
                    if abs(g - R["len"]) <= tol * g / got:
                        hint = f" ({name})"
                far = longer(F, R, k, tol)
                # an arrow between two lines a few pixels apart may have been put on the wrong one of them
                alt = [(a, b) for a in [R["a"]] + R["alts"][0] for b in [R["b"]] + R["alts"][1] if abs(np.hypot(*(b - a)) / k - R["len"]) <= 0.7 * tol]
                if alt:
                    moved = max(np.hypot(*(a - b)) for a, b in zip(alt[0], (R["a"], R["b"])))
                    out.update(measures=round(float(np.hypot(*(alt[0][1] - alt[0][0]))) / k, 3), took=f"the other of two drawn lines {moved:.1f} px apart at one arrow")
                    continue
                if far:
                    hint += f" (but it fits from {far[0]} to the arrow at {far[1]} on the same line: if that is the one meant, give from and to with exact)"
                wrong.append({"id": R["id"], "read": R["value"], "drawn": round(got, 2), "say": f"{R['value']:g} here measures {got:.4g} at this view's scale{hint}: reread"})
            elif R["kind"] in ("diameter", "radius"):
                c = (R["a"] + R["b"]) / 2 if R["kind"] == "diameter" else None
                r = R["px"] / 2 if R["kind"] == "diameter" else R["px"]
                hit = [q for q in arcs if abs(q["r"] - r) < 2 + 4 * q["sd"] and (min(np.hypot(*(q["c"] - p)) for p in ((c,) if c is not None else (R["a"], R["b"]))) < 3 + 4 * q["sd"])]
                out["circle"] = "found" if hit else "none found there (a section or side view shows none)"
            continue
        want = R["value"] / (2 if R["kind"] == "diameter" else 1) * k
        near_ = [(abs(np.hypot(*(R["at"] - q["c"])) - q["r"]), q) for q in arcs if abs(np.hypot(*(R["at"] - q["c"])) - q["r"]) < 4.5 and q["r"] > 2]
        if not near_:
            not_checked.append({"check": R["id"], "why": "no circle or arc found at the arrow tip"})
            continue
        tol_ = lambda q: 0.9 + 4 * q["sd"] + 0.004 * q["r"] + R["half"] * k
        fits = [q for _, q in near_ if abs(q["r"] - want) <= tol_(q)]
        g = min((abs(q["r"] - want), i) for i, (_, q) in enumerate(near_))[1]
        q = near_[g][1]
        f = 2 if R["kind"] == "diameter" else 1
        out.update(measures=round(f * q["r"] / k, 3), resolution=round(f * tol_(q) / k, 3), circle="found")
        if not fits:
            if q["cover"] < 40 or tol_(q) > 0.25 * q["r"]:
                not_checked.append({"check": R["id"], "why": f"the arc at the arrow tip is too short to size (it looks like {f * q['r'] / k:.3g})"})
            else:
                half = f * q["r"] / k
                hint = " (a diameter handed in as a radius, or the other way)" if min(abs(half * 2 - R["value"]), abs(half / 2 - R["value"])) < 0.06 * R["value"] else ""
                wrong.append({"id": R["id"], "read": R["value"], "drawn": round(half, 2), "say": f"{R['kind']} {R['value']:g}: the circle at the arrow tip measures {half:.4g}{hint}: reread, or the arrow belongs to another circle"})
    checks["readings_fit_the_drawing"] = {"pass": not wrong, "wrong": wrong}
    checks["sums_close"] = chains(rows, scales)
    told(rows, sums, checks["sums_close"])
    twice = look_again(rows, scales)
    if twice:
        not_checked.append({"check": "last digits", "why": "these measure the same and are printed differently; they may be two features, or one misread: " + "; ".join(twice[:12])})
    left = {k: s for k, s in F["spans"].items() if k not in used and k not in ignore}
    # arrows of two readings on one straight line: the piece between them is not a third dimension
    inner = {}
    for k, s in left.items():
        if s["kind"] != "length":
            continue
        u = (s["to"] - s["from"]) / max(1e-9, s["px"])
        own = [[R["id"] for R in rows if "a" in R and R["kind"] != "angle" and min(np.hypot(*(R["a"] - p)), np.hypot(*(R["b"] - p))) < 4 and max(abs((R[e] - p)[0] * u[1] - (R[e] - p)[1] * u[0]) for e in "ab") < 2.5]
               for p in (s["from"], s["to"])]
        if all(own) and len(set(own[0]) | set(own[1])) > 1:
            inner[k] = sorted(set(own[0]) | set(own[1]))
    left = {k: s for k, s in left.items() if k not in inner}
    say = {k: (f"{s['px'] / scales[s['view']]['px_per_unit']:.4g}" if s["kind"] == "length" and s["view"] in scales else f"{s['deg']:.1f} deg" if s["deg"] is not None else "?") for k, s in left.items()}
    checks["spans_read"] = {"pass": not left, "found": len(F["spans"]), "read": len(used), "ignored": len(set(ignore) & set(F["spans"])), "between_two_readings": inner, "not_read": {k: {"view": left[k]["view"], "measures_about": say[k]} for k in left}}
    for s in scales.values():
        s["px_per_unit"] = round(s["px_per_unit"], 5)
    F["split"] = split_
    return checks, not_checked, readings, scales, rows


def told(rows, sums, out):
    """the sums and repeats the reader stated: they must hold within the rounding of the printed digits"""
    by = {R["id"]: R for R in rows}
    for n, s in enumerate(sums):
        ids = ([s["total"]] + list(s["parts"]) if isinstance(s, dict) and set(s) == {"total", "parts"} and isinstance(s["parts"], list) else list(s["equal"]) if isinstance(s, dict) and set(s) == {"equal"} and isinstance(s["equal"], list) else None)
        if not ids or len(ids) < 2 or any(i not in by for i in ids):
            raise BadJob(f"sums: {{'total': id, 'parts': [ids]}} or {{'equal': [ids]}}, with ids of your dimensions; got {s!r}")
        out["loops"] += 1
        if "total" in s:
            off, room = by[ids[0]]["value"] - sum(by[i]["value"] for i in ids[1:]), sum(by[i]["half"] for i in ids)
            what = f"{ids[0]} = {by[ids[0]]['value']:g} but {' + '.join(ids[1:])} make {by[ids[0]]['value'] - off:.6g}"
        else:
            v = [by[i]["value"] for i in ids]
            h = {by[i]["half"] for i in ids}
            off, room = max(v) - min(v), 0.0 if len(h) == 1 else max(h)          # one size rounded to the same digit twice is the same number twice
            what = f"{', '.join(ids)} were said to be one size and read {sorted(set(v))}"
        if abs(off) > room + 1e-9:
            out["pass"] = False
            out["wrong"].append({"ids": ids, "off_by": round(abs(off), 4), "rounding_allows": round(room, 4), "say": what + ": reread these"})
        elif abs(off) > 1e-6:
            out["closes_only_by_rounding"].append({"ids": ids, "off_by": round(abs(off), 4)})


def look_again(rows, scales):
    """pairs that the pixels cannot tell apart but whose printed numbers differ by a few units of the last digit"""
    G, out = [R for R in rows if "a" in R and R["kind"] != "angle" and R["view"] in scales and not R["nts"]], []
    for i, R in enumerate(G):
        for Q in G[:i]:
            d = abs(R["value"] - Q["value"])
            k = [scales[q["view"]]["px_per_unit"] for q in (R, Q)]
            if R["kind"] == Q["kind"] and 1e-9 < d <= 12 * max(R["half"], Q["half"]) and d < 0.02 * R["value"] and abs(R["px"] / k[0] - Q["px"] / k[1]) * min(k) < 0.4 + 0.001 * R["px"]:
                out.append(f"{Q['id']} = {Q['value']:g} and {R['id']} = {R['value']:g}")
    return out


def chains(rows, scales):
    """lengths that share their drawn end lines make a graph: round every closed loop the printed values must cancel, within rounding. Finer than any pixel"""
    adj, bad, near, n = {}, [], [], 0
    for R in rows:
        if R["kind"] == "angle" or "a" not in R or R["nts"] or any(w is None or w[0] != "line" for w in R["lines"]) or R["lines"][0] == R["lines"][1]:
            continue
        v = R["b"] - R["a"]
        u = v / max(1e-9, np.hypot(*v))
        a = math.degrees(math.atan2(u[1], u[0])) % 180
        g = (R["view"], round(a) % 180)
        sgn = 1 if (u[0] > 0.02 or (abs(u[0]) <= 0.02 and u[1] > 0)) else -1
        e = (R["lines"][0], R["lines"][1], sgn * R["value"], R)
        adj.setdefault(g, []).append(e)
    for g, E in adj.items():
        pos = {}
        for start in {e[0] for e in E}:
            if start in pos:
                continue
            pos[start] = (0.0, [])
            stack = [start]
            while stack:
                q = stack.pop()
                for a, b, val, R in E:
                    for x, y, w in ((a, b, val), (b, a, -val)):
                        if x == q and y not in pos:
                            pos[y] = (pos[q][0] + w, pos[q][1] + [R])
                            stack.append(y)
        for a, b, val, R in E:
            path = [r for r in pos[a][1] + pos[b][1] if not (r in pos[a][1] and r in pos[b][1])] if a in pos and b in pos else []
            if not path or any(r is R for r in path):
                continue
            gap, room = pos[b][0] - pos[a][0] - val, R["half"] + sum(r["half"] for r in path)
            n += 1
            if abs(gap) > room * 1.0001 + 1e-9:
                apart = abs(gap) * (scales.get(g[0]) or {}).get("px_per_unit", 99)
                tip = f". Or two lines {apart:.1f} px apart were taken for one: look, then give from/to with exact" if apart < 4 else ""
                bad.append({"ids": [R["id"]] + [r["id"] for r in path], "view": g[0], "off_by": round(abs(gap), 4), "rounding_allows": round(room, 4),
                            "say": f"{R['id']} = {R['value']:g} but the others between the same lines make {abs(pos[b][0] - pos[a][0]):.6g}: reread these{tip}"})
            elif abs(gap) > 1e-6:
                near.append({"ids": [R["id"]] + [r["id"] for r in path], "off_by": round(abs(gap), 4)})
    return {"pass": not bad, "loops": n, "wrong": bad, "closes_only_by_rounding": near}


def scaled(F, items, scales, rows_of):
    """sizes the sheet does not state, from the scale of their view"""
    out = {}
    for R in rows_of:
        s = scales.get(R["view"])
        if R["kind"] == "angle":
            out[R["id"]] = {"deg": round(R["deg"], 2) if R.get("deg") is not None else None, "source": "measured off the sheet, NOT stated on it"}
            continue
        if not s:
            out[R["id"]] = {"value": None, "why": f"{R['view']} has no scale"}
            continue
        k = s["px_per_unit"]
        if "a" in R:
            d = np.abs(R["b"] - R["a"]) / k
            out[R["id"]] = {"value": round(R["px"] / k, 3), "level": round(float(d[0]), 3), "upright": round(float(d[1]), 3), "plus_minus": round((R["tol"] + 0.003 * R["px"]) / k, 3), "source": "scaled off the sheet, NOT stated on it"}
        else:
            c = sorted((abs(np.hypot(*(R["at"] - q["c"])) - q["r"]), i) for i, q in enumerate(F["trace"]["arcs"]))
            q = F["trace"]["arcs"][c[0][1]] if c and c[0][0] < 5 else None
            out[R["id"]] = {"value": None, "why": "no circle there"} if q is None else {"radius": round(q["r"] / k, 3), "centre_px": [round(float(v), 1) for v in q["c"]], "plus_minus": round((0.7 + 4 * q["sd"]) / k, 3), "source": "scaled off the sheet, NOT stated on it"}
    return out


def _plain(F, scales):
    """found.json"""
    P = lambda p: [round(float(v), 1) for v in p]
    unit = lambda v, px: {"scaled": round(px / scales[v]["px_per_unit"], 2)} if v in scales else {}
    at = lambda p: view_of(F["views"], p)
    T = F["trace"]
    return {"size_px": F["size"], "frame_px": F["frame"], "views": F["views"], "views_not_named": {k: b for k, b in F["spare"].items() if k not in F["said"]}, "scales": scales,
            "spans": {k: {"kind": s["kind"], "view": s["view"], "from": P(s["from"]), "to": P(s["to"]), **({"px": round(s["px"], 2), **unit(s["view"], s["px"])} if s["kind"] == "length" else {"deg": round(s["deg"], 2), "vertex": P(s["centre"])})} for k, s in F["spans"].items()},
            "leaders": {k: {"view": s["view"], "tip": P(s["tip"]), "tail": P(s["tail"])} for k, s in F["leaders"].items()},
            "circles": [{"view": at(q["c"] + q["r"] * np.array([math.cos(math.radians(q["a0"] + q["sweep"] / 2)), math.sin(math.radians(q["a0"] + q["sweep"] / 2))])), "centre": P(q["c"]), "r_px": round(q["r"], 2), "doubt_px": round(q["sd"], 2), "from_deg": round(q["a0"]), "sweep_deg": round(q["sweep"]),
                         **({"scaled_r": round(q["r"] / scales[at(q["c"])]["px_per_unit"], 2)} if at(q["c"]) in scales else {})} for q in sorted(T["arcs"], key=lambda q: -q["r"] * q["cover"]) if q["r"] * math.radians(q["cover"]) > 25],
            "lines": [{"view": at((l["a"] + l["b"]) / 2), "from": P(l["a"]), "to": P(l["b"])} for l in sorted(T["lines"], key=lambda l: -np.hypot(*(l["b"] - l["a"]))) if np.hypot(*(l["b"] - l["a"])) > 20]}


def openings(job, views):
    """{id: {"at", "view", "text" | "drawn"}}"""
    g, out = job.get("openings") or [], {}
    for n, q in enumerate(g if isinstance(g, list) else [None]):
        if not isinstance(q, dict) or set(q) - {"id", "at", "text", "drawn"} or not str(q.get("text") or q.get("drawn") or "").strip() or "at" not in q:
            raise BadJob("openings is a list of {'id', 'at': [x, y], 'text' (as printed, such as THRU) or 'drawn' (where it is seen open)}")
        i, p = str(q.get("id", f"o{n + 1}")), point(q["at"], f"opening {q.get('id', n + 1)}")
        if i in out:
            raise BadJob(f"opening {i}: this id is used twice")
        out[i] = {"at": [float(c) for c in p], "view": view_of(views, p), **{k: str(q[k]) for k in ("text", "drawn") if k in q}}
    return out


def read_sheet(job, out, log, **opts):
    """read a drawing (PNG, JPG, PDF page): large clean crops with pixel rulers, the dimension arrows, lines and circles found, and a check of your readings against them: one scale per view,
    sums that close, circles that fit, nothing left unread. Each misread number is named with what it measures; unstated sizes come from the scale, labelled so. Formats: read_sheet.py."""
    odd = sorted(k for k in job if not k.startswith("_") and k not in KEYS)
    if odd:
        raise BadJob(f"read_sheet: unknown keys {odd}; known: {sorted(KEYS)}")
    p = job.get("image")
    if not p or not isinstance(p, str):
        raise BadJob("read_sheet: job needs 'image': a PNG, JPG or PDF path")
    p = p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p)
    if not os.path.exists(p):
        raise BadJob(f"image not found: {p}")
    try:
        import skimage  # noqa: F401
    except ImportError:
        raise BadJob("read_sheet needs scikit-image: pip install scikit-image")
    from PIL import Image, ImageDraw
    from .sheet_evidence import sha
    hash_ = sha(p)
    ink = ink_of(load(p, int(job.get("page", 1)), float(job.get("dpi", 300))))
    F = found(ink, job)
    H, W = ink.shape
    dims, ignore = job.get("dimensions") or [], job.get("ignore") or {}
    if not isinstance(dims, list) or not isinstance(ignore, dict):
        raise BadJob("read_sheet: 'dimensions' is a list and 'ignore' an object {span: why}")
    ignore = {k.strip(): w for ks, w in ignore.items() for k in str(ks).split(",")}
    job = {**job, "ignore": ignore}
    F["said"] = {k for k in set(ignore) & set(F["spare"]) if re.search(r"title|table|notes?\b|logo|text|parts list|block|stamp|frame", str(ignore[k]), re.I)}
    gone = sorted(set(ignore) - set(F["spans"]) - set(F["leaders"]) - set(F["spare"]))
    if gone or any(not str(w).strip() for w in ignore.values()):
        raise BadJob(f"read_sheet: ignore names spans or leaders that do not exist: {gone}" if gone else "read_sheet: every ignored span or leader needs a reason")
    checks = {"sheet_found": {"pass": bool(F["views"]), "views": len(F["views"])}}
    not_checked = [{"check": "text", "why": "this verb does not read text: notes, symbols and tolerances are yours to read and are not checked"}]
    readings, scales, res, rows = {}, {}, {}, []
    if dims:
        c, n, readings, scales, rows = check(F, dims, ignore, ink, job.get("views") or {}, job.get("sums") or [])
        whole = {}
        for w, c_ in F["split"].items():            # the two halves of a view that was two
            p = whole.setdefault(c_["of"], F["views"].pop(c_["of"], None) or whole.get(c_["of"]))
            b = list(p["box"])
            b[(2 if c_["first"] else 0) + c_["axis"]] = int(c_["at"])
            F["views"][w] = {"box": b, "kind": p["kind"], "split": f"{c_['of']} held two scales"}
        for s in [*F["spans"].values(), *F["leaders"].values()] if F["split"] else []:
            s["view"] = view_of(F["views"], s.get("mid", s.get("tip")))
        checks.update(c)
        not_checked += n
    else:
        not_checked.insert(0, {"check": "readings", "why": "no dimensions handed in: nothing has been read or checked yet"})
    from .edge_notes import stated
    edges, edges_open, clash = stated(job, F, rows)
    if edges is not None:
        checks["edge_callouts_agree"] = {"pass": not clash, "callouts": len(edges), "wrong": clash}
    spare = {k: b for k, b in F["spare"].items() if k not in F["said"]}
    if spare:
        not_checked.append({"check": "views", "why": f"these parts of the sheet look like views and are not among the 'views' you named: {spare}. Name them, or put them in 'ignore' as a title block, table or notes"})
    if edges_open:
        not_checked.append({"check": "edge callouts", "why": "; ".join(edges_open)})
    if job.get("measure"):
        rows = check(F, [{"value": 1, **m, "id": m.get("id", f"m{i + 1}"), "kind": m.get("kind", "radius" if "at" in m or "leader" in m else "length")} for i, m in enumerate(job["measure"])], {}, ink)[4]
        res["scaled_not_stated"] = scaled(F, job["measure"], scales, rows)
    # pictures
    pic = Image.fromarray((255 * (1 - stretch(ink))).astype(np.uint8))
    clean = os.path.join(out, "sheet_clean.png")
    pic.save(clean)
    outputs = {"clean": clean}
    f = _font(15)
    if not dims:
        k = max(1, round(1440 / float(job.get("tile_px", 480)), 2))
        w = int(1440 / k)
        os.makedirs(os.path.join(out, "crops"), exist_ok=True)
        names = []
        for v, q in F["views"].items():
            for n, b in enumerate(tiles(q["box"], W, H, w, int(w * 0.72))):
                names.append(os.path.join(out, "crops", f"{v}_{n + 1}.png"))
                crop(pic, b, k, f, v).save(names[-1])
        items = []
        for i, s in F["spans"].items():
            v = s["to"] - s["from"]
            if s["kind"] == "angle":
                v = np.array([-(s["mid"] - s["centre"])[1], (s["mid"] - s["centre"])[0]])
            hh = max(26.0, 2.3 * s["head_px"])
            items.append({"id": i, "text": f"{s['view']} " + (f"{s['px']:.1f} px" if s["kind"] == "length" else f"angle {s['deg']:.1f} deg as drawn"), "centre": s["mid"], "half": (hh * 3.0, hh), "turn": _upright(v)})
        for i, s in F["leaders"].items():
            v = s["tail"] - s["tip"]
            hh = max(30.0, 2.5 * s["head_px"])
            items.append({"id": i, "text": f"{s['view']} leader, tip at {s['tip'][0]:.0f}, {s['tip'][1]:.0f}", "centre": s["tail"], "half": (hh * 3.0, hh), "turn": 0 if abs(v[1]) < 3.5 * abs(v[0]) else -90})
        cf = cards(pic, items, out, f)
        outputs.update(crops=os.path.join(out, "crops"), cards=cf)
        res["crops"] = len(names)
    o = pic.convert("RGB")
    d = ImageDraw.Draw(o)
    for v, q in F["views"].items():
        d.rectangle(q["box"], outline=(0, 110, 230), width=3)
        d.text((q["box"][0] + 4, q["box"][1] + 2), v, fill=(0, 110, 230), font=_font(30))
    wrong = {w["id"] for w in checks.get("readings_fit_the_drawing", {}).get("wrong", [])}
    for i, s in F["spans"].items():
        d.line([tuple(s["from"]), tuple(s["to"])] if s["kind"] == "length" else [tuple(s["from"]), tuple(s["mid"]), tuple(s["to"])], fill=(220, 40, 40) if i in checks.get("spans_read", {}).get("not_read", {i: 1}) else (40, 160, 60), width=2)
        d.text(tuple(s["mid"] + np.array([3, 2])), i, fill=(220, 40, 40), font=f)
    for i, s in F["leaders"].items():
        d.text(tuple(s["tip"] + np.array([3, 2])), i, fill=(150, 0, 170), font=f)
    outputs["overview"] = os.path.join(out, "overview.png")
    o.save(outputs["overview"])
    left = checks["spans_read"]["not_read"] if "spans_read" in checks else {k: {"view": s["view"]} for k, s in F["spans"].items()}
    rep = {**_plain(F, scales), "readings": readings, "spans_not_read": left, "edges": edges, "edges_open": edges_open + clash, "openings": openings(job, F["views"]), "image_sha256": hash_, "disagree": [*checks.get("readings_fit_the_drawing", {}).get("wrong", []), *checks.get("sums_close", {}).get("wrong", [])], **res}
    outputs["found"] = os.path.join(out, "found.json")
    with open(outputs["found"], "w") as fh:
        json.dump(rep, fh, indent=1)
    log("read_sheet", "info", views=len(F["views"]), spans=len(F["spans"]), leaders=len(F["leaders"]), readings=len(dims), wrong=sorted(wrong))
    return {"outputs": outputs, "checks": checks, "not_checked": not_checked,
            "metrics": {"views": {k: {**v, **({"scale": scales[k]} if k in scales else {})} for k, v in F["views"].items()}, "spans": len(F["spans"]), "leaders": len(F["leaders"]), "circles": len(rep["circles"]), **({"scaled_not_stated": res["scaled_not_stated"]} if "scaled_not_stated" in res else {})}}
