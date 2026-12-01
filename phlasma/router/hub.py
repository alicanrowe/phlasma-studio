"""The shared project record and structured jobs ("Organon hub").

One SQLite file (the router's history.db) holds what every worker, Claude, ChatGPT, local Qwen or a command-line job,
loads before it starts and writes back to: goals and decisions (notes), tasks with an owner and live status,
artifacts with the source and run id that produced them, and an event log per task. Every write names its `source`.

Server-run tasks (kind "llm" and "exec") are executed here, on the host, by a small dispatcher. Manual tasks are
claimed and updated by an outside worker through the API; only the owner may update them. Nothing here spends money:
llm tasks may only use backends billed `free` or `plan`, and plan command-line tools run with API-key variables removed.
"""
import hashlib, json, os, re, secrets, shutil, signal, subprocess, tempfile, threading, time
from pathlib import Path

from . import backends as B
from . import policy as P

SCHEMA = """
create table if not exists note (id integer primary key, kind text not null, text text not null, source text not null,
  run_id text, ts real, status text default 'active', task text);
create table if not exists task (id text primary key, title text not null, kind text not null, spec text, owner text,
  status text not null, progress real, detail text, attempt integer default 1, retry_of text, source text, run_id text,
  created real, updated real, started real, finished real, result text, error text, cancel integer default 0, pid integer);
create index if not exists task_status on task(status, created);
create table if not exists artifact (id integer primary key, task text, name text, kind text, path text, url text,
  sha256 text, bytes integer, source text, run_id text, ts real);
create table if not exists tevent (id integer primary key, task text, ts real, level text, msg text);
create index if not exists tevent_task on tevent(task, id);
"""
NOTE_KINDS = ("goal", "decision", "rule", "fact", "note")
TERMINAL = ("done", "failed", "cancelled")
OPEN = ("queued", "running", "interrupted", "blocked")
SERVER_KINDS = ("llm", "exec")
PROGRESS_RE = re.compile(r"^ORGANON progress ([0-9.]+)(?: (.*))?$")
ARTIFACT_RE = re.compile(r"^ORGANON artifact (.+)$")


class HubError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def _rel(path, base):
    try:
        return Path(path).resolve().relative_to(Path(base).resolve()).as_posix()
    except ValueError:
        return Path(path).name


def _clean(v, limit=4000):
    return " ".join(str(v).split())[:limit] if v is not None else ""


class Hub:
    def __init__(self, app, start=True):
        self.app, self.store, self.conf = app, app.store, app.conf
        self.started = time.time()
        self.store._x("select 1")
        with self.store.lock:
            self.store.db.executescript(SCHEMA)
            self.store.db.commit()
        self.files = self.conf.dir / "tasks"
        self.files.mkdir(exist_ok=True)
        self.seen = {}                      # worker name -> last time it wrote
        self.live = {}                      # task id -> {"cancel": Event, "proc": Popen|None}
        self.lock = threading.RLock()
        # After a restart nothing server-run is running any more. Partial output stays; a retry starts a new attempt.
        self.store._x("update task set status='interrupted', detail='the router restarted while this ran', pid=null "
                      "where status='running' and kind in ('llm','exec')")
        self.stop = threading.Event()
        if start:
            threading.Thread(target=self._dispatch, daemon=True, name="hub-dispatch").start()

    # ---- helpers -----------------------------------------------------------------------------------------------
    def _src(self, body):
        src = _clean(body.get("source"), 80)
        if not src:
            raise HubError("source is required: say who is writing (e.g. claude:thread-name, chatgpt, qwen)")
        self.seen[src] = time.time()
        return src, _clean(body.get("run_id"), 80) or None

    def _task(self, tid):
        rows = self.store._q("select * from task where id=?", (tid,))
        if not rows:
            raise HubError(f"no task {tid}", 404)
        return self._shape(rows[0])

    def _shape(self, r):
        r["spec"] = json.loads(r["spec"]) if r.get("spec") else {}
        r["result"] = json.loads(r["result"]) if r.get("result") else None
        r["stale"] = bool(r["status"] == "running" and r["kind"] == "manual"
                          and time.time() - (r["updated"] or 0) > self.conf.load()["hub"]["stale_s"])
        r["cancel"] = bool(r["cancel"])
        return r

    def event(self, tid, msg, level="info"):
        self.store._x("insert into tevent(task, ts, level, msg) values (?,?,?,?)", (tid, time.time(), level, _clean(msg, 500)))

    def _set(self, tid, **f):
        f["updated"] = time.time()
        if "result" in f and not isinstance(f["result"], str):
            f["result"] = json.dumps(f["result"], default=str)
        self.store._x(f"update task set {','.join(k + '=?' for k in f)} where id=?", list(f.values()) + [tid])

    # ---- notes: goals, decisions ---------------------------------------------------------------------------------
    def add_note(self, body):
        src, run = self._src(body)
        kind, text = body.get("kind", "note"), _clean(body.get("text"), 4000)
        if kind not in NOTE_KINDS or not text:
            raise HubError(f"kind must be one of {NOTE_KINDS} and text is required")
        nid = self.store._x("insert into note(kind,text,source,run_id,ts,task) values (?,?,?,?,?,?)",
                            (kind, text, src, run, time.time(), body.get("task"))).lastrowid
        if body.get("supersedes"):
            self.store._x("update note set status='superseded' where id=?", (int(body["supersedes"]),))
        return self.store._q("select * from note where id=?", (nid,))[0]

    def retire_note(self, body):
        self._src(body)
        self.store._x("update note set status='retired' where id=?", (int(body["id"]),))
        return {"ok": True}

    # ---- tasks ---------------------------------------------------------------------------------------------------
    def create_task(self, body):
        src, run = self._src(body)
        title = _clean(body.get("title"), 200)
        kind = body.get("kind", "manual")
        if not title:
            raise HubError("title is required")
        if kind not in ("manual",) + SERVER_KINDS:
            raise HubError("kind must be manual, llm or exec")
        spec = body.get("spec") or {}
        cfg = self.conf.load()
        if kind == "llm":
            self._check_llm(cfg, spec)
        if kind == "exec":
            self._check_exec(cfg, spec)
        tid = "H-" + secrets.token_hex(3)
        now = time.time()
        owner = f"organon:{spec.get('backend') or spec.get('runner')}" if kind in SERVER_KINDS else (body.get("owner") or None)
        self.store._x("insert into task(id,title,kind,spec,owner,status,attempt,retry_of,source,run_id,created,updated) values (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (tid, title, kind, json.dumps(spec), owner, "queued", body.get("attempt", 1), body.get("retry_of"), src, run, now, now))
        self.event(tid, f"created by {src}" + (f" (run {run})" if run else ""))
        return self._task(tid)

    def claim(self, tid, body):
        src, run = self._src(body)
        with self.lock:
            t = self._task(tid)
            if t["kind"] != "manual":
                raise HubError("server-run tasks are owned by Organon", 409)
            taken = t["owner"] and t["owner"] != src and t["status"] in ("running", "blocked") and not t["stale"]
            if t["status"] in TERMINAL or taken:
                raise HubError(f"task is {t['status']} and owned by {t['owner']}; it cannot be claimed", 409)
            self._set(tid, owner=src, status="running", started=t["started"] or time.time(), run_id=run or t["run_id"], error=None)
            self.event(tid, f"claimed by {src}" + (" (took over a stale claim)" if t["owner"] not in (None, src) else ""))
        return self._task(tid)

    def update(self, tid, body):
        """Owner-only changes to a manual task: progress, detail, status (running, blocked, done, failed)."""
        src, run = self._src(body)
        with self.lock:
            t = self._task(tid)
            if t["kind"] != "manual":
                raise HubError("server-run tasks are changed by Organon; use cancel or retry", 409)
            if t["owner"] != src:
                raise HubError(f"task is owned by {t['owner'] or 'nobody (claim it first)'}; {src} cannot change it", 403)
            if t["status"] in TERMINAL:
                raise HubError(f"task already {t['status']}", 409)
            f = {}
            if "progress" in body:
                f["progress"] = max(0.0, min(1.0, float(body["progress"])))
            if "detail" in body:
                f["detail"] = _clean(body["detail"], 500)
            st = body.get("status")
            if st:
                if st not in ("running", "blocked", "done", "failed"):
                    raise HubError("status must be running, blocked, done or failed")
                f["status"] = st
                if st in TERMINAL:
                    f["finished"] = time.time()
                    if st == "done":
                        f["progress"] = 1.0
                if st == "failed":
                    f["error"] = _clean(body.get("error") or body.get("detail"), 500)
            if "result" in body:
                f["result"] = body["result"]
            if run:
                f["run_id"] = run
            self._set(tid, **f)
            if f.get("detail") or st:
                self.event(tid, f"{src}: {st or 'update'} {f.get('detail', '')}".strip())
        return self._task(tid)

    def cancel(self, tid, body):
        src, _ = self._src(body)
        with self.lock:
            t = self._task(tid)
            if t["status"] in TERMINAL:
                return t
            self._set(tid, cancel=1)
            live = self.live.get(tid)
            if live:
                live["cancel"].set()
                self._kill(live)
            elif t["status"] in ("queued", "interrupted", "blocked") or t["kind"] == "manual":
                # not running here: manual tasks are marked cancelled and their worker sees it on its next update
                self._set(tid, status="cancelled", finished=time.time(), detail=f"cancelled by {src}")
            self.event(tid, f"cancel requested by {src}", "warn")
        return self._task(tid)

    def retry(self, tid, body):
        src, run = self._src(body)
        t = self._task(tid)
        if t["status"] not in ("failed", "cancelled", "interrupted"):
            raise HubError(f"only failed, cancelled or interrupted tasks can be retried (this one is {t['status']})", 409)
        new = self.create_task({"source": src, "run_id": run, "title": t["title"], "kind": t["kind"], "spec": t["spec"],
                                "attempt": t["attempt"] + 1, "retry_of": tid})
        if t["status"] == "interrupted":
            self._set(tid, status="failed", error="superseded by retry " + new["id"], finished=time.time())
        self.event(tid, f"retried as {new['id']} by {src}")
        return new

    def events(self, tid, after=0):
        return self.store._q("select * from tevent where task=? and id>? order by id", (tid, int(after)))

    def tasks(self, status=None, limit=100):
        rows = self.store._q("select * from task " + ("where status=? " if status else "") + "order by created desc limit ?",
                             ([status] if status else []) + [limit])
        return [self._shape(r) for r in rows]

    # ---- artifacts -----------------------------------------------------------------------------------------------
    def add_artifact(self, body, task=None, source=None, run_id=None):
        src, run = (source, run_id) if source else self._src(body)
        tid = task or body.get("task")
        name = _clean(body.get("name"), 200)
        path, url = body.get("path"), body.get("url")
        if not name or not (path or url):
            raise HubError("name and a path or url are required")
        sha, size = None, None
        if path:
            p = Path(path).resolve()
            if not self._allowed_path(p):
                raise HubError("path is outside the folders Organon may serve (a runner out_dir or the router data folder)", 403)
            if not p.is_file():
                raise HubError("file not found on the host", 404)
            size = p.stat().st_size
            if size <= 200_000_000:
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                sha = h.hexdigest()
            path = str(p)
        aid = self.store._x("insert into artifact(task,name,kind,path,url,sha256,bytes,source,run_id,ts) values (?,?,?,?,?,?,?,?,?,?)",
                            (tid, name, body.get("kind") or "file", path, url, sha, size, src, run, time.time())).lastrowid
        if tid:
            self.event(tid, f"artifact {name} registered by {src}")
        return self._artifact(aid)

    def _artifact(self, aid):
        rows = self.store._q("select * from artifact where id=?", (aid,))
        if not rows:
            raise HubError("no such artifact", 404)
        r = rows[0]
        r["link"] = f"/api/hub/artifact?id={aid}" if r["path"] else r["url"]
        return r

    def artifact_file(self, aid):
        r = self._artifact(int(aid))
        if not r["path"]:
            raise HubError("this artifact is a link, not a file", 400)
        p = Path(r["path"]).resolve()
        if not self._allowed_path(p) or not p.is_file():
            raise HubError("file no longer available", 404)
        return r, p

    def _roots(self):
        cfg = self.conf.load()
        roots = [self.files.resolve()] + [Path(p).resolve() for p in cfg["hub"].get("roots", [])]
        for r in cfg["hub"]["runners"].values():
            if r.get("out_dir"):
                roots.append(Path(r["out_dir"]).resolve())
        return roots

    def _allowed_path(self, p):
        return any(p == r or r in p.parents for r in self._roots())

    # ---- the shared brief ----------------------------------------------------------------------------------------
    def context(self, worker=None):
        cfg = self.conf.load()
        notes = self.store._q("select * from note where status='active' order by id")
        open_t = [t for t in self.tasks(limit=300) if t["status"] in OPEN]
        recent = [t for t in self.tasks(limit=40) if t["status"] in TERMINAL][:15]
        for t in open_t + recent:
            t.pop("spec", None)
        arts = self.store._q("select * from artifact order by id desc limit 20")
        for a in arts:
            a["link"] = f"/api/hub/artifact?id={a['id']}" if a["path"] else a["url"]
        now = time.time()
        return {"as_of": now, "for": worker,
                "goals": [n for n in notes if n["kind"] == "goal"],
                "decisions": [n for n in notes if n["kind"] == "decision"],
                "rules": [n for n in notes if n["kind"] == "rule"],
                "facts": [n for n in notes if n["kind"] in ("fact", "note")],
                "open_tasks": open_t, "recent_tasks": recent, "artifacts": arts,
                "workers": {w: int(now - t) for w, t in sorted(self.seen.items())},
                "how_to_write": "POST /api/hub/note, /api/hub/task, /api/hub/task/<id>/claim|update|cancel|retry, /api/hub/artifact "
                                "with header X-Router-Code. Every write needs a `source`; send `run_id` for anything you produced."}

    def brief(self, worker=None):
        c = self.context(worker)
        out = ["# Shared project record (Organon)", ""]
        for title, key in (("Goals", "goals"), ("Decisions", "decisions"), ("Rules", "rules"), ("Facts", "facts")):
            if c[key]:
                out += [f"## {title}"] + [f"- {n['text']}  _({n['source']}{', run ' + n['run_id'] if n['run_id'] else ''}, note {n['id']})_" for n in c[key]] + [""]
        out += ["## Open tasks"]
        out += [f"- {t['id']} [{t['status']}{' STALE' if t['stale'] else ''}] {t['title']} - owner {t['owner'] or 'unclaimed'}"
                + (f", {int(t['progress'] * 100)}%" if t["progress"] is not None else "") + (f": {t['detail']}" if t["detail"] else "")
                for t in c["open_tasks"]] or ["- none"]
        out += ["", "## Recent results"]
        out += [f"- {t['id']} [{t['status']}] {t['title']} - {t['owner']}" + (f": {t['error']}" if t["error"] else "") for t in c["recent_tasks"]] or ["- none"]
        if c["artifacts"]:
            out += ["", "## Artifacts"] + [f"- #{a['id']} {a['name']} ({a['source']}, run {a['run_id'] or '-'}) {a['link']}" for a in c["artifacts"]]
        return "\n".join(out) + "\n"

    # ---- validation of server-run jobs ---------------------------------------------------------------------------
    def _check_llm(self, cfg, spec):
        bid = spec.get("backend") or cfg["policy"]["default"]
        b = cfg["backends"].get(bid)
        if not b:
            raise HubError(f"unknown backend {bid!r}")
        spec["backend"] = bid
        if not _clean(spec.get("prompt")):
            raise HubError("spec.prompt is required")
        if (b.get("billing") or "metered") == "metered":
            raise HubError(f"{bid} is separately billed. Hub jobs only use free or plan backends; "
                           "paid calls go through the chat with its limits and approval", 403)

    def _check_exec(self, cfg, spec):
        rid = spec.get("runner")
        r = cfg["hub"]["runners"].get(rid)
        if not r:
            raise HubError(f"no runner named {rid!r}; configured runners: {sorted(cfg['hub']['runners']) or 'none'}")
        if not r.get("enabled"):
            raise HubError(f"runner {rid} is configured but switched off", 403)
        self._argv(r, spec.get("params") or {})

    def _argv(self, r, params):
        want = {m for a in r["argv"] for m in re.findall(r"\{(\w+)\}", a)}
        if set(params) - want or want - set(params):
            raise HubError(f"params must be exactly {sorted(want)}")
        for k, v in params.items():
            rx = r.get("params", {}).get(k)
            if not rx or not re.fullmatch(rx, str(v)):
                raise HubError(f"param {k} is not allowed (must fully match {rx!r})")
        return [re.sub(r"\{(\w+)\}", lambda m: str(params[m.group(1)]), a) for a in r["argv"]]

    # ---- dispatcher ----------------------------------------------------------------------------------------------
    def _lane(self, cfg, t):
        s = t["spec"]
        if t["kind"] == "exec":
            return "gpu" if cfg["hub"]["runners"].get(s.get("runner"), {}).get("gpu") else f"exec:{s.get('runner')}"
        b = cfg["backends"].get(s.get("backend"), {})
        return "tower" if b.get("local") else s.get("backend")

    def _dispatch(self):
        while not self.stop.wait(1.5):
            try:
                self.dispatch_once()
            except Exception as e:   # the dispatcher must outlive any one bad task
                print(f"hub dispatcher: {type(e).__name__}: {e}", flush=True)

    def dispatch_once(self):
        cfg = self.conf.load()
        queued = [self._shape(r) for r in self.store._q("select * from task where status='queued' and kind in ('llm','exec') order by created")]
        busy = {}
        for tid in list(self.live):
            try:
                busy[self._lane(cfg, self._task(tid))] = busy.get(self._lane(cfg, self._task(tid)), 0) + 1
            except HubError:
                pass
        for t in queued:
            lane = self._lane(cfg, t)
            if busy.get(lane, 0) >= cfg["hub"]["lanes"].get(lane, 1) or t["id"] in self.live:
                continue
            if t["cancel"]:
                self._set(t["id"], status="cancelled", finished=time.time())
                continue
            busy[lane] = busy.get(lane, 0) + 1
            live = {"cancel": threading.Event(), "proc": None}
            self.live[t["id"]] = live
            self._set(t["id"], status="running", started=time.time(), detail="starting")
            threading.Thread(target=self._run, args=(t, live), daemon=True, name="hub-" + t["id"]).start()

    def _run(self, t, live):
        tid = t["id"]
        try:
            (self._run_exec if t["kind"] == "exec" else self._run_llm)(t, live)
        except HubError as e:
            self._finish(tid, "failed", error=str(e))
        except Exception as e:
            self._finish(tid, "failed", error=f"{type(e).__name__}: {e}")
        finally:
            self.live.pop(tid, None)

    def _finish(self, tid, status, **f):
        cancelled = self.store._q("select cancel from task where id=?", (tid,))[0]["cancel"]
        if cancelled and status != "done":
            status = "cancelled"
        self._set(tid, status=status, finished=time.time(), pid=None, **f)
        self.event(tid, f"{status}" + (f": {f['error']}" if f.get("error") else ""), "info" if status == "done" else "warn")

    def _kill(self, live):
        p = live.get("proc")
        if p and p.poll() is None:       # only the process this job started, by its own handle
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, timeout=15)
                else:
                    os.killpg(p.pid, signal.SIGTERM)
            except Exception:
                p.terminate()

    # llm tasks: Qwen on the tower, or a plan CLI (Claude Code, Codex) with the login kept inside that client
    def _run_llm(self, t, live):
        cfg, tid = self.conf.load(), t["id"]
        spec = t["spec"]
        bid = spec["backend"]
        b = cfg["backends"][bid]
        self._check_llm(cfg, spec)
        ok, why = B.ready(bid, b, self.conf.key(b.get("key")))
        if not ok:
            raise HubError(f"{b.get('label', bid)} is not ready: {why}")
        prompt = spec["prompt"]
        if spec.get("context", True):
            prompt = self.brief(f"organon:{bid}") + "\n---\nYour task " + tid + f" (run {tid}.{t['attempt']}):\n" + prompt
        msgs = [{"role": "user", "content": prompt}]
        out_file = self.files / f"{tid}.a{t['attempt']}.txt"
        t0, text = time.time(), []
        if b["kind"] == "command":
            answer, usage = self._cli(b, cfg, prompt, live, tid)
        else:
            usage, saved = None, 0
            for kind, val in B.STREAMS[b["kind"]](b, self.conf.key(b.get("key")), cfg.get("system", ""), msgs):
                if live["cancel"].is_set():
                    break
                if kind == "d":
                    text.append(val)
                    if time.time() - saved > 2:
                        out_file.write_text("".join(text), "utf-8")
                        self._set(tid, detail=f"{len(text)} chunks received")
                        saved = time.time()
                else:
                    usage = val
            answer = "".join(text)
            usage = usage or {"in": P.est_tokens(prompt), "out": P.est_tokens(answer), "model": b.get("model", bid), "estimated": True}
        out_file.write_text(answer, "utf-8")
        if live["cancel"].is_set():
            return self._finish(tid, "cancelled", detail="cancelled; partial output kept", error=None)
        art = self.add_artifact({"name": f"{tid} answer ({bid})", "kind": "text", "path": str(out_file)}, tid, f"organon:{bid}", f"{tid}.{t['attempt']}")
        self._set(tid, progress=1.0, detail="done", result={
            "backend": bid, "model": usage.get("model"), "tok_in": usage.get("in"), "tok_out": usage.get("out"),
            "estimated": bool(usage.get("estimated")), "list_cost_usd": usage.get("list_cost"), "billing": b.get("billing"),
            "ms": int((time.time() - t0) * 1000), "artifact": art["id"], "chars": len(answer), "preview": answer[:400]})
        self._finish(tid, "done")

    def _cli(self, b, cfg, prompt, live, tid):
        argv, stdin = B.command_call(b, prompt)
        with tempfile.TemporaryDirectory(prefix="router-cli-") as cwd:
            kw = {"preexec_fn": os.setsid} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 encoding="utf-8", errors="replace", cwd=cwd, env=B.command_env(b), **kw)
            live["proc"] = p
            self._set(tid, pid=p.pid, detail=f"{b['argv'][0]} running (pid {p.pid})")
            box = {}
            th = threading.Thread(target=lambda: box.update(r=p.communicate(stdin or "", timeout=None)), daemon=True)
            th.start()
            deadline = time.time() + b.get("timeout_s", 900)
            while th.is_alive():
                th.join(1)
                if live["cancel"].is_set():
                    self._kill(live)
                if time.time() > deadline:
                    self._kill(live)
                    raise HubError(f"{b['argv'][0]} timed out after {b.get('timeout_s', 900)} s")
            out, err = box.get("r", ("", ""))
        if live["cancel"].is_set():
            return "", {"in": 0, "out": 0, "model": b["argv"][0]}
        if p.returncode != 0:
            raise HubError(f"{b['argv'][0]} exit {p.returncode}: {(err or out).strip()[-300:]}", 502 if B._LIMIT.search((err or "") + out) else 400)
        return B.command_result(b, b["argv"][0], prompt, out, err)

    # exec tasks: an allow-listed command, with a GPU guard so it never lands on top of a render
    def _run_exec(self, t, live):
        cfg, tid = self.conf.load(), t["id"]
        spec = t["spec"]
        r = cfg["hub"]["runners"][spec["runner"]]
        argv = self._argv(r, spec.get("params") or {})
        if r.get("gpu"):
            self._wait_gpu(cfg["hub"]["gpu"], live, tid)
        out_dir = Path(r.get("out_dir") or self.files).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        log = self.files / f"{tid}.a{t['attempt']}.log"
        env = dict(os.environ, ORGANON_TASK=tid, ORGANON_RUN=f"{tid}.{t['attempt']}", ORGANON_OUT=str(out_dir))
        kw = {"preexec_fn": os.setsid} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        with open(log, "w", encoding="utf-8") as lf:
            p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 cwd=r.get("cwd") or str(out_dir), env=env, **kw)
            live["proc"] = p
            self._set(tid, pid=p.pid, detail=f"running (pid {p.pid})")
            deadline = time.time() + r.get("timeout_s", 3600)
            timer = threading.Timer(r.get("timeout_s", 3600), lambda: (live["cancel"].set(), self._kill(live)))
            timer.start()
            made = []
            try:
                for line in p.stdout:
                    lf.write(line); lf.flush()
                    line = line.rstrip()
                    m = PROGRESS_RE.match(line)
                    if m:
                        self._set(tid, progress=min(1.0, float(m.group(1))), detail=_clean(m.group(2), 300))
                        continue
                    m = ARTIFACT_RE.match(line)
                    if m:
                        made.append(m.group(1).strip())
                        continue
                    if line:
                        self._set(tid, detail=_clean(line, 300))
            finally:
                timer.cancel()
            rc = p.wait()
        ids = []
        for path in made:
            try:
                ids.append(self.add_artifact({"name": _rel(path, out_dir), "path": path}, tid, f"runner:{spec['runner']}", f"{tid}.{t['attempt']}")["id"])
            except HubError as e:
                self.event(tid, f"artifact {path} not registered: {e}", "warn")
        log_art = self.add_artifact({"name": f"{tid} log", "kind": "log", "path": str(log)}, tid, f"runner:{spec['runner']}", f"{tid}.{t['attempt']}")
        self._set(tid, result={"runner": spec["runner"], "exit": rc, "artifacts": ids, "log": log_art["id"]})
        if live["cancel"].is_set():
            return self._finish(tid, "cancelled", detail="cancelled or timed out")
        if rc != 0:
            raise HubError(f"{argv[0]} exit {rc}; see log artifact {log_art['id']}")
        self._set(tid, progress=1.0)
        self._finish(tid, "done")

    def _wait_gpu(self, g, live, tid):
        waited = 0
        while True:
            why = gpu_busy(g)
            if not why:
                return
            self._set(tid, detail=f"waiting: {why}")
            if live["cancel"].is_set():
                return
            if waited >= g.get("wait_max_s", 900):
                raise HubError(f"gave up after {waited} s: {why}")
            time.sleep(10)
            waited += 10

    # ---- health --------------------------------------------------------------------------------------------------
    def health(self):
        cfg = self.conf.load()
        now = time.time()
        backends = []
        for bid, b in cfg["backends"].items():
            ok, why = self.app._ready(cfg)(bid)
            st = self.store._q("select status, count(*) n, max(ts) last from msg where role='assistant' and backend=? and ts>? group by status",
                               (bid, now - 86400))
            ts = self.store._q("select status, count(*) n, max(finished) last, sum(case when json_extract(result,'$.tok_out') is null then 0 else json_extract(result,'$.tok_out') end) tok "
                               "from task where kind='llm' and json_extract(spec,'$.backend')=? and created>? group by status", (bid, now - 86400))
            err = self.store._q("select content m, ts from msg where role='assistant' and backend=? and status='error' order by id desc limit 1", (bid,))
            terr = self.store._q("select error m, finished ts from task where kind='llm' and json_extract(spec,'$.backend')=? and status='failed' order by created desc limit 1", (bid,))
            last_err = max(err + terr, key=lambda r: r["ts"] or 0, default=None)
            backends.append({"id": bid, "label": b.get("label", bid), "kind": b["kind"], "billing": b.get("billing"), "enabled": b.get("enabled") is not False,
                             "ready": ok, "why_not": why, "last24h": {"chat": {r["status"]: r["n"] for r in st}, "hub": {r["status"]: r["n"] for r in ts}},
                             "last_error": {"msg": (last_err["m"] or "")[:300], "age_s": int(now - last_err["ts"])} if last_err and last_err["ts"] else None})
        counts = {r["status"]: r["n"] for r in self.store._q("select status, count(*) n from task group by status")}
        stale = [t["id"] for t in self.tasks(status="running", limit=200) if t["stale"]]
        return {"ok": True, "pid": os.getpid(), "uptime_s": int(now - self.started), "data": str(self.conf.dir),
                "db_bytes": (self.conf.dir / "history.db").stat().st_size, "tasks": counts, "stale_tasks": stale,
                "running_here": sorted(self.live), "backends": backends, "ollama": ollama_status(cfg), "gpu": gpu_status(), "gpu_apps": gpu_apps(),
                "runners": {k: {"enabled": bool(v.get("enabled")), "gpu": bool(v.get("gpu"))} for k, v in cfg["hub"]["runners"].items()},
                "spend": self.app._spend(cfg), "workers_seen_s_ago": {w: int(now - t) for w, t in self.seen.items()}}


# ---- machine probes: each returns plain data and never raises ----------------------------------------------------
def _run(argv, timeout=6):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return None


def gpu_status():
    out = _run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"])
    if not out:
        return None
    try:
        n, u, mu, mt = [x.strip() for x in out.strip().splitlines()[0].split(",")]
        return {"name": n, "util_pct": int(u), "vram_used_mib": int(mu), "vram_total_mib": int(mt), "vram_free_mib": int(mt) - int(mu)}
    except ValueError:
        return None


def gpu_apps():
    """Processes holding GPU memory, if the driver reports them (Windows often hides names). Reads only."""
    out = _run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"])
    apps = []
    for line in (out or "").strip().splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) == 3:
            apps.append({"pid": parts[0], "name": os.path.basename(parts[1]) if parts[1] and "N/A" not in parts[1] else "", "mib": parts[2] if parts[2].isdigit() else None})
    return apps


def process_names():
    out = _run(["tasklist", "/FO", "CSV", "/NH"] if os.name == "nt" else ["ps", "-A", "-o", "comm="], 10)
    if not out:
        return set()
    return {(l.split('","')[0].strip('"') if os.name == "nt" else os.path.basename(l.strip())).lower() for l in out.splitlines() if l.strip()}


def gpu_busy(g, gpu=gpu_status, procs=process_names):
    """Why a GPU job must wait right now, or None. Reads only; it never touches another process."""
    names = procs()
    for p in g.get("block_processes", []):
        if p.lower() in names:
            return f"{p} is running"
    s = gpu()
    if s is None:
        return None
    if s["util_pct"] > g.get("util_max", 40):
        return f"GPU {s['util_pct']}% busy"
    if s["vram_free_mib"] < g.get("vram_free_min_mib", 0):
        return f"only {s['vram_free_mib']} MiB VRAM free"
    return None


def ollama_status(cfg):
    """Loaded models and VRAM from the tower's Ollama, if a local openai backend points at one."""
    for bid, b in cfg["backends"].items():
        if b.get("kind") == "openai" and b.get("local") and b.get("base_url"):
            root = b["base_url"].rstrip("/").removesuffix("/v1")
            t0 = time.time()
            try:
                import urllib.request
                data = json.load(urllib.request.urlopen(root + "/api/ps", timeout=2))
                return {"backend": bid, "up": True, "ms": int((time.time() - t0) * 1000),
                        "loaded": [{"model": m.get("name"), "vram_mib": int((m.get("size_vram") or 0) / 1048576)} for m in data.get("models", [])]}
            except Exception as e:
                return {"backend": bid, "up": False, "why": f"{type(e).__name__}"}
    return None
