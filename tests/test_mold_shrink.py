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


AGES = {"h": [2.0, 6.0, 12.0], "eps": [3e-5, 1.2e-4, 2.5e-4], "E_MPa": [8000.0, 20000.0, 30000.0], "tensile_MPa": [0.4, 1.0, 1.5], "cast_C": [5.0, 2.0, 0.0], "mold_C": [4.0, 1.5, 0.0], "cte_cast": 1e-5, "cte_mold": 6.8e-5}
RINGS = {"cast_res": 5.0, "mold_res": 5.0, "force_scale_n": 50}


def lame_ages(a, share=0.0, tau=1.0):
    """the same two rings hour by hour: each step adds dp = (shrinkage of the outer ring against the inner one) b / (u_cast(E of that hour) + u_mold); the mold keeps all of its strain, the casting
    forgets a share of its stress. Written for a casting that is hypoelastic with one Maxwell branch; -> hoop tension at the bore after every step"""
    k = lambda nu, lo, hi, s: (hi * hi + lo * lo) / (hi * hi - lo * lo) + s * nu
    Cc, Cm = 100.0 * k(0.2, 100.0, 120.0, 1), 100.0 / EP * k(0.38, 88.0, 100.0, -1)
    p = lasting = relaxing = 0.0
    last, t0, out = 0.0, 0.0, []
    for h, e, E, Tc, Tm in zip(a["h"], a["eps"], a["E_MPa"], a["cast_C"], a["mold_C"]):
        x = (h - t0) / tau
        mis = e - a["cte_cast"] * Tc + a["cte_mold"] * Tm           # how much the casting wants to be smaller than the mold
        m = (1 - np.exp(-x)) / x
        Eeff = E * (1 - share) + E * share * m
        fade = np.exp(-x)
        # equal radial movement over the step: dmis b = dp_strain Cc/Eeff + (p_new - p) Cm, with p_new = lasting + fade relaxing + Eeff-strain
        old = lasting + fade * relaxing
        g = ((mis - last) * 100.0 - (old - p) * Cm) / (Cc / Eeff + Cm)
        lasting += g * E * (1 - share) / Eeff
        relaxing = fade * relaxing + g * E * share * m / Eeff
        p, last, t0 = lasting + relaxing, mis, h
        out.append(p * (120.0 ** 2 + 100.0 ** 2) / (120.0 ** 2 - 100.0 ** 2))
    return out


@pytest.mark.parametrize("relax", [None, {"share": 0.6, "tau_h": 5.0}])
def test_a_ring_followed_through_the_hours_gives_the_closed_form(relax):
    want = lame_ages(AGES, *((relax["share"], relax["tau_h"]) if relax else ()))
    assert min(want) > 0.05
    got = H.solve({"K1": ring(88, 100, 60)}, ring(100, 120, 60), {**RINGS, "ages": {**AGES, **({"relax": relax} if relax else {})}})["steps"]
    for w, g in zip(want, got):
        assert g["max_tension_MPa"] == pytest.approx(w, rel=0.2, abs=0.02), (want, got)


def test_one_hour_is_the_same_as_the_plain_model():
    one = {"h": [10.0], "eps": [EPS], "E_MPa": [EC], "tensile_MPa": [1.0], "cast_C": [0.0], "mold_C": [0.0]}
    a = H.solve({"K1": ring(88, 100, 60)}, ring(100, 120, 60), {**RINGS, "ages": one})
    assert a["max_tension_MPa"] == pytest.approx(H.solve({"K1": ring(88, 100, 60)}, ring(100, 120, 60), {**RINGS, "eps": EPS, "E_MPa": EC})["max_tension_MPa"], rel=0.02)


def test_a_core_freed_in_time_passes_and_the_planted_late_one_is_caught_before_the_release():
    """planted: the key comes out after the stress has passed the strength. The stress is gone afterwards, so a check that only looks at the end would pass it"""
    a = {"h": [2.0, 6.0, 12.0], "eps": [5e-5, 4e-4, 5e-4], "E_MPa": [8000.0, 20000.0, 30000.0], "tensile_MPa": [0.3, 0.5, 1.5], "cast_C": [0.0] * 3, "mold_C": [0.0] * 3}
    go = lambda at: H.solve(halves(0.0), ring(100, 120, 60), {**RINGS, "cast_res": 6.0, "mold_res": 6.0, "ages": {**a, "release": [{"at_h": at, "a": "K1", "b": "K2"}]}})
    early, late = go(2.0), go(12.0)
    assert late["steps"][-1]["max_tension_MPa"] < 0.3 * late["steps"][-2]["max_tension_MPa"]           # it does spring back
    assert late["tensile_MPa"] / late["max_tension_MPa"] < 1.25
    assert late["state"] == "before" or late["at_h"] < 12.0
    assert early["tensile_MPa"] / early["max_tension_MPa"] > 1.25, early


@pytest.mark.parametrize("bad", [{"h": [2.0, 1.0, 12.0]}, {"eps": [0.0, 1e-4]}, {"tensile_MPa": [1.0, 0.5, 1.5]}, {"mold_C": [0.0, float("nan"), 0.0]}, {"release": [{"at_h": 3.0, "parts": "K1"}]}, {"release": [{"at_h": 2.0}]}])
def test_bad_hours_are_refused(bad):
    with pytest.raises(ValueError):
        H.check_ages({**AGES, **bad})


def test_the_weight_of_a_block_hangs_on_what_holds_it():
    """a bar that stands on a plate under its own weight feels no tension; the same bar hanging from a ledge is pulled by rho g times the length under the ledge"""
    T = trimesh.transformations.translation_matrix
    plate = trimesh.creation.box([80, 80, 20], T([0, 0, -10]))
    a = {"h": [1.0], "eps": [0.0], "E_MPa": [20000.0], "tensile_MPa": [1.0], "cast_C": [0.0], "mold_C": [0.0]}
    rho = 2.3e6                                                     # a thousand times concrete: the numbers then stand clear of the solver's tolerance
    q = {"cast_res": 10.0, "mold_res": 10.0, "force_scale_n": 200}
    stand = H.solve({"BASE": plate}, trimesh.creation.box([40, 40, 200], T([0, 0, 100])), {**q, "ages": {**a, "weight": {"kg_m3": rho, "stands_on": "BASE"}}})
    assert stand["steps"][0]["p50_MPa"] < 0.05 * rho * 9.81e-9 * 200 and stand["max_tension_MPa"] < 0.5 * rho * 9.81e-9 * 200       # a little over the sampled points it stands on
    head = trimesh.boolean.union([trimesh.creation.box([40, 40, 200], T([0, 0, 100])), trimesh.creation.box([80, 40, 40], T([0, 0, 220]))], engine="manifold")
    posts = trimesh.util.concatenate([trimesh.creation.box([20, 40, 260], T([s * 30, 0, 70])) for s in (1, -1)] + [trimesh.creation.box([80, 40, 20], T([0, 0, -70]))])
    hang = H.solve({"BASE": trimesh.boolean.union(list(posts.split()), engine="manifold")}, head, {**q, "ages": {**a, "weight": {"kg_m3": rho, "stands_on": "BASE"}}})
    mid = rho * 9.81e-9 * 200
    assert hang["max_tension_MPa"] > 0.9 * mid and hang["steps"][0]["p50_MPa"] == pytest.approx(0.5 * mid, rel=0.35), (hang, mid)
    with pytest.raises(ValueError):
        H.solve({"BASE": plate}, head, {**q, "ages": {**a, "weight": {"kg_m3": rho, "stands_on": "^X"}}})


def test_the_gate_takes_the_strength_of_the_hour_and_notices_changed_inputs():
    from phlasma.cad import mold_gates as MG
    ages = {**AGES, "release": []}
    row = {"max_tension_MPa": 0.3, "tensile_MPa": 0.4, "at_mm": [0, 0, 0], "at_h": 2.0, "state": "after", "steps": [{}]}
    def flags(q):
        f = []
        MG.shrink_gate({"shrink_fe": q}, {}, lambda kind, where, msg: f.append(msg))
        return f
    q = {"margin": 1.25, "tensile_MPa": 9.9, "ages": ages, "report": {"input": {"margin": 1.25, "tensile_MPa": 9.9, "ages": ages}, "cases": {"design": row}}}
    assert flags(q) == []                                           # 0.4 / 0.3 = 1.33; the 9.9 MPa of the job is not used
    assert len(flags({**q, "report": {**q["report"], "cases": {"design": {**row, "max_tension_MPa": 0.35}}}})) == 1
    assert "another ages" in flags({**q, "ages": {**ages, "eps": [0.0, 0.0, 0.0]}})[0]
    assert "through the hours" in flags({**q, "ages": None})[0]



def test_weight_that_came_on_while_the_mix_was_soft_stays_on_the_mold_until_the_mold_lets_go():
    """a beam on two blocks and a prop: poured soft, the prop carries its share and the beam feels next to nothing; the prop taken out, the beam carries itself, M = q L^2 / 8"""
    T = trimesh.transformations.translation_matrix
    L, b_, h_ = 400.0, 40.0, 40.0
    beam = trimesh.creation.box([L + 40, b_, h_], T([0, 0, h_ / 2]))
    parts = {"S1": trimesh.creation.box([40, 40, 40], T([-L / 2, 0, -20])), "S2": trimesh.creation.box([40, 40, 40], T([L / 2, 0, -20])), "P1": trimesh.creation.box([320, 40, 40], T([0, 0, -20]))}
    rho = 2.3e5
    a = {"h": [0.1], "eps": [0.0], "E_MPa": [20000.0], "tensile_MPa": [9.0], "cast_C": [0.0], "mold_C": [0.0], "weight": {"kg_m3": rho, "stands_on": "^[SP]", "gel_MPa": 5.0}, "release": [{"at_h": 0.1, "parts": "^P"}]}
    before, after = H.solve(parts, beam, {"cast_res": 10.0, "mold_res": 10.0, "force_scale_n": 200, "ages": a})["steps"]
    bend = rho * 9.81e-9 * b_ * h_ * (L - 40) ** 2 / 8 / (b_ * h_ ** 2 / 6)           # clear span
    assert before["max_tension_MPa"] < 0.2 * bend
    assert 0.6 * bend < after["max_tension_MPa"] < 1.3 * bend, (after, bend)


def test_the_sides_of_a_seam_are_not_wet_even_if_the_casting_reaches_into_it():
    up = trimesh.transformations.translation_matrix
    cast = trimesh.creation.annulus(85, 101, 60, sections=96)       # a grid left it 1 mm too thick: it overlaps the mold, and the seam at z = 0 ends in it
    cast = trimesh.boolean.union([cast, trimesh.creation.annulus(85, 102.5, 1.0, sections=96)], engine="manifold")
    touching = {"S1": trimesh.creation.annulus(100, 112, 30, sections=96, transform=up([0, 0, 15])), "S2": trimesh.creation.annulus(100, 112, 30, sections=96, transform=up([0, 0, -15]))}
    apart = {**touching, "S1": trimesh.creation.annulus(100, 112, 28, sections=96, transform=up([0, 0, 16]))}
    for parts in (touching, apart):
        w = H.wet_points(cast, parts)
        assert {r["a"] for r in w} == {"S1", "S2"}
        assert all((np.abs(r["N"][:, 2]) < 0.1).all() for r in w)


def test_a_named_second_case_counts_like_the_design():
    from phlasma.cad import mold_gates as MG
    row = lambda s: {"max_tension_MPa": s, "tensile_MPa": 0.4, "at_mm": [0, 0, 0], "at_h": 2.0, "state": "after", "steps": [{}]}
    def flags(must):
        f = []
        MG.shrink_gate({"shrink_fe": {"margin": 1.25, "ages": AGES, "must_pass": must, "report": {"cases": {"design": row(0.1), "warm": row(0.39), "trial": row(5.0)}}}}, {}, lambda kind, where, msg: f.append(msg))
        return f
    assert flags([]) == [] and len(flags(["warm"])) == 1 and "0.39" in flags(["warm"])[0] and "not in" in flags(["cold"])[0]


def test_a_cord_left_squeezed_in_an_opened_seam_pulls_on_the_casting():
    """found on a real mold: sponge cord that the bolts held shut pushed the freed core apart, harder than the concrete could bear. Without the squeeze the same cord does nothing"""
    a = {"h": [1.0], "eps": [0.0], "E_MPa": [20000.0], "tensile_MPa": [0.2], "cast_C": [0.0], "mold_C": [0.0]}
    go = lambda s: H.solve(halves(0.0), ring(100, 120, 60), {**RINGS, "cast_res": 6.0, "mold_res": 6.0, "force_scale_n": 20, "ages": {**a, "release": [{"at_h": 1.0, "a": "K1", "b": "K2", "to": {"t_mm": 5.0, "E_MPa": 0.5, "squeeze_mm": s}}]}})["steps"][-1]["max_tension_MPa"]
    mean = 0.5 / 5.0 * 2.0 * 12 / 20                                # cord pressure x depth of the seam / wall
    assert go(0.0) < 1e-6 and go(2.0) > 0.8 * mean
