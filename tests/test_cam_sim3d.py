"""cam_sim3d, the judge: closed-form volumes, then a correct hand-written program that must pass and broken copies that must each fail
(simulation only, nothing cut)."""
import json
import math
import re
import time
import zlib

import numpy as np
import pytest

pytest.importorskip("numba")
from phlasma.cad import cam_sim3d as S  # noqa: E402
from phlasma.cad.cam import parse_gcode  # noqa: E402
from phlasma.cad.cam3d_core import HeightField, Tool3, demo_dome, grid_for  # noqa: E402

HEAD = "G21 G17 G90 G94\nG0 Z5\nT1 M6\nS10000 M3\n"


def run(body, tool, stock=(-10, -10, -8, 20, 10, 0), px=0.1, **kw):
    return S.simulate3(parse_gcode(HEAD + body + "\nG0 Z5\nM30\n"), {1: tool}, stock, px=px, **kw)


FLAT, BALL, BULL = (lambda d=6.0, **k: Tool3(1, d, kind="flat", **k)), (lambda d=6.0, **k: Tool3(1, d, kind="ball", **k)), \
    (lambda d=6.0, rc=1.0, **k: Tool3(1, d, kind="bull", corner_r=rc, **k))


def helix_volume(a, r, D):
    """one falling turn of a flat cutter (radius r) on a circle of radius a: a point at radius p is under the cutter for +-phi of the turn and is left
    at the lowest tip over that range; integral over the turn is 2 pi^2 + 4 pi phi - 2 phi^2 (in units of D / 2 pi)"""
    p = np.linspace(max(0, a - r), a + r, 400001)
    p = 0.5 * (p[1:] + p[:-1])
    phi = np.arccos(np.clip((p * p + a * a - r * r) / (2 * p * a), -1, 1))
    f = (2 * math.pi ** 2 + 4 * math.pi * phi - 2 * phi * phi) * p
    return D / (2 * math.pi) * (f.sum() * (2 * r if a > r else a + r) / len(p))


CASES = {
    "slot": (FLAT(), "G0 X0.013 Y0.027\nG1 Z-2 F300\nX10.013", (6 * 10 + 9 * math.pi) * 2),
    "ball_slot": (BALL(), "G0 X0.013 Y0.027\nG1 Z-3 F300\nX10.013", 4.5 * math.pi * 10 + 18 * math.pi),
    "dimple": (BALL(), "G0 X0.013 Y0.027\nG1 Z-2 F300", math.pi * 4 * (3 - 2 / 3)),
    "ramp": (FLAT(), "G0 X0.013 Y0.027\nG1 Z0 F300\nX10.013 Z-2", 2 * 10 * 3 + 2 * 9 * math.pi),
    "helix": (FLAT(), "G0 X4.013 Y0.027\nG1 Z0 F300\nG3 X4.013 Y0.027 Z-2 I-4 J0", helix_volume(4, 3, 2)),
    "arc_ring": (FLAT(2.0), "G0 X5.013 Y0.027\nG1 Z-2 F300\nG2 X5.013 Y0.027 I-5 J0", math.pi * (36 - 16) * 2),
}


@pytest.mark.parametrize("name", CASES)
def test_closed_form_volumes(name):
    tool, code, want = CASES[name]
    err = [abs(run(code, tool, px=px).vol.sum() / want - 1) for px in (0.2, 0.1, 0.05)]
    print(name, "relative volume error at px 0.2 / 0.1 / 0.05:", " ".join(f"{e:.1e}" for e in err))
    assert err[1] < 3e-3 and err[2] < 1.5e-3
    assert abs(run(code, tool, px=0.1).vol.sum() / (1.03 * want) - 1) > 1e-2         # 3 % wrong volume would be seen


@pytest.mark.parametrize("tool", [FLAT(), BALL(), BULL(), BULL(6.0, 2.5)])
@pytest.mark.parametrize("code", ["G0 X-2.1 Y-3.3\nG1 Z-1 F300\nX9.7 Y4.2 Z-6", "G0 X-2.1 Y-3.3\nG1 Z-5 F300\nX3.7 Y4.2 Z-1",
                                  "G0 X4 Y0\nG1 Z-1 F300\nG2 X-1 Y-3.9 Z-3 I-4 J0", "G0 X4 Y0\nG1 Z-3 F300\nG3 X0 Y-4 I-4 J0", "G0 X4 Y0\nG1 Z-3 F300\nG2 X0 Y4 I-4 J0"])
def test_sweep_equals_brute_force(tool, code):
    """dense stamping can only miss the minimum from above: sim <= stamps, and sim is no lower than stamps by more than their step allows"""
    p = parse_gcode(HEAD + code)
    sim = S.simulate3(p, {1: tool}, (-10, -10, -8, 20, 10, 0), px=0.5)
    m = p["moves"][-1]
    n = 10000
    t = np.linspace(0, 1, n + 1)
    a, b = np.array(m["start"]), np.array(m["end"])
    if m["type"] == "arc":
        d, sw = S._arc_sweep(m)
        c, r = m["center"], m["r_start"]
        w = math.atan2(a[1] - c[1], a[0] - c[0]) + d * sw * t
        q = np.stack([c[0] + r * np.cos(w), c[1] + r * np.sin(w), a[2] + t * (b[2] - a[2])], 1)
    else:
        q = a + t[:, None] * (b - a)
    plunge = p["moves"][-2]["end"]
    worst_over = worst_under = 0.0
    for j in range(0, sim.hf.z.shape[0], 2):
        rho = np.hypot(sim.hf.xc[:, None] - q[:, 0], sim.hf.yc[j] - q[:, 1])
        z = np.minimum(0.0, (q[:, 2] + tool.profile(rho)).min(1))
        z = np.minimum(z, plunge[2] + tool.profile(np.hypot(sim.hf.xc - plunge[0], sim.hf.yc[j] - plunge[1])))
        e = sim.hf.z[j] - z
        rim = (np.abs(rho - tool.r).min(1) < 2e-3)                                     # stamping is unsure at the very rim
        worst_over, worst_under = max(worst_over, e[~rim].max()), max(worst_under, -e[~rim].min())
    assert worst_over < 2e-6 + 2 * sim.sweep_bound and worst_under < 0.02


def test_grid_aligned_edges():
    """cutter edges exactly on pixel edges, then exactly on pixel centres: the cut is right to the row, and no wall is called a gouge"""
    for off, rows in ((0.0, 60), (0.05, 61)):
        sim = run(f"G0 X0 Y{off}\nG1 Z-2 F300\nX10", FLAT())
        cut = sim.hf.z[:, 150] < -1
        assert cut.sum() == rows and abs(sim.hf.yc[cut].mean() - off) < 1e-9
        for wall in (3.0 + off, -3.0 + off):                                           # target wall exactly where the cutter edge is
            sg = np.sign(wall)
            tri = step_mesh(0.0, -2.0, wall, sg)
            s2 = run(f"G0 X-16 Y{off}\nG1 Z-2 F300\nX26", FLAT(), target=tri)
            v = S.verdict(s2)
            assert v["checks"]["gouge"], v["gouge"]
    s = run("G0 X0 Y0\nG1 Z0 F300\nX10", FLAT())                                        # tip exactly on the stock top removes nothing
    assert s.vol.sum() == 0 and not s.events
    s = run("G0 X0 Y0\nG0 Z0\nX10", FLAT())                                             # a rapid that touches without depth is not a crash
    assert not s.events
    s = run("G0 X-30 Y-30\nG1 Z-2 F300\nX-20", FLAT())                                  # wholly off the grid
    assert s.vol.sum() == 0


def step_mesh(top, low, wall, sg=1.0, lo=(-10, -10), hi=(20, 10)):
    """floor at `low` on the side of the wall y = wall that looks to -sg, top at `top` on the other"""
    a, b = (lo[1], wall) if sg > 0 else (wall, hi[1])
    c, d = (wall, hi[1]) if sg > 0 else (lo[1], wall)

    def quad(p, q, r, s):
        return [[p, q, r], [p, r, s]]
    x0, x1 = lo[0], hi[0]
    t = quad((x0, a, low), (x1, a, low), (x1, b, low), (x0, b, low)) + quad((x0, c, top), (x1, c, top), (x1, d, top), (x0, d, top))
    w = quad((x0, wall, low), (x1, wall, low), (x1, wall, top), (x0, wall, top))
    return np.array(t + ([q[::-1] for q in w] if sg < 0 else w), float)


@pytest.mark.parametrize("wall", [3.0, 3.033, 3.05, 3.08])
@pytest.mark.parametrize("sampled", [False, True])
def test_lateral_gouge_is_seen_beyond_the_stated_size(wall, sampled):
    """cutter pushed g into a wall, both target kinds: below the band nothing, above `lateral_gouge_mm` always a gouge; same for leftover"""
    tri = step_mesh(0.0, -5.0, wall)
    region = None
    for g, want in ((0.0, True), (0.004, True), (None, False)):
        sim0 = run("G0 X0 Y0\nG1 Z-5 F300", FLAT())
        tg = sim0.stock.like(S.as_target(tri, sim0.stock, -8).T) if sampled else tri
        if g is None:
            g = S.verdict(sim0, tg)["hidden"]["lateral_gouge_mm"] + 0.003
        sim = run(f"G0 X-16 Y{wall - 3 + g:.4f}\nG1 Z-5 F300\nX26", FLAT(), target=tg)
        region = np.abs(sim.hf.yc)[:, None] * np.ones_like(sim.hf.z) < 2
        v = S.verdict(sim, region=region)
        assert v["checks"]["gouge"] is want, (g, v["gouge"])
        if not want:
            assert v["gouge"]["depth_mm"] < 2.5 * g and v["gouge"]["max_height_diff_mm"] == pytest.approx(5.0)      # millimetres of wall, not of height


# ---------------------------------------------------------------- one correct program, and broken copies

def part(px=0.1):
    """40 x 30 x 12 block, top at 0: pocket (8, 8)-(32, 22), corner radius 4, floor -3 with a 1 mm floor fillet; ball groove x = 36, y 8..22, r 2, depth 1.5"""
    x0, y0, nx, ny = grid_for((0, 0, 40, 30), px)
    hf = HeightField(x0, y0, px, np.zeros((ny, nx)))
    X, Y = np.meshgrid(hf.xc, hf.yc)
    qx, qy = np.abs(X - 20) - 8, np.abs(Y - 15) - 3
    inside = 4 - (np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0))       # distance to the pocket wall
    fil = 1 - np.sqrt(np.maximum(1 - np.clip(1 - inside, 0, 1) ** 2, 0))
    pocket = np.where(inside > 0, -3 + fil, 0)
    e = np.hypot(X - 36, Y - np.clip(Y, 8, 22))
    groove = np.where(e < 2, np.minimum(0.5 - np.sqrt(np.maximum(4 - e * e, 0)), 0), 0)
    return hf.like(np.minimum(pocket, groove))


GOOD = """(hand-written; T1 bull 6 mm with 1 mm corners, T2 ball 4 mm)
G21 G17 G90 G94
G0 Z5
T1 M6
S12000 M3
G0 X12 Y15
Z0.5
G1 Z0 F300
X28 Z-1.5 F600
X12 Z-3
X28
X29
Y12 F800
G2 X28 Y11 I-1 J0
G1 X12
G2 X11 Y12 I0 J1
G1 Y18
G2 X12 Y19 I1 J0
G1 X28
G2 X29 Y18 I0 J-1
G1 Y12
G0 Z5
T2 M6
S15000 M3
G0 X36 Y8
Z0.5
G1 Z-1.5 F200
Y22 F500
G0 Z5
M5
M30
"""


def table(**kw):
    h = [[25.0, 50.0, 25.0]]
    t = {1: Tool3(1, 6.0, kind="bull", corner_r=1.0, flute_len=12, holder=h), 2: Tool3(2, 4.0, kind="ball", flute_len=10, holder=h)}
    t.update({v.id: v for v in kw.values()})
    return t


def judge(code, tools=None, px=0.1, **kw):
    return S.judge(code, tools or table(), (0, 0, -12, 40, 30, 0), part(px), px=px, limits=(0, 0, -12, 40, 30, 50), table_z=-12, **kw)


def failed(r):
    return {k for k, v in r["checks"].items() if v == "FAIL"}


@pytest.fixture(scope="module")
def good():
    return judge(GOOD)


def test_clean_program_passes(good, tmp_path):
    r, sim, v = good
    assert r["pass"], (r["checks"], r["events"], r["program_errors"], r["gouge"], r["leftover"])
    assert r["gouge"]["area_mm2"] == 0 and r["leftover"]["area_mm2"] == 0
    for px in (0.16, 0.08):                                                              # other grids: same answer (30 / 0.16 is not whole)
        assert judge(GOOD, px=px)[0]["pass"]
    r2 = S.report(sim, v, str(tmp_path / "d.png"), kc11=800.0, mc=0.25)
    json.dumps(r2, allow_nan=False)
    assert r2["removal"]["removed_mm3"] == pytest.approx(float((-sim.target.T).sum() * 0.01), rel=5e-3) and r2["removal"]["max_mm3_min"] > 0


MUTANTS = {
    "z_low_0.1": (lambda g: g.replace("X12 Z-3\n", "X12 Z-3.1\n"), {}, {"gouge"}),
    "z_high_0.1": (lambda g: g.replace("X12 Z-3\n", "X12 Z-2.9\n"), {}, {"leftover_reachable"}),
    "groove_low_0.1": (lambda g: g.replace("G1 Z-1.5 F200", "G1 Z-1.6 F200"), {}, {"gouge"}),
    "rapid_through_stock": (lambda g: g.replace("G1 Y12\nG0 Z5\n", "G1 Y12\nG0 X36 Y12\nG0 Z5\n"), {}, {"rapid", "gouge"}),
    "rapid_plunge": (lambda g: g.replace("G1 Z-1.5 F200", "G0 Z-1.5\nG1 F200"), {}, {"rapid"}),
    "missing_pass": (lambda g: g.replace("Y22 F500\n", ""), {}, {"leftover_reachable"}),
    "missing_contour": (lambda g: re.sub(r"Y12 F800\n.*?\nG1 Y12\n", "", g, flags=re.S), {}, {"leftover_reachable"}),
    "short_stickout": (lambda g: g, {"a": Tool3(1, 6.0, kind="bull", corner_r=1.0, flute_len=2.5, holder=[[2.5, 30, 25.0]])}, {"holder"}),
    "fat_shank": (lambda g: g, {"a": Tool3(1, 6.0, kind="bull", corner_r=1.0, flute_len=2.5, shank_d=8.0)}, {"shank"}),
    "short_flutes": (lambda g: g.replace("X28 Z-1.5 F600\nX12 Z-3\n", "Z-3\n"), {"a": Tool3(1, 6.0, kind="bull", corner_r=1.0, flute_len=2.0, shank_d=5.0)}, {"flute"}),
    "tool_small": (lambda g: g, {"a": Tool3(1, 5.6, kind="bull", corner_r=1.0)}, {"leftover_reachable"}),
    "tool_big": (lambda g: g, {"a": Tool3(1, 6.5, kind="bull", corner_r=1.0)}, {"gouge"}),
    "corner_sharp": (lambda g: g, {"a": Tool3(1, 6.0, kind="flat")}, {"gouge"}),
    "corner_big": (lambda g: g, {"a": Tool3(1, 6.0, kind="bull", corner_r=1.5)}, {"leftover_unreachable"}),
    "ball_small": (lambda g: g, {"b": Tool3(2, 3.5, kind="ball")}, {"leftover_reachable"}),
    "arc_swapped": (lambda g: g.replace("G2 X12 Y19 I1 J0", "G3 X12 Y19 I1 J0"), {}, {"leftover_reachable"}),     # the other 270 deg stay in the pocket
    "arc_centre_sign": (lambda g: g.replace("G2 X12 Y19 I1 J0", "G2 X12 Y19 I-1 J0"), {}, {"program", "gouge"}),
    "truncated": (lambda g: g[:g.index("G2 X12 Y19")], {}, {"program", "leftover_reachable"}),
    "truncated_late": (lambda g: g[:g.index("Y22 F500") + 9], {}, {"program"}),
    "off_table": (lambda g: g.replace("G0 X36 Y8\n", "G0 X36 Y-4\nY8\n"), {}, {"limits"}),
    "into_table": (lambda g: g.replace("Y22 F500\n", "Y22 F500\nG1 Z-12.5\n"), {}, {"table", "gouge", "limits"}),
    "no_feed": (lambda g: re.sub(r" F\d+", "", g), {}, {"program"}),
    "no_spindle": (lambda g: re.sub(r"S\d+ M3", "", g), {}, {"program"}),
    "toolchange_low": (lambda g: g.replace("G0 Z5\nT2", "T2"), {}, {"toolchange"}),
    "unknown_tool": (lambda g: g.replace("T2", "T7"), {}, {"program", "leftover_reachable"}),
    "unknown_code": (lambda g: g.replace("G0 X36 Y8", "G53 G0 X36 Y8"), {}, {"program"}),
    "header_lies": (lambda g: "(T1 D=8 Z=3 kind=bull)\n" + g, {}, {"program"}),
}


@pytest.mark.parametrize("name", MUTANTS)
def test_mutant_is_caught(name):
    edit, tools, want = MUTANTS[name]
    code = edit(GOOD)
    assert code != GOOD or tools
    r, sim, v = judge(code, table(**tools))
    print(name, sorted(failed(r)), "gouge", r["gouge"]["depth_mm"], "leftover", r["leftover"]["depth_mm"])
    assert not r["pass"] and want <= failed(r), (failed(r), r["events"], r["gouge"], r["leftover"])
    if name == "z_low_0.1":
        assert r["gouge"]["depth_mm"] == pytest.approx(0.1, abs=1e-3) and code.splitlines()[r["gouge"]["line"] - 1]
    if name == "rapid_through_stock":
        w = r["events"]["rapid"]["worst"]
        assert code.splitlines()[w["line"] - 1] == "G0 X36 Y12" and w["depth_mm"] == pytest.approx(3.0, abs=1e-3)
    if name == "corner_big":                                                             # its scallops could be cut, the floor fillet could not
        b = Tool3(1, 6.0, kind="bull", corner_r=1.2)
        assert failed(judge(code, table(a=b))[0]) == {"leftover_unreachable"} and judge(code, table(a=b), verdict_opts={"unreachable": "report"})[0]["pass"]
    if name == "short_stickout":
        assert r["events"]["holder"]["worst"]["depth_mm"] == pytest.approx(0.5, abs=1e-3)


def test_collision_is_judged_at_its_moment():
    """the same rapid is a crash before the slot is cut and fine after it; the final stock is the same"""
    cut, rap = "G0 X0 Y0\nG1 Z-2 F300\nX10\nG0 Z5\n", "G0 X0 Y0\nZ-2\nX10\nZ5\n"
    a, b = run(rap + cut, FLAT()), run(cut + rap, FLAT())
    assert {e["check"] for e in a.events} == {"rapid"} and not b.events
    assert np.array_equal(a.hf.z, b.hf.z)
    h = [[5.0, 30.0, 20.0]]                                                              # same for the holder: a deep slot, then clear the sides
    deep = "G0 X0 Y0\nG1 Z-4 F300\nX10\nZ-7\nX0\nG0 Z5"
    assert {e["check"] for e in run(deep, FLAT(flute_len=5, shank_d=5, holder=h)).events} == {"holder"}
    assert not run(deep, FLAT(flute_len=5, shank_d=5, holder=[[7.0, 30.0, 20.0]])).events
    assert {e["check"] for e in run(deep, FLAT(flute_len=5)).events} == {"shank"}        # a full-width shank rubs on the slot wall


def test_steep_fall_does_not_blame_the_holder_for_removed_stock():
    t = FLAT(flute_len=6, shank_d=5, holder=[[9.0, 30.0, 6.0]])
    s = run("G0 X0 Y0\nG1 Z0 F300\nX3 Z-8.5", t, stock=(-10, -10, -12, 20, 10, 0))
    assert not [e for e in s.events if e["check"] == "holder"]


def test_flutes_over_a_hollow():
    """skin 0.5 mm thick over a hollow, flutes 2 mm, neck thinner than the cutter, tip 6 mm down. Straight down: never more than 0.5 mm of stock along the flutes, the neck
    follows through a hole already cut, so an alarm of 4 mm is wrong. Then sideways with the tip 6 mm down: the skin stands 4 mm above the flutes, at the neck: alarm is right"""
    t = FLAT(flute_len=2, shank_d=5.0)
    u = np.full((200, 300), -0.5)
    down, side = "G0 X0 Y0\nG1 Z-6 F100", "G0 X0 Y0\nG1 Z-6 F100\nX10"
    depth = lambda code, under: [e["depth_mm"] for e in run(code, t, under=under).events if e["check"] == "flute"]  # noqa: E731
    assert depth(down, None) == [4.0] and depth(down, u) == []
    assert depth(side, None) == [4.0, 4.0] and depth(side, u) == [4.0]
    assert "shank" in {e["check"] for e in run(side, FLAT(flute_len=2), under=u).events}
    assert depth("G0 X0 Y0\nG1 Z0 F100\nX1 Z-6", u) != []                                # down a ramp: the neck does meet it
    assert depth(down, np.full_like(u, -2.5)) == [0.5] and depth(down, np.full_like(u, -2.0)) == []      # the skin itself longer than the flutes
    assert np.array_equal(run(side, t).hf.z, run(side, t, under=u).hf.z)                  # only the flute check listens to it


def test_centre_plunge():
    code = "G0 X0 Y0\nG1 Z-1 F100\nX10 F300"
    assert [e["check"] for e in run(code, FLAT(), non_center_cutting={1}).events] == ["centre_plunge"]
    assert not run(code, FLAT()).events
    assert not run("G0 X0 Y0\nG1 Z0 F100\nX10 Z-1\nX0", FLAT(), non_center_cutting={1}).events            # a ramp
    two = "G0 X0 Y0\nG1 Z0 F100\nX10 Z-1\nX0\nG0 Z5\nX5\nG1 Z-1"                                           # down into the open slot
    assert not run(two, FLAT(), non_center_cutting={1}).events


def test_fixtures():
    t = FLAT(holder=[[20.0, 40.0, 30.0]])
    code = "G0 X0 Y0\nG1 Z-2 F300\nX10"
    hit = run(code, t, fixtures=[(12.9, -2, -8, 15, 2, 3)]).events
    assert hit[0]["check"] == "fixture" and hit[0]["part"] == "cutter" and hit[0]["depth_mm"] == pytest.approx(5.0) and hit[0]["pos"][0] == pytest.approx(9.9, abs=1e-3)
    assert not run(code, t, fixtures=[(13.0, -2, -8, 15, 2, 3)]).events                                    # exactly touching
    assert run(code, t, fixtures=[(24, -2, -8, 26, 2, 19)]).events[0]["part"] == "holder"
    arc = "G0 X5 Y0\nG1 Z-2 F300\nG3 X-5 Y0 I-5 J0"
    assert run(arc, t, fixtures=[(-1, 7, -8, 1, 9, 3)]).events and not run(arc.replace("G3", "G2"), t, fixtures=[(-1, 7, -8, 1, 9, 3)]).events


def test_unreachable_is_split_and_fails_by_default():
    """square-cornered pocket with a 6 mm cutter: only the four corners stay, (1 - pi/4) r^2 each; a 2 mm wide slot no tool enters"""
    hf = S.box_stock((0, 0, -8, 30, 20, 0), 0.1)
    X, Y = np.meshgrid(hf.xc, hf.yc)
    z = np.where((X > 4) & (X < 20) & (Y > 4) & (Y < 16), -2.0, 0.0)
    code = HEAD + "G0 X7 Y7\nG1 Z-2 F300\nX17\nY13\nX7\nY7\nY10\nX17\nG0 Z5\nM30\n"
    a = {"tools": {1: FLAT()}, "stock": (0, 0, -8, 30, 20, 0), "px": 0.1}
    r, _, _ = S.judge(code, target=hf.like(z), **a)
    assert failed(r) == {"leftover_unreachable"} and r["leftover_unreachable"]["islands"] == 4 and r["leftover_reachable"]["area_mm2"] == 0
    g = np.arange(0.005, 3, 0.01)
    U, V = np.meshgrid(g, g)                                                             # distances from the two walls of one corner
    out = np.hypot(3 - U, 3 - V) > 3
    lo, hi = (4 * 1e-4 * (out & (np.minimum(U, V) > b)).sum() for b in (0.2, 0.05))      # nearer to a wall than the limit or the 1 px band: in tolerance
    assert lo < r["leftover_unreachable"]["area_mm2"] < hi
    assert S.judge(code, target=hf.like(z), verdict_opts={"unreachable": "report"}, **a)[0]["pass"]
    small = {"reach_tools": [FLAT(), FLAT(1.0)], "unreachable": "report"}                                  # a 1 mm tool would get (most of) it
    assert "leftover_reachable" in failed(S.judge(code, target=hf.like(z), verdict_opts=small, **a)[0])
    short = {"reach_tools": [FLAT(), Tool3(2, 1.0, kind="flat", flute_len=0.04, shank_d=6.0)], "unreachable": "report"}      # but not with a thick shank
    assert "leftover_reachable" not in failed(S.judge(code, target=hf.like(z), verdict_opts=short, **a)[0])
    slot = np.where((X > 24) & (X < 26) & (Y > 4) & (Y < 16), -2.0, z)
    r, _, _ = S.judge(code, target=hf.like(slot), **a)
    assert r["leftover_unreachable"]["islands"] == 5 and r["leftover_unreachable"]["depth_mm"] == pytest.approx(1.05, abs=0.1)
    cut = code.replace("X7\nY7\nY10", "X7\nY10")                                                           # one side of the pocket not finished
    assert "leftover_reachable" in failed(S.judge(cut, target=hf.like(z), verdict_opts={"unreachable": "report"}, **a)[0])


def test_swapped_half_circle_is_a_gouge():
    code = "G0 X5 Y-2\nG1 Z-2 F300\nG3 X-5 Y-2 I-5 J0"
    want = run(code, FLAT(), stock=(-12, -12, -8, 12, 12, 0)).hf
    for c, ok in ((code, True), (code.replace("G3", "G2"), False)):
        v = S.verdict(run(c, FLAT(), stock=(-12, -12, -8, 12, 12, 0)), want)
        assert v["checks"]["gouge"] is ok and v["checks"]["leftover_reachable"] is ok


def dome_program(dz=0.0, skip=None, step=0.4, r=3.0):
    """ball on the analytic dome (cap R 30, centre z -20, on a plate at 0): tip height = upper envelope of the two offset surfaces"""
    out, xs, flip = [HEAD.replace("Z5", "Z12") + "G0 X-33 Y-30"], np.arange(-30, 30.01, 0.5), 1
    for k, y in enumerate(np.arange(-30, 30.01, step)):
        if skip and skip[0] <= k < skip[1]:
            continue
        z = np.maximum(np.sqrt(np.maximum((30 + r) ** 2 - xs ** 2 - y * y, 0)) - 20 - r, 0) + dz
        p = np.stack([xs, np.full_like(xs, y), z], 1)[::flip]
        flip = -flip
        out.append(f"G0 Z12\nX{p[0, 0]:.4f} Y{y:.4f}\nG1 Z{p[0, 2]:.4f} F500")
        out += [f"X{a:.4f} Z{c:.4f}" for a, _b, c in p[1:]]
    return "\n".join(out + ["G0 Z12", "M30"])


def test_dome_mesh_target():
    """a real mesh target and near-net stock: a clean raster passes, 0.1 mm low or high and three missing lines do not. The ring around the dome's foot is
    left out of the leftover check: lines 0.4 mm apart do not follow that corner, and the judge says so without `region`."""
    tri = demo_dome()
    x0, y0, nx, ny = grid_for((-30, -30, 30, 30), 0.25)
    st = HeightField(x0, y0, 0.25, np.zeros((ny, nx)))
    st.z[:] = S.as_target(tri, st).T + 1.0
    a = dict(tools={1: BALL(holder=[[30, 60, 40]])}, stock=st, target=tri, bottom=-5, verdict_opts={"unreachable": "report"})
    assert failed(S.judge(dome_program(), **a)[0]) == {"leftover_reachable"}
    X, Y = np.meshgrid(st.xc, st.yc)
    a["verdict_opts"]["region"] = np.abs(np.hypot(X, Y) - math.sqrt(500)) > 2
    ok = S.judge(dome_program(), **a)[0]
    assert ok["pass"], (ok["checks"], ok["gouge"], ok["leftover"])
    assert failed(S.judge(dome_program(-0.1), **a)[0]) == {"gouge"}
    assert "leftover_reachable" in failed(S.judge(dome_program(0.1), **a)[0])
    assert failed(S.judge(dome_program(skip=(70, 73)), **a)[0]) == {"leftover_reachable"}
    with pytest.raises(ValueError, match="winding"):
        S.as_target(tri[:, ::-1], st)


def test_distance_to_surface():
    """binned nearest-facet search against every facet of a folded surface, and against closed forms on the step"""
    rng = np.random.default_rng(1)
    st = S.box_stock((-10, -10, -8, 20, 10, 0), 0.5)
    tri = S.as_target(st.like(rng.uniform(-8, 0, st.z.shape)), st).tri
    P = np.stack([rng.uniform(-10, 20, 200), rng.uniform(-10, 10, 200), rng.uniform(-9, 2, 200)], 1)
    d = S._Near(S.Target(st.z, tri, True), st)(P, np.full(200, 1e3))[0]
    assert np.allclose(d, [math.sqrt(min(S._pt_tri(*p, t, np.inf) for t in tri)) for p in P[:200]], atol=1e-9)
    q = S._Near(S.as_target(step_mesh(0.0, -5.0, 3.0), st), st)
    d, nz = q(np.array([[0, 2.8, -2], [0, 3.3, -2], [0, 0, -4], [0, 3.3, -0.1], [0, 2.0, -6.0]]), np.full(5, 50.0))
    assert np.allclose(d, [0.2, 0.3, 1.0, 0.1, 1.0]) and np.allclose(nz, [0, 0, 1, 1, 1])


def test_undercut_is_not_hidden():
    lid = np.array([[[0, 4, 5], [5, 9, 5], [5, 4, 5]]], float)                            # one facet that looks down at z 5
    tri = np.concatenate([step_mesh(6.0, 0.0, 3.0), lid])
    st = S.box_stock((-10, -10, 0, 20, 10, 6), 0.25)
    assert S.as_target(tri, st, 0.0).undercut_mm2 == pytest.approx(12.5)
    v = S.verdict(S.simulate3(parse_gcode(GOOD), table(), st), tri)
    assert not v["checks"]["undercut"]


def test_png_is_black_where_the_part_is_right(good, tmp_path):
    def pixels(path):
        b = open(path, "rb").read()
        w, h = int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
        i = b.index(b"IDAT")
        raw = np.frombuffer(zlib.decompress(b[i + 4:i + 4 + int.from_bytes(b[i - 4:i], "big")]), np.uint8).reshape(h, 1 + 3 * w)
        return raw[:, 1:].reshape(h, w, 3)
    assert pixels(S.deviation_png(good[2], str(tmp_path / "a.png"))).max() == 0
    _, _, v = judge(MUTANTS["missing_pass"][0](GOOD))
    im = pixels(S.deviation_png(v, str(tmp_path / "b.png")))
    lit = im.max(2) > 0
    assert 0 < lit.mean() < 0.1 and not lit[:, :im.shape[1] * 3 // 4].any()                # only the groove on the right


def test_removal_rate():
    s = run("G0 X-16 Y0\nG1 Z-2 F600\nX26", FLAT())
    r = S.removal(s, 800.0, 0.25)
    assert r["per_move_mm3_min"].max() == pytest.approx(6 * 2 * 600 * 30 / 42, rel=1e-2)       # 30 mm of stock on a 42 mm move
    assert r["max_axial_mm"] == pytest.approx(2.0)
    s = run("G0 X-16 Y0\nG1 Z-2 F600\n" + "\n".join(f"X{x:.2f}" for x in np.arange(-15.97, 26, 0.03)), FLAT())
    assert S.removal(s)["max_mm3_min"] == pytest.approx(7200, rel=0.1)                          # pixel noise of 0.03 mm moves is averaged out


def test_speed():
    rng = np.random.default_rng(0)
    n, hf = 10000, S.box_stock((0, 0, -30, 60, 60, 0), 0.1)
    w = np.cumsum(rng.normal(0, 0.05, n))
    p = np.stack([30 + 25 * np.cos(w), 30 + 25 * np.sin(2 * w), -2 - 20 * np.linspace(0, 1, n)], 1)
    p = p[:1] + np.cumsum(np.vstack([[[0, 0, 0]], np.clip(np.diff(p, axis=0), -0.3, 0.3)]), 0)
    mv = [{"type": "line", "start": tuple(a), "end": tuple(b), "feed": 500.0, "tool": 1, "line": i} for i, (a, b) in enumerate(zip(p[:-1], p[1:]))]
    t = {1: BULL(holder=[[25, 60, 40]])}
    S.simulate3(mv[:5], t, hf)
    t0 = time.time()
    S.simulate3(mv, t, hf)
    dt = time.time() - t0
    print(f"{n} moves on {hf.z.shape}: {dt:.1f} s")
    assert dt < 10
