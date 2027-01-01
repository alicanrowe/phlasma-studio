"""What the blind set found (docs/benchmarks/breakit_blind2.md): each fix on a sibling of the case, and the correct part next to it that must still pass."""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
pytest.importorskip("build123d")
pytest.importorskip("ezdxf")
from build123d import Axis, Box, Cylinder, Pos, Rot, fillet  # noqa: E402

from phlasma.cad import buildable as BD, generator_contract as GC, lasercut as LC, screw_jack as SJ, sheetmetal as SM, spur_gear as SG  # noqa: E402
from phlasma.cad.mech import Mech  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402


def quiet(*a, **k):
    pass


@pytest.mark.parametrize("verb", sorted(GC.GRIDS))
def test_every_generator_refuses_a_requirement_it_does_not_read(verb, tmp_path):
    import importlib
    import json
    base, grid = GC.GRIDS[verb]
    if isinstance(base, str):
        base = json.load(open(os.path.join(GC.ROOT, base)))
    req = {**base, **{k: v[0] for k, v in grid.items()}, "max_weight_kg": 1}
    mod = "phlasma.request.run" if verb == "make" else f"phlasma.cad.{verb}"
    with pytest.raises(BadJob, match="max_weight_kg"):
        getattr(importlib.import_module(mod), verb)(req, str(tmp_path), quiet)


def test_inside_corners_a_mill_can_and_cannot_cut():
    block, n = Box(60, 50, 26), lambda s: [b for _, b, _ in BD.sharp_inside_corners(s)]
    pocket = Box(40, 30, 20)
    assert n(block - Pos(0, 0, 3.01) * pocket) == [True] * 4                                     # blind pocket
    assert n(block - Pos(0, 0, 3.01) * fillet(pocket.edges().filter_by(Axis.Z), 5)) == []
    assert n(block - Box(20, 20, 40)) == [False] * 4                                            # window right through: broach or wire
    assert n(block - Pos(20, 0, 10) * Box(40, 60, 20)) == []                                    # a step
    assert n(block - Pos(0, 0, 10) * Box(20, 60, 20)) == []                                     # an open slot
    assert n(block - Pos(0, 0, 10) * Box(8, 60, 20) - Pos(0, 0, 0) * Box(20, 60, 6)) == []      # a T slot
    assert n(block - Pos(20, 15, 10) * Box(30, 30, 20)) == []                                   # a corner notch: cut from either open side it comes out sharp
    hub = Cylinder(20, 20) - Cylinder(8, 30) - Pos(8, 0, 0) * Box(6, 5, 30)
    assert not any(n(hub))                                                                       # a broached keyway is not called a blind pocket


def _pair(shaft, housing, **kw):
    m = Mech("m")
    m.add("housing", shape=housing, process="milled")
    m.add("shaft", shape=shaft, process="turned", **kw)
    m.revolute("spin", "housing", "shaft")
    m.fit("shaft", "housing", 0.02, 0.15, "running fit")
    return m.check_assembly()["pass"]


def test_a_shaft_locked_in_a_one_piece_housing():
    ring, rod = Box(60, 60, 20) - Cylinder(10.05, 30), Cylinder(10, 60)
    top, low = Pos(0, 0, 15) * Cylinder(15, 8), Pos(0, 0, -15) * Cylinder(15, 8)
    assert _pair(rod, ring) and _pair(rod + top, ring) and _pair(rod + low, ring)
    assert not _pair(rod + top + low, ring)
    assert _pair(rod + top + low, ring - Pos(20, 0, 0) * Box(40, 20.1, 30))                      # open on one side: it goes in sideways
    assert _pair(rod + top + low, ring, captive=True)


def test_speed_limits_of_teeth_and_screws():
    assert SG.max_speed_ms(7) == pytest.approx(23.85, abs=0.05) and SG.max_speed_ms(12) == pytest.approx(115 ** 2 / 200)
    # pinned steel bar, 7.5 mm, 1 m: f = (pi / 2) sqrt(E / rho) (d / 4) / L^2
    assert SJ.critical_rpm(7.5, 1000, 207, "pinned") == pytest.approx(60 * math.pi / 2 * math.sqrt(207e9 / 7850) * 0.001875, rel=1e-9)


def test_long_light_jack_is_refused_for_whip(tmp_path):
    with pytest.raises(BadJob, match="whip"):
        SJ.screw_jack({"load_n": 2, "stroke_mm": 2500, "speed_mm_s": 60}, str(tmp_path), quiet)
    SJ.screw_jack({"load_n": 20, "stroke_mm": 300, "speed_mm_s": 20}, str(tmp_path), quiet)


def _sm(segments, r=2.0, **k):
    return {"t": 2.0, "w": 40.0, "material": "5052-H32", "segments": segments, "bends": [{"angle": 90, "r": r}] * (len(segments) - 1), **k}


def test_sheet_metal_radius_channel_and_keys():
    assert SM.min_radius("6061-T6", 3.175)[0] == pytest.approx(3.175 * (1 + 0.5 * (0.125 - 0.064) / 0.064))
    assert SM.min_radius("6061-T6", 0.128 * 25.4)[0] == pytest.approx(1.5 * 0.128 * 25.4)
    assert not SM.checks(_sm([60, 20, 60]))["channel_depth"]["pass"]
    assert SM.checks(_sm([60, 20, 15]))["channel_depth"]["pass"]                                 # bend the short leg first
    assert SM.checks(_sm([30, 60, 30]))["channel_depth"]["pass"]
    with pytest.raises(ValueError, match="requirements"):
        SM.checks(_sm([30, 60, 30], requirements=[]))


def test_cut_nest_thin_strip_and_second_try(tmp_path):
    rect = lambda w, h: [[0, 0], [w, 0], [w, h], [0, h]]
    slot = lambda y: [[20, y], [60, y], [60, y + 10], [20, y + 10]]
    job = lambda y, **s: {"sheet": {"w_mm": 300, "h_mm": 200, **s}, "parts": [{"name": "p", "outline": rect(100, 60), "holes": [slot(y)]}]}
    run = lambda j: LC.cut_nest(j, str(tmp_path), quiet)["checks"]
    assert not run(job(1.2, thickness_mm=3))["webs"]["pass"] and run(job(3, thickness_mm=3))["webs"]["pass"]
    assert "skipped" in run(job(1.2))["webs"]
    assert run({"sheet": {"w_mm": 300, "h_mm": 200, "margin_mm": 5}, "gap_mm": 5, "parts": [{"name": "p", "qty": 2, "outline": rect(140, 189)}]})["all_parts_placed"]["pass"]


def test_quarter_inch_hole_in_quarter_inch_plate_reads_its_true_size():
    import numpy as np
    for d in (3.0, 6.35, 20.0):
        a = np.linspace(0, 2 * np.pi, 65)
        assert BD.hole_width(np.c_[d / 2 * np.cos(a), d / 2 * np.sin(a)]) == pytest.approx(d, abs=1e-6)


def test_stack_all_one_way_only_when_said():
    from phlasma.cad.gdt import chain_stack
    links = [{"name": "a", "nominal": 10, "tol": 0.1}, {"name": "b", "nominal": 5, "tol": 0.1}]
    with pytest.raises(BadJob, match="sign"):
        chain_stack({"links": links, "min_gap": 0})
    assert chain_stack({"links": [{**k, "sign": 1} for k in links], "max_gap": 15.3})["pass"]
    assert chain_stack({"links": links, "limit": 0.3})["pass"]


def test_check_and_design_do_not_drop_what_the_job_states(tmp_path):
    from phlasma.cad import verbs as VB
    job = {"name": "q", "units": "mm", "kind": "machine", "parts": [{"name": "a", "material": "aluminium", "tree": {"prim": "box", "size": [40, 40, 5]}}]}
    ask = lambda t: VB.check({**job, "requirements": [{"type": "bbox", "size_mm": [40, 40, t]}]}, str(tmp_path), quiet)["checks"]
    assert ask(5)["bbox_1"]["pass"] and not ask(6)["bbox_1"]["pass"]
    with pytest.raises(BadJob, match="tolerence"):
        VB.design({"parts": {}, "tolerence": {}}, str(tmp_path), quiet)


def test_a_negative_nominal_states_the_direction_of_a_link():
    from phlasma.cad import gdt
    links = [{"name": "housing", "nominal": 50, "tol": .1}, {"name": "spacer", "nominal": -49.5, "tol": .1}]
    r = gdt.chain_stack({"name": "g", "min_gap": 0.2, "links": links})
    assert r["pass"] and abs(r["nominal_gap"] - 0.5) < 1e-9
