"""Agent jobs (features/agent_jobs.py, docs/AGENT_JOBS.md).

The job steps run against a fake game built from recorded frames: a tap at a
known place changes which frame `screen()` returns, exactly as the real menu
does. No device, no workflow engine, no web server.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from config import screens  # noqa: E402
from features import agent_jobs as aj  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"


def frame(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img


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
    "attempts", "by", "captures", "ended_at", "ended_on", "error",
    "failed_step", "gems_after", "gems_before", "gems_delta", "id",
    "lock_held_s", "queued_at", "started_at", "status", "steps",
    "steps_done", "waited_s", "why",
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
                                           "max_frames": 6})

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
        self.assertTrue(record["captures"][-1]["end_of_list"])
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
        self.assertIn("only the part a read_text step saved", record["error"])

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


class Store(JobTestCase):
    def test_a_repeated_submit_of_one_id_queues_once(self):
        job = {"by": "a", "why": "b", "steps": [{"type": "capture"}]}
        with mock.patch.object(aj, "_queue_run") as queue_run:
            first = aj.submit(job, "1225-0951-k3f")
            again = aj.submit(job, "1225-0951-k3f")
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(queue_run.call_count, 1)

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
        job = {"by": "test", "why": "a test", "steps": [{"type": "capture"}]}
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

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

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
        code, out, _err = self.run_cli("look", "archaeology", "--why", "test")
        self.assertEqual(code, 0)
        self.assertIn("01_archaeology.png", out)

    def test_a_job_that_failed_exits_one(self):
        failed = {"id": "x", "status": "failed", "error": "page did not open", "ended_on": "mine"}
        type(self).answers = {"/api/agent_jobs/": (200, {"ok": True, "job": failed}),
                              "/api/agent_jobs": (202, {"ok": True, "job": failed})}
        code, out, _err = self.run_cli("look", "archaeology")
        self.assertEqual(code, 1)
        self.assertIn("page did not open", out)

    def test_a_refused_job_exits_two_and_says_why(self):
        type(self).answers = {"/api/agent_jobs": (400, {"ok": False, "error": "unknown page 'nope'"})}
        code, _out, err = self.run_cli("look", "nope")
        self.assertEqual(code, 2)
        self.assertIn("unknown page", err)

    def test_a_job_still_waiting_exits_three_and_warns_against_resubmitting(self):
        queued = {"id": "1225-0951-k3f", "status": "queued"}
        type(self).answers = {"/api/agent_jobs/1225": (200, {"ok": True, "job": queued}),
                              "/api/agent_jobs": (202, {"ok": True, "job": queued})}
        code, _out, err = self.run_cli("look", "archaeology")
        self.assertEqual(code, 3)
        self.assertIn("do not submit it again", err)

    def test_a_server_error_is_not_read_as_an_empty_answer(self):
        type(self).answers = {"/api/agent_jobs": (503, {"error": "restarting"})}
        for argv in (["pages"], ["list"], ["wait", "1225-0951-k3f"]):
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 4, argv)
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
        code, _out, _err = self.run_cli("run", handle.name)
        self.assertEqual(code, 0)
        self.assertIn(("GET", "/api/agent_jobs/1225-0951-own?wait=0"), type(self).seen)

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
