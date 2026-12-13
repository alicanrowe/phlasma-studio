"""property tests for the sketch solver on inputs it was not written against: random consistent constraint sets must solve to zero residual
with the right degrees of freedom, planted conflicts must be reported with a culprit and never as a solution, and a near-singular drawing must not
come back as a silent wrong answer."""
import math
import numpy as np
import pytest
from phlasma.cad.constraints import Sketch


def _random_sketch(rng, n, extra, jitter=0.15):
    """n points on a random truth layout, a chain of distance constraints that pins the shape up to rigid motion, plus `extra` more true distances;
    the drawn start is the truth plus noise. Returns the sketch, the truth and the number of independent equations."""
    truth = rng.uniform(-50, 50, size=(n, 2))
    s = Sketch()
    for i in range(n):
        s.point(f"p{i}", *(truth[i] + rng.normal(0, jitter * 10, 2)))
    s.fix("p0", *truth[0])
    s.fix("p1", *truth[1])
    # triangulate: every later point is pinned by distances to two earlier ones (rigid, unique up to a reflection that the noisy start picks)
    for i in range(2, n):
        for j in (i - 1, i - 2):
            s.distance(f"p{i}", f"p{j}", float(np.linalg.norm(truth[i] - truth[j])))
    for _ in range(extra):
        i, j = rng.choice(n, 2, replace=False)
        s.distance(f"p{i}", f"p{j}", float(np.linalg.norm(truth[i] - truth[j])))
    return s, truth


@pytest.mark.parametrize("seed", range(25))
def test_consistent_random_sketches_solve_to_zero_residual(seed):
    rng = np.random.default_rng(seed)
    n = int(rng.integers(3, 9))
    s, truth = _random_sketch(rng, n, extra=int(rng.integers(0, 3)))
    rep = s.solve()
    # every constraint was read off one true layout, so a zero-residual solution exists; the local solver may start in a flipped branch, which is still a solution
    assert rep["status"] in ("fully_constrained", "over_constrained"), rep
    assert rep["residual"] < 1e-6
    # fixed points are exact; all drawn distances hold on the solved sketch
    for (nm, kind, args, fn) in s.cons:
        r = np.atleast_1d(fn(np.array(s.x)))
        assert np.max(np.abs(r)) < 1e-6, (nm, r)
    if rep["status"] == "fully_constrained":
        assert rep["dof"] == 0


@pytest.mark.parametrize("seed", range(10))
def test_planted_conflict_is_reported_with_a_culprit(seed):
    rng = np.random.default_rng(100 + seed)
    n = int(rng.integers(3, 7))
    s, truth = _random_sketch(rng, n, extra=0)
    d = float(np.linalg.norm(truth[2] - truth[0]))
    # a second, contradictory length between two points already pinned by distances
    s.distance("p2", "p1", float(np.linalg.norm(truth[2] - truth[1])) + 7.0)
    before = list(s.x)
    rep = s.solve()
    assert rep["status"] == "no_solution", rep
    assert rep.get("culprit"), rep
    # a failed solve must not move the sketch
    assert rep["residual"] > 1e-3
    assert s.x == before


def test_duplicate_constraints_are_redundant_not_conflicting():
    s = Sketch()
    s.point("a", 0, 0), s.point("b", 4.2, 0.4)
    s.fix("a", 0, 0)
    s.distance("a", "b", 4.0)
    s.distance("a", "b", 4.0)
    s.horizontal("a", "b")
    rep = s.solve()
    assert rep["status"] == "over_constrained" and rep["residual"] < 1e-8


def test_coincident_start_points_do_not_return_nan():
    # all points drawn at one spot is a singular start: the answer must be finite or an explicit failure, never NaN
    s = Sketch()
    s.point("a", 0, 0), s.point("b", 0, 0), s.point("c", 0, 0)
    s.fix("a", 0, 0)
    s.distance("a", "b", 5.0), s.distance("b", "c", 5.0), s.distance("a", "c", 5.0)
    rep = s.solve()
    xs = np.array(s.x)
    assert np.all(np.isfinite(xs)), rep
    if rep["status"] != "no_solution":
        assert rep["residual"] < 1e-6


def test_free_chain_reports_the_rigid_motion_dof():
    # four points, three chained distances, nothing fixed: 8 unknowns, 3 independent equations, 5 dof (2 translations, 1 rotation, 2 shape: two joint angles)
    s = Sketch()
    pts = [(0, 0), (3.1, 0.2), (3.0, 4.1), (6.2, 4.0)]
    for i, p in enumerate(pts):
        s.point(f"p{i}", *p)
    for i in range(3):
        s.distance(f"p{i}", f"p{i+1}", 3.0 + i)
    rep = s.solve()
    assert rep["status"] == "under_constrained" and rep["dof"] == 5, rep


def test_degenerate_collinear_triangle_is_finite_and_consistent():
    # side lengths 3 + 4 = 7: the only solution is a straight line, where the triangle's Jacobian loses rank. Must be solved (or explicitly flagged), never NaN.
    s = Sketch()
    s.point("a", 0, 0), s.point("b", 3.0, 0.4), s.point("c", 7.0, -0.3)
    s.fix("a", 0, 0)
    s.horizontal("a", "c")
    s.distance("a", "b", 3.0), s.distance("b", "c", 4.0), s.distance("a", "c", 7.0)
    rep = s.solve()
    assert np.all(np.isfinite(np.array(s.x))), rep
    assert rep["status"] in ("fully_constrained", "over_constrained", "no_solution"), rep
    if rep["status"] != "no_solution":
        assert math.dist(s.get("a"), s.get("c")) == pytest.approx(7.0, abs=1e-6)
        assert math.dist(s.get("a"), s.get("b")) == pytest.approx(3.0, abs=1e-6)


def test_conflict_set_names_both_sides_of_a_contradiction():
    s = Sketch()
    s.point("a", 0, 0), s.point("b", 4.2, 0.4)
    s.fix("a", 0, 0)
    s.distance("a", "b", 4.0, name="four")
    s.distance("a", "b", 6.0, name="six")
    s.horizontal("a", "b", name="level")
    before = list(s.x)
    rep = s.solve()
    assert rep["status"] == "no_solution"
    # removing either contradicting distance lets the rest solve; the horizontal alone is not at fault
    assert set(rep["conflict_set"]) >= {"four", "six"} and "level" not in rep["conflict_set"], rep
    assert s.x == before


@pytest.mark.parametrize("seed", range(10))
def test_planted_conflict_set_contains_the_planted_constraint(seed):
    rng = np.random.default_rng(300 + seed)
    n = int(rng.integers(3, 7))
    s, truth = _random_sketch(rng, n, extra=0)
    s.distance("p2", "p1", float(np.linalg.norm(truth[2] - truth[1])) + 7.0, name="planted")
    rep = s.solve()
    assert rep["status"] == "no_solution" and "planted" in rep["conflict_set"], rep
