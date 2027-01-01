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
    for job, col, label in (({}, "black", "black leather, 1.2 mm"), ({"material": "twill"}, "navy", "navy cotton twill, 8 oz"), ({"colour": "oxblood"}, "oxblood", "oxblood leather, 1.2 mm")):
        garment_view.cloth(str(tmp_path), job)
        c = json.load(open(tmp_path / "view" / "cloth.json"))
        assert c["colour"] == col and c["material"]["label"] == label and c["material"]["color"] == block.COLOUR[col] and (tmp_path / c["material"]["normal_map"]).exists()
