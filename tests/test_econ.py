"""Gold economy (owner 2026-12-09): Exp Gain first, sell surplus, contract
floor follow, Transmuter before prestige (features/econ.py).

Frames are live saturn frames of 2026-12-09: the Sell page with Sandcasium
locked by the owner (18:58), after Unlock All, after Lock All, after the
World 2 quick jump; the Upgrades page at level 148 (Statue 14/97, Exp Gain
level 0, no level box); the Contracts page with Ore Sell Price 5/12.
"""
import dataclasses
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.settings as s
from tests.frame_helpers import isolate_temp
from config import config_workflows as cw, strategies
from features import econ, floors, workflows
from features.policy import strategy

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data"
SELL = "workflows/menu/this_prestige/sell/"


def frame(rel):
    img = cv2.imread(str(DATA / rel))
    assert img is not None, rel
    return img


def gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def scratch_state(test):
    """Point econ's state file at a scratch file for the test."""
    import tempfile
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    p = mock.patch.object(econ, "_PATH", Path(tmp.name) / "econ_state.json")
    p.start()
    test.addCleanup(p.stop)
    return Path(tmp.name) / "econ_state.json"
from tests.target_helpers import make_cfg, queue_patch


class EconStateTest(unittest.TestCase):
    def setUp(self):
        self.state_file = scratch_state(self)
        econ.reset_after_prestige()
        self.addCleanup(econ.reset_after_prestige)
        patcher = mock.patch.object(floors, "_max_floor", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_row_scan_is_wanted_once_a_run_on_world_2(self):
        """2026-12-26: the World 2 total counts a row the game hides at its cap
        only when an earlier scan in the same run saw it, so one scan per run is
        required whatever the Exp Gain gate does. The counter survives a restart
        inside the run (the state file) and resets at the prestige."""
        # a fixed run start, so the state file written below belongs to "this
        # run" when _ensure_loaded checks it (it is keyed on run_start_ts)
        run_start = mock.patch.object(econ, "_run_start", return_value=1798262013.0)
        run_start.start()
        self.addCleanup(run_start.stop)
        with mock.patch.object(econ, "deepest_floor", return_value=20):
            self.assertFalse(econ.w2_rows_unread())      # World 1: the rows are not listed
            econ.note_row_scan()                          # and a World 1 scan does not count
        with mock.patch.object(econ, "deepest_floor", return_value=49):
            self.assertTrue(econ.w2_rows_unread())
            econ.note_row_scan()
            self.assertFalse(econ.w2_rows_unread())
            econ.note_row_scan()                          # a second scan changes nothing
            self.assertFalse(econ.w2_rows_unread())
            # a restart inside the run restores the count from the state file
            econ._loaded = False
            econ._w2_row_scans = 0
            self.assertFalse(econ.w2_rows_unread())
        econ.reset_after_prestige()
        with mock.patch.object(econ, "deepest_floor", return_value=49):
            self.assertTrue(econ.w2_rows_unread())

    def test_an_unknown_floor_is_not_world_2(self):
        """read_upgrade_rows is documented never to fail and calls note_row_scan,
        so an absent floor reading must not raise out of in_world2()."""
        with mock.patch.object(econ, "deepest_floor", return_value=None):
            self.assertFalse(econ.in_world2())
            self.assertFalse(econ.w2_rows_unread())
            econ.note_row_scan()

    def test_world2_ores_by_floor(self):
        self.assertEqual(econ.world2_ores_up_to(42), [])
        self.assertEqual(econ.world2_ores_up_to(44), ["Lapis", "Quartz"])
        self.assertEqual(econ.world2_ores_up_to(50)[-2:], ["Sandcasium", "Clamite"])

    def test_surplus_is_what_the_previous_pass_reached(self):
        with mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            floors._max_floor = 44
            self.assertEqual(econ.surplus_for_pass(), [])          # first pass: craft
            floors._max_floor = 50
            self.assertEqual(econ.surplus_for_pass(), ["Lapis", "Quartz"])
            # Sandcasium kept while Exp Gain is below target
            self.assertNotIn("Sandcasium", econ.surplus_for_pass())
            econ.note_exp_gain(24)
            self.assertIn("Sandcasium", econ.surplus_for_pass())
            econ.reset_after_prestige()
            self.assertEqual(econ.surplus_for_pass(), [])

    def test_exp_gain_gate(self):
        with mock.patch.object(s, "EXP_GAIN_TARGET", 0, create=True):
            self.assertTrue(econ.exp_gain_ready())
        with mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            floors._max_floor = 40
            self.assertFalse(econ.exp_gain_ready())
            self.assertFalse(econ.exp_gain_pending())                # World 1: Buy All
            floors._max_floor = 43
            self.assertTrue(econ.exp_gain_pending())
            econ.note_exp_gain(23)
            self.assertTrue(econ.exp_gain_pending())
            econ.note_exp_gain(24)
            self.assertFalse(econ.exp_gain_pending())
            self.assertTrue(econ.exp_gain_ready())

    def test_the_exp_bomb_level_is_its_own_not_the_buying_target(self):
        # owner 2026-12-15: Buy All every pass (EXP_GAIN_TARGET 0) while the
        # Exp Bomb still waits for Exp Gain 24
        with mock.patch.object(s, "EXP_GAIN_TARGET", 0, create=True):
            self.assertTrue(econ.exp_gain_ready())                 # buying: no gate
            self.assertFalse(econ.exp_gain_at_least(24))           # unread: the bomb waits
            econ.note_exp_gain(23)
            self.assertFalse(econ.exp_gain_at_least(24))
            econ.note_exp_gain(24)
            self.assertTrue(econ.exp_gain_at_least(24))
            self.assertTrue(econ.exp_gain_at_least(0))             # no level: no gate
            econ.note_exp_gain(3)                                  # a low misread (review P3)
            self.assertEqual(econ.exp_gain_level(), 24)            # a run's level only rises
            self.assertTrue(econ.exp_gain_at_least(24))
            econ.reset_after_prestige()
            self.assertFalse(econ.exp_gain_at_least(24))           # a new run waits again
            econ.note_exp_gain(5)                                  # review P3: after the reset a
            self.assertEqual(econ.exp_gain_level(), 5)             # lower level is the new run's
            econ.reset_after_prestige()
            for _ in range(econ.EXP_GAIN_GIVE_UP):                 # the row never found
                econ.note_exp_gain(None)
            self.assertTrue(econ.exp_gain_at_least(24))            # released, not held all run

    def test_deepest_floor_follows_exact_floor_readings(self):
        # the floor panel stops reading the deepest floor after World 1 (floors._max_floor)
        floors._max_floor = 43
        with mock.patch("config.app_state.current_floor", 52, create=True), \
                mock.patch("config.app_state.current_floor_stale", False, create=True):
            self.assertEqual(econ.deepest_floor(), 52)
        with mock.patch("config.app_state.current_floor", 18, create=True), \
                mock.patch("config.app_state.current_floor_stale", False, create=True):
            self.assertEqual(econ.deepest_floor(), 52)          # a trip up keeps the deepest
        econ.reset_after_prestige()
        floors._max_floor = None
        with mock.patch("config.app_state.current_floor", 52, create=True), \
                mock.patch("config.app_state.current_floor_stale", True, create=True):
            self.assertEqual(econ.deepest_floor(), 0)           # stale readings do not count

    def test_surplus_with_a_live_floor_reading(self):
        # regression: surplus_for_pass must not hold the lock while deepest_floor() notes a floor
        floors._max_floor = 43
        with mock.patch("config.app_state.current_floor", 50, create=True), \
                mock.patch("config.app_state.current_floor_stale", False, create=True):
            self.assertEqual(econ.surplus_for_pass(), [])
            self.assertIn("Clamite", econ.surplus_for_pass())

    def test_state_survives_a_restart_within_the_run(self):
        with mock.patch("features.run_tracker.run_start_ts", return_value=1000.0), \
                mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            econ.reset_after_prestige()
            floors._max_floor = 50
            econ.note_exp_gain(24)
            econ.surplus_for_pass()
            # a restart: memory cleared, the file is read again for the same run
            econ._exp_gain_level, econ._prev_pass_floor, econ._run_deepest, econ._loaded = None, 0, 0, False
            floors._max_floor = None
            self.assertTrue(econ.exp_gain_ready())
            self.assertEqual(econ.exp_gain_level(), 24)
            self.assertEqual(econ.deepest_floor(), 50)
            self.assertIn("Clamite", econ.surplus_for_pass())
        with mock.patch("features.run_tracker.run_start_ts", return_value=2000.0), \
                mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            # a new run (another start time): the saved state is ignored
            econ._exp_gain_level, econ._prev_pass_floor, econ._run_deepest, econ._loaded = None, 0, 0, False
            self.assertIsNone(econ.exp_gain_level())

    def test_the_exp_bomb_gate_is_unmet_in_world2_until_its_level(self):
        # owner 2026-12-26: the Exp Bomb fired before the Exp Gain upgrades
        from types import SimpleNamespace
        from config import strategies
        from features import workflows

        def unmet():
            return workflows._eval_condition({"kind": "exp_bomb_gate_unmet"}, {}, True, "false")[0]

        def record(after):
            return SimpleNamespace(bombs=SimpleNamespace(exp=SimpleNamespace(after_exp_gain=after)))
        # owner 2026-12-26: the prestige preset's Exp Gain gate is off (its
        # floor tiers gate instead). `pets` extends prestige without overriding
        # bombs.exp, so it inherits the gate-off; the independent presets keep
        # the gate at 24.
        for name in ("prestige", "pets", "happybot"):
            self.assertEqual(strategies.preset(name)["bombs.exp"]["after_exp_gain"], 0, name)
        for name in ("deep", "farm", "platinize", "leveling"):
            self.assertEqual(strategies.preset(name)["bombs.exp"]["after_exp_gain"], 24, name)
        with mock.patch.object(s, "EXP_GAIN_TARGET", 0, create=True), \
                mock.patch("features.policy.strategy.current", return_value=record(24)) as current:
            floors._max_floor = 42
            self.assertFalse(unmet())        # World 1: the row may not be listed, no scan
            floors._max_floor = 43
            self.assertTrue(unmet())         # not read yet
            econ.note_exp_gain(23)
            self.assertTrue(unmet())
            econ.note_exp_gain(24)
            self.assertFalse(unmet())        # met: no more scans this run
            econ.reset_after_prestige()
            floors._max_floor = 43
            self.assertTrue(unmet())
            current.return_value = record(0)
            self.assertFalse(unmet())        # no gate (Happy-Bot)

    def test_exp_gain_rush_from_the_sandcasium_floors(self):
        # owner 2026-12-09 21:45: Craft + Buy every 2 min from floor 49 until the target
        with mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            floors._max_floor = 47
            self.assertFalse(econ.exp_gain_rush())
            floors._max_floor = 49
            self.assertTrue(econ.exp_gain_rush())
            econ.note_exp_gain(24)
            self.assertFalse(econ.exp_gain_rush())
        from config.config_workflows import WORKFLOWS as W
        wf = W["exp_gain_rush"]
        self.assertEqual(wf["triggers"], [{"every_s": 120, "variance_pct": 0}])
        self.assertEqual(wf["steps"][0]["branches"][0]["steps"][0]["target"], "craft_and_buy")

    def test_world2_craft_buy_every_2_minutes_from_the_first_world2_floor(self):
        # owner 2026-12-14: "Increase the craft/buy timer to once per 2m when in W2"
        # Off by default since 2026-12-26: craft_and_buy's own cadence became
        # 120 s and then 60 s, so this workflow would only duplicate it on
        # World 2 floors.
        # The steps stay pinned so re-enabling it from the dashboard still works.
        from config.config_workflows import WORKFLOWS as W
        from game.zones import WORLD2_FIRST
        from features import workflows
        wf = W["world2_craft_buy"]
        self.assertFalse(wf["enabled_default"])
        self.assertEqual(W["craft_and_buy"]["triggers"], [{"every_s": 60}])
        self.assertEqual(wf["triggers"], [{"every_s": 120, "variance_pct": 0}])
        branch = wf["steps"][0]["branches"][0]
        self.assertEqual(branch["condition"], {"kind": "floor_gte", "value": WORLD2_FIRST})
        self.assertEqual(branch["steps"][0], {"type": "call_workflow", "target": "craft_and_buy"})
        for floor, due in ((None, False), (42, False), (43, True), (51, True)):
            with mock.patch("features.detect_floor.known_floor", return_value=floor):
                self.assertEqual(workflows._cond_floor(branch["condition"], "floor_gte", {})[0], due, floor)

    def test_one_record_decides_the_limit_and_the_unlimited_flag(self):
        """A preset switch between the two reads must not combine (CR F9):
        the limit and the unlimited flag come from one Buy record."""
        base = strategy.current()
        calls = []

        def record():
            calls.append(1)
            buy = dataclasses.replace(base.buy, buy_all_passes=3 if len(calls) == 1 else 0,
                                      buy_all_unlimited=False)
            return dataclasses.replace(base, buy=buy)

        with mock.patch.object(strategy, "current", record):
            floors._max_floor = 50
            econ.note_buy_all()
            econ.note_buy_all()
            econ.note_buy_all()
            self.assertTrue(econ.buy_all_spent())     # limit 3, from the first record
        self.assertEqual(len(calls), 1)
        econ.reset_after_prestige()

    def test_buy_all_passes_limit(self):
        # owner 2026-12-09 21:15: "Set the buy all to 2 passes" (World 2 passes only)
        with mock.patch.object(s, "BUY_ALL_PASSES", 2, create=True):
            floors._max_floor = 30
            econ.note_buy_all()                       # World 1 passes do not count
            self.assertEqual(econ.buy_all_passes(), 0)
            floors._max_floor = 50
            econ.note_buy_all()
            self.assertFalse(econ.buy_all_spent())
            econ.note_buy_all()
            self.assertTrue(econ.buy_all_spent())
        with mock.patch.object(s, "BUY_ALL_PASSES", 0, create=True):
            self.assertFalse(econ.buy_all_spent())      # 0: no limit
        econ.reset_after_prestige()
        self.assertEqual(econ.buy_all_passes(), 0)

    def test_last_buy_all_pass_waits_for_the_hold_floor(self):
        # owner 2026-12-10: "I think we skip the later ones" (passes ran on 49-53)
        with mock.patch.object(s, "BUY_ALL_PASSES", 2, create=True), \
                mock.patch.object(s, "STAR_CHASE_FROM_FLOOR", 60, create=True):
            floors._max_floor = 49
            self.assertFalse(econ.buy_all_spent())     # first pass: at once
            econ.note_buy_all()
            floors._max_floor = 53
            self.assertTrue(econ.buy_all_spent())      # last pass held back
            floors._max_floor = 60
            self.assertFalse(econ.buy_all_spent())     # hold floor: last pass
            econ.note_buy_all()
            self.assertTrue(econ.buy_all_spent())
        econ.reset_after_prestige()

    def test_pets_mode_has_no_buy_all_limit(self):
        # owner 2026-12-10, FLOOR_PRIORITY pets: every World 2 row feeds the Dwarf quest
        with mock.patch.object(s, "BUY_ALL_PASSES", 2, create=True), \
                mock.patch.object(s, "STAR_CHASE_FROM_FLOOR", 60, create=True), \
                mock.patch.object(s, "FLOOR_PRIORITY", "pets", create=True):
            floors._max_floor = 60
            econ.note_buy_all()
            econ.note_buy_all()
            self.assertFalse(econ.buy_all_spent())
            with mock.patch.object(s, "FLOOR_PRIORITY", "progression", create=True):
                self.assertTrue(econ.buy_all_spent())
        econ.reset_after_prestige()

    def test_prestige_crafts_sells_then_buys_in_pets_mode_only(self):
        """Owner 2026-12-14: Craft All before the Sell All, Buy All after it (the
        sold ore pays for more upgrades), then the drone-point exchange."""
        steps = cw.WORKFLOWS["prestige"]["steps"]
        notes = [st.get("note", "") for st in steps]
        pets = [i for i, st in enumerate(steps) if st.get("type") == "if"
                and st["branches"][0]["condition"] == {"kind": "pets_mode"}]
        self.assertEqual(len(pets), 2)
        craft, buy = pets
        sell = notes.index("Sell tile")
        after_sell = next(i for i, st in enumerate(steps) if st.get("label") == "after_sell")
        drones = notes.index("Drones pin (bottom bar)")
        self.assertLess(craft, sell)
        self.assertLess(after_sell, buy)
        self.assertLess(buy, drones)
        craft_inner = steps[craft]["branches"][0]["steps"]
        buy_inner = steps[buy]["branches"][0]["steps"]
        self.assertTrue(any("Craft All" in st.get("note", "") for st in craft_inner))
        self.assertFalse(any("Buy All" in st.get("note", "") for st in craft_inner))
        self.assertTrue(any("Buy All" in st.get("note", "") for st in buy_inner))
        self.assertEqual([st.get("label") for st in buy_inner if st.get("type") == "read_metrics"],
                         ["before_prestige_buy", "after_prestige_buy"])
        for inner in (craft_inner, buy_inner):
            self.assertTrue(all(st.get("optional") for st in inner if st.get("type") == "click_template"))
        for mode, want in (("pets", True), ("progression", False)):
            with mock.patch.object(s, "FLOOR_PRIORITY", mode, create=True):
                self.assertEqual(workflows._cond_pets_mode({}, "pets_mode", None), (want, False))
                self.assertEqual(floors.active_priority(), "progression")

    def test_buy_all_spend_metrics(self):
        from features import metrics, workflows
        recorded = {}
        with mock.patch.object(metrics, "record", side_effect=lambda k, v, **kw: recorded.__setitem__(k, v)), \
                mock.patch.object(metrics, "latest", return_value=5.0e11), \
                mock.patch.object(workflows, "get_screen", return_value=(object(), None, None)), \
                mock.patch("core.digit_reader.read_gold", return_value=1.0e11), \
                mock.patch.object(econ, "note_buy_all") as note:
            workflows._step_read_metrics({"kind": "gold", "label": "after_buy_all"}, {"name": "t"})
        self.assertEqual(recorded["gold_spent_buy_all"], 4.0e11)
        note.assert_called_once()

    def test_gate_released_when_the_row_is_never_found(self):
        with mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            floors._max_floor = 50
            for _ in range(econ.EXP_GAIN_GIVE_UP - 1):
                econ.note_exp_gain(None)
            self.assertTrue(econ.exp_gain_pending())
            econ.note_exp_gain(None)
            self.assertTrue(econ.exp_gain_ready())
            self.assertTrue(econ.released())


class FramesTest(unittest.TestCase):
    def test_exp_gain_level_from_the_level_box(self):
        img = frame("metrics/upgrades_w2_rows_gold_1.33e9.png")
        m = workflows._find_exp_gain(gray(img))
        self.assertTrue(m["found"])
        self.assertAlmostEqual(m["cy"], 517, delta=3)
        self.assertEqual(workflows._exp_gain_level_at(img, m["cy"]), 0)      # level 0: no box
        self.assertEqual(workflows._exp_gain_level_at(img, 341), 14)         # Statue row: "14/97"

    def test_exp_gain_label_with_levels(self):
        # 20:31 live: "Experience Gain - +15% > +30%" (level 1) no longer matched the level-0 label
        img = frame("metrics/upgrades_w2_exp_gain_1_97.png")
        m = workflows._find_exp_gain(gray(img))
        self.assertTrue(m["found"])
        self.assertAlmostEqual(m["cy"], 623, delta=3)
        self.assertEqual(workflows._exp_gain_level_at(img, m["cy"]), 1)
        self.assertTrue(workflows._find_exp_gain(gray(frame("metrics/upgrades_w2_rows_gold_1.33e9.png")))["found"])
        self.assertFalse(workflows._find_exp_gain(gray(frame("sell/w2_rows_all_unlocked.png")))["found"])

    def test_box_nine_is_not_read_as_zero(self):
        from core.digit_reader import read_text
        img = frame("metrics/upgrades_w2_rows_gold_1.33e9.png")
        self.assertEqual(read_text(img, (690, 277, 815, 309), "hud"), "14/97")

    def test_contract_row_level(self):
        img = frame("contracts/contracts_ore_sell_price_5_12.png")
        m = workflows.find_template(gray(img), "workflows/menu/this_prestige/contracts/ore_sell_price_tpl.png",
                                    roi=(0, 400, 900, 1390), threshold=0.85)
        self.assertTrue(m["found"])
        self.assertEqual(workflows._row_level(img, m["cy"]), 5)

    def test_sell_row_labels_match_locked_and_unlocked(self):
        cases = {"sell/w2_rows_all_unlocked.png": {"glacialite": 251, "sandcasium": 518, "frostbite": 1185},
                 "sell/w2_rows_all_locked.png": {"clamite": 309, "hailstone": 710},
                 "sell/after_quick_jump_w2.png": {"lapis": 309, "sandcasium": 842, "crabrock": 1242}}
        for rel, rows in cases.items():
            g = gray(frame(rel))
            for ore, y in rows.items():
                m = workflows.find_template(g, f"{SELL}row_{ore}_tpl.png", roi=workflows._SELL_LIST_ROI,
                                            threshold=0.88)
                self.assertTrue(m["found"], (rel, ore))
                self.assertAlmostEqual(m["cy"], y, delta=4, msg=(rel, ore))
        # Twinklestone's label must not take the dimmed Thunderstone row
        m = workflows.find_template(gray(frame("sell/w2_rows_all_locked.png")), f"{SELL}row_twinklestone_tpl.png",
                                    roi=workflows._SELL_LIST_ROI, threshold=0.88)
        self.assertFalse(m["found"])

    def test_sell_surplus_step_taps(self):
        from features import targets
        patcher = mock.patch.object(targets, "bars_still_needed", return_value=[])   # no target holds
        patcher.start()
        self.addCleanup(patcher.stop)
        frames = [frame("sell/w2_rows_sandcasium_locked.png"),   # lock all
                  frame("sell/w2_rows_all_locked.png"),          # quick jump button
                  frame("sell/after_quick_jump_w2.png"),         # page 1: Clamite
                  frame("sell/w2_rows_all_unlocked.png"),        # page 2: Frostbite
                  frame("sell/w2_rows_all_unlocked.png"),        # gold before, Sell All arm
                  frame("sell/w2_rows_all_unlocked.png"),        # confirm
                  frame("sell/w2_rows_all_unlocked.png")]        # gold after
        taps = []
        with mock.patch.object(econ, "surplus_for_pass", return_value=["Clamite", "Frostbite"]), \
                mock.patch.object(workflows, "get_screen", side_effect=[(f, 900, 1600) for f in frames]), \
                mock.patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(workflows, "scroll", return_value=True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch("features.metrics.record"):
            self.assertTrue(workflows._step_sell_surplus({}, {}))
        self.assertAlmostEqual(taps[0][0], 167, delta=5)                    # Lock All
        self.assertAlmostEqual(taps[1][0], 538, delta=5)                    # quick jump World 2
        for tap_, y in ((taps[2], 975), (taps[3], 1185)):                  # Clamite, Frostbite lock boxes
            self.assertEqual(tap_[0], 80)
            self.assertAlmostEqual(tap_[1], y + workflows._SELL_LOCK_DY, delta=3)
        self.assertEqual(len(taps), 6)                                      # + Sell All arm and confirm
        self.assertAlmostEqual(taps[4][1], 1422, delta=5)


class FloorSelectLeftOpenTest(unittest.TestCase):
    """Owner 2026-12-09 19:56: Floor Select stayed open over the mine; the
    auto-fire check now closes it instead of skipping every minute."""
    def test_manage_autofire_closes_floor_select(self):
        frames = [frame("floors/floor_select_left_open_19_56.png"), frame("floors/mine_after_floor_select_closed.png")]
        taps, logs = [], []
        result = floors.manage_autofire(lambda: frames.pop(0) if len(frames) > 1 else frames[0],
                                        lambda x, y, *a, **k: taps.append((x, y)), lambda t: None, logs.append)
        self.assertEqual(result, "closed Floor Select left open")
        self.assertEqual(taps, [floors.PANEL_CLOSE])

    def test_mine_is_left_alone(self):
        taps = []
        g = gray(frame("floors/mine_after_floor_select_closed.png"))
        self.assertFalse(floors.close_floor_select(g, lambda: None, lambda x, y: taps.append((x, y)), lambda t: None))
        self.assertEqual(taps, [])


class CloseFloorSelectTest(unittest.TestCase):
    """Direct tests for floors.close_floor_select (review P3-e on PR #72).

    The done condition is the Floor Select title gone, as before 2026-12-14:
    the polled version checked "the mine HUD is back" instead, so a frame the
    HUD was not matched on tapped the close a second time on an already closed
    panel and reported failure (review P3-b)."""

    def setUp(self):
        self.open_img = frame("floors/floor_select_left_open_19_56.png")
        # Its title is the signal this function starts from.
        self.assertTrue(floors._found(gray(self.open_img), floors.PANEL_TITLE,
                                      floors.PANEL_TITLE_ROI, 0.85)["found"])

    def test_closed_panel_without_the_mine_hud_taps_once(self):
        # An overlay or a transition frame: the title is gone, the HUD is not
        # matched. One close tap must be enough, and the result must be True.
        blank = np.zeros((1600, 900, 3), np.uint8)
        self.assertFalse(floors.on_mine(gray(blank)))
        taps = []
        ok = floors.close_floor_select(gray(self.open_img), lambda: blank,
                                       lambda x, y: taps.append((x, y)), lambda t: None)
        self.assertTrue(ok)
        self.assertEqual(taps, [floors.PANEL_CLOSE])

    def test_closed_panel_with_the_mine_hud_taps_once(self):
        closed = frame("floors/mine_after_floor_select_closed.png")
        taps = []
        ok = floors.close_floor_select(gray(self.open_img), lambda: closed,
                                       lambda x, y: taps.append((x, y)), lambda t: None)
        self.assertTrue(ok)
        self.assertEqual(taps, [floors.PANEL_CLOSE])

    def test_panel_still_open_taps_twice_then_gives_up(self):
        taps = []
        ok = floors.close_floor_select(gray(self.open_img), lambda: self.open_img,
                                       lambda x, y: taps.append((x, y)), lambda t: None)
        self.assertFalse(ok)
        self.assertEqual(taps, [floors.PANEL_CLOSE, floors.PANEL_CLOSE])


class PassiveMaxFloorTest(unittest.TestCase):
    """Owner 2026-12-09 21:50: no Floor Select opening for the deepest floor
    (FLOOR_PANEL_READ off); it follows the exact floors seen passively."""
    def setUp(self):
        isolate_temp(self, "econ-")
        scratch_state(self)
        econ.reset_after_prestige()
        self.addCleanup(econ.reset_after_prestige)
        for name, value in (("_max_floor", None), ("_world1_done", False), ("_climb_logged", False),
                            ("_floor_checked", 0.0)):
            p = mock.patch.object(floors, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_deepest_floor_follows_exact_floors(self):
        logs = []
        with mock.patch("features.run_tracker.snapshot", return_value={"run_s": 1200.0}), \
                mock.patch("features.metrics.record"):
            econ.note_floor(30)
            self.assertEqual(floors.sync_max_floor(logs.append), 30)
            self.assertFalse(floors._world1_done)
            econ.note_floor(43)
            econ.note_floor(41)                                   # a contract jump back up: still 43
            self.assertEqual(floors.sync_max_floor(logs.append), 43)
        self.assertTrue(floors._world1_done)
        self.assertTrue(any("World 1 floor 42 reached" in m for m in logs))

    def test_manage_autofire_does_not_open_floor_select(self):
        img = frame("floors/mine_after_floor_select_closed.png")
        with mock.patch.object(s, "FLOOR_PANEL_READ", False, create=True), \
                mock.patch.object(floors, "_read_max_floor") as read:
            floors.manage_autofire(lambda: img, lambda *a, **k: None, lambda t: None, lambda m: None)
        read.assert_not_called()
        with mock.patch.object(s, "FLOOR_PANEL_READ", True, create=True), \
                mock.patch.object(floors, "_read_max_floor", return_value=None) as read:
            self.assertEqual(floors.manage_autofire(lambda: img, lambda *a, **k: None, lambda t: None,
                                                    lambda m: None), "floor panel unreadable")
        read.assert_called_once()


class WorkflowWiringTest(unittest.TestCase):
    def walk(self, steps):
        for st in steps or []:
            yield st
            if st.get("type") == "if":
                for br in st.get("branches") or []:
                    yield from self.walk(br.get("steps"))
                yield from self.walk(st.get("else_steps"))

    def test_craft_and_buy_sells_before_crafting_and_buys_exp_gain(self):
        steps = cw._DEFAULT_WORKFLOWS["craft_and_buy"]["steps"]
        kinds = [st.get("type") for st in self.walk(steps)]
        self.assertLess(kinds.index("sell_surplus"), kinds.index("click_template", kinds.index("sell_surplus")))
        self.assertIn("exp_gain", kinds)

    def test_the_floor_actuator_alone_moves_the_miner(self):
        # Phase 4b (owner decision d): contracts_buy buys and completes, it
        # must not pull the miner off the claimed floor. contracts_delve keeps
        # its jump; the floor manager only queues it through the claim.
        buy = cw._DEFAULT_WORKFLOWS["contracts_buy"]["steps"]
        self.assertFalse([st for st in self.walk(buy)
                          if "contract_floor_btn" in (st.get("template") or "")])
        delve = cw._DEFAULT_WORKFLOWS["contracts_delve"]["steps"]
        self.assertTrue([st for st in self.walk(delve)
                         if "contract_floor_btn" in (st.get("template") or "")])
        steps = buy
        plan = [st for st in steps if st.get("type") == "if"
                and st["branches"][0]["condition"] == {"kind": "contract_plan_deep"}]
        rows = [st for st in self.walk(plan[0]["else_steps"]) if st.get("type") == "buy_rows"][0]["templates"]
        self.assertIn("ore_sell_price_tpl@7", rows)

    def test_prestige_transmuter_and_unlock_all(self):
        steps = list(self.walk(cw._DEFAULT_WORKFLOWS["prestige"]["steps"]))
        forced = [st for st in steps if st.get("type") == "exp_autofire"]
        self.assertEqual([st.get("bomb") for st in forced], ["before_prestige"])
        notes = [st.get("note") for st in steps]
        self.assertLess(notes.index("Unlock All"), notes.index("Sell All (arm: the button turns orange)"))

    def test_prestige_bomb_choice_per_preset(self):
        """Owner 2026-12-14: pets (and happybot, which extends it) prestige on
        Plenty; the prestige preset keeps the Transmuter; the switch off names
        no bomb, and an unknown choice falls back to the Transmuter."""
        from features.policy import strategy as st
        def before(name, **overrides):
            return st._record({"active": name, "overrides": {name: overrides}}).buy.before_prestige
        self.assertEqual(before("prestige"), ("transmuter",))
        self.assertEqual(before("pets"), ("plenty",))
        self.assertEqual(before("happybot"), ("plenty",))
        self.assertEqual(before("pets", **{"buy.prestige_transmuter": False}), ())
        self.assertEqual(before("prestige", **{"buy.prestige_bomb": "plenty"}), ("plenty",))
        self.assertEqual(before("deep"), ())
        flat = st._flat_for(st._record({"active": "pets", "overrides": {}}))
        self.assertEqual((flat["buy.prestige_transmuter"], flat["buy.prestige_bomb"]), (True, "plenty"))


class ContractPlanTest(unittest.TestCase):
    """settings CONTRACT_PLAN (owner 2026-12-11): the Contracts buy order (docs/CONTRACTS.md)."""
    C = "menu/this_prestige/contracts/"
    IMAGES = Path(__file__).resolve().parent.parent / "images" / "workflows"

    def plan_step(self):
        steps = cw._DEFAULT_WORKFLOWS["contracts_buy"]["steps"]
        found = [st for st in steps if st.get("type") == "if"
                 and [br["condition"] for br in st["branches"]] == [{"kind": "contract_plan_deep"},
                                                                     {"kind": "contract_plan_fight"}]]
        self.assertEqual(len(found), 1)
        return found[0]

    def passes(self, steps):
        """The buy_rows passes in run order, each as [(row, target)]; target None = bought up."""
        out = []
        for st in WorkflowWiringTest().walk(steps):
            if st.get("type") == "buy_rows":
                rows = []
                for entry in st["templates"].split(","):
                    name, _, target = entry.strip().partition("@")
                    self.assertTrue(name.startswith(self.C) and name.endswith("_tpl"), name)
                    self.assertTrue((self.IMAGES / (name + ".png")).is_file(), name)
                    rows.append((name[len(self.C):-len("_tpl")], target or None))
                out.append(rows)
        return out

    def test_prestige_order_is_unchanged(self):
        else_steps = self.plan_step()["else_steps"]
        self.assertEqual(self.passes(else_steps), [
            [("pickaxe_damage_per_contract", "unlock"), ("triple_craft_chance", "unlock"),
             # Owner 2026-12-26 "Put bomb recharge early ... where it would fit in
             # simple top to bottom order": 4th is already its on-screen slot, but
             # @unlock only took one level there; plain buys it up in place. Cap 7,
             # 248 points total, so Exp Gain below it waits ~248 points once.
             ("super_crit_chance", "unlock"), ("bomb_recharge_rate", None), ("exp_gain", None),
             ("crit_damage", "unlock"), ("pickaxe_damage", "unlock"), ("upgrade_bar_costs", "unlock"),
             ("prestige_point_gain", None), ("craft_10x_chance", "unlock"), ("bomb_damage_per_contract", "unlock"),
             ("ore_sell_price", "7"), ("vein_income", "unlock"), ("ultra_crit_chance", "unlock"),
             ("golden_floor", "unlock"), ("golden_vein_chance", "unlock"), ("super_star_spawn", "unlock"),
             ("base_game_speed", None)],
            # Owner 2026-12-26 "Add both. First ensure bomb recharged done and
            # sell ore maxed": ore sell is still capped in pass 1 (@7) and bought
            # up here, ahead of the two new rows. Bomb recharge is now bought up
            # in pass 1 too, so its entry here is a maxed-and-hidden no-op kept as
            # the safety net for a pass 1 that stopped early.
            # On-screen order, which buy_rows requires.
            [("bomb_recharge_rate", None), ("ore_sell_price", None),
             ("vein_income", None), ("golden_vein_chance", None),
             ("super_star_spawn", None), ("rainbow_floor_multi", None)],
            [("triple_craft_chance", None), ("craft_10x_chance", None)]])
        self.assertTrue(else_steps[0]["strict_order"])
        # Owner 2026-12-26 "the first locked message should be sufficient":
        # every contracts pass stops rather than scrolling past a locked badge.
        for st in (else_steps[0], self.only(else_steps[1]["branches"][0]["steps"], "buy_rows"),
                   self.only(else_steps[2]["branches"][0]["steps"], "buy_rows")):
            self.assertTrue(st["stop_below_locked"], st.get("note"))
        self.assertEqual(else_steps[1]["branches"][0]["condition"], {"kind": "last_step_ok"})
        pass2 = else_steps[1]["branches"][0]["steps"]
        # Located by type, not by index: the back-off below is step 0, and a
        # positional [1] broke when it was added (2026-12-26).
        self.assertTrue(self.only(pass2, "buy_rows")["strict_order"])
        # Owner 2026-12-26 "run once per 2m, unless buys are complete": reaching
        # pass 2 means pass 1 walked the whole list, so back off to 10 minutes.
        self.assertEqual(self.only(pass2, "defer")["seconds"], 600)
        self.assertEqual(else_steps[2]["branches"][0]["condition"], {"kind": "target_farming"})
        self.assertFalse(self.only(else_steps[2]["branches"][0]["steps"], "buy_rows")["strict_order"])

    def only(self, steps, kind):
        """The one step of `kind` in `steps`, so assertions survive insertions."""
        found = [st for st in steps if st.get("type") == kind]
        self.assertEqual(len(found), 1, f"{kind}: {len(found)}")
        return found[0]

    DEEP = [
        [("pickaxe_damage_per_contract", "unlock"), ("triple_craft_chance", None), ("super_crit_chance", None),
         ("bomb_recharge_rate", None), ("exp_gain", "unlock"), ("crit_damage", None), ("pickaxe_damage", None),
         ("upgrade_bar_costs", "unlock"), ("prestige_point_gain", "unlock"), ("craft_10x_chance", None),
         ("bomb_damage_per_contract", "unlock"), ("ore_sell_price", "unlock"), ("vein_income", None),
         ("ultra_crit_chance", "unlock"), ("golden_floor", "unlock"), ("golden_vein_chance", None)],     # D1+D2
        [("pickaxe_damage_per_contract", "2"), ("super_star_spawn", "unlock"), ("base_game_speed", "6"),
         ("rainbow_floor_multi", "3")],                                                                # D3-D6
        [("pickaxe_damage_per_contract", None), ("base_game_speed", "8")],                             # D7+D8
        [("golden_floor", "4"), ("rainbow_floor_multi", "5")],                                         # D9
        [("base_game_speed", None), ("rainbow_floor_multi", None)],                                    # D10 on
    ]
    ORDER = ("pickaxe_damage_per_contract", "triple_craft_chance", "super_crit_chance", "bomb_recharge_rate",
             "exp_gain", "crit_damage", "pickaxe_damage", "upgrade_bar_costs", "prestige_point_gain",
             "craft_10x_chance", "bomb_damage_per_contract", "ore_sell_price", "vein_income", "ultra_crit_chance",
             "golden_floor", "golden_vein_chance", "super_star_spawn", "base_game_speed", "rainbow_floor_multi")

    def check_gates(self, passes):
        """Screen order inside each pass, and every row above a pass's deepest row has a
        level by then (from an earlier pass, or an @unlock or a target in this one)."""
        leveled = set()
        for rows in passes:
            idx = [self.ORDER.index(name) for name, _ in rows]
            self.assertEqual(idx, sorted(set(idx)), rows)
            leveled |= {name for name, _ in rows}
            self.assertTrue(set(self.ORDER[:max(idx)]) <= leveled, rows)

    def test_deep_order_follows_build_2_with_the_grainbow_rows(self):
        deep = self.plan_step()["branches"][0]["steps"]
        self.assertEqual(self.passes(deep), self.DEEP)
        self.check_gates(self.DEEP)
        flat = [row for rows in self.DEEP for row in rows]
        # owner 2026-12-11: the Grainbow rows always (D6, D9), whatever the Grainbow farming switch
        for row in (("rainbow_floor_multi", "3"), ("rainbow_floor_multi", "5"), ("golden_floor", "4")):
            self.assertIn(row, flat)
        for name in ("exp_gain", "prestige_point_gain", "super_star_spawn", "upgrade_bar_costs", "ore_sell_price"):
            self.assertEqual({t for n, t in flat if n == name}, {"unlock"}, name)   # gate levels only
        self.assertEqual(deep[0]["type"], "buy_rows")       # follows the page's own scroll to the top
        for st in deep[1:]:                                   # each later pass waits for the one before
            self.assertEqual(st["branches"][0]["condition"], {"kind": "last_step_ok"})
            self.assertEqual([x["type"] for x in st["branches"][0]["steps"]], ["swipe", "buy_rows"])
        self.assertTrue(all(st["strict_order"] for st in WorkflowWiringTest().walk(deep)
                            if st.get("type") == "buy_rows"))

    def test_fight_order_has_no_prestige_rows_then_deep(self):
        fight = self.passes(self.plan_step()["branches"][1]["steps"])
        self.assertEqual(fight[:2], [
            [("pickaxe_damage_per_contract", "unlock"), ("triple_craft_chance", "unlock"), ("super_crit_chance", None),
             ("bomb_recharge_rate", "unlock"), ("exp_gain", "unlock"), ("crit_damage", None),
             ("pickaxe_damage", None)],                                                                # E3
            [("pickaxe_damage_per_contract", None), ("upgrade_bar_costs", "unlock"),
             ("prestige_point_gain", "unlock"), ("craft_10x_chance", "unlock"), ("bomb_damage_per_contract", None),
             ("ore_sell_price", "unlock"), ("vein_income", "unlock"), ("ultra_crit_chance", None)],     # E4-E6
        ])
        self.assertEqual(fight[2:], self.DEEP)
        self.check_gates(fight)
        for name in ("exp_gain", "prestige_point_gain"):    # no E1/E2: gate levels only
            self.assertEqual({t for rows in fight for n, t in rows if n == name}, {"unlock"}, name)

    def test_condition_follows_the_strategy(self):
        from features.policy import strategy as policy

        def record(plan):
            return policy.Strategy(buy=policy.Buy(contracts=plan))
        for value, deep, fight in (("prestige", False, False), ("deep", True, False), ("fight", False, True)):
            with mock.patch.object(policy, "current", lambda value=value: record(value)):
                self.assertEqual(workflows._eval_condition({"kind": "contract_plan_deep"}, {}, True, "false"),
                                 (deep, False))
                self.assertEqual(workflows._eval_condition({"kind": "contract_plan_fight"}, {}, True, "false"),
                                 (fight, False))

    def test_passes_chain_on_the_previous_pass(self):
        """A pass that stops (row locked or short of points) ends the plan for this run."""
        deep = self.plan_step()["branches"][0]["steps"]
        results = [True, True, False, True, True]       # the third pass stops
        ran = []

        def buy(step, wf):
            ran.append(step["note"])
            workflows._last_click_template_missed = not results.pop(0)
            return True
        with mock.patch.dict(workflows._STEP_EXECUTORS, {"buy_rows": buy, "swipe": lambda step, wf: True}):
            self.assertEqual(workflows._run_step_list("contracts_buy", {}, deep, 1, [True]), "ok")
        self.assertEqual(len(ran), 3, ran)
        self.assertTrue(ran[2].startswith("deep plan D7+D8"), ran)

    def test_the_setting_is_retired_and_the_strategy_owns_the_plan(self):
        from config import registry, settings_migration, validation
        self.assertIsNone(registry.by_key("CONTRACT_PLAN"))    # phase 6: gone
        self.assertFalse(hasattr(s, "CONTRACT_PLAN"))
        self.assertIn(("floors", "CONTRACT_PLAN"), settings_migration.RETIRED)
        self.assertEqual(strategies.CONTRACT_PLANS, ("prestige", "deep", "fight"))
        # The old section is salvaged on load; direct validation rejects it.
        with self.assertRaises(ValueError):
            validation.validate_settings({"floors": {"CONTRACT_PLAN": "deep"}})


class SellBarTargetsTest(unittest.TestCase):
    """Owner 2026-12-18: SELL_MODE "targets" keeps a targeted World 2 ore
    until its bars (Currencies panel) reach SELL_BAR_TARGETS."""
    def setUp(self):
        import config.app_state as state
        self.state = state
        saved = {k: getattr(state, k, None)
                 for k in ("currency_panel", "currency_panel_ts", "currency_panel_tab_ts", "currency_panel_last_error")}
        self.addCleanup(lambda: [setattr(state, k, v) for k, v in saved.items()])
        for key in ("SELL_MODE", "SELL_BAR_TARGETS"):
            patcher = mock.patch.object(s, key, getattr(s, key))
            patcher.start()
            self.addCleanup(patcher.stop)
        from features import targets
        # the listed ores belong to unfinished targets (owner 2026-12-19: only those entries count)
        self.needed = ["Lapis", "Quartz", "Glacialite", "Clamite"]
        patcher = mock.patch.object(targets, "bars_still_needed", side_effect=lambda: list(self.needed))
        patcher.start()
        self.addCleanup(patcher.stop)

    def panel(self, bars, age=10.0, now=1000.0):
        self.state.currency_panel = {"ores_w2": {slug: {"ore": 1.0, "bars": b} for slug, b in bars.items()}}
        self.state.currency_panel_ts = now - age
        self.state.currency_panel_tab_ts = {"ores_w2": now - age}
        self.state.currency_panel_last_error = ""

    def test_default_is_the_platinize_w2_checklist(self):
        from config import registry
        from features.policy import sell_targets
        self.assertEqual(s.SELL_MODE, "pass")
        targets = sell_targets.parse(registry.SELL_BAR_TARGETS_PLATINIZE)
        self.assertEqual(len(targets), 13)
        self.assertEqual(targets["lapis"], 3.6e12)
        self.assertEqual(targets["blood_onyx"], 8.55e9)     # the Volcano unlock (owner 2026-12-19)
        self.assertEqual(targets["pinguinus"], 3.08e12)
        self.assertNotIn("hailstone", targets)      # not a Platinize bar: sold

    def test_parse_rejects_world1_unknown_and_repeats(self):
        from features.policy import sell_targets
        self.assertEqual(sell_targets.parse(" Blood-Onyx = 1e3 ,"), {"blood_onyx": 1000.0})
        self.assertEqual(sell_targets.parse(""), {})
        for bad in ("tin=5", "lapis", "lapis=x", "lapis=-1", "lapis=1,Lapis=2", "lapis=inf"):
            with self.assertRaises(ValueError, msg=bad):
                sell_targets.parse(bad)

    def test_pass_mode_sells_every_candidate(self):
        s.SELL_MODE = "pass"
        self.assertEqual(econ.apply_bar_targets(["Lapis", "Quartz"]), (["Lapis", "Quartz"], []))

    def test_targets_mode_sells_untargeted_and_reached_keeps_the_rest(self):
        s.SELL_MODE = "targets"
        s.SELL_BAR_TARGETS = "lapis=100, quartz=100, glacialite=100"
        self.panel({"lapis": 150.0, "quartz": 99.0})      # glacialite not read
        sell, kept = econ.apply_bar_targets(["Lapis", "Quartz", "Glacialite", "Hailstone"], now=1000.0)
        self.assertEqual(sell, ["Lapis", "Hailstone"])
        self.assertEqual([ore for ore, _why in kept], ["Quartz", "Glacialite"])

    def test_stale_or_missing_counts_keep_targeted_ores(self):
        s.SELL_MODE = "targets"
        s.SELL_BAR_TARGETS = "lapis=100"
        self.panel({"lapis": 500.0}, age=econ.BAR_COUNTS_MAX_AGE_S + 1)
        self.assertEqual(econ.apply_bar_targets(["Lapis", "Hailstone"], now=1000.0)[0], ["Hailstone"])
        self.state.currency_panel, self.state.currency_panel_ts, self.state.currency_panel_tab_ts = None, 0.0, {}
        self.assertEqual(econ.apply_bar_targets(["Lapis"], now=1000.0)[0], [])
        # a failed read in this pass: the earlier, still young count is not used
        self.panel({"lapis": 500.0})
        self.state.currency_panel_last_error = "not on the mine (main_menu)"
        self.assertEqual(econ.apply_bar_targets(["Lapis", "Hailstone"], now=1000.0)[0], ["Hailstone"])

    def test_entries_without_an_unfinished_target_are_ignored(self):
        # Owner 2026-12-19: the list respects the known targets. Sandcasium's target
        # (Platinize 8) is done, so its entry no longer keeps the ore.
        s.SELL_MODE = "targets"
        s.SELL_BAR_TARGETS = "lapis=100, sandcasium=100"
        self.panel({"lapis": 50.0, "sandcasium": 50.0})
        self.assertEqual(econ.active_bar_targets(), ({"lapis": 100.0}, ["sandcasium"]))
        sell, kept = econ.apply_bar_targets(["Lapis", "Sandcasium"], now=1000.0)
        self.assertEqual(sell, ["Sandcasium"])
        self.assertEqual([o for o, _ in kept], ["Lapis"])

    def test_target_holds_sell_only_the_excess_above_the_list(self):
        s.SELL_MODE = "targets"
        s.SELL_BAR_TARGETS = "lapis=100, quartz=100"
        self.panel({"lapis": 150.0, "quartz": 99.0})       # glacialite (needed, unlisted) not read
        sell, kept = econ.apply_target_holds(["Lapis", "Quartz", "Glacialite", "Hailstone"], now=1000.0)
        self.assertEqual(sell, ["Lapis", "Hailstone"])
        self.assertEqual([o for o, _ in kept], ["Quartz", "Glacialite"])
        self.assertIn("99 < 100", kept[0][1])
        # an unread count keeps a listed target ore
        self.panel({"quartz": 500.0}, age=econ.BAR_COUNTS_MAX_AGE_S + 1)
        self.assertEqual(econ.apply_target_holds(["Quartz"], now=1000.0)[0], [])
        # "pass" mode: a target's ore is kept whatever the list says
        s.SELL_MODE = "pass"
        self.panel({"lapis": 150.0})
        self.assertEqual(econ.apply_target_holds(["Lapis"], now=1000.0)[0], [])

    def test_unreadable_target_list_keeps_every_entry(self):
        s.SELL_MODE = "targets"
        s.SELL_BAR_TARGETS = "sandcasium=100"
        self.needed = None
        from features import targets
        with mock.patch.object(targets, "bars_still_needed", return_value=None):
            self.assertEqual(econ.active_bar_targets(), ({"sandcasium": 100.0}, []))
            self.assertEqual(econ.apply_target_holds(["Sandcasium"])[0], [])

    def test_unreadable_targets_sell_nothing(self):
        s.SELL_MODE = "targets"
        s.SELL_BAR_TARGETS = "tin=5"
        self.assertEqual(econ.apply_bar_targets(["Hailstone"])[0], [])

    def test_step_unlocks_only_the_filtered_ores(self):
        s.SELL_MODE = "targets"
        s.SELL_BAR_TARGETS = "clamite=1e12"            # Clamite below target, Frostbite untargeted
        frames = [frame("sell/w2_rows_sandcasium_locked.png"),   # lock all
                  frame("sell/w2_rows_all_locked.png"),          # quick jump button
                  frame("sell/after_quick_jump_w2.png"),         # page 1 (Clamite visible, kept)
                  frame("sell/w2_rows_all_unlocked.png"),        # page 2: Frostbite
                  frame("sell/w2_rows_all_unlocked.png"),        # gold before, Sell All arm
                  frame("sell/w2_rows_all_unlocked.png"),        # confirm
                  frame("sell/w2_rows_all_unlocked.png")]        # gold after
        taps, seen = [], []
        with mock.patch.object(econ, "surplus_for_pass", return_value=["Clamite", "Frostbite"]), \
                mock.patch.object(econ, "world2_bars", return_value=5.0), \
                mock.patch.object(workflows, "get_screen", side_effect=[(f, 900, 1600) for f in frames]), \
                mock.patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(workflows, "scroll", return_value=True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_log_step", side_effect=lambda m, wf: seen.append(m)), \
                mock.patch("features.metrics.record"):
            self.assertTrue(workflows._step_sell_surplus({}, {}))
        self.assertTrue(any("kept for targets: Clamite" in m for m in seen), seen)
        self.assertAlmostEqual(taps[0][0], 167, delta=5)                    # Lock All
        self.assertAlmostEqual(taps[1][0], 538, delta=5)                    # quick jump World 2
        unlocks = [tp for tp in taps[2:] if tp[0] == 80]
        self.assertEqual(len(unlocks), 1, taps)                             # Frostbite only
        self.assertAlmostEqual(unlocks[0][1], 1185 + workflows._SELL_LOCK_DY, delta=3)
        self.assertFalse(any(abs(tp[1] - (975 + workflows._SELL_LOCK_DY)) < 10 for tp in unlocks))  # not Clamite
        self.assertEqual(len(taps), 5)                                      # + Sell All arm and confirm

    def test_craft_and_buy_reads_the_w2_bars_before_selling(self):
        steps = cw._DEFAULT_WORKFLOWS["craft_and_buy"]["steps"]
        kinds = [(st.get("type"), st.get("tabs")) for st in WorkflowWiringTest().walk(steps)]
        self.assertLess(kinds.index(("read_currency_panel", "ores_w2")), kinds.index(("sell_surplus", None)))
        s.SELL_MODE = "targets"
        self.assertTrue(workflows._eval_condition({"kind": "sell_targets_on"}, {}, True, "false")[0])
        s.SELL_MODE = "pass"
        self.assertFalse(workflows._eval_condition({"kind": "sell_targets_on"}, {}, True, "false")[0])

    def test_settings_validate(self):
        from config import validation
        validation.validate_settings({"selling": {"SELL_MODE": "targets", "SELL_BAR_TARGETS": "cyrogem=2e12"}})
        for bad in ({"SELL_MODE": "all"}, {"SELL_BAR_TARGETS": "copper=1"}):
            with self.assertRaises(ValueError):
                validation.validate_settings({"selling": bad})


if __name__ == "__main__":
    unittest.main()


class SaleKeepsTargetOresTest(unittest.TestCase):
    """Owner 2026-12-18: the Craft + Buy sale never sells an ore whose bar an
    unfinished upgrade target still needs (econ.apply_target_holds)."""

    QUEUE = (make_cfg(name="A", page="upgrades", level=10, costs=["Cyrogem"]),
             make_cfg(name="B", page="upgrades", level=5, costs=["Pinnaclite"]),
             make_cfg(name="D", page="construct_platinize", costs=["Cloud veins", "Blood-Onyx", "gems"]))

    def run_holds(self, ores, levels):
        from features import targets
        with queue_patch(*self.QUEUE), \
                mock.patch.object(targets, "level_read", side_effect=lambda n: levels.get(n)), \
                mock.patch.object(targets, "level_of", return_value=0):
            return econ.apply_target_holds(ores)

    def test_unfinished_targets_keep_their_ore(self):
        sell, kept = self.run_holds(["Infernite", "Blood-Onyx", "Cyrogem", "Pinnaclite", "Hailstone"],
                                    {"A": 4, "B": None})
        self.assertEqual(sell, ["Infernite", "Hailstone"])          # neither is a target's bar
        self.assertEqual([o for o, _ in kept], ["Blood-Onyx", "Cyrogem", "Pinnaclite"])

    def test_a_done_target_releases_its_ore(self):
        sell, _ = self.run_holds(["Cyrogem", "Pinnaclite"], {"A": 10, "B": 5})
        self.assertEqual(sell, ["Cyrogem", "Pinnaclite"])

    def test_unreadable_workflows_keep_everything(self):
        from features import targets
        with mock.patch.object(targets, "bars_still_needed", return_value=None):
            self.assertEqual(econ.apply_target_holds(["Lapis"])[0], [])


class SaleSkipsEmptyRowsTest(unittest.TestCase):
    """Owner 2026-12-18: a row with 0 ore is left locked (no unlock tap)."""

    def setUp(self):
        import config.app_state as state
        self.state = state
        saved = {k: getattr(state, k, None)
                 for k in ("currency_panel", "currency_panel_ts", "currency_panel_tab_ts", "currency_panel_last_error")}
        self.addCleanup(lambda: [setattr(state, k, v) for k, v in saved.items()])

    def panel(self, ores, age=10.0, now=1000.0, error=""):
        self.state.currency_panel = {"ores_w2": {k: {"ore": v, "bars": 1.0} for k, v in ores.items()}}
        self.state.currency_panel_ts = now - age
        self.state.currency_panel_tab_ts = {"ores_w2": now - age}
        self.state.currency_panel_last_error = error

    def test_zero_ore_rows_are_skipped_unread_kept(self):
        self.panel({"lapis": 0.0, "quartz": 5.0, "blood_onyx": 0.0})
        self.assertEqual(econ.drop_empty(["Lapis", "Quartz", "Blood-Onyx", "Hailstone"], now=1000.0),
                         (["Quartz", "Hailstone"], ["Lapis", "Blood-Onyx"]))

    def test_a_stale_or_failed_read_skips_nothing(self):
        self.panel({"lapis": 0.0}, age=500.0)
        self.assertEqual(econ.drop_empty(["Lapis"], now=1000.0), (["Lapis"], []))
        self.panel({"lapis": 0.0}, error="scan failed")
        self.assertEqual(econ.drop_empty(["Lapis"], now=1000.0), (["Lapis"], []))
