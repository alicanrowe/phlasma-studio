"""One frame for everything: millimetres, x = wearer's right, y = forward, z = up, z = 0 at the lowest hem point.

Photo scale: the size-40 chart gives shoulder 440 mm and back length 850 mm. On the two 768 x 1024 px retailer photos the
shoulder is 394 px and back neck seam to hem is 760 px: 1.117 and 1.118 mm/px. The two agree, so one scale serves both axes.
"""
import numpy as np

MM_PER_PX = 1.118
Z0_PX = 975.0          # hem line, both photos
CX_FRONT = 386.0       # centre line, front photo
CX_BACK = 388.0        # centre line, back photo


def front(px):
    """Front photo pixels (n, 2) -> (x, z) mm. Image left is the wearer's right."""
    p = np.atleast_2d(np.asarray(px, float))
    return np.c_[(CX_FRONT - p[:, 0]) * MM_PER_PX, (Z0_PX - p[:, 1]) * MM_PER_PX]


def back(px):
    """Back photo pixels -> (x, z) mm. Image right is the wearer's right."""
    p = np.atleast_2d(np.asarray(px, float))
    return np.c_[(p[:, 0] - CX_BACK) * MM_PER_PX, (Z0_PX - p[:, 1]) * MM_PER_PX]


def to_front_px(x, z):
    return np.c_[CX_FRONT - np.asarray(x) / MM_PER_PX, Z0_PX - np.asarray(z) / MM_PER_PX]


def to_back_px(x, z):
    return np.c_[CX_BACK + np.asarray(x) / MM_PER_PX, Z0_PX - np.asarray(z) / MM_PER_PX]
