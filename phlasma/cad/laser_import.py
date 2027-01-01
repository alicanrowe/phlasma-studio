"""Reads DXF and SVG drawings into parts for `laser_p3`, or refuses with the file, the place and the reason. Never guesses a size, a layer's meaning or a closed outline.
read_file(path, units=None, layers=None, ignore_entities=(), join_gap_mm=None) -> ([{"label", "outline", "holes", "score", "engrave"}], notes). Contours are [(x, y, bulge)] in mm, y up, arcs kept where the file has true arcs.
Algorithm: every curve becomes a run of bulge vertices (splines, ellipses and Beziers as chords within 2 um), exact duplicates are dropped and counted, run ends within 0.01 mm form the nodes of a graph in which each node must have
exactly two ends, the closed loops are sorted by nesting depth: even = a part, odd = a hole in the loop around it. Layer = DXF layer name or SVG stroke colour.
Limits: no 3D entities, no common-line drawings (they import as separate parts), CSS only as plain tag, class and id rules."""
import math
import os
import re

import numpy as np

from ..core.jobs import BadJob

JOIN = 0.01               # ends this close are the same point, mm
CHORD = 0.002             # curve flattening, mm
MAX_GAP = 0.5             # largest join_gap_mm a job may ask for
DXF_UNITS = {1: ("in", 25.4), 2: ("ft", 304.8), 4: ("mm", 1.0), 5: ("cm", 10.0), 6: ("m", 1000.0), 9: ("mil", 0.0254)}
UNITS = {"mm": 1.0, "cm": 10.0, "in": 25.4, "px96": 25.4 / 96, "px72": 25.4 / 72}
OPS = ("cut", "score", "engrave", "ignore")
CUT_NAME = re.compile(r"^(cut|outer|inner|hole|through|outline|profile)", re.I)
NAMED = {"red": "#ff0000", "blue": "#0000ff", "green": "#008000", "lime": "#00ff00", "black": "#000000", "white": "#ffffff", "yellow": "#ffff00", "magenta": "#ff00ff", "fuchsia": "#ff00ff", "cyan": "#00ffff", "aqua": "#00ffff"}


def _seg_arc(p0, p1, b):
    (x0, y0), (x1, y1) = p0[:2], p1[:2]
    c = math.hypot(x1 - x0, y1 - y0)
    d = c * (1 - b * b) / (4 * b)
    cx, cy = (x0 + x1) / 2 - (y1 - y0) / c * d, (y0 + y1) / 2 + (x1 - x0) / c * d
    return cx, cy, c * (1 + b * b) / (4 * abs(b)), math.atan2(y0 - cy, x0 - cx), 4 * math.atan(b)


def _flat(v, tol=CHORD):
    """open run -> chord points; the last vertex's bulge is not used"""
    out = [v[0][:2]]
    for p, q in zip(v, v[1:]):
        if abs(p[2]) > 1e-12 and math.dist(p[:2], q[:2]) > 1e-12:
            cx, cy, r, a, sw = _seg_arc(p, q, p[2])
            n = max(2, math.ceil(abs(sw) / (2 * math.acos(max(0.0, 1 - tol / r)))) if r > tol else 2)
            out += [(cx + r * math.cos(a + sw * i / n), cy + r * math.sin(a + sw * i / n)) for i in range(1, n)]
        out.append(q[:2])
    return out


def _rev(v):
    return [(v[i][0], v[i][1], -v[i - 1][2] if i else 0.0) for i in range(len(v) - 1, -1, -1)]


# ---------------------------------------------------------------- DXF
def _dxf(path, units, skip):
    """-> [(key, label, run)], [(key, type)] of what isn't line work. Blocks are exploded; mirrored entities (extrusion 0,0,-1) are put back in world coordinates."""
    import ezdxf
    from ezdxf import path as epath
    try:
        doc = ezdxf.readfile(path)
    except (OSError, ezdxf.DXFError) as x:
        raise BadJob(f"laser_p3: {path} can't be read as DXF: {x}") from None
    code = doc.header.get("$INSUNITS", 0)
    if code == 0 and not units:
        raise BadJob(f"laser_p3: {path} states no unit ($INSUNITS 0); put \"units\": \"mm\" or \"in\" on the part")
    if code and code not in DXF_UNITS:
        raise BadJob(f"laser_p3: DXF unit code {code} not handled in {path}")
    if code and units and units != DXF_UNITS[code][0]:
        raise BadJob(f"laser_p3: {path} says {DXF_UNITS[code][0]} but the job says {units}; fix one of them")
    u = DXF_UNITS[code][1] if code else UNITS[units]
    if len(doc.modelspace()) == 0 and any(len(doc.layout(n)) for n in doc.layout_names() if n != "Model"):
        raise BadJob(f"laser_p3: {path} has its drawing in paper space only; move it to model space")
    raw, other = [], []

    def ents(seq, label, parent, depth=0):
        for e in seq:
            lay = parent if parent and e.dxf.layer == "0" else e.dxf.layer              # block content on layer 0 takes the layer of its insert
            if e.dxftype() == "INSERT":
                if depth > 8:
                    raise BadJob(f"laser_p3: blocks nested more than 8 deep in {path}")
                if e.block() is None or e.block().block.is_xref:
                    raise BadJob(f"laser_p3: block {e.dxf.name} in {path} is missing or an external reference; bind it first")
                for one in (e.multi_insert() if e.mcount > 1 else [e]):
                    bad = []
                    yield from ents(list(one.virtual_entities(skipped_entity_callback=lambda x, why: bad.append(f"{x.dxftype()} ({why})"))), label or e.dxf.name, lay, depth + 1)
                    if bad:
                        raise BadJob(f"laser_p3: block {e.dxf.name} in {path} holds {bad[0]}, which can't be placed")
            else:
                yield e, label, lay
    colours = {}
    for e, label, lay in ents(doc.modelspace(), None, None):
        t = e.dxftype()
        L = doc.layers.get(lay) if doc.layers.has_entry(lay) else None
        hid = bool(L and (L.is_off() or L.is_frozen())) or e.dxf.is_supported("invisible") and bool(e.dxf.invisible)
        col = e.dxf.get("color", 256)
        col = (L.color if L else 7) if col in (0, 256) else col
        col = f"rgb{e.dxf.true_color:06x}" if e.dxf.hasattr("true_color") else str(col)
        key = (lay + (" (hidden)" if hid else ""), col)
        if t in skip:
            continue
        v = None
        ex = e.dxf.extrusion if t in ("CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE") else (0, 0, 1)
        flip = ex[2] < 0
        if t in ("CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE") and (abs(ex[0]) > 1e-6 or abs(ex[1]) > 1e-6):
            raise BadJob(f"laser_p3: {t} on layer {lay} in {path} is tilted out of the drawing plane")
        if t == "LINE":
            a, b = e.dxf.start, e.dxf.end
            if abs(a.z - b.z) * u > JOIN:
                raise BadJob(f"laser_p3: a LINE on layer {lay} in {path} runs in z; flatten the drawing")
            v = [(a.x, a.y, 0.0), (b.x, b.y, 0.0)]
        elif t in ("CIRCLE", "ARC"):
            c, r = e.dxf.center, e.dxf.radius
            a0, sw = (0.0, 2 * math.pi) if t == "CIRCLE" else (math.radians(e.dxf.start_angle), math.radians((e.dxf.end_angle - e.dxf.start_angle) % 360) or 2 * math.pi)
            v = [(c.x + r * math.cos(a0 + sw * i / 2), c.y + r * math.sin(a0 + sw * i / 2), math.tan(sw / 8) if i < 2 else 0.0) for i in range(3)]
            v = v[:2] + [(*v[0][:2], 0.0)] if sw > 2 * math.pi - 1e-9 else v
        elif t == "LWPOLYLINE" or t == "POLYLINE" and e.is_2d_polyline and not e.is_poly_face_mesh and not e.dxf.flags & 6:
            v = list(e.get_points("xyb")) if t == "LWPOLYLINE" else [(p.dxf.location.x, p.dxf.location.y, p.dxf.get("bulge", 0.0)) for p in e.vertices]
            v = [(p[0], p[1], p[2]) for p in v]
            if (e.closed if t == "LWPOLYLINE" else e.is_closed) and v:
                v.append((*v[0][:2], 0.0))
        elif t in ("SPLINE", "ELLIPSE") or t == "POLYLINE" and not (e.is_poly_face_mesh or e.is_polygon_mesh):
            pts = list(epath.make_path(e).flattening(CHORD / u))
            if max(p.z for p in pts) - min(p.z for p in pts) > JOIN / u:
                raise BadJob(f"laser_p3: a {t} on layer {lay} in {path} is not flat")
            v, flip = [(p.x, p.y, 0.0) for p in pts], False
        if v is None:
            other.append((key, t))
            colours.setdefault(key[0], set())
            continue
        colours.setdefault(key[0], set()).add(col)
        raw.append((key, label, [((-x if flip else x) * u, y * u, -b if flip else b) for x, y, b in v]))
    name = lambda k: k[0] if len(colours[k[0]]) < 2 else f"{k[0]}:{k[1]}"                     # noqa: E731
    return [(name(k), l, v) for k, l, v in raw], [(name(k), t) for k, t in other]


# ---------------------------------------------------------------- SVG
def _mat(s):
    """SVG transform list -> 3 x 3 matrix"""
    M = np.eye(3)
    left = re.sub(r"(\w+)\s*\(([^)]*)\)", "", s).strip(" ,\n\t\r")
    if left:
        raise ValueError(f"transform '{s[:40]}'")
    for f, a in re.findall(r"(\w+)\s*\(([^)]*)\)", s):
        v = [float(x) for x in re.split(r"[\s,]+", a.strip())]
        if f == "matrix":
            m = [[v[0], v[2], v[4]], [v[1], v[3], v[5]], [0, 0, 1]]
        elif f == "translate":
            m = [[1, 0, v[0]], [0, 1, v[1] if len(v) > 1 else 0], [0, 0, 1]]
        elif f == "scale":
            m = [[v[0], 0, 0], [0, v[-1], 0], [0, 0, 1]]
        elif f == "rotate":
            c, s_ = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            x, y = v[1:3] if len(v) > 2 else (0, 0)
            m = [[c, -s_, x - c * x + s_ * y], [s_, c, y - s_ * x - c * y], [0, 0, 1]]
        elif f in ("skewX", "skewY"):
            k = math.tan(math.radians(v[0]))
            m = [[1, k if f == "skewX" else 0, 0], [k if f == "skewY" else 0, 1, 0], [0, 0, 1]]
        else:
            raise ValueError(f"transform {f}")
        M = M @ np.array(m, float)
    return M


def _bez(P, tol):
    """cubic or quadratic Bezier -> points after the first; the chord error is at most max|P''| / (8 n^2)"""
    P = np.array(P, float)
    k = len(P) - 1
    d2 = k * (k - 1) * np.max(np.hypot(*(P[2:] - 2 * P[1:-1] + P[:-2]).T))
    n = max(1, math.ceil(math.sqrt(d2 / (8 * tol))))
    t = np.arange(1, n + 1)[:, None] / n
    Q = (1 - t) ** 3 * P[0] + 3 * (1 - t) ** 2 * t * P[1] + 3 * (1 - t) * t * t * P[2] + t ** 3 * P[3] if k == 3 else (1 - t) ** 2 * P[0] + 2 * (1 - t) * t * P[1] + t * t * P[2]
    return [tuple(map(float, q)) for q in Q]


def _earc(p, rx, ry, phi, large, sweep, q, tol):
    """SVG arc -> [(x, y, bulge of the segment that leaves it)] covering p up to but without q; true arcs when rx = ry (SVG 2, appendix B.2.4, https://www.w3.org/TR/SVG2/implnote.html)"""
    rx, ry = abs(rx), abs(ry)
    if math.dist(p, q) < 1e-12:
        return []
    if rx == 0 or ry == 0:
        return [(*p, 0.0)]
    c, s = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    hx, hy = (p[0] - q[0]) / 2, (p[1] - q[1]) / 2
    x, y = (c * hx + s * hy) / rx, (-s * hx + c * hy) / ry                                # unit-circle frame
    d = x * x + y * y
    if d > 1:
        rx, ry, x, y, d = rx * math.sqrt(d), ry * math.sqrt(d), x / math.sqrt(d), y / math.sqrt(d), 1.0
    f = math.sqrt(max(0.0, (1 - d) / d)) * (-1 if large == sweep else 1)
    ux, uy = f * y, -f * x
    a = math.atan2(y - uy, x - ux)
    sw = (math.atan2(-y - uy, -x - ux) - a) % (2 * math.pi)
    sw = sw if sweep else sw - 2 * math.pi
    mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
    at = lambda w: (mx + c * rx * (ux + math.cos(w)) - s * ry * (uy + math.sin(w)), my + s * rx * (ux + math.cos(w)) + c * ry * (uy + math.sin(w)))     # noqa: E731
    if abs(rx - ry) < 1e-9 * rx:
        n = 1 if abs(sw) <= math.pi else 2
        return [(*(at(a + sw * i / n) if i else p), math.tan(sw / n / 4)) for i in range(n)]
    n = max(4, math.ceil(abs(sw) / (2 * math.acos(max(0.0, 1 - tol / max(rx, ry))))))
    return [(*(at(a + sw * i / n) if i else p), 0.0) for i in range(n)]


def _d(d, tol):
    """path data, every command of SVG 1.1 -> runs"""
    tok = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d)
    if re.sub(r"[MmLlHhVvCcSsQqTtAaZz\s,]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", "", d):
        raise ValueError("unknown path data")
    runs, cur, i, cmd, ctrl, prev = [], [], 0, None, None, ""
    at = start = (0.0, 0.0)
    q = list(tok)
    need = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}

    def end():
        if len(cur) > 1:
            runs.append(list(cur))
        cur.clear()
    while i < len(q):
        if re.match(r"[A-Za-z]", q[i]):
            cmd = q[i]
            i += 1
        if cmd is None:
            raise ValueError("path doesn't start with a command")
        C = cmd.upper()
        if C == "Z":
            if cur:
                if math.dist(cur[-1][:2], start) > 1e-12:
                    cur.append((*start, 0.0))
                end()
            at, prev, cmd = start, "Z", None
            continue
        n = need[C]
        a = []
        while len(a) < n:
            if i >= len(q) or re.match(r"[A-Za-z]", q[i]):
                raise ValueError(f"path command {cmd} has too few numbers")
            if C == "A" and len(a) in (3, 4) and len(q[i]) > 1:                          # flags may be written without a space: 0 01100,50
                a.append(float(q[i][0]))
                q[i] = q[i][1:]
            else:
                a.append(float(q[i]))
                i += 1
        o = at if cmd.islower() else (0.0, 0.0)
        P = [(a[k] + o[0], a[k + 1] + o[1]) for k in range(0, n - 1, 2)] if C not in "HVA" else []
        if C == "M":
            end()
            at = start = P[0]
            cur.append((*at, 0.0))
            cmd = "l" if cmd == "m" else "L"
            prev = "M"
            continue
        if not cur:
            cur.append((*at, 0.0))
            start = at
        if C == "A":
            e = (a[5] + o[0], a[6] + o[1])
            cur[-1:] = _earc(at, a[0], a[1], a[2], bool(a[3]), bool(a[4]), e, tol) or cur[-1:]
            pts = [e]
        elif C in "HV":
            pts = [(a[0] + o[0], at[1]) if C == "H" else (at[0], a[0] + o[1])]
        elif C == "L":
            pts = P
        else:
            if C in "ST":
                ok = prev in ("CS" if C == "S" else "QT")
                P = [(2 * at[0] - ctrl[0], 2 * at[1] - ctrl[1]) if ok and ctrl else at] + P
            ctrl = P[-2]
            pts = _bez([at] + P, tol)
        cur += [(*p, 0.0) for p in pts]
        at, prev = pts[-1], C
    end()
    return runs


def _colour(c):
    c = (c or "none").strip().lower()
    c = NAMED.get(c, c)
    m = re.fullmatch(r"rgb\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)\s*\)", c)
    if m:
        c = "#" + "".join(f"{int(v):02x}" for v in m.groups())
    return "#" + "".join(2 * ch for ch in c[1:]) if re.fullmatch(r"#[0-9a-f]{3}", c) else c


def _svg(path, units, skip):
    from defusedxml import ElementTree as ET
    from defusedxml.common import DefusedXmlException
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError, DefusedXmlException) as x:
        raise BadJob(f"laser_p3: {path} can't be read as SVG: {x!r}") from None
    NS = "{http://www.w3.org/2000/svg}"
    if root.tag not in ("svg", NS + "svg"):
        raise BadJob(f"laser_p3: {path} is not an SVG")
    size = [re.fullmatch(r"\s*([\d.eE+-]+)\s*(mm|cm|in|pt|pc|px|)\s*", root.get(a, "")) for a in ("width", "height")]
    vb = [float(v) for v in re.split(r"[\s,]+", root.get("viewBox").strip())] if root.get("viewBox") else None
    real = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72, "pc": 25.4 / 6}
    if all(size) and all(m.group(2) in real for m in size):
        wh = [float(m.group(1)) * real[m.group(2)] for m in size]
        vb = vb or [0, 0, *(w * 96 / 25.4 for w in wh)]                                    # no viewBox: user units are CSS pixels, 1/96 in
        s, sy = wh[0] / vb[2], wh[1] / vb[3]
        if abs(s / sy - 1) > 1e-4:
            raise BadJob(f"laser_p3: {path}: width and height don't match the viewBox ({s:.5g} against {sy:.5g} mm per unit), so the true size is unclear")
        if units:
            raise BadJob(f"laser_p3: {path} states its own size ({root.get('width')} x {root.get('height')}); take \"units\" off the part")
    elif units:
        s, vb = UNITS[units], vb or [0, 0, 0, 0]
    else:
        raise BadJob(f"laser_p3: {path} gives no real size (width {root.get('width')!r}, height {root.get('height')!r}); put \"units\": \"mm\", \"in\", \"px96\" or \"px72\" on the part")
    base = np.array([[s, 0, -vb[0] * s], [0, -s, (vb[1] + vb[3]) * s], [0, 0, 1]])        # to mm, y up
    ids = {e.get("id"): e for e in root.iter() if e.get("id")}
    css, raw, other = [], [], []
    for e in root.iter():
        if e.tag in ("style", NS + "style"):
            for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", e.text or "", flags=re.S)):
                props = dict(p.split(":", 1) for p in body.split(";") if ":" in p)
                props = {k.strip(): v.replace("!important", "").strip() for k, v in props.items()}
                for one in sel.split(","):
                    one = one.strip()
                    if not re.fullmatch(r"[.#]?[\w-]+", one):
                        if set(props) & {"stroke", "display", "visibility", "transform", "fill"}:
                            raise BadJob(f"laser_p3: {path}: the CSS rule '{one}' isn't handled; save with presentation attributes")
                        continue
                    css.append((one, props))
    rank = lambda sel: {"#": 2, ".": 1}.get(sel[0], 0)                                       # noqa: E731
    css.sort(key=lambda r: rank(r[0]))

    def walk(e, M, st, label, depth=0):
        if not isinstance(e.tag, str) or not (e.tag.startswith(NS) or "}" not in e.tag):
            return
        t = e.tag.split("}")[-1]
        if t in ("defs", "metadata", "title", "desc", "style", "symbol", "clipPath", "mask", "marker", "pattern", "linearGradient", "radialGradient", "filter"):
            return
        st = {k: v for k, v in st.items() if k not in ("transform", "clip-path", "mask")}
        get = {k: e.get(k) for k in ("stroke", "fill", "display", "visibility", "transform", "clip-path", "mask") if e.get(k)}
        for sel, props in css:
            if sel == t or sel[0] == "." and sel[1:] in e.get("class", "").split() or sel[0] == "#" and sel[1:] == e.get("id"):
                get.update(props)
        get.update({k.strip(): v.replace("!important", "").strip() for k, v in (p.split(":", 1) for p in e.get("style", "").split(";") if ":" in p)})
        st = {**st, **get, "hidden": st.get("hidden") or get.get("display") == "none"}
        if st.get("clip-path", "none") != "none" or st.get("mask", "none") != "none":
            raise ValueError("a clipped or masked object: a laser would still cut the hidden lines; apply the clip first")
        if st.get("transform"):
            M = M @ _mat(st["transform"])
        if t in ("svg", "g", "a", "switch"):
            if t == "svg" and e is not root:
                raise ValueError("an SVG inside the SVG")
            for c in e:
                walk(c, M, st, label or (e.get("id") if t == "g" else None), depth)
            return
        stroke = _colour(st.get("stroke"))
        key = (stroke if stroke not in ("none", "transparent") else "fill " + _colour(st.get("fill", "#000000"))) + (" (hidden)" if st["hidden"] or st.get("visibility") in ("hidden", "collapse") else "")
        if t in skip:
            return
        if t == "use":
            ref = ids.get(next((v for k, v in e.attrib.items() if k.split("}")[-1] == "href"), "")[1:])
            if ref is None or ref.tag.split("}")[-1] in ("symbol", "svg") or depth > 8:
                raise ValueError("a <use> that can't be followed")
            walk(ref, M @ _mat(f"translate({float(e.get('x', 0))},{float(e.get('y', 0))})"), st, label, depth + 1)
            return
        num = lambda a, z=0.0: float(re.fullmatch(r"\s*([\d.eE+-]+)\s*(px)?\s*", e.get(a, str(z))).group(1))      # noqa: E731
        k = math.sqrt(abs(np.linalg.det(M[:2, :2])))
        if k == 0:
            raise ValueError("an object scaled to nothing")
        grow = np.linalg.svd(M[:2, :2])[1][0]
        tol = CHORD / grow
        q = math.tan(math.pi / 8)
        if t == "path":
            runs = _d(e.get("d", ""), tol)
        elif t == "rect":
            x, y, w, h = num("x"), num("y"), num("width"), num("height")
            rx, ry = e.get("rx"), e.get("ry")
            rx, ry = (num("rx") if rx else num("ry") if ry else 0.0), (num("ry") if ry else num("rx") if rx else 0.0)
            rx, ry = min(rx, w / 2), min(ry, h / 2)
            if rx > 0 and ry > 0:
                runs = _d(f"M{x + rx},{y}H{x + w - rx}A{rx},{ry} 0 0 1 {x + w},{y + ry}V{y + h - ry}A{rx},{ry} 0 0 1 {x + w - rx},{y + h}H{x + rx}A{rx},{ry} 0 0 1 {x},{y + h - ry}V{y + ry}A{rx},{ry} 0 0 1 {x + rx},{y}Z", tol)
                runs = [[p for p, n in zip(r, r[1:] + [None]) if n is None or math.dist(p[:2], n[:2]) > 1e-9] for r in runs]
            else:
                runs = [[(x, y, 0.0), (x + w, y, 0.0), (x + w, y + h, 0.0), (x, y + h, 0.0), (x, y, 0.0)]] if w > 0 and h > 0 else []
        elif t in ("circle", "ellipse"):
            cx, cy = num("cx"), num("cy")
            rx, ry = (num("r"), num("r")) if t == "circle" else (num("rx"), num("ry"))
            runs = _d(f"M{cx + rx},{cy}A{rx},{ry} 0 0 1 {cx - rx},{cy}A{rx},{ry} 0 0 1 {cx + rx},{cy}Z", tol) if rx > 0 and ry > 0 else []
        elif t == "line":
            runs = [[(num("x1"), num("y1"), 0.0), (num("x2"), num("y2"), 0.0)]]
        elif t in ("polyline", "polygon"):
            v = [float(x) for x in re.split(r"[\s,]+", e.get("points", "").strip()) if x]
            if len(v) % 2:
                raise ValueError(f"a {t} with an odd number of coordinates")
            r = [(x, y, 0.0) for x, y in zip(v[::2], v[1::2])]
            runs = [r + [r[0]] if t == "polygon" and r and r[0] != r[-1] else r]
        else:
            other.append((t if stroke == "none" and t == "image" else key, t))
            return
        A = M[:2, :2]
        similar = np.allclose(A.T @ A, k * k * np.eye(2), atol=1e-9 * k * k)
        for r in runs:
            if not similar:
                r = [(*p, 0.0) for p in _flat(r, tol)]
            sg = 1 if np.linalg.det(A) > 0 else -1
            raw.append((key, label, [(float(M[0, 0] * x + M[0, 1] * y + M[0, 2]), float(M[1, 0] * x + M[1, 1] * y + M[1, 2]), sg * b) for x, y, b in r]))
    _ = q = None
    try:
        walk(root, base, {}, None)
    except (ValueError, AttributeError, TypeError, IndexError) as x:
        raise BadJob(f"laser_p3: {path}: {x}") from None
    return raw, other


# ---------------------------------------------------------------- runs to parts
def _dedupe(runs, closed):
    """drop runs that lie on an earlier one (either direction, any start point)"""
    from shapely import STRtree
    from shapely.geometry import LineString
    ln = [LineString(_flat(r)) for r in runs]
    tree, drop = STRtree(ln), set()
    for i, l in enumerate(ln):
        if i in drop:
            continue
        for j in tree.query(l):
            if j > i and j not in drop and abs(ln[j].length - l.length) < 4 * JOIN and max(abs(a - b) for a, b in zip(ln[j].bounds, l.bounds)) < JOIN and l.hausdorff_distance(ln[j]) < JOIN:
                drop.add(int(j))
    return [r for i, r in enumerate(runs) if i not in drop], len(drop)


def _loops(runs, where, gap):
    """runs -> closed loops (last vertex dropped); raises with the place of the first end that has no partner or too many"""
    from scipy.spatial import cKDTree
    gaps, out = 0, []
    n = len(runs)
    if not n:
        return [], 0
    E = np.array([p[:2] for r in runs for p in (r[0], r[-1])])
    near = [set() for _ in E]
    for i, j in cKDTree(E).query_pairs(JOIN):
        near[i].add(j)
        near[j].add(i)
    for i, s in enumerate(near):
        if len(s) > 1:
            raise BadJob(f"laser_p3: {where}: {len(s) + 1} line ends meet at ({E[i][0]:.3f}, {E[i][1]:.3f}) mm; the outline branches or an edge is drawn twice in pieces")
    mate = {i: next(iter(s)) for i, s in enumerate(near) if s}
    loose = [i for i in range(2 * n) if i not in mate]
    if loose:
        d, k = cKDTree(E[loose]).query(E[loose], k=min(2, len(loose)))
        for a, i in enumerate(loose):
            g, j = (d[a][1], loose[k[a][1]]) if len(loose) > 1 else (math.inf, None)
            if i in mate:
                continue
            if gap and g <= gap and loose[k[k[a][1]][1]] == i:                               # joined only when each is the other's nearest loose end
                mate[i], mate[j] = j, i
                gaps += 1
                continue
            tip = f"; the nearest other loose end is {g:.3f} mm away" + (", close it in the drawing or allow it with join_gap_mm" if g <= MAX_GAP else "") if g < 20 else ""
            raise BadJob(f"laser_p3: {where}: open outline at ({E[i][0]:.3f}, {E[i][1]:.3f}) mm{tip}")
    done = set()
    for s in range(n):
        if s in done:
            continue
        loop, e = [], 2 * s
        while e // 2 not in done:
            done.add(e // 2)
            r = runs[e // 2] if e % 2 == 0 else _rev(runs[e // 2])
            if loop:
                loop = loop[:-1] + ([loop[-1]] if math.dist(loop[-1][:2], r[0][:2]) > JOIN else [])
            loop += r
            e = mate[e ^ 1]
        loop = loop[:-1] if math.dist(loop[0][:2], loop[-1][:2]) <= JOIN else loop
        loop = [p for p, q in zip(loop, loop[1:] + loop[:1]) if math.dist(p[:2], q[:2]) > 1e-6]
        out.append(loop)
    return out, gaps


def read_file(path, units=None, layers=None, ignore_entities=(), join_gap_mm=None):
    from shapely import STRtree
    from shapely.geometry import LineString, Point, Polygon
    from shapely.validation import explain_validity
    if not os.path.isfile(path):
        raise BadJob(f"laser_p3: {path} doesn't exist")
    if units is not None and units not in UNITS:
        raise BadJob(f"laser_p3: units must be one of {sorted(UNITS)}")
    gap = float(join_gap_mm or 0)
    if not 0 <= gap <= MAX_GAP:
        raise BadJob(f"laser_p3: join_gap_mm must be between 0 and {MAX_GAP}")
    svg = path.lower().endswith(".svg")
    raw, other = (_svg if svg else _dxf)(path, units, {t if svg else t.upper() for t in ignore_entities})
    where = os.path.basename(path)
    say = {(_colour(k) if svg else k).lower(): v for k, v in (layers or {}).items()}
    if set(say.values()) - set(OPS):
        raise BadJob(f"laser_p3: layers must map to one of {OPS}")
    keys = sorted({k for k, *_ in raw} | {k for k, _ in other})
    op, unclear = {}, []
    for k in keys:
        s = k.lower()
        op[k] = say.get(s) or (None if s.endswith("(hidden)") else say.get(s.rsplit(":", 1)[0]) or say.get("*"))
        if op[k] is None:
            if not s.endswith("(hidden)") and (len(keys) == 1 or not svg and CUT_NAME.match(k) and ":" not in k):
                op[k] = "cut"
            else:
                unclear.append(f"{k} ({sum(r[0] == k for r in raw) + sum(o[0] == k for o in other)})")
    if unclear:
        raise BadJob(f"laser_p3: {where}: say what these {'colours' if svg else 'layers'} are: {', '.join(unclear[:12])}. Put \"layers\": {{name: cut, score, engrave or ignore}} on the part")
    for k, t in other:
        if op[k] != "ignore":
            raise BadJob(f"laser_p3: {where}: {t} on layer {k} isn't line work; turn it into curves, or list it in ignore_entities")
    notes = {"file": where, "duplicates_dropped": 0, "zero_length_dropped": 0, "gaps_joined": 0, "ignored_layers": [k for k in keys if op[k] == "ignore"]}
    by = {o: [] for o in OPS}
    for k, label, v in raw:
        v = [p for p, q in zip(v, v[1:]) if math.dist(p[:2], q[:2]) > 1e-7] + [v[-1]]
        if len(v) < 2 or LineString(_flat(v)).length < 1e-3:
            notes["zero_length_dropped"] += 1
            continue
        by[op[k]].append((label, v))
    runs, d0 = _dedupe([v for _, v in by["cut"]], False)
    shut = [r for r in runs if math.dist(r[0][:2], r[-1][:2]) <= JOIN]
    loops, notes["gaps_joined"] = _loops([r for r in runs if math.dist(r[0][:2], r[-1][:2]) > JOIN], where, gap)
    loops = [[p for p, q in zip(r[:-1], r[1:-1] + r[:1]) if math.dist(p[:2], q[:2]) > 1e-6] for r in shut] + loops
    loops, d1 = _dedupe([r + [(*r[0][:2], 0.0)] for r in loops], True)
    loops = [r[:-1] for r in loops]
    notes["duplicates_dropped"] = d0 + d1
    if not loops:
        raise BadJob(f"laser_p3: no closed outline in {where}")
    P = []
    for r in loops:
        f = _flat(r + [(*r[0][:2], 0.0)])
        p = Polygon(f) if len(f) > 3 else None
        if p is None or not p.is_valid or p.area < 1e-6:
            raise BadJob(f"laser_p3: {where}: the outline near ({r[0][0]:.3f}, {r[0][1]:.3f}) mm {'crosses or touches itself: ' + explain_validity(p) if p is not None and not p.is_valid else 'has no area'}")
        P.append(p)
    order = sorted(range(len(P)), key=lambda i: -P[i].area)
    tree, parent, depth = STRtree(P), {}, {}
    for i in order:
        over = []
        for j in tree.query(P[i], predicate="intersects"):
            if j == i:
                continue
            a, m = P[i].intersection(P[j]).area, min(P[i].area, P[j].area)
            if a > max(1e-3, 1e-6 * m) and a < m - max(1e-3, 1e-6 * m):
                q = P[i].exterior.intersection(P[j].exterior).representative_point()
                raise BadJob(f"laser_p3: {where}: two outlines cross near ({q.x:.3f}, {q.y:.3f}) mm")
            if P[j].area > P[i].area and a >= m - max(1e-3, 1e-6 * m):
                over.append(int(j))
        parent[i] = min(over, key=lambda j: P[j].area) if over else None
        depth[i] = 0 if not over else depth[parent[i]] + 1
    src = [(l, LineString(_flat(v))) for l, v in by["cut"] if l]
    parts, home = [], {}
    for i in sorted(order, key=lambda i: (round(P[i].bounds[1], 3), round(P[i].bounds[0], 3))):
        if depth[i] % 2:
            continue
        home[i] = len(parts)
        label = next((l for l, g in src if g.distance(Point(loops[i][0][:2])) < JOIN), None) if src else None
        parts.append({"label": label, "outline": loops[i], "holes": [loops[j] for j in order if parent[j] == i], "score": [], "engrave": []})
    for o in ("score", "engrave"):
        vs, d = _dedupe([v for _, v in by[o]], False)
        notes["duplicates_dropped"] += d
        for v in vs:
            shut = math.dist(v[0][:2], v[-1][:2]) <= JOIN
            if o == "engrave" and not shut:
                raise BadJob(f"laser_p3: {where}: an engraved area is open at ({v[0][0]:.3f}, {v[0][1]:.3f}) mm")
            g = LineString(_flat(v))
            i = next((i for i in sorted(home, key=lambda i: P[i].area) if P[i].buffer(JOIN).contains(g)), None)
            if i is None:
                raise BadJob(f"laser_p3: {where}: a {o} line near ({v[0][0]:.3f}, {v[0][1]:.3f}) mm isn't inside any one part")
            parts[home[i]][o].append({"path": v[:-1] if shut else v, "closed": shut})
    return parts, notes
