"""Ballistic splash map: droplets from the 3 mist nozzles, the rinse nozzle and the air jet, plus one bounce of secondary splash off
whatever they hit, flown through the CAD part bounding boxes (conservative: a box is bigger than the part). Counts which electronic parts get wet."""
import sys, math, re, json, numpy as np
sys.path.insert(0, "kit"); sys.path.insert(0, ".")
import stinger as S
rng = np.random.default_rng(1)
COVER_OPEN_SIM = False   # the cover is closed for every wet move; set True to see what an open window would collect
g = 9810.0  # mm/s^2
def boxes(sx, state="hone"):
    ps = S.build(state, 0, sx, None, 0)
    B = []
    for p in ps:
        b = p.shape.bounding_box()
        B.append((p.name, np.array([b.min.X, b.min.Y, b.min.Z]), np.array([b.max.X, b.max.Y, b.max.Z])))
    return B
ELEC = [("camera splash cover", r"^camera\|splash cover"), ("camera window + bezel", r"^camera\|(splash window|bezel)"), ("camera lens, ring, board", r"^camera\|(16 mm|lens glass|NeoPixel|LED|C-mount|camera board|FPC)"), ("camera housing + servo", r"^camera\||camera mount"), ("camera node (Pi Zero)", r"^camera node"), ("X stepper", r"^X stepper"), ("Y stepper", r"^Y stepper"), ("Z stepper", r"^Z stepper"),
        ("pitch motor", r"^pitch worm drive\|NEMA 23"), ("Geneva stepper", r"^geneva stepper"), ("Geneva hall sensor", r"geneva hall"),
        ("AS5600 encoder", r"AS5600|encoder magnet|encoder bracket"), ("load cell", r"^Z load cell"), ("controller box (Pi, Octopus)", r"^controller box|^Octopus|^Raspberry"),
        ("24 V supply", r"^24 V\|"), ("pumps", r"pump (head|motor|terminals)"), ("float switches", r"float switch")]
def classify(n):
    for k, rx in ELEC:
        if re.search(rx, n): return k
    return None
def run(sx, N=700, state="hone"):
    B = boxes(sx, state)
    names = [b[0] for b in B]; lo = np.array([b[1] for b in B]); hi = np.array([b[2] for b in B])
    src = [i for i, n in enumerate(names) if re.search(r"nozzle|\|bar$|manifold|barb|line|block|hanger|push fitting|stone pan|stone |chisel|guide|jaw", n) is None]
    def pick(rx): return [i for i, n in enumerate(names) if re.search(rx, n)]
    out = {}
    # sources: (point, unit dir, speed mm/s, half angle deg, share)
    def tip(n):
        i = pick(n)[0]; return (lo[i] + hi[i]) / 2
    srcs = []
    for k in range(3):
        c = tip(rf"^mist {k}\|nozzle$"); srcs.append(("mist", c, np.array([0, -0.9, -0.44]), 4000, 33, 1.0))
    ax = np.array([0, -math.cos(math.radians(35)), -math.sin(math.radians(35))])      # camera axis, 35 deg down
    wi = pick(r"^camera\|splash window$")
    lens = (lo[wi[0]] + hi[wi[0]]) / 2 if wi else None
    def toward(c):                                                                     # jets are toed in at the edge, 155 mm out
        if lens is None: return ax
        v = lens + 155 * ax - c; return v / np.linalg.norm(v)
    c = tip(r"^rinse nozzle\|nozzle$"); srcs.append(("rinse", c, toward(c), 5000, 8, 1.0))
    c = tip(r"^air jet\|nozzle$"); srcs.append(("air", c, toward(c), 9000, 8, 0.5))
    solid = np.ones(len(names), bool)
    for i, n in enumerate(names):
        if re.search(r"nozzle|barb|\bline\b|tube|ribbon|FPC|^camera\|(splash window|splash cover|bezel)", n): solid[i] = False
    # the window, bezel and cover are tested exactly in the camera's own frame (a bounding box of a thin tilted disc is far too big)
    CAMW = dict(win=0, cover=0, bezel=0)
    O = (lens - 2.5 * ax) if lens is not None else None
    L, H = lo[solid], hi[solid]; idx = np.where(solid)[0]
    hit_count = {}
    wet_first = {}
    def fly(p0, v0, depth):
        P = p0.copy(); V = v0.copy(); alive = np.ones(len(P), bool); res = np.full(len(P), -1); pos = P.copy()
        for step in range(200):
            dt = 0.004
            Pn = P + V * dt; Pn[:, 2] -= 0.5 * g * dt * dt; V[:, 2] -= g * dt
            if O is not None:
                lyP = -((P - O) @ ax); lyN = -((Pn - O) @ ax)
                def rad_at(t):
                    Q = P + (Pn - P) * t[:, None] - O; return np.linalg.norm(Q - (Q @ ax)[:, None] * ax, axis=1)
                for plane, rmax, key in ((-6.5, 37.0, "cover"), (-4.6, 37.0, "bezel"), (-3.0, 33.4, "win")):
                    with np.errstate(divide="ignore", invalid="ignore"):
                        t = (plane - lyP) / (lyN - lyP)
                    c_ = alive & (lyP < plane) & (lyN >= plane) & (t >= 0) & (t <= 1)
                    if c_.any():
                        r_ = rad_at(np.where(c_, t, 0.0))
                        if key == "cover" and not COVER_OPEN_SIM:
                            m_ = c_ & (r_ < rmax); CAMW["cover"] += int(m_.sum()); alive[m_] = False
                        elif key == "bezel":
                            m_ = c_ & (r_ < rmax) & (r_ > 33.4); CAMW["bezel"] += int(m_.sum()); alive[m_] = False
                        elif key == "win":
                            m_ = c_ & (r_ < rmax); CAMW["win"] += int(m_.sum()); alive[m_] = False
            # swept test: segment P->Pn against all boxes (slab)
            d = Pn - P
            with np.errstate(divide="ignore", invalid="ignore"):
                t1 = (L[None] - P[:, None]) / d[:, None]; t2 = (H[None] - P[:, None]) / d[:, None]
            tn = np.nanmax(np.minimum(t1, t2), axis=2); tf = np.nanmin(np.maximum(t1, t2), axis=2)
            inside0 = np.all((P[:, None] >= L[None]) & (P[:, None] <= H[None]), axis=2)
            hit = (tn <= tf) & (tf >= 0) & (tn <= 1) & (~inside0)
            first = np.where(hit, tn, 9).argmin(axis=1); anyhit = hit.any(axis=1) & alive
            for j in np.where(anyhit)[0]:
                res[j] = idx[first[j]]; pos[j] = P[j] + d[j] * max(tn[j, first[j]], 0); alive[j] = False
            P = np.where(alive[:, None], Pn, P)
            if not alive.any(): break
        return res, pos
    for s_name, c0, dirv, v, ha, share in srcs:
        n = int(N * share)
        d0 = dirv / np.linalg.norm(dirv)
        a = np.radians(ha) * np.sqrt(rng.random(n)); ph = rng.random(n) * 2 * np.pi
        u = np.cross(d0, [1, 0, 0]); u /= np.linalg.norm(u); w = np.cross(d0, u)
        dirs = (np.cos(a)[:, None] * d0 + np.sin(a)[:, None] * (np.cos(ph)[:, None] * u + np.sin(ph)[:, None] * w))
        P0 = np.repeat(c0[None], n, 0) + dirs * 3.0
        res, pos = fly(P0, dirs * v, 0)
        # one bounce: secondary splash from impact, speed 15 % of impact, random upper hemisphere
        m = res >= 0
        for j in np.where(m)[0]:
            k = classify(names[res[j]]);
            if k: hit_count[(s_name, k, "direct")] = hit_count.get((s_name, k, "direct"), 0) + 1
        nb = int(m.sum()); 
        sec = rng.normal(size=(nb * 3, 3)); sec[:, 2] = np.abs(sec[:, 2]) + 0.2; sec /= np.linalg.norm(sec, axis=1)[:, None]
        Psec = np.repeat(pos[m], 3, 0) + sec * 1.5
        r2, _ = fly(Psec, sec * v * 0.15, 1)
        for j in r2[r2 >= 0]:
            k = classify(names[j])
            if k: hit_count[(s_name, k, "splash")] = hit_count.get((s_name, k, "splash"), 0) + 1
        out[s_name] = dict(direct_hits=int(m.sum()), n=n)
    out['camera_exact'] = dict(CAMW)
    return out, hit_count, names, lo, hi
if __name__ == "__main__":
    allr = {}
    for sx in (0, 111):
        o, hc, names, lo, hi = run(sx)
        agg = {}
        for (s, k, kind), c in hc.items(): agg[f"{k}|{kind}"] = agg.get(f"{k}|{kind}", 0) + c
        allr[sx] = agg; print(sx, o, agg)
    json.dump(allr, open("splash_result.json", "w"), indent=1)
