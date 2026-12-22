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

    def generate(self, *cases):
        self.manifest.write_text(json.dumps({"cases": cases}), encoding="utf-8")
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
