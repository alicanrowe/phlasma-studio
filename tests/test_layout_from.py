"""Front-view layouts from a garment job: flat assembly and projection of a (synthetic) drape state."""
import json

import numpy as np
import pytest
from shapely.geometry import LineString, Polygon

from phlasma.garment import pattern, place
from phlasma.garment.layout_from import layout_from_drape, layout_from_job, main, part_of

QUIET = dict(log=lambda *a, **k: None)
T, B, R = 20.0, -840.0, 285.0  # shoulder-neck height, hem, side seam of the front block


def _piece(name, pts, **kw):
    side = name[-1]
    f = -1.0 if side == "R" else 1.0
    base = kw.pop("base", name[:-2])
    return dict(name=name, base=base, side=side, points=[[f * x, y, 0] for x, y in pts], **kw)


def coat(**front_r):
    """A plain made-up double-breasted coat: both sides the same, lapels, stand + leaf, sleeve, pocket on the left only."""
    P, S = [], []
    for s in "LR":
        k = len(P)
        f = -1.0 if s == "R" else 1.0
        P += [_piece(f"back_{s}", [(0, 0), (0, B), (R, B), (R, -250), (220, -20), (100, T)]),
              _piece(f"front_{s}", [(450, T), (330, -20), (R, -250), (R, B), (610, B), (610, -350), (480, -10)],
                     base="front_main", **(front_r if s == "R" else {})),
              _piece(f"sleeve_{s}", [(0, 0), (80, -40), (170, -150), (150, -600), (-150, -600), (-170, -150), (-80, -40)]),
              _piece(f"collar_stand_{s}", [(0, 0), (102, 0), (144, 0), (144, 45), (0, 45)], neck_full_mm=230.0),
              _piece(f"collar_fall_{s}", [(0, 45), (144, 45), (180, -35), (0, -25)], neck_full_mm=230.0),
              _piece(f"lapel_{s}", [(480, -10), (610, -350), (680, -310), (590, -70)],
                     layer=2, fold=[[f * 480, -10], [f * 610, -350]])]

        def sew(a, la, b, lb, flip=True):
            S.append(dict(a=k + a, la=la, a0=0, a1=1, b=k + b, lb=lb, b0=1 if flip else 0, b1=0 if flip else 1, kind="closed"))
        sew(3, 0, 0, 5)  # stand - back neck
        sew(3, 1, 1, 6)  # stand - front neck
        sew(3, 3, 4, 0)  # stand top - leaf
        sew(1, 5, 5, 0)  # front roll line - lapel
        sew(0, 4, 1, 0)  # shoulder
        sew(0, 2, 1, 2)  # side
    P += [_piece("pocket_D_L", [(330, -340), (460, -340), (460, -470), (330, -470)], base="pocket", layer=1),
          _piece("pocket_flap_L", [(330, -295), (460, -295), (460, -335), (330, -335)], base="pocket", layer=2)]
    hw = [dict(piece="front_main", side="R", kind="zip", pts=[[590, -780], [590, -380]]),
          dict(piece="front_main", side="L", kind="zip", pts=[[350, -275], [440, -240]]),
          dict(piece="front_main", side="L", kind="zip", pts=[[490, -560], [490, -380]]),
          dict(piece="front_main", side="R", kind="zip", pts=[[380, -650], [430, -520]]),
          dict(piece="front_main", side="L", kind="snap", pts=[[395, -320]])]
    return dict(name="made-up coat", patterns=P, seams=S, hardware=hw)


def state(job, path, h=0.02):
    G = pattern.build(job, h=h, **QUIET)
    M = G["meshes"]
    np.savez(path, X=np.vstack(place.place(M, 50.0, **QUIET)), uv=np.vstack([m["uv"] for m in M]), pairs=G["pairs"],
             tris=np.vstack([m["tris"] + m["offset"] for m in M]),
             piece=np.concatenate([np.full(len(m["uv"]), i) for i, m in enumerate(M)]))
    return path


@pytest.fixture(scope="module")
def worn(tmp_path_factory):
    job = coat(overlap_ramp_mm=10.0)
    return layout_from_drape(job, state(job, tmp_path_factory.mktemp("s") / "garment_state.npz"))


def xy(lay, part):
    return np.array(lay["parts"][part]["pts"])


def check_schema(lay, pose):
    assert (lay["schema"], lay["view"], lay["pose"], lay["units"]) == ("garment-layout/1", "front", pose, "mm")
    json.dumps(lay)
    for name, p in lay["parts"].items():
        q = np.array(p["pts"])
        assert np.isfinite(q).all() and q.shape[1] == 2
        if p["type"] == "region":
            assert Polygon(q).is_valid and Polygon(q).area > 0, name
            assert not np.allclose(q[0], q[-1]), name
        else:
            assert len(q) == 1 if p["type"] == "point" else len(q) >= 2, name


# ------------------------------------------------------------------ flat
def test_flat_frame_and_parts():
    lay = layout_from_job(coat(overlap_ramp_mm=10.0))
    check_schema(lay, "flat")
    assert set(lay["parts"]) == {
        "silhouette", "body", "sleeve_wR", "sleeve_wL", "collar_leaf_wR", "collar_leaf_wL", "collar_stand", "neck_opening",
        "lapel_wR", "lapel_wL", "pocket", "pocket_flap", "hem_wR", "hem_wL", "zip_main_lower", "zip_chest_diag",
        "zip_chest_vert", "zip_hand_wR", "snap_flap"}
    # x = 570 - x_job for the wearer's left (picture right), -570 - x_job for the right
    assert xy(lay, "zip_main_lower") == pytest.approx(np.array([[20, -380], [20, -780]]), abs=0.01)
    assert xy(lay, "zip_chest_diag") == pytest.approx(np.array([[130, -240], [220, -275]]), abs=0.01)
    assert xy(lay, "zip_chest_vert") == pytest.approx(np.array([[80, -380], [80, -560]]), abs=0.01)
    assert xy(lay, "zip_hand_wR") == pytest.approx(np.array([[-140, -520], [-190, -650]]), abs=0.01)
    assert xy(lay, "snap_flap") == pytest.approx(np.array([[175, -320]]), abs=0.01)
    assert Polygon(xy(lay, "pocket")).bounds == pytest.approx((110, -470, 240, -295), abs=0.1)
    assert xy(lay, "silhouette")[:, 1].min() == pytest.approx(B, abs=0.1)


def test_flat_lapel_is_mirrored_and_top_front_hides_the_other():
    lay = layout_from_job(coat(overlap_ramp_mm=10.0))
    r, l = Polygon(xy(lay, "lapel_wR")), Polygon(xy(lay, "lapel_wL"))
    assert r.centroid.x < 0 < l.centroid.x  # turned back onto its own front
    assert r.area > l.area + 500  # the right front laps over
    assert r.intersection(l).area < 1.0
    other = coat(overlap_ramp_mm=10.0)
    other["patterns"][1]["overlap_ramp_mm"] = 20.0
    lay2 = layout_from_job(other)
    assert Polygon(xy(lay2, "lapel_wL")).area > Polygon(xy(lay2, "lapel_wR")).area + 500
    # V point: the roll lines cross on the centre line
    v = xy(lay, "neck_opening")
    k = np.argmin(v[:, 1])
    assert v[k] == pytest.approx([0, -10 - 340 * 90 / 130], abs=1.0)


def test_flat_hem_stops_where_the_front_edge_turns_vertical():
    job = coat(overlap_ramp_mm=10.0)
    c = np.array([530.0, B + 80.0])  # round the front corners, 80 mm radius
    arc = [(c[0] + 80 * np.cos(a), c[1] + 80 * np.sin(a)) for a in np.linspace(-np.pi / 2, 0, 41)]
    for p in job["patterns"]:
        if p["base"] == "front_main":
            f = -1 if p["side"] == "R" else 1
            q = p["points"]
            p["points"] = q[:4] + [[f * x, y, 2 if 0 < i < 40 else 0] for i, (x, y) in enumerate(arc)] + q[5:]
    for k in (1, 7):  # the arc adds one line to each front: renumber the seams after it
        for s in job["seams"]:
            for e, le in (("a", "la"), ("b", "lb")):
                if s[e] == k and s[le] >= 4:
                    s[le] += 1
    lay = layout_from_job(job)
    h = xy(lay, "hem_wR")
    assert h[0] == pytest.approx([-285, B], abs=0.01)  # side seam first
    assert h[-1, 0] == pytest.approx(40, abs=0.5) and B + 65 < h[-1, 1] <= B + 80.01


def test_flat_sleeve_is_half_the_tube_beside_the_body():
    lay = layout_from_job(coat(overlap_ramp_mm=10.0), sleeve_angle_deg=90.0)
    s = Polygon(xy(lay, "sleeve_wL"))
    # straight out: outer fold level with the shoulder point, cuff 600 mm out, half the 300 mm cuff girth high
    assert s.bounds[2] == pytest.approx(240 + 600, abs=0.5)
    cuff = s.intersection(LineString([(839, -500), (839, 200)]))
    assert cuff.length == pytest.approx(150, abs=1.0)
    lay = layout_from_job(coat(overlap_ramp_mm=10.0))
    s, b = (Polygon(xy(lay, k)) for k in ("sleeve_wL", "body"))
    assert s.distance(b) < 0.1 and s.area == pytest.approx(Polygon(xy(layout_from_job(coat(), sleeve_angle_deg=90.0), "sleeve_wL")).area, rel=0.01)


def test_girth_counts_front_and_back():
    lay = layout_from_job(coat())
    y, w = lay["girth_flat"][len(lay["girth_flat"]) // 2]
    got = Polygon(xy(lay, "body")).bounds
    job = coat()
    back = max(abs(q[0]) for p in job["patterns"] if p["base"] == "back" for q in p["points"])
    assert w == pytest.approx(((got[2] - got[0]) / 2 + back), abs=2.0) and -900 < y < -200


def test_flat_leaves_out_what_it_cannot_place():
    job = coat(overlap_ramp_mm=10.0)
    job["patterns"][-2]["points"] = [[x - 400, y, f] for x, y, f in job["patterns"][-2]["points"]]
    job["seams"] = []
    lay = layout_from_job(job)
    text = "\n".join(lay["notes"])
    assert not {"collar_stand", "collar_leaf_wL"} & set(lay["parts"])
    assert "pocket_D_L" in text and "collar L" in text
    job = coat()
    job["patterns"].append(_piece("mystery_L", [(300, -400), (350, -400), (350, -450)]))
    assert any("mystery_L" in n for n in layout_from_job(job)["notes"])


def test_neck_origin_shift():
    job = coat(overlap_ramp_mm=10.0)
    for p in job["patterns"]:
        for q in p["points"]:
            q[1] -= 8.0
        if "fold" in p:
            p["fold"] = [[x, y - 8.0] for x, y in p["fold"]]
    a, b = layout_from_job(job), layout_from_job(job, neck_origin=True)
    assert any("back-neck seam" in n for n in a["notes"])
    assert xy(b, "silhouette")[:, 1].min() - xy(a, "silhouette")[:, 1].min() == pytest.approx(8.0, abs=0.01)


# ------------------------------------------------------------------ names and hardware
def test_part_names_and_overrides():
    n = lambda name, **m: part_of(dict(name=name), m or None)
    assert [n(k) for k in ("front_L", "back_yoke_R", "sleeve_under_L", "collar_fall_L", "collar_leaf_R", "pocket_D_L",
                           "pocket_flap_L", "d_panel_L", "welt_R", "epaulette_L", "belt")] == [
        "front", "back", "sleeve", "collar_leaf", "collar_leaf", "pocket", "pocket_flap", "d_panel", "welt", "epaulette", None]
    assert part_of(dict(name="pocket_D_L"), {"pocket_D*": "d_panel"}) == "d_panel"
    assert part_of(dict(name="pocket_D_L"), {"pocket_D*": None}) is None
    with pytest.raises(ValueError):
        part_of(dict(name="a"), {"a": "nonsense"})
    lay = layout_from_job(coat(), parts_map={"pocket_D*": "d_panel"})
    assert Polygon(xy(lay, "d_panel")).bounds == pytest.approx((110, -470, 240, -340), abs=0.1)
    assert "pocket" not in lay["parts"]


def test_part_key_beats_geometry_and_main_zip_is_split_at_the_break():
    job = coat(overlap_ramp_mm=10.0)
    job["hardware"][1]["part"] = "zip_chest_vert"
    lay = layout_from_job(job)
    assert xy(lay, "zip_chest_vert")[0] == pytest.approx([130, -240], abs=0.01)
    assert "zip_chest_diag" not in lay["parts"]
    job = coat(overlap_ramp_mm=10.0)
    job["patterns"] = [p for p in job["patterns"] if not p["name"].startswith("lapel")]
    job["seams"] = []
    job["hardware"] = [dict(piece="front_main", side="R", kind="zip", pts=[[590, -780], [590, -350], [480, -60]])]
    lay = layout_from_job(job)
    low, up = xy(lay, "zip_main_lower"), xy(lay, "zip_main_upper_wR")
    assert low[0, 1] > low[-1, 1] and up[0, 1] < up[-1, 1]  # slider end first in both
    assert low[0, 1] == pytest.approx(up[0, 1], abs=8.0)


# ------------------------------------------------------------------ worn
def test_worn_sides_origin_and_parts(worn):
    check_schema(worn, "worn")
    need = {"silhouette", "body", "sleeve_wR", "sleeve_wL", "lapel_wR", "lapel_wL", "collar_leaf_wR", "collar_leaf_wL",
            "collar_stand", "neck_opening", "pocket", "pocket_flap", "hem_wR", "hem_wL", "zip_main_lower", "zip_chest_diag",
            "zip_chest_vert", "zip_hand_wR", "snap_flap"}
    assert need <= set(worn["parts"])
    for k in ("pocket", "sleeve_wL", "lapel_wL", "zip_chest_diag", "snap_flap"):  # the wearer's left is picture right
        assert xy(worn, k)[:, 0].mean() > 20, k
    for k in ("sleeve_wR", "lapel_wR", "zip_hand_wR"):
        assert xy(worn, k)[:, 0].mean() < -20, k
    # unsewn placement: back neck at NAPE_Z, stand 12 mm above it, origin at their mean
    assert xy(worn, "silhouette")[:, 1].min() == pytest.approx(B - 6.0, abs=1.0)
    assert xy(worn, "zip_main_lower")[[0, -1], 1] == pytest.approx([-386, -786], abs=1.0)


def _flat_state(path, polys, ang=0.0):
    """Flat sheets facing the camera: [(outline in mm, depth in mm)], turned by ang degrees in the picture plane."""
    X, UV, TR, PI, n = [], [], [], [], 0
    c, s = np.cos(np.radians(ang)), np.sin(np.radians(ang))
    for i, (M, dep) in enumerate(polys):
        uv = M["uv"]
        p = np.c_[uv[:, 0] * c - uv[:, 1] * s, uv[:, 0] * s + uv[:, 1] * c]
        X.append(np.c_[p[:, 0], np.full(len(p), dep / 1000.0), p[:, 1]])
        UV.append(uv)
        TR.append(M["tris"] + n)
        PI.append(np.full(len(uv), i))
        n += len(uv)
    np.savez(path, X=np.vstack(X), uv=np.vstack(UV), tris=np.vstack(TR), piece=np.concatenate(PI))
    return path


def _rough(pts, a, b, trim=6.0):
    """Peak distance from the true line a-b of the outline points that belong to it, and how many there are."""
    t = (b - a) / np.linalg.norm(b - a)
    q = np.asarray(pts) - a
    s, d = q @ t, q @ np.array([-t[1], t[0]])
    near = (s > trim) & (s < np.linalg.norm(b - a) - trim) & (np.abs(d) < 3.0)
    return np.abs(d[near]).max(), int(near.sum())


@pytest.mark.parametrize("ang", [0.0, 1.0, 7.3, 31.0, 45.0])
def test_straight_edges_come_out_straight(tmp_path, ang):
    """Both kinds of edge: cloth against nothing, and a near sheet over a far one. Roughness must be < 0.3 mm peak."""
    far = [(-10, 0), (-10, -300), (290, -300), (290, 0)]
    near = [(60, -60), (60, -200), (200, -200), (200, -60)]
    job = dict(name="sheets", patterns=[dict(name="back_L", base="back", side="L", points=[[x, y, 0] for x, y in far]),
                                        dict(name="pocket_L", base="pocket", side="L", points=[[x, y, 0] for x, y in near])])
    M = pattern.build(job, h=0.013, **QUIET)["meshes"]
    k = np.argmin(np.linalg.norm(M[0]["uv"] - [0, 0], axis=1))
    M[0]["uv"][k] = [0.0, 0.0]  # the centre-back neck point
    lay = layout_from_drape(job, _flat_state(tmp_path / "s.npz", [(M[0], 0.0), (M[1], 5.0)], ang))
    c, s = np.cos(np.radians(ang)), np.sin(np.radians(ang))
    turn = lambda p: np.array([-(p[0] * c - p[1] * s), p[0] * s + p[1] * c])  # picture x = -X
    for name, poly in (("silhouette", far), ("pocket", near)):
        got = LineString(np.r_[xy(lay, name), xy(lay, name)[:1]]).segmentize(0.5)
        for i in range(4):
            r, n = _rough(np.array(got.coords), turn(poly[i]), turn(poly[(i + 1) % 4]))
            assert n > 100 and r < 0.2, (name, i, r)  # cell / 6 by construction


def test_worn_hardware_lands_where_the_cloth_went(tmp_path):
    """On a sheet turned 20 deg, points between mesh vertices must land exactly (barycentric, not nearest vertex)."""
    job = dict(name="sheet", patterns=[dict(name="back_L", base="back", side="L",
                                            points=[[0, 0, 0], [0, -300, 0], [300, -300, 0], [300, 0, 0]])],
               hardware=[dict(piece="back", side="L", kind="zip", part="zip_chest_vert", pts=[[103, -51], [111, -207]]),
                         dict(piece="back", side="L", kind="snap", part="snap_lapel", pts=[[77, -33]])])
    M = pattern.build(job, h=0.03, **QUIET)["meshes"]
    lay = layout_from_drape(job, _flat_state(tmp_path / "s.npz", [(M[0], 0.0)], 20.0))
    c, s = np.cos(np.radians(20)), np.sin(np.radians(20))
    want = [[-(x * c - y * s), x * s + y * c] for x, y in ((103, -51), (111, -207), (77, -33))]
    assert xy(lay, "zip_chest_vert")[[0, -1]] == pytest.approx(np.array(want[:2]), abs=0.01)
    assert xy(lay, "snap_lapel_wL") == pytest.approx(np.array(want[2:]), abs=0.01)


def test_hidden_cloth_and_hardware_are_left_out(tmp_path):
    sq = lambda x0, y0, x1, y1: [[x0, y0, 0], [x0, y1, 0], [x1, y1, 0], [x1, y0, 0]]
    job = dict(name="sheets", patterns=[dict(name="back_L", base="back", side="L", points=sq(0, -300, 300, 0)),
                                        dict(name="welt_L", base="welt", side="L", points=sq(100, -200, 150, -150)),
                                        dict(name="sleeve_L", base="sleeve", side="L", points=sq(80, -250, 200, -100))],
               hardware=[dict(piece="welt", side="L", kind="zip", part="zip_chest_vert", pts=[[120, -160], [120, -190]])])
    M = pattern.build(job, h=0.015, **QUIET)["meshes"]
    lay = layout_from_drape(job, _flat_state(tmp_path / "s.npz", [(M[0], 0.0), (M[1], 5.0), (M[2], 40.0)]))
    assert "welt_wL" not in lay["parts"] and "zip_chest_vert" not in lay["parts"]
    assert sum("left out" in n for n in lay["notes"]) >= 2
    with pytest.raises(ValueError):
        layout_from_drape(dict(job, patterns=job["patterns"][:1]), tmp_path / "s.npz")


def test_command_line(tmp_path):
    (tmp_path / "j.json").write_text(json.dumps(coat()))
    main([str(tmp_path / "j.json"), "--out", str(tmp_path / "l.json")])
    check_schema(json.loads((tmp_path / "l.json").read_text()), "flat")
