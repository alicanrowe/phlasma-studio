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


@pytest.mark.parametrize("verb,job", [(v, j) for v in SIZES for j in SIZES[v]])
def test_pattern_is_marked_for_cutting(verb, job, tmp_path):
    """grain arrows run true and clear of the darts, every sewn edge but a dart leg has a notch that meets its partner's, and the printed sheets are at full size"""
    import re
    import zlib

    from shapely.geometry import LineString, Polygon

    from phlasma.garment import block_pattern as BP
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
    n = BP.write_pdf(tmp_path / "p.pdf", drawn, "a title", ["Cut it."])
    raw = (tmp_path / "p.pdf").read_bytes()
    assert raw.count(b"/Type /Page ") == n > 5
    cover = zlib.decompress(re.search(rb"stream\n(.*?)\nendstream", raw, re.S)[1]).decode("latin-1")
    assert cover.startswith("2.834646 0 0 2.834646") and "15.00 158.00 m 115.00 158.00 l 115.00 258.00 l" in cover   # a 100 mm square in a page scaled from mm to points


def test_strain_is_the_stretch_put_in():
    from scipy import sparse

    from phlasma.garment import block_finish as Z
    uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1.0]]) * 0.1
    pct, tri, A = Z.strain(type("S", (), {"S": sparse.identity(4, format="csr")}), [{"uv": uv, "tris": np.array([[0, 1, 2], [0, 2, 3]]), "offset": 0}], np.c_[uv * [1.05, 1.0], np.zeros(4)])
    assert pct == pytest.approx(5.0) and tri == pytest.approx(5.0) and A.sum() == pytest.approx(0.01)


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
    # KNOWN FAULT of the vest, found 1 Jan 2027, not a pass: cloth at the shoulder seams is pulled past the peak stretch limit (54 % on examples/garment/vest.json, limit 25 %)
    # while the 95th percentile is fine. The run says check_failed. When the block is fixed this line fails: put "stretch" back in the list above.
    assert a["checks"]["stretch"]["value"] < 3.0 and not a["checks"]["stretch"]["pass"] and a["status"] == "check_failed"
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
