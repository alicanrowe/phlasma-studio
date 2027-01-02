"""Damaged lathe programs: does the judge see it? Each good program gets one change (a number, a lost line, another tool, a later start of a thread) and is judged; what it passes is checked again by point sampling that shares no geometry code with it.
Usage: break_turn.py SEED COUNT [jobs]"""
import math
import random
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, __file__.rsplit("/", 2)[0])

PARTS = {
    "shaft": ([(0, 0), (0, 8.5), (-1.5, 10), (-20, 10), (-20, 8), (-23, 8), (-23, 15), (-35, 15), (-35, 0)], [{"thread": "M20x1.5", "outside": True, "at": [-10, 10, 0], "length_mm": None}]),
    "bush": ([(0, 6), (0, 11), (-1, 12), (-20, 12), (-20, 18), (-26, 18), (-26, 8), (-14, 8), (-14, 6)], []),
    "pulley": ([(0, 4), (0, 20), (-3, 20), (-8, 12), (-10, 12), (-15, 20), (-18, 20), (-18, 4)], []),
    "recess": ([(0, 0), (0, 10), (-3, 10), (-3, 14), (0, 14), (0, 20), (-15, 20), (-15, 0)], []),
}


def inside(P, C):
    """points in a convex polygon given anticlockwise"""
    E = np.roll(C, -1, 0) - C
    return ((E[None, :, 0] * (P[:, None, 1] - C[None, :, 1]) - E[None, :, 1] * (P[:, None, 0] - C[None, :, 0])) > 0).all(1)


def taken(P, moves, tools):
    """which points does the cutting edge pass over? A point is inside the moving outline when a stretch of the way satisfies every edge's half plane"""
    gone, at, C = np.zeros(len(P), bool), None, None
    for m in moves:
        if m["type"] == "tool":
            C, at = np.asarray(tools[m["tool"]]["cut"], float), None
            if np.cross(np.append(C[1] - C[0], 0), np.append(C[2] - C[1], 0))[2] < 0:
                C = C[::-1]
            E = np.roll(C, -1, 0) - C
            N = np.column_stack([-E[:, 1], E[:, 0]])                # inward
        if "z" not in m:
            continue
        b = np.array([m["z"], m["r"]])
        if at is not None and m["type"] in ("line", "arc"):
            Q = [at, b]
            if m["type"] == "arc":
                c = np.array(m["c"])
                r, s, e = math.dist(at, c), math.atan2(*(at - c)[::-1]), math.atan2(*(b - c)[::-1])
                w = (e - s) % (2 * math.pi) if m["ccw"] else -((s - e) % (2 * math.pi))
                n = max(2, int(abs(w) * math.sqrt(r / 8e-4)) + 1)
                Q = [c + r * np.array([math.cos(s + w * k / n), math.sin(s + w * k / n)]) for k in range(n + 1)]
            for p, q in zip(Q[:-1], Q[1:]):
                for side in (1, -1):                                # the other side of a turning part comes round too
                    X = P * [1, side] - p
                    a = X @ N.T - (C * N).sum(1)                    # > 0: inside that edge at the start of the move
                    v = N @ (q - p)                                 # how fast it is lost along it
                    with np.errstate(divide="ignore", invalid="ignore"):
                        t = a / v
                    hi = np.where(v > 1e-12, t, np.where(a > 0, np.inf, np.where(v < -1e-12, np.inf, -np.inf))).min(1)
                    lo = np.where(v < -1e-12, t, -np.inf).max(1)
                    gone |= np.minimum(hi, 1) > np.maximum(lo, 0) + 1e-9
        at = b
    return gone


def sampled(S, P, part):
    """-> (deep points lost, outside points left), from points 0.03 mm under and 0.06 mm over the outline"""
    import shapely
    from phlasma.cad import turn_sim as sim
    L, res, st = -part.bounds[0], [], S[0]["stock"]
    for d, want in ((-0.03, False), (0.06, True)):
        g = part.buffer(d, quad_segs=32)
        Q = np.vstack([[q.coords[0] for q in (r.interpolate(x) for x in np.arange(0, r.length, 0.11))] for p in sim.polys(g) for r in (p.exterior, *p.interiors)])
        Q = Q[(Q[:, 1] > 0.02) & np.array(shapely.contains_xy(st, Q[:, 0], Q[:, 1]))]
        gone = np.zeros(len(Q), bool)
        for k, s in enumerate(S):
            R = Q if k == 0 else np.column_stack([-L - Q[:, 0], Q[:, 1]])
            gone |= taken(R, s["moves"], P["tools"])
            if k == 0:
                gone |= (Q[:, 0] < -L - 0.31) if s["saw"] is None else Q[:, 0] < s["saw"]
        res.append(int((gone != want).sum()))
    return res


def damage(rng, text, post):
    """one change -> (text, what was done)"""
    L = text.splitlines()
    cut = [i for i, x in enumerate(L) if re.match(r"G(1|2|3|32|33) ", x)]
    i, k = rng.choice(cut), rng.random()
    if k < 0.15:
        return "\n".join(L[:i] + L[i + 1:]), "line lost: " + L[i]
    if k < 0.25:
        t = [j for j, x in enumerate(L) if re.search(r"\bT\d", x) and not x.startswith("(")]
        if len(t) > 1:
            a, b = rng.sample(t, 2)
            L[a], L[b] = L[b], L[a]
            return "\n".join(L), "two tools swapped"
    if k < 0.35:
        r = rng.choice([j for j, x in enumerate(L) if x.startswith("G0 ")])
        L[r] = re.sub(r"([XZ])(-?[\d.]+)", lambda m: f"{m[1]}{float(m[2]) - rng.choice([1, 3, 8]):.3f}", L[r], count=1)
        return "\n".join(L), "rapid moved: " + L[r]
    W = re.findall(r"([XZRFK])(-?[\d.]+)", L[i])
    a, v = rng.choice(W)
    n = float(v) * rng.choice([0.5, 2, 3]) if a in "FK" else float(v) + rng.choice([-1, 1]) * rng.choice([0.05, 0.1, 0.3, 1, 5])
    L[i] = L[i].replace(a + v, f"{a}{n:.4f}", 1)
    return "\n".join(L), f"{a}{v} -> {n:.3f} in {L[i]}"


def one(a):
    seed, name, n = a
    from build123d import Axis, Polyline, make_face, revolve
    from phlasma.cad import turn as U, turn_post as tp, turn_sim as S
    from phlasma.core.jobs import BadJob
    pts, thr = PARTS[name]
    _, o, w, part, mesh = U.prepare(revolve(make_face(Polyline(*pts, close=True)), axis=Axis.X))
    P, R, turned = U.solve(part, U.read_threads(thr, part, o, w, 0), "aluminium", mesh)
    m = S.turned_over(mesh, -mesh.bounds[0]) if turned else mesh
    number, rng, out = {t["no"]: i for i, t in P["tools"].items()}, random.Random(f"{seed}{name}"), []
    good = [{**s, "moves": tp.read(R["programs"][("linuxcnc", k)], "linuxcnc", number)} for k, s in enumerate(P["setups"])]
    out.append((name, "undamaged", "passed", sampled(good, P, m)))
    for _ in range(n):
        post, k = rng.choice(list(tp.POSTS)), rng.randrange(2)
        text, what = damage(rng, R["programs"][(post, k)], post)
        try:
            bad = [{**s, "moves": tp.read(text if j == k else R["programs"][(post, j)], post, number)} for j, s in enumerate(P["setups"])]
        except (BadJob, KeyError, TypeError) as e:
            out.append((name, what, "not read", str(e)[:60]))
            continue
        J = S.judge(bad, P["tools"], m, P["want"])
        if not J["pass"]:
            out.append((name, what, "caught", [c for c, v in J["checks"].items() if not v["pass"]]))
        else:
            out.append((name, what, "passed", sampled(bad, P, m)))
    return out


if __name__ == "__main__":
    seed, n = int(sys.argv[1]), int(sys.argv[2])
    with ProcessPoolExecutor(int(sys.argv[3]) if len(sys.argv) > 3 else 4) as ex:
        R = [r for q in ex.map(one, [(seed, k, n) for k in PARTS]) for r in q]
    for r in R:
        if r[2] == "passed":
            print(*r)
    missed = [r for r in R if r[2] == "passed" and sum(r[3])]
    print({k: sum(r[2] == k for r in R) for k in ("caught", "not read", "passed")}, "missed", len(missed))
    sys.exit(bool(missed))
