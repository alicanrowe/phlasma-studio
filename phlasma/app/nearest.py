"""The part behind a refusal. The clamp generator refuses when no frame it may pick passes, and leaves behind its design, its manifest and the search that came
nearest. Someone who holds a frame at 14 mm still needs to see that frame, where it gives way and by how much, so this runs the generator's own verifier on that
nearest design, in <run>/nearest/, never in the generator's own folder.

It is a record of a part that fails: no STEP, no drawing and no cutting file are written, and the view says so. Any other refusal stays a refusal, because the
other generators refuse before there is a design to look at."""
import json
import os
import shutil

from .runs import _read, _write

REFUSED = {"clamp": "no frame with arm a"}      # the words of the one refusal that leaves a whole design behind


def folder(root):
    """where a run's design and record are: its out folder, or the nearest design's when the generator refused"""
    near = os.path.join(root, "nearest")
    return near if os.path.exists(os.path.join(near, "done")) else os.path.join(root, "out")


def make(root, verb, job, run):
    """verify the design nearest to passing -> True when <root>/nearest holds it (made now or before), False when there is nothing to show"""
    if run.get("status") != "bad_job" or REFUSED.get(verb, "\0") not in str(run.get("error")):
        return False
    near, out = os.path.join(root, "nearest"), os.path.join(root, "out")
    if os.path.exists(os.path.join(near, "done")):
        return True
    shutil.rmtree(near, ignore_errors=True)
    try:
        ok = _clamp({k: v for k, v in job.items() if v is not None and not k.startswith("_")}, out, near)
    except Exception:  # noqa: BLE001 - a frame that can't even be built: the refusal stands as it is
        ok = False
    if ok:
        open(os.path.join(near, "done"), "w").close()
    else:
        shutil.rmtree(near, ignore_errors=True)
    return ok


def _clamp(job, out, near):
    from ..cad import clamp as C, design as DS, verify as VF
    from ..cad.materials import MATERIALS
    found = _read(os.path.join(out, "search", "optimize_free.json"))
    screw = C.pick_screw(float(job["force_n"]), float(job["hand_torque_nm"]), fatigue_force_n=float(job["force_n"]))
    design, man, study, _, _ = C.build_jobs(job, screw)
    size = {k: min(C._round_up(found["optimum"][k]), study["free"][k][1]) for k in ("a", "t")}          # to the half millimetre, as the generator does, and never past what was held
    man["params"] = size
    os.makedirs(near, exist_ok=True)
    _write(os.path.join(near, man["design"]), design)
    _write(os.path.join(near, study["manifest"]), man)
    ver = VF.verify({**man, "_dir": near}, os.path.join(near, "verify"), lambda *a, **k: None)
    if ver["checks"]["no_requirement_failed"]["pass"]:          # refused, and yet nothing fails: nothing honest to show
        return False
    frame = DS.build_design(design, size)[1]["frame"]["solid"]
    _write(os.path.join(near, "clamp.json"), json.loads(json.dumps({"requirements": job, "screw": screw, "rounded": size, "trim": C.trim(screw["d"], float(job["hand_torque_nm"])), "frame_mass_kg": round(frame.volume * 1e-9 * MATERIALS[design["parts"]["frame"]["material"]]["rho"], 4), "verified": False}, default=float)))
    return True


def say(job, size):
    """the one sentence that goes with such a part"""
    from .words import HELD, exact, held_sizes, joined
    held = held_sizes(job)
    if len(held) == len(HELD):
        return "This is the frame at the sizes you fixed. It fails, so there is nothing to cut."
    w = f"{exact(size['a'])} mm wide in {exact(size['t'])} mm plate"
    if held:
        return f"With the {joined([h['label'].lower() for h in held])} fixed, no frame passes. This is the nearest one, {w}. It fails, so there is nothing to cut."
    return f"No frame passes at these numbers. This is the nearest one, {w}. It fails, so there is nothing to cut."
