"""Eight everyday sound contacts and eight wrong twins for solid_contact (2 Jan 2027). `margin` is worked out by hand, without the tool: lowest of
allowed / real; 2 to 3 in the sound ones, 0.5 to 0.8 in the twins. Written by the author of the tool, unlike cases_blind_solid.py.

    python tests/breakit/contact_everyday.py [name ...]      names end in _x for the twins; about 5 minutes for all, one process"""
import sys
import time
from math import pi, sqrt

import build123d as B

ST, HARD = {"E_mpa": 210000, "nu": 0.3, "ductile": True}, {"E_mpa": 210000, "nu": 0.3}
ES = 210000 / 0.91


def P(a, v):
    return {"plane": a, "at": v}


def fix(s, d="xyz", **k):
    return {"select": s, "dofs": d, **k}


def points(x, y, z, r, d="xy"):
    return fix({"near": [x, y, z], "radius": r}, d, on="points")


def force(s, *f):
    return {"select": s, "force": list(f)}


def box(a, b, c, d, e, f):
    return B.Pos((a + b) / 2, (c + d) / 2, (e + f) / 2) * B.Box(b - a, d - c, f - e)


def cyl(r, z0, z1):
    return B.Pos(0, 0, (z0 + z1) / 2) * B.Cylinder(r, z1 - z0)


def faces(s, test):
    hit = [i + 1 for i, f in enumerate(s.faces()) if test(f)]
    assert hit
    return {"cad_face": hit}


def is_round(f):
    return f.geom_type == B.GeomType.CYLINDER


def lug(F):
    """half a 10 mm pin, as thick as the lug, pushed on its middle plane in a 30 x 10 lug with a 10 mm hole"""
    plate, pin = box(-15, 15, -15, 40, -5, 5) - cyl(5, -6, 6), cyl(4.99, -5, 5) & box(-9, 9, -9, 0, -9, 9)
    ax = {"point": [0, 0, 0], "axis": [0, 0, 1]}
    return {"bodies": {"lug": {"geometry": plate, "maxh_mm": 4, **ST, "yield_mpa": 235, "fixes": [fix(P("y", 40))]},
                       "pin": {"geometry": pin, "maxh_mm": 2, **ST, "yield_mpa": 430, "fixes": [fix(P("y", 0), "xz")], "loads": [force(P("y", 0), 0, -F, 0)]}},
            "contacts": [{"name": "bore", "a": "pin", "select_a": faces(pin, is_round), "b": "lug", "select_b": faces(plate, is_round),
                          "surface_a": {"cylinder": {**ax, "radius": 4.99}}, "surface_b": {"cylinder": {**ax, "radius": 5}}}], "min_factor_of_safety": 1}


def foot(F):
    """round machine foot 30 mm on a wider plate, a small dent at its edge accepted"""
    return {"bodies": {"foot": {"geometry": cyl(15, 0, 10), "maxh_mm": 4, **ST, "yield_mpa": 235, "fixes": [fix(P("z", 10), "xy")], "loads": [force(P("z", 10), 0, 0, -F)]},
                       "plate": {"geometry": box(-30, 30, -30, 30, -15, 0), "maxh_mm": 6, **ST, "yield_mpa": 235, "fixes": [fix(P("z", -15))]}},
            "contacts": [{"name": "seat", "a": "foot", "select_a": P("z", 0), "b": "plate", "select_b": P("z", 0), "edge_indentation": "accept"}], "min_factor_of_safety": 1}


def stack(p):
    """three plates 40 x 40 x 10 in a pile under an even pressure"""
    b = {n: {"geometry": box(-20, 20, -20, 20, 10 * i, 10 * i + 10), "maxh_mm": 6, **ST, "yield_mpa": 235} for i, n in enumerate(("bottom", "middle", "top"))}
    b["bottom"]["fixes"], b["middle"]["fixes"] = [fix(P("z", 0))], [points(0, 0, 15, 4)]
    b["top"].update(fixes=[fix(P("z", 30), "xy")], loads=[{"select": P("z", 30), "pressure": p}])
    return {"bodies": b, "min_factor_of_safety": 1.2, "contacts": [
        {"name": "low", "a": "bottom", "select_a": P("z", 10), "b": "middle", "select_b": P("z", 10), "must_stay_closed": 0.9},
        {"name": "high", "a": "middle", "select_a": P("z", 20), "b": "top", "select_b": P("z", 20), "must_stay_closed": 0.9}]}


def press(d):
    """hub 40 x 15 pressed on a longer 20 mm shaft, a small dent at the hub's edges accepted"""
    s, h = cyl(10, -10, 25), cyl(20, 0, 15) - cyl(10, -1, 16)
    fit = lambda q: faces(q, lambda f: is_round(f) and abs(f.radius - 10) < 1e-6)  # noqa: E731
    return {"bodies": {"shaft": {"geometry": s, "maxh_mm": 4, **ST, "yield_mpa": 355, "fixes": [fix(P("z", -10))]},
                       "hub": {"geometry": h, "maxh_mm": 4, **ST, "yield_mpa": 355, "fixes": [fix(P("z", 0), "z")]}},
            "contacts": [{"name": "fit", "a": "hub", "select_a": fit(h), "b": "shaft", "select_b": fit(s), "clearance_mm": -d, "edge_indentation": "accept"}], "min_factor_of_safety": 1}


def roller(F, sy, h=0.1):
    """half roller, radius 15, 10 wide, on a hard rail"""
    g = (B.Rot(90, 0, 0) * B.Cylinder(15, 10)) & box(-20, 20, -20, 20, -20, 0)
    return {"bodies": {"roller": {"geometry": g, "maxh_mm": 3, "refine_at": [{"line": [[0, -5, -15], [0, 5, -15]], "maxh_mm": h}], **HARD, "yield_mpa": sy,
                                  "fixes": [fix(P("z", 0), "xy")], "loads": [force(P("z", 0), 0, 0, -F)]}},
            "contacts": [{"name": "line", "a": "roller", "select_a": faces(g, is_round), "rigid": {"plane": {"point": [0, 0, -15], "normal": [0, 0, 1]}},
                          "surface_a": {"cylinder": {"point": [0, 0, 0], "axis": [0, 1, 0], "radius": 15}}, "max_pressure_mpa": 1.8 * sy}], "min_factor_of_safety": 1}


def clamp(p):
    """two plates 80 x 30 x 10 squeezed by clamp pads over the middle 40 mm; the top and bottom faces are cut where the pads end"""
    def plate(z):
        return B.Solid.make_box(20, 30, 10, B.Plane((-40, -15, z))).fuse(B.Solid.make_box(40, 30, 10, B.Plane((-20, -15, z))), B.Solid.make_box(20, 30, 10, B.Plane((20, -15, z))))
    u, l = plate(0), plate(-10)
    pad = lambda s, z: faces(s, lambda f: abs(f.center().Z - z) < 1e-6 and abs(f.center().X) < 1e-6)  # noqa: E731
    return {"bodies": {"upper": {"geometry": u, "maxh_mm": 6, **ST, "yield_mpa": 235, "fixes": [points(0, 0, 5, 4)], "loads": [{"select": pad(u, 10), "pressure": p}]},
                       "lower": {"geometry": l, "maxh_mm": 6, **ST, "yield_mpa": 235, "fixes": [fix(pad(l, -10), "z"), points(0, 0, -5, 4)]}},
            "contacts": [{"name": "joint", "a": "upper", "select_a": P("z", 0), "b": "lower", "select_b": P("z", 0), "max_pressure_mpa": 250}], "min_factor_of_safety": 1}


def vblock(F, sy, h=0.1):
    """40 mm shaft in a hard 90 degree v-block, half of it"""
    c = sqrt(0.5)
    g, x, y = B.Cylinder(20, 10) & box(0, 30, -30, 30, -20, 20), 20 * c, -20 * c
    return {"bodies": {"shaft": {"geometry": g, "maxh_mm": 4, "refine_at": [{"line": [[x, y, -5], [x, y, 5]], "maxh_mm": h}], **HARD, "yield_mpa": sy,
                                 "fixes": [fix(P("x", 0), "x"), points(0, 0, 0, 3, "z")], "loads": [force(P("x", 0), 0, -F / 2, 0)]}},
            "contacts": [{"name": "flank", "a": "shaft", "select_a": faces(g, is_round), "rigid": {"plane": {"point": [x, y, 0], "normal": [-c, c, 0]}},
                          "surface_a": {"cylinder": {"point": [0, 0, 0], "axis": [0, 0, 1], "radius": 20}}}], "min_factor_of_safety": 1}


def dome(F, sy, h=0.2):
    """foot with a crown of radius 100 on a plate, both elastic"""
    g = (B.Pos(0, 0, 100) * B.Sphere(100)) & cyl(8, -1, 8)
    near = {"refine_at": [{"near": [0, 0, 0], "radius": 0.9, "maxh_mm": h}], **HARD, "yield_mpa": sy}
    return {"bodies": {"dome": {"geometry": g, "maxh_mm": 3, **near, "fixes": [fix(P("z", 8), "xy")], "loads": [force(P("z", 8), 0, 0, -F)]},
                       "plate": {"geometry": box(-10, 10, -10, 10, -8, 0), "maxh_mm": 4, **near, "fixes": [fix(P("z", -8))]}},
            "contacts": [{"name": "crown", "a": "dome", "select_a": faces(g, lambda f: f.geom_type == B.GeomType.SPHERE), "b": "plate", "select_b": P("z", 0),
                          "surface_a": {"sphere": {"center": [0, 0, 100], "radius": 100}}}], "min_factor_of_safety": 1}


def m_lug(F):
    return 235 / (4.5 * F / 200)  # net tension x 4.5, a high guess for a neat pin in a hole of a third of the width


def m_foot(F):
    return 235 / (5 / 3 * F / (pi * 15 ** 2))  # a rigid punch presses 5/3 of the mean on the outer fifth of its radius; an elastic one less


def m_press(d):
    p = 210000 * d * (20 ** 2 - 10 ** 2) / (2 * 10 * 20 ** 2)  # Lame, solid shaft, same material
    h = p * (20 ** 2 + 10 ** 2) / (20 ** 2 - 10 ** 2)
    return 355 / sqrt(h * h + h * p + p * p)


def m_line(per_mm, R, sy):
    return sy / (0.557 * sqrt(per_mm * ES / (pi * R)))  # Hertz


def m_dome(F, sy):
    a = (3 * F * 100 / (4 * ES / 2)) ** (1 / 3)
    return sy / (0.62 * 1.5 * F / (pi * a * a))  # Hertz


V = 3850 * sqrt(0.5) / 10  # N per mm on each flank
CASES = {"lug": (lug, (4500,), m_lug(4500)), "lug_x": (lug, (20000,), m_lug(20000)),
         "foot": (foot, (42000,), m_foot(42000)), "foot_x": (foot, (180000,), m_foot(180000)),
         "stack": (stack, (75,), 235 / 75 / 1.2), "stack_x": (stack, (260,), 235 / 260 / 1.2),
         "press": (press, (0.008,), m_press(0.008)), "press_x": (press, (0.03,), m_press(0.03)),
         "roller": (roller, (4000, 2000), m_line(400, 15, 2000)), "roller_x": (roller, (4000, 500), m_line(400, 15, 500)),
         "clamp": (clamp, (90,), 235 / 90), "clamp_x": (clamp, (330,), 235 / 330),
         "vblock": (vblock, (3850, 1500), m_line(V, 20, 1500)), "vblock_x": (vblock, (3850, 350), m_line(V, 20, 350)),
         "dome": (dome, (400, 800), m_dome(400, 800)), "dome_x": (dome, (400, 200), m_dome(400, 200))}


def main(names):
    from phlasma.cad.solid_contact import contact_check
    good = {True: 0, False: 0}
    for n in names or CASES:
        make, args, margin = CASES[n]
        t = time.time()
        r = contact_check(make(*args))
        sound = not n.endswith("_x")
        good[sound] += r["pass"] == sound
        own = [f"{x['value']:.3g}" for x in r["rows"] if "factor of safety against yield" in x["text"]]
        print(f"{n:10s} margin {margin:.2f}  {'pass' if r['pass'] else 'refused':8s}{'' if r['pass'] == sound else 'WRONG '} judged factor {' '.join(own)}  {time.time() - t:.0f} s", flush=True)
        if r["pass"] != sound:
            print("   ", [x["text"] for x in r["rows"] if not x["pass"]])
    print(f"sound parts passed: {good[True]}; wrong parts refused: {good[False]}; of {len(names or CASES)}")


if __name__ == "__main__":
    main(sys.argv[1:])
