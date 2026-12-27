"""BOMB_DESTRUCT_ON and the raised BOMB_DESTRUCT_FLOOR (owner 2026-12-27).

"Raise the level at which megabomb is used in preference to plenty up to floor
90. Also make that accessible on the UI as both a toggle and a variable."

Two numbers come out of one setting and they must not be confused:
`floors.destruct_floor()` is where Mega / Infinity replace the resource bombs
and answers DESTRUCT_OFF while the switch is off; `floors.deep_floor()` is
where the deep part of a run begins and the switch does not move it. Pure
except for the registry and the two helpers: no store, no ADB, no game.
"""
import unittest
from unittest import mock

from config import registry
from features import beliefs, floors
from features.policy import facts, mine_holds
from tests.test_policy_autofire import make, run


def cfg_floors(**over):
    config = {"grainbow_pause_mode": "grainbow", "farm_pulse": False,
              "destruct_floor": 90, "deep_floor": 90, "grainbow_max_floor": 30,
              "mine_holds": True, "mine_holds_min_floor": 0}
    config.update(over)
    return config


def hold_facts(floor, **over):
    return facts.live(floor=floor, exact=True, applied=None, hunting=False, crit=None,
                      paused=False, golden_clear=False, plenty_firing=None, strategy={},
                      cfg=cfg_floors(**over), away=False, hold_mode="off")


class TheSettings(unittest.TestCase):
    def test_the_floor_default_is_90(self):
        setting = {s.key: s for s in registry.SETTINGS}["BOMB_DESTRUCT_FLOOR"]
        self.assertEqual(setting.default, 90)

    def test_both_are_live_and_on_the_run_settings_card(self):
        # The owner asked for the UI, and "Run settings" (QUICK) is the Home
        # card. A quick key must also be live, which check_unique() enforces:
        # a restart-required toggle on the Home card would lie about applying.
        by_key = {s.key: s for s in registry.SETTINGS}
        for key, kind in (("BOMB_DESTRUCT_ON", "bool"), ("BOMB_DESTRUCT_FLOOR", "int")):
            setting = by_key[key]
            self.assertEqual(setting.kind, kind, key)
            self.assertTrue(setting.quick, f"{key} is not on the Run settings card")
            self.assertFalse(setting.restart_required, f"{key} is not live")
        registry.check_unique()


class TheTwoFloors(unittest.TestCase):
    def test_the_switch_on_gives_the_floor_itself(self):
        with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", True), \
             mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 90):
            self.assertEqual(floors.destruct_floor(), 90)
            self.assertEqual(floors.deep_floor(), 90)

    def test_the_switch_off_pushes_the_destruct_floor_out_of_reach(self):
        with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", False), \
             mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 90):
            self.assertEqual(floors.destruct_floor(), floors.DESTRUCT_OFF)
            # deeper than the setting's own ceiling, so no floor a user can
            # configure, and no floor the game has, ever reaches it
            self.assertGreater(floors.DESTRUCT_OFF,
                               {s.key: s for s in registry.SETTINGS}["BOMB_DESTRUCT_FLOOR"].max)

    def test_the_switch_does_not_move_where_deep_begins(self):
        # The transition back matters as much as the state: the switch is
        # about which bomb depth prefers, and nothing else.
        for on in (True, False):
            with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", on), \
                 mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 90):
                self.assertEqual(floors.deep_floor(), 90, f"BOMB_DESTRUCT_ON={on}")

    def test_the_switch_back_on_restores_the_floor(self):
        with mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 90):
            with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", False):
                self.assertEqual(floors.destruct_floor(), floors.DESTRUCT_OFF)
            with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", True):
                self.assertEqual(floors.destruct_floor(), 90)


class TheBombPreference(unittest.TestCase):
    def test_mega_takes_over_at_90_and_not_at_89(self):
        b = make(floor=90, applied="off", mega=100, infinity=50, cfg={"destruct_floor": 90})
        self.assertEqual(run(b)[0], "mega")
        b = make(floor=89, applied="off", mega=100, infinity=50, cfg={"destruct_floor": 90})
        self.assertNotEqual(run(b)[0], "mega")

    def test_floor_64_now_keeps_the_resource_bomb(self):
        # The point of the change: floor 64 used to be past the destruct floor
        # (60) and switched to Mega. At 90 it does not.
        b = make(floor=64, applied="off", mega=100, infinity=50, plenty=700,
                 cfg={"destruct_floor": 90})
        self.assertNotEqual(run(b)[0], "mega")

    def test_the_switch_off_keeps_the_resource_bomb_however_deep(self):
        deep_cfg = {"destruct_floor": floors.DESTRUCT_OFF, "deep_floor": 90}
        b = make(floor=150, applied="off", mega=100, infinity=50, plenty=700,
                 cfg=deep_cfg)
        self.assertNotEqual(run(b)[0], "mega")
        self.assertNotEqual(run(b)[0], "infinity")


class TheDeepFloorConsumers(unittest.TestCase):
    def test_mine_holds_still_start_on_the_deep_floor_with_the_switch_off(self):
        # The sentinel must not leak: holds are keyed to where deep begins,
        # which the switch does not move.
        off = {"destruct_floor": floors.DESTRUCT_OFF}
        self.assertTrue(mine_holds.allowed(hold_facts(95, **off)))
        self.assertTrue(mine_holds.allowed(hold_facts(90, **off)))
        self.assertFalse(mine_holds.allowed(hold_facts(89, **off)))

    def test_mine_holds_follow_the_floor_with_the_switch_on(self):
        self.assertTrue(mine_holds.allowed(hold_facts(90)))
        self.assertFalse(mine_holds.allowed(hold_facts(89)))

    def test_an_explicit_min_floor_still_wins(self):
        rows = {"mine_holds_min_floor": 55, "destruct_floor": floors.DESTRUCT_OFF}
        self.assertTrue(mine_holds.allowed(hold_facts(55, **rows)))
        self.assertFalse(mine_holds.allowed(hold_facts(54, **rows)))


class TheFactsAndTheBeliefs(unittest.TestCase):
    def test_a_cfg_written_before_the_switch_keeps_its_old_meaning(self):
        # 60, not 90: a fixture where the two numbers agree cannot tell the
        # fallback from a hard-coded default, which is how the first version of
        # this test let a mutant through.
        f = hold_facts(95, destruct_floor=60)
        del f.cfg["deep_floor"]
        self.assertEqual(f.deep_floor, 60)
        self.assertEqual(f.deep_floor, f.destruct_floor)

    def test_the_beliefs_carry_both_numbers(self):
        with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", False), \
             mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 90):
            cfg = beliefs.config_belief().value
        self.assertEqual(cfg["destruct_floor"], floors.DESTRUCT_OFF)
        self.assertEqual(cfg["deep_floor"], 90)

    def test_the_table_cfg_carries_both_numbers(self):
        # CodeRabbit on PR #244: `floors._table_cfg` passed destruct_floor and
        # not deep_floor, so `facts.deep_floor` fell back to the sentinel while
        # the switch was off. That cfg builds `state.mine_holds_allowed` on
        # every floor check (features/floors.py, the panel branch), so turning
        # the bomb preference off also turned the mine holds off on every
        # floor -- which features/policy/mine_holds.py says must not happen.
        # 77, not 90: a fixture where the two numbers agree cannot tell the
        # fallback from a hard-coded default.
        with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", False), \
             mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 77), \
             mock.patch.object(floors.s, "MINE_HOLDS", "on"), \
             mock.patch.object(floors.s, "MINE_HOLDS_MIN_FLOOR", 0):
            cfg = floors._table_cfg()
            self.assertEqual(cfg["destruct_floor"], floors.DESTRUCT_OFF)
            self.assertEqual(cfg["deep_floor"], 77)
            # and the consumer that reads it keeps its threshold
            self.assertTrue(mine_holds.allowed(hold_facts(77, **cfg)))
            self.assertFalse(mine_holds.allowed(hold_facts(76, **cfg)))

    def test_the_table_cfg_and_the_beliefs_agree_on_both_numbers(self):
        for on in (True, False):
            with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", on), \
                 mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 77):
                table, belief = floors._table_cfg(), beliefs.config_belief().value
                for key in ("destruct_floor", "deep_floor"):
                    self.assertEqual(table[key], belief[key], f"{key} BOMB_DESTRUCT_ON={on}")

    def test_the_beliefs_agree_with_the_helpers_when_the_switch_is_on(self):
        with mock.patch.object(floors.s, "BOMB_DESTRUCT_ON", True), \
             mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 90):
            cfg = beliefs.config_belief().value
            self.assertEqual(cfg["destruct_floor"], floors.destruct_floor())
            self.assertEqual(cfg["deep_floor"], floors.deep_floor())


if __name__ == "__main__":
    unittest.main()
