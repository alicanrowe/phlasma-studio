"""`phlasma app`: the local server behind the window. Standard library only. Routes and shapes: CONTRACT.md.

Loopback by default. Another address (`--host`, for reading the tower from the Mac over a private network) needs a key: the address printed at
start carries it once, then a cookie holds it. Requests must name a host we serve and, when they change something, come from our own page."""
import argparse
import hmac
import io
import json
import mimetypes
import os
import secrets
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from . import catalog, fixes, parse, preview, progress, runs, sims

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
LOOP = ("127.0.0.1", "localhost", "[::1]")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("model/gltf-binary", ".glb")
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' blob: data:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


class Problem(Exception):
    def __init__(self, code, msg):
        self.code, self.msg = code, msg


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "phlasma"

    def log_message(self, *a):
        pass

    # ---- plumbing
    def _send(self, code, body, ctype="application/json", **h):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cache-Control", h.pop("cache", "no-store"))
        for k, v in h.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _guard(self, q):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0] if not (self.headers.get("Host") or "").endswith("]") else self.headers["Host"]
        s = self.server
        if s.key is None and host not in LOOP:
            raise Problem(403, "unknown host")
        if s.key is not None:
            jar = dict(p.strip().split("=", 1) for p in (self.headers.get("Cookie") or "").split(";") if "=" in p)
            given = q.get("key", [None])[0] or jar.get("phlasma_key") or (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            if not hmac.compare_digest(str(given), s.key):
                raise Problem(401, "open the address printed where the app was started")
            if "key" in q:
                self.send_response(303)
                self.send_header("Location", urlsplit(self.path).path)
                self.send_header("Set-Cookie", f"phlasma_key={s.key}; HttpOnly; SameSite=Strict; Path=/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
        if self.command == "POST":
            o = self.headers.get("Origin")
            if o and urlsplit(o).netloc != self.headers.get("Host"):
                raise Problem(403, "cross-site request refused")
            if (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
                raise Problem(415, "send application/json")
        return True

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 4_000_000:
            raise Problem(413, "too large")
        try:
            b = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise Problem(400, "not JSON") from None
        if not isinstance(b, dict):
            raise Problem(400, "send a JSON object")
        return b

    def _go(self, fn):
        u = urlsplit(self.path)
        try:
            if self._guard(parse_qs(u.query)):
                fn(unquote(u.path), parse_qs(u.query))
        except Problem as e:
            self._send(e.code, {"error": e.msg})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        self._go(self._get)

    do_HEAD = do_GET

    def do_POST(self):
        self._go(self._post)

    # ---- routes
    def _get(self, p, q):
        if p.startswith("/api/"):
            seg = p.split("/")[2:]
            if seg == ["catalog"]:
                return self._send(200, catalog.public())
            if seg == ["runs"]:
                return self._send(200, runs.listing())
            if seg[0] == "runs" and len(seg) >= 2:
                root = runs.root_of(seg[1])
                if not root:
                    raise Problem(404, "no such run")
                if len(seg) == 2:
                    return self._send(200, runs.info(seg[1]))
                if seg[2] == "view":
                    v = runs._read(os.path.join(root, "view", "view.json"))
                    if not v:
                        a = runs._read(os.path.join(root, "app.json"), {})
                        c = catalog.CATALOG.get(a.get("verb"), {})
                        v = {**runs.info(seg[1]), "title": c.get("title") or a.get("verb"), "inputs": catalog.inputs_for(a.get("verb"), a.get("job", {}), a.get("stated", []), a.get("why", {})), "error": a.get("error")}
                    elif v.get("failure"):
                        v["failure"]["fixes"] = fixes.read(root)["fixes"]
                    if v.get("parts"):
                        self.server.preview.warm()
                    return self._send(200, sims.settle(v))
                if seg[2] == "fixes":
                    return self._send(200, self.server.fixer.get(seg[1], root))
                if seg[2] == "events":
                    return self._events(seg[1], root)
                if seg[2] == "job.json":
                    return self._send(200, runs._read(os.path.join(root, "app.json"), {}).get("job", {}), Content_Disposition='attachment; filename="job.json"')
                if seg[2] == "export.zip":
                    return self._zip(seg[1], root)
                if seg[2] == "files":
                    f = os.path.realpath(os.path.join(root, *seg[3:]))
                    if not f.startswith(os.path.realpath(root) + os.sep) or not os.path.isfile(f):
                        raise Problem(404, "no such file")
                    h = {"Content_Disposition": f'attachment; filename="{os.path.basename(f)}"'} if "download" in q else {}
                    with open(f, "rb") as fh:
                        return self._send(200, fh.read(), mimetypes.guess_type(f)[0] or "application/octet-stream", **h)
            raise Problem(404, "no such route")
        f = os.path.realpath(os.path.join(STATIC, p.lstrip("/") or "index.html"))
        if not f.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(f):
            f = os.path.join(STATIC, "index.html")
        with open(f, "rb") as fh:
            self._send(200, fh.read(), mimetypes.guess_type(f)[0] or "application/octet-stream", cache="max-age=86400" if "/vendor/" in f or "/fonts/" in f else "no-cache")

    def _post(self, p, q):
        b = self._body()
        if p == "/api/parse":
            return self._send(200, parse.parse(str(b.get("text", ""))[:4000]))
        if p == "/api/runs":
            verb = b.get("verb")
            if verb not in catalog.CATALOG:
                raise Problem(400, f"unknown verb {verb!r}")
            if not isinstance(b.get("job"), dict):
                raise Problem(400, "job must be an object")
            if b.get("parent") and not runs.root_of(b["parent"]):
                raise Problem(400, "no such parent run")
            b["job"] = {k: v for k, v in b["job"].items() if v is not None}      # null lets go of a size that was held
            ready = fixes.adopt(b["parent"], verb, b["job"], {k: b[k] for k in ("request", "stated", "why") if k in b}) if b.get("parent") else None
            if ready:      # the fix search already made exactly this part
                return self._send(201, runs.info(ready))
            rid, _ = runs.new_run(catalog.CATALOG[verb]["module"], verb, b["job"], request=b.get("request"), parent=b.get("parent"), stated=b.get("stated", []), why=b.get("why", {}), title=catalog.CATALOG[verb]["title"])
            self.server.pool.submit(rid)
            return self._send(201, runs.info(rid))
        if p == "/api/preview":
            root = runs.root_of(b.get("base"))
            if not root:
                raise Problem(404, "no such run")
            if b.get("verb") != runs._read(os.path.join(root, "app.json"), {}).get("verb") or not isinstance(b.get("job"), dict):
                raise Problem(400, "send the run's own verb and a job object")
            return self._send(200, self.server.preview.ask(root, b["verb"], {k: v for k, v in b["job"].items() if not k.startswith("_")}))
        seg = p.split("/")[2:]
        if len(seg) == 3 and seg[0] == "runs" and seg[2] == "cancel" and runs.root_of(seg[1]):
            return self._send(200, {"cancelled": self.server.pool.cancel(seg[1])})
        raise Problem(404, "no such route")

    def _events(self, rid, root):
        """server-sent events: every log line of the run as it lands (and `progress`, the same in plain words), one `done` as soon as the verdict is in, then
        a `sim` for each simulation as it finishes and one `end`. A listener may leave at `done`."""
        self.send_response(200)
        for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("Connection", "close")):
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        pos, last, log = 0, time.time(), os.path.join(root, "out", "log.jsonl")
        state, told, sent = None, None, set()
        while True:
            i = runs.info(rid)
            if i is None:
                return
            changed, state = i["status"] != state, i["status"]
            if changed and state in runs.LIVE:
                self._ev("state", i)
                if told is None:
                    told = progress.Progress(i["verb"])
                    self._ev("progress", told.start())
            if os.path.exists(log):
                with open(log, "rb") as f:
                    f.seek(pos)
                    chunk = f.read()
                whole = chunk[:chunk.rfind(b"\n") + 1]
                pos += len(whole)
                for line in whole.decode(errors="replace").splitlines():
                    self._ev("log", line)
                    p = told and told.feed(line)
                    if p:
                        self._ev("progress", p)
                    if line.find('"ev": "drape_start"') > 0 or line.find('"ev": "frame"') > 0 or line.find('"ev": "progress"') > 0:  # the live drape (garment/block_skin.py)
                        r = json.loads(line)
                        self._ev(r.pop("ev"), r)
                    last = time.time()
            if state not in runs.LIVE:
                if changed:      # after the last log line, so nothing about the work arrives once the verdict has
                    self._ev("state", i)
                v = sims.settle(runs._read(os.path.join(root, "view", "view.json"), {}))
                if "done" not in sent:
                    sent.add("done")
                    self._ev("done", i)
                for s in v.get("sims", []):
                    if s["kind"] == "stress" and s.get("state") != "running" and s["id"] not in sent:
                        sent.add(s["id"])
                        self._ev("sim", s)
                if not sims.live(v):
                    return self._ev("end", {})
            if time.time() - last > 10:
                self.wfile.write(b": still here\n\n")
                self.wfile.flush()
                last = time.time()
            time.sleep(0.12)

    def _ev(self, name, data):
        self.wfile.write(f"event: {name}\ndata: {data if isinstance(data, str) else json.dumps(data, default=str)}\n\n".encode())
        self.wfile.flush()

    def _zip(self, rid, root):
        v = runs._read(os.path.join(root, "view", "view.json"))
        if not v:
            raise Problem(409, "the run has not finished")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("job.json", json.dumps(runs._read(os.path.join(root, "app.json"))["job"], indent=1))
            for f in v["files"]:
                z.write(os.path.join(root, *f["path"].split("/")), f["group"] + "/" + "_".join(f["path"].split("/")[1:]))
        self._send(200, buf.getvalue(), "application/zip", Content_Disposition=f'attachment; filename="{v["verb"]}-{rid}.zip"')


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, workers=None, key=None):
        super().__init__(addr, Handler)
        self.key, self.pool, self.preview = key, runs.Pool(workers), preview.Previewer()
        self.fixer = fixes.Fixer(self.pool._spawn)

    def close(self):
        self.shutdown()
        self.fixer.close()
        self.pool.close()
        self.preview.close()
        self.server_close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="phlasma app", description="Open PHLASMA in your browser. Runs on this machine only.")
    ap.add_argument("--port", type=int, default=8760)
    ap.add_argument("--host", default="127.0.0.1", help="another address needs the key printed at start")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args(argv)
    key = None if a.host in LOOP else secrets.token_urlsafe(24)
    for port in range(a.port, a.port + 20):
        try:
            s = Server((a.host, port), a.workers, key)
            break
        except OSError:
            continue
    else:
        print(f"no free port from {a.port} to {a.port + 19}")
        return 4
    url = f"http://{a.host}:{port}/" + (f"?key={key}" if key else "")
    print(f"PHLASMA is open at {url}\nRuns are kept in {runs.runs_dir()}\nPress Ctrl+C to stop.", flush=True)
    if not a.no_open:
        threading.Timer(0.4, webbrowser.open, (url,)).start()
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        s.fixer.close()
        s.pool.close()
        s.preview.close()
        s.server_close()
    return 0
