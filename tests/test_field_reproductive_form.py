"""Checks on local geometry and the structural retry policy, without bpy."""
from collections import Counter
import math
from types import SimpleNamespace
import unittest

from uchuva_lsystem.blender_field_form import _conflicts
from uchuva_lsystem.field_reproductive_form import SEGMENTS, calyx_points, pedicel_rings, tube


def husk():
    return SimpleNamespace(id="axil_a", length_cm=3.2, radius_cm=1.24, inflation=1.04,
                           turgor=.87, wrinkle=.047, asymmetry=.05, tip_length_ratio=.12,
                           ribs=10, openness=0.0)


class FieldFormTests(unittest.TestCase):
    def test_insertion_is_fixed_between_lobes_and_tip_is_off_axis(self):
        c = husk()
        points = calyx_points(c, .08, 42)
        self.assertEqual(len(points), 25 * SEGMENTS + 2)
        self.assertEqual(points[-2], (0, 0, .04 * c.length_cm))
        self.assertGreater(max(z for x, y, z in points), points[-2][2])
        self.assertGreater(math.hypot(*points[-1][:2]), 0.0)
        self.assertLess(points[-1][2], -points[-2][2])
        self.assertEqual(points, calyx_points(c, .08, 42))
        self.assertNotEqual(points, calyx_points(c, .08, 51))
        c.id = "axil_b"
        self.assertNotEqual(points, calyx_points(c, .08, 42))

    def test_rings_keep_winding_and_alternating_ridges(self):
        c = husk()
        for seed in range(10):
            points = calyx_points(c, 1, seed)
            for i in range(25):
                ring = points[i * SEGMENTS:(i + 1) * SEGMENTS]
                cx, cy = (sum(p[k] for p in ring) / SEGMENTS for k in range(2))
                for a, b in zip(ring, ring[1:] + ring[:1]):
                    self.assertGreater((a[0]-cx)*(b[1]-cy) - (a[1]-cy)*(b[0]-cx), 0)
            belly = points[12 * SEGMENTS:13 * SEGMENTS]
            radii = [math.hypot(x, y) for x, y, _ in belly]
            self.assertGreater(sum(radii[::12]), sum(radii[6::12]))
            self.assertGreater(sum(radii[::6]), sum(radii[3::6]))
            self.assertGreater(min(map(lambda p: math.hypot(*p), points)), .75 * c.radius_cm)
        for key, value in (("ribs", 5), ("openness", .1)):
            c = husk()
            setattr(c, key, value)
            with self.assertRaises(ValueError):
                calyx_points(c, 1, 1)

    def test_curved_tube_endpoints_length_and_closed_edges(self):
        for distal in ((.8, 0., .6), (0., 0., 1.), (0., -.96, .28)):
            rings = pedicel_rings(.2, .004, distal, 17, "unit")
            self.assertEqual(rings[0][:3], (0., 0., -.1))
            self.assertEqual(rings[-1][:3], (0., 0., .1))
            length = sum(math.dist(a[:3], b[:3]) for a, b in zip(rings, rings[1:]))
            self.assertTrue(.2 < length < .24)
            self.assertTrue(all(a[2] < b[2] for a, b in zip(rings, rings[1:])))
            if distal[2] < 1:
                self.assertLess(sum(a*b for a, b in zip(rings[-2][:2], distal[:2])), 0)
            vertices, faces = tube(rings)
            self.assertTrue(all(0 <= k < len(vertices) for f in faces for k in f))
            edges = Counter((a, b) for f in faces for a, b in zip(f, f[1:] + f[:1]))
            for (a, b), count in edges.items():
                self.assertEqual(count, 1)
                self.assertEqual(edges[(b, a)], 1)

    def test_only_physical_conflicts_and_clearances_can_reverse_relief(self):
        mesh = dict(physical_collisions=[dict(object_a="A", object_b="B")],
                    clearance_violations=[dict(object_a="B", object_b="C")],
                    soft_occupancy_intersections=[dict(object_a="D", object_b="E")])
        ground = dict(physical_collisions=[], clearance_violations=[dict(object="F")])
        self.assertEqual(_conflicts(dict(mesh=mesh, ground=ground)), set("ABCF"))
