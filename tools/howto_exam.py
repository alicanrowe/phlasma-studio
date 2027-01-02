"""How many finished parts come back with a file to make them from?

    python tools/howto_exam.py PARTS OUT [--jobs 4] [--minutes 45]      run `howto` on every folder in PARTS, one answer per file in OUT
    python tools/howto_exam.py --table OUT                              the counts and one line per part, as Markdown

A part that already has an answer in OUT is left alone, so a stopped run can go on.
"""
import argparse
import collections
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def one(a):
    from phlasma.cad.howto import for_make
    folder, out, minutes = a
    n = os.path.basename(folder)
    r = for_make(folder, minutes=minutes)
    with open(os.path.join(out, n + ".json"), "w") as f:
        json.dump(r, f, indent=1, default=str)
    return n, r


def line(n, r):
    return f"| {n} | {r.get('material', '')} | {r['result']}{' (' + r['because'] + ')' if r.get('because') else ''} | {float(r.get('seconds') or 0):.0f} s | {r['headline']}{' ' + ' '.join(r['why'])[:200] if r['result'] == 'refused' else ''} |"


def table(out):
    rs = {f[:-5]: json.load(open(os.path.join(out, f))) for f in sorted(os.listdir(out)) if f.endswith(".json")}
    c = collections.Counter(r["result"] for r in rs.values())
    ok = [r for r in rs.values() if r["result"] != "refused" and r["files"]]
    odd = [n for n, r in rs.items() if r.get("stock_checked") is False]
    print(f"{len(ok)} of {len(rs)} parts with a file: " + ", ".join(f"{k} {v}" for k, v in c.most_common()))
    print(f"{len(odd)} of them in a sheet the laser vendor does not list: " + ", ".join(odd) + "\n")
    print("| Part | Material | Answer | Time | |\n|---|---|---|---|---|")
    for n, r in rs.items():
        print(line(n, r))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parts")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--table", action="store_true")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--minutes", type=float, default=45)
    a = ap.parse_args()
    if a.table:
        table(a.parts)
        sys.exit()
    os.makedirs(a.out, exist_ok=True)
    todo = [os.path.join(a.parts, d) for d in sorted(os.listdir(a.parts)) if os.path.isdir(os.path.join(a.parts, d)) and not os.path.exists(os.path.join(a.out, d + ".json"))]
    with ProcessPoolExecutor(a.jobs, max_tasks_per_child=1) as pool:
        for f in as_completed([pool.submit(one, (d, a.out, a.minutes)) for d in todo]):
            print(line(*f.result()), flush=True)
