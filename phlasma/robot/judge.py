"""The judge: every check as one row {name, value, limit, op, unit, margin, pass, note, source}, then evidence rows for the sealed record.
Checks come from three places: closed-form structure (gantry.structure_ok, with an independent finite-element cross-check), the
MuJoCo run of the real job (sim.py), and the made-ness of the design (plates cuttable, parts printable, nothing clashes, electrics carry the load).
Rules are non-blocking hints; the physics rows are the verdict."""
import math

from shapely.geometry import Polygon

from . import gantry as Gt
from .gantry import _row

PROCESS = {   # minimum features by process, as multiples of plate thickness or mm; data, so a shop can add its own
    "waterjet": dict(min_hole_t=1.0, hole_edge_t=1.0, web_t=1.0, kerf=1.0),
    "laser": dict(min_hole_t=1.0, hole_edge_t=1.0, web_t=1.0, kerf=0.3),
    "cnc_router": dict(min_hole_t=1.0, hole_edge_t=1.0, web_t=1.0, kerf=6.0),
    "plasma": dict(min_hole_t=1.5, hole_edge_t=1.5, web_t=1.5, kerf=1.5),
}


def plate_checks(model, spec, sheet):
    rows = []
    procs = [p for p in spec["fab"]["processes"] if p in PROCESS] or ["waterjet"]
    pr = PROCESS[procs[0]]
    for p in model.parts:
        if p.kind != "plate" or p.meta.get("custom") is not True:
            continue
        t = p.thick
        g = p.poly
        holes = [Polygon(r) for pg in getattr(g, "geoms", [g]) for r in pg.interiors]
        ext = g.exterior if g.geom_type == "Polygon" else g.geoms[0].exterior
        smallest = min([min(h.bounds[2] - h.bounds[0], h.bounds[3] - h.bounds[1]) for h in holes] or [1e9])
        edge = min([ext.distance(h) for h in holes] or [1e9])
        web = min([a.distance(b) for i, a in enumerate(holes) for b in holes[i + 1:]] or [1e9])
        x0, y0, x1, y1 = g.bounds
        rows += [
            _row(f"{p.name}:hole_diameter", smallest if smallest < 1e8 else 99, pr["min_hole_t"] * t, ">=", "mm"),
            _row(f"{p.name}:hole_to_edge", edge if edge < 1e8 else 99, pr["hole_edge_t"] * t, ">=", "mm"),
            _row(f"{p.name}:web_between_holes", web if web < 1e8 else 99, pr["web_t"] * t, ">=", "mm"),
            _row(f"{p.name}:fits_stock_sheet", max(x1 - x0, y1 - y0), max(sheet), "<=", "mm"),
        ]
    return rows, procs[0]


def printed_checks(model, spec, info):
    rows = []
    bed = spec["fab"].get("printer_bed_mm")
    for nm in info["printed"]:
        p = model.get(nm)
        m = p.mesh()
        ext = sorted(m.bounds[1] - m.bounds[0])
        rows.append(_row(f"{nm}:fits_printer", ext[2], max(bed[:2]) if bed else 0, "<=", "mm"))
        import numpy as np
        n = m.face_normals
        down = n[:, 2] < -0.707                                          # steeper than 45 degrees overhang
        frac = float(m.area_faces[down].sum() / m.area) if len(n) else 0
        rows.append(_row(f"{nm}:overhang_area_fraction", frac, 0.25, "<=", "fraction", "print flat on its largest face; supports where it exceeds this"))
    return rows


def judge(design, spec, model, info, sim, energy, bom):
    from phlasma.cad import checks as Ck
    d, st, dr, el = design["derived"], design["structure"], design["drives"], design["electronics"]
    a = d["accuracy_mm"]
    rows = [dict(r, group="structure", source="closed form (+ finite-element cross-check)") for r in design["structure_checks"]]
    for ax in "XYZ":
        r = dr[ax]
        rows.append(dict(_row(f"motor_margin_{ax}", r["margin"], r["required_margin"], ">=", "x", "available torque on the datasheet curve / needed, at the design speed"), group="drives", source="datasheet curve" + (" (assumed curve)" if r.get("curve_assumed") else "")))
    rows.append(dict(_row("z_self_locking", 1.0 if dr["Z"]["self_locking"] else 0.0, 1.0, ">=", "bool", "the tool head must not drop when power is off"), group="drives", source="screw friction"))
    rows.append(dict(_row("z_screw_buckling", dr["Z"]["buckling_load_n"] / (3.0 * dr["Z"]["force_n"]), 1.0, ">=", "x", "Euler, pinned ends, safety 3"), group="drives", source="closed form"))
    rows.append(dict(_row("belt_working_load_X", dr["X"]["belt_tension_n"] * Gt.SF_BELT, pk_wl(design, "belt_x"), "<=", "N"), group="drives", source="datasheet"))
    rows.append(dict(_row("belt_working_load_Y", dr["Y"]["belt_tension_n"] * Gt.SF_BELT, pk_wl(design, "belt_y"), "<=", "N"), group="drives", source="datasheet"))
    rows.append(dict(_row("motor_clears_ground", (design["pick"]["rail"]["perf"]["h_mm"] - 8) - design["pick"]["motors"]["X"]["perf"]["frame_mm"] / 2, 0.0, ">=", "mm"), group="geometry", source="CAD"))
    # sim
    tw = sim["work_tracking_error_mm"]
    rows += [
        dict(_row("sim_tracking_error_work", max(tw), a / 2, "<=", "mm", "worst axis while the tool is working"), group="sim", source="MuJoCo run of the whole pass"),
        dict(_row("sim_force_vs_motor_curve", max(sim["force_ratio_max"]), 0.85, "<=", "ratio", "commanded force / force the motor curve allows at that speed (worst axis)"), group="sim", source="MuJoCo run of the whole pass"),
        dict(_row("sim_returns_home", max(sim["final_error_mm"]), 1.0, "<=", "mm"), group="sim", source="MuJoCo run of the whole pass"),
        dict(_row("pass_time", sim["duration_s"] / 60.0, spec["time_budget_min"], "<=", "min"), group="task", source="MuJoCo run of the whole pass"),
        dict(_row("rows_done", sim["rows"], d["n_rows"], ">=", "rows"), group="task", source="MuJoCo run of the whole pass"),
    ]
    if d["vol_day_l"]:
        rows.append(dict(_row("water_depth", sim["depth_l_per_m2"], 0.95 * spec["water"]["l_per_m2_day"], ">=", "L/m2", "water delivered over the rows / bed area"), group="task", source="sim x pump or valve flow"))
        rows.append(dict(_row("water_flow", design["water"]["delivered_lpm"], d["q_need_lpm"], ">=", "L/min"), group="task", source="datasheet"))
    # geometry
    ifr = Ck.interference(model)
    rows.append(dict(_row("no_part_clashes", len(ifr["overlaps"]), 0, "<=", "overlaps", "exact solid overlap volume over every pair"), group="geometry", source="OpenCascade/manifold exact booleans"))
    prow, proc = plate_checks(model, spec, (1220.0, 2440.0))
    rows += [dict(r, group="manufacturing", source=f"{proc} minimum features (data in judge.PROCESS)") for r in prow]
    rows += [dict(r, group="manufacturing", source="mesh") for r in printed_checks(model, spec, info)]
    from phlasma.cad.buildable import load_rules
    from .cad import T_PLATE
    stock = [x * 25.4 for x in load_rules()["sheet"]["stock_in"]["6061"]]
    rows.append(dict(_row("plate_stock_thickness", min(abs(T_PLATE - x) for x in stock), 0.25, "<=", "mm", "distance to the nearest stock thickness of 6061"), group="manufacturing", source="phlasma/cad/buildable_rules.json"))
    # electrics
    ps, bd = el["psu"], el["board"]
    rows.append(dict(_row("psu_headroom", ps["perf"]["power_w"], 1.3 * el["p_peak_w"], ">=", "W"), group="electrics", source="datasheet"))
    rows.append(dict(_row("board_axes", bd["perf"]["axes"], 4, ">=", "axes"), group="electrics", source="datasheet"))
    need_i = max(design["pick"]["motors"][x]["perf"]["rated_current_a"] for x in "XYZ")
    rows.append(dict(_row("board_current", bd["perf"]["current_a_per_axis"], 0.9 * need_i, ">=", "A"), group="electrics", source="datasheet"))
    if energy.get("source") == "solar":
        b = energy["battery"]
        rows.append(dict(_row("battery_c_rate", b["c_used"], design["_lib"][b["battery"]]["perf"]["c_cont"], "<=", "C"), group="electrics", source="datasheet"))
        rows.append(dict(_row("autonomy_days", energy["autonomy_days_achieved"], spec["power"]["autonomy_days"], ">=", "days"), group="electrics", source="sim energy"))
    rows.append(dict(_row("unresolved_custom_parts", len(bom["custom_unresolved"]), 0, "<=", "parts", "a part nothing in the data set satisfies must be sourced to spec"), group="parts", source="data set"))
    if spec.get("budget_usd"):
        rows.append(dict(_row("budget", bom["total_usd_range"][1], spec["budget_usd"], "<=", "USD", "top of the estimate range"), group="cost", source="BOM estimate"))
    return rows


def pk_wl(design, key):
    return design["pick"][key]["perf"]["working_load_n"]


def evidence_rows(rows, spec, bom, sim_file="design/judge.json"):
    """one requirement per judged row (imported from this run's judge.json), plus the gaps that stay open on purpose."""
    out = []
    for i, r in enumerate(rows, 1):
        out.append({"id": f"R{i}", "text": f"{r['name'].replace('_', ' ')} ({r['group']})", "source": r["source"],
                    "verify": {"kind": "imported", "value": r["value"], "limit": r["limit"], "op": r["op"], "unit": r["unit"], "from": sim_file}})
    n = len(out)
    out.append({"id": f"R{n + 1}", "text": "Each bought part exists at a vendor with the stated performance, price and stock (checked at the vendor by a person)", "source": "bom.csv",
                "verify": {"kind": "none", "why": f"{bom['vendor_checked_lines']} of {bom['lines']} lines are vendor-checked; the rest carry class-typical or parsed data"}})
    out.append({"id": f"R{n + 2}", "text": "The assembled robot works in the field", "source": "decision: software only",
                "verify": {"kind": "none", "why": "nothing is built or bench tested; the physics model is validated against published data only (see calibration in this record)"}})
    return out
