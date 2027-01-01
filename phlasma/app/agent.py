"""Agents and the window share one set of runs: `phlasma mcp` (and the CLI without --out) records its runs here, so an open window shows them
live. Also the MCP tools for the window itself: app_runs, app_view, app_edit, app_open. Standard library only; nothing prints."""
import contextlib
import os
import queue
import subprocess
import tempfile
import threading
import webbrowser

from . import catalog, runs, words

_done = queue.Queue()  # roots of finished runs that still need a view
_drawer = None


def run(module, verb, fn, job, opts=None, echo=False, later=True, **meta):
    """run a verb into the shared store, or a temp folder when the store can't be written; -> (run, out folder, run id or None)"""
    from ..core.jobs import load_job, run_verb
    job, opts = load_job(job), opts or {}
    try:
        rid, root = runs.new_run(module, verb, job, **{"origin": "agent", "state": "running", "title": catalog.CATALOG.get(verb, {}).get("title"),
                                                       "job_dir": job.get("_dir") or os.getcwd(), "opts": opts, **meta})
        out = os.path.join(root, "out")
    except (OSError, TypeError, ValueError):
        rid, root, out = None, None, tempfile.mkdtemp(prefix=f"phlasma_{module}_{verb}_")
    try:
        r = run_verb(module, verb, fn, job, out, echo=echo, **opts)
    except BaseException:
        if root:
            runs.release(root)  # reads as stopped
        raise
    if root:
        _draw(root, later)
    return r, out, rid


def _draw(root, later):
    """make the view in another process: the result goes back at once, and a part that can't be drawn can't spoil it"""
    global _drawer
    if not later:  # the CLI is about to exit
        with contextlib.suppress(OSError):
            _spawn([root])
        return runs.release(root)
    if _drawer is None:
        _drawer = threading.Thread(target=_drawing, daemon=True)
        _drawer.start()
    _done.put(root)


def _spawn(roots):
    cmd, env = runs.command("app-worker", *roots)
    return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _waiting():
    roots = []
    with contextlib.suppress(queue.Empty):
        while True:
            roots.append(_done.get_nowait())
    return roots


def _drawing():
    """one drawing process at a time, however many runs an agent fires off"""
    while True:
        roots = [_done.get(), *_waiting()]
        with contextlib.suppress(OSError):
            _spawn(roots).wait()
        for r in roots:
            runs.release(r)


def finish():
    """the agent is leaving: hand what is still undrawn to a process that outlives us"""
    roots = _waiting()
    if roots:
        with contextlib.suppress(OSError):
            _spawn(roots)


# ---- the window's own tools

def _root(a):
    root = runs.root_of(a.get("id"))
    if not root:
        raise ValueError("no such run; app_runs lists them")
    return root


def _short(v, n=60):
    """long number lists (outlines, curves) cut to their start: an agent reads the verdict, the files hold the rest"""
    if isinstance(v, dict):
        return {k: _short(x, n) for k, x in v.items()}
    if isinstance(v, list):
        return [_short(x, n) for x in v[:n]] + ([f"... {len(v) - n} more"] if len(v) > n else [])
    return v


def app_runs(a):
    rows = runs.listing(1000 if a.get("status") else int(a.get("limit") or 20))
    return {"runs": [r for r in rows if a.get("status") in (None, r["status"])][:int(a.get("limit") or 20)]}


def app_view(a):
    root = _root(a)
    v = runs._obj(os.path.join(root, "view", "view.json"))
    v = words.dress(v, root) if v else v
    return {**(v if a.get("full") else _short(v)), **({} if v else runs.info(a["id"])), "job": runs._obj(os.path.join(root, "app.json")).get("job"), "run_folder": os.path.join(root, "out")}


def app_open(a):
    from . import instance
    if a.get("id"):
        _root(a)
    w = instance.start()
    at = f"#/runs/{a['id']}" if a.get("id") else ""
    if a.get("show", True):
        threading.Thread(target=webbrowser.open, args=(instance.address(w) + at,), daemon=True).start()
    return {"address": instance.address(w, key=False) + at, "needs_key": bool(w.get("key")), "unavailable": instance.missing()}


def edit(a):
    """-> (module, verb, job, opts, meta) of a follow-up run: the same job with some inputs changed, as when a person edits a dimension"""
    root, new = _root(a), a.get("set")
    if not isinstance(new, dict) or not new:
        raise ValueError('"set" must be an object of inputs to change, like {"force_n": 50}')
    p = runs._obj(os.path.join(root, "app.json"))
    job = {k: v for k, v in {**p["job"], **new}.items() if new.get(k, v) is not None}
    return p["module"], p["verb"], {**job, "_dir": p.get("job_dir") or root}, p.get("opts"), \
        {"parent": a["id"], "request": a.get("request") or p.get("request"), "stated": p.get("stated", []), "why": {k: v for k, v in (p.get("why") or {}).items() if k not in new}}


def _tool(name, fn, description, required=(), **props):
    return {"name": name, "description": description, "inputSchema": {"type": "object", "properties": props, "required": list(required)}, "_app": fn}


ID = {"type": "string", "description": "run id, as returned by app_runs or as run_id by any tool"}
TOOLS = [
    _tool("app_runs", app_runs, "List runs, newest first: the ones people started in the PHLASMA window and the ones agents made.",
          limit={"type": "integer", "description": "how many (default 20)"}, status={"type": "string", "enum": ["queued", "running", "verified", "failed", "refused", "error", "cancelled", "done"]}),
    _tool("app_view", app_view, "Read one run as the window shows it: inputs, parts, dimensions, checks with margins, failure, files.", ["id"],
          id=ID, full={"type": "boolean", "description": "keep long number lists whole (default false)"}),
    _tool("app_edit", edit, "Start a follow-up run from an existing one with some inputs changed, as when a person edits a dimension in the window. Returns the same result as the verb's own tool.", ["id", "set"],
          id=ID, set={"type": "object", "description": "inputs to change, {key: value}; null puts an input back to its default"}, request={"type": "string", "description": "why, in words (default: the first run's request)"}),
    _tool("app_open", app_open, "Open the PHLASMA window for the person, starting it if needed, and return its address.", id={**ID, "description": "run to show (optional)"},
          show={"type": "boolean", "description": "false: only return the address (default true)"})]
