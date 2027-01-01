"""Random requirements, wider and harder than generator_contract.GRIDS, through every fast generator (clamp and stage only when named), each accepted design checked against tests/generator_truth.py.
    PYTHONPATH=. python tools/sweep_generators_independent.py [n per generator] [verb ...]
Prints one line per generator: verified, refused, and the three outcomes that must be zero: failed its own record, failed the independent check, crashed."""
import json
import math
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from phlasma.cad.verbs import VERBS  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402
from tests.generator_truth import CHECKS  # noqa: E402

U = lambda lo, hi: lambda r: math.exp(r.uniform(math.log(lo), math.log(hi)))      # log-uniform
C = lambda *v: lambda r: r.choice(v)
NOT = None                                                                          # key left out
SPACE = {
    "spring": {"force_n": U(0.5, 1500), "deflection_mm": U(1, 80), "max_od_mm": U(4, 120), "end_support": C(NOT, "pivot_flat", "free_flat"), "cycles": C(NOT, 900, 5e3, 1e6, 2e7), "solid_factor": C(NOT, 1.0, 2.0), "g_gpa": C(NOT, 81.7)},
    "screw_jack": {"load_n": U(20, 8000), "stroke_mm": U(10, 1200), "speed_mm_s": U(0.2, 60), "end_condition": C(NOT, "fixed_free", "fixed_pinned"), "screw_material": C(NOT, "304_annealed"), "strength_factor": C(NOT, 1.0, 5.0), "lubrication": C(NOT, "dry")},
    "shaft_key": {"shaft_diameter_mm": U(6.5, 58), "torque_nm": U(0.2, 3000), "hub_length_mm": U(6, 140), "hub_material": C(NOT, "6061_T6"), "safety_factor": C(NOT, 1.0, 4.0)},
    "spur_gear": {"torque_nm": U(0.05, 800), "pinion_rpm": U(5, 8000), "ratio": U(1, 9), "profile": C(NOT, "cast", "hobbed", "ground"), "hardness_hb": C(NOT, 180, 390), "design_factor": C(NOT, 1.0, 5.0)},
    "shaft_bearing": {"radial_load_n": U(5, 9000), "span_mm": U(15, 500), "rpm": U(1, 25000), "required_life_h": U(1, 50000), "torque_nm": C(0, 2, 40), "load_position": lambda r: r.uniform(0.05, 0.95), "max_slope_rad": C(NOT, 0.004)},
    "pressure_vessel": {"pressure_mpa": U(0.02, 60), "inner_diameter_mm": U(8, 400), "length_mm": U(20, 800), "material": C(NOT, "304_annealed"), "yield_factor": C(NOT, 1.0, 4.0), "bolt_torque_nm": C(NOT, 2, 9)},
}
SLOW = {          # 10 to 90 s a case: only when named
    "clamp": {"opening_mm": U(15, 250), "throat_mm": U(20, 160), "force_n": U(300, 8000), "hand_torque_nm": U(2, 15)},
    "stage": {"x_travel_mm": U(40, 600), "y_travel_mm": U(40, 500), "payload_kg": U(0.1, 12), "max_speed_mm_s": U(10, 130), "accel_mm_s2": U(200, 9000), "process_force_n": U(1, 60), "required_margin": C(1.5, 2.5)},
}


def sweep(verb, n, seed=20270101):
    rng = random.Random(f"{seed}{verb}")
    out = {"verified": 0, "refused": 0, "failed_own_record": [], "failed_independent": [], "crash": []}
    for _ in range(n):
        req = {k: v for k, v in ((k, f(rng)) for k, f in {**SPACE, **SLOW}[verb].items()) if v is not NOT}
        with tempfile.TemporaryDirectory() as t:
            try:
                VERBS[verb]({"name": "s", **req, "_dir": t}, t, lambda *a, **k: None)
            except BadJob:
                out["refused"] += 1
                continue
            except Exception as e:  # noqa: BLE001
                out["crash"].append((req, repr(e)))
                continue
            s = json.load(open(os.path.join(t, verb + ".json")))
        if not s["verified"]:
            out["failed_own_record"].append(req)
            continue
        low = {k: v for k, v in CHECKS[verb](s).items() if v[0] < v[1] * (1 - 1e-6) - 1e-9}
        if low:
            out["failed_independent"].append((req, low))
        else:
            out["verified"] += 1
    return out


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    bad = 0
    for verb in sys.argv[2:] or SPACE:
        r = sweep(verb, n)
        print(verb, {k: v if isinstance(v, int) else len(v) for k, v in r.items()}, flush=True)
        for k in ("failed_own_record", "failed_independent", "crash"):
            bad += len(r[k])
            for x in r[k][:3]:
                print("   ", k, x)
    sys.exit(bool(bad))
