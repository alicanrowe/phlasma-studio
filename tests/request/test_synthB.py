"""angle, channel, block, peg, general: every candidate is built at the low, middle and high end of its free ranges and read back from the solid (request/measure.py through the judge's
interface rows, which never see the feature tree), and the space of screw heads, keep-outs and mating parts is checked by intersecting solids."""
import importlib

import numpy as np
import pytest

pytest.importorskip("build123d")
from phlasma.cad.features import build  # noqa: E402
from phlasma.request import judge as J, schema  # noqa: E402
from phlasma.request.measure import Measured  # noqa: E402
from phlasma.request.synth._shared import SCREWS  # noqa: E402


def bolts(id, role, n, at, screw="M5", count=2, **k):
    return {"id": id, "role": role, "kind": "bolt_pattern", "normal": n, "at": at, "screw": screw, "count": count, **k}


def bore(id, n, at, d, **k):
    return {"id": id, "role": "load", "kind": "bore", "normal": n, "at": at, "d_mm": d, **k}


def pad(id, n, at, w=None, h=None, role="load"):
    return {"id": id, "role": role, "kind": "pad", "normal": n, "at": at, "w_mm": w, "h_mm": h}


def down(on, f=150.0):
    return [{"on": on, "force_n": [0, 0, -f]}]


O = [0, 0, 0]
WALL = bolts("wall", "fixed", "-x", O, dx=40)
WALL4 = bolts("wall", "fixed", "-x", O, "M6", 4, dx=40, dy=40)
BASE2 = bolts("base", "fixed", "-z", O, "M6", dx=60)
BASE4 = bolts("base", "fixed", "-z", O, "M6", 4, dx=50, dy=50)
SPECS = {
    "angle shelf": ("angle", dict(interfaces=[WALL, pad("shelf", "+z", [60, 0, None])], loads=down("shelf"))),
    "angle sized, tapped, stated fillet": ("angle", dict(
        interfaces=[bolts("wall", "fixed", "-x", O, dy=30), bolts("cam", "load", "+z", [40, 0, 30], "M4", 4, dx=30, dy=30, hole="tapped")], loads=down("cam"),
        size_mm={"y": {"eq": 70}, "x": {"max": 70}}, stated_dims=[{"what": "fillet_r", "value": 4}])),
    "angle, motor face": ("angle", dict(
        interfaces=[bolts("base", "fixed", "-z", O, count=4, dx=40, dy=40), bolts("motor", "load", "+x", [None, 0, None], "M3", 4, dx=31, dy=31), {**bore("pilot", "+x", [None, 0, None], 22), "role": "mate"}],
        stated_dims=[{"what": "plate_thickness", "value": 5}])),
    "angle, load at the very end": ("angle", dict(interfaces=[WALL, pad("end", "+z", [60, 0, None])], loads=down("end"), size_mm={"x": {"eq": 60}}, stated_dims=[{"what": "arm_length", "value": 60}])),
    "angle, sheet": ("angle", dict(interfaces=[WALL, pad("shelf", "+z", [60, 0, None])], process="sheet", material="1018_cold_drawn", keepouts=[{"min": [10, -50, -50], "max": [50, 50, -13]}])),
    "clevis": ("channel", dict(interfaces=[BASE4, bore("pin", "+y", [0, 0, None], 10)], loads=[{"on": "pin", "force_n": [0, 0, 2000]}], stated_dims=[{"what": "gap", "value": 16, "of": "pin"}])),
    "u bracket": ("channel", dict(interfaces=[BASE4, bolts("l", "load", "-y", [0, -40, 40], dx=20), bolts("r", "load", "+y", [0, 40, 40], dx=20)], loads=down("l"))),
    "u from a gap, sheet": ("channel", dict(interfaces=[bolts("base", "fixed", "-z", O, dx=30)], stated_dims=[{"what": "gap", "value": 60}, {"what": "plate_thickness", "value": 2}], process="sheet")),
    "offset": ("channel", dict(interfaces=[bolts("base", "fixed", "-z", O, dy=30), bolts("top", "load", "+z", [70, 0, 30], dy=30)], loads=down("top"))),
    "c, one over the other": ("channel", dict(interfaces=[bolts("base", "fixed", "-z", O, dy=30), bolts("top", "load", "+z", [0, 0, 50], dy=30)], loads=down("top"))),
    "hat": ("channel", dict(interfaces=[bolts("feet", "fixed", "-z", O, "M6", 4, dx=120, dy=30), pad("seat", "+z", [0, 0, 30], 40, 40)], loads=down("seat"))),
    "pillow": ("block", dict(interfaces=[BASE2, bore("rod", "+y", [0, 0, None], 20, min_length_mm=20)], loads=down("rod"))),
    "block on a wall": ("block", dict(interfaces=[bolts("wall", "fixed", "+x", O, "M6", 4, dx=60, dy=20, hole="tapped"), bore("rod", "+y", [-30, None, None], 20, min_length_mm=20)],
                                      size_mm={"x": {"eq": 50}, "y": {"eq": 90}})),
    "saddle": ("block", dict(interfaces=[bolts("base", "fixed", "-z", O, "M8", dx=90), {**bore("tube", "+y", [0, 0, 24.15], 48.3, fit="clearance"), "role": "mate"}], size_mm={"y": {"eq": 40}})),
    "hub on a flange": ("block", dict(interfaces=[bolts("base", "fixed", "-z", O, "M6", 4, dx=60, dy=60), bore("shaft", "+z", [0, 0, None], 25, min_length_mm=40)])),
    "hook": ("peg", dict(interfaces=[bolts("wall", "fixed", "-x", O, dy=40), pad("coat", "+z", [40, 0, None])], loads=down("coat", 98.1))),
    "peg on a stand-off": ("peg", dict(interfaces=[bolts("wall", "fixed", "-x", O, count=4, dx=50, dy=50), {"id": "axle", "role": "load", "kind": "boss", "normal": "+x", "at": [60, 0, 0], "d_mm": 12, "length_mm": 30}],
                                       loads=down("axle"))),
    "plate on a post": ("peg", dict(interfaces=[bolts("wall", "fixed", "-x", O, count=4, dx=50, dy=50), bolts("cam", "load", "+x", [60, 0, 0], "M4", 4, dx=20, dy=20, hole="tapped")], loads=down("cam"))),
    "arm with an upright peg": ("peg", dict(interfaces=[bolts("wall", "fixed", "-x", O, dx=50), {"id": "pin", "role": "load", "kind": "boss", "normal": "+z", "at": [60, 0, None], "d_mm": 10, "length_mm": 15}],
                                            loads=down("pin"))),
    "wall to an offset rod": ("general", dict(interfaces=[WALL4, bore("rod", "+y", [90, 30, 60], 16, min_length_mm=20)], loads=down("rod", 300.0))),
    "round a pipe": ("general", dict(interfaces=[WALL4, bolts("cam", "load", "+z", [120, 0, 10], "M4", 4, dx=20, dy=20, hole="tapped")], loads=down("cam", 50.0),
                                     keepouts=[{"min": [30, -60, -40], "max": [70, 60, 40], "why": "pipe"}])),
    "three axes": ("general", dict(interfaces=[WALL4, pad("a", "+z", [80, 0, 50], 30, 30), bolts("b", "mate", "+y", [60, 50, 0], dx=20)], loads=down("a", 400.0))),
    "a cup on a wall": ("general", dict(interfaces=[WALL4, {"id": "cup", "role": "load", "kind": "cavity", "normal": "+z", "at": [80, 0, 30], "w_mm": 40, "l_mm": 30, "depth_mm": 20}], loads=down("cup", 40.0))),
}


def fam(name):
    return importlib.import_module("phlasma.request.synth." + name)


def corner(free, e):
    return {k: v[0] + e * (v[1] - v[0]) if isinstance(v, list) else round(v["low"] + e * (v["high"] - v["low"])) for k, v in free.items()}


def cyl(at, axis, d, lo, hi):
    from build123d import Cylinder, Plane, Pos
    return Plane(origin=tuple(at), z_dir=tuple(axis)).location * (Pos(0, 0, (lo + hi) / 2) * Cylinder(d / 2, hi - lo))


def shared(a, b):
    c = a & b
    return 0.0 if c is None else sum(s.volume for s in (c if isinstance(c, (list, tuple)) else [c]))


@pytest.mark.parametrize("name", SPECS)
def test_built_and_measured(name):
    from build123d import Box, Pos
    f, spec = SPECS[name]
    spec = schema.validate(spec)
    m = fam(f)
    assert m.match(spec) is None, m.match(spec)
    cands = m.make(spec)
    assert cands
    mass = {}
    for c in cands:
        assert c["free"] and set(c["walls"]) <= set(c["design"]["params"]) and set(c["interfaces"]) == {i["id"] for i in spec["interfaces"]}
        for e in (0.0, 0.5, 1.0):
            r = build(c["design"], corner(c["free"], e), fast=True)
            assert r["ok"], (c["id"], e, r["error"])
            M, W = Measured(r["solid"]), J.wanted(spec, c, r["params"])
            mass.setdefault(c["id"], []).append(M.volume)
            rows = [x for i, w in W.items() for x in J._KIND[w["kind"]](M, w, i)[0]] + J._sizes(M, spec) + J._stated(M, spec, W)
            bad = [(x["name"], x["value"], x["limit"], x["method"]) for x in rows if not x["ok"]]
            assert not bad, (c["id"], e, bad)
            for k in spec["keepouts"]:
                size = np.subtract(k["max"], k["min"])
                assert shared(r["solid"], Pos(*(np.add(k["min"], size / 2))) * Box(*size)) < 1e-3, (c["id"], e, "keep-out")
            for i, w in W.items():          # a washer and 10 mm of driver fit behind every clearance hole
                if w["kind"] == "bolt_pattern" and w["hole"] == "clearance":
                    for h in J._bolts(M, w, i)[1]:
                        end = max((h["lo"], h["hi"]), key=lambda x: -(h["axis"] @ w["n"]) * x)
                        back = h["at"] - h["axis"] * (h["at"] @ h["axis"]) + h["axis"] * end
                        assert shared(r["solid"], cyl(back, -w["n"], SCREWS[w["screw"]]["washer"], 0.01, 10)) < 1e-2, (c["id"], e, i, "head space")
    for id, v in mass.items():          # a light part and a much heavier one are both within reach
        if name not in ("u from a gap, sheet",):
            assert v[2] > 1.5 * v[0], (id, v)


def reason(f, **spec):
    return fam(f).match(schema.validate(spec))


def test_reasons_name_what_blocks():
    shelf = pad("shelf", "+z", [60, 0, None])
    assert "arm_twist" in reason("angle", interfaces=[WALL, shelf], stated_dims=[{"what": "arm_twist", "value": 3}])
    assert "cutout" in reason("angle", interfaces=[WALL, shelf], features=[{"kind": "cutout", "value_mm": None}])
    assert "keep-out" in reason("angle", interfaces=[WALL, pad("shelf", "+z", [60, 0, 30])], keepouts=[{"min": [20, -10, 20], "max": [40, 10, 40]}])
    assert "screw head" in reason("angle", interfaces=[bolts("wall", "fixed", "-x", O, dy=30), pad("shelf", "+z", [60, 0, 20])])
    assert "no wall under" in reason("block", interfaces=[BASE2, bore("rod", "+y", [0, 0, 10.8], 20)])
    assert "laser" in reason("angle", interfaces=[WALL, shelf], process="laser")
    assert "gap" in reason("channel", interfaces=[BASE4, bore("pin", "+y", [0, 0, None], 10)])
    assert "angle family" in reason("general", interfaces=[WALL, shelf])
    walled = [{"min": [20, -500, -500], "max": [30, 500, 500]}]
    assert "no way through" in reason("general", interfaces=[WALL4, bore("rod", "+y", [90, 30, 60], 16)], keepouts=walled)


def test_stated_is_pinned_and_nulls_are_told():
    spec = schema.validate(dict(interfaces=[WALL, pad("shelf", "+z", [60, 0, None])], stated_dims=[{"what": "plate_thickness", "value": 4}, {"what": "fillet_r", "value": 3}],
                                features=[{"kind": "rib", "value_mm": 5}]))
    cs = fam("angle").make(spec)
    assert {c["id"] for c in cs} == {"angle_rib", "angle_gussets"}          # a stated rib is never left out
    for c in cs:
        p = c["design"]["params"]
        assert (p["t_fixed"], p["t_load"], p["t_rib"], p["r"]) == (4, 4, 5, 3) and not {"t_fixed", "t_load", "t_rib", "r"} & set(c["free"])
        assert {"shelf.at.z", "shelf.w_mm", "shelf.h_mm"} <= {a["key"] for a in c["assumed"]} and all(a["why"] for a in c["assumed"])


def test_same_spec_same_candidates():
    f, spec = SPECS["round a pipe"]
    spec = schema.validate(spec)
    m = fam(f)
    a = m.make(spec)
    importlib.reload(m)
    assert m.make(spec) == a
