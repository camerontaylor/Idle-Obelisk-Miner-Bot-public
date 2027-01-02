"""currency_panel: the Currencies panel parser (name templates, numbers, tab
selection), its scan against a replayed game and the published dataset, and
the close helper that closes the HUD panels wherever a menu page is closed."""
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
from config import config_workflows as cw
from core.digit_reader import parse_amount
from features import currency_panel as cp, ui_nav, workflows

DATA = Path(__file__).resolve().parent / "data" / "currency_panel"
OTHER = Path(__file__).resolve().parent / "data"


def frame(name):
    path = Path(name) if Path(name).is_absolute() or "/" in name else DATA / name
    img = cv2.imread(str(path))
    assert img is not None, name
    return img


def num(text):
    value = parse_amount(text)
    assert value is not None, text
    return value


# The values on the fixture frames, read off the screenshots (2026-12-18, the
# chests frame 2027-01-02; tests/data/currency_panel/): (slug, "value") or (slug, ("ore", "bars")).
FIXTURES = {
    "chests": "panel_chests.png",
    "ores_w1": "panel_ores_w1.png",
    "ores_w2": "panel_ores_w2.png",
    "ores_w3": "panel_ores_w3.png",
    "stars": "panel_stars.png",
}
EXPECTED = {
    "chests": [   # frame of 2027-01-02 19:02 (Warfront Veins, the 21st row)
        ("item_chests", "345"), ("relic_chests", "135"), ("mythic_chests", "0"),
        ("divine_chests", "0"), ("drone_points", "18.86e9"), ("skill_points", "0"),
        ("stone_veins", "2.997e9"), ("magma_veins", "2.123e9"), ("virtual_veins", "511.0e6"),
        ("space_veins", "597.4e6"), ("cloud_veins", "417.4e6"), ("atomic_veins", "294.6e6"),
        ("deepsea_veins", "181.3e6"), ("beach_veins", "179.9e6"), ("valley_veins", "222.0e6"),
        ("jungle_veins", "166.5e6"), ("volcano_veins", "459.7e6"), ("jurassic_veins", "65.31e6"),
        ("roman_veins", "163.3e6"), ("industrial_veins", "86.43e6"), ("warfront_veins", "27472"),
    ],
    "ores_w1": [
        ("tin", ("56.8e6", "152e12")), ("copper", ("67.2e6", "166e12")),
        ("mithril", ("93.8e6", "116e12")), ("adamant", ("112e6", "138e12")),
        ("runite", ("25.1e6", "85.8e12")), ("citrine", ("97.2e6", "113e12")),
        ("amethyst", ("106e6", "85.7e12")), ("topaz", ("97.2e6", "70.2e12")),
        ("obsidian", ("72.5e6", "50.5e12")), ("demonite", ("25.3e6", "63.9e12")),
        ("vr_tin", ("33.7e6", "37.6e12")), ("vr_amethyst", ("26.6e6", "48.7e12")),
        ("vr_demonite", ("32.1e6", "46.8e12")), ("vr_error", ("9.85e6", "38.8e12")),
        ("lunarium", ("144e6", "33.4e12")), ("earth_c_137", ("102e6", "18.3e12")),
        ("meteorite", ("104e6", "20.6e12")), ("singularity", ("69.7e6", "12.7e12")),
        ("halium", ("110e6", "6.66e12")), ("blasphemite", ("24.3e6", "1.44e12")),
        ("angelite", ("22.9e6", "5.64e12")), ("elysium", ("53.5e6", "2.06e12")),
        ("enemite", ("38.9e6", "2.51e12")), ("beepboopium", ("5.02e6", "4.11e12")),
        ("radion_73", ("5.26e6", "889e9")), ("cranium", ("20.0e6", "570e9")),
    ],
    "ores_w2": [
        ("lapis", ("52.9e6", "3.27e12")), ("quartz", ("25.1e6", "3.99e12")),
        ("glacialite", ("5.78e6", "4.05e12")), ("twinklestone", ("21.5e6", "2.05e12")),
        ("sandcasium", ("8.34e6", "2.16e12")), ("clamite", ("12.6e6", "4.27e12")),
        ("thunderstone", ("52.9e6", "2.88e12")), ("crabrock", ("61.4e6", "2.30e12")),
        ("hailstone", ("31", "1.60e12")), ("frostbite", ("124", "3.04e12")),
        ("icebloom", ("39", "6.70e12")), ("pinguinus", ("43", "1.63e12")),
        ("macawrock", ("131", "1.60e9")), ("cocore", ("112", "3.86e9")),
        ("rafflenium", ("128", "11.1e9")), ("carnivorian", ("147", "2.85e9")),
        ("infernite", ("160", "3.80e9")), ("blood_onyx", ("0", "6.23e9")),
        ("cyrogem", ("241", "2.27e9")), ("pinnaclite", ("165", "1.46e9")),
    ],
    "ores_w3": [  # frame of 2027-01-01 16:52, the first with Ransomite and MVPD-1988
        ("omeletite", ("1.830e6", "597.9e12")), ("resinite", ("624", "21.84e12")),
        ("impactium", ("5", "6.489e15")), ("tricerastone", ("90.33e6", "186.0e12")),
        ("duelysium", ("216", "281.2e12")), ("arcusite", ("145", "121.1e12")),
        ("phalanxite", ("111", "1.121e15")), ("guardium", ("109", "448.5e12")),
        ("cognite", ("49.42e6", "720.9e12")), ("telophite", ("439", "377.2e12")),
        ("steamstone", ("150", "2.452e15")), ("equinine", ("15", "6.050e15")),
        ("dynamite", ("645", "6.699e12")), ("genevium", ("365", "43.88e12")),
        ("manhattite", ("487", "2.749e15")), ("rationium", ("58.20e9", "443.2e12")),
        ("vaporium", ("471.2e9", "374.4e12")), ("palmite", ("86.90e9", "205.1e12")),
        ("ransomite", ("170", "37.05e12")), ("mvpd_1988", ("220", "29.22e12")),
    ],
    "stars": [    # frame of 2026-12-31 09:27, the first with Draco
        ("super_stars", "995"), ("aries", "3750"), ("taurus", "21308"), ("gemini", "15534"),
        ("cancer", "7131"), ("leo", "166931"), ("virgo", "354051"), ("libra", "3471"),
        ("scorpio", "267178"), ("sagittarius", "57761"), ("capricorn", "28859"), ("aquarius", "41476"),
        ("pisces", "269090"), ("ophiuchus", "43626"), ("orion", "464854"), ("hercules", "77502"),
        ("draco", "192278"),
    ],
}
SLOTS = {"chests": (27, 21), "ores_w1": (26, 26), "ores_w2": (20, 20), "ores_w3": (20, 20), "stars": (24, 17)}


class ReadRowsTests(unittest.TestCase):
    def test_every_row_named_and_read(self):
        for tab, fixture in FIXTURES.items():
            with self.subTest(tab=tab):
                rows, info = cp.read_rows(frame(fixture), tab)
                self.assertEqual(info["unnamed"], [])
                self.assertEqual(info["unread"], [])
                self.assertEqual(info["unexpected"], [])
                self.assertFalse(info["truncated"])
                self.assertEqual((info["slots"], info["filled"]), SLOTS[tab])
                self.assertEqual(list(rows), [slug for slug, _ in EXPECTED[tab]])
                for slug, value in EXPECTED[tab]:
                    if isinstance(value, tuple):
                        self.assertEqual(rows[slug], {"ore": num(value[0]), "bars": num(value[1])},
                                         f"{tab}.{slug}")
                    else:
                        self.assertEqual(rows[slug], num(value), f"{tab}.{slug}")

    def test_tab_rows_table(self):
        slugs = []
        for tab, expected in EXPECTED.items():
            with self.subTest(tab=tab):
                self.assertEqual([slug for slug, _ in cp.TAB_ROWS[tab]],
                                 [slug for slug, _ in expected])
                displays = [display for _, display in cp.TAB_ROWS[tab]]
                self.assertTrue(all(displays))
                self.assertEqual(len(set(displays)), len(displays))
                slugs += [slug for slug, _ in cp.TAB_ROWS[tab]]
        self.assertEqual(len(set(slugs)), len(slugs))      # one template per slug

    def test_label_templates_exist_for_every_row(self):
        templates = cp.label_templates()
        for tab, rows in cp.TAB_ROWS.items():
            for slug, _display in rows:
                with self.subTest(slug=slug):
                    self.assertIn(slug, templates, tab)

    def test_a_blank_name_column_is_an_empty_slot(self):
        img = frame("panel_chests.png")
        slots = cp.row_slots(img)
        self.assertEqual(len(slots), 27)
        top, bottom = slots[-1]
        self.assertIsNone(cp.row_label_mask(img, top, bottom))


class GridRegularTests(unittest.TestCase):
    """A settled list draws one evenly spaced box per entry of the tab."""

    def test_every_fixture_is_regular(self):
        for tab, fixture in FIXTURES.items():
            with self.subTest(tab=tab):
                self.assertTrue(cp.grid_regular(cp.row_slots(frame(fixture))))

    def test_a_half_drawn_list_is_not_regular(self):
        img = frame("panel_ores_w3.png")
        bad = unsettled(img)
        self.assertFalse(cp.grid_regular(cp.row_slots(bad)))
        # what the live read of 2026-12-23 20:01 did with such a frame: fewer
        # slots than the tab has, rows missing from the middle of the list
        rows, info = cp.read_rows(bad, "ores_w3")
        self.assertLess(info["slots"], len(cp.row_slots(img)))
        self.assertNotIn("duelysium", rows)

    def test_a_list_still_sliding_in_is_not_regular(self):
        img = frame("panel_ores_w3.png")
        shifted = np.roll(img, 12, axis=0)
        self.assertFalse(cp.grid_regular(cp.row_slots(shifted)))
        self.assertFalse(cp.grid_regular([]))


class SelectedTabTests(unittest.TestCase):
    def test_fixture_tabs(self):
        for tab, fixture in FIXTURES.items():
            with self.subTest(tab=tab):
                self.assertEqual(cp.selected_tab(frame(fixture)), cp.TAB_NUMBER[tab])

    def test_no_tab_row(self):
        for name in ("mine_hud.png", "stat_pages.png"):
            with self.subTest(name=name):
                self.assertIsNone(cp.selected_tab(frame(name)))


class ParseTabsTests(unittest.TestCase):
    def test_blank_reads_all(self):
        self.assertEqual(cp.parse_tabs(None), cp.READABLE)
        self.assertEqual(cp.parse_tabs(""), cp.READABLE)
        self.assertEqual(cp.parse_tabs("  , "), cp.READABLE)

    def test_one_or_more_names(self):
        self.assertEqual(cp.parse_tabs("stars"), ("stars",))
        self.assertEqual(cp.parse_tabs(["stars", "ORES_W1"]), ("ores_w1", "stars"))
        self.assertEqual(cp.parse_tabs("chests,stars,chests"), ("chests", "stars"))

    def test_unknown_tab_raises(self):
        for bad in ("runes", "locked_4", "4", "chests,moon"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    cp.parse_tabs(bad)


class FakeGame:
    """The Currencies panel on the mine: screen() replays the fixture frame of
    the state, tap() moves the state like the game (cart opens the panel on
    tab 3; a tab button selects it, tab 5 excepted; the X closes it).
    `ignore_tabs` makes the tab buttons do nothing (a failed select)."""

    def __init__(self, open_tab=3, ignore_tabs=False, ignore_close=False):
        self.state = "mine"
        self.open_tab = open_tab
        self.ignore_tabs = ignore_tabs
        self.ignore_close = ignore_close
        self.taps = []

    TAB_FRAME = {1: "panel_chests.png", 2: "panel_ores_w1.png",
                 3: "panel_ores_w2.png", 4: "panel_ores_w3.png", 6: "panel_stars.png"}

    def screen(self):
        if self.state == "mine":
            return frame("mine_hud.png")
        return frame(self.TAB_FRAME[self.state])

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))
        if self.state == "mine":
            if abs(x - 836) <= 30 and abs(y - 56) <= 30:      # the cart button
                self.state = self.open_tab
            return
        if abs(x - 450) <= 45 and abs(y - 1362) <= 45:         # the panel's X
            if not self.ignore_close:
                self.state = "mine"
            return
        if not self.ignore_tabs:
            for number, cx in cp.TAB_X.items():
                if abs(x - cx) <= 30 and abs(y - cp.TAB_Y) <= 25 and number in self.TAB_FRAME:
                    self.state = number


def unsettled(img, first=3, count=3):
    """A frame caught mid-animation: `count` boxes from `first` drawn as one
    tall box, the way the live ores_w3 read of 2026-12-23 20:01 saw them."""
    bad = img.copy()
    slots = cp.row_slots(img)
    bad[slots[first][0]:slots[first + count - 1][1] + 1, 100:740] = cp.ROW_BOX
    return bad


class SettlingGame(FakeGame):
    """FakeGame whose tab 4 serves `unsettled_for` half-drawn frames first."""

    def __init__(self, unsettled_for=0, **kwargs):
        super().__init__(**kwargs)
        self.unsettled_for = unsettled_for

    def screen(self):
        img = super().screen()
        if self.state == 4 and self.unsettled_for > 0:
            self.unsettled_for -= 1
            return unsettled(img)
        return img


def noop_sleep(_s):
    return None


class ScanTests(unittest.TestCase):
    def setUp(self):
        self._saved = (state.currency_panel, state.currency_panel_ts,
                       state.currency_panel_tabs, state.currency_panel_last_error)
        state.currency_panel = None
        state.currency_panel_ts = 0.0
        state.currency_panel_tabs = []
        state.currency_panel_last_error = ""

    def tearDown(self):
        (state.currency_panel, state.currency_panel_ts,
         state.currency_panel_tabs, state.currency_panel_last_error) = self._saved

    def test_a_tab_is_read_once_its_rows_stand_still(self):
        game = SettlingGame(unsettled_for=3)
        result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="ores_w3")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(len(result["dataset"]["ores_w3"]), 20)
        self.assertEqual(result["dataset"]["ores_w3"]["duelysium"],
                         {"ore": num("216"), "bars": num("281.2e12")})
        self.assertEqual(game.state, "mine")

    def test_a_tab_is_read_after_the_game_redrew_its_old_numbers(self):
        """2027-01-02: each tab shows the numbers of its last visit for up to 0.83 s."""
        game, waited = FakeGame(), {}
        old = frame("panel_stars.png").copy()
        top, bottom = cp.row_slots(old)[1]                     # Aries: another number, the same boxes
        other = cp.row_slots(old)[2]
        old[top:bottom + 1, 328:470] = old[other[0]:other[0] + bottom - top + 1, 328:470]
        self.assertNotEqual(cp.read_rows(old, "stars")[0]["aries"], cp.read_rows(frame("panel_stars.png"), "stars")[0]["aries"])

        def screen():
            return old if game.state == 6 and waited.get(6, 0.0) < 0.83 else game.screen()

        def sleep(seconds):
            waited[game.state] = waited.get(game.state, 0.0) + seconds

        result = cp.scan(screen, game.tap, sleep, lambda m: None, tabs="stars")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["dataset"]["stars"]["aries"], num(dict(EXPECTED["stars"])["aries"]))

    def test_a_tab_whose_rows_never_settle_is_not_read(self):
        """A half-drawn frame must never be published: its missing rows would
        read as resources that are gone, not as ones that were not read."""
        state.currency_panel = {"ores_w3": {"duelysium": {"ore": 153.0, "bars": 21.5e9}}}
        state.currency_panel_tab_ts = {"ores_w3": time.time()}
        game = SettlingGame(unsettled_for=10 ** 6)
        with mock.patch.object(cp, "SETTLE_TIMEOUT_S", 0.05):
            result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="ores_w3")
        self.assertFalse(result["ok"])
        self.assertNotIn("ores_w3", result["dataset"] or {})
        self.assertIn("did not settle", result["info"]["ores_w3"]["error"])
        self.assertEqual(result["ended_on"], "mine")           # the panel still closes
        # the tab counts as unread, so the next reader reads it again
        self.assertNotIn("ores_w3", state.currency_panel_tab_ts)
        self.assertEqual(state.currency_panel["ores_w3"]["duelysium"]["bars"], 21.5e9)

    def test_world3_tab_still_locked_reads_the_others(self):
        game = FakeGame()
        game.TAB_FRAME = {n: f for n, f in FakeGame.TAB_FRAME.items() if n != 4}
        with mock.patch.object(cp, "TAB_TIMEOUT_S", 0.05):
            result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["tabs"], ["chests", "ores_w1", "ores_w2", "stars"])
        self.assertIn("did not select", result["info"]["ores_w3"]["error"])
        self.assertEqual(game.state, "mine")

    def test_all_tabs_from_the_mine(self):
        game = FakeGame()
        result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["ended_on"], "mine")
        self.assertEqual(result["tabs"], list(cp.READABLE))
        self.assertEqual(game.taps, [(836, 56), (296, 173), (379, 173), (463, 173),
                                     (546, 173), (713, 173), (450, 1362)])
        self.assertEqual(sorted(result["dataset"]["stars"]), sorted(slug for slug, _ in EXPECTED["stars"]))
        self.assertEqual(result["dataset"]["ores_w1"]["tin"],
                         {"ore": num("56.8e6"), "bars": num("152e12")})
        self.assertEqual(state.currency_panel, result["dataset"])
        self.assertEqual(state.currency_panel_tabs, list(cp.READABLE))
        self.assertGreater(state.currency_panel_ts, 0.0)
        self.assertEqual(state.currency_panel_last_error, "")
        self.assertEqual(cp.value("stars", "leo"), num("166931"))
        self.assertEqual(cp.value("ores_w2", "rafflenium", "ore"), num("128"))

    def test_the_logged_duration_is_the_scan_time(self):
        # 2026-12-18 live: "read ores_w2 in 1791963560.7s" (wall clock minus monotonic)
        # A controlled clock: the scan starts at monotonic 100.0, every later reading is
        # 103.5, the wall clock is far away (the bug subtracted across the two).
        from types import SimpleNamespace
        from unittest import mock
        readings = iter([100.0])
        clock = SimpleNamespace(monotonic=lambda: next(readings, 103.5), time=lambda: 1.79e9)
        game, logs = FakeGame(), []
        with mock.patch.object(cp, "time", clock):
            cp.scan(game.screen, game.tap, noop_sleep, logs.append, tabs="stars")
        self.assertIn("[CURRENCY] read stars in 3.5s", logs)
        self.assertEqual(state.currency_panel_ts, 1.79e9)          # wall clock kept for the age checks

    def test_only_the_requested_tabs_are_read(self):
        game = FakeGame()
        result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="stars")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["tabs"], ["stars"])
        self.assertEqual(list(result["dataset"]), ["stars"])
        self.assertEqual(game.taps, [(836, 56), (713, 173), (450, 1362)])
        self.assertEqual(state.currency_panel, result["dataset"])
        self.assertEqual(state.currency_panel_tabs, ["stars"])

    def test_a_tab_already_selected_is_not_tapped(self):
        game = FakeGame(open_tab=3)
        result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="ores_w2")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["tabs"], ["ores_w2"])
        self.assertEqual(game.taps, [(836, 56), (450, 1362)])

    def test_unknown_tab_raises_and_leaves_the_state(self):
        game = FakeGame()
        with self.assertRaises(ValueError):
            cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="runes")
        self.assertEqual(game.taps, [])
        self.assertIsNone(state.currency_panel)

    def test_panel_that_does_not_open(self):
        taps = []
        with mock.patch.object(cp, "OPEN_TIMEOUT_S", 0.0):
            result = cp.scan(lambda: frame("mine_hud.png"), lambda x, y: taps.append((x, y)),
                             noop_sleep, lambda m: None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "the Currencies panel did not open")
        self.assertEqual(len(taps), 1)                 # the cart tap, no blind close
        self.assertEqual(state.currency_panel_last_error, "the Currencies panel did not open")
        self.assertIsNone(state.currency_panel)

    def test_cart_button_missing(self):
        mine = frame("mine_hud.png").copy()
        mine[20:95, 795:880] = (81, 80, 105)              # paint the carts button over
        self.assertEqual(ui_nav.where(mine), "mine")
        taps = []
        result = cp.scan(lambda: mine, lambda x, y: taps.append((x, y)), noop_sleep, lambda m: None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "cart button not found")
        self.assertEqual(taps, [])
        self.assertEqual(state.currency_panel_last_error, "cart button not found")

    def test_not_on_the_mine(self):
        taps = []
        with mock.patch.object(ui_nav, "back_to_mine", return_value="menu_page"):
            result = cp.scan(lambda: frame(OTHER / "targets" / "workshop_page.png"),
                             lambda x, y: taps.append((x, y)), noop_sleep, lambda m: None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "not on the mine (menu_page)")
        self.assertEqual(result["ended_on"], "menu_page")
        self.assertEqual(taps, [])

    def test_a_tab_that_does_not_select_is_reported_and_the_panel_is_closed(self):
        game = FakeGame(open_tab=3, ignore_tabs=True)
        with mock.patch.object(cp, "TAB_TIMEOUT_S", 0.0):
            result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="stars")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "no tab could be read")
        self.assertIn("did not select", result["info"]["stars"]["error"])
        self.assertEqual(result["ended_on"], "mine")
        self.assertEqual(game.taps[-1], (450, 1362))    # the panel is closed

    def test_a_panel_left_open_is_used_and_closed(self):
        game = FakeGame(open_tab=6)
        game.state = 6                                   # a previous run left it open on stars
        result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="stars")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(game.taps, [(450, 1362)])       # no cart tap, only the close
        self.assertEqual(result["ended_on"], "mine")

    def test_a_panel_that_does_not_close_fails_and_keeps_the_rows_it_read(self):
        game = FakeGame(open_tab=6, ignore_close=True)
        with mock.patch.object(cp, "CLOSE_TIMEOUT_S", 0.0):
            result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="stars")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "the panel did not close (ended on currency_panel)")
        self.assertEqual(result["ended_on"], "currency_panel")
        self.assertEqual(list(result["dataset"]), ["stars"])       # read, so published
        self.assertEqual(state.currency_panel, result["dataset"])
        self.assertEqual(state.currency_panel_tabs, ["stars"])
        self.assertEqual(state.currency_panel_last_error,
                         "the panel did not close (ended on currency_panel)")

    def test_a_clean_close_clears_the_error(self):
        state.currency_panel_last_error = "old error"
        game = FakeGame(open_tab=6)
        result = cp.scan(game.screen, game.tap, noop_sleep, lambda m: None, tabs="stars")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(state.currency_panel_last_error, "")

    def test_a_fade_frame_at_close_time_is_waited_out_not_given_up_on(self):
        """2026-12-24 20:13 and 2026-12-25 14:34: the close read one frame, it
        was caught mid-fade and named no page, so _close_panel returned at once
        without tapping. The panel stayed open and the next workflow tapped
        into it and aborted. The fade frame must be waited out instead."""
        fade = np.zeros((1600, 900, 3), np.uint8)          # names no page
        self.assertEqual(ui_nav.locate(fade)[0], "unknown")
        shots = [fade, fade, frame("panel_chests.png"), frame("mine_hud.png")]
        taps = []
        page = cp._close_panel(lambda: shots.pop(0) if shots else frame("mine_hud.png"),
                               lambda x, y: taps.append((x, y)), noop_sleep, None)
        self.assertEqual(page, "mine")
        self.assertEqual(taps, [(450, 1362)])              # it did close the panel

    def test_a_fade_that_never_clears_still_reports_rather_than_hangs(self):
        fade = np.zeros((1600, 900, 3), np.uint8)
        taps = []
        with mock.patch.object(cp, "CLOSE_TIMEOUT_S", 0.0):
            page = cp._close_panel(lambda: fade, lambda x, y: taps.append((x, y)),
                                   noop_sleep, None)
        self.assertEqual(page, "unknown")
        self.assertEqual(taps, [])                         # never taps blind

    def test_an_already_closed_panel_is_still_answered_from_one_frame(self):
        taps = []
        page = cp._close_panel(lambda: frame("mine_hud.png"),
                               lambda x, y: taps.append((x, y)), noop_sleep, None)
        self.assertEqual(page, "mine")
        self.assertEqual(taps, [])

    def test_stat_pages_is_closed_before_the_cart(self):
        shots = [frame("stat_pages.png"), frame("mine_hud.png"), frame("panel_chests.png"),
                 frame("mine_hud.png")]
        taps = []

        def screen():
            return shots[min(len(taps), len(shots) - 1)] if shots else None

        def tap(x, y):
            taps.append((int(x), int(y)))

        result = cp.scan(screen, tap, noop_sleep, lambda m: None, tabs="chests")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(taps[0], (450, 1362))           # the Stat Pages panel's X
        self.assertEqual(taps[1][0], 836)                # the cart button after it
        self.assertEqual(taps[-1], (450, 1362))          # the currencies X


class WorkflowStepTests(unittest.TestCase):
    def setUp(self):
        self._saved = (state.currency_panel, state.currency_panel_ts,
                       state.currency_panel_tabs, state.currency_panel_last_error)
        state.currency_panel = None
        state.currency_panel_ts = 0.0
        state.currency_panel_tabs = []
        state.currency_panel_last_error = ""

    def tearDown(self):
        (state.currency_panel, state.currency_panel_ts,
         state.currency_panel_tabs, state.currency_panel_last_error) = self._saved

    def test_step_reads_and_publishes(self):
        game = FakeGame()
        self.assertIn("read_currency_panel", workflows._STEP_EXECUTORS)
        with mock.patch.object(workflows, "_game_io",
                               return_value=(game.screen, game.tap, noop_sleep)):
            ok = workflows._step_read_currency_panel({"tabs": "stars"}, {})
        self.assertTrue(ok)
        self.assertEqual(sorted(state.currency_panel), ["stars"])
        self.assertEqual(state.currency_panel_tabs, ["stars"])

    def test_step_optional_on_an_unknown_tab(self):
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: None, lambda x, y: None, noop_sleep)):
            ok = workflows._step_read_currency_panel({"tabs": "runes", "optional": True}, {})
        self.assertTrue(ok)
        self.assertTrue(workflows._last_click_template_missed)
        ok = workflows._step_read_currency_panel({"tabs": "runes"}, {})
        self.assertFalse(ok)

    def test_step_fails_when_the_read_fails(self):
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: None, lambda x, y: None, noop_sleep)):
            self.assertFalse(workflows._step_read_currency_panel({}, {}))
            self.assertTrue(workflows._step_read_currency_panel({"optional": True}, {}))

    def test_step_fails_when_the_panel_stays_open(self):
        game = FakeGame(open_tab=6, ignore_close=True)
        with mock.patch.object(workflows, "_game_io",
                               return_value=(game.screen, game.tap, noop_sleep)), \
                mock.patch.object(cp, "CLOSE_TIMEOUT_S", 0.0):
            self.assertFalse(workflows._step_read_currency_panel({"tabs": "stars"}, {}))
            self.assertEqual(sorted(state.currency_panel), ["stars"])   # rows kept
            self.assertTrue(workflows._step_read_currency_panel(
                {"tabs": "stars", "optional": True}, {}))


class CloseHelperTests(unittest.TestCase):
    """_close_menu closes the menu pages' shared X, else the HUD panels' X,
    and waits for either to be gone."""

    def test_shape(self):
        step = cw._close_menu("close x", timeout_s=0.5)
        self.assertEqual((step["type"], step["on_missing_template"]), ("if", "false"))
        branch = step["branches"][0]
        self.assertEqual(branch["condition"]["template"], "menu/close_menu_tpl")
        menu_click = branch["steps"][0]
        panel_click = step["else_steps"][0]
        self.assertEqual(menu_click["template"], "menu/close_menu_tpl")
        self.assertEqual(panel_click["template"], "hud/panel_close_tpl")
        for click in (menu_click, panel_click):
            self.assertTrue(click["optional"])
            self.assertTrue(click["use_prev_screenshot"])
            # 2026-12-25: expect, not settle - a close that does not take is
            # retried and reported instead of being continued past.
            self.assertNotIn("settle", click)
            self.assertEqual(click["expect"]["kind"], "not")
            self.assertEqual(click["expect_timeout_s"], 0.5)
            self.assertGreaterEqual(click["expect_retries"], 1)
            any_open = click["expect"]["condition"]
            self.assertEqual(any_open["kind"], "any")
            self.assertEqual([c["template"] for c in any_open["conditions"]],
                             ["menu/close_menu_tpl", "hud/panel_close_tpl"])
        images = Path(__file__).resolve().parents[1] / "images" / "workflows"
        self.assertTrue((images / "hud" / "panel_close_tpl.png").is_file())

    def check(self, img, menu, panel):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)      # _wf_screen() is gray by default
        with mock.patch.object(workflows, "_wf_screen", return_value=gray):
            got_menu = workflows._eval_condition(cw._menu_page_open(), {}, False, "false")[0]
            got_panel = workflows._eval_condition(cw._panel_open(), {}, False, "false")[0]
            got_any = workflows._eval_condition(cw._page_open_any(), {}, False, "false")[0]
        self.assertEqual((got_menu, got_panel), (menu, panel))
        self.assertEqual(got_any, menu or panel)

    def test_conditions_on_the_fixtures(self):
        self.check(frame("panel_chests.png"), False, True)
        self.check(frame("panel_stars.png"), False, True)
        self.check(frame("stat_pages.png"), False, True)
        # an older capture: the panel leaves the shared menu X visible, and the
        # menu branch goes first (unchanged behaviour for a menu page)
        self.check(frame(OTHER / "metrics" / "stats_pages_1.png"), True, True)
        self.check(frame(OTHER / "targets" / "workshop_page.png"), True, False)
        self.check(frame("mine_hud.png"), False, False)

    def test_the_panel_x_matches_only_the_panels_in_the_fixtures(self):
        """Every 900x1600 fixture that shows the panel X is a HUD panel, so the
        else branch of _close_menu cannot fire on the mine or a menu page."""
        import glob
        tpl = cv2.imread(str(Path(__file__).resolve().parents[1] / "images" / "workflows"
                               / "hud" / "panel_close_tpl.png"), cv2.IMREAD_GRAYSCALE)
        found = []
        for path in glob.glob(str(OTHER / "**" / "*.png"), recursive=True):
            img = cv2.imread(path)
            if img is None or img.shape[:2] != (1600, 900):
                continue
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            score = float(cv2.matchTemplate(gray[1320:1410, 405:495], tpl,
                                            cv2.TM_CCOEFF_NORMED).max())
            if score >= 0.9:
                found.append((Path(path).name, ui_nav.where(gray)))
        self.assertEqual(sorted(found), [
            ("panel_chests.png", "currency_panel"),
            ("panel_ores_w1.png", "currency_panel"),
            ("panel_ores_w2.png", "currency_panel"), ("panel_ores_w3.png", "currency_panel"), ("panel_stars.png", "currency_panel"),
            ("stat_pages.png", "stat_pages"), ("stats_pages_1.png", "stat_pages"),
        ])


if __name__ == "__main__":
    unittest.main()
