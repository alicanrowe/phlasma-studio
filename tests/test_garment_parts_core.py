import numpy as np
import pytest

from phlasma.garment.parts import Garment, Line, Part, Point, Seam, bounds, par, polyline
from phlasma.garment.parts import core, y2
from phlasma.garment.pattern import build


def rect(name, x0, w, h, **k):
    return Part(name, "back", dict(left=polyline((x0, h), (x0, 0)), bottom=polyline((x0, 0), (x0 + w, 0)),
                                   right=polyline((x0 + w, 0), (x0 + w, h)), top=polyline((x0 + w, h), (x0, h))), **k)


def two():
    g = Garment("t").add(rect("a_L", 0, 100, 200, allowance={"*": 10}), rect("b_L", 100, 60, 200, allowance={"*": 10}))
    return g.sew(Seam("a_L", "right", "b_L", "left"))


def test_cut_outline_has_the_allowance_of_each_edge():
    assert rect("a_L", 0, 100, 200, allowance={"*": 10}).cut_polygon().area == pytest.approx(120 * 220, rel=1e-3)
    c = rect("a_L", 0, 100, 200, allowance={"*": 10, "bottom": 30, "left": 0}).cut_polygon()
    assert c.bounds == pytest.approx((0, -30, 110, 210), abs=0.01)
    assert rect("a_L", 0, 100, 200, allowance={"*": 10}).mirrored().cut_polygon().area == pytest.approx(120 * 220, rel=1e-3)


def test_mirror_keeps_edges_and_passes_checks():
    p = rect("a_L", 0, 100, 200, spec=dict(fold=[[1, 2], [3, 4]], glue_to=["front_L"]), points=[Point("s", "snap", (20, 20), 10)])
    q = p.mirrored()
    assert q.name == "a_R" and list(q.edges) == list(p.edges) and not p.problems() and not q.problems()
    assert q.spec["fold"] == [[-1, 2], [-3, 4]] and q.spec["glue_to"] == ["front_R"] and q.points[0].xy == (-20, 20)
    assert np.allclose(q.mirrored().outline(), p.outline())


def test_seam_mismatch_is_reported():
    g = two()
    assert not g.problems()
    g.seams[0].b1 = 0.1
    assert "out of range" in g.problems()[0]


def test_bad_outlines_are_reported():
    p = rect("a_L", 0, 100, 200)
    p.edges["right"] = polyline((100, 0), (-50, 100), (100, 200))
    assert p.problems() == ["outline crosses itself"]
    p = rect("a_L", 0, 100, 200, lines=[Line("z", "zip", [[50, 50], [150, 50]])], points=[Point("s", "snap", (2, 20), 10)])
    assert len(p.problems()) == 2


def test_notches_meet_when_sewn():
    g = two().notch().notch()
    a, b = g.parts["a_L"].notches, g.parts["b_L"].notches
    assert len(a) == len(b) == 1
    assert np.allclose(g.parts["a_L"].at(a[0].edge, a[0].frac), g.parts["b_L"].at(b[0].edge, b[0].frac))


def test_job_meshes_and_seam_pairs_line_up():
    m = build(two().to_job(), h=0.02, log=lambda *a, **k: None)
    V = np.vstack([q["uv"] for q in m["meshes"]])
    A, B = V[m["pairs"][:, 0]], V[m["pairs"][:, 1]]
    assert len(A) > 5 and np.abs(A - B).max() < 1e-6


def test_par_needs_a_source():
    with pytest.raises(ValueError):
        par(1, 0, 2, "guess")
    with pytest.raises(ValueError):
        par(3, 0, 2, "assumed")


def test_photo_scale_agrees_with_the_chart():
    assert 435 * y2.MM_PER_PX == pytest.approx(y2.CHART_40["shoulder"], abs=2 * y2.READ_ERR)
    a, b = np.array(y2.PHOTO["right_zip_top"]), np.array(y2.PHOTO["right_zip_break"])
    assert np.linalg.norm(a - b) == pytest.approx(y2.PHOTO["lapel_edge_L"], abs=2 * y2.READ_ERR)   # the two zip halves mate


def test_sub_and_at():
    P = polyline((0, 0), (100, 0))
    assert core.length(core.sub(P, 0.25, 0.75)) == pytest.approx(50) and np.allclose(core.sub(P, 0.75, 0.25)[0], (75, 0))
