"""Random round parts through the lathe planner. What passes is checked again by the point sampling of break_turn.py. One line per part: pass, refused (because), or FAIL. Usage: fuzz_turn.py SEED COUNT [jobs]. Simulation only."""
import math
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor

sys.path[:0] = [__file__.rsplit("/", 2)[0], __file__.rsplit("/", 1)[0]]


def outline(rng):
    """-> (points (z, r), threads): steps, chamfers, cones, balls left out, grooves, bores from either end"""
    D = rng.choice([12, 16, 20, 25, 30, 40, 55, 80, 120])
    L = round(D * rng.uniform(0.25, 2.2), 1)
    n, z, out, thr = rng.randint(1, 4), 0.0, [], []
    cuts = sorted(round(rng.uniform(0.12, 0.88) * L, 1) for _ in range(n - 1))
    ends = [*cuts, L]
    R = [round(D / 2 * rng.uniform(0.45, 1.0), 1) for _ in range(n)]
    R[rng.randrange(n)] = D / 2
    for i, (e, r) in enumerate(zip(ends, R)):
        if e - z < 1.5:
            continue
        c = rng.choice([0, 0, 0.5, 1.0]) if e - z > 4 else 0
        kind = rng.random()
        if kind < 0.15 and out:
            out += [(-z, out[-1][1]), (-e, r)]
        else:
            first = not out
            out += [(-z, r - c), (-z - c, r)] if c and (first or r - c > out[-1][1]) else [(-z, r)]
            if kind > 0.75 and e - z > 8 and r > 6:
                w, d, a = rng.choice([1.1, 1.6, 2, 3, 4.5]), round(rng.uniform(0.5, 2.5), 1), z + (e - z) * 0.4
                out += [(-a, r), (-a, r - d), (-a - w, r - d), (-a - w, r)]
            last = e == L
            out += [(-e + c, r), (-e, r - c)] if c and last else [(-e, r)]
        z = e
    rmin = min(r for _, r in out)
    bore, k = [], rng.random()
    if k < 0.7 and rmin > 4:
        a = round(rng.uniform(1.5, rmin - 2), 1)
        if k < 0.25:
            bore = [(-L, a), (0, a)]
        elif k < 0.45:
            b, m = round(rng.uniform(1.5, rmin - 2), 1), round(L * rng.uniform(0.3, 0.7), 1)
            bore = [(-L, a), (-m, a), (-m, b), (0, b)]
        elif k < 0.6:
            m = round(L * rng.uniform(0.3, 0.8), 1)
            bore = [(-L, 0), (-m, 0), (-m, a), (0, a)]
        elif a > 5 and L > 12:
            m, w = L * 0.35, rng.choice([1.5, 2.2, 3, 5])
            bore = [(-L, a), (-m - w, a), (-m - w, a + 1.2), (-m, a + 1.2), (-m, a), (0, a)]
    pts = [(-z, r) for z, r in [(-z, r) for z, r in out]] + (bore or [(-L, 0), (0, 0)])
    clean = []
    for p in pts:
        if not clean or math.dist(clean[-1], p) > 1e-6:
            clean.append(p)
    return clean, L, D


def one(a):
    seed, i = a
    from build123d import Axis, GeomType, Polyline, fillet, make_face, revolve
    from shapely import affinity
    from shapely.geometry import Polygon
    import numpy as np
    from phlasma.cad import turn as U, turn_sim as S
    rng, t0 = random.Random(1000 * seed + i), time.time()
    while True:
        pts, L, D = outline(rng)
        P = Polygon(pts)
        if P.is_valid and P.area > 5 and not P.buffer(-0.7).is_empty and P.buffer(-0.7).geom_type == "Polygon":
            break
    s = revolve(make_face(Polyline(*pts, close=True)), axis=Axis.X)
    if rng.random() < 0.3:
        try:
            f = fillet(s.edges().filter_by(GeomType.CIRCLE), 0.4)
            s = f if f.is_valid and abs(f.volume / s.volume - 1) < 0.1 else s
        except Exception:                                           # noqa: BLE001 - a fillet that does not fit: the part stays sharp
            pass
    g = rng.choice(["aluminium", "mild steel", "stainless steel", "brass", "titanium"])
    o, w, off = U.find_axis(s)
    p = U.exact_outline(s, o, w)
    x = p.bounds[2]
    p, o = affinity.translate(p, -x, 0), o + x * w
    T = []
    for z0, z1, r, outside in U.cylinders(p):
        if z1 - z0 > 8 and r > 3 and not T and rng.random() < 0.3:
            P_ = rng.choice([1.0, 1.5]) if r > 6 else 1.0
            at = o + 0.5 * (z0 + z1) * w + r * U.across(w)
            T = [{"thread": f"M{2 * r + (0 if outside else P_):.2f}x{P_}", "outside": outside, "at": list(at), "length_mm": rng.choice([None, round(0.6 * (z1 - z0), 1)])}]
    v, tr = s.tessellate(0.001, 0.08)
    m, d = S.roundness(np.array([tuple(q) for q in v])[np.array(tr)], o, w)
    try:
        R = U.solve(p, U.read_threads(T, p, o, w, L), g, m)
        from break_turn import sampled
        from phlasma.cad import turn_post as tp
        P, J, turned = R
        number = {t["no"]: k for k, t in P["tools"].items()}
        off = sampled([{**q, "moves": tp.read(J["programs"][("linuxcnc", k)], "linuxcnc", number)} for k, q in enumerate(P["setups"])], P, S.turned_over(m, -m.bounds[0]) if turned else m)
        r = f"pass      {len(P['tools'])} tools" if not sum(off) else f"FAIL      the point check disagrees: {off}"
    except U.No as e:
        r = ("FAIL      " if e.because == "planner" else "refused   ") + f"{e.because}: {e.text[:230]}"
    except Exception as e:                                          # noqa: BLE001 - one broken part must not hide the others
        r = f"FAIL      {type(e).__name__}: {e}"
    return i, D, round(L, 1), g, T[0]["thread"] + (" out" if T[0]["outside"] else " in") if T else "-", round(time.time() - t0, 1), r


if __name__ == "__main__":
    seed, n = int(sys.argv[1]), int(sys.argv[2])
    with ProcessPoolExecutor(int(sys.argv[3]) if len(sys.argv) > 3 else 4) as ex:
        R = []
        for r in ex.map(one, [(seed, i) for i in range(n)]):
            R.append(r)
            print(*r, flush=True)
    print({k: sum(r[-1].startswith(k) for r in R) for k in ("pass", "refused", "FAIL")})
