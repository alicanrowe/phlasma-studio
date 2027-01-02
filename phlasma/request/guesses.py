"""A part that fails only because of a size nobody asked for. The reader of a described shape has to give a number for everything, and says with `why` which ones are its own guesses (how deep the scallops
of a knob are, the radius of a bend). When the part as read does not pass, those may move; a number of the request never does. What is looked for is the part nearest to the one described, not the lightest:
the change is the sum of |ln(new/guess)| over the guesses, and a guess goes back as far as the part still passes. A change that costs the part one of its holes does not count.

    guesses(spec)                 the names of the dims that may move
    mend(names, start, score)     -> {dim: value} of the ones that had to move, or None when no such part was found
    moved(spec, new)              the spec with them, and a line in `assumed` for each

No random numbers; the same request ends at the same part."""
import itertools
import math
import re

from . import schema as S

FACTORS = (0.9, 1.11, 0.75, 1.33, 0.55, 1.8, 0.35, 2.8, 0.2, 5.0)          # a guess is tried from near to far. MY CHOICE
PAIRS = ((1.8, 1.33), (1.33, 1.33), (1.8, 1.8), (0.75, 1.33), (0.55, 1.8), (2.8, 1.8))          # MY CHOICE
CALLS, BACK = 90, 4          # coarse designs judged at most; halvings on the way back. MY CHOICE
SURE = 4          # designs that go to the final check at most. MY CHOICE
GRID = 0.05          # mm (or degrees)


def guesses(spec):
    """dims with a reason and no number of the request behind them. A quote with a figure or a size name in it ("M5 holes") makes a dim the request's own. Left out as well: what a limit or an overall size is
    made from, how large the faces are that hold the part or take its load, and how far out the load sits; moving those would make the test easier, not the part better"""
    dims = spec.get("dims") or {}
    out = [n for n, d in dims.items() if d.get("value") and d.get("why") and d["why"] != S.NO_WHY and not re.search(r"\d", str(d.get("quote") or "")) and not S.readings(str(d.get("quote") or ""))]
    barred = _texts([spec.get(k) for k in ("limits", "size_mm", "stated_dims", "loads")])
    for f in spec.get("interfaces") or []:
        at = f.get("at") or []
        k = "xyz".find(str(f.get("normal") or "")[-1:])
        barred += _texts({a: v for a, v in f.items() if a != "at"}) + (_texts([v for i, v in enumerate(at) if i != k]) if f.get("role") != "fixed" else [])
    used, barred = _reach(_texts(spec.get("solid")), dims), _reach(barred, dims)
    return [n for n in out if n in used and n not in barred]


def _reach(texts, dims):
    """the dims these expressions are made from, all the way down"""
    names = set().union(*(S._names(t) for t in texts), set()) & set(dims)
    return names.union(*(S._needs(dims, n) for n in names))


def _texts(v):
    """every expression in a piece of the spec"""
    if isinstance(v, str):
        return [v] if S._names(v) else []
    if isinstance(v, dict):
        return [t for k, x in v.items() if k not in ("quote", "why", "note", "id", "on", "case", "role", "kind", "type", "of", "axis", "normal", "mode", "edges", "layout", "hole", "screw", "what", "op") for t in _texts(x)]
    return [t for x in v for t in _texts(x)] if isinstance(v, (list, tuple)) else []


def handles(cand, params):
    """how many ways there are through a part (its genus, by Euler and Poincare), or None when it cannot be built"""
    from ..cad import features as FT
    b = FT.build(cand["design"], params)
    if not b["ok"] or b["solid"] is None:
        return None
    s = b["solid"]
    F = s.faces()
    chi = len(s.vertices()) - len(s.edges()) + len(F) - sum(len(f.inner_wires()) for f in F)
    return round(len(s.shells()) - chi / 2)


def moved(spec, new):
    """the spec with these guesses changed; what was guessed and why it moved goes to `assumed`"""
    s = {**spec, "dims": {n: dict(d) for n, d in spec["dims"].items()}}
    notes = []
    for n, v in new.items():
        was = s["dims"][n]["value"]
        s["dims"][n].update(value=v)
        notes.append({"key": f"dims.{n}", "value": v, "why": f"{s['dims'][n]['why']}; first taken as {was:g}, moved because the part did not pass with it. The request gives no number for it"})
    keys = {x["key"] for x in notes}
    s["assumed"] = [a for a in spec.get("assumed") or [] if not (isinstance(a, dict) and a.get("key") in keys)] + notes
    return s


def mend(names, start, score, late=lambda: False, sure=lambda p: True):
    """names: the guesses; start: {name: value}; score(values) -> 0 when the part passes, else how far off it is (inf: cannot be built);
    sure(values): the slow, final answer on one that passes. Coordinate steps from near to far, the best one kept, until it passes;
    then each guess back towards its start. -> {name: value} of the ones that moved, or None"""
    seen = {}

    def ask(p):
        k = tuple(round(p[n], 6) for n in names)
        if k not in seen:
            if len(seen) >= CALLS or late():
                return math.inf
            seen[k] = score(dict(p))
        return seen[k]

    def off(p):
        return sum(abs(math.log(p[n] / start[n])) for n in names)
    grid = lambda x: max(GRID, round(round(x / GRID) * GRID, 6))
    at, best = dict(start), ask(start)
    if best == 0:
        return {}
    while best > 0:
        tried = []
        for f in FACTORS:          # all guesses a little, before any of them much
            for n in names:
                p = {**at, n: grid(at[n] * f)}
                if p[n] != at[n]:
                    tried.append((ask(p), off(p), p))
            if any(t[0] == 0 for t in tried):
                break
        v, _, p = min(tried, key=lambda t: (t[0], t[1]), default=(math.inf, 0, at))
        if not v < best * (1 - 1e-6) and not (math.isinf(best) and v < best) and len(names) > 1:          # a larger bend runs into the holes: two that have to move together
            for f, g in PAIRS:
                for a, b in itertools.permutations(names, 2):
                    p2 = {**at, a: grid(at[a] * f), b: grid(at[b] * g)}
                    tried.append((ask(p2), off(p2), p2))
                if any(t[0] == 0 for t in tried):
                    break
            v, _, p = min(tried, key=lambda t: (t[0], t[1]))
        if not v < best * (1 - 1e-6) and not (math.isinf(best) and v < best):
            return None
        at, best = p, v
    for n in names:          # back to what the reader drew, as far as it goes
        if at[n] == start[n]:
            continue
        if ask({**at, n: start[n]}) == 0:
            at[n] = start[n]
            continue
        good, bad = at[n], start[n]
        for _ in range(BACK):
            m = grid((good + bad) / 2)
            if m in (good, bad):
                break
            if ask({**at, n: m}) == 0:
                good = m
            else:
                bad = m
        at[n] = good
    held = sorted((off(dict(zip(names, k))), k) for k, v in seen.items() if v == 0)
    for _, k in _spread([h for h in held if h[0] >= off(at) - 1e-9], SURE):          # the nearest may sit right on a limit, where the finer check says no: then one further in
        p = dict(zip(names, k))
        if sure(p):
            return {n: p[n] for n in names if p[n] != start[n]}
    return None


def _spread(v, n):
    """the first of a list and n - 1 more, evenly to its end"""
    return v if len(v) <= n else [v[round(i * (len(v) - 1) / (n - 1))] for i in range(n)]
