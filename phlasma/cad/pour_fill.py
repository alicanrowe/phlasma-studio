"""phlasma cad pour_fill: does a yield-stress mix, fed the way the plan says, reach every part of the REAL mold cavity? Simulation only, nothing poured.
A CHECK of a feed plan against the mold STLs, not a generator. It replaces the unrolled-ring estimate of pour_flow (one path length, one gap)
with the shortest flow path through the voxelised cavity.

Method (each step a named algorithm):
  cavity         the voxel fill of moldcheck.py (parity ray fill, gravity fill from the pour point).
  local gap w    local thickness: diameter of the largest ball inside the gap that covers the voxel (Hildebrand & Rueegsegger 1997), from the
                 distance to the mold only (the free surface is not a wall). Read as 2 d - res, which is at most one voxel under the true gap.
  stopped shape  a Bingham mix in a slot stands still while its level drops by no more than 2 tau0 / (rho g w) per unit length (wall shear =
                 yield stress on both faces; the same balance as rheology.gap_fill). The level reachable at x is therefore H - k T(x), with
                 k = tau0/(rho g) and T(x) the smallest integral of 2/w ds from the feed to x: an eikonal problem |grad T| = 2/w, solved with
                 Dijkstra's algorithm (1959) on the 26-neighbour voxel graph. Grid paths are never shorter than the true path (up to about 10 %
                 longer), so the margin errs to the safe side. The vertical drop costs friction too; the ring estimate left that out.
  yield capacity k_max: the stiffest mix (as a yield length) for which H - k T stays above the mix along the whole path to every voxel; bisection
                 on a Dijkstra that drops the voxels the level cannot reach. margin = k_max / k_mix.
  sealed air     H*(x), the feed level at which the mix arrives at x while the pour runs, gives the filling order: a stream wets what it falls on at
                 the surface's own height, and the mix creeps sideways from there (under the windows, over the floor) at the slope above. Air at x escapes only along voxels still dry, so it
                 is sealed when the best dry route to the open top closes (a bottleneck path, from the maximum spanning tree, Kruskal 1956)
                 before the mix arrives. A level-surface check (moldcheck air_trap) cannot see this: a stiff mix stands tilted.
  two stages     a feed may put its first litres in one place ("first"): the mix then crosses the floor as one front and pushes the air out ahead of
                 it, where an even feed closes on the middle of the floor from all sides and seals a pocket there.
  pause budget   (margin - 1) tau0 / A_thix, linear build-up at rest (Roussel 2006): how long the pour may stop before a plug no longer restarts.
Not modelled: inertia, viscosity (it sets speed, not the stopped shape), fibres, vibration (left out, which is conservative), sealed air compressing.

job: {"mold_job": path of the mold job (or "mold": {...} the job itself), "mold": dir of STLs, "fill_level"?: overrides the mold job, "res"?: 3.0,
      "feeds": [{"name", "first"?: {"litres", plus stations | arcs | points: where the first litres go}, "stations": n, "start_deg"?: 0} | {"name", "arcs": [[a0, a1], ..]} | {"name", "points": [[x, y], ..]}],
      "mix": {"slump_flow_mm": worst, "slump_flow_loss_mm": table as in pour_flow, "sf_floor_mm": 500, "end_of_pour_min": [..],
              "density_kg_m3", "athix_pa_s"}, "vents"?: [[x, y, z], ..], "floor_z"?: everything below this z is the floor (with a "first" stage, the first litres must cover it), "chosen"?: {"feed", "end_of_pour_min"}, "min_margin"?: 1.2 (MY CHOICE),
      "max_sealed_cm3"?: 1.0 (MY CHOICE)}"""
import json
import math
import os

import numpy as np

from ..core.jobs import BadJob
from . import rheology as R

STEPS = [(dz, dy, dx) for dz in (-1, 0, 1) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dz, dy, dx) > (0, 0, 0)]     # 13 of 26 neighbours, each edge once


def local_gap(cast, solid, res):
    """mm, per cast voxel: diameter of the largest inscribed ball (distance to solid only) that covers it, less one voxel."""
    from scipy import ndimage
    at = np.argwhere(cast)
    box = tuple(slice(max(0, a - 2), b + 3) for a, b in zip(at.min(0), at.max(0)))       # work on the cavity's box only
    c = cast[box]
    d = np.where(c, ndimage.distance_transform_edt(~solid[box], sampling=res), 0.0)
    w = np.zeros(c.shape, np.float32)
    left = c.copy()
    levels = np.unique(np.floor(d[c] / (0.5 * res) + 1e-6))[::-1] * 0.5 * res            # radii in half voxels, rounded down, largest first
    for r in levels:
        if not left.any():
            break
        cov = left & (ndimage.distance_transform_edt(~(d >= r - 1e-6), sampling=res) < r + 0.87 * res)
        w[cov] = max(2.0 * r - res, res)          # + half a voxel diagonal: a wall voxel of the staircase belongs to the ball that touches it
        left &= ~cov
    out = np.zeros(cast.shape, np.float32)
    out[box] = np.where(c, np.maximum(w, res), 0.0)
    return out


def falling_reach(cast, start):
    """voxels a falling stream wets on its way down: straight down, and where a wall is in the way, to the nearest open voxel of the next layer
    (at most 2.5 voxels off). start: bool layer mask at the top of the cavity (same shape as cast)."""
    from scipy import ndimage
    r = start & cast
    top = int(np.nonzero(r.any((1, 2)))[0].max())
    for k in range(top - 1, -1, -1):
        src = r[k + 1]
        if not src.any() or not cast[k].any():
            break
        r[k] |= src & cast[k]
        yy, xx = np.nonzero(src & ~cast[k])
        if len(yy):
            dist, (iy, ix) = ndimage.distance_transform_edt(~cast[k], return_indices=True)
            ok = dist[yy, xx] <= 2.5
            r[k, iy[yy[ok], xx[ok]], ix[yy[ok], xx[ok]]] = True
    return r


class Cavity:
    """voxel graph of a cavity. cast: bool [nz, ny, nx]; w: gap in mm; lo: grid corner; res: mm."""

    def __init__(self, cast, w, lo, res):
        from scipy.sparse import coo_matrix
        self.res, self.lo = float(res), np.asarray(lo, float)
        self.ijk = np.argwhere(cast)
        self.n = len(self.ijk)
        ids = np.full(np.array(cast.shape) + 2, -1, np.int64)
        core = ids[1:-1, 1:-1, 1:-1]
        core[cast] = np.arange(self.n)
        p = self.ijk + 1
        slow = 2.0 / w[cast].astype(float)          # 1/mm
        I, J, C = [], [], []
        for s in STEPS:
            j = ids[p[:, 0] + s[0], p[:, 1] + s[1], p[:, 2] + s[2]]
            ok = j >= 0
            i = np.nonzero(ok)[0]
            j = j[ok]
            I.append(i); J.append(j); C.append(self.res * math.sqrt(sum(v * v for v in s)) * 0.5 * (slow[i] + slow[j]))
        self.i, self.j = np.concatenate(I), np.concatenate(J)
        self.graph = coo_matrix((np.concatenate(C), (self.i, self.j)), shape=(self.n, self.n)).tocsr()
        self.xyz = self.lo + (self.ijk[:, ::-1] + 0.5) * self.res

    def solve(self, sources):
        """T(x) and the tree of shortest paths from a set of source voxels."""
        from scipy.sparse.csgraph import dijkstra
        T, pred, _ = dijkstra(self.graph, directed=False, indices=np.asarray(sources), min_only=True, return_predecessors=True)
        pred = np.where(pred < 0, np.arange(self.n), pred)
        return T, pred

    def running(self, wetted, k):
        """Feed level at which each voxel is reached while the pour RUNS: the stream falls onto the rising surface, so every voxel the stream wets
        is reached when the surface gets there (at its own height), and the mix creeps from there into the parts no stream falls on
        (under a window, across the floor) at the cost k 2/w. Dijkstra from one extra node tied to the wetted voxels at their heights."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        z = self.xyz[:, 2]
        zmin = float(z.min()) - 1.0
        g = self.graph.tocoo()
        n = self.n
        G = coo_matrix((np.concatenate([k * g.data, z[wetted] - zmin]), (np.concatenate([g.row, np.full(len(wetted), n)]), np.concatenate([g.col, wetted]))), shape=(n + 1, n + 1)).tocsr()
        a, pred = dijkstra(G, directed=False, indices=n, return_predecessors=True)
        pred = np.where((pred < 0) | (pred == n), np.arange(n + 1), pred)
        return self.along(np.maximum(a + zmin, np.append(z, zmin)), pred, np.maximum)[:n]

    @staticmethod
    def along(val, pred, op):
        """op (np.minimum / np.maximum) of val over the whole path back to the feed, by pointer jumping."""
        val, pred = val.copy(), pred.copy()
        while True:
            val = op(val, val[pred])
            nxt = pred[pred]
            if np.array_equal(nxt, pred):
                return val
            pred = nxt

    def reached(self, sources, k, H, alive=None):
        """voxels a mix of yield length k reaches from the sources held at level H: the level must stay above the mix along the WHOLE path.
        Plain Dijkstra may cut through voxels the level cannot reach. T of the unconstrained problem is a lower bound, so a voxel that fails
        with it is truly out: take those out and solve again until none fails. That is exact on the grid."""
        z = self.xyz[:, 2]
        alive = np.ones(self.n, bool) if alive is None else alive.copy()
        srcs = np.asarray(sources)
        while True:
            idx = np.nonzero(alive)[0]
            back = np.full(self.n, -1)
            back[idx] = np.arange(len(idx))
            T = self._dijkstra(self.graph[idx][:, idx], back[srcs[alive[srcs]]])
            bad = ~(z[idx] + k * T <= H)
            if not bad.any():
                return alive
            alive[idx[bad]] = False

    @staticmethod
    def _dijkstra(graph, src):
        from scipy.sparse.csgraph import dijkstra
        return dijkstra(graph, directed=False, indices=src, min_only=True)

    def capacity(self, sources, region, H, tol=0.02):
        """(k_max, index of the governing voxel): the stiffest mix, as a yield length, that still fills every voxel of region."""
        z = self.xyz[:, 2]
        T, pred = self.solve(sources)
        with np.errstate(divide="ignore", invalid="ignore"):
            c = np.where(T > 0, (H - z) / T, np.inf)
        hi_all = np.where(region, c, np.inf)                      # ignores the path: an upper bound
        lo = float(np.where(region, self.along(c, pred, np.minimum), np.inf).min())       # the shortest path itself: a lower bound
        where, hi = int(np.argmin(hi_all)), float(hi_all.min())
        alive = None
        while hi - lo > tol * hi:                                 # bisection; what a softer mix cannot reach, a stiffer one cannot either
            mid = 0.5 * (lo + hi)
            a = self.reached(sources, mid, H, alive)
            if (region & ~a).any():
                hi = mid
                miss = np.nonzero(region & ~a)[0]
                where = int(miss[np.argmax(z[miss])])               # the first voxel missed on the way down, not what it cuts off below
            else:
                lo, alive = mid, a
        return lo, where

    def sealed(self, arrive, vents, tol=None):
        """voxels whose dry route to a vent closes more than tol mm of feed level before the mix arrives; returns (mask, level at which they are sealed)."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import breadth_first_order, minimum_spanning_tree
        tol = 2 * self.res if tol is None else tol            # MY CHOICE: two voxels, the staircase noise of the grid
        a = np.minimum(arrive, 1e6)                           # unreachable voxels never fill
        top = float(a.max()) + 1.0
        cost = top - np.minimum(a[self.i], a[self.j])         # > 0; the tree that keeps the last-filled links
        n = self.n
        hub = np.full(len(vents), n)                          # one extra node joins all the vents
        g = coo_matrix((np.concatenate([cost, np.full(len(vents), 1e-3)]), (np.concatenate([self.i, hub]), np.concatenate([self.j, vents]))), shape=(n + 1, n + 1))
        tree = minimum_spanning_tree(g.tocsr())
        order, pred = breadth_first_order(tree, n, directed=False)
        pred = np.where(pred < 0, np.arange(n + 1), pred)
        seal = self.along(np.append(a, np.inf), pred, np.minimum)[:n]
        return a - seal > tol, seal


def feed_voxels(cav, feed, izh, half_deg):
    """source voxels in the top layer. stations: n points evenly round the axis; arcs: a stream walked over [a0, a1] degrees; points: xy."""
    top = np.nonzero(cav.ijk[:, 0] == izh)[0]
    if not len(top):
        raise BadJob("pour_fill: no cavity voxels at the fill level")
    xy = cav.xyz[top, :2]
    ang = np.degrees(np.arctan2(xy[:, 1], xy[:, 0])) % 360.0
    if "arcs" in feed:
        m = np.zeros(len(top), bool)
        for a0, a1 in feed["arcs"]:
            m |= ((ang - a0) % 360.0) <= ((a1 - a0) % 360.0 or 360.0)
    elif "stations" in feed:
        n = int(feed["stations"])
        m = np.zeros(len(top), bool)
        for i in range(n):
            m |= np.abs((ang - feed.get("start_deg", 0.0) - 360.0 * i / n + 180.0) % 360.0 - 180.0) <= half_deg
    elif "points" in feed:
        m = np.zeros(len(top), bool)
        for q in feed["points"]:
            m[np.argmin(((xy - np.asarray(q, float)) ** 2).sum(1))] = True
    else:
        raise BadJob("pour_fill: a feed needs stations, arcs or points")
    if not m.any():
        raise BadJob(f"pour_fill: feed {feed.get('name')} touches no cavity voxel")
    return top[m]


def _wetted(cav, cast, src):
    start = np.zeros(cast.shape, bool)
    start[tuple(cav.ijk[src].T)] = True
    return np.nonzero(falling_reach(cast, start)[tuple(cav.ijk.T)])[0]


def pour_fill(job, out, log, **opts):
    """phlasma cad pour_fill: shortest-path (eikonal) Bingham fill of the real mold cavity for each feed plan, with sealed-air and pause checks. Simulation only, nothing poured."""
    from . import moldcheck as MC
    base = job.get("_dir", ".")
    mj = job.get("mold_job")
    if isinstance(mj, str):
        mj = json.load(open(os.path.join(base, mj)))
    if not isinstance(mj, dict) or not job.get("feeds") or not job.get("mix"):
        raise BadJob("pour_fill: the job needs mold_job, feeds and mix")
    mj = dict(mj)
    if job.get("mold"):
        mj["mold"] = job["mold"]
    if not os.path.isabs(mj["mold"]):
        mj["mold"] = os.path.join(base, mj["mold"])
    mj["res"] = float(job.get("res", mj.get("res", 3.0)))
    H = mj["fill_level"] = float(job.get("fill_level", mj["fill_level"]))
    rim = float(mj["rim"])
    keep = {}
    MC.analyse(mj, log, keep=keep)
    if not keep.get("poured"):
        raise BadJob("pour_fill: the gravity fill never reaches the cavity; run `phlasma cad mold` first")
    grid, cast, izh = keep["grid"], keep["cast"], keep["izh"]
    cav = Cavity(cast, local_gap(cast, keep["solid"], grid.res), grid.lo, grid.res)
    piece = cav.xyz[:, 2] <= rim
    mix = job["mix"]
    rho, athix = float(mix["density_kg_m3"]), float(mix["athix_pa_s"])
    floor = float(mix.get("sf_floor_mm", 500.0))
    top = np.nonzero(cav.ijk[:, 0] == izh)[0]
    extra = [int(np.argmin(((cav.xyz - np.asarray(v, float)) ** 2).sum(1))) for v in job.get("vents", [])]
    rows = []
    for feed in job["feeds"]:
        src = feed_voxels(cav, feed, izh, half_deg=float(feed.get("half_deg", 3.0)))
        cap, worst = cav.capacity(src, piece, H)
        wetted = _wetted(cav, cast, src)
        first = feed.get("first")
        wet1 = _wetted(cav, cast, feed_voxels(cav, first, izh, half_deg=float(first.get("half_deg", 3.0)))) if first else None
        for t in mix["end_of_pour_min"]:
            dl = R.slump_loss_mm(float(t), mix["slump_flow_loss_mm"])
            sf = float(mix["slump_flow_mm"]) - dl[2] if dl else None
            row = {"feed": feed["name"], "end_of_pour_min": float(t), "slump_flow_at_end_mm": sf, "in_model_range": sf is not None and sf >= floor}
            if row["in_model_range"]:
                k = R.yield_length_from_spread_mm(sf)
                tau0 = k / 1000.0 * rho * R.G
                m = cap / k
                row.update({"yield_length_mm": k, "tau0_pa": tau0, "margin": m, "worst_at_mm": cav.xyz[worst].round(1).tolist(),
                            "pause_budget_s": max(0.0, (m - 1.0) * tau0 / athix),
                            "unfilled_cm3": 0.0 if m >= 1.0 else float((piece & ~cav.reached(src, k, H)).sum()) * grid.res ** 3 / 1000.0})
                arrive, open_top = cav.running(wetted, k), np.concatenate([top, np.array(extra, int)]).astype(int)
                early = None
                if first:
                    a1 = cav.running(wet1, k)
                    n1 = min(cav.n, int(round(float(first["litres"]) * 1e6 / grid.res ** 3)))
                    lvl = float(np.partition(a1, n1 - 1)[n1 - 1])
                    row["first_stage_level_mm"] = lvl
                    row["floor_covered_by_first_stage"] = bool((a1[cav.xyz[:, 2] < float(job.get("floor_z", -1e9))] <= lvl).all())
                    early = a1 <= lvl
                    m1, s1 = cav.sealed(a1, open_top)
                    arrive = np.where(early, float(arrive.min()) - 1e4 + a1, arrive)      # poured first, so filled before anything in stage two
                mask, seal = cav.sealed(arrive, open_top)
                if first:
                    mask, seal = np.where(early, m1, mask), np.where(early, s1, seal)
                mask &= piece
                row["sealed_cm3"] = float(mask.sum()) * grid.res ** 3 / 1000.0
                row["sealed_pockets"] = _pockets(cav, mask, seal)
            rows.append(row)
            log("pour_fill", "info", **{a: b for a, b in row.items() if a != "sealed_pockets"})
    need, amax = float(job.get("min_margin", 1.2)), float(job.get("max_sealed_cm3", 1.0))
    ch = job.get("chosen") or {}
    pick = [r for r in rows if r["feed"] == ch.get("feed") and r["end_of_pour_min"] == float(ch.get("end_of_pour_min", -1))] if ch else rows
    if not pick:
        raise BadJob("pour_fill: chosen names a feed and time that are not in the job")
    good = [r for r in pick if r["in_model_range"]]
    checks = {"in_model_range": {"pass": len(good) == len(pick)},
              "fills": {"pass": bool(good) and all(r["margin"] >= need for r in good), "min_margin": need, "worst": min((r["margin"] for r in good), default=None)},
              "no_sealed_air": {"pass": bool(good) and all(r["sealed_cm3"] <= amax for r in good), "limit_cm3": amax, "worst": max((r["sealed_cm3"] for r in good), default=None)}}
    if "floor_z" in job and any("first_stage_level_mm" in r for r in good):
        checks["first_stage_covers_floor"] = {"pass": all(r["floor_covered_by_first_stage"] for r in good if "first_stage_level_mm" in r), "floor_z": float(job["floor_z"])}
    if job.get("vents"):
        shut = [v for v in job["vents"] if not vent_open(v, cast, keep["solid"], grid)]
        checks["vents_exist"] = {"pass": not shut, "not_open_in_the_mold": shut}
    summary = {"name": job.get("name", "pour_fill"), "requirements": {k: v for k, v in job.items() if not k.startswith("_")}, "fill_level_mm": H, "rim_mm": rim,
               "res_mm": grid.res, "cast_l": cav.n * grid.res ** 3 / 1e6, "cast_l_below_rim": float(piece.sum()) * grid.res ** 3 / 1e6, "rows": rows,
               "note": "Simulation only, nothing poured."}
    path = os.path.join(out, "pour_fill.json")
    os.makedirs(out, exist_ok=True)
    with open(path, "w") as f:
        json.dump(summary, f, indent=1, default=float)
    return {"outputs": {"summary": path}, "checks": checks, "metrics": {"margin": checks["fills"]["worst"], "sealed_cm3": checks["no_sealed_air"]["worst"]}}


def vent_open(v, cast, solid, grid, reach=2):
    """a vent in the plan is a hole in the mold: near the point there is empty space that is not cavity, touches the cavity and leads outside"""
    from scipy import ndimage
    i = np.floor((np.asarray(v, float) - grid.lo) / grid.res).astype(int)[::-1]
    if np.any(i < 0) or np.any(i >= cast.shape):
        return False
    lab, _ = ndimage.label(~solid & ~cast)
    out = np.unique(np.concatenate([lab[-1].ravel(), lab[0].ravel(), lab[:, 0].ravel(), lab[:, -1].ravel(), lab[:, :, 0].ravel(), lab[:, :, -1].ravel()]))
    box = tuple(slice(max(0, a - reach), a + reach + 1) for a in i)
    free = np.isin(lab[box], out[out > 0])
    return bool((ndimage.binary_dilation(cast[box]) & free).any())


def _pockets(cav, mask, seal, keep=6):
    from scipy import ndimage
    if not mask.any():
        return []
    v = np.zeros(cav.ijk.max(0) + 1, bool)
    v[tuple(cav.ijk[mask].T)] = True
    lab, n = ndimage.label(v, np.ones((3, 3, 3)))
    l = lab[tuple(cav.ijk[mask].T)]
    xyz, s = cav.xyz[mask], seal[mask]
    out = [{"cm3": float((l == q).sum()) * cav.res ** 3 / 1000.0, "at_mm": xyz[l == q].mean(0).round(1).tolist(), "top_z_mm": float(xyz[l == q][:, 2].max()),
            "highest_point_mm": xyz[l == q][np.argmax(xyz[l == q][:, 2])].round(1).tolist(), "sealed_at_level_mm": float(s[l == q].min())} for q in range(1, n + 1)]
    return sorted(out, key=lambda r: -r["cm3"])[:keep]
