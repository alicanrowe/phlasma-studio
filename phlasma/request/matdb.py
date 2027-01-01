"""Materials the request path can judge: cad/materials.py plus the common ones it lacks. One isotropic record per material, in MPa and g/cm3.

`checked` says what was done with the source on 1 Jan 2027:
  "read"     the figure was read in the named document
  "extract"  the figure was read in a search engine's extract of the named page (the page itself refused the download)
  "cad"      the record comes from cad/materials.py and carries that table's own note
Typical values, not design minimums, unless the source gives a minimum. For a real part use the mill certificate or the filament maker's sheet.

Direction. The FEA is isotropic, so a material that is not is judged on its WEAKEST direction everywhere, whatever the print or grain direction:
  printed plastics   `sy` = the strength across the layers (Z). `layer_knockdown` = Z / in-plane from the same sheet. `sy_inplane` is kept for information only.
  plywood            `sy` = the lowest of the characteristic tension, compression and bending strengths across the face grain.
  solid wood         `sy` = tension perpendicular to the grain, E = the tangential modulus. Very cautious: a well oriented oak part is far stronger.
`sy` is what the safety factor is taken against. For plastics and wood it is the breaking or yield strength the source gives (`basis` says which).
`sf` is the safety factor used when the request states none: 2 for ductile metals, 3 for plastics and wood (MY CHOICE: the plastics creep, the printed and
wood values scatter by tens of percent between batches, and neither yields gently)."""
from ..cad.materials import MATERIALS as _CAD

MY = "MY CHOICE"
_AERO = "https://www.aerospacemetals.com/wp-content/uploads/2023/06/Aluminum-5052-H32.pdf"
_RIGA = "Riga Wood Plywood Handbook (finieris.com, 2026/05), Riga Ply sanded 12 mm / 9 ply"


def _m(family, E, nu, sy, sut, rho, source, nu_source, checked="read", basis="yield", **kw):
    return {"family": family, "E": float(E), "nu": nu, "sy": float(sy), "sut": float(sut), "rho": rho, "source": source, "nu_source": nu_source, "checked": checked,
            "basis": basis, "sf": kw.pop("sf", 2.0 if family == "metal" else 3.0), "isotropic": kw.pop("isotropic", True), **kw}


def _printed(E, nu, sz, sxy, rho, source, nu_source, **kw):
    return _m("printed", E, nu, sz, sz, rho, source, nu_source, sy_inplane=sxy, layer_knockdown=round(sz / sxy, 3), isotropic=False, **kw)


def _cad(key, nu, nu_source):
    m = _CAD[key]
    return _m("metal", m["E"] * 1000.0, nu, m["sy"], m["sut"], m["rho"] / 1000.0, m["source"] + " [" + m["checked"] + "]", nu_source, checked="cad")


MATERIALS = {
    # ------------------------------------------------------------ metals
    "6061_T6": _cad("6061_T6", 0.33, "en.wikipedia.org/wiki/6061_aluminium_alloy (0.33, read)"),
    "5052_H32": _m("metal", 70300, 0.33, 193, 228, 2.68, "Aluminum Association typical values as printed in " + _AERO, "same sheet"),
    "7075_T6": _m("metal", 71700, 0.33, 503, 572, 2.81, "Aluminum Association typical values, quickparts.com Aluminum-7075.pdf (yield, E, density); ultimate 572 is the textbook typical value, not re-read and not used by a check",
                  "same sheet", checked="extract"),
    "304_annealed": _cad("304_annealed", 0.29, "MatWeb derived 304 datasheet, scribd.com/document/433137610 (0.29, extract)"),
    "316_annealed": _m("metal", 193000, 0.28, 205, 515, 8.0, "upmet.com 316-316l.pdf (annealed minimum yield 30 ksi = 205 MPa); E 193 GPa AK Steel and MatWeb sheets; ultimate 515 is the usual ASTM A240 minimum, not re-read and not used by a check",
                       "rolledalloys.com 316/316L data sheet (0.28)", checked="extract"),
    "1018_cold_drawn": _cad("1018_cold_drawn", 0.29, "low carbon steel 0.29, gneesteel.com A1008 page (read)"),
    "A36": _m("metal", 200000, 0.26, 250, 400, 7.8, "en.wikipedia.org/wiki/A36_steel: minimum yield 250 MPa, ultimate 400 to 550 MPa", "same page (0.26; other tables give 0.29)"),
    "A1008_CS": _m("metal", 200000, 0.29, 140, 275, 7.85, "cold rolled sheet, ASTM A1008 CS type B typical yield 140 to 275 MPa: gneesteel.com/news/industry-news/268.html. The LOW end is used. Ultimate is set to the top of that yield band and is not used by a check",
                   "same page (0.29)"),
    "4140_annealed": _m("metal", 190000, 0.29, 415, 655, 7.85, "alloysintl.com alloy-steel-4140 (415 / 655 MPa, 7.85); E 190 GPa makeitfrom.com annealed 4140 (the low end of 190 to 210)", "makeitfrom.com (0.29)", checked="extract"),
    "brass_C360": _m("metal", 96500, 0.31, 103, 360, 8.5, "C36000 half hard bar: McMaster-Carr 8954K517 (yield 15 ksi, E 14000 ksi, the lowest of the yields listed by three sellers, 15 to 25 ksi); ultimate makeitfrom.com",
                     "onlinemetals.com alloy 360 (0.31)", checked="extract"),
    "Ti_6Al_4V": _m("metal", 113800, 0.342, 880, 950, 4.43, "aerospacemetals.com Titanium-Ti-6Al-4V-Grade-5-Annealed.pdf; ultimate 950 is the textbook typical value, not re-read and not used by a check", "same sheet", checked="extract"),
    # ------------------------------------------------------------ machined plastics
    "delrin": _m("plastic", 3100, 0.35, 76.5, 76.5, 1.42, "Delrin 150, plasticsintl.com delrin-150-data-sheet.pdf: tensile yield 11,100 psi, modulus 450,000 psi, 1.42", MY + ": 0.35, no measured value found for acetal; 0.30 to 0.40 moves these results by a few percent"),
    "acrylic_cast": _m("plastic", 3100, 0.35, 72.4, 72.4, 1.19, "Plexiglas G data sheet 2021 (10,500 psi, 450,000 psi); density McMaster-Carr 8560K172. Brittle: this is the breaking strength", "same sheet (0.35)", checked="extract",
                       basis="break"),
    # ------------------------------------------------------------ printed plastics, 100 % infill (see the module docstring for the direction rule)
    "PLA": _printed(2200, 0.35, 37.6, 50.8, 1.24, "Prusament PLA technical data sheet v1.0 (ISO 527-1 printed specimens, 100 % infill): yield 50.8 flat, 59.3 on edge, 37.6 +- 4.0 upright; E 2.2 to 2.4 GPa", "pmc.ncbi.nlm.nih.gov PMC10096656 (0.35, extract)"),
    "PETG": _printed(1400, 0.38, 30.0, 47.0, 1.27, "Prusament PETG technical data sheet v1.0 (ISO 527-1 printed specimens, 100 % infill): yield 47 flat, 50 on edge, 30 +- 5 upright; E 1.5 flat, 1.4 GPa upright", MY + ": 0.38, no measured value found for printed PETG"),
    "ABS": _printed(1590, 0.35, 32.0, 41.0, 1.05, "Bambu ABS technical data sheet V2.0: tensile strength 41 flat, 32 +- 2 upright; E is the BENDING modulus upright, 1590 (its tensile modulus, 3800, is not believable for ABS)", "Machinery's Handbook 31st ed., unfilled ABS 0.35 (extract)",
                    basis="break"),
    "nylon_PA6": _printed(660, 0.39, 13.7, 34.3, 1.12, "Polymaker PolyMide CoPA (PA6/66) technical data sheet V5.5, the WET (moisture conditioned) row: tensile strength 34.3 flat, 13.7 +- 1.2 upright, E 724 / 660. Dry it is 78.0 / 45.8 MPa, but nylon does not stay dry",
                          "nylon 6.6, Callister via amesweb.info/Materials/Poissons_Ratio_of_Polymers.aspx (0.39, extract)", basis="break"),
    # ------------------------------------------------------------ wood
    "birch_ply": _m("wood", 8400, 0.30, 27.1, 36.4, 0.68, _RIGA + ": characteristic compression across the face grain 27.1, tension 36.4, bending 38.0 (tables 4.4 to 4.6); E across 8400 (table 4.10). No load-duration or moisture factor applied; "
                    "the much weaker rolling shear between plies is NOT checked. Density from cad/part.py", MY + ": 0.30, a crossbanded panel's in-plane value is lower", basis="characteristic strength", isotropic=False),
    "white_oak": _m("wood", 890, 0.30, 5.5, 5.5, 0.68, "FPL Wood Handbook ch. 5 (research.fs.usda.gov 62244): white oak 12 % moisture, tension perpendicular to grain 5500 kPa (table 5-3a); E = 12300 x ET/EL 0.072 (table 5-1); specific gravity 0.68",
                    "table 5-2, mu_TR 0.300", basis="break across the grain", isotropic=False),
}

# everyday names -> key. A bare family name takes the commonest grade; `resolve` says so, so that the caller can list it in `assumed`.
ALIASES = {
    "aluminium": "6061_T6", "aluminum": "6061_T6", "6061": "6061_T6", "5052": "5052_H32", "7075": "7075_T6", "stainless": "304_annealed", "stainless steel": "304_annealed", "304": "304_annealed",
    "316": "316_annealed", "316l": "316_annealed", "1018": "1018_cold_drawn", "steel": "A36", "mild steel": "A36", "low carbon steel": "A36", "a36": "A36", "sheet steel": "A1008_CS", "cold rolled steel": "A1008_CS",
    "cold rolled sheet": "A1008_CS", "a1008": "A1008_CS", "4140": "4140_annealed", "brass": "brass_C360", "360 brass": "brass_C360", "c360": "brass_C360", "titanium": "Ti_6Al_4V", "ti-6al-4v": "Ti_6Al_4V",
    "delrin": "delrin", "acetal": "delrin", "pom": "delrin", "acrylic": "acrylic_cast", "plexiglass": "acrylic_cast", "pmma": "acrylic_cast", "pla": "PLA", "petg": "PETG", "abs": "ABS", "nylon": "nylon_PA6", "pa6": "nylon_PA6",
    "birch plywood": "birch_ply", "plywood": "birch_ply", "ply": "birch_ply", "birch ply": "birch_ply", "oak": "white_oak", "white oak": "white_oak",
}
PROCESSES = {"metal": ("cnc", "laser", "sheet"), "plastic": ("cnc", "laser"), "printed": ("fdm",), "wood": ("cnc", "laser")}


def resolve(name):
    """a key, or an everyday name -> key. KeyError with the known names when there is no record: never a guess"""
    if name in MATERIALS:
        return name
    low = str(name).strip().lower()
    by_low = {k.lower(): k for k in MATERIALS}
    key = by_low.get(low) or by_low.get(low.replace(" ", "_").replace("-", "_")) or ALIASES.get(low)
    if key is None:
        raise KeyError(f"no material record for {name!r}; known: {', '.join(MATERIALS)}")
    return key


def get(name):
    """the record, with its key under "key" """
    k = resolve(name)
    return {**MATERIALS[k], "key": k}


def default_process(mat):
    return PROCESSES[mat["family"]][0]


def default_for(process):
    """the material used when the request names none (MY CHOICE); the judge marks every row that uses it "assumed" """
    return {"fdm": "PLA", "sheet": "5052_H32"}.get(process, "6061_T6")
