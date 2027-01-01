#!/usr/bin/env python3
"""Drape pattern jobs that were committed to the render-farm queue branch. Runner for the tower's job queue; see
tower/DRAPE_QUEUE.md for the batch format and how to register it. Standard library only.

  drape_queue.py --repo CHECKOUT --batch NAME ...            reads queue/drape/NAME/batch.json
  drape_queue.py --repo CHECKOUT --name NAME --job queue/drape/X/coat.json [--job ...] [--set key=json ...]

Everything a job author controls is data. Files are read as git blobs from HEAD of the checkout, never through the file
system, so links and ".." lead nowhere. Options come from OPTIONS below. phlasma is started without a shell.
Exit code: 0 every drape ran and passed its checks; 3 all ran, some checks failed; 1 something did not run; 2 refused."""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
REPO_PATH = re.compile(r"queue/drape/[A-Za-z0-9_-][A-Za-z0-9_./-]{0,180}\.json")
MAX_JSON = 5 * 1024 * 1024
MAX_RUNS = 32
COLLECT_LIMIT = 5 * 1024 * 1024  # the queue daemon skips larger files

# option -> (low, high) for numbers, int for whole numbers, bool. No option that names a file is here on purpose.
OPTIONS = {
    "h": (0.004, 0.05), "dt": (2e-5, 0.01), "sew_s": (0.05, 20), "pose_s": (0.05, 20), "settle_s": (0, 20),
    "iters": int, "settle_iters": int, "pose_from": (0, 90), "pose_to": (0, 90), "stance_deg": (0, 30),
    "gravity_from": (0, 0.99), "density": (0.05, 5), "thick": (0, 0.02), "mu": (0, 2), "mannequin_res": (0.3, 3),
    "stretch_alpha": (0, 1), "compress_alpha": (0, 1), "bend_alpha": (0, 1), "pair_collide": bool,
    "bend_G": (1e-9, 1), "bend_G_collar": (1e-9, 1), "bend_G_lapel": (1e-9, 1), "bend_keep_cross": bool,
    "bend_seam": bool, "bend_seam_G": (1e-9, 1), "bend_seam_dtheta": (-180, 180), "graph": bool}
INT_RANGE = (1, 256)
# a job's own "sim" block may also carry these; they only matter to renders, which are off here
SIM_IGNORED = {"thickness_mm", "material", "color", "tones", "stitch", "button_color", "views", "samples", "size", "render"}
STATUS = {0: "ok", 2: "bad_job", 3: "check_failed", 4: "error", 5: "not_fully_checked"}  # phlasma's exit codes
RAN = ("ok", "check_failed", "not_fully_checked")  # the drape finished


class Refused(Exception):
    pass


def parse_json(text, what):
    def bad(c):
        raise ValueError(f"{c} is not JSON")
    try:
        return json.loads(text, parse_constant=bad)
    except ValueError as e:
        raise Refused(f"{what}: {e}") from None


def check_option(k, v):
    spec = OPTIONS.get(k)
    if spec is None:
        raise Refused(f"option {k!r} is not on the allow list")
    if spec is bool:
        ok = isinstance(v, bool)
    elif spec is int:
        ok = type(v) is int and INT_RANGE[0] <= v <= INT_RANGE[1]
    else:
        ok = type(v) in (int, float) and spec[0] <= v <= spec[1]
    if not ok:
        rng = "true or false" if spec is bool else "a whole number in %s..%s" % INT_RANGE if spec is int else "a number in %s..%s" % spec
        raise Refused(f"option {k}: {v!r} is not {rng}")
    return v


def options(src, what):
    """{"h": 0.008} or ["h=0.008", ...] -> checked dict"""
    if isinstance(src, list):
        d = {}
        for s in src:
            if not isinstance(s, str) or "=" not in s:
                raise Refused(f"{what}: {s!r} is not key=value")
            k, v = s.split("=", 1)
            d[k] = parse_json(v, f"{what} {k}")
        src = d
    if not isinstance(src, dict):
        raise Refused(f"{what}: must be an object or a list of key=value")
    return {k: check_option(k, v) for k, v in src.items()}


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise Refused(f"git {args[0]}: {r.stderr.strip()[:300]}")
    return r.stdout


def read_repo_json(repo, path, email):
    """A JSON file as committed at HEAD. It must be a plain file under queue/drape/, and (with email) every commit that
    touched it must be by that address, the rule the daemon applies to the queue file itself."""
    if not isinstance(path, str) or not REPO_PATH.fullmatch(path) or any(p in ("", ".", "..") for p in path.split("/")):
        raise Refused(f"bad path {path!r}: want queue/drape/<name>/<file>.json")
    entry = git(repo, "ls-tree", "-l", "HEAD", "--", path).split()
    if len(entry) < 5:
        raise Refused(f"{path}: not committed on the checked-out branch")
    if entry[0] not in ("100644", "100755") or entry[1] != "blob":
        raise Refused(f"{path}: not a plain file")
    if int(entry[3]) > MAX_JSON:
        raise Refused(f"{path}: larger than {MAX_JSON} bytes")
    if email:
        who = set(git(repo, "log", "--format=%ae%n%ce", "HEAD", "--", path).split())
        if who != {email}:
            raise Refused(f"{path}: has a commit not by the allowed address")
    return parse_json(git(repo, "cat-file", "blob", entry[2]), path)


def check_job(job, path):
    if not isinstance(job, dict) or not isinstance(job.get("patterns"), list) or not job["patterns"]:
        raise Refused(f"{path}: not a pattern job (no patterns)")
    sim = job.get("sim") or {}
    if not isinstance(sim, dict):
        raise Refused(f"{path}: sim must be an object")
    for k, v in sim.items():
        if k not in SIM_IGNORED:
            try:
                check_option(k, v)
            except Refused as e:
                raise Refused(f"{path} sim: {e}") from None
    for k in job:
        if k.startswith("_"):
            raise Refused(f"{path}: key {k!r} is reserved")


def plan(a):
    """-> name, body path or None, parallel, [(run name, job dict, options)]. Nothing runs unless all of it is valid."""
    bodies = {}
    for b in a.body:
        k, _, v = b.partition("=")
        bodies[k] = os.path.expanduser(v)
    if a.batch:
        if not NAME.fullmatch(a.batch):
            raise Refused(f"bad batch name {a.batch!r}")
        base = f"queue/drape/{a.batch}/"
        spec = read_repo_json(a.repo, base + "batch.json", a.allowed_email)
        if not isinstance(spec, dict):
            raise Refused("batch.json must be an object")
        extra = set(spec) - {"jobs", "set", "variants", "body", "parallel", "note"}
        if extra:
            raise Refused("batch.json: unknown keys " + ", ".join(sorted(extra)))
        name = a.batch
        jobs = spec.get("jobs")
        if isinstance(jobs, list):
            jobs = [j if isinstance(j, str) and j.startswith("queue/") else f"{base}{j}" for j in jobs]
    else:
        spec, name, jobs = {"set": a.set, "body": a.use_body}, a.name or "", a.job
        if not NAME.fullmatch(name):
            raise Refused("--name is needed with --job (letters, digits, _ and -)")
    if not isinstance(jobs, list) or not jobs:
        raise Refused("no jobs given")
    body = spec.get("body")
    if body is not None and (not isinstance(body, str) or body not in bodies):
        raise Refused(f"body {body!r} is not one of {sorted(bodies)}")
    if body is not None and not os.path.isfile(bodies[body]):
        raise Refused(f"body {body!r}: {bodies[body]} does not exist on this machine")
    par = spec.get("parallel", a.max_parallel)
    if type(par) is not int or par < 1:
        raise Refused("parallel must be a whole number, 1 or more")
    common = options(spec.get("set") or {}, "set")
    variants = spec.get("variants") or {"": {}}
    if not isinstance(variants, dict):
        raise Refused("variants must be an object of name -> options")
    runs = []
    for path in jobs:
        job = read_repo_json(a.repo, path, a.allowed_email)
        check_job(job, path)
        stem = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.basename(path)[:-5])
        for v, o in variants.items():
            if v and not NAME.fullmatch(v):
                raise Refused(f"bad variant name {v!r}")
            runs.append((stem + (f"__{v}" if v else ""), job, {**common, **options(o, f"variant {v}")}))
    names = [r[0] for r in runs]
    if len(set(names)) != len(names):
        raise Refused("two runs have the same name: " + ", ".join(sorted({n for n in names if names.count(n) > 1})))
    if len(runs) > MAX_RUNS:
        raise Refused(f"{len(runs)} runs, the limit is {MAX_RUNS}")
    return name, bodies.get(body), min(par, a.max_parallel), runs


def gpu_mb():
    """(free, used) MB on GPU 0"""
    r = subprocess.run(["nvidia-smi", "-i", "0", "--query-gpu=memory.free,memory.used", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise RuntimeError("nvidia-smi: " + (r.stderr or r.stdout).strip()[:200])
    free, used = r.stdout.strip().splitlines()[0].split(",")
    return int(free), int(used)


PROBE = ("import json,inspect,warp as wp; wp.config.quiet=True; wp.init(); from phlasma.garment.sim_xpbd import Cloth;"
         "print(json.dumps(dict(warp=wp.__version__, cuda=wp.is_cuda_available(),"
         "graph_capture='graph' in inspect.signature(Cloth.__init__).parameters)))")


def probe(a, env):
    """What the drapes are about to run on, so a result can be traced to the code that made it."""
    r = subprocess.run([a.python, "-c", PROBE], env=env, cwd=a.phlasma, capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError("phlasma does not import: " + r.stderr.strip()[-600:])
    info = json.loads(r.stdout.strip().splitlines()[-1])
    g = subprocess.run(["git", "-C", a.phlasma, "describe", "--always", "--dirty", "--abbrev=40", "--exclude=*"],
                       capture_output=True, text=True)
    info["phlasma_commit"] = g.stdout.strip() if g.returncode == 0 else None
    if a.device == "cuda" and not info["cuda"]:
        raise RuntimeError("Warp finds no CUDA device")
    return info


def iterations(o):
    """(steps, constraint iterations) of a finished run, from drape()'s own defaults and the options used"""
    d = {"dt": 1 / 480, "iters": 4, "sew_s": 2.0, "pose_s": 0.8, "settle_s": 0.6, **o}
    sew, pose, settle = (int(d[k] / d["dt"]) for k in ("sew_s", "pose_s", "settle_s"))
    return sew + pose + settle, (sew + pose) * d["iters"] + settle * d.get("settle_iters", 3 * d["iters"])


class Run:
    def __init__(self, name, job, opts, work, keep):
        self.name, self.job, self.opts = name, job, opts
        self.work, self.keep = os.path.join(work, name), os.path.join(keep, name)
        self.p = self.lf = None
        self.rec = {"status": "not_run", "options": opts}

    def start(self, a, body, env):
        os.makedirs(self.work)
        os.makedirs(self.keep)
        job = os.path.join(self.work, "job.json")
        with open(job, "w") as f:
            json.dump(self.job, f)
        sets = {**self.opts, "render": False, **({"body": body} if body else {})}
        cmd = [a.python, "-m", "phlasma", "garment", "drape", job, "--out", self.work, "--device", a.device, "--json"]
        for k, v in sets.items():
            cmd += ["--set", f"{k}={json.dumps(v)}"]
        self.lf = open(os.path.join(self.work, "drape.log"), "w")
        self.t0 = time.time()
        # same process group as this script, so the daemon's timeout reaches the drapes too
        self.p = subprocess.Popen(cmd, env=env, cwd=a.phlasma, stdin=subprocess.DEVNULL, stdout=self.lf, stderr=subprocess.STDOUT)
        self.rec["status"] = "running"
        say("start", self.name, json.dumps(self.opts))

    def simulating(self):
        """past set-up: kernels compiled, arrays on the GPU, so nvidia-smi now shows what this run takes"""
        try:
            with open(os.path.join(self.work, "log.jsonl")) as f:
                return '"ev": "sew"' in f.read()
        except OSError:
            return False

    def finish(self, why=None):
        if self.p.poll() is None:
            self.p.kill()
        rc = self.p.wait()
        self.lf.close()
        rec = self.rec
        rec.update(rc=rc, wall_s=round(time.time() - self.t0, 1))
        try:
            with open(os.path.join(self.work, "run.json")) as f:
                run = json.load(f)
        except (OSError, ValueError):
            run = {}
        rec["status"] = why or (STATUS.get(rc, "crashed") if run else "crashed")
        for k in ("checks", "failed_checks", "metrics", "error"):
            if k in run:
                rec[k] = run[k]
        if rec["status"] in RAN:
            sim = {k: v for k, v in (self.job.get("sim") or {}).items() if k in OPTIONS}
            steps, its = iterations({**sim, **self.opts})
            s = ((run.get("metrics") or {}).get("seconds") or {}).get("simulate")
            rec.update(steps=steps, iterations=its, ms_per_iteration=round(1000 * s / its, 4) if s and its else None)
            if not os.path.isfile(os.path.join(self.work, "garment_state.npz")):
                rec.update(status="error", error="the drape finished but wrote no garment_state.npz")
        if rec["status"] not in RAN:
            with open(os.path.join(self.work, "drape.log"), errors="replace") as f:
                rec["log_tail"] = f.read()[-3000:]
        for f in ("garment_state.npz", "run.json", "log.jsonl", "drape.log"):
            src = os.path.join(self.work, f)
            if os.path.isfile(src):
                shutil.copy2(src, self.keep)
                if os.path.getsize(src) > COLLECT_LIMIT:
                    rec.setdefault("too_big_to_collect", []).append(f)
        say(rec["status"].upper(), self.name, json.dumps({k: rec[k] for k in ("wall_s", "ms_per_iteration", "checks", "error")
                                                          if rec.get(k) is not None}))
        if "log_tail" in rec:
            say(rec["log_tail"])


def say(*a):
    print(*a, flush=True)


def execute(a, body, parallel, runs, summary, write, env):
    waiting, live, newest, t_wait = list(runs), [], None, None
    try:
        while waiting or live:
            for r in list(live):
                late = time.time() - r.t0 > a.run_timeout
                if r.p.poll() is not None or late:
                    live.remove(r)
                    r.finish("timeout" if late and r.p.poll() is None else None)
                    write()
            # one at a time through set-up: shared caches are written once, and the memory reading is real
            if waiting and len(live) < parallel and (newest not in live or newest.simulating()):
                free, used = gpu_mb() if a.device == "cuda" else (None, None)
                if newest in live and used is not None and "gpu_used_mb" not in newest.rec:
                    newest.rec["gpu_used_mb"] = used  # whole card, all processes
                if free is None or free >= a.need_mb:
                    newest, t_wait = waiting.pop(0), None
                    newest.start(a, body, env)
                    live.append(newest)
                    write()
                elif not live:
                    t_wait = t_wait or time.time()
                    if time.time() - t_wait > a.gpu_wait:
                        raise RuntimeError(f"only {free} MB of GPU memory free for {a.gpu_wait} s, {a.need_mb} MB wanted per drape")
            time.sleep(0.5)
    finally:  # also on SIGTERM from the daemon's timeout
        for r in live:
            r.finish("stopped")
        write()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--repo", required=True, help="checkout of the queue branch")
    ap.add_argument("--batch", help="folder under queue/drape/ that holds batch.json")
    ap.add_argument("--name", help="result name when --job is used")
    ap.add_argument("--job", action="append", default=[], help="queue/drape/.../x.json in the checkout; repeatable")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=JSON")
    ap.add_argument("--use-body", help="one of the --body names, with --job")
    # the rest is for whoever registers the runner, not for job authors
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--phlasma", required=True, help="phlasma-studio checkout to run")
    ap.add_argument("--python", required=True, help="Python with warp, scipy, trimesh")
    ap.add_argument("--body", action="append", default=[], metavar="NAME=PATH.npz")
    ap.add_argument("--allowed-email", help="refuse files with a commit by anyone else")
    ap.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    ap.add_argument("--max-parallel", type=int, default=3)
    ap.add_argument("--need-mb", type=int, default=3000, help="free GPU memory wanted before a drape starts")
    ap.add_argument("--gpu-wait", type=int, default=600)
    ap.add_argument("--run-timeout", type=int, default=3600)
    a = ap.parse_args(argv)
    for k in ("repo", "out_root", "phlasma", "python"):
        setattr(a, k, os.path.abspath(os.path.expanduser(getattr(a, k))))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        if bool(a.batch) == bool(a.job):
            raise Refused("give either --batch or --job")
        name, body, parallel, todo = plan(a)
    except Refused as e:
        say("REFUSED", e)
        return 2
    keep, work = os.path.join(a.out_root, name), os.path.join(a.out_root + "_work", name)
    for d in (keep, work):  # results of an earlier batch of this name must not pass for new ones
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    runs = [Run(n, j, o, work, keep) for n, j, o in todo]
    summary = {"name": name, "queue_commit": git(a.repo, "rev-parse", "HEAD").strip(), "device": a.device, "body": body,
               "parallel": parallel, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    t0 = time.time()

    def write():
        summary.update(seconds=round(time.time() - t0, 1), runs={r.name: r.rec for r in runs})
        with open(os.path.join(keep, "summary.json"), "w") as f:
            json.dump(summary, f, indent=1)

    env = dict(os.environ, PYTHONPATH=a.phlasma, PYTHONUNBUFFERED="1")  # unbuffered: a drape that dies hard keeps its last words in drape.log
    try:
        summary.update(probe(a, env))
        say("running", len(runs), "drapes, up to", parallel, "at a time;", json.dumps({k: summary[k] for k in ("phlasma_commit", "warp", "graph_capture")}))
        execute(a, body, parallel, runs, summary, write, env)
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        summary["error"] = str(e)
        say("ERROR", e)
    write()
    st = [r.rec["status"] for r in runs]
    say("DONE", name, ", ".join(f"{s}: {st.count(s)}" for s in sorted(set(st))), f"in {summary['seconds']} s")
    return 1 if "error" in summary or set(st) - set(RAN) else 3 if "check_failed" in st else 5 if "not_fully_checked" in st else 0


if __name__ == "__main__":
    sys.exit(main())
