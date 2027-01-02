"""The radius and chamfer callouts of a sheet, written down with how far each one reaches: the `edges` and `general_notes` of a read_sheet job. part_check then looks for every one on the part
(edge_rounds.py). What this cannot do is read: it only compares what you wrote with itself, with the notes you copied and with the leader arrows the tracer found.

  "edges": [{"id": "rim", "kind": "round", "value": "0.5", "text": "R0.5 (ALL EXTERIOR FILLETS)", "scope": "outside", "leader": "h4"}, ...]
    kind     round | chamfer | break ("BREAK SHARP EDGES", "DEBURR": nothing a model shows; listed, never measured)
    value    as printed, as a string; "angle" of a chamfer when it is not 45
    text     as printed, all of it. Or "drawn": where the sheet draws it without a word (a double line along an edge, a corner sized off the scale). One of the two
    extent   "count": 4                for "4X", for a single arrow (1), and for "TYP": then count the places on the sheet yourself
             "scope": "outside"        every outside (convex) edge of the part that no other callout covers
                      "inside"         every inside (concave) one
                      "all"            both: "UNMARKED EDGES R0.5", "UNLESS NOTED"
                      "radii"          "ALL RADII 5 UNLESS NOTED": gives a size to the rounds that are there, and asks for none
             "only": "inside the pockets"   with a scope, when the text itself limits it. part_check then wants to know where that is
    "same_as": "rim"                   the same places called out once more, in a detail or a second view: then the two counts are not added
    where    "leader": "h4" or ["h4", "h5"] | "at": [x, y] or a list of them (arrow tips, sheet px) | "note": true (stands in general_notes). Not needed with "drawn"
  "general_notes": ["ALL RADII 5 UNLESS NOTED", ...]   every note that is not on a leader, from beside the views and from the title block, as printed. [] says: looked, there is none.
             {"text": "ALL BENDS K 0.33", "no_edge": "why"} for one that only sounds like an edge callout
  "ignore": {"h7, h9": "section arrows"}   a leader arrow that carries no dimension and no callout

Each callout comes back with `tips`: [[x, y, was an arrowhead found there?], ...]. part_check holds the part to a tip that was found; one given by hand should be on the line, within 3 px.

`open`: what is missing before the callouts count as read. Every radius among `dimensions` needs an entry too, because a radius alone does not say how many places it has."""
import re

import numpy as np

from phlasma.core.jobs import BadJob

KEYS = {"id", "kind", "value", "angle", "text", "drawn", "count", "scope", "only", "leader", "at", "note", "same_as"}
KINDS, SCOPES = ("round", "chamfer", "break"), ("outside", "inside", "all", "radii")
TIMES = re.compile(r"(?<![\d.,])(\d+)[xX×](?!\s*\d+(?:[.,]\d+)?\s*(?:°|deg))|(?<![\d.,])(\d+)\s*(?:places|plcs)\b", re.I)
ALL = re.compile(r"\b(all|every)\b(\W+\w+){0,3}?\W+(edge|fillet|radi|round|chamfer|corner|over\b)|\b(everywhere|unless|unmarked|unspecified|undimensioned)\b", re.I)
EDGY = re.compile(r"\bR\s?\d|\b(radi(us|i)|fillet\w*|chamfer\w*|rounds?|rounded|edges?|corners?|burrs?|deburr\w*)\b", re.I)
TIP = 8.0          # px: an arrow given by hand is the one found this near


def _flat(s):
    return re.sub(r"\W+", "", s).lower()


def _within(a, b):
    return bool(_flat(a or "")) and _flat(a) in _flat(b or "")


def _tips(d, F, what):
    from .read_sheet import point
    out = []
    for h in [d["leader"]] if isinstance(d.get("leader"), str) else d.get("leader") or []:
        if h not in F["leaders"]:
            raise BadJob(f"{what}: there is no leader {h!r}; leaders found: h1 to h{len(F['leaders'])}")
        out.append(F["leaders"][h]["tip"])
    a = d.get("at") or []
    return out + [point(p, what) for p in (a if a and isinstance(a[0], (list, tuple)) else [a] if a else [])]


def _one(d, n, F, ids):
    """(row, tips, what is wrong with it)"""
    from .read_sheet import number
    if not isinstance(d, dict):
        raise BadJob("edges: each callout is an object")
    i = str(d.get("id", f"e{n + 1}"))
    what, odd = f"edge callout {i}", sorted(set(d) - KEYS)
    if odd or i in ids:
        raise BadJob(f"{what}: " + (f"unknown keys {odd}; known: {sorted(KEYS)}" if odd else "this id is used twice (among `dimensions` and `edges`)"))
    k = d.get("kind")
    if k not in KINDS:
        raise BadJob(f"{what}: kind {k!r} is not one of {KINDS}")
    text, drawn = str(d.get("text") or "").strip(), str(d.get("drawn") or "").strip()
    if bool(text) == bool(drawn):
        raise BadJob(f"{what}: give 'text' (as printed) or, for one that is drawn and not printed, 'drawn' (where)")
    tips, bad = _tips(d, F, what), []
    if text and not tips and d.get("note") is not True:
        raise BadJob(f"{what}: say where it stands: leader, at, or note: true")
    if k == "break":
        if not re.search(r"break|broken|burr|sharp", text, re.I):
            bad.append("kind 'break' is for a text that says to break or deburr edges")
        return i, {"kind": k, "text": text}, tips, bad
    v, half = number(d.get("value"), what)
    c, s = d.get("count"), d.get("scope")
    if (c is None) == (s is None):
        raise BadJob(f"{what}: say how far it reaches: 'count' (1 for a single arrow) or 'scope', one of {SCOPES}")
    if c is not None and (not isinstance(c, int) or isinstance(c, bool) or c < 1) or s is not None and s not in SCOPES:
        raise BadJob(f"{what}: count is a whole number from 1, scope one of {SCOPES}")
    if s == "radii" and k != "round" or "only" in d and (s is None or not str(d["only"]).strip()):
        raise BadJob(f"{what}: " + ("scope 'radii' is for rounds" if "only" not in d else "'only' says which part of a scope the text means"))
    a = d.get("angle", 45)
    if not isinstance(a, (int, float)) or isinstance(a, bool) or not 0 < a < 90 or "angle" in d and k != "chamfer":
        raise BadJob(f"{what}: angle is that of a chamfer, between 0 and 90 degrees")
    if text:
        if not any(abs(float(q.replace(",", ".")) - v) < 1e-9 for q in re.findall(r"\d+(?:[.,]\d+)?|(?<!\d)[.,]\d+", text)):
            bad.append(f"its text {text!r} does not hold the number {d['value']}")
        m = TIMES.search(text)
        m = int(m.group(1) or m.group(2)) if m else None
        if m and c is not None and c != m:
            bad.append(f"its text says {m} places and the job says {c}")
        if ALL.search(text) and s is None:
            bad.append(f"its text {text!r} speaks of all edges or of unmarked ones: that is a scope, not a count")
        if c == 1 and re.search(r"\btyp", text, re.I):
            bad.append("TYP stands for more than one place: count them on the sheet, or give a scope")
        o, n_ = re.search(r"\b(out|ext)(side|er|erior|ernal)", text, re.I), re.search(r"\b(in)(side|ner|terior|ternal)", text, re.I)
        if s == "inside" and o and not n_ or s == "outside" and n_ and not o:
            bad.append(f"its text says {(o or n_).group(0).lower()} and the job says {s}")
    row = {"kind": k, "value": str(d["value"]).strip().replace(",", "."), **({"angle": a} if k == "chamfer" else {}), **({"text": text} if text else {"drawn": drawn}), **({"count": c} if s is None else {"scope": s}),
           **({"only": str(d["only"]).strip()} if "only" in d else {}), **({"same_as": d["same_as"]} if "same_as" in d else {})}
    return i, row, tips, bad


def notes(job):
    """[(text, why it is no edge callout or None)] or None when the job does not say"""
    g = job.get("general_notes")
    if g is None:
        return None
    out = []
    for q in g if isinstance(g, list) else [None]:
        t, w = (q, None) if isinstance(q, str) else (q.get("text"), q.get("no_edge")) if isinstance(q, dict) and set(q) == {"text", "no_edge"} else (None, None)
        if not isinstance(t, str) or not t.strip() or w is not None and not str(w).strip():
            raise BadJob("general_notes is a list of the notes as printed ([] when there are none); one that is no edge callout is {'text', 'no_edge': why}")
        out.append((t.strip(), w))
    return out


def stated(job, F, rows):
    """({id: callout}, what is still open, what contradicts itself). rows: the checked `dimensions`"""
    if "edges" not in job and "general_notes" not in job:
        return None, ["the job does not list the radius and chamfer callouts: give 'edges' and 'general_notes' ([] for none)"], []
    E, tips, wrong, open_ = {}, [], [], []
    given = job.get("edges")
    if given is None:
        open_.append("'edges' is missing: the list of radius and chamfer callouts, [] for none")
    if given is not None and not isinstance(given, list):
        raise BadJob("read_sheet: 'edges' is a list")
    for n, d in enumerate(given or []):
        i, row, t, bad = _one(d, n, F, set(E) | {R["id"] for R in rows})
        heads = [s["tip"] for s in F["leaders"].values()] + [h["tip"] for h in F.get("trace", {}).get("heads", [])]
        for q in t:                                # an arrow given by hand is the one the tracer found beside it; part_check looks for the edge there
            h = min(heads, key=lambda h: np.hypot(*(h - q)), default=None)
            found = h is not None and np.hypot(*(h - q)) < TIP
            row.setdefault("tips", []).append([*(round(float(c), 1) for c in (h if found else q)), bool(found)])
        E[i] = row
        tips += t
        wrong += [f"{i}: {b}" for b in bad]
    for i, q in E.items():
        o = E.get(q.get("same_as"))
        if "same_as" in q and (o is None or o is q or "same_as" in o or o["kind"] != q["kind"] or float(o["value"]) != float(q["value"]) or q.get("count", 1) > o.get("count", 10 ** 9)):
            raise BadJob(f"edge callout {i}: same_as names another callout of the same kind and size that counts at least as many places; got {q['same_as']!r}")
    N = notes(job)
    if N is None:
        open_.append("'general_notes' is missing: say that the margins and the title block were read, [] when they hold no note")
    for t, w in N or []:
        if w is None and EDGY.search(t) and not any(_within(q.get("text"), t) or _within(t, q.get("text")) for q in E.values()):
            open_.append(f"the note {t!r} speaks of edges or radii, and no entry of 'edges' has its text")
    for d in given or []:
        if d.get("note") is True and not any(_within(d.get("text"), t) for t, _ in N or []):
            open_.append(f"{d.get('id')}: said to be a general note, and 'general_notes' does not hold it")
    for R in rows:
        if R["kind"] == "radius" and not any(q["kind"] == "round" and abs(float(q["value"]) - R["value"]) < 1e-9 for q in E.values()):
            open_.append(f"{R['id']}: R{R['value']:g} was read as one size; say in 'edges' in how many places it is, count 1 for a single arrow")
    used = [np.asarray(p, float) for p in tips] + [R[k] for R in rows for k in ("a", "b", "at") if k in R]
    left = {h: s for h, s in F["leaders"].items() if h not in (job.get("ignore") or {}) and not any(np.hypot(*(s["tip"] - p)) < TIP for p in used)}
    if left:
        open_.append(f"leader arrows nobody accounts for: {', '.join(f'{h} at {s_[0]:.0f}, {s_[1]:.0f}' for h, s in left.items() for s_ in [s['tip']])}. Put each in 'edges' or 'dimensions', or in 'ignore' with a reason")
    return E, open_, wrong
