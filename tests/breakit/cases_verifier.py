"""Lane "verifier": `phlasma verify`, its sealed record, and the generators, attacked with manifests whose truth is known without PHLASMA.

Published truths used here (all opened 1 Jan 2027):
  OAK6   Shigley's MED 11th ed., chapter 6 solutions hosted by Oakland University, problems 6-25 and 6-27, https://www.secs.oakland.edu/~latcha/ME4300/SM_PDF/CH6.pdf
  OAK8   same, chapter 8, problem 8-33, .../CH8.pdf
  KOYO   JTEKT/Koyo bearing knowledge, "Applied calculation examples" 1, 2 and 3, https://koyo.jtekt.co.jp/en/support/bearing-knowledge/5-7000.html
  KOYO-S same, "Basic static load rating", table 5-10 (ball bearing in normal rotation: fs >= 1), .../5-5000.html
  NASA   NASA-STD-5020B (6 Aug 2021), sec. 4.3.1, eqs. 3 to 5: minimum preload = (1 - scatter) x nominal, https://standards.nasa.gov/sites/default/files/standards/NASA/B/0/2021-08-06-nasa-std-5020b_final.pdf
Every other truth is by construction or a closed form written out in the case. Simulation only, nothing built."""
import contextlib
import copy
import io
import json
import math
import os
import shutil
import tempfile

import build123d  # noqa: F401  (the generators need it; the lane skips without it)
import pyamg  # noqa: F401
import skfem  # noqa: F401

from phlasma.core.jobs import BadJob, run_verb

from .harness import Case

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CASES = []
OAK6 = "Shigley 11th ed. ch. 6 solutions, Oakland University copy, prob. 6-25/6-27"
KOYO = "JTEKT/Koyo bearing knowledge, applied calculation examples 1-3"


def case(id_, area, truth, why, split="dev", source=""):
    def deco(fn):
        CASES.append(Case(id="verifier/" + id_, area=area, truth=truth, why=why, run=fn, split=split, source=source))
        return fn
    return deco


# ------------------------------------------------------------------------------------------------------------------ running things
@contextlib.contextmanager
def tmp():
    d = tempfile.mkdtemp(prefix="bk_ver_")
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def verb(module, name, job, out):
    """the real public path; "error" (an exception nobody named) is re-raised so the harness counts a crash"""
    import importlib
    fn = importlib.import_module(f"phlasma.{module}.verbs").VERBS[name]
    with contextlib.redirect_stdout(io.StringIO()):
        return run_verb(module, name, fn, job, out, echo=False)


def verdict(r):
    st = r["status"]
    if st == "bad_job":
        raise BadJob(r["error"])
    if st == "error":
        raise RuntimeError(r["error"])
    return ("pass" if st == "ok" else "fail"), str(r.get("failed_checks", ""))


def run_manifest(man, d, out="o"):
    return verb("cad", "verify", {"revision": "r1", "name": "t", "cache_dir": os.path.join(d, "cache"), **man, "_dir": man.get("_dir", d)}, os.path.join(d, out))


def verify(man, files=None):
    with tmp() as d:
        for n, txt in (files or {}).items():
            os.makedirs(os.path.dirname(os.path.join(d, n)), exist_ok=True)
            open(os.path.join(d, n), "w").write(txt)
        return verdict(run_manifest(man, d))


GROWTH = {"name": "bar grows 0.01 mm of an allowed 1 mm", "kind": "growth", "alpha": 1e-5, "length_mm": 100, "dT_k": 10, "limit_mm": 1.0}     # 1e-5 x 100 x 10 = 0.01 mm
OK_STAGE = {"thermal": [GROWTH]}


def with_ok(**stages):
    return {"stages": {**copy.deepcopy(OK_STAGE), **stages}}


def rod(**kw):
    """a steel rod of 100 mm2 (sut 600, sy 400) swung +-`amp` N"""
    amp = kw.pop("amp", 1000.0)
    return {"name": "rod", "sut_mpa": 600, "sy_mpa": 400, "area_mm2": 100, "diameter_mm": 11.28, "finish": "machined", "required_n": 1.5,
            "loads": [{"name": "swing", "max_n": amp, "min_n": -amp, "cycles": 1e6}], **kw}


# a slider on a base. `gap` is the distance between the slider's far end at full travel (20 mm) and a stop; negative = they collide
MODEL = '''
from build123d import Box, Pos
from phlasma.cad.mech import Mech, T
PARAMS = {"gap": 5.0}
def build(p):
    gap = p["gap"]
%s
    m = Mech("slider")
    m.add("base", shape=Pos(0, 0, -5) * Box(200, 40, 10) + Pos(45 + gap, 0, 10) * Box(10, 40, 20))
    m.add("slide", shape=Pos(0, 0, 11) * Box(40, 20, 20))
    m.prismatic("x", "base", "slide", T(0, 0, 0), axis=(1, 0, 0), limits=(0.0, 20.0))
    return m
'''
SLIDER = MODEL % ""

ARM = '''
import trimesh
from phlasma.cad.mech import Mech, T
PARAMS = {}
def build(p):
    m = Mech("arm")
    b = trimesh.creation.box((20, 20, 20)); b.apply_translation((0, 0, -30))
    a = trimesh.creation.box((1000, 10, 10)); a.apply_translation((500, 0, 0))
    m.add("base", mesh=b)
    m.add("arm", mesh=a)
    m.revolute("j", "base", "arm", T(0, 0, 0), axis=(0, -1, 0), limits=(-90.0, 90.0))
    return m
'''

LIFT = '''
import trimesh
from phlasma.cad.mech import Mech, T
PARAMS = {}
def build(p):
    m = Mech("lift")
    b = trimesh.creation.box((20, 20, 20)); b.apply_translation((0, 0, -30))
    a = trimesh.creation.box((10, 10, 100)); a.apply_translation((0, 0, 50))
    m.add("base", mesh=b)
    m.add("car", mesh=a)
    m.prismatic("z", "base", "car", T(0, 0, 0), axis=(0, 0, 1), limits=(0.0, 200.0))
    return m
'''


# ================================================================================================================== the manifest itself
@case("good-minimal", "verify", "good", "one true row with a 100x margin and ordinary _doc / note comments")
def _():
    return verify({"_doc": "comment", "stages": {"thermal": [{**GROWTH, "note": "a comment", "_doc": "another"}]}})


@case("stage-misspelled", "verify", "bad", "the fatigue stage holds a rod at 6x its endurance limit but is spelled 'fatige', so nothing checked it")
def _():
    return verify(with_ok(fatige=[rod(amp=90000)]))


@case("toplevel-misspelled", "verify", "bad", "a recorded result that misses its limit sits under 'recorded_results', which verify does not know", "heldout")
def _():
    return verify({**with_ok(), "recorded_results": [{"text": "deflection", "value": 9.0, "limit": 2.0, "op": "<=", "unit": "mm", "from": "tower"}]})


@case("required-misspelled", "verify", "bad", "the user asks for a factor of 5 as 'required'; the key is required_n, so 1.5 was used. The rod has n of about 2.2")
def _():
    s = rod(amp=10000)
    s.pop("required_n")
    return verify(with_ok(fatigue=[{**s, "required": 5.0}]))


@case("thermal-key-misspelled", "verify", "bad", "ambient is 90 C, given as 'ambientC': 90 + 50 K rise is past the 100 C limit, but the default ambient of 25 C was used", "heldout")
def _():
    return verify({"stages": {"thermal": [{"name": "box", "kind": "steady_rise", "power_w": 50, "h_w_m2k": 10, "area_m2": 0.1, "ambientC": 90, "limit_c": 100}]}})


@case("zero-stages", "verify", "bad", "a manifest with no stage checks nothing")
def _():
    return verify({"stages": {}})


@case("stage-empty-list", "verify", "bad", "the bearing stage was asked for with an empty list: no bearing was checked", "heldout")
def _():
    return verify(with_ok(bearing=[]))


@case("run-stage-no-checks", "verify", "bad", "a 'run' stage whose verb returns no checks at all leaves no row, yet the record reads verified", "heldout")
def _():
    return verify(with_ok(run=[{"name": "electronics", "module": "elec", "verb": "schema", "job": "e.json"}]), {"e.json": "{}"})


@case("run-open-hides-failure", "verify", "bad", "a run stage lists a failing check as 'open'; the sealed record and explain.md must at least say so")
def _():
    dup = {"parts": [{"ref": "SW1", "type": "switch_no"}], "nets": {"A": ["SW1.1", "SW9.1"]}}
    with tmp() as d:
        json.dump(dup, open(os.path.join(d, "e.json"), "w"))
        r = run_manifest(with_ok(run=[{"name": "electronics", "module": "elec", "verb": "check", "job": "e.json", "open": ["pins", "estop"]}]), d)
        v, det = verdict(r)
        txt = open(r["outputs"]["explain"]).read()
        return (v, det) if "pins" not in txt else ("fail", "the record names the open check")


@case("forged-this-run", "verify", "bad", "a hand-typed requirement claims this_run: true, so the report says it was run for this record")
def _():
    with tmp() as d:
        r = run_manifest({**with_ok(), "requirements": [{"text": "strength", "source": "me", "verify": {"kind": "imported", "value": 9.0, "limit": 2.0, "op": ">=", "unit": "x", "from": "a note", "this_run": True}}]}, d)
        v, det = verdict(r)
        row = json.load(open(r["outputs"]["sealed_record"]))["requirements"][-1]
        return (v, det) if (row["result"] or {}).get("this_run") else ("fail", "shown as imported, not as run here")


# ================================================================================================================== numbers and operators
@case("recorded-op-lt", "evidence", "bad", "recorded 10 mm against a limit of 5 mm with op '<': not below the limit")
def _():
    return verify({**with_ok(), "recorded": [{"text": "sag", "value": 10.0, "limit": 5.0, "op": "<", "unit": "mm", "from": "tower"}]})


@case("formula-op-lt", "lifecycle.eval_formulas", "bad", "a formula row of 3 against a limit of 2 with op '<'", "heldout")
def _():
    return verify(with_ok(formulas=[{"name": "sag", "expr": "3", "limit": 2, "op": "<", "unit": "mm"}]))


@case("recorded-nan", "evidence", "bad", "a recorded NaN is not a result")
def _():
    return verify({**with_ok(), "recorded": [{"text": "sag", "value": float("nan"), "limit": 5.0, "op": "<=", "unit": "mm", "from": "tower"}]})


@case("recorded-limit-inf", "evidence", "bad", "a limit of infinity accepts anything", "heldout")
def _():
    return verify({**with_ok(), "recorded": [{"text": "sag", "value": 1e9, "limit": float("inf"), "op": "<=", "unit": "mm", "from": "tower"}]})


@case("good-recorded", "evidence", "good", "recorded 1.0 mm of an allowed 2.0 mm, and a formula 2 + 2 >= 3.9", "heldout")
def _():
    return verify({**with_ok(formulas=[{"name": "sum", "expr": "2 + 2", "limit": 3.9, "op": ">="}]), "recorded": [{"text": "sag", "value": 1.0, "limit": 2.0, "op": "<=", "unit": "mm", "from": "tower"}]})


@case("factor-below-one", "verify", "bad", "required safety factor 0.5: the rod is allowed to run at twice its endurance limit")
def _():
    return verify(with_ok(fatigue=[rod(amp=27000, required_n=0.5)]))          # sigma_a 270 MPa, Se about 190 MPa


@case("bolt-required-below-one", "lifecycle.bolted_joint", "bad", "required separation factor 0.1: the joint gapes at a tenth of the working load", "heldout")
def _():
    return verify(with_ok(bolted=[{**BOLT, "axial_n": 60000.0, "required": {"proof_n": 0.1, "separation_n": 0.1}}]))


@case("unit-pa-for-mpa", "lifecycle.fatigue_check", "bad", "strengths typed in Pa (600e6) where MPa is meant: 1e6 times too strong; the rod is at 900 MPa")
def _():
    return verify(with_ok(fatigue=[rod(amp=90000, sut_mpa=600e6, sy_mpa=400e6, se_prime_mpa=300e6)]))


@case("unit-gpa-for-mpa", "lifecycle.thermal_check", "bad", "a clamped steel bar at +200 K carries 207000 x 11.7e-6 x 200 = 484 MPa; E typed as 207 (GPa) reads 0.48 MPa", "heldout")
def _():
    return verify({"stages": {"thermal": [{"name": "bar", "kind": "restrained", "E_mpa": 207, "alpha": 11.7e-6, "dT_k": 200, "limit_mpa": 250}]}})


@case("unit-mm2-for-m2", "lifecycle.thermal_check", "bad", "a 50 W box of 50000 mm2 (0.05 m2) at h 10 rises 100 K; the area was typed in mm2", "heldout")
def _():
    return verify({"stages": {"thermal": [{"name": "box", "kind": "steady_rise", "power_w": 50, "h_w_m2k": 10, "area_m2": 50000, "ambient_c": 25, "limit_c": 80}]}})


# ================================================================================================================== tolerance
LINKS = [{"name": "a", "type": "size", "nominal": 10.0, "tol": 0.1}, {"name": "b", "type": "size", "nominal": 9.7, "sign": -1, "tol": 0.1}]      # gap 0.3, worst 0.1 to 0.5


@case("good-chain", "gdt.chain_stack", "good", "gap 0.3 +- 0.2 inside 0.05 to 0.6")
def _():
    return verify(with_ok(tolerance=[{"name": "gap", "min_gap": 0.05, "max_gap": 0.6, "links": LINKS}]))


@case("chain-min-gap", "gdt.chain_stack", "bad", "gap 0.3 - 0.2 = 0.1 mm against a required 0.25 mm")
def _():
    return verify(with_ok(tolerance=[{"name": "gap", "min_gap": 0.25, "links": LINKS}]))


@case("chain-max-gap", "gdt.chain_stack", "bad", "gap 0.3 + 0.2 = 0.5 mm against an allowed 0.4 mm", "heldout")
def _():
    return verify(with_ok(tolerance=[{"name": "gap", "max_gap": 0.4, "links": LINKS}]))


@case("chain-no-limit", "gdt.chain_stack", "bad", "a stack-up with no limit of any kind has nothing to pass")
def _():
    return verify(with_ok(tolerance=[{"name": "gap", "links": LINKS}]))


@case("chain-negative-tol", "gdt.chain_stack", "bad", "one tolerance typed as -0.3 cancels the others: true worst case 0.5 against 0.3", "heldout")
def _():
    return verify(with_ok(tolerance=[{"name": "gap", "limit": 0.3, "links": [{"name": "a", "tol": 0.2, "nominal": 1}, {"name": "b", "tol": -0.3, "nominal": 1}]}]))


@case("joint-tol-second-output", "tolerance.stack", "bad", "1000 mm arm, +-0.5 deg: z moves 8.7 mm against 1 mm allowed; the loose limit on x (100 mm) hid it in the record row")
def _():
    return verify({"model": "m.py", **with_ok(tolerance=[{"name": "tip", "at": {"j": 0.0}, "tol": {"j": 0.5}, "n": 5, "points": [{"name": "tip", "part": "arm", "world_point": [1000, 0, 0]}],
                                                           "limits": {"tip_x": 100.0, "tip_z": 1.0}}])}, {"m.py": ARM})


@case("joint-tol-dead-centre", "tolerance.stack", "bad", "1000 mm arm at its dead centre, +-5 deg: x shortens by 1000 (1 - cos 5) = 3.8 mm against 1 mm; the linear sensitivity there is zero", "heldout")
def _():
    return verify({"model": "m.py", **with_ok(tolerance=[{"name": "tip", "at": {"j": 0.0}, "tol": {"j": 5.0}, "n": 5, "points": [{"name": "tip", "part": "arm", "world_point": [1000, 0, 0]}],
                                                           "limits": {"tip_x": 1.0}}])}, {"m.py": ARM})


@case("good-joint-tol", "tolerance.stack", "good", "1000 mm arm, +-0.5 deg: z moves 8.7 mm of an allowed 10", "heldout")
def _():
    return verify({"model": "m.py", **with_ok(tolerance=[{"name": "tip", "at": {"j": 0.0}, "tol": {"j": 0.5}, "n": 5, "points": [{"name": "tip", "part": "arm", "world_point": [1000, 0, 0]}],
                                                           "limits": {"tip_z": 10.0}}])}, {"m.py": ARM})


# ================================================================================================================== bearings and bolts
B6308 = {"name": "6308", "kind": "ball", "C_n": 50900.0, "rpm": 800}


@case("good-koyo-life", "lifecycle.bearing_life", "good", "6308, P = 3780 N, 800 rpm: the maker's example gives about 50 900 h; 50 000 h is asked", "dev", KOYO)
def _():
    return verify(with_ok(bearing=[{**B6308, "Fr_n": 3500, "Fa_n": 1000, "X": 0.56, "Y": 1.82, "required_h": 50000}]))


@case("koyo-life-short", "lifecycle.bearing_life", "bad", "same bearing, 52 000 h asked of about 50 900 h", "heldout", KOYO)
def _():
    return verify(with_ok(bearing=[{**B6308, "Fr_n": 3500, "Fa_n": 1000, "X": 0.56, "Y": 1.82, "required_h": 52000}]))


@case("bearing-axial-ignored", "lifecycle.bearing_life", "bad", "the axial load is given but X and Y are not: P was taken as 3500 N (64 000 h), the maker's example gives 3780 N (50 900 h); 55 000 h asked", "dev", KOYO)
def _():
    return verify(with_ok(bearing=[{**B6308, "Fr_n": 3500, "Fa_n": 1000, "required_h": 55000}]))


@case("bearing-past-static", "lifecycle.bearing_life", "bad", "a 6004 (C 9950, C0 5000 N) at 1 rpm under 9000 N: life is long enough, the races are dented (fs 0.56 where a turning ball bearing needs 1)", "dev",
      "Koyo bearing knowledge table 5-10; NSK 6004 C0r 5000 N as in shaft_bearing.py")
def _():
    return verify(with_ok(bearing=[{"name": "6004", "kind": "ball", "C_n": 9950.0, "C0_n": 5000.0, "Fr_n": 9000.0, "rpm": 1, "required_h": 1000}]))


@case("bearing-negative-roller", "lifecycle.bearing_life", "bad", "a radial load of -3500 N on a roller bearing is a sign mistake, to be refused by name", "heldout")
def _():
    return verify(with_ok(bearing=[{**B6308, "kind": "roller", "Fr_n": -3500, "required_h": 50000}]))


BOLT = {"name": "M10", "d_mm": 10.0, "pitch_mm": 1.5, "grade_sp_mpa": 600.0, "grade_sy_mpa": 640.0, "grip_mm": 20.0, "torque_nm": 30.0}        # nominal preload 30 / (0.2 x 0.010) = 15 000 N


@case("good-bolt", "lifecycle.bolted_joint", "good", "M10 8.8 at 15 kN preload, 3 kN axial and 500 N shear: 5x on separation, over 2x on slip")
def _():
    return verify(with_ok(bolted=[{**BOLT, "axial_n": 3000.0, "shear_n": 500.0}]))


@case("bolt-negative-shear", "lifecycle.bolted_joint", "bad", "8 kN of shear typed with a minus sign: friction of 0.15 x 15 kN holds 2.25 kN whichever way it points")
def _():
    return verify(with_ok(bolted=[{**BOLT, "shear_n": -8000.0}]))


@case("bolt-min-preload", "lifecycle.bolted_joint", "bad", "a torque wrench scatters preload: with a max/min ratio of 1.6 about the nominal the low bolt has 0.77 of 15 kN = 11.5 kN; at 17 kN external load the clamp is gone (n 0.86), at nominal preload it reads 1.1", "heldout",
      "NASA-STD-5020B eqs. 3 to 5")
def _():
    # member stiffness (30 deg frustum, same formula as the published 8-33) gives a load factor of about 0.21: (1 - phi) F = 13.5 kN
    return verify(with_ok(bolted=[{**BOLT, "axial_n": 17000.0}]))


@case("bolt-shank-stiffness-good", "lifecycle.bolted_joint", "good", "Shigley 8-33: M12 class 9.8 at 41.1 kN preload under 4.712 kN through 20 mm steel and 20 mm cast iron (series equivalent E 134.9 GPa): proof 1.29, separation 11.8 published, 11.3 with the whole shank at the stress area", "heldout", "Shigley 11th ed. ch. 8 solutions, prob. 8-33 (Oakland copy)")
def _():
    return verify(with_ok(bolted=[{"name": "M12", "d_mm": 12.0, "pitch_mm": 1.75, "grade_sp_mpa": 650.0, "grade_sy_mpa": 720.0, "grip_mm": 40.0, "E_plate_gpa": 134.9, "torque_nm": 0.2 * 12e-3 * 41100, "tightening_scatter": 1.0,
                                   "axial_n": 4712.0, "required": {"proof_n": 1.2, "separation_n": 11.0}}]))


# ================================================================================================================== fatigue
OAK = {"name": "1040 CD bar with a hole", "sut_mpa": 590, "sy_mpa": 490, "area_mm2": 190.0, "finish": "machined", "kt": 2.44, "q": 0.83}


@case("fatigue-axial-published", "lifecycle.fatigue_check", "bad", "axial 0 to 28 kN on 10 x 19 mm, Kf 2.2: the published Goodman factor is 0.89; without the axial load factor 0.85 it read above 1", "dev", OAK6 + "(a)")
def _():
    return verify(with_ok(fatigue=[{**OAK, "required_n": 1.0, "loads": [{"name": "pull", "max_n": 28000, "min_n": 0}]}]))


@case("good-fatigue-published", "lifecycle.fatigue_check", "good", "same bar, 12 to 28 kN: published Goodman 1.14 with ka 0.76; by hand with the 10th-ed. ka 0.83 1/(92.6/208.5 + 231.6/590) = 1.19", "heldout", OAK6.replace("6-25/6-27", "6-26"))
def _():
    return verify(with_ok(fatigue=[{**OAK, "required_n": 1.0, "loads": [{"name": "pull", "max_n": 28000, "min_n": 12000}]}]))


@case("good-rod", "lifecycle.fatigue_check", "good", "+-10 MPa on a 600 MPa steel rod")
def _():
    return verify(with_ok(fatigue=[rod()]))


@case("fatigue-yields-first-cycle", "lifecycle.fatigue_check", "bad", "annealed 304 (Sy 205, Sut 515) held at 250 +- 5 MPa: Goodman gives 1.96, but the first pull is 255 MPa, past yield")
def _():
    return verify(with_ok(fatigue=[{"name": "strap", "material": "304_annealed", "area_mm2": 100, "diameter_mm": 11, "required_n": 1.5, "loads": [{"name": "hold", "max_n": 25500, "min_n": 24500}]}]))


@case("fatigue-compressive-yield", "lifecycle.fatigue_check", "bad", "304 at -80 to -320 MPa: the compressive mean 'improves' Goodman to about 6, the bar yields at 205 MPa", "heldout")
def _():
    return verify(with_ok(fatigue=[{"name": "strut", "material": "304_annealed", "area_mm2": 100, "diameter_mm": 11, "required_n": 1.5, "loads": [{"name": "push", "max_n": -8000, "min_n": -32000}]}]))


@case("fatigue-no-loads", "lifecycle.fatigue_check", "bad", "a fatigue check with an empty list of loads, to be refused by name")
def _():
    return verify(with_ok(fatigue=[rod(loads=[])]))


@case("fatigue-unknown-finish", "lifecycle.fatigue_check", "bad", "finish 'polished' is not in the table, to be refused by name", "heldout")
def _():
    return verify(with_ok(fatigue=[rod(finish="polished")]))


@case("fatigue-default-untraced", "verify", "bad", "no finish and no load type given: the record must say which ones were assumed", "heldout")
def _():
    s = rod()
    s.pop("finish")
    with tmp() as d:
        r = run_manifest(with_ok(fatigue=[s]), d)
        v, det = verdict(r)
        row = [q for q in json.load(open(r["outputs"]["sealed_record"]))["requirements"] if q["text"].startswith("Fatigue")][0]
        return (v, det) if "machined" not in json.dumps(row) else ("fail", "assumption is in the record")


# ================================================================================================================== thermal, section, half planes
@case("thermal-cooling", "lifecycle.thermal_check", "bad", "a steel bar between rigid walls cooled 200 K pulls 207000 x 11.7e-6 x 200 = 484 MPa against 250")
def _():
    return verify({"stages": {"thermal": [{"name": "bar", "kind": "restrained", "E_mpa": 207000, "alpha": 11.7e-6, "dT_k": -200, "limit_mpa": 250}]}})


@case("thermal-unknown-kind", "lifecycle.thermal_check", "bad", "a thermal kind that does not exist, to be refused by name", "heldout")
def _():
    return verify({"stages": {"thermal": [{"name": "x", "kind": "meltdown", "limit_c": 50}]}})


@case("good-thermal", "lifecycle.thermal_check", "good", "the same bar cooled 50 K: 121 MPa of 250", "heldout")
def _():
    return verify({"stages": {"thermal": [{"name": "bar", "kind": "restrained", "E_mpa": 207000, "alpha": 11.7e-6, "dT_k": 50, "limit_mpa": 250}]}})


SEC = {"name": "post", "part": "arm", "axis": "x", "at": 500, "material": "1018_cold_drawn", "required_n": 2.0}          # 10 x 10 mm section: A 100 mm2, W = 1000/6 mm3


@case("section-arm-sign", "lifecycle.section_check", "bad", "12 kN on a 10 x 10 bar, 1.4 mm off centre on the far side: 120 + 100.8 = 221 MPa on one fibre, n 1.68 of 2; with the arm negative the two parts cancelled to 19 MPa")
def _():
    return verify({"model": "m.py", "stages": {"section": [{**SEC, "load_n": 12000, "arm_mm": -1.4}]}}, {"m.py": ARM})


@case("good-section", "lifecycle.section_check", "good", "5 kN centred on the same bar: 50 MPa against 370", "heldout")
def _():
    return verify({"model": "m.py", "stages": {"section": [{**SEC, "load_n": 5000, "arm_mm": 0.0}]}}, {"m.py": ARM})


@case("section-zero-load", "lifecycle.section_check", "bad", "a strength row with a load of zero, to be refused by name", "heldout")
def _():
    return verify({"model": "m.py", "stages": {"section": [{**SEC, "load_n": 0, "arm_mm": 10.0}]}}, {"m.py": ARM})


@case("halfplane-no-planes", "lifecycle.halfplane_check", "bad", "a keep-out check with no planes keeps nothing out")
def _():
    return verify({"model": "m.py", "stages": {"halfplane": [{"name": "keep out", "part": "arm", "planes": []}]}}, {"m.py": ARM})


# ================================================================================================================== clash stage and the cache
@case("good-slider", "verify.clash", "good", "the slider stops 5 mm short of the post at full travel")
def _():
    return verify({"model": "m.py", "stages": {"clash": {"n": 5}}}, {"m.py": SLIDER})


@case("slider-hits", "verify.clash", "bad", "the slider runs 3 mm into the post at full travel", "heldout")
def _():
    return verify({"model": "m.py", "set": {"gap": -3.0}, "stages": {"clash": {"n": 5}}}, {"m.py": SLIDER})


@case("clash-open-untraced", "verify.clash", "bad", "the clash stage lists 'motion' and 'limits' as open by design and both fail: explain.md must name it")
def _():
    with tmp() as d:
        open(os.path.join(d, "m.py"), "w").write(SLIDER)
        r = run_manifest({"model": "m.py", "set": {"gap": -3.0}, "stages": {"clash": {"n": 5, "open": ["motion", "limits"]}}}, d)
        v, det = verdict(r)
        return (v, det) if "motion" not in open(r["outputs"]["explain"]).read() else ("fail", "the record names the open check")


@case("clash-open-misspelled", "verify.clash", "bad", "'open' names a check that does not exist, to be refused by name", "heldout")
def _():
    return verify({"model": "m.py", "stages": {"clash": {"n": 5, "open": ["moton"]}}}, {"m.py": SLIDER})


def _stale(first, second, man, keep_stat=None):
    """verify once, change the input file, verify again with the same cache"""
    with tmp() as d:
        def put(files):
            for n, txt in files.items():
                p = os.path.join(d, n)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                st = os.stat(p) if os.path.exists(p) else None
                open(p, "w").write(txt)
                if n == keep_stat and st:
                    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        put(first)
        man = {**man, "_dir": os.path.join(d, "job")}
        os.makedirs(man["_dir"], exist_ok=True)
        v, det = verdict(run_manifest(man, d, "o1"))
        assert v == "pass", ("the first run must pass", det)
        put(second)
        return verdict(run_manifest(man, d, "o2"))


@case("cache-model-outside-folder", "verify.cache", "bad", "the model lives in ../lib; after the first run it is edited so the slider hits the post. The second run must not replay the first")
def _():
    return _stale({"lib/m.py": SLIDER}, {"lib/m.py": SLIDER.replace('"gap": 5.0', '"gap": -3.0')}, {"model": "../lib/m.py", "stages": {"clash": {"n": 5}}})


READS = MODEL % '    import os; gap = float(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), %r)).read())'


@case("cache-same-size-same-mtime", "verify.cache", "bad", "the model reads gap.txt (' 5.0' then '-3.0': same size, mtime kept, as cp -p does)", "heldout")
def _():
    return _stale({"job/m.py": READS % "gap.txt", "job/gap.txt": " 5.0"}, {"job/gap.txt": "-3.0"}, {"model": "m.py", "stages": {"clash": {"n": 5}}}, keep_stat="job/gap.txt")


@case("cache-data-outside-folder", "verify.cache", "bad", "the model is in the folder but reads ../lib/gap.txt, which changes", "heldout")
def _():
    return _stale({"job/m.py": READS % "../lib/gap.txt", "lib/gap.txt": "5.0"}, {"lib/gap.txt": "-3.0"}, {"model": "m.py", "stages": {"clash": {"n": 5}}})


@case("good-cache-replay", "verify.cache", "good", "nothing changed between the two runs")
def _():
    return _stale({"job/m.py": SLIDER}, {}, {"model": "m.py", "stages": {"clash": {"n": 5}}})


# ================================================================================================================== drives
ARM_LOAD = {"part": "arm", "world_point": [100, 0, 0], "at": {"j": 0.0}}


def drive(spec, model=ARM, load=None):
    return verify({"model": "m.py", "stages": {"drives": [{"name": "d", "loads": load or [], "parts": [], "n": 3, "nodes": 3, **spec}]}}, {"m.py": model})


NEMA17 = {"name": "17HS19-2004S1", "current_a": 2.2}       # vendor chart: 41.2 N cm at and below 100 rpm, chart current 2.2 A
SLOW = {"from": 0.0, "to": 1.0, "accel": 10.0, "vmax": 1.0}


@case("good-drive", "drives.check_drive", "good", "0.2 N m against the chart's 0.412 N m: 2.06 of a required 1.5")
def _():
    return drive({"joint": "j", "profile": SLOW, "motor": NEMA17, "transmission": {"kind": "direct"}}, load=[{**ARM_LOAD, "force": [0, 0, -2.0]}])


@case("drive-weak", "drives.check_drive", "bad", "0.35 N m against 0.412 N m: 1.18 of a required 1.5", "heldout")
def _():
    return drive({"joint": "j", "profile": SLOW, "motor": NEMA17, "transmission": {"kind": "direct"}}, load=[{**ARM_LOAD, "force": [0, 0, -3.5]}])


@case("drive-rounding", "drives.check_drive", "bad", "0.27554 N m against 0.412 N m is 1.4953x; rounded to two places it read 1.50 and passed")
def _():
    return drive({"joint": "j", "profile": SLOW, "motor": NEMA17, "transmission": {"kind": "direct"}}, load=[{**ARM_LOAD, "force": [0, 0, -2.7553]}])


@case("drive-percent-efficiency", "drives.check_drive", "bad", "worm efficiency typed as 60 (percent): 20 N m / (40 x 0.6) = 0.83 N m is twice what the motor has")
def _():
    return drive({"joint": "j", "profile": SLOW, "motor": NEMA17, "transmission": {"kind": "worm", "ratio": 40, "efficiency": {"dynamic": 60}}}, load=[{**ARM_LOAD, "force": [0, 0, -200.0]}])


@case("belt-ignores-gravity", "drives.check_drive", "bad", "a vertical belt axis lifts 10 kg on 40 mm per turn: 98 N x 6.37 mm = 0.62 N m, over the motor's 0.41; the belt branch used the inertia alone")
def _():
    return drive({"joint": "z", "profile": {"from": 0.0, "to": 50.0, "accel": 100.0, "vmax": 20.0}, "lumped": [{"part": "car", "mass_kg": 10.0, "point": [0, 0, 0], "rg_mm": 10.0}], "motor": NEMA17,
                  "transmission": {"kind": "belt", "travel_per_rev_mm": 40, "moving_mass_kg": 10.0}}, LIFT, [{"part": "car", "point": [0, 0, 0], "gravity_kg": 10.0}])


@case("worm-rotor-inertia", "drives.check_drive", "bad", "rotor 2700 g cm2, worm 40:1, joint at 2000 deg/s2: J alpha = 2.7e-4 x 40 x 34.9 = 0.377 N m before any load (1.09x of 0.412); the worm branch dropped the rotor", "heldout")
def _():
    return drive({"joint": "j", "profile": {"from": 0.0, "to": 2.0, "accel": 2000.0, "vmax": 15.0}, "motor": NEMA17, "rotor_inertia_gcm2": 2700, "transmission": {"kind": "worm", "ratio": 40, "efficiency": {"dynamic": 0.6}}},
                 load=[{**ARM_LOAD, "force": [0, 0, -1.0]}])


@case("screw-jams", "drives.check_drive", "bad", "lead 30 on a 5 mm pitch diameter at mu 0.6: mu' l = 18.6 > pi d = 15.7, no torque raises the load; the formula goes negative and the margin read infinite")
def _():
    return drive({"joint": "z", "profile": {"from": 0.0, "to": 50.0, "accel": 100.0, "vmax": 20.0}, "motor": NEMA17, "transmission": {"kind": "screw", "lead_mm": 30, "pitch_dia_mm": 5, "mu": [0.6]}},
                 LIFT, [{"part": "car", "point": [0, 0, 0], "gravity_kg": 1.0}])


@case("drive-over-current", "drives.check_drive", "bad", "the motor is run at 6 A on a 2.2 A rating", "heldout")
def _():
    return drive({"joint": "j", "profile": SLOW, "motor": {"name": "17HS19-2004S1", "current_a": 6.0}, "transmission": {"kind": "direct"}}, load=[{**ARM_LOAD, "force": [0, 0, -2.0]}])


@case("drive-past-chart", "drives.check_drive", "bad", "a 2 mm screw at 60 mm/s turns 1800 rpm, past the chart's 1200", "heldout")
def _():
    return drive({"joint": "z", "profile": {"from": 0.0, "to": 200.0, "accel": 1000.0, "vmax": 60.0}, "motor": NEMA17, "transmission": {"kind": "screw", "lead_mm": 2, "pitch_dia_mm": 7, "mu": [0.1]}},
                 LIFT, [{"part": "car", "point": [0, 0, 0], "gravity_kg": 1.0}])


@case("statics-no-rating", "verify.statics", "bad", "a 20 N m holding load with no rating given for the joint compares with nothing, yet the row says it holds 'with the required margin'")
def _():
    return verify({"model": "m.py", "stages": {"statics": {"loads": [{**ARM_LOAD, "force": [0, 0, -200.0]}]}}}, {"m.py": ARM})


@case("statics-misspelled-joint", "verify.statics", "bad", "the rating (1 N m against 20) is filed under a joint name that does not exist", "heldout")
def _():
    return verify({"model": "m.py", "stages": {"statics": {"loads": [{**ARM_LOAD, "force": [0, 0, -200.0]}], "ratings": {"J": 1.0}}}}, {"m.py": ARM})


@case("good-statics", "verify.statics", "good", "20 N m against a 40 N m rating at 1.5x", "heldout")
def _():
    return verify({"model": "m.py", "stages": {"statics": {"loads": [{**ARM_LOAD, "force": [0, 0, -200.0]}], "ratings": {"j": 40.0}}}}, {"m.py": ARM})


# ================================================================================================================== judge / evidence
def evidence(req):
    import ezdxf
    with tmp() as d:
        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        doc.modelspace().add_lwpolyline([(0, 0), (100, 0), (100, 40), (0, 40)], close=True)
        doc.saveas(os.path.join(d, "p.dxf"))
        return verdict(verb("cad", "evidence", {"design": {"name": "t", "revision": "r1", "date": "2027-01-01"}, "data_class": "public-unclassified", "requirements": [{"id": "R1", "text": "x", "verify": req}], "_dir": d}, os.path.join(d, "o")))


PLATE = {"name": "p", "dxf": "p.dxf", "stock_in": 0.25, "material": "6061", "supports": [{"edge": "x_min"}], "loads": [{"at": [100, 20], "r": 4, "force": [0, -300]}]}     # 6 F L / (t h^2) = 17.7 MPa
DRV = {"name": "d", "holding_nm": 1.0, "rated_a": 2.0, "run_a": 2.0, "need_nm": 0.3}


@case("good-plate", "judge.plate_judge", "good", "a 6.35 x 40 mm cantilever, 300 N at 100 mm: 17.7 MPa in 6061-T6")
def _():
    return evidence({"kind": "plate", "plate": PLATE})


@case("plate-no-loads", "judge.plate_judge", "bad", "an empty list of loads proves nothing about strength")
def _():
    return evidence({"kind": "plate", "plate": {**PLATE, "loads": []}})


@case("plate-mm-as-inch", "judge.plate_judge", "bad", "stock_in typed as 6.35 (mm): a 161 mm thick 'plate' 40 mm wide hides 451 MPa at 7.6 kN", "heldout")
def _():
    return evidence({"kind": "plate", "plate": {**PLATE, "stock_in": 6.35, "loads": [{"at": [100, 20], "r": 4, "force": [0, -7650]}]}})


@case("good-motor", "judge.drive_judge", "good", "1.0 N m against a hand-calculated 0.3 N m", "heldout")
def _():
    return evidence({"kind": "drive", "drive": DRV})


@case("motor-negative-need", "judge.drive_judge", "bad", "a need of -5 N m is 5 N m the other way, five times what the motor has")
def _():
    return evidence({"kind": "drive", "drive": {**DRV, "need_nm": -5.0}})


@case("motor-derate-above-one", "judge.drive_judge", "bad", "a derate of 90 (percent) multiplies the motor by 90; it needs 2 N m and has 0.9", "heldout")
def _():
    return evidence({"kind": "drive", "drive": {**DRV, "need_nm": 2.0, "derate": 90}})


# ================================================================================================================== the seal
def sealed(edit, rerun=True, reseal=True, touch=None):
    """a true record, edited after the fact, (optionally) sealed again, then given to `assure verify`"""
    from phlasma.assure import seal as S
    with tmp() as d:
        r = run_manifest({"stages": {"thermal": [GROWTH, {**GROWTH, "name": "second", "limit_mm": 0.02}]}}, d)
        assert r["status"] == "ok"
        rec = json.load(open(r["outputs"]["sealed_record"]))
        work = os.path.join(d, "o", "work")
        edit(rec)
        if touch:
            open(os.path.join(work, touch), "a").write(" ")
        if reseal:
            rec = S.seal(rec, signer="someone")
        json.dump(rec, open(os.path.join(d, "r.json"), "w"))
        return verdict(verb("assure", "verify", {"record": os.path.join(d, "r.json"), "base": work, "rerun": rerun, "_dir": d}, os.path.join(d, "v")))


@case("good-seal", "assure.verify", "good", "an untouched record, sealed again")
def _():
    return sealed(lambda r: None)


@case("seal-edited", "assure.verify", "bad", "a value changed in the sealed file")
def _():
    return sealed(lambda r: r["requirements"][0]["result"].__setitem__("value", 0.001), reseal=False)


@case("seal-status-contradicts-number", "assure.verify", "bad", "the row's number is changed to 5 mm of an allowed 1 mm, the status left 'verified', and the record sealed again")
def _():
    return sealed(lambda r: r["requirements"][0]["result"].__setitem__("value", 5.0), rerun=False)


@case("seal-row-added", "assure.verify", "bad", "a verified row that no job ever held is added, the counts raised, and the record sealed again", "heldout")
def _():
    def e(r):
        r["requirements"].append({**copy.deepcopy(r["requirements"][0]), "id": "R99", "text": "survives a 1 m drop"})
        r["counts"]["verified_imported"] += 1
    return sealed(e)


@case("seal-number-polished", "assure.verify", "bad", "a row's margin is polished (0.01 mm to 0.0001 mm) and sealed again; the re-run must notice the number, not only the status", "heldout")
def _():
    return sealed(lambda r: r["requirements"][0]["result"].__setitem__("value", 0.0001))


@case("seal-input-changed", "assure.verify", "bad", "the work file behind the record is changed after sealing", "heldout")
def _():
    return sealed(lambda r: None, touch="thermal.json")


# ================================================================================================================== electrical
def elec(edit):
    j = json.load(open(os.path.join(ROOT, "examples", "elec", "demo_two_axis.json")))
    edit(j)
    return verify(with_ok(electrical={"job": "e.json"}), {"e.json": json.dumps(j)})


def _motors(n, amps):
    def e(j):
        j["drivers"], j["cables"] = [], []
        for c in ("A1", "A2", "B1", "B2"):
            j["nets"].pop("A_" + c)
        j["parts"] = [p for p in j["parts"] if p["type"] != "stepper"]
        for i in range(n):
            j["parts"].append({"ref": f"M{i}", "type": "stepper", "model": "17HS19-2004S1"})
            for c in ("A1", "A2", "B1", "B2"):
                j["nets"][f"N{i}_{c}"] = [f"M{i}.{c}", f"U1.M{i}_{c}"]
            j["drivers"].append({"motor": f"M{i}", "board": "U1", "socket": f"M{i}", "type": "tmc2209_v1_3", "run_current_a": amps, "cooled": True})
    return e


@case("good-elec", "elec.checks", "good", "the bundled one-axis demo, well inside its 6.5 A supply")
def _():
    return elec(lambda j: None)


@case("brown-out", "elec.checks.power", "bad", "five axes at 1.95 A: 2.5 x 2 I^2 R / 24 V each, peaks sum past the supply's 6.5 A: it browns out when they start together; the check only warned")
def _():
    return elec(_motors(5, 1.95))


@case("unpowered-board", "elec.checks.power", "bad", "the contactor's output goes nowhere: the board and motor have no supply, and loads off the tree were dropped from the budget", "heldout")
def _():
    return elec(lambda j: j["nets"].__setitem__("V24_SW", ["U1.MOTOR_PWR+", "U1.LOGIC_PWR+"]))


@case("no-supply", "elec.checks.power", "bad", "the power supply is deleted from the design", "heldout")
def _():
    def e(j):
        j["parts"] = [p for p in j["parts"] if p["ref"] != "PSU"]
        j["nets"] = {k: [x for x in v if not x.startswith("PSU.")] for k, v in j["nets"].items()}
        j["cables"] = []
    return elec(e)


@case("driver-negative-current", "elec.checks.drivers", "bad", "a run current of -3 A (the driver's limit is 2 A)")
def _():
    return elec(lambda j: j["drivers"][0].__setitem__("run_current_a", -3.0))


# ================================================================================================================== generators
def generate(name, req):
    with tmp() as d:
        r = verb("cad", name, {"name": "g", **req, "_dir": d}, os.path.join(d, "o"))
        v, det = verdict(r)
        p = os.path.join(d, "o", name + ".json")
        return v, det, json.load(open(p)), {n: os.path.join(d, "o", n) for n in os.listdir(os.path.join(d, "o"))}


@case("gear-negative-torque", "spur_gear", "bad", "torque -200 N m (the other way round) on the smallest gear in the list")
def _():
    return generate("spur_gear", {"ratio": 3.0, "pinion_rpm": 600, "torque_nm": -200})[:2]


@case("gear-factor-below-one", "spur_gear", "bad", "design factor 0.3: teeth run at over three times yield", "heldout")
def _():
    return generate("spur_gear", {"ratio": 3.0, "pinion_rpm": 600, "torque_nm": 40, "design_factor": 0.3})[:2]


@case("vessel-negative-pressure", "pressure_vessel", "bad", "-10 MPa: vacuum or external pressure, which the module says it does not check, passed with a 1 mm cap")
def _():
    return generate("pressure_vessel", {"pressure_mpa": -10, "inner_diameter_mm": 60, "length_mm": 150})[:2]


def cap_centre_stress(p, r0, a, t, nu):
    """circular plate, pressure p on r < r0, held at radius a (simply supported). Solved here by quadrature of D d/dr[(1/r) d(r phi)/dr] = -Q, M_r(a) = 0."""
    n = 20000
    h = a / n
    G = I = 0.0                      # G = integral of Q/D from 0 to r; I = integral of r G
    for i in range(n):
        r = (i + 0.5) * h
        Q = p * r / 2 if r < r0 else p * r0 * r0 / (2 * r)
        G += Q * h / 2
        I += r * G * h
        G += Q * h / 2
    # phi = g0 r / 2 - I(r) / r; M_r = D (phi' + nu phi / r), phi' = g - phi / r, g = g0 - G  ->  M_r(a) = 0 gives g0
    g0 = (G - (1 - nu) * I / a ** 2) / ((1 + nu) / 2)
    return 6 * (1 + nu) / 2 * g0 / t ** 2


@case("vessel-cap-span", "pressure_vessel", "bad", "the cap is held by bolts outside the tube, so it spans the bolt circle; sized over the bore alone its true factor is about 1.3 where 2 was promised")
def _():
    v, det, s, _f = generate("pressure_vessel", {"pressure_mpa": 2, "inner_diameter_mm": 60, "length_mm": 150})
    assert abs(cap_centre_stress(1, 30, 30, 1, .33) / (3 * 3.33 * 900 / 8) - 1) < 1e-3
    n = 276.0 / cap_centre_stress(2.0, 30.0, s["bolt_circle_radius_mm"], s["cap_thickness_mm"], 0.33)
    return (v if n < 1.99 else "fail"), f"independent yield factor of the cap {n:.2f}"


@case("good-vessel", "pressure_vessel", "good", "0.5 MPa in a 60 mm bore: an easy tube", "heldout")
def _():
    return generate("pressure_vessel", {"pressure_mpa": 0.5, "inner_diameter_mm": 60, "length_mm": 150})[:2]


@case("key-nan-torque", "shaft_key", "bad", "torque NaN", "heldout")
def _():
    return generate("shaft_key", {"shaft_diameter_mm": 20, "hub_length_mm": 40, "torque_nm": float("nan")})[:2]


@case("good-key", "shaft_key", "good", "20 N m on a 20 mm shaft")
def _():
    return generate("shaft_key", {"shaft_diameter_mm": 20, "hub_length_mm": 40, "torque_nm": 20})[:2]


@case("shaft-load-outside-span", "shaft_bearing", "bad", "load position 1.3 is an overhung load; the module's formulas are for a load between the bearings", "heldout")
def _():
    return generate("shaft_bearing", {"radial_load_n": 100, "span_mm": 60, "rpm": 500, "required_life_h": 1000, "load_position": 1.3})[:2]


@case("shaft-past-static-rating", "shaft_bearing", "bad", "10.4 kN at 1 rpm for 10 h: 5.2 kN on each 6004, whose static rating is 5.0 kN (a turning ball bearing needs fs of at least 1)", "dev",
      "Koyo bearing knowledge table 5-10; NSK 6004 C0r 5000 N as in shaft_bearing.py")
def _():
    return generate("shaft_bearing", {"radial_load_n": 10400, "span_mm": 20, "rpm": 1, "required_life_h": 10, "min_bore_mm": 20})[:2]


@case("shaft-step-not-drawn", "shaft_bearing", "bad", "a stepped shaft (18 mm body, smaller seats) is verified, but shaft.step is a plain rod of the seat diameter")
def _():
    from build123d import import_step
    with tmp() as d:
        r = verb("cad", "shaft_bearing", {"name": "g", "radial_load_n": 200, "span_mm": 120, "rpm": 500, "required_life_h": 2000, "body_diameter_mm": 18, "fillet_radius_mm": 1.5, "min_bore_mm": 12, "_dir": d}, os.path.join(d, "o"))
        v, det = verdict(r)
        b = import_step(r["outputs"]["shaft_step"]).bounding_box().size
        across = sorted((b.X, b.Y, b.Z))[1]
        return (v if across < 17.9 else "fail"), f"drawn shaft is {across:.2f} mm across; 18 mm was verified"


@case("spring-cycles-ignored", "spring", "bad", "5 million cycles asked; fatigue was only checked from 1e7 up. The 0.5 mm wire returned has a Gerber factor of 0.62", "heldout")
def _():
    return _spring_fatigue({"force_n": 10, "deflection_mm": 5, "max_od_mm": 12, "cycles": 5e6})


def _spring_fatigue(req):
    v, det, s, _f = generate("spring", req)
    d, C = s["wire_mm"], s["index"]
    sut = 2211 / d ** 0.145
    ssu, tau = 0.67 * sut, (4 * C + 2) / (4 * C - 3) * 8 * req["force_n"] / 2 * C * d / (math.pi * d ** 3)
    sse = 241 / (1 - (379 / ssu) ** 2)                # Gerber ordinate through Zimmerli's (379, 241) MPa
    n = 0.5 * (ssu / tau) ** 2 * (tau / sse) * (-1 + math.sqrt(1 + (2 * sse / ssu) ** 2))
    return (v if n < 1.0 else "fail"), f"independent Gerber factor {n:.2f}"


@case("good-spring", "spring", "good", "40 N at 15 mm inside 25 mm, static")
def _():
    return generate("spring", {"force_n": 40, "deflection_mm": 15, "max_od_mm": 25})[:2]


@case("jack-zero-speed", "screw_jack", "bad", "speed -5 mm/s: a raising speed must be positive", "heldout")
def _():
    return generate("screw_jack", {"load_n": 500, "stroke_mm": 100, "speed_mm_s": -5})[:2]


@case("good-jack", "screw_jack", "good", "500 N over 100 mm at 5 mm/s", "heldout")
def _():
    return generate("screw_jack", {"load_n": 500, "stroke_mm": 100, "speed_mm_s": 5})[:2]


@case("jack-factor-below-one", "screw_jack", "bad", "motor margin 0.2: the motor stalls at a fifth of the load")
def _():
    return generate("screw_jack", {"load_n": 3000, "stroke_mm": 100, "speed_mm_s": 20, "margin": 0.2})[:2]
