"""The Y'2 rider's coat put together from the part generators: parts, seams, details, checks, drape job and cut pieces.

A reconstruction from one photo and a size chart, not the maker's pattern. Simulation only, nothing built; do not cut.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from . import block, collar, core, epaulette, hem, lapel, pockets, sleeve
from .core import Garment, Seam

ZIP_TOL = 2.0        # mm, allowed difference between the two halves of the main zip


@dataclass
class CoatParams:
    block: block.BlockParams = field(default_factory=block.BlockParams)
    hem: hem.HemParams = field(default_factory=hem.HemParams)
    collar: collar.CollarParams = field(default_factory=collar.CollarParams)
    lapel_L: lapel.LapelParams = field(default_factory=lapel.LapelParams.left)
    lapel_R: lapel.LapelParams = field(default_factory=lapel.LapelParams.right)
    pockets: pockets.PocketParams = field(default_factory=pockets.PocketParams)
    sleeve: sleeve.SleeveParams = field(default_factory=sleeve.SleeveParams)
    epaulette: epaulette.EpauletteParams = field(default_factory=epaulette.EpauletteParams)

    @classmethod
    def from_dict(cls, d):
        """{'group.field': value}. Unknown names and values outside their range raise ValueError."""
        p, box = cls(), cls().bounds()
        for k, v in d.items():
            if k not in box:
                raise ValueError(f"unknown parameter {k}")
            lo, hi = box[k]
            if not lo <= v <= hi:
                raise ValueError(f"{k} = {v} is outside [{lo}, {hi}]")
            g, f = k.split(".")
            setattr(p, g, dataclasses.replace(getattr(p, g), **{f: v}))
        return p

    def bounds(self):
        """{'group.field': (lo, hi)}, without the values rider_coat sets itself."""
        b = {f"{g.name}.{k}": v for g in dataclasses.fields(self) for k, v in core.bounds(getattr(self, g.name)).items()}
        return {k: v for k, v in b.items() if k not in DERIVED}

    def describe(self):
        return [dict(r, name=f"{g.name}.{r['name']}") for g in dataclasses.fields(self) for r in core.describe(getattr(self, g.name))]


DERIVED = tuple("pockets." + k for k in ("cf", "main_zip_u", "zip_break_u", "lapel_zip_len"))   # follow the block and the left lapel, so the zip halves match


def rider_coat(p=None, pockets_on=True, epaulettes_on=True):
    """All parts and seams as a Garment. Raises ValueError when the parameters cannot make a coat; then see Garment.problems()
    and placement_problems() for a coat that can be drawn but is wrong."""
    p = p or CoatParams()
    g = Garment("Y'2 rider's coat, reconstruction DRAFT, do not cut")
    yoke, lower = block.back_yoke(p.block), block.back_lower(p.block, p.hem)
    fronts = {s: block.front(p.block, p.hem, s) for s in "LR"}
    lapels = {"L": lapel.lapel(p.lapel_L, fronts["L"]), "R": lapel.lapel(p.lapel_R, fronts["R"])}
    pp = dataclasses.replace(p.pockets, cf=p.block.cf, main_zip_u=-p.block.zip_hem, zip_break_u=-p.block.zip_break,
                             lapel_zip_len=lapels["L"].length("outer"))      # measured, so it may pass the declared range
    zl, zr = pockets.zip_lengths(fronts["L"], fronts["R"], lapels["L"], pp)
    pp.lapel_zip_len += zl - zr                          # the two halves run on slightly different lines: make up the difference at the top
    for s, f in fronts.items():
        f.lines += pockets.front_lines(pp, f)
    nb, nf = yoke.length("neck"), fronts["L"].length("neck")
    stand = collar.collar_stand(p.collar, nb, nf)
    leaf = collar.collar_leaf(p.collar, stand)
    arm = dict(front=fronts["L"].length("armhole"), back_lower=lower.length("armhole"), yoke=yoke.length("armhole"))
    up, un = sleeve.sleeves(p.sleeve, arm["front"], arm["back_lower"] + arm["yoke"])

    for s in "LR":
        side = (lambda q: q) if s == "L" else (lambda q: q.mirrored())
        u, v = side(up), side(un)
        g.add(side(yoke), side(lower), fronts[s], u, v, side(stand), side(leaf), lapels[s])
        y, b, f, st, lf = (f"{n}_{s}" for n in ("back_yoke", "back_lower", "front", "collar_stand", "collar_fall"))
        k = nb / (nb + nf)
        g.sew(Seam(y, "shoulder", f, "shoulder"), Seam(y, "yoke_seam", b, "yoke_seam"), Seam(b, "side", f, "side", notches=(0.3, 0.7)),
              Seam(st, "neck", y, "neck", 0.0, k), Seam(st, "neck", f, "neck", k, 1.0),
              Seam(st, "roll", lf, "roll", b0=0.0, b1=1.0), Seam(f, "roll", lapels[s].name, "roll"), *sleeve.cap_seams(p.sleeve, u, v, arm))
        if epaulettes_on:
            g.add(epaulette.epaulette_placement(p.epaulette, fronts[s])["part"])
        if pockets_on:
            g.add(pockets.hand_welt(pp, s))
    for n, e in (("back_yoke", "cb"), ("back_lower", "cb"), ("collar_stand", "cb"), ("collar_fall", "cb")):
        g.sew(Seam(n + "_L", e, n + "_R", e, b0=0.0, b1=1.0, notches=(1 / 3, 2 / 3) if n == "back_lower" else ()))
    if pockets_on:
        g.add(pockets.d_panel(pp), pockets.patch_pocket(pp), pockets.pocket_flap(pp))
        for w in ("hand_L", "hand_R", "chest_L", "side_R"):
            q = pockets.bag(pp, w)
            g.cut_only[q.name] = q
    zl, zr = pockets.zip_lengths(fronts["L"], fronts["R"], lapels["L"], pp)
    g.meta.update(style="double rider's coat, left front over right", label="simulation only, nothing built; do not cut",
                  main_zip_left_mm=round(zl, 1), main_zip_right_mm=round(zr, 1))
    return g.notch()


def placement_problems(g):
    """Pockets, flap, zips and bags that leave their front or run into each other, and main zip halves that do not match."""
    out = []
    for s in "LR":
        extra = [q for q in [*g.parts.values(), *g.cut_only.values()] if q.side == s and q.base.startswith(("pocket", "bag"))]
        out += pockets.check_placement(g.parts[f"front_{s}"], extra)
    a, b = g.meta["main_zip_left_mm"], g.meta["main_zip_right_mm"]
    if abs(a - b) > ZIP_TOL:
        out.append(f"main zip halves differ: left {a}, right {b} mm")
    return out


def cut_parts(g):
    """The real pieces: each lapel joined to its front across the roll line, plus the pocket bags. Facings and lining are not drawn yet."""
    out = []
    for q in [*g.parts.values(), *g.cut_only.values()]:
        if q.base == "lapel":
            continue
        out.append(block.grown_on_front(q, g.parts[f"lapel_{q.side}"]) if q.base == "front_main" else q)
    return out


def write_dxf(g, path, gap=40.0, row=2400.0):
    """Cut outlines (CUT), sewing lines (SEW), inside lines and notches, laid out in rows and labelled DO NOT CUT."""
    import ezdxf
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for n, c in (("CUT", 1), ("SEW", 8), ("LINES", 3), ("NOTCH", 5), ("SNAP", 6), ("TEXT", 7)):
        doc.layers.add(n, color=c)
    m, x, y, h = doc.modelspace(), 0.0, 0.0, 0.0
    m.add_text("DRAFT FROM A PHOTO, NOT TESTED: DO NOT CUT", dxfattribs=dict(layer="TEXT", height=30)).set_placement((0, 60))
    for q in cut_parts(g):
        C = q.cut_polygon()
        x0, y0, x1, y1 = C.bounds
        if x > 0 and x + x1 - x0 > row:
            x, y, h = 0.0, y - h - gap, 0.0
        T = lambda P: [(float(a) - x0 + x, float(b) - y1 + y) for a, b in P]  # noqa: E731
        m.add_lwpolyline(T(C.exterior.coords[:-1]), close=True, dxfattribs=dict(layer="CUT"))
        m.add_lwpolyline(T(q.outline()), close=True, dxfattribs=dict(layer="SEW"))
        for l in q.lines:
            m.add_lwpolyline(T(l.pts), dxfattribs=dict(layer="LINES"))
        for s in q.points:
            m.add_circle(T([s.xy])[0], s.dia / 2, dxfattribs=dict(layer="SNAP"))
        for n in q.notches:
            m.add_circle(T([q.at(n.edge, n.frac)])[0], 1.0, dxfattribs=dict(layer="NOTCH"))
        m.add_text(q.name, dxfattribs=dict(layer="TEXT", height=10)).set_placement(T([C.representative_point().coords[0]])[0])
        x, h = x + x1 - x0 + gap, max(h, y1 - y0)
    doc.saveas(path)


def coat_verb(job, out, log, dxf=True, **opts):
    """Draw the coat from {"params": {"group.field": value}}: coat_job.json for `garment drape`, coat_draft.dxf, coat_report.json."""
    import json
    import os
    g = rider_coat(CoatParams.from_dict({**(job.get("params") or {}), **opts}))
    checks = {"outlines_and_seams": g.problems(), "placement": placement_problems(g)}
    checks = {k: {"pass": not v, "problems": v} for k, v in checks.items()}
    os.makedirs(out, exist_ok=True)
    files = {"job": "coat_job.json", "report": "coat_report.json"}
    with open(os.path.join(out, files["job"]), "w") as f:
        json.dump(g.to_job({"sim": {"thickness_mm": 1.3, "density": 0.95}}), f)
    if dxf:
        files["dxf"] = "coat_draft.dxf"
        write_dxf(g, os.path.join(out, files["dxf"]))
    with open(os.path.join(out, files["report"]), "w") as f:
        json.dump({"meta": g.meta, "checks": checks, "seams": g.seam_report(), "pieces": [q.name for q in cut_parts(g)]}, f, indent=1)
    log("coat", parts=len(g.parts), seams=len(g.seams), **{k: v["pass"] for k, v in checks.items()})
    return {"files": files, "checks": checks, "metrics": g.meta}
