"""Mass of a composite skin from its build-up, instead of a thickness times a density. Each layer is counted: fibre, the
resin it carries, core, adhesive films, and paint. The resin share of a hand or infused laminate is the main unknown, so every
layup gives a light, a nominal and a heavy figure from the fibre weight fraction band.

Typical figures (public supplier data sheets and Gurit's Guide to Composites): woven carbon prepreg or good infusion carries
fibre at 0.55 to 0.60 of laminate weight, wet layup nearer 0.45 to 0.50; closed-cell PVC foam cores run 60 to 80 kg/m^3;
adhesive film about 150 g/m^2 per bond line; primer and paint 150 to 250 g/m^2."""

BAND = {"light": 0.60, "nominal": 0.55, "heavy": 0.48}     # fibre weight fraction of the cured laminate


def layup(plies_per_face=2, fabric_gsm=200.0, core_mm=3.0, core_kg_m3=60.0, bond_gsm=150.0, paint_gsm=200.0, structure=0.25, faces=2):
    """a sandwich panel (faces=2, with a core) or a single skin (faces=1, core_mm=0). structure: share added for ribs, spars,
    inserts and joints. Returns kg/m^2 for each band, the breakdown of the nominal case, and the panel thickness."""
    if plies_per_face <= 0 or fabric_gsm <= 0 or faces not in (1, 2) or min(core_mm, core_kg_m3, bond_gsm, paint_gsm, structure) < 0:
        raise ValueError("a layup needs at least one ply of fabric on 1 or 2 faces, and no negative weights or thicknesses")
    out = {}
    for name, wf in BAND.items():
        face = plies_per_face * fabric_gsm / wf
        core = core_mm * core_kg_m3 if faces == 2 else 0.0                 # mm * kg/m^3 = g/m^2
        bonds = bond_gsm * (2 if faces == 2 and core_mm > 0 else 0)
        bare = faces * face + core + bonds + paint_gsm
        out[name] = round(bare * (1.0 + structure) / 1000.0, 4)
        if name == "nominal":
            out["breakdown_g_m2"] = {"fibre": faces * plies_per_face * fabric_gsm, "resin": round(faces * face - faces * plies_per_face * fabric_gsm, 1),
                                     "core": core, "adhesive": bonds, "paint": paint_gsm, "structure_allowance": round(bare * structure, 1)}
    out["thickness_mm"] = round(faces * plies_per_face * fabric_gsm / 1000.0 * 1.1 + (core_mm if faces == 2 else 0.0), 2)   # about 0.22 mm per 200 g/m^2 ply
    out["layup"] = dict(plies_per_face=plies_per_face, fabric_gsm=fabric_gsm, core_mm=core_mm if faces == 2 else 0.0, core_kg_m3=core_kg_m3,
                        faces=faces, structure=structure)
    return out


def skin_mass_kg(area_mm2, lay, band="nominal"):
    return area_mm2 * 1e-6 * lay[band]
