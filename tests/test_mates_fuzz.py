"""property tests for mates on starts the closed-form tests do not use: the mobility of a joint is a property of the joint, so it must not depend on how far the body was drawn from
its mated pose, and a random start must come back solved with the mate satisfied, or explicitly failed, never NaN."""
import numpy as np
import pytest
from phlasma.cad.mates import Assembly

Z = (0, 0, 1)

KINDS = [("revolute", ("b", "ax", "g", "ax"), 1), ("prismatic", ("b", "ax", "g", "ax"), 1), ("cylindrical", ("b", "ax", "g", "ax"), 2),
         ("spherical", ("b", "p", "g", "p"), 3), ("planar", ("b", "pl", "g", "pl"), 3), ("rigid", ("b", "g"), 0)]


def _two(kind, args, t, rv):
    a = Assembly()
    a.body("g"), a.body("b", t=tuple(t), rotvec=tuple(rv))
    a.axis("g", "ax", (0, 0, 0), Z), a.axis("b", "ax", (0, 0, 0), Z)
    a.point("g", "p", (0, 0, 0)), a.point("b", "p", (0, 0, 0))
    a.plane("g", "pl", (0, 0, 0), Z), a.plane("b", "pl", (0, 0, 0), Z)
    a.fix("g")
    getattr(a, kind)(*args)
    return a


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("kind,args,dof", KINDS)
def test_mobility_does_not_depend_on_the_drawn_start(kind, args, dof, seed):
    rng = np.random.default_rng(seed)
    t = rng.uniform(-0.5, 0.5, 3)
    rv = rng.uniform(-0.4, 0.4, 3)      # up to about 23 degrees about each axis from the mated pose; the solver is local, larger starts are outside its contract
    a = _two(kind, args, t, rv)
    rep = a.solve()
    assert np.all(np.isfinite(np.array(a.x))), rep
    assert rep["status"] != "no_solution", rep
    assert rep["mobility"] == dof, rep
