"""Do the zips and pocket welts still run straight on the draped coat?

Seam gap, stretch and body contact all pass on a front that has buckled, yet a zip that bends into an S or a bowed welt is the
first thing an eye sees. Each zip (job `hardware` of kind zip) and each pocket_welt piece that is straight in the flat pattern is
followed through the draped cloth. Three numbers, all as a share of its length:
  wiggle    farthest distance from the best parabola through it: a body bends a zip into one smooth arc, a buckle adds an S
  shortfall how much shorter its end-to-end distance is than its length
  bow       farthest distance from the straight line between its best-fit ends; judged only on zips of 300 mm or more, which
            hang down the front (a short one may follow the chest or an elbow)

Limits (chosen from one coat, ikiya-parts-n2-1, 1 Jan 2027): two runs that hung straight against two whose right front
buckled. Worst straight run: zip wiggle 2.9 %, zip shortfall 2.3 %, welt shortfall 0.9 %. The bad runs: hand zip 4.3-5.9 % and
3.2-4.3 %, one welt 1.4 %. Main zip bow: 0.6 % straight (1.4 % on another coat, ikiya_lapel_v34), 2.5 and 4.1 % bad. They sit between the two and rest on that little evidence.
Three runs of ikiya_lapel_v34 (old solver, new solver, new solver with a 1.5 % smaller step) bow its front zip 1.4, 2.3 and 1.9 %, so on
that coat a result near the 2 % line is within run-to-run variation: look at the picture before acting on it.
"""
import numpy as np

ZIP_WIGGLE, ZIP_SHORT, WELT_SHORT, ZIP_BOW, LONG = 0.04, 0.03, 0.011, 0.02, 0.3


def _carry(uv, T, X, P):
    """Draped places of pattern points P (m) in a piece with triangles T; points off the piece (past half a triangle) are dropped."""
    A, B, C = uv[T[:, 0]], uv[T[:, 1]], uv[T[:, 2]]
    den = (B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1])
    den = np.where(np.abs(den) < 1e-14, np.inf, den)
    d = P[:, None] - A[None]
    u = (d[..., 0] * (C - A)[:, 1] - (C - A)[:, 0] * d[..., 1]) / den
    v = ((B - A)[:, 0] * d[..., 1] - d[..., 0] * (B - A)[:, 1]) / den
    low = np.minimum(np.minimum(u, v), 1 - u - v)
    k, r = low.argmax(1), np.arange(len(P))
    u, v, ok = u[r, k], v[r, k], low[r, k] > -0.5
    return ((1 - u - v)[:, None] * X[T[k, 0]] + u[:, None] * X[T[k, 1]] + v[:, None] * X[T[k, 2]])[ok]


def measure(Y):
    """(wiggle, shortfall, bow) of a draped line of points, as shares of its length."""
    t = np.linspace(-1, 1, len(Y))
    A = np.c_[np.ones_like(t), t, t * t]
    L = np.linalg.norm(np.diff(Y, axis=0), axis=1).sum()
    far = [float(np.linalg.norm(Y - B @ np.linalg.lstsq(B, Y, rcond=None)[0], axis=1).max() / L) for B in (A, A[:, :2])]
    return far[0], float(1 - np.linalg.norm(Y[-1] - Y[0]) / L), far[1]


def check(patterns, hardware, X, uv, tris, piece):
    """{"pass", "worst", "lines": [...]}; None when the job has no straight zip or welt."""
    lines = []
    for h in hardware or []:
        P = np.asarray(h.get("pts") or [], float).reshape(-1, 2) / 1000.0
        if h.get("kind") != "zip" or len(P) < 2:
            continue
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        if s[-1] < 0.05 or np.linalg.norm(P[-1] - P[0]) < 0.995 * s[-1]:  # short, or curved by design
            continue
        for i, p in enumerate(patterns):
            if p.get("base") == h["piece"] and p.get("side") == h.get("side"):
                t = np.linspace(0, s[-1], max(8, int(s[-1] / 0.006)))
                Q = np.c_[np.interp(t, s, P[:, 0]), np.interp(t, s, P[:, 1])]
                if p.get("side") == "R":  # hardware is written for the left piece; right pieces are its mirror
                    Q[:, 0] *= -1
                lines.append((h.get("name") or f"{h['piece']} zip", p["name"], i, Q, ZIP_WIGGLE, ZIP_SHORT))
    for i, p in enumerate(patterns):
        if p.get("base") == "pocket_welt":
            U = uv[piece == i]
            c = U.mean(0)
            d = np.linalg.svd(U - c, full_matrices=False)[2][0]
            a = (U - c) @ d
            lines.append(("welt", p["name"], i, c + np.linspace(a.min() * 0.95, a.max() * 0.95, 20)[:, None] * d, ZIP_WIGGLE, WELT_SHORT))
    out = []
    for name, pc, i, Q, lw, ls in lines:
        Y = _carry(uv, tris[piece[tris[:, 0]] == i], X, Q)
        if len(Y) < 0.8 * len(Q):  # the line is not on this piece: say so, don't judge it
            out.append({"line": name, "piece": pc, "pass": False, "why": "the line lies off its piece"})
            continue
        w, s, b = measure(Y)
        lb = ZIP_BOW if name != "welt" and np.linalg.norm(Q[-1] - Q[0]) >= LONG else np.inf
        out.append({"line": name, "piece": pc, "wiggle_pct": round(w * 100, 2), "shortfall_pct": round(s * 100, 2), "bow_pct": round(b * 100, 2),
                    "pass": bool(w < lw and s < ls and b < lb)})
    if not out:
        return None
    bad = [f"{r['line']} on {r['piece']}" for r in out if not r["pass"]]
    return {"pass": not bad, "bent": bad, "lines": out}
