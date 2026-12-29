"""Agent jobs (features/agent_jobs.py, docs/AGENT_JOBS.md).

The job steps run against a fake game built from recorded frames: a tap at a
known place changes which frame `screen()` returns, exactly as the real menu
does. No device, no workflow engine, no web server.
"""
import functools
import json
import math
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from config import screens  # noqa: E402
from core import scrollbar  # noqa: E402
from features import agent_jobs as aj  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"


@functools.lru_cache(maxsize=None)
def _decode(path):
    """One PNG decode per file for the whole module. The fixtures never change
    while the tests run, and this module asked for 5005 decodes of 533 distinct
    files: decoding each once and handing out copies is the single biggest
    saving in the suite. The cached array is never handed out, so a test that
    draws on its frame cannot affect the next one."""
    img = cv2.imread(str(path))
    assert img is not None, path
    img.flags.writeable = False
    return img


def frame(name):
    return _decode(DATA / name).copy()


MINE = "currency_panel/mine_hud.png"
MAIN_MENU = "archaeology/main_menu.png"
ARCH = "archaeology/upgrades_open.png"
ARCH_POPUP = "archaeology/popup.png"
ARCH_BOTTOM = "archaeology/upgrades_bottom.png"
CARDS = "archaeology/cards_mid.png"
TOOLTIP = "agent_jobs/cards_tooltip_leg2_standard.png"
TOOLTIP_TEXT = ("Standard Tier 2 Legendary Arch Card\nCard Bonus:\n"
                "-10% Health, +10% Exp/Loot\nGilded Bonus:\n-20% Health, +20% Exp/Loot")
UPGRADES_TEXT = ("Max Stamina +2,\nStamina Mod Chance +0.05%\n"
                 "+2/+0.05% > +4/+0.10%")
OLD_RESULT_KEYS = {
    "attempts", "by", "captures", "dragged", "ended_at", "ended_on", "error",
    "failed_step", "gems_after", "gems_before", "gems_delta", "id",
    "lock_held_s", "queued_at", "restored", "restored_on", "started_at",
    "status", "steps", "steps_done", "unrestored", "waited_s", "why",
}


class FakeGame:
    """Frames and taps. `screen()` answers with the current frame; a tap near
    a known button moves to the next one. Everything else is ignored, which is
    what a wrong tap looks like to a job: nothing happens."""

    BUTTONS = {("mine", (450, 1508)): MAIN_MENU,        # main menu button
               ("main_menu", (167, 700)): ARCH,         # Archaeology tile
               ("main_menu", (167, 550)): CARDS,        # Cards tile
               ("archaeology", (147, 155)): ARCH_POPUP,  # the stats popup icon
               ("main_menu", (550, 1512)): MINE,        # the shared X closes the menu
               ("archaeology", (550, 1512)): MINE,      # ... and every page
               ("cards", (550, 1512)): MINE,
               ("popup", (147, 155)): ARCH}

    PLACES = {MINE: "mine", MAIN_MENU: "main_menu", ARCH: "archaeology",
              ARCH_BOTTOM: "archaeology", ARCH_POPUP: "popup", CARDS: "cards"}

    def __init__(self, start=MINE, deaf=False, scroll_frames=None):
        self.name = start
        self.taps, self.scrolls, self.slept = [], [], 0.0
        self.deaf = deaf                 # taps do nothing: a page that will not open
        self.scroll_frames = list(scroll_frames or [])   # what each scroll up brings into view
        self.captures = 0

    def screen(self):
        self.captures += 1
        return frame(self.name)

    def scroll(self, direction, **kwargs):
        self.scrolls.append(direction)
        if direction == "up" and self.scroll_frames:
            self.name = self.scroll_frames.pop(0)        # the list moved
        return True

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))
        if self.deaf:
            return True
        place = self.PLACES[self.name]
        for (where, (bx, by)), goes_to in self.BUTTONS.items():
            if where == place and abs(bx - x) <= 45 and abs(by - y) <= 45:
                self.name = goes_to
                return True
        return True

    def sleep(self, seconds):
        self.slept += float(seconds)

    def io(self, **extra):
        out = {"screen": self.screen, "tap": self.tap, "sleep": self.sleep,
               "call_workflow": lambda target: True, "cancelled": lambda: False}
        out.update(extra)
        return out


class SequenceGame(FakeGame):
    """FakeGame whose screen() answers with the given frames in order,
    repeating the last one once they run out."""

    def __init__(self, frames, **kwargs):
        super().__init__(**kwargs)
        self.frames = list(frames)
        self.at = 0

    def screen(self):
        self.captures += 1
        img = self.frames[min(self.at, len(self.frames) - 1)]
        self.at += 1
        return img


class CountingGame(FakeGame):
    """FakeGame that answers with `frames_list` while on `state`, repeating
    the last frame once the list runs out. `state` is the frame path the fake
    game's `name` has while on that page (CARDS, ARCH, ...)."""

    def __init__(self, state, frames_list, **kwargs):
        super().__init__(**kwargs)
        self.state = state
        self.frames_list = list(frames_list)
        self.seen = 0

    def screen(self):
        if self.name == self.state and self.frames_list:
            self.captures += 1
            img = self.frames_list[min(self.seen, len(self.frames_list) - 1)]
            self.seen += 1
            return img
        return super().screen()


class SwitchGame(FakeGame):
    """A page that switches its frame on a mapped tap, after N polls.

    `before_frames` are returned while on `state`, repeating the last. A tap
    near a point in `changes` replaces the sequence with that entry's `frames`
    after `after_polls` more old frames; an entry of None is a dropped tap.
    `state_screens` counts frames taken on the page."""

    def __init__(self, before_frames, changes=None, state=CARDS, **kwargs):
        super().__init__(**kwargs)
        self.state = state
        self.sequence = list(before_frames) if isinstance(before_frames, list) else [before_frames]
        self.at = 0
        self.changes = changes or {}
        self.state_screens = 0

    def screen(self):
        if self.name == self.state:
            self.captures += 1
            self.state_screens += 1
            img = self.sequence[min(self.at, len(self.sequence) - 1)]
            self.at += 1
            return img
        return super().screen()

    def tap(self, x, y):
        acted = super().tap(x, y)
        if self.name == self.state:
            for (px, py), change in self.changes.items():
                if abs(px - int(x)) <= 20 and abs(py - int(y)) <= 20:
                    if change is not None:
                        old = self.sequence[min(self.at, len(self.sequence) - 1)]
                        frames = list(change.get("frames", []))
                        delay = int(change.get("after_polls", 0))
                        self.sequence = [old] * delay + frames
                        self.at = 0
                    break
        return acted


class JobTestCase(unittest.TestCase):
    """A clean job store in a temporary folder for every test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patches = [mock.patch.object(aj, "JOBS_DIR", Path(self.tmp.name)),
                   mock.patch.object(aj, "_jobs", {}),
                   mock.patch.object(aj, "_recovered", True),
                   # the step takes the action lock through the engine; here it is a no-op
                   mock.patch("features.workflows.take_lock", lambda: None),
                   mock.patch("core.scroll.scroll", self.scroll)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        self.scrolled = []
        self.game = None

    def scroll(self, direction, **kwargs):
        self.scrolled.append(direction)
        return self.game.scroll(direction, **kwargs) if self.game else True

    def queue(self, steps, **fields):
        job = {"by": "test", "why": "a test", "steps": steps, **fields}
        with mock.patch.object(aj, "_queue_run"):
            return aj.submit(job)["id"]

    def run_job(self, game, **io):
        self.logged = []
        self.game = game
        aj.run_one(game.io(**io), self.logged.append)
        with mock.patch.object(aj, "_jobs", aj._jobs):
            return aj.describe()[-1]


class Validation(unittest.TestCase):
    def test_a_look_at_a_page_is_accepted_and_filled_in(self):
        job = aj.validate({"by": "claude", "why": "new rows",
                           "steps": [{"type": "goto", "page": "archaeology"},
                                     {"type": "scroll_capture"}]})
        self.assertEqual(job["max_s"], aj.DEFAULT_MAX_S)
        self.assertEqual(job["steps"][1], {"type": "scroll_capture", "name": "archaeology",
                                           "max_frames": aj.DEFAULT_MAX_FRAMES})

    def test_a_scroll_after_a_tab_tap_is_named_after_the_tab(self):
        # exactly what `look archaeology --tap idols --scroll` sends: the CLI
        # puts a capture between the tap and the scroll (CodeRabbit, PR #162)
        job = aj.validate({"by": "a", "why": "b",
                           "steps": [{"type": "goto", "page": "archaeology"},
                                     {"type": "capture"},
                                     {"type": "tap_named", "name": "idols"},
                                     {"type": "capture"},
                                     {"type": "wait", "seconds": 0.5},
                                     {"type": "scroll_capture"}]})
        self.assertEqual([s.get("name") for s in job["steps"]],
                         [None, "archaeology", "idols", "idols", None, "idols"])
        job = aj.validate({"by": "a", "why": "b",
                           "steps": [{"type": "goto", "page": "archaeology"},
                                     {"type": "tap_named", "name": "idols"},
                                     {"type": "scroll_capture"}]})
        self.assertEqual(job["steps"][2]["name"], "idols")

    def test_a_reader_and_a_new_page_clear_the_tab(self):
        job = aj.validate({"by": "a", "why": "b",
                           "steps": [{"type": "goto", "page": "archaeology"},
                                     {"type": "tap_named", "name": "idols"},
                                     {"type": "call_workflow", "target": "arch_read"},
                                     {"type": "goto", "page": "cards"},
                                     {"type": "capture"}]})
        self.assertEqual(job["steps"][4]["name"], "cards")
        job = aj.validate({"by": "a", "why": "b",
                           "steps": [{"type": "goto", "page": "archaeology"},
                                     {"type": "scroll_capture"}]})
        self.assertEqual(job["steps"][1]["name"], "archaeology")

    def test_an_unconfirmed_page_may_not_be_tapped(self):
        with self.assertRaisesRegex(ValueError, "no marker of its own"):
            aj.validate({"by": "a", "why": "b", "steps": [{"type": "goto", "page": "pets"},
                                                          {"type": "tap_named", "name": "x"}]})

    def test_capture_only_pages_are_not_scrolled(self):
        for page in ("store", "prestige", "options"):
            with self.assertRaisesRegex(ValueError, "not scrolled by jobs"):
                aj.validate({"by": "a", "why": "b", "steps": [{"type": "goto", "page": page},
                                                              {"type": "scroll_capture"}]})

    def test_the_forbidden_pages_stay_out_of_reach(self):
        for page in screens.FORBIDDEN:
            with self.assertRaises(ValueError):
                aj.validate({"by": "a", "why": "b", "steps": [{"type": "goto", "page": page}]})

    def test_only_reading_workflows_may_be_called(self):
        with self.assertRaises(ValueError):
            aj.validate({"by": "a", "why": "b",
                         "steps": [{"type": "call_workflow", "target": "auto_prestige"}]})
        aj.validate({"by": "a", "why": "b", "steps": [{"type": "call_workflow", "target": "arch_read"}]})

    def test_there_is_no_raw_tap_and_no_other_step(self):
        for step in ({"type": "tap_xy", "x": 1, "y": 2}, {"type": "click_template", "template": "x"},
                     {"type": "buy_rows"}, {"type": "prestige_check"}):
            with self.assertRaisesRegex(ValueError, "expected one of"):
                aj.validate({"by": "a", "why": "b", "steps": [step]})

    def test_a_tap_needs_a_page_and_a_known_name(self):
        with self.assertRaisesRegex(ValueError, "needs a `goto`"):
            aj.validate({"by": "a", "why": "b", "steps": [{"type": "tap_named", "name": "idols"}]})
        with self.assertRaisesRegex(ValueError, "is not a tap of page"):
            aj.validate({"by": "a", "why": "b", "steps": [{"type": "goto", "page": "archaeology"},
                                                          {"type": "tap_named", "name": "buy"}]})

    def test_who_and_why_are_required(self):
        for job in ({"why": "b", "steps": [{"type": "capture"}]},
                    {"by": "a", "steps": [{"type": "capture"}]}):
            with self.assertRaises(ValueError):
                aj.validate(job)

    def test_limits(self):
        with self.assertRaisesRegex(ValueError, "at most"):
            aj.validate({"by": "a", "why": "b", "steps": [{"type": "capture"}] * (aj.MAX_STEPS + 1)})
        with self.assertRaisesRegex(ValueError, "max_s"):
            aj.validate({"by": "a", "why": "b", "max_s": aj.MAX_S_LIMIT + 1,
                         "steps": [{"type": "capture"}]})

    def test_scroll_capture_frame_limits(self):
        def job(frames):
            return aj.validate({"by": "a", "why": "b", "steps": [
                {"type": "goto", "page": "cards"},
                {"type": "scroll_capture", "max_frames": frames}]})["steps"][1]
        self.assertEqual(job(1)["max_frames"], 1)
        self.assertEqual(job(aj.MAX_FRAMES)["max_frames"], aj.MAX_FRAMES)
        self.assertEqual(job(aj.DEFAULT_MAX_FRAMES)["max_frames"], aj.DEFAULT_MAX_FRAMES)
        for bad in (0, aj.MAX_FRAMES + 1, True, "6"):
            with self.subTest(max_frames=bad), self.assertRaises(ValueError):
                job(bad)

    def test_every_listed_tap_is_outside_the_no_tap_boxes(self):
        for name, page in screens.PAGES.items():
            for tap_name, tap in page["taps"].items():
                if tap[0] == "xy":
                    self.assertEqual(screens.in_no_tap(name, tap[1], tap[2]), "",
                                     f"{name}.{tap_name} sits in a no-tap box")

    def test_only_cards_has_a_mapped_body(self):
        mapped = sorted(name for name, page in screens.PAGES.items() if page["body"] == "mapped")
        self.assertEqual(mapped, ["cards"])
        for name, page in screens.PAGES.items():
            self.assertEqual(screens.describe()[name]["body"], page["body"])
        with self.assertRaises(ValueError):
            screens._page(("menu", 0, 0, None), body="open")

    def test_every_page_template_file_exists(self):
        root = Path(__file__).resolve().parent.parent / "images"
        for name, page in screens.PAGES.items():
            paths = [page["open"][3]] + [page["marker"][0] if page["marker"] else None]
            paths += [tap[1] for tap in page["taps"].values() if tap[0] == "template"]
            paths += [tap[-1][0] for tap in page["taps"].values() if tap[-1]]
            for path in [p for p in paths if p]:
                self.assertTrue((root / path).is_file(), f"{name}: {path} is missing")


class MenuTiles(unittest.TestCase):
    """Where each page's tile is on recorded main menus, against where a job taps."""

    # Dots, badges and page state change some tiles, so each frame is held to the tiles it shows plainly.
    MENUS = {"archaeology/main_menu.png": {"challenges"},
             "drones/main_menu.png": {"cards"},
             "floors/menu_banner_floor_43.png": {"challenges", "prestige"}}

    def tiles(self):
        return {name: page["open"][1:] for name, page in screens.PAGES.items()
                if page["open"][0] == "menu" and page["open"][3]}

    def test_every_tile_template_matches_where_the_job_would_tap(self):
        from core.vision import find_template
        self.assertGreaterEqual(len(self.tiles()), 18)
        for menu, changed in self.MENUS.items():
            img = frame(menu)
            for name, (x, y, template) in self.tiles().items():
                if name in changed:
                    continue
                match = find_template(img, template, threshold=0.85, roi=screens.MENU_TILE_ROI)
                self.assertTrue(match["found"], (menu, name, match))
                self.assertLessEqual(abs(match["cx"] - x), 20, (menu, name, match))
                self.assertLessEqual(abs(match["cy"] - y), 20, (menu, name, match))

    def test_no_two_pages_share_a_tile(self):
        places = [page["open"][1:3] for page in screens.PAGES.values() if page["open"][0] == "menu"]
        for i, (x, y) in enumerate(places):
            for other_x, other_y in places[i + 1:]:
                self.assertTrue(abs(x - other_x) >= 90 or abs(y - other_y) >= 90, ((x, y), (other_x, other_y)))


class Running(JobTestCase):
    def test_a_look_captures_the_page_and_ends_on_the_mine(self):
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "capture", "name": "archaeology"}])
        game = FakeGame()
        record = self.run_job(game)
        self.assertEqual(record["status"], "done")
        self.assertEqual(record["ended_on"], "mine")
        self.assertEqual(len(record["captures"]), 1)
        capture = record["captures"][0]
        self.assertEqual((capture["page"], capture["page_confirmed"]), ("archaeology", True))
        self.assertTrue(Path(capture["path"]).is_file())
        self.assertEqual(cv2.imread(capture["path"]).shape, (1600, 900, 3))

    def test_a_named_tap_waits_for_what_it_opens(self):
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "tap_named", "name": "stats_popup"},
                    {"type": "capture", "name": "popup"}])
        record = self.run_job(FakeGame())
        self.assertEqual(record["status"], "done")
        self.assertEqual([c["name"] for c in record["captures"]], ["popup"])

    def test_a_page_that_does_not_open_fails_and_says_where(self):
        self.queue([{"type": "goto", "page": "archaeology"}, {"type": "capture"}])
        record = self.run_job(FakeGame(deaf=True))
        self.assertEqual(record["status"], "failed")
        self.assertIn("did not open", record["error"])
        self.assertEqual(record["failed_step"], "1 (goto)")
        self.assertEqual(record["captures"], [])

    def test_a_page_without_a_marker_is_reported_unconfirmed(self):
        """A tile tap proves a menu page is open, not which one (CodeRabbit,
        PR #155). The Cards frame stands in for the page the tile opened."""
        self.queue([{"type": "goto", "page": "pets"}, {"type": "capture", "name": "pets"}])
        game = FakeGame()
        game.BUTTONS = dict(game.BUTTONS)
        game.BUTTONS[("main_menu", screens.PAGES["pets"]["open"][1:3])] = CARDS
        record = self.run_job(game)
        self.assertEqual(record["status"], "done")
        self.assertFalse(record["captures"][0]["page_confirmed"])
        self.assertEqual(record["captures"][0]["page"], "pets")

    def test_the_job_returns_to_the_mine_after_a_failure(self):
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "tap_named", "name": "stats_popup"},
                    {"type": "capture"}])
        game = FakeGame()
        game.BUTTONS = {k: v for k, v in game.BUTTONS.items() if k[1] != (147, 155)}
        record = self.run_job(game)                        # the popup never opens
        self.assertEqual(record["status"], "failed")
        self.assertIn("did not open what it should", record["error"])
        self.assertEqual(record["ended_on"], "mine")       # the page is closed all the same

    def test_scroll_capture_stops_when_the_list_stops_moving(self):
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "scroll_capture", "name": "list", "max_frames": 5}])
        # The list moves once, then stays: the second still frame is its end.
        game = FakeGame(scroll_frames=[ARCH_BOTTOM, ARCH_BOTTOM])
        record = self.run_job(game)
        self.assertEqual(record["status"], "done")
        self.assertEqual([c["name"] for c in record["captures"]], ["list-1", "list-2"])
        # Its scrollbar is not at the end, so the scan does not call it the end.
        self.assertFalse(record["captures"][-1]["end_of_list"])
        self.assertIn("down", self.scrolled)               # to the top first

    def test_cancel_stops_a_running_job_and_closes_the_page(self):
        job_id = self.queue([{"type": "goto", "page": "archaeology"},
                             {"type": "wait", "seconds": 0.05},
                             {"type": "capture"}])

        game = FakeGame()
        original = game.tap

        def tap(x, y):                      # cancel arrives while the job is on the page
            if (int(x), int(y)) == (167, 700):
                aj.cancel(job_id)
            return original(x, y)

        game.tap = tap
        record = self.run_job(game)
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(record["ended_on"], "mine")

    def test_a_job_that_runs_too_long_is_stopped(self):
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "wait", "seconds": 1},
                    {"type": "capture"}], max_s=1)
        clock = iter([0, 0, 0])          # then the job is long past its deadline
        with mock.patch("time.monotonic", lambda: next(clock, 500.0)):
            record = self.run_job(FakeGame())
        self.assertEqual(record["status"], "failed")
        self.assertIn("out of time", record["error"])
        self.assertEqual(record["ended_on"], "mine")

    def test_an_urgent_workflow_sends_the_job_back_to_the_queue(self):
        self.queue([{"type": "goto", "page": "archaeology"}, {"type": "capture"}])
        record = self.run_job(FakeGame(), urgent=lambda: True)
        self.assertEqual(record["status"], "queued")       # it runs again later
        self.assertEqual(record["attempts"], 1)
        self.assertEqual(record["captures"], [])           # a restart starts clean

    def test_a_job_that_keeps_yielding_gives_up(self):
        self.queue([{"type": "capture"}])
        for _ in range(3):
            record = self.run_job(FakeGame(), urgent=lambda: True)
        self.assertEqual(record["status"], "failed")
        self.assertIn("3 attempts", record["error"])

    def test_a_job_that_waited_too_long_expires(self):
        job_id = self.queue([{"type": "capture"}], expires_s=30)
        aj._jobs[job_id]["queued_at"] -= 31
        game = FakeGame()
        record = self.run_job(game)
        self.assertEqual(record["status"], "expired")
        self.assertEqual(game.taps, [])                    # nothing was tapped

    def test_one_job_per_run_in_the_order_they_came(self):
        first = self.queue([{"type": "capture", "name": "one"}])
        second = self.queue([{"type": "capture", "name": "two"}])
        self.run_job(FakeGame())
        self.assertEqual(aj.result(first)["status"], "done")
        self.assertEqual(aj.result(second)["status"], "queued")
        self.run_job(FakeGame())
        self.assertEqual(aj.result(second)["status"], "done")

    def test_nothing_to_do_is_not_a_failure(self):
        game = FakeGame()
        self.assertTrue(aj.run_one(game.io(), lambda m: None))
        self.assertEqual(game.taps, [])


class TapSeen(JobTestCase):
    """`tap_seen`: tap a rectangle the agent framed in an earlier capture.
    The rectangle is the template, so what was checked is what is tapped."""

    IDOLS = [480, 1375, 570, 1425]          # the Idols tab on the Archaeology page
    # A row framed with enough around it to tell it from its neighbours. The
    # narrow crop below is the same row with nothing to tell it apart: it
    # matches a second place at 0.99 and must be refused (the reason the
    # agent frames the rectangle at all).
    ROW_FRAMED = [340, 620, 620, 760]
    ROW_BARE = [380, 650, 560, 720]

    def seen(self, **fields):
        step = {"type": "tap_seen", "capture": "archaeology", "rect": self.IDOLS,
                "why": "open the Idols tab"}
        step.update(fields)
        return self.queue([{"type": "goto", "page": "archaeology"},
                           {"type": "capture", "name": "archaeology"},
                           step,
                           {"type": "capture", "name": "after"}])

    def open_body(self):
        """Archaeology's body is locked; the matching tests below need a page
        with rows, so they open it for themselves."""
        entry = dict(screens.PAGES["archaeology"], body="mapped")
        patch = mock.patch.dict(screens.PAGES, {"archaeology": entry})
        patch.start()
        self.addCleanup(patch.stop)

    def captured(self):
        """A first job that only captures the page, as an agent would have
        run before deciding what to tap; returns "<job id>/archaeology"."""
        job_id = self.queue([{"type": "goto", "page": "archaeology"},
                             {"type": "capture", "name": "archaeology"}])
        self.run_job(FakeGame())
        self.assertEqual(aj.result(job_id)["status"], "done")
        return f"{job_id}/archaeology"

    def captured_cards(self):
        """The same for Cards; returns "<job id>/cards"."""
        job_id = self.queue([{"type": "goto", "page": "cards"},
                             {"type": "capture", "name": "cards"}])
        self.run_job(FakeGame())
        self.assertEqual(aj.result(job_id)["status"], "done")
        return f"{job_id}/cards"

    @staticmethod
    def tap_at(page, at, rect=None):
        x, y = at
        rect = rect or [x - 30, y - 30, x + 30, y + 30]
        return {"by": "a", "why": "b",
                "steps": [{"type": "goto", "page": page},
                          {"type": "tap_seen", "capture": "c", "rect": rect,
                           "at": list(at), "why": "a spot on the page"}]}

    @staticmethod
    def list_scrolled(dy=8):
        """The Archaeology frame with its list moved up `dy` px and its
        header and tabs where they were, as a real scroll leaves it."""
        img = frame(ARCH).copy()
        img[214:1360 - dy] = img[214 + dy:1360]
        return img

    def test_the_rectangle_is_found_and_tapped_at_its_centre(self):
        self.seen()
        game = FakeGame()
        record = self.run_job(game)
        self.assertEqual(record["status"], "done")
        self.assertEqual(record["ended_on"], "mine")
        self.assertIn((525, 1400), game.taps)            # the centre of the rectangle
        self.assertEqual(record["seen_taps"][0]["why"], "open the Idols tab")
        self.assertEqual(record["seen_taps"][0]["moved"], [0, 0])

    def test_the_tap_follows_the_rectangle_when_it_has_moved(self):
        self.open_body()
        reference = self.captured()                      # captured before the list moved
        self.seen(capture=reference, rect=self.ROW_FRAMED, why="the row I was reading")
        game = FakeGame()
        scrolled = self.list_scrolled(8)
        with mock.patch.object(FakeGame, "screen",
                               lambda s: scrolled if s.name == ARCH else frame(s.name)):
            record = self.run_job(game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["seen_taps"][0]["moved"], [0, -8])
        self.assertIn((480, 682), game.taps)             # the centre, 8 px up with the list

    def test_a_read_crop_with_the_page_name_is_not_the_source_frame(self):
        """`read_text` names its crop after the page by default, like the full
        capture after it: the rectangle comes from the full one (CRQ)."""
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "read_text", "rect": [170, 320, 650, 460]},
                    {"type": "capture"},
                    {"type": "tap_seen", "capture": "archaeology", "rect": self.IDOLS,
                     "why": "open the Idols tab"}])
        record = self.run_job(FakeGame())
        self.assertEqual([c["name"] for c in record["captures"][:2]], ["archaeology"] * 2)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(len(record["seen_taps"]), 1)

    def test_a_read_crop_alone_is_no_source_frame(self):
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "read_text", "rect": [170, 320, 650, 460], "name": "row"},
                    {"type": "tap_seen", "capture": "row", "rect": self.IDOLS,
                     "why": "open the Idols tab"}])
        record = self.run_job(FakeGame())
        self.assertEqual(record["status"], "failed")
        self.assertIn("only the part a read_text or capture step saved", record["error"])

    def test_a_rectangle_that_is_gone_stops_the_job(self):
        self.open_body()
        reference = self.captured()
        self.seen(capture=reference, rect=self.ROW_FRAMED, why="the row I was reading")
        game = FakeGame()
        # the stats popup now covers the list: the row is not there to tap
        with mock.patch.object(FakeGame, "screen",
                               lambda s: frame(ARCH_POPUP) if s.name == ARCH else frame(s.name)):
            record = self.run_job(game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("not there any more", record["error"])
        self.assertEqual(record["ended_on"], "mine")
        self.assertEqual(game.taps.count((480, 690)), 0)

    def test_a_rectangle_that_matches_twice_is_refused(self):
        """Why the agent frames the rectangle: a row cut out with nothing
        around it looks like its neighbours (0.99 against 0.99 on this
        frame), so it is refused rather than tapped on the wrong row. The
        same rectangle with context around it is accepted by the test above."""
        self.open_body()
        self.seen(rect=self.ROW_BARE, why="a row with nothing to tell it apart")
        game = FakeGame()
        record = self.run_job(game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("two places", record["error"])
        self.assertIn("tells them apart", record["error"])
        self.assertEqual(game.taps.count((470, 685)), 0)

    def test_a_refusal_hands_back_the_frame_that_caused_it(self):
        self.open_body()
        reference = self.captured()
        self.seen(capture=reference, rect=self.ROW_FRAMED, why="the row I was reading")
        with mock.patch.object(FakeGame, "screen",
                               lambda s: frame(ARCH_POPUP) if s.name == ARCH else frame(s.name)):
            record = self.run_job(FakeGame())
        self.assertEqual(record["status"], "failed")
        refused = [c for c in record["captures"] if c["name"] == "refused"]
        self.assertEqual(len(refused), 1)
        self.assertTrue(Path(refused[0]["path"]).is_file())

    def test_a_match_that_is_not_the_frames_own_best_is_refused(self):
        """A lookalike inside the search window must not be tapped while the
        real one sits elsewhere (CodeRabbit, PR #169)."""
        self.open_body()
        self.seen(rect=self.ROW_FRAMED, why="the row I was reading")
        real = {"found": True, "score": 0.93, "best": {"x": 340, "y": 620, "w": 280, "h": 140,
                                                       "cx": 480, "cy": 690, "score": 0.93},
                "second": {"x": 340, "y": 900, "score": 0.40}}
        elsewhere = dict(real, score=0.99,
                         best={"x": 340, "y": 980, "w": 280, "h": 140, "cx": 480, "cy": 1050,
                               "score": 0.99})
        game = FakeGame()
        with mock.patch("core.vision.find_template_detail", side_effect=[real, elsewhere]):
            record = self.run_job(game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("not the one it was", record["error"])
        self.assertEqual(game.taps.count((480, 690)), 0)

    def test_the_tap_point_may_not_sit_on_the_far_edge(self):
        """The crop is img[y1:y2, x1:x2], so the far edges were never checked."""
        for at in ([570, 1400], [500, 1425]):
            with self.assertRaisesRegex(ValueError, "inside the rectangle"):
                aj.validate({"by": "a", "why": "b",
                             "steps": [{"type": "goto", "page": "archaeology"},
                                       {"type": "tap_seen", "capture": "c", "rect": self.IDOLS,
                                        "at": at, "why": "x"}]})
        aj.validate({"by": "a", "why": "b",
                     "steps": [{"type": "goto", "page": "archaeology"},
                               {"type": "tap_seen", "capture": "c", "rect": self.IDOLS,
                                "at": [569, 1424], "why": "the last pixel that was checked"}]})

    def test_nothing_is_tapped_on_a_page_without_a_marker(self):
        with self.assertRaisesRegex(ValueError, "no marker of its own"):
            aj.validate({"by": "a", "why": "b",
                         "steps": [{"type": "goto", "page": "pets"},
                                   {"type": "tap_seen", "capture": "p", "rect": self.IDOLS,
                                    "why": "x"}]})

    def test_a_price_is_refused_before_the_job_is_queued(self):
        for page, rect in (("archaeology", [660, 700, 780, 760]),     # a gem cost button
                           ("contracts", [700, 600, 820, 660])):      # a contracts buy button
            with self.assertRaisesRegex(ValueError, "no-tap box"):
                aj.validate({"by": "a", "why": "b",
                             "steps": [{"type": "goto", "page": page},
                                       {"type": "tap_seen", "capture": "c", "rect": rect,
                                        "why": "x"}]})

    def test_the_gild_button_is_refused_and_a_card_tile_is_allowed(self):
        with self.assertRaisesRegex(ValueError, "no-tap box"):
            aj.validate({"by": "a", "why": "b",
                         "steps": [{"type": "goto", "page": "cards"},
                                   {"type": "tap_seen", "capture": "c",
                                    "rect": [715, 428, 835, 486], "at": [775, 455],
                                    "why": "the Gild button"}]})
        aj.validate({"by": "a", "why": "b",
                     "steps": [{"type": "goto", "page": "cards"},
                               {"type": "tap_seen", "capture": "c",
                                "rect": [330, 923, 403, 1029], "why": "a card tile"}]})

    def test_a_rectangle_that_moved_into_the_gild_strip_is_refused(self):
        """Allowed where it was captured, but the tap follows the rectangle
        into the Gild strip at run time: refused and no tap goes out."""
        reference = self.captured_cards()
        self.queue([{"type": "goto", "page": "cards"},
                    {"type": "capture", "name": "before"},
                    {"type": "tap_seen", "capture": reference, "rect": [330, 493, 403, 560],
                     "why": "a card tile"},
                    {"type": "capture", "name": "after"}])
        moved = {"found": True, "score": 0.97,
                 "best": {"x": 330, "y": 453, "w": 73, "h": 67, "cx": 366, "cy": 486,
                          "score": 0.97},
                 "second": {"x": 330, "y": 900, "score": 0.40}}
        game = FakeGame()
        with mock.patch("core.vision.find_template_detail", side_effect=[moved, moved]):
            record = self.run_job(game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("no-tap box", record["error"])
        self.assertFalse(record.get("seen_taps"))
        self.assertEqual([tap for tap in game.taps if 415 <= tap[1] <= 492], [])

    def test_contracts_floor_button_sell_row_and_stats_export_are_refused(self):
        for at in ((750, 190), (150, 230), (177, 362)):   # Respec edge, Auto Complete, floor button
            with self.assertRaisesRegex(ValueError, "no-tap box"):
                aj.validate(self.tap_at("contracts", at))
        with self.assertRaisesRegex(ValueError, r"body of 'sell' is locked"):
            aj.validate(self.tap_at("sell", (80, 270)))
        with self.assertRaisesRegex(ValueError, r"body of 'stats' is locked"):
            aj.validate(self.tap_at("stats", (124, 1066)))
        # Between Archaeology's boxes: the Idols tab's Epic Idol button.
        with self.assertRaisesRegex(ValueError, r"body of 'archaeology' is locked"):
            aj.validate(self.tap_at("archaeology", (542, 291)))

    def test_a_locked_body_stays_locked_even_when_boxes_are_listed(self):
        """One no-tap box is not a mapped page: a tap in the body outside
        that box is refused while the body is locked, and accepted only when
        the page is marked mapped."""
        page = screens._page(("menu", 167, 250, None), None, no_tap=((0, 0, 10, 10),))
        with mock.patch.dict(screens.PAGES, {"test_locked": page}):
            with self.assertRaisesRegex(ValueError, r"body of 'test_locked' is locked") as caught:
                aj._check_place("test_locked", [450, 700], "tap_seen")
            self.assertIn("y 100-215 or y 1360-1470", str(caught.exception))
            self.assertIn('body="mapped"', str(caught.exception))
            aj._check_place("test_locked", [450, 150], "tap_seen")   # header still allowed
        mapped = dict(page, body="mapped")
        with mock.patch.dict(screens.PAGES, {"test_mapped": mapped}):
            aj._check_place("test_mapped", [450, 700], "tap_seen")

    def test_an_unmapped_page_allows_only_its_header_and_tabs(self):
        body = [300, 700, 420, 780]
        with self.assertRaisesRegex(ValueError, "header or tab strip"):
            aj.validate({"by": "a", "why": "b",
                         "steps": [{"type": "goto", "page": "stat_pages"},
                                   {"type": "tap_seen", "capture": "c", "rect": body,
                                    "why": "x"}]})
        aj.validate({"by": "a", "why": "b",
                     "steps": [{"type": "goto", "page": "stat_pages"},
                               {"type": "tap_seen", "capture": "c", "rect": [300, 140, 420, 200],
                                "why": "a tab"}]})

    def test_the_tap_point_must_sit_inside_the_rectangle(self):
        with self.assertRaisesRegex(ValueError, "inside the rectangle"):
            aj.validate({"by": "a", "why": "b",
                         "steps": [{"type": "goto", "page": "archaeology"},
                                   {"type": "tap_seen", "capture": "c", "rect": self.IDOLS,
                                    "at": [100, 1400], "why": "x"}]})

    def test_a_tap_needs_a_reason(self):
        with self.assertRaisesRegex(ValueError, "why"):
            aj.validate({"by": "a", "why": "b",
                         "steps": [{"type": "goto", "page": "archaeology"},
                                   {"type": "tap_seen", "capture": "c", "rect": self.IDOLS}]})

    def test_a_capture_of_another_job_may_be_used(self):
        job = aj.validate({"by": "a", "why": "b",
                           "steps": [{"type": "goto", "page": "archaeology"},
                                     {"type": "tap_seen", "capture": "1225-0951-k3f/archaeology",
                                      "rect": self.IDOLS, "why": "x"}]})
        self.assertEqual(job["steps"][1]["capture"], "1225-0951-k3f/archaeology")
        with self.assertRaises(ValueError):
            aj.validate({"by": "a", "why": "b",
                         "steps": [{"type": "goto", "page": "archaeology"},
                                   {"type": "tap_seen", "capture": "../../etc/passwd",
                                    "rect": self.IDOLS, "why": "x"}]})

    def test_a_missing_capture_stops_the_job(self):
        self.seen(capture="nope")
        record = self.run_job(FakeGame())
        self.assertEqual(record["status"], "failed")
        self.assertIn("no capture", record["error"])


class TapTarget(JobTestCase):
    """The `tap` step: anchor, at and verify (docs/AGENT_JOBS_V2.md 4.1)."""

    SECTION = "cards_arch_section.png"
    LOW = "cards_arch_section_low.png"
    ANCHOR = [50, 708, 218, 736]          # the "Archaeology" section label on SECTION
    CELL = [116, 851]                      # row 0, col 0 card centre on SECTION
    CELL_TILE = [80, 798, 153, 904]        # that card tile
    FLAT = [400, 220, 480, 280]            # plain red panel, grey std 0.00
    FLAT_AT = [450, 250]

    def setUp(self):
        super().setUp()
        self.section = frame(f"agent_jobs/{self.SECTION}")
        self.low = frame(f"agent_jobs/{self.LOW}")

    def cards(self, name):
        return frame(f"agent_jobs/{name}")

    def captured(self, image, page="cards", name="ref"):
        """A first job that captures `image`, as an agent would before deciding
        what to tap; returns "<job id>/<name>" for use as a source capture."""
        img = self.cards(image) if isinstance(image, str) else image
        state = CARDS if page == "cards" else ARCH
        job_id = self.queue([{"type": "goto", "page": page},
                             {"type": "capture", "name": name}])
        record = self.run_job(CountingGame(state, [img]))
        self.assertEqual(record["status"], "done", record["error"])
        return f"{job_id}/{name}"

    def run_with(self, steps, frames_list=None, state=CARDS, **kwargs):
        job_id = self.queue(steps)
        game = CountingGame(state, frames_list, **kwargs) if frames_list else FakeGame(**kwargs)
        record = self.run_job(game)
        return job_id, game, record

    @staticmethod
    def tap(**fields):
        step = {"type": "tap", "why": "a test tap"}
        step.update(fields)
        return step

    def refused(self, record):
        return [c for c in record["captures"] if c["name"] == "refused"]

    # Colour fixtures cut from the 2026-12-27 Cards scans, as ScrollUntil
    # builds them: the silver bar and the green look-alike share one grey shape
    # and differ in colour by 75.0.
    BARS = "agent_jobs/colour/scan230_bars.png"
    GREEN = "agent_jobs/colour/scan229_green.png"
    BARS_AT = (60, 1015)
    GREEN_AT = (322, 948)
    SILVER = [90, 1046, 143, 1094]         # the silver bar's sprite in bars_view
    SPRITE = [340, 966, 393, 1014]         # the green bar's sprite in green_view

    @staticmethod
    def cards_with(crop, at):
        """cards_mid with a crop pasted at `at`."""
        img = frame(CARDS).copy()
        x, y = at
        h, w = crop.shape[:2]
        img[y:y + h, x:x + w] = crop
        return img

    def bars_view(self):
        return self.cards_with(frame(self.BARS), self.BARS_AT)

    def green_view(self, cast=None):
        """cards_mid with the green card pasted in. `cast`, if given, is added
        to the sprite's channels: the same grey shape in another colour."""
        img = self.cards_with(frame(self.GREEN), self.GREEN_AT)
        if cast is not None:
            x1, y1, x2, y2 = self.SPRITE
            sprite = img[y1:y2, x1:x2].astype(np.int16)
            img[y1:y2, x1:x2] = np.clip(sprite + np.array(cast, dtype=np.int16),
                                        0, 255).astype(np.uint8)
        return img

    def moved_label(self, top):
        """A Cards frame with the Archaeology label pasted at `top` instead of
        where it was, so an anchor really moves."""
        img = self.section.copy()
        img[708:736, 50:218] = self.section[108:136, 50:218]
        img[top:top + 28, 50:218] = self.section[708:736, 50:218]
        return img

    # -- the three forms --------------------------------------------------
    def test_anchor_form_taps_the_moved_anchor_centre(self):
        """The anchor search is the whole frame, not SEEN_PAD: the label moved
        240 px with the scroll and is still found and tapped."""
        ref = self.captured(self.SECTION)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      why="the section label")],
            frames_list=[self.low])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["verified"], "anchor")
        self.assertNotIn("identity", result)
        self.assertEqual(result["moved"], [0, 240])
        self.assertEqual(result["at"], [134, 962])
        self.assertIn((134, 962), game.taps)
        self.assertGreater(result["score"], 0.99)

    def test_anchor_plus_at_taps_a_grid_cell_from_the_section_label(self):
        """Cards are near-identical, so the verify patch reports identity
        position; it does not refuse the tap."""
        ref = self.captured(self.SECTION)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      at=self.CELL, why="the first Archaeology card")],
            frames_list=[self.low])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["verified"], "patch")
        self.assertEqual(result["identity"], "position")
        self.assertEqual(result["moved"], [0, 240])
        self.assertEqual(result["at"], [116, 1091])
        self.assertGreater(result["score"], 0.99)
        self.assertGreater(result["second"], 0.9)
        self.assertIn((116, 1091), game.taps)

    def test_anchor_plus_at_on_archaeology_reports_unique(self):
        """The second page: the stats icon is the anchor, the tab strip is at."""
        arch = frame(ARCH)
        ref = self.captured(arch, page="archaeology")
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "archaeology"},
             self.tap(anchor={"capture": ref, "rect": [95, 110, 200, 205]},
                      at=[225, 1430], why="the Digsite tab")],
            frames_list=[arch], state=ARCH)
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["verified"], "patch")
        self.assertEqual(result["identity"], "unique")
        self.assertEqual(result["at"], [225, 1430])
        self.assertIn((225, 1430), game.taps)

    def test_anchor_form_on_archaeology_tab_strip(self):
        arch = frame(ARCH)
        ref = self.captured(arch, page="archaeology")
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "archaeology"},
             self.tap(anchor={"capture": ref, "rect": [130, 1415, 320, 1475]},
                      why="the tab strip")],
            frames_list=[arch], state=ARCH)
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["verified"], "anchor")
        self.assertEqual(result["at"], [225, 1445])
        self.assertIn((225, 1445), game.taps)

    def test_capture_at_patch_form_taps_a_fixed_point(self):
        ref = self.captured(self.SECTION)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.CELL, why="the first card")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["verified"], "patch")
        self.assertEqual(result["identity"], "position")
        self.assertEqual(result["moved"], [0, 0])
        self.assertEqual(result["at"], self.CELL)
        self.assertIn(tuple(self.CELL), game.taps)

    def test_bare_at_is_the_page_verified_form(self):
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], why="a bare point on a mapped page")])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["verified"], "page")
        self.assertNotIn("identity", result)
        self.assertIsNone(result["score"])
        self.assertIsNone(result["second"])
        self.assertEqual(result["moved"], [0, 0])
        self.assertEqual(result["at"], [450, 800])
        self.assertIsNone(result["colour_diff"])      # no anchor, so nothing to check
        self.assertIn((450, 800), game.taps)

    def test_bare_at_works_on_archaeology_header(self):
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "archaeology"},
             self.tap(at=[450, 150], why="the header band")])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["verified"], "page")
        self.assertIn((450, 150), game.taps)

    # -- verify failures, flat, brightness ---------------------------------
    def test_verify_fails_when_cell_content_differs(self):
        ref = self.captured(self.SECTION)
        changed = self.section.copy()
        changed[821:881, 86:146] = self.section[821:881, 169:229]
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.CELL, why="the card changed")],
            frames_list=[changed])
        self.assertEqual(record["status"], "failed")
        self.assertIn("verify failed", record["error"])
        self.assertIn("0.78", record["error"])
        self.assertNotIn(tuple(self.CELL), game.taps)
        self.assertEqual(len(self.refused(record)), 1)

    def test_verify_fails_when_a_rectangle_is_drawn_over_it(self):
        ref = self.captured(self.SECTION)
        covered = self.section.copy()
        cv2.rectangle(covered, (86, 821), (146, 881), (0, 0, 255), -1)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.CELL, why="covered")],
            frames_list=[covered])
        self.assertEqual(record["status"], "failed")
        self.assertIn("verify failed", record["error"])
        self.assertNotIn(tuple(self.CELL), game.taps)
        self.assertEqual(len(self.refused(record)), 1)

    def test_a_point_outside_the_matched_patch_is_not_tapped(self):
        """The content moved 2 px, which verify allows. A point on the edge of
        the rectangle is then not on what was matched; one inside still is."""
        import numpy as np
        ref = self.captured(self.SECTION)
        x, y = self.CELL
        for shift, edge_at in ((2, [x - 30, y]), (-2, [x + 29, y])):
            shown = np.roll(self.section, shift, axis=1)
            for at, status in ((edge_at, "failed"), ([x, y], "done")):
                with self.subTest(shift=shift, at=at):
                    _job, game, record = self.run_with(
                        [{"type": "goto", "page": "cards"},
                         self.tap(capture=ref, at=at, why="an edge point",
                                  verify={"rect": [x - 30, y - 30, x + 30, y + 30]})],
                        frames_list=[self.section, shown])
                    self.assertEqual(record["status"], status, record["error"])
                    self.assertEqual(tuple(at) in game.taps, status == "done")
                    if status == "failed":
                        self.assertIn("outside the matched area", record["error"])

    def test_flat_anchor_is_refused_and_detailed_anchor_passes(self):
        ref = self.captured(self.SECTION)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.FLAT},
                      why="plain panel")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "failed")
        self.assertIn("flat", record["error"])
        self.assertIn("frame something with detail", record["error"])
        self.assertNotIn((440, 250), game.taps)
        self.assertEqual(len(self.refused(record)), 1)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      why="the detailed section label")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIn((134, 722), game.taps)

    def test_flat_verify_is_refused_and_detailed_verify_passes(self):
        ref = self.captured(self.SECTION)
        # The default 60x60 patch is on the plain red panel: the message says
        # to give a verify rect that includes detail.
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.FLAT_AT, why="default flat")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "failed")
        self.assertIn("flat", record["error"])
        self.assertIn("give a `verify` rect that includes some detail", record["error"])
        self.assertNotIn(tuple(self.FLAT_AT), game.taps)
        # An explicit flat rect as well.
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.FLAT_AT, why="explicit flat",
                      verify={"rect": [420, 220, 480, 280]})],
            frames_list=[self.section])
        self.assertEqual(record["status"], "failed")
        self.assertIn("flat", record["error"])
        self.assertIn("frame something with detail", record["error"])
        self.assertNotIn(tuple(self.FLAT_AT), game.taps)
        # A detailed explicit verify twin passes.
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.CELL, why="detailed verify",
                      verify={"rect": self.CELL_TILE})],
            frames_list=[self.section])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIn(tuple(self.CELL), game.taps)

    def test_empty_cell_default_verify_is_also_flat(self):
        ref = self.captured(self.SECTION)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=[616, 976], why="the empty cell")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "failed")
        self.assertIn("flat", record["error"])
        self.assertIn("give a `verify` rect that includes some detail", record["error"])
        self.assertNotIn((616, 976), game.taps)

    def test_dimmed_page_refuses_anchor_and_undimmed_passes(self):
        ref = self.captured(self.SECTION)
        dim = cv2.convertScaleAbs(self.section, alpha=0.7, beta=0)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      why="behind a dialog")],
            frames_list=[dim])
        self.assertEqual(record["status"], "failed")
        self.assertIn("times the contrast", record["error"])
        self.assertNotIn((134, 722), game.taps)
        self.assertEqual(len(self.refused(record)), 1)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      why="the same frame undimmed")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIn((134, 722), game.taps)

    def test_dimmed_page_refuses_verify_and_undimmed_passes(self):
        ref = self.captured(self.SECTION)
        dim = cv2.convertScaleAbs(self.section, alpha=0.7, beta=0)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.CELL, why="behind a dialog")],
            frames_list=[dim])
        self.assertEqual(record["status"], "failed")
        self.assertIn("times the contrast", record["error"])
        self.assertNotIn(tuple(self.CELL), game.taps)
        self.assertEqual(len(self.refused(record)), 1)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.CELL, why="the same frame undimmed")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIn(tuple(self.CELL), game.taps)

    def test_dimming_is_seen_on_dark_targets_too(self):
        """Mean grey 33 and 44: a difference in brightness would miss these."""
        arch = frame(ARCH)
        ref = self.captured(arch, page="archaeology")
        for at in ([450, 157], [375, 1400]):
            for alpha, status in ((1.0, "done"), (0.7, "failed")):
                with self.subTest(at=at, alpha=alpha):
                    shown = cv2.convertScaleAbs(arch, alpha=alpha, beta=0)
                    _job, game, record = self.run_with(
                        [{"type": "goto", "page": "archaeology"},
                         self.tap(capture=ref, at=at, why="a dark target")],
                        frames_list=[arch, shown], state=ARCH)
                    self.assertEqual(record["status"], status, record["error"])
                    self.assertEqual(tuple(at) in game.taps, status == "done")
                    if status == "failed":
                        self.assertIn("times the contrast", record["error"])

    def test_identity_compares_the_tapped_place_with_the_best_other_one(self):
        """The tapped card is a little changed and an untouched copy sits
        elsewhere: the copy must not lend its score to the tapped place."""
        ref = self.captured(self.SECTION)
        shown = self.section.copy()
        x, y = self.CELL
        shown[1101:1161, 586:646] = self.section[y - 30:y + 30, x - 30:x + 30]
        shown[y - 30:y - 14, x - 30:x + 30] = 60
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(capture=ref, at=self.CELL, min_score=0.8, why="the changed card")],
            frames_list=[shown])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertLess(result["score"], 0.95)
        self.assertGreater(result["second"], 0.99)
        self.assertEqual(result["identity"], "position")

    # -- uniqueness, place, marker and stale frames ------------------------
    def test_anchor_not_unique_is_refused_and_unique_anchor_passes(self):
        ref = self.captured(self.SECTION)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.CELL_TILE},
                      why="a card tile that matches its neighbours")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "failed")
        self.assertIn("covered or not unique", record["error"])
        self.assertIn("1.00", record["error"])
        self.assertIn("0.98", record["error"])
        self.assertNotIn(tuple(self.CELL), game.taps)
        self.assertEqual(len(self.refused(record)), 1)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      why="the unique label")],
            frames_list=[self.section])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIn((134, 722), game.taps)

    # -- the anchor's colours (2026-12-27) ---------------------------------
    def test_an_anchor_in_another_row_s_colours_is_refused(self):
        """Uniqueness inverts for a scrolling list: with the framed row
        scrolled out of view, ONE look-alike is left, so the grey search looks
        more confident, not less. The green bar matches the silver one at 0.98
        with 1.03 times its contrast; only the colours say it is another row
        (75.0 > 70)."""
        ref = self.captured(self.bars_view())
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.SILVER},
                      why="the silver bar's card")],
            frames_list=[self.green_view()])
        self.assertEqual(record["status"], "failed")
        for needle in ("anchor: the shape matches", "colours are those of another row",
                       "colour difference 75.0 > 70", "scrolled out of view",
                       "inside the card", "the silver bar's card"):
            self.assertIn(needle, record["error"])
        self.assertNotIn((366, 990), game.taps)       # where the green bar's centre is
        self.assertEqual(len(self.refused(record)), 1)

    def test_an_anchor_within_the_animated_frame_s_drift_is_tapped(self):
        """The band between scroll_until's 45 and TAP_COLOUR's 70: a whole
        card's animated frame differs from itself by up to 54.7 between two
        sightings of the SAME card, measured 52.6 on one real pair whose sprite
        and name regions were byte-identical. 55 must still be tapped; 45, the
        scroll_until limit, would refuse 7 of 110 real anchors.

        The 55 here is CONSTRUCTED, by casting the sprite's channels: no pair
        in tests/data falls between 45 and 70 (gold/rainbow 201, silver/green
        75, the same card across sections 2-9). It pins the band, it does not
        evidence it — the measurement is in the TAP_COLOUR comment."""
        ref = self.captured(self.green_view())
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.SPRITE},
                      why="a card seen again")],
            frames_list=[self.green_view(cast=(55, 0, -55))])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["moved"], [0, 0])
        self.assertGreater(result["colour_diff"], aj.SCROLL_UNTIL_COLOUR)
        self.assertLessEqual(result["colour_diff"], aj.TAP_COLOUR)
        self.assertIn((366, 990), game.taps)
        self.assertTrue(any("colour_diff 55.0" in line for line in self.logged))

    def test_an_anchor_without_a_colour_verdict_is_refused(self):
        """A colour difference that cannot be measured is no verdict, and no
        verdict must refuse rather than pass."""
        ref = self.captured(self.SECTION)
        with mock.patch("core.colour.colour_diff", return_value=None):
            _job, game, record = self.run_with(
                [{"type": "goto", "page": "cards"},
                 self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                          why="the section label")],
                frames_list=[self.section])
        self.assertEqual(record["status"], "failed")
        for needle in ("anchor: the shape matches", "its colours cannot be checked",
                       "no colour verdict", "70", "runs off the edge of the frame",
                       "no verdict is not a pass", "the section label"):
            self.assertIn(needle, record["error"])
        self.assertNotIn((134, 722), game.taps)
        self.assertEqual(len(self.refused(record)), 1)

    def test_a_moved_point_in_a_no_tap_box_is_refused_at_run_time(self):
        ref = self.captured(self.SECTION)
        moved = self.moved_label(638)       # label moved -70 px: at 510 -> 440
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      at=[360, 510], why="moved into the Gild strip")],
            frames_list=[moved])
        self.assertEqual(record["status"], "failed")
        self.assertIn("no-tap box", record["error"])
        self.assertNotIn((360, 440), game.taps)
        self.assertEqual(len(self.refused(record)), 1)
        moved = self.moved_label(408)       # anchor alone: centre 722 -> 422
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      why="anchor-only moved into the Gild strip")],
            frames_list=[moved])
        self.assertEqual(record["status"], "failed")
        self.assertIn("no-tap box", record["error"])
        self.assertNotIn((134, 422), game.taps)
        self.assertEqual(len(self.refused(record)), 1)

    def test_every_tap_form_needs_the_marker_on_the_fresh_frame(self):
        ref = self.captured(self.SECTION)
        alt = frame(ARCH)                   # not the Cards page: no Cards marker
        forms = [
            self.tap(anchor={"capture": ref, "rect": self.ANCHOR}, why="anchor form"),
            self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                     at=self.CELL, why="patch form with anchor"),
            self.tap(capture=ref, at=self.CELL, why="patch form with capture"),
            self.tap(at=[450, 800], why="bare at"),
        ]
        for step in forms:
            with self.subTest(form=step["why"]):
                _job, game, record = self.run_with(
                    [{"type": "goto", "page": "cards"}, step],
                    frames_list=[self.section, alt])
                self.assertEqual(record["status"], "failed")
                self.assertIn("left page 'cards' before the tap", record["error"])
                self.assertEqual(len(self.refused(record)), 1)
                self.assertFalse([tap for tap in game.taps
                                  if tap in ((134, 722), tuple(self.CELL), (450, 800))])

    def test_bare_at_on_the_mine_is_refused(self):
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], why="the mine is not a page")],
            frames_list=[self.section, frame(MINE)])
        self.assertEqual(record["status"], "failed")
        self.assertIn("on the mine", record["error"])
        self.assertNotIn((450, 800), game.taps)
        self.assertEqual(len(self.refused(record)), 1)

    def test_a_tap_never_uses_a_stale_frame(self):
        """The capture step sees SECTION; the fresh frame inside tap is LOW.
        Reusing the earlier frame would tap the old label position."""
        ref = self.captured(self.SECTION)
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "cards"},
             {"type": "capture", "name": "before"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      why="moved after the capture")],
            frames_list=[self.section, self.section, self.low])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["moved"], [0, 240])
        self.assertEqual(result["at"], [134, 962])
        self.assertIn((134, 962), game.taps)

    # -- tap_named template guards (update B) ------------------------------
    def test_tap_named_template_refuses_a_match_in_a_no_tap_box(self):
        entry = dict(screens.PAGES["archaeology"], no_tap=((100, 100, 200, 200),))
        with mock.patch.dict(screens.PAGES, {"archaeology": entry}):
            _job, game, record = self.run_with(
                [{"type": "goto", "page": "archaeology"},
                 {"type": "tap_named", "name": "stats_popup"}])
        self.assertEqual(record["status"], "failed")
        self.assertIn("sits in the no-tap box", record["error"])
        self.assertNotIn((147, 157), game.taps)

    def test_tap_named_template_refuses_when_marker_is_gone(self):
        from core.vision import find_template
        arch = frame(ARCH)
        blank = arch.copy()
        blank[1415:1475, 130:320] = (0, 0, 0)   # the page marker only
        tap = screens.PAGES["archaeology"]["taps"]["stats_popup"]
        self.assertTrue(find_template(blank, tap[1], roi=tap[2], threshold=0.85)["found"])
        _job, game, record = self.run_with(
            [{"type": "goto", "page": "archaeology"},
             {"type": "tap_named", "name": "stats_popup"}],
            frames_list=[arch, blank], state=ARCH)
        self.assertEqual(record["status"], "failed")
        self.assertIn("left page 'archaeology' before the tap", record["error"])
        self.assertNotIn((147, 157), game.taps)

    # -- a stop between the decision and the tap ---------------------------
    def stopped_before_tap(self, steps, game, method, stop):
        """Run `steps`; `stop(run, flag)` acts as soon as `method` returned."""
        flag = {"cancelled": False}
        real = getattr(aj._Run, method)

        def then_stop(run, *args, **kwargs):
            out = real(run, *args, **kwargs)
            stop(run, flag)
            return out

        self.queue(steps)
        with mock.patch.object(aj._Run, method, then_stop):
            return self.run_job(game, cancelled=lambda: flag["cancelled"])

    def test_nothing_is_tapped_after_a_cancel_or_past_the_time_limit(self):
        ref = self.captured(self.section)
        expect = {"changed": [40, 170, 870, 410]}
        cards, arch = {"type": "goto", "page": "cards"}, {"type": "goto", "page": "archaeology"}
        seen = {"type": "tap_seen", "capture": ref, "rect": self.ANCHOR, "why": "seen",
                "expect": expect}
        cases = (
            ("tap", [cards, self.tap(at=[450, 800], expect=expect)], "_expect_ready", (450, 800)),
            ("tap_seen", [cards, seen], "_expect_ready", (134, 722)),
            ("tap_named", [arch, {"type": "tap_named", "name": "idols"}], "_page_marker_found", (525, 1430)),
            ("menu tile", [cards], "_open_menu", None),
            ("menu button", [cards], "found", tuple(screens.MENU_BUTTON)),
        )

        def cancel(_run, flag):
            flag["cancelled"] = True

        def expire(run, _flag):
            run.deadline = 0.0

        for name, steps, method, point in cases:
            for stop, status in ((cancel, "cancelled"), (expire, "failed")):
                with self.subTest(tap=name, stop=stop.__name__):
                    game = (FakeGame() if name == "tap_named"
                            else SwitchGame([self.section], {}))
                    record = self.stopped_before_tap(steps, game, method, stop)
                    self.assertEqual(record["status"], status, record["error"])
                    if point is None:
                        self.assertFalse([t for t in game.taps if abs(t[1] - 550) <= 60], game.taps)
                    else:
                        self.assertNotIn(point, game.taps)

    # -- validation --------------------------------------------------------
    def test_validation_errors_are_named(self):
        anchor = self.ANCHOR
        cases = [
            ("no goto", [self.tap(at=[450, 800])], "needs a `goto` before it"),
            ("unconfirmed page", [{"type": "goto", "page": "pets"},
                                  self.tap(at=[450, 800])], "no marker of its own"),
            ("capture-only page", [{"type": "goto", "page": "prestige"},
                                   self.tap(at=[450, 800])], "no marker of its own"),
            ("missing why", [{"type": "goto", "page": "cards"},
                             {"type": "tap", "at": [450, 800]}], "why"),
            ("anchor and capture", [{"type": "goto", "page": "cards"},
                                    self.tap(anchor={"capture": "c", "rect": anchor},
                                             capture="d")], "top-level `capture`"),
            ("verify without source", [{"type": "goto", "page": "cards"},
                                       self.tap(at=[450, 800],
                                                verify={"rect": [420, 750, 480, 810]})],
             "source capture"),
            ("verify without at", [{"type": "goto", "page": "cards"},
                                   self.tap(anchor={"capture": "c", "rect": anchor},
                                            verify={"rect": self.CELL_TILE})],
             "`verify` needs `at`"),
            ("at outside verify", [{"type": "goto", "page": "cards"},
                                   self.tap(capture="c", at=[450, 800],
                                            verify={"rect": [10, 10, 100, 100]})],
             "must be inside the rectangle"),
            ("unique_margin without anchor",
             [{"type": "goto", "page": "cards"},
              self.tap(capture="c", at=[450, 800], unique_margin=0.02)], "anchor"),
            ("min_score too low", [{"type": "goto", "page": "cards"},
                                   self.tap(at=[450, 800], min_score=0.79)], "0.8 to 1.0"),
            ("min_score too high", [{"type": "goto", "page": "cards"},
                                    self.tap(at=[450, 800], min_score=1.1)], "0.8 to 1.0"),
            ("unique_margin too low",
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": "c", "rect": anchor}, unique_margin=0.009)],
             "0.01 to 0.5"),
            ("unique_margin too high",
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": "c", "rect": anchor}, unique_margin=0.6)],
             "0.01 to 0.5"),
            ("unknown key in tap",
             [{"type": "goto", "page": "cards"},
              self.tap(at=[450, 800], junk=1)], "junk"),
            ("unknown key in anchor",
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": "c", "rect": anchor, "junk": 1})], "junk"),
            ("unknown key in verify",
             [{"type": "goto", "page": "cards"},
              self.tap(capture="c", at=self.CELL,
                       verify={"rect": self.CELL_TILE, "junk": 1})], "junk"),
            ("anchor not an object", [{"type": "goto", "page": "cards"},
                                      {"type": "tap", "anchor": [1, 2, 3, 4],
                                       "why": "x"}], "anchor.*expected an object"),
            ("anchor missing rect", [{"type": "goto", "page": "cards"},
                                     self.tap(anchor={"capture": "c"})],
             "anchor.rect: required"),
            ("anchor missing capture", [{"type": "goto", "page": "cards"},
                                        self.tap(anchor={"rect": anchor})],
             "anchor.capture: required"),
            ("anchor bad capture ref",
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": "../../etc/passwd", "rect": anchor})],
             'expected "<name>"'),
            ("no at or anchor", [{"type": "goto", "page": "cards"},
                                 self.tap(capture="c")], "needs `at` or an `anchor`"),
            ("bare at off screen", [{"type": "goto", "page": "cards"},
                                    self.tap(at=[900, 800])],
             "outside the 900x1600 screen"),
            ("bare at bad type", [{"type": "goto", "page": "cards"},
                                  self.tap(at=[450])], r"expected \[x, y\]"),
            ("verify not an object", [{"type": "goto", "page": "cards"},
                                      {"type": "tap", "capture": "c", "at": self.CELL,
                                       "verify": [1, 2, 3, 4], "why": "x"}],
             "verify.*expected an object"),
            ("verify missing rect", [{"type": "goto", "page": "cards"},
                                     {"type": "tap", "capture": "c", "at": self.CELL,
                                      "verify": {}, "why": "x"}],
             "verify.rect: required"),
            ("anchor rect too small",
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": "c", "rect": [50, 708, 150, 720]})],
             "at least 24x16 px"),
            ("anchor centre in no-tap box",
             [{"type": "goto", "page": "cards"},
              self.tap(anchor={"capture": "c", "rect": [100, 120, 200, 160]})],
             "no-tap box"),
            ("anchor centre in locked body",
             [{"type": "goto", "page": "archaeology"},
              self.tap(anchor={"capture": "c", "rect": [400, 650, 500, 750]})],
             "body of 'archaeology' is locked"),
            ("bare at in no-tap box", [{"type": "goto", "page": "cards"},
                                       self.tap(at=[450, 140])], "no-tap box"),
            ("bare at in locked body",
             [{"type": "goto", "page": "archaeology"},
              self.tap(at=[450, 700])], "body of 'archaeology' is locked"),
        ]
        for label, steps, pattern in cases:
            with self.subTest(case=label):
                with self.assertRaisesRegex(ValueError, pattern):
                    aj.validate({"by": "a", "why": "b", "steps": steps})

    def test_quiet_says_where_a_tap_landed(self):
        import contextlib
        import importlib.util
        import io
        spec = importlib.util.spec_from_file_location(
            "agent_job_cli_tap", Path(__file__).resolve().parent.parent / "tools" / "agent_job.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.print_quiet({"status": "done", "results": [
                {"type": "tap", "at": [116, 1091], "verified": "patch", "identity": "position"},
                {"type": "tap", "at": [450, 800], "verified": "page"},
                {"type": "read_text", "name": "label", "text": "a\nb"}]})
        self.assertEqual(out.getvalue().splitlines(),
                         ["done", "tap\t116,1091 patch position", "tap\t450,800 page", "label\ta | b"])

    def test_a_checked_job_passes_the_check_again(self):
        anchor = {"capture": "c", "rect": self.ANCHOR}
        for step in (self.tap(at=[450, 800]), self.tap(capture="c", at=self.CELL),
                     self.tap(capture="c", at=self.CELL, verify={"rect": self.CELL_TILE}),
                     self.tap(anchor=anchor), self.tap(anchor=anchor, at=self.CELL, unique_margin=0.02)):
            with self.subTest(step=step):
                once = aj.validate({"by": "a", "why": "b", "steps": [{"type": "goto", "page": "cards"}, step]})
                self.assertEqual(aj.validate(once), once)

    def test_threshold_floors_and_max_steps(self):
        job = aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": "c", "rect": self.ANCHOR},
                     at=self.CELL, min_score=0.8, unique_margin=0.01)]})
        step = job["steps"][1]
        self.assertEqual((step["min_score"], step["unique_margin"]), (0.8, 0.01))
        default = aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": "c", "rect": self.ANCHOR})]})["steps"][1]
        self.assertEqual((default["min_score"], default["unique_margin"]),
                         (aj.SEEN_THRESHOLD, aj.SEEN_UNIQUE_MARGIN))
        self.assertEqual(aj.MAX_STEPS, 60)
        aj.validate({"by": "a", "why": "b", "steps": [{"type": "capture"}] * 60})
        with self.assertRaisesRegex(ValueError, "at most 60"):
            aj.validate({"by": "a", "why": "b", "steps": [{"type": "capture"}] * 61})


class TapExpect(JobTestCase):
    """`expect` on tap and tap_seen (docs/AGENT_JOBS_V2.md 4.6)."""

    SECTION = "cards_arch_section.png"
    LOW = "cards_arch_section_low.png"
    LEG2 = "cards_tooltip_leg2_standard.png"
    MYTH2 = "cards_tooltip_myth2_standard.png"
    LEG1 = "cards_tooltip_leg1_polychrome.png"
    TOOLTIP_RECT = [40, 170, 870, 410]
    TOOLTIP_READ = [30, 170, 880, 410]
    ANCHOR = [50, 708, 218, 736]
    ANCHOR_CENTER = [134, 722]
    CELL_A = [116, 851]
    CELL_B = [250, 851]
    POPUP_RECT = [80, 212, 330, 262]

    def setUp(self):
        super().setUp()
        self.section = frame(f"agent_jobs/{self.SECTION}")
        self.low = frame(f"agent_jobs/{self.LOW}")
        self.leg2 = frame(f"agent_jobs/{self.LEG2}")
        self.myth2 = frame(f"agent_jobs/{self.MYTH2}")
        self.leg1 = frame(f"agent_jobs/{self.LEG1}")
        self.arch = frame(ARCH)

    @staticmethod
    def tap(**fields):
        step = {"type": "tap", "why": "a test tap"}
        step.update(fields)
        return step

    @staticmethod
    def expect(**fields):
        out = {"changed": TapExpect.TOOLTIP_RECT}
        out.update(fields)
        return out

    def run_with(self, steps, game):
        self.queue(steps)
        return self.run_job(game)

    def captured(self, image, name="ref"):
        job_id = self.queue([{"type": "goto", "page": "cards"},
                             {"type": "capture", "name": name}])
        record = self.run_job(SwitchGame([image], state=CARDS))
        self.assertEqual(record["status"], "done", record["error"])
        return f"{job_id}/{name}"

    def refused(self, record):
        return [c for c in record["captures"] if c["name"] == "refused"]

    def tap_count(self, game, point):
        return game.taps.count(tuple(point))

    # -- changed / none ----------------------------------------------------
    def test_a_tooltip_appearing_is_changed(self):
        game = SwitchGame([self.section],
                          {(450, 800): {"frames": [self.leg2]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(), why="open the tooltip")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["effect"], "changed")
        self.assertEqual(self.tap_count(game, (450, 800)), 1)
        self.assertEqual(self.refused(record), [])

    def test_a_tooltip_replaced_by_another_is_changed(self):
        game = SwitchGame([self.leg2],
                          {(450, 800): {"frames": [self.myth2]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(),
                      why="the next card's tooltip")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "changed")
        self.assertEqual(self.tap_count(game, (450, 800)), 1)

    def test_a_dropped_tap_fails_with_effect_none_and_is_sent_once(self):
        game = SwitchGame([self.section], {(450, 800): None})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(), why="a dropped tap")],
            game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("the tap had no visible effect in [40, 170, 870, 410] "
                      "within 1.5 s", record["error"])
        self.assertIn("dropped it", record["error"])
        self.assertIn("change shows somewhere else", record["error"])
        self.assertEqual(self.tap_count(game, (450, 800)), 1)
        self.assertEqual(len(record["results"]), 1)
        self.assertEqual(record["results"][0]["effect"], "none")
        refused = self.refused(record)
        self.assertEqual(len(refused), 1)
        self.assertTrue(Path(refused[0]["path"]).is_file())

    def test_the_floor_banner_is_no_effect_below_it(self):
        """A dropped tap while the banner appears: the whole tooltip panel calls
        it a change (why the docs name the part below), that part does not."""
        banner = self.section.copy()
        banner[100:310, 0:340] = frame("agent_jobs/floor_banner_menu_f16.png")
        below = [40, 310, 870, 400]
        for rect, shown, effect in ((self.TOOLTIP_RECT, banner, "changed"), (below, banner, "none"),
                                    (below, self.leg2, "changed")):
            with self.subTest(rect=rect, effect=effect):
                record = self.run_with(
                    [{"type": "goto", "page": "cards"},
                     self.tap(at=[450, 800], expect=self.expect(changed=rect))],
                    SwitchGame([self.section], {(450, 800): {"frames": [shown]}}))
                self.assertEqual(record["results"][0]["effect"], effect)
        self.assertLessEqual(screens.MENU_BANNER[3], below[1])

    def test_a_change_outside_the_region_only_is_none(self):
        after = self.section.copy()
        after[1000:1060, 100:160] = (0, 0, 255)
        game = SwitchGame([self.section],
                          {(450, 800): {"frames": [after]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(),
                      why="something changed elsewhere")],
            game)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["results"][0]["effect"], "none")
        self.assertIn("no visible effect in [40, 170, 870, 410]", record["error"])

    def test_an_animated_region_is_refused_before_the_tap(self):
        game = SwitchGame([self.section, self.section, self.leg2])
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(),
                      why="a region already moving")],
            game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("animated", record["error"])
        self.assertIn("framed tighter", record["error"])
        self.assertEqual(self.tap_count(game, (450, 800)), 0)
        self.assertEqual(record["results"], [])
        self.assertEqual(len(self.refused(record)), 1)

    def test_the_tap_checks_use_the_later_frame(self):
        """The earlier frame is the scrolled list; the later frame has the
        anchor back at its captured place, and is the one the tap checks."""
        ref = self.captured(self.section)
        game = SwitchGame([self.section, self.low, self.section],
                          {(134, 722): {"frames": [self.leg2]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      expect=self.expect(), why="later frame anchor")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["at"], [134, 722])
        self.assertEqual(result["moved"], [0, 0])
        self.assertEqual(result["effect"], "changed")
        self.assertEqual(self.tap_count(game, (134, 722)), 1)
        self.assertEqual(self.tap_count(game, (134, 962)), 0)

    # -- relative ----------------------------------------------------------
    def test_relative_region_follows_the_anchor_and_clamps(self):
        ref = self.captured(self.section)
        after = self.low.copy()
        after[1140:1290, 40:800] = (0, 0, 255)
        game = SwitchGame([self.low],
                          {(134, 962): {"frames": [after]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      expect={"changed": [40, 900, 800, 1050], "relative": True},
                      why="the answer moved with the anchor")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["moved"], [0, 240])
        self.assertEqual(result["at"], [134, 962])
        self.assertEqual(result["effect"], "changed")
        # The same region with 52 % of its shifted area still on screen: the
        # shifted rect is clamped to y 1340-1600 and accepted.
        clamped = self.low.copy()
        clamped[1340:1600, 200:700] = (0, 0, 255)
        game = SwitchGame([self.low],
                          {(134, 962): {"frames": [clamped]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      expect={"changed": [200, 1100, 700, 1600], "relative": True},
                      why="clamped near the bottom")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "changed")

    def test_relative_region_with_less_than_half_on_screen_is_refused(self):
        ref = self.captured(self.section)
        game = SwitchGame([self.low])
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(anchor={"capture": ref, "rect": self.ANCHOR},
                      expect={"changed": [40, 1400, 800, 1560], "relative": True},
                      why="the answer would leave the screen")],
            game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("less than half", record["error"])
        self.assertIn("on screen", record["error"])
        self.assertEqual(self.tap_count(game, (134, 962)), 0)
        self.assertEqual(len(self.refused(record)), 1)

    # -- pacing, settle, no expect ----------------------------------------
    def test_a_tap_without_expect_is_not_checked(self):
        game = SwitchGame([self.section], {(450, 800): None})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], why="no expectation")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "not checked")

    def test_a_slow_change_inside_the_timeout_is_changed(self):
        game = SwitchGame(
            [self.section],
            {(450, 800): {"frames": [self.leg2], "after_polls": 5}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(),
                      why="the tooltip is slow to draw")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "changed")

    def test_settle_waits_for_two_consecutive_equal_frames(self):
        game = SwitchGame(
            [self.section],
            {(450, 800): {"frames": [self.leg2, self.myth2, self.myth2]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(),
                      why="the tooltip is still changing")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "changed")
        # 3 pre-tap frames on Cards (goto confirm, earlier, later), 3 poll
        # frames (leg2 changes it, myth2 differs from leg2, second myth2
        # settles), and 2 frames when the run closes back to the mine.
        self.assertEqual(game.state_screens, 8)

    def test_a_fade_below_the_count_at_every_step_is_changed(self):
        """20 more pixels per frame: never 30 between two frames, 200 in all."""
        fade = []
        for rows in range(1, 11):
            img = self.section.copy()
            img[300:300 + rows, 500:520] = 255 - img[300:300 + rows, 500:520]
            fade.append(img)
        self.assertFalse(any(aj._expect_differs(a, b) for a, b in zip(fade, fade[1:])))
        self.assertTrue(aj._expect_differs(self.section, fade[-1]))
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(), why="a slow fade")],
            SwitchGame([self.section], {(450, 800): {"frames": fade}}))
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "changed")

    def test_a_region_still_moving_at_the_timeout_says_so(self):
        """The tap worked, so the job goes on, but the result carries a warning."""
        ref = self.captured(self.section)
        moving = [self.leg2, self.myth2] * 40
        for step, where in (
                (self.tap(at=[450, 800], expect=self.expect(), why="a tap"), "results"),
                ({"type": "tap_seen", "capture": ref, "rect": self.ANCHOR, "why": "a seen tap",
                  "expect": self.expect()}, "seen_taps")):
            for frames, settled in ((moving, False), ([self.leg2], None)):
                with self.subTest(kind=step["type"], settled=settled):
                    point = (450, 800) if where == "results" else tuple(self.ANCHOR_CENTER)
                    record = self.run_with([{"type": "goto", "page": "cards"}, step],
                                           SwitchGame([self.section], {point: {"frames": frames}}))
                    self.assertEqual(record["status"], "done", record["error"])
                    self.assertEqual(record[where][0]["effect"], "changed")
                    self.assertEqual(record[where][0].get("settled"), settled)

    def test_archaeology_popup_opening_is_the_second_input_class(self):
        game = CountingGame(ARCH, [self.arch, self.arch, self.arch])
        record = self.run_with(
            [{"type": "goto", "page": "archaeology"},
             self.tap(at=[147, 155],
                      expect={"changed": self.POPUP_RECT},
                      why="open the stats popup")],
            game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "changed")
        self.assertEqual(self.tap_count(game, (147, 155)), 1)

    def test_acceptance_a_dropped_second_card_stops_before_reading_the_first_again(self):
        game = SwitchGame([self.section], {
            tuple(self.CELL_A): {"frames": [self.leg2]},
            tuple(self.CELL_B): None,
        })
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=self.CELL_A, expect=self.expect(), why="open card A"),
             {"type": "read_text", "rect": self.TOOLTIP_READ, "name": "card_a"},
             self.tap(at=self.CELL_B, expect=self.expect(), why="open card B"),
             {"type": "read_text", "rect": self.TOOLTIP_READ, "name": "card_b"}],
            game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("no visible effect", record["error"])
        self.assertEqual([r["type"] for r in record["results"]],
                         ["tap", "read_text", "tap"])
        self.assertEqual(record["results"][0]["effect"], "changed")
        self.assertEqual(record["results"][1]["text"], TOOLTIP_TEXT)
        self.assertEqual(record["results"][2]["effect"], "none")
        self.assertEqual(self.tap_count(game, tuple(self.CELL_A)), 1)
        self.assertEqual(self.tap_count(game, tuple(self.CELL_B)), 1)
        self.assertEqual(len(self.refused(record)), 1)

    # -- tap_seen ----------------------------------------------------------
    def test_tap_seen_records_effect_and_keeps_its_keys(self):
        ref = self.captured(self.section)
        changed = SwitchGame([self.section],
                             {(134, 722): {"frames": [self.leg2]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             {"type": "tap_seen", "capture": ref, "rect": self.ANCHOR,
              "at": self.ANCHOR_CENTER, "why": "the section label",
              "expect": self.expect()}],
            changed)
        self.assertEqual(record["status"], "done", record["error"])
        entry = record["seen_taps"][0]
        self.assertEqual(set(entry), {"why", "at", "moved", "score", "effect"})
        self.assertEqual(entry["effect"], "changed")
        self.assertEqual(entry["at"], self.ANCHOR_CENTER)
        unchecked = SwitchGame([self.section])
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             {"type": "tap_seen", "capture": ref, "rect": self.ANCHOR,
              "at": self.ANCHOR_CENTER, "why": "no expectation"}],
            unchecked)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["seen_taps"][0]["effect"], "not checked")

    def test_tap_seen_records_none_and_stops_without_retrying(self):
        ref = self.captured(self.section)
        game = SwitchGame([self.section], {(134, 722): None})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             {"type": "tap_seen", "capture": ref, "rect": self.ANCHOR,
              "at": self.ANCHOR_CENTER, "why": "a dropped tap_seen",
              "expect": self.expect(timeout_s=0.4)}],
            game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("within 0.4 s", record["error"])
        entry = record["seen_taps"][0]
        self.assertEqual(entry["effect"], "none")
        self.assertEqual(set(entry), {"why", "at", "moved", "score", "effect"})
        self.assertEqual(self.tap_count(game, self.ANCHOR_CENTER), 1)
        self.assertEqual(len(self.refused(record)), 1)

    # -- the colour rule and quiet output ----------------------------------
    def next_tier(self):
        """leg2's tooltip with the "1" of leg1's name: neighbours such as rare2
        and rare3 differ in this one digit (103 px, 0.05 % of the tooltip)."""
        img = self.leg2.copy()
        img[208:236, 274:289] = self.leg1[208:236, 304:319]
        return img

    def test_a_tooltip_that_differs_in_one_digit_is_changed(self):
        game = SwitchGame([self.leg2], {(450, 800): {"frames": [self.next_tier()]}})
        record = self.run_with(
            [{"type": "goto", "page": "cards"},
             self.tap(at=[450, 800], expect=self.expect(), why="the next tier")], game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["results"][0]["effect"], "changed")

    def test_a_few_stray_pixels_are_not_a_change(self):
        shown = self.leg2.copy()
        shown[300:304, 500:505] = 255                      # 20 px
        self.assertFalse(aj._expect_differs(self.leg2, shown))
        shown[300:308, 500:505] = 255                      # 40 px
        self.assertTrue(aj._expect_differs(self.leg2, shown))

    def test_a_tap_is_recorded_when_the_time_runs_out_while_waiting(self):
        """The tap was sent, so the result must say so."""
        ref = self.captured(self.section)
        for step, where in (
                (self.tap(at=[450, 800], expect=self.expect(), why="a tap"), "results"),
                ({"type": "tap_seen", "capture": ref, "rect": self.ANCHOR, "why": "a seen tap",
                  "expect": self.expect()}, "seen_taps")):
            with self.subTest(kind=step["type"]):
                with mock.patch.object(aj._Run, "_expect_after", side_effect=aj.JobStop("out of time")):
                    record = self.run_with([{"type": "goto", "page": "cards"}, step], SwitchGame([self.section]))
                self.assertEqual(record["status"], "failed")
                self.assertEqual([r["effect"] for r in record[where]], ["unknown"])

    def test_the_colour_rule_on_the_recorded_frames(self):
        x1, y1, x2, y2 = self.TOOLTIP_RECT

        def crop(img):
            return img[y1:y2, x1:x2]

        self.assertTrue(aj._expect_differs(crop(self.leg2), crop(self.myth2)))
        self.assertTrue(aj._expect_differs(crop(self.leg2), crop(self.leg1)))
        self.assertTrue(aj._expect_differs(crop(self.leg2), crop(self.section)))
        self.assertFalse(aj._expect_differs(crop(self.section), crop(self.low)))
        self.assertFalse(aj._expect_differs(crop(self.leg2), crop(self.leg2)))
        self.assertEqual(aj.EXPECT_CHANNEL_DIFF, 25)
        # Red and green with the same grey value: grey comparison sees nothing.
        import numpy as np
        before = np.zeros((20, 20, 3), dtype=np.uint8)
        before[:, :10] = (0, 0, 255)
        before[:, 10:] = (0, 130, 0)
        after = before.copy()
        after[:, :10] = (0, 130, 0)
        after[:, 10:] = (0, 0, 255)
        self.assertTrue(np.array_equal(cv2.cvtColor(before, cv2.COLOR_BGR2GRAY),
                                       cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)))
        self.assertTrue(aj._expect_differs(before, after))

    def test_quiet_prints_effect_when_checked(self):
        import contextlib
        import importlib.util
        import io
        spec = importlib.util.spec_from_file_location(
            "agent_job_cli_expect", Path(__file__).resolve().parent.parent / "tools" / "agent_job.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.print_quiet({"status": "done", "results": [
                {"type": "tap", "at": [116, 1091], "verified": "patch",
                 "identity": "position", "effect": "changed"},
                {"type": "tap", "at": [450, 800], "verified": "page",
                 "effect": "not checked"},
                {"type": "tap", "at": [450, 800], "verified": "page",
                 "effect": "none"},
                {"type": "tap", "at": [450, 800], "verified": "page",
                 "effect": "changed", "settled": False},
            ]})
        self.assertEqual(out.getvalue().splitlines(),
                         ["done",
                          "tap\t116,1091 patch position effect=changed",
                          "tap\t450,800 page",
                          "tap\t450,800 page effect=none",
                          "tap\t450,800 page effect=changed (still changing)"])

    # -- validation --------------------------------------------------------
    def test_validation_errors_are_named(self):
        base = [{"type": "goto", "page": "cards"}]
        cases = [
            ("expect not an object",
             base + [self.tap(at=[450, 800], expect=[1])],
             "expect: expected an object"),
            ("expect missing changed",
             base + [self.tap(at=[450, 800], expect={"timeout_s": 1})],
             r"expect\.changed: required"),
            ("changed too small",
             base + [self.tap(at=[450, 800], expect={"changed": [1, 1, 5, 5]})],
             "at least 8x8"),
            ("changed too large",
             base + [self.tap(at=[450, 800], expect={"changed": [0, 0, 900, 1000]})],
             "at most 300000"),
            ("changed outside the screen",
             base + [self.tap(at=[450, 800], expect={"changed": [895, 0, 920, 100]})],
             "outside the 900x1600 screen"),
            ("timeout too low",
             base + [self.tap(at=[450, 800],
                              expect={"changed": self.TOOLTIP_RECT, "timeout_s": 0.19})],
             "0.2 to 5.0"),
            ("timeout too high",
             base + [self.tap(at=[450, 800],
                              expect={"changed": self.TOOLTIP_RECT, "timeout_s": 5.1})],
             "0.2 to 5.0"),
            ("timeout not a number",
             base + [self.tap(at=[450, 800],
                              expect={"changed": self.TOOLTIP_RECT, "timeout_s": "1"})],
             "expected a number"),
            ("relative not a boolean",
             base + [self.tap(at=[450, 800],
                              expect={"changed": self.TOOLTIP_RECT, "relative": "yes"})],
             "expected true or false"),
            ("relative without an anchor",
             base + [self.tap(capture="c", at=[450, 800],
                              expect={"changed": self.TOOLTIP_RECT, "relative": True})],
             "only for a `tap` with an `anchor`"),
            ("relative on tap_seen",
             base + [{"type": "tap_seen", "capture": "c", "rect": self.ANCHOR,
                      "at": self.ANCHOR_CENTER, "why": "x",
                      "expect": {"changed": self.TOOLTIP_RECT, "relative": True}}],
             "only for a `tap` with an `anchor`"),
            ("unknown key in expect",
             base + [self.tap(at=[450, 800],
                              expect={"changed": self.TOOLTIP_RECT, "junk": 1})],
             r"unknown key\(s\): junk"),
        ]
        for label, steps, pattern in cases:
            with self.subTest(case=label):
                with self.assertRaisesRegex(ValueError, pattern):
                    aj.validate({"by": "a", "why": "b", "steps": steps})

    def test_expect_defaults_and_regions_only_look(self):
        job = aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "cards"},
            self.tap(at=[450, 800], expect={"changed": self.TOOLTIP_RECT})]})
        self.assertEqual(job["steps"][1]["expect"],
                         {"changed": self.TOOLTIP_RECT, "timeout_s": 1.5, "relative": False})
        job = aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "cards"},
            self.tap(anchor={"capture": "c", "rect": self.ANCHOR},
                     expect={"changed": self.TOOLTIP_RECT, "relative": True})]})
        self.assertTrue(job["steps"][1]["expect"]["relative"])
        job = aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "cards"},
            {"type": "tap_seen", "capture": "c", "rect": self.ANCHOR,
             "at": self.ANCHOR_CENTER, "why": "x",
             "expect": {"changed": self.TOOLTIP_RECT}}]})
        self.assertEqual(job["steps"][1]["expect"]["timeout_s"], 1.5)
        # The watched region may overlap a no-tap box or a locked body: it only looks.
        aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "cards"},
            self.tap(at=[450, 800], expect={"changed": [0, 100, 900, 180]})]})
        aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "archaeology"},
            self.tap(at=[450, 150], expect={"changed": [660, 700, 780, 760]})]})

    def test_expect_timeouts_count_towards_max_s(self):
        with self.assertRaisesRegex(ValueError, "add up to 2.5s, more than max_s 2s"):
            aj.validate({"by": "a", "why": "b", "max_s": 2, "steps": [
                {"type": "goto", "page": "cards"},
                self.tap(at=[450, 800], expect=self.expect()),
                {"type": "wait", "seconds": 1.0}]})
        aj.validate({"by": "a", "why": "b", "max_s": 2.5, "steps": [
            {"type": "goto", "page": "cards"},
            self.tap(at=[450, 800], expect=self.expect()),
            {"type": "wait", "seconds": 1.0}]})
        with self.assertRaisesRegex(ValueError, "add up to 1.5s, more than max_s 1s"):
            aj.validate({"by": "a", "why": "b", "max_s": 1, "steps": [
                {"type": "goto", "page": "cards"},
                {"type": "tap_seen", "capture": "c", "rect": self.ANCHOR,
                 "at": self.ANCHOR_CENTER, "why": "x",
                 "expect": {"changed": self.TOOLTIP_RECT}}]})


class ReadText(JobTestCase):
    def run_frames(self, steps, frames, **io):
        self.queue(steps)
        game = SequenceGame([frame(name) for name in frames])
        with mock.patch("core.digit_reader.read_int", return_value=None):
            record = self.run_job(game, **io)
        return record, game

    def test_reads_the_tooltip_and_keeps_the_crop_with_its_rect(self):
        record, game = self.run_frames(
            [{"type": "read_text", "rect": [30, 170, 880, 410], "name": "tooltip"}],
            [MINE, TOOLTIP, MINE, MINE])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(game.taps, [])                   # the step itself taps nothing
        self.assertEqual(len(record["results"]), 1)
        result = record["results"][0]
        self.assertEqual(set(result),
                         {"step", "type", "name", "text", "worst_score", "unknown",
                          "doubtful", "crop"})
        self.assertEqual(result["step"], 1)
        self.assertEqual(result["type"], "read_text")
        self.assertEqual(result["name"], "tooltip")
        self.assertEqual(result["text"], TOOLTIP_TEXT)
        self.assertEqual(result["unknown"], 0)
        self.assertGreater(result["worst_score"], 0.8)
        self.assertEqual(aj.DOUBTFUL_MARGIN, 0.10)
        self.assertEqual(len(result["doubtful"]), 14)
        for glyph in result["doubtful"]:
            self.assertIn("line", glyph)
            self.assertIsInstance(glyph["line"], int)
            self.assertLess(glyph["margin"], aj.DOUBTFUL_MARGIN)
        self.assertTrue(any(g["char"] == "h" and g["line"] == 0
                            for g in result["doubtful"]))
        self.assertEqual(len(record["captures"]), 1)
        kept = record["captures"][0]
        self.assertEqual(kept["name"], "tooltip")
        self.assertEqual(kept["rect"], [30, 170, 880, 410])
        self.assertEqual(result["crop"], kept["path"])
        crop = Path(kept["path"])
        self.assertTrue(crop.is_file())
        self.assertEqual(cv2.imread(str(crop)).shape[:2], (240, 850))

    def test_a_second_input_class_reads_an_upgrades_row(self):
        record, game = self.run_frames(
            [{"type": "read_text", "rect": [184, 329, 636, 449], "name": "panel"}],
            [MINE, ARCH, MINE, MINE])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(game.taps, [])
        result = record["results"][0]
        self.assertEqual(result["text"], UPGRADES_TEXT)
        self.assertEqual(result["unknown"], 0)
        self.assertEqual([(g["char"], g["line"]) for g in result["doubtful"]],
                         [("h", 1)])
        kept = record["captures"][0]
        self.assertEqual(kept["rect"], [184, 329, 636, 449])
        self.assertEqual(cv2.imread(kept["path"]).shape[:2], (120, 452))

    def test_doubtful_lists_unknowns_and_margins_below_the_constant(self):
        reading = {
            "text": "A?B\nC", "worst_score": 0.4, "unknown": 1, "snapped": True,
            "rect": [10, 10, 100, 50],
            "lines": [
                {"text": "A?B", "font": "large", "worst_score": 0.4,
                 "box": [10, 10, 100, 30], "glyphs": [
                     {"x": 1, "char": "A", "score": 0.9, "best": "A", "second": "B",
                      "second_score": 0.80, "margin": 0.10},
                     {"x": 2, "char": "?", "score": 0.2, "best": "A", "second": "B",
                      "second_score": 0.1, "margin": 0.5},
                     {"x": 3, "char": "B", "score": 0.9, "best": "B", "second": "8",
                      "second_score": 0.81, "margin": 0.09},
                 ]},
                {"text": "C", "font": "large", "worst_score": 0.5,
                 "box": [10, 35, 100, 50], "glyphs": [
                     {"x": 1, "char": "C", "score": 0.5, "best": "C", "second": "G",
                      "second_score": 0.5, "margin": 0.0},
                 ]},
            ]}
        self.queue([{"type": "read_text", "rect": [10, 10, 100, 50], "name": "mock"}])
        game = SequenceGame([frame(MINE)] * 4)
        with mock.patch("core.digit_reader.read_int", return_value=None), \
                mock.patch("core.mono_text.read_text", return_value=reading):
            record = self.run_job(game)
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual(result["text"], "A?B\nC")
        self.assertEqual(result["worst_score"], 0.4)
        self.assertEqual(result["unknown"], 1)
        self.assertEqual([(g["char"], g["line"]) for g in result["doubtful"]],
                         [("?", 0), ("B", 0), ("C", 1)])

    def test_each_read_uses_the_frame_of_its_own_step(self):
        record, game = self.run_frames(
            [{"type": "read_text", "rect": [30, 170, 880, 410], "name": "tooltip"},
             {"type": "read_text", "rect": [184, 329, 636, 449], "name": "panel"}],
            [MINE, TOOLTIP, ARCH, MINE, MINE])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(game.taps, [])
        self.assertEqual([r["step"] for r in record["results"]], [1, 2])
        self.assertEqual([r["text"] for r in record["results"]],
                         [TOOLTIP_TEXT, UPGRADES_TEXT])

    def test_results_are_kept_when_a_later_step_fails(self):
        record, _game = self.run_frames(
            [{"type": "read_text", "rect": [30, 170, 880, 410], "name": "tooltip"},
             {"type": "call_workflow", "target": "stats_export"}],
            [MINE, TOOLTIP, MINE, MINE], call_workflow=lambda target: False)
        self.assertEqual(record["status"], "failed")
        self.assertIn("reader", record["error"])
        self.assertEqual(record["failed_step"], "2 (call_workflow)")
        self.assertEqual([r["name"] for r in record["results"]], ["tooltip"])
        self.assertEqual(record["results"][0]["text"], TOOLTIP_TEXT)
        self.assertEqual(len(record["captures"]), 1)

    def test_a_plain_look_has_empty_results_and_the_old_keys_plus_results(self):
        self.queue([{"type": "goto", "page": "archaeology"}, {"type": "capture"}])
        with mock.patch("core.digit_reader.read_int", return_value=None):
            record = self.run_job(FakeGame())
        self.assertEqual(record["results"], [])
        self.assertEqual(set(record), OLD_RESULT_KEYS | {"results"})
        stored = json.loads((Path(self.tmp.name) / record["id"] / "result.json").read_text())
        self.assertEqual(stored["results"], [])
        self.assertEqual(set(stored), OLD_RESULT_KEYS | {"results"})

    def test_a_yield_retry_clears_captures_results_and_seen_taps(self):
        self.queue([
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "page"},
            {"type": "read_text", "rect": [184, 329, 636, 449], "name": "panel"},
            {"type": "tap_seen", "capture": "page", "rect": [480, 1375, 570, 1425],
             "why": "the Idols tab"},
            {"type": "capture", "name": "after"},
        ])
        calls = {"n": 0}

        def urgent():
            calls["n"] += 1
            return calls["n"] == 5            # after four steps, before the fifth

        with mock.patch("core.digit_reader.read_int", return_value=None):
            first = self.run_job(FakeGame(), urgent=urgent)
        self.assertEqual(first["status"], "queued")
        self.assertEqual(first["attempts"], 1)
        self.assertEqual(first["captures"], [])
        self.assertEqual(first["results"], [])
        self.assertEqual(first["seen_taps"], [])
        with mock.patch("core.digit_reader.read_int", return_value=None):
            done = self.run_job(FakeGame(), urgent=urgent)
        self.assertEqual(done["status"], "done", done["error"])
        self.assertEqual(done["attempts"], 2)
        self.assertEqual([c["name"] for c in done["captures"]],
                         ["page", "panel", "after"])
        self.assertEqual([(r["step"], r["name"]) for r in done["results"]],
                         [(3, "panel")])
        self.assertEqual(len(done["seen_taps"]), 1)


class ReadTextValidation(unittest.TestCase):
    def checked(self, steps):
        return aj.validate({"by": "a", "why": "b", "steps": steps})

    def test_default_name_font_and_no_page_needed(self):
        self.assertIn("read_text", aj.STEP_TYPES)
        step = self.checked([{"type": "read_text", "rect": [10, 10, 100, 50]}])["steps"][0]
        self.assertEqual(step, {"type": "read_text", "rect": [10, 10, 100, 50],
                                "font": "auto", "name": "text"})
        page = self.checked([{"type": "goto", "page": "drones"},
                             {"type": "read_text", "rect": [10, 10, 100, 50]}])
        self.assertEqual(page["steps"][-1]["name"], "drones")
        tab = self.checked([{"type": "goto", "page": "archaeology"},
                            {"type": "tap_named", "name": "idols"},
                            {"type": "read_text", "rect": [10, 10, 100, 50]}])
        self.assertEqual(tab["steps"][-1]["name"], "idols")
        named = self.checked([{"type": "read_text", "rect": [10, 10, 100, 50],
                               "font": "large", "name": "Panel"}])
        self.assertEqual(named["steps"][0]["font"], "large")
        self.assertEqual(named["steps"][0]["name"], "panel")

    def test_allowed_on_an_unconfirmed_page_and_over_a_no_tap_box(self):
        checked = self.checked([
            {"type": "goto", "page": "drones"},
            {"type": "read_text", "rect": [10, 10, 100, 50], "name": "drones_text"},
            {"type": "goto", "page": "archaeology"},
            {"type": "read_text", "rect": [700, 300, 800, 350], "name": "price"},
        ])
        self.assertEqual(checked["steps"][1]["name"], "drones_text")
        self.assertEqual(checked["steps"][3]["rect"], [700, 300, 800, 350])

    def test_bad_rects_and_an_unknown_font_are_refused(self):
        for rect in ([10, 10, 17, 20], [0, 0, 900, 400], [0, 0, 901, 100],
                     [850, 1500, 910, 1550], [10.5, 10, 50, 50],
                     [10, 10, 50], [10, 10, 50, 50.0]):
            with self.assertRaises(ValueError, msg=rect):
                self.checked([{"type": "read_text", "rect": rect}])
        with self.assertRaisesRegex(ValueError, "font"):
            self.checked([{"type": "read_text", "rect": [10, 10, 100, 50],
                           "font": "medium"}])


class CaptureRect(JobTestCase):
    """`capture` with a rect keeps only that part of a fresh frame (4.4)."""

    RECT = [700, 300, 800, 350]          # inside the Archaeology no-tap column

    def run_capture(self, steps, frames=None, state=ARCH):
        self.queue(steps)
        game = CountingGame(state, frames or [frame(ARCH)])
        with mock.patch("core.digit_reader.read_int", return_value=None):
            record = self.run_job(game)
        return record, game

    def test_a_rect_saves_only_that_part_and_records_it(self):
        record, game = self.run_capture([
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "price", "rect": self.RECT}])
        self.assertEqual(record["status"], "done", record["error"])
        kept = record["captures"][0]
        self.assertEqual(kept["name"], "price")
        self.assertEqual(kept["rect"], self.RECT)
        self.assertEqual(cv2.imread(kept["path"]).shape[:2], (50, 100))
        self.assertEqual(game.taps[0], (450, 1508))
        self.assertTrue(any(abs(x - 167) <= 45 and abs(y - 700) <= 45
                            for x, y in game.taps))

    def test_without_a_rect_nothing_changes(self):
        record, _game = self.run_capture([
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "full"}])
        self.assertEqual(record["status"], "done", record["error"])
        kept = record["captures"][0]
        self.assertNotIn("rect", kept)
        self.assertEqual(cv2.imread(kept["path"]).shape[:2], (1600, 900))

    def test_a_capture_may_be_named_by_file_only_with_its_job(self):
        self.assertEqual(aj._capture_ref("1226-1539-fac/05_cards.png", "capture"),
                         "1226-1539-fac/05_cards.png")
        for bad in ("05_cards.png", "1226-1539-fac/cards.png", "1226-1539-fac/05_cards.jpg",
                    "1226-1539-fac/../05_cards.png", "1226-1539-fac/05_...png",
                    "1226-1539-fac/05_a.b.png", "../05_cards.png"):
            with self.subTest(ref=bad), self.assertRaises(ValueError):
                aj._capture_ref(bad, "capture")

    def test_capture_rect_uses_read_rect_limits_and_ignores_no_tap_boxes(self):
        checked = aj.validate({"by": "a", "why": "b", "steps": [
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "price", "rect": self.RECT},
            {"type": "capture", "junk": "ignored"}]})
        self.assertEqual(checked["steps"][1]["rect"], self.RECT)
        self.assertEqual(checked["steps"][2]["name"], "archaeology")
        for rect in ([10, 10, 17, 20], [0, 0, 900, 400], [0, 0, 901, 100],
                     [850, 1500, 910, 1550], [10.5, 10, 50, 50],
                     [10, 10, 50], [10, 10, 50, 50.0]):
            with self.assertRaises(ValueError, msg=rect) as ctx:
                aj.validate({"by": "a", "why": "b", "steps": [
                    {"type": "capture", "rect": rect}]})
            self.assertIn("steps[0].rect", str(ctx.exception))

    def test_a_cropped_capture_is_no_source_frame_and_a_later_full_one_is(self):
        record, game = self.run_capture([
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "part", "rect": self.RECT},
            {"type": "tap_seen", "capture": "part", "rect": [130, 1415, 320, 1475],
             "why": "the tab strip"}])
        self.assertEqual(record["status"], "failed")
        self.assertIn("only the part a read_text or capture step saved", record["error"])
        # The full capture with the same name wins over the earlier crop: the
        # `full_frame` lookup skips crops, as it does for read_text.
        self.queue([
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "same", "rect": self.RECT},
            {"type": "capture", "name": "same"},
            {"type": "tap_seen", "capture": "same", "rect": [130, 1415, 320, 1475],
             "why": "the tab strip"}])
        game = CountingGame(ARCH, [frame(ARCH)])
        with mock.patch("core.digit_reader.read_int", return_value=None):
            record = self.run_job(game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(len(record["seen_taps"]), 1)
        self.assertEqual(len(record["captures"]), 2)
        self.assertIn("rect", record["captures"][0])
        self.assertNotIn("rect", record["captures"][1])


class Gems(JobTestCase):
    def test_the_gem_count_is_recorded_around_the_job(self):
        self.queue([{"type": "capture", "name": "mine"}])
        with mock.patch("core.digit_reader.read_int", side_effect=[155, 155]):
            record = self.run_job(FakeGame())
        self.assertEqual((record["gems_before"], record["gems_after"], record["gems_delta"]),
                         (155, 155, 0))

    def test_a_fall_in_gems_is_shouted_about(self):
        self.queue([{"type": "capture", "name": "mine"}])
        with mock.patch("core.digit_reader.read_int", side_effect=[155, 55]):
            record = self.run_job(FakeGame())
        self.assertEqual(record["gems_delta"], -100)
        self.assertTrue(any("GEMS FELL" in line for line in self.logged))

    def test_a_retry_keeps_the_first_attempts_baseline(self):
        """A job that gave way and ran again must still be measured from the
        count before its first attempt (CodeRabbit, PR #169)."""
        self.queue([{"type": "capture", "name": "mine"}])
        with mock.patch("core.digit_reader.read_int", side_effect=[155, 55]):
            self.run_job(FakeGame(), urgent=lambda: True)     # yields, queued again
        with mock.patch("core.digit_reader.read_int", side_effect=[55]):
            record = self.run_job(FakeGame())
        self.assertEqual((record["gems_before"], record["gems_after"]), (155, 55))
        self.assertEqual(record["gems_delta"], -100)

    def test_gems_are_not_guessed_off_the_mine(self):
        self.queue([{"type": "capture", "name": "mine"}])
        game = FakeGame(start=MAIN_MENU, deaf=True)           # cannot get back to the mine
        with mock.patch("core.digit_reader.read_int", side_effect=[155, 999]):
            record = self.run_job(game)
        self.assertNotEqual(record["ended_on"], "mine")
        self.assertIsNone(record["gems_after"])
        self.assertIsNone(record["gems_delta"])

    def test_an_unreadable_count_is_not_a_delta_of_zero(self):
        self.queue([{"type": "capture", "name": "mine"}])
        with mock.patch("core.digit_reader.read_int", side_effect=[None, 155]):
            record = self.run_job(FakeGame())
        self.assertIsNone(record["gems_delta"])


class Limits(JobTestCase):
    def test_a_failed_scroll_is_not_the_end_of_the_list(self):
        self.queue([{"type": "goto", "page": "archaeology"},
                    {"type": "scroll_capture", "name": "list", "max_frames": 4}])
        game = FakeGame(scroll_frames=[ARCH_BOTTOM, ARCH_BOTTOM])
        calls = []

        def failing(direction, **kwargs):     # the first scroll up does not go out
            calls.append(direction)
            if direction == "up":
                return False
            return game.scroll(direction, **kwargs)

        self.game = game
        with mock.patch("core.scroll.scroll", failing):
            self.logged = []
            aj.run_one(game.io(), self.logged.append)
        record = aj.describe()[-1]
        self.assertEqual(record["status"], "failed")
        self.assertIn("scroll failed", record["error"])
        self.assertFalse(record["captures"][-1].get("end_of_list"))

    def test_a_wait_cannot_outlast_the_jobs_own_limit(self):
        self.queue([{"type": "wait", "seconds": 5}], max_s=5)
        game = FakeGame()
        clock = iter([0.0, 0.0])              # the deadline has passed by the wait
        with mock.patch("time.monotonic", lambda: next(clock, 99.0)):
            self.run_job(game)
        self.assertEqual(game.slept, 0.0)     # nothing is slept away past the deadline

    def test_a_job_whose_waits_cannot_fit_is_refused(self):
        with self.assertRaisesRegex(ValueError, "add up to"):
            aj.validate({"by": "a", "why": "b", "max_s": 2,
                         "steps": [{"type": "wait", "seconds": 5}]})


THUMB_DIR = DATA / "agent_jobs" / "thumb"
CONTRACTS = "contracts/contracts_w2_lit.png"
STATS = "stats_export/stats_top.png"
DIGSITE = "archaeology/digsite_3red.png"


def strip(name):
    """A saved scrollbar strip (x 870-900, full height)."""
    return _decode(THUMB_DIR / f"{name}.png").copy()


def strip_frame(name, base=None, shift=0):
    """A 900x1600 frame with the strip `name` pasted at x 870: on a black
    frame by default, or on the recorded frame `base` so the page marker is
    there. `shift` moves the strip down by that many px (a thumb off its top)."""
    img = frame(base).copy() if base else np.zeros((1600, 900, 3), dtype=np.uint8)
    s = strip(name)
    if shift:
        img[shift:, 870:900] = s[:1600 - shift]
        img[:shift, 870:900] = 0
    else:
        img[:, 870:900] = s
    return img


LIST_MOTION = DATA / "agent_jobs" / "list_motion"
SCAN_BASE = {"cards": CARDS, "contracts": CONTRACTS, "archaeology": ARCH, "stats": STATS}


def list_crop(name):
    """A list-area crop saved from the 2026-12-27 live scans."""
    return _decode(LIST_MOTION / name).copy()


def scan_view(page, strip_name, crop=None, shift=0, strip_shift=0):
    """A full frame of `page` (its recorded base frame, so the page marker is
    there) with the saved scrollbar strip `strip_name` pasted at x 870. The
    list area is the saved list_motion `crop` (None: the frame's own list)
    moved up by `shift` px; `strip_shift` moves the thumb down, for a
    position no saved strip has (an end or a mid position off the strip). A
    page without a scrollbar passes strip_name None."""
    img = frame(SCAN_BASE[page]).copy()
    x1, y1, x2, y2 = aj._list_area(page)
    if crop is not None:
        img[y1:y2, :x2] = list_crop(crop)[:y2 - y1]
    if shift:
        region = img[y1:y2].copy()
        img[y1:y2] = 0
        img[y1:y2 - shift] = region[shift:]
    if strip_name is not None:
        s = strip(strip_name)
        if strip_shift:
            img[strip_shift:, 870:900] = s[:1600 - strip_shift]
            img[:strip_shift, 870:900] = 0
        else:
            img[:, 870:900] = s
    return img


class ThumbGame(FakeGame):
    """A page whose list moves on each drag toward the top. `frames` are the
    views after each drag down, in order, repeating the last; `up_frames` are
    the views the drags up bring after them. `drop` holds the 1-based drag
    numbers down that do nothing (a dropped drag)."""

    def __init__(self, frames, up_frames=(), state=ARCH, drop=(), **kwargs):
        super().__init__(**kwargs)
        self.frames = list(frames)
        self.up_frames = list(up_frames)
        self.state = state
        self.drop = set(drop)
        self.at = 0
        self.up_at = -1
        self.down_drags = 0
        self.drag_kwargs = []
        self.sleeps = []

    def scroll(self, direction, **kwargs):
        self.scrolls.append(direction)
        if direction == "down":
            self.down_drags += 1
            self.drag_kwargs.append(kwargs)
            if self.down_drags not in self.drop and self.at < len(self.frames) - 1:
                self.at += 1
        elif direction == "up" and self.up_at + 1 < len(self.up_frames):
            self.up_at += 1
        return True

    def screen(self):
        if self.name == self.state:
            self.captures += 1
            if self.up_at >= 0:
                return self.up_frames[self.up_at]
            return self.frames[self.at]
        return super().screen()

    def sleep(self, seconds):
        self.sleeps.append(float(seconds))
        super().sleep(seconds)


class Scrollbar(unittest.TestCase):
    """core.scrollbar.thumb on the saved strips (x 870-900, pasted at x 870 of
    a black 900x1600 frame)."""

    def test_a_gap_of_the_allowed_size_is_bridged_and_one_more_row_is_not(self):
        from core import scrollbar
        for gap, thumb in ((scrollbar.THUMB_GAP, (300, 459 + scrollbar.THUMB_GAP)),
                           (scrollbar.THUMB_GAP + 1, (300, 379))):
            with self.subTest(gap=gap):
                img = np.zeros((1600, 900, 3), np.uint8)
                img[300:380, 886:900] = 90
                img[380 + gap:460 + gap, 886:900] = 90
                self.assertEqual(scrollbar.thumb(img, (216, 1360)), thumb)

    def test_each_saved_strip_reads_its_thumb(self):
        cases = [
            ("contracts_top", "contracts", (445, 662)),
            ("contracts_mid", "contracts", (718, 969)),
            ("contracts_end", "contracts", (1180, 1377)),
            ("cards_top", "cards", (540, 779)),
            ("cards_mid", "cards", (832, 1071)),
            ("cards_end", "cards", (1145, 1359)),
            ("challenges_top", "challenges", (216, 364)),
            ("upgrades_top", "archaeology", (216, 342)),
            ("upgrades_mid", "archaeology", (457, 586)),
            ("idols_top", "archaeology", (497, 776)),
            ("idols_mid", "archaeology", (668, 947)),
        ]
        for name, page, expected in cases:
            with self.subTest(strip=name):
                self.assertEqual(scrollbar.thumb(strip_frame(name), screens.get(page)["track"]),
                                 expected)

    def test_the_digsite_tab_has_no_thumb(self):
        self.assertIsNone(scrollbar.thumb(strip_frame("digsite_none"),
                                          screens.get("archaeology")["track"]))

    def test_none_for_a_missing_non_colour_or_too_small_image(self):
        track = screens.get("archaeology")["track"]
        good = strip_frame("upgrades_top")
        self.assertIsNone(scrollbar.thumb(None, track))
        self.assertIsNone(scrollbar.thumb(cv2.cvtColor(good, cv2.COLOR_BGR2GRAY), track))
        self.assertIsNone(scrollbar.thumb(cv2.cvtColor(good, cv2.COLOR_BGR2BGRA), track))
        self.assertIsNone(scrollbar.thumb(good[:300], track))       # shorter than the track
        self.assertIsNone(scrollbar.thumb(good[:, :890], track))    # no thumb columns
        self.assertIsNone(scrollbar.thumb(good, None))

    def test_a_bright_strip_with_no_contrast_is_no_thumb(self):
        # The thumb is translucent: a uniformly bright strip is not one.
        img = np.zeros((1600, 900, 3), dtype=np.uint8)
        img[:, 870:900] = 120
        self.assertIsNone(scrollbar.thumb(img, screens.get("archaeology")["track"]))

    def test_a_gap_inside_the_thumb_is_bridged_up_to_the_limit(self):
        track = screens.get("archaeology")["track"]
        img = strip_frame("upgrades_top")
        img[270:278, 870:900] = 0          # an 8 px gap: bridged
        self.assertEqual(scrollbar.thumb(img, track), (216, 342))
        img = strip_frame("upgrades_top")
        img[270:283, 870:900] = 0          # a 13 px gap: not bridged
        self.assertEqual(scrollbar.thumb(img, track), (283, 342))

    def test_a_short_bright_run_is_not_a_thumb(self):
        img = strip_frame("upgrades_top")
        img[216:342, 870:900] = 0
        img[600:630, 870:900] = strip("upgrades_top")[250:280]   # 30 px of thumb
        self.assertIsNone(scrollbar.thumb(img, screens.get("archaeology")["track"]))


class ThumbExpected(unittest.TestCase):
    """features.agent_jobs._thumb_expected: the scrollbar's hint to list_motion,
    from the thumb tops of two frames and the page's px_per_thumb."""

    def test_only_cards_has_a_ratio(self):
        self.assertEqual(screens.get("cards")["px_per_thumb"], 6.5)
        self.assertEqual(sorted(name for name, page in screens.PAGES.items()
                                if page["px_per_thumb"] is not None), ["cards"])

    def test_the_thumb_tops_and_the_ratio_give_the_distance(self):
        before = strip_frame("cards_top")
        after = strip_frame("cards_top", shift=77)
        self.assertEqual(aj._thumb_expected(before, after, "cards", "bottom"), 77 * 6.5)
        self.assertEqual(aj._thumb_expected(before, after, "cards", "top"), -77 * 6.5)
        self.assertEqual(aj._thumb_expected(after, before, "cards", "top"), 77 * 6.5)
        self.assertEqual(aj._thumb_expected(before, before, "cards", "bottom"), 0)

    def test_none_without_a_ratio_a_track_or_a_thumb(self):
        before = strip_frame("cards_top")
        after = strip_frame("cards_top", shift=77)
        for changes, one, other in (
                ({"px_per_thumb": None}, before, after),
                ({"track": None}, before, after),
                ({"px_per_thumb": None, "track": None}, before, after),
                ({}, before, np.zeros_like(before))):
            with self.subTest(changes=changes):
                entry = {**screens.get("cards"), **changes}
                with mock.patch.dict(screens.PAGES, {"test_thumb": entry}):
                    self.assertIsNone(aj._thumb_expected(one, other, "test_thumb", "bottom"))
        # A page with a track but no measured ratio (the real one).
        self.assertIsNone(aj._thumb_expected(strip_frame("upgrades_top"),
                                             strip_frame("upgrades_mid"),
                                             "archaeology", "bottom"))


class ScrollTop(JobTestCase):
    """`scroll_top` and the start of `scroll_capture` (docs/AGENT_JOBS_V2.md
    4.5): the scrollbar thumb decides the top, not a count of drags."""

    def run_top(self, game, steps=None, **io):
        self.queue(steps or [{"type": "goto", "page": "archaeology"},
                             {"type": "scroll_top"}])
        return self.run_job(game, **io)

    def test_a_list_already_at_the_top_takes_one_drag(self):
        top = strip_frame("upgrades_top", ARCH)
        game = ThumbGame([top, top])
        result = self.run_top(game)["results"][0]
        self.assertEqual((result["at_top"], result["drags"], game.down_drags), (True, 1, 1))

    def test_no_thumb_and_a_moving_mine_stops_after_the_blind_drags(self):
        """Every view differs, as with the mine behind the list."""
        views = []
        for n in range(20):
            img = strip_frame("digsite_none", ARCH)
            img[300:1300, 100:800] = 40 if n % 2 else 200
            views.append(img)
        game = ThumbGame(views)
        result = self.run_top(game)["results"][0]
        # 6 for the step, 6 more for the restore at the teardown, which cannot
        # confirm a top either (the page is unreadable in the same way).
        self.assertEqual((result["at_top"], result["why"], game.down_drags), (None, "no scrollbar", 12))

    def test_a_marker_under_the_floor_banner_is_looked_at_again(self):
        top = strip_frame("contracts_top", CONTRACTS)
        hidden = top.copy()
        hidden[100:310, 0:340] = frame("agent_jobs/floor_banner_menu_f16.png")
        for gone, status in ((3, "done"), (400, "failed")):
            with self.subTest(frames_hidden=gone):
                game = ThumbGame([top, top], state=CONTRACTS)
                game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (667, 932)): CONTRACTS}
                real, left = game.screen, [gone]

                def screen():
                    img = real()
                    if game.name == CONTRACTS and game.down_drags and left[0]:
                        left[0] -= 1
                        return hidden
                    return img

                game.screen = screen
                record = self.run_top(game, [{"type": "goto", "page": "contracts"}, {"type": "scroll_top"}])
                self.assertEqual(record["status"], status, record["error"])

    def test_scroll_top_stops_when_the_page_closes_before_the_next_drag(self):
        """The `scroll_top` step carries the same per-drag page guard as the
        restore. Cards here: the page closes after the first drag's frame was
        read, so the guard's own frame BEFORE the second drag finds it gone.
        The capture count targets that guard: a fixture that lands on
        `_list_frame` after a drag proves nothing about it (that reader
        already sees a missing marker and reports "left page")."""
        mid, top = strip_frame("cards_mid", CARDS), strip_frame("cards_top", CARDS)
        dark = np.full((1600, 900, 3), 40, np.uint8)

        class ClosingGame(ThumbGame):
            def __init__(game, close_at, **kw):
                super().__init__(**kw)
                game.close_at = close_at
                game.on_page = 0

            def screen(game):
                if game.name == CARDS:
                    game.on_page += 1
                    if game.on_page >= game.close_at:
                        game.captures += 1
                        return dark
                return super().screen()

        # cards frames: goto confirm 1, _list_frame 2, guard before drag 1 is
        # 3, the frame after drag 1 is 4, the guard before drag 2 is 5.
        game = ClosingGame(5, frames=[mid, top, top], state=CARDS)
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": None), \
                mock.patch.object(aj, "SCROLL_MARKER_S", 0.2):
            record = self.run_top(game, [{"type": "goto", "page": "cards"},
                                         {"type": "scroll_top"}])
        self.assertEqual(game.scrolls, ["down"])       # one drag, not the second
        self.assertEqual(record["status"], "failed")
        self.assertEqual(
            record["error"],
            "the page 'cards' closed while scrolling to the top after 1 drag(s)")
        self.assertEqual(record["results"], [])        # the step never answered
        self.assertEqual(record["dragged"], ["cards"])

    def test_scroll_top_on_a_page_with_no_marker_stops_when_it_closes(self):
        """The other input class: a page with no marker (Workshop) is held up
        by ui_nav.where alone. Without the guard the step drags blind on the
        blank screen (three drags before its still-view rule ends it); with
        it, one drag and the closed-page JobStop."""
        shop = "targets/workshop_page.png"
        dark = np.full((1600, 900, 3), 40, np.uint8)

        class ClosingWorkshop(FakeGame):
            def __init__(game):
                super().__init__()
                game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (333, 400)): shop}
                game.PLACES = {**FakeGame.PLACES, shop: "workshop"}
                game.closed = False

            def scroll(game, direction, **kwargs):
                game.scrolls.append(direction)
                game.closed = True            # the page closes on the first drag
                return True

            def screen(game):
                game.captures += 1
                return dark if game.closed else frame(game.name)

        game = ClosingWorkshop()
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": None), \
                mock.patch.object(aj, "SCROLL_MARKER_S", 0.2):
            record = self.run_top(game, [{"type": "goto", "page": "workshop"},
                                         {"type": "scroll_top"}])
        self.assertEqual(game.scrolls, ["down"])
        self.assertEqual(record["status"], "failed")
        self.assertEqual(
            record["error"],
            "the page 'workshop' closed while scrolling to the top after 1 drag(s)")
        self.assertEqual(record["dragged"], ["workshop"])

    def test_a_scan_ends_at_the_bottom_though_the_mine_moves(self):
        """Job 1226-2337-p23 took the last view three times. A thumb that stays
        in the middle is a dropped drag, not the end. Here so much of the view
        changes that nothing proves the list stood still, so the last view is
        kept once more; real ones read as 0 px (that job's frames did)."""
        def view(name, shade):
            img = strip_frame(name, CARDS)
            img[500:1350, 100:800] = shade
            return img
        top = strip_frame("cards_top", CARDS)
        for name, frames, ended in (("cards_end", 3, True), ("cards_mid", 2, False)):
            with self.subTest(thumb=name):
                game = ThumbGame([top], up_frames=[view(name, 40 + 150 * (n % 2)) for n in range(6)],
                                 state=CARDS)
                self.queue([{"type": "goto", "page": "cards"},
                            {"type": "scroll_capture", "name": "list", "max_frames": 4}])
                captures = self.run_job(game)["captures"]
                self.assertEqual(captures[-1]["end_of_list"], ended)
                self.assertEqual(len(captures), frames)

    def test_what_a_drag_did(self):
        mid, end = strip_frame("cards_mid", CARDS), strip_frame("cards_end", CARDS)
        track = (494, 1360)
        self.assertEqual([aj._list_state(a, b, t) for a, b, t in (
            (mid, mid, track), (end, end, track), (mid, end, track), (mid, mid, None))],
            ["still", "end", "moved", "end"])          # no scrollbar known: as before
        hidden = frame(CARDS)
        hidden[:, 870:900] = 0                         # a thumb that cannot be read
        moved = hidden.copy()
        moved[500:1300, 100:800] = 255 - moved[500:1300, 100:800]
        self.assertEqual([aj._list_state(a, b, track) for a, b in (
            (hidden, hidden), (hidden, moved))], ["still", "moved"])

    def test_an_upgrades_thumb_at_the_idols_top_is_not_a_top(self):
        mid = strip_frame("upgrades_mid", ARCH, shift=497 - 457)
        game = ThumbGame([mid, mid])
        result = self.run_top(game)["results"][0]
        self.assertEqual((result["at_top"], result["why"], result["thumb"][0]), (False, "not moving", 497))

    def test_dropped_drags_in_a_scan_are_tried_again(self):
        """Two of them, not in a row: the count starts again after a move."""
        near, mid, end = (strip_frame(n, CARDS) for n in ("cards_top", "cards_mid", "cards_end"))
        game = ThumbGame([near], up_frames=[near, mid, mid, end, end], state=CARDS)
        self.queue([{"type": "goto", "page": "cards"},
                    {"type": "scroll_capture", "name": "list", "max_frames": 6}])
        captures = self.run_job(game)["captures"]
        self.assertEqual([c["name"] for c in captures], ["list-1", "list-2", "list-3"])
        self.assertTrue(captures[-1]["end_of_list"])

    def test_the_thumb_at_the_top_confirms_with_one_more_drag(self):
        mid, top = strip_frame("upgrades_mid", ARCH), strip_frame("upgrades_top", ARCH)
        game = ThumbGame([mid, top, top])
        record = self.run_top(game)
        self.assertEqual(record["status"], "done")
        self.assertEqual(record["results"], [
            {"type": "scroll_top", "step": 2, "at_top": True, "why": "thumb",
             "drags": 2, "thumb": [216, 342]}])
        self.assertEqual(game.down_drags, 2)          # one drag and one confirming drag
        self.assertEqual(game.drag_kwargs[0], {"area": screens.get("archaeology")["scroll"],
                                               "distance": 1000, "duration_ms": 900})
        self.assertEqual(game.sleeps.count(0.6), 2)   # the settle wait after each drag

    def test_a_list_that_takes_several_drags_reaches_the_top(self):
        mid, top = strip_frame("upgrades_mid", ARCH), strip_frame("upgrades_top", ARCH)
        game = ThumbGame([mid, mid, top, top])
        record = self.run_top(game)
        self.assertEqual(record["status"], "done")
        self.assertEqual(record["results"][0]["drags"], 3)
        self.assertEqual(record["results"][0]["thumb"], [216, 342])
        self.assertTrue(record["results"][0]["at_top"])

    def test_the_idols_tab_top_is_the_second_list_top(self):
        mid, top = strip_frame("idols_mid", ARCH), strip_frame("idols_top", ARCH)
        game = ThumbGame([mid, top, top])
        record = self.run_top(game)
        self.assertEqual(record["status"], "done")
        self.assertEqual(record["results"][0]["at_top"], True)
        self.assertEqual(record["results"][0]["thumb"], [497, 776])

    def test_contracts_thumb_is_not_the_page_header(self):
        # upgrade_rows.scroll_thumb reads the Contracts page header as the bar
        # and answers "at the top" everywhere; the page's own track does not.
        for name, thumb in (("contracts_mid", [718, 969]), ("contracts_end", [1180, 1377])):
            with self.subTest(strip=name):
                view = strip_frame(name, CONTRACTS)
                game = ThumbGame([view, view], state=CONTRACTS)
                game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (667, 932)): CONTRACTS}
                record = self.run_top(game, [{"type": "goto", "page": "contracts"},
                                             {"type": "scroll_top"}])
                self.assertEqual(record["status"], "failed")
                result = record["results"][0]
                self.assertEqual((result["at_top"], result["why"], result["thumb"]),
                                 (False, "not moving", thumb))
                self.assertEqual(result["drags"], 3)

    def test_the_cards_top_is_where_the_bar_stops_not_the_list_edge(self):
        """Job 1227-0111-cb7: 16 drags at the top of Cards, never confirmed."""
        end, mid, top = (strip_frame(n, CARDS) for n in ("cards_end", "cards_mid", "cards_top"))
        game = ThumbGame([end, mid, top, top], state=CARDS)
        result = self.run_top(game, [{"type": "goto", "page": "cards"}, {"type": "scroll_top"}])["results"][0]
        self.assertEqual((result["at_top"], result["thumb"], result["drags"]), (True, [540, 779], 3))

    def test_a_bar_that_creeps_to_the_top_gets_its_confirming_drag(self):
        views = [strip_frame("upgrades_top", ARCH, shift=n) for n in (9, 8, 7, 6, 6)]   # tops 222 to 219
        result = self.run_top(ThumbGame(views))["results"][0]
        self.assertEqual((result["at_top"], result["thumb"][0], result["drags"]), (True, 219, 4))

    def test_an_unreadable_bar_starts_the_count_of_still_drags_again(self):
        mid, top = strip_frame("upgrades_mid", ARCH), strip_frame("upgrades_top", ARCH)
        blind = strip_frame("digsite_none", ARCH)
        result = self.run_top(ThumbGame([mid, mid, mid, blind, mid, top, top]))["results"][0]
        self.assertEqual((result["at_top"], result["drags"]), (True, 6))

    def test_a_list_that_keeps_moving_ends_at_the_drag_limit(self):
        views = [strip_frame("upgrades_mid", ARCH, shift=300 - 10 * n) for n in range(25)]
        result = self.run_top(ThumbGame(views))["results"][0]
        self.assertEqual((result["at_top"], result["why"], result["drags"]), (False, "drag limit", 16))

    def test_near_top_is_refused(self):
        near = strip_frame("cards_top", CARDS, shift=40)
        game = ThumbGame([near, near], state=CARDS)
        record = self.run_top(game, [{"type": "goto", "page": "cards"},
                                     {"type": "scroll_top"}])
        self.assertEqual(record["status"], "failed")
        result = record["results"][0]
        self.assertEqual((result["at_top"], result["why"], result["drags"], result["thumb"]),
                         (False, "not moving", 3, [580, 819]))

    def test_the_edge_tolerance_is_three_pixels(self):
        # The strip's thumb starts 3 px above the track (216, 1360), so a shift
        # of 6 puts its visible top at 219 (3 px) and 7 at 220 (4 px).
        for shift, at_top in ((6, True), (7, False)):
            with self.subTest(shift=shift):
                view = strip_frame("upgrades_top", ARCH, shift=shift)
                game = ThumbGame([view, view, view])
                record = self.run_top(game)
                result = record["results"][0]
                self.assertEqual(result["at_top"], at_top)
                self.assertEqual(result["thumb"], [216 + shift - 3, 342 + shift])
                self.assertEqual(record["status"], "done" if at_top else "failed")

    def test_the_confirming_drag_starts_at_the_first_at_top_frame(self):
        # Shift 7 puts the thumb 4 px below its top, shift 6 puts it 3 px
        # below: the confirming drag must come after the frame that is at the
        # top, not before it (both ends move 1 px).
        off = strip_frame("upgrades_top", ARCH, shift=7)     # (220, 349): 4 px off
        on = strip_frame("upgrades_top", ARCH, shift=6)      # (219, 348): within 3 px
        game = ThumbGame([off, off, on, on])
        record = self.run_top(game)
        self.assertEqual(record["status"], "done")
        result = record["results"][0]
        self.assertEqual((result["at_top"], result["drags"], result["thumb"]),
                         (True, 3, [219, 348]))

    def test_a_clipped_thumb_whose_bottom_still_moves_is_not_the_top(self):
        # At the top edge the bar is clipped: its top sits at the edge while
        # its bottom still moves. Only a drag that leaves both ends still
        # confirms the top.
        first = strip_frame("upgrades_top", ARCH)          # (216, 342)
        moving = strip_frame("challenges_top", ARCH)       # (216, 364): same top, lower bottom
        mid = strip_frame("upgrades_mid", ARCH)
        game = ThumbGame([mid, first, moving, first, first])
        record = self.run_top(game)
        self.assertEqual(record["status"], "done")
        result = record["results"][0]
        self.assertEqual((result["at_top"], result["drags"], result["thumb"]),
                         (True, 4, [216, 342]))

    def test_one_dropped_drag_does_not_stop_the_scroll_to_the_top(self):
        mid, top = strip_frame("upgrades_mid", ARCH), strip_frame("upgrades_top", ARCH)
        game = ThumbGame([mid, top, top], drop={1})
        record = self.run_top(game)
        self.assertEqual(record["status"], "done")
        result = record["results"][0]
        self.assertEqual((result["at_top"], result["drags"], result["thumb"]),
                         (True, 3, [216, 342]))

    def test_one_dropped_drag_is_one_still_view_without_a_thumb(self):
        a, b = frame(STATS), frame("stats_export/stats_bottom.png")
        game = ThumbGame([a, b, b, b], state=STATS, drop={1})
        game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (167, 1200)): STATS}
        record = self.run_top(game, [{"type": "goto", "page": "stats"},
                                     {"type": "scroll_top"}])
        self.assertEqual(record["status"], "failed")
        result = record["results"][0]
        self.assertEqual((result["at_top"], result["why"], result["drags"], result["thumb"]),
                         (None, "no scrollbar", 4, None))

    def test_a_page_without_a_track_stops_after_two_still_views(self):
        view = frame(STATS)
        game = ThumbGame([view, view], state=STATS)
        game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (167, 1200)): STATS}
        record = self.run_top(game, [{"type": "goto", "page": "stats"},
                                     {"type": "scroll_top"}])
        self.assertEqual(record["status"], "failed")
        result = record["results"][0]
        self.assertEqual((result["at_top"], result["why"], result["drags"], result["thumb"]),
                         (None, "no scrollbar", 2, None))
        self.assertIn("no scrollbar", record["error"])

    def test_the_digsite_tab_has_no_list(self):
        view = strip_frame("digsite_none", DIGSITE)
        game = ThumbGame([view], state=ARCH)
        game.BUTTONS = {**FakeGame.BUTTONS, ("archaeology", (225, 1430)): ARCH}
        record = self.run_top(game, [{"type": "goto", "page": "archaeology"},
                                     {"type": "tap_named", "name": "digsite"},
                                     {"type": "scroll_top"}])
        self.assertEqual(record["status"], "failed")
        result = record["results"][0]
        self.assertEqual((result["at_top"], result["why"], result["drags"], result["thumb"]),
                         (None, "no scrollbar", 2, None))

    def test_a_failed_scroll_stops_the_job(self):
        mid = strip_frame("upgrades_mid", ARCH)
        game = ThumbGame([mid, mid])
        self.game = game
        with mock.patch("core.scroll.scroll", lambda direction, **kw: False):
            record = self.run_top(game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("scroll failed", record["error"])
        self.assertEqual(record["results"], [])

    def test_cancel_before_the_next_drag(self):
        mid = strip_frame("upgrades_mid", ARCH)
        game = ThumbGame([mid, mid])
        record = self.run_top(game, cancelled=lambda: game.down_drags >= 1)
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(game.down_drags, 1)
        self.assertEqual(record["results"], [])

    def test_the_page_marker_is_rechecked_on_each_frame(self):
        mid = strip_frame("upgrades_mid", ARCH)
        game = ThumbGame([mid, mid, frame(MINE)])
        record = self.run_top(game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("left page 'archaeology'", record["error"])
        self.assertEqual(game.down_drags, 2)          # no drag after the marker was lost
        self.assertEqual(record["results"], [])

    def test_scroll_top_stops_the_job_when_the_top_is_not_confirmed(self):
        mid = strip_frame("upgrades_mid", ARCH)
        game = ThumbGame([mid, mid])
        record = self.run_top(game, [{"type": "goto", "page": "archaeology"},
                                     {"type": "scroll_top"},
                                     {"type": "capture"}])
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["failed_step"], "2 (scroll_top)")
        self.assertIn("not moving", record["error"])
        self.assertEqual(record["captures"], [])      # the capture after it never ran
        self.assertEqual(record["results"][0]["at_top"], False)

    def test_the_same_keys_in_every_outcome(self):
        mid, top = strip_frame("upgrades_mid", ARCH), strip_frame("upgrades_top", ARCH)
        near = strip_frame("cards_top", CARDS, shift=40)
        stats = frame(STATS)
        cases = [
            ("true", ThumbGame([top, top, top]), None, True),
            ("false", ThumbGame([near, near], state=CARDS), "cards", False),
            ("null", ThumbGame([stats, stats], state=STATS), "stats", None),
        ]
        for label, game, page, at_top in cases:
            with self.subTest(outcome=label):
                if page == "cards":
                    steps = [{"type": "goto", "page": "cards"}, {"type": "scroll_top"}]
                elif page == "stats":
                    game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (167, 1200)): STATS}
                    steps = [{"type": "goto", "page": "stats"}, {"type": "scroll_top"}]
                else:
                    steps = [{"type": "goto", "page": "archaeology"}, {"type": "scroll_top"}]
                record = self.run_top(game, steps)
                result = record["results"][0]
                self.assertEqual(set(result), {"type", "step", "at_top", "why", "drags", "thumb"})
                self.assertIs(result["at_top"], at_top)
                self.assertIsInstance(result["why"], str)
                self.assertIsInstance(result["drags"], int)
                self.assertTrue(result["thumb"] is None
                                or (len(result["thumb"]) == 2
                                    and all(isinstance(v, int) for v in result["thumb"])))

    def test_scroll_capture_unconfirmed_still_captures_and_says_so(self):
        near = strip_frame("cards_top", ARCH)      # thumb 540: not a list top
        below = strip_frame("upgrades_mid", ARCH)      # the list scrolled on from there
        game = ThumbGame([near, near], up_frames=[below, below])
        record = self.run_top(game, [{"type": "goto", "page": "archaeology"},
                                     {"type": "scroll_capture", "name": "list",
                                      "max_frames": 4}])
        self.assertEqual(record["status"], "done")
        self.assertEqual([c["name"] for c in record["captures"]], ["list-1", "list-2"])
        self.assertIs(record["captures"][0]["from_top"], False)
        self.assertNotIn("from_top", record["captures"][1])
        self.assertFalse(record["captures"][-1]["end_of_list"])   # the thumb is in the middle
        self.assertTrue(any("from_top false" in line for line in self.logged), self.logged)

    def test_scroll_capture_without_a_scrollbar_says_from_top_is_null(self):
        view = frame(STATS)
        game = ThumbGame([view, view], state=STATS)
        game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (167, 1200)): STATS}
        record = self.run_top(game, [{"type": "goto", "page": "stats"},
                                     {"type": "scroll_capture", "name": "list",
                                      "max_frames": 3}])
        self.assertEqual(record["status"], "done")
        self.assertIs(record["captures"][0]["from_top"], None)
        self.assertTrue(any("from_top null" in line for line in self.logged), self.logged)

    def test_scroll_capture_at_the_top_counts_one_confirming_drag(self):
        top = strip_frame("upgrades_top", ARCH)
        game = ThumbGame([top, top, top])
        record = self.run_top(game, [{"type": "goto", "page": "archaeology"},
                                     {"type": "scroll_capture", "name": "list",
                                      "max_frames": 2}])
        self.assertEqual(record["status"], "done")
        # not the old six fast drags: one down for the scan's look at the top,
        # and one confirming the restore that the scan's own drag needed.
        self.assertEqual(game.down_drags, 2)
        self.assertIs(record["captures"][0]["from_top"], True)
        self.assertTrue(any("from_top true" in line for line in self.logged), self.logged)
        self.assertTrue(any("list restore: archaeology at_top true" in line
                            for line in self.logged), self.logged)

    def test_a_challenges_thumb_at_the_top_confirms_on_an_unconfirmed_page(self):
        view = strip_frame("challenges_top", CARDS)     # a menu page frame, no marker needed
        game = ThumbGame([view, view, view], state="challenges/frame")
        game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (667, 400)): "challenges/frame"}
        record = self.run_top(game, [{"type": "goto", "page": "challenges"},
                                     {"type": "scroll_top"}])
        self.assertEqual(record["status"], "done")
        self.assertEqual(record["results"][0]["at_top"], True)
        self.assertEqual(record["results"][0]["thumb"], [216, 364])


class ListRestore(JobTestCase):
    """A job that dragged a list puts it back at its top before it ends
    (docs/AGENT_JOBS_V2.md 9). The top is the target, not the offset the job
    found; a job that never dragged drags nothing at the teardown."""

    def views(self):
        return [strip_frame(name, CARDS) for name in ("cards_top", "cards_mid", "cards_end")]

    def slider(self, views, at=0):
        """A list that keeps its place: a drag steps one view either way, so a
        restore meets the views the scan passed on its way down."""
        class SliderGame(ThumbGame):
            def scroll(game, direction, **kwargs):
                game.scrolls.append(direction)
                game.at = min(max(game.at + (1 if direction == "up" else -1), 0),
                              len(game.frames) - 1)
                return True
        game = SliderGame(views, state=CARDS)
        game.at = at
        return game

    def scan(self, game, steps=None, **io):
        self.queue(steps or [{"type": "goto", "page": "cards"},
                             {"type": "scroll_capture", "name": "list", "max_frames": 3}])
        return self.run_job(game, **io)

    def banner_slider(self, views, at=1, after=5, hidden=1, delay=1):
        """A MARKED page (cards) whose page marker is covered for `hidden`
        captures, starting `delay` captures after scroll number `after`. That
        is the new-floor banner: it sits over the page marker for about a
        second, which is why `_list_frame` polls instead of calling the page
        gone. Only the marker's own ROI is blanked, so `ui_nav.where` still
        reads a menu page -- the page never closed, it was briefly unreadable.

        `delay` matters: `_scroll_to_top` reads a frame AFTER each drag
        (`_list_frame`, which polls) and the guard reads its own frame BEFORE
        the next one. A banner arriving with the post-drag frame is polled away
        by `_list_frame` and never reaches the guard; one capture later it
        lands on the guard, which is the frame this is about."""
        x1, y1, x2, y2 = screens.get("cards")["marker"][1]

        class BannerGame(ThumbGame):
            def __init__(game, *a, **k):
                super().__init__(*a, **k)
                game.hide = 0
                game.skip = 0
                game.armed = False

            def scroll(game, direction, **kwargs):
                game.scrolls.append(direction)
                game.at = min(max(game.at + (1 if direction == "up" else -1), 0),
                              len(game.frames) - 1)
                if len(game.scrolls) == after:
                    game.skip, game.armed = delay, True
                return True

            def screen(game):
                img = ThumbGame.screen(game)
                if game.skip:
                    game.skip -= 1
                    if not game.skip:
                        game.hide = hidden
                    return img
                if game.hide and img is not None:
                    game.hide -= 1
                    img = img.copy()
                    img[y1:y2, x1:x2] = 30      # the banner over the marker
                return img
        game = BannerGame(views, state=CARDS)
        game.at = at
        return game

    def test_the_new_floor_banner_over_a_marker_does_not_end_the_restore(self):
        """Review of PR #252 (second pass). The per-drag guard read ONE frame,
        so the banner that covers a page marker for about a second ended the
        restore with "page closed" on a page that never closed -- Contracts and
        every other marked page. `_list_frame` already looks again for exactly
        this reason; the guard now does too."""
        warned = []
        game = self.banner_slider(self.views())   # on the guard's frame, 2nd restore drag
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            record = self.scan(game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIs(record["restored"], True)
        self.assertEqual(self.scrolled, ["down", "down", "up", "up",
                                         "down", "down", "down"])
        self.assertEqual(game.at, 0)                 # the list really is back at its top
        self.assertFalse([line for line in self.logged if "closed during the restore" in line],
                         self.logged)
        self.assertFalse([m for m in warned if "NOT put back" in m], warned)

    def test_a_marker_that_stays_hidden_past_the_poll_ends_the_restore(self):
        """The other input class: the banner is the reason for the poll, not a
        licence to drag blind. A marker that never comes back is a page that
        went away, and the drags stop. The guard polls SCROLL_MARKER_S and then
        answers no, and the job still ends done."""
        warned = []
        game = self.banner_slider(self.views(), hidden=99)
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            record = self.scan(game)
        self.assertEqual(record["status"], "done", record["error"])   # never fails the job
        self.assertEqual(record["restored"],
                         "failed: the page 'cards' closed during the restore after 1 drag(s)")
        self.assertEqual(self.scrolled, ["down", "down", "up", "up", "down"])  # stops at the 1st
        self.assertTrue(any("NOT put back" in m for m in warned), warned)

    def broken_restore(self):
        """`_scroll_to_top` breaks on its second call: the scan's top check
        runs, the restore raises RuntimeError."""
        real = aj._Run._scroll_to_top
        calls = [0]

        def broken(run, **kwargs):
            calls[0] += 1
            if calls[0] > 1:
                raise RuntimeError("burst")
            return real(run, **kwargs)
        return broken

    def test_a_job_that_scrolled_leaves_the_list_at_the_top(self):
        game = self.slider(self.views(), at=1)
        record = self.scan(game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIs(record["restored"], True)
        self.assertEqual(record["restored_on"], "cards")
        # 2 down for the scan's top check, 2 up for the scan, 3 down for the restore
        self.assertEqual(self.scrolled, ["down", "down", "up", "up",
                                         "down", "down", "down"])
        self.assertEqual(game.at, 0)                  # the list is back at its top
        self.assertTrue(any("list restore: cards at_top true (thumb, 3 drag(s))" in line
                            for line in self.logged), self.logged)

    def test_a_job_that_gave_way_to_urgent_work_drags_nothing(self):
        """A job yields so urgent work can have the lock NOW (section 9). Up to
        SCROLL_TOP_DRAGS drags is ~24 s; spending it after deciding to give way
        would be the yield in name only, and auto_prestige is one of the things
        that preempts us. The rerun restores instead. Asserted on the drags that
        reached the device, not on the field."""
        seen = [0]

        def urgent():
            seen[0] += 1
            return seen[0] > 2          # yields at the step after the scan

        game = self.slider(self.views(), at=1)
        record = self.scan(game, steps=[{"type": "goto", "page": "cards"},
                                        {"type": "scroll_capture", "name": "list",
                                         "max_frames": 3},
                                        {"type": "capture", "name": "after"}],
                           urgent=urgent)
        # the drags that reached the device come first: a field can say the
        # right thing while the device was dragged anyway
        self.assertEqual(self.scrolled, ["down", "down", "up", "up"])
        self.assertEqual(record["restored"], "skipped: gave way to urgent work")
        self.assertEqual(record["restored_on"], "cards")
        self.assertNotEqual(game.at, 0)              # still where the scan left it
        self.assertTrue(any("gave way to urgent work" in line for line in self.logged),
                        self.logged)

    def test_a_job_that_never_scrolled_drags_nothing_at_the_end(self):
        # Two input classes: no scroll step at all, and a scroll_top that found
        # the list already at the top (nothing left to put back).
        for steps, own in (([{"type": "goto", "page": "cards"},
                            {"type": "capture", "name": "page"}], []),
                           ([{"type": "goto", "page": "cards"},
                             {"type": "scroll_top"}], ["down"])):
            with self.subTest(last=steps[-1]["type"]):
                self.scrolled = []                    # one list of drags per job
                game = ThumbGame(self.views()[:1] * 2, state=CARDS)   # the top, twice
                record = self.scan(game, steps)
                self.assertEqual(record["status"], "done", record["error"])
                self.assertEqual(self.scrolled, own)   # no drag reaches the device
                self.assertEqual(game.scrolls, own)
                self.assertEqual(record["restored"], "not needed")
                self.assertIsNone(record["restored_on"])
                self.assertFalse(any("list restore" in line for line in self.logged))

    def test_a_job_that_ends_on_the_mine_drags_nothing_at_the_end(self):
        game = self.slider(self.views(), at=1)
        record = self.scan(game, [
            {"type": "goto", "page": "cards"},
            {"type": "scroll_capture", "name": "list", "max_frames": 3},
            {"type": "tap", "at": [550, 1512], "why": "close the Cards page"}])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["ended_on"], "mine")
        # Every drag that reached the device: the scan's own, and not one more
        # on the mine at the teardown.
        self.assertEqual(self.scrolled, ["down", "down", "up", "up"])
        self.assertEqual(game.scrolls, ["down", "down", "up", "up"])
        self.assertEqual(record["restored"],
                         "skipped: the screen is now mine, not 'cards'")
        self.assertEqual(record["restored_on"], "cards")
        self.assertTrue(any("list restore: skipped, the screen is now mine, not 'cards'"
                            in line for line in self.logged), self.logged)

    def test_an_unconfirmed_page_that_goes_dark_drags_nothing(self):
        """The incident page itself (Workshop, no marker): an unknown screen
        takes over before the teardown and the restore must not drag on it.
        Only `ui_nav.where` can tell: the page has no marker to check and
        `_list_frame` checks one only on a confirmed page."""
        shop = "targets/workshop_page.png"
        dark = np.full((1600, 900, 3), 40, np.uint8)

        class WorkshopGame(FakeGame):
            def __init__(self):
                super().__init__()
                self.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (333, 400)): shop}
                self.PLACES = {**FakeGame.PLACES, shop: "workshop"}
                self.dark = False

            def scroll(self, direction, **kwargs):
                self.scrolls.append(direction)
                if direction == "up":
                    self.dark = True          # the screen changes on the scan's drag
                return True

            def screen(self):
                self.captures += 1
                return dark if self.dark else frame(self.name)

        game = WorkshopGame()
        record = self.scan(game, [
            {"type": "goto", "page": "workshop"},
            {"type": "scroll_capture", "name": "list", "max_frames": 3}])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertFalse(record["captures"][0]["page_confirmed"])
        self.assertEqual(self.scrolled, ["down", "down", "up", "up"])
        self.assertEqual(game.scrolls, ["down", "down", "up", "up"])
        self.assertEqual(record["restored"],
                         "skipped: the screen is now unknown, not 'workshop'")
        self.assertEqual(record["restored_on"], "workshop")
        self.assertTrue(any("list restore: skipped, the screen is now unknown, not 'workshop'"
                            in line for line in self.logged), self.logged)

    def test_a_second_page_does_not_erase_the_first_page_s_pending_restore(self):
        """Review of PR #252 (CodeRabbit). The pending restore used to be ONE
        page, so a job that dragged Cards and then Archaeology lost the Cards
        mark, and reaching Archaeology's top cleared it: the teardown reported
        "not needed" and warned about nothing while the Cards list stayed
        scrolled down. Every dragged page is kept, and "not needed" now means
        no page is owed one."""
        record = aj._record("t", {"by": "test", "why": "a test", "max_s": 60,
                                  "steps": []}, time.time())
        run = aj._Run(record, FakeGame().io(), lambda line: None)
        run.page = "cards"
        run._dragged()
        run.page = "archaeology"
        run._dragged()
        self.assertEqual(record["dragged"], ["cards", "archaeology"])
        run._put_back("archaeology")                  # its top was confirmed
        self.assertEqual(record["dragged"], ["cards"])  # Cards is still owed one
        run._dragged()                                 # twice on one page is once
        run.page = "cards"
        run._dragged()
        self.assertEqual(record["dragged"], ["cards", "archaeology"])

    def restore_alone(self, game, page, dragged, deadline=None, budget=None):
        """Call `restore_list` at the teardown with the job ended on `page`
        and `dragged` still owed a restore, on a game already showing the
        cards frame. No step ran, so the fixture is the teardown's own choice
        of page."""
        record = aj._record("t", {"by": "test", "why": "a test", "max_s": 60,
                                  "steps": []}, time.time())
        record["dragged"] = list(dragged)
        game.name = CARDS
        self.game = game
        self.logged = []
        run = aj._Run(record, game.io(), self.logged.append)
        run.page = page
        run.deadline = deadline if deadline is not None else time.monotonic() + 60.0
        run.budget = budget
        result = run.restore_list()
        return record, run, result

    def test_the_restore_picks_the_page_the_job_ended_on_when_it_is_owed_one(self):
        """The job dragged cards, then dragged archaeology, then went back to
        cards and ended there. The teardown chose pending[-1] (archaeology),
        reported "the job ended on 'cards', not 'archaeology'" and restored
        nothing while standing on a page it owed a restore for."""
        game = self.slider(self.views(), at=0)        # cards, at its top
        record, _run, result = self.restore_alone(
            game, "cards", ["cards", "archaeology"])
        self.assertIs(result, True)
        self.assertEqual(record["restored_on"], "cards")
        self.assertEqual(game.scrolls, ["down"])       # the drag reached the device
        self.assertEqual(record["dragged"], ["archaeology"])
        self.assertEqual(record["unrestored"], ["archaeology"])

    def test_the_restore_prefers_the_current_page_over_the_last_of_three(self):
        """Another input class: three dragged pages, the current one dragged
        first. It is restored and the other two stay owed."""
        game = self.slider(self.views(), at=0)
        record, _run, result = self.restore_alone(
            game, "cards", ["cards", "archaeology", "contracts"])
        self.assertIs(result, True)
        self.assertEqual(record["restored_on"], "cards")
        self.assertEqual(game.scrolls, ["down"])
        self.assertEqual(record["unrestored"], ["archaeology", "contracts"])

    def test_the_restore_still_tries_the_last_page_when_the_job_ended_elsewhere(self):
        """The other branch of the choice: the page the job ended on is not
        owed a restore, so the last dragged page is still tried -- and skipped
        because the job is not on it. Nothing is dragged on the page the job
        is on."""
        game = self.slider(self.views(), at=0)
        record, _run, result = self.restore_alone(game, "archaeology", ["cards"])
        self.assertEqual(result,
                         "skipped: the job ended on 'archaeology', not 'cards'")
        self.assertEqual(game.scrolls, [])
        self.assertEqual(record["dragged"], ["cards"])
        self.assertEqual(record["unrestored"], ["cards"])

    # -- the restore before a goto leaves a page (docs/AGENT_JOBS_V2.md
    #    4.5 and 9): a job that scrolls two pages puts the first back too.
    def test_a_goto_restores_the_page_it_leaves_before_navigating(self):
        """A job that scrolls Cards and then goes to Archaeology restores
        Cards before it leaves: the goto's next lines forget which page the
        job is on and walk back to the mine."""
        game = self.slider(self.views(), at=1)
        record = self.scan(game, [
            {"type": "goto", "page": "cards"},
            {"type": "scroll_capture", "name": "list", "max_frames": 3},
            {"type": "goto", "page": "archaeology"},
            {"type": "capture", "name": "after"}])
        self.assertEqual(record["status"], "done", record["error"])
        # the scan's four drags, then three down drags on Cards before the
        # navigation (the teardown would have skipped: the job left Cards)
        self.assertEqual(game.scrolls, ["down", "down", "up", "up",
                                        "down", "down", "down"])
        self.assertEqual(record["dragged"], [])       # Cards was put back mid-job
        self.assertEqual(record["restored"], "not needed")
        self.assertEqual(record["captures"][-1]["name"], "after")
        self.assertEqual(record["captures"][-1]["page"], "archaeology")
        self.assertTrue(any("list restore: cards at_top true (thumb, 3 drag(s))" in line
                            for line in self.logged), self.logged)

    def test_restore_list_puts_the_jobs_own_deadline_and_budget_back(self):
        """A restore runs its drags on RESTORE_TOP_S. Done inside restore_list
        for every caller (the teardown included, harmlessly there): `goto`
        calls it mid-run and the rest of the job must not continue on a 30 s
        budget the restore gave itself."""
        game = self.slider(self.views(), at=0)
        deadline = time.monotonic() + 120.0
        record, run, result = self.restore_alone(
            game, "cards", ["cards"], deadline=deadline, budget="max_s 120")
        self.assertIs(result, True)
        self.assertEqual(game.scrolls, ["down"])
        self.assertEqual(run.deadline, deadline)
        self.assertEqual(run.budget, "max_s 120")

    def test_a_mid_job_restore_leaves_the_job_running_on_its_own_deadline(self):
        """The other input class for the same rule, end to end: the clock
        jumps 40 s on the Archaeology tile tap, AFTER the restore at the goto
        and inside a 60 s job. Without the deadline put back the goto fails
        on RESTORE_TOP_S (30 s); with it the job finishes."""
        now = {"t": 0.0}
        game = self.slider(self.views(), at=1)
        base_tap = game.tap

        def tap(x, y):
            acted = base_tap(x, y)
            if game.name == ARCH:                    # after the restore at the goto
                now["t"] = 40.0
            return acted
        game.tap = tap
        with mock.patch("time.monotonic", lambda: now["t"]):
            record = self.scan(game, [
                {"type": "goto", "page": "cards"},
                {"type": "scroll_capture", "name": "list", "max_frames": 3},
                {"type": "goto", "page": "archaeology"},
                {"type": "capture", "name": "after"}], max_s=60)
        self.assertIsNone(record["error"])
        self.assertEqual(record["status"], "done")
        self.assertEqual(game.scrolls, ["down", "down", "up", "up",
                                        "down", "down", "down"])
        self.assertEqual(record["captures"][-1]["page"], "archaeology")

    def test_urgent_work_at_a_goto_skips_the_restore_and_leaves_the_page_owed(self):
        """Urgent work is checked before the restore: it drags nothing, the
        job gives way without navigating, and the page stays pending for the
        rerun (the loud warning says so)."""
        calls = {"n": 0}

        def urgent():
            calls["n"] += 1
            return calls["n"] == 4        # the goto's restore, after three step checks

        game = self.slider(self.views(), at=1)
        warned = []
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            record = self.scan(game, [
                {"type": "goto", "page": "cards"},
                {"type": "scroll_capture", "name": "list", "max_frames": 3},
                {"type": "goto", "page": "archaeology"},
                {"type": "capture", "name": "after"}], urgent=urgent)
        self.assertEqual(game.scrolls, ["down", "down", "up", "up"])   # no restore drag
        self.assertEqual(record["status"], "queued")
        self.assertEqual(record["attempts"], 1)
        self.assertFalse([t for t in game.taps
                          if abs(t[0] - 167) <= 45 and abs(t[1] - 700) <= 45], game.taps)
        self.assertEqual(record["dragged"], ["cards"])
        self.assertEqual(record["unrestored"], ["cards"])
        self.assertEqual(record["restored"], "skipped: gave way to urgent work")
        self.assertTrue(any("list restore: skipped on cards, urgent work is waiting" in line
                            for line in self.logged), self.logged)
        self.assertTrue(any("NOT put back" in m and "cards" in m for m in warned), warned)

    def test_a_cancel_during_the_goto_restore_stops_further_drags(self):
        """The mid-job restore checks cancellation before every drag too: a
        cancel arriving on its first drag stops the second, the page stays
        owed, and the cancelled job never navigates."""
        state = {"cancel": False}
        game = self.slider(self.views(), at=1)
        real_scroll = game.scroll

        def scroll(direction, **kwargs):
            done = real_scroll(direction, **kwargs)
            if len(game.scrolls) == 5:      # the restore's first drag
                state["cancel"] = True
            return done
        game.scroll = scroll
        first_taps = []
        real_restore = aj._Run.restore_list

        def restore(run, **kwargs):
            if not first_taps:          # the taps the FIRST goto needed, before the cancel
                first_taps.extend(game.taps)
            return real_restore(run, **kwargs)
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": None), \
                mock.patch.object(aj._Run, "restore_list", new=restore):
            record = self.scan(game, [
                {"type": "goto", "page": "cards"},
                {"type": "scroll_capture", "name": "list", "max_frames": 3},
                {"type": "goto", "page": "archaeology"},
                {"type": "capture", "name": "after"}],
                cancelled=lambda: state["cancel"])
        self.assertEqual(game.scrolls, ["down", "down", "up", "up", "down"])
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(record["dragged"], ["cards"])
        self.assertEqual(record["unrestored"], ["cards"])
        self.assertTrue(any("list restore: skipped on cards after 1 drag(s) (cancelled)"
                            in line for line in self.logged), self.logged)
        # It never reaches the Archaeology tile. The one tap after the cancel,
        # the menu close X at (550, 1512), is the TEARDOWN's `_back_to_mine`,
        # which every job ends with -- not the goto tapping on through. Checked
        # by printing the tap list with and without the `check()` after the
        # mid-job restore: identical both ways.
        self.assertEqual(game.taps, first_taps + [(550, 1512)])
        self.assertFalse([t for t in game.taps
                          if abs(t[0] - 167) <= 45 and abs(t[1] - 700) <= 45], game.taps)

    def test_a_goto_of_a_page_the_job_never_dragged_restores_nothing(self):
        game = self.slider(self.views(), at=0)
        record = self.scan(game, [
            {"type": "goto", "page": "cards"},
            {"type": "goto", "page": "archaeology"}])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(game.scrolls, [])
        self.assertFalse([line for line in self.logged if "list restore" in line],
                         self.logged)
        self.assertEqual(record["dragged"], [])
        self.assertEqual(record["restored"], "not needed")

    def test_a_scroll_top_that_confirmed_the_top_leaves_nothing_for_goto(self):
        """A second input class for the dragged-page check: the page WAS
        dragged, but `scroll_top` confirmed its top and marked it clean
        before the goto, so the goto restores nothing."""
        top = strip_frame("cards_top", CARDS)
        game = ThumbGame([top, top], state=CARDS)
        record = self.scan(game, [
            {"type": "goto", "page": "cards"},
            {"type": "scroll_top"},
            {"type": "goto", "page": "archaeology"}])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(game.scrolls, ["down"])
        self.assertEqual(record["dragged"], [])
        self.assertFalse([line for line in self.logged if "list restore" in line],
                         self.logged)

    def test_a_page_that_closes_during_the_mid_job_restore_stops_dragging(self):
        """The mid-job restore uses the same per-drag guard as the teardown.
        Workshop has no marker, so only ui_nav.where holds it up; the page
        closes on the restore's first drag (scroll 4: the scan made three)
        and the guard stops the second."""
        game = self.workshop_game(dark_from=4)
        game.BUTTONS = {**game.BUTTONS, ("workshop", (550, 1512)): MINE}
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": None):
            record = self.scan(game, [
                {"type": "goto", "page": "workshop"},
                {"type": "scroll_capture", "name": "list", "max_frames": 3},
                {"type": "goto", "page": "cards"}])
        self.assertEqual(game.scrolls, ["down", "down", "up", "down"])
        self.assertTrue(any("list restore: failed on workshop after 1 drag(s) "
                            "(the page 'workshop' closed during the restore after 1 drag(s))"
                            in line for line in self.logged), self.logged)
        self.assertEqual(record["status"], "failed")
        self.assertIn("could not start from the mine (on unknown)", record["error"])
        self.assertEqual(record["dragged"], ["workshop"])
        self.assertEqual(record["unrestored"], ["workshop"])

    def test_a_failed_mid_job_restore_warns_and_the_goto_still_happens(self):
        """A restore that raises never stops the navigation: the job goes on
        to Archaeology, captures there, and the Cards list stays owed and
        named by the warning."""
        game = self.slider(self.views(), at=1)
        warned = []
        with mock.patch.object(aj._Run, "_scroll_to_top", new=self.broken_restore()), \
                mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            record = self.scan(game, [
                {"type": "goto", "page": "cards"},
                {"type": "scroll_capture", "name": "list", "max_frames": 3},
                {"type": "goto", "page": "archaeology"},
                {"type": "capture", "name": "after"}])
        self.assertEqual(record["status"], "done", record["error"])
        # the scan's drags only: the failed restore dragged nothing, then the
        # goto walked to the mine and opened Archaeology
        self.assertEqual(game.scrolls, ["down", "down", "up", "up"])
        self.assertEqual(record["captures"][-1]["name"], "after")
        self.assertEqual(record["captures"][-1]["page"], "archaeology")
        self.assertTrue(any(abs(x - 167) <= 45 and abs(y - 700) <= 45 for x, y in game.taps),
                        game.taps)
        self.assertTrue(any("list restore failed on cards after 0 drag(s) (RuntimeError: burst)"
                            in line for line in self.logged), self.logged)
        self.assertTrue(any("NOT put back" in m and "cards" in m for m in warned), warned)
        self.assertEqual(record["restored"],
                         "skipped: the job ended on 'archaeology', not 'cards'")
        self.assertEqual(record["dragged"], ["cards"])
        self.assertEqual(record["unrestored"], ["cards"])

    def test_a_page_left_unrestored_is_named_in_the_warning(self):
        """The other half: a job that restores the page it ended on still says
        which other page it left scrolled. `restored` is about the page the
        teardown tried; `unrestored` is every page still owed one."""
        warned = []
        game = self.slider(self.views(), at=1)
        real = aj._Run.restore_list

        def also_dragged_elsewhere(run, **kwargs):
            run.record["dragged"].insert(0, "contracts")   # an earlier page, never put back
            return real(run, **kwargs)
        with mock.patch.object(aj._Run, "restore_list", new=also_dragged_elsewhere), \
                mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            record = self.scan(game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIs(record["restored"], True)          # the page it ended on
        self.assertEqual(record["unrestored"], ["contracts"])
        self.assertTrue(any("NOT put back" in m and "contracts" in m for m in warned), warned)

    def test_a_cancel_during_the_page_guard_stops_before_the_drag(self):
        """Review of PR #252 (CodeRabbit). The guard reads a frame and may poll
        SCROLL_MARKER_S, so the `check()` before it can be 2.5 s old: a cancel
        arriving in that window used to get one more drag out of the door."""
        game = self.slider(self.views(), at=1)
        # The cancel must arrive INSIDE the guard and nowhere else: a cancel
        # that is already true when the loop's own `check()` runs proves
        # nothing about the check after the guard.
        state = {"cancel": False, "in_guard": False, "guards": 0}
        base = type(game).screen
        real_guard = aj._Run._page_still_up

        def guard(run, page):
            state["guards"] += 1
            state["in_guard"] = True
            try:
                return real_guard(run, page)
            finally:
                state["in_guard"] = False

        def screen(g):
            if state["in_guard"] and state["guards"] == 2:   # the guard before drag 1
                state["cancel"] = True
            return base(g)
        with mock.patch.object(type(game), "screen", new=screen), \
                mock.patch.object(aj._Run, "_page_still_up", new=guard):
            record = self.scan(game, cancelled=lambda: state["cancel"])
        self.assertEqual(self.scrolled, ["down", "down", "up", "up"])   # no restore drag
        self.assertEqual(record["restored"], "skipped: cancelled")
        self.assertEqual(record["unrestored"], ["cards"])

    def workshop_game(self, dark_from=None):
        """The incident page: Workshop has no marker and no scrollbar track
        (config/screens.py:179), so `ui_nav.where` is the only thing holding it
        up. `dark_from`, when set, is the scroll number after which the screen
        stops being the page."""
        shop = "targets/workshop_page.png"
        dark = np.full((1600, 900, 3), 40, np.uint8)
        outer = self

        class WorkshopGame(FakeGame):
            def __init__(self):
                super().__init__()
                self.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (333, 400)): shop}
                self.PLACES = {**FakeGame.PLACES, shop: "workshop"}
                self.dark = False

            def scroll(self, direction, **kwargs):
                self.scrolls.append(direction)
                if dark_from is not None and len(self.scrolls) >= dark_from:
                    self.dark = True
                return True

            def screen(self):
                self.captures += 1
                return dark if self.dark else frame(self.name)
        del outer
        return WorkshopGame()

    def workshop_steps(self):
        return [{"type": "goto", "page": "workshop"},
                {"type": "scroll_capture", "name": "list", "max_frames": 3}]

    def test_a_page_that_closes_during_the_restore_stops_dragging(self):
        """Review of PR #252 (P2). The page is there when the restore starts,
        so the one up-front check passes, and then it closes. Without a check
        before EVERY drag the restore keeps dragging on whatever replaced the
        page -- reproduced by the reviewer as two drags into the mine. Workshop
        has no marker, so `ui_nav.where` is the only thing that can tell."""
        warned = []
        game = self.workshop_game(dark_from=4)   # the restore's first drag closes it
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            record = self.scan(game, self.workshop_steps())
        # 2 down for the scan's top check, 1 up for the scan (a still view ends
        # it), then ONE restore drag and no more: the guard stops the second
        self.assertEqual(game.scrolls, ["down", "down", "up", "down"])
        self.assertEqual(self.scrolled, ["down", "down", "up", "down"])
        self.assertEqual(record["restored"],
                         "failed: the page 'workshop' closed during the restore after 1 drag(s)")
        self.assertEqual(record["status"], "done", record["error"])   # never fails the job
        self.assertTrue(any("NOT put back" in m for m in warned), warned)

    def test_a_page_with_no_scrollbar_is_recorded_but_not_warned_about(self):
        """Review of PR #252 (P3). Workshop has no track, so `_scroll_to_top`
        can only ever answer at_top null. Treating that as a failure would fire
        the loud warning on EVERY job on such a page, and the warning that
        matters would stop meaning anything."""
        warned = []
        game = self.workshop_game()
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            record = self.scan(game, self.workshop_steps())
        self.assertEqual(record["status"], "done", record["error"])
        self.assertTrue(str(record["restored"]).startswith("unconfirmed: no scrollbar"),
                        record["restored"])
        self.assertEqual(record["restored_on"], "workshop")
        self.assertIn("down", game.scrolls[4:])        # it did drag the list back up
        # recorded, and NOT cried wolf about
        self.assertFalse([m for m in warned if "NOT put back" in m], warned)
        self.assertTrue(any("list restore: workshop at_top null" in line
                            for line in self.logged), self.logged)

    def test_urgent_work_arriving_at_the_last_step_skips_the_restore(self):
        """Review of PR #252 (P3, optional). Urgent work that arrives during
        the LAST step raises no _Yield -- there is no next step to check it at
        -- so without this it would wait out the whole restore."""
        seen = [0]

        def urgent():
            seen[0] += 1
            return seen[0] > 2          # false for both steps, true at the teardown

        game = self.slider(self.views(), at=1)
        record = self.scan(game, urgent=urgent)
        self.assertEqual(self.scrolled, ["down", "down", "up", "up"])   # no restore drag
        self.assertEqual(record["restored"], "skipped: urgent work is waiting")
        self.assertEqual(record["status"], "done", record["error"])
        self.assertTrue(any("urgent work is waiting" in line for line in self.logged),
                        self.logged)

    def test_a_failed_job_still_puts_the_list_back(self):
        game = self.slider(self.views(), at=1)
        record = self.scan(game, [
            {"type": "goto", "page": "cards"},
            {"type": "scroll_capture", "name": "list", "max_frames": 3},
            {"type": "call_workflow", "target": "stats_export"}],
            call_workflow=lambda target: False)
        self.assertEqual(record["status"], "failed")
        self.assertIn("reader", record["error"])
        self.assertIs(record["restored"], True)
        self.assertEqual(game.at, 0)
        self.assertEqual(self.scrolled, ["down", "down", "up", "up",
                                         "down", "down", "down"])

    def test_a_restore_that_throws_leaves_the_job_done_and_warns(self):
        game = self.slider(self.views(), at=1)
        said = []

        def note(message, level="FULL"):
            said.append(message)

        with mock.patch.object(aj._Run, "_scroll_to_top", new=self.broken_restore()), \
                mock.patch.object(aj, "bot_log", note):
            record = self.scan(game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["restored"], "failed: RuntimeError: burst")
        self.assertTrue(any("list restore failed on cards after 0 drag(s) (RuntimeError: burst)"
                            in line for line in self.logged), self.logged)
        self.assertTrue(any(f"WARNING: the list scrolled on cards was NOT put back" in line
                            for line in said), said)
        self.assertTrue(any(line.startswith(f"[JOB {record['id']}] done")
                            and "list restore: failed: RuntimeError: burst" in line
                            for line in said), said)

    def test_a_restore_that_cannot_confirm_the_top_is_false_and_warns(self):
        game = self.slider(self.views(), at=1)
        real = game.scroll

        def frozen(direction, **kwargs):          # a drag down that moves nothing
            if direction == "down":
                game.scrolls.append(direction)
                return True
            return real(direction, **kwargs)
        game.scroll = frozen
        said = []

        def note(message, level="FULL"):
            said.append(message)

        with mock.patch.object(aj, "bot_log", note):
            record = self.scan(game)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIs(record["restored"], False)
        # three frozen drags before the thumb proves nothing moves, here and in the
        # restore: the restore's own line carries the count either way
        self.assertTrue(any("list restore: cards at_top false (not moving, 3 drag(s))" in line
                            for line in self.logged), self.logged)
        self.assertTrue(any("WARNING: the list scrolled on cards was NOT put back" in line
                            and "the top of the list was not confirmed" in line
                            for line in said), said)

    def test_the_status_a_failed_restore_gives_is_one_switch(self):
        """RESTORE_FAILURE_FAILS_JOB is an open question for the owner
        (2026-12-27): False keeps the job's own status, True fails it."""
        for fails_job, status in ((False, "done"), (True, "failed")):
            with self.subTest(fails_job=fails_job):
                game = self.slider(self.views(), at=1)
                with mock.patch.object(aj._Run, "_scroll_to_top", new=self.broken_restore()), \
                        mock.patch.object(aj, "RESTORE_FAILURE_FAILS_JOB", fails_job), \
                        mock.patch.object(aj, "bot_log", lambda message, level="FULL": None):
                    record = self.scan(game)
                self.assertEqual(record["status"], status, record["error"])
                self.assertEqual(record["restored"], "failed: RuntimeError: burst")
                if fails_job:
                    self.assertIn("the list scrolled on cards was not put back",
                                  record["error"])
                else:
                    self.assertIsNone(record["error"])


class ScanCapture(JobTestCase):
    """`scroll_capture` says whether a row can be missing (docs/AGENT_JOBS.md):
    every capture after the first records moved_px and overlap_px, and the last
    records complete."""

    def page_game(self, frames, up_frames=(), page="cards", **kwargs):
        state = {"cards": CARDS, "contracts": CONTRACTS, "archaeology": ARCH,
                 "stats": STATS}[page]
        game = ThumbGame(frames, up_frames=up_frames, state=state, **kwargs)
        if page == "contracts":
            game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (667, 932)): CONTRACTS}
        elif page == "stats":
            game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (167, 1200)): STATS}
        return game

    def scan(self, game, page="cards", max_frames=6):
        self.queue([{"type": "goto", "page": page},
                    {"type": "scroll_capture", "name": "list", "max_frames": max_frames}])
        return self.run_job(game)

    def saved(self, record, name):
        entry = next(c for c in record["captures"] if c["name"] == name)
        img = cv2.imread(entry["path"])
        self.assertIsNotNone(img, entry)
        return img

    def test_a_complete_scan_records_the_pair_and_drags_shared(self):
        # The real Cards pair cards_06 -> cards_07 overlaps by 75 px.
        near = scan_view("cards", "cards_top", crop="cards_06.png")
        far = scan_view("cards", "cards_end", crop="cards_07.png")
        game = self.page_game([near], [far, far])
        calls = []
        real_scroll = game.scroll

        def record_scroll(direction, **kw):
            calls.append((direction, kw))
            return real_scroll(direction, **kw)
        game.scroll = record_scroll
        record = self.scan(game, "cards", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        one, two = record["captures"]
        self.assertIs(one["from_top"], True)
        self.assertNotIn("moved_px", one)
        self.assertNotIn("overlap_px", one)
        self.assertNotIn("complete", one)
        self.assertEqual((two["moved_px"], two["overlap_px"]), (75, 866 - 75))
        self.assertIs(two["end_of_list"], True)
        self.assertIs(two["complete"], True)
        area = screens.get("cards")["scroll"]
        drag = {"area": area, "distance": aj.LIST_DRAG_PX, "duration_ms": aj.LIST_DRAG_MS}
        self.assertEqual([c for c in calls if c[0] == "up"], [("up", drag)] * 2)
        # one down to start, two up, three down in the restore that could not
        # confirm a top on the last view (it stayed the end of the list)
        self.assertEqual(game.sleeps.count(aj.SCROLL_TOP_SETTLE_S), 6)
        self.assertNotIn(0.4, game.sleeps)                              # no coast sleep
        self.assertTrue(any("complete true" in line for line in self.logged), self.logged)

    def test_a_complete_scan_needs_every_pair_to_overlap(self):
        # Second input class: Archaeology, three frames (two pairs).
        one = scan_view("archaeology", "upgrades_top")
        two = scan_view("archaeology", "upgrades_mid", shift=100)
        three = scan_view("archaeology", "upgrades_mid", shift=200, strip_shift=780)
        game = self.page_game([one], [two, three, three], page="archaeology")
        record = self.scan(game, "archaeology", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        one, two, three = record["captures"]
        self.assertIs(one["from_top"], True)
        self.assertEqual((two["moved_px"], two["overlap_px"]), (100, 1144 - 100))
        self.assertEqual((three["moved_px"], three["overlap_px"]), (100, 1144 - 100))
        self.assertIs(three["end_of_list"], True)
        self.assertIs(three["complete"], True)

    def test_a_gap_in_the_middle_marks_that_capture_and_is_not_complete(self):
        # The gap is the real cards_02 -> cards_03 non-pair (shifted cards_02
        # to cards_03); the pairs before and after it are measured.
        one = scan_view("cards", "cards_top", crop="cards_02.png")
        two = scan_view("cards", "cards_mid", crop="cards_02.png", shift=100)
        three = scan_view("cards", "cards_mid", crop="cards_03.png", strip_shift=150)
        four = scan_view("cards", "cards_end", crop="cards_03.png", shift=100)
        game = self.page_game([one], [two, three, four, four])
        record = self.scan(game, "cards", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        one, two, three, four = record["captures"]
        self.assertEqual((two["moved_px"], two["overlap_px"]), (100, 766))
        self.assertEqual((three["moved_px"], three["overlap_px"]), (None, None))
        self.assertEqual((four["moved_px"], four["overlap_px"]), (100, 766))
        self.assertIs(four["end_of_list"], True)
        self.assertIs(four["complete"], False)
        self.assertNotIn("complete", one)
        self.assertNotIn("complete", three)
        self.assertTrue(any("complete false" in line for line in self.logged), self.logged)

    def test_unknown_motion_on_a_real_pair_is_not_complete(self):
        for sub, page, near, far, strips in (
                ("cards", "cards", "cards_02.png", "cards_03.png",
                 ("cards_top", "cards_end")),
                ("contracts", "contracts", "contracts_06.png",
                 "contracts_07.png", ("contracts_top", "contracts_end"))):
            with self.subTest(page=sub):
                one = scan_view(page, strips[0], crop=near)
                two = scan_view(page, strips[1], crop=far)
                game = self.page_game([one], [two, two], page=page)
                record = self.scan(game, page, max_frames=6)
                self.assertEqual(record["status"], "done", record["error"])
                one, two = record["captures"][:2]
                self.assertIs(one["from_top"], True)
                self.assertEqual((two["moved_px"], two["overlap_px"]), (None, None))
                self.assertIs(record["captures"][-1]["end_of_list"], True)
                self.assertIs(record["captures"][-1]["complete"], False)

    def test_the_scrollbar_thumb_settles_an_ambiguous_cards_pair(self):
        # Job 1227-0554-h9d's real pair: 502 px, with -400 px supported too.
        # The thumb moved 540 -> 617, so with Cards' ratio the pair overlaps;
        # without the ratio the distance stays unknown.
        before = scan_view("cards", "cards_top", crop="cards_gap_before.png")
        after = scan_view("cards", "cards_top", crop="cards_gap_after.png",
                          strip_shift=77)
        ratio = screens.get("cards")["px_per_thumb"]
        for setting, moved, overlap in ((ratio, 502, 866 - 502), (None, None, None)):
            with self.subTest(px_per_thumb=setting):
                with mock.patch.dict(screens.PAGES["cards"], {"px_per_thumb": setting}):
                    record = self.scan(self.page_game([before], [after], page="cards"),
                                       "cards", max_frames=2)
                self.assertEqual(record["status"], "done", record["error"])
                second = record["captures"][1]
                self.assertEqual((second["moved_px"], second["overlap_px"]),
                                 (moved, overlap))
                self.assertIs(aj._scan_pair_overlaps(second["moved_px"],
                                                     second["overlap_px"]),
                              setting is not None)

    def test_a_last_small_move_under_the_same_thumb_is_kept_and_counted(self):
        # 1 px of thumb is several px of list: the same thumb at the end does not
        # mean the same view.
        for page, strips, crops in (
                ("cards", ("cards_top", "cards_end"), ("cards_06.png", "cards_07.png")),
                ("archaeology", ("upgrades_top", "upgrades_mid"), (None, None))):
            down = 0 if page == "cards" else 780
            base = 0 if page == "cards" else 100
            one = scan_view(page, strips[0], crop=crops[0])
            two = scan_view(page, strips[1], crop=crops[1], shift=base, strip_shift=down)
            last = scan_view(page, strips[1], crop=crops[1], shift=base + 12, strip_shift=down)
            with self.subTest(page=page):
                record = self.scan(self.page_game([one], [two, last, last], page=page), page)
                caps = record["captures"]
                self.assertEqual([c.get("moved_px") for c in caps], [None, base or 75, 12])
                self.assertNotIn("end_of_list", caps[1])
                self.assertIs(caps[2]["end_of_list"], True)
                self.assertIs(caps[2]["complete"], True)
            with self.subTest(page=page, last="unknown"):
                with mock.patch("core.list_motion.list_motion", side_effect=[100, None]):
                    record = self.scan(self.page_game([one], [two, last, last], page=page), page)
                self.assertEqual(len(record["captures"]), 3)
                self.assertIs(record["captures"][-1]["complete"], False)

    def test_a_full_contracts_scan_is_not_complete_repeated_rows(self):
        # The "Unlock World 4" rows at the end of Contracts repeat every
        # 150 px, so the distance is unknown and complete is false.
        one = scan_view("contracts", "contracts_top", crop="contracts_06.png")
        two = scan_view("contracts", "contracts_end", crop="contracts_07.png")
        game = self.page_game([one], [two, two], page="contracts")
        record = self.scan(game, "contracts", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["captures"][-1]["moved_px"], None)
        self.assertIs(record["captures"][-1]["end_of_list"], True)
        self.assertIs(record["captures"][-1]["complete"], False)

    def test_the_overlap_boundary_is_190_px_on_cards_and_contracts(self):
        # Cards list area 866 px, Contracts 933 px: a move of height - 190
        # overlaps by exactly 190 px and passes; one px more fails.
        self.assertEqual(aj.SCAN_MIN_OVERLAP_PX, 190)
        cases = (
            ("cards", 866,
             scan_view("cards", "cards_top"), scan_view("cards", "cards_mid"),
             scan_view("cards", "cards_end")),
            ("contracts", 933,
             scan_view("contracts", "contracts_top"),
             scan_view("contracts", "contracts_mid"),
             scan_view("contracts", "contracts_end")),
        )
        for page, height, one, two, three in cases:
            limit = height - aj.SCAN_MIN_OVERLAP_PX
            for moved, complete in ((limit, True), (limit + 1, False)):
                with self.subTest(page=page, moved=moved):
                    game = self.page_game([one], [two, three, three], page=page)
                    with mock.patch("core.list_motion.list_motion",
                                    side_effect=[limit, moved, 0]):
                        record = self.scan(game, page, max_frames=6)
                    caps = record["captures"]
                    self.assertEqual((caps[1]["moved_px"], caps[1]["overlap_px"]),
                                     (limit, aj.SCAN_MIN_OVERLAP_PX))
                    self.assertEqual((caps[2]["moved_px"], caps[2]["overlap_px"]),
                                     (moved, height - moved))
                    self.assertIs(caps[-1]["end_of_list"], True)
                    self.assertIs(caps[-1]["complete"], complete)

    def test_a_zero_move_is_no_overlap_though_the_overlap_is_the_whole_list(self):
        for page, height, one, two in (
                ("cards", 866, scan_view("cards", "cards_top"),
                 scan_view("cards", "cards_end")),
                ("archaeology", 1144, scan_view("archaeology", "upgrades_top"),
                 scan_view("archaeology", "upgrades_mid", strip_shift=780))):
            with self.subTest(page=page):
                game = self.page_game([one], [two, two], page=page)
                with mock.patch("core.list_motion.list_motion", return_value=0):
                    record = self.scan(game, page, max_frames=6)
                caps = record["captures"]
                self.assertEqual((caps[1]["moved_px"], caps[1]["overlap_px"]), (0, height))
                self.assertIs(caps[-1]["end_of_list"], True)
                self.assertIs(caps[-1]["complete"], False)

    def test_complete_is_about_this_scan_not_the_first_capture_of_the_job(self):
        near = scan_view("cards", "cards_top", crop="cards_06.png")
        far = scan_view("cards", "cards_end", crop="cards_07.png")
        # An ordinary capture before the scan has no from_top.
        self.queue([{"type": "goto", "page": "cards"},
                    {"type": "capture", "name": "before"},
                    {"type": "scroll_capture", "name": "list"}])
        record = self.run_job(self.page_game([near], [far, far]))
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIs(record["captures"][-1]["complete"], True)
        # Two scans, and only the first one starts at a confirmed top.
        for tops in ((True, False), (False, True)):
            with self.subTest(tops=tops):
                self.queue([{"type": "goto", "page": "cards"},
                            {"type": "scroll_capture", "name": "one"},
                            {"type": "scroll_capture", "name": "two"}])
                game = self.page_game([near], [far, far])
                answers = iter(tops)

                def to_top(run, game=game, answers=answers):
                    game.up_at = -1          # back at the first view
                    return {"at_top": next(answers), "why": "thumb", "drags": 1, "thumb": None}
                with mock.patch.object(aj._Run, "_scroll_to_top", new=to_top):
                    record = self.run_job(game)
                self.assertEqual(record["status"], "done", record["error"])
                self.assertEqual([c["complete"] for c in record["captures"] if "complete" in c],
                                 list(tops))

    def test_a_scan_not_from_the_top_is_not_complete(self):
        mid_strip = scan_view("cards", "cards_mid", crop="cards_02.png")
        two = scan_view("cards", "cards_mid", crop="cards_02.png", shift=100,
                        strip_shift=150)
        three = scan_view("cards", "cards_end", crop="cards_02.png", shift=200)
        game = self.page_game([mid_strip], [two, three, three])
        record = self.scan(game, "cards", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        one, two, three = record["captures"]
        self.assertIs(one["from_top"], False)
        self.assertEqual((two["moved_px"], two["overlap_px"]), (100, 766))
        self.assertEqual((three["moved_px"], three["overlap_px"]), (100, 766))
        self.assertIs(three["end_of_list"], True)
        self.assertIs(three["complete"], False)
        self.assertTrue(any("from_top false" in line for line in self.logged), self.logged)
        # Second input class: Contracts.
        start = scan_view("contracts", "contracts_mid")
        end = scan_view("contracts", "contracts_end", shift=100)
        game = self.page_game([start], [end, end], page="contracts")
        record = self.scan(game, "contracts", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertIs(record["captures"][0]["from_top"], False)
        self.assertEqual((record["captures"][1]["moved_px"],
                          record["captures"][1]["overlap_px"]), (100, 833))
        self.assertIs(record["captures"][-1]["end_of_list"], True)
        self.assertIs(record["captures"][-1]["complete"], False)

    def test_max_frames_stops_the_scan_incomplete_with_complete_present(self):
        one = scan_view("cards", "cards_top")
        two = scan_view("cards", "cards_mid", shift=100)
        three = scan_view("cards", "cards_end", shift=200)
        game = self.page_game([one], [two, three, three])
        record = self.scan(game, "cards", max_frames=2)
        self.assertEqual(record["status"], "done", record["error"])
        caps = record["captures"]
        self.assertEqual([c["name"] for c in caps], ["list-1", "list-2"])
        self.assertEqual((caps[1]["moved_px"], caps[1]["overlap_px"]), (100, 766))
        self.assertIs(caps[1]["end_of_list"], False)
        self.assertIs(caps[1]["complete"], False)
        self.assertTrue(any("stopped at max_frames 2" in line and "complete false" in line
                           for line in self.logged), self.logged)
        # The same frames with room for the end frame are complete.
        game = self.page_game([one], [two, three, three])
        record = self.scan(game, "cards", max_frames=4)
        self.assertEqual(len(record["captures"]), 3)    # the end costs one drag, no frame
        self.assertIs(record["captures"][-1]["complete"], True)
        # A one-frame scan: the last capture is the first, with no pair keys.
        game = self.page_game([one], [two, three, three])
        record = self.scan(game, "cards", max_frames=1)
        self.assertEqual(len(record["captures"]), 1)
        self.assertIs(record["captures"][0]["from_top"], True)
        self.assertNotIn("moved_px", record["captures"][0])
        self.assertIs(record["captures"][0]["end_of_list"], False)
        self.assertIs(record["captures"][0]["complete"], False)
        # Second input class: Archaeology stopped at max_frames.
        game = self.page_game([scan_view("archaeology", "upgrades_top")],
                         [scan_view("archaeology", "upgrades_mid", shift=100),
                          scan_view("archaeology", "upgrades_mid", shift=200,
                                    strip_shift=780)],
                         page="archaeology")
        record = self.scan(game, "archaeology", max_frames=2)
        self.assertEqual((record["captures"][1]["moved_px"],
                          record["captures"][1]["overlap_px"]), (100, 1044))
        self.assertIs(record["captures"][1]["complete"], False)

    def test_two_dropped_drags_stop_the_scan_while_one_is_skipped(self):
        one = scan_view("cards", "cards_top")
        two = scan_view("cards", "cards_mid", shift=100)
        three = scan_view("cards", "cards_end", shift=200)
        game = self.page_game([one], [two, two, two])
        record = self.scan(game, "cards", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        caps = record["captures"]
        self.assertEqual([c["name"] for c in caps], ["list-1", "list-2"])
        self.assertEqual((caps[1]["moved_px"], caps[1]["overlap_px"]), (100, 766))
        self.assertIs(caps[1]["end_of_list"], False)
        self.assertIs(caps[1]["complete"], False)
        self.assertTrue(any("did not move twice" in line and "complete false" in line
                            for line in self.logged), self.logged)
        # Second input class: Archaeology, one dropped drag skipped, complete.
        one = scan_view("archaeology", "upgrades_top")
        two = scan_view("archaeology", "upgrades_mid", shift=100)
        three = scan_view("archaeology", "upgrades_mid", shift=200, strip_shift=780)
        game = self.page_game([one], [one, two, three, three], page="archaeology")
        record = self.scan(game, "archaeology", max_frames=6)
        caps = record["captures"]
        self.assertEqual([c["name"] for c in caps], ["list-1", "list-2", "list-3"])
        self.assertEqual((caps[1]["moved_px"], caps[2]["moved_px"]), (100, 100))
        self.assertIs(caps[-1]["end_of_list"], True)
        self.assertIs(caps[-1]["complete"], True)

    def test_a_page_without_a_track_is_never_complete(self):
        one = scan_view("stats", None)
        two = scan_view("stats", None, shift=100)
        three = scan_view("stats", None, shift=200)
        game = self.page_game([one], [two, three, three], page="stats")
        record = self.scan(game, "stats", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        caps = record["captures"]
        self.assertIs(caps[0]["from_top"], None)
        self.assertEqual((caps[1]["moved_px"], caps[1]["overlap_px"]), (100, 1240 - 100))
        self.assertEqual((caps[2]["moved_px"], caps[2]["overlap_px"]), (100, 1240 - 100))
        self.assertIs(caps[-1]["end_of_list"], True)
        self.assertIs(caps[-1]["complete"], False)
        # Second input class: alike views are the end, one frame.
        game = self.page_game([one], [one], page="stats")
        record = self.scan(game, "stats", max_frames=6)
        self.assertEqual(len(record["captures"]), 1)
        self.assertIs(record["captures"][0]["from_top"], None)
        self.assertIs(record["captures"][0]["end_of_list"], True)
        self.assertIs(record["captures"][0]["complete"], False)

    def test_a_scan_leaves_the_page_it_left_the_marker_lost(self):
        top = scan_view("cards", "cards_top")
        game = self.page_game([top], [frame(MINE)])
        record = self.scan(game, "cards", max_frames=6)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["failed_step"], "2 (scroll_capture)")
        self.assertIn("left page 'cards'", record["error"])
        self.assertEqual([c["name"] for c in record["captures"]], ["list-1"])
        self.assertNotIn("complete", record["captures"][0])

    def test_a_scan_frame_under_the_floor_banner_is_looked_at_again(self):
        one = scan_view("contracts", "contracts_top")
        two = scan_view("contracts", "contracts_end", shift=100)
        game = self.page_game([one], [two, two], page="contracts")
        real = game.screen
        hidden = []

        def screen():
            img = real()
            if game.up_at >= 0 and not hidden:
                hidden.append(img.copy())
                hidden[0][100:310, 0:340] = frame("agent_jobs/floor_banner_menu_f16.png")
                return hidden[0]
            return img
        game.screen = screen
        record = self.scan(game, "contracts", max_frames=6)
        self.assertEqual(record["status"], "done", record["error"])
        self.assertTrue(hidden, "the hidden frame never came up")
        self.assertEqual([c["name"] for c in record["captures"]], ["list-1", "list-2"])
        self.assertTrue(np.array_equal(self.saved(record, "list-2"), two))
        self.assertEqual((record["captures"][1]["moved_px"],
                          record["captures"][1]["overlap_px"]), (100, 833))
        self.assertIs(record["captures"][-1]["complete"], True)

    def test_the_defaults_cover_a_full_scan(self):
        # Travel measured on the live scans: Cards ~3800 px, Contracts ~4500 px.
        # A drag moves about 0.0039 * distance * duration_ms / 2 px (2026-12-27,
        # job 1227-0402-buk) and each costs about 1.2 s with its settle and
        # frame. scroll_capture drags to the top first: up to SCROLL_TOP_DRAGS
        # drags at about 2 s each, after about 5 s to open and frame the page.
        move = 0.0039 * aj.LIST_DRAG_PX * aj.LIST_DRAG_MS / 2
        for page, travel in (("cards", 3800), ("contracts", 4500)):
            frames = math.ceil(travel / move) + 1    # the top frame and one per drag
            with self.subTest(page=page):
                self.assertGreaterEqual(aj.DEFAULT_MAX_FRAMES, frames + 1)
                self.assertLessEqual(aj.DEFAULT_MAX_FRAMES, aj.MAX_FRAMES)
                self.assertGreaterEqual(aj.SCROLL_UNTIL_DRAGS, frames)
                self.assertGreaterEqual(aj.SCROLL_UNTIL_MAX_DRAGS, aj.SCROLL_UNTIL_DRAGS)
                _, y1, _, y2 = aj._list_area(page)
                self.assertGreaterEqual(y2 - y1 - move, aj.SCAN_MIN_OVERLAP_PX)
        needed = 5 + aj.SCROLL_TOP_DRAGS * 2.0 + aj.DEFAULT_MAX_FRAMES * 1.2
        self.assertGreaterEqual(aj.DEFAULT_MAX_S, needed)
        self.assertLessEqual(aj.DEFAULT_MAX_S, aj.MAX_S_LIMIT)
        self.assertEqual(aj.MAX_S_LIMIT, 120.0)


class ScrollTopValidation(unittest.TestCase):
    def test_scroll_top_is_accepted_where_scroll_capture_is(self):
        for page in ("archaeology", "cards", "contracts", "challenges", "stats"):
            with self.subTest(page=page):
                job = aj.validate({"by": "a", "why": "b",
                                   "steps": [{"type": "goto", "page": page},
                                             {"type": "scroll_top"}]})
                self.assertEqual(job["steps"][1], {"type": "scroll_top"})

    def test_scroll_top_needs_a_goto_and_a_scrollable_page(self):
        with self.assertRaisesRegex(ValueError, "needs a `goto`"):
            aj.validate({"by": "a", "why": "b", "steps": [{"type": "scroll_top"}]})
        for page in ("store", "prestige", "options"):
            with self.assertRaisesRegex(ValueError, "not scrolled by jobs"):
                aj.validate({"by": "a", "why": "b",
                             "steps": [{"type": "goto", "page": page},
                                       {"type": "scroll_top"}]})

    def test_scroll_top_takes_no_fields_besides_type(self):
        for extra in ({"name": "x"}, {"max_frames": 3}, {"why": "x"}):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(ValueError, "unknown key"):
                    aj.validate({"by": "a", "why": "b",
                                 "steps": [{"type": "goto", "page": "archaeology"},
                                           {"type": "scroll_top", **extra}]})



class ScrollUntilFixtures(JobTestCase):
    """The frames, capture library and step helpers the `scroll_until` tests
    share. Split off so another class can reuse them WITHOUT inheriting the
    tests: a TestCase subclass re-runs every inherited test method, which
    quietly ran all of `ScrollUntil` a second time (PR #252)."""

    LABEL = [50, 708, 218, 736]
    LOW_LABEL = [50, 948, 218, 976]
    CARDS_MARK = [50, 600, 200, 660]
    HEADER = [600, 100, 800, 165]
    AMBIG = [80, 923, 153, 1029]
    ARCH_AMBIG = [300, 400, 340, 430]
    ARCH_MARK = [120, 216, 220, 266]
    ARCH_ABSENT = [240, 450, 360, 490]
    ARCH_TAB = [130, 1415, 320, 1475]
    ARCH_MARK2 = [240, 216, 340, 266]
    RESULTS_KEYS = {"type", "step", "name", "found", "matched", "box", "score",
                    "colour_diff", "stopped_by", "drags", "from_end", "covered",
                    "moves", "nearest", "places", "rejected"}

    def setUp(self):
        super().setUp()
        self.cards = frame(CARDS)
        self.section = frame("agent_jobs/cards_arch_section.png")
        self.low = frame("agent_jobs/cards_arch_section_low.png")
        self.arch = frame(ARCH)
        self.arch_bottom = frame(ARCH_BOTTOM)
        self.stats = frame(STATS)
        self.contracts = frame(CONTRACTS)
        self.lib = "1226-0715-src"
        # A target that is on no page. The Archaeology label is no such target:
        # it is in view on the Cards frame, at a score of 0.892.
        self.nowhere = self.section.copy()
        self.nowhere[708:736, 50:218] = np.random.default_rng(9).integers(
            0, 256, (28, 168, 3), dtype=np.uint8)
        self.bare = self.cards.copy()                # the Cards frame without that label
        self.bare[1270:1320, 40:230] = self.cards[1340:1342, 40:230].mean((0, 1))

    def ref(self, name):
        return f"{self.lib}/{name}"

    def paste(self, img, name, shift=0):
        out = img.copy()
        s = strip(name)
        if shift:
            out[shift:, 870:900] = s[:1600 - shift]
            out[:shift, 870:900] = 0
        else:
            out[:, 870:900] = s
        return out

    def shifted(self, img, page, name, pixels, toward="bottom"):
        """A view whose list content moved `pixels` in `toward`, with a strip."""
        out = img.copy()
        _, y1, _, y2 = aj._list_area(page)
        region = img[y1:y2].copy()
        out[y1:y2] = 0
        if toward == "bottom":
            out[y1:y2 - pixels] = region[pixels:]
        else:
            out[y1 + pixels:y2] = region[:y2 - y1 - pixels]
        return self.paste(out, name)

    def add_captures(self, captures):
        folder = (Path(self.tmp.name) / self.lib).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        result_path = folder / "result.json"
        result = (json.loads(result_path.read_text()) if result_path.exists()
                  else {"id": self.lib, "status": "done", "captures": []})
        for name, img in captures.items():
            path = folder / f"{name}.png"
            self.assertTrue(cv2.imwrite(str(path), img), name)
            result["captures"].append({"name": name, "path": str(path)})
        result_path.write_text(json.dumps(result))

    def start(self, page, step, after=(), captures=None, **fields):
        job_id = self.queue([{"type": "goto", "page": page}, step, *after], **fields)
        self.add_captures(captures or {"label": self.section})
        return job_id

    def run_until(self, page, game, step, after=(), captures=None, proven=None, **fields):
        """`proven` is the end of the list an earlier step confirmed ("top" or
        "end"); the end-to-end tests below run those steps for real."""
        job_id = self.start(page, step, after, captures, **fields)
        if proven is None:
            return self.run_job(game), job_id
        real = aj._Run.goto

        def goto(run, goto_step):
            real(run, goto_step)
            run.list_at = proven
        with mock.patch.object(aj._Run, "goto", new=goto):
            return self.run_job(game), job_id

    def until(self, **fields):
        step = {"type": "scroll_until", "toward": "bottom",
                "why": "find the section label", "name": "scan",
                "found": [{"capture": self.ref("label"), "rect": self.LABEL}]}
        step.update(fields)
        return step

    def saved(self, record, name):
        entry = next(c for c in record["captures"] if c["name"] == name)
        img = cv2.imread(entry["path"])
        self.assertIsNotNone(img, entry)
        return img

    # Colour fixtures cut from the 2026-12-27 Cards scans (frame index 1):
    # 370x145 at x60,y1015 from scan230 holds the silver bar at x80 and the
    # green one at x330 (card tops y 1038, sprites +10,+8 53x48); 90x124 at
    # x322,y948 from scan229 holds the green card alone (card top y 958).
    BARS = "agent_jobs/colour/scan230_bars.png"
    GREEN = "agent_jobs/colour/scan229_green.png"
    BARS_AT = (60, 1015)
    GREEN_AT = (322, 948)
    SILVER = [90, 1046, 143, 1094]

    def cards_with(self, crop, at, strip_name="cards_mid"):
        img = self.paste(frame(CARDS), strip_name)
        x, y = at
        h, w = crop.shape[:2]
        img[y:y + h, x:x + w] = crop
        return img

    def bars_view(self):
        return self.cards_with(frame(self.BARS), self.BARS_AT)

    def green_view(self):
        return self.cards_with(frame(self.GREEN), self.GREEN_AT)

    @staticmethod
    def hue_pair(seed=7):
        """Two 40x28 BGR patches with the same grey and a different hue."""
        rng = np.random.default_rng(seed)
        gray = rng.integers(100, 151, (28, 40)).astype(np.int16)
        true = np.clip(np.stack([gray + 80, gray, gray - 30], axis=2), 0, 255)
        look = np.clip(np.stack([gray, gray + 50, gray - 98], axis=2), 0, 255)
        return true.astype(np.uint8), look.astype(np.uint8)

    def arch_frame(self):
        return self.paste(self.arch, "upgrades_top")


class ScrollUntil(ScrollUntilFixtures):
    """`scroll_until` (docs/AGENT_JOBS_V2.md 4.5): drag a list until a picture
    matches inside the list area, or the list is seen to its end."""

    def test_found_without_any_drag_is_saved_and_the_next_tap_uses_it(self):
        game = ThumbGame([self.section], state=CARDS)
        record, job_id = self.run_until(
            "cards", game, self.until(name="arch_section"),
            after=[{"type": "tap", "why": "tap the section",
                    "anchor": {"capture": self.ref("label"), "rect": self.LABEL}},
                   {"type": "capture", "name": "after"}])
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["steps_done"], 4)
        self.assertEqual(record["failed_step"], None)
        result = record["results"][0]
        self.assertEqual(result, {
            "type": "scroll_until", "step": 2, "name": "arch_section",
            "found": True, "matched": "found[0]", "box": self.LABEL,
            "score": result["score"], "colour_diff": result["colour_diff"],
            "stopped_by": None, "drags": 0,
            "from_end": False, "covered": True, "moves": [], "nearest": None,
            "places": 1, "rejected": None})
        self.assertGreater(result["score"], 0.99)
        self.assertEqual(result["colour_diff"], 0.0)
        self.assertEqual(game.scrolls, [])
        self.assertEqual([c["name"] for c in record["captures"]],
                         ["arch_section", "after"])
        saved = self.saved(record, "arch_section")
        self.assertEqual(saved.shape[:2], (1600, 900))
        from core.vision import find_template_detail
        detail = find_template_detail(
            saved, cv2.cvtColor(self.section[708:736, 50:218], cv2.COLOR_BGR2GRAY),
            roi=(0, 494, 888, 1360), threshold=0.9)
        self.assertEqual((detail["best"]["x"], detail["best"]["y"]), (50, 708))
        self.assertIn((134, 722), game.taps)
        self.assertTrue(any("scroll_until arch_section: found true (found[0] box "
                            "[50, 708, 218, 736]" in line for line in self.logged))
        # The job result can be read back from disk after it finishes.
        self.assertEqual(aj.result(job_id)["status"], "done")

    def test_found_without_any_drag_on_the_upgrades_page(self):
        game = ThumbGame([self.arch])
        record, _job_id = self.run_until(
            "archaeology", game,
            self.until(toward="bottom",
                       found=[{"capture": self.ref("upgrades"), "rect": self.ARCH_MARK}]),
            captures={"label": self.section, "upgrades": self.arch})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertIs(result["found"], True)
        self.assertEqual(result["matched"], "found[0]")
        self.assertEqual(result["box"], self.ARCH_MARK)
        self.assertEqual((result["drags"], result["stopped_by"]), (0, None))
        self.assertEqual(game.scrolls, [])

    def test_found_after_two_drags_matches_the_final_frame(self):
        game = ThumbGame(
            [self.paste(self.bare, "cards_top")], state=CARDS,
            up_frames=[self.paste(self.bare, "cards_mid"),
                       self.paste(self.section, "cards_end")])
        calls = []
        original = game.scroll

        def record_scroll(direction, **kw):
            calls.append((direction, kw))
            return original(direction, **kw)
        game.scroll = record_scroll
        job_id = self.start("cards", self.until(name="arch_section"))
        record = self.run_job(game)
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["drags"],
                          result["stopped_by"]), (True, "found[0]", 2, None))
        self.assertEqual(result["box"], self.LABEL)
        area = screens.get("cards")["scroll"]
        up = ("up", {"area": area, "distance": aj.LIST_DRAG_PX,
                     "duration_ms": aj.LIST_DRAG_MS})
        restore = ("down", {"area": area, "distance": aj.SCROLL_TOP_DRAG_PX,
                            "duration_ms": aj.SCROLL_TOP_DRAG_MS})
        # two up for the search, then three down for the restore (the last view
        # is still cards_end, so the top is never confirmed)
        self.assertEqual(calls, [up, up, restore, restore, restore])
        self.assertEqual(game.sleeps.count(0.6), 5)
        saved = self.saved(record, "arch_section")
        self.assertEqual(scrollbar.thumb(saved, screens.get("cards")["track"]),
                         (1145, 1359))
        self.assertTrue(any("2 drag(s)" in line for line in self.logged))
        self.assertEqual(aj.result(job_id)["status"], "done")

    def test_a_tap_after_scroll_until_movement_lands_at_the_new_place(self):
        top = self.paste(self.bare, "cards_top")
        mid = self.paste(self.bare, "cards_mid")
        end = self.shifted(self.section, "cards", "cards_end", 100)
        game = ThumbGame([top], state=CARDS, up_frames=[mid, end])
        record, _job_id = self.run_until(
            "cards", game, self.until(name="arch_section"),
            after=[{"type": "tap", "why": "tap the section",
                    "anchor": {"capture": self.ref("label"),
                               "rect": self.LABEL}}])
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"],
                          result["drags"]),
                         (True, "found[0]", [50, 608, 218, 636], 2))
        tap = record["results"][1]
        self.assertEqual((tap["type"], tap["moved"], tap["at"]),
                         ("tap", [0, -100], [134, 622]))
        self.assertIn((134, 622), game.taps)
        self.assertNotIn((134, 722), game.taps)
        self.assertEqual(record["steps_done"], 3)

    def test_found_after_two_drags_on_the_archaeology_upgrades_list(self):
        game = ThumbGame(
            [self.paste(self.arch, "upgrades_top")],
            up_frames=[self.paste(self.arch, "upgrades_mid"),
                       self.paste(self.arch_bottom, "upgrades_mid")])
        record, _job_id = self.run_until(
            "archaeology", game,
            self.until(found=[{"capture": self.ref("section_bottom"),
                               "rect": self.ARCH_ABSENT}], name="bottom_section"),
            captures={"section_bottom": self.arch_bottom})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["drags"]),
                         (True, "found[0]", 2))
        self.assertEqual(result["box"], self.ARCH_ABSENT)
        self.assertGreater(result["score"], 0.99)
        self.assertEqual(game.scrolls, ["up", "up", "down", "down", "down"])
        # the restore: three down drags leave the thumb in the middle (upgrades_mid)
        self.assertIs(record["restored"], False)
        self.assertEqual(self.saved(record, "bottom_section").shape[:2], (1600, 900))

    def test_found_wins_over_absent_and_found_conditions_are_tried_in_order(self):
        # Cards: found[0] is not on the frame, found[1] is; absent[0] is too.
        game = ThumbGame([self.section], state=CARDS)
        record, _job_id = self.run_until(
            "cards", game,
            self.until(found=[{"capture": self.ref("cards"), "rect": self.CARDS_MARK},
                              {"capture": self.ref("label"), "rect": self.LABEL}],
                       absent=[{"capture": self.ref("label"), "rect": self.LABEL}]),
            captures={"label": self.section, "cards": self.cards})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"]),
                         (True, "found[1]", self.LABEL))
        self.assertEqual((result["drags"], result["stopped_by"]), (0, None))
        # Archaeology: both found conditions match; the first wins.
        game = ThumbGame([self.arch])
        record, _job_id = self.run_until(
            "archaeology", game,
            self.until(found=[{"capture": self.ref("upgrades"), "rect": self.ARCH_MARK},
                              {"capture": self.ref("upgrades"), "rect": self.ARCH_MARK2}],
                       absent=[{"capture": self.ref("upgrades"), "rect": self.ARCH_MARK}]),
            captures={"upgrades": self.arch})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"]),
                         (True, "found[0]", self.ARCH_MARK))
        self.assertEqual(result["drags"], 0)

    def test_a_near_match_is_no_proof_that_the_target_is_absent(self):
        # The label is in view, but the picture of it is blurred: between
        # SCROLL_UNTIL_NEAR and SCROLL_UNTIL_SCORE.
        blurred = {"label": cv2.GaussianBlur(self.section, (0, 0), 0.9)}
        top = self.paste(self.cards, "cards_top")
        mid = self.shifted(top, "cards", "cards_mid", 100)
        end = self.shifted(mid, "cards", "cards_end", 100)
        record, _job_id = self.run_until(
            "cards", ThumbGame([top], state=CARDS, up_frames=[mid, end, end]),
            self.until(name="scan"), after=[{"type": "capture", "name": "after"}],
            captures=blurred, proven="top")
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["from_end"],
                          result["covered"]), (None, "end_of_list", True, True))
        self.assertEqual(result["nearest"]["condition"], "found[0]")
        self.assertGreater(result["nearest"]["score"], aj.SCROLL_UNTIL_NEAR)
        self.assertLess(result["nearest"]["score"], aj.SCROLL_UNTIL_SCORE)
        self.assertLess(result["nearest"]["colour_diff"], aj.SCROLL_UNTIL_COLOUR)
        self.assertFalse(any("in other colours" in line for line in self.logged))
        self.assertIn(result["nearest"]["box"][:2], ([50, 1281], [50, 1181], [50, 1081]))
        self.assertNotIn("after", [c["name"] for c in record["captures"]])
        self.assertTrue(any("nearest found[0] 0.8" in line for line in self.logged))
        # An `absent` landmark does not outweigh it.
        record, _job_id = self.run_until(
            "cards", ThumbGame([self.cards], state=CARDS),
            self.until(absent=[{"capture": self.ref("cards"), "rect": self.CARDS_MARK}]),
            captures={**blurred, "cards": self.cards})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["stopped_by"]),
                         (None, "absent[0]", "absent"))
        # Measured on two Cards scans: true headings from 0.859, wrong places to 0.817.
        self.assertGreater(aj.SCROLL_UNTIL_NEAR, 0.817)
        self.assertLess(aj.SCROLL_UNTIL_NEAR, aj.SCROLL_UNTIL_SCORE)
        self.assertLess(aj.SCROLL_UNTIL_SCORE, 0.859)

    def test_a_label_drawn_a_fraction_of_a_pixel_lower_is_found(self):
        # The Cards frame shows the Archaeology label at a score of 0.892. This
        # read as "not there" until 2026-12-27, then as `inconclusive`.
        record, _job_id = self.run_until(
            "cards", ThumbGame([self.cards], state=CARDS), self.until())
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["score"], result["box"][:2]),
                         (True, 0.892, [50, 1281]))
        self.assertLess(result["colour_diff"], 30)

    def test_a_poor_score_or_a_near_absent_picture_leaves_the_miss_proven(self):
        top = self.paste(self.cards, "cards_top")
        end = self.shifted(top, "cards", "cards_end", 100)
        blurred = cv2.GaussianBlur(self.section, (0, 0), 2.2)     # the label, but hardly
        for label, captures, step in (
                ("poor", {"label": blurred}, self.until()),
                ("near absent", {"label": self.nowhere, "real": self.section},
                 self.until(absent=[{"capture": self.ref("real"), "rect": self.LABEL}]))):
            with self.subTest(case=label):
                record, _job_id = self.run_until(
                    "cards", ThumbGame([top], state=CARDS, up_frames=[end, end]), step,
                    captures=captures, proven="top")
                result = record["results"][0]
                self.assertIs(result["found"], False)
                # Reported all the same, so that the limit can be judged later.
                self.assertEqual(result["nearest"]["condition"], "found[0]")
                self.assertLess(result["nearest"]["score"], aj.SCROLL_UNTIL_NEAR)
                self.assertFalse(any("nearest" in line for line in self.logged))

    def test_the_near_limit_and_the_best_place_use_the_unrounded_score(self):
        from core import vision
        real = vision.find_template_detail
        top = self.paste(self.cards, "cards_top")
        end = self.shifted(top, "cards", "cards_end", 100)
        for raw, found in ((0.8196, False), (0.8204, None)):      # both are reported as 0.82
            def detail(*args, **kwargs):
                answer = real(*args, **kwargs)
                if answer["found"] or not answer["best"]:
                    return answer
                return {**answer, "score": raw, "best": {**answer["best"], "score": raw}}
            with self.subTest(raw=raw), mock.patch("core.vision.find_template_detail", detail):
                record, _job_id = self.run_until(
                    "cards", ThumbGame([top], state=CARDS, up_frames=[end, end]), self.until(),
                    captures={"label": self.nowhere}, proven="top")
                result = record["results"][0]
                self.assertIs(result["found"], found)
                self.assertEqual(result["nearest"]["score"], 0.82)
        # Two places that round to the same score: the better one is kept.
        nearest = {}
        cond = {"group": "found", "label": "found[0]", "gray": None, "patch": None}
        for raw, y in ((0.8916, 300), (0.8924, 500), (0.8921, 700)):
            answer = {"found": False, "score": raw, "places": [],
                      "best": {"x": 50, "y": y, "w": 100, "h": 30, "score": raw}}
            with mock.patch("core.vision.find_template_detail", return_value=answer):
                aj._Run._until_match(None, None, [cond], (0, 0, 900, 1600), {"why": "test"}, nearest)
        self.assertEqual(nearest["box"], [50, 500, 150, 530])

    def test_moves_are_recorded_and_the_first_gap_keeps_its_frames(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.shifted(top, "cards", "cards_mid", 100)
        gap = self.paste(self.section, "cards_mid", shift=40)     # nothing in common
        end = self.shifted(gap, "cards", "cards_end", 60)
        record, _job_id = self.run_until(
            "cards", ThumbGame([top], state=CARDS, up_frames=[mid, mid, gap, end, end]),
            self.until(name="scan"), captures={"label": self.nowhere}, proven="top")
        result = record["results"][0]
        # One entry per drag, so that a position in it is the drag's number.
        self.assertEqual(result["moves"], [100, 0, None, 60, 0])
        self.assertEqual((result["found"], result["covered"], result["drags"]), (None, False, 5))
        self.assertEqual([c["name"] for c in record["captures"]],
                         ["scan-gap-before", "scan-gap-after", "scan"])
        for name, view in (("scan-gap-before", mid), ("scan-gap-after", gap)):
            self.assertTrue(np.array_equal(self.saved(record, name), view), name)
        # Second input class: two gaps on Archaeology, one pair of frames.
        one, two = self.paste(self.arch, "upgrades_top"), self.paste(self.arch, "upgrades_mid")
        with mock.patch("core.list_motion.list_motion", side_effect=[None, 300, None]):
            record, _job_id = self.run_until(
                "archaeology", ThumbGame([one], up_frames=[two, one, two]),
                self.until(max_drags=3), captures={"label": self.nowhere})
        self.assertEqual(record["results"][0]["moves"], [None, 300, None])
        self.assertEqual(len(record["captures"]), 3)

    def test_a_small_move_under_the_same_thumb_is_no_zero(self):
        top = self.paste(self.cards, "cards_mid")
        near = self.shifted(top, "cards", "cards_mid", 7)          # 1 px of thumb or less
        record, _job_id = self.run_until(
            "cards", ThumbGame([top], state=CARDS, up_frames=[near, near]),
            self.until(name="scan"), captures={"label": self.nowhere})
        self.assertEqual(record["results"][0]["moves"], [7, 0])
        # Too small to hide anything, so no gap frames either.
        self.assertIs(record["results"][0]["covered"], True)
        self.assertEqual([c["name"] for c in record["captures"]], ["scan"])
        # Second input class: the thumb stays, but the pixels do not say how far.
        other = self.paste(self.section, "cards_mid", shift=0)
        record, _job_id = self.run_until(
            "cards", ThumbGame([top], state=CARDS, up_frames=[other]),
            self.until(name="scan", max_drags=1), captures={"label": self.nowhere})
        self.assertEqual(record["results"][0]["moves"], [None])
        self.assertIs(record["results"][0]["covered"], True)       # the thumb bounds it

    def test_the_scrollbar_thumb_settles_an_ambiguous_move_on_cards(self):
        # Job 1227-0554-h9d's real pair: 502 px, with -400 px supported too.
        # The thumb moved 540 -> 617, so the move is measured and the pair
        # counts as covered; without Cards' ratio neither is true.
        before = scan_view("cards", "cards_top", crop="cards_gap_before.png")
        after = scan_view("cards", "cards_top", crop="cards_gap_after.png",
                          strip_shift=77)
        ratio = screens.get("cards")["px_per_thumb"]
        for setting, moves, covered in ((ratio, [502], True), (None, [None], False)):
            with self.subTest(px_per_thumb=setting):
                game = ThumbGame([before], state=CARDS, up_frames=[after])
                with mock.patch.dict(screens.PAGES["cards"], {"px_per_thumb": setting}):
                    record, _job_id = self.run_until(
                        "cards", game, self.until(name="scan", max_drags=1),
                        captures={"label": self.nowhere}, proven="top")
                self.assertEqual(record["status"], "inconclusive", record["error"])
                result = record["results"][0]
                self.assertEqual((result["moves"], result["covered"]), (moves, covered))

    def test_absent_stops_the_job_before_any_drag_and_later_steps_do_not_run(self):
        game = ThumbGame([self.cards], state=CARDS)
        record, _job_id = self.run_until(
            "cards", game,
            self.until(name="scan", absent=[{"capture": self.ref("cards"), "rect": self.CARDS_MARK}]),
            after=[{"type": "capture", "name": "after"}],
            captures={"label": self.nowhere, "cards": self.cards})
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["steps_done"], 2)
        self.assertEqual([c["name"] for c in record["captures"]], ["scan"])
        result = record["results"][0]
        self.assertEqual(result, {
            "type": "scroll_until", "step": 2, "name": "scan",
            "found": False, "matched": "absent[0]", "box": self.CARDS_MARK,
            "score": result["score"], "colour_diff": result["colour_diff"],
            "stopped_by": "absent", "drags": 0,
            "from_end": False, "covered": True, "moves": [], "nearest": result["nearest"],
            "places": 0, "rejected": None})
        self.assertEqual(result["colour_diff"], 0.0)
        self.assertLess(result["nearest"]["score"], 0.5)
        self.assertIsNone(result["nearest"]["colour_diff"])
        self.assertGreater(result["score"], 0.99)
        self.assertEqual(game.scrolls, [])
        self.assertEqual(self.saved(record, "scan").shape[:2], (1600, 900))
        self.assertTrue(any("scroll_until answered at step 2" in line
                            and "1 later step(s) do not run" in line
                            for line in self.logged), self.logged)
        self.assertIsNone(record["error"])

    def test_absent_after_one_drag_stops_it_on_another_page(self):
        game = ThumbGame([self.arch],
                         up_frames=[self.paste(self.arch_bottom, "upgrades_mid")])
        record, _job_id = self.run_until(
            "archaeology", game,
            self.until(absent=[{"capture": self.ref("bottom"), "rect": self.ARCH_ABSENT}]),
            captures={"label": self.nowhere, "bottom": self.arch_bottom})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["stopped_by"],
                          result["drags"]), (False, "absent[0]", "absent", 1))
        self.assertIs(result["from_end"], False)
        self.assertIs(result["covered"], False)
        self.assertEqual(result["box"], self.ARCH_ABSENT)
        self.assertEqual(game.scrolls, ["up", "down", "down", "down"])
        self.assertIs(record["restored"], False)      # the thumb stays mid-list

    def test_end_of_list_by_the_thumb_on_cards(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.shifted(top, "cards", "cards_mid", 100)
        end = self.shifted(mid, "cards", "cards_end", 100)
        game = ThumbGame([top], state=CARDS, up_frames=[mid, end, end])
        record, _job_id = self.run_until(
            "cards", game, self.until(name="scan"),
            after=[{"type": "capture", "name": "after"}], captures={"label": self.nowhere}, proven="top")
        self.assertEqual(record["status"], "done", record["error"])
        self.assertEqual(record["steps_done"], 2)
        self.assertEqual([c["name"] for c in record["captures"]], ["scan"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"],
                          result["score"], result["stopped_by"], result["drags"]),
                         (False, None, None, None, "end_of_list", 3))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], True)
        self.assertEqual(game.scrolls, ["up", "up", "up", "down", "down", "down"])
        # three up for the search, three down for the restore (not confirmed)
        self.assertEqual(game.sleeps.count(0.6), 6)
        self.assertEqual(scrollbar.thumb(self.saved(record, "scan"),
                                         screens.get("cards")["track"]), (1145, 1359))
        self.assertTrue(any("scroll_until answered at step 2" in line
                            for line in self.logged), self.logged)
        self.assertTrue(any("end_of_list" in line and "from_end true, covered true" in line
                            for line in self.logged), self.logged)

    def test_end_of_list_by_the_thumb_on_contracts(self):
        top = self.paste(self.contracts, "contracts_top")
        mid = self.shifted(top, "contracts", "contracts_mid", 100)
        end = self.shifted(mid, "contracts", "contracts_end", 100)
        game = ThumbGame([top], state=CONTRACTS, up_frames=[mid, end, end])
        game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (667, 932)): CONTRACTS}
        record, _job_id = self.run_until(
            "contracts", game, self.until(name="scan"), captures={"label": self.nowhere}, proven="top")
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (False, "end_of_list", 3))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], True)
        self.assertEqual(scrollbar.thumb(self.saved(record, "scan"),
                                         screens.get("contracts")["track"]),
                         (1180, 1377))

    def test_a_dropped_drag_then_movement_is_not_the_end_and_resets_the_still_count(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.shifted(top, "cards", "cards_mid", 100)
        end = self.shifted(mid, "cards", "cards_end", 100)
        # Drags: no movement, movement, no movement, reach bottom, stay at bottom.
        game = ThumbGame([top], state=CARDS,
                         up_frames=[top, mid, mid, end, end])
        record, _job_id = self.run_until(
            "cards", game, self.until(max_drags=5), captures={"label": self.nowhere}, proven="top")
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (False, "end_of_list", 5))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], True)

    def test_a_dropped_drag_toward_the_top_does_not_end_the_search(self):
        end = self.paste(self.cards, "cards_end")
        mid = self.shifted(end, "cards", "cards_mid", 100, toward="top")
        top = self.shifted(mid, "cards", "cards_top", 100, toward="top")
        game = ThumbGame([end, mid, top, top], state=CARDS, drop={1})
        record, _job_id = self.run_until(
            "cards", game, self.until(toward="top"), captures={"label": self.nowhere}, proven="end")
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (False, "end_of_list", 4))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], True)
        self.assertEqual(game.down_drags, 5)          # 4 for the search, 1 for the restore

    def test_two_dropped_drags_are_inconclusive_and_save_the_last_frame(self):
        top = self.paste(self.cards, "cards_top")
        game = ThumbGame([top], state=CARDS, up_frames=[top, top, top])
        record, job_id = self.run_until(
            "cards", game, self.until(name="scan"),
            after=[{"type": "capture", "name": "after"}], captures={"label": self.nowhere})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        self.assertEqual(record["steps_done"], 2)
        self.assertEqual(record["failed_step"], None)
        self.assertIsNone(record["error"])
        self.assertEqual([c["name"] for c in record["captures"]], ["scan"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"],
                          result["score"], result["stopped_by"], result["drags"]),
                         (None, None, None, None, "no_movement", 2))
        self.assertEqual(game.scrolls, ["up", "up", "down"])   # the last is the restore at the top
        self.assertEqual(self.saved(record, "scan").shape[:2], (1600, 900))
        self.assertIs(record["restored"], True)
        self.assertTrue(any("found null" in line and "no_movement" in line
                            for line in self.logged), self.logged)
        self.assertTrue(any("scroll_until answered at step 2" in line
                            for line in self.logged), self.logged)
        self.assertEqual(aj.result(job_id)["status"], "inconclusive")

    def test_two_dropped_drags_toward_the_top_are_no_movement_not_end(self):
        mid = self.paste(self.cards, "cards_mid")
        game = ThumbGame([mid, mid, mid], state=CARDS)
        record, _job_id = self.run_until(
            "cards", game, self.until(toward="top"), captures={"label": self.nowhere})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "no_movement", 2))
        self.assertEqual(game.down_drags, 5)          # 2 for the search, 3 for the restore

    def test_max_drags_is_inconclusive_and_saves_the_last_frame(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.paste(self.cards, "cards_mid")
        game = ThumbGame([top], state=CARDS,
                         up_frames=[mid, top, mid, top])
        record, _job_id = self.run_until(
            "cards", game, self.until(max_drags=3),
            after=[{"type": "capture", "name": "after"}], captures={"label": self.nowhere})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        self.assertEqual([c["name"] for c in record["captures"]],
                         ["scan-gap-before", "scan-gap-after", "scan"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["stopped_by"],
                          result["drags"]), (None, None, "max_drags", 3))
        self.assertEqual(game.scrolls, ["up", "up", "up", "down", "down", "down"])
        self.assertIs(record["restored"], False)
        self.assertEqual(scrollbar.thumb(self.saved(record, "scan"),
                                         screens.get("cards")["track"]), (832, 1071))

    def test_max_drags_on_the_upgrades_list_is_inconclusive(self):
        game = ThumbGame([self.paste(self.arch, "upgrades_top")],
                         up_frames=[self.paste(self.arch, "upgrades_mid"),
                                    self.paste(self.arch, "upgrades_top")])
        record, _job_id = self.run_until(
            "archaeology", game, self.until(max_drags=2))
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "max_drags", 2))

    def test_page_without_a_track_is_no_movement_not_end(self):
        game = ThumbGame([self.stats, self.stats], state=STATS)
        game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (167, 1200)): STATS}
        record, _job_id = self.run_until("stats", game, self.until())
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "no_movement", 2))
        # Toward the top, the same alike views are also no_movement.
        game = ThumbGame([self.stats, self.stats], state=STATS)
        game.BUTTONS = {**FakeGame.BUTTONS, ("main_menu", (167, 1200)): STATS}
        record, _job_id = self.run_until(
            "stats", game, self.until(toward="top"))
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "no_movement", 2))

    def test_toward_top_reaches_a_confirmed_top_on_cards_and_upgrades(self):
        end = self.paste(self.cards, "cards_end")
        mid = self.shifted(end, "cards", "cards_mid", 100, toward="top")
        top = self.shifted(mid, "cards", "cards_top", 100, toward="top")
        game = ThumbGame([end, mid, top, top], state=CARDS)
        record, _job_id = self.run_until("cards", game, self.until(toward="top"), captures={"label": self.nowhere}, proven="end")
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["stopped_by"],
                          result["drags"]), (False, None, "end_of_list", 3))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], True)
        area = screens.get("cards")["scroll"]
        self.assertEqual(game.drag_kwargs[:3],
                         [{"area": area, "distance": aj.LIST_DRAG_PX,
                           "duration_ms": aj.LIST_DRAG_MS}] * 3)
        # the three search drags, then the restore's confirming drag at the top
        self.assertEqual(game.drag_kwargs[3], {"area": area,
                                              "distance": aj.SCROLL_TOP_DRAG_PX,
                                              "duration_ms": aj.SCROLL_TOP_DRAG_MS})
        self.assertEqual(game.sleeps.count(0.6), 4)
        self.assertIs(record["restored"], True)
        self.assertEqual(scrollbar.thumb(self.saved(record, "scan"),
                                         screens.get("cards")["track"]), (540, 779))
        # Second input class: the Upgrades list top is data, not a constant.
        bottom = self.paste(self.arch, "upgrades_mid", shift=1360 - 586)
        top = self.shifted(bottom, "archaeology", "upgrades_top", 200, toward="top")
        game = ThumbGame([bottom, top, top])
        record, _job_id = self.run_until("archaeology", game,
                                         self.until(toward="top"), captures={"label": self.nowhere}, proven="end")
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (False, "end_of_list", 2))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], True)
        self.assertEqual(scrollbar.thumb(self.saved(record, "scan"),
                                         screens.get("archaeology")["track"]),
                         (216, 342))

    def test_toward_top_already_at_the_top_cannot_prove_the_list_was_covered(self):
        top = self.paste(self.arch, "upgrades_top")
        game = ThumbGame([top, top])
        record, _job_id = self.run_until("archaeology", game,
                                         self.until(toward="top"), proven="end")
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "end_of_list", 1))
        self.assertIs(result["from_end"], False)
        self.assertIs(result["covered"], True)
        self.assertEqual(game.down_drags, 2)          # 1 for the search, 1 for the restore

    def test_toward_top_needs_the_confirming_drag(self):
        end = self.paste(self.cards, "cards_end")
        mid = self.paste(self.cards, "cards_mid")
        top = self.paste(self.cards, "cards_top")
        game = ThumbGame([end, mid, top, top], state=CARDS)
        record, _job_id = self.run_until(
            "cards", game, self.until(toward="top", max_drags=2), captures={"label": self.nowhere})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "max_drags", 2))
        self.assertEqual(game.down_drags, 3)          # 2 for the search, 1 for the restore

    def test_an_upgrades_thumb_at_the_idols_top_is_not_a_top(self):
        near = self.paste(self.arch, "upgrades_mid", shift=497 - 457)
        game = ThumbGame([near, near])
        record, _job_id = self.run_until("archaeology", game,
                                         self.until(toward="top"))
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "no_movement", 2))

    def test_scroll_top_and_scroll_until_share_the_top_rule(self):
        top = self.paste(self.arch, "upgrades_top")
        mid = self.paste(self.arch, "upgrades_mid")
        bottom = self.paste(self.arch, "upgrades_mid", shift=1360 - 586)
        bottom_next = self.shifted(bottom, "archaeology", "upgrades_top", 200,
                                   toward="top")
        made = []
        real = aj._TopSeeker

        def makes(tops):
            made.append(tuple(tops))
            return real(tops)
        with mock.patch.object(aj, "_TopSeeker", new=makes):
            self.start("archaeology", {"type": "scroll_top"})
            record = self.run_job(ThumbGame([mid, top, top]))
            self.assertEqual(record["status"], "done", record["error"])
            record, _job_id = self.run_until(
                "archaeology", ThumbGame([bottom, bottom_next, bottom_next]),
                self.until(toward="top"), captures={"label": self.nowhere}, proven="end")
            self.assertEqual(record["status"], "done", record["error"])
        # the scroll_top step, the scroll_until search, and the list restore
        self.assertEqual(len(made), 3)

    def test_a_match_in_the_header_or_tab_strip_does_not_count(self):
        # Cards header: the patch is in the frame, outside the list area.
        game = ThumbGame([self.paste(self.cards, "cards_top")], state=CARDS,
                         up_frames=[self.paste(self.cards, "cards_mid"),
                                    self.paste(self.cards, "cards_top")])
        record, _job_id = self.run_until(
            "cards", game,
            self.until(max_drags=2, found=[{"capture": self.ref("cards"), "rect": self.HEADER}]),
            captures={"cards": self.cards})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["stopped_by"]),
                         (None, None, "max_drags"))
        self.assertEqual(result["drags"], 2)
        # Archaeology tab strip: also in the frame, below the track.
        game = ThumbGame([self.paste(self.arch, "upgrades_mid")],
                         up_frames=[self.paste(self.arch, "upgrades_top"),
                                    self.paste(self.arch, "upgrades_mid")])
        record, _job_id = self.run_until(
            "archaeology", game,
            self.until(max_drags=2, found=[{"capture": self.ref("upgrades"), "rect": self.ARCH_TAB}]),
            captures={"upgrades": self.arch})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "max_drags", 2))

    def test_a_match_partly_outside_the_list_area_does_not_count(self):
        from core import vision
        partial = {"found": True, "score": 0.99, "threshold": 0.9,
                   "best": {"x": 860, "y": 600, "w": 40, "h": 30, "cx": 880,
                            "cy": 615, "score": 0.99},
                   "second": None, "roi": [0, 494, 888, 1360],
                   "image_size": [900, 1600], "template_size": [168, 28],
                   "reason": None}
        partial["places"] = [partial["best"]]
        game = ThumbGame([self.paste(self.cards, "cards_top")], state=CARDS,
                         up_frames=[self.paste(self.cards, "cards_mid")])
        with mock.patch.object(vision, "find_template_detail", return_value=partial):
            record, _job_id = self.run_until("cards", game, self.until(max_drags=1))
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"],
                          result["stopped_by"], result["drags"]),
                         (None, None, None, "max_drags", 1))

    def test_not_unique_condition_is_refused(self):
        # Two places with the right colours: a copy of the card pasted onto
        # the place of another card it already matched in grey (that other
        # card was a different colour, so it alone no longer refuses).
        two = self.section.copy()
        two[798:904, 80:153] = self.section[923:1029, 80:153]
        game = ThumbGame([two], state=CARDS)
        job_id = self.start(
            "cards", self.until(found=[{"capture": self.ref("cards"), "rect": self.AMBIG}]),
            captures={"cards": two})
        record = self.run_job(game)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["failed_step"], "2 (scroll_until)")
        for needle in ("found[0]: anchor is covered or not unique",
                       "matches 1.00 and 1.00",
                       "margin 0.05", "find the section label"):
            self.assertIn(needle, record["error"])
        self.assertEqual(game.scrolls, [])
        self.assertEqual(record["results"], [])
        self.assertEqual(aj.result(job_id)["status"], "failed")
        # Second input class: an ambiguous absent condition on Archaeology.
        arch = self.arch
        game = ThumbGame([arch])
        record, _job_id = self.run_until(
            "archaeology", game,
            self.until(found=[{"capture": self.ref("label"), "rect": self.LABEL}],
                       absent=[{"capture": self.ref("upgrades"), "rect": self.ARCH_AMBIG}]),
            captures={"label": self.section, "upgrades": arch})
        self.assertEqual(record["status"], "failed")
        self.assertIn("absent[0]: anchor is covered or not unique", record["error"])
        self.assertEqual(game.scrolls, [])

    def test_silver_is_found_beside_the_green_lookalike(self):
        both = self.bars_view()
        from core.vision import find_template_detail
        gray = cv2.cvtColor(both[1046:1094, 90:143], cv2.COLOR_BGR2GRAY)
        detail = find_template_detail(both, gray, roi=(0, 494, 888, 1360),
                                      threshold=aj.SEEN_THRESHOLD)
        green = next(p for p in detail["places"] if (p["x"], p["y"]) == (340, 1046))
        self.assertGreater(green["score"], 0.95)      # scores over 0.90 in grey
        record, _job_id = self.run_until(
            "cards", ThumbGame([both], state=CARDS),
            self.until(found=[{"capture": self.ref("cards"), "rect": self.SILVER}]),
            captures={"label": self.nowhere, "cards": both})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"]),
                         (True, "found[0]", self.SILVER))
        self.assertGreater(result["score"], 0.99)
        self.assertEqual(result["colour_diff"], 0.0)
        self.assertIsNone(result["nearest"])

    def test_silver_in_a_view_with_only_the_green_bar_is_a_colour_miss(self):
        # From a confirmed top and the end of the list, the miss would be
        # proven (found false); the grey place in the wrong colour makes it
        # inconclusive instead.
        top = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_top")
        end = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_end")
        game = ThumbGame([top], state=CARDS, up_frames=[end, end])
        record, _job_id = self.run_until(
            "cards", game,
            self.until(name="scan",
                       found=[{"capture": self.ref("cards"), "rect": self.SILVER}]),
            captures={"label": self.nowhere, "cards": self.bars_view()}, proven="top")
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"],
                          result["score"], result["colour_diff"], result["stopped_by"]),
                         (None, None, None, None, None, "end_of_list"))
        self.assertIs(result["from_end"], True)
        nearest = result["nearest"]
        self.assertEqual((nearest["condition"], nearest["box"]),
                         ("found[0]", [340, 966, 393, 1014]))
        self.assertGreater(nearest["score"], 0.95)
        self.assertLess(nearest["score"], 0.99)
        self.assertEqual(nearest["colour_diff"], 75.0)
        self.assertTrue(any("in other colours (75.0)" in line for line in self.logged))
        self.assertGreater(nearest["colour_diff"], aj.SCROLL_UNTIL_COLOUR)

    def test_a_miss_carries_the_best_place_in_the_wrong_colours(self):
        # The automator's ask (2026-12-27): a result should say what it beat
        # or refused, so a reader can check the colour claim without going
        # back to the frame themselves.
        top = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_top")
        end = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_end")
        game = ThumbGame([top], state=CARDS, up_frames=[end, end])
        record, _job_id = self.run_until(
            "cards", game,
            self.until(name="scan",
                       found=[{"capture": self.ref("cards"), "rect": self.SILVER}]),
            captures={"label": self.nowhere, "cards": self.bars_view()}, proven="top")
        rejected = record["results"][0]["rejected"]
        self.assertIsNotNone(rejected, "the wrong-colour place must reach the result")
        self.assertEqual(rejected["box"], [340, 966, 393, 1014])
        self.assertEqual(rejected["colour_diff"], 75.0)
        self.assertGreater(rejected["colour_diff"], aj.SCROLL_UNTIL_COLOUR)
        self.assertGreater(rejected["score"], aj.SCROLL_UNTIL_SCORE)
        self.assertTrue(any("best in other colours" in line for line in self.logged))

    def test_a_hit_counts_the_candidates_it_chose_between(self):
        # A different input class from the test above: this one FINDS the card,
        # where `nearest` is never recorded, and the count is the only evidence
        # of how crowded the frame was. Chrome matched 26 places offline, a
        # framed sprite 4-8, so the count separates a framing error from a
        # genuine absence (2026-12-27).
        top = self.cards_with(frame(self.BARS), self.BARS_AT, strip_name="cards_top")
        game = ThumbGame([top], state=CARDS)
        record, _job_id = self.run_until(
            "cards", game,
            self.until(name="scan",
                       found=[{"capture": self.ref("cards"), "rect": self.SILVER}]),
            captures={"label": self.nowhere, "cards": self.bars_view()}, proven="top")
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertIs(result["found"], True)
        self.assertIsNotNone(result["places"], "a hit must still say how many places it saw")
        self.assertGreaterEqual(result["places"], 1)
        self.assertLess(result["places"], aj.UNTIL_CROWDED_PLACES,
                        "a tightly framed sprite is not a crowded frame")

    def test_both_fields_cover_a_found_picture_after_the_one_that_answered(self):
        # The input class every other fixture misses: TWO found pictures,
        # where the FIRST answers. The decision stops there, so a survey taken
        # inside that loop reports only the answering picture and hides the
        # second one -- exactly the inference `places` exists to prevent
        # (automator and CodeRabbit on PR #236).
        view = self.green_view()
        top = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_top")
        green_bar = {"capture": self.ref("green"), "rect": [340, 966, 393, 1014]}
        silver = {"capture": self.ref("cards"), "rect": self.SILVER}
        shots = {"label": self.nowhere, "green": view, "cards": self.bars_view()}

        record, _job_id = self.run_until(
            "cards", ThumbGame([top], state=CARDS),
            self.until(name="scan", found=[green_bar]), captures=shots, proven="top")
        self.assertEqual(record["status"], "done", record["error"])
        alone = record["results"][0]
        self.assertIs(alone["found"], True)
        self.assertIsNone(alone["rejected"], "the green bar fits on colour; nothing is refused")

        # Same first picture, plus a silver bar that is the right shape in the
        # wrong colours. The answer must not change and the survey must grow.
        record, _job_id = self.run_until(
            "cards", ThumbGame([top], state=CARDS),
            self.until(name="scan", found=[green_bar, silver]), captures=shots, proven="top")
        self.assertEqual(record["status"], "done", record["error"])
        both = record["results"][0]
        self.assertEqual((both["found"], both["matched"], both["box"]),
                         (alone["found"], alone["matched"], alone["box"]),
                         "the second picture must not change the answer")
        self.assertGreaterEqual(both["places"], alone["places"],
                                "a second found picture cannot shrink the candidate count")
        self.assertIsNotNone(
            both["rejected"],
            "the second picture is refused on colour and the result must say so")
        self.assertGreater(both["rejected"]["colour_diff"], aj.SCROLL_UNTIL_COLOUR)

    def test_the_survey_does_not_depend_on_the_order_of_the_found_pictures(self):
        # Both fields describe the frame, so swapping two `found` pictures
        # must not change them. This pins the two rules that make that true:
        # `places` is the MAX over the pictures, not the last one's, and
        # `rejected` is the best-SCORING one, not the first found (PR #236).
        bars_top = self.cards_with(frame(self.BARS), self.BARS_AT, strip_name="cards_top")
        green_top = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_top")
        shots = {"label": self.nowhere, "cards": self.bars_view(), "green": self.green_view()}
        silver = {"capture": self.ref("cards"), "rect": self.SILVER}
        copper = {"capture": self.ref("cards"), "rect": [173, 1046, 226, 1094]}
        label = {"capture": self.ref("cards"), "rect": self.LABEL}

        green_end = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_end")

        def survey(top, found, ends=()):
            record, _job_id = self.run_until(
                "cards", ThumbGame([top], state=CARDS, up_frames=list(ends)),
                self.until(name="scan", found=found), captures=shots, proven="top")
            self.assertIn(record["status"], ("done", "inconclusive"), record["error"])
            result = record["results"][0]
            return result["places"], result["rejected"]

        # `places`: a crowded picture and a unique one. The crowded one answers
        # first, so a count taken from the last picture looked at would report
        # the unique one's and hide the crowd.
        crowded, _ = survey(bars_top, [silver])
        self.assertGreater(crowded, 1, "the bars view must give the silver bar rivals")
        for order in ([silver, label], [label, silver]):
            with self.subTest(order=[o["rect"] for o in order]):
                self.assertEqual(survey(bars_top, order)[0], crowded)

        # `rejected`: two pictures refused on colour in the same frame. Whichever
        # scores better is the answer, in either order.
        ends = [green_end, green_end]
        one = survey(green_top, [silver, copper], ends)[1]
        two = survey(green_top, [copper, silver], ends)[1]
        self.assertIsNotNone(one)
        self.assertEqual(one, two, "the refused place must not depend on the order")
        self.assertEqual(one["score"], max(survey(green_top, [silver], ends)[1]["score"],
                                           survey(green_top, [copper], ends)[1]["score"]))

    def test_a_crowded_miss_says_the_picture_may_be_badly_framed(self):
        # The quiet failure: a picture framed on something every row shares
        # (card chrome) matches everywhere and then finds nothing, which reads
        # as absence. The candidate count is the only signal that it is not.
        top = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_top")
        end = self.cards_with(frame(self.GREEN), self.GREEN_AT, strip_name="cards_end")
        game = ThumbGame([top], state=CARDS, up_frames=[end, end])
        with mock.patch.object(aj, "UNTIL_CROWDED_PLACES", 1):
            record, _job_id = self.run_until(
                "cards", game,
                self.until(name="scan",
                           found=[{"capture": self.ref("cards"), "rect": self.SILVER}]),
                captures={"label": self.nowhere, "cards": self.bars_view()}, proven="top")
        result = record["results"][0]
        self.assertIsNot(result["found"], True)
        self.assertGreaterEqual(result["places"], 1)
        self.assertTrue(any("candidates in the last frame" in line for line in self.logged),
                        "a crowded miss must say the framing is suspect")

    def test_an_upgraded_card_is_not_reported_as_absent(self):
        # One card on 2026-12-26 (gold) and a day later (rainbow): the upgrade
        # changes the frame and the background behind the picture. Framed inside
        # the card, it is still seen in other colours.
        gold, rainbow = (frame(f"agent_jobs/colour/card_{name}.png")
                         for name in ("gold", "rainbow"))
        at = (747, 880)
        inside = [757, 888, 810, 936]
        for label, then, now in (("upgraded", gold, rainbow), ("the other way", rainbow, gold)):
            with self.subTest(case=label):
                top, end = (self.cards_with(now, at, strip_name=name)
                            for name in ("cards_top", "cards_end"))
                record, _job_id = self.run_until(
                    "cards", ThumbGame([top], state=CARDS, up_frames=[end, end]),
                    self.until(found=[{"capture": self.ref("then"), "rect": inside}]),
                    captures={"then": self.cards_with(then, at)}, proven="top")
                self.assertEqual(record["status"], "inconclusive", record["error"])
                nearest = record["results"][0]["nearest"]
                self.assertGreater(nearest["score"], aj.SCROLL_UNTIL_SCORE)
                self.assertGreater(nearest["colour_diff"], aj.SCROLL_UNTIL_COLOUR)

    def test_a_synthetic_same_luminance_lookalike_is_skipped_for_the_true_hue(self):
        true, look = self.hue_pair()
        self.assertTrue(np.array_equal(cv2.cvtColor(true, cv2.COLOR_BGR2GRAY),
                                       cv2.cvtColor(look, cv2.COLOR_BGR2GRAY)))
        base = self.arch_frame()
        cap = base.copy()
        cap[700:728, 200:240] = true
        view = base.copy()
        view[600:628, 120:160] = look        # the earlier, best grey place
        view[700:728, 200:240] = true
        from core.vision import find_template_detail
        detail = find_template_detail(view, cap[700:728, 200:240],
                                      roi=(0, 216, 888, 1360),
                                      threshold=aj.SEEN_THRESHOLD)
        self.assertEqual((detail["best"]["x"], detail["best"]["y"]), (120, 600))
        self.assertEqual((detail["second"]["x"], detail["second"]["y"]), (200, 700))
        self.assertGreater(detail["second"]["score"], aj.SEEN_THRESHOLD)
        record, _job_id = self.run_until(
            "archaeology", ThumbGame([view]),
            self.until(found=[{"capture": self.ref("patch"), "rect": [200, 700, 240, 728]}]),
            captures={"patch": cap})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"]),
                         (True, "found[0]", [200, 700, 240, 728]))
        self.assertGreater(result["score"], 0.99)
        self.assertEqual(result["colour_diff"], 0.0)

    def test_the_true_place_drawn_half_a_pixel_lower_still_matches(self):
        crop = frame(self.BARS)
        lower = cv2.warpAffine(crop, np.float32([[1, 0, 0], [0, 1, 0.5]]),
                               (crop.shape[1], crop.shape[0]),
                               flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        record, _job_id = self.run_until(
            "cards", ThumbGame([self.cards_with(lower, self.BARS_AT)], state=CARDS),
            self.until(found=[{"capture": self.ref("cards"), "rect": self.SILVER}]),
            captures={"label": self.nowhere, "cards": self.bars_view()})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"]),
                         (True, "found[0]"))
        self.assertIn(result["box"], ([90, 1046, 143, 1094], [90, 1047, 143, 1095]))
        self.assertGreater(result["score"], 0.9)
        # 5.2 with the half-pixel alignment; 14.0 on an integer-only grid.
        self.assertLess(result["colour_diff"], 10)
        self.assertLessEqual(result["colour_diff"], aj.SCROLL_UNTIL_COLOUR)

    def test_an_absent_picture_in_the_wrong_colours_does_not_stop_the_search(self):
        green, both = self.green_view(), self.bars_view()
        game = ThumbGame([green], state=CARDS, up_frames=[both, both])
        record, _job_id = self.run_until(
            "cards", game,
            self.until(found=[{"capture": self.ref("cards"), "rect": self.SILVER}],
                       absent=[{"capture": self.ref("cards"), "rect": self.SILVER}]),
            captures={"label": self.nowhere, "cards": both})
        self.assertEqual(record["status"], "done", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["box"],
                          result["drags"], result["stopped_by"]),
                         (True, "found[0]", self.SILVER, 1, None))
        self.assertEqual(result["colour_diff"], 0.0)

    def places_answer(self, *scores, diff=0.0):
        """What _until_match does with places of these scores, all in fitting colours."""
        places = [{"x": 50, "y": 520 + 40 * (i % 20), "w": 100, "h": 30, "score": score}
                  for i, score in enumerate(scores)]
        detail = {"found": scores[0] >= aj.SCROLL_UNTIL_SCORE, "score": scores[0],
                  "best": places[0], "places": places}
        run, nearest = mock.Mock(), {}
        cond = {"group": "found", "label": "found[0]", "gray": None, "patch": None}
        with mock.patch("core.vision.find_template_detail", return_value=detail) as find, \
                mock.patch("core.colour.colour_diff", return_value=diff):
            try:
                match = aj._Run._until_match(run, None, [cond], (0, 494, 888, 1360),
                                             {"why": "test"}, nearest)
            except aj.JobStop as stop:
                return str(stop), nearest
        self.assertAlmostEqual(find.call_args.kwargs["places_from"], 0.80)
        return match, nearest

    def test_a_weaker_place_in_the_right_colours_makes_a_hit_ambiguous(self):
        self.assertIn("not unique", self.places_answer(0.87, 0.84)[0])
        self.assertIn("not unique", self.places_answer(0.95, 0.91)[0])
        self.assertEqual(self.places_answer(0.95, 0.84)[0]["score"], 0.95)
        # Under the limit it is no hit itself, only near.
        match, nearest = self.places_answer(0.84, 0.82)
        self.assertIsNone(match)
        self.assertEqual((nearest["score"], nearest["colour_diff"]), (0.84, 0.0))

    def test_a_full_list_of_places_is_refused(self):
        from core.vision import DETAIL_MAX_PLACES
        for diff in (0.0, 99.0):             # also when no listed place has the right colours
            with self.subTest(diff=diff):
                full = self.places_answer(*[0.95] * DETAIL_MAX_PLACES, diff=diff)[0]
                self.assertIn("matches in 100 places or more", full)
        self.assertIsNone(self.places_answer(*[0.95] * (DETAIL_MAX_PLACES - 1), diff=99.0)[0])

    def test_the_colour_limit_uses_the_unrounded_difference(self):
        place = {"x": 50, "y": 700, "w": 100, "h": 30, "score": 0.95}
        detail = {"found": True, "score": 0.95, "best": place,
                  "second": None, "places": [place]}
        cond = {"group": "found", "label": "found[0]", "gray": None, "patch": object()}
        for raw, accepted in ((44.96, True), (45.04, False)):
            with self.subTest(raw=raw), \
                    mock.patch("core.vision.find_template_detail", return_value=detail), \
                    mock.patch("core.colour.colour_diff", return_value=raw):
                nearest = {}
                match = aj._Run._until_match(None, None, [cond], (0, 494, 888, 1360),
                                             {"why": "test"}, nearest)
                if accepted:
                    self.assertEqual(match["colour_diff"], 45.0)
                else:
                    self.assertIsNone(match)
                    self.assertEqual(nearest["colour_diff"], raw)

    def test_flat_patch_condition_is_refused(self):
        flat = self.section.copy()
        flat[600:660, 300:380] = 40
        game = ThumbGame([self.section], state=CARDS)
        record, _job_id = self.run_until(
            "cards", game,
            self.until(found=[{"capture": self.ref("flat"), "rect": [300, 600, 380, 660]}]),
            captures={"flat": flat})
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["failed_step"], "2 (scroll_until)")
        for needle in ("found[0]: the patch [300, 600, 380, 660] is flat",
                       "grey std", "frame something with detail", "find the section label"):
            self.assertIn(needle, record["error"])
        self.assertEqual(game.scrolls, [])
        self.assertEqual(record["results"], [])
        # Second input class: an absent flat condition names its entry.
        flat_arch = self.arch.copy()
        flat_arch[500:560, 300:380] = 40
        game = ThumbGame([self.arch])
        record, _job_id = self.run_until(
            "archaeology", game,
            self.until(absent=[{"capture": self.ref("flat_arch"), "rect": [300, 500, 380, 560]}]),
            captures={"label": self.section, "flat_arch": flat_arch})
        self.assertEqual(record["status"], "failed")
        self.assertIn("absent[0]: the patch [300, 500, 380, 560] is flat",
                      record["error"])
        self.assertEqual(game.scrolls, [])

    def test_a_cancelled_failed_or_timed_out_job_keeps_its_status(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.paste(self.cards, "cards_mid")
        # Cancelled before the next drag.
        game = ThumbGame([top], state=CARDS, up_frames=[mid, mid, mid])
        job_id = self.start("cards", self.until(), captures={"label": self.nowhere})
        record = self.run_job(game, cancelled=lambda: len(game.scrolls) >= 1)
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(record["failed_step"], "2 (scroll_until)")
        self.assertEqual(record["results"], [])
        self.assertEqual(game.scrolls, ["up"])       # a cancelled job does not drag to restore
        self.assertEqual(record["restored"], "skipped: cancelled")
        # A failed scroll keeps "failed", toward bottom and toward top.
        for toward, page, img, needle in (
                ("bottom", "cards", self.cards, "toward the bottom"),
                ("top", "archaeology", self.arch, "toward the top")):
            with self.subTest(toward=toward):
                if page == "cards":
                    game = ThumbGame([top], state=CARDS, up_frames=[mid])
                else:
                    game = ThumbGame([self.arch])
                job_id = self.start(page, self.until(toward=toward),
                                    captures={"label": self.nowhere})
                self.game = game
                with mock.patch("core.scroll.scroll", lambda direction, **kw: False):
                    record = self.run_job(game)
                self.assertEqual(record["status"], "failed")
                self.assertIn("scroll failed", record["error"])
                self.assertIn(needle, record["error"])
                self.assertEqual(record["results"], [])
                self.assertEqual(aj.result(job_id)["status"], "failed")
        # Timed out during the scroll loop.
        game = ThumbGame([top], state=CARDS, up_frames=[mid, mid])
        job_id = self.start("cards", self.until(), captures={"label": self.nowhere}, max_s=1)
        self.game = game
        with mock.patch("time.monotonic", lambda: 10.0 if game.scrolls else 0.0):
            record = self.run_job(game)
        self.assertEqual(record["status"], "failed")
        self.assertIn("out of time", record["error"])
        self.assertEqual(record["failed_step"], "2 (scroll_until)")
        # A job that ran out of time mid-scroll is the dirty state the restore
        # exists for: it drags with a budget of its own (the fake list stays
        # mid-way, so the top is not confirmed).
        self.assertEqual(game.scrolls, ["up", "down", "down", "down"])
        self.assertIs(record["restored"], False)
        self.assertEqual(record["results"], [])
        self.assertEqual(aj.result(job_id)["status"], "failed")

    def test_cancel_after_the_answer_is_still_cancelled(self):
        game = ThumbGame([self.cards], state=CARDS)
        job_id = self.start("cards", self.until(
            absent=[{"capture": self.ref("cards"), "rect": self.CARDS_MARK}]),
            captures={"label": self.nowhere, "cards": self.cards})
        record = self.run_job(
            game, cancelled=lambda: bool(aj._jobs[job_id]["results"]))
        self.assertEqual(record["status"], "cancelled", record["error"])
        self.assertEqual(record["failed_step"], "2 (scroll_until)")
        self.assertEqual(len(record["results"]), 1)
        self.assertIs(record["results"][0]["found"], False)

    def test_end_of_list_from_the_middle_is_inconclusive_even_with_overlap(self):
        mid = self.paste(self.cards, "cards_mid")
        end = self.shifted(mid, "cards", "cards_end", 100)
        game = ThumbGame([mid], state=CARDS, up_frames=[end, end])
        record, _job_id = self.run_until(
            "cards", game, self.until(name="scan"), captures={"label": self.nowhere}, proven="top")
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["matched"], result["stopped_by"],
                          result["drags"]), (None, None, "end_of_list", 2))
        self.assertIs(result["from_end"], False)
        self.assertIs(result["covered"], True)

    def list_game(self, views, at=0):
        """A list that keeps its place: drags step through `views` both ways."""
        class ListGame(ThumbGame):
            def scroll(game, direction, **kwargs):
                game.scrolls.append(direction)
                step = 1 if direction == "up" else -1
                game.at = min(max(game.at + step, 0), len(game.frames) - 1)
                return True
        game = ListGame(views, state=CARDS)
        game.at = at
        return game

    def test_a_scan_that_saw_the_end_proves_the_top_though_not_complete(self):
        """`list_at` is set by a scan that saw the end whatever complete says:
        this scan starts below the top, so complete is false, and a search
        toward the top after it is still a proven miss."""
        top = self.paste(self.cards, "cards_top")
        mid = self.shifted(top, "cards", "cards_mid", 100)
        end = self.shifted(mid, "cards", "cards_end", 100)
        game = self.list_game([top, mid, end], at=1)
        real_scroll = game.scroll
        moved_up = [False]

        def stuck_scroll(direction, **kwargs):
            if direction == "up":
                moved_up[0] = True
            if direction == "down" and not moved_up[0]:
                game.scrolls.append(direction)
                return True            # below its top: _scroll_to_top cannot move it
            return real_scroll(direction, **kwargs)
        game.scroll = stuck_scroll
        record, _job_id = self.run_until(
            "cards", game,
            {"type": "scroll_capture", "name": "list", "max_frames": 6},
            after=[self.until(toward="top",
                              found=[{"capture": self.ref("upgrades"),
                                      "rect": self.ARCH_MARK}])],
            captures={"upgrades": self.arch})
        self.assertEqual(record["status"], "done", record["error"])
        scan = {c["name"]: c for c in record["captures"]}
        self.assertIs(scan["list-1"]["from_top"], False)
        self.assertEqual((scan["list-2"]["moved_px"], scan["list-2"]["overlap_px"]),
                         (100, 766))
        self.assertIs(scan["list-2"]["end_of_list"], True)
        self.assertIs(scan["list-2"]["complete"], False)
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (False, "end_of_list", 3))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], True)

    def test_only_a_confirmed_start_proves_a_miss(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.shifted(top, "cards", "cards_mid", 100)
        views = [top, mid, self.shifted(mid, "cards", "cards_end", 100)]
        scroll_top = {"type": "scroll_top"}
        shot = {"type": "capture", "name": "shot"}
        scan = {"type": "scroll_capture", "name": "list"}
        up = self.until(toward="top")
        cases = [
            # The thumb is at the top in one frame only: not proven.
            ("one frame", [self.until()], 0, None),
            ("scroll_top", [scroll_top, self.until()], 0, False),
            ("scroll_top from the end", [scroll_top, shot, self.until()], 2, False),
            ("moved since", [scroll_top, {"type": "goto", "page": "cards"}, self.until()], 0, None),
            ("one frame, upward", [up], 2, None),
            ("a scan that saw the end", [scan, up], 0, False),
            ("a scan that stopped early", [{**scan, "max_frames": 2}, up], 0, None),
            ("the other end", [scan, self.until()], 0, None),
        ]
        for label, steps, at, found in cases:
            with self.subTest(case=label):
                self.queue([{"type": "goto", "page": "cards"}, *steps])
                self.add_captures({"label": self.nowhere})
                record = self.run_job(self.list_game(views, at))
                result = record["results"][-1]
                self.assertEqual(result["type"], "scroll_until", record["error"])
                self.assertIs(result["found"], found)
                self.assertIs(result["from_end"], found is False)
                self.assertEqual(record["status"],
                                 "done" if found is False else "inconclusive")

    def test_unmoved_pixels_with_a_moved_thumb_are_not_covered_and_stay_so(self):
        top = self.paste(self.cards, "cards_top")
        unmoved = self.paste(self.cards, "cards_mid")
        end = self.shifted(unmoved, "cards", "cards_end", 100)
        game = ThumbGame([top], state=CARDS, up_frames=[unmoved, end, end])
        record, _job_id = self.run_until(
            "cards", game, self.until(name="scan"), captures={"label": self.nowhere}, proven="top")
        self.assertEqual(record["status"], "inconclusive", record["error"])
        result = record["results"][0]
        self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                         (None, "end_of_list", 3))
        self.assertIs(result["from_end"], True)
        self.assertIs(result["covered"], False)

    def test_known_distance_must_fit_with_the_tallest_condition_rect(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.paste(self.cards, "cards_mid")
        end = self.paste(self.cards, "cards_end")
        for distance, status, found, covered in (
                (838, "done", False, True),
                (839, "inconclusive", None, False),
                (None, "inconclusive", None, False),
                (0, "inconclusive", None, False)):
            with self.subTest(distance=distance):
                game = ThumbGame([top], state=CARDS, up_frames=[mid, end, end])
                with mock.patch("core.list_motion.list_motion", return_value=distance):
                    record, _job_id = self.run_until(
                        "cards", game, self.until(name="scan"), captures={"label": self.nowhere}, proven="top")
                self.assertEqual(record["status"], status, record["error"])
                result = record["results"][0]
                self.assertEqual((result["found"], result["stopped_by"], result["drags"]),
                                 (found, "end_of_list", 3))
                self.assertIs(result["from_end"], True)
                self.assertIs(result["covered"], covered)

    def test_same_key_set_in_every_outcome(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.shifted(top, "cards", "cards_mid", 100)
        end = self.shifted(mid, "cards", "cards_end", 100)
        cases = [
            ("true", ThumbGame([self.section], state=CARDS), self.until(),
             {"label": self.section}, True, "found[0]", self.LABEL, None),
            ("absent", ThumbGame([self.cards], state=CARDS),
             self.until(absent=[{"capture": self.ref("cards"), "rect": self.CARDS_MARK}]),
             {"label": self.nowhere, "cards": self.cards},
             False, "absent[0]", self.CARDS_MARK, "absent"),
            ("end_of_list", ThumbGame([top], state=CARDS,
                                      up_frames=[mid, end, end]),
             self.until(), {"label": self.nowhere}, False, None, None, "end_of_list"),
            ("no_movement", ThumbGame([top], state=CARDS,
                                      up_frames=[top, top]),
             self.until(), {"label": self.nowhere}, None, None, None, "no_movement"),
            ("max_drags", ThumbGame([top], state=CARDS,
                                    up_frames=[mid, top]),
             self.until(max_drags=2), {"label": self.nowhere}, None, None, None, "max_drags"),
        ]
        for label, game, step, captures, found, matched, box, stopped in cases:
            with self.subTest(outcome=label):
                record, _job_id = self.run_until("cards", game, step,
                                                 captures=captures, proven="top")
                result = record["results"][0]
                self.assertEqual(set(result), self.RESULTS_KEYS)
                self.assertEqual((result["type"], result["step"], result["name"]),
                                 ("scroll_until", 2, "scan"))
                self.assertIs(result["found"], found)
                self.assertEqual(result["matched"], matched)
                self.assertEqual(result["box"], box)
                self.assertIs(result["stopped_by"], stopped)
                self.assertIsInstance(result["drags"], int)
                self.assertIsInstance(result["from_end"], bool)
                self.assertIsInstance(result["covered"], bool)
                if box is not None:
                    self.assertIsInstance(result["score"], float)
                else:
                    self.assertIsNone(result["score"])

    def test_an_inconclusive_job_keeps_its_result_over_a_restart(self):
        top = self.paste(self.cards, "cards_top")
        mid = self.paste(self.cards, "cards_mid")
        game = ThumbGame([top], state=CARDS, up_frames=[mid, top])
        record, job_id = self.run_until("cards", game, self.until(max_drags=2), captures={"label": self.nowhere})
        self.assertEqual(record["status"], "inconclusive", record["error"])
        stored = json.loads((Path(self.tmp.name) / job_id / "result.json").read_text())
        self.assertEqual(stored["status"], "inconclusive")
        with mock.patch.object(aj, "_jobs", {}), mock.patch.object(aj, "_recovered", False):
            aj._recover()
            after = aj.result(job_id)
        self.assertEqual(after["status"], "inconclusive")
        self.assertEqual(after["results"][0]["stopped_by"], "max_drags")
        self.assertEqual(after["captures"][-1]["name"], "scan")


class RestoreAcrossRerun(ScrollUntilFixtures):
    """A yielded job skips the restore because urgent work wants the lock now,
    and the RERUN is supposed to put the list back (docs/AGENT_JOBS_V2.md 9).

    The rerun does not necessarily drag. `scroll_until` tests the frame it
    reads BEFORE any drag, and the game keeps a menu page's scroll, so the
    target the first attempt scrolled to can match straight away. The pending
    restore therefore cannot live on `_Run`, which is rebuilt per attempt
    (CodeRabbit, PR #252)."""

    def test_a_rerun_that_drags_nothing_still_puts_the_list_back(self):
        self.start("cards", self.until(name="scan"),
                   after=[{"type": "capture", "name": "after"}])
        calls = {"n": 0}

        def urgent():
            calls["n"] += 1
            return calls["n"] == 3        # after scroll_until, before the capture

        warned = []
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            first = self.run_job(
                # toward "bottom" drags "up": the label arrives with that drag
                ThumbGame([self.bare], up_frames=[self.section], state=CARDS),
                urgent=urgent)
        self.assertEqual(first["status"], "queued")
        self.assertEqual(first["dragged"], ["cards"])          # carried in the record
        self.assertEqual(first["restored"], "skipped: gave way to urgent work")
        self.assertEqual(first["unrestored"], ["cards"])
        # the one outcome that always leaves a list dirty, and it used to
        # return to the queue without the warning
        self.assertTrue(any("NOT put back" in m and "cards" in m for m in warned), warned)

        # The rerun finds the label in the frame it reads before any drag. Its
        # strip says the list is at the top, so one confirming drag settles it.
        game = ThumbGame([self.paste(self.section, "cards_top")], state=CARDS)
        done = self.run_job(game)
        self.assertEqual(done["status"], "done", done["error"])
        self.assertEqual(done["attempts"], 2)
        self.assertEqual(done["results"][0]["drags"], 0)       # the step dragged nothing
        self.assertIs(done["restored"], True)                  # but the teardown did
        self.assertEqual(game.scrolls, ["down"])
        self.assertEqual(done["dragged"], [])                  # nothing owed any more
        self.assertEqual(done["unrestored"], [])

    def test_a_rerun_that_puts_the_list_back_itself_does_not_warn(self):
        """Review of PR #252 (r4). The rerun's own `scroll_top` confirms the
        top, so the teardown has nothing to do and returns "not needed" -- in
        front of the `finally` that records what is still owed. `unrestored`
        kept the page the FIRST attempt left behind and `_finish` warned "NOT
        put back (not needed)" about a list that was at its top. A false
        warning is the failure this change exists to prevent, pointing the
        other way."""
        self.start("cards", self.until(name="scan"),
                   after=[{"type": "scroll_top"}, {"type": "capture", "name": "after"}])
        calls = {"n": 0}

        def urgent():
            calls["n"] += 1
            return calls["n"] == 3        # after scroll_until, before scroll_top

        first = self.run_job(ThumbGame([self.bare], up_frames=[self.section], state=CARDS),
                             urgent=urgent)
        self.assertEqual(first["status"], "queued")
        self.assertEqual(first["unrestored"], ["cards"])

        warned = []
        game = ThumbGame([self.paste(self.section, "cards_top")], state=CARDS)
        with mock.patch.object(aj, "bot_log", lambda m, level="FULL": warned.append(m)):
            done = self.run_job(game)
        self.assertEqual(done["status"], "done", done["error"])
        self.assertEqual(done["restored"], "not needed")   # the step already did it
        self.assertEqual(done["dragged"], [])
        self.assertEqual(done["unrestored"], [])           # not attempt 1's leftovers
        self.assertFalse([m for m in warned if "NOT put back" in m], warned)


class ScrollUntilValidation(unittest.TestCase):
    """`scroll_until` step validation (docs/AGENT_JOBS_V2.md 4.5)."""

    JOB = "1226-0715-pro"

    def job(self, step, page="cards"):
        return {"by": "a", "why": "b",
                "steps": [{"type": "goto", "page": page}, step]}

    def good(self, **fields):
        step = {"type": "scroll_until", "toward": "bottom",
                "why": "find the section label",
                "found": [{"capture": f"{self.JOB}/cards",
                           "rect": [50, 708, 218, 736]}]}
        step.update(fields)
        return step

    def test_a_minimal_step_is_filled_in_and_accepted_on_scrolled_pages(self):
        for page in ("archaeology", "cards", "contracts", "challenges", "stats"):
            with self.subTest(page=page):
                checked = aj.validate(self.job(self.good(), page))
                self.assertEqual(checked["steps"][1], {
                    "type": "scroll_until", "toward": "bottom",
                    "why": "find the section label",
                    "found": [{"capture": f"{self.JOB}/cards",
                               "rect": [50, 708, 218, 736]}],
                    "max_drags": 12, "name": page})
        checked = aj.validate(self.job(self.good(
            toward=" TOP ", max_drags=20, name="arch_section",
            absent=[{"capture": "cards", "rect": [50, 600, 200, 660]}],
            found=[{"capture": f"{self.JOB}/cards", "rect": [50, 708, 218, 736]},
                   {"capture": "cards", "rect": [50, 600, 200, 660]}])))
        self.assertEqual(checked["steps"][1]["toward"], "top")
        self.assertEqual(checked["steps"][1]["max_drags"], 20)
        self.assertEqual(checked["steps"][1]["name"], "arch_section")
        self.assertEqual(len(checked["steps"][1]["found"]), 2)
        self.assertEqual(checked["steps"][1]["absent"],
                         [{"capture": "cards", "rect": [50, 600, 200, 660]}])

    def test_needs_a_goto_and_a_page_jobs_scroll(self):
        with self.assertRaisesRegex(ValueError, "needs a `goto`"):
            aj.validate({"by": "a", "why": "b", "steps": [self.good()]})
        for page in ("store", "prestige", "options"):
            with self.subTest(page=page):
                with self.assertRaisesRegex(ValueError, "not scrolled by jobs"):
                    aj.validate(self.job(self.good(), page))

    def test_toward_why_and_found_are_required(self):
        for fields, needle in (
                ({"toward": None}, "toward: expected 'bottom' or 'top'"),
                ({"toward": "left"}, "toward: expected 'bottom' or 'top'"),
                ({"why": "  "}, "why: say what this search is for"),
                ({"found": None}, "expected a list of 1 to 4 conditions"),
                ({"found": []}, "expected 1 to 4 conditions"),
                ({"found": [{"capture": "cards", "rect": [50, 708, 218, 736]}]
                  * 5}, "expected 1 to 4 conditions")):
            with self.subTest(fields=fields):
                step = self.good()
                step.update(fields)
                with self.assertRaises(ValueError) as ctx:
                    aj.validate(self.job(step))
                self.assertIn(needle, str(ctx.exception))
        step = self.good()
        del step["found"]
        with self.assertRaisesRegex(ValueError, "found: required"):
            aj.validate(self.job(step))

    def test_each_condition_needs_a_capture_and_a_rect_and_no_other_keys(self):
        for group in ("found", "absent"):
            prefix = f"{group}[0]"
            for cond, needle in (
                    ("nope", f"{prefix}: expected an object"),
                    ({"capture": "cards"}, f"{prefix}.rect: required"),
                    ({"rect": [50, 708, 218, 736]},
                     f"{prefix}.capture: required"),
                    ({"capture": "bad job/cards", "rect": [50, 708, 218, 736]},
                     f"{prefix}.capture: expected"),
                    ({"capture": "cards", "rect": [50, 708, 218, 736], "text": "x"},
                     f"{prefix}: unknown key(s): text"),
                    ({"capture": "cards", "rect": [50, 708, 218, 736], "template": "x"},
                     f"{prefix}: unknown key(s): template"),
                    ({"capture": "cards", "rect": [50, 708, 218, 736, 1]},
                     f"{prefix}.rect: expected four whole numbers"),
                    ({"capture": "cards", "rect": [50, 708, 60, 716]},
                     f"{prefix}.rect: at least"),
                    ({"capture": "cards", "rect": [0, 0, 461, 20]},
                     f"{prefix}.rect: at most"),
                    ({"capture": "cards", "rect": [-1, 0, 50, 30]},
                     f"{prefix}.rect: outside"),
                    ({"capture": "1226-0715-pro/cards", "rect": [50, 708, 218, 736]},
                     None),
                    ({"capture": "cards", "rect": [50, 708, 218, 736]}, None)):
                with self.subTest(group=group, cond=cond):
                    step = self.good()
                    step[group] = [cond]
                    if needle is None:
                        aj.validate(self.job(step))
                    else:
                        with self.assertRaises(ValueError) as ctx:
                            aj.validate(self.job(step))
                        self.assertIn(needle, str(ctx.exception))

    def test_rect_beyond_the_list_area_is_refused(self):
        for group in ("found", "absent"):
            for rect, allowed in (([700, 708, 888, 736], True),
                                  ([700, 708, 889, 736], False),
                                  ([600, 708, 900, 736], False)):
                with self.subTest(group=group, rect=rect):
                    step = self.good()
                    step[group] = [{"capture": "cards", "rect": rect}]
                    if allowed:
                        aj.validate(self.job(step))
                    else:
                        with self.assertRaises(ValueError) as ctx:
                            aj.validate(self.job(step))
                        text = str(ctx.exception)
                        self.assertIn(f"{group}[0].rect", text)
                        self.assertIn("beyond the list area", text)
                        self.assertIn("x < 888", text)
                        self.assertIn("never happens", text)
                        self.assertIn("not there", text)

    def test_a_scroll_until_name_is_not_a_condition_capture(self):
        first = self.good(name="scan")
        bad = [
            {"type": "tap", "why": "tap it",
             "anchor": {"capture": "scan", "rect": [50, 708, 218, 736]}},
            {"type": "tap", "capture": "scan", "at": [100, 700], "why": "tap it"},
            {"type": "tap_seen", "why": "tap it", "capture": "scan",
             "rect": [50, 708, 218, 736]},
            self.good(toward="top", name="second",
                      found=[{"capture": "scan", "rect": [50, 708, 218, 736]}]),
            self.good(toward="top", name="second", absent=[{"capture": "scan",
                                                              "rect": [50, 708, 218, 736]}]),
        ]
        for later in bad:
            with self.subTest(later=later["type"]):
                with self.assertRaises(ValueError) as ctx:
                    aj.validate(self.job(self.good(name="scan")) | {
                        "steps": [{"type": "goto", "page": "cards"}, first, later]})
                text = str(ctx.exception)
                self.assertIn("steps[2]", text)
                self.assertIn("use the capture of the condition", text)
        for later in (
                {"type": "tap", "why": "tap it",
                 "anchor": {"capture": f"{self.JOB}/scan",
                            "rect": [50, 708, 218, 736]}},
                self.good(toward="top", name="second",
                          found=[{"capture": f"{self.JOB}/scan",
                                  "rect": [50, 708, 218, 736]}])):
            job = self.job(first)
            job["steps"].append(later)
            aj.validate(job)

    def test_the_names_of_the_gap_frames_are_taken_too(self):
        for taken in ("scan-gap-before", "scan-gap-after"):
            for name, ok in ((taken, False), (taken + "s", True)):
                job = self.job(self.good(name="scan"))
                job["steps"].append(self.good(name=name))
                with self.subTest(name=name):
                    if ok:
                        aj.validate(job)
                    else:
                        with self.assertRaisesRegex(ValueError, "already a capture name"):
                            aj.validate(job)

    def test_a_gap_frame_cannot_shadow_an_earlier_capture(self):
        rect = [50, 708, 218, 736]
        for first in ({"type": "capture", "name": "scan-gap-before"},
                      {"type": "read_text", "name": "scan-gap-after", "rect": rect},
                      self.good(name="scan-gap-after")):
            for name, ok in (("scan", False), ("scan2", True)):
                job = self.job(self.good(name=name))
                job["steps"].insert(-1, first)
                with self.subTest(first=first["name"], kind=first["type"], name=name):
                    if ok:
                        aj.validate(job)
                    else:
                        with self.assertRaisesRegex(ValueError, "already a capture name"):
                            aj.validate(job)

    def test_a_later_capture_cannot_take_the_name_of_a_gap_frame(self):
        rect = [50, 708, 218, 736]
        for later in ({"type": "capture"}, {"type": "read_text", "rect": rect}):
            for name, ok in (("scan-gap-before", False), ("scan-gap-after", False),
                             ("scan-gap", True), ("other-gap-after", True)):
                job = self.job(self.good(name="scan"))
                job["steps"].append({**later, "name": name})
                with self.subTest(kind=later["type"], name=name):
                    if ok:
                        aj.validate(job)
                    else:
                        with self.assertRaisesRegex(ValueError, r"steps\[2\]\.name.*gap frame"):
                            aj.validate(job)

    def test_every_saved_name_can_be_used_as_a_reference(self):
        longest = "a" * 24
        aj._text(longest, "name")
        for name in (*aj._until_saves(longest), f"{longest}-16"):
            for ref in (name, f"{self.JOB}/{name}", f"{self.JOB}/05_{name}.png"):
                with self.subTest(ref=ref):
                    self.assertEqual(aj._capture_ref(ref, "capture"), ref)
        with self.assertRaises(ValueError):          # a step's own name stays short
            aj._text(longest + "a", "name")
        for bad in ("a" * 36, f"{self.JOB}/05_{'a' * 36}.png"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                aj._capture_ref(bad, "capture")

    def test_a_scroll_until_name_cannot_shadow_an_earlier_capture(self):
        base = self.good()
        cases = [
            ({"type": "capture", "name": "scan"}, self.good(name="scan")),
            ({"type": "capture"}, base),
            ({"type": "read_text", "name": "scan", "rect": [50, 708, 218, 736]},
             self.good(name="scan")),
            ({"type": "scroll_capture", "name": "scan", "max_frames": 2},
             self.good(name="scan-1")),
            ({"type": "scroll_capture", "name": "scan", "max_frames": 1},
             self.good(name="scan-1")),
            (self.good(name="scan"), self.good(toward="top", name="scan")),
        ]
        for maker, later in cases:
            with self.subTest(maker=maker["type"]):
                with self.assertRaises(ValueError) as ctx:
                    aj.validate(self.job(maker) | {
                        "steps": [{"type": "goto", "page": "cards"}, maker, later]})
                text = str(ctx.exception)
                self.assertIn("steps[2].name", text)
                self.assertIn("already a capture name", text)
                self.assertIn("shadow", text)
        for maker, later in (
                ({"type": "scroll_capture", "name": "scan", "max_frames": 2},
                 self.good(name="scan")),
                ({"type": "capture", "name": "scan"}, self.good(name="shot"))):
            job = self.job(maker)
            job["steps"].append(later)
            aj.validate(job)

    def test_max_drags_is_one_to_twenty_and_unknown_keys_are_refused(self):
        for value in (0, 21, -1, True, "8"):
            with self.subTest(max_drags=value):
                with self.assertRaisesRegex(ValueError, "max_drags"):
                    aj.validate(self.job(self.good(max_drags=value)))
        for value in (1, 20):
            with self.subTest(max_drags=value):
                self.assertEqual(
                    aj.validate(self.job(self.good(max_drags=value)))["steps"][1]["max_drags"],
                    float(value))
        for extra in ({"goto": "cards"}, {"speed": "fast"}, {"text": "x"},
                      {"template": "x"}, {"found_unused": []}):
            with self.subTest(extra=extra):
                with self.assertRaisesRegex(ValueError, "unknown key"):
                    aj.validate(self.job(self.good(**extra)))


class Store(JobTestCase):
    def test_a_repeated_submit_of_one_id_queues_once(self):
        job = {"by": "a", "why": "b", "steps": [{"type": "capture"}]}
        with mock.patch.object(aj, "_queue_run") as queue_run:
            first = aj.submit(job, "1225-0951-k3f")
            again = aj.submit(job, "1225-0951-k3f")
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(queue_run.call_count, 1)

    def test_an_id_of_a_different_job_is_refused(self):
        """Two random ids can match; the second agent must not get the first
        one's result. Before and after a restart."""
        first = {"by": "a", "why": "b", "steps": [{"type": "capture"}]}
        other = {"by": "a", "why": "b", "steps": [{"type": "capture", "name": "mine"}]}
        with mock.patch.object(aj, "_queue_run") as queue_run:
            aj.submit(first, "1225-0951-k3f")
            with self.assertRaisesRegex(ValueError, "belongs to a different job"):
                aj.submit(other, "1225-0951-k3f")
            aj._jobs.clear()                                # as after a restart
            with self.assertRaisesRegex(ValueError, "belongs to a different job"):
                aj.submit(other, "1225-0951-k3f")
            self.assertEqual(aj.submit(first, "1225-0951-k3f")["id"], "1225-0951-k3f")
        self.assertEqual(queue_run.call_count, 1)

    def test_an_id_the_bot_makes_is_never_one_in_use(self):
        job = {"by": "a", "why": "b", "steps": [{"type": "capture"}]}
        made = ["1225-0951-aaa", "1225-0951-aaa", "1225-0951-bbb", "1225-0951-bbb", "1225-0951-ccc"]
        with mock.patch.object(aj, "_queue_run"), mock.patch.object(aj, "new_id", side_effect=made):
            self.assertEqual(aj.submit(job)["id"], "1225-0951-aaa")
            self.assertEqual(aj.submit(job)["id"], "1225-0951-bbb")
            aj._jobs.clear()                                # only the folder is left
            self.assertEqual(aj.submit(job)["id"], "1225-0951-ccc")

    def test_too_many_waiting_jobs_are_refused(self):
        job = {"by": "a", "why": "b", "steps": [{"type": "capture"}]}
        with mock.patch.object(aj, "_queue_run"):
            for n in range(aj.MAX_PENDING):          # fixed ids: a random one could repeat
                aj.submit(job, f"1225-0951-{n:03d}")
            with self.assertRaisesRegex(ValueError, "already waiting"):
                aj.submit(job, "1225-0951-zzz")

    def test_the_job_and_its_result_are_on_disk(self):
        job_id = self.queue([{"type": "capture", "name": "mine"}])
        self.run_job(FakeGame())
        folder = Path(self.tmp.name) / job_id
        self.assertEqual(json.loads((folder / "job.json").read_text())["by"], "test")
        result = json.loads((folder / "result.json").read_text())
        self.assertEqual(result["status"], "done")
        self.assertEqual(Path(result["captures"][0]["path"]).parent, folder)

    def test_only_a_capture_the_result_lists_is_served(self):
        job_id = self.queue([{"type": "capture", "name": "mine"}])
        self.run_job(FakeGame())
        self.assertIsNotNone(aj.capture_path(job_id, "mine"))
        for name in ("job.json", "../job.json", "../../bot.log", "nope"):
            self.assertIsNone(aj.capture_path(job_id, name), name)

    def test_a_job_that_was_queued_when_the_bot_restarted_is_marked_lost(self):
        """submit() writes result.json as soon as it queues, so the file alone
        does not mean the job finished (CodeRabbit, PR #159)."""
        job_id = self.queue([{"type": "capture"}])
        with mock.patch.object(aj, "_jobs", {}), mock.patch.object(aj, "_recovered", False):
            aj._recover()
            self.assertEqual(aj.result(job_id)["status"], "lost")
            self.assertEqual(aj.describe(), [])

    def test_a_finished_job_keeps_its_result_over_a_restart(self):
        job_id = self.queue([{"type": "capture", "name": "mine"}])
        self.run_job(FakeGame())
        with mock.patch.object(aj, "_jobs", {}), mock.patch.object(aj, "_recovered", False):
            aj._recover()
            after = aj.result(job_id)
        self.assertEqual(after["status"], "done")
        self.assertEqual(len(after["captures"]), 1)

    def test_the_same_id_after_a_restart_answers_and_does_not_run_again(self):
        job_id = self.queue([{"type": "capture", "name": "mine"}])
        self.run_job(FakeGame())
        job = {"by": "test", "why": "a test", "steps": [{"type": "capture", "name": "mine"}]}
        with mock.patch.object(aj, "_jobs", {}), mock.patch.object(aj, "_queue_run") as queue_run:
            again = aj.submit(job, job_id)
        self.assertEqual(again["status"], "done")
        queue_run.assert_not_called()
        self.assertEqual(aj.result(job_id)["status"], "done")

    def test_a_job_left_by_a_restart_is_marked_lost_and_not_run(self):
        folder = Path(self.tmp.name) / "1225-0951-k3f"
        folder.mkdir()
        (folder / "job.json").write_text('{"by": "a", "why": "b", "steps": []}')
        with mock.patch.object(aj, "_recovered", False):
            aj._recover()
        result = json.loads((folder / "result.json").read_text())
        self.assertEqual(result["status"], "lost")
        self.assertEqual(aj.describe(), [])

    def test_pump_queues_a_run_for_a_waiting_job(self):
        self.queue([{"type": "capture"}])
        with mock.patch("features.workflows.trigger_snapshot", return_value={}), \
                mock.patch("features.workflows.queue_run") as queue_run:
            aj.pump()
        self.assertEqual(queue_run.call_args[0][0], aj.SLUG)

    def test_pump_does_not_queue_twice(self):
        self.queue([{"type": "capture"}])
        with mock.patch("features.workflows.trigger_snapshot", return_value={aj.SLUG: {}}), \
                mock.patch("features.workflows.queue_run") as queue_run:
            aj.pump()
        queue_run.assert_not_called()


class AutoSwitch(JobTestCase):
    """The workflow's Auto switch is the owner's off switch for the whole
    mechanism. A feature-origin trigger skips the engine's own Auto check, so
    agent_jobs reads it itself (CodeRabbit, PR #159)."""

    def runtime(self, enabled):
        import config.app_state as state
        return mock.patch.object(state, "workflows", {aj.SLUG: {"enabled": enabled}}, create=True)

    def test_a_job_is_refused_while_the_workflow_is_off(self):
        with self.runtime(False):
            with self.assertRaisesRegex(ValueError, "switched off"):
                self.queue([{"type": "capture"}])

    def test_a_queued_job_waits_while_the_switch_goes_off(self):
        job_id = self.queue([{"type": "capture"}])
        game = FakeGame()
        with self.runtime(False):
            self.run_job(game)
        self.assertEqual(aj.result(job_id)["status"], "queued")
        self.assertEqual(game.taps, [])                 # nothing was touched
        with self.runtime(True):                        # and it runs once it is back on
            self.run_job(game)
        self.assertEqual(aj.result(job_id)["status"], "done")

    def test_pump_queues_nothing_while_the_workflow_is_off(self):
        self.queue([{"type": "capture"}])
        with self.runtime(False), \
                mock.patch("features.workflows.trigger_snapshot", return_value={}), \
                mock.patch("features.workflows.queue_run") as queue_run:
            aj.pump()
        queue_run.assert_not_called()

    def test_without_a_runtime_entry_nothing_is_refused(self):
        import config.app_state as state
        with mock.patch.object(state, "workflows", {}, create=True):
            self.assertEqual(aj.switched_off(), "")


class Workflow(unittest.TestCase):
    def test_the_shipped_workflow_runs_the_step_and_never_triggers_itself(self):
        from config.config_workflows import load_workflow_definitions
        workflow = load_workflow_definitions()[aj.SLUG]
        self.assertEqual(workflow["triggers"], [])
        self.assertEqual([step["type"] for step in workflow["steps"]], ["agent_job"])
        self.assertTrue(workflow["yield_urgent"])

    def test_the_engine_knows_the_step(self):
        from features import workflows
        self.assertIn("agent_job", workflows._STEP_EXECUTORS)
        from config.validation import STEPS
        self.assertIn("agent_job", STEPS)




class Cli(unittest.TestCase):
    """tools/agent_job.py against a fake bot: the exit codes an agent reads.
    3 ("still waiting") is the one that matters: without it a slow queue looks
    like a failure and the job gets submitted twice."""

    @classmethod
    def setUpClass(cls):
        import http.server
        import threading

        cls.answers = {}        # path prefix -> (status, body)
        cls.seen = []
        cls.bodies = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def respond(self):
                cls.seen.append((self.command, self.path))
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                cls.bodies.append((self.command, self.path, raw))
                for prefix, (status, body) in cls.answers.items():
                    if self.path.startswith(prefix):
                        break
                else:
                    status, body = 404, {"error": "not found"}
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = respond

        # HTTP/1.1 so the client reuses one connection instead of opening a
        # fresh socket per request. Both times `main` went red (runs
        # 51811036047 and 51781141432) it was this class exiting 4
        # (UNREACHABLE: the request never completed), never a wrong exit code,
        # and HTTP/1.0's connection-per-request is the churn that makes a
        # transient refusal possible on the runner. Every answer already sends
        # Content-Length, which is what keep-alive needs.
        Handler.protocol_version = "HTTP/1.1"

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True        # no handler thread outlives the class
            allow_reuse_address = True
            request_queue_size = 32

        cls.server = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def assertExit(self, got, want, err, argv=()):
        """`got` is the CLI's exit code. On a mismatch the CLI's own stderr is
        part of the message: code 4 is UNREACHABLE, which means the request to
        the fake server never completed, and that reads nothing like a wrong
        exit code until you can see it."""
        self.assertEqual(got, want,
                         f"exit {got} (wanted {want}) for {list(argv)}; stderr:\n{err}")

    def run_cli(self, *argv):
        import io as _io
        from contextlib import redirect_stdout, redirect_stderr
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "agent_job_cli", Path(__file__).resolve().parent.parent / "tools" / "agent_job.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out, err = _io.StringIO(), _io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--url", self.url, "--timeout", "0", *argv])
        return code, out.getvalue(), err.getvalue()

    def test_a_finished_job_exits_zero_and_prints_the_capture_paths(self):
        done = {"id": "1225-0951-k3f", "status": "done", "ended_on": "mine",
                "captures": [{"name": "archaeology", "path": "/tmp/01_archaeology.png"}]}
        type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": done}),
                              "/api/agent_jobs": (202, {"ok": True, "job": done})}
        code, out, err = self.run_cli("look", "archaeology", "--why", "test")
        self.assertExit(code, 0, err)
        self.assertIn("01_archaeology.png", out)

    def test_a_job_that_failed_exits_one(self):
        failed = {"id": "x", "status": "failed", "error": "page did not open", "ended_on": "mine"}
        type(self).answers = {"/api/agent_jobs/": (200, {"ok": True, "job": failed}),
                              "/api/agent_jobs": (202, {"ok": True, "job": failed})}
        code, out, err = self.run_cli("look", "archaeology")
        self.assertExit(code, 1, err)
        self.assertIn("page did not open", out)

    def test_a_refused_job_exits_two_and_says_why(self):
        type(self).answers = {"/api/agent_jobs": (400, {"ok": False, "error": "unknown page 'nope'"})}
        code, _out, err = self.run_cli("look", "nope")
        self.assertExit(code, 2, err)
        self.assertIn("unknown page", err)

    def test_a_job_still_waiting_exits_three_and_warns_against_resubmitting(self):
        queued = {"id": "1225-0951-k3f", "status": "queued"}
        type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": queued}),
                              "/api/agent_jobs": (202, {"ok": True, "job": queued})}
        code, _out, err = self.run_cli("look", "archaeology")
        self.assertExit(code, 3, err)
        self.assertIn("do not submit it again", err)

    def test_a_server_error_is_not_read_as_an_empty_answer(self):
        type(self).answers = {"/api/agent_jobs": (503, {"error": "restarting"})}
        for argv in (["pages"], ["list"], ["wait", "1225-0951-k3f"]):
            code, out, err = self.run_cli(*argv)
            self.assertExit(code, 4, err, argv)
            self.assertIn("answered with an error", err)
            self.assertEqual(out, "")

    def test_a_job_file_with_its_own_id_is_waited_for_by_that_id(self):
        import tempfile as _tempfile
        done = {"id": "1225-0951-own", "status": "done", "captures": []}
        type(self).answers = {"/api/agent_jobs/1225-0951-own": (200, {"ok": True, "job": done}),
                              "/api/agent_jobs": (202, {"ok": True, "job": done})}
        with _tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"id": "1225-0951-own", "by": "a", "why": "b",
                       "steps": [{"type": "capture"}]}, handle)
        code, _out, err = self.run_cli("run", handle.name)
        self.assertExit(code, 0, err)
        self.assertIn(("GET", "/api/agent_jobs/1225-0951-own?wait=0"), type(self).seen)

    def test_run_dry_run_prints_the_answer_and_never_submits(self):
        answer = {"ok": True, "op": "dry_run", "valid": True, "problems": [],
                  "warnings": [{"step": None, "text": "the job's own waits add up to 0.0s"}],
                  "unchecked": [{"step": 3, "text": "made by this job at step 2"}]}
        type(self).answers = {"/api/agent_jobs/probe": (200, answer)}
        type(self).seen, type(self).bodies = [], []
        code, out, err = self.run_cli(
            "run", "--dry-run", "--why", "check it",
            "--step", '{"type": "goto", "page": "archaeology"}')
        self.assertEqual(code, 0, err)
        got = json.loads(out)
        self.assertNotIn("ok", got)
        self.assertEqual(got["valid"], True)
        self.assertEqual(got["unchecked"], answer["unchecked"])
        sent = json.loads(type(self).bodies[-1][2])
        self.assertEqual(sent["op"], "dry_run")
        self.assertEqual(sent["job"]["steps"], [{"type": "goto", "page": "archaeology"}])
        self.assertEqual(sent["job"]["why"], "check it")
        self.assertNotIn("id", sent["job"])
        self.assertEqual([path for _method, path in type(self).seen],
                         ["/api/agent_jobs/probe"])

    def test_run_dry_run_problems_exit_two_with_the_json(self):
        answer = {"ok": True, "op": "dry_run", "valid": False,
                  "problems": [{"step": 2, "text": "anchor is covered or not unique: "
                                                   "matches 1.00 and 0.98 (margin 0.05)"}],
                  "warnings": [], "unchecked": []}
        type(self).answers = {"/api/agent_jobs/probe": (200, answer)}
        type(self).seen, type(self).bodies = [], []
        code, out, err = self.run_cli(
            "run", "--dry-run", "--step", '{"type": "goto", "page": "cards"}')
        self.assertExit(code, 2, err)
        self.assertEqual(err, "")
        got = json.loads(out)
        self.assertEqual(got["problems"], answer["problems"])
        self.assertNotIn("ok", got)
        self.assertEqual([path for _method, path in type(self).seen],
                         ["/api/agent_jobs/probe"])

    def test_run_dry_run_accepts_a_file_and_drops_its_id(self):
        import tempfile as _tempfile
        from pathlib import Path as _Path
        answer = {"ok": True, "op": "dry_run", "valid": True, "problems": [],
                  "warnings": [], "unchecked": []}
        type(self).answers = {"/api/agent_jobs/probe": (200, answer)}
        type(self).seen, type(self).bodies = [], []
        with _tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"id": "1225-0951-own", "steps": [
                {"type": "goto", "page": "archaeology"}]}, handle)
        self.addCleanup(_Path(handle.name).unlink)
        code, out, err = self.run_cli("run", handle.name, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["valid"])
        sent = json.loads(type(self).bodies[-1][2])
        self.assertNotIn("id", sent["job"])
        self.assertEqual(sent["job"]["by"], "agent:" + os.environ.get("USER", "cli"))
        self.assertTrue(sent["job"]["why"])

    def test_run_dry_run_and_print_together_is_an_error(self):
        type(self).seen, type(self).bodies = [], []
        code, out, err = self.run_cli(
            "run", "--dry-run", "--print", "--step",
            '{"type": "goto", "page": "archaeology"}')
        self.assertExit(code, 2, err)
        self.assertEqual(out, "")
        self.assertIn("--dry-run and --print", err)
        self.assertEqual(type(self).seen, [])
        self.assertEqual(type(self).bodies, [])

    def test_run_print_shows_the_job_without_contacting_the_bot(self):
        type(self).seen, type(self).bodies = [], []
        code, out, err = self.run_cli(
            "run", "--print", "--step", '{"type": "goto", "page": "archaeology"}')
        self.assertEqual(code, 0, err)
        got = json.loads(out)
        self.assertEqual(got["steps"], [{"type": "goto", "page": "archaeology"}])
        self.assertEqual(type(self).seen, [])

    def test_an_old_bot_without_the_dry_run_op_exits_four_and_says_restart(self):
        for status, body in (
                (404, {"error": "not found"}),
                (405, {"error": "method not allowed"}),
                (400, {"ok": False,
                       "error": "op: expected 'read', 'find', 'unknown' or 'crop'"})):
            type(self).answers = {"/api/agent_jobs/probe": (status, body)}
            type(self).seen, type(self).bodies = [], []
            code, out, err = self.run_cli(
                "run", "--dry-run", "--step", '{"type": "goto", "page": "archaeology"}')
            self.assertEqual(code, 4, (status, body))
            self.assertEqual(out, "")
            self.assertIn("dry_run", err)
            self.assertIn("restart", err)
            self.assertEqual([path for _method, path in type(self).seen],
                             ["/api/agent_jobs/probe"])

    def test_run_dry_run_server_error_exits_four(self):
        for status in (500, 503):
            type(self).answers = {"/api/agent_jobs/probe": (
                status, {"ok": False, "error": "boom or busy"})}
            code, out, err = self.run_cli(
                "run", "--dry-run", "--step", '{"type": "goto", "page": "archaeology"}')
            self.assertEqual(code, 4, status)
            self.assertEqual(out, "")
            self.assertIn("answered with an error", err)
            self.assertIn("boom or busy", err)

    def test_a_bot_that_does_not_answer_exits_four(self):
        import io as _io
        import importlib.util
        from contextlib import redirect_stdout, redirect_stderr
        spec = importlib.util.spec_from_file_location(
            "agent_job_cli", Path(__file__).resolve().parent.parent / "tools" / "agent_job.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out, err = _io.StringIO(), _io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--url", "http://127.0.0.1:9", "list"])
        self.assertEqual(code, 4)
        self.assertIn("Is it running?", err.getvalue())

    def test_the_job_it_sends_is_the_one_asked_for(self):
        import io as _io
        from contextlib import redirect_stdout, redirect_stderr
        sent = {}

        def record(url, path, body=None, method=None):
            if body and "steps" in body:
                sent.update(body)
            return 202, {"ok": True, "job": {"id": body.get("id", "x") if body else "x",
                                             "status": "done"}}

        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "agent_job_cli", Path(__file__).resolve().parent.parent / "tools" / "agent_job.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out = _io.StringIO()
        with mock.patch.object(cli, "call", record), redirect_stdout(out), redirect_stderr(_io.StringIO()):
            cli.main(["--url", self.url, "--why", "new rows", "look", "archaeology",
                      "--tap", "idols", "--scroll"])
        self.assertEqual(sent["why"], "new rows")
        self.assertEqual([step["type"] for step in sent["steps"]],
                         ["goto", "capture", "tap_named", "capture", "scroll_capture"])
        # The CLI names nothing but the taps: the bot names a capture after
        # where the job is, and a name sent from here would override that
        # (the second live run, PR #163).
        self.assertEqual([step.get("name") for step in sent["steps"]],
                         [None, None, "idols", None, None])
        # whatever the CLI builds must pass the bot's own validator, and come
        # back named after the tab
        checked = aj.validate({k: v for k, v in sent.items() if k != "id"})
        self.assertEqual([step.get("name") for step in checked["steps"]],
                         [None, "archaeology", "idols", "idols", "idols"])

    def test_run_takes_repeated_steps_instead_of_a_file(self):
        done = {"id": "1225-0951-stp", "status": "done", "results": [], "captures": []}
        type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": done}),
                              "/api/agent_jobs": (202, {"ok": True, "job": done})}
        type(self).seen, type(self).bodies = [], []
        code, _out, err = self.run_cli(
            "--why", "from cli", "run",
            "--step", '{"type": "goto", "page": "cards"}',
            "--step", '{"type": "capture"}')
        self.assertEqual(code, 0, err)
        posted = [json.loads(raw) for method, path, raw in type(self).bodies
                  if method == "POST" and path == "/api/agent_jobs"]
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0]["steps"],
                         [{"type": "goto", "page": "cards"}, {"type": "capture"}])
        self.assertEqual(posted[0]["why"], "from cli")
        self.assertIn("id", posted[0])

    def test_run_refuses_both_a_file_and_steps_or_neither(self):
        for argv, needle in (
                (("run",), "give a FILE or at least one --step"),
                (("run", "job.json", "--step", '{"type": "capture"}'), "not both")):
            type(self).seen, type(self).bodies = [], []
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(out, "")
            self.assertIn(needle, err)
            self.assertEqual(type(self).seen, [])

    def test_look_print_round_trips_through_validate_and_run(self):
        type(self).seen, type(self).bodies = [], []
        type(self).answers = {"/api/agent_jobs": (500, {"error": "must not be called"})}
        code, out, err = self.run_cli("--why", "printer", "look", "archaeology",
                                      "--tap", "idols", "--scroll", "--print")
        self.assertEqual(code, 0, err)
        self.assertEqual(type(self).seen, [])
        job = json.loads(out)
        checked = aj.validate(job)
        self.assertEqual(checked["why"], "printer")
        self.assertEqual([s["type"] for s in checked["steps"]],
                         ["goto", "capture", "tap_named", "capture", "scroll_capture"])
        self.assertEqual([s.get("name") for s in checked["steps"]],
                         [None, "archaeology", "idols", "idols", "idols"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "look.json"
            path.write_text(out)
            done = {"id": "1225-0951-prt", "status": "done", "results": [], "captures": []}
            type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": done}),
                                  "/api/agent_jobs": (202, {"ok": True, "job": done})}
            type(self).bodies = []
            code, _out, err = self.run_cli("run", str(path))
            self.assertEqual(code, 0, err)
            posted = [json.loads(raw) for method, _path, raw in type(self).bodies
                      if method == "POST"]
            self.assertEqual(posted[0]["steps"], job["steps"])
            self.assertEqual(posted[0]["why"], "printer")

    def test_quiet_prints_status_results_captures_and_error(self):
        done = {
            "id": "1225-0951-qut", "status": "done",
            "results": [
                {"name": "tooltip", "text": "Line one\nLine two",
                 "crop": "/tmp/02_tooltip.png"},
                {"name": "panel", "text": "Max Stamina +2,",
                 "crop": "/tmp/03_panel.png"},
            ],
            "captures": [
                {"name": "tooltip", "path": "/tmp/02_tooltip.png"},
                {"name": "panel", "path": "/tmp/03_panel.png"},
            ],
        }
        type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": done}),
                              "/api/agent_jobs": (202, {"ok": True, "job": done})}
        code, out, err = self.run_cli("look", "archaeology", "--quiet")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(out.splitlines(), [
            "done",
            "tooltip\tLine one | Line two",
            "panel\tMax Stamina +2,",
            "tooltip\t/tmp/02_tooltip.png",
            "panel\t/tmp/03_panel.png",
        ])
        failed = {
            "id": "1225-0951-fai", "status": "failed", "error": "page did not open",
            "results": [{"name": "tooltip", "text": "Line one\nLine two",
                         "crop": "/tmp/t.png"}],
            "captures": [{"name": "tooltip", "path": "/tmp/t.png"}],
        }
        type(self).answers = {"/api/agent_jobs/1225-0951-fai": (200, {"ok": True, "job": failed})}
        code, out, err = self.run_cli("wait", "1225-0951-fai", "--quiet")
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertEqual(out.splitlines(), [
            "failed",
            "tooltip\tLine one | Line two",
            "tooltip\t/tmp/t.png",
            "error\tpage did not open",
        ])

    def test_quiet_still_shows_a_job_left_in_a_menu_and_a_gem_loss(self):
        job = {"id": "1225-0951-bad", "status": "done", "results": [], "captures": [],
               "ended_on": "menu_page", "gems_delta": -5}
        type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": job})}
        _code, out, _err = self.run_cli("wait", "1225-0951-bad", "--quiet")
        self.assertEqual(out.splitlines(), ["done", "ended_on\tmenu_page", "gems_delta\t-5"])
        job.update(ended_on="mine", gems_delta=None)
        _code, out, _err = self.run_cli("wait", "1225-0951-bad", "--quiet")
        self.assertEqual(out.splitlines(), ["done"])

    def test_quiet_prints_a_scroll_top_result_and_marks_an_unconfirmed_scan(self):
        done = {
            "id": "1226-2350-scr", "status": "done",
            "results": [
                {"type": "scroll_top", "step": 2, "at_top": True, "why": "thumb",
                 "drags": 2, "thumb": [216, 342]},
                {"type": "scroll_top", "step": 4, "at_top": None, "why": "no scrollbar",
                 "drags": 3, "thumb": None},
            ],
            "captures": [
                {"name": "list-1", "path": "/tmp/01_list-1.png", "from_top": False},
                {"name": "list-2", "path": "/tmp/02_list-2.png"},
                {"name": "scan-1", "path": "/tmp/03_scan-1.png", "from_top": None},
                {"name": "ok-1", "path": "/tmp/04_ok-1.png", "from_top": True},
            ],
        }
        type(self).answers = {"/api/agent_jobs/1226-2350-scr": (200, {"ok": True, "job": done})}
        code, out, err = self.run_cli("wait", "1226-2350-scr", "--quiet")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(out.splitlines(), [
            "done",
            "scroll_top\tat_top=true why=thumb drags=2 thumb=216,342",
            "scroll_top\tat_top=null why=no scrollbar drags=3",
            "list-1\t/tmp/01_list-1.png\tfrom_top=false",
            "list-2\t/tmp/02_list-2.png",
            "scan-1\t/tmp/03_scan-1.png\tfrom_top=null",
            "ok-1\t/tmp/04_ok-1.png",
        ])

    def test_quiet_is_accepted_on_look_read_run_and_wait(self):
        done = {"id": "1225-0951-qqq", "status": "done", "results": [], "captures": []}
        type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": done}),
                              "/api/agent_jobs": (202, {"ok": True, "job": done})}
        for argv in (("look", "archaeology", "--quiet"),
                     ("read", "arch_read", "--quiet"),
                     ("run", "--step", '{"type": "capture"}', "--quiet"),
                     ("wait", "1225-0951-qqq", "--quiet")):
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 0, (argv, err))
            self.assertEqual(out.splitlines(), ["done"], argv)

    def test_quiet_prints_nothing_extra_for_a_complete_scan(self):
        done = {
            "id": "1227-0402-ok1", "status": "done", "results": [],
            "captures": [
                {"name": "list-1", "path": "/tmp/01_list-1.png", "from_top": True},
                {"name": "list-2", "path": "/tmp/02_list-2.png", "moved_px": 75,
                 "overlap_px": 791},
                {"name": "list-3", "path": "/tmp/03_list-3.png", "moved_px": 100,
                 "overlap_px": 766, "end_of_list": True, "complete": True},
            ],
        }
        type(self).answers = {"/api/agent_jobs/1227-0402-ok1": (200, {"ok": True, "job": done})}
        code, out, err = self.run_cli("wait", "1227-0402-ok1", "--quiet")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(out.splitlines(), [
            "done",
            "list-1\t/tmp/01_list-1.png",
            "list-2\t/tmp/02_list-2.png",
            "list-3\t/tmp/03_list-3.png",
        ])
        # Second input class: the same fields keep an unconfirmed top's mark.
        done["captures"][0]["from_top"] = False
        type(self).answers = {"/api/agent_jobs/1227-0402-ok1": (200, {"ok": True, "job": done})}
        code, out, err = self.run_cli("wait", "1227-0402-ok1", "--quiet")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[1], "list-1\t/tmp/01_list-1.png\tfrom_top=false")

    def test_quiet_marks_a_gap_and_an_incomplete_scan(self):
        gap = {
            "id": "1227-0402-gap", "status": "done", "results": [],
            "captures": [
                {"name": "list-1", "path": "/tmp/01_list-1.png", "from_top": True},
                {"name": "list-2", "path": "/tmp/02_list-2.png", "moved_px": 75,
                 "overlap_px": 791},
                {"name": "list-3", "path": "/tmp/03_list-3.png", "moved_px": None,
                 "overlap_px": None},
                {"name": "list-4", "path": "/tmp/04_list-4.png", "moved_px": 100,
                 "overlap_px": 766, "end_of_list": True, "complete": False},
            ],
        }
        type(self).answers = {"/api/agent_jobs/1227-0402-gap": (200, {"ok": True, "job": gap})}
        code, out, err = self.run_cli("wait", "1227-0402-gap", "--quiet")
        self.assertEqual(code, 0, err)          # a scan is evidence, not a verdict
        self.assertEqual(err, "")
        self.assertEqual(out.splitlines(), [
            "done",
            "list-1\t/tmp/01_list-1.png",
            "list-2\t/tmp/02_list-2.png",
            "list-3\t/tmp/03_list-3.png\toverlap_px=null",
            "list-4\t/tmp/04_list-4.png\tcomplete=false",
        ])
        # Second input class: not from the top, a small overlap on the last
        # capture, and a zero move on another; 190 px passes, 189 does not.
        for moved, overlap, mark in (
                (676, 190, None), (677, 189, "\toverlap_px=189"),
                (0, 866, "\toverlap_px=866"), (700, None, "\toverlap_px=null")):
            with self.subTest(moved=moved, overlap=overlap):
                job = {
                    "id": "1227-0402-bad", "status": "done", "results": [],
                    "captures": [
                        {"name": "list-1", "path": "/tmp/01_list-1.png",
                         "from_top": False},
                        {"name": "list-2", "path": "/tmp/02_list-2.png",
                         "moved_px": moved, "overlap_px": overlap,
                         "end_of_list": True, "complete": mark is None},
                    ],
                }
                type(self).answers = {"/api/agent_jobs/1227-0402-bad":
                                      (200, {"ok": True, "job": job})}
                code, out, err = self.run_cli("wait", "1227-0402-bad", "--quiet")
                self.assertEqual(code, 0, err)
                expected = "list-2\t/tmp/02_list-2.png" + (mark or "")
                if mark is not None:
                    expected += "\tcomplete=false"
                self.assertEqual(out.splitlines()[2], expected)
                self.assertEqual(out.splitlines()[1],
                                 "list-1\t/tmp/01_list-1.png\tfrom_top=false")

    def test_look_scroll_sends_the_default_max_frames(self):
        type(self).seen, type(self).bodies = [], []
        type(self).answers = {"/api/agent_jobs": (500, {"error": "must not be called"})}
        code, out, err = self.run_cli("--why", "whole list", "look", "cards",
                                      "--scroll", "--print")
        self.assertEqual(code, 0, err)
        self.assertEqual(type(self).seen, [])
        job = aj.validate(json.loads(out))
        self.assertEqual(job["steps"][-1]["type"], "scroll_capture")
        self.assertEqual(job["steps"][-1]["max_frames"], aj.DEFAULT_MAX_FRAMES)

    def test_look_help_shows_seen_as_one_quoted_argument(self):
        import io as _io
        from contextlib import redirect_stdout
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "agent_job_cli", Path(__file__).resolve().parent.parent / "tools" / "agent_job.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        out = _io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as exited:
            cli.main(["look", "--help"])
        self.assertEqual(exited.exception.code, 0)
        self.assertIn('--seen "CAPTURE:X1,Y1,X2,Y2[@X,Y] WHY"', out.getvalue())

    def test_wait_ends_at_once_on_a_status_it_does_not_know(self):
        import time
        for state in ("superseded", None):
            with self.subTest(state=state):
                type(self).answers = {"/api/agent_jobs/1225-0951-new": (
                    200, {"ok": True, "job": {"id": "1225-0951-new", "status": state}})}
                started = time.monotonic()
                code, _out, err = self.run_cli("--timeout", "1", "wait", "1225-0951-new")
                self.assertEqual(code, 1)
                self.assertLess(time.monotonic() - started, 0.75)
                self.assertIn(f"does not know: {state}", err)

    def test_wait_ends_at_once_on_an_inconclusive_job_and_exits_one(self):
        import time
        job = {
            "id": "1225-0951-inc", "status": "inconclusive",
            "results": [{"type": "scroll_until", "step": 2, "name": "scan",
                         "found": None, "matched": None, "box": None, "score": None,
                         "stopped_by": "no_movement", "drags": 2,
                         "from_end": False, "covered": True}],
            "captures": [{"name": "scan", "path": "/tmp/01_scan.png"}],
        }
        type(self).answers = {"/api/agent_jobs/1225-0951-inc": (200, {"ok": True, "job": job})}
        type(self).seen = []
        started = time.monotonic()
        code, out, err = self.run_cli(
            "--timeout", "1", "wait", "1225-0951-inc", "--quiet")
        elapsed = time.monotonic() - started
        self.assertEqual(code, 1)
        self.assertLess(elapsed, 0.75)
        self.assertEqual(
            [path for method, path in type(self).seen
             if path.startswith("/api/agent_jobs/1225-0951-inc")],
            ["/api/agent_jobs/1225-0951-inc?wait=1"])
        self.assertEqual(out.splitlines(), [
            "inconclusive",
            "scroll_until\tscan found=null matched=null stopped_by=no_movement drags=2 "
            "from_end=false covered=true",
            "scan\t/tmp/01_scan.png",
        ])
        self.assertIn("was inconclusive", err)
        self.assertIn("not 'not there'", err)

    def test_quiet_names_a_near_match(self):
        for nearest, text in (({"condition": "found[0]", "score": 0.89, "box": [1, 2, 3, 4]},
                               "nearest=found[0]:0.89"), (None, None)):
            job = {"id": "1225-0951-nea", "status": "inconclusive", "captures": [],
                   "results": [{"type": "scroll_until", "name": "scan", "found": None,
                                "matched": None, "box": None, "score": None, "drags": 2,
                                "stopped_by": "end_of_list", "from_end": True, "covered": True,
                                "moves": [500], "nearest": nearest}]}
            type(self).answers = {"/api/agent_jobs/1225-0951-nea": (200, {"ok": True, "job": job})}
            _code, out, _err = self.run_cli("wait", "1225-0951-nea", "--quiet")
            if text:
                self.assertIn(text, out)
            else:
                self.assertNotIn("nearest", out)

    def test_quiet_prints_scroll_until_results_and_found_false_exits_zero(self):
        done = {
            "id": "1226-2350-unt", "status": "done",
            "results": [
                {"type": "scroll_until", "step": 2, "name": "section",
                 "found": True, "matched": "found[0]",
                 "box": [50, 708, 218, 736], "score": 1.0,
                 "stopped_by": None, "drags": 0,
                 "from_end": False, "covered": True},
                {"type": "scroll_until", "step": 3, "name": "scan",
                 "found": False, "matched": "absent[1]",
                 "box": [10, 20, 30, 40], "score": 0.98,
                 "stopped_by": "absent", "drags": 2,
                 "from_end": False, "covered": False},
                {"type": "scroll_until", "step": 4, "name": "scan",
                 "found": None, "matched": None, "box": None, "score": None,
                 "stopped_by": "max_drags", "drags": 3,
                 "from_end": True, "covered": False},
            ],
            "captures": [{"name": "section", "path": "/tmp/02_section.png"}],
        }
        type(self).answers = {"/api/agent_jobs/1226-2350-unt": (200, {"ok": True, "job": done})}
        code, out, err = self.run_cli("wait", "1226-2350-unt", "--quiet")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(out.splitlines(), [
            "done",
            "scroll_until\tsection found=true matched=found[0] stopped_by=null drags=0 "
            "from_end=false covered=true box=50,708,218,736 score=1.0",
            "scroll_until\tscan found=false matched=absent[1] stopped_by=absent drags=2 "
            "from_end=false covered=false box=10,20,30,40 score=0.98",
            "scroll_until\tscan found=null matched=null stopped_by=max_drags drags=3 "
            "from_end=true covered=false",
            "section\t/tmp/02_section.png",
        ])
        # A found:false result on a done job exits 0 on its own too.
        false_job = {"id": "1226-2350-fal", "status": "done",
                     "results": [done["results"][1]], "captures": []}
        type(self).answers = {"/api/agent_jobs/1226-2350-fal": (
            200, {"ok": True, "job": false_job})}
        code, out, err = self.run_cli("wait", "1226-2350-fal")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["results"][0]["found"], False)


class Api(JobTestCase):
    """The routes, on a bare Flask app with only this blueprint: the real
    dashboard's origin and LAN checks are tested in test_dashboard_security."""

    def setUp(self):
        super().setUp()
        from flask import Flask
        from web.agent_jobs_api import agent_jobs_bp
        app = Flask(__name__)
        app.register_blueprint(agent_jobs_bp)
        self.client = app.test_client()
        self.queued = mock.patch.object(aj, "_queue_run")
        self.queued.start()
        self.addCleanup(self.queued.stop)

    def test_pages_lists_what_a_job_may_do(self):
        body = self.client.get("/api/agent_jobs/pages").get_json()
        self.assertTrue(body["ok"])
        self.assertIn("idols", body["pages"]["archaeology"]["taps"])
        self.assertFalse(body["pages"]["pets"]["confirmed"])
        self.assertIn("cloud", body["forbidden"])
        self.assertEqual(body["readers"]["archaeology"]["workflow"], "arch_read")

    def test_a_good_job_is_accepted_with_its_id(self):
        answer = self.client.post("/api/agent_jobs", json={
            "id": "1225-0951-k3f", "by": "claude", "why": "new rows",
            "steps": [{"type": "goto", "page": "archaeology"}, {"type": "capture"}]})
        self.assertEqual(answer.status_code, 202)
        self.assertEqual(answer.get_json()["job"]["id"], "1225-0951-k3f")
        self.assertEqual(self.client.get("/api/agent_jobs").get_json()["jobs"][0]["status"], "queued")

    def test_a_bad_job_is_refused_with_the_reason_and_stores_nothing(self):
        answer = self.client.post("/api/agent_jobs", json={
            "by": "claude", "why": "x", "steps": [{"type": "tap_xy", "x": 1, "y": 2}]})
        self.assertEqual(answer.status_code, 400)
        self.assertIn("expected one of", answer.get_json()["error"])
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_an_unknown_job_is_a_404(self):
        self.assertEqual(self.client.get("/api/agent_jobs/1225-0000-xxx").status_code, 404)
        self.assertEqual(self.client.post("/api/agent_jobs/1225-0000-xxx/cancel").status_code, 404)

    def test_waiting_answers_as_soon_as_the_job_ends(self):
        job_id = self.queue([{"type": "capture", "name": "mine"}])
        self.run_job(FakeGame())
        body = self.client.get(f"/api/agent_jobs/{job_id}?wait=5").get_json()["job"]
        self.assertEqual(body["status"], "done")

    def test_waiting_ends_on_any_status_that_is_not_queued_or_running(self):
        import time
        for state in ("failed", "superseded"):
            with self.subTest(state=state):
                job_id = self.queue([{"type": "goto", "page": "cards"}])
                with aj._lock:
                    aj._jobs[job_id]["status"] = state
                started = time.monotonic()
                body = self.client.get(f"/api/agent_jobs/{job_id}?wait=3").get_json()["job"]
                self.assertEqual(body["status"], state)
                self.assertLess(time.monotonic() - started, 1.0)

    def test_waiting_ends_on_an_inconclusive_job(self):
        import time
        job_id = self.queue([
            {"type": "goto", "page": "cards"},
            {"type": "scroll_until", "toward": "bottom", "why": "find",
             "found": [{"capture": "label", "rect": [50, 708, 218, 736]}]}])
        folder = (Path(self.tmp.name) / job_id).resolve()
        label = cv2.imread(str(DATA / "agent_jobs/cards_arch_section.png"))
        label[708:736, 50:218] = np.random.default_rng(9).integers(     # on no page
            0, 256, (28, 168, 3), dtype=np.uint8)
        path = folder / "label.png"
        self.assertTrue(cv2.imwrite(str(path), label))
        with aj._lock:
            aj._jobs[job_id]["captures"].append({"name": "label", "path": str(path)})
        record = self.run_job(ThumbGame([frame(CARDS), frame(CARDS)], state=CARDS))
        self.assertEqual(record["status"], "inconclusive", record["error"])
        started = time.monotonic()
        body = self.client.get(f"/api/agent_jobs/{job_id}?wait=5").get_json()["job"]
        self.assertEqual(body["status"], "inconclusive")
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(body["results"][0]["stopped_by"], "no_movement")

    def test_a_capture_is_served_and_nothing_else_is(self):
        job_id = self.queue([{"type": "capture", "name": "mine"}])
        self.run_job(FakeGame())
        answer = self.client.get(f"/api/agent_jobs/{job_id}/files/mine")
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.mimetype, "image/png")
        answer.close()                      # the file handle send_file opened
        for name in ("job.json", "result.json", "..%2Fjob.json", "nope"):
            self.assertEqual(self.client.get(f"/api/agent_jobs/{job_id}/files/{name}").status_code,
                             404, name)

    def test_cancel_reports_what_happened(self):
        job_id = self.queue([{"type": "capture"}])
        body = self.client.post(f"/api/agent_jobs/{job_id}/cancel").get_json()
        self.assertTrue(body["cancelled"])
        self.assertEqual(body["job"]["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
