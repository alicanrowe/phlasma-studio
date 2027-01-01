"""The one open window of this machine: where it is, whether it really is ours, starting it in the background and stopping it.

<home>/window.lock   held by the running server; <home>/window.json   its address, process and (when it has one) key, readable by the owner only."""
import http.client
import importlib.util
import json
import os
import secrets
import signal
import socket
import subprocess
import time

from . import runs


def _file(name):
    return os.path.join(runs.home(), name)


def private(name, text):
    """write a small file only the owner can read"""
    tmp = _file(f"{name}.{os.getpid()}.tmp")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(text)
    os.replace(tmp, _file(name))


def claim():
    """-> the held lock when no other server runs for this home, else None"""
    runs.runs_dir()
    f = open(_file("window.lock"), "a")
    try:
        runs._lock(f, True)
        return f
    except OSError:
        f.close()
        return None


def kept_key():
    """the key for a server others can reach: made once, so the address keeps working after a restart"""
    try:
        with open(_file("key")) as f:
            k = f.read().strip()
    except OSError:
        k = ""
    if len(k) < 32:
        k = secrets.token_urlsafe(24)
        private("key", k)
    return k


def address(w, key=True):
    """the address to open. A server on every interface is named by this machine's name"""
    host = {"0.0.0.0": socket.gethostname(), "::": socket.gethostname()}.get(w["host"], w["host"])  # nosec B104 - a comparison, nothing binds here
    return f"http://{'[' + host + ']' if ':' in host else host}:{w['port']}/" + (f"?key={w['key']}" if key and w.get("key") else "")


def running(timeout=5):
    """window.json when the server it names answers and says it is that one, else None"""
    w = runs._obj(_file("window.json"))
    if not w.get("instance"):
        return None
    c = http.client.HTTPConnection({"0.0.0.0": "127.0.0.1", "::": "::1"}.get(w["host"], w["host"]), w["port"], timeout=timeout)  # nosec B104
    try:
        c.request("GET", "/api/app", headers={"Authorization": f"Bearer {w.get('key') or ''}"})
        r = json.loads(c.getresponse().read(100_000))
        return w if r.get("instance") == w["instance"] else None
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return None
    finally:
        c.close()


def wait(seconds=30, alive=lambda: True):
    end = time.time() + seconds
    while time.time() < end:
        w = running()
        if w:
            return w
        if not alive():
            return running()
        time.sleep(0.15)
    return None


def start(*args):
    """open the window's server in the background, or find the one already there; -> window.json. RuntimeError says why not"""
    w = running()
    if w:
        return w
    runs.runs_dir()
    cmd, env = runs.command("app", "--no-open", *args)
    how = {"start_new_session": True} if os.name == "posix" else {"creationflags": 0x08000000 | 0x00000200}  # no console window, own group
    private("window.log", "")
    with open(_file("window.log"), "a") as log:
        p = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=runs.home(), **how)
    w = wait(alive=lambda: p.poll() is None)
    if w:
        return w
    with open(_file("window.log")) as f:
        last = ([x.strip() for x in f if x.strip()] or ["it did not answer in time"])[-1]
    raise RuntimeError(f"PHLASMA could not start: {last}")


def stop():
    """ask the running server to close; -> True when there was one"""
    w = running()
    if not w:
        return False
    os.kill(w["pid"], signal.SIGTERM)
    for _ in range(100):
        f = claim()
        if f:
            f.close()
            return True
        time.sleep(0.1)
    return False


def missing():
    """what this install can't do, in plain sentences"""
    def has(m):
        return importlib.util.find_spec(m) is not None
    return ([] if has("build123d") else ["Parts can't be made here: the CAD kernel (build123d) is not installed."]) + \
           ([] if has("netgen") and has("meshio") else ["Stress maps are unavailable here: the mesher (netgen-mesher) is not installed. Everything else works."])
