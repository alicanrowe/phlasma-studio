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
