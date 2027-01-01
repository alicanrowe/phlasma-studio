"""Compare finished drapes of one garment (same job, same h): the three checks' raw numbers, distance per piece,
layering and collar / lapel shape.

    python tools/compare_drapes.py REF_RUN RUN [RUN ...] [--json out.json]

Each RUN is a drape output folder (garment_state.npz, mannequin.obj, log.jsonl). Distances are vertex to same vertex, with no
alignment (the body is the same), in mm. Collar / lapel shape is read on pieces named collar_stand_*, collar_fall_*, lapel_*.
"""
import argparse
import json
import os

import numpy as np
from scipy.spatial import cKDTree

LAYERS = [("front_R", "front_L"), ("lapel_L", "front_L"), ("lapel_R", "front_R"), ("collar_fall_L", "collar_stand_L"),
          ("collar_fall_R", "collar_stand_R"), ("pocket_D_L", "front_L"), ("pocket_flap_L", "front_L")]


def crossings(X, tris, piece, a, b):
    """number of mesh edges of piece a that pass through a triangle of piece b (an overlapping layer worn through)"""
    Ta, Tb = tris[piece[tris[:, 0]] == a], tris[piece[tris[:, 0]] == b]
    E = np.unique(np.sort(np.vstack([Ta[:, [0, 1]], Ta[:, [1, 2]], Ta[:, [2, 0]]]), 1), axis=0)
    P, D = X[E[:, 0]], X[E[:, 1]] - X[E[:, 0]]
    c = X[Tb].mean(1)
    R = np.linalg.norm(X[Tb] - c[:, None], axis=2).max() + np.linalg.norm(D, axis=1).max() / 2
    near = cKDTree(c).query_ball_point(P + D / 2, R)
    e = np.repeat(np.arange(len(E)), [len(n) for n in near])
    if not len(e):
        return 0
    t = np.concatenate([np.asarray(n, int) for n in near if len(n)])
    A, u, v = X[Tb[t, 0]], X[Tb[t, 1]] - X[Tb[t, 0]], X[Tb[t, 2]] - X[Tb[t, 0]]
    h = np.cross(D[e], v)
    det = (u * h).sum(1)
    det = np.where(np.abs(det) < 1e-15, np.inf, det)
    s = P[e] - A
    q = np.cross(s, u)
    b1, b2, r = (s * h).sum(1) / det, (D[e] * q).sum(1) / det, (v * q).sum(1) / det
    hit = np.isfinite(det) & (b1 >= 0) & (b2 >= 0) & (b1 + b2 <= 1) & (r > 1e-3) & (r < 1 - 1e-3)
    return int(len(np.unique(e[hit])))


def outside_share(X, piece, a, b, body, reach=0.02):
    """% of piece a's vertices within `reach` of piece b that lie further from the body than the b vertex beside them"""
    A, B = X[piece == a], X[piece == b]
    d, j = cKDTree(B).query(A)
    ok = d < reach
    if not ok.any():
        return None
    V, _ = body
    P = B[j[ok]]
    n = P - V[cKDTree(V).query(P)[1]]
    return round(float((((A[ok] - P) * n).sum(1) > 0).mean() * 100), 1)



def collar(X, uv, piece, names):
    """per side and station (cb: centre back, mid: side of the neck, end: by the gorge): height of the stand's top edge over
    its neck seam [mm], and the fold: angle [deg] between going up the stand and going out along the fall (0 = the fall
    stands straight up, 180 = folded flat); plus the collar's peak height over the neck seam at centre back"""
    out, peak = {}, []
    for s in "LR":
        if f"collar_stand_{s}" not in names or f"collar_fall_{s}" not in names:
            return {}
        st, fa = (piece == names.index(f"collar_{k}_{s}") for k in ("stand", "fall"))
        for nm, t0, t1 in (("cb", 0.0, 0.17), ("mid", 0.42, 0.58), ("end", 0.83, 1.0)):
            def strip(m, hi):  # mean position of the top or bottom fifth of the piece at this station
                u, x = uv[m], X[m]
                f = np.abs(u[:, 0]) / np.abs(u[:, 0]).max()
                k = (f >= t0) & (f <= t1)
                lo_, hi_ = u[k, 1].min(), u[k, 1].max()
                c = u[k, 1] > hi_ - 0.25 * (hi_ - lo_) if hi else u[k, 1] < lo_ + 0.25 * (hi_ - lo_)
                return x[k][c].mean(0)
            a, b, c, d = strip(st, False), strip(st, True), strip(fa, True), strip(fa, False)
            p, q = b - a, d - c
            cos = p @ q / max(np.linalg.norm(p) * np.linalg.norm(q), 1e-12)
            out[f"stand_{nm}_{s}_mm"] = round(float(p[2] * 1000), 1)
            out[f"fold_{nm}_{s}_deg"] = round(float(np.degrees(np.arccos(np.clip(cos, -1, 1)))), 1)
            if nm == "cb":
                peak.append(a[2])
        out[f"peak_{s}_mm"] = round(float((X[st | fa][:, 2].max() - peak[-1]) * 1000), 1)
    return out


def lapel(X, uv, piece, names):
    """per side: how far the lapel stands off the front under it (median and p95 distance to the nearest front vertex, mm)"""
    out = {}
    for s in "LR":
        if f"lapel_{s}" not in names:
            continue
        m = piece == names.index(f"lapel_{s}")
        d = cKDTree(X[piece == names.index(f"front_{s}")]).query(X[m])[0] * 1000
        out[f"lapel_gap_{s}_mm"] = [round(float(np.percentile(d, q)), 1) for q in (50, 95)]
    return out


def load(run):
    z = np.load(os.path.join(run, "garment_state.npz"))
    import trimesh
    b = trimesh.load(os.path.join(run, "mannequin.obj"), process=False)
    names, checks, steps = [], {}, {}
    with open(os.path.join(run, "log.jsonl")) as fh:
        for ln in fh:
            r = json.loads(ln)
            if r["ev"] == "place":
                names.append(r["piece"])
            elif r["ev"] == "checks":
                checks = dict(seam_p95_mm=r["seams_closed"]["p95_mm"], stretch_p95_pct=r["stretch"]["p95_pct"],
                              penetration_pct=r["no_penetration"]["pct"],
                              all_pass=all(r[k]["pass"] for k in ("seams_closed", "stretch", "no_penetration")))
            elif r["ev"] == "steps":
                steps = {k: r[k] for k in ("sew", "pose", "settle", "stopped", "solver_iters")}
    names = names[-(int(z["piece"].max()) + 1):]  # a resumed run logs the placement twice
    return dict(X=z["X"], uv=z["uv"], tris=z["tris"], piece=z["piece"], body=(np.asarray(b.vertices), None), names=names, checks=checks, steps=steps)


def shape(r):
    X, n = r["X"], r["names"]
    out = {**collar(X, r["uv"], r["piece"], n), **lapel(X, r["uv"], r["piece"], n)}
    for a, b in LAYERS:
        if a in n and b in n:
            i, j = n.index(a), n.index(b)
            out[f"{a}>{b}"] = dict(outside_pct=outside_share(X, r["piece"], i, j, r["body"]), crossings=crossings(X, r["tris"], r["piece"], i, j))
    return out


def distance(ref, r):
    if ref["uv"].shape != r["uv"].shape or np.abs(ref["uv"] - r["uv"]).max() > 1e-9:
        raise ValueError("not the same mesh: compare drapes of the same job at the same h")
    d = np.linalg.norm(ref["X"] - r["X"], axis=1) * 1000

    def st(v):
        return [round(float(x), 2) for x in (v.mean(), np.percentile(v, 95), v.max())]
    return {"all": st(d), **{n: st(d[ref["piece"] == i]) for i, n in enumerate(ref["names"])}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ref")
    ap.add_argument("runs", nargs="*")
    ap.add_argument("--json")
    a = ap.parse_args()
    R = {os.path.basename(os.path.normpath(p)): load(p) for p in [a.ref] + a.runs}
    ref = next(iter(R.values()))
    out = {k: dict(checks=r["checks"], steps=r["steps"], distance_mm=distance(ref, r), shape=shape(r)) for k, r in R.items()}
    w = max(len(k) for k in R) + 2
    print("".ljust(32) + "".join(k.rjust(max(w, 24)) for k in R))

    def row(label, f):
        print(label.ljust(32) + "".join(str(f(v)).rjust(max(w, 24)) for v in out.values()))
    for sec in ("checks", "steps", "distance_mm", "shape"):
        print(f"-- {sec}" + (" to the first run: mean, p95, max" if sec == "distance_mm" else ""))
        for k in dict.fromkeys(k for v in out.values() for k in v[sec]):
            row(k, lambda v: list(v[sec][k].values()) if isinstance(v[sec].get(k), dict) else v[sec].get(k, "-"))
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(out, fh, indent=1)


if __name__ == "__main__":
    main()
