"""One run in its own process: read a run root from stdin, run the verb exactly as the CLI does, then write the view the window draws."""
import os
import sys


def main():
    for m in ("numpy", "scipy.optimize", "trimesh", "build123d", "phlasma.cad.verbs"):  # warm: the slow imports happen before the job arrives
        try:
            __import__(m)
        except Exception:  # noqa: BLE001 - an extra that is not installed is reported by the verb itself
            continue
    root = sys.stdin.readline().strip()
    if not root:
        return 0
    if root.startswith("fixes "):      # the same warm process can look for changes that cure a failed run
        from . import fixes
        return fixes.search(root[6:])
    from ..core.cli import verbs
    from ..core.jobs import run_verb
    from ..core.log import RunLog
    from . import runs, sims, view
    a = runs._read(os.path.join(root, "app.json"))
    job = {**a["job"], "_dir": a.get("job_dir") or root}
    if a["module"] == "garment" and a.get("parent") and runs.root_of(a["parent"]):
        job["_parent"] = os.path.join(runs.root_of(a["parent"]), "out")  # an edited garment starts from the one it was edited from
    V = verbs(a["module"])
    run = run_verb(a["module"], a["verb"], V[a["verb"]], job, os.path.join(root, "out"), echo=False, **(a.get("opts") or {}))
    log = RunLog(os.path.join(root, "out", "log.jsonl"), echo=False)
    log("drawing")
    log.close()
    view.write(root, simulate=True)
    runs.set_state(root, state="done", run_status=run["status"])      # the verdict is out; the stress simulations follow and land one by one
    sims.stress(root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
