"""Requirements in, a screened spur gear pair out (Lewis bending, Hertz contact where the surface strength is known). Simulation only, nothing built.
Requirements (JSON): torque_nm at the pinion (or power_kw with pinion_rpm), pinion_rpm, ratio (gear teeth / pinion teeth), material (default 1018_cold_drawn) or yield_mpa, profile ("milled" default; "cast", "hobbed", "ground"),
design_factor (default 3, Shigley's "moderate applications" example), ratio_tolerance (default 0.03), name.
Method (Shigley ch. 14 as reproduced in a lecture set, 20 degree full-depth teeth): tangential load Wt = 2 T / d; bending stress sigma = Kv Wt / (F m Y) (Lewis with the Barth velocity factor, metric form of eq. 14-8),
Kv = (A + V) / A with A = 3.05 cast, 6.1 cut or milled, 3.56 hobbed or shaped, 5.56 shaved or ground (V pitch-line speed in m/s); Y from Table 14-2 (12 teeth 0.245 up to a rack 0.485, linear in between and between the tabulated counts);
the smallest module in a preferred series, then the fewest pinion teeth (17 or more, the 20 degree undercut limit), then the narrowest face width of 3, 4 or 5 circular pitches for which BOTH gears keep sigma <= Sy / design_factor.
Surface strength from hardness: give hardness_hb (Brinell, 180 to 400, the softer gear) and steel_grade (1 default, or 2) for a through-hardened steel pair and Sc = 2.22 HB + 200 MPa (grade 1) or 2.41 HB + 237 MPa (grade 2), the AGMA contact fatigue strength at 1e7 cycles and 99 % reliability (Shigley fig. 14-5, equations as printed in a lecture set; a recalled US-unit form 322 HB + 29100 psi agrees); no life or reliability factor is applied, so use it for 1e7 cycles or more only.
Left out, a material with a listed Brinell hardness (1018) is still held to contact: Sc from JGMA 402-01's allowable Hertz stress for normalized structural steel (HB 120 to 210, as KHK's Gear
Guide prints it in table 10.12, for 1e7 turns or more), with the safety factor of 1.15 on stress that the same guide asks for at least. Other materials have no figure here, and the summary says so.
Of the sizes that pass, one with 1.1 times what each strength row needs is taken first (ROOM, a choice made here).
Contact (pitting) check by your own figure: give allowable_contact_mpa (the surface strength Sc of the weaker gear, from hardness; this tool does not estimate it) and optionally elastic_modulus_gpa and poissons_ratio (both gears, default steel 207 GPa and 0.292,
Shigley table A-5). The Hertz stress at the pitch point is sigma_c = Cp sqrt(Kv Wt / (F cos(phi)) (1/r1 + 1/r2)), r = d sin(phi) / 2 (Shigley eq. 14-11 to 14-14, Cp from eq. 14-13); it needs (Sc / sigma_c)^2 >= design_factor, a load-based factor as in Shigley example 14-3.
Shafts: pinion_bore_mm and gear_bore_mm (optional) are the bores; left out, each is the next stock size that carries its torque in a 1018 shaft at 0.577 Sy x 0.75 (a quarter off for the key seat,
the ASME transmission-shaft rule) over design_factor, torsion only. Each bore has a DIN 6885-1 key seat, and a boss when the key needs more length than the face. Where a bore would leave less
than 1.2 tooth depths of metal under the teeth (the backup ratio below which AGMA's rim factor adds stress, Shigley ch. 14), a gear with no bore given is made in one piece with its shaft.
Blanks: the tooth tips are broken at 45 degrees at both faces, and a gear with room for it between hub and rim is turned out on both faces to a web (web_of; its proportions are a choice made here,
the metal it leaves under the teeth stays over the same 1.2 tooth depths, and a web that would not carry the torque in shear with the design factor is not made).
Limits: bending of the shafts is not checked (it needs the bearings' places), no fatigue life or reliability factors in either check, no AGMA geometry factors, contact ratio minimum 1.2 is my choice, no dynamic factor beyond Barth, no load sharing or overload factor, tooth outlines are standard involute polygons (gear_profile.py, DXF and STEP of each gear) with no root fillet and no tip relief, so the root stress concentration is not represented, no lubrication or temperature.
Sources disagree: Hamrock, Jacobson and Schmid's Table 14.4 lists lower Y for 13 to 17 teeth than Shigley (for example 17 teeth 0.264 against 0.303); Shigley's table is used and its values for 12, 18 and 20 teeth agree with other texts."""
import json
import math
import os

from ..core.jobs import BadJob
from . import deliver as DL, gear_profile as GP, generator_contract as GC

# Shigley Table 14-2: number of teeth -> Y, 20 degree full depth, read from a lecture set reproducing the table (13 Dec 2026); the last entry is the rack
Y_TABLE = [(12, 0.245), (13, 0.261), (14, 0.277), (15, 0.290), (16, 0.296), (17, 0.303), (18, 0.309), (19, 0.314), (20, 0.322), (21, 0.328), (22, 0.331), (24, 0.337), (26, 0.346),
           (28, 0.353), (30, 0.359), (34, 0.371), (38, 0.384), (43, 0.397), (50, 0.409), (60, 0.422), (75, 0.435), (100, 0.447), (150, 0.460), (300, 0.472), (400, 0.480), (10 ** 9, 0.485)]
VELOCITY_A = {"cast": 3.05, "milled": 6.1, "hobbed": 3.56, "ground": 5.56}
V_QUALITY = {"cast": 7, "milled": 7, "hobbed": 7, "ground": 12}          # best AGMA quality number of the class: 3 to 7 commercial, 8 to 12 precision (Shigley sec. 14-7)
MODULES = [1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0]
PINION_TEETH = [17, 18, 20, 22, 24, 28]
MIN_CONTACT_RATIO = 1.2          # my choice: Shigley says "somewhat greater than unity, about 1.5" for a quality set; below about 1.2 one tooth pair carries the whole load for too long


def lewis_y(n):
    """linear between tabulated tooth counts; above 400 teeth the 400-tooth value (the rack entry is for an infinite count)"""
    if n < 12:
        raise BadJob("spur_gear: fewer than 12 teeth is outside the Lewis table")
    if n >= 400:
        return 0.480
    for (n0, y0), (n1, y1) in zip(Y_TABLE, Y_TABLE[1:]):
        if n0 <= n <= n1:
            return y0 + (y1 - y0) * (n - n0) / (n1 - n0)


def max_speed_ms(quality):
    """highest recommended pitch-line speed, m/s: [A + (Qv - 3)]^2 / 200, A = 50 + 56 (1 - B), B = 0.25 (12 - Qv)^(2/3) (Shigley eq. 14-28 and 14-29)"""
    A = 50 + 56 * (1 - 0.25 * (12 - quality) ** (2 / 3))
    return (A + quality - 3) ** 2 / 200.0


def bending_stress(Wt, F, m, Y, V, a):
    """sigma = Kv Wt / (F m Y), Kv = (a + V) / a, N, mm, m/s -> MPa"""
    return (a + V) / a * Wt / (F * m * Y)


def surface_strength_from_hardness(hb, grade=1):
    """AGMA contact fatigue strength of through-hardened steel at 1e7 cycles, 99 % reliability, MPa: 2.22 HB + 200 (grade 1) or 2.41 HB + 237 (grade 2); Brinell 180 to 400"""
    if grade not in (1, 2):
        raise BadJob("spur_gear: steel_grade must be 1 or 2")
    if not 180.0 <= hb <= 400.0:
        raise BadJob("spur_gear: hardness_hb must be between 180 and 400 (the range of the through-hardened steel fit)")
    return 2.22 * hb + 200.0 if grade == 1 else 2.41 * hb + 237.0


def elastic_coefficient(E1, nu1, E2, nu2):
    """Cp = [1 / (pi ((1 - nu1^2)/E1 + (1 - nu2^2)/E2))]^0.5, sqrt of the stress unit of E"""
    return math.sqrt(1.0 / (math.pi * ((1 - nu1 ** 2) / E1 + (1 - nu2 ** 2) / E2)))


def contact_stress(Wt, F, d1, d2, Kv, Cp, phi_deg=20.0):
    """Hertz stress at the pitch point (Shigley 14-14): Cp sqrt(Kv Wt / (F cos phi) (1/r1 + 1/r2)), r = d sin(phi) / 2; N, mm -> MPa when Cp is in sqrt(MPa)"""
    ph = math.radians(phi_deg)
    r1, r2 = d1 * math.sin(ph) / 2.0, d2 * math.sin(ph) / 2.0
    return Cp * math.sqrt(Kv * Wt / (F * math.cos(ph)) * (1.0 / r1 + 1.0 / r2))


# KHK Gear Guide (khkgears.us, gear_guide1.pdf, read 1 Jan 2027) table 10.12, "Gears without surface hardening", normalizing structural steel: Brinell -> allowable Hertz stress, kgf/mm2 (JGMA 402-01)
SOFT_STEEL = [(120, 41.5), (130, 42.5), (140, 44.0), (150, 45.0), (160, 46.5), (170, 47.5), (180, 49.0), (190, 50.0), (200, 51.5), (210, 52.5)]
SH_MIN = 1.15          # "it is advised that a factor of at least 1.15 be used": the same guide, sec. (3)-15
ROOM = 1.1


def soft_steel_strength(hb):
    """allowable Hertz stress of a normalized structural steel, MPa, linear between the table's rows"""
    for (a, x), (b, y) in zip(SOFT_STEEL, SOFT_STEEL[1:]):
        if a <= hb <= b:
            return 9.80665 * (x + (y - x) * (hb - a) / (b - a))
    raise BadJob(f"spur_gear: no surface strength is listed for Brinell {hb:g}; the table runs from {SOFT_STEEL[0][0]} to {SOFT_STEEL[-1][0]}")


OVERLAP_LIMIT = 0.01
TOOTH = math.pi / 2 - GP.BACKLASH / 2          # tooth thickness on the pitch circle as cut, in modules
THINNER = (TOOTH / (math.pi / 2)) ** 2         # Lewis's stress goes with 1 / thickness^2 (sigma = 6 W l / (F t^2)); the same mm off the wider root is a smaller share, so this is on the safe side


def play(m, N1, N2, steps=8):
    """least circumferential backlash, mm, measured on the two outlines: how far the pinion turns from touching one flank to touching the other, over one pitch"""
    from shapely import affinity
    from shapely.geometry import Polygon
    g1, g2, C, r = Polygon(GP.cut_outline(m, N1)), Polygon(GP.cut_outline(m, N2)), m * (N1 + N2) / 2.0, m * N1 / 2.0
    least = math.inf
    for k in range(steps):
        th = 2 * math.pi / N1 * k / steps
        b = affinity.translate(affinity.rotate(g2, math.pi - math.pi / N2 - th * N1 / N2, origin=(0, 0), use_radians=True), C, 0)
        total = 0.0
        for way in (1, -1):
            lo, hi = 0.0, 0.5 * m / r
            for _ in range(20):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if affinity.rotate(g1, th + way * mid, origin=(0, 0), use_radians=True).intersects(b) else (mid, hi)
            total += lo * r
        least = min(least, total)
    return least


def mesh_check(m, N1, N2, steps=40):
    """overlap of the two drawn outlines over one pinion pitch at the standard centre distance, tooth thickness on the pitch circle, contact ratio"""
    from shapely.geometry import Polygon, LineString
    from shapely import affinity
    g1, g2 = Polygon(GP.cut_outline(m, N1)), Polygon(GP.cut_outline(m, N2))
    C = m * (N1 + N2) / 2.0
    worst = 0.0
    for k in range(steps):
        th = 2 * math.pi / N1 * k / steps
        a = affinity.rotate(g1, th, origin=(0, 0), use_radians=True)
        b = affinity.translate(affinity.rotate(g2, math.pi - math.pi / N2 - th * N1 / N2, origin=(0, 0), use_radians=True), C, 0)
        worst = max(worst, a.intersection(b).area)
    r = m * N1 / 2.0
    ring = LineString([(r * math.cos(t / 2000.0 * 2 * math.pi / N1 - math.pi / N1), r * math.sin(t / 2000.0 * 2 * math.pi / N1 - math.pi / N1)) for t in range(2001)])
    arc = ring.intersection(g1).length
    return {"max_overlap_fraction": worst / (g1.area / N1), "thickness_ratio": arc / (TOOTH * m), "backlash_mm": play(m, N1, N2), "contact_ratio": GP.contact_ratio(m, N1, N2)}


STOCK = [8, 10, 12, 14, 15, 16, 17, 18, 20, 22, 24, 25, 28, 30, 32, 35, 38, 40, 42, 45, 48, 50, 55, 58]
KEY_T2 = {2: 1.0, 3: 1.4, 4: 1.8, 5: 2.3, 6: 2.8, 8: 3.3, 10: 3.3, 12: 3.3, 14: 3.8, 16: 4.3}      # key width -> depth of the seat in the hub, mm, DIN 6885-1
RIM = 1.2                         # metal under the teeth over the tooth depth 2.25 m: at this backup ratio and above AGMA's rim factor is 1 (Shigley ch. 14)
SHAFT = "1018_cold_drawn"
KEY_LEAST = 2.0                   # a key keeps the design factor asked for, and never less than shaft_key's own default


WEB = {"thick": 0.4, "least": 6.0, "rim": 1.5, "room": 10.0, "deep": 2.0, "corner": 2.0}         # all choices made here: web over face width, its least thickness, rim under the teeth in tooth depths (over RIM), least width and depth worth turning, corner radius of the tool, mm


def web_of(d, deep, m, root, F, T, sy, nd):
    """the recess turned into both faces of a gear -> {"depth", "thick", "r_in", "r_out", "corner", "shear", "allow"}, or None where there is no room, or where the web would not carry the torque. T in N m."""
    r_in, r_out = round(1.6 * d + 2 * deep) / 2, math.floor(root - WEB["rim"] * 2.25 * m)
    depth = math.floor(F - max(WEB["thick"] * F, WEB["least"])) / 2
    if r_out - r_in < WEB["room"] or depth < WEB["deep"]:
        return None
    t = F - 2 * depth
    shear, allow = 1000.0 * T / (2 * math.pi * r_in ** 2 * t), 0.577 * sy / nd               # the torque as shear round the circle where the web meets the hub, against the distortion-energy shear yield (Shigley sec. 5-5)
    return {"depth": depth, "thick": t, "r_in": r_in, "r_out": float(r_out), "corner": min(depth, WEB["corner"]), "shear": shear, "allow": allow} if shear <= allow else None


def tip_break(m, F):
    """how far the tooth tips are broken at both faces, mm: about a third of a module, a choice made here"""
    return min(round(0.35 * m, 1), F / 8)


def wheel(tag, m, N, F, T, sy, nd, bore=None):
    """how one gear sits on its shaft -> {"kind": "bore" or "shaft", "shaft_mm", "stress", "allow", "rim", and for a bore "key", "hub_d", "hub_l"}. T in N m on this shaft, sy of the gear."""
    from . import materials as MAT, shaft_key as SK
    sh = MAT.MATERIALS[SHAFT]["sy"]
    allow = 0.577 * sh * 0.75 / nd
    need = (16000.0 * T / (math.pi * allow)) ** (1 / 3)
    root = m * (N / 2 - 1.25)
    want = f"{tag}_bore_mm"
    d = float(bore) if bore else next((x for k in (ROOM, 1.0) for x in STOCK if x >= need * k ** (1 / 3)), None)
    if d is None:
        raise BadJob(f"spur_gear: the {tag}'s shaft would have to be {need:.0f} mm for {T:.0f} N m, over the {STOCK[-1]} mm this key table covers")
    if bore and d < need - 1e-9:
        raise BadJob(f"spur_gear: {want} = {d:g} is too thin for {T:g} N m; the shaft needs at least {math.ceil(need * 10) / 10:g} mm")
    if bore and not 6 < d <= 58:
        raise BadJob(f"spur_gear: {want} = {d:g} must be over 6 and up to 58 (the key sizes listed)")
    w = {"teeth": N, "shaft_mm": d, "stress": 16000.0 * T / (math.pi * d ** 3), "allow": allow, "root_r": root, "tip": tip_break(m, F)}
    b, h = SK.key_for(d)
    w["rim"] = (root - d / 2 - KEY_T2[b]) / (2.25 * m)
    if w["rim"] < RIM:
        if bore:
            raise BadJob(f"spur_gear: {want} = {d:g} leaves too little metal under the {tag}'s teeth; leave it out and the {tag} is made in one piece with its shaft")
        if d > 2 * root:
            raise BadJob(f"spur_gear: the {tag} needs a {d:g} mm shaft, wider than its own {2 * root:.1f} mm root; lower the torque or the ratio, or ask for stronger steel")
        return {**w, "kind": "shaft", "stub": 2.5 * d}
    nk = max(nd, KEY_LEAST)
    needs = 4000.0 * T * nk / (d * h * min(sy, sh))          # crushing on half the key's height
    L = next((x for k in (ROOM, 1.0) for x in SK.LENGTHS if x >= k * needs), None)
    if L is None:
        raise BadJob(f"spur_gear: no single key up to {SK.LENGTHS[-1]} mm carries {T:g} N m on the {tag}'s {d:g} mm shaft; give a bigger {want}")
    L = max([L, *(x for x in SK.LENGTHS if x <= F)])          # the longest stock key the gear is wide enough for: a shorter one would leave face unused. Longer than the face only when the torque needs it
    deep = KEY_T2[b]
    hub = max(0.0, L + 2.0 - F) if L > F else 0.0
    return {**w, "kind": "bore", "key": {"b": b, "h": h, "L": L, "t2": deep, "crush": 4000.0 * T / (d * h * L), "allow": min(sy, sh) / nk, "factor": nk}, "hub_l": hub, "hub_d": min(round(1.6 * d + 2 * deep), 2 * root - 0.5 * m) if hub else 0.0, "web": web_of(d, deep, m, root, F, T, sy, nd)}


def bore_outline(w, n=72):
    """the bore with its key seat, counter-clockwise from the seat's corner, the seat towards +Y"""
    r, k = w["shaft_mm"] / 2, w["key"]
    a = math.asin(k["b"] / 2 / r)
    a0, a1 = math.pi / 2 + a, 2.5 * math.pi - a
    arc = [(r * math.cos(a0 + (a1 - a0) * i / n), r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]
    return [*arc, (k["b"] / 2, r + k["t2"]), (-k["b"] / 2, r + k["t2"])]


def bore_cut(w, n=4):
    """the same loop for the cutting file: the bore as n true arcs, each corner with its bulge (the tangent of a quarter of the arc's angle), the key seat as straight lines"""
    pts = bore_outline(w, n)
    turn = 2 * math.pi - 2 * math.asin(w["key"]["b"] / w["shaft_mm"])
    return [(x, y, math.tan(turn / n / 4) if i < n else 0.0) for i, (x, y) in enumerate(pts)]


def wheel_solid(w, m, F, teeth=True):
    """the gear from z = 0 to F, a boss above it; `teeth=False`: the plain blank at the outside diameter, as a gear drawing shows it. The blank is turned whole first and the teeth are cut last,
    in one step: with a thousand faces to a gear, every further cut costs as much again"""
    from build123d import Align, Axis, Box, Cylinder, Plane, Polyline, Pos, extrude, make_face, revolve
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    ra, c, d = m * (w["teeth"] / 2 + 1), w.get("tip") or 0.0, w["shaft_mm"]
    rim = [(ra - c, 0), (ra, c), (ra, F - c), (ra - c, F)] if c else [(ra, 0), (ra, F)]
    below, above, r = (w["stub"], w["stub"], d / 2) if w["kind"] == "shaft" else (0.0, w["hub_l"], w["hub_d"] / 2)
    prof = [(0, -below), *([(r, -below), (r, 0)] if below else []), *rim, *([(r, F), (r, F + above)] if above else []), (0, F + above)]
    s = revolve(make_face(Plane.XZ * Polyline(*prof, close=True)), Axis.Z)
    if w["kind"] == "bore":
        if w.get("web"):
            s = s - _recess(w["web"], 0.0, 1) - _recess(w["web"], F, -1)
        if above:                                       # the recess may be wider at the hub than the boss is
            s = s + Cylinder(r, F + above, align=low)
        k, top = w["key"], F + above + 1
        s = s - Pos(0, 0, -1) * Cylinder(d / 2, top + 1, align=low) - Pos(0, (d / 2 + k["t2"]) / 2, -1) * Box(k["b"], d / 2 + k["t2"], top + 1, align=low)
    return s & Pos(0, 0, -below) * extrude(make_face(Polyline(*GP.cut_outline(m, w["teeth"]), close=True)), amount=below + F + above) if teeth else s


def _recess(q, z, up):
    """what a lathe takes out of one face: a flat-bottomed ring with rounded corners, from z = `z` towards `up`"""
    from build123d import Axis, Line, Plane, ThreePointArc, Wire, make_face, revolve
    r, h, a, b = q["corner"], q["depth"], q["r_in"], q["r_out"]
    k, at = r * (1 - math.sqrt(0.5)), lambda x, y: (x, 0, z + up * y)
    edges = [Line(at(a, -1), at(a, h - r)), ThreePointArc(at(a, h - r), at(a + k, h - k), at(a + r, h)), Line(at(a + r, h), at(b - r, h)), ThreePointArc(at(b - r, h), at(b - k, h - k), at(b, h - r)), Line(at(b, h - r), at(b, -1)), Line(at(b, -1), at(a, -1))]
    return revolve(make_face(Wire(edges)), Axis.Z)


def span(m, N, phi_deg=20.0):
    """(teeth, mm) between a disc micrometer's flat faces over that many teeth: k - 1 base pitches and one base tooth thickness, W = m cos(phi) (pi (k - 1/2) + N inv(phi)),
    less the thinning, which shortens the base thickness by cos(phi) of itself
    (KHK gear technical reference, tooth thickness, table 5.10, for no profile shift; the test measures it on the drawn outline)"""
    k = max(2, round(N * phi_deg / 180.0 + 0.5))
    return k, m * math.cos(math.radians(phi_deg)) * (math.pi * (k - 0.5) + N * GP.inv(math.radians(phi_deg)) - GP.BACKLASH / 2)


def tooth_table(m, N, mate=None):
    """what a gear cutter reads off the sheet"""
    k, W = span(m, N)
    return [("Teeth", f"{N}"), ("Module", f"{m:g} mm"), ("Pressure angle", "20\u00b0"), ("Tooth form", "full depth, no shift"), ("Pitch diameter", f"{m * N:g} mm"), ("Root diameter", f"{m * (N - 2.5):g} mm"), ("Tooth depth", f"{2.25 * m:g} mm"),
            (f"Across {k} teeth", f"{W:.3f} mm"), *([("Mating gear", f"{mate} teeth"), ("Centre distance", f"{m * (N + mate) / 2:g} mm")] if mate else []), ("Backlash of the pair", f"{GP.BACKLASH * m:.3g} mm"), ("Backlash allowed", f"{GP.BACKLASH_LEAST * m:.3g} to {GP.BACKLASH_MOST * m:.3g} mm"), ("Tooth on pitch circle", f"{TOOTH * m:.3f} mm"), ("Accuracy class", "none asked for")]


def write_gear_files(out, m, w, face, tag, mat=None, log=None, mate=None):
    pts, N, S = GP.cut_outline(m, w["teeth"]), w["teeth"], DL.size
    d, ra = w["shaft_mm"], m * (w["teeth"] / 2 + 1)
    data = "Have the teeth hobbed or wire cut; the tooth outline DXF and the solid show their shape. The views show the blank, with its pitch circle (chain line) and root circle (thin line)."
    data += f" The teeth are {GP.BACKLASH / 2 * m:.3g} mm thinner than standard on the pitch circle, half of the pair's backlash." + (f" Break the tooth tips {w['tip']:g} mm x 45\u00b0 at both faces." if w.get("tip") else "")
    dims = [S("Outside", 2 * ra, (-ra, 0, face), (ra, 0, face), "diameter"), S("Face", face, (ra, 0, 0), (ra, 0, face), "right")]
    if w["kind"] == "shaft":
        z = w["stub"]
        dims += [S("Shaft", d, (-d / 2, 0, face + z), (d / 2, 0, face + z), "diameter"), S("Shaft each side", z, (d / 2, 0, face), (d / 2, 0, face + z), "right"), S("Overall", face + 2 * z, (-d / 2, 0, -z), (-d / 2, 0, face + z), "left")]
    else:
        k, top = w["key"], face + w["hub_l"]
        data += f" Key seat {k['b']:g} wide, {d + k['t2']:g} mm across bore and seat (DIN 6885-1). Bore H7, to slide on h6 ground bar; fit the seat to the key."
        dims += [S("Bore", d, (-d / 2, 0, top), (d / 2, 0, top), "diameter"), S("Key seat", k["b"], (-k["b"] / 2, d / 2 + k["t2"], top), (k["b"] / 2, d / 2 + k["t2"], top), "top"), S("Bore and key seat", d + k["t2"], (0, -d / 2, top), (0, d / 2 + k["t2"], top), "left")]
        q = w.get("web")
        if q:
            data += f" Both faces are turned out {q['depth']:g} mm deep between \u00d8{2 * q['r_in']:g} and \u00d8{2 * q['r_out']:g} mm, corners R{q['corner']:g}, which leaves a web {q['thick']:g} mm thick."
            dims += [S("Recess outside", 2 * q["r_out"], (-q["r_out"], 0, face), (q["r_out"], 0, face), "diameter")]
        if w["hub_l"]:
            dims += [S("Boss", w["hub_d"], (-w["hub_d"] / 2, 0, top), (w["hub_d"] / 2, 0, top), "diameter"), S("Overall", top, (-ra, 0, 0), (-ra, 0, top), "left")]
    files, _ = DL.part(out, tag, wheel_solid(w, m, face), tag.capitalize(), dims, turned=True, info=data, draw=wheel_solid(w, m, face, teeth=False), log=log, material=mat, data=tooth_table(m, N, mate), rings=[(m * N, "c"), (m * (N - 2.5), "d")])
    path = os.path.join(out, "cut", tag, "profile.dxf")
    try:
        DL.cut_file(path, [(pts, "CUT_OUTER"), *([(bore_cut(w), "CUT_INNER")] if w["kind"] == "bore" else [])])
        files[f"{tag}_dxf"] = path
    except ImportError:
        files[f"{tag}_dxf_error"] = "ezdxf not installed"
    return files


def wheels(req, m, N1, N2, F, T):
    """both gears on their shafts, for a pinion torque T"""
    from . import materials as MAT
    sy = float(req["yield_mpa"]) if "yield_mpa" in req else MAT.MATERIALS[req.get("material", "1018_cold_drawn")]["sy"]
    nd = float(req.get("design_factor", 3.0))
    return {"pinion": wheel("pinion", m, N1, F, T, sy, nd, req.get("pinion_bore_mm")), "gear": wheel("gear", m, N2, F, T * N2 / N1, sy, nd, req.get("gear_bore_mm"))}


def _rows(W):
    rows = []
    for tag, w in W.items():
        rows.append({"name": f"{tag} shaft is strong enough", "expr": f"{w['allow']} / {w['stress']}", "limit": 1.0, "op": ">=", "unit": "x",
                     "source": f"tau = 16 T / (pi d^3) = {w['stress']:.1f} MPa, d {w['shaft_mm']:g} mm, against 0.577 Sy x 0.75 over the design factor = {w['allow']:.1f} MPa ({SHAFT}); bending not included"})
        if w["kind"] == "bore":
            k = w["key"]
            rows += [{"name": f"{tag} key holds", "expr": f"{k['allow']} / {k['crush']}", "limit": 1.0, "op": ">=", "unit": "x",
                      "source": f"sigma = 4 T / (d h L) = {k['crush']:.1f} MPa, key {k['b']:g} x {k['h']:g} x {k['L']:g} mm (DIN 6885-1), lower yield of gear and shaft over {k['factor']:g}; shear of a key this square is always the lesser"},
                     {"name": f"{tag} has enough metal under its teeth", "expr": f"{w['rim']}", "limit": RIM, "op": ">=", "unit": "x", "source": f"from the bottom of the key seat to the root circle, over 2.25 m; below {RIM:g} AGMA's rim factor adds bending stress (Shigley ch. 14)"
                      + (f"; the recessed faces leave {WEB['rim']:g} or more, and their {w['web']['thick']:g} mm web carries the torque at {w['web']['shear']:.1f} MPa in shear, of {w['web']['allow']:.0f} allowed" if w.get("web") else "")}]
    return rows


def _lists(req, W, p, mat):
    buy, todo = [], []
    for tag, w in W.items():
        if w["kind"] == "bore":
            k = w["key"]
            buy += [DL.item(f"Key steel for the {tag}", 1, f"DIN 6885, {k['b']:g} x {k['h']:g} x {k['L']:g} mm"), DL.item(f"Shaft for the {tag}", 1, f"{w['shaft_mm']:g} mm ground bar, 1018 or stronger", "Length to suit your bearings.")]
            todo.append(f"Cut the matching key seat in the {tag}'s {w['shaft_mm']:g} mm shaft, and keep the {tag} from sliding along it.")
        else:
            todo.append(f"The {tag} is one piece with its {w['shaft_mm']:g} mm shaft, because a bore would leave too little metal under the teeth. Turn the shaft's ends to suit your bearings.")
    return buy, [*todo, f"Set the two shafts {(p['d1'] + p['d2']) / 2:g} mm apart. The teeth are cut {GP.BACKLASH / 2 * p['m']:.3g} mm thin on each gear, so the pair then has {GP.BACKLASH * p['m']:.3g} mm of play; check it with a feeler gauge before you fix the bearings.", "Check the shafts for bending once you know where the bearings go."]


def spur_gear(job, out, log, **opts):
    from . import verify as VF, materials as MAT
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    os.makedirs(out, exist_ok=True)
    if "pinion_rpm" not in req or "ratio" not in req or not ("torque_nm" in req or "power_kw" in req):
        raise BadJob("spur_gear: requirements need pinion_rpm, ratio and torque_nm (or power_kw)")
    GC.check_requirements("spur_gear", req, positive=("pinion_rpm", "ratio", "torque_nm", "power_kw", "yield_mpa", "allowable_contact_mpa", "elastic_modulus_gpa", "poissons_ratio", "pinion_bore_mm", "gear_bore_mm"), zero_ok=("ratio_tolerance",), factors=("design_factor",), known=("profile", "material", "hardness_hb", "steel_grade",))
    n1, ratio = float(req["pinion_rpm"]), float(req["ratio"])
    T = float(req["torque_nm"]) if "torque_nm" in req else float(req["power_kw"]) * 1000.0 / (2 * math.pi * n1 / 60.0)
    if "torque_nm" in req and "power_kw" in req:
        Tp = float(req["power_kw"]) * 1000.0 / (2 * math.pi * n1 / 60.0)
        if abs(Tp / T - 1) > 0.02:             # 2 %: my choice, room for rounding
            raise BadJob(f"spur_gear: torque_nm {T:g} at {n1:g} rpm is {T * 2 * math.pi * n1 / 60e3:.3g} kW, and the job says power_kw {float(req['power_kw']):g} ({Tp:.3g} N m): give one of them, or make them agree")
        T = max(T, Tp)
    prof = req.get("profile", "milled")
    if prof not in VELOCITY_A:
        raise BadJob(f"spur_gear: profile must be one of {sorted(VELOCITY_A)}")
    a = VELOCITY_A[prof]
    nd = float(req.get("design_factor", 3.0))
    tol = float(req.get("ratio_tolerance", 0.03))
    mat = req.get("material", "1018_cold_drawn")
    sy = float(req["yield_mpa"]) if "yield_mpa" in req else MAT.MATERIALS[mat]["sy"]
    allow = sy / nd
    sc = float(req["allowable_contact_mpa"]) if "allowable_contact_mpa" in req else None
    if sc is None and "hardness_hb" in req:
        sc = surface_strength_from_hardness(float(req["hardness_hb"]), int(req.get("steel_grade", 1)))
    wear, sc_from = nd, "given by the user"          # the load factor the faces are held to
    if sc is None and "yield_mpa" not in req and MAT.MATERIALS[mat].get("hb"):
        hb = MAT.MATERIALS[mat]["hb"]
        sc, wear, sc_from = soft_steel_strength(hb), SH_MIN ** 2, f"for {mat} at Brinell {hb:g}, 1e7 turns or more (JGMA 402-01 as printed in KHK's Gear Guide, table 10.12), safety factor {SH_MIN:g} on stress from the same guide"
    Eg_, nu_ = float(req.get("elastic_modulus_gpa", 207.0)) * 1000.0, float(req.get("poissons_ratio", 0.292))
    Cp = elastic_coefficient(Eg_, nu_, Eg_, nu_)
    pick = None
    tried = 0
    vmax, too_fast = max_speed_ms(V_QUALITY[prof]), None
    for room in (ROOM, 1.0):
        for m in MODULES:
            for Np in PINION_TEETH:
                Ng = round(ratio * Np)
                if abs(Ng / Np - ratio) / ratio > tol:
                    continue
                if GP.contact_ratio(m, Np, Ng) < MIN_CONTACT_RATIO:
                    continue
                d1, d2 = m * Np, m * Ng
                V = math.pi * d1 / 1000.0 * n1 / 60.0
                if V > vmax:
                    too_fast = min(V, too_fast or V)
                    continue
                Wt = 2000.0 * T / d1
                cp = math.pi * m
                for k in (3, 4, 5):
                    F = min(math.ceil(k * cp), math.floor(5 * cp))      # whole millimetres, never past 5 circular pitches (a plain ceil gave 24 mm against a 23.56 mm limit)
                    if F < 3 * cp:
                        continue
                    tried += 1
                    s1 = bending_stress(Wt, F, m, lewis_y(Np) * THINNER, V, a)
                    s2 = bending_stress(Wt, F, m, lewis_y(Ng) * THINNER, V, a)
                    sigc = contact_stress(Wt, F, d1, d2, (a + V) / a, Cp) if sc is not None else None
                    if max(s1, s2) * room <= allow and (sc is None or (sc / sigc) ** 2 >= wear * room):
                        pick = dict(sigc=sigc, m=m, Np=Np, Ng=Ng, F=F, k=k, d1=d1, d2=d2, V=V, Wt=Wt, s1=s1, s2=s2, Y1=lewis_y(Np), Y2=lewis_y(Ng))
                        break
                if pick:
                    break
            if pick:
                break
        if pick:
            break
    if pick is None:
        if too_fast is not None and not tried:
            raise BadJob(f"spur_gear: even the smallest pinion runs at {too_fast:.0f} m/s at {n1:g} rpm; {prof} teeth are good for {vmax:.0f} m/s (Shigley eq. 14-29 at AGMA quality {V_QUALITY[prof]}), and the velocity factor says nothing beyond that")
        contact_note = f" and a contact load factor of {wear:.3g} on Sc {sc:.4g} MPa" if sc is not None else ""
        raise BadJob(f"spur_gear: no module up to {MODULES[-1]:g} mm with 17 to {PINION_TEETH[-1]} pinion teeth and a face of 3 to 5 circular pitches keeps both gears under Sy / {nd:g} = {allow:.0f} MPa in bending{contact_note} at {T:.1f} N m and ratio {ratio:g}")
    p = pick
    log("picked", sizes_tried=tried, module_mm=p["m"], teeth=[p["Np"], p["Ng"]], face_mm=p["F"])
    p_cp = math.pi * p["m"]
    W = wheels(req, p["m"], p["Np"], p["Ng"], p["F"], T)
    mesh = mesh_check(p["m"], p["Np"], p["Ng"])
    man = {"name": req.get("name", "spur_gear"), "revision": "r1", "requirements": [], "_dir": out,
           "stages": {"formulas": [
               {"name": "pinion Lewis bending stress against yield over the factor", "expr": f"{allow} / {p['s1']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"sigma = Kv Wt / (F m Y k), Wt {p['Wt']:.1f} N, F {p['F']} mm, m {p['m']:g} mm, Y {p['Y1']:.3f} ({p['Np']} teeth, Shigley table 14-2), k {THINNER:.3f} for the thinner tooth, V {p['V']:.2f} m/s, Kv {(a + p['V']) / a:.3f} ({prof}); Sy {sy:g} MPa over {nd:g}"},
               {"name": "gear Lewis bending stress against yield over the factor", "expr": f"{allow} / {p['s2']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"sigma = Kv Wt / (F m Y k), the same load on {p['Ng']} teeth: Kv {(a + p['V']) / a:.3f}, Wt {p['Wt']:.1f} N, F {p['F']} mm, m {p['m']:g} mm, Y {p['Y2']:.3f}, k {THINNER:.3f} for the thinner tooth"},
               *([{"name": "Hertz contact stress at the pitch point: load factor (Sc / sigma_c)^2 over the design factor", "expr": f"({sc} / {p['sigc']}) ** 2 / {wear}", "limit": 1.0, "op": ">=", "unit": "x",
                   "source": f"sigma_c = Cp sqrt(Kv Wt / (F cos phi) (1/r1 + 1/r2)) = {p['sigc']:.0f} MPa, Cp {Cp:.1f} sqrt(MPa) (E {Eg_ / 1000:g} GPa, nu {nu_:g}), Sc {sc:.4g} MPa {sc_from} (Shigley eq. 14-11 to 14-14)"}] if sc is not None else []),
               {"name": "pitch-line speed within the range of the tooth quality", "expr": f"{vmax} / {p['V']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"V {p['V']:.2f} m/s against [A + (Qv - 3)]^2 / 200 = {vmax:.1f} m/s at Qv {V_QUALITY[prof]}, the best number of the class ({prof}); Shigley eq. 14-29"},
               {"name": "contact ratio at least the chosen minimum", "expr": f"{mesh['contact_ratio']} / {MIN_CONTACT_RATIO}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": "mc = (sqrt(ra1^2 - rb1^2) + sqrt(ra2^2 - rb2^2) - C sin phi) / (pi m cos phi), Shigley; the minimum 1.2 is my choice"},
               {"name": "meshed outlines do not overlap over one tooth pitch", "expr": f"{OVERLAP_LIMIT} / max({mesh['max_overlap_fraction']}, 1e-12)", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"40 steps of the drawn involute outlines at the standard centre distance, worst overlap area as a fraction of one tooth's area {mesh['max_overlap_fraction']:.2e}, polygon (not exact curve), no root fillet drawn"},
               {"name": "play between the teeth is enough to run", "expr": f"{mesh['backlash_mm']} / {GP.BACKLASH_LEAST * p['m']}", "limit": 1.0, "op": ">=", "unit": "x",
                "source": f"{mesh['backlash_mm']:.3f} mm along the pitch circle, measured on the two drawn outlines at the centre distance; 0.03 to 0.05 modules, Jones and Ryffel, Gear Design Simplified, p. 20, as quoted by Wikipedia's Backlash page"},
               {"name": "play between the teeth is no more than usual", "expr": f"{GP.BACKLASH_MOST * p['m']} / {mesh['backlash_mm']}", "limit": 1.0, "op": ">=", "unit": "x", "source": "the same outlines; 0.05 modules at most, Jones and Ryffel, Gear Design Simplified, p. 20, as quoted by Wikipedia's Backlash page"},
               {"name": "pitch-circle tooth thickness against the size on the drawing", "expr": f"{mesh['thickness_ratio']}", "limit": 0.995, "op": ">=", "unit": "x",
                "source": "arc length of the pinion tooth outline on its pitch circle over pi m / 2 - 0.02 m (should be 1.000 within the polygon's sampling)"},
               {"name": "pinion at least 17 teeth (no undercut at 20 degrees)", "expr": f"{p['Np']} / 17", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: 17 teeth is the 20 degree full-depth undercut limit"},
               {"name": "face width at least 3 circular pitches", "expr": f"{p['F']} / {3 * p_cp}", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: F between 3 p and 5 p as a general rule"},
               {"name": "face width at most 5 circular pitches", "expr": f"{5 * p_cp} / {p['F']}", "limit": 1.0, "op": ">=", "unit": "x", "source": "Shigley: F between 3 p and 5 p as a general rule"},
               {"name": "tooth ratio within tolerance of the requirement", "expr": f"{tol} / {max(abs(p['Ng'] / p['Np'] - ratio) / ratio, 1e-9)}", "limit": 1.0, "op": ">=", "unit": "x", "source": f"{p['Ng']}/{p['Np']} = {p['Ng'] / p['Np']:.4f} against {ratio:g}"},
               *_rows(W)]}}
    json.dump(man, open(os.path.join(out, man["name"] + ".verify.json"), "w"), indent=1)
    ver = VF.verify(man, os.path.join(out, "verify"), log)
    summary = {"requirements": req, "module_mm": p["m"], "pinion_teeth": p["Np"], "gear_teeth": p["Ng"], "face_width_mm": p["F"], "face_in_circular_pitches": p["F"] / (math.pi * p["m"]),
               "pitch_diameters_mm": [p["d1"], p["d2"]], "centre_distance_mm": (p["d1"] + p["d2"]) / 2, "pitch_line_speed_ms": p["V"], "tangential_load_n": p["Wt"],
               "bending_stress_mpa": [p["s1"], p["s2"]], "contact_stress_mpa": p["sigc"], "surface_strength_mpa": sc, "contact_load_factor": wear if sc is not None else None, "contact_ratio": mesh["contact_ratio"], "backlash_mm": mesh["backlash_mm"], "mesh_overlap_fraction": mesh["max_overlap_fraction"], "allowable_mpa": allow, "velocity_factor": (a + p["V"]) / a, "ratio": p["Ng"] / p["Np"], "wheels": W,
               "record_status": ver["metrics"]["record_status"], "verified": ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"]}
    json.dump(summary, open(os.path.join(out, "spur_gear.json"), "w"), indent=1, default=float)
    files = {}
    for tag, w in W.items():
        files.update(write_gear_files(out, p["m"], w, p["F"], tag, mat, log, mate=next(x["teeth"] for t, x in W.items() if t != tag)))
    files.update(DL.lists(out, *_lists(req, W, p, mat)))
    return {"outputs": {"summary": os.path.join(out, "spur_gear.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": ver["checks"], "metrics": {"module_mm": p["m"], "teeth": [p["Np"], p["Ng"]], "face_mm": p["F"], "verified": summary["verified"]}}
