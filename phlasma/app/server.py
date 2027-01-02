"""`phlasma app`: the local server behind the window. Standard library only. Routes and shapes: CONTRACT.md.

Loopback by default. Another address (`--host`, for reading the tower from the Mac over a private network) needs a key: the address printed at
start carries it once, then a cookie holds it. Requests must name a host we serve and, when they change something, come from our own page.
One server per home folder: a second `phlasma app` opens the window that is already there (instance.py)."""
import argparse
import base64
import errno
import hmac
import io
import json
import math
import mimetypes
import os
import re
import secrets
import signal
import socket
import socketserver
import sys
import threading
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from .. import __version__
from . import catalog, fixes, garment_cues, handover, howto, instance, parse, preview, progress, reader, runs, sims, units, words

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
LOOP = ("127.0.0.1", "localhost", "[::1]", "::1")
MAX_BODY = 4_000_000
MAX_THUMB = 400_000
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("image/webp", ".webp")
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' blob: data:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
CSP_RUN = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; font-src data:; frame-ancestors 'self'"  # a run's own HTML or SVG never runs scripts as our page


def dumps(o):
    """JSON a browser can read: NaN and infinity, which JSON doesn't have, become null"""
    def clean(x):
        if isinstance(x, float):
            return x if math.isfinite(x) else None
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        return [clean(v) for v in x] if isinstance(x, (list, tuple)) else x
    try:
        return json.dumps(o, default=str, allow_nan=False)
    except ValueError:
        return json.dumps(clean(o), default=str)


def attach(name):
    return 'attachment; filename="' + re.sub(r'[^\w .,()+-]', "_", name, flags=re.ASCII) + '"'


def inside(top, *parts):
    """the real path of an existing file under `top`, else None (.., absolute parts and links that lead out all end here)"""
    try:
        top, f = os.path.realpath(top), os.path.realpath(os.path.join(top, *parts))
        return f if f.startswith(top + os.sep) and os.path.isfile(f) else None
    except ValueError:  # a NUL in the name
        return None


class Problem(Exception):
    def __init__(self, code, msg):
        self.code, self.msg = code, msg


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "phlasma"
    sys_version = ""
    timeout = 60  # a stalled or idle connection gives its thread back
    answered = False

    def log_message(self, *a):
        pass

    # ---- plumbing
    def end_headers(self):
        self.answered = True
        super().end_headers()

    def _head(self, code, ctype, size, csp=CSP, cache="no-store", **h):
        self.send_response(code)
        for k, v in {"Content-Type": ctype, "Content-Length": str(size), "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": csp, "Cache-Control": cache, **h}.items():
            self.send_header(k.replace("_", "-"), v)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()

    def _send(self, code, body, ctype="application/json", **h):
        if not isinstance(body, (bytes, bytearray)):
            body = dumps(body).encode()
        self._head(code, ctype, len(body), **h)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _file(self, f, **h):
        """a file from disk in pieces, exactly as long as announced even if it is still growing"""
        with open(f, "rb") as fh:
            left = os.fstat(fh.fileno()).st_size
            self._head(200, mimetypes.guess_type(f)[0] or "application/octet-stream", left, **h)
            while left and self.command != "HEAD":
                b = fh.read(min(left, 1 << 20))
                if not b:
                    self.close_connection = True  # it shrank: the client must see a short answer, not wait
                    return
                self.wfile.write(b)
                left -= len(b)

    def _guard(self, q):
        host = re.sub(r":\d*$", "", (self.headers.get("Host") or "").strip().lower())
        s = self.server
        if s.key is None and host not in LOOP:
            raise Problem(403, "unknown host")
        if s.key is not None:
            jar = dict(p.strip().split("=", 1) for p in (self.headers.get("Cookie") or "").split(";") if "=" in p)
            given = q.get("key", [None])[0] or jar.get("phlasma_key") or (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            if not hmac.compare_digest(str(given).encode(), s.key.encode()):
                raise Problem(401, "open the address printed where the app was started")
            if "key" in q and self.command != "POST":
                self.send_response(303)
                self.send_header("Location", urlsplit(self.path).path)
                self.send_header("Set-Cookie", f"phlasma_key={s.key}; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
        if self.command == "POST":
            o = self.headers.get("Origin")
            if o and urlsplit(o).netloc != self.headers.get("Host"):
                raise Problem(403, "cross-site request refused")
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                raise Problem(415, "send application/json")
        return True

    def _body(self):
        n = self.headers.get("Content-Length") or "0"
        if self.headers.get("Transfer-Encoding") or not re.fullmatch(r"[0-9]{1,12}", n):
            raise Problem(411, "send a Content-Length")
        if int(n) > MAX_BODY:
            for _ in range(min(int(n), 4 * MAX_BODY) >> 16):  # read some of it, so the sender sees this answer and not a broken connection
                if not self.rfile.read(1 << 16):
                    break
            raise Problem(413, "too large")
        raw = self.rfile.read(int(n))
        self.close_connection = self.keep  # the body is read, so the connection can carry another request
        try:
            b = json.loads(raw or b"{}")
        except (ValueError, RecursionError):
            raise Problem(400, "not JSON") from None
        if not isinstance(b, dict):
            raise Problem(400, "send a JSON object")
        return b

    def _go(self, fn):
        self.answered, self.keep = False, self.close_connection
        if self.command == "POST":
            self.close_connection = True  # until the body has been read: what is left of it must never be taken for a request
        try:
            u = urlsplit(self.path)
            q = parse_qs(u.query, keep_blank_values=True)  # ?download has no value
            if self._guard(q):
                fn(unquote(u.path), q)
        except Problem as e:
            self._send(e.code, {"error": e.msg})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001 - one bad request never ends in silence
            if self.answered:
                self.close_connection = True
                return
            full = isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT)
            print(f"{self.command} {urlsplit(self.path).path}: {e!r}", file=sys.stderr, flush=True)
            self._send(507 if full else 500, {"error": "The disk is full, so nothing could be saved." if full else f"Something broke: {e}"})

    def do_GET(self):
        self._go(self._get)

    do_HEAD = do_GET

    def do_POST(self):
        self._go(self._post)

    # ---- routes
    def _get(self, p, q):
        if p.startswith("/api/"):
            seg = p.split("/")[2:]
            if seg == ["app"]:
                return self._send(200, {"app": "phlasma", "version": __version__, "instance": self.server.instance, "unavailable": instance.missing()})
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
                    v = runs._obj(os.path.join(root, "view", "view.json"))
                    if not v:
                        if runs.needs_view(seg[1]):
                            self.server.pool.submit(seg[1])
                        a = runs._obj(os.path.join(root, "app.json"))
                        c = catalog.of(a.get("verb"), a.get("job"))
                        v = {**runs.info(seg[1]), "title": c.get("title") or a.get("verb"), "inputs": catalog.inputs_for(a.get("verb"), a.get("job", {}), a.get("stated", []), a.get("why", {})),
                             "about": runs.about(a.get("verb")), "plan": runs.plan(a.get("verb"))}
                        given = units.of_run(a)
                        units.put(v["inputs"], given)
                    else:
                        if v.get("failure"):
                            v["failure"]["fixes"] = fixes.read(root)["fixes"]
                        from . import view          # here and not at the top: it brings numpy, which the window's first page doesn't wait for
                        v = view.working(words.dress(v, root), root)
                    if v.get("parts"):
                        self.server.preview.warm()
                    make = self.server.maker.get(seg[1], root)
                    if make:
                        v["howto"] = make
                    if v.get("files"):
                        v["packed"] = len(handover.packed(root, v))
                    return self._send(200, sims.settle(v))
                if seg[2] == "thumb" and len(seg) == 3:
                    f = runs.thumb(root)
                    if not f:
                        raise Problem(404, "no picture yet")
                    return self._file(f, csp=CSP_RUN)
                if seg[2] == "fixes":
                    return self._send(200, self.server.fixer.get(seg[1], root))
                if seg[2] == "howto" and len(seg) == 3:
                    return self._send(200, self._howto(seg[1], root))
                if seg[2] == "events":
                    return self._events(seg[1], root)
                if seg[2] == "job.json":
                    return self._send(200, runs._obj(os.path.join(root, "app.json")).get("job", {}), Content_Disposition=attach("job.json"))
                if seg[2] == "export.zip":
                    return self._zip(seg[1], root)
                if seg[2] == "files":
                    f = inside(root, *seg[3:])
                    if not f:
                        raise Problem(404, "no such file")
                    if "sheet" in q:          # a cutting file as a picture, to look at before it goes to a shop
                        seen = handover.seen(f)
                        if not seen:
                            raise Problem(404, "no picture of this file")
                        return self._send(200, seen.encode(), "image/svg+xml", csp=CSP_RUN)
                    give = {"Content_Disposition": attach(os.path.basename(f))} if "download" in q else {}
                    page = handover.own(root, f)          # made when it is asked for: in today's words, with the picture the window has taken since
                    return self._send(200, page.encode(), "text/csv; charset=utf-8" if f.endswith(".csv") else "text/html; charset=utf-8", csp=CSP_RUN, **give) if page else self._file(f, csp=CSP_RUN, **give)
            raise Problem(404, "no such route")
        f = inside(STATIC, *(p.strip("/") or "index.html").split("/"))
        if not f:
            if os.path.splitext(p)[1]:
                raise Problem(404, "no such file")
            f = os.path.join(STATIC, "index.html")
        self._file(f, cache="max-age=86400" if p.startswith(("/vendor/", "/fonts/")) else "no-cache")

    def _post(self, p, q):
        b = self._body()
        if p == "/api/parse":
            text, a = str(b.get("text", ""))[:4000], runs._obj(os.path.join(runs.root_of(b.get("base")) or "", "app.json")) if b.get("base") else {}
            if b.get("key") is not None:          # one value, typed into its own field: "4 in", "80 + 15"
                verb = b.get("verb")
                if not isinstance(verb, str) or verb not in catalog.CATALOG or b.get("unit") not in (None, "", *words.MM_IN):
                    raise Problem(400, "send verb, key, text and, for a garment, unit: cm, in or mm")
                return self._send(200, parse.value(verb, str(b["key"]), text[:200], b.get("unit") or None, b.get("input") if isinstance(b.get("input"), dict) else None))
            if b.get("reader") is True:          # asked for by the person, after the built-in reader gave up
                if not reader.there():
                    raise Problem(400, "No language model is set up here.")
                return self._send(200, reader.read(text))
            return self._send(200, (parse.edit(text, a["verb"], a.get("job") or {}, units.of_run(a), runs.drawn(b.get("base")) if a["verb"] == "make" else None) if a.get("verb") in catalog.CATALOG else None) or {**self._shown(parse.parse(text), text), "can_read": reader.there()})
        if p == "/api/runs":
            verb = b.get("verb")
            if not isinstance(verb, str) or verb not in catalog.CATALOG:
                raise Problem(400, f"unknown verb {verb!r}")
            if not isinstance(b.get("job"), dict):
                raise Problem(400, "job must be an object")
            for k, t in (("request", str), ("stated", list), ("why", dict), ("units", dict)):
                if b.get(k) is not None and not isinstance(b[k], t):
                    raise Problem(400, f"{k} has the wrong type")
            if b.get("parent") and not runs.root_of(b["parent"]):
                raise Problem(400, "no such parent run")
            b["job"] = {k: v for k, v in b["job"].items() if v is not None}      # null lets go of a size that was held
            ready = fixes.adopt(b["parent"], verb, b["job"], {k: b[k] for k in ("request", "stated", "why") if k in b}) if b.get("parent") else None
            if not ready and b.get("parent") and verb in ("vest", "skirt"):          # the sizes that were only assumed follow the ones that changed, before anything runs
                was = runs._obj(os.path.join(runs.root_of(b["parent"]), "app.json"))
                b["job"], b["why"] = garment_cues.follow(verb, b["job"], b.get("why") or {}, was.get("job") or {}, words.length_unit(verb, b.get("request")))
            if ready:      # the fix search already made exactly this part
                return self._send(201, runs.info(ready))
            up = runs._obj(os.path.join(runs.root_of(b.get("parent")) or "", "app.json")) if b.get("parent") else {}
            b["units"] = units.stored(verb, up, b.get("request"), b.get("units"))
            old = None if b.get("again") else runs.find_same(verb, b["job"], b.get("parent"), b.get("stated"))
            if old:      # solved before with these numbers: that version is the answer
                return self._send(201, {**runs.info(old), "about": runs.about(verb), "reused": True})
            rid, _ = runs.new_run(catalog.CATALOG[verb]["module"], verb, b["job"], request=b.get("request"), parent=b.get("parent"), stated=b.get("stated") or [], why=b.get("why") or {}, units=b["units"], title=catalog.of(verb, b["job"])["title"], **({"reader": reader.SAYS + (f" {reader.UNTESTED}" if not reader.command() else "")} if (b["job"].get("spec") or {}).get("read_by") == "language model" else {}))
            self.server.pool.submit(rid)
            return self._send(201, {**runs.info(rid), "about": runs.about(verb), "plan": runs.plan(verb), **({"job": b["job"], "why": b.get("why") or {}} if verb in ("vest", "skirt") else {})})
        if p == "/api/preview":
            root = runs.root_of(b.get("base"))
            if not root:
                raise Problem(404, "no such run")
            if b.get("verb") != runs._read(os.path.join(root, "app.json"), {}).get("verb") or not isinstance(b.get("job"), dict):
                raise Problem(400, "send the run's own verb and a job object")
            return self._send(200, self.server.preview.ask(root, b["verb"], {k: v for k, v in b["job"].items() if not k.startswith("_")}))
        seg = p.split("/")[2:]
        if len(seg) == 3 and seg[0] == "runs" and seg[2] == "cancel" and runs.root_of(seg[1]):
            ok = self.server.pool.cancel(seg[1])
            if not ok and runs.info(seg[1])["status"] in runs.LIVE:
                raise Problem(409, "An agent started this run, so it can only be stopped there.")
            return self._send(200, {"cancelled": ok})
        if len(seg) == 3 and seg[0] == "runs" and seg[2] == "units" and runs.root_of(seg[1]):          # the same part, read in inches or in millimetres: nothing is worked out again
            if b.get("system") not in ("in", "mm"):
                raise Problem(400, "send system: in or mm")
            first = runs.info(seg[1])["root"]
            for i in [runs.info(seg[1]), *(i for i in runs.listing() if i["root"] == first and i["id"] != seg[1])]:          # and its other versions, which it is compared with
                if i["system"] != b["system"] and i["status"] not in runs.LIVE:
                    root = runs.root_of(i["id"])
                    runs.set_state(root, **units.switched(runs._obj(os.path.join(root, "app.json")), b["system"]))
            return self._send(200, runs.info(seg[1]))
        if len(seg) in (3, 4) and seg[0] == "runs" and seg[2] == "howto" and runs.root_of(seg[1]):
            root = runs.root_of(seg[1])
            self._howto(seg[1], root)
            if seg[3:] == ["cancel"]:
                return self._send(200, {"cancelled": self.server.maker.stop(seg[1])})
            if len(seg) == 3:
                return self._send(201, self.server.maker.start(seg[1], root, again=b.get("again") is True, way=b.get("way")))
        if len(seg) == 3 and seg[0] == "runs" and seg[2] == "thumb" and runs.root_of(seg[1]):
            try:
                data = base64.b64decode(str(b.get("image", "")).split(",", 1)[-1], validate=True)
            except ValueError:
                raise Problem(400, "image must be base64, or a data: address") from None
            if len(data) > MAX_THUMB:
                raise Problem(413, "too large for a small picture")
            if not runs.set_thumb(runs.root_of(seg[1]), data):
                raise Problem(400, "send a png, jpg or webp")
            return self._send(201, {"thumb": True})
        raise Problem(404, "no such route")

    def _shown(self, p, text):
        """a request that was read, with the unit each value of it is said in: a value nobody typed is in the system of those that were"""
        if p.get("verb") and not p.get("refused") and not p.get("inputs"):
            why = {a["key"]: a["why"] for a in p.get("assumed") or []}
            job = {**{a["key"]: a["value"] for a in p.get("assumed") or [] if a.get("value") is not None}, **(p.get("job") or {})}
            ins = units.put(catalog.inputs_for(p["verb"], job, [k for k in p.get("job") or {} if k not in why], why), units.of_run({"verb": p["verb"], "request": text, "job": job, "units": p.get("units") or {}}))
            p["show"] = {i["key"]: {k: i[k] for k in ("show_unit", "typed") if i.get(k)} for i in ins}
        return p

    def _howto(self, rid, root):
        got = self.server.maker.get(rid, root)
        if got is None:
            raise Problem(409, "How to make it is only worked out for a part made from one piece that passes its checks.")
        return got

    def _events(self, rid, root):
        """server-sent events: every log line of the run as it lands (and `progress`, the same in plain words), one `done` as soon as the verdict is in, then
        a `sim` for each simulation as it finishes and one `end`. A listener may leave at `done`.
        Each log line's id is its place in the log, so a browser that reconnects (Last-Event-ID) gets the rest and nothing twice."""
        self.send_response(200)
        for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("Connection", "close")):
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        again = self.headers.get("Last-Event-ID") or ""
        pos, last, log = int(again) if re.fullmatch(r"[0-9]{1,15}", again) else 0, time.time(), os.path.join(root, "out", "log.jsonl")
        state, told, sent, after = None, None, set(), None
        while not self.server.closing:
            i = runs.info(rid)
            if i is None:
                return
            changed, state = i["status"] != state, i["status"]
            moved, after = i.get("after") != after, i.get("after")          # the line before it got shorter
            if moved and not changed and state in runs.LIVE:
                self._ev("state", i)
            if changed and state in runs.LIVE:
                self._ev("state", i)
                if told is None:
                    told = progress.Progress(i["verb"], units.of_run(runs._obj(os.path.join(root, "app.json"))))
                    self._ev("progress", told.start())
            if os.path.exists(log):
                with open(log, "rb") as f:
                    f.seek(pos)
                    chunk = f.read()
                if state in runs.LIVE:  # a line still being written waits; of a stopped run it is all there will be
                    chunk = chunk[:chunk.rfind(b"\n") + 1]
                for line in chunk.splitlines(True):
                    pos += len(line)
                    line = line.decode(errors="replace").strip("\r\n")
                    self._ev("log", line, pos)
                    p = told and told.feed(line)
                    if p:
                        self._ev("progress", p)
                    if line.find('"ev": "drape_start"') > 0 or line.find('"ev": "frame"') > 0 or line.find('"ev": "progress"') > 0 or line.find('"ev": "shape"') > 0:  # the live drape (garment/block_skin.py)
                        r = json.loads(line)
                        ev = r.pop("ev")
                        if ev == "drape_start":          # what the cloth looks like, so it falls as leather and not as a white sheet
                            r.update(runs._obj(os.path.join(root, "view", "cloth.json")))
                        self._ev(ev, r)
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

    def _ev(self, name, data, at=None):
        text, where = data if isinstance(data, str) else dumps(data), "" if at is None else f"id: {at}\n"
        self.wfile.write(f"event: {name}\n{where}data: {text}\n\n".encode())
        self.wfile.flush()

    def _zip(self, rid, root):
        v = runs._obj(os.path.join(root, "view", "view.json"))
        if not v:
            raise Problem(409, "the run has not finished")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, path in handover.packed(root, v):
                src = inside(root, *path.split("/"))
                page = json.dumps(runs._obj(src).get("job", {}), indent=1) if path == "app.json" else handover.own(root, src) if src else None
                if page is not None:
                    z.writestr(name, page)
                elif src:
                    z.write(src, name)
        self._send(200, buf.getvalue(), "application/zip", Content_Disposition=attach(handover.zip_name(v, runs.info(rid))))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    allow_reuse_address = os.name != "nt"  # on Windows that would let two servers share a port

    def __init__(self, addr, workers=None, key=None):
        if ":" in addr[0]:
            self.address_family = socket.AF_INET6
        super().__init__(addr, Handler)
        self.key, self.instance, self.closing, self.pool = key, secrets.token_hex(8), False, runs.Pool(workers)
        self.preview = preview.Previewer()
        self.fixer = fixes.Fixer(self.pool._spawn)
        self.maker = howto.Maker(self.pool._spawn)

    def server_bind(self):  # HTTPServer's own looks up the machine's name, which can take seconds on a Mac
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)

    def close(self):
        self.closing = True
        self.shutdown()
        self.fixer.close()
        self.maker.close()
        self.pool.close()
        self.preview.close()
        self.server_close()


def _stop(*_):
    raise KeyboardInterrupt


def main(argv=None):
    ap = argparse.ArgumentParser(prog="phlasma app", description="Open PHLASMA in your browser. Runs on this machine only.")
    ap.add_argument("--port", type=int, default=8760)
    ap.add_argument("--host", default="127.0.0.1", help="another address needs the key printed at start")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--no-open", action="store_true", help="don't open the browser")
    ap.add_argument("--background", action="store_true", help="start it without keeping this terminal (the app icon does this)")
    ap.add_argument("--stop", action="store_true", help="close the one that is running")
    a = ap.parse_args(argv)
    try:
        if a.stop:
            print("PHLASMA is closed." if instance.stop() else "PHLASMA was not running.")
            return 0
        if a.background:
            w = instance.start("--port", str(a.port), "--host", a.host, *(["--workers", str(a.workers)] if a.workers else []))
            return _already(w, a)
        lock = instance.claim()
        if not lock:
            w = instance.wait(15)
            if w:
                return _already(w, a)
            print("PHLASMA is already running but does not answer. Close it with: phlasma app --stop, or end its process.")
            return 4
        key = None if a.host in LOOP else instance.kept_key()
    except (OSError, RuntimeError) as e:
        print(e if isinstance(e, RuntimeError) else f"PHLASMA can't use its folder {runs.home()}: {e}")
        return 4
    for port in range(a.port, a.port + 20):
        try:
            s = Server((a.host, port), a.workers, key)
            break
        except OSError as e:
            if e.errno not in (errno.EADDRINUSE, errno.EACCES):
                print(f"This machine can't serve at {a.host}: {e.strerror or e}")
                return 4
    else:
        print(f"no free port from {a.port} to {a.port + 19}")
        return 4
    w = {"host": a.host, "port": port, "pid": os.getpid(), "key": key, "instance": s.instance}
    try:
        for sig in ("SIGTERM", "SIGHUP"):  # closing the terminal or stopping the service ends the runs in order
            if hasattr(signal, sig) and threading.current_thread() is threading.main_thread():
                signal.signal(getattr(signal, sig), _stop)
        instance.private("window.json", json.dumps(w))
        print("\n".join([f"PHLASMA is open at {instance.address(w)}", f"Runs are kept in {runs.runs_dir()}", *instance.missing(), "Press Ctrl+C to stop."]), flush=True)
        if not a.no_open:
            threading.Timer(0.4, webbrowser.open, (instance.address(w),)).start()
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as e:
        print(f"PHLASMA can't use its folder {runs.home()}: {e}")
        return 4
    finally:
        s.closing = True
        s.fixer.close()
        s.maker.close()
        s.pool.close()
        s.preview.close()
        s.server_close()
        lock.close()
    return 0


def _already(w, a):
    if a.host != w["host"] and a.host not in LOOP:
        print(f"PHLASMA is already running at {instance.address(w, key=False)}. Close it first: phlasma app --stop")
        return 4
    print(f"PHLASMA is open at {instance.address(w)}")
    if not a.no_open:
        webbrowser.open(instance.address(w))
    return 0
