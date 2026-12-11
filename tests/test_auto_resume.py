"""features/auto_resume: a pause ends by itself after AUTO_RESUME_PAUSE_MIN."""
import unittest
from unittest.mock import patch

import config.app_state as state
import config.settings as s
from features import auto_resume


class AutoResumeTests(unittest.TestCase):
    def setUp(self):
        self.saved = (state.automation_paused, getattr(state, "automation_paused_since", 0.0))

    def tearDown(self):
        state.automation_paused, state.automation_paused_since = self.saved

    def test_due_after_the_limit_only_while_paused(self):
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            state.automation_paused = True
            auto_resume.note_pause(True, now=1000.0)
            self.assertIsNone(auto_resume.due(now=1000.0 + 14.9 * 60))
            self.assertAlmostEqual(auto_resume.due(now=1000.0 + 15 * 60), 15.0)
            state.automation_paused = False
            auto_resume.note_pause(False)
            self.assertIsNone(auto_resume.due(now=1000.0 + 60 * 60))

    def test_zero_turns_it_off(self):
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 0, create=True):
            state.automation_paused = True
            auto_resume.note_pause(True, now=0.0)
            self.assertIsNone(auto_resume.due(now=10 ** 6))

    def test_an_untracked_pause_starts_the_clock(self):
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            state.automation_paused = True
            state.automation_paused_since = 0.0
            self.assertIsNone(auto_resume.due(now=5000.0))
            self.assertEqual(state.automation_paused_since, 5000.0)
            self.assertIsNotNone(auto_resume.due(now=5000.0 + 15 * 60))

    def test_registry_default_is_live(self):
        from config import registry
        self.assertEqual(s.AUTO_RESUME_PAUSE_MIN, 15)
        self.assertIn("AUTO_RESUME_PAUSE_MIN", registry.LIVE_KEYS)


if __name__ == "__main__":
    unittest.main()
