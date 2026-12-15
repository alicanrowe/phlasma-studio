"""Clear the 99% drive bar with a stated hardware change (a reduction stage), not a looser judge.
The need (tendon N at 95% hold) comes from the grasp sim and is unchanged; only the motor-side torque need changes: need_nm = 3 * F * rp / (N * eta).
Assumptions (not measured): eta 0.9 for a belt/gear stage, +60 g for the stage and its bearings, the rest of the hand as in own_hand.py."""
import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from phlasma.cad import judge as J
import own_hand as O
o = json.load(open("own_hand_XM540-W270_margin055.json")); d = o["design"]; need = o["need_tendon_N_design"]; spec = O.MOTORS["XM540-W270"]
ETA, STAGE_G = 0.9, 60.0
rows = []
for N in (1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 2.0, 3.0):
    nm = 3 * need * d["rp"] / (N * ETA if N > 1 else 1.0)
    r = J.drive_judge(dict(name=f"XM540 {N}:1", holding_nm=spec["stall_nm"], rated_a=1.0, run_a=1.0, derate=spec["derate"], need_nm=nm))
    mass = o["mass_g"] + (STAGE_G if N > 1 else 0)
    rows.append(dict(ratio=N, motor_need_nm=round(nm, 2), p_pass=round(r["p_pass"], 4), margin_median=r["margin_median"], pass_=bool(r["pass_"]), mass_g=mass, mass_ok=mass <= O.REQ["mass_g_max"]))
    print(rows[-1])
best = next(r for r in rows if r["pass_"] and r["mass_ok"])
json.dump(dict(note="same sim need, same judge (confidence 0.99, need_error sd 0.25 default); a reduction stage is the change", eta=ETA, stage_g=STAGE_G, rows=rows, smallest_passing=best,
               honesty="simulation and a motor datasheet only; stage efficiency and mass are estimates; reduction adds backlash, lowers closing speed by 1/N, and has to be built"), open("reduction.json", "w"), indent=1)
print("smallest passing:", best)
