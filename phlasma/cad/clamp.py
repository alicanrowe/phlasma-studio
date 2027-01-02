"""`phlasma cad clamp requirements.json`: plain requirements in, a verified C-clamp out, with no hand edits.

requirements: {"name", "opening_mm": widest workpiece, "throat_mm": depth from the spine to the screw axis, "force_n": clamp force wanted,
               "hand_torque_nm": what a hand can put on the screw, "frame_material": "6061_T6", "a_mm": [lo, hi], "t_mm": [lo, hi]}
Steps, each one a named method with its source:
  1. screw: the smallest ISO coarse thread (M6 to M12, class 8.8) whose torque can make the force wanted, T = K F d with K = 0.2 (Shigley 10th ed. eq. 8-27, Table 8-15), and which at the
     most a hand can do holds pull and twist together with 1.5 on yield (von Mises at the thread's root, as Shigley works the C-clamp of problem 8-7) and does not bow with 2.0
     (Euler or Johnson column at the root diameter, the same problem, part d).
  2. the frame is a feature tree (features.py): a fully constrained 8-point C outline of arm width `a`, extruded to plate thickness `t`, every corner of the outline rounded to
     r = 0.4 a, and a hole for the screw cut in the top arm. The gap between the jaws is the opening asked for plus the height of the pad, so the whole opening can be used.
     Dimensions are expressions of the requirements, so the history rebuilds for any (a, t).
  3. search (optimize.py, grid) over (a, t) for the least mass with every row of the manifest passing: spine bending (sigma = F/A + M c/I, n >= 2 on yield), the inside corners as curved
     beams (Winkler, Shigley Table 3-4), arm bending, thread stripping in the frame, wall beside the hole, and a waterjet web rule. t is a plate thickness that is sold, a goes in steps
     of 0.5 mm. The frame's strength rows are given 1.15 times what they need wherever the search is free to (ROOM, a choice made here); what passes stays as it was.
  4. verify (verify.py) on that design: clash over the screw travel, the same rows, one sealed record with explain.md.
  5. STEP files and drawings of every part that is made (frame, screw, pad, handle hub and bar), the flat cut file (DXF) with its corner arcs, a shopping list and what is left to do.
Simulation only: nothing is built. The thread is modelled as a plain rod at its nominal diameter; the frame's repeated use is checked at its
worst place, the inside corners, at the rated force and for the number of times asked (not for the overload a hand can make). The hole's thread strength assumes full engagement over the arm thickness. The screw's repeated-use row counts its pull, not its twist. The pad, the handle's hub and its pin are drawn and written out but not checked."""
import copy
import json
import math
import os

from ..core.jobs import BadJob
from . import deliver as DL, generator_contract as GC
from .sheet import TAP_DRILL, _inch

# ISO 261 coarse threads: (name, d mm, pitch mm, tensile stress area mm2, ISO 898-1 / Shigley Table 8-1)
ISO_COARSE = [("M6", 6.0, 1.0, 20.1), ("M8", 8.0, 1.25, 36.6), ("M10", 10.0, 1.5, 58.0), ("M12", 12.0, 1.75, 84.3)]
K_TORQUE = 0.2            # Shigley 10th ed. Table 8-15, "non-plated, black finish": K = 0.30; "zinc-plated" 0.20; "lubricated" 0.18; 0.2 is the commonly used mean value (eq. 8-27)
SP_88 = 600.0             # MPa proof strength, ISO 898-1 class 8.8
# plate thicknesses sold in millimetres, mm. 2 to 6, 8, 10, 15, 20, 25, 30: McMaster-Carr, metric 6061 sheets and bars; 12, 16, 40: 1st Choice Metals, 6082-T6 plate (both read 1 Jan 2027)
PLATE = [2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 15.0, 16.0, 20.0, 25.0, 30.0, 40.0]
ROOM = 1.15               # what a size that is free to change is given over what it needs, as for made parts (request/run.py IN_HAND): a choice made here, not a limit. A design that only just passes still passes
SCREW_ROOM = 1.1          # the same for the screw, which comes in steps: an M6 with 1.14 times what it needs is not worth an M8 and its bigger hole
N_TWIST, N_BOW = 1.5, 2.0  # factors chosen here. 1.5 on yield is what the pull alone was held to; 2.0 is a little over AISC 360 ch. E for a slender column, 1.67 / 0.877 = 1.90 on the Euler load


def root_d(d, pitch):
    """minor diameter of the external thread, d3 = d - 1.2269 P (ISO 68-1)"""
    return d - 1.2269 * pitch


def screw_mises(force_n, torque_nmm, dr):
    """pull and twist together at the root of the thread: sigma = 4 F / (pi dr^2), tau = 16 T / (pi dr^3), von Mises sqrt(sigma^2 + 3 tau^2). The body stresses are those of Shigley's C-clamp (11th ed.,
    problem 8-7 c: 5.77 and 6.10 kpsi). The whole torque is taken with the whole pull, though no one section of the screw carries both in full: conservative."""
    return math.sqrt((4 * force_n / (math.pi * dr ** 2)) ** 2 + 3 * (16 * torque_nmm / (math.pi * dr ** 3)) ** 2)


def column_load(dr, length, sy, E, C=1.0):
    """(critical load, "Euler" or "Johnson") of a round column of diameter dr: k = dr / 4, tangent point (l/k)1 = sqrt(2 pi^2 C E / Sy) (Shigley eqs. 4-45 and 4-48, used for a C-clamp's screw at its
    root diameter in problem 8-7 d, 11th ed.: 9995 lbf). C = 1 holds neither end against turning; Shigley takes 1.2 for a screw in its thread and a swivel pad."""
    A, lk = math.pi * dr * dr / 4, 4 * length / dr
    if lk > math.sqrt(2 * math.pi ** 2 * C * E / sy):
        return C * math.pi ** 2 * E * A / lk ** 2, "Euler"
    return A * (sy - (sy * lk / (2 * math.pi)) ** 2 / (C * E)), "Johnson"


def free_length(opening_mm, d, torque_nm=0.0):
    """the longest the screw ever stands between the top arm and the floor of its pad: wound right down with nothing between the jaws"""
    return opening_mm + trim(d, torque_nm)["bore"] + LIFT


def hand_limit_n(d, pitch, factor=N_TWIST):
    """the most force the screw may be wound to: pull and twist (T = K F d) together reach yield over `factor`"""
    from .materials import MATERIALS
    return MATERIALS["8.8_steel"]["sy"] / factor / screw_mises(1.0, K_TORQUE * d, root_d(d, pitch))


def lasts(force_n, At, factor=1.5):
    """whether the screw takes 0 to `force_n` again and again: Goodman on 129 MPa (see the manifest's fatigue row)"""
    from .lifecycle import safety_factor
    from .materials import MATERIALS
    half = force_n / 2.0 / At
    return safety_factor("goodman", half, half, 129.0, MATERIALS["8.8_steel"]["sut"]) >= factor


# 6061-T6 under repeated load: G. T. Yahr, "Fatigue design curves for 6061-T6 aluminum", Oak Ridge National Laboratory (ASME PVP), https://digital.library.unt.edu/ark:/67531/metadc1385799/ , opened
# 1 Jan 2027. Fit to fully reversed tests: S = 2 100 000 / sqrt(N) + 14 000 psi, the 96.5 MPa being where it levels off. Mean stress by Gerber with Su = 290 MPa (42 ksi). The design curve is that fit at half
# the stress or a twentieth of the life, whichever is lower; its table 1 gives 99.46 MPa at 20 000 cycles with no mean stress.
AL_FIT, AL_LONG, AL_SU = 14479.0, 96.5, 290.0          # MPa; 2.1e6 psi = 14 479 MPa


def frame_repeats(mat, cycles, de=None):
    """(allowed alternating stress in MPa with no mean stress, strength the mean stress is set against, factor asked, exponent of the mean stress, source) for a frame loaded from nothing to full `cycles` times"""
    from .lifecycle import marin_endurance_limit
    from .materials import MATERIALS
    m = MATERIALS[mat]
    if mat == "6061_T6":
        fit = lambda n: AL_FIT / math.sqrt(n) + AL_LONG
        return min(fit(cycles) / 2, fit(20 * cycles)), AL_SU, 1.0, 2, (
            f"6061-T6 design curve of G. T. Yahr, Oak Ridge National Laboratory, https://digital.library.unt.edu/ark:/67531/metadc1385799/ : tests fit S = {AL_FIT:g} / sqrt(N) + {AL_LONG:g} MPa, and the curve takes "
            f"half the stress or a twentieth of the life, whichever is lower; mean stress by Gerber with {AL_SU:g} MPa. The 1 it must reach has that factor of two inside it")
    if not m["steel"]:
        raise BadJob(f"clamp: no repeated-load figure with a source for a frame in {mat}")
    se, _ = marin_endurance_limit(m["sut"], "machined", de)
    f = 0.9 * m["sut"]
    s = se if cycles >= 1e6 else min(f, f * (max(cycles, 1e3) / 1e3) ** (-math.log10(f / se) / 3))
    return s, m["sut"], 1.5, 1, (f"Goodman line; strength for {cycles:g} times {s:.1f} MPa on the line through 0.9 Sut at a thousand and the endurance limit {se:.1f} MPa at a million (Shigley 10th ed. ch. 6: 0.5 Sut, "
                                  f"machined surface, size of the largest section allowed), Sut {m['sut']:g} MPa; factor 1.5, as for the screw")


def winds_to(d, pitch, torque_nm, opening_mm=None):
    """the force a hand's torque makes with this screw; None when that would overload it or, over this opening, bow it"""
    from .materials import MATERIALS
    f, m = torque_nm * 1000.0 / (K_TORQUE * d), MATERIALS["8.8_steel"]
    if f > hand_limit_n(d, pitch) or (opening_mm and f > 0 and column_load(root_d(d, pitch), free_length(opening_mm, d, torque_nm), m["sy"], m["E"] * 1000.0)[0] < N_BOW * f):
        return None
    return f


def pick_screw(force_n, torque_nm, proof_factor=N_TWIST, fatigue_force_n=None, fatigue_factor=1.5, opening_mm=None):
    """smallest coarse thread that (a) can make `force_n` from `torque_nm`, T = K F d, (b) holds the pull and the twist of that whole torque with `proof_factor` on yield, (c) lasts at `fatigue_force_n`
    when given, and (d) does not bow at the hand's force when `opening_mm` is given. A screw with SCREW_ROOM to spare is preferred to a smaller one that only just passes."""
    from .materials import MATERIALS
    T, m = torque_nm * 1000.0, MATERIALS["8.8_steel"]
    for room in (SCREW_ROOM, 1.0):
        for name, d, pitch, At in ISO_COARSE:
            f_hand = T / (K_TORQUE * d)
            if f_hand < force_n or f_hand > hand_limit_n(d, pitch, proof_factor * room):
                continue
            if fatigue_force_n and not lasts(fatigue_force_n, At, fatigue_factor * room):          # the fatigue stage would fail a screw the overload test accepts: skip it here instead
                continue
            if opening_mm and column_load(root_d(d, pitch), free_length(opening_mm, d, torque_nm), m["sy"], m["E"] * 1000.0)[0] < N_BOW * room * f_hand:
                continue
            return {"name": name, "d": d, "pitch": pitch, "At": At, "f_hand_n": f_hand, "proof_n": SP_88 * At}
    raise BadJob(f"clamp: no M6-M12 screw makes {force_n} N from {torque_nm} N m and survives the hand overload at {proof_factor}x yield" + (f" without bowing over {opening_mm:g} mm" if opening_mm else ""))


def screw_for(req):
    """the screw a clamp's requirements lead to"""
    return pick_screw(float(req["force_n"]), float(req["hand_torque_nm"]), fatigue_force_n=float(req["force_n"]), opening_mm=float(req["opening_mm"]))


def curved_beam(ri, h):
    """(K, rn): peak bending stress at the inside of a rectangular curved beam over the straight-beam 6 M / (b h^2), and the neutral radius. Winkler: rn = h / ln(ro / ri),
    e = rc - rn, sigma_i = M (rn - ri) / (b h e ri) (Shigley 10th ed. eq. 3-65 and Table 3-4)."""
    rn = h / math.log((ri + h) / ri)
    e = ri + h / 2 - rn
    return (rn - ri) * h / (6 * e * ri), rn


ROUND = 0.4                                   # every corner's radius as a share of the arm width: under half, so a flat is left on the ends of the jaws
K_CORNER, _rn = curved_beam(ROUND, 1.0)       # the same for every size, because the radius follows the arm
LIFT = 0.5                                    # mm between the pad and the top arm with the screw wound right back
BALL = {6: (4, 16), 8: (5, 20), 10: (6, 25), 12: (8, 32), 16: (10, 40)}      # bar -> thread and diameter of the DIN 319 ball knob on its ends (form C, as listed by Ganter and Halder)


def bar_for(torque_nm, screw_d, factor=1.5 * ROOM):
    """the handle's bar: the thinnest stock size, no thinner than the screw, that keeps `factor` on yield when the whole hand torque bends it at the hub"""
    from .materials import MATERIALS
    need = (32 * factor * torque_nm * 1000.0 / (math.pi * MATERIALS["1018_cold_drawn"]["sy"])) ** (1 / 3)
    return next((b for b in sorted(BALL) if b >= max(screw_d, need) - 1e-9), max(BALL))


def trim(d, torque_nm=0.0):
    """sizes of what goes on the screw's two ends, from its diameter. The groove near the tip takes the end of a small set screw, which keeps the pad on and lets it turn."""
    gs = 3.0 if d < 10 else 4.0                                             # the set screw
    lip, w = 0.25 * d, gs + 0.4                                             # the groove goes no deeper than the thread's root (ISO 68-1: d - 1.2269 P), so the screw is not weakened
    bore = round(2 * (lip + w + 1.2)) / 2                                   # how far the screw goes into the pad
    floor = round(0.8 * d) / 2
    bar = bar_for(torque_nm, d)
    return {"gs": gs, "lip": lip, "neck": w, "neck_d": d - 1.2269 * next((p for _, x, p, _ in ISO_COARSE if x == d), 0.16 * d), "bore": bore, "floor": floor, "pad_h": bore + floor, "pad_d": 2.5 * d, "bar": bar, "bar_l": 12.0 * d, "ball": BALL[bar][1], "end": BALL[bar][0],
            "hub_d": max(2.4 * d, 2 * bar), "hub_in": 1.2 * d, "hub_h": 1.2 * d + 1.6 * bar + 2, "bar_z": 1.2 * d + 0.8 * bar}


def fittings(d, torque_nm=0.0):
    """{"pad", "hub", "bar"}: solids in their own frames. The pad's work face is z = 0 and its bore opens upwards; the hub sits with z = 0 at the lower face, its bar along X.
    Tapped holes are at their tap drill's size; the hub's runs through to the bar's hole, so the tap has somewhere to go."""
    from build123d import Axis, Cylinder, Pos, chamfer
    k = trim(d, torque_nm)

    def rod(r, h, z=0.0, c=0.0, bottom=True):
        s = Cylinder(r, h)
        if c:
            e = s.edges().filter_by(lambda q: q.geom_type.name == "CIRCLE").sort_by(Axis.Z)
            s = chamfer(e if bottom else e[-1:], c)
        return Pos(0, 0, z + h / 2) * s
    R, hp = k["pad_d"] / 2, k["pad_h"]
    grub = k["floor"] + k["lip"] + k["neck"] / 2
    foot = 0.45 * hp
    pad = rod(R, foot, c=0.05 * d) + rod(0.8 * d + 1, hp - foot, foot, 0.06 * d, bottom=False)
    pad = pad - Pos(0, 0, k["floor"] + k["bore"]) * Cylinder(d / 2 + 0.15, 2 * k["bore"]) - Pos(R / 2, 0, grub) * Cylinder(TAP_DRILL[int(k["gs"])] / 2, R).rotate(Axis.Y, 90)
    hub = rod(k["hub_d"] / 2, k["hub_h"], c=0.12 * d) - Cylinder(TAP_DRILL[int(d)] / 2, 2 * k["bar_z"]) - Pos(0, 0, k["bar_z"]) * Cylinder(k["bar"] / 2 + 0.1, 2 * k["hub_d"]).rotate(Axis.Y, 90)
    grip = 0.45 * k["ball"]                                                 # how far each end goes into its ball
    bar = Cylinder(k["bar"] / 2, k["bar_l"]) + Cylinder(k["end"] / 2, k["bar_l"] + 2 * grip)
    return {"pad": pad, "hub": hub, "bar": bar.rotate(Axis.Y, 90)}


def _frame_features(h_hole_depth="$a"):
    names = ["p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8"]
    pts = {"p1": [0, 0], "p2": [60, 0], "p3": [60, 12], "p4": [12, 12], "p5": [12, 92], "p6": [60, 92], "p7": [60, 104], "p8": [0, 104]}
    lines = {f"l{i + 1}{(i + 1) % 8 + 1}": [names[i], names[(i + 1) % 8]] for i in range(8)}
    L = list(lines)
    # every corner is placed from the design's own sizes. Lengths and right angles leave the solver's last 1e-9 mm in the corners, and the kernel then refuses to round them
    at = {"p1": (0, 0), "p2": ("$W", 0), "p3": ("$W", "$a"), "p4": ("$a", "$a"), "p5": ("$a", "$Y"), "p6": ("$W", "$Y"), "p7": ("$W", "$H"), "p8": (0, "$H")}
    cons = [{"type": "fix", "p": p, "x": x, "y": y} for p, (x, y) in at.items()]
    s1 = {"id": "s1", "type": "sketch", "plane": "XY", "points": pts, "lines": lines, "constraints": cons}
    s2 = {"id": "s2", "type": "sketch", "plane": "XZ", "offset": "-$H", "points": {"o": [0, 0], "c": [48, 6]},
          "circles": {"k": ["c", 3]},
          "constraints": [{"type": "fix", "p": "o", "x": 0, "y": 0}, {"type": "fix", "p": "c", "x": "$XS", "y": "$tz"}, {"type": "radius", "circle": "k", "r": "$rh"}]}
    return {"params": {}, "features": [s1, {"id": "frame", "type": "extrude", "sketch": "s1", "outer": L, "depth": "$t"}, {"id": "corners", "type": "fillet", "edges": "vertical", "r": "$r"}, s2,
                                        {"id": "tap", "type": "hole", "sketch": "s2", "circles": ["k"], "depth": h_hole_depth}]}, s1, L


def _handle_rows(req, d=None):
    """optional T handle: with `hand_force_n` (the force the user's hand puts at the bar's end, a requirement, no default) the bar's lever arm is Th / F_hand and it must not
    yield in bending at the screw under the hand-torque load. The bar is a plain rod in 1018 cold drawn, the size bar_for gives for a screw of `d` (left out: the screw's own diameter)."""
    if not req.get("hand_force_n"):
        return []
    from .materials import MATERIALS
    bar = f"{bar_for(float(req['hand_torque_nm']), d):g}" if d else "d"
    Fh = float(req["hand_force_n"])
    sy = MATERIALS["1018_cold_drawn"]["sy"]
    rows = []
    if req.get("max_handle_mm"):
        rows.append({"name": "handle bar length for the hand force", "expr": f"Th / {Fh}", "limit": float(req["max_handle_mm"]), "op": "<=", "unit": "mm",
                     "source": f"lever arm = hand torque / hand force ({Fh:g} N, a requirement of the user, no published default used) against the longest bar the user allows"})
    rows.append({"name": "handle bar bending at the screw", "expr": f"{sy} * pi * {bar} ** 3 / 32 / Th", "limit": 1.5, "op": ">=", "unit": "x",
             "source": "round bar, no thinner than the screw, bending moment = hand torque, section modulus pi d^3 / 32, 1018 cold drawn yield (materials.py); factor 1.5 chosen"})
    return rows


ROOMY = r"^section |inside corners|top arm|thread stripping|frame, 0 to"          # the rows the frame's own sizes move and that are strengths, not fits


def build_jobs(req, screw):
    """-> (design json, verify manifest, study json) for the requirements and the chosen screw"""
    th = {"D1": TAP_DRILL[int(screw["d"])]}       # the hole is drawn at the tap drill's size, the screw at its major diameter: the overlap is the thread engagement, not a plug number
    from .materials import MATERIALS
    ff, s1, L = _frame_features()
    mat = req.get("frame_material", "6061_T6")
    k = trim(screw["d"], float(req["hand_torque_nm"]))

    def round_bar(n, z, r, depth):
        """one length of the screw, from z up"""
        return [{"id": "s" + n, "type": "sketch", "plane": "XY", "offset": z, "points": {"o": [0, 0], "c": [0, 0]}, "circles": {"k": ["c", 3]},
                 "constraints": [{"type": "fix", "p": "o", "x": 0, "y": 0}, {"type": "fix", "p": "c", "x": 0, "y": 0}, {"type": "radius", "circle": "k", "r": r}]},
                {"id": n, "type": "extrude", "sketch": "s" + n, "circles": ["k"], "depth": depth}]
    sc = {"params": {}, "features": [*round_bar("tip", 0.0, "$rd", "$lip"), *round_bar("groove", "$lip", "$rg", "$wg"), *round_bar("rod", "$z_rod", "$rd", "$l_rod")]}
    a_lo, a_hi = req.get("a_mm", [1.5 * screw["d"], 45.0])
    t_lo, t_hi = req.get("t_mm", [2.0 * screw["d"], 40.0])
    d3, steel = root_d(screw["d"], screw["pitch"]), MATERIALS["8.8_steel"]
    lf = free_length(float(req["opening_mm"]), screw["d"], float(req["hand_torque_nm"]))
    bow = column_load(d3, lf, steel["sy"], steel["E"] * 1000.0)[1]
    hand_n = float(req["hand_torque_nm"]) * 1000.0 / (K_TORQUE * screw["d"])
    often = float(req.get("tighten_cycles", 20000))
    s_rep, su_rep, n_rep, p_rep, src_rep = frame_repeats(mat, often, 0.808 * math.sqrt(a_hi * t_hi))          # the equivalent diameter of a bent rectangle, Shigley eq. 6-25
    half = f"(F / (a * t) + {K_CORNER} * 6 * F * (T + a / 2) / (t * a ** 2)) / 2"          # from nothing to full: the swing and the mean are each half of the corner's stress
    design = {
        "name": req.get("name", "c_clamp"),
        "params": {"a": 0.5 * (a_lo + a_hi), "t": 0.5 * (t_lo + t_hi), "O": float(req["opening_mm"]), "T": float(req["throat_mm"]), "d": screw["d"],
                   "F": float(req["force_n"]), "Th": float(req["hand_torque_nm"]) * 1000.0, "Sh": half, "At": screw["At"], "Sp": SP_88, "Sy_screw": steel["sy"], "E_screw": steel["E"] * 1000.0, "d3": d3, "Lf": "O + bore + lift",
                   "Sy_frame": None, "XS": "a + T", "W": "2*a + T", "hp": k["pad_h"], "lift": LIFT, "G": "O + hp + lift", "Y": "a + G", "H": "G + 2*a", "r": f"{ROUND} * a", "tz": "t / 2", "rd": "d / 2", "D1": th["D1"], "rh": "D1 / 2",
                   "ring": "pi / 4 * (d ** 2 - D1 ** 2)", "lip": k["lip"], "wg": k["neck"], "rg": k["neck_d"] / 2, "floor": k["floor"], "bore": k["bore"], "L": "O + a + bore + lift + 25", "z_rod": "lip + wg", "l_rod": "L - lip - wg"},
        "parts": {"frame": {"features": ff, "material": mat}, "screw": {"features": sc, "material": "8.8_steel"}},
        "joints": [{"name": "screw_travel", "kind": "prismatic", "parent": "frame", "child": "screw", "origin": ["a + T", "a + O + floor", "t / 2", -90, 0, 0], "axis": [0, 0, 1],
                    "limits": [-(float(req["opening_mm"]) - 1.0), 0.0]}]}
    design["params"]["Sy_frame"] = MATERIALS[mat]["sy"]
    n_frame = float(req.get("n_frame", 2.0))
    req_open = float(req["opening_mm"])
    man = {
        "name": design["name"], "revision": "r1", "design": f"{design['name']}.design.json",
        "stages": {
            "clash": {"n": 9,
                  "fits": [{"shaft": "screw", "bore": "frame", "axis": 1, "nearest": True, "lo": -(screw["d"] - th["D1"]) / 2 - 0.03, "hi": -(screw["d"] - th["D1"]) / 2 + 0.03,
                            "why": f"tapped hole drawn at the ISO 2306 tap drill size {th['D1']:g} mm, screw at its {screw['d']} mm major diameter: the radial overlap is the depth of the thread, {(screw['d'] - th['D1']) / 2:.3f} mm"}],
                  "function": [
                      {"name": "workpiece of the full opening fits under the retracted screw", "kind": "ray_gap", "at": {"screw_travel": 0.0}, "part": "screw", "from": "min", "axis": "y", "to": "frame", "expect": [req_open + k["floor"] - 0.05, req_open + k["floor"] + 0.05]},
                      {"name": "screw closes to within 1 mm of the lower jaw", "kind": "ray_gap", "at": {"screw_travel": -(req_open - 1.0)}, "part": "screw", "from": "min", "axis": "y", "to": "frame", "expect": [k["floor"] + 0.95, k["floor"] + 1.05]}],
                  "allow": [{"a": "frame", "b": "screw", "max_mm3": "ring * a * 1.1", "why": "the screw is in its tapped hole: the allowed overlap is the thread engagement ring pi/4 (d^2 - D1^2) over the arm thickness a, plus 10 % for the tessellation"}]},
            "section": [
                {"name": "spine bending at rated force", "part": "frame", "axis": "y", "at": "H / 2", "load_n": "F", "arm_mm": "T + a / 2", "bend_about": "v", "material": mat, "required_n": n_frame},
                # the hand can pull harder than the rated force (the screw and its thread are already held to that): the frame must not bend for good when it does
                {"name": "spine at the force the full hand torque makes", "part": "frame", "axis": "y", "at": "H / 2", "load_n": "Th / (0.2 * d)", "arm_mm": "T + a / 2", "bend_about": "v", "material": mat, "required_n": 1.0}],
            "fatigue": [{"name": "clamp screw, 0 to rated force each time it is tightened", "material": "8.8_steel", "area_mm2": screw["At"], "se_corrected_mpa": 129.0, "required_n": 1.5, "criterion": "goodman",
                         "se_source": "ISO class 8.8 bolts M5 to M36, rolled threads, fully corrected endurance strength 129 MPa (Shigley Table 8-17; the 129 MPa for class 8.8 is the value used in Shigley's published solutions manual, read from a search snippet of the Oakland University copy; the textbook table itself was not opened); includes the thread stress concentration",
                         "loads": [{"name": "tighten and release", "max_n": float(req["force_n"]), "min_n": 0.0, "cycles": float(req.get("tighten_cycles", 20000))}]}],
            "formulas": [
                {"name": "inside corners hold the load", "expr": f"Sy_frame / (F / (a * t) + {K_CORNER} * 6 * F * (T + a / 2) / (t * a ** 2))", "limit": n_frame, "op": ">=", "unit": "x",
                 "source": f"the corner as a curved beam of depth a round its inside radius r = {ROUND:g} a: Winkler, rn = a / ln((r + a) / r), sigma = F / A + M (rn - r) / (A e r) = {K_CORNER:.3f} times the straight beam's bending stress (Shigley 10th ed. eq. 3-65, Table 3-4); bending arm to the middle of the spine, the metal outside that depth left out"},
                {"name": "inside corners hold a hard twist", "expr": f"Sy_frame / ((Th / (0.2 * d)) / (a * t) + {K_CORNER} * 6 * (Th / (0.2 * d)) * (T + a / 2) / (t * a ** 2))", "limit": 1.0, "op": ">=", "unit": "x", "source": "the same curved beam at F = T / (0.2 d): no spot in the frame may bend for good"},
                {"name": "frame, 0 to rated force each time it is tightened", "limit": n_rep, "op": ">=", "unit": "x",
                 "expr": f"{s_rep:.4g} * (1 - (Sh / {su_rep:g}) ** 2) / Sh" if p_rep == 2 else f"1 / (Sh / {s_rep:.4g} + Sh / {su_rep:g})",
                 "source": f"Sh is half the inside corner's own stress, (F / (a t) + {K_CORNER:.3f} x 6 F (T + a / 2) / (t a^2)) / 2: it swings by that much about a steady part as large, {often:g} times; {src_rep}. Cut edges smoothed; not counted: the overload a hand can make, nicks and corrosion"},
                {"name": "top arm bending at rated force", "expr": "Sy_frame * t * a ** 2 / (6 * F * (T - 1))", "limit": n_frame, "op": ">=", "unit": "x",
                 "source": "cantilever from the spine, one arm of width a and thickness t bent in the plane of the C: sigma = M c / I = 6 F (T - 1) / (t a^2) at 1 mm from the spine (the hole's own width left out: it sits at the load, where the moment is zero)"},
                {"name": "top arm at the force the full hand torque makes", "expr": "Sy_frame * t * a ** 2 / (6 * (Th / (0.2 * d)) * (T - 1))", "limit": 1.0, "op": ">=", "unit": "x", "source": "the same cantilever at F = T / (0.2 d): the frame must not bend for good"},
                {"name": "hand torque makes the force wanted", "expr": "Th / (0.2 * d)", "limit": "F", "op": ">=", "as": "Fh", "unit": "N", "source": "Shigley 10th ed. eq. 8-27, T = K F d, K = 0.2"},
                {"name": "screw holds the pull and the twist of the full hand torque", "expr": "Sy_screw / sqrt((4 * Fh / (pi * d3 ** 2)) ** 2 + 3 * (16 * Th / (pi * d3 ** 3)) ** 2)", "limit": N_TWIST, "op": ">=", "unit": "x",
                 "source": f"von Mises at the thread's root d3 = d - 1.2269 P = {d3:.3f} mm: pull 4 F / (pi d3^2) and twist 16 T / (pi d3^3) as in Shigley 11th ed. problem 8-7 (a C-clamp), class 8.8 yield {steel['sy']:g} MPa (ISO 898-1); all of the torque with all of the force, which no one place in the screw carries; factor {N_TWIST:g} chosen"},
                {"name": "screw does not bow at the hand-torque force", "expr": "pi ** 3 * E_screw * d3 ** 4 / (64 * Lf ** 2) / Fh" if bow == "Euler" else "pi * d3 ** 2 / 4 * (Sy_screw - (2 * Sy_screw * Lf / (pi * d3)) ** 2 / E_screw) / Fh", "limit": N_BOW, "op": ">=", "unit": "x",
                 "source": f"{bow} column, length {lf:g} mm from the top arm to the floor of the pad with the jaws closed, root diameter {d3:.3f} mm, both ends held from moving sideways and free to turn (C = 1; Shigley takes 1.2 for a C-clamp's screw, 11th ed. problem 8-7, Table 4-2), the thread holds the top end and the pad's grip the lower one; were the pad free to slide sideways (C = 1/4) it would be {column_load(d3, lf, steel['sy'], steel['E'] * 1000.0, 0.25)[0] / hand_n:.3g} times the hand's force; factor {N_BOW:g} chosen, AISC 360 ch. E comes to 1.67 / 0.877 = 1.90"},
                {"name": "thread stripping in the frame at the hand-torque force", "expr": "0.577 * Sy_frame * 0.5 * pi * d * a / Fh", "limit": 1.5, "op": ">=", "unit": "x",
                 "source": "shear area about 0.5 pi d L_e over the arm thickness; shear yield 0.577 Sy (distortion energy; Shigley ch. 5)"},
                {"name": "wall beside the screw hole", "expr": "(t - d) / 2", "limit": "0.5 * d", "op": ">=", "unit": "mm", "source": "stated design rule of thumb (boss wall at least half the screw diameter), not a standard"},
                {"name": "arm wide enough to cut from plate", "expr": "a", "limit": "t", "op": ">=", "unit": "mm", "source": "waterjet and laser rule used by the sketch verb: no web narrower than the plate thickness"},
                *_handle_rows(req, screw["d"]),
                {"name": "screw reaches the full opening", "expr": "L - a - bore - lift", "limit": "O", "op": ">=", "unit": "mm", "source": "geometry: rod length less the arm it passes through and the end inside the pad"},
                {"name": "full opening with the pad on", "expr": "G - hp - lift", "limit": "O", "op": ">=", "unit": "mm", "source": "geometry: the gap between the jaws less the pad's height and the 0.5 mm it stands off the top arm"}]},
        "requirements": []}
    ts = [t for t in PLATE if t_lo - 1e-9 <= t <= t_hi + 1e-9]          # a range with no stock size in it (one held thickness, say) is taken as it is
    half = [0.5 * i for i in range(math.ceil(2 * a_lo - 1e-9), math.floor(2 * a_hi + 1e-9) + 1)]
    study = {"manifest": man["name"] + ".verify.json", "free": {"a": [a_lo, a_hi], "t": [t_lo, t_hi]}, "grid": {"a": half if a_hi > a_lo and half else [a_hi], "t": ts or [t_hi]}, "room": {"factor": ROOM, "rows": ROOMY}, "mass_of": ["frame"], "clash_n": 5, "name": design["name"]}
    return design, man, study, s1, L


def _cut_sketch(n, t):
    """the frame's outline for the cutting machine: the same eight sides with an arc at every corner, as true arcs (features.py rounds the solid, a cut file needs the curve itself)"""
    a, r, W, H, XS = (float(n[k]) for k in ("a", "r", "W", "H", "XS"))
    G = float(n["G"])
    P = [(0, 0), (W, 0), (W, a), (a, a), (a, a + G), (W, a + G), (W, H), (0, H)]
    pts, lines, arcs, cons, chain = {}, {}, {}, [], []
    for i, (x, y) in enumerate(P):
        (px, py), (qx, qy) = P[i - 1], P[(i + 1) % 8]
        u, v = (((px - x), (py - y)), ((qx - x), (qy - y)))
        u, v = ([c / math.hypot(*w) for c in w] for w in (u, v))
        for nm, xy in ((f"e{i}", (x + r * u[0], y + r * u[1])), (f"b{i}", (x + r * v[0], y + r * v[1])), (f"c{i}", (x + r * (u[0] + v[0]), y + r * (u[1] + v[1])))):
            pts[nm] = list(xy)
            if nm[0] != "c":                                                # an arc's centre follows from its two ends and its radius
                cons.append({"type": "fix", "p": nm, "x": xy[0], "y": xy[1]})
        left = u[0] * v[1] - u[1] * v[0] < 0                                 # a convex corner turns left
        arcs[f"k{i}"] = [f"c{i}", f"e{i}", f"b{i}"] if left else [f"c{i}", f"b{i}", f"e{i}"]
    for i in range(8):
        lines[f"s{i}"] = [f"b{i}", f"e{(i + 1) % 8}"]
        cons.append({"type": "radius", "circle": f"k{i}", "r": r})
        chain += [f"k{i}", f"s{i}"]
    return {"points": pts, "lines": lines, "arcs": arcs, "constraints": cons, "profile": {"outer": chain, "thickness_mm": t}}


def _round_up(x, step=0.5):
    return math.ceil(x / step - 1e-9) * step


def clamp(job, out, log, **opts):
    from . import design as DS, optimize as OP, verify as VF, verbs as VB
    from .materials import MATERIALS
    os.makedirs(out, exist_ok=True)
    req = {k: v for k, v in job.items() if not k.startswith("_")}
    for k in ("opening_mm", "throat_mm", "force_n", "hand_torque_nm"):
        if k not in req:
            raise BadJob(f"clamp: requirements need {k!r}")
    GC.check_requirements("clamp", req, positive=("opening_mm", "throat_mm", "force_n", "hand_torque_nm", "hand_force_n", "max_handle_mm", "tighten_cycles"), factors=("n_frame",), known=("frame_material", "seed", "max_evaluations",), ranges=("a_mm", "t_mm"))
    screw = screw_for(req)
    log("screw", **screw)
    design, man, study, s1, L = build_jobs(req, screw)
    dp, mp = (os.path.join(out, man["design"]), os.path.join(out, study["manifest"]))
    json.dump(design, open(dp, "w"), indent=1)
    json.dump(man, open(mp, "w"), indent=1)
    sr = OP.free_search({**study, "_dir": out}, os.path.join(out, "search"), log)
    opt = sr["metrics"]["optimum"]
    if not sr["checks"]["feasible_optimum"]["pass"]:          # it used to go on and return a frame that fails its own record
        low = [r["name"] for r in json.load(open(sr["outputs"]["json"]))["rows"] if r["margin"] < r["required"] or not r["ok"]]
        raise BadJob(f"clamp: no frame with arm a {study['free']['a']} mm and thickness t {study['free']['t']} mm passes; at the nearest point these fail: {'; '.join(low[:4]) or 'see search/optimize_free.md'}. "
                     "Widen a_mm or t_mm, or lower the force or the throat")
    a, t = float(opt["a"]), float(opt["t"])
    man["params"] = {"a": a, "t": t}          # the chosen values go in the manifest, so the record is of the part that would be cut
    json.dump(man, open(mp, "w"), indent=1)
    ver = VF.verify({**man, "_dir": out}, os.path.join(out, "verify"), log)
    mech, built = DS.build_design(design, man["params"])
    names = mech._design_names
    files, sheets = {}, {}
    d, r, G, O = screw["d"], names["r"], names["G"], names["O"]
    k = trim(d, float(req["hand_torque_nm"]))
    d1 = names["D1"]          # the frame's hole is drawn at the tap drill's size, not the screw's major diameter: asking for d left the position callout off the sheet
    G_frame = {"datums": {"A": "-z", "B": "-x"},
               "holes": [{"d_min": d1 - 0.01, "d_max": d1 + 0.01, "size_tol": [0.0, 0.2], "position": 0.3, "datums": ["A", "B"]}],
               "faces": [{"face": "-z", "flatness": 0.1}, {"face": "+z", "parallelism": 0.2, "datum": "A"}]}
    fit, mat, pitch = fittings(d, float(req["hand_torque_nm"])), design["parts"]["frame"]["material"], screw["pitch"]
    T, W, H, Ls = names["T"], names["W"], names["H"], names["L"]
    S = DL.size
    pin, fits = DL.spring_pin(max(1.5, round(d / 3 * 2) / 2), k["hub_d"])
    inch = _inch()          # two units side by side leave no room for the longer words
    made = [("frame", built["frame"]["solid"], "Clamp frame", mat, G_frame, f"Break sharp edges 0.5 mm. Drill the hole {d1:g} and tap it M{d:g} x {pitch:g} through. Saw, laser or waterjet the outline from the cutting file.", {"thickness": t, "tapped": f"M{d:g}", "finish": "profile", "fine": "the inside of the lower jaw, where the work sits, and the two inside corners, where cracks start"},
             [{**S("Jaw gap", G, (W, a, t), (W, a + G, t), "right"), "text": f"{G:g} ({O:g} open{'' if inch else ' with the pad on'})"}, {**S("Throat", T, (a, a, t), (a + T, a, t), "bottom"), "text": f"({T:g} throat)"},
              {**S("Hole from the back", names["XS"], (0, H, t / 2), (names["XS"], H, t / 2), "top"), "basic": True}, {**S("Hole from face A", t / 2, (names["XS"], H, 0), (names["XS"], H, t / 2), "left"), "basic": True}, S("Arm", a, (0, H, t), (a, H, t), "top"), S("Width", W, (0, 0, t), (W, 0, t), "bottom"), S("Height", H, (0, 0, t), (0, H, t), "left"),
              S("Plate", t, (0, 0, 0), (0, 0, t), "right"), S("Inside corner radius", r, (a + r, a + r, t), (a, a + r, t), "radius")]),
            ("screw", built["screw"]["solid"], "Clamp screw", "8.8_steel", None, f"Thread M{d:g} x {pitch:g}, 6g, over the full length, cut from threaded rod. Turn the groove at the tip.", {"bought": True},
             [S("Length", Ls, (0, 0, 0), (0, 0, Ls), "left"), S("Thread", d, (-d / 2, 0, Ls), (d / 2, 0, Ls), "diameter"), S("Groove from the tip", k["lip"], (0, 0, 0), (0, 0, k["lip"]), "right"), S("Groove width", k["neck"], (0, 0, k["lip"]), (0, 0, k["lip"] + k["neck"]), "right"),
              S("Groove", k["neck_d"], (-k["neck_d"] / 2, 0, k["lip"]), (k["neck_d"] / 2, 0, k["lip"]), "diameter")]),
            ("pad", fit["pad"], "Swivel pad", "1018_cold_drawn", None, f"Drill the side hole {TAP_DRILL[int(k['gs'])]:g} and tap it M{k['gs']:g}. Break sharp edges.", {"tapped": f"M{k['gs']:g}"},
             [S("Outside", k["pad_d"], (-k["pad_d"] / 2, 0, 0), (k["pad_d"] / 2, 0, 0), "diameter"), S("Height", k["pad_h"], (0, 0, 0), (0, 0, k["pad_h"]), "left"), S("Bore", d + 0.3, (-d / 2 - 0.15, 0, k["pad_h"]), (d / 2 + 0.15, 0, k["pad_h"]), "diameter"),
              S("Bore depth", k["bore"], (0, 0, k["floor"]), (0, 0, k["pad_h"]), "right")]),
            ("handle_hub", fit["hub"], "Handle hub", "1018_cold_drawn", None, f"Drill the end hole {TAP_DRILL[int(d)]:g} through to the bar hole and tap it M{d:g} x {pitch:g}, {k['hub_in']:g} deep. Break sharp edges. The pin hole is drilled with the screw in place.", {"tapped": f"M{d:g}"},
             [S("Outside", k["hub_d"], (-k["hub_d"] / 2, 0, 0), (k["hub_d"] / 2, 0, 0), "diameter"), S("Length", k["hub_h"], (0, 0, 0), (0, 0, k["hub_h"]), "left"), S("To the bar hole", k["bar_z"], (0, 0, 0), (0, 0, k["bar_z"]), "right"), S("Bar hole", k["bar"] + 0.2, (0, -k["bar"] / 2 - 0.1, k["bar_z"]), (0, k["bar"] / 2 + 0.1, k["bar_z"]), "diameter")]),
            ("handle_bar", fit["bar"], "Handle bar", "1018_cold_drawn", None, f"Thread both ends M{k['end']:g} for the ball knobs.", {},
             [S("Between the balls", k["bar_l"], (-k["bar_l"] / 2, 0, 0), (k["bar_l"] / 2, 0, 0), "top"), S("Bar", k["bar"], (0, -k["bar"] / 2, 0), (0, k["bar"] / 2, 0), "diameter")])]
    for pn, solid, title, m, gdt, note, more, dims in made:
        f, sheets[pn] = DL.part(out, pn, solid, title, dims, info=note, gdt=gdt, log=log, material=m, **more)
        files.update(f)
    sk = _cut_sketch(names, t)
    os.makedirs(os.path.join(out, "cut"), exist_ok=True)
    skr = VB.sketch(sk, os.path.join(out, "cut"), log)
    files.update({f"cut_{k_}": v for k_, v in skr["outputs"].items() if k_.startswith("profile")})
    files["frame_holes_dxf"] = os.path.join(out, "frame.holes.dxf")
    DL.hole_marks(files["cut_profile_dxf"], built["frame"]["solid"], files["frame_holes_dxf"])
    files.update(DL.lists(out, [
        DL.item(f"Threaded rod M{d:g}, class 8.8", 1, f"M{d:g} x {pitch:g}, {Ls:g} mm long", "For the screw. Plain rod is often class 4.8, which is not strong enough here."),
        DL.item(f"Set screw M{k['gs']:g}", 1, f"ISO 4026, M{k['gs']:g} x {max(3, round(k['pad_d'] / 2 - d / 2)):g}, flat point", "Sits in the pad and runs in the screw's groove."),
        DL.item("Ball knob", 2, f"DIN 319, {k['ball']:g} mm, M{k['end']:g} thread", "One on each end of the handle bar."),
        DL.item("Slotted spring pin", 1, f"ISO 8752, {max(1.5, round(d / 3 * 2) / 2):g} x {pin} mm", f"Locks the hub to the screw. {fits}")],
        [f"Cut the frame from {t:g} mm plate with the cutting outline, then drill {d1:g} mm through the top arm and tap it M{d:g} x {pitch:g}.",
         "Break the frame's sharp edges by 0.5 mm, and file the cut edge smooth inside the two inner corners: cracks start at scratches there.", "Turn the groove near the screw's tip.", "Fit the pad: tighten its set screw into the groove, then back it off a little so the pad turns.",
         "Screw the hub on, drill through both and drive the spring pin in. The pin, the hub and the pad are not checked.", *([] if t in PLATE else [f"{t:g} mm is not a thickness plate is usually sold in: have thicker plate milled down to it, or let the size go."]), f"Work with a sharp corner stops short of the spine: the inside corners are rounded to {r:g} mm."]))
    rows = ver["metrics"] if isinstance(ver.get("metrics"), dict) else {}
    ok = bool(ver["checks"]["no_requirement_failed"]["pass"] and ver["checks"]["sealed_and_accepted"]["pass"] and skr["checks"]["sketch"]["pass"])
    summary = {"requirements": req, "screw": screw, "search": sr["metrics"], "rounded": {"a": a, "t": t}, "stock_plate": t in PLATE, "room": sr["metrics"]["room"], "corner_radius_mm": r, "jaw_gap_mm": G, "pad_height_mm": k["pad_h"], "trim": k, "frame_mass_kg": round(built["frame"]["solid"].volume * 1e-9 * MATERIALS[mat]["rho"], 4),
               "verified": ok, "drawings": {k: ({"holes": len(v.get("holes", []))} if "error" not in v else v) for k, v in sheets.items()}, "files": files, "verify_outputs": ver["outputs"]}
    json.dump(summary, open(os.path.join(out, "clamp.json"), "w"), indent=1, default=float)
    return {"outputs": {"summary": os.path.join(out, "clamp.json"), **files, **{f"verify_{k}": v for k, v in ver["outputs"].items()}},
            "checks": {"clamp_verified": {"pass": ok}, "search_feasible": sr["checks"]["feasible_optimum"], "cut_sketch_fully_constrained": skr["checks"]["sketch"],
                       "drawings_written": {"pass": not any("error" in v for v in sheets.values()), "errors": {k: v["error"] for k, v in sheets.items() if "error" in v}}},
            "metrics": {"screw": screw["name"], "a_mm": a, "t_mm": t, "mass_kg": summary["frame_mass_kg"], "evaluations": sr["metrics"]["evaluations"]}}
