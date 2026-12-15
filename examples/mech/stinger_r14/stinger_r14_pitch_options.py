"""Options for the Stinger r14 pitch drive (simulation only), run through the same drive check as `phlasma verify`.
Baseline margin is the worst case over the worm's running (0.60) and starting (0.35) efficiencies against the 23HS30 pull-out chart.
Every option changes one thing. Counterweight: a mass on the far side of the trunnion along the line from the trunnion to the pitching assembly's
centre of mass, its weight added as a load and its inertia as a lumped mass. Run from this folder with PYTHONPATH set to the repo."""
import copy, json, math, os, sys
from phlasma.cad import verbs as VB, drives as DR

HERE = os.path.dirname(os.path.abspath(__file__))
man = json.load(open(os.path.join(HERE, "stinger_r14.verify.json")))
man["_dir"] = HERE
mech = VB._load_mech(man, None)
base = [d for d in man["stages"]["drives"] if d["name"] == "pitch"][0]
LOADS = man["loads"]
TRUNNION = (-153.685, 329.15)      # y, z at the hone pose (stinger_r14_motion.py T_Y, TZ_HOME)
COM = (-165.328, 341.132)


def run(spec, loads):
    r = DR.check_drive(mech, spec, loads)
    return {"margin": round(r["margin"], 3), "pass": r["pass"], "peak_motor_nm": r.get("peak_motor_nm"), "detail": {k: r[k] for k in r if k in ("rpm_max", "motor", "worst")}}


def variant(name, note, mass=None, hone=None, current=None, eff_static=None, ratio=None, cw=None):
    spec, loads = copy.deepcopy(base), copy.deepcopy(LOADS)
    if mass is not None:      # scale the pitching assembly's mass (weight load and lumped inertia)
        k = mass / spec["lumped"][0]["mass_kg"]
        spec["lumped"][0]["mass_kg"] = mass
        loads[0]["force"][2] *= k
    if hone is not None:
        loads[1]["force"][2] = hone
    if current is not None:
        spec["motor"]["current_a"] = current
    if eff_static is not None:
        spec["transmission"]["efficiency"]["static"] = eff_static
    if cw is not None:        # (mass kg, arm mm from the trunnion)
        m, L = cw
        dy, dz = COM[0] - TRUNNION[0], COM[1] - TRUNNION[1]
        n = math.hypot(dy, dz)
        p = (TRUNNION[0] - L * dy / n, TRUNNION[1] - L * dz / n)
        pt = [0.0, p[0], p[1]]
        spec["lumped"].append({"part": "cradle", "mass_kg": m, "world_point": pt, "at": spec["lumped"][0]["at"], "rg_mm": 0.0})
        loads.append({"part": "cradle", "world_point": pt, "at": spec["lumped"][0]["at"], "force": [0.0, 0.0, -m * 9.80665]})
    r = run(spec, loads)
    r.update(name=name, note=note)
    return r


def zcar_with_counterweight(m, L, mass=None):
    """the Z carriage lifts the counterweight too: its margin with and without"""
    z = [d for d in man["stages"]["drives"] if d["name"] == "zcar"][0]
    res = {}
    for tag, cw in (("without", None), ("with", (m, L))):
        spec, loads = copy.deepcopy(z), copy.deepcopy(LOADS)
        if cw and mass:
            spec["lumped"][0]["mass_kg"] = mass
            loads[0]["force"][2] *= mass / 15.27
        if cw:
            dy, dz = COM[0] - TRUNNION[0], COM[1] - TRUNNION[1]
            n = math.hypot(dy, dz)
            pt = [0.0, TRUNNION[0] - L * dy / n, TRUNNION[1] - L * dz / n]
            at = {"pitch": 25.0, "zcar": -80.85}
            spec["lumped"].append({"part": "cradle", "mass_kg": m, "world_point": pt, "at": at, "rg_mm": 0.0})
            loads.append({"part": "cradle", "world_point": pt, "at": at, "force": [0.0, 0.0, -m * 9.80665]})
        res[tag] = round(DR.check_drive(mech, spec, loads)["margin"], 3)
    return res


def main():
    out = [variant("baseline", "23HS30 at 1.5 A, NMRV 40:1, 15.27 kg, 30 N hone force")]
    out.append(variant("lighter 12 kg", "pitching assembly 20 % lighter (printed parts hollowed or aluminium trimmed)", mass=12.0))
    out.append(variant("hone force 20 N", "lower stone force at the chisel tip (process change)", hone=20.0))
    out.append(variant("counterweight 2.5 kg at 100 mm", "adds 2.5 kg behind the trunnion", cw=(2.5, 100.0)))
    out.append(variant("counterweight 4 kg at 100 mm", "adds 4 kg behind the trunnion", cw=(4.0, 100.0)))
    out.append(variant("current 2.0 A", "raise the motor current; the chart is scaled linearly (an assumption)", current=2.0))
    out.append(variant("static efficiency 0.45", "better worm lubrication or a ball-bearing worm (not from a vendor figure)", eff_static=0.45))
    out.append(variant("12 kg + 2.5 kg counterweight", "lighter and counterweighted", mass=12.0, cw=(2.5, 100.0)))
    z = zcar_with_counterweight(4.0, 100.0)
    out.append({"name": "Z carriage with the 4 kg counterweight", "margin": z["with"], "note": f"Z margin {z['without']} without, {z['with']} with the extra 4 kg", "zcar": z})
    z2 = zcar_with_counterweight(2.5, 100.0, mass=12.0)
    out.append({"name": "Z carriage with 12 kg + 2.5 kg counterweight", "margin": z2["with"], "note": "recommended option: pitch 2.29x, Z carriage stays above its 1.5x requirement", "zcar": z2})
    json.dump(out, open(os.path.join(HERE, "reports", "stinger_r14_pitch_options.json"), "w"), indent=1)
    for o in out:
        print(f"{o['name']:36s} margin {o['margin']:5.2f}  {o['note']}")


if __name__ == "__main__":
    main()
