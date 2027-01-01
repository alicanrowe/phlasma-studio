"""Every driven joint of the Stinger r14 against its motor's vendor pull-out curve at the speed the firmware actually commands. Simulation only.
SUPERSEDED: a 12 Dec run with r14 masses and currents, kept for its sources. The drives that count are stages.drives of stinger_r14.verify.json.
Run from this folder:  python stinger_r14_drives.py [out.json]
Loads: the Stinger thread's CAD figures (15.91 kg at the real CoM, 30 N hone force at the real tip; see HOLDING_TORQUE.md), proxy-shape masses for the
stages (stinger_r14_motion.py). Vendor data and the sources are in phlasma/cad/vendor.py. Assumed inputs are listed in the report under "assumptions"."""
import json
import math
import sys
from phlasma.cad import friction as F, mates as MT, vendor as V
from phlasma.cad.verbs import _load_mech

ASSUME = {"stroke_friction_mu": 0.3, "stage_rolling_mu": 0.01, "screw_nut_mu": [0.08, 0.15], "radius_of_gyration_mm": 80.0}
CAD_LOADS = [{"part": "cradle", "world_point": [0.0, -159.209, 337.987], "at": {"pitch": 25.0, "zcar": -80.85}, "force": [0.0, 0.0, -156.043]},
             {"part": "cradle", "world_point": [0.0, 24.0, 182.29], "at": {"pitch": 25.0, "zcar": -80.85}, "force": [0.0, 0.0, 30.0]}]
LUMP = [{"part": "cradle", "mass_kg": 15.91, "world_point": [0.0, -159.209, 337.987], "at": {"pitch": 25.0, "zcar": -80.85}, "rg_mm": ASSUME["radius_of_gyration_mm"]}]


def rows_of(mech, joint, profile, loads, parts, lumped, q0, fr=None, n=6):
    return MT.drive_effort(mech, joint, profile, loads, fr or {}, q0, n=n, parts=parts, lumped=lumped)


def speeds(res, scale):
    """per-row output speed from the profile (rows carry value and t): finite difference of value over t"""
    out, rs = [], res["rows"]
    for i, r in enumerate(rs):
        a, b = rs[max(0, i - 1)], rs[min(len(rs) - 1, i + 1)]
        dt = (b["t"] - a["t"]) or 1e-9
        out.append(abs((b["value"] - a["value"]) / dt) * scale)
    return out


def margin_rows(req, avail):
    m = [(a / r if r > 1e-12 else float("inf")) for r, a in zip(req, avail)]
    return min(m)


def main(out):
    mech = _load_mech(json.load(open("stinger_r14_dynamics_cad.job.json")), None)
    rep = {"assumptions": ASSUME, "sources": {k: v["source"] for k, v in V.PULLOUT.items()} | {"NMRV030_40": V.NMRV030_40["source"]}, "drives": {}}
    # ---- pitch: worm, efficiency from the vendor's own table (dynamic 0.60 at 1400 rpm input, static 0.35)
    w = V.NMRV030_40
    fr = F.friction_from_model({"bearings": [{"load_n": 93.0, "bore_mm": 12.0}, {"load_n": 93.0, "bore_mm": 12.0}]})
    res = rows_of(mech, "pitch", {"from": 15.0, "to": 30.0, "accel": 30.0, "vmax": 15.0}, CAD_LOADS, ["worm"], LUMP, {"zcar": -80.85}, fr, n=6)
    ok = [r for r in res["rows"] if "tau" in r]
    sp = speeds({"rows": ok}, 40.0 / 6.0)                                       # output deg/s -> motor rpm: x40 / 360 x 60
    req = {k: [abs(r["tau"]) / (40.0 * e) for r in ok] for k, e in (("dynamic_eff_0.60", w["dynamic_efficiency_1400rpm"]), ("static_eff_0.35", w["static_efficiency"]))}
    av = [V.pullout_nm("23HS30-2804S", s, 1.5) for s in sp]
    rep["drives"]["pitch"] = {"output_peak_nm": res["peak_tau"], "motor_rpm_max": max(sp),
                              "margin_vs_pullout_at_1.5A": {k: round(margin_rows(v, av), 2) for k, v in req.items()},
                              "worm": {"lead_deg": w["lead_angle_deg"], "pitch_dia_mm": round(V.worm_pitch_diameter_mm(), 2),
                                       "mu_implied_dynamic": round(_mu(w["dynamic_efficiency_1400rpm"], w["lead_angle_deg"]), 3), "mu_implied_static": round(_mu(w["static_efficiency"], w["lead_angle_deg"]), 3)},
                              "note": "motor torque = output / (40 x efficiency); the dynamic 0.60 is for 1400 rpm input, the move runs at about 100 rpm, so the truth lies between the two margins"}
    # ---- Z carriage: Tr8x2 screw, NEMA17 at 1.4 A, 15 mm/s (G1 Z F600 = 10 mm/s in the macros, F60 for the press)
    d2 = V.trapezoidal_pitch_diameter_mm(8.0, 2.0)
    selfw = [{"part": p, "self_weight": True} for p in ("zcar", "yoke", "reducer", "worm")]
    res = rows_of(mech, "zcar", {"from": -80.85, "to": -30.85, "accel": 100.0, "vmax": 15.0}, CAD_LOADS + selfw, ["zcar", "yoke", "reducer", "worm"], LUMP, {"pitch": 25.0}, None, n=6)
    ok = [r for r in res["rows"] if "tau" in r]
    sp = speeds({"rows": ok}, 60.0 / 2.0)                                       # mm/s -> rpm on a 2 mm lead
    j_rot = 82e-7
    reqz = {}
    for mu in ASSUME["screw_nut_mu"]:
        reqz[f"nut_mu_{mu}"] = [abs(F.power_screw_torque(abs(r["tau"]), 2.0, d2, mu)) + j_rot * abs((abs(r["inertial"]) / max(abs(r["M"]), 1e-9)) * 2 * math.pi / 0.002) for r in ok]
    av = [V.pullout_nm("17HS19-2004S1", s, 1.4) for s in sp]
    rep["drives"]["zcar"] = {"force_peak_n": res["peak_tau"], "pitch_dia_mm": d2, "motor_rpm_max": max(sp),
                             "margin_vs_pullout_at_1.4A": {k: round(margin_rows(v, av), 2) for k, v in reqz.items()}, "note": "no gas strut credited (100 N in the cfg would cut the load to about a fifth); rotor inertia added"}
    # ---- X: stone shift, Tr8x2 screw, NEMA17 1.2 A, commanded F3000 = 50 mm/s and F3600 = 60 mm/s
    stage = ["xplate", "bed", "stone1000", "stone3000", "stone10000"]
    wt = [{"part": p, "self_weight": False, "force": [0.0, 0.0, 0.0]} for p in stage[:1]]
    for cmd in (50.0, 60.0):
        res = rows_of(mech, "xstage", {"from": -100.0, "to": 100.0, "accel": 800.0, "vmax": cmd}, [], stage, None, {}, None, n=4)
        ok = [r for r in res["rows"] if "tau" in r]
        mass = sum(MT.part_mass_kg(mech, p) for p in stage)
        fx = [abs(r["inertial"]) + ASSUME["stage_rolling_mu"] * mass * 9.80665 for r in ok]
        req = [F.power_screw_torque(f, 2.0, d2, ASSUME["screw_nut_mu"][1]) + j_rot * (800.0e-3 * 2 * math.pi / 0.002) for f in fx]
        sp = speeds({"rows": ok}, 60.0 / 2.0)
        av = [V.pullout_nm("17HS19-2004S1", s, 1.2) for s in sp]
        top = max(sp)
        curve_top = V.PULLOUT["17HS19-2004S1"]["points_rpm_ncm"][-1][0]
        rep["drives"][f"xstage_{int(cmd)}mm_s"] = {"motor_rpm_max": round(top), "required_nm_max": round(max(req), 4), "chart_ends_at_rpm": curve_top,
                                                    "margin_vs_pullout_at_1.2A": round(margin_rows(req, av), 2) if top <= curve_top else "outside the vendor chart (0 assumed past its end)",
                                                    "within_chart": top <= curve_top}
    # ---- Y: honing stroke, GT2 16T motor pulley (32 mm per motor turn), NEMA17 1.4 A, 60 mm/s stroke, 800 mm/s^2
    ymass = [p for p in ("yplate", "xplate", "bed", "stone1000", "stone3000", "stone10000")]
    for mu in (0.2, ASSUME["stroke_friction_mu"], 0.5):
        fh = mu * 30.0
        res = rows_of(mech, "ystage", {"from": -30.0, "to": 30.0, "accel": 800.0, "vmax": 60.0}, [], ymass, None, {}, None, n=4)
        ok = [r for r in res["rows"] if "tau" in r]
        r_m = 40.0 / (2 * math.pi) / 1000.0
        req = [(abs(r["inertial"]) + fh + ASSUME["stage_rolling_mu"] * sum(MT.part_mass_kg(mech, p) for p in ymass) * 9.80665) * r_m + j_rot * (0.8 / r_m) for r in ok]
        sp = speeds({"rows": ok}, 60.0 / 40.0)
        av = [V.pullout_nm("17HS19-2004S1", s, 1.4) for s in sp]
        rep["drives"][f"ystage_mu_{mu}"] = {"motor_rpm_max": round(max(sp)), "required_nm_max": round(max(req), 4), "margin_vs_pullout_at_1.4A": round(margin_rows(req, av), 2)}
    # ---- Geneva index: crank through the 5.18:1 gearbox, 60 deg/s, 120 deg/s^2, drum proxy inertia through the Geneva (mimic)
    res = rows_of(mech, "crank", {"from": 0.0, "to": 360.0, "accel": 120.0, "vmax": 60.0}, [], ["drum", "crank"], None, {}, None, n=12)
    ok = [r for r in res["rows"] if "tau" in r]
    sp = speeds({"rows": ok}, 1.0 / 6.0)                                          # crank deg/s -> rpm at the gearbox output
    req = [abs(r["tau"]) for r in ok]
    av = [V.pullout_nm("17HS15-1684S-PG5", s, 1.2) for s in sp]
    rep["drives"]["geneva_crank"] = {"output_peak_nm": round(max(req), 4), "gearbox_max_nm": V.PULLOUT["17HS15-1684S-PG5"]["max_ncm"] / 100.0, "margin_vs_pullout_at_1.2A": round(margin_rows(req, av), 2),
                                     "note": "drum is the proxy shape (6.7 kg), balanced about its axis is assumed: the real laminated drum, the lock disc and drag are not in it"}
    json.dump(rep, open(out, "w"), indent=1, default=float)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "note"} for k, v in rep["drives"].items()}, indent=1, default=float))


def _mu(eta, lead):
    lo, hi = 0.0, 0.5
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if F.worm_efficiency(lead, mid) > eta else (lo, mid)
    return mid


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "reports/stinger_r14_drives.json")
