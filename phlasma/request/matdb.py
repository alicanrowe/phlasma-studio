"""Materials the request path can judge: cad/materials.py plus the common ones it lacks. One record per material, in MPa and g/cm3.

`checked` says what was done with the source on 1 Jan 2027:
  "read"     the figure was read in the named document
  "extract"  the figure was read in a search engine's extract of the named page (the page itself refused the download)
  "cad"      the record comes from cad/materials.py and carries that table's own note
Typical values, not design minimums, unless the source gives a minimum. For a real part use the mill certificate or the filament maker's sheet.

Direction. Solid wood has a grain, and is solved and judged with it (`grain` of its record, and grain.py). Every other material is solved as isotropic, so one that is not is judged on its
WEAKEST direction everywhere, whatever the print direction:
  printed plastics   `sy` = the strength across the layers (Z). `layer_knockdown` = Z / in-plane from the same sheet. `sy_inplane` is kept for information only.
  plywood            `sy` = the lowest of the characteristic tension, compression and bending strengths across the face grain.
  solid wood         `sy` = tension perpendicular to the grain and `E` = the tangential modulus, for the hand rules that know no direction. The judge reads every stress with its direction and gives
                     it as the pull across the grain that would use up as much of the wood's strength (grain.py), so that `sy` is what it is held to.
`sy` is what the safety factor is taken against. For plastics and wood it is the breaking or yield strength the source gives (`basis` says which).
`sf` is the safety factor used when the request states none: 2 for ductile metals, 3 for plastics and wood (MY CHOICE: the plastics creep, the printed and
wood values scatter by tens of percent between batches, and neither yields gently)."""
import re

from ..cad.materials import MATERIALS as _CAD
from .matdb_more import RECORDS

MY = "MY CHOICE"
_AERO = "https://www.aerospacemetals.com/wp-content/uploads/2023/06/Aluminum-5052-H32.pdf"
_RIGA = "Riga Wood Plywood Handbook (finieris.com, 2026/05), Riga Ply sanded 12 mm / 9 ply"


def _m(family, E, nu, sy, sut, rho, source, nu_source, checked="read", basis="yield", **kw):
    return {"family": family, "E": float(E), "nu": nu, "sy": float(sy), "sut": float(sut), "rho": rho, "source": source, "nu_source": nu_source, "checked": checked,
            "basis": basis, "sf": kw.pop("sf", 2.0 if family == "metal" else 3.0), "isotropic": kw.pop("isotropic", True), **kw}


def _printed(E, nu, sz, sxy, rho, source, nu_source, **kw):
    return _m("printed", E, nu, sz, sz, rho, source, nu_source, sy_inplane=sxy, layer_knockdown=round(sz / sxy, 3), isotropic=False, **kw)


ROLLING = 0.18          # shear strength across the grain over that along it: 18 to 28 % in the few tests there are, FPL-GTR-282 page 5-15 ("rolling shear strength"); the lower is used


def _wood(tree, g, strength, ratio, mu, note=""):
    """a solid wood with its grain. EL is the bending modulus as printed: the handbook adds 10 % to take the shear out of it, which is left out (MY CHOICE, on the soft side). Across the grain the ring
    direction of a board is not known, so the wood is taken as equally soft and weak every way across (the tangential modulus, the softer one)"""
    mor, el, cl, cr, s, t = strength
    return _m("wood", el * ratio[0], 0.30, t, t, g * 1.12, f"{tree}: FPL-GTR-282 Wood Handbook ch. 5, research.fs.usda.gov/treesearch/62244, tables 5-1 to 5-3a, 12 % moisture, averages of clear straight-grained wood" + (f"; {note}" if note else "")
              + ". Specific gravity is ovendry weight on the volume at 12 %, so a dry board weighs 1.12 times that", MY + ": 0.30, for hand rules that know no direction; the judge solves with the two of table 5-2, mu_LT and mu_RT, in `grain`", basis="break across the grain", isotropic=False,
              grain={"EL": float(el), "ET": round(el * ratio[0], 1), "GLT": round(el * ratio[1], 1), "nuLT": mu[0], "nuTT": mu[1], "tension": float(mor), "crush": float(cl), "tension_across": float(t), "crush_across": float(cr), "shear": float(s), "shear_across": round(ROLLING * s, 2)})


def _cad(key, nu, nu_source):
    m = _CAD[key]
    return _m("metal", m["E"] * 1000.0, nu, m["sy"], m["sut"], m["rho"] / 1000.0, m["source"] + " [" + m["checked"] + "]", nu_source, checked="cad")


MATERIALS = {
    # ------------------------------------------------------------ metals
    "6061_T6": _cad("6061_T6", 0.33, "en.wikipedia.org/wiki/6061_aluminium_alloy (0.33, read)"),
    "5052_H32": _m("metal", 70300, 0.33, 193, 228, 2.68, "Aluminum Association typical values as printed in " + _AERO, "same sheet"),
    "7075_T6": _m("metal", 71700, 0.33, 503, 572, 2.81, "Aluminum Association typical values, quickparts.com Aluminum-7075.pdf (yield, E, density); ultimate 572 is the textbook typical value, not re-read and not used by a check",
                  "same sheet", checked="extract"),
    "6082_T6": _m("metal", 70000, 0.33, 240, 275, 2.70, "6082-T6/T651 plate, BS EN 485-2 minimums: proof 255 MPa from 6 to 12.5 mm, 240 from 12.5 to 150, ultimate 300 / 295 / 275: aalco.co.uk 6082-T6~T651 Plate data sheet (read 2 Jan 2027); the lowest is used. E 70 GPa, 2.70 there as well", "as 6061 (0.33)"),
    "6063_T6": _m("metal", 69500, 0.33, 160, 195, 2.70, "6063-T6 extrusions, BS EN 755-2 minimums: proof 170 MPa up to 150 mm bar and 10 mm walls, 160 above, ultimate 215 / 195: rightonblackburns.co.uk 6063 T6 Bar Extrusion (read 2 Jan 2027); the lower is used. E 69.5 GPa, 2.70: aalco.co.uk 6063 T6 (extract)", "as 6061 (0.33)"),
    "304_annealed": _cad("304_annealed", 0.29, "MatWeb derived 304 datasheet, scribd.com/document/433137610 (0.29, extract)"),
    "316_annealed": _m("metal", 193000, 0.28, 205, 515, 8.0, "upmet.com 316-316l.pdf (annealed minimum yield 30 ksi = 205 MPa); E 193 GPa AK Steel and MatWeb sheets; ultimate 515 is the usual ASTM A240 minimum, not re-read and not used by a check",
                       "rolledalloys.com 316/316L data sheet (0.28)", checked="extract"),
    "304L_annealed": _m("metal", 193000, 0.29, 170, 485, 8.0, "304L, ASTM A240 minimum: yield 25 ksi = 170 MPa, ultimate 70 ksi = 485: atimaterials.com ATI 304L and azom.com article 965 (read 2 Jan 2027); E and density as 304", "as 304_annealed", checked="extract"),
    "316L_annealed": _m("metal", 193000, 0.28, 170, 485, 8.0, "316L, ASTM A240 minimum: yield 25 ksi = 170 MPa, ultimate 70 ksi = 485: upmet.com 316-316l.pdf and rolledalloys.com (read 2 Jan 2027); E and density as 316", "as 316_annealed", checked="extract"),
    "1018_cold_drawn": _cad("1018_cold_drawn", 0.29, "low carbon steel 0.29, gneesteel.com A1008 page (read)"),
    "A36": _m("metal", 200000, 0.26, 250, 400, 7.8, "en.wikipedia.org/wiki/A36_steel: minimum yield 250 MPa, ultimate 400 to 550 MPa", "same page (0.26; other tables give 0.29)"),
    "A1008_CS": _m("metal", 200000, 0.29, 140, 275, 7.85, "cold rolled sheet, ASTM A1008 CS type B typical yield 140 to 275 MPa: gneesteel.com/news/industry-news/268.html. The LOW end is used. Ultimate is set to the top of that yield band and is not used by a check",
                   "same page (0.29)"),
    "4140_annealed": _m("metal", 190000, 0.29, 415, 655, 7.85, "alloysintl.com alloy-steel-4140 (415 / 655 MPa, 7.85); E 190 GPa makeitfrom.com annealed 4140 (the low end of 190 to 210)", "makeitfrom.com (0.29)", checked="extract"),
    "brass_C360": _m("metal", 96500, 0.31, 103, 360, 8.5, "C36000 half hard bar: McMaster-Carr 8954K517 (yield 15 ksi, E 14000 ksi, the lowest of the yields listed by three sellers, 15 to 25 ksi); ultimate makeitfrom.com",
                     "onlinemetals.com alloy 360 (0.31)", checked="extract"),
    "Ti_6Al_4V": _m("metal", 113800, 0.342, 880, 950, 4.43, "aerospacemetals.com Titanium-Ti-6Al-4V-Grade-5-Annealed.pdf; ultimate 950 is the textbook typical value, not re-read and not used by a check", "same sheet", checked="extract"),
    "S235": _m("metal", 210000, 0.30, 225, 360, 7.8, "S235JR, minimum yield 235 MPa to 16 mm and 225 above, ultimate 360 to 510: salzgitter-flachstahl.de non-alloy structural steels; the value above 16 mm is used. E and density from Ovako's S355J2 sheet",
               "steelnavigator.ovako.com S355J2 (0.3, all carbon steels there)"),
    "S355": _m("metal", 210000, 0.30, 345, 470, 7.8, "S355J2, minimum yield 355 MPa to 16 mm and 345 to 40, ultimate 490 to 630: steelnavigator.ovako.com S355J2 data sheet and salzgitter-flachstahl.de; the value for 16 to 40 mm is used. Thicker than 40 mm it is lower (335, 325)",
               "same sheet (0.3)"),
    "C45": _m("metal", 210000, 0.30, 280, 590, 7.8, "C45 as rolled (+AR), steelnavigator.ovako.com C45 data sheet, variant SB1672: minimum yield 320 to 16 mm, 310 to 40, 300 to 63, 280 to 120; the lowest is used. Quenched and tempered it is 430 and over, and then needs to be said",
              "same sheet (0.3)"),
    "galvanised_CS": _m("metal", 200000, 0.29, 140, 270, 7.85, "galvanised commercial sheet: EN 10346 DX51D states no minimum yield (Tata Steel table, ultimate 270 to 500, extract), so the low end of plain cold rolled sheet is used, as A1008_CS. "
                        "The structural grade A653 SS33 has 33 ksi = 227 MPa (steeldynamics.com, read) and has to be asked for. Zinc adds nothing to the strength", "as A1008_CS (0.29)"),
    "bronze_C932": _m("metal", 100000, 0.35, 138, 241, 8.91, "C93200 (SAE 660) bearing bronze, ASTM B505 minimum yield 20 ksi = 138 MPa and ultimate 241, E 100 GPa: concast.com/c93200.php", "makeitfrom.com UNS C93200 (0.35, extract)"),
    # ------------------------------------------------------------ flat laminate
    "cfrp_plate": _m("composite", 10300, 0.30, 443, 443, 1.47, "Easy Composites CFS-RI quasi-isotropic sheet, technical data sheet v2.3: the LOWEST tensile strength (3 mm, 45 deg) and the lowest E of any kind (3 mm in bending, 10.3; in tension it is 27 to 47 GPa), the highest density. "
                     "Flat plate only. Compression, bearing and the strength between the plies are not in the sheet and not checked", MY + ": 0.30; a quasi-isotropic laminate's own value", basis="break", isotropic=False, sf=4.0),
    # ------------------------------------------------------------ machined plastics
    "POM_C": _m("plastic", 2800, 0.35, 67, 67, 1.41, "acetal copolymer, Ensinger TECAFORM AH black data sheet: tensile yield 67 MPa, modulus 2800, 1.41", MY + ": 0.35, as delrin", checked="extract"),
    "delrin": _m("plastic", 3100, 0.35, 76.5, 76.5, 1.42, "Delrin 150, plasticsintl.com delrin-150-data-sheet.pdf: tensile yield 11,100 psi, modulus 450,000 psi, 1.42", MY + ": 0.35, no measured value found for acetal; 0.30 to 0.40 moves these results by a few percent"),
    "acrylic_cast": _m("plastic", 3100, 0.35, 72.4, 72.4, 1.19, "Plexiglas G data sheet 2021 (10,500 psi, 450,000 psi); density McMaster-Carr 8560K172. Brittle: this is the breaking strength", "same sheet (0.35)", checked="extract",
                       basis="break"),
    # ------------------------------------------------------------ printed plastics, 100 % infill (see the module docstring for the direction rule)
    "PLA": _printed(2200, 0.35, 37.6, 50.8, 1.24, "Prusament PLA technical data sheet v1.0 (ISO 527-1 printed specimens, 100 % infill): yield 50.8 flat, 59.3 on edge, 37.6 +- 4.0 upright; E 2.2 to 2.4 GPa", "pmc.ncbi.nlm.nih.gov PMC10096656 (0.35, extract)"),
    "PETG": _printed(1400, 0.38, 30.0, 47.0, 1.27, "Prusament PETG technical data sheet v1.0 (ISO 527-1 printed specimens, 100 % infill): yield 47 flat, 50 on edge, 30 +- 5 upright; E 1.5 flat, 1.4 GPa upright", MY + ": 0.38, no measured value found for printed PETG"),
    "ABS": _printed(1590, 0.35, 32.0, 41.0, 1.05, "Bambu ABS technical data sheet V2.0: tensile strength 41 flat, 32 +- 2 upright; E is the BENDING modulus upright, 1590 (its tensile modulus, 3800, is not believable for ABS)", "Machinery's Handbook 31st ed., unfilled ABS 0.35 (extract)",
                    basis="break"),
    "ASA": _printed(1650, 0.35, 31.0, 37.0, 1.05, "Bambu ASA technical data sheets: V3.0 tensile strength 37 +- 3 flat, 31 +- 4 upright (polyalkemi.no, extract; V2.0 says 52 and 35, so the lower is used); V2.0 (additive-x.com, read 2 Jan 2027) density 1.05, E is the BENDING modulus upright, 1650 (tensile 2120)", "as ABS (0.35)", basis="break"),
    "nylon_PA6": _printed(660, 0.39, 13.7, 34.3, 1.12, "Polymaker PolyMide CoPA (PA6/66) technical data sheet V5.5, the WET (moisture conditioned) row: tensile strength 34.3 flat, 13.7 +- 1.2 upright, E 724 / 660. Dry it is 78.0 / 45.8 MPa, but nylon does not stay dry",
                          "nylon 6.6, Callister via amesweb.info/Materials/Poissons_Ratio_of_Polymers.aspx (0.39, extract)", basis="break"),
    # ------------------------------------------------------------ wood
    "birch_ply": _m("wood", 8400, 0.30, 27.1, 36.4, 0.68, _RIGA + ": characteristic compression across the face grain 27.1, tension 36.4, bending 38.0 (tables 4.4 to 4.6); E across 8400 (table 4.10). No load-duration or moisture factor applied; "
                    "the much weaker rolling shear between plies is NOT checked. Density from cad/part.py", MY + ": 0.30, a crossbanded panel's in-plane value is lower", basis="characteristic strength", isotropic=False),
    # solid wood: FPL-GTR-282, Wood Handbook (2021), chapter 5 (research.fs.usda.gov/treesearch/62244, read 2 Jan 2027), averages of clear, straight-grained samples at 12 % moisture. Figures: specific
    # gravity | bending strength, modulus of elasticity, compression along the grain, compression across it (at its proportional limit), shear along the grain, tension across the grain (table 5-3a) |
    # ET/EL, the lower of GLR/EL and GLT/EL (table 5-1) | mu_LT, mu_RT (table 5-2)
    "white_oak": _wood("White oak", 0.68, (105.0, 12300, 51.3, 7.4, 13.8, 5.5), (0.072, 0.081), (0.428, 0.618), "GLT of white oak is not in table 5-1: red oak's 0.081, the lower of what is listed for oaks"),
    "red_oak": _wood("Northern red oak", 0.63, (99.0, 12500, 46.6, 7.0, 12.3, 5.5), (0.082, 0.081), (0.448, 0.560)),
    "ash": _wood("White ash", 0.60, (106.0, 12000, 51.1, 8.0, 13.2, 6.5), (0.080, 0.077), (0.440, 0.684)),
    "walnut": _wood("Black walnut", 0.55, (101.0, 11600, 52.3, 7.0, 9.4, 4.8), (0.056, 0.062), (0.632, 0.718)),
    "hard_maple": _wood("Sugar maple", 0.63, (109.0, 12600, 54.0, 10.1, 16.1, 4.6), (0.065, 0.063), (0.476, 0.774), "its tension across the grain is not in table 5-3a: black maple's 4.6, the other tree sold as hard maple"),
    "cherry": _wood("Black cherry", 0.50, (85.0, 10300, 49.0, 4.8, 11.7, 3.9), (0.086, 0.097), (0.428, 0.695)),
    "beech": _wood("American beech", 0.64, (103.0, 11900, 50.3, 7.0, 13.9, 7.0), (0.050, 0.061), (0.403, 0.682), "beech is not in tables 5-1 and 5-2: sweetgum's ratios, the lowest listed there for a hardwood this heavy or nearly (MY CHOICE)"),
    "yellow_pine": _wood("Loblolly pine, the weakest of the four sold as southern yellow pine", 0.51, (88.0, 12300, 49.2, 5.4, 9.6, 3.2), (0.078, 0.081), (0.292, 0.382)),
    "white_pine": _wood("Eastern white pine", 0.35, (59.0, 8500, 33.1, 3.0, 6.2, 2.1), (0.038, 0.048), (0.344, 0.410), "eastern white pine is not in tables 5-1 and 5-2: western white pine's ratios"),
}



# ---------------------------------------------------------------- the less common ones, matdb_more.py
COMMON = tuple(MATERIALS)               # the records above: what the program suggests by itself. The others are used only when the request names them
_SOFTWOOD = ("douglas_fir", "western_redcedar", "sitka_spruce", "western_hemlock")


def _more():
    out, woods = {}, [r["grain_rows"] for r in RECORDS if r.get("grain_rows") and r["key"] not in _SOFTWOOD]
    low = {k: min(w[k] for w in woods if w.get(k)) for k in ("compression_perpendicular", "tension_perpendicular", "ET_EL", "GLR_EL", "GLT_EL", "mu_LT", "mu_RT")}
    for r in RECORDS:
        src = r["source"] + f" [{r['condition']}]"
        if r.get("grain_rows"):
            g = {k: v if v else low.get(k) for k, v in r["grain_rows"].items()}
            gaps = [k for k in low if not r["grain_rows"].get(k)]
            tree = r["key"].replace("_", " ").capitalize()
            out[r["key"]] = _wood(tree, g["specific_gravity"], [g[k] for k in ("modulus_of_rupture", "modulus_of_elasticity", "compression_parallel", "compression_perpendicular", "shear_parallel", "tension_perpendicular")],
                                  (g["ET_EL"], min(g["GLR_EL"], g["GLT_EL"])), (g["mu_LT"], g["mu_RT"]), "not in the tables for this tree, so the lowest listed for a hardwood there is used (MY CHOICE): " + ", ".join(gaps) if gaps else "")
            continue
        kw = {"sf": 3.0} if r["basis"] == "break" or r.get("brittle") else {}
        if r["family"] == "printed":
            m = _printed(r["E"], r["nu"], r["sy"], r.get("sy_inplane") or r["sy"], r["rho"], src, r["nu_source"], checked=r["checked"], basis=r["basis"], **kw)
        else:
            m = _m(r["family"], r["E"], r["nu"], r["sy"], r["sut"], r["rho"], src, r["nu_source"], checked=r["checked"], basis=r["basis"], isotropic=r["family"] in ("metal", "plastic"), **kw)
        out[r["key"]] = {**m, "condition": r["condition"], "note": r.get("note", "")}
    return out


MATERIALS.update(_more())

# everyday names -> key. A bare family name takes the commonest grade; `resolve` says so, so that the caller can list it in `assumed`.
ALIASES = {
    "aluminium": "6061_T6", "aluminum": "6061_T6", "6061": "6061_T6", "5052": "5052_H32", "6082": "6082_T6", "6063": "6063_T6", "7075": "7075_T6", "stainless": "304_annealed", "stainless steel": "304_annealed", "304": "304_annealed",
    "316": "316_annealed", "316l": "316L_annealed", "304l": "304L_annealed", "1.4404": "316L_annealed", "1.4307": "304L_annealed", "1018": "1018_cold_drawn", "steel": "A36", "mild steel": "A36", "low carbon steel": "A36", "a36": "A36", "sheet steel": "A1008_CS", "cold rolled steel": "A1008_CS",
    "cold rolled sheet": "A1008_CS", "a1008": "A1008_CS", "4140": "4140_annealed", "brass": "brass_C360", "360 brass": "brass_C360", "c360": "brass_C360", "titanium": "Ti_6Al_4V", "ti-6al-4v": "Ti_6Al_4V",
    "delrin": "delrin", "acetal": "POM_C", "pom": "POM_C", "acetal homopolymer": "delrin", "pom-h": "delrin", "acetal copolymer": "POM_C", "pom-c": "POM_C", "acrylic": "acrylic_cast", "plexiglass": "acrylic_cast", "pmma": "acrylic_cast", "pla": "PLA", "petg": "PETG", "asa": "ASA", "abs": "ABS", "nylon": "nylon_PA6", "pa6": "nylon_PA6",
    "s235": "S235", "s235jr": "S235", "s355": "S355", "s355j2": "S355", "s355jr": "S355", "c45": "C45", "c45e": "C45", "1045": "C45", "galvanised": "galvanised_CS", "galvanized": "galvanised_CS", "galvanised steel": "galvanised_CS",
    "galvanized steel": "galvanised_CS", "galvanised sheet": "galvanised_CS", "galvanized sheet": "galvanised_CS", "galvanised steel sheet": "galvanised_CS", "galvanized steel sheet": "galvanised_CS", "dx51d": "galvanised_CS",
    "bronze": "bronze_C932", "bearing bronze": "bronze_C932", "sae 660": "bronze_C932", "c932": "bronze_C932", "c93200": "bronze_C932", "carbon fibre": "cfrp_plate", "carbon fiber": "cfrp_plate", "carbon fibre plate": "cfrp_plate",
    "carbon fiber plate": "cfrp_plate", "cfrp": "cfrp_plate", "pa66": "nylon_PA6", "nylon 66": "nylon_PA6", "nylon 6": "nylon_PA6", "copolymer acetal": "POM_C", "homopolymer acetal": "delrin", "plexiglas": "acrylic_cast", "perspex": "acrylic_cast",
    "aluminum alloy": "6061_T6", "aluminium alloy": "6061_T6", "alu": "6061_T6", "carbon steel": "A36", "structural steel": "A36",
    "birch plywood": "birch_ply", "plywood": "birch_ply", "ply": "birch_ply", "birch ply": "birch_ply", "oak": "white_oak", "white oak": "white_oak",
    "red oak": "red_oak", "northern red oak": "red_oak", "ash": "ash", "white ash": "ash", "walnut": "walnut", "black walnut": "walnut", "maple": "hard_maple", "hard maple": "hard_maple", "sugar maple": "hard_maple", "rock maple": "hard_maple",
    "cherry": "cherry", "black cherry": "cherry", "american cherry": "cherry", "beech": "beech", "american beech": "beech", "european beech": "beech", "southern yellow pine": "yellow_pine", "southern pine": "yellow_pine", "yellow pine": "yellow_pine",
    "pine": "white_pine", "white pine": "white_pine", "eastern white pine": "white_pine",
}
for _r in RECORDS:
    for _n in _r["names"]:
        ALIASES.setdefault(_n, _r["key"])
ALIASES.update({"1045": "1045", "tool steel": "O1", "spring steel": "1075", "pa66": "pa66_extruded", "nylon 66": "pa66_extruded", "pa12": "printed_pa12", "nylon 12": "printed_pa12", "glass filled nylon": "pa6_gf30", "nylon gf30": "pa6_gf30",
                "phenolic": "phenolic_canvas_ce", "magnesium": "mg_az31b_h24_plate", "zinc alloy": "zamak3", "7075-t651": "al_7075_t651", "c110 copper": "copper_c110_annealed", "copper c110": "copper_c110_annealed", "c110": "copper_c110_annealed", "c101 copper": "copper_c101_of_annealed", "fir": "douglas_fir"})
# words that name no one material: what the request has to say instead. resolve() refuses them with this sentence
TOO_WIDE = {"plastic": "say which plastic: printed PLA, PETG, ABS or nylon, or machined acetal (Delrin) or acrylic; their strengths differ by a factor of five", "metal": "say which metal: aluminium, steel, stainless steel, brass, bronze or titanium",
            "wood": "say which wood: oak, ash, walnut, maple, cherry, beech, pine or birch plywood are on record", "resin": "no printed or cast resin is on record", "rubber": "rubber is not a linear elastic material, so this judge cannot check it",
            "composite": "say which composite: carbon fibre plate is on record"}
# a bare family name in a request is met by any of these
GROUPS = {"steel": ("A36", "S235", "S355", "C45", "1018_cold_drawn", "A1008_CS", "galvanised_CS", "4140_annealed", "S275JR", "A572_50", "DC01", "1018_hot_rolled", "EN1A", "12L14", "EN8", "1045"), "mild steel": ("A36", "S235", "1018_cold_drawn", "A1008_CS", "S275JR", "DC01", "1018_hot_rolled", "EN1A"), "sheet steel": ("A1008_CS", "galvanised_CS", "A36", "S235", "DC01"),
          "aluminium": ("6061_T6", "5052_H32", "7075_T6", "6082_T6", "6063_T6", "al_5083_h111", "al_5754_h22", "al_5754_h111", "al_6060_t6", "al_6060_t66", "al_6061_t651"), "stainless": ("304_annealed", "316_annealed", "304L_annealed", "316L_annealed", "303", "430"), "acetal": ("POM_C", "delrin"), "pom": ("POM_C", "delrin")}
GROUPS.update({"stainless steel": GROUPS["stainless"], "aluminum": GROUPS["aluminium"], "aluminium alloy": GROUPS["aluminium"], "aluminum alloy": GROUPS["aluminium"], "alu": GROUPS["aluminium"], "carbon steel": GROUPS["steel"],
               "structural steel": ("A36", "S235", "S355", "S275JR", "A572_50"), "low carbon steel": GROUPS["mild steel"], "plastic": ("delrin", "POM_C", "acrylic_cast", "PLA", "PETG", "ABS", "ASA", "nylon_PA6"), "wood": ("birch_ply", "white_oak", "red_oak", "ash", "walnut", "hard_maple", "cherry", "beech", "yellow_pine", "white_pine"), "oak": ("white_oak", "red_oak"), "pine": ("white_pine", "yellow_pine")})
# a bare name that covers several records. The stronger tempers and alloys are left out: they have to be asked for
GROUPS.update({"tool steel": ("O1", "A2", "D2", "S7", "S2", "H13"), "spring steel": ("1075", "1095"), "brass": ("brass_C360", "brass_c260_annealed", "brass_cw614n_soft"), "bronze": ("bronze_C932", "bronze_c510_annealed", "bronze_cusn8_annealed"),
               "titanium": ("Ti_6Al_4V", "ti_grade2"), "cast iron": ("gray_iron_class_30", "EN-GJL-250"), "copper": ("copper_c110_annealed", "copper_c101_of_annealed"), "nylon": ("nylon_PA6", "pa6_extruded", "pa66_extruded", "pa6g_cast", "printed_pa12", "sls_pa12", "mjf_pa12", "mjf_pa11"),
               "pa6": ("nylon_PA6", "pa6_extruded", "pa6g_cast"), "nylon 6": ("nylon_PA6", "pa6_extruded", "pa6g_cast"), "pa66": ("pa66_extruded", "nylon_PA6"), "nylon 66": ("pa66_extruded", "nylon_PA6"), "nylon 6/6": ("pa66_extruded", "nylon_PA6"), "pa12": ("printed_pa12", "sls_pa12", "mjf_pa12"), "nylon 12": ("printed_pa12", "sls_pa12", "mjf_pa12"),
               "abs": ("ABS", "abs_sheet"), "polycarbonate": ("polycarbonate_sheet", "printed_pc"), "pc": ("polycarbonate_sheet", "printed_pc"), "polypropylene": ("pp_homopolymer", "printed_pp"), "pp": ("pp_homopolymer", "printed_pp"), "magnesium": ("mg_az31b_h24_plate", "mg_az31b_h24_sheet"),
               "phenolic": ("phenolic_canvas_ce", "phenolic_linen_le", "phenolic_paper_xx"), "micarta": ("phenolic_canvas_ce", "phenolic_linen_le"), "birch": ("yellow_birch", "birch_ply"), "fir": ("douglas_fir",), **{f"{n}{c}t651": v for n, v in (("7075", ("al_7075_t651", "7075_T6")), ("6061", ("al_6061_t651", "6061_T6"))) for c in "- "},
               "glass filled nylon": ("pa6_gf30", "pa66_gf30"), "1045": ("1045", "C45"), "2024": ("al_2024_t3_sheet", "al_2024_t351_plate"), "2024-t3": ("al_2024_t3_sheet", "al_2024_t351_plate"), "17-4ph": ("17-4PH_H1150", "17-4PH_A"), "17-4": ("17-4PH_H1150", "17-4PH_A"), "17-4 ph": ("17-4PH_H1150", "17-4PH_A"), "a36": ("A36",)})
for _g, _v in (("plastic", ("pa6_extruded", "pa66_extruded", "pa6g_cast", "hdpe", "uhmwpe", "pp_homopolymer", "polycarbonate_sheet", "abs_sheet", "pvc_type1", "printed_pc", "printed_pa12")),
               ("wood", ("yellow_poplar", "douglas_fir", "western_redcedar", "red_maple", "yellow_birch", "hickory", "basswood", "mahogany", "teak", "sitka_spruce", "western_hemlock", "black_locust")), ("maple", ("hard_maple", "red_maple"))):
    GROUPS[_g] = (*GROUPS.get(_g, ()), *_v)
GROUPS = {k: tuple(x for x in v if x in MATERIALS) for k, v in GROUPS.items()}
PROCESSES = {"composite": ("laser", "cnc"), "metal": ("cnc", "laser", "sheet"), "plastic": ("cnc", "laser"), "printed": ("fdm",), "wood": ("cnc", "laser")}


def resolve(name):
    """a key, or an everyday name -> key. KeyError with the known names when there is no record: never a guess"""
    if name in MATERIALS:
        return name
    low = str(name).strip().lower()
    by_low = {k.lower(): k for k in MATERIALS}
    key = by_low.get(low) or by_low.get(low.replace(" ", "_").replace("-", "_")) or ALIASES.get(low)
    if key is None and low in TOO_WIDE:
        raise KeyError(f"{name!r} names no one material: {TOO_WIDE[low]}")
    if key is None:
        raise KeyError(f"no material record for {name!r}; known: {', '.join(MATERIALS)}")
    return key


# words that ask for one grade: a family's other grades may not stand in for it when it is not on record
GRADE = re.compile(r"(?<![a-z0-9.])(?:[1-8]\d{3}|s\d{3}\w*|en ?\d+\w*|\d\d-\d(?: ?ph)?|4(?:09|[1-4]\d)\w?|hardened|spring|tool|maraging|weathering)(?![a-z0-9])")


# what fills a plastic: another material than the plain one
FILLS = {"glass": r"\bglass\b|\bfib(?:er|re)glass\b|\bgf ?\d*\b|\bgf\d+|\bgb\b|-gf\b", "carbon": r"\bcarbon\b|\bcf ?\d*\b|-cf\b", "oil": r"\boil\b|\blfx\b|\bnyloil\b", "moly": r"\bmoly\w*|\bmos2\b|\bgsm?\b", "ptfe": r"\bptfe[- ]filled\b|\bdelrin af\b"}
FILLED = {"pa6g_oil": "oil", "nylon_mos2": "moly", "pa66_gf30": "glass", "pa6_gf30": "glass", "peek_gf30": "glass", "pom_gf25": "glass", "delrin_af": "ptfe", "printed_pa6_cf": "carbon", "printed_pa12_cf": "carbon", "printed_petg_cf": "carbon", "printed_pla_cf": "carbon",
          "printed_asa_cf": "carbon", "printed_asa_gf": "glass", "printed_abs_gf": "glass", "printed_pet_cf": "carbon", "printed_pps_cf": "carbon", "sls_pa12_gb": "glass"}
BASE = {"nylon": r"nylon|polyamide|\bpa ?\d*", "pa66": r"\b(?:nylon|pa) ?6[/-]?6", "pa12": r"\b(?:nylon|pa) ?12", "pa6": r"\b(?:nylon|pa) ?6(?![/-]?6)", "petg": "petg", "pla": r"\bpla\b", "asa": r"\basa\b", "abs": r"\babs\b", "pet": r"\bpet\b", "pps": r"\bpps\b", "peek": "peek", "pom": "pom|acetal|delrin"}
_BASES = {"pa6g_oil": "nylon pa6", "nylon_mos2": "nylon pa6", "pa66_gf30": "nylon pa66", "pa6_gf30": "nylon pa6", "peek_gf30": "peek", "pom_gf25": "pom", "delrin_af": "pom", "printed_pa6_cf": "nylon pa6", "printed_pa12_cf": "nylon pa12", "printed_petg_cf": "petg", "printed_pla_cf": "pla",
          "printed_asa_cf": "asa", "printed_asa_gf": "asa", "printed_abs_gf": "abs", "printed_pet_cf": "pet", "printed_pps_cf": "pps", "sls_pa12_gb": "nylon pa12"}


def filled(words):
    """the filled plastics the words allow, [] when they name a filled one that is not on record, None when they name no filled plastic"""
    low = str(words).lower()
    base = [b for b, pat in BASE.items() if re.search(pat, low)]
    fill = [f for f, pat in FILLS.items() if re.search(pat, low)]
    if not base or not fill:
        return None
    base = [b for b in base if b != "nylon"] or base            # "nylon 66" is more than nylon
    return [k for k, f in FILLED.items() if f in fill and set(_BASES[k].split()) & set(base)]


def temper(keys, words):
    """the same alloys in the temper the words name: records come as <alloy>_annealed, _half_hard, _hard"""
    low = str(words).lower()
    t = "half_hard" if re.search(r"half[- ]?hard|1/2[- ]?hard|\bh02\b|\br2[45]0\b", low) else "hard" if re.search(r"\bhard\b(?![- ](?:anod|coat|chrom|wood|wear|solder|to\b|as\b|edge))|\bhard[- ]drawn|\bh04\b|\br290\b", low) else None
    return [next((x for x in (re.sub("_(?:annealed|soft|half_hard|hard)$", "", k) + "_" + t,) if x in MATERIALS), k) for k in keys] if t else list(keys)


def family(words):
    """every key that would satisfy a request's words ("black ABS", "steel", "6061 aluminium plate"): all of a bare family, one for a grade. KeyError when they name nothing on record"""
    low = " ".join(re.findall(r"[a-z0-9./%-]+", str(words).lower().replace("_", " ")))
    names = {**{k: (k,) for k in MATERIALS}, **{a: (k,) for a, k in ALIASES.items()}, **GROUPS}
    keys = {k.lower().replace("_", " "): v for k, v in names.items()}
    if str(words) in MATERIALS and not (low in GROUPS and not re.search(r"\d", low)):          # "ABS" is a key and the name of a family
        return [str(words)]
    full = filled(low)
    if full is not None:
        if not full:
            raise KeyError(f"no material record for {str(words)!r}: a filled plastic is another material than the plain one")
        return full
    bare = lambda n: n in GROUPS and not re.search(r"\d", n)
    hit = [(bare(n), -len(n), v, n) for n, v in keys.items() if re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low)]
    if not hit:
        resolve(words)                                           # its KeyError says what is on record
        return [resolve(words)]
    best = min(hit, key=lambda h: h[:2])
    odd = GRADE.search(low.replace(best[3], " ")) if best[0] else None
    if odd:
        raise KeyError(f"no material record for the grade {odd[0]!r} in {str(words)!r}, and another grade would be a different material; known: {', '.join(best[2])}")
    return temper(best[2], low)                                # a grade beats a family, the longer name beats the shorter


def kin(key):
    """the kind of stuff a record is, as coarse as the words people use: one aluminium may be taken for another by mistake, a steel for an aluminium not"""
    m = MATERIALS[key]
    if m["family"] != "metal":
        return m["family"]
    return "aluminium" if 2.5 < m["rho"] < 2.9 else "copper alloy" if re.match("copper|brass|bronze|becu", key) else "stainless" if key in GROUPS["stainless"] or re.match("3\\d\\d_|303|409|4[1-4]\\d|17-4|2205", key) else "steel" if 7.6 < m["rho"] < 7.95 else key


_SHORT = {"o1", "a2", "d2", "s2", "s7", "h13", "en8", "en3", "en24", "en19", "en1a", "g10", "pb2", "pps", "psu", "pei", "ppo", "ppe", "pc", "pp", "w90", "cr4", "43a", "43b", "ecocast", "peek"}
_NUM_OK = re.compile(r"stainless|steel|alumin|\balu\b|alloy|brass|bronze|copper|\bgrade|plate|sheet|\bbar\b|inox|\baisi|\bsae", re.I)
_UNIT = re.compile(r"\s?(?:mm|cm|m|in|inch\w*|\"|ft|g|kg|n|kn|nm|lbs?|psi|mpa|rpm|x|\u00d7|pcs|off|deg|long|wide|deep|high|thick|apart|hours|cycles|%)(?![a-z])", re.I)
_ALLOYS = ("naval brass", "cartridge brass", "engraving brass", "phosphor bronze", "aluminium bronze", "aluminum bronze", "manganese bronze", "tin bronze", "gear bronze", "sintered bronze", "beryllium copper", "cast nylon", "chrome moly", "gauge plate", "ductile iron", "nodular iron", "pure titanium",
           "cast tooling plate", "weathering steel", "phenolic linen", "phenolic canvas", "phenolic paper", "oil impregnated bronze", "oil-impregnated bronze", "tungsten alloy", "chromoly", "peek", "hdpe", "uhmw", "ptfe", "pvc", "upvc", "cpvc", "pvdf", "lexan", "makrolon", "ultem", "oilite", "corten", "duplex", "zamak", "nylatron", "ertalyte", "garolite")
_NAMES = None


def named(text):
    """[(the words, the records they allow)] for each designation of one material in a text: "42CrMo4", "D2 tool steel", "naval brass", "7075-T651". Bare families ("steel") are left to facts.METALS. A number alone counts
    only beside a word for metal, and not in front of a unit: "430 long" is a length"""
    global _NAMES
    if _NAMES is None:
        every = {n.lower().replace("_", " ") for n in (*MATERIALS, *ALIASES, *GROUPS)}
        _NAMES = sorted((n for n in every if re.search(r"\d", n) or n in _ALLOYS), key=len, reverse=True)
        _NAMES = re.compile(r"(?<![a-z0-9.#/-])(?:" + "|".join(re.escape(n).replace(r"\ ", "[- ]?").replace(r"\-", "[- ]?") for n in _NAMES) + r")(?![a-z0-9]|\.\d|/\d)", re.I)
    out = []
    for m in _NAMES.finditer(text):
        w, near = m[0].lower(), text[max(0, m.start() - 25):m.end() + 25]
        if re.fullmatch(r"[\d -]+", w) and (not _NUM_OK.search(near) or _UNIT.match(text[m.end():]) or re.search(r"(?:\bx|\u00d7|\*|\bby)\s*$", text[:m.start()], re.I)):
            continue
        if w in _SHORT and len(w) < 4 and not re.match(r"\s?(?:tool |carbon |laminate|glass|sheet|plate|plastic|rod|bar|ground)?\s?(?:steel|stock|laminate|sheet|plate|plastic|rod|bar|\b)", text[m.end():], re.I):
            continue
        if re.fullmatch(r"[oads]\d", w) and not re.match(r"[ -](?:tool[- ])?steel|[ -]ground", text[m.end():], re.I):
            continue
        a = max([x.end() for x in re.finditer(r"[;!?\n]|\.(?!\d)|,", text[:m.start()])], default=0)
        z = re.search(r"[;!?\n]|\.(?!\d)", text[m.end():])
        part = text[a:m.end() + z.start() if z else len(text)]
        try:
            full = filled(part[:80]) if re.search("nylon|^pa|poly", w) else None
            out.append((m[0], full if full else temper(family(w), part)))
        except KeyError:
            continue
    return out


def get(name):
    """the record, with its key under "key" """
    k = resolve(name)
    return {**MATERIALS[k], "key": k}


def default_process(mat):
    return PROCESSES[mat["family"]][0]


def default_for(process):
    """the material used when the request names none (MY CHOICE); the judge marks every row that uses it "assumed" """
    return {"fdm": "PLA", "sheet": "5052_H32"}.get(process, "6061_T6")
