"""Planar linkage kinematics from the sketch constraint solver (constraints.py): closed-loop mechanisms, not just joint chains.

A linkage is ground pivots, rigid links (point pairs with fixed length), optional tracked points on the coupler, and one driven
joint angle. Each pose is a constraint solve warm-started from the previous pose, so the sweep stays on one assembly branch
(continuation, Allgower & Georg 1990). A pose the solver cannot reach is reported as unreachable (the crank would not turn).

Checks, each a closed form or a named criterion:
  grashof       s + l <= p + q for the shortest, longest and other two links of a four-bar (Grashof 1883; Norton, Design of
                Machinery 6th ed. sec. 2.12). Classifies crank-rocker / double-crank / double-rocker / change-point.
  transmission  angle between coupler and driven link; worst |90 - mu| kept inside the limit, mu >= 40 deg is the usual
                floor (Norton 6th ed. sec. 3.3). Lower means the force goes into the pivots, not the output.
  output        the output link angle against the closed-form Freudenstein solution (tests pin it).
  singular      a pose where the loop Jacobian loses rank (toggle): reported, never silently stepped through.
Limits: planar only, rigid links, no clearances or friction.
"""
import math
import numpy as np
from .constraints import Sketch, TOL


def grashof(lengths):
    """four-bar link lengths (any order): {class, grashof, s, l}. Pivot-to-pivot lengths: ground, crank, coupler, rocker."""
    s, p, q, l = sorted(lengths)
    ok = s + l <= p + q + 1e-12
    return {"grashof": bool(ok), "s": s, "l": l, "sum_sl": s + l, "sum_pq": p + q,
            "change_point": abs(s + l - (p + q)) < 1e-9}


def classify_fourbar(ground, crank, coupler, rocker):
    g = grashof([ground, crank, coupler, rocker])
    if not g["grashof"]:
        g["class"] = "non-Grashof: double-rocker (triple rocker), no link turns fully"
        return g
    s = g["s"]
    if g["change_point"]:
        g["class"] = "change-point (Grashof limit): the links fold flat at one pose, singular"
    elif math.isclose(s, crank):
        g["class"] = "Grashof crank-rocker (crank turns fully, rocker oscillates)"
    elif math.isclose(s, ground):
        g["class"] = "Grashof double-crank (drag link)"
    elif math.isclose(s, coupler):
        g["class"] = "Grashof double-rocker"
    else:
        g["class"] = "Grashof rocker-crank (the rocker is the shortest link and turns fully)"
    return g


def freudenstein_output(ground, crank, coupler, rocker, theta_deg, branch=1):
    """closed-form output angle (deg, measured at the rocker pivot from the ground line) for crank angle theta.
    Freudenstein 1955 / Norton: a cos(t4) + b sin(t4) = c  with a = 2 r4 (r1 - r2 cos t2), b = -2 r4 r2 sin t2,
    c = r3^2 - r1^2 - r2^2 - r4^2 + 2 r1 r2 cos t2 (from |B - A| = r3 with B = P + r4 e(t4))."""
    t2 = math.radians(theta_deg)
    r1, r2, r3, r4 = ground, crank, coupler, rocker
    a = 2 * r4 * (r1 - r2 * math.cos(t2))
    b = -2 * r4 * r2 * math.sin(t2)
    c = r3 ** 2 - r1 ** 2 - r2 ** 2 - r4 ** 2 + 2 * r1 * r2 * math.cos(t2)
    d = math.hypot(a, b)
    if d < abs(c) - 1e-12:
        return None
    phi = math.atan2(b, a)
    t4 = phi + branch * math.acos(max(-1.0, min(1.0, c / d)))
    return math.degrees(t4)


def build(job, theta_deg, start=None):
    """Sketch of the linkage at crank angle theta. job: {points:{n:[x,y]}, ground:[names], links:[[a,b], ...] (rigid, length from the
    start pose unless given as [a,b,length]), driver:{from:ground pivot, to:point, ref:ground point} angle of from->to measured
    from from->ref, counter-clockwise}"""
    s = Sketch()
    pos = start or job["points"]
    for n, xy in pos.items():
        s.point(n, *xy)
    for n in job["ground"]:
        s.fix(n, *job["points"][n])
    for k, link in enumerate(job["links"]):
        a, b = link[0], link[1]
        L = link[2] if len(link) > 2 else math.dist(job["points"][a], job["points"][b])
        s.distance(a, b, L, name=f"link{k}:{a}-{b}")
    for r in job.get("rigid", []):                 # rigid triangles: every pair at its start distance
        for i in range(len(r)):
            for j in range(i + 1, len(r)):
                s.distance(r[i], r[j], math.dist(job["points"][r[i]], job["points"][r[j]]), name=f"rigid:{r[i]}-{r[j]}")
    d = job["driver"]
    s.line("_drv", d["from"], d["to"]), s.line("_ref", d["from"], d["ref"])
    s.angle("_ref", "_drv", theta_deg, name="driver")
    return s


def sweep(job, angles, log=lambda *a, **k: None):
    """pose at each crank angle by continuation. Returns rows {theta, ok, points, transmission_deg, singular}"""
    rows, prev = [], None
    track = job.get("track", [])
    tm = job.get("transmission")                    # {"coupler": [a, b], "output": [p, b]}
    for th in angles:
        s = build(job, th, start=prev)
        rep = s.solve()
        ok = rep["status"] in ("fully_constrained", "over_constrained") and rep["residual"] < TOL
        row = {"theta": float(th), "ok": bool(ok), "status": rep["status"], "dof": rep.get("dof")}
        if ok:
            prev = {n: list(s.get(n)) for n in s.pts}
            row["points"] = {n: [round(v, 6) for v in prev[n]] for n in prev}
            row["singular"] = rep.get("dof", 0) > 0
            if tm:
                def vec(a, b):
                    return np.subtract(s.get(b), s.get(a))
                u, w = vec(*tm["coupler"]), vec(*tm["output"])
                cosm = float(np.dot(u, w) / (np.linalg.norm(u) * np.linalg.norm(w)))
                mu = math.degrees(math.acos(max(-1, min(1, cosm))))
                row["transmission_deg"] = round(min(mu, 180 - mu), 3)
        rows.append(row)
    return rows


def analyse(job, n=73, log=lambda *a, **k: None):
    start = job.get("sweep", [0, 360])
    angles = np.linspace(start[0], start[1], n)
    rows = sweep(job, angles, log)
    reach = [r for r in rows if r["ok"]]
    out = {"poses": len(rows), "reachable": len(reach), "unreachable_deg": [r["theta"] for r in rows if not r["ok"]][:20],
           "singular_deg": [r["theta"] for r in reach if r.get("singular")][:20]}
    if reach and "transmission_deg" in reach[0]:
        mus = [r["transmission_deg"] for r in reach]
        out["min_transmission_deg"] = min(mus)
        out["min_transmission_at_deg"] = reach[int(np.argmin(mus))]["theta"]
    for t in job.get("track", []):
        pts = np.array([r["points"][t] for r in reach])
        if len(pts):
            out.setdefault("tracked", {})[t] = {"x_range": [float(pts[:, 0].min()), float(pts[:, 0].max())],
                                                "y_range": [float(pts[:, 1].min()), float(pts[:, 1].max())]}
    return out, rows
