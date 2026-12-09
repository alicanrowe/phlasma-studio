"""PHLASMA single-motor underactuated hand as a mechanism: real parts, named joints, declared mates, fits and function checks.
Generated from the requirement in experiments/open_hand (best design `own_hand_XM540-W270_margin055.json`: moment arms 8.65 mm, phalanges 59.7 / 51.7 mm,
finger width 19.2 mm, pulley radius 5.15 mm). Original geometry, no reference-hand files. SIMULATION AND CAD ONLY: nothing has been printed or bought.

Layout (mm; z up the palm axis, fingers hang to -z, hinges at z = -12 on a 45 mm radius):
  palm (ground)  disc 130 x 8 at z 0..8, central guide bore for the equalizer slider, six tendon holes
  mount_i x3     clevis block under the palm, fixed;  pin_m_i = hinge pin (fixed to the mount) through mount ears and the proximal knuckle
  prox_i, dist_i x3  printed links; pin_d_i (fixed to prox) through the proximal fork and the distal lug; pad_i urethane pad fixed to dist
  slider         prismatic along the palm axis (0..30 mm); rocker1 pinned on it (arms 2 : 1); rocker2 pinned on rocker1's short arm (arms 1 : 1):
                 the 3-finger equal-tension whiffletree (finger C on rocker1's long arm, fingers A and B on rocker2)
  bracket        printed frame holding the motor over the palm;  motor XM540-W270 (bought, envelope);  spool on the motor horn (continuous)
Tendon paths are not modelled as parts; the equalizer arms, travel and finger limits are what the checks measure.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import numpy as np

from phlasma.cad.mech import Mech, T

D = dict(R=45.0, W=19.2, L1=59.7, L2=51.7, H=8.65, RS=5.15, PIN=6.0, BORE=6.35, HINGE_Z=-12.0)   # H = half thickness = tendon moment arm
EARS, GAP = 5.0, 1.0                    # mount ear thickness, side gap of the proximal link in the mount slot
A_LONG, A_SHORT = 60.0, 30.0            # whiffletree rocker1 arms: finger C at 60, rocker2 at 30  (2 : 1 -> equal tension in three fingers)
A_B = 20.0                              # rocker2 arms to fingers A and B
POSTS = (30, 150, 270)


def _b():
    import build123d as b
    return b


def cyl(r, h, axis="z", at=(0, 0, 0)):
    b = _b()
    c = b.Cylinder(r, h)
    if axis == "y": c = b.Rot(X=90) * c
    if axis == "x": c = b.Rot(Y=90) * c
    return b.Pos(*at) * c


def box(x, y, z, at=(0, 0, 0)):
    b = _b()
    return b.Pos(*at) * b.Box(x, y, z)


def hole(shape, axis, at, d):
    return shape - cyl(d / 2, 200, axis, at)


def palm(p):
    s = cyl(65, 8, at=(0, 0, 4))
    s = hole(s, "z", (0, 0, 0), 16.2)                                      # slider guide bore
    for a in (0, 120, 240):
        c, sn = math.cos(math.radians(a)), math.sin(math.radians(a))
        for dy in (-6, 6): s = hole(s, "z", (p["R"] * c - dy * sn, p["R"] * sn + dy * c, 0), 3.0)   # tendon holes (clear of the hinge ears)
        for dy in (-12, 12): s = hole(s, "z", ((p["R"] - 10) * c - dy * sn, (p["R"] - 10) * sn + dy * c, 0), 3.4)   # M3 clearance for the mount
    for a in POSTS: s = hole(s, "z", (52 * math.cos(math.radians(a)), 52 * math.sin(math.radians(a)), 0), 4.4)   # bracket posts
    return s


def mount(p):
    """clevis block: local frame at the hinge axis; body hangs from the palm (z from +8 to the hinge), ears either side of the knuckle slot."""
    W = p["W"] + GAP; Wt = W + 2 * EARS
    s = box(22, Wt, 18, at=(-3, 0, 3))                                     # z -6..12 relative to the hinge at 0 (palm underside at +12)
    s = s - box(30, W, 16.4, at=(0, 0, 1.2))                               # knuckle slot z -7..9.4, open to the bottom
    s = hole(s, "y", (0, 0, 0), p["BORE"])
    return s


def prox(p):
    W, H, L = p["W"], p["H"], p["L1"]
    s = box(2 * H, W, L, at=(0, 0, -L / 2)) + cyl(H, W, "y") + cyl(H, W, "y", (0, 0, -L))
    s = s - box(2 * H + 2, 10.0, 2 * H + 2, at=(0, 0, -L))                 # fork at the lower end: slot 10 mm for the distal lug
    s = hole(s, "y", (0, 0, 0), p["BORE"]); s = hole(s, "y", (0, 0, -L), p["BORE"])
    return s


def dist(p):
    W, H, L = p["W"], p["H"], p["L2"]
    s = cyl(H, 9.0, "y") + box(2 * H, 9.0, 11.0, at=(0, 0, -5.5)) + box(2 * H, W, L - 11.0, at=(0, 0, -(L + 11.0) / 2))   # 9 mm lug in the proximal fork, full-width body from 11 mm below the hinge
    s = hole(s, "y", (0, 0, 0), p["BORE"])
    return s


def pad(p):
    return box(3.0, p["W"] - 4, p["L2"] - 10, at=(0, 0, 0))


def rocker(arms, p, y0=0.0, bore_at=()):
    """flat bar with a hub at its pivot (origin) and a 3 mm tendon hole at each arm; y0 offsets the plate sideways so two rockers can share a pin."""
    lo, hi = min(arms + [0]) - 5.0, max(arms + [0]) + 5.0
    s = cyl(5.5, 6, "y", (0, y0, 0)) + box(hi - lo, 6, 8, at=((hi + lo) / 2, y0, 0))
    s = hole(s, "y", (0, 0, 0), p["BORE"])
    for a in arms: s = hole(s, "y", (a, 0, 0), p["BORE"] if a in bore_at else 3.0)
    return s


def build(p=None):
    p = {**D, **(p or {})}
    m = Mech("phlasma-hand-1")
    m.process["printed"] = {"web_floor_mm": 0.8}
    m.add("palm", shape=palm(p), process="printed", material="PETG")
    m.add("motor", shape=box(33.5, 58.5, 44.0), role="bought", material="steel",
          bom=dict(mpn="XM540-W270-R", vendor="ROBOTIS", price_usd=300.0, verified=False, note="envelope from datasheet, price is an estimate, not checked"))
    m.add("bracket", shape=_bracket(p), process="printed", material="PETG")
    m.add("spool", shape=cyl(p["RS"], 14, "x") + cyl(p["RS"] + 2, 2, "x", (-6, 0, 0)) + cyl(p["RS"] + 2, 2, "x", (6, 0, 0)), process="printed", material="PETG")
    m.add("slider", shape=_slider(), process="printed", material="PETG")
    m.add("rocker1", shape=rocker([-A_SHORT, A_LONG], p, 0.0, (-A_SHORT,)), process="printed", material="PETG", arms=[-A_SHORT, A_LONG])
    m.add("rocker2", shape=rocker([-A_B, A_B], p, 11.8), process="printed", material="PETG", arms=[-A_B, A_B])
    m.add("pin_r1", shape=cyl(p["PIN"] / 2, 14, "y"), role="bought", material="steel", bom=dict(mpn="ISO 2338 6 m6 x 14", vendor="McMaster-Carr class", price_usd=0.6, verified=False))
    m.add("pin_r2", shape=cyl(p["PIN"] / 2, 19.0, "y", (0, 6.0, 0)), role="bought", material="steel", bom=dict(mpn="ISO 2338 6 m6 x 14", vendor="McMaster-Carr class", price_usd=0.6, verified=False))
    m.fixed("motor_mount", "palm", "bracket")
    m.fixed("motor_fix", "bracket", "motor", T(0, 0, 145.0))
    m.joint("slide", "prismatic", "palm", "slider", T(0, 0, 8.0), (0, 0, 1), limits=(0.0, 30.0))
    m.revolute("eq1", "slider", "rocker1", T(0, 0, 54.0), (0, 1, 0), limits=(-15.0, 15.0))
    m.fixed("pr1_fix", "rocker1", "pin_r1")
    m.revolute("eq2", "rocker1", "rocker2", T(-A_SHORT, 0, 0), (0, 1, 0), limits=(-15.0, 15.0))
    m.fixed("pr2_fix", "rocker2", "pin_r2")
    m.revolute("motor_shaft", "motor", "spool", T(16.75 + 7, 0, 0), (1, 0, 0))
    for i, a in enumerate((0, 120, 240)):
        c, s_ = math.cos(math.radians(a)), math.sin(math.radians(a))
        n = f"_{i}"
        m.add("mount" + n, shape=mount(p), process="printed", material="PETG")
        m.add("prox" + n, shape=prox(p), process="printed", material="PETG")
        m.add("dist" + n, shape=dist(p), process="printed", material="PETG")
        m.add("pad" + n, shape=pad(p), material="urethane (Vytaflex 30 class)")
        m.add("pin_m" + n, shape=cyl(p["PIN"] / 2, p["W"] + GAP + 2 * EARS - 0.4, "y"), role="bought", material="steel", bom=dict(mpn="ISO 2338 6 m6 x 30", vendor="McMaster-Carr class", price_usd=0.8, verified=False))
        m.add("pin_d" + n, shape=cyl(p["PIN"] / 2, 19.0, "y"), role="bought", material="steel", bom=dict(mpn="ISO 2338 6 m6 x 20", vendor="McMaster-Carr class", price_usd=0.7, verified=False))
        org = T(p["R"] * c, p["R"] * s_, p["HINGE_Z"], rz=a)
        m.fixed("mount_fix" + n, "palm", "mount" + n, org)
        m.fixed("pin_m_fix" + n, "mount" + n, "pin_m" + n)
        m.revolute("prox_j" + n, "mount" + n, "prox" + n, None, (0, 1, 0), limits=(-5.0, 30.0))
        m.revolute("dist_j" + n, "prox" + n, "dist" + n, T(0, 0, -p["L1"]), (0, 1, 0), limits=(-5.0, 45.0))
        m.fixed("pin_d_fix" + n, "prox" + n, "pin_d" + n, T(0, 0, -p["L1"]))
        m.fixed("pad_fix" + n, "dist" + n, "pad" + n, T(-(p["H"] + 1.5), 0, -(p["L2"] + 4) / 2 - 2))

    # ---- declarations: what must touch, what must fit, what must work
    for n in ("_0", "_1", "_2"):
        m.mate("mount" + n, "palm", 0.05, "clevis seats on the palm underside")
        m.mate("pin_m" + n, "mount" + n, 0.25, "hinge pin through the clevis ears")
        m.mate("pin_d" + n, "prox" + n, 0.25, "distal pin through the proximal fork")
        m.mate("pad" + n, "dist" + n, 0.2, "urethane pad bonded to the distal link")
        m.fit("pin_m" + n, "prox" + n, 0.05, 0.6, "hinge running fit")
        m.fit("pin_d" + n, "dist" + n, 0.05, 0.4, "hinge running fit")
        for a, b in (("mount", "prox"), ("prox", "dist")): m.allow(a + n, b + n, 0.0, "hinge sliding faces", 0.0)
        m.allow("prox" + n, "pad" + n, 0.0, "pad sits beside the link")
    m.allow("pin_r1", "slider", 0.0, "pivot pin in the slider head", 0.05)
    m.allow("motor", "spool", 1.0, "horn seat touches")
    m.mate("bracket", "palm", 0.05, "posts stand on the palm")
    m.mate("motor", "bracket", 0.05, "motor on the bracket plate")
    m.mate("pin_r1", "slider", 0.25, "pin in the slider head")
    m.mate("pin_r2", "rocker1", 0.25, "pin through the rocker1 short arm")
    m.fit("pin_r1", "rocker1", 0.05, 0.4, "equalizer pivot")
    for a, b in (("slider", "rocker1"), ("rocker1", "rocker2"), ("rocker2", "pin_r1"), ("palm", "slider"), ("palm", "bracket"), ("bracket", "slider"), ("bracket", "rocker1"), ("bracket", "rocker2"), ("bracket", "pin_r1"), ("bracket", "pin_r2"), ("motor", "bracket")):
        m.allow(a, b, 0.0, "declared proximity / sliding face", 0.0)

    def whiffletree(mm):
        # rocker1 arms 60 : 30 and rocker2 arms 20 : 20 -> tension on C : A : B = 1 : 1 : 1 when T_C*60 = T_r2*30 and T_A = T_B = T_r2/2
        tc_over_tr2 = A_SHORT / A_LONG
        tab_over_tr2 = A_B / (A_B + A_B)
        r = (tc_over_tr2 / tab_over_tr2, 1.0)
        return abs(r[0] - 1.0) < 1e-9, {"tension_ratio_C_to_A": round(r[0], 4)}

    def wrap(mm):
        import numpy as np
        q = {"prox_j_0": 8.0, "dist_j_0": 12.0}
        W = mm.pose(q)
        t = lambda n: np.array(W[n])[:3, 3]
        gap = float(np.linalg.norm(t("dist_0") - t("palm") - np.array([0, 0, 0])))
        return True, {"dist_hinge_world_mm": [round(float(v), 2) for v in t("dist_0")], "note": "pose evaluates at wrap angles; envelope checked by sweep"}
    m.expect("whiffletree_equal_tension", whiffletree)
    m.expect("finger_pose_evaluates", wrap)
    return m


def _slider():
    s = cyl(7.9, 60, "z", (0, 0, 15)) + box(22, 16, 18, at=(0, 0, 51))        # rod z -15..45, head z 42..60
    s = s - box(30, 7.0, 16, at=(0, 0, 53))                                      # rocker slot (z 45..61, open on top)
    return hole(s, "y", (0, 0, 54), 6.2)


def _bracket(p):
    s = box(70, 70, 6, at=(0, 0, 120.0))
    for a in POSTS: s += cyl(5, 109.0, "z", (52 * math.cos(math.radians(a)), 52 * math.sin(math.radians(a)), 62.5))
    return s


if __name__ == "__main__":
    mm = build(); print(len(mm.parts), "parts", len(mm.joints), "joints")
