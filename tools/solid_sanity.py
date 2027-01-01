"""Do sound, ordinary parts pass the modal, buckling and contact checks at default settings? Simulation only, nothing built.

    PYTHONPATH=. python tools/solid_sanity.py [words from the names, to run only those]

A check that rejects good parts is soon switched off, so this is the counterpart of the tests that bad parts are rejected. Parts, loads and mesh sizes are those of the independent
review of 1 Jan 2027: steel (E 200 GPa, nu 0.3, yield 250 MPa), generous margins, no tuned settings. Takes two minutes, so it is not in the test run. Exit code 1 if any part is rejected."""
import math
import os
import sys
import tempfile
import time

import build123d as bd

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
        "pad": bd.Pos(0, 0, 20) * bd.Box(20, 20, 10, align=MIN), "jaw": bd.Pos(-10, -10, 0) * bd.Box(40, 40, 20, align=MIN), "block": bd.Box(20, 20, 20, align=MIN)}
    bores = [{"select": {"near": [12, y, 4], "radius": 6.5}} for y in (12, 38)]
    foot = [{"select": at("z", 0)}]
    euler = math.pi ** 2 * 2e5 * (math.pi * 6 ** 4 / 4) / (4 * 300 ** 2)
    guide = [{"select": at("x", 0), "dofs": "x"}, {"select": at("y", 0), "dofs": "y"}]

    def one(part, h, fixes, **k):
        return {"name": part, "geometry": part + ".step", "maxh_mm": h, **ST, "fixes": fixes, **k}

    def push(axis, v, *f):
        return {**SY, "loads": [{"select": at(axis, v), "force": list(f)}]}

    def pair(under, h_under, **k):
        return {"name": "pad on " + under, "bodies": {"pad": {"geometry": "pad.step", "maxh_mm": 6, **ST, **SY, "fixes": guide, "loads": [{"select": at("z", 30), "pressure": 10}]},
                                                     under: {"geometry": under + ".step", "maxh_mm": h_under, **ST, **SY, "fixes": foot}},
                "contacts": [{"a": "pad", "select_a": at("z", 20), "b": under, "select_b": at("z", 20), **k}], "min_factor_of_safety": 2}
    return shapes, [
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
        ("pad clamped on a wider jaw, 10 MPa", "contact", pair("jaw", 8, max_pressure_mpa=150)),
        ("block on block, 10 MPa", "contact", pair("block", 6, must_stay_closed=0.9)),
    ]


def main(words):
    rejected = n = 0
    with tempfile.TemporaryDirectory() as d:
        shapes, todo = cases()
        for name, s in shapes.items():
            bd.export_step(s, os.path.join(d, name + ".step"))
        for title, stage, spec in todo:
            if words and not any(w in title + " " + stage for w in words):
                continue
            t0 = time.time()
            try:
                r = _solid_isolated(stage, spec, d)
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
