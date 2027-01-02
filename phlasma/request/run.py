"""Verb `make`: a plain request (or a ready spec) in, one verified part out, or a loud reason why not. See CONTRACT.md. Simulation only, nothing built.

    job: {"text": "..."} or {"spec": {...}}          opts: budget (coarse judge calls, default BUDGET), seed (default 0), isolate (default True), relax (default True)

  1 parse + validate + ground; a missing, unsupported or ungrounded item, or a contradiction between stated numbers, ends the run as `refused` before any search
  2 a request an existing generator covers runs that generator and its own sealed record is reported in the same make.json shape
  3 screening: every candidate topology is judged at a few points of its box; only the KEEP most promising get the search budget
  4 search per topology: optimize2.minimize_problem (mass objective, judge rows as constraints), then a pattern search (Hooke and Jeeves 1961) on the same rounded grid
  5 final judge of the lightest design with IN_HAND to spare on every strength; a row that fails there raises that row's need in the search by the coarse/final ratio, and the next lightest design that meets
    the raised need goes up, so the first design to pass the final judge is the lightest one known to pass
  6 files, sealed record, report.md
Dimensions are rounded INSIDE the search: a free length moves on a 0.5 mm grid, a laser or sheet thickness is picked from the vendor stock list.
The judge runs in a worker process: a crash, a hang or a segfault in one design is logged and counts as a design that failed, never as a pass.
Counts, not clock time, limit the search, so a run repeats exactly for one seed (the one exception is a judge call killed at CALL_TIMEOUT_S; it is logged)."""
import contextlib
import copy
import hashlib
import heapq
import json
import math
import os
import re
import threading
import time
import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as Late
from concurrent.futures.process import BrokenProcessPool

from ..core.jobs import BadJob
from . import timber
from . import words as W
from .units import G0

LABEL = "simulation only, nothing built"
# the search settings below are MY CHOICE: sized so that a request with a 1 to 2 s coarse judge ends within about a minute on four processors
BUDGET = 54              # coarse judge calls over all topologies, screening included
BUDGET_ONE = 22          # the same when every topology has one free value at most: bisection and a pattern search need no more
SCREEN_U = (0.5, 0.85, 0.2)   # screening: every free value at the middle of its range, then at the high or the low fraction
KEEP = 3                 # topologies that get search budget
SHARE = (1, 1, 1)          # of the budget left after screening, by screening rank. They are searched side by side, so a longer search for one of them is what a person would wait for
GIVE_UP = 2.0            # a topology whose first passing designs weigh this many times the best part so far is dropped (the searches measured here took 0.5 to 0.8 off a first design)
MODEL_PART = 0.75        # of a topology's budget for the fitted model, the rest for the pattern search
ROUND = (1.0, 1.04, 1.1, 1.2)          # how much more than needed each design of a round should have by the fit. MY CHOICE
WIDER = 12               # steps in which the width of a bent part is tried once its sheet is the thickest that is bent. OUR CHOICE
TRIM = 10                # of a shape whose sizes were found together, the designs judged while each is thinned alone. MY CHOICE
NEAR, NEAR_STEP, NEAR_CALLS = 1.3, 2, 12          # a change to an earlier version is answered with the same shape while its weight moves by less than this factor; how many grid steps its sizes first move, and how many designs that may take where there is no ladder. MY CHOICE
FINAL_TRIES = 6          # final judge calls over all topologies
TRIES_PER_CAND = 3
RETRY_BUDGET = 14        # coarse judge calls after a design failed the final judge
MASS_BUDGET = 36         # the same for a search without the stated mass limit
RELAX_BUDGET = 24        # coarse judge calls for each relaxation that needs a new search
GRID_MM = 1.0            # MY CHOICE: whole millimetres are what a drawing for hand or CNC work normally uses, half ones where a size has few whole ones to choose from
HOPE = 0.6               # a shape whose largest design holds less than this share of its load is not searched between: sizes in between came within a tenth of the largest in the shapes measured here. MY CHOICE
SIXTEENTH = 25.4 / 16     # MY CHOICE: what a tape in inches is marked in, for a part asked for in inches
FEW = 8                  # fewer whole steps than this in a range, and it is stepped in halves. MY CHOICE
STEEP = 1.8              # how fast a margin grows with the thickness, as a power, before two designs have shown it: 2 in bending, 1 in tension. Only chooses what to judge next
DEAR = 1.2               # from this effort on (synth: how dear a shape is to make beside a plain one) a shape waits for what the plain ones weigh
LIGHT_G = 150.0          # and is not tried when a plain one that meets everything weighs less than this: nobody mills pockets or ribs to save a few grams. MY CHOICE
WOOD_HOPE = 0.9          # the same for a bracket sawn from wood: 22 designs between the sizes never came above the largest, 0.86, on a walnut bracket (2 Jan 2027), and the time goes into finding what does hold. MY CHOICE
GRADE_S = 120            # what the other grades may take together, on top of SEARCH_S, when the request leaves the grade open
FINAL_S = 90             # after this long in final judging no further design goes up (the first always does); a failure cut short so says so
SEARCH_S, RELAX_S = 130, 60   # clock guards on the whole search and on the search for a relaxation after a failure
WOOD_RELAX_S = 150        # the same for a bracket sawn from wood: its final check takes longer, and there are more things of our own to try than one. MY CHOICE
GUESS_S = 90             # and on moving the reader's own guesses (guesses.py)
CALL_TIMEOUT_S = {"coarse": 120, "final": 240}


class Refused(Exception):
    """the request was not accepted: missing, unsupported, contradictory, or no family for it. feedback, facts: sentences for the two readers' next tries; none when there is nothing to read again"""

    def __init__(self, why, feedback=None, facts=None):
        super().__init__(why)
        self.feedback, self.facts = list(feedback or []), list(facts or [])


# ------------------------------------------------------------------------------------------------------------- stages

def default_stages():
    """the other lanes' modules, imported on first use"""
    from . import judge, schema, synth

    def parse(text):
        from .parse import parse as f
        return f(text)
    def read(answer, text, facts):
        from .llm_spec import accept
        return accept(answer, text, facts)
    def candidates(spec):
        """a described solid is built as it is described. A family that only meets the interfaces would drop the shape the request asked for, and no row would say so"""
        if not spec.get("solid"):
            return synth.candidates(spec)
        from .synth import described
        return described.make(spec) if described.match(spec) is None else []
    def why_none(spec):
        if not spec.get("solid"):
            return synth.why_none(spec)
        from .synth import described
        return f"described: {described.match(spec)}"
    return {"parse": parse, "read": read, "facts": measure_facts, "validate": schema.validate, "ground": schema.ground, "candidates": candidates, "why_none": why_none, "judge": judge.judge, "mass": mass_of, "quick": quick_facts}


def measure_facts(result, facts, spec, cand, params, level):
    """the second reading's facts measured on the judge's own solid (at the final level the one from the re-opened STEP file)"""
    from .judge import fact_rows
    return fact_rows(result["solid"], facts, spec, cand, params, result=result)


def quick_facts(facts, spec, cand, params):
    """the facts on one design without judging it (about 0.3 s, no FEA) -> rows. Rows that need the judge's loads are not to be read from here"""
    from ..cad import features as FT
    b = FT.build(cand["design"], params)
    if not b["ok"]:
        raise RuntimeError(b["error"])
    return measure_facts({"solid": b["solid"], "detail": {"params": b["params"]}}, facts, spec, cand, params, "coarse")


def mass_of(spec, cand, params):
    """grams of one design without judging it (about 0.1 s): lets the search pass over designs heavier than one that already meets every row"""
    from ..cad import features as FT
    from .matdb import MATERIALS
    b = FT.build(cand["design"], params)
    if not b["ok"]:
        raise RuntimeError(b["error"])
    return b["solid"].volume * MATERIALS[spec["material"]]["rho"] / 1000.0


def in_numbers(spec, params):
    """the spec with every position and size that is an expression of dims worked out for one design"""
    if not spec.get("dims"):
        return spec
    from . import schema as S
    E = S.env(spec, **{k: v for k, v in params.items() if k in spec["dims"]})
    def go(v):
        if isinstance(v, list):
            return [go(x) for x in v]
        return S._value(v, E, "interface") if isinstance(v, str) else v
    num = lambda i: {k: go(v) if k in ("at", "dx", "dy", "min", "max", "points", "count") or k.endswith("_mm") else v for k, v in i.items()}
    return {**spec, "interfaces": [num(i) for i in spec.get("interfaces") or []]}


def field_name(cand_id, params):
    """the file a design's stress field goes by"""
    return hashlib.sha1(json.dumps([cand_id, {k: float(v) if isinstance(v, (int, float)) else v for k, v in params.items()}], sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()[:16] + ".npz"


def _keep_field(cand, params, level):
    """with $PHLASMA_STRESS_DIR set, the final judge's own stress on the part's surface is kept there, for a picture of it. Nothing is solved again and no row changes. -> call it when the judge is done"""
    from . import judge as J
    top = os.environ.get("PHLASMA_STRESS_DIR")
    J.FIELD = {} if top and level == "final" else None

    def done():
        got, J.FIELD = J.FIELD, None
        if got:
            import numpy as np
            with contextlib.suppress(OSError):
                np.savez_compressed(os.path.join(top, field_name(cand["id"], params)), **{f"{n}|{k}": v for n, (case, d) in enumerate(got.items()) for k, v in {**d, "case": case}.items()})
    return done


def _judge_call(fn, spec, cand, params, level, facts=None, facts_fn=None):
    """runs in the worker; the solid stays there (it does not pickle). The facts of the second reading are measured on the same solid as the spec's own rows"""
    try:
        spec, t0 = in_numbers(spec, params), time.process_time()
        field = _keep_field(cand, params, level)
        r = fn(spec, cand, params, level=level)
        field()
        rows = r["rows"]
        if facts is not None and r.get("mass_g") is not None:
            extra = facts_fn(r, facts, spec, cand, params, level)
            if not extra and facts.get("facts"):
                raise RuntimeError("the facts of the second reading were not checked")
            rows = rows + [{**w, "source": "fact"} for w in extra]
        return {"rows": rows, "mass_g": r["mass_g"], "detail": r.get("detail"), "unmeasured": (r.get("detail") or {}).get("unmeasured") or [], "cpu_s": time.process_time() - t0}
    except Exception as e:  # noqa: BLE001 - a design the judge cannot build or measure is a failed design that says why
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}


def _mass_call(fn, spec, cand, params):
    try:
        return {"mass_g": float(fn(spec, cand, params))}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}


def _quick_call(fn, facts, spec, cand, params):
    try:
        return {"rows": [{k: r.get(k) for k in ("name", "ok", "margin", "value")} for r in fn(facts, in_numbers(spec, params), cand, params)]}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}


def _warm_call():
    """the slow imports, and the mesher's own process, before the first design arrives"""
    with contextlib.suppress(Exception):
        from build123d import Box

        from . import fem, judge  # noqa: F401
        fem.mesh_part(Box(2, 2, 2), 2.0)
    return {}


class Lanes:
    """`n` worker processes, each with its own queue place, so that a crash or a hang costs the one design it was on. What the search is waiting for goes before what was only sent ahead"""

    def __init__(self, n):
        self.n, self.heap, self.count, self.cv, self.open, self.threads, self.pools = n, [], 0, threading.Condition(), True, [], [None] * n

    def put(self, level, call, args, ahead=False):
        f = Future()
        f.what = (level, call, args)
        with self.cv:
            self.count += 1
            heapq.heappush(self.heap, (int(ahead), self.count, f))
            if len(self.threads) < self.n and len(self.threads) < len(self.heap):
                self.threads.append(threading.Thread(target=self._work, args=(len(self.threads),), daemon=True))
                self.threads[-1].start()
            self.cv.notify()
        return f

    def forget(self, fs):
        """take designs that were sent ahead, and that nobody waits for, out of the queue -> those that had not begun"""
        with self.cv:
            idle = {id(g) for a, _, g in self.heap if a and not g.running() and not g.done()} - {id(g) for a, _, g in self.heap if not a}
            out = [f for f in fs if id(f) in idle]
            gone = {id(f) for f in out}
            self.heap = [h for h in self.heap if id(h[2]) not in gone]
            heapq.heapify(self.heap)
        return out

    def hurry(self, f):
        """someone waits for it now"""
        with self.cv:
            self.count += 1
            if any(g is f for a, _, g in self.heap if a):
                heapq.heappush(self.heap, (0, self.count, f))          # the later copy is passed over once the first has run

    def _work(self, k):
        while True:
            with self.cv:
                while self.open and not self.heap:
                    self.cv.wait()
                if not self.open:
                    return
                f = heapq.heappop(self.heap)[2]
                if f.running() or f.done():          # the earlier of two copies, see hurry
                    continue
                f.set_running_or_notify_cancel()
            level, call, args = f.what
            f.set_result(self._one(k, level, call, args))

    def _one(self, k, level, call, args):
        try:
            if self.pools[k] is None:
                with _STARTING:
                    from ..cad.optimize2 import _start_pool
                    self.pools[k] = _start_pool(1)
            return self.pools[k].submit(call, *args).result(timeout=CALL_TIMEOUT_S[level])
        except Late:
            self._end(k)
            return {"error": f"Timeout: the {level} judge took over {CALL_TIMEOUT_S[level]} s on this design and was stopped"}
        except BrokenProcessPool:
            self._end(k)
            return {"error": "Crash: the geometry or FEA library crashed on this design (worker process died)"}
        except Exception as e:  # noqa: BLE001 - the lanes were closed under it, or the design does not pickle
            return {"error": f"{type(e).__name__}: {str(e)[:300]}"}

    def _end(self, k):
        pool, self.pools[k] = self.pools[k], None
        if pool is not None:
            for p in list((getattr(pool, "_processes", None) or {}).values()):
                p.terminate()
            pool.shutdown(wait=False, cancel_futures=True)

    def close(self):
        with self.cv:
            self.open, self.heap = False, []
            self.cv.notify_all()
        with _STARTING:
            for k in range(self.n):
                self._end(k)


_STARTING = threading.Lock()          # the main module is hidden while a worker starts, so they start one at a time


def lanes():
    """worker processes for one request: the processors this process may use, four at most (beyond that the search has nothing to send ahead), or $PHLASMA_MAKE_JOBS"""
    try:
        have = len(os.sched_getaffinity(0))
    except AttributeError:          # not on macOS or Windows
        have = os.cpu_count() or 1
    try:
        have = int(os.environ.get("PHLASMA_MAKE_JOBS") or have)
    except ValueError:
        pass
    return max(1, min(4, have))


class Judge:
    """judge.judge behind a cache, and by default behind a process boundary so that a crash or a hang costs one design, not the run. Several designs are judged at once: `ahead` sends the ones the search
    is likely to ask for next, and the answer is the same whenever it comes, so what is found does not depend on how many there are or which ends first"""

    def __init__(self, fn, log, isolate=True, mass=None, facts=None, facts_fn=None, quick=None, jobs=None):
        self.quickfn = quick
        self.fn, self.log, self.isolate, self.massfn = fn, log, isolate, mass
        self.facts, self.facts_fn, self.stop_at, self.stopped = facts, facts_fn, math.inf, False
        self.lanes, self.sent, self.early, self.cache, self.calls = None, {}, {}, {}, {"coarse": 0, "final": 0, "coarse_s": 0.0, "final_s": 0.0}
        self.jobs, self.lock = (jobs or lanes()) if isolate else 1, threading.RLock()
        self.watch, self.show, self.top = False, None, None          # watch: one log line for each design judged, for a window that shows the work. show: called with each new best design, to draw it
        self.plan = 0

    def warm(self):
        """start the worker processes while the shapes are still being drawn up"""
        if self.isolate and self.lanes is None:
            self.lanes = Lanes(self.jobs)
            for _ in range(self.jobs):
                self.lanes.put("coarse", _warm_call, (), ahead=True)

    @staticmethod
    def _key(spec, cand, params, level):
        return hashlib.sha1(json.dumps([spec, cand["id"], cand["design"], params, level], sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()

    def _send(self, spec, cand, params, level, ahead):
        with self.lock:
            if self.lanes is None:
                self.lanes = Lanes(self.jobs)
            key = self._key(spec, cand, params, level)
            if key not in self.sent:
                self.sent[key] = self.lanes.put(level, _judge_call, (self.fn, spec, cand, params, level, self.facts, self.facts_fn), ahead)
            elif not ahead:
                self.lanes.hurry(self.sent[key])
            return self.sent[key]

    def ahead(self, spec, cand, many, level="coarse"):
        """start judging designs that will probably be asked for. Nothing is counted or logged until they are. The ones sent ahead before for the same shape are no longer wanted unless they are in here"""
        if self.jobs < 2:
            return
        with self.lock:
            keys = {self._key(spec, cand, p, level): p for p in many}
            if level == "coarse" and self.lanes is not None:
                old = {k: f for k, (w, f) in self.early.items() if w == cand["id"] and k not in keys}
                gone = {id(f) for f in self.lanes.forget(list(old.values()))}
                for k, f in old.items():
                    self.early.pop(k)
                    if id(f) in gone:
                        self.sent.pop(k, None)
            for k, p in keys.items():
                f = self._send(spec, cand, p, level, True)
                if level == "coarse":
                    self.early[k] = (cand["id"], f)

    def __call__(self, spec, cand, params, level="coarse"):
        key = self._key(spec, cand, params, level)
        if key not in self.cache:
            t0 = time.time()
            args = (self.fn, spec, cand, params, level, self.facts, self.facts_fn)
            r = _clean(self._send(spec, cand, params, level, False).result() if self.isolate else _judge_call(*args))
            with self.lock:
                self.calls[level] += 1
                self.calls[level + "_s"] = round(self.calls[level + "_s"] + r.get("cpu_s", time.time() - t0), 1)          # of a processor: on a busy machine the clock says little
                if "error" in r:
                    self.log("design_error", "warn", candidate=cand["id"], level=level, params=params, error=r["error"])
                if self.watch:
                    self.log("judged", candidate=cand["id"], level=level, n=sum(self.calls[k] for k in ("coarse", "final")), of=self.plan or None, mass_g=r.get("mass_g"), failed=[w["name"] for w in r.get("rows") or [] if not w.get("ok")], error=r.get("error"), share=round(min(_loaded(r["rows"]).values()), 3) if _loaded(r.get("rows") or []) else None,
                             design=hashlib.sha1(json.dumps([cand["id"], spec.get("material"), spec.get("process"), params], sort_keys=True, default=str).encode()).hexdigest()[:10])
                self.cache[key] = r
                if self.show and level == "coarse" and "error" not in r:
                    new = (any(not w["ok"] for w in r["rows"]) or min(_strong(r["rows"]).values(), default=IN_HAND[0]) < IN_HAND[0], r["mass_g"])          # what passes before what does not, then the lighter
                    if self.top is None or self.top[0] and new[0] or not new[0] and new < self.top:
                        self.top = new
                        self.show(self.log, spec, cand, params, r["mass_g"], all(w["ok"] for w in r["rows"]))
        return self.cache[key]

    def late(self):
        """True once the search's clock guard has run out. Only a slow machine or a slow mesh gets here; make.json then says so, because such a run may not repeat exactly"""
        self.stopped = self.stopped or time.time() > self.stop_at
        return time.time() > self.stop_at

    def mass(self, spec, cand, params):
        """grams, or None when it cannot be told without the judge"""
        return self.masses(spec, cand, [params])[0]

    def masses(self, spec, cand, many):
        return [r.get("mass_g") for r in self._all([(_mass_call, self.massfn, spec, cand, p) for p in many])] if self.massfn else [None] * len(many)

    def quick(self, spec, cand, params):
        """{fact row name: margin, at least 1 when it holds} of a design that is only built and measured; {} when that cannot be told"""
        r = self._all([(_quick_call, self.quickfn, self.facts, spec, cand, params)])[0] if self.quickfn and self.facts else {}
        return {w["name"]: (1.0 if w["ok"] else min(0.999, float(w["margin"] or 0.0))) for w in r.get("rows") or []}

    def _all(self, calls):
        if not self.isolate:
            return [c[0](*c[1:]) for c in calls]
        with self.lock:
            if self.lanes is None:
                self.lanes = Lanes(self.jobs)
            fs = [self.lanes.put("coarse", c[0], c[1:]) for c in calls]
        return [f.result() for f in fs]

    def close(self):
        if self.lanes is not None:
            self.lanes.close()
            self.lanes, self.sent, self.early = None, {}, {}


def _clean(r):
    """a judge result with no rows, no mass or a row without a clear pass is not a pass"""
    if "error" in r:
        return r
    if not r.get("rows"):
        return {"error": "the judge returned no rows"}
    m = r.get("mass_g")
    if m is None and not all(w.get("ok") for w in r["rows"]):     # the judge could not build it and says so in its first row
        return {"error": next(w.get("method") or w["name"] for w in r["rows"] if not w.get("ok"))}
    if not isinstance(m, (int, float)) or not math.isfinite(m) or m <= 0:
        return {"error": f"the judge returned no usable mass ({m})"}
    rows = []
    for w in r["rows"]:
        w = dict(w)
        w["ok"] = bool(w.get("ok") or False)
        w.setdefault("required", 1.0)
        m = w.get("margin")
        w["margin"] = float(m) if isinstance(m, (int, float)) and not math.isnan(m) else (math.inf if w["ok"] else 0.0)
        rows.append(w)
    return {**r, "rows": rows}


def violations(rows, floors=None):
    """{row: g}, g <= 0 when met (optimize2.rows_to_constraints). floors: {row: factor > 1} learnt from a final judge that came out lower than the coarse one"""
    from ..cad.optimize2 import rows_to_constraints
    return rows_to_constraints([{**r, "required": float(r["required"]) * (floors or {}).get(r["name"], 1.0)} for r in rows])


# ------------------------------------------------------------------------------------------------------------- contradictions

_FACE_UV = {"x": (1, 2), "y": (0, 2), "z": (0, 1)}
AX = "xyz"


def _screw_d(itf):
    """nominal diameter: a lower bound on the real hole, so a clash found with it is certain"""
    if itf.get("d_mm"):
        return float(itf["d_mm"])
    try:
        return float(str(itf.get("screw") or "M0").upper().lstrip("M").split("X")[0])
    except ValueError:
        return 0.0


def _extent_uv(itf):
    """(du, dv, what) the interface itself needs on its face, from stated numbers only"""
    k, d = itf["kind"], _screw_d(itf)
    if k == "bolt_pattern":
        if itf.get("points"):
            us, vs = [p[0] for p in itf["points"]], [p[1] for p in itf["points"]]
            return max(us) - min(us) + d, max(vs) - min(vs) + d, "hole pattern"
        if itf.get("bcd_mm"):
            n = int(itf.get("count") or 0)                       # the narrowest the pattern can be across any direction (the angle of the first hole may be free)
            s = float(itf["bcd_mm"]) * (math.cos(math.pi / n) if n > 2 else 0.0) + d
            return s, s, "bolt circle"
        if itf.get("layout") == "line":
            k = max(1, int(itf.get("count") or 2) - 1)
            return float(itf.get("dx") or 0) * k + d, float(itf.get("dy") or 0) * k + d, "hole pattern"
        return float(itf.get("dx") or 0) + d, float(itf.get("dy") or 0) + d, "hole pattern"
    if k in ("bore", "boss"):
        return d, d, k
    if k == "pad":
        return float(itf.get("w_mm") or itf.get("d_mm") or 0), float(itf.get("h_mm") or itf.get("d_mm") or 0), "pad"
    if k == "slot":
        w, l = float(itf.get("w_mm") or 0), float(itf.get("l_mm") or 0)
        from .schema import turn
        c, s = turn(itf.get("along", "u"))
        return abs(c) * (l - w) + w, abs(s) * (l - w) + w, "slot"
    if k == "cavity":
        return float(itf.get("w_mm") or 0), float(itf.get("l_mm") or 0), "cavity"
    return 0.0, 0.0, k


def _numbers_only(spec):
    """the spec with every interface or size value that is still an expression set to null: only stated numbers can contradict each other before the search"""
    def go(v, k=None):
        if isinstance(v, dict):
            return {a: go(b, a) for a, b in v.items()}
        if isinstance(v, list):
            return [go(b, k) for b in v]
        return None if isinstance(v, str) and (k in ("at", "dx", "dy", "min", "max", "eq", "points", "value", "count") or str(k).endswith("_mm")) else v
    s = {**spec, **{k: go(spec.get(k) or d) for k, d in (("interfaces", []), ("size_mm", {}), ("keepouts", []), ("limits", {}), ("stated_dims", []))}}
    s["size_mm"] = {a: {k: v for k, v in c.items() if v is not None} for a, c in s["size_mm"].items()}
    s["keepouts"] = [k for k in s["keepouts"] if None not in k["min"] + k["max"]]
    s["stated_dims"] = [d for d in s["stated_dims"] if d.get("value") is not None]
    for i in s["interfaces"]:
        if i.get("points") and any(None in q for q in i["points"]):
            i["points"] = None
    return s


def contradictions(spec):
    """stated numbers that cannot all be true, found before any search. One plain sentence each; empty = none found (which does not prove the request can be met)"""
    out, spec = [], _numbers_only(spec)
    size = spec.get("size_mm") or {}
    top = {}
    for a, s in size.items():
        hi = min([float(s[k]) for k in ("eq", "max") if s.get(k) is not None], default=None)
        lo = max([float(s[k]) for k in ("eq", "min") if s.get(k) is not None], default=None)
        if hi is not None:
            top[a] = hi
        if hi is not None and lo is not None and lo > hi + 1e-9:
            out.append(f"the overall {a} size must be at least {lo:g} mm and at most {hi:g} mm at the same time")
    span = {a: [] for a in AX}                                    # known material extents along each axis
    for itf in spec.get("interfaces") or []:
        if itf["kind"] == "region" or not itf.get("normal"):      # a box that picks a surface, not a shape of its own
            continue
        n = itf["normal"][-1]
        ext = _extent_uv(itf)
        for j, e in zip(_FACE_UV[n], ext[:2]):
            a = AX[j]
            if a in top and e > 0 and (e > top[a] + 1e-9 or (e >= top[a] - 1e-9 and itf["kind"] not in ("pad", "boss"))):      # a hole as wide as the part leaves no wall
                out.append(f"{itf['id']}: its {ext[2]} takes {e:g} mm along {a} but the part may be only {top[a]:g} mm there")
            at = (itf.get("at") or [None] * 3)[j]
            if at is not None:
                span[a] += [float(at) - e / 2, float(at) + e / 2]
        at = (itf.get("at") or [None] * 3)[AX.index(n)]
        if at is not None:
            span[n].append(float(at))
        if itf["kind"] == "bolt_pattern":
            d, gaps = _screw_d(itf), [float(itf[k]) for k in ("dx", "dy") if itf.get(k)]
            if gaps and d and min(gaps) <= d:
                out.append(f"{itf['id']}: holes of at least {d:g} mm spaced {min(gaps):g} mm apart would run into each other")
        if itf["kind"] == "slot" and itf.get("w_mm") and itf.get("l_mm") and itf["l_mm"] < itf["w_mm"]:
            out.append(f"{itf['id']}: the slot is {itf['l_mm']:g} mm long but {itf['w_mm']:g} mm wide")
        depth = {"bore": itf.get("min_length_mm"), "boss": itf.get("length_mm"), "cavity": itf.get("depth_mm")}.get(itf["kind"])
        if depth and n in top and float(depth) > top[n] + 1e-9:
            out.append(f"{itf['id']}: needs {float(depth):g} mm along {n} but the part may be only {top[n]:g} mm there")
        for k in spec.get("keepouts") or []:
            p = itf.get("at") or [None] * 3
            if all(v is not None for v in p) and all(k["min"][i] + 1e-9 < p[i] < k["max"][i] - 1e-9 for i in range(3)):
                out.append(f"{itf['id']}: its position {p} is inside a keep-out")
    for a in AX:
        if a in top and len(span[a]) > 1 and not any(f" along {a} but" in x for x in out) and max(span[a]) - min(span[a]) > top[a] + 1e-6:
            out.append(f"the stated positions span {max(span[a]) - min(span[a]):g} mm along {a} but the part may be only {top[a]:g} mm there")
    lim = spec.get("limits") or {}
    for d in spec.get("stated_dims") or []:
        v = float(d["value"])
        if lim.get("min_wall_mm") and d["what"] in ("wall_thickness", "plate_thickness") and v < float(lim["min_wall_mm"]) - 1e-9:
            out.append(f"the stated {d['what'].replace('_', ' ')} of {v:g} mm is under the stated minimum wall of {float(lim['min_wall_mm']):g} mm")
        if len(top) == 3 and d["what"] in ("wall_thickness", "plate_thickness") and v > max(top.values()) + 1e-9:
            out.append(f"the stated {d['what'].replace('_', ' ')} of {v:g} mm is more than the largest overall size of {max(top.values()):g} mm")
    for k, v in lim.items():
        if v is not None and float(v) <= 0:
            out.append(f"{k} is {float(v):g}; it must be more than zero")
    return list(dict.fromkeys(out))


def defaults(spec):
    """a material and a process where the request names none, each listed in `assumed`"""
    from .matdb import MATERIALS
    s = copy.deepcopy(spec)
    if not s.get("process"):
        fam = (MATERIALS.get(s.get("material")) or {}).get("family")
        s["process"] = "fdm" if fam == "printed" else "cnc"
        s["assumed"] = (s.get("assumed") or []) + [{"key": "process", "value": s["process"], "why": "the request names no process; MY CHOICE: printed for a filament material, else CNC machining"}]
    if not s.get("material"):
        s["material"] = "PLA" if s["process"] == "fdm" else "6061_T6"
        s["assumed"] = (s.get("assumed") or []) + [{"key": "material", "value": s["material"], "why": "the request names no material; MY CHOICE: the common one for this process"}]
    return s


# ------------------------------------------------------------------------------------------------------------- variables

_STOCK_KEY = (("6061", "6061"), ("5052", "5052"), ("304", "304"), ("4130", "4130"), ("a36", "A36"), ("1018", "A36"), ("a1008", "A36"))


def stock_mm(material, inch=False):
    """sheet thicknesses that are sold, in mm, and where the list comes from (cad/buildable_rules.json). A request in millimetres gets the sheets sold in whole millimetres, where the metal
    is sold so; one in inches (`inch`) gets a laser vendor's list (SendCutSend, observed 2 Dec 2026; the 6061 list was read again on 1 Jan 2027), its 0.188 in read as the 3/16 in it is.
    Low-carbon steels use the A36 list."""
    rules = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cad", "buildable_rules.json")))["sheet"]
    m = str(material or "").lower()
    if m == "birch_ply":
        return list(timber.PLY), "a birch plywood mill's list, request/timber.py"
    k = next((v for p, v in _STOCK_KEY if p in m), None)
    if not inch and rules["stock_mm"].get(k):
        return [float(x) for x in rules["stock_mm"][k]], f"{k} sheets sold in millimetres, cad/buildable_rules.json"
    lst = [round(x * 16) / 16 if abs(x * 16 - round(x * 16)) < 0.02 else x for x in rules["stock_in"].get(k, [])]
    return [round(x * 25.4, 4) for x in lst], f"SendCutSend {k} sheet list, cad/buildable_rules.json" if lst else None


def variables(cand, spec):
    """the candidate's free values as optimize2 variables on a grid a workshop can read, the values that are fixed, and notes"""
    var, fixed, notes = [], {}, []
    flat_t = (cand.get("flat") or {}).get("thickness") or ("t" if spec.get("process") == "sheet" and cand.get("family") in ("angle", "channel") else None)          # a bent part starts from a sheet that is sold, too
    for name, v in cand["free"].items():
        s = {"low": v[0], "high": v[1]} if isinstance(v, (list, tuple)) else dict(v)
        s["name"] = name
        if "choices" in s or s.get("int"):
            if len(s.get("choices", [])) == 1 or ("choices" not in s and s["low"] == s["high"]):
                fixed[name] = s["choices"][0] if "choices" in s else int(s["low"])
            else:
                var.append(s)
            continue
        lo, hi = float(s["low"]), float(s["high"])
        if name == flat_t and (spec.get("process") in ("laser", "sheet") or timber.plywood(spec)):
            lst, src = stock_mm(spec.get("material"), spec.get("grid") == "in")
            ch = [t for t in lst if lo - 1e-6 <= t <= hi + 1e-6]
            if ch:
                notes.append(f"{name} from stock: {src}")
                if len(ch) == 1:
                    fixed[name] = ch[0]
                else:
                    var.append({"name": name, "choices": ch})
                continue
            notes.append(f"{name}: no stock sheet for {spec.get('material')} between {lo:g} and {hi:g} mm in the list, so the thickness is not a stock size")
        if hi - lo < 1e-9:
            fixed[name] = lo
            continue
        inch = spec.get("grid") == "in"          # a part asked for in inches is cut to a tape in inches
        step = float(s.get("step") or (SIXTEENTH if inch else GRID_MM))
        if not s.get("step") and hi - lo < FEW * step:
            fits = lambda q: math.floor(hi / q + 1e-9) > math.ceil(lo / q - 1e-9)
            step = (SIXTEENTH if fits(SIXTEENTH) else SIXTEENTH / 4) if inch else 0.5 if fits(0.5) else 0.1      # a tenth (a 64th) only where not even two halves (sixteenths) fit
        g0, g1 = math.ceil(lo / step - 1e-9) * step, math.floor(hi / step + 1e-9) * step
        if s.get("step"):
            g0, g1 = lo, lo + math.floor((hi - lo) / step + 1e-9) * step
        if g1 - g0 < 1e-9:
            fixed[name] = round(g0 if g0 <= hi + 1e-9 else lo, 6)
            continue
        var.append({"name": name, "low": round(g0, 6), "high": round(g1, 6), "step": step})
    return var, fixed, notes


# the shape a request names, where the spec has no key for it and a lighter family would otherwise win (an L bracket must not come out as a hook). MY CHOICE of words
SHAPES = ((r"\b(?:l|angle|right[- ]angled?|90[- ]degree)[- ](?:shaped[- ])?bracket", "angle", "an L bracket"), (r"\bhooks?\b", "peg", "a hook"), (r"\bT[- ]?(?:shaped? |section )?(?:bracket|plate|profile|section|bar)\b|\btee[- ]bracket\b", "tee", "a T bracket"))


def named_shape(spec, cands):
    """(candidates of the family the request names, the ones left out, what it is called); all of them when it names none or that family has no candidate"""
    for pat, fam, what in SHAPES:
        if re.search(pat, spec.get("text") or "", re.I):
            if fam == "tee" and not any(c.get("family") in (fam, "described") for c in cands):
                from .synth import tee
                raise Refused(f"{what} was asked for, and this one can't be made: {tee.match(spec) or 'its screws are too close together for a shelf between them, or a stated size leaves no room'}")
            keep = [c for c in cands if c.get("family") in (fam, "described")]      # a described solid is the reader's own picture of the named shape
            if any(c["family"] == fam for c in keep):
                return keep, [c for c in cands if c not in keep], what
    return cands, [], None


# ------------------------------------------------------------------------------------------------------------- search

def _wooden(spec):
    from .matdb import MATERIALS
    return (MATERIALS.get(spec.get("material")) or {}).get("family") == "wood"


class Topology:
    """one candidate, its grid, and every design of it judged so far"""

    def __init__(self, cand, spec, judge, log):
        from ..cad.optimize2 import Space
        self.cand, self.spec, self.judge, self.log = cand, spec, judge, log
        self.vars, self.fixed, self.notes = variables(cand, spec)
        self.space = Space(self.vars) if self.vars else None
        self.seen, self.masses, self.floors, self.finals, self.barred = {}, {}, {}, 0, set()
        self.sure = []                                            # designs the final judge passed that have less in hand than is kept
        self.again = False                                        # has a design that passed by a hair been passed over for a stouter one already
        self.why, self.stop_at, self.fast, self.known, self.climbed, self.skipped = None, 0, [], [], False, False
        self.corner = CORNER if "r" in (cand.get("free") or {}) or "r_in" in ((cand.get("design") or {}).get("params") or {}) else 1.0
        if _wooden(spec) and spec.get("loads"):
            self.corner = 1.0 if any(i.get("wood_screw") for i in spec.get("interfaces") or []) else WOOD_LOW
        self.asked = self.corner                                  # what a fresh search of this kind of part asks for
        self.reads = WOOD_READS if self.corner == WOOD_LOW else self.corner          # of that, what the quick mesh may have read too kindly
        self.spares = list(IN_HAND) if spec.get("loads") else [1.0]          # how much more than it needs each strength is asked for: the first of these that some design has
        self.effort = float(cand.get("effort") or 1.0)
        self.lean = {s["name"]: self._value(s, min(s["_bins"] - 1, max(0, self._index(s, cand["lean"][s["name"]])))) for s in (self.space.specs if self.space else []) if s["name"] in (cand.get("lean") or {})}
        self.round = 0.0                                          # the smallest inside radius to offer, once the final judge has shown that the quick mesh cannot be trusted at a smaller one

    def key(self, p):
        return tuple((k, p[k]) for k in sorted(p))

    def point(self, u):
        return {**self.space.decode([u] * self.space.n), **self.lean} if self.space else {}

    def ev(self, free):
        """one coarse judge call (cached) -> record"""
        p = {**self.fixed, **free}
        k = self.key(p)
        if k not in self.seen:
            r = self.judge(self.spec, self.cand, p)
            self.seen[k] = {"params": p, "free": dict(free), **r}
        return self.seen[k]

    def ahead(self, frees):
        """have these judged while the search thinks about the first of them"""
        self.judge.ahead(self.spec, self.cand, [p for p in ({**self.fixed, **f} for f in frees) if self.key(p) not in self.seen])

    def g(self, rec):
        if "error" in rec:
            return {"build": 10.0}
        r = rec["params"].get("r")
        return {**violations(rec["rows"], {r["name"]: self.need(r["name"]) for r in rec["rows"]}), **({"round": 1.0 - r / self.round} if isinstance(r, (int, float)) and r < self.round else {})}

    def need(self, name):
        """how much more than its limit a row must have in the search"""
        spare = self.spares[0] if STRONG.match(name) else 1.0
        return max(self.floors.get(name, 1.0) * spare, 1.0 if not name.startswith("strength (") else self.corner if spare == 1.0 else max(1.0, min(self.corner, self.reads) * spare))

    def settle(self):
        """ask for less in hand until some design judged so far has it: what the request fixes may leave no room for more. -> False when nothing holds at all"""
        while not self.feasible():
            if len(self.spares) > 1:
                self.spares.pop(0)
            elif self.corner > 1.0:                               # nothing has the extra a corner is asked for: what just holds goes up
                self.corner = 1.0
            else:
                return False
        return True

    def rank(self, rec):
        v = sum(max(0.0, x) for x in self.g(rec).values())
        return (0, rec["mass_g"]) if v <= 1e-9 else (1, v)

    def feasible(self):
        """designs that meet every row (with what the final judge taught), lightest first"""
        ok = [r for k, r in self.seen.items() if k not in self.barred and self.rank(r)[0] == 0 and not self.skipped]
        return sorted(ok, key=lambda r: (r["mass_g"], str(r["params"])))

    def best(self):
        return min(self.seen.values(), key=lambda r: (*self.rank(r), str(r["params"]))) if self.seen else None

    def screen(self):
        """the middle of the box, then towards thin when that holds and towards thick when it does not"""
        if not self.space:                                        # nothing to choose: its mass orders it, the final judge is its first and only judge
            m = self.judge.mass(self.spec, self.cand, self.fixed)
            if m is not None:
                self.seen[self.key(self.fixed)] = {"params": dict(self.fixed), "free": {}, "rows": [], "mass_g": m, "unjudged": True}
                return
        if self.lean:
            self.climbed = self.climb()
            if self.climbed:
                return
        if self.space:
            self.ahead([self.point(SCREEN_U[0]), self.point(SCREEN_U[2])])
        r = self.ev(self.point(SCREEN_U[0]))
        if self.space:
            self.ev(self.point(SCREEN_U[2] if self.rank(r)[0] == 0 else SCREEN_U[1]))

    def begin(self, params):
        """judge a design of an earlier run, when it lies on this search's grid and in its ranges"""
        free = {}
        for s in self.space.specs:
            v = params.get(s["name"])
            try:
                i = self._index(s, v)
            except (TypeError, ValueError):
                return
            if not 0 <= i < s["_bins"]:
                return
            free[s["name"]] = self._value(s, i)
        self.known.append(self.ev(free))

    def climb(self, most=10):
        """for a shape whose other sizes follow rules of proportion (`lean`): only what carries the load moves, all of it together, and the first step that holds where the one below it does not is
        the answer. Each design judged says about where that step is, and the one below it is judged at the same time. -> True when it was found"""
        main = [s for s in self.space.specs if s["name"] not in self.lean]
        if not self.lean or not main:
            return False
        full, n = max(s["_bins"] for s in main) - 1, len(self.seen)
        wide = next((s for s in self.space.specs if s["name"] == "e_width" and s["name"] in self.lean and self.spec.get("process") == "sheet" and s["_bins"] > 1), None)
        top = full + (min(WIDER, wide["_bins"] - 1) if wide else 0)          # sheet ends at the thickest a shop bends: past that it can still be wider
        at = lambda i: {**self.lean, **{s["name"]: self._value(s, round(min(i, full) / max(full, 1) * (s["_bins"] - 1))) for s in main}, **({wide["name"]: self._value(wide, round((i - full) / (top - full) * (wide["_bins"] - 1)))} if i > full else {})}
        size = lambda i: float(at(i)[main[0]["name"]]) * (1 + max(0, i - full) / max(top - full, 1)) ** (1 / STEEP)          # about twice as wide at the end of it
        was = next((k for r in self.known for k in range(top + 1) if at(k) == r["free"]), None)          # the version before this one, when it is on the ladder
        want, share = [0, round(0.3 * full)] if was is None else [was, max(0, was - 1)], {}
        while len(self.seen) < n + most and not self.judge.late():
            self.ahead([at(k) for k in want])
            for k in dict.fromkeys(want):
                r = self.ev(at(k))
                if "error" not in r:
                    g = self.g(r)
                    load = [1 - v for w, v in g.items() if w.startswith(("strength", "deflection"))]
                    share[k] = (max(g.values(), default=0.0) <= 1e-9, min(load, default=1.0))          # holds, and the least margin of what the load does over its need
            ok, no = [k for k, v in share.items() if v[0]], [k for k, v in share.items() if not v[0]]
            if top in no and not ok and len(self.spares) > 1:     # the largest of this shape has less in hand than that: then as much as there is
                self.spares.pop(0)
                want = []
                again = {k: self.g(self.ev(at(k))) for k in share}
                share = {k: (max(g.values(), default=0.0) <= 1e-9, min([1 - v for w, v in g.items() if w.startswith(("strength", "deflection"))], default=1.0)) for k, g in again.items()}
                if any(v[0] for v in share.values()):
                    continue
                ok, no = [], list(share)
            lo, hi = max(no, default=-1), min(ok, default=top + 1)
            if lo > hi or not share:                              # a thicker one is worse: nothing here climbs
                return False
            if hi == lo + 1:
                return bool(ok)
            near, p = sorted(share, key=lambda k: abs(math.log(max(share[k][1], 1e-3))))[:2], STEEP
            a, b = near[0], near[-1]
            if size(a) != size(b) and min(share[a][1], share[b][1]) > 1e-3:
                p = min(3.0, max(0.5, math.log(share[a][1] / share[b][1]) / math.log(size(a) / size(b))))
            need = size(a) * (1 / max(share[a][1], 1e-3)) ** (1 / p)
            i = min(hi - 1, max(lo + 1, next((k for k in range(top + 1) if size(k) >= need * 0.995), top)))
            if self.known:                                        # after a small change this is nearly always the one: its finer check starts beside the quick one
                self.judge.ahead(self.spec, self.cand, [{**self.fixed, **at(i)}], "final")
            want = [i, *([i - 1] if i - 1 > lo else []), *([i + 1] if i + 1 < hi and i - 1 <= lo else [])]
        return False

    def near(self):
        """the same shape as the version before this one, a few steps from where that one ended: a small change moves the answer little. -> True when a design that holds was found and it weighs about what the
        one before did. Then no other shape is drawn up again; when it is False, the search goes over all of them as if there had been no earlier version"""
        if not self.space:                                        # every size is held, as after "give it more room": there is this one design, and the final judge says whether it holds
            self.screen()
            return bool(self.seen)
        was = [r for r in self.known if "error" not in r]
        if not was:
            return False
        self.climbed = bool(self.lean) and self.climb()
        if self.climbed:
            self.search(0, 0)
        else:
            self.pattern(len(self.seen) + NEAR_CALLS, start=min(was, key=self.rank), first=NEAR_STEP)
        b = self.best()
        return self.rank(b)[0] == 0 and 1 / NEAR <= b["mass_g"] / was[0]["mass_g"] <= NEAR

    def too_dear(self, beat):
        """beside a plain shape that holds at `beat` grams: can this one, at its very lightest, not save enough to be worth the machining? Then no check of its strength can make it the better choice"""
        if beat is math.inf or self.effort < DEAR or self.known:
            return False
        low = self.point(0.0)
        m = self.judge.mass(self.spec, self.cand, {**self.fixed, **low})
        if m is None or beat >= LIGHT_G and (not self.lean or m * self.effort < beat):          # without `lean`, the low end of every range need not be the lightest design
            return False
        self.seen[self.key({**self.fixed, **low})] = {"params": {**self.fixed, **low}, "free": low, "rows": [], "mass_g": m, "unjudged": True}
        self.why = f"not tried: the plain shape holds at {beat:.3g} g, and what this one could save isn't worth the extra machining"
        self.skipped = True
        return True

    def diagonal(self, steps=2):
        """halve the gap between the thinnest box fraction that holds and the thickest that does not: a good start for the pattern search at one call a step"""
        at = {u: self.ev(self.point(u)) for u in SCREEN_U if self.key({**self.fixed, **self.point(u)}) in self.seen}
        for _ in range(steps):
            ok, no = [u for u, r in at.items() if self.rank(r)[0] == 0], [u for u, r in at.items() if self.rank(r)[0]]
            if not ok or (no and max(no) > min(ok)):
                return
            u = (min(ok) + max(no or [0.0])) / 2
            at[u] = self.ev(self.point(u))

    def stuck(self):
        """names of failing rows that read the same at five designs from one end of the box to the other: no free value moves them, so a search cannot mend them"""
        if self.space is None or self.rank(self.best())[0] == 0:
            return []
        same = None
        for u in (*SCREEN_U, 1.0, 0.0):
            if self.judge.late():
                return []
            r = self.ev(self.point(u))
            if "error" in r:
                return []
            bad = {w["name"]: w["value"] for w in r["rows"] if not w["ok"] and isinstance(w.get("value"), (int, float)) and w.get("source") in ("stated", "rule", "fact")}
            same = bad if same is None else {k: v for k, v in same.items() if k in bad and abs(bad[k] - v) <= 1e-9 * max(1.0, abs(v))}
            if not same:
                return []
        return sorted(same)

    def hopeless(self, beat=math.inf):
        """does even the strongest design seen, with one of the largest this shape can be among them, hold less than HOPE of its load? Then the sizes between will not do it either, and the time goes into what would"""
        if self.rank(self.best())[0] == 0:
            return False
        held = lambda most: max((min(v.values()) for r in self.seen.values() if "error" not in r and r["mass_g"] <= most for v in [_loaded(r["rows"])] if v), default=1.0)
        light = held(beat) if beat < math.inf else 1.0
        if light < HOPE:                                          # another shape holds already, and none of this one's as light as that comes near
            self.why = f"not searched further: as light as the {beat:.4g} g of the best part by then, it holds {light:.2f} of what is needed"
            return True
        self.ahead([self.point(1.0), {s["name"]: self._value(s, s["_bins"] - 1) for s in self.space.specs}])
        self.ev(self.point(1.0))
        self.ev({s["name"]: self._value(s, s["_bins"] - 1) for s in self.space.specs})
        top = held(math.inf)
        hope = WOOD_HOPE if timber.sawn(self.spec) else HOPE
        if top < hope:
            self.why = f"not searched further: the strongest of its designs, the largest among them, holds {top:.2f} of what is needed"
        return top < hope

    def out_of_reach(self):
        """names of facts that fail in every design judged and stay unmet when each free value in turn goes to the end of its range that helps, and then all together. These designs are only
        built and measured, so this is cheap beside a search that cannot end well. Not a proof: a fact met only inside the box, by values at neither end, is missed by it, so the middle designs count too"""
        b = self.best()
        if not self.vars or "error" in b or self.rank(b)[0] == 0:
            return []
        out = []
        done = [r for r in self.seen.values() if "error" not in r]
        for w in [w for w in b["rows"] if w.get("source") == "fact" and not w["ok"]]:
            n = w["name"]
            if any(v["ok"] for r in done for v in r["rows"] if v["name"] == n):
                continue
            at, top = dict(b["free"]), {}
            base = self.judge.quick(self.spec, self.cand, {**self.fixed, **at}).get(n)
            if base is None or base >= 1:                         # only measurable with the judge's own result
                continue
            for s in self.space.specs:
                ends = {v: self.judge.quick(self.spec, self.cand, {**self.fixed, **at, s["name"]: v}).get(n, -1.0) for v in (self._value(s, 0), self._value(s, s["_bins"] - 1))}
                v = max(ends, key=ends.get)
                if ends[v] >= 1:
                    break
                if ends[v] > base:
                    top[s["name"]] = v
            else:
                if self.judge.quick(self.spec, self.cand, {**self.fixed, **at, **top}).get(n, 1.0) < 1:
                    out.append(n)
        return out

    def search(self, budget, seed, beat=math.inf):
        """optimize2 over the grid, then a pattern search from its best design; `budget` counts new judge calls"""
        if not self.space:
            return
        if self.climbed:                                          # all of it was thinned together: what one of several thicknesses can still give up alone
            if not self.why and len([s for s in self.space.specs if s["name"] not in self.lean]) > 1 and self.rank(self.best())[1] <= GIVE_UP * beat:
                self.pattern(len(self.seen) + TRIM, start=self.best())
            return
        self.fast = self.stuck()
        if self.fast:
            self.why = f"not searched further: {', '.join(self.fast)} fails by the same amount whatever the free dimensions are"
            return
        self.fast = self.out_of_reach()
        if self.fast:
            self.why = f"not searched further: {', '.join(self.fast)} is not met at either end of any free dimension, nor at all the better ends together"
            return
        if self.hopeless(beat):
            return
        start = len(self.seen)
        self.stop_at = start + budget
        self.diagonal()
        r, m = self.rank(self.best())
        if r == 0 and m > GIVE_UP * beat:
            self.why = f"not searched further: {m:.4g} g after its first designs, against {beat:.4g} g for the best part by then"
            return
        self.model(start + int(budget * MODEL_PART), seed)
        self.pattern(start + budget)
        if len(self.spares) > 1 and not self.feasible() and self.settle() and not self.judge.late():          # nothing has that much in hand: the lightest of what there is, from the design that came nearest
            self.pattern(len(self.seen) + RETRY_BUDGET, start=self.best())

    def model(self, stop, seed):
        """a straight-line fit of the log of every margin and of the mass over the free values, near the best design, and the lightest designs it believes in judged four at a time: ROUND designs that
        ask a little more of the fit each, so that one of them holds even where it is somewhat off. Only what was judged counts; the fit only chooses what to judge. The same few rows that bind in
        a bracket or a plate go nearly as powers of its thicknesses, which is why this needs fewer designs than a search that knows nothing about them"""
        import numpy as np
        specs, n, rng, reach, idle = self.space.specs, self.space.n, np.random.default_rng(seed), 0.35, 0
        bins = np.array([s["_bins"] for s in specs], float)
        unit = lambda f: np.array([self._index(s, f[s["name"]]) for s in specs]) / np.maximum(bins - 1, 1)
        scattered = [{s["name"]: self._value(s, min(s["_bins"] - 1, int(x * s["_bins"]))) for s, x in zip(specs, q)} for q in rng.permuted(np.tile((np.arange(8) + 0.5) / 8, (n, 1)), axis=1).T]          # a Latin square over the whole box
        while len(self.seen) < stop and idle < 3 and not self.judge.late():
            b = self.best()
            if scattered and self.rank(b)[0]:                     # nothing holds yet, or nothing could be built where the search began: look elsewhere too
                some, scattered = scattered[:4][:stop - len(self.seen)], scattered[4:]
                self.ahead(some)
                for f in some:
                    self.ev(f)
                continue
            if "error" in b or not b["rows"]:
                return
            good = [r for r in self.seen.values() if "error" not in r and r["rows"]]
            u0 = unit(b["free"])
            D = np.array([unit(r["free"]) - u0 for r in good])
            w = np.exp(-(D ** 2).sum(1) / (2 * 0.35 ** 2)) + 1e-3          # near designs count most. MY CHOICE
            names = [r["name"] for r in b["rows"] if all(any(q["name"] == r["name"] for q in x["rows"]) for x in good)]
            G = np.array([[g.get(k, 1.0) for k in names] for g in map(self.g, good)])          # g = 1 - margin/need, so 1 - g is the margin over the need
            Y = np.column_stack([np.log(np.clip(1 - G, 1e-3, 50.0)), np.log([r["mass_g"] for r in good])])
            A = np.column_stack([np.ones(len(D)), D])
            W = A * w[:, None]
            coef = np.linalg.solve(W.T @ A + np.diag([1e-9] + [2e-3] * n), W.T @ Y)
            free = bins > 1
            P = np.round((u0 + rng.uniform(-reach, reach, (4000, n)) * (rng.random((4000, n)) < 0.7)) * (bins - 1)) / np.maximum(bins - 1, 1)
            P = np.unique(np.clip(np.where(free, P, u0), 0, 1), axis=0)
            pred = np.column_stack([np.ones(len(P)), P - u0]) @ coef
            slack, mass = (pred[:, :-1].min(1) if names else np.zeros(len(P))), pred[:, -1]
            can = np.ones(len(P), bool) if self.rank(b)[0] else (mass < math.log(b["mass_g"] * 0.998)) & (slack > math.log(0.97))          # once one holds, only a lighter one that may hold is worth judging
            P, slack, mass = P[can], slack[can], mass[can]
            pick, seen = [], {tuple(np.round(unit(r["free"]), 9)) for r in self.seen.values()}
            for more in ROUND:
                for i in np.argsort(np.where(slack >= math.log(more), mass, 10 + mass - slack)):
                    k = tuple(np.round(P[i], 9))
                    if k not in seen and all(np.abs(P[i] - q).max() > 0.12 * reach for q in pick):
                        seen.add(k)
                        pick.append(P[i])
                        break
            frees = [{s["name"]: self._value(s, int(round(x * max(s["_bins"] - 1, 1)))) for s, x in zip(specs, q)} for q in pick][:stop - len(self.seen)]
            if not frees:
                return
            self.ahead(frees)
            was = self.rank(b)
            for f in frees:
                self.ev(f)
            now = self.rank(self.best())
            better = now[0] < was[0] or now[1] < was[1] * (0.99 if was[0] == 0 else 0.9)
            reach, idle = (reach, 0) if better else (reach / 2, idle + 1)

    def pattern(self, stop, start=None, first=None):
        """Hooke-Jeeves exploratory moves on the grid: step about an eighth of each range, halved down to one grid increment. Ends at a design no single increment improves, or at the budget"""
        b = start or self.best()
        if b is None or not self.space:
            return b
        bins = {s["name"]: s["_bins"] for s in self.space.specs}
        step = {n: max(1, min(first or k, k // 8)) for n, k in bins.items()}
        while len(self.seen) < stop and not self.judge.late():
            moved = False
            self.ahead(self._next(b, bins, step))
            for s in self.space.specs:
                n = s["name"]
                for sign in (-1, 1):
                    i = self._index(s, b["free"][n]) + sign * step[n]
                    if not 0 <= i < bins[n]:
                        continue
                    if len(self.seen) >= stop or self.judge.late():
                        return b
                    p = {**b["free"], n: self._value(s, i)}
                    if self.heavier(p, b):
                        continue
                    r = self.ev(p)
                    if self.rank(r) < self.rank(b):
                        b, moved = r, True
                        self.ahead(self._next(b, bins, step, n))
                        break
            if not moved:
                if all(v == 1 for v in step.values()):
                    break
                step = {n: max(1, v // 2) for n, v in step.items()}
        return b

    def _next(self, b, bins, step, after=None):
        """the moves the pattern search will look at next, as many as can be judged at once, if none before them is better. Only these are sent ahead"""
        out, names = [], [s["name"] for s in self.space.specs]
        specs = self.space.specs[names.index(after) + 1 if after else 0:]
        moves = [{**b["free"], s["name"]: self._value(s, i)} for s in specs for i in (self._index(s, b["free"][s["name"]]) + d * step[s["name"]] for d in (-1, 1)) if 0 <= i < bins[s["name"]]]
        if self.judge.jobs < 2:
            return []
        if not self.rank(b)[0]:
            new = [m for m in moves if self.key({**self.fixed, **m}) not in self.masses and self.key({**self.fixed, **m}) not in self.seen]
            for m, g in zip(new, self.judge.masses(self.spec, self.cand, [{**self.fixed, **m} for m in new])):
                self.masses[self.key({**self.fixed, **m})] = g
        for m in moves:
            if len(out) < self.judge.jobs and self.key({**self.fixed, **m}) not in self.seen and not self.heavier(m, b):
                out.append(m)
        return out

    def heavier(self, free, b):
        """True when b already meets every row and this design weighs as much or more: it cannot win, so it is not judged"""
        p = {**self.fixed, **free}
        k = self.key(p)
        if self.rank(b)[0] or k in self.seen:
            return False
        if k not in self.masses:
            self.masses[k] = self.judge.mass(self.spec, self.cand, p)
        return self.masses[k] is not None and self.masses[k] >= b["mass_g"] - 1e-9

    @staticmethod
    def _index(s, v):
        return s["choices"].index(v) if s["type"] == "cat" else int(round((float(v) - s["low"]) / float(s.get("step", 1) if s["type"] != "int" else 1)))

    @staticmethod
    def _value(s, i):
        return s["choices"][i] if s["type"] == "cat" else s["low"] + i if s["type"] == "int" else round(s["low"] + i * float(s["step"]), 12)


def search_all(spec, cands, judge, log, budget, seed, keep=KEEP, start=()):
    """screen every topology, search the promising ones. -> [Topology] in rank order. start: [{candidate, params}], designs an earlier run already found good; they are judged like any other"""
    def first(c, beat=math.inf):
        if judge.late():
            log("candidate_skipped", "warning", candidate=c.get("id"), why="time limit")
            return None
        try:
            t = Topology(c, spec, judge, log)
            for d in start:
                if d.get("candidate") == c["id"] and t.space:
                    t.begin(d.get("params") or {})
            if not t.too_dear(beat):
                t.screen()
            return t
        except Exception as e:  # noqa: BLE001 - a malformed candidate loses, it does not stop the others
            log("candidate_error", "error", candidate=c.get("id"), error=f"{type(e).__name__}: {e}")
            return None
    tops = []
    if start:                                                     # a change to an earlier version: its own shape first, and alone when that answers it
        mine = next((c for d in start for c in cands if c["id"] == d.get("candidate")), None)
        t = _from(mine, spec, judge, log, start) if mine else None
        if t is not None:
            b = t.best()
            log("searched", candidate=t.cand["id"], judged=len(t.seen), best=t.rank(b), params=b["params"], error=b.get("error"), near=True)
            rest = []
            for c in cands:
                if c is not mine:
                    o = Topology(c, spec, judge, log)
                    o.skipped, o.why = True, "not tried again: the shape of the version before this one still answers the request at about the same weight"
                    rest.append(o)
            return [t, *rest]
    dear = lambda c: (c.get("effort") or 1.0) if (c.get("effort") or 1.0) >= DEAR else 1.0
    for e in sorted({dear(c) for c in cands}):          # the simplest shapes first: what they weigh says which of the dearer ones can still be worth it
        beat = min((f["mass_g"] * t.effort for t in tops for f in t.feasible()[:1]), default=math.inf)
        tops += [t for t in _together(lambda c, b=beat: first(c, b), [c for c in cands if dear(c) == e], judge) if t is not None]
    for t in tops:
        b = t.best()
        log("screened", candidate=t.cand["id"], best=t.rank(b), params=b["params"], error=b.get("error"))
    tops.sort(key=lambda t: (t.skipped, t.rank(t.best()), t.cand["id"]))
    aside, tops = [t for t in tops if t.skipped], [t for t in tops if not t.skipped]
    most = max((len(t.vars) for t in tops), default=0)
    if most < 2:
        budget = min(budget, BUDGET_ONE)
    left = max(0, budget - sum(len(t.seen) for t in tops))
    share = SHARE[:min(keep, len(tops))]
    beat = min((t.rank(t.best())[1] for t in tops if t.rank(t.best())[0] == 0), default=math.inf)          # the lightest of the first designs: fixed before the searches start, so that none waits for another

    def search(it):
        i, t = it
        if i >= len(share):
            t.why = "not searched further: screening ranked it behind the topologies that were"
            return
        t.search(min(int(left * share[i] / sum(share)), 12 + 6 * len(t.vars)), seed, beat)          # a shape with few sizes is known after few designs. MY CHOICE
        b = t.best()
        log("searched", candidate=t.cand["id"], judged=len(t.seen), best=t.rank(b), params=b["params"], error=b.get("error"))
    _together(search, list(enumerate(tops)), judge)
    return tops + aside


def _from(c, spec, judge, log, start):
    """the shape of the version before, searched from where that one ended, or None when this change asks for more than a few steps"""
    try:
        t = Topology(c, spec, judge, log)
        for d in start:
            if d.get("candidate") == c["id"] and t.space:
                t.begin(d.get("params") or {})
        return t if t.near() else None
    except Exception as e:  # noqa: BLE001 - then the full search says what is wrong with it
        log("candidate_error", "error", candidate=c.get("id"), error=f"{type(e).__name__}: {e}")
        return None


def _together(f, items, judge):
    """f of every item, each in its own thread when there is more than one worker process. The results come in the order of the items"""
    if judge.jobs < 2 or len(items) < 2:
        return [f(x) for x in items]
    with ThreadPoolExecutor(len(items)) as ex:
        return list(ex.map(f, items))


def finalists(tops, judge, log, tries=FINAL_TRIES, seconds=FINAL_S):
    """the lightest design that passes the final judge -> (topology, record, final result) or (None, None, [failures])"""
    heap, n, fails, t0 = [], 0, [], time.time()

    def push(t):
        f = t.feasible()
        if f:
            heapq.heappush(heap, ((len(IN_HAND) - len(t.spares), f[0]["mass_g"] * t.effort), t.cand["id"], n, t, f[0]))          # what has enough in hand before what only just holds, then the lighter
    for t in tops:
        t.settle()
        push(t)
    held = []                                                     # designs that passed with less in hand than was meant
    if heap:
        log("finals", mass_g=min(heap, key=lambda h: h[:3])[4]["mass_g"])
    while heap and n < tries:
        line = [(t, rec) for *_, t, rec in sorted(heap, key=lambda h: h[:3])[:2]]          # the next one in line is judged beside it: for a shape on a ladder that is its own next step
        for t, rec in line if not line[0][0].climbed else [(line[0][0], r) for r in line[0][0].feasible()[:2]]:
            judge.ahead(t.spec, t.cand, [rec["params"]], "final")
        if n and time.time() - t0 > seconds:
            judge.stopped = True
            break
        _, _, _, t, rec = heapq.heappop(heap)
        n += 1
        t.finals += 1
        fin = judge(t.spec, t.cand, rec["params"], "final")
        missing = [] if "error" in fin else [r["name"] for r in rec["rows"] if r["name"] not in {w["name"] for w in fin["rows"]}]
        bad = [] if "error" in fin else [r for r in fin["rows"] if not r["ok"] or violations([r])[r["name"]] > 1e-9]
        log("final_judge", candidate=t.cand["id"], params=rec["params"], mass_g=fin.get("mass_g"), failed=[r["name"] for r in bad], not_checked=missing, error=fin.get("error"))
        if "error" not in fin and not bad and not missing:
            least = min(_strong(fin["rows"]).values(), default=math.inf)
            if least >= CLOSE or len(t.spares) < 2 or not t.space or t.again:
                held.append((-min(least, CLOSE), n, t, rec, fin))
                break
            held.append((-least, n, t, rec, fin))                 # it passes, by less than the calculation's own error: one more look, for the size above it
            t.again = True
            t.sure.append(rec)
            t.barred.add(t.key(rec["params"]))
            quick = _strong(rec["rows"])
            for k, v in _strong(fin["rows"]).items():
                if quick.get(k):
                    t.floors[k] = max(t.floors.get(k, 1.0), quick[k] / v)
            if not t.feasible() and not judge.late() and not t.climb():
                t.pattern(len(t.seen) + RETRY_BUDGET, start=rec)
            push(t)
            if not heap or min(heap, key=lambda h: h[:3])[0][0]:      # nothing else has more in hand
                break
            continue
        if held:                                                  # the one meant to be roomier does not pass: the one that did is the answer
            break
        waived = {r["name"] for r in rec["rows"] if r.get("warning")}          # a rule the request's own sizes break is waived while the part holds its load; no search can give it more margin, so it is no reason here
        bad = [r for r in bad if r["name"] not in waived] or bad
        if rec.get("unjudged"):                                   # its first judgement: what the final judge found is what there is to report
            t.seen[t.key(rec["params"])] = {**rec, **fin, "unjudged": False}
        t.barred.add(t.key(rec["params"]))
        fails.append({"candidate": t.cand["id"], "params": rec["params"], "mass_g": rec["mass_g"], "error": fin.get("error"), "only": bool(rec.get("unjudged")),
                      "rows": bad + [{"name": m, "plain": f"{m}: judged in the search but not by the final judge", "ok": False} for m in missing]})
        if t.finals >= TRIES_PER_CAND:
            t.why = f"its {t.finals} lightest designs failed the final judge"
            continue
        coarse = {r["name"]: r for r in rec["rows"]}
        least, corner = {}, isinstance(rec["params"].get("r"), (int, float))
        for r in bad:                                             # ask the search for as much more margin as the final judge took away, plus 2 %, and 3 % more for each time it failed here before, or 5 % and 10 % in a part with a free inside corner, where the quick mesh is worst (MY CHOICE; the limits themselves stay)
            c = coarse.get(r["name"])
            if c and r["margin"] and math.isfinite(r["margin"]) and math.isfinite(c["margin"]) and r["margin"] > 0:
                least[r["name"]] = max(t.floors.get(r["name"], 1.0), ((1.05 + 0.1 * (t.finals - 1)) if corner else (1.02 + 0.03 * (t.finals - 1))) * c["margin"] / r["margin"])
                t.floors[r["name"]] = max(least[r["name"]], QUICK_LOW if corner and r["name"].startswith("strength") else 1.0)
        if any(r["name"].startswith("mesh convergence") for r in bad):          # a stress that still climbs on the finer mesh sits in a corner that is too sharp or a spot that is too thin: more margin takes both away
            for nm, c in coarse.items():
                if nm.startswith("strength") and c.get("margin"):
                    t.floors[nm] = max(t.floors.get(nm, 1.0), 1.08 * c["margin"] / (c.get("required") or 1.0) if c["margin"] < 1.5 else 1.0)
        r, top = rec["params"].get("r"), max((v["free"]["r"] for v in t.seen.values() if "r" in v.get("free", {})), default=None)
        if top and r and any(w["name"].startswith(("strength", "mesh convergence")) for w in bad):          # the peak sits in the inside corner, and the smaller its radius the lower the quick mesh reads it
            t.round = max(t.round, min(1.5 * r, top))
        if t.space and "error" not in fin:                        # a short search with the raised need, from the design that just failed: the nearest design that holds is a little heavier
            if not t.climb():
                t.pattern(len(t.seen) + RETRY_BUDGET, start=rec)
        if not t.feasible():                                      # nothing has that much to spare: then only what this failure showed is needed
            t.floors.update(least)
            t.round = 0.0
            t.settle()
        push(t)
    if held:
        *_, t, rec, fin = min(held, key=lambda h: h[:2])
        t.barred.discard(t.key(rec["params"]))
        return t, rec, fin
    for t in tops:                                                # a design that an earlier run proved, which the raised needs above may have kept out of the line
        for rec in t.known:
            if t.key(rec["params"]) in t.barred or "error" in rec or any(not w["ok"] for w in rec["rows"]):
                continue
            fin = judge(t.spec, t.cand, rec["params"], "final")
            ok = "error" not in fin and all(w["ok"] for w in fin["rows"]) and {w["name"] for w in rec["rows"]} <= {w["name"] for w in fin["rows"]}
            log("final_judge", candidate=t.cand["id"], params=rec["params"], mass_g=fin.get("mass_g"), failed=[w["name"] for w in fin.get("rows") or [] if not w["ok"]], not_checked=[], error=fin.get("error"), known=True)
            if ok:
                return t, rec, fin
            t.barred.add(t.key(rec["params"]))
    return _stout(tops, judge, log, fails)


# what the program is free to choose is given this much more strength than it needs, where some design has it; less only when what the request fixes leaves no room. The limits themselves stay, and so does
# what the person fixed. OUR CHOICE: the strength figure of a bracket is good to about 8 % (its two meshes, 2 Jan 2027), and a tenth would leave next to nothing once that is taken off
IN_HAND = (1.15, 1.08, 1.0)
CLOSE = 1.08             # a pass with less than this is inside the error of its own figure. OUR CHOICE, as above
WOOD_READS = 1.4         # of WOOD_LOW, what the quick mesh was seen to read too high (1.36 for 0.97); the rest of it was already something in hand
CORNER = 1.12            # what a shape with a free inside corner is asked for in the search from the start, for the same reason: most first choices then pass the final judge, which saves a second search. MY CHOICE
WOOD_LOW = 1.5           # the same for wood, whose peak sits beside a washer: on oak brackets the quick mesh read 1.30, 1.36 and 1.41 where the final one read 0.98, 0.97 and 1.08 (2 Jan 2027). MY CHOICE. A wood screw holds under its head and by its shank, and there the quick mesh reads on the safe side: 2.72 where the final one read 3.56, 3.49 and 4.64, 2.81 and 4.12, 3.68 and 3.71 (2 Jan 2027), so no more than the rule is asked of it
QUICK_LOW = 1.25         # the quick mesh of the search read the peak stress of an L bracket 3 % low at a 2 mm inside radius, 15 % at 4 mm and 23 % at 1 mm (judge, coarse against final, 2027-01-01): so once it was caught reading low, ask it for this much
STOUT = (1.2, 1.5)       # how many times the strength asked for a design must have had in the search to be tried when every lightest one failed the final judge. MY CHOICE


LOADED = re.compile(r"strength \(|deflection|buckling|.*: (?:strength at the fixed face|bolt bearing|bolt tear-out|bore bearing|bore tear-out|head pull-through|screw withdrawal|thread length)$")          # the rows a thicker part has more of
STRONG = re.compile(r"strength \(|.*: (?:strength at the fixed face|bolt bearing|bolt tear-out|bore bearing|bore tear-out|head pull-through|screw strength|screw withdrawal)$")          # the ones that say something breaks or bends for good
ROOM = 1.25              # how many times over the limit "more room" means: a quarter more than the least that will do, which is also where the app stops calling a check close. MY CHOICE
ENOUGH = 1.1             # who has this much already is not offered more. OUR CHOICE
AIM = 1.04 * ROOM        # what the quick mesh is asked for, because the finer check then read one such design 3 % lower (a 170 mm shelf bracket, 13 mm thick: 1.25 expected, 1.22 found, 2027-01-02). MY CHOICE


def _loaded(rows):
    """{name: how many times over its limit} of what the load does to a part"""
    return {r["name"]: r["margin"] / (r.get("required") or 1.0) for r in rows if LOADED.match(r["name"]) and r.get("margin") and math.isfinite(r["margin"])}


def _strong(rows):
    """the same of its strengths alone"""
    return {r["name"]: r["margin"] / (r.get("required") or 1.0) for r in rows if STRONG.match(r["name"]) and r.get("margin") and math.isfinite(r["margin"])}


LIGHTER = 0.97           # a lighter design is worth naming when it saves at least 3 %. OUR CHOICE
BARELY = 1.02            # and when it should still pass: what the quick mesh says, corrected by what the finer one made of the winner, this much over every need. OUR CHOICE


def lighter(t, rec, fin):
    """the lightest design already judged that only just holds, for whoever wants it, or None: one the final judge passed, else one that should. Nothing new is judged for it; choosing it runs every check"""
    told = lambda r: {s["name"]: r["params"][s["name"]] for s in t.space.specs if s["name"] not in t.lean or r["params"][s["name"]] != rec["params"][s["name"]]}          # what follows a rule of proportion follows it again
    for r in t.sure:
        if r is not rec and r["mass_g"] <= LIGHTER * rec["mass_g"]:
            return {"params": r["params"], "set": told(r), "mass_g": r["mass_g"]}
    have, quick = _loaded(fin["rows"]), _loaded(rec["rows"])
    if not t.space or not have or min(_strong(fin["rows"]).values(), default=0.0) < CLOSE:
        return None
    off = {k: min(1.0, have[k] / quick[k]) for k in have if quick.get(k)}
    fits = lambda r: "error" not in r and not r.get("unjudged") and all(w["ok"] for w in r["rows"]) and r["mass_g"] <= LIGHTER * rec["mass_g"] and min((v * off.get(k, 1.0) for k, v in _loaded(r["rows"]).items()), default=0.0) >= BARELY
    b = min((r for k, r in t.seen.items() if k not in t.barred and fits(r)), key=lambda r: r["mass_g"], default=None)
    return {"params": b["params"], "set": told(b), "mass_g": b["mass_g"]} if b else None


def roomier(t, rec, fin, judge, most=3):
    """the lightest design of the winning shape with about ROOM times what the load needs, for whoever wants some to spare: {"params", "mass_g", "room"}, or None when the winner has it already or nothing
    here gets there. It comes from the quick mesh, corrected by what the final check made of the winner; it is an offer, and choosing it runs every check again"""
    have, quick = _loaded(fin["rows"]), _loaded(rec["rows"])
    main = [s for s in t.space.specs if s["name"] not in t.lean] if t.space else []
    if not have or not main or min(have.values()) >= ENOUGH or not set(have) <= set(quick):
        return None
    off = {k: min(1.0, have[k] / quick[k]) for k in have}
    room = lambda r: min((v * off.get(k, 1.0) for k, v in _loaded(r["rows"]).items()), default=0.0)
    fits = lambda r: "error" not in r and not r.get("unjudged") and all(w["ok"] for w in r["rows"]) and room(r) >= AIM
    here = {s["name"]: t._index(s, rec["free"][s["name"]]) for s in main}
    top = max(s["_bins"] - 1 - here[s["name"]] for s in main)
    if top > 0:                                                   # all that carries the load made thicker by the same share of what is left of its range
        at = lambda k: {**rec["free"], **{s["name"]: t._value(s, here[s["name"]] + round(k / top * (s["_bins"] - 1 - here[s["name"]]))) for s in main}}
        size = lambda k: float(at(k)[main[0]["name"]])
        lo, hi, k = 0, top + 1, next((k for k in range(1, top + 1) if size(k) >= size(0) * (AIM / min(have.values())) ** (1 / STEEP)), top)
        for _ in range(most):
            r = t.ev(at(k))
            lo, hi = (lo, k) if fits(r) else (k, hi)
            if hi - lo < 2:
                break
            k = k - 1 if fits(r) else min(k + 1, top)
        if len(main) > 1 and hi <= top:                           # one of the sizes alone may be enough
            alone = [{**rec["free"], n: at(hi)[n]} for n in (s["name"] for s in main) if at(hi)[n] != rec["free"][n]]
            t.ahead(alone)
            for p in alone:
                t.ev(p)
    ok = [r for key, r in t.seen.items() if key not in t.barred and fits(r)]
    b = min(ok, key=lambda r: r["mass_g"], default=None)
    return {"params": b["params"], "set": {s["name"]: b["params"][s["name"]] for s in t.space.specs if b["params"][s["name"]] != rec["params"][s["name"]] or s in main}, "mass_g": b["mass_g"], "room": round(room(b), 3)} if b else None


TALLER = (0.75, 1.0)      # of how far out the load sits: the back legs that are tried when the screws of a bracket are pried hard. MY CHOICE
DROP_ARM = 0.45           # a little under synth/angle.py DROP, for the rounding of a leg to whole millimetres
EASED = 0.85             # and a taller one is worth naming when it takes at least this much off each screw's pull. MY CHOICE


def pulled(t, rec, fin):
    """{"each_n", ..., "taller"?}: the pull on the hardest-pulled screw of the part that won, and what a taller back leg would make of it. The taller one is judged on the quick mesh; choosing it runs every check"""
    had = (fin.get("detail") or {}).get("pull")
    if not had or not t.space or "e_fixed" not in rec["free"]:
        return had
    from .judge import balance
    s = next(s for s in t.space.specs if s["name"] == "e_fixed")
    now, arm = float(rec["params"]["e_fixed"]), had["arm_mm"]
    load = math.hypot(*(next(iter(t.spec["loads"]))["force_n"] or [0]))
    reach = had["moment_nmm"] / max(load, 1e-9)
    if arm >= DROP_ARM * reach:                                   # the leg is as tall as it is drawn when nobody says: only a shorter one, or one held to a weight, is worth another look
        return had
    for share in TALLER:
        k = min(s["_bins"] - 1, max(0, t._index(s, now + share * reach - arm)))
        v = float(t._value(s, k))
        if v <= now + 1:
            continue
        r = t.judge(t.spec, t.cand, {**rec["params"], "e_fixed": v}, "coarse")
        p = (r.get("detail") or {}).get("pull")
        if "error" in r or not p or not all(w["ok"] for w in r["rows"]):
            continue
        if had["by"] == "balance":                                # worked out the same way as the one it is set beside
            try:
                p = balance(t.spec, t.cand, {**rec["params"], "e_fixed": v}, p)
            except (ValueError, ArithmeticError, RuntimeError):          # numpy's LinAlgError is a ValueError
                continue
        if p["each_n"] <= EASED * had["each_n"]:
            return {**had, "taller": {"set": {"e_fixed": v}, "by_mm": round(v - now, 3), "each_n": p["each_n"], "mass_g": r["mass_g"], "params": {**rec["params"], "e_fixed": v}}}
    return had


def _stout(tops, judge, log, fails):
    """the lightest designs sit right at the limit, where the finer mesh of the final judge can turn each of them down. So before giving up: the lightest design already found that has strength to spare.
    It meets the same limits under the same judge, and weighs a little more"""
    if not fails or not all(r["name"].startswith(("strength", "mesh convergence", "deflection")) for f in fails for r in f["rows"]) or any(f.get("error") for f in fails):
        return None, None, fails
    for want in STOUT:
        fit = [(r["mass_g"], t.cand["id"], k, t, r) for t in tops for k, r in t.seen.items() if "error" not in r and not r.get("unjudged") and k not in t.barred and all(w["ok"] for w in r["rows"])
               and all(w["margin"] >= want * (w.get("required") or 1.0) for w in r["rows"] if w["name"].startswith("strength") and w.get("margin"))]
        if not fit:
            continue
        *_, t, rec = min(fit, key=lambda f: f[:3])
        fin = judge(t.spec, t.cand, rec["params"], "final")
        bad = [] if "error" in fin else [r for r in fin["rows"] if not r["ok"]]
        missing = [] if "error" in fin else [r["name"] for r in rec["rows"] if r["name"] not in {w["name"] for w in fin["rows"]}]
        log("final_judge", candidate=t.cand["id"], params=rec["params"], mass_g=fin.get("mass_g"), failed=[r["name"] for r in bad], not_checked=missing, error=fin.get("error"), stout=want)
        if "error" not in fin and not bad and not missing:
            return t, rec, fin
        t.barred.add(t.key(rec["params"]))
    return None, None, fails


# ------------------------------------------------------------------------------------------------------------- failure diagnosis

def _say(r):
    if r.get("value") is None or isinstance(r.get("value"), (bool, str, list)) or r.get("unit") in ("pass", None):
        return r.get("plain") or r["name"]
    return f"{r['name']}: reached {r['value']:.4g} {r.get('unit', '')}, needs {r.get('op', '')} {_f(r.get('limit'))} {r.get('unit', '')}".replace("  ", " ").strip()


def _f(x):
    return f"{x:.4g}" if isinstance(x, (int, float)) and not isinstance(x, bool) else str(x)


def diagnose(tops, fails):
    """what blocks, the best value reached and its limit. The best design is the one closest to meeting every row"""
    done = [(t, r) for t in tops for r in t.seen.values() if "error" not in r]
    if not done:
        errs = [r["error"] for t in tops for r in t.seen.values() if "error" in r]
        return {"reason": "no design could be built and judged: " + (max(set(errs), key=errs.count) if errs else "no candidate could be evaluated"), "blocking": None}
    for f in fails:                                               # a design that met every row in the search and failed only the final judge is the closest one
        if f["rows"]:
            r = min(f["rows"], key=lambda w: w.get("margin") or 0.0)
            quick = "" if f.get("only") else "the lightest designs pass the quick check but not the final one. "
            return {"reason": f"{quick}{_say(r)} ({f['candidate']})", "blocking": r, "params": f["params"],
                    "candidate": f["candidate"], "others": [_say(w) for w in f["rows"] if w is not r]}
    if fails:
        return {"reason": f"the final judge could not finish on the best designs: {fails[0]['error']}", "blocking": None}
    plain = {id(r): violations(r["rows"]) for _, r in done}
    t, b = min(done, key=lambda x: (sum(max(0, v) for v in plain[id(x[1])].values()), x[1]["mass_g"]))
    g = plain[id(b)]
    bad = sorted([r for r in b["rows"] if g[r["name"]] > 1e-9], key=lambda r: -g[r["name"]])
    if not bad:
        return {"reason": "a design met every row in the search but was not confirmed by the final judge", "blocking": None}
    top = bad[0]
    return {"reason": f"{_say(top)} (best design tried: {t.cand['id']}, {b['mass_g']:.4g} g)" + (f". The same design also misses: {'; '.join(_say(r) for r in bad[1:4])}" if len(bad) > 1 else ""), "blocking": top, "candidate": t.cand["id"], "params": b["params"], "mass_g": b["mass_g"],
            "others": [_say(r) for r in bad[1:]], "needs_all": len(bad) > 1}


def _limit_rows(spec):
    """limits a relaxation may move: only what the request stated, never an assumed or rule row. -> [(key, does this row come from it)]"""
    lim = spec.get("limits") or {}
    ass = {str(a.get("key")).split(".")[-1] for a in spec.get("assumed") or []}
    test = {"max_mass_g": lambda r: r["name"] == "mass", "max_deflection_mm": lambda r: r["name"].startswith("deflection"),
            "min_safety_factor": lambda r: r.get("op") == ">=" and r.get("limit") == lim.get("min_safety_factor") and r.get("unit") == "x"}
    return [(k, f) for k, f in test.items() if lim.get(k) and k not in ass]


def _round_up(x, up=True):
    """three figures, on the easy side of the value, so the rounded limit is really met"""
    e = 10.0 ** (math.floor(math.log10(abs(x))) - 2)
    return round((math.ceil(x / e - 1e-9) if up else math.floor(x / e + 1e-9)) * e, 10)


def _try_spec(spec, stages, judge, log, seed, tag, budget=RELAX_BUDGET, keep=1):
    if judge.late():
        return None
    try:
        if contradictions(spec):
            return None
        cands = named_shape(spec, stages["candidates"](spec))[0]
        if not cands:
            return None
        tops = search_all(spec, cands, judge, log, budget, seed, keep=keep)
        t, rec, fin = finalists(tops, judge, log, tries=2, seconds=20)
    except Exception as e:  # noqa: BLE001
        log("relax_error", "warn", tried=tag, error=f"{type(e).__name__}: {e}")
        return None
    return None if t is None else {"candidate": t.cand["id"], "params": rec["params"], "mass_g": fin["mass_g"], "rows": fin["rows"]}


SPARE = 1.1              # a change that is offered leaves each strength this much over what it needs: the same as the fixes of the ten generators (app/fixes.py, ROOM). MY CHOICE
MOST_MOVE = 2.0          # and no number is moved to less than half or more than twice what was asked: that would be another part (app/fixes.py, FAR). MY CHOICE
LOAD_MOVE = 5.0          # what the part does hold is worth knowing even when it is far less: a shelf for a fifth of the weight is still a shelf. MY CHOICE


def _moves(spec, tops):
    """([(name, from, [to, and further], change(spec, to))], (margin, topology, design)) of single changes that should let the strongest design carry its load, in the material that was asked for: less load,
    larger screws, a shorter reach, a thicker or taller part where that was stated. How far each has to go is a hand rule from that design's own margin (stress goes with the load and the reach, falls with the
    square of a thickness and of a washer); every one is then judged like any other request"""
    from .synth._build import THICK
    from .synth._shared import SCREWS as tab
    near = [(min(_loaded(r["rows"]).values()), t, r) for t in tops for r in t.seen.values() if "error" not in r and _loaded(r.get("rows") or [])
            and all(LOADED.match(w["name"]) or w["name"].startswith("mesh convergence") for w in r["rows"] if not w["ok"])]
    if not near:
        return [], None
    share, t, r = max(near, key=lambda x: (x[0], -x[2]["mass_g"]))
    share = min(share, 0.95)                                      # the quick mesh may have passed what the final one did not
    lack, out, up, down = SPARE / share, [], lambda v, s: round(math.ceil(v / s - 1e-9) * s, 6), lambda v, s: round(math.floor(v / s + 1e-9) * s, 6)
    inch = bool(re.search(r"\d\s*(?:in\b|inch|\"|\u201d)", str(spec.get("text") or "")))
    even = lambda v: inch and abs(v / 1.5875 - round(v / 1.5875)) < 0.02          # this size was given in inches
    long, thick = lambda v: 6.35 if even(v) else 5.0, lambda v: 1.5875 if even(v) else 1.0          # so it moves by a quarter, a sixteenth for a thickness
    extra = max(t.floors.get("strength (main)", 1.0), t.corner, min(t.asked, MOVE_LOW))               # how much lower the final mesh may read this kind of part

    def put(name, was, tos, change, most=MOST_MOVE):
        tos = [v for v in dict.fromkeys(tos) if v > 0 and v != was and 1 / most <= v / was <= most]
        if tos:
            out.append((name, was, tos, change))
    assumed = {str(a.get("key")): str(a.get("why")) for a in spec.get("assumed") or [] if isinstance(a, dict)}
    loads = spec.get("loads") or []
    f = loads[0].get("force_n") if len(loads) == 1 else None
    if f:
        was = math.hypot(*f)
        unit = G0 if any(str(d.get("key")) == "loads.0.force_n" for d in spec.get("derived") or []) else 1.0          # asked for in kilograms: a round number of them

        def round_(v):
            p = 10 ** math.floor(math.log10(v / unit))
            return down(v / unit, p * (0.5 if v / unit >= 5 * p else 0.1)) * unit
        put("loads.0.force_n", was, [round_(was / (SPARE * max(1.0, extra) / share))], lambda s, to: s["loads"][0].update(force_n=[round(x * to / was, 6) for x in f]), LOAD_MOVE)
    for n, i in enumerate(spec.get("interfaces") or []):
        if i.get("role") == "fixed" and i.get("kind") == "bolt_pattern" and i.get("screw") in tab and i.get("hole") != "tapped" and any("washer" in str(w.get("method")) or "bolt" in w["name"] or "head" in w["name"] for w in r["rows"] if not w["ok"]):
            a = tab[i["screw"]]
            rows = [q for q in ("dx", "dy") if i.get(q) == 8 * a["d"] and "screw diameters" in assumed.get(f"interfaces.{i['id']}.{q}", "")]          # a spacing that only follows from the screw
            big = [k for k in ("M5", "M6", "M8", "M10", "M12", "M16") if a["d"] < tab[k]["d"] <= 2.5 * a["d"]]
            first = next((m for m, k in enumerate(big) if (tab[k]["washer"] / a["washer"]) ** 2 * (tab[k]["d"] / a["d"] if rows else 1) >= lack), len(big) - 1)
            if big:
                out.append((f"interfaces.{n}.screw", i["screw"], big[first:first + 2], lambda s, to, n=n, rows=rows: s["interfaces"][n].update(screw=to, **{q: 8 * tab[to]["d"] for q in rows})))
        if i.get("role") == "fixed" and i.get("kind") == "bolt_pattern" and (i.get("wood_screw") or i.get("screw") in tab and timber.sawn(spec)):
            out += timber.moves(spec, n)
    for n, d in enumerate(spec.get("stated_dims") or []):
        if d["what"] in THICK and d.get("op", "eq") in ("eq", "max") and isinstance(d["value"], (int, float)):
            put(f"stated_dims.{n}.value", d["value"], [up(d["value"] * lack ** 0.5, thick(d["value"])), up(d["value"] * (lack * extra) ** 0.5, thick(d["value"]))], lambda s, to, n=n: s["stated_dims"][n].update(value=to))
    held = next((i for i in spec.get("interfaces") or [] if i.get("role") == "fixed" and i.get("normal")), None)
    on = next((i for i in spec.get("interfaces") or [] if f and i["id"] == loads[0]["on"]), None)
    if held and on:
        k = "xyz".index(held["normal"][1])
        at, full = (on.get("at") or [None] * 3)[k], (spec.get("size_mm") or {}).get("xyz"[k], {})
        if isinstance(at, (int, float)) and abs(at) > 1 and abs(f[k]) < 1e-9:
            have = full.get("eq") or full.get("max")
            tip = have - abs(at) if have else 0.0                 # the load stays as far from the end of the arm as it is

            def shorter(s, to):
                next(i for i in s["interfaces"] if i["id"] == on["id"])["at"][k] = round(math.copysign(to - tip, at), 6)
                if have:
                    s["size_mm"]["xyz"[k]] = {q: (to if q in ("eq", "max") else v) for q, v in full.items()}
            put(f"size_mm.{'xyz'[k]}" if have else f"interfaces.{on['id']}.at", have or abs(at), [down(abs(at) / lack + tip, long(have or 1.0)), down(abs(at) / lack / extra + tip, long(have or 1.0))], shorter, *((4 / 3,) if timber.sawn(spec) and "shelf" in str(spec.get("name")) else ()))          # a shelf keeps its depth: a much shallower bracket doesn't hold it
        high = {"x": "z", "z": "x", "y": "z"}["xyz"[k]]
        tall = (spec.get("size_mm") or {}).get(high, {})
        if tall.get("eq") or tall.get("max"):
            was_h = tall.get("eq") or tall.get("max")
            put(f"size_mm.{high}", was_h, [up(was_h * lack, long(was_h)), up(was_h * lack * extra, long(was_h))], lambda s, to: s["size_mm"].update({high: {q: (to if q in ("eq", "max") else v) for q, v in tall.items()}}))
    if timber.sawn(spec):                                        # what was our own guess first, then another wood or sheet, then two of these together, then what was asked for, and less load last of all
        guess = lambda name: any(k in assumed for k in (name, re.sub(r"^interfaces\.(\d+)\.(\w+)$", lambda m: f"interfaces.{spec['interfaces'][int(m[1])]['id']}.{'screw' if m[2] == 'wood_screw' else m[2]}", name)))
        ours = [m for m in out if guess(m[0]) and not m[0].startswith("loads.")]
        said = sorted((m for m in out if m not in ours), key=lambda m: m[0].startswith("loads."))
        if timber.is_bracket(spec) and not spec.get("solid"):
            def other(key):
                def change(s, to):
                    s[key] = to
                    s["assumed"] = [a for a in s.get("assumed") or [] if a.get("key") != key]
                    timber.settle(s)
                return change

            def both(a, x, b, y):          # two changes as one: `a` is the one the offer is named after
                return (a[0], a[1], [x], lambda s, to: (b[3](s, y), a[3](s, to)), (b[0], b[1], y))
            by = {m[0].split(".")[-1]: m for m in out}
            board, apart, screw_, more = by.get("y"), by.get("dy"), by.get("wood_screw"), by.get("count")
            woods, pairs = [], []
            if timber.solid(spec):          # what a joiner would do: a wood that is harder to split, or a sheet that is as strong both ways
                woods = [("material", spec["material"], [to], other("material")) for to in (*timber.tougher(spec), "birch_ply")]
                back = timber.way(spec, "back")
                if spec.get("grain") not in (None, back) and "grain" in assumed:
                    ours.append(("grain", spec["grain"], [back], other("grain")))
            if board and apart and guess(board[0]) and guess(apart[0]):
                pairs.append(both(board, board[2][0], apart, apart[2][-1]))
            if board and screw_:
                pairs += [both(board, x, screw_, y) for x, y in dict.fromkeys(zip((board[2][0], board[2][-1]), (screw_[2][0], screw_[2][-1])))]
            for w in woods:
                with_ = (screw_ or more) if w[2] == ["birch_ply"] else board          # the sheet itself holds and its screws want help; a harder wood wants more of itself
                if with_:
                    pairs.append(both(w, w[2][0], with_, with_[2][-1 if w[2] == ["birch_ply"] else 0]))
            return [*ours, *woods, *pairs, *[(*m, *((None,) if len(m) < 5 else ()), ASKED) for m in said]], (share, t, r)
        return [*ours, *said], (share, t, r)
    return sorted(out, key=lambda m: not m[0].endswith(".screw")), (share, t, r)          # larger screws give up least


NEAR_PAIR = 0.85         # what two changes should reach together, by what each reached alone, to be worth a look. MY CHOICE
ASKED = "asked"          # marks a change to what the person said: looked at only when none of our own guesses can give way
MOVE_LOW = 1.3           # what a cure must show on the quick mesh before the final judge, which decides, is asked: less than a search asks of wood, because here one design is judged and not the lightest of many. MY CHOICE
THINNER = (0.35, 0.5)     # of the range of its thickness: what a cure is tried at before the thickest. MY CHOICE


def _moved(spec, top, move, stages, judge, log, reach=None):
    """one change, judged on the strongest design there is: the quick check, and the final one when that leaves what this kind of part needs -> would_pass_with entry or None"""
    name, was, tos, change, *also = move
    also = [x for x in also if isinstance(x, tuple)]
    wood = timber.sawn(spec) and name != "loads.0.force_n"          # its strongest shape is the largest its new board and screws leave room for
    _, t, r = top
    for to in tos:
        if judge.late() and name != "material":                   # plywood in the place of a board is the cure a joiner reaches for: one design, tried even when the clock has run out
            return None
        s2 = copy.deepcopy(spec)
        change(s2, to)
        try:
            c = None if contradictions(s2) else next((c for c in stages["candidates"](s2) if c["id"] == t.cand["id"] or name in ("material", "grain")), None)
            if c is None:
                continue
            new = Topology(c, s2, judge, log)
            new.corner, new.spares = min(new.corner, MOVE_LOW), [1.0]
            free = {} if not new.space else {s["name"]: new._value(s, min(s["_bins"] - 1, max(0, new._index(s, r["params"][s["name"]])))) if s["name"] in r["params"] and s["type"] != "cat" and name not in ("material", "grain") and not wood else new.point(1.0)[s["name"]] for s in new.space.specs}
            rec = new.ev(free)
            if reach is not None and not also:                    # how far this change alone came
                one = to if name == "material" else name
                reach[one] = max(reach.get(one, 0.0), min(_loaded(rec.get("rows") or []).values(), default=0.0))
            if new.rank(rec)[0] or wood and min(_loaded(rec["rows"]).values(), default=SPARE) < SPARE:          # white oak for walnut: 1.05 on the quick mesh, 0.99 on the final one, and a minute and a half gone
                continue
            tries = [rec]
            if new.space and "t" in free:                         # the strongest design is the thickest, and a stress beside a screw settles worse there: thinner ones that hold go first, and are lighter
                v = next(v for v in new.space.specs if v["name"] == "t")
                tries = [lambda part=part: new.ev({**free, "t": new._value(v, int(new._index(v, free["t"]) * part))}) for part in THINNER] + tries
            left = 2
            for rec in tries:
                rec = rec() if callable(rec) else rec
                if new.rank(rec)[0]:
                    continue
                left -= 1
                fin = judge(s2, c, rec["params"], "final")
                if not left or "error" not in fin and all(w["ok"] for w in fin["rows"]):
                    break
        except Exception as e:  # noqa: BLE001 - a change that can't be drawn is no cure
            log("relax_error", "warn", tried=name, error=f"{type(e).__name__}: {e}")
            continue
        if "error" not in fin and all(w["ok"] for w in fin["rows"]):
            say = lambda v: v if isinstance(v, str) else f"{v:.4g}"
            return {"change": name, "from": was, "to": to, "candidate": c["id"], "params": rec["params"], "mass_g": fin["mass_g"], "plain": f"{name} of {say(to)} instead of {say(was)}" + (f" and {also[0][0]} of {say(also[0][2])} instead of {say(also[0][1])}" if also else ""), **({"also": dict(zip(("change", "from", "to"), also[0]))} if also else {})}
    return None


def relaxations(spec, tops, stages, judge, log, seed):
    """one change at a time that gives a design which passes the FINAL judge: a stated limit, the envelope, or the material. Only judged results are returned"""
    out = []
    limits = _limit_rows(spec)
    if "max_mass_g" in [k for k, _ in limits]:                    # the lightest design that meets everything else: a search of its own, because a mass limit out of reach pulls the first search away from it
        s2 = copy.deepcopy(spec)
        del s2["limits"]["max_mass_g"]
        r = _try_spec(s2, stages, judge, log, seed, "mass limit", budget=MASS_BUDGET, keep=2)
        if r and r["mass_g"] > spec["limits"]["max_mass_g"]:
            out.append({"change": "max_mass_g", "from": spec["limits"]["max_mass_g"], "to": _round_up(r["mass_g"]), **{k: r[k] for k in ("candidate", "params", "mass_g")},
                        "plain": f"max mass g of {_round_up(r['mass_g']):g} instead of {float(spec['limits']['max_mass_g']):g}"})
    for key, mine in [x for x in limits if x[0] != "max_mass_g"]:  # designs already judged that miss this one requirement only
        near = []
        for t in tops:
            for r in t.seen.values():
                if "error" in r:
                    continue
                g = violations(r["rows"])
                bad = [w["name"] for w in r["rows"] if g[w["name"]] > 1e-9]
                if bad and all(mine(w) and w.get("value") for w in r["rows"] if w["name"] in bad):
                    near.append((max(g[n] for n in bad), r["mass_g"], t, r, bad))
        for _, _, t, r, bad in sorted(near, key=lambda x: x[:2])[:2] if not judge.late() else []:
            vals = [w["value"] for w in r["rows"] if w["name"] in bad]
            s2 = copy.deepcopy(spec)
            up = key.startswith("max")
            s2["limits"][key] = _round_up(max(vals) * 1.03 if up else min(vals) * 0.97, up)      # 3 % room for the finer mesh of the final judge
            fin = judge(s2, t.cand, r["params"], "final")
            if "error" not in fin and all(w["ok"] for w in fin["rows"]):
                out.append({"change": key, "from": spec["limits"][key], "to": s2["limits"][key], "candidate": t.cand["id"], "params": r["params"], "mass_g": fin["mass_g"],
                            "plain": f"{key.replace('_', ' ')} of {s2['limits'][key]:g} instead of {float(spec['limits'][key]):g}"})
                break
    if not out and spec.get("loads") and not spec.get("solid"):
        moves, top = _moves(spec, tops)
        judge.tried_moves = [m[0] for m in moves]
        reach = {}
        for m in moves:
            pair = m[-1] if isinstance(m[-1], tuple) else None
            if out and m[-1] is ASKED or pair and len(out) > 1:          # the person's own numbers only when nothing else will do, and two changes only where single ones aren't choice enough
                continue
            if pair and any(o["change"] == m[0] and (m[0] != "material" or o["to"] == m[2][0]) for o in out):          # the same answer once more, only stouter
                continue
            alone = [reach.get(k) for k in (m[2][0] if m[0] == "material" else m[0], pair[0])] if pair else []
            if all(alone) and alone and alone[0] * alone[1] / top[0] < NEAR_PAIR:          # neither came near on its own: together they won't either
                continue
            if len(out) < 3 and (got := _moved(spec, top, m, stages, judge, log, reach)):
                out.append(got)
        by = {m[0].split(".")[0]: m for m in moves}
        if moves and {"interfaces", "stated_dims"} <= set(by) and not any(o["change"] != "loads.0.force_n" for o in out):          # neither is enough alone: larger screws in a thicker part
            (a, wa, ta, ca), (b, wb, tb, cb) = by["interfaces"], by["stated_dims"]
            if a.endswith(".screw") and reach.get(a):             # only as much thicker as the larger screws leave to do
                more = (SPARE * MOVE_LOW / reach[a]) ** 0.5
                grid = 1.5875 if abs(wb / 1.5875 - round(wb / 1.5875)) < 0.02 and abs(wb - round(wb)) > 1e-6 else 1.0
                tb = [round(math.ceil(wb * more * k / grid - 1e-9) * grid, 6) for k in (min(1.45, MOST_MOVE / more),) if 1.0 < more * k <= MOST_MOVE + 1e-9]          # with room, because a stress beside a washer settles only where it is low: one design and one final check
            if a.endswith(".screw") and tb and (got := _moved(spec, top, (b, wb, tb, lambda s, to: (ca(s, ta[-1]), cb(s, to)), (a, wa, ta[-1])), stages, judge, log)):
                out.append(got)
    size = spec.get("size_mm") or {}
    weak = bool(spec.get("loads")) and max((min(v.values()) for t in tops for r in t.seen.values() if "error" not in r for v in [_loaded(r.get("rows") or [])] if v), default=1.0) < HOPE          # a size half as large again mends no such lack
    if not out and not weak and any(k in s for s in size.values() for k in ("max", "eq")):
        for f in (1.25, 1.5):
            s2 = copy.deepcopy(spec)
            for s in s2["size_mm"].values():
                for k in ("max", "eq"):
                    if s.get(k) is not None:
                        s["max"] = float(s.pop(k)) * f
            r = _try_spec(s2, stages, judge, log, seed, f"envelope x{f}")
            if r:
                out.append({"change": "envelope", "from": size, "to": s2["size_mm"], **{k: r[k] for k in ("candidate", "params", "mass_g")},
                            "plain": f"an overall size limit {round((f - 1) * 100)} % larger: " + ", ".join(f"{a} up to {s['max']:g} mm" for a, s in s2["size_mm"].items() if "max" in s)})
                break
    close = [(r["mass_g"], str(r["params"]), t, r, bad) for t in tops for r in t.seen.values() if "error" not in r for bad in [[w for w in r["rows"] if not w["ok"]]]
             if bad and all(w["name"].startswith("strength") for w in bad)]
    for m in _stronger(spec) if close and all(o["change"] == "loads.0.force_n" for o in out) else []:        # a design that only its strength stops: the same shape in the stronger material, one final judge and no search
        from .matdb import MATERIALS as tab
        s2, up = {**copy.deepcopy(spec), "material": m}, tab[m]["sy"] / tab[spec["material"]]["sy"]
        for *_, t, r, bad in sorted(close, key=lambda x: x[:2]):
            if min(w["margin"] for w in bad) * up >= 1.05:        # 5 % room for the finer mesh
                fin = judge(s2, t.cand, r["params"], "final")
                if "error" not in fin and all(w["ok"] for w in fin["rows"]):
                    out.append({"change": "material", "from": spec.get("material"), "to": m, "candidate": t.cand["id"], "params": r["params"], "mass_g": fin["mass_g"], "plain": f"{m} instead of {spec.get('material')}"})
                break
        if out and out[-1]["change"] == "material":
            break
    for m in _stronger(spec) if not out else []:                  # one change that works is enough; another material is the dearest to search
        r = _try_spec({**copy.deepcopy(spec), "material": m}, stages, judge, log, seed, f"material {m}")
        if r:
            out.append({"change": "material", "from": spec.get("material"), "to": m, **{k: r[k] for k in ("candidate", "params", "mass_g")}, "plain": f"{m} instead of {spec.get('material')}"})
            break
    log("relaxations", found=[r["plain"] for r in out])
    return out


# grades to try when a request says only "steel" or "aluminium", the most common and cheapest first. MY CHOICE of order: A36 or S355 flats and plate, then cold drawn bar, then medium carbon and alloy steel;
# 7075 costs several times 6061. The strengths and their sources are matdb's. Coated and sheet-only grades are left out: nothing in the word "steel" asks for them, and they are weaker
COMMON = {"steel": ("A36", "S355", "1018_cold_drawn", "C45", "4140_annealed"), "aluminium": ("6061_T6", "7075_T6")}
NAMED = re.compile(r"(?:grade|hardened|tempered|heat.treated|high.strength|high.tensile|spring|tool|maraging|weathering)\b|\b(?!\d+(?:\.\d+)?\s?(?:mm|cm|m|in|kg|g|n|kn|lbs?|x)\b)(?:[a-z]{1,3}-?\d{1,4}[a-z]{0,3}|\d{4}(?:-?[a-z]\d+)?)\b", re.I)


def open_grades(spec):
    """the grades this program may choose from: the request's own words name a bare family ("steel"), the spec's material is of that family, and a load or a mass limit gives strength something to decide.
    [] when the person named a grade, or wrote anything beside the word that looks like one"""
    text, key = str(spec.get("text") or ""), spec.get("material")
    if not text or not key or not (spec.get("loads") or (spec.get("limits") or {}).get("max_mass_g")):
        return []
    from .facts import METALS, allowed
    from .matdb import GROUPS, MATERIALS as tab
    fam = None
    for m in METALS.finditer(text):
        w = m[0].lower()
        if key not in allowed(w):
            continue                                              # "steel or brass": the other one
        near = " ".join(re.split(r"[.;:!?]\s", text[:m.start()])[-1].split()[-2:] + ["|"] + re.split(r"[.;:!?]\s", text[m.end():])[0].split()[:2])
        if w not in GROUPS or NAMED.search(near):
            return []
        fam = tuple(k for k in next((c for c in COMMON.values() if set(c) & set(GROUPS[w])), ()) if k in GROUPS[w])
    if not fam:
        return []
    if spec.get("process") in ("laser", "sheet"):
        fam = tuple(k for k in fam if stock_mm(k)[0])
    return [k for k in fam if k != key and k in tab]


def next_grade(spec, tops, fails, others):
    """the first of `others` that could mend what stopped this grade, or None: only strength, or a mass limit that strength keeps the part from meeting, is a matter of grade"""
    from .matdb import MATERIALS as tab
    now = tab[spec["material"]]["sy"] if others else 0.0
    weak = lambda w: w.get("unit") == "x" and w.get("op") == ">="
    short = []                                                    # of each design that only strength and mass stop, its least factor against what is asked
    for rows in [f["rows"] for f in fails or []] + [r["rows"] for t in tops for r in t.seen.values() if "error" not in r]:
        bad = [w for w in rows if not w.get("ok")]
        if bad and all(weak(w) or w["name"] == "mass" for w in bad):
            short.append(min([w["margin"] for w in bad if weak(w) and w.get("margin") is not None], default=1.0))
    return next((k for k in others if short and tab[k]["sy"] > 1.05 * now and max(short) * tab[k]["sy"] / now >= 1.0), None)


def _stronger(spec):
    """two materials of the same family with more yield strength and no less stiffness than the one asked for, weakest step first; for a laser part only those the stock list covers"""
    from .matdb import COMMON as usual, MATERIALS as tab
    now = tab.get(spec.get("material"))
    if now is None or open_grades(spec):                          # the grade was ours to choose, and the stronger ones have been tried
        return []
    c = [(v["sy"], k) for k, v in tab.items() if k in usual and v["family"] == now["family"] and v["sy"] > 1.05 * now["sy"] and v["E"] >= 0.9 * now["E"]
         and (spec.get("process") not in ("laser", "sheet") or stock_mm(k)[0])]
    return [k for _, k in sorted(c)][:2]


# ------------------------------------------------------------------------------------------------------------- an existing generator

def run_generator(res, out, log, opts):
    """a request an existing generator covers: run it, then report its own sealed record in the make.json shape"""
    import importlib
    verb, job = res["verb"], dict(res["job"])
    fn = importlib.import_module(f"phlasma.{res.get('module') or 'cad'}.verbs").VERBS.get(verb)
    if fn is None:
        raise Refused(f"the request was routed to {verb!r}, which does not exist")
    sub = os.path.join(out, verb)
    os.makedirs(sub, exist_ok=True)
    job.setdefault("_dir", sub)
    log("routed", verb=verb, job={k: v for k, v in job.items() if not k.startswith("_")})
    try:
        r = fn(job, sub, log) or {}
    except BadJob as e:
        raise Refused(f"{verb}: {e}") from None
    outs = r.get("outputs", {})
    sealed = outs.get("verify_sealed_record") or outs.get("sealed_record") or os.path.join(sub, "verify", "seal", "sealed_record.json")
    rows, rec = [], None
    if os.path.exists(sealed):
        rec = json.load(open(sealed))
        for q in rec["requirements"]:
            v = q.get("result") or {}
            rows.append({"name": q["text"], "value": v.get("value"), "limit": v.get("limit"), "op": v.get("op"), "unit": v.get("unit"), "ok": q["status"].startswith("verified"),
                         "margin": (q.get("safety") or {}).get("margin") or (q.get("safety") or {}).get("p_pass"), "required": 1.0, "source": q.get("source"), "method": q.get("method"),
                         "assumes": v.get("assumes"), "plain": q.get("plain") or q["text"]})
    failed = [k for k, v in r.get("checks", {}).items() if isinstance(v, dict) and not v.get("pass", True)]
    good = rec is not None and rec.get("status") == "verified" and rows and all(w["ok"] for w in rows) and not failed
    files = {"record": sealed if rec else None}
    for k, v in outs.items():
        for p in (v if isinstance(v, list) else [v]):
            if isinstance(p, str) and os.path.exists(p):
                e = os.path.splitext(p)[1].lower()
                kind = {".step": "step", ".stp": "step", ".stl": "stl", ".glb": "glb"}.get(e) or ("drawing_svg" if e == ".svg" and "draw" in p else "dxf" if e == ".dxf" and "draw" not in p else
                                                                                         "drawing_dxf" if e == ".dxf" else None)
                if kind:
                    files.setdefault(kind, p)
                    files.setdefault("all", []).append(p)
    bad = [w for w in rows if not w["ok"]]
    return {"status": "verified" if good else "failed", "reason": None if good else (_say(bad[0]) if bad else f"{verb} did not pass its own checks: {failed or 'no sealed record'}"),
            "files": files, "rows": rows, "generator": verb, "generator_metrics": r.get("metrics", {}), "candidates": [],
            "requirements": [{"key": k, "value": v, "unit": _unit(k), "limit": "input", "editable": True, "source": "assumed" if k in {a.get("key") for a in res.get("assumed") or []} else "stated"}
                             for k, v in job.items() if not k.startswith("_") and isinstance(v, (int, float, str)) and k != "name"]}


def _unit(key):
    for s, u in (("_mpa", "MPa"), ("_nmm", "N mm"), ("_nm", "N m"), ("_mm_s2", "mm/s2"), ("_mm_s", "mm/s"), ("_mm", "mm"), ("_n", "N"), ("_kg", "kg"), ("_g", "g"), ("_deg", "deg"), ("_h", "h"), ("rpm", "rpm")):
        if key.endswith(s):
            return u
    return ""


# ------------------------------------------------------------------------------------------------------------- make

def requirements(spec):
    """every number the request set, as rows a person can edit and run again. key = path in the spec, value = the number, limit = how it binds (eq, max, min, load)"""
    ass = {str(a.get("key")) for a in spec.get("assumed") or []}
    out = []

    def add(key, value, unit, limit, editable=True):
        if value is not None:
            src = "assumed" if key in ass or key.split(".")[-1] in ass or any(a and (a.startswith(key + ".") or key.startswith(a + ".")) for a in ass) else "stated"
            out.append({"key": key, "value": value, "unit": unit, "limit": limit, "editable": editable, "source": src})
    add("material", spec.get("material"), "", "eq")
    add("process", spec.get("process"), "", "eq")
    for i, l in enumerate(spec.get("loads") or []):
        for k, u in (("force_n", "N"), ("moment_nmm", "N mm"), ("pressure_mpa", "MPa")):
            add(f"loads.{i}.{k}", l.get(k), u, "load")
    for a, s in (spec.get("size_mm") or {}).items():
        for k, v in s.items():
            add(f"size_mm.{a}.{k}", v, "mm", k)
    for k, v in (spec.get("limits") or {}).items():
        add(f"limits.{k}", v, _unit(k), k.split("_")[0])
    for i, itf in enumerate(spec.get("interfaces") or []):
        for k, v in itf.items():
            if k not in ("id", "role", "kind", "normal") and v is not None and v != [None] * 3:
                add(f"interfaces.{i}.{k}", v, "mm" if k.endswith("_mm") or k in ("dx", "dy", "at", "points") else "", "eq")
    for i, d in enumerate(spec.get("stated_dims") or []):
        add(f"stated_dims.{i}.value", d.get("value"), "mm", d.get("what"))
    for k, d in (spec.get("dims") or {}).items():
        if isinstance(d, dict) and "expr" not in d:
            out.append({"key": f"dims.{k}.{'free' if d.get('free') else 'value'}", "value": d.get("free") or d.get("value"), "unit": "mm", "limit": "range" if d.get("free") else "eq", "editable": True,
                        "source": "stated" if d.get("quote") else "assumed"})
    for i, f in enumerate(spec.get("features") or []):
        add(f"features.{i}.value_mm", f.get("value_mm"), "mm", f.get("kind"))
    return out


MAX_TRIES = 3            # CONTRACT.md section 6: a first answer and at most two retries


def read_outside(job, stages):
    """a spec, and usually a facts reading, from outside readers -> (spec, facts). Form, grounding, the words of the request and the two readings against each other are llm_spec.accept's work;
    Refused carries its sentences for the next try, or none when a reading itself says that no such part can be made"""
    text = str(job.get("text") or "")
    if not text.strip():
        raise Refused("a facts reading needs the text it was read from")
    r = stages["read"](job["spec"], text, job.get("facts"))
    if r.get("refused"):
        raise Refused(str(r["refused"]), feedback=r.get("feedback"), facts=r.get("feedback_facts"))
    facts = r["job"].get("facts")
    if job.get("facts") is not None and facts is None:
        raise Refused("the facts reading was given and did not come through its check")
    return r["job"]["spec"], facts


def read_request(job, stages):
    """-> ("make", spec, parse result, facts) or ("route", None, parse result, None); raises Refused with the reason"""
    res = None
    if job.get("spec") is not None and (job.get("text") or job.get("facts") is not None):
        return ("make", *(lambda sf: (sf[0], None, sf[1]))(read_outside(job, stages)))
    if job.get("spec") is not None:
        spec = copy.deepcopy(job["spec"])                         # a spec with no request behind it: the spec is the request
    elif str(job.get("text") or "").strip():
        res = stages["parse"](job["text"])
        if res.get("refused"):
            raise Refused(str(res["refused"]))
        if res.get("missing"):
            raise Refused("the request leaves out: " + "; ".join(str(m.get("question") or m.get("key")) if isinstance(m, dict) else str(m) for m in res["missing"]))
        if res.get("verb") != "make":
            return "route", None, res, None
        spec = res["job"]["spec"]
    else:
        raise BadJob("make: needs 'text' (the request in plain English) or 'spec' (see phlasma/request/CONTRACT.md)")
    try:
        spec = stages["validate"](spec)
    except BadJob as e:
        raise Refused(f"the request does not make a valid spec: {e}") from None
    if spec.get("unsupported"):
        raise Refused("cannot do: " + "; ".join(map(str, spec["unsupported"])))
    if spec.get("missing"):
        raise Refused("the request leaves out: " + "; ".join(str(m.get("question") or m.get("key")) for m in spec["missing"]))
    if spec.get("text"):
        try:
            g = stages["ground"](spec, spec["text"]) or {}
        except BadJob as e:
            raise Refused(f"a number does not trace back to the request: {e}") from None
        if isinstance(g, dict) and g.get("ungrounded"):
            raise Refused(f"these numbers in the spec are not in the request and not listed as assumed: {g['ungrounded']}")
        if isinstance(g, dict) and g.get("unused_numbers"):
            raise Refused(f"the request has numbers nothing uses: {', '.join(map(str, g['unused_numbers']))}. Say what they mean or leave them out")
    return "make", spec, res, None


# ------------------------------------------------------------------------------------------------------------- feedback for the reader

def _sentence(x):
    x = str(x).strip()
    return x[:1].upper() + x[1:] + ("" if x.endswith((".", "?", "!")) else ".")


def feedback(doc, refused=None):
    """plain sentences for the spec reader's next try, and apart from them those for the facts reader, who must never see the spec: -> (for spec, for facts)"""
    spec, facts = [], []
    if refused is not None:
        return getattr(refused, "feedback", []), getattr(refused, "facts", [])
    d = doc.get("diagnosis") or {}
    cands = doc.get("candidates") or []
    for c in cands:
        if str(c.get("why_lost") or "").startswith("could not be built"):
            spec.append(_sentence(f"design {c['id']} {c['why_lost']}"))
    rows = [r for r in doc.get("rows") or [] if not r["ok"]]
    for r in rows[:12]:
        if r.get("source") == "fact":
            q = f" (words in the request: {r['quote']!r})" if r.get("quote") else ""
            spec.append(_sentence(f"a separate reading of the request disagrees with the part built from this spec: {_say(r)}{q}. How it was measured: {str(r.get('method') or 'not stated')[:300]}"))
            if "size" in r["name"] and not (doc.get("spec") or {}).get("solid"):
                spec.append("With interfaces only, the program is free to end the part beyond a load or a hole. When the words give an overall size, state it in size_mm as eq and keep the interfaces inside it.")
            facts.append(_sentence(f"this fact did not hold on the part made from the other reading; read its words again and correct it only if the words say otherwise: {r.get('fact_plain') or r['name']}{q}"))
        else:
            spec.append(_sentence(f"{_say(r)}. How it was measured: {str(r['method'])[:300]}" if r.get("method") else _say(r)))
    if not spec:
        spec.append(_sentence(doc["reason"]))
    for r in d.get("would_pass_with") or []:
        spec.append(f"It would pass with {r['plain']}. Use that only where the request leaves it open.")
    free = [k for k, v in ((doc.get("spec") or {}).get("dims") or {}).items() if isinstance(v, dict) and v.get("free")]
    if free and d and any(r.get("source") != "fact" for r in rows):
        spec.append(f"The search tried these free dimensions over their whole stated ranges: {', '.join(free)}. A wider range or another shape may be needed.")
    return list(dict.fromkeys(spec)), list(dict.fromkeys(facts))


def _whole_lines(log):
    """several shapes are searched side by side: one line at a time"""
    one = threading.Lock()

    def say(*a, **k):
        with one:
            return log(*a, **k)
    return say


def make(job, out, log, **opts):
    """`phlasma cad make job.json`: {"text": "a plain request for one part"} or {"spec": {...}} -> STEP, STL, GLB, DXF (flat parts), drawing, sealed record, report.md and make.json, or the reason why not"""
    os.makedirs(out, exist_ok=True)
    t0, log = time.time(), _whole_lines(log)
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ.setdefault(v, "1")                             # inherited by the judge worker: one request uses one core
    doc = {"schema": "phlasma.make/1", "status": None, "reason": None, "label": LABEL, "files": {}, "requirements": [], "rows": [], "candidates": [], "assumed": [], "parse": None, "warnings": [], "unmeasured": [], "feedback": [], "feedback_facts": [], "tries": 1,
           "readings": {"spec": "outside" if job.get("spec") is not None else "built-in parser", "facts": job.get("facts") is not None}}
    judge = None
    try:
        stages = {**(default_stages() if not opts.get("stages") or len(opts["stages"]) < 6 else {}), **(opts.get("stages") or {})}
        odd = sorted(k for k in job if k not in ("name", "text", "spec", "facts", "try", "cache_dir", "no_cache") and not k.startswith("_"))
        if odd:                                                   # a limit beside the request that nothing reads came back "verified"
            raise Refused(f"nothing here reads {', '.join(map(repr, odd))}, so it would not be met or checked; put it in the text of the request")
        doc["tries"] = int(job.get("try") or 1)
        if doc["tries"] > MAX_TRIES:
            raise Refused(f"try {doc['tries']} of at most {MAX_TRIES}")
        if job.get("facts") is not None and job.get("spec") is None:
            raise Refused("a facts reading needs a spec reading beside it")
        kind, spec, res, facts = read_request(job, stages)
        if facts is not None:
            doc["facts"] = facts
        doc["parse"] = res
        if kind == "route":
            doc["assumed"] = res.get("assumed") or []
            doc.update(run_generator(res, out, log, opts))
        else:
            judge = Judge(stages["judge"], log, isolate=opts.get("isolate", True) not in (False, "false", "0", 0), mass=stages.get("mass"), facts=facts, facts_fn=stages.get("facts"), quick=stages.get("quick"))
            if "stages" not in opts or "judge" not in opts["stages"]:          # a judge of someone's own needs none of it
                judge.warm()
            _make(spec, doc, out, log, stages, judge, opts)
    except (Refused, BadJob) as e:
        doc.update(status="refused", reason=str(e))
        doc["feedback"], doc["feedback_facts"] = feedback(doc, e)
    except Exception as e:  # noqa: BLE001 - a fault of this program, never of the request: said as such, with no part and no feedback for the reader
        log("internal_error", "error", error=traceback.format_exc()[-3000:])
        doc.update(status="failed", reason=f"internal error, not a fault of the request: {type(e).__name__}: {e}", files={}, internal_error=True)
    finally:
        if judge is not None:
            doc["judge_calls"] = judge.calls
            if judge.stopped:
                doc["stopped_by_clock"] = True
                if doc["status"] == "failed":
                    doc["reason"] += ". The time limit cut the search short, so a longer one may still find a design"
            judge.close()
    if doc["status"] == "failed" and not doc.get("internal_error"):
        doc["feedback"], doc["feedback_facts"] = feedback(doc)
    doc["seconds"] = round(time.time() - t0, 1)
    try:
        import resource
        use = [resource.getrusage(w) for w in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
        doc["cpu_seconds"] = round(sum(u.ru_utime + u.ru_stime for u in use), 1)      # of this process so far; on a shared machine the clock time says little
    except ImportError:                                           # no such module on Windows
        pass
    doc["verified"] = doc["status"] == "verified"                 # the flag the generator contract reads
    if doc["verified"] and str(opts.get("howto", "")).lower() in ("true", "1"):
        doc["howto"] = _howto(out, doc, log)
    from .report import write_report
    doc["files"]["report"] = write_report(doc, os.path.join(out, "report.md"))
    path = os.path.join(out, "make.json")
    with open(path, "w") as f:
        json.dump(_finite(doc), f, indent=1, default=str)
    log("make", status=doc["status"], reason=doc["reason"], seconds=doc["seconds"])
    if doc["status"] == "refused":
        raise BadJob(doc["reason"])
    return {"outputs": {"make": path, **{k: v for k, v in doc["files"].items() if v}}, "checks": {"every_requirement_met": {"pass": doc["status"] == "verified", "reason": doc["reason"]}},
            "metrics": {"status": doc["status"], "candidate": doc.get("winner"), "mass_g": doc.get("mass_g"), "judge_calls": doc.get("judge_calls"), "verified": doc["verified"]}}


def _howto(out, doc, log):
    """how to make a verified part, from phlasma/cad/howto.py, which writes only to <out>/howto. It gets a copy of the run's record, so neither it nor a failure in it can change the part's rows or status"""
    try:
        from ..cad import howto
        return howto.for_make(out, copy.deepcopy(_finite(doc)), log)
    except Exception as e:  # noqa: BLE001 - the part is verified whether or not someone can say how to machine it
        log("howto_error", "error", error=f"{type(e).__name__}: {e}")
        return {"result": "error", "why": f"{type(e).__name__}: {e}"}


def _warned(doc, res):
    """what passed with a remark, and the facts no measuring tool could check: both go beside the verdict, so neither is missed in the table"""
    doc["warnings"] = list(dict.fromkeys([str(r["warning"]) for r in res.get("rows") or [] if r.get("warning")] + [str(w) for w in (res.get("detail") or {}).get("warnings") or []] + _on_ground(doc.get("spec") or {})))
    both = [*((doc.get("facts") or {}).get("unmeasured") or []), *(res.get("unmeasured") or [])]
    doc["unmeasured"] = [u for n, u in enumerate(both) if u not in both[:n]]


def _on_ground(spec):
    """a face the request calls `backed` has a flat wall behind the whole of it. A load that presses the part into that wall goes straight through to it, so strength and sag look far better than for a
    part that stands clear on its bolts. Half the force along the normal: MY CHOICE"""
    out = []
    for i in spec.get("interfaces") or []:
        n = str(i.get("normal") or "")
        if i.get("backed") is not True or i.get("role") != "fixed" or i.get("kind") != "bolt_pattern" or not re.fullmatch(r"[+-][xyz]", n):
            continue
        k, sg = "xyz".index(n[1]), 1 if n[0] == "+" else -1
        for L in spec.get("loads") or []:
            F = L.get("force_n") or [0, 0, 0]
            if all(isinstance(v, (int, float)) for v in F) and F[k] * sg > 0.5 * math.hypot(*F):
                out.append(f"{L.get('case') or 'main'}: this load presses the part onto what it is bolted to, and strength and deflection were worked out with flat, solid backing behind the whole face. "
                           "If the part stands clear on its bolts or on spacers, they do NOT hold: it will bend more")
    return list(dict.fromkeys(out))


def _made_by(doc, res):
    """the judge may take another process than the one assumed here when the shape suits it better: say the one the rows are for"""
    used = (res.get("detail") or {}).get("process")
    doc["assumed"] = [{**a, "value": used, "why": f"{a.get('why') or ''}; the judge found that this shape suits {used} better than {a['value']}"} if used and isinstance(a, dict) and a.get("key") == "process" and a.get("value") != used else a
                      for a in doc["assumed"]] + [{"key": "how", "value": n, "why": "the making rows count on it"} for n in (res.get("detail") or {}).get("process_notes") or []]


def _held(cands, hold):
    """the candidates with the sizes someone holds taken out of the search. Only a shape that has such a size can hold it"""
    if not hold:
        return cands
    if any("t" in c["free"] for c in cands):                  # an L bracket's two legs were two sizes once; a version held that way keeps its thickness
        hold = {("t" if k in ("t_fixed", "t_load") and not any(k in c["free"] for c in cands) else k): v for k, v in hold.items()}
    keep = [c for c in cands if all(n in c["free"] for n in hold)]
    if not keep:
        raise Refused(f"no shape here has the size that is held: {', '.join(sorted(hold))}")
    return [{**c, "free": {**c["free"], **{n: [float(v), float(v)] for n, v in hold.items()}}} for c in keep]


def stock_of(out):
    """{"text"} of the piece of material the part starts from, as the shopping list has it: one size everywhere. None for a printed part or when there is no list"""
    try:
        with open(os.path.join(out, "buy.json"), encoding="utf-8") as f:
            r = next(iter(json.load(f)), None)
    except (OSError, ValueError):
        return None
    if not isinstance(r, dict) or not r.get("spec") or str(r.get("name")).startswith(("Filament", "Screw")):
        return None
    return {"form": str(r["name"]).split(",")[0].lower(), "text": f"{r['name']}: {r['spec']}"}


def _mended(spec, stages, judge, log, free, seconds):
    """a described part that does not pass, with the reader's own guesses moved as little as will do (guesses.py) -> the new spec, or None. Every try is judged like any other design"""
    from . import guesses as GU
    names = GU.guesses(spec) if spec.get("solid") else []
    if not names:
        return None
    stop = time.time() + seconds

    def design(vals):
        s = GU.moved(spec, vals)
        c = stages["candidates"](s)
        if not c:
            return None
        mid = {k: (v[0] + v[1]) / 2 if isinstance(v, (list, tuple)) else v["low"] for k, v in c[0]["free"].items()}
        return s, c[0], {**mid, **variables(c[0], s)[1], **{k: v for k, v in (free or {}).items() if k in mid}}

    def rows(vals, level):
        d = design(vals)
        r = judge(*d, level) if d else {"error": "no design"}
        return None if "error" in r else r["rows"]

    def holes(vals):
        d = design(vals)
        return GU.handles(d[1], d[2]) if d else None
    first = []

    def score(vals):
        r = rows(vals, "coarse")
        if r is not None and all(w["ok"] for w in r):          # a hole that has run out through the edge is a notch, whatever its diameter
            first[:] = first or [holes({})]
            if first[0] is not None and (holes(vals) or 0) < first[0]:
                return math.inf
        return math.inf if r is None else 0 if all(w["ok"] for w in r) else max(1e-9, sum(max(0.0, x) for x in violations(r).values()))
    judge.stop_at = stop
    new = GU.mend(names, {n: float(spec["dims"][n]["value"]) for n in names}, score, late=lambda: time.time() > stop, sure=lambda p: all(w["ok"] for w in rows(p, "final") or [{"ok": False}]))
    log("guesses", may_move=names, moved=new)
    return GU.moved(spec, new) if new else None


SHEET_BUDGET = 16         # designs a bent version may take before a milled one is looked for. MY CHOICE
PROVED_BUDGET = 14        # designs a run may take to better one that is known to pass. MY CHOICE
SHEET_TRIES = 2           # and how many of them go to the final judge. MY CHOICE
BENT = ("A36", "S235", "A1008_CS", "galvanised_CS", "5052_H32", "304_annealed", "316_annealed", "304L_annealed", "316L_annealed")          # metals a job shop bends at a radius of about their thickness (judge.BEND_T)


def _too_thin(s, key):
    """no sheet or flat bar of this metal that a shop bends will do (synth/_build.py), so a search isn't spent on it"""
    from .synth._build import BAR_T, SHEET_T, too_thin
    return too_thin(s, key, BAR_T.get(key) or max([x for x in stock_mm(key, s.get("grid") == "in")[0] if x <= SHEET_T], default=SHEET_T))


def _bent(spec, stages, opts):
    """(spec, candidates) of the same request bent from sheet, or None when its shape or its metal is no sheet part. `spec` is the request as read, with its process left open. An L of one thickness milled from
    a block turns five sixths of it into chips; a shop bends it"""
    from . import matdb
    key = spec.get("material")
    given = not key or any(isinstance(a, dict) and a.get("key") == "material" for a in spec.get("assumed") or [])          # "aluminium" alone names no grade
    if given and (not key or matdb.MATERIALS[key]["family"] == "metal" and key in matdb.GROUPS["aluminium"]):
        key = matdb.default_for("sheet")
    if key not in BENT or any(f["kind"] in ("rib", "fillet", "chamfer", "cutout") for f in spec.get("features") or []) or any(i.get("counterbored") or i.get("countersunk") for i in spec.get("interfaces") or []):
        return None
    s = copy.deepcopy(spec)
    was = next((a for a in s.get("assumed") or [] if isinstance(a, dict) and a.get("key") == "material"), None)
    if key != spec.get("material"):
        why = f"{was['why']}; of the common grades {key} is the one that is bent" if was and was.get("why") and spec.get("material") else "the request names no material; MY CHOICE: the sheet aluminium shops bend"
        s["assumed"] = [a for a in s.get("assumed") or [] if a is not was] + [{"key": "material", "value": key, "why": why}]
    s.update(material=key, process="sheet")
    if _too_thin(s, key):
        opts["not_bent"] = True
        return None
    s["assumed"] = (s.get("assumed") or []) + [{"key": "process", "value": "sheet", "why": "the request names no process; this shape is one thickness throughout, so it is bent from sheet and not milled from a block"}]
    try:
        if contradictions(s):
            return None
        cands = named_shape(s, stages["candidates"](s))[0]
        cands = [c for c in cands if c.get("family") == "angle"]
        cands = _held(cands, opts.get("hold") or {}) if cands else []
    except (Refused, BadJob):
        return None
    return (s, cands) if cands else None


def _hunt(spec, cands, doc, stages, judge, opts, log, budget, seed, more, way=None):
    """search, final check and, when the grade is open, the next grade -> (spec, topologies, winner, its record, its final result or the failures, grades tried)"""
    if way == "sheet":
        budget = min(budget, SHEET_BUDGET)
    search_s, grade_s = more * SEARCH_S, more * GRADE_S
    t0, grades, others = time.time(), [], [k for k in open_grades(spec) if way != "sheet" or k in BENT]
    while True:
        judge.stop_at = time.time() + (search_s if not grades else max(0.0, t0 + search_s + grade_s - time.time()))
        tops = search_all(spec, cands, judge, log, budget, seed, start=opts.get("start") or ())
        win, rec, fin = finalists(tops, judge, log, *((SHEET_TRIES,) if way == "sheet" else (1,) if way == "proved" else ()), seconds=more * FINAL_S)
        again = [t.cand for t in tops if t.skipped] if win is None else []
        if again:                                                 # the plain shapes it was measured against do not hold after all
            tops, had = [t for t in tops if not t.skipped], fin
            tops += (new := search_all(spec, again, judge, log, budget, seed))
            win, rec, fin = finalists(new, judge, log, seconds=more * FINAL_S)
            fin = [*had, *fin] if win is None else fin
        grades.append({"material": spec.get("material"), "passes": win is not None, "why": None if win is not None else diagnose(tops, fin)["reason"]})
        if grades[1:]:
            log("grade", material=spec["material"], passes=win is not None)
        nxt = None if win is not None or time.time() > t0 + search_s + grade_s else next_grade(spec, tops, fin, others)
        if nxt is None:
            break
        others = others[others.index(nxt) + 1:]
        spec, judge.top = {**spec, "material": nxt}, None
    if win is None and grades[1:]:                                # none of them will do: the report is about the strongest, and says which were tried
        doc["grades"] = grades
    elif grades[1:]:
        from .matdb import MATERIALS as tab
        doc["grades"] = grades
        why = f"the request names no grade; the grades are tried from the most common up, and {' and '.join(g['material'] for g in grades[:-1])} did not pass ({grades[-2]['why']}). Yield {tab[spec['material']]['sy']:g} MPa: {tab[spec['material']]['source']}"
        spec["assumed"] = [x for x in spec.get("assumed") or [] if not (isinstance(x, dict) and x.get("key") == "material")] + [{"key": "material", "value": spec["material"], "why": why}]
    return spec, tops, win, rec, fin, grades


def _again(spec, cands, had, judge, log):
    """the design that passed before, through the quick and the final judge once more -> what _hunt returns, or None when it does not pass after all"""
    c = next((c for c in cands if c["id"] == had.get("candidate")), None)
    if c is None:
        return None
    t = Topology(c, spec, judge, log)
    free = {s["name"]: had["params"][s["name"]] for s in (t.space.specs if t.space else []) if s["name"] in had["params"]}
    if t.space and len(free) < len(t.space.specs):
        return None
    rec = t.ev(free)
    fin = judge(spec, c, rec["params"], "final") if "error" not in rec else rec
    if "error" in fin or not all(w["ok"] for w in fin["rows"]):
        return None
    return spec, [t], t, rec, fin, []


def _make(spec, doc, out, log, stages, judge, opts):
    open_way = None if spec.get("process") or "candidates" in (opts.get("stages") or {}) else spec
    spec = defaults(spec)
    doc.update(spec=spec, requirements=requirements(spec), assumed=list(spec.get("assumed") or []))
    bad = W.material(spec.get("text"), spec.get("material"))
    if bad:
        raise Refused("the request's own words name another material: " + "; ".join(bad), feedback=[_sentence(x) for x in bad])
    bad = contradictions(spec)
    if bad:
        raise Refused("the request contradicts itself: " + "; ".join(bad), feedback=[_sentence(f"with the numbers as read, {x}; check that reading against the words") for x in bad])
    cands = stages["candidates"](spec)
    log("candidates", ids=[c["id"] for c in cands])
    if not cands and not opts.get("_mended"):
        new = _mended(spec, stages, judge, log, None, GUESS_S)
        if new:
            return _make(new, doc, out, log, stages, judge, {**opts, "_mended": True})
    if not cands:
        why = stages["why_none"](spec)
        raise Refused(f"the described part cannot be made: {why.removeprefix('described: ')}" if spec.get("solid") else f"no part family here can do this: {why}", feedback=[_sentence(x) for x in why.split("; ") if spec.get("solid") and x.startswith("described")] or [_sentence(f"no part family here can make this spec: {why}. Describe the shape itself in dims and solid")])
    cands, out_of_shape, what = named_shape(spec, cands) if not spec.get("solid") else (cands, [], "")
    missing = None
    try:
        cands = _held(cands, opts.get("hold") or {})
    except Refused as e:                                          # only the bent shape may have the size that is held, such as the radius of its bend
        cands, missing, family = [], e, cands
    left_out = [{"id": c["id"], "family": c.get("family"), "won": False, "why_lost": f"not tried: the request asks for {what}", "best_mass_g": None, "designs_judged": 0} for c in out_of_shape]
    budget, seed, more = int(opts.get("budget") or BUDGET), int(opts.get("seed") or 0), max(1.0, float(opts.get("patience") or 1))          # patience: times the clock guards, for whoever can watch and cancel
    judge.watch, judge.show, judge.plan = bool(opts.get("watch")), opts.get("show"), budget
    got, flat = None, None if open_way is None or spec.get("solid") or not any(c.get("family") == "angle" for c in (family if missing else cands)) else _bent(open_way, stages, opts)
    if missing and flat is None:
        raise missing
    if flat is not None:                                          # one thickness all over and no process named: bent from sheet, when that holds
        got = _hunt(flat[0], flat[1], doc, stages, judge, opts, log, budget, seed, more, "sheet")
        if got[2] is None:
            log("sheet", passes=False)
            got, judge.top, opts["not_bent"] = None, None, True
            doc.pop("grades", None)
            if missing:
                raise missing
    if got is None and opts.get("proved"):                        # a change the run before this one saw pass: a short look for something lighter, and otherwise that very design, judged again
        got = _hunt(spec, cands, doc, stages, judge, opts, log, PROVED_BUDGET, seed, more, "proved")
        if got[2] is None:
            log("proved", lighter=False)
            got = _again(spec, cands, opts["proved"], judge, log)
            doc.pop("grades", None)
        if got is None:
            judge.top = None
        else:
            flat = None
    if flat is not None and got is not None:
        cands, out_of_shape, left_out = flat[1], [], []
    elif got is not None:
        pass
    else:
        got = _hunt(spec, cands, doc, stages, judge, opts, log, budget, seed, more)
    spec, tops, win, rec, fin, grades = got
    if spec is not doc["spec"]:
        doc.update(spec=spec, requirements=requirements(spec), assumed=list(spec.get("assumed") or []))
    left_out += [{"id": c["id"], "family": c.get("family"), "won": False, "why_lost": "not judged: the time limit was reached, or it could not be set up (see the log)", "best_mass_g": None, "designs_judged": 0} for c in cands if c["id"] not in {t.cand["id"] for t in tops}]
    judge.show = None
    if opts.get("not_bent"):
        doc["not_bent"] = True
    if win is not None:
        try:
            doc["pull"] = pulled(win, rec, fin)
        except Exception as e:  # noqa: BLE001 - something to know about the wall, never a reason to lose the part
            log("pull_error", "warn", error=f"{type(e).__name__}: {e}")
    if win is not None and opts.get("watch"):                     # only a window offers it
        try:
            doc["roomier"], doc["lighter"] = roomier(win, rec, fin, judge), lighter(win, rec, fin)
        except Exception as e:  # noqa: BLE001 - an offer, never a reason to lose the part
            log("roomier_error", "warn", error=f"{type(e).__name__}: {e}")
    if opts.get("show"):
        opts["show"].close()
    if win is None:
        d = diagnose(tops, fin)
        b = d.get("blocking") or {}
        new = None if opts.get("_mended") or opts.get("hold") else _mended(spec, stages, judge, log, d.get("params"), more * GUESS_S)
        if new:
            keep = {k: doc.get(k) for k in ("spec", "requirements", "assumed", "grades")}
            _make(new, doc, out, log, stages, judge, {**opts, "_mended": True, "show": None})
            if doc["status"] == "verified":
                return
            doc.update(keep, files={}, winner=None)          # no better: the report is about the part as it was read
        if grades[1:]:
            d["reason"] += f", with {spec['material']}, the last of the grades tried ({', '.join(g['material'] for g in grades)}); the request names none"
        fixed = (bool(spec.get("solid")) or b.get("source") == "fact") and b.get("source") in ("stated", "rule", "fact") and b.get("name") != "mass" and all(t.fast or not t.space or t.why for t in tops) and any(t.fast or not t.space for t in tops)
        if b.get("name", "").startswith("mesh convergence"):
            d["reason"] += ". The simulation has not settled at a sharp corner or a small contact, so the part is not proved; rounding inside corners helps"
        elif fixed:                                               # the described numbers themselves break a rule: no limit, envelope or material changes that
            d["reason"] += ". The stated and assumed dimensions set this, so no search can mend it" if spec.get("solid") else ". No shape tried can meet it, whatever its free dimensions"
        elif str(opts.get("relax", True)).lower() not in ("false", "0"):
            judge.stop_at = time.time() + more * (WOOD_RELAX_S if timber.sawn(spec) else RELAX_S)
            d["would_pass_with"] = relaxations(spec, tops, stages, judge, log, seed)
            d["tried"] = getattr(judge, "tried_moves", [])
            m = next((r for r in d["would_pass_with"] if r["change"] == "max_mass_g"), None)
            if m and (d.get("blocking") or {}).get("name") == "mass":
                d["best_value"] = m["mass_g"]
                d["reason"] = f"mass: the lightest design found that meets everything else weighs {m['mass_g']:.4g} g, the limit is {spec['limits']['max_mass_g']:g} g ({m['candidate']})"
            if d["would_pass_with"]:
                d["reason"] += ". It would pass with " + ", or with ".join(r["plain"] for r in d["would_pass_with"])
            else:
                d["reason"] += ". No single change tried (a stated limit, a larger envelope, a stronger material) gave a design that passes"
        doc.update(status="failed", reason=d["reason"], diagnosis=d, candidates=summaries(tops, None) + left_out)
        b = None if d.get("params") is None else next((r for t in tops if t.cand["id"] == d["candidate"] for r in t.seen.values() if r["params"] == d["params"]), None)
        doc["rows"] = b["rows"] if b else []
        _warned(doc, b or {})
        doc["rows_are"] = "the closest design tried; it does NOT meet the request and no part files were written"
        return
    from . import files as F
    _warned(doc, fin)
    _made_by(doc, fin)
    doc.update(winner=win.cand["id"], params=rec["params"], mass_g=fin["mass_g"], rows=fin["rows"], candidates=summaries(tops, win) + left_out)
    doc["process"], doc["material"], doc["flat"] = (fin.get("detail") or {}).get("process"), (fin.get("detail") or {}).get("material"), bool(win.cand.get("flat"))
    doc["threads"] = F.threads(win.cand, rec["params"])
    for t in spec.get("outside_threads") or []:
        doc["threads"].append({"thread": t["thread"], "d": t["major_mm"], "count": 1, "depth": None, "outside": True})
        doc["warnings"].append(f"the {t['thread']} outside thread is a plain {t['major_mm']:g} mm round in the files: cut it with a die or on a lathe" + (". The strength was worked out for the plain round, which is stronger than the thread's core" if spec.get("loads") else ""))
    doc["assumed"] += [_valued(a, win.cand, rec["params"]) for a in win.cand.get("assumed") or [] if a not in doc["assumed"]] + [{"key": n.split(" ")[0].rstrip(":"), "value": rec["params"].get(n.split(" ")[0].rstrip(":")), "why": n} for n in win.notes]
    fin = {**fin, "rows": fin["rows"] + own_words(doc, spec)}
    bad = [r for r in fin["rows"] if not r["ok"]]
    if bad:
        doc.update(status="failed", rows=fin["rows"], reason="the finished part is not what the request's own words say: " + "; ".join(r["method"] for r in bad))
        return
    try:
        files, extra = F.write_all(spec, win.cand, rec["params"], fin, out, log, [f["screw"] for f in (doc.get("facts") or {}).get("facts") or [] if f.get("screw") and not f.get("thread")] + [i["screw"] for i in spec.get("interfaces") or [] if i.get("kind") == "bolt_pattern" and i.get("screw") and i.get("hole") != "tapped"])
    except Exception as e:  # noqa: BLE001 - a part whose files cannot be written or do not match the judged part is not delivered
        log("files_error", "error", error=f"{type(e).__name__}: {e}")
        doc.update(status="failed", reason=f"the design passed the final judge but its files could not be written and checked: {type(e).__name__}: {e}")
        return
    doc["files"], doc["rows"], doc["way"] = files, fin["rows"] + extra["rows"], extra.get("way")
    if doc["way"]:          # what was assumed about how it is made follows the way that was found for the shape
        doc["assumed"] = [{**a, "value": doc["way"]["process"]} if isinstance(a, dict) and a.get("key") == "process" else a for a in doc["assumed"]]
    doc["warnings"] += [str(r["warning"]) for r in extra["rows"] if r.get("warning")]
    doc["clearances"] = extra.get("clearances") or []
    doc["asked"] = W.account(spec.get("text"), spec, extra.get("fits") or (), doc["clearances"])
    doc["unread"] = next((a["value"] for a in spec.get("assumed") or [] if a.get("key") == "context.unread"), [])
    doc["quantity"] = W.quantity(spec.get("text") or "") or 1
    doc["warnings"] += [W.says(w) for w in doc["asked"] if w["state"] != "met"] + W.stands(spec.get("text"), spec.get("material")) + [x for x in [W.units(spec.get("text")), W.two_ways(spec.get("text"), doc.get("facts"))] if x]
    bad = [r for r in doc["rows"] if not r["ok"]]
    if bad or not extra["record_ok"]:
        doc.update(status="failed", reason="the written files do not match the judged part: " + "; ".join(_say(r) for r in bad) if bad else f"the evidence record was not accepted: {extra['record_why']}")
        return
    doc.update(status="verified", reason=None, stock=stock_of(out))


def own_words(doc, spec):
    """rows that hold the finished part's material and threads against the words of the request itself. Both readings may have missed the same word; these rows do not come from either"""
    from .judge import row
    text = spec.get("text")
    if not text:
        return []
    out = []
    for name, bad, plain in (("the request's own words: material", W.material(text, spec.get("material")), "Is it the grade, temper and filling the request names?"),
                             ("the request's own words: threads", W.threads(text, [t["thread"] for t in doc.get("threads") or []], [*(spec.get("solid") or []), *(spec.get("interfaces") or [])]), "Do the threads have the pitch the request names?")):
        if not bad and not (W.names_grade if name.endswith("material") else W.names_thread)(text):
            continue                                              # the words name neither: a row that looked at nothing is no check
        out.append(row(name, len(bad), 0, "<=", "mismatches", "words", "; ".join(bad) or "the words of the request, read by rule and without a language model, against the finished part", "", plain))
    return out


def _valued(a, cand, params):
    """an assumed value given as an expression of the design's parameters, as the number it came out at"""
    from ..cad.design import _num
    if not isinstance(a.get("value"), str):
        return a
    try:
        P = {}
        for k, v in {**cand["design"].get("params", {}), **params}.items():
            P[k] = _num(v, {**P, "pi": math.pi})
        return {**a, "value": round(_num(a["value"], {**P, "pi": math.pi}), 4)}
    except Exception:  # noqa: BLE001 - plain text, not an expression
        return a


def summaries(tops, win):
    """one line per topology tried, with why it lost"""
    out = []
    for t in tops:
        b = t.best()
        if b is None:
            if t.skipped:
                out.append({"id": t.cand["id"], "family": t.cand.get("family"), "won": False, "why_lost": t.why, "best_mass_g": None, "designs_judged": 0})
            continue
        g = t.g(b)
        ok = "error" not in b and max(g.values(), default=0.0) <= 1e-9
        why = None
        if t is not win:
            if "error" in b:
                why = f"could not be built: {b['error']}"
            elif not ok:
                n = max(g, key=g.get)
                row = next((r for r in b["rows"] if r["name"] == n), None)
                why = "holds, with less in hand than is kept here" if row is None or row["ok"] else "misses " + _say(row)
            elif t.why:
                why = t.why
            elif win is not None and b["mass_g"] < (win.best() or b)["mass_g"]:
                why = "lighter, but not by enough to be worth the extra machining"
            else:
                why = "heavier than the winner" if win is not None else "did not pass the final judge"
        out.append({"id": t.cand["id"], "family": t.cand.get("family"), "won": t is win, "why_lost": why, "best_mass_g": b.get("mass_g"), "best_params": b["params"], "met_every_row_in_search": ok,
                    "designs_judged": len(t.seen), "final_judge_calls": t.finals, "errors": sum("error" in r for r in t.seen.values())})
    return out


def _finite(x):
    """JSON has no inf or nan"""
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items() if k != "solid"}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    if hasattr(x, "item") and not hasattr(x, "__len__"):
        x = x.item()
    return None if isinstance(x, float) and not math.isfinite(x) else x
