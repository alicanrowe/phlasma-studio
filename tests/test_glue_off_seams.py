"""Glue never holds apart two points that a seam joins."""
import numpy as np

from phlasma.garment.drape import off_seams


def test_glue_on_a_seam_is_dropped_also_through_a_shared_point():
    pairs = np.array([[0, 5], [5, 9]])  # 0, 5 and 9 are sewn into one point
    glue = np.array([[0, 5], [0, 9], [1, 6], [0, 6]])
    assert off_seams(glue, pairs, 10).tolist() == [[1, 6], [0, 6]]


def test_no_seams_and_no_glue():
    assert off_seams(np.array([[0, 1]]), np.zeros((0, 2), int), 3).tolist() == [[0, 1]]
    assert off_seams(np.zeros((0, 2), int), np.array([[0, 1]]), 3).shape == (0, 2)
