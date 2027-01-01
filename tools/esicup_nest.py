"""Nest published ESICUP irregular instances with the public cut_nest verb and judge the WRITTEN DXF with an independent check (ezdxf + shapely only).

    git clone --depth 1 https://github.com/ESICUP/datasets <dir>        (CC0 1.0; nothing from it is kept in this repo)
    PYTHONPATH=. python3 tools/esicup_nest.py <dir>/2d_irregular [swim trousers ...]

Strip packing: the strip width is fixed, the used length is what the nest reaches, density = part area / (width x length). Validity: every part is there, none
overlaps, none leaves the strip, each has the area of its original. Best known: Gardeyn and Wauters, arXiv 2509.13329, Table 3 (read 1 Jan 2027).
SHAPES0 allows no rotation at all; cut_nest cannot state that (grain "along" also allows 180 degrees), so it is not run."""
import json
import os
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from shapely import STRtree
from shapely.geometry import Polygon

BEST = {"shapes1": 76.73, "swim": 79.83, "trousers": 92.62, "shirts": 90.92}
DIR = {"shapes1": "shapes"}


def read(path):
    """(strip width, [(name, qty, [[x, y], ...])]) with the strip's width along x"""
    root = ET.parse(path).getroot()
    for e in root.iter():
        e.tag = e.tag.split("}")[-1]
    poly = {p.get("id"): [(float(s.get("x0")), float(s.get("y0"))) for s in p.iter("segment")] for p in root.iter("polygon")}
    first = lambda piece: poly[piece.find("component").get("idPolygon")]
    ys = [y for _, y in first(root.find(".//boards/piece"))]
    parts = []
    for p in root.findall(".//lot/piece"):
        ang = {float(a.get("angle")) for a in p.iter("enumeration")}
        assert ang == {0.0, 180.0}, (path, ang)
        parts.append((p.get("id"), int(p.get("quantity")), [[-y, x] for x, y in first(p)]))
    return max(ys) - min(ys), parts


def referee(dxf, width, parts):
    import ezdxf
    got = [Polygon([(p[0], p[1]) for p in e.get_points("xy")]) for e in ezdxf.readfile(dxf).modelspace().query('LWPOLYLINE[layer=="CUT"]')]
    want = sorted(Polygon(o).area for _, q, o in parts for _ in range(q))
    tree = STRtree(got)
    over = max((got[i].intersection(got[j]).area for i, g in enumerate(got) for j in tree.query(g) if j > i), default=0.0)
    area_ok = len(got) == len(want) and all(abs(a - b) < 1e-6 * b for a, b in zip(sorted(g.area for g in got), want))
    x0, y0 = min(g.bounds[0] for g in got), min(g.bounds[1] for g in got)
    x1, y1 = max(g.bounds[2] for g in got), max(g.bounds[3] for g in got)
    return {"parts": len(got), "of": len(want), "areas_match": area_ok, "worst_overlap_over_mean_part": over / (sum(want) / len(want)),
            "inside": x0 > -1e-5 * width and x1 < width * (1 + 1e-5) and y0 > -1e-5 * width, "length": y1, "density_pct": round(100 * sum(want) / (width * y1), 2)}


def main():
    from phlasma.cad import VERBS
    from phlasma.core.jobs import run_verb
    base, names = sys.argv[1], sys.argv[2:] or list(BEST)
    for n in names:
        width, parts = read(os.path.join(base, DIR.get(n, n), n + ".xml"))
        tall = sum(q * max(Polygon(o).bounds[3] - Polygon(o).bounds[1], Polygon(o).bounds[2] - Polygon(o).bounds[0]) for _, q, o in parts)
        job = {"sheet": {"w_mm": width, "h_mm": tall, "grain": "x", "margin_mm": 0}, "kerf_mm": 0, "gap_mm": 0,
               "parts": [{"name": i, "qty": q, "outline": o, "grain": "along"} for i, q, o in parts]}
        out, t = tempfile.mkdtemp(), time.time()
        r = run_verb("cad", "cut_nest", VERBS["cut_nest"], job, out, echo=False)
        if "outputs" not in r:
            print(n, r["status"], r.get("error"))
            continue
        print(json.dumps({"instance": n, "verb": r["status"], "failed": r.get("failed_checks", []), **referee(r["outputs"]["dxf"], width, parts), "best_known_pct": BEST[n], "seconds": round(time.time() - t, 1)}), flush=True)


if __name__ == "__main__":
    main()
