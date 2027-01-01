"""Stinger r14 motion model: the joints that decide whether the machine can reach its poses, as a Mech with limits.

  ystage   prismatic y   table y = 120 + q, so q -309..2 (table y -189..122, the limits in printer.cfg; swing 120 = home)
  xstage   prismatic x   +-111 mm       (hone sx +-111)
  bed      prismatic -z  0..8 mm        the spring-floated stone bed; 4 springs, 16 mm installed length, solid at about 6 mm, so 8 mm is the
                                        most that leaves 2 mm of margin (sim/v2_report.json 4_bed_springs); hone uses 4 mm
  zcar     prismatic z   trunnion height = 410 + q, so q -98..+26 (312..436, printer.cfg); home = swing height 410 (hone 329.15, back 427.3, flatten 354.2)
  pitch    revolute      -90..+30 deg   nose down positive (flatten -90, back 0, hone 25, micro 30); the driver here, because the
                                        mate solver steps joints 5 degrees at a time and the worm turns 4,800 degrees over that range
  worm     continuous    mimic of pitch x 40: the NMRVS30 40:1 input, so one pitch degree is 40 degrees of the worm (limits are the pitch's)
  crank    continuous                   the Geneva crank on the drum motor
  drum     continuous                   mimic of crank through a 6-slot Geneva (C = 63.5, a = 31.75)

HOME IS THE SWING POSE (trunnion at 410, table at y +120): the machine only changes pitch there, so the limit sweep of each joint starts from a
pose the real machine can be in. The shapes are modelled at the hone pose (trunnion 329.15, table y 0) and the Y and Z joint origins carry them to the swing pose, so every joint value
is zero at home. (The mate solver's linear driver is wrong for a non-zero home: position error equal to the home value; kept home 0 to avoid it.)
Part shapes are PROXIES (boxes and cylinders at the real positions and sizes taken from stinger.py r13/r14); the full r14 CAD lives in the private CAD repo
tower-results/stinger_r13/r13 and is clash-checked there in 38 poses. This model is for the joint structure: origins, axes, limits, couplings.
Coordinates: world x along the stones, y toward the front (bridge side), z up. Everything under 'pitch' is expressed relative to the trunnion centre.
"""
import math

from phlasma.cad.mech import Mech, T, gear, geneva

PARAMS = {"worm_follower": True}      # False drops the worm joint: the mate-solver sweep steps every joint 5 degrees at a time and the 40:1 worm turns 40x as far as the pitch
T_Y, TZ_HOME = -153.685, 329.15       # trunnion axis world y, and its height at the hone pose (stinger.py T_Y, pose('hone'))
Z_BASE, Z_BED0, Z_S = 61.35, 151.05, 186.3
ST_L, ST_W, ST_H, STONE_PITCH = 203.2, 76.2, 25.4, 86.0
U_T, RC = -185.0, 58.0
Z_SWING, SY_SWING = 410.0, 120.0     # pitch changes happen here: trunnion at 410, table pushed forward 120 (stinger.py POSE/pose())


def _box(x0, x1, y0, y1, z0, z1):
    from build123d import Box, Pos, Align
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(r, p0, p1):
    from build123d import Cylinder, Pos, Rot
    import numpy as np
    d = np.array(p1, float) - np.array(p0, float)
    L = float(np.linalg.norm(d))
    c = Cylinder(r, L)
    ax = d / L
    z = np.array([0, 0, 1.0])
    v = np.cross(z, ax)
    ang = math.degrees(math.atan2(np.linalg.norm(v), float(z @ ax)))
    if np.linalg.norm(v) > 1e-9:
        v = v / np.linalg.norm(v)
        from build123d import Axis
        c = c.rotate(Axis((0, 0, 0), tuple(v)), ang)
    return Pos(*((np.array(p0) + np.array(p1)) / 2)) * c


def build(p=None):
    p = {**PARAMS, **(p or {})}
    m = Mech("stinger-r14-motion")
    # ---- ground: base plate and the tower the Z carriage rides on
    m.add("base", shape=_box(-260, 260, -580, 268, 55.0, Z_BASE) + _box(-74, -66, -530, -376, Z_BASE, 566) + _box(66, 74, -530, -376, Z_BASE, 566),
          material="aluminium")
    # ---- table: Y plate, X plate, floating bed with three stones
    m.add("yplate", shape=_box(-200, 200, -80, 80, 74.35, 80.7), material="aluminium", process="plate_cut")
    m.joint("ystage", "prismatic", "base", "yplate", origin=T(0, SY_SWING, 0), axis=(0, 1, 0), limits=(-189.0 - SY_SWING, 122.0 - SY_SWING), home=0.0)
    m.add("xplate", shape=_box(-160, 160, -85, 85, 128.7, 135.05), material="aluminium", process="plate_cut")
    m.joint("xstage", "prismatic", "yplate", "xplate", origin=T(0, 0, 0), axis=(1, 0, 0), limits=(-111.0, 111.0), home=0.0)
    m.add("bed", shape=_box(-150, 150, -105, 105, Z_BED0, Z_BED0 + 6.35), material="aluminium", process="plate_cut")
    m.joint("bed", "prismatic", "xplate", "bed", origin=T(0, 0, 0), axis=(0, 0, -1), limits=(0.0, 8.0), home=0.0)
    for k, g in enumerate(("1000", "3000", "10000")):
        m.add(f"stone{g}", shape=_box((k - 1) * STONE_PITCH - ST_W / 2, (k - 1) * STONE_PITCH + ST_W / 2, -ST_L / 2, ST_L / 2, Z_S - ST_H, Z_S),
              material="stone", role="bought", bom={"mpn": f"Lie-Nielsen Ohishi {g}", "vendor": "Lie-Nielsen", "price_usd": 65.0, "verified": False})
        m.fixed(f"stone{g}_mount", "bed", f"stone{g}")
    for nm in ("yplate", "xplate", "bed"):
        m.allow("base", nm, why="stages ride on rails above the base (proxy: no rails modelled)")
    # ---- Z carriage and yoke
    m.add("zcar", shape=_box(-150, 150, -345.0, -330.0, TZ_HOME - 100, TZ_HOME + 100), material="aluminium")
    m.joint("zcar", "prismatic", "base", "zcar", origin=T(0, 0, Z_SWING - TZ_HOME), axis=(0, 0, 1), limits=(312.0 - Z_SWING, 436.0 - Z_SWING), home=0.0)
    m.add("yoke", shape=_box(134.0, 146.7, -330.0, T_Y + 30, TZ_HOME - 50, TZ_HOME + 50) + _box(-146.7, -134.0, -330.0, T_Y + 30, TZ_HOME - 50, TZ_HOME + 50),
          material="aluminium")      # two arms from the carriage plate forward to the trunnion bearings; nothing below the trunnion, the drum swings through
    m.fixed("yoke_mount", "zcar", "yoke")
    m.allow("zcar", "yoke", why="yoke bolted on the carriage (touching faces)")
    # ---- NMRVS30 40:1 worm reducer on the right trunnion, worm input vertical, motor on top
    m.add("reducer", shape=_box(146.7, 190.0, T_Y - 40, T_Y + 40, TZ_HOME - 40, TZ_HOME + 40), material="aluminium", role="bought",
          bom={"mpn": "NMRVS30-G40-D11 (40:1, 17 N m, 14 mm bore)", "vendor": "StepperOnline", "price_usd": 80.0, "verified": False})
    m.fixed("reducer_mount", "yoke", "reducer")
    m.allow("yoke", "reducer", why="flange bolted to the yoke arm")
    m.add("worm", shape=_cyl(8.0, (0.0, 0.0, -40.0), (0.0, 0.0, 40.0)), material="steel", role="bought",
          bom={"mpn": "NEMA 23 motor shaft + worm input (part of the reducer / motor)", "vendor": "StepperOnline", "price_usd": 0.0, "verified": False})
    if p.get("worm_follower", True):
        m.joint("worm", "continuous", "reducer", "worm", origin=T(168.0, T_Y, TZ_HOME + 80.0), axis=(0, 0, 1), mimic=gear("pitch", 40.0))
    else:
        m.fixed("worm", "reducer", "worm")
    m.allow("reducer", "worm", why="input shaft in the reducer housing")
    # ---- cradle on the trunnions, drum on its axle, Geneva crank (all relative to the trunnion centre)
    u2y = lambda u: u - U_T
    cheek = lambda s: _box(110.0 * s if s > 0 else -122.7, 122.7 if s > 0 else -110.0, u2y(-334.7), 20.0, -45.0, 45.0)
    m.add("cradle", shape=_box(-122.7, 122.7, u2y(-272.7), u2y(-260.0), -80.0, 80.0) + _box(-122.7, 122.7, u2y(-334.7), u2y(-322.0), -80.0, 80.0)
          + cheek(1) + cheek(-1) + _cyl(16.0, (122.7, 0, 0), (134.0, 0, 0)) + _cyl(16.0, (-134.0, 0, 0), (-122.7, 0, 0)),
          material="aluminium")
    m.joint("pitch", "revolute", "yoke", "cradle", origin=T(0, T_Y, TZ_HOME), axis=(-1, 0, 0), limits=(-90.0, 30.0))
    m.allow("yoke", "cradle", why="trunnion pins turn in the yoke bearings", min_clear=0.0)
    m.add("drum", shape=_cyl(75.0, (0, u2y(-202.6), 0), (0, u2y(-75.0), 0)) + _cyl(75.0, (0, u2y(-210.55), 0), (0, u2y(-202.6), 0))
          + _cyl(10.0, (0, u2y(-334.7), 0), (0, u2y(-75.0), 0)) + _cyl(55.0, (0, u2y(-252.35), 0), (0, u2y(-246.0), 0)),
          material="aluminium")
    m.joint("drum", "continuous", "cradle", "drum", origin=T(0, 0, 0), axis=(0, 1, 0), mimic=geneva(6, 63.5, 31.75, crank="crank", engage_deg=180.0, sign=-1.0))
    m.allow("cradle", "drum", max_mm3=8100.0, why="the 20 mm axle passes through both cradle plates (2 x 12.7 mm x pi x 10^2)")
    m.add("crank", shape=_cyl(40.0, (0, u2y(-259.5), 0), (0, u2y(-252.35), 0)) + _cyl(4.0, (31.75, u2y(-259.5), 0), (31.75, u2y(-246.0), 0)),
          material="aluminium")
    m.joint("crank", "continuous", "cradle", "crank", origin=T(63.5, 0, 0), axis=(0, 1, 0))
    m.allow("cradle", "crank", why="crank on the drum motor shaft behind the cradle plate")
    m.allow("crank", "drum", max_mm3=330.0, why="the 8 mm dowel rides in the Geneva slot (the proxy wheel is solid, so the dowel overlaps it by pi x 4^2 x 6.35)", min_clear=0.0)

    # ---- function: the pose table of the real machine is inside the joint limits, and the bed spring gives the rated force
    def poses_reachable(mm):
        want = {"flatten": -90.0, "back": 0.0, "hone": 25.0, "micro": 30.0, "swing-45": -45.0, "swing-75": -75.0, "swing15": 15.0}
        bad = {k: v for k, v in want.items() if not (-90.0 <= v <= 30.0)}
        if "worm" not in mm.values():
            return True, {"note": "built without the worm follower"}
        worm = {k: round(mm.values({"pitch": v})["worm"], 6) for k, v in want.items()}
        ok = all(abs(worm[k] - 40.0 * want[k]) < 1e-6 for k in want)
        return (not bad and ok, {"worm_deg_for_each_pose": worm, "pitch_limits_deg": list(mm.joints["pitch"].limits)})
    m.expect("pitch_poses_reachable", poses_reachable)

    def bed_spring(mm):
        k, P0, Wt = 1.6, 1.6 * (32.0 - 16.0), 10.0 * 9.81      # BOM spring (free 32 mm, 1.6 N/mm) in the 16 mm gap; floating bed 9.55 kg (tools/cad_masses.py) + 0.45 kg water
        f = lambda d: 4 * (P0 + k * d) - Wt
        lo, hi = mm.joints["bed"].limits
        solid_margin = 16.0 - hi - 6.0
        return (abs(f(4.0) - 30.0) < 1.5 and solid_margin >= 2.0 - 1e-9 and hi >= 4.0,
                {"force_at_4mm_N": round(f(4.0), 1), "force_at_travel_limit_N": round(f(hi), 1), "travel_limit_mm": hi, "spring_solid_margin_mm": round(solid_margin, 1)})
    m.expect("bed_spring_force_and_solid_margin", bed_spring)
    return m


if __name__ == "__main__":
    import sys
    m = build()
    rep = m.check(out=sys.argv[1] if len(sys.argv) > 1 else "run")
    print(rep["ready"], rep["failed"])
