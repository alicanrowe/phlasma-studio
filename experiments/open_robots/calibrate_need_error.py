"""Step 6 of the approach: results calibrate the simulator. Here the only 'results' are each vendor's published rating (a design
rated for X works at X; evidence grade B, not our own measurement), so the data bounds drive.need_error from above:
the largest sd for which every rated-pass case still passes at 99 %. Leave-one-robot-out shows whether the bound generalizes.
Writes calibration_cad_static.json (a separate copy: the product default is NOT changed from a five-robot study)."""
import copy, json, os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
from robots import ROBOTS, need_nm, holding_nm, extra_uncertainty
from phlasma.cad import judge as J

exp = [c for c in json.load(open(os.path.join(HERE, "expected.json")))["cases"] if c["kind"] == "ground_truth"]

def verdict(c, sd, cal):
    cal = copy.deepcopy(cal); cal.d["params"]["drive.need_error"]["sd"] = sd; ok = True
    for jn in c["joints"]:
        j = ROBOTS[c["robot"]]["joints"][jn]
        d = dict(name="x", holding_nm=holding_nm(j), rated_a=j["rated_a"], run_a=j["run_a"], need_nm=need_nm(j, c["payload_kg"]),
                 **{k: j[k] for k in ("peak_nm", "hold_s") if k in j})
        ok &= J.drive_judge(d, cal, extra_uncertainty=extra_uncertainty(j, c["payload_kg"]))["pass_"]
    return "pass" if ok else "fail"

def bound(robots, cal):
    """largest sd (0..0.25 grid) such that every expected-pass case of these robots passes"""
    for sd in np.arange(0.25, 0.0, -0.005):
        if all(verdict(c, sd, cal) == "pass" for c in exp if c["robot"] in robots and c["expect"] == "pass"): return round(float(sd), 3)
    return 0.0

def main():
    cal = J.Calibration(); robots = [r for r in sorted({c["robot"] for c in exp}) if r != "openarm"]   # OpenArm's pass hangs on assumed tau and masses, it cannot bound need_error
    out = {"per_robot_bound": {}, "leave_one_out": {}}
    for r in robots: out["per_robot_bound"][r] = bound([r], cal)
    for r in robots:
        sd = bound([x for x in robots if x != r], cal)
        held = [(c["id"], c["expect"], verdict(c, sd, cal)) for c in exp if c["robot"] == r]
        out["leave_one_out"][r] = dict(sd_from_others=sd, held_out=[dict(id=i, expect=e, got=g, ok=e == g) for i, e, g in held])
    sd_all = bound(robots, cal); out["sd_all"] = sd_all; out["fit_robots"] = robots
    print(json.dumps(out, indent=1))
    p = os.path.join(HERE, "calibration_cad_static.json"); shutil.copy(J.CALIB, p)
    c2 = J.Calibration(p); q = c2.p("drive.need_error")
    # one measurement-like update that lands the posterior on the bound: prior sd 0.25, evidence sd s  ->  1/sd_all^2 = 1/.25^2 + 1/s^2
    s = float(1 / np.sqrt(1 / sd_all ** 2 - 1 / q["sd"] ** 2))
    c2.update("drive.need_error", 0.0, s, f"BOUND, not a measurement: vendor-rated designs PAROL6 0.5 kg, SO-101 bare, OpenMANIPULATOR-X 0.5 kg, AR4 1.9 kg must pass at 99 %; largest consistent sd = {sd_all}; applies to CAD-derived static holds only", when="2026-12-03")
    c2.p("drive.need_error")["source"] = "assumption"   # a bound from vendor ratings is not a measurement: the judge keeps listing it as assumed
    json.dump(c2.d, open(p, "w"), indent=2)
    json.dump(out, open(os.path.join(HERE, "calibration_result.json"), "w"), indent=1)

if __name__ == "__main__": main()
