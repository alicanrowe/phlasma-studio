"""The engine's log, line by line -> what a person reads while a run works. One Progress per listener: feed it every line from the start.

`pct` is how far the named stage has got, and is only given where the engine says how much work it planned (the clamp's size search)."""
import json


CHECKING = {
    "clash": "Checking collisions through the travel", "mates": "Checking that it moves only where it should", "drives": "Checking the motors against the maker's charts", "section": "Checking the frame against bending",
    "bearing_bolted": "Checking bearings and bolts", "formulas": "Checking strength and size", "fatigue": "Checking for cracks from repeated use", "thermal": "Checking temperature", "tolerance": "Checking how tolerances add up",
    "electrical": "Checking the electronics"}
FIRST = {"clamp": "Choosing the screw", "stage": "Choosing the motors", "spring": "Choosing the wire", "shaft_bearing": "Choosing the bearings", "screw_jack": "Choosing the screw and motor", "spur_gear": "Choosing the teeth",
         "pressure_vessel": "Choosing the wall and bolts", "shaft_key": "Choosing the key", "make": "Reading the request"}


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
        return "{} \u00d7 {} \u00d7 {} mm key".format(*e["key_mm"])
    if "wall_mm" in e:
        return f"{e['wall_mm']:g} mm wall, {e['cap_mm']:g} mm caps, {e['bolts']} bolts a cap"
    return ""


class Progress:
    def __init__(self, verb, unit=None):
        self.verb, self.unit, self.tried = verb, unit, 0
        self.pct, self.finals = 0, 0
        self.best, self.grades, self.shapes, self.relaxing = None, 0, set(), False          # of a made part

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
        if self.verb == "make" and ev != "drawing":
            return self._make(ev, e)
        if ev == "screw":
            return {"stage": first, "pct": None, "detail": f"{e['name']} screw: your hand can make {e['f_hand_n']:.0f} N with it"}
        if ev == "picked":
            return {"stage": first, "pct": None, "detail": _picked(e)}
        if ev == "drive_tried":
            self.tried += 1
            return {"stage": first, "pct": None, "detail": f"{e['axis'].upper()} axis, {e['motor']} on a {e['lead']:g} mm lead screw: " + (f"{e['margin']:.1f}\u00d7 the torque it needs" if e["margin"] else "too fast or too weak")}
        if ev == "axis":
            return {"stage": first, "pct": None, "detail": f"{e['axis'].upper()} axis: {e['motor']} on a {e['lead']:g} mm lead screw, {e['margin']:.1f}\u00d7 the torque it needs"}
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

    def _make(self, ev, e):
        """a made part: shapes are tried, then sizes of the promising ones, then the lightest goes through the full check. How many it will take isn't known beforehand, only the most it may take: the search is the first 60 %, the finer check the next 30 %"""
        def say(stage, detail="", pct=None, **kw):
            self.pct = max(self.pct, pct or 0)
            return {"stage": stage, "pct": self.pct or None, "detail": detail, **kw}
        if ev == "candidates":
            n = len(e.get("ids") or [])
            return say("Trying shapes", f"{n} shape{'s' if n != 1 else ''} can do this" if n else "")
        if ev == "finals":
            return say("Checking the lightest again, in more detail", f"{_weight(e['mass_g'], self.unit)}. This is the slow part", 62)
        if ev == "judged":
            self.tried = e.get("n") or self.tried + 1
            self.shapes.add(e.get("candidate"))
            m = e.get("mass_g")
            trial = {"trial": {"mass_g": m, "room": e["share"], "passes": not e.get("failed"), "final": e.get("level") == "final", "shape": e.get("candidate"), **({"design": e["design"]} if e.get("design") else {})}} if m and e.get("share") and not e.get("error") and not self.relaxing else {}          # one dot of the chart
            at = min(60, 5 + int(55 * self.tried / e["of"])) if e.get("of") and not self.relaxing else None
            if e.get("level") == "final":
                self.finals += 1
                return say("Checking the lightest again, in more detail", f"{_weight(m, self.unit)}. " + ("It passes" if not e.get("failed") and not e.get("error") else "Not enough, so a stouter one goes next") if m else "", 90 if not e.get("failed") and not e.get("error") else min(88, 60 + 10 * self.finals), tried=self.tried, **trial)
            if m and not e.get("failed") and not e.get("error") and not self.relaxing:
                self.best = min(m, self.best or m)
            if self.relaxing:
                return say("Looking for what would make it pass", f"{self.tried} designs tried", tried=self.tried)
            return say("Trying sizes", f"{self.tried} tried in {len(self.shapes)} shape{'s' if len(self.shapes) != 1 else ''}, " + (f"the lightest that passed the quick check is {_weight(self.best, self.unit)}" if self.best else "none passes yet"), at, tried=self.tried, **trial)
        if ev == "grade" and not e.get("passes"):
            self.best = None
            return say("Trying a stronger grade", "The more common one doesn't hold")
        if ev == "final_judge" and (e.get("failed") or e.get("error") or e.get("not_checked")):
            self.best = None
        if ev == "relaxations":
            return say("Writing up why", "")
        if ev == "files" or ev == "verify_stage":
            return say("Writing the files and the record", "", 96)
        return None


def _weight(g, unit=None):
    """a weight; in ounces or pounds for a job in inches (units.Units)"""
    from . import units
    if units.system_of(unit) == "in":
        return units.weighed(g, unit)
    return f"{g / 1000:.2f} kg" if g >= 1000 else f"{g:.0f} g" if g >= 10 else f"{g:.1f} g"
