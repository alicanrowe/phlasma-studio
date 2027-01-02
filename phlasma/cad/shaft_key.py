"""Requirements in, a verified parallel key joint out: shaft diameter, torque, hub length, materials -> key size and length, with shear and crushing rows.
Requirements (JSON): shaft_diameter_mm (6 to 58), torque_nm (steady; peak if known), hub_length_mm (the longest key that fits is 1.0 x this), shaft_material, hub_material, key_material (defaults 1018_cold_drawn,
1018_cold_drawn, 1018_cold_drawn; names from materials.py), safety_factor (default 2.0, chosen; use more for shock), name.
Steps: (1) the key width b and height h from the DIN 6885-1 table for the shaft diameter (values read on 13 Dec 2026 from the withdrawn 1968 edition reproduced at fasten.it, not from ISO 773 and not from the 2021 edition: confirm
before ordering); (2) the shortest key length in the preferred series that passes both rows below, not longer than the hub; (3) shear in the key, tau = 2 T / (d b L), against 0.577 Sy / n (distortion energy, Shigley ch. 7);
crushing on half the key height, sigma = 4 T / (d h L), against Sy / n of the WEAKEST of key, shaft and hub; the shaft's torsion, 16 T / (pi d^3), against 0.577 Sy x 0.75 / n (a quarter off for the key seat, the ASME transmission-shaft rule); (4) a verify record and a STEP of the key.
The strength rows alone can pick a very short key (8 mm on a 25 mm shaft in the example); a minimum length is common practice but I found no sourced rule, so `min_key_length_mm` (default 0) is the user's input.
Limits: steady torque only (no fatigue, no stress concentration at the keyway end, which is the usual shaft failure: the quarter taken off the shaft's strength is for steady twist), load assumed uniform along the key (it is not: the torque side is
loaded unevenly, so a longer key does not help in proportion), no fit tolerance, no keyway depth drawn or checked, no set screw or retention; the length series is the common one as I know it, not read from the standard;
nothing built or tested."""
import json
import math
import os

from ..core.jobs import BadJob
from . import generator_contract as GC

KEYWAY = 0.75          # what a shaft keeps of its strength in twist beside a key seat: the ASME transmission-shaft rule, as the gear pair uses it (spur_gear.py)

# (shaft diameter above, up to and including, key width b, key height h) mm: DIN 6885-1 (1968) as reproduced at fasten.it, 13 Dec 2026
KEYS = [(6, 8, 2, 2), (8, 10, 3, 3), (10, 12, 4, 4), (12, 17, 5, 5), (17, 22, 6, 6), (22, 30, 8, 7), (30, 38, 10, 8), (38, 44, 12, 8), (44, 50, 14, 9), (50, 58, 16, 10)]
LENGTHS = [6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40, 45, 50, 56, 63, 70, 80, 90, 100, 110, 125, 140]


def key_for(d):
    for lo, hi, b, h in KEYS:
        if lo < d <= hi:
            return b, h
    raise BadJob(f"shaft_key: no key size listed for a {d:g} mm shaft (table covers over 6 to 58 mm)")


def stresses(T_nm, d, b, h, L):
    T = T_nm * 1000.0
    return 2 * T / (d * b * L), 4 * T / (d * h * L)


def shaft_key(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("shaft_diameter_mm", "torque_nm", "hub_length_mm"):
        if k not in req:
            raise BadJob(f"shaft_key: requirements need {k!r}")
    GC.check_requirements("shaft_key", req, positive=("shaft_diameter_mm", "torque_nm", "hub_length_mm"), zero_ok=("min_key_length_mm",), factors=("safety_factor",), known=("shaft_material", "hub_material", "key_material",))
    os.makedirs(out, exist_ok=True)
    d, T, hub = float(req["shaft_diameter_mm"]), float(req["torque_nm"]), float(req["hub_length_mm"])
    n = float(req.get("safety_factor", 2.0))
    mk = MAT.MATERIALS[req.get("key_material", "1018_cold_drawn")]
    sy_parts = {"key": mk["sy"], "shaft": MAT.MATERIALS[req.get("shaft_material", "1018_cold_drawn")]["sy"], "hub": MAT.MATERIALS[req.get("hub_material", "1018_cold_drawn")]["sy"]}
    weak = min(sy_parts, key=sy_parts.get)
    b, h = key_for(d)
    tau_s = 16000.0 * T / (math.pi * d ** 3)          # on the full section; the key seat takes a quarter off what it may carry
    if KEYWAY * 0.577 * sy_parts["shaft"] / tau_s < n:
        raise BadJob(f"shaft_key: {T:g} N m twists a {d:g} mm shaft to {tau_s:.0f} MPa, over 0.577 Sy x {KEYWAY:g} for the key seat / {n:g} = {KEYWAY * 0.577 * sy_parts['shaft'] / n:.0f} MPa; use a thicker shaft or a stronger material")
    chosen = None
    for room, L in [(r, x) for r in (1.1, 1.0) for x in LENGTHS]:          # 1.1 times what is needed first (a choice made here), then a plain pass
        if L < float(req.get("min_key_length_mm", 0)):
            continue
        if L > hub:
            continue
        tau, sig = stresses(T, d, b, h, L)
        if 0.577 * mk["sy"] / tau >= n * room and sy_parts[weak] / sig >= n * room:
            chosen = L
            break
    if chosen is None:
        raise BadJob(f"shaft_key: no key of {b} x {h} mm up to the hub length {hub:g} mm carries {T:g} N m at factor {n:g} (shear on {req.get('key_material', '1018_cold_drawn')}, crushing on the weakest part, {weak}); use a longer hub, a stronger material, two keys or a splined shaft")
    L = chosen
    log("picked", key_mm=[b, h, L])
    tau, sig = stresses(T, d, b, h, L)
    man = {"name": req.get("name", "shaft_key"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "key shear stress against distortion-energy shear yield over the factor", "expr": f"{0.577 * mk['sy'] / n} / {tau}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"tau = 2 T / (d b L) = {tau:.1f} MPa, key {b} x {h} x {L} mm, Sy {mk['sy']:g} MPa ({req.get('key_material', '1018_cold_drawn')}, materials.py), 0.577 Sy, factor {n:g} chosen; uniform load along the key assumed"},
               {"name": f"crushing stress on half the key height against yield of the weakest part ({weak}) over the factor", "expr": f"{sy_parts[weak] / n} / {sig}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"sigma = 4 T / (d h L) = {sig:.1f} MPa, Sy of key {sy_parts['key']:g}, shaft {sy_parts['shaft']:g}, hub {sy_parts['hub']:g} MPa; the lowest governs"},
               {"name": "shaft torsion against distortion-energy shear yield over the factor", "expr": f"{KEYWAY * 0.577 * sy_parts['shaft'] / n} / {tau_s}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"tau = 16 T / (pi d^3) = {tau_s:.1f} MPa on the full {d:g} mm section, against 0.577 Sy x {KEYWAY:g}: a quarter off for the key seat (the ASME transmission-shaft rule, as in spur_gear.py)"},
               {"name": "key not longer than the hub", "expr": f"{hub} / {L}", "limit": 1.0, "op": ">=", "unit": "x", "source": f"hub {hub:g} mm"}]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    files = {}
    try:
        from build123d import Box
        from . import deliver as DL
        solid = Box(L, b, h)
        DL.step(solid, os.path.join(out, "key.step"), "Key")
        files = {"key_step": os.path.join(out, "key.step")}
    except Exception as e:
        log("step_failed", error=str(e)[:120])
    summary = {"requirements": req, "key_width_mm": b, "key_height_mm": h, "key_length_mm": L, "shear_mpa": tau, "crushing_mpa": sig, "weakest_part": weak,
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    from .part_sheets import KEY_T1, key_sheet, seat_tolerances
    from .spur_gear import KEY_T2
    summary.update(shaft_seat_depth_mm=KEY_T1[b], hub_seat_depth_mm=KEY_T2[b])
    json.dump(summary, open(os.path.join(out, "shaft_key.json"), "w"), indent=1, default=float)
    try:
        key_sheet(summary, out, solid)
        files["key_drawing"] = os.path.join(out, "key.svg")
    except Exception as e:  # noqa: BLE001 - a sheet that fails is reported, the key stands
        log("drawing_failed", part="key", error=str(e)[:200])
    from . import deliver as DL
    shaft_t, hub_t, over = seat_tolerances(b)
    lim = lambda q: f"{q[1]:+.3f} / {q[0]:+.3f} mm".replace("+0.000", "0")
    # key steel is sold in 1 m bars to DIN 6880, usually C45 (bossard.com, 6880 series; zoro.com, 8 x 7 x 1000 mm; read 2 Jan 2027)
    files.update(DL.lists(out, [DL.item("Key steel, bright", 1, f"{b} x {h} mm, DIN 6880, a piece at least {L} mm long", f"Sold in 1 m bars. A ready-made key, DIN 6885 form B, {b} x {h} x {L} mm, does the same job. The check counts on a metal that gives way at {mk['sy']:g} MPa or more: ask for the figure.")],
                          [f"Saw the key steel to {L} mm and file the ends square.", f"Cut the seat in the shaft {b} mm wide ({lim(shaft_t)}) and {KEY_T1[b]:g} mm deep, {L} mm long. Measured over the shaft, {d - KEY_T1[b]:g} mm is left.",
                           f"Cut the seat in the hub {b} mm wide ({lim(hub_t)}) and {KEY_T2[b]:g} mm deep, right through: {d + KEY_T2[b]:g} mm across the bore and the seat.", f"Both seats may be up to {over:g} mm deeper, never shallower.", "Keep the hub from sliding along the shaft with a set screw or a collar. That is not checked."]))
    return {"outputs": {"summary": os.path.join(out, "shaft_key.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"key": f"{b}x{h}x{L}", "verified": summary["verified"]}}
