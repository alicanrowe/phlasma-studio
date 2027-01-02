"""Dimension chains with datum references, in the manner of ASME Y14.5 (the standard itself is not reproduced; the rules used are listed here).

A chain is the signed sum of links along one direction from a datum to a target feature: gap = sum(sign_i * nominal_i). Each link carries one tolerance and the
datum it is measured from:
  size       +-t on a dimension
  position   a position tolerance zone (a diameter, or a width for a slot) with a material-condition modifier. In the stack direction the feature may lie
             +-(zone + bonus) / 2 from true position. bonus is 0 at RFS; at MMC it is the departure of the actual size from maximum material, up to the whole size
             tolerance |LMC - MMC| (the usual worst case)
  form       a flatness or parallelism zone of width f on a locating surface: +-f / 2
  datum_shift  a datum feature referenced at maximum material boundary can float within its size tolerance: +-|LMC - MMC| / 2 (the rule used here for a translation along
             the stack; a rotation of the datum is not modelled)
Results: nominal gap, worst case (sum of the contributions), RSS (each +-contribution read as 3 sigma), the contribution of every link and of every datum, and the
pass/fail against "min_gap" and "max_gap" (absolute) or "limit" (the largest allowed deviation from the nominal gap).
Also: virtual condition and resultant condition of a feature of size (the fixed-gauge conditions): hole  VC = MMC - zone, RC = LMC + zone + ... see virtual_condition.
"""
import math

from ..core.jobs import BadJob


def bonus_tolerance(modifier, mmc, lmc, actual=None):
    """bonus position tolerance for a feature of size: 0 at RFS; at MMC the departure from MMC (if `actual` is None, the worst case |LMC - MMC|); at LMC the departure from LMC"""
    m = str(modifier).upper()
    if m in ("RFS", "", "NONE"):
        return 0.0
    if m == "MMC":
        return abs(lmc - mmc) if actual is None else abs(actual - mmc)
    if m == "LMC":
        return abs(lmc - mmc) if actual is None else abs(actual - lmc)
    raise ValueError(f"unknown modifier {modifier!r}")


def virtual_condition(kind, mmc, zone, modifier="MMC"):
    """the boundary a feature of size at its position tolerance must stay outside (a pin: VC = MMC + zone) or inside (a hole: VC = MMC - zone)"""
    if kind not in ("hole", "pin"):
        raise ValueError("kind is 'hole' or 'pin'")
    return mmc - zone if kind == "hole" else mmc + zone


def _link(l):
    kind = l.get("type", "size")
    for k in ("tol", "zone"):
        v = l.get(k, (l.get("position") or {}).get(k))
        if v is not None and not (math.isfinite(float(v)) and float(v) >= 0):
            raise BadJob(f"tolerance link '{l.get('name', '?')}': {k} = {v} must be zero or more (a tolerance is a width, it has no sign)")
    if not math.isfinite(float(l.get("nominal", 0.0))) or abs(float(l.get("sign", 1.0))) != 1.0:
        raise BadJob(f"tolerance link '{l.get('name', '?')}': nominal must be finite and sign +1 or -1")
    if kind == "size":
        return float(l["tol"])
    if kind == "position":
        p = l["position"] if "position" in l else l
        b = bonus_tolerance(p.get("modifier", "RFS"), p.get("mmc", 0.0), p.get("lmc", 0.0), p.get("actual"))
        return (float(p["zone"]) + b) / 2.0
    if kind == "form":
        return float(l["zone"]) / 2.0
    if kind == "datum_shift":
        return abs(float(l["lmc"]) - float(l["mmc"])) / 2.0
    raise ValueError(f"unknown link type {kind!r}")


def chain_stack(spec):
    links, rows = spec["links"], []
    lims = {k: spec[k] for k in ("limit", "min_gap", "max_gap") if spec.get(k) is not None}
    if not links or not lims:
        raise BadJob(f"stack-up '{spec.get('name', 'chain')}': needs at least one link and one of limit, min_gap or max_gap; without them nothing is checked")
    if not all(math.isfinite(float(v)) for v in lims.values()):
        raise BadJob(f"stack-up '{spec.get('name', 'chain')}': limits must be finite numbers")
    if len(links) > 1 and set(lims) - {"limit"} and not any("sign" in l or float(l.get("nominal", 0.0)) < 0 for l in links):
        raise BadJob(f"stack-up '{spec.get('name', 'chain')}': no link says its sign, so the gap would be the sum of every length. Give sign +1 to what opens the gap and -1 to what fills it (all +1 for an overall length)")
    gap = 0.0
    for l in links:
        t = _link(l)
        gap += float(l.get("sign", 1.0)) * float(l.get("nominal", 0.0))
        rows.append({"name": l["name"], "type": l.get("type", "size"), "datum": l.get("datum", "-"), "contribution": t})
    wc = sum(r["contribution"] for r in rows)
    rss = math.sqrt(sum(r["contribution"] ** 2 for r in rows))
    by_datum = {}
    for r in rows:
        by_datum[r["datum"]] = by_datum.get(r["datum"], 0.0) + r["contribution"]
    lim = spec.get("limit")
    ok = True
    if lim is not None:
        ok = wc <= float(lim)
    if spec.get("min_gap") is not None:
        ok = ok and gap - wc >= float(spec["min_gap"])
    if spec.get("max_gap") is not None:
        ok = ok and gap + wc <= float(spec["max_gap"])
    return {"name": spec.get("name", "chain"), "nominal_gap": gap, "worst_case": wc, "rss": rss, "rss_3sigma_read": True, "links": rows, "by_datum": by_datum,
            "limit": lim if lim is not None else spec.get("max_gap", spec.get("min_gap")), "pass": bool(ok),
            "gap_range_worst": [gap - wc, gap + wc], "gap_range_rss": [gap - rss, gap + rss]}
