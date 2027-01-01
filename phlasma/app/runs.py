"""Runs on disk and the workers that make them.

<home>/runs/<id>/app.json   what was asked: module, verb, job, request text, parent run, who started it ("app" or "agent")
<home>/runs/<id>/out/       an ordinary PHLASMA run folder (run.json, log.jsonl, outputs)
<home>/runs/<id>/view/      view.json plus the meshes the window draws (made by view.py from the run folder)

One worker process per run, so a stop is a kill and a crash cannot take the window down. A spare worker is kept warm (CAD kernel already
imported), which takes the import time off every edit."""
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time

LIVE = ("queued", "running")


def home():
    return os.path.abspath(os.environ.get("PHLASMA_APP_HOME") or os.path.join(os.path.expanduser("~"), ".phlasma", "app-data"))


def runs_dir():
    d = os.path.join(home(), "runs")
    os.makedirs(d, exist_ok=True)
    return d


def _write(path, obj):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, default=str)
    os.replace(tmp, path)


def _read(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def new_run(module, verb, job, **meta):
    """make the folder and app.json; -> (id, run folder root)"""
    rid = time.strftime("%y%m%d-%H%M%S-") + secrets.token_hex(3)
    root = os.path.join(runs_dir(), rid)
    os.makedirs(os.path.join(root, "out"))
    _write(os.path.join(root, "app.json"), {"id": rid, "module": module, "verb": verb, "job": {k: v for k, v in job.items() if not k.startswith("_")},
                                             "created": time.time(), "origin": "app", "state": "queued", **meta})
    return rid, root


def root_of(rid):
    if not re.fullmatch(r"[0-9]{6}-[0-9]{6}-[0-9a-f]{6}", rid or ""):
        return None
    p = os.path.join(runs_dir(), rid)
    return p if os.path.isfile(os.path.join(p, "app.json")) else None


def info(rid):
    root = root_of(rid)
    if not root:
        return None
    a = _read(os.path.join(root, "app.json"), {})
    v = _read(os.path.join(root, "view", "view.json"))
    status = v["status"] if v else a.get("state", "queued")
    return {"id": rid, "module": a.get("module"), "verb": a.get("verb"), "title": (v or {}).get("title") or a.get("title") or a.get("verb"), "request": a.get("request"),
            "origin": a.get("origin"), "created": a.get("created"), "parent": a.get("parent"), "status": status, "seconds": (v or {}).get("seconds"), "headline": (v or {}).get("headline", "")}


def listing(limit=200):
    """newest first; runs the fix search made stay out until someone takes the fix"""
    out = []
    for d in sorted((d for d in os.listdir(runs_dir()) if root_of(d)), reverse=True):
        i = info(d)
        if i and i["origin"] != "fix":
            out.append(i)
            if len(out) == limit:
                break
    return out


def set_state(root, **kw):
    p = os.path.join(root, "app.json")
    _write(p, {**_read(p, {}), **kw})


class Pool:
    """at most `workers` runs at once, the rest wait in order; cancel kills the process"""

    def __init__(self, workers=None):
        self.n = workers or max(1, min(4, (os.cpu_count() or 2) // 2))
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.queue, self.live, self.spare, self.stopped = [], {}, None, False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _spawn(self):
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)}
        cmd = [sys.executable, "app-worker"] if getattr(sys, "frozen", False) else [sys.executable, "-m", "phlasma.app.worker"]
        return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, env=env)

    def submit(self, rid):
        with self.lock:
            self.queue.append(rid)
        self.wake.set()

    def cancel(self, rid):
        with self.lock:
            if rid in self.queue:
                self.queue.remove(rid)
            elif rid in self.live:
                self.live[rid].kill()
            else:
                return False
        set_state(root_of(rid), state="cancelled")
        return True

    def _loop(self):
        while not self.stopped:
            with self.lock:
                for rid, p in list(self.live.items()):
                    if p.poll() is not None:
                        del self.live[rid]
                        root = root_of(rid)
                        a = _read(os.path.join(root, "app.json"), {}) if root else {}
                        self._left(root)
                        if a.get("state") in LIVE:
                            set_state(root, state="error", error="The worker stopped before it finished.")
                busy = sum(_read(os.path.join(root_of(r) or "", "app.json"), {}).get("state") in LIVE for r in self.live)      # one that is only finishing its simulations does not hold up the next run
                while self.queue and busy < self.n and len(self.live) < self.n + 1:
                    busy += 1
                    rid = self.queue.pop(0)
                    p = self.spare if self.spare and self.spare.poll() is None else self._spawn()
                    self.spare = None
                    try:
                        set_state(root_of(rid), state="running", started=time.time())
                        p.stdin.write(root_of(rid) + "\n")
                        p.stdin.close()
                        self.live[rid] = p
                    except OSError:
                        self.queue.insert(0, rid)
                if self.spare is None or self.spare.poll() is not None:
                    self.spare = self._spawn()
            self.wake.wait(0.1 if self.live else 1.0)
            self.wake.clear()

    def _left(self, root):
        """the worker of `root` is gone: a simulation it was still solving will not land"""
        from . import sims
        path = os.path.join(root or "", "view", "view.json")
        v = _read(path)
        if sims.live(v):
            _write(path, sims.settle(v, gone=True))

    def close(self):
        self.stopped = True
        self.wake.set()
        self.thread.join(2)
        for p in [*self.live.values(), *([self.spare] if self.spare else [])]:
            p.kill()
            p.wait()
