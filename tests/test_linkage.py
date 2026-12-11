"""closed-loop linkage kinematics against the closed-form four-bar (Freudenstein) and Grashof classification."""
import math
import pytest
from phlasma.cad import linkage as L

G, C, K, R = 4.0, 1.5, 4.5, 3.5          # ground, crank, coupler, rocker: Grashof crank-rocker (1.5 + 4.5 <= 4 + 3.5)


def _job(sweep=(0, 360), tm=True):
    j = {"points": {"o": [0, 0], "p": [G, 0], "a": [1.5, 0.1], "b": [3.0, 3.0]}, "ground": ["o", "p"],
         "links": [["o", "a", C], ["a", "b", K], ["p", "b", R]], "driver": {"from": "o", "to": "a", "ref": "p"}, "sweep": list(sweep)}
    if tm:
        j["transmission"] = {"coupler": ["a", "b"], "output": ["p", "b"]}
    return j


def test_classification():
    assert "crank-rocker" in L.classify_fourbar(G, C, K, R)["class"]
    assert not L.classify_fourbar(4, 3, 2, 8)["grashof"]
    assert "double-crank" in L.classify_fourbar(1.0, 2.0, 2.5, 2.2)["class"]
    assert L.classify_fourbar(3, 1, 3, 1)["change_point"]


def test_sweep_matches_freudenstein_on_one_branch():
    rows = L.sweep(_job(), [20, 40, 60, 80, 100])
    assert all(r["ok"] for r in rows)
    for r in rows:
        p, b = r["points"]["p"], r["points"]["b"]
        t4 = math.degrees(math.atan2(b[1] - p[1], b[0] - p[0]))
        cands = [L.freudenstein_output(G, C, K, R, r["theta"], br) for br in (1, -1)]
        # rocker angle is measured at the rocker pivot from the ground line (o->p is +x, so the angle about p from +x)
        assert min(abs(((t4 - c) + 180) % 360 - 180) for c in cands) < 1e-5


def test_full_turn_is_reachable_and_transmission_reported():
    out, rows = L.analyse(_job(), n=73)
    assert out["reachable"] == 73 and not out["singular_deg"]
    assert 0 < out["min_transmission_deg"] < 90


def test_unreachable_pose_is_reported_not_faked():
    # a long crank: 1.5 -> 5.0 makes the loop impossible past some angles (non-Grashof)
    j = _job(); j["links"][0][2] = 5.0
    j["points"]["a"] = [5.0, 0.1]
    out, rows = L.analyse(j, n=37)
    assert out["unreachable_deg"]
