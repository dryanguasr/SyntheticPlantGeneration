"""Pure regression tests for the plant-only SDFormat interpreter."""

from collections import defaultdict
import copy
import json
import math
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from uchuva_gazebo.static_plant import write_static_plant
from uchuva_lsystem.collisions import build_scene_proxies
from uchuva_lsystem.field_architecture import PLANT_ID, field_support, generate_field_plant
from uchuva_lsystem.grammar import generate_morphology_tree
from uchuva_lsystem.morphology import Plant
from uchuva_lsystem.scene import CultivationScene, PlantInstance


class StaticPlantTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plant = generate_morphology_tree(73)

    def test_lods_change_contacts_only_and_preserve_source(self):
        original = copy.deepcopy(self.plant.to_dict())
        visuals = []
        for lod in range(3):
            folder = self.root / str(lod)
            info = write_static_plant(self.plant, folder, metres_per_scene_unit=.125, lod=lod)
            self.assertEqual(json.loads((folder / "identity.json").read_text(encoding="utf-8")), info)
            model = ET.parse(folder / "model.sdf").find("model")
            self.assertEqual(model.findtext("static"), "true")
            self.assertEqual(len(model.findall("link")), 1)
            self.assertEqual(model.findall("joint"), [])
            collisions = model.findall("link/collision")
            counts = info["counts"]
            expected = [0, counts["stems"], counts["stems"] + counts["calyces"]]
            self.assertEqual(len(collisions), expected[lod])
            self.assertEqual({x.get("name") for x in collisions},
                             {o["collision"] for o in info["organs"] if o["collision"]})
            self.assertTrue(all(not o["collision"] for o in info["organs"] if o["kind"] == "leaf"))
            visuals.append({uri.text: (folder / uri.text).read_bytes() for uri in model.findall(".//mesh/uri")})
        self.assertEqual(original, self.plant.to_dict())
        self.assertEqual(visuals[0], visuals[1])
        self.assertEqual(visuals[1], visuals[2])

    def test_batch_face_ranges_cover_obj_exactly_once(self):
        folder = self.root / "plant"
        info = write_static_plant(self.plant, folder, metres_per_scene_unit=.125)
        expected = defaultdict(int)
        for item in info["organs"]:
            name = item["visual"]
            self.assertEqual(item["first_face"], expected[name])
            expected[name] += item["face_count"]
        self.assertEqual(sum(expected.values()), info["counts"]["triangles"])
        self.assertLess(info["counts"]["visuals"], info["counts"]["leaves"])
        for name, count in expected.items():
            lines = (folder / f"meshes/{name}.obj").read_text().splitlines()
            self.assertIn(f"mtllib {name}.mtl", lines)
            self.assertIn(f"usemtl {name}", lines)
            self.assertIn(f"newmtl {name}", (folder / f"meshes/{name}.mtl").read_text())
            self.assertEqual(sum(line.startswith("f ") for line in lines), count)
            self.assertTrue(all(math.isfinite(float(v)) for line in lines
                                if line.startswith("v ") for v in line.split()[1:]))

    def test_posed_field_uses_its_metric_calyx_centres_and_supports(self):
        source = generate_field_plant(73, "v", vigor=.7)
        plant = Plant.from_dict(json.loads(json.dumps(source.to_dict())))
        support = field_support(plant)
        scene = CultivationScene("test", "test", plant.seed,
                                 plant_instances=[PlantInstance(PLANT_ID, plant.seed)])
        proxies = build_scene_proxies(scene, {PLANT_ID: plant})
        targets = {p.proxy_id: p.center for p in proxies if p.kind == "calyx"}
        folder = self.root / "field"
        info = write_static_plant(plant, folder, metres_per_scene_unit=.125, lod=2)
        counts = info["counts"]
        self.assertGreater(len(targets), 0)
        self.assertEqual(counts["calyces"], len(targets))
        self.assertEqual(counts["posts"], len(support.posts))
        self.assertEqual(counts["lines"], len(support.lines))
        self.assertEqual(counts["ties"], len(support.ties))
        self.assertEqual({(o["node_id"], o["support_line_id"]) for o in info["organs"]
                          if o["kind"] == "support_tie"},
                         {(c.organ_id, c.support_element_id) for c in support.contacts})
        self.assertEqual(counts["collisions"], sum(counts[k] for k in ("stems", "calyces", "posts", "lines")))
        collisions = {c.get("name"): c for c in ET.parse(folder / "model.sdf").findall(".//collision")}
        for item in info["organs"]:
            if item["kind"] == "calyx":
                center = targets[f"{PLANT_ID}:{item['id']}"]
                self.assertEqual(item["center_m"], [v * .125 for v in center])
                self.assertIsNone(item["agronomic_maturity"])
                pose = collisions[item["collision"]].findtext("pose")
                self.assertLess(math.dist(list(map(float, pose.split()[:3])), item["center_m"]), 1e-8)
        with self.assertRaises(ValueError):
            write_static_plant(plant, self.root / "scaled", metres_per_scene_unit=.1)

    def test_rejects_invalid_inputs_before_writing_and_never_overwrites(self):
        path = self.root / "invalid"
        for scale, lod in ((0, 1), (math.nan, 1), (.125, 3), (.125, False)):
            with self.assertRaises(ValueError):
                write_static_plant(self.plant, path, metres_per_scene_unit=scale, lod=lod)
        with self.assertRaises(FileExistsError):
            write_static_plant(self.plant, self.root, metres_per_scene_unit=.125)
        self.plant.axes[0].internodes[1].id = self.plant.axes[0].internodes[0].id
        with self.assertRaises(ValueError):
            write_static_plant(self.plant, path, metres_per_scene_unit=.125)
        self.assertFalse(path.exists())
