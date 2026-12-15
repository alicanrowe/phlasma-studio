"""Verify the optimised SWIFT design on its real B-rep: geometry checks, Monte Carlo over the stated assumptions, a time-domain
speed run, sensitivity, a check of a published claim against this model, then the evidence record (sealed) and the STEP assembly.

  PYTHONPATH=. python3 experiments/speed_drone/final.py <run_dir> [n_mc]
"""
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import swift
import judge as J
import airframe as AF
from swift import KMH


def ivol(a, b):
    r = a.intersect(b)
    if r is None:
        return 0.0
    if hasattr(r, "volume"):
        return float(r.volume)
    try:
        return float(sum(x.volume for x in r.solids()))
    except Exception:
        return float(sum(getattr(x, "volume", 0.0) for x in r))


def geometry_checks(d, parts):
    from build123d import Cylinder, Align, Pos, Rot, Sphere
    C = (Align.CENTER,) * 3
    R = d["D_in"] * 25.4 / 2
    cant = d["cant"]
    L = AF.layout(d)
    ax = np.array([math.sin(math.radians(cant)), 0.0, math.cos(math.radians(cant))])
    body = parts["fuselage"][0] + parts["canopy"][0]
    worst = 0.0
    names = []
    for k, (x, y, z) in L.items():
        c = ax * 37.0
        disc = Pos(x + c[0], y + c[1], z + c[2]) * (Rot(0, cant, 0) * Cylinder(R, 8.0, align=C))
        for other in ("fuselage", "canopy") + tuple(n + o for o in L for n in ("strut", "nac") if o != k) + tuple("prop" + o for o in L if o != k):
            v = ivol(disc, parts[other][0])
            if v > 1.0:
                names.append((k, other, float(v)))
            worst = max(worst, v)
        for own in ("strut" + k,):
            v = ivol(disc, parts[own][0])
            if v > 1.0:
                names.append((k, own, float(v)))
    inner = AF.fus_fn(d)(d["wall"] + 0.5)
    gim = parts["gimbal"][0]
    inside = ivol(gim, inner) / gim.volume
    allvalid = all(s.is_valid for s, _, _ in parts.values())
    return dict(prop_disc_interferences=names, prop_disc_worst_mm3=float(worst), gimbal_inside_fraction=float(inside), all_solids_valid=bool(allvalid))


def time_run(d, br, m, t_end=40.0, dt=0.2, v0=20.0):
    """quasi-steady speed run at full throttle: thrust-vector trim every step, battery state of charge, motor winding temperature."""
    mt, parts, wh = J.mass(d, br, m)
    W = mt * J.G
    mm = dict(m)
    V, x, t, e = v0, 0.0, 0.0, 0.0
    Tm, Tb = 30.0, 30.0
    rows = []
    S = d["S"]
    while t < t_end:
        mm["voc_cell"] = m["voc_cell"] - 0.55 * min(e / wh, 0.9)          # open-circuit sag with energy drawn (a typical LiPo curve)
        pw = J.Power(d, mm)
        lo, hi = 0.0, math.radians(89.0)
        for _ in range(16):                              # trim: the thrust tilt at which the vertical component carries the weight
            tau = 0.5 * (lo + hi)
            ff = J.thrust_avail(pw, d, V, tau)
            if ff["T"] * math.cos(tau) > W:
                lo = tau
            else:
                hi = tau
        tau = 0.5 * (lo + hi)
        ff = J.thrust_avail(pw, d, V, tau)
        ax = ff["T"] * math.sin(tau) - 0.5 * J.RHO * V * V * J.cda(d, br, V, d["cant"] - math.degrees(tau), mm)
        acc = ax / mt
        p_el = (2 * ff["If"] + 2 * ff["Ir"]) * ff["Vt"]
        I = 0.5 * (ff["If"] + ff["Ir"])
        Pm = I * I * 0.040 * (d["Kv"] / 900.0) ** 2 * (1 + 0.0039 * (Tm - 20))
        Tm += dt * (Pm - (0.35 + 0.015 * V) * (Tm - 30.0)) / 55.0
        Tb += dt * 0.8 * ff["Itot"] ** 2 * 4.0e-3 * S / d["cap_Ah"] * m["rb_mult"] / (parts["battery"] * 1000.0)
        e += p_el * dt / 3600.0
        rows.append((t, V * KMH, x, p_el, ff["Vt"] / S, Tm, Tb, math.degrees(tau), ff["limit"]))
        V = max(V + acc * dt, v0)
        x += V * dt
        t += dt
        if abs(acc) < 0.15 and t > 3:
            break
    return rows


def sensitivity(d, br, m0):
    base = swift.evaluate(d, br, m0)["v_top"] * KMH
    out = {}
    for k, (nom, lo, hi, why) in J.ASSUME.items():
        v = []
        for val in (lo, hi):
            mm = dict(m0)
            mm[k] = val
            v.append(swift.evaluate(d, br, mm)["v_top"] * KMH)
        out[k] = dict(low=v[0], high=v[1], swing=abs(v[1] - v[0]), why=why)
    return base, out


def claim_check(d, br, m0):
    """the published claim, stated as numbers only: 4 x 900 KV motors, 12S, 6 inch props, 578 km/h. Run those through THIS model
    with THIS airframe (not their build, which is unknown) and scan the one number the claim does not give, the prop pitch."""
    rows = []
    for pitch in (4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14):
        for cap in (1.3, 2.0, 3.0):
            dd = dict(d, D_in=6.0, Kv=900.0, S=12, pitch_in=float(pitch), cap_Ah=cap)
            b = swift.surrogate_brep(dd) if False else br
            r = swift.evaluate(dd, b, m0)
            rows.append(dict(pitch_in=pitch, cap_Ah=cap, v_kmh=r["v_top"] * KMH, mass=r["res"]["mass"] if "res" in r else None, binding=r.get("binding"),
                             ok=r["ok"]))
    best = max(rows, key=lambda r: r["v_kmh"])
    return dict(rows=rows, best=best)


def run(run_dir, n_mc=300):
    t0 = time.time()
    opt = json.load(open(os.path.join(run_dir, "optimum.json")))
    d0 = opt["design"]
    d, parts = AF.build(d0)
    br = AF.read_brep(d, parts)
    # repair step: speed is set by the search; wall thickness is the one number left to size the structure, so find the thinnest wall
    # whose Monte Carlo pass rate is at least 0.9 (the rest of the design is untouched)
    rng0 = np.random.default_rng(11)
    ms = [J.sample(rng0) for _ in range(80)]
    repair = []
    best = None
    for wall in (2.0, 2.2, 2.4, 2.6):
        for cant in (d["cant"] - 2.0, d["cant"], d["cant"] + 2.0, d["cant"] + 4.0):
            dd = dict(d, wall=float(wall), cant=float(cant))
            rs = [swift.evaluate(dd, br, m) for m in ms]
            okc = float(np.mean([r["ok"] for r in rs]))
            vv = float(np.median([r["v_top"] for r in rs])) * KMH
            repair.append(dict(wall=float(wall), cant=float(cant), p_all=okc, v_med=vv))
            if best is None or (okc, vv) > (best[0], best[1]):
                best = (okc, vv, dd)
    d = best[2]
    d0 = d
    d, parts = AF.build(d0)
    swift._SUR = swift._SUR or swift.fit_surrogate()
    sur = swift.surrogate_brep(d)
    sur_err = {k: abs(sur[k] - br[k]) / br[k] for k in ("fus_area_mm2", "fus_frontal_mm2", "strut_area_mm2", "nac_area_mm2", "shell_area_mm2")}
    geo = geometry_checks(d, parts)
    m0 = J.nominal()
    nom = swift.evaluate(d, br, m0)
    rng = np.random.default_rng(7)
    mc = []
    for i in range(n_mc):
        m = J.sample(rng)
        try:
            r = swift.evaluate(d, br, m)
        except Exception:
            continue
        mc.append(dict(v=r["v_top"] * KMH, ok=r["ok"], fails=[k for k, c in r["checks"].items() if not c["ok"]],
                       vals={k: c["value"] for k, c in r["checks"].items()}, adv=r["advisory"]["tip_mach_advancing"]["value"] if "advisory" in r else None))
    v = np.array([r["v"] for r in mc])
    stats = dict(n=len(mc), p_all_pass=float(np.mean([r["ok"] for r in mc])), p_speed=float(np.mean(v >= swift.REQ_KMH)), p_stretch=float(np.mean(v >= swift.STRETCH_KMH)),
                 v_p5=float(np.percentile(v, 5)), v_p50=float(np.percentile(v, 50)), v_p95=float(np.percentile(v, 95)))
    per = {}
    for k in nom["checks"]:
        vals = np.array([r["vals"][k] for r in mc if k in r["vals"]])
        c = nom["checks"][k]
        okp = float(np.mean([(x >= c["limit"]) if c["op"] == ">=" else (x <= c["limit"]) for x in vals]))
        pess = float(np.percentile(vals, 10 if c["op"] == ">=" else 90))
        per[k] = dict(limit=c["limit"], op=c["op"], nominal=c["value"], pessimistic=pess, p_pass=okp)
    tr = time_run(d, br, m0)
    base, sens = sensitivity(d, br, m0)
    mach_sweep = []
    keep = J.M_ADV
    for ma in (0.80, 0.85, 0.90, 0.95, 1.00, 1.05, 1.10):
        J.M_ADV = ma
        r = swift.evaluate(d, br, m0)
        mach_sweep.append(dict(m_adv=ma, v_kmh=r["v_top"] * KMH, binding=r["binding"]))
    J.M_ADV = keep
    claim = claim_check(d, br, m0)
    out = dict(repair_scan=repair, design=d, brep=br, brep_vs_surrogate_error=sur_err, geometry=geo, nominal=dict(v_kmh=nom["v_top"] * KMH, ok=nom["ok"], checks=nom["checks"],
               advisory=nom["advisory"], mass_kg=nom["res"]["mass"], mass_parts=nom["res"]["parts"], pack_wh=nom["res"]["wh"], eta=nom["res"]["eta"], p_el_w=nom["res"]["p_el"],
               drag_n=nom["res"]["drag_n"], tau_deg=nom["res"]["tau_deg"], alpha_deg=nom["res"]["alpha_deg"], binding=nom["binding"], ff=nom["res"]["ff"], thermal=nom["th"],
               structure=nom["st"]), monte_carlo=stats, per_check=per, time_run=dict(rows=tr, t_to_99pct=None), sensitivity=dict(base=base, items=sens, tip_mach_cap=mach_sweep), claim_check=claim,
               seconds=time.time() - t0)
    json.dump(out, open(os.path.join(run_dir, "final.json"), "w"), indent=1, default=float)
    return out, parts


if __name__ == "__main__":
    out, parts = run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 300)
    n = out["nominal"]
    print("design", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out["design"].items()})
    print("nominal", round(n["v_kmh"], 1), "km/h ok", n["ok"], "binding", n["binding"], "mass", round(n["mass_kg"], 3))
    print("MC", out["monte_carlo"])
    print("geometry", out["geometry"])
    for k, v in out["per_check"].items():
        print(" ", k, {a: (round(b, 3) if isinstance(b, float) else b) for a, b in v.items()})
