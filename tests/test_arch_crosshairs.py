"""Digsite crosshair detector (features/arch_crosshairs.py) on recorded frames
(tests/data/archaeology/digsite_*.png, agent-job captures of 2026-12-25/26)."""
import os
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from features import arch_crosshairs as ch  # noqa: E402

TESTS = Path(__file__).resolve().parent / "data"
DATA = TESTS / "archaeology"
RED_BGR = (59, 44, 226)        # close to a crosshair's own colour, HSV (178, 205, 226)


def frame(path):
    img = cv2.imread(str(path))
    assert img is not None, path
    return img


def cells(img):
    return [(c.col, c.row) for c in ch.find(img)]


class CrosshairTests(unittest.TestCase):
    def test_every_crosshair_and_nothing_else(self):
        for name, expected in (("digsite_4red", [(0, 1), (4, 2), (5, 2), (3, 3)]),
                               ("digsite_3red", [(5, 0), (5, 1), (3, 2)]),
                               ("digsite_1red_tooltip", [(4, 2)])):
            with self.subTest(name):
                self.assertEqual(cells(frame(DATA / f"{name}.png")), expected)

    def test_counts_stay_well_clear_of_the_limit(self):
        for name in ("digsite_4red", "digsite_3red", "digsite_1red_tooltip"):
            for hit in ch.find(frame(DATA / f"{name}.png")):
                self.assertGreater(hit.px, 1.5 * ch.MIN_PX)

    def test_target_is_the_centre_of_the_cell(self):
        hit = ch.find(frame(DATA / "digsite_1red_tooltip.png"))[0]
        self.assertEqual((hit.x, hit.y), (610, 924))

    def test_other_screens_are_not_the_digsite(self):
        others = [p for p in sorted(DATA.glob("*.png")) if not p.name.startswith("digsite_")]
        others.append(TESTS / "stats_export" / "mine.png")
        self.assertGreater(len(others), 15)
        for path in others:
            with self.subTest(path.name):
                self.assertFalse(ch.on_digsite(frame(path)))
                self.assertEqual(ch.find(frame(path)), [])

    def test_crosshairs_without_the_digsite_marker_give_no_target(self):
        """The same coordinates are the stat and cost buttons on Upgrades."""
        img = frame(DATA / "digsite_4red.png")
        x1, y1, x2, y2 = ch.DIGSITE_ROI
        img[y1:y2, x1:x2] = 0
        self.assertEqual(ch.find(img), [])

    def test_crosshairs_pasted_on_the_upgrades_tab_give_no_target(self):
        img = frame(DATA / "upgrades_top.png")
        img[630:1120, 90:810] = frame(DATA / "digsite_4red.png")[630:1120, 90:810]
        self.assertEqual(ch.find(img), [])

    def test_a_page_dimmed_behind_a_popup_gives_no_target(self):
        """The marker match ignores brightness; the colour test does not."""
        img = (frame(DATA / "digsite_4red.png") * 0.5).astype(np.uint8)
        self.assertTrue(ch.on_digsite(img))
        self.assertEqual(ch.find(img), [])

    def test_a_red_bar_is_not_a_crosshair(self):
        img = frame(DATA / "digsite_3red.png")
        before = cells(img)
        cv2.rectangle(img, (150, 1040), (215, 1056), RED_BGR, -1)     # > MIN_PX, 17 px high
        self.assertGreater(int(ch._red(img[1031 - 45:1031 + 45, 183 - 45:183 + 45]).sum()), ch.MIN_PX)
        self.assertEqual(cells(img), before)

    def test_no_or_grey_frame(self):
        self.assertEqual(ch.find(None), [])
        self.assertEqual(ch.find(cv2.cvtColor(frame(DATA / "digsite_4red.png"), cv2.COLOR_BGR2GRAY)), [])


if __name__ == "__main__":
    unittest.main()


class FakeGame:
    """Frames fed to the session in order, and every tap it sends."""

    def __init__(self, frames, endless=False, tick=0.05):
        self.frames, self.taps, self.t, self.i = frames, [], 1000.0, 0
        self.endless, self.tick = endless, tick

    def now(self):
        self.t += self.tick
        return self.t

    def next_frame(self, after_ts):
        if self.i >= len(self.frames):
            if not self.endless:
                return None, None
            self.i = 0
        img = self.frames[self.i]
        self.i += 1
        return img, self.now()

    def tap(self, x, y, name=None):
        self.taps.append((x, y, name))
        return True

    def run(self, **kw):
        with mock.patch.object(ch, "_open_digsite", lambda *a, **k: self.frames[0]), \
             mock.patch("features.ui_nav.back_to_mine", lambda *a, **k: "mine"):
            return ch.session(lambda: self.frames[0], self.tap, lambda s: None,
                              lambda m: None, next_frame=self.next_frame,
                              now=self.now, **kw)


class SessionTests(unittest.TestCase):
    """The actuator. Navigation and the real frame loop are stubbed out; what
    is tested is which taps go out and when the session stops."""

    def digsite(self):
        return frame(DATA / "digsite_4red.png")

    def test_taps_every_crosshair_once_and_returns_to_the_mine(self):
        game = FakeGame([self.digsite()])
        out = game.run(minutes=5)
        self.assertEqual([(x, y) for x, y, _ in game.taps],
                         [(183, 817), (610, 924), (717, 924), (503, 1031)])
        self.assertEqual(out["taps"], 4)
        self.assertEqual(out["ended"], "no fresh frame")
        self.assertEqual(out["ended_on"], "mine")
        self.assertTrue(all(name == "arch_crosshair" for _x, _y, name in game.taps))

    def test_all_six_columns_are_tapped(self):
        """Owner 2026-12-26 chose all six columns over the safe middle three."""
        img = self.digsite()
        for x in (290, 397, 717):      # paste a crosshair into three more columns
            img[1031 - 45:1031 + 45, x - 45:x + 45] = img[924 - 45:924 + 45, 610 - 45:610 + 45]
        game = FakeGame([img])
        game.run(minutes=5)
        self.assertEqual({x for x, y, _ in game.taps if y == 1031}, {290, 397, 503, 717})

    def test_a_frame_that_does_not_prove_the_digsite_ends_the_session(self):
        """Not "skip this tap": the columns at x 183, 290 and 717 are the stat
        -/+ and the fragment and gem cost buttons of the Upgrades tab, so a
        guard that carried on would spend the owner's fragments."""
        blind = self.digsite()
        x1, y1, x2, y2 = ch.DIGSITE_ROI
        blind[y1:y2, x1:x2] = 0
        game = FakeGame([blind, self.digsite()])
        out = game.run(minutes=5)
        self.assertEqual(game.taps, [])
        self.assertEqual(out["ended"], "the Digsite tab is not showing")
        self.assertEqual(out["ended_on"], "mine")

    def test_no_tap_at_the_cost_columns_without_the_digsite_marker(self):
        """x 183, 290 and 717 by name: `config/screens.py` _ARCH_NO_TAP covers
        exactly these three grid columns, and they are what costs money.
        Moving the grid pitch must not quietly move them out of this test."""
        from config import screens
        costly = (183, 290, 717)
        for x in costly:
            self.assertTrue(screens.in_no_tap("archaeology", x, 924),
                            f"x {x} is no longer over a cost or stat button")
        img = frame(DATA / "upgrades_top.png")
        img[630:1120, 90:810] = self.digsite()[630:1120, 90:810]
        game = FakeGame([img, img])
        out = game.run(minutes=5)
        self.assertEqual([t for t in game.taps if t[0] in costly], [])
        self.assertEqual(game.taps, [])
        self.assertEqual(out["ended"], "the Digsite tab is not showing")

    def test_a_due_prestige_ends_it_at_once(self):
        game = FakeGame([self.digsite()] * 5)
        out = game.run(minutes=5, prestige_due=lambda: True)
        self.assertEqual((game.taps, out["ended"]), ([], "a prestige is due"))

    def test_pause_and_cancel_end_it(self):
        with mock.patch.object(ch.state, "automation_paused", True, create=True):
            self.assertEqual(FakeGame([self.digsite()] * 3).run(minutes=5)["ended"], "paused")
        game = FakeGame([self.digsite()] * 3)
        self.assertEqual(game.run(minutes=5, cancelled=lambda: True)["ended"], "cancelled")
        self.assertEqual(game.taps, [])

    def test_the_deadline_bounds_it_and_minutes_are_capped(self):
        game = FakeGame([self.digsite()], endless=True, tick=1.0)
        out = game.run(minutes=99)
        self.assertEqual(out["minutes"], ch.MAX_MINUTES)
        self.assertEqual(out["ended"], "the time was up")
        # The fake clock jumps a whole second per call and the loop calls it
        # several times per pass, so allow a few ticks past the deadline.
        self.assertGreaterEqual(out["seconds"], ch.MAX_MINUTES * 60)
        self.assertLessEqual(out["seconds"], ch.MAX_MINUTES * 60 + 10)

    def test_a_cell_that_keeps_its_crosshair_is_dropped(self):
        """So a press that changes nothing cannot repeat: that is what earns
        the stuck-guard exclusion."""
        game = FakeGame([self.digsite()] * 40)
        out = game.run(minutes=5)
        per_cell = {}
        for x, y, _ in game.taps:
            per_cell[(x, y)] = per_cell.get((x, y), 0) + 1
        self.assertEqual(set(per_cell.values()), {ch.MAX_CELL_MISSES})
        self.assertEqual(len(out["blacklisted"]), 4)

    def test_navigation_failure_still_ends_on_the_mine(self):
        def boom(*a, **k):
            raise ch.SessionError("the Digsite tab did not open")
        with mock.patch.object(ch, "_open_digsite", boom), \
             mock.patch("features.ui_nav.back_to_mine", lambda *a, **k: "mine"):
            out = ch.session(lambda: None, lambda *a, **k: True, lambda s: None,
                             lambda m: None, minutes=5, now=FakeGame([]).now)
        self.assertEqual(out["ended"], "the Digsite tab did not open")
        self.assertEqual((out["taps"], out["ended_on"]), (0, "mine"))

    def test_the_scope_excludes_the_taps_from_the_click_loop_rule(self):
        from core import stuck_guard
        seen = []
        game = FakeGame([self.digsite()] * 3)
        with mock.patch.object(stuck_guard, "note_tap",
                               lambda *a, **k: seen.append(stuck_guard.current_scope())):
            game.tap = lambda x, y, name=None: (game.taps.append((x, y, name)),
                                                stuck_guard.note_tap(x, y, name))[0]
            game.run(minutes=5)
        self.assertTrue(seen and set(seen) == {"arch_crosshairs"})
        self.assertIn("arch_crosshairs", stuck_guard.EXCLUDED_SCOPES)
        self.assertEqual(stuck_guard.current_scope(), "MainThread")

    def test_a_crosshair_that_comes_back_later_is_not_a_miss(self):
        """A cell clear after its cooldown forgets the tap, so a new crosshair
        there is tapped again instead of counting towards the blacklist."""
        full = self.digsite()
        other = frame(DATA / "digsite_3red.png").copy()
        dirt = other[710 - 45:710 + 45, 183 - 45:183 + 45].copy()   # a cell with nothing on it
        for x, y in ((717, 710), (717, 817), (503, 924)):           # clear its own crosshairs
            other[y - 45:y + 45, x - 45:x + 45] = dirt
        self.assertEqual(ch.find(other), [])
        game = FakeGame([full, other, other, full, other, other, full], tick=0.4)
        out = game.run(minutes=5)
        self.assertEqual(out["missed"], 0)
        self.assertEqual(out["blacklisted"], [])
        self.assertEqual(len([t for t in game.taps if t[:2] == (503, 1031)]), 3)
