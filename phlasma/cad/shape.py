"""Shape sanity check: does a surface (a draped garment region, a printed skin) look like a smooth surface, or crumpled? Numeric checks such as seam length, stretch and
penetration can all pass on a ruffled collar, so this looks at the surface itself.
Metric: the discrete curvature of the surface across every interior edge, kappa = (angle between the two face normals) / (distance between the two face centroids), in 1/mm;
this is the exact curvature of a cylinder sampled by a mesh (angle = arc / R). The check reports the 95th percentile curvature as a radius of curvature R95 = 1 / kappa_95 in mm
(the radius that 5 % of the surface is tighter than) and the tightest edge. A smooth surface of radius R gives R95 about R; a ruffle of amplitude A and wavelength L has peak
curvature A (2 pi / L)^2, so its R95 is of that order. The limit is the manifest's minimum R95. Mesh resolution matters: a ruffle needs several edges per wavelength to be seen.
A region box restricts the check to faces whose centroids lie inside it. Limits have no standard behind them: the default 20 mm minimum R95 was set on synthetic strips
and has NOT been calibrated against photographs of real garments. A pass does not prove a surface looks right."""
import math

import numpy as np


def _submesh(mesh, box):
    if not box:
        return mesh
    lo, hi = np.array(box[0], float), np.array(box[1], float)
    c = mesh.triangles_center
    keep = np.where(np.all((c >= lo) & (c <= hi), axis=1))[0]
    if len(keep) == 0:
        raise ValueError("shape check: no faces inside the region box")
    return mesh.submesh([keep], append=True)


def surface_metrics(mesh, box=None):
    sub = _submesh(mesh, box)
    adj = sub.face_adjacency
    if len(adj) == 0:
        return {"faces": int(len(sub.faces)), "area_mm2": float(sub.area), "edges": 0, "r95_mm": math.inf, "r_min_mm": math.inf, "kappa_p95_per_mm": 0.0}
    ang = sub.face_adjacency_angles
    c = sub.triangles_center
    ell = np.linalg.norm(c[adj[:, 0]] - c[adj[:, 1]], axis=1)
    kappa = ang / np.maximum(ell, 1e-9)
    k95 = float(np.percentile(kappa, 95))
    return {"faces": int(len(sub.faces)), "area_mm2": float(sub.area), "edges": int(len(adj)), "kappa_p95_per_mm": k95,
            "r95_mm": (1.0 / k95) if k95 > 1e-12 else math.inf, "r_min_mm": (1.0 / float(kappa.max())) if kappa.max() > 1e-12 else math.inf}


def shape_check(spec, base="."):
    import os
    import trimesh
    p = spec["mesh"] if os.path.isabs(spec["mesh"]) else os.path.join(base, spec["mesh"])
    mesh = trimesh.load(p, force="mesh")
    m = surface_metrics(mesh, spec.get("region"))
    lim = float(spec.get("min_r95_mm", 20.0))
    return {"name": spec["name"], **m, "limit_min_r95_mm": lim, "pass": bool(m["r95_mm"] >= lim)}
