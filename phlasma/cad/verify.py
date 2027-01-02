"""`phlasma verify machine.verify.json`: every check PHLASMA has for a whole machine, in one run, ending in one sealed evidence record.

Stages (each optional; each writes its own JSON and is timed in verify_timing.json):
  clash        exact interference over every joint's sweep, limits, fits, walls, function (Mech.check); "open" lists checks that stay open by design
  mates        3D constraint model: measured mobility and pose agreement over every joint's range
  statics      holding torque or force each driven joint must supply (virtual work) against its rating
  drives       every driven joint's motor against the vendor's pull-out chart at the commanded speed, with inertia, load and friction (drives.py)
  tolerance    a dimension chain with datums (gdt.py) or a sketch/design stack-up (tolerance.py) against its limit
  electrical   the electronics checks (phlasma.elec) on a netlist
  modal        list of solid_modal specs: natural frequencies of a solid part against the frequencies that excite it (solid_modal.py)
  buckling     list of solid_buckling specs: linear buckling load factor of a solid part (solid_buckling.py)
  contact      list of solid_contact specs: contact between solid parts (solid_contact.py)
  plastic      list of solid_plastic specs: collapse load, plastic strain and permanent set of a solid part (solid_plastic.py)
  bolted_fe    list of solid_bolted specs: bolted joints with preload between solid parts (solid_bolted_fe.py)
Manifest keys: name, revision, signer, model (+ set) for the mechanism, "loads" (shared by statics and drives), then the stages above.
The last five take the solid_fea vocabulary (geometry, maxh_mm, material | E_mpa + nu, fixes, loads), need no "model", and use Netgen (pip install -e .[cad,fea]), imported only
when the stage is there. Every row a check returns is an evidence row. No rows, a value or limit that is not a finite number, a row or check that reports a fail, or a solver that raises
is a FAILED row; bad input, an empty list or a missing package stops the run without a record. Each of these specs runs in its own Python process, so a crash inside Netgen is a
FAILED row too, and so is one that takes longer than its time limit: "time_limit_s" in the spec, else "solid_time_limit_s" in the manifest, else 1800 s.
A stage or manifest key this file does not know is an error (keys starting with "_" are notes), and a manifest that checks nothing is a failed record.
Every stage becomes requirement rows of the evidence record (kind imported, `this_run`), so a failed or missing check shows as failed or unverified.
"""
import copy
import importlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time

from ..core.jobs import BadJob, not_checked


def _dump(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, default=float)


# Every key each stage reads: a new stage or key has to be added to KEYS (top-level keys to TOP). A key that is not here (and is not a comment) is refused by name: a misspelled stage or "required" used to be skipped in silence, and the record read "verified".
_T = lambda s: set(s.split())
TOP = _T("name revision signer model set step design params loads stages recorded requirements ground mate_overrides infer infer_limits press_overlap_mm3 cache_dir no_cache data_class solid_time_limit_s")
KEYS = {
    "clash": _T("n open fits function allow"),
    "mates": _T("n mobility sweep tolerance_mm tolerance_deg at step_at"),
    "statics": _T("n loads at load_sweep ratings margin dynamics"),
    "drives": _T("name joint profile loads self_weight parts lumped at n nodes motor rotor_inertia_gcm2 transmission bearings margin maintenance uncertainty load_cell"),
    "tolerance": _T("name links limit min_gap max_gap at tol n points limits"),
    "electrical": _T("job"),
    "section": _T("name part axis at load_n arm_mm bend_about axial material required_n column_k"),
    "halfplane": _T("name part planes plane_axes"),
    "bearing": _T("name kind C_n C0_n Fr_n Fa_n X Y X0 Y0 rpm required_h reliability_pct"),
    "bolted": _T("name d_mm pitch_mm grade_sp_mpa grade_sy_mpa E_bolt_gpa E_plate_gpa grip_mm washer_d_mm torque_nm K tightening_scatter axial_n shear_n mu_slip interfaces embedding_um required"),
    "formulas": _T("name expr limit op source unit as"),
    "shape": _T("name mesh region min_r95_mm min_r95_over_spacing reference_region min_ratio_to_reference max_rippled_pct"),
    "fatigue": _T("name material sut_mpa sy_mpa se_prime_mpa se_corrected_mpa se_source finish diameter_mm area_mm2 kc kd ke kf kt q loading criterion required_n loads"),
    "thermal": _T("name kind material material_class motor current_a phases_energised h_w_m2k ambient_c alpha length_mm dT_k limit_mm alpha_a alpha_b E_mpa limit_mpa alpha_hole alpha_pin radius_mm gap_mm min_gap_mm power_w area_m2 limit_c"),
    "run": _T("name module verb job set open method assumes"),
}
SUB = {("clash", "fits"): _T("shaft bore lo hi axis nearest"), ("clash", "function"): _T("name kind at part from to axis expect"), ("clash", "allow"): _T("a b max_mm3"),
       ("drives", "uncertainty"): _T("mass mu efficiency extra_force motor_torque samples seed min_probability"),
       ("drives", "load_cell"): _T("name safe_overload_n mu efficiency arm_mm start_current_a backup"),
       ("drives", "motor"): _T("name current_a"), ("drives", "profile"): _T("from to accel vmax"),
       ("drives", "transmission"): _T("kind ratio efficiency lead_mm pitch_dia_mm mu mu_dry lubricant lube_interval thread_angle_deg rolling_mu moving_parts moving_mass_kg travel_per_rev_mm extra_force_n"),
       ("halfplane", "planes"): _T("point normal min_mm label"), ("fatigue", "loads"): _T("name max_n min_n cycles"),
       ("tolerance", "links"): _T("name type nominal sign tol datum position zone modifier mmc lmc actual")}
SOLID_STAGES = ("modal", "buckling", "contact", "plastic", "bolted_fe")
KEYS.update({st: None for st in SOLID_STAGES})       # None: the check itself (solid_modal.py, solid_buckling.py, solid_contact.py, solid_plastic.py, solid_bolted_fe.py) refuses a key it does not know
ONE = ("clash", "mates", "statics", "electrical")              # one spec; every other stage is a list of them
# what a check assumes when the manifest does not say: written into the row, so a default is never mistaken for an input
DEFAULTS = {
    "fatigue": {"finish": "machined", "loading": "axial (kc 0.85)", "criterion": "goodman", "required_n": 1.5, "kt": "1, no stress concentration", "sy_mpa": "not given, first-cycle yield not checked"},
    "bolted": {"K": 0.2, "tightening_scatter": 1.6, "mu_slip": 0.15, "E_bolt_gpa": 207, "E_plate_gpa": 207, "washer_d_mm": "1.5 d", "embedding_um": 0},
    "bearing": {"C0_n": "not given, static rating (denting at low speed) not checked", "reliability_pct": 90},
    "section": {"required_n": 2.0, "bend_about": "u, the first of the two axes the section lies in"},
    "thermal": {"ambient_c": "30 C for a motor winding, 25 C otherwise", "h_w_m2k": "10 W/m2K for a motor winding", "phases_energised": 2, "min_gap_mm": 0},
    "drives": {"margin": 1.5},
}
_THERMAL_USES = {"motor_winding": ("ambient_c", "h_w_m2k", "phases_energised"), "steady_rise": ("ambient_c",), "fit": ("min_gap_mm",)}
# A guard against unit slips, not a strength limit: far outside what any engineering material or part has. MPa given in Pa (x 1e6) or m2 given in mm2 (x 1e6) lands outside.
PLAUSIBLE = {"sut_mpa": 1e4, "sy_mpa": 1e4, "se_prime_mpa": 1e4, "se_corrected_mpa": 1e4, "grade_sp_mpa": 1e4, "grade_sy_mpa": 1e4, "limit_mpa": 1e4, "E_mpa": 2e6, "E_bolt_gpa": 2e3, "E_plate_gpa": 2e3, "area_m2": 1e3}


def _comment(k):
    return k.startswith("_") or k in ("note", "notes", "why", "comment", "title", "source") or k.endswith(("_source", "_note", "_why"))


def _known(d, known, where):
    import difflib
    if not isinstance(d, dict):
        raise BadJob(f"verify: {where} must be an object, got {type(d).__name__}")
    for k in d:
        if k not in known and not _comment(k):
            near = difflib.get_close_matches(k, sorted(known), 1, 0.5)
            raise BadJob(f"verify: {where} has the key {k!r}, which nothing reads" + (f"; did you mean {near[0]!r}?" if near else "") + f" Known keys: {', '.join(sorted(known))}. Start a comment key with '_'.")


def _finite(x, where):
    if isinstance(x, float) and not math.isfinite(x):
        raise BadJob(f"verify: {where} is {x}, not a number a check can use")
    for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, (list, tuple)) else ()):
        _finite(v, f"{where}.{k}")


def _validate(job):
    """refuse a manifest that asks for something verify would not do"""
    _known(job, TOP, "the manifest")
    stages = job.get("stages", {})
    _known(stages, set(KEYS), "'stages' (a new stage is registered in KEYS in phlasma/cad/verify.py)")
    for st, specs in stages.items():
        if _comment(st):
            continue
        if st in ONE or (st == "tolerance" and isinstance(specs, dict)):
            specs = [specs]
        if not isinstance(specs, list) or not specs:
            raise BadJob(f"verify: stage '{st}' is {'empty' if not specs else 'not a list'}: it was asked for and would check nothing")
        for i, sp in enumerate(specs):
            where = f"stage '{st}'" + ("" if st in ONE else f" [{i}] {sp.get('name', '') if isinstance(sp, dict) else ''}".rstrip())
            _finite(sp, where)
            if KEYS[st] is None:
                if not isinstance(sp, dict):
                    raise BadJob(f"verify: {where} must be an object, got {type(sp).__name__}")
                continue
            _known(sp, KEYS[st], where)
            for k, v in sp.items():
                if (st, k) in SUB:
                    for d in (v if isinstance(v, list) else [v]):
                        _known(d, SUB[st, k], f"{where} {k}")
                if k in PLAUSIBLE and isinstance(v, (int, float)) and abs(v) > PLAUSIBLE[k]:
                    raise BadJob(f"verify: {where}: {k} = {v:g} is past anything real ({PLAUSIBLE[k]:g}); the unit is in the key's name")
    for what, need in (("recorded", ("text", "from", "value", "limit")), ("requirements", ("text",))):
        rows = job.get(what, [])
        if not isinstance(rows, list):
            raise BadJob(f"verify: '{what}' must be a list of rows")
        for i, row in enumerate(rows):
            gone = [k for k in need if not isinstance(row, dict) or row.get(k) in (None, "")]
            if gone:
                raise BadJob(f"verify: {what} [{i}] has no {' and no '.join(map(repr, gone))}; a row needs {', '.join(need)}")
            odd = [k for k in ("value", "limit") if what == "recorded" and (isinstance(row[k], bool) or not isinstance(row[k], (int, float)))]
            if odd or (what == "recorded" and row.get("op", "<=") not in ("<=", ">=")):
                raise BadJob(f"verify: {what} [{i}] {row['text']!r}: value and limit are numbers and op is <= or >=, got {[row.get(k) for k in ('value', 'op', 'limit')]}")
    if not any(not _comment(k) for k in stages) and not job.get("recorded") and not job.get("requirements"):
        raise BadJob("verify: no stages, recorded results or requirements: nothing would be checked")


def _assumed(stage, spec):
    """the defaults this spec leaned on, as one phrase for the row"""
    d = DEFAULTS[stage]
    if stage == "thermal":
        d = {k: d[k] for k in _THERMAL_USES.get(spec.get("kind"), ())}
    if stage == "fatigue" and spec.get("se_corrected_mpa") is not None:
        d = {k: v for k, v in d.items() if k not in ("finish", "loading", "kt")}
    got = {k: v for k, v in d.items() if k not in spec and not (stage == "fatigue" and k == "sy_mpa" and spec.get("material"))}
    return "; taken by default because the manifest does not give it: " + ", ".join(f"{k} = {v}" for k, v in got.items()) if got else ""


def _closed(stage, fn, spec, *a):
    """run one closed-form check; an input it cannot find or divide by is a bad manifest, named, not a crash"""
    try:
        return fn(spec, *a)
    except KeyError as e:
        raise BadJob(f"verify: stage '{stage}' '{spec.get('name', '?')}': missing or unknown {e}") from None
    except (ValueError, TypeError, ZeroDivisionError) as e:
        raise BadJob(f"verify: stage '{stage}' '{spec.get('name', '?')}': {e}") from None


def _row(rows, text, plain, ok, src, method, assumes=None, value=None, limit=None, op=">=", unit="pass"):
    v = {"kind": "imported", "value": (1.0 if ok else 0.0) if value is None else value, "limit": 1.0 if limit is None else limit, "op": op, "unit": unit,
         "from": src, "this_run": True, "method": method}
    if assumes:
        v["assumes"] = assumes
    rows.append({"id": f"R{len(rows) + 1}", "text": text, "source": "phlasma verify", "plain": plain, "verify": v})
    if value is not None and not ok and (v["value"] <= v["limit"] if op == "<=" else v["value"] >= v["limit"]):       # the check has a second limit its headline number does not show: that failure gets its own row
        _row(rows, text + ": another limit of this check is missed (see the work file)", plain, False, src, method, assumes)


SOLID_TIME_LIMIT_S = 1800.0          # MY CHOICE: the slowest sound part seen so far took 318 s (a bent sheet angle, modal, review of 1 Jan 2027)


def _unique(name, taken):
    """name, or "name #2" and so on when an earlier spec of the stage has it, so that neither result hides the other"""
    n, k = str(name), 2
    while n in taken:
        n, k = f"{name} #{k}", k + 1
    return n


def _time_limit(v, where):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (math.isfinite(v) and v > 0):
        raise BadJob(f"verify: {where} must be a number of seconds above 0, got {v!r}")
    return float(v)


def _solid_check(stage, spec, base):
    return getattr(importlib.import_module("phlasma.cad.solid_" + stage), stage + "_check")(spec, base)


def _solid_child(path):
    """what the separate process runs: the question is in the file at `path`, the answer goes to the same name with .out added"""
    with open(path) as f:
        q = json.load(f)
    try:
        ans = {"ok": _solid_check(q["stage"], q["spec"], q["base"])}
    except Exception as e:  # noqa: BLE001 - told to the parent, which decides
        ans = {"error": "BadJob" if isinstance(e, BadJob) else "ImportError" if isinstance(e, ImportError) else "", "text": str(e) if isinstance(e, (BadJob, ImportError)) else repr(e)}
    _dump(path + ".out", ans)


CHILD = [sys.executable, "-P", "-c", "import sys; from phlasma.cad.verify import _solid_child; _solid_child(sys.argv[1])"]


def _solid_isolated(stage, spec, base, limit=SOLID_TIME_LIMIT_S):
    """_solid_check in its own process: Netgen can take the whole interpreter down (seen on an STL plate with holes), and that must cost one row, not the run"""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([root] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))}
    with tempfile.TemporaryDirectory() as tmp:
        q = os.path.join(tmp, "spec.json")
        try:
            with open(q, "w") as f:
                json.dump({"stage": stage, "spec": spec, "base": os.path.abspath(base)}, f)
        except (TypeError, ValueError) as e:
            raise BadJob(f"verify: stage {stage!r}: the spec is not plain JSON: {e}")
        try:
            p = subprocess.run([*CHILD, q], env=env, capture_output=True, text=True, errors="replace", timeout=limit)
        except subprocess.TimeoutExpired:          # run() has killed the process by now
            raise RuntimeError(f"no answer within the time limit of {limit:g} s; the solver was stopped (time_limit_s in the spec sets another limit)") from None
        if p.returncode or not os.path.exists(q + ".out"):
            tail = (p.stderr or p.stdout).strip().splitlines()[-1:] or ["no message"]
            raise RuntimeError(f"the solver process died with exit code {p.returncode}: {tail[0][:200]}")
        with open(q + ".out") as f:
            ans = json.load(f)
    if "ok" in ans:
        return ans["ok"]
    raise {"BadJob": BadJob, "ImportError": ImportError}.get(ans["error"], RuntimeError)(ans["text"])


def _versions():
    import importlib.metadata as md
    out = {}
    for p in ("netgen-mesher", "scikit-fem", "scipy", "numpy", "pyamg"):
        try:
            out[p] = md.version(p)
        except md.PackageNotFoundError:
            out[p] = None
    return out


def _file_hashes(spec, base):
    """{path: sha256} of every string in a spec that names an existing file, wherever it lies: the stage cache only watches the manifest's own folder"""
    from .evidence import _sha
    if isinstance(spec, dict):
        spec = list(spec.values())
    if isinstance(spec, (list, tuple)):
        return {k: h for v in spec for k, h in _file_hashes(v, base).items()}
    p = os.path.join(base, spec) if isinstance(spec, str) else ""
    return {spec: _sha(p)} if os.path.isfile(p) else {}


def _solid_rows(rows, stage, name, res):
    """evidence rows of one solid check. evidence.py judges value against limit only (an infinite value would pass), so anything else that is wrong becomes a 0 >= 1 row, which fails. Returns True when every row passes"""
    src, method = f"work/{stage}.json (this run)", f"solid_{stage} (P2 tetrahedra, two meshes)"

    n0 = len(rows)

    def failed(why, r=None):
        r = r or {}
        _row(rows, f"{r.get('text') or stage + ' check ' + repr(name)} [FAILED: {why}]", r.get("plain") or f"Did the {stage} check of {name} give a usable pass?", False, src,
             r.get("method") or method, r.get("assumes"))
    got = (res.get("rows") if isinstance(res, dict) else None) or []
    details = res.get("result") if isinstance(res, dict) else None
    warn = (details.get("warnings") if isinstance(details, dict) else None) or []
    if got and warn:          # otherwise a warning would be read only by someone who opens the stage's JSON
        got = [{**got[0], "text": f"{got[0].get('text') or stage + ' check'} WARNING: {'; '.join(str(w) for w in warn)}."}, *got[1:]]
    for r in got:
        try:
            v, lim, op = float(r["value"]), float(r["limit"]), r["op"]
        except (KeyError, TypeError, ValueError):
            v = lim = op = math.nan
        if not (math.isfinite(v) and math.isfinite(lim) and op in (">=", "<=")):
            failed("no finite value, limit and comparison", r)
        elif r.get("pass") not in (True,) and (v >= lim if op == ">=" else v <= lim):
            failed(f"the check reports a fail although {v:.4g} {op} {lim:.4g}", r)
        else:
            text = r.get("text") or f"{stage} check"
            _row(rows, text if name in text else f"{name}: {text}", r.get("plain") or f"Does {name} pass its {stage} check?", r.get("pass") in (True,), src, r.get("method") or method, r.get("assumes"),
                 value=v, limit=lim, op=op, unit=r.get("unit") or "")
    if not got:
        failed("the check returned no rows")
    elif res.get("pass") not in (True,) and all(r.get("pass") in (True,) for r in got):
        failed("the check reports a fail that none of its rows shows")
    return all(q["value"] >= q["limit"] if q["op"] == ">=" else q["value"] <= q["limit"] for q in (x["verify"] for x in rows[n0:]))


def _apply_clash_cfg(mech, cfg):
    """the clash stage's declarations on a mechanism: fits {shaft, bore, lo, hi, axis, why}, function rows (see _declare_function), allow {a, b, max_mm3, why}"""
    for fs in cfg.get("fits", []):
        mech.fits.append({"shaft": fs["shaft"], "bore": fs["bore"], "lo": float(fs["lo"]), "hi": float(fs["hi"]), "axis": int(fs.get("axis", 2)), "nearest": bool(fs.get("nearest", False)), "why": fs.get("why", "")})
    for fn in cfg.get("function", []):
        _declare_function(mech, fn)
    for al in cfg.get("allow", []):
        mv = al.get("max_mm3", 0.0)
        if isinstance(mv, str):                 # an expression of the design's names, e.g. "ring * a * 1.1"
            from .design import _num
            mv = _num(mv, getattr(mech, "_design_names", {}))
        mech.allow(al["a"], al["b"], float(mv), al.get("why", ""))


def _declare_function(mech, spec):
    """a function the mechanism must perform, measured on its own geometry at a stated pose.
    kind "ray_gap": {name, kind, at: {joint: value}, part, from: "min"|"max", axis: "x"|"y"|"z", to, expect: [lo, hi]}: from the `from` extreme of `part` along the axis (centre of the
    other two extents), cast a ray toward the other direction (min: toward -axis) onto part `to` and measure the distance to its first surface. A clamp's opening, for example,
    is the distance from the screw tip to the lower jaw with the screw fully retracted."""
    import numpy as np
    from .mech import _ray_hits

    def fn(m):
        W = m.pose(spec.get("at"))
        a, b = m._world_mesh(spec["part"], W), m._world_mesh(spec["to"], W)
        ax = "xyz".index(spec.get("axis", "y"))
        lo_side = spec.get("from", "min") == "min"
        o = (a.bounds[0] + a.bounds[1]) / 2
        o[ax] = a.bounds[0][ax] if lo_side else a.bounds[1][ax]
        d = np.zeros(3)
        d[ax] = -1.0 if lo_side else 1.0
        loc, _ = _ray_hits(b, np.array([o - 1e-6 * d]), np.array([d]))
        if not len(loc):
            return False, {"error": "the ray hit nothing"}
        dist = float(np.linalg.norm(loc - o, axis=1).min())
        lo, hi = spec["expect"]
        return bool(lo <= dist <= hi), {"measured_mm": round(dist, 3), "expect_mm": [lo, hi], "at": spec.get("at")}
    mech.expect(spec["name"], fn)


_READS = {"on": None, "hooked": False}


class _Reads:
    """records every file opened while the block runs (a model file, the modules it imports, the data it reads), so the cache key covers inputs outside the manifest's folder"""

    def __enter__(self):
        import sys
        if not _READS["hooked"]:                # an audit hook cannot be taken off again; it does nothing while no block is active
            _READS["hooked"] = True

            def hook(event, args):
                if event == "open" and _READS["on"] is not None and args and isinstance(args[0], str):
                    _READS["on"].add(args[0])
            sys.addaudithook(hook)
        _READS["on"] = self.files = set()
        return self

    def __exit__(self, *a):
        _READS["on"] = None


def _digest(h, path):
    import hashlib
    try:
        with open(path, "rb") as f:
            h.update(path.encode() + hashlib.file_digest(f, "sha256").digest())
    except OSError:
        pass


class _StageCache:
    """Skip a stage whose inputs have not changed. A stage's key is a hash of its own config, the job inputs it reads, every phlasma source file and library version (so any code
    change misses), the contents of every file under the manifest's folder, and the contents of every file the model opened while it was built, wherever it is.
    NOT covered: an input that is neither a file nor in the manifest (an environment variable, the clock, the network), or a file outside the folder opened by compiled code; use no_cache then.
    A hit replays the requirement rows, work files and summary the stage produced, so the record is the same as a fresh run and says the result came from the cache."""

    def __init__(self, job, base, work, rows, files, summary, enabled=True, reads=()):
        import hashlib
        import platform
        import sys
        from . import evidence as Ev
        self.rows, self.files, self.summary, self.work, self.enabled = rows, files, summary, work, enabled and not job.get("no_cache")
        self.dir = job.get("cache_dir") or os.environ.get("PHLASMA_VERIFY_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "phlasma", "verify")
        self.job, self.base, self.mark, self.key = job, base, None, None
        self.hits = []
        if not self.enabled:
            return
        h = hashlib.sha256(json.dumps([Ev._versions(), platform.python_version()]).encode())
        pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for root, dirs, fs in os.walk(pkg):
            dirs[:] = sorted(d for d in dirs if not d.startswith((".", "__")))
            for f in sorted(fs):
                if f.endswith((".py", ".json")):
                    _digest(h, os.path.join(root, f))
        for root, dirs, fs in os.walk(base):
            dirs[:] = sorted(d for d in dirs if not d.startswith((".", "__")) and d not in ("reports", "out", "verify_out")       # an earlier verify's output folder is not an input
                             and not os.path.exists(os.path.join(root, d, "verify_timing.json")) and os.path.abspath(os.path.join(root, d)) not in (os.path.abspath(self.dir), os.path.abspath(os.path.dirname(work))))
            for f in sorted(fs):
                _digest(h, os.path.join(root, f))
        own = (os.path.abspath(pkg) + os.sep, os.path.abspath(sys.prefix) + os.sep, os.path.abspath(sys.base_prefix) + os.sep, os.path.abspath(work) + os.sep, "/proc/", "/dev/", "/sys/")
        seen = {os.path.abspath(f) for f in reads}
        for f in sorted(seen | {os.path.join(os.path.dirname(os.path.dirname(f)), os.path.basename(f).split(".")[0] + ".py") for f in seen if f.endswith(".pyc")}):       # a compiled module stands for its source
            if not f.endswith(".pyc") and not f.startswith(own) and os.path.isfile(f):
                _digest(h, f)
        self.base_hash = h.hexdigest()

    def _path(self, stage, parts):
        import hashlib
        k = hashlib.sha256((self.base_hash + stage + json.dumps(parts, sort_keys=True, default=str)).encode()).hexdigest()[:32]
        return k, os.path.join(self.dir, k + ".json")

    def load(self, stage, parts):
        """True = replayed from cache. False = run the stage, then call save()."""
        if not self.enabled:
            return False
        self.key, path = self._path(stage, parts)
        self.stage, self.parts_cache = stage, parts
        if os.path.exists(path):
            try:
                c = json.load(open(path))
                replay = []                       # nothing is touched until the whole entry has been read: half a corrupt entry must not leave rows behind
                for r in c["rows"]:
                    r = dict(r, id=f"R{len(self.rows) + len(replay) + 1}")
                    if isinstance(r.get("verify"), dict):
                        r["verify"] = dict(r["verify"], method=r["verify"].get("method", "") + " [replayed from the cache of an identical earlier run: same inputs, same code]")
                    replay.append(r)
                new_files, new_summary = list(c["file_names"]), dict(c["summary"])
                if not replay and not (stage == "clash" and "clash.json" in c["files"]):       # clash is saved before its rows are written: they are rebuilt from clash.json
                    raise ValueError("no rows")
                for n, txt in c["files"].items():
                    os.makedirs(os.path.dirname(os.path.join(self.work, n)), exist_ok=True)
                    open(os.path.join(self.work, n), "w").write(txt)
                self.rows.extend(replay)
                self.files.extend(new_files)
                self.summary.update(new_summary)
                self.hits.append(stage)
                return True
            except Exception:
                pass
        self.mark = (len(self.rows), self._tree(), dict(self.summary), len(self.files))
        return False

    def _tree(self):
        """(file, mtime): a file written again in a reused output folder counts as this stage's output"""
        return {(os.path.relpath(os.path.join(r, f), self.work), os.stat(os.path.join(r, f)).st_mtime_ns) for r, _, fs in os.walk(self.work) for f in fs}

    def save(self):
        if not self.enabled or self.mark is None:
            return
        n0, f0, s0, nf0 = self.mark
        try:
            new = {n: open(os.path.join(self.work, n)).read() for n, _ in self._tree() - f0}        # text files only; a stage that writes binaries is not cached
        except UnicodeDecodeError:
            return
        try:
            os.makedirs(self.dir, exist_ok=True)
            json.dump({"rows": self.rows[n0:], "files": new, "file_names": self.files[nf0:], "summary": {k: v for k, v in self.summary.items() if k not in s0 or s0[k] != v}},
                      open(self._path(self.stage, self.parts_cache)[1], "w"), default=str)
        except Exception:
            pass


def _open(cfg, checks, label, not_covered):
    """the checks a manifest leaves open by design: each must exist, and the record says so, with how it came out"""
    names = set(cfg.get("open", []))
    lost = sorted(names - set(checks))
    if lost:
        raise BadJob(f"verify: {label}: 'open' names {lost}, but the checks are {sorted(checks)}")
    for n in sorted(names):
        not_covered.append(f"Left open by the manifest: {label} check '{n}', which {'passed' if checks[n].get('pass') else 'FAILED'} in this run.")
    return names


def verify(job, out, log, **opts):
    from . import evidence as Ev, judge as Jg
    from ..assure import verbs as Av
    from ..core.jobs import run_verb
    from . import verbs as VB, drives as DR, tolerance as TL, gdt as GD
    try:                      # the evidence step needs these; find out now, not after the stages have run
        import skfem, pyamg  # noqa: F401
    except ImportError as e:
        raise BadJob(f"verify needs the evidence-record dependencies (pip install -e .[cad,sign]): {e}")
    _validate(job)
    base = job.get("_dir", ".")
    work = os.path.join(out, "work")
    os.makedirs(work, exist_ok=True)
    for old in ("seal/sealed_record.json", "report/report.html", "report/report.md"):      # a run that stops early must not leave an earlier run's verdict standing
        if os.path.exists(os.path.join(out, old)):
            os.remove(os.path.join(out, old))
    timing, rows, files, summary = {}, [], [], {}
    clk = lambda name, t0: timing.__setitem__(name, round(time.time() - t0, 3))
    t0 = time.time()
    inferred, design_names, not_covered = None, {}, []
    reads = _Reads()
    if job.get("step") and not job.get("model"):           # an assembly from outside CAD: mates are inferred from the geometry (step_mates.py)
        from . import step_mates as SMt
        sp = job["step"] if os.path.isabs(job["step"]) else os.path.join(base, job["step"])
        mech, inferred = SMt.mech_from_step(sp, ground=job.get("ground"), overrides=job.get("mate_overrides"), **job.get("infer", {}))
        for mt in inferred["mates"]:       # parts that were mated to each other are meant to touch
            mech.allow(mt["a"], mt["b"], max_mm3=float(job.get("press_overlap_mm3", 50.0)) if mt["basis"].startswith("press") else 0.0, why="mate inferred from the STEP geometry: " + mt["basis"])
        for a_, b_ in inferred.get("sliding_contacts", []):      # hinge leaves touching face to face on a shared pin
            mech.allow(a_, b_, 0.0, "sliding contact between parts that share a hinge pin")
        if job.get("infer_limits") is not None:      # travel limits by sweeping each joint to its first contact
            inferred["limits"] = SMt.infer_limits(mech, **(job["infer_limits"] if isinstance(job["infer_limits"], dict) else {}))
        _dump(os.path.join(work, "inferred_mates.json"), inferred)
        open(os.path.join(work, "inferred_mates.txt"), "w").write(SMt.report_text(inferred))
        files.append("inferred_mates.json")
        _row(rows, f"Every part of the imported assembly has a mate ({len(mech.parts)} parts, {len(inferred['mates'])} mates inferred)",
             "Could every part be placed in the assembly by a mate read from the geometry?", not inferred["unmated"], "work/inferred_mates.json (this run)",
             "pin-in-hole and planar-contact rules on the STEP geometry (step_mates.py)", "planar contacts are assumed bolted; travel limits are not in STEP; unmated parts: " + (", ".join(inferred["unmated"]) or "none") + f"; ambiguous revolutes (may be clamped fasteners): {sum(bool(m.get('ambiguous')) for m in inferred['mates'])}")
    elif job.get("design") and not job.get("model"):      # a feature-tree design (design.py): parameters in "params" override the design's own
        from . import design as DS
        with reads:
            dj = json.load(open(job["design"] if os.path.isabs(job["design"]) else os.path.join(base, job["design"])))
            mech, _built = DS.build_design(dj, job.get("params"))
        design_names = mech._design_names
    else:
        with reads:
            mech = VB._load_mech(job, job.get("set")) if job.get("model") else None
    clk("load_model", t0)
    mech_stages = [k for k in ("clash", "mates", "statics", "drives", "section", "halfplane") if k in job.get("stages", {})]
    if mech_stages and mech is None:
        raise BadJob(f"verify: stages {mech_stages} need 'model' (a mechanism model file)")
    stages = job.get("stages", {})
    shared_loads = job.get("loads", [])
    if job.get("step"):
        reads.files = {sp} if not job.get("model") else getattr(reads, "files", set())
    CK = _StageCache(job, base, work, rows, files, summary, reads=getattr(reads, "files", ()))
    cosmetic = ("name", "revision", "signer", "stages", "recorded", "requirements", "cache_dir", "no_cache", "data_class", "solid_time_limit_s")
    ckey = lambda *names: {**{k: v for k, v in job.items() if k not in cosmetic and not k.startswith("_")}, "stages": {n: stages.get(n) for n in names}}

    if "clash" in stages:
        log("verify_stage", stage="clash")
        t0 = time.time()
        cfg = stages["clash"]
        _apply_clash_cfg(mech, cfg)
        hit = CK.load("clash", ckey("clash"))
        if hit:
            rep = json.load(open(os.path.join(work, "clash.json")))
        else:
            rep = mech.check(out=work, n=int(cfg.get("n", 37)), log=lambda *a, **k: None)
            _dump(os.path.join(work, "clash.json"), rep)
            CK.save()
        files.append("clash.json")
        openby = _open(cfg, rep["checks"], "clash", not_covered)
        failed = [k for k in rep.get("failed", []) if k not in openby]
        summary["clash"] = {"failed": failed, "open_by_design": sorted(openby & set(rep.get("failed", [])))}
        for x in not_checked(rep):
            not_covered.append(f"Not checked by 'clash' ({x['check']}): {x['why']}")
        for name, c in rep["checks"].items():
            if name in openby:
                continue
            _row(rows, f"Mechanism check '{name}' passes", f"Does the mechanism pass its '{name}' check?", bool(c.get("pass", False)), "work/clash.json (this run)",
                 "exact mesh interference, limits, fits, walls and function over every joint's sweep", "proxy shapes where a part has no CAD solid")
        clk("clash", t0)

    if ("mates" in stages or "statics" in stages) and not CK.load("mates_statics", ckey("mates", "statics")):
        log("verify_stage", stage="mates")
        t0 = time.time()
        m = {**stages.get("mates", {}), **{k: v for k, v in stages.get("statics", {}).items()}}
        m.setdefault("loads", shared_loads)
        m["model"], m["_dir"] = job.get("model", "<step>"), base
        if inferred is not None:
            m["_mech"] = mech
        if "set" in job:
            m["set"] = job["set"]
        if "statics" not in stages:
            m.pop("loads", None)
        if "mates" not in stages:
            m["sweep"], m["mobility"] = False, False
        sub = os.path.join(work, "mates")
        os.makedirs(sub, exist_ok=True)
        r = VB.mech_mates(m, sub, log)
        _dump(os.path.join(work, "mates.json"), r["checks"])
        files.append("mates.json")
        for name, c in r["checks"].items():
            txt = {"mobility": "The 3D constraint model moves with exactly the joints the mechanism claims", "pose_agreement": "The mate solver places every part where the kinematic model does over each joint's range",
                   "holding_load": "Every driven joint can hold its static load with the required margin"}.get(name, f"Check {name} passes")
            _row(rows, txt, txt + "?", bool(c.get("pass")), "work/mates.json (this run)", "rigid-body mate model solved by damped least squares; holding load by virtual work",
                 "proxy-shape masses unless loads are given from CAD")
        if "statics" in stages:          # a load nobody rates is a load nobody checked
            sc, peak = stages["statics"], (r["checks"].get("holding_load") or {}).get("peak")
            if peak is None:
                raise BadJob("verify: stage 'statics' has no loads (its own or the manifest's), so no holding torque was checked")
            rate = sc.get("ratings", {})
            for jn, v in rate.items():
                if jn not in mech.joints or not (isinstance(v, (int, float)) and v > 0):
                    raise BadJob(f"verify: stage 'statics' rates {jn!r} at {v}: it must name a joint of the mechanism ({', '.join(sorted(mech.joints))}) and be above zero")
            if not float(sc.get("margin", 1.5)) >= 1.0:
                raise BadJob(f"verify: stage 'statics' margin {sc['margin']} is below 1, which accepts a joint that slips")
            driven = {d.get("joint") for d in stages.get("drives", [])}
            floor = 1e-4 * max(peak.values(), default=0.0)          # below this it is the solver's residual, not a load
            loose = sorted(jn for jn, pk in peak.items() if pk > floor and jn not in rate and jn not in driven)
            if loose:
                _row(rows, f"Every loaded joint has a rating to hold against: {', '.join(loose)} {'has' if len(loose) == 1 else 'have'} none", "Is every loaded joint held by something with a known strength?", False, "work/mates.json (this run)",
                     "joints with a non-zero holding load, against 'ratings' and the drives stage")
        clk("mates_statics", t0)
        CK.save()

    if stages.get("drives") and not CK.load("drives", ckey("drives")):
        log("verify_stage", stage="drives")
        t0 = time.time()
        results = []
        for spec in stages["drives"]:
            ts = time.time()
            r = _closed("drives", lambda s_: DR.check_drive(mech, s_, shared_loads), spec)
            r["seconds"] = round(time.time() - ts, 2)
            results.append(r)
            pr = r.get("probability")
            if pr:            # the nominal margin decides pass or fail; how often it holds over the stated ranges is written beside it, and a poor share is a warning in the record itself
                odds = f" Over the stated input ranges {pr['p_required']:.0%} of {pr['samples']} samples keep {pr['required_margin']:g}x and {pr['p_no_stall']:.1%} never stall."
            else:
                odds = " NOMINAL ONLY: no input ranges were given (drives 'uncertainty'), so how likely this margin is was not worked out."
            if r.get("warning"):
                log("verify_warning", warning=r["warning"])
            _row(rows, f"{r['name']}: the motor ({r.get('motor', '?')}) delivers at least {r.get('required_margin', 1.5)} times the torque the move needs, at the commanded speed",
                 f"Is the {r['name']} motor strong enough for its move at the speed it is told to run?" + (f" WARNING: {r['warning']}" if r.get("warning") else ""), bool(r["pass"]), "work/drives.json (this run)",
                 "reflected inertia + load + friction over the commanded profile, against the vendor's own speed-torque chart (scaled linearly to the run current)",
                 "run-current scaling of the chart, proxy masses and the friction inputs in the manifest" + _assumed("drives", spec) + "." + odds,
                 value=float(r.get("margin_exact", r["margin"])), limit=float(r.get("required_margin", 1.5)), op=">=", unit="x margin")
        _dump(os.path.join(work, "drives.json"), results)
        files.append("drives.json")
        summary["drives"] = {}
        for r in results:
            summary["drives"][_unique(r["name"], summary["drives"])] = r["margin"]
        clk("drives", t0)
        CK.save()

    if stages.get("tolerance"):
        log("verify_stage", stage="tolerance")
        t0 = time.time()
        tres = []
        for spec in (stages["tolerance"] if isinstance(stages["tolerance"], list) else [stages["tolerance"]]):
            if "links" in spec:
                r = _closed("tolerance", GD.chain_stack, spec)
            else:               # tolerances on joint values, outputs are world positions on the solved mechanism
                if mech is None or not (spec.get("tol") and spec.get("points")):
                    raise BadJob(f"verify: tolerance '{spec.get('name', '')}' needs either 'links' (a dimension chain), or a mechanism model with 'tol' and 'points'")
                base_q = spec.get("at", {})
                fn = TL.mech_model(mech, base_q, spec["points"])
                st = TL.stack(fn, {k: base_q.get(k, 0.0) * 0.0 for k in spec["tol"]}, {k: float(v) for k, v in spec["tol"].items()}, n=int(spec.get("n", 40)))
                lim = spec.get("limits") or {}
                bad = sorted(k for k in lim if k not in st or not float(lim[k]) > 0)
                if not lim or bad:
                    raise BadJob(f"verify: tolerance '{spec.get('name', '')}': 'limits' must give a limit above zero for outputs this check has ({', '.join(sorted(st))}); wrong: {bad or 'none given'}")
                over = {k: st[k]["worst_case"] for k in lim if st[k]["worst_case"] > lim[k]}
                worst, gov = max((st[k]["worst_case"] / lim[k], k) for k in lim)          # the row shows the output closest to its own limit
                r = {"name": spec.get("name", "joint tolerances"), "worst_case": st[gov]["worst_case"], "limit": lim[gov], "pass": not over,
                     "outputs": {k: {"worst_case": st[k]["worst_case"], "rss": st[k]["rss"], "limit": lim[k], "sensitivity": st[k]["sensitivity"]} for k in lim}, "worst_over_limit": worst}
            tres.append(r)
            if "links" not in spec or spec.get("limit") is not None:
                _row(rows, f"Stack-up '{r['name']}': worst case {r['worst_case']:.3f} mm within the limit of {r['limit']} mm", f"Do the tolerances stack up inside the limit for {r['name']}?",
                     r["worst_case"] <= float(r["limit"]), "work/tolerance.json (this run)", "dimension chain with datum references, worst case and RSS (gdt.py)", "tolerances are the drawing's, not measured",
                     value=float(r["worst_case"]), limit=float(r["limit"]), op="<=", unit="mm")
            for key, got, op, word in ((("min_gap", r["gap_range_worst"][0], ">=", "smallest"), ("max_gap", r["gap_range_worst"][1], "<=", "largest")) if "links" in spec else ()):
                if spec.get(key) is not None:
                    _row(rows, f"Stack-up '{r['name']}': {word} gap {got:.3f} mm against {op} {spec[key]} mm", f"Does the {word} gap of {r['name']} stay inside its limit when every tolerance is at its worst?",
                         got >= float(spec[key]) if op == ">=" else got <= float(spec[key]), "work/tolerance.json (this run)", "dimension chain with datum references, worst case (gdt.py)", "tolerances are the drawing's, not measured",
                         value=float(got), limit=float(spec[key]), op=op, unit="mm")
        _dump(os.path.join(work, "tolerance.json"), tres)
        files.append("tolerance.json")
        clk("tolerance", t0)

    if stages.get("electrical"):
        log("verify_stage", stage="electrical")
        t0 = time.time()
        from ..elec import verbs as EV
        ej = dict(stages["electrical"])
        if not ej.get("job"):
            raise BadJob("verify: stage 'electrical' needs 'job', the electronics design to check")
        ej["_dir"] = base
        sub = os.path.join(work, "elec")
        os.makedirs(sub, exist_ok=True)
        from ..core.jobs import load_job
        src = load_job(os.path.join(base, ej["job"])) if ej.get("job") else {}
        src.setdefault("_dir", os.path.dirname(os.path.join(base, ej["job"])) if ej.get("job") else base)
        r = EV.check(src, sub, log)
        failed = r["metrics"].get("failed", [])
        _dump(os.path.join(work, "electrical.json"), r["checks"])
        files.append("electrical.json")
        _row(rows, f"The electronics pass their {len(r['checks'])} checks (pins, power, drivers, fuses, wires)", "Is the wiring and electronics sound on paper?", not failed, "work/electrical.json (this run)",
             "the elec checks on the netlist and parts list", "cable lengths are estimated, nothing measured on hardware")
        summary["electrical"] = {"failed": failed}
        clk("electrical", t0)

    if stages.get("section"):
        from . import lifecycle as LC
        log("verify_stage", stage="section")
        t0 = time.time()
        sres = [_closed("section", LC.section_check, sp, mech, design_names) for sp in stages["section"]]
        _dump(os.path.join(work, "section.json"), sres)
        files.append("section.json")
        for r, sp in zip(sres, stages["section"]):
            _row(rows, f"Section '{r['name']}': stress {r['stress_mpa']:.1f} MPa, safety factor {r['safety_factor']:.3g} on {'yield and buckling' if 'Euler' in r['what'] else 'yield'} (at least {r['required']})", f"Is the {r['name']} strong enough under its load?", r["pass"],
                 "work/section.json (this run)", r["what"] + f"; material data: {r['material_source']}", "the load and its line of action are the manifest's; stress is nominal (no stress concentration at the corner)" + _assumed("section", sp),
                 value=float(r["safety_factor"]), limit=float(r["required"]), op=">=", unit="x safety factor")
        clk("section", t0)

    if stages.get("halfplane"):
        t0 = time.time()
        from . import lifecycle as LC
        hres = [_closed("halfplane", LC.halfplane_check, sp, mech, design_names) for sp in stages["halfplane"]]
        _dump(os.path.join(work, "halfplane.json"), hres)
        files.append("halfplane.json")
        for r in hres:
            _row(rows, f"{r['name']}: worst slack {r['worst_slack_mm']:.3f} mm over {len(r['planes'])} keep-out planes", f"Does the part stay on the allowed side of every declared plane?", r["pass"], "work/halfplane.json (this run)",
                 "every mesh vertex of the built part against each plane, signed distance", "planes are the declared stone lines; the part's vertices are those of the exported mesh")
        clk("halfplane", t0)
    if stages.get("bearing") or stages.get("bolted"):
        log("verify_stage", stage="bearing_bolted")
        t0 = time.time()
        from . import lifecycle as LC
        bres = [_closed("bearing", LC.bearing_life, sp) for sp in stages.get("bearing", [])]
        jres = [_closed("bolted", LC.bolted_joint, sp) for sp in stages.get("bolted", [])]
        _dump(os.path.join(work, "bearing_bolted.json"), {"bearing": bres, "bolted": jres})
        files.append("bearing_bolted.json")
        for r, sp in zip(bres, stages.get("bearing", [])):
            _row(rows, f"Bearing '{r['name']}': L10h {r['L10h']:.0f} h against {r['required_h']:.0f} h", "Does the bearing's basic rating life meet the requirement?", r["pass"], "work/bearing_bolted.json (this run)",
                 f"ISO 281 basic rating life L10 = a1 (C/P)^p; the bearing is rated for {float(sp['C_n']):.0f} N and carries {r['P_n']:.0f} N, p {r['exponent']:.3g} and a1 {r['a1']:g}; that is {r['L10_Mrev']:.4g} million turns, or {r['L10h']:.0f} h at {float(sp['rpm']):g} rpm", "basic life only (no a_ISO factor for lubrication or contamination); load and rating are the manifest's" + _assumed("bearing", sp),
                 value=float(r["L10h"]), limit=float(r["required_h"]), op=">=", unit="h")
            if r["static_factor"] is not None:
                _row(rows, f"Bearing '{r['name']}': static factor C0/P0 {r['static_factor']:.3g} against {r['static_factor_required']:g}", "Is the load below what would dent the bearing's races?", r["static_factor"] >= r["static_factor_required"],
                     "work/bearing_bolted.json (this run)", f"static equivalent load against the basic static rating (Koyo bearing knowledge, table 5-10, normal rotation); rated for {float(sp['C0_n']):.0f} N, carries {float(sp['C0_n']) / r['static_factor']:.0f} N", "no shock load", value=float(r["static_factor"]), limit=float(r["static_factor_required"]), op=">=", unit="x")
        for r, sp in zip(jres, stages.get("bolted", [])):
            for k, v in r["rows"].items():
                if v["value"] != float("inf"):
                    _row(rows, f"Bolted joint '{r['name']}' {k}: {v['value']:.2f} against {v['need']:.2f}", f"Does the bolt keep its {k} margin?", v["pass"], "work/bearing_bolted.json (this run)",
                         f"simplified VDI 2230 / Shigley ch. 8: preload from torque, load factor, proof, separation, slip; {LC.bolted_words(k, r, sp)}", "one bolt; NOT checked: plate bearing and thread stripping, eccentric load, thermal change, fatigue" + _assumed("bolted", sp),
                         value=float(v["value"]), limit=float(v["need"]), op=">=", unit="x")
        clk("bearing_bolted", t0)
    if stages.get("formulas"):
        from . import lifecycle as LC
        log("verify_stage", stage="formulas")
        t0 = time.time()
        try:
            fres = LC.eval_formulas(stages["formulas"], design_names)
        except (KeyError, ZeroDivisionError, TypeError, ValueError) as e:
            raise BadJob(f"verify: stage 'formulas': {type(e).__name__}: {e}") from None
        _dump(os.path.join(work, "formulas.json"), fres)
        files.append("formulas.json")
        for r in fres:
            _row(rows, f"{r['name']}: {r['value']:.4g} {r['unit']} {r['op']} {r['limit']:.4g}", f"Is {r['name']} within its limit?", r["pass"], "work/formulas.json (this run)", f"{r['expr']} ({r['source']})", "inputs are the manifest's",
                 value=float(r["value"]), limit=float(r["limit"]), op=r["op"], unit=r["unit"] or "")
        clk("formulas", t0)
    if stages.get("shape"):
        from .shape import shape_check
        t0 = time.time()
        sres = [shape_check(sp, base) for sp in stages["shape"]]
        _dump(os.path.join(work, "shape.json"), sres)
        files.append("shape.json")
        for r in sres:
            lim = r["limits"]
            if r.get("not_checked"):
                not_covered.append(f"Not checked by shape '{r['name']}': {r['not_checked']}")
            txt = ", ".join([f"R95 {r['r95_mm']:.1f} mm"] + ([f"{r['r95_over_spacing']:.1f} spacings" ] if "r95_over_spacing" in r else []) + ([f"{r['ratio_to_reference']:.2f} x the reference" ] if "ratio_to_reference" in r else []))
            lims = ", ".join(f"{k} >= {v:g}" for k, v in lim.items() if k != "rippled_pct")
            if "rippled_pct" in lim:
                _row(rows, f"Shape '{r['name']}': {r['rippled_pct']:.3g} % of the surface bends both ways tighter than its limit radius (at most {lim['rippled_pct']:g} %)", "Is there a small crumpled patch?", r["rippled_pct"] <= lim["rippled_pct"],
                     "work/shape.json (this run)", "two-way tight curvature per mesh edge (shape.rippled)", "the allowed share is the manifest's, not calibrated on real garments", value=float(r["rippled_pct"]), limit=float(lim["rippled_pct"]), op="<=", unit="%")
            _row(rows, f"Shape '{r['name']}': {txt} (limits: {lims})",
                 "Is the surface free of crumpled or ruffled patches?", r.get("r95_pass", r["pass"]), "work/shape.json (this run)",
                 "discrete curvature per interior mesh edge: face-normal angle / centroid distance, 95th percentile",
                 "limits are manifest choices, not calibrated on real garments; absolute R95 depends on mesh edge length, so prefer r95_over_spacing or a reference region",
                 value=float(r["r95_mm"]), limit=float(lim.get("r95_mm", 0.0)), op=">=", unit="mm")
        clk("shape", t0)

    if stages.get("fatigue"):
        from . import lifecycle as LC
        log("verify_stage", stage="fatigue")
        t0 = time.time()
        fres = [_closed("fatigue", LC.fatigue_check, sp) for sp in stages["fatigue"]]
        _dump(os.path.join(work, "fatigue.json"), fres)
        files.append("fatigue.json")
        for r, sp in zip(fres, stages["fatigue"]):
            _row(rows, f"Fatigue '{r['name']}': safety factor {r['min_safety_factor']:.3g} by {r['criterion']} is at least {r['required']}" + (f", Miner damage {r['miner_damage']:.3g} below 1" if r["miner_damage"] is not None else "") + (f", yield on the first cycle {r['first_cycle_yield_factor']:.3g}x away" if r["first_cycle_yield_factor"] is not None else ""),
                 f"Will {r['name']} survive its load cycles?", r["pass"], "work/fatigue.json (this run)", f"Marin-modified endurance limit and {r['criterion']} line (Shigley ch. 6), Basquin life and Palmgren-Miner damage" + LC.fatigue_words(r),
                 "material strengths and surface, size and reliability factors are the manifest's; stress is nominal (notch factor only where given)" + _assumed("fatigue", sp),
                 value=float(r["min_safety_factor"]) if math.isfinite(r["min_safety_factor"]) else 1e9, limit=float(r["required"]), op=">=", unit="x safety factor")
        clk("fatigue", t0)

    if stages.get("thermal"):
        from . import lifecycle as LC
        log("verify_stage", stage="thermal")
        t0 = time.time()
        tres = [_closed("thermal", LC.thermal_check, sp) for sp in stages["thermal"]]
        for mot in sorted({sp["motor"] for sp in stages["thermal"] if sp.get("kind") == "motor_winding"}):        # heat goes with current squared: the winding must be checked at the current the drive is credited with
            run = max((float(d["motor"]["current_a"]) for d in stages.get("drives", []) if d.get("motor", {}).get("name") == mot), default=0.0)
            hot = max(float(sp["current_a"]) for sp in stages["thermal"] if sp.get("motor") == mot)
            if run > hot:
                worst = LC.thermal_check({**max((sp for sp in stages["thermal"] if sp.get("motor") == mot), key=lambda sp: float(sp["current_a"])), "current_a": run})
                _row(rows, f"Winding of {mot} at {run:g} A, the highest current its drives use (the manifest checks {hot:g} A): {worst['value']:.1f} C", f"Is the {mot} winding cool enough at the current it is driven with?", worst["pass"],
                     "work/thermal.json (this run)", worst["what"], "the drives stage takes its torque at this current", value=float(worst["value"]), limit=float(worst["limit"]), op="<=", unit="C")
        _dump(os.path.join(work, "thermal.json"), tres)
        files.append("thermal.json")
        for r, sp in zip(tres, stages["thermal"]):
            op = r.get("op", "<=")
            _row(rows, f"Thermal '{r['name']}': {r['value']:.4g} {r['unit']} {op} {r['limit']}", f"Is '{r['name']}' within its limit when the temperature changes?", r["pass"], "work/thermal.json (this run)", r["what"],
                 "temperature change, coefficients and convection coefficient are the manifest's" + _assumed("thermal", sp), value=float(r["value"]), limit=float(r["limit"]), op=op, unit=r["unit"])
        clk("thermal", t0)

    for stage in SOLID_STAGES:
        if stage not in stages:
            continue
        specs = stages[stage]
        limits = [_time_limit(sp.get("time_limit_s", job.get("solid_time_limit_s", SOLID_TIME_LIMIT_S)), "time_limit_s") for sp in specs]
        specs = [{k: v for k, v in sp.items() if k != "time_limit_s"} for sp in specs]          # the checks refuse keys they do not know
        if CK.load(stage, {"specs": specs, "geometry": _file_hashes(specs, base), "versions": _versions()}):
            continue
        t0 = time.time()
        results, good, crashed = [], {}, False
        for spec, limit in zip(specs, limits):
            ts, name = time.time(), _unique(spec.get("name", stage), good)
            try:
                r = _solid_isolated(stage, copy.deepcopy(spec), base, limit)
            except BadJob:
                raise
            except ImportError as e:
                raise BadJob(f"verify: stage {stage!r} needs Netgen and scikit-fem (pip install -e .[cad,fea]): {e}")
            except Exception as e:  # noqa: BLE001 - a solver that dies is a failed requirement, not a missing one
                r, good[name], crashed = {"name": name, "pass": False, "rows": [], "error": repr(e)}, False, True
                _row(rows, f"{stage} check '{name}' runs to an answer [FAILED: {e!r}]", f"Did the {stage} check of {name} finish?", False, f"work/{stage}.json (this run)", f"solid_{stage}")
            else:
                good[name] = _solid_rows(rows, stage, name, r)
            results.append({**(r if isinstance(r, dict) else {"returned": repr(r)}), "name": name, "seconds": round(time.time() - ts, 2)})
        _dump(os.path.join(work, stage + ".json"), results)
        files.append(stage + ".json")
        summary[stage] = good
        clk(stage, t0)
        if not crashed:          # a crash may be passing (memory), so it is tried again next time
            CK.save()

    ran = []
    for spec in stages.get("run", []):     # any other PHLASMA verb, run for real; each of its checks becomes a row
        t0 = time.time()
        name = _unique(spec.get("name", spec["verb"]), ran)
        ran.append(name)
        sub = os.path.join(work, name.replace(" ", "_"))
        os.makedirs(sub, exist_ok=True)
        from ..core.jobs import load_job
        label = spec.get("name", spec["verb"])
        try:
            mod = __import__(f"phlasma.{spec['module']}.verbs", fromlist=["VERBS"])
            fn = mod.VERBS[spec["verb"]]
        except (ImportError, KeyError) as e:
            raise BadJob(f"verify: run '{label}': no verb {spec['module']} {spec['verb']} ({e})") from None
        j = load_job(os.path.join(base, spec["job"]))
        j.setdefault("_dir", os.path.dirname(os.path.join(base, spec["job"])))
        j.update(spec.get("set", {}))
        if getattr(fn, "SCHEMA", None) is not None:          # the same gate run_verb applies: this call goes round it
            import jsonschema
            try:
                jsonschema.validate(j, fn.SCHEMA)
            except jsonschema.ValidationError as e:
                raise BadJob(f"verify: run '{label}': schema: {e.message} at {list(e.absolute_path)}") from None
        r = fn(j, sub, log)
        if not r.get("checks"):
            raise BadJob(f"verify: run '{label}': {spec['module']} {spec['verb']} returned no checks, so it proves nothing here")
        if (spec["module"], spec["verb"]) == ("cad", "solid_fea") and "factor_of_safety" not in r["checks"]:       # equilibrium says that the solver worked, not that the part holds
            raise BadJob(f"verify: run '{label}': solid_fea was asked for no safety factor, so nothing here says whether the part holds: give min_factor_of_safety and a material with a yield")
        for x in not_checked(r):                          # run_verb would print these in run.json; the record has to carry them too
            not_covered.append(f"Not checked by '{label}' ({x['check']}): {x['why']}")
        _dump(os.path.join(work, name + ".checks.json"), r.get("checks", {}))
        files.append(name + ".checks.json")
        openby = _open(spec, r["checks"], label, not_covered)
        for chk, c in r.get("checks", {}).items():
            if chk in openby:
                continue
            _row(rows, f"{name}: check '{chk}' passes", f"Does '{chk}' pass?", bool(c.get("pass")), f"work/{name}.checks.json (this run)",
                 spec.get("method", f"phlasma {spec['module']} {spec['verb']}"), spec.get("assumes"))
        clk("run_" + name, t0)

    for extra in job.get("recorded", []):   # results from a run elsewhere (tower, Spark): shown as imported, with where they came from, not re-run
        v = {"kind": "imported", "value": float(extra["value"]), "limit": float(extra["limit"]), "op": extra.get("op", "<="), "unit": extra.get("unit", ""),
             "from": extra["from"], "this_run": False, "method": extra.get("method", "recorded result")}
        rows.append({"id": f"R{len(rows) + 1}", "text": extra["text"], "source": "recorded", "plain": extra.get("plain", extra["text"]), "verify": v})

    for extra in job.get("requirements", []):
        extra = {**extra, "id": f"R{len(rows) + 1}"}
        if isinstance(extra.get("verify"), dict) and extra["verify"].get("kind") == "imported":       # typed by hand: only a stage above may say that this run produced it
            extra["verify"] = {**extra["verify"], "this_run": False}
        rows.append(extra)
    if not rows:
        raise BadJob("verify: the stages produced no requirement at all")
    log("verify_stage", stage="seal", rows=len(rows))
    t0 = time.time()
    ej = {"design": {"name": job.get("name", (mech.name if mech else "machine")), "revision": job.get("revision", "r1"), "date": time.strftime("%Y-%m-%d"),
                     "note": "simulation only; nothing built, tested or ordered"},
          "data_class": job.get("data_class", "public-unclassified"), "requirements": rows, "inputs": files, "not_covered": not_covered}
    _dump(os.path.join(work, "evidence.job.json"), ej)
    rec = Ev.build(ej, work, Jg.Calibration())
    rp = os.path.join(work, "evidence_record.json")
    _dump(rp, rec)
    s1 = run_verb("assure", "seal", Av.seal, {"record": rp, "signer": job.get("signer", "phlasma"), "_dir": out}, os.path.join(out, "seal"), echo=False)
    sealed = os.path.join(out, "seal", "sealed_record.json")
    v1 = run_verb("assure", "verify", Av.verify, {"record": sealed, "base": work, "rerun": True, "_dir": out}, os.path.join(out, "verify"), echo=False)
    r1 = run_verb("assure", "report", Av.report, {"record": sealed, "base": work, "_dir": out}, os.path.join(out, "report"), echo=False)
    from .explain import explain_record
    md = explain_record(rec)
    drove = json.load(open(os.path.join(work, "drives.json"))) if os.path.exists(os.path.join(work, "drives.json")) else []      # from the file, so a stage replayed from the cache keeps its warnings
    items = [m for r in drove for m in r.get("maintenance", [])]
    warned = [r["warning"] for r in drove if r.get("warning")]
    if items:      # a margin that holds only while something is kept up is a requirement on the owner, so it is written down
        md += "\n## Lubrication and maintenance this design depends on\n\n" + "\n".join(
            f"- **{m['item']}.** {m['why']}. Interval: {m.get('interval', 'not set')}." for m in items) + "\n"
        _dump(os.path.join(out, "maintenance.json"), items)
    if warned:
        md += "\n## Warnings: margins that pass on paper but may not hold\n\n" + "\n".join(f"- {w}." for w in warned) + "\n"
    open(os.path.join(out, "explain.md"), "w").write(md)
    clk("evidence_seal_report", t0)
    _dump(os.path.join(out, "verify_timing.json"), {"seconds": timing, "total": round(sum(timing.values()), 2), "from_cache": CK.hits})
    failed_reqs = [r["id"] for r in rec["requirements"] if r["status"] == "failed"]
    open_reqs = [{"check": "requirements", "why": f"{r['id']} {r['text']!r}: stated, and nothing here measures it"} for r in rec["requirements"] if r["status"] == "unverified"]
    return {"not_checked": [{"check": "stages", "why": x} for x in not_covered if x.startswith("Not checked by")] + open_reqs, "must_check": ["requirements"],
            "outputs": {"sealed_record": sealed, "report": os.path.join(out, "report", "report.html"), "timing": os.path.join(out, "verify_timing.json"), "explain": os.path.join(out, "explain.md")},
            "checks": {"no_requirement_failed": {"pass": not failed_reqs, "failed": [(r["id"], r["text"]) for r in rec["requirements"] if r["status"] == "failed"]},
                       "sealed_and_accepted": {"pass": s1["status"] == "ok" and v1["status"] == "ok" and r1["status"] == "ok"}},
            "metrics": {"requirements": len(rows), "counts": rec["counts"], "record_status": rec["status"], "stage_seconds": timing, "summary": summary, "warnings": warned}}
