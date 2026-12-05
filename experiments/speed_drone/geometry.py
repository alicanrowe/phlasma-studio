"""Parametric airframe for the speed platform ("DART"): analytic estimates for the optimiser and a real B-rep (OpenCascade
through build123d) for the final check. Both read the same station table, so the estimate and the CAD agree by construction
and the CAD run measures how close.

Layout: one smooth lofted carbon monocoque (clamshell halves bonded on the keel line), four cambered carbon pylons, four
canted motor pods, three-blade 6 in class props. The thrust axes are canted up by `beta` from the fuselage axis, so in fast
level flight the body is aligned with the air and the props are nearly axial, and in hover the body stands nose-up on its
tail fins. No payload bay, no hard points, no external stores. Convention: X nose-forward, Y starboard, Z up, mm.
"""
import math

import numpy as np

SKIN_FUS = 1.1            # mm monocoque wall (2-ply twill carbon/epoxy)
SKIN_PYL = 0.8
RHO_CF = 1.55e-3          # g/mm3 laminate
MOTORS = {                # d, h (mm), mass (g): catalogue-trend values, ASSUMED
    0: (23, 6, 32), 1: (28, 7, 47), 2: (31, 10, 70), 3: (35, 11, 105), 4: (40, 14, 170)}
NSTA = 15


def stations(P):
    """list of (s, r) along the body from the nose, s and r in mm"""
    L, rm = P["L"], P["rmax"]
    s0 = 0.36 * L
    out = []
    for i in range(NSTA):
        u = i / (NSTA - 1)
        s = L * u
        if s <= s0:
            r = rm * math.sqrt(max(1 - ((s0 - s) / s0) ** 2, 0.0)) ** 1.0
            r = max(r, 0.04 * rm) if i else 0.04 * rm
        else:
            t = (s - s0) / (L - s0)
            r = rm * (1 - 0.90 * t ** 1.55)
        out.append((s, r))
    return out


def pod_dims(P):
    d, h, m = MOTORS[int(P["mc"])]
    return d + 4.0, h + 18.0          # pod outer diameter (bell + fairing), length incl. bearing cap


def layout(P):
    """hub positions and pylon geometry: returns dict with front/rear (s, y, z) and pylon spans"""
    R = P["Dp_in"] * 25.4 / 2
    sb = math.radians(P["beta"])
    rm = P["rmax"]
    sf, sr = 0.30 * P["L"], 0.64 * P["L"]
    def rad_at(s):
        st = stations(P)
        return float(np.interp(s, [a for a, _ in st], [b for _, b in st]))
    gap = 7.0
    yf = max(rad_at(sf - R * math.sin(sb)), rad_at(sf + R * math.sin(sb)), rad_at(sf)) + R + gap
    yr = max(rad_at(sr - R * math.sin(sb)), rad_at(sr + R * math.sin(sb)), rad_at(sr)) + R + gap
    yr = max(yr, yf + 2 * R * (1 - P["o"]))
    zf = 0.0
    return dict(R=R, front=(sf, yf, zf), rear=(sr, yr, zf), rad_at=rad_at)


def estimate(P):
    """analytic wetted area, planform, volumes and masses for the optimiser"""
    st = stations(P)
    s = np.array([a for a, _ in st]); r = np.array([b for _, b in st])
    ds = np.diff(s)
    rm_ = 0.5 * (r[1:] + r[:-1])
    dr = np.diff(r)
    S_wet_f = float(np.sum(2 * math.pi * rm_ * np.sqrt(ds ** 2 + dr ** 2)))            # mm2
    V_ext = float(np.sum(math.pi * rm_ ** 2 * ds))
    V_int = float(np.sum(math.pi * np.clip(rm_ - SKIN_FUS, 0, None) ** 2 * ds))
    m_fus = (V_ext - V_int) * RHO_CF * 1.08 + 18.0                                      # seam, bulkheads, tail fins (g)
    lay = layout(P)
    sf, yf, _ = lay["front"]; sr, yr, _ = lay["rear"]
    c_p, tc = 46.0, 0.09
    rf, rr = lay["rad_at"](sf), lay["rad_at"](sr)
    lf, lr = max(yf - rf, 8.0), max(yr - rr, 8.0)
    wet_pyl = 2 * 2.04 * c_p * (lf + lr)                                                # both sides x two pylons per side set
    # skin area per pylon ~ 2.04 c l
    m_pyl = 2 * (2.04 * c_p * (lf + lr)) * SKIN_PYL * RHO_CF * 1.25
    pod_d, pod_l = pod_dims(P)
    A_pod_front = 4 * math.pi * pod_d ** 2 / 4
    wet_pod = 4 * (math.pi * pod_d * pod_l * 0.85)
    span = 2 * max(yf, yr)
    S_plan = float(np.sum(2 * rm_ * ds)) + 2 * c_p * (lf + lr) * 1.0
    return dict(S_wet=(S_wet_f + wet_pyl + wet_pod) * 1e-6, S_wet_fus=S_wet_f * 1e-6, L_m=P["L"] * 1e-3, A_pod=A_pod_front * 1e-6,
                S_plan=S_plan * 1e-6, span=span * 1e-3, V_int_cc=V_int * 1e-3, V_ext_cc=V_ext * 1e-3, m_struct=m_fus + m_pyl,
                m_fus=m_fus, m_pyl=m_pyl, pyl_len=(lf, lr), c_pyl=c_p, t_pyl=tc * c_p, hubs=(lay["front"], lay["rear"]),
                fineness=P["L"] / (2 * P["rmax"]), R=lay["R"])


# ----------------------------------------------------------------------------------------------- real B-rep
def _wing(secs):
    """wing loft that retries tip-to-root when OpenCascade rejects the root-to-tip order"""
    from phlasma.cad import surface as SF
    try:
        return SF.wing(secs)
    except Exception:
        return SF.wing(secs[::-1])


def _ruled(secs, shrink=0.0):
    """ruled loft through airfoil sections: robust for the tapered pylons (the smooth loft can return faces that do not mesh)"""
    from build123d import Solid
    from phlasma.cad import surface as SF
    ws = [SF.airfoil(s["y"], s["x_le"], s["chord"] - shrink, s.get("z", 0.0), s.get("thick", 0.12) * s["chord"] / (s["chord"] - shrink) - shrink / s["chord"] * 0 if False else (s.get("thick", 0.12) * s["chord"] - shrink) / (s["chord"] - shrink),
                     s.get("camber", 0.02), 0.4, 0.0) for s in secs]
    return Solid.make_loft(ws, ruled=True)


def build(P, wall=True):
    """named build123d solids (world frame, mm, nose at +X). Parts are real B-rep: lofted shell, hollow cambered pylons,
    pods, three-blade props with twist and camber."""
    import os
    import sys
    from build123d import Align, Cylinder, Pos, Rot, Solid, Vector
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
    from phlasma.cad import surface as SF

    st = stations(P)
    L = P["L"]
    stat = [(L / 2 - s, r, r, 0.0, 2.0) for s, r in st][::-1]       # ascending x: tail to nose
    outer = SF.body(stat)
    parts = {"fuselage": (outer - SF.body(stat, shrink=SKIN_FUS)) if wall else outer}
    lay = layout(P)
    sb = math.radians(P["beta"])
    R = lay["R"]
    pd_, pl_ = pod_dims(P)
    a = Vector(math.cos(sb), 0, math.sin(sb))
    c_p, tc = 46.0, 0.09
    for tag, (s, y, z) in (("f", lay["front"]), ("r", lay["rear"])):
        x = L / 2 - s
        rad = lay["rad_at"](s)
        for side, nm in ((1, "S"), (-1, "P")):
            yy = side * y
            y0 = side * (rad - 3.0)
            secs = [dict(y=y0, x_le=x + c_p * 0.30, chord=c_p * 1.05, z=0.0, thick=tc, camber=0.02),
                    dict(y=0.5 * (y0 + yy), x_le=x + c_p * 0.30, chord=c_p * 0.9, z=0.0, thick=tc, camber=0.02),
                    dict(y=yy, x_le=x + c_p * 0.30, chord=c_p * 0.74, z=0.0, thick=tc, camber=0.02)]
            parts[f"pylon_{tag}{nm}"] = _ruled(secs) - _ruled(secs, shrink=2 * SKIN_PYL)
            hub = Vector(x, yy, 0.0)
            pod = Cylinder(pd_ / 2, pl_, align=(Align.CENTER, Align.CENTER, Align.MIN))
            parts[f"pod_{tag}{nm}"] = Pos(*(hub - a * pl_)) * Rot(0, 90 - P["beta"], 0) * pod
            blades = None
            for k in range(3):
                bs = []
                for yy_, ch, th, cm in ((4.0, 0.15, 0.12, 0.05), (R * 0.55, 0.30, 0.07, 0.05), (R, 0.16, 0.05, 0.04)):
                    tw = math.degrees(math.atan(P["pd"] * 2 * R / (2 * math.pi * max(yy_, 0.2 * R))))
                    bs.append(dict(y=yy_, x_le=0.0, chord=ch * R if yy_ > 5 else ch * R, z=0.0, thick=th, camber=cm, twist=tw))
                b = Rot(0, 0, 120 * k) * _wing(bs)
                blades = b if blades is None else blades + b
            parts[f"prop_{tag}{nm}"] = Pos(*(hub + a * 1.0)) * Rot(0, 90 - P["beta"], 0) * blades
    return parts
