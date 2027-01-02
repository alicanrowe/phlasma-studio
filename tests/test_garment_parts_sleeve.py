import numpy as np
import pytest

from phlasma.garment.parts import Garment, bounds, y2
from phlasma.garment.parts.block import BlockParams, back_lower, back_yoke, front
from phlasma.garment.parts.epaulette import EpauletteParams, epaulette, epaulette_placement
from phlasma.garment.parts.sleeve import SleeveParams, cap_seams, sleeves
from phlasma.garment.pattern import build

ARM = dict(front=250.4, back_lower=170.9, yoke=76.8)      # the v34 armhole


def draw(sp, arm=ARM):
    return sleeves(sp, arm["front"], arm["back_lower"] + arm["yoke"])


def rand(cls, rng):
    return cls(**{k: float(rng.uniform(*b)) for k, b in bounds(cls).items()})


def body(bp=None):
    return [f(bp or BlockParams()) for f in (front, back_lower, back_yoke)]


def arm_of(parts):
    return dict(zip(("front", "back_lower", "yoke"), (p.length("armhole") for p in parts)))


def check_shape(p):
    for k, e in p.edges.items():
        d = np.diff(e, axis=0)
        s, a = np.linalg.norm(d, axis=1), np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
        assert 1.9 <= s.min() and s.max() <= 20, (p.name, k, s.min(), s.max())
        assert len(a) < 2 or np.degrees(np.abs(np.diff(a)).max()) < 25, (p.name, k)


def test_defaults_match_the_chart_and_the_photo():
    sp = SleeveParams()
    up, un = draw(sp)
    assert not up.problems() and not un.problems()
    assert list(up.edges) == ["cap_front", "cap_back", "back_seam", "cuff", "front_seam"]
    assert list(un.edges) == ["front_seam", "cuff", "back_seam", "cap_back", "cap_front"]
    assert np.allclose(up.edges["cap_back"][0], 0)
    shift = np.tan(np.radians(sp.bend)) * (600 - sp.elbow)                       # the bent arm axis at the cuff
    assert -np.interp(shift, *up.edges["cuff"].T) == pytest.approx(y2.CHART_40["sleeve"], abs=2)
    flat = (up.length("cuff") + un.length("cuff")) / 2
    assert 93 < flat < 93 * np.pi / 2                     # photo cuff reads 91-93 mm: between laid flat and a round tube
    z = {l.name: l for l in up.lines}["cuff_zip"]
    assert z.kind == "zip" and z.pull == "end" and 170 <= np.linalg.norm(z.pts[0] - z.pts[-1]) <= 180
    c = up.edges["cuff"]
    assert z.pts[-1][1] - np.interp(z.pts[-1][0], *c.T) == pytest.approx(12, abs=0.01)
    assert z.pts[-1][0] - c[0][0] < 30                    # beside the back seam


def test_lengths_are_exact():
    for ease in (0.0, 0.01, 0.03):
        sp = SleeveParams(cap_ease=ease)
        up, un = draw(sp)
        cap = sum(p.length(k) for p in (up, un) for k in ("cap_front", "cap_back"))
        assert cap == pytest.approx(sum(ARM.values()) * (1 + ease), abs=1e-6)
        for k in ("front_seam", "back_seam"):
            assert up.length(k) == pytest.approx(un.length(k), abs=1e-9)
        assert up.length("cuff") + un.length("cuff") == pytest.approx(sp.cuff, abs=1e-6)
        under = un.edges["cap_back"][0][0] - un.edges["cap_front"][-1][0]
        assert under + up.edges["cap_front"][0][0] - up.edges["cap_back"][-1][0] == pytest.approx(sp.bicep, abs=1e-6)


def test_no_elbow_bulge():
    """The tube only narrows from the underarm down, and the under sleeve stays narrower than the upper."""
    up, un = draw(SleeveParams())
    y = np.linspace(-155, -585, 80)
    x = lambda p, k: np.interp(y, *p.edges[k][np.argsort(p.edges[k][:, 1])][:, ::-1].T)
    wu, wn = x(up, "front_seam") - x(up, "back_seam"), x(un, "back_seam") - x(un, "front_seam")
    assert np.diff(wu + wn).max() < 1e-6 and (wn < 0.75 * wu).all()


def test_cap_seams_cover_the_armhole_once_with_no_ease_under_the_arm():
    sp = SleeveParams()
    up, un = draw(sp)
    S = cap_seams(sp, up, un, ARM)
    ln = {"front_L": ARM["front"], "back_lower_L": ARM["back_lower"], "back_yoke_L": ARM["yoke"]}
    for n in ln:
        r = sorted((min(s.a0, s.a1), max(s.a0, s.a1)) for s in S if s.a == n)
        assert r[0][0] == 0 and r[-1][1] == 1 and all(p[1] == pytest.approx(q[0]) for p, q in zip(r, r[1:]))
    give = lambda s: abs(s.b1 - s.b0) * {"sleeve_L": up, "sleeve_under_L": un}[s.b].length(s.eb) - abs(s.a1 - s.a0) * ln[s.a]
    arm = [s for s in S if s.ea == "armhole"]
    assert all(abs(give(s)) < 1e-6 for s in arm if s.b == "sleeve_under_L")
    total = sum(ARM.values()) * sp.cap_ease
    head = sum(give(s) for s in arm if s.b == "sleeve_L" and 1.0 in s.notches)
    assert sum(map(give, arm)) == pytest.approx(total, abs=1e-6) and head > 0.7 * total


def test_200_random_samples_are_clean():
    rng, bad = np.random.default_rng(7), 0
    for _ in range(200):
        sp, ep = rand(SleeveParams, rng), rand(EpauletteParams, rng)
        arm = {k: v * rng.uniform(0.94, 1.1) for k, v in ARM.items()}
        try:
            up, un = draw(sp, arm)
            S = cap_seams(sp, up, un, arm)
        except ValueError:
            bad += 1
            continue
        for p in (up, un, epaulette(ep)):
            assert p.problems() == []
            check_shape(p)
        ln = {"front_L": arm["front"], "back_lower_L": arm["back_lower"], "back_yoke_L": arm["yoke"], "sleeve_L": up, "sleeve_under_L": un}
        for s in S:
            la = ln[s.a] if s.ea == "armhole" else ln[s.a].length(s.ea)
            r = abs(s.b1 - s.b0) * ln[s.b].length(s.eb) / (abs(s.a1 - s.a0) * la) - 1
            assert s.ease[0] <= r <= s.ease[1]
    assert bad <= 10


def test_meshes_with_the_real_block_both_sides():
    parts, sp = body(), SleeveParams()
    arm = arm_of(parts)
    up, un = draw(sp, arm)
    strap = epaulette_placement(EpauletteParams(), parts[0])
    g = Garment("t").add(*parts, up, un, strap["part"]).sew(*cap_seams(sp, up, un, arm))
    R = [p.mirrored() for p in g.parts.values()]
    g.add(*R).sew(*cap_seams(sp, g.parts["sleeve_R"], g.parts["sleeve_under_R"], arm)).notch()
    assert g.problems() == []
    m = build(g.to_job(), h=0.015, log=lambda *a, **k: None)
    assert all(len(q["tris"]) > 20 for q in m["meshes"])
    assert all(r["na"] == r["nb"] for r in m["seam_report"])


def test_epaulette_lies_on_the_front_beside_the_shoulder():
    ep, f = EpauletteParams(), body()[0]
    d = epaulette_placement(ep, f)
    p = d["part"]
    assert list(p.edges) == ["base", "lower", "tip", "upper"] and p.layer == d["layer"] == 2
    assert p.spec["glue_to"] == d["glue_to"] == ["front_L", "back_yoke_L"]
    assert p.polygon().difference(f.polygon().buffer(2.0)).area < 1.0
    assert p.length("base") == pytest.approx(ep.width)
    g = Garment("t").add(f, p).sew(d["seam"])
    assert g.problems() == []
    with pytest.raises(ValueError):
        epaulette_placement(EpauletteParams(length=118), body(BlockParams(shoulder=425, neck_half=110))[0])
