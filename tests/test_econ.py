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

import config.settings as s
from config import config_workflows as cw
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


class EconStateTest(unittest.TestCase):
    def setUp(self):
        self.state_file = scratch_state(self)
        econ.reset_after_prestige()
        self.addCleanup(econ.reset_after_prestige)
        patcher = mock.patch.object(floors, "_max_floor", None)
        patcher.start()
        self.addCleanup(patcher.stop)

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
        self.assertEqual(wf["interval_s"], 120)
        self.assertEqual(wf["steps"][0]["branches"][0]["steps"][0]["target"], "craft_and_buy")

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

    def test_prestige_buys_upgrades_first_in_pets_mode_only(self):
        steps = cw.WORKFLOWS["prestige"]["steps"]
        kinds = [st.get("note", "") for st in steps]
        pets = next(i for i, st in enumerate(steps) if st.get("type") == "if"
                    and st["branches"][0]["condition"] == {"kind": "pets_mode"})
        sell = kinds.index("Sell tile")
        self.assertLess(pets, sell)
        inner = steps[pets]["branches"][0]["steps"]
        self.assertEqual([st.get("label") for st in inner if st.get("type") == "read_metrics"],
                         ["before_prestige_buy", "after_prestige_buy"])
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


class AutofireOverrideTest(unittest.TestCase):
    def setUp(self):
        scratch_state(self)
        econ.reset_after_prestige()
        self.addCleanup(econ.reset_after_prestige)
        for name, value in (("_max_floor", 50), ("_last_early", {"plenty": 900, "transmuter": 900})):
            p = mock.patch.object(floors, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.log = []

    def override(self, want, vein=False, farming=None, resource_bombs=True):
        return floors.econ_override(want, vein, farming, resource_bombs, self.log.append)

    def test_one_record_decides_the_gate_its_log_and_the_transmuter(self):
        """A preset switch inside one decision must not mix two records
        (CR F4): the record read first also supplies the Transmuter."""
        base = strategy.current()
        calls = []
        armed = dataclasses.replace(
            base, buy=dataclasses.replace(base.buy, before_prestige=("transmuter",)))
        plain = dataclasses.replace(
            base, buy=dataclasses.replace(base.buy, before_prestige=()))

        def record():
            calls.append(1)
            return armed if len(calls) == 1 else plain

        with mock.patch.object(strategy, "current", record), \
                mock.patch.object(econ, "exp_gain_ready", return_value=False), \
                mock.patch.object(econ, "in_world2", return_value=False), \
                mock.patch.object(floors, "_exp_held_logged", 0.0):
            want = self.override("exp")
        self.assertEqual(len(calls), 1)
        self.assertEqual(want, "transmuter")

    def test_exp_held_until_exp_gain_target(self):
        with mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            self.assertEqual(self.override("exp"), "plenty")          # World 2: Plenty while held
            self.assertEqual(self.override("exp", vein=True), "veinmorph")
            self.assertEqual(self.override("exp", resource_bombs=False), "off")
            self.assertEqual(self.override("exp", farming=18), "exp")    # targets keep their bombs
            econ.note_exp_gain(24)
            self.assertEqual(self.override("exp"), "exp")
        with mock.patch.object(s, "EXP_GAIN_TARGET", 0, create=True):
            econ.reset_after_prestige()
            self.assertEqual(self.override("exp"), "exp")

    def test_low_resource_bomb_swaps_to_the_other_in_excess(self):
        # owner 2026-12-09 20:15: Transmuter 1294 (below 1500) went off while Plenty had 2311
        with mock.patch.object(s, "BOMB_EXCESS", 1500, create=True), \
                mock.patch.object(s, "BOMB_EXCESS_RANGE", 100, create=True), \
                mock.patch.object(floors, "_applied", "transmuter"):
            floors._last_early = {"plenty": 2311, "transmuter": 1294}
            swap = lambda want, **k: floors.early_swap(want, k.get("parked", False), k.get("saving", ""), None,
                                                       True, floors.EXCESS)
            self.assertEqual(swap("off"), "plenty")
            self.assertEqual(swap("early"), "plenty")
            self.assertEqual(swap("off", parked=True), "off")              # parked on a star floor: off
            self.assertEqual(swap("off", saving="target x"), "off")        # a target saves them
            floors._last_early = {"plenty": 1200, "transmuter": 1294}
            self.assertEqual(swap("off"), "off")                           # neither in excess
            floors._last_early = {"plenty": 2311, "transmuter": 1450}
            self.assertEqual(swap("early"), "early")                       # still within its range

    def test_plenty_on_world2_while_exp_is_held(self):
        with mock.patch.object(s, "EXP_GAIN_TARGET", 24, create=True):
            floors._max_floor = 45
            floors._last_early = {"plenty": 2311, "transmuter": 1300}
            self.assertEqual(self.override("off"), "plenty")
            self.assertEqual(self.override("early"), "plenty")
            self.assertEqual(self.override("transmuter"), "plenty")
            self.assertEqual(self.override("exp", vein=True), "veinmorph")     # never over the Veinmorpher
            floors._last_early = {"plenty": 299, "transmuter": 1300}
            self.assertEqual(self.override("off"), "off")                        # below 300: empty
            floors._last_early = {"plenty": 2311, "transmuter": 1300}
            econ.note_exp_gain(24)
            self.assertEqual(self.override("off"), "off")                        # Exp Gain done: normal rules
            econ.reset_after_prestige()
            floors._max_floor = 30
            self.assertEqual(self.override("off"), "off")                        # World 1: unchanged

    def test_star_floor_parking_uses_the_veinmorpher(self):
        # owner 2026-12-09 21:00: star chase to floor 34 kept the Exp Bomb firing
        with mock.patch.object(floors, "climb_floor", return_value=54), \
                mock.patch.object(floors, "prestige_runs", return_value=True), \
                mock.patch.object(floors, "_last_vein", 400):
            with mock.patch.object(floors, "_parked_floor", 34):
                self.assertEqual(floors.star_park_bomb("exp", True, None), "veinmorph")
                self.assertEqual(floors.star_park_bomb("off", True, None), "veinmorph")
                self.assertEqual(floors.star_park_bomb("exp", False, None), "exp")      # not parked
                self.assertEqual(floors.star_park_bomb("exp", True, 18), "exp")         # target farming
            with mock.patch.object(floors, "_parked_floor", 54):
                self.assertEqual(floors.star_park_bomb("exp", True, None), "exp")       # the deep hold
            with mock.patch.object(floors, "_parked_floor", 34), mock.patch.object(floors, "_last_vein", 0):
                self.assertEqual(floors.star_park_bomb("exp", True, None), "off")       # no vein charges

    def test_deep_run_star_floor_burns_excess_first(self):
        # Owner 2026-12-11 (architecture review (h), "Confirm"): on a deep-run star
        # floor the deep order holds, not "the Veinmorpher whenever it has charges".
        with mock.patch.object(floors, "climb_floor", return_value=60), \
                mock.patch.object(floors, "excess", return_value=(2000, 100)), \
                mock.patch.object(floors, "_parked_floor", 59), \
                mock.patch.object(floors, "_applied", "veinmorph"), \
                mock.patch.object(floors, "_last_exp_count", 2670), \
                mock.patch.object(floors, "_last_vein", 1500), \
                mock.patch.object(floors, "_last_early", {"transmuter": 2500, "plenty": 2250}):
            with mock.patch.object(floors, "prestige_runs", return_value=False):
                self.assertEqual(floors.star_park_bomb("veinmorph", True, None), "transmuter")
                with mock.patch.object(floors, "_last_early", {"transmuter": 900, "plenty": 800}), \
                        mock.patch.object(floors, "_last_exp_count", 900):
                    self.assertEqual(floors.star_park_bomb("off", True, None), "veinmorph")   # none in excess
                with mock.patch.object(floors, "_last_vein", 2100):
                    self.assertEqual(floors.star_park_bomb("transmuter", True, None), "veinmorph")
            with mock.patch.object(floors, "prestige_runs", return_value=True):
                self.assertEqual(floors.star_park_bomb("transmuter", True, None), "veinmorph")  # prestige: as before

    def test_transmuter_kept_on_world1_floors(self):
        with mock.patch.object(s, "PRESTIGE_TRANSMUTER", True, create=True), \
                mock.patch.object(s, "EXP_GAIN_TARGET", 0, create=True):
            floors._max_floor = 12
            self.assertEqual(self.override("early"), "transmuter")
            self.assertEqual(self.override("off"), "transmuter")
            self.assertEqual(self.override("veinmorph"), "veinmorph")
            floors._last_early = {"plenty": 900, "transmuter": 0}
            self.assertEqual(self.override("early"), "early")             # empty: the other stock
            floors._last_early = {"plenty": 900, "transmuter": 900}
            floors._max_floor = 43
            self.assertEqual(self.override("early"), "early")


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


class PassiveMaxFloorTest(unittest.TestCase):
    """Owner 2026-12-09 21:50: no Floor Select opening for the deepest floor
    (FLOOR_PANEL_READ off); it follows the exact floors seen passively."""
    def setUp(self):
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
        self.assertEqual([st.get("bomb") for st in forced], ["transmuter"])
        notes = [st.get("note") for st in steps]
        self.assertLess(notes.index("Unlock All"), notes.index("Sell All (arm: the button turns orange)"))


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
             ("super_crit_chance", "unlock"), ("bomb_recharge_rate", "unlock"), ("exp_gain", None),
             ("crit_damage", "unlock"), ("pickaxe_damage", "unlock"), ("upgrade_bar_costs", "unlock"),
             ("prestige_point_gain", None), ("craft_10x_chance", "unlock"), ("bomb_damage_per_contract", "unlock"),
             ("ore_sell_price", "7"), ("vein_income", "unlock"), ("ultra_crit_chance", "unlock"),
             ("golden_floor", "unlock"), ("golden_vein_chance", "unlock"), ("super_star_spawn", "unlock"),
             ("base_game_speed", None)],
            [("vein_income", None), ("golden_vein_chance", None)],
            [("triple_craft_chance", None), ("craft_10x_chance", None)]])
        self.assertTrue(else_steps[0]["strict_order"])
        self.assertEqual(else_steps[1]["branches"][0]["condition"], {"kind": "last_step_ok"})
        self.assertTrue(else_steps[1]["branches"][0]["steps"][1]["strict_order"])
        self.assertEqual(else_steps[2]["branches"][0]["condition"], {"kind": "target_farming"})
        self.assertFalse(else_steps[2]["branches"][0]["steps"][1]["strict_order"])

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
        from config import registry, validation
        setting = registry.by_key("CONTRACT_PLAN")
        self.assertEqual((setting.section, setting.kind, setting.default, setting.choices),
                         ("floors", "choice", "prestige", ("prestige", "deep", "fight")))
        self.assertIn("CONTRACT_PLAN", registry.LIVE_KEYS)
        self.assertTrue(setting.retired)                       # phase 2: set on the Strategy card
        self.assertNotIn(("CONTRACT_PLAN", "Contract plan"), registry.QUICK)
        self.assertEqual(s.CONTRACT_PLAN, "prestige")
        validation.validate_settings({"floors": {"CONTRACT_PLAN": "deep"}})
        for bad in ("resources", "", 1, None):
            with self.assertRaises(ValueError):
                validation.validate_settings({"floors": {"CONTRACT_PLAN": bad}})


if __name__ == "__main__":
    unittest.main()
