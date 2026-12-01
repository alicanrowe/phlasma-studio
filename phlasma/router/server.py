"""The router's web server: serves the phone app and a small JSON API. Standard library only.

A prompt becomes a job that runs in its own thread on this machine. The phone or laptop only watches it: if the
client disconnects, the job finishes anyway, its text is saved as it arrives, and the client can re-attach."""
import argparse, datetime, getpass, hmac, json, mimetypes, secrets, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import backends as B
from . import policy as P
from .config import Config
from .store import Store
from .hub import Hub, HubError

STATIC = Path(__file__).parent / "static"
MAX_BODY = 2_000_000
mimetypes.add_type("application/manifest+json", ".webmanifest")


def billing(b):
    return b.get("billing") or ("free" if b.get("price") == [0, 0] else "metered")


class Job:
    """One prompt being answered. Events are kept so a client can attach late or re-attach after a drop."""
    def __init__(self, conv, mid):
        self.id, self.conv, self.mid = secrets.token_hex(6), conv, mid
        self.events, self.done, self.cond = [], False, threading.Condition()
        self.cancelled = False

    def emit(self, ev):
        with self.cond:
            self.events.append(ev)
            if ev["t"] in ("done", "err"):
                self.done = True
            self.cond.notify_all()

    def follow(self, start=0):
        i = start
        while True:
            with self.cond:
                while i >= len(self.events) and not self.done:
                    self.cond.wait(15)
                    if i >= len(self.events) and not self.done:
                        yield {"t": "ping"}
                batch = self.events[i:]
                finished = self.done
            for ev in batch:
                yield ev
            i += len(batch)
            if finished and i >= len(self.events):
                return


class App:
    def __init__(self, data=None, start_hub=True):
        self.conf = Config(data)
        self.store = Store(self.conf.dir / "history.db")
        self.store.interrupt_running()
        self.code = self.conf.access_code()
        self.jobs = {}
        self.hub = Hub(self, start=start_hub)

    # ---- state -------------------------------------------------------------------------------------------------
    def _ready(self, cfg):
        def ready(bid, need=0):
            b = cfg["backends"].get(bid)
            if not b:
                return False, "unknown backend"
            if billing(b) == "metered" and not cfg["spend"].get("paid_enabled"):
                return False, "paid calls are off"
            return B.ready(bid, b, self.conf.key(b.get("key")), need)
        return ready

    def _spend(self, cfg):
        now = datetime.datetime.now()
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return {"today": self.store.spent_since(day.timestamp()), "month": self.store.spent_since(day.replace(day=1).timestamp()),
                **{k: cfg["spend"][k] for k in ("paid_enabled", "daily_usd", "monthly_usd", "confirm_over_usd")}}

    def _gate(self, cfg, bid, tokens_in):
        """Money check before a separately billed call. -> None to proceed, or an err / confirm event."""
        b = cfg["backends"][bid]
        if billing(b) != "metered":
            return None
        sp = self._spend(cfg)
        worst = P.cost(b["price"], tokens_in, b.get("max_tokens", 8000))
        name = b.get("label", bid)
        if sp["today"] + worst > sp["daily_usd"]:
            return {"t": "err", "msg": f"Daily limit: ${sp['today']:.2f} spent of ${sp['daily_usd']:.2f}, and {name} could cost up to ${worst:.2f}. Raise the limit in Settings or pick a free model."}
        if sp["month"] + worst > sp["monthly_usd"]:
            return {"t": "err", "msg": f"Monthly limit: ${sp['month']:.2f} spent of ${sp['monthly_usd']:.2f}. Raise the limit in Settings or pick a free model."}
        plan = cfg["spend"].get("plan_first", {}).get(b.get("key"))
        if plan and self._ready(cfg)(plan)[0]:        # the subscription can take this: paying needs a yes every time
            return {"t": "confirm", "backend": bid, "worst": worst, "plan": plan}
        if worst > sp["confirm_over_usd"]:
            return {"t": "confirm", "backend": bid, "worst": worst}
        return None

    def state(self):
        cfg = self.conf.load()
        ready = self._ready(cfg)
        items = []
        for bid, b in cfg["backends"].items():
            ok, why = ready(bid)
            tier = next((t for t in P.TIERS if bid in cfg["tiers"].get(t, [])), None)
            items.append({"id": bid, "label": b.get("label", bid), "kind": b["kind"], "model": b.get("model", ""), "ready": ok,
                          "why": why, "tier": tier, "price": b.get("price"), "billing": billing(b), "local": bool(b.get("local"))})
        names = sorted({b["key"] for b in cfg["backends"].values() if b.get("key")})
        return {"backends": items, "tiers": cfg["tiers"], "baseline": cfg["policy"]["baseline"], "auto": bool(cfg["policy"].get("auto")),
                "default": cfg["policy"].get("default"), "keys": {n: bool(self.conf.key(n)) for n in names},
                "spend": self._spend(cfg), "stats": self.store.stats()}

    def usage(self, days=30):
        """The dashboard: one row per day for the last `days`, split by billing class, plus this month's metered spend
        per key against any credit the plan includes. Only what went through the router is known here."""
        cfg = self.conf.load()
        days = max(1, min(int(days), 366))
        today = datetime.date.today()
        start = today - datetime.timedelta(days=days - 1)
        blank = lambda: {"n": 0, "tok": 0, "cost": 0.0}
        rows = {(start + datetime.timedelta(days=i)).isoformat(): {"free": blank(), "plan": blank(), "metered": blank(), "models": {}}
                for i in range(days)}
        since = datetime.datetime.combine(start, datetime.time()).timestamp()
        for r in self.store.daily(since):
            day = rows.get(r["day"])
            if not day:
                continue
            cls = day[r["billing"] if r["billing"] in ("free", "plan", "metered") else "free"]
            cls["n"] += r["n"]; cls["tok"] += r["tok"]; cls["cost"] += r["cost"]
            day["models"][r["backend"]] = {"n": r["n"], "cost": r["cost"]}
        month = datetime.datetime.combine(today.replace(day=1), datetime.time()).timestamp()
        by_key = {}
        for r in self.store.daily(month):
            key = cfg["backends"].get(r["backend"], {}).get("key")
            if key and r["billing"] == "metered":
                by_key[key] = by_key.get(key, 0.0) + r["cost"]
        week = datetime.datetime.now().timestamp() - 7 * 86400
        plan = [{"backend": r["backend"], "n": r["n"], "tok": r["tok"]} for r in self.store.totals(week) if r["billing"] == "plan"]
        credit = cfg["spend"].get("included_credit_usd", {})
        credits = [{"key": k, "spent": by_key.get(k, 0.0), "credit": credit.get(k, 0)} for k in sorted(set(by_key) | set(credit))]
        return {"days": [{"date": d, **v} for d, v in rows.items()], "credits": credits, "plan_week": plan, "spend": self._spend(cfg), "stats": self.store.stats()}

    def preview(self, body):
        """What auto-routing would do with this prompt. Advice only while policy.auto is off."""
        cfg = self.conf.load()
        _, prompt = P.split_override(body.get("prompt", ""), cfg["backends"])
        hist = self.store.messages(body["conv"], live_only=True) if body.get("conv") else []
        return P.route(prompt, cfg, self._ready(cfg), sticky_backend=_last_backend(hist),
                       context_tokens=sum(P.est_tokens(m["content"]) for m in hist))

    # ---- sending -----------------------------------------------------------------------------------------------
    def start(self, body):
        """Validate, route and gate one prompt. -> a running Job, or a single event dict (err / confirm)."""
        cfg = self.conf.load()
        ready = self._ready(cfg)
        auto_on = bool(cfg["policy"].get("auto"))
        redo = self.store.message(int(body["redo_of"])) if body.get("redo_of") else None
        if redo:
            conv = redo["conv"]
            hist = self.store.messages(conv, upto=redo["id"], live_only=True)
            if not hist or hist[-1]["role"] != "user":
                return {"t": "err", "msg": "nothing to redo"}
            prompt, hist, forced = hist[-1]["content"], hist[:-1], body.get("backend")
            if not forced:
                return {"t": "err", "msg": "pick the model to redo this on"}
        else:
            forced, prompt = P.split_override(body.get("prompt", ""), cfg["backends"])
            forced = body.get("backend") or forced
            prompt = prompt.strip()
            if not prompt:
                return {"t": "err", "msg": "empty prompt"}
            if not forced and not auto_on:
                forced = cfg["policy"]["default"]
            conv = body.get("conv")
            hist = self.store.messages(conv, live_only=True) if conv else []
        hist = [m for m in hist if m["role"] == "user" or m["status"] in ("done", "interrupted")]
        ctx = sum(P.est_tokens(m["content"]) for m in hist)
        r = P.route(prompt, cfg, ready, forced=forced, sticky_backend=_last_backend(hist), context_tokens=ctx)
        # Keep what auto would have picked next to every manual choice: that is the data auto-routing gets judged on.
        advice = P.route(prompt, cfg, lambda b, need=0: B.ready(b, cfg["backends"][b], self.conf.key(cfg["backends"][b].get("key")), need),
                         sticky_backend=_last_backend(hist), context_tokens=ctx)
        r["auto_pick"] = advice["backend"]
        if redo:
            r["mode"] = "redo"
        if not r["backend"]:
            why = "; ".join(f"{cfg['backends'].get(b, {}).get('label', b)}: {w}" for b, w in r["skipped"]) or "no backend in the chain"
            return {"t": "err", "msg": f"Not ready. {why}"}
        chain = [r["backend"]] if r["mode"] in ("manual", "redo") else r["chain"]
        need = r["tokens"] + ctx
        gate = self._gate(cfg, chain[0], need)
        if gate and not (gate["t"] == "confirm" and body.get("confirm")):
            return gate
        if not conv:
            conv = self.store.new_conv(" ".join(prompt.split())[:60])
        user_id = None if redo else self.store.add(conv, "user", prompt)
        msgs = [{"role": m["role"], "content": m["content"]} for m in hist if m["content"]] + [{"role": "user", "content": prompt}]
        mid = self.store.add(conv, "assistant", "", backend=chain[0], route=r, status="running", billing=billing(cfg["backends"][chain[0]]))
        job = Job(conv, mid)
        self.store.update(mid, job=job.id)
        job.redo = redo["id"] if redo else None
        self.jobs[job.id] = job
        job.emit({"t": "job", "id": job.id, "conv": conv, "user_id": user_id, "msg_id": mid, "route": r})
        threading.Thread(target=self._run, args=(job, cfg, chain, msgs, r, need), daemon=True).start()
        return job

    def _run(self, job, cfg, chain, msgs, r, need):
        try:
            self._answer(job, cfg, chain, msgs, r, need)
        except Exception as e:  # a bug in one backend must not leave the job hanging
            self.store.update(job.mid, status="error", content=f"{type(e).__name__}: {e}")
            job.emit({"t": "err", "msg": f"{type(e).__name__}: {e}"})
        finally:
            threading.Timer(600, self.jobs.pop, args=(job.id, None)).start()

    def _answer(self, job, cfg, chain, msgs, r, need):
        for i, bid in enumerate(chain):
            b = cfg["backends"][bid]
            if i and self._gate(cfg, bid, need):      # a fallback never spends money nobody approved
                r["skipped"].append([bid, "needs approval or is over a limit"])
                continue
            text, usage, t0, saved_at = [], None, time.time(), time.time()
            try:
                for kind, val in B.STREAMS[b["kind"]](b, self.conf.key(b.get("key")), cfg.get("system", ""), msgs):
                    if job.cancelled:
                        self.store.update(job.mid, status="cancelled", content="".join(text), backend=bid)
                        return job.emit({"t": "err", "msg": "cancelled"})
                    if kind == "d":
                        text.append(val)
                        job.emit({"t": "d", "v": val})
                        if time.time() - saved_at > 2:
                            self.store.update(job.mid, content="".join(text), backend=bid)
                            saved_at = time.time()
                    else:
                        usage = val
            except B.BackendError as e:
                if not text and e.retryable and i + 1 < len(chain):
                    r["skipped"].append([bid, str(e)[:160]])
                    job.emit({"t": "fallback", "from": bid, "to": chain[i + 1], "why": str(e)[:160]})
                    continue
                if not text:
                    msg = f"{b.get('label', bid)}: {e}"
                    self.store.update(job.mid, status="error", content=msg, backend=bid, route=r)
                    return job.emit({"t": "err", "msg": msg})
                text.append(f"\n\n[Stopped early: {e}]")
            answer = "".join(text)
            usage = usage or {"in": sum(P.est_tokens(m["content"]) for m in msgs), "out": P.est_tokens(answer), "model": b.get("model", bid), "estimated": True}
            r["backend"] = bid
            if usage.get("list_cost") is not None:
                r["list_cost"] = usage["list_cost"]      # what a plan-covered call would have cost at API prices
            self.store.update(job.mid, content=answer, backend=bid, model=usage["model"], route=r, tok_in=usage["in"], tok_out=usage["out"],
                              cost=P.cost(b.get("price"), usage["in"], usage["out"]), billing=billing(b), status="done",
                              baseline=P.cost(cfg["backends"][cfg["policy"]["baseline"]].get("price"), usage["in"], usage["out"]),
                              ms=int((time.time() - t0) * 1000), estimated=int(bool(usage.get("estimated"))))
            if job.redo:
                self.store.supersede(job.redo)     # only once the replacement exists
            row = self.store.message(job.mid)
            row["route"] = r
            return job.emit({"t": "done", "msg": row, "stats": self.store.stats(), "spend": self._spend(cfg)})
        msg = "No model could take this. " + "; ".join(f"{b}: {w}" for b, w in r["skipped"])
        self.store.update(job.mid, status="error", content=msg, route=r)
        job.emit({"t": "err", "msg": msg})


def _last_backend(hist):
    return next((m["backend"] for m in reversed(hist) if m["role"] == "assistant" and m["backend"]), None)


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        server_version = "phlasma-router"

        def log_message(self, fmt, *args):
            pass

        def _json(self, obj, status=200):
            data = json.dumps(obj, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _authed(self):
            got = self.headers.get("X-Router-Code", "")
            if hmac.compare_digest(got.encode(), app.code.encode()):
                return True
            self._json({"error": "access code needed"}, 401)
            return False

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def _static(self, path):
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
            f = (STATIC / rel).resolve()
            if STATIC.resolve() not in f.parents or not f.is_file():
                return self._json({"error": "not found"}, 404)
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _stream(self, events):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                for ev in events:
                    self.wfile.write(json.dumps(ev, default=str).encode() + b"\n")
                    self.wfile.flush()
            except OSError:
                pass    # the client went away; the job carries on without it

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not u.path.startswith("/api/"):
                return self._static(u.path)
            if not self._authed():
                return
            try:
                if u.path == "/api/state":
                    return self._json(app.state())
                if u.path == "/api/config":
                    return self._json(app.conf.load())
                if u.path == "/api/usage":
                    return self._json(app.usage(q.get("days", 30)))
                if u.path == "/api/convs":
                    return self._json(app.store.convs())
                if u.path == "/api/conv":
                    return self._json(app.store.messages(int(q["id"])))
                if u.path == "/api/job":
                    job = app.jobs.get(q["id"])
                    if not job:
                        return self._json({"error": "that task is no longer running; reload the conversation"}, 404)
                    return self._stream(job.follow(int(q.get("from", 0))))
                if u.path.startswith("/api/hub/"):
                    return self._hub_get(u.path[9:], q)
                if u.path == "/api/models":
                    cfg = app.conf.load()
                    b = cfg["backends"][q["backend"]]
                    return self._json({"models": B.list_models(b, app.conf.key(b.get("key")))})
            except HubError as e:
                return self._json({"error": str(e)}, e.status)
            except B.BackendError as e:
                return self._json({"error": str(e)}, 502)
            except (KeyError, ValueError) as e:
                return self._json({"error": f"bad request: {e}"}, 400)
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 502)
            self._json({"error": "not found"}, 404)

        def _hub_get(self, path, q):
            h = app.hub
            if path == "health":
                return self._json(h.health())
            if path == "context":
                if q.get("format") == "md":
                    data = h.brief(q.get("for")).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return self.wfile.write(data)
                return self._json(h.context(q.get("for")))
            if path == "tasks":
                return self._json(h.tasks(q.get("status"), int(q.get("limit", 100))))
            if path == "task":
                t = h._task(q["id"])
                t["events"] = h.events(q["id"], q.get("after", 0))
                t["artifacts"] = [h._artifact(r["id"]) for r in h.store._q("select id from artifact where task=? order by id", (q["id"],))]
                return self._json(t)
            if path == "artifact":
                r, f = h.artifact_file(q["id"])
                data = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8" if f.suffix in (".txt", ".log") else (mimetypes.guess_type(f.name)[0] or "application/octet-stream"))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Artifact-Sha256", r["sha256"] or "")
                self.send_header("X-Artifact-Source", r["source"] or "")
                self.send_header("X-Artifact-Run", r["run_id"] or "")
                self.end_headers()
                return self.wfile.write(data)
            if path == "notes":
                return self._json(h.store._q("select * from note order by id desc limit 200"))
            self._json({"error": "not found"}, 404)

        def _hub_post(self, path, body):
            h = app.hub
            parts = path.split("/")
            if path == "note":
                return self._json(h.add_note(body), 201)
            if path == "note/retire":
                return self._json(h.retire_note(body))
            if path == "task":
                return self._json(h.create_task(body), 201)
            if path == "artifact":
                return self._json(h.add_artifact(body), 201)
            if len(parts) == 3 and parts[0] == "task" and parts[2] in ("claim", "update", "cancel", "retry"):
                return self._json(getattr(h, {"claim": "claim", "update": "update", "cancel": "cancel", "retry": "retry"}[parts[2]])(parts[1], body))
            self._json({"error": "not found"}, 404)

        def do_DELETE(self):
            u = urlparse(self.path)
            if not self._authed():
                return
            if u.path == "/api/conv":
                app.store.delete_conv(int(parse_qs(u.query)["id"][0]))
                return self._json({"ok": True})
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            u = urlparse(self.path)
            if not self._authed():
                return
            try:
                body = self._body()
                if u.path.startswith("/api/hub/"):
                    return self._hub_post(u.path[9:], body)
                if u.path == "/api/cancel":
                    job = app.jobs.get(body.get("id"))
                    if not job or job.done:
                        return self._json({"error": "no such running task"}, 404)
                    job.cancelled = True
                    return self._json({"ok": True})
                if u.path == "/api/send":
                    res = app.start(body)
                    return self._stream([res] if isinstance(res, dict) else res.follow())
                if u.path == "/api/route":
                    return self._json(app.preview(body))
                if u.path == "/api/rate":
                    app.store.rate(int(body["id"]), body.get("ok"))
                    return self._json({"ok": True, "stats": app.store.stats()})
                if u.path == "/api/config":
                    app.conf.save(body)
                    return self._json({"ok": True})
                if u.path == "/api/keys":
                    app.conf.set_keys(body)
                    return self._json({"ok": True})
            except HubError as e:
                return self._json({"error": str(e)}, e.status)
            except (KeyError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            self._json({"error": "not found"}, 404)

    return H


def keys_cli(conf, args):
    """`keys list` and `keys set NAME`: type or paste a key at a hidden prompt on the host, so it never passes
    through a chat, a shell history or a process list."""
    if args[:1] == ["set"] and len(args) == 2:
        value = getpass.getpass(f"{args[1]} (hidden, Enter to remove): ")
        conf.set_keys({args[1]: value})
        print(f"{args[1]} {'saved to' if value else 'removed from'} {conf.keys_path}")
        return 0
    if args[:1] == ["list"]:
        for name in sorted(conf.keys()):
            print(name, "set")
        return 0
    print("usage: python -m phlasma.router keys list | keys set NAME [--data DIR]")
    return 2


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    ap = argparse.ArgumentParser(prog="python -m phlasma.router")
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this machine only)")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--data", default=None, help="folder for config, keys and history (default ~/.phlasma/router)")
    a, rest = ap.parse_known_args(argv)
    if rest[:1] == ["keys"]:
        return keys_cli(Config(a.data), rest[1:])
    if rest:
        ap.error(f"unknown arguments: {rest}")
    app = App(a.data)
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    srv.daemon_threads = True
    print(f"PHLASMA router on http://{a.host}:{a.port}\naccess code: {app.code}\ndata: {app.conf.dir}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
