"""skin mass from the layup"""
from phlasma.cad import laminate as L


def test_layers_add_up_and_bands_are_ordered():
    a = L.layup(plies_per_face=1, fabric_gsm=200.0, core_mm=3.0, core_kg_m3=60.0, bond_gsm=150.0, paint_gsm=200.0, structure=0.0)
    # two faces of one 200 g ply at 55 % fibre, 3 mm of 60 kg/m^3 foam, two bond lines, paint
    assert abs(a["nominal"] - (2 * 200 / 0.55 + 180 + 300 + 200) / 1000) < 1e-3
    assert a["light"] < a["nominal"] < a["heavy"]
    assert abs(sum(a["breakdown_g_m2"].values()) / 1000 - a["nominal"]) < 1e-3


def test_single_skin_has_no_core_or_bond_lines():
    a = L.layup(plies_per_face=3, core_mm=0.0, faces=1, structure=0.0)
    assert a["breakdown_g_m2"]["core"] == 0 and a["breakdown_g_m2"]["adhesive"] == 0
    assert abs(L.skin_mass_kg(1e6, a) - a["nominal"]) < 1e-9
