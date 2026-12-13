"""Sweep each requirements-to-part generator across a grid of inputs and list every case that returns a part that fails its own record,
or crashes (a loud BadJob is the correct answer for an unreachable requirement and is counted, not listed).
Usage: PYTHONPATH=. python tools/sweep_generators.py [verb ...]   (verbs: screw_jack spring shaft_bearing pressure_vessel)"""
import itertools, json, os, subprocess, sys, tempfile

GRIDS = {
    "screw_jack": ({"name": "j", "end_condition": "pinned"}, {"load_n": [100, 500, 1000, 3000], "stroke_mm": [50, 150, 400], "speed_mm_s": [1, 5, 20]}),
    "spring": ({"name": "s"}, {"force_n": [2, 10, 40, 150, 500], "deflection_mm": [5, 15, 40], "max_od_mm": [12, 25, 50]}),
    "shaft_bearing": ({"name": "sb", "min_bore_mm": 10}, {"radial_load_n": [100, 800, 3000], "span_mm": [60, 120, 250], "rpm": [100, 1500, 6000], "required_life_h": [5000, 20000], "torque_nm": [0, 4, 30]}),
    "pressure_vessel": ({"name": "pv", "material": "6061_T6"}, {"pressure_mpa": [0.2, 1, 5, 20], "inner_diameter_mm": [20, 60, 200], "length_mm": [50, 150, 400]}),
}


def main(verbs):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = []
    for v in verbs:
        base, grid = GRIDS[v]
        n = loud = ok = 0
        for combo in itertools.product(*grid.values()):
            req = {**base, **dict(zip(grid, combo))}
            with tempfile.TemporaryDirectory() as t:
                json.dump(req, open(os.path.join(t, "j.json"), "w"))
                r = subprocess.run([sys.executable, "-m", "phlasma", "--out", os.path.join(t, "o"), "cad", v, os.path.join(t, "j.json")], cwd=t,
                                   env={**os.environ, "PYTHONPATH": root}, capture_output=True, text=True)
                n += 1
                if '"status": "bad_job"' in r.stdout + r.stderr:
                    loud += 1
                    continue
                f = os.path.join(t, "o", {"shaft_bearing": "shaft_bearing", "pressure_vessel": "pressure_vessel", "screw_jack": "screw_jack", "spring": "spring"}[v] + ".json")
                if r.returncode != 0 or not os.path.exists(f):
                    bad.append((v, req, "crash: " + (r.stdout + r.stderr)[-200:]))
                    continue
                s = json.load(open(f))
                if s.get("verified") is False or s.get("record_status") not in (None, "verified"):
                    bad.append((v, req, f"record {s.get('record_status')}"))
                else:
                    ok += 1
        print(f"{v}: {n} cases, {ok} verified, {loud} refused loudly, {n - ok - loud} bad", flush=True)
    for b in bad:
        print(json.dumps(b))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or list(GRIDS)))
