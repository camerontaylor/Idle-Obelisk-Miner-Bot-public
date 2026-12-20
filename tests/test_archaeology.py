"""Archaeology read (features/archaeology.py, core/mono_text.py): the readers
on frames recorded 2026-12-20 (tests/data/archaeology/, the owner navigating
by hand), and the flow on a fake game that follows the taps and drags."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from features import archaeology as arch  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "archaeology"
MINE = Path(__file__).resolve().parent / "data" / "stats_export" / "mine.png"
_frames = {}


def frame(name):
    if name not in _frames:
        path = MINE if name == "mine" else DATA / f"{name}.png"
        img = cv2.imread(str(path))
        assert img is not None, name
        _frames[name] = img
    return _frames[name]


POPUP = {"arch_level": 44, "highest_stage": 15, "max_stamina": 170, "current_stamina": 145, "damage": 118,
         "armor_pen": 61, "atk_speed": 1, "crit_chance": 50.25, "crit_damage": 2.01, "super_crit_chance": 5.60,
         "super_crit_damage": 2, "ability_instacharge": 0, "gold_crosshair_chance": 10.50,
         "gold_crosshair_multi": 3, "exp_gain": 1.92, "fragment_gain": 2.55, "exp_mod_chance": 4.20,
         "exp_mod_gain": 3, "loot_mod_chance": 9.75, "loot_mod_gain": 5, "speed_mod_chance": 4.80,
         "speed_mod_gain": 10, "speed_mod_atk_rate": 2, "stamina_mod_chance": 5.25, "stamina_mod_gain": 5}
LEVELS = {3: (1, 48), 4: (0, 25), 5: (3, 25), 20: (16, 25), 21: (14, 20), 22: (1, 10), 23: (2, 5)}


class ReaderTests(unittest.TestCase):
    def test_popup_values(self):
        values, texts, failed = arch.read_popup(frame("popup"))
        self.assertEqual(failed, [])
        self.assertEqual(values, {k: float(v) for k, v in POPUP.items()})
        self.assertEqual(texts["Crit Chance"], "50.25%")
        self.assertEqual(texts["Atk Speed"], "1/sec")

    def test_popup_template(self):
        self.assertTrue(arch.popup_open(frame("popup")))
        for name in ("popup_closed", "upgrades_open", "upgrades_top", "main_menu", "mine"):
            self.assertFalse(arch.popup_open(frame(name)), name)

    def test_header_balances(self):
        for name, common, rare in (("upgrades_open", 89.90, 76.62), ("upgrades_top", 89.99, 76.72),
                                   ("upgrades_s2", 89.99, 76.75), ("upgrades_bottom", 90.03, 76.79)):
            got, failed = arch.read_header(frame(name))
            self.assertEqual(failed, [], name)
            self.assertEqual((got["common"], got["rare"], got["epic"], got["legendary"]),
                             (common, rare, 38.26, 1.51), name)
            self.assertEqual([got[f"slot{i}"] for i in range(5, 9)], [0.0] * 4)

    def test_stat_split(self):
        split, unspent, failed = arch.read_split(frame("upgrades_top"))
        self.assertEqual(failed, [])
        self.assertEqual(split, {"Str": 3, "Agi": 2, "Per": 18, "Int": 0, "Luck": 21})
        self.assertEqual(unspent, 0)
        split, _, failed = arch.read_split(frame("upgrades_open"))
        self.assertIsNone(split)
        self.assertTrue(failed)

    def test_rows_on_every_list_frame(self):
        # upgrades_s1..s3 were not used to cut the glyphs (tools/cut_arch_glyphs.py)
        seen = {}
        for name in ("upgrades_open", "upgrades_s1", "upgrades_s2", "upgrades_s3", "upgrades_bottom"):
            for r in arch.read_rows(frame(name)):
                if "locked_stage" in r:
                    seen.setdefault("locked", set()).add(r["locked_stage"])
                    continue
                self.assertIsNotNone(r["row"], (name, r))
                self.assertFalse(r["tentative"])
                self.assertEqual((r["level"], r["max"]), LEVELS[r["row"]], (name, r))
                seen[r["row"]] = r["kind"]
        self.assertEqual(seen.pop("locked"), {17, 18, 20})
        self.assertEqual(seen, {3: "gem", 4: "gem", 5: "gem", 20: "fragment", 21: "fragment",
                                22: "fragment", 23: "fragment"})

    def test_partial_panels_are_skipped(self):
        # upgrades_s1: the stat panels above and the cut-off Flat Damage row below
        self.assertEqual([r["row"] for r in arch.read_rows(frame("upgrades_s1"))], [3, 4, 5])
        # the popup hides the panels it covers; only the rows below it are whole
        self.assertTrue(all(r["top"] > 745 for r in arch.read_rows(frame("popup"))))

    def test_cards(self):
        cards, failed = arch.read_cards(frame("cards_bottom"))
        self.assertEqual(failed, [])
        self.assertEqual(cards, {"dirt1": 3, "com1": 2, "rare1": 3, "epic1": 2})
        cards, failed = arch.read_cards(frame("cards_mid"))
        self.assertIsNone(cards)

    def test_identify(self):
        self.assertEqual(arch.identify("gem", "Max Stamina +2, Stamina Mod Chance +0.05%"), (3, False))
        self.assertEqual(arch.identify("fragment", "Max Stamina +2, Stamina Mod Chance +0.05%"), (14, True))
        self.assertEqual(arch.identify("fragment", "Flat Damage +1"), (9, True))
        self.assertEqual(arch.identify("fragment", "Flat Damage +2"), (15, True))
        self.assertEqual(arch.identify("fragment", "Something New +1"), (None, False))
        self.assertEqual(arch.identify("fragment", "Flat ?amage +2"), (None, False))

    def test_engine_rows(self):
        rows = [{"row": r, "level": lv} for r, (lv, _mx) in LEVELS.items()]
        engine, assumed, failed = arch.engine_upgrades(rows, 15)
        self.assertEqual(failed, [])
        self.assertEqual(sorted(assumed), [8, 9, 10, 11, 13, 14, 15, 16, 18, 25, 26])
        self.assertEqual((engine[9], engine[18], engine[26], engine[3], engine[20]), (25, 15, 5, 1, 16))
        engine, assumed, failed = arch.engine_upgrades(rows, 14)
        self.assertEqual(engine[26], 0)            # not unlocked before stage 15
        self.assertNotIn(26, assumed)
        _engine, _assumed, failed = arch.engine_upgrades(rows[1:], 15)
        self.assertEqual(failed, ["upgrade row 3 not read"])
        # an unidentified row on screen (row 9 with a misread glyph, box 10/25)
        # blocks the hidden-row inference: row 9 must not be exported as 25
        engine, assumed, failed = arch.engine_upgrades(rows + [{"row": None, "level": 10, "max": 25}], 15)
        self.assertEqual(assumed, [])
        self.assertNotIn(9, engine)
        self.assertIn("upgrade row 9 not seen; not assumed maxed while 1 row(s) on screen are unidentified", failed)
        self.assertEqual(engine[3], 1)

    def test_parse_value(self):
        self.assertEqual([arch.parse_value(t) for t in ("44", "50.25%", "2.01x", "+10", "1/sec", "4?", "")],
                         [44.0, 50.25, 2.01, 10.0, 1.0, None, None])


class FakeGame:
    """Screens follow the taps and drags the way the game did on 2026-12-20."""

    LIST = ["upgrades_top", "upgrades_s1", "upgrades_s2", "upgrades_s3", "upgrades_bottom"]

    def __init__(self, popup_opens=True, popup_closes=True, list_scrolls=True):
        self.page = "mine"
        self.popup_opens, self.popup_closes, self.list_scrolls = popup_opens, popup_closes, list_scrolls
        self.taps, self.swipes = [], []

    def screen(self):
        return frame(self.page)

    def tap(self, x, y):
        self.taps.append((self.page, int(x), int(y)))
        near = lambda px, py, r=30: abs(x - px) <= r and abs(y - py) <= r  # noqa: E731
        if self.page == "mine" and near(450, 1508):
            self.page = "main_menu"
        elif self.page == "main_menu" and near(167, 700):
            self.page = "upgrades_open"
        elif self.page in ("upgrades_open", "upgrades_top") + tuple(self.LIST) and near(450, 1508):
            self.page = "main_menu_over_arch"
        elif self.page == "main_menu_over_arch" and near(167, 550):
            self.page = "cards_mid"
        elif self.page == "upgrades_open" and near(147, 157):
            if self.popup_opens:
                self.page = "popup"
        elif self.page == "popup" and near(147, 157):
            if self.popup_closes:
                self.page = "popup_closed"
        elif self.page != "mine" and near(550, 1512):
            self.page = "mine"
        else:
            raise AssertionError(f"unexpected tap {(x, y)} on {self.page}")

    def swipe(self, direction, area, distance, ms):
        self.swipes.append((self.page, direction))
        assert 840 <= (area[0] + area[2]) // 2 <= 880, area      # drags only in the right margin
        if not self.list_scrolls:
            return
        if self.page in ("upgrades_open", "popup_closed") and direction == "down":
            self.page = "upgrades_top"
        elif self.page in self.LIST and direction == "up":
            self.page = self.LIST[min(self.LIST.index(self.page) + 1, len(self.LIST) - 1)]
        elif self.page in self.LIST and direction == "down":
            self.page = self.LIST[max(self.LIST.index(self.page) - 1, 0)]
        elif self.page == "cards_mid" and direction == "up":
            self.page = "cards_bottom"
        elif self.page == "cards_bottom":
            pass
        else:
            raise AssertionError(f"unexpected drag {direction} on {self.page}")


class FlowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_game(self, game):
        logs = []
        result = arch.read_all(game.screen, game.tap, game.swipe, lambda _s: None, logs.append,
                               now=0, out_dir=self.out)
        return result, logs

    def test_full_read(self):
        game = FakeGame()
        result, logs = self.run_game(game)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["ended_on"], "mine")
        data = json.loads((self.out / "latest.json").read_text())
        self.assertEqual(data["failed"], [])
        self.assertTrue(data["complete"])
        self.assertEqual(data["popup"], {k: float(v) for k, v in POPUP.items()})
        self.assertEqual((data["arch_level"], data["highest_stage"]), (44, 15))
        self.assertEqual(data["split"], {"Str": 3, "Agi": 2, "Per": 18, "Int": 0, "Luck": 21})
        self.assertEqual(data["cards"], {"dirt1": 3, "com1": 2, "rare1": 3, "epic1": 2})
        self.assertEqual(data["fragments"]["common"], 90.03)
        self.assertEqual(data["locked_stages"], [17])
        engine = {int(k): v for k, v in data["engine_upgrades"].items()}
        for row, (level, _mx) in LEVELS.items():
            self.assertEqual(engine[row], level)
        self.assertEqual(engine[9], 25)
        self.assertIn(9, data["assumed_max"])
        self.assertTrue(Path(result["path"]).is_file())
        # the stats popup was opened and closed on its button, nothing else tapped on the page
        arch_taps = [(p, x, y) for p, x, y in game.taps if p.startswith(("upgrades", "popup"))]
        self.assertEqual([p for p, _x, _y in arch_taps], ["upgrades_open", "popup", "upgrades_s3"])
        self.assertEqual(game.page, "mine")
        # it stopped at the first locked row instead of scrolling to the end
        self.assertEqual([d for _p, d in game.swipes], ["down", "up", "up", "up", "up"])

    def test_popup_that_does_not_open_is_marked(self):
        game = FakeGame(popup_opens=False)
        result, _ = self.run_game(game)
        self.assertTrue(result["ok"])
        data = result["data"]
        self.assertFalse(data["complete"])
        self.assertIn("stats popup did not open", data["failed"])
        self.assertIsNone(data["arch_level"])
        self.assertEqual(data["split"]["Per"], 18)      # the rest still read
        self.assertEqual(game.page, "mine")

    def test_popup_that_does_not_close_aborts_and_closes(self):
        game = FakeGame(popup_closes=False)
        result, logs = self.run_game(game)
        self.assertIn("did not close", result["error"])
        self.assertTrue(result["ok"])                    # the popup values are saved, marked partial
        self.assertFalse(result["data"]["complete"])
        self.assertEqual(result["data"]["popup"]["damage"], 118.0)
        self.assertEqual(result["data"]["rows"], [])
        self.assertEqual(game.page, "mine")
        self.assertEqual(game.swipes, [])

    def test_list_that_does_not_scroll_gives_up(self):
        game = FakeGame(list_scrolls=False)
        result, _ = self.run_game(game)
        self.assertIn("top of the Upgrades list not reached", result["error"])
        self.assertEqual(len(game.swipes), arch.MAX_TOP_SCROLLS)
        self.assertEqual(game.page, "mine")

    def test_not_on_the_mine_and_cannot_close(self):
        game = FakeGame()
        game.page = "popup"
        with mock.patch.object(arch.ui_nav, "back_to_mine", return_value="unknown"):
            result, _ = self.run_game(game)
        self.assertFalse(result["ok"])
        self.assertEqual(game.taps, [])
        self.assertFalse((self.out / "latest.json").exists())


class WorkflowTests(unittest.TestCase):
    def test_workflow_is_manual_only_and_valid(self):
        import config.config_workflows as cfg_wf
        from config.validation import validate_workflows
        wf = cfg_wf._DEFAULT_WORKFLOWS["arch_read"]
        self.assertFalse(wf["enabled_default"])
        self.assertTrue(wf["manual_only"])
        validate_workflows({"arch_read": wf})

    def test_manual_only_is_never_eligible(self):
        import config.app_state as state
        from features import workflows
        self.assertIn("arch_read", workflows._STEP_EXECUTORS)
        fake = {"arch_read": {"name": "a", "manual_only": True, "steps": []},
                "other": {"name": "b", "steps": []}}
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS", fake), \
                mock.patch.dict(state.workflows, {"arch_read": {"enabled": True}, "other": {"enabled": True}}), \
                mock.patch.object(workflows, "_wf_auto_enabled", return_value=True):
            slugs = [slug for slug, _wf, _rt in workflows._eligible_workflows()]
        self.assertEqual(slugs, ["other"])

    def test_step_logs_and_fails_without_a_read(self):
        from features import workflows
        with mock.patch.object(workflows, "_game_io", return_value=(lambda: None, lambda x, y: None, lambda s: None)):
            self.assertFalse(workflows._step_arch_read({}, {"name": "w"}))
            self.assertTrue(workflows._step_arch_read({"optional": True}, {"name": "w"}))


if __name__ == "__main__":
    unittest.main()
