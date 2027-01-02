"""Runs on disk and the workers that make them.

<home>/runs/<id>/app.json   what was asked: module, verb, job, request text, parent run, who started it ("app" or "agent")
<home>/runs/<id>/out/       an ordinary PHLASMA run folder (run.json, log.jsonl, outputs)
<home>/runs/<id>/view/      view.json plus the meshes the window draws (made by view.py from the run folder)
<home>/runs/<id>/lock       held by the process working on the run. The system drops it when that process dies, so a run nobody holds has stopped

One worker process per run, so a stop is a kill and a crash cannot take the window down. A spare worker is kept warm (CAD kernel already
imported), which takes the import time off every edit. Nothing here ever deletes a run."""
import contextlib
import functools
import hashlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

LIVE = ("queued", "running")
FINISHED = {"ok": "done", "check_failed": "failed", "not_fully_checked": "failed", "bad_job": "refused", "error": "error"}  # run.json status -> ours, for a run with no view yet
STOPPED = "PHLASMA was closed before this finished."
HELD = {}  # run root -> open lock file


def home():
    return os.path.abspath(os.environ.get("PHLASMA_APP_HOME") or os.path.join(os.path.expanduser("~"), ".phlasma", "app-data"))


def runs_dir():
    d = os.path.join(home(), "runs")
    os.makedirs(home(), mode=0o700, exist_ok=True)
    os.makedirs(d, exist_ok=True)
    return d


def _lock(f, alone):
    """take the lock on an open file: shared (wait for it) or alone (OSError when anyone has it)"""
    if fcntl:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB if alone else fcntl.LOCK_SH)
    else:  # no shared locks here: each holder takes one byte, "alone" needs them all
        f.seek(0 if alone else 1 + (os.getpid() % 100_000) * 10 + len(HELD) % 10)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK if alone else msvcrt.LK_LOCK, 1_000_010 if alone else 1)


def hold(root):
    """say that this process is working on the run, until release() or the process ends"""
    if root not in HELD:
        f = open(os.path.join(root, "lock"), "a")
        _lock(f, False)
        HELD[root] = f


def release(root):
    f = HELD.pop(root, None)
    if f:
        f.close()


def held(root):
    try:
        f = open(os.path.join(root, "lock"), "r+")
    except OSError:
        return False
    with f:
        try:
            _lock(f, True)
            return False
        except OSError:
            return True


def kill(p):
    """stop a worker and everything it started"""
    with contextlib.suppress(OSError):
        os.killpg(p.pid, signal.SIGKILL) if os.name == "posix" else p.kill()
    p.wait()
    with contextlib.suppress(OSError):
        p.stdin.close()


def _write(path, obj):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(obj, f, indent=1, default=str)
        for wait in (0.02, 0.1, 0.5, None):
            try:
                return os.replace(tmp, path)
            except PermissionError:  # Windows, while someone reads the old file
                if wait is None:
                    raise
                time.sleep(wait)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def _read(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _obj(path):
    """a JSON object from disk; {} when it is missing, broken or something else"""
    o = _read(path)
    return o if isinstance(o, dict) else {}


HELD = {"clamp": ("a_mm", "t_mm")}          # sizes the generator searches in a [from, to] range: one number holds it there


@functools.lru_cache(1)
def engine():
    """which version of the code works the parts out: the same request only means the same answer while this is the same"""
    top, h = os.path.dirname(os.path.dirname(os.path.abspath(__file__))), hashlib.sha1(usedforsecurity=False)
    for d, subs, fs in os.walk(top):
        subs[:] = sorted(s for s in subs if s not in ("static", "__pycache__"))
        for f in sorted(fs):
            if f.endswith(".py"):
                with contextlib.suppress(OSError), open(os.path.join(d, f), "rb") as fh:
                    h.update(f.encode() + fh.read())
    return h.hexdigest()[:12]


def plain_job(verb, job):
    """a job as one string, with what was left out filled in: two requests for the same thing read the same"""
    from . import catalog
    full = {**{i["key"]: i["default"] for i in catalog.inputs(verb, job)}, **{k: v for k, v in (job or {}).items() if v is not None and not k.startswith("_")}}
    full = {k: [v, v] if (k in HELD.get(verb, ()) or k.startswith("hold_")) and isinstance(v, (int, float)) and not isinstance(v, bool) else v for k, v in full.items()}
    return json.dumps(full, sort_keys=True, default=str).replace(".0,", ",").replace(".0]", "]").replace(".0}", "}")


def find_same(verb, job, parent=None, stated=()):
    """the run that already answers this: in the family of `parent`, or, for a request of its own, another first version that was asked for in the same numbers. None when there is none"""
    want, home_ = plain_job(verb, job), info(parent)["root"] if parent and root_of(parent) else None
    for i in listing():
        if i["verb"] != verb or i["status"] not in (*LIVE, "verified", "failed", "refused", "done") or (i["root"] != home_ if home_ else i["parent"]):
            continue
        a = _asked(root_of(i["id"]))
        if a.get("engine") == engine() and a.get("origin") == "app" and plain_job(verb, a.get("job")) == want and (home_ or sorted(a.get("stated") or []) == sorted(stated or [])):
            return i["id"]
    return None


def new_run(module, verb, job, **meta):
    """make the folder and app.json, held by this process until release(); -> (id, run folder root)"""
    job = {k: [v, v] if (k in HELD.get(verb, ()) or k.startswith("hold_")) and isinstance(v, (int, float)) and not isinstance(v, bool) else v for k, v in job.items()}
    now = time.time()
    rid = time.strftime("%y%m%d-%H%M%S-", time.localtime(now)) + f"{int(now % 1 * 4096):03x}{secrets.randbelow(4096):03x}"  # sorts by time within a second too
    root = os.path.join(runs_dir(), rid)
    os.makedirs(os.path.join(root, "out"))
    hold(root)
    _write(os.path.join(root, "app.json"), {"id": rid, "module": module, "verb": verb, "job": {k: v for k, v in job.items() if not k.startswith("_")},
                                             "created": time.time(), "origin": "app", "state": "queued", "engine": engine(), **meta})
    return rid, root


def root_of(rid):
    if not isinstance(rid, str) or not re.fullmatch(r"[0-9]{6}-[0-9]{6}-[0-9a-f]{6}", rid):
        return None
    p = os.path.join(runs_dir(), rid)
    return p if os.path.isfile(os.path.join(p, "app.json")) else None


@functools.lru_cache(4096)
def _ask(path, mtime_ns, size):
    a = _obj(path)
    return {k: a.get(k) for k in ("verb", "job", "parent", "request", "origin", "created", "engine", "stated", "units", "units_was")}


def _asked(root):
    """what a run was asked for (read again only when its file changes)"""
    p = os.path.join(root, "app.json")
    try:
        st = os.stat(p)
    except OSError:
        return {}
    return _ask(p, st.st_mtime_ns, st.st_size)


def _words(a):
    """a request as the window compares two of them (family in dialogs.js)"""
    return (a.get("verb"), re.sub(r"[^a-z0-9.,]+", " ", a["request"].lower()).strip()) if a.get("request") and a.get("origin") != "agent" else None


@functools.lru_cache(2)
def _first_asked(top, mtime_ns, answered):
    """request -> the first run that was made from it and not from another run"""
    got = {}
    for d in sorted(os.listdir(top)):
        a = _asked(root_of(d)) if root_of(d) else {}
        if _words(a) and not a.get("parent") and a.get("origin") != "fix":
            got.setdefault(_words(a), d)
    return got


def _again(rid, a, unit):
    """what sets a run apart from the first one with the same request, in words; "" for that first one"""
    from . import words
    one = _first_asked(*_counted()).get(_words(a)) if _words(a) and not a.get("parent") else None
    if not one or one == rid:
        return ""
    diff = words.changes(a["verb"], _asked(root_of(one)).get("job") or {}, a.get("job") or {}, unit)
    return words.label(diff) if diff else "The same request, worked out again"


def _family(rid, a):
    """{root, label, changes, summary}: the first run of the family this one belongs to, and what it changed in the run it came from"""
    from . import units, words
    verb, unit = a.get("verb"), None
    first, at, parent = rid, a, root_of(a.get("parent"))
    for _ in range(200):          # a parent is always older, so this ends; the count is for a file someone edited
        up = root_of(at.get("parent"))
        b = _asked(up) if up else {}
        if not up or b.get("verb") != verb or os.path.basename(up) == rid:
            break
        first, at = os.path.basename(up), b
    try:
        unit = units.of_run(a)
        diff = words.changes(verb, _asked(parent)["job"] or {}, a.get("job") or {}, unit, units.of_run(_asked(parent))) if first != rid else []
        got = _count(*_counted())
        first_ = got["same"].get(first, first)
        return {"root": got["asked"].get(first_, first_), "fixed": words.fixed(a.get("job"), unit), "label": words.label(diff) if first != rid else "First version", "changes": diff, "summary": words.summary(verb, a.get("job") or {}, unit), "system": units.system_of(unit), "again": _again(rid, a, unit)}
    except Exception:  # noqa: BLE001 - a job with odd values in it still has a place in the list
        return {"root": first, "fixed": "", "label": "Another version" if first != rid else "First version", "changes": [], "summary": "", "system": "mm"}


def _counted():
    """what _count goes by: the folder, when it last changed, and how many of its runs have an answer"""
    top = runs_dir()
    return top, os.stat(top).st_mtime_ns, sum(os.path.exists(os.path.join(top, d, "view", "view.json")) for d in os.listdir(top))


@functools.lru_cache(2)
def _count(top, mtime_ns, answered):
    """run id -> its number in its family, oldest first. The fix search's own runs get none until someone takes one.
    "same": {run id: the earlier run with the same numbers and the same outcome, which stands for both}
    "asked": {first run of a family: the first run of an older one that was asked for in the same words}: both are versions of one part, on the screen, in the folder's name and on the drawing alike"""
    at, fam, same, seen_, asked, words_ = {}, {}, {}, {}, {}, {}
    for d in os.listdir(top):
        r = root_of(d)
        a = _asked(r) if r else {}
        if a.get("verb"):
            at[d] = a
    for d in sorted(at, key=lambda d: (at[d].get("created") or 0, d)):
        if at[d].get("origin") == "fix":
            continue
        first, a, seen = d, at[d], {d}
        while a.get("parent") in at and a["parent"] not in seen and at[a["parent"]]["verb"] == at[d]["verb"]:
            first, a = a["parent"], at[a["parent"]]
            seen.add(first)
        first, me = same.get(first, first), at[d]
        head = _view_head(os.path.join(top, d)) or {}
        if head.get("status") in ("verified", "failed", "refused", "done") and me.get("origin") == "app":
            key = (me["verb"], first if me.get("parent") in at else None, me.get("engine"), head["status"], head.get("headline"), plain_job(me["verb"], me.get("job")), "" if me.get("parent") in at else str(sorted(me.get("stated") or [])))
            if seen_.setdefault(key, d) != d:
                same[d] = seen_[key]
                continue
        said = " ".join(re.findall(r"[a-z0-9.,]+", str(at[first].get("request") or "").lower()))
        if said and at[first].get("origin") != "agent":
            asked.setdefault(first, words_.setdefault((at[first]["verb"], said), first))
        fam.setdefault(asked.get(first, first), []).append(d)
    return {**{d: n for ids in fam.values() for n, d in enumerate(ids, 1)}, "same": same, "asked": asked, "many": {k: len(v) for k, v in fam.items()}}


def version(rid):
    """a run's number in its family: 1 for the first; None for one the fix search made"""
    def number():
        c = _count(*_counted())
        return c.get(c["same"].get(rid, rid))
    got = number()
    if got is None and root_of(rid) and _asked(root_of(rid)).get("origin") != "fix":          # its app.json was written, or taken over, after the folder was counted
        _count.cache_clear()
        got = number()
    return got


def drawing(rid):
    """what goes in the title block of a run's sheets: the number all its versions share, and which version this is"""
    a = _asked(root_of(rid) or "") if root_of(rid) else {}
    if not a:
        return ""
    first = _family(rid, a)["root"]
    n = version(rid) or _count(*_counted())["many"].get(first, 0) + 1          # one the fix search made is the next version once someone takes it
    return f"PH-{first[-6:].upper()} {n}"


def about(verb):
    """how long a part like this takes, from the last ones: "about 19 s", or "" before the first"""
    from . import words
    done = [i for i in listing() if i["verb"] == verb and i["status"] in ("verified", "failed")]
    return words.about(i["seconds"] for i in [i for i in done if i["status"] == "verified"] or done)


def plan(verb):
    """the steps a run of this kind goes through and the share of its time each took, from the last one that passed: [{"name", "share"}]; [] before the first"""
    last = next((i for i in listing() if i["verb"] == verb and i["status"] == "verified" and i["origin"] == "app"), None)
    return _plan(os.path.join(root_of(last["id"]), "out", "log.jsonl"), verb) if last else []


@functools.lru_cache(64)
def _plan(path, verb):
    from .progress import Progress
    p, steps, end = Progress(verb), [], 0.0
    steps.append([p.start()["stage"], 0.0])
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                e, t = p.feed(line), (json.loads(line) or {}).get("t")
                if not isinstance(t, (int, float)) or t < end and e and e["stage"] == "Drawing the parts":
                    t = end
                end = max(end, t)
                if e and e["stage"] not in (q[0] for q in steps):
                    steps.append([e["stage"], t])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    end += max(0.6, 0.06 * end)          # drawing comes after the log's own clock has stopped
    out = [{"name": n, "share": round((b - a) / end, 3)} for (n, a), b in zip(steps, [q[1] for q in steps[1:]] + [end])]
    return out if len(out) > 1 else []


@functools.lru_cache(4096)
def _head(path, mtime_ns, size):
    v = _obj(path)
    kg = next((r for r in v.get("results") or [] if r.get("label") in ("Frame weight", "Weight") and isinstance(r.get("value"), (int, float))), None)
    return {**{k: v.get(k) for k in ("title", "status", "seconds", "headline", "unchecked")}, "weight": {"value": kg["value"], "unit": kg["unit"]} if kg and v["status"] != "refused" else None} if v.get("status") else None


def _view_head(root):
    """the few fields of view.json a list needs (views can be large, so they are read once)"""
    p = os.path.join(root, "view", "view.json")
    try:
        st = os.stat(p)
    except OSError:
        return None
    return _head(p, st.st_mtime_ns, st.st_size)


def ahead(rid, created):
    """what a waiting run waits for: {"say": "the oak bracket", "more": how many others stand in between}, or None when nothing is before it"""
    got = []
    for d in sorted(os.listdir(runs_dir()), reverse=True)[:60]:          # names begin with the time, so the live ones are among the last
        r = root_of(d) if d != rid else None
        a = _obj(os.path.join(r, "app.json")) if r else {}
        if a.get("state") in LIVE and (a.get("created") or 0) <= (created or 0) and held(r):
            got.append((a["state"] != "running", a.get("created") or 0, a))
    return {"say": called(min(got, key=lambda q: q[:2])[2]), "more": len(got) - 1} if got else None


def called(a):
    """a run in a few words, for a sentence about it, such as the walnut shelf bracket"""
    from . import words
    title, spec = words.low(str(a.get("title") or "part before it")), (a.get("job") or {}).get("spec") or {}
    if spec.get("material"):
        from ..request import timber
        from .make_spec import material
        if timber.solid(spec) or "ply" in spec["material"]:
            title = f"{words.low(material(spec['material'])).removeprefix('white ').removeprefix('hard ').removeprefix('black ')} {title}"
    return f"the {title}"


def drawn(rid):
    """{input key: mm}: the sizes of a made part as they are on its picture, also the ones nobody gave"""
    r = root_of(rid) if rid else None
    dims = (_obj(os.path.join(r, "view", "view.json")) if r else {}).get("dims") or []
    got = {d["id"]: d["value"] for d in dims if re.fullmatch(r"size_[xyz]", str(d.get("id"))) and isinstance(d.get("value"), (int, float))}
    thick = next((d["value"] for d in dims if d.get("label") == "Thickness" and isinstance(d.get("value"), (int, float))), None)
    return {**got, **({"thick": thick} if thick else {})}


def info(rid):
    from . import units
    root = root_of(rid)
    if not root:
        return None
    alive = held(root)  # before the files: a run that finishes in between must not look stopped
    a, v = _obj(os.path.join(root, "app.json")), _view_head(root)
    status, error = (v or a).get("status" if v else "state"), None if v else a.get("error")
    if not v and not alive and (status in LIVE or not status):
        status = FINISHED.get(_obj(os.path.join(root, "out", "run.json")).get("status"))
        if not status:
            status, error = ("cancelled", STOPPED) if a else ("error", "This run's file can't be read.")
    v, parent = dict(v or {}), a.get("parent")
    n, m = version(rid), version(parent) if root_of(parent) and _asked(root_of(parent)).get("verb") == a.get("verb") else None
    w, kin = v.get("weight"), _family(rid, a)
    if w and kin["system"] == "in":
        v["weight"] = units.weight(w["value"] * (1000 if w["unit"] == "kg" else 1), units.Units(system_="in"))
    return {"id": rid, "version": n, "from_version": m, "thumb": bool(thumb(root)), "module": a.get("module"), "verb": a.get("verb"), "title": v.get("title") or a.get("title") or a.get("verb") or "Unreadable run", "request": a.get("request"),
            "origin": a.get("origin"), "created": a.get("created"), "parent": a.get("parent"), "status": status, "seconds": v.get("seconds"), "headline": v.get("headline") or "", "error": error, "weight": v.get("weight"), "unchecked": v.get("unchecked"), "started": a.get("started"), "after": ahead(rid, a.get("created")) if status == "queued" else None, **kin}


THUMB = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff", "webp": b"RIFF"}          # the picture a list shows, kept with the run: kind -> how such a file starts

PICTURE = "thumb-2"          # the number goes up when parts are drawn another way: pictures of an earlier look are then taken again


def thumb(root):
    """the run's small picture, or None"""
    return next((p for p in (os.path.join(root, "view", f"{PICTURE}.{k}") for k in THUMB) if os.path.isfile(p)), None)


def set_thumb(root, data):
    """keep a small picture (png, jpg or webp) for the lists; -> False when it is not one"""
    kind = next((k for k, head in THUMB.items() if data.startswith(head) and (k != "webp" or data[8:12] == b"WEBP")), None)
    if not kind:
        return False
    path = os.path.join(root, "view", f"{PICTURE}.{kind}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = f"{path}.{secrets.token_hex(4)}.part"
    with open(part, "wb") as f:
        f.write(data)
    os.replace(part, path)
    for name in [f"{p}.{k}" for p in ("thumb", PICTURE) for k in THUMB]:          # one picture per run: any other is an older one
        old = os.path.join(root, "view", name)
        if old != path and os.path.isfile(old):
            os.remove(old)
    return True


def listing(limit=200):
    """newest first; runs the fix search made stay out until someone takes the fix, and one that came to the same as an earlier version is that version"""
    out, same = [], _count(*_counted())["same"]
    for d in sorted(os.listdir(runs_dir()), reverse=True):
        i = None if d in same else info(d)
        if i and i["origin"] != "fix":
            out.append(i)
            if len(out) == limit:
                break
    return out


def set_state(root, **kw):
    p = os.path.join(root, "app.json")
    a = _obj(p)
    if not a:
        raise OSError("this run's app.json is gone or can't be read")  # never write a stub over it
    _write(p, {**a, **kw})


def needs_view(rid):
    """True for a run that finished but whose drawing was never made (its maker was closed in between)"""
    root = root_of(rid)
    return bool(root) and not _view_head(root) and not _obj(os.path.join(root, "app.json")).get("view_error") and not held(root) and os.path.isfile(os.path.join(root, "out", "run.json"))


def command(*args):
    """-> (argv, env) that runs `phlasma ARGS` with this interpreter and this copy of phlasma"""
    src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = dict(os.environ)
    if os.path.basename(src) not in ("site-packages", "dist-packages"):  # a checkout: the child must find it too
        env["PYTHONPATH"] = os.pathsep.join(x for x in (src, env.get("PYTHONPATH")) if x)
    if getattr(sys, "frozen", False):
        return [sys.executable, *args], env
    return [sys.executable, "-P", "-m", "phlasma", *args], env  # -P: never import from the folder we happen to be in


class Pool:
    """at most `workers` runs at once, the rest wait in order; cancel kills the process"""

    def __init__(self, workers=None):
        self.n = workers or max(1, min(4, (os.cpu_count() or 2) // 2))
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.queue, self.live, self.spare, self.spare_born, self.stopped = [], {}, None, 0.0, False
        self.again = set()  # runs whose worker died before it began them: they get one more
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _spawn(self):
        cmd, env = command("app-worker")
        env.setdefault("OPENBLAS_NUM_THREADS", "1")  # several runs side by side: BLAS threads spin against each other (a spring on a busy 4-core machine: 6 s with one, 60 s with four)
        return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env, start_new_session=True)

    def submit(self, rid):
        root = root_of(rid)
        if not root:
            return
        with self.lock:
            if rid in self.live or rid in self.queue:
                return
            if not self.stopped:
                hold(root)
                self.queue.append(rid)
        self.wake.set()

    def cancel(self, rid):
        with self.lock:
            if rid in self.queue:
                self.queue.remove(rid)
            elif rid in self.live:
                kill(self.live.pop(rid))
            else:
                return False
            self._end(rid, state="cancelled", error=None)
        self.wake.set()
        return True

    def _end(self, rid, **state):
        """this pool is finished with a run; a full disk or a removed folder must not stop the others"""
        root = os.path.join(runs_dir(), rid)
        try:
            if _obj(os.path.join(root, "app.json")).get("state") in LIVE:
                set_state(root, **state)
        except OSError:
            pass  # not held any more, so it reads as stopped
        self._left(root)
        release(root)

    def _left(self, root):
        """the worker of `root` is gone: a simulation it was still solving will not land"""
        from . import sims
        path = os.path.join(root, "view", "view.json")
        v = _obj(path)
        if sims.live(v):
            with contextlib.suppress(OSError):
                _write(path, sims.settle(v, gone=True))

    def _start(self, rid):
        root = os.path.join(runs_dir(), rid)
        for _ in range(2):  # the warm worker may have died; a fresh one may not
            p, self.spare = self.spare if self.spare and self.spare.poll() is None else None, None
            if p:
                self.spare_born = 0.0  # it did its job: the next one can come at once
            try:
                p = p or self._spawn()
                set_state(root, state="running", started=time.time())
                p.stdin.write(root + "\n")
                p.stdin.flush()  # and stays open: the worker stops when this process is gone
                self.live[rid] = p
                return
            except OSError as e:
                why = str(e)
                if p:
                    kill(p)
        self._end(rid, state="error", error=f"The run could not start: {why}")

    def _loop(self):
        while not self.stopped:
            with self.lock:
                for rid, p in list(self.live.items()):
                    if p.poll() is not None:
                        del self.live[rid]
                        kill(p)  # anything it left running
                        if rid not in self.again and not os.path.exists(os.path.join(runs_dir(), rid, "out", "log.jsonl")) and root_of(rid) and not _view_head(root_of(rid)):
                            self.again.add(rid)
                            self.queue.insert(0, rid)
                            continue
                        self.again.discard(rid)
                        self._end(rid, state="error", error="The worker stopped before it finished.")
                # one that is only finishing its simulations does not hold up the next run
                while self.queue and len(self.live) < self.n + 1 and sum(_obj(os.path.join(runs_dir(), r, "app.json")).get("state") in LIVE for r in self.live) < self.n:
                    self._start(self.queue.pop(0))
                if (self.spare is None or self.spare.poll() is not None) and time.time() - self.spare_born > 2:  # not in a tight loop if workers die at birth
                    self.spare_born = time.time()
                    try:
                        self.spare = self._spawn()
                    except OSError:
                        self.spare = None
            self.wake.wait(0.1 if self.live else 1.0)
            self.wake.clear()

    def _left(self, root):
        """the worker of `root` is gone: a simulation it was still solving will not land"""
        from . import sims
        path = os.path.join(root or "", "view", "view.json")
        v = _read(path)
        if sims.live(v):
            _write(path, sims.settle(v, gone=True))

    def close(self):
        self.stopped = True
        self.wake.set()
        self.thread.join(5)
        with self.lock:
            for p in [*self.live.values(), *([self.spare] if self.spare else [])]:
                kill(p)
            for rid in [*self.live, *self.queue]:
                self._end(rid, state="cancelled", error=STOPPED)
            self.live, self.queue, self.spare = {}, [], None
