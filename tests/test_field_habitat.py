"""Geometry invariants for the field background, without a Blender process."""

import math
import random
import unittest

from uchuva_lsystem.blender_field_habitat import _bed_attributes, _tufts, _vegetation


class FieldHabitatTests(unittest.TestCase):
    def test_mixed_bed_keeps_roots_and_mesh_budget_while_lowering_grass(self):
        from array import array
        from uchuva_lsystem.blender_field_habitat import _add_band

        for distant, low in ((True, False), (False, True)):
            before, after = [], []
            for mixed, vertices in ((False, before), (True, after)):
                faces, colors = [], array("f")
                info = _add_band(17, vertices, faces, colors, distant=distant,
                                 low=low, mixed_bed=mixed)
                if not mixed:
                    expected = info, len(faces), len(colors)
                self.assertEqual((info, len(faces), len(colors)), expected)
            self.assertTrue(all(0 <= new[2] <= old[2] + 1e-8
                                for old, new in zip(before, after, strict=True)))
            for vertices in (before, after):
                self.assertGreater(sum(p[2] == 0 for p in vertices), 0)
            self.assertLess(max(p[2] for p in after), max(p[2] for p in before))

    def test_existing_bed_point_order_including_kikuyu_runners(self):
        for family, size, first_blade in (
            ("lolium_perenne_like", 11 * 6, (0, 1, 1, 0, 1, 0)),
            ("kikuyu_like", 11 * 6 + 2 * 4, (0, 1, 1, 0, 0, 1, 1, 0, 1, 0)),
            ("broadleaf_weeds_like", 11 * 26, (0, 1) * 13),
        ):
            profile = family + "_patch0"
            colors, u = _bed_attributes(profile, 11, 42)
            self.assertEqual(len(colors), size * 4)
            self.assertEqual(len(u), size)
            self.assertEqual(tuple(u[:len(first_blade)]), first_blade)
            self.assertEqual((colors, u), _bed_attributes(profile, 11, 42))
            self.assertNotEqual(colors, _bed_attributes(family + "_patch1", 11, 42)[0])
            self.assertTrue(all(alpha == 1 for alpha in colors[3::4]))

    def test_low_tufts_clear_the_root(self):
        for x, y, h, *_ in _tufts(random.Random(42), distant=False, low=True):
            radius = math.hypot(x, y)
            self.assertTrue(1.9 < radius < 8.5)
            self.assertTrue(0 < h <= min(1.1, radius * 0.18))

    def test_distant_and_near_roots_use_separate_bands(self):
        for distant, inner, outer in ((False, 0.9, 3), (True, 3, 8)):
            roots = list(_tufts(random.Random(73), distant=distant))
            self.assertTrue(roots)
            self.assertNotEqual(roots, list(_tufts(random.Random(42), distant=distant)))
            self.assertTrue(all(inner < math.hypot(x, y) / 8 < outer for x, y, *_ in roots))
            self.assertGreater(len({hue for _, _, _, hue, _ in roots}), 1)

    def test_opaque_mesh_excludes_the_crop_and_caps_distant_faces(self):
        vertices, faces, colors, counts = _vegetation(42)
        self.assertEqual(len(colors), len(vertices) * 4)
        self.assertTrue(0 < min(colors) < max(colors) <= 1)
        self.assertTrue(all(alpha == 1 for alpha in colors[3::4]))
        self.assertTrue(all(len(set(f)) == len(f) in (3, 4)
                            and 0 <= min(f) <= max(f) < len(vertices) for f in faces))
        self.assertTrue(all(0 <= z <= 0.24 * (math.hypot(x, y) - 6.4)
                            for x, y, z in vertices))
        far = counts["distant"]
        self.assertTrue(0 < far["faces"] <= 40_000)
        self.assertEqual(far["faces"], 2 * far["grass_blades"])
        self.assertEqual(len(faces) - far["faces"],
                         3 * counts["grass_blades"] + 4 * counts["broad_blades"])

        # The distant layer can be disabled without moving or recolouring
        # the understory. Compare the complete near geometry across both runs.
        near_vertices = faces[-far["faces"]][0]
        del vertices[near_vertices:], faces[-far["faces"]:], colors[4 * near_vertices:]
        del counts["distant"]
        self.assertEqual((vertices, faces, colors, counts), _vegetation(42, distant=False))


if __name__ == "__main__":
    unittest.main()
