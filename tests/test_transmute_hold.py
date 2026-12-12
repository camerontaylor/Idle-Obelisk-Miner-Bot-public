import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core import tapper
from features import transmute_hold as th

DATA = Path(__file__).parent / "data" / "transmute_hold"
READY = {"on_mine": True, "rainbow": False, "panel": True,
         "selected": True, "slow": True, "counts": {"transmuter": 900, "plenty": 800},
         # the decision put Plenty on auto-fire and named the held Transmuter
         "auto": True, "slot": "plenty"}
HAND = {"bomb": "transmuter", "style": "hold"}
SLOT = "plenty"        # floors.last_decision[0].bomb: the bomb the decision put in the slot


class _Env:
    """Settings and state for a known floor with TRANSMUTE_HOLD set."""

    def __init__(self, view=None, hand=HAND, slot=SLOT, patch_hand=True, **over):
        self.view = dict(READY, **(view or {}))
        self.hand = hand
        self.slot = slot
        self.patch_hand = patch_hand
        self.over = {"TRANSMUTE_HOLD": "long", "TRANSMUTE_HOLD_MIN_FLOOR": 0, "TRANSMUTE_HOLD_MAX_S": 20.0,
                     "TRANSMUTE_HOLD_TAP_EVERY_MS": 1250, "TRANSMUTE_HOLD_CYCLE_MS": 1500,
                     "TRANSMUTE_HOLD_MINE_MS": 800, **over}

    def __enter__(self):
        self.lock = threading.Lock()
        self.patches = [mock.patch.object(s, k, v, create=True) for k, v in self.over.items()]
        self.patches += [mock.patch.object(state, "automation_paused", False),
                         mock.patch.object(state, "emulator_restarting", False, create=True),
                         mock.patch.object(state, "game_running", True, create=True),
                         mock.patch.object(state, "workflows_waiting", {}),
                         mock.patch.object(state, "ingame_action_lock", self.lock),
                         *( [mock.patch.object(th, "_hand", return_value=self.hand)]
                            if self.patch_hand else [] ),
                         mock.patch.object(th, "_slot_bomb", return_value=self.slot),
                         mock.patch("features.detect_floor.known_floor", return_value=70),
                         mock.patch("features.catcher.rainbow_lasting", return_value=0.0),
                         mock.patch.object(th, "read", lambda img, bomb="transmuter": dict(self.view))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class _IO:
    def __init__(self, ptap="tapped", hold=("held", 3.0, "input")):
        self.sent = []
        self.ptap_result = ptap
        self.hold_result = hold
        self.io = {"screen": lambda: (np.zeros((4, 4, 3), np.uint8), 1.0),
                   "tap": lambda x, y, name=None: self.sent.append(("tap", x, y)),
                   "ptap": self._ptap, "hold": self._hold, "sleep": lambda _s: None}

    def _ptap(self, x, y, since, ms):
        self.sent.append(("ptap", x, y, ms))
        return self.ptap_result

    def _hold(self, x, y, since, stop, max_s):
        self.sent.append(("hold", x, y, max_s))
        return self.hold_result


def _run(io=None, host=None, now=None):
    io = io or _IO()
    host = host or th._Host()
    logs = []
    wait = th.step(host, io=io.io, log=logs.append, now=now)
    return wait, io.sent, logs, host


class GateTest(unittest.TestCase):
    def test_off_sends_nothing(self):
        with _Env(TRANSMUTE_HOLD="off"):
            wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertEqual(wait, th.IDLE_S)
        self.assertEqual(th.status(), "off")

    def test_no_decision_means_idle_not_a_default_hold(self):
        """Review follow-up 1 (B1): the worker used to fall back to
        `HAND_HOLD`, so with no live decision it held the Transmuter on its
        own. Now no decision means no input at all."""
        orig = th._hand
        try:
            th._hand = lambda now=None: None          # a real expired/missing decision
            with mock.patch.object(th, "_slot_bomb", return_value=None), _Env(patch_hand=False):
                _wait, sent, logs, _ = _run()
        finally:
            th._hand = orig
        self.assertEqual(sent, [])
        self.assertIn("no background input in the decision", logs[-1])

    def test_the_slot_must_show_the_decisions_bomb_on_auto(self):
        """Review follow-up 1 (B1): read() never checked the slot, so the
        worker could hold Fire while auto-fire ran Exp, the Veinmorpher or
        nothing."""
        with _Env(view={"slot": "exp"}):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("auto-fire shows exp, the decision put plenty in the slot", logs[-1])
        with _Env(view={"auto": False, "slot": None}):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("auto-fire is off, the decision put plenty in the slot", logs[-1])

    def test_a_decision_without_a_slot_fires_nothing(self):
        """B1, fail closed: with a hand but no slot to cross-check, the panel
        could be showing anything, so no Fire input goes out."""
        with _Env(slot=None):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("names no auto-fire slot", logs[-1])

    def test_needs_a_hand_from_the_decision(self):
        # phase 3c: the bomb is decided in features/policy/autofire.py; the
        # worker fires the background input the decision carries and nothing
        # when it carries none.
        with _Env(hand=None):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("no background input in the decision", logs[-1])

    def test_an_unsupported_hand_waits(self):
        with _Env(hand={"bomb": "transmuter", "style": "press"}):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("hand press transmuter not supported", logs[-1])

    def test_gives_way_to_the_action_lock(self):
        with _Env() as env:
            env.lock.acquire()
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertEqual(logs, [])          # yields are counted, not logged

    def test_min_floor(self):
        with _Env(TRANSMUTE_HOLD_MIN_FLOOR=80):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("TRANSMUTE_HOLD_MIN_FLOOR", logs[-1])

    def test_transmuter_empty_waits(self):
        with _Env(view={"counts": {"transmuter": 0, "plenty": 500}}):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("Transmuter empty", logs[-1])

    def test_waiting_lines_at_most_one_a_minute(self):
        host, logs = th._Host(), []
        env = _Env()
        env.__enter__()
        self.addCleanup(env.__exit__)
        with mock.patch.object(th.time, "time", return_value=1000.0):
            th._note(host, "not on the mine", logs.append)
            th._note(host, "Bomb of Plenty not on auto-fire", logs.append)
            th._note(host, "not on the mine", logs.append)
        self.assertEqual(logs, ["[TRANSMUTE_HOLD] waiting: not on the mine"])
        with mock.patch.object(th.time, "time", return_value=1061.0):
            th._note(host, "rainbow floor", logs.append)
            th._note(host, "", logs.append)                  # start: always
            th._note(host, "not on the mine", logs.append)   # stop: always
        self.assertEqual(logs[1:], ["[TRANSMUTE_HOLD] waiting: rainbow floor",
                                    "[TRANSMUTE_HOLD] long: firing the Transmuter (slow) while Plenty auto-fires",
                                    "[TRANSMUTE_HOLD] stopped: not on the mine"])

    def test_rainbow_frame_blocks(self):
        with _Env(view={"rainbow": True}):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [])


class PolicyTest(unittest.TestCase):
    """bomb_policy.transmute_hold_pick (owner 2026-12-11)."""

    def pick(self, want, plenty=900, trans=800, on=True, hunting=False, exact=True, applied="transmuter"):
        from features import bomb_policy as bp
        return bp.transmute_hold_pick(want, {"plenty": plenty, "transmuter": trans}, on=on, hunting=hunting,
                                      exact=exact, applied=applied)

    def test_any_resource_bomb_becomes_plenty(self):
        for want in ("early", "transmuter"):
            got, reason = self.pick(want)
            self.assertEqual(got, "plenty")
            self.assertIn("transmute hold", reason)
        self.assertEqual(self.pick("plenty"), ("plenty", ""))

    def test_unchanged_when_off_or_not_a_resource_bomb(self):
        self.assertEqual(self.pick("transmuter", on=False), ("transmuter", ""))
        for want in ("exp", "veinmorph", "mega", "off", "pulse", None):
            self.assertEqual(self.pick(want), (want, ""))

    def test_either_stock_empty_or_unread_keeps_the_normal_rule(self):
        self.assertEqual(self.pick("transmuter", plenty=0), ("transmuter", ""))
        self.assertEqual(self.pick("early", trans=0), ("early", ""))
        self.assertEqual(self.pick("early", trans=None), ("early", ""))

    def test_force_on_the_hold_floor(self):
        from features import bomb_policy as bp
        for want in ("exp", "veinmorph", "mega", "infinity", "off", "early"):
            got, reason = bp.transmute_hold_pick(want, {"plenty": 900, "transmuter": 800}, on=True, hunting=False,
                                                 exact=True, applied="exp", force=True)
            self.assertEqual(got, "plenty", want)
            self.assertIn("transmute hold", reason)
        for want in (None, "pulse"):
            self.assertEqual(bp.transmute_hold_pick(want, {"plenty": 900, "transmuter": 800}, on=True,
                                                    hunting=False, exact=True, applied="exp", force=True),
                             (want, ""))
        # forced but the setting off, a stock empty, or hunting: unchanged
        self.assertEqual(bp.transmute_hold_pick("exp", {"plenty": 900, "transmuter": 800}, on=False,
                                                hunting=False, exact=True, applied="exp", force=True), ("exp", ""))
        self.assertEqual(bp.transmute_hold_pick("exp", {"plenty": 900, "transmuter": 0}, on=True,
                                                hunting=False, exact=True, applied="exp", force=True), ("exp", ""))
        self.assertEqual(bp.transmute_hold_pick("exp", {"plenty": 900, "transmuter": 800}, on=True,
                                                hunting=True, exact=True, applied="exp", force=True), ("exp", ""))

    def test_no_force_keeps_exp(self):
        self.assertEqual(self.pick("exp"), ("exp", ""))

    def test_grainbow_hunting_and_guessed_floors(self):
        self.assertEqual(self.pick("transmuter", hunting=True), ("transmuter", ""))
        self.assertEqual(self.pick("transmuter", exact=False), ("transmuter", ""))
        self.assertEqual(self.pick("early", exact=False, applied="plenty")[0], "plenty")


class VariantTest(unittest.TestCase):
    def test_long_primes_then_holds_fire(self):
        with _Env():
            wait, sent, logs, host = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS), ("hold", *th.FIRE, 20.0)])
        self.assertEqual((host.holds, host.yields, host.taps), (1, 1, 1))
        self.assertLess(wait, 0.5)
        self.assertIn("firing the Transmuter", logs[0])
        self.assertEqual(th.status(), "long:holding")

    def test_pulse_taps_fire_on_the_interval(self):
        with _Env(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_TAP_EVERY_MS=2000):
            wait, sent, _logs, host = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS)])
        self.assertAlmostEqual(wait, 2.0, delta=0.05)    # the interval runs from the step start
        self.assertEqual(host.taps, 1)

    def test_alternate_fire_then_mine_hold(self):
        from features import mine_holds
        with _Env(TRANSMUTE_HOLD="alternate"):
            wait, sent, _logs, host = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS), ("ptap", *mine_holds.HOLDS[0], 800)])
        self.assertEqual((host.taps, host.mine_holds), (1, 1))
        self.assertLessEqual(wait, 1.5)

    def test_skipped_tap_stops_the_round(self):
        with _Env(TRANSMUTE_HOLD="alternate"):
            _wait, sent, _logs, host = _run(io=_IO(ptap="skipped"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(host.skipped, 1)


class SetupTest(unittest.TestCase):
    def test_never_fires_outside_slow_mode(self):
        # Fire All: two Fire taps would fire every charge. Setup runs instead.
        with _Env(view={"slow": False}) as env:
            env.view_after = None
            _wait, sent, logs, host = _run()
        self.assertNotIn(("ptap", *th.FIRE, th.TAP_MS), sent)
        self.assertTrue(all(kind == "tap" for kind, *_ in sent))
        self.assertIn(("tap", *th.MODE_BTN), sent)
        self.assertIn("slow fire mode not reached", logs[-1])
        self.assertFalse(state.ingame_action_lock.locked())

    def test_each_round_rechecks_after_a_ready_round(self):
        # Automator review 2026-12-11: the bomb rotation / grainbow_fire may
        # select another bomb or set Fire All between rounds; every round
        # re-reads the frame and sends no Fire input unless both still hold.
        with _Env() as env, mock.patch("features.bomb_select.selected_at", return_value=(False, "")):
            host = th._Host()
            io = _IO()
            th.step(host, io=io.io, log=lambda m: None, now=1000.0)
            self.assertIn(("hold", *th.FIRE, 20.0), io.sent)
            for change in ({"selected": False}, {"slow": False}):
                env.view.update(READY, **change)
                io.sent.clear()
                host.setup_ts = 0.0
                th.step(host, io=io.io, log=lambda m: None, now=2000.0)
                self.assertFalse([e for e in io.sent if e[0] in ("ptap", "hold") and tuple(e[1:3]) == th.FIRE],
                                 change)

    def test_setup_selects_and_switches_to_slow(self):
        with _Env(view={"selected": False, "slow": False}) as env:
            io = _IO()
            orig_tap = io.io["tap"]

            def tap(x, y, name=None):
                orig_tap(x, y, name)
                if (x, y) == th.MODE_BTN:
                    env.view["slow"] = True
            io.io["tap"] = tap
            with mock.patch("features.bomb_select.selected_at", side_effect=lambda img, x, y: (
                    env.view.__setitem__("selected", True) or True, "")):
                _wait, sent, logs, host = _run(io=io)
        self.assertEqual(sent, [("tap", *th.TRANSMUTER), ("tap", *th.MODE_BTN)])
        self.assertEqual(host.setups, 1)
        self.assertIn("setup: Transmuter selected, fire mode slow", logs[-1])

    def test_setup_is_rate_limited(self):
        with _Env(view={"slow": False}):
            host = th._Host()
            _run(host=host, now=1000.0)
            _wait, sent, _logs, _ = _run(host=host, now=1005.0)
        self.assertEqual(sent, [])

    def test_setup_skips_when_the_lock_is_taken(self):
        with _Env(view={"slow": False}) as env:
            with mock.patch.object(th, "busy", side_effect=["", "action lock busy"]):
                _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [])


class ReadTest(unittest.TestCase):
    """Live frames 2026-12-11 (saturn)."""

    def test_transmuter_selected_in_fire_all(self):
        v = th.read(cv2.imread(str(DATA / "transmuter_selected_fireall.png")))
        self.assertTrue(v["on_mine"] and v["panel"] and v["selected"])
        self.assertFalse(v["slow"])
        self.assertEqual(v["counts"]["transmuter"], 2701)

    def test_plenty_on_auto_fire(self):
        # the slot read belongs to the auto-fire owner since phase 3c
        from features import floors
        img = cv2.imread(str(DATA / "plenty_auto_chain_selected.png"))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self.assertTrue(floors._found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])
        self.assertEqual(floors.slot_bomb(gray), "plenty")
        v = th.read(img)
        self.assertFalse(v["selected"])              # the Chain bomb is selected
        self.assertFalse(v["slow"])


class HandTest(unittest.TestCase):
    """The hand is read from floors.last_decision, not patched here: the
    worker acts on what the last decision said and on nothing when that is
    old (a stale picture must not hold the Transmuter)."""

    def setUp(self):
        from features import arbiter, floors
        self.floors, self.arbiter = floors, arbiter
        saved = (floors.last_decision, floors.last_decision_ts)
        self.addCleanup(setattr, floors, "last_decision", saved[0])
        self.addCleanup(setattr, floors, "last_decision_ts", saved[1])

    def install(self, hand, age=0.0):
        self.floors.last_decision = (self.arbiter.Decision(hand=hand), {})
        self.floors.last_decision_ts = time.time() - age

    def test_a_fresh_decision_hand_is_read(self):
        self.install(HAND)
        self.assertEqual(th._hand(), HAND)

    def test_an_old_decision_is_not_acted_on(self):
        self.install(HAND, age=th.HAND_MAX_AGE_S + 1)
        self.assertIsNone(th._hand())

    def test_no_decision_is_none(self):
        self.floors.last_decision, self.floors.last_decision_ts = None, 0.0
        self.assertIsNone(th._hand())

    def test_the_worker_holds_on_a_fresh_decision(self):
        self.install(HAND)
        with _Env(patch_hand=False):
            _wait, sent, _logs, _ = _run()
        self.assertTrue(sent, "the hold should fire on a fresh decision")

    def test_the_worker_waits_when_the_decision_is_old(self):
        self.install(HAND, age=th.HAND_MAX_AGE_S + 1)
        with _Env(patch_hand=False):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("no background input in the decision", logs[-1])


class HoldUntilTest(unittest.TestCase):
    def setUp(self):
        self.events = []
        tapper.set_input_sink(lambda kind, args: self.events.append(kind))
        self.addCleanup(tapper.set_input_sink, None)

    def test_lifts_on_stop(self):
        flag = {"n": 0}

        def stop():
            flag["n"] += 1
            return flag["n"] > 2
        result, held, why = tapper.hold_until(10, 10, time.time() + 10, stop, 5.0, poll_s=0.01)
        self.assertEqual((result, why), ("held", "stop"))
        self.assertEqual(self.events, ["hold_down", "hold_up"])

    def test_lifts_at_max(self):
        result, held, why = tapper.hold_until(10, 10, time.time() + 10, lambda: False, 0.05, poll_s=0.01)
        self.assertEqual((result, why), ("held", "max"))
        self.assertGreaterEqual(held, 0.05)

    def test_lifts_when_another_input_queues(self):
        done = []
        t = threading.Thread(target=lambda: done.append(
            tapper.hold_until(10, 10, time.time() + 10, lambda: False, 5.0, poll_s=0.01)))
        t.start()
        time.sleep(0.1)
        tapper.passive_tap(20, 20, time.time() + 10)      # queues on the gate
        t.join(2.0)
        self.assertEqual(done[0][2], "input")
        self.assertLess(done[0][1], 1.0)
        self.assertEqual(self.events, ["hold_down", "hold_up", "passive_tap"])

    def test_skipped_after_active_input(self):
        with mock.patch.object(tapper, "_last_active_input_ts", time.time()):
            result, _held, _why = tapper.hold_until(10, 10, time.time() - 5, lambda: False, 1.0)
        self.assertEqual(result, "skipped")
        self.assertEqual(self.events, [])




class ManageAutofireCallSiteTest(unittest.TestCase):
    """floors.manage_autofire with TRANSMUTE_HOLD_FORCE on the hold floor (live bug
    2026-12-11 22:39: a local `force` shadowed the prestige's forced-bomb parameter,
    so want became True and AF_BOMBS[True] raised KeyError)."""

    def setUp(self):
        # manage_autofire writes many module globals; put every one back so later
        # test modules (test_autoplay, test_arbiter*) see the state they expect.
        import copy
        import types
        from features import floors
        saved = {k: copy.copy(v) for k, v in vars(floors).items()
                 if not k.startswith("__") and not isinstance(v, (types.ModuleType, types.FunctionType, type))}

        def restore():
            for k, v in saved.items():
                cur = getattr(floors, k, None)
                if isinstance(cur, (dict, list, set)) and type(cur) is type(v):
                    cur.clear()
                    (cur.update if not isinstance(cur, list) else cur.extend)(v)
                else:
                    setattr(floors, k, v)
        self.addCleanup(restore)

    def _run(self, vein=None, **kw):
        from features import floors
        img = cv2.imread(str(DATA / "plenty_auto_chain_selected.png"))
        taps = []
        patches = [mock.patch.object(s, "TRANSMUTE_HOLD", "long", create=True),
                   mock.patch.object(s, "TRANSMUTE_HOLD_FORCE", "hold_floor", create=True),
                   mock.patch.object(s, "DEEP_HOLD_FLOOR", 65, create=True),
                   mock.patch.object(state, "star_floor_active", True, create=True),
                   mock.patch.object(state, "target_floor", None, create=True),
                   mock.patch.object(floors, "_parked_final", True),
                   mock.patch.object(floors, "_parked_floor", 65),
                   mock.patch.object(floors, "_applied", "veinmorph"),
                   mock.patch.dict(floors._last_early, {"plenty": 2700, "transmuter": 2700}),
                   mock.patch.object(floors, "prestige_runs", return_value=False),
                   mock.patch("features.detect_floor.known_floor", return_value=65)]
        if vein is not None:      # the frame's panel shows Veinmorpher 2716
            counts = {"plenty": 2700, "transmuter": 2700, "veinmorph": vein}
            patches.append(mock.patch.object(floors, "_bomb_count",
                                             side_effect=lambda _img, name: counts.get(name)))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        result = floors.manage_autofire(lambda: img, lambda *a, **k: taps.append(a), lambda *_a: None,
                                        lambda _m: None, **kw)
        return result, taps, dict(floors.last_trace)

    def test_an_excess_veinmorpher_preempts_the_forced_hold(self):
        """Owner decision c (design section 10): a Veinmorpher in excess
        pre-empts a hold and gets a floor to spend on. The legacy force put
        Plenty over any pick on the hold floor; since 3c the table's
        vein_spend claim wins there (the 3b journal's group C)."""
        from features import floors
        _result, _taps, trace = self._run()      # the frame shows Veinmorpher 2716
        self.assertEqual(floors.last_decision[0].bomb, "veinmorph")
        self.assertIn("vein spend", trace.get("decision_because", ""))
        # The trace records the slot the check ended with, not the request
        # (review follow-up 2, F1): this frame keeps showing Plenty on auto.
        self.assertEqual(trace.get("autofire"), "plenty")

    def test_forces_plenty_on_the_hold_floor(self):
        _result, taps, trace = self._run(vein=0)      # no excess: the hold banks
        self.assertEqual(trace.get("autofire"), "plenty")
        self.assertIn("transmute hold", trace.get("decision_because", ""))
        self.assertEqual(taps, [])

    def test_a_held_chain_flag_is_consumed_by_the_auto_fire_check(self):
        """Coordinator 2026-12-12: a Chain the hold paused and could not put
        back (no lock, rainbow, not verified) is resumed by the next check."""
        from features import floors
        floors._chain_held = True
        with mock.patch.object(floors, "restore_held_chain", return_value=True) as restore, \
                mock.patch("features.transmute_hold.pressing_recently", return_value=False):
            self._run(vein=0)
        self.assertEqual(restore.call_count, 1)
        floors._chain_held = True
        with mock.patch.object(floors, "restore_held_chain", return_value=True) as restore, \
                mock.patch("features.transmute_hold.pressing_recently", return_value=True):
            self._run(vein=0)
        self.assertEqual(restore.call_count, 0)              # the hold still presses: its pause stands

    def test_restore_held_chain_selects_resumes_and_selects_back(self):
        from features import drone_pause, floors
        floors._chain_held, floors._applied = True, "transmuter"
        looks = {"chain": "paused"}
        taps = []

        def tap(x, y, *a):
            taps.append((x, y))
            if (x, y) == drone_pause.TOGGLES["chain"]["button"]:
                looks["chain"] = "running"
        with mock.patch("features.bomb_select.selected_at", return_value=(True, "")), \
                mock.patch.object(drone_pause, "toggle_state", side_effect=lambda name, img: looks.get(name)):
            ok = floors.restore_held_chain(lambda: np.zeros((1600, 900, 3), np.uint8), tap, lambda s: None,
                                           lambda m: None)
        self.assertTrue(ok)
        self.assertFalse(floors._chain_held)
        self.assertEqual(taps, [floors.CHAIN_SLOT, drone_pause.TOGGLES["chain"]["button"],
                                floors.AF_BOMBS["transmuter"]])

    def test_the_leave_hook_resumes_a_held_chain_but_never_under_the_owner_pause(self):
        from features import floors
        floors._drones_paused, floors._chain_held = False, True
        with mock.patch.object(state, "automation_paused", True), \
                mock.patch.object(floors, "restore_held_chain") as restore:
            self.assertFalse(floors.resume_drones_for_leaving(lambda m: None, lambda: None, None))
        restore.assert_not_called()

    def test_a_workflow_leaving_the_mine_resumes_a_held_chain(self):
        """The race-free seam for workflow interrupts: the leave-the-mine hook
        (core.tapper, 1a492fc) runs in the workflow's own tap, before it
        leaves, and now puts back a held Chain too."""
        from features import floors
        floors._drones_paused, floors._chain_held = False, True
        with mock.patch.object(state, "automation_paused", False), \
                mock.patch.object(floors, "on_mine", return_value=True), \
                mock.patch.object(floors, "_found", return_value={"found": True, "cx": 1, "cy": 1}), \
                mock.patch("core.screen_cache.get_screen",
                           return_value=(np.zeros((1600, 900, 3), np.uint8), 900, 1600)), \
                mock.patch.object(floors, "restore_held_chain", return_value=True) as restore:
            floors._leave_mine_hook(450, 1550)
        self.assertEqual(restore.call_count, 1)

    def test_prestige_forced_bomb_still_wins(self):
        from features import floors
        _result, taps, _trace = self._run(force="transmuter")
        self.assertEqual(floors.last_decision[0].bomb, "transmuter")
        self.assertIn(floors.AF_BOMBS["transmuter"], taps)


class CycleTest(unittest.TestCase):
    """Owner 2026-12-12: pulse / alternate close to the 1.25 s tick."""

    def _io(self, last_active=0.0, step_s=0.2):
        io = _IO()
        clock = {"t": 1000.0}
        screens = []

        def screen():
            clock["t"] += step_s                 # a capture takes step_s
            screens.append(clock["t"])
            return np.zeros((4, 4, 3), np.uint8), clock["t"]
        io.io["screen"] = screen
        io.io["clock"] = lambda: clock["t"]
        io.io["last_active"] = lambda: last_active
        return io, clock, screens

    def test_cycle_includes_the_capture(self):
        with _Env(TRANSMUTE_HOLD="alternate", TRANSMUTE_HOLD_CYCLE_MS=1250):
            io, clock, screens = self._io()
            wait = th.step(th._Host(), io=io.io, log=lambda m: None)
        self.assertAlmostEqual(wait, 1.25 - 0.2, places=6)
        self.assertEqual(len(screens), 1)

    def test_pulse_and_alternate_read_a_fresh_frame_every_cycle(self):
        """Review follow-up 1 (B2): no frame is reused. The bomb rotation
        (Fire All every 10 min) resets the fire mode and the selection with
        no tapper input, so a 3 s-old verification could tap Fire in Fire All
        (the whole stock) or on the wrong bomb."""
        with _Env(TRANSMUTE_HOLD="alternate"):
            io, clock, screens = self._io()
            host = th._Host()
            for _ in range(3):
                th.step(host, io=io.io, log=lambda m: None)
                clock["t"] += 0.5
        self.assertEqual(len(screens), 3)           # one capture per Fire tap
        self.assertEqual(host.taps, 3)
        self.assertFalse(hasattr(th, "REUSE_S"))    # the reuse is gone, not disabled

    def test_a_panel_reset_before_the_next_fire_is_caught(self):
        """The frame before every Fire tap must show the Transmuter selected
        and the mode on slow (review follow-up 1, B2)."""
        with _Env(TRANSMUTE_HOLD="alternate") as env:
            io, clock, screens = self._io()
            host = th._Host()
            th.step(host, io=io.io, log=lambda m: None)
            env.view.update(READY, slow=False)        # the rotation set Fire All
            io.sent.clear()
            host.setup_ts = 0.0
            clock["t"] += 0.5
            th.step(host, io=io.io, log=lambda m: None)
        self.assertFalse([e for e in io.sent if e[0] in ("ptap", "hold")
                          and tuple(e[1:3]) == th.FIRE])
        self.assertGreater(len(screens), 1)         # the next Fire waited for its own frame

    def test_a_lock_taken_between_cycles_sends_nothing(self):
        with _Env(TRANSMUTE_HOLD="alternate") as env:
            io, clock, screens = self._io()
            host = th._Host()
            th.step(host, io=io.io, log=lambda m: None)
            io.sent.clear()
            env.lock.acquire()
            clock["t"] += 0.5
            th.step(host, io=io.io, log=lambda m: None)
            env.lock.release()
        self.assertEqual(io.sent, [])

    def test_long_reads_a_frame_per_step(self):
        with _Env(TRANSMUTE_HOLD="long"):
            io, clock, screens = self._io()
            host = th._Host()
            th.step(host, io=io.io, log=lambda m: None)
            clock["t"] += 0.5
            th.step(host, io=io.io, log=lambda m: None)
        self.assertEqual(len(screens), 2)

    def test_summary_reports_the_cycle(self):
        with _Env(TRANSMUTE_HOLD="alternate"):
            io, clock, screens = self._io()
            host, logs = th._Host(), []
            for _ in range(3):
                th.step(host, io=io.io, log=logs.append, now=clock["t"])
                clock["t"] += 1.05
            host.summary_ts = clock["t"] - th.SUMMARY_EVERY_S - 1
            th._summary(host, clock["t"], logs.append)
        self.assertIn("cycle 1.25s avg over 2", logs[-1])


PRESS = {"bomb": "plenty", "style": "press"}
INV_READY = dict(READY, slot="transmuter", fire_mode="slow", floor_auto=False)


class _InvEnv(_Env):
    """An inverted band on floor 2: the Transmuter on auto-fire, the hand
    bomb pressed. Drones wanted paused and seen paused unless overridden."""

    def __init__(self, view=None, hand=PRESS, floor=2, drones=("paused", True), chain_paused=True, **over):
        # the gate tests run the interval timing; MarkTimingTest covers "mark"
        over = {"TRANSMUTE_HOLD_BANDS": "60:long,1:inverted", "TRANSMUTE_HOLD_HAND_EVERY_MS": 750,
                "TRANSMUTE_HOLD_HAND_TIMING": "interval",
                "TRANSMUTE_HOLD_HAND_PRESS_MS": 100, "TRANSMUTE_HOLD_HAND_BOMB": "plenty", **over}
        super().__init__(view=None, hand=hand, slot="transmuter", **over)
        self.view = dict(INV_READY, **(view or {}))
        self.floor = floor
        self.drones = drones
        self.chain_paused = chain_paused
        self.read_bombs = []

    def __enter__(self):
        super().__enter__()
        from features import floors
        extra = [mock.patch("features.detect_floor.known_floor", return_value=self.floor),
                 # a plain function, not a Mock: a Mock keeps every call's frame
                 # (900x1600, 4.3 MB) in call_args_list, which grew the simulated
                 # PhaseTimingTest runs to GBs (PR #12, OOM on triton)
                 mock.patch.object(th, "read", self._read),
                 mock.patch.object(floors, "drones_wanted", return_value=self.drones[0]),
                 mock.patch.object(floors, "drones_paused", return_value=self.drones[1]),
                 mock.patch.object(floors, "chain_paused", return_value=self.chain_paused)]
        for p in extra:
            p.start()
        self.patches += extra
        return self

    def _read(self, img, bomb="transmuter"):
        self.read_bombs.append(bomb)
        return dict(self.view)


def _fire_inputs(sent):
    return [e for e in sent if e[0] in ("ptap", "hold") and tuple(e[1:3]) == th.FIRE]


class InvertedPressTest(unittest.TestCase):
    """docs/INVERTED_HOLD.md 6: the inverted hold's press gates."""

    def test_a_press_on_a_verified_frame(self):
        with _InvEnv() as env:
            wait, sent, logs, host = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 100)])
        self.assertEqual(host.presses, 1)
        self.assertEqual(env.read_bombs, ["plenty"])          # selection read on Plenty's slot
        self.assertAlmostEqual(wait, 0.75, delta=0.05)
        self.assertEqual(th.status(), "inverted:plenty@750:pressing")
        self.assertIn("inverted: pressing Plenty", logs[0])

    def test_press_length_and_interval_settings(self):
        with _InvEnv(TRANSMUTE_HOLD_HAND_EVERY_MS=1250, TRANSMUTE_HOLD_HAND_PRESS_MS=300):
            wait, sent, _logs, _host = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 300)])
        self.assertAlmostEqual(wait, 1.25, delta=0.05)
        self.assertEqual(th.status(), "inverted:plenty@1250:pressing")

    def test_every_press_has_a_fresh_frame(self):
        """No frame reuse: each press is checked against the frame captured
        for it (its `since` is that frame's timestamp)."""
        with _InvEnv():
            io = _IO()
            stamps, sinces = [], []
            clock = {"t": 1000.0}

            def screen():
                clock["t"] += 0.2
                stamps.append(clock["t"])
                return np.zeros((4, 4, 3), np.uint8), clock["t"]

            def ptap(x, y, since, ms):
                sinces.append(since)
                return "tapped"
            io.io.update(screen=screen, ptap=ptap, clock=lambda: clock["t"])
            host = th._Host()
            for _ in range(3):
                th.step(host, io=io.io, log=lambda m: None)
                clock["t"] += 0.6
        self.assertEqual(len(stamps), 3)
        self.assertEqual(sinces, stamps)
        self.assertEqual(host.presses, 3)

    def test_refused_unless_the_mode_reads_slow(self):
        for fm in ("unknown", "rapid", "fireall"):
            # `slow` true as well: the press gate reads the unique mode icon
            with _InvEnv(view={"fire_mode": fm, "slow": fm != "unknown"}):
                _wait, sent, logs, _ = _run()
            self.assertEqual(_fire_inputs(sent), [], fm)
            self.assertTrue(any(f"fire mode {fm}" in line for line in logs), (fm, logs))

    def test_refused_with_the_wrong_selection(self):
        with _InvEnv(view={"selected": False}), mock.patch("features.bomb_select.selected_at",
                                                           return_value=(False, "")):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(_fire_inputs(sent), [])

    def test_refused_unless_the_transmuter_is_on_auto(self):
        for view in ({"slot": "plenty"}, {"auto": False, "slot": None}):
            with _InvEnv(view=view):
                _wait, sent, logs, _ = _run()
            self.assertEqual(sent, [], view)
            self.assertIn("the decision put transmuter in the slot", logs[-1])

    def test_refused_when_the_hand_bomb_or_the_transmuter_is_empty(self):
        for counts, msg in (({"plenty": 0, "transmuter": 500}, "Plenty empty"),
                            ({"plenty": 500, "transmuter": 0}, "Transmuter empty")):
            with _InvEnv(view={"counts": counts}):
                _wait, sent, logs, _ = _run()
            self.assertEqual(sent, [])
            self.assertIn(msg, logs[-1])

    def test_drone_gate(self):
        with _InvEnv(drones=("paused", False)):               # re-pause pending
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("re-pause pending", logs[-1])
        with _InvEnv(drones=(None, False)):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [])
        with _InvEnv(drones=("running", False)):               # running on purpose (floor >= 55)
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 100)])
        # coordinator 2026-12-12: those presses are marked in the panel tag
        self.assertEqual(th.status(), "inverted:plenty@750:pressing:drones-running")
        with _InvEnv(drones=("paused", True)):
            _run()
        self.assertEqual(th.status(), "inverted:plenty@750:pressing")

    def test_a_hold_hand_on_an_inverted_band_waits(self):
        with _InvEnv(hand=HAND):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("does not fit the inverted band", logs[-1])
        with _InvEnv(hand=PRESS, floor=70):                    # the long band on 70
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("does not fit the long band", logs[-1])

    def test_the_veinmorpher_hand(self):
        hand = {"bomb": "veinmorph", "style": "press"}
        with _InvEnv(hand=hand, view={"counts": {"veinmorph": 900, "transmuter": 800}}) as env:
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 100)])
        self.assertEqual(env.read_bombs, ["veinmorph"])
        self.assertEqual(th.status(), "inverted:veinmorph@750:pressing")
        for fm in ("unknown", "rapid", "fireall"):
            with _InvEnv(hand=hand, view={"fire_mode": fm}):
                _wait, sent, _logs, _ = _run()
            self.assertEqual(_fire_inputs(sent), [], fm)
        with _InvEnv(hand=hand, view={"selected": False}), mock.patch("features.bomb_select.selected_at",
                                                                      return_value=(False, "")):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(_fire_inputs(sent), [])

    def test_setup_selects_the_hand_bomb_and_slow(self):
        for bomb in ("plenty", "veinmorph"):
            with _InvEnv(hand={"bomb": bomb, "style": "press"},
                         view={"selected": False, "slow": False, "fire_mode": "fireall"}) as env:
                io = _IO()
                orig_tap = io.io["tap"]

                def tap(x, y, name=None):
                    orig_tap(x, y, name)
                    if (x, y) == th.MODE_BTN:
                        env.view.update(slow=True, fire_mode="slow")
                io.io["tap"] = tap
                with mock.patch("features.bomb_select.selected_at", side_effect=lambda img, x, y: (
                        env.view.__setitem__("selected", True) or True, "")):
                    _wait, sent, logs, host = _run(io=io)
            self.assertEqual(sent, [("tap", *th.SLOTS[bomb]), ("tap", *th.MODE_BTN)], bomb)
            self.assertIn(f"setup: {th.NAMES[bomb]} selected, fire mode slow", logs[-1])
            self.assertEqual(_fire_inputs(sent), [])

    def test_off_master_switch_sends_nothing(self):
        with _InvEnv(TRANSMUTE_HOLD="off"):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [])


class InvertedGuaranteeTest(unittest.TestCase):
    """CodeRabbit F1 / F3 (PR #11): drones and Chain are paused for the
    inverted hold only while the worker presses; no press until the Chain is
    confirmed paused; start-up does not deadlock."""

    def setUp(self):
        from features import floors
        saved = th._ready_ts
        self.addCleanup(setattr, th, "_ready_ts", saved)
        th._ready_ts = 0.0
        held = floors._chain_held
        self.addCleanup(setattr, floors, "_chain_held", held)

    def test_pressing_recently_window(self):
        with _InvEnv(TRANSMUTE_HOLD_HAND_EVERY_MS=1200):
            self.assertFalse(th.pressing_recently())
            th._ready_ts = 1000.0
            self.assertTrue(th.pressing_recently(now=1004.9))      # max(2 x 1.2, 5) s
            self.assertFalse(th.pressing_recently(now=1005.1))
        with _InvEnv(TRANSMUTE_HOLD_HAND_EVERY_MS=4000):
            th._ready_ts = 1000.0
            self.assertTrue(th.pressing_recently(now=1007.9))      # 2 x 4 s
            self.assertFalse(th.pressing_recently(now=1008.1))

    def test_a_blocked_worker_does_not_refresh_it(self):
        for env in (_InvEnv(view={"rainbow": True}), _InvEnv(view={"counts": {"plenty": 0, "transmuter": 9}}),
                    _InvEnv(hand=None), _InvEnv(view={"slot": "plenty"})):
            with env:
                _run()
            self.assertEqual(th._ready_ts, 0.0)
        with _InvEnv() as env:
            env.lock.acquire()
            _run()
            env.lock.release()
        self.assertEqual(th._ready_ts, 0.0)

    def test_start_up_marks_ready_before_the_drone_gate(self):
        """Drones not yet paused: no press, but the worker is ready, so the
        floor wants them paused (the auto-fire check then pauses them)."""
        with _InvEnv(drones=("paused", False)):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertTrue(th.pressing_recently())

    def test_steady_state_presses_and_stays_ready(self):
        with _InvEnv():
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 100)])
        self.assertTrue(th.pressing_recently())

    def test_no_press_until_the_chain_is_confirmed_paused(self):
        with _InvEnv(chain_paused=False), mock.patch.object(th, "_setup", return_value="Chain toggle unreadable"):
            _wait, sent, logs, _ = _run()
        self.assertEqual(_fire_inputs(sent), [])
        self.assertTrue(any("Chain bomb not confirmed paused" in line for line in logs), logs)
        self.assertTrue(th.pressing_recently())               # ready: the floor wants Chain paused

    def test_setup_pauses_the_chain_then_selects_the_hand_bomb(self):
        from features import drone_pause, floors
        looks = iter(["running", "paused"])
        recorded = []
        with _InvEnv(chain_paused=False, view={"selected": False}) as env, \
                mock.patch("features.bomb_select.selected_at", return_value=(True, "")), \
                mock.patch.object(drone_pause, "toggle_state", side_effect=lambda name, img: next(looks)), \
                mock.patch.object(floors, "chain_wanted", return_value="paused"), \
                mock.patch.object(floors, "note_chain_look", side_effect=recorded.append):
            io = _IO()
            orig_tap = io.io["tap"]

            def tap(x, y, name=None):
                orig_tap(x, y, name)
                if (x, y) == th.SLOTS["plenty"]:
                    env.view["selected"] = True
            io.io["tap"] = tap
            _wait, sent, logs, host = _run(io=io)
        self.assertEqual(sent, [("tap", *th.CHAIN), ("tap", *drone_pause.TOGGLES["chain"]["button"]),
                                ("tap", *th.SLOTS["plenty"])])
        self.assertEqual(recorded, ["running", "paused"])
        self.assertIn("Chain bomb paused", " ".join(logs))
        self.assertEqual(_fire_inputs(sent), [])

    def test_setup_leaves_a_chain_wanted_running(self):
        from features import drone_pause, floors
        with _InvEnv(chain_paused=False), \
                mock.patch("features.bomb_select.selected_at", return_value=(True, "")), \
                mock.patch.object(drone_pause, "toggle_state", return_value="running"), \
                mock.patch.object(floors, "chain_wanted", return_value="running"), \
                mock.patch.object(floors, "note_chain_look"):
            _wait, sent, _logs, host = _run()
        self.assertEqual(sent, [("tap", *th.CHAIN)])
        self.assertEqual(host.reason, "setup: Chain wanted running here")


class LeavePressingWakeTest(unittest.TestCase):
    """Coordinator 2026-12-12: when the hold stops and cannot put drones /
    Chain back itself, it queues one urgent floor_manager check (the buff
    watchers' path), once per edge, with a cooldown."""

    def run_steps(self, plan, host=None, restored=False):
        """plan: [(now, ready?)]; ready steps pass every gate, the others are
        blocked by a rainbow frame. Returns the queue_run calls."""
        calls = []
        host = host or th._Host()
        with mock.patch("features.workflows.queue_run",
                        side_effect=lambda *a, **k: calls.append((a, k)) or True), \
                mock.patch.object(th, "_restore", return_value=restored) as restore:
            for now, ready in plan:
                with _InvEnv(view=None if ready else {"rainbow": True}):
                    th.step(host, io=_IO().io, log=lambda m: None, now=now)
        self.restore_calls = restore.call_count
        return calls, host

    def test_the_edge_wakes_exactly_once(self):
        calls, host = self.run_steps([(1000, True), (1001, True), (1002, False)])
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args, ("floor_manager",))
        self.assertEqual(kwargs["priority"], "urgent")
        self.assertEqual((host.wakes, self.restore_calls), (1, 1))

    def test_no_wake_when_the_worker_put_everything_back(self):
        calls, _ = self.run_steps([(1000, True), (1001, False)], restored=True)
        self.assertEqual((calls, self.restore_calls), ([], 1))

    def test_staying_blocked_wakes_nothing_more(self):
        calls, _ = self.run_steps([(1000, True), (1001, False), (1002, False), (1010, False)])
        self.assertEqual((len(calls), self.restore_calls), (1, 1))
        calls, _ = self.run_steps([(1000, False), (1001, False)])     # never pressing: nothing
        self.assertEqual((calls, self.restore_calls), ([], 0))

    def test_a_second_edge_wakes_again_after_the_cooldown(self):
        calls, host = self.run_steps([(1000, True), (1001, False),            # edge 1: wake
                                      (1005, True), (1006, False),            # edge 2 in cooldown: none
                                      (1040, True), (1041, False)])           # edge 3: wake
        self.assertEqual(len(calls), 2)
        self.assertEqual(host.wakes, 2)
        self.assertEqual(self.restore_calls, 3)                               # a restore on every edge

    def test_hold_variants_never_wake(self):
        calls = []
        with mock.patch("features.workflows.queue_run", side_effect=lambda *a, **k: calls.append(a)):
            host = th._Host()
            with _Env():
                th.step(host, io=_IO().io, log=lambda m: None, now=1000)
            with _Env(view={"rainbow": True}):
                th.step(host, io=_IO().io, log=lambda m: None, now=1001)
        self.assertEqual(calls, [])


class RestoreOnStopTest(unittest.TestCase):
    """Coordinator 2026-12-12 (PR #11): when the hold stops, drones and a
    Chain it paused go back to running, verified, before anything else gets
    the action lock where the worker can; otherwise flags for the next
    auto-fire check and the leave-the-mine hook."""

    def setUp(self):
        from features import floors
        self.floors = floors
        for name in ("_drones_paused", "_chain_held", "_chain_look", "_applied"):
            self.addCleanup(setattr, floors, name, getattr(floors, name))
        saved = th._ready_ts
        self.addCleanup(setattr, th, "_ready_ts", saved)
        floors._drones_paused, floors._chain_held, floors._applied = True, True, "transmuter"

    def stop(self, blocked_view=None, paused=False, lock_busy=False, rainbow=0.0, chain_after="running"):
        """One pressing step, then one blocked step; returns (taps, host).
        Each toggle reads paused until its own tap, then running (the Chain:
        `chain_after`)."""
        from features import drone_pause
        looks = {"right": "paused", "chain": "paused"}
        host = th._Host()
        io = _IO()
        orig_tap = io.io["tap"]

        def tap(x, y, name=None):
            orig_tap(x, y, name)
            if (x, y) == drone_pause.TOGGLES["right"]["button"]:
                looks["right"] = "running"
            if (x, y) == drone_pause.TOGGLES["chain"]["button"]:
                looks["chain"] = chain_after
        io.io["tap"] = tap
        with mock.patch("features.workflows.queue_run", return_value=True) as queue, \
                mock.patch.object(self.floors, "on_mine", return_value=True), \
                mock.patch.object(self.floors, "_found", return_value={"found": True, "cx": 1, "cy": 1}), \
                mock.patch("features.bomb_select.selected_at", return_value=(True, "")), \
                mock.patch.object(drone_pause, "toggle_state", side_effect=lambda name, img: looks.get(name)):
            with _InvEnv():
                th.step(host, io=io.io, log=lambda m: None, now=1000)
            io.sent.clear()
            with _InvEnv(view=blocked_view) as env, \
                    mock.patch("features.catcher.rainbow_lasting", return_value=rainbow), \
                    mock.patch.object(state, "automation_paused", paused):
                if lock_busy:
                    env.lock.acquire()
                th.step(host, io=io.io, log=lambda m: None, now=1001)
                if lock_busy:
                    env.lock.release()
            self.queued = queue.call_count
        return [e for e in io.sent if e[0] == "tap"], host

    def test_a_workflow_interrupt_restores_drones_and_chain(self):
        """A workflow waiting for the lock stops the hold; the worker takes
        the lock first and puts both back, then selects the slot's bomb."""
        from features import drone_pause
        taps, host = self.stop(blocked_view={"slot": "plenty"})      # any blocked step
        self.assertEqual(taps, [("tap", *drone_pause.TOGGLES["right"]["button"]),
                                ("tap", *self.floors.CHAIN_SLOT),
                                ("tap", *drone_pause.TOGGLES["chain"]["button"]),
                                ("tap", *self.floors.AF_BOMBS["transmuter"])])
        self.assertFalse(self.floors._drones_paused or self.floors._chain_held)
        self.assertEqual((host.restores, self.queued), (1, 0))
        self.assertFalse(th.pressing_recently())

    def test_owner_pause_restores_as_the_last_action(self):
        """"Pause after current": the restore finishes the worker's action."""
        taps, host = self.stop(paused=True)
        self.assertEqual(len(taps), 4)
        self.assertFalse(self.floors._drones_paused or self.floors._chain_held)

    def test_a_rainbow_leaves_it_to_the_auto_fire_check(self):
        taps, host = self.stop(blocked_view={"rainbow": True}, rainbow=3.0)
        self.assertEqual(taps, [])
        self.assertTrue(self.floors._chain_held)                       # the flag stays
        self.assertEqual(self.queued, 1)                               # and the check is woken

    def test_a_busy_lock_leaves_it_to_the_auto_fire_check(self):
        taps, host = self.stop(lock_busy=True)                  # the lock holder stops the hold
        self.assertEqual(taps, [])
        self.assertTrue(self.floors._chain_held and self.floors._drones_paused)
        self.assertEqual(self.queued, 1)

    def test_an_unverified_chain_keeps_the_flag(self):
        taps, host = self.stop(blocked_view={"slot": "plenty"}, chain_after="paused")   # Chain stays paused
        self.assertTrue(self.floors._chain_held)
        self.assertFalse(self.floors._drones_paused)
        self.assertEqual(self.queued, 1)


class MarkTimingTest(unittest.TestCase):
    """TRANSMUTE_HOLD_HAND_TIMING mark (coordinator 2026-12-12): press as soon
    as the press frame shows the set Transmuter-marked, else after
    TRANSMUTE_HOLD_HAND_EVERY_MS since the last press (fallback)."""

    MARKED = None

    @classmethod
    def frame(cls, name):
        from features import transmute_marks as tm
        img = np.zeros((1600, 900, 3), np.uint8)
        x1, y1, x2, y2 = tm.ROI
        img[y1:y2, x1:x2] = cv2.imread(str(Path(__file__).parent / "data" / "mark_detector" / f"{name}.png"))
        return img

    def io(self, frames):
        """screen() returns the next named frame; the clock advances 0.2 s per capture."""
        io = _IO()
        clock = {"t": 1000.0}
        shots = []

        def screen():
            clock["t"] += 0.2
            shots.append(clock["t"])
            return self.frame(frames[min(len(shots) - 1, len(frames) - 1)]), clock["t"]
        io.io.update(screen=screen, clock=lambda: clock["t"])
        sinces = []
        orig = io._ptap

        def ptap(x, y, since, ms):
            sinces.append(since)
            return orig(x, y, since, ms)
        io.io["ptap"] = ptap
        return io, clock, shots, sinces

    def env(self, **over):
        return _InvEnv(TRANSMUTE_HOLD_HAND_TIMING="mark", TRANSMUTE_HOLD_HAND_EVERY_MS=1200, **over)

    def test_presses_on_a_marked_frame_only(self):
        with self.env():
            io, clock, shots, sinces = self.io(["fresh_unmarked", "fresh_unmarked", "marked_once"])
            host = th._Host()
            waits = [th.step(host, io=io.io, log=lambda m: None) for _ in range(3)]
        self.assertEqual(_fire_inputs(io.sent), [("ptap", *th.FIRE, 100)])
        self.assertEqual(sinces, [shots[2]])                 # the marked frame itself, no reuse
        self.assertEqual((host.presses, host.presses_mark, host.presses_fallback), (1, 1, 0))
        self.assertEqual(host.last_press_kind, "mark")
        self.assertTrue(all(w <= th.MARK_POLL_S for w in waits))
        self.assertEqual(th.status(), "inverted:plenty@mark:pressing")

    def test_fallback_after_the_timeout_without_a_mark(self):
        with self.env():
            io, clock, shots, sinces = self.io(["fresh_unmarked"])
            host = th._Host()
            th.step(host, io=io.io, log=lambda m: None)       # pressing starts: the clock starts
            for _ in range(4):                                # 0.8 s more: not yet due
                th.step(host, io=io.io, log=lambda m: None)
            self.assertEqual(host.presses, 0)
            clock["t"] += 0.5                                 # past 1.2 s since the start
            th.step(host, io=io.io, log=lambda m: None)
        self.assertEqual((host.presses, host.presses_mark, host.presses_fallback), (1, 0, 1))
        self.assertEqual(host.last_press_kind, "fallback")
        self.assertEqual(sinces, [shots[-1]])

    def test_an_all_unmarked_stream_presses_only_on_the_fallback_cadence(self):
        """Outside the Stone calibration (e.g. Jungle) the detector may see
        no mark at all: presses then come only every HAND_EVERY_MS."""
        with self.env():
            io, clock, shots, sinces = self.io(["fresh_unmarked"])
            host = th._Host()
            for _ in range(30):                               # 30 captures of 0.2 s = 6 s
                th.step(host, io=io.io, log=lambda m: None)
        presses = [shots.index(s) for s in sinces]
        gaps = [round((b - a) * 0.2, 6) for a, b in zip(presses, presses[1:])]
        self.assertEqual((host.presses_mark, host.presses_fallback), (0, len(sinces)))
        self.assertEqual(len(sinces), 4)                      # at 1.2, 2.4, 3.6, 4.8 s
        self.assertTrue(all(g >= 1.2 for g in gaps), gaps)

    def test_a_stone_floor_uses_mark_timing(self):
        with self.env():
            self.assertEqual(th.effective_timing(2), "mark")
            self.assertEqual(th.effective_timing(8), "mark")
            io, clock, shots, sinces = self.io(["marked_once"])
            th.step(th._Host(), io=io.io, log=lambda m: None)
        self.assertEqual(len(sinces), 1)                      # pressed on the mark at once
        self.assertEqual(th.status(), "inverted:plenty@mark:pressing")

    def test_an_uncalibrated_zone_uses_interval_timing(self):
        """Floor 66 (Jungle): the detector answers "unknown", the worker
        presses on the HAND_EVERY_MS gap, marked frame or not, and says so."""
        with self.env(TRANSMUTE_HOLD_BANDS="1:inverted", floor=66):
            self.assertEqual(th.effective_timing(66), "interval(uncalibrated)")
            io, clock, shots, sinces = self.io(["marked_once"])
            host = th._Host()
            wait = th.step(host, io=io.io, log=lambda m: None)
        self.assertEqual(len(sinces), 1)                      # interval: the first step presses
        self.assertEqual((host.presses_mark, host.presses_fallback), (0, 0))
        self.assertEqual(host.last_press_kind, "interval")
        self.assertAlmostEqual(wait, 1.0, delta=0.05)          # 1.2 s gap from the step start, 0.2 s capture inside it
        self.assertEqual(th.status(), "inverted:plenty@interval(uncalibrated):pressing")

    def test_an_unknown_floor_is_uncalibrated(self):
        with self.env():
            self.assertEqual(th.effective_timing(None), "interval(uncalibrated)")
        with _InvEnv(TRANSMUTE_HOLD_HAND_TIMING="interval"):
            self.assertEqual(th.effective_timing(None), "interval")

    def test_the_gates_still_apply_on_a_marked_frame(self):
        for view in ({"fire_mode": "fireall"}, {"fire_mode": "rapid"}, {"fire_mode": "unknown"},
                     {"selected": False}, {"slot": "plenty"}):
            with self.env(view=view), mock.patch("features.bomb_select.selected_at", return_value=(False, "")):
                io, clock, shots, sinces = self.io(["marked_once"])
                th.step(th._Host(), io=io.io, log=lambda m: None)
            self.assertEqual(_fire_inputs(io.sent), [], view)
        with self.env(drones=("paused", False)):
            io, clock, shots, sinces = self.io(["marked_once"])
            th.step(th._Host(), io=io.io, log=lambda m: None)
        self.assertEqual(_fire_inputs(io.sent), [])

    def test_summary_counts_mark_and_fallback_presses(self):
        host, logs = th._Host(), []
        host.presses, host.presses_mark, host.presses_fallback = 5, 4, 1
        with self.env():
            th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 1, logs.append)
        self.assertIn("5 hand press(es) (4 on mark, 1 fallback)", logs[-1])
        self.assertEqual((host.presses_mark, host.presses_fallback), (0, 0))

    def test_interval_tag(self):
        with _InvEnv(TRANSMUTE_HOLD_HAND_TIMING="interval", TRANSMUTE_HOLD_HAND_EVERY_MS=1200):
            _run()
        self.assertEqual(th.status(), "inverted:plenty@1200:pressing")


class PhaseTimingTest(unittest.TestCase):
    """TRANSMUTE_HOLD_HAND_TIMING phase (docs/INVERTED_HOLD.md 12): the press
    is timed from the auto-fire timer bar so the hand bomb lands
    TRANSMUTE_HOLD_PHASE_OFFSET_MS after the Transmuter. A simulated game:
    auto landings every 0.582 s from T0, each capture shows the bar of its
    own time, a tap lands TRUE_LATENCY later. No sleep sits between a frame
    and its tap (PR #12 review): the frame a press goes out on is the one
    that step captured and gated."""

    T0 = 1000.05
    TRUE_LATENCY = 0.30

    def io(self, step_s=0.2, field=None, tap_block=0.0):
        """screen() advances the clock by step_s and returns the bar of that
        moment (`field(t)` -> a field fixture name or None)."""
        from tests.test_hold_phase import field_frame, synth_bar, true_fill
        io = _IO()
        clock = {"t": 1000.0}
        shots, sinces, taps, sleeps = [], [], [], []

        def screen():
            clock["t"] += step_s
            shots.append(clock["t"])
            img = synth_bar(true_fill(clock["t"], self.T0))
            name = field(clock["t"]) if field else None
            return (field_frame(name, img) if name else img), clock["t"]

        orig = io._ptap

        def ptap(x, y, since, ms):
            sinces.append(since)
            taps.append(clock["t"])
            clock["t"] += tap_block                         # `adb shell input swipe` blocks
            return orig(x, y, since, ms)
        def wait(sec):                                      # the W window's wait (advances the clock)
            sleeps.append(sec)
            clock["t"] += max(0.0, sec)
            return True
        io.io.update(screen=screen, clock=lambda: clock["t"], ptap=ptap, sleep=sleeps.append, wait=wait)
        return io, clock, shots, sinces, taps, sleeps

    MAX_STEPS = 2000           # a bound on every simulated run (each step also advances the clock)

    def run_steps(self, host, io, clock, seconds):
        end = clock["t"] + seconds
        for _ in range(self.MAX_STEPS):
            if clock["t"] >= end:
                return
            # not `clock["t"] += th.step(...)`: that reads the clock before the
            # step, so the capture's and the tap's own time would be lost
            wait = th.step(host, io=io.io, log=lambda m: None)
            clock["t"] += wait
        self.fail("simulated run did not reach its end time")

    def env(self, **over):
        over = {"TRANSMUTE_HOLD_HAND_TIMING": "phase", "TRANSMUTE_HOLD_HAND_EVERY_MS": 1200,
                "TRANSMUTE_HOLD_PHASE_OFFSET_MS": 60, "TRANSMUTE_HOLD_PHASE_LATENCY_MS": 300, **over}
        return _InvEnv(**over)

    def landing_offsets(self, taps):
        """Each hand landing's time after the last auto landing."""
        from features import hold_phase as hp
        return [(t + self.TRUE_LATENCY - self.T0) % hp.PERIOD_S for t in taps]

    def test_presses_land_in_the_window_every_tick(self):
        """True latency = the setting: every hand bomb lands 0-0.133 s after
        an auto landing (the measured every-tick window), about one press
        per auto tick."""
        from features import hold_phase as hp
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io()
            host = th._Host()
            self.run_steps(host, io, clock, 12.0)
            self.assertEqual(th.status(), "inverted:plenty@phase+60:pressing")
            self.assertEqual(th.effective_timing(2), "phase")
        offsets = self.landing_offsets(taps)
        self.assertGreater(len(taps), 12.0 / hp.PERIOD_S * 0.8)
        self.assertTrue(all(0.0 <= o <= 0.133 for o in offsets), offsets)
        self.assertEqual(host.presses, host.presses_phase)

    def test_every_tick_with_the_live_capture_and_tap_times(self):
        """Live trial 2026-12-12: with a 0.226 s capture and a 0.216 s
        blocking tap, capturing at once after a press put the next frame
        ~0.16 s before the next tap (too early to press, too late for one
        more capture): every other tick. The next capture is now timed to
        end at the next tap: (nearly) every tick."""
        from features import hold_phase as hp
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=226):
            io, clock, shots, sinces, taps, sleeps = self.io(step_s=0.226, tap_block=0.216)
            host = th._Host()
            self.run_steps(host, io, clock, 20.0)
        gaps = [round((b - a) / hp.PERIOD_S) for a, b in zip(taps, taps[1:])]
        self.assertGreater(len(taps), 20.0 / hp.PERIOD_S * 0.85)
        self.assertGreaterEqual(gaps.count(1) / len(gaps), 0.9, gaps)
        self.assertTrue(all(w <= th.PHASE_WAIT_MAX_S for w in sleeps), sleeps)

    def test_phase_nap(self):
        """The wait that makes the next step's capture and gates end at a
        tap `wait` seconds away: minus the step time and the lateness, at
        least MARK_POLL_S."""
        host = th._Host()
        host.phase_step_s, host.phase_late = 0.2, 0.0
        self.assertAlmostEqual(th._phase_nap(host, 0.5), 0.3 - th._aim_early(), places=9)
        self.assertAlmostEqual(th._aim_early(), th.PHASE_WAIT_MAX_S / 2, places=9)
        p = mock.patch.object(th, "PHASE_WAIT_MAX_S", 0.0)
        p.start()
        self.addCleanup(p.stop)
        self.assertAlmostEqual(th._phase_nap(host, 0.5), 0.3, places=9)
        self.assertEqual(th._phase_nap(host, 0.1), th.MARK_POLL_S)       # not enough time: capture at once
        self.assertEqual(th._phase_nap(host, -1.0), th.MARK_POLL_S)
        host.phase_late = 0.05                                         # presses ran late: start earlier
        self.assertAlmostEqual(th._phase_nap(host, 0.5), 0.25, places=9)
        host.phase_late = -0.05                                        # early: start later
        self.assertAlmostEqual(th._phase_nap(host, 0.5), 0.35, places=9)

    def test_lateness_integral_and_its_bounds(self):
        host = th._Host()
        th._note_late(host, 0.02)
        self.assertAlmostEqual(host.phase_late, th.PHASE_LATE_GAIN * 0.02, places=9)
        for _ in range(200):                                           # persistently very late
            th._note_late(host, 1.0)
        self.assertEqual(host.phase_late, th.PHASE_LATE_MAX_S)
        for _ in range(200):                                           # persistently very early
            th._note_late(host, -1.0)
        self.assertEqual(host.phase_late, -th.PHASE_LATE_MAX_S)

    def test_lateness_closed_loop_cancels_a_constant_delay(self):
        """Live trial 2: a constant delay outside the step (~50 ms) made the
        decisions late. In the closed loop the measured lateness is the delay
        minus the compensation; the integral settles at the delay, so the
        lateness goes to zero (the earlier EWMA settled at about a third)."""
        host = th._Host()
        delay = 0.05
        for _ in range(60):
            th._note_late(host, delay - host.phase_late)
        self.assertAlmostEqual(host.phase_late, delay, places=4)

    def test_every_tick_despite_a_delay_outside_the_step(self):
        """Live trial 2 (0bada28): 0.90 presses/s, every other tick. Reproduced
        with a constant 50 ms between steps (loop / sleep overhead the step
        time does not see): the capture timed to end at the tap arrived late.
        The lateness integral starts captures that much earlier."""
        from features import hold_phase as hp
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=226):
            io, clock, shots, sinces, taps, sleeps = self.io(step_s=0.236, tap_block=0.2)
            host = th._Host()
            end = clock["t"] + 30.0
            for _ in range(self.MAX_STEPS):
                if clock["t"] >= end:
                    break
                wait = th.step(host, io=io.io, log=lambda m: None)
                clock["t"] += wait + 0.05                      # the delay outside the step
        self.assertGreater(len(taps), 30.0 / hp.PERIOD_S * 0.8)    # (learning only from presses: none at all)
        gaps = [round((b - a) / hp.PERIOD_S) for a, b in zip(taps, taps[1:])]
        self.assertGreaterEqual(gaps.count(1) / len(gaps), 0.85, gaps)
        self.assertAlmostEqual(host.phase_late, 0.05, delta=0.015)

    def test_w_zero_is_the_policy_without_a_wait(self):
        """PHASE_WAIT_MAX_S 0 (and so no early aim) reproduces the policy
        before trial 3: no wait at all, each tap on its own step's frame as
        soon as that step gated it."""
        with self.env(), mock.patch.object(th, "PHASE_WAIT_MAX_S", 0.0):
            self.assertEqual(th._aim_early(), 0.0)
            io, clock, shots, sinces, taps, sleeps = self.io()
            self.run_steps(th._Host(), io, clock, 5.0)
        self.assertEqual(sleeps, [])
        self.assertTrue(taps)
        for since, tap in zip(sinces, taps):
            self.assertIn(since, shots)                     # a frame of its own step
            self.assertEqual(tap, since)                    # tapped as soon as that step gated it

    def test_the_authorising_frame_is_at_most_w_old_past_its_capture(self):
        """Coordinator 2026-12-12: the frame waits only after every gate
        passed, at most W from its arrival, so its age at the tap is at most
        its capture time + W; the passive tap keeps its pre-capture `since`."""
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io(step_s=0.226, tap_block=0.2)
            self.run_steps(th._Host(), io, clock, 10.0)
        self.assertTrue(sleeps)                             # the window is used
        for since, tap in zip(sinces, taps):
            self.assertIn(since, shots)                     # the io's shots are arrival times = since here
            self.assertLessEqual(tap - since, th.PHASE_WAIT_MAX_S + 1e-9)

    def test_a_late_offset_presses_every_other_tick(self):
        """At 150 ms the refill of a clear comes after the next auto landing:
        that tick is skipped (the set would be unmarked), so presses come
        about every other tick and never into an unrefilled field."""
        from features import hold_phase as hp
        with self.env(TRANSMUTE_HOLD_PHASE_OFFSET_MS=150):
            io, clock, shots, sinces, taps, sleeps = self.io()
            self.run_steps(th._Host(), io, clock, 12.0)
        lands = [t + self.TRUE_LATENCY for t in taps]
        gaps = [b - a for a, b in zip(lands, lands[1:])]
        self.assertTrue(gaps)
        self.assertTrue(all(g > 1.5 * hp.PERIOD_S for g in gaps), gaps)
        for a, b in zip(lands, lands[1:]):                  # the set is back before the auto lands
            auto = b - (b - self.T0) % hp.PERIOD_S
            self.assertGreaterEqual(auto, a + 0.450)

    def schedule_then(self, change):
        """A step schedules a later tap (a press's next tap, or a far plan);
        `change(env)` happens while it waits; the next step must gate on its
        own frame. Returns the taps that step sent."""
        with self.env() as env:
            io, clock, shots, sinces, taps, sleeps = self.io()
            host = th._Host()
            for _ in range(20):                             # until a step schedules a later tap
                wait = th.step(host, io=io.io, log=lambda m: None)
                if wait > 0.1:
                    break
                clock["t"] += wait
            self.assertGreater(wait, 0.1)
            with change(env):
                io.sent.clear()
                clock["t"] += wait
                th.step(host, io=io.io, log=lambda m: None)
        return _fire_inputs(io.sent)

    def test_the_scheduled_tap_goes_out_when_nothing_changed(self):
        import contextlib
        self.assertEqual(self.schedule_then(lambda env: contextlib.nullcontext()), [("ptap", *th.FIRE, 100)])

    def test_a_change_during_the_wait_prevents_the_tap(self):
        """PR #12 review: a floor move, a band change, a slot change, a
        rainbow, floor Auto on, a mode/selection change or an expired hand
        while the tap is scheduled: the authorising step's own frame and
        gates refuse it."""
        import contextlib

        def view(**v):
            @contextlib.contextmanager
            def ctx(env):
                saved = dict(env.view)
                env.view.update(v)
                try:
                    yield
                finally:
                    env.view = saved
            return ctx

        changes = {
            "floor move": lambda env: mock.patch("features.detect_floor.known_floor", return_value=70),
            "band change": lambda env: mock.patch.object(s, "TRANSMUTE_HOLD_BANDS", "60:long", create=True),
            "slot change": view(slot="plenty"),
            "auto-fire off": view(auto=False, slot=None),
            "rainbow": view(rainbow=True),
            "floor Auto on": view(floor_auto=True),
            "floor Auto unread": view(floor_auto=None),
            "Fire All": view(fire_mode="fireall"),
            "hand bomb deselected": view(selected=False),
            "hand bomb empty": view(counts={"transmuter": 900, "plenty": 0}),
            "hand expired": lambda env: mock.patch.object(th, "_hand", return_value=None),
            "owner pause": lambda env: mock.patch.object(state, "automation_paused", True),
            "drones resumed": lambda env: mock.patch("features.floors.drones_paused", return_value=False),
            "Chain unpaused": lambda env: mock.patch("features.floors.chain_paused", return_value=False),
            # CodeRabbit F3: the master switch is the first check of the authorising step (blocked())
            "master switch off": lambda env: mock.patch.object(s, "TRANSMUTE_HOLD", "off", create=True),
        }
        for name, change in changes.items():
            with mock.patch("features.bomb_select.selected_at", return_value=(False, "")):
                self.assertEqual(self.schedule_then(change), [], name)

    def wait_then(self, change):
        """Run until a step waits in the W window; `change(env)` happens
        during that wait. Returns (taps sent by that step after the wait, the
        trace of waits)."""
        import contextlib
        with self.env() as env:
            io, clock, shots, sinces, taps, sleeps = self.io(step_s=0.226, tap_block=0.2)
            stack = contextlib.ExitStack()
            state_ = {"armed": True, "fired": False, "taps_before": 0}

            def wait(sec):
                sleeps.append(sec)
                clock["t"] += sec
                if state_["armed"]:
                    state_["armed"] = False
                    state_["fired"] = True
                    state_["taps_before"] = len(_fire_inputs(io.sent))
                    stack.enter_context(change(env))
                return True
            io.io["wait"] = wait
            host = th._Host()
            with stack:
                for _ in range(self.MAX_STEPS):
                    w = th.step(host, io=io.io, log=lambda m: None)
                    if state_["fired"]:
                        break
                    clock["t"] += w
                after = _fire_inputs(io.sent)[state_["taps_before"]:]
        self.assertTrue(state_["fired"], "no step waited in the W window")
        return after

    def test_a_change_during_the_w_wait_prevents_the_tap(self):
        """Coordinator 2026-12-12: after the W wait every condition that needs
        no new frame is re-checked; any change drops the press."""
        import contextlib

        @contextlib.contextmanager
        def lock_taken(env):
            env.lock.acquire()
            try:
                yield
            finally:
                env.lock.release()

        @contextlib.contextmanager
        def stopped_pressing(env):
            th.stop_pressing()
            yield

        @contextlib.contextmanager
        def worker_stopping(env):
            th._stop_evt.set()
            try:
                yield
            finally:
                th._stop_evt.clear()

        changes = {
            "master switch off": lambda env: mock.patch.object(s, "TRANSMUTE_HOLD", "off", create=True),
            "owner pause": lambda env: mock.patch.object(state, "automation_paused", True),
            "action lock taken": lock_taken,
            "a workflow waits": lambda env: mock.patch.object(state, "workflows_waiting", ["x"], create=True),
            "rainbow": lambda env: mock.patch("features.catcher.rainbow_lasting", return_value=3.0),
            "emulator restarting": lambda env: mock.patch.object(state, "emulator_restarting", True, create=True),
            "hand expired": lambda env: mock.patch.object(th, "_hand", return_value=None),
            "hand changed": lambda env: mock.patch.object(th, "_hand",
                                                          return_value={"bomb": "veinmorph", "style": "press"}),
            "floor move": lambda env: mock.patch("features.detect_floor.known_floor", return_value=70),
            "band change": lambda env: mock.patch.object(s, "TRANSMUTE_HOLD_BANDS", "60:long", create=True),
            "stop_pressing (acquire hook)": stopped_pressing,
            "worker stopping": worker_stopping,
            "drones resumed": lambda env: mock.patch("features.floors.drones_paused", return_value=False),
            "Chain unpaused": lambda env: mock.patch("features.floors.chain_paused", return_value=False),
        }
        for name, change in changes.items():
            self.assertEqual(self.wait_then(change), [], name)

    def test_the_w_wait_presses_when_nothing_changed(self):
        import contextlib
        self.assertEqual(self.wait_then(lambda env: contextlib.nullcontext()), [("ptap", *th.FIRE, 100)])

    def test_the_default_wait_is_interruptible(self):
        """The acquire hook (stop_pressing) and the worker's stop event end
        the W wait at once; nothing holds a lock meanwhile."""
        import threading as _t
        th._wait_wake.clear()
        timer = _t.Timer(0.02, th.stop_pressing)
        timer.start()
        t0 = time.time()
        self.assertFalse(th._phase_wait(2.0))
        self.assertLess(time.time() - t0, 0.5)
        th._wait_wake.clear()
        timer = _t.Timer(0.02, th._stop_evt.set)
        timer.start()
        t0 = time.time()
        try:
            self.assertFalse(th._phase_wait(2.0))
        finally:
            th._stop_evt.clear()
        self.assertLess(time.time() - t0, 0.5)
        self.assertTrue(th._phase_wait(0.03))

    def test_the_trace_is_off_without_the_flag_and_records_steps_with_it(self):
        import json as _json
        import os as _os
        import tempfile
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io(step_s=0.226, tap_block=0.2)
            with mock.patch.dict(_os.environ, {}, clear=False):
                _os.environ.pop("OBELISK_PHASE_TRACE", None)
                with mock.patch("builtins.open", side_effect=AssertionError("no file without the flag")):
                    self.run_steps(th._Host(), io, clock, 1.5)
            with tempfile.TemporaryDirectory() as tmp:
                path = _os.path.join(tmp, "trace.jsonl")
                with mock.patch.dict(_os.environ, {"OBELISK_PHASE_TRACE": path}):
                    self.run_steps(th._Host(), io, clock, 3.0)
                rows = [_json.loads(line) for line in open(path, encoding="utf-8")]
        events = {r["event"] for r in rows}
        self.assertIn("press", events)
        self.assertIn("nap", events)
        press = next(r for r in rows if r["event"] == "press")
        for key in ("arrival", "capture", "fill", "tap_at", "wait", "late_ctl", "step_s"):
            self.assertIn(key, press)

    def test_an_unreadable_bar_presses_only_on_the_fallback(self):
        blank = np.zeros((1600, 900, 3), np.uint8)
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io()
            io.io["screen"] = lambda: (clock.__setitem__("t", clock["t"] + 0.2), (blank, clock["t"]))[1]
            host = th._Host()
            for _ in range(5):                              # 1.0 s: not due
                th.step(host, io=io.io, log=lambda m: None)
            self.assertEqual(host.presses, 0)
            clock["t"] += 0.3
            th.step(host, io=io.io, log=lambda m: None)
        self.assertEqual((host.presses, host.presses_fallback, host.presses_phase), (1, 1, 0))
        # CodeRabbit F4: the fallback press sets the refill gate like a timed one
        self.assertAlmostEqual(host.phase_set_ready, host.tap_start + 0.3 + 0.450 + th.PHASE_REFILL_MARGIN_S,
                               delta=0.002)
        self.assertIsNotNone(host.phase_pending)

    def test_no_press_leaves_the_refill_gate_alone(self):
        blank = np.zeros((1600, 900, 3), np.uint8)
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io()
            io.io["screen"] = lambda: (clock.__setitem__("t", clock["t"] + 0.2), (blank, clock["t"]))[1]
            host = th._Host()
            host.phase_set_ready = 123.0
            th.step(host, io=io.io, log=lambda m: None)
        self.assertEqual((host.presses, host.phase_set_ready), (0, 123.0))

    def test_presses_follow_a_game_speed_change(self):
        """CodeRabbit F2: the game speeds up (0.582 -> 0.45 s) mid-run; the
        clock re-seeds its period from the bar and the presses land in the
        new every-tick window (0 to 0.227 periods after the auto landing)."""
        from tests.test_hold_phase import game_fill, synth_bar
        segments = [(0.0, self.T0, 0.582), (1010.0, 1010.0, 0.45)]
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io()

            def screen():
                clock["t"] += 0.2
                shots.append(clock["t"])
                return synth_bar(game_fill(clock["t"], segments)), clock["t"]
            io.io["screen"] = screen
            host = th._Host()
            self.run_steps(host, io, clock, 30.0)
        self.assertAlmostEqual(host.phase_clock.period, 0.45, delta=0.015)
        late = [(t + self.TRUE_LATENCY - 1010.0) % 0.45 for t in taps if t > 1020.0]
        self.assertGreater(len(late), 10)
        self.assertTrue(all(0.0 <= o <= 0.227 * 0.45 for o in late), late)

    def test_a_seen_clear_corrects_the_latency(self):
        """Fresh -> cleared frames after a press bracket its landing; an
        estimate outside the bracket moves into it (on the arrival clock)."""
        from tests.test_hold_phase import field_frame
        fresh = field_frame("field_fresh_v1_f321.png")
        cleared = field_frame("field_cleared_v1_f300.png")
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=450):
            host = th._Host()
            clk = th._phase_clock(host)
            host.phase_pending = (10.0, 10.0, False)        # a press at 10.0, press frame not fresh
            th._phase_resync(host, clk, fresh, 10.15, 2)     # fresh 0.15 s after the tap
            th._phase_resync(host, clk, cleared, 10.30, 2)   # cleared by 0.30 s
        self.assertEqual(host.phase_seen, 1)
        self.assertIsNone(host.phase_pending)
        self.assertLess(clk.latency, 0.45)
        self.assertGreaterEqual(clk.latency, 0.15)
        self.assertAlmostEqual(host.phase_set_ready,
                               clk.refill_at(min(max(10.0 + clk.latency, 10.15), 10.30)) + th.PHASE_REFILL_MARGIN_S)

    def test_no_clear_by_the_bound_drops_the_observation(self):
        """Live trial 2026-12-12: a press that did not clear at once (an empty
        field) left 'fresh' frames that pushed the latency up; past
        PHASE_OBS_LO_MAX_S the observation is dropped instead."""
        from tests.test_hold_phase import field_frame
        fresh = field_frame("field_fresh_v1_f321.png")
        cleared = field_frame("field_cleared_v1_f300.png")
        with self.env():
            host = th._Host()
            clk = th._phase_clock(host)
            host.phase_pending = (10.0, 10.0, True)
            th._phase_resync(host, clk, fresh, 10.0 + th.PHASE_OBS_LO_MAX_S + 0.05, 2)
            self.assertIsNone(host.phase_pending)
            th._phase_resync(host, clk, cleared, 10.8, 2)
        self.assertEqual((host.phase_seen, clk.latency), (0, 0.3))

    def test_every_tick_presses_keep_the_set_latency(self):
        """At one press per tick the only frames are the authorising ones,
        which still show the last clear; no bracket forms, and the latency
        stays at the measured setting (no drift)."""
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io(
                field=lambda t: "field_cleared_v1_f300.png")
            host = th._Host()
            self.run_steps(host, io, clock, 6.0)
        self.assertGreater(len(taps), 6.0 / 0.582 * 0.8)
        self.assertEqual(host.phase_clock.latency, 0.3)

    def test_a_clear_before_any_fresh_frame_is_the_old_one(self):
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io(field=lambda t: "field_cleared_v1_f300.png")
            host = th._Host()
            self.run_steps(host, io, clock, 3.0)
        self.assertTrue(taps)
        self.assertEqual((host.phase_seen, host.phase_clock.latency), (0, 0.3))

    def test_no_resync_outside_the_calibrated_zone(self):
        with self.env(TRANSMUTE_HOLD_BANDS="1:inverted", floor=66):
            self.assertEqual(th.effective_timing(66), "phase")   # the bar is the same on every zone
            io, clock, shots, sinces, taps, sleeps = self.io(
                field=lambda t: "field_cleared_v1_f300.png" if int(t * 5) % 2 else "field_fresh_v1_f321.png")
            host = th._Host()
            self.run_steps(host, io, clock, 3.0)
        self.assertTrue(host.presses_phase)
        self.assertEqual((host.phase_seen, host.phase_clock.latency), (0, 0.3))

    def test_the_phase_clock_uses_the_frame_arrival(self):
        """The real screen() returns the time before the capture; the phase
        clock stamps the frame when it arrived (the latency was measured on
        that clock), while the passive tap keeps the pre-capture time."""
        from features import hold_phase
        with self.env():
            io, clock, shots, sinces, taps, sleeps = self.io()
            inner = io.io["screen"]
            befores = []

            def screen():                                   # a capture of 0.15 s
                before = clock["t"]
                img, _t = inner()                           # advances the clock 0.2 s
                clock["t"] = before + 0.15
                befores.append(before)
                return img, before
            io.io["screen"] = screen
            observed = []
            real = hold_phase.PhaseClock.observe

            def spy(clk, t, fill):
                observed.append(t)
                return real(clk, t, fill)
            with mock.patch.object(hold_phase.PhaseClock, "observe", spy):
                self.run_steps(th._Host(), io, clock, 3.0)
        self.assertTrue(observed and sinces)
        self.assertEqual(len(observed), len(befores))
        for t, before in zip(observed, befores):
            self.assertAlmostEqual(t, before + 0.15, places=9)
        self.assertTrue(set(sinces) <= set(befores))        # the passive tap's since: before the capture

    def test_a_latency_setting_change_restarts_the_estimate(self):
        host = th._Host()
        with self.env():
            clk = th._phase_clock(host)
            clk.latency = 0.42
            self.assertIs(th._phase_clock(host), clk)
            self.assertEqual(clk.latency, 0.42)
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=500):
            self.assertEqual(th._phase_clock(host).latency, 0.5)
            host.phase_clock.latency = 0.42
        # the press length is a live setting; the learned latency included the old press
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=500, TRANSMUTE_HOLD_HAND_PRESS_MS=600):
            self.assertEqual(th._phase_clock(host).latency, 0.5)

    def test_the_press_length_follows_the_setting(self):
        with self.env(TRANSMUTE_HOLD_HAND_PRESS_MS=600):
            io, clock, shots, sinces, taps, sleeps = self.io()
            self.run_steps(th._Host(), io, clock, 3.0)
        presses = _fire_inputs(io.sent)
        self.assertTrue(presses)
        self.assertTrue(all(p == ("ptap", *th.FIRE, 600) for p in presses), presses)

    def test_summary_counts_phase_presses(self):
        host, logs = th._Host(), []
        with self.env():
            th._phase_clock(host)
            host.presses, host.presses_phase, host.phase_seen = 4, 4, 3
            th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 1, logs.append)
        self.assertIn("4 hand press(es) (4 on phase, 3 clear(s) seen; latency 300 ms, period 582 ms)",
                      logs[-1])
        self.assertEqual((host.presses_phase, host.phase_seen), (0, 0))


class LongHoldStopTest(unittest.TestCase):
    """Review PR #11 (tap safety): the long hold's stop predicate re-reads the
    floor, its band and the decision on every poll, so a band flip or a new
    hand lifts Fire at once instead of after TRANSMUTE_HOLD_MAX_S."""

    def hold_polling(self, flip, polls=10):
        """A hold that polls stop() like core.tapper.hold_until; `flip(n)`
        changes the world before poll n. Returns the poll that lifted."""
        io = _IO()
        lifted_at = {}

        def hold(x, y, since, stop, max_s):
            for n in range(polls):
                flip(n)
                if stop():
                    lifted_at["n"] = n
                    return "held", n * 0.05, "stop"
            return "held", polls * 0.05, "max"
        io.io["hold"] = hold
        return io, lifted_at

    def test_steady_state_keeps_holding(self):
        with _Env(TRANSMUTE_HOLD_BANDS="60:long,1:inverted"):
            self.assertFalse(th._long_hold_stop())
            io, lifted = self.hold_polling(lambda n: None)
            _run(io=io)
        self.assertEqual(lifted, {})

    def test_the_band_flipping_to_inverted_lifts_at_once(self):
        with _Env(TRANSMUTE_HOLD_BANDS="60:long,1:inverted"):
            flips = mock.patch.object(s, "TRANSMUTE_HOLD_BANDS", "1:inverted", create=True)

            def flip(n):
                if n == 3:
                    flips.start()
            io, lifted = self.hold_polling(flip)
            try:
                _run(io=io)
            finally:
                flips.stop()
        self.assertEqual(lifted, {"n": 3})

    def test_a_floor_move_into_the_inverted_band_lifts(self):
        with _Env(TRANSMUTE_HOLD_BANDS="60:long,1:inverted"):
            moves = mock.patch("features.detect_floor.known_floor", return_value=2)

            def flip(n):
                if n == 2:
                    moves.start()
            io, lifted = self.hold_polling(flip)
            try:
                _run(io=io)
            finally:
                moves.stop()
        self.assertEqual(lifted, {"n": 2})

    def test_an_unknown_floor_or_the_master_off_lifts(self):
        with _Env(), mock.patch("features.detect_floor.known_floor", return_value=None):
            self.assertTrue(th._long_hold_stop())
        with _Env(TRANSMUTE_HOLD="off"):
            self.assertTrue(th._long_hold_stop())

    def test_the_decision_hand_changing_lifts(self):
        with _Env(TRANSMUTE_HOLD_BANDS="60:long,1:inverted"):
            hands = mock.patch.object(th, "_hand", return_value=PRESS)

            def flip(n):
                if n == 4:
                    hands.start()
            io, lifted = self.hold_polling(flip)
            try:
                _run(io=io)
            finally:
                hands.stop()
        self.assertEqual(lifted, {"n": 4})
        for hand, slot in ((None, "plenty"), (HAND, "transmuter"), (HAND, None)):
            with _Env(hand=hand, slot=slot):
                self.assertTrue(th._long_hold_stop(), (hand, slot))

    def test_busy_still_lifts(self):
        with _Env() as env:
            env.lock.acquire()
            self.assertTrue(th._long_hold_stop())
            env.lock.release()


class FireModeReadTest(unittest.TestCase):
    """The fire-mode icon on live frames (2026-12-11 saturn, metrics fixture)."""

    def test_modes(self):
        fireall = cv2.imread(str(DATA / "transmuter_selected_fireall.png"))
        self.assertEqual(th.read(fireall)["fire_mode"], "fireall")
        v = th.read(fireall, "plenty")
        self.assertFalse(v["selected"])                    # the Transmuter has the gold frame
        slow = cv2.imread(str(Path(__file__).parent / "data" / "metrics" / "bomb_panel_fire_slow.png"))
        gray = cv2.cvtColor(slow, cv2.COLOR_BGR2GRAY)
        self.assertEqual(th.fire_mode(gray), "slow")


if __name__ == "__main__":
    unittest.main()


class HoldFloorGateTest(unittest.TestCase):
    """Owner 2026-12-12: below TRANSMUTE_HOLD_MIN_FLOOR the Transmuter is
    picked as it used to be (the hold's Plenty swap only from that floor)."""

    def test_swap_only_from_the_min_floor(self):
        from unittest import mock
        from features import floors
        with mock.patch.object(floors.s, "TRANSMUTE_HOLD", "long", create=True), \
                mock.patch.object(floors.s, "TRANSMUTE_HOLD_MIN_FLOOR", 60, create=True):
            self.assertTrue(floors.transmute_hold_here(65))
            self.assertTrue(floors.transmute_hold_here(60))
            self.assertFalse(floors.transmute_hold_here(46))
            self.assertFalse(floors.transmute_hold_here(None))
        with mock.patch.object(floors.s, "TRANSMUTE_HOLD", "long", create=True), \
                mock.patch.object(floors.s, "TRANSMUTE_HOLD_MIN_FLOOR", 0, create=True):
            self.assertTrue(floors.transmute_hold_here(None))
        with mock.patch.object(floors.s, "TRANSMUTE_HOLD", "off", create=True):
            self.assertFalse(floors.transmute_hold_here(65))


class ActionLockHookTest(unittest.TestCase):
    """Coordinator 2026-12-12 (PR #11, owner: "unpause prior to another
    workflow getting the lock"): config.app_state.ActionLock runs an
    acquire-side hook; floors._acquire_hook stops the hold and puts back
    drones and the held Chain before the acquiring thread's own body."""

    def setUp(self):
        from features import floors
        self.floors = floors
        for name in ("_drones_paused", "_chain_held"):
            self.addCleanup(setattr, floors, name, getattr(floors, name))
        saved = th._ready_ts
        self.addCleanup(setattr, th, "_ready_ts", saved)

    def lock(self, hook=None):
        lock = state.ActionLock()
        lock.set_acquire_hook(hook if hook is not None else self.floors._acquire_hook)
        return lock

    def test_same_api_as_a_lock(self):
        lock = self.lock(hook=lambda: None)
        self.assertTrue(lock.acquire())
        self.assertTrue(lock.locked())
        self.assertFalse(lock.acquire(blocking=False))
        self.assertFalse(lock.acquire(timeout=0.01))
        lock.release()
        with lock:
            self.assertTrue(lock.locked())
        self.assertFalse(lock.locked())
        self.assertIsInstance(state.ingame_action_lock, state.ActionLock)

    def test_hook_after_success_only_never_raises_never_nested(self):
        calls = []
        inner = self.lock(hook=lambda: calls.append("inner"))

        def hook():
            calls.append("outer")
            inner.acquire()               # a take inside the hook: no nested hook
            inner.release()
            raise RuntimeError("boom")    # swallowed
        lock = self.lock(hook=hook)
        self.assertTrue(lock.acquire())
        self.assertFalse(lock.acquire(blocking=False))
        lock.release()
        self.assertEqual(calls, ["outer"])
        with state.action_lock_hook_suppressed():
            lock.acquire()
        lock.release()
        self.assertEqual(calls, ["outer"])
        lock.acquire()                    # suppression ended
        lock.release()
        self.assertEqual(calls, ["outer", "outer"])

    def test_nothing_held_costs_no_capture(self):
        self.floors._chain_held = False
        th._ready_ts = 0.0
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore, \
                mock.patch("core.screen_cache.get_screen") as grab:
            lock = self.lock()
            with lock:
                pass
        restore.assert_not_called()
        grab.assert_not_called()

    def test_a_workflow_taking_the_lock_mid_press_restores_first(self):
        events = []
        self.floors._drones_paused, self.floors._chain_held = True, True
        th._mark_ready()                                   # the hold is pressing

        def restore(*a, **k):
            events.append(("restore", k.get("drones")))
            self.floors._drones_paused = self.floors._chain_held = False
        with mock.patch.object(self.floors, "resume_drones_for_leaving", side_effect=restore), \
                mock.patch.object(state, "automation_paused", False), \
                mock.patch("features.catcher.rainbow_lasting", return_value=0.0):
            lock = self.lock()
            with state.acquiring_for("craft_and_buy"), lock:
                events.append("first tap")
        self.assertEqual(events, [("restore", True), "first tap"])
        self.assertFalse(th.pressing_recently())             # the worker was stopped

    def test_a_held_chain_alone_restores_only_the_chain(self):
        self.floors._drones_paused, self.floors._chain_held = True, True   # drones: the normal rule's
        th._ready_ts = 0.0
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore, \
                mock.patch.object(state, "automation_paused", False), \
                mock.patch("features.catcher.rainbow_lasting", return_value=0.0):
            with self.lock():
                pass
        self.assertEqual(restore.call_args.kwargs.get("drones"), False)

    def test_the_auto_fire_check_does_not_stop_the_hold(self):
        th._mark_ready()
        self.floors._chain_held = True
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore:
            lock = self.lock()
            with state.acquiring_for("floor_manager"), lock:
                pass
        restore.assert_not_called()
        self.assertTrue(th.pressing_recently())

    def test_owner_pause_and_rainbow_stop_without_taps(self):
        for paused, rainbow in ((True, 0.0), (False, 3.0)):
            th._mark_ready()
            self.floors._chain_held = True
            with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore, \
                    mock.patch.object(state, "automation_paused", paused), \
                    mock.patch("features.catcher.rainbow_lasting", return_value=rainbow):
                with self.lock():
                    pass
            restore.assert_not_called()
            self.assertFalse(th.pressing_recently(), (paused, rainbow))
            self.assertTrue(self.floors._chain_held)          # flagged for manage_autofire

    def test_the_workers_own_lock_takes_do_not_run_the_hook(self):
        hook = mock.Mock()
        lock = self.lock(hook=hook)
        self.floors._drones_paused, self.floors._chain_held = True, True
        with mock.patch.object(state, "ingame_action_lock", lock), \
                mock.patch.object(state, "automation_paused", False), \
                mock.patch("features.catcher.rainbow_lasting", return_value=0.0), \
                mock.patch.object(self.floors, "resume_drones_for_leaving"), \
                mock.patch.object(th, "busy", return_value=""):
            th._restore(th._Host(), _IO().io, lambda m: None)
            th._setup(None, lambda: None, lambda *a: None, lambda s: None, lambda m: None,
                      hand={"bomb": "plenty", "style": "press"})
        hook.assert_not_called()
        self.assertFalse(lock.locked())

    def test_the_worker_stays_ready_while_the_auto_fire_check_holds_the_lock(self):
        with _InvEnv() as env:
            host = th._Host()
            th.step(host, io=_IO().io, log=lambda m: None, now=1000)
            env.lock.acquire()
            with mock.patch.object(state, "workflows_running", "floor_manager"), \
                    mock.patch.object(th, "_restore") as restore:
                th.step(host, io=_IO().io, log=lambda m: None, now=1001)
            env.lock.release()
        restore.assert_not_called()
        self.assertTrue(th.pressing_recently())


class FloorMoveRestoreTest(unittest.TestCase):
    """Coordinator 2026-12-12 (PR #11): floor_manager is exempt from the
    acquire hook, so its floor moves restore first: every bot floor move
    opens Floor Select through floors._open_panel (PANEL_BUTTON (840,660) is
    not a leave-the-mine tap box). A game-side floor Auto step cannot happen:
    a press needs floor Auto off on its frame."""

    def setUp(self):
        from features import floors
        self.floors = floors
        for name in ("_drones_paused", "_chain_held"):
            self.addCleanup(setattr, floors, name, getattr(floors, name))
        saved = th._ready_ts
        self.addCleanup(setattr, th, "_ready_ts", saved)

    def test_panel_button_is_not_a_leave_the_mine_tap(self):
        self.assertFalse(tapper.leaves_mine(*self.floors.PANEL_BUTTON))

    def test_floor_manager_move_restores_before_the_panel_tap(self):
        events = []
        self.floors._drones_paused, self.floors._chain_held = True, True
        th._mark_ready()

        def restore(*a, **k):
            events.append(("restore", k.get("why"), k.get("drones")))
            self.floors._drones_paused = self.floors._chain_held = False
        lock = state.ActionLock()
        lock.set_acquire_hook(self.floors._acquire_hook)
        with mock.patch.object(self.floors, "resume_drones_for_leaving", side_effect=restore), \
                mock.patch.object(state, "automation_paused", False), \
                mock.patch("features.catcher.rainbow_lasting", return_value=0.0):
            with state.acquiring_for("floor_manager"), lock:      # exempt: nothing yet
                self.assertEqual(events, [])
                self.floors._open_panel(lambda: None, lambda x, y: events.append(("tap", x, y)),
                                        lambda s: None)
        self.assertEqual(events, [("restore", "opening Floor Select", True), ("tap", *self.floors.PANEL_BUTTON)])
        self.assertFalse(th.pressing_recently())

    def test_nothing_held_opens_the_panel_without_a_capture(self):
        self.floors._chain_held = False
        th._ready_ts = 0.0
        taps = []
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore:
            self.floors._open_panel(lambda: None, lambda x, y: taps.append((x, y)), lambda s: None)
        restore.assert_not_called()
        self.assertEqual(taps, [self.floors.PANEL_BUTTON])

    def test_a_press_needs_floor_auto_off(self):
        for floor_auto, msg in ((True, "floor Auto on"), (None, "floor Auto not recognised")):
            with _InvEnv(view={"floor_auto": floor_auto}):
                _wait, sent, logs, _ = _run()
            self.assertEqual(sent, [], floor_auto)
            self.assertIn(msg, logs[-1])
        with _InvEnv(view={"floor_auto": False}):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 100)])

    def test_the_long_hold_does_not_read_floor_auto(self):
        with _Env(view={"floor_auto": None}):
            _wait, sent, _logs, _ = _run()
        self.assertTrue(sent)


class FloorAutoReadTest(unittest.TestCase):
    def test_floor_auto_on_live_frames(self):
        self.assertIs(th.read(cv2.imread(str(DATA / "transmuter_selected_fireall.png")))["floor_auto"], False)
        self.assertIs(th.read(cv2.imread(str(DATA / "plenty_auto_chain_selected.png")))["floor_auto"], True)
