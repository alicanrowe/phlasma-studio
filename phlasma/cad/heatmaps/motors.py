"""Run from the folder holding the design version folders, with the phlasma-studio checkout on PYTHONPATH."""
import json
from phlasma.cad.buildable import check
def run(d):
    s = json.load(open(d + "/sim/v2_report.json"))
    stroke = max(abs(x) for v in s["2_pitch_moments"]["modes"].values() for x in v["stroke_moments_Nm"])
    grav = max(v["worst_gravity_torque_Nm"] for k, v in s["1_balance"].items() if not k.startswith("empty"))
    new = d == "r11"
    y = lambda N: (0.4 * N + 12.5 * 0.8 + 5.0) * 0.00637
    rows = [
        ("drum", dict(holding_nm=0.36 * 5.18 * 0.9, rated_a=1.68, run_a=1.2, need_nm=0.45) if new else dict(holding_nm=0.59, rated_a=2.0, run_a=1.4, need_nm=0.45)),
        ("tiltm", dict(holding_nm=(1.89 if new else 1.26) * 40 * 0.6, rated_a=2.8, run_a=1.5 if new else 1.4, need_nm=stroke + grav)),
        ("gearbox", dict(holding_nm=17.0, rated_a=1.0, run_a=1.0, need_nm={"r9": 10.31, "r11": 8.27}[d])),
        ("lift", dict(holding_nm=0.55, rated_a=2.0, run_a=1.4, need_nm=s["3_z_axis"]["torque_needed_Nm"])),
        ("stroke", dict(holding_nm=0.59, rated_a=2.0, run_a=1.4, need_nm=y(40.0 if new else 60.0))),
    ]
    rep = check(dict(drives=[dict(name=n, **v) for n, v in rows]))
    return {n: dict(margin=rep["drives"][n]["margin"], need_nm=round(v["need_nm"], 3)) for n, v in rows}, s["1_balance"]["full set"]["com_offset_mm"]
print(json.dumps({"before": run("r9"), "after": run("r11")}))
