"""Arbiter experiment (features/arbiter.py, features/beliefs.py): table-driven
tests for decide() covering the scenarios of tests/test_autoplay.py,
tests/test_targets.py and tests/test_drone_pause.py, a parity grid against
the legacy floors.wanted_bomb(), and the shadow journal."""
import itertools
import json
import os
import tempfile
import unittest
from unittest import mock

import config.app_state as state
from features import arbiter, beliefs
from features.beliefs import Belief

NOW = 1_000_000.0
CFG = {"tiers": None, "resource_bombs": True, "resource_min": None, "excess": 1050, "excess_range": 100,
       "destruct_floor": 60, "destruct_min": 50, "grainbow_max_floor": 30, "grainbow_pause_mode": "grainbow",
       "farm_pulse": False}


def make(floor=30, exact=True, guess=None, applied=None, exp=None, plenty=None, transmuter=None, mega=None,
         infinity=None, star=False, parked=None, target_floor=None, target_hold="", hold_until=0.0,
         drone_mode=None, rainbow=0.0, wf=None, cfg=None, saving="", world1_done=False, delve_live=False,
         release_until=0.0, trip=False, paused=False, stale_counts=False, slot=None, memory=None):
    """Beliefs as features.beliefs.snapshot() returns them."""
    wf = dict(wf or {})
    b = {
        "floor": Belief(floor, "detect_floor:banner" if exact else "detect_floor:look stale", NOW - 5,
                        exact and floor is not None),
        "floor_guess": Belief(floor if exact else guess, "guess", NOW - 60, exact and floor is not None),
        "applied": (Belief(slot, "auto-fire slot (screen)", NOW - 1, True) if slot is not None
                    else Belief(applied, "floors._applied (memory)", NOW - 60)),
        "applied_memory": Belief(memory if slot is not None else applied, "floors._applied", None, False),
        "star_floor_active": Belief(star, "state", NOW), "parked_floor": Belief(parked, "move", NOW),
        "target_floor": Belief(target_floor, "state", NOW), "target_hold": Belief(target_hold, "state", NOW),
        "floor_hold_until": Belief(hold_until, "state", hold_until or None),
        "grainbow_release_until": Belief(release_until, "state", None),
        "drone_mode": Belief(drone_mode, "drone_pause", NOW), "rainbow_lasting_s": Belief(rainbow, "catcher", NOW),
        "saving": Belief(saving, "targets", NOW), "world1_done": Belief(world1_done, "floors", NOW),
        "delve_live": Belief(delve_live, "floors", NOW), "smart_craft_trip": Belief(trip, "state", NOW),
        "automation_paused": Belief(paused, "state", NOW),
        "cfg": Belief({**CFG, **(cfg or {})}, "test", None),
    }
    for name, value in (("exp", exp), ("plenty", plenty), ("transmuter", transmuter), ("mega", mega),
                        ("infinity", infinity)):
        b[f"bombs.{name}"] = Belief(value, "bomb panel", NOW - (900 if stale_counts else 5), not stale_counts)
    for name in beliefs.WATCHED_WORKFLOWS:
        b[f"wf.{name}"] = Belief(wf.get(name, name == "auto_prestige"), "state.workflows", NOW)
    # Phase 3c: the bomb table reads the strategy, so the fixture carries the
    # deep preset built from the same toggles the adapter reads (prestige rule
    # and activities), as features.beliefs.snapshot() does in production.
    from config import strategies as ps_config
    from features.policy import strategy as ps
    acts = {"vein_spend"}   # on in every floor mode but leveling (FLOOR_MODE_ACTIVITIES)
    if wf.get("contracts_delve", False):
        acts.add("delve")
    if wf.get("grainbow_fire"):
        acts.add("rainbow")
    if wf.get("target_upgrade"):
        acts.add("target_farm")
    rule = "level" if wf.get("auto_prestige", True) else "never"
    prestige_run = rule != "never"
    b["strategy"] = Belief(ps.Strategy(
        prestige=ps.Prestige(rule=rule),
        activities=frozenset(acts),
        bombs=ps.Bombs(order=ps_config.PRESTIGE_BOMB_ORDER if prestige_run else ps_config.DEEP_BOMB_ORDER,
                       park=ps_config.PRESTIGE_BOMB_PARK if prestige_run else (),
                       exp=ps.Exp(after_exp_gain=24, from_floor=44, excess_from_floor=38))).as_dict(),
        "test", None)
    return b


def run(b):
    return arbiter.decide(b, arbiter.intents_from(b, NOW), NOW)


EX = {"cfg": {"resource_min": "excess"}}


class BombDecisionTest(unittest.TestCase):
    """Phase 3c: the auto-fire decision is the bomb table's answer (the
    legacy chain is gone; the owner rules are pinned in test_policy_autofire
    and test_policy_facts)."""

    def test_the_decision_is_the_table_answer(self):
        from features.policy import autofire
        for kwargs in (dict(floor=30, exp=100), dict(floor=38, exp=100, applied="exp"),
                       dict(floor=64, mega=900, infinity=600),
                       dict(floor=29, star=True, parked=29, exp=200),
                       dict(floor=30, target_floor=30, applied="plenty")):
            b = make(**kwargs)
            d = run(b)
            self.assertEqual(d.bomb, autofire.table(b, arbiter._v(b, "strategy"), now=NOW)[0],
                             (kwargs, d.because))
            self.assertEqual(d.activity, arbiter.autofire.facts.build(
                b, arbiter._v(b, "strategy"), now=NOW).activity)

    def test_a_table_error_leaves_the_bomb_undecided(self):
        with mock.patch.object(arbiter.autofire, "judge", side_effect=RuntimeError("boom")):
            d = run(make(floor=30, exp=100))
        self.assertIsNone(d.bomb)
        self.assertIn("table error", d.bomb_because)
        self.assertTrue(d.because)

    def test_guess_never_escalates(self):
        """Owner rule by construction: on a guessed floor auto-fire only keeps
        what is applied (guard 1)."""
        for guess, applied, exp in itertools.product((None, 5, 19, 38, 45, 64), (None, "off", "plenty", "exp",
                                                                                   "mega", "founders"),
                                                     (None, 0, 150, 400, 1100)):
            d = run(make(floor=None, exact=False, guess=guess, applied=applied, exp=exp, plenty=1100,
                         mega=500, infinity=500, wf={"grainbow_fire": True}))
            same = "early" if applied in arbiter.EARLY else applied
            self.assertIn(d.bomb, (applied, same, "off", None), (guess, applied, exp, d.because))
            self.assertIsNone(d.chain)
            self.assertIsNone(d.drone_mode)


class JournalFindingsTest(unittest.TestCase):
    """Fixes from the first live shadow journal (2026-12-05, 322 checks)."""

    def test_every_owner_maps_to_its_guard(self):
        cases = {
            "smart_craft": dict(floor=12, trip=True),
            "target": dict(floor=40, target_floor=40, target_hold="G"),
            "grainbow": dict(floor=40, drone_mode="grainbow", rainbow=5.0),
            "contract": dict(floor=10, hold_until=NOW + 30),
            "star": dict(floor=22, star=True, parked=22),
            "floor_auto": dict(floor=12),
        }
        for owner, kwargs in cases.items():
            with self.subTest(owner):
                d = run(make(**kwargs))
                self.assertEqual(d.floor_owner, owner)
                held = owner != "floor_auto"
                self.assertEqual(d.floor_guard, "suspended" if held else "on")
                self.assertEqual(d.desired_floor == arbiter.FREE, not held)
        d = run(make(floor=None, exact=False, guess=30, drone_mode="rainbow", rainbow=5.0))
        self.assertEqual((d.floor_owner, d.desired_floor, d.floor_guard), ("grainbow", arbiter.HOLD, "suspended"))

    def test_restart_keeps_the_bomb_on_the_slot(self):
        """02:40:05: after a restart (no memory) the slot showed Mega; legacy
        switched to Infinity (more charges), the arbiter keeps Mega."""
        d = run(make(floor=64, slot="mega", memory=None, mega=1332, infinity=1435))
        self.assertEqual(d.bomb, "mega")
        text = " | ".join(d.because)
        self.assertIn("hysteresis seeded from the slot: mega is firing (memory: empty, e.g. after a restart)", text)
        self.assertIn("value order: destruct -> mega", text)
        d = run(make(floor=64, mega=1332, infinity=1435))                  # nothing known applied
        self.assertEqual(d.bomb, "infinity")

    def test_drone_switch_settles_before_it_counts(self):
        d = run(make(floor=20, wf={"grainbow_fire": True}))
        self.assertEqual(d.drone_mode, "grainbow")
        trace = {"drone": "grainbow", "drone_set_ts": NOW - 1}
        self.assertEqual(arbiter.compare(d, trace, None, None, observed_drone="golden", now=NOW)[0], [])
        trace["drone_set_ts"] = NOW - 10
        self.assertEqual(len(arbiter.compare(d, trace, None, None, observed_drone="golden", now=NOW)[0]), 1)
        del trace["drone_set_ts"]
        self.assertEqual(len(arbiter.compare(d, trace, None, None, observed_drone="golden", now=NOW)[0]), 1)

    def test_contract_vs_star_is_one_constant(self):
        b = make(floor=10, star=True, parked=22, hold_until=NOW + 30)
        d = run(b)
        self.assertEqual((d.floor_owner, d.star_move), ("star", "allowed"))   # owner 2026-12-05
        with mock.patch.object(arbiter, "CONTRACT_HOLD_BEATS_STAR", True):
            d = run(b)
        self.assertEqual((d.floor_owner, d.star_move), ("contract", "blocked"))
        self.assertTrue(any("outranks the star chase" in line for line in d.because))

    def test_journal_summary_tool(self):
        from tools import arbiter_journal as aj
        self.assertEqual(aj.kind_of("autofire legacy=infinity arbiter=mega"), "autofire")
        self.assertEqual(aj.kind_of("drone state shows golden, both want rainbow"), "drone state")
        self.assertEqual(aj.kind_of("star move legacy='moved to floor 36' arbiter=blocked (contract)"), "star move")
        self.assertEqual(aj.kind_of("floor guard legacy=suspended (x) arbiter=on"), "floor guard")
        recs = [{"time": "t1", "stage": "exp_autofire", "differs": ["autofire legacy=a arbiter=b"],
                 "decision": {"because": ["x"]}},
                {"time": "t2", "stage": "exp_autofire", "differs": []},
                {"time": "t3", "stage": "star_floor", "differs": ["autofire legacy=c arbiter=d"]}]
        out = aj.summarise(recs)
        self.assertEqual((out["checks"], out["differing"]), (3, 2))
        self.assertEqual(out["kinds"]["autofire"]["count"], 2)
        self.assertEqual((out["kinds"]["autofire"]["first"], out["kinds"]["autofire"]["last"]), ("t1", "t3"))
        self.assertEqual(aj.summarise(recs, stage="star_floor")["checks"], 1)


class LegacyAgreementTest(unittest.TestCase):
    """Since 0c39cd6 legacy treats any unread floor as unknown: it agrees with
    the arbiter on the guess the port first flagged (Plenty -> Exp on a
    guessed floor 45). Runs the real manage_autofire on a saved frame."""

    def test_guessed_floor_45_keeps_plenty(self):
        import cv2
        from features import floors
        from tests.test_autoplay import DATA
        img = cv2.imread(str(DATA / "floors/autofire_on_plenty.png"))
        floors.reset_after_prestige()
        floors._world1_done = True     # no floor panel read
        floors._max_floor = 45
        floors._applied = "plenty"
        floors._last_exp_count = 400
        logs = []
        try:
            with mock.patch("features.detect_floor.known_floor", return_value=None), \
                    mock.patch.object(state, "current_floor", 45, create=True), \
                    mock.patch.object(state, "current_floor_stale", True, create=True), \
                    mock.patch.object(state, "star_floor_active", False, create=True), \
                    mock.patch.object(state, "target_floor", None, create=True), \
                    mock.patch.object(state, "target_hold", "", create=True), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch.object(floors, "_bomb_count", return_value=None), \
                    mock.patch("features.floor_auto._blocked", return_value=""), \
                    tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")):
                pre = beliefs.snapshot(remember=False)
                floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None, lambda m: None)
                self.assertIsNone(floors.last_trace["floor"])                 # the guess is unknown
                self.assertEqual(floors.last_trace["slot"], "plenty")
                rec = arbiter.shadow_check(pre, {}, "", logs.append)
            self.assertEqual(rec["decision"]["bomb"], "plenty")
            self.assertTrue(rec["beliefs"]["applied"]["exact"])                 # read from the slot
            self.assertEqual([d for d in rec["differs"] if not d.startswith("floor guard")], [], rec["differs"])
        finally:
            floors.reset_after_prestige()
            floors.last_trace.clear()
            arbiter._latest = None
            arbiter._last_diffs.clear()


class ShadowTest(unittest.TestCase):
    def tearDown(self):
        arbiter._latest = None
        arbiter._last_diffs.clear()

    def test_compare_and_journal(self):
        d = run(make(floor=64, exact=False, guess=64, applied="exp", exp=500))
        diffs, notes = arbiter.compare(d, {"autofire": "exp", "chain": None, "drone": "off"}, "", "exp")
        self.assertEqual(diffs, [])
        diffs, _ = arbiter.compare(d, {"autofire": "mega"}, "staying on a star floor (Auto-catch)", "exp")
        self.assertEqual(len(diffs), 2)   # auto-fire and floor guard
        diffs, _ = arbiter.compare(d, {"drone": "off"}, "", "exp", observed_drone="grainbow")
        self.assertEqual(diffs, ["drone state shows grainbow, both want off"])
        d = run(make(floor=30, exp=100, applied="plenty"))     # "early" = the applied resource bomb
        self.assertEqual(arbiter.compare(d, {"autofire": "plenty"}, "", "plenty")[0], [])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            with mock.patch.object(arbiter, "JOURNAL_MAX_BYTES", 300):
                for i in range(6):
                    arbiter.write_journal({"i": i, "pad": "x" * 200}, path)
            self.assertTrue(os.path.exists(path + ".1"))
            self.assertFalse(os.path.exists(path + f".{arbiter.JOURNAL_KEEP + 1}"))
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(json.loads(fh.readlines()[-1])["i"], 5)

    def test_star_moves(self):
        d = run(make(floor=10, star=True, parked=22, hold_until=NOW + 30))
        self.assertEqual(arbiter.compare_star(d, "moved to floor 22"), [])       # owner 2026-12-05: allowed
        with mock.patch.object(arbiter, "CONTRACT_HOLD_BEATS_STAR", True):
            d = run(make(floor=10, star=True, parked=22, hold_until=NOW + 30))
        self.assertEqual(len(arbiter.compare_star(d, "moved to floor 22")), 1)    # off the contract floor
        d = run(make(floor=22, star=True, parked=22))
        self.assertEqual(arbiter.compare_star(d, "moved to floor 22"), [])
        self.assertEqual(arbiter.compare_star(d, "on floor 22"), [])
        self.assertEqual(len(arbiter.compare_star(d, "floor Auto off")), 1)   # allowed: held anyway
        self.assertEqual(len(arbiter.compare_star(d, "paused after current")), 1)
        self.assertEqual(len(arbiter.compare_star(d, "contract floor hold, 30s left")), 1)
        d = run(make(floor=12, drone_mode="grainbow", rainbow=5.0))
        self.assertEqual(arbiter.compare_star(d, "floor Auto off"), [])       # blocked: held is right
        self.assertEqual(len(arbiter.compare_star(d, "floor Auto on")), 1)    # blocked but Auto on

    def test_shadow_logs_only_changes(self):
        from features import floors
        floors.reset_after_prestige()
        logs = []
        saved = {k: getattr(state, k, None) for k in ("current_floor", "current_floor_stale", "current_floor_source",
                                                       "current_floor_ts", "star_floor_active", "target_floor",
                                                       "target_hold")}
        try:
            state.current_floor, state.current_floor_stale = 64, False
            state.current_floor_source, state.current_floor_ts = "banner", NOW - 3
            state.star_floor_active, state.target_floor, state.target_hold = False, None, ""
            floors._applied = "mega"
            floors._last_destruct.update(mega=500, infinity=100)
            floors._last_exp_count = 0   # Exp empty: Mega is right in a prestige run too (exp_first)
            floors._panel_read_ts = NOW - 1
            pre = beliefs.snapshot(NOW)
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")), \
                    mock.patch("features.floor_auto._blocked", return_value=""):
                floors.last_trace.clear()
                floors.last_trace.update(autofire="mega", chain="running", drone="off", slot="mega", slot_ts=NOW - 1)
                rec = arbiter.shadow_check(pre, {}, "unchanged", logs.append, now=NOW)
                self.assertEqual(rec["differs"], [])
                self.assertEqual(logs, [])
                self.assertEqual(rec["beliefs"]["floor"]["value"], 64)
                floors.last_trace["autofire"] = "exp"
                for _ in range(3):
                    rec = arbiter.shadow_check(pre, {}, "switched to exp", logs.append, now=NOW)
                self.assertEqual(rec["repeat"], 3)
                self.assertEqual(len(logs), 1)                     # logged once, counted in the journal
                self.assertIn("[ARBITER] shadow differs (exp_autofire): autofire actuated=exp decision=mega", logs[0])
                floors.last_trace["autofire"] = "mega"
                arbiter.shadow_check(pre, {}, "unchanged", logs.append, now=NOW)
                self.assertEqual(len(logs), 2)
                self.assertIn("agrees again", logs[1])
                with open(os.path.join(tmp, "d.jsonl"), encoding="utf-8") as fh:
                    self.assertEqual(len(fh.readlines()), 5)
                seen = dict(beliefs._seen)
                out = arbiter.latest(now=NOW + 10)
                self.assertEqual(out["age_s"], 10.0)
                self.assertEqual(out["beliefs"]["floor"]["age_s"], 13.0)
                arbiter._latest = None
                arbiter.latest(now=NOW + 999)                      # fresh read for the API
                self.assertEqual(beliefs._seen, seen)              # read-only
        finally:
            for k, v in saved.items():
                setattr(state, k, v)
            floors.reset_after_prestige()
            floors._last_destruct.clear()
            floors.last_trace.clear()
            floors._panel_read_ts = 0.0

    def test_snapshot_reads_without_writing(self):
        from features import floors
        floors.reset_after_prestige()
        try:
            with mock.patch.object(state, "current_floor", 20, create=True), \
                    mock.patch.object(state, "current_floor_stale", True, create=True), \
                    mock.patch.object(state, "star_floor_active", True, create=True):
                floors._parked_floor = 22
                floors._applied = "exp"
                snap = beliefs.snapshot(NOW, {"resource_min": None})
                self.assertFalse(snap["floor"].exact)
                self.assertEqual((snap["floor_guess"].value, snap["floor_guess"].exact), (22, False))
                self.assertEqual((snap["applied"].value, snap["applied"].exact), ("exp", False))  # not seen
                self.assertEqual(floors._parked_floor, 22)
                self.assertTrue(state.star_floor_active)
        finally:
            floors.reset_after_prestige()


if __name__ == "__main__":
    unittest.main()


class ContractBombTest(unittest.TestCase):
    """Owner 2026-12-05: on a contract floor Plenty / Transmuter in excess
    replace Mega / Infinity (also on floors from BOMB_DESTRUCT_FLOOR)."""

    def test_contract_hold_prefers_resource_bombs_over_destruct(self):
        from features import bomb_policy as bp
        kw = dict(tiers=bp.EXP_FLOOR_TIERS, resource_bombs=True, resource_min="excess", saving="",
                  delve=lambda: True, prefer=True, parked=False, ex=1050, ex_range=100, destruct_floor=60)
        early = {"plenty": 1300, "transmuter": 1200}
        self.assertEqual(bp.wanted(65, 500, "mega", early, **kw), "destruct")
        self.assertEqual(bp.wanted(65, 500, "mega", early, contract=True, **kw), "early")
        low = {"plenty": 100, "transmuter": 100}                 # not in excess (Deep Delve off): Mega stays
        kw["delve"] = lambda: False
        self.assertEqual(bp.wanted(65, 500, "mega", low, contract=True, **kw), "destruct")

    def test_prestige_runs_fire_exp_past_the_destruct_floor(self):
        """Owner 2026-12-10: no hold floor, the climb passes floor 60; the
        Exp Bomb keeps firing there (exp_first) and Mega comes only when
        the Exp Bomb's own rule says no."""
        from features import bomb_policy as bp
        kw = dict(tiers=bp.EXP_FLOOR_TIERS, resource_bombs=True, resource_min="excess", saving="",
                  delve=lambda: False, prefer=False, parked=False, ex=1050, ex_range=100, destruct_floor=60)
        early = {"plenty": 2400, "transmuter": 2400}
        self.assertEqual(bp.wanted(61, 1300, "plenty", early, deep_resource=True, **kw), "early")
        self.assertEqual(bp.wanted(61, 1300, "plenty", early, deep_resource=True, exp_first=True, **kw), "exp")
        self.assertEqual(bp.wanted(61, 0, "exp", early, deep_resource=True, exp_first=True, **kw), "early")


class PresetExpMinimumTest(unittest.TestCase):
    """CodeRabbit F1 (PR #10): the arbiter's buff row gets the preset's own
    Exp floor, so platinize cannot pick Exp on a Stone floor or a guess."""

    def strategy(self, min_floor):
        return Belief({"prestige": {"rule": "never", "first": False}, "activities": [],
                       "bombs": {"exp": {"min_floor": min_floor, "first": False}}, "chain": {}},
                      "test", NOW)

    def test_the_buff_stays_off_exp_below_the_preset_floor(self):
        b = make(floor=2, applied="plenty", exp=500)
        b["exp_buff"] = Belief(True, "buff watcher", NOW)
        b["strategy"] = self.strategy(60)
        self.assertNotEqual(run(b).bomb, "exp")

    def test_an_unknown_floor_also_stays_off_exp(self):
        b = make(floor=None, exact=False, applied="plenty", exp=500)
        b["exp_buff"] = Belief(True, "buff watcher", NOW)
        b["strategy"] = self.strategy(60)
        self.assertNotEqual(run(b).bomb, "exp")

    def test_a_zero_minimum_keeps_the_buff_exp(self):
        b = make(floor=30, applied="plenty", exp=500)
        b["exp_buff"] = Belief(True, "buff watcher", NOW)
        b["strategy"] = self.strategy(0)
        self.assertEqual(run(b).bomb, "exp")


class ExpFloorAfterGuardsTest(unittest.TestCase):
    """Audit B1: the Exp floor is guard 7's rule only. The arbiter used to
    re-apply `bp.exp_floor_block` after the guards with `unknown_blocks=True`,
    so an applied Exp Bomb was switched away on a floor that is neither read
    nor guessed, against guard 1 (which keeps what is applied) and against
    live's `floors.exp_floor_blocked(None)` (False). The preset's own minimum
    is folded into guard 7 instead (`guards.exp_floor_limit`)."""

    def test_an_unknown_floor_keeps_the_exp_bomb(self):
        # No read and no guess: `floor_guess` is None, so guard 7 has no floor
        # to compare and guard 1's 3x-buff exception keeps Exp.
        b = make(floor=None, exact=False, applied="exp", exp=500,
                 wf={"auto_prestige": False}, cfg={"exp_min_floor": 60})
        b["exp_buff"] = Belief(True, "buff watcher", NOW)
        d = run(b)
        self.assertEqual(d.bomb, "exp")
        self.assertNotIn("Exp Bomb held", " ".join(d.because))

    def test_the_arbiter_adds_nothing_after_the_guards(self):
        """Parity grid: the arbiter's bomb is the table's answer in every Exp
        floor case (unknown, guessed, below/at/above the limit, a preset
        minimum, deep and prestige orders)."""
        from features.policy import autofire
        cases = [
            dict(floor=None, exact=False, applied="exp", exp=500,
                 wf={"auto_prestige": False}, cfg={"exp_min_floor": 60}, buff=True),
            dict(floor=30, exact=False, guess=30, applied="exp", exp=2900,
                 cfg={"exp_min_floor": 60}, buff=True),
            dict(floor=59, applied="exp", exp=2900, cfg={"exp_min_floor": 60}),
            dict(floor=60, applied="exp", exp=2900, cfg={"exp_min_floor": 60}),
            dict(floor=70, applied="exp", exp=2900, cfg={"exp_min_floor": 60}),
            dict(floor=40, applied="exp", exp=2900, wf={"auto_prestige": True}),
            dict(floor=2, applied="plenty", exp=500, wf={"auto_prestige": False},
                 buff=True, preset=60),
        ]
        for kw in cases:
            with self.subTest(**kw):
                buff, preset = kw.pop("buff", False), kw.pop("preset", None)
                b = make(**kw)
                if buff:
                    b["exp_buff"] = Belief(True, "buff watcher", NOW)
                if preset is not None:
                    b["strategy"] = Belief(
                        {"prestige": {"rule": "never", "first": False}, "activities": [],
                         "bombs": {"exp": {"min_floor": preset, "first": False}}, "chain": {}},
                        "test", NOW)
                table = autofire.table(b, arbiter._v(b, "strategy"), now=NOW)[0]
                self.assertEqual(run(b).bomb, table)


class ClaimMemoryTest(unittest.TestCase):
    """Audit B3: the claim memory belongs to the floor actuator. The journal
    pass remembers nothing, so it can neither store a claim it did not apply
    nor extend a contract hold."""

    def test_shadow_star_does_not_remember(self):
        from features.policy import activities
        memory = {}
        pre = make(floor=30, delve_live=True, hold_until=NOW + 100,
                   wf={"contracts_delve": True, "auto_prestige": False})
        with mock.patch.object(activities, "memory", return_value=memory), \
                mock.patch.object(arbiter, "_finish", return_value={}):
            arbiter.shadow_star(pre, "contract floor hold", now=NOW)
        self.assertNotIn("delve", memory)

    def test_shadow_check_does_not_remember_in_either_mode(self):
        """Review follow-up N1: `shadow_check` runs after `star_floor` in
        `floor_manager` and recomputes the claims without the memory, so its
        own `remember` stored a delve claim on exactly the tick B3 is about (a
        paused tick, a resume before the floor read) and the star step's
        silence was undone."""
        from features import floors
        from features.policy import activities
        saved = floors.last_decision
        try:
            for cutover in (False, True):
                memory = {}
                pre = make(floor=30, delve_live=True, hold_until=NOW + 100,
                           wf={"contracts_delve": True, "auto_prestige": False})
                if cutover:
                    intents = arbiter.intents_from(pre, NOW)
                    floors.last_decision = (arbiter.decide(pre, intents, NOW), pre)
                else:
                    floors.last_decision = None
                with mock.patch("features.beliefs.snapshot", return_value=pre), \
                        mock.patch.object(floors, "last_trace", {}), \
                        mock.patch.object(activities, "memory", return_value=memory), \
                        mock.patch.object(arbiter, "_finish", return_value={}):
                    self.assertIsNotNone(arbiter.shadow_check(pre, now=NOW), cutover)
                self.assertNotIn("delve", memory, cutover)
        finally:
            floors.last_decision = saved
