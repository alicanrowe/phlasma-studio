"""cloth_contact: a piece pushed at another one stays on the side it came from; without it the same push goes through."""
import numpy as np
import pytest

wp = pytest.importorskip("warp")
trimesh = pytest.importorskip("trimesh")
from phlasma.garment import sim_xpbd as sx  # noqa: E402
from phlasma.garment.cloth_contact import ClothContact  # noqa: E402


def _sheet(n, h, z, turn=0.0):
    uv = np.array([(i * h, j * h) for j in range(n + 1) for i in range(n + 1)], float) - n * h / 2
    c, s = np.cos(turn), np.sin(turn)
    T = np.array([t for j in range(n) for i in range(n) for a in [j * (n + 1) + i] for t in ((a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1))])
    return uv, np.c_[uv @ np.array([[c, s], [-s, c]]), np.full(len(uv), z)], T


def _fall(contact, steps=150, z=0.03):
    """A small sheet falls on a wide one held at its rim, turned so that no vertex meets a vertex."""
    ua, A, Ta = _sheet(20, 0.012, 0.0)
    ub, B, Tb = _sheet(8, 0.012, z, turn=0.4)
    m = len(A)
    far = trimesh.creation.icosphere(subdivisions=1, radius=0.01)
    cl = sx.Cloth(np.vstack([A, B]), np.vstack([ua, ub]), np.vstack([Ta, Tb + m]), np.repeat([0, 1], [m, len(B)]), np.zeros((0, 2), int),
                  np.asarray(far.vertices) + [0, 0, 5.0], np.asarray(far.faces), device="cpu", log=lambda *a, **k: None)
    cl.pin(np.flatnonzero(np.abs(A[:, :2]).max(1) > 0.119))
    if contact:
        cl.contact = ClothContact(cl, np.vstack([Ta, Tb + m]), np.repeat([0, 1], [m, len(B)]))
    for _ in range(steps):
        cl.step(1 / 480, 8, self_r=1e-5)  # vertex spacing off, so only the new contact can stop it
    return cl, m


@pytest.mark.parametrize("z", [0.03, -0.03])
def test_stays_on_its_side(z):
    if z < 0:  # from below: the wide sheet sags onto a small one, so turn gravity's job round by starting the small sheet under it, moving up
        cl, m = _fall(True, 1, z)
        cl.v.assign(np.r_[np.zeros((m, 3)), np.tile([0, 0, 2.5], (cl.n - m, 1))].astype(np.float32))
        for _ in range(12):
            cl.step(1 / 480, 8, self_r=1e-5)
        X = cl.positions()
        assert cl.contact.searches > 1
        assert X[m:, 2].max() > -0.02  # it did reach the sheet
        assert (_height(X, m) < 0).all()
        return
    X = _fall(True)[0].positions()
    m = 441
    assert (_height(X, m) > 0.0015).all()  # held near the 3 mm gap
    free = _fall(False)[0].positions()
    assert (_height(free, m) < 0).any()  # the same fall without contact goes through


def _height(X, m):
    """Height of the small sheet's vertices over the wide one (its vertices sit on a 12 mm grid)."""
    from scipy.interpolate import LinearNDInterpolator
    h = X[m:, 2] - LinearNDInterpolator(X[:m, :2], X[:m, 2])(X[m:, :2])
    return h[~np.isnan(h)]


def test_skipped_pairs_are_left_alone():
    cl, m = _fall(True, 1, 0.005)
    assert cl.contact.n > 0
    off = ClothContact(cl, cl.contact.T, cl.contact.pid, skip=[(0, 1)])
    off.begin()
    assert off.n == 0


def test_a_vertex_already_through_is_brought_back():
    cl, m = _fall(True, 1, 0.005)
    x = cl.x.numpy().copy()
    i = m + 40  # the middle of the small sheet
    x[i, 2] = x[:m, 2].min() - 0.002
    cl.x.assign(x), cl.xp.assign(x), cl.v.zero_()
    cl.contact = ClothContact(cl, cl.contact.T, cl.contact.pid)
    for _ in range(20):
        cl.step(1 / 480, 8, self_r=1e-5)
    assert (_height(cl.positions(), m) > 0).all()


def test_recorded_steps_do_not_change_contact():
    if tuple(int(v) for v in wp.__version__.split(".")[:2]) < (1, 20):
        pytest.skip("CPU graph replay as used here was checked on Warp 1.20 only")
    X = {}
    for g in (True, False):
        cl, m = _fall(True, 1)
        cl.graph, cl.native = g, False
        for _ in range(70):
            cl.step(1 / 480, 8, self_r=0.004)
        X[g] = cl.positions()
        assert any(v is not None for v in cl._graphs.values()) == g  # really replayed
        assert cl.contact.n > 0
    np.testing.assert_allclose(X[True], X[False], atol=2e-6, rtol=0)


def test_contact_pairs_leave_every_other_pair_alone():
    from phlasma.garment.drape import left_alone
    names = ["a", "b", "c"]
    assert left_alone({}, names) == (set(), set())
    others = {(0, 2), (2, 0), (1, 2), (2, 1)}
    assert left_alone({"contact_pairs": [["a", "b"]]}, names) == (set(), others)
    assert left_alone({"contact_pairs": [["a", "b"]], "order": [["b", "c"]]}, names) == ({(1, 2), (2, 1)}, others)  # ordered, not listed: skipped
    assert left_alone({"order": [["a", "b"]], "cover": [{"over": ["c"], "under": ["a"]}]}, names) == ({(0, 1), (1, 0)}, {(2, 0)})
    with pytest.raises(ValueError, match="no piece named"):
        left_alone({"contact_pairs": [["a", "x"]]}, names)


def test_contact_can_hold_without_spacing():
    """self_r = 0 (the first third of sewing) turns contact off, unless it is asked to hold always"""
    for always, held in ((True, True), (False, False)):
        cl, m = _fall(True, 0)
        cl.contact.always = always
        for _ in range(150):
            cl.step(1 / 480, 8, self_r=0.0)
        assert bool((_height(cl.positions(), m) > 0).all()) == held


def test_the_row_beside_a_seam_joins_in_once_the_garment_is_sewn():
    """A strip sewn by one edge to a sheet and laid flat on it, 1 mm above: nothing holds its first row until closed(), then it is kept `near` off."""
    def grid(nx, ny, z, off):
        P = np.array([[0.01 * i, 0.01 * j, z] for j in range(ny) for i in range(nx)], np.float32)
        T = np.array([t for j in range(ny - 1) for i in range(nx - 1) for a in [j * nx + i] for t in ((a, a + 1, a + nx), (a + 1, a + nx + 1, a + nx))]) + off
        return P, T
    Pa, Ta = grid(7, 7, 0.0, 0)
    Pb, Tb = grid(7, 4, 0.001, 49)
    seam = np.c_[np.arange(7), np.arange(7) + 49]
    B, F = np.array([[0, 0, -9], [1, 0, -9], [0, 1, -9]], np.float32), np.array([[0, 1, 2]])
    X, T, pid = np.vstack([Pa, Pb]), np.vstack([Ta, Tb]), np.repeat([0, 1], [49, 28])
    cl = sx.Cloth(X, X[:, :2].copy(), T, pid, seam, B, F, device="cpu", log=lambda *a, **k: None)
    c = ClothContact(cl, T, pid)
    first = np.arange(7) + 49 + 7  # the strip's first row beside the seam
    at_seam = lambda: np.isin(c.v.numpy(), first) & np.isin(c.t.numpy(), np.arange(7)).any(1)  # noqa: E731  first row on triangles that hold the seam
    c.begin()
    assert c.n and not at_seam().any()
    c.closed()
    c.begin()
    assert at_seam().any() and np.allclose(c.g.numpy()[at_seam()], 0.0015) and (c.s.numpy()[at_seam()] > 0).all()


@pytest.mark.parametrize("final", [0, 1])
def test_sheets_squeezed_between_two_body_walls_keep_their_order(final):
    """Walls close to 8 mm: less than two skin clearances of 4 mm and the gap between the sheets. With the contact last in each step the clearance
    gives way, and the sheets stay apart by most of the gap."""
    ua, A, Ta = _sheet(10, 0.012, 0.006)
    ub, B, Tb = _sheet(10, 0.012, -0.006, turn=0.4)
    m = len(A)
    wall = lambda z: trimesh.creation.box((0.4, 0.4, 0.05), trimesh.transformations.translation_matrix([0, 0, z + np.sign(z) * 0.025]))  # noqa: E731
    both = lambda half: trimesh.util.concatenate([wall(half), wall(-half)])  # noqa: E731
    cl = sx.Cloth(np.vstack([A, B]), np.vstack([ua, ub]), np.vstack([Ta, Tb + m]), np.repeat([0, 1], [m, m]), np.zeros((0, 2), int),
                  np.asarray(both(0.012).vertices), np.asarray(both(0.012).faces), device="cpu", log=lambda *a, **k: None)
    cl.contact = ClothContact(cl, np.vstack([Ta, Tb + m]), np.repeat([0, 1], [m, m]))
    cl.contact.final = final
    for i in range(160):
        cl.set_body(np.asarray(both(max(0.012 - 0.00005 * i, 0.004)).vertices))
        cl.step(1 / 480, 8, g=0.0, self_r=1e-5)
    X = cl.positions()
    gap = X[:m, 2].mean() - X[m:, 2].mean()
    print("gap mm", gap * 1e3)
    assert (gap > 0.0015) == bool(final)


def test_a_stated_order_gives_the_side_whatever_is_seen_first():
    from phlasma.garment.cloth_contact import stated_sides
    cl, m = _fall(False, 0)
    T, pid = np.vstack([cl_t for cl_t in (_sheet(20, 0.012, 0.0)[2], _sheet(8, 0.012, 0.0)[2] + m)]), cl.piece.numpy()
    X = np.array([[1.0, y, z] for y in (0.0, 0.1) for z in (0.0, 0.1)])  # two upright patches beside the axis, wound both ways
    P = np.vstack([X, X + [0.01, 0, 0]])
    F = np.array([[0, 2, 3], [0, 3, 1], [4, 7, 6], [4, 5, 7]])
    S = stated_sides([["in", "out"]], ["in", "out"], P, F, np.repeat([0, 1], 4))
    assert S.tolist() == [[0, 1], [1, 0]]  # outer vertex: outside the inner patch (normal out); inner vertex: behind the outer one, whose normal points in
    x = cl.x.numpy().copy()
    x[m:, 2] = -0.002  # the small sheet starts just under the wide one ...
    cl.x.assign(x), cl.xp.assign(x), cl.v.zero_()
    cl.contact = ClothContact(cl, T, pid, held=[(0, 1)], sides=[[0, -1], [1, 0]])  # ... but is stated to lie on top
    for _ in range(40):
        cl.step(1 / 480, 8, self_r=1e-5)
    assert (_height(cl.positions(), m) > 0).all()


def test_a_jump_in_the_first_step_does_not_swap_the_sheets():
    """20 mm apart when contact starts, then 6 mm through each other at once, as when the body pushes a garment off the skin: brought back
    only if the sides were read before the jump"""
    for first, held in ((0.04, True), (0.01, False)):
        cl, m = _fall(True, 0, 0.02)
        cl.contact.always, cl.contact.first = True, first
        cl.contact.begin()
        x = cl.x.numpy().copy()
        x[m:, 2] -= 0.026
        cl.x.assign(x), cl.xp.assign(x)
        for _ in range(20):
            cl.step(1 / 480, 8, self_r=0.0)
        assert bool((_height(cl.positions(), m) > 0).all()) == held
