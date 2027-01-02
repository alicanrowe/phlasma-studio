"""What the longer list of materials (request/matdb_more.py) is called in the window, and what each looks like.

look: (name, linear base colour, metalness, roughness), the form view.MATERIAL uses. Colours are of the bare stuff, by eye from photographs: our choice, and nothing is worked out from them.
"""
import re

from ..request.matdb_more import RECORDS

STEEL, STAINLESS, ALU = ([0.52, 0.53, 0.54], 1.0, 0.32), ([0.62, 0.61, 0.59], 1.0, 0.26), ([0.78, 0.79, 0.80], 1.0, 0.34)
COPPER, BRASS, BRONZE, IRON = ([0.78, 0.38, 0.24], 1.0, 0.28), ([0.74, 0.55, 0.24], 1.0, 0.26), ([0.62, 0.40, 0.20], 1.0, 0.32), ([0.30, 0.30, 0.31], 0.9, 0.52)
WHITE, CREAM, GREY, BLACK = ([0.66, 0.66, 0.65], 0.0, 0.45), ([0.55, 0.52, 0.43], 0.0, 0.50), ([0.24, 0.24, 0.245], 0.0, 0.50), ([0.022, 0.022, 0.023], 0.0, 0.50)
FIBRE = ([0.030, 0.030, 0.032], 0.0, 0.72)          # printed with chopped carbon: dark and dull

TEMPER = {"annealed": "annealed", "half_hard": "half hard", "hard": "hard", "soft": "soft", "solution_annealed": "annealed"}
NAMES = {  # key -> (name, look)
    "S275JR": ("S275 steel", STEEL), "A572_50": ("A572 grade 50 steel", STEEL), "4130": ("4130 steel", STEEL), "42CrMo4_QT": ("42CrMo4 steel, hardened and tempered", STEEL), "4140_PH": ("4140 steel, prehardened", STEEL), "EN24T": ("EN24T steel", STEEL), "EN8": ("EN8 steel", STEEL),
    "EN1A": ("EN1A steel", STEEL), "1018_hot_rolled": ("1018 steel, hot rolled", ([0.34, 0.34, 0.35], 0.9, 0.48)), "O1": ("O1 tool steel", STEEL), "A2": ("A2 tool steel", STEEL), "D2": ("D2 tool steel", STEEL), "S7": ("S7 tool steel", STEEL), "S2": ("S2 tool steel", STEEL), "H13": ("H13 tool steel", STEEL),
    "1075": ("1075 spring steel", STEEL), "1095": ("1095 spring steel", STEEL), "51CrV4": ("51CrV4 spring steel", STEEL), "301_half_hard": ("301 stainless, half hard", STAINLESS), "DC01": ("DC01 sheet steel", STEEL), "S420MC": ("S420MC steel", STEEL), "AR400": ("AR400 wear plate", ([0.32, 0.32, 0.33], 0.9, 0.48)),
    "Corten": ("Corten steel", ([0.34, 0.33, 0.33], 0.9, 0.5)), "EN-GJL-250": ("grey cast iron, GJL-250", IRON), "gray_iron_class_30": ("gray cast iron, class 30", IRON), "EN-GJS-400-15": ("ductile iron, GJS-400-15", IRON), "65-45-12": ("ductile iron, 65-45-12", IRON),
    "17-4PH_A": ("17-4 PH stainless, annealed", STAINLESS), "17-4PH_H900": ("17-4 PH stainless, H900", STAINLESS), "17-4PH_H1150": ("17-4 PH stainless, H1150", STAINLESS), "2205": ("2205 duplex stainless", STAINLESS),
    "al_mic6": ("MIC-6 cast aluminium plate", ALU), "al_5083_cast_plate": ("5083 cast aluminium plate", ALU), "al_a356_t6_cast": ("A356-T6 cast aluminium", ([0.52, 0.52, 0.53], 1.0, 0.45)), "al_alsi10mg_lpbf": ("AlSi10Mg aluminium, printed", ([0.50, 0.50, 0.51], 0.9, 0.55)),
    "ti_grade2": ("grade 2 titanium", ([0.50, 0.48, 0.46], 1.0, 0.36)), "ti_6al4v_eli_grade23": ("Ti-6Al-4V ELI titanium", ([0.50, 0.48, 0.46], 1.0, 0.36)), "mg_az31b_h24_sheet": ("AZ31B magnesium sheet", ([0.68, 0.68, 0.68], 1.0, 0.42)), "mg_az31b_h24_plate": ("AZ31B magnesium plate", ([0.68, 0.68, 0.68], 1.0, 0.42)),
    "inconel_625_annealed": ("Inconel 625", ([0.55, 0.53, 0.50], 1.0, 0.32)), "inconel_718_annealed": ("Inconel 718, annealed", ([0.55, 0.53, 0.50], 1.0, 0.32)), "monel_400_annealed": ("Monel 400", ([0.58, 0.54, 0.49], 1.0, 0.32)), "zamak3": ("Zamak 3 zinc", ([0.56, 0.57, 0.59], 1.0, 0.42)),
    "tungsten_heavy_alloy_90w": ("tungsten heavy alloy, 90 %", ([0.42, 0.42, 0.43], 1.0, 0.36)), "bronze_sae841": ("SAE 841 oil-filled bronze", ([0.50, 0.34, 0.19], 0.9, 0.50)),
    "pa6_extruded": ("PA6 nylon, extruded", CREAM), "pa66_extruded": ("PA66 nylon, extruded", CREAM), "pa6g_cast": ("cast nylon", CREAM), "pa6g_oil": ("oil-filled cast nylon", ([0.05, 0.10, 0.07], 0.0, 0.45)), "nylon_mos2": ("MoS2-filled nylon", GREY), "pa66_gf30": ("PA66 nylon, 30 % glass", BLACK), "pa6_gf30": ("PA6 nylon, 30 % glass", BLACK),
    "polycarbonate_sheet": ("polycarbonate", ([0.60, 0.62, 0.62], 0.0, 0.12)), "hdpe": ("HDPE", WHITE), "uhmwpe": ("UHMW polyethylene", WHITE), "pp_homopolymer": ("polypropylene", WHITE), "pvc_type1": ("PVC", GREY), "cpvc": ("CPVC", GREY), "abs_sheet": ("ABS sheet", ([0.18, 0.18, 0.18], 0.0, 0.50)), "pet_p": ("PET", WHITE),
    "ptfe": ("PTFE", WHITE), "pvdf": ("PVDF", WHITE), "peek": ("PEEK", ([0.42, 0.34, 0.23], 0.0, 0.48)), "peek_gf30": ("PEEK, 30 % glass", ([0.42, 0.35, 0.25], 0.0, 0.55)), "pps": ("PPS", ([0.50, 0.44, 0.33], 0.0, 0.48)), "psu": ("polysulfone", ([0.50, 0.38, 0.20], 0.0, 0.18)), "pei": ("PEI (Ultem)", ([0.45, 0.24, 0.07], 0.0, 0.20)),
    "noryl": ("Noryl", BLACK), "pom_gf25": ("acetal, 25 % glass", ([0.50, 0.50, 0.48], 0.0, 0.52)), "delrin_af": ("Delrin AF", ([0.16, 0.10, 0.07], 0.0, 0.42)), "g10_fr4": ("G10 glass laminate", ([0.40, 0.45, 0.28], 0.0, 0.40)),
    "phenolic_canvas_ce": ("canvas phenolic", ([0.30, 0.17, 0.08], 0.0, 0.50)), "phenolic_linen_le": ("linen phenolic", ([0.30, 0.17, 0.08], 0.0, 0.46)), "phenolic_paper_xx": ("paper phenolic", ([0.20, 0.11, 0.06], 0.0, 0.40)),
    "printed_pc": ("polycarbonate, printed", GREY), "printed_pc_blend": ("polycarbonate blend, printed", BLACK), "printed_pc_abs": ("PC-ABS, printed", BLACK), "printed_pa12": ("PA12 nylon, printed", CREAM), "printed_pa6_cf": ("PA6 nylon with carbon fibre, printed", FIBRE), "printed_pa12_cf": ("PA12 nylon with carbon fibre, printed", FIBRE),
    "printed_petg_cf": ("PETG with carbon fibre, printed", FIBRE), "printed_pla_cf": ("PLA with carbon fibre, printed", FIBRE), "printed_pla_tough": ("tough PLA, printed", GREY), "printed_asa_cf": ("ASA with carbon fibre, printed", FIBRE), "printed_asa_gf": ("ASA with glass fibre, printed", GREY), "printed_abs_gf": ("ABS with glass fibre, printed", GREY),
    "printed_pet_cf": ("PET with carbon fibre, printed", FIBRE), "printed_pps_cf": ("PPS with carbon fibre, printed", FIBRE), "printed_pp": ("polypropylene, printed", WHITE), "sls_pa12": ("PA12 nylon, laser sintered", ([0.62, 0.62, 0.60], 0.0, 0.80)), "mjf_pa12": ("PA12 nylon, Multi Jet Fusion", ([0.13, 0.13, 0.135], 0.0, 0.80)),
    "mjf_pa11": ("PA11 nylon, Multi Jet Fusion", ([0.13, 0.13, 0.135], 0.0, 0.80)), "sls_pa12_gb": ("PA12 nylon with glass beads, laser sintered", ([0.60, 0.60, 0.58], 0.0, 0.80)), "sla_tough_2000": ("Tough 2000 resin", GREY), "sla_tough_2000_green": ("Tough 2000 resin, uncured", GREY), "sla_grey": ("grey resin", GREY), "sla_rigid_10k": ("Rigid 10K resin", CREAM),
    "yellow_poplar": ("yellow poplar", ([0.50, 0.44, 0.25], 0.0, 0.58)), "douglas_fir": ("Douglas fir", ([0.52, 0.32, 0.17], 0.0, 0.58)), "western_redcedar": ("western red cedar", ([0.36, 0.19, 0.11], 0.0, 0.60)), "red_maple": ("red maple", ([0.60, 0.45, 0.30], 0.0, 0.58)), "yellow_birch": ("yellow birch", ([0.57, 0.40, 0.24], 0.0, 0.58)),
    "hickory": ("hickory", ([0.50, 0.34, 0.20], 0.0, 0.58)), "basswood": ("basswood", ([0.64, 0.51, 0.34], 0.0, 0.60)), "mahogany": ("mahogany", ([0.28, 0.12, 0.06], 0.0, 0.56)), "teak": ("teak", ([0.35, 0.20, 0.09], 0.0, 0.54)), "sitka_spruce": ("Sitka spruce", ([0.62, 0.46, 0.29], 0.0, 0.58)),
    "western_hemlock": ("western hemlock", ([0.58, 0.44, 0.29], 0.0, 0.58)), "black_locust": ("black locust", ([0.42, 0.32, 0.14], 0.0, 0.58)), "mdf": ("MDF", ([0.36, 0.25, 0.15], 0.0, 0.75)), "particleboard": ("particleboard", ([0.44, 0.33, 0.20], 0.0, 0.75)),
}


# the ones the window's menu shows beside the short list: what people buy by name. Every other one can be typed
COMMON = ("copper_c110_annealed", "gray_iron_class_30", "4130", "O1", "ti_grade2", "mg_az31b_h24_plate", "bronze_c510_annealed", "hdpe", "ptfe", "peek", "polycarbonate_sheet", "pvc_type1", "phenolic_canvas_ce", "g10_fr4", "printed_pc", "printed_pa6_cf", "printed_petg_cf", "sls_pa12",
          "hickory", "mahogany", "teak", "yellow_birch", "red_maple", "yellow_poplar", "douglas_fir", "sitka_spruce", "western_redcedar", "mdf")


def _rule(key):
    """the names that follow a pattern: aluminium, copper and its alloys by number and temper, steels by number"""
    if m := re.fullmatch(r"al_(\d{4}[a-z]?)_([a-z]+\d*)(?:_(?:sheet|plate))?", key):
        return f"{m[1].upper()}-{m[2].upper()} aluminium", ALU
    for word, name, look in (("copper", "copper", COPPER), ("brass", "brass", BRASS), ("bronze", "bronze", BRONZE), ("becu", "beryllium copper", ([0.72, 0.43, 0.24], 1.0, 0.28))):
        if m := re.fullmatch(rf"{word}_([a-z]+\d+[a-z]?)(?:_of)?(?:_(\w+))?", key):
            t = m[2] or ""
            return f"{m[1].upper().replace('CUSN', 'CuSn')} {name}" + (f", {TEMPER.get(t, t.upper())}" if t else ""), look
    if key in ("303", "409", "410", "420", "430", "440C"):
        return f"{key} stainless", STAINLESS
    return f"{key.replace('_', ' ')} steel", STEEL


MORE = {r["key"]: (n, *k) for r in RECORDS for n, k in [NAMES.get(r["key"]) or _rule(r["key"])]}
