"""The gallery uses only temporary training fixtures and tiny synthetic frames."""

import base64
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_field_photos import build_gallery


class PhotoGalleryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root / "inputs.json"
        self.output = self.root / "review.html"
        (self.root / "train").mkdir()
        Image.new("RGB", (1600, 800), "olive").save(self.root / "train/0012.jpg")
        self.labels = self.root / "train/0012.txt"
        self.labels.write_text("0 .1 .1 .1 .1\n0 .6 .3 .2 .4\n", encoding="utf-8")
        self.case = dict(title="Capacho <1>", photo="train/0012.jpg", row=1,
                         labels=str(self.labels), render="now", note="Luz & sombra")
        self.info = dict(
            seed=73, rgb="rgb.png", morphology_sha256="a" * 64,
            camera=dict(width=100, height=80, target_reproductive_id="unit_b",
                        intrinsic_matrix=[[70, 0, 50], [0, 70, 40], [0, 0, 1]],
                        matrix_world=[[1, 0, 0, 2], [0, 1, 0, 0], [0, 0, 1, 3], [0, 0, 0, 1]]),
            instances={"1": dict(unit_id="unit_a", visible_pixels=5, bbox_xywh=[1, 2, 3, 4]),
                       "9": dict(unit_id="unit_b", visible_pixels=17, bbox_xywh=[5, 12, 30, 20])},
        )
        for folder in ("now", "old"):
            (self.root / folder).mkdir()
            Image.new("RGB", (100, 80), "forestgreen").save(self.root / folder / "rgb.png")
            self.capture(folder)

    def capture(self, folder):
        (self.root / folder / "capture.json").write_text(json.dumps(self.info), encoding="utf-8")

    def generate(self, *cases, layout=None, comparison=None):
        spec = {"cases": cases}
        if layout is not None:
            spec["layout"] = layout
        if comparison is not None:
            spec["comparison"] = comparison
        self.manifest.write_text(json.dumps(spec), encoding="utf-8")
        build_gallery(self.manifest, self.output)
        return self.output.read_text(encoding="utf-8")

    def test_embeds_full_frames_and_distinguishes_yolo_from_visible_pixel_box(self):
        page = self.generate(self.case, dict(self.case, baseline="old", title="Segundo caso"))
        images = re.findall('src="data:image/jpeg;base64,([^"]+)"', page)
        self.assertEqual(len(images), 5)
        with Image.open(io.BytesIO(base64.b64decode(images[0]))) as image:
            self.assertEqual(image.size, (1200, 600))
        self.assertIn("left:50.000000%;top:10.000000%;width:20.000000%;height:40.000000%", page)
        self.assertIn("left:5.000000%;top:15.000000%;width:30.000000%;height:25.000000%", page)
        self.assertIn("Capacho &lt;1&gt;", page)
        self.assertIn("Luz &amp; sombra", page)
        self.assertNotIn(str(self.root), page)
        self.assertNotIn("http", page)
        with self.assertRaises(FileExistsError):
            self.generate(self.case)

    def test_unseen_split_and_unpaired_files_are_rejected_before_loading(self):
        for change in (dict(photo="val/0012.jpg"), dict(labels="test/0012.txt"),
                       dict(photo="other/0012.jpg"), dict(labels="train/0099.txt")):
            with self.assertRaisesRegex(ValueError, "train|evaluación"):
                self.generate(dict(self.case, **change))
        self.assertFalse(self.output.exists())

    def test_invalid_boxes_rows_or_hidden_targets_do_not_publish(self):
        for row in (-1, 2, True):
            with self.assertRaisesRegex(ValueError, "fila"):
                self.generate(dict(self.case, row=row))
        self.info["instances"]["9"]["visible_pixels"] = 0
        self.capture("now")
        with self.assertRaisesRegex(ValueError, "visible"):
            self.generate(self.case)
        for coords in ("nan .3 .2 .2", ".9 .3 .6 .2", ".3 .3 .1 0"):
            self.labels.write_text("0 " + coords, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Caja"):
                self.generate(dict(self.case, row=0))
        self.assertFalse(self.output.exists())

    def test_reference_and_baseline_cannot_be_swapped(self):
        self.info["camera"]["reference_box_cxcywh"] = [.1, .1, .1, .1]
        self.capture("now")
        with self.assertRaisesRegex(ValueError, "anotación"):
            self.generate(self.case)
        self.info["morphology_sha256"] = "b" * 64
        self.capture("old")
        with self.assertRaisesRegex(ValueError, "árbol"):
            self.generate(dict(self.case, row=0, baseline="old"))

    def test_rejects_baseline_camera_or_rgb_mismatch(self):
        self.info["camera"]["matrix_world"][0][3] += .01
        self.capture("old")
        with self.assertRaisesRegex(ValueError, "cámara"):
            self.generate(dict(self.case, baseline="old"))
        Image.new("RGB", (101, 80)).save(self.root / "now/rgb.png")
        with self.assertRaisesRegex(ValueError, "dimensiones"):
            self.generate(self.case)
        self.assertFalse(self.output.exists())

    def test_triptych_keeps_both_silhouettes_and_validates_both_references(self):
        case = dict(self.case, baseline="old", observation="Textura <hoja>")
        self.info["camera"]["reference_box_cxcywh"] = [.1, .1, .1, .1]
        self.capture("old")
        with self.assertRaisesRegex(ValueError, "anotación"):
            self.generate(case, layout="triptych")
        self.info["camera"]["reference_box_cxcywh"] = [.6, .3, .2, .4]
        self.capture("now")
        self.info["instances"]["9"]["bbox_xywh"] = [8, 20, 24, 16]
        self.capture("old")
        page = self.generate(case, layout="triptych")
        self.assertIn('class="triptych detail"', page)
        self.assertEqual(re.findall("<figcaption><b>(.*?)</b>", page),
                         ["FOTO REAL", "BLENDER · ANTERIOR", "BLENDER · ACTUAL"])
        self.assertEqual(page.count("data:image/jpeg;base64,"), 3)
        self.assertEqual(page.count('data-x="0.6" data-y="0.3"'), 3)
        self.assertIn("left:8.000000%;top:25.000000%;width:24.000000%;height:20.000000%", page)
        self.assertIn("left:5.000000%;top:15.000000%;width:30.000000%;height:25.000000%", page)
        self.assertIn("Textura &lt;hoja&gt;", page)
        self.assertIn("Luz &amp; sombra", page)

    def make_plant(self):
        self.info["camera"].update(view="plant", target_reproductive_id=None,
                                   reference_box_cxcywh=None, plant_frame_cxcywh=[.5, .5, .6, .7])
        del self.info["instances"]
        for folder in ("now", "old"):
            self.capture(folder)
        Image.new("RGB", (150, 200)).save(self.root / "arbusto.jpg")
        return dict(title="Espaldera", view="plant", photo="arbusto.jpg", render="now", baseline="old",
                    observation="Ramas erguidas", note="¿Qué poda usarías?")

    def test_plant_views_center_zoom_without_boxes_or_maturity_claims(self):
        case = self.make_plant()
        page = self.generate(case, dict(case, photo=self.case["photo"]), layout="triptych")
        self.assertEqual(page.count('class="triptych plant"'), 2)
        self.assertEqual(page.count('data-x="0.5" data-y="0.5"'), 6)
        self.assertIn("--ratio:0.75000000", page)
        self.assertIn("Ramas erguidas", page)
        self.assertIn("¿Qué poda usarías?", page)
        for unwanted in ("<i style=", "madurez", "El capacho ocupa", "Anotación"):
            self.assertNotIn(unwanted, page)

    def test_plant_frames_fill_matching_portrait_and_widescreen_panels(self):
        case = self.make_plant()
        cases = []
        for width, height in [(120, 160), (160, 90)]:
            self.info["camera"].update(width=width, height=height)
            frame = Image.new("RGB", (width, height))
            photo = f"arbusto_{width}.jpg"
            frame.save(self.root / photo)
            for variant in ("prior", "latest"):
                folder = f"{variant}_{width}"
                (self.root / folder).mkdir()
                frame.save(self.root / folder / "rgb.png")
                self.capture(folder)
            cases.append(dict(case, photo=photo, render=f"latest_{width}", baseline=f"prior_{width}"))
        page = self.generate(*cases, layout="triptych")
        self.assertIn("--ratio:0.75000000", page)
        self.assertIn("--ratio:1.77777778", page)
        self.assertEqual(page.count('class="picture" style="width:100.000000%"'), 6)

    def test_plant_triptych_still_requires_source_camera_and_training_safeguards(self):
        case = self.make_plant()
        for source in ("val", "test", "Validation"):
            with self.assertRaisesRegex(ValueError, "evaluación"):
                self.generate(dict(case, photo=f"{source}/arbusto.jpg"), layout="triptych")
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.generate(dict(case, baseline=None), layout="triptych")
        self.info["morphology_sha256"] = "b" * 64
        self.capture("old")
        with self.assertRaisesRegex(ValueError, "árbol"):
            self.generate(case, layout="triptych")
        self.info["camera"]["intrinsic_matrix"][0][0] += 1
        self.capture("old")
        with self.assertRaisesRegex(ValueError, "cámara"):
            self.generate(case, layout="triptych")
        self.info["camera"]["target_reproductive_id"] = "unit_b"
        self.capture("old")
        with self.assertRaisesRegex(ValueError, "sin objetivo"):
            self.generate(case, layout="triptych")
        self.assertFalse(self.output.exists())

    def test_canopy_comparison_is_opt_in_and_keeps_render_controls(self):
        case = self.make_plant()
        self.info.update(training="v", metres_per_scene_unit=0.125, surface="field_v3",
                         environment=dict(daylight=dict(profile="overcast_soft", azimuth_deg=14),
                                          environment_map="sky", metering=dict(final_ev=1.5)),
                         calyx_centers_m={"unit": [0, 0, 1]})
        self.capture("old")
        self.info["calyx_centers_m"] = {"other": [0, 0, 1.5]}
        self.capture("now")
        with self.assertRaisesRegex(ValueError, "centros"):
            self.generate(case, layout="triptych")
        self.info["morphology_sha256"] = "b" * 64
        for key, new, error in (
            ("seed", 3, "semilla"), ("training", "planar", "tutorado"),
            ("metres_per_scene_unit", .25, "escala"), ("surface", "field_v2", "field_v3"),
            ("camera", dict(self.info["camera"], lens_mm=35), "cámara"),
            ("environment", dict(self.info["environment"], metering=dict(final_ev=1.2)), "exposición"),
            ("environment", dict(self.info["environment"], environment_map="other"), "entorno"),
            ("environment", dict(self.info["environment"], daylight=dict(profile="clear_midday")), "iluminación"),
        ):
            old, self.info[key] = self.info[key], new
            self.capture("now")
            with self.assertRaisesRegex(ValueError, error):
                self.generate(case, layout="triptych", comparison="canopy")
            self.info[key] = old
        self.capture("now")
        with self.assertRaisesRegex(ValueError, "árbol"):
            self.generate(case, layout="triptych")
        page = self.generate(case, layout="triptych", comparison="canopy")
        self.assertEqual(re.findall("<figcaption><b>(.*?)</b>", page),
                         ["FOTO REAL", "Render anterior", "Copa nueva"])

    def test_canopy_comparison_never_loosens_detail_or_pair_checks(self):
        with self.assertRaisesRegex(ValueError, "tríptico"):
            self.generate(dict(self.case, baseline="old"), layout="triptych", comparison="canopy")
        with self.assertRaisesRegex(ValueError, "tríptico"):
            self.generate(self.make_plant(), comparison="canopy")
        with self.assertRaisesRegex(ValueError, "surface"):
            self.generate(self.case, comparison="unknown")
        self.assertFalse(self.output.exists())
