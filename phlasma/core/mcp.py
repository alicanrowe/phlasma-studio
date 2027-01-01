"""`phlasma mcp`: a dependency-free MCP server over stdio (JSON-RPC 2.0), one tool per module verb.

Tool name: <module>_<verb>. Input: {"job": <object or path>, "out": <dir, optional>, "opts": {...}}.
Result: the run.json of the run (status, checks, metrics, outputs) as JSON text.
"""
import json
import sys
import tempfile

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
                    "out": {"type": "string", "description": "run folder (default: a new temp folder)"},
                    "opts": {"type": "object", "description": "option overrides, same as --set"}},
                    "required": []},
                "_fn": fn, "_m": m, "_v": name})
    return out


def serve():
    tools = _tools()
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
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n")
            sys.stdout.flush()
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
                a = p.get("arguments") or {}
                out = a.get("out") or tempfile.mkdtemp(prefix=f"phlasma_{t['name']}_")
                run = run_verb(t["_m"], t["_v"], t["_fn"], a.get("job") or {}, out, echo=False, **(a.get("opts") or {}))
                run["out"] = out
                res = {"content": [{"type": "text", "text": json.dumps({**_summary(run), "run": run}, default=str)}],
                       "isError": run.get("status") not in ("ok", "not_fully_checked")}
        elif rid is None:  # notification
            continue
        else:
            err = {"code": -32601, "message": f"no method {meth}"}
        msg = {"jsonrpc": "2.0", "id": rid}
        msg.update({"error": err} if err else {"result": res})
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    serve()
