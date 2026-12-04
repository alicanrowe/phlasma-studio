"""On-prem evidence registry: a small HTTP service (standard library only, no network calls out) where a team submits sealed
evidence records, anyone with a token can fetch, verify and read them, and every request lands in an append-only audit log.

  phlasma assure user_add --set dir=/srv/phlasma --set name=ana --set role=engineer      # prints a token once
  phlasma assure serve    --set dir=/srv/phlasma --set port=8443 --set cert=c.pem --set key=k.pem

Roles: viewer (read), engineer (read + submit), admin (read + submit + audit log). Tokens are stored as SHA-256 only.
A submitted record must carry a valid seal and pass the offline checks that do not need the input files; the server says
plainly that it did not re-hash inputs. Binds 127.0.0.1 unless told otherwise; use TLS (cert/key) beyond localhost.
Not yet: SSO/LDAP, per-design permissions, rate limiting, a security review or pen test.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import report as Rep, verify as Ver

ROLES = {"viewer": 0, "engineer": 1, "admin": 2}
MAX_BODY = 8 * 1024 * 1024
DIGEST = re.compile(r"^[0-9a-f]{64}$")


class Store:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        os.makedirs(os.path.join(self.root, "records"), exist_ok=True)
        self.lock = threading.Lock()

    # users
    def _users(self):
        p = os.path.join(self.root, "users.json")
        return json.load(open(p)) if os.path.exists(p) else {}

    def add_user(self, name, role):
        if role not in ROLES:
            raise ValueError(f"role must be one of {sorted(ROLES)}")
        tok = secrets.token_urlsafe(32)
        with self.lock:
            u = self._users()
            u[name] = dict(role=role, token_sha256=hashlib.sha256(tok.encode()).hexdigest(), created=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
            p = os.path.join(self.root, "users.json")
            with open(p, "w") as f:
                json.dump(u, f, indent=1)
            os.chmod(p, 0o600)
        return tok

    def auth(self, header):
        if not header or not header.startswith("Bearer "):
            return None
        h = hashlib.sha256(header[7:].strip().encode()).hexdigest()
        found = None
        for name, u in self._users().items():  # compare every entry: no early exit on a match
            if hmac.compare_digest(u["token_sha256"], h):
                found = (name, u["role"])
        return found

    # records
    def _path(self, d):
        return os.path.join(self.root, "records", d + ".json")

    def get(self, d):
        if not DIGEST.match(d) or not os.path.exists(self._path(d)):
            return None
        return json.load(open(self._path(d)))

    def put(self, rec, by):
        d = rec["seal"]["digest"]
        with self.lock:
            if os.path.exists(self._path(d)):
                return d, False
            rec = dict(rec, _submitted=dict(by=by, at=time.strftime("%Y-%m-%dT%H:%M:%S%z")))
            with open(self._path(d), "w") as f:
                json.dump(rec, f, indent=1, default=float)
        return d, True

    def all(self):
        out = []
        for f in sorted(os.listdir(os.path.join(self.root, "records"))):
            if f.endswith(".json"):
                out.append(json.load(open(os.path.join(self.root, "records", f))))
        return out

    def audit(self, **row):
        row["t"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with self.lock, open(os.path.join(self.root, "audit.jsonl"), "a") as f:
            f.write(json.dumps(row) + "\n")


def _clean(rec):
    return {k: v for k, v in rec.items() if k != "_submitted"}


def summary(rec):
    s = rec["seal"]
    return dict(digest=s["digest"], design=rec["design"].get("name"), revision=rec["design"].get("revision"), status=rec["status"], counts=rec["counts"],
                sealed_at=s["sealed_at"], signer=s.get("signer"), signed=bool(s.get("signature")), prev_digest=s.get("prev_digest"),
                submitted=rec.get("_submitted"))


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        server_version = "phlasma-registry"
        sys_version = ""

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            b = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, default=float)).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(b)

        def _go(self, method):
            path = self.path.split("?")[0].rstrip("/") or "/"
            if path == "/healthz":
                return self._send(200, {"ok": True})
            who = store.auth(self.headers.get("Authorization"))
            if not who:
                store.audit(user=None, method=method, path=path, code=401, ip=self.client_address[0])
                return self._send(401, {"error": "missing or wrong token"})
            name, role = who
            lvl = ROLES[role]
            code, body, ctype = self._route(method, path, name, lvl)
            store.audit(user=name, role=role, method=method, path=path, code=code, ip=self.client_address[0])
            self._send(code, body, ctype)

        def _route(self, method, path, name, lvl):
            J = "application/json"
            if method == "GET":
                if path == "/v1/records":
                    return 200, [summary(r) for r in store.all()], J
                m = re.match(r"^/v1/records/([0-9a-f]{64})(/verify|/report)?$", path)
                if m:
                    rec = store.get(m.group(1))
                    if not rec:
                        return 404, {"error": "no such record"}, J
                    rec = _clean(rec)
                    if m.group(2) == "/verify":
                        f = Ver.verify(rec, None, prev=store.get(rec["seal"]["prev_digest"]) if rec["seal"].get("prev_digest") else None)
                        return 200, {"accepted": Ver.accepted(f), "findings": f}, J
                    if m.group(2) == "/report":
                        return 200, Rep.to_html(rec, Ver.verify(rec, None)), "text/html"
                    return 200, rec, J
                m = re.match(r"^/v1/designs/([^/]{1,100})$", path)
                if m:
                    rs = [summary(r) for r in store.all() if r["design"].get("name") == m.group(1)]
                    by = {r["digest"]: r for r in rs}
                    kids = {r["prev_digest"]: r for r in rs if r["prev_digest"]}
                    roots = [r for r in rs if not r["prev_digest"] or r["prev_digest"] not in by]
                    chain = []
                    for r in roots:
                        c = r
                        while c:
                            chain.append(c)
                            c = kids.get(c["digest"])
                    return 200, chain, J
                if path == "/v1/audit":
                    if lvl < ROLES["admin"]:
                        return 403, {"error": "admin only"}, J
                    p = os.path.join(store.root, "audit.jsonl")
                    return 200, [json.loads(x) for x in open(p)] if os.path.exists(p) else [], J
                return 404, {"error": "not found"}, J
            if method == "POST" and path == "/v1/records":
                if lvl < ROLES["engineer"]:
                    return 403, {"error": "engineer or admin only"}, J
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > MAX_BODY:
                    return 413, {"error": f"body must be 1..{MAX_BODY} bytes"}, J
                try:
                    rec = json.loads(self.rfile.read(n))
                    if not (isinstance(rec, dict) and isinstance(rec.get("seal"), dict) and rec["seal"].get("digest")):
                        raise ValueError("not a sealed record")
                except Exception:  # noqa: BLE001
                    return 400, {"error": "body must be a sealed evidence record (JSON)"}, J
                f = Ver.verify(rec, None)
                if not Ver.accepted(f):
                    return 422, {"error": "record failed offline verification", "findings": [x for x in f if not x["ok"]]}, J
                d, new = store.put(rec, name)
                return (201 if new else 200), {"digest": d, "stored": new, "note": "input files were not re-hashed here"}, J
            return 404, {"error": "not found"}, J

        def do_GET(self):
            self._go("GET")

        def do_POST(self):
            self._go("POST")
    return H


def make_server(root, host="127.0.0.1", port=8443, cert=None, key=None):
    store = Store(root)
    srv = ThreadingHTTPServer((host, port), make_handler(store))
    if cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    return srv, store
