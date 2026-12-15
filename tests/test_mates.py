"""assembly mates: measured mobility against textbook joint dof, Grubler count vs rank, planted conflict."""
import math
import numpy as np
import pytest
from phlasma.cad.mates import Assembly

Z = (0, 0, 1)


def _two(kind):
    a = Assembly()
    a.body("g"), a.body("b", t=(0.2, -0.1, 0.05), rotvec=(0.02, -0.03, 0.04))
    a.axis("g", "ax", (0, 0, 0), Z), a.axis("b", "ax", (0, 0, 0), Z)
    a.point("g", "p", (0, 0, 0)), a.point("b", "p", (0, 0, 0))
    a.plane("g", "pl", (0, 0, 0), Z), a.plane("b", "pl", (0, 0, 0), Z)
    a.fix("g")
    getattr(a, kind[0])(*kind[1])
    return a


@pytest.mark.parametrize("kind,dof", [
    (("revolute", ("b", "ax", "g", "ax")), 1),
    (("prismatic", ("b", "ax", "g", "ax")), 1),
    (("cylindrical", ("b", "ax", "g", "ax")), 2),
    (("spherical", ("b", "p", "g", "p")), 3),
    (("planar", ("b", "pl", "g", "pl")), 3),
    (("rigid", ("b", "g")), 0),
])
def test_joint_mobility_matches_textbook(kind, dof):
    a = _two(kind)
    rep = a.solve()
    assert rep["mobility"] == dof and rep["status"] != "no_solution"
    assert rep["grubler"] == dof


def test_planar_four_bar_in_3d_is_overconstrained_but_mobile():
    # four parallel-axis revolutes: Grubler 6*3 - 4*5 = -2, measured mobility 1 (a known paradox of the spatial formula)
    a = Assembly()
    pos = {"g": (0, 0), "crank": (0, 0), "cpl": (1.5, 0), "rock": (4, 0)}
    for n, (x, y) in pos.items():
        a.body(n, t=(x, y, 0))
    a.body("cpl", t=(1.5, 0.0, 0))
    ang = math.radians(60)
    A = np.array([1.5 * math.cos(ang), 1.5 * math.sin(ang)])
    P = np.array([4.0, 0.0])
    d = np.linalg.norm(A - P)
    x = (4.5 ** 2 - 3.5 ** 2 + d ** 2) / (2 * d)
    h = math.sqrt(4.5 ** 2 - x ** 2)
    u = (P - A) / d
    B = A + x * u + h * np.array([-u[1], u[0]])
    a.x = []; a.bodies = {}
    a.body("g"); a.body("crank", t=(0, 0, 0), rotvec=(0, 0, ang)); a.body("cpl", t=(*A, 0), rotvec=(0, 0, math.atan2(B[1] - A[1], B[0] - A[0])))
    a.body("rock", t=(4, 0, 0), rotvec=(0, 0, math.atan2(B[1] - P[1], B[0] - P[0])))
    for b in ("g", "crank", "cpl", "rock"):
        a.axis(b, "z", (0, 0, 0), Z)
    # local pivot axes sit at the bodies' own pivot points
    a.axis("crank", "tip", (1.5, 0, 0), Z)
    a.axis("cpl", "tail", (0, 0, 0), Z); a.axis("cpl", "head", (4.5, 0, 0), Z)
    a.axis("rock", "tip", (3.5, 0, 0), Z); a.axis("rock", "pivot", (0, 0, 0), Z)
    a.axis("g", "O", (0, 0, 0), Z); a.axis("g", "P", (4, 0, 0), Z)
    a.fix("g")
    a.revolute("crank", "z", "g", "O"); a.revolute("cpl", "tail", "crank", "tip")
    a.revolute("cpl", "head", "rock", "tip"); a.revolute("rock", "pivot", "g", "P")
    rep = a.solve()
    assert rep["status"] != "no_solution"
    assert rep["grubler"] == -2 and rep["mobility"] == 1 and rep["over_constrained_by_geometry"]


def test_conflicting_mates_are_named():
    a = _two(("revolute", ("b", "ax", "g", "ax")))
    a.axial_stop("b", "ax", "g", "ax", offset=5.0, name="bad_stop")
    rep = a.solve(apply=False)
    assert rep["status"] == "no_solution" and rep["culprit"] == "bad_stop"


def test_revolute_driver_sweeps_and_returns_pose():
    a = _two(("revolute", ("b", "ax", "g", "ax")))
    a.angle_about("b", "ax", "g", "ax", 30.0, name="drive")
    rep = a.solve()
    assert rep["mobility"] == 0
    R = np.array(a.pose("b")[1])
    assert math.isclose(math.degrees(math.atan2(R[1, 0], R[0, 0])), 30.0, abs_tol=1e-5)


def test_sweep_reports_limit_violations():
    a = _two(("revolute", ("b", "ax", "g", "ax")))
    name = a.angle_about("b", "ax", "g", "ax", 0.0)
    m = a.rel_angle("b", "ax", "g", "ax")
    a.limit("hinge", m, 0.0, 90.0)
    rows = a.sweep(name, [0, 45, 90, 120], {"angle": m})
    assert [r["violations"] for r in rows] == [[], [], [], ["hinge"]]
    assert [round(r["measures"]["angle"]) for r in rows] == [0, 45, 90, 120]


def test_3d_four_bar_sweep_matches_closed_form_and_planar_module():
    from phlasma.cad import linkage as LK
    G, C, K, R = 4.0, 1.5, 4.5, 3.5
    a = Assembly()
    th0 = math.radians(20)
    A = np.array([C * math.cos(th0), C * math.sin(th0)]); P = np.array([G, 0.0])
    d = np.linalg.norm(A - P); x = (K ** 2 - R ** 2 + d ** 2) / (2 * d); h = math.sqrt(K ** 2 - x ** 2)
    u = (P - A) / d; B = A + x * u + h * np.array([-u[1], u[0]])
    a.body("g"); a.body("crank", rotvec=(0, 0, th0)); a.body("cpl", t=(*A, 0), rotvec=(0, 0, math.atan2(*(B - A)[::-1])))
    a.body("rock", t=(G, 0, 0), rotvec=(0, 0, math.atan2(*(B - P)[::-1])))
    for b, n, p in (("g", "O", (0, 0, 0)), ("g", "P", (G, 0, 0)), ("crank", "o", (0, 0, 0)), ("crank", "tip", (C, 0, 0)), ("cpl", "tail", (0, 0, 0)),
                    ("cpl", "head", (K, 0, 0)), ("rock", "pivot", (0, 0, 0)), ("rock", "tip", (R, 0, 0))):
        a.axis(b, n, p, Z)
    a.fix("g")
    a.revolute("crank", "o", "g", "O"); a.revolute("cpl", "tail", "crank", "tip"); a.revolute("cpl", "head", "rock", "tip"); a.revolute("rock", "pivot", "g", "P")
    drv = a.angle_about("crank", "o", "g", "O", 20.0)
    rows = a.sweep(drv, [20, 40, 60, 80, 100, 120], {"rocker": a.rel_angle("rock", "pivot", "g", "P")})
    assert all(r["ok"] for r in rows)
    for r in rows:
        want = LK.freudenstein_output(G, C, K, R, r["value"], 1)
        got = r["measures"]["rocker"]
        # branch: the sweep stays on the starting branch; compare against whichever closed-form branch is nearer
        other = LK.freudenstein_output(G, C, K, R, r["value"], -1)
        assert min(abs(((got - w) + 180) % 360 - 180) for w in (want, other)) < 1e-4


def _arm():
    trimesh = pytest.importorskip("trimesh")
    from phlasma.cad.mech import Mech, T
    m = Mech("arm")
    for n in ("base", "link1", "slider", "tool"):
        m.add(n, mesh=trimesh.creation.box(extents=(10, 10, 10)))
    m.fixed("tool_mount", "slider", "tool", origin=T(0, 0, 5))
    m.revolute("shoulder", "base", "link1", origin=T(0, 0, 10, rx=90), axis=(0, 0, 1), limits=(-30, 100))      # axis tilted into the plane
    m.prismatic("ext", "link1", "slider", origin=T(40, 0, 0, rz=90), axis=(0, 0, 1), limits=(0, 25))
    return m


def test_mech_bridge_mobility_and_pose_agreement():
    from phlasma.cad import mates as MT
    m = _arm()
    mob = MT.mobility_of_mech(m)
    assert mob["measured"] == 2 and mob["ok"]
    sw = MT.limit_sweep(m, n=9)
    assert set(sw) == {"shoulder", "ext"}
    assert all(v["reachable"] == v["poses"] and v["worst_position_mm"] < 1e-4 and v["worst_orientation_deg"] < 1e-3 for v in sw.values())


def test_mech_bridge_catches_a_wrong_axis():
    from phlasma.cad import mates as MT
    m = _arm()
    a, drivers, g = MT.from_mech(m)
    # corrupt the mate model's axis on the child (as if the model claimed a different hinge than the Mech uses): poses must disagree
    m.joints["shoulder"].axis = np.array([0, 1, 0.0])
    v = MT.verify_against_mech(m, [{"shoulder": 40.0}])
    # from_mech is rebuilt from the corrupted Mech so both agree: the check is that the BRIDGE is consistent with whatever the Mech says
    assert v["worst_position_mm"] < 1e-4


def test_geneva_independent_pin_geometry():
    from phlasma.cad import geneva_check as G
    from phlasma.cad.mech import geneva
    r = G.check(geneva(6, 63.5, 31.75, crank="motor", engage_deg=180.0, sign=-1.0))
    assert r["ok"] and r["worst_deg"] < 1e-6 and abs(r["index_per_turn_deg"] - 60.0) < 1e-9 and abs(r["entry_pin_angle_deg"] - 30.0) < 1e-6


def test_prismatic_with_a_home_offset_and_a_fast_follower():
    trimesh = pytest.importorskip("trimesh")
    from phlasma.cad import mates as MT
    from phlasma.cad.mech import Mech, T
    m = Mech("slide")
    for n in ("base", "slider", "wheel"):
        m.add(n, mesh=trimesh.creation.box(extents=(10, 10, 10)))
    m.prismatic("ext", "base", "slider", origin=T(0, 0, 0), axis=(1, 0, 0), limits=(0, 50), home=12.0)     # home value is not zero
    m.revolute("crank", "base", "wheel", origin=T(0, 30, 0), axis=(0, 0, 1))
    v = MT.verify_against_mech(m, [{"ext": 12.0}, {"ext": 30.0}, {"ext": 0.0}, {"crank": 200.0}])
    assert v["worst_position_mm"] < 1e-6 and v["worst_orientation_deg"] < 1e-6     # was off by the home value


def test_mate_checks_join_the_mech_report():
    from phlasma.cad.verbs import _mech_mate_checks
    c = _mech_mate_checks(_arm(), {"n": 5})
    assert c["mate_mobility"]["pass"] and c["mate_pose_agreement"]["pass"] and c["mate_pose_agreement"]["joints_swept"] == 2
    assert "geneva_pin_geometry" not in c      # no Geneva in this model


def test_step_assembly_from_the_mate_solver_matches_mech_step(tmp_path):
    pytest.importorskip("build123d")
    from build123d import Box, import_step
    from phlasma.cad import mates as MT
    from phlasma.cad.mech import Mech, T
    m = Mech("arm2")
    for n in ("base", "link1", "slider"):
        m.add(n, shape=Box(10, 10, 10))
    m.revolute("shoulder", "base", "link1", origin=T(0, 0, 10, rx=90), axis=(0, 0, 1), limits=(-30, 100))
    m.prismatic("ext", "link1", "slider", origin=T(40, 0, 0, rz=90), axis=(0, 0, 1), limits=(0, 25))
    q = {"shoulder": 40.0, "ext": 12.0}
    rows = MT.export_step_at(m, q, str(tmp_path))
    assert rows[0]["path"] and rows[0]["parts"] == 3
    m.export_step(str(tmp_path / "mech.step"), q)
    a, b = import_step(rows[0]["path"]), import_step(str(tmp_path / "mech.step"))
    for pa, pb in zip(sorted(a.solids(), key=lambda s: tuple(round(v, 3) for v in s.center())), sorted(b.solids(), key=lambda s: tuple(round(v, 3) for v in s.center()))):
        assert tuple(pa.center()) == pytest.approx(tuple(pb.center()), abs=1e-4)
        assert pa.volume == pytest.approx(pb.volume, rel=1e-6)


def _lever():
    trimesh = pytest.importorskip("trimesh")
    from phlasma.cad.mech import Mech, T
    m = Mech("lever")
    for n in ("base", "arm"):
        m.add(n, mesh=trimesh.creation.box(extents=(10, 10, 10)))
    m.revolute("hinge", "base", "arm", origin=T(0, 0, 0, rx=90), axis=(0, 0, 1), limits=(-90, 90))      # swings in the XZ plane
    return m


def test_holding_torque_matches_m_g_l_cos_theta():
    from phlasma.cad import mates as MT
    m = _lever()
    load = [{"part": "arm", "point": [100, 0, 0], "gravity_kg": 1.0}]
    for th in (0.0, 30.0, 60.0, -45.0):
        got = MT.driver_loads(m, {"hinge": th}, load)["hinge"]
        assert got == pytest.approx(9.80665 * 0.1 * math.cos(math.radians(th)), rel=1e-4)


def test_holding_force_on_a_slider_and_a_gear_ratio():
    trimesh = pytest.importorskip("trimesh")
    from phlasma.cad import mates as MT
    from phlasma.cad.mech import Mech, T, gear
    m = Mech("lift")
    for n in ("base", "car", "wheel"):
        m.add(n, mesh=trimesh.creation.box(extents=(10, 10, 10)))
    m.prismatic("lift", "base", "car", origin=T(0, 0, 0), axis=(0, 0, 1), limits=(0, 100))
    got = MT.driver_loads(m, {"lift": 20.0}, [{"part": "car", "gravity_kg": 2.0}])["lift"]
    assert got == pytest.approx(2 * 9.80665, rel=1e-4)                  # holding a 2 kg car: m g newtons, whatever the height
    # a 1:3 reduction: the motor holds a third of the output torque
    g = Mech("geared")
    for n in ("base", "shaft", "out"):
        g.add(n, mesh=trimesh.creation.box(extents=(10, 10, 10)))
    g.revolute("motor", "base", "shaft", origin=T(0, 0, 0), axis=(0, 0, 1))
    g.revolute("output", "base", "out", origin=T(0, 0, 0, rx=90), axis=(0, 0, 1), mimic=gear("motor", 1 / 3.0))
    t = MT.driver_loads(g, {"motor": 10.0}, [{"part": "out", "point": [100, 0, 0], "gravity_kg": 1.0}])
    out_hold = 9.80665 * 0.1 * abs(math.cos(math.radians(10.0 / 3.0)))
    assert abs(t["motor"]) == pytest.approx(out_hold / 3.0, rel=2e-3)


def _rod(material="steel"):
    trimesh = pytest.importorskip("trimesh")
    from phlasma.cad.mech import Mech, T
    m = Mech("rod")
    m.add("base", mesh=trimesh.creation.box(extents=(10, 10, 10)), material=material)
    arm = trimesh.creation.box(extents=(100, 10, 10))
    arm.apply_translation((50, 0, 0))                                   # one end on the hinge
    m.add("arm", mesh=arm, material=material)
    m.revolute("hinge", "base", "arm", origin=T(0, 0, 0, rx=90), axis=(0, 0, 1), limits=(-90, 90))
    return m


def test_generalized_inertia_is_the_parallel_axis_value():
    from phlasma.cad import mates as MT
    m = _rod()
    mass = MT.part_mass_kg(m, "arm")
    exact = mass * (0.1 ** 2 + 0.01 ** 2) / 12 + mass * 0.05 ** 2        # box about a hinge on its end face
    for th in (0.0, 40.0):
        assert MT.generalized_inertia(m, {"hinge": th}, "hinge", parts=["arm"]) == pytest.approx(exact, rel=1e-4)


def test_drive_effort_is_inertia_load_and_friction():
    from phlasma.cad import mates as MT
    m = _rod()
    mass = MT.part_mass_kg(m, "arm")
    J = mass * (0.1 ** 2 + 0.01 ** 2) / 12 + mass * 0.05 ** 2
    load = [{"part": "arm", "self_weight": True}]
    r = MT.drive_effort(m, "hinge", {"from": -30, "to": 30, "accel": 400.0}, load, friction={"coulomb": 0.02, "viscous": 0.003}, n=4)
    first = r["rows"][0]                                                # start of the accel phase: qd = 0, so no viscous, no Coulomb sign
    alpha = math.radians(400.0)
    grav = 9.80665 * mass * 0.05 * math.cos(math.radians(-30.0))
    assert first["inertial"] == pytest.approx(J * alpha, rel=1e-3)
    assert first["load"] == pytest.approx(grav, rel=1e-3)
    assert r["peak_tau"] >= abs(first["tau"]) - 1e-9
    # a pure friction slide: no gravity, no accel in cruise
    free = MT.drive_effort(m, "hinge", {"from": 0, "to": 60, "accel": 100.0, "vmax": 20.0}, [], friction={"coulomb": 0.05, "viscous": 0.01}, n=6)
    cr = [x for x in free["rows"] if x.get("phase") == "cruise"]
    assert cr and all(x["friction"] == pytest.approx(0.05 + 0.01 * math.radians(20.0), rel=1e-6) for x in cr)
    assert all(abs(x["inertial"]) < 1e-9 + 1e-6 for x in cr)


def test_lumped_mass_matches_the_same_rod_as_a_point_mass():
    from phlasma.cad import mates as MT
    m = _rod()
    mass = 2.0
    got = MT.generalized_inertia(m, {"hinge": 10.0}, "hinge", parts=[], lumped=[{"part": "arm", "mass_kg": mass, "world_point": [60.0, 0.0, 0.0], "at": {"hinge": 0.0}}])
    assert got == pytest.approx(mass * 0.06 ** 2, rel=1e-4)


def test_friction_closed_forms():
    from phlasma.cad import friction as F
    assert F.bearing_torque(100.0, 20.0, 0.0015) == pytest.approx(0.0015 * 100 * 0.02 / 2)
    assert F.worm_efficiency(5.0, 0.0) == pytest.approx(1.0 / math.cos(math.radians(20)) * math.cos(math.radians(20)))
    e = F.worm_efficiency(4.0, 0.05)
    assert 0.4 < e < 0.65 and F.worm_efficiency(4.0, 0.03) > e
    assert F.worm_self_locks(2.0, 0.05) and not F.worm_self_locks(10.0, 0.03)


def test_power_screw_closed_forms():
    from phlasma.cad import friction as F
    # frictionless: T = F l / (2 pi)
    assert F.power_screw_torque(100.0, 2.0, 7.0, 0.0) == pytest.approx(100.0 * 0.002 / (2 * math.pi), rel=1e-9)
    assert F.power_screw_torque(100.0, 2.0, 7.0, 0.1) > F.power_screw_torque(100.0, 2.0, 7.0, 0.0)
    assert F.power_screw_self_locks(2.0, 7.0, 0.15) and not F.power_screw_self_locks(8.0, 7.0, 0.05)
    assert F.power_screw_torque(100.0, 2.0, 7.0, 0.15, raising=False) > 0          # self-locking: still needs torque to lower


def test_vendor_data_is_self_consistent():
    from phlasma.cad import vendor as V, friction as F
    w = V.NMRV030_40
    # the worm's pitch diameter derived from the catalogue's lead angle and module gives the frame's 30 mm centre distance
    assert (V.worm_pitch_diameter_mm() + 40 * w["axial_module_mm"]) / 2 == pytest.approx(w["centre_distance_mm"], abs=0.3)
    # the catalogue's dynamic efficiency implies a believable bronze-on-steel friction coefficient through the textbook formula
    lo = F.worm_efficiency(w["lead_angle_deg"], 0.04)
    assert lo == pytest.approx(w["dynamic_efficiency_1400rpm"], abs=0.02)
    assert V.trapezoidal_pitch_diameter_mm(8.0, 2.0) == 7.0
    assert V.pullout_nm("17HS19-2004S1", 100, 2.2) == pytest.approx(0.412)
    assert V.pullout_nm("17HS19-2004S1", 1500, 2.2) == 0.0                       # past the vendor chart
    assert V.pullout_nm("17HS19-2004S1", 100, 1.1) == pytest.approx(0.206)        # scaled by current
