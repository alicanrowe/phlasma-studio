"""Adversarial held-out set for PHLASMA's own checks: parts, jobs and garments with a KNOWN truth, scored as a judge is scored.

Each lane file tests/breakit/cases_<lane>.py has CASES = [Case(...)]. `run` calls PHLASMA's real public path (a verb or the check a verb uses)
and returns what PHLASMA said: "pass", "fail" or "refused" (BadJob / a loud error that names the problem). An unhandled crash is "crash".
truth is set by construction or by an independent closed form / published number, never by PHLASMA itself.
  truth "bad":  pass = FALSE PASS (the worst outcome); fail or refused = caught
  truth "good": pass = correct; fail or refused = false alarm
split: "dev" cases may be used to find and fix a defect. "heldout" cases are written and scored BEFORE any fix and are not used to design one.
tests/breakit/baseline.json freezes the first score of every case (at the commit named in it). It is never edited to look better.

    PYTHONPATH=. python -m tests.breakit.harness [lane ...] [--out scores.json] [--freeze]"""
import argparse
import glob
import importlib
import json
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Callable

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE = os.path.join(HERE, "baseline.json")


@dataclass
class Case:
    id: str                 # "<lane>/<short-name>", unique
    area: str               # the module or verb on trial
    truth: str              # "bad" | "good"
    why: str                # one sentence: what is wrong (or right) with it and how that is known
    run: Callable           # () -> "pass" | "fail" | "refused", or (verdict, detail)
    split: str = "dev"      # "dev" | "heldout"
    source: str = ""        # published source of the truth, where it is not by construction


def lanes():
    return sorted(os.path.basename(f)[6:-3] for f in glob.glob(os.path.join(HERE, "cases_*.py")) if not f.endswith("cases_blind_solid.py"))  # those have their own runner, tools/blind_solid.py


def load(names=None):
    out = []
    for n in names or lanes():
        out += importlib.import_module(f"tests.breakit.cases_{n}").CASES
    ids = [c.id for c in out]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    for c in out:
        assert c.truth in ("bad", "good") and c.split in ("dev", "heldout"), c.id
    return out


def score_one(c):
    from phlasma.core.jobs import BadJob
    t = time.time()
    try:
        v = c.run()
        v, detail = v if isinstance(v, tuple) else (v, "")
    except BadJob as e:
        v, detail = "refused", str(e)[:200]
    except Exception as e:      # an unnamed crash is not a verdict
        v, detail = "crash", f"{type(e).__name__}: {e}"[:200]
    assert v in ("pass", "fail", "refused", "crash"), (c.id, v)
    good = v == "pass" if c.truth == "good" else v in ("fail", "refused")
    kind = "correct" if good else "crash" if v == "crash" else "false_pass" if c.truth == "bad" else "false_alarm"
    return {"id": c.id, "area": c.area, "truth": c.truth, "split": c.split, "verdict": v, "result": kind, "detail": str(detail)[:200],
            "seconds": round(time.time() - t, 2)}


def summary(rows):
    out = {}
    for sp in ("dev", "heldout"):
        r = [x for x in rows if x["split"] == sp]
        bad, good = [x for x in r if x["truth"] == "bad"], [x for x in r if x["truth"] == "good"]
        out[sp] = {"cases": len(r), "bad": len(bad), "good": len(good), "false_pass": sum(x["result"] == "false_pass" for x in bad),
                   "false_alarm": sum(x["result"] == "false_alarm" for x in good), "crash": sum(x["result"] == "crash" for x in r)}
    return out


def main():
    a = argparse.ArgumentParser()
    a.add_argument("lanes", nargs="*")
    a.add_argument("--out")
    a.add_argument("--freeze", action="store_true", help="add first scores of NEW cases to baseline.json; existing rows are never changed")
    o = a.parse_args()
    rows = []
    for c in load(o.lanes):
        rows.append(score_one(c))
        r = rows[-1]
        print(f"{r['result']:12s} {r['split']:8s} {r['id']}  [{r['verdict']}] {r['detail'][:110]}", flush=True)
    s = summary(rows)
    print(json.dumps(s, indent=1))
    if o.out:
        json.dump({"summary": s, "rows": rows}, open(o.out, "w"), indent=1)
    if o.freeze:
        b = json.load(open(BASELINE)) if os.path.exists(BASELINE) else {}
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=HERE).stdout.strip()
        for r in rows:
            b.setdefault(r["id"], {k: r[k] for k in ("area", "truth", "split", "verdict", "result", "detail")} | {"commit": sha})
        json.dump(dict(sorted(b.items())), open(BASELINE, "w"), indent=1)


if __name__ == "__main__":
    main()
