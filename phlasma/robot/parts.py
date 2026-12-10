"""The open parts data set. A part is a dict of what it DOES (performance), never a hard-coded model number the generator
depends on. Anything that satisfies the numbers is a candidate: a real vendor part, a part parsed from a datasheet, a
hypothetical future technology someone typed in, or a custom part made for the job.

    {"id": "...", "kind": "motor|battery|solar|profile|belt|leadscrew|wheel|pump|valve|board|psu|sensor|...",
     "name": "...", "mass_kg": .., "price_usd": .., "vendor": "..." | null, "source": "datasheet url | where the numbers came from",
     "confidence": "vendor-checked" | "datasheet" | "class-typical" | "parsed-unchecked" | "hypothetical",
     "perf": {kind specific numbers, see KINDS}}

Data sets are folders or files of JSON (or CSV with a column map). PHLASMA ships a small seed set (library/); a person adds
more with `phlasma robot parts add file.json` or --parts in a job; nothing in the generator names a part. When nothing in the
set satisfies a need the generator writes a sourcing spec ("custom part") instead of failing.
When new data arrives (a better cell, a stronger motor) `phlasma robot rejudge` re-picks and re-judges older designs."""
import csv
import glob
import json
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "library")
CONFIDENCE = ["hypothetical", "parsed-unchecked", "class-typical", "datasheet", "vendor-checked"]

# what each kind must say about itself (perf keys). Extra keys are kept; a missing required key makes the part unusable for that need.
KINDS = {
    "motor": ["torque_curve_nm_rpm", "mass_kg", "frame_mm", "bolt_pitch_mm", "pilot_d_mm", "shaft_d_mm", "length_mm", "rated_current_a", "voltage_v", "rotor_inertia_kgcm2"],
    "battery": ["specific_energy_wh_kg", "voltage_v", "c_cont", "usable_fraction", "cycles"],
    "solar": ["power_density_w_m2", "voltage_v"],
    "profile": ["geometry", "area_mm2", "ix_mm4", "iy_mm4", "mass_kg_m", "e_gpa", "yield_mpa"],
    "belt": ["pitch_mm", "width_mm", "working_load_n"],
    "leadscrew": ["lead_mm", "diameter_mm", "friction_mu", "max_axial_n", "mass_kg_m"],
    "wheel": ["load_n", "diameter_mm", "friction_roll"],
    "pump": ["flow_lpm", "pressure_kpa", "power_w", "voltage_v"],
    "valve": ["flow_lpm", "voltage_v", "power_w", "max_kpa"],
    "board": ["axes", "current_a_per_axis", "voltage_min_v", "voltage_max_v", "idle_w"],
    "psu": ["power_w", "voltage_v"],
    "actuator": ["rated_torque_nm", "peak_torque_nm", "max_speed_rpm", "kt_nm_per_a", "phase_resistance_ohm", "backlash_arcmin", "torsional_stiffness_nm_rad", "voltage_v", "diameter_mm", "length_mm", "bolt_circle_mm", "pilot_d_mm"],
}


class PartsError(ValueError):
    pass


def _tube(g):
    w, h, t = g["w"], g["h"], g["t"]
    a = w * h - (w - 2 * t) * (h - 2 * t)
    ix = (w * h ** 3 - (w - 2 * t) * (h - 2 * t) ** 3) / 12.0          # about the horizontal axis (bends under vertical load), h is the height
    iy = (h * w ** 3 - (h - 2 * t) * (w - 2 * t) ** 3) / 12.0
    return a, ix, iy


def expand(p):
    """fill derived numbers of parts that carry exact geometry (rectangular tube) so I and A are never typed in by hand."""
    p = json.loads(json.dumps(p))
    perf = p.setdefault("perf", {})
    g = perf.get("geometry")
    if p["kind"] == "profile" and g and g.get("type") == "rect_tube":
        a, ix, iy = _tube(g)
        perf.setdefault("area_mm2", a), perf.setdefault("ix_mm4", ix), perf.setdefault("iy_mm4", iy)
        perf.setdefault("mass_kg_m", a * 1e-6 * perf.get("density_kg_m3", 2700.0))
        perf.setdefault("e_gpa", 69.0), perf.setdefault("yield_mpa", 215.0)
        perf.setdefault("w_mm", g["w"]), perf.setdefault("h_mm", g["h"])
    return p


def _check(p):
    miss = [k for k in ("id", "kind") if k not in p]
    if miss:
        raise PartsError(f"part missing {miss}: {p}")
    p.setdefault("confidence", "parsed-unchecked")
    if p["confidence"] not in CONFIDENCE:
        raise PartsError(f"{p['id']}: confidence must be one of {CONFIDENCE}")
    p.setdefault("price_usd", None), p.setdefault("vendor", None), p.setdefault("source", "not stated"), p.setdefault("mass_kg", None)
    return p


def load_file(path, colmap=None):
    if path.endswith(".csv"):
        return load_csv(path, colmap)
    with open(path) as f:
        d = json.load(f)
    items = d["parts"] if isinstance(d, dict) and "parts" in d else d
    return [_check(expand(p)) for p in items]


def load_csv(path, colmap=None):
    """vendor export -> parts. Columns: id, kind, name, price_usd, mass_kg, vendor, source, plus any number of perf columns written
    perf.<key> (numbers) ; a curve is 'rpm:Nm;rpm:Nm'. colmap renames vendor columns to ours."""
    out = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            row = {(colmap or {}).get(k, k): v for k, v in row.items()}
            p = {"perf": {}}
            for k, v in row.items():
                if v in ("", None):
                    continue
                if k.startswith("perf."):
                    key = k[5:]
                    if key.endswith("curve_nm_rpm"):
                        p["perf"][key] = [[float(a), float(b)] for a, b in (pt.split(":") for pt in v.split(";"))]
                    else:
                        try:
                            p["perf"][key] = float(v)
                        except ValueError:
                            p["perf"][key] = v
                elif k in ("price_usd", "mass_kg"):
                    p[k] = float(v)
                else:
                    p[k] = v
            out.append(_check(expand(p)))
    return out


def library(extra=()):
    """seed set + any folders/files given; later entries with the same id replace earlier ones (new data wins)."""
    parts = {}
    for path in sorted(glob.glob(os.path.join(LIB, "*.json"))):
        for p in load_file(path):
            parts[p["id"]] = p
    for e in extra or ():
        files = sorted(glob.glob(os.path.join(e, "*.json")) + glob.glob(os.path.join(e, "*.csv"))) if os.path.isdir(e) else [e]
        for path in files:
            for p in load_file(path):
                parts[p["id"]] = p
    return parts


def of_kind(lib, kind):
    return [p for p in lib.values() if p["kind"] == kind]


def usable(p, need=()):
    return all(k in p["perf"] for k in need)


def torque_at(p, rpm):
    """continuous torque (N m) at motor speed from the datasheet curve (linear between points, zero past the last point)."""
    c = p["perf"]["torque_curve_nm_rpm"]
    if rpm <= c[0][0]:
        return c[0][1]
    for (r0, t0), (r1, t1) in zip(c, c[1:]):
        if rpm <= r1:
            return t0 + (t1 - t0) * (rpm - r0) / (r1 - r0)
    return 0.0


def curve_from_holding(t_hold, corner_rpm=300.0, rpm_max=1500.0, fall=0.9, n=7):
    """no curve on the datasheet? a flat-then-falling stepper curve from the holding torque, marked assumed so the judge asks for more margin."""
    pts, r = [[0.0, 0.0]], corner_rpm
    pts[0] = [0.0, t_hold]
    for i in range(n):
        rr = corner_rpm * (rpm_max / corner_rpm) ** (i / (n - 1)) if i else corner_rpm
        pts.append([round(rr, 1), round(t_hold * min(1.0, (corner_rpm / rr) ** fall), 4)])
    return pts


# ------------------------------------------------------------------ datasheet text -> part
_NUM = r"([-+]?\d+(?:[.,]\d+)?)"
_FIELDS = {
    "holding_torque_nm": [rf"holding torque[^0-9\-+]*{_NUM}\s*(n\s*[·.*]?\s*m|nm|n-m|kg\s*[·.*-]?\s*cm|oz\s*[·.*-]?\s*in|mn\s*[·.*]?\s*m)"],
    "rated_current_a": [rf"(?:rated |phase |rated phase )?current[^0-9\-+]*{_NUM}\s*a\b"],
    "voltage_v": [rf"(?:rated |supply |nominal )?voltage[^0-9\-+]*{_NUM}\s*v\b"],
    "mass_kg": [rf"(?:weight|mass)[^0-9\-+]*{_NUM}\s*(kg|g|lb)"],
    "length_mm": [rf"(?:body )?length[^0-9\-+]*{_NUM}\s*mm"],
    "specific_energy_wh_kg": [rf"(?:specific energy|energy density|gravimetric)[^0-9\-+]*{_NUM}\s*wh\s*/\s*kg"],
    "c_cont": [rf"(?:continuous discharge|c-rate|c rate)[^0-9\-+]*{_NUM}\s*c\b"],
}


def parse_datasheet_text(text, kind, pid=None):
    """pull the numbers a datasheet states out of pasted text. Everything is marked parsed-unchecked: a person confirms the part before it is ordered."""
    t = text.lower().replace(",", ".")
    perf, found = {}, {}
    for key, pats in _FIELDS.items():
        for pat in pats:
            m = re.search(pat, t)
            if m:
                v = float(m.group(1))
                u = (m.group(2) if m.lastindex and m.lastindex >= 2 else "") or ""
                u = re.sub(r"\s+", "", u)
                if key == "holding_torque_nm":
                    v = v * {"nm": 1, "n·m": 1, "n-m": 1, "n.m": 1, "n*m": 1, "kg·cm": 0.0980665, "kg.cm": 0.0980665, "kg*cm": 0.0980665, "kg-cm": 0.0980665,
                             "oz·in": 0.00706155, "oz.in": 0.00706155, "oz-in": 0.00706155, "oz*in": 0.00706155, "mn·m": 0.001, "mn.m": 0.001}.get(u, 1.0)
                if key == "mass_kg":
                    v = v * {"kg": 1.0, "g": 0.001, "lb": 0.45359}.get(u, 1.0)
                perf[key] = round(v, 5)
                found[key] = m.group(0).strip()
                break
    p = {"id": pid or f"parsed-{kind}-{abs(hash(text)) % 10 ** 6}", "kind": kind, "name": pid or "parsed from datasheet text",
         "source": "pasted datasheet text", "confidence": "parsed-unchecked", "perf": {}, "_parsed_from": found}
    if kind == "motor":
        th = perf.pop("holding_torque_nm", None)
        if th:
            p["perf"]["torque_curve_nm_rpm"] = curve_from_holding(th)
            p["perf"]["curve_assumed"] = True
        for k in ("rated_current_a", "voltage_v", "length_mm"):
            if k in perf:
                p["perf"][k] = perf[k]
    else:
        p["perf"].update({k: v for k, v in perf.items() if k not in ("mass_kg",)})
    if "mass_kg" in perf:
        p["mass_kg"] = perf["mass_kg"]
    p["missing"] = [k for k in KINDS.get(kind, []) if k not in p["perf"] and k != "mass_kg"]
    return p


# ------------------------------------------------------------------ selection
def candidates(lib, kind, where=None, key=None):
    """every part of the kind that passes where(part); sorted by key (default: price then mass, unknown prices last)."""
    out = [p for p in of_kind(lib, kind) if (where is None or where(p))]
    key = key or (lambda p: (p["price_usd"] is None, p["price_usd"] or 0.0, p["mass_kg"] or 0.0))
    return sorted(out, key=key)


def custom(kind, need, why):
    """nothing in the set qualifies: a sourcing spec for a part to be bought-to-spec or made. Never silently dropped."""
    return {"id": f"custom-{kind}", "kind": kind, "name": f"custom {kind} (nothing in the parts set satisfies it)", "custom": True,
            "perf": dict(need), "price_usd": None, "mass_kg": None, "vendor": None, "source": why, "confidence": "hypothetical"}
