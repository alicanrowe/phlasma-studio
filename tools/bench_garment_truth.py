"""Scores phlasma/garment/truth_check.py beside PHLASMA's own verdict on the garment cases of tests/breakit. Each simulated case is run with drape's public checkpoint
option, then resumed for 0.25 s more, so the settled check has a second state. Planted states get the good run's own later movement added.

    PYTHONPATH=. python3 tools/bench_garment_truth.py --split dev [--only id ...] [--out rows.json]"""
import argparse
import copy
import json
import os
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.breakit import cases_garment as C  # noqa: E402
from tests.breakit import garments as g  # noqa: E402
from phlasma.garment import truth_check as G  # noqa: E402

MORE = 0.25
_LATER = {}


def run_and_continue(j, spec):
    """the run, then the same run resumed from its last checkpoint for MORE seconds"""
    s = j["sim"]
    n = [int(s[k] / s["dt"]) for k in ("sew_s", "pose_s", "settle_s")]
    last = next((q for q in reversed(n) if q), 0)
    if not last:
        r, o = g.drape(j, spec)
        return r, o, None
    d = tempfile.mkdtemp(prefix="bench_garment_")
    ck = os.path.join(d, "ck.npz")
    r, o = g.drape(j, spec, checkpoint=ck, checkpoint_every=last)
    _, o2 = g.drape(j, spec, checkpoint=ck, checkpoint_every=10 ** 9, settle_s=n[2] * s["dt"] + MORE)
    return r, o, o2


def later_of(base):
    if base not in _LATER:
        j, s = C.BASE[base]()
        _, o, o2 = run_and_continue(j, s)
        _LATER[base] = g.state(o2)["X"] - g.state(o)["X"]
    return _LATER[base]


def one(cid):
    b = C.BUILD[cid]()
    j = b["job"]
    j["sim"].update(b.get("sim") or {})
    if b.get("plant"):
        r, o, j, s = C.execute(cid)
        st = g.state(o)
        t = G.judge(j, s, st, body=G.read_obj(os.path.join(o, "mannequin.obj")), later=st["X"] + later_of(b["plant"][0]), later_s=MORE)
    else:
        s = b["spec"]
        r, o, o2 = run_and_continue(copy.deepcopy(j), s)
        t = G.judge_run(j, s, o, o2, MORE)
    return g.verdict(r), t


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--split", choices=("dev", "heldout"), required=True)
    a.add_argument("--only", nargs="*")
    a.add_argument("--out")
    o = a.parse_args()
    rows = []
    for c in C.CASES:
        if c.split != o.split or c.id not in C.BUILD or (o.only and c.id.split("/")[1] not in o.only):
            continue
        t0 = time.time()
        (pv, _), t = one(c.id)
        caught = t["status"] != "ok"
        rows.append(dict(id=c.id, truth=c.truth, split=c.split, phlasma=pv, tool=t["status"], failed=t["failed"], checks=t["checks"], ok=caught == (c.truth == "bad"), s=round(time.time() - t0, 1)))
        print(f"{'ok   ' if rows[-1]['ok'] else 'WRONG'} {c.truth:4s} {c.id:36s} phlasma={pv:7s} tool={t['status']:12s} {','.join(t['failed'])}", flush=True)
        if o.only:
            print(json.dumps(t["checks"], indent=1, default=float))
    for who in ("phlasma", "tool"):
        fp = sum(r["truth"] == "bad" and r[who] in ("pass", "ok") for r in rows)
        fa = sum(r["truth"] == "good" and r[who] not in ("pass", "ok") for r in rows)
        print(f"{who}: {fp} false passes of {sum(r['truth'] == 'bad' for r in rows)} bad, {fa} false alarms of {sum(r['truth'] == 'good' for r in rows)} good")
    if o.out:
        json.dump(rows, open(o.out, "w"), indent=1, default=float)


if __name__ == "__main__":
    main()
