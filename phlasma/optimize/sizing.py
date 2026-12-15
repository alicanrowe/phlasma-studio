"""Joint sizing from loads: pick the cheapest library actuator and the smallest standard shaft that pass the "shaft" gates.

Inputs are loads, never part names. The part library (phlasma/robot/library) is searched, so a new actuator added to the
library is considered automatically. Gates come from spec.py (family "shaft"), so a design can tighten them, or loosen
them only with a written reason. Nothing is estimated silently: confidence of the picked actuator is reported, and a
class-typical part is flagged "confirm at the vendor before ordering" in the result.

Model (hand-checkable, textbook):
  combined static stress  s' = sqrt(s^2 + 3 t^2), s = 32 M / (pi d^3), t = 16 T / (pi d^3);  safety factor = Sy / s'
  tip deflection of a cantilever shaft  d = F L^3 / (3 E I),  I = pi d^4 / 64
Loads are multiplied by `dynamic` (shock factor, default 1.5) before they reach either check.
"""
import json, math

from ..robot import parts as P
from . import spec as S

STD_D_MM = [4, 5, 6, 8, 10, 12, 14, 16, 20, 25, 30, 35, 40, 50]    # preferred shaft diameters
STEELS = {"1045": {"sy_mpa": 530.0, "e_gpa": 205.0}, "4140": {"sy_mpa": 655.0, "e_gpa": 205.0},
          "6061-T6": {"sy_mpa": 240.0, "e_gpa": 69.0}}


def shaft_checks(d_mm, torque_nm, force_n, overhang_mm, material="1045", dynamic=1.5):
    m = STEELS[material]
    T, F = torque_nm * dynamic, force_n * dynamic
    M = F * overhang_mm / 1000.0
    d = d_mm / 1000.0
    sig = 32 * M / (math.pi * d ** 3) / 1e6
    tau = 16 * T / (math.pi * d ** 3) / 1e6
    vm = math.sqrt(sig ** 2 + 3 * tau ** 2)
    I = math.pi * d ** 4 / 64
    defl = F * (overhang_mm / 1000.0) ** 3 / (3 * m["e_gpa"] * 1e9 * I) * 1000.0
    return {"safety_factor": round(m["sy_mpa"] / vm, 3) if vm else float("inf"), "deflection_mm": round(defl, 5),
            "stress_mpa": round(vm, 2)}


def size_joint(loads, gates=None, lib=None, material="1045", dynamic=1.5):
    """loads: {torque_nm (continuous at the joint), peak_torque_nm, speed_rpm, force_n (radial on the shaft), overhang_mm}.
    Returns {"pass", "actuator", "shaft_d_mm", "measured", "gates", "notes"} or pass False with the gate that stops it."""
    gates = gates or S.resolve({"family": "shaft"})["gates"]
    lib = lib or P.library()
    acts = [p for p in P.of_kind(lib, "actuator") if P.usable(p, ("rated_torque_nm", "peak_torque_nm", "max_speed_rpm"))]
    need_t = loads["torque_nm"] * dynamic
    need_pk = loads.get("peak_torque_nm", loads["torque_nm"]) * dynamic
    ok = []
    for a in acts:
        pf = a["perf"]
        if pf["max_speed_rpm"] < loads.get("speed_rpm", 0):
            continue
        marg = pf["rated_torque_nm"] / need_t
        if marg < gates["motor_torque_margin"]["limit"] or pf["peak_torque_nm"] < need_pk:
            continue
        ok.append(a)
    if not ok:
        best = max(acts, key=lambda a: a["perf"]["rated_torque_nm"]) if acts else None
        return {"pass": False, "reason": "no library actuator meets torque margin / peak / speed", "need_nm": round(need_t, 2),
                "strongest_in_library": best and best["id"], "custom_part_spec": P.custom("actuator", loads, "nothing in the library satisfies the loads")}
    a = min(ok, key=lambda p: (p["price_usd"], p["mass_kg"]))
    for d in STD_D_MM:
        sc = shaft_checks(d, loads["torque_nm"], loads.get("force_n", 0.0), loads.get("overhang_mm", 20.0), material, dynamic)
        sc["motor_torque_margin"] = round(a["perf"]["rated_torque_nm"] / need_t, 3)
        ev = S.evaluate(gates, sc)
        if ev["pass"]:
            notes = []
            if a["confidence"] in ("class-typical", "hypothetical", "parsed-unchecked"):
                notes.append(f"actuator {a['id']} is {a['confidence']}: confirm every figure at the vendor before ordering")
            return {"pass": True, "actuator": a["id"], "price_usd": a["price_usd"], "mass_kg": a["mass_kg"], "shaft_d_mm": d,
                    "material": material, "measured": sc, "gates": ev, "notes": notes}
    return {"pass": False, "reason": f"no standard shaft up to {STD_D_MM[-1]} mm passes; shorten the overhang or lower the load",
            "actuator": a["id"]}


def gates_for_study(loads, material="1045", dynamic=1.5, lib=None):
    """Evaluator shape for search.py: params may carry overhang_mm / force_n; returns the gate dict (cost-free)."""
    def run(params, d):
        L = {**loads, **{k: params[k] for k in ("overhang_mm", "force_n", "torque_nm") if k in params}}
        r = size_joint(L, lib=lib, material=material, dynamic=dynamic)
        out = r.get("measured") or {}
        out["price_usd"] = r.get("price_usd")
        json.dump(r, open(d + "/sizing.json", "w"), indent=1, default=str)
        return {k: v for k, v in out.items() if k != "price_usd"}
    return run
