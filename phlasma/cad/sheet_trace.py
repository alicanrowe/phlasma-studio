"""Lines, circles, arrowheads and dimension spans found in the pixels of a drawing, to a fraction of a pixel. Used by read_sheet.py; no model, no training, the same answer every time.

  ink        0 (paper) .. 1 (black). A pixel counts as drawn when it is darker than the paper and not merely the soft edge of a darker neighbour, so pale grey lines count as well as black ones
  curves     the one-pixel skeleton, cut at crossings, then joined again across a crossing or a dash gap wherever two ends point at each other
  lines/arcs the longest pieces of each curve that a line, or else a circle, fits to 0.9 px; pieces of one line or circle are pooled, and the fit is repeated on the darkness-weighted middle of the stroke
  heads      along each line and arc, the width of the ink: an arrowhead is a width that grows steadily and then drops at once. The tip is where the steady growth started
  spans      two heads on one line that point away from each other (or at each other, for a narrow gap): what one dimension measures"""
import math

import numpy as np

TOL = 0.9                 # px a stroke's pixels may lie off the line or circle they are said to belong to


def drawn(ink):
    from scipy import ndimage as nd
    return ink > np.maximum(0.085, 0.38 * nd.maximum_filter(ink, 5))


# ------------------------------------------------------------------------------------------------ curves
def curves(mask, gap=14.0):
    from scipy import ndimage as nd
    from scipy.spatial import cKDTree
    from skimage.morphology import skeletonize
    sk = skeletonize(mask)
    n = nd.convolve(sk.astype(np.uint8), np.ones((3, 3), np.uint8), mode="constant") - 1
    cut = nd.binary_dilation(sk & (n >= 3), np.ones((3, 3)))
    lab, m = nd.label(sk & ~cut, np.ones((3, 3)))
    ys, xs = np.nonzero(lab)
    o = np.argsort(lab[ys, xs], kind="stable")
    ys, xs = ys[o], xs[o]
    at = np.searchsorted(lab[ys, xs], np.arange(1, m + 2))
    parts = []
    for i in range(m):
        p = list(zip(xs[at[i]:at[i + 1]].tolist(), ys[at[i]:at[i + 1]].tolist()))
        if len(p) < 3:
            if len(p) == 2:
                parts.append(np.array(p, float))
            continue
        left = set(p)
        near = lambda q: [(q[0] + a, q[1] + b) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)) if (q[0] + a, q[1] + b) in left]
        q = min(p, key=lambda q: len(near(q)))
        out = []
        while q is not None:
            left.discard(q)
            out.append(q)
            q = next(iter(near(q)), None)
        parts.append(np.array(out, float))
    # join ends that point at each other
    E, T, who = [], [], []
    for i, p in enumerate(parts):
        k = min(len(p) - 1, 9)
        for e, d in ((0, p[0] - p[k]), (1, p[-1] - p[-1 - k])):
            E.append(p[0] if e == 0 else p[-1])
            T.append(d / max(1e-9, np.hypot(*d)))
            who.append((i, e))
    if not parts:
        return []
    E, T, L = np.array(E), np.array(T), np.array([len(p) for p in parts])
    pairs = cKDTree(E).query_pairs(gap, output_type="ndarray")
    if len(pairs):
        a, b = pairs.T
        d = E[b] - E[a]
        r = np.hypot(*d.T)
        u = d / np.maximum(r, 1e-9)[:, None]
        la, lb = L[a // 2], L[b // 2]
        facing = -(T[a] * T[b]).sum(1)
        aim = np.minimum((T[a] * u).sum(1), -(T[b] * u).sum(1))
        lim = np.where(r < 6, math.cos(math.radians(28)), math.cos(math.radians(9)))
        ok = (a // 2 != b // 2) & (facing > lim) & ((aim > 0.85) | (r < 2.5)) & (r < 6 + 0.5 * np.minimum(la, lb))
        cost = r + 30 * (1 - facing) + 15 * (1 - aim)
        link = {}
        for k in np.argsort(np.where(ok, cost, np.inf)):
            if not ok[k]:
                break
            i, j = int(a[k]), int(b[k])
            if i not in link and j not in link:
                link[i], link[j] = j, i
    else:
        link = {}
    done, out = set(), []
    for start in [2 * i + e for i in range(len(parts)) for e in (0, 1) if 2 * i + e not in link] + list(range(2 * len(parts))):
        if start // 2 in done:
            continue
        run, e = [], start
        while e is not None and e // 2 not in done:
            p = parts[e // 2]
            done.add(e // 2)
            run.append(p if e % 2 == 0 else p[::-1])
            e = link.get(e ^ 1)
        out.append(np.concatenate(run))
    return out


# ------------------------------------------------------------------------------------------------ fitting
def fit_line(p):
    c = p.mean(0)
    u = np.linalg.svd(p - c, full_matrices=False)[2][0]
    d = (p - c) @ np.array([-u[1], u[0]])
    return (c, u), np.abs(d)


def fit_circle(p):
    c = p.mean(0)
    q = p - c
    A = np.c_[2 * q, np.ones(len(q))]
    try:
        s = np.linalg.lstsq(A, (q ** 2).sum(1), rcond=None)[0]
    except np.linalg.LinAlgError:
        return None, np.full(len(p), np.inf)
    r = math.sqrt(max(0.0, s[2] + s[0] ** 2 + s[1] ** 2))
    return (c + s[:2], r), np.abs(np.hypot(*(q - s[:2]).T) - r)


def _fits(p):
    L, d = fit_line(p)
    if d.max() <= TOL:
        return "line", L
    if len(p) >= 7:
        C, d = fit_circle(p)
        if C and d.max() <= TOL and 2.0 < C[1] < 4000:
            return "arc", C
    return None


def _longest(p, fits):
    """length of the longest beginning of p that fits, by doubling and halving"""
    lo, n, step, hi = 4, len(p), 8, None
    while hi is None and lo < n:
        t = min(n, lo + step)
        if fits(p[:t]):
            lo, step = t, 2 * step
        else:
            hi = t
    while hi and hi - lo > 1:
        mid = (lo + hi) // 2
        if fits(p[:mid]):
            lo = mid
        else:
            hi = mid
    return lo


def primitives(cs):
    """[(kind, geometry, points)]: each curve cut into the longest pieces that fit"""
    out = []
    for p in cs:
        i = 0
        while len(p) - i >= 4:
            n = _longest(p[i:], _fits)
            f = _fits(p[i:i + n])
            if f and f[0] == "arc" and n < 0.25 * f[1][1]:
                # a faint bend over a long stroke: nearly always a straight line with a kink where another one joins it
                m = _longest(p[i:], lambda q: fit_line(q)[1].max() <= TOL)
                if m > 0.5 * n:
                    n = m
                    f = _fits(p[i:i + n])
            if f:
                out.append((f[0], f[1], p[i:i + n]))
            i += n
    return out


def _sample(ink, x, y):
    from scipy.ndimage import map_coordinates
    return map_coordinates(ink, [y, x], order=1, mode="constant")


def centre_points(ink, P, N, half=2.5):
    """the darkness-weighted middle of the stroke at points P with unit normals N; NaN where another stroke crosses"""
    w = np.arange(-half, half + 0.01, 0.5)
    v = _sample(ink, P[:, 0:1] + w * N[:, 0:1], P[:, 1:2] + w * N[:, 1:2])
    s = v.sum(1)
    ok = (s > 0.1) & (s < 1.6 * np.median(s[s > 0.1]) if (s > 0.1).any() else False) & (np.maximum(v[:, 0], v[:, -1]) < 0.35 * v.max(1).clip(1e-6))
    off = np.where(ok, (v * w).sum(1) / np.maximum(s, 1e-9), np.nan)
    return P + off[:, None] * N


def pool_lines(pr, ink, gap=16.0):
    """pieces on one infinite line joined where the gaps are small -> [{"a", "b", "u", "cover"}]"""
    L = [(g, p) for k, g, p in pr if k == "line" and len(p) >= 4]
    L.sort(key=lambda g: -len(g[1]))
    if not L:
        return []
    A, B = np.array([p[0] for _, p in L]), np.array([p[-1] for _, p in L])
    used, out = np.zeros(len(L), bool), []
    for i, ((c, u), p) in enumerate(L):
        if used[i] or len(p) < 7:
            continue
        for _ in range(2):
            n = np.array([-u[1], u[0]])
            # a short piece says little about direction, so the line may drift by the piece's own doubt but never more than 2 px
            far = np.minimum(np.abs((A - c) @ u), np.abs((B - c) @ u))
            tol = np.minimum(0.8 + far * 0.5 / max(len(p), 8), 2.0)
            mem = np.nonzero(~used & (np.abs((A - c) @ n) < tol) & (np.abs((B - c) @ n) < tol))[0]
            s0, s1 = np.minimum((A[mem] - c) @ u, (B[mem] - c) @ u), np.maximum((A[mem] - c) @ u, (B[mem] - c) @ u)
            o = np.argsort(s0)
            home, run, end = None, [], -1e9
            for k in o:
                if s0[k] > end + gap:
                    if i in run:
                        break
                    run = []
                    end = -1e9
                run.append(int(mem[k]))
                end = max(end, s1[k])
            home = run if i in run else [i]
            pts = np.concatenate([L[k][1] for k in home])
            (c, u), _ = fit_line(pts)
        used[home] = True
        s = (pts - c) @ u
        lo, hi = s.min(), s.max()
        t = np.arange(lo, hi + 0.5, 1.0)
        q = centre_points(ink, c + t[:, None] * u, np.tile([-u[1], u[0]], (len(t), 1)))
        q = q[~np.isnan(q[:, 0])]
        if len(q) >= 6:
            (c2, u2), d = fit_line(q)
            q = q[d < 0.6]
            if len(q) >= 6:
                (c, u), d = fit_line(q)
        if u[0] < -1e-9 or (abs(u[0]) <= 1e-9 and u[1] < 0):
            u = -u
        s = (pts - c) @ u
        out.append({"a": c + s.min() * u, "b": c + s.max() * u, "u": u, "cover": len(pts) / max(1.0, np.ptp(s) * max(abs(u)))})
    return out


def pool_arcs(pr, ink, cs):
    """circles and arcs: {"c", "r", "cover" (degrees drawn), "a0", "sweep", "sd" (one-sigma doubt of r, px)}"""
    S = sorted([(g, p) for k, g, p in pr if k == "arc"], key=lambda g: -len(g[1]))
    allp = np.concatenate([p for _, _, p in pr]) if pr else np.zeros((0, 2))
    which = np.concatenate([np.full(len(p), i) for i, (_, _, p) in enumerate(pr)]) if pr else np.zeros(0, int)
    size = np.bincount(which) if len(which) else np.zeros(0, int)
    out = []
    for (c, r), p in S:
        if len(p) < 9 or any(np.hypot(*(c - o["c"])) < max(1.5, 0.05 * r) and abs(r - o["r"]) < max(1.2, 0.05 * r) and _inside(o, p) for o in out):
            continue
        # the quarters of a circle cut by its centre lines each know the radius only roughly: first join those that fit one circle together
        for (c2, r2), p2 in S:
            if p2 is not p and np.hypot(*(c2 - c)) < max(3.0, 0.2 * r) and abs(r2 - r) < max(3.0, 0.2 * r):
                G, d = fit_circle(np.concatenate([p, p2]))
                if G and d.max() <= TOL:
                    p, (c, r) = np.concatenate([p, p2]), G
        for _ in range(3):
            near = np.abs(np.hypot(*(allp - c).T) - r) < 1.1
            full = np.bincount(which[near], minlength=len(size)) >= 0.9 * size            # whole pieces only: a line that crosses the circle is not part of it
            q = allp[near & full[which]]
            if len(q) < 9:
                break
            G, d = fit_circle(q)
            if not G or not np.isfinite(G[1]) or abs(G[1] - r) > 0.25 * r:
                break
            c, r = G
        t = np.unique(np.round(np.degrees(np.arctan2(*(q - c).T[::-1])) * max(1.0, r / 57.3))) / max(1.0, r / 57.3) if len(q) >= 9 else []
        if not len(t):
            continue
        t = np.radians(t)
        N = np.c_[np.cos(t), np.sin(t)]
        m = centre_points(ink, c + r * N, N)
        m = m[~np.isnan(m[:, 0])]
        if len(m) >= 9:
            G, d = fit_circle(m)
            m = m[d < 0.6]
            if len(m) >= 9:
                G, d = fit_circle(m)
                if G and abs(G[1] - r) < 0.25 * r:
                    c, r = G
        m = m if len(m) >= 9 else q
        v = m - c
        rms = math.sqrt(float(np.mean((np.hypot(*v.T) - r) ** 2))) + 0.05
        J = np.c_[-v / r, -np.ones(len(v))]
        try:
            var = np.linalg.inv(J.T @ J / 3)[2, 2]           # neighbouring samples share pixels: a third of them count
        except np.linalg.LinAlgError:
            continue
        if not 0 <= var < np.inf:                            # so short a piece of so large a circle that its radius means nothing: inverting gives rubbish, even below zero
            continue
        sd = rms * math.sqrt(var)
        a = np.sort(np.degrees(t) % 360)
        g = np.diff(np.r_[a, a[0] + 360])
        k = int(np.argmax(g))
        step = 57.3 / max(r, 1)
        cover = 360 - g[g > max(3.0, 6 * step)].sum()
        sweep = 360.0 if g[k] < max(20, 12 * step) else 360 - g[k]
        if cover * r / 57.3 < 9 or cover < 12 or r * (1 - math.cos(math.radians(min(180, sweep) / 2))) < 1.2 or r < 2.5 or cover < 0.45 * sweep or sd > 0.25 * r:
            continue
        out.append({"c": c, "r": r, "cover": float(cover), "a0": float(a[(k + 1) % len(a)]), "sweep": float(sweep), "sd": sd})
    return out


def _inside(o, p):
    return np.median(np.abs(np.hypot(*(p - o["c"]).T) - o["r"])) < 1.0


# ------------------------------------------------------------------------------------------------ arrowheads
STEP = 0.5


def _sides(ink, P, N, cap=12.0):
    """ink width on each side of the curve, in px of full black, counted outwards until the stroke ends"""
    w = np.arange(0, cap + 0.01, STEP)
    out = []
    for g in (1, -1):
        v = _sample(ink, P[:, 0:1] + g * w * N[:, 0:1], P[:, 1:2] + g * w * N[:, 1:2])
        on = np.cumprod(v > np.minimum(0.22, 0.5 * v[:, :1]).clip(0.05), axis=1)
        out.append((v * on).sum(1) * STEP - v[:, 0] * on[:, 0] * STEP / 2)
    return out


def heads_on(ink, P, N):
    """[(index of the tip along P, +1 | -1 pointing, length px, half width px)] for a curve sampled every STEP px"""
    from scipy.ndimage import median_filter
    a, b = _sides(ink, P, N)
    w = np.minimum(a, b)
    wide = np.maximum(a, b)
    base = np.median(w)
    n, big = len(w), wide
    w = np.where((w > 9) | ((wide > 9) & (w > 2.5 * base + 1)), np.nan, w)
    idx = np.arange(n)
    good = ~np.isnan(w)
    if good.sum() < 8:
        return []
    w = np.interp(idx, idx[good], w[good])
    # a crossing stroke is a spike 2 to 3 px long: an opening-like median removes it and leaves ramps alone
    w = np.minimum(w, median_filter(w, 7) + 0.25)
    out = []
    for g in (1, -1):                       # g = +1: the head points towards larger index, so the sudden drop is on its low side
        v = w if g == 1 else w[::-1]
        d = v[3:] - v[:-3]                  # rise over 1.5 px
        k = 0
        while k < len(d):
            if d[k] < 0.3:
                k += 1
                continue
            e = k
            while e + 1 < len(d) and d[e + 1] >= 0.3:
                e += 1
            top = k + int(np.argmax(v[k:e + 5]))
            peak, low = v[top], np.median(v[max(0, k - 8):k + 1]) if k > 0 else 0.0
            k = e + 1
            ex = peak - low
            if ex < 0.3 or peak < 0.75:
                continue
            if (big if g == 1 else big[::-1])[max(0, top - 2):top + 3].max() > max(7.0, 1.7 * peak):
                continue                    # the thick end is a crossing stroke, not the back of a head
            # follow the steady fall to the tip
            j, floor = top, max(0.12, 0.12 * peak)
            best = peak
            while j + 1 < n and v[j + 1] <= best + 0.35 and v[j + 1] > floor and (v[j + 1] > base * 0.9 + 0.05 or j - top < 4) and j - top < 90:
                j += 1
                best = min(best, v[j])
            m = np.arange(top, j + 1)
            m = m[(v[m] < 0.93 * peak) | (m < top + 2)]
            m = m[v[m] > max(floor, 1.15 * base)]
            if len(m) < 5:
                continue
            s, c = np.polyfit(m, v[m], 1)
            if s >= 0:
                continue
            tip = -c / s
            L = (tip - top) * STEP
            r = np.abs(v[m] - (s * m + c)).max()
            if not 3.0 <= L <= 45 or r > 0.16 * peak + 0.18 or not 1.6 <= L / peak <= 12 or tip > n + 8 or (top - k + 3) * STEP > 0.45 * L + 2.5:
                continue
            # the stroke it points at, where one crosses: the middle of the first spike past the thick half of the head
            z = big if g == 1 else big[::-1]
            hit = np.nonzero(z[int(top + 0.45 * (tip - top)):int(tip + 0.3 * (tip - top)) + 4] > max(3.0, 2.5 * peak))[0]
            if len(hit):
                hit += int(top + 0.45 * (tip - top))
                run = hit[:np.argmax(np.diff(np.r_[hit, hit[-1] + 9]) > 1) + 1]
                tip = float(run.mean())
                L = (tip - top) * STEP
            out.append((tip if g == 1 else n - 1 - tip, g, L, peak))
    # the same ink read both ways: the longer ramp is the head, the steep one is its back
    kept = []
    for t, g, L, p in sorted(out, key=lambda h: -h[2]):
        a, b = sorted((t, t - g * L / STEP))
        if all(min(b, d) - max(a, c) < 0.3 * (b - a) for c, d in kept):
            kept.append((a, b))
        else:
            out.remove((t, g, L, p))
    return sorted(out)


def _curve(f, n):
    if "r" in f:
        t = np.radians(f["a0"]) + np.arange(n) * STEP / f["r"]
        N = np.c_[np.cos(t), np.sin(t)]
        return f["c"] + f["r"] * N, N
    return f["s0"] + np.arange(n)[:, None] * STEP * f["u"], np.tile([-f["u"][1], f["u"][0]], (n, 1))


def heads(ink, lines, arcs):
    """every arrowhead: {"tip", "dir", "len", "half", "on": ("line"|"arc", index), "s": px along it}"""
    out = []
    for kind, group in (("line", lines), ("arc", arcs)):
        for i, f in enumerate(group):
            if kind == "line":
                n = int(np.hypot(*(f["b"] - f["a"])) / STEP) + 1 + 32            # 8 px beyond both ends
                f["s0"] = f["a"] - 8 * f["u"]
            else:
                if f["r"] < 18:
                    continue
                n = int(math.radians(f["sweep"]) * f["r"] / STEP) + 1
            if n < 20:
                continue
            P, N = _curve(f, n)
            for s, g, L, h in heads_on(ink, P, N):
                if kind == "line":
                    tip, d = f["s0"] + s * STEP * f["u"], g * f["u"]
                else:
                    t = math.radians(f["a0"]) + s * STEP / f["r"]
                    tip, d = f["c"] + f["r"] * np.array([math.cos(t), math.sin(t)]), g * np.array([-math.sin(t), math.cos(t)])
                out.append({"tip": tip, "dir": d, "len": L, "half": h, "on": (kind, i), "s": s * STEP})
    # one head seen from two strokes: keep the longer stroke's
    size = lambda h: np.hypot(*(lines[h["on"][1]]["b"] - lines[h["on"][1]]["a"])) if h["on"][0] == "line" else 0.5 * arcs[h["on"][1]]["r"] * math.radians(arcs[h["on"][1]]["cover"])
    out.sort(key=lambda h: -size(h))
    kept = []
    for h in out:
        if not any(np.hypot(*(h["tip"] - k["tip"])) < max(2.5, 0.45 * h["len"]) and h["dir"] @ k["dir"] > 0.8 for k in kept):
            kept.append(h)
    return kept


def spans(hs, lines, arcs, ink):
    """pairs of heads on one line or arc -> {"kind": "line"|"arc", "from", "to", "px" | "deg", "heads": [i, j], "centre"}"""
    out, groups = [], {}
    for i, h in enumerate(hs):
        groups.setdefault(h["on"], []).append(i)
    used = set()

    def add(i, j, inside):
        a, b = hs[i], hs[j]
        used.update((i, j))
        d = {"kind": a["on"][0], "from": a["tip"], "to": b["tip"], "heads": [i, j], "inside": inside}
        if a["on"][0] == "line":
            d["px"] = float(np.hypot(*(b["tip"] - a["tip"])))
        else:
            f = arcs[a["on"][1]]
            d["deg"], d["centre"], d["r"], d["px"] = math.degrees((b["s"] - a["s"]) / f["r"]), f["c"], f["r"], b["s"] - a["s"]
        out.append(d)
    for on, g in groups.items():
        f = lines[on[1]] if on[0] == "line" else arcs[on[1]]
        gs = lambda i: 1 if hs[i]["dir"] @ (f["u"] if on[0] == "line" else _tangent(f, hs[i]["tip"])) > 0 else -1
        g.sort(key=lambda i: hs[i]["s"] - 0.5 * gs(i) * hs[i]["len"])           # by the middle of the head: in a chain two tips share one place
        for i, j in zip(g, g[1:]):
            L = hs[j]["s"] - hs[i]["s"]
            if gs(i) < 0 < gs(j) and L > 0.9 * (hs[i]["len"] + hs[j]["len"]) and (L > 1.25 * (hs[i]["len"] + hs[j]["len"]) or hs[i]["touches"] and hs[j]["touches"]) and i not in used and 0.5 < hs[i]["len"] / hs[j]["len"] < 2:
                add(i, j, True)
        for i, j in zip(g, g[1:]):
            L = hs[j]["s"] - hs[i]["s"]
            if i not in used and j not in used and gs(i) > 0 > gs(j) and 1.5 < L < 14 * hs[i]["len"] and 0.5 < hs[i]["len"] / hs[j]["len"] < 2:
                add(i, j, False)
    # the same, where the number interrupts the line: two lines, one direction
    free = [i for i, h in enumerate(hs) if i not in used and h["on"][0] == "line"]
    cand = []
    for x, i in enumerate(free):
        for j in free[x + 1:]:
            a, b = hs[i], hs[j]
            v = b["tip"] - a["tip"]
            L = np.hypot(*v)
            if a["dir"] @ b["dir"] > -0.9995 or L < 2 or abs(v[0] * a["dir"][1] - v[1] * a["dir"][0]) > 1.0 + 0.002 * L or not 0.6 < a["len"] / b["len"] < 1.7:
                continue
            inside = a["dir"] @ v < 0
            m = [lines[h["on"][1]] for h in (a, b)]
            hole = L - sum(min(L, np.hypot(*(f["b"] - f["a"]))) for f in m)
            if (inside and hole < 0.6 * L and L < 900 and (L > 1.25 * (a["len"] + b["len"]) or a["touches"] and b["touches"])) or (not inside and L < 12 * a["len"]):
                cand.append((L, i, j, inside))
    for L, i, j, inside in sorted(cand, key=lambda c: c[0]):
        if i not in used and j not in used:
            add(i, j, inside)
    return out


def crossings(p, d, lines, arcs, back, ahead):
    """distances along d from p at which a detected stroke crosses, at more than 20 degrees: [(distance, ("line"|"arc", index))]"""
    out = []
    A, U = lines["a"], lines["u"]
    if len(A):
        den = d[0] * U[:, 1] - d[1] * U[:, 0]
        w = A - p
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (w[:, 0] * U[:, 1] - w[:, 1] * U[:, 0]) / den
            s = (w[:, 0] * d[1] - w[:, 1] * d[0]) / den
        for i in np.nonzero((np.abs(den) > 0.34) & (t > -back) & (t < ahead) & (s > -4.5) & (s < lines["len"] + 4.5))[0]:
            out.append((float(t[i]), ("line", int(i))))
    for i in np.nonzero(np.abs(np.hypot(*(arcs["c"] - p).T) - arcs["r"]) < max(back, ahead))[0] if len(arcs["r"]) else []:
        c, r = arcs["c"][i], arcs["r"][i]
        w = p - c
        b = w @ d
        q = b * b - (w @ w - r * r)
        if q <= 0:
            continue
        for t in (-b - math.sqrt(q), -b + math.sqrt(q)):
            v = w + t * d
            if -back < t < ahead and abs(v @ d) / r > 0.34 and (math.degrees(math.atan2(v[1], v[0])) - arcs["a0"][i] + 4) % 360 < arcs["sweep"][i] + 8:
                out.append((float(t), ("arc", int(i))))
    return out


def tables(lines, arcs):
    get = lambda g, k, w: np.array([f[k] for f in g], float).reshape(-1, *w)
    return ({"a": get(lines, "a", (2,)), "u": get(lines, "u", (2,)), "len": np.array([np.hypot(*(f["b"] - f["a"])) for f in lines])},
            {"c": get(arcs, "c", (2,)), "r": get(arcs, "r", ()), "a0": get(arcs, "a0", ()), "sweep": get(arcs, "sweep", ())})


def settle(hs, lines, arcs):
    """an arrow points at something: its tip is put where the stroke it touches crosses, when there is one close to where the taper says the tip is"""
    L, A = tables(lines, arcs)
    for h in hs:
        size = lambda w: L["len"][w[1]] if w[0] == "line" else A["r"][w[1]]
        # of two strokes close together the head stops at the first it meets, coming from its back
        c = [(t, t, w) for t, w in crossings(h["tip"], h["dir"], L, A, 0.1 * h["len"] + 1.5, 0.1 * h["len"] + 1.5) if w != h["on"] and size(w) > 0.8 * h["len"]]
        h["touches"] = None
        if c:
            _, t, w = min(c)
            h["touches"], h["taper_tip"] = w, h["tip"]
            h["others"] = [h["taper_tip"] + o * h["dir"] for _, o, _w in c if abs(o - t) > 1.0]           # a second line close by: which one is meant, the pixels do not say
            h["tip"] = h["tip"] + t * h["dir"]
            h["s"] += t * (1 if h["on"][0] == "arc" and h["dir"] @ _tangent(arcs[h["on"][1]], h["tip"]) > 0 or h["on"][0] == "line" and h["dir"] @ lines[h["on"][1]]["u"] > 0 else -1)
    return hs


def _tangent(f, p):
    v = (p - f["c"]) / f["r"]
    return np.array([-v[1], v[0]])


def trace(ink):
    m = drawn(ink)
    cs = curves(m)
    pr = primitives(cs)
    L, A = pool_lines(pr, ink), pool_arcs(pr, ink, cs)
    H = settle(heads(ink, L, A), L, A)
    return {"mask": m, "lines": L, "arcs": A, "heads": H, "spans": spans(H, L, A, ink)}
