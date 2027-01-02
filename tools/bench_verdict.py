"""The verdict of read_sheet + overlay_sheet + part_check on the sixteen parts of the fourth drawing sample, put beside the examiners' verdict. Practice, not blind: the sheets and verdicts were known.
The sheets, the builders' jobs and the STEP files are not in this repository; --root names the folder that holds them (sheets_K, build_K, audit_K). Prints ids, statuses and, with --say, what is named.

    PYTHONPATH=. python3 tools/bench_verdict.py --root DIR --out DIR [id ...] [--added added.json] [--say]

added.json: {id: {"read": {...}, "views": [{"image", "views"}], "check": {...}}}, what was put in by hand on top of the builders' inputs; --added absent: nothing."""
import argparse
import glob
import json
import os

WHO = {104: 1, 114: 1, 134: 1, 140: 1, 105: 2, 125: 2, 136: 2, 141: 2, 109: 3, 130: 3, 137: 3, 146: 3, 110: 4, 133: 4, 139: 4, 148: 4}
OVER = {134: ["over.json", "over2.json", "over3.json"], 109: ["overT.json", "over.json"], 110: ["ov2.json"], 133: ["ov4.json"], 139: ["ov3.json"], 148: ["ov3.json"]}


def one(i, root, out, add, log=False):
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    load = lambda p: json.load(open(p))
    w, a = f"{root}/build_{WHO[i]}/work/{i}", f"{root}/build_{WHO[i]}/answers/{i}"
    step, out = f"{a}/part.step", f"{out}/{i}"
    go = lambda verb, job, o: run_verb("cad", verb, VERBS[verb], job, o, echo=log)
    read = load(f"{w}/readings.json" if WHO[i] == 1 else f"{w}/read2.json")
    read["image"] = f"{root}/sheets_{WHO[i]}/{i}/{os.path.basename(read['image'])}"
    read.update(add.get("read", {}))
    r = go("read_sheet", read, f"{out}/read")
    if r["status"] in ("bad_job", "error"):
        return r, []
    found, reps = f"{out}/read/found.json", []
    jobs = [load(f"{w}/{f}") for f in OVER.get(i, ["over.json"])] + add.get("views", [])
    seen = set()
    for n, o in enumerate(jobs):
        o["views"] = {k: v for k, v in o["views"].items() if k not in seen}          # 109: the front view with and without its thread; the whole part counts
        seen |= set(o["views"])
        o = {"image": f"{root}/sheets_{WHO[i]}/{i}/{os.path.basename(o.get('image') or read['image'])}", "views": o["views"], "step": step, "sheet": found}
        r = go("overlay_sheet", o, f"{out}/over{n}")
        if r["status"] in ("bad_job", "error"):
            return r, []
        reps.append(f"{out}/over{n}/overlay_sheet.json")
    q = load(f"{a}/requirements.json")
    q = {k: v for k, v in q.items() if k in ("requirements", "left_out", "edge_places", "edge_exempt")}
    q.update(add.get("check", {}))
    return go("part_check", {**q, "step": step, "sheet": found, "overlay": reps}, f"{out}/check"), reps


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ids", nargs="*", type=int)
    p.add_argument("--root", required=True), p.add_argument("--out", required=True), p.add_argument("--added"), p.add_argument("--say", action="store_true")
    o = p.parse_args()
    add, t = json.load(open(o.added)) if o.added else {}, {}
    for i in o.ids or sorted(WHO):
        right = json.load(open(glob.glob(f"{o.root}/audit_*/verdict_{i}.json")[0]))["complete"]
        r, _ = one(i, o.root, o.out, add.get(str(i), {}))
        t[i] = (right, r["status"])
        print(i, "right" if right else "wrong", r["status"], r.get("failed_checks") or "", r.get("must_state") or "", r.get("error") or "", flush=True)
        for k, c in r.get("checks", {}).items() if o.say else []:
            for x in (c.get("wrong") or []) + (c.get("drawn_otherwise") or []) + (c.get("open") if k == "edge_callouts_placed" else []):
                print("     WRONG", k, str(x)[:260])
            n = c.get("not_checked") if k in (r.get("must_state") or []) or k == "coverage" else None
            for x in n if isinstance(n, list) else []:
                print("     open ", k, str(x)[:230])
    n = lambda a, b: sum(1 for x, s in t.values() if x == a and (s == "ok") == b)
    print(f"right parts: {n(True, True)} passed, {n(True, False)} refused. wrong parts: {n(False, True)} passed, {n(False, False)} refused")


if __name__ == "__main__":
    main()
