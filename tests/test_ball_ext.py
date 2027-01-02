"""ball_ext: rounds built from the ball's own path. Truth is a closed form (Pappus) or the plain distance from the old edge; the kernel's own fillet is a second opinion where it can do the edge."""
import math

import pytest
from build123d import Box, Cylinder, Pos, Vertex, fillet

from phlasma.cad import ball_ext as B
from phlasma.cad import kernel_ext as KX

SQ = 1 - math.pi / 4
G = (.5 - math.pi / 4 * (1 - 4 / (3 * math.pi))) / SQ          # the middle of the sliver, in radii from each wall


def sound(s):
    assert KX.faults(s) == [] and KX.sound_file(s) == []


def near(s, p):
    return [e for e in s.edges() if e.distance_to(Vertex(*p)) < 1e-6]


def test_straight_edge_is_a_true_cylinder():
    b = Box(40, 20, 10).solids()[0]
    n, info = B.roll(b, near(b, (0, 10, 5)), 2)
    sound(n)
    assert b.volume - n.volume == pytest.approx(SQ * 4 * 40, rel=1e-9)
    assert -info["volume"] == pytest.approx(SQ * 4 * 40, rel=5e-3)
    assert sorted(f.geom_type.name for f in n.faces()) == ["CYLINDER"] + ["PLANE"] * 6


def test_closed_edge_is_a_torus():
    c = Cylinder(15, 10).solids()[0]
    n, _ = B.roll(c, near(c, (-15, 0, 5)), 2)
    sound(n)
    assert c.volume - n.volume == pytest.approx(SQ * 4 * 2 * math.pi * (15 - 2 * G), rel=1e-4)


def test_inside_corner_adds_and_agrees_with_the_kernel():
    s = (Box(60, 60, 10) + Pos(0, 0, 15) * Cylinder(12, 20)).solids()[0]
    es = near(s, (-12, 0, 5))
    n, info = B.roll(s, es, 3)
    sound(n)
    want = SQ * 9 * 2 * math.pi * (12 + 3 * G)
    assert n.volume - s.volume == pytest.approx(want, rel=1e-4) and info["volume"] > 0
    assert n.volume == pytest.approx(fillet(es, 3).volume, rel=1e-6)


def test_edge_that_touches_a_taller_boss():
    """a bar as wide as the boss it runs into: the edge fades out of the boss in a tangent, and the boss stands over its last stretch"""
    s = (Pos(30, 0, 5) * Box(60, 30, 10) + Pos(0, 0, 8) * Cylinder(15, 16)).solids()[0]
    n, _ = B.roll(s, near(s, (30, 15, 10)), .5)
    sound(n)
    assert min(f.distance_to(Vertex(30, 15, 10)) for f in n.faces()) == pytest.approx(.5 * (math.sqrt(2) - 1), abs=1e-6)


def test_wall_just_as_high_as_the_round():
    """a pad 0.5 high on a plate, rounded 0.5: its wall is used up and the plate meets the round"""
    s = (Box(40, 40, 10) + Pos(0, 0, 5.25) * Cylinder(10, .5)).solids()[0]
    n, _ = B.roll(s, near(s, (-10, 0, 5.5)), .5)
    sound(n)
    assert s.volume - n.volume == pytest.approx(SQ * .25 * 2 * math.pi * (10 - .5 * G), rel=1e-3)
    assert not [f for f in n.faces() if f.geom_type.name == "CYLINDER"]


def test_refusals_say_why():
    b = Box(40, 4, 10).solids()[0]
    with pytest.raises(B.NoRoll):
        B.roll(b, near(b, (0, 2, 5)), 5)
    with pytest.raises(B.NoRoll):
        B.roll(b, [*near(b, (0, 2, 5)), *near(b, (0, -2, -5))], 1)          # two edges that are not one run


def test_triangles_back_to_back_cancel_but_a_hole_stays():
    import numpy as np

    from phlasma.cad._occ import _back_to_back
    f = np.array([[0, 1, 2], [3, 4, 5], [2, 1, 0], [6, 7, 8], [6, 7, 8]])
    assert _back_to_back(f).tolist() == [True, False, True, False, False]
