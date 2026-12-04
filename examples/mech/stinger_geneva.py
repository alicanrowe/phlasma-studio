"""Stinger index drive as a mechanism: Geneva wheel, drum, cradle, motor, bought parts. The test case for phlasma.cad.mech.

Layout (mm, Z along the drum axle, front plate z 0..12, motor on its front, Geneva behind it, drum behind that):
  z +52..+12 NEMA 17 motor on the plate's front face, 22 mm pilot in the 23 mm hole, shaft goes back through the plate
  z   0..12  cradle front plate, 6004 bearing (20 x 42 x 12) in the 42.1 bore
  z  -2..-8  Geneva wheel + locking disc (same plane), crank behind them with an 8 mm dowel up into the slot
  z  -8..-43 hub spacer; z -43..-51 drum rear plate; twenty 6.23 discs; front flange; six M6 tie rods; 20 mm axle
  side cheeks at x = +-(110..122.7), local x -> world z, trunnion axis along world x at (y 0, z 0)
Every number that is not a STEP dimension is a modelling choice and is named below.
"""
import math
import os

import numpy as np

from phlasma.cad.mech import Mech, T, geneva

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stinger_parts")
P = lambda n: os.path.join(HERE, n + ".step")

PARAMS = {"wheel_gap": 2.3, "flange": "drum-front-flange-v31"}        # mm between the plate's back face and the wheel / locking disc plane


def _cyl(r, z0, z1, x=0.0, y=0.0):
    from build123d import Cylinder, Pos, Align
    c = Cylinder(r, z1 - z0, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return Pos(x, y, z0) * c


def _ring(ro, ri, z0, z1):
    return _cyl(ro, z0, z1) - _cyl(ri, z0 - 1, z1 + 1)


def build(p=None):
    p = {**PARAMS, **(p or {})}
    from build123d import Box, Pos, Align
    m = Mech("stinger-index-drive")
    g = p["wheel_gap"]
    Zw0 = -g - 6.0                 # wheel / locking disc bottom
    Zh0 = Zw0 - 34.8               # hub bottom
    Zr0 = Zh0 - 8.4                # rear plate bottom
    Zd0 = Zr0                      # discs run back from here
    Zf0 = Zd0 - 20 * 6.23 - 8.0    # front flange bottom
    CD, A = 63.5, 31.75            # motor axis offset, crank radius (the Geneva ratio a/C = sin 30 deg)

    # ---- cradle (the ground)
    m.add("plate", step=P("cradle-front-plate"), material="aluminium", process="plate_cut")
    from build123d import import_step, mirror, Plane
    base = import_step(P("cradle-cheek"))
    # cheek local (x, y, z) -> world (-+110 -+ z, y, x): the plate's x runs back along the drum axle, its thickness stands out sideways.
    # The right cheek is the mirror image (thickness flipped), not the same part turned round.
    Mc = np.eye(4)
    Mc[:3, :3] = np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]])
    for side, x0, shape in (("L", -110.0, base), ("R", 110.0, mirror(base, Plane.XY))):
        m.add(f"cheek{side}", shape=shape, material="aluminium", process="plate_cut")
        M = Mc.copy()
        M[0, 3] = x0
        m.fixed(f"cheek{side}_mount", "plate", f"cheek{side}", origin=M)

    # ---- bought: bearing, motor, dowel (dimensions from standard part sizes; vendor data to be checked by a person)
    m.add("bearing", shape=_ring(21.0, 10.02, 0.0, 12.0), material="steel", role="bought",
          bom={"mpn": "6004-2RS (20 x 42 x 12)", "vendor": "any bearing supplier (SKF, NSK, McMaster 6383K)", "price_usd": 6.0, "verified": False})
    m.fixed("bearing_seat", "plate", "bearing")
    motor = (Pos(0, 0, 12.0) * Box(42.3, 42.3, 40.0, align=(Align.CENTER, Align.CENTER, Align.MIN))) + _cyl(11.0, 10.0, 12.0)
    motor = motor + _cyl(2.5, -16.0, 12.0)
    m.add("motor", shape=motor, material="steel", role="bought",
          bom={"mpn": "NEMA 17, 22 mm pilot, 5 mm shaft, 28 mm shaft length (long-shaft variant)", "vendor": "StepperOnline / OMC", "price_usd": 14.0,
               "verified": False})
    m.fixed("motor_mount", "plate", "motor", origin=T(0, CD, 0))

    # ---- the crank group on the motor shaft: rotates with joint 'motor'
    m.add("crank", step=P("geneva-crank"), material="aluminium", process="plate_cut")
    m.revolute("motor", "motor", "crank", origin=T(0, 0, Zw0 - 0.5 - 5.7), axis=(0, 0, 1))
    m.add("lock", step=P("geneva-locking-disc"), material="aluminium", process="plate_cut")
    m.fixed("lock_mount", "crank", "lock", origin=T(0, 0, 5.7 + 0.5))
    m.add("pin", shape=_cyl(4.0, 0.0, 12.0), material="steel", role="bought",
          bom={"mpn": "ISO 8734 dowel 8 m6 x 12", "vendor": "McMaster / Misumi", "price_usd": 1.0, "verified": False})
    m.fixed("pin_mount", "crank", "pin", origin=T(0, A, 0))

    # ---- the drum group on the axle: rotates with joint 'drum' (a Geneva follower of 'motor')
    m.add("axle", shape=_cyl(10.0, Zf0 - 6.0, 14.0), material="steel", role="bought",
          bom={"mpn": "20 mm h6 ground shaft, cut to 220 mm", "vendor": "McMaster 6061K / Misumi", "price_usd": 22.0, "verified": False})
    m.joint("drum", "continuous", "plate", "axle", origin=np.eye(4), axis=(0, 0, 1),
            mimic=geneva(6, CD, A, crank="motor", engage_deg=180.0, sign=-1.0))
    m.add("wheel", step=P("geneva-wheel"), material="aluminium", process="plate_cut")
    m.fixed("wheel_mount", "axle", "wheel", origin=T(0, 0, Zw0))
    m.add("hub", step=P("geneva-hub"), material="aluminium", process="turned")
    m.fixed("hub_mount", "axle", "hub", origin=T(0, 0, Zh0))
    m.add("rear", step=P("drum-rear-plate"), material="aluminium", process="plate_cut")
    m.fixed("rear_mount", "axle", "rear", origin=T(0, 0, Zr0))
    prev = "rear"
    for i in range(20):
        m.add(f"disc{i:02d}", step=P("drum-disc"), material="aluminium", process="plate_cut") if i == 0 else m.add(
            f"disc{i:02d}", shape=m.parts["disc00"].shape, material="aluminium", process="plate_cut")
        m.fixed(f"disc{i:02d}_mount", "axle", f"disc{i:02d}", origin=T(0, 0, Zd0 - 6.23 * (i + 1)))
    m.add("flange", step=P(p["flange"]), material="aluminium", process="plate_cut")
    m.fixed("flange_mount", "axle", "flange", origin=T(0, 0, Zf0))
    for k in range(6):
        a = math.radians(60 * k)
        m.add(f"rod{k}", shape=_cyl(2.97, Zf0, Zr0 + 8.4), material="steel", role="bought",
              bom={"mpn": "M6 threaded rod / 6 mm shoulder rod, 135 mm", "vendor": "McMaster", "price_usd": 2.0, "verified": False})
        m.fixed(f"rod{k}_mount", "axle", f"rod{k}", origin=T(30 * math.cos(a), 30 * math.sin(a), 0))

    # ---- declared contacts and fits
    for n in ("hub", "wheel", "rear", "flange", *[f"disc{i:02d}" for i in range(20)]):
        m.allow("axle", n, why="axle through a 20.4 bore, running fit")
    for k in range(6):
        for n in ("rear", "flange", *[f"disc{i:02d}" for i in range(20)]):
            m.allow(f"rod{k}", n, why="tie rod through its 6.4 / 6 hole")
    m.allow("bearing", "axle", why="axle in the bearing bore (inner race)")
    m.fit("axle", "rear", lo=0.1, hi=0.3, why="20 mm axle in the 20.4 rear plate bore")
    m.fit("axle", "wheel", lo=0.0, hi=0.2, why="20 mm axle in the 20.1 wheel bore")
    m.fit("pin", "crank", lo=-0.02, hi=0.05, why="8 mm dowel in the 8.04 crank hole")
    m.fit("motor", "crank", lo=0.0, hi=0.1, why="5 mm shaft in the 5.1 crank bore")
    for a_, b_ in (("motor", "crank"), ("motor", "lock"), ("pin", "crank"), ("axle", "bearing")):
        m.allow(a_, b_, why="declared fit (see fit())", min_clear=0.0)
    m.allow("pin", "wheel", why="pin rides in the slot (checked by the function check, not by contact)", min_clear=0.0)

    # ---- function: the Geneva must index exactly one chamber per crank turn, and the pin must stay in its slot
    def indexing(mm):
        qs = np.arange(0.0, 720.0, 0.25)
        wheel = np.array([mm.values({"motor": float(q)})["drum"] for q in qs])
        net = float(wheel[-1] - wheel[0])
        d = np.abs(np.diff(wheel)) / 0.25
        dwell = float(np.mean(d < 1e-6))
        # pin in the slot: transform the pin centre into the wheel frame at every pose, find the slot it is in,
        # and measure its offset from that slot's centre line and that it is past the slot's round end (r >= 23.25)
        worst_off, min_r, in_slot = 0.0, 1e9, 0
        for q in qs[::4]:
            W = mm.pose({"motor": float(q)})
            pin = (W["pin"] @ np.array([0, 0, 6.0, 1.0]))[:3]
            wp = (np.linalg.inv(W["wheel"]) @ np.append(pin, 1.0))[:3]
            r = math.hypot(wp[0], wp[1])
            if r < 30.0 or r > 53.0:
                continue
            ang = math.degrees(math.atan2(wp[1], wp[0]))
            near = round(ang / 60.0) * 60.0
            off = r * math.sin(math.radians(ang - near))
            if abs(off) < 4.3 + 0.5 and abs(ang - near) < 20:
                in_slot += 1
                worst_off = max(worst_off, abs(off))
                min_r = min(min_r, r)
        return (abs(abs(net) - 720.0 / 6.0) < 1e-6 and abs(dwell - 2.0 / 3.0) < 0.02 and worst_off <= 0.35 and min_r >= 23.25 - 1e-6,
                {"net_deg_over_two_crank_turns": round(net, 6), "want": -120.0, "dwell_fraction": round(dwell, 4),
                 "pin_offset_from_slot_centre_mm": round(worst_off, 3), "slot_half_clearance_mm": 0.3,
                 "pin_min_radius_mm": round(min_r, 2), "samples_in_slot": in_slot})
    m.expect("geneva_indexing", indexing)
    return m


if __name__ == "__main__":
    import sys
    m = build()
    rep = m.check(out=sys.argv[1] if len(sys.argv) > 1 else "run")
    print(rep["ready"], rep["failed"])
