"""IKIYA stand collar across the cowhide bending band (simulation only, nothing built or measured).

Two models, both fed the flexural rigidity G [N*m] of `fabric_calib.cowhide_G_band`:

* `stand_elastica`: the exact heavy elastica of a strip standing up from a clamp (the collar's neck seam), leaning
  outward by `lean_deg` from vertical, under its own weight. Units s/h and M/(W h^2), lambda = W h^3 / G:
      theta'(s) = lambda M(s),  M'(s) = -(1 - s) sin theta(s),  theta(0) = lean,  M(1) = 0
  (theta from vertical, outward positive; M is the moment of the weight above s). With no lean the strip buckles
  under its own weight at lambda = 7.837 (Greenhill's self-weight column, q l^3 / EI = 7.837; the value is not taken
  on trust: `greenhill_lambda` recomputes it from the linearised problem and the test checks it). The strip model is what the collar's free front ends see (no ring support), so it
  is the conservative check.
* `collar_3d`: the whole collar band on sim_xpbd.Cloth with bending="quadratic" (the main sim), neck seam pinned on
  a cylinder round the neck tilted forward, gravity on. The closed part of the ring cannot lean out without
  stretching its top edge, so the 3D collar is far stiffer at the back than the strip; the ends flare.

Collar geometry (IKIYA reconstruction draft, alicanrowe-site branch claude/project-thread-bi04vg,
handoff/ikiya-reconstruction/draft_pattern.py and cut/ikiya_parts.csv, commit ecd24b5; the draft itself calls the
collar shape "assumed, lay-flat approximated"):
    neck seam 457 mm (derived: parts.csv 475 mm top-edge length / the draft's 1.04 top flare), height 70 mm at the
    centre back tapering to 52.5 mm at the front ends (70 (1 - 0.25 a^2)), neck edge curving 12 mm at the ends.
    Neck radius 82 mm (phlasma/garment/place.py collar placement). Forward tilt of the neck 15 deg: ASSUMED.
"""
import math

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from . import fabric_calib as fc

GREENHILL = 7.837  # lambda at which a vertical self-weighted strip buckles (Greenhill; recomputed by greenhill_lambda)


def greenhill_lambda():
    """Linearised buckling of the self-weighted vertical strip: theta'' = -lambda (1 - s) theta, theta(0) = 0 (clamp),
    theta'(1) = 0 (free top, M = 0). Smallest lambda with a non-zero solution, by shooting."""
    def end_slope(lam):
        r = solve_ivp(lambda s, y: [y[1], -lam * (1.0 - s) * y[0]], [0.0, 1.0], [0.0, 1.0], rtol=1e-11, atol=1e-13)
        return r.y[1, -1]
    return brentq(end_slope, 5.0, 10.0, xtol=1e-10)

IKIYA_COLLAR = dict(
    neck_len=0.457, h_cb=0.070, h_cf=0.0525, neck_rise=0.012, neck_radius=0.082, tilt_deg=15.0,
    source="draft_pattern.py collar_height 70 mm, top 70 (1 - 0.25 a^2), bottom 12 a^2; parts.csv 475 x 85 mm; "
           "place.py R = 82 mm; tilt 15 deg ASSUMED",
)

# Criteria (chosen here, labelled; no garment standard sets them)
ROT_LIMIT_DEG = 10.0      # stand angle loss: the top edge may rotate outward at most 10 deg more than its seam lean
BUCKLE_FACTOR = 2.0       # the CB strip must sit at most half of Greenhill's lambda (factor 2 on G)
TOP_DROP_LIMIT_MM = 5.0   # 3D: no point of the top edge may sink more than 5 mm
FLARE_LIMIT_DEG = 10.0    # 3D, too stiff: the front ends may spring out at most 10 deg from the neck-hugging wrap
CHIN_PUSH = dict(width=0.05, defl=0.015, limit_N=2.0)  # too stiff: pushing 50 mm of the CF top edge 15 mm out takes > 2 N


def _shoot(lam, th0, m0, dense=False):
    def rhs(s, y):
        return [lam * y[1], -(1.0 - s) * math.sin(y[0]), math.sin(y[0]), math.cos(y[0])]
    return solve_ivp(rhs, [0.0, 1.0], [th0, m0, 0.0, 0.0], rtol=1e-10, atol=1e-12, dense_output=dense)


def stand_elastica(lam, lean_deg):
    """Strip clamped at its foot, leaning `lean_deg` outward, own weight. Returns the primary (standing) branch:
    tip angle from vertical, extra rotation of the tip over the lean, tip height / h, and whether lambda is past
    Greenhill's buckling load (then the first branch found is the fallen-over state)."""
    th0 = math.radians(lean_deg)
    f = lambda m0: _shoot(lam, th0, m0).y[1, -1]
    grid = np.linspace(0.0, 0.5, 201)
    vals = [f(m) for m in grid]
    k = next(i for i in range(len(grid) - 1) if vals[i] <= 0 < vals[i + 1] or vals[i] == 0)
    m0 = brentq(f, grid[k], grid[k + 1], xtol=1e-13) if vals[k] != 0 else grid[k]
    y = _shoot(lam, th0, m0).y[:, -1]
    tip = math.degrees(y[0])
    return dict(lam=lam, lean_deg=lean_deg, tip_deg=tip, rot_deg=tip - lean_deg, height=float(y[3]),
                out=float(y[2]), m0=float(m0), past_greenhill=lam >= GREENHILL)


def strip_lambda(G, areal_mass, h):
    return areal_mass * fc.G_STD * h ** 3 / G


def G_needed(areal_mass, h, lean_deg, rot_limit_deg=ROT_LIMIT_DEG, buckle_factor=None):
    """Smallest G [N*m] for which the strip of height h, leaning lean_deg, rotates at most rot_limit_deg (and, with
    buckle_factor, stays below Greenhill / buckle_factor)."""
    W = areal_mass * fc.G_STD
    lam = brentq(lambda l: stand_elastica(l, lean_deg)["rot_deg"] - rot_limit_deg, 1e-3, GREENHILL * 0.999, xtol=1e-6)
    if buckle_factor:
        lam = min(lam, GREENHILL / buckle_factor)
    return W * h ** 3 / lam


def chin_push_force(G, h, width=CHIN_PUSH["width"], defl=CHIN_PUSH["defl"]):
    """Small-deflection cantilever: force [N] to push `width` of the top edge `defl` outward, F = 3 G width defl / h^3.
    (Strip only: the ring makes the real collar stiffer, so this under-reports at the back, not at the free ends.)"""
    return 3.0 * G * width * defl / h ** 3


def strip_checks(G, areal_mass, geom=IKIYA_COLLAR):
    """Front end (h_cf, leaning forward by the neck tilt) and centre back (h_cb, Greenhill margin) of the collar."""
    cf = stand_elastica(strip_lambda(G, areal_mass, geom["h_cf"]), geom["tilt_deg"])
    lam_cb = strip_lambda(G, areal_mass, geom["h_cb"])
    return dict(G=G, areal_mass=areal_mass, cf_rot_deg=cf["rot_deg"], cf_lam=cf["lam"], cb_lam=lam_cb,
                cb_buckle_margin=GREENHILL / lam_cb, rot_margin=ROT_LIMIT_DEG / max(cf["rot_deg"], 1e-9),
                chin_N=chin_push_force(G, geom["h_cf"]),
                ok_stand=cf["rot_deg"] <= ROT_LIMIT_DEG and GREENHILL / lam_cb >= BUCKLE_FACTOR,
                ok_soft=chin_push_force(G, geom["h_cf"]) <= CHIN_PUSH["limit_N"])


def laminate_G(G_layer, n=2, bonded=True):
    """n equal layers: fully bonded (glued, no slip) acts as one sheet n times as thick, n^3 G; stitched only at the
    edges the layers slide and add, n G. Areal mass is n times either way, so an UNBONDED second layer gives no
    gain against self-weight (lambda unchanged)."""
    return G_layer * (n ** 3 if bonded else n)


# ----------------------------------------------------------------------------------------------- 3D collar
def collar_mesh(h=0.0075, geom=IKIYA_COLLAR):
    """Flat collar pattern (rest uv, x along the neck seam from CF to CF, y up from the seam) and its isometric wrap
    round the neck cylinder, axis tilted forward by tilt_deg (front ends lower). Returns uv, tris, X0, seam, top, ends."""
    nl, R = geom["neck_len"], geom["neck_radius"]
    nx = int(round(nl / h))
    ny = int(round(geom["h_cb"] / h))
    a = np.linspace(-1.0, 1.0, nx + 1)
    rows = []
    for j in range(ny + 1):
        f = j / ny
        bot = -geom["neck_rise"] * a ** 2                       # the neck edge drops 12 mm at the front ends
        top = bot + geom["h_cb"] * (1 - 0.25 * a ** 2)  # height 70 mm at CB -> 52.5 mm at the ends
        rows.append(np.c_[a * nl / 2, bot + f * (top - bot)])
    uv = np.vstack(rows)
    idx = np.arange(len(uv)).reshape(ny + 1, nx + 1)
    tris = []
    for j in range(ny):
        for i in range(nx):
            p, q, r, s = idx[j, i], idx[j, i + 1], idx[j + 1, i + 1], idx[j + 1, i]
            tris += [(p, q, r), (p, r, s)] if (i + j) % 2 == 0 else [(p, q, s), (q, r, s)]
    tris = np.array(tris, int)
    phi = uv[:, 0] / R  # angle round the neck from centre back... CB at x = 0
    X = np.c_[R * np.sin(phi), -R * np.cos(phi), uv[:, 1]]   # -y = back of the neck at CB; ends at the front (+y)
    t = math.radians(geom["tilt_deg"])  # tilt the neck axis forward: rotate about x so the top goes toward +y
    Rx = np.array([[1, 0, 0], [0, math.cos(t), math.sin(t)], [0, -math.sin(t), math.cos(t)]])
    X = X @ Rx.T
    return uv, tris, X, idx[0], idx[-1], (idx[:, 0], idx[:, -1])


def collar_3d(G, areal_mass, h=0.01, dt=1.0 / 960, iters=20, t_end=1.5, damp=0.95, tol=1e-6, geom=IKIYA_COLLAR,
              g=fc.G_STD, scale=fc.CLOTH_Q_SCALE, device="cpu"):
    """Settle the collar in sim_xpbd.Cloth with bending='quadratic', G_in = scale * G (the main-sim calibration,
    validated on strips at these h, dt, iters), gravity g. The pattern is cut flat, so wrapping it round the neck
    stores bending energy: the ends spring outward (more for stiffer leather) as well as sagging under gravity. Run
    with g = 0 to separate the two. Returns the largest sink of the top edge [mm], the larger outward rotation of the
    two front ends over the wrapped start [deg], run info."""
    from .sim_xpbd import Cloth
    uv, tris, X0, seam, top, ends = collar_mesh(h, geom)
    bV = np.array([[0.0, 0.0, -50.0], [1.0, 0.0, -50.0], [0.0, 1.0, -50.0]])
    cl = Cloth(X0, uv, tris, np.zeros(len(uv), int), np.zeros((0, 2), int), bV, np.array([[0, 1, 2]]),
               density=areal_mass, device=device, log=lambda *a, **k: None, bending="quadratic", G=G * scale)
    cl.pin(seam)
    prev, calm, k = None, 0, 0
    for k in range(int(round(t_end / dt))):
        cl.step(dt, iters=iters, g=-g, damp=damp, stretch_alpha=1e-9, compress_alpha=1e-9, self_r=0.0,
                thick=0.0, mu=0.0, pair_collide=False)
        if k % 20 == 19:
            z = cl.positions()[top, 2].copy()
            calm = calm + 1 if prev is not None and np.abs(z - prev).max() < tol else 0
            if calm >= 3:
                break
            prev = z
    X = cl.positions()
    sink = float((X0[top, 2] - X[top, 2]).max() * 1000)

    def ang(P, e):
        d = P[e[-1]] - P[e[0]]
        return math.degrees(math.atan2(math.hypot(d[0], d[1]), d[2]))
    rot = [ang(X, e) - ang(X0, e) for e in ends]
    return dict(G=G, G_in=G * scale, areal_mass=areal_mass, g=g, top_sink_mm=sink, end_rot_deg=max(rot), steps=k + 1, n=len(uv),
                stretch_max=float(cl.metrics()["stretch_max"]))


def study(thicknesses=(1.0, 1.3, 1.5, 2.0), masses=fc.COWHIDE_AREAL_MASS_BAND, geom=IKIYA_COLLAR, run_3d=True,
          t3d=(1.3,), fix_3d=(), log=print):
    """Strip checks at G_lo / G_mid / G_hi for each thickness and areal mass; the G a collar needs; the 3D collar at
    the band corners for the thicknesses in t3d; the bonded double layer as the fix where the single layer fails."""
    out = dict(geometry=geom, criteria=dict(rot_limit_deg=ROT_LIMIT_DEG, buckle_factor=BUCKLE_FACTOR,
                                            top_drop_limit_mm=TOP_DROP_LIMIT_MM,
                                            flare_limit_deg=FLARE_LIMIT_DEG, chin_push=CHIN_PUSH), rows=[], fix=[],
               three_d=[])
    m_hi = max(masses)
    need = G_needed(m_hi, geom["h_cf"], geom["tilt_deg"])
    need_cb = m_hi * fc.G_STD * geom["h_cb"] ** 3 / (GREENHILL / BUCKLE_FACTOR)
    out["G_needed"] = dict(cf_rot=need, cb_buckle=need_cb, governing=max(need, need_cb), areal_mass=m_hi)
    for t in thicknesses:
        b = fc.cowhide_G_band(t)
        for which in ("G_lo", "G_mid", "G_hi"):
            for m in masses:
                r = strip_checks(b[which], m, geom)
                r.update(t_mm=t, which=which)
                out["rows"].append(r)
                log("strip", t=t, which=which, m=m, rot=round(r["cf_rot_deg"], 2), cb_margin=round(r["cb_buckle_margin"], 2),
                    chin=round(r["chin_N"], 3))
        lo = b["G_lo"]
        out.setdefault("single_layer_G_lo_over_needed", {})[str(t)] = lo / out["G_needed"]["governing"]
        for bonded in (True, False):  # reported for every thickness; it is the fix where G_lo < needed
            Gf_lo = laminate_G(lo, 2, bonded)
            Gf_hi = laminate_G(b["G_hi"], 2, bonded)
            rl = strip_checks(Gf_lo, 2 * m_hi, geom)
            rh = strip_checks(Gf_hi, 2 * min(masses), geom)
            out["fix"].append(dict(t_mm=t, layers=2, bonded=bonded, G_lo=Gf_lo, G_hi=Gf_hi,
                                   cf_rot_deg_at_lo=rl["cf_rot_deg"], cb_margin_at_lo=rl["cb_buckle_margin"],
                                   ok_stand_at_lo=rl["ok_stand"], chin_N_at_hi=rh["chin_N"], ok_soft_at_hi=rh["ok_soft"]))
    if run_3d:
        cases = []
        for t in t3d:
            b = fc.cowhide_G_band(t)
            cases += [(t, 1, which, b[which], m, fc.G_STD) for which in ("G_lo", "G_hi") for m in masses]
            cases.append((t, 1, "G_hi", b["G_hi"], min(masses), 0.0))  # spring-back alone
        for t in fix_3d:  # bonded double layer: softest with the heaviest mass, stiffest with the lightest
            b = fc.cowhide_G_band(t)
            cases += [(t, 2, "G_lo", laminate_G(b["G_lo"]), 2 * max(masses), fc.G_STD),
                      (t, 2, "G_hi", laminate_G(b["G_hi"]), 2 * min(masses), fc.G_STD),
                      (t, 2, "G_hi", laminate_G(b["G_hi"]), 2 * min(masses), 0.0)]
        for t, layers, which, G, m, g in cases:
            r = collar_3d(G, m, geom=geom, g=g)
            r.update(t_mm=t, layers=layers, which=which,
                     ok=r["top_sink_mm"] <= TOP_DROP_LIMIT_MM and r["end_rot_deg"] <= FLARE_LIMIT_DEG)
            out["three_d"].append(r)
            log("3d", t=t, layers=layers, which=which, m=m, g=g, sink=round(r["top_sink_mm"], 2),
                rot=round(r["end_rot_deg"], 2))
    return out


def main(argv=None):
    """python -m phlasma.garment.collar_stand --out examples/cad/ikiya/reports/collar_band.json (about 80 s on CPU)"""
    import argparse
    import json
    import time
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="examples/cad/ikiya/reports/collar_band.json")
    a = ap.parse_args(argv)
    t0 = time.time()
    out = study(t3d=(1.0, 1.3, 2.0), fix_3d=(1.0, 1.3), log=lambda *x, **k: print(*x, k))
    out["band"] = {str(t): fc.cowhide_G_band(t) for t in (1.0, 1.3, 1.5, 2.0)}
    out["k"] = fc.leather_bending_factor()
    out["seconds"] = round(time.time() - t0, 1)
    out["label"] = "simulation only, nothing built or measured"
    with open(a.out, "w") as fh:
        json.dump(out, fh, indent=1, default=float)


if __name__ == "__main__":
    main()
