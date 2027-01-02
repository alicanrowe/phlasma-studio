"""The plain-language adapter: what a person types becomes the right verb and the right numbers in the right inputs, or a plain question.

The cases in PHRASES were written from how people ask for these parts, before the adapter was rewritten to read them; expected values are unit
conversions worked out here (1 in = 25.4 mm, 1 lbf = 4.4482216 N, 1 kgf = 9.80665 N, 1 psi = 0.00689476 MPa)."""
import pytest

from phlasma.app import catalog, parse as P

S = "shaft_bearing"
PHRASES = [  # text, verb, job (only and exactly the inputs that the text gives)
    ("A C-clamp that opens 80 mm, reaches 60 mm in and squeezes with 2000 N", "clamp", dict(opening_mm=80, throat_mm=60, force_n=2000)),
    ("c clamp, 60 mm throat, 80 mm opening, 2 kN", "clamp", dict(opening_mm=80, throat_mm=60, force_n=2000)),
    ("clamp with an opening of 100mm and a throat of 50mm, clamping force 1500N, hand torque 4 Nm", "clamp", dict(opening_mm=100, throat_mm=50, force_n=1500, hand_torque_nm=4)),
    ("I need a G-clamp: jaw opening 3 in, throat depth 2 in, 500 lbf", "clamp", dict(opening_mm=76.2, throat_mm=50.8, force_n=2224.1108)),
    ("make me a steel clamp that squeezes with 4000 N, opens 120 mm and has a 50 mm throat", "clamp", dict(opening_mm=120, throat_mm=50, force_n=4000, frame_material="1018_cold_drawn")),
    ("clamp to hold 150 kg, opening 4 inches, reach 2.5 inches", "clamp", dict(opening_mm=101.6, throat_mm=63.5, force_n=1470.9975)),
    ("A stainless clamp for work up to 40 mm thick, 30 mm reach, 900 N", "clamp", dict(opening_mm=40, throat_mm=30, force_n=900, frame_material="304_annealed")),
    ("a vise that opens 1 1/2 in", "clamp", dict(opening_mm=38.1)),
    ("C-clamp, tightened by hand with 50 in-lb, pushes with 1.5 kN", "clamp", dict(force_n=1500, hand_torque_nm=5.6492)),
    ("An aluminum C clamp. Opening: 80 mm. Throat: 60 mm. Force: 2,000 N.", "clamp", dict(opening_mm=80, throat_mm=60, force_n=2000, frame_material="6061_T6")),
    ("An XY stage with 200 by 150 mm travel carrying 2 kg at 60 mm/s", "stage", dict(x_travel_mm=200, y_travel_mm=150, payload_kg=2, max_speed_mm_s=60)),
    ("two axis stage 300 x 200 mm, 5 kg payload, 100 mm/s, 1000 mm/s^2", "stage", dict(x_travel_mm=300, y_travel_mm=200, payload_kg=5, max_speed_mm_s=100, accel_mm_s2=1000)),
    ("motion stage with 250 mm of x travel, 100 mm of y travel and a 10 lb payload", "stage", dict(x_travel_mm=250, y_travel_mm=100, payload_kg=4.5359)),
    ("An xy table moving 1.5 kg, y travel 120 mm, x travel 180 mm, top speed 3 m/min", "stage", dict(x_travel_mm=180, y_travel_mm=120, payload_kg=1.5, max_speed_mm_s=50)),
    ("XY stage, 8 in by 6 in travel, 2 in/s", "stage", dict(x_travel_mm=203.2, y_travel_mm=152.4, max_speed_mm_s=50.8)),
    ("x-y stage that carries 800 g over 100 mm x 100 mm with 5 micron resolution", "stage", dict(x_travel_mm=100, y_travel_mm=100, payload_kg=0.8, resolution_mm=0.005)),
    ("A two-axis stage for light milling: 50 N cutting force, 200 mm in x and 100 mm in y", "stage", dict(x_travel_mm=200, y_travel_mm=100, process_force_n=50)),
    ("stage with 300 mm travel in both axes, accelerating at 0.5 m/s2", "stage", dict(x_travel_mm=300, y_travel_mm=300, accel_mm_s2=500)),
    ("A compression spring that pushes 40 N at 15 mm and fits a 20 mm hole", "spring", dict(force_n=40, deflection_mm=15, max_od_mm=20)),
    ("spring giving 10 lbs when compressed half an inch, must fit in a 1 in bore", "spring", dict(force_n=44.4822, deflection_mm=12.7, max_od_mm=25.4)),
    ("Spring: 25 N at 10 mm deflection, over an 8 mm rod, inside a 16 mm hole", "spring", dict(force_n=25, deflection_mm=10, max_od_mm=16, min_id_mm=8)),
    ("a spring with a 30 mm outside diameter that holds 5 kg at 20 mm of travel", "spring", dict(force_n=49.0333, deflection_mm=20, max_od_mm=30)),
    ("I want a coil spring, max OD 12 mm, squeezed 6 mm by 15 N", "spring", dict(force_n=15, deflection_mm=6, max_od_mm=12)),
    ("spring with a rate of 2 N/mm pressed 10 mm, 18 mm od", "spring", dict(force_n=20, deflection_mm=10, max_od_mm=18)),
    ("spring 40 newtons 15 millimetres one end free in a 20 mm tube", "spring", dict(force_n=40, deflection_mm=15, max_od_mm=20, end_support="free_flat")),
    ("A shaft on two bearings, 120 mm apart, 800 N at 1500 rpm for 20000 hours", S, dict(span_mm=120, radial_load_n=800, rpm=1500, required_life_h=20000)),
    ("rotating shaft with bearings 200 mm apart carrying 50 kg at 900 rpm, life 10,000 h", S, dict(span_mm=200, radial_load_n=490.3325, rpm=900, required_life_h=10000)),
    ("axle, 8 inch span, 200 lb load, 300 rpm", S, dict(span_mm=203.2, radial_load_n=889.6443, rpm=300)),
    ("Shaft and bearings for 3000 rpm, 1.2 kN radial load, 150 mm between bearings, 10 Nm torque, 20k hours", S, dict(span_mm=150, radial_load_n=1200, rpm=3000, torque_nm=10, required_life_h=20000)),
    ("stainless shaft on two bearings 100 mm apart with a 300 N load 25 mm from the first bearing", S, dict(span_mm=100, radial_load_n=300, load_position=0.25, shaft_material="304_annealed")),
    ("bearings for a shaft that runs at 1450 rpm for 2 years, span 180 mm, 400 N", S, dict(span_mm=180, radial_load_n=400, rpm=1450, required_life_h=17520)),
    ("A screw jack that lifts 500 N through 150 mm at 5 mm/s", "screw_jack", dict(load_n=500, stroke_mm=150, speed_mm_s=5)),
    ("linear actuator to raise 100 kg by 300 mm at 2 mm/s, dry screw", "screw_jack", dict(load_n=980.665, stroke_mm=300, speed_mm_s=2, lubrication="dry")),
    ("jack with a 10 inch stroke for 250 lbs", "screw_jack", dict(load_n=1112.0554, stroke_mm=254)),
    ("A lifter: 2 kN, 0.5 m stroke, 10 mm per second, fixed at one end and free at the other", "screw_jack", dict(load_n=2000, stroke_mm=500, speed_mm_s=10, end_condition="fixed_free")),
    ("lead screw lift that moves 40 kg up 200 mm in 20 seconds", "screw_jack", dict(load_n=392.266, stroke_mm=200, speed_mm_s=10)),
    ("screw jack, travel 100 mm, load 750 N, speed 0.3 m/min", "screw_jack", dict(load_n=750, stroke_mm=100, speed_mm_s=5)),
    ("A 3 to 1 gear pair for 5 N m at 600 rpm", "spur_gear", dict(ratio=3, torque_nm=5, pinion_rpm=600)),
    ("spur gears 4:1, 12 Nm, 1000 rpm", "spur_gear", dict(ratio=4, torque_nm=12, pinion_rpm=1000)),
    ("gear pair with a ratio of 2.5, pinion at 1200 rpm, 20 ft-lb", "spur_gear", dict(ratio=2.5, torque_nm=27.1164, pinion_rpm=1200)),
    ("two gears, ratio 3.5 to 1, 100 in-lbs at 300 rpm in stainless", "spur_gear", dict(ratio=3.5, torque_nm=11.2985, pinion_rpm=300, material="304_annealed")),
    ("gears to cut 1500 rpm by 5x with 0.5 kW", "spur_gear", dict(ratio=5, torque_nm=3.1831, pinion_rpm=1500)),
    ("A three to one spur gear set, 800 N cm, 200 rpm, design factor 2", "spur_gear", dict(ratio=3, torque_nm=8, pinion_rpm=200, design_factor=2)),
    ("A pressure tube for 1 MPa, 60 mm inside and 150 mm long", "pressure_vessel", dict(pressure_mpa=1, inner_diameter_mm=60, length_mm=150)),
    ("pressure vessel, 10 bar, 100 mm bore, length 300 mm", "pressure_vessel", dict(pressure_mpa=1, inner_diameter_mm=100, length_mm=300)),
    ("air tank 150 psi 4 in inner diameter 12 in long", "pressure_vessel", dict(pressure_mpa=1.0342, inner_diameter_mm=101.6, length_mm=304.8)),
    ("A stainless pressure chamber that holds 5 bar, 200mm long and 80mm ID", "pressure_vessel", dict(pressure_mpa=0.5, inner_diameter_mm=80, length_mm=200, material="304_annealed")),
    ("pressure vessel 300 kPa length 20 cm inside diameter 5 cm safety factor 3", "pressure_vessel", dict(pressure_mpa=0.3, inner_diameter_mm=50, length_mm=200, yield_factor=3)),
    ("tank for 2 MPa with a 50 mm diameter and 120 mm length", "pressure_vessel", dict(pressure_mpa=2, inner_diameter_mm=50, length_mm=120)),
    ("A key for a 25 mm shaft carrying 60 N m in a 40 mm hub", "shaft_key", dict(shaft_diameter_mm=25, torque_nm=60, hub_length_mm=40)),
    ("shaft key: 1 inch shaft, 50 ft-lb, hub 1.5 inches long", "shaft_key", dict(shaft_diameter_mm=25.4, torque_nm=67.7909, hub_length_mm=38.1)),
    ("I have a 30 mm shaft and a 45 mm long hub and need a key that takes 120 Nm", "shaft_key", dict(shaft_diameter_mm=30, torque_nm=120, hub_length_mm=45)),
    ("keyway for 200 N·m, shaft diameter 40 mm, hub length 60 mm, factor 2.5", "shaft_key", dict(shaft_diameter_mm=40, torque_nm=200, hub_length_mm=60, safety_factor=2.5)),
    ("parallel key, hub 35 mm, shaft 20 mm, 0.05 kN m", "shaft_key", dict(shaft_diameter_mm=20, torque_nm=50, hub_length_mm=35)),
    ("what key do I need on a 12 mm shaft with a 15 mm hub for 8 newton metres", "shaft_key", dict(shaft_diameter_mm=12, torque_nm=8, hub_length_mm=15)),
    ("spring for a clamp, 30 N at 8 mm, 14 mm hole", "spring", dict(force_n=30, deflection_mm=8, max_od_mm=14)),
    ("a gear for a 20 mm shaft, 3:1, 5 Nm, 600 rpm", "spur_gear", dict(ratio=3, torque_nm=5, pinion_rpm=600)),
    ("clamp, opens 0 to 80 mm, throat 60 mm", "clamp", dict(opening_mm=80, throat_mm=60)),
    ("clamp 12,5 mm throat and 1,500 N", "clamp", dict(throat_mm=12.5, force_n=1500)),
    ("a clamp", "clamp", {}),
    ("Clamp: throat=60mm; opening=80mm; force=2000N", "clamp", dict(opening_mm=80, throat_mm=60, force_n=2000)),
    ("i want to squeeze two boards together with 300 kgf, clamp reach 75 mm, max opening 150 mm", "clamp", dict(opening_mm=150, throat_mm=75, force_n=2941.995)),
    ("clamp opens 80, reaches 60, 2000 N", "clamp", dict(opening_mm=80, throat_mm=60, force_n=2000)),
    ("stage 200x150, 2kg, 60mm/s", "stage", dict(x_travel_mm=200, y_travel_mm=150, payload_kg=2, max_speed_mm_s=60)),
    ("a tube that holds 3 MPa, 40 mm bore", "pressure_vessel", dict(pressure_mpa=3, inner_diameter_mm=40)),
    ("Design a clamp that can exert 5 kN with a reach of 100 mm and opening of 150 mm, made from 304 stainless", "clamp", dict(opening_mm=150, throat_mm=100, force_n=5000, frame_material="304_annealed")),
    ("20 mm shaft on two bearings 200 mm apart, 500 N, 1000 rpm", S, dict(min_bore_mm=20, span_mm=200, radial_load_n=500, rpm=1000)),
    ("spring 40N@15mm 20mm hole", "spring", dict(force_n=40, deflection_mm=15, max_od_mm=20)),
    ("shaft key for 1/2 in shaft", "shaft_key", dict(shaft_diameter_mm=12.7)),
]


@pytest.mark.parametrize("text, verb, job", PHRASES, ids=[t[:60] for t, _, _ in PHRASES])
def test_phrase(text, verb, job):
    r = P.parse(text)
    assert r["refused"] is None and r["verb"] == verb and r["module"] == "cad"
    assert set(r["job"]) == set(job), r
    for k, v in job.items():
        assert r["job"][k] == (v if isinstance(v, str) else pytest.approx(v, rel=1e-3)), (k, r)


def test_enough_phrases():
    assert len(PHRASES) >= 60


def test_catalog_examples_leave_only_stated_gaps():
    for v, c in catalog.CATALOG.items():
        r = P.parse(c["example"])
        assert r["verb"] == v and r["job"] and not r["missing"]
        need = {i["key"] for i in c["inputs"] if i["required"]}
        assert need <= set(r["job"]) | {a["key"] for a in r["assumed"]}


@pytest.mark.parametrize("text, key, words", [
    ("clamp to hold 150 kg", "force_n", "kg"), ("jack for 100 kg through 200 mm", "load_n", "kg"), ("gears 5:1 at 1500 rpm with 0.5 kW", "torque_nm", "power"),
    ("clamp, opens 0 to 80 mm", "opening_mm", "range"), ("shaft on bearings at 500 rpm for 2 years", "required_life_h", "without stopping"),
    ("clamp opens 80, reaches 60", "opening_mm", "no unit"), ("clamp 80 mm x 60 mm", "throat_mm", "does not say which"),
    ("spring with a rate of 2 N/mm pressed 10 mm", "force_n", "rate"), ("lead screw lift 200 mm in 20 seconds", "speed_mm_s", "time")])
def test_a_conversion_with_an_assumption_says_so(text, key, words):
    r = P.parse(text)
    why = [a["why"] for a in r["assumed"] if a["key"] == key]
    assert key in r["job"] and why and words in why[0], r


@pytest.mark.parametrize("text, key", [
    ("clamp that opens 5000 mm", "opening_mm"), ("clamp that opens -20 mm", "opening_mm"), ("clamp opening 0 mm", "opening_mm"), ("spring 40 N at 900 mm in a 20 mm hole", "deflection_mm"),
    ("gear pair 50:1 at 600 rpm", "ratio"), ("pressure tube for 900 MPa", "pressure_mpa"), ("a clamp made of brass opening 50 mm", "frame_material"), ("key for a 90 mm shaft", "shaft_diameter_mm")])
def test_out_of_range_is_asked_not_used(text, key):
    r = P.parse(text)
    assert key not in r["job"]
    q = [m["question"] for m in r["missing"] if m["key"] == key]
    assert len(q) == 1 and q[0].endswith("?") and "_" not in q[0], r


@pytest.mark.parametrize("text", ["a toaster", "", "   ", "hello", "a bevel gear 3:1", "a torsion spring for 5 N m", "extension spring 40 N at 15 mm", "a hose clamp for a 20 mm pipe", "a worm gear 40:1",
                                  "the key thing is that it looks nice", "a fish tank 300 mm long", "80 mm and 2000 N"])
def test_refused_in_a_plain_sentence(text):
    r = P.parse(text)
    assert r["verb"] is None and r["job"] == {} and r["refused"].endswith(".") and "_" not in r["refused"]


def test_numbers_it_could_not_place_are_named():
    r = P.parse("spring 40 N at 15 mm in a 20 mm hole, free length 60 mm")
    assert r["job"] == {"force_n": 40, "deflection_mm": 15, "max_od_mm": 20} and r["unread"] == ["60 mm"]


def test_shape_for_any_text():
    import random
    rng = random.Random(4)
    words = "clamp spring key shaft 80 mm 2000 N 3:1 -5 in lb kg at of with , . 1/0 1/2 x by rpm \" ' ( ) °C 1e9 to 0 hole rod , and".split()
    for _ in range(400):
        r = P.parse(" ".join(rng.choice(words) for _ in range(rng.randint(0, 14))))
        assert {"verb", "module", "job", "assumed", "missing", "refused"} <= set(r)
        if r["verb"]:
            ins = {i["key"]: i for i in catalog.CATALOG[r["verb"]]["inputs"]}
            for k, v in r["job"].items():
                assert k in ins and (ins[k]["type"] == "choice" or ins[k]["min"] <= v <= ins[k]["max"])


def test_the_request_module_is_asked_only_about_what_the_window_does_not_know(monkeypatch):
    import sys
    import types
    m = types.ModuleType("phlasma.request.parse")
    pk = types.ModuleType("phlasma.request")
    pk.__path__ = []
    monkeypatch.setitem(sys.modules, "phlasma.request", pk)
    monkeypatch.setitem(sys.modules, "phlasma.request.parse", m)
    spec = {"name": "plate", "text": "a flat plate 80 by 40 mm", "interfaces": [], "loads": [], "size_mm": {"x": {"eq": 80.0}, "y": {"eq": 40.0}}}
    ok = {"verb": "make", "module": "cad", "job": {"spec": spec}, "assumed": [], "missing": [], "refused": None}
    m.parse = lambda t: ok
    r = P.parse("a flat plate 80 by 40 mm")
    assert r["verb"] == "make" and r["job"]["spec"] == spec and {i["key"]: i["value"] for i in r["inputs"]}["size_x"] == 80 and P.parse("a clamp that opens 80 mm")["job"] == {"opening_mm": 80}
    for other in ({"verb": "rocket"}, {"verb": "spring"}, {"refused": "No."}):
        m.parse = lambda t, other=other: {**ok, **other}
        assert P.parse("a flat plate 80 by 40 mm")["refused"] == P.adapter("a flat plate 80 by 40 mm")["refused"]

    def boom(t):
        raise RuntimeError
    m.parse = boom
    assert P.parse("a clamp that opens 80 mm")["verb"] == "clamp"
    assert P.parse("a toaster")["refused"]


def test_a_load_is_placed_in_words_and_what_it_already_is_is_no_change():
    from phlasma.app import parse
    a = parse.parse("An oak shelf bracket 10 inches deep that holds 40 lb, three #10 wood screws into a stud, two screws up into the shelf")
    edit = lambda t: parse.edit(t, "make", a["job"])
    texts = lambda r: [c["text"] for c in r["changes"]]
    same = edit("put the 40 lb load 10 inches from the wall")
    assert not same["changes"] and not same["refused"] and not same["unread"] and "already" in same["understood"]
    for t in ("put the 40 lb load 6 inches from the wall", "load 6 in out", "load at 6 inches"):
        assert texts(edit(t)) == ["Distance from the wall 10 \u2192 6 in"]
    assert "Shelf screws: distance apart" in texts(edit("shelf screws 2 inches apart"))[0]
    moved = texts(edit("make it 8 inches deep"))          # the size that was asked for first, then every one that moves with it
    assert moved[0] == "Depth 10 \u2192 8 in" and any(x.startswith("Wall screws: distance apart") for x in moved) and any(x.startswith("Distance from the wall") for x in moved)
    no = edit("make it wavy")
    assert no["refused"] and no["job"] == a["job"] and not no["changes"]


@pytest.mark.parametrize("word, grades", [("inconel", ("Inconel 625", "Inconel 718")), ("monel", ("Monel 400",))])
def test_a_makers_name_asks_for_its_grade(word, grades):
    r = parse.parse(f"A {word} spacer 30 mm outside, 10 mm hole, 20 mm long")
    assert all(g in r["refused"] for g in grades) and "no figures" not in r["refused"]
