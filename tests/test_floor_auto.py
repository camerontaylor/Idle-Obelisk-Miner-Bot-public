"""Floor Auto guard: switch auto-descend back on, never during trips, pauses or busy locks."""
import importlib.util
import itertools
from pathlib import Path
import sys
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


class FloorAutoTests(unittest.TestCase):
    def setUp(self):
        self.state = types.SimpleNamespace(ingame_action_lock=threading.Lock(),
                                           automation_paused=False, floor_auto_restored=0)
        self.settings = types.SimpleNamespace(FLOOR_AUTO_GUARD=True, FLOOR_AUTO_CHECK_INTERVAL_S=5.0)
        frame = np.zeros((1600, 900, 3), np.uint8)
        self.frame = types.SimpleNamespace(img=frame)
        self.frames = types.SimpleNamespace(latest=Mock(return_value=self.frame),
                                            wait_after=Mock(return_value=self.frame))
        self.fresh = Mock(return_value=(frame, 900, 1600))
        self.tap = Mock(return_value=True)
        stubs = {
            "config.app_state": self.state, "config.settings": self.settings,
            "core.file_logger": types.SimpleNamespace(bot_log=Mock()),
            "core.frames": self.frames,
            "core.game_state": types.SimpleNamespace(is_game_running=Mock(return_value=True)),
            "core.screen_cache": types.SimpleNamespace(get_screen=self.fresh),
            "core.tapper": types.SimpleNamespace(tap=self.tap),
        }
        spec = importlib.util.spec_from_file_location("floor_auto_under_test", ROOT / "features/floor_auto.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(module)
        module.time = types.SimpleNamespace(sleep=Mock(), time=time.time)
        # 'import config.x as y' binds the already imported real package attribute: set explicitly.
        module.state, module.s = self.state, self.settings
        module.frames = self.frames
        module.get_screen, module.tap = self.fresh, self.tap
        self.f = module
        self.f._target_restored = False

    def reads(self, *values):
        # The toggle confirm polls fresh frames (2026-12-14), so further reads
        # after the listed ones repeat the last value.
        it = itertools.chain(values, itertools.repeat(values[-1]))
        self.f._read = Mock(side_effect=lambda img: (next(it), (843, 867)))

    def test_on_or_unknown_takes_no_lock_and_no_tap(self):
        for value, expected in ((True, "on"), (None, "unknown (toggle not visible)")):
            self.reads(value)
            self.assertEqual(self.f.check_once(), expected)
        self.fresh.assert_not_called()
        self.tap.assert_not_called()

    def test_no_recent_frame_is_unknown_without_a_capture(self):
        self.frames.latest.return_value = None
        self.assertEqual(self.f.check_once(), "unknown (no frame)")
        self.frames.latest.assert_called_once_with(max_age=5.0)
        self.fresh.assert_not_called()
        self.tap.assert_not_called()

    def test_wake_waits_for_a_frame_captured_after_the_wake(self):
        self.f._urgent_until = self.f._wake_ts = 0.0
        self.f.wake()
        wake_ts = self.f._wake_ts
        self.reads(True)
        self.assertEqual(self.f.check_once(), "on")
        self.frames.wait_after.assert_called_once_with(
            wake_ts, timeout=self.f.WAKE_RETRY_S, max_age=5.0)
        self.frames.latest.assert_not_called()
        self.f._urgent_until = self.f._wake_ts = 0.0

    def test_off_is_confirmed_on_a_fresh_frame_then_tapped_and_verified(self):
        self.reads(False, False, True)
        self.assertEqual(self.f.check_once(), "restored")
        self.tap.assert_called_once_with(843, 867, jitter=3)
        self.assertEqual(self.state.floor_auto_restored, 1)
        self.assertFalse(self.state.ingame_action_lock.locked())

    # ---- phase S5d: the guard records what a request would do; requesting is a trial setting

    def journal(self):
        self.records = []
        self.f._journal = self.records.append
        self.f._episode = None
        self.state.workflows = {"floor_manager": {"enabled": True}}
        self.queue = Mock(return_value=True)
        self.f._request = self.queue
        return self.records

    def test_the_default_taps_as_before_and_records_that_it_would_request(self):
        records = self.journal()
        self.reads(False, False, True)
        self.assertEqual(self.f.check_once(), "restored")
        self.tap.assert_called_once_with(843, 867, jitter=3)
        self.queue.assert_not_called()
        self.assertEqual([(r["event"], r.get("mode"), r["would_request"]) for r in records],
                         [("off", "tap", True), ("on", None, True)])
        self.assertEqual((records[1]["by"], records[1]["requested"]), ("tap", False))
        self.assertEqual(self.state.floor_auto_would_request, 1)
        self.assertEqual(getattr(self.state, "floor_auto_requested", 0), 0)
        self.assertIsNone(self.f._episode)

    def test_one_record_per_episode_not_per_check(self):
        records = self.journal()
        self.state.ingame_action_lock.acquire()
        try:
            self.reads(False)
            for _ in range(4):
                self.assertEqual(self.f.check_once(), "busy")
        finally:
            self.state.ingame_action_lock.release()
        self.assertEqual([r["event"] for r in records], ["off"])
        self.assertEqual(self.state.floor_auto_would_request, 1)

    def test_floor_manager_off_would_not_request(self):
        records = self.journal()
        self.state.workflows = {"floor_manager": {"enabled": False}}
        self.settings.FLOOR_AUTO_GUARD_REQUEST = True
        self.reads(False, False, True)
        self.assertEqual(self.f.check_once(), "restored")       # nobody would serve a request: tap
        self.queue.assert_not_called()
        self.assertEqual((records[0]["would_request"], records[0]["mode"]), (False, "tap"))
        self.assertEqual(getattr(self.state, "floor_auto_would_request", 0), 0)

    def test_request_mode_queues_one_run_and_takes_no_lock_and_no_tap(self):
        records = self.journal()
        self.settings.FLOOR_AUTO_GUARD_REQUEST = True
        self.reads(False, False, False, True)
        for _ in range(3):
            self.assertEqual(self.f.check_once(), "requested")
        self.queue.assert_called_once_with()
        self.fresh.assert_not_called()                           # no capture of its own
        self.tap.assert_not_called()
        self.assertEqual(self.state.floor_auto_requested, 1)
        self.assertEqual(self.f.check_once(), "on")              # the floor check switched it on
        self.assertEqual([(r["event"], r.get("by")) for r in records], [("off", None), ("on", "request")])
        self.assertEqual(self.state.floor_auto_restored, 0)

    def test_request_mode_taps_when_the_queue_refuses(self):
        records = self.journal()
        self.settings.FLOOR_AUTO_GUARD_REQUEST = True
        self.queue.return_value = False
        self.reads(False, False, True)
        self.assertEqual(self.f.check_once(), "restored")
        self.tap.assert_called_once()
        self.assertEqual(records[0]["mode"], "tap")

    def test_request_mode_taps_after_the_grace_or_when_floor_manager_goes_off(self):
        for case in ("grace", "switched off"):
            with self.subTest(case=case):
                records = self.journal()
                self.tap.reset_mock()
                self.settings.FLOOR_AUTO_GUARD_REQUEST = True
                self.reads(False, False, False, True)
                self.assertEqual(self.f.check_once(), "requested")
                if case == "grace":
                    self.f._episode["since"] -= self.f.REQUEST_GRACE_S
                else:
                    self.state.workflows["floor_manager"]["enabled"] = False
                self.assertEqual(self.f.check_once(), "restored")
                self.tap.assert_called_once()
                self.queue.assert_called_once_with()             # not requested again
                self.assertEqual(records[-1]["by"], "tap")

    def test_a_hold_ends_the_episode_without_a_tap_or_a_stale_grace(self):
        self.journal()
        self.settings.FLOOR_AUTO_GUARD_REQUEST = True
        self.reads(False)
        self.assertEqual(self.f.check_once(), "requested")
        self.state.floor_claim_hold = True                       # the run parked the miner: off is wanted
        self.assertEqual(self.f.check_once(), "blocked")
        self.assertIsNone(self.f._episode)
        self.state.floor_claim_hold = False
        self.assertEqual(self.f.check_once(), "requested")       # a new episode asks again
        self.assertEqual(self.queue.call_count, 2)
        self.tap.assert_not_called()

    def test_the_real_request_is_an_urgent_watcher_trigger(self):
        import features.workflows as workflows
        with patch.object(workflows, "queue_run", return_value=True) as queue_run:
            self.assertTrue(self.f._request())
        queue_run.assert_called_once_with("floor_manager", priority="urgent", expires_s=self.f.REQUEST_GRACE_S,
                                          source="the floor Auto guard", origin="watcher")

    def test_cached_off_but_fresh_on_does_not_tap(self):
        self.reads(False, True)
        self.assertEqual(self.f.check_once(), "on")
        self.tap.assert_not_called()

    def test_tap_without_effect_reports_failed(self):
        self.reads(False, False, False)
        self.assertEqual(self.f.check_once(), "failed")
        self.assertEqual(self.state.floor_auto_restored, 0)

    def test_after_a_start_waits_for_the_first_floor_claim(self):
        """2026-12-13 07:03/07:13: Auto went on 5 s after each restart and the
        miner climbed 60 -> 72 before the first claim moved it back."""
        self.f._started_ts = time.time()
        self.reads(False, False, True)
        self.assertEqual(self.f.check_once(), "blocked")
        self.assertIn("first floor claim", self.f._blocked())
        self.tap.assert_not_called()
        self.state.floor_claim_published = True       # the actuator answered: free (Auto)
        self.assertEqual(self.f.check_once(), "restored")

    def test_the_start_wait_ends_without_a_claim(self):
        """Workflows off: no claim ever comes, so the guard acts after the wait."""
        self.f._started_ts = time.time() - self.f.BOOT_CLAIM_WAIT_S - 1
        self.reads(False, False, True)
        self.assertEqual(self.f.check_once(), "restored")

    def test_pause_and_busy_lock_never_tap(self):
        self.state.automation_paused = True
        self.assertEqual(self.f.check_once(), "blocked")
        self.state.automation_paused = False
        self.reads(False)
        with self.state.ingame_action_lock:
            self.assertEqual(self.f.check_once(), "busy")
        self.tap.assert_not_called()

    def test_the_blocked_predicate_has_no_side_effects(self):
        """Audit B7: `_blocked()` published the saved target claim, and it is
        read three times per check and by the arbiter's journal, so a brief
        target hold could appear that the policy had not chosen."""
        with patch("features.targets.restore_after_restart") as restore:
            self.f._blocked()
        restore.assert_not_called()

    def test_the_saved_target_is_restored_once_by_the_first_check(self):
        with patch("features.targets.restore_after_restart") as restore:
            self.reads(False, False, True)
            self.assertEqual(self.f.check_once(), "restored")
            restore.assert_called_once()
            self.reads(False, False, True)
            self.assertEqual(self.f.check_once(), "restored")
        restore.assert_called_once()

    def test_a_pause_defers_the_restore(self):
        """The star step calls `restore_target_once` unconditionally, so the
        owner's pause must defer it, and the deferral must not latch it
        (review follow-up N2's latch nit): a later tick still restores."""
        with patch("features.targets.restore_after_restart") as restore:
            self.f._target_restored = False
            self.state.automation_paused = True
            self.assertFalse(self.f.restore_target_once())
            restore.assert_not_called()
            self.state.automation_paused = False
            self.assertTrue(self.f.restore_target_once())
        restore.assert_called_once()


if __name__ == "__main__":
    unittest.main()
