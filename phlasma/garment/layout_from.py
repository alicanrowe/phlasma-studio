"""Front-view layout (schema `garment-layout/1`) of a garment job, for a shape scorer. Simulation only, nothing built.

`layout_from_drape(job, state)`  what a camera far in front of the draped coat sees (pose "worn").
`layout_from_job(job)`           the same view assembled from the flat pattern, no simulation (pose "flat").

Layout frame: mm, +x = picture right = the WEARER'S LEFT, +y up, x = 0 centre front, y = 0 back-neck seam.
Both functions return {"schema", "view", "pose", "units", "source", "parts", "notes"}. Nothing is guessed: a part that is
missing, hidden or not placeable is left out of "parts", and "notes" says why.

Pieces are sorted into parts by name (`PARTS`); `parts_map={"my_piece*": "d_panel", "junk*": None}` is tried first.
Hardware is sorted by its own "part" key, else by geometry (see `classify_hardware`).
"""
import json
from fnmatch import fnmatchcase

import numpy as np
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from .pattern import Piece

HALF_GIRTH_MM = 570.0  # job x at centre front; the constant place.py wraps body pieces with (0.57 m)

# first match wins; matched against the piece name, then its base
PARTS = [("pocket_flap*", "pocket_flap"), ("d_panel*", "d_panel"), ("pocket*", "pocket"), ("welt*", "welt"),
         ("collar_stand*", "collar_stand"), ("collar_fall*", "collar_leaf"), ("collar_leaf*", "collar_leaf"),
         ("lapel*", "lapel"), ("epaulette*", "epaulette"), ("sleeve*", "sleeve"), ("front*", "front"), ("back*", "back")]
PATCHES = ("pocket", "pocket_flap", "d_panel", "welt")  # sewn flat onto a front panel
GROUPS = {g for _, g in PARTS}
LINE_PARTS = ("zip_main_lower", "zip_main_upper_wR", "zip_main_upper_wL", "zip_chest_diag", "zip_chest_vert", "zip_hand_wR")
POINT_PARTS = ("snap_collar_wR", "snap_collar_wL", "snap_lapel_wR", "snap_lapel_wL", "snap_flap")
MIN_AREA = 25.0  # mm2: smaller visible scraps are not a part


# ---------------------------------------------------------------- pieces
def part_of(spec, parts_map=None):
    """Part group of a pattern piece, or None (ignored / unknown)."""
    for table in (list((parts_map or {}).items()), PARTS):
        for key in (spec["name"], spec.get("base") or ""):
            for pat, part in table:
                if fnmatchcase(key, pat):
                    if part is not None and part not in GROUPS:
                        raise ValueError(f"parts_map: unknown part {part!r}; use one of {sorted(GROUPS)}")
                    return part
    return None


def _side(spec):
    s = spec.get("side") or ""
    if s in ("L", "R"):
        return s
    return spec["name"][-1] if spec["name"].endswith(("_L", "_R")) else ""


class _P:
    """A piece in mm, side-normalised: u = job x for L, -job x for R, so both sides read like the left one."""

    def __init__(self, i, spec, parts_map):
        self.i, self.spec, self.name = i, spec, spec["name"]
        self.part, self.side = part_of(spec, parts_map), _side(spec)
        self.flip = np.array([-1.0 if self.side == "R" else 1.0, 1.0])
        q = Piece(i, spec)
        self.pts = q.pts * 1000.0 * self.flip
        self.lines = [ln * 1000.0 * self.flip for ln in q.lines]
        self.poly = _valid(Polygon(self.pts))

    def seam_pts(self, line, f0, f1, n=33):
        P = self.lines[line]
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        s = np.linspace(f0, f1, n) * d[-1]
        return np.c_[np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])]


def _pieces(job, parts_map, notes):
    out = [_P(i, s, parts_map) for i, s in enumerate(job["patterns"])]
    for p in out:
        if p.part is None:
            notes.append(f"piece {p.name}: no part for this name, used for the outline only in the worn view")
    return out


def _seams(job, P, parta, partb, side):
    """Seams joining the two part groups on one side: [(piece a, pts a, piece b, pts b, (a line, f0, f1))], pts matched."""
    out = []
    for s in job.get("seams") or []:
        e = [(P[s["a"]], s["la"], s["a0"], s["a1"]), (P[s["b"]], s["lb"], s["b0"], s["b1"])]
        for a, b in (e, e[::-1]):
            if a[0].part == parta and b[0].part == partb and a[0].side == b[0].side == side:
                out.append((a[0], a[0].seam_pts(*a[1:]), b[0], b[0].seam_pts(*b[1:]), a[1:]))
                break
    return out


# ---------------------------------------------------------------- small geometry
def _valid(g):
    return g if g.is_valid else g.buffer(0)


def _polys(g):
    if g.is_empty:
        return []
    return [q for q in getattr(g, "geoms", [g]) if q.geom_type == "Polygon" and q.area > 0]


def _resample(P, step):
    P = np.asarray(P, float)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    s = np.unique(np.r_[np.linspace(0, d[-1], max(2, int(np.ceil(d[-1] / step)) + 1)), d])  # keeps the corners
    return np.c_[np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])]


def _length(P):
    return float(np.linalg.norm(np.diff(np.asarray(P, float), axis=0), axis=1).sum())


def _reflect(P, p0, p1):
    P, p0, p1 = (np.asarray(q, float) for q in (P, p0, p1))
    t = (p1 - p0) / np.linalg.norm(p1 - p0)
    n = np.array([-t[1], t[0]])
    return P - 2.0 * ((P - p0) @ n)[..., None] * n


def _rigid(A, B, det):
    """Least-squares rigid map A -> B with a given determinant (+1 turn only, -1 turned over)."""
    ca, cb = A.mean(0), B.mean(0)
    U, _, Vt = np.linalg.svd((A - ca).T @ (B - cb))
    M = Vt.T @ np.diag([1.0, det * np.sign(np.linalg.det(Vt.T @ U.T))]) @ U.T
    return lambda P: (np.asarray(P, float) - ca) @ M.T + cb


def _front_edge_u(front, y):
    """u of the front edge of a front panel at height y (nan where the panel has none)."""
    x0, _, x1, _ = front.poly.bounds
    g = front.poly.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
    return g.bounds[2] if not g.is_empty else np.nan


def _break_y(front, lapel):
    """Height where the front edge leaves the vertical: the low end of the lapel roll line, else found on the edge."""
    if lapel is not None and lapel.spec.get("fold"):
        return float(min(q[1] for q in lapel.spec["fold"]))
    _, y0, x1, y1 = front.poly.bounds
    ys = np.arange(y0 + 0.3 * (y1 - y0), y1, 2.0)
    off = [y for y in ys if x1 - np.nan_to_num(_front_edge_u(front, y), nan=x1) > 5.0]
    return float(off[0]) if off else float(y1)


def hem_path(front):
    """Bottom edge of a front panel in side-normalised job mm: from the side-seam corner, round the front corner, to
    where the front edge first runs within 5 deg of vertical."""
    P = front.pts
    k = int(np.argmin(P[:, 0] + P[:, 1]))  # lowest, outermost corner
    n = len(P)
    step = 1 if P[(k + 1) % n, 0] - P[k, 0] > P[(k - 1) % n, 0] - P[k, 0] else -1
    out = [P[k]]
    for i in range(1, n):
        q = P[(k + step * i) % n]
        d = q - out[-1]
        if np.linalg.norm(d) < 1e-6:
            continue
        if d[1] > 0 and abs(d[0]) < np.tan(np.radians(5.0)) * d[1]:
            break
        out.append(q)
    return np.array(out)


# ---------------------------------------------------------------- hardware
def _hosts(P, hw):
    return [p for p in P if hw["piece"] in (p.spec.get("base"), p.name) and (not hw.get("side") or p.side == hw["side"])]


def classify_hardware(hw, host, pts, front, lapel, flaps=()):
    """[(part, pts)] of one hardware entry on one piece; [] when no rule fits. pts are side-normalised job mm.

    hw["part"] wins (a stem such as "zip_main_upper" gets its _wR/_wL from the piece). Otherwise, for kind "zip":
      1. on a lapel piece                                                          -> zip_main_upper_w<side>
      2. on a front panel, every point within 60 mm (horizontally) of its front edge, or longer than 0.4 x the panel: a main zip. Split at the lapel
         break (low end of the roll line): below -> zip_main_lower, above -> zip_main_upper_w<side>; ends under 40 mm
         either side of the break do not count as a second zip.
      3. elsewhere on a front panel or a patch, L = body length (shoulder to hem), mid height measured from y = 0:
         within 20 deg of vertical, unless on the wearer's right below 0.45 L      -> zip_chest_vert
         slanted, mid height above 0.45 L                                          -> zip_chest_diag
         wearer's right, mid height below 0.45 L                                   -> zip_hand_wR
    and for kind "snap": on a collar leaf or lapel piece -> snap_collar/snap_lapel; on or over a pocket flap -> snap_flap.
    Everything else (cuff zips, strap snaps) has no part in the schema."""
    w = "_w" + host.side
    part = hw.get("part")
    if part:
        known = LINE_PARTS + POINT_PARTS
        name = part if part in known else part + w
        return [(name, pts)] if name in known else []
    if hw.get("kind") == "snap":
        if host.part in ("collar_leaf", "lapel"):
            return [({"collar_leaf": "snap_collar", "lapel": "snap_lapel"}[host.part] + w, pts)]
        if host.part == "pocket_flap" or any(f.side == host.side and f.poly.buffer(1.0).contains(Point(pts[0])) for f in flaps):
            return [("snap_flap", pts)]
        return []
    if hw.get("kind") != "zip" or len(pts) < 2:
        return []
    if host.part == "lapel":
        return [("zip_main_upper" + w, pts)]
    if host.part != "front" and host.part not in PATCHES:
        return []
    if host.part == "front":
        Q = _resample(pts, 5.0)
        gap = np.array([_front_edge_u(front, y) - u for u, y in Q])
        long = np.ptp(Q[:, 1]) > 0.4 * np.ptp(front.pts[:, 1])
        if long or np.all(np.nan_to_num(gap, nan=1e9) <= 60.0):
            yb = _break_y(front, lapel)
            lo, hi = Q[Q[:, 1] <= yb + 1e-6], Q[Q[:, 1] > yb + 1e-6]
            if len(lo) and len(hi) and min(np.ptp(lo[:, 1]), np.ptp(hi[:, 1])) >= 40.0:
                return [("zip_main_lower", lo), ("zip_main_upper" + w, hi)]
            return [("zip_main_lower" if Q[:, 1].mean() <= yb else "zip_main_upper" + w, pts)]
    d = pts[-1] - pts[0]
    vertical = abs(d[0]) <= np.tan(np.radians(20.0)) * abs(d[1])
    body = front or host
    low = pts[:, 1].mean() < -0.45 * (body.poly.bounds[3] - body.poly.bounds[1])
    if vertical and not (low and host.side == "R"):
        return [("zip_chest_vert", pts)]
    if not low:
        return [("zip_chest_diag", pts)]
    return [("zip_hand_wR", pts)] if host.side == "R" else []


def _orient(part, Q):
    """Layout polyline in the order the schema asks for."""
    a, b = Q[0], Q[-1]
    if part.startswith("zip_main_upper"):
        rev = a[1] > b[1]  # slider (low) end first
    elif part == "zip_chest_diag":
        rev = abs(a[0]) > abs(b[0])  # inner end first
    else:
        rev = a[1] < b[1]  # top first
    return Q[::-1] if rev else Q


def _add_hardware(job, P, parts, notes, project):
    """project(host, pts) -> (layout pts of the longest visible run, share visible, reason) ; fills `parts`."""
    fronts = {p.side: p for p in P if p.part == "front"}
    lapels = {p.side: p for p in P if p.part == "lapel"}
    flaps = [p for p in P if p.part == "pocket_flap"]
    found = []
    for kind, entries in (("hardware", job.get("hardware") or []), ("lines", job.get("lines") or [])):
        for k, hw in enumerate(entries):
            tag = f"{kind}[{k}] {hw.get('kind', 'stitch line')} on {hw['piece']} {hw.get('side', '')}".rstrip()
            if kind == "lines" and not hw.get("part"):
                notes.append(f"{tag}: a stitched line is not a part unless it has a \"part\" key")
                continue
            hosts = _hosts(P, hw)
            if not hosts:
                notes.append(f"{tag}: no such piece")
            for h in hosts:
                pts = np.asarray([q[:2] for q in hw["pts"]], float)  # drawn for the left side, as drape.py reads them
                if len(hosts) > 1 and not h.poly.buffer(15.0).intersects(LineString(pts) if len(pts) > 1 else Point(pts[0])):
                    continue
                got = classify_hardware(hw, h, pts, fronts.get(h.side), lapels.get(h.side), flaps)
                if not got:
                    notes.append(f"{tag} ({h.name}): no schema part fits")
                for part, q in got:
                    found.append((not hw.get("part"), -_length(q) if len(q) > 1 else 0.0, part, h, q, tag))
    for _, _, part, h, q, tag in sorted(found, key=lambda t: t[:2]):  # a "part" key first, then the longest
        if part in parts:
            notes.append(f"{tag}: also reads as {part}; the first one is kept")
            continue
        point = part in POINT_PARTS
        Q, share, why = project(h, q[:1] if point else q)
        if Q is None or (not point and (len(Q) < 2 or _length(Q) < 10.0)):
            notes.append(f"{part} left out: {tag} {why or 'is hidden'}")
            continue
        if share < 0.98:
            notes.append(f"{part}: {100 * share:.0f} % visible, the longest visible run is given")
        parts[part] = _pt(Q) if point else _ln(_orient(part, Q))


# ---------------------------------------------------------------- output
def _round(P):
    return [[round(float(x), 3), round(float(y), 3)] for x, y in P]


def _ln(Q):
    return {"type": "line", "pts": _round(np.array(LineString(Q).simplify(0.05).coords))}


def _pt(Q):
    return {"type": "point", "pts": _round(Q[:1])}


def _bridge(g, r=8.0, join="round"):
    """Flap and pocket read as one outline: shut the gap (up to 2 r) between them; outer corners stay put."""
    return g.buffer(r, quad_segs=16, join_style=join).buffer(-r, quad_segs=16, join_style=join)


def _region(parts, notes, name, geom):
    """Largest piece of geom as one simple polygon without holes."""
    ps = sorted(_polys(geom), key=lambda q: -q.area)
    if not ps or ps[0].area < MIN_AREA:
        notes.append(f"{name} left out: not visible")
        return
    rest = sum(q.area for q in ps[1:])
    if rest > 0.02 * ps[0].area:
        notes.append(f"{name}: largest visible patch only, {rest:.0f} mm2 in other patches dropped")
    g = _valid(Polygon(ps[0].exterior)).simplify(0.03)
    parts[name] = {"type": "region", "pts": _round(list(g.exterior.coords)[:-1])}


def _layout(pose, source, parts, notes):
    return {"schema": "garment-layout/1", "view": "front", "pose": pose, "units": "mm", "source": source,
            "parts": parts, "notes": notes}


# ---------------------------------------------------------------- worn view
def _marching(F, level=0.5):
    """Closed contours of F at level, [(n, 2)] of (col, row) in array units, inside on the left. F must be below level
    on its border."""
    H, W = F.shape
    b = F > level
    c = b[:-1, :-1] + 2 * b[:-1, 1:] + 4 * b[1:, 1:] + 8 * b[1:, :-1]
    B, R, T, L = 0, 1, 2, 3
    table = {1: [(B, L)], 2: [(R, B)], 4: [(T, R)], 8: [(L, T)], 3: [(R, L)], 6: [(T, B)], 12: [(L, R)], 9: [(B, T)],
             14: [(L, B)], 13: [(B, R)], 11: [(R, T)], 7: [(T, L)], 5: [(B, L), (T, R)], 10: [(R, B), (L, T)]}
    src, dst = [], []
    for case, segs in table.items():
        i, j = np.nonzero(c == case)
        edge = {B: 2 * (i * W + j), T: 2 * ((i + 1) * W + j), L: 2 * (i * W + j) + 1, R: 2 * (i * W + j + 1) + 1}
        for a, d in segs:
            src.append(edge[a])
            dst.append(edge[d])
    src, dst = np.concatenate(src), np.concatenate(dst)
    i, j, vert = (src // 2) // W, (src // 2) % W, src % 2
    f0 = F[i, j]
    t = (level - f0) / (F[i + vert, j + 1 - vert] - f0)
    xy = np.c_[j + t * (1 - vert), i + t * vert]
    order = np.argsort(src)
    nxt = order[np.searchsorted(src[order], dst)].tolist()
    seen = bytearray(len(nxt))
    loops = []
    for k in range(len(nxt)):
        if not seen[k]:
            loop = []
            while not seen[k]:
                seen[k] = 1
                loop.append(k)
                k = nxt[k]
            loops.append(xy[loop])
    return loops


class _View:
    """Orthographic z-buffer. V: (x, y, depth) in mm, larger depth = nearer the viewer. Sampled at cell/ss."""

    def __init__(self, V, tris, cell, lift=0.0, ss=3, pad=6):
        self.cell, self.ss, self.p = cell, ss, cell / ss
        lo = np.floor(V[:, :2].min(0) / cell) * cell - pad * cell
        n = np.ceil((V[:, :2].max(0) - lo) / cell).astype(int) + pad
        self.lo, self.shape = lo, (int(n[1]) * ss, int(n[0]) * ss)
        self.V, self.T, self.lift = V, tris, np.broadcast_to(lift, len(tris))  # lift: depth added to a whole triangle

    def raster(self, keep):
        """(depth, triangle index) images of the triangles `keep`; -inf / -1 where there is no cloth."""
        H, W = self.shape
        z, tri = np.full(H * W, -np.inf), np.full(H * W, -1, int)
        A = (self.V[self.T][:, :, :2] - self.lo) / self.p - 0.5  # pixel centres at integers
        D = self.V[self.T][:, :, 2] + self.lift[:, None]
        det = ((A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1]) - (A[:, 2, 0] - A[:, 0, 0]) * (A[:, 1, 1] - A[:, 0, 1]))
        i0, i1 = np.ceil(A.min(1) - 1e-9).astype(int), np.floor(A.max(1) + 1e-9).astype(int)
        nx, ny = (i1 - i0 + 1).T
        ids = np.nonzero(keep & (np.abs(det) > 1e-9) & (nx > 0) & (ny > 0))[0]
        cum = np.cumsum((nx * ny)[ids])
        for part in np.split(ids, np.searchsorted(cum, np.arange(4_000_000, cum[-1] if len(cum) else 0, 4_000_000))):
            if not len(part):
                continue
            m = (nx * ny)[part]
            t = np.repeat(part, m)
            k = np.arange(len(t)) - np.repeat(np.cumsum(m) - m, m)
            px, py = i0[t, 0] + k % nx[t], i0[t, 1] + k // nx[t]
            a, b, c = A[t, 0], A[t, 1], A[t, 2]
            w1 = ((px - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (py - a[:, 1])) / det[t]
            w2 = ((b[:, 0] - a[:, 0]) * (py - a[:, 1]) - (px - a[:, 0]) * (b[:, 1] - a[:, 1])) / det[t]
            ok = (w1 >= -1e-9) & (w2 >= -1e-9) & (w1 + w2 <= 1 + 1e-9)
            t, w1, w2, q = t[ok], w1[ok], w2[ok], (py * W + px)[ok]
            d = D[t, 0] + w1 * (D[t, 1] - D[t, 0]) + w2 * (D[t, 2] - D[t, 0])
            o = np.argsort(d, kind="stable")
            o = o[d[o] > z[q[o]]]
            z[q[o]], tri[q[o]] = d[o], t[o]  # nearest is written last
        return z.reshape(H, W), tri.reshape(H, W)

    def outline(self, mask):
        """Mask -> geometry. The mask (ss x ss samples per cell) is blurred by 0.75 cell, which turns its steps into a
        smooth ramp, and the half level is traced with linear interpolation: a straight edge stays within half a
        sample (cell / 6) of the truth, corners are rounded by about half a cell."""
        if not mask.any():
            return Polygon()
        ss = self.ss
        r, c = np.nonzero(mask.any(1))[0], np.nonzero(mask.any(0))[0]
        r0, c0 = (r[0] // ss - 5) * ss, (c[0] // ss - 5) * ss
        r1, c1 = r[-1] + 5 * ss, c[-1] + 5 * ss
        M = np.zeros((r1 - r0, c1 - c0), np.float32)
        M[r[0] - r0:r[-1] + 1 - r0, c[0] - c0:c[-1] + 1 - c0] = mask[r[0]:r[-1] + 1, c[0]:c[-1] + 1]
        F = ndimage.gaussian_filter(M, 0.75 * ss)[ss // 2::ss, ss // 2::ss]
        org = self.lo + (np.array([c0, r0]) + ss // 2 + 0.5) * self.p
        loops = [Polygon(q * self.cell + org) for q in _marching(F) if len(q) > 3]
        out = [q for q in loops if q.exterior.is_ccw]
        holes = [q for q in loops if not q.exterior.is_ccw]
        g = unary_union([_valid(q) for q in out])
        return g.difference(unary_union([_valid(q) for q in holes])) if holes else g


def _lookup(uv, tris, q, reach):
    """Barycentric (triangle vertices, weights, distance) of 2D points q; off the mesh -> nearest point within reach."""
    A, B, C = uv[tris[:, 0]], uv[tris[:, 1]], uv[tris[:, 2]]
    v0, v1 = B - A, C - A
    det = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    det = np.where(np.abs(det) < 1e-15, 1e-15, det)
    out = []
    for p in q:
        v2 = p - A
        b1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / det
        b2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / det
        W = np.c_[1 - b1 - b2, b1, b2]
        k = int(np.argmax(W.min(1)))
        if W[k].min() >= -1e-7:
            out.append((tris[k], W[k], 0.0))
            continue
        best = (np.inf, 0, None)  # nearest point on any triangle edge
        for i, j in ((0, 1), (1, 2), (2, 0)):
            a, d = uv[tris[:, i]], uv[tris[:, j]] - uv[tris[:, i]]
            t = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-18), 0, 1)
            r = np.linalg.norm(a + t[:, None] * d - p, axis=1)
            k = int(np.argmin(r))
            if r[k] < best[0]:
                w = np.zeros(3)
                w[i], w[j] = 1 - t[k], t[k]
                best = (r[k], k, w)
        out.append((tris[best[1]], best[2], best[0]) if best[0] <= reach else None)
    return out


def _run(ok):
    """(start, stop) of the longest run of True."""
    d = np.diff(np.r_[0, np.asarray(ok, int), 0])
    a, b = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    k = int(np.argmax(b - a)) if len(a) else None
    return (0, 0) if k is None else (int(a[k]), int(b[k]))


def layout_from_drape(job, state_npz_path, cell_mm=1.0, parts_map=None, layer_mm=4.0):
    """Front view of a draped coat (`garment_state.npz` from drape.py: X, uv, tris, piece, optional pairs). pose "worn".

    Orthographic along the wearer's front-back axis, +y of the state towards the camera. place.py puts the wearer's left at
    -X, so layout x = -1000 X. y = 0 is the mean height of the back panel's and the collar stand's centre-back seam ends;
    x = 0 is the body's mid plane (place.py wraps centre front there), not the edge of an overlapping front.

    Every sample of a z-buffer (cell_mm / 3) knows its frontmost triangle; a region is the smoothed half-level contour of a
    part's samples (`_View.outline`). Assumptions:
    - Only cloth hides cloth. The body, head and hands are not in the state and hide nothing.
    - A piece with "layer": n in the job is drawn n * layer_mm further out (nearer the camera, or further from it where the
      coat is seen from inside); a collar leaf counts as layer 1 over its stand. The state holds the raw simulation, in which
      such pieces share the surface of the piece under them; drape.py lifts patches the same way before rendering.
    - Seam pairs closer than 10 mm are welded at their mean, as drape.py does for rendering, so closed seams leave no slits.
    - collar_stand and neck_opening are the samples that show the INNER face of the stand / of front and back panels (the
      neck opening also takes in gaps enclosed by the coat above the lapel break). Cloth seen edge-on can misread by a cell.
    - A d_panel outline ignores the pocket and flap on it; "pocket" is the patch pocket together with its flap,
      with the gap between them (up to 16 mm) closed.
    - Hardware and hems go uv -> 3D by barycentric lookup and keep their longest visible run. Patches never hide hardware
      (a snap written on the front panel under a flap is fitted through the flap). Points over 15 mm off the piece are dropped.
    """
    notes = []
    P = _pieces(job, parts_map, notes)
    with np.load(state_npz_path) as S:
        X, uv, tris, pid = S["X"].astype(float), S["uv"].astype(float), S["tris"].astype(int), S["piece"].astype(int)
        pairs = S["pairs"].astype(int) if "pairs" in S.files else np.zeros((0, 2), int)
    if pid.max() >= len(P):
        raise ValueError(f"state has piece index {pid.max()}, the job has {len(P)} patterns: not the same coat")
    if not np.isfinite(X).all():
        raise ValueError("state has non-finite positions: the drape blew up")
    if len(pairs):
        pr = pairs[np.linalg.norm(X[pairs[:, 0]] - X[pairs[:, 1]], axis=1) < 0.010]
        _, lab = connected_components(coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(len(X),) * 2), directed=False)
        X = np.c_[[np.bincount(lab, X[:, k]) / np.bincount(lab) for k in range(3)]].T[lab]
    part = np.array([p.part or "other" for p in P], object)
    side = np.array([p.side for p in P], object)

    z0 = []
    for g, top in (("back", True), ("collar_stand", False)):  # the centre-back end of the neck seam, from either side
        v = np.nonzero(part[pid] == g)[0]
        if len(v):
            v = v[np.abs(uv[v, 0]) < 0.002]
        if len(v):
            y = uv[v, 1]
            z0.append(X[v[np.abs(y - (y.max() if top else y.min())) < 1e-4], 2].mean())
    if not z0:
        raise ValueError("no back panel or collar stand reaching centre back: the back-neck origin cannot be found")
    layer = np.array([float(p.spec.get("layer", 0) or 0) for p in P])
    layer[part == "collar_leaf"] = np.maximum(layer[part == "collar_leaf"], 1.0)  # the leaf lies outside the stand
    V = np.c_[-X[:, 0] * 1000.0, (X[:, 2] - np.mean(z0)) * 1000.0, X[:, 1] * 1000.0]

    def area(Q):
        a, b, c = Q[tris[:, 0]], Q[tris[:, 1]], Q[tris[:, 2]]
        return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    inner = np.sign(area(V)) * np.sign(area(uv)) > 0  # the pattern is drawn face up and x is mirrored in this view
    tp = pid[tris[:, 0]]
    lift = layer[tp] * layer_mm * np.where(inner & (part[tp] != "lapel"), -1.0, 1.0)  # a lapel shows its turned-over face
    view = _View(V, tris, cell_mm, lift)
    _, top = view.raster(np.ones(len(tris), bool))
    bare = ~np.isin(part[tp], PATCHES)
    zb, topb = view.raster(bare) if not bare.all() else view.raster(np.ones(len(tris), bool))

    def mask(img, tri_ok):
        return np.r_[tri_ok, False][img]  # index -1 = no cloth

    parts = {}
    is_ = {g: part[tp] == g for g in GROUPS}
    on = {s: side[tp] == s for s in "LR"}
    _region(parts, notes, "silhouette", view.outline(top >= 0))
    _region(parts, notes, "body", view.outline(mask(top, ~is_["sleeve"])))
    have = set(part)
    for g in ("sleeve", "collar_leaf", "lapel", "epaulette", "welt"):
        for s in "RL":
            if any(part[i] == g and side[i] == s for i in range(len(P))):
                _region(parts, notes, f"{g}_w{s}", view.outline(mask(top, is_[g] & on[s])))
        if any(part[i] == g and not side[i] for i in range(len(P))):
            notes.append(f"{g}: a piece has no side (L/R) and is not used")
    if "collar_stand" in have:
        _region(parts, notes, "collar_stand", view.outline(mask(top, is_["collar_stand"] & inner)))
    fronts = {p.side: p for p in P if p.part == "front"}
    lapels = {p.side: p for p in P if p.part == "lapel"}
    if fronts:
        yb = min(_break_y(f, lapels.get(s)) for s, f in fronts.items())
        rows = view.lo[1] + (np.arange(view.shape[0]) + 0.5) * view.p
        gap = ndimage.binary_fill_holes(top >= 0) & (top < 0)
        m = (mask(top, (is_["front"] | is_["back"]) & inner) | gap) & (rows > yb - 60.0)[:, None]
        lab, n = ndimage.label(m)
        if n:  # the biggest patch that reaches the middle third of the neck
            cx = int((0.0 - view.lo[0]) / view.p)
            w = int(60.0 / view.p)
            near = np.bincount(lab[:, max(cx - w, 0):cx + w].ravel(), minlength=n + 1)[1:] > 0
            size = np.bincount(lab.ravel(), minlength=n + 1)[1:] * near
            m = lab == 1 + int(np.argmax(size)) if near.any() else np.zeros_like(m)
        _region(parts, notes, "neck_opening", view.outline(m))
    if "d_panel" in have:
        _, t2 = view.raster(~(is_["pocket"] | is_["pocket_flap"]))
        _region(parts, notes, "d_panel", view.outline(mask(t2, is_["d_panel"])))
    if "pocket" in have:
        _region(parts, notes, "pocket", _bridge(view.outline(mask(top, is_["pocket"] | is_["pocket_flap"]))))
    if "pocket_flap" in have:
        _region(parts, notes, "pocket_flap", view.outline(mask(top, is_["pocket_flap"])))

    def project(h, pts):
        Q = _resample(pts, 4.0) if len(pts) > 1 else pts
        T = tris[tp == h.i]
        W = [None] * len(Q) if not len(T) else _lookup(uv, T, Q * h.flip / 1000.0, 0.015)
        good = np.array([w is not None for w in W])
        if not good.any():
            return None, 0.0, "lies over 15 mm off the piece"
        if not good.all():
            notes.append(f"{h.name}: {(~good).sum()} of {len(Q)} hardware or hem points lie over 15 mm off the piece, dropped")
        up = max(layer[h.i], 0.0) * layer_mm
        R = np.array([w[1] @ V[w[0]] + [0, 0, up] if w is not None else [np.nan] * 3 for w in W])
        ij = np.zeros((len(Q), 2), int)
        ij[good] = np.floor((R[good, :2] - view.lo) / view.p).astype(int)
        img = topb[ij[:, 1], ij[:, 0]]
        vis = good & ((np.where(img >= 0, tp[img], -1) == h.i) | (zb[ij[:, 1], ij[:, 0]] - np.nan_to_num(R[:, 2]) < 3.0))
        a, b = _run(vis)
        if b == a:
            return None, 0.0, "is hidden by other cloth"
        return R[a:b, :2], (b - a) / len(Q), None

    for s, f in fronts.items():
        Q, share, why = project(f, hem_path(f))
        if Q is None or len(Q) < 2:
            notes.append(f"hem_w{s} left out: {why or 'is hidden'}")
            continue
        if share < 0.98:
            notes.append(f"hem_w{s}: {100 * share:.0f} % visible, the longest visible run is given")
        parts["hem_w" + s] = _ln(Q)
    _add_hardware(job, P, parts, notes, project)
    return _layout("worn", f"drape of {job.get('name', 'job')}", parts, notes)


# ---------------------------------------------------------------- flat view
def _sleeve_flat(job, P, side, notes):
    """Front half of the sleeve pressed flat, sleeve frame (u towards the front seam, y down the arm), crown at (0, 0)."""
    sl = [p for p in P if p.part == "sleeve" and p.side == side]
    if not sl:
        return None
    main = max(sl, key=lambda p: p.pts[:, 1].max())  # the piece with the crown
    placed = {main.i: main.poly}
    for a, A, b, B, _ in _seams(job, P, "sleeve", "sleeve", side):
        for p, src, q, dst in ((a, A, b, B), (b, B, a, A)):
            if q.i == main.i and p.i not in placed:  # seam it onto the main piece (already there in most drafts)
                near = np.abs(src - dst).max() < 1.0
                placed[p.i] = p.poly if near else _valid(Polygon(_rigid(src, dst, 1.0)(p.pts)))
    for p in sl:
        if p.i not in placed:
            notes.append(f"piece {p.name}: no seam to {main.name}, left out of the flat sleeve")
    tube = unary_union([g.buffer(0.2) for g in placed.values()]).buffer(-0.2)
    x0, y0, x1, _ = tube.bounds
    k = int(np.argmax(main.pts[:, 1]))
    crown = main.pts[k]
    ys = np.linspace(y0 + 1.0, crown[1] - 1.0, 120)
    spans = []
    for y in ys:
        g = tube.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
        spans.append(g.bounds[2] - g.bounds[0] if not g.is_empty else 0.0)
    spans = np.array(spans)
    full = int(np.argmax(spans >= spans.max() - 1.0)) if spans[0] < spans.max() else 0
    top = max(full, int(np.nonzero(spans >= 0.9 * spans.max())[0][-1]))
    half = spans / 2
    half[top:] = half[top]  # the crown: the fold runs on straight
    strip = Polygon(np.r_[np.c_[crown[0] + half, ys], [[crown[0] + half[-1], crown[1] + 1]], [[crown[0], crown[1] + 1]],
                          [[crown[0], ys[0]]]])
    strip = unary_union([strip, box(crown[0], y0 - 1, crown[0] + half[0], ys[0] + 0.01)])
    front = max(_polys(tube.intersection(strip)), key=lambda g: g.area)
    return affinity.translate(front, -crown[0], -crown[1])


def _collar_flat(job, P, side, front_xy, back_xy, notes):
    """(back strip of the stand, front part of the stand, visible leaf, placer of leaf points) in layout mm for the left
    side (mirror for R), or None with a note."""
    st = [p for p in P if p.part == "collar_stand" and p.side == side]
    lf = [p for p in P if p.part == "collar_leaf" and p.side == side]
    if not st:
        for p in lf:
            notes.append(f"piece {p.name}: no collar stand to hang it on, left out")
        return None
    sf, sb = _seams(job, P, "collar_stand", "front", side), _seams(job, P, "collar_stand", "back", side)
    if not sf or not sb:
        notes.append(f"collar {side}: the stand has no seam to both the front and the back neckline, collar left out")
        return None
    stand, F_st, _, F_nk, _ = sf[0]
    _, B_st, _, B_nk, (ln, f0, f1) = sb[0]
    if B_nk[0, 0] > B_nk[-1, 0]:
        B_st, B_nk = B_st[::-1], B_nk[::-1]  # centre back first
    hp = B_st[-1]  # the stand at the shoulder seam
    if np.linalg.norm(F_st[0] - hp) > np.linalg.norm(F_st[-1] - hp):
        F_st, F_nk = F_st[::-1], F_nk[::-1]
    place = _rigid(F_st, front_xy(F_nk), -1.0)
    t = F_st[-1] - F_st[0]
    t = t / np.linalg.norm(t)
    n = np.array([-t[1], t[0]])
    if (np.asarray(stand.poly.centroid.coords[0]) - hp) @ n < 0:
        n = -n
    big = 2000.0
    fwd = Polygon([hp - n * big, hp - n * big + t * big, hp + n * big + t * big, hp + n * big])  # in front of the shoulder seam

    def move(g):
        ps = _polys(g)
        return _valid(Polygon(place(np.array(max(ps, key=lambda q: q.area).exterior.coords)))) if ps else Polygon()
    st_front = move(stand.poly.intersection(fwd))
    # back half: the stand rises off the back neckline, its lean turning from upright at centre back to the front's at the shoulder
    top = []
    up1 = place(hp + n) - place(hp)
    a1 = np.arctan2(up1[0], up1[1])
    bt = np.gradient(B_st, axis=0)
    nk = back_xy(B_nk)
    for k, (q, d) in enumerate(zip(B_st, bt)):
        m = np.array([-d[1], d[0]]) / np.linalg.norm(d)
        m = m if m @ n > 0 else -m
        c = stand.poly.intersection(LineString([q - m, q + m * 400.0]))
        h = np.ptp(np.array([[u, y] for g in getattr(c, "geoms", [c]) for u, y in g.coords]) @ m) if not c.is_empty else 0.0
        a = a1 * k / (len(B_st) - 1)
        top.append(nk[k] + h * np.array([np.sin(a), np.cos(a)]))
    st_back = _valid(Polygon(np.r_[nk, np.array(top)[::-1]]))
    leaf, leaf_xy = Polygon(), None
    for s in _seams(job, P, "collar_leaf", "collar_stand", side)[:1]:
        p, A, _, B, _ = s
        on = (lambda q: np.asarray(q, float)) if np.abs(A - B).max() < 1.0 else _rigid(A, B, 1.0)
        c, sc = on(np.array(p.poly.centroid.coords)), np.array(stand.poly.centroid.coords)
        e = B[-1] - B[0]
        e = np.array([-e[1], e[0]])
        folded = ((c - B[0]) @ e)[0] * ((sc - B[0]) @ e)[0] > 0
        turn = on if folded else (lambda q: _reflect(on(q), B[0], B[-1]))
        leaf = move(_valid(Polygon(turn(p.pts))).intersection(fwd))
        leaf_xy = (p.i, lambda q: place(turn(q)))
    if lf and leaf_xy is None:
        notes.append(f"piece {lf[0].name}: no seam to the collar stand, left out")
    return st_back, st_front, leaf, leaf_xy


def _girth_rows(P, fronts, step=10.0):
    """[[y, width pressed flat]] = half the girth at each height below the underarm: (front + back, both sides) / 2, fronts to centre front."""
    yy = np.arange(-1000.0, -200.0, step)
    tot, seen = np.zeros(len(yy)), np.zeros((len(yy), 4), bool)
    for p in P:
        if p.part not in ("front", "back") or p.side not in fronts:
            continue
        x0, _, x1, _ = p.poly.bounds
        for i, y in enumerate(yy):
            g = p.poly.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
            if not g.is_empty:
                a, _, b, _ = g.bounds
                tot[i] += (HALF_GIRTH_MM - a) if p.part == "front" else b - a
                seen[i, 2 * (p.part == "back") + (p.side == "R")] = True
    return [[float(y), round(float(w) / 2, 2)] for y, w, k in zip(yy, tot, seen) if k.all()]


def layout_from_job(job, parts_map=None, sleeve_angle_deg=None, neck_origin=False):
    """Front view assembled from the flat pattern pieces, no simulation. pose "flat". Widths are flat-cloth widths, so a body
    or sleeve is wider here than when worn.

    Assumptions, one per step:
    - Fronts, and the pockets, flaps, d_panel, welts and epaulettes drawn on them: job frame, x = 570 - x_job (L) or
      -570 - x_job (R), y = y_job. The schema also calls y = 0 the back-neck seam; a draft whose centre-back neck point is not
      at y_job = 0 is off by that much, which a note reports. neck_origin=True shifts the layout by it.
    - A patch or epaulette is used only if 90 % (epaulette: half) of it lies on its front panel; otherwise it has no honest
      place on the front.
    - Which front is on top: the one with "overlap_ramp_mm" > 0, else the higher "layer", else the one carrying the lower main
      zip, else the wearer's left (noted). The top front hides the other front and its lapel.
    - Lapel: mirrored about its "fold" line, as place.py does; without one, about the chord of its seam to the front.
    - Back: only its neckline area shows, through the neck opening. The back block is narrower than the front's, so it is
      stretched sideways until the shoulder-neck points meet.
    - Collar: the stand is laid rigidly on the front neckline; the leaf hangs from the stand's top edge (mirrored about it if
      drawn unfolded, used as is if drawn folded) and is cut at the shoulder seam, behind which it goes round the back. Across
      the back neck the inside of the stand shows at its full cut height. A real collar also rolls and leans: APPROXIMATE.
    - Sleeve: the sewn tube pressed flat with its outer fold through the crown, so the front half shows (half the tube's
      girth wide). It pivots on the shoulder point with the outer fold at sleeve_angle_deg from vertical; default is the
      smallest angle at which the cuff clears the side of the body. The sleeve parts are the WHOLE sleeve, also where the
      body would cover it; the silhouette is the union. APPROXIMATE: the ease of the crown and the turn at the armhole are not modelled.
    - Hardware and hems keep their longest run not covered by cloth; patches never hide hardware.
    """
    notes, parts = [], {}
    P = _pieces(job, parts_map, notes)
    half = HALF_GIRTH_MM
    fronts = {p.side: p for p in P if p.part == "front" and p.side}
    if not fronts:
        raise ValueError("no front panel with a side (front_L / front_R): nothing to lay out")
    lapels = {p.side: p for p in P if p.part == "lapel"}
    sgn = {"L": np.array([1.0, 1.0]), "R": np.array([-1.0, 1.0])}

    def block(q):  # front block, left side
        q = np.asarray(q, float)
        return np.c_[half - q[:, 0], q[:, 1]]

    # which front is on top
    def rank(s):
        f = fronts[s].spec
        return float(f.get("overlap_ramp_mm") or 0), float(f.get("layer") or 0)
    order = sorted(fronts, key=rank)
    if len(order) == 2 and rank("L") == rank("R"):
        low = {h.side for hw in job.get("hardware") or [] for h in _hosts(P, hw) if h.part == "front"
               for nm, _ in classify_hardware(hw, h, np.asarray([q[:2] for q in hw["pts"]], float), h, lapels.get(h.side))
               if nm == "zip_main_lower"}
        order = ["L", "R"] if low == {"R"} else ["R", "L"]
        if len(low) != 1:
            notes.append("overlap side not given in the job: wearer's left front assumed on top")

    stack = []  # (group, side, polygon, piece index), bottom to top
    xy = {}  # piece index -> job (side-normalised) to layout map

    def put(g, s, poly, i=-1):
        if not poly.is_empty:
            stack.append((g, s, poly, i))

    def mirror(s, geom):
        return geom if s == "L" else affinity.scale(geom, -1.0, 1.0, origin=(0, 0))

    def mapper(s, f):
        return lambda q: f(q) * sgn[s]

    # sleeves, behind everything
    for s, f in fronts.items():
        strip = _sleeve_flat(job, P, s, notes)
        if strip is None:
            continue
        F = block(f.pts)
        sh = F[int(np.argmax(F[:, 0] + F[:, 1]))]  # outermost high corner: the shoulder point
        C = np.array(strip.exterior.coords)
        C = np.c_[-C[:, 0], C[:, 1]]  # front seam towards the body

        def turned(a):
            c, k = np.cos(a), np.sin(a)
            return np.c_[c * C[:, 0] - k * C[:, 1], k * C[:, 0] + c * C[:, 1]] + sh
        if sleeve_angle_deg is None:
            cuff = C[:, 1] < C[:, 1].min() + 1.0
            angs = np.radians(np.arange(0.0, 75.1, 0.5))
            clear = [a for a in angs if turned(a)[cuff, 0].min() >= F[:, 0].max()]
            ang = clear[0] if clear else angs[-1]
            notes.append(f"sleeve_w{s}: hung at {np.degrees(ang):.1f} deg from vertical (cuff just clears the body)")
        else:
            ang = np.radians(float(sleeve_angle_deg))
        put("sleeve", s, mirror(s, _valid(Polygon(turned(ang)))))
    for p in P:
        if p.part in ("sleeve", "lapel", "collar_stand", "collar_leaf", "epaulette") and p.side not in fronts:
            notes.append(f"piece {p.name}: no front panel on its side, left out")

    # back neck and collar
    leaves = []
    for s, f in fronts.items():
        nb = _seams(job, P, "collar_stand", "back", s)
        nf = _seams(job, P, "collar_stand", "front", s)
        backs = [p for p in P if p.part == "back" and p.side == s]
        if not backs:
            continue
        if nb and nf:
            hb, hf = nb[0][3][:, 0].max(), block(nf[0][3])[:, 0].max()
        else:
            top = max(backs, key=lambda p: p.pts[:, 1].max())
            hb = top.pts[int(np.argmax(top.pts[:, 1])), 0]
            hf = block(f.pts[[int(np.argmax(f.pts[:, 1]))]])[0, 0]
        k = hf / hb if hb > 1 else 1.0

        def back_xy(q, k=k):
            return np.asarray(q, float) * [k, 1.0]
        for p in backs:
            g = p.poly.intersection(box(0.0, -1e4, hb, 1e4))
            put("back", s, mirror(s, affinity.scale(g, k, 1.0, origin=(0, 0))))
        c = _collar_flat(job, P, s, block, back_xy, notes)
        if c:
            put("collar_stand", s, mirror(s, c[0]))
            leaves.append((s, c))

    # fronts with what is sewn on them
    for s in order:
        f = fronts[s]
        xy[f.i] = mapper(s, block)
        F = _valid(Polygon(xy[f.i](f.pts)))
        put("front", s, F, f.i)
        for s2, c in leaves:
            if s2 == s:
                put("stand_front", s, mirror(s, c[1]))
        for g in ("d_panel", "welt", "pocket", "pocket_flap"):
            for p in (q for q in P if q.part == g and q.side == s):
                on = p.poly.intersection(f.poly).area / p.poly.area
                if on < 0.9:
                    notes.append(f"piece {p.name}: only {100 * on:.0f} % of it lies on {f.name} in the job frame, left out")
                    continue
                xy[p.i] = mapper(s, block)
                put(g, s, _valid(Polygon(xy[p.i](p.pts))), p.i)
        if s in lapels:
            lp = lapels[s]
            fold = np.asarray(lp.spec["fold"], float) * lp.flip if lp.spec.get("fold") else None
            if fold is None:
                sm = _seams(job, P, "lapel", "front", s)
                fold = sm[0][3][[0, -1]] if sm else None
            if fold is None:
                notes.append(f"piece {lp.name}: no fold line and no seam to the front, left out")
            else:
                xy[lp.i] = mapper(s, lambda q, fold=fold: block(_reflect(q, fold[0], fold[1])))
                put("lapel", s, _valid(Polygon(xy[lp.i](lp.pts))), lp.i)
    for p in P:
        if p.part in PATCHES and p.side not in fronts:
            notes.append(f"piece {p.name}: no side (L/R), or no front on that side, left out")
    for s, c in leaves:
        if c[3]:
            xy[c[3][0]] = mapper(s, c[3][1])
            put("collar_leaf", s, mirror(s, c[2]), c[3][0])
    for p in (q for q in P if q.part == "epaulette" and q.side in fronts):
        f = fronts[p.side]
        on = p.poly.intersection(f.poly)
        if on.area < 0.5 * p.poly.area:
            notes.append(f"piece {p.name}: mostly off {f.name} in the job frame, left out")
            continue
        xy[p.i] = mapper(p.side, block)
        put("epaulette", p.side, mirror(p.side, affinity.affine_transform(on, [-1, 0, 0, 1, half, 0])), p.i)

    def visible(groups, side=None, ignore=()):
        got = []
        for k, (g, s, poly, _) in enumerate(stack):
            if g in groups and side in (None, s):
                over = [q[2] for q in stack[k + 1:] if q[0] not in ignore]
                got.append(poly.difference(unary_union(over)) if over else poly)
        return _close(got)

    def _close(gs, r=0.3):  # shut hairline gaps along shared seams
        return unary_union([g.buffer(r, join_style="mitre") for g in gs]).buffer(-r, join_style="mitre")

    have = {(g, s) for g, s, _, _ in stack}
    groups = {g for g, _ in have}
    _region(parts, notes, "silhouette", _close([q[2] for q in stack]))
    _region(parts, notes, "body", _close([q[2] for q in stack if q[0] != "sleeve"]))
    for g in ("sleeve", "collar_leaf", "lapel", "epaulette", "welt"):
        for s in "RL":
            if (g, s) in have:
                # a photographed sleeve lies over the side of the body, so the whole sleeve is given, not the strip left beside a flat body
                _region(parts, notes, f"{g}_w{s}", next(q[2] for q in stack if q[:2] == (g, s)) if g == "sleeve" else visible((g,), s))
    if "collar_stand" in groups:
        _region(parts, notes, "collar_stand", visible(("collar_stand",)))
    if "back" in groups and len(fronts) == 2:
        _region(parts, notes, "neck_opening", visible(("back",)))
    if "d_panel" in groups:
        _region(parts, notes, "d_panel", visible(("d_panel",), ignore=("pocket", "pocket_flap")))
    if "pocket" in groups:
        _region(parts, notes, "pocket", _bridge(visible(("pocket", "pocket_flap")), join="mitre"))
    if "pocket_flap" in groups:
        _region(parts, notes, "pocket_flap", visible(("pocket_flap",)))

    def project(h, pts):
        if h.i not in xy:
            return None, 0.0, f"is on {h.name}, which has no place in the flat view"
        pts = np.asarray(pts, float)
        near = h.poly.buffer(15.0)
        geo = LineString(pts) if len(pts) > 1 else Point(pts[0])
        if not near.covers(geo):
            return None, 0.0, "lies over 15 mm off the piece"
        k = next(k for k, q in enumerate(stack) if q[3] == h.i)
        over = unary_union([q[2] for q in stack[k + 1:] if q[0] not in PATCHES]).buffer(-0.1)
        Q = xy[h.i](pts)
        if len(Q) == 1:
            return (None, 0.0, "is hidden by other cloth") if over.contains(Point(Q[0])) else (Q, 1.0, None)
        Q = _resample(Q, 1.0)
        a, b = _run([not over.contains(Point(q)) for q in Q])
        return (Q[a:b], (b - a) / len(Q), None) if b - a > 1 else (None, 0.0, "is hidden by other cloth")

    for s, f in fronts.items():
        Q, share, why = project(f, hem_path(f))
        if Q is None:
            notes.append(f"hem_w{s} left out: {why}")
            continue
        if share < 0.98:
            notes.append(f"hem_w{s}: {100 * share:.0f} % visible, the longest visible run is given")
        parts["hem_w" + s] = _ln(Q)
    _add_hardware(job, P, parts, notes, project)

    cb = [q[1] for p in P if p.part == "back" for q in p.pts if abs(q[0]) < 1.0]
    if cb and abs(max(cb)) > 0.5:
        if neck_origin:
            for q in parts.values():
                q["pts"] = _round([(x, y - max(cb)) for x, y in q["pts"]])
            notes.append(f"shifted up by {-max(cb):.2f} mm so that the back-neck seam is y = 0")
        else:
            notes.append(f"the back-neck seam is at y_job = {max(cb):.2f}, not 0; y is left as y_job (neck_origin=True shifts it)")
    lay = _layout("flat", f"flat pattern of {job.get('name', 'job')}", parts, notes)
    rows = _girth_rows(P, fronts)
    if rows:
        dy = max(cb) if cb and neck_origin else 0.0
        lay["girth_flat"] = [[round(y - dy, 2), w] for y, w in rows]
    return lay


def main(argv=None):
    import argparse
    a = argparse.ArgumentParser(description="garment job (+ drape state) -> front-view layout JSON")
    a.add_argument("job")
    a.add_argument("--state", help="garment_state.npz of a drape; without it the flat layout is made")
    a.add_argument("--out", required=True)
    o = a.parse_args(argv)
    with open(o.job, encoding="utf-8") as f:
        job = json.load(f)
    lay = layout_from_drape(job, o.state) if o.state else layout_from_job(job)
    with open(o.out, "w", encoding="utf-8") as f:
        json.dump(lay, f, indent=1)


if __name__ == "__main__":
    main()
