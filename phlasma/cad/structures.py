"""Hand-calculation structural checks for airframe members, the kind a stress engineer does first: beam theory with stated
load factors and allowables. They catch a member that is plainly too small; they are not a substitute for a detailed
analysis or a static test.

Allowables (public data sheets, with the usual knock-downs already taken):
  aluminium, printed AlSi10Mg, stress-relieved   yield 230 MPa, E 70 GPa
  carbon/epoxy UD spar cap in compression        600 MPa design allowable (about half of coupon strength), E 120 GPa
Load factors: 3.8 g limit manoeuvre (the normal-category figure), 1.5 ultimate factor on everything."""
import math

MATERIALS = {"aluminium_printed": {"allow_mpa": 230.0, "e_mpa": 70000.0}, "carbon_ud_cap": {"allow_mpa": 600.0, "e_mpa": 120000.0}}
ULTIMATE = 1.5


def cantilever_tube(force_n, length_mm, half_width_mm, half_height_mm, wall_mm, material="aluminium_printed", load_factor=1.5):
    """a hollow elliptical arm fixed at one end with a load across its height at the other (a fan fork prong).
    load_factor covers gusts and thrust transients; the ultimate factor is applied on top."""
    mat = MATERIALS[material]
    a, b = half_width_mm, half_height_mm
    ai, bi = max(a - wall_mm, 0.0), max(b - wall_mm, 0.0)
    inertia = math.pi / 4.0 * (a * b ** 3 - ai * bi ** 3)
    f = force_n * load_factor * ULTIMATE
    stress = f * length_mm * b / inertia
    defl = force_n * load_factor * length_mm ** 3 / (3.0 * mat["e_mpa"] * inertia)
    return {"ultimate_force_n": round(f, 1), "arm_mm": round(length_mm, 1), "stress_mpa": round(stress, 1), "allow_mpa": mat["allow_mpa"],
            "margin": round(mat["allow_mpa"] / stress, 2), "tip_deflection_mm": round(defl, 2), "section_mm": {"width": 2 * a, "height": 2 * b, "wall": wall_mm},
            "factors": {"load": load_factor, "ultimate": ULTIMATE}, "material": material}


def wing_root(mass_kg, semi_span_mm, root_chord_mm, thickness_ratio, cap_width_mm, cap_thick_mm, n_limit=3.8, lift_centre=0.42, relief_kg=0.0,
              material="carbon_ud_cap"):
    """bending at the wing root from an n-g pull-up, carried by two spar caps at the skins. lift_centre: spanwise centre of
    lift of one half as a share of the semi span (0.42 for a tapered wing). relief_kg: mass hung on one half wing (fans,
    forks), which unloads the root."""
    mat = MATERIALS[material]
    lift = (mass_kg / 2.0 - relief_kg) * 9.80665 * n_limit * ULTIMATE
    moment = lift * lift_centre * semi_span_mm                                  # N mm
    height = thickness_ratio * root_chord_mm - cap_thick_mm                     # distance between the cap centres
    stress = moment / (height * cap_width_mm * cap_thick_mm)
    need = moment / (height * mat["allow_mpa"])
    return {"ultimate_moment_nm": round(moment / 1000.0, 1), "cap_stress_mpa": round(stress, 1), "allow_mpa": mat["allow_mpa"],
            "margin": round(mat["allow_mpa"] / stress, 2), "cap_mm": {"width": cap_width_mm, "thick": cap_thick_mm}, "cap_area_needed_mm2": round(need, 1),
            "spar_height_mm": round(height, 1), "factors": {"limit_g": n_limit, "ultimate": ULTIMATE}, "material": material}
