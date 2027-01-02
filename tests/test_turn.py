"""2-axis turning: the judge against point sampling, damaged programs, programs in two dialects, refusals with their place, and `howto` sending a round part to the lathe. Simulation only."""
import json
import math
import os
import sys

import numpy as np
import pytest

pytest.importorskip("build123d")
pytest.importorskip("shapely")
import shapely  # noqa: E402
from build123d import Axis, Cylinder, Polyline, Pos, export_step, make_face, revolve  # noqa: E402
from shapely.geometry import Polygon, box  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import break_turn as bt  # noqa: E402

from phlasma.cad import turn, turn_post as tp, turn_sim as sim, turn_tools as tt  # noqa: E402
from phlasma.cad.threads_iso import pitch_of  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402


def solid(pts):
    return revolve(make_face(Polyline(*pts, close=True)), axis=Axis.X)


@pytest.fixture(scope="module")
def shaft(tmp_path_factory):
    d = tmp_path_factory.mktemp("shaft")
    pts, thr = bt.PARTS["shaft"]
    export_step(solid(pts), str(d / "p.step"))
    turn.turn({"step": str(d / "p.step"), "material": "S235", "threads": thr}, str(d / "out"), None)
    return d / "out"


def load(d, name="turn.json"):
    with open(os.path.join(str(d), name), encoding="utf-8") as f:
        return json.load(f)


def test_outline_from_mesh_and_from_faces_agree():
    s = solid(bt.PARTS["pulley"][0])
    _, o, w, part, mesh = turn.prepare(s)
    want = s.volume / (2 * math.pi)                                 # Pappus: area times the radius of its centroid
    for g in (part, mesh):
        assert g.area * g.centroid.y == pytest.approx(want, rel=1e-3)
    assert part.bounds[2] == pytest.approx(0) and part.bounds[0] == pytest.approx(-18)


def test_replay_takes_what_point_sampling_takes():
    """one bar, a facing, a taper, an arc and a plunge: every sample point is gone in both or in neither"""
    tools = {t["id"]: t for t in tt.crib("aluminium", 30)[0]}
    blade = next(i for i, t in tools.items() if t["kind"] == "groove" and t["w"] == 2.0)
    css = {"type": "spindle", "mode": "css", "s": 100, "max": 2000}
    M = [{"type": "tool", "tool": 2}, css, {"type": "rapid", "z": 3.0, "r": 20.0}, {"type": "rapid", "z": 0.5, "r": 20.0}, {"type": "line", "z": 0.5, "r": -0.4, "f": 0.1}, {"type": "rapid", "z": 2.0, "r": -0.4}, {"type": "rapid", "z": 2.0, "r": 13.0},
         {"type": "line", "z": -6.0, "r": 13.8, "f": 0.1}, {"type": "arc", "z": -9.0, "r": 14.5, "c": [-9.0, 7.821428571], "ccw": False, "f": 0.1}, {"type": "line", "z": -9.0, "r": 20.0, "f": 0.1},
         {"type": "tool", "tool": blade}, css, {"type": "rapid", "z": -15.0, "r": 20.0}, {"type": "line", "z": -15.0, "r": 9.0, "f": 0.05}]
    M[8]["c"] = [-9.0, 14.5 - (3.0 ** 2 + 0.7 ** 2) / (2 * 0.7)]     # through both ends, flat at the far one
    M[8]["ccw"] = True
    left = sim.replay(M, tools, box(-40, 0, 1, 15), None)["stock"]
    rng = np.random.default_rng(3)
    P = np.column_stack([rng.uniform(-20, 1, 6000), rng.uniform(0.05, 15, 6000)])
    far = shapely.distance(shapely.points(P), shapely.boundary(left)) > 2e-3
    gone = bt.taken(P, M, tools)
    assert 500 < gone.sum() < 5500
    assert (gone[far] == ~shapely.contains_xy(left, P[far, 0], P[far, 1])).all()


def test_shaft_is_turned_and_both_dialects_are_written(shaft):
    d = load(shaft)
    assert d["result"] == "turn" and len(d["files"]) == 4 and d["threads"][0]["pass"]
    assert "assumed" in d["machine"]["name"] and all("assumed" in t["source"] for t in d["tools"])
    assert all(c["pass"] for c in load(shaft, "turn_report.json")["checks"].values())
    a, b = ((shaft / f"{p}_setup2{tp.POSTS[p]['ext']}").read_text() for p in ("linuxcnc", "fanuc_lathe"))
    for text in (a, b):
        assert "NOT RUN ON ANY MACHINE" in text
    assert "G33 Z" in a and "K1.5" in a and "G7" in a and "G32 Z" in b and "F1.5" in b and "G50 S" in b
    n = {t["no"]: t["no"] for t in d["tools"]}
    strip = lambda M: [{k: v for k, v in m.items() if k != "line"} for m in M]
    assert strip(tp.read(a, "linuxcnc", n)) == strip(tp.read(b, "fanuc_lathe", n))


def test_damaged_programs_are_caught_or_harmless():
    R = bt.one((11, "recess", 14))
    assert R[0][2:] == ("passed", [0, 0])
    assert sum(r[2] == "caught" for r in R) >= 3
    assert not [r for r in R if r[2] == "passed" and sum(r[3])]


def test_judge_names_each_fault():
    tools = {t["id"]: t for t in tt.crib("mild steel", 30)[0]}
    part, stock = box(-20, 0, 0, 10), box(-60, 0, 0, 12)
    css = {"type": "spindle", "mode": "css", "s": 100, "max": 2000}
    go = lambda *m, jaws=box(-60, 12, -30, 60), spindle=css: {k for k, c in sim.judge([{"moves": [{"type": "tool", "tool": 1}, *([spindle] if spindle else []), *m], "jaws": jaws, "stock": stock, "saw": None}], tools, part)["checks"].items() if not c["pass"]}
    start = [{"type": "rapid", "z": 4.0, "r": 10.5}]
    cut = {"type": "line", "z": -21.0, "r": 10.5, "f": 0.15}
    assert "rapid" in go(*start, {"type": "rapid", "z": -5.0, "r": 10.5})
    assert "feed" in go(*start, {**cut, "f": 0.9})
    assert "speed" in go(*start, cut, spindle={**css, "s": 400, "max": 9000})
    assert "spindle" in go(*start, cut, spindle=None)
    assert "width" in go({"type": "rapid", "z": 4.0, "r": 8.0}, {**cut, "r": 8.0})
    assert "gouge" in go({"type": "rapid", "z": 4.0, "r": 8.0}, {**cut, "r": 8.0})
    assert "jaws" in go(*start, {**cut, "z": -35.0})
    assert not {"rapid", "feed", "speed", "spindle", "width", "gouge", "jaws"} & go(*start, cut, {"type": "line", "z": -21.0, "r": 13.0, "f": 0.15})


def test_thread_passes_must_line_up():
    tools = {t["id"]: t for t in tt.crib("mild steel", 30)[0]}
    i = next(k for k, t in tools.items() if t["kind"] == "thread_od")
    want = [{"name": "M20x1.5", "outside": True, "r": 10.0, "pitch": 1.5, "z0": 0.0, "z1": -15.0, "depth": 0.9201}]
    part = Polygon([(-30, 0), (0, 0), (0, 10), (-15, 10), (-15, 8), (-20, 8), (-20, 12), (-30, 12)])

    def run(shift=0.0, pitch=1.5, last=0.9201, start=4.5, end=-16.5, mode="rpm"):
        M = [{"type": "tool", "tool": i}, {"type": "spindle", "mode": mode, "s": 400 if mode == "rpm" else 30, "max": 400}]
        for k, d in enumerate([0.2, 0.38, 0.52, 0.64, 0.74, 0.83, last]):
            z = start + (shift if k == 3 else 0)
            M += [{"type": "rapid", "z": z, "r": 11.0}, {"type": "rapid", "z": z, "r": 10 - d}, {"type": "thread", "z": end, "r": 10 - d, "pitch": pitch}, {"type": "rapid", "z": end, "r": 11.0}]
        return sim.threads(sim.replay(M, tools, part, None)["threads"], want, tools, part)[0]
    assert run()["pass"]
    for bad in (dict(shift=0.5), dict(pitch=1.25), dict(last=0.7), dict(start=1.0), dict(end=-8.0), dict(mode="css"), dict(end=-19.9)):
        assert not run(**bad)["pass"], bad
    assert run(shift=1.5)["pass"]                                    # a whole turn later is the same groove


@pytest.mark.parametrize("pts, because, words", [
    ([(0, 0), (0, 10), (-8, 10), (-8.5, 6), (-9, 10), (-20, 10), (-20, 0)], "unreachable", "a closed-in place"),
    ([(0, 0), (0, 10), (-5, 10), (-9, 6), (-9, 7), (-20, 7), (-20, 0)], "unreachable", "sharp inside corner"),
    ([(0, 4), (0, 15), (-40, 15), (-40, 4), (-25, 4), (-25, 9), (-15, 9), (-15, 4)], "unreachable", "wider than its way in"),
    ([(0, 0), (0, 3), (-60, 3), (-60, 0)], "holding", "Too slender"),
])
def test_refusals_name_the_place(tmp_path, pts, because, words):
    export_step(solid(pts), str(tmp_path / "p.step"))
    turn.turn({"step": str(tmp_path / "p.step"), "material": "6061_T6"}, str(tmp_path / "o"), None)
    d = load(tmp_path / "o")
    assert d["result"] == "refused" and d["because"] == because and not d["files"]
    assert words in " ".join(d["why"] + [s["text"] for s in d["spots"]])
    if because == "unreachable":
        x, y, z = d["spots"][0]["at"]
        assert -60 <= x <= 0 and math.hypot(y, z) < 16


def test_a_flat_is_named(tmp_path):
    s = Cylinder(10, 30) - Pos(14, 0, 10) * Cylinder(6, 30)
    export_step(s, str(tmp_path / "p.step"))
    turn.turn({"step": str(tmp_path / "p.step"), "material": "6061_T6"}, str(tmp_path / "o"), None)
    d = load(tmp_path / "o")
    assert d["because"] == "not_round" and len(d["spots"]) >= 1


def test_howto_sends_a_round_part_to_the_lathe(tmp_path):
    from phlasma.cad.howto import howto
    export_step(solid(bt.PARTS["bush"][0]), str(tmp_path / "p.step"))
    howto({"step": str(tmp_path / "p.step"), "material": "6061_T6", "process": "cnc"}, str(tmp_path / "o"), lambda *a, **k: None)
    d = load(tmp_path / "o", "howto.json")
    assert d["result"] == "turn" and {"Lathe program, side 1", "Lathe program, side 2"} <= {f["label"] for f in d["files"]}
    assert all(os.path.getsize(tmp_path / "o" / f["path"]) for f in d["files"])


def test_names_of_threads():
    assert pitch_of("M8") == (8.0, 1.25) and pitch_of("M20x1.5") == (20.0, 1.5) and pitch_of("1/4-20") == (6.35, 1.27)
    with pytest.raises(BadJob):
        pitch_of("G1/2")
