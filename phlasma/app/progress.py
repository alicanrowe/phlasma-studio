"""The engine's log, line by line -> what a person reads while a run works. One Progress per listener: feed it every line from the start.

`pct` is how far the named stage has got, and is only given where the engine says how much work it planned (the clamp's size search)."""
import json


CHECKING = {
    "clash": "Checking collisions through the travel", "mates": "Checking that it moves only where it should", "drives": "Checking the motors against the maker's charts", "section": "Checking the frame against bending",
    "bearing_bolted": "Checking bearings and bolts", "formulas": "Checking strength and size", "fatigue": "Checking for cracks from repeated use", "thermal": "Checking temperature", "tolerance": "Checking how tolerances add up",
    "electrical": "Checking the electronics"}
FIRST = {"clamp": "Choosing the screw", "stage": "Choosing the motors", "spring": "Choosing the wire", "shaft_bearing": "Choosing the bearings", "screw_jack": "Choosing the screw and motor", "spur_gear": "Choosing the teeth",
         "pressure_vessel": "Choosing the wall and bolts", "shaft_key": "Choosing the key"}


def _picked(e):
    if "bearing" in e:
        return f"Bearing {e['bearing']}, {e['bore_mm']:g} mm bore"
    if "motor" in e:
        return f"{e['screw']} screw, {e['motor']} motor"
    if "coils" in e:
        return f"{e['sizes_tried']} sizes tried: {e['wire_mm']:g} mm wire, {e['outside_mm']:g} mm across, {e['coils']:g} coils"
    if "teeth" in e:
        return f"{e['sizes_tried']} sizes tried: {e['teeth'][0]} and {e['teeth'][1]} teeth, module {e['module_mm']:g}, {e['face_mm']:g} mm wide"
    if "key_mm" in e:
        return "{} x {} x {} mm key".format(*e["key_mm"])
    if "wall_mm" in e:
        return f"{e['wall_mm']:g} mm wall, {e['cap_mm']:g} mm caps, {e['bolts']} bolts a cap"
    return ""


class Progress:
    def __init__(self, verb):
        self.verb, self.tried = verb, 0

    def start(self):
        return {"stage": FIRST.get(self.verb, "Working"), "pct": None, "detail": ""}

    def feed(self, line):
        """one log line -> a progress event, or None when it says nothing a person needs"""
        try:
            e = json.loads(line)
        except ValueError:
            return None
        if not isinstance(e, dict):
            return None
        ev, first = e.get("ev"), FIRST.get(self.verb, "Working")
        if ev == "screw":
            return {"stage": first, "pct": None, "detail": f"{e['name']} screw: your hand can make {e['f_hand_n']:.0f} N with it"}
        if ev == "picked":
            return {"stage": first, "pct": None, "detail": _picked(e)}
        if ev == "drive_tried":
            self.tried += 1
            return {"stage": first, "pct": None, "detail": f"{e['axis'].upper()} axis, {e['motor']} on a {e['lead']:g} mm lead screw: " + (f"{e['margin']:.1f}x the torque it needs" if e["margin"] else "too fast or too weak")}
        if ev == "axis":
            return {"stage": first, "pct": None, "detail": f"{e['axis'].upper()} axis: {e['motor']} on a {e['lead']:g} mm lead screw, {e['margin']:.1f}x the torque it needs"}
        if ev == "search":
            def size(p, kg):
                return {"set": {f"{k}_mm": round(v, 3) for k, v in p.items()}, "mass_g": round(kg * 1000, 1)}
            best = size(e["best"], e["best_mass_kg"]) if e.get("best") else None
            return {"stage": "Trying frame sizes", "pct": min(99, int(100 * e["calls"] / e["planned"])) if e.get("planned") else None, "tried": e["tried"],
                    "detail": f"{e['tried']} tried, " + (f"lightest passing {best['mass_g']:.0f} g" if best else "none passes yet"), "best": best,
                    "current": {**size(e["params"], e["mass_kg"]), "passes": e["passes"]} if e.get("mass_kg") is not None else None}
        if ev == "verify_stage":
            return {"stage": "Writing up the checks", "pct": None, "detail": f"{e['rows']} checks to write up"} if e["stage"] == "seal" else {"stage": CHECKING.get(e["stage"], "Checking"), "pct": None, "detail": ""}
        if ev == "drawing":
            return {"stage": "Drawing the parts", "pct": None, "detail": ""}
        return None
