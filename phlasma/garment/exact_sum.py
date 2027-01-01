"""Adding up pushes so that the total does not depend on the order they arrive in.

On a GPU many pairs push the same vertex at once, in whatever order the threads happen to finish. Floats rounded in a different
order give a slightly different total, and a garment magnifies that: a fine coat run twice with the same settings came out up to 34 mm
apart at the sleeves (1 Jan 2027). Whole numbers add up to the same total in any order, so a push is stored here in whole steps of
2^-28 m (4 nm, finer than a 32-bit float resolves at 0.1 m), which costs no more than adding floats.
Warp can also do this by sorting (wp.config.deterministic = RUN_TO_RUN), at the price of a sort for every launch.
"""
import warp as wp

STEPS = 268435456.0  # per metre: an int32 total reaches +-8 m
MOST = 0.25          # m, the largest single push kept: a broken triangle must not run the total over


@wp.func
def fixed(d: wp.vec3):
    return wp.vec3i(int(wp.round(wp.clamp(d[0], -MOST, MOST) * STEPS)), int(wp.round(wp.clamp(d[1], -MOST, MOST) * STEPS)),
                    int(wp.round(wp.clamp(d[2], -MOST, MOST) * STEPS)))


@wp.kernel
def k_move(x: wp.array(dtype=wp.vec3), dx: wp.array(dtype=wp.vec3i), cnt: wp.array(dtype=float)):
    """Apply the totals to x and clear them."""
    i = wp.tid()
    d = dx[i]
    x[i] = x[i] + wp.vec3(float(d[0]), float(d[1]), float(d[2])) / STEPS
    dx[i] = wp.vec3i(0, 0, 0)
    cnt[i] = 0.0


def totals(cl):
    """The cloth's own array of totals, made on first use."""
    if getattr(cl, "dxi", None) is None:
        cl.dxi = wp.zeros(cl.n, dtype=wp.vec3i, device=cl.dev)
    return cl.dxi
