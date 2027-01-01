"""r15 balance check: the pitch and Z drive margins (same `phlasma.cad.drives.check_drive` as `phlasma verify`) for the pitching assembly as rebuilt in CAD.
Inputs are read from the CAD (tools/cad_masses.py on the private CAD repo): mass, centre of mass in world y,z at the hone pose, and the radius of gyration
about the trunnion from part centroids. The older rows repeat the r14 numbers so every change is read against the same code; all rows use the r15 motor currents and the r15 6.32 kg of yoke, reducer and carriage on the Z nut.
Run from this folder with PYTHONPATH set to the repo root:  python3 stinger_r14_balance.py"""
import copy, json, os
from phlasma.cad import verbs as VB, drives as DR

HERE = os.path.dirname(os.path.abspath(__file__))
man = json.load(open(os.path.join(HERE, "stinger_r14.verify.json"))); man["_dir"] = HERE
mech = VB._load_mech(man, None)
DRV = {d["name"]: d for d in man["stages"]["drives"]}
CASES = json.load(open(os.path.join(HERE, "reports", "stinger_r14_balance_inputs.json")))


def margins(mass, cg_y, cg_z, rg):
    out = {}
    for name in ("pitch", "zcar"):
        spec, loads = copy.deepcopy(DRV[name]), copy.deepcopy(man["loads"])
        spec.pop("uncertainty", None)
        spec["lumped"][0].update(mass_kg=mass, world_point=[0.0, cg_y, cg_z], rg_mm=rg)
        for l in [loads[0]] + spec.get("loads", [])[:1]:          # the Z drive has its own copy of the weight
            l["world_point"] = [0.0, cg_y, cg_z]; l["force"][2] = -mass * 9.80665
        r = DR.check_drive(mech, spec, loads)
        out[name] = round(r["margin"], 3)
    return out


def main():
    res = []
    for c in CASES:
        m = margins(c["mass_kg"], c["cg_y"], c["cg_z"], c["rg_mm"])
        res.append(dict(c, **m)); print(f"{c['name']:44s} {c['mass_kg']:6.2f} kg  cg y {c['cg_y']:7.1f}  pitch {m['pitch']:5.2f}x  Z {m['zcar']:5.2f}x")
    json.dump(res, open(os.path.join(HERE, "reports", "stinger_r14_balance.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
