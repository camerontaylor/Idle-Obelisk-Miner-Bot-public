"""The first floor check after a start (features/start_check.py): at once, but
after the buffs and the build targets (owner 2027-01-02)."""
import unittest
from unittest import mock

import numpy as np

import config.app_state as state
from features import buff_zone, floor_buffs, start_check, target_queue, targets
from tests.frame_helpers import make_frame

STEP = 0.43
IMG = np.zeros((1600, 900, 3), np.uint8)


class StartCheckTest(unittest.TestCase):
    def setUp(self):
        self.t, self.panel, self.buff = 1000.0, 0.0, False
        self.runs = {"target_upgrade": {"enabled": True, "last_status": ""}}
        start_check.reset()
        self.addCleanup(start_check.reset)
        for target, name, value in (
                (state, "floor_claim_published", False), (state, "automation_paused", False),
                (state, "workflows_running", None), (state, "workflows", self.runs), (state, "buff_frame_ts", 0.0),
                (floor_buffs, "star_buff_wanted", lambda now=None: self.buff),
                (buff_zone, "panel_closed_score", lambda img: (self.panel, None)),
                (target_queue, "workflows_running_it", lambda: True), (targets, "saved_floor", lambda: None)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def frames(self, n, looked=True):
        """The hits of `n` frames, in list order."""
        hits = []
        for _ in range(n):
            self.t += STEP
            if looked:
                state.buff_frame_ts = self.t            # what the exp_buff row does before these two
            frame = make_frame(IMG, ts=self.t)
            hits += [name for name, check in (("targets", start_check.targets_detect),
                                              ("floor", start_check.floor_detect)) if check(frame)]
        return hits

    def test_buffs_then_targets_then_floor_each_once(self):
        self.assertEqual(self.frames(4), [])            # 1.3 s: no proof yet that no buff runs
        self.assertEqual(self.frames(5), ["targets"])   # the floor waits for the pass
        for status in ("busy", "yielded"):
            self.runs["target_upgrade"]["last_status"] = status
            self.assertEqual(self.frames(2), [], status)
        self.runs["target_upgrade"]["last_status"] = "ok"
        self.assertEqual(self.frames(5), ["floor"])

    def test_a_star_buff_goes_first_and_needs_two_looks(self):
        self.buff = True
        self.assertEqual(self.frames(1), [])
        self.assertEqual(self.frames(5), ["floor"])

    def test_a_saved_target_floor_is_restored_by_the_floor_step(self):
        with mock.patch.object(targets, "saved_floor", lambda: 97):
            self.assertEqual(self.frames(8), ["floor"])

    def test_without_the_target_workflow_the_floor_does_not_wait(self):
        with mock.patch.object(target_queue, "workflows_running_it", lambda: False):
            self.assertEqual(self.frames(8), ["floor"])

    def test_a_hidden_buff_column_is_no_look(self):
        self.assertEqual(self.frames(10, looked=False), [])      # a message covers it, or BUFF_ZONE_MODE off
        self.panel = 1.0
        self.assertEqual(self.frames(10), [])                    # the stats panel is collapsed
        self.panel = 0.0
        self.assertEqual(self.frames(5), ["targets"])

    def test_looks_from_before_a_long_menu_do_not_count(self):
        self.frames(3)
        self.t += floor_buffs.BUFF_SEEN_S + 1
        self.assertEqual(self.frames(4), [])
        self.assertEqual(self.frames(1), ["targets"])

    def test_a_pause_keeps_the_check_for_later(self):
        state.automation_paused = True
        self.assertEqual(self.frames(8), [])
        state.automation_paused = False
        self.assertEqual(self.frames(5), ["targets"])

    def test_nothing_after_the_first_claim(self):
        state.floor_claim_published = True
        self.assertEqual(self.frames(8), [])


class SavedFloorTest(unittest.TestCase):
    def test_only_an_armed_wanted_target_with_a_floor(self):
        for data, wanted, floor in (({"_armed": "x", "_farm_floor": 96}, True, 96), ({"_armed": "x"}, True, None),
                                    ({"_armed": "x", "_farm_floor": 96}, False, None), ({"_farm_floor": 96}, True, None)):
            with mock.patch.object(targets, "_load", lambda: data), \
                    mock.patch.object(targets, "_still_wanted", lambda name: wanted):
                self.assertEqual(targets.saved_floor(), floor, data)


if __name__ == "__main__":
    unittest.main()
