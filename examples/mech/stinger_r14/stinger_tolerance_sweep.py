"""Stinger r15: one-at-a-time sensitivity of the drive margins to the inputs that are ASSUMED, not measured.
Run from this folder:  PYTHONPATH=<repo> python stinger_tolerance_sweep.py   (writes reports/tolerance_sweep.json and .md)
Each case changes one input at a time on stinger_r14.verify.json and re-runs the drives stage of phlasma verify; margins below 1.5 are flagged.
Simulation only; nothing built."""
import copy, json, os
from concurrent.futures import ProcessPoolExecutor
from phlasma.cad import verify as VF

HERE = os.path.dirname(os.path.abspath(__file__))


def mass(m, k):
    """every moving mass: inertia, weight on the pitch axis and on the Z nut, guide friction. (Until r15 only the inertia was scaled, so the Z margin did not move.)"""
    drives = m["stages"]["drives"]
    for d in drives:
        for l in d.get("lumped", []):
            l["mass_kg"] *= k
        if "moving_mass_kg" in d["transmission"]:
            d["transmission"]["moving_mass_kg"] *= k
    for l in m["loads"] + [l for d in drives for l in d.get("loads", [])]:
        if l["force"][2] < 0:                       # weights point down; the hone force points up and stays
            l["force"][2] *= k
    return m


def empty_drum(m):
    """all six chisels taken out (tools/cad_masses.py, pitching_no_chisels); the 30 N hone force is kept"""
    for l in [m["loads"][0], m["stages"]["drives"][1]["loads"][0]]:
        l["world_point"] = [0.0, -167.19, 342.44]; l["force"][2] = -14.91 * 9.80665
    for d in m["stages"]["drives"][:2]:
        d["lumped"][0].update(mass_kg=14.91, world_point=[0.0, -167.19, 342.44], rg_mm=104.4)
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
    "all moving masses +5 %": lambda m: mass(m, 1.05),
    "all moving masses -15 %": lambda m: mass(m, 0.85),
    "Z and X screw friction 0.20 (worn nut)": lambda m: setp(D + [1, "transmission", "mu"], [0.16, 0.20])(setp(D + [2, "transmission", "mu"], [0.16, 0.20])(m)),
    "Y stroke friction x2 (12 to 30 N)": lambda m: setp(D + [3, "transmission", "extra_force_n"], [12.0, 18.0, 30.0])(m),
    "Y belt efficiency 0.90": lambda m: setp(D + [3, "transmission", "efficiency"], 0.90)(m),
    "pitch motor current x0.8 = 1.68 A (thermal derate)": lambda m: setp(D + [0, "motor", "current_a"], 1.68)(m),
    "Z motor current x0.88 = 1.63 A (thermal derate)": lambda m: setp(D + [1, "motor", "current_a"], 1.63)(m),
    "Z motor on the maker's older half-step chart": lambda m: setp(D + [1, "motor", "name"], "17HS24-2104S/half-step chart")(m),
    "Y motor current 1.5 A (thermal derate)": lambda m: setp(D + [3, "motor", "current_a"], 1.5)(m),
    "Y friction x2, belt efficiency 0.90": lambda m: setp(D + [3, "transmission", "efficiency"], 0.90)(setp(D + [3, "transmission", "extra_force_n"], [12.0, 18.0, 30.0])(m)),
    "no chisels in the drum": empty_drum,
    "no chisels, worm efficiency 0.50 / 0.25": lambda m: setp(D + [0, "transmission", "efficiency"], {"dynamic": 0.5, "static": 0.25})(empty_drum(m)),
}


def run(name):
    m = json.load(open(os.path.join(HERE, "stinger_r14.verify.json")))
    m["_dir"] = HERE
    m["stages"] = {"drives": m["stages"]["drives"]}
    for d in m["stages"]["drives"]:
        d.pop("uncertainty", None)                  # one value at a time here; the spread is stinger_monte_carlo.py's job
    CASES[name](m)
    out = "/tmp/tol_" + str(list(CASES).index(name))
    VF.verify(m, out, lambda *a, **k: None)
    return name, {r["name"]: r["margin_exact"] for r in json.load(open(os.path.join(out, "work", "drives.json")))}


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as ex:
        res = dict(ex.map(run, list(CASES)))
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    json.dump(res, open(os.path.join(HERE, "reports", "tolerance_sweep.json"), "w"), indent=1)
    keys = sorted({k for r in res.values() for k in r})
    with open(os.path.join(HERE, "reports", "tolerance_sweep.md"), "w") as f:
        f.write("# Stinger r15: drive margin sensitivity to assumed inputs (simulation only, one change at a time)\n\nRequirement is 1.5x. Values under 1.5 are marked **LOW**.\n\n| Case | " + " | ".join(keys) + " |\n|---|" + "---|" * len(keys) + "\n")
        for n, r in res.items():
            f.write(f"| {n} | " + " | ".join((("**LOW** " if r[k] < 1.5 else "") + f"{r[k]:.2f}") for k in keys) + " |\n")
    print(open(os.path.join(HERE, "reports", "tolerance_sweep.md")).read())
