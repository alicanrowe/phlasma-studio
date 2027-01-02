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


def test_jaw_inserts_fit_the_printed_wedges():
    """The jaw screws' M4 heat-set inserts, on the wedge STLs that get printed. Published for a 4.0 mm M4 insert: 5.6 mm hole and 2.1 mm wall
    (CNC Kitchen M4 Short); 5.6 mm hole and 2.4 mm wall (Bulten Heat-Lok M4), read 27 Dec 2026. Blind hole 1 mm deeper than the insert (PSM catalogue).
    The jaw pushes the insert outwards, so a shoulder of plastic has to stay between the pocket and the counterbore."""
    import json
    np = __import__("pytest").importorskip("numpy")
    chisels = json.load(open(os.path.join(EX, "chisel_params.json")))["chisels"]
    room = json.load(open(os.path.join(EX, "chisel_band_spec.json")))["design"]["jaw_room_mm"]["value"]
    rec = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    below = [2.1, 2.1, 2.0, 1.7, 1.5, 1.45]          # jaw screw line under the chisel's back, chamber 0 first: JAW_V in the CAD's stinger.py
    for k in range(6):
        c = chisels[5 - k]          # chamber 0 holds the 1 in chisel
        w, t = c["width_mm"]["band"][1], c["thickness_shoulder_mm"]["band"][1]
        tri = np.fromfile(os.path.join(EX, "print", f"guide_wedge_{k}.stl"), dtype=rec, offset=84)["v"].astype(float)
        a = math.radians(-60 * k)          # back to the firing chamber: turn about the drum axis (x 0, z 58)
        x, z = tri[..., 0].copy(), tri[..., 2] - 58.0

        def hits(verts, p, d):
            e1, e2 = verts[:, 1] - verts[:, 0], verts[:, 2] - verts[:, 0]
            h = np.cross(d, e2); det = (e1 * h).sum(1); ok = abs(det) > 1e-9; inv = 1 / np.where(ok, det, 1)
            s = p - verts[:, 0]; u = (s * h).sum(1) * inv; q = np.cross(s, e1); v = (q @ d) * inv
            s = (e2 * q).sum(1) * inv
            return sorted({round(float(r), 2) for r in s[ok & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (s > 1e-6)]})

        for sign in (1, -1):          # the sense of the chamber rotation is found, not assumed: the pocket must be where the design puts it
            ca, sa = math.cos(sign * a), math.sin(sign * a)
            verts = np.stack([ca * x - sa * z, tri[..., 1], sa * x + ca * z + 58.0], -1)
            x0 = w / 2 + 10.2 + room
            y0 = verts[..., 1].max()          # wedge front face, u = 0
            r = hits(verts, np.array([x0 + 2.5, y0 - 12.0, -below[k]]), np.array([0.0, 0.013, 1.0]))
            if r and abs(r[0] - 2.8) < 0.03:
                break
        else:
            raise AssertionError(f"wedge {k}: no 5.6 mm insert pocket where the design puts it")
        for u in (12.0, 32.0):
            for depth in (0.5, 2.5, 4.5):
                for deg in range(3, 360, 15):
                    d = np.array([0.0, math.cos(math.radians(deg)), math.sin(math.radians(deg))])
                    r = hits(verts, np.array([x0 + depth, y0 - u, -below[k]]), d)
                    assert abs(r[0] - 2.8) < 0.05 and r[1] - r[0] >= 2.4, (k, u, depth, deg, r[:2])
            for deg in range(3, 360, 30):
                p = np.array([x0 + 1.0, y0 - u + 2.75 * math.cos(math.radians(deg)), -below[k] + 2.75 * math.sin(math.radians(deg))])
                r = hits(verts, p, np.array([1.0, 0.0, 0.0]))
                assert len(r) > 1 and r[0] + 1.0 >= 4.0 + 1.0 - 0.02, (k, u, "pocket depth", r)
                assert r[1] - r[0] >= 0.95, (k, u, "shoulder", r)
