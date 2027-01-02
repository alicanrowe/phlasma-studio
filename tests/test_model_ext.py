"""shell, draft, sweep, smooth loft, fillet_rest, pattern_group and mirror in feature_tree: closed forms, and each check against a solid the kernel could have returned by mistake."""
import math

import pytest

bd = pytest.importorskip("build123d")
import numpy as np  # noqa: E402

from phlasma.cad import features as F  # noqa: E402
from phlasma.cad import groups_ext, rounds_ext, skin_ext, sweep_ext  # noqa: E402
from phlasma.cad._occ import write_stl  # noqa: E402
from phlasma.cad.features_ext import ExtError  # noqa: E402
from tests.breakit.cases_model3 import PLATE, POST, disc, loop, rounded  # noqa: E402

PI = math.pi
SIDES = ["l0", "l1", "l2", "l3"]
BLOCK = {"id": "b", "type": "box", "min": [0, 0, 0], "size": [80, 50, 30]}


def build(*feats, **params):
    r = F.build({"params": params, "features": list(feats)})
    return r["solid"] if r["ok"] else r["error"]


def refused(words, *feats):
    r = build(*feats)
    assert isinstance(r, str) and words in r, r


# ---- shell
def test_shell_thickness_may_be_a_parameter_and_walls_differ():
    s = build(BLOCK, {"id": "s", "type": "shell", "t": "w", "open": [{"normal": "+z"}], "walls": [{"face": {"normal": "-x"}, "t": "2*w"}]}, w=2)
    assert s.volume == pytest.approx(120000 - 74 * 46 * 28, rel=1e-9)


def test_closed_hollow():
    assert build(BLOCK, {"id": "s", "type": "shell", "t": 2, "open": []}).volume == pytest.approx(120000 - 76 * 46 * 26, rel=1e-9)


def test_shell_open_at_a_face_named_from_the_sketch():
    b = [loop("k", [(0, 0), (80, 0), (80, 50), (0, 50)]), {"id": "b", "type": "extrude", "sketch": "k", "outer": SIDES, "depth": 30}]
    s = build(*b, {"id": "s", "type": "shell", "t": 2, "open": [{"of": "b", "lines": ["l1"]}]})
    assert s.volume == pytest.approx(120000 - 78 * 46 * 26, rel=1e-9)
    assert not skin_ext.gap((80, 25, 15), s)[0] < 1          # x = 80 is the open side


@pytest.mark.parametrize("box, at, words", [((77, 46, 28), (0, 0, 1), "thick"), ((76, 46, 28), (.5, 0, 1), "thick"), ((76, 46, 27.5), (0, 0, 1.25), "metal"), ((10, 10, 2), (0, 0, 14), "nothing was hollowed")])
def test_a_wrong_hollow_from_the_kernel_is_refused(box, at, words):
    b = bd.Box(80, 50, 30).solid()
    faces = list(b.faces())
    top = skin_ext._index(faces, skin_ext.named_faces(b, {"normal": "+z"}, {}, {}))
    with pytest.raises(ExtError, match=words):
        skin_ext._walls(b, faces, {i: 2.0 for i in range(6) if i not in top}, set(top), (b - bd.Pos(*at) * bd.Box(*box)).solid(), 1e-4)


def test_shell_refusals():
    refused("must list the faces", BLOCK, {"id": "s", "type": "shell", "t": 2})
    refused("no face of the body", BLOCK, {"id": "s", "type": "shell", "t": 2, "open": [{"normal": "+z", "offset": 29}]})
    refused("unknown key", BLOCK, {"id": "s", "type": "shell", "t": 2, "open": [], "thickness": 3})
    refused("no body", {"id": "s", "type": "shell", "t": 2, "open": []})


# ---- draft
def test_draft_by_side():
    a, b = math.tan(math.radians(2)), math.tan(math.radians(30))
    s = build(loop("k", [(0, 0), (40, 0), (40, 20), (0, 20)]), {"id": "b", "type": "extrude", "sketch": "k", "outer": SIDES, "depth": 10, "draft_deg": {"*": 2, "l3": 30}})
    want = sum((40 - z * (a + b)) * (20 - 2 * z * a) * w for z, w in zip(10 * sweep_ext.GX, 10 * sweep_ext.GW))
    assert s.volume == pytest.approx(want, rel=1e-9)
    refused("not in it", loop("k", [(0, 0), (40, 0), (40, 20), (0, 20)]), {"id": "b", "type": "extrude", "sketch": "k", "outer": SIDES, "depth": 10, "draft_deg": {"l9": 2}})


@pytest.mark.parametrize("deg", [4, -4])
def test_draft_of_an_arc_with_sharp_ends_grows_or_shrinks(deg):
    y = math.sqrt(375)
    seg = lambda e: (20 - e) ** 2 * math.acos((5 + e) / (20 - e)) - (5 + e) * math.sqrt((20 - e) ** 2 - (5 + e) ** 2)
    s = build(loop("k", [(5, y), (5, -y)], arcs={1: (0, 0)}), {"id": "b", "type": "extrude", "sketch": "k", "outer": ["l0", "a1"], "depth": 8, "draft_deg": deg})
    assert s.volume == pytest.approx(sum(seg(z * math.tan(math.radians(deg))) * w for z, w in zip(8 * sweep_ext.GX, 8 * sweep_ext.GW)), rel=1e-8)


def test_draft_that_came_out_elsewhere_is_refused(monkeypatch):
    b = bd.Box(80, 50, 30).solid()
    face = skin_ext.named_faces(b, {"normal": "+x"}, {}, {})
    real = skin_ext.occ
    M = real("BRepOffsetAPI")

    class Doubled(M.BRepOffsetAPI_DraftAngle):
        def Add(self, f, d, a, p, flag):
            super().Add(f, d, 2 * a, p, flag)
    monkeypatch.setattr(skin_ext, "occ", lambda n: type("M", (), {"BRepOffsetAPI_DraftAngle": Doubled}) if n == "BRepOffsetAPI" else real(n))
    Z = np.array([0, 0, 1.0])
    with pytest.raises(ExtError, match="draft 3"):
        skin_ext.draft(b, face, 3, (Z, -15.0), Z)


def test_draft_of_a_face_that_already_leans_is_refused():
    k = loop("k", [(0, 0), (40, 0), (40, 20), (0, 20)])
    refused("not a flat or round wall", k, {"id": "b", "type": "extrude", "sketch": "k", "outer": SIDES, "depth": 10, "draft_deg": 5}, {"id": "d", "type": "draft", "faces": [{"of": "b", "lines": ["l0"]}], "deg": 3,
            "neutral": {"normal": "+z", "offset": 0}})


# ---- sweep
def test_sweep_in_space_with_bends():
    pts = [[0, 0, 0], [50, 0, 0, 12], [50, 40, 0, 8], [50, 40, 30]]
    s = build({**disc("k", 3, 0), "plane": "YZ"}, {"id": "w", "type": "sweep", "sketch": "k", "circle": "o", "path": {"points": pts}})
    assert s.volume == pytest.approx(9 * PI * (38 + 6 * PI + 20 + 4 * PI + 22), rel=1e-9)
    assert skin_ext.gap((50, 40, 30), s)[0] < 1e-6


def test_a_swept_groove_is_cut():
    s = build({"id": "b", "type": "box", "min": [0, -20, -10], "size": [60, 40, 10]}, loop("k", [(-2, -3), (2, -3), (2, 1), (-2, 1)], "YZ"),
              {"id": "w", "type": "sweep", "sketch": "k", "outer": SIDES, "mode": "cut", "path": {"points": [[0, 0, 0], [60, 0, 0]]}})
    assert s.volume == pytest.approx(24000 - 4 * 3 * 60, rel=1e-9)


def test_sweep_refusals():
    k = {**disc("k", 3, 0), "plane": "YZ"}
    w = {"id": "w", "type": "sweep", "sketch": "k", "circle": "o"}
    refused("more than its length", k, {**w, "path": {"points": [[0, 0, 0], [10, 0, 0, 20], [10, 30, 0]]}})
    refused("must start in the profile's plane", k, {**w, "path": {"points": [[5, 0, 0], [50, 0, 0]]}})
    refused("path is", k, {**w, "path": [[5, 0, 0], [50, 0, 0]]})


# ---- loft
def test_loft_through_three_sections_passes_the_middle_one():
    s = build(disc("a", 30, 0), disc("m", 18, 25), disc("b", 24, 60), {"id": "l", "type": "loft", "smooth": True, "tangent": ["start"], "sections": [{"sketch": q, "circle": "o"} for q in "amb"]})
    cut = s.intersect(bd.Plane.XY.offset(25))
    assert sum(f.area for c in (cut if isinstance(cut, (list, tuple)) else [cut]) for f in c.faces()) == pytest.approx(PI * 18 ** 2, rel=1e-4)
    low = [f for f in s.faces() if f.geom_type.name != "PLANE" and f.bounding_box().min.Z < 1]
    assert all(abs(f.normal_at(bd.Vector(30 * math.cos(1), 30 * math.sin(1), 0)).Z) < 1e-4 for f in low if skin_ext.gap((30 * math.cos(1), 30 * math.sin(1), 0), f)[0] < 1e-6)          # square to the plane there


def test_loft_side_k_is_the_kth_line_named():
    a, b = loop("a", [(-20, -20), (20, -20), (20, 20), (-20, 20)]), loop("b", [(10, 10), (-10, 10), (-10, -10), (10, -10)], offset=30)
    sec = lambda names: [{"sketch": "a", "outer": SIDES}, {"sketch": "b", "outer": names}]
    s = build(a, b, {"id": "l", "type": "loft", "smooth": True, "sections": sec(["l2", "l3", "l0", "l1"])})
    assert s.volume == pytest.approx(30 / 3 * (1600 + 800 + 400), rel=1e-6)          # no tangent asked for: the plain frustum
    refused("sides cross", a, b, {"id": "l", "type": "loft", "smooth": True, "sections": sec(SIDES)})


# ---- every edge
def test_fillet_rest_names_what_it_leaves_and_keeps_the_exceptions():
    f = {"id": "r", "type": "fillet_rest", "r": 2, "except": [{"at": [40, 0, 30]}, {"face": {"normal": "-z"}}]}
    r = F.build({"features": [BLOCK, f]})
    assert r["ok"] and r["history"][-1]["edges"] == 7 and r["history"][-1]["excepted"] == 5
    assert skin_ext.gap((40, 0, 30), r["solid"])[0] < 1e-6 and skin_ext.gap((40, 50, 30), r["solid"])[0] == pytest.approx(2 * (math.sqrt(2) - 1), rel=1e-6)
    refused("nothing to leave out", BLOCK, {**f, "except": [{"at": [40, 1, 30]}]})


def test_a_fillet_of_the_wrong_size_is_not_taken():
    b = bd.Box(80, 50, 30).solid()
    xs = F.select_edges(b, {}, {})
    assert not rounds_ext._missed(bd.fillet(b.edges(), 2), xs, [], "fillet", 2, skin_ext.gap)
    assert len(rounds_ext._missed(bd.fillet(b.edges(), 2.5), xs, [], "fillet", 2, skin_ext.gap)) == 12
    assert len(rounds_ext._missed(bd.fillet(b.edges()[:4], 2), xs, [], "fillet", 2, skin_ext.gap)) >= 8


# ---- groups
def test_group_round_an_axis_and_mirror_of_all():
    hub = {"id": "h", "type": "cylinder", "base": [0, 0, 0], "axis": "+z", "d": 80, "length": 10}
    pin = [{"id": "p", "type": "cylinder", "base": [30, 0, 10], "axis": "+z", "d": 8, "length": 12}, {"id": "q", "type": "hole_at", "at": [30, 0, 22], "axis": "-z", "d": 3, "through": True}]
    s = build(hub, *pin, {"id": "g", "type": "pattern_group", "of": ["p", "q"], "axis": "z", "at": [0, 0, 0], "count": 5})
    assert s.volume == pytest.approx(PI * 16000 + 5 * PI * (16 * 12 - 2.25 * 22), rel=1e-9)
    half = build(BLOCK, *pin, {"id": "g", "type": "pattern_group", "of": ["p", "q"], "axis": "z", "at": [30, 20, 0], "count": 3, "angle_deg": 90})
    assert isinstance(half, str)          # the third copy leaves the block
    s = build(BLOCK, {"id": "c", "type": "hole_at", "at": [20, 20, 30], "axis": "-z", "d": 6, "depth": 10}, {"id": "m", "type": "mirror", "of": "all", "plane": "x", "at": 80})
    assert s.volume == pytest.approx(2 * (120000 - 90 * PI), rel=1e-9) and s.bounding_box().size.X == pytest.approx(160)


def test_group_refusals():
    g = {"id": "g", "type": "pattern_group", "of": ["post", "bore"], "count": 2, "step": [5, 0, 0]}
    refused("overlaps another copy", PLATE, *POST, g)
    refused("no earlier solid features", PLATE, *POST, {**g, "of": ["nope"]})
    refused("holds the first body", PLATE, *POST, {**g, "of": ["body"]})
    refused("at least 2", PLATE, *POST, {**g, "count": 1})


def test_group_in_a_fast_build_gives_the_same_part():
    job = {"features": [PLATE, *POST, {"id": "g", "type": "pattern_group", "of": ["post", "bore"], "count": 3, "step": [30, 0, 0]}]}
    a, b = F.build(job), F.build(job, fast=True)
    assert a["ok"] and b["ok"] and a["solid"].volume == pytest.approx(b["solid"].volume, rel=1e-12)


def test_a_copy_in_the_wrong_place_is_refused(monkeypatch):
    real = groups_ext.moves
    monkeypatch.setattr(groups_ext, "moves", lambda f, a: [(n, lambda s, g=g: g(s).moved(bd.Pos(0, 1, 0)), to) for n, g, to in real(f, a)])
    refused("differs from the original", PLATE, *POST, {"id": "g", "type": "pattern_group", "of": ["post", "bore"], "count": 2, "step": [30, 0, 0]})


# ---- STL
@pytest.mark.parametrize("r", [.5, 1, 4])
def test_block_with_every_edge_rounded_has_a_closed_stl(tmp_path, r):
    import trimesh
    s = bd.fillet(bd.Box(80, 50, 10).edges(), r)
    assert write_stl(s, tmp_path / "b.stl").is_watertight
    m = trimesh.load_mesh(tmp_path / "b.stl")          # the file itself, not the mesh in memory
    assert m.is_watertight and m.volume == pytest.approx(rounded(80, 50, 10, r), rel=2e-3)


def test_an_open_stl_stays_open(tmp_path):
    b = bd.fillet(bd.Box(80, 50, 10).edges(), 1)
    flat = max(b.faces(), key=lambda f: f.area)
    assert not write_stl(bd.Shell([f for f in b.faces() if not f.wrapped.IsSame(flat.wrapped)]), tmp_path / "o.stl").is_watertight
