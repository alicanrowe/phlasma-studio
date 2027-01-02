import copy

import numpy as np
import pytest
from shapely.geometry import Point as SPoint

from phlasma.garment.parts import Garment, bounds, y2
from phlasma.garment.parts.block import BlockParams, front
from phlasma.garment.parts.core import length
from phlasma.garment.parts.lapel import LapelParams, lapel
from phlasma.garment.parts.pockets import BAGS, PocketParams, bag, check_placement, d_panel, front_lines, hand_welt, patch_pocket, pocket_flap, zip_lengths
from phlasma.garment.pattern import build

PH, TOL = y2.PHOTO, 2 * y2.READ_ERR


def job(u, d, side="L"):
    x, y = y2.to_job(u, d, side)
    return np.array([x if side == "L" else -x, y])


def fronts(pp):
    out = [front(BlockParams(), side=s) for s in "LR"]
    for f in out:
        f.lines += front_lines(pp, f)
    return out


def pieces(pp):
    return [d_panel(pp), patch_pocket(pp), pocket_flap(pp), hand_welt(pp, "L"), hand_welt(pp, "R")] + [bag(pp, w) for w in BAGS]


def line(part, name):
    return next(np.asarray(l.pts) for l in part.lines if l.name == name)


def sample(rng):
    return PocketParams(**{k: float(rng.uniform(lo, hi)) for k, (lo, hi) in bounds(PocketParams()).items()})


def worst_kink(P):
    a = np.diff(P, axis=0)
    a /= np.linalg.norm(a, axis=1)[:, None]
    return np.degrees(np.arccos(np.clip((a[1:] * a[:-1]).sum(1), -1, 1))).max() if len(a) > 1 else 0.0


def test_defaults_match_the_photo():
    pp = PocketParams()
    D, patch, flap = d_panel(pp), patch_pocket(pp), pocket_flap(pp)
    ring = D.polygon().exterior
    assert max(ring.distance(SPoint(job(*q))) for q in PH["d_panel"]) < y2.READ_ERR
    assert np.allclose(line(D, "d_zip"), [job(*q) for q in PH["d_zip"]], atol=1)
    x = [job(u, 0)[0] for u in PH["patch"]["u"]]
    assert patch.polygon().bounds == pytest.approx((x[1], job(0, PH["patch"]["bottom"])[1], x[0], patch.polygon().bounds[3]), abs=1)
    x = [job(u, 0)[0] for u in PH["flap"]["u"]]
    assert flap.polygon().bounds == pytest.approx((x[1], job(0, PH["flap"]["point"][1])[1], x[0], job(0, PH["flap"]["top"])[1]), abs=1)
    assert np.linalg.norm(np.array(flap.points[0].xy) - job(*PH["flap"]["snap"])) < y2.READ_ERR
    L, R = fronts(pp)
    assert np.allclose(line(L, "chest_zip_L"), [job(*q) for q in PH["chest_slant_zip"]], atol=1)
    assert np.allclose(line(R, "side_zip_R"), [job(*q, "R") for q in PH["side_zip_R"]], atol=1)
    z = line(R, "main_zip_R")
    want = [job(PH["main_zip_u"], PH["main_zip_bottom_d"], "R"), job(*PH["right_zip_break"], "R"), job(*PH["right_zip_top"], "R")]
    assert np.linalg.norm(z - want, axis=1).max() < y2.READ_ERR


def ends(w):
    return np.array([w.edges[k].mean(0) for k in ("top", "bottom")])


def test_welts_symmetric_by_default_and_as_read_on_request():
    read = {s: np.array([job(*q, s) for q in PH[f"welt_{s}"]]) for s in "LR"}
    sym = {s: ends(hand_welt(PocketParams(), s)) for s in "LR"}
    assert np.allclose(sym["L"] * [-1, 1], sym["R"])
    for s in "LR":                                                     # the residual stated in welt_line
        assert np.abs(sym[s] - read[s]).max(0) == pytest.approx((8.5, 4.0), abs=0.01)
        assert np.allclose(ends(hand_welt(PocketParams(welt_asym=1.0), s)), read[s], atol=0.01)
        assert hand_welt(PocketParams(), s).length("top") == pytest.approx(PH["welt_width"])


def test_random_samples_are_clean():
    rng = np.random.default_rng(3)
    for _ in range(200):
        pp = sample(rng)
        for p in pieces(pp):
            assert p.problems() == [], (p.name, pp)
            assert p.side == "R" or p.polygon().exterior.is_ccw
            for k, e in p.edges.items():
                seg = np.linalg.norm(np.diff(e, axis=0), axis=1)
                assert worst_kink(e) < 25 and 1.9 < seg.min() and seg.max() < 20.01, (p.name, k)


def test_zip_halves_are_equal():
    pp = PocketParams()
    L, R = fronts(pp)
    lap = lapel(LapelParams(outer=PH["lapel_edge_L"]), L)
    a, b = zip_lengths(L, R, lap)
    assert a == pytest.approx(b, abs=2.0)
    assert zip_lengths(front(BlockParams()), front(BlockParams(), side="R"), lap, pp) == pytest.approx((a, b))      # drawn when not there yet
    assert a == pytest.approx(length(line(L, "main_zip_L")) + lap.length("outer"))
    R2 = front(BlockParams(), side="R")
    R2.lines += front_lines(PocketParams(lapel_zip_len=170.0), R2)
    assert zip_lengths(L, R2, lap)[1] == pytest.approx(b - 17.0)
    lap = lapel(LapelParams(outer=200.0), L)                           # any other lapel: the coat passes its edge length on
    R3 = front(BlockParams(), side="R")
    R3.lines += front_lines(PocketParams(lapel_zip_len=lap.length("outer")), R3)
    a, b = zip_lengths(L, R3, lap)
    assert a == pytest.approx(b, abs=2.0)


def test_front_lines_lie_on_their_front():
    L, R = fronts(PocketParams())
    assert L.problems() == [] and R.problems() == []
    assert all(np.asarray(l.pts)[:, 0].max() < 0 for l in R.lines) and all(np.asarray(l.pts)[:, 0].min() > 0 for l in L.lines)
    for f, names in ((L, ["chest_zip_L"]), (R, ["side_zip_R"])):
        have = {l.name: l.kind for l in f.lines}
        for n in names:
            assert (have[n], have[f"slit_{n}"], have[f"box_{n}"]) == ("zip", "slit", "stitch")
        assert have[f"slit_welt_{f.side}"] == "slit"
    have = {l.name for l in d_panel(PocketParams()).lines}
    assert {"d_zip", "slit_d_zip", "stitch_d_zip_front", "stitch_d_zip_side", "stitch_D"} <= have


def test_default_placement_is_clean():
    pp = PocketParams()
    for f in fronts(pp):
        assert check_placement(f, pieces(pp)) == []
        assert check_placement(f, {p.name: p for p in pieces(pp)}) == []


def moved(p, dx, dy):
    q = copy.deepcopy(p)
    q.edges = {k: e + [dx, dy] for k, e in q.edges.items()}
    for l in q.lines:
        l.pts = np.asarray(l.pts) + [dx, dy]
    for s in q.points:
        s.xy = (s.xy[0] + dx, s.xy[1] + dy)
    return q


@pytest.mark.parametrize("name, dx, dy, says", [
    ("pocket_D_L", 25, 0, "pocket_D_L is not inside front_L"),
    ("pocket_welt_L", 0, 45, "from the D panel"),
    ("pocket_patch_L", 0, 20, "does not cover the open top"),
    ("pocket_patch_L", 10, 0, "not wider"),
    ("pocket_patch_L", 20, 0, "runs into pocket_patch_L"),
    ("pocket_flap_L", 20, 0, "runs into pocket_flap_L"),
    ("pocket_patch_L", -50, 0, "not on the D panel"),
    ("pocket_welt_L", 12, 0, "not hidden behind its welt"),
    ("bag_hand_L", 0, -80, "bag_hand_L is not inside front_L"),
    ("bag_chest_L", 0, -20, "does not open at its cut"),
    ("bag_side_R", -20, 0, "from main_zip_R"),
])
def test_bad_placement_is_caught(name, dx, dy, says):
    pp = PocketParams()
    L, R = fronts(pp)
    ps = [moved(p, dx, dy) if p.name == name else p for p in pieces(pp)]
    bad = check_placement(L if name.endswith("_L") else R, ps)
    assert any(says in m for m in bad), bad


def test_a_pocket_without_its_opening_is_caught():
    pp = PocketParams()
    for s in "LR":
        bad = check_placement(front(BlockParams(), side=s), pieces(pp))
        assert any("behind pocket_welt" in m for m in bad) and any("for bag_hand" in m for m in bad)


def test_bad_line_is_caught():
    L, _ = fronts(PocketParams(chest_u1=165.0))
    next(l for l in L.lines if l.name == "box_chest_zip_L").pts += [-70, 0]
    assert any("box_chest_zip_L is not inside" in m for m in check_placement(L, pieces(PocketParams())))


def test_impossible_requests_say_so():
    with pytest.raises(ValueError, match="no bag"):
        bag(PocketParams(), "D_L")
    with pytest.raises(ValueError, match="main zip bottom"):
        front_lines(PocketParams(main_zip_bottom_d=900.0), front(BlockParams()))


def test_pieces_mesh_and_lines_stay_on_their_own_piece():
    g = Garment("pockets").add(*[p for p in pieces(PocketParams()) if p.base != "bag"])
    j = g.to_job()
    m = build(j, h=0.015, log=lambda *a, **k: None)
    for M, p in zip(m["meshes"], g.parts.values()):
        V, T = M["uv"] * 1000, M["tris"]
        a, b = V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]
        area = 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
        assert area.min() > 0 and area.sum() == pytest.approx(p.polygon().area, rel=0.03), p.name
    keys = [(p["base"], p["side"]) for p in j["patterns"]]
    assert len(set(keys)) == len(keys)                                 # the renderer finds a line's piece by base + side
