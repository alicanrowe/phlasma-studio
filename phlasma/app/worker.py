"""One run in its own process: read a run root from stdin, run the verb exactly as the CLI does, then write the view the window draws.

`app-worker ROOT...` only writes the views of runs that are already done (an agent's or the CLI's)."""
import os
import signal
import sys
import threading


def _quit_with_parent():
    """the server keeps our stdin open; it closes when the server is gone, and then nobody wants this run"""
    while os.read(0, 4096):
        pass
    if os.name == "posix" and os.getpgrp() == os.getpid():
        os.killpg(os.getpid(), signal.SIGKILL)  # with whatever the verb started
    os._exit(1)


def finish(root):
    """write view.json. A view that can't be made must not hide the result: the run keeps its own status"""
    from ..core.log import RunLog
    from . import runs, sims, view
    run = runs._obj(os.path.join(root, "out", "run.json"))
    try:
        log = RunLog(os.path.join(root, "out", "log.jsonl"), echo=False)
        log("drawing")
        log.close()
        view.write(root, simulate=True)
        runs.set_state(root, state="done", run_status=run.get("status"))      # the verdict is out; the stress simulations follow and land one by one
    except Exception as e:  # noqa: BLE001
        runs.set_state(root, state=runs.FINISHED.get(run.get("status"), "error"), run_status=run.get("status"), view_error=repr(e))
        return
    sims.stress(root)


def paper(a):
    """inches with millimetres in brackets on the drawings of somebody who asked in inches or feet (cad/sheet.py UNITS)"""
    from . import units
    got = units.of_run(a)
    inch = isinstance(got, units.Units) and got.common("mm") in ("in", "ft")
    os.environ["PHLASMA_DRAWING_UNITS"] = "in" if inch else "mm"


def work(root):
    from ..core.cli import verbs
    from ..core.jobs import run_verb
    from . import runs
    a = runs._obj(os.path.join(root, "app.json"))
    if not os.path.exists(os.path.join(root, "out", "run.json")):
        job = {**a["job"], "_dir": a.get("job_dir") or root}
        if a["module"] == "garment" and a.get("parent") and runs.root_of(a["parent"]):
            job["_parent"] = os.path.join(runs.root_of(a["parent"]), "out")  # an edited garment starts from the one it was edited from
        if a["module"] == "garment" and a["verb"] in ("vest", "skirt"):
            from . import garment_view
            from .words import length_unit
            garment_view.cloth(root, a["job"])
            job["_unit"] = length_unit(a["verb"], a.get("request"))          # the words on the pattern and the lists are in what the person measures in
        os.environ["PHLASMA_DRAWING"] = runs.drawing(os.path.basename(root))          # cad/sheet.py SERIES: the number on its sheets
        paper(a)
        fn = verbs(a["module"])[a["verb"]]
        if a["verb"] == "make":
            from . import make_view
            job, a["opts"], bad = make_view.ready(root, a)
            if bad:          # numbers that can't be put together are refused in the same way as any other
                def fn(*_, **__):
                    raise bad
        run_verb(a["module"], a["verb"], fn, job, os.path.join(root, "out"), echo=False, **(a.get("opts") or {}))
    finish(root)


def main(argv=()):
    from . import runs
    for root in argv:
        runs.hold(root)
    for root in argv:
        finish(root)
        runs.release(root)
    if argv:
        return 0
    for m in ("numpy", "scipy.optimize", "trimesh", "build123d", "phlasma.cad.verbs"):  # warm: the slow imports happen before the job arrives
        try:
            __import__(m)
        except Exception:  # noqa: BLE001 - an extra that is not installed is reported by the verb itself
            continue
    root = sys.stdin.readline().strip()
    if not root:
        return 0
    threading.Thread(target=_quit_with_parent, daemon=True).start()
    if root.startswith("fixes "):      # the same warm process can look for changes that cure a failed run
        from . import fixes
        return fixes.search(root[6:])
    if root.startswith("howto "):      # or work out how a finished part is made
        from . import howto
        return howto.work(root[6:])
    runs.hold(root)
    work(root)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
