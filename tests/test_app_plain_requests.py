"""What ordinary people type (tests/data/plain_requests.json, written before the reader was opened) against what the window answers."""
import json
import math
import os
import re

import pytest

from phlasma.app.parse import parse

CASES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "plain_requests.json"), encoding="utf-8"))["requests"]


def numbers(x):
    """every number in an answer, those inside worked-out sums as well ("120 - 2*12")"""
    if isinstance(x, dict):
        return [n for v in x.values() for n in numbers(v)]
    if isinstance(x, (list, tuple)):
        return [n for v in x for n in numbers(v)]
    if isinstance(x, str):
        return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", x)]
    return [float(x)] if isinstance(x, (int, float)) and not isinstance(x, bool) else []


def verdict(r):
    asked = " ".join([*(m["question"] for m in r.get("missing") or []), r.get("refused") or ""])
    if r.get("verb") and not r.get("refused") and not r.get("missing"):
        return "made", asked
    return ("ask" if "?" in asked else "no"), asked


def wrong(c):
    """what an answer gets wrong, or "" """
    r = parse(c["text"])
    got, asked = verdict(r)
    if got != c["expect"]:
        return f"{got}, not {c['expect']}: {asked}"
    if got == "no":
        return f"offers {r['near']}" if r.get("near") else ""
    if got == "ask":
        return "" if any(re.search(rx, asked, re.I) for rx in c["about"]) else f"asks about something else: {asked}"
    job = {k: v for k, v in r["job"].items() if k != "text"}
    have = numbers({k: {a: b for a, b in v.items() if a not in ("text", "assumed")} if k == "spec" else v for k, v in job.items()})
    lost = [n for n in c["holds"] if not any(math.isclose(n, abs(h), rel_tol=2e-3) for h in have)]
    told = " ".join(r.get("unused") or [])
    quiet = [w for w in c["left_out"] if w.lower() not in told.lower()]
    return "; ".join([*([f"lost {lost}"] if lost else []), *([f"says nothing of {quiet}"] if quiet else []), *([f"unread {r['unread']}"] if r.get("unread") else [])])
