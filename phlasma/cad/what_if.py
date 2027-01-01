"""Verb `what_if`: change one requirement, re-run everything that depends on it, and list what changed. Non-interactive.
Job: {"manifest": verify manifest path, "title": "...", "changes": [{"path", "op": set|mul|append, "value", "why"}],
      "generators": [{"verb": "flat_guide", "job": {...base job...}, "override": {...changed keys...}, "why"}],
      "assumptions": ["each thing taken to scale or stay fixed that the tool cannot know"]}
It runs verify on the base and on the changed manifest (stages unchanged by the change come from the verify cache), runs each generator for both, and writes
what_if.md and what_if.json: every requirement row that changed status or margin, rows that now fail, generator metrics side by side, and the assumptions.
It changes only what the job says; nothing else is guessed. Simulation only."""
import copy
import json
import os

from ..core.jobs import BadJob


def _rows(out):
    rec = json.load(open(os.path.join(out, "seal", "sealed_record.json")))
    rec = rec.get("record", rec)
    return {q["text"]: {"status": q.get("status"), "value": (q.get("result") or {}).get("value"), "limit": (q.get("result") or {}).get("limit"), "unit": (q.get("result") or {}).get("unit"),
                        "margin": (q.get("safety") or {}).get("margin")} for q in rec["requirements"]}


def what_if(job, out, log, **opts):
    from . import verify as VF, optimize as OP, verbs as VB
    base_dir = job.get("_dir", ".")
    mp = job["manifest"] if os.path.isabs(job["manifest"]) else os.path.join(base_dir, job["manifest"])
    man = json.load(open(mp))
    man["_dir"] = os.path.dirname(mp)
    changed = copy.deepcopy(man)
    for p in job.get("changes", []):
        OP.apply_patch(changed, p)
    os.makedirs(out, exist_ok=True)
    quiet = lambda *a, **k: None
    VF.verify(copy.deepcopy(man), os.path.join(out, "base"), quiet)
    warned = VF.verify(changed, os.path.join(out, "changed"), quiet)["metrics"].get("warnings", [])
    a, b = _rows(os.path.join(out, "base")), _rows(os.path.join(out, "changed"))
    diffs, worse = [], []
    for t in sorted(set(a) | set(b)):
        x, y = a.get(t), b.get(t)
        if x is None or y is None:
            diffs.append({"text": t, "base": x, "changed": y, "note": "only in one run"})
            continue
        mv = lambda r: r["value"]
        moved = (x["status"] != y["status"]) or (isinstance(mv(x), (int, float)) and isinstance(mv(y), (int, float)) and abs(mv(x) - mv(y)) > 0.005 * max(abs(mv(x)), 1e-9))
        if moved:
            diffs.append({"text": t, "base": x, "changed": y})
        if x["status"] != "failed" and y["status"] == "failed":
            worse.append(t)
    gens = []
    for g in job.get("generators", []):
        verb = VB.VERBS[g["verb"]]
        outs = {}
        for tag, over in (("base", {}), ("changed", g.get("override", {}))):
            j = {**g["job"], **over}
            j.pop("compare_stl", None) if tag == "changed" else None
            r = verb(j, os.path.join(out, "gen_" + g["verb"] + "_" + tag), quiet)
            outs[tag] = {"metrics": r.get("metrics", {}), "checks": {k: bool(v.get("pass")) for k, v in r.get("checks", {}).items()}}
        gens.append({"verb": g["verb"], "why": g.get("why", ""), "override": g.get("override", {}), **outs})
    res = {"title": job.get("title", "what if"), "changes": job.get("changes", []), "rows_changed": diffs, "newly_failing": worse, "warnings": warned, "generators": gens, "assumptions": job.get("assumptions", [])}
    json.dump(res, open(os.path.join(out, "what_if.json"), "w"), indent=1, default=str)
    L = [f"# What if: {res['title']}", "", "Simulation only; nothing built.", "", "## What was changed", ""]
    L += [f"- `{c['path']}` {c.get('op', 'set')} {c['value']}" + (f": {c['why']}" if c.get("why") else "") for c in res["changes"]] or ["- (nothing in the manifest)"]
    L += ["", "## Requirements that moved", ""]
    for d in diffs:
        if d.get("note"):
            L.append(f"- {d['text']}: {d['note']}")
            continue
        x, y = d["base"], d["changed"]
        L.append(f"- {d['text']}: {x['status']} {x['value']} {x['unit']} -> {y['status']} {y['value']} {y['unit']} (limit {y['limit']})")
    if not diffs:
        L.append("- none: every requirement row has the same status and value")
    L += ["", "## Newly failing", ""] + ([f"- {t}" for t in worse] or ["- nothing"]) + ["", "## Passes on paper but may not hold (the changed design)", ""] + ([f"- {w}" for w in warned] or ["- no warnings"]) + ["", "## Regenerated parts", ""]
    for g in gens:
        L.append(f"**{g['verb']}** ({g['why']}): override {json.dumps(g['override'])}")
        ba, ch = g["base"]["metrics"], g["changed"]["metrics"]
        for k in sorted(set(ba) | set(ch)):
            if isinstance(ba.get(k), (int, float)) or isinstance(ch.get(k), (int, float)):
                L.append(f"- {k}: {ba.get(k)} -> {ch.get(k)}")
        L.append("- checks: " + ", ".join(f"{k}={'pass' if v else 'FAIL'}" for k, v in g["changed"]["checks"].items()))
    L += ["", "## Taken as given (the tool cannot know these)", ""] + [f"- {x}" for x in res["assumptions"]] + [""]
    open(os.path.join(out, "what_if.md"), "w").write("\n".join(L))
    return {"outputs": {"report": os.path.join(out, "what_if.md"), "json": os.path.join(out, "what_if.json")},
            "checks": {"what_if_ran": {"pass": True}, "nothing_newly_failing": {"pass": not worse, "failing": worse}},
            "metrics": {"rows_moved": len(diffs), "newly_failing": len(worse), "warnings": warned}}
