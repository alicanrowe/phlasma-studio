#!/usr/bin/env python3
"""Register any job in the Organon hub from the machine it runs on, so it shows on the hub page and the tower screen.

Standard library only. Talks to the local router (default http://127.0.0.1:8790) with the access code read from
ORGANON_CODE, or the file ORGANON_CODE_FILE / C:\\router\\data\\access_code / ~/.phlasma/router/access_code.
The code is never printed. If the hub cannot be reached, `wrap` still runs your command: a real job never waits on the hub.

  hubctl.py start    --title T --source S [--run-id R] [--detail D]      prints the task id
  hubctl.py update   ID --source S [--progress 0..1] [--detail D] [--status running|blocked]
  hubctl.py artifact ID --source S --name N (--path FILE | --url URL) [--run-id R]
  hubctl.py finish   ID --source S [--failed] [--error E] [--detail D]
  hubctl.py wrap     --title T --source S [--run-id R] -- COMMAND ARGS...
      runs COMMAND as a tracked task: heartbeat every 20 s, done/failed from its exit code. It understands lines the
      command prints:  ORGANON progress 0.4 text   and   ORGANON artifact C:\\path\\to\\file.png
Artifact files must sit under the router's served folders (hub.roots in its config, or a runner out_dir).
"""
import argparse, json, os, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path


def code():
    c = os.environ.get("ORGANON_CODE")
    if c:
        return c.strip()
    for p in (os.environ.get("ORGANON_CODE_FILE"), r"C:\router\data\access_code", str(Path.home() / ".phlasma" / "router" / "access_code")):
        if p and Path(p).is_file():
            raw = Path(p).read_text().strip()
            try:
                return json.loads(raw)
            except ValueError:
                return raw
    return ""


def call(path, body=None, url=None):
    base = (url or os.environ.get("ORGANON_URL") or "http://127.0.0.1:8790").rstrip("/")
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Router-Code": code(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"hub said {e.code}: {e.read(300).decode('utf-8', 'replace')}")
    except OSError as e:
        raise SystemExit(f"hub not reachable: {e}")


def start(a):
    t = call("/api/hub/task", {"title": a.title, "kind": "manual", "source": a.source, "run_id": a.run_id})
    call(f"/api/hub/task/{t['id']}/claim", {"source": a.source, "run_id": a.run_id})
    if a.detail:
        call(f"/api/hub/task/{t['id']}/update", {"source": a.source, "detail": a.detail})
    return t["id"]


def update(a, **extra):
    body = {"source": a.source}
    for k in ("progress", "detail", "status"):
        v = getattr(a, k, None)
        if v is not None:
            body[k] = v
    body.update(extra)
    return call(f"/api/hub/task/{a.id}/update", body)


def wrap(a):
    cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not cmd:
        raise SystemExit("wrap needs a command after --")
    try:
        tid = start(a)
    except SystemExit as e:
        print(f"[hubctl] not tracked: {e}", file=sys.stderr)
        tid = None
    quiet = threading.Event()

    def beat():
        while not quiet.wait(20):
            try:
                call(f"/api/hub/task/{tid}/update", {"source": a.source})
            except SystemExit:
                pass
    if tid:
        threading.Thread(target=beat, daemon=True).start()
    print(f"[hubctl] task {tid} run {a.run_id or tid}", flush=True)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    for line in p.stdout:
        sys.stdout.write(line); sys.stdout.flush()
        s = line.strip()
        if not tid:
            continue
        try:
            if s.startswith("ORGANON progress "):
                parts = s.split(" ", 3)
                call(f"/api/hub/task/{tid}/update", {"source": a.source, "progress": float(parts[2]), "detail": parts[3] if len(parts) > 3 else ""})
            elif s.startswith("ORGANON artifact "):
                path = s[len("ORGANON artifact "):].strip()
                call("/api/hub/artifact", {"task": tid, "source": a.source, "run_id": a.run_id or tid, "name": Path(path).name, "path": path})
        except (SystemExit, ValueError) as e:
            print(f"[hubctl] {e}", file=sys.stderr)
    rc = p.wait()
    quiet.set()
    if tid:
        try:
            call(f"/api/hub/task/{tid}/update", {"source": a.source, "status": "done" if rc == 0 else "failed",
                                                 "error": f"exit {rc}" if rc else None, "detail": "finished" if rc == 0 else f"exit {rc}"})
        except SystemExit as e:
            print(f"[hubctl] could not close the task: {e}", file=sys.stderr)
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("--title", required=True)
    for n in ("start", "update", "artifact", "finish", "wrap"):
        p = s if n == "start" else sub.add_parser(n) if n != "start" else s
        if n != "start":
            if n in ("update", "artifact", "finish"):
                p.add_argument("id")
            if n == "wrap":
                p.add_argument("--title", required=True)
        p.add_argument("--source", required=True)
        p.add_argument("--run-id", dest="run_id", default=None)
        p.add_argument("--detail", default=None)
        if n == "update":
            p.add_argument("--progress", type=float); p.add_argument("--status")
        if n == "artifact":
            p.add_argument("--name", required=True); p.add_argument("--path"); p.add_argument("--url")
        if n == "finish":
            p.add_argument("--failed", action="store_true"); p.add_argument("--error")
        if n == "wrap":
            p.add_argument("command", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    if a.cmd == "start":
        print(start(a))
    elif a.cmd == "update":
        update(a)
    elif a.cmd == "artifact":
        r = call("/api/hub/artifact", {"task": a.id, "source": a.source, "run_id": a.run_id, "name": a.name, "path": a.path, "url": a.url})
        print(r["id"])
    elif a.cmd == "finish":
        call(f"/api/hub/task/{a.id}/update", {"source": a.source, "status": "failed" if a.failed else "done", "error": a.error, "detail": a.detail})
    elif a.cmd == "wrap":
        return wrap(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
