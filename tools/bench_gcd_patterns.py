"""Pattern-side checks of phlasma/garment/truth_check.py on real sewing patterns: GarmentCodeData v2 (Korosteleva et al., ECCV 2024, CC BY 4.0,
https://doi.org/10.3929/ethz-b-000690432; 368 GB in all, so only the head of batch 0 is streamed). Nothing of it is stored in this repo.

Fetch (share token is the public one in the record's ethz.libdrive.url field):
    curl -u 4UtC8smtLOGwKoZ: -r 0-419430399 https://libdrive.ethz.ch/public.php/webdav/GarmentCodeData_v2/garments_5000_0/default_body/data.tar.gz -o default.tgz
then unpack the *_specification.json files of the truncated archive into one folder (tarfile stream mode, stop at the read error).

    PYTHONPATH=. python3 tools/bench_gcd_patterns.py DIR [--build]

For every pattern: outline and seam lengths as drawn, then planted errors whose truth is known by construction."""
import argparse
import copy
import glob
import json
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from phlasma.garment import truth_check as G  # noqa: E402


def curve(a, b, c, n=12):
    """edge a -> b in cm, with GarmentCode's curvature record"""
    if not c:
        return np.array([a])
    e, t = b - a, np.linspace(0, 1, n, endpoint=False)[:, None]
    if c["type"] == "circle":
        R, large, right = c["params"]
        L = np.linalg.norm(e)
        h = np.sqrt(max(R * R - L * L / 4, 0.0))
        nrm = np.array([-e[1], e[0]]) / L
        m = (a + b) / 2 + nrm * h * (1 if bool(large) != bool(right) else -1)
        t0, t1 = np.arctan2(*(a - m)[::-1]), np.arctan2(*(b - m)[::-1])
        if right and t1 < t0:
            t1 += 2 * np.pi
        if not right and t1 > t0:
            t1 -= 2 * np.pi
        th = t0 + (t1 - t0) * t[:, 0]
        return m + R * np.c_[np.cos(th), np.sin(th)]
    q = [a] + [a + p[0] * e + p[1] * np.array([-e[1], e[0]]) for p in c["params"]] + [b]
    q = np.array(q)
    while len(q) > 1:
        q = q[:-1, None] * (1 - t) + q[1:, None] * t if q.ndim == 2 else q[:-1] * (1 - t) + q[1:] * t
    return q[0]


def to_job(d):
    p = d["pattern"]
    f = 1000.0 / d["properties"]["units_in_meter"]
    names, P = list(p["panels"]), []
    for n in names:
        q = p["panels"][n]
        V = np.array(q["vertices"], float)
        pts, last = [], None
        for e in q["edges"]:
            i, j = e["endpoints"]
            assert last is None or last == i, "edge loop is not in order"
            last = j
            c = curve(V[i], V[j], e.get("curvature"))
            pts += [[float(x * f), float(y * f), 0 if k == 0 else 1] for k, (x, y) in enumerate(c)]
        P.append(dict(name=n, points=pts))
    S = [dict(a=names.index(s[0]["panel"]), la=s[0]["edge"], a0=0.0, a1=1.0, b=names.index(s[1]["panel"]), lb=s[1]["edge"], b0=1.0, b1=0.0) for s in p["stitches"]]
    # the dataset does not say which end meets which, so each pair is given the face-up direction: the seam_direction check says nothing here
    up = [G.Piece(q).area2 > 0 for q in P]
    for s in S:
        if up[s["a"]] != up[s["b"]]:
            s["b0"], s["b1"] = 0.0, 1.0
    return dict(patterns=P, seams=S)


def spec_of(job, ease=False):
    n = [p["name"] for p in job["patterns"]]
    P = [G.Piece(p) for p in job["patterns"]]
    rows = []
    for s in job["seams"]:
        r = [n[s["a"]], n[s["b"]], "seam"]
        if ease:
            la, lb = P[s["a"]].length(s["la"]), P[s["b"]].length(s["lb"])
            if abs(la - lb) > max(3.0, 0.01 * max(la, lb)):
                e = 100 * (la / lb - 1)
                r.append({"ease_pct": [e - 1, e + 1]})
        rows.append(r)
    return dict(pieces={a: {} for a in n}, seams=rows)


def plants(job, rng):
    yield "as drawn", "good", job
    j = copy.deepcopy(job)
    k = rng.randrange(len(j["patterns"]))
    j["patterns"].pop(k)
    j["seams"] = [dict(s, a=s["a"] - (s["a"] > k), b=s["b"] - (s["b"] > k)) for s in j["seams"] if k not in (s["a"], s["b"])]
    yield "panel missing", "bad", j
    j = copy.deepcopy(job)
    for p in j["patterns"]:
        p["points"] = [[x / 10, y / 10, f] for x, y, f in p["points"]]
    yield "cm read as mm", "bad", j
    j = copy.deepcopy(job)
    p = j["patterns"][rng.randrange(len(j["patterns"]))]
    p["points"] = [[x, y * 1.05, f] for x, y, f in p["points"]]
    yield "one panel 5 % taller", "bad", j
    j = copy.deepcopy(job)
    s = rng.sample(range(len(j["seams"])), 2)
    a, b = (j["seams"][i] for i in s)
    a["b"], a["lb"], b["b"], b["lb"] = b["b"], b["lb"], a["b"], a["lb"]
    yield "two seams swap partners", "bad", j
    j = copy.deepcopy(job)
    j["seams"].pop(rng.randrange(len(j["seams"])))
    yield "one seam forgotten", "bad", j


def main():
    a = argparse.ArgumentParser()
    a.add_argument("dir")
    a.add_argument("--build", action="store_true", help="also run phlasma.garment.pattern.build (h = 20 mm) on every pattern as drawn")
    a.add_argument("--limit", type=int)
    o = a.parse_args()
    fs = sorted(glob.glob(os.path.join(o.dir, "*_specification.json")))[: o.limit]
    mm, pct, unstated, tally, skipped, built, uneven, missed = [], [], 0, {}, 0, 0, 0, {}
    for f in fs:
        try:
            job = to_job(json.load(open(f)))
        except (json.JSONDecodeError, AssertionError, KeyError) as e:
            skipped += 1
            print("skipped", os.path.basename(f), type(e).__name__, e)
            continue
        P = [G.Piece(p) for p in job["patterns"]]
        for s in job["seams"]:
            la, lb = P[s["a"]].length(s["la"]), P[s["b"]].length(s["lb"])
            mm.append(abs(la - lb))
            pct.append(100 * abs(la - lb) / max(la, lb))
        unstated += G.check_pattern(job, spec_of(job))["seam_lengths"]["status"] == "fail"
        sp = spec_of(job, ease=True)
        for name, truth, j in plants(job, random.Random(os.path.basename(f))):
            c = G.check_pattern(j, sp)
            bad = [k for k, v in c.items() if v["status"] == "fail"]
            t = tally.setdefault(name, dict(truth=truth, n=0, flagged=0, by={}))
            t["n"] += 1
            t["flagged"] += bool(bad)
            for k in bad:
                t["by"][k] = t["by"].get(k, 0) + 1
            if bool(bad) != (truth == "bad"):
                missed.setdefault(name, []).append((os.path.basename(f)[:15], {k: c[k] for k in bad}))
        if o.build:
            from phlasma.garment import pattern
            r = pattern.build(job, h=0.02, log=lambda *a, **k: None)
            built += 1
            uneven += any(q["na"] != q["nb"] for q in r["seam_report"])
    mm, pct = np.array(mm), np.array(pct)
    print(f"{len(fs)} patterns, {skipped} skipped, {len(mm)} seams")
    print("seam length difference mm: p50 %.3f p75 %.3f p90 %.2f p95 %.2f p99 %.1f max %.0f" % tuple(np.percentile(mm, (50, 75, 90, 95, 99, 100))))
    print("share of seams over max(3 mm, 1 %%): %.2f %%; over max(3 mm, 4 %%): %.2f %%" % (100 * ((mm > 3) & (pct > 1)).mean(), 100 * ((mm > 3) & (pct > 4)).mean()))
    print("seams by length difference, %%: 0-1: %.1f, 1-5: %.1f, 5-15: %.1f, 15-50: %.1f, over 50: %.1f (share of all seams)" % tuple(100 * ((pct >= a) & (pct < b)).mean() for a, b in ((0, 1), (1, 5), (5, 15), (15, 50), (50, 101))))
    print(f"patterns whose ease would have to be stated: {unstated} of {len(fs) - skipped}")
    for k, t in tally.items():
        print(f"{k:26s} {t['truth']:4s} flagged {t['flagged']}/{t['n']}  {t['by']}")
    for k, v in missed.items():
        print("wrong:", k, len(v), str(v[:3])[:600])
    if o.build:
        print(f"pattern.build: {built} built, {uneven} with a seam whose two sides got different vertex counts")


if __name__ == "__main__":
    main()
