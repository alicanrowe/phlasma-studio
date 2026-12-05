"""Evidence record for the generated hands: simulated grasp verdict + the motor judged by phlasma.cad.judge.drive_judge (need = 3 x tendon force x pulley radius)."""
import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from phlasma.cad import judge as J
import own_hand as O
rec = dict(requirement=O.REQ, candidates={}, honesty="simulation only; nothing built or measured; motor derate, pulley, moment arms, pad friction and contact softness are assumptions")
for m, spec in O.MOTORS.items():
    o = json.load(open(f"own_hand_{m}.json")); d = o["design"]; need_T = o["need_tendon_N_design"]
    need_nm = None if need_T is None else 3 * need_T * d["rp"]
    drive = None if need_nm is None else J.drive_judge(dict(name=f"{m} single-motor differential", holding_nm=spec["stall_nm"], rated_a=1.0, run_a=1.0, derate=spec["derate"], need_nm=need_nm))
    sim_ok = o["held_out_success_design"] >= O.REQ["confidence"]
    rec["candidates"][m] = dict(design_mm={k: round(v * 1000, 2) for k, v in d.items()}, mass_g=o["mass_g"], mass_ok=o["mass_g"] <= O.REQ["mass_g_max"],
        sim_hold_success_at_10N=o["held_out_success_design"], sim_hold_success_reference_geometry=o["held_out_success_baseline"], tendon_N_available=o["tendon_force_N"], tendon_N_needed_95=need_T,
        tendon_margin=None if need_T is None else round(o["tendon_force_N"] / need_T, 2), drive_judge=drive, sim_verdict="pass" if sim_ok else "fail",
        overall="pass" if (sim_ok and drive and drive["pass_"] and o["mass_g"] <= O.REQ["mass_g_max"]) else "fail")
json.dump(rec, open("own_hand_evidence.json", "w"), indent=1)
for m, c in rec["candidates"].items(): print(m, c["sim_verdict"], "sim", c["sim_hold_success_at_10N"], "mass", c["mass_g"], "tendon margin", c["tendon_margin"], "drive", None if not c["drive_judge"] else (c["drive_judge"]["pass_"], c["drive_judge"]["p_pass"], c["drive_judge"]["margin_median"]), "->", c["overall"])
