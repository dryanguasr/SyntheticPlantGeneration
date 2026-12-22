"""Check the field blade deformation and the call boundary without Blender."""
import json
import math
from types import SimpleNamespace
import unittest

from uchuva_lsystem.blender_geometry import _leaf_shape_profile
from uchuva_lsystem.field_leaf_folds import _interveinal, _offsets, apply_leaf_folds
from uchuva_lsystem.leaf_surface import broad_leaf_surface


def _blade(scale=1.0):
    edges = [(0, 0, 0)]
    for row in range(33):
        v = 0.055 + 0.945 * row / 32
        profile, lobes = _leaf_shape_profile("ovate_cordate_acuminate", v)
        half = 0.5 * scale * profile * lobes
        edges.extend(((x, scale * 1.35 * v, -scale * 0.15 * v * v) for x in (-half, 0.9 * half)))
    points, faces = broad_leaf_surface(edges, 1.35 * scale, scale, 0.15 * scale, 0.065)
    uvs = [(min(1, max(0, 0.5 + x / scale)), y / (1.35 * scale)) for x, y, _ in points]
    return points, faces, uvs


def _area(points, faces):
    total = 0.0
    for face in faces:
        a = points[face[0]]
        for i in range(1, len(face) - 1):
            b, c = points[face[i]], points[face[i + 1]]
            x, y, z = (b[j] - a[j] for j in range(3))
            u, v, w = (c[j] - a[j] for j in range(3))
            total += 0.5 * math.hypot(y * w - z * v, z * u - x * w, x * v - y * u)
    return total


class _Point(list):
    z = property(lambda self: self[2], lambda self, value: self.__setitem__(2, value))


class _Record(dict):
    pass


def _object(key):
    points, faces, uvs = _blade()
    mesh = _Record()
    mesh.vertices = [SimpleNamespace(co=_Point(p)) for p in points]
    mesh.loops = [SimpleNamespace(vertex_index=i) for face in faces for i in face]
    for k, loop in enumerate(mesh.loops):
        loop.index = k
    data = [SimpleNamespace(uv=uvs[loop.vertex_index]) for loop in mesh.loops]
    mesh.uv_layers = {"leaf_uv": SimpleNamespace(data=data)}
    mesh.update = lambda: None
    obj = _Record(uchuva_semantic_class="leaf", uchuva_organ_id=key)
    obj.data, obj.type = mesh, "MESH"
    return obj


class LeafFoldTests(unittest.TestCase):
    def test_effect_is_bounded_while_root_midrib_and_tip_stay_fixed(self):
        points, faces, uvs = _blade()
        area = _area(points, faces)
        span = max(x for x, _, _ in points) - min(x for x, _, _ in points)
        for seed in range(12):
            offsets = _offsets(points, uvs, seed, "leaf")
            self.assertTrue(0.01 * span < max(map(abs, offsets)) <= 0.066 * span)
            self.assertEqual(offsets[0], 0)
            self.assertEqual(offsets[-1], 0)
            self.assertEqual(offsets[5:-1:9], [0] * 32)
            folded = [(x, y, z + 1.28 * d) for (x, y, z), d in zip(points, offsets, strict=True)]
            self.assertAlmostEqual(_area(folded, faces) / area, 1, delta=0.05)

    def test_relief_tracks_veins_and_scales_with_the_blade(self):
        from uchuva_lsystem.blender_field_detail import _blade_channels

        samples = [(v / 160, _blade_channels(0.7, v / 160, folded=True)[1]) for v in range(25, 122)]
        veins = [_interveinal(0.7, v) for v, signal in samples if signal > 0.35]
        domes = [_interveinal(0.7, v) for v, signal in samples if signal < 0.01]
        self.assertLess(sum(veins) / len(veins), sum(domes) / len(domes))
        points, _, uv = _blade()
        dz = _offsets(points, uv, 42, "a")
        self.assertNotEqual(dz, _offsets(points, uv, 42, "b"))
        self.assertNotEqual(dz, _offsets(points, uv, 43, "a"))
        self.assertEqual([2 * d for d in dz], _offsets(_blade(2)[0], uv, 42, "a"))

    def test_adapter_preserves_non_blades_and_has_a_zero_control(self):
        obj = _object("a")
        points = [tuple(v.co) for v in obj.data.vertices]
        other = [dict(uchuva_semantic_class="stem"),
                 dict(uchuva_semantic_class="leaf", uchuva_organ_id="a_midrib")]
        control = apply_leaf_folds([obj], 42, strength=0)
        self.assertEqual(control["folded_blades"], 0)
        self.assertEqual([tuple(v.co) for v in obj.data.vertices], points)
        report = apply_leaf_folds([obj, *other], 42)
        json.dumps(report, allow_nan=False)
        self.assertEqual(report["folded_blades"], 1)
        self.assertGreater(report["max_offset_scene_units"], 0)
        replay = _object("a")
        apply_leaf_folds([*other, _object("b"), replay], 42, strength=0.5)
        for base, full, half in zip(points, obj.data.vertices, replay.data.vertices, strict=True):
            self.assertEqual(full.co[:2], list(base[:2]))
            self.assertAlmostEqual(half.co.z, 0.5 * (base[2] + full.co.z))
        with self.assertRaises(ValueError):
            apply_leaf_folds([obj], 42)
        for invalid in (-0.01, 1.501, math.nan, math.inf):
            with self.assertRaises(ValueError):
                apply_leaf_folds([], 42, strength=invalid)


if __name__ == "__main__":
    unittest.main()
