"""Seeded properties for fits and thread geometry."""

import random
from itertools import pairwise

import pytest

from phlasma.cad import fits


# ISO 286-1:2010, Tables 1–3, subset implemented in fits.py.
BOUNDS = (3, 6, 10, 18, 30, 50, 80, 120)
HOLES = [f"{letter}{grade}" for letter in "FGH" for grade in range(5, 12)]
SHAFTS = [
    f"{letter}{grade}"
    for letter in "efghkmnp"
    for grade in range(5, 12)
    if letter != "k" or grade <= 7
]


def deviation_um(size, zone):
    lo, hi = fits.limits(size, zone)
    # Recover the integer micrometres in the tables after float subtraction.
    if zone[0] in "efgh":
        return round((hi - size) * 1000)
    return round((lo - size) * 1000)


@pytest.mark.parametrize("seed", range(256))
def test_fundamental_deviations_monotone(seed):
    rng = random.Random(seed)
    zones = HOLES + SHAFTS
    zone = zones[seed % len(zones)]
    sizes = [*BOUNDS]
    for left, right in pairwise((0, *BOUNDS)):
        sizes.append(right - rng.random() * (right - left))
    for small, large in pairwise(sorted(sizes)):
        a = deviation_um(small, zone)
        b = deviation_um(large, zone)
        case = (zone, small, large, a, b)
        if zone[0] in "Hh":
            assert a == b == 0, case
        elif zone[0] in "efg":
            assert b <= a <= 0, case
        else:
            assert 0 <= a <= b, case


@pytest.mark.parametrize("seed", range(256))
def test_fit_limits_ordered(seed):
    rng = random.Random(seed)
    size = BOUNDS[-1] * (1 - rng.random())
    spec = f"{rng.choice(HOLES)}/{rng.choice(SHAFTS)}"
    fit = fits.fit(size, spec)
    hole_lo, hole_hi = fit["hole"]
    shaft_lo, shaft_hi = fit["shaft"]
    assert hole_lo < hole_hi, (size, spec)
    assert shaft_lo < shaft_hi, (size, spec)
    assert fit["clearance_min_mm"] == hole_lo - shaft_hi, (size, spec)
    assert fit["clearance_max_mm"] == hole_hi - shaft_lo, (size, spec)
    assert fit["clearance_min_mm"] < fit["clearance_max_mm"], (size, spec)


@pytest.mark.parametrize("seed", range(256))
def test_thread_pitch_diameters_ordered(seed):
    rng = random.Random(seed)
    # ISO 965-1:1998, Table 1, pitches as transcribed in fits.py.
    fine, coarse = sorted(rng.sample(list(fits.ISO965_ES), 2))
    diameter = coarse * rng.uniform(4, 20)
    cls = rng.choice("efgh")
    fine_thread = fits.thread(diameter, fine, cls)
    coarse_thread = fits.thread(diameter, coarse, cls)
    for t in (fine_thread, coarse_thread):
        assert 0 < t["d3"] < t["D1"] < t["d2"] < diameter, (cls, t)
    assert coarse_thread["d2"] < fine_thread["d2"], (diameter, fine, coarse, cls)
