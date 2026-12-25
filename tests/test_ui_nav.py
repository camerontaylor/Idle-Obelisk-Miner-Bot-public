"""ui_nav: where() names the fixture screens; back_to_mine closes pages,
re-checks after each tap and never taps an unknown screen; targets'
close helper keeps its one-tap behaviour."""
import itertools
import unittest
from pathlib import Path
from unittest.mock import Mock

import cv2

from features import targets, ui_nav

DATA = Path(__file__).resolve().parent / "data"


def frame(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img


class WhereTests(unittest.TestCase):
    def test_fixture_pages(self):
        cases = {
            "mine": ["floors/mine_deepest_floor.png", "catcher/star_0.png", "grainbow/paused_0.png",
                     "event/mine_with_event_button.png", "items/bag.png", "founders/founders_crate_cave.png",
                     "currency_panel/mine_hud.png"],
            "floor_panel": ["floors/floor_panel_world1_floors_1_17.png", "floors/floor_panel_world2_locked.png",
                            "targets/floor_panel_on_29.png"],
            # the HUD panels from the top-right buttons (2026-12-18): their own X closes them
            "currency_panel": ["currency_panel/panel_chests.png", "currency_panel/panel_ores_w1.png",
                               "currency_panel/panel_ores_w2.png", "currency_panel/panel_stars.png"],
            "stat_pages": ["currency_panel/stat_pages.png", "metrics/stats_pages_1.png"],
            "main_menu": ["targets/main_menu.png"],
            "menu_page": ["targets/workshop_page.png", "targets/construct_research.png",
                          "contracts/contracts_w2_lit.png", "freebies/store_freebie_pack.png",
                          "items/chests_page.png", "skill_tree/tree_top.png", "event/event_fight_16_ores.png",
                          "lootbug/bank_counter_on_upgrades_page.png"],
            "unknown": ["lootbug/bank_popup_overlay.png"],
        }
        for page, names in cases.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertEqual(ui_nav.where(frame(name)), page)
        self.assertEqual(ui_nav.where(None), "no screenshot")

    def test_close_points(self):
        _page, point = ui_nav.locate(frame("targets/workshop_page.png"))
        self.assertLess(abs(point[0] - 550) + abs(point[1] - 1512), 30)   # the shared X
        self.assertEqual(ui_nav.locate(frame("floors/floor_panel_world1_floors_1_17.png"))[1],
                         ui_nav.floors.PANEL_CLOSE)
        for name in ("currency_panel/panel_chests.png", "currency_panel/panel_stars.png",
                     "currency_panel/stat_pages.png", "metrics/stats_pages_1.png"):
            with self.subTest(name=name):
                _page, point = ui_nav.locate(frame(name))
                self.assertLess(abs(point[0] - 450) + abs(point[1] - 1362), 20)   # the panel X


def frames(*imgs):
    """A screen() that returns `imgs` in order and then repeats the last one:
    back_to_mine polls for the page change (2026-12-14), so a closed page stays
    as it is on every further read."""
    shots = itertools.chain(imgs, itertools.repeat(imgs[-1]))
    return lambda: next(shots)


class BackToMineTests(unittest.TestCase):
    def run_nav(self, screens, max_steps=4):
        shots = frames(*screens)
        tap, log = Mock(), Mock()
        page = ui_nav.back_to_mine(shots, tap, lambda _s: None, log, max_steps=max_steps)
        return page, tap, log

    def test_closes_a_page_and_verifies(self):
        page, tap, log = self.run_nav([frame("targets/workshop_page.png"), frame("floors/mine_deepest_floor.png")])
        self.assertEqual(page, "mine")
        self.assertEqual(tap.call_count, 1)
        log.assert_not_called()

    def test_page_over_menu_takes_two_taps(self):
        # The main menu must still be up on the frame read after the poll (the
        # next tap is taken from a fresh frame, review 2026-12-14): with the
        # mine already on that frame one close is enough.
        page, tap, _log = self.run_nav([frame("targets/workshop_page.png"), frame("targets/main_menu.png"),
                                        frame("targets/main_menu.png"),
                                        frame("floors/mine_deepest_floor.png")])
        self.assertEqual((page, tap.call_count), ("mine", 2))

    def test_one_close_when_the_poll_already_landed_on_the_mine(self):
        page, tap, _log = self.run_nav([frame("targets/workshop_page.png"), frame("targets/main_menu.png"),
                                        frame("floors/mine_deepest_floor.png")])
        self.assertEqual((page, tap.call_count), ("mine", 1))

    def test_an_unknown_transition_frame_does_not_end_the_poll(self):
        # A popup/transition frame ("unknown") between the page and the main
        # menu used to end the poll early and stop the navigation (review).
        page, tap, _log = self.run_nav([frame("targets/workshop_page.png"),
                                        frame("lootbug/bank_popup_overlay.png"),
                                        frame("targets/main_menu.png"),
                                        frame("floors/mine_deepest_floor.png")])
        self.assertEqual((page, tap.call_count), ("mine", 1))

    def test_no_tap_from_a_stale_frame_when_the_capture_after_the_poll_fails(self):
        # The poll saw the main menu, then the capture for the next tap failed:
        # the old code tapped the X from that stale frame (review).
        page, tap, log = self.run_nav([frame("targets/workshop_page.png"), frame("targets/main_menu.png"),
                                       None, frame("floors/mine_deepest_floor.png")])
        self.assertEqual((page, tap.call_count), ("no screenshot", 1))
        self.assertIn("not tapping blindly", log.call_args.args[0])

    def test_unknown_screen_is_never_tapped(self):
        page, tap, log = self.run_nav([frame("lootbug/bank_popup_overlay.png")])
        self.assertEqual(page, "unknown")
        tap.assert_not_called()
        self.assertIn("not tapping blindly", log.call_args.args[0])

    def test_stops_after_max_steps(self):
        page, tap, log = self.run_nav([frame("targets/workshop_page.png")] * 5, max_steps=2)
        self.assertEqual((page, tap.call_count), ("menu_page", 2))
        self.assertIn("out of steps", log.call_args.args[0])

    def test_single_step_out_of_steps_is_not_logged(self):
        page, tap, log = self.run_nav([frame("targets/workshop_page.png"), frame("targets/main_menu.png")],
                                      max_steps=1)
        self.assertEqual((page, tap.call_count), ("main_menu", 1))
        log.assert_not_called()

    def test_on_the_mine_nothing_happens(self):
        page, tap, _log = self.run_nav([frame("floors/mine_deepest_floor.png")])
        self.assertEqual(page, "mine")
        tap.assert_not_called()

    def test_closes_the_currency_panel_with_its_own_x(self):
        page, tap, log = self.run_nav([frame("currency_panel/panel_chests.png"),
                                       frame("currency_panel/mine_hud.png")])
        self.assertEqual((page, tap.call_count), ("mine", 1))
        self.assertLess(abs(tap.call_args.args[0] - 450) + abs(tap.call_args.args[1] - 1362), 20)
        log.assert_not_called()

    def test_closes_the_stat_pages_panel_with_its_own_x(self):
        page, tap, log = self.run_nav([frame("currency_panel/stat_pages.png"),
                                       frame("currency_panel/mine_hud.png")])
        self.assertEqual((page, tap.call_count), ("mine", 1))
        log.assert_not_called()


class TargetsCloseTests(unittest.TestCase):
    def test_close_page_taps_the_x_once_and_nothing_on_the_mine_or_a_popup(self):
        for first, taps in (("targets/workshop_page.png", 1), ("targets/main_menu.png", 1),
                            ("floors/mine_deepest_floor.png", 0), ("lootbug/bank_popup_overlay.png", 0)):
            with self.subTest(first=first):
                shots = frames(frame(first), frame("targets/main_menu.png"))
                tap, sleep = Mock(), Mock()
                targets._close_page(shots, tap, sleep)
                self.assertEqual(tap.call_count, taps)
                if taps:
                    # back_to_mine polls for the page change in 0.15 s steps
                    # instead of one 0.8 s sleep (2026-12-14).
                    sleep.assert_called_with(0.15)


if __name__ == "__main__":
    unittest.main()


class CloseAndConfirmTests(unittest.TestCase):
    """close_and_confirm: the shared close that reports instead of assuming.

    2026-12-24/25: three places believed a close without confirming it - the
    currency panel's close (PR #160), event_collect's close (PR #167) and the
    sign read (PR #168). Every one of them already polled; what was missing was
    a shared decision about what to do when the predicate never comes true.
    """

    @staticmethod
    def _noop_sleep(_s):
        return None

    def _close(self, screen, tap, **kw):
        kw.setdefault("timeout_s", 0.3)
        return ui_nav.close_and_confirm(screen, tap, self._noop_sleep, (10, 20),
                                        lambda f: f == "mine", kw.pop("timeout_s"), **kw)

    def test_a_close_that_takes_is_confirmed_with_one_tap(self):
        taps = []
        ok, img, count = self._close(lambda: "mine", lambda x, y: taps.append((x, y)),
                                     timeout_s=1.0)
        self.assertTrue(ok)
        self.assertEqual(taps, [(10, 20)])
        self.assertEqual(count, 1)
        self.assertEqual(img, "mine")

    def test_a_retry_taps_the_point_a_fresh_frame_shows_not_the_stale_one(self):
        """CodeRabbit on PR #170: a retry that reuses the saved point can land
        on whatever is showing. The point must come from a frame taken now."""
        state = {"taps": 0}
        taps = []

        def tap(x, y):
            state["taps"] += 1
            taps.append((x, y))

        def screen():
            return "mine" if state["taps"] >= 2 else "panel"

        ok, _img, count = self._close(screen, tap,
                                      relocate=lambda f: (99, 98) if f == "panel" else None)
        self.assertTrue(ok)
        self.assertEqual(count, 2)
        self.assertEqual(taps, [(10, 20), (99, 98)])    # the second from the fresh frame

    def test_without_a_relocate_there_is_no_second_tap(self):
        """No way to tell a still-open panel from a mine with a button under
        the point, so one tap only."""
        taps = []
        ok, _img, count = self._close(lambda: "panel", lambda x, y: taps.append((x, y)))
        self.assertFalse(ok)
        self.assertEqual(count, 1)
        self.assertEqual(taps, [(10, 20)])

    def test_a_target_that_has_gone_is_not_tapped_again(self):
        taps = []
        logged = []
        ok, _img, count = self._close(lambda: "something_else",
                                      lambda x, y: taps.append((x, y)),
                                      relocate=lambda _f: None, log=logged.append)
        self.assertFalse(ok)
        self.assertEqual(count, 1)
        self.assertTrue([m for m in logged if "close target is gone" in m], logged)

    def test_a_failed_capture_before_the_retry_never_taps_again(self):
        """back_to_mine's rule: a failed capture is not a page."""
        frames = iter(["panel", None, None, None, None, None, None, None])
        taps = []
        logged = []
        ok, _img, count = self._close(lambda: next(frames, None),
                                      lambda x, y: taps.append((x, y)),
                                      relocate=lambda _f: (99, 98), log=logged.append)
        self.assertFalse(ok)
        self.assertEqual(count, 1)
        self.assertTrue([m for m in logged if "no frame before the retry" in m], logged)

    def test_a_close_that_never_takes_is_reported_not_assumed(self):
        logged = []
        ok, img, count = self._close(lambda: "panel", lambda _x, _y: None,
                                     relocate=lambda _f: (10, 20), log=logged.append)
        self.assertFalse(ok)                      # the caller must handle it
        self.assertEqual(count, 2)                # one try plus one confirmed retry
        self.assertEqual(img, "panel")            # and it can still say where it ended
        self.assertTrue([m for m in logged if "did not close after 2 tap(s)" in m], logged)

    def test_a_dropped_frame_is_never_read_as_a_closed_screen(self):
        ok, _img, count = self._close(lambda: None, lambda _x, _y: None,
                                      relocate=lambda _f: (10, 20))
        self.assertFalse(ok)
        self.assertEqual(count, 1)                # the failed capture stopped the retry

    def test_a_zero_timeout_still_judges_the_frame_it_has(self):
        """CodeRabbit on PR #170: the fallback frame was captured and then
        ignored, reporting failure with the confirmation in hand."""
        ok, img, count = self._close(lambda: "mine", lambda _x, _y: None,
                                     timeout_s=0.0, retries=0)
        self.assertTrue(ok)
        self.assertEqual(img, "mine")
        self.assertEqual(count, 1)

    def test_a_zero_timeout_that_is_still_open_reports_where_it_ended(self):
        ok, img, _count = self._close(lambda: "panel", lambda _x, _y: None,
                                      timeout_s=0.0, retries=0)
        self.assertFalse(ok)
        self.assertEqual(img, "panel")

    def test_retries_zero_taps_once_and_still_reports(self):
        ok, _img, count = self._close(lambda: "panel", lambda _x, _y: None,
                                      relocate=lambda _f: (10, 20), retries=0)
        self.assertFalse(ok)
        self.assertEqual(count, 1)

    def test_a_cancelled_close_stops_without_tapping(self):
        taps = []
        ok, _img, count = self._close(lambda: "panel", lambda x, y: taps.append((x, y)),
                                      timeout_s=1.0, cancelled=lambda: True)
        self.assertFalse(ok)
        self.assertEqual(taps, [])
        self.assertEqual(count, 0)
