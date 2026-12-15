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


def test_production_kit_solids_are_valid():
    h = S.hull([(100, 3, 3, 3, 0), (0, 60, 40, 24, 0), (-100, 3, 3, 3, 0)])
    assert h.is_valid and h.volume > 0 and len(h.faces()) >= 2          # back and belly meet at a real chine edge
    ring, zin, zout, r_out = S.shroud(100.0, 120.0)
    assert ring.is_valid and zin > 0 > zout and r_out > 100.0
    fu = S.fan_unit(100.0, 120.0, boss=(1,))
    assert fu["pod"].is_valid and len(fu["vanes"]) == 7 and all(v.is_valid for v in fu["vanes"]) and len(fu["boss"]) == 1
    r = S.rotor(r=96.0, blades=5)
    assert r["spinner"].is_valid and len(r["blades"]) == 5
    w = S.wheel()
    assert w["tyre"].is_valid and w["hub"].is_valid


def test_paint_cuts_a_mesh_cleanly_and_keeps_its_area():
    import numpy as np
    import trimesh
    from phlasma.cad.finish import band
    from phlasma.cad.mech_render import painted
    box = trimesh.creation.box((100, 40, 20))
    regs = painted(box, ("paint", (0.5, 0.5, 0.5)), [(band(0, 0.0, 10.0), ("paint", (1, 0, 0)))])
    area = lambda V: float(np.linalg.norm(np.cross(V[1::3] - V[0::3], V[2::3] - V[0::3]), axis=1).sum() / 2)
    stripe = [r for r in regs if r[2][1] == (1, 0, 0)]
    assert len(stripe) == 1 and abs(area(stripe[0][0]) - 10 * 2 * (40 + 20)) < 1e-6
    assert abs(sum(area(r[0]) for r in regs) - box.area) < 1e-6
