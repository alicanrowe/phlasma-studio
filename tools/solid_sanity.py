"""Do sound, ordinary parts pass the static, modal, buckling and contact checks at default settings? Simulation only, nothing built.

    PYTHONPATH=. python tools/solid_sanity.py [words from the names, to run only those]

A check that rejects good parts is soon switched off, so this is the counterpart of the tests that bad parts are rejected. Parts, loads and mesh sizes are those of the independent
review of 1 Jan 2027: steel (E 200 GPa, nu 0.3, yield 250 MPa), generous margins, no tuned settings. Takes two minutes, so it is not in the test run. Exit code 1 if any part is rejected."""
import math
import os
import sys
import tempfile
import time

import build123d as bd

from phlasma.cad.solid_fea import static_check
from phlasma.cad.verify import _solid_isolated

MIN = (bd.Align.MIN,) * 3
ST = {"E_mpa": 2e5, "nu": 0.3}
SY = {"yield_mpa": 250}
RHO = {"rho_kg_m3": 7850}


def at(axis, v):
    return {"plane": axis, "at": v}


def rod(r, h, x=0, y=0, z=0):
    return bd.Pos(x, y, z) * bd.Cylinder(r, h, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))


def angle():
    """2 mm sheet bent to 40 x 40 x 150, outer bend radius 3, inner 1"""
    a = bd.extrude(bd.Plane.XY * bd.Polygon((0, 0), (40, 0), (40, 2), (2, 2), (2, 40), (0, 40), align=None), 150)
    for c, r in ((0, 3), (2, 1)):
        a = bd.fillet([e for e in a.edges().filter_by(bd.Axis.Z) if abs(e.center().X - c) < 0.1 and abs(e.center().Y - c) < 0.1], r)
    return a


def cases():
    shapes = {
        "bracket": bd.Box(80, 50, 8, align=MIN) - rod(4.5, 10, 12, 12, -1) - rod(4.5, 10, 12, 38, -1) - rod(5, 10, 65, 25, -1),
        "shaft": rod(10, 200), "stepped": rod(12, 60) + rod(8, 60, z=60) + rod(5, 40, z=120), "strut": rod(6, 300), "tie": bd.Box(100, 20, 5, align=MIN), "angle": angle(),
        "pad": bd.Pos(0, 0, 20) * bd.Box(20, 20, 10, align=MIN), "jaw": bd.Pos(-10, -10, 0) * bd.Box(40, 40, 20, align=MIN), "block": bd.Box(20, 20, 20, align=MIN),
        "leaf": bd.Box(120, 12, 0.8, align=MIN)}
    bores = [{"select": {"near": [12, y, 4], "radius": 6.5}} for y in (12, 38)]
    foot = [{"select": at("z", 0)}]
    euler = math.pi ** 2 * 2e5 * (math.pi * 6 ** 4 / 4) / (4 * 300 ** 2)
    guide = [{"select": at("x", 0), "dofs": "x"}, {"select": at("y", 0), "dofs": "y"}]

    def one(part, h, fixes, **k):
        return {"name": part, "geometry": part + ".step", "maxh_mm": h, **ST, "fixes": fixes, **k}

    def push(axis, v, *f):
        return {**SY, "loads": [{"select": at(axis, v), "force": list(f)}]}

    def pair(under, h_under, **k):
        return {"name": "pad on " + under, "bodies": {"pad": {"geometry": "pad.step", "maxh_mm": 6, **ST, **SY, "ductile": True, "fixes": guide, "loads": [{"select": at("z", 30), "pressure": 10}]},
                                                     under: {"geometry": under + ".step", "maxh_mm": h_under, **ST, **SY, "ductile": True, "fixes": foot}},
                "contacts": [{"a": "pad", "select_a": at("z", 20), "b": under, "select_b": at("z", 20), **k}], "min_factor_of_safety": 2}
    shapes["foot"] = bd.Pos(22, 14, 10) * bd.Box(16, 12, 12, align=MIN)
    shapes["plate"] = bd.Box(60, 40, 10, align=MIN)
    clamp = {"name": "clamp foot on plate", "min_factor_of_safety": 2, "bodies": {
        "foot": {"geometry": "foot.step", "maxh_mm": 5, "material": "1018_cold_drawn", "fixes": [{"select": at("z", 22), "dofs": "xy"}], "loads": [{"select": at("z", 22), "pressure": 15}]},
        "plate": {"geometry": "plate.step", "maxh_mm": 6, "material": "6061_T6", "fixes": foot}},
        "contacts": [{"a": "foot", "select_a": at("z", 10), "b": "plate", "select_b": at("z", 10), "edge_indentation": "accept"}]}
    weldless = bd.Box(60, 30, 8, align=MIN) + bd.Pos(0, 0, 8) * bd.Box(8, 30, 40, align=MIN)
    shapes["bracket_r5"] = bd.fillet([e for e in weldless.edges().filter_by(bd.Axis.Y) if abs(e.center().X - 8) < 0.1 and abs(e.center().Z - 8) < 0.1], 5)
    shapes["arm"] = bd.Box(120, 20, 10, align=MIN) - rod(6, 20, 105, 10, -5)
    shapes["tube"] = (rod(20, 60) - rod(14, 60)) & bd.Box(30, 30, 60, align=MIN)
    shapes["boss"] = bd.fillet((bd.Box(60, 60, 10, align=MIN) + rod(10, 40, 30, 30, 10)).edges().filter_by(bd.GeomType.CIRCLE).group_by(bd.Axis.Z)[0], 4)
    shapes["link"] = bd.Box(100, 20, 6, align=MIN) + bd.Pos(0, 30, 0) * bd.Box(100, 20, 6, align=MIN) + bd.Pos(40, 20, 0) * bd.Box(20, 10, 6, align=MIN)  # inside corners without a fillet
    shapes["shoulder"] = bd.fillet((rod(12, 40) + rod(8, 60, z=40)).edges().filter_by(bd.GeomType.CIRCLE).filter_by(lambda e: abs(e.center().Z - 40) < 0.1 and abs(e.radius - 8) < 0.1), 3)
    shapes["eyeplate"] = bd.Box(100, 30, 6, align=MIN) - rod(5, 10, 50, 15, -2)

    def tired(part, h, held, cases, cycles, **k):
        return {"name": part, "geometry": part + ".step", "maxh_mm": h, "fixes": [{"select": held}], "load_cases": cases, "cycles": cycles, **k}
    return shapes, [
        ("filleted angle bracket, 300 N on the shelf", "static", one("bracket_r5", 8, [{"select": at("x", 0)}], **push("x", 60, 0, 0, -300))),
        ("lever arm, 200 N in its eye", "static", one("arm", 10, [{"select": at("x", 0)}], **SY, loads=[{"select": {"near": [105, 10, 5], "radius": 8.5}, "force": [0, 0, -200]}])),
        ("bracket held at its bolt holes", "static", one("bracket", 8, bores, **push("x", 80, -300, 0, -50))),
        ("stepped shaft with square shoulders, pulled gently", "static", one("stepped", 8, foot, **push("z", 160, 0, 0, 300))),
        ("quarter of a tube, 10 MPa inside", "static", one("tube", 8, [{"select": at(a, 0), "dofs": a} for a in "xyz"], **SY, symmetry=True, loads=[{"select": {"near": [0, 0, 30], "radius": 33.2}, "pressure": 10}])),
        ("boss with an r 4 root, 400 N sideways", "static", one("boss", 8, foot, **push("z", 50, 400, 0, 0))),
        ("two strips joined by a bridge with r 1 corners, drawn sharp", "static", one("link", 8, [{"select": at("x", 0)}], corner_radius_mm=1, **push("x", 100, 4000, 0, 0))),
        ("short steel column, 20 kN", "static", one("block", 8, foot, **push("z", 20, 0, 0, -20000))),
        ("leaf spring, 1 N", "static", one("leaf", 5, [{"select": at("x", 0)}], **push("x", 120, 0, 0, -1))),
        ("filleted angle bracket from a coarse STL, 300 N on the shelf", "static", {**one("bracket_r5", 8, [{"select": at("x", 0)}], **push("x", 60, 0, 0, -300)), "geometry": "bracket_r5.stl"}),
        ("boss with an r 4 root from a coarse STL, 400 N sideways", "static", {**one("boss", 8, foot, **push("z", 50, 400, 0, 0)), "geometry": "boss.stl"}),
        ("plate with a hole from a coarse STL, 5 kN", "static", {**one("eyeplate", 8, [{"select": at("x", 0)}], **push("x", 100, 5000, 0, 0)), "geometry": "eyeplate.stl"}),
        ("bracket held at its bolt holes", "modal", one("bracket", 8, bores, **RHO, min_hz=300)),
        ("bracket held at its bolt holes", "buckling", one("bracket", 8, bores, **push("x", 80, -300, 0, -50))),
        ("shaft held at both ends", "modal", one("shaft", 10, foot + [{"select": at("z", 200)}], **RHO, min_hz=500)),
        ("shaft, 2 kN end-on", "buckling", one("shaft", 10, foot, **push("z", 200, 0, 0, -2000))),
        ("stepped shaft", "modal", one("stepped", 8, foot, **RHO, min_hz=200)),
        ("stepped shaft, 1 kN end-on", "buckling", one("stepped", 8, foot, **push("z", 160, 0, 0, -1000))),
        ("round strut at 1/8 of its Euler load", "buckling", one("strut", 12, foot, **push("z", 300, 0, 0, -euler / 8))),
        ("tie bar at 20 MPa", "buckling", one("tie", 8, [{"select": at("x", 0)}], **push("x", 100, 2000, 0, 0))),
        ("sheet angle, 500 N end-on", "buckling", one("angle", 8, foot, **push("z", 150, 0, 0, -500))),
        ("sheet angle", "modal", one("angle", 8, foot, **RHO, min_hz=100)),
        ("pad clamped on a wider jaw, 10 MPa", "contact", pair("jaw", 8, max_pressure_mpa=150, edge_indentation="accept")),
        ("steel clamp foot on a 10 mm aluminium plate, 15 MPa", "contact", clamp),
        ("block on block, 10 MPa", "contact", pair("block", 6, must_stay_closed=0.9)),
        ("steel shaft with an r 3 shoulder turning under 250 N, for ever", "fatigue_fe", tired("shoulder", 6, at("z", 0), {c: [{"select": at("z", 100), "force": f}] for c, f in (("x", [250, 0, 0]), ("y", [0, 250, 0]))},
                                                                                             [{"rotate": ["x", "y"], "count": "infinite"}], material="1018_cold_drawn")),
        ("aluminium plate with a hole, pulled a million times", "fatigue_fe", tired("eyeplate", 6, at("x", 0), {"pull": [{"select": at("x", 100), "force": [2500, 0, 0]}]},
                                                                                  [{"max": {"pull": 1}, "min": {"pull": 0}, "count": 1e6}], material="6061_T6")),
        ("filleted bracket under a load history", "fatigue_fe", tired("bracket_r5", 8, at("x", 0), {"push": [{"select": at("x", 60), "force": [0, 0, -300]}]},
                                                                    [{"history": [0, 1, 0.3, 0.8, -0.5, 0.6, 0], "count": 1e5}], material="1018_cold_drawn")),
    ]


def main(words):
    rejected = n = 0
    with tempfile.TemporaryDirectory() as d:
        shapes, todo = cases()
        for name, s in shapes.items():
            bd.export_step(s, os.path.join(d, name + ".step"))
        for name in ("bracket_r5", "boss", "eyeplate"):
            bd.export_stl(shapes[name], os.path.join(d, name + ".stl"), tolerance=0.1, angular_tolerance=0.5)
        for title, stage, spec in todo:
            if words and not any(w in title + " " + stage for w in words):
                continue
            t0 = time.time()
            try:
                r = static_check(spec, d) if stage == "static" else _solid_isolated(stage, spec, d)
                why = [q["text"] for q in r["rows"] if not q["pass"]]
                ok = bool(r["pass"])
            except Exception as e:  # noqa: BLE001 - refused or crashed is a rejection of a sound part too
                ok, why = False, [repr(e)]
            n, rejected = n + 1, rejected + (not ok)
            print(f"{'pass    ' if ok else 'REJECTED'} {time.time() - t0:6.1f} s  {stage:8} {title}", *("\n             " + w[:300] for w in why), sep="", flush=True)
    print(f"{n - rejected} of {n} sound parts pass")
    return 1 if rejected or not n else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
