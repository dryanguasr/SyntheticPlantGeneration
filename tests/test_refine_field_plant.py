"""Pure acceptance checks for the optional headless mesh refinement."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from refine_field_plant import _fixed_geometry, _strict_improvement
from uchuva_lsystem.field_architecture import generate_field_plant
from uchuva_lsystem.nodal_repulsion import KEY


def audit(*pairs, count=5, clearance=1, ground="valid", orientation="valid"):
    return dict(
        mesh=dict(physical_collisions=[dict(object_a=a, object_b=b) for a, b in pairs],
                  audited_object_count=count, clearance_violation_count=clearance),
        ground=dict(status=ground), orientation=dict(status=orientation),
    )


class FieldRefinementTests(unittest.TestCase):
    def test_require_fewer_hard_pairs_without_regression(self):
        before = audit(("a", "b"), ("c", "d"))
        self.assertTrue(_strict_improvement(before, audit(("d", "c"))))
        self.assertFalse(_strict_improvement(before, before))
        self.assertFalse(_strict_improvement(before, audit(("a", "c"))))
        self.assertFalse(_strict_improvement(before, audit(clearance=2)))
        self.assertFalse(_strict_improvement(before, audit(count=4)))
        self.assertFalse(_strict_improvement(before, audit(ground="invalid")))
        self.assertFalse(_strict_improvement(before, audit(orientation="invalid")))

    def test_clearance_only_requires_strict_reduction_and_no_new_crossings(self):
        before, after = audit(), audit(clearance=0)
        before["mesh"]["clearance_violations"] = [dict(object_a="a", object_b="b")]
        after["mesh"]["clearance_violations"] = []
        self.assertFalse(_strict_improvement(before, after))
        self.assertTrue(_strict_improvement(before, after, clearance=True))
        self.assertFalse(_strict_improvement(before, audit(("a", "b"), clearance=0), clearance=True))
        after["mesh"]["clearance_violations"] = [dict(object_a="a", object_b="c")]
        self.assertFalse(_strict_improvement(before, after, clearance=True))

    def test_only_leaf_and_pedicel_directions_are_free(self):
        plant = generate_field_plant(2, "v")
        baseline = _fixed_geometry(plant)
        root = plant.axes[0]
        leaf = root.nodes[0].leaf
        leaf.provenance[KEY]["direction"] = [0.0, 0.0, 1.0]
        self.assertEqual(_fixed_geometry(plant), baseline)
        width = leaf.width_cm
        leaf.width_cm = 0.5 * width
        self.assertNotEqual(_fixed_geometry(plant), baseline)
        leaf.width_cm = width
        stem = root.internodes[0].provenance[KEY]
        source = stem["direction"]
        stem["direction"] = [1.0, 0.0, 0.0]
        self.assertNotEqual(_fixed_geometry(plant), baseline)
        stem["direction"] = source
        self.assertEqual(_fixed_geometry(plant), baseline)
        plant.metadata["field_architecture"]["support"]["ties"][0]["start"][0] += 0.01
        self.assertNotEqual(_fixed_geometry(plant), baseline)
