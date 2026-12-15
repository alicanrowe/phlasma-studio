"""Read spark/results/*.json and print the honest one-page summary (also written to spark/results/SUMMARY.md).
Does not claim a win unless the held-out number beats the plain baseline by a margin."""
import json, glob, os

out = ["# Spark run summary", ""]
for f in sorted(glob.glob("spark/results/pick_stall*.json")):
    r = json.load(open(f))
    ho = r.get("held_out", {})
    t, l = ho.get("trained"), ho.get("integral_law")
    verdict = "no result" if t is None else ("BEATS the law" if t > l + 0.03 else "does not beat the law (within +/-0.03)")
    out.append(f"- {os.path.basename(f)}: device {r.get('device')}, envs {r.get('envs')}, trained {t}, plain integral law {l}: {verdict}")

pf = "spark/results/peg_es.json"
if os.path.exists(pf):
    r = json.load(open(pf))
    lg = r["log"]
    h = r.get("held_out", {})
    t, s = h.get("trained"), h.get("plain_servo")
    verdict = "no result" if t is None else ("BEATS the plain servo" if t > s + 0.05 else "does not beat the plain servo (within +/-0.05)")
    out.append(f"- peg ES (square-bar peg, 1 mm clearance, 2 mm chamfer): {len(lg)} generations; held-out ({h.get('episodes')} episodes) trained {t}, plain servo {s}: {verdict}")

out += ["", "Simulation only. Compare held-out numbers, not training reward."]
open("spark/results/SUMMARY.md", "w").write("\n".join(out))
print("\n".join(out))
