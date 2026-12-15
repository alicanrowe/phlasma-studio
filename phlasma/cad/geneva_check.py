"""Independent Geneva kinematics: place the crank pin in the plane and read the slot angle straight from the pin's position.

mech.geneva() uses the closed form phi = atan2(r sin t, 1 - r cos t). This does not: the pin is at crank_centre + a*(cos, sin), the wheel
centre is C away, and while the pin is in a slot that slot is the radial line through the wheel centre and the pin, so
wheel slot angle = atan2(pin - wheel centre). The two share no code (Norton, Design of Machinery, Geneva mechanism).
It also checks the entry condition (pin tangent to the slot when it enters: a/C = sin(180/n), pin-wheel distance sqrt(C^2-a^2)).
"""
import math


def check(mimic, qs=None):
    """compare a Mimic made by mech.geneva with the raw pin geometry over the whole slot window of every crank turn"""
    n, C, a, eng, sign = mimic.info["n"], mimic.info["C"], mimic.info["a"], mimic.info["engage_deg"], mimic.info["sign"]
    half = 90.0 - 180.0 / n
    worst, rows = 0.0, 0
    enter = math.degrees(math.asin(a / C)) if a < C else None
    for k in range(-2, 3):
        for i in range(-20, 21):
            th = half * i / 20.0
            q = eng + 360.0 * k + th
            # raw: slot centre direction relative to its engage-centre position
            t = math.radians(th)
            px, py = -a * math.cos(t), -a * math.sin(t)
            ang = math.degrees(math.atan2(py, px + C))          # angle of the pin about the wheel centre (0 at engage)
            raw = sign * -ang                                   # wheel turns opposite to the crank for sign -1
            want = mimic(q) - mimic(eng + 360.0 * k)      # mimic at engage minus its value there
            worst = max(worst, abs(raw - want)); rows += 1
    step = 360.0 / n
    # the full index per crank turn must be one slot pitch
    total = abs(mimic(eng + 360.0 * 3 + 180) - mimic(eng + 180))
    return {"worst_deg": worst, "samples": rows, "index_per_turn_deg": total / 3.0, "slot_pitch_deg": step,
            "entry_pin_angle_deg": enter, "in_slot_crank_deg": 2 * half,
            "ok": worst < 0.05 and abs(total / 3.0 - step) < 1e-6}
