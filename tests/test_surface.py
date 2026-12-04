from phlasma.cad import surface as S


def test_body_wing_duct_are_valid_solids():
    st = [(100, 4, 4, 0, 2), (0, 60, 40, 0, 2.4), (-100, 8, 8, 0, 2)]
    assert S.body(st).is_valid and S.body(st).volume > 0
    w = S.wing([dict(y=0, x_le=0, chord=200), dict(y=400, x_le=-100, chord=90, twist=-3)])
    assert w.is_valid and w.volume > 0
    d, r = S.duct()
    assert d.is_valid and r > 0


def test_groove_follows_the_skin_and_is_shallow():
    st = [(100, 4, 4, 0, 2), (0, 60, 40, 0, 2.4), (-100, 8, 8, 0, 2)]
    g = S.groove(lambda s: S.body(st, s), 0.0, width=1.0, depth=0.5)
    assert 0 < g.volume < 2000
