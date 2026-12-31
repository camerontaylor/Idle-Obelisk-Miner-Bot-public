"""workflows._log_buff_no_park: a running star buff without a star claim says why (owner 2026-12-15)."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from features import workflows  # noqa: E402


class _B:
    def __init__(self, value):
        self.value = value


class BuffNoParkLogTest(unittest.TestCase):
    def _run(self, buff, activity, now, floors_ns=None):
        floors = floors_ns or SimpleNamespace(star_buff_active=lambda *a: buff,
                                             S=SimpleNamespace(_sign_floors=(), _sign_floors_ts=0.0))
        claim = SimpleNamespace(activity=activity)
        logs = []
        workflows._log_buff_no_park.ts = 0.0
        with patch.object(workflows, "_log_step", lambda m, wf=None: logs.append(m)), \
                patch.object(workflows.floor_buffs, "star_buff_active", lambda *a: buff), \
                patch.object(workflows, "_star_signs_due", lambda d, n: True), \
                patch.object(workflows, "_star_following_now", lambda f: True):
            workflows._log_buff_no_park(claim, {"max_floor": _B(30)}, floors, None, now, {})
            workflows._log_buff_no_park(claim, {"max_floor": _B(30)}, floors, None, now + 10, {})
        return logs

    def test_logs_once_a_minute_when_a_buff_has_no_star_claim(self):
        logs = self._run(True, "climb", 1000.0)
        self.assertEqual(len(logs), 1)
        self.assertIn("known star floors []", logs[0])
        self.assertIn("deepest floor 30", logs[0])

    def test_silent_without_a_buff_or_with_a_star_claim(self):
        self.assertEqual(self._run(False, "climb", 1000.0), [])
        self.assertEqual(self._run(True, "star_park", 1000.0), [])


if __name__ == "__main__":
    unittest.main()
