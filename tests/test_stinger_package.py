"""the Stinger order package's own gates: what the laser should not cut goes to the drill table, a file SendCutSend would refuse is named, and a guide that misses a screw is"""
import os
import sys

import pytest

ezdxf = pytest.importorskip("ezdxf")
T = os.path.join(os.path.dirname(__file__), "..", "examples", "mech", "stinger_r14", "tools")
sys.path.insert(0, T)
import make_package as P      # noqa: E402
import package_docs as D      # noqa: E402


def plate(path, w, h, holes):
    d = ezdxf.new(); m = d.modelspace()
    c = [(0, 0), (w, 0), (w, h), (0, h)]
    for a, b in zip(c, c[1:] + c[:1]): m.add_line(a, b)
    for x, y, dia in holes: m.add_circle((x, y), dia / 2)
    d.saveas(path)


@pytest.fixture
def cut(tmp_path):
    (tmp_path / "cut").mkdir()
    return tmp_path


def test_holes_the_laser_should_not_cut_go_to_the_drill_table(cut):
    plate(cut / "cut" / "beam_0.500in.dxf", 100, 60, [(50, 30, 8), (20, 30, 3.4), (4, 30, 5.5), (90, 30, 5.5)])      # good, too small, too near the edge, good
    rows, summary, bad = P.split(cut / "cut", cut / "out")
    assert sorted((r[1], r[3]) for r in rows) == [(4, 5.5), (20, 3.4)] and bad == []
    left = [round(2 * e.dxf.radius, 2) for e in ezdxf.readfile(cut / "out" / "scs" / "beam_0.500in.dxf").modelspace() if e.dxftype() == "CIRCLE"]
    assert sorted(left) == [5.5, 8] and (cut / "out" / "jigs" / "beam_0.500in_jig.svg").read_text().count("<circle") == 2


def test_planted_thin_bridge_and_small_part_are_refused(cut):
    plate(cut / "cut" / "disc_0.250in.dxf", 60, 60, [(20, 30, 10), (32.1, 30, 10)])                                   # 2.1 mm between two holes, their bridge is 2.41
    plate(cut / "cut" / "tab_0.500in.dxf", 20, 40, [])
    _, _, bad = P.split(cut / "cut", cut / "out")
    assert len(bad) == 2 and "2.10 mm of metal between two cuts" in bad[0] and "under the smallest part" in bad[1]


def test_the_same_part_gives_the_same_file(cut):
    plate(cut / "cut" / "a_0.250in.dxf", 60, 60, [(20, 30, 10)])
    P.split(cut / "cut", cut / "o1"); P.split(cut / "cut", cut / "o2")
    assert (cut / "o1" / "scs" / "a_0.250in.dxf").read_bytes() == (cut / "o2" / "scs" / "a_0.250in.dxf").read_bytes()


def test_a_screw_the_model_does_not_have_is_named(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir(); (tmp_path / "docs" / "B.md").write_text("Fit it: {{s: base . foot}}. Then {{s: gone}}. {{cfg: stepper_z.position_max}} {{nothing}}")
    monkeypatch.setattr(D, "HERE", tmp_path)
    js = [dict(parts="base + foot", size="M6 x 20", head="countersunk", n=4, nut=False, torque=2.5, key="4", lock="", used=0), dict(parts="leg", size="M3 x 8", head="socket head", n=1, nut=False, torque=.8, key="2.5", lock="", used=0)]
    fails = []
    t = D.fill("B.md", {}, js, "[stepper_z]\nposition_max: 436 # top\n", fails)
    assert "**4 x M6 x 20 countersunk**" in t and " 436 " in t
    assert len(fails) == 2 and "gone" in fails[0] and "nothing" in fails[1] and [r["used"] for r in js] == [1, 0]


def test_an_instruction_that_no_firmware_reads_is_named():
    fw = "z_hold_tested --encoder MANUAL_STEPPER"
    assert D.unread("Set `z_hold_tested`, run `python3 x.py --encoder`, then `MANUAL_STEPPER STEPPER=pitch`, `tools/make_package.py`, `M4`.", fw) == []
    assert D.unread("Set `directions_checked` to `true` and run `x.py --jog-first`.", fw) == ["directions_checked", "--jog-first"]


def test_positions_made_from_another_cad_are_named(tmp_path):
    (tmp_path / "stinger.py").write_text("x = 1\n")
    (tmp_path / "poses.json").write_text('{"cad": "' + P.hashlib.sha256(b"x = 1\n").hexdigest()[:16] + '"}')
    (tmp_path / "safe_envelopes.json").write_text('{"cad_sha256": "db21001bf84ddc59"}')
    bad = P.poses_old(tmp_path, tmp_path)
    assert len(bad) == 1 and "safe_envelopes.json" in bad[0] and "firmware_sweep.py" in bad[0]


def test_the_banner_opens_up_only_when_every_check_passes(tmp_path):
    for n in ("BUILD.md", "ORDER.md", "OPEN_ITEMS.md", "CNC_RFQ.md", "PACKAGE_INDEX.md"): (tmp_path / n).write_text("@@BANNER@@ @@CHECKS@@")
    D.finish(tmp_path, {1: dict(title="t", ok=True, n=0)}, ["one"], [], {"rules": {}}, "2 Jan 2027")
    assert "DO NOT ORDER" in (tmp_path / "ORDER.md").read_text()
    (tmp_path / "ORDER.md").write_text("@@BANNER@@")
    D.finish(tmp_path, {1: dict(title="t", ok=True, n=0)}, [], [], {"rules": {}}, "2 Jan 2027")
    assert (tmp_path / "ORDER.md").read_text().startswith("Checked in CAD on 2 Jan 2027, not built. Nothing ordered.")
