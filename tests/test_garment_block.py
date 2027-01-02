"""The garment blocks (vest, skirt): drafting, seams, cut files, the measured form, request reading, one coarse drape, and a warm edit."""
import json
import os

import numpy as np
import pytest

from phlasma.core.jobs import BadJob, run_verb
from phlasma.garment import VERBS, block, draft

pytest.importorskip("skimage")
from phlasma.garment import form  # noqa: E402

SIZES = {"vest": [{}, {"chest_mm": 840, "length_mm": 520, "neckline": "round"}, {"chest_mm": 1280, "waist_mm": 1200, "length_mm": 760}], "skirt": [{}, {"waist_mm": 620, "length_mm": 380}, {"waist_mm": 980, "length_mm": 780, "flare_mm": 400}]}


def _pieces(verb, job):
    m, _, spec = getattr(block, "measure_" + verb)(job)
    body = form.Form(**spec)
    if verb == "skirt":
        m["profile"] = body.profile("waist", "hip")
    else:
        m["ridge"] = [(x * 10.0, body.shoulder_ridge(x)[1] * 10.0) for x in np.arange(5.0, m["shoulder"] / 20.0 + 0.1, 0.5)]
    return m, body, *getattr(draft, verb)(m)


@pytest.mark.parametrize("verb,job", [(v, j) for v in SIZES for j in SIZES[v]])
def test_draft_is_sound(verb, job):
    from shapely.geometry import Polygon
    m, body, pieces, seams, facts = _pieces(verb, job)
    for p in pieces:
        for a, b in zip(p.lines, p.lines[1:] + p.lines[:1]):
            assert np.allclose(a[-1], b[0], atol=1e-6), p.name                      # the edges join up
        O, C = Polygon(p.outline()), Polygon(p.cut_line(10))
        assert O.is_valid and O.exterior.is_ccw and C.contains(O), p.name
        assert C.exterior.distance(O.exterior) == pytest.approx(10, abs=0.05) or any(e.startswith("dart") for e in p.edges)
        for e, P in zip(p.edges, p.lines):                                          # smooth: no kink inside an edge
            t = np.diff(draft.resample(P, 0.5), axis=0)
            turn = np.degrees(np.arccos(np.clip((t[1:] * t[:-1]).sum(1) / np.linalg.norm(t[1:], axis=1) / np.linalg.norm(t[:-1], axis=1), -1, 1)))
            assert turn.max(initial=0) < 6, (p.name, e, turn.max())
    for s in seams:
        assert draft.edge_length(pieces, s, "a") == pytest.approx(draft.edge_length(pieces, s, "b"), abs=0.05)
    if verb == "vest":
        assert 4 * facts["quarter"] == pytest.approx(m["chest"] + m["ease"])
        fr, (x, y) = pieces[1], facts["hps"]
        hem = np.vstack([fr.line(e) for e in fr.edges if e.startswith("hem")])
        assert np.allclose(fr.line("shoulder")[-1], [x, y]) and y - np.interp(x, hem[:, 0], hem[:, 1]) == pytest.approx(m["length"], abs=0.1)   # length runs from the neck point straight down the front to its hem
    else:
        assert draft.length(pieces[0].line("waist")) + sum(draft.length(p.line("waist")) for p in pieces[1:3]) == pytest.approx(m["waist"] + m["waist_ease"], abs=0.2)
        assert facts["hip_girth"] >= m["hip"] + m["ease"] - 1


def test_a_straight_form_gets_no_bust_from_its_darts():
    """a dart deep enough to take in the whole waist stands out as a cone where it ends: on a straight form it stays shallow and low"""
    width = {}
    for who in ("straight", "curved"):
        _, _, pieces, _, facts = _pieces("vest", {"form": who, "chest_mm": 1000, "waist_mm": 840})
        leg = pieces[1].line("dart_f")
        width[who] = 2 * (facts["dart_x"] - leg[:, 0].min()), facts["underarm_y"] - leg[:, 1].max()
    assert width["straight"][0] <= 24 < width["curved"][0] and width["straight"][1] > 40


@pytest.mark.parametrize("verb,job", [(v, j) for v in SIZES for j in SIZES[v]])
def test_pattern_is_marked_for_cutting(verb, job, tmp_path):
    """grain arrows run true and clear of the darts, every sewn edge but a dart leg has a notch that meets its partner's, and the printed sheets are at full size"""
    import re
    import zlib

    from shapely.geometry import LineString, Polygon

    from phlasma.garment import block_pattern as BP, block_print as PR
    _, _, pieces, seams, _ = _pieces(verb, job)
    for p in pieces:
        g = np.array(p.grain)
        assert g[0][0] == g[1][0] or p.name == "waistband"
        assert Polygon(p.outline()).contains(LineString(g)) and all(LineString(g).distance(LineString(p.line(e))) > 15 for e in p.edges if e.startswith("dart"))
    for s in seams:
        a, b = pieces[s["a"]], pieces[s["b"]]
        if s["kind"] == "plain" and "waistband" not in (a.name, b.name):
            na, nb = (sorted(f if e != b.edges[s["lb"]] or p is a else 1 - f for e, f in p.notches if e == p.edges[k]) for p, k in ((a, s["la"]), (b, s["lb"])))
            assert na and na == pytest.approx(nb), (a.name, b.name)
    drawn = [(*BP.lines(p, 10, "leather"), np.array([dx, dy])) for p, dx, dy in BP.layout(pieces, 10, 1500)[0]]
    n = PR.write_pdf(tmp_path / "p.pdf", drawn, "a title", ["Cut it."])
    raw = (tmp_path / "p.pdf").read_bytes()
    assert raw.count(b"/Type /Page ") == n > 5
    cover = zlib.decompress(re.search(rb"stream\n(.*?)\nendstream", raw, re.S)[1]).decode("latin-1")
    assert cover.startswith("2.834646 0 0 2.834646") and "15.00 158.00 m 115.00 158.00 l 115.00 258.00 l" in cover   # a 100 mm square in a page scaled from mm to points


def test_a_triangle_without_area_has_no_stretch():
    from scipy import sparse

    from phlasma.garment import block_finish as Z
    uv = np.array([[0, 0], [1, 0], [1, 1], [0.5, 0.0]]) * 0.1          # the last one lies on the first edge
    X = np.c_[uv * 1.02, np.zeros(4)] + [[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 1e-5, 0]]
    pct, tri, A = Z.strain(type("S", (), {"S": sparse.identity(4, format="csr")}), [{"uv": uv, "tris": np.array([[0, 1, 2], [0, 3, 1]]), "offset": 0}], X)
    assert tri == pytest.approx([2.0, 0.0]) and A[1] == 0 and pct.max() == pytest.approx(2.0)


def test_a_stitch_rides_on_its_own_piece_and_knows_the_edge_across_its_seam():
    sk, _, _ = _sheet()
    Q = np.array([[0.003, 0.07], [-0.003, 0.07], [0.100, 0.07]])
    own, other = sk.rides(np.array([0, 1, 0]), Q)
    assert sk.pid[own].tolist() == [0, 1, 0] and sk.pid[other].tolist() == [1, 0, 0] and own[2] == other[2]
    assert np.abs(sk.uv[own[:2]] - sk.uv[other[:2]]).max() < 1e-6          # the two edges lie on one line of this pattern


def test_strain_is_the_stretch_put_in():
    from scipy import sparse

    from phlasma.garment import block_finish as Z
    uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1.0]]) * 0.1
    pct, tri, A = Z.strain(type("S", (), {"S": sparse.identity(4, format="csr")}), [{"uv": uv, "tris": np.array([[0, 1, 2], [0, 2, 3]]), "offset": 0}], np.c_[uv * [1.05, 1.0], np.zeros(4)])
    assert pct == pytest.approx(5.0) and tri == pytest.approx(5.0) and A.sum() == pytest.approx(0.01)


def _sheet(n=12, h=0.012, bump=0.0):
    """two sheets of cloth sewn along x = 0, rolled round a cylinder of 12 cm radius -> (skin, points, the cylinder's own place for a pattern point)"""
    from phlasma.garment import block_skin as K
    from phlasma.garment import pattern
    a = {"name": "a", "points": [[0, 0, 0], [n * 12, 0, 0], [n * 12, 150, 0], [0, 150, 0]]}
    b = {"name": "b", "points": [[-n * 12, 0, 0], [0, 0, 0], [0, 150, 0], [-n * 12, 150, 0]]}
    G = pattern.build({"patterns": [a, b], "seams": [{"a": 0, "la": 3, "a0": 1.0, "a1": 0.0, "b": 1, "lb": 1, "b0": 0.0, "b1": 1.0, "kind": "plain"}]}, h=h, log=lambda *a, **k: None)
    sk, R = K.Skin(G["meshes"], G["pairs"], [], 0.0008, h), 0.12

    def put(uv):
        return np.c_[R * np.sin(uv[:, 0] / R), R * np.cos(uv[:, 0] / R), uv[:, 1]]
    X = put(np.vstack([M["uv"] for M in G["meshes"]]))
    out = X * [1, 1, 0] / R
    X = X + out * np.random.default_rng(1).uniform(-bump, bump, (len(X), 1))
    sk.orient(X, 0.0)
    return sk, X, put


def test_the_drawn_cloth_keeps_its_shape_and_loses_the_mesh_ripple():
    sk, X, put = _sheet()
    P, N = sk.drawn(X)
    true = put(sk.uv)
    assert np.linalg.norm(P - true, axis=1).max() < 0.0002                        # a cylinder stays one, edges and seam included
    assert ((N * true * [1, 1, 0]).sum(1) / 0.12).min() > np.cos(np.radians(1.5))
    sk, X, put = _sheet(bump=0.0004)
    off = lambda n: np.degrees(np.arccos(np.clip((n * put(sk.uv) * [1, 1, 0]).sum(1) / 0.12, -1, 1)))  # noqa: E731
    assert np.median(off(sk.drawn(X)[1])) < 0.45 * np.median(off(sk.surface(X)[1]))


def test_only_a_sewn_edge_is_marked_as_a_seam(tmp_path):
    import json
    import struct
    from phlasma.garment import block_skin as K
    sk, X, _ = _sheet()
    s, x = sk.near_seam(), np.abs(sk.uv[:, 0])
    assert s.min() >= 0 and s.max() <= 1 and s[x < 1e-6].min() > 0.99
    assert s[x > 0.0125].max() == 0                                               # the turned edges and the middle of the cloth carry no mark
    K.write_glb(str(tmp_path / "a.glb"), X, [[0, 1, 2]], seam=s[:len(X)])
    raw = (tmp_path / "a.glb").read_bytes()
    doc = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
    assert doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"]["_SEAM"]]["type"] == "SCALAR"


def test_the_stretch_map_is_an_average_not_a_speckle():
    from phlasma.garment import block_finish as Z
    sk, X, _ = _sheet()
    _, tri, A = Z.strain(sk, sk.meshes, X)
    assert Z.even_out(sk, sk.meshes, np.full(len(tri), 1.7), A) == pytest.approx(1.7)
    rough = 2.0 + np.random.default_rng(2).normal(0, 1.0, len(tri))
    flat = Z.even_out(sk, sk.meshes, rough, A)
    assert flat.std() < 0.35 and flat.mean() == pytest.approx(2.0, abs=0.15)
    a, b = sk.pairs.T
    assert np.abs(flat[a] - flat[b]).max() < 1e-9                                  # no step across a seam


def test_the_form_is_a_choice_and_keeps_every_size():
    for verb, job in (("vest", {"chest_mm": 1000, "waist_mm": 860, "hip_mm": 1040}), ("skirt", {"waist_mm": 800, "hip_mm": 1040})):
        size = {}
        for shape in ("straight", "curved"):
            m, body, pieces, seams, facts = _pieces(verb, {**job, "form": shape})
            size[shape] = [body.girths[k] for k in ("waist", "hip")] + [body.girths["chest"]] * (verb == "vest")
        assert size["straight"] == pytest.approx(size["curved"], abs=1.5)
    assert block.measure_vest({})[2]["who"] == "man" and block.measure_skirt({})[2]["who"] == "woman"
    with pytest.raises(BadJob, match="one of"):
        block.measure_vest({"form": "round"})


def test_fronts_mirror_and_brian_numbers():
    _, _, pieces, _, f = _pieces("vest", {"chest_mm": 1000})
    a, b = pieces[1].outline(), pieces[2].outline()
    assert np.linalg.norm((a * [-1, 1])[:, None] - b[None], axis=-1).min(1).max() < 1e-6
    # the average man of FreeSewing's table (neckstimate.mjs): back waist 470, armpit 210 above the waist -> underarm at 470 - 0.905 x 210 below the top of the shoulder (Brian, base.mjs)
    assert f["waist_y"] == pytest.approx(-470) and f["underarm_y"] == pytest.approx(-(470 - 0.905 * 210))


@pytest.mark.parametrize("who,c,w,h", [("man", 880, 760, 900), ("man", 1240, 1140, 1240), ("woman", 820, 640, 880), ("woman", 1100, 940, 1170)])
def test_form_reads_the_tape(who, c, w, h):
    b = form.Form(c, w, h, who)
    assert b.girths["chest"] == pytest.approx(c, abs=1.5) and b.girths["waist"] == pytest.approx(w, abs=1.5) and b.girths["hip"] == pytest.approx(h, abs=1.5)


def test_hip_table():
    assert form.hip_for(760, "woman") == 1000 and form.hip_for(880, "woman") == 1120     # EN 13402-3, women, waist 76 -> hip 100, 88 -> 112


@pytest.mark.parametrize("verb,job,word", [("vest", {"chest_mm": 200}, "outside"), ("vest", {"chest_mm": 900, "waist_mm": 1100}, "close"), ("vest", {"length_mm": 310}, "short"), ("vest", {"chest_mm": "big"}, "number"), ("skirt", {"waist_mm": 900, "hip_mm": 910}, "hold"), ("vest", {"material": "silk"}, "one of")])
def test_refuses(verb, job, word):
    with pytest.raises(BadJob, match=word):
        getattr(block, "measure_" + verb)(job) if "material" not in job else VERBS[verb](job, "/tmp", lambda *a, **k: None)


def test_coarse_drape_cut_files_and_warm_edit(tmp_path):
    pytest.importorskip("warp")
    ezdxf = pytest.importorskip("ezdxf")
    sim = dict(device="cpu", h=0.025, sew_s=0.6, settle_s=0.35)
    a = run_verb("garment", "vest", VERBS["vest"], {"chest_mm": 1000, "length_mm": 560}, str(tmp_path / "a"), echo=False, **sim)
    assert a["status"] in ("ok", "check_failed"), a.get("error")
    for k in ("seams_closed", "no_penetration", "seam_lengths", "chest_ease", "length", "fits_width"):  # at_rest needs the full settle
        assert a["checks"][k]["pass"], (k, a["checks"][k])
    assert a["checks"]["stretch"]["pass"], a["checks"]["stretch"]          # 54 % at the shoulder seams until the shoulder was cut to the body (1 Jan 2027)
    s = json.load(open(tmp_path / "a" / "vest.json"))
    assert len(s["frames"]) > 5
    n = os.path.getsize(tmp_path / "a" / "live" / "0000.f32") // 12
    raw = open(tmp_path / "a" / "live" / "cloth.glb", "rb").read()
    acc = json.loads(raw[20:20 + int.from_bytes(raw[12:16], "little")])["accessors"]
    assert next(x for x in acc if "min" in x)["count"] == n                             # frames are in the topology's vertex order
    doc = ezdxf.readfile(tmp_path / "a" / "pattern.dxf")
    by = {layer: [e for e in doc.modelspace() if e.dxf.layer == layer] for layer in ("CUT", "STITCH", "GRAIN", "NOTCH", "TEXT")}
    assert len(by["CUT"]) == len(by["STITCH"]) == 3 and all(e.closed for e in by["CUT"]) and by["NOTCH"] and not doc.audit().errors
    assert open(tmp_path / "a" / "pattern.svg").read().count("<path") > 9
    other = s["print_other"]                                                              # the same pattern on the other home paper, its pages really that size
    assert (s["print_paper"], other["name"], other["paper"]) == ("A4", "pattern-letter.pdf", "letter")
    raw = open(tmp_path / "a" / other["name"], "rb").read()
    assert raw.count(b"/MediaBox [0 0 612.00 792.00]") == raw.count(b"/Type /Page ") == other["sheets"]
    assert [k for k in ("CUT", "STITCH", "FOLD", "GRAIN", "NOTCH", "TEXT") if not [e for e in doc.modelspace() if e.dxf.layer == k]] == []
    todo, buy = (json.load(open(tmp_path / "a" / f"{k}.json")) for k in ("todo", "buy"))
    assert len(todo) > 6 and all(isinstance(t, str) for t in todo) and {"name", "qty", "spec", "note"} == set(buy[0]) and any("zip" in b["name"] for b in buy)
    assert os.path.getsize(tmp_path / "a" / "strain.f32") == 4 * n and s["strain"]["max"] >= s["strain"]["p95"] > 0
    L = next(d for d in s["dims"] if d["id"] == "length")
    assert L["path"][-1] == L["b"] and L["path"][0] == L["a"]
    assert {"zip", "zip_tape", "stitching"} < {p["id"] for p in s["parts"]}
    b = run_verb("garment", "vest", VERBS["vest"], {"chest_mm": 1030, "length_mm": 570, "_parent": str(tmp_path / "a")}, str(tmp_path / "b"), echo=False, **sim)
    assert b["metrics"]["warm_start"] and b["metrics"]["steps"] < a["metrics"]["steps"]
    assert b["checks"]["chest_ease"]["pass"] and b["checks"]["no_penetration"]["pass"] and b["checks"]["length"]["pass"]
    c = run_verb("garment", "vest", VERBS["vest"], {"chest_mm": 1000, "length_mm": 560, "waist_mm": 1050, "_parent": str(tmp_path / "a")}, str(tmp_path / "c"), echo=False, **sim)
    assert not c["metrics"]["warm_start"]                                                # no dart any more: another cut, so it is sewn from the start


def test_a_long_title_stays_inside_the_margins():
    from phlasma.garment import block_pattern as BP, block_print as PR
    rows = PR._wrapped("Vest, chest 100 / waist 88 / length 62 cm, seam allowance 10 mm", 4.6, 180.0)
    assert len(rows) == 2 and all(BP.wide(r, 4.6) <= 180 for r in rows) and "10 mm" in rows[1]
