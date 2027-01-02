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

# how a part with a generator of its own comes about, in one line. What to buy and what to do come from its own lists (buy.json, todo.json), as the files window has them
MADE = {"clamp": "Cut the frame from plate, turn the small parts, and fit a threaded rod.", "stage": "Cut and drill the plates, then bolt on the rails, screws and motors you buy.", "shaft_bearing": "Turn the shaft, mill the housing, and press in two bought bearings.",
        "screw_jack": "Fit a ready-rolled screw with a bronze nut, on a bought thrust bearing and motor.", "spur_gear": "Turn the two blanks, then have the teeth hobbed or wire cut.", "pressure_vessel": "Turn the tube and its flanges from one piece, or weld the flanges on, then bolt it together.",
        "spring": "Buy one in these sizes, or have a spring maker wind it from the drawing.", "shaft_key": "Saw it from key steel and file the ends, then cut a seat in the shaft and one in the hub.", "vest": "Cut the pieces from the pattern, then sew them in this order.", "skirt": "Cut the pieces from the pattern, then sew them in this order."}
STOCK = ("plate", "sheet", "block", "round bar", "board", "birch plywood", "filament", "key steel", "flat bar or plate", "threaded rod")          # rows of a shopping list that are material to start from, not parts to fit

LIVE = ("waiting", "working")
CLOSED = "PHLASMA was closed before this finished."
BROKE = "Something inside PHLASMA broke while this was worked out. The part and its checks are not affected."
WAY = {"laser": "A laser was ruled out", "bend": "Cutting and bending one sheet was ruled out", "cnc3": "A 3-axis mill was ruled out", "print": "Printing was ruled out", "turn": "A lathe was ruled out"}
SPOT = re.compile(r"\bat x (-?[\d.]+), y (-?[\d.]+), z (-?[\d.]+) mm")
INSIDE = ("no STEP given",)          # notes of the verb to itself, about what it chose not to hand to a check
PLAIN = [(re.compile(a), b) for a, b in (          # the cutting rules' own words (cad/buildable.py) -> a sentence anyone can read, same figures
    (r"^part is ([\d.]+ x [\d.]+) in: larger than the vendor's largest (.+?) part, ([\d.]+) x ([\d.]+) in$", r"The part is \1 in, and the cutting service takes \2 up to \3 x \4 in"),
    (r"^part is ([\d.]+ x [\d.]+) in: smaller than the vendor's smallest (.+?) part at ([\d.]+) in, ([\d.]+) x ([\d.]+) in$", r"The part is \1 in, and the cutting service's smallest part in \2 this thick is \4 x \5 in"),
    (r"^part is ([\d.]+ x [\d.]+) in: over the instant-quote size ([\d.]+) x ([\d.]+) in, needs a custom quote$", r"The part is \1 in. Over \2 x \3 in the cutting service prices it by hand"),
    (r"^thinnest wall ([\d.]+) mm, needs ([\d.]+) mm in ([\d.]+) mm stock$", r"The thinnest wall is \1 mm, and a sheet \3 mm thick needs \2 mm"),
    (r"^(?:1 hole\(s\)) narrower than ([\d.]+) mm \(smallest ([\d.]+) mm\) in ([\d.]+) mm stock: .*$", r"One hole is \2 mm across, and the cutting service cuts none under \1 mm in a sheet \3 mm thick"),
    (r"^(\d+) hole\(s\) narrower than ([\d.]+) mm \(smallest ([\d.]+) mm\) in ([\d.]+) mm stock: .*$", r"\1 holes are too narrow, the smallest \3 mm across. The cutting service cuts none under \2 mm in a sheet \4 mm thick"),
    (r"^cross-section changes through the thickness.*$", "It is not the same shape all the way through: it has a pocket, a step or a hole that stops part way"),
    (r"^small part: the vendor may read the file as inches, check the units after upload$", "The part is small, so the cutting service may read the file as inches. Check the size it shows after you upload it"),
    (r"^The mesh is closed and ([\d.]+ x [\d.]+ x [\d.]+ mm), so the printer needs at least that much room\.$", r"The part is \1. The printer needs at least that much room."),
    (r"^(1 bend): down (\d+) degrees, inside radius", r"\1, \2 degrees down, with an inside radius of"),
    (r"^The flat length uses a K-factor of ([\d.]+)\. ", r"The flat length allows for the stretch in the bend with a K-factor of \1, which each shop sets for its own machine. "),
    (r"^The cut file was read back and frees the right part\.$", "The cutting file was read back, and it cuts out the right part."),
    (r"no straight cutter gets at 1 deep narrow place", "no straight cutter reaches one deep, narrow place"),
    (r"no straight cutter gets at (\d+)", r"no straight cutter reaches \1"),
    (r"^The simulated cut leaves at most ([\d.]+ mm) extra and cuts at most ([\d.]+ mm) too deep\.$", r"In the simulation the cut comes out within \1 of the part: it never cuts more than \2 too deep."),
    (r"It takes ([\d.]+ mm) of reach with a cutter of at most ([\d.]+ mm)\.", r"A cutter for it has to be \2 wide at most and reach \1 down."))]
INCHES = re.compile(r"(\d+(?:\.\d+)?)(?: x (\d+(?:\.\d+)?))? in(?![\w/])")


def _state(root):
    return os.path.join(root, "howto_state.json")


def folder(root):
    """where the answer is: the one asked for here, else one the run was made with (`--howto true`); None when there is none"""
    return next((d for d in (os.path.join(root, "howto"), os.path.join(root, "out", "howto")) if _obj(os.path.join(d, "howto.json")).get("result")), None)


def files(root):
    """[(name, path from the run's folder)] of what was worked out, to go into the folder with everything"""
    d = folder(root)
    return [(f["name"], f["path"]) for f in dress(_obj(os.path.join(d, "howto.json")), d, root)["files"]] if d else []


def given(rid, root):
    """the answer a part comes with: the way chosen when it was worked out (request/ways.py), and the very lists of the files window. None for an older part that was made before there was one, and for one that fails"""
    from . import words
    i = runs.info(rid)
    if not i or i["status"] != "verified":
        return None
    way = _obj(os.path.join(root, "out", "make.json")).get("way") if i["verb"] == "make" else {"way": "parts", "headline": MADE[i["verb"]]} if i["verb"] in MADE else None
    unit = units.of_run(_obj(os.path.join(root, "app.json")))
    steps, buy = words.to_do(root, unit)
    if not way or not steps:
        return None
    m, one = way.get("machine"), i["verb"] == "make"
    start = [r for r in buy if str(r["name"]).lower().startswith(STOCK)][:1 if one else None]
    return {"state": "done", "given": True, "result": way["way"], "because": None, "headline": _head(way["headline"], unit), "why": [_say(x, unit) for x in way.get("why") or []], "instead": [], "machine": {"name": m["name"], "source": f"Source: {m['source']}." if m.get("source") else ""} if m else None,
            "start": [{"name": r["name"], "spec": r["spec"], "qty": r.get("qty", 1)} for r in start], "steps": steps, "setups": [], "also": way.get("also") if offered(rid, root) else None, "second": False, "tools": [], "by_hand": [], "assumes": [], "sources": [], "files": [], "spots": [], "more_spots": 0, "suggest": [], "label": "",
            "seconds": 0, "again": False}


def offered(rid, root):
    """only for a part made from one piece that passed every check and has a solid"""
    i = runs.info(rid)
    step = (_obj(os.path.join(root, "out", "make.json")).get("files") or {}).get("step") if i and i["verb"] == "make" and i["status"] == "verified" else None
    return bool(step) and os.path.isfile(os.path.join(root, "out", os.path.basename(step)))


# ---------------------------------------------------------------- the answer, as the window says it
def _sentence(s):
    """a vendor rule's own words as a sentence"""
    s = str(s).strip()
    for a, b in PLAIN:
        s = a.sub(b, s)
    s = re.sub(r"\b(\d+) (\w+)\(s\)", lambda m: f"{m[1]} {m[2]}{'' if m[1] == '1' else 's'}", s)
    s = re.sub(r" with `[^`]+`", " from the command line", s)
    s = re.sub(r"(\d+)\.0+(?= mm\b)", r"\1", re.sub(r"(\.\d*[1-9])0+(?= mm\b)", r"\1", s))          # 6.00 mm is 6 mm
    s = re.sub(r"\d+\.\d{5,}", lambda m: f"{float(m[0]):.4g}", s)
    return s and s[:1].upper() + s[1:] + ("" if s[-1] in ".!?" else ".")


def _head(s, unit):
    """what the part is made from and how, in one line: a bar sold in millimetres keeps them beside the inches"""
    return units.work(_sentence(s), unit) if units.length_of(unit) == "in" and not INCHES.search(s) else _say(s, unit)


def _say(s, unit):
    """a sentence with its sizes in the person's own unit, a place on the part as a whole"""
    def place(m):
        u = units.length_of(unit)
        x, y, z = (("-" if v < 0 else "") + units.length(abs(v), u, bare=True) for v in map(float, m.groups()))
        return f"at x {x}, y {y}, z {z} {u}"
    s = _sentence(s)
    if isinstance(unit, units.Units) and unit.common("mm"):
        s = SPOT.sub(place, s)          # before the rest, which would change only the last of the three
        s = units.say(s, unit)
    if units.length_of(unit) != "in":          # the cutting service publishes its limits in inches
        return INCHES.sub(lambda m: " x ".join(f"{float(x) * 25.4:.0f}" for x in m.groups() if x) + " mm", s)
    return INCHES.sub(lambda m: " x ".join(units.inches(float(x)) or f"{float(x):g}" for x in m.groups() if x) + " in", s)


def _cutter(name, unit):
    """a cutter as it is sold: its own size first, and beside it what that is in the person's inches"""
    m = re.match(r"([\d.]+) mm ", name)
    if units.length_of(unit) != "in" or not m:
        return name
    return f"{units.length(float(m[1]), 'in')}{name[m.end() - 1:]}" if units.parts(float(m[1]) / 25.4) else f"{name} ({units.length(float(m[1]), 'in')})"


def _by_hand(s, unit):
    """a step after the machine. A tapping drill keeps the size it is sold in, with the inches beside it"""
    if units.length_of(unit) != "in":
        return s
    at = re.search(r"([\d.]+) mm(?=, the tapping drill size)", s)
    if not at:
        return units.work(s, unit)
    return units.work(s[:at.start()], unit) + f"{at[0]} ({units.length(float(at[1]), 'in')})" + s[at.end():]


def dress(doc, d, root, unit=None):
    """howto.json as the window shows it: sentences, and files with the path the file route takes"""
    at, files = os.path.relpath(d, root).replace(os.sep, "/"), []
    for f in doc.get("files") or []:
        rel = os.path.normpath(str(f.get("path") or ""))
        p = os.path.join(d, rel)
        if os.path.isabs(rel) or rel.split(os.sep)[0] == ".." or not os.path.isfile(p):
            continue
        files.append({"path": f"{at}/{rel.replace(os.sep, '/')}", "name": f["name"], "group": f["group"], "label": f["label"], "about": _sentence(f.get("about") or ""), "size": os.path.getsize(p)})
    m, wood = doc.get("machine") or {}, _wooden(doc.get("material"))
    work = lambda x: units.work(_sentence(x), unit)          # as the files window writes the same lines
    sets = [{**{k: units.work(q[k], unit) for k in ("name", "stock", "zero", "up", "hold")}, "cutters": [_cutter(x, unit) for x in q["cutters"]], "move": q["move"], "block": q["block"]} for q in doc.get("setups") or [] if q.get("move")]
    s0 = doc.get("start")
    return {"state": "done", "result": doc["result"], "because": doc.get("because"), "headline": _head(doc["headline"], unit), "why": [_say(x, unit) for x in [*(doc.get("why") or []), *([f"The simulated cut takes about {max(1, round(doc['minutes_cutting']))} minutes."] if doc.get("minutes_cutting") else [])]],
            "instead": [] if doc["result"] in ("saw", "turn", "laser") else [" ".join([f"{WAY[t['way']]}.", *(_say(x, unit) for x in t.get("why") or [])]) for t in doc.get("tried") or [] if not t["ok"] and t["way"] in WAY and not (wood and t["way"] == "laser") and t.get("why") != doc.get("why")],
            "machine": {"name": m["name"], "source": _sentence(m["source"] if m["source"].startswith(("assumed", "not on")) else f"Source: {m['source']}")} if m else None,
            "start": [{"name": s0["name"], "spec": units.work(s0["spec"], unit, up=True), "qty": 1}] if s0 else [], "steps": [work(x) for x in doc.get("steps") or []], "setups": sets, "also": doc.get("also"), "second": bool(doc.get("second") or _obj(_state(root)).get("way")),
            "tools": [{"name": _cutter(t["name"], unit), "source": "Yours" if t.get("source") == "given" else "Assumed"} for t in doc.get("tools") or []], "by_hand": [_by_hand(_sentence(x), unit) for x in doc.get("by_hand") or []],          # a drill keeps the size it is sold in
            "assumes": [_say(x, unit) for x in [*(doc.get("assumes") or []), *(w for w in doc.get("warnings") or [] if not str(w).startswith(INSIDE))]], "sources": [_sentence(x) for x in doc.get("sources") or []],
            "files": files, "spots": [{"text": _say(s["text"], unit), "at": s["at"]} for s in doc.get("spots") or [] if s.get("at")], "more_spots": doc.get("more_spots") or 0, "suggest": [_say(x, unit) for x in doc.get("suggest") or []],
            "label": _sentence(doc.get("label") or "simulation only, nothing built"), "seconds": doc.get("seconds"), "again": doc.get("because") == "time"}


def _wooden(material):
    from ..request.matdb import MATERIALS
    return (MATERIALS.get(material) or {}).get("family") == "wood"


# ---------------------------------------------------------------- in the worker
def work(root):
    """ask the verb, in this process, writing down each step as it says it"""
    from ..cad.howto import howto
    path, d = _state(root), os.path.join(root, "howto")
    st = {"state": "working", "started": _obj(path).get("started") or time.time(), "steps": [], **({"way": w} if (w := _obj(path).get("way")) else {})}

    def log(ev, *a, **k):
        if ev == "progress" and k.get("text") and (not st["steps"] or st["steps"][-1]["text"] != k["text"]):
            st["steps"].append({"text": k["text"], "at": time.time()})
            _write(path, st)
    _write(path, st)
    try:
        way = _obj(path).get("way")
        howto({"run": os.path.join(root, "out"), **({"way": way} if way in ("cnc3", "turn") else {})}, d, log)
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
        first = given(rid, root)
        if not offered(rid, root):
            return first
        with self.lock:
            on = rid in self.live or rid in self.queue
        st, d = _obj(_state(root)), folder(root)          # in this order: the answer is there before the state says so
        if d and (not on or st.get("state") == "done"):          # its process may still be closing
            return dress(_obj(os.path.join(d, "howto.json")), d, root, units.of_run(_obj(os.path.join(root, "app.json"))))
        state = st.get("state")
        back = {"back": True} if first else {}
        if state in LIVE and not on:          # whoever was at it is gone
            return {"state": "stopped", "why": CLOSED, **back}
        if state == "done" or first and state not in (*LIVE, "stopped", "error"):          # nothing was asked for, or its folder was taken away
            return first or {"state": "none"}
        if state in LIVE:
            return {"state": state, "started": st.get("started"), "steps": [s["text"] for s in st.get("steps") or []]}
        return {"state": state or "none", **back, **({"why": st.get("why") or BROKE} if state in ("stopped", "error") else {})}

    def start(self, rid, root, again=False, way=None):
        """ask, unless it is being worked out or known already; -> the same as get. `way` "cnc3": a milling program, where the first answer is another one"""
        first = given(rid, root)
        if first and way not in ("cnc3", "p3", "turn") or not offered(rid, root):          # back to the answer the part came with
            with self.lock:
                if rid not in self.live and rid not in self.queue:
                    shutil.rmtree(os.path.join(root, "howto"), ignore_errors=True)
                    with contextlib.suppress(OSError):
                        os.remove(_state(root))
            return self.get(rid, root)
        with self.lock:
            if not self.closed and rid not in self.live and rid not in self.queue and (again or not folder(root)):
                shutil.rmtree(os.path.join(root, "howto"), ignore_errors=True)
                _write(_state(root), {"state": "waiting", "started": time.time(), "steps": [], **({"way": way} if way in ("cnc3", "p3", "turn") else {})})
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
