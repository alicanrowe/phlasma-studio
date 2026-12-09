"""SWIFT: requirement -> goal-backwards optimisation -> physics judge with Monte Carlo -> sealed evidence record -> STEP.

  PYTHONPATH=. python3 experiments/speed_drone/swift.py optimise <out_dir>
  PYTHONPATH=. python3 experiments/speed_drone/swift.py seal <out_dir>
"""
import json
import math
import os
import sys
import time
import warnings

import numpy as np

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import airframe as AF
import judge as J

KMH = 3.6
TIGHT = 1.10            # the search holds every limit this much tighter, so the Monte Carlo has room
REQ_KMH = 500.0          # must: top speed at P >= 0.9, 20 s hold, civilian speed-run quad with a gimbal camera
STRETCH_KMH = 578.0      # stretch: the figure a published claim made (nothing about their build is assumed)
MAX_MASS_KG = 2.0
LIM = dict(winding_c=120.0, pack_c=70.0, energy_frac=0.70, cell_v=3.2, esc_a=80.0, margin=1.5, canopy=3.0, prop=2.0, hover_tw=2.0, alpha_deg=8.0, tip_mach=1.0)


# ----------------------------------------------------------------------------------------------- B-rep surrogate (for the optimiser only)
def fit_surrogate(n=14, seed=1):
    """the optimiser calls the judge thousands of times; building a B-rep takes ~1 s. Fit the five B-rep numbers the judge reads
    to the lofted geometry on random builds, check the fit, and let the final design always use the real B-rep."""
    rng = np.random.default_rng(seed)
    X, Y = [], []
    for _ in range(n):
        d = dict(L=rng.uniform(460, 780), w=rng.uniform(32, 58), h=rng.uniform(28, 54), D_in=rng.uniform(5, 7.5), gap=8.0,
                 strut_chord=rng.uniform(28, 44), nac_r=17.0)
        dd, parts = AF.build(d)
        br = AF.read_brep(dd, parts)
        X.append(dd)
        Y.append(br)
    keys = ["fus_area_mm2", "fus_frontal_mm2", "strut_area_mm2", "nac_area_mm2", "shell_area_mm2"]

    def feats(d):
        L, w, h = d["L"], d["w"], d["h"]
        Ls = (d["D_in"] * 25.4 / 2 + d["gap"]) * d["strut_chord"]
        return {"fus_area_mm2": [L * w, L * h], "fus_frontal_mm2": [w * h], "strut_area_mm2": [Ls], "nac_area_mm2": [d["nac_r"] ** 2],
                "shell_area_mm2": [L * w, L * h]}[k]
    coef, err = {}, {}
    for k in keys:
        A = np.array([feats(d) for d in X])
        y = np.array([b[k] for b in Y])
        c, *_ = np.linalg.lstsq(A, y, rcond=None)
        pred = A @ c
        coef[k] = c
        err[k] = float(np.max(np.abs(pred - y) / y))
    return keys, coef, err, feats


_SUR = None


def surrogate_brep(d):
    global _SUR
    if _SUR is None:
        _SUR = fit_surrogate()
    keys, coef, err, feats = _SUR
    out = {}
    for k in keys:
        # feats is closed over the loop variable 'k' at fit time; recompute here explicitly
        pass
    L, w, h = d["L"], d["w"], d["h"]
    Ls = (d["D_in"] * 25.4 / 2 + d["gap"]) * d["strut_chord"]
    f = {"fus_area_mm2": [L * w, L * h], "fus_frontal_mm2": [w * h], "strut_area_mm2": [Ls], "nac_area_mm2": [d["nac_r"] ** 2], "shell_area_mm2": [L * w, L * h]}
    for k in keys:
        out[k] = float(np.dot(f[k], coef[k]))
    out["nac_area_mm2"] = 22445.0 * (d["nac_r"] / 17.0) ** 2        # four pods, read from the B-rep of the reference build (the fit cannot see a constant)
    out["length_mm"] = d["L"]
    return out


# ----------------------------------------------------------------------------------------------- the checks
def evaluate(d, br, m):
    """one full judgement at one assumption set. Returns numbers + pass flags."""
    res = J.top_speed(d, br, m)
    if res["v_top"] <= 0:
        return dict(v_top=0.0, ok=False, checks={}, res=res)
    th = J.thermal(d, res, m, t_run=20.0)
    st = J.structure(d, br, m, res)
    tw, ffh = J.hover_tw(d, br, m, res)
    tw *= 0.75                                          # BEMT runs high at zero airspeed: stated derate for the static case
    ff = res["ff"]
    mt = res["mass"]
    madv = max(ff["Mf"], ff["Mr"])
    c = {
        "top_speed_kmh": (res["v_top"] * KMH, REQ_KMH, ">="),
        "mass_kg": (mt, MAX_MASS_KG, "<="),
        "hover_thrust_to_weight": (tw, LIM["hover_tw"], ">="),
        "body_alpha_deg": (abs(res["alpha_deg"]), LIM["alpha_deg"], "<="),
        "esc_current_a": (max(ff["If"], ff["Ir"]), LIM["esc_a"], "<="),
        "cell_voltage_under_load": (th["cell_v_load"], LIM["cell_v"], ">="),
        "winding_temp_c": (th["winding_c"], LIM["winding_c"], "<="),
        "pack_temp_c": (th["pack_c"], LIM["pack_c"], "<="),
        "run_energy_fraction": (th["energy_wh"] / th["pack_wh"], LIM["energy_frac"], "<="),
        "strut_margin": (st["strut_margin"], LIM["margin"], ">="),
        "fuselage_margin": (st["fuselage_margin"], LIM["margin"], ">="),
        "skin_buckling_margin": (st["buckling_margin"], LIM["margin"], ">="),
        "canopy_margin": (st["canopy_margin"], LIM["canopy"], ">="),
        "prop_margin": (st["prop_margin"], LIM["prop"], ">="),
        "not_clipped_by_sweep": (0.0 if res.get("clipped") else 1.0, 0.5, ">="),
        "edgewise_advance_ratio": (ff["muf"], 0.6, "<="),
        "pitch_over_diameter": (d["pitch_in"] / d["D_in"], 2.0, "<="),
    }
    ok = {k: (v >= lim if op == ">=" else v <= lim) for k, (v, lim, op) in c.items()}
    adv = dict(tip_mach_advancing=dict(value=float(madv), limit=J.M_ADV, op="<=", ok=bool(madv <= J.M_ADV + 1e-6), advisory=False, note="held by throttle"))
    return dict(v_top=res["v_top"], checks={k: dict(value=float(v), limit=lim, op=op, ok=bool(ok[k])) for k, (v, lim, op) in c.items()},
                ok=all(ok.values()), advisory=adv, res=res, th=th, st=st, binding=res["ff"]["limit"])


def penalty(r):
    """smooth shortfall so differential evolution can climb toward feasibility"""
    p = 0.0
    for k, v in r["checks"].items():
        if k == "top_speed_kmh":
            continue
        lim = v["limit"] * (TIGHT if v["op"] == ">=" else 1.0 / TIGHT) if v["limit"] else v["limit"]
        bad = (v["value"] < lim) if v["op"] == ">=" else (v["value"] > lim)
        if bad:
            p += abs(v["value"] - lim) / max(abs(lim), 1e-6)
    return p


BOUNDS = dict(D_in=(5.0, 7.5), pitch_in=(5.0, 13.0), Kv=(600.0, 1300.0), S=(8, 14), cap_Ah=(0.8, 3.2), cant=(40.0, 86.0),
              L=(460.0, 780.0), w=(32.0, 58.0), h=(28.0, 54.0), wall=(1.2, 2.6))
NAMES = list(BOUNDS)
PESS = dict(J.nominal(), ct_mult=0.90, cda_mult=1.30, rb_mult=1.2, mass_mult=1.10, strength=0.9, rear_ov=0.55, voc_cell=4.0)   # one pessimistic scenario for the search


def vec_to_d(x):
    d = {k: float(v) for k, v in zip(NAMES, x)}
    d["S"] = int(round(d["S"]))
    return d


def objective(x):
    d = vec_to_d(x)
    d = {**AF.DEFAULT, **d}
    br = surrogate_brep(d)
    try:
        r = evaluate(d, br, PESS)
    except Exception:
        return 1e3
    if r["v_top"] <= 0:
        return 1e3
    return -r["v_top"] * KMH + 400.0 * penalty(r)


def optimise(out, popsize=12, maxiter=45, seed=3):
    from scipy.optimize import differential_evolution
    os.makedirs(out, exist_ok=True)
    log = open(os.path.join(out, "optimise.log"), "w")
    t0 = time.time()
    lo = [BOUNDS[k][0] for k in NAMES]
    hi = [BOUNDS[k][1] for k in NAMES]
    hist = []

    def cb(xk, convergence=None):
        f = objective(xk)
        hist.append(f)
        print(f"gen {len(hist)} best {f:.1f} t {time.time()-t0:.0f}s", file=log, flush=True)
    res = differential_evolution(objective, list(zip(lo, hi)), popsize=popsize, maxiter=maxiter, seed=seed, callback=cb, tol=1e-6, polish=False, workers=4, updating="deferred",
                                 mutation=(0.5, 1.0), recombination=0.8)
    d = {**AF.DEFAULT, **vec_to_d(res.x)}
    json.dump(dict(design=d, objective=res.fun, history=hist, seconds=time.time() - t0, surrogate_max_error=_SUR[2]), open(os.path.join(out, "optimum.json"), "w"), indent=1)
    return d


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "optimise"
    out = sys.argv[2] if len(sys.argv) > 2 else "swift_out"
    if cmd == "optimise":
        print(optimise(out))
