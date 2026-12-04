"""Cable lengths from CAD. Placements are points in the CAD frame (mm). A cable's length is the polyline through
its route (part refs or [x,y,z] waypoints), the longest over every pose given, plus a service loop at each end."""
import math

LOOP_MM = 80.0
CHAIN_FACTOR = 1.15     # a cable chain runs longer than the straight path


def placements_from_mech(mech, mounts, poses=(None,)):
    """mech: phlasma.cad.mech.Mech. mounts: {ref: (part_name, (x, y, z) in that part's frame)}. One placements dict per pose."""
    import numpy as np
    out = []
    for q in poses:
        W = mech.pose(q)
        out.append({ref: [float(v) for v in (W[part] @ np.array([*xyz, 1.0]))[:3]] for ref, (part, xyz) in mounts.items()})
    return out


def _pts(route, pl):
    pts, miss = [], []
    for r in route:
        if isinstance(r, (list, tuple)):
            pts.append(r)
        elif r in pl:
            pts.append(pl[r])
        else:
            miss.append(r)
    return pts, miss


def cable_length_m(cable, placements):
    """-> (length_m, source, missing_refs). placements: one dict or a list of dicts (one per pose)."""
    if "length_m" in cable and "route" not in cable:
        return cable["length_m"], "typed", []
    pls = placements if isinstance(placements, list) else [placements]
    best, miss = 0.0, []
    for pl in pls:
        pts, m = _pts(cable.get("route", []), pl)
        miss += m
        if len(pts) >= 2:
            best = max(best, sum(math.dist(a, b) for a, b in zip(pts, pts[1:])))
    if miss or best == 0.0:
        return cable.get("length_m", 0.0), "missing", sorted(set(miss))
    best *= CHAIN_FACTOR if cable.get("chain") else 1.0
    return round((best + 2 * cable.get("loop_mm", LOOP_MM)) / 1000.0, 3), "cad", []
