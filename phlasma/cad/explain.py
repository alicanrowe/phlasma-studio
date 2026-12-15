"""`phlasma explain record.json` (and the explain.md that `phlasma verify` writes beside its report): a plain-English account of an evidence record with no GUI.
For each requirement: the question, the answer, the number against its limit, how it was checked, whether this run produced it or it was recorded earlier,
and what it assumes. Then the weakest margins (numeric rows only; pass/fail rows have no margin), what failed or is unproven, and what the record does not prove.
Reads the record only; it adds no judgement of its own."""
import json
import os

from ..core.jobs import BadJob

STATUS = {"verified_simulated": "checked by simulation in this record", "verified_imported": "checked, from a result imported into this record",
          "failed": "FAILED", "unverified": "NOT PROVEN (nothing checked it)"}


def _num(x):
    return f"{x:.4g}" if isinstance(x, (int, float)) else str(x)


def _line(q):
    r = q.get("result") or {}
    unit = r.get("unit", "")
    bits = []
    if r and unit != "pass" and "value" in r:
        bits.append(f"value {_num(r['value'])} {unit} against a limit of {r.get('op', '')} {_num(r.get('limit'))} {unit}".strip())
        m = (q.get("safety") or {}).get("margin")
        if m is not None:
            bits.append(f"{_num(m)}x clear of the limit")
    if r.get("from"):
        bits.append(("run for this record" if r.get("this_run") else "recorded from an earlier run, not re-run") + f" ({str(r['from']).replace(' (this run)', '')})")
    return "; ".join(bits)


def explain_record(rec):
    reqs = rec.get("requirements", [])
    c = rec.get("counts", {})
    L = [f"# {rec.get('design', {}).get('name', 'Design')} {rec.get('design', {}).get('revision', '')}: what was checked", "",
         f"Record status: **{rec.get('status')}**. {len(reqs)} requirements: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in c.items() if v) + ".", "",
         "## Each requirement", ""]
    for q in reqs:
        L.append(f"**{q['id']}. {q.get('plain') or q['text']}** {STATUS.get(q.get('status'), q.get('status'))}.")
        d = _line(q)
        if d:
            L.append(f"- {d}")
        if q.get("method"):
            L.append(f"- How: {q['method']}.")
        a = (q.get("result") or {}).get("assumes")
        if a:
            L.append(f"- Assumes: {a}.")
        L.append("")
    nums = [q for q in reqs if (q.get("result") or {}).get("unit") not in ("pass", None) and (q.get("safety") or {}).get("margin") is not None and q.get("status") != "unverified"]
    nums.sort(key=lambda q: q["safety"]["margin"])
    L += ["## Weakest margins", ""]
    L += [f"{i + 1}. {q['text']}: {_num(q['result']['value'])} {q['result']['unit']} against {q['result']['op']} {_num(q['result']['limit'])} ({_num(q['safety']['margin'])}x clear of the limit)"
          for i, q in enumerate(nums[:5])] or ["No numeric margins in this record."]
    bad = [q for q in reqs if q.get("status") in ("failed", "unverified")]
    L += ["", "## Failed or not proven", ""]
    L += [f"- {q['id']} {q['text']}: {STATUS[q['status']]}" for q in bad] or ["Nothing failed and nothing is unproven."]
    lim = rec.get("limits_of_this_record") or []
    L += ["", "## What this record does not prove", ""] + [f"- {x}" for x in (lim if isinstance(lim, list) else [lim])] + [""]
    return "\n".join(L)


def explain(job, out, log, **opts):
    """verb: {"record": path to evidence_record.json or a sealed_record.json} -> explain.md"""
    p = job.get("record")
    if not p:
        raise BadJob("explain: needs 'record'")
    p = p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p)
    rec = json.load(open(p))
    rec = rec.get("record", rec)
    if "requirements" not in rec:
        raise BadJob("explain: not an evidence record")
    md = explain_record(rec)
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "explain.md")
    open(path, "w").write(md)
    return {"outputs": {"explain": path}, "checks": {"explained": {"pass": True}}, "metrics": {"requirements": len(rec["requirements"]), "status": rec.get("status")}}
