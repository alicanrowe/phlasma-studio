"""Stinger r14b: one-at-a-time sensitivity of the drive margins to the inputs that are ASSUMED, not measured.
Run from this folder:  PYTHONPATH=<repo> python stinger_tolerance_sweep.py   (writes reports/tolerance_sweep.json and .md)
Each case changes one input at a time on stinger_r14.verify.json and re-runs phlasma verify; margins below 1.5 are flagged.
Simulation only; nothing built."""
import copy, json, os
from concurrent.futures import ProcessPoolExecutor
from phlasma.cad import verify as VF

HERE = os.path.dirname(os.path.abspath(__file__))


def mass(m, k):
    for d in m["stages"]["drives"]:
        for l in d.get("lumped", []):
            l["mass_kg"] *= k
    return m


def setp(path, val):
    def f(m):
        o = m
        for p in path[:-1]:
            o = o[p]
        o[path[-1]] = val
        return m
    return f


D = ["stages", "drives"]
CASES = {
    "baseline": lambda m: m,
    "worm efficiency 0.50 / 0.25": lambda m: setp(D + [0, "transmission", "efficiency"], {"dynamic": 0.5, "static": 0.25})(m),
    "worm efficiency 0.70 / 0.45": lambda m: setp(D + [0, "transmission", "efficiency"], {"dynamic": 0.7, "static": 0.45})(m),
    "all moving masses +15 %": lambda m: mass(m, 1.15),
    "all moving masses -15 %": lambda m: mass(m, 0.85),
    "Z and X screw friction 0.20 (worn nut)": lambda m: setp(D + [1, "transmission", "mu"], [0.16, 0.20])(setp(D + [2, "transmission", "mu"], [0.16, 0.20])(m)),
    "Y stroke friction x2 (12 to 30 N)": lambda m: setp(D + [3, "transmission", "extra_force_n"], [12.0, 18.0, 30.0])(m),
    "Y belt efficiency 0.90": lambda m: setp(D + [3, "transmission", "efficiency"], 0.90)(m),
    "pitch motor current 1.2 A (thermal derate)": lambda m: setp(D + [0, "motor", "current_a"], 1.2)(m),
    "Z motor current 1.5 A (thermal derate)": lambda m: setp(D + [1, "motor", "current_a"], 1.5)(m),
    "Y friction x2, Y motor 1.8 A": lambda m: setp(D + [3, "motor", "current_a"], 1.8)(setp(D + [3, "transmission", "extra_force_n"], [12.0, 18.0, 30.0])(m)),
    "Y friction x2, Y motor 1.8 A, stroke 40 mm/s": lambda m: setp(D + [3, "profile", "vmax"], 40.0)(setp(D + [3, "motor", "current_a"], 1.8)(setp(D + [3, "transmission", "extra_force_n"], [12.0, 18.0, 30.0])(m))),
    "Y friction x2, Y motor 1.8 A, stroke 40 mm/s, accel 400": lambda m: setp(D + [3, "profile", "accel"], 400.0)(setp(D + [3, "profile", "vmax"], 40.0)(setp(D + [3, "motor", "current_a"], 1.8)(setp(D + [3, "transmission", "extra_force_n"], [12.0, 18.0, 30.0])(m)))),
    "Y 1.8 A, belt eff 0.90, stroke 40 mm/s": lambda m: setp(D + [3, "profile", "vmax"], 40.0)(setp(D + [3, "motor", "current_a"], 1.8)(setp(D + [3, "transmission", "efficiency"], 0.90)(m))),
}


def run(name):
    m = json.load(open(os.path.join(HERE, "stinger_r14.verify.json")))
    m["_dir"] = HERE
    CASES[name](m)
    out = "/tmp/tol_" + str(abs(hash(name)))
    VF.verify(m, out, lambda *a, **k: None)
    rec = json.load(open(os.path.join(out, "seal", "sealed_record.json")))
    rec = rec.get("record", rec)
    rows = {q["text"][:48]: (q["result"] or {}).get("value") for q in rec["requirements"]
            if ": the motor" in q["text"]}
    return name, rows


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as ex:
        res = dict(ex.map(run, list(CASES)))
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    json.dump(res, open(os.path.join(HERE, "reports", "tolerance_sweep.json"), "w"), indent=1)
    keys = sorted({k for r in res.values() for k in r})
    with open(os.path.join(HERE, "reports", "tolerance_sweep.md"), "w") as f:
        f.write("# Stinger r14b: drive margin sensitivity to assumed inputs (simulation only, one change at a time)\n\nRequirement is 1.5x. Values under 1.5 are marked **LOW**.\n\n| Case | " + " | ".join(keys) + " |\n|---|" + "---|" * len(keys) + "\n")
        for n, r in res.items():
            f.write(f"| {n} | " + " | ".join((("**LOW** " if (r.get(k) is not None and isinstance(r[k], (int, float)) and r[k] < 1.5) else "") + str(r.get(k))) for k in keys) + " |\n")
    print(open(os.path.join(HERE, "reports", "tolerance_sweep.md")).read())
