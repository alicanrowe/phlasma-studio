"""kernel_ext, the Rounder of rounds_ext, and the forms features.py learned with them: what must be refused is refused with a place and a reason, and a dying kernel call is an answer. More cases, good and bad, in
tests/breakit/cases_kern4.py."""
import math
import os
import signal

import pytest

bd = pytest.importorskip("build123d")
from phlasma.cad import constraints as K
from phlasma.cad import features as F
from phlasma.cad import ball_ext as BE
from phlasma.cad import kernel_ext as KX
from phlasma.cad import rounds_ext as R

needs_fork = pytest.mark.skipif(not hasattr(os, "fork"), reason="no os.fork")
BOX = {"id": "b", "type": "box", "min": [0, 0, 0], "size": [40, 30, 20]}


def build(*feats, **k):
    return F.build({"features": list(feats)}, **k)


@needs_fork
def test_a_call_that_dies_or_hangs_is_an_answer():
    assert KX.guarded(lambda: os.kill(os.getpid(), signal.SIGSEGV))[:2] == ("died", None)
    assert KX.guarded(lambda: signal.pause(), 1)[0] == "slow"
    state, _, why = KX.guarded(lambda: 1 / 0)
    assert state == "error" and "division" in why
    state, s, n = KX.guarded(lambda: (bd.Box(2, 3, 4), 7))
    assert state == "ok" and n == 7 and s.volume == pytest.approx(24) and s.is_valid


def test_faults_names_an_open_shell_and_passes_a_sound_solid():
    b = bd.Solid.make_box(1, 2, 3)
    assert KX.faults(b) == []
    assert any("closed" in q for q in KX.faults(bd.Shell(list(b.faces())[:5])))


def test_first_broken_finds_the_step_that_broke_it(monkeypatch):
    monkeypatch.setattr(KX, "sound_file", lambda body, fine=False: [body] if body == "bad" else [])
    for k in range(6):
        assert KX.first_broken([(f"f{i}", "good" if i < k else "bad") for i in range(6)])[0] == f"f{k}"


def test_the_written_file_is_what_is_judged(tmp_path, monkeypatch):
    """a file that reads back broken fails the run although the solid in memory is sound, and the feature is named"""
    from phlasma.cad.verbs import VERBS
    from phlasma.core.jobs import run_verb
    n = [0]

    def gate(step, fine=True, real=KX.gate):
        s = real(step)[0]
        n[0] += 1
        return s, ["a face takes no mesh"] if s.volume < 24000 - 1 else []
    monkeypatch.setattr(KX, "gate", gate)
    hole = {"id": "h", "type": "cylinder", "base": [20, 15, -1], "axis": "+z", "d": 8, "length": 30, "mode": "cut"}
    r = run_verb("cad", "feature_tree", VERBS["feature_tree"], {"features": [BOX, hole, {**hole, "id": "h2", "base": [8, 8, -1], "d": 4}]}, str(tmp_path), echo=False)
    assert r["status"] == "check_failed" and r["checks"]["solid"]["broken_by"] == "h"


def test_intersect_volume_and_the_two_empty_cases():
    wedge = {"id": "w", "type": "prism", "normal": "y", "points": [[0, 0], [40, 0], [0, 20]], "from": -1, "depth": 40, "mode": "intersect"}
    for fast in (False, True):
        r = build(BOX, wedge, fast=fast)
        assert r["ok"] and r["solid"].volume == pytest.approx(40 * 20 / 2 * 30)
    far = {"id": "c", "type": "cylinder", "base": [200, 0, 0], "axis": "+z", "d": 5, "length": 5, "mode": "intersect"}
    assert "share nothing" in build(BOX, far)["error"]
    assert "does nothing" in build(BOX, {"id": "c", "type": "box", "min": [-1, -1, -1], "size": [90, 90, 90], "mode": "intersect"})["error"]
    assert "needs a body before" in build({**BOX, "mode": "intersect"})["error"]


@pytest.mark.parametrize("rx, ry, deg", [(12, 5, 0), (5, 12, 0), (9, 4, 37)])
def test_ellipse_areas_moments_and_halves(rx, ry, deg):
    from phlasma.cad import features_ext as X
    a = math.radians(deg)
    s = K.Sketch()
    s.point("c", 30, 7)
    s.ellipse("e", "c", rx, ry, deg)
    A, mx, my = X.moments(X.chain(s, ["e"], True))
    assert (A, mx, my) == pytest.approx((math.pi * rx * ry, math.pi * rx * ry * 30, math.pi * rx * ry * 7))
    s.point("p", 30 + rx * math.cos(a), 7 + rx * math.sin(a))
    s.point("q", 30 - rx * math.cos(a), 7 - rx * math.sin(a))
    s.ellipse_arc("u", "e", "p", "q")
    s.line("l", "p", "q")
    A, mx, my = X.moments(X.chain(s, ["u", "l"], True))
    d = 4 * ry / (3 * math.pi)          # centroid of a half ellipse from its straight side
    assert A == pytest.approx(math.pi * rx * ry / 2)
    assert (mx / A, my / A) == pytest.approx((30 - d * math.sin(a), 7 + d * math.cos(a)))
    assert X.face(X.chain(s, ["u", "l"], True)).area == pytest.approx(A)


def test_an_ellipse_is_turned_and_not_drafted():
    s = {"id": "s", "type": "sketch", "points": {"c": [20, 0], "o": [0, 0], "z": [0, 5]}, "lines": {"ax": ["o", "z"]}, "ellipses": {"e": ["c", 6, 3, 0]}, "constraints": [{"type": "fix", "p": p} for p in "coz"]}
    r = build(s, {"id": "ring", "type": "revolve", "sketch": "s", "outer": ["e"], "axis": "ax"})
    assert r["ok"] and r["solid"].volume == pytest.approx(2 * math.pi * 20 * math.pi * 18)
    assert "offset ellipse is no ellipse" in build(s, {"id": "b", "type": "extrude", "sketch": "s", "outer": ["e"], "depth": 5, "draft_deg": 3})["error"]


@pytest.mark.parametrize("first", range(4))
@pytest.mark.parametrize("step", [1, -1])
def test_an_outline_may_begin_anywhere_and_run_either_way(first, step):
    s = {"id": "s", "type": "sketch", "points": {"a": [0, 0], "b": [40, 0], "c": [40, 20], "d": [0, 20], "m": [0, 10]}, "lines": {"l0": ["a", "b"], "l1": ["c", "b"], "l2": ["c", "d"]},
         "arcs": {"r": ["m", "d", "a"]}, "constraints": [{"type": "fix", "p": p} for p in "abcdm"]}
    names = [["l0", "l1", "l2", "r"][(first + step * i) % 4] for i in range(4)]
    r = build(s, {"id": "e", "type": "extrude", "sketch": "s", "outer": names, "depth": 2})
    assert r["ok"] and r["solid"].volume == pytest.approx(2 * (800 + 50 * math.pi))
    assert r["history"][0]["said_twice"]          # five fixed points and an arc say one thing twice; the history shows it


def test_touching_arcs_are_no_repeat():
    """a shared end of two touching arcs: found, fully constrained, and on the line of centres; the wrong kind of touching is refused"""
    for internal, c2 in ((False, 30.0), (True, 12.0)):
        s = K.Sketch()
        for n, p in {"c1": (0, 0), "c2": (c2, 0), "s": (0, -20), "t": (19.7, 1.1), "e": (c2, 30)}.items():
            s.point(n, *p)
        s.arc("a1", "c1", "s", "t")
        s.arc("a2", "c2", "e", "t") if not internal else s.arc("a2", "c2", "t", "e")
        for n in ("c1", "c2", "s"):
            s.fix(n)
        s.tangent_circles("a1", "a2", internal)
        s.vertical("c2", "e")
        r = s.solve()
        assert r["status"] == "fully_constrained", r
        assert s.get("t") == pytest.approx((20, 0), abs=1e-6)
        assert math.dist(s.get("c2"), s.get("e")) == pytest.approx(abs(c2 - 20))


def test_rounds_that_cannot_be_are_refused_with_a_place():
    slot = {"id": "s", "type": "prism", "normal": "z", "points": [[10, 10, 2], [30, 10, 2], [30, 20, 2], [10, 20, 2]], "from": 12, "depth": 20, "mode": "cut"}
    edge = {"id": "f", "type": "fillet", "edges": {"between": ["s", "b"]}}
    floor = {"id": "f", "type": "fillet_rest", "only": "concave", "r": 2.5}
    r = build(BOX, slot, floor)
    assert not r["ok"] and "curves more tightly than R2.5" in r["error"] and "12.0]" in r["error"]
    assert build(BOX, slot, {**floor, "r": 2.0})["ok"] and build(BOX, slot, {**edge, "r": 1.0})["ok"]
    r = build(BOX, {"id": "f", "type": "fillet", "edges": "all", "r": 11})
    assert not r["ok"] and "of 12 edges cannot take it, in the middle at [" in r["error"]


@needs_fork
def test_a_dying_fillet_is_reported_and_the_rest_is_done(monkeypatch):
    """the kernel is made to die whenever the edge at (20, 0, 0) is asked for: the ball does that one; with the ball refused too, the other eleven are rounded, and that one is left with its place"""
    real = bd.fillet

    def fatal(edges, r):
        if any(abs(e.center().X - 20) < 1e-6 and abs(e.center().Y) < 1e-6 and abs(e.center().Z) < 1e-6 for e in edges):
            os.kill(os.getpid(), signal.SIGSEGV)
        return real(edges, r)
    monkeypatch.setattr(bd, "fillet", fatal)
    r = build(BOX, {"id": "f", "type": "fillet_rest", "r": 1, "allow_left": True})
    row = r["history"][-1]
    assert r["ok"] and row["edges"] == 12 and "left" not in row and row["by_ball"] >= 1 and row["kernel_died"][0]["how"] == "the kernel crashed"
    assert r["solid"].volume == pytest.approx(real(bd.Box(40, 30, 20).edges(), 1).volume, rel=1e-6)

    def refuse(*a):
        raise BE.NoRoll("refused for this test")
    monkeypatch.setattr(BE, "roll", refuse)
    r = build(BOX, {"id": "f", "type": "fillet_rest", "r": 1, "allow_left": True})
    row = r["history"][-1]
    assert r["ok"] and row["edges"] == 11 and [q["at"] for q in row["left"]] == [[20.0, 0.0, 0.0]] and row["kernel_died"][0]["how"] == "the kernel crashed"
    r = build(BOX, {"id": "f", "type": "fillet_rest", "r": 1})
    assert not r["ok"] and "[20.0, 0.0, 0.0]" in r["error"] and "crashed" in r["error"]


def test_too_tight_reads_the_curvature_on_the_side_of_the_ball():
    boss = bd.Solid.make_cylinder(5, 10)
    rim = [x for x in F.select_edges(boss, {}, {})]
    assert len(rim) == 2 and all(R.too_tight(x, 5.2) and not R.too_tight(x, 5.0) for x in rim)
    pad = build({**BOX, "size": [40, 40, 5]}, {"id": "c", "type": "cylinder", "base": [20, 20, 5], "axis": "+z", "d": 10, "length": 10})["solid"]
    foot = [x for x in F.select_edges(pad, {}, {}) if x[0].geom_type.name == "CIRCLE" and abs(x[0].center().Z - 5) < 1e-6]
    assert len(foot) == 1 and not R.too_tight(foot[0], 50)          # outside a boss the ball rolls round it, however large


def test_nothing_left_is_put_to_points(monkeypatch):
    """the kernel has answered "no shared metal" for two bodies that share plenty: a point inside both settles it; a body really cut away stays gone"""
    from build123d import Box, Pos
    block, there, away = Box(20, 20, 20), Pos(8, 0, 0) * Box(10, 10, 10), Pos(40, 0, 0) * Box(10, 10, 10)
    assert not KX.gone(block, there) and KX.gone(block, away)
    monkeypatch.setattr(KX, "_raw", lambda *a: None)
    assert not KX.gone(block, there) and KX.gone(block, away)


def test_a_body_whose_inside_the_kernel_cannot_tell_is_seen(monkeypatch):
    """right volume, valid, meshes, and yet every later cut finds nothing in it: a point just behind a face must be inside"""
    from build123d import Box, Cylinder
    part = (Box(30, 20, 10) - Cylinder(4, 10)).solids()[0]
    assert not KX.lost(part)
    monkeypatch.setattr(KX, "inside", lambda shape, p: False)          # what the kernel answered for a bracket with 146 rounds
    assert KX.lost(part) and KX.settled(part) == (None, KX.LOST)


def test_a_round_bigger_than_the_wall_is_thick():
    """R18 inside a bracket of 6 mm plate: the back of the wall is nearer to the old corner than the round is"""
    from build123d import Box, Pos
    from phlasma.cad import rounds_ext as R
    import math
    s = Pos(3, 0, 30) * Box(6, 40, 60) + Pos(30, 0, 3) * Box(60, 40, 6)
    e = [x for x in s.edges() if abs((x @ .5).X - 6) < 1e-6 and abs((x @ .5).Z - 6) < 1e-6]
    new, _ = R.named(s, "fillet", e, 18.0)
    assert len(e) == 1 and abs(new.volume - s.volume - (1 - math.pi / 4) * 18 ** 2 * 40) < 1e-3
    gap = __import__("phlasma.cad.skin_ext", fromlist=["gap"]).gap
    xs = [x for x in F._edge_sides(s) if x[0].wrapped.IsSame(e[0].wrapped)]
    assert R._missed(s, xs, [], "fillet", 18.0, gap) and not R._missed(new, xs, [], "fillet", 18.0, gap)          # the untouched corner is still called missing
    assert R._missed(new, xs, [], "fillet", 14.0, gap)
