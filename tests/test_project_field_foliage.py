"""Camera-space coverage tests using synthetic triangles only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from project_field_foliage import project, projected_fraction


class CanopyProjectionTests(unittest.TestCase):
    camera = dict(width=100, height=100, clip_start=.01, clip_end=20,
                  matrix_world=[[1, 0, 0, 1], [0, 1, 0, 0], [0, 0, 1, 2], [0, 0, 0, 1]],
                  intrinsic_matrix=[[100, 0, 50], [0, 100, 50], [0, 0, 1]])

    def test_camera_origin_scale_and_vertical_sign(self):
        self.assertEqual(project((.5, 0, 0), self.camera, .5), (50, 50))
        self.assertEqual(project((.75, .25, 0), self.camera, .5), (75, 25))
        with self.assertRaises(ValueError):
            project((0, 0, 1), self.camera, .5)

    def test_faces_are_counted_by_union(self):
        triangle = "v 0 -1 0\nv 2 -1 0\nv 2 1 0\nf 1/1 2/2 3/3\n"
        area = projected_fraction(triangle, self.camera, 1.)
        self.assertAlmostEqual(area, .5, delta=.003)
        self.assertEqual(projected_fraction(triangle + "f 3 2 1", self.camera, 1.), area)
        with self.assertRaises(ValueError):
            projected_fraction(triangle + "f 0 1 2", self.camera, 1.)
