import json

import ezdxf
import numpy as np
import pytest

from phlasma.garment.parts import y2
from phlasma.garment.parts.coat import CoatParams, cut_parts, placement_problems, rider_coat, write_dxf
from phlasma.garment.pattern import build


@pytest.fixture(scope="module")
def coat():
    return rider_coat()


def test_default_coat_is_clean(coat):
    assert coat.problems() == [] and placement_problems(coat) == []
    assert coat.meta["main_zip_left_mm"] == pytest.approx(coat.meta["main_zip_right_mm"], abs=0.2)


def test_every_sewn_edge_is_sewn_over_its_whole_length(coat):
    cover = {}
    for s in coat.seams:
        for q, e, f in ((s.a, s.ea, (s.a0, s.a1)), (s.b, s.eb, (s.b0, s.b1))):
            cover.setdefault((q, e), []).append(sorted(f))
    for k, spans in cover.items():
        x = 0.0
        for lo, hi in sorted(spans):
            assert lo == pytest.approx(x, abs=1e-6), k
            x = hi
        assert x == pytest.approx(1.0, abs=1e-6), k
    free = {(q.name[:-2], e) for q in coat.parts.values() if q.layer == 0 for e in q.edges if (q.name, e) not in cover}
    assert free == {("back_lower", "hem"), ("front", "hem"), ("front", "opening"), ("sleeve", "cuff"), ("sleeve_under", "cuff"),
                    ("collar_stand", "front"), ("collar_fall", "front"), ("collar_fall", "outer")}


def test_left_front_is_on_top_and_off_centre_as_in_the_photo(coat):
    L, R = coat.parts["front_L"], coat.parts["front_R"]
    assert L.spec["overlap_ramp_mm"] > 0 and not R.spec["overlap_ramp_mm"]
    assert 570.0 - L.at("opening", 0.0)[0] == pytest.approx(y2.PHOTO["left_edge_u"], abs=y2.READ_ERR)


def test_notches_match_along_every_seam(coat):
    lab = {}
    for q in coat.parts.values():
        for n in q.notches:
            lab.setdefault(n.label, []).append(q.name)
    assert lab and all(len(v) == 2 for v in lab.values())


def test_job_meshes_with_paired_seams(coat):
    job = json.loads(json.dumps(coat.to_job()))
    m = build(job, h=0.015, log=lambda *a, **k: None)
    assert len(m["meshes"]) == len(coat.parts)
    assert all(abs(r["na"] - r["nb"]) <= 1 for r in m["seam_report"])
    assert all(len(q["tris"]) > 2 for q in m["meshes"])


def test_parameters_move_the_coat_and_bad_ones_are_refused():
    box = CoatParams().bounds()
    g = rider_coat(CoatParams.from_dict({"block.length": 870, "sleeve.length": 620}))
    assert not g.problems() and g.parts["back_lower_L"].length("cb") == pytest.approx(711.6 + 20, abs=1)
    for bad in ({"block.nope": 1}, {"block.length": 2000}, {"pockets.lapel_zip_len": 190}):
        with pytest.raises(ValueError):
            CoatParams.from_dict(bad)
    rng, clean = np.random.default_rng(3), 0
    for _ in range(20):
        try:
            g = rider_coat(CoatParams.from_dict({k: float(rng.uniform(*v)) for k, v in box.items()}))
        except ValueError:
            continue
        assert all(r["ok"] for r in g.seam_report())
        assert g.meta["main_zip_left_mm"] == pytest.approx(g.meta["main_zip_right_mm"], abs=0.5)
        clean += not g.problems()
    assert clean >= 15


def test_cut_pieces_and_dxf(coat, tmp_path):
    parts = cut_parts(coat)
    assert not any(q.base == "lapel" for q in parts) and {"bag_hand_L", "bag_hand_R"} <= {q.name for q in parts}
    f = next(q for q in parts if q.name.startswith("front_L"))
    assert f.polygon().area == pytest.approx(coat.parts["front_L"].polygon().area + coat.parts["lapel_L"].polygon().area, rel=1e-3)
    write_dxf(coat, tmp_path / "c.dxf")
    d = ezdxf.readfile(tmp_path / "c.dxf")
    assert len(d.modelspace().query("LWPOLYLINE[layer=='CUT']")) == len(parts)
    assert any("DO NOT CUT" in t.dxf.text for t in d.modelspace().query("TEXT"))


def test_coat_verb(tmp_path):
    from phlasma.garment import VERBS
    r = VERBS["coat"]({"params": {"block.length": 860}}, str(tmp_path), lambda *a, **k: None)
    assert all(c["pass"] for c in r["checks"].values()) and all((tmp_path / f).exists() for f in r["files"].values())
