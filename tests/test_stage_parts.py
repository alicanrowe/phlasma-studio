"""The parts that hold the two-axis stage together (phlasma/cad/stage_parts.py): every size the stage can pick fits, and the check that says so can fail."""
import copy

import pytest

from phlasma.cad import stage as S
from phlasma.cad import stage_parts as SP

M17, M23 = "17HS19-2004S1", "23HS30-2804S"


def made(x, y, motors, rails, bt=20):
    job = {"x_travel_mm": x, "y_travel_mm": y, "_base_thickness_mm": bt}
    mot = dict(zip("xy", motors))
    rl = dict(zip("xy", rails))
    from phlasma.cad import design as DS
    design, cuts = S.undrilled(job, rl, mot)
    _, built = DS.build_design(design, None)
    plates = {k: SP.drill(built[k]["solid"], cuts[k]) for k in ("base", "ycar", "xcar")}
    return S.layout(job, rl, mot, bt), plates


@pytest.mark.parametrize("x,y,motors,rails", [(200, 150, (M17, M17), ("MGN9C", "MGN9C")), (100, 100, (M17, M23), ("MGN9C", "MGN15H")), (300, 200, (M23, M23), ("MGN15C", "MGN15C")), (200, 300, (M23, M23), ("MGN12H", "MGN12H"))])
def test_everything_fits_and_every_screw_has_its_hole(x, y, motors, rails):
    lay, plates = made(x, y, motors, rails)
    got = SP.fit(lay, {"x": 8.0, "y": 8.0}, plates)
    assert got["worst"][0] <= SP.LIMIT, got["worst"]
    assert got["in_their_holes"] == got["screws"] > 80 and got["astray"] == []


def test_the_fit_check_can_fail():
    lay, plates = made(200, 150, (M17, M17), ("MGN9C", "MGN9C"))
    from build123d import Pos
    moved = {**plates, "ycar": Pos(1.5, 0, 0) * plates["ycar"]}           # a plate drilled 1.5 mm to one side
    got = SP.fit(lay, {"x": 8.0, "y": 8.0}, moved)
    assert got["in_their_holes"] < got["screws"] and got["astray"]
    near = copy.deepcopy(lay)
    near["y"]["axis"] -= 2.0                                               # the screw line set 2 mm low
    assert SP.fit(near, {"x": 8.0, "y": 8.0}, plates)["worst"][0] > SP.LIMIT


def test_the_shopping_list_names_the_brackets_and_their_makers():
    lay, _ = made(200, 150, (M17, M23), ("MGN9C", "MGN15H"))
    chosen = {"x": {"motor": M17, "lead_mm": 8.0, "run_current_a": 1.0}, "y": {"motor": M23, "lead_mm": 8.0, "run_current_a": 1.0}}
    said = " ".join(str(r) for r in SP.buy(lay, chosen))
    for what in ("2266", "2258", "KSTM-08", "MCL-8-F", "FCMR19", M17, M23):
        assert what in said, what


def test_threads_in_a_thick_plate_stop_where_the_sheet_says():
    """2 d of thread in aluminium: nord-lock.com/insights/bolting-tips/2015/the-experts-thread-engagement-in-a-tapped-hole; a form C tap, for blind holes, needs 2 to 3 pitches more: voelkel.com/en/blog/form-b-or-form-c-machine-taps"""
    from phlasma.cad.sheet import COARSE, full_thread
    lay, plates = made(200, 150, (M17, M17), ("MGN9C", "MGN9C"))
    cut = {c["id"]: c for c in SP.cuts(lay)["base"]}
    for hole, d, n in (("y_rail_holes", 3, 30), ("y_support_holes", 4, 4)):
        full, deep = SP.threaded(d, 20)
        assert 2 * d <= full <= 3 * d and deep >= full + 3 * COARSE[d] and deep < 20
        assert cut[hole]["depth"] == deep and cut[hole]["z0"] + deep == 20 and len(cut[hole]["at"]) == n
        assert full_thread(f"M{d}", deep) == full          # what the drawing prints
        longest = max(q["L"] + q["at"][2] * -1 for q in SP.screws("y", lay["y"]) if q["set"] == hole.split("_")[1] + "_screws" and q["dir"] == (0, 0, -1))
        assert d <= longest <= full          # and every screw ends inside the full thread
    assert SP.threaded(3, 12) is None and all(c["depth"] is None for c in SP.cuts(lay)["ycar"] if c["id"] == "x_rail_holes")
    bottom = [f for f in plates["base"].faces() if abs(f.center().Z) < 1e-6]
    assert sum(abs(e.radius - SP.TAP[3] / 2) < 1e-6 for f in bottom for e in f.edges() if str(e.geom_type).endswith("CIRCLE")) == 0
    assert any("11 mm for 9 mm of full thread" in t and "15 mm for 12 mm" in t for t in SP.todo(lay))
