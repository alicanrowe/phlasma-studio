"""Heat maps on black, textless (labels are HTML, see the site). Colour = strain or stress; one scale shared by the
before and after images so they can be compared by eye."""
import numpy as np


def _fig(w, h):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(w, h), dpi=200, facecolor="black")
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_facecolor("black"); ax.axis("off"); ax.set_aspect("equal")
    return fig, ax


def _upright(uv):
    """display only: rotate so the longest principal axis is vertical (the data are not changed)"""
    c = uv - uv.mean(0)
    w, v = np.linalg.eigh(np.cov(c.T))
    R = np.array([v[:, 0], v[:, 1]])        # rows: minor axis (-> x), major axis (-> y)
    return c @ R.T


def panels_strain(path, panels, uvs, vmax=0.09, gap=25.0, height_px=1400):
    """Flat pieces side by side, each triangle coloured by strain (0 = none). Same vmax on every image so a before and
    an after can be compared by eye; strain 0.03 (the 3 % limit) is a third of the way up."""
    import matplotlib.tri as mtri
    from .flatten import distortion
    items, x0 = [], 0.0
    for p, uv in zip(panels, uvs):
        d = distortion(p["V"], p["F"], uv)
        u = _upright(uv); u = u - u.min(0) + np.array([x0, 0.0])
        items.append((u, p["F"], d["strain"])); x0 = u[:, 0].max() + gap
    W, H = x0 - gap, max(i[0][:, 1].max() for i in items)
    pad = 0.04 * max(W, H)
    fig, ax = _fig(height_px / 200 * (W + 2 * pad) / (H + 2 * pad), height_px / 200)
    for u, F, s in items:
        ax.tripcolor(mtri.Triangulation(u[:, 0], u[:, 1], F), facecolors=s, cmap="inferno", vmin=0, vmax=vmax, edgecolors="none")
    ax.set_xlim(-pad, W + pad); ax.set_ylim(-pad, H + pad)
    fig.savefig(path, facecolor="black"); fig.clf()


def topology_maps(path, res, which="density"):
    fig, ax = _fig(9, 4.5)
    W, H = res["size_mm"]
    if which == "density":
        img = res["density"].T
        ax.imshow(img, origin="lower", cmap="gray", vmin=0, vmax=1, extent=(0, W, 0, H))
    else:
        img = np.ma.masked_less_equal(res[which].T, 0)
        cm = __import__("matplotlib").colormaps["inferno"].copy(); cm.set_bad("black")
        ax.imshow(img, origin="lower", cmap=cm, vmin=0, vmax=res["yield_MPa"] / 2, extent=(0, W, 0, H), interpolation="nearest")
    fig.savefig(path, facecolor="black"); fig.clf()
