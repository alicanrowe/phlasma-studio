"""Glove adapter: read solved glove runs as gate values for the optimizer.

A glove study evaluates two solves per trial, the worn (closed) pose and the open donning pose, because the flap is only
spread in the open one (see the v7 notes). Each run folder holds run.json (`phlasma garment glove`) and fit.json (the
tower's fit gate: ease_bands, hump, donning, orphan_holes, run_checks). This module only reads numbers the solves
produced. A number that isn't there is left out, and spec.evaluate fails any gate it can't find, so a skipped
measurement never passes."""
import json, os, sys


def _fit(d):
    p = os.path.join(d, "fit.json")
    return json.load(open(p)) if os.path.exists(p) else {}


def pose_gates(run_dir):
    """Raw numbers from one pose's run folder."""
    g = {}
    rj = json.load(open(os.path.join(run_dir, "run.json")))
    c = rj.get("checks", {})
    if "seams_closed" in c: g["seam_gap_p95_mm"] = c["seams_closed"]["p95_mm"]
    if "no_penetration" in c: g["penetration_pct"] = c["no_penetration"]["pct"]
    if "stretch" in c: g["stretch_p95_pct"] = c["stretch"]["p95_pct"]
    if "clipping" in c:
        cl = c["clipping"]
        g["clip_overlap_mm"] = max(cl.get("leather_in_form", {}).get("worst_overlap_mm", 0.0),
                                   cl.get("leather_in_leather", {}).get("worst_overlap_mm", 0.0))
    f = _fit(run_dir)
    rows = {r["section"]: r["ease_mm"] for r in f.get("ease_bands", {}).get("rows", [])}
    if "knuckles" in rows: g["knuckle_ease_mm"] = g["knuckle_ease_max_mm"] = rows["knuckles"]
    if "wrist" in rows: g["wrist_ease_mm"] = g["wrist_ease_max_mm"] = rows["wrist"]
    if "donning" in f: g["donning_margin_mm"] = round(f["donning"]["open_mm"] - f["donning"]["need_mm"], 2)
    if "hump" in f: g["hump_mm"] = f["hump"]["solved"]["max_excess_mm"]
    if "orphan_holes" in f: g["orphan_holes"] = f["orphan_holes"]["count"]
    return g


def merge(closed, opened):
    """One gates dict per trial. Ease is judged on the worn pose (the open wrist is expected to be wide: donning judges it).
    Donning is judged on the open pose. Every other gate takes the worse of the two poses."""
    worse_hi = ("hump_mm", "seam_gap_p95_mm", "penetration_pct", "stretch_p95_pct", "clip_overlap_mm", "orphan_holes")
    g = {k: v for k, v in closed.items() if k.endswith("ease_mm") or k.endswith("ease_max_mm")}
    for k in worse_hi:
        v = [d[k] for d in (closed, opened) if k in d]
        if len(v) == 2: g[k] = max(v)       # both poses must measure it; one missing leaves the gate unmeasured
    if "donning_margin_mm" in opened: g["donning_margin_mm"] = opened["donning_margin_mm"]
    return g


def main(argv):
    """python -m phlasma.optimize.glove TRIAL_DIR  -> reads TRIAL_DIR/closed and TRIAL_DIR/open, writes gates.json."""
    d = argv[0]
    g = merge(pose_gates(os.path.join(d, "closed")), pose_gates(os.path.join(d, "open")))
    json.dump(g, open(os.path.join(d, "gates.json"), "w"), indent=1)
    print(json.dumps(g))


if __name__ == "__main__":
    main(sys.argv[1:])
