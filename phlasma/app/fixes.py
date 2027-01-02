"""Why a run failed is in its checks; this finds what would cure it: single changes to what was asked, each one really run.

The search is deterministic. For every input that can help, the generator itself is run with the input moved (its own refusal and sizing code, and
the manifest rows it writes, without sealing a record), and the smallest move that works is found by bisection on the input's own step. Held
sizes are also tried released, and materials and end types swapped. The best few are then run in full, exactly as a person pressing Run would:
those are "verified". One that was sized and passed its rows but was not run in full for lack of time is "buildable". A candidate that fails its
full run is dropped.

The list starts with the change that leaves most of the request as it was: letting go of a held size, then something that was never asked for (an assumed
value, a material), then the smallest change to a number that was. A change to less than half or more than twice what was asked is not offered, because that is
another part; the note says what it would have taken.

Safety factors and margins are never offered: lowering one hides a problem, it does not cure it.
One process per search, at most two searches at once, kept in <run>/fixes.json."""
import json
import math
import os
import re
import shutil
import tempfile
import time

from . import catalog, runs, units
from .runs import _read, _write

PROBE_S, TOTAL_S, VERIFY, SHOW, FAR = 75.0, 300.0, 3, 5, 2.0      # time for the quick search, for everything, full runs at most, fixes kept, and how many times larger or smaller a number may get
DOWN, UP, BOTH = (-1,), (1,), (1, -1)
HELPS = {  # which way each input can cure a run. One way = easier all the way to the end of the range; BOTH = there may be a window, so walk outwards
    "clamp": {"hand_torque_nm": BOTH, "force_n": DOWN, "throat_mm": DOWN, "opening_mm": DOWN},
    "stage": {"max_speed_mm_s": DOWN, "payload_kg": DOWN, "accel_mm_s2": DOWN, "process_force_n": DOWN, "resolution_mm": UP, "x_travel_mm": DOWN, "y_travel_mm": DOWN},
    "spring": {"max_od_mm": UP, "min_id_mm": DOWN, "force_n": BOTH, "deflection_mm": BOTH},
    "shaft_bearing": {"radial_load_n": DOWN, "span_mm": DOWN, "rpm": DOWN, "required_life_h": DOWN, "torque_nm": DOWN, "min_bore_mm": DOWN, "load_position": BOTH},
    "screw_jack": {"load_n": DOWN, "stroke_mm": DOWN, "speed_mm_s": DOWN},
    "spur_gear": {"torque_nm": DOWN, "pinion_rpm": DOWN, "ratio": BOTH},
    "pressure_vessel": {"pressure_mpa": DOWN, "inner_diameter_mm": DOWN},
    "shaft_key": {"hub_length_mm": UP, "torque_nm": DOWN, "shaft_diameter_mm": BOTH}}
HELD = {"a_mm": "Frame width", "t_mm": "Plate thickness"}


# ---------------------------------------------------------------- the generator, without the sealing
class _Judged(Exception):
    pass


UNASKED = 2.5       # how many times a number that nobody gave (FAR is for one that was asked) may get larger or smaller: it was this program's guess, so moving it takes nothing from the request. MY CHOICE
ROOM = 1.1          # a number that is moved to cure a part is moved until each strength has this much over what it needs, when it can be: a choice made here, as in the generators
SHAPE = (r"wall beside the screw|arm wide enough|screw reaches|full opening|outside diameter|working force|contact ratio|do not overlap|play between the teeth|tooth thickness|at least 17 teeth|face width|tooth ratio|enough metal under|"
         r"bolt count|not longer than the hub|step resolution|self-lock|speed against the grease")          # rows about size and fit, where more than enough means nothing


def _rows(man, out):
    """every row of a generator's manifest that needs no sweep: [(name, ok, ok with ROOM to spare)]"""
    from ..cad import design as DS, lifecycle as LC, optimize as OP
    mech = None
    if man.get("design"):
        mech, _ = DS.build_design(_read(os.path.join(out, man["design"])), man.get("params"))
    rows = [(r["name"], r["ok"], r["ok"] and (r["margin"] >= r["required"] * ROOM or bool(re.search(SHAPE, r["name"])))) for r in OP.evaluate(man, mech, set())]
    st = man["stages"]
    life = [(s, LC.bearing_life(s), LC.bearing_life({**s, "required_h": s["required_h"] * ROOM})) for s in st.get("bearing", [])]
    bolts = [(s, LC.bolted_joint(s)) for s in st.get("bolted", [])]
    return rows + [(s["name"], a["pass"], b["pass"]) for s, a, b in life] + [(s["name"], r["pass"], r["pass"] and all(q["value"] >= q["need"] * ROOM for q in r["rows"].values())) for s, r in bolts]


class Quick:
    """run a generator up to its manifest and judge that: `with Quick(verb) as q: q.works(job)`. Only inside its own process, because it swaps the
    engine's slow steps (the sealed record, the lightest-frame search, repeated motor sums) for quick ones while it is open."""

    def __init__(self, verb, module="cad", until=math.inf):
        self.verb, self.module, self.until, self.tried, self.seen, self.roomy = verb, module, until, 0, {}, set()

    def __enter__(self):
        from ..cad import mates, optimize, verify
        from ..core.cli import verbs
        self.fn = verbs(self.module)[self.verb]
        self.swapped = [(verify, "verify", verify.verify), (optimize, "free_search", optimize.free_search), (mates, "drive_effort", mates.drive_effort)]
        verify.verify, optimize.free_search = self._verify, self._search
        effort, memo = mates.drive_effort, {}
        self.memo = memo

        def once(mech, *a, **k):      # every motor and screw on one axis asks for the same move
            key = json.dumps([a, k], sort_keys=True, default=str)
            if key not in memo:
                memo[key] = effort(mech, *a, **k)
            return memo[key]
        mates.drive_effort = once
        return self

    def __exit__(self, *a):
        for mod, name, old in self.swapped:
            setattr(mod, name, old)

    @staticmethod
    def _verify(man, out, log, **k):
        raise _Judged(_rows(man, man.get("_dir") or os.path.dirname(out)))

    @staticmethod
    def _search(study, out, log, **k):
        """the strongest frame the search may pick (widest arm, and the thickest plate that arm allows): if that one fails, they all do"""
        d = study["_dir"]
        man, (a0, a1), (t0, t1) = _read(os.path.join(d, study["manifest"])), study["free"]["a"], study["free"]["t"]
        raise _Judged(_rows({**man, "params": {**man.get("params", {}), "a": a1, "t": max(t0, min(t1, a1))}}, d))

    def why_not(self, job):
        """None when the job makes a part that passes its quick rows, else the reason it does not"""
        key = json.dumps(job, sort_keys=True, default=str)
        if key not in self.seen:
            if time.time() > self.until:
                raise TimeoutError
            self.tried += 1
            self.memo.clear()
            tmp = tempfile.mkdtemp(prefix="phlasma-fix-")
            try:
                self.fn({**job, "_dir": tmp}, tmp, lambda *a, **k: None)
                self.seen[key] = None
            except _Judged as e:
                self.seen[key] = ", ".join(n for n, ok, _ in e.args[0] if not ok) or None
                if all(roomy for *_, roomy in e.args[0]):
                    self.roomy.add(key)
            except Exception as e:  # noqa: BLE001 - a refusal, or a shape that cannot be built: either way this change is no cure
                self.seen[key] = str(e) or repr(e)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        return self.seen[key]

    def works(self, job, room=False):
        """whether the job makes a part that passes; with `room`, whether its strengths also have ROOM to spare"""
        return self.why_not(job) is None and (not room or json.dumps(job, sort_keys=True, default=str) in self.roomy)


# ---------------------------------------------------------------- one input at a time
def _tidy(v):
    v = round(v, 6)
    return int(v) if v == int(v) else v


def smallest_move(ok, now, lo, hi, step, ways):
    """values of one input nearest to `now` for which ok(value) is true, on the input's own grid: [value], at most one each way"""
    found = []
    for way in ways:
        first = math.floor(now / step + 1e-9) + 1 if way > 0 else math.ceil(now / step - 1e-9) - 1      # the next grid value on that side
        last = math.floor(hi / step + 1e-9) if way > 0 else math.ceil(lo / step - 1e-9)
        n = (last - first) * way                                                                        # grid values are first + way * i, i = 0..n
        if n < 0:
            continue

        def val(i):
            return _tidy((first + way * i) * step)
        if len(ways) == 1:
            bad, good = -1, n if ok(val(n)) else None
        else:
            bad, good, i = -1, None, 0
            while good is None:
                if ok(val(i)):
                    good = i
                elif i == n:
                    break
                else:
                    bad, i = i, min(n, i + max(1, int(abs(first + way * i) * 0.1)))
        if good is None:
            continue
        while good - bad > 1:
            mid = (good + bad) // 2
            if ok(val(mid)):
                good = mid
            else:
                bad = mid
        found.append(val(good))
    return found


def stock_move(ok, now, hi):
    """the nearest plate thicknesses that are sold, thicker and thinner, for which ok(value) is true"""
    from ..cad.clamp import PLATE
    return [v for side in ([t for t in PLATE if now < t <= hi], [t for t in reversed(PLATE) if t < now]) for v in [next((_tidy(t) for t in side if ok(t)), None)] if v is not None]


def _g(v):
    return f"{v:.6g}"


def _text(label, unit, old, new):
    return f"{label} from {_g(old)} to {_g(new)}" + (f" {unit}" if unit not in ("", "x", ": 1") else "")


def _held(job, known):
    return [k for k, v in job.items() if k not in known and isinstance(v, (list, tuple)) and len(v) == 2 and v[0] == v[1] and isinstance(v[0], (int, float))]


def merged(job, change):
    """the job with a fix's `set` applied; null lets go of a held size"""
    return {k: v for k, v in {**job, **change}.items() if v is not None}


def candidates(verb, job, q, stated=None, unit=None):
    """yield every single change that works: {text, set, change, far}; `change` is how much of the request it gives up (0 when nothing that was asked for moves),
    `far` is true for a number that would have to more than double or halve. `q.none` collects the inputs that were tried and cure nothing."""
    asked = set(job) if stated is None else set(stated)
    q.none = []
    spec = {i["key"]: i for i in catalog.CATALOG[verb]["inputs"]}
    held = _held(job, spec)
    names = {k: HELD.get(k, _label(k)) for k in held}
    for k in held:
        if q.works(merged(job, {k: None})):
            yield {"text": f"Unlock the {names[k].lower()}, now {job[k][0]:g} mm", "set": {k: None}, "change": 0.0, "far": False}
    if len(held) > 1 and not any(q.works(merged(job, {k: None})) for k in held) and q.works(merged(job, dict.fromkeys(held))):
        yield {"text": "Unlock the sizes you locked: " + " and ".join(n.lower() for n in names.values()), "set": dict.fromkeys(held), "change": 0.0, "far": False}
    for k, i in spec.items():
        if i["type"] == "choice":
            now = job.get(k, i["default"])
            label = {c["value"]: c["label"] for c in i["choices"]}
            n = 0
            for c in label:
                if c != now and q.works(merged(job, {k: c})):
                    n += 1
                    yield {"text": f"{i['label']} from {label.get(now, now)} to {label[c]}", "set": {k: c}, "change": 0.3 if k in job and k in asked else 0.1, "far": False}
            if not n:
                q.none.append(k)
    numbers = [(k, spec[k]["label"], spec[k]["unit"], float(job[k]), spec[k]["min"], spec[k]["max"], spec[k]["step"], ways, lambda v: v) for k, ways in HELPS.get(verb, {}).items() if isinstance(job.get(k), (int, float))]
    numbers += [(k, names[k], "mm", float(job[k][0]), 0.5, 4 * float(job[k][0]), 0.5, BOTH, lambda v: [v, v]) for k in held]
    for k, label, base, now, lo, hi, step, ways, wrap in numbers:
        if base == "mm" and units.pick(unit, base, k) == "in":          # a size on the tape the person reads: sixteenths of an inch
            step = 25.4 / 16 if step <= 2 else 25.4 / 4
        elif base == "N" and units.pick(unit, base, k) == "lb":          # and whole fives or tens of pounds
            step = units.LBF * (1 if step < 10 else 5 if step < 50 else 10)
        moves, most = [], FAR if k in asked else UNASKED
        for room in (True, False):          # a cure that only just passes is offered only when none near the request has room to spare
            def ok(x):
                return q.works(merged(job, {k: wrap(x)}), room)  # noqa: B023 - used before the loop moves on
            got = stock_move(ok, now, hi) if k == "t_mm" else smallest_move(ok, now, lo, hi, step, ways)
            moves = got or moves
            if any(k in held or 1 / most <= v / now <= most for v in got if now):
                break
        if not moves:
            q.none.append(k)
        for v in moves:
            size = round(abs(v - now) / abs(now), 4) if now else 1.0
            far = k not in held and bool(now) and not 1 / most <= v / now <= most
            yield {"text": _text(label, base, now, v), "set": {k: wrap(v)}, "change": size if k in asked and k not in held else round(size / 2, 4), "far": far, **({} if room else {"tight": True})}


def _label(key):
    return key.removesuffix("_mm").replace("_", " ").capitalize()


# ---------------------------------------------------------------- the search of one run
def _path(root):
    return os.path.join(root, "fixes.json")


def read(root):
    """fixes.json, each fix with the `key` of the input it moves"""
    got = _read(_path(root)) or {"state": "none", "fixes": []}
    got["fixes"] = _told_apart(got["fixes"])
    unit = units.of_run(_read(os.path.join(root, "app.json"), {})) if got["fixes"] else None
    for f in got["fixes"]:
        f["text"] = units.say(re.sub(r"from ([\d.]+) to ([\d.]+) (N m|N|MPa|mm/s|mm|kg)$", r"from \1 \3 to \2 \3", f["text"]) if unit else f["text"], unit)
        f["key"] = next(iter(f["set"]), None)
        f["says"] = f.get("says") or ("Run in full: it passes every check, with little to spare." if f.get("tight") else "Run in full: it passes every check.") if f["result"] == "verified" else "Worked out quickly, not in full. Its checks run when you use it."
    n, sure = len(got["fixes"]), all(f["result"] == "verified" for f in got["fixes"])
    got["title"] = (("This fixes it" if sure else "This should fix it") if n == 1 else "Any one of these fixes it" if sure else "These should fix it") if n else "No small change fixes it" if got["state"] == "done" else "Looking for a change that fixes it"
    return got


def _reach(app, fixes):
    """a clamp's smaller force is offered with ROOM to spare, and the chart beside it shows the most a hand can just reach: say why the two differ"""
    from ..cad import clamp as C
    from ..core.jobs import BadJob
    from .words import num
    job, less = app.get("job") or {}, next((f["set"]["force_n"] for f in fixes if f["set"].get("force_n")), None)
    if app.get("verb") != "clamp" or not less or not job.get("hand_torque_nm") or not less < float(job["force_n"]):
        return ""
    T = float(job["hand_torque_nm"])
    for _, d, _, _ in C.ISO_COARSE:          # the thinnest screw that holds makes the most force
        most = T * 1000.0 / (C.K_TORQUE * d)
        try:
            C.pick_screw(most, T, fatigue_force_n=most, opening_mm=float(job["opening_mm"]))
        except BadJob:
            continue
        return f"{num(T)} N m on the handle just reaches {num(most)} N, with nothing to spare. {num(less) if less == int(less) else less} N keeps about a tenth in hand." if 1.02 < most / less < 1.3 else ""
    return ""


def _told_apart(fixes):
    """letting go of a size says which one comes out instead; a second fix that only sets that same size is the same answer, so it is left out"""
    out, got = [], {}
    for f in fixes:
        free = [k for k, v in f["set"].items() if v is None and k in HELD]
        v = _read(os.path.join(runs.root_of(f.get("run")) or "", "view", "view.json"), {}) if f.get("run") else {}
        size = {d.get("pin"): d["value"] for d in v.get("dims") or [] if d.get("pin") in free}
        if free:
            was = ", now " + f["text"].split(", now ")[1] if ", now " in f["text"] else ""
            names = " and ".join(HELD[k].lower() for k in free)
            f = {**f, "text": f"Unlock the {names}{was}" if not size else f"Unlock the {names}: " + " and ".join(f"{size[k]:g} mm comes out lightest" if len(size) == 1 else f"{HELD[k].lower()} {size[k]:g} mm" for k in size)}
            got.update(size)
        k = next(iter(f["set"]), None)
        x = f["set"].get(k)
        if k in HELD and isinstance(x, list):
            if k in got and abs(got[k] - x[0]) <= 1.0:
                continue
            f = {**f, "text": f"Keep the {HELD[k].lower()} locked, at {_g(x[0])} mm"}
        out.append(f)
    return out


def _others(verb, none, job):
    """the inputs that were tried and cure nothing on their own, as a sentence: what someone would otherwise try next"""
    label = {i["key"]: i["label"].lower() for i in catalog.CATALOG[verb]["inputs"]}
    names = [label[k] for k in none if k in label and k in {**job, **dict.fromkeys(i["key"] for i in catalog.CATALOG[verb]["inputs"] if i["type"] == "choice")}]
    from .words import joined
    return f"Changing only the {names[0]} doesn't help." if len(names) == 1 else f"Changing just one of these doesn't help: {joined(names)}." if names else ""


def _full(app, root, fix):
    """run a candidate exactly as the window would, into a run folder of its own; -> its id, or None when a check fails"""
    from ..core.cli import verbs
    from ..core.jobs import run_verb
    from . import sims, view
    job = merged(app["job"], fix["set"])
    rid, new = runs.new_run(app["module"], app["verb"], job, origin="fix", parent=app["id"], request=app.get("request"), stated=app.get("stated", []), why=app.get("why", {}), title=app.get("title"), **({"units": app["units"]} if app.get("units") else {}))
    runs.set_state(new, state="running", started=time.time())
    run = run_verb(app["module"], app["verb"], verbs(app["module"])[app["verb"]], {**job, "_dir": new}, os.path.join(new, "out"), echo=False)
    v = view.write(new, simulate=True)
    runs.set_state(new, state="done", run_status=run["status"])
    if v["status"] != "verified":
        runs.release(new)
        shutil.rmtree(new, ignore_errors=True)
        return None
    sims.stress(new)
    runs.release(new)
    return rid


def search(root):
    """find the fixes of one failed or refused run, writing fixes.json as they come"""
    t0, app = time.time(), _read(os.path.join(root, "app.json"))
    found, note, tried, far, other = [], "", 0, [], ""

    def save(state):
        found.sort(key=lambda f: (f.get("rank", 0), f["change"], f["text"]))
        _write(_path(root), {"state": state, "fixes": found[:SHOW], "tried": tried, "note": note, "others": other, "seconds": round(time.time() - t0, 1)})
    save("searching")
    if app["verb"] == "make":          # the run itself tried changes that cure it, each through the full check
        from . import make_view
        got, note = make_view.cures(root, app["job"], units.of_run(app))
        found += [{"result": "buildable", "run": None, **f} for f in got]
        note = note if found or note else "No single change that was tried cures this."
        save("done")
        return 0
    if app["verb"] not in HELPS:
        note = "This kind of part has no search for fixes yet."
        save("done")
        return 0
    job = {k: v for k, v in app["job"].items() if v is not None}
    with Quick(app["verb"], app["module"], t0 + PROBE_S) as q:
        try:
            if q.works(job):
                note = "What failed here only shows in a full run, so there was no quick way to search for a fix."
            else:
                for c in candidates(app["verb"], job, q, app.get("stated") or None, units.of_run(app)):
                    if c["far"]:
                        far.append(c)
                        continue
                    found.append({"text": c["text"], "set": c["set"], "result": "buildable", "run": None, "change": c["change"], **({"tight": True} if c.get("tight") else {})})
                    tried = q.tried
                    save("searching")
        except TimeoutError:
            note = "The search ran out of time, so there may be other fixes."
        tried = q.tried
        other = _others(app["verb"], getattr(q, "none", []), job)
    far.sort(key=lambda f: f["change"])
    found.sort(key=lambda f: (f["change"], f["text"]))
    del found[SHOW:]
    full, slowest = 0, 0.0
    for f in list(found):
        if full == VERIFY or time.time() - t0 + slowest > TOTAL_S:
            break
        t1 = time.time()
        try:
            f["run"] = _full({**app, "job": job}, root, f)
        except Exception:  # noqa: BLE001 - a candidate that breaks is not a fix
            f["run"] = None
        if f["run"]:
            f["result"], full = "verified", full + 1
        else:
            found.remove(f)
        slowest = max(slowest, time.time() - t1)
        save("searching")
    if not found and not note:
        note = f"No single change cures this. {tried} designs were tried, and safety margins were left alone."
        if far:
            note = f"It would take a big change: {' or '.join(c['text'][:1].lower() + c['text'][1:] for c in far[:2])}. That is another part, so it isn't offered here."
    note = f"{note} {units.say(_reach(app, found), units.of_run(app))}".strip()
    save("done")
    return 0


def adopt(parent, verb, job, meta):
    """the finished run of a fix the person has just asked for, moved into their list; None when there is no such run"""
    root = runs.root_of(parent)
    for f in (_read(_path(root)) or {}).get("fixes", []):
        r = runs.root_of(f.get("run"))
        a = _read(os.path.join(r, "app.json"), {}) if r else {}
        if a.get("state") == "done" and a["verb"] == verb and a["job"] == job:
            runs.set_state(r, **meta, **({"origin": "app", "created": time.time()} if a["origin"] == "fix" else {}))
            path = os.path.join(r, "view", "view.json")
            v = _read(path)
            v.update(origin="app", request=meta.get("request", v.get("request")), inputs=catalog.inputs_for(verb, job, meta.get("stated", a.get("stated", [])), meta.get("why", a.get("why", {}))))
            _write(path, v)
            return f["run"]
    return None


class Fixer:
    """searches in their own processes, started the first time someone asks for a run's fixes"""

    def __init__(self, spawn, at_once=2):
        import threading
        self.spawn, self.at_once, self.live, self.lock = spawn, at_once, {}, threading.Lock()

    def get(self, rid, root):
        status = runs.info(rid)["status"]
        if status in runs.LIVE:
            return {"state": "searching", "fixes": []}
        if status not in ("failed", "refused"):
            return {"state": "done", "fixes": []}
        with self.lock:
            for r, (p, t) in list(self.live.items()):
                if p.poll() is None and time.time() - t > TOTAL_S + 120:
                    runs.kill(p)
                if p.poll() is not None:
                    del self.live[r]
                    old = runs.root_of(r)
                    if old and read(old)["state"] != "done":
                        _write(_path(old), {**read(old), "state": "done", "note": "The search stopped before it finished, so there may be other fixes."})
            got = read(root)
            if got["state"] == "done" or rid in self.live:
                return got if got["state"] != "none" else {"state": "searching", "fixes": []}
            if len(self.live) < self.at_once:
                p = self.spawn()
                p.stdin.write(f"fixes {root}\n")
                p.stdin.flush()  # and stays open: the search stops when the server is gone
                self.live[rid] = (p, time.time())
            return {"state": "searching", "fixes": []}

    def close(self):
        with self.lock:
            for p, _ in self.live.values():
                runs.kill(p)


if __name__ == "__main__":      # python -m phlasma.app.fixes RUN_ROOT
    import sys
    search(sys.argv[1])
    print(json.dumps(read(sys.argv[1]), indent=1))
