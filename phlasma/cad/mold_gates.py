"""Joint, bolt, hold-down and release gates for a multi-part concrete mold. Called by moldcheck.analyse; measured on the STLs, no model in the loop.
Simulation only, nothing built.

  contacts         every pair of pieces whose faces look at each other within `near` mm: area, signed gap (ray along the normal), level.
  pair_gate        a pair touching over 20 cm2 needs a bolt (found in the geometry), a clamp, or a written reason in job "joints".
  clearance_gate   side faces (not stacking faces) need a real gap; nominal contact or overlap fails.
  find_bolts       coaxial round holes in both flanges of a joint, also across a shim (job "shims").
  bolt_room        for each bolt and both ways round: straight entry, head, washers, nut, tail, and a wrench swing or a slim socket; then the
                   choice of head sides is solved so that no two fasteners overlap.
  joint_balance    the assembly is cut at every horizontal joint: net fluid force and tipping moment of everything above, carried by bolts that only
                   pull and flanges that only push (rigid flanges on springs, active set). Weight of the print is left out (safe side).
  holddown         rod yield, washer, bench member, cap bearing, preload, rod length measured between the outer plates, rod holes.
  tie_gate         no rods: the cap is bolted to the shell (physics.tie). Then the uplift of the core goes through every horizontal joint of the shell (tied_forces), every piece is in the
                   FEA of the stack, and the closed mold must stand on the bench by the weight of the pour alone.
  torque_gate      the torque of the build sheet against slick and dry threads (physics.bolt_torque).
  load_path_gate   every piece that carries the rod preload from the cap down to the bench member must be in the FEA of the stack (mold_fea_stack.py), on the STL that is there now.
  air_gaps         a post, washer, rod plate or bolted flange that bears on a plate with air right under it: the plate is a beam, not a seat. Fails unless the span is declared
                   and the plate is in that FEA.
  shrink_gate      the casting shrinking on its mold (mold_shrink.py, job "shrink_fe"), on the STLs that are there now: highest tension against strength over margin. The thin-ring rule only sees the neck.
  release_gate     per piece: shrink grip + friction of the closing ring on its side faces, against a rated pull feature and the named puller.

job keys read here (all optional; leaving one out makes the matching gate fail when it applies):
  "joints": [{"a": regex, "b": regex, "how": "clamp" | "reason", "why": text, "force_n"?: N per clamp, "count"?: n}]
  "bolt_rules": [{"pair": regex on "A1/B1", "head_on"?: regex, "head_washers"?: 1, "washer_od_mm"?: 15.9, "len_mm"?: own length,
                 "nut"?: "pocket" (bare nut in a hex pocket: no washer, no wrench; fit, hold and way in are measured), "without"?: regex of parts not there yet, "step"?: text}]
  "clearance": {"side_mm": 0.1}
  "pull_features": {regex: {"count": n, "rated_n": N each, "basis": where the rating comes from, "through_holes"?: n}}
  "puller": {"capacity_n": N, "basis": text}          "demold_order": [part codes, first out first]
  "load_path": {"source": regex, "sink": regex, "report": mold_fea_stack.json, ...}     see load_path_gate and mold_fea_stack.py
               "spans": [{"part": regex, "why": text}]                                   plates that bridge air on purpose
  "no_core": text                                     a mold with no core says so, otherwise a missing core group fails
  "physics": {"rods": {"parts": regex, "length_mm", "preload_n"}, "bench": {...}, "cap": {...}}   see holddown()."""
import itertools
import math
import re

import numpy as np

# 1/4-20 set. Widths across corners and heights: the largest values kbolts measured against (ASME B18.2.1 / B18.2.2, not re-read here: ASSUMED, measure on arrival).
BOLT = {"d_mm": 6.35, "len_mm": 25.4, "head_mm": 4.2, "nut_mm": 5.8, "corners_mm": 12.83, "washer_mm": 1.6, "washer_od_mm": 15.9, "lock_mm": 1.6, "pitch_mm": 1.27,
        "threads_past": 2, "hole_mm": [6.4, 8.0], "af_mm": 11.11, "socket_od_mm": 15.8, "socket_mm": 30.0, "wrench_mm": 5.5, "swing_deg": 30}
MIN_PAIR_CM2 = 20.0
SIDE_CLEARANCE = 0.1           # MY CHOICE, mm per seam: about half the usual +-0.2 mm FDM face error; a job may ask for more
HAND_PULL_N = 200.0            # ASSUMED: one person pulling through an opening; above it a named puller is needed
code = lambda n: n.split("_")[0]


# ------------------------------------------------------------------ contacts
def contacts(parts, near=0.6, back=0.3, per_mm2=12.0, seed=7):
    """[{a, b, P, N (out of a), gap, dA}] for every pair; gap is signed (negative = overlap)."""
    import trimesh
    S = {}
    for n, m in parts.items():
        k = int(np.clip(m.area / per_mm2, 800, 60000))
        p, f = trimesh.sample.sample_surface(m, k, seed=seed)
        S[n] = (p, m.face_normals[f], m.area / k)
    out = []
    for a, b in itertools.combinations(parts, 2):
        A, B = parts[a], parts[b]
        if np.any(A.bounds[0] > B.bounds[1] + near) or np.any(B.bounds[0] > A.bounds[1] + near):
            continue
        p, n, dA = S[a]
        k = np.all((p > B.bounds[0] - near) & (p < B.bounds[1] + near), 1)
        p, n = p[k], n[k]
        if not len(p):
            continue
        loc, ri, tri = B.ray.intersects_location(p - back * n, n, multiple_hits=False)
        if not len(ri):
            continue
        g = ((loc - p[ri]) * n[ri]).sum(1)
        ok = (g < near) & ((n[ri] * B.face_normals[tri]).sum(1) < -0.95)
        if ok.any():
            i = ri[ok]
            out.append({"a": a, "b": b, "P": p[i], "N": n[i], "gap": g[ok], "dA": dA, "area_cm2": float(ok.sum() * dA / 100.0)})
    return out


def planes(c, tol=0.4):
    """split a contact's samples into flat planes: [(normal, offset, sample index)], largest first; curved contact is left out."""
    left = np.arange(len(c["P"]))
    out = []
    while len(left) >= 6 and len(out) < 12:
        N, P = c["N"][left], c["P"][left]
        best = None
        for j in range(0, len(left), max(1, len(left) // 25)):
            s = (N @ N[j] > 0.999) & (np.abs((P - P[j]) @ N[j]) < tol)
            if best is None or s.sum() > best[1].sum():
                best = (j, s)
        j, s = best
        if s.sum() < 6:
            break
        out.append((N[j], P[s].mean(0), left[s]))
        left = left[~s]
    return out


def _loops(m, n, o, rng):
    s = m.section(plane_origin=o, plane_normal=n)
    r = []
    for d in (s.discrete if s is not None else []):
        q = d[:-1]
        if len(q) < 8:
            continue
        c = (q.max(0) + q.min(0)) / 2
        e = np.linalg.norm(q - c, axis=1)
        if np.ptp(e) < 0.5 and rng[0] / 2 - 0.1 <= e.max() <= rng[1] / 2 + 0.1:
            r.append(c)
    return [c for c in r if not m.contains([c])[0]]


def _thickness(m, c, n, r):
    """flange depth from the seam to its back along n, on a ring of radius r: (median, spread)"""
    u, v = _frame(n)
    t = np.arange(0, 2 * math.pi, math.pi / 8)
    s0 = 1.5                                           # start well inside: a seam face that leans 5 degrees is 0.7 mm off at the rim of a washer
    o = c + r * (np.cos(t)[:, None] * u + np.sin(t)[:, None] * v) + n * s0
    loc, ri, fi = m.ray.intersects_location(o, np.tile(n, (len(o), 1)))
    out = m.face_normals[fi] @ n > 0                     # where a ray leaves the plastic: one that starts in the air before a leaning seam enters first
    D = np.full(len(o), np.inf)
    np.minimum.at(D, ri[out], ((loc - o[ri]) @ n)[out])
    d = D[np.isfinite(D)] + s0
    if len(d) < 12:
        return None, None
    return float(np.median(d)), float(np.ptp(d))


def _hole_axis(parts, a, b, x, n, r0):
    """axis of the hole through both flanges near x, from the normals of its own wall: a seam face may lean (tapered keys), the hole does not follow it"""
    N, W = [], []
    for k in (a, b):
        m = parts[k]
        d = m.triangles_center - x
        t = d @ n
        near = (np.abs(t) < 9) & (np.linalg.norm(d - np.outer(t, n), axis=1) < r0 + 1.5) & (np.abs(m.face_normals @ n) < 0.3)
        N.append(m.face_normals[near])
        W.append(m.area_faces[near])
    N, W = np.vstack(N), np.concatenate(W)
    if len(N) < 12:
        return n
    w, V = np.linalg.eigh((N * W[:, None]).T @ N / W.sum())
    A = V[:, 0] * np.sign(V[:, 0] @ n)
    return A if w[0] < 2e-3 and w[1] > 0.1 and A @ n > 0.98 else n


def find_bolts(parts, cons, bolt):
    out = []
    for c in cons:
        seen = []
        for n, o, _ in planes(c):
            A = _loops(parts[c["a"]], n, o - n * 1.2, bolt["hole_mm"])
            B = _loops(parts[c["b"]], n, o + n * (1.8 + (float(np.median(c["gap"])) if "shims" in c else 0.0)), bolt["hole_mm"]) if A else []
            for p in A:
                for q in B:
                    d = q - p
                    x = p + n * 1.2
                    if np.linalg.norm(d - n * (d @ n)) < 1.0 and not any(np.linalg.norm((x - y) - n * ((x - y) @ n)) < 2 and abs((x - y) @ n) < 6 for y in seen):      # a bent seam splits into planes: one hole, once
                        seen.append(x)
                        A_ = _hole_axis(parts, c["a"], c["b"], x, n, bolt["hole_mm"][1] / 2)
                        out.append({"pair": f"{code(c['a'])}/{code(c['b'])}", "a": c["a"], "b": c["b"], "at": x, "axis": A_, **({"shims": c["shims"]} if "shims" in c else {})})
    return out


# ------------------------------------------------------------------ bolt room
def _frame(n):
    u = np.cross(n, [0, 0, 1.0])
    u = np.array([1.0, 0, 0]) if np.linalg.norm(u) < 1e-6 else u / np.linalg.norm(u)
    return u, np.cross(n, u)


def _cyl(o, A, r, h):
    import manifold3d as mf
    u, v = _frame(A)
    T = np.column_stack([u, np.cross(A, u), A, o])
    return mf.Manifold.cylinder(float(h), float(r), float(r), 32).transform(T)


def _box(o, A, d, lo, hi):
    import manifold3d as mf
    T = np.column_stack([d, np.cross(A, d), A, o])
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    return mf.Manifold.cube((hi - lo).tolist()).translate(lo.tolist()).transform(T)


def _solid(m):
    import manifold3d as mf
    return mf.Manifold(mf.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))


class _Room:
    def __init__(self, parts, cast_at=None):
        self.parts, self.M, self.cast_at = parts, {}, cast_at

    def near(self, c, r, without):
        k = [n for n, m in self.parts.items() if np.all(m.bounds[0] < c + r) and np.all(m.bounds[1] > c - r) and not (without and re.search(without, n))]
        for n in k:
            if n not in self.M:
                self.M[n] = _solid(self.parts[n])
        return k

    def hits(self, body, names, tol=1.5):
        """name of the first part the body overlaps by more than tol mm3, or None"""
        b = np.array(body.bounding_box())
        for n in names:
            B = self.parts[n].bounds
            if np.any(B[0] > b[3:]) or np.any(B[1] < b[:3]):
                continue
            if (body ^ self.M[n]).volume() > tol:
                return code(n)
        return None


def _end(room, names, o, A, bolt, kind, nw, tail, wod):
    """problems at one end of a bolt. o: hole centre on the flange back, A: outward. kind head | nut"""
    w = nw * bolt["washer_mm"]
    rc = bolt["corners_mm"] / 2
    bad = []

    def need(body, what):
        h = room.hits(body, names)
        if h:
            bad.append(f"{what} hits {h}")
        elif room.cast_at is not None and room.cast_at(o + A * 2.0):
            bad.append(f"{what} sits in the concrete")
    need(_cyl(o + A * 0.1, A, wod / 2, w - 0.1), "washer")
    if kind == "head":
        need(_cyl(o + A * w, A, rc, bolt["len_mm"] + bolt["head_mm"]), "straight entry of the bolt")
        z0, th = w, bolt["head_mm"]
    else:
        z0, th = w + bolt["lock_mm"], bolt["nut_mm"]
        need(_cyl(o + A * w, A, rc, bolt["lock_mm"] + th), "nut")
        need(_cyl(o + A * 0.1, A, bolt["d_mm"] / 2, tail), "bolt tail")
    if room.hits(_cyl(o + A * 0.5, A, bolt["socket_od_mm"] / 2, max(bolt["socket_mm"], tail + 2)), names):
        u, v = _frame(A)                                # open-end wrench, ASSUMED 24 mm head, 12 mm handle 110 mm long
        t = bolt["wrench_mm"]
        free = []
        for x in range(0, 360, 10):
            d = math.cos(math.radians(x)) * u + math.sin(math.radians(x)) * v
            body = _cyl(o + d * 3 + A * (z0 + 0.1), A, 12, t) + _box(o, A, d, [8, -6, z0 + 0.1], [115, 6, z0 + 0.1 + t])
            free.append(room.hits(body, names, 2.0) is None)
        run = best = 0
        for f in free + free:
            run = run + 1 if f else 0
            best = max(best, run)
        if (min(best, 36) - 1) * 10 < bolt["swing_deg"]:
            bad.append(f"no slim socket and no {bolt['swing_deg']} degree wrench swing at the {kind}")
    return bad


def _hex(o, A, af, h, turn):
    """hex prism of `af` across flats from o along A"""
    import manifold3d as mf
    u, v = _frame(A)
    w = np.cross(A, u)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return mf.Manifold.cylinder(float(h), af / math.sqrt(3), af / math.sqrt(3), 6).transform(np.column_stack([c * u + s * w, -s * u + c * w, A, o]))


def _pocket_end(room, names, own, o, A, bolt, tail):
    """a bare nut in a hex pocket of its own piece. o: centre of the pocket floor, A: outward. Measured: the nut fits, cannot turn, and has a straight way in."""
    af, h = bolt["af_mm"], bolt["nut_mm"]
    fit = next((t for t in range(0, 60, 5) if not room.hits(_hex(o + A * 0.05, A, af, h, t), names)), None)
    if fit is None:
        return [f"the nut does not fit its pocket in {code(own)}"], 0
    bad = []
    rim = next((z for z in np.arange(0.1, 15, 0.2) if (_hex(o + A * z, A, af, 0.2, fit + 30) ^ room.M[own]).volume() < 0.2), 15.0)       # first height where the nut turns free
    if rim < 3.0:
        bad.append(f"nothing stops the nut from turning in {code(own)} ({rim:.1f} mm of hex, 3 wanted)")
    if room.hits(_hex(o + A * 0.05, A, af, rim + h, fit), names):
        bad.append(f"the nut has no straight way into its pocket in {code(own)} (rim {rim:.1f} mm)")
    if room.hits(_cyl(o + A * 0.1, A, bolt["d_mm"] / 2, tail), names):
        bad.append("bolt tail hits " + str(room.hits(_cyl(o + A * 0.1, A, bolt["d_mm"] / 2, tail), names)))
    if room.cast_at is not None and room.cast_at(o + A * 2.0):
        bad.append("nut pocket sits in the concrete")
    return bad, fit


def bolt_room(parts, bolts, bolt, rules=(), cast_at=None):
    """fills each bolt with grip, head_on, problems. rules: see job bolt_rules."""
    room = _Room(parts, cast_at)
    for b in bolts:
        R = {}
        for r in rules:
            if re.search(r["pair"], b["pair"]) or re.search(r["pair"], "/".join(b["pair"].split("/")[::-1])):
                R.update(r)
        wod, hw = float(R.get("washer_od_mm", bolt["washer_od_mm"])), int(R.get("head_washers", 1))
        B = {**bolt, **({"len_mm": float(R["len_mm"])} if "len_mm" in R else {})}
        pocket = R.get("nut") == "pocket"
        n, c = b["axis"], b["at"]
        T = {}                                              # seat of a washer on each flange back, and of a bare nut
        for k, A in (("a", -n), ("b", n)):
            T[k, "head"] = _thickness(parts[b[k]], c, A, wod / 2)
            T[k, "nut"] = _thickness(parts[b[k]], c, A, 4.9) if pocket else T[k, "head"]
        b.update({"head_washers": hw, "washer_od_mm": wod, "len_mm": B["len_mm"], "nut": "pocket" if pocket else "washers", "ways": [], "problems": []})
        if R.get("without"):
            b["without"], b["step"] = R["without"], R.get("step", "")
        names = room.near(c, 150.0, R.get("without"))
        why = []
        for hk, nk, ah in (("a", "b", -n), ("b", "a", n)):
            head, nut = b[hk], b[nk]
            if R.get("head_on") and not re.search(R["head_on"], code(head)):
                continue
            (th, sh), (tn, sn) = T[hk, "head"], T[nk, "nut"]
            if th is None or tn is None:
                why.append(f"head on {code(head)}: no flat back for the washer")
                continue
            if sh > 0.6 or sn > 0.6:
                why.append(f"head on {code(head)}: washer seat is not flat ({max(sh, sn):.1f} mm)")
                continue
            under_nut = 0.0 if pocket else B["washer_mm"] + B["lock_mm"]
            need = th + tn + hw * B["washer_mm"] + under_nut + B["nut_mm"] + B["threads_past"] * B["pitch_mm"]
            if need > B["len_mm"] + 1e-6:
                why.append(f"head on {code(head)}: bolt {B['len_mm']} mm is shorter than its stack {need:.1f} mm")
                continue
            tail = B["len_mm"] - th - tn - hw * B["washer_mm"]
            oh, on = c + ah * th, c - ah * tn
            p, turn = _end(room, names, oh, ah, B, "head", hw, tail, wod), 0
            if pocket:
                q, turn = _pocket_end(room, names, nut, on, -ah, B, tail)
                p += q
            else:
                p += _end(room, names, on, -ah, B, "nut", 1, tail, wod)
            if p:
                why.append(f"head on {code(head)}: " + "; ".join(p))
            else:
                w = hw * B["washer_mm"]
                nutb = _hex(on, -ah, B["af_mm"], B["nut_mm"], turn) if pocket else _cyl(on, -ah, B["corners_mm"] / 2, B["washer_mm"] + B["lock_mm"] + B["nut_mm"]) + _cyl(on, -ah, wod / 2, B["washer_mm"])
                body = _cyl(oh, ah, wod / 2, w) + _cyl(oh + ah * w, ah, B["corners_mm"] / 2, B["head_mm"]) + nutb + _cyl(on, -ah, B["d_mm"] / 2, tail)
                b["ways"].append((code(head), body, {"grip_mm": round(th + tn, 2), "head_back_mm": round(th, 2), "nut_seat_mm": round(tn, 2), "tail_mm": round(tail, 2), "spare_mm": round(B["len_mm"] - need, 2), "nut_turn_deg": turn}))
        if not b["ways"]:
            b["problems"] = why or ["head_on names neither piece"]
    _choose_sides(bolts)
    return bolts


def _choose_sides(bolts):
    """pick a head side for every bolt so that no two fasteners overlap (backtracking inside each cluster of near bolts)"""
    ok = [i for i, b in enumerate(bolts) if b["ways"]]
    nb = {i: [j for j in ok if j != i and np.linalg.norm(bolts[i]["at"] - bolts[j]["at"]) < 90] for i in ok}
    memo = {}

    def clash(i, x, j, y):
        k = (i, x, j, y) if i < j else (j, y, i, x)
        if k not in memo:
            memo[k] = (bolts[k[0]]["ways"][k[1]][1] ^ bolts[k[2]]["ways"][k[3]][1]).volume() > 0.5
        return memo[k]
    pick, seen = {}, set()
    for s in ok:
        if s in seen:
            continue
        comp, todo = [], [s]
        while todo:
            i = todo.pop()
            if i not in seen:
                seen.add(i)
                comp.append(i)
                todo += nb[i]
        steps = [0]

        def go(k):
            steps[0] += 1
            if k == len(comp):
                return True
            i = comp[k]
            for x in range(len(bolts[i]["ways"])):
                if steps[0] < 20000 and not any(j in pick and clash(i, x, j, pick[j]) for j in nb[i]):
                    pick[i] = x
                    if go(k + 1):
                        return True
                    del pick[i]
            return False
        if not go(0):
            for i in comp:
                w = [code(bolts[j]["a"]) + "/" + code(bolts[j]["b"]) for j in nb[i] if all(clash(i, x, j, y) for x in range(len(bolts[i]["ways"])) for y in range(len(bolts[j]["ways"])))]
                if w:
                    bolts[i]["problems"] = [f"overlaps the bolt of {', '.join(w)} whichever way round"]
            if not any(bolts[i]["problems"] for i in comp):
                bolts[comp[0]]["problems"] = ["no choice of head sides in this group is free of overlaps"]
    for i, x in pick.items():
        bolts[i]["head_on"] = bolts[i]["ways"][x][0]
        bolts[i].update(bolts[i]["ways"][x][2])
        bolts[i]["either_way"] = len(bolts[i]["ways"]) == 2 and not any(clash(i, 1 - x, j, pick[j]) for j in nb[i] if j in pick)


# ------------------------------------------------------------------ joints
def spread_load(X, C, Fz, Mx, My, kc=10.0):
    """tension per bolt (N) for a rigid flange under lift Fz and moments about the origin. X: bolts [n, 2] (pull only), C: contact points (push only).
    Returns (T, residual fraction): a residual means the joint cannot hold the load at all."""
    X, C = np.reshape(np.asarray(X, float), (-1, 2)), np.reshape(np.asarray(C, float), (-1, 2))
    Y = np.vstack([X, C])
    K = np.r_[np.ones(len(X)), np.full(len(C), kc * max(1, len(X)) / max(1, len(C)))]
    s = np.r_[np.ones(len(X)), -np.ones(len(C))]
    L = max(1.0, float(np.abs(Y).max())) if len(Y) else 1.0
    A = np.c_[np.ones(len(Y)), Y[:, 1] / L, -Y[:, 0] / L]
    rhs = np.array([Fz, Mx / L, My / L], float)
    act = np.ones(len(Y), bool)
    d = np.zeros(len(Y))
    for _ in range(300):
        W = (K * act)[:, None] * A
        q = np.linalg.lstsq(A.T @ W, rhs, rcond=None)[0]
        d = A @ q
        new = d * s > 1e-12 * max(1.0, np.abs(rhs).max())
        if (new == act).all():
            break
        act = new
    f = np.where(act, K * d, 0.0)
    res = np.linalg.norm(A.T @ f - rhs) / max(np.linalg.norm(rhs), 1e-9)
    return np.clip(f[:len(X)], 0, None), float(res)


def joint_balance(names, cons, bolts, force, moment, clamps=(), ztol=2.0):
    """cut the non-core stack at each horizontal joint level. force/moment: fluid force (N) and its moment about the origin (N mm) per part."""
    flat = []
    for c in cons:
        if c["a"] in names and c["b"] in names:
            h = np.abs(c["N"][:, 2]) > 0.95
            if h.sum() * c["dA"] > 50:
                up = c["N"][h][:, 2].mean() > 0                    # out of a and up: b is the upper piece
                flat.append({"lo": c["a"] if up else c["b"], "hi": c["b"] if up else c["a"], "z": float(np.median(c["P"][h][:, 2])), "P": c["P"][h]})
    levels = []
    for f in sorted(flat, key=lambda f: f["z"]):
        if levels and f["z"] - levels[-1][-1]["z"] < ztol:
            levels[-1].append(f)
        else:
            levels.append([f])
    rows = []
    for L in levels:
        z = float(np.mean([f["z"] for f in L]))
        cut = {frozenset((f["lo"], f["hi"])) for f in L}
        adj = {n: set() for n in names}
        for c in cons:
            if c["a"] in adj and c["b"] in adj and frozenset((c["a"], c["b"])) not in cut:
                adj[c["a"]].add(c["b"])
                adj[c["b"]].add(c["a"])
        above, todo = set(), [f["hi"] for f in L]
        while todo:
            n = todo.pop()
            if n not in above:
                above.add(n)
                todo += adj[n]
        row = {"z": round(z, 1), "joint": sorted({code(f["lo"]) + "/" + code(f["hi"]) for f in L})}
        if above & {f["lo"] for f in L}:
            row["locked"] = True                                   # the two sides are also joined another way: this level alone does not part
            rows.append(row)
            continue
        F = sum((np.asarray(force.get(n, np.zeros(3)), float) for n in above), np.zeros(3))
        M = sum((np.asarray(moment.get(n, np.zeros(3)), float) for n in above), np.zeros(3)) - np.cross([0, 0, z], F)
        B = [b for b in bolts if frozenset((b["a"], b["b"])) in cut and abs(b["axis"][2]) > 0.9 and abs(b["at"][2] - z) < ztol + 1]
        X = [b["at"][:2] for b in B]
        cap = [None] * len(X)
        for a_, b_, fn, n in clamps:
            for f in L:
                if (re.search(a_, f["lo"]) and re.search(b_, f["hi"])) or (re.search(b_, f["lo"]) and re.search(a_, f["hi"])):
                    X.append(f["P"][:, :2].mean(0))
                    cap.append(fn * n)
        C = np.vstack([f["P"] for f in L])[:, :2]
        C = C[:: max(1, len(C) // 1500)]
        T, res = spread_load(X, C, F[2], M[0], M[1])
        row.update({"lift_n": round(float(F[2]), 1), "tip_nm": round(float(np.hypot(M[0], M[1])) / 1000, 1), "bolts": len(B), "clamps": len(X) - len(B), "unbalanced": round(res, 3),
                    "worst_bolt_n": round(float(T[:len(B)].max()), 1) if len(B) else None, "per_bolt_n": {b["pair"] + f" {b['at'][0]:.0f},{b['at'][1]:.0f}": round(float(t)) for b, t in zip(B, T)},
                    "clamp_over": [round(float(t)) for t, k in zip(T, cap) if k is not None and t > k]})
        rows.append(row)
    return rows


# ------------------------------------------------------------------ hold-down
def washer_area(W):
    hole = math.pi / 4 * W["id_mm"] ** 2
    return (W["l_mm"] * W["w_mm"] if "l_mm" in W else math.pi / 4 * W["od_mm"] ** 2) - hole


def _inside(p, loop):
    """point in polygon, by crossings"""
    x, z, x1, z1 = loop[:-1, 0], loop[:-1, 1], loop[1:, 0], loop[1:, 1]
    k = (z > p[1]) != (z1 > p[1])
    return int((x[k] + (p[1] - z[k]) * (x1[k] - x[k]) / (z1[k] - z[k]) > p[0]).sum() % 2)


def beam_section(mesh, at=0.0):
    """second moment (mm4) and section modulus (mm3) of a bridge for vertical load, measured on its own cross-section at x = at (beam along x)"""
    s = mesh.section(plane_origin=[at, 0, 0], plane_normal=[1.0, 0, 0])
    if s is None:
        return None
    A = Q = J = 0.0
    lo, hi = float(s.vertices[:, 2].min()), float(s.vertices[:, 2].max())
    loops = [np.asarray(d)[:, 1:] for d in s.discrete]
    for i, c in enumerate(loops):
        x, z = c[:-1, 0], c[:-1, 1]
        x1, z1 = c[1:, 0], c[1:, 1]
        k = x * z1 - x1 * z
        a, q, j = k.sum() / 2, ((z + z1) * k).sum() / 6, ((z * z + z * z1 + z1 * z1) * k).sum() / 12
        hole = sum(_inside(c[0], o) for n, o in enumerate(loops) if n != i) % 2          # inside an odd number of other loops: a hollow
        sg = (-1 if hole else 1) * (1 if a > 0 else -1)
        A, Q, J = A + sg * a, Q + sg * q, J + sg * j
    zc = Q / A
    I = J - A * zc * zc
    return {"area_mm2": A, "I_mm4": I, "S_mm3": I / max(hi - zc, zc - lo)}


def rod_stack(parts, rod, R):
    """measure along the rod axis: outer faces of everything it clamps, length needed, and the parts it runs through without a hole."""
    m = parts[rod]
    d = R["d_mm"]
    xy = m.bounds.mean(0)[:2]
    t = np.arange(0, 2 * math.pi, math.pi / 6)
    ring = np.c_[xy[0] + 0.85 * d * np.cos(t), xy[1] + 0.85 * d * np.sin(t)]
    lo = float(min(p.bounds[0][2] for p in parts.values())) - 10
    zs, solid = [], []
    for n, p in parts.items():
        if n == rod or re.search(R.get("fasteners", r"(?i)nut"), n) or np.any(p.bounds[0][:2] > xy + d) or np.any(p.bounds[1][:2] < xy - d):
            continue
        loc, ri, _ = p.ray.intersects_location(np.c_[ring, np.full(len(ring), lo)], np.tile([0, 0, 1.0], (len(ring), 1)), multiple_hits=True)
        if len(loc):
            zs += [float(loc[:, 2].min()), float(loc[:, 2].max())]
        hit, _, _ = p.ray.intersects_location([[xy[0] + 0.01, xy[1] + 0.013, lo]], [[0, 0, 1.0]], multiple_hits=True)
        if len(hit):
            solid.append(code(n))
    if not zs:
        return None
    need = max(zs) - min(zs) + 2 * (R["nut_mm"] + R["threads_past"] * R["pitch_mm"])
    return {"rod": code(rod), "between_plates_mm": round(max(zs) - min(zs), 1), "needed_mm": round(need, 1), "model_mm": round(float(m.extents[2]), 1), "no_hole_in": solid}


def holddown(up, P, parts, flag):
    """every member of the loop rod - bridge - cap - core and rod - bench. up: core uplift at 1x (N)."""
    R, S = P["rods"], P["safety"]
    per = S * up / R["count"]
    out = {"per_rod_design_n": round(per, 1)}
    margin = R["fy_mpa"] * R["area_mm2"] / per
    if margin < 1.0:
        flag("holddown_rod", "rods", f"rod stress {per / R['area_mm2']:.0f} MPa at {S}x uplift over yield {R['fy_mpa']} MPa (margin {margin:.2f})")
    pre = R.get("preload_n")
    out["preload_n"] = pre
    if pre is None:
        flag("holddown_preload", "rods", f"no nut preload given; each rod needs at least {per:.0f} N or the core lifts as the rods stretch")
    elif pre < per:
        flag("holddown_preload", "rods", f"preload {pre:.0f} N per rod under the {per:.0f} N design load: the joint opens")
    elif pre > R["fy_mpa"] * R["area_mm2"]:
        flag("holddown_rod", "rods", f"preload {pre:.0f} N is over the rod's yield load")
    top = max(per, pre or 0.0)
    B = P.get("bench")
    if not B:
        flag("holddown_unchecked", "bench", "the member under the mold that the rods pull on is not given (physics.bench), so its bending and lift are not checked")
    else:
        I = B["b_mm"] * B["h_mm"] ** 3 / 12
        s, y = top * B["overhang_mm"] / (B["b_mm"] * B["h_mm"] ** 2 / 6), top * B["overhang_mm"] ** 3 / (3 * B["E_mpa"] * I)      # cantilever from the base edge, end load
        out["bench"] = {"stress_mpa": round(s, 2), "lift_mm": round(y, 3)}
        if s > B["fb_mpa"] or y > B.get("max_lift_mm", 0.5):
            flag("holddown_bench", "bench", f"bench member: {s:.1f} MPa of {B['fb_mpa']}, lifts {y:.2f} mm of {B.get('max_lift_mm', 0.5)} at the rod")
    C = P.get("cap")
    if not C:
        flag("holddown_unchecked", "cap", "the cap bearing area under the bridge is not given (physics.cap)")
    else:
        s = R["count"] * top / C["area_mm2"]
        out["cap_bearing_mpa"] = round(s, 2)
        if s > C["allow_mpa"]:
            flag("holddown_cap", "cap", f"cap bearing {s:.1f} MPa under the bridge over {C['allow_mpa']} MPa")
    rods = [n for n in parts if re.search(R["parts"], n)]
    out["rods"] = []
    if len(rods) < R["count"]:
        flag("holddown_rod_length", "rods", f"{R['count']} rods counted, {len(rods)} in the model ({R['parts']}): the length cannot be measured")
    for n in rods:
        r = rod_stack(parts, n, R)
        if r is None:
            flag("holddown_rod_length", code(n), "the rod passes through nothing in the model")
            continue
        out["rods"].append(r)
        have = R.get("length_mm", r["model_mm"])
        if have < r["needed_mm"]:
            flag("holddown_rod_length", code(n), f"rod {have} mm, needs {r['needed_mm']} mm from nut to nut with {R['threads_past']} threads past")
        if r["no_hole_in"]:
            flag("holddown_rod_hole", code(n), f"no hole for the rod in {', '.join(r['no_hole_in'])}")
    return out, top


def tied_forces(core, force, moment, cap, cons, hull):
    """the core hangs on the cap and the cap is bolted to the shell: what lifts the core goes through every joint of the shell. The side push on the core goes straight into the shell where the
    two touch (the windows); how high up is not known, so a quarter, half and three quarters up that contact are taken, and the moment left about that height goes to the cap.
    {name of the case: (force, moment)}, all of them have to hold. With no such contact the cap takes side push and moment too."""
    z = np.zeros(3)
    F = sum((np.asarray(force[n], float) for n in core if n in force), z)
    M = sum((np.asarray(moment[n], float) for n in core if n in moment), z)
    side = {}
    for c in cons:
        o = c["a"] if c["b"] in core else c["b"]
        if (c["a"] in core) != (c["b"] in core) and o != cap and o in hull:
            k = (c["gap"] < 0.6) & (np.abs(c["N"][:, 2]) < 0.5)
            if k.any():
                side.setdefault(o, []).append(c["P"][k])
    if not side:
        f, m = dict(force), dict(moment)
        f[cap], m[cap] = np.asarray(f.get(cap, z), float) + F, np.asarray(m.get(cap, z), float) + M
        return {"all on the cap": (f, m)}
    out, H = {}, np.array([F[0], F[1], 0.0])
    level = np.vstack([p for v in side.values() for p in v])[:, 2]
    for q in (0.25, 0.5, 0.75):
        f, m = dict(force), dict(moment)
        at = np.array([0, 0, np.quantile(level, q)])
        for o, v in side.items():
            w = sum(map(len, v)) / len(level)
            f[o] = np.asarray(f.get(o, z), float) + H * w
            m[o] = np.asarray(m.get(o, z), float) + np.cross(at, H * w)
        f[cap] = np.asarray(f.get(cap, z), float) + [0, 0, F[2]]
        m[cap] = np.asarray(m.get(cap, z), float) + M - np.cross(at, H)
        out[f"side push at z {at[2]:.0f}"] = (f, m)
    return out


def tie_gate(up, P, parts, bolts, force, moment, flag):
    """hold-down without rods: P["tie"] = {"a": regex of the cap, "b": regex of the shell band it is bolted to, "loose"?: regex of pieces that lie on top and carry nothing}.
    The bolts themselves are in joint_balance; here: is there a tie at all, and does the closed mold stay on the bench."""
    T = P["tie"]
    B = [b for b in bolts if (re.search(T["a"], b["a"]) and re.search(T["b"], b["b"])) or (re.search(T["a"], b["b"]) and re.search(T["b"], b["a"]))]
    out = {"tie_bolts": len(B), "per_bolt_design_n": round(P["safety"] * up / len(B), 1) if B else None, "bolt_cap_n": P["thread_pullout_n"]}
    if not B:
        flag("holddown_tie", "cap", f"no bolt found between {T['a']!r} and {T['b']!r}: nothing holds the core down")
    elif P["safety"] * up / len(B) > P["thread_pullout_n"]:
        flag("holddown_tie", "cap", f"{P['safety'] * up / len(B):.0f} N on each of {len(B)} tie bolts at {P['safety']}x uplift, {P['thread_pullout_n']:.0f} N allowed")
    F = sum((np.asarray(v, float) for v in force.values()), np.zeros(3))
    lo = min((parts[n].bounds for n in force if n in parts), key=lambda b: b[0][2])
    M = sum((np.asarray(v, float) for v in moment.values()), np.zeros(3)) - np.cross([0, 0, lo[0][2]], F)
    arm = math.hypot(M[0], M[1]) / max(-F[2], 1e-9)
    half = float(min(np.abs(lo[:, :2]).min(0)))
    out.update(net_down_n=round(float(-F[2]), 1), net_side_n=round(float(np.hypot(F[0], F[1])), 1), stands_mm_from_centre=round(arm, 1), foot_half_width_mm=round(half, 1))
    if F[2] >= 0:
        flag("holddown_float", "mold", f"the pour lifts the closed mold off the bench: {F[2]:.0f} N up")
    elif arm > half / P["safety"]:
        flag("holddown_float", "mold", f"the pour stands the mold {arm:.0f} mm off its centre, foot {half:.0f} mm: it can tip")
    return out


def torque_gate(P, rows, bolts, bolt, flag):
    """physics.bolt_torque = {"nm", "k": [slick, dry] nut factors, "allow_mpa"}: the torque the build sheet asks for. With the driest thread the clamp is still more than the pour pulls
    on any bolt (the joint stays shut); with the slickest one neither the washer nor a bare nut presses more than allow_mpa into the plastic."""
    T = P.get("bolt_torque")
    if not T:
        return None
    lo, hi = (T["nm"] * 1000 / (k * bolt["d_mm"]) for k in (max(T["k"]), min(T["k"])))
    h = math.pi / 4 * 7.1 ** 2
    seats = {"washer": math.pi / 4 * bolt["washer_od_mm"] ** 2 - h}
    if any(b.get("nut") == "pocket" for b in bolts):
        seats["bare nut"] = math.sqrt(3) / 2 * bolt["af_mm"] ** 2 - h
    worst = max((r["worst_bolt_n"] or 0.0 for r in rows if not r.get("locked")), default=0.0)
    out = {"clamp_n": [round(lo), round(hi)], "worst_pull_n": round(worst), "seat_mpa": {k: round(hi / a, 2) for k, a in seats.items()}, "allow_mpa": T["allow_mpa"]}
    if lo < worst:
        flag("bolt_torque", "bolts", f"{T['nm']} N m clamps {lo:.0f} N on a dry thread, the pour pulls {worst:.0f} N: the joint opens")
    for k, a in seats.items():
        if hi / a > T["allow_mpa"]:
            flag("bolt_torque", "bolts", f"{T['nm']} N m clamps {hi:.0f} N on a slick thread: {hi / a:.1f} MPa under the {k}, {T['allow_mpa']} allowed")
    return out


# ------------------------------------------------------------------ load path of the preload
SEAT_REACH = 10.0              # MY CHOICE, mm: a seat counts as supported when something holds the underside of the plate within this distance
PLATE_MAX = 40.0               # MY CHOICE, mm from the seat down to the underside: thicker than this is a block, and its bending is for the FEA alone
AIR_MAX = 40.0                 # MY CHOICE, mm: air up to this deep under a plate is a hidden gap; deeper is an open structure (flanges of a hollow shell, a bench), which only the FEA can judge
SEAT_MIN = 50.0                # mm2: smaller contacts carry no post


def file_hash(path):
    import hashlib
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def _downward(cons):
    """{(upper, lower): (horizontal bearing area mm2, contact)}: faces closed to 0.25 mm that look at each other up and down, also leaning ones"""
    out = {}
    for c in cons:
        k = (c["gap"] < 0.25) & (np.abs(c["N"][:, 2]) > 0.3)
        net = float(-c["N"][k][:, 2].sum() * c["dA"])                       # > 0: a stands on b
        if abs(net) > SEAT_MIN:
            out[(c["a"], c["b"]) if net > 0 else (c["b"], c["a"])] = (abs(net), c)
    return out


def load_path(cons, source, sink):
    """names of every piece the push on `source` can run through on its way down to `sink`"""
    E = _downward(cons)
    names = {n for c in cons for n in (c["a"], c["b"])}

    def reach(start, step):
        seen, todo = set(), list(start)
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                todo += step(n)
        return seen
    down = reach([n for n in names if re.search(source, n)], lambda n: [l for u, l in E if u == n])
    up = reach([n for n in names if re.search(sink, n)], lambda n: [u for u, l in E if l == n])
    return down & up


def load_path_gate(job, parts, cons, rods, flag, hashes=None, tie=None):
    """rods: names of the rods in the model. report: what mold_fea wrote for job "load_path". tie: the cap is bolted to the shell, no rods: then every closed piece of the mold carries
    its share of the lift and has to be in that FEA."""
    import json
    import os
    lp = job.get("load_path")
    if not rods and not tie:
        return None
    if not lp:
        flag("fea_missing_part", "rods", "the rods clamp a stack of pieces and no FEA of that stack is named (job load_path): cap, core, base and bench are unproven under the preload")
        return None
    loose = tie.get("loose", "^$") if tie else None
    path = {n for c in cons for n in (c["a"], c["b"]) if not re.search(loose, n)} if tie else load_path(cons, lp["source"], lp["sink"])
    out = {"pieces": sorted(code(n) for n in path)}
    if not path:
        flag("fea_missing_part", "load path", f"no chain of touching pieces runs from {lp['source']!r} down to {lp['sink']!r}: the preload has nothing to go through")
        return out
    rep = lp.get("report")
    if isinstance(rep, str):
        rep = os.path.join(job.get("_dir", "."), rep)
        if not os.path.isfile(rep):
            flag("fea_missing_part", "load path", f"no FEA report at {lp['report']}: run cad mold_fea")
            return out
        with open(rep) as f:
            rep = json.load(f)
    rep = rep or {}
    have = {code(n): v for n, v in rep.get("bodies", {}).items()}
    for n in sorted(path):
        v = have.get(code(n))
        if v is None:
            flag("fea_missing_part", code(n), "carries the rod preload and is not in the FEA of the stack")
        elif hashes and v.get("sha") != hashes.get(code(n)):
            flag("fea_missing_part", code(n), "the FEA of the stack was run on another version of this STL")
    for b in rep.get("failing", []):
        flag("fea_stack", "load path", b)
    out["in_fea"] = sorted(have)
    return out


def shrink_gate(job, out, flag, hashes=None):
    """the thin ring above knows nothing of openings, posts or the stiffness of the mold: a job with "shrink_fe" is also judged by the solved casting on its mold (mold_shrink.py)"""
    import json
    import os
    q = job.get("shrink_fe")
    if not q:
        return
    rep = q.get("report")
    if isinstance(rep, str):
        p = os.path.join(job.get("_dir", "."), rep)
        if not os.path.isfile(p):
            return flag("shrink_crack", "pot", f"no shrinkage FEA at {rep}: run cad mold_fea")
        with open(p) as f:
            rep = json.load(f)
    want, strength_of = float(q["margin"]), lambda r: float(r["tensile_MPa"] if q.get("ages") else q["tensile_MPa"])      # followed through the hours: the strength of the hour with the smallest margin
    rows = {}
    for name in ["design", *q.get("must_pass", ())]:                # the other cases are trials; those named in "must_pass" count like the design
        r = rep["cases"].get(name)
        if r is None:
            flag("shrink_crack", "pot", f"the case {name} must pass and is not in the shrinkage report: run cad mold_fea")
            continue
        if bool(q.get("ages")) != ("steps" in r):
            return flag("shrink_crack", "pot", "the job follows the casting through the hours (ages) and the report does not, or the other way round: run cad mold_fea")
        rows[name] = strength_of(r) / max(r["max_tension_MPa"], 1e-6)
    if "design" not in rows:
        return
    name = min(rows, key=rows.get)
    r, margin, strength = rep["cases"][name], rows[name], strength_of(rep["cases"][name])
    when = f" {r['at_h']:g} h after set ({r['state']} a release)" if q.get("ages") else ""
    out["fe"] = {"max_tension_mpa": r["max_tension_MPa"], "at_mm": r["at_mm"], "margin": round(margin, 2), **({"at_h": r["at_h"], "tensile_mpa": strength, "case": name} if q.get("ages") else {})}
    told = rep.get("input")
    if told is not None:
        new = [k for k in sorted(set(q) | set(told)) if k not in ("cast", "report", "also", "margin", "must_pass", "_") and json.loads(json.dumps(q.get(k))) != told.get(k)]
        if new:
            flag("shrink_crack", "pot", f"the shrinkage FEA was run with another {', '.join(new)} than the job has now")
    old = [n for n, h in rep.get("sha", {}).items() if hashes and hashes.get(n) != h]
    if old:
        flag("shrink_crack", "pot", f"the shrinkage FEA was run on other versions of {', '.join(sorted(old)[:6])}")
    if margin < want:
        flag("shrink_crack", "pot", f"solved on the mold: {r['max_tension_MPa']} MPa of tension at {r['at_mm']}{when} against {strength:g} MPa, margin {margin:.2f} where {want} is wanted")


def air_gaps(job, parts, cons, flag, bolts=(), in_fea=()):
    """for every flat seat that carries something: straight down through the plate, is the underside held within SEAT_REACH, or is there up to AIR_MAX of air? Leaning walls and the lowest
    pieces are left out."""
    from scipy.spatial import cKDTree
    say = (job.get("load_path") or {}).get("spans", [])
    E = _downward(cons)
    below = {}
    for (u, l), (_, c) in E.items():
        k = (c["gap"] < 0.25) & (np.abs(c["N"][:, 2]) > 0.3)
        below.setdefault(u, []).append(c["P"][k])
    rows = []
    for (u, l), (_, c) in sorted(E.items()):
        k = (c["gap"] < 0.25) & (np.abs(c["N"][:, 2]) > 0.95)
        if k.sum() * c["dA"] < SEAT_MIN or l not in below:                   # nothing under it at all: it stands on the ground or hangs, other gates look at that
            continue
        P, L = c["P"][k], parts[l]
        loc, ri, tri = L.ray.intersects_location(P - [0, 0, 0.3], np.tile([0, 0, -1.0], (len(P), 1)), multiple_hits=False)
        flat = (np.abs(L.face_normals[tri][:, 2]) > 0.95) & (P[ri][:, 2] - loc[:, 2] < PLATE_MAX)
        loc, top = loc[flat], P[ri[flat]]
        if len(loc) * c["dA"] < SEAT_MIN:
            continue
        S = np.vstack(below[l])
        d, _ = cKDTree(S).query(loc)
        gap = np.full(len(loc), np.inf)
        for n, m in parts.items():
            if n != l:
                q, qi, _ = m.ray.intersects_location(loc - [0, 0, 0.01], np.tile([0, 0, -1.0], (len(loc), 1)), multiple_hits=False)
                np.minimum.at(gap, qi, loc[qi][:, 2] - q[:, 2])
        from scipy import ndimage                                            # seat by seat: one post on air is enough to fail
        ij = np.floor((top[:, :2] - top[:, :2].min(0)) / 6.0).astype(int)
        im = np.zeros(ij.max(0) + 1, bool)
        im[tuple(ij.T)] = True
        lab = ndimage.label(im, np.ones((3, 3)))[0][tuple(ij.T)]
        for q in np.unique(lab):
            j = lab == q
            air = (d[j] > SEAT_REACH) & (gap[j] > 0.25) & (gap[j] < AIR_MAX)
            if j.sum() * c["dA"] < SEAT_MIN or air.mean() <= 0.5:
                continue
            row = {"on": code(l), "from": code(u), "at_mm": top[j].mean(0).round(1).tolist(), "seat_mm2": round(float(j.sum() * c["dA"])), "air_mm": round(float(np.median(gap[j][air])), 1)}
            why = next((s for s in say if re.search(s["part"], l) and str(s.get("why", "")).strip()), None)
            if why and code(l) in in_fea:
                row["span"] = why["why"]
            else:
                flag("air_gap", code(l), f"{code(u)} stands on it at {row['at_mm']} ({row['seat_mm2']} mm2) and {row['air_mm']} mm of air is under the plate, with no support within {SEAT_REACH:.0f} mm"
                     + (": a declared span must also be in the FEA of the stack" if why else ""), at_mm=row["at_mm"])
            rows.append(row)
    for b in bolts:                                                          # a bolt over a hollow: the flanges do not touch around it, tightening bends them together
        q = [c for c in cons if {c["a"], c["b"]} == {b["a"], b["b"]} and not b.get("shims")]
        if b.get("shims"):                                                   # across a shim: the smaller of what its two sides carry
            q = [[c for c in cons if {c["a"], c["b"]} == {b[k], s}] for k in ("a", "b") for s in b["shims"]]
        a = []
        for c in (sum(q[:len(b["shims"])], []), sum(q[len(b["shims"]):], [])) if b.get("shims") else (q,):
            a.append(0.0)
            for x in c:
                d = x["P"] - b["at"]
                t = d @ b["axis"]
                a[-1] += float(((np.linalg.norm(d - np.outer(t, b["axis"]), axis=1) < 10) & (np.abs(t) < 3) & (x["gap"] < 0.6)).sum() * x["dA"])
        a = min(a)
        if a < 50:
            flag("air_gap", b["pair"], f"bolt at {np.round(b['at'], 1).tolist()}: the flanges touch over {a:.0f} mm2 within 10 mm of it, the rest is air", at_mm=np.round(b["at"], 1).tolist())
            rows.append({"bolt": b["pair"], "touch_mm2": round(a)})
    return rows


# ------------------------------------------------------------------ release
def ring_layers(cast, lo, res):
    """z of every layer where the casting is a closed ring (it encloses empty space), i.e. where shrinkage clamps the core"""
    from scipy import ndimage
    z = []
    for k in range(len(cast)):
        if cast[k].any() and (ndimage.binary_fill_holes(cast[k]) & ~cast[k]).sum() * res * res > 400:
            z.append(lo[2] + (k + 0.5) * res)
    return np.array(z)


def release_gate(core, cons, pulls, grip, ring_z, res, wall, mu, hoop, job, holes, safety, flag):
    """core: part names; grip: {name: N}. The friction of the closing ring acts on side faces until the first piece of that height is out."""
    order = [c for c in job.get("demold_order", [])]
    rank = {n: order.index(code(n)) if code(n) in order else -1 for n in core}
    missing = [code(n) for n in core if order and rank[n] < 0]
    if missing:
        flag("demold_order", "core", f"demold_order leaves out {', '.join(missing)}")
    live = np.ones(len(ring_z), bool)
    feats, puller = job.get("pull_features", {}), job.get("puller")
    rows = {}
    need_tool = 0.0
    for n in sorted(core, key=lambda n: rank[n]):
        side = 0.0
        sides = []
        d = pulls.get(n)
        zs = []
        for c in cons:
            if n not in (c["a"], c["b"]) or d is None:
                continue
            o = c["b"] if c["a"] == n else c["a"]
            if o not in core:
                continue
            N = c["N"] if c["a"] == n else -c["N"]
            r = c["P"][:, :2] / np.maximum(np.linalg.norm(c["P"][:, :2], axis=1, keepdims=True), 1e-9)
            tang = np.abs(-r[:, 1] * N[:, 0] + r[:, 0] * N[:, 1]) > 0.7          # faces that the hoop force squeezes
            if tang.sum() * c["dA"] < 200:
                continue
            z = c["P"][tang][:, 2]
            hit = live & (ring_z >= z.min()) & (ring_z <= z.max())
            s = float(np.clip(-(N[tang] @ d).mean(), -1, 1))                     # sine of the taper: > 0 frees as it moves
            T = hoop * wall * hit.sum() * res
            f = max(0.0, T * (mu * math.sqrt(1 - s * s) - s))
            side += f
            zs.append((z.min(), z.max()))
            sides.append({"with": code(o), "thrust_n": round(T), "taper_deg": round(math.degrees(math.asin(s)), 1), "friction_n": round(f)})
        if order:
            z0 = [z for z in zs]
            for a, b in z0:
                live &= ~((ring_z >= a) & (ring_z <= b))
        F = grip[n] + side
        ft = next((v for k, v in feats.items() if re.search(k, n)), None)
        rows[n] = {"grip_n": round(grip[n]), "side_friction_n": round(side), "release_n": round(F), "needed_n": round(F * safety), "sides": sides}
        need_tool = max(need_tool, F * safety)
        if not ft:
            flag("pull_feature", code(n), f"no rated pull feature; release takes {F:.0f} N, {F * safety:.0f} N with safety {safety}")
            continue
        rated = float(ft["count"]) * float(ft["rated_n"])
        rows[n]["rated_n"] = rated
        if not ft.get("basis"):
            flag("pull_feature", code(n), "the pull feature's rating has no basis")
        if ft.get("through_holes", 0) > holes[n]:
            flag("pull_feature", code(n), f"{ft['through_holes']} pull holes declared, {holes[n]} through holes in the STL")
        if rated < F * safety:
            flag("pull_feature", code(n), f"pull feature rated {rated:.0f} N under {F * safety:.0f} N ({F:.0f} N x {safety})")
    if need_tool > HAND_PULL_N:
        if not puller or not puller.get("basis"):
            flag("puller", "core", f"{need_tool:.0f} N is not a hand pull ({HAND_PULL_N:.0f} N): name a puller with its capacity and basis")
        elif puller["capacity_n"] < need_tool:
            flag("puller", "core", f"puller {puller['capacity_n']:.0f} N under the {need_tool:.0f} N needed")
    return rows


# ------------------------------------------------------------------ all of it
def through_shims(parts, names, shims, near=0.3, thick=4.0):
    """contacts of pieces that do not touch but clamp a shim between them: the two faces as seen across it, with the shim's names in "shims". A shim counts when both pieces lie on it."""
    S = [n for n in parts if re.search(shims, n)]
    by = lambda s, n: np.all(parts[s].bounds[0] < parts[n].bounds[1] + 1) and np.all(parts[n].bounds[0] < parts[s].bounds[1] + 1)
    hold = {s: {n for n in names if by(s, n) and sum(c["area_cm2"] for c in contacts({s: parts[s], n: parts[n]}, near)) > 0.5} for s in S}
    out = []
    for a, b in itertools.combinations(names, 2):
        via = [s for s in S if a in hold[s] and b in hold[s]]
        for c in contacts({a: parts[a], b: parts[b]}, thick) if via else ():
            out.append({**c, "shims": via})
    return out


def joint_gates(job, parts, names, core, force, moment, P, flag, cast_at=None):
    """contacts, clearance, pairs, bolts and the vertical balance. names: closed mold parts; returns (report, contacts, bolts).
    job "shims": regex of loose shims (role hardware) that hold seams open for the pour: a bolt may go through such a seam, and every shim has to lie between two pieces."""
    bolt = {**BOLT, **{k: v for k, v in job.get("bolt", {}).items()}}
    M = {n: parts[n] for n in names}
    cons = contacts(M)
    shimmed = through_shims(parts, names, job["shims"]) if job.get("shims") else []
    idle = [code(n) for n in parts if job.get("shims") and re.search(job["shims"], n) and not any(n in c["shims"] for c in shimmed)]
    if idle:
        flag("unfastened_pair", idle[0], f"{len(idle)} shims do not lie between two pieces: {', '.join(idle[:6])}")
    far = {frozenset((c["a"], c["b"])) for c in shimmed}
    cons = [c for c in cons if frozenset((c["a"], c["b"])) not in far] + shimmed
    bolts = find_bolts(M, cons, bolt)
    bolt_room({n: m for n, m in parts.items()}, bolts, bolt, job.get("bolt_rules", ()), cast_at)
    for b in bolts:
        if b["problems"]:
            flag("bolt_room", b["pair"], f"bolt at {np.round(b['at'], 1).tolist()}: " + " | ".join(b["problems"]), at_mm=np.round(b["at"], 1).tolist())
    say = job.get("joints", [])
    used = [0] * len(say)
    pairs = []
    cmin = float(job.get("clearance", {}).get("side_mm", SIDE_CLEARANCE))
    bolted = {}
    for b in bolts:
        bolted[b["pair"]] = bolted.get(b["pair"], 0) + 1
    for c in cons:
        ab = f"{code(c['a'])}/{code(c['b'])}"
        row = {"pair": ab, "area_cm2": round(c["area_cm2"], 1), "bolts": bolted.get(ab, 0), **({"shims": [code(s) for s in c["shims"]]} if "shims" in c else {})}
        side = np.abs(c["N"][:, 2]) < 0.9
        if side.sum() * c["dA"] > 100:
            row["side_gap_mm"] = round(float(np.median(c["gap"][side])), 3)
            if np.median(c["gap"][side]) < cmin - 0.01:                    # 0.01: float noise of a binary STL 0.3 m from the origin
                flag("no_clearance", ab, f"side faces are {row['side_gap_mm']} mm apart, {cmin} mm wanted: printed faces will not go together")
        if c["area_cm2"] > MIN_PAIR_CM2 and not row["bolts"]:
            for i, s in enumerate(say):
                if (re.search(s["a"], c["a"]) and re.search(s["b"], c["b"])) or (re.search(s["a"], c["b"]) and re.search(s["b"], c["a"])):
                    if str(s.get("why", "")).strip():
                        row["held_by"] = f"{s.get('how', 'reason')}: {s['why']}"
                        used[i] += 1
                        break
            else:
                flag("unfastened_pair", ab, f"touch over {c['area_cm2']:.0f} cm2 with no bolt, clamp or written reason")
        pairs.append(row)
    clamps = [(s["a"], s["b"], float(s["force_n"]), int(s.get("count", 1))) for s in say if s.get("how") == "clamp" and s.get("force_n")]
    hull = [n for n in names if n not in core]
    tie = P.get("tie")
    cap_ = next((n for n in hull if tie and re.search(tie["a"], n)), None)
    if cap_ and core:
        rows = [{**r, "case": k} for k, (f, m) in tied_forces(core, force, moment, cap_, cons, hull).items() for r in joint_balance(hull, cons, bolts, f, m, clamps)]
        rows += [{**r, "case": "shell alone"} for r in joint_balance(hull, cons, bolts, force, moment, clamps)]
    else:
        rows = joint_balance(hull, cons, bolts, force, moment, clamps)
    S, cap = P["safety"], P["thread_pullout_n"]
    for r in rows:
        if r.get("locked"):
            continue
        w = "+".join(r["joint"][:3]) + ("..." if len(r["joint"]) > 3 else "") + f" z {r['z']}"
        load = max(abs(r["lift_n"]), r["tip_nm"] * 1000 / 100.0)
        if load > 1.0 and r["unbalanced"] > 0.05:
            flag("joint_lift", w, f"net lift {r['lift_n']:.0f} N, tipping {r['tip_nm']:.0f} N m: {r['bolts']} bolts and {r['clamps']} clamps cannot balance it")
        elif r["worst_bolt_n"] and r["worst_bolt_n"] * S > cap:
            flag("joint_lift", w, f"worst bolt {r['worst_bolt_n']:.0f} N x{S} over {cap:.0f} N (lift {r['lift_n']:.0f} N, tipping {r['tip_nm']:.0f} N m, {r['bolts']} bolts)")
        if r["clamp_over"]:
            flag("joint_lift", w, f"clamps loaded to {max(r['clamp_over'])} N, over their rating")
    torque = torque_gate(P, rows, bolts, bolt, flag)
    rep = {"pairs": pairs, "joints": rows, "torque": torque, "declared": [{**s, "pairs_covered": u} for s, u in zip(say, used)],
           "bolts": [{k: (np.round(v, 1).tolist() if isinstance(v, np.ndarray) else v) for k, v in b.items() if k not in ("ways", "a", "b")} for b in bolts],
           "hardware": {"bolts": len(bolts), "nuts": len(bolts), "lock_washers": len(bolts), "flat_washers": sum(b["head_washers"] + (b.get("nut") != "pocket") for b in bolts)}}
    return rep, cons, bolts
