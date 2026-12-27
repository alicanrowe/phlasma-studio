"""Stinger chisel bands: every Harold & Saxon dimension in chisel_params.json carries a band, a method and a dated source, and the band-tolerant
design (chisel_band_spec.json) passes every check at every lo/hi corner for all six chisels. The r14b design is kept as a control: it must still
fail the checks the bands exposed. The firmware's back-tilt fit is checked on synthetic sweeps. Deterministic, no CAD needed (the wedge vertices
are stored in the spec by stinger_chisel_band.py). Simulation only, nothing built."""
import importlib.util
import math
import os
import random

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "mech", "stinger_r14")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BAND = _load("stinger_chisel_band", os.path.join(EX, "stinger_chisel_band.py"))
FW = _load("stinger_run", os.path.join(EX, "firmware", "stinger_run.py"))


def test_every_value_has_band_method_source():
    chs, _ = BAND.load()
    assert [c["nominal_in"] for c in chs] == [0.25, 0.375, 0.5, 0.625, 0.75, 1.0]
    for c in chs:
        for k, v in c.items():
            if not isinstance(v, dict) or "band" not in v:
                continue
            lo, hi = v["band"]
            assert lo <= v["value"] <= hi, (c["nominal_in"], k)
            assert v["read"] == "2026-12-21" and "http" in v["source"] and v["method"], (c["nominal_in"], k)
            assert any(w in v["method"] for w in ("published", "photo-derived", "ASSUMED")), (c["nominal_in"], k)


def test_band_tolerant_design_passes_every_corner():
    chs, spec = BAND.load()
    assert spec["wedge_vertices_yz"]["value"], "run stinger_chisel_band.py once with CAD to store the wedge vertices"
    for c in chs:
        for name, r in BAND.checks(c, spec).items():
            assert r["pass"], (c["nominal_in"], name, r)


def test_r14b_design_fails_what_the_bands_exposed():
    chs, spec = BAND.load()
    failed = {name for c in chs for name, r in BAND.checks(c, spec, old=True).items() if not r["pass"]}
    for k in ("bevel angle error (RSS 0.11 / worst 0.26 deg)", "jaw closes on the widest blade", "thickest blade fits the slot",
              "plunger reaches the thinnest blade", "handle clear of the chamber bore"):
        assert k in failed, k


def test_plunger_fits_its_bore():
    """norelem 03077-08 datasheet drawing: L is the body with its collar L1, the pin stands H above the collar"""
    _, spec = BAND.load()
    d, g = spec["design"], spec["geometry"]
    p = d["plunger_stroke_mm"]["sourced"]
    recess = d["plunger_collar_recess_mm"]["value"]
    assert d["plunger_bore_depth_mm"]["value"] >= p["L_mm"] - p["L1_mm"] + 0.3
    assert math.isclose(d["plunger_counterbore_depth_mm"]["value"], recess + p["L1_mm"])
    assert p["stroke_H_mm"] - recess >= d["plunger_stroke_mm"]["value"]          # the reach the band check uses
    lo, hi = g["reference_face_u_mm"]["value"]
    r = p["D2_mm"] / 2
    assert lo <= g["plunger_u_mm"]["value"] - r and g["plunger_u_mm"]["value"] + r <= hi          # pushes under the reference face


def test_back_parallel_fit_recovers_the_kink():
    rnd = random.Random(14)
    for true in (-0.31, 0.0, 0.12, 0.27):
        pts = []
        for j in range(21):
            p = -0.5 + 0.05 * j
            a, b = 3.1, 2.44           # mm/deg either side of the kink: tip 177.7 mm and the guide front 139.6 mm from the trunnion axis
            z = 300.0 + (a * (p - true) if p < true else b * (p - true))
            pts.append((p, round(z + rnd.uniform(-0.005, 0.005), 2)))      # 0.01 mm touch steps
        assert abs(FW.back_parallel_angle(pts) - true) < 0.02, true


def test_projection_error_sign():
    assert math.isclose(FW.projection_error(329.152 + 0.4226, 329.152, 25.0), 1.0, abs_tol=1e-3)
    assert FW.projection_error(329.152, 329.152, 25.0) == 0.0
