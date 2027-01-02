"""The build targets list (config/build_targets.py), the catalog behind it, the
queue made from it (features/target_queue.py) and /api/targets."""
import copy
import json
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

import config.app_state as state
from config import build_targets as store
from features import floors, game_data, ore_map, target_queue, targets, upgrade_rows, workflows
from game import upgrade_catalog as catalog

ROOT = Path(__file__).resolve().parents[1]


class _Files(unittest.TestCase):
    """A scratch build_targets.json and temp/targets.json."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.file = self.dir / "build_targets.json"
        for patcher in (mock.patch.object(store, "PATH", self.file),
                        mock.patch.object(targets, "_PROGRESS", self.dir / "targets.json"),
                        mock.patch.object(floors, "target_yield", return_value=""),
                        mock.patch.object(game_data, "_EXPORT_PATH", self.dir / "no_export.json"),
                        mock.patch.object(game_data, "prestiged_at", return_value=0.0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.reset()
        self.addCleanup(self.reset)

    @staticmethod
    def reset():
        targets.release()
        for memory in (targets._levels, targets._caps, targets._blocked_until, targets._collected,
                       targets._buy_only_next, targets._vein_farm, targets._vein_short, targets._on_done_retry,
                       target_queue._quiet, target_queue._last_result):
            memory.clear()
        state.target_hold = ""

    def listed(self, *entries):
        store.save(list(entries))

    def names(self):
        return [cfg["name"] for cfg in target_queue.queue() if not targets.target_done(cfg)]

    def run_pass(self, tick, on_mine=True):
        """One pass with a stand-in for the work in game; the log lines."""
        logs, self.hits = [], []
        with mock.patch.object(targets, "tick", side_effect=tick), \
                mock.patch.object(targets, "mine_shows", return_value=on_mine):
            target_queue.run(None, None, None, logs.append, hit=self.hits.append)
        return logs


class CatalogTest(unittest.TestCase):
    def test_every_upgrade_has_its_images_and_known_resources(self):
        self.assertEqual(len(catalog.BY_ID), len(catalog.ALL))
        for up in catalog.ALL:
            with self.subTest(up.id):
                if up.template:
                    self.assertTrue((ROOT / "images" / up.template).exists())
                    self.assertIn(up.page, targets.LAYOUTS)
                if up.resets:
                    self.assertEqual(upgrade_rows.KNOWN_CAPS[up.row], up.cap)
                    self.assertTrue(up.row == upgrade_rows.PICKAXE_ROW
                                    or (upgrade_rows.ICON_DIR / f"{up.row}.png").exists())
                for level in range(1, up.cap + 1):
                    costs = up.costs_at(level)
                    if up.page in targets.LAYOUTS:
                        self.assertLessEqual(len(costs), len(targets.LAYOUTS[up.page]["costs"]))
                    for cost in costs:
                        if catalog.is_bar(cost):
                            self.assertIsNotNone(ore_map.best_floor([cost]), cost)
                        elif cost in ("Wonderland veins", "Enchanted veins", "Candyland veins"):
                            self.assertIsNone(targets.vein_farm_floor(catalog.vein_zone(cost)))   # World 4
                        elif cost != catalog.GEMS:
                            self.assertIsNotNone(targets.vein_farm_floor(catalog.vein_zone(cost)), cost)

    def test_super_star_veins_follow_the_level(self):
        # Owner 2026-12-22: "changes per level"; wiki: odd levels Jungle, even Volcano
        star = catalog.BY_ID["super_star_10x_chance"]
        self.assertEqual([star.costs_at(lv) for lv in (13, 14, 20)],
                         [("Jungle veins",), ("Volcano veins",), ("Volcano veins",)])


class TelescopeTest(_Files):
    """Owner 2027-01-02: Upgrade Telescope to the top, all remaining levels. Each
    level costs another zone's veins, mined only once that zone is researched."""

    def at(self, level, zones):
        values = {"stars_regular_upgrades_array[0]": level, "vein_researched_array": zones}
        patcher = mock.patch.object(game_data, "export_value", side_effect=lambda key, **k: values.get(key))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.listed({"upgrade": "upgrade_telescope"}, {"upgrade": "omega_crit"})
        return target_queue.find("upgrade_telescope")

    def test_level_17_farms_the_warfront_veins(self):
        cfg = self.at(16, 15)
        self.assertEqual((cfg["costs"], cfg["final_level"]), (["Warfront veins"], 23))
        self.assertEqual(target_queue.missing_need(cfg), "")
        self.assertEqual(targets.pick_resource(cfg, [False]), ("veins", "Warfront", 96))

    def test_level_18_lets_go_until_the_neon_veins_are_researched(self):
        cfg = self.at(17, 15)
        self.assertEqual(cfg["costs"], ["Neon veins"])
        targets._set_armed_saved("upgrade_telescope")            # armed when it bought level 17
        cfgs = target_queue.queue()
        self.assertIn("needs Unlock Neon Zone Veins first", target_queue.stale_hold(cfgs))
        ticked = []
        self.run_pass(lambda *a, **k: ticked.append(a[4]["name"]) or "farming")
        self.assertEqual(ticked, ["omega_crit"])                 # the next target goes on
        self.assertEqual(targets.armed_name(), "")

    def test_a_reached_goal_needs_nothing_for_the_level_after_it(self):
        self.at(17, 15)
        self.listed({"upgrade": "upgrade_telescope", "level": 17})
        cfg = target_queue.find("upgrade_telescope")
        self.assertTrue(targets.target_done(cfg))
        self.assertEqual(target_queue.missing_need(cfg), "")     # it must still end as done

    def test_level_18_goes_on_once_they_are(self):
        cfg = self.at(17, 16)
        self.assertEqual(target_queue.missing_need(cfg), "")
        self.assertEqual(targets.pick_resource(cfg, [False]), ("veins", "Neon", 102))


class GildW3AndCapperTest(_Files):
    """Owner 2027-01-02: World 3 statue gilding, all 9 levels, and the star upgrade
    that Telescope level 17 unlocked."""

    def at(self, upgrade, zones, **values):
        known = {"vein_researched_array": zones, **values}
        patcher = mock.patch.object(game_data, "export_value", side_effect=lambda key, **k: known.get(key))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.listed({"upgrade": upgrade})
        return target_queue.find(upgrade)

    def test_gilding_waits_for_all_nine_statues(self):
        cfg = self.at("gild_w3_statues", 15, **{"statue_*_set2>=1": 8})
        self.assertEqual(target_queue.missing_need(cfg), "Build World 3 Statues level 9")

    def test_first_gild_farms_its_bars_then_the_warfront_veins(self):
        cfg = self.at("gild_w3_statues", 15, **{"statue_*_set2>=1": 9, "statue_*_set2>=2": 0})
        self.assertEqual((cfg["final_level"], target_queue.missing_need(cfg)), (9, ""))
        self.assertEqual(targets.pick_resource(cfg, [False] * 6), ("bar", "Rationium"))
        self.assertEqual(targets.pick_resource(cfg, [False, True, True, True, True, False]),
                         ("veins", "Warfront", 96))

    def test_fourth_gild_needs_the_neon_veins(self):
        cfg = self.at("gild_w3_statues", 15, **{"statue_*_set2>=1": 9, "statue_*_set2>=2": 3})
        self.assertEqual(cfg["costs"][0], "Neon veins")
        self.assertEqual(target_queue.missing_need(cfg), "Unlock Neon Zone Veins")

    def test_capper_upper_needs_telescope_17(self):
        cfg = self.at("capper_upper", 15, **{"stars_regular_upgrades_array[0]": 16})
        self.assertEqual(target_queue.missing_need(cfg), "Upgrade Telescope level 17")
        targets.set_level("upgrade_telescope", 17)
        self.assertEqual(target_queue.missing_need(cfg), "")
        self.assertEqual((cfg["costs"], cfg["final_level"]), (["Jurassic veins"], 5))

    def test_last_capper_level_needs_the_neon_veins(self):
        cfg = self.at("capper_upper", 15, **{"stars_regular_upgrades_array[0]": 17,
                                             "stars_regular_upgrades_array[8]": 4})
        self.assertEqual(target_queue.missing_need(cfg), "Unlock Neon Zone Veins")


class StoreTest(_Files):
    def test_defaults_are_valid_and_used_until_a_file_exists(self):
        self.assertFalse(self.file.exists())
        self.assertEqual(store.load(), store.DEFAULT_TARGETS)
        self.assertEqual(store.error(), "")

    def test_a_hand_edit_is_picked_up(self):
        self.listed({"upgrade": "omega_crit", "level": 5})
        data = json.loads(self.file.read_text())
        data["targets"][0]["level"] = 11
        self.file.write_text(json.dumps(data))
        self.assertEqual(target_queue.queue()[0]["final_level"], 11)

    def test_the_first_pass_writes_the_list_one_target_per_line(self):
        self.run_pass(lambda *a, **k: "waiting for bomb charges (1/1700)")
        text = self.file.read_text()
        self.assertEqual(json.loads(text)["targets"], store.DEFAULT_TARGETS)
        self.assertIn('\n    {"upgrade": "gild_statues", "level": 9},\n', text)

    def test_a_broken_edit_keeps_the_last_good_list_and_is_not_overwritten(self):
        self.listed({"upgrade": "omega_crit", "level": 5})
        self.assertEqual(store.load()[0]["level"], 5)
        self.file.write_text('{"targets": [{"upgrade": "omega_crit", "levle": 7}]}')
        self.assertEqual(store.load()[0]["level"], 5)
        self.assertIn("levle: unknown field", store.error())
        with self.assertRaises(ValueError):
            store.update("omega_crit", {"level": 6})
        self.assertIn("levle", self.file.read_text())

    def test_a_list_never_read_is_an_error_not_an_empty_list(self):
        self.file.write_text("{")
        with self.assertRaises(ValueError):
            store.load()
        self.assertIsNone(targets.bars_still_needed())           # the sale keeps every ore
        targets._set_armed_saved("omega_crit")
        self.assertTrue(targets._still_wanted("omega_crit"))     # and the prestige hold stays

    def test_validation_names_the_target_and_field(self):
        for entry, message in (
                ({"upgrade": "nope"}, "unknown upgrade 'nope'"),
                ({"upgrade": "omega_crit", "level": "7"}, "omega_crit.level: expected a whole number"),
                ({"upgrade": "omega_crit", "level": True}, "omega_crit.level"),
                ({"upgrade": "gild_statues", "level": 10}, "gild_statues.level: expected 1 to 9"),
                ({"upgrade": "gild_statues", "every_prestige": False}, "gild_statues is permanent"),
                ({"upgrade": "omega_crit", "mode": "buy"}, "omega_crit.mode: expected one of collect_and_buy"),
                ({"upgrade": "omega_crit", "ore": "Tin"}, "only mine_ore_challenge"),
                ({"upgrade": "mine_ore_challenge"}, "ore: required"),
                ({"upgrade": "mine_ore_challenge", "ore": "Tin", "mode": "buy_only"}, "a challenge has no `mode`"),
                ({"upgrade": "omega_crit", "when_done": {"tapping": {"TAP_HOLD_MS": 5}}}, "not a live setting")):
            with self.subTest(entry), self.assertRaisesRegex(ValueError, message.replace("(", r"\(")):
                store.validate([entry])
        with self.assertRaisesRegex(ValueError, "listed twice"):
            store.validate([{"upgrade": "omega_crit"}, {"upgrade": "omega_crit", "level": 3}])
        # a Workshop cap grows with the statues, so it is no limit
        store.validate([{"upgrade": "workshop_w3_bomb_damage", "level": 32}])

    def test_a_when_done_with_the_old_star_settings_loads_as_star_priority(self):
        targets = store.validate([
            {"upgrade": "omega_crit", "when_done": {"stars": {"STAR_PREFER_ZONE": "roman_or_w2w1"}}},
            {"upgrade": "bar_output", "when_done": {"stars": {"STAR_SIGN": "orion"}}},
            {"upgrade": "fuel_save_chance", "when_done": {"floors": {"STAR_PREFER_ZONE": "auto"}}},
            {"upgrade": "gild_statues",
             "when_done": {"stars": {"STAR_PREFER_ZONE": "deepest", "STAR_PRIORITY": ["cheapest"]}}},
            {"upgrade": "rainbow_vein_chance", "when_done": {"stars": {"STAR_SIGN": "any", "STAR_CHASE_MAXED": True}}}])
        self.assertEqual(targets[0]["when_done"],
                         {"stars": {"STAR_PRIORITY": ["neon", "warfront", "industrial", "roman",
                                                       "jungle", "valley", "beach", "deepsea", "w1"]}})
        self.assertEqual(targets[1]["when_done"], {"stars": {"STAR_PRIORITY": ["orion", "target_veins"]}})
        self.assertEqual(targets[2]["when_done"], {"stars": {"STAR_PRIORITY": ["target_veins"]}})
        self.assertEqual(targets[3]["when_done"], {"stars": {"STAR_PRIORITY": ["cheapest"]}})
        self.assertEqual(targets[4]["when_done"],
                         {"stars": {"STAR_CHASE_MAXED": True, "STAR_PRIORITY": ["target_veins"]}})
        # written through save and read back converted: the list stays usable
        self.listed({"upgrade": "omega_crit", "when_done": {"stars": {"STAR_PREFER_ZONE": "deepest"}}})
        self.assertEqual(store.load()[0]["when_done"], {"stars": {"STAR_PRIORITY": ["deepest"]}})
        self.assertEqual(store.error(), "")

    def test_changes(self):
        self.listed({"upgrade": "omega_crit"}, {"upgrade": "bar_output"})
        store.add({"upgrade": "gild_statues"}, 0)
        store.update("bar_output", {"level": 4, "note": "x"})
        store.update("bar_output", {"note": None})
        store.reorder(["bar_output", "gild_statues", "omega_crit"])
        store.remove("omega_crit")
        self.assertEqual(store.load(), [{"upgrade": "bar_output", "level": 4}, {"upgrade": "gild_statues"}])
        with self.assertRaises(ValueError):
            store.reorder(["bar_output"])
        with self.assertRaises(KeyError):
            store.update("omega_crit", {"level": 1})

    def test_tests_never_touch_the_live_list(self):
        with mock.patch.object(store, "PATH", None):
            self.assertIsNone(store.path())
            with self.assertRaises(RuntimeError):
                store.save([])


class PerPrestigeTest(_Files):
    """Run upgrades are lost on prestige: they come back every run, for this
    run only at another level, or only once."""

    def test_a_prestige_starts_run_upgrades_again_and_keeps_permanent_ones(self):
        self.listed({"upgrade": "omega_crit", "level": 5, "level_this_prestige": 9},
                    {"upgrade": "bar_output", "level": 4, "every_prestige": False},
                    {"upgrade": "gild_statues", "level": 1})
        targets._note_level("omega_crit", 9)
        targets._note_level("bar_output", 4)
        targets._add_bought("gild_statues")
        self.assertEqual(self.names(), [])
        targets.reset_after_prestige()
        targets.reset_after_prestige()          # the tracker and the workflow step both call it
        self.assertEqual(store.load(), [{"upgrade": "omega_crit", "level": 5},
                                        {"upgrade": "bar_output", "level": 4, "every_prestige": False,
                                         "enabled": False},
                                        {"upgrade": "gild_statues", "level": 1}])
        self.assertEqual(self.names(), ["omega_crit"])
        self.assertEqual(target_queue.queue()[0]["final_level"], 5)
        rows = {row["upgrade"]: row for row in target_queue.describe()}
        self.assertEqual((rows["omega_crit"]["last_run_level"], rows["bar_output"]["status"]), (9, "off"))

    def test_a_prestige_during_a_broken_edit_is_taken_in_after_the_repair(self):
        entries = [{"upgrade": "omega_crit", "level": 5, "level_this_prestige": 9},
                   {"upgrade": "bar_output", "level": 4, "every_prestige": False}]
        after = [{"upgrade": "omega_crit", "level": 5}, {"upgrade": "bar_output", "level": 4, "every_prestige": False,
                                                          "enabled": False}]
        self.listed(*entries)
        store.load()
        good = self.file.read_text()
        self.file.write_text("{ broken")
        store.load()
        targets.reset_after_prestige()
        self.assertEqual(store.load(), after)                    # the list in use
        self.assertEqual(self.file.read_text(), "{ broken")
        self.file.write_text(good)
        self.assertEqual(target_queue.idle(), "")
        self.run_pass(lambda *a, **k: "waiting for bomb charges (1/1700)")
        self.assertEqual(json.loads(self.file.read_text())["targets"], after)
        self.assertIsNone(targets.saved(target_queue.RUN_ENDED_KEY))

    def test_this_run_only_level(self):
        self.listed({"upgrade": "omega_crit", "level": 5})
        targets._note_level("omega_crit", 5)
        self.assertEqual(self.names(), [])
        store.update("omega_crit", {"level_this_prestige": 8})
        self.assertEqual(self.names(), ["omega_crit"])


class QueueTest(_Files):
    def test_modes(self):
        self.listed({"upgrade": "platinize_statues"}, {"upgrade": "omega_crit", "mode": "collect_only"},
                    {"upgrade": "gild_statues", "mode": "buy_only"})
        by_name = {cfg["name"]: cfg for cfg in target_queue.queue()}
        self.assertEqual([(c["farm"], c["buy"]) for c in by_name.values()], [(True, True), (True, False), (False, True)])

    def test_taking_turns_every_five_levels(self):
        # Owner 2026-12-20: the three Workshop World 3 rows "in batches of 5"
        shop = ["workshop_w3_bomb_damage", "workshop_w3_morph_chance", "workshop_w3_pickaxe_damage"]
        self.listed({"upgrade": "omega_crit"}, *({"upgrade": u, "level": 12, "take_turns": 5} for u in shop),
                    {"upgrade": "platinize_statues"})
        self.assertEqual(self.names(), ["omega_crit", *shop, "platinize_statues"])
        self.assertEqual(target_queue.find(shop[0])["level"], 5)
        targets.set_level(shop[0], 5)
        self.assertEqual(self.names(), ["omega_crit", shop[1], shop[2], shop[0], "platinize_statues"])
        self.assertEqual(target_queue.find(shop[0])["level"], 10)
        targets.set_level(shop[1], 5)
        targets.set_level(shop[2], 5)
        targets.set_level(shop[0], 10)
        self.assertEqual(self.names()[1:4], [shop[1], shop[2], shop[0]])
        self.assertEqual(target_queue.find(shop[0])["level"], 12)       # the last, shorter turn

    def test_costs_follow_the_level(self):
        self.listed({"upgrade": "platinize_statues"})
        targets.set_level("platinize_statues", 7)
        self.assertEqual(target_queue.queue()[0]["costs"][0], "Beach veins")
        self.assertIn("Tin", target_queue.bars_needed())                # statue 9 is still to come
        self.assertNotIn("Lapis", target_queue.bars_needed())           # statue 7 is done

    def test_a_target_waits_behind_the_first_unfinished_one(self):
        self.listed({"upgrade": "bar_output", "level": 1}, {"upgrade": "omega_crit"},
                    {"upgrade": "unlock_beach_veins", "mode": "buy_only"})
        ran = []
        logs = self.run_pass(lambda *a, **k: ran.append(a[4]["name"]) or "waiting for bomb charges (1/1700)")
        self.assertEqual(ran, ["bar_output", "unlock_beach_veins"])     # buy only waits for nobody
        self.assertIn("[WF] target_upgrade: omega_crit queued behind bar_output", logs)
        logs = self.run_pass(lambda *a, **k: "waiting for bomb charges (1/1700)")
        self.assertFalse([m for m in logs if "queued" in m])            # an unchanged line is quiet
        for ends_wait in (lambda: targets._blocked_until.update(bar_output=9e12),
                          lambda: (targets._blocked_until.clear(), targets._collected.add("bar_output")),
                          lambda: (targets._collected.clear(), targets._note_level("bar_output", 1))):
            ends_wait()
            cfgs = target_queue.queue()
            self.assertEqual(target_queue.waits_for(target_queue.find("omega_crit"), cfgs, ""), "")

    def test_the_run_that_buys_a_level_arms_the_next_target(self):
        # 2027-01-01 21:23: a level bought freed the floor until the next timer,
        # and the Deep Delve took the miner from floor 102 to 42 for a minute
        self.listed({"upgrade": "workshop_w3_plenty_bomb_multi", "level": 35, "take_turns": 1},
                    {"upgrade": "upgrade_pickaxe"})
        name, looks = "workshop_w3_plenty_bomb_multi", []

        def tick(_screen, _tap, _sleep, _log, cfg, cancelled=None):
            looks.append((cfg["name"], cfg["level"]))
            if len(looks) == 1:
                targets.set_level(name, 1)
                targets.release()
                return f"done ({name})"
            targets._set_armed_saved(cfg["name"])
            return "floor 102 requested"

        self.run_pass(tick)
        self.assertEqual(looks, [(name, 1), (name, 2)])
        self.assertEqual(targets.armed_name(), name)

    def test_a_reorder_with_a_menu_open_keeps_the_floor(self):
        # 2027-01-01 21:42: the armed target let go, the next one could not arm
        # off the mine, and the Deep Delve took the floor
        plenty, pickaxe = "workshop_w3_plenty_bomb_multi", "upgrade_pickaxe"
        self.listed({"upgrade": pickaxe}, {"upgrade": plenty, "level": 35})

        def tick(_screen, _tap, _sleep, _log, cfg, cancelled=None):
            targets._set_armed_saved(cfg["name"])
            return "farming"

        self.run_pass(tick)
        self.assertEqual(targets.armed_name(), pickaxe)
        self.listed({"upgrade": plenty, "level": 35}, {"upgrade": pickaxe})
        for _ in range(2):
            self.run_pass(tick, on_mine=False)
            self.assertEqual(targets.armed_name(), pickaxe)
        self.run_pass(tick)
        self.assertEqual(targets.armed_name(), plenty)
        # one that is switched off lets go at once, mine or not
        self.listed({"upgrade": pickaxe})
        self.run_pass(lambda *a, **k: "skip (mine HUD not visible)", on_mine=False)
        self.assertEqual(targets.armed_name(), "")

    def test_mine_shows_waits_for_a_closing_page(self):
        import numpy as np
        menu, mine = np.zeros((4, 4, 3), np.uint8), np.full((4, 4, 3), 255, np.uint8)
        with mock.patch.object(floors, "on_mine", side_effect=lambda gray: bool(gray.max())), \
                mock.patch.object(targets, "MINE_WAIT_S", 0.05):
            frames = iter([menu, mine])
            self.assertTrue(targets.mine_shows(lambda: next(frames, mine), lambda _s: None))
            self.assertFalse(targets.mine_shows(lambda: menu, lambda _s: None))
            self.assertFalse(targets.mine_shows(lambda: None, lambda _s: None))

    def test_purchases_in_one_run_are_bounded(self):
        self.listed({"upgrade": "workshop_w3_plenty_bomb_multi", "level": 35, "take_turns": 1})

        def tick(_screen, _tap, _sleep, _log, cfg, cancelled=None):
            targets.set_level(cfg["name"], cfg["level"])
            return f"done ({cfg['name']})"

        self.run_pass(tick)
        self.assertEqual(targets.level_of("workshop_w3_plenty_bomb_multi"), 1 + target_queue.PASSES_AFTER_BUY)

    def test_the_armed_target_goes_first(self):
        self.listed({"upgrade": "bar_output"}, {"upgrade": "omega_crit"})
        cfgs = target_queue.queue()
        self.assertIn("queued behind omega_crit (armed)", target_queue.waits_for(cfgs[0], cfgs, "omega_crit"))
        self.assertEqual(target_queue.waits_for(cfgs[1], cfgs, "omega_crit"), "")
        targets._collected.add("bar_output")            # only looks to buy: not held up
        self.assertEqual(target_queue.waits_for(cfgs[0], cfgs, "omega_crit"), "")

    def test_platinize_needs_every_gild(self):
        # both show on the Statues tab under the same template
        self.listed({"upgrade": "platinize_statues", "mode": "buy_only"}, {"upgrade": "omega_crit"})
        cfgs = target_queue.queue()
        self.assertIn("Platinize Statues needs Gild Statues level 9 first", target_queue.waits_for(cfgs[0], cfgs, ""))
        self.assertEqual(target_queue.waits_for(cfgs[1], cfgs, ""), "")
        targets.set_level("gild_statues", 9)
        self.assertEqual(target_queue.waits_for(cfgs[0], cfgs, ""), "")

    def test_a_vein_rate_waits_for_its_zone_and_for_the_rate_before_it(self):
        # The page shows neither row before both are bought.
        self.listed({"upgrade": "industrial_vein_spawn_rate"}, {"upgrade": "omega_crit"})
        targets.set_level("unlock_industrial_veins", 0)
        cfgs = target_queue.queue()
        self.assertIn("needs Unlock Industrial Zone Veins first", target_queue.waits_for(cfgs[0], cfgs, ""))
        targets.set_level("unlock_industrial_veins", 1)      # bought while the Roman rate waits for gems
        self.assertIn("needs Roman Vein Spawn Rate 2x first", target_queue.waits_for(cfgs[0], cfgs, ""))
        self.assertEqual(target_queue.waits_for(cfgs[1], cfgs, ""), "")
        targets.set_level("roman_vein_spawn_rate", 1)
        self.assertEqual(target_queue.waits_for(cfgs[0], cfgs, ""), "")

    def arm(self, name):
        def tick(screen, tap, sleep, log, cfg, cancelled=None):
            if cfg["name"] != name:
                return "waiting for bomb charges (1/1700)"
            targets._arm(name, log)
            state.target_hold = name
            return "armed; climbing"
        targets._blocked_until.update({cfg["name"]: 9e12 for cfg in target_queue.queue() if cfg["name"] != name})
        self.run_pass(tick)
        targets._blocked_until.clear()
        self.assertEqual(targets.armed_name(), name)

    def test_putting_a_target_in_front_takes_over_from_the_armed_one(self):
        self.listed({"upgrade": "omega_crit"}, {"upgrade": "bar_output"})
        self.arm("omega_crit")
        self.assertEqual(self.hits, ["armed Omega Crit"])
        self.assertEqual(target_queue.stale_hold(target_queue.queue()), "")
        store.reorder(["bar_output", "omega_crit"])
        self.assertIn("bar_output goes first", target_queue.stale_hold(target_queue.queue()))
        self.assertEqual(target_queue.idle(), "")               # so the pass runs
        self.run_pass(lambda *a, **k: "waiting for bomb charges (1/1700)")
        self.assertEqual(targets.armed_name(), "")

    def test_an_earlier_target_whose_wait_ends_does_not_take_over(self):
        self.listed({"upgrade": "bar_output"}, {"upgrade": "omega_crit"})
        self.arm("omega_crit")                                   # armed while bar_output waited
        self.assertEqual(target_queue.stale_hold(target_queue.queue()), "")

    def test_an_edit_behind_or_ahead_by_another_target_keeps_the_hold(self):
        self.listed({"upgrade": "bar_output"}, {"upgrade": "omega_crit"}, {"upgrade": "gild_statues", "level": 5})
        self.arm("omega_crit")                                   # bar_output's wait ended since
        store.update("gild_statues", {"level": 6})
        self.assertEqual(target_queue.stale_hold(target_queue.queue()), "")
        store.update("bar_output", {"level": 3})                 # the owner asks for that one
        self.assertIn("bar_output goes first", target_queue.stale_hold(target_queue.queue()))

    def test_a_target_waiting_for_another_does_not_hold_up_its_purchase(self):
        self.listed({"upgrade": "platinize_statues"}, {"upgrade": "gild_statues", "level": 9})
        gild = target_queue.find("gild_statues")
        self.assertEqual(targets.purchase_held(gild), "")
        targets.set_level("gild_statues", 9)
        self.assertEqual(target_queue.missing_need(target_queue.find("platinize_statues")), "")

    def test_a_disabled_step_restores_no_hold(self):
        from config import config_workflows as cw
        self.listed({"upgrade": "omega_crit"})
        self.assertTrue(targets._still_wanted("omega_crit"))
        with mock.patch.object(cw, "WORKFLOWS", {"x": {"steps": [{"type": "build_targets", "_disabled": True}]}}):
            self.assertFalse(targets._still_wanted("omega_crit"))

    def test_only_a_target_with_a_bomb_bank_waits_for_the_charges(self):
        self.listed({"upgrade": "omega_crit"}, {"upgrade": "world_3_monument"})
        with mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(targets, "_gray", side_effect=lambda img: img), \
                mock.patch.object(targets, "_read_charges"):
            why = [targets._arm_gate(lambda: "img", lambda s: None, lambda m: None, dict(cfg, arm_floor=None))
                   for cfg in target_queue.queue()]
        self.assertIn("not read yet", why[0])
        self.assertEqual(why[1], "")

    def test_collect_only_lets_go_when_only_gold_is_short(self):
        self.listed({"upgrade": "omega_crit", "mode": "collect_only"})
        targets._set_armed_saved("omega_crit")
        info = {"level": 3, "cap": None, "bar": "Crabrock", "bar_have": 9.0, "bar_need": 5.0, "gold_have": 1.0,
                "gold_need": 5.0, "bar_met": True, "gold_met": False, "unmet": [], "new_level": None}
        with mock.patch.object(targets, "_arm_gate", side_effect=lambda *a: setattr(targets, "_armed", True) or ""), \
                mock.patch.object(targets, "upgrades_library_has", return_value=True), \
                mock.patch.object(targets, "_last_check", 0.0), \
                mock.patch.object(targets, "_upgrades_data_check", return_value=("gold short", info)):
            result = targets.upgrades_tick(None, None, None, lambda m: None, target_queue.queue()[0])
        self.assertIn("collected", result)
        self.assertFalse(targets.holding_prestige())

    def test_an_unreadable_list_keeps_the_armed_bars_protected(self):
        targets._set_armed_saved("omega_crit")
        self.file.write_text("{")
        self.assertEqual(targets.target_page("omega_crit"), targets.UPGRADES_PAGE)
        self.assertIsInstance(targets._pays_world3_bar("omega_crit"), bool)

    def test_the_saved_hold_follows_the_step_switch(self):
        self.listed({"upgrade": "omega_crit"})
        targets._set_armed_saved("omega_crit")
        step = {"type": "build_targets"}
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS", {"target_upgrade": {"steps": [step]}}), \
                mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": True}}):
            self.assertEqual(workflows._saved_target_enabled(), "omega_crit")
            step["_disabled"] = True
            self.assertEqual(workflows._saved_target_enabled(), "")

    def test_the_saved_hold_follows_the_workflow_switch(self):
        """Live 2026-12-25 23:04: `target_upgrade` was switched off, yet the
        saved target still held, and Auto-Prestige refused every run with
        `prestige_check: held - targeted upgrade workshop_w3_morph_chance`.
        The step was enabled; only the workflow was off."""
        self.listed({"upgrade": "omega_crit"})
        targets._set_armed_saved("omega_crit")
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS",
                               {"target_upgrade": {"steps": [{"type": "build_targets"}]}}):
            with mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": True}}):
                self.assertEqual(workflows._saved_target_enabled(), "omega_crit")
                self.assertTrue(targets._still_wanted("omega_crit"))
            with mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": False}}):
                self.assertEqual(workflows._saved_target_enabled(), "")
                self.assertFalse(targets._still_wanted("omega_crit"))

    def test_a_switched_off_workflow_restores_no_hold_after_a_restart(self):
        """The in-memory hold is what prestige_check reads first, so the
        restore - not only `_saved_target_enabled` - has to apply the toggle."""
        self.listed({"upgrade": "omega_crit"})
        targets._set_armed_saved("omega_crit")
        targets._set_saved("_farm_floor", 78)
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS",
                               {"target_upgrade": {"steps": [{"type": "build_targets"}]}}), \
                mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": False}}):
            self.assertTrue(targets.restore_after_restart())
        self.assertEqual(getattr(state, "target_hold", ""), "")
        self.assertEqual(targets._armed_saved(), None)       # disarmed, so no hold comes back

    def test_the_live_hold_follows_the_workflow_switch(self):
        """Live 2026-12-26: the owner switched `target_upgrade` off at 08:33:55
        mid-run and prestige_check logged `held - targeted upgrade
        triple_contract_chance` twelve more times, until a restart wiped the
        in-process state at 08:42:25. The restore path and
        `_saved_target_enabled` both applied the toggle; the hold this process
        had already set did not. Nothing clears `state.target_hold` but
        targets.release / yield_floor, and a workflow that no longer runs
        calls neither, so switching off only freed prestige across a restart.
        """
        state.target_hold = "triple_contract_chance"
        self.addCleanup(setattr, state, "target_hold", "")
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS",
                               {"target_upgrade": {"steps": [{"type": "build_targets"}]}}):
            with mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": True}}):
                self.assertEqual(workflows._live_target_hold(), "triple_contract_chance")
            with mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": False}}):
                self.assertEqual(workflows._live_target_hold(), "")
            # Absent from the registry stays unknown, not off (as above).
            with mock.patch.object(state, "workflows", {}):
                self.assertEqual(workflows._live_target_hold(), "triple_contract_chance")

    def test_only_a_workflow_the_registry_calls_off_loses_the_hold(self):
        """Absent from the runtime registry is unknown, not off: the engine
        may not have started, or a caller may never have registered it.
        Unknown keeps the hold, as an unreadable target list does. Pinning
        this matters - reading absent as off broke six unrelated tests that
        exercise holds without building a registry."""
        self.listed({"upgrade": "omega_crit"})
        targets._set_armed_saved("omega_crit")
        for registry, kept in (({}, True),                            # engine not started
                               ({"other": {"enabled": False}}, True),  # slug absent
                               ({"target_upgrade": {}}, True),         # no enabled key
                               ({"target_upgrade": {"enabled": True}}, True),
                               ({"target_upgrade": {"enabled": False}}, False)):
            with self.subTest(registry=registry):
                with mock.patch.object(workflows.cfg_wf, "WORKFLOWS",
                                       {"target_upgrade": {"steps": [{"type": "build_targets"}]}}), \
                        mock.patch.object(state, "workflows", registry):
                    self.assertEqual(target_queue.workflows_running_it(),
                                     ["target_upgrade"] if kept else [])
                    self.assertIs(targets._still_wanted("omega_crit"), kept)

    def test_buy_only_finishes_when_the_maxed_row_is_hidden(self):
        cap = catalog.BY_ID["omega_crit"].cap
        for level, wanted, done in ((cap - 1, cap, True), (cap - 2, cap, False), (3, 4, False)):
            with self.subTest(level=level, wanted=wanted):
                self.reset()
                targets._set_saved(targets.UPGRADE_LEVELS_KEY, None)
                self.listed({"upgrade": "omega_crit", "level": wanted, "mode": "buy_only"})
                targets._note_level("omega_crit", level)
                targets._note_cap("omega_crit", cap)
                with mock.patch.object(floors, "on_mine", return_value=True), \
                        mock.patch.object(targets, "_gray", side_effect=lambda img: img), \
                        mock.patch.object(targets, "_upgrades_data_check", return_value=None), \
                        mock.patch.object(targets, "check_upgrades_page",
                                          return_value=("row not found on the page", None, False)):
                    result = targets.buy_only_tick(lambda: "img", None, None, lambda m: None, target_queue.queue()[0])
                self.assertEqual(result.startswith("done"), done, result)

    def test_a_target_marked_done_by_hand_frees_the_prestige_and_the_next_one_farms(self):
        self.listed({"upgrade": "omega_crit", "level": 5}, {"upgrade": "bar_output"})
        self.arm("omega_crit")
        self.assertTrue(targets.holding_prestige())
        targets.set_level("omega_crit", 5)          # what PUT progress {"done": true} does
        logs = []
        self.assertEqual(targets.tick(None, None, None, logs.append, target_queue.find("omega_crit")),
                         "done (omega_crit)")       # no screenshot, no page: nothing left to do
        self.assertFalse(targets.holding_prestige())
        self.assertEqual(self.names(), ["bar_output"])

    def test_switching_the_armed_target_off_frees_the_prestige(self):
        for change in ({"enabled": False}, {"mode": "buy_only"}):
            with self.subTest(change):
                self.reset()
                self.listed({"upgrade": "omega_crit"})
                self.arm("omega_crit")
                self.assertTrue(targets.holding_prestige())
                store.update("omega_crit", change)
                self.assertEqual(target_queue.idle(), "")
                self.run_pass(lambda *a, **k: "buy only (next look in 5 s)")
                self.assertFalse(targets.holding_prestige())
                self.assertIsNone(targets._armed_saved())

    def test_the_workflow_step_passes_its_cancellation_check(self):
        with mock.patch.object(target_queue, "run") as run, mock.patch.object(workflows, "_game_io", return_value=(1, 2, 3)):
            self.assertTrue(workflows._step_build_targets({}, {}))
        self.assertIs(run.call_args.kwargs["cancelled"], workflows._cancelled)

    def step_queues(self, before, after):
        """The queue_run calls of a pass that changes the wanted floor."""
        with mock.patch.object(state, "target_floor", before, create=True), \
                mock.patch.object(target_queue, "run", side_effect=lambda *a, **k: setattr(state, "target_floor", after)), \
                mock.patch.object(workflows, "_game_io", return_value=(1, 2, 3)), \
                mock.patch.object(workflows, "queue_run") as queue:
            workflows._step_build_targets({}, {})
        return queue.call_args_list

    def test_a_changed_floor_is_moved_to_at_once(self):
        """Live 2026-12-27 17:19:38: "wants floor 91", and nothing moved until
        the owner ran floor_manager by hand 13 s later."""
        for before, after in ((None, 91), (85, 91), (91, None)):
            with self.subTest(before=before, after=after):
                call, = self.step_queues(before, after)
                self.assertEqual(call.args, ("floor_manager",))
                self.assertEqual(call.kwargs["priority"], "urgent")
                self.assertEqual(call.kwargs["origin"], "watcher")     # respects the Auto switch

    def test_an_unchanged_floor_queues_nothing(self):
        self.assertEqual(self.step_queues(91, 91), [])
        self.assertEqual(self.step_queues(None, None), [])

    def test_a_requested_pass_respects_the_workflow_switch(self):
        wfs = {"target_upgrade": {"steps": [{"type": "build_targets"}]}}
        for enabled, slugs in ((True, ["target_upgrade"]), (False, [])):
            with self.subTest(enabled=enabled), mock.patch.object(workflows.cfg_wf, "WORKFLOWS", wfs), \
                    mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": enabled}}), \
                    mock.patch.object(workflows, "queue_run") as queue:
                target_queue.request_pass("a test")
                self.assertEqual([c.args[0] for c in queue.call_args_list], slugs)

    def test_an_empty_list_is_idle(self):
        self.listed()
        self.assertEqual(target_queue.idle(), "no targets")

    def test_collect_only_does_not_hold_up_a_purchase_for_its_gems(self):
        self.listed({"upgrade": "world_3_monument", "mode": "collect_only"}, {"upgrade": "platinize_statues"})
        targets.set_level("platinize_statues", 8)
        targets._note_needs("world_3_monument", [750e3, 750e3, 750e3, 7500.0])
        targets._note_needs("platinize_statues", [850e3, 1e16, 3.4e12, 3.3e12, 3e12, 4500.0])
        have = {"Valley veins": 7e6, "gems": 5000.0, "Tin": 2e16, "Frostbite": 4e12, "Icebloom": 4e12, "Pinguinus": 4e12}
        with mock.patch.object(game_data, "balance", side_effect=lambda r, **k: have.get(r)):
            self.assertEqual(targets.purchase_held(target_queue.find("platinize_statues")), "")
            store.update("world_3_monument", {"mode": "collect_and_buy"})
            self.assertIn("held for World 3 Monument (gems", targets.purchase_held(target_queue.find("platinize_statues")))
            store.update("world_3_monument", {"mode": "collect_only"})
            have["Valley veins"] = 1e6                          # but its veins are kept for it
            self.assertIn("Valley veins", targets.purchase_held(target_queue.find("platinize_statues")))


class CollectOnlyTickTest(_Files):
    """Collecting without buying: the row's costs are farmed, Buy is not
    tapped, and the next target goes on."""

    def test_construct_row(self):
        import cv2
        mine = cv2.imread(str(ROOT / "tests/data/targets/mine_bombs_1029.png"))
        self.listed({"upgrade": "unlock_beach_veins", "mode": "collect_only"}, {"upgrade": "omega_crit"})
        cfg = target_queue.queue()[0]
        row = {"cy": 469, "met": [True, True, True], "lit": True, "buy": (770, 550)}
        taps = []
        with mock.patch.object(targets, "_open_page", return_value=mine), \
                mock.patch.object(targets, "read_row", return_value=row), \
                mock.patch.object(targets, "read_needs", return_value=[1.0, 2.0, 3.0]), \
                mock.patch.object(game_data, "refresh", return_value=[]), \
                mock.patch.object(targets, "_save_crop"), mock.patch.object(targets, "_close_page"), \
                mock.patch.object(targets, "_read_charges",
                                  side_effect=lambda _i: targets._charges.update(plenty=1029, transmuter=1029)):
            result = targets.tick(lambda: mine, lambda *a: taps.append(a), lambda s: None, lambda m: None, cfg)
        self.assertEqual(result, "collected (buying is off)")
        self.assertEqual(taps, [])
        self.assertFalse(targets.holding_prestige())
        self.assertEqual(target_queue.waits_for(target_queue.find("omega_crit"), target_queue.queue(), ""), "")

    def test_upgrades_row(self):
        import cv2
        mine = cv2.imread(str(ROOT / "tests/data/targets/mine_bombs_1029.png"))
        self.listed({"upgrade": "omega_crit", "mode": "collect_only"})
        info = {"level": 3, "cap": 13, "bar": "Crabrock", "bar_have": 2.0, "bar_need": 1.0, "gold_have": 2.0,
                "gold_need": 1.0, "bar_met": True, "gold_met": True, "unmet": [], "new_level": None}
        with mock.patch.object(targets, "check_upgrades_page", return_value=("costs met", info, False)), \
                mock.patch.object(targets, "_read_charges",
                                  side_effect=lambda _i: targets._charges.update(plenty=1029, transmuter=1029)):
            result = targets.tick(lambda: mine, None, lambda s: None, lambda m: None, target_queue.queue()[0])
        self.assertEqual(result, "collected (buying is off)")
        self.assertFalse(targets.holding_prestige())
        targets.reset_after_prestige()                          # the bars are gone: collect again
        self.assertFalse(targets.is_collected("omega_crit"))


class ProgressTest(_Files):
    def test_the_export_raises_a_level_but_never_lowers_it(self):
        star = "super_star_10x_chance"
        with mock.patch.object(game_data, "export_value", return_value=13.0):
            self.assertEqual(targets.level_of(star), 13)
            targets._add_bought(star)
            self.assertEqual(targets.level_of(star), 14)        # bought since the export
        with mock.patch.object(game_data, "export_value", return_value=12.0):     # the zone count: 12 = Jurassic
            self.assertEqual(targets.level_of("unlock_jurassic_veins"), 1)
            self.assertEqual(targets.level_of("unlock_volcano_veins"), 1)
        with mock.patch.object(game_data, "export_value", return_value=11.0):
            self.assertEqual(targets.level_of("unlock_jurassic_veins"), 0)

    def test_old_step_names_become_levels(self):
        # temp/targets.json of the live bot, 2026-12-23
        old = {"Gild Statue (World 1)": 1, "Gild Statue 9 (Enemite)": 1, "Megabomb Damage Mark": 6,
               "Workshop Bomb Damage": 15, "Platinize Statue 1 (Stone)": 1, "Platinize Statue 8 (Beach)": 1,
               "Workshop W3 Bomb Damage 5": 4, "Super Star 10x Chance 10": 1, "Super Star 10x Chance 20": 3,
               "Challenge: mine floor 61": 1, "_on_done:Platinize Statue 1 (Stone)": True,
               "_upgrade_levels": {"Triple Contract Chance 15": 15, "Triple Contract Chance 17": 17,
                                   "Upgrade Pickaxe 99": 99},
               "_armed": "Super Star 10x Chance 20", "_armed_page": "stargazing_upgrades", "_farm_floor": 66,
               "_needs": {"World 3 Monument": {}}}
        path = self.dir / "targets.json"
        path.write_text(json.dumps(old))
        state.target_floor = None
        self.assertTrue(targets.restore_after_restart())          # the first reader after the update
        new = json.loads(path.read_text())
        self.assertEqual(new, {"gild_statues": 9, "megabomb_damage_mark": 7, "workshop_w2_bomb_damage": 24,
                               "platinize_statues": 8, "workshop_w3_bomb_damage": 4, "super_star_10x_chance": 13,
                               "mine_ore_challenge_macawrock": 1,
                               "_upgrade_levels": {"triple_contract_chance": 17, "upgrade_pickaxe": 99},
                               "_armed": "super_star_10x_chance", "_farm_floor": 66})
        self.assertEqual((state.target_hold, state.target_floor), ("super_star_10x_chance", 66))   # still held
        self.assertEqual(json.loads((self.dir / "targets.before_upgrade_ids.json").read_text()), old)

    def test_new_progress_is_left_alone(self):
        data = {"gild_statues": 3, "_needs": {"gild_statues": {"needs": [1.0]}}, "_on_done:gild_statues": 3,
                "_upgrade_levels": {"omega_crit": 2}, "_armed": "omega_crit"}
        (self.dir / "targets.json").write_text(json.dumps(data))
        self.assertEqual(targets._load(), data)
        self.assertFalse((self.dir / "targets.before_upgrade_ids.json").exists())

    def test_when_done_runs_once_per_wanted_level(self):
        setting = {"stars": {"STAR_PRIORITY": ["deepest"]}}
        self.listed({"upgrade": "gild_statues", "level": 2, "when_done": setting})
        targets.set_level("gild_statues", 1)
        self.assertFalse(targets.on_done_pending(target_queue.queue()[0]))
        targets._add_bought("gild_statues")
        with mock.patch("web.config_api.patch_settings", return_value={"live": [], "restart": []}) as patch:
            self.assertTrue(targets.apply_on_done(target_queue.queue()[0], lambda m: None))
            self.assertFalse(targets.apply_on_done(target_queue.queue()[0], lambda m: None))
        patch.assert_called_once_with(setting)
        store.update("gild_statues", {"level": 3})
        targets._add_bought("gild_statues")
        self.assertTrue(targets.on_done_pending(target_queue.queue()[0]))


class PreviewTest(_Files):
    def test_the_preview_shows_a_running_bots_list(self):
        from tools import dashboard_preview
        self.listed({"upgrade": "gild_statues", "level": 7}, {"upgrade": "omega_crit", "take_turns": 5, "enabled": False},
                    {"upgrade": catalog.CHALLENGE, "ore": "Macawrock"})
        targets.set_level("gild_statues", 4)
        live = json.loads(json.dumps(target_queue.describe()))
        live[0]["costs"] = [{"resource": "Atomic veins", "have": 5.0, "need": None, "met": None}]
        listed = store.load()
        self.reset()
        store.save([{"upgrade": "bar_output"}])
        targets.set_level("gild_statues", 0)
        with mock.patch.object(targets, "cost_status", targets.cost_status):       # put back afterwards
            dashboard_preview.seed_targets(live)
            shown = target_queue.describe()
        self.assertEqual(store.load(), listed)
        self.assertEqual((shown[0]["current_level"], shown[0]["costs"][0]["have"]), (4, 5.0))


class WorkflowDefinitionTest(unittest.TestCase):
    def test_the_workflow_has_one_step_and_validates(self):
        from config import config_workflows as cw
        from config.validation import validate_workflows
        self.assertEqual(cw._DEFAULT_WORKFLOWS["target_upgrade"]["steps"], [{"type": "build_targets"}])
        validate_workflows(copy.deepcopy(cw._DEFAULT_WORKFLOWS))

    def test_saved_target_steps_are_retired(self):
        from config import config_workflows as cw
        old = {"type": "target_upgrade", "name": "x"}
        data = {"target_upgrade": {"steps": [dict(old), dict(old)]},
                "mine": {"steps": [{"type": "wait", "seconds": 1}, {"type": "if", "branches": [{"steps": [dict(old)]}],
                                                                    "else_steps": [dict(old)]}]}}
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            cw._retire_target_steps(data)
        self.assertEqual(data["target_upgrade"]["steps"], [{"type": "build_targets"}])
        self.assertEqual(data["mine"]["steps"][1], {"type": "if", "branches": [{"steps": []}], "else_steps": []})
        self.assertEqual(len(seen), 2)

    def test_the_retired_steps_keep_their_place_and_switch(self):
        from config import config_workflows as cw
        on, off = {"type": "target_upgrade"}, {"type": "target_upgrade", "_disabled": True}
        wait = {"type": "wait", "seconds": 1}
        for old, new in (([on, off, wait], [{"type": "build_targets"}, wait]),
                         ([wait, off, off], [wait, {"type": "build_targets", "_disabled": True}])):
            data = {"target_upgrade": {"steps": copy.deepcopy(old)}}
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                cw._retire_target_steps(data)
            self.assertEqual(data["target_upgrade"]["steps"], new)


class ApiTest(_Files):
    def setUp(self):
        super().setUp()
        from web.app import app
        self.client = app.test_client()
        self.listed({"upgrade": "omega_crit", "level": 5}, {"upgrade": "gild_statues", "level": 9})
        patcher = mock.patch.object(target_queue, "request_pass")
        self.request_pass = patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, method, path, body=None):
        reply = getattr(self.client, method)(path, json=body)
        return reply.status_code, reply.get_json()

    def test_read(self):
        code, data = self.call("get", "/api/targets")
        self.assertEqual((code, data["error"]), (200, ""))
        row = data["targets"][0]
        self.assertEqual((row["upgrade"], row["label"], row["level"], row["mode"], row["per_prestige"], row["status"]),
                         ("omega_crit", "Omega Crit", 5, "collect_and_buy", True, "waiting"))
        self.assertEqual([c["resource"] for c in row["costs"]], ["Crabrock", "gold"])
        self.assertIn("super_star_10x_chance", [u["upgrade"] for u in data["catalog"]])

    def test_change_order_add_remove_and_progress(self):
        self.assertEqual(self.call("patch", "/api/targets/omega_crit", {"level": 7, "mode": "collect_only"})[0], 200)
        self.assertEqual(self.call("post", "/api/targets/order", {"order": ["gild_statues", "omega_crit"]})[0], 200)
        self.assertEqual(self.call("post", "/api/targets", {"upgrade": "bar_output", "position": 0})[0], 200)
        self.assertEqual(self.call("delete", "/api/targets/gild_statues", {})[0], 200)
        self.assertEqual(self.call("put", "/api/targets/omega_crit/progress", {"level": 3})[0], 200)
        self.assertEqual(store.load(), [{"upgrade": "bar_output"},
                                        {"upgrade": "omega_crit", "level": 7, "mode": "collect_only"}])
        self.assertEqual(targets.level_read("omega_crit"), 3)

    def test_progress_takes_cost_amounts_the_page_read_cannot_give(self):
        listed = next(t for t in store.load() if t["upgrade"] == "gild_statues")
        name, n = target_queue.target_name(listed), len(target_queue.resolve(listed)["costs"])
        given = [5.5e15] * n
        self.assertEqual(self.call("put", "/api/targets/gild_statues/progress", {"needs": given})[0], 200)
        self.assertEqual(targets.stored_needs(name), given)
        for bad in ([1.0] * (n + 1), [0] * n, ["5e15"] * n, [True] * n, [float("inf")] * n,
                    [float("nan")] * n, 5):
            self.assertEqual(self.call("put", "/api/targets/gild_statues/progress", {"needs": bad})[0], 400, bad)
        self.assertEqual(targets.stored_needs(name), given)

    def test_the_upgrades_page_reads_its_own_cost_and_takes_no_given_amount(self):
        # Its stored entry is {level, bar_need, gold_need}: a given amount would replace it unused.
        targets._note_upgrade_needs("omega_crit", 3, 7.0, 8.0)
        before = targets._load()[targets.NEEDS_KEY]["omega_crit"]
        self.assertEqual(self.call("put", "/api/targets/omega_crit/progress", {"needs": [5.5e15]})[0], 400)
        self.assertEqual(targets._load()[targets.NEEDS_KEY]["omega_crit"], before)

    def test_only_a_saved_change_asks_for_a_pass_now(self):
        self.call("get", "/api/targets")
        self.call("patch", "/api/targets/omega_crit", {"level": 0})
        self.request_pass.assert_not_called()
        self.call("patch", "/api/targets/omega_crit", {"level": 7})
        self.request_pass.assert_called_once()
        self.request_pass.side_effect = RuntimeError("engine not up")
        self.assertEqual(self.call("patch", "/api/targets/omega_crit", {"level": 8})[0], 200)   # saved all the same

    def test_switching_a_target_on_ends_its_back_off(self):
        self.addCleanup(targets.forget_waits)
        soon = __import__("time").time() + 1800
        targets._blocked_until.update({"omega_crit": soon, "gild_statues": soon})
        self.assertEqual(self.call("patch", "/api/targets/omega_crit", {"enabled": False})[0], 200)
        self.assertIn("omega_crit", targets._blocked_until)
        self.assertEqual(self.call("patch", "/api/targets/omega_crit", {"enabled": True})[0], 200)
        self.assertNotIn("omega_crit", targets._blocked_until)
        self.assertIn("gild_statues", targets._blocked_until)

    def test_mark_as_done(self):
        self.assertEqual(self.call("put", "/api/targets/gild_statues/progress", {"done": True})[0], 200)
        self.assertEqual(targets.level_of("gild_statues"), 9)
        self.assertEqual({r["upgrade"]: r["status"] for r in target_queue.describe()}["gild_statues"], "done")
        for body, code in (({"done": False}, 400), ({"done": 9}, 400)):
            self.assertEqual(self.call("put", "/api/targets/omega_crit/progress", body)[0], code)
        self.assertEqual(self.call("put", "/api/targets/bar_output/progress", {"done": True})[0], 404)
        self.assertEqual(targets.level_of("omega_crit"), 0)

    def test_mark_as_done_takes_the_whole_target_not_the_turn(self):
        self.listed({"upgrade": "workshop_w3_bomb_damage", "level": 28, "take_turns": 5},
                    {"upgrade": "omega_crit", "level": 5, "level_this_prestige": 8})
        for upgrade, level in (("workshop_w3_bomb_damage", 28), ("omega_crit", 8)):
            self.assertEqual(self.call("put", f"/api/targets/{upgrade}/progress", {"done": True})[0], 200)
            self.assertEqual(targets.current_level(target_queue.resolve(
                next(t for t in store.load() if t["upgrade"] == upgrade))), level)
        self.assertEqual(self.names(), [])

    def test_add_with_a_current_level(self):
        self.assertEqual(self.call("post", "/api/targets", {"upgrade": "platinize_statues", "current_level": 4})[0], 200)
        self.assertEqual(targets.level_of("platinize_statues"), 4)
        self.assertEqual(self.call("post", "/api/targets", {"upgrade": "platinize_statues", "current_level": 7})[0], 400)
        self.assertEqual(targets.level_of("platinize_statues"), 4)       # refused: nothing changed

    def test_errors_change_nothing(self):
        before = store.load()
        for method, path, body, code in (
                ("patch", "/api/targets/omega_crit", {}, 400),
                ("patch", "/api/targets/omega_crit", [1], 400),
                ("patch", "/api/targets/omega_crit", {"level": 0}, 400),
                ("patch", "/api/targets/omega_crit", {"colour": 1}, 400),
                ("patch", "/api/targets/nope", {"level": 1}, 404),
                ("delete", "/api/targets/nope", {}, 404),
                ("post", "/api/targets", {"upgrade": "omega_crit"}, 400),
                ("post", "/api/targets/order", {"order": ["omega_crit"]}, 400),
                ("put", "/api/targets/omega_crit/progress", {"level": -1}, 400)):
            with self.subTest(path=path, body=body):
                status, data = self.call(method, path, body)
                self.assertEqual((status, data["ok"]), (code, False))
                self.assertTrue(data["error"])
        self.assertEqual(store.load(), before)


if __name__ == "__main__":
    unittest.main()
