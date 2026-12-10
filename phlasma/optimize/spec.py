"""Per-design specs: each piece declares its own gates; PHLASMA defaults are the fallback.

A gate is {"limit": x, "dir": "max"|"min", "unit": "mm"}: the measured value must be <= limit ("max") or >= limit ("min").
A spec may TIGHTEN a default freely. It may LOOSEN one only with a recorded reason (a slouchy boot shaft is not a fitted
glove). A loosening without a reason is rejected, so a limit is never relaxed just to get a pass.
"""
import copy, json

# defaults by design family. These are the numbers the glove, jacket and shaft work already uses.
DEFAULTS = {
    "glove": {
        "hump_mm": {"limit": 2.0, "dir": "max", "unit": "mm"},
        "seam_gap_p95_mm": {"limit": 1.0, "dir": "max", "unit": "mm"},
        "stretch_p95_pct": {"limit": 3.0, "dir": "max", "unit": "%"},
        "penetration_pct": {"limit": 0.5, "dir": "max", "unit": "%"},
        "clip_overlap_mm": {"limit": 0.5, "dir": "max", "unit": "mm"},
        "orphan_holes": {"limit": 0, "dir": "max", "unit": "count"},
        "knuckle_ease_mm": {"limit": 8.0, "dir": "min", "unit": "mm"},
        "knuckle_ease_max_mm": {"limit": 24.0, "dir": "max", "unit": "mm"},
        "wrist_ease_mm": {"limit": 10.0, "dir": "min", "unit": "mm"},
        "wrist_ease_max_mm": {"limit": 28.0, "dir": "max", "unit": "mm"},
        "donning_margin_mm": {"limit": 0.0, "dir": "min", "unit": "mm"},
    },
    "jacket": {
        "seam_gap_p95_mm": {"limit": 3.0, "dir": "max", "unit": "mm"},
        "stretch_p95_pct": {"limit": 3.0, "dir": "max", "unit": "%"},
        "penetration_pct": {"limit": 0.5, "dir": "max", "unit": "%"},
        "clip_overlap_mm": {"limit": 0.5, "dir": "max", "unit": "mm"},
    },
    "boot": {
        "seam_gap_p95_mm": {"limit": 3.0, "dir": "max", "unit": "mm"},
        "stretch_p95_pct": {"limit": 3.0, "dir": "max", "unit": "%"},
        "penetration_pct": {"limit": 0.5, "dir": "max", "unit": "%"},
        "heel_height_mm": {"limit": 55.0, "dir": "max", "unit": "mm"},
    },
    "shaft": {  # robot drive shaft sizing: loads in, stress and deflection out
        "safety_factor": {"limit": 2.0, "dir": "min", "unit": "x"},
        "deflection_mm": {"limit": 0.05, "dir": "max", "unit": "mm"},
        "motor_torque_margin": {"limit": 1.3, "dir": "min", "unit": "x"},
    },
}


class SpecError(ValueError):
    pass


def _loosens(base, new):
    return new["limit"] > base["limit"] if base["dir"] == "max" else new["limit"] < base["limit"]


def resolve(spec, defaults=DEFAULTS):
    """spec -> {"family", "gates": {name: gate}, "overrides": [{gate, from, to, reason, loosened}]}. Raises SpecError."""
    fam = spec.get("family")
    if fam not in defaults:
        raise SpecError(f"unknown family {fam!r}; known: {sorted(defaults)}")
    gates = copy.deepcopy(defaults[fam])
    rec = []
    for o in spec.get("overrides", []):
        g = o.get("gate")
        if g not in gates and not o.get("new"):
            raise SpecError(f"override of unknown gate {g!r} (add \"new\": true to declare a design-specific gate)")
        base = gates.get(g)
        new = {**(base or {}), **{k: o[k] for k in ("limit", "dir", "unit") if k in o}}
        if "limit" not in new or "dir" not in new:
            raise SpecError(f"gate {g!r} needs limit and dir")
        loosened = bool(base) and _loosens(base, new)
        if loosened and not str(o.get("reason", "")).strip():
            raise SpecError(f"gate {g!r} loosened from {base['limit']} to {new['limit']} without a reason")
        rec.append({"gate": g, "from": base["limit"] if base else None, "to": new["limit"],
                    "reason": o.get("reason", ""), "loosened": loosened})
        gates[g] = new
    for g in spec.get("drop", []):
        raise SpecError(f"gate {g!r}: gates cannot be dropped, only given a reasoned override")
    return {"family": fam, "gates": gates, "overrides": rec}


def margin(gate, value):
    """>= 0 passes. Normalised by the limit so gates in different units add up (limit 0 uses 1)."""
    scale = abs(gate["limit"]) or 1.0
    m = (gate["limit"] - value) if gate["dir"] == "max" else (value - gate["limit"])
    return m / scale


def evaluate(gates, measured):
    """measured: {gate: value}. Missing measurements FAIL (an unmeasured gate is not a pass)."""
    rows, ok = [], True
    for name, g in gates.items():
        if name not in measured or measured[name] is None:
            rows.append({"gate": name, "value": None, "limit": g["limit"], "dir": g["dir"], "margin": None, "pass": False,
                         "note": "not measured"})
            ok = False
            continue
        m = margin(g, float(measured[name]))
        rows.append({"gate": name, "value": float(measured[name]), "limit": g["limit"], "dir": g["dir"],
                     "margin": round(m, 4), "pass": bool(m >= 0)})
        ok &= m >= 0
    return {"pass": bool(ok), "rows": rows}


def load(path):
    with open(path) as f:
        return json.load(f)
