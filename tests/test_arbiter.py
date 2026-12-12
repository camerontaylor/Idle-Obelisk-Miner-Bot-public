"""Arbiter experiment (features/arbiter.py, features/beliefs.py): table-driven
tests for decide() covering the scenarios of tests/test_autoplay.py,
tests/test_targets.py and tests/test_drone_pause.py, a parity grid against
the legacy floors.wanted_bomb(), and the shadow journal."""
import dataclasses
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
         release_until=0.0, trip=False, paused=False, stale_counts=False, slot=None, memory=None,
         strategy=None):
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
    if strategy is not None:
        b["strategy"] = Belief(strategy, "test", NOW)
    for name, value in (("exp", exp), ("plenty", plenty), ("transmuter", transmuter), ("mega", mega),
                        ("infinity", infinity)):
        b[f"bombs.{name}"] = Belief(value, "bomb panel", NOW - (900 if stale_counts else 5), not stale_counts)
    for name in beliefs.WATCHED_WORKFLOWS:
        b[f"wf.{name}"] = Belief(wf.get(name, name == "auto_prestige"), "state.workflows", NOW)
    return b


def run(b):
    return arbiter.decide(b, arbiter.intents_from(b, NOW), NOW)


EX = {"cfg": {"resource_min": "excess"}}
RAINBOW = {"activities": ["rainbow"]}
CHAIN_55 = {"chain": {"run_floor": 55, "default": "paused"}}
CHAIN_PAUSED = {"chain": {"run_floor": 0, "default": "paused"}}
# (name, beliefs kwargs, expected Decision fields)
CASES = [
    # --- test_autoplay.test_wanted_bomb_by_floor_and_stock
    ("nothing known", dict(floor=None, exact=False), {"autofire": None}),
    ("<300 Exp: from floor 38", dict(floor=30, exp=100), {"autofire": "early"}),
    ("floor 38", dict(floor=38, exp=100), {"autofire": "exp"}),
    (">=300: from 19", dict(floor=29, exp=350), {"autofire": "exp"}),
    ("below excess", dict(floor=9, exp=950), {"autofire": "early"}),
    ("excess: anywhere", dict(floor=9, exp=1060), {"autofire": "exp"}),
    ("excess hysteresis keeps", dict(floor=9, exp=960, applied="exp"), {"autofire": "exp"}),
    ("excess hysteresis ends", dict(floor=9, exp=940, applied="exp"), {"autofire": "early"}),
    ("300 tier with hysteresis", dict(floor=19, exp=940, applied="exp"), {"autofire": "exp"}),
    ("below EXP_START_MIN", dict(floor=40, exp=30), {"autofire": "early"}),
    ("once on: down to 0", dict(floor=40, exp=5, applied="exp"), {"autofire": "exp"}),
    ("empty Exp", dict(floor=40, exp=0, applied="exp"), {"autofire": "early"}),
    ("deep run prefers resources", dict(floor=59, exp=1300, plenty=1100, transmuter=900, world1_done=True,
                                        wf={"auto_prestige": False}, **EX), {"autofire": "plenty"}),
    ("deep run, no excess", dict(floor=59, exp=1300, plenty=800, transmuter=700, world1_done=True,
                                 wf={"auto_prestige": False}, **EX), {"autofire": "exp"}),
    ("parked: no resource bombs", dict(floor=29, exp=200, star=True, parked=29), {"autofire": "off"}),
    ("parked Exp hysteresis", dict(floor=29, exp=150, applied="exp", star=True, parked=29), {"autofire": "exp"}),
    ("parked Exp ends", dict(floor=29, exp=90, applied="exp", star=True, parked=29), {"autofire": "off"}),
    ("resource bombs off", dict(floor=30, exp=100, cfg={"resource_bombs": False}), {"autofire": "off"}),
    ("resource bombs off, Exp", dict(floor=38, exp=100, cfg={"resource_bombs": False}), {"autofire": "exp"}),
    ("resource bombs off, unknown floor", dict(floor=None, exact=False, applied="plenty",
                                               cfg={"resource_bombs": False}), {"autofire": "off"}),
    # Owner 2026-12-12 (00:07:19, Plenty off on a guessed floor 65): an uncertain floor
    # keeps what is applied, also when the policy would switch off.
    ("unknown floor keeps the applied bomb", dict(floor=None, exact=False, applied="plenty", exp=2500,
                                                  plenty=2600, transmuter=2700, star=True, parked=65,
                                                  cfg={"resource_min": 700}),
     {"autofire": "plenty"}),
    ("resource_min unread", dict(floor=30, exp=0, cfg={"resource_min": 700}), {"autofire": "off"}),
    ("resource_min below", dict(floor=30, exp=0, plenty=690, transmuter=650, cfg={"resource_min": 700}),
     {"autofire": "off"}),
    ("resource_min reached", dict(floor=30, exp=0, plenty=720, transmuter=650, cfg={"resource_min": 700}),
     {"autofire": "early"}),
    ("armed target banks", dict(floor=30, exp=0, plenty=720, saving="target X armed", cfg={"resource_min": 700}),
     {"autofire": "off"}),
    ("queued target, bank full", dict(floor=30, exp=0, plenty=720, saving="saving for Gild",
                                      cfg={"resource_min": 700}), {"autofire": "early"}),
    ("resource hysteresis", dict(floor=30, exp=0, plenty=640, applied="plenty", cfg={"resource_min": 700}),
     {"autofire": "early"}),
    ("resource hysteresis ends", dict(floor=30, exp=0, plenty=590, applied="plenty", cfg={"resource_min": 700}),
     {"autofire": "off"}),
    ("excess not reached", dict(floor=30, exp=0, plenty=1040, **EX), {"autofire": "off"}),
    ("excess reached", dict(floor=30, exp=0, plenty=1055, **EX), {"autofire": "early"}),
    ("excess hysteresis", dict(floor=30, exp=0, plenty=951, applied="plenty", **EX), {"autofire": "early"}),
    # owner 2026-12-09: the Exp Bomb ahead of the Transmuter (marginal ore), not ahead of Plenty
    ("Transmuter fuller: Exp instead", dict(floor=9, exp=500, plenty=300, transmuter=900), {"autofire": "exp"}),
    ("Plenty fuller: Plenty stays", dict(floor=9, exp=500, plenty=900, transmuter=300), {"autofire": "early"}),
    ("Transmuter applied: Exp takes over", dict(floor=9, exp=500, plenty=900, transmuter=300, applied="transmuter"),
     {"autofire": "exp"}),
    ("Exp below its buffer: Transmuter", dict(floor=9, exp=50, plenty=300, transmuter=900), {"autofire": "early"}),
    ("Exp on, down to 0", dict(floor=9, exp=5, plenty=300, transmuter=900, applied="exp"), {"autofire": "exp"}),
    # --- test_delve_keeps_resource_bombs
    ("delve on", dict(floor=59, exp=1300, plenty=1100, transmuter=200, wf={"contracts_delve": True}, **EX),
     {"autofire": "early"}),
    ("delve, queued target", dict(floor=59, exp=1300, plenty=1100, saving="saving for Beach",
                                  wf={"contracts_delve": True}, **EX), {"autofire": "early"}),
    ("delve, armed target", dict(floor=59, exp=0, plenty=1100, saving="target Gild armed",
                                 wf={"contracts_delve": True}, **EX), {"autofire": "off"}),
    ("delve live down to excess-range", dict(floor=59, exp=1300, plenty=960, delve_live=True,
                                             wf={"contracts_delve": True}, **EX), {"autofire": "early"}),
    ("delve, both empty", dict(floor=59, exp=1300, plenty=0, transmuter=0, delve_live=True,
                               wf={"contracts_delve": True}, **EX), {"autofire": "exp"}),
    # --- test_destructive_bombs_from_floor_60 / test_guessed_deep_floor_changes_nothing
    # owner 2026-12-11: deep runs fire a stock in excess (Exp 1300 >= 1050) before Mega
    ("floor 60: Exp in excess first", dict(floor=60, exp=1300, wf={"auto_prestige": False}),
     {"autofire": "exp", "chain": "running"}),
    ("floor 60: destructive", dict(floor=60, exp=900, wf={"auto_prestige": False}), {"autofire": "mega", "chain": "running"}),
    # owner 2026-12-10: in prestige runs the Exp Bomb comes before the destruct floor
    ("prestige run, floor 61: Exp", dict(floor=61, exp=1300), {"autofire": "exp"}),
    ("prestige run, floor 61, Exp empty: destructive", dict(floor=61, exp=0, mega=500),
     {"autofire": "mega"}),
    ("floor 59: Exp", dict(floor=59, exp=1300), {"autofire": "exp"}),
    ("parked deep: off", dict(floor=64, exp=0, star=True, parked=64), {"autofire": "off"}),
    ("more Infinity", dict(floor=64, mega=1370, infinity=1380), {"autofire": "infinity"}),
    ("Infinity until below min", dict(floor=64, applied="infinity", mega=1380, infinity=60),
     {"autofire": "infinity"}),
    ("both low: Founders", dict(floor=64, applied="mega", mega=30, infinity=40), {"autofire": "founders"}),
    ("Founders until 3x min", dict(floor=64, applied="founders", mega=100, infinity=40), {"autofire": "founders"}),
    ("back from Founders", dict(floor=64, applied="founders", mega=150, infinity=40), {"autofire": "mega"}),
    ("guessed 64 keeps applied bomb", dict(floor=64, exact=False, guess=64, applied="exp", exp=500),
     {"autofire": "exp", "chain": None, "drone_mode": "off"}),   # Grainbow off: no pause wanted
    ("exact 64 switches", dict(floor=64, applied="exp", exp=500, wf={"grainbow_fire": False,
                                                                     "auto_prestige": False}),
     {"autofire": "mega", "chain": "running", "drone_mode": "off"}),
    ("guessed 64, destructive kept", dict(floor=64, exact=False, guess=64, applied="mega"), {"autofire": "mega"}),
    # --- guessed floors: unknown, as legacy since 0c39cd6 (the applied bomb or its slot stays)
    ("guessed 45 keeps Plenty", dict(floor=None, exact=False, guess=45, applied="plenty", exp=400, plenty=900),
     {"autofire": "early", "floor_exact": False}),
    ("guessed floor keeps Exp", dict(floor=None, exact=False, guess=30, applied="exp", exp=90, star=True,
                                          parked=30), {"autofire": "exp"}),
    # --- test_drone_pause: hunting gate, hunt_bomb, guessed floor
    ("hunting, Transmuter in excess", dict(floor=30, transmuter=1100, wf={"grainbow_fire": True},
                                           strategy=RAINBOW),
     {"autofire": "transmuter", "chain": "running", "drone_mode": "grainbow"}),
    ("hunting, Transmuter short", dict(floor=30, transmuter=1000, wf={"grainbow_fire": True},
                                       strategy=RAINBOW),
     {"autofire": "off", "drone_mode": "grainbow"}),
    ("hunting, Transmuter hysteresis", dict(floor=30, transmuter=960, applied="transmuter",
                                            wf={"grainbow_fire": True}, strategy=RAINBOW),
     {"autofire": "transmuter"}),
    # owner 2026-12-06: star hunting spends Exp in excess from STAR_EXP_MIN_FLOOR, Grainbow or not
    ("star hunting, Exp in excess", dict(floor=27, star=True, parked=27, exp=1100, transmuter=1100,
                                         wf={"grainbow_fire": True}, cfg={"star_exp_min_floor": 25},
                                         strategy=RAINBOW),
     {"autofire": "exp", "drone_mode": "grainbow"}),
    ("star hunting, Exp hysteresis", dict(floor=27, star=True, parked=27, exp=960, slot="exp", memory="exp",
                                          wf={"grainbow_fire": True}, cfg={"star_exp_min_floor": 25},
                                          strategy=RAINBOW),
     {"autofire": "exp"}),
    ("star hunting, Exp short", dict(floor=27, star=True, parked=27, exp=1000, transmuter=1100,
                                     wf={"grainbow_fire": True}, cfg={"star_exp_min_floor": 25},
                                     strategy=RAINBOW),
     {"autofire": "transmuter"}),
    ("star hunting below the Exp floor", dict(floor=22, star=True, parked=22, exp=1600, transmuter=1100,
                                              wf={"grainbow_fire": True}, cfg={"star_exp_min_floor": 25},
                                              strategy=RAINBOW),
     {"autofire": "transmuter"}),
    ("star Exp allowance off", dict(floor=27, star=True, parked=27, exp=1600, transmuter=1100,
                                    wf={"grainbow_fire": True}, cfg={"star_exp_min_floor": 0},
                                    strategy=RAINBOW),
     {"autofire": "transmuter"}),
    ("not parked: no star Exp", dict(floor=27, exp=1600, transmuter=1100,
                                     wf={"grainbow_fire": True}, cfg={"star_exp_min_floor": 25},
                                     strategy=RAINBOW),
     {"autofire": "transmuter"}),
    ("floor 31: not hunting", dict(floor=31, exp=500, wf={"grainbow_fire": True}),
     {"chain": "running", "drone_mode": "off"}),
    # owner 2026-12-11: CHAIN_RUN_FLOOR 55 - Chain runs from floor 55 down
    ("Chain from floor 55", dict(floor=55, exp=500, cfg={"chain_floor": 55}, strategy=CHAIN_55),
     {"chain": "running"}),
    ("Chain paused on 54", dict(floor=54, exp=500, cfg={"chain_floor": 55}, strategy=CHAIN_55),
     {"chain": "paused"}),
    ("Chain default: the destruct floor", dict(floor=59, exp=500, strategy=CHAIN_PAUSED),
     {"chain": "paused"}),
    # owner 2026-12-09: upgrade buying off (no-upgrades challenge) keeps Chain unpaused everywhere
    ("upgrades off: Chain kept running", dict(floor=31, exp=500, wf={"grainbow_fire": True},
                                             strategy={"chain": {"always_running": True}}),
     {"chain": "running", "drone_mode": "off"}),
    ("upgrades off, guessed floor", dict(floor=None, exact=False, guess=20,
                                         strategy={"chain": {"always_running": True}}),
     {"chain": None}),
    ("just released", dict(floor=5, release_until=NOW + 60, wf={"grainbow_fire": True},
                           strategy=RAINBOW),
     {"drone_mode": "off", "chain": "running"}),
    ("hunting unknown keeps", dict(floor=None, exact=False, guess=20, applied="transmuter",
                                   wf={"grainbow_fire": True}, strategy=RAINBOW),
     {"autofire": "transmuter", "drone_mode": None, "chain": None}),
    ("paused rainbow floor keeps the pause", dict(floor=40, drone_mode="grainbow", rainbow=12.0,
                                                  wf={"grainbow_fire": True}, strategy=RAINBOW),
     {"drone_mode": None, "floor_owner": "grainbow", "floor_guard": "suspended", "desired_floor": 40}),
    # --- test_targets: farming owns the floor, star chase paused
    ("target farms", dict(floor=40, exp=500, target_floor=40, target_hold="Gild", plenty=500, transmuter=800),
     {"floor_owner": "target", "desired_floor": 40, "floor_guard": "suspended", "autofire": "transmuter"}),
    ("target farms, Transmuter empty", dict(floor=40, target_floor=40, target_hold="Gild", transmuter=0),
     {"autofire": "plenty"}),
    ("target farms, Plenty capped", dict(floor=40, target_floor=40, target_hold="Gild", plenty=1060,
                                         transmuter=500), {"autofire": "plenty"}),
    ("target farm pulse", dict(floor=40, target_floor=40, target_hold="Gild", cfg={"farm_pulse": True}),
     {"autofire": "pulse"}),
    ("target farms a guessed floor", dict(floor=None, exact=False, guess=44, target_floor=40, target_hold="G",
                                          transmuter=800), {"autofire": "transmuter"}),
    ("armed target pauses star chase", dict(floor=22, star=True, parked=22, target_hold="Gild"),
     {"floor_owner": "floor_auto", "floor_guard": "on"}),
    # --- priorities and time boxes
    ("star chase", dict(floor=22, star=True, parked=22), {"floor_owner": "star", "desired_floor": 22,
                                                          "floor_guard": "suspended"}),
    # owner 2026-12-05: a star chase may leave a contract floor (CONTRACT_HOLD_BEATS_STAR False)
    ("star outranks contract", dict(floor=10, star=True, parked=22, hold_until=NOW + 30),
     {"floor_owner": "star", "desired_floor": 22}),
    ("expired contract hold", dict(floor=10, star=True, parked=22, hold_until=NOW - 1),
     {"floor_owner": "star"}),
    ("target outranks all", dict(floor=40, star=True, parked=22, hold_until=NOW + 30, target_floor=40,
                                 target_hold="G", drone_mode="grainbow", rainbow=5.0), {"floor_owner": "target"}),
    ("grainbow outranks contract", dict(floor=12, hold_until=NOW + 30, drone_mode="rainbow", rainbow=5.0),
     {"floor_owner": "grainbow"}),
    ("floor Auto free", dict(floor=12), {"floor_owner": "floor_auto", "desired_floor": arbiter.FREE, "floor_guard": "on",
                                 "star_move": "allowed"}),
    ("Smart Craft trip", dict(floor=12, star=True, parked=22, trip=True),
     {"floor_owner": "smart_craft", "floor_guard": "suspended"}),
    ("contract hold, floor not read", dict(floor=None, exact=False, guess=30, hold_until=NOW + 30),
     {"floor_owner": "contract", "desired_floor": arbiter.HOLD, "star_move": "allowed"}),
    ("star may move off a contract floor", dict(floor=10, star=True, parked=22, hold_until=NOW + 30),
     {"star_move": "allowed"}),
    ("old counts are unknown", dict(floor=40, exp=500, applied="plenty", stale_counts=True),
     {"autofire": "early"}),
    ("fresh counts", dict(floor=40, exp=500, applied="plenty"), {"autofire": "exp"}),
    ("Pause after current", dict(floor=12, paused=True), {"floor_owner": "floor_auto", "floor_guard": "suspended"}),
]


class DecideTableTest(unittest.TestCase):
    def test_cases(self):
        for name, kwargs, want in CASES:
            with self.subTest(name):
                d = run(make(**kwargs))
                got = {k: getattr(d, k) for k in want}
                self.assertEqual(got, want, f"{name}: because {d.because}")
                self.assertTrue(d.because)

    def test_guess_never_escalates(self):
        """Owner rule by construction: on a guessed floor auto-fire only stays or goes off."""
        for guess, applied, exp in itertools.product((None, 5, 19, 38, 45, 64), (None, "off", "plenty", "exp",
                                                                                   "mega", "founders"),
                                                     (None, 0, 150, 400, 1100)):
            d = run(make(floor=None, exact=False, guess=guess, applied=applied, exp=exp, plenty=1100,
                         mega=500, infinity=500, wf={"grainbow_fire": True}, strategy=RAINBOW))
            same = "early" if applied in arbiter.EARLY else applied
            self.assertIn(d.autofire, (applied, same, "off", None), (guess, applied, exp, d.because))
            self.assertIsNone(d.chain)
            self.assertIsNone(d.drone_mode)

    def test_intents_expire_only_at_real_deadlines(self):
        b = make(floor=10, star=True, parked=22, target_floor=40, target_hold="G", hold_until=NOW + 30,
                 drone_mode="grainbow", rainbow=10.0)
        intents = {i.owner: i for i in arbiter.intents_from(b, NOW)}
        self.assertIsNone(intents["star"].expires)          # until the owner clears its flag
        self.assertIsNone(intents["target"].expires)
        self.assertEqual(intents["contract"].expires, NOW + 30)
        self.assertEqual(intents["grainbow"].expires, NOW - 10 + arbiter.GRAINBOW_HOLD_S)
        b = make(floor=10, star=True, parked=22, hold_until=NOW + 30, drone_mode="grainbow", rainbow=10.0)
        intents = arbiter.intents_from(b, NOW)
        later = arbiter.decide(b, intents, NOW + arbiter.GRAINBOW_HOLD_S)
        self.assertEqual(later.floor_owner, "star")
        self.assertTrue(any("contract expired" in line or "intent contract expired" in line
                            for line in later.because), later.because)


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
        self.assertEqual(d.autofire, "mega")
        text = " | ".join(d.because)
        self.assertIn("hysteresis seeded from the slot: mega is firing (memory: empty, e.g. after a restart)", text)
        self.assertIn("no needless switch to infinity", text)
        d = run(make(floor=64, mega=1332, infinity=1435))                  # nothing known applied
        self.assertEqual(d.autofire, "infinity")

    def test_drone_switch_settles_before_it_counts(self):
        d = run(make(floor=20, wf={"grainbow_fire": True}, strategy=RAINBOW))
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
            self.assertEqual(rec["decision"]["autofire"], "early")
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
        d = run(make(floor=12, drone_mode="grainbow", rainbow=5.0))
        self.assertEqual(arbiter.compare_star(d, "skip (drone-paused rainbow floor)"), [])
        d = run(make(floor=22, star=True, parked=22))
        self.assertEqual(arbiter.compare_star(d, "moved to floor 22"), [])
        self.assertEqual(len(arbiter.compare_star(d, "paused for a targeted upgrade")), 1)

    def test_a_shadow_decision_never_publishes_the_mine_hold_permission(self):
        """Review follow-up 1, F4/F5: only the floor check may grant or clear
        the hold permission; a journaled decision (shadow, star or pre-step)
        leaves state.mine_holds_allowed alone."""
        d = run(make(floor=70))
        snap = make(floor=70)
        for permission in (False, True):
            for answer in (True, False, None):
                with mock.patch.object(state, "mine_holds_allowed", permission), \
                        mock.patch.object(arbiter, "write_journal"):
                    arbiter._finish("star_floor", NOW, "", {}, dataclasses.replace(d, mine_holds=answer),
                                    [], [], [], snap, [], None)
                    self.assertIs(state.mine_holds_allowed, permission, answer)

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
                self.assertIn("[ARBITER] shadow differs (exp_autofire): autofire legacy=exp arbiter=mega", logs[0])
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
