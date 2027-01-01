"""Garment requests in plain words become measurements."""
import pytest

from phlasma.app import garment_cues


@pytest.mark.parametrize("text,verb,want", [
    ("a sleeveless leather vest for a 100 cm chest, 62 cm long", "vest", {"chest_mm": 1000, "length_mm": 620, "material": "leather"}), ("an A-line skirt, 76 cm waist, 55 cm long", "skirt", {"waist_mm": 760, "length_mm": 550}),
    ("brown waistcoat chest 42 in waist 36 in length 26 inches", "vest", {"chest_mm": 1066.8, "waist_mm": 914.4, "length_mm": 660.4, "colour": "brown"}), ("skirt: waist 70, hips 96, length 50", "skirt", {"waist_mm": 700, "hip_mm": 960, "length_mm": 500})])
def test_reads_requests(text, verb, want):
    r = garment_cues.parse(text)
    assert r["verb"] == verb and r["job"] == want


def test_not_a_garment():
    assert garment_cues.parse("a C-clamp that opens 80 mm") is None


def test_the_colour_said_is_the_colour_made():
    """twill is hung in navy unless a colour is asked for, and the sentence says so; a colour that isn't here is named, not dropped"""
    from phlasma.app import garment_view
    r = garment_cues.parse("a denim vest, 100 cm chest")
    assert r["job"]["colour"] == "navy" and {a["key"] for a in r["assumed"]} >= {"material", "colour"}
    assert garment_cues.parse("a black denim vest, 100 cm chest")["job"]["colour"] == "black" and garment_cues.parse("a red vest, 100 cm chest")["job"]["colour"] == "oxblood"
    r = garment_cues.parse("a green skirt, 76 cm waist")
    assert r["job"]["colour"] == "black" and "green" in next(a["why"] for a in r["assumed"] if a["key"] == "colour")
    row, = [i for i in garment_view._inputs({"verb": "vest", "job": {"chest_mm": 1000, "material": "twill"}}, {"why": {}, "material": {"colour": "navy"}}) if i["key"] == "colour"]
    assert row["value"] == "navy"


def test_the_cloth_falls_in_its_own_colour(tmp_path):
    pytest.importorskip("warp")
    import json

    from phlasma.app import garment_view
    from phlasma.garment import block
    for job, col, label in (({}, "black", "black leather, 0.8 mm"), ({"material": "twill"}, "navy", "navy cotton twill, 8 oz"), ({"colour": "oxblood"}, "oxblood", "oxblood leather, 0.8 mm")):
        garment_view.cloth(str(tmp_path), job)
        c = json.load(open(tmp_path / "view" / "cloth.json"))
        assert c["colour"] == col and c["material"]["label"] == label and c["material"]["color"] == block.COLOUR[col] and (tmp_path / c["material"]["normal_map"]).exists()


@pytest.mark.parametrize("text,want", [
    ("a leather vest, 42 inch chest, 26 inches long", {"waist_mm": 37.25, "hip_mm": 42, "ease_mm": 3, "shoulder_mm": 18.5, "neck_drop_mm": 8, "allowance_mm": 0.375, "width_mm": 60}),
    ("A-line skirt, 30 in waist, 22 in long", {"hip_mm": 39.5, "ease_mm": 1.5, "waist_ease_mm": 0.75, "flare_mm": 7, "allowance_mm": 0.375, "width_mm": 60})])
def test_inches_are_assumed_in_round_inches(text, want):
    got = {a["key"]: a["value"] / 25.4 for a in garment_cues.parse(text)["assumed"] if a["key"] in want}
    assert got == pytest.approx(want, abs=1e-4)
    assert garment_cues.parse("vest, chest 37 1/4 in, length 24 1/2 in")["job"] == {"chest_mm": 946.15, "length_mm": 622.3}


def test_every_size_is_settled_before_it_runs_and_the_run_uses_just_those():
    from phlasma.app.catalog import CATALOG
    from phlasma.garment import block
    for text in ("a vest for a 104 cm chest", "a round neck vest for a woman, 92 cm chest", "a skirt with a 71 cm waist", "a 42 in chest vest"):
        r = garment_cues.parse(text)
        job = {**r["job"], **{a["key"]: a["value"] for a in r["assumed"]}}
        assert {i["key"] for i in CATALOG[r["verb"]]["inputs"] if i["type"] == "number"} <= set(job)
        m, why, _ = getattr(block, "measure_" + r["verb"])(job)
        assert not why and all(m[k[:-3]] == pytest.approx(v) for k, v in job.items() if k.endswith("_mm") and k[:-3] in m)


def test_assumed_sizes_follow_the_one_that_changed_and_stated_ones_stay():
    r = garment_cues.parse("a vest for a 100 cm chest, 62 cm long")
    why, job = {a["key"]: a["why"] for a in r["assumed"]}, {**r["job"], **{a["key"]: a["value"] for a in r["assumed"]}}
    new, _ = garment_cues.follow("vest", {**job, "chest_mm": 1200}, why, job)
    assert (new["waist_mm"], new["hip_mm"], new["length_mm"]) == (1080, 1200, 620)
    new, _ = garment_cues.follow("vest", {**job, "chest_mm": 1200, "waist_mm": 1000}, {k: w for k, w in why.items() if k != "waist_mm"}, job)
    assert new["waist_mm"] == 1000
