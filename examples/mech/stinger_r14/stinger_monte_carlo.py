"""Stinger r15: Monte Carlo over the ASSUMED drive inputs (not measured). Run from this folder:
  PYTHONPATH=<repo> python stinger_monte_carlo.py [N]    (writes reports/monte_carlo.json and .md; seed 14)
Sampled uniformly: worm efficiency dynamic 0.45 to 0.75 (static = 0.58 x dynamic), every moving mass x0.90 to x1.20 (inertia and weight),
screw friction 0.10 to 0.22 (oiled to worn), stone stroke friction force x0.5 to x2.5 on the Y drive, belt efficiency 0.88 to 0.98.
Reports the probability that each drive never stalls (1.0x) and keeps its 1.5x margin. Simulation only; ranges are judgement, not data.
Slow on purpose: every sample is a full solve. The manifest's own "uncertainty" blocks do the same with 2,000 samples and +-10 % on the motor chart in one run; this is their cross-check."""
import copy, json, os, random, sys
from concurrent.futures import ProcessPoolExecutor
from phlasma.cad import verify as VF
from stinger_tolerance_sweep import mass

HERE = os.path.dirname(os.path.abspath(__file__))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 48


def draw(i):
    r = random.Random(14000 + i)
    return dict(dyn=r.uniform(0.45, 0.75), mass=r.uniform(0.9, 1.2), mu=r.uniform(0.10, 0.22), fk=r.uniform(0.5, 2.5), belt=r.uniform(0.88, 0.98))


def run(i):
    p = draw(i)
    m = json.load(open(os.path.join(HERE, "stinger_r14.verify.json")))
    m["_dir"] = HERE
    m["stages"] = {"drives": m["stages"]["drives"]}
    mass(m, p["mass"])
    for d in m["stages"]["drives"]:
        t = d["transmission"]
        d.pop("uncertainty", None)
        if d["name"] == "pitch":
            t["efficiency"] = {"dynamic": p["dyn"], "static": 0.58 * p["dyn"]}
        if t.get("kind") == "screw":
            t["mu"] = [p["mu"], p["mu"]]
        if d["name"] == "ystage_stroke":
            t["extra_force_n"] = [f * p["fk"] for f in t["extra_force_n"]]
            t["efficiency"] = p["belt"]
            if os.environ.get("TPR"):
                t["travel_per_rev_mm"] = float(os.environ["TPR"])
    out = f"/tmp/mc_{i}"
    VF.verify(m, out, lambda *a, **k: None)
    rows = json.load(open(os.path.join(out, "work", "drives.json")))
    return {"i": i, **p, "margins": {r["name"]: r["margin_exact"] for r in rows}}


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(run, range(N)))
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    json.dump(res, open(os.path.join(HERE, "reports", "monte_carlo" + os.environ.get("TAG", "") + ".json"), "w"), indent=1)
    names = list(res[0]["margins"])
    with open(os.path.join(HERE, "reports", "monte_carlo" + os.environ.get("TAG", "") + ".md"), "w") as f:
        f.write(f"# Stinger r15: Monte Carlo on assumed drive inputs ({N} samples, simulation only)\n\nInputs and ranges: see `stinger_monte_carlo.py`. Requirement 1.5x.\n\n| Drive | P(margin >= 1.0), never stalls | P(margin >= 1.5) | min | median |\n|---|---|---|---|---|\n")
        for n in names:
            v = sorted(r["margins"][n] for r in res)
            f.write(f"| {n} | {sum(x >= 1.0 for x in v) / len(v):.0%} | {sum(x >= 1.5 for x in v) / len(v):.0%} | {v[0]:.2f} | {v[len(v) // 2]:.2f} |\n")
        allp = sum(all(x >= 1.5 for x in r["margins"].values()) for r in res) / len(res)
        f.write(f"\nAll drives pass together in {allp:.0%} of samples.\n")
    print(open(os.path.join(HERE, "reports", "monte_carlo" + os.environ.get("TAG", "") + ".md")).read())
