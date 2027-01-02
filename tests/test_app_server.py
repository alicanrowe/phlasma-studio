"""The window's server: what it refuses, what it must never lose, and what happens when things die.

Most tests use a stand-in worker (same process model and files, a toy verb instead of the CAD kernel), so they take milliseconds."""
import errno
import http.client
import io
import json
import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
import zipfile

import pytest

from phlasma.app import instance, runs, server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JSON = {"Content-Type": "application/json"}
WORKER = textwrap.dedent('''
    import os, sys, threading, time
    from phlasma.app import runs, view, worker
    from phlasma.core import cli
    def toy(job, out, log, **opts):
        with open(os.path.join(out, "pid"), "w") as f: f.write(str(os.getpid()))
        for i in range(job.get("lines", 0)): log("line", i=i)
        if job.get("crash"): os._exit(7)
        time.sleep(job.get("sleep", 0))
        if job.get("link"): os.symlink(job["link"], os.path.join(out, "leak.step"))
        with open(os.path.join(out, "part.step"), "w") as f: f.write("solid")
        return {"checks": {}, "metrics": {"x": float("nan")}}
    view._step_parts = view._design_parts = lambda *a: []  # the toy has no CAD to draw
    cli.verbs = lambda m: {"spring": toy}
    root = sys.stdin.readline().strip()
    if root:
        threading.Thread(target=worker._quit_with_parent, daemon=True).start()
        runs.hold(root)
        worker.work(root)
''')


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path / "home"))
    (tmp_path / "toy.py").write_text(WORKER)
    monkeypatch.setattr(runs, "command", lambda *a: ([sys.executable, str(tmp_path / "toy.py")], {**os.environ, "PYTHONPATH": ROOT}))
    return tmp_path / "home"


def serve(**kw):
    s = server.Server(("127.0.0.1", 0), **{"workers": 1, **kw})
    threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
    return s


@pytest.fixture
def app(home):
    s = serve()
    yield s
    s.close()


def ask(s, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=20)
    c.request(method, path, json.dumps(body) if isinstance(body, dict) else body, headers if headers is not None else (JSON if method == "POST" else {}))
    r = c.getresponse()
    b = r.read()
    c.close()
    return r.status, (json.loads(b) if "json" in r.headers["Content-Type"] else b), r.headers


def start(s, **job):
    code, i, _ = ask(s, "POST", "/api/runs", {"verb": "spring", "job": job, "again": True})
    assert code == 201, i
    return i["id"]


def until(fn, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    raise AssertionError("timed out")


def ended(rid):
    until(lambda: runs.info(rid)["status"] not in runs.LIVE and not runs.held(runs.root_of(rid)))
    return runs.info(rid)


def events(s, rid, **h):
    """[(name, id, data)] to the end of the stream"""
    out = []
    for block in ask_raw(s, f"/api/runs/{rid}/events", h).split("\n\n"):
        d = dict(x.split(": ", 1) for x in block.splitlines() if ": " in x and not x.startswith(":"))
        if d:
            out.append((d["event"], d.get("id"), json.loads(d["data"])))
    return out


def ask_raw(s, path, h):
    c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=30)
    c.request("GET", path, headers=h)
    return c.getresponse().read().decode()


# ---- who may ask, and for what

def test_paths_cannot_leave_the_run_or_the_page(app, tmp_path):
    rid = start(app)
    ended(rid)
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    os.symlink(secret, os.path.join(runs.root_of(rid), "out", "link"))
    os.symlink(tmp_path, os.path.join(runs.root_of(rid), "out", "dir"))
    f = f"/api/runs/{rid}/files/"
    assert ask(app, "GET", f + "out/part.step")[1] == b"solid"
    for p in ("../../../secret.txt", "%2e%2e/%2e%2e/%2e%2e/secret.txt", "..%2f..%2f..%2fsecret.txt", "out/link", "out/dir/secret.txt", "/etc/passwd", "%2fetc%2fpasswd", "out/%00", "out", "", "out/..%5c..%5csecret.txt"):
        assert ask(app, "GET", f + p)[0] == 404, p
    for p in ("/../server.py", "/%2e%2e/server.py", "/..%2f..%2fserver.py", "/fonts/../../server.py", "/%2fetc%2fpasswd.txt", "/x%00.js"):
        assert ask(app, "GET", p)[0] == 404, p
    for r in ("..", "%2e%2e", "260101-000000-00000g", rid + "%0a", "x/../" + rid):
        assert ask(app, "GET", f"/api/runs/{r}/view")[0] == 404, r
    assert ask(app, "GET", "/anything")[0] == 200  # the page's own addresses


def test_only_this_machines_names_are_answered(app):
    for h in ("evil.example", "evil.example:8760", "127.0.0.1.evil.example", "localhost.evil.example:80", "", "[::2]:1"):
        assert ask(app, "GET", "/api/runs", headers={"Host": h})[0] == 403, h
    for h in ("localhost", "LOCALHOST:1", "127.0.0.1:99", "[::1]", "[::1]:8760"):
        assert ask(app, "GET", "/api/runs", headers={"Host": h})[0] == 200, h


def test_changes_only_from_our_own_page(app):
    here = f"127.0.0.1:{app.server_port}"
    body = {"verb": "spring", "job": {}}
    for o in ("http://evil.example", "null", "http://127.0.0.1:1", f"http://{here}.evil.example"):
        assert ask(app, "POST", "/api/runs", body, {**JSON, "Origin": o})[0] == 403, o
    for t in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data", "", "application/jsonp"):
        assert ask(app, "POST", "/api/runs", body, {"Content-Type": t})[0] == 415, t
    assert runs.listing() == []
    assert ask(app, "POST", "/api/runs", body, {"Content-Type": "application/json; charset=utf-8", "Origin": f"http://{here}"})[0] == 201


def test_bad_bodies_get_an_answer(app):
    for b in ("{", "[]", "1", "[" * 100_000, '{"verb": ["spring"], "job": {}}', '{"verb": "nope", "job": {}}', '{"verb": "spring"}', '{"verb": "spring", "job": {}, "parent": 7}', '{"verb": "spring", "job": {}, "stated": 3}', '{"verb": "spring", "job": {}, "why": []}'):
        code, a, _ = ask(app, "POST", "/api/runs", b)
        assert code == 400 and a["error"], b[:60]
    code, a, _ = ask(app, "POST", "/api/parse", b"x" * (server.MAX_BODY + 1))
    assert (code, a["error"]) == (413, "too large")
    for h in ("Content-Length: -1", "Content-Length: many", "Transfer-Encoding: chunked"):
        assert raw(app, f"POST /api/parse HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n{h}\r\n\r\n").startswith("HTTP/1.1 411"), h


def raw(s, text):
    with socket.create_connection(("127.0.0.1", s.server_port), timeout=10) as c:
        c.sendall(text.encode())
        b = b""
        while True:
            d = c.recv(65536)
            if not d:
                return b.decode()
            b += d


def test_a_refused_body_is_never_read_as_a_request(app):
    inner = "GET /api/catalog HTTP/1.1\r\nHost: localhost\r\n\r\n"
    a = raw(app, f"POST /api/runs HTTP/1.1\r\nHost: localhost\r\nContent-Type: text/plain\r\nContent-Length: {len(inner)}\r\n\r\n{inner}")
    assert a.startswith("HTTP/1.1 415") and a.count("HTTP/1.1") == 1
    two = raw(app, "POST /api/parse HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}GET /api/runs HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
    assert two.count("HTTP/1.1 200") == 2  # while a good one keeps the connection


def test_another_address_needs_the_key(home):
    s = serve(key="k" * 32)
    try:
        for h in ({}, {"Cookie": "phlasma_key=no"}, {"Authorization": "Bearer no"}, {"Cookie": "phlasma_key=\xe9"}):
            for p in ("/", "/api/runs", "/api/app"):
                assert ask(s, "GET", p, headers=h)[0] == 401, (h, p)
        assert ask(s, "POST", "/api/runs", {"verb": "spring", "job": {}})[0] == 401
        code, _, h = ask_plain(s, "/?key=" + "k" * 32)
        assert code == 303 and h["Location"] == "/" and "HttpOnly" in h["Set-Cookie"] and "SameSite=Strict" in h["Set-Cookie"]
        c = {"Cookie": h["Set-Cookie"].split(";")[0], "Host": "tower"}
        assert ask(s, "GET", "/api/runs", headers=c)[0] == 200
        assert ask(s, "GET", "/api/runs", headers={"Authorization": "Bearer " + "k" * 32})[0] == 200
        assert ask(s, "POST", "/api/runs", {"verb": "spring", "job": {}}, {**JSON, **c, "Origin": "http://evil.example"})[0] == 403
    finally:
        s.close()


def ask_plain(s, path):
    c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=10)
    c.request("GET", path)
    r = c.getresponse()
    return r.status, r.read(), r.headers


# ---- events

def test_events_carry_every_line_once_and_resume(app):
    rid = start(app, lines=3000, sleep=0.3)
    e = events(app, rid)
    lines = [(i, d) for n, i, d in e if n == "log"]
    assert [d["i"] for _, d in lines if d["ev"] == "line"] == list(range(3000))
    assert [d["ev"] for _, d in lines[-2:]] == ["done", "drawing"] and [n for n, *_ in e[-2:]] == ["done", "end"] and e[-2][2]["status"] == "done"
    assert [d["status"] for n, _, d in e if n == "state"][-1] == "done"
    rest = [d for n, _, d in events(app, rid, **{"Last-Event-ID": lines[999][0]}) if n == "log"]
    assert rest == [d for _, d in lines[1000:]]


def test_half_a_last_line_of_a_dead_run_is_still_sent(app):
    rid = start(app)
    ended(rid)
    with open(os.path.join(runs.root_of(rid), "out", "log.jsonl"), "a") as f:
        f.write('{"ev": "cut"}')
    assert [d for n, _, d in events(app, rid) if n == "log"][-1] == {"ev": "cut"}


def test_a_reader_that_leaves_costs_nothing(app):
    rid = start(app, lines=2000, sleep=1)
    n = threading.active_count()
    for _ in range(5):
        c = socket.create_connection(("127.0.0.1", app.server_port))
        c.sendall(f"GET /api/runs/{rid}/events HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
        c.recv(100)
        c.close()
    assert ended(rid)["status"] == "done"
    until(lambda: threading.active_count() <= n)


def test_closing_the_server_ends_streams_and_marks_runs(home):
    s = serve()
    a, b = start(s, sleep=60), start(s, sleep=60)
    until(lambda: runs.info(a)["status"] == "running")
    got = []
    t = threading.Thread(target=lambda: got.append(ask_raw(s, f"/api/runs/{a}/events", {})))
    t.start()
    time.sleep(0.3)
    s.close()
    t.join(5)
    assert not t.is_alive() and "event: state" in got[0]
    assert [(runs.info(r)["status"], runs.info(r)["error"]) for r in (a, b)] == [("cancelled", runs.STOPPED)] * 2


# ---- the pool

def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return False


def test_stop_while_waiting_and_while_running(app):
    a, b, c = start(app, sleep=60), start(app), start(app)
    pid = int(until(lambda: runs._read(os.path.join(runs.root_of(a), "out", "pid"))))
    assert [runs.info(x)["status"] for x in (a, b, c)] == ["running", "queued", "queued"]
    assert ask(app, "POST", f"/api/runs/{b}/cancel", {})[1] == {"cancelled": True}
    assert ask(app, "POST", f"/api/runs/{a}/cancel", {})[1] == {"cancelled": True}
    assert runs.info(a)["status"] == runs.info(b)["status"] == "cancelled" and gone(pid)
    assert ended(c)["status"] == "done" and runs.info(a)["status"] == "cancelled"
    assert not os.path.exists(os.path.join(runs.root_of(b), "out", "run.json"))
    assert ask(app, "POST", f"/api/runs/{a}/cancel", {})[1] == {"cancelled": False}


def test_runs_go_in_order_on_warm_workers(app):
    until(lambda: app.pool.spare)
    warm = app.pool.spare.pid
    ids = [start(app, sleep=0.05) for _ in range(5)]
    for i in ids:
        ended(i)
    began = [runs._read(os.path.join(runs.root_of(i), "app.json"))["started"] for i in ids]
    assert began == sorted(began)
    assert runs._read(os.path.join(runs.root_of(ids[0]), "out", "pid")) == warm  # the one that was waiting, not a new one


def test_a_worker_that_dies_is_reported_and_the_next_run_goes_on(app):
    a, b = start(app, crash=True, lines=2), start(app)
    i = ended(a)
    assert i["status"] == "error" and "worker stopped" in i["error"]
    assert ask(app, "GET", f"/api/runs/{a}/view")[1]["error"] == i["error"]
    assert ended(b)["status"] == "done"
    until(lambda: app.pool.spare).kill()  # the warm one dies while it waits
    assert ended(start(app))["status"] == "done"


def test_a_run_folder_removed_while_waiting_does_not_stop_the_pool(app):
    import shutil
    a, b = start(app, sleep=0.5), start(app)
    shutil.rmtree(runs.root_of(b))
    c = start(app)
    assert ended(c)["status"] == "done" and ended(a)["status"] == "done"
    assert ask(app, "GET", f"/api/runs/{b}")[0] == 404


def test_a_full_disk_is_said_and_survived(app, monkeypatch):
    real = runs._write

    def full(path, obj):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(runs, "_write", full)
    code, a, _ = ask(app, "POST", "/api/runs", {"verb": "spring", "job": {}})
    assert code == 507 and "disk is full" in a["error"]
    monkeypatch.setattr(runs, "_write", real)
    rid = start(app, sleep=0.3)
    until(lambda: rid in app.pool.live)
    monkeypatch.setattr(runs, "_write", full)
    q = runs.root_of(rid)
    app.pool.cancel(rid)
    assert runs.info(rid)["status"] == "cancelled" and not runs.held(q)  # its file still says running, but nobody holds it
    monkeypatch.setattr(runs, "_write", real)
    assert ended(start(app))["status"] == "done"


# ---- what is on disk

def test_runs_left_by_a_dead_server_read_as_stopped(home, tmp_path):
    code = "import os,signal,time\nfrom phlasma.app import runs\nq=runs.Pool(1)\nrunning=runs.new_run('cad','spring',{'sleep':60})[0]\nwaiting=runs.new_run('cad','spring',{})[0]\n" \
           "q.submit(running);q.submit(waiting)\nwhile not os.path.exists(runs.root_of(running)+'/out/pid'): time.sleep(.02)\ntime.sleep(.1)\nprint(open(runs.root_of(running)+'/out/pid').read(),running,waiting,flush=True)\nos.kill(os.getpid(),signal.SIGKILL)"
    patch = f"import os,sys\nfrom phlasma.app import runs\nruns.command=lambda *a:([sys.executable,{str(tmp_path / 'toy.py')!r}],dict(os.environ))\n"
    p = subprocess.run([sys.executable, "-c", patch + code], capture_output=True, text=True, timeout=60, env={**os.environ, "PYTHONPATH": ROOT})
    pid, a, b = p.stdout.split()
    until(lambda: gone(int(pid)))  # the worker does not outlive its server
    assert runs._read(os.path.join(runs.root_of(a), "app.json"))["state"] == "running"
    s = serve()
    try:
        assert {i["id"]: i["status"] for i in ask(s, "GET", "/api/runs")[1]} == {a: "cancelled", b: "cancelled"}
        assert [n for n, *_ in events(s, a)] == ["state", "done", "end"]
        assert ask(s, "GET", f"/api/runs/{a}/view")[1]["error"] == runs.STOPPED
    finally:
        s.close()


def test_the_same_numbers_open_the_version_that_has_them(app):
    def post(job, **kw):
        return ask(app, "POST", "/api/runs", {"verb": "spring", "job": job, **kw})[1]
    a = start(app, force_n=40)
    ended(a)
    assert post({"force_n": 40.0, "min_id_mm": 0})["id"] == a and post({"force_n": 40}, stated=["force_n"])["id"] != a          # a default said out loud is the same job; one that was asked for and not assumed is not
    b = post({"force_n": 50}, parent=a)
    assert not b.get("reused") and post({"force_n": 50}, parent=a)["id"] == b["id"]          # asked twice while it is still being worked out
    ended(b["id"])
    again, back = post({"force_n": 50}, parent=a), post({"force_n": 40}, parent=b["id"])
    assert (again["id"], again["reused"], again["version"]) == (b["id"], True, 2) and back["id"] == a and back["version"] == 1
    c = post({"force_n": 50}, parent=a, again=True)["id"]
    ended(c)
    assert c != b["id"] and runs.version(c) == 2 and runs.info(c)["root"] == a and [i["id"] for i in runs.listing() if i["root"] == a] == [b["id"], a]          # made again all the same: one line in the list


def test_broken_files_do_not_break_the_list(app):
    good, bad, odd = (start(app, force_n=n) for n in (40, 41, 42))
    for r in (good, bad, odd):
        ended(r)
    with open(os.path.join(runs.root_of(bad), "app.json"), "w") as f:
        f.write('{"id": ')
    with open(os.path.join(runs.root_of(odd), "app.json"), "w") as f:
        f.write("[1]")
    for r in (bad, odd):
        with open(os.path.join(runs.root_of(r), "view", "view.json"), "w") as f:
            f.write("nope")
        with open(os.path.join(runs.root_of(r), "out", "run.json"), "w") as f:
            f.write("{")
    got = {i["id"]: i for i in ask(app, "GET", "/api/runs")[1]}
    assert got[good]["status"] == "done" and got[bad]["status"] == got[odd]["status"] == "error" and "read" in got[bad]["error"]
    for p in ("", "/view", "/job.json"):
        assert ask(app, "GET", f"/api/runs/{bad}{p}")[0] == 200
    assert ask(app, "GET", f"/api/runs/{bad}/export.zip")[0] == 409


def test_reading_while_writing_never_sees_half_a_file(home):
    rid, root = runs.new_run("cad", "spring", {"x": "y" * 20000})
    stop = time.time() + 1.5
    n = [0]

    def write():
        while time.time() < stop:
            n[0] += 1
            runs.set_state(root, n=n[0])
    t = threading.Thread(target=write)
    t.start()
    while time.time() < stop:
        assert runs._read(os.path.join(root, "app.json"))["id"] == rid
        assert runs.info(rid)["status"] == "queued"
    t.join()
    assert not [f for f in os.listdir(root) if f.endswith(".tmp")]


def test_view_has_no_nan_and_a_missing_view_is_made_when_asked_for(app):
    rid = start(app)
    ended(rid)
    p = os.path.join(runs.root_of(rid), "view", "view.json")
    v = runs._read(p)
    os.remove(p)
    runs.set_state(runs.root_of(rid), state="running")  # what an agent's run looks like when it left before the drawing was made
    assert ask(app, "GET", f"/api/runs/{rid}")[1]["status"] == "done"
    assert ask(app, "GET", f"/api/runs/{rid}/view")[1]["status"] in ("running", "done")
    until(lambda: os.path.exists(p))
    runs._write(p, {**v, "seconds": float("nan")})
    assert b"NaN" not in ask_plain(app, f"/api/runs/{rid}/view")[1] and ask(app, "GET", f"/api/runs/{rid}/view")[1]["seconds"] is None


def test_zip_holds_the_job_and_every_file_and_nothing_from_outside(app, tmp_path):
    (tmp_path / "secret").write_text("secret")
    rid = start(app, force_n=40, link=str(tmp_path / "secret"))
    ended(rid)
    code, b, h = ask(app, "GET", f"/api/runs/{rid}/export.zip")
    z = zipfile.ZipFile(io.BytesIO(b))
    assert code == 200 and z.testzip() is None and h["Content-Disposition"] == 'attachment; filename="Compression spring, force 40 N, deflection 15 mm.zip"'
    assert sorted(z.namelist()) == ["1 Send to a shop/part-solid.step", "More formats/job.json"]
    assert json.loads(z.read("More formats/job.json"))["force_n"] == 40
    h = ask(app, "GET", f"/api/runs/{rid}/files/out/part.step?download")[2]
    assert h["Content-Disposition"] == 'attachment; filename="part.step"'


# ---- one window per home, for real

def phlasma(*a, home, **kw):
    return subprocess.Popen([sys.executable, "-m", "phlasma", *a], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "PHLASMA_APP_HOME": str(home), "PYTHONPATH": ROOT}, **kw)


def test_second_start_opens_the_first_and_stop_closes_it(tmp_path, monkeypatch):
    monkeypatch.setenv("PHLASMA_APP_HOME", str(tmp_path))
    with open(tmp_path / "window.json", "w") as f:  # left by a crash, now some other program's port
        json.dump({"host": "127.0.0.1", "port": 1, "pid": 1, "instance": "old", "key": None}, f)
    a = phlasma("app", "--no-open", "--port", "8790", home=tmp_path)
    try:
        w = instance.wait(20)
        assert w["pid"] == a.pid and os.stat(tmp_path / "window.json").st_mode & 0o077 == 0
        b = phlasma("app", "--no-open", home=tmp_path)
        assert b.communicate(timeout=20)[0].strip() == f"PHLASMA is open at {instance.address(w)}" and b.returncode == 0
        b = phlasma("app", "--no-open", "--host", "0.0.0.0", home=tmp_path)
        assert "already running" in b.communicate(timeout=20)[0] and b.returncode == 4
        rid, root = runs.new_run("cad", "spring", {})
        b = phlasma("app", "--stop", home=tmp_path)
        assert "closed" in b.communicate(timeout=20)[0] and a.wait(5) == 0
        assert instance.running() is None and not instance.stop()
    finally:
        if a.poll() is None:
            a.send_signal(signal.SIGKILL)
        a.communicate()


def test_a_small_picture_is_kept_with_the_run_and_nothing_else_is(app):
    import base64
    rid, root = runs.new_run("cad", "clamp", {})
    runs.release(root)
    path, png = f"/api/runs/{rid}/thumb", b"\x89PNG\r\n\x1a\n" + b"0" * 50
    assert ask(app, "GET", path)[0] == 404
    assert ask(app, "POST", path, {"image": base64.b64encode(b"<svg onload=x>").decode()})[0] == 400 and ask(app, "POST", path, {"image": "???"})[0] == 400
    assert ask(app, "POST", path, {"image": "data:image/png;base64," + base64.b64encode(png).decode()})[0] == 201
    assert ask(app, "GET", path)[0] == 200 and runs.info(rid)["thumb"] is True
    r = ask(app, "POST", "/api/parse", {"verb": "clamp", "key": "opening_mm", "text": "80+15"})
    assert r[0] == 200 and ask(app, "POST", "/api/parse", {"verb": ["x"], "key": "a"})[0] == 400


def test_a_waiting_run_says_what_it_waits_for(home, monkeypatch):
    monkeypatch.setattr(runs, "held", lambda r: True)
    oak = {"spec": {"material": "white_oak", "process": "cnc"}}
    for n, (title, state, job) in enumerate([("Shelf bracket", "running", oak), ("C-clamp", "queued", {}), ("Spur gears", "queued", {})]):
        rid = f"270101-10000{n}-aaaaa{n}"
        os.makedirs(home / "runs" / rid)
        (home / "runs" / rid / "app.json").write_text(json.dumps({"id": rid, "verb": "make" if job else "clamp", "title": title, "state": state, "created": 1000.0 + n, "started": 1000.5 if state == "running" else None, "job": job}))
    one, two, three = (runs.ahead(f"270101-10000{n}-aaaaa{n}", 1000.0 + n) for n in range(3))
    assert one is None and two == {"say": "the oak shelf bracket", "more": 0} and three == {"say": "the oak shelf bracket", "more": 1}
