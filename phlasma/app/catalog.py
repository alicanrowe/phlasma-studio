"""What a person can ask for: each requirements-in generator with its inputs, units, ranges and plain labels.

The ranges are what the window lets a slider reach, not engineering limits: the generator's own checks decide what passes."""
STEELS = [{"value": "1018_cold_drawn", "label": "1018 steel, cold drawn"}, {"value": "304_annealed", "label": "304 stainless"}, {"value": "6061_T6", "label": "6061-T6 aluminium"}]


def num(key, label, unit, default, lo, hi, step, required=False, **kw):
    """an optional number's default is what the generator itself uses when the job leaves it out (tests/test_app_view.py holds them together);
    `zero` is what to write instead of 0 when 0 means the input is off; `zero_say` is the same inside a sentence; `hint` says what a shop word means, for whoever doesn't use it every day"""
    return {"key": key, "label": label, "unit": unit, "type": "number", "default": default, "min": lo, "max": hi, "step": step, "required": required, **kw}


def choice(key, label, default, choices, **kw):
    return {"key": key, "label": label, "unit": "", "type": "choice", "default": default, "choices": choices, "required": False, **kw}


CATALOG = {
    "clamp": {"module": "cad", "title": "C-clamp", "noun": ["c clamp", "g clamp", "clamp", "vise", "vice"], "blurb": "A plate frame and screw, sized for the force you need.",
              "example": "A C-clamp that opens 80 mm, reaches 60 mm in and squeezes with 2000 N", "slow": True,
              "inputs": [num("opening_mm", "Opening", "mm", 80, 10, 300, 1, True), num("throat_mm", "Throat", "mm", 60, 10, 200, 1, True, hint="How far in from the edge the clamp reaches."),
                         num("force_n", "Clamp force", "N", 2000, 50, 12000, 50, True, hint="10 newtons is about the weight of 1 kg."), num("hand_torque_nm", "Hand torque", "N m", 5, 0.5, 20, 0.5, True, hint="How hard a hand turns the screw: the push times the length of the handle."),
                         num("n_frame", "Safety margin", "x", 2, 1, 6, 0.1, hint="How many times your force the frame holds before it stays bent."), choice("frame_material", "Frame material", "6061_T6", STEELS)]},
    "stage": {"module": "cad", "title": "Two-axis stage", "noun": ["xy stage", "x y stage", "two axis stage", "motion stage", "positioning stage", "stage", "xy table", "x y table"], "blurb": "Two sliding plates with motors and lead screws picked from vendor charts.",
              "example": "An XY stage with 200 by 150 mm travel carrying 2 kg at 60 mm/s",
              "inputs": [num("x_travel_mm", "X travel", "mm", 200, 20, 600, 5, True), num("y_travel_mm", "Y travel", "mm", 150, 20, 600, 5, True), num("payload_kg", "Payload", "kg", 2, 0.1, 30, 0.1, True),
                         num("max_speed_mm_s", "Top speed", "mm/s", 60, 1, 300, 1, True), num("accel_mm_s2", "Acceleration", "mm/s²", 500, 50, 5000, 50, True),
                         num("process_force_n", "Process force", "N", 0, 0, 300, 1, zero="none", zero_say="no opposing force", hint="What pushes back on the table while it moves, such as a cutter."), num("resolution_mm", "Finest step needed", "mm", 0, 0, 0.1, 0.001, zero="not set", zero_say="any size", hint="The smallest move it has to make."), num("required_margin", "Motor margin", "x", 1.5, 1, 4, 0.1, hint="How many times the torque it needs each motor can give.")]},
    "spring": {"module": "cad", "title": "Compression spring", "noun": ["compression spring", "coil spring", "spring"], "blurb": "Music wire, closed ends, checked at full squeeze.",
               "example": "A compression spring that pushes 40 N at 15 mm and fits a 20 mm hole",
               "inputs": [num("force_n", "Force", "N", 40, 1, 1000, 1, True), num("deflection_mm", "Deflection", "mm", 15, 1, 100, 0.5, True, hint="How far it is squeezed when it pushes that hard."), num("max_od_mm", "Largest outside diameter", "mm", 20, 4, 100, 0.5, True),
                          num("min_id_mm", "Rod it must clear", "mm", 0, 0, 90, 0.5, zero="none", zero_say="no rod", hint="The thickness of a rod that runs through the middle of the spring."), choice("end_support", "Ends held by", "flat_flat", [{"value": "flat_flat", "label": "two flat plates"}, {"value": "pivot_flat", "label": "one pivot, one flat"}, {"value": "free_flat", "label": "one free end"}])]},
    "shaft_bearing": {"module": "cad", "title": "Shaft on two bearings", "noun": ["shaft on two bearings", "shaft and bearings", "shaft with bearings", "bearing shaft", "bearings for a shaft", "rotating shaft", "axle", "shaft", "bearing"], "blurb": "A rotating shaft with the smallest bearings that last.",
                      "example": "A shaft on two bearings, 120 mm apart, 800 N at 1500 rpm for 20000 hours",
                      "inputs": [num("radial_load_n", "Radial load", "N", 800, 10, 10000, 10, True, hint="The push across the shaft, not along it."), num("span_mm", "Bearing span", "mm", 120, 20, 600, 1, True), num("rpm", "Speed", "rpm", 1500, 1, 20000, 10, True),
                                 num("required_life_h", "Bearing life", "h", 20000, 100, 100000, 100, True), num("torque_nm", "Torque", "N m", 0, 0, 200, 0.5, zero="none", zero_say="no torque", hint="The twist the shaft passes on. 1 N m is 100 g hung on the end of a 1 m lever, near enough."), num("load_position", "Load position", "", 0.5, 0.05, 0.95, 0.01, hint="Where the load sits between the two bearings: 0.5 is halfway."),
                                 num("min_bore_mm", "Thinnest shaft", "mm", 10, 10, 20, 1, hint="The thinnest the shaft may be where the bearings sit."), choice("shaft_material", "Shaft material", "1018_cold_drawn", STEELS)]},
    "screw_jack": {"module": "cad", "title": "Screw jack", "noun": ["screw jack", "lead screw lift", "lead screw", "linear actuator", "jack", "lifter"], "blurb": "A motor-driven trapezoidal screw that holds its load.",
                   "example": "A screw jack that lifts 500 N through 150 mm at 5 mm/s",
                   "inputs": [num("load_n", "Load", "N", 500, 10, 10000, 10, True), num("stroke_mm", "Stroke", "mm", 150, 10, 1500, 5, True), num("speed_mm_s", "Speed", "mm/s", 5, 0.1, 50, 0.1, True),
                              choice("end_condition", "Screw ends", "pinned", [{"value": "pinned", "label": "pinned both ends"}, {"value": "fixed_free", "label": "fixed, free"}, {"value": "fixed_pinned", "label": "fixed, pinned"}]),
                              choice("lubrication", "Lubrication", "oiled", [{"value": "oiled", "label": "oiled"}, {"value": "dry", "label": "dry"}]),
                              num("strength_factor", "Safety margin", "x", 3, 1, 8, 0.1, hint="How many times your load the screw holds before it bends or bows."), num("margin", "Motor margin", "x", 1.5, 1, 4, 0.1, hint="How many times the torque it needs the motor can give."),
                              choice("screw_material", "Screw material", "1018_cold_drawn", STEELS[:2])]},
    "spur_gear": {"module": "cad", "title": "Spur gear pair", "noun": ["gear pair", "spur gear", "gear reduction", "gear"], "blurb": "Two meshing gears with real involute teeth.",
                  "example": "A 3 to 1 gear pair for 5 N m at 600 rpm",
                  "inputs": [num("torque_nm", "Torque on the small gear", "N m", 5, 0.1, 500, 0.1, True, hint="The twist on the small gear, which is called the pinion."), num("pinion_rpm", "Speed of the small gear", "rpm", 600, 1, 10000, 10, True, hint="Turns a minute of the small gear."), num("ratio", "Ratio", ": 1", 3, 1, 8, 0.1, True, hint="Turns of the small gear for one turn of the large one."),
                             num("design_factor", "Safety margin", "x", 3, 1, 6, 0.1, hint="How many times this torque the teeth, keys and shafts hold before they stay bent. Wear of the tooth faces has a margin of its own."), choice("material", "Material", "1018_cold_drawn", STEELS)]},
    "pressure_vessel": {"module": "cad", "title": "Pressure tube", "noun": ["pressure vessel", "pressure tube", "pressure chamber", "pressure tank", "air tank", "tank"], "blurb": "A tube with two bolted end caps.",
                        "example": "A pressure tube for 1 MPa, 60 mm inside and 150 mm long",
                        "inputs": [num("pressure_mpa", "Pressure", "MPa", 1, 0.05, 30, 0.05, True, hint="1 MPa is 10 bar, or 145 psi."), num("inner_diameter_mm", "Inside diameter", "mm", 60, 10, 300, 1, True), num("length_mm", "Length", "mm", 150, 20, 1000, 5, True),
                                   num("yield_factor", "Safety margin", "x", 2, 1.2, 6, 0.1, hint="How many times this pressure the tube and caps hold before they stay bent."), num("min_wall_mm", "Thinnest wall allowed", "mm", 2, 0.5, 30, 0.5), choice("material", "Material", "6061_T6", STEELS)]},
    "shaft_key": {"module": "cad", "title": "Shaft key", "noun": ["shaft key", "parallel key", "keyway", "key"], "blurb": "The key that carries torque from shaft to hub.",
                  "example": "A key for a 25 mm shaft carrying 60 N m in a 40 mm hub",
                  "inputs": [num("shaft_diameter_mm", "Shaft diameter", "mm", 25, 6, 58, 1, True), num("torque_nm", "Torque", "N m", 60, 0.1, 2000, 1, True), num("hub_length_mm", "Hub length", "mm", 40, 5, 200, 1, True),
                            num("safety_factor", "Safety margin", "x", 2, 1, 6, 0.1, hint="How many times this torque the key holds before it gives way."), num("min_key_length_mm", "Shortest key allowed", "mm", 0, 0, 140, 1, zero="not set", zero_say="any length")]},
}


def public():
    """the catalog as the window reads it"""
    return [{"verb": v, **{k: x for k, x in c.items() if k != "noun"}} for v, c in CATALOG.items()]


def inputs_for(verb, job, stated=(), why=None):
    """every input of a verb with its current value and where that value came from"""
    if verb == "make":
        return inputs(verb, job)
    out = []
    for s in CATALOG.get(verb, {}).get("inputs", []):
        k = s["key"]
        given = k in job
        src = "stated" if k in stated else ("assumed" if given and why and k in why else ("set" if given else "default"))
        out.append({**s, "value": job.get(k, s["default"]), "source": src, "why": (why or {}).get(k, "")})
    return out


# ---- garments (phlasma/garment/block.py); words and sizes in a request are read by garment_cues.py
_MATERIALS = [{"value": "leather", "label": "Leather, 0.8 mm"}, {"value": "twill", "label": "Cotton twill, 8 oz"}]
_FORMS = [{"value": "straight", "label": "Straight"}, {"value": "curved", "label": "Curved"}]
_COLOURS = [{"value": v, "label": v.capitalize()} for v in ("black", "oxblood", "natural", "brown", "navy", "stone")]
CATALOG["vest"] = {"module": "garment", "title": "Sleeveless vest", "noun": ["vest", "waistcoat", "gilet"], "blurb": "Drafted to your chest, sewn and hung on a body your size.",
                   "example": "A sleeveless leather vest for a 100 cm chest, 62 cm long", "slow": True,
                   "inputs": [num("chest_mm", "Chest", "mm", 1000, 760, 1400, 5, True), num("length_mm", "Length, neck to hem", "mm", 620, 400, 900, 5, True), num("waist_mm", "Waist", "mm", 880, 560, 1360, 5), num("hip_mm", "Hips", "mm", 1000, 760, 1520, 5),
                              num("ease_mm", "Room round the chest", "mm", 80, 30, 250, 5), num("shoulder_mm", "Shoulder width", "mm", 450, 340, 580, 5), choice("form", "Body form", "straight", _FORMS), choice("neckline", "Neckline", "v", [{"value": "v", "label": "V"}, {"value": "round", "label": "Round"}]),
                              num("neck_drop_mm", "Neckline depth", "mm", 200, 70, 330, 5), choice("material", "Material", "leather", _MATERIALS), choice("colour", "Colour", "black", _COLOURS), num("allowance_mm", "Seam allowance", "mm", 10, 0, 25, 1),
                              num("width_mm", "Hide or cloth width", "mm", 1500, 500, 2000, 10)]}
CATALOG["skirt"] = {"module": "garment", "title": "A-line skirt", "noun": ["a-line skirt", "a line skirt", "skirt"], "blurb": "No darts: a cone cut to clear your hips, zip at the back.",
                    "example": "An A-line skirt, 76 cm waist, 55 cm long", "slow": True,
                    "inputs": [num("waist_mm", "Waist", "mm", 760, 560, 1200, 5, True), num("length_mm", "Length, waist to hem", "mm", 550, 300, 900, 5, True), num("hip_mm", "Hips", "mm", 1000, 760, 1520, 5), choice("form", "Body form", "curved", _FORMS), num("ease_mm", "Room round the hips", "mm", 40, 20, 200, 5),
                               num("waist_ease_mm", "Room round the waist", "mm", 20, 10, 80, 5), num("flare_mm", "Extra width at the hem", "mm", 180, 0, 1200, 20, zero="none", zero_say="no extra width"), choice("material", "Material", "leather", _MATERIALS), choice("colour", "Colour", "black", _COLOURS),
                               num("allowance_mm", "Seam allowance", "mm", 10, 0, 25, 1), num("width_mm", "Hide or cloth width", "mm", 1500, 500, 2000, 10)]}


# ---- anything else (phlasma/request): its inputs are the ones its own request gave it, worked out by make_spec.py
CATALOG["make"] = {"module": "cad", "title": "Bracket, plate or holder", "noun": [], "blurb": "Brackets, plates, spacers, boxes and holders, shaped to the sizes, holes and load you give.",
                   "example": "An L bracket in 6061 that holds 200 N at 80 mm from the wall, two M6 bolts", "slow": True, "free": True, "inputs": []}


def of(verb, job=None):
    """a kind's entry, with the inputs this job has"""
    c = CATALOG.get(verb) or {}
    if verb == "make" and job:
        from . import make_spec
        return {**c, "title": make_spec.title(job.get("spec")), "inputs": make_spec.inputs(job)}
    return c


def inputs(verb, job=None):
    return of(verb, job).get("inputs", [])
