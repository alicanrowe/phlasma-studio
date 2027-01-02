"""Material and thermal data with where each number comes from. `checked` says what was done with the source on 12 Dec 2026:
  "read"       the figure was read in the named source during this work
  "textbook"   the figure is the standard textbook value (named table) and was not re-read here
Typical values, not design minimums: for a real part use the mill certificate or the supplier's datasheet.
Units: strengths MPa, E GPa, alpha 1/K (mean, about 20 to 100 C), k W/(m K), rho kg/m3, c J/(kg K)."""

MATERIALS = {
    "304_annealed": {"sut": 515.0, "sy": 205.0, "E": 193.0, "alpha": 17.3e-6, "k": 16.2, "rho": 8000.0, "c": 500.0, "steel": True,
                     "source": "SAE 304 stainless steel (https://en.wikipedia.org/wiki/SAE_304_stainless_steel); alpha 17.3 um/m K mean over 0-315 C from the Allegheny/Scribd 304 data bulletin (0-100 C value 16.9)", "checked": "read (strengths are typical; ASTM A276 minimums not re-read)"},
    "1018_cold_drawn": {"sut": 440.0, "sy": 370.0, "E": 207.0, "alpha": 11.7e-6, "k": 51.9, "rho": 7870.0, "c": 486.0, "steel": True, "hb": 126.0,
                        "source": "Shigley's Mechanical Engineering Design 10th ed., Table A-20 (cold-drawn AISI 1018); alpha from Table A-5 (carbon steel 6.5 uin/in F); k, c from Incropera Table A.1; Brinell 126 from the AISI 1018 cold drawn data sheets (MatWeb, Elgin; read 1 Jan 2027)", "checked": "textbook"},
    "8.8_steel": {"sut": 800.0, "sy": 640.0, "sp": 600.0, "E": 207.0, "alpha": 11.7e-6, "k": 51.9, "rho": 7850.0, "c": 486.0, "steel": True,
                  "source": "ISO 898-1 property class 8.8 (d <= 16 mm): Rm 800, Rp0.2 640, proof stress 600 MPa as tabulated in Shigley 10th ed. Table 8-11 (SAE 5: Sp 85 ksi) and ISO 898-1; thermal and density as carbon steel",
                  "checked": "textbook"},
    "6061_T6": {"sut": 310.0, "sy": 276.0, "E": 68.9, "alpha": 23.6e-6, "k": 167.0, "rho": 2700.0, "c": 896.0, "steel": False, "fatigue_5e8_mpa": 96.5,
                "source": "Aluminum Association typical values as printed in https://www.aerospacemetals.com/wp-content/uploads/2023/06/Aluminum-6061-T6-6061-T651.pdf (fatigue 96.5 MPa at 5e8 cycles, R. R. Moore, 'not for design'); alpha 23.6 um/m K and k from the usual 6061-T6 datasheet value, not in that sheet's search excerpt",
                "checked": "read for strength and fatigue; alpha, k textbook"},
}

# Range of Young's modulus by class, GPa: M. Ashby, Material property data for engineering materials, 5th ed., ANSYS, Oct 2021, table A11, p. 29,
# printed there for range-checking data (read 1 Jan 2027).
# https://www.ansys.com/content/dam/amp/2021/august/webpage-requests/education-resources-dam-upload-batch-2/material-property-data-for-eng-materials-BOKENGEN21.pdf
E_CLASS_GPA = {"metal_ferrous": (70, 220), "metal_nonferrous": (4.6, 570), "technical_ceramic": (91, 1000), "glass": (47, 83), "thermoplastic": (0.1, 4.1), "thermoset": (2.5, 10),
               "elastomer": (0.0005, 0.1), "foam": (0.00001, 2), "metal_matrix_composite": (81, 180), "polymer_matrix_composite": (2.5, 240), "wood_along_grain": (1.8, 34), "wood_across_grain": (0.1, 18)}
E_ALL_SOLIDS_GPA = (0.00001, 1000)

# Motor winding data read from the StepperOnline product pages, 12 Dec 2026 (page text "Phase Resistance", "Insulation Class: B 130 C").
# Frame and body length give the outer area used for convection: 2 W^2 + 4 W L.
MOTORS = {
    "17HS19-2004S1": {"phase_resistance_ohm": 1.6, "resistance_tol": 0.10, "insulation_class_c": 130.0, "frame_mm": 42.0, "body_mm": 48.0,
                      "source": "omc-stepperonline.com 17HS19-2004S1 page: Phase Resistance 1.6 ohm, Insulation Class B 130 C; 42 x 48 mm frame as in the listing title"},
    "17HS24-2104S": {"phase_resistance_ohm": 1.6, "resistance_tol": 0.10, "insulation_class_c": 130.0, "frame_mm": 42.0, "body_mm": 60.0,
                     "source": "17HS24-2104S_Full_Datasheet.pdf (files.omc-stepperonline.com, 30 Sep 2026, read 1 Jan 2027): 1.60 ohm +-10 %, class B 130 C, body 60 mm max, 0.50 kg"},
    "23HS30-2804S": {"phase_resistance_ohm": 1.17, "resistance_tol": 0.10, "insulation_class_c": 130.0, "frame_mm": 57.0, "body_mm": 76.5,
                     "source": "omc-stepperonline.com 23HS30-2804S page: Phase Resistance 1.17 ohm +-10 %, Insulation Class B 130 C, body length 76.5 mm"},
    "17HS15-1684S-PG5": {"phase_resistance_ohm": 1.6, "resistance_tol": 0.10, "insulation_class_c": 130.0, "frame_mm": 42.0, "body_mm": 38.0,
                         "source": "omc-stepperonline.com 17HS15-1684S-PG5 page: Phase Resistance 1.60 ohm, Insulation Class B 130 C; motor length 38 mm (gearbox not counted)"},
}

# Natural convection in a gas: h 2 to 25 W/(m2 K) (Incropera, Fundamentals of Heat and Mass Transfer, Table 1.1); the checks use the value the manifest gives, 10 by default,
# and ignore radiation (which only helps).
H_NATURAL_RANGE = (2.0, 25.0)


def motor_surface_m2(m):
    return (2 * m["frame_mm"] ** 2 + 4 * m["frame_mm"] * m["body_mm"]) * 1e-6
