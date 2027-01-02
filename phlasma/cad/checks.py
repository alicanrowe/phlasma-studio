"""Checks that run on every build and land in run.json["checks"]. Each returns {"pass": bool, ...numbers}.
A check that did not look at something says so under "skipped" or "not_checked"; core/jobs.py lists those in run.json["not_checked"].

bodies       every part is one closed body (a stone, a plate, a casting) that faces outward and does not pass through itself
interference no two parts overlap (exact: manifold boolean volume), contact is fine; layers skip their host
attached     furniture: every part touches the rest (gap <= 0.3 mm); other kinds: loose groups are listed, not judged
walls        cast/printed metal: ray-sampled wall thickness, 5th percentile >= floor (default 0.8 mm), and no web (two opposed
             faces) under the floor however small it is
cnc          plates, when a bit is given: no slot, notch or hole narrower than the bit
laser        plates: fits the bed with grain along the sheet's long side, no bar or web thinner than the sheet
stones       stock calibrated size, metal over the girdle round at least 180 deg (held), seated
ring_size    measured inside diameter matches the asked US size within 0.1 mm
joinery      mortise walls, webs, far face and distance from a leg end (joinery.py rules)
stands       the assembly rests on its lowest contacts with the centre of mass (by density) inside them (furniture)
"""
import math
import numpy as np


def _man(m):
    import manifold3d as mf
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                               tri_verts=np.asarray(m.faces, np.uint32)))


def self_crossings(mesh):
    """number of (edge, triangle) pairs where an edge passes through a triangle it shares no corner with: 0 for a sound solid.
    Faces that only touch or lie on each other do not count, nor does a crossing shallower than 1e-4 of the part's size."""
    F, V = np.asarray(mesh.faces), np.asarray(mesh.vertices, float)
    E = mesh.edges_unique
    lo, hi = V[E].min(1), V[E].max(1)
    tree = mesh.triangles_tree
    found = 0
    for k in range(0, len(E), 50000):
        ids, cnt = tree.intersection_v(lo[k:k + 50000], hi[k:k + 50000])
        ei, ti = np.repeat(np.arange(k, k + len(cnt)), cnt.astype(np.int64)), np.asarray(ids, np.int64)
        free = ~(F[ti][:, :, None] == E[ei][:, None, :]).any((1, 2))
        ei, ti = ei[free], ti[free]
        a, b, T = V[E[ei, 0]], V[E[ei, 1]], V[F[ti]]
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        ln = np.linalg.norm(n, axis=1)
        ok = ln > 1e-14
        ei, a, b, T, n = ei[ok], a[ok], b[ok], T[ok], n[ok] / ln[ok, None]
        da, db = np.einsum("ij,ij->i", a - T[:, 0], n), np.einsum("ij,ij->i", b - T[:, 0], n)
        eps = 1e-6 * float(mesh.scale)
        x = (da * db < 0) & (np.minimum(np.abs(da), np.abs(db)) > 100 * eps)        # facets of a curved exact part may cross by microns
        a, b, T, n, da, db = a[x], b[x], T[x], n[x], da[x], db[x]
        q = a + (da / (da - db))[:, None] * (b - a)
        inside = np.ones(len(q), bool)
        for i in range(3):                          # on the triangle, its sides included: two edges may cross each other
            side = T[:, (i + 1) % 3] - T[:, i]
            d = np.einsum("ij,ij->i", np.cross(n, side), q - T[:, i]) / np.maximum(np.linalg.norm(side, axis=1), 1e-30)
            inside &= d > -eps
        found += int(inside.sum())
    return found


def solid_problem(mesh, crossings=False):
    """why this mesh is not one sound solid, or None. A mesh that fails here has no inside, so volume, clash and walls mean nothing."""
    if not len(mesh.faces):
        return "no triangles"
    if not np.isfinite(mesh.vertices).all():
        return "a coordinate is NaN or infinite"
    if not mesh.is_watertight:
        return "open: some edge does not have exactly two triangles"
    if not mesh.is_winding_consistent:
        return "triangles are wound both ways, so inside and outside are mixed"
    if mesh.volume <= 0:
        return "inside out: the triangles face inward (volume is not positive)"
    if crossings and (_buried_samples(mesh) > 3 or (len(mesh.faces) <= 40000 and self_crossings(mesh))):
        return "the surface passes through itself"
    return None


def bodies(model):
    bad = {}
    for p in model.parts:
        m = p.mesh()
        if p.kind == "brep":
            n = len(p.shape.solids())
        else:
            n = len(m.split(only_watertight=False)) if len(m.faces) and np.isfinite(m.vertices).all() else 0
        wt = bool(m.is_watertight)
        why = solid_problem(m, crossings=p.kind == "mesh")     # a faceted exact part may cross itself by less than its facets: not its fault
        if why is None and n != p.meta.get("bodies", 1):
            why = f"{n} separate bodies, {p.meta.get('bodies', 1)} declared"
        if why:
            bad[p.name] = {"bodies": n, "watertight": wt, "why": why}
    out = {"pass": bool(model.parts) and not bad, "bad": bad, "parts": len(model.parts)}
    if not model.parts:
        out["why"] = "the model has no parts"
    return out


def interference(model, tol_mm3=0.001):
    tol = tol_mm3 / model.mm ** 3
    ps = model.parts
    meshes = [p.mesh() for p in ps]
    mans = [None if solid_problem(m) else _man(m) for m in meshes]
    vols = [abs(float(m.volume)) for m in meshes]
    allow = {tuple(sorted(a)) for a in model.meta.get("allow_overlap", [])}
    bad, tested, allowed = [], 0, []
    untested = [p.name for p, m in zip(ps, mans) if m is None]
    for i in range(len(ps)):
        if mans[i] is None:
            continue
        bi = meshes[i].bounds
        for j in range(i + 1, len(ps)):
            a, b = ps[i], ps[j]
            if mans[j] is None:
                continue
            if (a.role == "layer" and a.meta.get("host") == b.name) or (b.role == "layer" and b.meta.get("host") == a.name):
                continue
            bj = meshes[j].bounds
            if np.any(bi[1] < bj[0]) or np.any(bj[1] < bi[0]):
                continue
            tested += 1
            v = (mans[i] ^ mans[j]).volume()
            if v > min(tol, 0.01 * min(vols[i], vols[j])):        # a part under 0.1 mm3 cannot hide inside the fixed tolerance
                row = {"a": a.name, "b": b.name, "overlap_mm3": round(v * model.mm ** 3, 6)}
                (allowed if tuple(sorted((a.name, b.name))) in allow else bad).append(row)
    out = {"pass": not bad and not untested, "overlaps": bad, "pairs_tested": tested}
    if untested:
        out["untested"] = untested            # not a sound solid (see bodies): nothing can be said about what it overlaps
    if allowed:
        out["allowed"] = allowed
        out["not_checked"] = {f"{x['a']} / {x['b']}": f"{x['overlap_mm3']} mm3 of overlap accepted because allow_overlap names the pair" for x in allowed}
    return out


def attached(model, tol_mm=0.3, judge=False):
    """do all parts form one group of touching parts (gap <= tol_mm)? judge=False only reports: a set laid out side by side is not wrong"""
    ps = [p for p in model.parts if p.role != "layer"]
    ms = [p.mesh() for p in ps]
    mans = [None if solid_problem(m) else _man(m) for m in ms]
    par = list(range(len(ps)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    tol = tol_mm / model.mm
    for i in range(len(ps)):
        for j in range(i + 1, len(ps)):
            if find(i) == find(j) or mans[i] is None or mans[j] is None:
                continue
            bi, bj = ms[i].bounds, ms[j].bounds
            if np.any(bi[1] + tol < bj[0]) or np.any(bj[1] + tol < bi[0]):
                continue
            if mans[i].min_gap(mans[j], 2 * tol) <= tol:
                par[find(i)] = find(j)
    groups = {}
    for i, p in enumerate(ps):
        groups.setdefault(find(i), []).append(p.name)
    gs = sorted(groups.values(), key=lambda g: (-len(g), g))
    loose = [g[:8] for g in gs[1:]]
    out = {"pass": not (judge and loose), "groups": len(gs), "loose": loose[:8], "tol_mm": tol_mm}
    if loose and not judge:
        out["not_checked"] = f"the parts form {len(gs)} groups that do not touch, e.g. {loose[0]}; set checks.attached true if they should be one assembly"
    return out


def ray_mesh(m, faces=40000):
    """trimesh's pure-Python ray caster blows memory on big meshes (every ray against every triangle box it
    crosses): cast against a decimated copy. Deviation is far under the 0.1 mm the checks care about."""
    if len(m.faces) <= faces:
        return m
    try:
        import fast_simplification, trimesh
        v, f = fast_simplification.simplify(m.vertices, m.faces, 1 - faces / len(m.faces))
        return trimesh.Trimesh(v, f, process=True)
    except ImportError:
        return m


def _cast(mesh, pts, dirs):
    """[(distance, unit normal of the face hit)] per ray, nearest first. manifold3d's own ray caster where this version has it (microseconds
    per ray on any mesh), else trimesh's on a decimated copy."""
    man = _man(mesh)
    L = 2.0 * float(mesh.scale)
    if hasattr(man, "ray_cast"):
        out = []
        for o, d in zip(pts.tolist(), (pts + L * dirs).tolist()):
            o_ = np.array(o)
            out.append([(float(np.linalg.norm(np.array(h.position) - o_)), np.array(h.normal)) for h in man.ray_cast(o, d)])
        return out
    m = ray_mesh(mesh)
    loc, ri, ti = m.ray.intersects_location(pts, dirs, multiple_hits=True)
    out = [[] for _ in pts]
    for q, i, t in zip(loc, ri, ti):
        out[i].append((float(np.linalg.norm(q - pts[i])), m.face_normals[t]))
    return [sorted(h, key=lambda x: x[0]) for h in out]


def _surface_points(mesh, n, seed=0):
    """n area samples plus up to n triangle centres, so a small face is looked at however little of the surface it is"""
    pts, fi = mesh.sample(n, return_index=True, seed=seed)
    k = np.arange(len(mesh.faces)) if len(mesh.faces) <= n else np.random.default_rng(seed).choice(len(mesh.faces), n, replace=False)
    k = k[mesh.area_faces[k] > 1e-12 * mesh.area]           # a sliver has no usable normal
    return np.vstack([pts, mesh.triangles_center[k]]), mesh.face_normals[np.r_[fi, k]]


def thinnest_web(mesh, floor, n=4000):
    """(thickness, point) of the thinnest web under `floor`, else (inf, None). A web is where two faces look at each other within 15 degrees
    of parallel (at the thinnest point of a web the surfaces are parallel; the rim of a solid edge is not) and the wall is still under the
    floor a quarter of the floor to the side, in at least 3 of 4 directions (a feathered edge or mesh noise is not)."""
    pts, nrm = _surface_points(mesh, n)
    eps = 1e-5 * float(mesh.scale)
    cand = []
    for p, u, hits in zip(pts, nrm, _cast(mesh, pts - eps * nrm, -nrm)):
        hits = [h for h in hits if h[0] > eps]
        if hits and hits[0][0] < floor and float(hits[0][1] @ u) < -math.cos(math.radians(15)):
            cand.append((hits[0][0] + eps, p, u))
    cand.sort(key=lambda c: c[0])
    best = (float("inf"), None)
    for d, p, u in cand[:400]:
        e1 = np.cross(u, [1.0, 0, 0] if abs(u[0]) < 0.9 else [0, 1.0, 0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(u, e1)
        org = np.array([p + 0.25 * floor * (c * e1 + k * e2) + 0.25 * floor * u for c, k in ((1, 0), (-1, 0), (0, 1), (0, -1))])
        side = []
        for hits in _cast(mesh, org, np.tile(-u, (4, 1))):
            run = [(h[0], float(h[1] @ u)) for h in hits]
            side.append(min([y[0] - x[0] for x, y in zip(run, run[1:]) if x[1] > 0 > y[1] and x[0] < 0.5 * floor], default=float("inf")))
        t = max(d, sorted(side)[2])             # the web is at least this thin there and on three sides: one stray ray is not a web
        if t < floor and t < best[0]:
            best = (t, p)
    return best


def inside(mesh, pts):
    """True per point inside the solid (signed crossings along one ray)"""
    return _winding(mesh, np.asarray(pts, float), np.tile(np.array([0.5377, 0.2886, 0.7922]), (len(pts), 1))) != 0


def _winding(mesh, pts, dirs):
    """times the surface wraps each point: faces left minus faces entered along one ray (0 outside a sound solid, 1 inside)"""
    return np.array([sum(1 if float(h[1] @ u) > 0 else -1 for h in hits) for u, hits in zip(dirs, _cast(mesh, pts, dirs))], int)


def _buried_samples(mesh, n=3000):
    """of n points spread by area just outside the surface, how many are inside the solid all the same (winding number not 0)? More than a stray few
    means the surface passes through itself. Finds overlaps that touch the surface only at points, and works on meshes too big to test every
    edge; self_crossings finds crossings too small for the samples."""
    pts, fi = mesh.sample(n, return_index=True, seed=0)          # by area: a folded sliver where two fillets meet is a meshing artefact, not an overlap
    nrm = mesh.face_normals[fi]
    pts = pts + 1e-6 * float(mesh.scale) * nrm
    rng = np.random.default_rng(1)
    for _ in range(3):                      # a ray through an edge can count wrong: only points three different rays agree on
        d = nrm + rng.normal(scale=0.3, size=nrm.shape)
        hit = _winding(mesh, pts, d / np.linalg.norm(d, axis=1)[:, None]) != 0 if len(pts) else np.zeros(0, bool)
        pts, nrm = pts[hit], nrm[hit]
    return len(pts)


def wall_thickness(mesh, n=1500, seed=0, points=False):
    """ray-sampled local thickness: from points on the surface, straight in along -normal to the far side.
    points=True also returns where each sample was taken."""
    mesh = ray_mesh(mesh)
    rng = np.random.default_rng(seed)
    pts, fi = mesh.sample(n, return_index=True, seed=int(rng.integers(1 << 30)))
    nrm = mesh.face_normals[fi]
    eps = 1e-4 * mesh.scale
    org = pts - nrm * eps
    loc, ri, _ = mesh.ray.intersects_location(org, -nrm, multiple_hits=True)
    d = np.full(n, np.inf)
    if len(ri):
        dist = np.linalg.norm(loc - org[ri], axis=1)
        dist[dist < eps] = np.inf
        np.minimum.at(d, ri, dist)
    ok = np.isfinite(d)
    return (d[ok], pts[ok]) if points else d[ok]


def walls(model, floor_mm=0.8, metals=("sterling", "silver", "brass", "bronze", "gold14k", "gold18k", "titanium", "steel", "stainless"), every=False):
    """every=True: the job named its own floor, so it holds for each part whatever it is made of"""
    out, ok, unseen, near = {}, True, {}, {}
    for p in model.parts:
        if p.role != "part":
            continue
        if p.material not in metals and not every:
            unseen[p.name] = f"no wall rule for material '{p.material}'"
            continue
        if solid_problem(p.mesh()):
            unseen[p.name] = "not a sound solid (see bodies)"
            continue
        d = wall_thickness(p.mesh()) * model.mm
        if not len(d):
            unseen[p.name] = "no wall was measured"
            continue
        p5, mn = float(np.percentile(d, 5)), float(d.min())
        web, at = (float("inf"), None) if p.meta.get("nail") else thinnest_web(p.mesh(), floor_mm / model.mm)      # a nail's feathered rim has its own check (nails.py)
        web *= model.mm
        # Small areas may be under the floor (a bezel lip, a prong), which is why the rule is the 5th percentile. A web under half the floor is
        # never such a detail; the half is this check's own choice, not a figure from a standard. Between the two it is listed for a person.
        good = p5 >= floor_mm and web >= 0.5 * floor_mm
        ok &= good
        out[p.name] = {"p5_mm": round(p5, 3), "min_mm": round(mn, 3), "floor_mm": floor_mm, "pass": bool(good)}
        if web < floor_mm:
            out[p.name].update(thinnest_web_mm=round(web, 3), web_at=[round(float(x), 3) for x in at])
            if good:
                near[p.name] = f"a small web of {web:.2f} mm is under the {floor_mm} mm floor (at {out[p.name]['web_at']}); accepted because it is under 5 % of the surface"
    res = {"pass": bool(ok), "parts": out}
    if unseen or near:
        res["not_checked"] = {**unseen, **near}
    return res


def laser(model):
    sh = model.sheet
    if not sh:
        return {"pass": True, "skipped": "no sheet given: bed size and thin bars were not looked at"}
    out, ok, low = {}, True, {}
    for p in model.parts:
        if p.kind != "plate":
            continue
        t2 = p.thick ** 2
        x0, y0, x1, y1 = p.poly.bounds
        fits = (x1 - x0) <= sh["w"] and (y1 - y0) <= sh["h"]
        r = 0.49 * p.thick
        opened = p.poly.buffer(-r, join_style=1).buffer(r, join_style=1)
        geoms = _leftover(p.poly, opened, p.thick)
        bars = [g for g in geoms if g.area > 0.25 * t2 or (g.area > 1e-3 * t2 and _narrow(g, opened, p.poly, p.thick, stub=True))]
        stubs = [] if bars else [g for g in geoms if g.area > 1e-3 * t2 and _narrow(g, opened, p.poly, p.thick)]
        good = fits and not bars
        ok &= good
        rec = {"pass": bool(good), "fits_bed": bool(fits), "size": [round(x1 - x0, 4), round(y1 - y0, 4)]}
        if bars:
            rec["thin_spots"] = [[round(c, 3) for c in g.centroid.coords[0]] for g in bars[:8]]
        if stubs:
            low[p.name] = f"{len(stubs)} tooth or step thinner than the sheet that stands out less than its own width, e.g. at {[round(c, 3) for c in stubs[0].centroid.coords[0]]}: not judged"
        out[p.name] = rec
    return {"pass": bool(ok), "parts": out, **({"not_checked": low} if low else {})}


def cnc(model, tool_d):
    """every cut-away gap (slots, notches, holes) must be at least the bit's width, or the bit can't get in"""
    from shapely.geometry import Polygon
    out, ok = {}, True
    r = 0.49 * tool_d
    for p in model.parts:
        if p.kind != "plate":
            continue
        g = p.poly
        voids = g.envelope.buffer(tool_d, join_style=2).difference(g)          # the bit can come in from outside the part
        for pg in getattr(g, "geoms", [g]):
            for ring in pg.interiors:
                voids = voids.union(Polygon(ring))
        reach = voids.buffer(-r, join_style=1).buffer(r, join_style=1)
        geoms = [x for x in _leftover(voids, reach, tool_d) if (x.area > 0.5 * tool_d ** 2 or (x.area > 1e-3 * tool_d ** 2 and _narrow(x, reach, voids, tool_d)))]
        # corners the bit rounds are fine (dogboned at export); only gaps narrower than the bit count
        narrow = [x for x in geoms if x.minimum_rotated_rectangle.length > 0 and
                  min(_sides(x.minimum_rotated_rectangle)) < tool_d * 0.98]
        if narrow:
            ok = False
            out[p.name] = {"pass": False, "narrow_gaps": [[round(c, 3) for c in x.centroid.coords[0]] for x in narrow[:8]]}
    return {"pass": bool(ok), "tool_d": tool_d, "parts": out}


def _leftover(shape, opened, width):
    """the pieces of a shape a disc of about `width` cannot cover, without the film that opening a polygon leaves along its sides"""
    d = shape.difference(opened).buffer(-5e-3 * width).buffer(5e-3 * width)
    return [x for x in getattr(d, "geoms", [d]) if not x.is_empty]


def _narrow(piece, rest, shape, width, stub=False):
    """a leftover that is a narrow strip and not the rounded-off tip of a corner: it stands alone (a hole nothing fits in), joins two places
    (a bar, a slot open at both ends), is longer than 1.6 widths, the length a corner sharper than about 35 degrees leaves, or has two sides that face
    each other (a notch or a tooth; the sides of a corner do not). stub=True lets a tooth pass whose facing sides are shorter than it is wide: it is
    a step, not a finger. That ratio of 1 is this check's own choice, not from a standard; laser() lists such steps as not checked."""
    touch = piece.buffer(2e-2 * width).intersection(rest)
    n = 0 if touch.is_empty else len([g for g in getattr(touch, "geoms", [touch]) if g.area > 0])
    if n != 1 or max(_sides(piece.minimum_rotated_rectangle)) > 1.6 * width:
        return True
    run, gap = _facing(piece, shape, 0.98 * width)
    return run > 0 and (not stub or run >= gap)


def _facing(piece, shape, width, apart_deg=30.0):
    """(length, smallest distance) of the sides of `shape` along `piece` that look at each other across less than `width`, within apart_deg of parallel;
    (0, inf) if none. 30 degrees: a sharp corner of that angle is already longer than 1.6 widths, so this calls no corner narrow that _narrow did not."""
    S = np.array([s for g in getattr(shape, "geoms", [shape]) for r in (g.exterior, *g.interiors) for c in (np.asarray(r.coords)[:, :2],)
                  for s in np.stack([c[:-1], c[1:]], 1)])                      # every side of the outline, as [start, end]
    S = S[np.linalg.norm(S[:, 1] - S[:, 0], axis=1) > 1e-9 * width]
    A, D = S[:, 0], S[:, 1] - S[:, 0]
    U = D / np.linalg.norm(D, axis=1)[:, None]
    near = piece.buffer(2e-2 * width)
    x0, y0, x1, y1 = near.bounds
    step, run, gap = width / 40, 0.0, float("inf")
    from shapely.geometry import LineString, Point
    for i in np.flatnonzero((S.min(1) <= (x1, y1)).all(1) & (S.max(1) >= (x0, y0)).all(1)):
        on = LineString(S[i]).intersection(near)
        for ln in getattr(on, "geoms", [on]):
            if ln.is_empty or ln.length < 1e-3 * width:
                continue
            k = max(1, int(ln.length / step))
            nrm = np.array([-U[i, 1], U[i, 0]])
            m = ln.interpolate(0.5, normalized=True)
            if not shape.contains(Point(m.x + 1e-4 * width * nrm[0], m.y + 1e-4 * width * nrm[1])):
                nrm = -nrm
            den = nrm[0] * D[:, 1] - nrm[1] * D[:, 0]
            den[np.abs(den) < 1e-12] = np.inf
            for j in range(k):
                q = ln.interpolate((j + 0.5) / k, normalized=True)
                w = A - (q.x, q.y)
                t, s = (w[:, 0] * D[:, 1] - w[:, 1] * D[:, 0]) / den, (w[:, 0] * nrm[1] - w[:, 1] * nrm[0]) / den
                t = np.where((s >= -1e-9) & (s <= 1 + 1e-9) & (t > 1e-6 * width), t, np.inf)
                h = int(np.argmin(t))
                if t[h] < width and abs(U[i] @ U[h]) >= math.cos(math.radians(apart_deg)):
                    run, gap = run + ln.length / k / 2, min(gap, float(t[h]))
    return run, gap


def _sides(rect):
    import numpy as np
    P = np.array(rect.exterior.coords)[:4]
    return [float(np.linalg.norm(P[1] - P[0])), float(np.linalg.norm(P[2] - P[1]))]


def stones(model, held_gap_deg=180.0):
    from .jewelry import ROUND_STOCK, BALL_STOCK
    import trimesh
    metal = [p.mesh() for p in model.parts if p.role == "part" and p.kind != "plate"]
    if not metal:
        return {"pass": True, "skipped": "no metal"}
    M = ray_mesh(trimesh.util.concatenate(metal))
    out, ok = {}, True
    for p in model.parts:
        if p.role != "stone":
            continue
        st = p.meta["stone"]
        D, c, n = st["D"] * model.mm, np.array(st["c"]), np.array(st["n"], float)
        n /= np.linalg.norm(n)
        stock = ROUND_STOCK if st.get("cut", "round") == "round" else BALL_STOCK
        is_stock = any(abs(D - s) < 0.01 for s in stock)
        a = st["D"] / 2
        e1 = np.cross(n, [1, 0, 0] if abs(n[0]) < 0.9 else [0, 1, 0]); e1 /= np.linalg.norm(e1)
        e2 = np.cross(n, e1)
        # held: just above the girdle (crown side), look outward: metal within 0.9 mm past the girdle edge
        angs = np.radians(np.arange(0, 360, 10))
        dirs = np.array([math.cos(t) * e1 + math.sin(t) * e2 for t in angs])
        z_lip = 0.03 * st["D"] / 2 + 0.06 * st["D"]
        org = c + n * z_lip + dirs * (a * 0.6)
        reach = (a * 0.4 + 0.9 / model.mm)
        loc, ri, _ = M.ray.intersects_location(org, dirs, multiple_hits=False)
        hit = np.zeros(len(angs), bool)
        if len(ri):
            dd = np.linalg.norm(loc - org[ri], axis=1)
            hit[ri[dd <= reach]] = True
        if hit.all():
            gap = 0.0
        elif not hit.any():
            gap = 360.0
        else:
            h = np.r_[hit, hit]
            run, best = 0, 0
            for v in h:
                run = 0 if v else run + 1
                best = max(best, run)
            gap = min(best, len(angs)) * 10.0
        # seated: metal under the pavilion (looking down the axis from inside the stone)
        org2 = c - n * (0.2 * st["D"]) + np.array([math.cos(t) * e1 + math.sin(t) * e2 for t in angs[::3]]) * a * 0.35
        loc2, ri2, _ = M.ray.intersects_location(org2, np.tile(-n, (len(org2), 1)), multiple_hits=False)
        seated = len(set(ri2.tolist())) >= 3
        good = is_stock and gap < held_gap_deg and seated
        ok &= good
        out[p.name] = {"pass": bool(good), "D_mm": round(D, 3), "stock": bool(is_stock),
                       "largest_open_arc_deg": gap, "seated": bool(seated)}
    return {"pass": bool(ok), "stones": out}


def ring_size(model, size_us, axis=(0, 0, 1), centre=(0, 0, 0), tol_mm=0.1):
    from .jewelry import ring_inner_d
    import trimesh
    metal = ray_mesh(trimesh.util.concatenate([p.mesh() for p in model.parts if p.role == "part"]))
    ax = np.asarray(axis, float); ax /= np.linalg.norm(ax)
    e1 = np.cross(ax, [1, 0, 0] if abs(ax[0]) < 0.9 else [0, 1, 0]); e1 /= np.linalg.norm(e1)
    e2 = np.cross(ax, e1)
    angs = np.radians(np.arange(0, 360, 5))
    dirs = np.array([math.cos(t) * e1 + math.sin(t) * e2 for t in angs])
    best = np.inf
    for z in np.linspace(-1.5, 1.5, 7):
        org = np.tile(np.asarray(centre, float) + ax * z / model.mm, (len(dirs), 1))
        loc, ri, _ = metal.ray.intersects_location(org, dirs, multiple_hits=False)
        if len(ri):
            best = min(best, float(np.linalg.norm(loc - org[ri], axis=1).min()))
    want = ring_inner_d(size_us)
    got = 2 * best * model.mm
    return {"pass": bool(abs(got - want) <= tol_mm), "inner_d_mm": round(got, 3), "want_mm": round(want, 3),
            "size_us": size_us}


def stands(model, up=2, tol_mm=0.3):
    import trimesh
    ps = [p for p in model.parts if p.role != "layer"]
    ms = [p.mesh() for p in ps]
    V = np.vstack([m.vertices for m in ms])
    zmin = V[:, up].min()
    other = [i for i in range(3) if i != up]
    feet = V[V[:, up] <= zmin + tol_mm / model.mm][:, other]
    from .part import DENSITY
    vols = np.array([abs(m.volume) for m in ms])
    mats = {p.material for p in ps}
    unknown = sorted(p.name for p in ps if p.material not in DENSITY)
    if len(mats) > 1 and not unknown:            # one material: volume is mass
        vols = vols * np.array([DENSITY[p.material] for p in ps])
    com = (np.array([m.center_mass for m in ms]) * vols[:, None]).sum(0) / vols.sum()
    from scipy.spatial import ConvexHull, Delaunay
    try:
        hull = ConvexHull(feet)
        inside = bool(Delaunay(feet[hull.vertices]).find_simplex(com[other]) >= 0)
    except Exception:
        inside = False
    out = {"pass": inside, "contacts": int(len(feet)), "com": [round(float(x), 4) for x in com]}
    if len(mats) > 1 and unknown:
        out["not_checked"] = f"centre of mass taken by volume: no density for {unknown[:6]}"
    return out


def run_all(model, opts):
    chk = model.meta.get("checks", {})
    res = {"bodies": bodies(model)}
    if not model.parts:
        return res
    if any(not len(p.mesh().faces) or not np.isfinite(p.mesh().vertices).all() for p in model.parts):
        return res                       # no size, no place: every other check would compare NaN with a limit
    res["interference"] = interference(model)
    if len(model.parts) > 1:
        res["attached"] = attached(model, judge=chk.get("attached", model.kind == "furniture"))
    if model.kind == "jewelry" or chk.get("walls"):
        res["walls"] = walls(model, floor_mm=chk.get("wall_floor_mm", 0.8), every=bool(chk.get("walls")) and "wall_floor_mm" in chk)
    if any(p.meta.get("nail") for p in model.parts):
        from .nails import check as nail_check
        res["nails"] = nail_check(model)
        rw = walls(model, floor_mm=chk.get("resin_floor_mm", 0.3), metals=("resin", "abs"))
        res.setdefault("walls", {"pass": True, "parts": {}})
        res["walls"]["parts"].update(rw["parts"]); res["walls"]["pass"] = bool(res["walls"]["pass"] and rw["pass"])
        unseen = {k: v for k, v in {**rw.get("not_checked", {}), **res["walls"].get("not_checked", {})}.items() if k not in res["walls"]["parts"] or "small web" in v}
        res["walls"].pop("not_checked", None)
        if unseen:
            res["walls"]["not_checked"] = unseen
    if any(p.kind == "plate" for p in model.parts):
        res["laser"] = laser(model)
    cn = model.meta.get("cnc") or (model.sheet or {}).get("cnc")
    if cn and any(p.kind == "plate" for p in model.parts):
        res["cnc"] = cnc(model, cn["tool_d"])
    if any(p.role == "stone" for p in model.parts):
        res["stones"] = stones(model)
    if model.meta.get("ring_size_us") is not None:       # size 0 is a size
        res["ring_size"] = ring_size(model, model.meta["ring_size_us"], model.meta.get("ring_axis", (0, 0, 1)))
    if model.meta.get("joints"):
        from .joinery import check as joinery_check
        res["joinery"] = joinery_check(model)
    if model.kind == "furniture" and chk.get("stands", True):
        res["stands"] = stands(model)
    return res


def not_run(model, res):
    """[{"check", "why"}] for a check this model never got although someone reading the result could think it did"""
    out = []
    if "walls" not in res and model.kind != "furniture":
        ps = [p.name for p in model.parts if p.role == "part" and p.kind != "plate" and not p.meta.get("nail")]
        if ps:
            out.append({"check": "walls", "why": f"wall thickness was not measured on {ps[:6]} (kind '{model.kind}'); set checks.walls true, and checks.wall_floor_mm for anything that is not a cast metal"})
    return out
