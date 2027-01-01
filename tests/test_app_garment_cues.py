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
