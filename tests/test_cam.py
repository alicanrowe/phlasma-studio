"""cam: 2.5D milling CAM judged by deterministic replay of its own G-code (simulation only, nothing cut).
1 pocket removed / no gouge, 2 adaptive engagement bound vs offset corner spike, 3 chip thinning vs two published worked examples,
4 Kienzle force from the ISCAR 6061 table row (simulator vs closed form), 5 G-code parses back with consistent arcs, 6 cycle time vs simple models."""
import math

import pytest

pytest.importorskip("shapely")
from shapely.geometry import box  # noqa: E402

from phlasma.cad import cam as C  # noqa: E402

PX = 0.1                      # simulator pixel (mm)
BAND = 2 * PX                 # pixels within this distance of a design boundary are not judged
TOL_ENG = 1.0                 # deg: adaptive engagement may exceed the commanded limit by at most this (measurement tolerance)
POCKET = box(-16, -6, 16, 6).buffer(4, quad_segs=16)          # the demo bracket's 40 x 20 R4 pocket, 4 mm deep
STOCK = box(-25, -15, 25, 15)
TOOL = C.Tool(1, 6.0, 3, vc_m_min=250.0, fz_mm=0.04, max_rpm=18000)   # assumed demo inputs, not recommendations


def _run(build, text_edit=None):
    p = C.Program()
    p.use(TOOL)
    stats = build(p)
    text = C.write_gcode(p)
    if text_edit:
        text = text_edit(text)
    parsed = C.parse_gcode(text)
    dex, per = C.simulate(parsed, STOCK, px=PX)
    return stats, parsed, per, C.check_region(dex, [(POCKET, -4.0)], BAND)


def _adaptive_finish(p, finish=True):
    st = C.adaptive(p, POCKET, TOOL, z_bottom=-4.0, max_engagement_deg=70.0, stock_to_leave=0.2)
    if finish:
        C.profile(p, POCKET, TOOL, side="inside", z_bottom=-4.0, stepdown=4.0, ae=0.2, tag="finish")
    return st


@pytest.fixture(scope="module")
def adaptive_run():
    return _run(_adaptive_finish)


@pytest.fixture(scope="module")
def offset_run():
    return _run(lambda p: C.pocket_offset(p, POCKET, TOOL, z_bottom=-4.0, stepover=2.4))


def _max_eng(per, prefix):
    return max((r["eng_max"] for r in per if (r["tag"] or "").startswith(prefix)), default=0.0)


# 1 ------------------------------------------------------------------ pocket removed, no gouge
def test_pocket_removed_without_gouge(adaptive_run, offset_run):
    for name, (_, parsed, per, chk) in (("adaptive+finish", adaptive_run), ("offset", offset_run)):
        assert not parsed["errors"], name
        assert chk["stock_left_px"] == 0, (name, chk)
        assert chk["gouge_px"] == 0, (name, chk)
        assert not any(r.get("rapid_into_material") for r in per), name
        print(name, chk)


def test_checker_sees_stock_left_and_gouges():
    _, _, _, chk = _run(lambda p: _adaptive_finish(p, finish=False))
    assert chk["stock_left_px"] > 0                                # the 0.2 mm stock to leave is still there
    gouge = lambda t: t.replace("(tag finish)", "(tag finish)\nG1 X0 Y8.5 Z-4 F500\nG1 X0 Y4\n", 1)   # a move 1.5 mm into the wall
    _, _, _, chk = _run(_adaptive_finish, gouge)
    assert chk["gouge_px"] > 0


# 2 ------------------------------------------------------------------ engagement: adaptive bound vs offset corner spike
def test_adaptive_bounds_engagement_offset_spikes(adaptive_run, offset_run):
    st, _, per, _ = adaptive_run
    a_max = _max_eng(per, "adaptive")
    assert a_max <= st["limit_deg"] + TOL_ENG, a_max
    straight = C.engagement_deg(2.4, 6.0)                          # 78.46 deg on a straight wall at 2.4 mm stepover
    _, parsed, per_o, _ = offset_run
    outer = [r for r in per_o if r["tag"] == "pocket_offset_L1"]
    last_straight = outer[-1]["eng_max"]                           # loop's last segment ends at its start point: no corner ahead
    corner = max(r["eng_max"] for r in outer)
    assert abs(last_straight - straight) < 1.0, (last_straight, straight)
    assert corner > straight + 45.0 and corner > a_max + 60.0, (corner, a_max)
    print(f"adaptive max {a_max:.2f} deg (limit {st['limit_deg']}); offset straight {last_straight:.2f} (theory {straight:.2f}), corner {corner:.2f}, "
          f"innermost loop (slot) {_max_eng(per_o, 'pocket_offset_L2'):.1f}; finish pass {_max_eng(per, 'finish'):.2f}")


# 3 ------------------------------------------------------------------ chip thinning: published worked examples
def test_chip_thinning_harvey_hem_guidebook():
    # Harvey Performance Co., "HEM Guidebook" (2017), ch. "How to Combat Chip Thinning", Figs 1-2: at 12.7 % step over the tool engagement
    # angle is 41.8 deg and the feed per tooth is 1.5x the max chip thickness. https://www.basstool.com/pdf/promos/HEM_Guidebook.pdf
    d = 1.0
    assert abs(C.engagement_deg(0.127 * d, d) - 41.8) < 0.05
    assert abs(C.chip_thinning_factor(0.127 * d, d) - 1.5) < 0.05      # published to one decimal: 1.502


def test_chip_thinning_tormach():
    # Tormach, "Chip Thinning and Why You Should Cut More Aggressively" (B. Warfield, (c) 2024): 1/2 in end mill, 0.100 in cut width,
    # target chip load 0.0028 in -> 0.0035 in feed per tooth. https://tormach.com/articles/chip-thinning-cut-aggressively
    assert abs(C.adjusted_chipload(0.0028, 0.100, 0.5) - 0.0035) < 0.00005


# 4 ------------------------------------------------------------------ Kienzle force, 6061 constants from the ISCAR table
KC11, MC = C.MATERIALS["6061-T6"]["kc11_N_mm2"], C.MATERIALS["6061-T6"]["mc"]   # 800 N/mm2, 0.25: ISCAR material group 22


def test_kienzle_table_values_and_closed_form():
    assert (KC11, MC) == (800.0, 0.25)
    kc = C.kienzle_kc(0.05, KC11, MC)                               # 800 * 0.05^-0.25
    assert abs(kc - 1691.794) < 0.01
    assert abs(C.kienzle_fc(0.05, 6.0, KC11, MC) - 507.538) < 0.01   # one edge, h = 0.05 mm, b = 6 mm


@pytest.mark.parametrize("ae", [6.0, 1.5, 0.6])
def test_kienzle_force_from_simulated_engagement(ae):
    """mean tangential force of a 3-flute 6 mm cutter, fz 0.05 mm, ap 6 mm, in 6061 (ISCAR group 22), from the simulator's engagement on the
    dexel stock vs the closed form (z / 2 pi) * integral of kc1.1 * ap * (fz cos a)^(1 - mc) over the engaged arc: within 1 %"""
    from scipy.integrate import quad
    z, fz, ap, d = 3, 0.05, 6.0, 6.0
    stock = box(-20, -10, 20, ae - 3.0) if ae < d else box(-20, -10, 20, 10)
    text = "(T1 D=6 Z=3 kind=endmill)\nG21 G17 G90\nT1 M6\nS10000 M3\nG0 X-15 Y0 Z5\nG0 Z-6\nG1 X10 F1500\nM30\n"   # 1500 = 10000 * 3 * 0.05
    dex, per = C.simulate(C.parse_gcode(text), stock, px=0.05, kc11=KC11, mc=MC, margin=4)
    a1 = -math.pi / 2 if ae >= d else math.asin(1 - 2 * ae / d)
    ref = z / (2 * math.pi) * KC11 * ap * quad(lambda a: (fz * math.cos(a)) ** (1 - MC), a1, math.pi / 2)[0]
    got = per[-1]["f_mean_max"]
    assert abs(got / ref - 1) < 0.01, (ae, got, ref)
    assert abs(per[-1]["eng_max"] - C.engagement_deg(ae, d)) < 0.5
    print(f"ae {ae}: mean Fc sim {got:.2f} N, closed form {ref:.2f} N, error {100 * (got / ref - 1):+.3f} %")


# 5 ------------------------------------------------------------------ G-code round trip, arcs, the bracket
@pytest.fixture(scope="module")
def bracket():
    return C.run_job(C.demo_job(), None)


def test_bracket_gcode_parses_and_arcs_consistent(bracket):
    rep, _, text = bracket
    parsed = C.parse_gcode(text)
    assert not parsed["errors"]
    arcs = [m for m in parsed["moves"] if m["type"] == "arc"]
    assert len(arcs) > 20
    assert max(abs(m["r_start"] - m["r_end"]) for m in arcs) < 1e-3
    assert C.NOTE in text and text.startswith("(phlasma cam")
    assert sum(1 for m in parsed["moves"] if m.get("drill") and m["type"] == "line") == 4 * 6    # G83: 7.8 mm from R1 to Z-6.8 at Q1.5 = 6 pecks
    assert rep["sim"]["gouge_px"] == 0 and rep["sim"]["stock_left_px"] == 0 and rep["rapids_into_material"] == 0
    print({k: rep[k] for k in ("arcs", "arc_radius_mismatch_max_mm", "gcode_lines")}, rep["sim"])


def test_writer_parser_round_trip():
    p = C.Program()
    p.use(TOOL)
    C.profile(p, POCKET, TOOL, side="outside", z_bottom=-2.0, stepdown=1.0, tabs=2)
    parsed = [m for m in C.parse_gcode(C.write_gcode(p))["moves"] if m["tag"] is not None]     # tag None: the header's G0 Z5
    mine = [m for m in p.moves if m["type"] in ("rapid", "line", "arc")]
    assert len(mine) == len(parsed)
    for a, b in zip(mine, parsed):
        assert a["type"] == b["type"] and math.dist(a["end"], b["end"]) < 1e-4
        if a["type"] == "arc":
            assert a["cw"] == b["cw"] and math.dist(a["center"], b["center"]) < 2e-4


# 6 ------------------------------------------------------------------ cycle time
def test_cycle_time_trapezoid_and_planner(bracket):
    one = C.parse_gcode("G21 G90\nG1 X100 F3000\n")
    ct = C.cycle_time(one, accel=500.0)
    assert abs(ct["junction_s"] - (100 / 50 + 50 / 500)) < 1e-6           # L/v + v/a from rest to rest
    assert abs(ct["feed_only_s"] - 2.0) < 1e-9
    short = C.cycle_time(C.parse_gcode("G21 G90\nG1 X1 F3000\n"), accel=500.0)
    assert abs(short["junction_s"] - 2 * math.sqrt(1 / 500)) < 1e-6        # never reaches feed: triangle profile
    split = C.cycle_time(C.parse_gcode("G21 G90\nG1 X25 F3000\nX50\nX75\nX100\n"), accel=500.0)
    assert abs(split["junction_s"] - ct["junction_s"]) < 1e-6              # collinear junctions do not slow down
    assert split["stop_each_move_s"] > split["junction_s"]
    rep = bracket[0]["cycle_time"]
    assert rep["feed_only_s"] < rep["junction_s"] < rep["stop_each_move_s"]
    print(rep)
