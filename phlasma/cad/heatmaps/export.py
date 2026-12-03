"""Heat-map data for a mechanism. Run inside one design version folder: python export.py walls|machine|tilt|clear OUT.json
Reusable pattern: each mode returns plain numbers + geometry; the page (heat.html) does all colouring and text."""
import sys, json, math, base64, itertools, os
sys.path.insert(0, "kit"); sys.path.insert(0, ".")
import numpy as np
mode, OUT = sys.argv[1], sys.argv[2]
b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()
PLATES = ["drum lamination", "drum rear plate", "Z bearing retainer", "cradle cheek", "geneva wheel", "geneva locking disc", "geneva crank"]


def walls():
    exec(open("make_cutfiles.py").read().split("rows = []")[0].replace("Path(__file__).parent", 'Path(".")'), globals())
    from shapely.geometry import Polygon
    from shapely import contains_xy
    from scipy.spatial import cKDTree
    res = {}
    for name, mat, inch, qty, ax, src in JOBS:
        if name not in PLATES: continue
        s = src[name].solids()[0]
        c = s.bounding_box().center()
        n = {"u": (0, 1, 0), "z": (0, 0, 1), "x": (1, 0, 0), "y": (0, 1, 0)}[ax]
        pl = Plane(origin=(c.X, c.Y, c.Z), x_dir=(0, 1, 0) if ax == "x" else (1, 0, 0), z_dir=n)
        sec = s & (pl * Box(3000, 3000, 0.01))
        f = max((f for f in pl.to_local_coords(sec).faces() if abs(f.normal_at().Z) > 0.99), key=lambda f: f.center().Z)
        loops = []
        for w in [f.outer_wire()] + list(f.inner_wires()):
            pts = []
            for e in w.order_edges():
                k = max(2, int(e.length / 0.1))
                pts += [((e @ (i / k)).X, (e @ (i / k)).Y) for i in range(k + 1)]
            loops.append(np.array(pts))
        outer = loops[0]
        lo, hi = outer.min(0), outer.max(0)
        px = max(hi - lo) / 420.0
        W, Hh = (int(v) + 1 for v in (hi - lo) / px)
        gx, gy = np.meshgrid(lo[0] + (np.arange(W) + .5) * px, hi[1] - (np.arange(Hh) + .5) * px)
        def ring(l):  # polygon from an edge-ordered loop
            return Polygon(l).buffer(0)
        inside = contains_xy(ring(outer), gx, gy)
        for h in loops[1:]:
            inside &= ~contains_xy(ring(h), gx, gy)
        P = np.c_[gx[inside], gy[inside]]
        D = np.sort(np.stack([cKDTree(l).query(P, workers=8)[0] for l in loops], 1), 1)
        width = D[:, 0] + D[:, 1] if len(loops) > 1 else np.full(len(P), 99.0)
        t = inch * 25.4; need = max(1.0, 0.5 * t)
        # thinnest wall: exact loop-to-loop distance (same rule as the shop check)
        thin = min((cKDTree(loops[i]).query(loops[j])[0].min() for i in range(len(loops)) for j in range(i + 1, len(loops))), default=99)
        g = np.zeros(inside.shape, np.uint8)
        g[inside] = np.clip(width / need / 3.0 * 253, 0, 253).astype(np.uint8) + 1
        res[name] = dict(w=W, h=Hh, mm_per_px=round(px, 4), thin_mm=round(float(thin), 2), need_mm=round(need, 2), sheet_mm=round(t, 2), grid=b64(g))
    return res


def tess(shapes, tol):
    V, F, n = [], [], 0
    for s in shapes:
        v, t = s.tessellate(tol, 0.5)
        if not t: continue
        V += [(p.X, p.Y, p.Z) for p in v]; F += [(a + n, b + n, c + n) for a, b, c in t]; n += len(v)
    return np.array(V, np.float32), np.array(F, np.uint32)


def pack(V, F):
    q = np.round(V * 20).astype(np.int16)                     # 0.05 mm
    u, inv = np.unique(q, axis=0, return_inverse=True)
    F = inv.reshape(-1)[F]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]
    return dict(v=b64(u.astype(np.int16)), f=b64(F.astype(np.uint32)))


GROUPS = {"drum": lambda n: n.startswith("geneva stepper"), "tiltm": lambda n: "NEMA 23" in n and n.startswith("pitch"),
          "gearbox": lambda n: "NMRVS30" in n, "lift": lambda n: n.startswith("Z stepper"), "stroke": lambda n: n.startswith("Y stepper")}


def machine():
    import stinger as S
    ps = S.build("hone")
    out = {}
    for g, fn in GROUPS.items():
        sel = [p.shape for p in ps if fn(p.name)]
        assert sel, g
        out[g] = pack(*tess(sel, 0.4))
    skip = ("screws", "tubing", "label", "stamp", "camera|", "Octopus", "Raspberry", "washer", "grease", "connector board", "ring ")
    rest = [p.shape for p in ps if not any(f(p.name) for f in GROUPS.values()) and not any(k in p.name for k in skip)
            and max(p.shape.bounding_box().size.X, p.shape.bounding_box().size.Y, p.shape.bounding_box().size.Z) > 14]
    out["rest"] = pack(*tess(rest, 1.5))
    return out


def tilt():
    src = open(os.environ.get("TILTLOAD", "tiltload.py")).read().split("json.dump(dict(worst_Nm")[0]
    exec(src, globals())
    cells = {}
    for sub in subsets:
        w = worst(0, [sub])
        for m, v in w.items():
            cells.setdefault(m, []).append(round(v[0], 2))
    return dict(subsets=subsets, modes=cells, rated=RATED)


def clear():
    import stinger as S
    import trimesh
    from scipy.spatial import cKDTree
    stone_names = {n for n, s, m in S.stone_table(0, 24, 0, 0, 0)}
    states = [("hone", 0), ("micro", 0), ("lift", 0), ("back", 0), ("inspect", 0), ("flatten", 0), ("lift", 30),
              ("swing-60", 0), ("swing-30", 0), ("swing0", 0), ("swing30", 0)]
    movers = lambda i: [(n, s) for n, s, m in S.drum(i) + S.chambers(i, 25.0) + S.cradle(i, 90.0) if not n.startswith("chisel blade") and not m.startswith("ext|") and "Dia-Flat" not in n]   # ext| = zero-size render stand-ins; the rest are meant to touch
    base = movers(0)
    mv, mf = tess([s for n, s in base], 2.0)
    mv, mf = trimesh.remesh.subdivide_to_size(mv, mf, 12.0, max_iter=12)
    best = np.full(len(mv), 1e9); per = {}
    for st, idx in states:
        p, tz, *_ = S.pose(st)
        L = S.L_pose(p, tz)
        ps = S.build(st, idx)
        tv, tf = tess([q.shape for q in ps if q.name in stone_names], 1.0)
        cloud = trimesh.Trimesh(tv, tf, process=False).sample(400000)
        tree = cKDTree(np.vstack([cloud, tv]))
        # moving surface in world: transform the index-0 mesh by pose (and drum index about its axle for the drum parts)
        o = L * __import__("build123d").Vertex(0, 0, 0); ax = [L * __import__("build123d").Vertex(*e) for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
        R = np.array([[a.X - o.X, a.Y - o.Y, a.Z - o.Z] for a in ax]).T
        verts = mv
        if idx:
            mi = [(n, s) for n, s in movers(idx)]
            v2, f2 = tess([s for n, s in mi], 2.0)
            v2, f2 = trimesh.remesh.subdivide_to_size(v2, f2, 12.0, max_iter=12)
            d = tree.query(v2 @ R.T + np.array([o.X, o.Y, o.Z]), workers=16)[0]
            per[f"{st} turned {idx}"] = round(float(d.min()), 1)
            continue
        d = tree.query(verts @ R.T + np.array([o.X, o.Y, o.Z]), workers=16)[0]
        best = np.minimum(best, d); per[st] = round(float(d.min()), 1)
    tv, tf = tess([s for n, s, m in S.stone_table(0, 24, 0, 0, 0) if not any(k in n for k in ("tubing", "camera|", "screws", "label", "stamp", "grease", "pump", "nozzle", "mist"))], 2.5)
    L = S.L_pose(*S.pose("lift")[:2])
    from build123d import Vertex
    o = L * Vertex(0, 0, 0); ax = [L * Vertex(*e) for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    R = np.array([[a.X - o.X, a.Y - o.Y, a.Z - o.Z] for a in ax]).T
    world = (mv @ R.T + np.array([o.X, o.Y, o.Z])).astype(np.float32)
    q = np.round(world * 20).astype(np.int16)
    return dict(move=dict(v=b64(q), f=b64(mf.astype(np.uint32)), d=b64(np.clip(best, 0, 254).astype(np.uint8))), still=pack(tv, tf), per_state=per, min_mm=round(float(best.min()), 1))


json.dump(globals()[mode](), open(OUT, "w"))
print(mode, OUT, os.path.getsize(OUT) // 1024, "kB")
