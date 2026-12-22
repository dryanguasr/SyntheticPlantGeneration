"""Projection and surface checks that do not require Blender."""
import math
import unittest

from uchuva_lsystem.blender_field_capture import _exposure_correction, _frame_offset
from uchuva_lsystem.blender_field_detail import _blade_channels


class FieldDetailTests(unittest.TestCase):
    def test_exposure_handles_dark_beds_without_affecting_bright_frames(self):
        self.assertEqual(_exposure_correction(0.1, 2.25), 2.25)
        self.assertEqual(_exposure_correction(0.1, 3.0), 3)
        self.assertEqual(_exposure_correction(0.1, 1.8), 1.8)
        self.assertEqual(_exposure_correction(115 / 255, 3.0), 0)
        self.assertEqual(_exposure_correction(1, 3.0), -1.5)

    def test_camera_uses_positive_up_and_pixel_coordinates_down(self):
        cloud = [(x, y, z) for x in (-0.13, 0.19) for y in (-0.17, 0.14)
                 for z in (-0.09, 0.04)]
        reference = (0.17, -0.23, 1.8)
        f, aspect = 58 / 36, 4 / 3
        xs = [0.5 + f * (x - reference[0]) / (reference[2] - z) for x, y, z in cloud]
        ys = [0.5 - aspect * f * (y - reference[1]) / (reference[2] - z) for x, y, z in cloud]
        box = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2,
               max(xs) - min(xs), max(ys) - min(ys))
        for offset, target in zip(_frame_offset(cloud, box, f, aspect), reference, strict=True):
            self.assertAlmostEqual(offset, target)

    def test_subject_proportions_are_preserved_when_boxes_differ(self):
        square = [(x, y, 0.0) for x in (-0.1, 0.1) for y in (-0.1, 0.1)]
        self.assertAlmostEqual(_frame_offset(square, (0.5, 0.5, 0.1, 0.2), 1, 1)[2], math.sqrt(2))
        for x, y, width, height in ((1, 0, .3, .2), (.4, .4, 0, .3), (math.nan, .4, .3, .4)):
            with self.assertRaises(ValueError):
                _frame_offset(square, (x, y, width, height), 1, 1)

    def test_leaf_relief_is_opaque_and_veins_follow_the_midrib(self):
        for y in range(51):
            v = y / 50
            self.assertEqual(_blade_channels(0.5, v)[1], 1)
            for x in range(51):
                *fields, alpha = _blade_channels(x / 50, v)
                self.assertTrue(all(0 <= value <= 1 for value in fields))
                self.assertEqual(alpha, 1)
        self.assertNotEqual(_blade_channels(0.7, 0.35), _blade_channels(0.3, 0.35))
