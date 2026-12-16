"""Bench-test calculator for Stinger r14 (see ../BENCH_TESTS.md). Turns two measurements into updated numbers.

Friction (Test 1), give ONE of:
  --mu 0.31                         measured friction coefficient (pull force / normal load)
  --pull-n 9.6 [--normal-n 30]      measured pull force in N at the normal load you used (default 30)
Removal rate (Test 2), give ONE of:
  --um-per-stroke 0.4               depth removed per stroke, already worked out, at the test's own conditions
  --mass-loss-g 0.12 --strokes 200 --contact-width-mm 12.7 --contact-length-mm 12 --test-force-n 10 [--stroke-mm 140]
Output:
  (a) Y stroke drive margin: stinger_r14.verify.json is patched IN MEMORY (stages.drives[3].transmission.extra_force_n =
      [mu x 30 N]) and phlasma.cad.verify.VF.verify runs on the drives stage only (about 40 s, one process).
  (b) cycle time per chisel from tools/cycle_time.py, using the measured rate (HSS factor 1.0: measure on the real steel).
Nothing in the repo is modified. Run from anywhere:  PYTHONPATH=<repo root> python3 tools/bench_calc.py --mu 0.3 ...
  --no-verify skips (a); --no-cycle skips (b).  Simulation arithmetic only; the drive model is the repo's, not a new one."""
import argparse, json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
HONE_N = 30.0                      # design hone force on the 1 in chisel (STAGE_LOADS.md)
REF_W, REF_LC, REF_STROKE = 25.4, 2.0, 140.0   # cycle_time.py reference: 25.4 mm wide, 2 mm bevel in contact, 140 mm stroke
Y_INDEX = 3


def friction_force(a):
    if a.mu is not None:
        mu = a.mu
    elif a.pull_n is not None:
        mu = a.pull_n / a.normal_n
    else:
        return None, None
    return mu, mu * HONE_N


def removal_ref(a):
    """Return (depth per stroke at the test conditions in um, reference um/stroke for cycle_time.py) or (None, None)."""
    if a.um_per_stroke is not None:
        depth, p, s = a.um_per_stroke, None, None
        if a.test_force_n and a.contact_width_mm and a.contact_length_mm:
            p, s = a.test_force_n / (a.contact_width_mm * a.contact_length_mm), a.stroke_mm
    elif a.mass_loss_g is not None:
        need = [a.strokes, a.contact_width_mm, a.contact_length_mm, a.test_force_n]
        if not all(need):
            sys.exit("weigh-in needs --strokes --contact-width-mm --contact-length-mm --test-force-n")
        area = a.contact_width_mm * a.contact_length_mm                 # mm^2 of steel pressed on the stone
        vol_mm3 = a.mass_loss_g / a.density * 1000.0                    # g / (g/cm3) = cm3 = 1000 mm3
        depth = vol_mm3 / area / a.strokes * 1000.0                     # um removed per stroke over the contact patch
        p, s = a.test_force_n / area, a.stroke_mm
    else:
        return None, None
    if p is None:                                                       # rate given with no geometry: take it as the reference rate
        return depth, depth
    # Preston: depth per stroke = Kp x pressure x sliding distance. Scale to the reference (30 N, 25.4 mm wide, 2 mm contact, 140 mm stroke).
    ref = depth * (HONE_N / (REF_W * REF_LC) * REF_STROKE) / (p * s)
    return depth, ref


def drive_margin(f_n):
    from phlasma.cad import verify as VF
    m = json.load(open(os.path.join(PKG, "stinger_r14.verify.json")))
    m["_dir"] = PKG
    m["stages"] = {"drives": m["stages"]["drives"]}
    m["stages"]["drives"][Y_INDEX]["transmission"]["extra_force_n"] = [f_n]
    with tempfile.TemporaryDirectory(prefix="bench_calc_") as out:
        sys.stdout.flush()
        keep, keep2, null = os.dup(1), os.dup(2), os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 1); os.dup2(null, 2)                                         # the CAD kernel prints progress noise from C code too
        try:
            VF.verify(m, out, lambda *a, **k: None)
        finally:
            os.dup2(keep, 1); os.dup2(keep2, 2); os.close(keep); os.close(keep2); os.close(null)
        rows = json.load(open(os.path.join(out, "work", "drives.json")))
    return {r["name"]: r["margin"] for r in rows}


def cycle(ref_um):
    with tempfile.TemporaryDirectory(prefix="bench_cycle_") as cwd:      # cycle_time.py writes cycle_time_result.json to cwd
        r = subprocess.run([sys.executable, os.path.join(HERE, "cycle_time.py"), "--um-per-stroke-ref", f"{ref_um:.6g}", "--hss-factor", "1.0"],
                           cwd=cwd, capture_output=True, text=True, check=True)
    return r.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mu", type=float)
    ap.add_argument("--pull-n", type=float)
    ap.add_argument("--normal-n", type=float, default=30.0)
    ap.add_argument("--um-per-stroke", type=float)
    ap.add_argument("--mass-loss-g", type=float)
    ap.add_argument("--strokes", type=int)
    ap.add_argument("--contact-width-mm", type=float)
    ap.add_argument("--contact-length-mm", type=float)
    ap.add_argument("--test-force-n", type=float)
    ap.add_argument("--stroke-mm", type=float, default=140.0)
    ap.add_argument("--density", type=float, default=8.1, help="g/cm3, M2/PM HSS about 8.1 (default); O1 7.8")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--no-cycle", action="store_true")
    a = ap.parse_args()
    mu, f = friction_force(a)
    depth, ref = removal_ref(a)
    if mu is None and ref is None:
        ap.error("give a friction (--mu or --pull-n) and/or a removal rate (--um-per-stroke or --mass-loss-g ...)")
    if mu is not None:
        print(f"(a) friction: mu {mu:.3f} -> Y stroke friction at {HONE_N:.0f} N hone force = {f:.1f} N (model assumed 6 / 9 / 15 N)")
        if not a.no_verify:
            mg = drive_margin(f)
            for k, v in mg.items():
                print(f"    {k:15s} margin {v:6.2f}  {'OK' if v >= 1.5 else 'LOW (needs 1.5)'}")
            print(f"    Y stroke drive margin with the measured friction: {mg['ystage_stroke']:.2f}x")
    if ref is not None:
        print(f"(b) removal: {depth:.3f} um/stroke at the test conditions -> {ref:.3f} um/stroke at the plan reference (1,000 grit, 30 N, 25.4 mm wide)")
        if not a.no_cycle:
            print(cycle(ref))


if __name__ == "__main__":
    main()
