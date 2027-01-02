import json
import math
import os

import numpy as np
import pytest

from phlasma.cad import tolerance as TL

EX = os.path.join(os.path.dirname(__file__), "..", "examples", "cad")


def test_linear_chain_matches_the_textbook_sums():
    # a 3-part stack gap = A - B - C: worst case is the sum of the tolerances, RSS their root sum of squares, whatever the nominals
    fn = lambda p: {"gap": p["A"] - p["B"] - p["C"]}
    nom = {"A": 50.0, "B": 20.0, "C": 25.0}
    tol = {"A": 0.10, "B": 0.05, "C": 0.08}
    r = TL.stack(fn, nom, tol, n=4000, dist="normal")["gap"]
    assert r["nominal"] == pytest.approx(5.0)
    assert r["worst_case"] == pytest.approx(0.23, rel=1e-9)
    assert r["rss"] == pytest.approx(math.sqrt(0.1 ** 2 + 0.05 ** 2 + 0.08 ** 2), rel=1e-9)
    # Monte Carlo on a linear model: sigma = RSS / 3 for +-t read as 3 sigma (clipping at +-t trims it a little)
    assert r["monte_carlo"]["sigma"] == pytest.approx(r["rss_sigma"], rel=0.06)
    assert r["monte_carlo"]["max"] <= 5.0 + 0.23 + 1e-9
    u = TL.stack(fn, nom, tol, n=4000, dist="uniform")["gap"]
    assert u["monte_carlo"]["sigma"] == pytest.approx(u["rss_sigma"], rel=0.05)
    assert sum(r["contribution_pct"].values()) == pytest.approx(100.0)


def _rocker_angle(g, a, b, c, crank_deg=60.0):
    """independent closed form: rocker angle from the ground line of a four-bar (ground g, crank a, coupler b, rocker c) by the law of cosines"""
    ax, ay = a * math.cos(math.radians(crank_deg)), a * math.sin(math.radians(crank_deg))
    d = math.hypot(g - ax, ay)
    phi = math.atan2(-ay, g - ax)                 # direction from crank tip to the rocker pivot
    # at the rocker pivot P=(g,0): triangle (A, P, B) with |AP| = d, |AB| = b, |PB| = c
    cosang = (c * c + d * d - b * b) / (2 * c * d)
    ang_at_p = math.acos(cosang)
    # direction from P to A, then B is on the upper side
    base = math.atan2(ay, ax - g)
    return math.degrees(base - ang_at_p) % 360.0


def test_four_bar_stack_follows_the_loop_and_matches_an_independent_closed_form():
    job = {"params": {"g": 4.0, "a": 1.5, "b": 4.5, "c": 3.5},
           "points": {"o": [0, 0], "p": [4, 0], "A": [0.7, 1.3], "B": [3, 3]},
           "lines": {"crank": ["o", "A"], "cpl": ["A", "B"], "rock": ["p", "B"], "gnd": ["o", "p"]},
           "constraints": [{"type": "fix", "p": "o", "x": 0, "y": 0}, {"type": "horizontal", "a": "o", "b": "p"}, {"type": "length", "line": "gnd", "d": "$g"},
                           {"type": "length", "line": "crank", "d": "$a"}, {"type": "length", "line": "cpl", "d": "$b"}, {"type": "length", "line": "rock", "d": "$c"},
                           {"type": "angle", "l1": "gnd", "l2": "crank", "deg": 60}]}
    fn = TL.sketch_model(job, {"bx": {"point": "B", "axis": "x"}, "by": {"point": "B", "axis": "y"}})
    nom = dict(job["params"])
    tol = {"g": 0.02, "a": 0.02, "b": 0.03, "c": 0.03}
    r = TL.stack(fn, nom, tol, n=300)
    # independent: the rocker tip B = P + c (cos th, sin th) with th from the law of cosines; its x sensitivity by central difference on that closed form
    def bx(p):
        th = math.radians(_rocker_angle(p["g"], p["a"], p["b"], p["c"]))
        return p["g"] + p["c"] * math.cos(th)
    for k in tol:
        h = 1e-6
        ref = (bx({**nom, k: nom[k] + h}) - bx({**nom, k: nom[k] - h})) / (2 * h)
        assert r["bx"]["sensitivity"][k] == pytest.approx(ref, rel=2e-3, abs=2e-4)
    assert r["bx"]["worst_case"] >= r["bx"]["rss"] > 0
    assert r["bx"]["monte_carlo"]["max"] - r["bx"]["monte_carlo"]["min"] <= 2 * r["bx"]["worst_case"] * 1.05


def test_design_parameter_propagates_through_the_mate_to_the_next_part():
    pytest.importorskip("build123d"); pytest.importorskip("trimesh"); pytest.importorskip("shapely")
    from phlasma.cad import design as D
    job = json.load(open(os.path.join(EX, "hinged_lid.design.json")))
    z0 = D.measure(job)["lid_top_front"][2]
    assert z0 == pytest.approx(10 + 4)                                     # base 10 + lid 4: the lid sits on the base top
    assert D.measure(job, {"bt": 12.5})["lid_top_front"][2] == pytest.approx(12.5 + 4)          # the base changed, the mate on the lid followed
    assert D.measure(job, {"lt": 7.0})["lid_top_front"][2] == pytest.approx(10 + 7)
    # opened 90 degrees about the hinge on the base's top edge: the lid stands up, so a point 80 mm out and lt up in the lid frame goes to x = -lt, z = bt + 80
    q = D.measure({**job, "at": {"hinge": 90.0}}, {"bt": 12.0})["lid_top_front"]
    assert q[0] == pytest.approx(-4.0, abs=1e-6) and q[2] == pytest.approx(12.0 + 80.0, abs=1e-6)
    with pytest.raises(D.DesignError):
        D.measure({**job, "joints": [{**job["joints"][0], "origin": [0, 0, "base.nonsense"]}]})
