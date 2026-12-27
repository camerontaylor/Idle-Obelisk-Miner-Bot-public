"""Digsite crosshair detector (features/arch_crosshairs.py) on recorded frames
(tests/data/archaeology/digsite_*.png, agent-job captures of 2026-12-25/26)."""
import os
import time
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
        for x1, y1, x2, y2 in ch.MARKER_ROIS:
            img[y1:y2, x1:x2] = 0
        self.assertFalse(ch.on_digsite(img))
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


class FakeGame:
    """Frames fed to the session in order, and every tap it sends."""

    # Like the real thing: a clock read costs nothing, a tap is ~30 ms (the
    # input gap) and frames arrive 0.43 s apart from the shared loop.
    def __init__(self, frames, endless=False, tick=0.005, gap=0.45):
        self.frames, self.taps, self.t, self.i = frames, [], 1000.0, 0
        self.endless, self.tick, self.gap = endless, tick, gap

    def now(self):
        self.t += self.tick
        return self.t

    def next_frame(self, after_ts, timeout=None):
        if self.i >= len(self.frames):
            if not self.endless:
                return None, None
            self.i = 0
        img = self.frames[self.i]
        self.i += 1
        self.t += self.gap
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

    def test_an_unproven_frame_never_authorises_a_tap(self):
        """The columns at x 183, 290 and 717 are the stat -/+ and the fragment
        and gem cost buttons of the Upgrades tab, so a tap taken on a frame
        that does not prove the tab would spend the owner's fragments.

        Note what this does and does not say. No tap may be taken ON an
        unproven frame - that is the safety property, and it is per tap.
        Carrying on to look at the NEXT frame is not a weakening of it: that
        frame proves itself or authorises nothing either. Conflating the two
        is what killed nine of fifteen runs on 2026-12-27."""
        blind = self.digsite()
        for x1, y1, x2, y2 in ch.MARKER_ROIS:
            blind[y1:y2, x1:x2] = 0
        game = FakeGame([blind], endless=True, tick=0.005, gap=0.05)
        out = game.run(minutes=5)
        self.assertEqual(game.taps, [])                  # not one, over 12 frames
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
        # Endless: the grid is there to be tapped on every one of the frames
        # it takes to reach MAX_UNPROVEN_FRAMES, and none of them may.
        game = FakeGame([img], endless=True, tick=0.005, gap=0.05)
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
        game = FakeGame([self.digsite()], endless=True, tick=1.0, gap=0.0)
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
        # One initial tap plus MAX_CELL_MISSES - 1 retries per cell. The
        # detection that trips the blacklist sends no tap, so it must not
        # count as a retry (CodeRabbit #241): that would read 12 here.
        self.assertEqual(out["retapped"], 4 * (ch.MAX_CELL_MISSES - 1))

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
        game = FakeGame([full, other, other, full, other, other, full])
        out = game.run(minutes=5)
        self.assertEqual(out["retapped"], 0)
        self.assertEqual(out["blacklisted"], [])
        self.assertEqual(len([t for t in game.taps if t[:2] == (503, 1031)]), 3)


    def test_a_frame_that_arrives_during_a_pause_authorises_nothing(self):
        """The stop conditions are checked again after the frame wait."""
        game = FakeGame([self.digsite()] * 3)
        real = game.next_frame

        def pause_then_frame(after_ts, timeout=None):
            img, ts = real(after_ts, timeout)
            state_patch.__enter__()          # the owner pauses while we waited
            return img, ts
        state_patch = mock.patch.object(ch.state, "automation_paused", True, create=True)
        game.next_frame = pause_then_frame
        try:
            out = game.run(minutes=5)
        finally:
            state_patch.__exit__(None, None, None)
        self.assertEqual((game.taps, out["ended"]), ([], "paused"))

    def test_a_stale_frame_stops_authorising_further_taps(self):
        """One marker check may not cover taps made much later: the batch
        stops once the frame is older than TAP_WINDOW_S."""
        game = FakeGame([self.digsite()], tick=ch.TAP_WINDOW_S / 2.5, gap=0.0)
        out = game.run(minutes=5)
        self.assertEqual(len(game.taps), 1)      # four crosshairs are on the frame
        self.assertEqual(out["taps"], 1)

    def test_a_failed_tap_ends_the_session(self):
        game = FakeGame([self.digsite()] * 3)
        game.tap = lambda x, y, name=None: False
        out = game.run(minutes=5)
        self.assertEqual((out["ended"], out["taps"]), ("the tap failed", 0))
        self.assertEqual(out["ended_on"], "mine")

    def test_the_wait_for_a_frame_never_runs_past_the_deadline(self):
        seen = []
        game = FakeGame([self.digsite()], endless=True, tick=1.0, gap=0.0)
        real = game.next_frame

        def record(after_ts, timeout=None):
            seen.append(timeout)
            return real(after_ts, timeout)
        game.next_frame = record
        game.run(minutes=0.5)
        self.assertTrue(seen)
        self.assertLessEqual(max(seen), ch.FRAME_WAIT_S)
        self.assertEqual(seen[-1], min(seen))     # the last wait is the shortest


class WorkflowWiringTests(unittest.TestCase):
    def test_the_workflow_is_restored_into_an_existing_saved_collection(self):
        """Without this the live bot, which has a saved user_workflows.json,
        would never see the workflow at all (CodeRabbit, PR #193)."""
        import json
        import tempfile
        import config.config_workflows as cw
        self.assertIn("arch_crosshairs", cw.RESTORED_WORKFLOWS)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "config").mkdir()
            saved = {slug: wf for slug, wf in cw._DEFAULT_WORKFLOWS.items()
                     if slug != "arch_crosshairs"}
            (root / "config" / "user_workflows.json").write_text(json.dumps(saved))
            with mock.patch.object(cw, "BASE_DIR", root):
                with self.assertWarnsRegex(RuntimeWarning, "arch_crosshairs"):
                    loaded = cw.load_workflow_definitions()
        self.assertIn("arch_crosshairs", loaded)
        self.assertEqual(loaded["arch_crosshairs"]["triggers"], [])
        self.assertFalse(loaded["arch_crosshairs"]["enabled_default"])

    def test_the_step_is_registered(self):
        from features import workflows
        self.assertIn("arch_crosshairs", workflows._STEP_EXECUTORS)

    def test_the_editor_mirrors_the_whole_restore_list(self):
        """Catches a slug added to one list only: the editor would offer to
        restore what the backend will not, or hide what it would.

        It does NOT catch a slug missing from both, which is the defect found
        on 2026-12-26 (`agent_jobs` and `star_levels`, fixed in PR #199). A set
        comparison cannot see an absence shared by both sides, and
        tests/test_dashboard_editors.cjs - which has asserted the same equality
        all along - passed throughout. There is no test available for the
        shared absence: 35 workflows ship and 5 are restored, the other 30
        deliberately not (an owner who deletes `auto_prestige` means it), so
        the criterion lives in the comment on the tuple instead of a list of
        exceptions. This duplicate on the Python side only exists because that
        is where the tuple is edited."""
        import re
        import config.config_workflows as cw
        js = (Path(__file__).resolve().parent.parent / "web" / "static" / "js"
              / "dashboard-workflow-editor-core.js").read_text()
        body = re.search(r"WFE_RESTORED_WORKFLOWS\s*=\s*new Set\(\[(.*?)\]\)", js, re.S)
        self.assertIsNotNone(body, "the editor's restore list moved or was renamed")
        self.assertEqual(set(re.findall(r"'([^']+)'", body.group(1))),
                         set(cw.RESTORED_WORKFLOWS))


if __name__ == "__main__":
    unittest.main()


class GoldCrosshairTests(unittest.TestCase):
    """Gold crosshairs, from the 15 min read-only recording of 2026-12-27
    (temp/digsite_record, not committed; four frames of it are the fixtures).
    The owner called the sightings out live, which is what made the frames
    labelled data rather than a colour histogram."""

    def test_finds_the_gold_crosshair(self):
        for name, cell in (("digsite_gold_lightning", (1, 3)),
                           ("digsite_gold", (3, 0))):
            with self.subTest(name):
                hits = ch.find_gold(frame(DATA / f"{name}.png"))
                self.assertEqual([(h.col, h.row) for h in hits], [cell])
                self.assertEqual(hits[0].kind, "gold")
                # comfortably over the limit, not scraping it
                self.assertGreater(hits[0].px, 2 * ch.GOLD_MIN_PX)

    def test_the_lightning_badge_does_not_cost_pixels(self):
        """A gold crosshair with the mod badge overlapping it reads as high as
        one without. The badge is part of the crosshair: when the crosshair
        went, the cell dropped to exactly 0 gold px in the same frame."""
        with_badge = ch.find_gold(frame(DATA / "digsite_gold_lightning.png"))[0]
        plain = ch.find_gold(frame(DATA / "digsite_gold.png"))[0]
        self.assertGreater(with_badge.px, plain.px)

    def test_red_and_gold_do_not_poach_each_other(self):
        img = frame(DATA / "digsite_gold_and_red.png")
        self.assertEqual([(h.col, h.row) for h in ch.find(img)], [(0, 3)])
        self.assertEqual([(h.col, h.row) for h in ch.find_gold(img)], [(2, 2)])
        both = ch.find_all(img)
        self.assertEqual([(h.col, h.row, h.kind) for h in both],
                         [(2, 2, "gold"), (0, 3, "red")])

    def test_find_all_returns_at_most_one_hit_per_cell(self):
        img = frame(DATA / "digsite_gold_and_red.png")
        at = [(h.col, h.row) for h in ch.find_all(img)]
        self.assertEqual(len(at), len(set(at)))

    def test_the_stats_screen_chrome_is_refused(self):
        """THE regression test. On 2026-12-27 the owner opened the stats screen
        mid-recording: its brown-gold panels and "+" buttons cover all 24 grid
        cells, and on the Upgrades tab those coordinates are the stat -/+ and
        the FRAGMENT AND GEM COST buttons. A tap there spends fragments and
        cannot be undone."""
        img = frame(DATA / "arch_stats_gold_chrome.png")
        self.assertFalse(ch.on_digsite(img))
        self.assertEqual(ch.find_gold(img), [])
        self.assertEqual(ch.find(img), [])
        self.assertEqual(ch.find_all(img), [])

    def test_the_chrome_defeats_a_looser_colour_window(self):
        """Why the tab check is not redundant with the colour limits.

        The final GOLD_* window refuses this frame on colour too (82 px in the
        worst cell). But the WIDER window these limits were chosen from - the
        one used while exploring the recording, hue 8-38 with sat >= 100 and
        val >= 140, itself well inside what a reasonable person might pick -
        fills every one of the 24 cells past GOLD_MIN_PX. The colour test's
        safety here is a property of where the limits landed, not of the
        method; the tab check is what does not depend on that luck."""
        img = frame(DATA / "arch_stats_gold_chrome.png")
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        loose = ((hsv[:, :, 0] >= 8) & (hsv[:, :, 0] <= 38)
                 & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 140))
        over = sum(1 for x in ch.COLUMNS for y in ch.ROWS
                   if loose[y - ch.CELL_HALF:y + ch.CELL_HALF,
                            x - ch.CELL_HALF:x + ch.CELL_HALF].sum() >= ch.GOLD_MIN_PX)
        self.assertEqual(over, 24)
        self.assertEqual(ch.find_all(img), [])     # refused anyway, by the tab check

    def test_no_gold_on_the_red_only_frames(self):
        for name in ("digsite_4red", "digsite_3red", "digsite_1red_tooltip"):
            with self.subTest(name):
                self.assertEqual(ch.find_gold(frame(DATA / f"{name}.png")), [])

    def test_gold_window_is_wider_than_the_measured_population(self):
        """hue 14-22, sat 154-195, val 182-230 measured over 18 crosshairs."""
        self.assertLess(ch.GOLD_HUE_LOW, 14)
        self.assertGreater(ch.GOLD_HUE_HIGH, 22)
        self.assertLess(ch.GOLD_SAT_MIN, 154)
        self.assertLess(ch.GOLD_VAL_MIN, 182)

    def test_off_frame_inputs(self):
        self.assertEqual(ch.find_gold(None), [])
        self.assertEqual(ch.find_all(None), [])
        grey = cv2.cvtColor(frame(DATA / "digsite_gold.png"), cv2.COLOR_BGR2GRAY)
        self.assertEqual(ch.find_gold(grey), [])


class SliceAndResumeTests(unittest.TestCase):
    """The crosshair MODE runs in slices (owner 2026-12-27).

    The workflow engine takes the action lock at a run's first tap and holds
    it for the whole run, so a ten minute session blocks every other workflow
    for ten minutes. The mode therefore gives the lock back and resumes, the
    way `transmute_hold` steps aside - with the deadline as the only bound.
    """

    def digsite(self):
        return frame(DATA / "digsite_4red.png")

    def test_a_waiting_workflow_ends_the_slice(self):
        game = FakeGame([self.digsite()] * 6)
        out = game.run(minutes=5, yield_when=lambda: True)
        self.assertEqual(out["ended"], "a workflow is waiting")
        self.assertEqual(game.taps, [])          # yields before tapping
        self.assertTrue(out["resumable"])
        self.assertEqual(out["ended_on"], "mine")   # hands the screen back

    def test_a_real_stop_beats_a_waiting_workflow(self):
        """Both true at once must not leave the mode alive. `why_stop` checks
        the yield last for exactly this."""
        with mock.patch.object(ch.state, "automation_paused", True, create=True):
            out = FakeGame([self.digsite()] * 3).run(minutes=5, yield_when=lambda: True)
        self.assertEqual(out["ended"], "paused")
        self.assertFalse(out["resumable"])
        game = FakeGame([self.digsite()] * 3)
        out = game.run(minutes=5, cancelled=lambda: True, yield_when=lambda: True)
        self.assertEqual(out["ended"], "cancelled")
        self.assertFalse(out["resumable"])
        out = FakeGame([self.digsite()] * 3).run(
            minutes=5, prestige_due=lambda: True, yield_when=lambda: True)
        self.assertEqual(out["ended"], "a prestige is due")
        self.assertFalse(out["resumable"])

    def blind(self):
        """A Digsite frame with the tab markers blacked out: it cannot prove
        the tab, so no tap may be authorised by it."""
        img = self.digsite().copy()
        for x1, y1, x2, y2 in ch.MARKER_ROIS:
            img[y1:y2, x1:x2] = 0
        return img

    def test_one_unproven_frame_is_skipped_not_fatal(self):
        """The conflation fixed on 2026-12-27: "this frame does not prove the
        tab" authorises *not tapping on this frame*, nothing more. Nine of the
        owner's fifteen runs died on their first frame because it ended the
        slice instead."""
        game = FakeGame([self.blind(), self.digsite()])
        out = game.run(minutes=5)
        self.assertEqual(out["unproven"], 1)
        self.assertEqual(len(game.taps), 4)        # carried on and did the work
        self.assertEqual(out["ended"], "no fresh frame")   # ran out of frames

    def test_a_run_of_unproven_frames_hands_the_lock_back(self):
        """The page really is gone (another workflow closed it). Stopping is
        bounded by MAX_UNPROVEN_FRAMES, and it is still resumable."""
        game = FakeGame([self.blind()], endless=True, tick=0.005, gap=0.1)
        out = game.run(minutes=5)
        self.assertEqual(out["ended"], "the Digsite tab is not showing")
        self.assertEqual(out["unproven"], ch.MAX_UNPROVEN_FRAMES)
        self.assertEqual(game.taps, [])
        self.assertTrue(out["resumable"])
        self.assertEqual(out["ended_on"], "mine")

    def test_the_run_of_unproven_frames_has_to_be_consecutive(self):
        """A proven frame resets it, so an intermittent page does not add up
        to a stop over a long window."""
        frames = []
        for _ in range(4):
            frames += [self.blind()] * (ch.MAX_UNPROVEN_FRAMES - 1) + [self.digsite()]
        game = FakeGame(frames, tick=0.005, gap=0.05)
        out = game.run(minutes=5)
        self.assertEqual(out["ended"], "no fresh frame")   # never hit the limit
        self.assertEqual(out["unproven"], 4 * (ch.MAX_UNPROVEN_FRAMES - 1))

    def test_the_first_frame_must_be_captured_after_the_tab_opened(self):
        """`frames.wait_after` honours max_age (1.5 s), so asking from 0.0 can
        hand back a frame captured before the navigation finished.

        The clock has to move DURING the navigation, or `last_ts = now()`
        reads the same either side of it and the assertion cannot tell the
        fix from the bug (CodeRabbit #241). The stub burns 2 s, longer than
        FRAME_MAX_AGE_S, which is the window a stale frame comes from.
        """
        asked, arrived = [], []

        class Records(FakeGame):
            def next_frame(self, after_ts, timeout=None):
                asked.append(after_ts)
                return super().next_frame(after_ts, timeout)

            def open_digsite(self, *a, **k):
                self.t += 2.0
                arrived.append(self.t)
                return self.frames[0]

            def run(self, **kw):
                with mock.patch.object(ch, "_open_digsite", self.open_digsite), \
                     mock.patch("features.ui_nav.back_to_mine",
                                lambda *a, **k: "mine"):
                    return ch.session(lambda: self.frames[0], self.tap,
                                      lambda s: None, lambda m: None,
                                      next_frame=self.next_frame,
                                      now=self.now, **kw)

        game = Records([self.digsite()])
        game.run(minutes=5)
        self.assertTrue(arrived, "the navigation stub never ran")
        self.assertTrue(asked, "no frame was ever requested")
        self.assertGreaterEqual(asked[0], arrived[0], (asked, arrived))

    def test_the_time_being_up_is_not_resumable(self):
        game = FakeGame([self.digsite()], endless=True, tick=1.0, gap=0.0)
        out = game.run(minutes=99)
        self.assertEqual(out["ended"], "the time was up")
        self.assertFalse(out["resumable"])

    def test_a_failed_tap_is_not_resumable(self):
        """Broken input: re-queueing would retry it forever inside the window."""
        game = FakeGame([self.digsite()] * 4)
        game.tap = lambda x, y, name=None: False
        out = game.run(minutes=5)
        self.assertEqual(out["ended"], "the tap failed")
        self.assertFalse(out["resumable"])

    def test_resumable_reasons_are_exactly_the_documented_set(self):
        self.assertEqual(set(ch.RESUMABLE),
                         {"a workflow is waiting", "the Digsite tab is not showing",
                          "no fresh frame"})
        for fatal in ("paused", "cancelled", "a prestige is due",
                      "the time was up", "the tap failed"):
            self.assertNotIn(fatal, ch.RESUMABLE)


class ModeDeadlineTests(unittest.TestCase):
    """The mode's deadline is the ONLY bound the owner kept (2026-12-27), so
    the slice machinery must not be able to extend it. Four ways it could:
    a continuation that arrives after the deadline, a continuation queued
    with no time left, a pause that leaves the queue entry behind, and a
    pause during a frame wait that reports the slice as resumable.
    """

    def setUp(self):
        from features import workflows
        self.wfm = workflows
        self.queued = []
        self.sources = []
        self.logs = []
        workflows.state.arch_crosshairs_until_ts = None
        self.addCleanup(setattr, workflows.state, "arch_crosshairs_until_ts", None)
        workflows._triggers.pop("arch_crosshairs", None)
        self.addCleanup(lambda: workflows._triggers.pop("arch_crosshairs", None))

    def entry(self, state="running", manual=False):
        """The trigger entry a slice left for its continuation (or a click)."""
        w = self.wfm
        source = w.MANUAL_SOURCE if manual else w.XHAIR_RESUME_SOURCE
        with w._manual_lock:
            e = w._triggers["arch_crosshairs"] = w._new_trigger(source, "normal", None, time.time(), manual=manual)
            e["state"] = state
        return e

    def step(self, out, paused=False, **kw):
        """Run `_step_arch_crosshairs` with a canned session result."""
        w = self.wfm
        with mock.patch.object(w, "_game_io", lambda: (None, None, None)), \
             mock.patch.object(w, "_log_step", lambda m, wf: self.logs.append(m)), \
             mock.patch.object(w, "_note_hit", lambda m: None), \
             mock.patch.object(w, "queue_run",
                               lambda slug, **k: (self.queued.append(slug), self.sources.append(k["source"]))), \
             mock.patch.object(w.state, "automation_paused", paused, create=True), \
             mock.patch.object(ch, "session", lambda *a, **k: out):
            return w._step_arch_crosshairs(dict(kw), {"slug": "arch_crosshairs"})

    @staticmethod
    def out(**kw):
        base = {"taps": 1, "seconds": 3.0, "frames": 5, "retapped": 0,
                "ended": "a workflow is waiting", "ended_on": "mine",
                "resumable": True}
        base.update(kw)
        return base

    def test_a_new_run_opens_the_window(self):
        self.assertTrue(self.step(self.out(), minutes=10))
        left = self.wfm.state.arch_crosshairs_until_ts - time.time()
        self.assertTrue(590 < left <= 600, left)
        self.assertEqual(self.queued, ["arch_crosshairs"])
        self.assertEqual(self.sources, [self.wfm.XHAIR_RESUME_SOURCE])

    def test_a_late_continuation_ends_the_mode_instead_of_reopening_it(self):
        """The defect: a continuation whose deadline passed while it waited
        for the lock used to mint a fresh ten minute window."""
        self.wfm.state.arch_crosshairs_until_ts = time.time() - 1.0
        self.entry()
        self.assertTrue(self.step(self.out(), minutes=10))
        self.assertIsNone(self.wfm.state.arch_crosshairs_until_ts)
        self.assertEqual(self.queued, [])
        self.assertTrue(any("the time was up" in m for m in self.logs), self.logs)

    def test_a_continuation_with_no_deadline_at_all_ends_the_mode(self):
        """What a pause leaves behind if its queue entry was already running."""
        self.entry()
        self.assertTrue(self.step(self.out(), minutes=10))
        self.assertIsNone(self.wfm.state.arch_crosshairs_until_ts)
        self.assertEqual(self.queued, [])

    def test_a_slice_whose_backoff_eats_the_window_queues_nothing(self):
        """CodeRabbit #240: a no-tap slice with two seconds left slept those
        two seconds and queued anyway, and the continuation reopened."""
        # IDLE_BACKOFF_S (5 s) is longer than what is left, so the backoff
        # sleeps out the rest of the window: nothing to continue into.
        self.wfm.state.arch_crosshairs_until_ts = time.time() + 1.2
        self.entry()
        self.assertTrue(self.step(self.out(taps=0), minutes=10))
        self.assertEqual(self.queued, [])
        self.assertIsNone(self.wfm.state.arch_crosshairs_until_ts)

    def test_a_paused_bot_does_not_start_or_continue_the_mode(self):
        self.wfm.state.arch_crosshairs_until_ts = time.time() + 300.0
        self.entry()
        self.assertTrue(self.step(self.out(), paused=True, minutes=10))
        self.assertIsNone(self.wfm.state.arch_crosshairs_until_ts)
        self.assertEqual(self.queued, [])

    def test_a_pause_drops_the_queued_continuation(self):
        """Clearing the deadline alone is not enough: the queue entry would
        survive the pause and run a surprise session after the unpause."""
        w = self.wfm
        w.state.arch_crosshairs_until_ts = time.time() + 300.0
        self.entry(state="queued")
        with mock.patch.object(w.state, "automation_paused", True, create=True), \
             mock.patch.object(w, "_log", lambda m: self.logs.append(m)), \
             mock.patch.object(w, "_sync_waiting", lambda: None):
            w.note_pause_change()
        self.assertNotIn("arch_crosshairs", w._triggers)
        self.assertIsNone(w.state.arch_crosshairs_until_ts)

    def pause(self, on=True):
        w = self.wfm
        w.state.automation_paused = on
        with mock.patch.object(w, "_log", lambda m: self.logs.append(m)), \
             mock.patch.object(w, "_sync_waiting", lambda: None):
            w.note_pause_change()

    def run_queue(self, run):
        """The real queue runner around `run(slug, wf, **kw)`."""
        w = self.wfm
        with mock.patch.object(w, "_run_workflow", run), \
             mock.patch.object(w, "_log", lambda *a: self.logs.append(a[0])), \
             mock.patch.object(w, "_record_hits", lambda *a, **k: None), \
             mock.patch.object(w, "_save_hits", lambda *a: None):
            w._run_queue()

    def test_a_pause_while_a_continuation_waits_for_the_lock_ends_the_mode(self):
        """The 2026-12-27 defect, through the real queue: the continuation is
        off the queue and waits for the action lock when the owner pauses.
        After the unpause it opened a fresh ten minute window."""
        w = self.wfm
        self.addCleanup(setattr, w.state, "automation_paused", w.state.automation_paused)
        for outcome in ("rerun", "paused", "busy"):
            with self.subTest(outcome):
                self.queued.clear()
                w.state.automation_paused = False
                w.state.arch_crosshairs_until_ts = time.time() + 300.0
                self.entry(state="queued")
                sessions = []

                def slice_(slug, _wf, **_kw):
                    out = self.out()
                    with mock.patch.object(ch, "session", lambda *a, **k: sessions.append(1) or out):
                        return self.wfm._step_arch_crosshairs({"minutes": 10}, {"slug": slug}) and "ok"

                def waits(slug, wf, **kw):
                    # The first pass reaches the first tap, where the engine
                    # waits for the lock; the pause arrives there.
                    with self.assertRaises(InterruptedError), \
                            mock.patch.object(ch, "session", side_effect=InterruptedError):
                        self.wfm._step_arch_crosshairs({"minutes": 10}, {"slug": slug})
                    self.pause()
                    if outcome != "rerun":
                        return outcome               # queued again by _trigger_result
                    self.pause(False)
                    return slice_(slug, wf, **kw)    # got the lock after the unpause

                with mock.patch.object(w, "_game_io", lambda: (None, None, None)):
                    self.run_queue(waits)
                    self.pause(False)
                    if "arch_crosshairs" in w._triggers:
                        w._triggers["arch_crosshairs"]["retry_at"] = 0.0
                        self.run_queue(slice_)
                self.assertEqual(sessions, [])
                self.assertIsNone(w.state.arch_crosshairs_until_ts)
                self.assertNotIn("arch_crosshairs", w._triggers)

    def test_a_rerun_after_the_lock_wait_is_still_a_continuation(self):
        """No pause needed: the step starts, waits for the lock at its first
        tap past the deadline, and runs again from the top."""
        self.wfm.state.arch_crosshairs_until_ts = time.time() + 300.0
        self.entry()

        class LockWait(Exception):
            pass

        with self.assertRaises(LockWait), \
                mock.patch.object(self.wfm, "_game_io", lambda: (None, None, None)), \
                mock.patch.object(ch, "session", side_effect=LockWait):
            self.wfm._step_arch_crosshairs({"minutes": 10}, {})
        self.wfm.state.arch_crosshairs_until_ts = time.time() - 1.0
        self.assertTrue(self.step(self.out(), minutes=10))
        self.assertEqual(self.queued, [])
        self.assertIsNone(self.wfm.state.arch_crosshairs_until_ts)

    def test_a_pause_drops_a_reserved_continuation_behind_another_run(self):
        w = self.wfm
        self.addCleanup(setattr, w.state, "automation_paused", w.state.automation_paused)
        for manual in (False, True):      # a reserved Run click is not a continuation
            with self.subTest(manual=manual):
                self.entry(state="running", manual=manual)
                with mock.patch.object(w, "_queue_executing", ["lootbug"]):
                    self.pause()
                self.assertEqual("arch_crosshairs" in w._triggers, manual)

    def test_a_pause_keeps_the_entry_of_the_run_in_progress(self):
        w = self.wfm
        self.addCleanup(setattr, w.state, "automation_paused", w.state.automation_paused)
        self.entry(state="running")
        with mock.patch.object(w, "_queue_executing", ["arch_crosshairs"]):
            self.pause()
        self.assertIn("arch_crosshairs", w._triggers)

    def test_a_run_click_after_a_pause_opens_a_new_window(self):
        self.entry(manual=True)
        self.assertTrue(self.step(self.out(), minutes=10))
        self.assertGreater(self.wfm.state.arch_crosshairs_until_ts, time.time() + 590)
        self.assertEqual(self.queued, ["arch_crosshairs"])

    def test_unpausing_leaves_the_mode_alone(self):
        """note_pause_change also fires on resume; it must not touch state
        then, or a Run during the same tick would lose its window."""
        w = self.wfm
        w.state.arch_crosshairs_until_ts = 12345.0
        with mock.patch.object(w.state, "automation_paused", False, create=True):
            w.note_pause_change()
        self.assertEqual(w.state.arch_crosshairs_until_ts, 12345.0)

    def test_a_pause_during_the_frame_wait_is_not_resumable(self):
        """The wait is up to FRAME_WAIT_S long. A pause arriving inside it
        used to surface as the resumable "no fresh frame", which would have
        handed a paused mode back to the caller to re-queue."""
        pause = {"on": False}
        real = ch.state

        class PausedLate:
            def __getattr__(self, k):
                if k == "automation_paused":
                    return pause["on"]
                return getattr(real, k)

        class RunsOut(FakeGame):
            def next_frame(self, after_ts, timeout=None):
                img, ts = super().next_frame(after_ts, timeout)
                if img is None:
                    pause["on"] = True      # the owner paused during the wait
                return img, ts

        game = RunsOut([frame(DATA / "digsite_4red.png")])
        with mock.patch.object(ch, "state", PausedLate()):
            out = game.run(minutes=5)
        self.assertEqual(out["ended"], "paused")
        self.assertFalse(out["resumable"])
