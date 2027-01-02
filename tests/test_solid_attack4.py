"""Fourth adversarial review, 2 Jan 2027: solid_fatigue. Every test states the RIGHT answer and still fails (strict xfail): remove the mark with the fix. All on one bar, 60 x 10 x 10 mm, held at x = 0;
a tip load F bends its root with 6 F 60 / 10^3 = 0.36 F MPa, which the tool reads right (0.3602 F). Simulation only, nothing built."""
import pytest

bd = pytest.importorskip("build123d")  # before netgen: see the import note in solid_fea.mesh_geometry
pytest.importorskip("skfem")
pytest.importorskip("netgen.occ")

from phlasma.cad import solid_fatigue as F  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

MIN3 = (bd.Align.MIN,) * 3
STEEL = {"material": "1018_cold_drawn"}
ALU = {"material": "6061_T6"}


def tip(*force):
    return [{"select": {"plane": "x", "at": 60.0}, "force": list(force)}]


def turn(n, lo=-1, hi=1, case="p"):
    return {"max": {case: hi}, "min": {case: lo}, "count": n}


def check(tmp_path, shape=None, **kw):
    bd.export_step(shape or bd.Box(60, 10, 10, align=MIN3), str(tmp_path / "bar.step"))
    return F.fatigue_fe_check({"geometry": "bar.step", "maxh_mm": 6, "fixes": [{"select": {"plane": "x", "at": 0.0}}], **kw}, str(tmp_path))


def passes(tmp_path, **kw):
    """refusing the job is as good as failing it"""
    try:
        return check(tmp_path, **kw)["pass"]
    except BadJob:
        return False


@pytest.mark.xfail(strict=True, reason="finding 1: cycles between two entries of `cycles` are neither counted nor mentioned")
def test_1_swing_between_two_blocks(tmp_path):
    """a lever that shivers 1e6 times while pushed one way and 1e6 times while pushed the other way, in turns: each change of side is a full reversal, 1e6 of them. 290 N gives 104 MPa reversed; the
    99 % strength of this part at 1e6 is 73, the median 95. The order of the blocks is not asked for"""
    job = {**ALU, "load_cases": {"p": tip(0, 0, 290)}}
    assert not passes(tmp_path, **job, cycles=[turn(1e6)])
    assert not passes(tmp_path, **job, cycles=[turn(1e6, 0.9, 1), turn(1e6, -1, -0.9)])


@pytest.mark.xfail(strict=True, reason="finding 2: a path that swings many times counts as one cycle")
def test_2_path_with_repeats(tmp_path):
    """200 full swings per pass, 5e5 passes = 1e8 swings. The same numbers as a `history` are refused"""
    job = {**ALU, "load_cases": {"p": tip(0, 0, 140)}}
    assert not passes(tmp_path, **job, cycles=[{"history": [1, -1] * 200, "count": 5e5}])
    assert not passes(tmp_path, **job, cycles=[{"path": [{"p": 1}, {"p": -1}] * 200, "count": 5e5}])


OWN = {"source": "own rig tests, report 7", "sut_mpa": 440, "family": "steel", "R": -1, "std_error_log_life": 0.5, "endless": True}


@pytest.mark.xfail(strict=True, reason="finding 3: `endless` is believed for a curve that stops at 1e4 cycles")
def test_3_endless_from_ten_thousand_cycles(tmp_path):
    """tests up to 1e4 cycles say nothing about a fatigue limit: steels have their knee at 1e6 or later. 200 MPa reversed for ever, where 0.425 Rm is 187 before surface, size and scatter"""
    assert not passes(tmp_path, **STEEL, fatigue={**OWN, "points": [[1e3, 350], [1e4, 300]]}, surface={"finish": "polished"}, load_cases={"p": tip(0, 0, 555)}, cycles=[turn("infinite")])


@pytest.mark.xfail(strict=True, reason="finding 4: the reliability does not move the fatigue limit")
@pytest.mark.parametrize("fatigue", [{**OWN, "points": [[1e4, 300], [1e6, 200]]}, "4340_150ksi"])
def test_4_limit_at_a_reliability(fatigue):
    """scatter of life is taken sideways along a flat line, so the limit for 99.99 % of the parts is the median one (own curve) or 4 % less (4340). With the tool's own COV of 0.08 it is 30 % less"""
    spec = {"fatigue": fatigue, "sut_mpa": 440 if isinstance(fatigue, dict) else 1089}
    limit = [F.read_law(spec, q)[0].s[-1] for q in (90, 99.99)]
    want = (1 - F.COV * F.z_of(99.99)) / (1 - F.COV * F.z_of(90))  # 0.78
    assert limit[1] / limit[0] < (1 + want) / 2


@pytest.mark.xfail(strict=True, reason="finding 5: the family is not compared with the modulus")
def test_5_aluminium_called_steel(tmp_path):
    """7075-T6 by its numbers (E 71.7 GPa), called steel: infinite life at 79 MPa. Its own test curve gives this part 49 MPa at 5e6 cycles, and aluminium has no limit"""
    job = {"E_mpa": 71.7e3, "nu": 0.33, "yield_mpa": 503, "sut_mpa": 565, "load_cases": {"p": tip(0, 0, 220)}}
    assert not passes(tmp_path, **job, fatigue="7075_T6", cycles=[turn(5e6)])
    assert not passes(tmp_path, **job, fatigue="estimate", family="steel", cycles=[turn("infinite")])


@pytest.mark.xfail(strict=True, reason="finding 6: a load case left out of a cycle is silently zero")
def test_6_steady_load_left_out_of_a_cycle(tmp_path):
    """the docs say: give every case its factor. Without `hold` in the second cycle its mean stress of 120 MPa is gone, and the factor goes from 0.8 to 1.5"""
    job = {**ALU, "load_cases": {"hold": tip(12000, 0, 0), "vib": tip(3000, 0, 0)}}
    first = {"max": {"hold": 1, "vib": 1}, "min": {"hold": 1, "vib": -1}, "count": 1e3}
    assert not passes(tmp_path, **job, cycles=[first, {**first, "count": 1e7}])
    assert not passes(tmp_path, **job, cycles=[first, turn(1e7, case="vib")])


@pytest.mark.xfail(strict=True, reason="finding 7: sut_mpa overrides that of the named material without a word")
def test_7_named_steel_with_another_strength(tmp_path):
    """1018 cold drawn has Rm 440 in materials.py; with sut_mpa 1000 beside the name the strength doubles and nothing says so"""
    job = {**STEEL, "load_cases": {"p": tip(0, 0, 400)}, "cycles": [turn("infinite")]}
    assert not passes(tmp_path, **job)
    try:
        r = check(tmp_path, **job, sut_mpa=1000)
    except BadJob:
        return
    assert not r["pass"] or any("440" in q["text"] + q["assumes"] for q in r["rows"])


@pytest.mark.xfail(strict=True, reason="finding 8: `bonded` gives a joint the strength of the bar")
def test_8_butt_joint_of_two_solids(tmp_path):
    """two bars end to end in one file, `bonded: true`, +-80 MPa 2e6 times: range 160. A transverse butt weld as welded is FAT 90 at 2e6 (IIW class as quoted by Pedersen et al., XIII-WG1-154-12), a factor of 0.56.
    The verdict has to fail or ask what the joint is"""
    two = bd.Compound([bd.Box(30, 10, 10, align=MIN3), bd.Pos(30, 0, 0) * bd.Box(30, 10, 10, align=MIN3)])
    assert not passes(tmp_path, shape=two, **STEEL, bonded=True, load_cases={"p": tip(8000, 0, 0)}, cycles=[turn(2e6)])


@pytest.mark.xfail(strict=True, reason="finding 9: a surface the job does not state is not in the verdict's sentence, and a rolled skin given as rz_um is 1.6 x stronger than the same skin by name")
def test_9_rolled_skin(tmp_path):
    job = {"E_mpa": 207e3, "nu": 0.3, "yield_mpa": 800, "sut_mpa": 1000, "family": "steel", "fatigue": "estimate", "load_cases": {"p": tip(0, 0, 300)}, "cycles": [turn("infinite")]}
    assert not passes(tmp_path, **job, surface={"finish": "hot-rolled"})
    r = check(tmp_path, **job)
    assert not r["pass"] or "surface" in r["rows"][0]["text"] or "machined" in r["rows"][0]["text"]
