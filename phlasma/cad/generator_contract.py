"""The generator contract: a verb that turns requirements into a part must either REFUSE (BadJob, a message) or return a part whose own verify record passes.
It must never return a part that fails its own rows (found 13 Dec: the shaft generator picked the first bearing that met the life, 71 of 162 swept inputs; the clamp picked an M6 screw that failed fatigue).
GRIDS lists every generator with a base requirement and input grids; tools/sweep_generators.py runs the full grids, tests/test_generator_contract.py runs the corners and fails if a verb
that writes a `"verified"` summary is missing here. A new generator must be added to GRIDS (and so gets the same test)."""
import json
import math
import os
import subprocess
import sys
import tempfile

from ..core.jobs import BadJob

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GRIDS = {
    "screw_jack": ({"name": "j", "end_condition": "pinned"}, {"load_n": [100, 500, 1000, 3000], "stroke_mm": [50, 150, 400], "speed_mm_s": [1, 5, 20]}),
    "spur_gear": ({"name": "g", "ratio": 3.0, "pinion_rpm": 600}, {"torque_nm": [0.5, 5, 40, 200], "pinion_rpm": [60, 600, 3000], "ratio": [1.0, 3.0, 5.0]}),
    "spring": ({"name": "s"}, {"force_n": [2, 10, 40, 150, 500], "deflection_mm": [5, 15, 40], "max_od_mm": [12, 25, 50]}),
    "shaft_bearing": ({"name": "sb", "min_bore_mm": 10}, {"radial_load_n": [100, 800, 3000], "span_mm": [60, 120, 250], "rpm": [100, 1500, 6000], "required_life_h": [5000, 20000], "torque_nm": [0, 4, 30]}),
    "clamp": ({"name": "c"}, {"opening_mm": [40, 80], "throat_mm": [40, 60], "force_n": [500, 3000, 8000], "hand_torque_nm": [3, 5, 10]}),
    "stage": ({"name": "st", "resolution_mm": 0.01, "required_margin": 1.5}, {"x_travel_mm": [100, 300], "y_travel_mm": [100, 200], "payload_kg": [0.5, 2, 8], "max_speed_mm_s": [30, 100], "accel_mm_s2": [500, 2000], "process_force_n": [5, 30]}),
    "honing_guide": ("examples/cad/honing_guide/guide.req.json", {"blade_width_mm": [15, 25.4, 38], "blade_thickness_mm": [3, 6, 8], "setup_angle_deg": [25, 30, 35], "roller_radius_mm": [5, 6.35, 9]}),
    "shaft_key": ({"name": "k", "hub_length_mm": 40}, {"shaft_diameter_mm": [8, 20, 35, 55], "torque_nm": [1, 20, 150, 800], "hub_length_mm": [20, 40, 80]}),
    "pressure_vessel": ({"name": "pv", "material": "6061_T6"}, {"pressure_mpa": [0.2, 1, 5, 20], "inner_diameter_mm": [20, 60, 200], "length_mm": [50, 150, 400]}),
    # make takes a whole request, so its grid is requests: an ordinary part, a part with a load, and one it must refuse (holes outside the plate)
    "make": ({"name": "m"}, {"text": ["Flat plate, 6 mm thick 6061 aluminium, 80 x 60 mm, with four M5 clearance holes on a 60 x 40 mm pattern.",
                                      "L bracket in 6061. One leg screws to a wall with two M5 screws 40 mm apart, the other leg carries 150 N hanging 60 mm out from the wall.",
                                      "Aluminium plate 50 mm square, 6 mm thick, with four M8 clearance holes on a 60 mm square bolt pattern."]}),
}



def only_keys(verb, job, known):
    """refuse a top-level key nothing reads: a misspelt "requirements" used to switch the check off without a word. Keys that start with '_' (and note, title, *_source ...) are comments."""
    import difflib
    from .verify import _comment
    for k in sorted(job):
        if k not in known and not _comment(k):
            near = difflib.get_close_matches(k, sorted(known), 1, 0.5)
            raise BadJob(f"{verb}: nothing here reads {k!r}" + (f"; did you mean {near[0]!r}?" if near else "") + f" Known: {', '.join(sorted(known))}. Start a comment key with '_'")


def check_requirements(verb, req, positive=(), zero_ok=(), factors=(), fractions=(), known=(), ranges=()):
    """every generator's first step: numbers it divides by or sizes from are finite and above zero (`zero_ok`: or zero), safety factors are at least 1, fractions are in (0, 1].
    A negative torque or pressure used to pick the smallest part in the table and call it verified. Keys that are absent are skipped.
    `known` lists the other keys the verb reads. A requirement nothing reads is refused by name: a spring asked for max_free_length_mm came back "verified" at twice that length."""
    from .verify import _comment
    every = {"name", *positive, *zero_ok, *factors, *fractions, *known, *ranges}
    odd = sorted(k for k in req if k not in every and not _comment(k))
    if odd:
        raise BadJob(f"{verb}: nothing here reads {', '.join(map(repr, odd))}, so that requirement would not be met or checked; known: {', '.join(sorted(every))}. Start a comment key with '_'")
    for k in ranges:
        v = req.get(k, [1, 1])
        if not (isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in v) and v[0] <= v[1]):
            raise BadJob(f"{verb}: {k} is a range [low, high] of two numbers above zero, got {v!r}")
    from . import materials as MAT
    for k in req:
        if k.endswith("material") and req[k] not in MAT.MATERIALS:
            raise BadJob(f"{verb}: {k} {req[k]!r} is not in the materials table ({', '.join(sorted(MAT.MATERIALS))})")
    for keys, ok, want in ((positive, lambda x: x > 0, "above zero"), (zero_ok, lambda x: x >= 0, "zero or more"), (factors, lambda x: x >= 1, "at least 1 (a smaller factor accepts an overloaded part)"),
                           (fractions, lambda x: 0 < x <= 1, "above 0 and at most 1")):
        for k in keys:
            if req.get(k) is None:
                continue
            try:
                x = float(req[k])
            except (TypeError, ValueError):
                raise BadJob(f"{verb}: {k} must be a number, got {req[k]!r}") from None
            if not (math.isfinite(x) and ok(x)):
                raise BadJob(f"{verb}: {k} = {req[k]} must be {want}")


SLOW = ("clamp", "stage", "make")          # 30 s or more a case


def corners(verb):
    """lowest and highest value of every grid input, one at a time from the middle, plus all-low and all-high: 2 n + 2 cases at most."""
    base, grid = GRIDS[verb]
    if isinstance(base, str):
        base = json.load(open(os.path.join(ROOT, base)))
    mid = {k: v[len(v) // 2] for k, v in grid.items()}
    cases = [{**base, **{k: v[0] for k, v in grid.items()}}, {**base, **{k: v[-1] for k, v in grid.items()}}]
    for k, v in grid.items():
        for x in (v[0], v[-1]):
            cases.append({**base, **mid, k: x})
    return cases


def run_case(verb, req):
    """-> ("verified" | "refused" | "FAILED_ITS_OWN_RECORD" | "CRASH", detail)"""
    with tempfile.TemporaryDirectory() as t:
        json.dump(req, open(os.path.join(t, "j.json"), "w"))
        r = subprocess.run([sys.executable, "-m", "phlasma", "--out", os.path.join(t, "o"), "cad", verb, os.path.join(t, "j.json")], cwd=t,
                           env={**os.environ, "PYTHONPATH": ROOT}, capture_output=True, text=True)
        text = r.stdout + r.stderr
        if '"status": "bad_job"' in text:
            return "refused", text[-200:]
        f = os.path.join(t, "o", verb + ".json")
        if not os.path.exists(f):
            return "CRASH", text[-300:]
        s = json.load(open(f))
        if s.get("verified") is False or s.get("record_status") not in (None, "verified"):
            return "FAILED_ITS_OWN_RECORD", f"record {s.get('record_status')}"
        return "verified", ""
