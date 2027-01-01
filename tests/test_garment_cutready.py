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
    assert f["allowance"]["side"] == ("plain", 10.0) and f["allowance"]["edge"] == ("enclosed", 7.0) and f["allowance"]["hem"] == ("faced hem", 10.0)
    assert by(r, "sleeve")["allowance"]["bottom"] == ("turned cuff", 30.0)
    assert all(a == 0 for _, a in by(r, "tab")["allowance"].values()) and np.ptp(by(r, "tab")["outline"][:, 0]) == pytest.approx(40)
    e = r["garment"].parts["front"].edges["edge"]
    assert LineString(f["outline"]).distance(Point(e.mean(0))) == pytest.approx(7, abs=.01)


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
        doc.saveas(d / "bad.dxf")
        assert not c.read_back(str(d / "bad.dxf"), r)["pass"], how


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
    r = laser_p3(c.laser_job(cut[0]), str(tmp_path), log=lambda *a: None)
    assert [k for k, v in r["checks"].items() if not v["pass"]] == ["released_for_cutting"]


def test_job_is_not_changed():
    j = tunic()
    k = copy.deepcopy(j)
    c.cut_pieces(j)
    assert j == k


def test_the_verb_writes_its_files(tmp_path):
    from phlasma.garment import VERBS
    r = VERBS["cut_pieces"](tunic(880.0), str(tmp_path), lambda *a: None)
    assert all(v["pass"] for v in r["checks"].values()) and all((tmp_path / p.rsplit("/", 1)[1]).stat().st_size for p in r["outputs"].values())
    assert json.load(open(tmp_path / "net_job.json"))["seams"]
