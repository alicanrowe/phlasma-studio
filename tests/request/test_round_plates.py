"""Round plates from plain words: discs, bolt circles, slots on a circle at any angle. Read by the built-in reader, and two of them built and measured back"""
import json
import math
import os

import pytest

from phlasma.request import schema as S
from phlasma.request.parse import parse

pytest.importorskip("build123d")


def read(text):
    r = parse(text)
    return r["refused"], (r["job"].get("spec") or {})


@pytest.mark.parametrize("text,d,t", [
    ("circular brass plate, 75 mm across, 3 mm thick", 75, 3),
    ("a 220 mm round steel plate 12 mm thick", 220, 12),
    ("9 mm thick aluminium plate, round, 140 mm diameter", 140, 9),
    ("round plywood board 350 mm across, 15 mm thick", 350, 15),
    ("a circle of 4 mm steel 65 mm across", 65, 4),
    ("4 inch round steel plate, 1/8 inch thick", 101.6, 3.175)])
def test_plain_discs(text, d, t):
    no, spec = read(text)
    assert no is None
    assert spec["size_mm"]["x"]["eq"] == spec["size_mm"]["y"]["eq"] == pytest.approx(d) and spec["size_mm"]["z"]["eq"] == pytest.approx(t)
    assert "material" not in spec["name"]


@pytest.mark.parametrize("text,n,D,w,length,turned", [
    ("round steel plate 170 mm diameter, 8 mm thick, with three slots 9 mm wide and 28 mm long on a 115 mm circle", 3, 115, 9, 28, 0),
    ("round steel plate 170 mm diameter, 8 mm thick, with five slots on a 115 mm circle, 9 mm wide and 28 mm long", 5, 115, 9, 28, 0),
    ("round steel plate 170 mm diameter, 8 mm thick, with seven 9 x 28 mm slots evenly spaced around a 115 mm circle, tangential", 7, 115, 9, 28, 90)])
def test_slots_on_a_circle(text, n, D, w, length, turned):
    no, spec = read(text)
    assert no is None
    slots = [f for f in spec["interfaces"] if f["kind"] == "slot"]
    assert len(slots) == n
    for i, f in enumerate(slots):
        a = 360 * i / n
        assert math.hypot(*f["at"][:2]) == pytest.approx(D / 2, abs=1e-5) and math.degrees(math.atan2(f["at"][1], f["at"][0])) % 360 == pytest.approx(a, abs=1e-4)
        assert (f["w_mm"], f["l_mm"]) == (w, length)
        c, s = S.turn(f["along"])
        assert abs(c * math.cos(math.radians(a + turned)) + s * math.sin(math.radians(a + turned))) == pytest.approx(1, abs=1e-6)


@pytest.mark.parametrize("text", [
    "round steel plate 150 mm diameter 6 mm thick with three curved slots 8 mm wide and 40 mm long on a 100 mm circle",          # an arc is another shape
    "semicircular steel plate 150 mm across 6 mm thick", "round steel plate 150 mm across, 6 mm thick, 100 mm wide"])
def test_what_is_not_such_a_plate_is_not_read_as_one(text):
    assert read(text)[0]


def test_round_words_about_something_else_leave_the_plate_square():
    for text in ("steel plate 110 x 70 x 5 mm with a round hole 20 mm in the middle", "steel plate 120 x 80 x 6 mm with round corners and four M5 holes"):
        no, spec = read(text)
        assert no is None and spec["size_mm"]["x"]["eq"] != spec["size_mm"]["y"]["eq"]


def run(text, out):
    from phlasma.core.jobs import BadJob
    from phlasma.request.run import make
    try:
        make({"text": text}, str(out), lambda *a, **k: None)
    except BadJob:
        pass
    with open(os.path.join(out, "make.json")) as f:
        return json.load(f)


def test_holes_bore_and_turned_slots_are_built_and_measured_back(tmp_path):
    d = run("round aluminium plate, 170 mm diameter, 9 mm thick, 35 mm centre hole, four M6 holes on a 75 mm bolt circle and three 8 x 24 mm slots on a 130 mm circle", tmp_path)
    assert d["status"] == "verified", d["reason"]
    rows = {r["name"]: r for r in d["rows"]}
    for i in (1, 2, 3):
        for what in ("width", "length", "position"):
            assert rows[f"slot{i}: slot {what} error"]["value"] < 0.01
    from build123d import import_step
    want = math.pi * (85 ** 2 - 17.5 ** 2 - 3 * 4 ** 2) - 3 * 8 * 16
    got = import_step(d["files"]["step"]).volume / 9
    assert want - 4 * math.pi * 3.5 ** 2 < got < want - 4 * math.pi * 3.1 ** 2          # four M6 clearance holes, 6.4 to 7 mm
    assert d["files"]["dxf"] and d["files"]["drawing_svg"]


def test_slots_that_meet_are_refused(tmp_path):
    d = run("round steel plate 100 mm across, 6 mm thick, with twelve slots 10 mm wide and 30 mm long on a 50 mm circle", tmp_path)
    assert d["status"] == "refused" and "cut into each other" in d["reason"]


def test_a_slot_turned_the_wrong_way_fails():
    """the measuring itself: a slot at 30 degrees asked for at 50"""
    from build123d import Box, Plane, Pos, Rot, SlotOverall, extrude

    from phlasma.request.judge import _slot
    from phlasma.request.measure import Measured
    M = Measured(Box(80, 80, 6) - extrude(Plane.XY * Pos(10, 5) * Rot(0, 0, 30) * SlotOverall(30, 8), 10, both=True))
    w = {"n": [0, 0, 1], "at": [10, 5, 3], "w_mm": 8, "l_mm": 30}
    assert all(r["ok"] for r in _slot(M, {**w, "along": 30.0}, "s")[0])
    assert not all(r["ok"] for r in _slot(M, {**w, "along": 50.0}, "s")[0])
    assert not all(r["ok"] for r in _slot(M, {**w, "along": 150.0}, "s")[0])
