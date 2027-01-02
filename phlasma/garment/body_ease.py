"""Let the body grow into a garment that starts in its worn place (spec `start`), instead of throwing the garment out of it.

Such a garment is often drawn on a slimmer figure than the one it is draped on. At the underarm the inner wall of the sleeve and the side panel
then both start inside the arm, near its axis. A point inside a body is pushed out the shortest way, so neighbours on either side of the axis leave
in opposite directions, the two sheets pass through each other, and whether contact untangles them depends on the last digit of the time step.

Here the arm starts thin, on the middle line of the sleeve that is round it, so every sheet starts on its right side. Over the first part of the sew
phase it grows and moves to its true place while the clearance to the rest of the body rises from the deepest point the cloth starts at. At the end
the body is exactly the given one. Job key: sim `body_ease_s` (seconds, 0 = off; 0.08 to start with); sleeves are the pieces named `sleeve*_L` / `_R`
or listed in `body_ease_sleeves` {"L": [names], "R": [names]}.
"""
import numpy as np

THIN = 0.12   # share of the arm's thickness it starts with
SLICE = 0.02  # height of the slices the sleeve's middle line is read from [m]


def middle(X, z, half=SLICE):
    """(x, y) of the middle of a tube of points X at the heights z: centre of the box round each slice, smoothed, held beyond the ends"""
    at = np.arange(X[:, 2].min(), X[:, 2].max() + SLICE, SLICE)
    got = [(h, (p.min(0) + p.max(0))[:2] / 2) for h in at for p in [X[np.abs(X[:, 2] - h) < half]] if len(p) > 5]
    h, c = np.array([g[0] for g in got]), np.array([g[1] for g in got])
    if len(h) > 4:
        pad = np.pad(c, ((2, 2), (0, 0)), mode="edge")
        c = np.stack([np.convolve(pad[:, k], np.ones(5) / 5, "valid") for k in (0, 1)], 1)
    return np.stack([np.interp(z, h, c[:, k]) for k in (0, 1)], 1)


def thin_arms(V, W, bones, sleeves, thin=THIN):
    """The body V (m) with each arm shrunk to `thin` of its thickness and moved onto the middle line of its sleeve.
    W[s]: share of the arm in every vertex. bones[s]: points (m) from shoulder to wrist. sleeves[s]: points of the sleeve (m). Arms must hang."""
    out = np.asarray(V, float).copy()
    for s, X in sleeves.items():
        B = np.asarray(bones[s], float)
        B = B[np.argsort(B[:, 2])]
        if len(X) < 20 or np.ptp(B[:, 2]) < 0.7 * np.linalg.norm(B[-1] - B[0]):
            continue  # no sleeve, or an arm held out: heights do not follow it
        z = V[:, 2]
        axis = np.stack([np.interp(z, B[:, 2], B[:, k]) for k in (0, 1)], 1)
        goal = middle(np.asarray(X, float), z) + thin * (V[:, :2] - axis)
        out[:, :2] += np.asarray(W[s], float)[:, None] * (goal - V[:, :2])
    return out


def sleeves_of(names, pid, X, told=None):
    told = told or {s: [n for n in names if n.startswith("sleeve") and n.endswith("_" + s)] for s in "RL"}
    return {s: X[np.isin(pid, [names.index(n) for n in told[s]])] for s in told if told[s]}


def grown(t):
    """smooth 0..1"""
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


class Ease:
    """Runs the start: step(i) sets the body for step i and returns the clearance to use there, None once the body is whole."""

    def __init__(self, cl, V, W, joints_cm, sleeves, steps, skin):
        bones = {s: [np.asarray(joints_cm[f"{k}_{s}"], float) / 100 for k in ("shoulder", "elbow", "wrist")] for s in "RL"}
        self.cl, self.V, self.steps, self.skin = cl, V, steps, skin
        self.V0 = thin_arms(V, W, bones, sleeves) if sleeves else V
        cl.set_body(self.V0)
        self.sunk = float(cl.depth(cl.positions()).max()) + 1e-4
        if getattr(cl, "contact", None) is not None:
            cl.contact.first = cl.contact.reach  # nothing jumps now, and a far look reads the side of sheets round the corner

    def step(self, i):
        if i >= self.steps:
            return None
        t = (i + 1) / self.steps
        self.cl.set_body(self.V if t >= 1 else self.V0 + grown(t) * (self.V - self.V0))
        return self.skin - (self.sunk + self.skin) * (1 - t)
