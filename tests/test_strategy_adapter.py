"""Strategy adapter parity grid (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md
section 4, task 7).

Every combination of FLOOR_PRIORITY, auto_prestige, contracts_delve,
grainbow_fire, target_upgrade and CRAFT_BUY_UPGRADES is built twice: once by
the phase 1 adapter (`features/policy/strategy.current()`) and once by
private copies of the old helpers, kept here on purpose so a later change to
the adapter cannot quietly edit its own reference. Any disagreement fails.
"""
import itertools
import json
import os
import tempfile
import unittest
from unittest import mock

import config.app_state as state
import config.settings as s
from features import arbiter, beliefs, floors, prestige_gate
from features.policy import strategy as policy

FLOOR_MODES = ("progression", "stars", "contracts", "leveling", "veinmorph", "pets", "happybot")
SWITCHES = (("on", True), ("off", False), ("missing", None))
# The phase 4a floor activities each transitional floor mode stands for
# (a literal reference on purpose: the adapter must not edit its own answer).
FLOOR_ACTIVITIES = {
    "progression": {"star_park", "star_follow", "vein_spend", "hold"},
    "pets": {"star_park", "star_follow", "vein_spend", "hold"},
    "happybot": {"star_park", "star_follow", "vein_spend", "hold"},
    "stars": {"star_park", "star_follow", "vein_spend"},
    "veinmorph": {"star_park", "star_follow", "vein_spend"},
    "contracts": {"star_park", "vein_spend"},
    "leveling": set(),
}

# These tests exercise the phase 1 adapter, which answers only while no strategy
# store exists. Point the store at an empty directory so a developer's
# config/user_settings.json cannot decide the answers (CI has none).
_store_root = tempfile.TemporaryDirectory(prefix="strategy-adapter-")
_store_patch = mock.patch.object(policy, "BASE_DIR", _store_root.name)


def setUpModule():
    _store_patch.start()


def tearDownModule():
    _store_patch.stop()
    _store_root.cleanup()


def _on(workflows_now, name):
    entry = workflows_now.get(name) if hasattr(workflows_now, "get") else None
    return isinstance(entry, dict) and entry.get("enabled") is True


# ---- private copies of the old helpers (the adapter's reference answers)

def old_floor_priority():
    value = str(getattr(s, "FLOOR_PRIORITY", "contracts")).strip().lower()
    return value if value in FLOOR_MODES else "contracts"


def old_pets_mode():
    return old_floor_priority() in ("pets", "happybot")


def old_happybot_mode():
    return old_floor_priority() == "happybot"


def old_mode_prestige_level():
    key = "HAPPYBOT_PRESTIGE_LEVEL" if old_happybot_mode() else "PETS_PRESTIGE_LEVEL" if old_pets_mode() else None
    try:
        return max(0, int(getattr(s, key, 0) or 0)) if key else 0
    except (TypeError, ValueError):
        return 0


def old_prestige_runs(workflows_now):
    rt = workflows_now.get("auto_prestige") or {}
    return bool(rt.get("enabled", False))


def old_chain_kept_running():
    return not bool(getattr(s, "CRAFT_BUY_UPGRADES", True))


def old_deep_run(world1_done, workflows_now):
    return bool(world1_done) and not old_prestige_runs(workflows_now)


def old_prestige_fields():
    target = int(getattr(s, "PRESTIGE_TARGET_LEVEL", 0) or 0)
    top = int(getattr(s, "PRESTIGE_MAX_LEVEL", 0) or 0)
    source = "PRESTIGE_TARGET_LEVEL"
    if old_happybot_mode():
        pets, source_pets = int(getattr(s, "HAPPYBOT_PRESTIGE_LEVEL", 0) or 0), \
            "HAPPYBOT_PRESTIGE_LEVEL, floor mode happybot"
    elif old_pets_mode():
        pets, source_pets = int(getattr(s, "PETS_PRESTIGE_LEVEL", 0) or 0), \
            "PETS_PRESTIGE_LEVEL, floor mode pets"
    else:
        pets, source_pets = 0, ""
    if pets:
        target, top, source = pets, 0, source_pets
    return target, top, source


class ParityGridTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: (hasattr(s, k), getattr(s, k, None)) for k in
                       ("FLOOR_PRIORITY", "CRAFT_BUY_UPGRADES", "CONTRACT_PLAN", "BUY_ALL_PASSES",
                        "SELL_SURPLUS", "PRESTIGE_TRANSMUTER", "PRESTIGE_TARGET_LEVEL", "PRESTIGE_MAX_LEVEL",
                        "PETS_PRESTIGE_LEVEL", "HAPPYBOT_PRESTIGE_LEVEL")}
        self._saved_workflows = state.workflows
        self._saved_world1 = floors._world1_done
        self.addCleanup(self.restore)

    def restore(self):
        for key, (present, value) in self._saved.items():
            if present:
                setattr(s, key, value)
            elif hasattr(s, key):
                # Phase 6 removed these keys; a None left behind would read as
                # False in the old helpers and leak into the next test module.
                delattr(s, key)
        state.workflows = self._saved_workflows
        floors._world1_done = self._saved_world1
        policy._last_record = None

    def test_every_setting_combination_matches_the_old_helpers(self):
        with mock.patch.object(policy, "_log_change", lambda record: None):
            for mode, (auto_label, auto), delve, rainbow, target, upgrades in itertools.product(
                    FLOOR_MODES, SWITCHES, (True, False), (True, False), (True, False), (True, False)):
                with self.subTest(mode=mode, auto_prestige=auto_label, contracts_delve=delve,
                                  grainbow_fire=rainbow, target_upgrade=target, upgrades=upgrades):
                    s.FLOOR_PRIORITY = mode
                    s.CRAFT_BUY_UPGRADES = upgrades
                    s.CONTRACT_PLAN = "deep"
                    s.BUY_ALL_PASSES = 2
                    s.SELL_SURPLUS = True
                    s.PRESTIGE_TRANSMUTER = True
                    s.PRESTIGE_TARGET_LEVEL = 0
                    s.PRESTIGE_MAX_LEVEL = 185
                    s.PETS_PRESTIGE_LEVEL = 163
                    s.HAPPYBOT_PRESTIGE_LEVEL = 137
                    workflows_now = {"contracts_delve": {"enabled": delve},
                                     "grainbow_fire": {"enabled": rainbow},
                                     "target_upgrade": {"enabled": target},
                                     "contracts_buy": {"enabled": True}}
                    if auto is not None:
                        workflows_now["auto_prestige"] = {"enabled": auto}
                    state.workflows = workflows_now
                    record = policy.current()
                    self._compare(record, workflows_now)

    def _compare(self, record, workflows_now):
        mode = old_floor_priority()
        self.assertEqual(record.floor_mode, mode)
        prestige = old_prestige_runs(workflows_now)
        if prestige:
            want_name = "happybot" if mode == "happybot" else "pets" if mode == "pets" else "prestige"
        else:
            want_name = "leveling" if mode == "leveling" else \
                "farm" if _on(workflows_now, "grainbow_fire") else "deep"
        self.assertEqual(record.name, want_name)
        at, top, source = old_prestige_fields()
        self.assertEqual(record.prestige.mode_level, old_mode_prestige_level())
        self.assertEqual((record.prestige.rule, record.prestige.at_level,
                          record.prestige.latest_level, record.prestige.source),
                         ("never" if not prestige else "level" if at else "xp", at, top, source))
        wants = set()
        if _on(workflows_now, "target_upgrade"):
            wants.add("target_farm")
        if _on(workflows_now, "grainbow_fire"):
            wants.add("rainbow")
        if _on(workflows_now, "contracts_delve"):
            wants.add("delve")
        wants |= FLOOR_ACTIVITIES[mode]
        self.assertEqual(record.activities, frozenset(wants))
        self.assertEqual(record.bombs.exp.rule,
                         "tiers_happybot" if old_happybot_mode() else "exp_gain_gate")
        self.assertEqual(record.bombs.exp.floor_estimate_ok, old_happybot_mode())
        self.assertEqual(record.bombs.exp.first, prestige)
        self.assertEqual(record.chain.always_running, old_chain_kept_running())
        pets = mode in ("pets", "happybot")
        self.assertEqual((record.buy.upgrades, record.buy.buy_all_unlimited,
                          record.buy.craft_buy_before_prestige, record.buy.buy_all_passes,
                          record.buy.contracts, record.buy.sell_surplus, record.buy.before_prestige),
                         (bool(getattr(s, "CRAFT_BUY_UPGRADES", True)), pets, pets,
                          int(getattr(s, "BUY_ALL_PASSES", 0) or 0), "deep", bool(getattr(s, "SELL_SURPLUS", False)),
                          ("transmuter",) if getattr(s, "PRESTIGE_TRANSMUTER", False) else ()))
        # deep_run stays in floors.py and reads the strategy; the old rule was
        # World 1 cleared and not a prestige run.
        for world1 in (False, True):
            floors._world1_done = world1
            self.assertEqual(floors.deep_run(), old_deep_run(world1, workflows_now))
        # active_priority keeps its run-state hysteresis; outside veinmorph it
        # resolves pets / happybot to progression, and veinmorph to stars or
        # contracts by the Veinmorpher state (here contracts, none read).
        floors._vein_stars = False
        floors._last_vein = None
        self.assertEqual(floors.active_priority(),
                         "progression" if mode in ("pets", "happybot") else
                         "contracts" if mode == "veinmorph" else mode)


class ReviewFollowupTest(unittest.TestCase):
    """The cases the 2026-12-11 review asked for, each in its own method so
    the parity grid above stays untouched."""

    KEYS = ("FLOOR_PRIORITY", "CRAFT_BUY_UPGRADES", "CONTRACT_PLAN", "BUY_ALL_PASSES",
            "SELL_SURPLUS", "PRESTIGE_TRANSMUTER", "PRESTIGE_TARGET_LEVEL", "PRESTIGE_MAX_LEVEL",
            "PETS_PRESTIGE_LEVEL", "HAPPYBOT_PRESTIGE_LEVEL")

    def setUp(self):
        self._saved = {k: (hasattr(s, k), getattr(s, k, None)) for k in self.KEYS}
        self._saved_workflows = state.workflows
        self.addCleanup(self.restore)
        log = mock.patch.object(policy, "_log_change", lambda record: None)
        log.start()
        self.addCleanup(log.stop)

    def restore(self):
        for key, (present, value) in self._saved.items():
            if present:
                setattr(s, key, value)
            elif hasattr(s, key):
                delattr(s, key)
        state.workflows = self._saved_workflows
        policy._last_record = None

    def apply(self, mode="contracts", auto=True, target=0, top=185, pets=163, happybot=137,
              contracts="deep", contracts_buy=True):
        s.FLOOR_PRIORITY = mode
        s.CRAFT_BUY_UPGRADES = True
        s.CONTRACT_PLAN = contracts
        s.PRESTIGE_TARGET_LEVEL = target
        s.PRESTIGE_MAX_LEVEL = top
        s.PETS_PRESTIGE_LEVEL = pets
        s.HAPPYBOT_PRESTIGE_LEVEL = happybot
        workflows_now = {"contracts_buy": {"enabled": contracts_buy}}
        if auto is not None:
            workflows_now["auto_prestige"] = {"enabled": auto}
        state.workflows = workflows_now

    def test_invalid_prestige_target_gives_never_but_keeps_the_other_fields(self):
        self.apply(target="abc")
        record = policy.current()
        self.assertEqual(record.prestige.rule, "never")
        self.assertEqual(record.prestige.source, "invalid PRESTIGE_TARGET_LEVEL")
        self.assertEqual((record.prestige.at_level, record.prestige.latest_level), (0, 185))
        self.assertEqual(record.name, "deep")
        self.assertEqual(record.floor_mode, "contracts")
        self.assertEqual(record.buy.contracts, "deep")
        self.assertFalse(prestige_gate.prestige_allowed()[0])
        # A valid 0 still means the XP rule and a positive value the level rule.
        s.PRESTIGE_TARGET_LEVEL = 0
        self.assertEqual(policy.current().prestige.rule, "xp")
        s.PRESTIGE_TARGET_LEVEL = 150
        self.assertEqual(policy.current().prestige.rule, "level")
        # An invalid max level is the same fail-closed edge.
        self.apply(target=0, top="abc")
        record = policy.current()
        self.assertEqual(record.prestige.rule, "never")
        self.assertEqual(record.prestige.source, "invalid PRESTIGE_MAX_LEVEL")
        self.assertFalse(prestige_gate.prestige_allowed()[0])

    def test_invalid_happybot_level_gives_never(self):
        self.apply(mode="happybot", happybot="abc")
        record = policy.current()
        self.assertEqual(record.prestige.rule, "never")
        self.assertEqual(record.prestige.source, "invalid HAPPYBOT_PRESTIGE_LEVEL")
        self.assertEqual(record.prestige.mode_level, 0)
        self.assertEqual(record.floor_mode, "happybot")
        self.assertTrue(record.buy.buy_all_unlimited)
        self.assertEqual(record.bombs.exp.rule, "tiers_happybot")
        self.assertFalse(prestige_gate.prestige_allowed()[0])

    def test_unknown_rule_strings_are_refused(self):
        for rule in ("banana", "LEVEL", "Level", "xp "):
            with mock.patch.object(policy, "current",
                                   return_value=policy.Strategy(prestige=policy.Prestige(rule=rule))):
                allowed, why = prestige_gate.prestige_allowed()
            self.assertFalse(allowed, rule)
            self.assertIn(rule, why)
        for rule, want in (("never", False), ("banana", False), ("level", True), ("xp", True)):
            modes = arbiter._strategy_modes(
                {"strategy": beliefs.Belief({"prestige": {"rule": rule}}, "test")})
            self.assertEqual(modes["prestige_on"], want, rule)

    def test_enabled_must_be_exactly_true(self):
        self.apply(auto=None)
        state.workflows = {"auto_prestige": {"enabled": 1}}
        record = policy.current()
        self.assertEqual(record.prestige.rule, "never")
        self.assertEqual(record.name, "deep")
        self.assertFalse(prestige_gate.prestige_allowed()[0])
        state.workflows = {"auto_prestige": {"enabled": True}}
        self.assertEqual(policy.current().prestige.rule, "xp")

    def test_contract_plan_is_read_exactly(self):
        self.apply(contracts=" DEEP ")
        self.assertEqual(policy.current().buy.contracts, " DEEP ")
        self.apply(contracts="DEEP")
        self.assertEqual(policy.current().buy.contracts, "DEEP")
        self.apply(contracts="deep", contracts_buy=False)
        self.assertEqual(policy.current().buy.contracts, "off")

    def test_prestige_level_grid_matches_the_old_logic(self):
        for mode, target, top, pets_level, happybot_level in itertools.product(
                FLOOR_MODES, (0, 120), (0, 185, 200), (0, 163), (0, 137)):
            with self.subTest(mode=mode, target=target, top=top,
                              pets=pets_level, happybot=happybot_level):
                self.apply(mode=mode, target=target, top=top, pets=pets_level, happybot=happybot_level)
                record = policy.current()
                at, latest, source = old_prestige_fields()
                self.assertEqual((record.prestige.rule, record.prestige.at_level,
                                  record.prestige.latest_level, record.prestige.source),
                                 ("level" if at else "xp", at, latest, source))
                self.assertEqual(record.prestige.mode_level, old_mode_prestige_level())


class RecordShapeTest(unittest.TestCase):
    def test_as_dict_is_json_safe_and_carries_the_fields(self):
        data = policy.current().as_dict()
        json.dumps(data)   # no frozenset or dataclass left
        self.assertEqual(set(data), {"name", "prestige", "floor_mode", "activities", "bombs", "chain",
                                     "drones", "buy"})
        self.assertEqual(set(data["drones"]), {"protocol", "switching", "chain_clear", "pause_below_floor"})
        self.assertEqual(set(data["prestige"]), {"rule", "at_level", "latest_level", "source", "mode_level"})
        self.assertIsInstance(data["activities"], list)
        self.assertTrue(all(isinstance(a, str) for a in data["activities"]))

    def test_journal_record_carries_the_strategy(self):
        snap = beliefs.snapshot()
        intents = arbiter.intents_from(snap, 1_000_000.0)
        decision = arbiter.decide(snap, intents, 1_000_000.0)
        try:
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")):
                arbiter._finish("exp_autofire", 1_000_000.0, "ok", {}, decision, [], [], intents, snap, [], None)
                with open(os.path.join(tmp, "d.jsonl"), encoding="utf-8") as fh:
                    record = json.loads(fh.readlines()[-1])
        finally:
            arbiter._latest = None
            arbiter._last_diffs.clear()
        self.assertEqual(record["strategy"], policy.current().as_dict())


if __name__ == "__main__":
    unittest.main()
