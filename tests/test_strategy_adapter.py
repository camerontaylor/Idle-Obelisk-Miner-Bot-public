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
from features import arbiter, beliefs, floors
from features.policy import strategy as policy

FLOOR_MODES = ("progression", "stars", "contracts", "leveling", "veinmorph", "pets", "happybot")
SWITCHES = (("on", True), ("off", False), ("missing", None))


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
        self._saved = {k: getattr(s, k, None) for k in
                       ("FLOOR_PRIORITY", "CRAFT_BUY_UPGRADES", "CONTRACT_PLAN", "BUY_ALL_PASSES",
                        "SELL_SURPLUS", "PRESTIGE_TRANSMUTER", "PRESTIGE_TARGET_LEVEL", "PRESTIGE_MAX_LEVEL",
                        "PETS_PRESTIGE_LEVEL", "HAPPYBOT_PRESTIGE_LEVEL")}
        self._saved_workflows = state.workflows
        self._saved_world1 = floors._world1_done
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self._saved.items():
            setattr(s, key, value)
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


class RecordShapeTest(unittest.TestCase):
    def test_as_dict_is_json_safe_and_carries_the_fields(self):
        data = policy.current().as_dict()
        json.dumps(data)   # no frozenset or dataclass left
        self.assertEqual(set(data), {"name", "prestige", "floor_mode", "activities", "bombs", "chain", "buy"})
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
