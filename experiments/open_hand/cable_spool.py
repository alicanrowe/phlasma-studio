"""Size the spool and cable, which the reduction study left out. Rope strength, knock-down at the spool bend and safety factor are CLASS ESTIMATES (not a datasheet quote).
Chain: sim need (tendon N, unchanged) -> line force on the cable -> cable diameter -> spool radius -> motor-side torque need -> judge (unchanged).
Levers: n_falls (the cable runs over a pulley on the equalizer slider, n falls share the line force and the spool turns n times more rope, mechanical advantage n at eta_pulley each),
and a gear/belt reduction N (eta 0.9, +60 g)."""
import json, sys, os, itertools, math
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from phlasma.cad import judge as J
import own_hand as O
K_N_MM2, KNOCK, SF, D_OVER_d, LINE_MARGIN, ETA_P, ETA_G = 800.0, 0.7, 3.0, 6.0, 1.5, 0.95, 0.9     # UHMWPE rope: break ~ 800 N/mm^2 x d^2, 30% lost at a 6 d spool bend, SF 3, current limit set 1.5 x need
o = json.load(open("own_hand_XM540-W270_margin055.json")); d = o["design"]; need = o["need_tendon_N_design"]; spec = O.MOTORS["XM540-W270"]
STAGE_G, PULLEY_G, SLIDER_TRAVEL_MM = 60.0, 8.0, 30.0
def size(n_falls):
    W = 3 * need * LINE_MARGIN / n_falls                           # working line force with the current limit at 1.5 x the need
    dmm = math.sqrt(SF * W / (K_N_MM2 * KNOCK)); rp = D_OVER_d * dmm / 2 / 1000
    return W, dmm, rp
rows = []
for n_falls, N in itertools.product((1, 2, 3), (1.0, 1.5, 2.0, 3.0)):
    W, dmm, rp = size(n_falls); eta = (ETA_P ** (n_falls - 1)) * (ETA_G if N > 1 else 1.0)
    nm = 3 * need * rp / (n_falls * N * eta)                        # motor-side torque for the sim need
    r = J.drive_judge(dict(name=f"{n_falls}f {N}:1", holding_nm=spec["stall_nm"], rated_a=1.0, run_a=1.0, derate=spec["derate"], need_nm=nm))
    rope_m = n_falls * SLIDER_TRAVEL_MM / 1000; turns = rope_m / (2 * math.pi * rp)
    mass = o["mass_g"] + (STAGE_G if N > 1 else 0) + PULLEY_G * (n_falls - 1)
    rows.append(dict(falls=n_falls, ratio=N, line_force_N=round(W), cable_dia_mm=round(dmm, 2), spool_radius_mm=round(rp * 1000, 1), spool_turns=round(turns, 2), motor_need_nm=round(nm, 2), p_pass=round(r["p_pass"], 4),
                     pass_=bool(r["pass_"]), mass_g=mass, mass_ok=mass <= O.REQ["mass_g_max"]))
    print(rows[-1])
ok = [r for r in rows if r["pass_"] and r["mass_ok"]]
best = min(ok, key=lambda r: (r["falls"] > 1) + (r["ratio"] > 1) + r["mass_g"] / 1e4) if ok else None
json.dump(dict(assumptions=dict(k_N_mm2=K_N_MM2, knockdown=KNOCK, safety=SF, spool_dia_over_cable=D_OVER_d, line_margin=LINE_MARGIN, eta_pulley=ETA_P, eta_gear=ETA_G), rows=rows, simplest_passing=best,
               honesty="class estimates for rope and efficiencies; nothing built or measured; the sim need and the judge are unchanged"), open("cable_spool.json", "w"), indent=1)
print("simplest passing:", best)
