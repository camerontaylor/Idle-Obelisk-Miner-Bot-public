"""The watcher that starts the bomb rotation at 7,000 charges (features/bomb_rotation.py)."""
import unittest
from unittest import mock

from config import config_workflows as cw
from features import bomb_rotation, floors, workflows
from tests.frame_helpers import make_frame


class BombRotationFullTest(unittest.TestCase):
    def detect(self, panel=True, **counts):
        with mock.patch.object(floors, "_found", return_value={"found": panel, "score": 1.0}), \
                mock.patch.object(workflows, "_slot_count", side_effect=lambda img, name: counts.get(name)):
            return bomb_rotation.detect(make_frame(None))

    def test_each_of_the_four_bombs_hits_at_7000(self):
        for name in ("battery", "gem", "cherry", "d20"):
            with self.subTest(name=name):
                self.assertEqual(self.detect(**{name: 7000}), f"{name} 7000")
                self.assertIsNone(self.detect(**{name: 6999}))

    def test_other_bombs_unread_counts_and_a_closed_panel_never_hit(self):
        self.assertIsNone(self.detect(basic=24000, chain=9000, founders=20000))
        self.assertIsNone(self.detect())
        self.assertIsNone(self.detect(panel=False, gem=9000))

    def test_one_unread_count_does_not_hide_the_others(self):
        self.assertEqual(self.detect(battery=None, gem=7012, cherry=7001, d20=5), "gem 7012, cherry 7001")

    def test_a_hit_queues_the_rotation_which_keeps_its_timer(self):
        triggers = cw.WORKFLOWS["bomb_basic_rotation_all"]["triggers"]
        self.assertIn({"every_s": 600}, triggers)
        self.assertIn({"watcher": "bomb_rotation_full"}, triggers)
        with mock.patch.object(workflows, "_automation_paused", return_value=False), \
                mock.patch.object(workflows, "_wf_auto_enabled", return_value=True), \
                mock.patch.object(workflows, "queue_run", return_value=False) as queue:
            workflows.on_watcher_hit("bomb_rotation_full", "gem 7000")
        self.assertEqual([c.args[0] for c in queue.call_args_list], ["bomb_basic_rotation_all"])


if __name__ == "__main__":
    unittest.main()
