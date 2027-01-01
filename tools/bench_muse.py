"""The one part of MUSE's scorer that can be run on a STEP file without an LLM judge: its interpenetration check. This is NOT a MUSE score. Simulation only, nothing built.

    PYTHONPATH=. python tools/bench_muse.py --data DATASET --code CODE --grader-python PY --out OUT

DATASET  clone of https://huggingface.co/datasets/dongxiaoyu/MUSE (f8a1dc4, CC BY 4.0), CODE of https://github.com/dong7313/muse (dcb1638, MIT), PY a Python with cadquery
Not run: stage 1 executes CadQuery source, which PHLASMA does not write; stage 2's `validator` package is not published; stage 3 is a paid LLM judge.
"solids" and "size" compare with the prompt's own planned component quantity and approximate size: our reading of the prompt, not part of MUSE.
The jobs were written by a Claude agent from design_description.md alone; the rubrics and reference pictures of these cases were not opened."""
import argparse
import json
import math
import os
import random
import re
import subprocess
import sys

SEED, N = 20270101, 10
SEEN = {"bookshelf"}                  # its rubric was read while finding out how MUSE is scored: never in the sample
NO_LOFT = "no PHLASMA verb lofts a wall through wavy sections"


def box(x, y, z):
    return {"prim": "box", "size": [x[1] - x[0], y[1] - y[0], z[1] - z[0]], "at": [(x[0] + x[1]) / 2, (y[0] + y[1]) / 2, (z[0] + z[1]) / 2]}


def cut(a, *rest):
    return {"op": "cut", "items": [a, *rest]}


def boards(parts, joints, r, depth, through=()):
    """{name: (x, y, z) ranges} -> trees with a dowel hole in both boards of every touching pair whose names match a joint; `through`: (name word, axis) drilled right through"""
    holes = {n: [] for n in parts}
    rot = ([0, 90, 0], [90, 0, 0], [0, 0, 0])
    names = list(parts)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if not any((p in a and q in b) or (p in b and q in a) for p, q in joints):
                continue
            A, B = parts[a], parts[b]
            for k in range(3):
                face = next((f for f, g in ((A[k][1], B[k][0]), (A[k][0], B[k][1])) if abs(f - g) < 1e-9), None)
                lap = [(max(A[j][0], B[j][0]), min(A[j][1], B[j][1])) for j in range(3)]
                if face is None or any(lap[j][1] - lap[j][0] < 4 * r for j in range(3) if j != k):
                    continue
                at = [face if j == k else sum(lap[j]) / 2 for j in range(3)]
                for n in (a, b):
                    h = 2 * depth if not any(w in n and k == ax for w, ax in through) else 2 * (parts[n][k][1] - parts[n][k][0]) + 2
                    holes[n].append({"prim": "cylinder", "r": r, "h": h, "centre": True, "rot": rot[k], "at": at})
    return {n: cut(box(*p), *holes[n]) if holes[n] else box(*p) for n, p in parts.items()}


SIDES = (("right", 1), ("left", -1))


def frame(w, d, h, bw, bt):
    """four uprights: bw across X, bt across Y, outside faces at w and d"""
    return {f"{s}_{e}_upright": (tuple(sorted((i * w / 2, i * (w / 2 - bw)))), tuple(sorted((j * d / 2, j * (d / 2 - bt)))), (0, h)) for s, i in SIDES for e, j in (("front", -1), ("back", 1))}


def slats(name, n, bw, gap, x, z):
    y0 = -(n * bw + (n - 1) * gap) / 2
    return {f"{name}_{k + 1:02d}": (x, (y0 + k * (bw + gap), y0 + k * (bw + gap) + bw), z) for k in range(n)}


def coat_rack():
    p = frame(530, 360, 1700, 30, 10)
    for s, i in SIDES:
        for n, z in (("bottom_rail", (15, 45)), ("top_rail", (1670, 1700)), ("shelf_rail", (120, 150))):
            p[f"{s}_{n}"] = ((i * 250 - 5, i * 250 + 5), (-170, 170), z)
    for lv, z in (("upper", 1500), ("lower", 1200)):
        for e, y in (("front", -175), ("back", 175)):
            p[f"{lv}_{e}_cross"] = ((-235, 235), (y - 5, y + 5), (z - 15, z + 15))
    p.update(slats("shelf_slat", 9, 30, 7, (-265, 265), (150, 160)))
    return boards(p, [("upright", "rail"), ("upright", "cross"), ("slat", "shelf_rail")], 1, 3)


def shoe_rack():
    p = frame(600, 280, 490, 25, 10)
    for s, i in SIDES:
        x = (i * 287.5 - 5, i * 287.5 + 5)
        p[f"{s}_bottom_rail"] = (x, (-130, 130), (15, 40))
        for t in (1, 2, 3):
            p[f"tier_{t}_{s}_rail"] = (x, (-130, 130), (130 * t - 25, 130 * t))
        p[f"{s}_top_rail"] = ((i * 287.5 - 12.5, i * 287.5 + 12.5), (-140, 140), (490, 500))
    for t in (1, 2, 3):
        p.update(slats(f"tier_{t}_slat", 8, 25, 8, (-300, 300), (130 * t, 130 * t + 10)))
    return boards(p, [("upright", "rail"), ("slat", "tier")], 1, 3, [("upright", 1), ("slat", 2), ("top_rail", 2)])


def workbench():
    """13 shelf slats of 40 at the stated gap of 5 are 580 deep and the legs leave 572: the shelf uses a gap of 4, inside the stated 2 to 10"""
    p = {n.replace("upright", "leg"): v for n, v in frame(1200, 600, 850, 40, 14).items()}
    for s, i in SIDES:
        for n, z in ((f"{s}_under_top_rail", (810, 850)), (f"{s}_bottom_rail", (30, 70)), (f"{s}_shelf_rail", (160, 200))):
            p[n] = ((i * 580 - 7, i * 580 + 7), (-286, 286), z)
    for n, y, z in (("back_bottom_cross", (286, 300), (30, 70)), ("front_bottom_cross", (-300, -286), (30, 70)), ("back_brace_cross_rail", (286, 300), (430, 470))):
        p[n] = ((-560, 560), y, z)
    p.update(slats("top_slat", 13, 40, 5, (-600, 600), (850, 864)))
    p.update(slats("shelf_slat", 13, 40, 4, (-600, 600), (200, 214)))
    return boards(p, [("leg", "rail"), ("leg", "cross"), ("top_slat", "under_top"), ("shelf_slat", "shelf_rail")], 1.5, 4)


def stool_hex():
    size = lambda z: 14.5 - 2 * z / 438
    trap = [[-14.5, 0], [14.5, 0], [12.5, 438], [-12.5, 438]]
    at = {"leg_01": (-90, -90), "leg_02": (90, -90), "leg_03": (-90, 90), "leg_04": (90, 90)}
    leg = lambda c: {"op": "intersect", "items": [{"prim": "extrude", "outline": trap, "h": 40, "rot": [90, 0, 0], "at": [c[0], c[1] + 20, 0]},
                                                  {"prim": "extrude", "outline": trap, "h": 40, "rot": [90, 90, 0], "at": [c[0] - 20, c[1], 0]}]}
    bite, tenons, out = size(166) - 8, {n: [] for n in at}, {}
    for k, (a, b) in enumerate((("leg_01", "leg_02"), ("leg_02", "leg_04"), ("leg_04", "leg_03"), ("leg_03", "leg_01"))):
        ax = 0 if at[a][1] == at[b][1] else 1
        other = at[a][1 - ax]
        bar = lambda half, w, h: box(*([(-half, half), (other - w / 2, other + w / 2)][::1 if ax == 0 else -1]), (166 - h / 2, 166 + h / 2))
        tenon = bar(90 - bite, 6, 9)
        out[f"stretcher_{k + 1:02d}"] = {"op": "union", "items": [cut(bar(90, 10, 15), leg(at[a]), leg(at[b])), tenon]}
        for n in (a, b):
            tenons[n].append(tenon)
    top = {n: box((c[0] - 4.5, c[0] + 4.5), (c[1] - 4.5, c[1] + 4.5), (438, 446)) for n, c in at.items()}
    for n, c in at.items():
        out[n] = {"op": "union", "items": [cut(leg(c), *tenons[n]), {**top[n], "size": [9, 9, 9], "at": [c[0], c[1], 441.5]}]}
    hexagon = [[184 * math.cos(math.radians(60 * k)), 184 * math.sin(math.radians(60 * k))] for k in range(6)]
    out["seat_panel"] = cut({"prim": "extrude", "outline": hexagon, "h": 16, "at": [0, 0, 438]}, *top.values())
    return out


def business_card_holder():
    """the stated slot depth equals the stated height, which leaves no floor: the slot stops 5 mm above the desk"""
    a = math.radians(15)
    return {"card_holder_body": cut(box((-52, 52), (-10, 10), (0, 25)), {"prim": "box", "size": [94, 8, 40], "rot": [-15, 0, 0], "at": [0, -2.6 + 20 * math.sin(a), 5 + 20 * math.cos(a)]})}


def toothbrush_holder():
    outer = [[math.copysign(100 * abs(math.cos(t)) ** .5, math.cos(t)), 40 + math.copysign(40 * abs(math.sin(t)) ** .5, math.sin(t))] for t in (2 * math.pi * k / 72 for k in range(72))]
    inner = [[-84, 6], [84, 6], [84, 74], [-84, 74]]
    return {"toothbrush_holder_body": cut({"prim": "extrude", "outline": outer, "holes": [inner], "h": 100, "rot": [90, 0, 0], "at": [0, 50, 0]},
                                          *({"prim": "cylinder", "r": 15, "h": 100, "at": [x, 0, -10]} for x in (-45, 45)), *({"prim": "sphere", "r": 18, "at": [x, 0, 40]} for x in (-96, 96)))}


def vase_amphora_soft():
    key = [(0, 22), (.1, 27), (.3, 35), (.5, 40), (.65, 38), (.8, 26), (.9, 19), (.96, 20), (1, 23)]
    r = lambda u: next(a[1] + (b[1] - a[1]) * (1 - math.cos(math.pi * (u - a[0]) / (b[0] - a[0]))) / 2 for a, b in zip(key, key[1:]) if u <= b[0] + 1e-9)
    z = [k / 36 for k in range(37)]
    profile = [[0, 0]] + [[r(u), 234 * u] for u in z] + [[r(u) - 2.5, 234 * u] for u in reversed(z) if 234 * u > 4] + [[r(4 / 234) - 2.5, 4], [0, 4]]
    return {"vase_body": {"prim": "revolve", "profile": profile}}


JOBS = {f.__name__: f for f in (business_card_holder, coat_rack, shoe_rack, stool_hex, toothbrush_holder, vase_amphora_soft, workbench)}


def main():
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    a = argparse.ArgumentParser()
    for k in ("--data", "--code", "--out"):
        a.add_argument(k, required=True)
    a.add_argument("--grader-python", default=sys.executable)
    o = a.parse_args()
    ids = sorted(json.loads(x)["case_id"] for x in open(os.path.join(o.data, "metadata.jsonl")))
    rows = []
    for c in sorted(random.Random(SEED).sample([x for x in ids if x not in SEEN], N)):
        if c not in JOBS:
            rows.append({"case": c, "made": False, "why": NO_LOFT})
            print(rows[-1], flush=True)
            continue
        d = os.path.abspath(os.path.join(o.out, c))
        job = {"name": c, "units": "mm", "kind": "assembly", "parts": [{"name": n, "tree": t} for n, t in JOBS[c]().items()], "_dir": d}
        r = run_verb("cad", "build", VERBS["build"], job, d, echo=False)
        row = {"case": c, "made": bool(r.get("outputs", {}).get("step")), "phlasma": r["status"], "failed": r.get("failed_checks"), "error": r.get("error")}
        if row["made"]:
            code = ("import json, sys; from pathlib import Path; from judge_system.geometry_metrics import evaluate_interpenetration as e; import cadquery as cq; s = cq.importers.importStep(sys.argv[1]); "
                    "b = s.val().BoundingBox() if s.solids().size() == 1 else cq.Compound.makeCompound(s.solids().vals()).BoundingBox(); print(json.dumps({**e(Path(sys.argv[1]), Path(sys.executable)), 'bbox': [round(v, 1) for v in (b.xlen, b.ylen, b.zlen)]}))")
            g = subprocess.run([o.grader_python, "-c", code, r["outputs"]["step"]], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": os.path.join(o.code, "src")})
            row.update(json.loads(g.stdout.strip().splitlines()[-1]) if g.returncode == 0 else {"grader_error": g.stderr[-400:]})
            spec = open(os.path.join(o.data, "cases", c, "design_description.md")).read()
            row["planned"] = int(re.search(r"Planned Component Quantity\s+(\d+)", spec)[1])
            row["stated_size"] = [float(v) for v in re.search(r"Approx\. ([\d.]+) mm × ([\d.]+) mm × ([\d.]+)", spec).groups()]
        rows.append(row)
        print(row, flush=True)
    json.dump(rows, open(os.path.join(o.out, "results.json"), "w"), indent=1)
    print("interpenetration free:", sum(r.get("interpenetration_free") is True for r in rows), "of", len(rows))


if __name__ == "__main__":
    main()
