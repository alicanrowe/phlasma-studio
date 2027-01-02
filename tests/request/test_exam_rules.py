"""The program, and the rule the blind sets are written to, take their screw holes from the same standard."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import exam_rules as X

from phlasma.request import factcheck as F, judge as J
from phlasma.request.synth._shared import SCREWS


def test_m10_as_iso_273_has_it():
    assert [a for a, _ in X.METRIC[10]] == [10.5, 11.0, 12.0]          # the limit of 10.9 that called an 11.0 mm hole wrong in set 8 was below the medium class
    assert X.limits("M10") == (10.07, 12.43) and X.limits("10 mm", "close") == (10.07, 10.68) and X.limits("1/4 in", "normal") == (7.14, 7.37)


def test_program_and_rule_agree():
    for k, rows in X.METRIC.items():
        name, (lo, hi) = f"M{k:g}", X.limits(f"M{k:g}")
        assert k not in J.SCREWS or tuple(a for a, _ in rows) == J.SCREWS[k][:3]
        assert name not in SCREWS or SCREWS[name]["hole"] == rows[1][0]
        assert k not in J.SCREWS or lo <= F.screw_range(name)[0] < F.screw_range(name)[1] <= hi
    for k, (_, *rows) in X.INCH.items():
        (lo, hi), (a, b, _) = X.limits(k), F.screw_range(k)
        assert F.INCH_ROOM[k] == tuple(rows) and lo <= a + 0.01 and b <= hi + 0.01, k


def test_check_of_a_set():
    e = {"id": "a", "text": "plate with four holes for M10 bolts", "expect": "part", "facts": [{"k": "holes", "d": [10, 10.9], "n": 4, "for": "M10"}]}
    assert "range for M10" in X.broken(e)[0]
    e["facts"] = [{"k": "holes", "d": [10.07, 12.43], "n": 4, "for": "M10"}, {"k": "center", "holes": [10.07, 10.9]}]
    assert "center" in X.broken(e)[0]
    e["facts"][1]["holes"] = [10.07, 12.43]
    assert not X.broken(e)
    del e["facts"][0]["for"]
    assert X.broken(e)[0].startswith("ASK") and not X.broken({**e, "no_screw_hole": "the request gives the hole"})
