"""PHLASMA on CADTestBench (Mallis et al., NeurIPS 2026 Evaluations & Datasets): an agent reads the prompt and writes a PHLASMA job, PHLASMA makes the part, the benchmark's own scorer judges it.

    python tools/bench_cadtestbench.py prompts --data DIR --set A              id and prompt only: the sole thing the job writer reads
    python tools/bench_cadtestbench.py bridge  --data DIR --py VENV_PY --refs DIR --out DIR     is the STEP bridge neutral? (programs outside both samples)
    python tools/bench_cadtestbench.py run     --data DIR --py VENV_PY --out DIR --set A [--jobs A1] [--only ID ...]
    python tools/bench_cadtestbench.py wrong   --data DIR --py VENV_PY --out DIR --models CADTESTBENCH/results/paper_baselines --set A     part_check on other people's published models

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


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["prompts", "bridge", "run", "wrong"])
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
    return {"prompts": prompts, "bridge": bridge, "run": run, "wrong": None}[a.what](a)


if __name__ == "__main__":
    main()
