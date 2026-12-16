"""phlasma cad pour_plan: does a written pour, vent and cure plan hold together? Simulation only, nothing poured.
A CHECK of the plan, not a generator: a failing row is a result (the plan must change), so it is not in the generator contract.

Rows (each is a verify formula row with its source):
  fill time      cavity volume / pour rate, times a margin (default 1.5, my choice), against the mix pot life (an input: it is on the mix datasheet).
  vent back pressure   the air the pour displaces leaves through the vents. Flow equals the pour rate (air is displaced one for one), through
                 sharp-edged orifices: dp = rho_air / 2 x (Q / (Cd A))^2, Cd 0.6 (standard sharp-edged orifice coefficient, Crane TP-410 / Idelchik). The back
                 pressure adds to the form pressure, so it is limited to a fraction (default 5 %, my choice) of the full-head pressure rho g h.
  cure temperature   the mould is kept at or above 10 C (50 F): Smooth-On Forton VF-774 data sheet, a polymer-modified GFRC guideline, used here for the whole class.
  demold age     equivalent age at the reference temperature (ASTM C1074 Arrhenius form, t_e = t exp(Ea/R (1/Tref - 1/T)), Ea 40 kJ/mol as in the
                 heat model of mold.py) must reach 16 h at 16.7 C (62 F): the GRCA 2008 congress paper (continuous mixer) says GFRC needs 16 h, or overnight,
                 at 62 F or above to reach demolding strength. No minimum strength in psi was found, so this is a time rule, not a strength check.
The pressure model is not touched: the mold check already takes the full liquid head, which is right for a flowable mix (a rate-of-rise reduction of
the ACI 347 kind is for stiffer concrete and was not applied).
job: {"name", "cavity_volume_l", "fill_height_mm", "pour_rate_l_min", "mix_pot_life_min", "vent_diameters_mm": [..] or "vent_area_mm2",
      "density_kg_m3" (2100), "fill_margin" (1.5), "max_backpressure_fraction" (0.05), "cure_temperature_c", "demold_after_h", "ea_j_mol" (40000)}"""
import json
import math
import os

from ..core.jobs import BadJob

G = 9.80665
RHO_AIR = 1.2
CD = 0.6
R_GAS = 8.314


def equivalent_age_h(t_h, temp_c, ref_c=16.7, ea=40000.0):
    return t_h * math.exp(ea / R_GAS * (1.0 / (ref_c + 273.15) - 1.0 / (temp_c + 273.15)))


def demold_time_h(temp_c, required_h=16.0, ref_c=16.7, ea=40000.0):
    return required_h / equivalent_age_h(1.0, temp_c, ref_c, ea)


def vent_backpressure_pa(q_l_min, area_mm2):
    q = q_l_min / 1000.0 / 60.0
    a = area_mm2 * 1e-6
    return RHO_AIR / 2.0 * (q / (CD * a)) ** 2


def pour_plan(job, out, log, **opts):
    from . import verify as VF
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("cavity_volume_l", "fill_height_mm", "pour_rate_l_min", "mix_pot_life_min", "cure_temperature_c", "demold_after_h"):
        if k not in req:
            raise BadJob(f"pour_plan: the plan needs {k!r}")
    if "vent_area_mm2" not in req and not req.get("vent_diameters_mm"):
        raise BadJob("pour_plan: the plan needs vents (vent_diameters_mm or vent_area_mm2); a closed cavity cannot take a pour")
    os.makedirs(out, exist_ok=True)
    V, h, Q, pot = (float(req[k]) for k in ("cavity_volume_l", "fill_height_mm", "pour_rate_l_min", "mix_pot_life_min"))
    if min(V, h, Q, pot) <= 0:
        raise BadJob("pour_plan: volume, height, pour rate and pot life must be positive")
    area = float(req["vent_area_mm2"]) if "vent_area_mm2" in req else sum(math.pi * float(d) ** 2 / 4.0 for d in req["vent_diameters_mm"])
    rho = float(req.get("density_kg_m3", 2100.0))
    margin = float(req.get("fill_margin", 1.5))
    frac = float(req.get("max_backpressure_fraction", 0.05))
    Tc, t_dem = float(req["cure_temperature_c"]), float(req["demold_after_h"])
    ea = float(req.get("ea_j_mol", 40000.0))
    t_fill = V / Q
    p_head = rho * G * h / 1000.0 / 1000.0               # kPa
    dp = vent_backpressure_pa(Q, area)
    te = equivalent_age_h(t_dem, Tc, ea=ea)
    earliest = demold_time_h(Tc, ea=ea)
    man = {"name": req.get("name", "pour_plan"), "revision": "r1", "requirements": [], "_dir": out, "stages": {"formulas": [
        {"name": "fill time within the pot life", "expr": f"{pot} / ({t_fill} * {margin})", "limit": 1.0, "op": ">=", "unit": "x",
         "source": f"{V:g} L at {Q:g} L/min = {t_fill:.1f} min, margin {margin:g} (my choice) against a pot life of {pot:g} min (input, from the mix data sheet)"},
        {"name": "vent back pressure against the limit", "expr": f"{frac * p_head * 1000.0} / {dp}", "limit": 1.0, "op": ">=", "unit": "x",
         "source": f"dp = rho_air/2 (Q/(Cd A))^2 = {dp:.1f} Pa for {area:.0f} mm2 of vent at Cd {CD}; limit {frac:g} of the full head {p_head:.1f} kPa (fraction is my choice)"},
        {"name": "cure temperature at or above 10 C", "expr": f"{Tc} / 10.0", "limit": 1.0, "op": ">=", "unit": "x",
         "source": "Smooth-On Forton VF-774 data sheet (50 F minimum, polymer-modified GFRC); used for the whole class"},
        {"name": "demold equivalent age against 16 h at 16.7 C", "expr": f"{te} / 16.0", "limit": 1.0, "op": ">=", "unit": "x",
         "source": f"{t_dem:g} h at {Tc:g} C is {te:.1f} h at 16.7 C (ASTM C1074 Arrhenius, Ea {ea:g} J/mol); GRCA 2008 congress paper: 16 h at 62 F or above for demolding strength"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    rise = h / 1000.0 / (t_fill / 60.0)
    summary = {"requirements": req, "fill_time_min": t_fill, "rise_rate_m_h": rise, "vent_area_mm2": area, "vent_backpressure_pa": dp, "full_head_kpa": p_head,
               "equivalent_age_h": te, "earliest_demold_h": earliest, "record_status": ver["metrics"]["record_status"],
               "plan_passes": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "pour_plan.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "pour_plan.json"), **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"fill_time_min": round(t_fill, 1), "earliest_demold_h": round(earliest, 1), "plan_passes": summary["plan_passes"]}}
