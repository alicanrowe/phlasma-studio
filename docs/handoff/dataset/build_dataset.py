#!/usr/bin/env python3
"""Build fine-tuning examples from PHLASMA's own catches, lessons and heat-map data.

    python3 build_dataset.py            # reads source/, writes train.jsonl and eval.jsonl next to it

Chat format, one JSON object per line: {"messages":[system,user,assistant], "meta":{...}}. Works with any trainer that
accepts chat JSONL. Deterministic: same sources give the same files. Add a source row, re-run.
Only public material goes in here (this repo is public). Rules in SYSTEM are the ones in docs/handoff/JUDGING.md.
"""
import hashlib, json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "source")
SYSTEM = ("You are a design-checking assistant for PHLASMA, a robotics and mechanism design tool. Judge by checks, not "
          "opinion. Say calculated, simulated or measured. Never claim a part was built or tested unless it was. Never "
          "loosen a limit to pass a check. Every real-world failure becomes an automatic check. Drives need at least 2x "
          "torque margin; a wall beside a bore must be at least half the sheet thickness.")


def ex(kind, key, user, assistant):
    return {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user},
                         {"role": "assistant", "content": assistant}], "meta": {"kind": kind, "key": key}}


def catches():
    d = json.load(open(os.path.join(SRC, "catches.json")))
    for e in d["entries"]:
        yield ex("diagnose", e["id"],
                 f"Project {e['project']}, {e['mechanism']}. Reported problem: {e['wrong']}\nWhat found it, what should change, and how sure are we?",
                 f"Found by: {e['found_by']}.\nChange: {e['changed']}\nBasis: {e['basis']}\nStatus: {e['status']}.")
        # write the log entry from the facts
        fields = {k: e[k] for k in ("id", "date", "project", "mechanism", "status", "found_by", "wrong", "changed", "basis")}
        facts = {k: fields[k] for k in ("project", "mechanism", "found_by", "wrong", "changed", "basis")}
        yield ex("write_catch", e["id"],
                 "Write the catches.json entry (JSON only, honest status, no claim that anything was built) for: " + json.dumps(facts),
                 json.dumps(fields))


def lessons_cad():
    rows = [l for l in open(os.path.join(SRC, "LESSONS_cad.md")) if l.startswith("|")][2:]
    for r in rows:
        a, b = [c.strip() for c in r.strip().strip("|").split(" | ", 1)]
        yield ex("lesson_cad", hashlib.sha1(a.encode()).hexdigest()[:8],
                 f"This passed the old checks and failed in real life: {a}\nWhat automatic check or rule stops it now?", b)


def lessons_fit():
    for l in open(os.path.join(SRC, "LESSONS_fit.md")):
        m = re.match(r"(\d+)\. (.*)", l)
        if m:
            yield ex("lesson_fit", m.group(1), "State a PHLASMA garment-fit rule and the check behind it (lesson %s)." % m.group(1), m.group(2))


def drive_verdicts():
    m = json.load(open(os.path.join(SRC, "heatmap_motors.json")))
    for ver in ("before", "after"):
        for name, v in m[ver].items():
            ok = v["margin"] >= 2.0
            yield ex("verdict_drive", f"{ver}-{name}",
                     f"Stinger drive '{name}' ({ver} the redesign): margin {v['margin']}x, needs {v['need_nm']} N m. Pass or fail, and what next?",
                     (f"Pass: {v['margin']}x is at least the 2x rule. Calculated from the CAD, not measured on a bench." if ok else
                      f"Fail: {v['margin']}x is under the 2x rule. Re-size the drive or reduce the load; do not lower the limit. Re-run cad buildable drives after the change."))


def main():
    allx = [x for g in (catches(), lessons_cad(), lessons_fit(), drive_verdicts()) for x in g]
    tr, ev = [], []
    for x in allx:  # stable split by hash: about 1 in 5 held out
        (ev if int(hashlib.sha1((x["meta"]["kind"] + x["meta"]["key"]).encode()).hexdigest(), 16) % 5 == 0 else tr).append(x)
    for name, rows in (("train.jsonl", tr), ("eval.jsonl", ev)):
        with open(os.path.join(HERE, name), "w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    kinds = {}
    for x in allx:
        kinds[x["meta"]["kind"]] = kinds.get(x["meta"]["kind"], 0) + 1
    print(json.dumps({"train": len(tr), "eval": len(ev), "kinds": kinds}))


if __name__ == "__main__":
    main()
