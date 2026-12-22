"""Offline regression checks. No Gazebo, external robot assets or hardware needed."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from field_harvest_trial import cut_geometry, event_checks, remove_faces, replay


class TrialTests(unittest.TestCase):
    def test_pedicel_midpoint_is_not_fruit_center(self):
        target = dict(center_m=[0, 0, 0], pedicel_start_m=[.2, .1, .6], pedicel_end_m=[.2, .1, .4])
        self.assertEqual(cut_geometry(target), ([.2, .1, .5], [0., 0., 1.]))
        target["pedicel_end_m"] = target["pedicel_start_m"]
        with self.assertRaises(ValueError):
            cut_geometry(target)

    def test_organ_split_retains_shared_indices_and_moves_pivot(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "husks.obj"
            path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\n" +
                            "vt 0 0\n"*4 + "vn 0 0 1\n"*4 +
                            "f 1/1/1 2/2/2 3/3/3\nf 2/2/2 3/3/3 4/4/4\n")
            remove_faces(path, dict(first_face=1, face_count=1), offset=[1, 0, 0])
            self.assertTrue(path.read_text().endswith("f 1/1/1 2/2/2 3/3/3\n"))
            selected = (path.parent / "target.obj").read_text()
            self.assertEqual(selected.splitlines()[:3], ["v 0 0 0", "v -1 1 0", "v -1 0 1"])
            self.assertTrue(selected.endswith("f 1/1/1 2/2/2 3/3/3\n"))
            with self.assertRaises(ValueError):
                remove_faces(path, dict(first_face=1, face_count=1))

    def test_native_actions_require_results_and_correct_jaw_readiness(self):
        sequence = [("initialize", "result"), ("arm", "ack"), ("cut", "ack"),
                    ("cut", "result"), ("release", "ack"), ("release", "result")]
        events = [dict(seq=i, action=action, accepted=True, phase=phase, sim_time=i, id="unit",
                       jaw_guard=dict(open_ready=action != "cut", closed_ready=action == "cut"))
                  for i, (action, phase) in enumerate(sequence, 1)]
        self.assertTrue(event_checks(events, "unit"))
        self.assertTrue(event_checks(events[1:], "unit"))
        self.assertFalse(event_checks(events, "another"))
        self.assertFalse(event_checks(events[:-1], "unit"))
        events[2]["jaw_guard"]["closed_ready"] = False
        self.assertFalse(event_checks(events, "unit"))

    def test_negative_control_requires_the_specific_rejections(self):
        rejections = [("arm", "cut_point_out_of_range"), ("cut", "state_must_be_ARMED"),
                      ("release", "state_must_be_HELD")]
        events = [dict(seq=i, action=a, reason=r, accepted=False, phase="ack", id="unit", sim_time=i)
                  for i, (a, r) in enumerate(rejections, 2)]
        self.assertTrue(event_checks(events, "unit", negative_control=True))
        self.assertFalse(event_checks(events, "unit"))
        events[0]["reason"] = "unknown_fruit"
        self.assertFalse(event_checks(events, "unit", negative_control=True))

    def test_replay_uses_observed_position_and_drops_stale_fruit_samples(self):
        plan = dict(joint_names=["jaw"], links=["tool"], phases=[dict(sim_time=0, phase="inicio")])
        samples = [dict(sim_time=.01, fruits=[dict(pose=[1, 2, 3, 0, 0, 0, 1], state="ATTACHED")])]
        fk = Mock()
        fk.forward_kinematics.return_value = dict(tool=dict(xyz_m=[0]*3, quaternion_xyzw=[0, 0, 0, 1]),
                                                 cut_point=dict(xyz_m=[0]*3))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "motion.tsv"
            path.write_text("time x y z roll pitch yaw jaw_position jaw_velocity\n"
                            "0 0 0 0 0 0 0 .005 0\n1 0 0 0 0 0 0 0 0\n")
            frames = replay(fk, None, plan, path, samples)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0]["joints"]["jaw"], .005)
        self.assertEqual(frames[0]["target_m"], [1, 2, 3])
        self.assertEqual(frames[0]["fruit_time_s"], .01)


if __name__ == "__main__":
    unittest.main()
