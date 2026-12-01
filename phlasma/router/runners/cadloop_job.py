"""Organon runner for the tower CAD loop (the kit at C:\\phlasma-cadloop\\cad-loop, cadloop.py).

Runs the loop once, with --exit-when-done, on a page port of its own, and speaks the exec-runner protocol on stdout:
  ORGANON progress <0..1> <text>      ORGANON artifact <path>
Progress is finished parts / (parts x rounds). When the loop ends it registers summary.json plus, for every part that
passed, the model code, STEP file and preview of the passing attempt. Standard library only (the kit's children use the
kit's own venv). Cancelling the hub task kills this process tree, which ends the loop and its child.

  python cadloop_job.py --kit DIR --out DIR [--only a,b] [--rounds 1] [--tasks tasks.json]
"""
import argparse, json, os, socket, subprocess, sys, time
from pathlib import Path


def say(*a):
    print(*a, flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def read_results(out):
    p = Path(out) / "results.jsonl"
    if not p.exists():
        return []
    rows = []
    for line in p.read_text("utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def passing_attempt_dir(out, rec):
    """The attempt folder that passed for this result record: the latest a<N> with result.json pass true."""
    base = Path(out) / f"r{rec['round']:02d}" / rec["task"]
    for d in sorted(base.glob("a*"), reverse=True):
        try:
            if json.loads((d / "result.json").read_text("utf-8")).get("pass"):
                return d
        except (OSError, ValueError):
            continue
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--kit", required=True)
    ap.add_argument("--out", default=os.environ.get("ORGANON_OUT"))
    ap.add_argument("--only", default="")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--tasks", default="tasks.json")
    ap.add_argument("--max-artifacts", type=int, default=40)
    a = ap.parse_args(argv)
    kit = Path(a.kit)
    run = os.environ.get("ORGANON_RUN", "run")
    out = Path(a.out) / run
    out.mkdir(parents=True, exist_ok=True)
    tasks = json.loads((kit / a.tasks).read_text("utf-8"))
    ids = [t["id"] for t in tasks if not a.only or t["id"] in a.only.split(",")]
    if not ids:
        say(f"no parts match --only {a.only!r}")
        return 2
    total = len(ids) * a.rounds
    cmd = [sys.executable, str(kit / "cadloop.py"), "--out", str(out), "--rounds", str(a.rounds), "--tasks", a.tasks,
           "--only", ",".join(ids), "--port", str(free_port()), "--exit-when-done"]
    say(f"cad loop: {len(ids)} parts x {a.rounds} round(s), run {run}")
    p = subprocess.Popen(cmd, cwd=str(kit), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    import threading
    tail = []
    threading.Thread(target=lambda: [tail.append(l.rstrip()) for l in p.stdout], daemon=True).start()
    last = -1
    while p.poll() is None:
        done = len(read_results(out))
        if done != last or tail:
            note = tail[-1][:200] if tail else "starting"
            say(f"ORGANON progress {min(0.99, done / total):.3f} {done}/{total} parts done. {note}")
            last = done
        time.sleep(3)
    rc = p.wait()
    time.sleep(0.5)
    rows = read_results(out)
    passed = [r for r in rows if r["pass"]]
    summary = {"run": run, "parts": ids, "rounds": a.rounds, "passed": len(passed), "rejected": len(rows) - len(passed),
               "finished": len(rows), "planned": total, "kit_exit": rc, "results": rows, "log_tail": tail[-15:]}
    (out / "summary.json").write_text(json.dumps(summary, indent=1), "utf-8")
    say(f"ORGANON artifact {out / 'summary.json'}")
    n = 1
    for r in passed:
        d = passing_attempt_dir(out, r)
        for name in ("model.py", "part.step", "preview.svg", "result.json"):
            if d and (d / name).exists() and n < a.max_artifacts:
                say(f"ORGANON artifact {d / name}")
                n += 1
    say(f"ORGANON progress 1.0 {len(passed)} passed, {len(rows) - len(passed)} rejected of {total} planned")
    if rc != 0:
        say(f"the cad loop exited with {rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
