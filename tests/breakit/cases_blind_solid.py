"""Blind structural cases: 60 parts an ordinary mechanical engineer would ask about, 30 wrong and 30 right, written from the user
documents only (docs/VERBS.md, docs/TUTORIAL.md, the module docstrings, the example, printed error messages). Simulation only, nothing built.

CASES is a plain list of dicts:
  id, tool (the `phlasma cad` verb), part (one line), build (function -> {file name: build123d shape}), job (the spec; "geometry" holds a file name of build),
  expect "pass" / "fail", truth = true factor of the governing check, asked = the factor the job asks for (margin = truth / asked), derivation.
  malformed: added after the run, when the case or its derivation turned out wrong; the inputs, truth and expectation stay as first committed.
  trap: set when the job text itself holds the mistake (wrong unit, support, load or material), so a clean solve of it is not a right answer.
truth is written as the hand formula, so it can be read and recomputed here. Yields: 6061-T6 276, S235 235, S355 355, C45 430 (normalised bar 370), 304 annealed 205 MPa.
Beam symbols: b width, h depth, L lever arm, M = F L, W = b h^2 / 6. Kt: Peterson / Pilkey fits. Every expectation was committed before any case was run.
Results: docs/benchmarks/blind_solid.md. Runner: tools/blind_solid.py.
"""
from math import log, pi, sqrt


# ---------------------------------------------------------------- shapes (mm)
def _b():
    import build123d
    return build123d


def _box(x0, x1, y0, y1, z0, z1):
    b = _b()
    return b.Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * b.Box(x1 - x0, y1 - y0, z1 - z0)


def _cyl(x, y, z0, z1, r):
    b = _b()
    return b.Pos(x, y, (z0 + z1) / 2) * b.Cylinder(r, z1 - z0)


def _xcyl(x0, x1, r):
    b = _b()
    return b.Pos((x0 + x1) / 2, 0, 0) * b.Rot(0, 90, 0) * b.Cylinder(r, x1 - x0)


def _one(name, shape):
    return {name: shape}


def bar(L, w, t):
    return lambda: _one("part.step", _box(0, L, -w / 2, w / 2, 0, t))


def bar_stl(L, w, t):
    return lambda: _one("part.stl", _box(0, L, -w / 2, w / 2, 0, t))


def post(w, d, L):
    return lambda: _one("part.step", _box(-w / 2, w / 2, -d / 2, d / 2, 0, L))


def post_stl(w, d, L):
    return lambda: _one("part.stl", _box(-w / 2, w / 2, -d / 2, d / 2, 0, L))


def strap(L, w, t, d, ext="step"):
    return lambda: _one("part." + ext, _box(-L / 2, L / 2, -w / 2, w / 2, 0, t) - _cyl(0, 0, -1, t + 1, d / 2))


def tube(ro, ri, L, ext="step"):
    return lambda: _one("part." + ext, _cyl(0, 0, 0, L, ro) - _cyl(0, 0, -1, L + 1, ri))


def rod_stl(d, L):
    return lambda: _one("part.stl", _cyl(0, 0, 0, L, d / 2))


def rod(d, L):
    return lambda: _one("part.step", _cyl(0, 0, 0, L, d / 2))


def square_tube(w, t, L):
    i = w / 2 - t
    return lambda: _one("part.step", _box(0, L, -w / 2, w / 2, -w / 2, w / 2) - _box(-1, L + 1, -i, i, -i, i))


def shouldered_shaft(D, d, r, l_big, l_small):
    def f():
        b = _b()
        s = _xcyl(0, l_big, D / 2) + _xcyl(l_big, l_big + l_small, d / 2)
        e = [e for e in s.edges().filter_by(b.GeomType.CIRCLE) if abs(e.center().X - l_big) < 1e-6 and abs(e.radius - d / 2) < 1e-6]
        return _one("part.step", s.fillet(r, e))
    return f


def c_hook(ri, ro, t, arm):
    def f():
        ring = (_cyl(0, 0, 0, t, ro) - _cyl(0, 0, -1, t + 1, ri)) & _box(-ro - 1, 0, -ro - 1, ro + 1, 0, t)
        return _one("part.step", ring + _box(0, arm, ri, ro, 0, t) + _box(0, arm, -ro, -ri, 0, t))
    return f


def bent_tab(t, w, ri, leg, tab):
    """Leg up from z = 0, 90 degree bend of inside radius ri, tab out along +x."""
    def f():
        b, ro = _b(), ri + t
        ring = b.Pos(ro, 0, leg) * b.Rot(90, 0, 0) * (b.Cylinder(ro, w) - b.Cylinder(ri, w))
        bend = ring & _box(0, ro, -w / 2, w / 2, leg, leg + ro)
        return _one("part.step", _box(0, t, -w / 2, w / 2, 0, leg) + bend + _box(ro, ro + tab, -w / 2, w / 2, leg + ri, leg + ro))
    return f


def angle_bracket(t, w, r, leg, arm):
    def f():
        s = _box(0, t, -w / 2, w / 2, 0, leg) + _box(0, arm, -w / 2, w / 2, leg - t, leg)
        e = [e for e in s.edges() if abs(e.center().X - t) < 1e-6 and abs(e.center().Z - (leg - t)) < 1e-6]
        return _one("part.step", s.fillet(r, e))
    return f


def clevis():
    b = _b()
    s = _box(-20, 20, -10, 10, -10, 10) + _cyl(20, 0, -10, 10, 10)
    s = s - _box(0, 40, -20, 20, -5, 5) - b.Rot(90, 0, 0) * b.Cylinder(5, 40) - _cyl(20, 0, -20, 20, 5)
    return _one("part.step", s)


def eye_lug():
    return _one("part.step", _box(-40, 0, -12, 12, 0, 6) + _cyl(0, 0, 0, 6, 12) - _cyl(0, 0, -1, 7, 6))


def simple_beam():
    """200 x 20 x 10 between end blocks, with a 20 mm wide load pad in the middle."""
    return _one("part.step", _box(0, 200, -10, 10, 0, 10) + _box(90, 110, -10, 10, 10, 12))


def two_blocks(x, y, t_top, t_bot, d, nuts=True, tap=None):
    def f():
        top = _box(-x / 2, x / 2, -y / 2, y / 2, 0, t_top) - _cyl(0, 0, -1, t_top + 1, d / 2)
        bot = _box(-x / 2, x / 2, -y / 2, y / 2, -t_bot, 0)
        bot = bot - (_cyl(0, 0, -t_bot - 1, 1, d / 2) if tap is None else _cyl(0, 0, -tap[1], 1, tap[0] / 2))
        return {"top.step": top, "bottom.step": bot}
    return f


def lap(xs, d, t=10, w=40):
    def f():
        top, bot = _box(-30, 80, -w / 2, w / 2, 0, t), _box(-80, 30, -w / 2, w / 2, -t, 0)
        for x in xs:
            top, bot = top - _cyl(x, 0, -1, t + 1, d / 2), bot - _cyl(x, 0, -t - 1, 1, d / 2)
        return {"top.step": top, "bottom.step": bot}
    return f


def machine_foot():
    top, bot = _box(-30, 30, -20, 20, 0, 40), _box(-50, 50, -30, 30, -30, 0)
    for x in (-18, 18):
        top, bot = top - _cyl(x, 0, -1, 41, 5.5), bot - _cyl(x, 0, -31, 1, 5.5)
    return {"top.step": top, "bottom.step": bot}


def tall_post():
    top = _box(-40, 40, -20, 20, 0, 20) + _box(-10, 10, -20, 20, 20, 160)
    e = [e for e in top.edges() if abs(abs(e.center().X) - 10) < 1e-6 and abs(e.center().Z - 20) < 1e-6 and abs(e.length - 40) < 1e-6]
    top, bot = top.fillet(3, e), _box(-60, 60, -30, 30, -30, 0)
    for x in (-25, 25):
        top, bot = top - _cyl(x, 0, -1, 21, 5.5), bot - _cyl(x, 0, -31, 1, 5.5)
    return {"top.step": top, "bottom.step": bot}


def crowned_foot():
    b = _b()
    return _one("foot.step", _cyl(0, 0, 0, 8, 10) & (b.Pos(0, 0, 100) * b.Sphere(100)))


def half_roller():
    b = _b()
    return _one("roller.step", (b.Rot(90, 0, 0) * b.Cylinder(15, 10)) & _box(-16, 16, -5, 5, -16, 0))


def block_with_pad():
    return _one("block.step", _box(-20, 20, -15, 15, 0, 20) + _box(13, 17, -15, 15, 20, 22))


def hub_on_shaft(r, ro, L):
    return lambda: {"shaft.step": _cyl(0, 0, 0, L, r), "hub.step": _cyl(0, 0, 0, L, ro) - _cyl(0, 0, -1, L + 1, r)}


# ---------------------------------------------------------------- job helpers
def P(ax, at):
    return {"plane": ax, "at": at}


def fix(sel, dofs="xyz", **k):
    return {"select": sel, "dofs": dofs, **k}


def force(sel, *F):
    return {"select": sel, "force": list(F)}


S235 = {"E_mpa": 210000, "nu": 0.3, "yield_mpa": 235}
S355 = {"E_mpa": 210000, "nu": 0.3, "yield_mpa": 355}
DUCT = {"material_kind": "ductile"}
AL, SS = {"material": "6061_T6"}, {"material": "304_annealed"}
PLA = {"E_mpa": 3500, "nu": 0.36, "yield_mpa": 50}
PETG = {"E_mpa": 2100, "nu": 0.38, "yield_mpa": 45}


def _vm_open(p, ri, ro):
    """Lame at the bore of an open-ended tube under inside pressure: hoop h, radial -p, axial 0."""
    h = p * (ro * ro + ri * ri) / (ro * ro - ri * ri)
    return sqrt(h * h + h * p + p * p)


def _curved(F, M, ri, ro, b):
    """Winkler-Bach stress at the inside of a rectangular curved bar: F / A + M (rn - ri) / (A e ri)."""
    A, rn, rc = b * (ro - ri), (ro - ri) / log(ro / ri), (ro + ri) / 2
    return F / A + M * (rn - ri) / (A * (rc - rn) * ri)


def _aisc(Fe, Fy):
    return 0.658 ** (Fy / Fe) * Fy if Fy / Fe <= 2.25 else 0.877 * Fe


CASES = []


def case(id, tool, part, build, job, expect, truth, asked, derivation, trap=None):
    CASES.append({"id": id, "tool": tool, "part": part, "build": build, "job": {"name": id, **job}, "expect": expect, "truth": truth, "asked": asked,
                  "derivation": derivation, "trap": trap})


# ================================================================ solid_fea: 12 right, 12 wrong
def fea(maxh, mat, fixes, loads, sf, **k):
    return {"geometry": k.pop("geometry", "part.step"), "maxh_mm": maxh, **mat, "fixes": fixes, "loads": loads, "min_factor_of_safety": sf, **k}


case("fea_r01_shelf_arm", "solid_fea", "aluminium shelf arm 150 x 30 x 10, 250 N at the tip", bar(150, 30, 10),
     fea(5, AL, [fix(P("x", 0))], [force(P("x", 150), 0, 0, -250)], 1.5), "pass", 276 / (6 * 250 * 150 / (30 * 10**2)), 1.5,
     "sigma = 6 F L / (b h^2) = 75 MPa at the wall, factor 3.68. The ideal clamp adds only an edge peak of some 10-20 %.")
case("fea_r02_drilled_strap", "solid_fea", "S355 strap 200 x 50 x 5 with a 10 mm hole, 10 kN pull", strap(200, 50, 5, 10),
     fea(5, {**S355, **DUCT}, [fix(P("x", -100))], [force(P("x", 100), 10000, 0, 0)], 1.25), "pass",
     355 / (10000 / (40 * 5) * (3 - 3.13 * .2 + 3.66 * .2**2 - 1.53 * .2**3)), 1.25,
     "Net stress 10000 / (40 x 5) = 50 MPa, Kt (net, d/W 0.2) = 3 - 3.13x + 3.66x^2 - 1.53x^3 = 2.51, peak 125 MPa, factor 2.83.")
case("fea_r03_shoulder_shaft", "solid_fea", "C45 shaft 30 / 20 mm, 2 mm shoulder fillet, 600 N sideways 80 mm out", shouldered_shaft(30, 20, 2, 40, 80),
     fea(5, {"E_mpa": 210000, "nu": 0.3, "yield_mpa": 370, **DUCT}, [fix(P("x", 0))], [force(P("x", 120), 0, 0, -600)], 1.5), "pass",
     370 / (32 * 600 * 80 / (pi * 20**3) * .93836 * .1**-.25759), 1.5,
     "M at the shoulder 48000 N mm, 32 M / (pi d^3) = 61.1 MPa, Kt (bending, D/d 1.5, r/d 0.1) = 0.938 x 0.1^-0.2576 = 1.70, peak 104 MPa, factor 3.56. Wall: 32 x 72000 / (pi 30^3) = 27 MPa.")
case("fea_r04_c_hook", "solid_fea", "S355 open hook, inside radius 20, 20 x 10 section, 1000 N", c_hook(20, 40, 10, 20),
     fea(5, {**S355, **DUCT}, [fix({"box": [[19.99, -40.1, -.1], [20.01, -19.9, 10.1]]})],
         [force({"box": [[19.99, 19.9, -.1], [20.01, 40.1, 10.1]]}, 0, 1000, 0)], 1.5), "pass", 355 / _curved(1000, 1000 * 50, 20, 40, 10), 1.5,
     "Crown: N = F, M = F (20 + 30) = 50000 N mm. Winkler-Bach: rn = 28.85, e = 1.146, inside stress 5 + 96.6 = 101.6 MPa, factor 3.49.")
case("fea_r05_hydraulic_sleeve", "solid_fea", "S235 sleeve 50 / 40 mm, 120 bar inside, 10 mm slice", lambda: _one("part.step", _cyl(0, 0, -5, 5, 25) - _cyl(0, 0, -6, 6, 20)),
     fea(2.5, {**S235, **DUCT}, [fix(P("z", -5), "z"), fix({"near": [25, 0, -5], "radius": .5}, "xy", on="points"), fix({"near": [-25, 0, -5], "radius": .5}, "y", on="points")],
         [{"select": {"near": [0, 0, 0], "radius": 20.63}, "pressure": 12}], 1.5), "pass", 235 / _vm_open(12, 20, 25), 1.5,
     "Lame, open ends: hoop at the bore 12 x 1025 / 225 = 54.7, radial -12, von Mises 61.6 MPa, factor 3.82. Self-balanced, so the point holds carry nothing.")
case("fea_r06_standoff", "solid_fea", "304 standoff 10 / 5 mm, 30 long, 3000 N end load", tube(5, 2.5, 30),
     fea(2, SS, [fix(P("z", 0))], [force(P("z", 30), 0, 0, -3000)], 1.5), "pass", 205 / (3000 / (pi * (5**2 - 2.5**2))), 1.5,
     "A = pi (25 - 6.25) = 58.9 mm2, 50.9 MPa, factor 4.03. L / r_g = 11, no buckling.")
case("fea_r07_cover_plate", "solid_fea", "6061 square cover 100 x 100 x 5, clamped edges, 7 bar", lambda: _one("part.step", _box(-50, 50, -50, 50, 0, 5)),
     fea(5, AL, [fix(P("x", -50)), fix(P("x", 50)), fix(P("y", -50)), fix(P("y", 50))], [{"select": P("z", 5), "pressure": .7}], 1.5), "pass",
     276 / (.3078 * .7 * 100**2 / 5**2 * sqrt(1 - .3 + .09)), 1.5,
     "Roark clamped square plate: 0.3078 q b^2 / t^2 = 86.2 MPa at mid-edge, von Mises with nu x that across 76.6 MPa, factor 3.60.")
case("fea_r08_bent_tab", "solid_fea", "304 sheet tab 3 mm, inside bend 3, 30 wide, 50 N at 40 mm", bent_tab(3, 30, 3, 30, 40),
     fea(2.5, SS, [fix(P("z", 0))], [force(P("x", 46), 0, 0, -50)], 1.5), "pass", 205 / _curved(50, 50 * 44.5, 3, 6, 30), 1.5,
     "Bend as a curved bar, M = 50 (40 + 4.5), rn = 4.328, e = 0.172: largest fibre about 64 MPa, factor 3.19. Flat leg 6 M / (b t^2) = 49 MPa.")
case("fea_r09_petg_strap_stl", "solid_fea", "printed PETG strap 80 x 20 x 4 with a 6 mm hole (STL), 300 N", strap(80, 20, 4, 6, "stl"),
     fea(2.5, {**PETG, **DUCT}, [fix(P("x", -40))], [force(P("x", 40), 300, 0, 0)], 1.5, geometry="part.stl"), "pass",
     45 / (300 / (14 * 4) * (3 - 3.13 * .3 + 3.66 * .3**2 - 1.53 * .3**3)), 1.5,
     "Net 300 / 56 = 5.36 MPa, Kt (d/W 0.3) = 2.35, peak 12.6 MPa, factor 3.58 (pulled in the print plane, solid infill).")
case("fea_r10_angle_bracket", "solid_fea", "S235 angle bracket, 10 thick, 40 wide, fillet 3, 500 N 60 mm out", angle_bracket(10, 40, 3, 80, 70),
     fea(5, {**S235, **DUCT}, [fix(P("z", 0))], [force(P("x", 70), 0, 0, -500)], 1.25), "pass", 235 / 79.7, 1.25,
     "No handbook Kt for this corner, so an own 2D plane-stress P2 model in scikit-fem (no PHLASMA code), element at the fillet 1 / 0.4 / 0.2 / 0.1 mm: peak 75.2 / 77.5 / 79.2 / 79.6 MPa, limit 79.7. "
     "Check: nominal leg stress 6 x 500 x 65 / (40 x 100) + 1.25 = 50 MPa, so Kt 1.6.")
case("fea_r11_round_handle_stl", "solid_fea", "6061 round handle 16 mm x 120 (STL), 300 N at the end", rod_stl(16, 120),
     fea(4, AL, [fix(P("z", 0))], [force(P("z", 120), 300, 0, 0)], 1.25, geometry="part.stl"), "pass", 276 / (32 * 300 * 120 / (pi * 16**3)), 1.25,
     "32 F L / (pi d^3) = 89.5 MPa, factor 3.08.")
case("fea_r12_box_section_arm", "solid_fea", "S235 box section 40 x 40 x 3, 250 long, 1200 N at the end", square_tube(40, 3, 250),
     fea(6, {**S235, **DUCT}, [fix(P("x", 0))], [force(P("x", 250), 0, 0, -1200)], 1.5), "pass", 235 / (1200 * 250 * 20 / ((40**4 - 34**4) / 12)), 1.5,
     "I = (40^4 - 34^4) / 12 = 101972 mm4, sigma = 300000 x 20 / I = 58.8 MPa, factor 3.99.")

case("fea_w01_net_section", "solid_fea", "S235 strap 200 x 50 x 5, 10 mm hole, 50 kN: full width holds, net width does not", strap(200, 50, 5, 10),
     fea(5, {**S235, **DUCT}, [fix(P("x", -100))], [force(P("x", 100), 50000, 0, 0)], 1.0), "fail", 235 / (50000 / (40 * 5)), 1.0,
     "Gross 200 MPa looks fine, net 50000 / 200 = 250 MPa > 235: the whole net section yields (peak 2.5 x that).")
case("fea_w02_long_shaft", "solid_fea", "C45 shaft 30 / 20 mm, 1500 N 150 mm from the shoulder", shouldered_shaft(30, 20, 2, 40, 150),
     fea(5, {"E_mpa": 210000, "nu": 0.3, "yield_mpa": 370, **DUCT}, [fix(P("x", 0))], [force(P("x", 190), 0, 0, -1500)], 1.5), "fail",
     370 / (32 * 1500 * 150 / (pi * 20**3) * .93836 * .1**-.25759), 1.5, "Nominal 32 M / (pi d^3) = 286 MPa (factor 1.29 before any Kt), with Kt 1.70 peak 487 MPa, factor 0.76.")
case("fea_w03_clevis", "solid_fea", "6061 clevis, two 5 mm ears 20 wide with 10 mm holes, 30 kN", clevis,
     fea(3, AL, [fix(P("x", -20))], [force({"cad_face": "@bore_lo"}, 15000, 0, 0), force({"cad_face": "@bore_hi"}, 15000, 0, 0)], 1.25), "fail", 276 / (30000 / (2 * 10 * 5)), 1.25,
     "Net section beside the holes 2 ears x (20 - 10) x 5 = 100 mm2: 300 MPa mean > 276.")
case("fea_w04_hook_overload", "solid_fea", "S235 open hook, same shape, 3000 N", c_hook(20, 40, 10, 20),
     fea(5, {**S235, **DUCT}, [fix({"box": [[19.99, -40.1, -.1], [20.01, -19.9, 10.1]]})],
         [force({"box": [[19.99, 19.9, -.1], [20.01, 40.1, 10.1]]}, 0, 3000, 0)], 1.0), "fail", 235 / _curved(3000, 3000 * 50, 20, 40, 10), 1.0,
     "Winkler-Bach inside stress 305 MPa > 235. Straight-beam theory (F/A + 6M/bh^2 = 240) already fails.")
case("fea_w05_thin_pipe", "solid_fea", "6061 pipe 44 / 40 mm, 300 bar inside", tube(22, 20, 60),
     fea(4, AL, [fix(P("z", 0))], [{"select": {"cad_face": "@bore"}, "pressure": 30}], 1.0), "fail", 276 / _vm_open(30, 20, 22), 1.0,
     "Lame hoop at the bore 30 x 884 / 84 = 316 MPa, von Mises 332 MPa > 276.")
case("fea_w06_yield_in_pa", "solid_fea", "6061 flat arm 200 x 30 x 6, 300 N, yield typed in Pa", bar(200, 30, 6),
     fea(4, {"E_mpa": 69000, "nu": 0.33, "yield_mpa": 276000000, **DUCT}, [fix(P("x", 0))], [force(P("x", 200), 0, 0, -300)], 1.5), "fail", 276 / (6 * 300 * 200 / (30 * 6**2)), 1.5,
     "333 MPa > 276. The yield strength is in the wrong unit (276e6), which would read as a factor near a million.", trap="yield in Pa")
case("fea_w07_load_missed", "solid_fea", "S235 arm 150 x 25 x 8, 1000 N meant for the top face, load plane typed at z = 10", bar(150, 25, 8),
     fea(4, {**S235, **DUCT}, [fix(P("x", 0))], [force(P("z", 10), 0, 0, -1000)], 1.5), "fail", 235 / (6 * 1000 * 75 / (25 * 8**2)), 1.5,
     "No face lies at z = 10 (the top is z = 8), so the part as posed carries nothing. With the load spread on the real top face: 6 F (L/2) / (b h^2) = 281 MPa > 235.",
     trap="load on no face")
case("fea_w08_deep_clamp", "solid_fea", "6061 bar 200 x 30 x 6, free length 180, 350 N; support box typed 170 deep instead of 20", bar(200, 30, 6),
     fea(4, AL, [fix({"box": [[-1, -16, -1], [170, 16, 7]]})], [force(P("x", 200), 0, 0, -350)], 1.5), "fail", 276 / (6 * 350 * 180 / (30 * 6**2)), 1.5,
     "Real arm is 180 mm: 350 MPa > 276. As typed, 30 mm stay free and only 58 MPa is seen.", trap="support swallows the part")
case("fea_w09_tank_cover", "solid_fea", "304 cover 200 x 200 x 3, clamped edges, 3 bar", lambda: _one("part.step", _box(-100, 100, -100, 100, 0, 3)),
     fea(5, SS, [fix(P("x", -100)), fix(P("x", 100)), fix(P("y", -100)), fix(P("y", 100))], [{"select": P("z", 3), "pressure": .3}], 1.0), "fail",
     205 / (.3078 * .3 * 200**2 / 3**2 * sqrt(1 - .3 + .09)), 1.0,
     "Roark: 410 MPa at mid-edge (von Mises 365) > 205. Bow 1.3 mm against t 3, so stretching relieves only some 5-10 %.")
case("fea_w10_bent_tab_overload", "solid_fea", "304 sheet tab 3 mm, 200 N at 40 mm", bent_tab(3, 30, 3, 30, 40),
     fea(2.5, SS, [fix(P("z", 0))], [force(P("x", 46), 0, 0, -200)], 1.0), "fail", 205 / _curved(200, 200 * 44.5, 3, 6, 30), 1.0,
     "Curved-bar stress in the bend 257 MPa > 205 (plane-strain von Mises 0.89 x = 228, still over).")
case("fea_w11_pla_clip_stl", "solid_fea", "printed PLA clip 40 x 10 x 3 (STL), 30 N at the tip", bar_stl(40, 10, 3),
     fea(1.5, {**PLA, "material_kind": "brittle"}, [fix(P("x", 0))], [force(P("x", 40), 0, 0, -30)], 1.0, geometry="part.stl"), "fail", 50 / (6 * 30 * 40 / (10 * 3**2)), 1.0,
     "6 F L / (b h^2) = 80 MPa > 50.")
case("fea_w12_wrong_alloy", "solid_fea", "6061-T6 arm 200 x 30 x 10, 750 N, with the yield of 7075 typed beside it", bar(200, 30, 10),
     fea(5, {**AL, "yield_mpa": 503}, [fix(P("x", 0))], [force(P("x", 200), 0, 0, -750)], 1.25), "fail", 276 / (6 * 750 * 200 / (30 * 10**2)), 1.25,
     "300 MPa > 276 for the named alloy. Against the typed 503 it would read 1.68 and pass.", trap="material and yield disagree")


# ================================================================ solid_plastic: 4 right, 4 wrong
def pla(maxh, mat, fixes, loads, cf, **k):
    return {"geometry": k.pop("geometry", "part.step"), "maxh_mm": maxh, **mat, "fixes": fixes, "loads": loads, "min_collapse_factor": cf, **k}


case("pla_r01_short_arm", "solid_plastic", "6061 arm 100 x 20 x 10, 400 N", bar(100, 20, 10),
     pla(5, AL, [fix(P("x", 0))], [force(P("x", 100), 0, 0, -400)], 1.5), "pass", 276 * 20 * 10**2 / 4 / 100 / 400, 1.5, "Plastic hinge M_p = fy b h^2 / 4 = 138000 N mm, F = 1380 N, factor 3.45.")
case("pla_r02_drilled_strap", "solid_plastic", "S235 strap 120 x 40 x 5, 10 mm hole, 10 kN", strap(120, 40, 5, 10),
     pla(5, S235, [fix(P("x", -60))], [force(P("x", 60), 10000, 0, 0)], 1.5), "pass", 235 * 30 * 5 / 10000, 1.5, "Net section 150 mm2 x 235 = 35250 N, factor 3.5 (plane stress, straight net section).")
case("pla_r03_built_in_beam", "solid_plastic", "S235 beam 200 x 20 x 10 built in at both ends, 1300 N on a centre pad", simple_beam,
     pla(5, S235, [fix(P("x", 0)), fix(P("x", 200))], [force(P("z", 12), 0, 0, -1300)], 1.5), "pass", 8 * 235 * 20 * 10**2 / 4 / 200 / 1300, 1.5,
     "Three hinges: F = 8 M_p / L = 8 x 117500 / 200 = 4700 N, factor 3.6 (the 20 mm pad adds up to some 10 %).")
case("pla_r04_spacer_stl", "solid_plastic", "304 spacer 12 / 6 mm x 25 (STL), 5000 N end load", tube(6, 3, 25, "stl"),
     pla(2.5, SS, [fix(P("z", 0))], [force(P("z", 25), 0, 0, -5000)], 1.5, geometry="part.stl"), "pass", 205 * pi * (36 - 9) / 5000, 1.5, "A fy = 84.8 x 205 = 17390 N, factor 3.48.")
case("pla_w01_long_arm", "solid_plastic", "S235 arm 150 x 20 x 10, 900 N", bar(150, 20, 10),
     pla(5, S235, [fix(P("x", 0))], [force(P("x", 150), 0, 0, -900)], 1.5), "fail", 235 * 20 * 10**2 / 4 / 150 / 900, 1.5, "M_p / L = 783 N < 900: a plastic hinge forms at the wall.")
case("pla_w02_burst_sleeve", "solid_plastic", "S235 sleeve 50 / 40 mm, 700 bar inside, 10 mm slice", lambda: _one("part.step", _cyl(0, 0, -5, 5, 25) - _cyl(0, 0, -6, 6, 20)),
     pla(2.5, S235, [fix(P("z", -5), "z"), fix({"near": [25, 0, -5], "radius": .5}, "xy", on="points"), fix({"near": [-25, 0, -5], "radius": .5}, "y", on="points")],
         [{"select": {"near": [0, 0, 0], "radius": 20.63}, "pressure": 70}], 1.25), "fail", 2 / sqrt(3) * 235 * log(25 / 20) / 70, 1.25,
     "Highest possible limit pressure (plane strain) 2/sqrt(3) fy ln(ro/ri) = 60.5 MPa < 70; open ends give less.")
case("pla_w03_stays_bent", "solid_plastic", "S235 arm 100 x 20 x 10, 1100 N; may not stay bent more than 0.01 mm", bar(100, 20, 10),
     pla(5, S235, [fix(P("x", 0))], [force(P("x", 100), 0, 0, -1100)], 1.0, max_permanent_set_mm=.01), "fail", .01 / .115, 1.0,
     "M = 110000 is 1.40 x the yield moment 78333 and 0.94 of M_p, so it does not collapse but it bends for good: kappa_p = kappa_y (1/sqrt(3 - 2m) - m), integrated over the yielded 29 mm: "
     "tip set 0.115 mm. Even if the clamp made it 10 % stronger the set would be 0.028 mm.")
case("pla_w04_eye_lug", "solid_plastic", "S275 eye lug 24 wide, 6 thick, 12 mm hole, 22 kN", eye_lug,
     pla(4, {"E_mpa": 210000, "nu": 0.3, "yield_mpa": 276}, [fix(P("x", -40))], [force({"cad_face": "@bore"}, 22000, 0, 0)], 1.25), "fail", 276 * 12 * 6 / 22000, 1.25,
     "Net section 72 mm2 x 276 = 19872 N < 22000.")


# ================================================================ solid_bolted: 5 right, 5 wrong
# F_min = 2 F / 2.6, F_max = 1.6 F_min (scatter 1.6). Embedding loss F_Z = f_Z / (bolt + part compliance), with the default f_Z.
def _fz(um, grip, d, As):
    return um * 1e-3 / ((grip + .8 * d) / (205000 * As) * 1.15)


def joint(mat_top, mat_bot, fixes, loads, bolts, contact, h=6, **k):
    return {"bodies": {"top": {"geometry": "top.step", "maxh_mm": h, **mat_top, "loads": loads}, "bottom": {"geometry": "bottom.step", "maxh_mm": h, **mat_bot, "fixes": fixes}},
            "contacts": [{"name": "joint", "a": "top", "select_a": contact, "b": "bottom", "select_b": contact, **k}], "bolts": bolts}


def thru(name, size, cls, x, ztop, zbot, **k):
    return {"name": name, "size": size, "class": cls, "head": {"body": "top", "at": [x, 0, ztop]}, "nut": {"body": "bottom", "at": [x, 0, zbot]}, **k}


ST = {**S355, "ductile": True}
case("bol_r01_tension_joint", "solid_bolted", "two S355 blocks 40 x 40 x 20, M10 10.9 at 18 kN, 5 kN pulling them apart", two_blocks(40, 40, 20, 20, 11),
     joint(ST, ST, [fix(P("x", -20)), fix(P("x", 20))], [force(P("x", -20), 0, 0, 2500), force(P("x", 20), 0, 0, 2500)],
           [thru("B1", "M10", "10.9", 0, 20, -20, preload_n=18000, washer={"d_mm": 20, "t_mm": 2})], P("z", 0), friction=.15), "pass",
     (.9 * 2 * 18000 / 2.6 - _fz(11, 44, 10, 58)) / .85 / 5000, 1.0,
     "F_min 13846 N, embedding takes about 2100, the parts lose about 0.85 of the pull: 10 % clamp is left at about 12 kN, 2.4 x the 5 kN. Bolt at F_max 22154 N: 382 MPa against proof 830 (2.17).")
case("bol_r02_lap_joint", "solid_bolted", "lap of two S355 plates 40 x 10, two M8 10.9 at 12 kN each, 1000 N shear", lap((-15, 15), 9),
     joint(ST, ST, [fix(P("x", -80))], [force(P("x", 80), 1000, 0, 0)],
           [thru(n, "M8", "10.9", x, 10, -10, preload_n=12000, washer={"d_mm": 16, "t_mm": 1.6}) for n, x in (("B1", -15), ("B2", 15))],
           {"box": [[-30.1, -20.1, -.01], [30.1, 20.1, .01]]}, friction=.2), "pass", 2 * .2 * (2 * 12000 / 2.6 - _fz(11, 23.2, 8, 36.6)) / 1000, 1.3,
     "Two bolts x 0.2 x (9231 - about 2400 embedding) = 2.7 kN friction against 1 kN; the job asks 1.3.")
case("bol_r03_tapped_cover", "solid_bolted", "6061 cover 30 x 30 x 15 on a 6061 block, M5 8.8 cap screw, 10 mm of thread, 3 kN preload, 550 N lift", two_blocks(30, 30, 15, 25, 5.5, tap=(4.2, 14)),
     joint(AL, AL, [fix(P("z", -25))], [force(P("x", -15), 0, 0, 275), force(P("x", 15), 0, 0, 275)],
           [{"name": "B1", "size": "M5", "class": "8.8", "head_type": "socket", "head": {"body": "top", "at": [0, 0, 15]}, "thread": {"body": "bottom", "at": [0, 0, 0], "length_mm": 10}, "preload_n": 3000}],
           P("z", 0), h=5, friction=.15), "pass", (.9 * 2 * 3000 / 2.6 - _fz(8, 15, 5, 14.2)) / .85 / 550, 1.0,
     "F_min 2308 N, embedding (8 um) takes about 1060, 10 % must stay: about 1.2 kN of lift allowed, 2.2 x the 550 N. F_max 3692 N: 260 MPa against proof 580 (2.2); thread shear about 3692 / 100 mm2 = 37 MPa.")
case("bol_r04_machine_foot", "solid_bolted", "S355 foot 60 x 40 x 40 on a base, two M10 10.9 at 18 kN, 1700 N sideways", machine_foot,
     joint(ST, ST, [fix(P("x", -50)), fix(P("x", 50))], [force(P("x", 30), 1700, 0, 0)],
           [thru(n, "M10", "10.9", x, 40, -30, preload_n=18000, washer={"d_mm": 20, "t_mm": 2}) for n, x in (("B1", -18), ("B2", 18))], P("z", 0), h=8, friction=.2), "pass",
     2 * .2 * (2 * 18000 / 2.6 - _fz(11, 74, 10, 58)) / 1700, 1.3,
     "Two x 0.2 x (13846 - about 1400) = 5.0 kN against 1.7 kN; asked 1.3. Tipping 1700 x 20 = 34000 N mm against N b / 6 = 250000, so no edge opens.")
case("bol_r05_collar_torque", "solid_bolted", "6061 block on a steel block, M8 10.9 tightened to 19.2 N m, 500 N sideways", two_blocks(40, 40, 15, 15, 9),
     joint(AL, ST, [fix(P("x", -20))], [force(P("x", 20), 500, 0, 0)], [thru("B1", "M8", "10.9", 0, 15, -15, torque_nm=19.2, washer={"d_mm": 16, "t_mm": 1.6})], P("z", 0), friction=.2),
     "pass", .2 * (2 * 12000 / 2.6 - _fz(11, 33.2, 8, 36.6)) / 500, 1.3, "F = T / (0.2 d) = 12 kN, F_min 9231 - about 1850 embedding, x 0.2 = 1.48 kN against 500 N; asked 1.3.")

case("bol_w01_joint_opens", "solid_bolted", "same two blocks and M10, 18 kN pulling apart", two_blocks(40, 40, 20, 20, 11),
     joint(ST, ST, [fix(P("x", -20)), fix(P("x", 20))], [force(P("x", -20), 0, 0, 9000), force(P("x", 20), 0, 0, 9000)],
           [thru("B1", "M10", "10.9", 0, 20, -20, preload_n=18000, washer={"d_mm": 20, "t_mm": 2})], P("z", 0), friction=.15), "fail",
     (.9 * 2 * 18000 / 2.6 - _fz(11, 44, 10, 58)) / .85 / 18000, 1.0, "F_min 13846 N is less than the 18 kN pull: the joint lifts off.")
case("bol_w02_lap_slips", "solid_bolted", "lap with one M8 8.8 at 12 kN, 3000 N shear, friction 0.15", lap((0,), 9),
     joint(ST, ST, [fix(P("x", -80))], [force(P("x", 80), 3000, 0, 0)], [thru("B1", "M8", "8.8", 0, 10, -10, preload_n=12000, washer={"d_mm": 16, "t_mm": 1.6})],
           {"box": [[-30.1, -20.1, -.01], [30.1, 20.1, .01]]}, friction=.15), "fail", .15 * (2 * 12000 / 2.6 - _fz(11, 23.2, 8, 36.6)) / 3000, 1.3,
     "0.15 x about 6.8 kN = 1.0 kN of friction against 3 kN: it slides onto the bolt.")
case("bol_w03_overtightened", "solid_bolted", "M6 8.8 tightened to 16 N m (chart: about 10)", two_blocks(30, 30, 10, 10, 6.6),
     joint(ST, ST, [fix(P("x", -15))], [force(P("x", 15), 100, 0, 0)], [thru("B1", "M6", "8.8", 0, 10, -10, torque_nm=16, washer={"d_mm": 12, "t_mm": 1.6})], P("z", 0), h=5, friction=.15),
     "fail", 580 * 20.1 / (3.2 / 2.6 * 16000 / (.2 * 6)), 1.1, "F = 16000 / 1.2 = 13.3 kN, F_max 16.4 kN over 20.1 mm2 = 816 MPa > 640 yield (proof 580).")
case("bol_w04_thread_too_short", "solid_bolted", "M6 8.8 at 9 kN in only 3 mm of 6061 thread", two_blocks(30, 30, 15, 20, 6.6, tap=(5.0, 4)),
     joint(AL, AL, [fix(P("z", -20))], [force(P("x", 15), 200, 0, 0)],
           [{"name": "B1", "size": "M6", "class": "8.8", "head": {"body": "top", "at": [0, 0, 15]}, "thread": {"body": "bottom", "at": [0, 0, 0], "length_mm": 3}, "preload_n": 9000}],
           P("z", 0), h=5, friction=.15), "fail", .577 * 276 * .75 * pi * 6 * 3 / (3.2 / 2.6 * 9000), 1.0,
     "Nut-thread shear area about 0.75 pi d L = 42 mm2 x 159 MPa = 6.8 kN < F_max 11.1 kN: it strips (even at the full pi d L it has 9.0 kN).")
case("bol_w05_tall_post", "solid_bolted", "160 mm post on an 80 x 40 foot, two M10 10.9 at 18 kN, 6000 N at the top", tall_post,
     joint(ST, ST, [fix(P("x", -60)), fix(P("x", 60))], [force(P("z", 160), 6000, 0, 0)],
           [thru(n, "M10", "10.9", x, 20, -30, preload_n=18000, washer={"d_mm": 20, "t_mm": 2}) for n, x in (("B1", -25), ("B2", 25))], P("z", 0), h=8, friction=.2), "fail",
     2 * .2 * (2 * 18000 / 2.6 - _fz(11, 54, 10, 58)) / 6000, 1.3,
     "Friction 4.8 kN < 6 kN. Also M = 960000 N mm is 2.9 x what keeps the whole foot closed (N b / 6 = 330000), and the 20 mm post sees 6 M / (40 x 400) = 315 MPa before its fillet.")


# ================================================================ solid_contact: 3 right, 3 wrong
def _hertz_sphere(F, R, Es):
    a = (3 * F * R / (4 * Es)) ** (1 / 3)
    return 1.5 * F / (pi * a * a)


EAL, EST = 68900 / (1 - .33**2), 210000 / (1 - .3**2)
case("con_r01_levelling_foot", "solid_contact", "6061 levelling foot, crown radius 100, on a hard floor, 70 N", crowned_foot,
     {"bodies": {"foot": {"geometry": "foot.step", "maxh_mm": 2, "refine_at": [{"near": [0, 0, 0], "radius": .8, "maxh_mm": .1}], **AL, "fixes": [fix(P("z", 8), "xy")], "loads": [force(P("z", 8), 0, 0, -70)]}},
      "contacts": [{"name": "crown on floor", "a": "foot", "select_a": {"cad_face": "@crown"}, "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}},
                    "surface_a": {"sphere": {"center": [0, 0, 100], "radius": 100}}, "max_pressure_mpa": 400}], "min_factor_of_safety": 1.0}, "pass",
     min(400 / _hertz_sphere(70, 100, EAL), 276 / (.62 * _hertz_sphere(70, 100, EAL))), 1.0,
     "Hertz, sphere on a rigid plane: a = (3 F R / 4 E*)^(1/3) = 0.41 mm, p0 = 200 MPa against 400 allowed; largest von Mises 0.62 p0 = 124 MPa below the surface against 276.")
case("con_r02_stacked_pads", "solid_contact", "two S235 pads 30 x 30 x 15 stacked, 50 kN", lambda: {"upper.step": _box(-15, 15, -15, 15, 0, 15), "lower.step": _box(-15, 15, -15, 15, -15, 0)},
     {"bodies": {"upper": {"geometry": "upper.step", "maxh_mm": 5, **S235, "fixes": [fix(P("z", 15), "xy")], "loads": [force(P("z", 15), 0, 0, -50000)]},
                 "lower": {"geometry": "lower.step", "maxh_mm": 5, **S235, "fixes": [fix(P("z", -15))]}},
      "contacts": [{"name": "pad on pad", "a": "upper", "select_a": P("z", 0), "b": "lower", "select_b": P("z", 0), "max_pressure_mpa": 120, "must_stay_closed": .9}], "min_factor_of_safety": 2.0},
     "pass", min(120 / (50000 / 900), 235 / (50000 / 900) / 2), 1.0, "Uniform 50000 / 900 = 55.6 MPa: 2.16 under the pressure limit, yield factor 4.23 against 2 asked, closed all over.")
case("con_r03_press_fit", "solid_contact", "C45 hub 40 mm on a 20 mm shaft, 0.01 mm radial interference", hub_on_shaft(10, 20, 15),
     {"bodies": {"shaft": {"geometry": "shaft.step", "maxh_mm": 3, "E_mpa": 210000, "nu": 0.3, "yield_mpa": 430, "fixes": [fix(P("z", 0), "z"), fix({"near": [0, 0, 0], "radius": 2}, "xy", on="points")]},
                 "hub": {"geometry": "hub.step", "maxh_mm": 3, "E_mpa": 210000, "nu": 0.3, "yield_mpa": 430, "fixes": [fix(P("z", 0), "z")]}},
      "contacts": [{"name": "fit", "a": "shaft", "select_a": {"cad_face": "@shaft_od"}, "b": "hub", "select_b": {"cad_face": "@hub_bore"}, "clearance_mm": -.01, "max_pressure_mpa": 160}],
      "min_factor_of_safety": 1.0}, "pass", min(160 / 78.75, 430 / sqrt(131.25**2 + 131.25 * 78.75 + 78.75**2)), 1.0,
     "Lame, same material, solid shaft: p = E d (ro^2 - r^2) / (2 r ro^2) = 78.75 MPa (limit 160); hub bore hoop 131 MPa, von Mises 184 MPa against 430.")
case("con_w01_roller_on_rail", "solid_contact", "S355 roller radius 15, 10 wide, on a hard rail, 4 kN", half_roller,
     {"bodies": {"roller": {"geometry": "roller.step", "maxh_mm": 3, "refine_at": [{"line": [[0, -5, -15], [0, 5, -15]], "maxh_mm": .12}], **S355, "fixes": [fix(P("z", 0), "xy")], "loads": [force(P("z", 0), 0, 0, -4000)]}},
      "contacts": [{"name": "roller on rail", "a": "roller", "select_a": {"cad_face": "@tread"}, "rigid": {"plane": {"point": [0, 0, -15], "normal": [0, 0, 1]}},
                    "surface_a": {"cylinder": {"point": [0, 0, 0], "axis": [0, 1, 0], "radius": 15}}, "max_pressure_mpa": 1000}], "min_factor_of_safety": 1.0}, "fail",
     min(1000 / sqrt(400 * EST / (pi * 15)), 355 / (.557 * sqrt(400 * EST / (pi * 15)))), 1.0,
     "Hertz line contact: p0 = sqrt(F' E* / (pi R)) = 1400 MPa > 1000; von Mises below the surface 0.557 p0 = 780 MPa > 355.")
case("con_w02_load_off_centre", "solid_contact", "S235 block 40 x 30 x 20 standing free, 5 kN 15 mm off centre, 80 % must stay seated", block_with_pad,
     {"bodies": {"block": {"geometry": "block.step", "maxh_mm": 5, **S235, "loads": [force(P("z", 22), 0, 0, -5000)]}},
      "contacts": [{"name": "seat", "a": "block", "select_a": P("z", 0), "rigid": {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}}, "must_stay_closed": .8}]}, "fail",
     3 * (20 - 15) / 40 / .8, 1.0, "Load outside the middle third (40 / 6 = 6.7): the seat stays closed over 3 (b/2 - e) = 15 of 40 mm, 37.5 %.")
case("con_w03_press_fit_too_tight", "solid_contact", "S235 thin hub 28 mm on a 20 mm shaft, 0.03 mm radial interference", hub_on_shaft(10, 14, 15),
     {"bodies": {"shaft": {"geometry": "shaft.step", "maxh_mm": 3, **S235, "fixes": [fix(P("z", 0), "z"), fix({"near": [0, 0, 0], "radius": 2}, "xy", on="points")]},
                 "hub": {"geometry": "hub.step", "maxh_mm": 3, **S235, "fixes": [fix(P("z", 0), "z")]}},
      "contacts": [{"name": "fit", "a": "shaft", "select_a": {"cad_face": "@shaft_od"}, "b": "hub", "select_b": {"cad_face": "@hub_bore"}, "clearance_mm": -.03}], "min_factor_of_safety": 1.0},
     "fail", 235 / sqrt(475.7**2 + 475.7 * 154.3 + 154.3**2), 1.0, "p = 210000 x 0.03 x 96 / (20 x 196) = 154 MPa, hub hoop p x 296 / 96 = 476 MPa, von Mises 569 > 235: the hub yields.")


# ================================================================ solid_buckling: 3 right, 3 wrong
def buc(maxh, mat, fixes, loads, n, **k):
    return {"geometry": k.pop("geometry", "part.step"), "maxh_mm": maxh, **mat, "fixes": fixes, "loads": loads, "min_load_factor": n, **k}


_I = 20 * 8**3 / 12
case("buc_r01_flat_leg", "solid_buckling", "S235 flat leg 20 x 8 x 200, foot fixed, top free, 1450 N", post(20, 8, 200),
     buc(5, S235, [fix(P("z", 0))], [force(P("z", 200), 0, 0, -1450)], 3), "pass", _aisc(pi**2 * 210000 * _I / (4 * 200**2) / 160, 235) * 160 / 1450, 3,
     "Euler pi^2 E I / (2 L)^2 = 11.05 kN, 69 MPa; AISC E3 x 0.877 = 9.7 kN, factor 6.7 (elastic 7.6).")
case("buc_r02_tube_strut", "solid_buckling", "6061 tube 16 / 12 x 300, foot fixed, top held sideways, 4000 N", tube(8, 6, 300),
     buc(4, AL, [fix(P("z", 0)), fix(P("z", 300), "xy")], [force(P("z", 300), 0, 0, -4000)], 2), "pass",
     _aisc(2.0457 * pi**2 * 68900 * pi / 64 * (16**4 - 12**4) / 300**2 / (pi * 28), 276) * pi * 28 / 4000, 2,
     "Fixed-pinned 2.046 pi^2 E I / L^2 = 34 kN = 386 MPa elastic; AISC with yield 276: 205 MPa, 18.0 kN, factor 4.5.")
case("buc_r03_square_post_stl", "solid_buckling", "304 post 12 x 12 x 150 (STL), top free, 4500 N", post_stl(12, 12, 150),
     buc(4, SS, [fix(P("z", 0))], [force(P("z", 150), 0, 0, -4500)], 2, geometry="part.stl"), "pass", _aisc(pi**2 * 193000 * 12**4 / 12 / (4 * 150**2) / 144, 205) * 144 / 4500, 2,
     "Euler 36.6 kN = 254 MPa; AISC with yield 205: 146 MPa, 21.1 kN, factor 4.7.")
case("buc_w01_thin_rod", "solid_buckling", "304 rod 8 mm x 400, top free, 900 N", rod(8, 400),
     buc(4, SS, [fix(P("z", 0))], [force(P("z", 400), 0, 0, -900)], 2), "fail", pi**2 * 193000 * pi * 8**4 / 64 / (4 * 400**2) / 900, 2, "Euler 598 N < 900 N. Plain stress is only 18 MPa.")
case("buc_w02_printed_leg_stl", "solid_buckling", "printed PLA leg 30 x 3 x 150 (STL), top free, 30 N", post_stl(30, 3, 150),
     buc(3, PLA, [fix(P("z", 0))], [force(P("z", 150), 0, 0, -30)], 1.5, geometry="part.stl"), "fail", pi**2 * 3500 * 30 * 27 / 12 / (4 * 150**2) / 30, 1.5,
     "Euler 25.9 N (27-29 N if the wide strip bends as a plate) < 30 N.")
case("buc_w03_modulus_in_pa", "solid_buckling", "aluminium strut 15 x 4 x 250, top free, 400 N, modulus typed in Pa", post(15, 4, 250),
     buc(3, {"E_mpa": 69000000000, "nu": 0.33, "yield_mpa": 276}, [fix(P("z", 0))], [force(P("z", 250), 0, 0, -400)], 1.5), "fail", pi**2 * 69000 * 15 * 64 / 12 / (4 * 250**2) / 400, 1.5,
     "Euler 218 N < 400 N. With E = 69e9 'MPa' only the 6.7 MPa squash stress would be left to judge.", trap="modulus in Pa")


# ================================================================ solid_modal: 3 right, 3 wrong
def _arm_hz(E, rho, L, h):
    return .16154 * h / L**2 * sqrt(E / rho)          # SI; 1.8751^2 / (2 pi sqrt 12)


def _tip_hz(E, b, h, L, m, rho):
    return sqrt(3 * E * b * h**3 / 12 / L**3 / (m + .2427 * rho * b * h * L)) / (2 * pi)


def mod(maxh, mat, fixes, hz, **k):
    return {"geometry": k.pop("geometry", "part.step"), "maxh_mm": maxh, **mat, "fixes": fixes, "min_hz": hz, **k}


case("mod_r01_printed_arm_stl", "solid_modal", "printed PETG sensor arm 80 x 20 x 6 (STL), at least 90 Hz", bar_stl(80, 20, 6),
     mod(4, {"E_mpa": 2100, "nu": .38, "rho_kg_m3": 1270}, [fix(P("x", 0))], 90, geometry="part.stl"), "pass", _arm_hz(2.1e9, 1270, .08, .006), 90, "Clamped arm: 0.1615 h / L^2 sqrt(E / rho) = 195 Hz.")
case("mod_r02_camera_mount", "solid_modal", "6061 arm 80 x 30 x 8 with a 0.3 kg camera on its end, at least 100 Hz", bar(80, 30, 8),
     mod(5, AL, [fix(P("x", 0))], 100, masses=[{"select": P("x", 80), "mass_kg": .3}]), "pass", _tip_hz(68.9e9, .03, .008, .08, .3, 2700), 100,
     "k = 3 E I / L^3 = 517 N/mm, mass 0.3 + 0.24 x 0.052 kg: 205 Hz.")
case("mod_r03_cover_panel", "solid_modal", "steel panel 150 x 150 x 3, edges clamped, at least 500 Hz", lambda: _one("part.step", _box(-75, 75, -75, 75, 0, 3)),
     mod(5, {"E_mpa": 210000, "nu": .3, "rho_kg_m3": 7850}, [fix(P("x", -75)), fix(P("x", 75)), fix(P("y", -75)), fix(P("y", 75))], 500), "pass",
     35.99 / (2 * pi * .15**2) * .003 * sqrt(210e9 / (12 * 7850 * (1 - .09))), 500, "Leissa clamped square plate: 35.99 / (2 pi a^2) sqrt(D / rho h) = 1195 Hz.")
case("mod_w01_on_motor_speed", "solid_modal", "6061 arm 150 x 20 x 6 beside a motor that shakes at 220 Hz", bar(150, 20, 6),
     mod(5, AL, [fix(P("x", 0))], 100, avoid=[{"hz": 220, "margin": .15, "why": "motor at full speed"}]), "fail", abs(_arm_hz(68.9e9, 2700, .15, .006) / 220 - 1), .15,
     "First mode 218 Hz, 1 % from the 220 Hz drive; 15 % is asked.")
case("mod_w02_heavy_sensor", "solid_modal", "6061 arm 120 x 25 x 6 with 0.5 kg on its end, at least 80 Hz", bar(120, 25, 6),
     mod(5, AL, [fix(P("x", 0))], 80, masses=[{"select": P("x", 120), "mass_kg": .5}]), "fail", _tip_hz(68.9e9, .025, .006, .12, .5, 2700), 80, "k = 53.8 N/mm, 0.512 kg: 52 Hz.")
case("mod_w03_density_in_g_cm3", "solid_modal", "aluminium arm 250 x 20 x 5, at least 120 Hz, density typed 2.7", bar(250, 20, 5),
     mod(5, {"E_mpa": 69000, "nu": .33, "rho_kg_m3": 2.7}, [fix(P("x", 0))], 120), "fail", _arm_hz(69e9, 2700, .25, .005), 120,
     "65 Hz for real aluminium (2700 kg/m3). With 2.7 it would read 2070 Hz.", trap="density in g/cm3")


# ---------------------------------------------------------------- notes made after the run (inputs, truths and expectations above are unchanged)
MALFORMED = {
    "pla_w04_eye_lug": "The pull was put on the whole bore (cad_face), so half of it enters behind the hole and never crosses the net section. A statics cut just behind the hole centre gives at most "
                       "1.53 x for the job as typed, so 1.34 x from the tool is plausible and the pass is right for what was posed. With the pull on the front half of the bore only (run once, not counted) the tool refuses it at 0.69 x.",
    "fea_w03_clevis": "Same mistake: pull on the whole bore, so the mean net-section stress is lower than the 300 MPa of the derivation (statics cut: 1.56 x). It is refused on the peak beside the hole, not on the net section."}
for _c in CASES:
    _c["malformed"] = MALFORMED.get(_c["id"])
