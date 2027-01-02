"""`garment cut_pieces` on invented pieces: a plain two-panel tunic whose front is too long for the bed."""
import copy
import json

import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon

from phlasma.garment import cutready as c


def piece(name, edges, **k):
    """edges: [(name, [points from its start, its end left out])]"""
    return dict(name=name, base=name, points=[[x, y, int(i > 0)] for _, e in edges for i, (x, y) in enumerate(e)], line_names=[n for n, _ in edges], **{"side": "L", "kind": "shell", **k})


def tunic(tall=940.0):
    """front: opening at x=0. back: folded at x=0, its shoulder as long as the front's but 180 lower, so only the front is too long. All counter-clockwise, right side up."""
    t = tall
    front = piece("front", [("hem", [(0, 0), (150, -4)]), ("side", [(300, 0)]), ("armhole", [(300, t - 300), (265, t - 200), (262, t - 120)]), ("shoulder", [(270, t - 60)]), ("neck", [(90, t), (70, t - 180)]), ("edge", [(0, t - 240)])])
    back = piece("back", [("hem", [(-300, 0)]), ("fold", [(0, 0)]), ("neck", [(0, t - 200)]), ("shoulder", [(-90, t - 180)]), ("armhole", [(-270, t - 240), (-262, t - 270)]), ("side", [(-300, t - 300)])])
    sleeve = piece("sleeve", [("bottom", [(0, 0)]), ("under_b", [(240, 0)]), ("cap/cap_b", [(260, 400), (205, 530)]), ("cap/cap_f", [(130, 605), (55, 530)]), ("under_f", [(0, 400)])])
    tab = piece("tab", [("", [(0, 0)]), ("", [(40, 0)]), ("", [(40, 20)]), ("", [(0, 20)])], kind="trim")
    back_arm, cap = (LineString(q).length for q in ([(300, 0), (262, 30), (270, 60)], [(260, 400), (205, 530), (130, 605)]))
    s = lambda a, la, b, lb, kind="plain", r=(1., 0.): dict(a=a, la=la, a0=0., a1=1., b=b, lb=lb, b0=r[0], b1=r[1], kind=kind)  # noqa: E731
    return dict(name="tunic", patterns=[front, back, sleeve, tab], seams=[s(0, 1, 1, 5), s(0, 3, 1, 3), s(2, 1, 2, 4), s(0, 2, 2, 3, "armhole"), s(1, 4, 2, 2, "armhole", r=(back_arm / cap, 0.))],
                cut={"finish": [["back", "fold", "plain"], ["*", "neck", "collar"], ["*", "shoulder.neck", "collar"]]})


MOVE = [{"from": ["front"], "edge": "shoulder", "max_mm": {"neck": 120, "armhole": 30}, "why": "test"}]


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    d = tmp_path_factory.mktemp("cut")
    j = tunic()
    j["cut"]["move_seam"] = MOVE
    return c.cut_pieces(j, str(d), log=lambda *a: None), d


def by(r, n):
    return next(p for p in r["pieces"] if p["name"] == n)


def test_everything_passes_and_nothing_is_released(cut):
    r, d = cut
    assert {k: v["problems"] for k, v in r["checks"].items() if not v["pass"]} == {}
    assert "DO NOT CUT" in json.load(open(d / "cut_pieces.json"))["note"] and c.laser_job(r)["test_only"] is True


def test_allowance_follows_the_seam(cut):
    r, _ = cut
    f = by(r, "front")
    assert f["allowance"]["side"] == ("plain", 10.0) and f["allowance"]["edge"] == ("enclosed", 10.0) and f["allowance"]["hem"] == ("faced hem", 10.0)
    assert by(r, "sleeve")["allowance"]["bottom"] == ("turned cuff", 30.0)
    assert all(a == 0 for _, a in by(r, "tab")["allowance"].values()) and np.ptp(by(r, "tab")["outline"][:, 0]) == pytest.approx(40)
    e = r["garment"].parts["front"].edges["edge"]
    assert LineString(f["outline"]).distance(Point(e.mean(0))) == pytest.approx(10, abs=.01)


def test_long_front_is_shortened_at_the_shoulder_only(cut):
    r, _ = cut
    m = r["too_long"]["front"]
    assert not m["before"]["fits"] and m["after"]["fits"] and m["moved"]["old_edges_misfit_mm"] < .01
    assert m["pass_through"]["possible"] and m["pass_through"]["hide_length_mm"] > 1100
    net, old = c.from_job(r["job"]), c.from_job(tunic())
    assert sum(net.parts[n].polygon().area for n in ("front", "back")) == pytest.approx(sum(old.parts[n].polygon().area for n in ("front", "back")), rel=1e-4)
    assert net.parts["back"].polygon().is_valid and net.parts["front"].polygon().is_valid
    s = next(s for s in net.seams if s.ea == "shoulder")
    assert net.parts["front"].length("shoulder") == pytest.approx(net.parts["back"].length(s.eb), abs=.01)


def test_seams_on_the_cut_edges_follow_the_moved_strip():
    g = c.from_job(tunic())
    L = g.parts["front"].length("armhole")
    c.move_seam(g, "front", "shoulder", 50.0, 20.0)
    n = [s for s in g.seams if s.kind == "armhole" and s.eb == "cap_f"]
    assert {(s.a, s.ea) for s in n} == {("front", "armhole"), ("back", "shoulder.armhole")}
    assert sum(abs(s.a1 - s.a0) * g.parts[s.a].length(s.ea) for s in n) == pytest.approx(L, abs=.05)
    k = sorted((min(s.b0, s.b1), max(s.b0, s.b1)) for s in n)
    assert k[0][0] == 0 and k[-1][1] == 1 and k[0][1] == pytest.approx(k[1][0])


def test_notches_match_and_do_not_read_the_same_both_ways():
    for L in (30, 100, 250, 800):
        m = [(round(f, 3), n) for f, n in c.marks_of(L)]
        assert m and m != [(round(1 - f, 3), n) for f, n in m[::-1]]
    assert c.marks_of(20) == []


def test_read_back_finds_a_moved_notch_and_a_thin_allowance(cut):
    import ezdxf
    r, d = cut
    i = next(i for i, p in enumerate(r["pieces"]) if p["name"] == "back")
    for how in ("slide", "thin"):
        doc = ezdxf.readfile(d / "cut_pieces.dxf")
        e = doc.modelspace().query('LWPOLYLINE[layer=="CUT"]')[i]
        P = np.array([(a, b) for a, b, *_ in e.get_points()])
        side = r["garment"].parts["back"].edges["side"] + r["pieces"][i]["sheet_offset"]
        near = np.array([LineString(side).distance(Point(p)) for p in P])
        k = near < 10.5
        P[k] += [0, 5] if how == "slide" else [2, 0]
        if how == "slide":
            P[(near > 9.5) & k & ((P[:, 1] < side[:, 1].min()) | (P[:, 1] > side[:, 1].max()))] -= [0, 5]
        e.set_points(P.tolist(), format="xy")
        (d / how).mkdir()
        doc.saveas(d / how / "cut_pieces.dxf")
        assert not c.read_back(str(d / how), r)["pass"], how


def test_facing_is_a_mirrored_strip_with_the_same_edge(cut):
    r, _ = cut
    g = r["garment"]
    f, q = g.parts["front"], g.parts["front_facing"]
    assert np.allclose(np.sort(q.edges["edge"][:, 0]), np.sort(-f.edges["edge"][:, 0])) and q.length("edge") == pytest.approx(f.length("edge"))
    assert q.polygon().bounds[0] == pytest.approx(-80, abs=.5)
    assert f.polygon().exterior.is_ccw != q.polygon().exterior.is_ccw
    assert {s.b for s in g.seams if s.kind == "facing" and s.a == "front"} == {"front_facing", "front_hem_facing"}


def test_a_piece_drawn_as_its_mirror_image_is_refused():
    j = tunic()
    p = j["patterns"][2]
    for s in j["seams"]:                                        # the sleeve flipped over, its edges still listed counter-clockwise
        for a, l, u, v in (("a", "la", "a0", "a1"), ("b", "lb", "b0", "b1")):
            if s[a] == 2:
                s[l], s[u], s[v] = (5 - s[l]) % 5, 1 - s[u], 1 - s[v]
    E = [[q[:2] for q in p["points"]][a:b] for a, b in ((0, 1), (1, 2), (2, 4), (4, 6), (6, 7))]
    ring = [q for e in E for q in e] + [E[0][0]]
    at = [0, 1, 2, 4, 6, 7]
    names = p["line_names"]
    edges = [(names[i], [(-x, y) for x, y in ring[at[i]:at[i + 1] + 1][::-1][:-1]]) for i in (0, 4, 3, 2, 1)]
    j["patterns"][2] = piece("sleeve", edges)
    with pytest.raises(ValueError, match="mirror image.*sleeve"):
        c.cut_pieces(j)


def test_an_edge_nobody_planned_is_an_error():
    j = tunic()
    del j["cut"]
    with pytest.raises(ValueError, match="back.fold"):
        c.cut_pieces(j)


def test_too_long_without_a_seam_to_move_is_reported():
    r = c.cut_pieces(tunic())
    assert not r["checks"]["fits_the_bed"]["pass"] and "after" not in r["too_long"]["front"] and r["too_long"]["front"]["pass_through"]["possible"]


def test_split_edge_names_are_joined_again():
    j = tunic(800.0)
    p = j["patterns"][0]
    k = next(i for i, q in enumerate(p["points"]) if q[:2] == [265, 600.0])
    p["points"][k][2] = 0
    p["line_names"].insert(3, "armhole")
    for s in j["seams"]:
        for a, l in (("a", "la"), ("b", "lb")):
            s[l] += s[a] == 0 and s[l] >= 3
    g = c.from_job(j)
    assert list(g.parts["front"].edges) == ["hem", "side", "armhole", "shoulder", "neck", "edge"]
    assert g.seams[3].a1 < .8 and g.seams[1].ea == "shoulder"


def test_scored_numbers_stay_in_the_allowance(cut):
    r, _ = cut
    for p in r["pieces"]:
        net, out = Polygon(p["sew"]), Polygon(p["outline"])
        for s in p["score"]:
            assert out.contains(LineString(s)) and not net.intersects(LineString(s))


def test_pieces_nest_through_laser_p3(cut, tmp_path):
    from phlasma.cad.laser_p3 import laser_p3
    j = {**c.laser_job(cut[0])}
    j["parts"] = [{**p, "holes": p["holes"][::4]} for p in j["parts"] if p["name"] in ("front", "sleeve", "tab", "front_hem_facing")]
    r = laser_p3(j, str(tmp_path), log=lambda *a: None)
    assert [k for k, v in r["checks"].items() if not v["pass"]] == ["released_for_cutting"]


def test_job_is_not_changed():
    j = tunic()
    k = copy.deepcopy(j)
    c.cut_pieces(j)
    assert j == k


def test_the_verb_writes_its_files(tmp_path):
    from phlasma.garment import VERBS
    r = VERBS["cut_pieces"](tunic(870.0), str(tmp_path), lambda *a: None)
    assert all(v["pass"] for v in r["checks"].values()) and all((tmp_path / p.rsplit("/", 1)[1]).stat().st_size for p in r["outputs"].values())
    assert json.load(open(tmp_path / "net_job.json"))["seams"]


# ---- turn of cloth, stitch holes, lining ----------------------------------------------------------------------------------
def sheet(P, n=12):
    """a flat start mesh for a rectangle P = (x0, y0, x1, y1), placed in 3D by z = y, x = x"""
    from scipy.spatial import Delaunay
    g = np.array([[x, y] for x in np.linspace(P[0], P[2], n) for y in np.linspace(P[1], P[3], n)])
    return g, Delaunay(g).simplices.tolist()


def start(box, dx=0.0, dy=0.0, off=0.0):
    uv, t = sheet(box)
    return dict(uv=uv.tolist(), xyz=np.c_[uv[:, 0] + dx, 0 * uv[:, 0] + off, uv[:, 1] + dy].tolist(), tris=t)


def full():
    """the tunic with a turned-down corner on its front, its tab sewn on the front at (100, 300), a pleated lining and a raised armhole"""
    j = tunic(840.0)
    f, b, s, t = j["patterns"]
    f.update(start=start((-5, -10, 310, 870)), folds=[1], inner_lines=[[[0, 380], [40, 500], [75, 650]]], line_names=["hem", "side", "armhole", "shoulder", "neck", "lapel_edge", "edge"])
    f["points"].append([0, 380, 0])
    b["start"] = start((-310, -10, 10, 870), dx=600.)
    s["start"] = start((-5, -5, 265, 610), dx=250., dy=140.)
    t.update(start=start((0, 0, 40, 20), 100., 300., 1.0), glue_to=["front"], line_names=["e0", "e1", "e2", "e3"])
    j["cut"].update(lining={"raise_mm": 4.0, "pleat": {"back": ["neck", "inner"]}}, stitch={"open": [["tab", "top"]]})
    return j


@pytest.fixture(scope="module")
def whole(tmp_path_factory):
    d = tmp_path_factory.mktemp("whole")
    return c.cut_pieces(full(), str(d), log=lambda *a: None, thick=1.5), d


def test_the_whole_set_passes(whole):
    assert {k: v["problems"] for k, v in whole[0]["checks"].items() if not v["pass"]} == {}


def test_the_layer_that_shows_is_longer_across_the_fold(whole):
    r, _ = whole
    t, = r["turn_of_cloth"]
    assert t["piece"] == "front_facing" and t["asked_mm"] == pytest.approx((np.pi + 1) * 1.5, abs=.01) and abs(t["measured_mm"] - t["asked_mm"]) < .6
    f, q = r["garment"].parts["front"], r["garment"].parts["front_facing"]
    assert np.allclose(np.sort(-q.edges["hem"][:, 0])[0], f.edges["hem"][:, 0].min(), atol=.01)          # nothing moves below the fold


def test_turn_of_cloth_by_hand():
    p = c.Part("p", "p", dict(a=np.array([[0, 0], [100., 0]]), b=np.array([[100., 0], [100, 60]]), outer=np.array([[100., 60], [50, 60], [0, 60]]), d=np.array([[0, 60.], [0, 0]])))
    roll = np.array([[0., 20], [100, 20]])
    c.extras.turn_of_cloth(p, roll, c.extras.beyond(p.polygon(), roll, p.edges["outer"]), {"outer"}, 2.0)
    assert p.edges["outer"][10] == pytest.approx([50, 60 + 2 * np.pi + 2]) and np.allclose(p.edges["a"][:, 1], 0) and np.allclose(p.edges["a"][[0, -1], 0], [0, 100])


def test_hole_k_meets_hole_k(whole):
    r, _ = whole
    g, H = r["garment"], {p["name"]: p["holes"] for p in r["pieces"]}
    s = next(s for s in g.seams if s.a == "front" and s.ea == "side")
    f = [sorted(LineString(g.parts[n].edges[e]).project(Point(h)) for h in H[n] if LineString(g.parts[n].edges[e]).distance(Point(h)) < .01) for n, e in ((s.a, s.ea), (s.b, s.eb))]
    assert len(f[0]) == len(f[1]) == round(g.parts["front"].length("side") / 4) and np.allclose(f[0], g.parts["back"].length(s.eb) - np.array(f[1])[::-1], atol=.05)
    assert 3.9 < np.diff(f[0]).min() and np.diff(f[0]).max() < 4.1


def test_an_applied_piece_gives_its_holes_to_the_piece_below(whole):
    r, _ = whole
    t = next(s for s in r["stitches"] if s.get("applied") == "tab")
    F = next(p for p in r["pieces"] if p["name"] == "front")
    on = [h for h in F["holes"] if 100 < h[0] < 140 and 300 < h[1] < 320]
    assert t["on"] == ["front"] and len(on) == t["holes_below"] >= 14 and t["worst_spacing_error_mm"] < .01
    assert not any(h[1] > 316.5 and 104 < h[0] < 136 for h in on) and F["placed"][0][0] == "tab"           # the tab's top edge stays open


def test_read_back_finds_a_missing_and_a_shifted_hole(whole):
    import ezdxf
    r, d = whole
    for how in ("gone", "slid"):
        doc = ezdxf.readfile(d / "cut_pieces.dxf")
        m = doc.modelspace()
        h = m.query("CIRCLE")[3]
        m.delete_entity(h) if how == "gone" else h.translate(.5, .5, 0)
        (d / how).mkdir()
        doc.saveas(d / how / "cut_pieces.dxf")
        (d / how / "lining_pieces.dxf").write_bytes((d / "lining_pieces.dxf").read_bytes())
        assert not c.read_back(str(d / how), r)["pass"], how


def test_lining_fits_the_shell_it_goes_into(whole):
    r, d = whole
    g, new = r["garment"], {p["name"]: p for p in r["pieces"] if p["material"] == "lining"}
    assert set(new) == {"front_lining", "back_lining", "sleeve_lining"} and not any(len(p["holes"]) or p["score"] for p in new.values())
    b = g.parts["back_lining"]
    assert b.length("pleat_a") == b.length("pleat_b") == pytest.approx(50.8)
    assert b.length("fold") == pytest.approx(g.parts["back"].length("fold") - 27.3, abs=.1) and b.polygon().area > g.parts["back"].polygon().area
    side = [g.parts[n + "_lining"].length("side") - g.parts[n].length("side") for n in ("front", "back")]
    assert side == pytest.approx([4.0 - 27.3] * 2, abs=.3)                                              # lifted at the underarm, shorter at the hem, alike on both sides
    assert {s.b for s in g.seams if s.kind == "lining"} >= {"front_facing", "front_hem_facing", "back_hem_facing"}
    assert all(p["name"] not in new for p in c.laser_job(r)["parts"])


def test_bought_parts_are_not_cut():
    j = tunic(840.0)
    j["patterns"][3]["name"] = "zip_tab"
    r = c.cut_pieces(j)
    assert [h["name"] for h in r["hardware"]] == ["zip_tab"] and r["hardware"][0]["length_mm"] == pytest.approx(40, abs=2) and "zip_tab" not in [p["name"] for p in r["pieces"]]


def test_marks_file_lists_every_hole_and_notch_once_per_side(whole):
    r, d = whole
    M = json.load(open(d / "marks.json"))["seams"]
    assert all(len(m["a"][k]) == len(m["b"][k]) for m in M for k in ("holes", "notches"))
    assert sum(len(m["a"]["notches"]) for m in M) == r["checks"]["notches_on_every_seam"]["notches"] and sum(len(m["a"]["holes"]) for m in M) == sum(s["holes"] for s in r["stitches"] if "seam" in s)


def test_no_two_holes_are_closer_than_the_gap(whole):
    from scipy.spatial import cKDTree
    for p in whole[0]["pieces"]:
        assert len(p["holes"]) < 2 or cKDTree(p["holes"]).query(p["holes"], k=2)[0][:, 1].min() > 2.99, p["name"]


def test_sewn_edges_by_direction_or_name():
    p = c.from_job(full()).parts["tab"]
    assert c.extras._edges(p, "top") == ["e2"] and c.extras._edges(p, "bottom") == ["e0"] and c.extras._edges(p.mirrored("m"), "top") == ["e2"] and c.extras._edges(p, ["e1"]) == ["e1"] and c.extras._edges(p, [1, -.2]) == ["e1"]


def test_piece_below_can_be_named_by_kind():
    j = full()
    j["patterns"][0]["name"] = "front_L"
    assert c.extras.below(j, "tab") == ["front_L"]


def zipped(tall=840.0):
    """the full tunic with a zip on its front, one on a patch, and a vent at the back piece's fold, its lower part turned in"""
    j = full()
    j["cut"]["zips"] = {"bag_depth_mm": 90.0}
    front = lambda n, x, y, w, h, off, on: dict(piece(n, [("", [(0, 0)]), ("", [(w, 0)]), ("", [(w, h)]), ("", [(0, h)])], kind="trim"), start=start((0, 0, w, h), x, y, off), glue_to=[on], line_names=["e0", "e1", "e2", "e3"])  # noqa: E731
    j["patterns"] += [front("zip_a", 90, 420, 120, 24, 1.0, "front"), front("patch", 100, 60, 150, 200, 1.0, "front"), front("zip_b", 130, 80, 20, 150, 2.0, "front"), front("welt", 145, 350, 120, 20, 1.0, "front")]
    j["cut"]["welts"] = {"pieces": ["welt"]}
    b = j["patterns"][1]
    i = b["line_names"].index("fold")
    b["line_names"][i:i + 1] = ["vent", "fold"]
    at_ = next(k for k, q in enumerate(b["points"]) if q[:2] == [0, 0])
    b["points"].insert(at_ + 1, [0, 200, 0])
    for s in j["seams"]:
        for k, l in (("a", "la"), ("b", "lb")):
            s[l] += int(s[k] == 1 and s[l] > i)
    j["cut"]["lining"] = {"raise_mm": 4.0}
    return j


@pytest.fixture(scope="module")
def opened(tmp_path_factory):
    d = tmp_path_factory.mktemp("zip")
    return c.cut_pieces(zipped(), str(d), log=lambda *a: None, thick=1.5), d


def test_zip_windows_and_vent_pass(opened):
    r, _ = opened
    assert {k: v["problems"] for k, v in r["checks"].items() if not v["pass"]} == {}
    assert r["checks"]["pocket_openings"]["cut"] == 3


def test_window_is_cut_where_the_zip_is_drawn(opened):
    r, _ = opened
    a, b = r["openings"][:2]
    assert a["on"] == "front" and b["on"] == "patch"                                                     # the patch lies between the zip and the front
    assert Polygon(a["window"]).bounds == pytest.approx((94, 426, 206, 438), abs=.05)
    assert Polygon(b["window"]).bounds == pytest.approx((34, 24, 46, 166), abs=.05)
    assert len(by(r, "front")["windows"]) == 2 and "back" in b["bag"]                                    # the front stays whole behind the patch pocket
    for z in (a, b):
        d = [Polygon(z["window"]).exterior.distance(Point(h)) for h in z["holes"]]
        assert len(d) > 60 and min(d) > 2.99 and max(d) < 3.1


def test_pocket_bag_layers_fit_each_other_and_stay_inside(opened):
    r, _ = opened
    g = r["garment"]
    k, f = g.parts["zip_a_bag_back"], g.parts["zip_a_bag_front"]
    assert k.length("bag") == pytest.approx(f.length("bag")) and by(r, k.name)["material"] == by(r, f.name)["material"] == "lining"
    assert g.parts["front"].polygon().buffer(-11.9).contains(k.polygon())
    assert np.ptp(k.polygon().exterior.xy[1]) - np.ptp(f.polygon().exterior.xy[1]) == pytest.approx(28.6 - 8, abs=.01)     # one layer from each side of the tape
    assert f.edges["top"][:, 0].max() < 0                                                                # mirrored: the two right sides face each other


def test_a_zip_without_room_is_reported():
    j = zipped()
    j["patterns"][4]["start"] = start((0, 0, 120, 24), 2, 420, 1.0)
    r = c.cut_pieces(j)
    assert not r["checks"]["pocket_openings"]["pass"] and "zip_a" in r["checks"]["pocket_openings"]["problems"][0]
    j["cut"]["zips"] = False
    assert [z["kind"] for z in c.cut_pieces(j)["openings"]] == ["welt"]


def test_lining_is_sewn_to_the_vent_up_to_its_top(opened):
    r, _ = opened
    g = r["garment"]
    s = next(s for s in g.seams if s.kind == "turned lining")
    q, L = g.parts[s.b], g.parts["back"].length("vent")
    assert (s.a, s.ea, s.b, s.eb) == ("back", "vent", "back_lining", "in_vent") and sorted((s.a0 * L, s.a1 * L)) == pytest.approx([40, 200], abs=.1)
    x = np.abs(q.edges["in_vent"][:, 0])                                                                 # distance from the fold: nothing at the top, 10 mm lower down
    assert x.min() < .02 and x.max() == pytest.approx(10, abs=.02) and not any(e.startswith("innerc") and q.length(e) < 15 for e in q.edges)
    assert any(t.kind == "facing" and t.ea == "vent" for t in g.seams) and dict(r["lining"]["vent_gaps"])["back.vent"] < .1


def test_an_open_vent_lining_fails(opened):
    r, _ = opened
    g = r["garment"]
    keep = g.seams
    g.seams = [s for s in keep if s.kind != "turned lining"]
    gaps = c.openings.vent_gaps(g, {"back": {"vent": "turned vent"}}, ["back"])
    g.seams = keep
    assert gaps[0][1] == pytest.approx(160, abs=.1)
    assert not c.checks({**r, "lining": {"vent_gaps": gaps}})["lining_closes_the_vent"]["pass"]


def test_read_back_finds_a_missing_window(opened, tmp_path):
    import ezdxf
    r, d = opened
    doc = ezdxf.readfile(d / "cut_pieces.dxf")
    m = doc.modelspace()
    m.delete_entity(m.query('LWPOLYLINE[layer=="CUT_INNER"]')[0])
    doc.saveas(tmp_path / "cut_pieces.dxf")
    (tmp_path / "lining_pieces.dxf").write_bytes((d / "lining_pieces.dxf").read_bytes())
    assert c.read_back(str(d), r)["pass"] and not c.read_back(str(tmp_path), r)["pass"]


def test_welt_hides_its_slot_and_stays_open_on_top(opened):
    r, _ = opened
    z = r["openings"][2]
    W = Polygon(z["window"])
    assert z["on"] == "front" and W.bounds == pytest.approx((152, 356.3, 258, 358.3), abs=.1)             # the strip covers 145 to 265, 350 to 370
    assert np.allclose(np.array(z["holes"])[:, 1], 361.35, atol=.03)                                     # one row above the slot, under the strip
    F = by(r, "front")["holes"]
    at_ = lambda y: [h for h in F if abs(h[1] - y) < .1 and 145 < h[0] < 265]  # noqa: E731
    assert len(at_(353)) > 25 and len(at_(367)) <= 2                                                     # lower edge sewn down, upper edge open
    t = next(s for s in r["stitches"] if s.get("applied") == "welt" and not s.get("window"))
    assert t["no_room_below"] == 0


def test_welt_bag_is_clear_of_facings_hem_and_side(opened):
    r, _ = opened
    g, z = r["garment"], r["openings"][2]
    B = Polygon(by(r, "welt_bag_back")["outline"])
    assert B.distance(LineString(g.parts["front"].edges["side"])) > 11.9 and min(z["bag"]["clear_mm"].values()) > 1.9
    for n in ("front_facing", "front_hem_facing"):
        assert g.parts[n].mirrored("m").polygon().distance(B) > 1.9
    b = g.parts["welt_bag_back"].edges["bag"]
    assert b[:, 1].min() == pytest.approx(353 - 120, abs=.1)
    assert g.parts["welt_bag_back"].length("bag") == pytest.approx(g.parts["welt_bag_front"].length("bag"))


def test_a_welt_too_narrow_or_too_near_the_side_is_reported():
    for box, word in (((145, 350, 120, 12), "narrow"), ((170, 350, 120, 20), "no room")):
        j = zipped()
        w = j["patterns"][-1]
        x, y, a, b = box
        w["points"] = [[0, 0, 0], [a, 0, 0], [a, b, 0], [0, b, 0]]
        w["start"] = start((0, 0, a, b), x, y, 1.0)
        k = c.cut_pieces(j)["checks"]["pocket_openings"]
        assert not k["pass"] and word in k["problems"][0]


def test_slot_follows_a_strip_that_gets_narrower():
    j = zipped()
    j["patterns"][-1]["points"] = [[0, 0, 0], [120, 0, 0], [120, 15, 0], [0, 20, 0]]
    r = c.cut_pieces(j)
    z = r["openings"][2]
    assert r["checks"]["pocket_openings"]["pass"] and z["strip_covers_stitching_mm"] > 2
    low = np.array(z["window"])[:, 1].min()
    assert low == pytest.approx(356.3, abs=.15)                                                          # still parallel to the sewn lower edge


def test_marks_place_bags_and_pair_applied_holes(opened):
    r, d = opened
    M, O = json.load(open(d / "marks.json")), {p["name"]: np.array(p["sheet_offset"]) for p in r["pieces"]}
    on = lambda n: (np.array(by(r, n)["outline"]) + O[n]) * [M["placement"][n]["sx"], 1] + M["placement"][n]["move"]  # noqa: E731
    B, F = Polygon(on("welt_bag_back")), Polygon(on("welt_bag_front"))
    front = Polygon(np.array(by(r, "front")["outline"]) + O["front"])
    assert front.contains(B) and B.buffer(.01).contains(F.intersection(B)) and F.difference(B).area < 1
    assert B.distance(Polygon(on("front_hem_facing"))) >= 0 and Polygon(on("front_hem_facing")).difference(front).area < 1
    w = next(t for t in M["applied"] if t["piece"] == "welt")["holes"]
    t = next(s for s in r["stitches"] if s.get("applied") == "welt" and "pairs" in s)
    assert sum(h["state"] == "sewn" for h in w) == t["holes_below"] and len(w) == t["holes"] and {h["state"] for h in w} == {"open", "sewn"}
    F = np.array(by(r, "front")["holes"]) + O["front"]
    assert all(np.linalg.norm(F - h["at_below"], axis=1).min() < .01 for h in w if h["below"])


def strapped():
    """the full tunic with a strap lying on the front, its right-hand end on the armhole"""
    j = full()
    y = 840 - 260                                            # the armhole runs from (300, 540) to (265, 640)
    x = lambda h: 300 - 35 * (h - 540) / 100  # noqa: E731
    P = [[200, y], [x(y), y], [x(y + 30), y + 30], [200, y + 30]]
    st = piece("strap", [(f"e{i}", [tuple(p)]) for i, p in enumerate(P)], kind="trim")
    st.update(start=start((190, 570, 310, 620), off=1.0), glue_to=["front"])
    j["patterns"].append(st)
    j["cut"]["stitch"]["caught"] = [["strap", "armhole"]]
    return j


def test_a_strap_end_is_caught_in_the_seam_it_lies_on(tmp_path):
    r = c.cut_pieces(strapped(), str(tmp_path), log=lambda *a: None, thick=1.5)
    assert {k: v["problems"] for k, v in r["checks"].items() if not v["pass"]} == {}
    p, t = by(r, "strap"), next(s for s in r["stitches"] if s.get("applied") == "strap")
    assert p["allowance"]["e1"] == ("armhole", 10.0) and all(p["allowance"][e][1] == 0 for e in ("e0", "e2", "e3"))
    held = [q for q in t["pairs"] if q[4] == "caught in the seam"]
    assert len(held) == t["caught"] >= 5 and t["holes_below"] == 0
    for x, e, b, y, _ in held:                               # drawn in the front's own coordinates here, so the two holes coincide
        assert (e, b) == ("e1", "front") and np.linalg.norm(np.subtract(x, y)) < .1
        assert np.linalg.norm(by(r, "front")["holes"] - np.array(y), axis=1).min() < .001


def test_a_strap_that_nothing_holds_fails():
    j = strapped()
    j["cut"]["stitch"] = {"open": [["tab", "top"], *[["strap", [f"e{i}"]] for i in range(4)]]}
    k = c.cut_pieces(j, thick=1.5)["checks"]["sewn_on_pieces_are_held"]
    assert not k["pass"] and k["problems"][0].startswith("strap: 0")
