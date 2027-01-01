"""Cloth.step issues its iterations through Cloth._run, which can record them once (Warp graph capture) and replay them.
The same little drape (two sewn sheets over a moving ball, sew -> self collision on -> pin -> body moves -> settle with
more iterations) is run through the loop as it was before that change, the plain launches, and the recorded graphs."""
import numpy as np
import pytest

wp = pytest.importorskip("warp")
from phlasma.garment import fabric_calib as fc  # noqa: E402
from phlasma.garment import sim_xpbd as sx  # noqa: E402

DT = 1 / 480


def old_step(cl, dt, iters=20, seam_scale=0.0, seam_alpha=1e-9, g=-9.81, damp=0.99, stretch_alpha=1e-8, bend_alpha=5e-5,
             compress_alpha=2e-6, self_r=0.004, thick=0.004, mu=0.4, self_every=4, pair_collide=True):
    """Cloth.step's launch order at 527e6ec, before the graph change. If a kernel's signature changes, change it here too."""
    n, dev = cl.n, cl.dev
    wp.launch(sx.k_predict, n, [cl.x, cl.v, cl.w, cl.xp, wp.vec3(0, 0, g), dt, damp], device=dev)
    a_s = stretch_alpha / dt ** 2
    a_b = bend_alpha / dt ** 2 if (cl.qbend is None or cl.keep_cross) else 1e30
    a_m, a_c = seam_alpha / dt ** 2, compress_alpha / dt ** 2
    cl.lam.zero_()
    cl.qbend.reset(dt)
    cl.sbend.reset(dt)
    for it in range(iters):
        for start, cnt in cl.colour_ranges:
            wp.launch(sx.k_dist_gs, cnt, [cl.x, cl.w, cl.Cc, cl.Cr, cl.Ck, cl.lam, start, a_s, a_b, a_m, a_c, seam_scale,
                                          cl.Cs], device=dev)
        cl.qbend.project()
        cl.sbend.project()
        if self_r > 0 and it % self_every == 0:
            cl.grid.build(cl.x, self_r)
            wp.launch(sx.k_self, n, [cl.x, cl.w, cl.grid.id, cl.uv, cl.piece, cl.root, self_r, cl.dx, cl.cnt], device=dev)
            wp.launch(sx.k_apply, n, [cl.x, cl.dx, cl.cnt, 1.0], device=dev)
        if pair_collide:
            wp.launch(sx.k_body_pair, n, [cl.x, cl.w, cl.partner, cl.mesh.id, thick, cl.db, cl.hit], device=dev)
            wp.launch(sx.k_add, n, [cl.x, cl.db], device=dev)
        wp.launch(sx.k_body, n, [cl.x, cl.xp, cl.w, cl.mesh.id, thick, mu if it == iters - 1 else 0.0, cl.hit,
                                 cl.partner if pair_collide else cl.noparts], device=dev)
    wp.launch(sx.k_vel, n, [cl.x, cl.xp, cl.v, dt, 3.0], device=dev)


def _grid(nx, ny, h):
    uv = np.array([(i * h, j * h) for j in range(ny + 1) for i in range(nx + 1)], float)
    T = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            T += [(a, a + 1, a + nx + 2), (a, a + nx + 2, a + nx + 1)]
    return uv, np.array(T)


def _cloth(device, graph):
    trimesh = pytest.importorskip("trimesh")
    nx, ny, h = 16, 10, 0.008
    uvb, tb = _grid(nx, ny, h)
    nb = len(uvb)
    top = np.c_[uvb[:, 0] - nx * h / 2, uvb[:, 1] - ny * h - 0.006, np.full(nb, 0.056)]
    low = np.c_[uvb[:, 0] - nx * h / 2, uvb[:, 1] + 0.006, np.full(nb, 0.056)]
    under = np.c_[top[:, 0], top[:, 1], np.full(nb, 0.059)]  # a loose third layer 3 mm above: self collision has work
    X = np.vstack([top, low, under])
    uv, tris = np.vstack([uvb] * 3), np.vstack([tb, tb + nb, tb + 2 * nb])
    pid = np.repeat([0, 1, 2], nb)
    pairs = np.array([(ny * (nx + 1) + i, nb + i) for i in range(nx + 1)])
    ball = trimesh.creation.icosphere(subdivisions=3, radius=0.05)
    cl = sx.Cloth(X, uv, tris, pid, pairs, np.asarray(ball.vertices), np.asarray(ball.faces), device=device,
                  log=lambda *a, **k: None, bending="quadratic", G=4e-3, keep_cross=True, graph=graph)
    H6 = fc.seam_hinges(tris, pid, pairs, np.array([False, True, False]))
    cl.sbend = fc.SeamBending(cl, H6, uv, X, 1e-3)
    return cl, np.asarray(ball.vertices)


def _run(device, graph, step=sx.Cloth.step, sew=40):
    cl, ball = _cloth(device, graph)
    out = []
    for i in range(sew):  # seam scale and gravity change every step; self collision comes on part way; then a pin
        if i == 24:
            cl.w = wp.clone(cl.w)  # on the CPU .numpy() is a view, so pin() would also edit the array a graph recorded
            cl.pin(np.arange(4))
        step(cl, DT, 6, seam_scale=1 - min(1.0, (i + 1) / (0.8 * sew)), g=-9.81 * i / sew, damp=0.95,
             self_r=0.0 if i < 12 else 0.004)
    out.append(cl.positions())
    for i in range(12):
        cl.set_body(ball + [0.0, 0.0, 0.0005 * (i + 1)])
        step(cl, DT, 6, damp=0.985)
    out.append(cl.positions())
    for i in range(8):
        step(cl, DT, 18, damp=0.96)
    out.append(cl.positions())
    return cl, np.array(out)


def _needs_cpu_capture():
    if tuple(int(v) for v in wp.__version__.split(".")[:2]) < (1, 20):
        pytest.skip("CPU graph replay as used here was checked on Warp 1.20 only")


def test_plain_step_is_unchanged_on_cpu():
    a, A = _run("cpu", None)
    _, B = _run("cpu", None, old_step)
    assert not a.graph and not a._graphs
    assert np.isfinite(A).all() and np.abs(A[2] - A[0]).max() > 1e-3
    assert a.hit.numpy().any()
    np.testing.assert_array_equal(A, B)


def test_recorded_step_matches_on_cpu():
    """CPU graph replay freezes scalars and array addresses like a CUDA graph, so a value that should change but is
    baked in shows up here."""
    _needs_cpu_capture()
    g, A = _run("cpu", True)
    _, B = _run("cpu", False)
    assert sum(v is not None for v in g._graphs.values()) >= 3  # really replayed
    np.testing.assert_allclose(A, B, atol=2e-6, rtol=0)


def test_layer_order_is_recorded_and_matches_on_cpu():
    _needs_cpu_capture()
    from phlasma.garment import layer_order as lo

    class Hold(lo.LayerOrder):  # the loose third layer pressed below the sheet it starts on: work in every iteration
        def __init__(self, cl, n):
            T = cl.tris_np[:n]
            self.cl, self.n, self.gap = cl, n, 0.002
            self.v = wp.array((T[:, 0] + 2 * (cl.n // 3)).astype(np.int32), dtype=int, device=cl.dev)
            self.t = wp.array(T.astype(np.int32), dtype=wp.vec3i, device=cl.dev)
            self.b = wp.array(np.tile([1.0, 0, 0], (n, 1)).astype(np.float32), dtype=wp.vec3, device=cl.dev)
            self.s = wp.array(np.full(n, 1.0, np.float32), dtype=float, device=cl.dev)

    out = {}
    for graph in (True, False):
        for hold in (True, False):
            cl, _ = _cloth("cpu", graph)
            cl.tris_np = _grid(16, 10, 0.008)[1]
            if hold:
                cl.order = Hold(cl, 200)
            for _ in range(30):
                cl.step(DT, 6, damp=0.95)
            out[graph, hold] = cl.positions()
            assert not (graph and hold) or any("hook0" in k[0] for k, v in cl._graphs.items() if v is not None)
    np.testing.assert_allclose(out[True, True], out[False, True], atol=2e-6, rtol=0)
    assert np.abs(out[True, True] - out[True, False]).max() > 1e-4  # the order does something here


def test_self_collision_and_friction_matter_in_this_scene():
    """Guards the two tests above: they prove nothing about a launch the scene does not exercise."""
    no_self = lambda cl, *a, **k: sx.Cloth.step(cl, *a, **{**k, "self_r": 0.0})  # noqa: E731
    no_mu = lambda cl, *a, **k: sx.Cloth.step(cl, *a, **{**k, "mu": 0.0})  # noqa: E731
    A = _run("cpu", False)[1]
    for other in (no_self, no_mu):
        assert np.abs(_run("cpu", False, other)[1] - A).max() > 1e-4


@pytest.mark.skipif(not wp.is_cuda_available(), reason="needs an NVIDIA GPU")
def test_recorded_step_matches_on_cuda():
    g, A = _run("cuda", None)
    _, B = _run("cuda", False)
    _, C = _run("cuda", None)  # a second cloth, built after the first, must not disturb or be disturbed
    assert g.graph and sum(v is not None for v in g._graphs.values()) >= 3
    np.testing.assert_allclose(A, B, atol=2e-5, rtol=0)
    np.testing.assert_allclose(A, C, atol=2e-5, rtol=0)
