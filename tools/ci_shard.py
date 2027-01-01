#!/usr/bin/env python3
"""`python tools/ci_shard.py I N`: the test files CI shard I of N runs, longest first into the emptiest shard.
Times come from tests/durations.json (seconds per file); a file not listed there counts as 10 s, so new tests need no registration.
Refresh: `python -m pytest tests -n 4 --junitxml=j.xml` then `python tools/ci_shard.py --record j.xml`."""
import collections, glob, json, os, sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMES = os.path.join(ROOT, "tests", "durations.json")


def files():
    return sorted(os.path.relpath(f, ROOT).replace(os.sep, "/") for f in glob.glob(os.path.join(ROOT, "tests", "**", "test_*.py"), recursive=True))


def shard(i, n):
    t = json.load(open(TIMES))
    load, out = [0.0] * n, [[] for _ in range(n)]
    for f in sorted(files(), key=lambda f: (-t.get(f, 10.0), f)):
        k = load.index(min(load))
        load[k] += t.get(f, 10.0)
        out[k].append(f)
    return out[i]


def record(xml):
    t = collections.Counter()
    for c in ET.parse(xml).iter("testcase"):   # our own junit file, not outside input
        p = c.get("classname").split(".")
        while p and not os.path.exists(os.path.join(ROOT, *p) + ".py"):
            p.pop()
        t["/".join(p) + ".py"] += float(c.get("time"))
    json.dump({k: round(v, 1) for k, v in sorted(t.items())}, open(TIMES, "w"), indent=0)


if __name__ == "__main__":
    if sys.argv[1] == "--record":
        record(sys.argv[2])
    else:
        print("\n".join(shard(int(sys.argv[1]), int(sys.argv[2]))))
