"""Stinger r14: which chisel widths pass the drive and holding rows if only the hone force changes with blade width?
Run from this folder:  PYTHONPATH=<repo> python stinger_width_sweep.py   (writes reports/width_sweep.json and reports/width_sweep.md)
ASSUMED, not known: the hone normal force scales with blade width (STAGE_LOADS.md gives 30 N for the 1 in chisel only), and stone friction scales with it (mu itself is an assumed 0.2 to 0.5).
NOT re-checked: the drum chamber bore, the guide wedge, the jaw, chisel mass and centre of mass (all kept at the 1 in values), so a wider chisel that passes here may still not fit the machine.
Simulation only; nothing built."""
import copy
import json
import os

from phlasma.cad import verify as VF, optimize as OP

HERE = os.path.dirname(os.path.abspath(__file__))
WIDTHS_IN = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
BASE_FORCE_N, BASE_WIDTH_IN = 30.0, 1.0


def rows(out):
    rec = json.load(open(os.path.join(out, "seal", "sealed_record.json")))
    rec = rec.get("record", rec)
    return {q["text"]: {"status": q.get("status"), "value": (q.get("result") or {}).get("value"), "limit": (q.get("result") or {}).get("limit")} for q in rec["requirements"]}


def main():
    man = json.load(open(os.path.join(HERE, "stinger_r14.verify.json")))
    man["_dir"] = HERE
    res = []
    for w in WIDTHS_IN:
        k = w / BASE_WIDTH_IN
        m = copy.deepcopy(man)
        for p in ({"path": "loads[1].force[2]", "op": "set", "value": BASE_FORCE_N * k},
                  {"path": "stages.statics.loads[1].force[2]", "op": "set", "value": BASE_FORCE_N * k},
                  {"path": "stages.drives[3].transmission.extra_force_n", "op": "mul", "value": k}):
            OP.apply_patch(m, p)
        out = os.path.join("/tmp", f"stinger_w{w}")
        VF.verify(m, out, lambda *a, **kw: None)
        r = rows(out)
        failing = {t: v for t, v in r.items() if not str(v["status"]).startswith("verified")}
        res.append({"width_in": w, "hone_force_n": BASE_FORCE_N * k, "rows": len(r), "failing": failing})
        print(w, len(failing), flush=True)
    os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
    json.dump(res, open(os.path.join(HERE, "reports", "width_sweep.json"), "w"), indent=1)
    with open(os.path.join(HERE, "reports", "width_sweep.md"), "w") as f:
        f.write("# Stinger r14: chisel width sweep (simulation only, nothing built)\n\nOnly the hone force (30 N per inch of width) and the stone friction force scale with width. Chamber bore, wedge, jaw and chisel mass are NOT re-checked.\n\n| Width (in) | Hone force (N) | Rows failing |\n|---|---|---|\n")
        for r in res:
            f.write(f"| {r['width_in']} | {r['hone_force_n']:.1f} | {len(r['failing'])} of {r['rows']}" + (": " + "; ".join(f"{t[:60]} ({v['value']} vs {v['limit']})" for t, v in r['failing'].items()) if r["failing"] else "") + " |\n")
    return res


if __name__ == "__main__":
    main()
