"""`phlasma mcp`: a dependency-free MCP server over stdio (JSON-RPC 2.0), one tool per module verb.

Tool name: <module>_<verb>. Input: {"job": <object or path>, "out": <dir, optional>, "opts": {...}}.
Result: the run.json of the run (status, checks, metrics, outputs) as JSON text.
Without "out" the run goes to the window's run store (phlasma/app/runs.py), so a person with PHLASMA open sees it live; its id is `run_id`.
The app_* tools (phlasma/app/agent.py) list those runs, read one, change one and open the window.
"""
import json
import os
import sys

from ..app import agent
from .cli import MODULES, verbs
from .jobs import run_verb

PROTO = "2024-11-05"


def _job_schema(fn):
    """the verb's own JSON Schema when it ships one (so an LLM sees the typed job), else a free object or a path"""
    sc = getattr(fn, "SCHEMA", None)
    if sc:
        return {"description": "job object (typed by this verb's schema) or a path to a job .json", "oneOf": [sc, {"type": "string"}]}
    return {"description": "job object, or path to a job .json; read this tool's description for its keys", "type": ["object", "string"]}


def _doc(fn, name):
    d = (fn.__doc__ or name).strip()
    return d if len(d) <= 1500 else d[:1500] + " ..."


def _summary(run):
    """what an LLM needs first: status, which checks failed, key metrics, where the files and any evidence record are"""
    outs = run.get("outputs") or {}
    ev = [v for k, v in outs.items() if "evidence" in k or "record" in k]
    return {"status": run.get("status"), "failed_checks": run.get("failed_checks", []), "error": run.get("error"),
            **({"not_checked": run["not_checked"]} if run.get("not_checked") else {}),
            "metrics": run.get("metrics", {}), "outputs": outs, "evidence_record": ev[0] if ev else None,
            "run_folder": run.get("out"), "seconds": run.get("seconds")}


def _tools():
    out = []
    for m in MODULES:
        try:
            V = verbs(m)
        except Exception:
            continue
        for name, fn in V.items():
            out.append({
                "name": f"{m}_{name}",
                "description": _doc(fn, f"{m} {name}"),
                "inputSchema": {"type": "object", "properties": {
                    "job": _job_schema(fn),
                    "out": {"type": "string", "description": "run folder (default: a new run in the PHLASMA window's run store)"},
                    "opts": {"type": "object", "description": "option overrides, same as --set"}},
                    "required": []},
                "_fn": fn, "_m": m, "_v": name})
    return out


def _call(t, a):
    """-> (result object, is it an error)"""
    if t.get("_app") and t["name"] != "app_edit":
        return t["_app"](a), False
    job, opts, meta, m, v, fn = a.get("job") or {}, a.get("opts") or {}, {}, t.get("_m"), t.get("_v"), t.get("_fn")
    if t.get("_app"):
        m, v, job, opts, meta = t["_app"](a)
        fn = verbs(m)[v]
    rid, out = None, a.get("out") if not t.get("_app") else None
    if out:
        run = run_verb(m, v, fn, job, out, echo=False, **opts)
    else:
        run, out, rid = agent.run(m, v, fn, job, opts, **meta)
    run["out"] = out
    return {**_summary(run), **({"run_id": rid} if rid else {}), "run": run}, run.get("status") not in ("ok", "not_fully_checked")


def _own_stdout():
    """keep the real stdout for the protocol and send everything else that prints (a verb, a C library) to stderr"""
    try:
        wire = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        return wire
    except (OSError, ValueError, AttributeError):  # not a real file (a test's buffer)
        return sys.stdout


def serve():
    wire = _own_stdout()
    tools = _tools() + [dict(t) for t in agent.TOOLS]
    tools.append({"name": "phlasma_help", "description": "list every phlasma tool with its one-line purpose; start here, then call the tool you need. "
                  "Every tool takes a job and returns status, failed checks, metrics, output files and (where the verb makes one) an evidence record.",
                  "inputSchema": {"type": "object", "properties": {}, "required": []}, "_help": True})
    by = {t["name"]: t for t in tools}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            wire.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
            wire.flush()
            continue
        if not isinstance(req, dict):
            continue
        rid, meth, p = req.get("id"), req.get("method"), req.get("params") or {}
        res, err = None, None
        if meth == "ping":
            res = {}
        elif meth == "initialize":
            res = {"protocolVersion": p.get("protocolVersion") or PROTO, "capabilities": {"tools": {}},
                   "serverInfo": {"name": "phlasma", "version": "0.1.0"}}
        elif meth == "tools/list":
            res = {"tools": [{k: v for k, v in t.items() if not k.startswith("_")} for t in tools]}
        elif meth == "tools/call":
            t = by.get(p.get("name"))
            if not t:
                err = {"code": -32602, "message": f"unknown tool {p.get('name')}"}
            elif t.get("_help"):
                lines = [f"{x['name']}: {x['description'].splitlines()[0]}" for x in tools if not x.get("_help")]
                res = {"content": [{"type": "text", "text": "\n".join(lines)}], "isError": False}
            else:
                try:
                    d, bad = _call(t, p.get("arguments") or {})
                except Exception as e:  # noqa: BLE001 - a bad path or a full disk is an answer, not the end of the server
                    d, bad = {"status": "error", "error": str(e) or repr(e)}, True
                res = {"content": [{"type": "text", "text": json.dumps(d, default=str)}], "isError": bad}
        elif rid is None:  # notification
            continue
        else:
            err = {"code": -32601, "message": f"no method {meth}"}
        msg = {"jsonrpc": "2.0", "id": rid}
        msg.update({"error": err} if err else {"result": res})
        wire.write(json.dumps(msg) + "\n")
        wire.flush()
    agent.finish()


if __name__ == "__main__":
    serve()
