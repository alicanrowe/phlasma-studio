"""16 everyday bolted joints for solid_bolted: 8 sound ones and 8 with one fault each. Simulation only, nothing built.

  python tests/breakit/cases_bolted_everyday.py            truths and derivations, nothing run
  python tests/breakit/cases_bolted_everyday.py run [id]   through the public command line, out/blind_solid/<id>/

NOT blind: written by the author of solid_bolted_fe. The truths were derived by hand and committed before the first run. "truth" = how many times the load (or the preload, where tightening is the fault) fits into
what the joint can take, over what the check asks (slip 1.3, proof 1.1, 10 % clamp left), for the mode that governs; above 1 the joint is sound."""
import sys
from math import hypot, log, pi
from pathlib import Path

S355 = {"E_mpa": 210000, "nu": 0.3, "yield_mpa": 355, "ductile": True}
AL = {"material": "6061_T6"}
AS = {4: 8.78, 5: 14.2, 6: 20.1, 8: 36.6, 10: 58.0, 12: 84.3, 16: 157.0}
CASES = []


def P(axis, v):
    return {"plane": axis, "at": v}


def force(sel, *f):
    return {"select": sel, "force": list(f)}


def _box(x0, x1, y0, y1, z0, z1):
    import build123d as b
    return b.Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * b.Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(x, y, z0, z1, r):
    import build123d as b
    return b.Pos(x, y, (z0 + z1) / 2) * b.Cylinder(r, z1 - z0)


def parts(top, bottom, at, d, tap=None):
    """top and bottom with clearance holes d at the points `at`; tap = (drill diameter, depth) makes blind holes in the bottom part instead."""
    def build():
        import build123d as b
        t, u = top(), bottom()
        for x, y in at:
            t = t - _cyl(x, y, -200, 200, d / 2)
            u = u - (_cyl(x, y, -tap[1], 1, tap[0] / 2) if tap else _cyl(x, y, -200, 200, d / 2))
        out = {"top.step": t, "bottom.step": u}
        return {k: b.Solid(s.solids()[0].wrapped) for k, s in out.items()}
    return build


def job(mt, mb, fixes, loads, bolts, h, mu=0.2, contact=None):
    c = contact or P("z", 0)
    return {"bodies": {"top": {"geometry": "top.step", "maxh_mm": h, **mt, "loads": loads}, "bottom": {"geometry": "bottom.step", "maxh_mm": h, **mb, "fixes": [{"select": s} for s in fixes]}},
            "contacts": [{"name": "joint", "a": "top", "select_a": c, "b": "bottom", "select_b": c, "friction": mu}], "bolts": bolts}


def bolts(size, cls, at, ztop, zbot, washer=None, thread=None, **k):
    w = {"washer": {"d_mm": washer[0], "t_mm": washer[1]}} if washer else {}
    return [{"name": f"B{i + 1}", "size": f"M{size}", "class": cls, "head": {"body": "top", "at": [x, y, ztop]},
             **({"thread": {"body": "bottom", "at": [x, y, 0], "length_mm": thread}} if thread else {"nut": {"body": "bottom", "at": [x, y, zbot]}}), **w, **k} for i, (x, y) in enumerate(at)]


def clamp(F, d, grip, um=11.0, E=205000.0):
    """clamp force sure to be there: F_min = 2 F / 2.6 (scatter 1.6) less the embedding um, over a bar of grip + 0.8 d on the stress area and Shigley's 30 degree cone for the parts."""
    kb = 205000 * AS[d] / (grip + .8 * d)
    km = .5774 * pi * E * d / (2 * log(5 * (.5774 * grip + .5 * d) / (.5774 * grip + 2.5 * d)))
    return 2 * F / 2.6 - um * 1e-3 / (1 / kb + 1 / km)


def case(id_, what, build, j, expect, truth, why):
    CASES.append({"id": id_, "tool": "solid_bolted", "what": what, "build": build, "job": j, "expect": expect, "truth": truth, "asked": 1.0, "why": why})


# ---- 1 lap, two M12
A2 = ((-25, 0), (25, 0))
LAP2 = parts(lambda: _box(-50, 130, -25, 25, 0, 12), lambda: _box(-130, 50, -25, 25, -12, 0), A2, 13.5)
LC2 = {"box": [[-50.1, -25.1, -.01], [50.1, 25.1, .01]]}
def lap2(Q):  # noqa: E302
    return job(S355, S355, [P("x", -130)], [force(P("x", 130), Q, 0, 0)], bolts(12, "10.9", A2, 12, -12, (24, 2.5), preload_n=28000), 8, contact=LC2)
case("bev_r1_lap_2xM12", "two S355 plates 50 x 12 lapped, two M12 10.9 at 28 kN, 2600 N", LAP2, lap2(2600), "pass", 2 * .2 * clamp(28000, 12, 29) / 1.3 / 2600, "friction 2 mu F against 1.3 Q; plate bending 6 Q t / (b t^2) = 26 MPa")  # noqa: E305
case("bev_w1_lap_2xM12", "the same lap with 9000 N", LAP2, lap2(9000), "fail", 2 * .2 * clamp(28000, 12, 29) / 1.3 / 9000, "friction 2 mu F is less than 1.3 Q: slips")
# ---- 2 lap, four M6
A4 = ((-15, -15), (15, -15), (-15, 15), (15, 15))
LAP4 = parts(lambda: _box(-30, 90, -30, 30, 0, 8), lambda: _box(-90, 30, -30, 30, -8, 0), A4, 6.6)
LC4 = {"box": [[-30.1, -30.1, -.01], [30.1, 30.1, .01]]}
def lap4(F, Q):  # noqa: E302
    return job(S355, S355, [P("x", -90)], [force(P("x", 90), Q, 0, 0)], bolts(6, "10.9", A4, 8, -8, (12, 1.6), preload_n=F), 7, contact=LC4)
case("bev_r2_lap_4xM6", "two S355 plates 60 x 8 lapped, four M6 10.9 at 6.8 kN, 1000 N", LAP4, lap4(6800, 1000), "pass", 4 * .2 * clamp(6800, 6, 19.2) / 1.3 / 1000, "friction 4 mu F against 1.3 Q")  # noqa: E305
case("bev_w2_lap_4xM6_loose", "the same lap, bolts only at 2500 N", LAP4, lap4(2500, 1000), "fail", max(4 * .2 * clamp(2500, 6, 19.2) / 1.3 / 1000, 0), "embedding takes nearly all of F_min = 1923 N")
# ---- 3 pipe flange
AF = ((29, 0), (0, 29), (-29, 0), (0, -29))
FLANGE = parts(lambda: _cyl(0, 0, 0, 12, 40) + _cyl(0, 0, 0, 32, 19) - _cyl(0, 0, -1, 40, 15), lambda: _cyl(0, 0, -12, 0, 40) + _cyl(0, 0, -32, 0, 19) - _cyl(0, 0, -40, 1, 15), AF, 9)
def flange(N):  # noqa: E302
    return job(S355, S355, [P("z", -32)], [force(P("z", 32), 0, 0, N)], bolts(8, "10.9", AF, 12, -12, (16, 1.6), preload_n=12000), 7, mu=.15)
_F = .9 * clamp(12000, 8, 27.2) / .85
case("bev_r3_flange_4xM8", "two 80 mm flanges on a 38 / 30 pipe, four M8 10.9 at 12 kN, 6800 N pull", FLANGE, flange(6800), "pass", _F / 1.5 / (6800 / 4), "pull per bolt times 1.5 for prying, 0.85 of it taken from the clamp, 10 % must stay")  # noqa: E305
case("bev_w3_flange_4xM8", "the same flanges with 45 kN", FLANGE, flange(45000), "fail", _F / (45000 / 4), "even without prying the pull per bolt is more than the clamp force: opens")
# ---- 4 tapped block
AT = ((0, 0),)
def tapped(mb, Le, Q):  # noqa: E302
    return job(S355, mb, [P("z", -30)], [force(P("x", 20), Q, 0, 0)], bolts(10, "10.9", AT, 15, None, thread=Le, head_type="socket", preload_n=19000), 7)
TAP = parts(lambda: _box(-20, 20, -20, 20, 0, 15), lambda: _box(-25, 25, -25, 25, -30, 0), AT, 11, (8.5, 18))
case("bev_r4_tapped_M10", "S355 block 40 x 40 x 15 on an S355 block, M10 10.9 cap screw in 15 mm of thread, 19 kN, 950 N sideways", TAP, tapped(S355, 15, 950), "pass", .2 * clamp(19000, 10, 15, 8) / 1.3 / 950, "friction; thread 0.75 pi d L x 205 MPa = 72 kN against F_max 23.4 kN")  # noqa: E305
case("bev_w4_tapped_M10_alu_5mm", "the same screw with 5 mm of thread in 6061", TAP, tapped(AL, 5, 950), "fail", .75 * pi * 10 * 5 * .577 * 276 / (1.6 * 2 * 19000 / 2.6), "0.75 pi d L x 159 MPa = 18.8 kN under F_max 23.4 kN: strips")
# ---- 5 L foot
AL2 = ((28, -12), (28, 12))
def lfoot(t):  # noqa: E302
    def top():
        import build123d as b
        s = _box(0, 50, -25, 25, 0, 8) + _box(0, t, -25, 25, 0, 48)
        return b.fillet([e for e in s.edges() if abs(e.center().X - t) < 1e-3 and abs(e.center().Z - 8) < 1e-3], 5)
    return parts(top, lambda: _box(-15, 65, -30, 30, -15, 0), AL2, 9)
def foot(Q):  # noqa: E302
    return job(S355, S355, [P("z", -15)], [force(P("z", 48), Q, 0, 0)], bolts(8, "10.9", AL2, 8, -15, (16, 1.6), preload_n=12000), 7)
case("bev_r5_L_foot_2xM8", "S355 angle 8 thick, 50 wide, leg 48 high with r 5 fillet, two M8 10.9 at 12 kN, 1000 N at the top", lfoot(8), foot(1000), "pass", min(2 * .2 * clamp(12000, 8, 26.2) / 1.3 / 1000, 355 / (1.35 * 6 * 1000 * 40 / (50 * 64))), "friction; leg root 6 Q h / (b t^2) = 75 MPa x about 1.35 for the fillet")  # noqa: E305
case("bev_w5_L_foot_thin_leg", "the same angle with a leg 3 mm thick", lfoot(3), foot(1000), "fail", 355 / (6 * 1000 * 40 / (50 * 9)), "leg root 6 Q h / (b t^2) = 533 MPa even without the fillet")
# ---- 6 motor mount, torque
AM = ((-25, -25), (25, -25), (-25, 25), (25, 25))
MOUNT = parts(lambda: _box(-40, 40, -40, 40, 0, 10) - _cyl(0, 0, -1, 11, 15), lambda: _box(-40, 40, -40, 40, -10, 0) - _cyl(0, 0, -11, 1, 15), AM, 5.5)
def mount(T):  # noqa: E302
    return job(AL, S355, [P("z", -10)], [force(P("x", 40), 0, T / 80, 0), force(P("x", -40), 0, -T / 80, 0)], bolts(5, "10.9", AM, 10, -10, (10, 1), preload_n=4800), 7)
_T = 4 * .2 * clamp(4800, 5, 22, E=100000) * hypot(25, 25) / 1.3
case("bev_r6_motor_mount_4xM5", "6061 motor plate 80 x 80 x 10 on steel, four M5 10.9 at 4.8 kN, 20 N m", MOUNT, mount(20000), "pass", _T / 20000, "friction torque 4 mu F r at the bolt circle r = 35.4")  # noqa: E305
case("bev_w6_motor_mount_4xM5", "the same plate with 80 N m", MOUNT, mount(80000), "fail", _T / 80000, "turns on its bolts")
# ---- 7 aluminium on steel, M16
ALU = parts(lambda: _box(-30, 30, -30, 30, 0, 20), lambda: _box(-30, 30, -30, 30, -20, 0), AT, 17.5)
def alu(F, cls, washer, Q):  # noqa: E302
    return job(AL, S355, [P("x", -30)], [force(P("x", 30), Q, 0, 0)], bolts(16, cls, AT, 20, -20, washer, preload_n=F), 9)
case("bev_r7_alu_on_steel_M16", "6061 block 60 x 60 x 20 on steel, M16 10.9 at 40 kN with washers, 1700 N sideways", ALU, alu(40000, "10.9", (30, 3), 1700), "pass", min(.2 * clamp(40000, 16, 46, E=100000) / 1.3 / 1700, 1.25 * 276 / (1.6 * 2 * 40000 / 2.6 / (pi / 4 * (25.46**2 - 17.5**2)))), "friction; head pressure on the aluminium 183 MPa against 1.25 x yield = 345")  # noqa: E305
case("bev_w7_alu_on_steel_M16", "the same with a 12.9 screw at 90 kN and no washer", ALU, alu(90000, "12.9", None, 1700), "fail", 1.25 * 276 / (1.6 * 2 * 90000 / 2.6 / (pi / 4 * (22**2 - 17.5**2))), "head pressure 793 MPa on 6061: sinks in")
# ---- 8 small bracket, M4
AS4 = ((-10, 0), (10, 0))
SMALL = parts(lambda: _box(-20, 20, -10, 10, 0, 4), lambda: _box(-25, 25, -15, 15, -8, 0), AS4, 4.5)
def small(Q, **k):  # noqa: E302
    return job(S355, AL, [P("z", -8)], [force(P("x", 20), Q, 0, 0)], bolts(4, "10.9", AS4, 4, -8, (9, .8), **k), 4)
case("bev_r8_bracket_2xM4", "S355 strip 40 x 20 x 4 on a 6061 plate 8 thick, two M4 10.9 at 2.9 kN, 160 N", SMALL, small(160, preload_n=2900), "pass", 2 * .2 * clamp(2900, 4, 13.6, E=100000) / 1.3 / 160, "friction 2 mu F; embedding takes about half of F_min")  # noqa: E305
case("bev_w8_bracket_2xM4_torque", "the same bolts tightened to 6 N m (chart: about 4)", SMALL, small(130, torque_nm=6), "fail", 830 * 8.78 / 1.1 / (1.6 * 2 * 6000 / (.2 * 4) / 2.6), "F = T / (0.2 d) = 7.5 kN, F_max 9.2 kN = 1051 MPa over a proof stress of 830")


if __name__ == "__main__":
    if sys.argv[1:2] != ["run"]:
        for c in CASES:
            print(f"{c['id']:30s} {c['expect']:4s} {c['truth']:.2f}  {c['what']}: {c['why']}")
        sys.exit()
    import importlib.util
    s = importlib.util.spec_from_file_location("blind_solid", Path(__file__).resolve().parents[2] / "tools" / "blind_solid.py")
    B = importlib.util.module_from_spec(s)
    s.loader.exec_module(B)
    wrong = 0
    for c in [c for c in CASES if not sys.argv[2:] or c["id"] in sys.argv[2:]]:
        r = B.run(c)
        wrong += not r["right"]
        v, m = B.message(c, r)
        print(f"| `{c['id']}` | {c['expect']} | {c['truth']:.2f} | {r['status']}{'' if r['right'] else ' **WRONG**'} | {v} | {r['seconds']:.0f} | {m.replace('|', '/').replace(c['id'], '')[:330]} |", flush=True)
    sys.exit(wrong)
