"""Smoke tests for the hand form and the glove verb. Run: PYTHONPATH=. python3 -m pytest tests/test_glove.py -q"""
import os

import pytest

pytest.importorskip("warp")
from phlasma.core.jobs import run_verb
from phlasma.garment import VERBS, hand

JOB = os.path.join(os.path.dirname(__file__), "..", "examples", "garment", "glove_L.json")


def test_hand_form_measures():
    V, F = hand.build_mesh(res_mm=2.0)
    m = hand.measures(V, F)
    assert abs(m["length"] - 190) < 2            # wrist crease to middle fingertip
    assert abs(m["knuckle_girth"] - 216) < 8     # hand circumference at the knuckles
    assert 170 < m["wrist_girth"] < 190
    # webs sit where the pattern's crotches expect them (index/middle web is the origin)
    assert abs(m["web_index_middle_y"]) < 3


def test_glove_coarse_passes_gates(tmp_path):
    r = run_verb("garment", "glove", VERBS["glove"], JOB, str(tmp_path), echo=False, device="cpu", h=0.004, hand_res=2.0, render=False,
            sew_s=0.6, fill_s=0.8, seat_s=0.4,
                 relax_iters=10, relax_mu=-0.52)  # a 4 mm mesh cannot take the full-quality smoothing
    assert r["status"] == "ok"
    c = r["checks"]
    assert c["seams_closed"]["pass"] and c["no_penetration"]["pass"] and c["clipping"]["pass"]
    fit = r["fit"]
    assert set(fit["fingers"]) >= {"index", "middle", "ring", "little", "thumb"}
