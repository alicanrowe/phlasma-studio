"""Loads that a symmetry cut would swallow (solid_common.check_mirror), in every solid tool. Simulation only, nothing built."""
import pytest

bd = pytest.importorskip("build123d")
pytest.importorskip("netgen")
from phlasma.cad import solid_buckling as SB  # noqa: E402
from phlasma.cad import solid_fatigue as FA  # noqa: E402
from phlasma.cad import solid_fea as SF  # noqa: E402
from phlasma.cad import solid_plastic as SP  # noqa: E402
from phlasma.core.jobs import BadJob  # noqa: E402

LOW = (bd.Align.MIN,) * 3
ST = {"E_mpa": 2e5, "nu": 0.3, "yield_mpa": 355}


def at(axis, v):
    return {"select": {"plane": axis, "at": v}}


def part(tmp_path, *size):
    p = str(tmp_path / "p.step")
    bd.export_step(bd.Box(*size, align=LOW), p)
    return p


HALF = [at("x", 0), {**at("y", 0), "dofs": "y"}]
SIDE = [{**at("x", 60), "force": [0, -200, 0]}]


def tools(geo, fixes, loads, **k):
    base = {"geometry": geo, "maxh_mm": 8, "fixes": fixes, **ST, **k}
    return {"solid_fea": lambda: SF.static_check({**base, "loads": loads}, ""),
            "solid_buckling": lambda: SB.buckling_check({**base, "loads": loads}, ""),
            "solid_plastic": lambda: SP.plastic_check({**base, "loads": loads, "min_collapse_factor": 1.2}, ""),
            "solid_fatigue": lambda: FA.fatigue_fe_check({"geometry": geo, "maxh_mm": 8, "fixes": fixes, "material": "1018_cold_drawn", "load_cases": {"a": loads}, "cycles": [{"max": {"a": 1}, "min": {"a": 0}, "count": 1e5}], **k}, "")}


@pytest.mark.parametrize("tool", ["solid_fea", "solid_buckling", "solid_plastic", "solid_fatigue"])
@pytest.mark.parametrize("said", [{}, {"symmetry": True}])
def test_side_load_into_the_cut_is_refused_everywhere(tmp_path, tool, said):
    """half of a bar that bends about its weak way: the plane took the whole load and nothing bent"""
    with pytest.raises(BadJob, match="plane swallows the load"):
        tools(part(tmp_path, 60, 5, 20), HALF, SIDE, **said)[tool]()


def test_contact_body_with_a_load_into_its_cut(tmp_path):
    from phlasma.cad import solid_contact as C
    pad = {"geometry": {"box": [[0, 0, 10], [10, 10, 20]]}, "maxh_mm": 5, **ST, "fixes": [{**at("x", 0), "dofs": "x"}, {**at("y", 0), "dofs": "n"}], "loads": [{**at("z", 20), "force": [0, -50, -500]}]}
    with pytest.raises((BadJob, ValueError), match="plane swallows the load"):
        C.contact_check({"bodies": {"pad": pad}, "contacts": [{"a": "pad", "select_a": at("z", 10)["select"], "rigid": {"plane": {"point": [0, 0, 10], "normal": [0, 0, 1]}}}], "min_factor_of_safety": 1.5}, "")


def test_a_real_guide_takes_the_load(tmp_path):
    r = SF.static_check({"geometry": part(tmp_path, 60, 5, 20), "maxh_mm": 8, **ST, "fixes": HALF, "loads": SIDE, "symmetry": False}, "")
    assert r["pass"]


def test_a_pinch_needs_an_answer(tmp_path):
    """half a fork: its foot is clamped, the prong is pressed towards the cut. The same load on the other prong is a pinch, without it the fork is pushed over"""
    fork = bd.Box(20, 15, 10, align=LOW) + bd.Pos(20, 10, 0) * bd.Box(40, 5, 10, align=LOW)
    bd.export_step(fork, str(tmp_path / "p.step"))
    job = {"geometry": str(tmp_path / "p.step"), "maxh_mm": 6, **ST, "fixes": HALF, "loads": [{**at("x", 60), "force": [0, -50, 0]}], "corner_radius_mm": 1}
    with pytest.raises(BadJob, match="a pinch"):
        SF.static_check(job, "")
    assert SF.static_check({**job, "symmetry": True}, "")["rows"]


def test_symmetric_loads_pass_unasked(tmp_path):
    """a bar cut across its pull, and a quarter tube with pressure in it: the plane alone holds that way"""
    r = SF.static_check({"geometry": part(tmp_path, 60, 5, 20), "maxh_mm": 8, **ST, "fixes": [{**at(a, 0), "dofs": a} for a in "xyz"], "loads": [{**at("x", 60), "force": [5000, 0, 0]}]}, "")
    assert r["pass"]
    tube = (bd.Cylinder(20, 30) - bd.Cylinder(14, 30)) & bd.Pos(0, 0, -15) * bd.Box(30, 30, 30, align=LOW)
    bd.export_step(tube, str(tmp_path / "t.step"))
    r = SF.static_check({"geometry": str(tmp_path / "t.step"), "maxh_mm": 8, **ST, "fixes": [{**at("x", 0), "dofs": "x"}, {**at("y", 0), "dofs": "y"}, at("z", -15)],
                         "loads": [{"select": {"box": [[-.1, -.1, -14.9], [14.01, 14.01, 14.9]]}, "pressure": 10}]}, "")
    assert r["pass"]
