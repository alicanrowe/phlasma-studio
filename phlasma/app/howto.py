"""How to make a finished part, worked out when someone asks: verb `howto` (cad/howto.py) in a process of its own, for a verified part made from one piece (verb `make`).

<run>/howto/             the verb's own folder: howto.json and the files it names
<run>/howto_state.json   how the asking went: {state, started, steps: [{text, at}], seconds}

It reads the run and writes only these two, so nothing that happens here can change the part, its checks or its status. A changed part is a new run, and has no answer until it is asked for."""
import contextlib
import json
import os
import re
import shutil
import threading
import time
from collections import deque

from . import runs, units
from .runs import _obj, _write

LIVE = ("waiting", "working")
CLOSED = "PHLASMA was closed before this finished."
BROKE = "Something inside PHLASMA broke while this was worked out. The part and its checks are not affected."
WAY = {"laser": "A laser was ruled out", "bend": "Cutting and bending one sheet was ruled out", "cnc3": "A 3-axis mill was ruled out", "print": "Printing was ruled out"}
SPOT = re.compile(r"\bat x (-?[\d.]+), y (-?[\d.]+), z (-?[\d.]+) mm")
INSIDE = ("no STEP given",)          # notes of the verb to itself, about what it chose not to hand to a check


def _state(root):
    return os.path.join(root, "howto_state.json")


def folder(root):
    """where the answer is: the one asked for here, else one the run was made with (`--howto true`); None when there is none"""
    return next((d for d in (os.path.join(root, "howto"), os.path.join(root, "out", "howto")) if _obj(os.path.join(d, "howto.json")).get("result")), None)


def files(root):
    """[(name, path from the run's folder)] of what was worked out, to go into the folder with everything"""
    d = folder(root)
    return [(f["name"], f["path"]) for f in dress(_obj(os.path.join(d, "howto.json")), d, root)["files"]] if d else []


def offered(rid, root):
    """only for a part made from one piece that passed every check and has a solid"""
    i = runs.info(rid)
    step = (_obj(os.path.join(root, "out", "make.json")).get("files") or {}).get("step") if i and i["verb"] == "make" and i["status"] == "verified" else None
    return bool(step) and os.path.isfile(os.path.join(root, "out", os.path.basename(step)))


# ---------------------------------------------------------------- the answer, as the window says it
def _sentence(s):
    """a vendor rule's own words as a sentence"""
    s = re.sub(r"\b(\d+) (\w+)\(s\)", lambda m: f"{m[1]} {m[2]}{'' if m[1] == '1' else 's'}", str(s).strip())
    s = re.sub(r" with `[^`]+`", " from the command line", s)
    s = re.sub(r"\d+\.\d{5,}", lambda m: f"{float(m[0]):.4g}", s)
    return s and s[:1].upper() + s[1:] + ("" if s[-1] in ".!?" else ".")


def _say(s, unit):
    """a sentence with its sizes in the person's own unit, a place on the part as a whole"""
    def place(m):
        got = [units.shown(float(x), "mm", unit.common("mm")) for x in m.groups()]
        return "at x {:g}, y {:g}, z {:g} ".format(*(v for v, _ in got)) + got[0][1]
    s = _sentence(s)
    if isinstance(unit, units.Units) and unit.common("mm"):
        s = SPOT.sub(place, s)          # before the rest, which would change only the last of the three
        return units.say(s, unit)
    return s


def dress(doc, d, root, unit=None):
    """howto.json as the window shows it: sentences, and files with the path the file route takes"""
    at, files = os.path.relpath(d, root).replace(os.sep, "/"), []
    for f in doc.get("files") or []:
        rel = os.path.normpath(str(f.get("path") or ""))
        p = os.path.join(d, rel)
        if os.path.isabs(rel) or rel.split(os.sep)[0] == ".." or not os.path.isfile(p):
            continue
        files.append({"path": f"{at}/{rel.replace(os.sep, '/')}", "name": f["name"], "group": f["group"], "label": f["label"], "about": _sentence(f.get("about") or ""), "size": os.path.getsize(p)})
    m = doc.get("machine") or {}
    return {"state": "done", "result": doc["result"], "because": doc.get("because"), "headline": _say(doc["headline"], unit), "why": [_say(x, unit) for x in doc.get("why") or []],
            "instead": [" ".join([f"{WAY[t['way']]}.", *(_say(x, unit) for x in t.get("why") or [])]) for t in doc.get("tried") or [] if not t["ok"] and t["way"] in WAY and t.get("why") != doc.get("why")],
            "machine": {"name": m["name"], "source": _sentence(m["source"] if m["source"].startswith("assumed") else f"Source: {m['source']}")} if m else None,
            "tools": [{"name": t["name"], "source": "Yours" if t.get("source") == "given" else "Assumed"} for t in doc.get("tools") or []], "by_hand": [_sentence(x) for x in doc.get("by_hand") or []],          # a thread's drill keeps the size it is sold in
            "assumes": [_say(x, unit) for x in [*(doc.get("assumes") or []), *(w for w in doc.get("warnings") or [] if not str(w).startswith(INSIDE))]], "sources": [_sentence(x) for x in doc.get("sources") or []],
            "files": files, "spots": [{"text": _say(s["text"], unit), "at": s["at"]} for s in doc.get("spots") or [] if s.get("at")], "more_spots": doc.get("more_spots") or 0, "suggest": [_say(x, unit) for x in doc.get("suggest") or []],
            "label": _sentence(doc.get("label") or "simulation only, nothing built"), "seconds": doc.get("seconds"), "again": doc.get("because") == "time"}


# ---------------------------------------------------------------- in the worker
def work(root):
    """ask the verb, in this process, writing down each step as it says it"""
    from ..cad.howto import howto
    path, d = _state(root), os.path.join(root, "howto")
    st = {"state": "working", "started": _obj(path).get("started") or time.time(), "steps": []}

    def log(ev, *a, **k):
        if ev == "progress" and k.get("text") and (not st["steps"] or st["steps"][-1]["text"] != k["text"]):
            st["steps"].append({"text": k["text"], "at": time.time()})
            _write(path, st)
    _write(path, st)
    try:
        howto({"run": os.path.join(root, "out")}, d, log)
        st["state"] = "done"
    except Exception as e:  # noqa: BLE001 - it ends here: the part stands as it was
        st.update(state="error", detail=f"{type(e).__name__}: {e}")
        shutil.rmtree(d, ignore_errors=True)
    _write(path, {**st, "seconds": round(time.time() - st["started"], 1)})
    return 0


# ---------------------------------------------------------------- in the server
class Maker:
    """one process for each part asked about, a few at a time; the rest wait in order"""

    def __init__(self, spawn, at_once=2):
        self.spawn, self.at_once, self.live, self.queue, self.lock, self.closed = spawn, at_once, {}, deque(), threading.RLock(), False

    def get(self, rid, root):
        """{state: "none"|"waiting"|"working"|"done"|"stopped"|"error", ...}, or None for a run this isn't offered for"""
        if not offered(rid, root):
            return None
        with self.lock:
            on = rid in self.live or rid in self.queue
        st, d = _obj(_state(root)), folder(root)          # in this order: the answer is there before the state says so
        if d and (not on or st.get("state") == "done"):          # its process may still be closing
            return dress(_obj(os.path.join(d, "howto.json")), d, root, units.of_run(_obj(os.path.join(root, "app.json"))))
        state = st.get("state")
        if state in LIVE and not on:          # whoever was at it is gone
            return {"state": "stopped", "why": CLOSED}
        if state == "done":          # its folder was taken away
            return {"state": "none"}
        if state in LIVE:
            return {"state": state, "started": st.get("started"), "steps": [s["text"] for s in st.get("steps") or []]}
        return {"state": state or "none", **({"why": st.get("why") or BROKE} if state in ("stopped", "error") else {})}

    def start(self, rid, root, again=False):
        """ask, unless it is being worked out or known already; -> the same as get"""
        with self.lock:
            if not self.closed and rid not in self.live and rid not in self.queue and (again or not folder(root)):
                shutil.rmtree(os.path.join(root, "howto"), ignore_errors=True)
                _write(_state(root), {"state": "waiting", "started": time.time(), "steps": []})
                self.queue.append(rid)
                self._next()
        return self.get(rid, root)

    def _next(self):
        """with the lock held: give work to whoever waits, as far as there is room"""
        while self.queue and len(self.live) < self.at_once and not self.closed:
            rid = self.queue.popleft()
            root = runs.root_of(rid)
            if not root:
                continue
            try:
                _write(_state(root), {**_obj(_state(root)), "state": "working"})
                p = self.spawn()
                p.stdin.write(f"howto {root}\n")
                p.stdin.flush()          # and stays open: the work stops when the server is gone
            except OSError:
                self._end(root, "error", BROKE)
                continue
            self.live[rid] = p
            threading.Thread(target=self._wait, args=(rid, root, p), daemon=True).start()

    def _wait(self, rid, root, p):
        p.wait()
        with self.lock:
            if self.live.get(rid) is not p:          # it was stopped, and whoever did that has cleared up
                return
            runs.kill(p)          # anything it left running
            del self.live[rid]
            if _obj(_state(root)).get("state") in LIVE:
                self._end(root, "error", BROKE)
            self._next()

    def _end(self, root, state, why=""):
        shutil.rmtree(os.path.join(root, "howto"), ignore_errors=True)          # half an answer is none
        with contextlib.suppress(OSError):          # a full disk: with nobody at work it reads as stopped
            _write(_state(root), {"state": state, "why": why})

    def stop(self, rid, why="You stopped this, so nothing was kept."):
        with self.lock:
            p = self.live.pop(rid, None)
            if p:
                runs.kill(p)
            elif rid in self.queue:
                self.queue.remove(rid)
            else:
                return False
            root = runs.root_of(rid)
            late = bool(root) and _obj(_state(root)).get("state") == "done"          # the answer came first: it stays
            if root and not late:
                self._end(root, "stopped", why)
            self._next()
            return not late

    def close(self):
        with self.lock:
            self.closed = True
            for rid in [*self.live, *self.queue]:
                self.stop(rid, CLOSED)


if __name__ == "__main__":      # python -m phlasma.app.howto RUN_ROOT
    import sys
    work(sys.argv[1])
    print(json.dumps(_obj(_state(sys.argv[1])), indent=1))
