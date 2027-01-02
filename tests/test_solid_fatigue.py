"""solid_fatigue: laws against published tests (numbers and sources in docs/benchmarks/solid_fatigue.md), and the check on real parts through its public doors. Simulation only."""
import copy
import json
import math

import numpy as np
import pytest

from phlasma.cad import solid_fatigue as F
from phlasma.core.jobs import BadJob

# NACA TN 2639 tables 5-7 (https://archive.org/details/NASA_NTRS_Archive_19930083512), read from the page images 2 Jan 2027: nominal maximum stress, ksi, at LIVES, per mean stress and Kt (1.5, 2, 4, 5);
# first row: unnotched at zero mean stress. nan: no value or extrapolated there.
LIVES = [5e3, 1e4, 5e4, 1e5, 5e5, 1e6, 1e7]
X = math.nan
NACA = {
    "2024-T3": ("aluminium", 73, 0.56, [54, 50, 42, 34, 28, 24, 22], {
        0: [[42, 37.5, 28.5, 25.5, 18.5, 17, 16.5], [33, 29.5, 21, 16.5, 15, 14, 12], [21, 18, 12.5, 10, 8, 7.5, 7], [20, 17.5, 12.3, 11, 8, 7, 6.5]],
        10: [[50.5, 46, 37, 33, 27.5, 26, 24], [42, 38, 29, 25.5, 21.5, 21, 21], [28.5, 25, 20, 16, 15.5, 15, 15], [26.5, 23.5, 18, 16.5, 15, 14.8, 14.5]],
        20: [[57.5, 53, 43.5, 40, 34, 33, 32], [52, 48, 38, 34, 30, 30, 30], [35, 32, 27, 25, 25, 24, 24], [33, 31, 26, 25, 24.2, 24, 23.5]],
        30: [[61, 59, 51, 48.5, 44, 43, 41], [59, 56, 47, 43, 39.5, 39, 39], [45, 41, 36, 35, 34, 34, 34], [42.3, 40, 36, 34.7, 33.8, 33.3, 33]]}),
    "7075-T6": ("aluminium", 82, 0.49, [X, 53, 41, 35, 32.5, 32, 30], {
        0: [[47, 41, 31.5, 27.5, 22, 20, 17], [35, 31, 24, 20, 17.5, 16.5, 15.5], [20, 17, 13, 11, 8.5, 8, 7.5], [20, 16.5, 11.5, 10, 8, 7.3, 6]],
        10: [[54, 48, 36.5, 33, 28.5, 27, 24], [42, 38, 29.5, 26.5, 24.5, 23.5, 23], [27, 23, 18, 16, 15, 14, 14], [25, 21, 15.5, 15, 14, 14, 13.5]],
        20: [[60, 54.5, 41.5, 38.5, 34.5, 34, 32.5], [50, 46, 33, 32, 30, 29.5, 29.5], [33, 31, 25, 24, 23, 23, 23], [31, 28.5, 24.5, 23.7, 23, 22.7, 22.5]],
        30: [[65, 60, 48.5, 45, 41.5, 41, 40], [59.5, 53, 42, 39.5, 38.5, 38.5, 38.5], [42, 39, 34, 34, 33, 33, 33], [40, 38.5, 34.7, 34, 33.5, 33.5, 33.3]]}),
    "4130 normalized": ("steel", 117, 0.5, [X, 75, 65, 63, 55, 52, 47], {
        0: [[X, X, 55, 49.5, 40, 38.5, 35.5], [X, X, 44.5, 40, 33, 30, 27], [X, 45, 32, 27, 19, 16, 14], [X, 43, 30, 25, 16, 13, 10]],
        10: [[X, X, 65.5, 60, 48, 45.5, 44.5], [X, X, 54, 50, 41.5, 39, 37], [X, 52, 38, 34, 25, 23, 23], [X, 43.5, 33, 29.5, 23, 21, 20]],
        20: [[X, X, 74, 69, 58.5, 55, 52.5], [X, X, 65, 60, 50, 47, 45], [X, 58, 45, 41, 34, 34, 33], [X, 51, 39.5, 35, 31, 30.5, 30]],
        30: [[X, X, 80, 76.5, 66, 65, 61], [X, X, 72, 69, 58, 57, 57], [X, 64, 52, 49, 44, 44, 43], [X, 55, 45.5, 43, 40.5, 40, 39]]})}
KT = (1.5, 2.0, 4.0, 5.0)
RADIUS = [v * 25.4 for v in (0.76, 0.3175, 0.057, 0.03125)]  # mm, TN 2639, 2389, 2390
# NACA TN 2924 table II (https://archive.org/details/NASA_NTRS_Archive_19930083649): 76S-T61, bending and torsion; (torsion / bending, mean bending, mean torsion, amplitudes at 3e4 .. 1e8), ksi
BENDING = [47.7, 41, 31.6, 27.3, 24.7]
FINDLEY = [(0, 12, 0, [44.5, 36.5, 27.6, 24.7, 22.9]), (0, 30, 0, [39, 30, 20.8, 20.8, 20.8]), (0, 45, 0, [31.6, 25, 21.5, 20.7, 20.1]), (0.207, 0, 0, [45, 39.5, 31.3, 26.2, 23.4]),
           (0.5, 0, 0, [37.8, 32.5, 24.8, 20.2, 18.1]), (0.5, 12, 6, [35, 27, 22.2, 19.8, 18]), (0.5, 30, 15, [27.1, 21.3, 18.8, 17.7, 16.7]), (0.5, 45, 22.5, [24.2, 17.5, 15, 15, 15]),
           (0.732, 0, 0, [X, 28.1, 20.2, 17.1, 14.9]), (1.207, 0, 0, [22.8, 19.7, 15.15, 12.58, 11.51]), (math.inf, 0, 0, [29.5, 26, 20.8, 17.3, 15.9]),
           (math.inf, 0, 15, [28.2, 23.5, 17.6, 15, 14.3]), (math.inf, 0, 30, [27.4, 22.2, 15.7, 12.8, 12]), (math.inf, 0, 45, [29, 20.7, 12.2, 9, 8])]


def tensor(s, t=0.0):
    S = np.zeros((3, 3))
    S[0, 0], S[0, 1], S[1, 0] = s, t, t
    return S


def notched(mat, support):
    """predicted / true strength, for every test value: above 1 is unsafe"""
    fam, sut, m, plain, rows = NACA[mat]
    out = []
    for mean, kinds in rows.items():
        for kt, r, vals in zip(KT, RADIUS, kinds):
            n = F.support_factor(2 / r, sut * F.KSI, fam) if support else 1.0
            S = np.stack([[tensor(kt * v) for v in vals], [tensor(kt * (2 * mean - v)) for v in vals]])
            out += [(f * n / q, mat, mean, kt, N) for f, q, N in zip(plain, F.severity(np.nan_to_num(S), m, grid=False), LIVES) if f == f and q > 0 and vals[LIVES.index(N)] == vals[LIVES.index(N)]]
    return out


def multiaxial():
    out = []
    for ratio, sm, tm, amps in FINDLEY:
        for f, a in zip(BENDING, amps):
            if a == a:
                s, t = (0.0, a) if ratio == math.inf else (a, a * ratio)
                out.append(f / F.severity(np.stack([tensor(sm + s, tm + t), tensor(sm - s, tm - t)])[:, None])[0])
    return np.array(out)


# ---------------------------------------------------------------- laws
def test_rainflow_astm_example():
    """E1049-85 example, as printed in the COMSOL benchmark (amplitudes 20 15 40 45 40 30 MPa at 0.5 and one whole cycle, unit load 10 MPa): ranges 4 3 8 9 8 6 and 4"""
    got = F.rainflow([-2, 1, -3, 5, -1, 3, -4, 4, -2])
    assert sorted((b - a, c) for a, b, c in got) == [(3, 0.5), (4, 0.5), (4, 1.0), (6, 0.5), (8, 0.5), (8, 0.5), (9, 0.5)]
    assert sorted(((a + b) / 2, b - a, c) for a, b, c in got)[:2] == [(-1.0, 4.0, 0.5), (-0.5, 3.0, 0.5)]  # means -10 and -5 MPa there
    whole = F.rainflow(F.closed([-2, 1, -3, 5, -1, 3, -4, 4, -2]))
    assert sum(c for a, b, c in whole if b - a == 9) == 1.0 and all(c == int(c) for *_, c in whole)  # a repeated history has no open halves


def test_curves_are_the_printed_equations():
    d = F.FATIGUE["6061_T6"]
    law = F.mil_law(d)
    seq = law.strength(1e6) * 2 ** 0.63 / F.KSI
    assert 20.68 - 9.84 * math.log10(seq) == pytest.approx(6, abs=1e-3)
    assert F.mil_law(d, 99).strength(1e6) / law.strength(1e6) == pytest.approx(10 ** (-2.3263 * 0.48 / 9.84), rel=1e-3)
    assert math.exp(law.log_life(math.log(law.strength(3e5)))) == pytest.approx(3e5, rel=1e-6)
    assert all(q["family"] != "aluminium" or not F.mil_law(q).endless for q in F.FATIGUE.values())


def test_fkm_worked_example():
    """McKelvey, Lee, Barkey 2012, example 1, axial load: K_R 0.823, n 1.142, C_R 0.843, endurance limit 202 MPa"""
    c = 1 - F.COV * F.z_of(97.5)
    sut = c * 0.949 * 1400
    kr, n = F.roughness_factor(12, sut, "steel"), float(F.support_factor(1.825, sut, "steel"))
    assert (c, kr, n) == pytest.approx((0.843, 0.823, 1.142), abs=2e-3)
    assert 0.45 * sut / (2.598 / n + 1 / kr - 1) == pytest.approx(202, abs=1)


def test_multiaxial_naca_tn2924():
    r = multiaxial()
    assert len(r) == 69 and r.max() < 1.12 and r.min() > 0.66 and abs(np.median(r) - 0.95) < 0.02


def test_notched_naca_tn2639_and_default_factor():
    plain = [q for m in NACA for q in notched(m, False)]
    fkm = [q for m in NACA for q in notched(m, True)]
    assert len(plain) == 296
    assert max(plain)[0] == pytest.approx(1.18, abs=0.01) and max(fkm)[0] == pytest.approx(1.28, abs=0.01)
    assert F.DEFAULT_MIN_FACTOR >= max(max(fkm)[0], multiaxial().max())


def test_estimate_against_tests():
    """median fatigue limit of four steels (4130: TN 2639, 4340: MIL-HDBK-5G at 1e7 cycles) against 0.425 Rm; at 99 % it is unsafe by under the default factor"""
    true = {117 * F.KSI: 47 * F.KSI, **{d["sut"] * F.KSI: F.mil_law(d).strength(1e7) for k, d in F.FATIGUE.items() if k.startswith("4340")}}
    r = [F.estimate_law(s, "steel").strength(1e7) / t for s, t in true.items()]
    r99 = [F.estimate_law(s, "steel", 99).strength(1e7) / t for s, t in true.items()]
    assert max(r) < 1.35 and max(r99) < 1.1 and min(r) > 0.85


def test_severity():
    u = lambda *s: np.stack([tensor(*q) for q in s])[:, None]  # noqa: E731
    assert F.severity(u((100,), (-100,)))[0] == pytest.approx(100, rel=1e-3)
    assert F.severity(u((200,), (0,)))[0] == pytest.approx(math.sqrt(200 * 100), rel=1e-3)
    assert F.severity(u((0,), (-200,)))[0] == pytest.approx(100, rel=0.02)  # a compressive mean is not credited
    assert F.severity(u((100,), (90,)))[0] >= 0.999 * math.sqrt(100 * 25)  # R 0.9 is taken at R 0.5
    assert F.severity(u((0, 100), (0, -100)))[0] == pytest.approx(100 * math.sqrt(3), rel=1e-3)
    a = 2 * np.pi * np.arange(24) / 24
    round_ = np.stack([tensor(100 * math.cos(q), 100 / math.sqrt(3) * math.sin(q)) for q in a])[:, None]
    assert F.severity(round_)[0] > 99.9  # out of phase: no less than its bending alone
    r = np.random.default_rng(1).normal(size=(3, 40, 3, 3))
    r = r + np.swapaxes(r, 2, 3)
    fine = np.concatenate([F._on_planes(r[:, i:i + 5], F.directions(2500), 0.5, F.findley_k(), 0.5, few=2509).max(axis=1) for i in range(0, 40, 5)])
    q = F.severity(r)
    assert (q > 0.985 * fine).all() and (q < 1.1 * fine).all() and (F.ceiling(r, 0.5, F.findley_k(), 0.5) >= fine).all()


def test_miner_sum():
    law = F.mil_law(F.FATIGUE["6061_T6"])
    q, c = np.array([[80.0], [60.0]]), np.array([1e4, 1e5])
    v = F.use(q, c, law, 0.3)[0]
    assert sum(n / math.exp(law.log_life(math.log(s * v ** -1))) for n, s in zip(c, (80, 60))) == pytest.approx(0.3, rel=1e-3)
    assert F.use(2 * q, c, law, 0.3)[0] == pytest.approx(2 * v)
    steel = F.estimate_law(600, "steel")
    small = np.array([[steel.s[-1] * 1.2], [steel.s[-1] * 0.9]])
    assert F.use(small, [1e3, 1e9], steel, 0.3)[0] > 1.2  # below the limit, but with bigger cycles beside it: counted
    assert F.use(small[1:], [1e9], steel, 1.0)[0] == pytest.approx(0.9)


# ---------------------------------------------------------------- parts
def P(axis, v):
    return {"plane": axis, "at": v}


@pytest.fixture(scope="module")
def d(tmp_path_factory):
    bd = pytest.importorskip("build123d")
    pytest.importorskip("netgen")
    t = tmp_path_factory.mktemp("fatigue")
    M = (bd.Align.MIN,) * 3
    bd.export_step(bd.Box(50, 15, 3, align=M) - bd.Cylinder(5, 20), str(t / "plate.step"))  # an eighth of 100 x 30 x 6 with a hole of 10
    bd.export_step(bd.Box(60, 10, 10, align=M), str(t / "bar.step"))
    bd.export_step(bd.Box(40, 20, 5, align=M) + bd.Box(5, 20, 30, align=M), str(t / "angle.step"))
    return t


PULL = {"geometry": "plate.step", "maxh_mm": 5, "material": "6061_T6", "fixes": [{"select": P(a, 0), "dofs": a} for a in "xyz"], "load_cases": {"pull": [{"select": P("x", 50), "force": [800, 0, 0]}]},
        "cycles": [{"max": {"pull": 1}, "min": {"pull": 0}, "count": 1e6}]}
BAR = {"geometry": "bar.step", "maxh_mm": 8, "material": "1018_cold_drawn", "fixes": [{"select": P("x", 0)}], "load_cases": {"y": [{"select": P("x", 60), "force": [0, 150, 0]}], "z": [{"select": P("x", 60), "force": [0, 0, 150]}]},
       "cycles": [{"rotate": ["y", "z"], "count": "infinite"}]}


def rows(r):
    return dict(zip(r["result"]["row_names"], r["rows"]))


def test_plate_with_hole(d):
    r = F.fatigue_fe_check(PULL, str(d))
    assert r["pass"], [q["text"] for q in r["rows"]]
    runs, nominal = r["result"]["runs"], 800 / (10 * 3)
    law = F.mil_law(F.FATIGUE["6061_T6"], 99)
    for q in runs:  # Kt on the net section 2.31 (Heywood: 2 + (1 - d/w)^3)
        kt = q["equivalent_stress_mpa"][0] / (nominal * 0.5 ** 0.63)
        assert abs(kt / (2 + (2 / 3) ** 3) - 1) < 0.05
    f = r["result"]["factors"]
    n = law.strength(1e6) * f["surface"]["value"] * f["size"]["value"] * f["strength"]["value"] / runs[-1]["equivalent_stress_mpa"][0]
    assert n / 1.35 < rows(r)["fatigue_factor"]["value"] < n  # moved to the unsafe side
    s = F.fatigue_fe_check({**PULL, "support": "fkm"}, str(d))["result"]
    assert 1.05 < s["runs"][-1]["support_factor"] < 1.25 and s["judged"]["factor"] > r["result"]["judged"]["factor"]
    more = copy.deepcopy(PULL)
    more["load_cases"]["pull"][0]["force"] = [2400, 0, 0]
    assert not F.fatigue_fe_check(more, str(d))["pass"]


def test_turning_load_and_split_cases(d):
    r = F.fatigue_fe_check(BAR, str(d))
    assert r["pass"], [q["text"] for q in r["rows"]]
    lone = {**BAR, "load_cases": {"a": [{"select": P("x", 60), "force": [0, 150 * 2 ** 0.5 / 2, 0]}], "b": [{"select": P("x", 60), "force": [0, 0, 150 * 2 ** 0.5 / 2]}]},
            "cycles": [{"max": {"a": 1, "b": 1}, "min": {"a": -1, "b": -1}, "count": "infinite"}]}
    a, b = r["result"]["runs"][-1]["use"], F.fatigue_fe_check(lone, str(d))["result"]["runs"][-1]["use"]
    assert 0.999 < a / b < 1.06  # a turning load is as bad as its worst direction held, the corner one


def test_sharp_corner_and_history(d):
    j = {"geometry": "angle.step", "maxh_mm": 6, "material": "1018_cold_drawn", "fixes": [{"select": P("x", 0)}], "load_cases": {"p": [{"select": P("x", 40), "force": [0, 0, -20]}]},
         "cycles": [{"history": [0, 1, 0.3, 0.8, -0.5, 0.6, 0], "count": 1e5}]}
    r = F.fatigue_fe_check(j, str(d))
    assert not r["pass"] and not rows(r)["sharp_corners"]["pass"] and "weld" in rows(r)["sharp_corners"]["text"]
    k = F.fatigue_fe_check({**j, "corner_radius_mm": 1.0}, str(d))
    assert k["pass"] and k["result"]["allowed_damage"] == 0.3 and "rainflow" in rows(k)["fatigue_factor"]["text"], [q["text"] for q in k["rows"]]


def test_cli_and_verify_stage(d, tmp_path):
    from phlasma.cad.verify import _solid_isolated
    from phlasma.core.cli import main
    (d / "job.json").write_text(json.dumps(PULL))
    assert main(["cad", "solid_fatigue", str(d / "job.json"), "--out", str(tmp_path / "o")]) in (0, None)
    got = json.loads(next(tmp_path.rglob("solid_fatigue.json")).read_text())
    assert got["pass"] and got["label"] == F.LABEL and next(tmp_path.rglob("solid_fatigue.npz"))
    r = _solid_isolated("fatigue_fe", PULL, str(d))
    assert r["pass"] and r["rows"][0]["value"] == pytest.approx(got["rows"][0]["value"])


OWN = {"source": "test report 12, table 3", "sut_mpa": 300, "family": "aluminium", "points": [[1e4, 150], [1e7, 70]], "R": -1, "std_error_log_life": 0.3}


@pytest.mark.parametrize("change, words", [
    ({"cycles": [{"max": {"pull": 1}, "min": {"pull": 0}, "count": "infinite"}]}, "no fatigue limit"),
    ({"cycles": [{"max": {"pull": 1}, "min": {"pull": 0}, "count": 1e9}]}, "more than"),
    ({"cycles": [{"max": {"pull": 1}, "min": {"pull": 0}}]}, "count"),
    ({"cycles": [{"max": {"pull": 1}, "count": 10}]}, "exactly one"),
    ({"cycles": [{"max": {"pull": 1}, "min": {"pul": 0}, "count": 10}]}, "pul"),
    ({"cycles": [{"max": {"pull": 1}, "min": {"pull": 1}, "count": 10}]}, "does not change"),
    ({"cycles": [{"max": {"pull": 1}, "min": {"pull": 0}, "count": 10, "cnt": 1}]}, "cnt"),
    ({"cycles": [{"history": [1, True], "count": 10}]}, "history"),
    ({"cycles": [{"max": {}, "min": {"pull": 0}, "count": 10}]}, "does not say what 'pull'"),
    ({"material": None, "E_mpa": 7e4, "nu": 0.33, "yield_mpa": 200, "sut_mpa": 260}, "no fatigue data"),
    ({"fatigue": "estimate"}, "not made for aluminium"),
    ({"fatigue": "4340_125ksi"}, "steel"),
    ({"fatigue": "unobtainium"}, "unknown fatigue data"),
    ({"fatigue": {**OWN, "source": ""}}, "source"),
    ({"fatigue": {**OWN, "endless": True}}, "no fatigue limit"),
    ({"fatigue": {**OWN, "survival_pct": 50}}, "either"),
    ({"fatigue": {**{k: v for k, v in OWN.items() if k != "std_error_log_life"}, "survival_pct": 50}}, "50 %"),
    ({"fatigue": {**OWN, "points": [[1e4, 400], [1e7, 70]]}}, "above the tensile"),
    ({"fatigue": {**OWN, "slope": 5}}, "slope"),
    ({"min_factor": 0.9}, "min_factor"),
    ({"reliability_pct": 50}, "reliability_pct"),
    ({"stress_error_band": 0.1}, "stress_error_band"),
    ({"max_mesh_change": 0.5}, "max_mesh_change"),
    ({"surface": {"finish": "shiny"}}, "finish"),
    ({"surface": {"finish": "ground", "rz": 1}}, "rz"),
    ({"loading": "bending"}, "loading"),
    ({"support": True}, "support"),
    ({"bonded": "false"}, "bonded"),
    ({"loads": []}, "loads"),
    ({"load_cases": {"pull": [{"select": P("x", 50), "force": [0, 0, 0]}]}}, "zero"),
    ({"load_cases": {"pull": PULL["load_cases"]["pull"], "spare": PULL["load_cases"]["pull"]}}, "does not say what 'spare'"),
    ({"load_cases": {"pull": PULL["load_cases"]["pull"], "spare": PULL["load_cases"]["pull"]}, "cycles": [{"max": {"pull": 1, "spare": 0}, "min": {"pull": 0, "spare": 0}, "count": 10}]}, "in no cycle"),
    ({"load_cases": {"pull": PULL["load_cases"]["pull"], "spare": PULL["load_cases"]["pull"]}, "cycles": [{"history": [1, 0], "case": "pull", "count": 10}]}, "does not say what 'spare'"),
    ({"sut_mpa": 350}, "is not 6061_T6"),
    ({"yield_mpa": 310}, "is not 6061_T6"),
    ({"E_mpa": 207e3}, "another metal"),
    ({"separate_blocks": "no"}, "separate_blocks"),
    ({"joint": {"what": "transverse butt weld", "fat_mpa": 36, "source": "a standard, table 3"}}, "aluminium joint"),
    ({"load_cases": {"pull": [{"select": P("x", 50), "force": [1, 0, 0], "constant": True}]}}, "constant"),
])
def test_refused(d, change, words):
    with pytest.raises(BadJob, match=words):
        F.fatigue_fe_check({**PULL, **change}, str(d))


def test_own_curve(d):
    r = F.fatigue_fe_check({**PULL, "fatigue": OWN}, str(d))["result"]
    assert r["fatigue_source"] == OWN["source"] and r["curve"]["cycles"][1] == pytest.approx(1e7 * 10 ** (-2.3263 * 0.3), rel=1e-3)


def turn(hi, lo, n):
    return {"max": {"p": hi}, "min": {"p": lo}, "count": n}


def kinds(cycles, cases=("p",), **kw):
    got, n, words = F.read_cycles({"cycles": cycles, **kw}, list(cases))
    return sorted((q[:, 0].max(), q[:, 0].min(), None if n is None else n[i]) for i, q in enumerate(got)), " ".join(words)


def test_swings_between_entries():
    a, b = turn(1, 0.9, 1e6), turn(-0.9, -1, 2e6)
    got, words = kinds([a, b])
    assert got == [(-0.9, -1, 1e6), (1, -1, 1e6)] and "counted too" in words
    got, words = kinds([a, b], separate_blocks=True)
    assert got == [(-0.9, -1, 2e6), (1, 0.9, 1e6)] and "NOT counted" in words
    assert kinds([turn(1, -1, 1e3), turn(0.5, -0.5, 1e7)]) == ([(0.5, -0.5, 1e7), (1, -1, 1e3)], "")  # one inside the other: nothing to add
    assert kinds([turn(1, 0, "infinite"), turn(0, -1, "infinite")])[0] == [(1, -1, None)]


def test_worst_order_of_entries_against_random_orders():
    """damage of every order tried, rainflow over the whole life, is no more than what `between` counts: for two load cases to rounding, for one up to 8 % in stress at slope 4 (mean stress), which the sum of 0.3 covers"""
    rng = np.random.default_rng(3)

    def damage(got, w, p):
        t = 0.0
        for S, c in got:
            x = S @ w
            a, hi = np.ptp(x) / 2, x.max()
            t += c * (a if hi <= a else math.sqrt(hi * max(a, hi / 4))) ** p
        return t
    for cases, most in ((1, 1.1), (2, 1 + 1e-6)):
        for _ in range(60):
            states = [rng.normal(size=(2 if cases == 1 else rng.integers(2, 5), cases)).round(2) for _ in range(rng.integers(2, 5))]
            n = rng.integers(1, 5, len(states))
            got = F.between([(F.turning(S), int(c)) for S, c in zip(states, n)], False)[0]
            for w in rng.normal(size=(3, cases)):
                x = np.concatenate([states[i] @ w for i in rng.permutation(np.repeat(np.arange(len(n)), n))])
                real = damage([(np.array([[lo], [hi]]), c) for lo, hi, c in F.rainflow(F.closed(x))], np.ones(1), 4)
                assert real <= most ** 4 * damage(got, w, 4)


def test_path_counts_its_swings():
    a = np.arange(24) * math.pi / 12
    loop = np.stack([np.cos(a), np.sin(a + 0.5)], axis=1)
    assert [c for _, c in F.turning(loop)] == [1]                                                 # once round is one cycle
    assert [c for _, c in F.turning(np.tile(loop, (5, 1)))] == [5]
    assert [c for _, c in F.turning(np.stack([np.cos(a), np.sin(2 * a)], axis=1))] == [2]         # the second load swings twice
    assert [c for _, c in F.turning(np.tile([[1.0, 2.0], [-1.0, -2.0]], (200, 1)))] == [200]
    rng = np.random.default_rng(5)
    for _ in range(40):  # no stress swings more often than counted
        S = rng.normal(size=(12, int(rng.integers(2, 4)))).round(1)
        n = F.turning(S)[0][1]
        for w in rng.normal(size=(20, S.shape[1])):
            x = S @ w
            assert sum(c for lo, hi, c in F.rainflow(F.closed(x)) if hi - lo > 0.02 * np.ptp(x)) <= n + 1e-9


def test_strength_spread_where_the_curve_is_flat():
    for name in ("4340_125ksi", "4340_150ksi", "4340_200ksi"):
        d = F.FATIGUE[name]
        assert F.mil_law(d, 99).s[-1] <= F.mil_law(d).s[-1] * (1 - 0.08 * 2.3263) * 1.0001
    own = {"source": "own rig tests", "sut_mpa": 440, "family": "steel", "R": -1, "std_error_log_life": 0.5, "endless": True, "points": [[1e4, 300], [1e6, 200]]}
    law = F.read_law({"fatigue": own, "sut_mpa": 440}, 99)[0]
    assert law.s[-1] == pytest.approx(200 * (1 - 0.08 * 2.3263), rel=1e-4) and law.N[-1] == pytest.approx(1e6) and (np.diff(law.s) <= 1e-9).all()
    with pytest.raises(BadJob, match="endless is not believed"):
        F.read_law({"fatigue": {**own, "points": [[1e4, 300], [9e5, 200]]}, "sut_mpa": 440}, 99)


def test_rough_surface_by_number_is_never_better_than_by_name():
    law = F.estimate_law(1000, "steel", 99)
    k = lambda s: F.part_law(law, 1000, {"surface": s}, 5.0)[1]["surface"][0]  # noqa: E731
    assert k({"rz_um": 100}) == k({"finish": "machined"}) and k({"rz_um": 12}) == k({"finish": "ground"}) and k({"rz_um": 199}) <= k({"rz_um": 100})
    with pytest.raises(BadJob, match="skin"):
        k({"rz_um": 200})


def test_joint_class(tmp_path):
    """two bars end to end under +-P: with FAT 90 the factor is (90 / 2) (2e6 / N)^(1/3) / amplitude, less the move from 95 to 99 % of the joints; the bar alone is better"""
    bd = pytest.importorskip("build123d")
    two = bd.Compound([bd.Box(30, 10, 10), bd.Pos(30, 0, 0) * bd.Box(30, 10, 10)])
    bd.export_step(two, str(tmp_path / "two.step"))
    job = {"geometry": "two.step", "maxh_mm": 6, "material": "1018_cold_drawn", "bonded": True, "fixes": [{"select": P("x", -15)}], "load_cases": {"p": [{"select": P("x", 45), "force": [2000, 0, 0]}]},
           "cycles": [turn(1, -1, 1e6)]}
    with pytest.raises(BadJob, match="a joint tires long before"):
        F.fatigue_fe_check(job, str(tmp_path))
    joint = {"what": "transverse butt weld, as welded", "fat_mpa": 90, "source": "EN 1993-1-9, table and detail as the drawing says"}
    for bad, words in (({"fat_mpa": 300}, "fat_mpa"), ({"what": "glue"}, "what"), ({"source": ""}, "source")):
        with pytest.raises(BadJob, match=words):
            F.fatigue_fe_check({**job, "joint": {**joint, **bad}}, str(tmp_path))
    with pytest.raises(BadJob, match="for ever"):
        F.fatigue_fe_check({**job, "joint": joint, "cycles": [turn(1, -1, "infinite")]}, str(tmp_path))
    r = F.fatigue_fe_check({**job, "joint": joint}, str(tmp_path))
    want = 45 * (2e6 * 10 ** (-0.3 * (2.3263 - 1.6449)) / 1e6) ** (1 / 3)
    j = r["result"]["judged"]
    assert j["strength_mpa"] == pytest.approx(want, rel=1e-3) and "that decides" in r["rows"][0]["text"]
    assert 20 * 0.99 < want / j["before_band"] < 20 * 1.45  # 20 MPa far from the clamp, up to 1.4 x at its rim
