"""Converted workflow steps count hits only for outcomes that acted."""
import unittest
from unittest.mock import patch

from features import founders, freebies, lootbug, notices, workflows


class WorkflowHitAccountingTests(unittest.TestCase):
    def test_founders_hit_only_when_bundles_were_claimed(self):
        for claimed, expected in ((0, False), (1, True), (3, True)):
            with self.subTest(claimed=claimed):
                with patch.object(founders, "claim", return_value=claimed), \
                     patch.object(workflows, "_note_hit") as hit, \
                     patch.object(workflows, "_log_step"):
                    self.assertTrue(workflows._step_claim_founders({}, {}))
                self.assertEqual(hit.called, expected)
                if expected:
                    self.assertIn(f"claimed {claimed} Founders", hit.call_args.args[0])

    def test_freebies_hit_only_after_a_claim(self):
        for outcome, expected in (
            ("claimed", True), ("claimed_not_closed", True),
            ("visited", False), ("full_not_claimed", False),
            ("not_found", False), ("unavailable", False),
            ("tap_failed", False), ("cancelled", False),
        ):
            with self.subTest(outcome=outcome):
                with patch.object(freebies, "claim", return_value=outcome), \
                     patch.object(workflows, "_note_hit") as hit, \
                     patch.object(workflows, "_log_step"):
                    workflows._step_claim_freebies({}, {})
                self.assertEqual(hit.called, expected)
                if expected:
                    self.assertEqual(hit.call_args.args[0], f"freebies {outcome}")

    def test_notices_hit_only_when_a_notice_was_dismissed(self):
        for outcome, clicks, expected in (
            ("dismissed", 2, True), ("more", 10, True),
            ("none", 0, False), ("unchanged", 0, False),
            ("cancelled", 0, False),
        ):
            with self.subTest(outcome=outcome, clicks=clicks):
                def dismiss(cancelled=None, log=None):
                    workflows.state.notices_clicked_count += clicks
                    return outcome

                with patch.object(workflows.state, "notices_clicked_count", 0, create=True), \
                     patch.object(notices, "dismiss", side_effect=dismiss), \
                     patch.object(workflows, "queue_run") as queue, \
                     patch.object(workflows, "_note_hit") as hit, \
                     patch.object(workflows, "_log_step"):
                    workflows._step_dismiss_notices({}, {})
                self.assertEqual(hit.called, expected)
                if expected:
                    self.assertIn(f"notices {outcome} ({clicks} dismissed)", hit.call_args.args[0])
                self.assertEqual(queue.called, outcome == "more")

    def test_notices_hit_is_recorded_when_a_later_capture_fails(self):
        class _CaptureError(OSError):
            pass
        def dismiss(cancelled=None, log=None):
            workflows.state.notices_clicked_count += 1
            raise _CaptureError("next capture failed")
        with patch.object(workflows.state, "notices_clicked_count", 0, create=True), \
             patch.object(notices, "dismiss", side_effect=dismiss), \
             patch.object(workflows, "_note_hit") as hit, \
             patch.object(workflows, "_log_step"):
            with self.assertRaises(_CaptureError):
                workflows._step_dismiss_notices({}, {})
        hit.assert_called_once()
        self.assertIn("1 dismissed", hit.call_args.args[0])

    def test_notices_failure_without_a_dismissal_records_no_hit(self):
        with patch.object(workflows.state, "notices_clicked_count", 0, create=True), \
             patch.object(notices, "dismiss", side_effect=OSError("capture failed")), \
             patch.object(workflows, "_note_hit") as hit, \
             patch.object(workflows, "_log_step"):
            with self.assertRaises(OSError):
                workflows._step_dismiss_notices({}, {})
        hit.assert_not_called()

    def test_lootbug_hit_only_when_bought_or_banked(self):
        for outcome, expected_return, expected_hit in (
            ("bought", True, True), ("banked", True, True),
            ("no_lootbug", True, False), ("rainbow_paused", True, False),
            ("cancelled", True, False), ("exhausted", False, False),
            ("tap_failed", False, False), ("no_screenshot", False, False),
        ):
            with self.subTest(outcome=outcome):
                with patch.object(lootbug, "buy", return_value=outcome), \
                     patch.object(workflows, "_note_hit") as hit, \
                     patch.object(workflows, "_log_step"):
                    result = workflows._step_buy_lootbug({}, {})
                self.assertEqual(result, expected_return)
                self.assertEqual(hit.called, expected_hit)
                if expected_hit:
                    self.assertEqual(hit.call_args.args[0], f"lootbug {outcome}")


if __name__ == "__main__":
    unittest.main()
