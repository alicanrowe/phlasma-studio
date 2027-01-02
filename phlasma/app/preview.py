"""The shape a change of inputs would give, before the run that checks it: geometry only, no search and no checks.

The sizes the solver chose in the base run (arm width, wire, bearing, tooth size, wall) are held, unless the new job pins them or a table gives them directly
(the screw for a force, the key for a shaft). So a preview can show a part that the full run will then make thicker, or refuse: it is a sketch of the
change, and carries no results.

One helper process keeps the CAD kernel loaded and builds one preview at a time. Requests for the same run that were overtaken while they waited are
answered `superseded` and never built."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

from .runs import _read


# ---- new sizes from a base run's numbers: (job, summary, manifest, design) -> (summary, manifest, design, params)
def _clamp(job, s, man, design):
    from ..cad import clamp as C
    screw = C.screw_for(job)
    new, _, _, _, _ = C.build_jobs(job, screw)
    size = {}
    for k in ("a", "t"):
        lo, hi = job.get(k + "_mm") or (0, 1)
        size[k] = lo if lo == hi else s["rounded"][k]
    return {"screw": screw, "rounded": size, "corner_radius_mm": C.ROUND * size["a"]}, man, new, size


def _stage(job, s, man, design):
    from ..cad import stage as S
    plates, holes = S.undrilled({**job, "_base_thickness_mm": design["params"]["bt"], "_yt_mm": design["params"]["yt"], "_xt_mm": design["params"]["xt"]}, s["rail_blocks"], {a: s["chosen"][a]["motor"] for a in "xy"})
    return {**s, "drill": holes}, man, plates, None


def _spring(job, s, man, design):
    from ..cad import spring as SP
    G = float(job["g_gpa"]) if "g_gpa" in job else 0.5 * sum(SP.G_BAND)
    b = SP.design(float(job["force_n"]), float(job["deflection_mm"]), s["wire_mm"], s["index"], G * 1000.0, float(job.get("clash", 0.15)), aim=True)
    return {**s, "mean_diameter_mm": b["D"], "active_coils": b["Na"], "total_coils": b["Nt"], "rate_n_per_mm": b["k"], "free_length_mm": b["L0"], "solid_length_mm": b["Ls"], "force_at_solid_n": b["Fs"]}, man, None, None


def _shaft_bearing(job, s, man, design):
    from ..cad.shaft_bearing import BEARINGS, housing_size
    if float(job.get("min_bore_mm", 10)) > s["shaft_diameter_mm"]:
        name = next(k for k, b in BEARINGS.items() if b["d"] >= float(job["min_bore_mm"]))
        s = {**s, "bearing": name, "bearing_data": BEARINGS[name], "shaft_diameter_mm": float(BEARINGS[name]["d"])}
    s = {**s, "housing": housing_size(s["bearing_data"], float(job["span_mm"]), max(s["shaft_diameter_mm"], s.get("body_diameter_mm") or 0))}
    return s, man, None, None


def _screw_jack(job, s, man, design):
    return s, man, None, None


def _spur_gear(job, s, man, design):
    m, n1 = s["module_mm"], s["pinion_teeth"]
    n2 = round(float(job["ratio"]) * n1)
    from ..cad.spur_gear import wheels
    T = float(job["torque_nm"]) if job.get("torque_nm") else 9549.3 * float(job["power_kw"]) / float(job["pinion_rpm"])
    return {**s, "wheels": wheels(job, m, n1, n2, s["face_width_mm"], T), "gear_teeth": n2, "pitch_diameters_mm": [m * n1, m * n2], "centre_distance_mm": m * (n1 + n2) / 2, "ratio": n2 / n1}, man, None, None


def _pressure_vessel(job, s, man, design):
    was, least = float(s["requirements"].get("min_wall_mm", 2.0)), float(job.get("min_wall_mm", 2.0))
    t = least if s["wall_mm"] == was else max(least, s["wall_mm"])          # a wall set by the floor follows it; one set by the pressure does not
    ro = float(job["inner_diameter_mm"]) / 2 + t
    from ..cad import pressure_vessel as PV
    d, hole = float(job.get("bolt_d_mm", 6.0)), s["bolt_hole_mm"]
    rb = PV.bolt_circle(ro - t, ro, d, hole)
    return {**s, "wall_mm": t, "outer_radius_mm": ro, "bolt_circle_radius_mm": rb, "cap_radius_mm": rb + 1.5 * d, "seal": PV.gland(ro - t, rb - hole / 2)}, man, None, None


def _shaft_key(job, s, man, design):
    from ..cad import shaft_key as K
    b, h = K.key_for(float(job["shaft_diameter_mm"]))
    L = next((x for x in K.LENGTHS if x >= max(float(job.get("min_key_length_mm", 0)), s["key_length_mm"])), s["key_length_mm"])
    return {**s, "key_width_mm": b, "key_height_mm": h, "key_length_mm": L}, man, None, None


RESIZE = {"clamp": _clamp, "stage": _stage, "spring": _spring, "shaft_bearing": _shaft_bearing, "screw_jack": _screw_jack, "spur_gear": _spur_gear, "pressure_vessel": _pressure_vessel, "shaft_key": _shaft_key}


def build(root, verb, job):
    """-> {"parts", "joints", "dims"} with meshes in <root>/preview/<n>/, or {"unsupported": true, "why"}"""
    from ..core.jobs import BadJob
    from . import anchors, assembly, nearest, view
    if verb == "make":
        from . import make_view
        try:
            got = make_view.sketch(root, job, f"preview/{time.time_ns() // 1000}")
        except Exception:  # noqa: BLE001 - as below
            got = {"unsupported": True, "why": "These sizes don't make a shape."}
        _sweep(root)
        return got
    out = nearest.folder(root)
    s = _read(os.path.join(out, verb + ".json"))
    if verb not in RESIZE or not s:
        return {"unsupported": True, "why": "This run has no part to start from."}
    a = _read(os.path.join(root, "app.json"), {})
    job = {**a.get("job", {}), **job}
    names = os.listdir(out)
    man, design = ({} for _ in range(2))
    for f in names:
        if f.endswith(".verify.json"):
            man = _read(os.path.join(out, f), {})
        elif f.endswith(".design.json"):
            design = _read(os.path.join(out, f), {})
    try:
        s, man, design, params = RESIZE[verb](job, s, man, design)
        if design:
            specs, joints, sizes = assembly.from_design(design, params, None, verb, job, s)
        else:
            (specs, joints), sizes = assembly.PLACED[verb](job, s, man, assembly.Files()), {}
        sub = f"preview/{time.time_ns() // 1000}"
        parts, joints = view.write_parts(specs, joints, root, sub)
        dims, _ = anchors.describe(verb, job, s, sizes, parts)
    except BadJob as e:
        return {"unsupported": True, "why": view.plain(str(e), verb)}
    except Exception:  # noqa: BLE001 - sizes that don't make a shape have no preview; the run itself says why
        return {"unsupported": True, "why": "These sizes don't make a shape."}
    _sweep(root)
    return {"parts": parts, "joints": joints, "dims": dims}


def _sweep(root):
    """keep the last three: the window may still be loading the one before"""
    top = os.path.join(root, "preview")
    for old in sorted(os.listdir(top))[:-3] if os.path.isdir(top) else []:
        shutil.rmtree(os.path.join(top, old), ignore_errors=True)


class Previewer:
    """the server's side: one helper process, one preview at a time, the newest request for a run wins"""

    def __init__(self, timeout=20.0):
        self.turn, self.note = threading.Lock(), threading.Lock()
        self.latest, self.n, self.proc, self.timeout = {}, 0, None, timeout

    def warm(self):
        """start the helper now, so the first drag doesn't wait for the CAD kernel"""
        with self.note:
            if self.proc is None or self.proc.poll() is not None:
                top = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                env = {**os.environ, "PYTHONPATH": os.pathsep.join(x for x in (top, os.environ.get("PYTHONPATH")) if x)}
                cmd = [sys.executable, "app-preview"] if getattr(sys, "frozen", False) else [sys.executable, "-m", "phlasma.app.preview"]
                self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
            return self.proc

    def ask(self, root, verb, job):
        with self.note:
            self.n += 1
            mine = self.latest[root] = self.n
        with self.turn:
            if self.latest[root] != mine:
                return {"superseded": True}
            p = self.warm()
            late = threading.Timer(self.timeout, p.kill)          # a build that hangs is ended; the next request starts a new helper
            late.start()
            try:
                p.stdin.write(json.dumps({"root": root, "verb": verb, "job": job}) + "\n")
                p.stdin.flush()
                line = p.stdout.readline()
                return json.loads(line) if line else {"unsupported": True, "why": "The preview took too long."}
            except (OSError, ValueError):
                return {"unsupported": True, "why": "The preview stopped."}
            finally:
                late.cancel()

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def main():
    say = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)                                                   # a library that prints must not end up in the answers
    for m in ("numpy", "trimesh", "build123d", "manifold3d", "phlasma.cad.design", "phlasma.cad.features", "phlasma.cad.clamp", "phlasma.app.view"):
        try:
            __import__(m)
        except Exception:  # noqa: BLE001 - what is missing shows up as a preview that isn't there
            continue
    try:
        from build123d import Box, Cylinder
        (Box(20, 20, 4) - Cylinder(3, 10)).tessellate(0.1, 0.3)      # the kernel's first boolean and mesh are slow; do them before anyone waits
    except Exception:  # noqa: BLE001
        pass
    for line in sys.stdin:
        try:
            r = json.loads(line)
            a = build(r["root"], r["verb"], r["job"])
        except Exception:  # noqa: BLE001
            a = {"unsupported": True, "why": "The preview stopped."}
        say.write(json.dumps(a, default=float) + "\n")
        say.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
