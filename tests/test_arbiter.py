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
         release_until=0.0, trip=False, paused=False):
    """Beliefs as features.beliefs.snapshot() returns them."""
    wf = dict(wf or {})
    b = {
        "floor": Belief(floor, "detect_floor:banner" if exact else "detect_floor:look stale", NOW - 5,
                        exact and floor is not None),
        "floor_guess": Belief(floor if exact else guess, "guess", NOW - 60, exact and floor is not None),
        "applied": Belief(applied, "floors._applied (memory)", NOW - 60),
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
        b[f"bombs.{name}"] = Belief(value, "bomb panel", NOW)
    for name in beliefs.WATCHED_WORKFLOWS:
        b[f"wf.{name}"] = Belief(wf.get(name, name == "auto_prestige"), "state.workflows", NOW)
    return b


def run(b):
    return arbiter.decide(b, arbiter.intents_from(b, NOW), NOW)


EX = {"cfg": {"resource_min": "excess"}}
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
                                        wf={"auto_prestige": False}, **EX), {"autofire": "early"}),
    ("deep run, no excess", dict(floor=59, exp=1300, plenty=800, transmuter=700, world1_done=True,
                                 wf={"auto_prestige": False}, **EX), {"autofire": "exp"}),
    ("parked: no resource bombs", dict(floor=29, exp=200, star=True, parked=29), {"autofire": "off"}),
    ("parked Exp hysteresis", dict(floor=29, exp=150, applied="exp", star=True, parked=29), {"autofire": "exp"}),
    ("parked Exp ends", dict(floor=29, exp=90, applied="exp", star=True, parked=29), {"autofire": "off"}),
    ("resource bombs off", dict(floor=30, exp=100, cfg={"resource_bombs": False}), {"autofire": "off"}),
    ("resource bombs off, Exp", dict(floor=38, exp=100, cfg={"resource_bombs": False}), {"autofire": "exp"}),
    ("resource bombs off, unknown floor", dict(floor=None, exact=False, applied="plenty",
                                               cfg={"resource_bombs": False}), {"autofire": "off"}),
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
    ("floor 60: destructive", dict(floor=60, exp=1300), {"autofire": "mega", "chain": "running"}),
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
    ("exact 64 switches", dict(floor=64, applied="exp", exp=500, wf={"grainbow_fire": False}),
     {"autofire": "mega", "chain": "running", "drone_mode": "off"}),
    ("guessed 64, destructive kept", dict(floor=64, exact=False, guess=64, applied="mega"), {"autofire": "mega"}),
    # --- owner rule on shallow guesses (legacy acts on these: see test_legacy_acts_on_a_guess)
    ("guessed 45 keeps Plenty", dict(floor=None, exact=False, guess=45, applied="plenty", exp=400, plenty=900),
     {"autofire": "plenty", "floor_exact": False}),
    ("guessed floor may switch off", dict(floor=None, exact=False, guess=30, applied="exp", exp=90, star=True,
                                          parked=30), {"autofire": "off"}),
    # --- test_drone_pause: hunting gate, hunt_bomb, guessed floor
    ("hunting, Transmuter in excess", dict(floor=30, transmuter=1100, wf={"grainbow_fire": True}),
     {"autofire": "transmuter", "chain": "running", "drone_mode": "grainbow"}),
    ("hunting, Transmuter short", dict(floor=30, transmuter=1000, wf={"grainbow_fire": True}),
     {"autofire": "off", "drone_mode": "grainbow"}),
    ("hunting, Transmuter hysteresis", dict(floor=30, transmuter=960, applied="transmuter",
                                            wf={"grainbow_fire": True}), {"autofire": "transmuter"}),
    ("floor 31: not hunting", dict(floor=31, exp=500, wf={"grainbow_fire": True}),
     {"chain": "paused", "drone_mode": "off"}),
    ("just released", dict(floor=5, release_until=NOW + 60, wf={"grainbow_fire": True}),
     {"drone_mode": "off", "chain": "paused"}),
    ("hunting unknown keeps", dict(floor=None, exact=False, guess=20, applied="transmuter",
                                   wf={"grainbow_fire": True}), {"autofire": "transmuter", "drone_mode": None,
                                                                 "chain": None}),
    ("paused rainbow floor keeps the pause", dict(floor=40, drone_mode="grainbow", rainbow=12.0,
                                                  wf={"grainbow_fire": True}),
     {"drone_mode": None, "floor_owner": "grainbow", "floor_guard": "on", "desired_floor": 40}),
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
    ("contract outranks star", dict(floor=10, star=True, parked=22, hold_until=NOW + 30),
     {"floor_owner": "contract", "desired_floor": 10}),
    ("expired contract hold", dict(floor=10, star=True, parked=22, hold_until=NOW - 1),
     {"floor_owner": "star"}),
    ("target outranks all", dict(floor=40, star=True, parked=22, hold_until=NOW + 30, target_floor=40,
                                 target_hold="G", drone_mode="grainbow", rainbow=5.0), {"floor_owner": "target"}),
    ("grainbow outranks contract", dict(floor=12, hold_until=NOW + 30, drone_mode="rainbow", rainbow=5.0),
     {"floor_owner": "grainbow"}),
    ("floor Auto free", dict(floor=12), {"floor_owner": "floor_auto", "desired_floor": None, "floor_guard": "on"}),
    ("Smart Craft trip", dict(floor=12, star=True, parked=22, trip=True),
     {"floor_owner": "smart_craft", "floor_guard": "suspended"}),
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
                         mega=500, infinity=500, wf={"grainbow_fire": True}))
            same = "early" if applied in arbiter.EARLY else applied
            self.assertIn(d.autofire, (applied, same, "off", None), (guess, applied, exp, d.because))
            self.assertIsNone(d.chain)
            self.assertIsNone(d.drone_mode)

    def test_intents_are_time_boxed(self):
        b = make(floor=10, star=True, parked=22)
        intents = arbiter.intents_from(b, NOW)
        self.assertEqual([i.owner for i in intents], ["star"])
        later = arbiter.decide(b, intents, NOW + arbiter.LEASE_S + 1)   # nobody renewed the lease
        self.assertEqual(later.floor_owner, "floor_auto")
        self.assertTrue(any("expired" in line for line in later.because))


class LegacyParityTest(unittest.TestCase):
    """arbiter.wanted() is a faithful port of floors.wanted_bomb()."""

    def test_wanted_matches_legacy_grid(self):
        from features import floors
        floors.reset_after_prestige()
        cfg = dict(CFG)
        try:
            grid = itertools.product((None, 5, 19, 30, 38, 59, 64), (None, 0, 50, 150, 350, 960, 1100),
                                     (None, "exp", "plenty", "off", "mega", "founders"), (False, True),
                                     (None, 700, "excess"), ("", "saving for X", "target X armed"),
                                     ((None, None), (690, 650), (1100, 200), (960, 0)))
            with mock.patch.object(floors.s, "BOMB_EXCESS", 1050), \
                    mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100), \
                    mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 60):
                n = 0
                for floor, exp, applied, parked, rmin, saving, (plenty, trans) in grid:
                    floors._applied = applied
                    floors._last_exp_count = None
                    floors._last_early.clear()
                    floors._last_early.update({k: v for k, v in (("plenty", plenty), ("transmuter", trans))
                                               if v is not None})
                    early = {"plenty": plenty, "transmuter": trans}
                    legacy = floors.wanted_bomb(floor, exp, parked=parked, resource_min=rmin, saving=saving)
                    mine = arbiter.wanted(floor, exp, applied, early, {**cfg, "resource_min": rmin},
                                          parked=parked, saving=saving)
                    self.assertEqual(mine, legacy, (floor, exp, applied, parked, rmin, saving, plenty, trans))
                    n += 1
                self.assertGreater(n, 10000)
        finally:
            floors.reset_after_prestige()
            floors._last_early.clear()

    def test_helpers_match_legacy(self):
        from features import floors
        floors.reset_after_prestige()
        try:
            with mock.patch.object(floors.s, "BOMB_EXCESS", 1050), \
                    mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100), \
                    mock.patch.object(floors.s, "BOMB_DESTRUCT_MIN", 50):
                for applied in (None, "plenty", "transmuter", "mega", "infinity", "founders", "pulse"):
                    for p, t in itertools.product((None, 0, 940, 960, 1060), repeat=2):
                        floors._applied = applied
                        floors._last_early.clear()
                        floors._last_early.update({k: v for k, v in (("plenty", p), ("transmuter", t))
                                                   if v is not None})
                        early = {"plenty": p, "transmuter": t}
                        self.assertEqual(arbiter.farm_bomb(early, applied, 1050, 100), floors.farm_bomb())
                        self.assertEqual(arbiter.hunt_bomb(early, applied, 1050, 100), floors.hunt_bomb())
                    for m, i in itertools.product((None, 30, 60, 150, 200), repeat=2):
                        floors._last_destruct.clear()
                        floors._last_destruct.update({k: v for k, v in (("mega", m), ("infinity", i))
                                                      if v is not None})
                        self.assertEqual(arbiter.pick_destruct(applied, {"mega": m, "infinity": i}, 50),
                                         floors.pick_destruct())
        finally:
            floors.reset_after_prestige()
            floors._last_early.clear()
            floors._last_destruct.clear()

    def test_legacy_acts_on_a_guess(self):
        """The disagreement the port found: legacy takes the deepest floor
        reached as the floor when detect_floor is stale and switches Plenty
        to Exp on it (it only refuses guesses of 60+); the arbiter keeps
        Plenty until the floor is read."""
        from features import floors
        floors.reset_after_prestige()
        try:
            floors._max_floor = 45
            floors._applied = "plenty"
            with mock.patch("features.detect_floor.known_floor", return_value=None), \
                    mock.patch.object(floors.state, "star_floor_active", False, create=True):
                self.assertEqual(floors.current_floor(), 45)
                self.assertEqual(floors.wanted_bomb(floors.current_floor(), 400), "exp")
            d = run(make(floor=None, exact=False, guess=45, applied="plenty", exp=400))
            self.assertEqual(d.autofire, "plenty")
        finally:
            floors.reset_after_prestige()


class ShadowTest(unittest.TestCase):
    def test_compare_and_journal(self):
        d = run(make(floor=64, exact=False, guess=64, applied="exp", exp=500))
        diffs, notes = arbiter.compare(d, {"autofire": "exp", "chain": None, "drone": "off"}, "", "exp")
        self.assertEqual(diffs, [])
        diffs, _ = arbiter.compare(d, {"autofire": "mega"}, "staying on a star floor (Auto-catch)", "exp")
        self.assertEqual(len(diffs), 2)   # auto-fire and floor guard
        # "early" and the applied resource bomb are the same slot
        d = run(make(floor=30, exp=100, applied="plenty"))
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

    def test_shadow_check_logs_only_on_disagreement(self):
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
            pre = beliefs.snapshot(NOW)
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")), \
                    mock.patch("features.floor_auto._blocked", return_value=""):
                floors.last_trace.clear()
                floors.last_trace.update(autofire="mega", chain="running", drone="off")
                rec = arbiter.shadow_check(pre, {}, "unchanged", logs.append, now=NOW)
                self.assertEqual(rec["differs"], [])
                self.assertEqual(logs, [])
                self.assertEqual(rec["beliefs"]["floor"]["value"], 64)
                floors.last_trace["autofire"] = "exp"
                rec = arbiter.shadow_check(pre, {}, "switched to exp", logs.append, now=NOW)
                self.assertEqual(len(logs), 1)
                self.assertIn("[ARBITER] shadow differs: autofire legacy=exp arbiter=mega", logs[0])
                with open(os.path.join(tmp, "d.jsonl"), encoding="utf-8") as fh:
                    self.assertEqual(len(fh.readlines()), 2)
                out = arbiter.latest(now=NOW + 10)
                self.assertEqual(out["age_s"], 10.0)
                self.assertEqual(out["beliefs"]["floor"]["age_s"], 13.0)
        finally:
            for k, v in saved.items():
                setattr(state, k, v)
            floors.reset_after_prestige()
            floors._last_destruct.clear()
            floors.last_trace.clear()
            arbiter._latest = None

    def test_snapshot_reads_without_writing(self):
        from features import floors
        floors.reset_after_prestige()
        try:
            with mock.patch.object(state, "current_floor", 20, create=True), \
                    mock.patch.object(state, "current_floor_stale", True, create=True), \
                    mock.patch.object(state, "star_floor_active", True, create=True):
                floors._parked_floor = 22
                snap = beliefs.snapshot(NOW, {"resource_min": None})
                self.assertFalse(snap["floor"].exact)
                self.assertEqual((snap["floor_guess"].value, snap["floor_guess"].exact), (22, False))
                self.assertEqual(floors._parked_floor, 22)
                self.assertTrue(state.star_floor_active)
        finally:
            floors.reset_after_prestige()


if __name__ == "__main__":
    unittest.main()
