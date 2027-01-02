"""A casting that shrinks on its mold (mold_shrink.py) against the two-ring solution, and the gate that reads it. Invented shapes; simulation only, nothing built."""
import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")

from phlasma.cad import mold_shrink as H                # noqa: E402

EPS, EC, EP = 5e-4, 10000.0, 2000.0


def ring(r0, r1, h):
    return trimesh.creation.annulus(r0, r1, h, sections=96)


def lame():
    """hoop tension at the bore of a ring 100..120 that shrinks by eps on a ring 88..100: Lame, plane stress; equal radial move at r = 100 (Timoshenko, Strength of Materials II, ch. VI)"""
    a, b, c, nc, np_ = 88.0, 100.0, 120.0, 0.2, 0.38
    uc = b / EC * ((c * c + b * b) / (c * c - b * b) + nc)
    up = b / EP * ((b * b + a * a) / (b * b - a * a) - np_)
    p = EPS * b / (uc + up)
    return p * (c * c + b * b) / (c * c - b * b)


def test_two_rings_give_the_textbook_stress():
    r = H.solve({"K1": ring(88, 100, 60)}, ring(100, 120, 60), {"eps": EPS, "E_MPa": EC, "cast_res": 5.0, "mold_res": 5.0, "force_scale_n": 200})
    assert r["max_tension_MPa"] == pytest.approx(lame(), rel=0.2), (r, lame())
    h = H.solve({"K1": ring(88, 100, 60)}, ring(100, 120, 60), {"eps": EPS, "E_MPa": EC, "cast_res": 5.0, "mold_res": 5.0, "force_scale_n": 200, "half": "y"})
    assert h["max_tension_MPa"] == pytest.approx(r["max_tension_MPa"], rel=0.1)


def halves(gap):
    k = ring(88, 100, 60)
    half = lambda s: trimesh.boolean.intersection([k, trimesh.creation.box([300, 200, 100], trimesh.transformations.translation_matrix([0, s * (100 + gap / 2), 0]))], engine="manifold")
    return {"K1": half(1), "K2": half(-1)}


def test_a_foam_strip_in_the_seam_lets_the_ring_close_and_a_glued_seam_does_not():
    q = {"eps": EPS, "E_MPa": EC, "cast_res": 6.0, "mold_res": 6.0, "force_scale_n": 200}
    hard = H.solve(halves(0.0), ring(100, 120, 60), q)["max_tension_MPa"]
    soft = H.solve(halves(0.0), ring(100, 120, 60), {**q, "foam": [{"a": "K1", "b": "K2", "t_mm": 3.0, "E_MPa": 0.3}]})["max_tension_MPa"]
    assert hard == pytest.approx(lame(), rel=0.25)
    assert soft < 0.5 * hard, (soft, hard)
    with pytest.raises(ValueError):
        H.solve(halves(0.0), ring(100, 120, 60), {**q, "foam": [{"a": "K1", "b": "K9", "t_mm": 3.0, "E_MPa": 0.3}]})


def test_the_gate_reads_the_solved_stress_and_refuses_another_stl():
    from phlasma.cad import mold_gates as MG
    q = {"margin": 1.25, "tensile_MPa": 1.38, "report": {"cases": {"design": {"max_tension_MPa": 2.0, "at_mm": [0, 0, 0]}}, "sha": {"K1": "a"}}}
    def flags(q, h):
        f, out = [], {}
        MG.shrink_gate({"shrink_fe": q}, out, lambda kind, where, msg: f.append(msg), h)
        return f
    assert len(flags(q, {"K1": "a"})) == 1 and len(flags(q, {"K1": "b"})) == 2
    q["report"]["cases"]["design"]["max_tension_MPa"] = 1.0
    assert flags(q, {"K1": "a"}) == []
