"""Why a run failed is in its checks; this finds what would cure it: single changes to what was asked, each one really run.

The search is deterministic. For every input that can help, the generator itself is run with the input moved (its own refusal and sizing code, and
the manifest rows it writes, without sealing a record), and the smallest move that works is found by bisection on the input's own step. Held
sizes are also tried released, and materials and end types swapped. The best few are then run in full, exactly as a person pressing Run would:
those are "verified". One that was sized and passed its rows but was not run in full for lack of time is "buildable". A candidate that fails its
full run is dropped.

Safety factors and margins are never offered: lowering one hides a problem, it does not cure it.
One process per search, at most two searches at once, kept in <run>/fixes.json."""
import json
import math
import os
import shutil
import tempfile
import time

from . import catalog, runs
from .runs import _read, _write

PROBE_S, TOTAL_S, VERIFY, SHOW = 75.0, 300.0, 3, 5      # time for the quick search, for everything, full runs at most, fixes kept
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


def _rows(man, out):
    """every row of a generator's manifest that needs no sweep: [(name, ok)]"""
    from ..cad import design as DS, lifecycle as LC, optimize as OP
    mech = None
    if man.get("design"):
        mech, _ = DS.build_design(_read(os.path.join(out, man["design"])), man.get("params"))
    rows = [(r["name"], r["ok"]) for r in OP.evaluate(man, mech, set())]
    st = man["stages"]
    return rows + [(s["name"], LC.bearing_life(s)["pass"]) for s in st.get("bearing", [])] + [(s["name"], LC.bolted_joint(s)["pass"]) for s in st.get("bolted", [])]


class Quick:
    """run a generator up to its manifest and judge that: `with Quick(verb) as q: q.works(job)`. Only inside its own process, because it swaps the
    engine's slow steps (the sealed record, the lightest-frame search, repeated motor sums) for quick ones while it is open."""

    def __init__(self, verb, module="cad", until=math.inf):
        self.verb, self.module, self.until, self.tried, self.seen = verb, module, until, 0, {}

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
        raise _Judged([n for n, ok in _rows(man, man.get("_dir") or os.path.dirname(out)) if not ok])

    @staticmethod
    def _search(study, out, log, **k):
        """the strongest frame the search may pick (widest arm, and the thickest plate that arm allows): if that one fails, they all do"""
        d = study["_dir"]
        man, (a0, a1), (t0, t1) = _read(os.path.join(d, study["manifest"])), study["free"]["a"], study["free"]["t"]
        raise _Judged([n for n, ok in _rows({**man, "params": {**man.get("params", {}), "a": a1, "t": max(t0, min(t1, a1))}}, d) if not ok])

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
                self.seen[key] = ", ".join(e.args[0]) or None
            except Exception as e:  # noqa: BLE001 - a refusal, or a shape that cannot be built: either way this change is no cure
                self.seen[key] = str(e) or repr(e)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        return self.seen[key]

    def works(self, job):
        return self.why_not(job) is None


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


def _text(label, unit, old, new):
    return f"{label} from {old:g} to {new:g}" + (f" {unit}" if unit not in ("", "x", ": 1") else "")


def _held(job, known):
    return [k for k, v in job.items() if k not in known and isinstance(v, (list, tuple)) and len(v) == 2 and v[0] == v[1] and isinstance(v[0], (int, float))]


def merged(job, change):
    """the job with a fix's `set` applied; null lets go of a held size"""
    return {k: v for k, v in {**job, **change}.items() if v is not None}


def candidates(verb, job, q):
    """yield every single change that works: {text, set, change}; `change` is the relative size of it (0 when nothing that was asked for moves)"""
    spec = {i["key"]: i for i in catalog.CATALOG[verb]["inputs"]}
    held = _held(job, spec)
    names = {k: HELD.get(k, _label(k)) for k in held}
    for k in held:
        if q.works(merged(job, {k: None})):
            yield {"text": f"Let PHLASMA choose the {names[k].lower()} again (held at {job[k][0]:g} mm)", "set": {k: None}, "change": 0.0}
    if len(held) > 1 and not any(q.works(merged(job, {k: None})) for k in held) and q.works(merged(job, dict.fromkeys(held))):
        yield {"text": "Let PHLASMA choose the sizes you held: " + " and ".join(n.lower() for n in names.values()), "set": dict.fromkeys(held), "change": 0.0}
    for k, i in spec.items():
        if i["type"] == "choice":
            now = job.get(k, i["default"])
            label = {c["value"]: c["label"] for c in i["choices"]}
            for c in label:
                if c != now and q.works(merged(job, {k: c})):
                    yield {"text": f"{i['label']} from {label.get(now, now)} to {label[c]}", "set": {k: c}, "change": 0.0}
    numbers = [(k, spec[k]["label"], spec[k]["unit"], float(job[k]), spec[k]["min"], spec[k]["max"], spec[k]["step"], ways, lambda v: v) for k, ways in HELPS.get(verb, {}).items() if isinstance(job.get(k), (int, float))]
    numbers += [(k, names[k], "mm", float(job[k][0]), 0.5, 4 * float(job[k][0]), 0.5, BOTH, lambda v: [v, v]) for k in held]
    for k, label, unit, now, lo, hi, step, ways, wrap in numbers:
        for v in smallest_move(lambda x: q.works(merged(job, {k: wrap(x)})), now, lo, hi, step, ways):  # noqa: B023 - used before the loop moves on
            yield {"text": _text(label, unit, now, v), "set": {k: wrap(v)}, "change": round(abs(v - now) / abs(now), 4) if now else 1.0}


def _label(key):
    return key.removesuffix("_mm").replace("_", " ").capitalize()


# ---------------------------------------------------------------- the search of one run
def _path(root):
    return os.path.join(root, "fixes.json")


def read(root):
    """fixes.json, each fix with the `key` of the input it moves"""
    got = _read(_path(root)) or {"state": "none", "fixes": []}
    for f in got["fixes"]:
        f["key"] = next(iter(f["set"]), None)
    return got


def _full(app, root, fix):
    """run a candidate exactly as the window would, into a run folder of its own; -> its id, or None when a check fails"""
    from ..core.cli import verbs
    from ..core.jobs import run_verb
    from . import sims, view
    job = merged(app["job"], fix["set"])
    rid, new = runs.new_run(app["module"], app["verb"], job, origin="fix", parent=app["id"], request=app.get("request"), stated=app.get("stated", []), why=app.get("why", {}), title=app.get("title"))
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
    found, note, tried = [], "", 0

    def save(state):
        found.sort(key=lambda f: (f["change"], f["text"]))
        _write(_path(root), {"state": state, "fixes": found[:SHOW], "tried": tried, "note": note, "seconds": round(time.time() - t0, 1)})
    save("searching")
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
                for c in candidates(app["verb"], job, q):
                    found.append({"text": c["text"], "set": c["set"], "result": "buildable", "run": None, "change": c["change"]})
                    tried = q.tried
                    save("searching")
        except TimeoutError:
            note = "The search ran out of time, so there may be other fixes."
        tried = q.tried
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
        note = f"No single change cures this. {tried} designs were tried, and safety factors were left alone."
    save("done")
    return 0


def adopt(parent, verb, job, meta):
    """the finished run of a fix the person has just asked for, moved into their list; None when there is no such run"""
    root = runs.root_of(parent)
    for f in read(root)["fixes"]:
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
