"""Arbiter cutover step 2 (settings.ARBITER_AUTOFIRE, experiment branch
exp/arbiter-cutover): with "on", floors.manage_autofire takes the bomb from
arbiter.decide() and keeps its own screen reads and taps; legacy's choice is
journaled as the reverse shadow.

- Equivalence: every manage_autofire scenario of tests/test_autoplay.py (and
  the legacy agreement case of tests/test_arbiter.py, the plain farming case
  of tests/test_targets.py) taps the same with "off" and "on". Where the
  original test mocks a legacy policy function (wanted_bomb, pick_destruct),
  the scenario gives the real inputs that mock stood for (charge counts),
  because the arbiter does not call those wrappers.
- Divergence: stale counts: the arbiter's choice is actuated and the legacy
  choice is journaled ("[ARBITER] legacy would differ"). The slot read after
  a restart and memory against the screen on a guessed floor diverged too
  until fix/legacy-guess-slot (legacy reads the slot first); they now agree.
- Guard rails: an arbiter exception or no choice falls back to legacy for
  that check, logged at most every 10 minutes.
"""
import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from unittest import mock

import cv2

import config.app_state as state
from features import arbiter, floors
from tests.test_autoplay import DATA


def frame(name):
    img = cv2.imread(str(DATA / (name if "/" in name else f"floors/{name}.png")))
    assert img is not None, name
    return img


def scenario(img, *, exact=None, guess=None, applied=None, counts=None, last_exp=None, last_early=None,
             last_destruct=None, panel_age=0.0, target_floor=None, wf=None, resource_min=None, star=False):
    """One manage_autofire check as a dict (see run())."""
    return {"img": img, "exact": exact, "guess": guess, "applied": applied, "counts": dict(counts or {}),
            "last_exp": last_exp, "last_early": dict(last_early or {}), "last_destruct": dict(last_destruct or {}),
            "panel_age": panel_age, "target_floor": target_floor, "wf": dict(wf or {}),
            "resource_min": resource_min, "star": star}


class _Run:
    """Runs scenarios against the real manage_autofire with game I/O faked."""

    def check(self, sc, mode, shadow=False, logs=None):
        """(taps, result, logs, journal record or None) for one check with
        settings.ARBITER_AUTOFIRE = `mode`."""
        floors.reset_after_prestige()
        floors.last_trace.clear()
        floors._world1_done = True          # no floor panel read
        floors._applied = sc["applied"]
        floors._last_exp_count = sc["last_exp"]
        floors._last_early.clear()
        floors._last_early.update(sc["last_early"])
        floors._last_destruct.clear()
        floors._last_destruct.update(sc["last_destruct"])
        floors._panel_read_ts = time.time() - sc["panel_age"] if sc["panel_age"] else 0.0
        floors._delve_live = False
        taps, logs = [], ([] if logs is None else logs)
        counts = sc["counts"]
        img = sc["img"]
        rec = None
        with ExitStack() as st, tempfile.TemporaryDirectory() as tmp:
            p = st.enter_context
            p(mock.patch.object(floors.s, "ARBITER_AUTOFIRE", mode, create=True))
            p(mock.patch("features.detect_floor.known_floor", return_value=sc["exact"]))
            p(mock.patch.object(floors, "current_floor",
                                return_value=sc["exact"] if sc["exact"] else sc["guess"]))
            p(mock.patch.object(floors, "_bomb_count", side_effect=lambda _img, name: counts.get(name)))
            p(mock.patch("features.drone_pause.fix_toggles"))
            p(mock.patch("features.drone_pause.set_mode"))
            p(mock.patch("features.drone_suits.settle",
                        return_value={"status": "shadow", "want": None, "hold_s": 0.0,
                                      "fails": 0, "why": ""}))
            p(mock.patch("features.drone_pause._last_mode", None))
            p(mock.patch("features.catcher.rainbow_lasting", return_value=0.0))
            p(mock.patch("features.catcher.rainbow_burst", return_value=(False, None)))
            p(mock.patch("features.floor_auto._blocked", return_value=""))
            p(mock.patch("features.targets.saving", return_value=""))
            p(mock.patch("features.metrics.record"))
            p(mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")))
            for name, value in (("current_floor", sc["exact"]), ("current_floor_stale", not sc["exact"]),
                                ("star_floor_active", sc.get("star", False)), ("target_floor", sc["target_floor"]),
                                ("target_hold", ""), ("floor_hold_until", 0.0), ("grainbow_release_until", 0.0),
                                ("smart_craft_trip", False), ("automation_paused", False),
                                ("workflows", {k: {"enabled": v} for k, v in sc["wf"].items()})):
                p(mock.patch.object(state, name, value, create=True))
            result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                            logs.append, resource_min=sc["resource_min"])
            if shadow:
                rec = arbiter.shadow_check(None, {"resource_min": sc["resource_min"]}, result, logs.append)
        return taps, result, logs, rec

    def tearDown(self):
        floors.reset_after_prestige()
        floors.last_trace.clear()
        floors.last_decision = None
        floors._last_early.clear()
        floors._last_destruct.clear()
        floors._last_exp_count = None
        floors._panel_read_ts = 0.0
        floors._arbiter_fallback_logged = 0.0
        arbiter._latest = None
        arbiter._last_diffs.clear()


# name -> scenario that must tap the same with ARBITER_AUTOFIRE off and on
EQUIVALENT = {
    # test_autoplay.test_autofire_state_is_read_from_the_screen: Mega remembered, the
    # slot shows Founders on floor 64 (mocks: wanted "destruct", pick "mega").
    "screen beats memory (founders shown, mega remembered)":
        dict(img="autofire_on_founders", exact=64, applied="mega", last_destruct={"mega": 1000, "infinity": 10}),
    # test_autoplay.test_guessed_deep_floor_changes_nothing, read floor 64 (mock: pick "mega").
    "read deep floor switches to mega":
        dict(img="autofire_on_founders", exact=64, applied="exp", last_destruct={"mega": 1000, "infinity": 10}),
    # same test, guessed floor 64 with the slot and the memory agreeing (Exp firing).
    "guessed deep floor keeps exp":
        dict(img="autofire_on_exp_spark", guess=64, applied="exp", last_exp=900, panel_age=5,
             last_destruct={"mega": 1000, "infinity": 10}),
    # test_arbiter.LegacyAgreementTest: guessed floor 45 keeps Plenty.
    "guessed floor 45 keeps plenty":
        dict(img="autofire_on_plenty", guess=45, applied="plenty", last_exp=400, panel_age=5),
    # test_targets.test_plain_farming...: a target farms floor 44 -> Transmuter on plain auto-fire.
    "target farming puts the transmuter on":
        dict(img="autofire_on_plenty", exact=44, applied="plenty", target_floor=44,
             counts={"plenty": 600, "transmuter": 700}),
    # floor read, Exp in stock above the tier: Exp from Plenty.
    "read floor 40 with exp stock switches to exp":
        dict(img="autofire_on_plenty", exact=40, applied="plenty", counts={"exp": 1200}),
    # floor read, Exp already firing: unchanged.
    "exp already on stays":
        dict(img="autofire_on_exp_spark", exact=40, applied="exp", counts={"exp": 1200}),
    # Grainbow hunting on a cheap floor: auto-fire off unless the Transmuter is in excess.
    "grainbow hunting switches off":
        dict(img="autofire_on_plenty", exact=20, applied="plenty", wf={"grainbow_fire": True},
             counts={"exp": 1200, "plenty": 600, "transmuter": 600}, resource_min="excess"),
    # deep floor, Mega below the minimum: Founders.
    "both destructive bombs low -> founders":
        dict(img="autofire_on_mega", exact=70, applied="mega", counts={"mega": 20, "infinity": 30}),
}


class EquivalenceTest(_Run, unittest.TestCase):
    def test_same_taps_with_the_arbiter_on(self):
        for name, kw in EQUIVALENT.items():
            kw = dict(kw)
            sc = scenario(frame(kw.pop("img")), **kw)
            off = self.check(sc, "off")
            on = self.check(sc, "on")
            with self.subTest(name):
                self.assertEqual(on[0], off[0], f"taps differ: off={off[1]!r} on={on[1]!r}")
                self.assertEqual(on[1], off[1])
                self.assertFalse(any("falls back" in m for m in on[2]), on[2])

    def test_off_is_the_default_and_never_consults_the_arbiter(self):
        from config import registry, settings as s
        row = next(r for r in registry.SETTINGS if r.key == "ARBITER_AUTOFIRE")
        self.assertEqual((row.section, row.default, row.choices), ("arbiter", "off", ("off", "on")))
        if not (registry.__file__ and os.path.exists(os.path.join(os.path.dirname(registry.__file__),
                                                                  "user_settings.json"))):
            self.assertEqual(s.ARBITER_AUTOFIRE, "off")
        sc = scenario(frame("autofire_on_mega"), exact=64, counts={"mega": 1332, "infinity": 1435})
        with mock.patch.object(arbiter, "decide", side_effect=AssertionError("consulted")):
            taps, result, logs, _ = self.check(sc, "off")
        self.assertIsNone(floors.last_decision)
        self.assertNotIn("legacy_autofire", floors.last_trace)

    def test_setting_is_validated_and_exposed(self):
        from config import registry, validation
        rules = validation.SETTINGS["arbiter"]
        self.assertIn("ARBITER_AUTOFIRE", rules)
        validation.validate_settings({"arbiter": {"ARBITER_AUTOFIRE": "on"}})
        with self.assertRaises(ValueError):
            validation.validate_settings({"arbiter": {"ARBITER_AUTOFIRE": "maybe"}})
        field = registry.schema()["arbiter"]["fields"][0]
        self.assertEqual((field["key"], field["kind"], field["choices"]), ("ARBITER_AUTOFIRE", "choice", ["off", "on"]))
        ns = {}
        registry.apply_overrides({"arbiter": {"ARBITER_AUTOFIRE": "on"}}, ns)
        self.assertEqual(ns, {"ARBITER_AUTOFIRE": "on"})


STALE = dict(img="catcher/star_0.png", exact=10, applied="plenty", last_exp=1200, panel_age=900,
             wf={"auto_prestige": True})   # a prestige run: the Exp Bomb first (phase 0: missing = off)


def stale():
    """The bomb panel is closed (no slot or count read) and the last Exp count
    is 15 min old: legacy switches Plenty -> Exp on that count (opens the
    panel), the arbiter keeps Plenty."""
    kw = dict(STALE)
    return scenario(frame(kw.pop("img")), **kw)


class DivergenceTest(_Run, unittest.TestCase):
    def test_stale_counts_are_unknown(self):
        sc = stale()
        taps_off, result_off, _, _ = self.check(sc, "off")
        self.assertEqual(floors.last_trace["autofire"], "exp")
        self.assertNotEqual(taps_off, [])          # legacy opens the bomb panel to switch
        logs = []
        taps, result, logs, rec = self.check(sc, "on", shadow=True, logs=logs)
        # 2026-12-08: a closed panel is opened once to read the counts (the
        # toggle tap); the arbiter still switches nothing on stale counts.
        self.assertEqual(([t for t in taps if t != (816, 1302)], result), ([], "unchanged"))
        self.assertEqual(rec["mode"], "arbiter")
        self.assertEqual(rec["legacy"]["legacy_autofire"], "exp")
        self.assertEqual(rec["differs"], ["autofire legacy=exp arbiter=early"])
        self.assertTrue(any("too old: unknown" in line for line in rec["decision"]["because"]))
        self.assertTrue(any(m.startswith("[ARBITER] legacy would differ (exp_autofire)") for m in logs), logs)


class SlotFirstAgreementTest(_Run, unittest.TestCase):
    """Fixed on fix/legacy-guess-slot: legacy reads the slot before deciding,
    so the two former divergence cases now agree (no auto-fire difference)."""

    def test_restart_slot_seeds_the_choice(self):
        """After a restart (no memory) the slot shows Mega: both keep Mega
        (legacy used to switch to Infinity, more charges)."""
        sc = scenario(frame("autofire_on_mega"), exact=64, counts={"mega": 1332, "infinity": 1435})
        for mode in ("off", "on"):
            taps, result, _, rec = self.check(sc, mode, shadow=True)
            with self.subTest(mode):
                self.assertEqual((taps, result), ([], "unchanged"))
                self.assertEqual(floors._applied, "mega")
                self.assertEqual([d for d in rec["differs"] if d.startswith("autofire")], [])

    def test_guessed_floor_keeps_the_bomb_on_screen(self):
        """Guessed floor, the slot shows Founders, memory says Exp: both keep
        Founders (legacy used to re-apply Exp from memory)."""
        sc = scenario(frame("autofire_on_founders"), guess=64, applied="exp")
        for mode in ("off", "on"):
            taps, result, _, rec = self.check(sc, mode, shadow=True)
            with self.subTest(mode):
                self.assertEqual((taps, result), ([], "unchanged"))
                self.assertEqual([d for d in rec["differs"] if d.startswith("autofire")], [])


class GuardRailTest(_Run, unittest.TestCase):
    def test_arbiter_error_falls_back_to_legacy_logged_once_per_10_min(self):
        sc = stale()
        logs = []
        with mock.patch.object(arbiter, "decide", side_effect=RuntimeError("boom")):
            taps1, _, _, _ = self.check(sc, "on", logs=logs)
            self.assertIn("arbiter_fallback", floors.last_trace)
            taps2, _, _, _ = self.check(sc, "on", logs=logs)
        taps_off, _, _, _ = self.check(sc, "off")
        self.assertEqual(taps1, taps_off)                    # legacy's choice
        self.assertNotEqual(taps1, [])
        self.assertEqual(taps1, taps2)
        fallbacks = [m for m in logs if m.startswith("[ARBITER] auto-fire falls back to legacy (exp)")]
        self.assertEqual(len(fallbacks), 1, logs)
        floors._arbiter_fallback_logged -= floors.ARBITER_FALLBACK_LOG_S
        with mock.patch.object(arbiter, "decide", side_effect=RuntimeError("boom")):
            self.check(sc, "on", logs=logs)
        self.assertEqual(len([m for m in logs if "falls back" in m]), 2)

    def test_no_choice_falls_back_to_legacy(self):
        sc = stale()
        taps_off, _, _, _ = self.check(sc, "off")
        for bad in (None, arbiter.Decision(autofire=None), arbiter.Decision(autofire="pulse")):
            floors._arbiter_fallback_logged = 0.0
            logs = []
            with mock.patch.object(arbiter, "decide", return_value=bad):
                taps, _, logs, rec = self.check(sc, "on", shadow=True, logs=logs)
            with self.subTest(bad=bad):
                self.assertEqual(taps, taps_off)
                self.assertTrue(any("falls back to legacy" in m for m in logs), logs)
                self.assertIsNone(floors.last_decision)

    def test_shadow_mode_unchanged_when_off(self):
        logs = []
        _, _, logs, rec = self.check(stale(), "off", shadow=True, logs=logs)
        self.assertEqual(rec["mode"], "shadow")
        self.assertEqual(rec["differs"], ["autofire legacy=exp arbiter=early"])
        self.assertTrue(any(m.startswith("[ARBITER] shadow differs") for m in logs), logs)


class ReadyTest(unittest.TestCase):
    """tools/arbiter_journal.py --ready: the exit-criteria checklist."""

    @staticmethod
    def rec(i, differs=(), because=(), intents=(), floor=40, max_floor=None, target_floor=None, stage="exp_autofire"):
        return {"ts": 1000.0 + i, "time": f"2026-12-05 01:{i // 60:02d}:{i % 60:02d}", "stage": stage,
                "differs": list(differs), "decision": {"because": list(because)},
                "intents": [{"owner": o} for o in intents],
                "beliefs": {"floor": {"value": floor}, "max_floor": {"value": max_floor},
                            "target_floor": {"value": target_floor}}}

    def test_checklist(self):
        from tools import arbiter_journal as aj
        recs = [self.rec(i) for i in range(10)]
        recs[1] = self.rec(1, intents=["contract"])
        recs[2] = self.rec(2, intents=["grainbow"])
        recs[3] = self.rec(3, differs=["autofire legacy=infinity arbiter=mega"],
                           because=["hysteresis seeded from the slot: mega is firing (memory: empty)"])
        recs[4] = self.rec(4, differs=["autofire legacy=exp arbiter=early"])          # unexplained
        recs[5] = self.rec(5, differs=["star move legacy='moved to floor 36' arbiter=blocked (contract)"],
                           stage="star_floor")
        out = aj.readiness(recs, (), min_checks=5, max_unexplained=0.5)
        items = {label: ok for ok, label, _ in out["items"]}
        self.assertEqual(items, {"checks": True, "prestige": False, "contract jump": True, "Grainbow": True,
                                 "target farming": False, "unexplained auto-fire differences": True})
        self.assertFalse(out["ready"])
        self.assertEqual(len(out["unexplained"]), 1)
        self.assertEqual(sum(out["explained"].values()), 1)
        self.assertEqual(out["other"], {"star move": 1})
        # the missing events from the bot log inside the journal's window
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "bot.log")
            with open(log, "w", encoding="utf-8") as fh:
                fh.write("[2026-12-05 00:59:59] [WF] mark_prestige: new run started\n"       # before the window
                         "[2026-12-05 01:00:05] [WF] target_upgrade: farming floor 29 for ['Meteorite']\n")
            out = aj.readiness(recs, [log], min_checks=5, max_unexplained=0.5)
            self.assertFalse(out["ready"])
            recs.append(self.rec(11, floor=1))                                    # prestige: back on floor 1
            out = aj.readiness(recs, [log], min_checks=5, max_unexplained=0.5)
            self.assertTrue(out["ready"], out["items"])
            self.assertFalse(aj.readiness(recs, [log], min_checks=50)["ready"])
            self.assertFalse(aj.readiness(recs, [log], min_checks=5, max_unexplained=0.01)["ready"])
            path = os.path.join(tmp, "d.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(__import__("json").dumps(r) for r in recs) + "\n")
            with mock.patch("sys.stdout"):
                self.assertEqual(aj.main([path, "--ready", "--log", log, "--min-checks", "5",
                                          "--max-unexplained", "0.5"]), 0)
                self.assertEqual(aj.main([path, "--ready", "--log", log]), 1)

    def test_old_journal_explained_from_beliefs(self):
        from tools import arbiter_journal as aj
        rec = self.rec(0, differs=["autofire legacy=infinity arbiter=mega"])
        rec["beliefs"]["applied"] = {"value": "mega", "source": "auto-fire slot (screen)", "exact": True}
        rec["beliefs"]["applied_memory"] = {"value": None}
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[0][1])
        rec["beliefs"]["applied_memory"] = {"value": "mega"}
        self.assertIsNone(aj.explain(rec, rec["differs"][0]))
        rec["beliefs"]["bombs.exp"] = {"value": 1200, "exact": False}
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[1][1])

    def test_slot_first_legacy_no_longer_excuses_slot_and_guess_classes(self):
        """After fix/legacy-guess-slot legacy reads the slot first: a slot vs
        memory or guessed-floor difference is unexplained again (a bug);
        stale counts still explain one."""
        from tools import arbiter_journal as aj
        for because in (["hysteresis seeded from the slot: mega is firing (memory: empty)"],
                        ["owner rule: mega on a guessed floor refused, keep founders"]):
            rec = self.rec(0, differs=["autofire legacy=infinity arbiter=mega"], because=because)
            rec["beliefs"]["applied"] = {"value": "mega", "source": "auto-fire slot (screen)", "exact": True}
            rec["beliefs"]["applied_memory"] = {"value": None}
            self.assertIsNotNone(aj.explain(rec, rec["differs"][0]))
            rec["legacy"] = {"slot_first": True}
            self.assertIsNone(aj.explain(rec, rec["differs"][0]), because)
        rec["decision"]["because"] = ["bomb counts exp too old: unknown"]
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[1][1])

    def test_contract_hold_explains_only_the_expected_pair_with_the_facts(self):
        """F6: the hold reason must not excuse an unrelated mismatch."""
        from tools import arbiter_journal as aj
        because = ["contract floor hold with Deep Delve: the resource bomb keeps the slot "
                   "(early plenty)"]
        rec = self.rec(0, differs=["autofire legacy=exp arbiter=plenty"], because=because)
        self.assertIsNone(aj.explain(rec, rec["differs"][0]))        # no hold fact
        rec["beliefs"]["delve_live"] = {"value": True}
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[6][1])
        self.assertIsNone(aj.explain(rec, "autofire legacy=exp arbiter=off"))
        self.assertIsNone(aj.explain(rec, "drone state shows mega"))
        del rec["beliefs"]["delve_live"]
        rec["beliefs"]["floor_hold_until"] = {"value": 2000.0}      # ts is 1000
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[6][1])
        rec["beliefs"]["floor_hold_until"] = {"value": 500.0}       # hold expired
        self.assertIsNone(aj.explain(rec, rec["differs"][0]))


if __name__ == "__main__":
    unittest.main()


class ExpMinFloorGuessTest(_Run, unittest.TestCase):
    """Owner 2026-12-12 (EXP_MIN_FLOOR 60): a guessed floor counts too
    (coordinator: 68ce27a passed the cleared `floor`, so a guess never blocked)."""

    def run_guess(self, guess):
        sc = scenario(frame("autofire_on_exp_spark"), guess=guess, applied="exp", last_exp=2500,
                      counts={"exp": 2500, "plenty": 2900, "transmuter": 2000})
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 60, create=True):
            return self.check(sc, "on")

    def test_guessed_30_replaces_exp(self):
        taps, result, logs, _ = self.run_guess(30)
        self.assertIn("held below floor 60 (floor 30)", floors.last_trace.get("exp_floor", ""))
        self.assertNotEqual(floors.last_trace.get("autofire"), "exp")
        self.assertTrue(taps, (result, logs))

    def test_guessed_64_keeps_exp(self):
        taps, result, _, _ = self.run_guess(64)
        self.assertNotIn("exp_floor", floors.last_trace)
        self.assertEqual((taps, result), ([], "unchanged"))

    def test_exp_buff_below_the_floor_leaves_the_choice(self):
        """2026-12-12 23:36 live: the 3x Experience buff's Exp, blocked below
        EXP_MIN_FLOOR, fell back to "off" on star floor 46 for 11 min."""
        sc = scenario(frame("autofire_on_exp_spark"), exact=46, applied="plenty", last_exp=3200,
                      last_early={"plenty": 3200, "transmuter": 3200},
                      counts={"exp": 3200, "plenty": 3200, "transmuter": 3200}, star=True)
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 1000, create=True), \
                mock.patch.object(floors, "_parked_floor", 46), \
                mock.patch.object(floors, "exp_buff_autofire", return_value=True), \
                mock.patch.object(floors, "exp_buff_active", return_value=True):
            self.check(sc, "on")
        self.assertNotIn("exp_buff", floors.last_trace)
        self.assertNotIn(floors.last_trace.get("autofire"), ("exp", "off"))

    def test_blocked_helper(self):
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 60, create=True):
            self.assertTrue(floors.exp_floor_blocked(46))
            self.assertFalse(floors.exp_floor_blocked(60))
            self.assertFalse(floors.exp_floor_blocked(None))
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 0, create=True):
            self.assertFalse(floors.exp_floor_blocked(2))
