"""The garment blocks (vest, skirt): drafting, seams, cut files, the measured form, request reading, one coarse drape, and a warm edit."""
import json
import os

import numpy as np
import pytest

from phlasma.app import garment_cues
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
            t = np.diff(draft.resample(P, 2.0), axis=0)
            turn = np.degrees(np.arccos(np.clip((t[1:] * t[:-1]).sum(1) / np.linalg.norm(t[1:], axis=1) / np.linalg.norm(t[:-1], axis=1), -1, 1)))
            assert turn.max(initial=0) < 12, (p.name, e, turn.max())
    for s in seams:
        assert draft.edge_length(pieces, s, "a") == pytest.approx(draft.edge_length(pieces, s, "b"), abs=0.05)
    if verb == "vest":
        assert 4 * facts["quarter"] == pytest.approx(m["chest"] + m["ease"])
        back = pieces[0].line("neck")
        assert back[len(back) // 2][1] - facts["hem_y"] == pytest.approx(m["length"])   # length runs from the neckline at centre back to the hem
    else:
        assert draft.length(pieces[0].line("waist")) + sum(draft.length(p.line("waist")) for p in pieces[1:3]) == pytest.approx(m["waist"] + m["waist_ease"], abs=0.2)
        assert facts["hip_girth"] >= m["hip"] + m["ease"] - 1


def test_fronts_mirror_and_brian_numbers():
    _, _, pieces, _, f = _pieces("vest", {"chest_mm": 1000})
    a, b = pieces[1].outline(), pieces[2].outline()
    assert sorted(map(tuple, np.round(a * [-1, 1], 6))) == sorted(map(tuple, np.round(b, 6)))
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


@pytest.mark.parametrize("text,verb,want", [
    ("a sleeveless leather vest for a 100 cm chest, 62 cm long", "vest", {"chest_mm": 1000, "length_mm": 620, "material": "leather"}), ("an A-line skirt, 76 cm waist, 55 cm long", "skirt", {"waist_mm": 760, "length_mm": 550}),
    ("brown waistcoat chest 42 in waist 36 in length 26 inches", "vest", {"chest_mm": 1066.8, "waist_mm": 914.4, "length_mm": 660.4, "colour": "brown"}), ("skirt: waist 70, hips 96, length 50", "skirt", {"waist_mm": 700, "hip_mm": 960, "length_mm": 500})])
def test_reads_requests(text, verb, want):
    r = garment_cues.parse(text)
    assert r["verb"] == verb and r["job"] == want


def test_not_a_garment():
    assert garment_cues.parse("a C-clamp that opens 80 mm") is None


def test_coarse_drape_cut_files_and_warm_edit(tmp_path):
    pytest.importorskip("warp")
    ezdxf = pytest.importorskip("ezdxf")
    sim = dict(device="cpu", h=0.025, sew_s=0.6, settle_s=0.35)
    a = run_verb("garment", "vest", VERBS["vest"], {"chest_mm": 1000, "length_mm": 560}, str(tmp_path / "a"), echo=False, **sim)
    assert a["status"] in ("ok", "check_failed"), a.get("error")
    for k in ("seams_closed", "no_penetration", "stretch", "seam_lengths", "chest_ease", "length", "fits_width"):  # at_rest needs the full settle
        assert a["checks"][k]["pass"], (k, a["checks"][k])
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
    b = run_verb("garment", "vest", VERBS["vest"], {"chest_mm": 1030, "length_mm": 570, "_parent": str(tmp_path / "a")}, str(tmp_path / "b"), echo=False, **sim)
    assert b["metrics"]["warm_start"] and b["metrics"]["steps"] < a["metrics"]["steps"]
    assert b["checks"]["chest_ease"]["pass"] and b["checks"]["no_penetration"]["pass"] and b["checks"]["length"]["pass"]
    c = run_verb("garment", "vest", VERBS["vest"], {"chest_mm": 1000, "length_mm": 560, "waist_mm": 1050, "_parent": str(tmp_path / "a")}, str(tmp_path / "c"), echo=False, **sim)
    assert not c["metrics"]["warm_start"]                                                # no dart any more: another cut, so it is sewn from the start
