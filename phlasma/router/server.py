"""The router's web server: serves the phone app and a small JSON API. Standard library only."""
import argparse, hmac, json, mimetypes, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import backends as B
from . import policy as P
from .config import Config
from .store import Store

STATIC = Path(__file__).parent / "static"
MAX_BODY = 2_000_000
mimetypes.add_type("application/manifest+json", ".webmanifest")


class App:
    def __init__(self, data=None):
        self.conf = Config(data)
        self.store = Store(self.conf.dir / "history.db")
        self.code = self.conf.access_code()

    # ---- state -------------------------------------------------------------------------------------------------
    def _ready(self, cfg):
        def ready(bid, need=0):
            b = cfg["backends"].get(bid)
            if not b:
                return False, "unknown backend"
            return B.ready(bid, b, self.conf.key(b.get("key")), need)
        return ready

    def state(self):
        cfg = self.conf.load()
        ready = self._ready(cfg)
        items = []
        for bid, b in cfg["backends"].items():
            ok, why = ready(bid)
            tier = next((t for t in P.TIERS if bid in cfg["tiers"].get(t, [])), None)
            items.append({"id": bid, "label": b.get("label", bid), "kind": b["kind"], "model": b.get("model", ""),
                          "ready": ok, "why": why, "tier": tier, "price": b.get("price"), "local": bool(b.get("local"))})
        names = sorted({b["key"] for b in cfg["backends"].values() if b.get("key")})
        return {"backends": items, "tiers": cfg["tiers"], "baseline": cfg["policy"]["baseline"],
                "keys": {n: bool(self.conf.key(n)) for n in names}, "stats": self.store.stats()}

    def preview(self, body):
        cfg = self.conf.load()
        forced, prompt = P.split_override(body.get("prompt", ""), cfg["backends"])
        forced = body.get("backend") or forced
        hist = self.store.messages(body["conv"], live_only=True) if body.get("conv") else []
        return P.route(prompt, cfg, self._ready(cfg), forced=forced, sticky_backend=_last_backend(hist),
                       context_tokens=sum(P.est_tokens(m["content"]) for m in hist))

    # ---- sending -----------------------------------------------------------------------------------------------
    def send(self, body, emit):
        """Route one prompt and stream the answer through emit(dict). Saves the answer even if the phone drops."""
        cfg = self.conf.load()
        ready = self._ready(cfg)
        redo = self.store.message(int(body["redo_of"])) if body.get("redo_of") else None
        if redo:
            conv = redo["conv"]
            hist = self.store.messages(conv, upto=redo["id"], live_only=True)
            if not hist or hist[-1]["role"] != "user":
                return emit({"t": "err", "msg": "nothing to redo"})
            prompt, hist, forced = hist[-1]["content"], hist[:-1], body.get("backend")
        else:
            forced, prompt = P.split_override(body.get("prompt", ""), cfg["backends"])
            forced = body.get("backend") or forced
            prompt = prompt.strip()
            if not prompt:
                return emit({"t": "err", "msg": "empty prompt"})
            conv = body.get("conv") or self.store.new_conv(" ".join(prompt.split())[:60])
            hist = self.store.messages(conv, live_only=True)
        ctx = sum(P.est_tokens(m["content"]) for m in hist)
        if redo and not forced:
            # "Stronger": start one tier above the backend that gave the answer being replaced.
            prev = next((t for t in P.TIERS if redo["backend"] in cfg["tiers"].get(t, [])), "easy")
            tier = P.TIERS[min(P.TIERS.index(prev) + 1, len(P.TIERS) - 1)]
            r = P.route(prompt, cfg, ready, context_tokens=ctx)
            chain = [b for b, _ in P.candidates(tier, cfg) if b != redo["backend"] and ready(b, r["tokens"] + ctx)[0]]
            r.update(mode="stronger", tier=tier, chain=chain, backend=chain[0] if chain else None)
        else:
            r = P.route(prompt, cfg, ready, forced=forced, sticky_backend=_last_backend(hist), context_tokens=ctx)
        if not r["backend"]:
            why = "; ".join(f"{b}: {w}" for b, w in r["skipped"]) or "no backend in the chain"
            return emit({"t": "err", "msg": f"No model is ready for this prompt. {why}", "conv": conv if not redo else None})
        user_id = None if redo else self.store.add(conv, "user", prompt)
        msgs = [{"role": m["role"], "content": m["content"]} for m in hist if m["content"]] + [{"role": "user", "content": prompt}]
        chain = [r["backend"]] if r["mode"] == "manual" else r["chain"]
        emit({"t": "route", "conv": conv, "user_id": user_id, "route": r})
        for i, bid in enumerate(chain):
            b = cfg["backends"][bid]
            text, usage, t0 = [], None, time.time()
            try:
                for kind, val in B.STREAMS[b["kind"]](b, self.conf.key(b.get("key")), cfg.get("system", ""), msgs):
                    if kind == "d":
                        text.append(val)
                        emit({"t": "d", "v": val})
                    else:
                        usage = val
            except B.BackendError as e:
                if not text and e.retryable and i + 1 < len(chain):
                    r["skipped"].append([bid, str(e)[:160]])
                    emit({"t": "fallback", "from": bid, "to": chain[i + 1], "why": str(e)[:160]})
                    continue
                if not text:
                    return emit({"t": "err", "msg": f"{b.get('label', bid)}: {e}"})
                text.append(f"\n\n[Stopped early: {e}]")
            except Exception as e:  # a bug in one backend must not take the server down
                return emit({"t": "err", "msg": f"{b.get('label', bid)}: {type(e).__name__}: {e}"})
            answer = "".join(text)
            usage = usage or {"in": sum(P.est_tokens(m["content"]) for m in msgs), "out": P.est_tokens(answer), "model": b.get("model", bid), "estimated": True}
            r["backend"] = bid
            base = P.cost(cfg["backends"][cfg["policy"]["baseline"]].get("price"), usage["in"], usage["out"])
            mid = self.store.add(conv, "assistant", answer, backend=bid, model=usage["model"], route=r,
                                 tok_in=usage["in"], tok_out=usage["out"], cost=P.cost(b.get("price"), usage["in"], usage["out"]),
                                 baseline=base, ms=int((time.time() - t0) * 1000), estimated=int(bool(usage.get("estimated"))))
            if redo:
                self.store.supersede(redo["id"])
            row = self.store.message(mid)
            row["route"] = r
            return emit({"t": "done", "msg": row, "stats": self.store.stats()})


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
                if u.path == "/api/convs":
                    return self._json(app.store.convs())
                if u.path == "/api/conv":
                    return self._json(app.store.messages(int(q["id"])))
                if u.path == "/api/models":
                    cfg = app.conf.load()
                    b = cfg["backends"][q["backend"]]
                    return self._json({"models": B.list_models(b, app.conf.key(b.get("key")))})
            except B.BackendError as e:
                return self._json({"error": str(e)}, 502)
            except (KeyError, ValueError) as e:
                return self._json({"error": f"bad request: {e}"}, 400)
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 502)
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
                if u.path == "/api/send":
                    return self._stream(body)
                if u.path == "/api/route":
                    return self._json(app.preview(body))
                if u.path == "/api/config":
                    app.conf.save(body)
                    return self._json({"ok": True})
                if u.path == "/api/keys":
                    app.conf.set_keys(body)
                    return self._json({"ok": True})
            except (KeyError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            self._json({"error": "not found"}, 404)

        def _stream(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            alive = [True]

            def emit(ev):
                if not alive[0]:
                    return
                try:
                    self.wfile.write(json.dumps(ev, default=str).encode() + b"\n")
                    self.wfile.flush()
                except OSError:
                    alive[0] = False   # phone went away: keep going so the answer is saved

            try:
                app.send(body, emit)
            except Exception as e:
                emit({"t": "err", "msg": f"{type(e).__name__}: {e}"})

    return H


def main(argv=None):
    ap = argparse.ArgumentParser(prog="phlasma router", description=__doc__)
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this machine only)")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--data", default=None, help="folder for config, keys and history (default ~/.phlasma/router)")
    a = ap.parse_args(argv)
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
