"""python tools/howto_examples.py DIR: one small finished folder per answer of verb howto (laser, bend, cnc3, print, refused), made in well under a minute, to build a window or a test against. Simulation only."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CRIB = [{"kind": "flat", "name": f"flat {d}", "d": float(d), "flute_len": 3.5 * d, "flutes": 3, "vc_m_min": 180.0, "fz_mm": 0.008 * d, "max_rpm": 24000.0} for d in (6, 3)]


def parts():
    """{name: (solid, job)}"""
    from build123d import Box, BuildPart, Cylinder, Hole, Locations, Mode
    from phlasma.cad.sheetmetal import folded
    with BuildPart() as plate:
        Box(80, 50, 6.35)
        with Locations((-25, 0), (25, 0)):
            Hole(4)
    with BuildPart() as seat:
        Box(24, 18, 6)
        with Locations((0, 0, 3)):
            Cylinder(5, 4, mode=Mode.SUBTRACT)
    with BuildPart() as closed:
        Box(30, 30, 40)
        with Locations((5, 0, 0)):
            Cylinder(0.6, 36, mode=Mode.SUBTRACT)
    bent = folded({"name": "angle", "t": 3.0, "w": 40.0, "material": "304 stainless", "segments": [30.0, 30.0], "bends": [{"angle": 90, "r": 3.0}]})
    return {"laser": (plate.part, {"material": "A36"}), "bend": (bent, {"material": "304_annealed", "process": "sheet"}), "cnc3": (seat.part, {"material": "6061_T6", "process": "cnc", "crib": CRIB}),
            "print": (seat.part, {"material": "PETG"}), "refused": (closed.part, {"material": "6061_T6", "process": "cnc"})}


def make(root, log=lambda *a, **k: None, only=None):
    """-> {name: folder holding part.step and howto/howto.json}"""
    from build123d import export_step
    from phlasma.cad.howto import howto
    out = {}
    for name, (solid, job) in parts().items():
        if only and name not in only:
            continue
        d = os.path.join(root, name)
        os.makedirs(d, exist_ok=True)
        export_step(solid, os.path.join(d, "part.step"))
        howto({"step": os.path.join(d, "part.step"), **job}, os.path.join(d, "howto"), log)
        out[name] = d
    return out


if __name__ == "__main__":
    for name, d in make(sys.argv[1]).items():
        print(name, d)
