"""A finished `phlasma cad make` run (out/make.json) -> a basic View: its solids, its rows as checks, its requirements as what was asked. The verb is not on
main yet, so this reads only what was agreed: {status, reason, files: [path or {path, name}], requirements: {key: value}, rows: [{name, value, limit, op,
unit, pass or status, source}]}. A missing field is left out, never guessed. Nothing is judged here."""
import os
import re

from .runs import _read

STATUS = {"ok": "verified", "verified": "verified", "pass": "verified", "failed": "failed", "check_failed": "failed", "refused": "refused", "bad_job": "refused", "error": "error"}


def _nice(s):
    s = re.sub(r"[_-]+", " ", str(s)).strip()
    return s[:1].upper() + s[1:]


def _check(n, r):
    ok = r.get("pass", {"pass": True, "verified": True, "ok": True, "fail": False, "failed": False}.get(r.get("status")))
    val, lim = r.get("value"), r.get("limit")
    return {"id": str(r.get("id") or f"R{n}"), "name": _nice(r.get("name") or r.get("text") or f"Check {n}"), "question": r.get("question") or r.get("plain") or "", "status": "open" if ok is None else "pass" if ok else "fail", "value": val, "limit": lim,
            "op": r.get("op") or ">=", "unit": r.get("unit") or "", "margin": r.get("margin"), "yes_no": val is None or lim is None, "method": r.get("method") or "", "source": r.get("source") or "", "assumes": r.get("assumes") or "", "inputs": []}


def build(root, a, run):
    from . import view
    out = os.path.join(root, "out")
    m = _read(os.path.join(out, "make.json"), {})
    checks = [_check(n, r) for n, r in enumerate(m.get("rows") or [], 1)]
    failed = [c for c in checks if c["status"] == "fail"]
    status = STATUS.get(m.get("status")) or STATUS.get(run.get("status")) or "done"
    status = "failed" if status == "verified" and failed else "done" if status == "verified" and not checks else status
    parts, error, top = [], None, os.path.realpath(out) + os.sep
    names = [(f.get("path") or f.get("name") or "") if isinstance(f, dict) else str(f) for f in m.get("files") or []]
    solids = [f for f in names if f.endswith(".step") and os.path.realpath(os.path.join(out, f)).startswith(top) and os.path.isfile(os.path.join(out, f))]
    if solids and status not in ("refused", "error"):
        try:
            from build123d import import_step
            from . import assembly
            req = m.get("requirements") or {}
            parts, _ = view.write_parts([assembly.part(os.path.basename(f)[:-5], _nice(os.path.basename(f)[:-5]), import_step(os.path.join(out, f)), req.get("material", "aluminium"), step=f) for f in solids], [], root)
        except Exception as e:  # noqa: BLE001 - a part that cannot be drawn must not hide its checks
            error = repr(e)
    reason = m.get("reason") or run.get("error") or ""
    n, run = len(checks), {**run, "error": reason, "_job": a["job"]}
    return {"id": a["id"], "title": _nice(m.get("title") or m.get("kind") or "Part"), "module": a["module"], "verb": a["verb"], "status": status, "seconds": run.get("seconds"), "created": a["created"], "parent": a.get("parent"), "origin": a["origin"], "request": a.get("request") or a["job"].get("text"),
            "inputs": [], "parts": parts, "joints": [], "dims": [], "results": [{"label": _nice(k), "value": v, "unit": ""} for k, v in (m.get("requirements") or {}).items() if isinstance(v, (int, float, str))][:6], "checks": checks, "failure": view._failure(run, failed, status), "sims": [],
            "files": view._files(root, out), "pattern": None, "record": None, "view_error": error, "note": "Simulation only. Nothing has been built.",
            "headline": {"verified": f"All {n} checks pass", "failed": f"{len(failed)} of {n} checks fail", "refused": "Can't be built as asked", "error": "Something broke"}.get(status, "Finished")}
