"""Step 3: PHLASMA's own underactuated hand, generated goal-backwards from a requirement and judged by simulation.
1 requirement -> 2 goal-backwards parameter search (CEM) -> 3 simulated grasp is the judge, motor judged by cad/judge.drive_judge -> 4 optimize to margin
-> 5 nothing built or tested (so no calibration step yet). Original design: no reference geometry. One motor drives all three fingers through an equal-tension differential."""
import numpy as np, json, sys, multiprocessing as mp, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import hand_env as H
REQ = dict(objects="vertical cylinders, diameter 40 to 72 mm, surface friction 0.4 to 1.2, 4 mm placement error", weight_N=10.0, confidence=0.95, fingers=3, actuators=1,
           mass_g_max=600, process="FDM ABS/PETG, urethane pads", note="platform end-effector; reference hand not used")
MOTORS = {"XL430-W250": dict(stall_nm=1.5, mass_g=57, derate=0.5), "XM430-W350": dict(stall_nm=4.1, mass_g=82, derate=0.5), "XM540-W270": dict(stall_nm=10.6, mass_g=165, derate=0.5)}   # datasheet-class numbers; derate for continuous hold is an ASSUMPTION
NAMES = ["r1", "r2", "L1", "L2", "W", "rp"]
LO = np.array([0.005, 0.003, 0.045, 0.035, 0.012, 0.003]); HI = np.array([0.012, 0.012, 0.075, 0.065, 0.024, 0.016])
BASE = np.array([0.008, 0.006, 0.058, 0.050, 0.016, 0.008])
def mass_g(x, motor):
    r1, r2, L1, L2, W, rp = x * np.array([1, 1, 1000, 1000, 1000, 1])
    fingers = 3 * 1.04 * 0.5 * W * 14 * (L1 + L2) / 1000
    return fingers + 140 + 25 + 70 + MOTORS[motor]["mass_g"]          # palm and frame 140 g printed, pads 25 g, hardware 70 g (estimates)
def tendon_force(x, motor):                                           # equal-tension differential: 3 fingers share the motor torque
    return MOTORS[motor]["stall_nm"] * MOTORS[motor]["derate"] / (3 * x[5])
_h = {}
def hand(x):
    key = tuple(np.round(x, 5))
    if key not in _h: _h[key] = H.Hand(r1=x[0], r2=x[1], L1=x[2], L2=x[3], W=x[4], k1=0.03, k2=0.02, mu=1.0)
    if len(_h) > 8: _h.pop(next(iter(_h)))
    return _h[key]
TRAVEL_TURNS = 2.0       # the single motor is multi-turn (XL/XM430 extended-position mode, assumption); pulley turns needed to close all three fingers ~1.2 rad each
def travel_ok(x): return 3 * (x[0] + x[1]) * 1.2 / x[5] <= TRAVEL_TURNS * 2 * np.pi
MARGIN_F = float(os.environ.get("MARGIN_F", "1.0"))      # optimise-to-margin: search with only this fraction of the available tendon force, so a pass leaves 1/MARGIN_F x headroom
def success(x, motor, seeds, weight=REQ["weight_N"], smooth=False, f_scale=None):
    h = hand(x); F = tendon_force(x, motor) * (MARGIN_F if f_scale is None else f_scale)
    rs = [H.rollout(h, lambda o: np.ones(3), F, np.random.default_rng(s), mass=weight / 9.81) for s in seeds]
    ok = float(np.mean([r["ok"] for r in rs]))
    return ok + 0.5 * float(np.mean([np.clip(1 - abs(r["drop"]) / 0.04, 0, 1) for r in rs])) if smooth else ok
def score(a):
    x, motor, seeds = a
    if mass_g(x, motor) > REQ["mass_g_max"] or not travel_ok(x): return -1.0
    return success(x, motor, seeds, smooth=True) - 0.0002 * mass_g(x, motor)
def cem(motor, gens=8, pop=32, nep=16, seed=0):
    rng = np.random.default_rng(seed); mu = BASE.copy(); sd = (HI - LO) * 0.25; pool = mp.Pool(4); hist = []
    for g in range(gens):
        seeds = list(rng.integers(0, 2**31, nep)); X = np.clip(rng.normal(mu, sd, (pop, 6)), LO, HI); X[0] = mu
        sc = np.array(pool.map(score, [(x, motor, seeds) for x in X])); el = X[np.argsort(-sc)[:max(4, pop // 5)]]
        mu, sd = el.mean(0), np.maximum(el.std(0), (HI - LO) * 0.03); hist.append(dict(gen=g, best=float(sc.max()), mean_elite=float(np.sort(sc)[-len(el):].mean())))
        print(motor, g, hist[-1], flush=True)
    return mu, hist
def held_out(x, motor, n=100):
    return success(x, motor, [50000 + i for i in range(n)])
def need_for(x, weight, n=60):
    """smallest tendon force (N per finger) with >= confidence success at `weight` (bisection on the sim); the motor-side need = 3 * F * rp."""
    h = hand(x); lo, hi = 2.0, 600.0
    ok = lambda F: np.mean([H.rollout(h, lambda o: np.ones(3), F, np.random.default_rng(60000 + i), mass=weight / 9.81)["ok"] for i in range(n)]) >= REQ["confidence"]
    if not ok(hi): return None
    for _ in range(9):
        mid = (lo + hi) / 2
        if ok(mid): hi = mid
        else: lo = mid
    return hi
if __name__ == "__main__":
    motor = sys.argv[1]; mu, hist = cem(motor)
    out = dict(requirement=REQ, motor=motor, margin_f=MARGIN_F, design=dict(zip(NAMES, [float(v) for v in mu])), mass_g=round(mass_g(mu, motor), 1), cem=hist,
               held_out_success_design=success(mu, motor, [50000 + i for i in range(100)], f_scale=1.0), held_out_success_at_search_force=held_out(mu, motor), held_out_success_baseline=held_out(BASE, motor), tendon_force_N=round(float(tendon_force(mu, motor)), 1))
    out["need_tendon_N_design"] = need_for(mu, REQ["weight_N"]); out["need_tendon_N_baseline"] = need_for(BASE, REQ["weight_N"])
    json.dump(out, open(f"own_hand_{motor}{"_margin" if MARGIN_F < 1 else ""}.json", "w"), indent=1); print(json.dumps({k: v for k, v in out.items() if k != "cem"}, indent=1))
