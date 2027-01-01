"""web/resources.py: the Resources tab shows the last read balances with their
age, named and drawn like the game; missing stays missing."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import config.app_state as state
import config.settings as s
from features import currency_panel, game_data, metrics, run_tracker
from web import resources

ICONS = Path(__file__).resolve().parent.parent / "web" / "static" / "images" / "game"


class ResourcesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(metrics.reset_for_tests)
        self.now = time.time()
        for target, name, value in (
                (s, "TEMP_DIR", Path(temp.name)), (state, "currency_panel", None),
                (state, "currency_panel_seen_ts", {}), (state, "currency_panel_tab_ts", {}),
                (state, "currency_panel_value_ts", {}), (state, "currency_panel_spent_ts", {}),
                (state, "currency_panel_last_error", ""), (state, "current_level", None),
                (state, "current_level_ts", 0.0), (game_data, "_hud", {})):
            patcher = mock.patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("prestiged_at", 0.0), ("latest_xp", None)):
            patcher = mock.patch.object(run_tracker, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        metrics.reset_for_tests()

    def build(self):
        data = resources.build_resources(self.now)
        return data, {g["id"]: g for g in data["groups"]}, {r["slug"]: r for r in data["account"]}

    def publish(self, dataset, ok=True, error=None):
        currency_panel._publish({"ok": ok, "dataset": dataset, "tabs": list(dataset or {}),
                                 "requested": list(dataset or {}), "error": error},
                                time.monotonic(), lambda m: None)
        self.now = time.time() + 30

    def test_nothing_read_yet(self):
        data, groups, account = self.build()
        self.assertEqual([g["id"] for g in data["groups"]], ["bombs", *currency_panel.READABLE])
        self.assertTrue(all(groups[tab]["rows"] == [] and groups[tab]["age_s"] is None
                            for tab in currency_panel.READABLE))
        self.assertTrue(all(row["value"] is None for row in groups["bombs"]["rows"]))
        self.assertTrue(all(row["value"] is None for row in account.values()))

    def test_rows_have_game_names_order_and_both_icons(self):
        self.publish({"ores_w2": {"quartz": {"ore": 0.0, "bars": 1.24e13}, "lapis": {"ore": 5.0, "bars": None}}})
        _data, groups, _account = self.build()
        self.assertEqual(groups["ores_w2"]["rows"], [
            {"slug": "lapis", "name": "Lapis", "icon": "lapis_ore", "value": 5.0,
             "bar_icon": "lapis_bar", "bars": None},
            {"slug": "quartz", "name": "Quartz", "icon": "quartz_ore", "value": 0.0,
             "bar_icon": "quartz_bar", "bars": 1.24e13}])
        self.assertAlmostEqual(groups["ores_w2"]["age_s"], 30, delta=2)

    def test_row_the_reader_could_not_name_is_shown_last_without_icon(self):
        self.publish({"chests": {"row17": 22605.0, "skill_points": 4.0}})
        rows = self.build()[1]["chests"]["rows"]
        self.assertEqual([row["name"] for row in rows], ["Skill Points", "Not named yet (row17)"])
        self.assertIsNone(rows[1]["icon"])
        self.assertEqual(rows[1]["value"], 22605.0)

    def test_purchase_and_failed_scan_keep_the_shown_value_and_age(self):
        self.publish({"chests": {"skill_points": 4.0}})
        game_data.invalidate()
        self.assertIsNone(game_data.panel_value("chests", "skill_points"))    # decisions: unknown
        chests = self.build()[1]["chests"]
        self.assertEqual(chests["rows"][0]["value"], 4.0)
        self.assertAlmostEqual(chests["age_s"], 30, delta=2)
        self.publish(None, ok=False, error="cart button not found")
        data, groups, _account = self.build()
        self.assertEqual(data["error"], "cart button not found")
        self.assertEqual(groups["chests"]["rows"][0]["value"], 4.0)

    def test_read_before_the_last_prestige_is_marked(self):
        self.publish({"chests": {"skill_points": 4.0}})
        self.assertIsNone(self.build()[1]["chests"]["note"])
        run_tracker.prestiged_at.return_value = self.now
        self.assertEqual(self.build()[1]["chests"]["note"], "read before the last prestige")

    def test_a_total_off_the_mine_shows_with_its_own_age(self):
        game_data.note_totals({("chests", "jungle_veins", "value"): 7.0}, self.now - 3)
        chests = self.build()[1]["chests"]
        self.assertEqual((chests["age_s"], chests["live_age_s"], chests["note"]), (None, 3.0, None))
        self.assertEqual(chests["rows"][0]["value"], 7.0)
        self.assertIsNone(self.build()[1]["stars"]["live_age_s"])
        run_tracker.prestiged_at.return_value = self.now             # a total of the old run, no scan
        chests = self.build()[1]["chests"]
        self.assertEqual((chests["live_age_s"], chests["note"]), (None, "read before the last prestige"))

    def test_newest_reading_wins(self):
        metrics.record("gems", 100, ts=self.now - 500, log=False)
        game_data._hud["gems"] = (250.0, self.now - 20)
        metrics.record("gold", 7e15, ts=self.now - 10, log=False)
        game_data._hud["gold"] = (6e15, self.now - 20)
        metrics.record("bombs.exp", 14519, ts=self.now - 5, log=False)
        metrics.record("bombs.plenty", 1200, ts=self.now - 40, log=False)
        state.current_level, state.current_level_ts = 224, self.now - 600      # too old for decisions
        run_tracker.latest_xp.return_value = (self.now - 3, 224, 1.2e20, 1.36e20)
        _data, groups, account = self.build()
        self.assertEqual((account["gems"]["value"], account["gold"]["value"]), (250.0, 7e15))
        self.assertEqual((account["level"]["value"], account["level"]["age_s"]), (224, 600))
        self.assertEqual((account["xp"]["value"], account["xp"]["need"]), (1.2e20, 1.36e20))
        self.assertEqual(account["xp"]["level"], 224)
        bombs = {row["slug"]: row for row in groups["bombs"]["rows"]}
        self.assertEqual((bombs["exp"]["value"], bombs["plenty"]["value"]), (14519, 1200))
        self.assertAlmostEqual(bombs["plenty"]["age_s"], 40, delta=1)

    def test_the_icon_of_a_target_cost(self):
        self.assertEqual([resources.icon_of(name) for name in ("gems", "gold", "Blood-Onyx", "Jungle veins", "MVPD-1988", "Neon veins", None)],
                         ["gems", "gold", "blood_onyx_bar", "jungle_veins", "mvpd_1988_bar", None, None])

    def test_every_named_resource_has_its_icon(self):
        icons = {"gold", "gems", "xp"} | {"bomb_" + slug for slug, _name in resources.BOMBS}
        for tab, rows in currency_panel.TAB_ROWS.items():
            suffixes = ("_ore", "_bar") if tab.startswith("ores_") else ("",)
            icons |= {slug + suffix for slug, _display in rows for suffix in suffixes}
        from tools.cut_resource_icons import SUIT_FRAMES     # the Bombs & drones card's suits
        icons |= {"suit_" + suit for suit in SUIT_FRAMES}
        self.assertEqual({path.stem for path in ICONS.glob("*.png")}, icons)

    def test_route(self):
        from web.app import app
        reply = app.test_client().get("/api/resources")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(len(reply.get_json()["groups"]), 1 + len(currency_panel.READABLE))


if __name__ == "__main__":
    unittest.main()
