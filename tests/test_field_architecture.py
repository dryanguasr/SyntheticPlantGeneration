"""Field growth invariants. No Blender, Gazebo or historical pilot assets."""

import json
import math
import unittest

from uchuva_lsystem.collisions import CM_TO_SCENE_UNIT, build_scene_proxies
from uchuva_lsystem.blender_geometry import _mesh_intersection_classification, _mesh_pair_required_clearance
from uchuva_lsystem.field_architecture import (
    BASE_PRESET, PLANT_ID, TRAINING_SYSTEMS, VERSION, _search_guides,
    field_support, generate_field_plant,
)
from uchuva_lsystem.morphology import Plant
from uchuva_lsystem.nodal_repulsion import KEY, axes
from uchuva_lsystem.parameters import get_morphology_parameters
from uchuva_lsystem.reproductive_orientation import organ_direction
from uchuva_lsystem.scene import CultivationScene, PlantInstance
from uchuva_lsystem.validation import validate_morphology_tree


def replay(plant):
    scene = CultivationScene("field", VERSION, plant.seed, [PlantInstance(PLANT_ID, plant.seed)],
                              support_system=field_support(plant))
    frames, bones = {}, {}
    proxies = build_scene_proxies(scene, {PLANT_ID: plant}, frame_output=frames, bone_output=bones)
    return frames[PLANT_ID], bones[PLANT_ID], proxies


def anatomy(plant):
    return [
        (axis.id, axis.parent_node_id, part.id, part.length_cm, part.radius_cm, node.id,
         node.leaf.id, node.leaf.length_cm, node.leaf.width_cm,
         None if not node.reproductive_unit else (
             node.reproductive_unit.id, node.reproductive_unit.stage, node.reproductive_unit.pedicel.length_cm,
             node.reproductive_unit.calyx_state, organ_direction(node.reproductive_unit),
         ))
        for axis in axes(plant.axes) for part, node in zip(axis.internodes, axis.nodes, strict=True)
    ]


class FieldArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plants = {training: generate_field_plant(2, training) for training in TRAINING_SYSTEMS}

    def test_reproducible_and_serializable_with_effective_parameters(self):
        tree = self.plants["v"].to_dict()
        self.assertEqual(tree, generate_field_plant(2, "v").to_dict())
        loaded = Plant.from_dict(json.loads(json.dumps(tree, allow_nan=False)))
        self.assertEqual(loaded.to_dict(), tree)
        self.assertEqual(field_support(loaded).to_dict(), field_support(self.plants["v"]).to_dict())
        support = field_support(loaded)
        support.lines[0].start[0] += 1
        self.assertEqual(loaded.to_dict(), tree)
        self.assertEqual(loaded.parameter_preset, VERSION)
        self.assertIn(VERSION, loaded.script_version)
        self.assertEqual(get_morphology_parameters(BASE_PRESET)["reproduction"]["calyx_ribs_range"]["max"], 5)

    def test_training_steers_the_same_axillary_architecture(self):
        free, planar, v = (self.plants[k] for k in ("free", "planar", "v"))
        self.assertEqual(anatomy(free), anatomy(planar))
        self.assertEqual(anatomy(planar), anatomy(v))
        flat = [a.internodes[0].provenance[KEY]["direction"] for a in planar.axes[0].child_axes]
        split = [a.internodes[0].provenance[KEY]["direction"] for a in v.axes[0].child_axes]
        self.assertGreater(len(flat), 1)
        self.assertTrue(all(abs(d[0]) > abs(d[1]) for d in flat))
        self.assertLess(split[0][1] * split[1][1], 0)
        self.assertTrue(all(abs(d[0]) < abs(d[1]) for d in split))
        self.assertFalse(field_support(free).enabled)
        self.assertEqual(field_support(free).lines, [])

    def test_support_anchors_replay_at_nodes_and_wires(self):
        for training in ("planar", "v"):
            plant = self.plants[training]
            system = field_support(plant)
            frames, bones, proxies = replay(plant)
            wires = {wire.id: wire for wire in system.lines}
            self.assertEqual(len(wires), 2)
            self.assertTrue(system.ties)
            for tie, contact in zip(system.ties, system.contacts, strict=True):
                self.assertEqual(contact.id, tie.id)
                self.assertLess(math.dist(frames[contact.organ_id][0], tie.start), 1e-9)
                line = wires[tie.support_line_id]
                self.assertEqual(tie.end[1:], line.start[1:])
                self.assertLessEqual(line.start[0], tie.end[0])
                self.assertLessEqual(tie.end[0], line.end[0])
            samples = [p for p in _search_guides(proxies) if p.kind == "support_line"]
            self.assertGreater(len(samples), len(wires))
            self.assertTrue(all(math.dist(p.start, p.end) <= 0.250001 for p in samples))
            for axis in axes(plant.axes):
                previous = frames[axis.parent_node_id][0] if axis.order else (0, 0, 0)
                for part in axis.internodes:
                    bone = bones[part.id]
                    self.assertEqual(previous, bone["start"])
                    self.assertAlmostEqual(math.dist(previous, bone["end"]), part.length_cm * CM_TO_SCENE_UNIT)
                    previous = bone["end"]

    def test_gravity_light_and_limits_are_explicit(self):
        for plant in self.plants.values():
            report = validate_morphology_tree(plant)
            self.assertFalse(report["errors"])
            self.assertTrue(report["parameter_contract"]["snapshot_verified"])
            self.assertEqual(report["summary"]["nodal_growth_poses"]["missing"], 0)
            self.assertEqual(report["summary"]["leaf_light_response"]["assigned_leaf_count"], plant.node_count())
            info = plant.metadata["field_architecture"]
            self.assertEqual(info["mesh_validation"], "pending")
            self.assertNotIn("visual_occlusions", info["proxy_contact_counts"])
            self.assertEqual(info["visual_occlusion"], "requires_projection")
            self.assertEqual(info["light_field"]["registered_leaf_count"], plant.node_count())
            leaves = [n.leaf for a in axes(plant.axes) for n in a.nodes]
            self.assertTrue(all(0.04 <= leaf.transverse_arch_ratio <= 0.10 for leaf in leaves))
            self.assertGreater(len({leaf.transverse_arch_ratio for leaf in leaves}), 1)
            self.assertEqual({leaf.shape for leaf in leaves}, {"ovate_cordate_acuminate", "ovate_cordate"})
            for axis in axes(plant.axes):
                for node in axis.nodes:
                    organ = node.reproductive_unit
                    if not organ:
                        continue
                    self.assertEqual(organ.pedicel.node_id, node.id)
                    self.assertEqual(organ.pedicel.connects_to, organ.id)
                    if organ.stage == "flower":
                        self.assertTrue(0.8 <= organ.pedicel.length_cm <= 1.8)
                    else:
                        self.assertTrue(1.8 <= organ.pedicel.length_cm <= 2.3)
                        self.assertLess(organ_direction(organ)[2], 0)
                        self.assertEqual(organ.calyx.ribs, 10)
                        self.assertEqual(organ.calyx.provenance["ridge_pattern"], "five_alternating_pairs")

    def test_directional_light_and_vigor_are_independent_inputs(self):
        east = generate_field_plant(2, "free", light_azimuth_deg=360)
        west = generate_field_plant(2, "free", light_azimuth_deg=180)
        self.assertEqual(anatomy(east), anatomy(west))
        tip = east.axes[0].nodes[-1].id
        self.assertGreater(replay(east)[0][tip][0][0], replay(west)[0][tip][0][0])
        self.assertEqual(east.metadata["field_architecture"]["light_azimuth_deg"], 0)
        weaker = generate_field_plant(2, "free", vigor=0.7)
        self.assertLess(weaker.axes[0].growth_budget_length_cm, east.axes[0].growth_budget_length_cm)
        self.assertNotEqual(weaker.metadata["effective_parameters_sha256"], east.metadata["effective_parameters_sha256"])

    def test_leafy_canopy_changes_size_without_inventing_organs(self):
        open_plant = self.plants["planar"]
        leafy = generate_field_plant(2, "planar", canopy="leafy")
        self.assertFalse(validate_morphology_tree(leafy)["errors"])
        self.assertEqual(leafy.metadata["field_architecture"]["canopy"], "leafy")
        for before, after in zip(anatomy(open_plant), anatomy(leafy), strict=True):
            self.assertEqual(before[:4] + before[5:7] + before[9:], after[:4] + after[5:7] + after[9:])
        self.assertGreater(leafy.axes[0].internodes[0].radius_cm, open_plant.axes[0].internodes[0].radius_cm)

        def area_proxy(plant):
            return sum(n.leaf.length_cm * n.leaf.width_cm for a in axes(plant.axes) for n in a.nodes)
        self.assertGreater(area_proxy(leafy), area_proxy(open_plant))

    def test_layers_change_lateral_spread_and_leaf_area_without_new_buds(self):
        paired = {}
        for training in TRAINING_SYSTEMS:
            before = self.plants[training]
            plant = generate_field_plant(2, training, canopy="layered")
            self.assertFalse(validate_morphology_tree(plant)["errors"])
            self.assertEqual(plant.to_dict(), Plant.from_dict(plant.to_dict()).to_dict())
            self.assertEqual(plant.metadata["field_architecture"]["crown"]["status"], "engineering_heuristic")
            for a, b in zip(anatomy(before), anatomy(plant), strict=True):
                self.assertEqual(a[:4] + a[5:7] + a[9:], b[:4] + b[5:7] + b[9:])
            frames = replay(plant)[0]
            for tie, contact in zip(field_support(plant).ties, field_support(plant).contacts, strict=True):
                self.assertLess(math.dist(tie.start, frames[contact.organ_id][0]), 1e-9)
            leaves = [n.leaf for a in axes(plant.axes) for n in a.nodes]
            self.assertLess(leaves[0].provenance["layered_expansion"]["factor"], 1)
            for leaf in leaves:
                control = leaf.provenance["layered_expansion"]
                for dim in ("length_cm", "width_cm"):
                    self.assertAlmostEqual(getattr(leaf, dim), control["original_" + dim] * control["factor"],
                                           delta=.00051)
            paired[training] = plant
        self.assertEqual(len({p.metadata["effective_parameters_sha256"] for p in paired.values()}), 3)
        for name in ("planar", "v"):
            early = [a.internodes[0].provenance[KEY]["direction"] for a in paired[name].axes[0].child_axes]
            k = 0 if name == "planar" else 1
            self.assertLess(early[0][k] * early[1][k], 0.)

    def test_tie_exemption_only_at_declared_attachment(self):
        tie = dict(uchuva_plant_id=PLANT_ID, uchuva_organ_id="tie_0", uchuva_plant_role="support",
                   uchuva_support_attachment_node_id="axis_0_node_5", uchuva_require_declared_contact=True)
        stem = dict(uchuva_plant_id=PLANT_ID, uchuva_axis_id="axis_0", uchuva_internode_index=5,
                    uchuva_semantic_class="stem", uchuva_organ_kind="axis_segment")
        self.assertEqual(_mesh_intersection_classification(tie, stem), "intentional_support")
        self.assertEqual(_mesh_pair_required_clearance(tie, stem), 0)
        stem["uchuva_internode_index"] = 1
        self.assertEqual(_mesh_intersection_classification(stem, tie), "physical_collision")
        self.assertGreater(_mesh_pair_required_clearance(tie, stem), 0)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            generate_field_plant(2, "v", canopy="invalid")
        for value in (0, 0.69, 1.31, True, math.inf, math.nan, None, "1.0"):
            with self.assertRaises(ValueError):
                generate_field_plant(2, "v", vigor=value)
        with self.assertRaises(ValueError):
            generate_field_plant(2, "v", light_azimuth_deg=math.inf)
        with self.assertRaises(ValueError):
            generate_field_plant(2, "unsupported")
        with self.assertRaises(ValueError):
            generate_field_plant(True, "free")
