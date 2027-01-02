import math

import numpy as np
import pytest

from phlasma.garment.parts import Garment, Seam, bounds, core, y2
from phlasma.garment.parts.block import BlockParams, back_yoke, front, grown_on_front
from phlasma.garment.parts.collar import CollarParams, collar_leaf, collar_stand, neck_full, outer_needed
from phlasma.garment.parts.lapel import LapelParams, fold_points, lapel, lapel_folded
from phlasma.garment.pattern import build

BP = BlockParams()
FRONT = {s: front(BP, side=s) for s in "LR"}
NB, NF = back_yoke(BP).length("neck"), FRONT["L"].length("neck")
DEFAULT = dict(L=LapelParams.left(), R=LapelParams.right())


def draw(rng, cls, **k):
    return cls(**{n: rng.uniform(*b) for n, b in bounds(cls).items()}, **k)


def collar(cp=None, nb=NB, nf=NF):
    cp = cp or CollarParams()
    s = collar_stand(cp, nb, nf)
    return s, collar_leaf(cp, s)


def check_outline(p):
    """Clean, no kink inside an edge, segments no longer than 20 mm."""
    assert p.problems() == []
    for k, e in p.edges.items():
        d = np.diff(e, axis=0)
        n = np.linalg.norm(d, axis=1)
        assert n.max() <= 20.0 + 1e-6 and (len(n) == 1 or n.min() >= 2.0), k
        if len(d) > 1:
            c = (d[1:] * d[:-1]).sum(1) / (n[1:] * n[:-1])
            assert c.min() > math.cos(math.radians(25)), k


def angle(p, c, q):
    u, v = np.asarray(p) - c, np.asarray(q) - c
    return math.degrees(math.acos(u @ v / np.linalg.norm(u) / np.linalg.norm(v)))


def photo(side, xy):
    """Job frame -> photo (u, d)."""
    return np.array([(BP.cf - abs(xy[0])) * (1 if side == "L" else -1), BP.neck_y - xy[1]])


def test_collar_edges_and_lengths():
    s, l = collar()
    assert list(s.edges) == ["neck", "front", "roll", "cb"] and list(l.edges) == ["roll", "cb", "outer", "front"]
    assert (s.name, s.base, l.name, l.base) == ("collar_stand_L", "collar", "collar_fall_L", "collar_fall")
    assert s.length("neck") == pytest.approx(NB + NF, abs=1e-6)
    i = np.abs(core.arclen(s.edges["neck"]) - NB).min()
    assert i < 1e-6                                                         # a vertex on the shoulder seam
    assert l.length("roll") == pytest.approx(s.length("roll"), abs=1e-9)
    assert s.length("roll") < s.length("neck")


def test_collar_matches_the_photo():
    s, l = collar()
    lo, hi = y2.PHOTO["collar_back_height"]
    assert lo <= s.length("cb") <= hi and l.length("cb") > s.length("cb")
    assert l.length("front") == pytest.approx(y2.PHOTO["collar_front_edge"], abs=y2.READ_ERR)
    tip = l.edges["front"][0]
    assert angle(l.edges["outer"][-2], tip, l.edges["front"][-1]) == pytest.approx(65, abs=8)     # tip angle read by eye off the crop
    # laid out level from the gorge the point reaches the photo's |u| on the right; the left one is foreshortened (106 mm across)
    reach = {k: math.dist(y2.PHOTO["gorge_" + k], y2.PHOTO["collar_tip_" + k]) for k in "LR"}
    assert reach["R"] == pytest.approx(l.length("front"), abs=y2.READ_ERR) and reach["L"] < l.length("front")


def test_leaf_is_long_enough_outside_to_lie_on_the_shoulders():
    cp = CollarParams()
    s, l = collar(cp)
    assert l.length("outer") >= outer_needed(cp, s.length("roll")) > s.length("roll") + 40
    wide = collar(CollarParams(spread=0.4))[1]
    assert wide.length("outer") > l.length("outer") + 10 and wide.length("roll") == pytest.approx(l.length("roll"))


def test_collar_wraps_at_full_ring_scale():
    cp = CollarParams()
    s, l = collar(cp)
    full = s.spec["neck_full_mm"]
    assert full == pytest.approx(neck_full(cp, NB + NF), abs=1e-3)
    th = (NB + NF) / full * math.pi                                         # where the placer puts the gorge
    assert cp.neck_r * math.sin(th) == pytest.approx(cp.gorge_gap, abs=0.1)
    assert l.edges["front"][0][0] / l.spec["neck_full_mm"] < 1              # tips start short of centre front


def test_collar_box_is_clean():
    rng = np.random.default_rng(1)
    for _ in range(200):
        s, l = collar(draw(rng, CollarParams), rng.uniform(85, 125), rng.uniform(105, 170))
        check_outline(s)
        check_outline(l)
        assert l.length("roll") == pytest.approx(s.length("roll"), abs=1e-9)
        assert l.outline()[:, 0].max() < l.spec["neck_full_mm"]


@pytest.mark.parametrize("side", "LR")
def test_lapel_sits_on_the_roll_line(side):
    p, f = lapel(DEFAULT[side], FRONT[side]), FRONT[side]
    check_outline(p)
    assert p.name == "lapel_" + side and p.side == side and list(p.edges) == ["roll", "outer", "top", "gorge"]
    assert np.allclose(p.edges["roll"], f.edges["roll"][::-1], atol=1e-9)
    assert p.spec["glue_to"] == ["front_" + side] and np.allclose(p.spec["fold"], p.edges["roll"][[0, -1]])
    assert p.polygon().intersection(f.polygon()).area < 1e-6                # flat it lies beyond the roll line
    assert p.length("outer") == pytest.approx(DEFAULT[side].outer, abs=0.1) and p.length("top") == pytest.approx(DEFAULT[side].top, abs=0.1)
    assert 0 < p.length("gorge") <= 6
    assert grown_on_front(f, p).problems() == []


@pytest.mark.parametrize("side", "LR")
def test_folded_lapel_lands_on_the_photo(side):
    p, f = lapel(DEFAULT[side], FRONT[side]), FRONT[side]
    F = lapel_folded(p)
    assert F.area == pytest.approx(p.polygon().area) and F.difference(f.polygon()).area < 1.0
    tip = photo(side, fold_points(p, p.edges["top"][0]))
    assert np.linalg.norm(tip - y2.PHOTO["lapel_tip_" + side]) < 10.0
    assert p.length("top") + p.length("gorge") == pytest.approx(y2.PHOTO["lapel_top_edge"], abs=y2.READ_ERR)
    if side == "L":
        assert p.length("outer") == pytest.approx(y2.PHOTO["lapel_edge_L"], abs=2 * y2.READ_ERR)


def test_only_the_left_lapel_has_the_zip():
    L, R = (lapel(DEFAULT[s], FRONT[s]) for s in "LR")
    z = [l for l in L.lines if l.kind == "zip"]
    assert len(z) == 1 and not [l for l in R.lines if l.kind == "zip"] and R.length("outer") < L.length("outer")
    B, tip = L.edges["roll"][-1], L.edges["top"][0]
    assert np.linalg.norm(z[0].pts[0] - B) < 15 and 15 < np.linalg.norm(z[0].pts[-1] - tip) < 35


def test_lapel_box_is_clean():
    rng = np.random.default_rng(2)
    for i in range(200):
        s = "LR"[i % 2]
        check_outline(lapel(draw(rng, LapelParams, zip=s == "L"), FRONT[s]))


def test_lapel_on_random_fronts_rarely_impossible():
    rng = np.random.default_rng(3)
    bad = n = 0
    while n < 200:
        s = "LR"[n % 2]
        try:
            f = front(draw(rng, BlockParams), side=s)
        except ValueError:
            continue                                                        # the block's own limit, not the lapel's
        n += 1
        try:
            check_outline(lapel(draw(rng, LapelParams, zip=s == "L"), f))
        except ValueError:
            bad += 1
    assert bad < 10


def test_impossible_lapel_says_so():
    f = front(BP)
    f.edges["roll"] = core.polyline((616, -380), (535, -95))
    with pytest.raises(ValueError, match="do not make a lapel"):
        lapel(LapelParams(top=72, outer=215), f)


def test_pieces_mesh_and_seams_pair():
    s, l = collar()
    g = Garment("t").add(FRONT["L"], lapel(DEFAULT["L"], FRONT["L"]), s, l)
    t = NB / (NB + NF)
    g.sew(Seam("front_L", "roll", "lapel_L", "roll"), Seam("collar_stand_L", "roll", "collar_fall_L", "roll", b0=0, b1=1),
          Seam("collar_stand_L", "neck", "front_L", "neck", a0=t, a1=1))
    assert g.problems() == []
    m = build(g.to_job(), h=0.015, log=lambda *a, **k: None)
    assert all(len(q["tris"]) > 20 for q in m["meshes"])
    assert all(r["na"] == r["nb"] for r in m["seam_report"])
