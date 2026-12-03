"""Run every pre-registered case through `phlasma cad judge`, then score against expected.json.
python experiments/open_robots/run.py [--calibration path.json] [--tag before]  -> results_<tag>.json"""
import json, os, subprocess, sys, argparse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from robots import ROBOTS, need_nm, holding_nm

EXTRA = {"parol6": 0.10, "ar4": 0.20, "so101": 0.10, "omx": 0.20, "openarm": 0.30}   # what is still estimated: masses, reach, efficiency (URDF-sourced robots small, estimated robots large)

def drive(rb, jn, payload):
    j = ROBOTS[rb]["joints"][jn]
    d = dict(name=f"{rb}.{jn}", holding_nm=holding_nm(j), rated_a=j["rated_a"], run_a=j["run_a"], need_nm=round(need_nm(j, payload), 4),
             extra_uncertainty=EXTRA[rb])
    for k in ("peak_nm", "hold_s"):
        if k in j: d[k] = j[k]
    return d

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--calibration"); ap.add_argument("--tag", default="run"); a = ap.parse_args()
    exp = json.load(open(os.path.join(HERE, "expected.json")))["cases"]
    out = os.path.join(HERE, "out_" + a.tag); os.makedirs(out, exist_ok=True)
    res = []
    for c in exp:
        job = dict(drives=[drive(c["robot"], jn, c["payload_kg"]) for jn in c["joints"]])
        if a.calibration: job["calibration"] = os.path.relpath(a.calibration, os.path.join(HERE, "jobs"))
        jp = os.path.join(HERE, "jobs", c["id"] + ".job.json"); json.dump(job, open(jp, "w"), indent=1)
        r = subprocess.run([sys.executable, "-m", "phlasma", "cad", "judge", jp, "--out", os.path.join(out, c["id"]), "--json"], capture_output=True, text=True)
        rep = json.load(open(os.path.join(out, c["id"], "judge_report.json")))
        res.append(dict(c, verdict="pass" if rep["pass"] else "fail", match=("pass" if rep["pass"] else "fail") == c["expect"],
                        joints_report={k: {x: v[x] for x in ("pass_", "p_pass", "margin_median", "margin_p1", "peak_torque_nm", "available_nm", "assumed_not_measured")} for k, v in rep["verdicts"].items()},
                        solver_benchmarks_ok=all(b["pass"] for b in rep["benchmarks"])))
    json.dump(res, open(os.path.join(HERE, f"results_{a.tag}.json"), "w"), indent=1)
    gt = [r for r in res if r["kind"] == "ground_truth"]
    for r in res:
        print(f"{r['id']:18s} {r['kind']:12s} expect {r['expect']:4s} got {r['verdict']:4s} {'ok' if r['match'] else 'MISS'}  " + "  ".join(f"{k.split('.')[1]} p={v['p_pass']} m={v['margin_median']}" for k, v in r["joints_report"].items()))
    print(f"ground truth: {sum(r['match'] for r in gt)}/{len(gt)} correct; predictions: {sum(r['match'] for r in res if r['kind']=='prediction')}/{len(res)-len(gt)}")
main()
