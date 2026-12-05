"""bomb_chain step (owner 2026-12-05): one screenshot locates every bomb slot
and the Fire All button, the selection is verified before each Fire All, and
the chain gives way to a queued urgent trigger between bombs."""
import unittest
from unittest.mock import patch

import test_workflow_safety as safety

POS = {"Battery_bomb_tpl": (320, 1131), "gem_bomb_tpl": (139, 1131), "cherry_bomb_tpl": (231, 1140),
       "D20_bomb_tpl": (411, 1131), "fire_all_bomb_tpl": (658, 1413), "fireall_mode_tpl": (658, 1328)}


class BombChainTests(unittest.TestCase):
    def setUp(self):
        safety.WorkflowSafetyTests.setUp(self)
        self.w.state.workflows_waiting_urgent = frozenset()
        self.missing = set()
        self.events = []
        self.shots = 0

        def find(img, path, roi=None, threshold=0.8):
            key = path.rsplit("/", 1)[-1][:-4]
            if key in self.missing or key not in POS:
                return {"found": False, "score": 0.3}
            x, y = POS[key]
            return {"found": True, "score": 1.0, "cx": x, "cy": y}

        def screen(force=False):
            self.shots += 1
            return object()

        def tap(x, y, jitter=0, **kw):
            self.events.append(("tap", x, y))
            return True

        def fire(name, x, y, count, interval, jitter, hold_ms):
            self.events.append(("fire", count, interval))
            return True

        def verify(name, x, y, jitter, wf):
            self.events.append(("verify", name))
            return self.verify_ok

        self.verify_ok = True
        self.sleeps = []
        for target, fn in (("find_template", find), ("_wf_screen", screen), ("tap", tap),
                           ("_tap_sequence", fire), ("_verify_bomb_selected", verify),
                           ("_interruptible_sleep", self.sleeps.append)):
            p = patch.object(self.w, target, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.w.state.workflows_waiting_urgent = frozenset()

    def run_chain(self, bombs="battery,gem,cherry,battery,d20", wf=None, **extra):
        return self.w._step_bomb_chain({"type": "bomb_chain", "bombs": bombs, **extra}, wf or {})

    def test_one_screenshot_verified_selection_then_fire_all(self):
        self.assertTrue(self.run_chain())
        self.assertEqual(self.shots, 1)
        taps = [e for e in self.events if e[0] == "tap"]
        self.assertEqual([t[1:] for t in taps], [(320, 1131), (139, 1131), (231, 1140), (320, 1131), (411, 1131)])
        # Each bomb: select, verify, then arm + fire (two taps 0.5 s apart).
        for i in range(5):
            self.assertEqual(self.events[3 * i][0], "tap")
            self.assertEqual(self.events[3 * i + 1][0], "verify")
            self.assertEqual(self.events[3 * i + 2], ("fire", 2, 0.5))
        self.assertEqual(self.sleeps, [0.1] * 5)

    def test_not_in_fire_all_mode_fails_without_taps(self):
        self.missing = {"fireall_mode_tpl"}
        self.assertFalse(self.run_chain())
        self.assertEqual(self.events, [])

    def test_missing_bomb_fails_before_any_tap(self):
        self.missing = {"D20_bomb_tpl"}
        self.assertFalse(self.run_chain())
        self.assertEqual(self.events, [])

    def test_unverified_selection_never_fires(self):
        self.verify_ok = False
        self.assertFalse(self.run_chain())
        self.assertNotIn("fire", [e[0] for e in self.events])

    def test_bad_bomb_name_fails(self):
        self.assertFalse(self.run_chain("battery,plenty"))
        self.assertEqual(self.shots, 0)

    def test_yields_between_bombs(self):
        def fire(name, x, y, count, interval, jitter, hold_ms):
            self.events.append(("fire",))
            self.w.state.workflows_waiting_urgent = frozenset({"grainbow_fire"})
            return True
        self.w._tap_sequence.side_effect = fire
        self.w._run_yield[0] = None
        try:
            self.assertTrue(self.run_chain(wf={"yield_urgent": True}))
            self.assertEqual([e[0] for e in self.events].count("fire"), 1)
            self.assertEqual(self.w._run_yield[0], ("grainbow_fire",))
        finally:
            self.w._run_yield[0] = None

    def test_timings_are_step_fields(self):
        self.assertTrue(self.run_chain("battery", arm_interval_s=0.3, after_fire_s=0))
        self.assertEqual(self.events[-1], ("fire", 2, 0.3))
        self.assertEqual(self.sleeps, [0.0])


if __name__ == "__main__":
    unittest.main()
