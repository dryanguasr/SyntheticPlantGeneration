"""Projection and surface checks. The optional camera replay uses no renders."""
import json
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

from uchuva_lsystem.blender_field_capture import _camera, _exposure_correction, _frame_offset, _read_reference
from uchuva_lsystem.blender_field_detail import _blade_channels


class FieldDetailTests(unittest.TestCase):
    def test_plant_replay_requires_matching_resolution_lighting_and_valid_optics(self):
        camera = dict(view="plant", width=720, height=960, target_reproductive_id=None,
                      azimuth_deg=12, elevation_deg=6, lens_mm=32, sensor_width_mm=36,
                      clip_start=.008, clip_end=300, focus_distance_bu=21.5,
                      depth_of_field=dict(enabled_for_rgb=True, fstop=5.6),
                      intrinsic_matrix=[[640, 0, 360], [0, 640, 480], [0, 0, 1]],
                      matrix_world=[[1, 0, 0, 5], [0, 1, 0, 2], [0, 0, 1, 9], [0, 0, 0, 1]])
        source = dict(schema_version="field_capture/1", surface="field_v3", camera=camera,
                      environment=dict(daylight=dict(profile="overcast_soft"), metering=dict(final_ev=1.3)))
        default = dict(view=None, light=None, surface="field_v3", width=None, height=None)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "capture.json"
            path.write_text(json.dumps(source), encoding="utf-8")
            self.assertEqual(_read_reference(path, **default), source)
            for change in (dict(view="detail"), dict(width=960), dict(height=540),
                           dict(surface="field_v2"), dict(light="clear_midday")):
                with self.assertRaises(ValueError):
                    _read_reference(path, **{**default, **change})
            for change in (dict(view="branch"), dict(target_reproductive_id="fruit"),
                           dict(matrix_world=[[1]]), dict(clip_start=400), dict(lens_mm=math.nan),
                           dict(focus_distance_bu=0), dict(depth_of_field=dict(enabled_for_rgb=False))):
                path.write_text(json.dumps(dict(source, camera={**camera, **change})), encoding="utf-8")
                with self.assertRaises(ValueError):
                    _read_reference(path, **default)

    @unittest.skipUnless("bpy" in sys.modules, "Requires Blender for the in-memory camera")
    def test_plant_replay_uses_original_optics_and_no_geometry(self):
        import bpy
        from mathutils import Matrix

        scene = bpy.context.scene
        original = scene.camera
        existing = set(bpy.data.objects)
        fixture = SimpleNamespace(type="MESH", hide_render=False, matrix_world=Matrix.Identity(4),
                                  bound_box=[(x, y, z) for x in (-4, 3) for y in (-2, 2) for z in (0, 9)])
        try:
            first, source = _camera([fixture], "plant", -153, 1280, 720, None, None, 4, 5.6,
                                    [.505, .645, .318, .67])
            replay, pose = _camera([], "plant", None, 1280, 720, None, None, None, None, reference=source)
            self.assertEqual(first.matrix_world, replay.matrix_world)
            self.assertEqual(first.data.dof.focus_distance, replay.data.dof.focus_distance)
            self.assertEqual(source, {**pose, "name": source["name"]})
        finally:
            scene.camera = original
            for camera in set(bpy.data.objects) - existing:
                data = camera.data
                bpy.data.objects.remove(camera, do_unlink=True)
                bpy.data.cameras.remove(data)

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
