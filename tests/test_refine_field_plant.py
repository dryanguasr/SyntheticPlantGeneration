"""Pure acceptance checks for the optional headless mesh refinement."""

from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from refine_field_plant import _candidate_policy, _fixed_geometry, _strict_improvement
from uchuva_lsystem.blender_pose_repair_v2 import _joint_proposals
from uchuva_lsystem.field_architecture import generate_field_plant
from uchuva_lsystem.nodal_repulsion import KEY, dot, joint_candidates, joint_direction


def audit(*pairs, count=5, clearance=1, ground="valid", orientation="valid"):
    return dict(
        mesh=dict(physical_collisions=[dict(object_a=a, object_b=b) for a, b in pairs],
                  audited_object_count=count, clearance_violation_count=clearance),
        ground=dict(status=ground), orientation=dict(status=orientation),
    )


class FieldRefinementTests(unittest.TestCase):
    def test_default_and_leaf_search_keep_the_original_order(self):
        before, axis = (25, -32), joint_direction(10, -22)
        self.assertIsNone(_candidate_policy(None))
        for kind in ("leaf", "reproductive"):
            expected = joint_candidates(before, axis, kind=kind, limit=48)
            actual = _joint_proposals(None, before, axis, kind=kind, limit=48)
            self.assertEqual(actual, expected)
        fine = _joint_proposals(_candidate_policy(1), before, axis, kind="leaf", limit=48)
        self.assertEqual(fine, joint_candidates(before, axis, kind="leaf", limit=48))

    def test_fine_search_moves_along_the_excursion_limit(self):
        axis = joint_direction(0, 0)
        for bound in (45, 75):
            before = (bound, 0)
            kwargs = dict(kind="reproductive", limit=96, excursion_limit_deg=bound)
            poses = _joint_proposals(_candidate_policy(1), before, axis, **kwargs)
            self.assertEqual(poses, _joint_proposals(_candidate_policy(1), before, axis, **kwargs))
            self.assertEqual(len(set(poses)), 96)
            self.assertNotIn(before, poses)
            directions = [joint_direction(*p) for p in poses]
            self.assertTrue(all(dot(axis, d) >= math.cos(math.radians(bound)) for d in directions))
            self.assertTrue(all(d[2] <= 0.4 for d in directions))
            boundary = [d[2] for d in directions if abs(dot(axis, d) - math.cos(math.radians(bound))) < 1e-6]
            self.assertLess(min(boundary), 0)
            self.assertGreater(max(boundary), 0)

    def test_custom_proposals_cannot_relax_bounds_or_budget(self):
        for invalid in (0, -1, 15, math.nan, math.inf):
            with self.assertRaises(ValueError):
                _candidate_policy(invalid)
        for poses in ([(90, 0)], [(0, math.nan)], [(0, 0), (1, 0)]):
            with self.assertRaises(ValueError):
                _joint_proposals(lambda *a, **kw: poses, (0, 0), (1, 0, 0), kind="reproductive", limit=1)

    def test_require_fewer_hard_pairs_without_regression(self):
        before = audit(("a", "b"), ("c", "d"))
        self.assertTrue(_strict_improvement(before, audit(("d", "c"))))
        self.assertFalse(_strict_improvement(before, before))
        self.assertFalse(_strict_improvement(before, audit(("a", "c"))))
        self.assertFalse(_strict_improvement(before, audit(clearance=2)))
        self.assertFalse(_strict_improvement(before, audit(count=4)))
        self.assertFalse(_strict_improvement(before, audit(ground="invalid")))
        self.assertFalse(_strict_improvement(before, audit(orientation="invalid")))
        partial = audit(("a", "b"))
        partial["mesh"]["status"] = "invalid"
        self.assertFalse(_strict_improvement(before, partial, require_valid=True))
        complete = audit(clearance=0)
        complete["mesh"]["status"] = "valid"
        self.assertTrue(_strict_improvement(before, complete, require_valid=True))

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
