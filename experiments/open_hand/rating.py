"""Rated weight of the XM540 design: the largest weight for which BOTH the sim hold (95 %) and the drive judge (99 %) pass."""
import json, sys, os, multiprocessing as mp
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import numpy as np, own_hand as O
from phlasma.cad import judge as J
M = "XM540-W270"; o = json.load(open(f"own_hand_{M}.json")); x = np.array([o["design"][k] for k in O.NAMES])
def f(w): return w, O.need_for(x, w)
if __name__ == "__main__":
    res = dict(mp.Pool(4).map(f, [5.0, 6.0, 7.0, 8.0, 9.0, 10.0])); out = {}
    for w, T in res.items():
        d = J.drive_judge(dict(name=M, holding_nm=O.MOTORS[M]["stall_nm"], rated_a=1.0, run_a=1.0, derate=O.MOTORS[M]["derate"], need_nm=3 * T * x[5]))
        out[w] = dict(tendon_N_needed=round(T, 1), tendon_N_available=round(float(O.tendon_force(x, M)), 1), p_pass=d["p_pass"], margin_median=d["margin_median"], drive_pass=d["pass_"])
    json.dump(out, open("own_hand_rating.json", "w"), indent=1); [print(w, v) for w, v in out.items()]
