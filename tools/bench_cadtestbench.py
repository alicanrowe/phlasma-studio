"""PHLASMA on CADTestBench (Mallis et al., NeurIPS 2026 Evaluations & Datasets): an agent reads the prompt and writes a PHLASMA job, PHLASMA makes the part, the benchmark's own scorer judges it.

    python tools/bench_cadtestbench.py prompts --data DIR --set A              id and prompt only: the sole thing the job writer reads
    python tools/bench_cadtestbench.py bridge  --data DIR --py VENV_PY --refs DIR --out DIR     is the STEP bridge neutral? (programs outside both samples)
    python tools/bench_cadtestbench.py run     --data DIR --py VENV_PY --out DIR --set A [--jobs A1] [--only ID ...]
    python tools/bench_cadtestbench.py wrong   --data DIR --py VENV_PY --out DIR --models CADTESTBENCH/results/paper_baselines --set A     part_check on other people's published models
    python tools/bench_cadtestbench.py edits   --data DIR --py VENV_PY --out DIR     ten edits of BenchCAD's edit-bench

VENV_PY is the python of a venv with the benchmark installed (github.com/dimitrismallis/CADTestBench, MIT; cadquery 2.8.0, cadquery-ocp 7.9.3.1.1). PHLASMA runs in the calling python, so the two
kernels never mix: they meet only in the STEP file. The dataset (huggingface.co/datasets/dimitrismallis/CADTestBench, MIT) is fetched at tag v1.2 into --data; no prompt, test or model of theirs is
stored in this repo. The jobs are in tools/cadtestbench_jobs.py.

Bridge: PHLASMA writes part.step; model.py is two lines, `import cadquery as cq` and `final_result = cq.importers.importStep("part.step")`. A sample with no STEP gets a model.py that raises, so the
benchmark counts it as invalid and never leaves it out of the average."""
import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import time
import urllib.request

TAG = "v1.2"
URL = "https://huggingface.co/datasets/dimitrismallis/CADTestBench/resolve/" + TAG + "/"
SHA = {"samples/detailed.parquet": "f2c26111249feca73960bf2e3497c3b2305f16d0d6f11a0e8a6d371150122048",
       "cadtests/detailed.parquet": "5c94734d8ac964d7b87676e4acd38ef84c761f970ca560c90d1bb787a35e076d"}
SETS = {"A": (20270101, 40), "B": (20270102, 20)}
BRIDGE = 'import cadquery as cq\nfinal_result = cq.importers.importStep("part.step")\n'
NO_PART = 'raise RuntimeError("PHLASMA made no part for this prompt")\n'
REF_SEED, REF_N = 1, 12


def fetch(data, name):
    f = os.path.join(data, TAG, name)
    if not os.path.exists(f):
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with urllib.request.urlopen(URL + name) as r, open(f + ".part", "wb") as w:
            w.write(r.read())
        os.replace(f + ".part", f)
    with open(f, "rb") as r:
        assert hashlib.sha256(r.read()).hexdigest() == SHA[name], f"{f} is not the {TAG} file"
    return f


def all_ids(data, py):
    """ids through the venv's pyarrow, one column only: nothing else of a row is read"""
    return sorted(_read(data, py, ["sample_id"])["sample_id"])


def _read(data, py, cols):
    code = "import sys,json,pyarrow.parquet as p; print(json.dumps(p.read_table(sys.argv[1], columns=sys.argv[2:]).to_pydict()))"
    return json.loads(subprocess.run([py, "-I", "-c", code, fetch(data, "samples/detailed.parquet"), *cols], capture_output=True, text=True, check=True).stdout)


def split(ids):
    """the two samples and the bridge references, disjoint, fixed by seed"""
    a = random.Random(SETS["A"][0]).sample(ids, SETS["A"][1])
    rest = sorted(set(ids) - set(a))
    b = random.Random(SETS["B"][0]).sample(rest, SETS["B"][1])
    return {"A": sorted(a), "B": sorted(b), "refs": sorted(random.Random(REF_SEED).sample(sorted(set(rest) - set(b)), REF_N))}


def prompts(a):
    t = _read(a.data, a.py, ["sample_id", "prompt"])
    want = split(sorted(t["sample_id"]))[a.set]
    for i, p in zip(t["sample_id"], t["prompt"]):
        if i in want:
            print(f"### {i}\n{p}\n")


# ------------------------------------------------------------------------------------------------ the benchmark's scorer, unmodified
def score(a, root, ids, label):
    """`cadtestbench evaluate` on root/generated_models; returns {id: summary}. Every id must come back."""
    fetch(a.data, "samples/detailed.parquet"), fetch(a.data, "cadtests/detailed.parquet")
    ev = os.path.join(root, "eval_" + label)
    r = subprocess.run([a.py, "-m", "cadtestbench", "evaluate", root, "--partition", "detailed", "--dataset", os.path.join(a.data, TAG), "--eval-root", ev, "--run-label", label,
                        "--sample-ids", *ids], capture_output=True, text=True, cwd=root)
    runs = sorted(os.listdir(ev)) if os.path.isdir(ev) else []
    if r.returncode or not runs:
        raise RuntimeError(f"the scorer did not run: {r.stdout[-800:]}{r.stderr[-800:]}")
    d = os.path.join(ev, runs[-1])
    out = {}
    for i in ids:
        with open(os.path.join(d, "samples", i, "summary.json")) as f:
            out[i] = json.load(f)
    return out, d


def put(root, i, text, step=None):
    d = os.path.join(root, "generated_models", i)
    os.makedirs(d, exist_ok=True)
    if step:
        with open(step, "rb") as f, open(os.path.join(d, "part.step"), "wb") as w:
            w.write(f.read())
    with open(os.path.join(d, "model.py"), "w") as f:
        f.write(text)


def tests_of(s):
    return {c["id"]: c["status"] for c in s["metrics"]["cadtest"]["metadata"]["cadtests"]}


def brief(s):
    m = s["metrics"]["cadtest"]["metadata"]["summary"]
    return {"passed": m["passed"], "total": m["total_cadtests"], "rs": round(m["rs"] / 100, 4), "invalid": bool(m["model_compile_error"])}


def bridge(a):
    """programs outside both samples, scored directly and through a STEP: every single test must give the same answer, on the right part and on a 1.1 x copy that should fail"""
    ids = split(all_ids(a.data, a.py))["refs"]
    rows = []
    for name, tail in (("right", ""), ("scaled", "\nfinal_result = cq.Workplane(obj=final_result.combine().val().scale(1.1))\n")):
        got = {}
        for way in ("direct", "cadquery STEP", "STEP rewritten as feature_tree writes it", "STEP rewritten as build writes it"):
            root = os.path.abspath(os.path.join(a.out, "bridge", name, way.replace(" ", "_")))
            for i in ids:
                with open(os.path.join(a.refs, i, "Python_Code.py")) as f:
                    src = subprocess.run([a.py, "-c", "import sys; from cadtestbench.generation.sources import wrap_cadprompt_code as w; print(w(sys.stdin.read()))"], input=f.read(),
                                         capture_output=True, text=True, check=True).stdout + tail
                if way == "direct":
                    put(root, i, src)
                    continue
                step = os.path.join(root, i + ".step")
                os.makedirs(root, exist_ok=True)
                subprocess.run([a.py, "-c", src + f"\ncq.exporters.export(final_result, {step!r})\n"], capture_output=True, text=True, check=True, cwd=root)
                if way.startswith("STEP"):
                    from build123d import Compound, export_step, import_step
                    shape = import_step(step)
                    if "as build" in way:
                        c = Compound(children=list(shape.solids()))
                        c.label = "part"
                        shape = c
                    export_step(shape, step)
                put(root, i, BRIDGE, step)
            got[way] = {i: tests_of(s) for i, s in score(a, root, ids, "bridge")[0].items()}
        d = got.pop("direct")
        for way, g in got.items():
            n = sum(len(t) for t in d.values())
            diff = [(i, k, d[i][k], g[i][k]) for i in ids for k in d[i] if d[i][k] != g[i][k]]
            rows.append({"part": name, "way": way, "programs": len(ids), "tests": n, "passed_directly": sum(v == "pass" for t in d.values() for v in t.values()), "different_answers": diff})
            print(json.dumps(rows[-1]), flush=True)
    return rows


# ------------------------------------------------------------------------------------------------ PHLASMA, then the scorer
def phlasma(job, out):
    """(status, failed checks or error, STEP path or None) exactly as a user gets them"""
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    r = run_verb("cad", job["verb"], VERBS[job["verb"]], json.loads(json.dumps(job["job"])), out, echo=False)
    return r["status"], r.get("failed_checks") or ([r["error"][:200]] if r.get("error") else []), (r.get("outputs") or {}).get("step")


def run(a):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from cadtestbench_jobs import TABLES
    name = a.jobs or a.set + "1"
    which, make = TABLES[name]
    ids = split(all_ids(a.data, a.py))[which]
    jobs = make()
    if set(jobs) - set(ids):
        raise SystemExit(f"jobs outside set {which}: {sorted(set(jobs) - set(ids))}")
    ids = [i for i in ids if not a.only or i in a.only]
    root, said = os.path.join(a.out, name), {}
    for i in ids:
        j, t = jobs.get(i), time.time()
        if j is None or "missing" in j:
            said[i] = {"phlasma": "not expressible", "why": [(j or {}).get("missing", "no job written")]}
            put(root, i, NO_PART)
            continue
        status, why, step = phlasma(j, os.path.join(root, "phlasma", i))
        said[i] = {"phlasma": status, "why": why, "seconds": round(time.time() - t, 2)}
        put(root, i, BRIDGE if step else NO_PART, step)
    got, where = score(a, root, ids, name)
    rows = [{"id": i, **said[i], **brief(got[i])} for i in ids]
    for r in rows:
        r["pass"] = r["passed"] == r["total"]
        print(json.dumps(r), flush=True)
    n, ok = len(rows), [r for r in rows if r["phlasma"] == "ok"]
    s = {"jobs": name, "dataset": TAG, "N": n, "PR": round(sum(r["pass"] for r in rows) / n, 4), "passed": sum(r["pass"] for r in rows), "RS": round(sum(r["rs"] for r in rows) / n, 4),
         "IR": round(sum(r["invalid"] for r in rows) / n, 4), "phlasma_ok": len(ok), "false_pass (ok, benchmark fails)": sorted(r["id"] for r in ok if not r["pass"]),
         "false_alarm (not ok, benchmark passes)": sorted(r["id"] for r in rows if r["phlasma"] != "ok" and r["pass"]), "scored_in": where}
    print(json.dumps(s, indent=1))
    with open(os.path.join(root, "results.json"), "w") as f:
        json.dump({"summary": s, "rows": rows}, f, indent=1)
    return s


# ------------------------------------------------------------------------------------------------ other people's wrong parts
def _loose(req):
    """the same stated dimensions with every position, axis and order of size left out: a published model may stand anywhere and any way round"""
    out = []
    for q in req:
        q = dict(q)
        if q["type"] == "bbox":
            if "size_mm" not in q:
                continue                          # where the part stands
            q["any_order"] = True
        if q["type"] in ("holes", "bosses"):
            q["count"] = len(q["at"]) if "at" in q else q.get("count")
            q = {k: v for k, v in q.items() if k not in ("at", "axis", "opens", "side")}
        out.append(q)
    return out


def wrong(a):
    """the benchmark publishes no mutated programs, but it does publish what 14 method and model pairs made. Each is run and judged by the unmodified scorer (one line is added to a copy, to save the
    shape), then part_check judges the same shape against the dimensions stated in our job. Only samples where our own part passed count: there the benchmark has confirmed the statement."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from cadtestbench_jobs import TABLES
    from phlasma.core.jobs import BadJob
    from phlasma.cad.part_check import check, read_step
    name = a.jobs or a.set + "1"
    with open(os.path.join(a.out, name, "results.json")) as f:
        good = [r["id"] for r in json.load(f)["rows"] if r["pass"]]
    jobs, rows, per = TABLES[name][1](), [], {}
    ids = split(all_ids(a.data, a.py))[TABLES[name][0]]
    for m in sorted(os.path.relpath(d, a.models) for d, sub, _ in os.walk(a.models) if os.path.basename(d) == "Detailed" and "generated_models" in sub):
        root = os.path.join(a.out, "wrong_" + name, m.replace(os.sep, "_"))
        for i in ids:
            src = os.path.join(a.models, m, "generated_models", i, "model.py")
            if not os.path.exists(src):
                put(root, i, NO_PART)
                continue
            with open(src) as f:
                put(root, i, f.read() + "\ncq.Workplane(obj=cq.Compound.makeCompound(final_result.vals())).val().exportStep('shape.step')\n")
        got, _ = score(a, root, ids, "w")
        b = {i: brief(got[i]) for i in ids}
        per[m] = {"PR": sum(x["passed"] == x["total"] for x in b.values()), "RS": round(sum(x["rs"] for x in b.values()) / len(ids), 4), "invalid": sum(x["invalid"] for x in b.values()), "N": len(ids)}
        for i in good:
            step = os.path.join(root, "generated_models", i, "shape.step")
            if b[i]["invalid"] or not os.path.exists(step):
                continue
            try:
                c = check(read_step(step), _loose(jobs[i]["job"]["requirements"]))["checks"]
                bad = [k for k, v in c.items() if not v["pass"]]
            except BadJob as e:
                bad = [str(e)[:80]]
            rows.append({"method": m, "id": i, "benchmark": b[i]["passed"] == b[i]["total"], "part_check": not bad, "why": bad})
        print(m, per[m], flush=True)
    n = lambda x, y: sum(r["benchmark"] is x and r["part_check"] is y for r in rows)
    s = {"jobs": name, "models": len(rows), "benchmark fails": n(False, True) + n(False, False), "of those part_check rejects": n(False, False), "benchmark passes": n(True, True) + n(True, False),
         "of those part_check accepts": n(True, True), "wrong but accepted": [(r["method"], r["id"]) for r in rows if not r["benchmark"] and r["part_check"]],
         "right but rejected": [(r["method"], r["id"], r["why"]) for r in rows if r["benchmark"] and not r["part_check"]], "methods_on_this_sample": per}
    print(json.dumps({k: v for k, v in s.items() if k != "methods_on_this_sample"}, indent=1))
    with open(os.path.join(a.out, "wrong_" + name, "results.json"), "w") as f:
        json.dump({"summary": s, "rows": rows}, f, indent=1)
    return s


# ------------------------------------------------------------------------------------------------ BenchCAD edit-bench
EDIT_URL = "https://huggingface.co/datasets/BenchCAD/BenchCAD/resolve/5919f578ab09ec283603a082fab07c7639ab56eb/edit-bench/data/edit_bench-00000-of-00001.parquet"
EDIT_SEED, EDIT_N = 20270103, 10


def edits(a):
    """ten of the 748 edits by step_edit, each scored by the exact volume overlap (intersection over union) with the reference STEP, in place. The dataset ships no scorer; IoU is the measure its card
    gives for input against reference, and that "nothing done" IoU is printed beside ours."""
    from build123d import import_step
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cadtestbench_jobs
    f, root = os.path.join(a.data, "benchcad_edit.parquet"), os.path.join(a.out, "edits")
    os.makedirs(root, exist_ok=True)
    if not os.path.exists(f):
        os.makedirs(a.data, exist_ok=True)
        urllib.request.urlretrieve(EDIT_URL, f)
    code = ("import sys,json,random,os,pyarrow.parquet as p; f,o,s,n=sys.argv[1:]; ids=sorted(p.read_table(f,columns=['record_id']).column(0).to_pylist()); S=random.Random(int(s)).sample(ids,int(n)); R={}\n"
            "for r in p.read_table(f,columns=['record_id','iou','orig_step','gt_step'],filters=[('record_id','in',S)]).to_pylist():\n"
            "  R[r['record_id']]=r['iou']; [open(os.path.join(o,r['record_id']+'.'+k+'.step'),'wb').write(r[k+'_step']) for k in ('orig','gt')]\nprint(json.dumps(R))")
    base = json.loads(subprocess.run([a.py, "-I", "-c", code, f, root, str(EDIT_SEED), str(EDIT_N)], capture_output=True, text=True, check=True).stdout)
    table, rows = cadtestbench_jobs.edits(), []
    for i in sorted(base):
        e, row = table[i], {"id": i, "iou_if_nothing_done": round(base[i], 4)}
        if "missing" in e:
            row.update(phlasma="not expressible", why=[e["missing"]], iou=0.0)
        else:
            status, why, step = phlasma({"verb": "step_edit", "job": {"step": os.path.join(root, i + ".orig.step"), "ops": e["ops"]}}, os.path.join(root, i))
            row.update(phlasma=status, why=why, iou=0.0)
            if step:
                x, y = import_step(step), import_step(os.path.join(root, i + ".gt.step"))
                both = x & y
                v = sum(s.volume for s in both.solids()) if both else 0.0
                row.update(iou=round(v / (x.volume + y.volume - v), 6), volume=round(x.volume, 3), reference_volume=round(y.volume, 3))
        rows.append(row)
        print(json.dumps(row), flush=True)
    s = {"N": len(rows), "iou >= 0.999": sum(r["iou"] >= 0.999 for r in rows), "mean_iou": round(sum(r["iou"] for r in rows) / len(rows), 4), "mean_iou_if_nothing_done": round(sum(base.values()) / len(rows), 4),
         "false_pass (ok, iou < 0.999)": [r["id"] for r in rows if r["phlasma"] == "ok" and r["iou"] < 0.999], "false_alarm (not ok, iou >= 0.999)": [r["id"] for r in rows if r["phlasma"] != "ok" and r["iou"] >= 0.999]}
    print(json.dumps(s, indent=1))
    with open(os.path.join(root, "results.json"), "w") as w:
        json.dump({"summary": s, "rows": rows}, w, indent=1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["prompts", "bridge", "run", "wrong", "edits"])
    p.add_argument("--data", required=True)
    p.add_argument("--py", required=True, help="python of the venv with cadtestbench installed")
    p.add_argument("--out", default="cadtestbench_out")
    p.add_argument("--set", default="A", choices=sorted(SETS))
    p.add_argument("--jobs", help="name of the job table in cadtestbench_jobs.py (default: the set's first attempt)")
    p.add_argument("--only", nargs="*")
    p.add_argument("--refs", help="CADPrompt folder of reference programs (github.com/Kamel773/CAD_Code_Generation, no licence file: read it, never copy it)")
    p.add_argument("--models", help="results/paper_baselines of the benchmark clone")
    a = p.parse_args()
    a.data, a.out = os.path.abspath(a.data), os.path.abspath(a.out)
    return {"prompts": prompts, "bridge": bridge, "run": run, "wrong": wrong, "edits": edits}[a.what](a)


if __name__ == "__main__":
    main()
