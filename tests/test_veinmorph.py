"""What the Veinmorpher Bomb and the star zone preference still need from the
floor code: the bomb panel reads, the star zone preference, the floor priority
of the modes that used to ask for a Veinmorpher excess, the target that yields
its floor to a star buff, and the contract hold's waiters. Which bomb fires is
the combo rows' business (tests/test_combos.py)."""
import os
import time
import unittest
from unittest import mock

from tests import legacy_modes

import cv2

import config.settings as s
from features import bomb_policy as bp
from features import floors
from features import floor_slot
from features import floor_buffs
from tests.target_helpers import make_cfg, queue_patch

PANEL = os.path.join(os.path.dirname(__file__), "data", "bombs", "panel_veinmorpher_1740.png")


class PanelTest(unittest.TestCase):
    def test_count_read_only_with_the_icon_at_its_slot(self):
        img = cv2.imread(PANEL)
        self.assertEqual(floor_slot.vein_count(img), 1740)
        moved = img.copy()
        moved[1081:1171, 541:641] = img[1181:1271, 541:641]     # Infinity's tile in its place
        self.assertIsNone(floor_slot.vein_count(moved))

    def test_slot_templates_do_not_take_the_veinmorpher_for_another_bomb(self):
        g = cv2.cvtColor(cv2.imread(PANEL), cv2.COLOR_BGR2GRAY)
        tile = g[1081:1171, 541:641]
        scores = {n: floors._found(g, t, (541, 1081, 641, 1171), 0.0)["score"]
                  for n, t in floor_slot.AF_SLOT.items()}
        self.assertEqual(max(scores, key=scores.get), "veinmorph")
        self.assertTrue(all(v < floor_slot.AF_SLOT_THR for n, v in scores.items() if n != "veinmorph"), scores)
        self.assertEqual(tile.shape, (90, 100))

    def test_live_auto_fire_slot_reads_veinmorph(self):
        img = cv2.imread(os.path.join(os.path.dirname(__file__), "data", "bombs", "autofire_slot_veinmorph_on.png"))
        self.assertEqual(floor_slot.slot_bomb(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)), "veinmorph")


class FloorPriorityTest(unittest.TestCase):
    """`floors.climbs_first` and `floors.park_follows` replace the old
    active_priority (S3b): `veinmorph` and `delve_stars` are plain star
    following (the park follows a buff), whatever the Veinmorpher stock or
    Deep Delve say; `pets` and `happybot` climb first; every other mode is
    itself."""

    def flags(self, setting, count=None, delve=False):
        record = legacy_modes.record(setting)
        with mock.patch.object(floors.policy, "current", return_value=record), \
                mock.patch.object(floors.S, "_last_vein", count), \
                mock.patch.object(floors, "delve_on", return_value=delve), \
                mock.patch.object(floors.S, "_delve_live", delve):
            return floors.climbs_first(), floors.park_follows()

    def test_veinmorph_and_delve_stars_follow_stars(self):
        for setting in ("veinmorph", "delve_stars"):
            for count in (None, 0, 947, 1050, 5000):
                for delve in (False, True):
                    self.assertEqual(self.flags(setting, count, delve), (False, True),
                                     (setting, count, delve))

    def test_the_other_modes(self):
        for setting, want in (("pets", (True, False)), ("happybot", (True, False)),
                              ("progression", (True, False)), ("stars", (False, True)),
                              ("contracts", (False, False)), ("leveling", (False, False)),
                              ("platinize", (False, True))):
            for count in (10, 5000):
                self.assertEqual(self.flags(setting, count), want, (setting, count))


class TargetYieldTest(unittest.TestCase):
    """Owner 2026-12-12: a star buff takes the floor from a target in every
    floor mode; the target stays armed and keeps holding the prestige back."""

    def test_target_yields_its_floor(self):
        from features import targets
        import config.app_state as state
        state.target_hold, state.target_floor = "Unlock Jungle Zone Veins", 62
        logs = []
        with mock.patch.object(floors, "target_yield", return_value="the star buff is on"), \
                mock.patch.object(targets, "level_of", return_value=0), \
                mock.patch.object(targets, "_armed_saved", return_value="Unlock Jungle Zone Veins"), \
                mock.patch.object(targets, "_set_armed_saved"), \
                mock.patch.object(targets, "_set_saved"):
            res = targets.tick(lambda: None, None, None, logs.append,
                               make_cfg(name="Unlock Jungle Zone Veins"))
            self.assertEqual(targets.armed_name(), "Unlock Jungle Zone Veins")   # still armed: prestige held
        self.assertIn("star buff", res)
        self.assertEqual((state.target_hold, state.target_floor), ("", None))
        self.assertTrue(any("star floors first" in m for m in logs))

    def test_yielded_target_still_blocks_prestige(self):
        """Coordinator 2026-12-12: the prestige hold follows "armed and
        unfinished", not "holds the floor"; it frees on completion or when the
        step is disabled."""
        from features import targets, workflows
        import config.app_state as state
        listed = [make_cfg(name="T", page="construct_research")]
        saved = {"_armed": "T"}

        def check():
            logs = []
            with queue_patch(*listed), \
                    mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": True}}, create=True), \
                    mock.patch.object(targets, "_load", return_value=saved), \
                    mock.patch.object(workflows, "_log_step", side_effect=lambda m, wf: logs.append(m)), \
                    mock.patch("features.run_tracker.prestige_due", return_value=(False, "not due")):
                workflows._step_prestige_check({"type": "prestige_check"}, {})
            return any("held - targeted upgrade" in m for m in logs)

        state.target_hold, state.target_floor = "T", 62
        with mock.patch.object(targets, "_set_saved"):
            targets.yield_floor(lambda m: None, "the star buff is on")
        self.assertEqual((state.target_hold, state.target_floor), ("", None))
        self.assertTrue(check())                            # yielded, still blocks
        cfg = listed.pop()
        self.assertFalse(check())                           # switched off: frees it
        listed.append(cfg)
        with mock.patch.object(targets, "level_of", return_value=1), \
                mock.patch.object(targets, "_load", return_value=saved), \
                mock.patch.object(targets, "_set_armed_saved", side_effect=lambda n: saved.update(_armed=n)), \
                mock.patch.object(targets, "_set_saved"):
            targets.tick(lambda: None, None, None, lambda m: None, cfg)
        self.assertFalse(check())                           # bought: released, prestige free

    def test_star_buff_yields_in_every_mode(self):
        import config.app_state as state
        saved = getattr(state, "star_buff_seen_ts", 0.0)
        try:
            state.star_buff_seen_ts = time.time()
            for mode in ("contracts", "delve_stars", "happybot"):
                with mock.patch.object(s, "FLOOR_PRIORITY", mode, create=True):
                    with mock.patch.object(floors, "star_floor_ready", return_value=True):
                        self.assertEqual(floors.target_yield(), "the star buff is on")
                    with mock.patch.object(floors, "star_floor_ready", return_value=False):
                        self.assertEqual(floors.target_yield(), "")   # nowhere to park (2026-12-27)
            state.star_buff_seen_ts = 0.0
            with mock.patch.object(s, "FLOOR_PRIORITY", "contracts", create=True):
                self.assertEqual(floors.target_yield(), "")
        finally:
            state.star_buff_seen_ts = saved
            state.target_hold, state.target_floor = "", None


class StarZonePreferenceTest(unittest.TestCase):
    """STAR_PRIORITY with vein zones: one zone, two in order, or the deepest
    floor (was STAR_PREFER_ZONE "virtual+cloud" / "valley+stone")."""

    def test_valley_then_stone(self):
        """Owner 2026-12-12: "Star buff target priority to valley -> stone"."""
        from config import settings_migration
        from features import floors
        tags = settings_migration.star_priority_from_legacy("valley+stone", "any")
        self.assertEqual(tags, ["valley", "stone"])
        self.assertEqual(floors.pick_sign([4, 21, 39, 57], tags), 57)     # Valley first
        self.assertEqual(floors.pick_sign([4, 21, 39, 42], tags), 4)      # then Stone
        self.assertEqual(floors.pick_sign([12, 21, 39], tags), 39)        # else the deepest

    def test_setting_and_star_floor_pick(self):
        from config import settings_migration
        from features import floors
        tags = settings_migration.star_priority_from_legacy("virtual+cloud", "any")
        self.assertEqual(tags, ["cloud", "virtual"])
        with mock.patch.object(floors.s, "STAR_PRIORITY", tags, create=True):
            self.assertEqual(floors.pick_sign([3, 22, 28, 33, 40]), 33)
            self.assertEqual(floors.pick_sign([3, 22, 28, 40]), 22)
            self.assertEqual(floors.pick_sign([3, 28, 40]), 40)

    def test_star_priority_deepest(self):
        from features import floors
        with mock.patch.object(floors.s, "STAR_PRIORITY", ["deepest"], create=True):
            self.assertEqual(floors.star_priority(), ("deepest",))
            self.assertEqual(floors.pick_sign([3, 22, 40]), 40)


class ContractHoldPrecedenceTest(unittest.TestCase):
    """Owner 2026-12-12 (via the coordinator): a running contract hold is not
    cut, but no NEXT contract jump while a target or a star park waits for
    the floor."""

    @staticmethod
    def strategy(*activities):
        from features.policy import strategy
        return mock.patch.object(floors.policy, "current", return_value=strategy.Strategy(
            activities=frozenset(activities)))

    def active(self, until=0.0, on=("delve", "target_farm", "star_park"), **kw):
        from features import targets, workflows
        with legacy_modes.floors_as(floors, "contracts"), \
                self.strategy(*on), \
                mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch.object(targets, "_armed", kw.get("armed", False)), \
                mock.patch.object(floors.state, "target_hold", kw.get("hold", ""), create=True), \
                mock.patch.object(floor_buffs, "star_buff_active", return_value=kw.get("buff", False)), \
                mock.patch.object(floors.state, "floor_claim_activity", "delve", create=True), \
                mock.patch.object(floors.state, "floor_hold_until", until, create=True), \
                mock.patch.object(floors.state, "delve_claim_run", None, create=True):
            return workflows._cond_delve_active({}, "delve_active", {})[0]

    def test_no_new_jump_while_something_waits(self):
        self.assertTrue(self.active())
        self.assertFalse(self.active(armed=True))                    # armed, still climbing
        self.assertFalse(self.active(hold="Platinize Statue 1"))     # armed, not on its floor
        self.assertFalse(self.active(buff=True))

    def test_a_veinmorpher_stock_is_no_waiter(self):
        with mock.patch.object(floors.S, "_last_vein", 5000):
            self.assertTrue(self.active())

    def test_a_switched_off_activity_does_not_wait(self):
        waiting = dict(armed=True, hold="upgrade_pickaxe", buff=True)
        self.assertTrue(self.active(on=("delve",), **waiting))
        self.assertFalse(self.active(on=("delve", "target_farm"), **waiting))
        self.assertFalse(self.active(on=("delve", "star_follow"), **waiting))

    def test_a_refusal_says_who_owns_the_floor_once(self):
        from features import workflows
        with mock.patch.object(floors.state, "floor_claim_activity", "climb", create=True), \
                mock.patch.object(workflows, "_delve_waiter", ""), \
                mock.patch.object(workflows, "_log_step") as log:
            for _ in range(2):
                self.assertFalse(workflows._cond_delve_active({}, "delve_active", {})[0])
        log.assert_called_once()
        self.assertIn("the floor belongs to climb", log.call_args.args[0])

    def test_running_hold_finishes(self):
        """The waiter only gates the next jump: floor_hold_until is left alone."""
        from features import targets
        until = time.time() + 30
        with mock.patch.object(floors.state, "floor_hold_until", until, create=True):
            self.assertFalse(self.active(until=until, armed=True))
            self.assertEqual(floors.state.floor_hold_until, until)
        with mock.patch.object(targets, "_armed", True), \
                self.strategy("delve", "target_farm"), \
                mock.patch.object(floors.state, "target_hold", "X", create=True):
            self.assertIn("waits for its floor", floors.floor_waiter())


if __name__ == "__main__":
    unittest.main()
