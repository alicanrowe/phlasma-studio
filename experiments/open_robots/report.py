"""Heat maps (textless, on black), per-robot evidence records and summary.json from the calibrated run. Text lives in index.html (theme tokens)."""
import copy, json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from robots import ROBOTS, need_nm, holding_nm, extra_uncertainty, G
from phlasma.cad import judge as J

CAL = J.Calibration(os.path.join(HERE, "calibration_cad_static.json"))
DEF = J.Calibration()
PRIMARY = {"parol6": "J2", "ar4": "J2", "so101": "shoulder_lift_7V4", "omx": "joint2", "openarm": "shoulder_J2"}
CMAP = LinearSegmentedColormap.from_list("v", [(0, "#4a0d1c"), (0.3, "#a63b2b"), (0.45, "#d6a23f"), (0.62, "#2aa68f"), (1, "#8ef0d6")])

def drive(j, payload, ext=1.0):
    d = dict(name="x", holding_nm=holding_nm(j), rated_a=j["rated_a"], run_a=j["run_a"], need_nm=need_nm(j, payload) * ext, **{k: j[k] for k in ("peak_nm", "hold_s") if k in j})
    return d, extra_uncertainty(j, payload)

def p_at(j, payload, ext, cal):
    d, e = drive(j, payload, ext); return J.drive_judge(d, cal, n=4000, extra_uncertainty=e)

def implied_max(j, cal, hi=40.0):
    lo = 0.0
    if not p_at(j, 0.0, 1.0, cal)["pass_"]: return 0.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if p_at(j, mid, 1.0, cal)["pass_"]: lo = mid
        else: hi = mid
    return round(lo, 2)

def main():
    exp = json.load(open(os.path.join(HERE, "expected.json")))["cases"]
    before = json.load(open(os.path.join(HERE, "results_sourced.json"))); after = json.load(open(os.path.join(HERE, "results_calibrated.json")))
    loo = json.load(open(os.path.join(HERE, "calibration_result.json")))
    os.makedirs(os.path.join(HERE, "figures"), exist_ok=True); os.makedirs(os.path.join(HERE, "evidence"), exist_ok=True)
    summary = {"robots": {}, "calibration": loo}
    for rb, R in ROBOTS.items():
        j = R["joints"][PRIMARY[rb]]; rated = R["rated_payload_kg"] or 0.0; span = R["rated_payload_kg"] or 0.5
        xs = np.linspace(0, span * 3.5, 44); ys = np.linspace(0.3, 1.0, 22)
        PP = [[p_at(j, x, y, CAL) for x in xs] for y in ys]; Z = np.array([[r["p_pass"] for r in row] for row in PP]); M = np.array([[r["margin_median"] for r in row] for row in PP])
        fig = plt.figure(figsize=(16, 8), dpi=100, facecolor="black")
        ax = fig.add_axes([0.04, 0.08, 0.30, 0.84], facecolor="black"); ax.axis("off")
        rv = p_at(j, rated, 1.0, CAL); col = "#2aa68f" if rv["pass_"] else "#c0432d"
        L = j["d_payload"]; ax.set_xlim(-0.1 * L, 1.15 * L); ax.set_ylim(-0.6 * L, 0.6 * L); ax.set_aspect("equal")
        ax.plot([0, L], [0, 0], color="#8a8f98", lw=9, solid_capstyle="round"); ax.add_patch(plt.Circle((0, 0), 0.07 * L, color=col, zorder=5))
        ax.add_patch(plt.Circle((L, 0), 0.03 * L + 0.08 * L * np.sqrt(max(rated, 0.15) / 0.5), fill=False, ec="#e6e8ec", lw=2))
        ax.annotate("", xy=(L, -0.45 * L), xytext=(L, -0.06 * L), arrowprops=dict(arrowstyle="-|>", color="#e6e8ec", lw=2))
        ax2 = fig.add_axes([0.40, 0.10, 0.57, 0.80], facecolor="black"); ax2.imshow(np.log2(np.clip(M, 0.25, 4)), origin="lower", cmap=CMAP, vmin=np.log2(0.5), vmax=np.log2(3.0), aspect="auto", extent=[0, xs[-1], ys[0], ys[-1]], interpolation="bilinear")
        ax2.contour(xs, ys, Z, levels=[0.99], colors="white", linewidths=1.6)
        ax2.plot([rated], [1.0], "o", mfc="none", mec="white", mew=2.5, ms=16)
        for s in ax2.spines.values(): s.set_color("#333")
        ax2.set_xticks([]); ax2.set_yticks([]); ax2.set_ylim(0.27, 1.05); ax2.set_xlim(0, xs[-1])
        fig.savefig(os.path.join(HERE, "figures", rb + ".png"), facecolor="black"); plt.close(fig)
        cases = [c for c in after if c["robot"] == rb]; cb = {c["id"]: c for c in before}
        ev = os.path.join(HERE, "evidence", rb + ".job.json")
        reqs = [dict(id=f"R{i+1}", text=f"{rb} {jn} holds {rated:g} kg at the worst posture (vendor rating)", source=R["src"].split(" ; ")[0], verify=dict(kind="drive", drive=dict(drive(R['joints'][jn], rated)[0], name=f"{rb}.{jn}", extra_uncertainty=round(drive(R['joints'][jn], rated)[1], 4))))
                for i, jn in enumerate(R["joints"]) if not (rb == "so101" and "12V" in jn)] if R["rated_payload_kg"] else []
        if reqs:
            json.dump(dict(design=dict(name=R["name"], revision="published spec", date="2026-12-03", note="evidence from published numbers only; nothing built or measured by us"), requirements=reqs, calibration="calibration_cad_static.json", base="."), open(ev, "w"), indent=1)
            subprocess.run([sys.executable, "-m", "phlasma", "cad", "evidence", ev, "--out", os.path.join(HERE, "evidence", rb)], capture_output=True)
        summary["robots"][rb] = dict(name=R["name"], maker=R["maker"], license=R["license"], source=R["src"], rated=R["rated_note"], rated_payload_kg=R["rated_payload_kg"],
            joint=PRIMARY[rb], verdict_at_rating=("pass" if rv["pass_"] else "fail"), p_at_rating=rv["p_pass"], margin_median=rv["margin_median"],
            implied_max_payload_kg=implied_max(j, CAL), implied_max_uncalibrated_kg=implied_max(j, DEF), weak_spot=R["weak"],
            cases=[dict(id=c["id"], kind=c["kind"], expect=c["expect"], before=cb[c["id"]]["verdict"], after=c["verdict"], ok_after=c["match"], ok_before=cb[c["id"]]["match"], payload_kg=c["payload_kg"], why=c["why"]) for c in cases])
    gt = [c for c in after if c["kind"] == "ground_truth"]; gb = [c for c in before if c["kind"] == "ground_truth"]
    summary["score"] = dict(ground_truth_before=f"{sum(c['match'] for c in gb)}/{len(gb)}", ground_truth_after=f"{sum(c['match'] for c in gt)}/{len(gt)}")
    json.dump(summary, open(os.path.join(HERE, "summary.json"), "w"), indent=1)
    print(json.dumps(summary["score"]), {k: (v["verdict_at_rating"], v["p_at_rating"], v["implied_max_payload_kg"], v["implied_max_uncalibrated_kg"]) for k, v in summary["robots"].items()})
main()
