"""fold: sizes and volumes from plane trigonometry, and a refusal with a reason for what cannot fold. More cases, good and bad, in tests/breakit/cases_cadgen2.py."""
import math

import pytest

bd = pytest.importorskip("build123d")
from phlasma.cad import part_check as PC
from phlasma.cad.verbs import VERBS
from phlasma.cad.volume import volume
from phlasma.core.jobs import run_verb

K = 0.33
SHEET = [[0, 0], [100, 0], [100, 40], [0, 40]]


def bend(x=60, deg=90, r=3, way="up", **k):
    return {"id": f"b{x}", "line": [[x, 0], [x, 40]], "angle": deg, "r": r, "dir": way, **k}


def run(tmp_path, outline=SHEET, bends=None, t=2, k=K, fixed=(5, 5), **kw):
    return run_verb("cad", "fold", VERBS["fold"], {"t": t, "k": k, "outline": outline, "bends": bends or [bend()], "fixed": list(fixed), **kw}, str(tmp_path), echo=False)


@pytest.mark.parametrize("where, before", [("centre", 0.5), ("start", 0.0), ("end", 1.0)])
@pytest.mark.parametrize("way", ["up", "down"])
@pytest.mark.parametrize("deg", [45, 90, 135])
def test_one_bend_lands_where_trigonometry_puts_it(tmp_path, where, before, way, deg):
    r = run(tmp_path, bends=[bend(deg=deg, way=way, line_at=where)])
    assert r["status"] == "ok", r.get("failed_checks") or r.get("error")
    a, w = math.radians(deg), (3 + K * 2) * math.radians(deg)
    x0, leg = 60 - before * w, 40 - (1 - before) * w
    # a point on the inside face at the far edge: round the bend centre (x0, t + 3) at radius 3, then straight on
    x, z = x0 + 3 * math.sin(a) + leg * math.cos(a), 2 + 3 * (1 - math.cos(a)) + leg * math.sin(a)
    n = (-math.sin(a), math.cos(a))
    if way == "down":
        z, n = 2 - z, (n[0], -n[1])
    s = PC.Inside(PC.read_step(r["outputs"]["step"]))
    back = (-math.cos(a), -math.sin(a) * (1 if way == "up" else -1))             # from the far edge into the leg
    for d, e, solid in ((.05, .05, True), (-.05, .05, False), (.05, -.05, False), (1.95, .05, True), (2.05, .05, False)):
        assert s((x + back[0] * e - n[0] * d, 20, z + back[1] * e - n[1] * d)) == solid, (d, e)
    assert volume(PC.read_step(r["outputs"]["step"]))[0] == pytest.approx(40 * 2 * (100 - w) + a * 4 * 2 * 40, rel=1e-6)


def test_outline_arc_and_holes_inside_the_bend(tmp_path):
    """a half-round R2 notch on the bend line's end and a dia 1 hole in the middle of the bend: both stretch with it, by the middle radius over the neutral one"""
    notch = [[0, 0], [100, 0], [100, 40], [62, 40, {"c": [60, 40], "ccw": False}], [58, 40], [0, 40]]
    assert run(tmp_path, outline=notch, holes=[{"d": 1, "at": [60, 20]}])["failed_checks"] == ["openings_clear_of_bends"]           # a hole in a bend has to be asked for by name
    r = run(tmp_path, outline=notch, holes=[{"d": 1, "at": [60, 20]}], allow_near_bend=["hole 1"])
    assert r["status"] == "ok", r.get("failed_checks") or r.get("error")
    w = (3 + K * 2) * math.pi / 2
    want = 2 * (40 * (100 - w) + (40 * w - math.pi * 2 - math.pi / 4) * (math.pi / 2 * 4) / w)
    assert volume(PC.read_step(r["outputs"]["step"]))[0] == pytest.approx(want, rel=1e-6)


@pytest.mark.parametrize("why, kw", [
    ("tear", {"bends": [{"id": "a", "line": [[60, 0], [60, 20]], "angle": 90, "r": 3, "dir": "up"}]}),
    ("overlap", {"bends": [bend(60), bend(63)]}),
    ("fixed point", {"fixed": [60, 20]}),
    ("K-factor", {"k": 0.9}),
    ("not on the sheet", {"bends": [bend(130)]}),
    ("outline crosses", {"outline": [[0, 0], [100, 0], [0, 40], [100, 40]]}),
    ("unknown keys", {"thickness": 2}),
    ("angle", {"bends": [bend(deg=300)]}),
    ("arc", {"outline": [[0, 0], [100, 0, {"c": [90, 15], "ccw": True}], [100, 40], [0, 40]]}),
    ("off the sheet", {"holes": [{"d": 5, "at": [200, 20]}]}),
])
def test_refused_with_the_reason(tmp_path, why, kw):
    r = run(tmp_path, **kw)
    assert r["status"] == "bad_job" and why in r["error"], r.get("error") or r["status"]


def test_a_part_folded_into_itself_is_not_ok(tmp_path):
    """90 degree bends 20 apart with a long last leg, all the same way, come back through the first leg"""
    r = run(tmp_path, outline=[[0, 0], [160, 0], [160, 40], [0, 40]], bends=[bend(x, r=2) for x in (40, 60, 80, 100)])
    assert r["status"] == "check_failed" and r["failed_checks"], r


def test_a_lug_standing_in_a_notch_unfolds(tmp_path):
    """most of the plate lies beyond the bend line, on the lug's own side: unfold once laid such a lug back over the plate and called a good part unmakeable"""
    from phlasma.cad.fold import verb
    out = [[0, 0], [100, 0], [100, 100], [62, 100], [62, 18], [60, 18], [60, 70], [40, 70], [40, 18], [38, 18], [38, 100], [0, 100]]
    r = verb({"name": "lug", "t": 2, "k": 0.4, "outline": out, "fixed": [10, 50], "bends": [{"id": "b", "line": [[40, 22], [60, 22]], "angle": 90, "r": 2, "dir": "up"}]}, str(tmp_path), lambda *a, **k: None)
    assert all(c["pass"] for c in r["checks"].values()), r["checks"]
