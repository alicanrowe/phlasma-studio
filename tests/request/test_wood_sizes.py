"""Sizes as they are sold and read off a ruler, and what a wooden part's paper says: the pilot hole, the wood left under a screw head, the outline at full size, and why it is held to three times."""
import pytest

from phlasma.app import make_spec, make_view, parse
from phlasma.cad import deliver
from phlasma.request import timber
from phlasma.request.synth import _build as B


def test_open_sizes_land_on_the_ruler_of_the_job():
    assert B.ruler({"grid": "in"}) == pytest.approx(25.4 / 8) and B.ruler({}) == 1.0


def test_flat_bar_comes_in_widths_that_are_sold():
    assert [B.NEXT(w, B.BAR_W) for w in (43, 40, 97, 101)] == [50, 40, 100, 130]
    assert B.NEXT(54, B.BAR_W_IN) == pytest.approx(57.15)


def test_inch_round_bar_is_an_inch_size_and_its_length_is_sawn_to_an_eighth():
    bd = pytest.importorskip("build123d")
    s = bd.Cylinder(12.7, 50.8)
    got = deliver.stock(s, "6061_T6", turned=True, inch=True)
    assert got["d"] == pytest.approx(28.575) and (got["long"] / 3.175) == pytest.approx(round(got["long"] / 3.175)) and "28.575 mm across" in got["say"]
    assert deliver.stock(s, "6061_T6", turned=True)["d"] in deliver.BARS[deliver._metal("6061_T6")]


def test_a_pilot_hole_is_a_drill_that_is_sold_and_narrower_than_the_core_of_its_screw():
    for name in [*timber.SCREWS, *timber.LAGS]:
        mm, say = timber.pilot(name)
        shank = timber.LAGS[name][0] if name in timber.LAGS else timber.SCREWS[name]
        assert 0.35 * shank < mm < 0.72 * shank and say.endswith((" in", " mm")), name
    assert timber.pilot("M6") is None


def test_the_outline_prints_at_full_size_on_both_papers(tmp_path):
    bd = pytest.importorskip("build123d")
    from phlasma.request import pattern_pdf
    with bd.BuildPart() as p:
        with bd.BuildSketch(bd.Plane.XZ):
            bd.Polygon((0, 0), (254, 0), (254, 30), (30, 228), (0, 228), align=None)
        bd.extrude(amount=38.1)
    made = pattern_pdf.write(p.part, {"axis": "y", "holes": []}, {"grid": "in", "material": "white_oak", "grain": "x", "part": "shelf bracket", "name": "shelf-bracket"}, {"sheet": "one board"}, ["Saw it."], str(tmp_path))
    assert sorted(made) == ["pattern-a4.pdf", "pattern-letter.pdf"]
    for f, box in (("pattern-letter.pdf", b"/MediaBox"), ("pattern-a4.pdf", b"/MediaBox")):
        data = (tmp_path / f).read_bytes()
        assert data[:4] == b"%PDF" and len(data) > 2000 and box in data


def test_the_three_times_of_wood_is_explained_and_metal_keeps_its_own_words():
    hint = lambda text: next(i for i in make_spec.inputs(parse.parse(text)["job"]) if i["key"] == "limit_min_safety_factor")["hint"]
    assert "our choice" in hint("walnut shelf bracket 9 in deep, 7 in tall, 35 lb") and "our choice" not in hint("A steel shelf bracket 220 mm deep that holds 20 kg, two M8 bolts")


def test_a_heavy_bent_bar_says_why_it_is_no_lighter():
    said = lambda t: str(make_view.notes({"status": "verified", "winner": "angle_plain", "params": {"t": t}, "spec": {"process": "sheet"}}, {}))
    assert "four times as wide" in said(12.0) and "four times as wide" not in said(3.0)


@pytest.mark.parametrize("text,want", [
    ("a turned brass knob 30 mm diameter, 25 mm tall, M6 thread", "a brass standoff 30 mm diameter, 25 mm tall, M6 thread"),
    ("turned brass knob 1 1/4 in diameter 1 in long with a 1/4 in hole", "brass spacer 1 1/4 in diameter 1 in long with a 1/4 in hole"),
    ("A turned brass knob, 1 1/4 in diameter, 1 in tall, 1/4-20 thread", "A brass spacer, 1 1/4 in diameter, 1 in tall")])
def test_a_knob_is_offered_as_a_spacer_of_its_own_sizes(text, want):
    r = parse.parse(text)
    assert r["verb"] is None and "spacers" in r["refused"] and r["rest"]["text"] == want
    assert parse.parse(want)["verb"] == "make"
    if "1/4-20" in text:
        assert "without the thread" in r["rest"]["say"]


def test_other_parts_are_refused_as_before():
    assert "lathe" not in parse.parse("an oak knob 30 mm diameter")["refused"] and "lathe" not in parse.parse("a brass door handle")["refused"]
