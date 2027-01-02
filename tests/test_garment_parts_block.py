import dataclasses

import numpy as np
import pytest
from shapely.geometry import LineString, Point

from phlasma.garment.parts import Garment, Notch, Part, Seam, bounds, polyline
from phlasma.garment.parts import y2
from phlasma.garment.parts.block import BlockParams, back_lower, back_yoke, front, grown_on_front
from phlasma.garment.parts.hem import HemParams, back_hem, front_hem
from phlasma.garment.pattern import build

BP, HP = BlockParams(), HemParams()


def draw(bp, hp):
    return dict(yoke=back_yoke(bp), lower=back_lower(bp, hp), L=front(bp, hp, "L"), R=front(bp, hp, "R"))


def samples(n=200, seed=7):
    """Uniform in bounds; geometrically impossible ones come back as None."""
    rng = np.random.default_rng(seed)
    pick = lambda c: c(**{k: rng.uniform(*b) for k, b in bounds(c).items()})
    for _ in range(n):
        bp, hp = pick(BlockParams), pick(HemParams)
        try:
            yield bp, hp, draw(bp, hp)
        except ValueError:
            yield bp, hp, None


@pytest.fixture(scope="module")
def drawn():
    return list(samples())


def turns(E):
    d = np.diff(E, axis=0)
    a = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
    return np.degrees(np.abs(np.diff(a)))


def corner(part, e_in, e_out):
    """Inside angle where e_in ends and e_out starts (left part, counter-clockwise), degrees."""
    p, c, q = part.edges[e_in][-2], part.edges[e_in][-1], part.edges[e_out][1]
    u, v = p - c, q - c
    return np.degrees((np.arctan2(u[1], u[0]) - np.arctan2(v[1], v[0])) % (2 * np.pi))


def fake_lapel(f):
    """A plain quadrilateral beyond the roll of a LEFT front."""
    B, A = f.edges["roll"][0], f.edges["roll"][-1]
    u = (A - B) / np.linalg.norm(A - B)
    n = np.array([u[1], -u[0]])
    tip, N = A + 90 * n - 20 * u, A + 25 * n
    return Part("lapel_L", "lapel", dict(roll=polyline(A, B), outer=polyline(B, tip), top=polyline(tip, N), gorge=polyline(N, A)),
                allowance={"*": 8}, notches=[Notch("top", 0.5, "t"), Notch("roll", 0.5, "r")], spec=dict(fold=[list(A), list(B)]), layer=2)


def test_edge_names_and_order():
    p = draw(BP, HP)
    assert list(p["yoke"].edges) == ["cb", "yoke_seam", "armhole", "shoulder", "neck"]
    assert list(p["lower"].edges) == ["yoke_seam", "cb", "hem", "side", "armhole"]
    assert list(p["L"].edges) == list(p["R"].edges) == ["shoulder", "armhole", "side", "hem", "opening", "roll", "neck"]
    assert [q.name for q in p.values()] == ["back_yoke_L", "back_lower_L", "front_L", "front_R"]
    assert [q.base for q in p.values()] == ["back", "back", "front_main", "front_main"]
    assert p["R"].outline()[:, 0].max() < 0 and p["L"].spec["overlap_ramp_mm"] > 0 == p["R"].spec["overlap_ramp_mm"]


def test_defaults_match_chart_and_photo():
    p, tol = draw(BP, HP), y2.READ_ERR
    f, r = p["L"], p["R"].mirrored()
    near = lambda a, b, t=tol: np.linalg.norm(np.subtract(a, b)) <= t
    assert 2 * p["yoke"].edges["shoulder"][0][0] == pytest.approx(y2.CHART_40["shoulder"])
    assert p["yoke"].edges["cb"][0][1] - p["lower"].edges["cb"][-1][1] == pytest.approx(y2.CHART_40["length"])
    assert near(f.edges["roll"][0], y2.to_job(*y2.PHOTO["break_L"]))
    assert near(f.edges["roll"][-1], y2.to_job(*y2.PHOTO["gorge_L"]))
    assert near(r.edges["roll"][-1], y2.to_job(*y2.PHOTO["gorge_R"], "R"))
    for q, s in ((f, "L"), (r, "R")):                              # both rolls run through the bottom of the V
        assert LineString(q.edges["roll"]).distance(Point(y2.to_job(*y2.PHOTO["v_bottom"], s))) < tol
    assert f.edges["opening"][0][0] == pytest.approx(BP.cf - y2.PHOTO["left_edge_u"])
    assert near(f.edges["shoulder"][0], (449.1, 20), 1) and near(f.edges["shoulder"][-1], (330, -19), 1)
    assert near(f.edges["side"][0], (275, -254.3), 1)
    hem = f.edges["hem"]
    assert hem[:, 1].min() == pytest.approx(y2.to_job(0, y2.PHOTO["hem_front_d"])[1])
    assert hem[0][1] == pytest.approx(y2.to_job(0, y2.PHOTO["hem_side_d"])[1])


def test_fronts_overlap_and_chest_adds_up():
    f, r = front(BP, HP, "L"), front(BP, HP, "R").mirrored()
    left_zip, right_zip = BP.cf + BP.zip_hem, BP.cf - BP.zip_hem
    assert r.edges["opening"][:, 0].min() > right_zip + 12
    back, lf, rf = p_width(back_lower(BP, HP)), left_zip - BP.side_x, right_zip - BP.side_x
    assert (2 * back + lf + rf) / 2 == pytest.approx(BP.cf) and BP.cf - y2.CHART_40["chest"] == pytest.approx(20)
    assert f.edges["side"][0][0] == BP.side_x


def p_width(lower):
    return lower.edges["side"][-1][0]


def test_random_samples_are_clean(drawn):
    assert sum(p is None for _, _, p in drawn) < 0.05 * len(drawn)
    for bp, hp, p in drawn:
        for q in (p or {}).values():
            assert q.problems() == [], (q.name, bp, hp)
            for k, e in q.edges.items():
                seg = np.linalg.norm(np.diff(e, axis=0), axis=1)
                assert seg.max() < 20.5 and seg.min() > 1.5, (q.name, k, seg.min(), seg.max())
                assert len(e) < 3 or turns(e).max() < 25, (q.name, k, turns(e).max(), bp, hp)


def test_seams_match_and_run_through(drawn):
    """Edges are polylines, so an end tangent is read off the first segment and lags the true curve by about half the turn at the
    next vertex, a little more where the curve is tightest at its end. So each joint may miss 180 deg by at most the turns at the
    vertices beside it, seam included (+1), and never by 15, which keeps clear of the mesher's 25 deg corner. The defaults stay within 8."""
    for bp, hp, p in [(BP, HP, draw(BP, HP))] + drawn:
        if p is None:
            continue
        for f in (p["L"], p["R"].mirrored()):
            y, b = p["yoke"], p["lower"]
            for a, c, k in ((y, f, "shoulder"), (b, f, "side"), (y, b, "yoke_seam")):
                assert a.length(k) == pytest.approx(c.length(k), rel=1e-6)
            sums = dict(arm_shoulder=corner(y, "armhole", "shoulder") + corner(f, "shoulder", "armhole"),
                        neck_shoulder=corner(y, "shoulder", "neck") + corner(f, "neck", "shoulder"),
                        underarm=corner(b, "side", "armhole") + corner(f, "armhole", "side"),
                        arm_yoke=corner(y, "yoke_seam", "armhole") + corner(b, "armhole", "yoke_seam"),
                        hem_side=corner(b, "hem", "side") + corner(f, "side", "hem"))
            near = dict(arm_shoulder=(y.edges["armhole"][-3:], f.edges["armhole"][:3]), neck_shoulder=(y.edges["neck"][:3], f.edges["neck"][-3:]),
                        underarm=(b.edges["armhole"][:3], f.edges["armhole"][-3:], b.edges["side"][-3:], f.edges["side"][:3]),
                        arm_yoke=(y.edges["armhole"][:3], b.edges["armhole"][-3:]),
                        hem_side=(b.edges["hem"][-3:], f.edges["hem"][:3], b.edges["side"][:3], f.edges["side"][-3:]))
            for k, s in sums.items():
                lag = sum(turns(e)[0] for e in near[k])
                assert abs(s - 180) < min(15.0, lag + 1.0), (k, s, lag, bp, hp)
                assert bp is not BP or abs(s - 180) < 8, (k, s)
            assert abs(corner(b, "cb", "hem") - 90) < 5 and abs(corner(y, "neck", "cb") - 90) < 5     # level at the centre back


def test_hem_corner_is_tangent():
    h = front_hem(HP, (275, -830.7), (600, -793.7))
    d = np.diff(h, axis=0)
    assert np.degrees(np.arctan2(d[-1][0], d[-1][1])) == pytest.approx(0, abs=6) and turns(h).max() < 15
    i = int(np.argmin(h[:, 1]))
    assert h[i] == pytest.approx((600 - HP.corner_w, -793.7 - HP.corner_h))
    b = back_hem(HP, (0, -858.7), (275, -830.7))
    assert b[0] == pytest.approx((0, -858.7)) and b[-1] == pytest.approx((275, -830.7)) and (np.diff(b[:, 1]) >= 0).all()
    with pytest.raises(ValueError):
        front_hem(HP, (275, -830), (340, -790))


def test_waist_and_flare_keep_the_side_seam():
    bp = dataclasses.replace(BP, waist=20.0, flare=15.0)
    b, f = back_lower(bp, HP), front(bp, HP)
    x = b.edges["side"][:, 0]
    assert x.min() == pytest.approx(bp.side_x - 20, abs=0.5) and x[0] == pytest.approx(bp.side_x + 15)
    assert np.allclose(b.edges["side"][::-1] * [-1, 1] + [2 * bp.side_x, 0], f.edges["side"])


@pytest.mark.parametrize("side", ["L", "R"])
def test_grown_on_front(side):
    f = front(BP, HP, "L" if side == "L" else "R")
    lap = fake_lapel(f if side == "L" else f.mirrored())
    lap = lap if side == "L" else lap.mirrored()
    g = grown_on_front(f, lap)
    assert list(g.edges) == ["shoulder", "armhole", "side", "hem", "opening", "outer", "top", "gorge", "neck"]
    assert g.problems() == [] and g.name == f.name and g.side == side and "fold" not in g.spec
    assert g.polygon().area == pytest.approx(f.polygon().area + lap.polygon().area, rel=1e-9)
    roll, = [l for l in g.lines if l.kind == "roll"]
    assert np.allclose(roll.pts, f.edges["roll"]) and [n.label for n in g.notches] == ["t"] and g.sa("outer") == 8 and g.sa("hem") == HP.allowance
    assert "roll" in f.edges and not f.lines                       # inputs untouched


def test_grown_on_front_refuses_a_wrong_lapel():
    f = front(BP, HP, "L")
    with pytest.raises(ValueError, match="coincide"):
        grown_on_front(f, fake_lapel(front(dataclasses.replace(BP, break_drop=300.0), HP)))
    with pytest.raises(ValueError, match="belong"):
        grown_on_front(f, fake_lapel(f).mirrored())


def test_body_meshes_and_seams_pair():
    p = draw(BP, HP)
    g = Garment("body").add(*p.values(), p["yoke"].mirrored(), p["lower"].mirrored())
    for s in "LR":
        g.sew(Seam(f"back_yoke_{s}", "shoulder", f"front_{s}", "shoulder"), Seam(f"back_lower_{s}", "side", f"front_{s}", "side"),
              Seam(f"back_yoke_{s}", "yoke_seam", f"back_lower_{s}", "yoke_seam"))
    g.sew(Seam("back_yoke_L", "cb", "back_yoke_R", "cb", b0=0, b1=1), Seam("back_lower_L", "cb", "back_lower_R", "cb", b0=0, b1=1))
    assert g.problems() == [] and max(abs(r["ease"]) for r in g.seam_report()) < 1e-3
    m = build(g.to_job(), h=0.015, log=lambda *a, **k: None)
    assert len(m["meshes"]) == 6 and all(len(q["tris"]) > 50 for q in m["meshes"]) and all(r["na"] == r["nb"] for r in m["seam_report"])
    for q in m["meshes"]:
        a, b, c = (q["uv"][q["tris"][:, i]] for i in range(3))
        area = 0.5 * np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]).sum()
        assert area == pytest.approx(q["piece"].area, rel=0.01)
