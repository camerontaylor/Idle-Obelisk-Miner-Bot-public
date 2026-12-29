import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from tests.frame_helpers import isolate_temp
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
        self.over = {"TRANSMUTE_HOLD": "pulse", "TRANSMUTE_HOLD_MIN_FLOOR": 0, "TRANSMUTE_HOLD_MAX_S": 20.0,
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

    def test_the_log_names_the_settled_reason(self):
        """2026-12-29: one waiting line a minute left "not on the mine" as the
        last line while something else blocked. A reason that holds is logged,
        a flip is not, a start and a stop always are."""
        host, logs = th._Host(), []
        env = _Env()
        env.__enter__()
        self.addCleanup(env.__exit__)

        def note(at, reason):
            with mock.patch.object(th.time, "time", return_value=at):
                th._note(host, reason, logs.append)
        note(1000.0, "")
        note(1001.0, "not on the mine")
        note(1002.0, "floor unknown")                     # a flip: silent
        note(1003.0, "not on the mine")
        note(1010.0, "not on the mine")                   # already the last line
        self.assertEqual(logs[1:], ["[TRANSMUTE_HOLD] stopped: not on the mine"])
        note(1011.0, "no background input in the decision")
        note(1012.0, "action lock busy")                  # a yield changes nothing
        note(1013.0, "no background input in the decision")
        self.assertEqual(len(logs), 2)                    # not settled yet
        note(1014.0, "no background input in the decision")
        note(1020.0, "no background input in the decision")
        self.assertEqual(logs[2:], ["[TRANSMUTE_HOLD] waiting: no background input in the decision"])
        note(1021.0, "")
        self.assertIn("pulse: firing the Transmuter", logs[-1])

    def test_a_rainbow_frame_does_not_block(self):
        """Owner 2026-12-12: a rainbow / star shower only means more ore for
        that tick; the worker acts exactly as on a plain frame."""
        with _Env():
            _wait, plain, _logs, _ = _run()
        with _Env(view={"rainbow": True}):
            _wait, sent, _logs, _ = _run()
        self.assertTrue(plain)
        self.assertEqual([e[0] for e in sent], [e[0] for e in plain])

    def test_a_press_on_a_rainbow_frame_is_counted_and_summarised(self):
        host = th._Host()
        with _InvEnv(view={"rainbow": True}):
            _wait, sent, _logs, host = _run(host=host, now=1000.0)
        self.assertTrue(any(e[0] == "ptap" for e in sent), sent)
        self.assertEqual((host.presses, host.presses_rainbow), (1, 1))
        logs = []
        th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 1, logs.append)
        self.assertIn("1 on a rainbow frame", logs[0])
        self.assertEqual(host.presses_rainbow, 0)


class CherrySpendTest(unittest.TestCase):
    """Owner 2026-12-19: free Cherry stacks (every panel count green) go to a
    Battery Fire All (bomb_spend_cherry), not to the hold's slow Fire."""

    GREEN = {"cherry": True, "counts": {"transmuter": 900, "plenty": 800, "battery": 234}}

    def test_green_counts_read_as_pending_stacks(self):
        from features import floors
        green = cv2.imread(str(DATA / "transmuter_selected_fireall.png"))   # Cherry overlay 365
        white = cv2.imread(str(DATA.parent / "floors" / "drones_running_bomb_panel.png"))
        self.assertIs(floors.cherry_pending(green), True)
        self.assertIs(floors.cherry_pending(white), False)
        self.assertEqual(th._read_count(green, th.BATTERY), 234)
        self.assertIsNone(floors.cherry_pending(np.zeros((1600, 900, 3), np.uint8)))

    def _step(self, host, view, now, queued=True):
        with _Env(view=view), mock.patch("features.workflows.queue_run", return_value=queued) as q:
            wait, sent, logs, host = _run(host=host, now=now)
        return wait, sent, logs, q

    def test_pending_stacks_queue_a_battery_fire_all_instead_of_firing(self):
        host = th._Host()
        wait, sent, logs, q = self._step(host, self.GREEN, 1000.0)
        self.assertEqual(sent, [])
        self.assertEqual(wait, th.IDLE_S)
        q.assert_called_once_with("bomb_spend_cherry", priority="urgent", source="transmute hold")
        self.assertIn("Battery 234", logs[-1])
        # while that run may still be going: no Fire and no second queue
        _wait, sent, _logs, q = self._step(host, self.GREEN, 1003.0)
        self.assertEqual(sent, [])
        q.assert_not_called()

    def test_the_next_stack_is_spent_at_once_after_the_counts_were_white(self):
        """Owner 2026-12-28: no timer after a Fire All."""
        host = th._Host()
        self._step(host, self.GREEN, 1000.0)
        self._step(host, {"cherry": False}, 1002.0)
        _wait, _sent, _logs, q = self._step(host, self.GREEN, 1002.5)
        q.assert_called_once()

    def test_gives_up_after_max_tries_and_resets_on_white(self):
        host = th._Host()
        now = 1000.0
        for _ in range(th.CHERRY_MAX_TRIES):
            _wait, sent, _logs, q = self._step(host, self.GREEN, now)
            self.assertEqual(sent, [])
            q.assert_called_once()
            now += th.CHERRY_RETRY_S
        _wait, sent, _logs, q = self._step(host, self.GREEN, now)
        q.assert_not_called()
        self.assertTrue(sent)                          # the hold fires again
        self._step(host, {"cherry": False}, now + 1)
        self.assertEqual(host.cherry_tries, 0)

    def test_a_white_panel_resets_even_when_a_gate_refuses(self):
        # CodeRabbit PR #120: the reset ran only past the slot gate, so an
        # exhausted counter survived a white frame with auto-fire off.
        host = th._Host()
        host.cherry_tries = th.CHERRY_MAX_TRIES
        _wait, sent, logs, _q = self._step(host, {"cherry": False, "auto": False}, 2000.0)
        self.assertEqual(sent, [])
        self.assertTrue(any("auto-fire is off" in m for m in logs), logs)
        self.assertEqual(host.cherry_tries, 0)

    def test_fires_on_when_the_battery_is_empty_or_stacks_unknown(self):
        for view in ({"cherry": True, "counts": {"transmuter": 900, "plenty": 800, "battery": 0}},
                     {"cherry": True},                 # Battery unread
                     {"cherry": None, "counts": dict(self.GREEN["counts"])}):
            _wait, sent, _logs, q = self._step(th._Host(), view, 1000.0)
            q.assert_not_called()
            self.assertTrue(sent, view)

    def test_a_refused_queue_does_not_stop_the_hold(self):
        _wait, sent, _logs, _q = self._step(th._Host(), self.GREEN, 1000.0, queued=False)
        self.assertTrue(sent)


class CherryInlineTest(unittest.TestCase):
    """Owner 2026-12-28: a stack below 5 is spent by the worker itself: the
    Battery, one Fire per charge, the Transmuter again."""

    def run_game(self, stack, lost_taps=(), method="grpc", battery=50, arriving=0, selectable=True):
        """A small game: taps change the selection and the stack; a frame is
        the dict of what it shows."""
        game = {"sel": th.TRANSMUTER, "stack": stack, "t": 100.0, "fires": 0}
        sent = []

        def ptap(x, y, since, ms):
            sent.append((x, y))
            game["t"] += 0.06
            if (x, y) == th.FIRE:
                game["fires"] += 1
                if game["fires"] not in lost_taps and game["sel"] == th.BATTERY:
                    game["stack"] = max(0, game["stack"] - 1)
                    if game["fires"] <= arriving:
                        game["stack"] += 1
            elif selectable:
                game["sel"] = (x, y)
            return "tapped"

        def screen():
            game["t"] += 0.01
            return dict(game), game["t"]
        io = {"screen": screen, "ptap": ptap, "tap": None, "hold": None, "mono": lambda: game["t"],
              "sleep": lambda sec: game.__setitem__("t", game["t"] + sec)}
        view = {"cherry": True, "stack": stack, "counts": {"transmuter": 900, "plenty": 800, "battery": battery}}
        host, logs = th._Host(), []
        with _Env(view=view) as env, \
                mock.patch("core.tapper.input_method", return_value=method), \
                mock.patch("features.workflows.queue_run", return_value=True) as q, \
                mock.patch.object(th.cv2, "cvtColor", lambda img, _c: img), \
                mock.patch.object(th, "fire_mode", return_value="slow"), \
                mock.patch("features.floors.cherry_pending", lambda img: img["stack"] > 0), \
                mock.patch("features.floors.cherry_stack", lambda img: img["stack"] or None), \
                mock.patch("features.bomb_select.selected_at", lambda img, x, y: (img["sel"] == (x, y), "")):
            wait = th.step(host, io=io, log=logs.append, now=1000.0)
            self.assertFalse(env.lock.locked())
        return host, sent, logs, q, wait

    def test_one_fire_per_charge_between_the_two_selections(self):
        for stack in (1, 4):
            host, sent, logs, q, wait = self.run_game(stack)
            self.assertEqual(sent, [th.BATTERY] + [th.FIRE] * stack + [th.TRANSMUTER])
            self.assertEqual((host.cherry_spent, host.cherry_failed, host.cherry_tries), (stack, 0, 0))
            self.assertLess(wait, 0.1)
            q.assert_not_called()
            self.assertIn(f"{stack} of {stack} spent", logs[-1])

    def test_a_lost_tap_is_repeated_and_the_taps_are_bounded(self):
        _host, sent, _logs, _q, _w = self.run_game(2, lost_taps=(1,))
        self.assertEqual(sent.count(th.FIRE), 3)
        host, sent, _logs, _q, _w = self.run_game(2, lost_taps=range(99))
        self.assertEqual(sent.count(th.FIRE), 4)
        self.assertEqual(sent[-1], th.TRANSMUTER)
        self.assertEqual((host.cherry_failed, host.cherry_tries), (1, 1))

    def test_no_fire_unless_the_battery_shows_selected(self):
        _host, sent, _logs, _q, _w = self.run_game(3, selectable=False)
        self.assertEqual(sent, [th.BATTERY, th.TRANSMUTER])

    def test_a_larger_stack_or_adb_input_goes_to_the_fire_all(self):
        for kw in ({"stack": 5}, {"stack": 2, "method": "adb"}):
            _host, sent, _logs, q, _w = self.run_game(**kw)
            self.assertEqual(sent, [])
            q.assert_called_once()

    def test_the_stack_is_read_over_the_icon(self):
        from features import floors
        for name, stack in (("transmute_hold/transmuter_selected_fireall", 365), ("catcher/magma_floor_16", 1),
                            ("floors/stream_banner_floor_34", 2), ("challenges/main_menu_dot", 3),
                            ("lootbug/bank_counter_7", 4), ("floors/autofire_on_founders", 5),
                            ("floors/banner_floor_9", 6), ("floors/autofire_on_plenty", 7),
                            ("catcher/rock_swap_0", 8), ("grainbow/snow_0", 9), ("bombs/panel_veinmorpher_1740", 14),
                            ("floors/drones_running_bomb_panel", None)):
            img = cv2.imread(str(DATA.parent / f"{name}.png"))
            self.assertEqual(floors.cherry_stack(img), stack, name)


class PolicyTest(unittest.TestCase):
    """bomb_policy.transmute_hold_pick (owner 2026-12-11)."""

    def pick(self, want, plenty=900, trans=800, on=True, exact=True, applied="transmuter"):
        from features import bomb_policy as bp
        return bp.transmute_hold_pick(want, {"plenty": plenty, "transmuter": trans}, on=on,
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
            got, reason = bp.transmute_hold_pick(want, {"plenty": 900, "transmuter": 800}, on=True,
                                                 exact=True, applied="exp", force=True)
            self.assertEqual(got, "plenty", want)
            self.assertIn("transmute hold", reason)
        for want in (None, "pulse"):
            self.assertEqual(bp.transmute_hold_pick(want, {"plenty": 900, "transmuter": 800}, on=True,
                                                    exact=True, applied="exp", force=True),
                             (want, ""))
        # forced but the setting off or a stock empty: unchanged
        self.assertEqual(bp.transmute_hold_pick("exp", {"plenty": 900, "transmuter": 800}, on=False,
                                                exact=True, applied="exp", force=True), ("exp", ""))
        self.assertEqual(bp.transmute_hold_pick("exp", {"plenty": 900, "transmuter": 0}, on=True,
                                                exact=True, applied="exp", force=True), ("exp", ""))

    def test_no_force_keeps_exp(self):
        self.assertEqual(self.pick("exp"), ("exp", ""))

    def test_guessed_floors_only_hold_the_slot_bomb(self):
        # The Grainbow hunting exception went (PR 1 of docs/COMBO_ROWS_PLAN.md):
        # only the guessed-floor rule is left.
        self.assertEqual(self.pick("transmuter", exact=False), ("transmuter", ""))
        self.assertEqual(self.pick("early", exact=False, applied="plenty")[0], "plenty")


class VariantTest(unittest.TestCase):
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
            self.assertIn(("ptap", *th.FIRE, th.TAP_MS), io.sent)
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
        isolate_temp(self, "transmute-hold-")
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
                   mock.patch("features.drone_suits.settle",
                              return_value={"status": "shadow"}),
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

    def test_every_facts_call_carries_the_leave_and_hold_inputs(self):
        """Review follow-up: the suit row's facts.live must get `away` and
        `hold_mode` like the main table's call, or the two views of one floor
        disagree (and suit facts always read False/"off")."""
        from features.policy import facts as policy_facts
        calls = []
        real = policy_facts.live

        def spy(**kw):
            calls.append(kw)
            return real(**kw)

        with mock.patch.object(s, "TRANSMUTE_HOLD_MIN_FLOOR", 60, create=True), \
                mock.patch.object(policy_facts, "live", side_effect=spy):
            self._run()
        self.assertGreaterEqual(len(calls), 2, calls)
        for kw in calls:
            self.assertIn("away", kw)
            self.assertFalse(kw["away"])
            self.assertEqual(kw["hold_mode"], "pulse", kw)


class PulsePhaseTest(unittest.TestCase):
    """TRANSMUTE_HOLD_PULSE_TIMING phase (owner 2026-12-16): Plenty on
    auto-fire, the pulsed Transmuter timed from the auto-fire timer bar to
    land TRANSMUTE_HOLD_PULSE_OFFSET_MS (-60) against the next Plenty landing,
    so it marks the fresh set just before Plenty clears it."""

    T0, PERIOD, LATENCY = 1000.05, 0.600, 0.070

    def _sim(self, seconds=12.0, capture=0.035, **over):
        from tests.test_hold_phase import synth_bar, true_fill
        clock = {"t": 1000.0}
        landings, taps = [], []
        io = _IO()

        def screen():
            before = clock["t"]
            clock["t"] += capture
            return synth_bar(true_fill(clock["t"] - 0.01, self.T0, self.PERIOD)), before

        def ptap(x, y, since, ms):
            io.sent.append(("ptap", x, y, ms))
            taps.append(clock["t"])
            landings.append(clock["t"] + self.LATENCY)
            return "tapped"

        def wait(sec):
            clock["t"] += sec
            return True
        io.io.update(screen=screen, ptap=ptap, clock=lambda: clock["t"], mono=lambda: clock["t"],
                     pulse_wait=wait, sleep=lambda _s: None)
        settings = dict(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_PULSE_TIMING="phase",
                        TRANSMUTE_HOLD_PULSE_OFFSET_MS=-60, GAME_SPEED=1.25 / 0.6,
                        TRANSMUTE_HOLD_PHASE_LATENCY_MS=70, TRANSMUTE_HOLD_HAND_PRESS_MS=30)
        settings.update(over)
        host = th._Host()
        with _Env(**settings):
            end = clock["t"] + seconds
            while clock["t"] < end:
                w = th.step(host, io=io.io, log=lambda m: None)
                clock["t"] += max(w, 0.001)
        return host, io, landings

    def _against_plenty(self, landings):
        """Each Transmuter landing against the nearest auto Plenty landing (s)."""
        out = []
        for L in landings:
            k = round((L - self.T0) / self.PERIOD)
            out.append(L - (self.T0 + k * self.PERIOD))
        return out

    def test_lands_60_ms_before_the_auto_plenty(self):
        host, io, landings = self._sim()
        self.assertGreaterEqual(len(landings), 8)
        rel = self._against_plenty(landings)
        for r in rel:
            self.assertAlmostEqual(r, -0.060, delta=0.015)
        self.assertTrue(all(e[3] == 30 for e in io.sent))           # the hand press length
        self.assertEqual(th.status(), "pulse@phase-60:tapping")

    def test_tap_every_rounds_to_whole_ticks(self):
        _host, _io, landings = self._sim(TRANSMUTE_HOLD_TAP_EVERY_MS=1250)
        gaps = [round((b - a) / self.PERIOD) for a, b in zip(landings, landings[1:])]
        self.assertTrue(gaps and all(g == 2 for g in gaps), gaps)     # every other tick
        _host, _io, landings = self._sim(TRANSMUTE_HOLD_TAP_EVERY_MS=600)
        gaps = [round((b - a) / self.PERIOD) for a, b in zip(landings, landings[1:])]
        self.assertTrue(gaps and all(g == 1 for g in gaps), gaps)     # every tick

    def test_the_offset_is_the_setting(self):
        _host, _io, landings = self._sim(TRANSMUTE_HOLD_PULSE_OFFSET_MS=-100)
        for r in self._against_plenty(landings):
            self.assertAlmostEqual(r, -0.100, delta=0.015)

    def test_the_tap_is_never_more_than_gate_valid_after_its_frame(self):
        host, _io, _landings = self._sim()
        self.assertGreater(host.pulse_phase, 0)
        self.assertEqual(host.pulse_fallback, 0)

    def test_an_unreadable_bar_falls_back_to_the_interval(self):
        with _Env(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_PULSE_TIMING="phase", TRANSMUTE_HOLD_TAP_EVERY_MS=2000):
            wait, sent, _logs, host = _run()                    # a 4x4 frame has no bar
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS)])
        self.assertEqual((host.taps, host.pulse_fallback), (1, 1))

    def test_interval_is_the_default(self):
        with _Env(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_TAP_EVERY_MS=2000):
            wait, sent, _logs, host = _run()
        self.assertEqual(th.pulse_timing(), "interval")
        self.assertEqual(host.pulse_fallback, 0)
        self.assertAlmostEqual(wait, 2.0, delta=0.05)

    def _wait_then(self, action):
        """A sim whose first tap wait runs `action(clock)` (late wake-ups,
        a switch change); returns (io, host)."""
        from tests.test_hold_phase import synth_bar, true_fill
        clock = {"t": 1000.0}
        io = _IO()
        hosts = []

        def wait(sec):
            clock["t"] += sec
            action(clock)
            return True

        def ptap(x, y, since, ms):
            io.sent.append(("ptap", x, y, ms, clock["t"] - hosts[0].frame_arrival))
            return "tapped"
        io.io.update(screen=lambda: (synth_bar(true_fill(clock["t"], self.T0, self.PERIOD)), clock["t"]),
                     clock=lambda: clock["t"], mono=lambda: clock["t"], pulse_wait=wait, ptap=ptap)
        return io, clock, hosts

    def test_a_late_wake_skips_the_tap(self):
        io, clock, hosts = self._wait_then(lambda c: c.__setitem__("t", c["t"] + 0.2))
        with _Env(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            hosts.append(th._Host())
            for _ in range(20):
                clock["t"] += max(0.001, th.step(hosts[0], io=io.io, log=lambda m: None))
        self.assertEqual(io.sent, [])
        self.assertGreater(hosts[0].pulse_skips, 0)

    def test_on_time_taps_are_within_gate_valid_of_their_frame(self):
        io, clock, hosts = self._wait_then(lambda c: None)
        with _Env(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            hosts.append(th._Host())
            for _ in range(40):
                clock["t"] += max(0.001, th.step(hosts[0], io=io.io, log=lambda m: None))
        self.assertTrue(io.sent)
        self.assertTrue(all(e[4] <= th.GATE_VALID_S for e in io.sent))

    def test_switching_off_during_the_wait_skips_the_tap(self):
        def off(_c):
            s.TRANSMUTE_HOLD = "off"
        io, clock, hosts = self._wait_then(off)
        with _Env(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            hosts.append(th._Host())
            for _ in range(20):
                clock["t"] += max(0.001, th.step(hosts[0], io=io.io, log=lambda m: None))
        self.assertEqual(io.sent, [])

    def test_a_lock_taken_during_the_wait_sends_nothing(self):
        from tests.test_hold_phase import synth_bar, true_fill
        clock = {"t": 1000.0}
        io = _IO()
        env_box = {}

        def wait(sec):
            env_box["env"].lock.acquire()               # another feature took the lock meanwhile
            return th._pulse_wait(0.02)
        io.io.update(screen=lambda: (synth_bar(true_fill(clock["t"], self.T0, self.PERIOD)), clock["t"]),
                     clock=lambda: clock["t"], mono=lambda: clock["t"], pulse_wait=wait)
        with _Env(TRANSMUTE_HOLD="pulse", TRANSMUTE_HOLD_PULSE_TIMING="phase") as env:
            env_box["env"] = env
            host = th._Host()
            for _ in range(5):
                if env.lock.locked():
                    break
                clock["t"] += th.step(host, io=io.io, log=lambda m: None)
            env.lock.release()
        self.assertEqual(io.sent, [])
        self.assertEqual(host.pulse_skips, 1)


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
                 mock.patch.object(floors, "hold_table_wants", return_value=("paused", self.drones[0])),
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
        self.assertEqual(th.status(), "transmute+pulse:plenty@750:pressing")
        self.assertIn("transmute+pulse: pressing Plenty", logs[0])

    def test_press_length_and_interval_settings(self):
        with _InvEnv(TRANSMUTE_HOLD_HAND_EVERY_MS=1250, TRANSMUTE_HOLD_HAND_PRESS_MS=300):
            wait, sent, _logs, _host = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 300)])
        self.assertAlmostEqual(wait, 1.25, delta=0.05)
        self.assertEqual(th.status(), "transmute+pulse:plenty@1250:pressing")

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
        self.assertEqual(th.status(), "transmute+pulse:plenty@750:pressing:drones-running")
        with _InvEnv(drones=("paused", True)):
            _run()
        self.assertEqual(th.status(), "transmute+pulse:plenty@750:pressing")

    def test_a_hold_hand_on_an_inverted_band_waits(self):
        with _InvEnv(hand=HAND):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("does not fit the inverted band", logs[-1])
        with _InvEnv(hand=PRESS, floor=70):                    # the pulse band on 70
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("does not fit the pulse band", logs[-1])

    def test_the_veinmorpher_hand(self):
        hand = {"bomb": "veinmorph", "style": "press"}
        with _InvEnv(hand=hand, view={"counts": {"veinmorph": 900, "transmuter": 800}}) as env:
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, 100)])
        self.assertEqual(env.read_bombs, ["veinmorph"])
        self.assertEqual(th.status(), "transmute+pulse:veinmorph@750:pressing")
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
        for env in (_InvEnv(view={"on_mine": False}), _InvEnv(view={"counts": {"plenty": 0, "transmuter": 9}}),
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
                mock.patch.object(drone_pause, "toggle_state",
                                  side_effect=lambda name, img: next(looks) if name == "chain" else "paused"), \
                mock.patch.object(floors, "hold_table_wants", return_value=("paused", "paused")), \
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

    def test_a_chain_table_running_never_makes_the_worker_ready(self):
        """Review (PR #12): where the Chain table keeps the Chain running (a
        crit floor), the worker does not mark itself ready, so hold_fact
        never reads "inverted" and the drone rows never pause the drones for
        a hold that cannot press; no setup tap either."""
        from features import drone_pause, floors
        th._ready_ts = 0.0
        with _InvEnv(chain_paused=False), \
                mock.patch("features.bomb_select.selected_at", return_value=(True, "")), \
                mock.patch.object(drone_pause, "toggle_state", return_value="running"), \
                mock.patch.object(floors, "hold_table_wants", return_value=("running", "paused")) as wants, \
                mock.patch.object(floors, "note_chain_look"):
            _wait, sent, _logs, host = _run()
        self.assertEqual(sent, [])
        self.assertEqual(th._ready_ts, 0.0)
        self.assertFalse(th.pressing_recently())
        self.assertEqual(host.reason, "Chain wanted running here (Chain table)")
        self.assertTrue(wants.call_args.kwargs.get("assume_ready"))


class LeavePressingWakeTest(unittest.TestCase):
    """Coordinator 2026-12-12: when the hold stops and cannot put drones /
    Chain back itself, it queues one urgent floor_manager check (the buff
    watchers' path), once per edge, with a cooldown."""

    def run_steps(self, plan, host=None, restored=False):
        """plan: [(now, ready?)]; ready steps pass every gate, the others are
        blocked by a frame off the mine. Returns the queue_run calls."""
        calls = []
        host = host or th._Host()
        with mock.patch("features.workflows.queue_run",
                        side_effect=lambda *a, **k: calls.append((a, k)) or True), \
                mock.patch.object(th, "_restore", return_value=restored) as restore:
            for now, ready in plan:
                with _InvEnv(view=None if ready else {"on_mine": False}):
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
            with _Env(view={"on_mine": False}):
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

    def test_a_rainbow_does_not_defer_the_restore(self):
        """Owner 2026-12-12: a rainbow changes nothing; the stop restores as usual."""
        taps, host = self.stop(blocked_view={"slot": "plenty"}, rainbow=3.0)
        self.assertEqual(len(taps), 4)
        self.assertFalse(self.floors._drones_paused or self.floors._chain_held)
        self.assertEqual(host.restores, 1)

    def test_a_busy_lock_leaves_it_to_the_lock_holder(self):
        """The lock holder's acquire hook (floors.restore_for_hold) puts drones
        and Chain back. Owner 2026-12-13: giving way is not the end of the
        hold, so no floor check is queued (it only interrupted it again)."""
        taps, host = self.stop(lock_busy=True)                  # the lock holder stops the hold
        self.assertEqual(taps, [])
        self.assertTrue(self.floors._chain_held and self.floors._drones_paused)
        self.assertEqual(self.queued, 0)
        self.assertTrue(host.yielded)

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
        self.assertEqual(th.status(), "transmute+pulse:plenty@mark:pressing")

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
        self.assertEqual(th.status(), "transmute+pulse:plenty@mark:pressing")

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
        self.assertEqual(th.status(), "transmute+pulse:plenty@interval(uncalibrated):pressing")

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
        self.assertEqual(th.status(), "transmute+pulse:plenty@1200:pressing")


class PhaseSim:
    """A discrete-event run of the real phase worker: the sync (th.step, one
    capture after another) and the press scheduler (th._sched_tick) as two
    processes on one simulated clock. A capture's frame is published only at
    its arrival (the scheduler never sees a frame before it could exist); a
    tap call blocks the scheduler for `tap_block`. The game: auto landings
    every `period` from T0, the image taken IMG_BEFORE_ARRIVAL before a
    frame arrives, a hand bomb landing so that the latency on the arrival
    clock is `true_latency`, the field refilled `refill` after a clear."""

    T0 = 1000.05
    IMG_BEFORE_ARRIVAL = 0.1

    def __init__(self, capture=lambda rnd: 0.226, tap_block=0.2, loop=lambda rnd: 0.0,
                 period=0.600, true_latency=0.235, refill=0.450, seed=0, field=True, sched_delay=0.0,
                 stream_period=None):
        self.sched_delay = sched_delay
        self.stream_period = stream_period          # frames from the star stream at this cadence
        import random
        self.rnd = random.Random(seed)
        self.capture, self.tap_block, self.loop = capture, tap_block, loop
        self.period, self.true_latency, self.refill, self.field = period, true_latency, refill, field
        self.clock = {"t": 1000.0}
        self.taps, self.sinces, self.landings, self.arrivals = [], [], [], []
        self.capture_until = float("inf")
        self.at = {}                                         # time -> callable(env) run once
        io = _IO()
        self.frame = None

        def screen():
            if self.stream_period is not None:
                raise AssertionError("own capture while the stream delivers")
            return self.frame

        def stream(after, timeout, max_age=None):
            if self.stream_period is None:
                return None
            img, before = self.frame                 # the frame arriving now (fresh by construction)
            from core.frames import Frame
            return Frame(img, None, True, before, self.clock["t"])

        def ptap(x, y, since, ms):
            io.sent.append(("ptap", x, y, ms))
            self.taps.append(self.clock["t"])
            self.sinces.append(since)
            self.landings.append(self.clock["t"] + self.true_latency - self.IMG_BEFORE_ARRIVAL)
            self.clock["t"] += self.tap_block
            return "tapped"
        io.io.update(screen=screen, ptap=ptap, clock=lambda: self.clock["t"], mono=lambda: self.clock["t"],
                     sleep=lambda _s: None, wait=lambda _s: True, stream=stream)
        self.io = io

    def _image(self, t):
        from tests.test_hold_phase import field_frame, synth_bar, true_fill
        img = synth_bar(true_fill(t, self.T0, self.period))
        if self.field:
            cleared = any(L <= t < L + self.refill for L in self.landings[-3:])
            img = field_frame("field_cleared_v1_f300.png" if cleared else "field_fresh_v1_f321.png", img)
        return img

    def run(self, seconds, host=None, env=None):
        import heapq
        host = host or th._Host()
        end = self.clock["t"] + seconds
        q = [(self.clock["t"], 0, "capture", None), (self.clock["t"], 1, "sched", None)]
        n = 2
        for _ in range(200000):
            if not q:
                break
            t, _k, what, data = heapq.heappop(q)
            if t >= end:
                break
            for when in [w for w in self.at if w <= t]:
                self.at.pop(when)(env)
            self.clock["t"] = t
            if what == "capture":
                if t >= self.capture_until:
                    continue
                dur = self.capture(self.rnd)
                heapq.heappush(q, (t + dur, n, "sync", t))
            elif what == "sync":
                # the image is rendered when the frame arrives, from the game as it
                # was at the image moment (a press during the capture is known by then)
                self.frame = (self._image(t - self.IMG_BEFORE_ARRIVAL), data)
                self.arrivals.append(t)
                w = th.step(host, io=self.io.io, log=lambda m: None)
                nxt = self.clock["t"] + w + self.loop(self.rnd)
                if self.stream_period is not None:           # the stream: one frame per period from its start
                    nxt = max(nxt, data + self.stream_period)
                heapq.heappush(q, (nxt, n, "capture", None))
            else:
                w = th._sched_tick(host, self.io.io)
                late = self.sched_delay if w > 0.002 else 0.0      # a sleep wakes this late
                heapq.heappush(q, (self.clock["t"] + max(w, 1e-4) + late, n, "sched", None))
            n += 1
        return host

    def offsets(self):
        """Each hand landing after its auto landing (s)."""
        out = []
        for L in self.landings:
            k = round((L - self.T0) / self.period - 0.25)
            out.append(L - (self.T0 + k * self.period))
        return out


class PhaseTimingTest(unittest.TestCase):
    """TRANSMUTE_HOLD_HAND_TIMING phase, clock-driven (owner 2026-12-12,
    docs/INVERTED_HOLD.md 12): captures only sync the PhaseClock and arm the
    gates; a scheduler presses on the clock at auto landing + offset -
    latency, every tick the refill allows."""

    def env(self, **over):
        over = {"TRANSMUTE_HOLD_HAND_TIMING": "phase", "TRANSMUTE_HOLD_HAND_EVERY_MS": 1200,
                "TRANSMUTE_HOLD_PHASE_OFFSET_MS": 60, "TRANSMUTE_HOLD_PHASE_LATENCY_MS": 235,
                "GAME_SPEED": 1.25 / 0.6, **over}
        return _InvEnv(**over)

    def test_presses_go_out_every_tick_while_captures_are_slow_and_jittery(self):
        """Trial 3's capture times (0.20-0.32 s) and loop jitter: the presses
        keep the auto tick (they do not wait for a capture) and land in the
        0-133 ms window after the Transmuter."""
        sim = PhaseSim(capture=lambda rnd: rnd.uniform(0.20, 0.32), loop=lambda rnd: rnd.uniform(0.0, 0.1))
        with self.env() as env:
            sim.run(20.0, env=env)
        gaps = [round((b - a) / sim.period) for a, b in zip(sim.taps, sim.taps[1:])]
        self.assertGreaterEqual(gaps.count(1) / len(gaps), 0.95, gaps)
        offs = sim.offsets()[5:]
        self.assertTrue(all(0.0 <= o <= 0.133 for o in offs), offs)
        self.assertEqual(sim.io.io["sleep"].__name__, "<lambda>")

    def test_frame_loop_frames_drive_the_sync(self):
        """With the frame loop running (a frame every 0.43 s) the worker
        takes no capture of its own and still presses every tick."""
        sim = PhaseSim(capture=lambda rnd: rnd.uniform(0.20, 0.32), stream_period=0.43)
        with self.env() as env:
            host = sim.run(20.0, env=env)
        self.assertEqual(host.frame_source, "stream")
        settled = [t for t in sim.taps if t >= 1003.0]
        self.assertGreater(len(settled), 17.0 / sim.period * 0.95)
        offs = sim.offsets()[5:]
        self.assertTrue(all(0.0 <= o <= 0.133 for o in offs), offs)

    def test_no_stream_frame_falls_back_to_own_captures(self):
        """While the stream delivers, the wait lasts until its next frame is
        due; after a miss the worker captures itself and only probes the
        stream without waiting (review PR #12: a fixed wait lapsed the gates
        on every retry)."""
        from features import watch_loop
        host = th._Host()
        calls = []

        def stream(after, timeout, max_age):
            calls.append((timeout, max_age))
            return None
        io = {"stream": stream, "screen": lambda: None}
        host.stream_live, host.stream_ts = True, time.time()
        self.assertIsNone(th._stream_frame(host, io))
        timeout, max_age = calls[0]
        self.assertAlmostEqual(timeout, watch_loop.PERIOD_S + th.STREAM_SLACK_S, delta=0.05)
        self.assertEqual(max_age, th.GATE_VALID_S)
        self.assertFalse(host.stream_live)
        self.assertIsNone(th._stream_frame(host, io))           # probing: no wait at all
        self.assertEqual(calls[1][0], 0.0)
        from core.frames import Frame
        frame = Frame(np.zeros((4, 4, 3), np.uint8), None, True, 10.0, 10.2)
        self.assertEqual(th._stream_frame(host, {"stream": lambda a, t, m: frame})[1:], (10.0, 10.2))
        self.assertEqual((host.stream_ts, host.stream_live), (10.2, True))

    def test_a_stale_stream_frame_is_never_a_sync_frame(self):
        """Review PR #12: after a pause or a long workflow the frame loop's
        last frame can be minutes old; it must not run the gate chain, mark
        the worker ready or re-anchor the clock. core.frames.wait_after with
        max_age GATE_VALID_S drops it and the worker captures itself."""
        from core import frames
        from core.frames import Frame
        now = time.time()
        stale = Frame(np.zeros((1600, 900, 3), np.uint8), None, True, now - 100.2, now - 100.0)
        with mock.patch.object(frames, "_latest", stale):
            host = th._Host()
            io = {"stream": frames.wait_after, "screen": lambda: None}
            self.assertIsNone(th._stream_frame(host, io))
            host.stream_live, host.stream_ts = True, 0.0
            self.assertIsNone(th._stream_frame(host, io))

    def test_an_exception_in_the_step_still_disarms(self):
        host = th._Host()
        host.phase_gate_until = 1e12
        with self.env(), mock.patch.object(th, "_step", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                th.step(host, io=_IO().io, log=lambda m: None)
        self.assertEqual(host.phase_gate_until, 0.0)

    def test_a_stream_frame_off_the_mine_blocks_the_press(self):
        """Reviewer's check: a frame captured after the arming
        frame and off the mine (a menu, a popup) blocks the press, lock-free."""
        from core import frames
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with self.env() as env:
            host = sim.run(4.0, env=env)
            self.assertTrue(sim.taps)
            with mock.patch.object(frames, "_off_mine_ts", host.phase_gate_since + 0.01):
                n = len(sim.taps)
                for _ in range(20):                          # 0.2 s: the arming is still valid
                    sim.clock["t"] += 0.01
                    th._sched_tick(host, sim.io.io)
                self.assertEqual(len(sim.taps), n)
                self.assertIn("off the mine", host.sched_reason)

    def test_a_repeating_scheduler_error_is_logged_rarely(self):
        logs = []
        with mock.patch.object(th, "bot_log", lambda m, *a: logs.append(m)), \
                mock.patch.dict(th._sched_err, {"msg": None, "ts": 0.0, "repeats": 0}):
            for _ in range(100):
                th._log_sched_error(RuntimeError("boom"))
            self.assertEqual(len(logs), 1)
            th._log_sched_error(ValueError("other"))
            self.assertEqual(len(logs), 2)

    def test_presses_are_not_tied_to_capture_arrivals(self):
        """Owner: the screenshot says where the cycle is, the press goes out
        on the clock. With 0.45 s captures (slower than one per tick) every
        tick is still pressed."""
        sim = PhaseSim(capture=lambda rnd: 0.45)
        with self.env() as env:
            sim.run(15.0, env=env)
        settled = [t for t in sim.taps if t >= 1003.0]                 # after the first frames
        self.assertGreater(len(settled), 12.0 / sim.period * 0.9)

    def test_a_failed_gate_stops_pressing_within_one_capture(self):
        for change in ({"fire_mode": "fireall"}, {"selected": False}, {"slot": "plenty"},
                       {"floor_auto": True}, {"on_mine": False}):
            sim = PhaseSim(capture=lambda rnd: 0.25)
            sim.at[1008.0] = lambda env, c=change: env.view.update(c)
            with self.env() as env, mock.patch("features.bomb_select.selected_at", return_value=(False, "")):
                sim.run(12.0, env=env)
            first_bad = next(a for a in sim.arrivals if a >= 1008.0)
            self.assertTrue([t for t in sim.taps if t < 1008.0], change)
            self.assertEqual([t for t in sim.taps if t > first_bad], [], change)

    def test_expired_gate_validity_stops_pressing(self):
        """No capture arrives (the screenshot pipeline stalls): presses stop
        GATE_VALID_S after the last arming frame."""
        sim = PhaseSim(capture=lambda rnd: 0.25)
        sim.capture_until = 1006.0
        with self.env() as env:
            sim.run(12.0, env=env)
        last = max(a for a in sim.arrivals)
        self.assertTrue([t for t in sim.taps if t > last])               # it presses on after the last frame
        self.assertEqual([t for t in sim.taps if t > last + th.GATE_VALID_S], [])

    def test_the_stop_event_stops_the_scheduler_at_once(self):
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with self.env() as env:
            host = sim.run(5.0, env=env)
            th._stop_evt.set()
            try:
                n = len(sim.taps)
                self.assertEqual(th._sched_tick(host, sim.io.io), th.SCHED_IDLE_S)
                self.assertEqual(host.sched_reason, "worker stopping")
                self.assertEqual(len(sim.taps), n)
                t0 = time.time()
                self.assertFalse(th._phase_wait(2.0))
                self.assertLess(time.time() - t0, 0.1)
            finally:
                th._stop_evt.clear()

    def test_stop_pressing_disarms_and_wakes_the_scheduler(self):
        """The action-lock acquire hook: stop_pressing() disarms at once and
        ends the scheduler's sleep; nothing holds a lock meanwhile."""
        import threading as _t
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with self.env() as env:
            host = sim.run(5.0, env=env)
            self.assertGreater(host.phase_gate_until, 0.0)
            with mock.patch.object(th, "_phase_host", host):
                th._wait_wake.clear()
                timer = _t.Timer(0.02, th.stop_pressing)
                timer.start()
                t0 = time.time()
                self.assertFalse(th._phase_wait(2.0))
                self.assertLess(time.time() - t0, 0.5)
            self.assertEqual(host.phase_gate_until, 0.0)
            self.assertEqual(th._sched_tick(host, sim.io.io), th.SCHED_IDLE_S)

    def test_the_cheap_checks_before_each_press(self):
        """Right before a press, with no frame: the master switch, the owner's
        pause, the action lock, a waiting workflow, emulator / game, the hand,
        phase timing still set. Each blocks the press."""
        import contextlib

        @contextlib.contextmanager
        def lock_taken(env):
            env.lock.acquire()
            try:
                yield
            finally:
                env.lock.release()
        changes = {
            "master switch off": lambda env: mock.patch.object(s, "TRANSMUTE_HOLD", "off", create=True),
            "owner pause": lambda env: mock.patch.object(state, "automation_paused", True),
            "action lock": lock_taken,
            "emulator restarting": lambda env: mock.patch.object(state, "emulator_restarting", True, create=True),
            "hand expired": lambda env: mock.patch.object(th, "_hand", return_value=None),
            "hand changed": lambda env: mock.patch.object(th, "_hand",
                                                          return_value={"bomb": "veinmorph", "style": "press"}),
            "timing changed": lambda env: mock.patch.object(s, "TRANSMUTE_HOLD_HAND_TIMING", "mark", create=True),
        }
        for name, change in changes.items():
            sim = PhaseSim(capture=lambda rnd: 0.25)
            with self.env() as env:
                host = sim.run(4.0, env=env)
                self.assertTrue(sim.taps, name)
                with change(env):
                    n = len(sim.taps)
                    for _ in range(40):                          # a whole second of scheduler rounds
                        sim.clock["t"] += 0.025
                        th._sched_tick(host, sim.io.io)
                    self.assertEqual(len(sim.taps), n, name)

    def test_a_waiting_workflow_does_not_stop_the_presses(self):
        """Owner 2026-12-13: a press holds only the input gate, never the
        action lock, so a workflow waiting for the lock is no reason to stop;
        it takes the lock on its retry and the acquire hook stops the presses."""
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with self.env() as env:
            host = sim.run(4.0, env=env)
            with mock.patch.object(state, "workflows_waiting", {"craft_and_buy": 1.0}, create=True):
                n = len(sim.taps)
                for _ in range(40):
                    sim.clock["t"] += 0.025
                    th._sched_tick(host, sim.io.io)
                self.assertGreater(len(sim.taps), n)

    def test_rainbows_do_not_stop_pressing_and_are_logged(self):
        """Owner 2026-12-12: a rainbow is more ore that tick, not a stop."""
        import json as _json
        import os as _os
        import tempfile
        sim = PhaseSim(capture=lambda rnd: 0.25)
        sim.at[1004.0] = lambda env: env.view.update({"rainbow": True})
        with tempfile.TemporaryDirectory() as tmp:
            path = _os.path.join(tmp, "trace.jsonl")
            with self.env() as env, mock.patch("features.catcher.rainbow_lasting", return_value=4.0), \
                    mock.patch.dict(_os.environ, {"OBELISK_PHASE_TRACE": path}):
                sim.run(10.0, env=env)
            rows = [_json.loads(x) for x in open(path, encoding="utf-8")]
        self.assertGreater(len([t for t in sim.taps if t > 1005.0]), 5.0 / sim.period * 0.9)
        presses = [r for r in rows if r["event"] == "press"]
        self.assertTrue(any(r["rainbow"] for r in presses))
        self.assertFalse(any(r.get("reason") == "rainbow floor" for r in rows))

    def test_busy_input_skips_the_landing_instead_of_pressing_late(self):
        """Automator 2026-12-14 (pr30b): a phase press queued behind another
        sender landed 0.16-0.29 s late. With the gate busy at the planned
        instant the landing is skipped; every press that goes out still lands
        in the 0-133 ms window."""
        sim = PhaseSim(capture=lambda rnd: 0.25)
        busy = lambda: int((sim.clock["t"] - 1000.0) / 1.2) % 2 == 1
        sim.io.io["input_busy"] = busy
        sim.io.io["free_at"] = lambda: 0.0
        tap = sim.io.io["ptap"]

        def queued_tap(x, y, since, ms):                    # a press sent while busy queues 0.3 s
            if busy():
                sim.clock["t"] += 0.3
            return tap(x, y, since, ms)
        sim.io.io["ptap"] = queued_tap
        with self.env() as env:
            host = sim.run(20.0, env=env)
        offs = sim.offsets()[3:]
        self.assertTrue(offs and all(0.0 <= o <= 0.133 for o in offs), offs)   # the effect: none late
        self.assertGreater(host.phase_busy_skips, 5)                           # the trigger

    def test_the_pacing_gap_waits_when_on_time_and_skips_when_late(self):
        """Another sender lifts every 0.77 s; the gap (120 ms here; INPUT_MIN_GAP_MS defaults to 40)
        runs from that lift. A press due inside the gap waits for its end
        when that lands within PHASE_TAP_LATE_S, else skips: never late."""
        sim = PhaseSim(capture=lambda rnd: 0.25)
        sim.io.io["input_busy"] = lambda: False
        sim.io.io["free_at"] = lambda: 1000.0 + 0.77 * int((sim.clock["t"] - 1000.0) / 0.77) + 0.12
        with self.env() as env:
            host = sim.run(20.0, env=env)
        self.assertGreater(host.phase_busy_skips, 0)
        self.assertGreater(len(sim.landings), 20)
        offs = sim.offsets()[3:]
        self.assertTrue(all(0.0 <= o <= 0.133 for o in offs), offs)
        for tap in sim.taps:                                   # no tap inside a gap
            lift = 1000.0 + 0.77 * int((tap - 1000.0) / 0.77)
            self.assertFalse(lift <= tap < lift + 0.12 - 1e-6, (tap, lift))

    def test_the_gap_check_uses_the_lateness_corrected_call_time(self):
        """CodeRabbit queue (#47): with a positive lateness correction (a slow
        scheduler wake-up) the re-plan keeps a landing only while now <= due +
        PHASE_TAP_LATE_S. A gap ending 20 ms after the plan's tap time, with
        ~30 ms of correction, is 50 ms after `due`: it must be skipped and
        counted, not waited out and then silently re-planned away."""
        sim = PhaseSim(capture=lambda rnd: 0.25, sched_delay=0.03)
        host = th._Host()
        offset = th._phase_offset_ms() / 1000.0

        def free_at():
            clk = host.phase_clock
            if clk is None or host.phase_late < 0.02:
                return 0.0                                  # until the correction has built up
            p = clk.plan(sim.clock["t"] - th.PHASE_TAP_LATE_S + host.phase_late, offset,
                         host.phase_set_ready)
            return p[0] + 0.02 if p else 0.0
        sim.io.io["input_busy"] = lambda: False
        sim.io.io["free_at"] = free_at
        with self.env() as env:
            sim.run(20.0, host=host, env=env)
        self.assertGreater(host.phase_late, 0.02)
        self.assertGreater(host.phase_busy_skips, 10)              # skipped and counted

    def test_the_refill_gate_skips_a_tick_whose_set_is_not_back(self):
        """At a 150 ms offset the refill of a clear comes after the next auto
        landing: that tick is skipped, never pressed into an unrefilled field."""
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with self.env(TRANSMUTE_HOLD_PHASE_OFFSET_MS=150) as env:
            sim.run(12.0, env=env)
        lands = sim.landings
        self.assertTrue(len(lands) > 5)
        for a, b in zip(lands, lands[1:]):
            auto = b - (b - sim.T0) % sim.period
            self.assertGreaterEqual(auto, a + sim.refill)

    def test_the_tap_keeps_the_arming_frames_since(self):
        """The passive tap's `since` is the last arming frame's pre-capture
        time: an input after that frame (a setup tap) drops the press."""
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with self.env() as env:
            sim.run(5.0, env=env)
        starts = set(round(a - 0.25, 6) for a in sim.arrivals)
        self.assertTrue(all(round(x, 6) in starts for x in sim.sinces))

    def test_lateness_integral_and_its_bounds(self):
        host = th._Host()
        th._note_late(host, 0.02)
        self.assertAlmostEqual(host.phase_late, th.PHASE_LATE_GAIN * 0.02, places=9)
        for _ in range(200):
            th._note_late(host, 1.0)
        self.assertEqual(host.phase_late, th.PHASE_LATE_MAX_S)
        for _ in range(200):
            th._note_late(host, -1.0)
        self.assertEqual(host.phase_late, -th.PHASE_LATE_MAX_S)

    def test_lateness_closed_loop_cancels_a_constant_delay(self):
        host = th._Host()
        for _ in range(60):
            th._note_late(host, 0.05 - host.phase_late)
        self.assertAlmostEqual(host.phase_late, 0.05, places=4)

    def test_a_late_wake_up_is_corrected(self):
        """The scheduler wakes 30 ms after the time it asked for (a slow
        sleep): the integral calls earlier, the landings stay on target. (A
        delay inside the tap call is latency, not lateness.)"""
        sim = PhaseSim(capture=lambda rnd: 0.25, sched_delay=0.03)
        with self.env() as env:
            host = sim.run(20.0, env=env)
        self.assertAlmostEqual(host.phase_late, 0.03, delta=0.01)
        offs = sim.offsets()[-10:]
        self.assertTrue(all(0.0 <= o <= 0.133 for o in offs), offs)

    def test_an_unreadable_bar_presses_only_on_the_fallback(self):
        sim = PhaseSim(capture=lambda rnd: 0.25)
        sim._image = lambda t: np.zeros((1600, 900, 3), np.uint8)
        with self.env() as env:
            host = sim.run(5.0, env=env)
        gaps = [b - a for a, b in zip(sim.taps, sim.taps[1:])]
        self.assertTrue(sim.taps)
        self.assertTrue(all(g >= 1.2 for g in gaps), gaps)
        self.assertEqual(host.presses_phase, 0)
        self.assertEqual(host.presses_fallback, len(sim.taps))

    def test_the_period_is_the_setting(self):
        """Owner 2026-12-13: fixed tick length. A game at 0.45 s with the
        speed at 1.25 / 0.45 presses every tick on target; the frames' own period
        is only logged (fit_period) and never replaces the setting."""
        sim = PhaseSim(capture=lambda rnd: 0.25, field=False, period=0.45)
        with self.env(GAME_SPEED=1.25 / 0.45) as env:
            host = sim.run(20.0, env=env)
        self.assertAlmostEqual(host.phase_clock.period, 0.45, places=9)
        self.assertAlmostEqual(host.phase_clock.fit_period, 0.45, delta=0.01)
        offs = sim.offsets()[5:]
        self.assertGreater(len(offs), 10)
        self.assertTrue(all(0.0 <= o <= 0.227 * 0.45 for o in offs), offs)

    def test_a_wrong_period_setting_is_not_corrected(self):
        """The game at 0.60 s, the speed set for 582 ms: the plan keeps 582 (no live
        fitting); the frames' 600 shows up in the log only."""
        sim = PhaseSim(capture=lambda rnd: 0.12, field=False)
        with self.env(GAME_SPEED=1.25 / 0.582) as env:
            host = sim.run(15.0, env=env)
        self.assertAlmostEqual(host.phase_clock.period, 0.582, places=9)
        self.assertAlmostEqual(host.phase_clock.fit_period, 0.600, delta=0.006)

    def test_a_period_setting_change_applies_at_once(self):
        host = th._Host()
        with self.env():
            clk = th._phase_clock(host)
            self.assertAlmostEqual(clk.period, 0.600, places=9)
        with self.env(GAME_SPEED=1.25 / 0.45):
            self.assertIs(th._phase_clock(host), clk)
            self.assertAlmostEqual(clk.period, 0.450, places=9)

    def test_the_period_is_1250_ms_over_the_game_speed(self):
        """Owner 2026-12-16: GAME_SPEED replaced the period setting; both
        clocks (transmute+pulse and the pulse) read it live."""
        host = th._Host()
        for speed, ms in ((2.12, 589.6), (2.06, 606.8), (2.03, 615.8), (2.08, 601.0)):
            with self.env(GAME_SPEED=speed):
                self.assertAlmostEqual(th.auto_fire_period_s() * 1000, ms, delta=0.1)
                self.assertAlmostEqual(th._phase_clock(host).period * 1000, ms, delta=0.1)
                self.assertAlmostEqual(th._pulse_clock(host).period * 1000, ms, delta=0.1)

    def test_continuous_captures_see_clears_and_leave_the_latency(self):
        """With captures back to back, fresh -> cleared frames bracket the
        landings; owner 2026-12-13: the brackets are logged, the latency
        stays the setting even when it is wrong."""
        sim = PhaseSim(capture=lambda rnd: 0.12, true_latency=0.235)
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=300) as env:
            host = sim.run(20.0, env=env)
        self.assertGreater(host.phase_seen, 5)
        self.assertEqual(host.phase_clock.latency, 0.300)

    def test_a_seen_clear_is_logged_not_applied(self):
        import json as _json
        import os as _os
        import tempfile
        from tests.test_hold_phase import field_frame
        fresh = field_frame("field_fresh_v1_f321.png")
        cleared = field_frame("field_cleared_v1_f300.png")
        with tempfile.TemporaryDirectory() as tmp, self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=450):
            path = _os.path.join(tmp, "trace.jsonl")
            host = th._Host()
            clk = th._phase_clock(host)
            host.phase_pending, host.phase_obs = (10.0, 10.0, False), {"press": 7}
            host.presses = 7
            th._shadow_press(host, clk, 10.0, [])    # the trace's own observation of this press
            ex = {"marks": "marked", "bars": None}
            with mock.patch.dict(_os.environ, {"OBELISK_PHASE_TRACE": path}), \
                    mock.patch("features.transmute_marks.mark_state", return_value="marked"):
                th._phase_resync(host, clk, fresh, 10.15, 2)
                th._shadow_frame(host, clk, 10.15, None, "fresh", ex, None, 2)
                th._phase_resync(host, clk, cleared, 10.30, 2)
                th._shadow_frame(host, clk, 10.30, None, "cleared", ex, None, 2)
            with open(path, encoding="utf-8") as fh:
                rows = [_json.loads(x) for x in fh]
        self.assertEqual(host.phase_seen, 1)
        self.assertEqual(clk.latency, 0.45)
        self.assertIsNone(host.phase_pending)
        # the refill gate still predicts the clear from the latency, held in the bracket
        self.assertAlmostEqual(host.phase_set_ready, clk.refill_at(10.30) + th.PHASE_REFILL_MARGIN_S, places=9)
        (land,) = [r for r in rows if r["event"] == "landing"]
        self.assertEqual((land["outcome"], land["press"], land["marks"]), ("clear", 7, "marked"))
        self.assertAlmostEqual(land["lo_rel"], 0.15, places=6)
        self.assertAlmostEqual(land["hi_rel"], 0.30, places=6)
        self.assertEqual((land["latency"], land["inside"]), (0.45, False))
        self.assertEqual([f[1] for f in land["fields"]], ["fresh", "cleared"])
        for key in ("bars_lo", "bars_hi", "bars_gained", "tap_start", "lo", "hi"):
            self.assertIn(key, land)

    def test_no_trace_reads_no_marks_or_panel(self):
        """Without OBELISK_PHASE_TRACE the observation reads nothing extra."""
        import os as _os
        from tests.test_hold_phase import field_frame
        fresh = field_frame("field_fresh_v1_f321.png")
        cleared = field_frame("field_cleared_v1_f300.png")
        with self.env(), mock.patch.dict(_os.environ, {}, clear=False):
            _os.environ.pop("OBELISK_PHASE_TRACE", None)
            host = th._Host()
            clk = th._phase_clock(host)
            host.phase_pending = (10.0, 10.0, False)
            with mock.patch("features.transmute_marks.mark_state", side_effect=AssertionError("marks")), \
                    mock.patch("features.resource_panel.read_panel", side_effect=AssertionError("panel")):
                th._phase_resync(host, clk, fresh, 10.15, 2)
                th._phase_resync(host, clk, cleared, 10.30, 2)
        self.assertEqual(host.phase_seen, 1)

    def test_bars_gained_pairs_icons(self):
        self.assertEqual(th._bars_gained([["bar_a", 5, True, 100.0], ["bar_b", None, False, 7.0]],
                                         [["bar_a", 9, True, 104.0], ["bar_c", 1, False, 1.0]]), 4.0)
        self.assertIsNone(th._bars_gained([["bar_a", 5, True, None]], [["bar_a", 9, True, 104.0]]))
        self.assertIsNone(th._bars_gained(None, [["bar_a", 9, True, 104.0]]))

    def test_no_clear_by_the_bound_drops_the_observation(self):
        from tests.test_hold_phase import field_frame
        fresh = field_frame("field_fresh_v1_f321.png")
        with self.env():
            host = th._Host()
            clk = th._phase_clock(host)
            host.phase_pending = (10.0, 10.0, True)
            th._phase_resync(host, clk, fresh, 10.0 + th.PHASE_OBS_LO_MAX_S + 0.05, 2)
        self.assertIsNone(host.phase_pending)

    def test_no_resync_outside_the_calibrated_zone(self):
        sim = PhaseSim(capture=lambda rnd: 0.12)
        with self.env(TRANSMUTE_HOLD_BANDS="1:inverted", floor=66) as env:
            self.assertEqual(th.effective_timing(66), "phase")
            host = sim.run(10.0, env=env)
        self.assertTrue(host.presses_phase)
        self.assertEqual((host.phase_seen, host.phase_clock.latency), (0, 0.235))

    def test_the_latency_is_always_the_setting(self):
        """No live correction (owner 2026-12-13): every call puts the
        setting back, and a change applies at once."""
        host = th._Host()
        with self.env():
            clk = th._phase_clock(host)
            clk.latency = 0.42
            self.assertIs(th._phase_clock(host), clk)
            self.assertEqual(clk.latency, 0.235)
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=500):
            self.assertEqual(th._phase_clock(host).latency, 0.5)

    def test_the_press_length_follows_the_setting(self):
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with self.env(TRANSMUTE_HOLD_HAND_PRESS_MS=600) as env:
            sim.run(3.0, env=env)
        presses = _fire_inputs(sim.io.sent)
        self.assertTrue(presses)
        self.assertTrue(all(p == ("ptap", *th.FIRE, 600) for p in presses), presses)

    def test_status_tag_and_trace_fields(self):
        import json as _json
        import os as _os
        import tempfile
        sim = PhaseSim(capture=lambda rnd: 0.25)
        with tempfile.TemporaryDirectory() as tmp:
            path = _os.path.join(tmp, "trace.jsonl")
            with self.env() as env:
                with mock.patch("builtins.open", side_effect=AssertionError("no file without the flag")):
                    _os.environ.pop("OBELISK_PHASE_TRACE", None)
                    sim.run(1.0, env=env)
                with mock.patch.dict(_os.environ, {"OBELISK_PHASE_TRACE": path}):
                    sim.run(3.0, env=env)
                self.assertEqual(th.status(), "transmute+pulse:plenty@phase+60:pressing")
            rows = [_json.loads(x) for x in open(path, encoding="utf-8")]
        events = {r["event"] for r in rows}
        self.assertTrue({"sync", "press"} <= events, events)
        sync = next(r for r in rows if r["event"] == "sync")
        for key in ("arrival", "capture", "fill", "rainbow", "period", "latency", "anchor", "anchor_n",
                    "anchor_sd", "anchor_full", "period_fit", "fit_rms", "period_off", "field", "marks", "bars"):
            self.assertIn(key, sync)
        self.assertEqual(sync["period"], 0.6)
        syncs = [r for r in rows if r["event"] == "sync"]
        self.assertTrue(any(r["anchor_n"] > 1 for r in syncs))
        self.assertTrue(any(r["period_fit"] is not None and not r["period_off"] for r in syncs))
        presses = [r for r in rows if r["event"] == "press"]
        for key in ("kind", "tap_at", "late", "late_ctl", "rainbow", "landing", "tap_start", "tap_return",
                    "tap_dur", "field"):
            self.assertIn(key, presses[0])
        # the tap call's return: PhaseSim's tap call blocks tap_block (0.2 s)
        for r in presses:
            self.assertAlmostEqual(r["tap_return"] - r["tap_start"], sim.tap_block, places=6)
            self.assertAlmostEqual(r["tap_dur"], sim.tap_block, places=6)

    def test_landing_events_from_continuous_captures(self):
        """Fast own captures bracket the landings: each ends in a landing
        event tied to its press, with the true latency inside the bracket."""
        import json as _json
        import os as _os
        import tempfile
        sim = PhaseSim(capture=lambda rnd: 0.12)
        with tempfile.TemporaryDirectory() as tmp:
            path = _os.path.join(tmp, "trace.jsonl")
            with self.env() as env, mock.patch.dict(_os.environ, {"OBELISK_PHASE_TRACE": path}):
                sim.run(10.0, env=env)
            rows = [_json.loads(x) for x in open(path, encoding="utf-8")]
        lands = [r for r in rows if r["event"] == "landing" and r["outcome"] == "clear"]
        self.assertGreater(len(lands), 3)
        pressed = {r["presses"] for r in rows if r["event"] == "press"}
        for r in lands:
            self.assertIn(r["press"], pressed)
            self.assertLessEqual(r["lo_rel"], r["hi_rel"])
            self.assertIn(r["marks"], ("marked", "unmarked"))
        # the sim's landing is true_latency - IMG_BEFORE_ARRIVAL after the tap on the image clock,
        # i.e. true_latency on the arrival clock: inside the bracket
        self.assertTrue(all(r["inside"] for r in lands), [(r["lo_rel"], r["hi_rel"]) for r in lands])

    def _sim_trace(self, capture, field=True, trace=True, seed=3):
        import json as _json
        import os as _os
        import tempfile
        sim = PhaseSim(capture=lambda rnd: capture, seed=seed, field=field)
        with tempfile.TemporaryDirectory() as tmp:
            path = _os.path.join(tmp, "trace.jsonl")
            with self.env() as env, mock.patch.dict(_os.environ, {"OBELISK_PHASE_TRACE": path}):
                if not trace:
                    _os.environ.pop("OBELISK_PHASE_TRACE")
                sim.run(12.0, env=env)
            rows = []
            if _os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    rows = [_json.loads(x) for x in fh]
        return sim, rows

    def test_slow_frames_infer_the_landings(self):
        """Logging fix 2026-12-13 (live part b: 0.4 s between frames, one
        press per tick; 421 of 511 presses had no landing event and none was
        "clear"): every press gets one landing event; the clears the frames
        cannot bracket are "clear-inferred" (inferred True) with the true
        latency inside the bracket and the before frame's marks."""
        sim, rows = self._sim_trace(0.40)
        presses = [r for r in rows if r["event"] == "press"]
        lands = [r for r in rows if r["event"] == "landing"]
        inferred = [r for r in lands if r["outcome"] == "clear-inferred"]
        self.assertGreaterEqual(len(lands), len(presses) - th.SHADOW_MAX)
        self.assertEqual(len({r["press"] for r in lands}), len(lands))       # one event per press
        self.assertGreater(len(inferred), 3)
        self.assertNotIn("no-clear", {r["outcome"] for r in lands})          # every press lands in the sim
        for r in inferred:
            self.assertTrue(r["inferred"])
            self.assertTrue(r["inside"], (r["lo_rel"], r["hi_rel"]))
            self.assertIsNotNone(r["marks"])
            self.assertIn(r["lo_source"], ("frame", "model"))

    def test_the_trace_observer_never_changes_the_presses(self):
        for capture in (0.12, 0.40):
            off, _ = self._sim_trace(capture, trace=False)
            on, _ = self._sim_trace(capture, trace=True)
            self.assertEqual(on.taps, off.taps, capture)

    def test_fast_frames_keep_the_observed_clear(self):
        _sim, rows = self._sim_trace(0.12)
        lands = [r for r in rows if r["event"] == "landing"]
        self.assertTrue(lands)
        self.assertEqual({r["outcome"] for r in lands}, {"clear"})
        self.assertFalse(any(r["inferred"] for r in lands))

    def test_a_field_that_never_shows_the_set_infers_nothing(self):
        _sim, rows = self._sim_trace(0.40, field=False)
        self.assertNotIn("clear-inferred", {r["outcome"] for r in rows if r["event"] == "landing"})

    def _shadow(self, frames, ready, pre=None, latency=0.235):
        """One press at 10.0; frames [(arrival, capture start, look)]; returns the landing rows."""
        host, out = th._Host(), []
        with self.env(TRANSMUTE_HOLD_PHASE_LATENCY_MS=int(latency * 1000)):
            clk = th._phase_clock(host)
            host.phase_set_ready, host.phase_last = ready, pre
            th._shadow_press(host, clk, 10.0, [])
            for ts, started, look in frames:
                th._shadow_frame(host, clk, ts, started, look, {"marks": "marked", "bars": None}, out, 2)
        return out

    def test_the_previous_clear_is_never_inferred(self):
        """A cleared frame whose capture began before the set was back from
        the previous clear (ready 10.35) can show that clear: skipped."""
        out = self._shadow([(10.39, 10.30, "cleared"), (10.84, 10.74, "fresh")], ready=10.35,
                           pre=(9.98, "fresh", {"marks": "marked", "bars": None}))
        self.assertEqual([r["outcome"] for r in out], ["unseen"])

    def test_an_inferred_clear_brackets_from_the_return(self):
        out = self._shadow([(10.39, 10.30, "cleared")], ready=9.95,
                           pre=(9.98, "fresh", {"marks": "marked", "bars": None}))
        (r,) = out
        self.assertEqual((r["outcome"], r["inferred"], r["marks"], r["lo_source"]),
                         ("clear-inferred", True, "marked", "model"))
        self.assertAlmostEqual(r["lo_rel"], 0.0, places=6)
        self.assertAlmostEqual(r["hi_rel"], 0.39, places=6)
        self.assertTrue(r["inside"])

    def test_no_trace_write_while_the_phase_lock_is_held(self):
        """Review PR #21 (P3): the trace file is never written under
        _phase_lock (the press path holds it); landing rows from the
        shadow observer, overflow closes included, go out after it."""
        real = th._trace
        writes = []

        def guarded(host, event, **fields):
            self.assertFalse(th._phase_lock.locked(), f"trace write under the phase lock: {event}")
            writes.append(event)
            return real(host, event, **fields)
        with mock.patch.object(th, "SHADOW_MAX", 1), mock.patch.object(th, "_trace", guarded):
            _sim, rows = self._sim_trace(0.40)
        self.assertIn("landing", writes)
        self.assertIn("missed", {r["outcome"] for r in rows if r["event"] == "landing"})   # overflow closes ran

    def test_the_inferred_bracket_starts_at_the_before_frames_capture(self):
        """Review PR #21 (P3): the before frame was imaged between its
        capture start and arrival, so the bracket's low end is its capture
        start (both are recorded)."""
        out = self._shadow([(10.20, 10.10, None), (10.62, 10.52, "cleared")], ready=9.95)
        (r,) = out
        self.assertEqual((r["outcome"], r["lo_source"]), ("clear-inferred", "frame"))
        self.assertAlmostEqual(r["lo_rel"], 0.10, places=6)
        self.assertAlmostEqual(r["pre_start"], 10.10, places=6)
        self.assertAlmostEqual(r["pre_arrival"], 10.20, places=6)

    def test_no_clear_needs_proof(self):
        """A fresh frame imaged after the predicted landing (+ margin) and
        before a clear there could have refilled proves "no-clear"."""
        out = self._shadow([(10.40, 10.36, "fresh")], ready=9.95)
        self.assertEqual([r["outcome"] for r in out], ["no-clear"])

    def test_summary_counts_phase_presses(self):
        host, logs = th._Host(), []
        with self.env():
            th._phase_clock(host)
            host.presses, host.presses_phase, host.phase_seen = 4, 4, 3
            th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 1, logs.append)
        self.assertIn("4 hand press(es) (4 on phase, 3 clear(s) seen; latency 235 ms, period 600 ms)",
                      logs[-1])
        host.phase_clock.fit_period = 0.6034
        host.presses, host.presses_phase = 2, 2
        with self.env():
            th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 1, logs.append)
        self.assertIn("period 600 ms, frames imply 603 ms)", logs[-1])


    def test_summary_reports_skips_when_no_phase_press_went_out(self):
        # CodeRabbit (#47): every landing skipped for busy input still logs.
        host, logs = th._Host(), []
        with self.env():
            th._phase_clock(host)
            host.phase_busy_skips = 7
            th._summary(host, host.summary_ts + th.SUMMARY_EVERY_S + 1, logs.append)
        self.assertIn("(0 on phase, 0 clear(s) seen, 7 skipped for busy input; latency", logs[-1])
        self.assertEqual(host.phase_busy_skips, 0)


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


class ReleaseRepauseTest(unittest.TestCase):
    """Coordinator / owner 2026-12-13 (trial a2 lost about half its pressing
    time; owner: "It is a distinct transitionary mechanism"): on an inverted
    floor, releasing the action lock while the leave-mine resume left the
    drones on wakes the hold worker, whose resume transition pauses them."""

    def setUp(self):
        from features import floors, detect_floor
        self.floors = floors
        for name in ("_drones_paused", "_repause_pending"):
            self.addCleanup(setattr, floors, name, getattr(floors, name))
        th._resume_wake.clear()
        self.addCleanup(th._resume_wake.clear)
        p = mock.patch.object(detect_floor, "known_floor", return_value=2)
        p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(state, "automation_paused", False, create=True)
        p.start(); self.addCleanup(p.stop)

    def release_with(self, mode):
        lock = state.ActionLock()
        lock.set_release_hook(self.floors._release_hook)
        with mock.patch.object(self.floors, "transmute_hold_mode", return_value=mode):
            lock.acquire()
            lock.release()

    def test_inverted_floor_wakes_the_worker_once(self):
        self.floors._drones_paused, self.floors._repause_pending = False, True
        self.release_with("inverted")
        self.assertTrue(th._resume_wake.is_set())
        self.assertFalse(self.floors._repause_pending)

    def test_other_floors_nothing_pending_or_owner_pause_do_nothing(self):
        self.floors._drones_paused, self.floors._repause_pending = False, True
        for mode in ("off", "long"):
            self.release_with(mode)
        with mock.patch.object(state, "automation_paused", True, create=True):
            self.release_with("inverted")
        self.assertFalse(th._resume_wake.is_set())
        self.assertTrue(self.floors._repause_pending)
        self.floors._repause_pending = False
        self.release_with("inverted")
        self.assertFalse(th._resume_wake.is_set())

    def _io(self, taps):
        return {"screen": lambda: ("frame", 0.0), "tap": lambda x, y, name: taps.append((x, y)),
                "sleep": lambda s: None}

    def test_the_resume_transition_pauses_the_drones_itself(self):
        from features import drone_pause
        host, taps, logs = th._Host(), [], []
        self.floors._drones_paused = False

        def fix(name, screen, tap, sleep, img, log, want=None):
            tap(681, 1073)
            return True
        with mock.patch.object(state, "ingame_action_lock", state.ActionLock()), \
                mock.patch.object(drone_pause, "right_state", return_value="running"), \
                mock.patch.object(drone_pause, "fix_toggle", side_effect=fix), \
                mock.patch.object(self.floors, "_note_drones",
                                  side_effect=lambda img: setattr(self.floors, "_drones_paused", True)):
            self.assertTrue(th._repause(host, self._io(taps), "frame", logs.append, now=100.0))
            self.assertFalse(state.ingame_action_lock.locked())
        self.assertEqual(taps, [(681, 1073)])
        self.assertEqual(host.repauses, 1)
        self.assertIn("resume transition", logs[-1])

    def test_busy_lock_or_retry_window_does_not_tap(self):
        from features import drone_pause
        host, taps = th._Host(), []
        busy = state.ActionLock()
        busy.acquire()
        with mock.patch.object(state, "ingame_action_lock", busy), \
                mock.patch.object(drone_pause, "right_state", return_value="running"), \
                mock.patch.object(drone_pause, "fix_toggle") as fix:
            self.assertFalse(th._repause(host, self._io(taps), "frame", lambda m: None, now=100.0))
            busy.release()
            self.assertFalse(th._repause(host, self._io(taps), "frame", lambda m: None, now=101.0))
            fix.assert_not_called()


class ActionLockHookTest(unittest.TestCase):
    """Coordinator 2026-12-12 (PR #11, owner: "unpause prior to another
    workflow getting the lock"): config.app_state.ActionLock runs an
    acquire-side hook; floors._acquire_hook stops the hold and puts back
    drones and the held Chain before the acquiring thread's own body."""

    def setUp(self):
        from features import floors
        self.floors = floors
        for name in ("_drones_paused", "_chain_held", "_restore_due"):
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
                self.assertEqual(events, [])                 # owner 2026-12-13: not at the take
                self.floors._before_input()                  # core.tapper, before the first input
                events.append("first tap")
                self.floors._before_input()                  # once only
        self.assertEqual(events, [("restore", True), "first tap"])
        self.assertFalse(th.pressing_recently())             # the worker was stopped

    def test_a_held_chain_alone_restores_only_the_chain(self):
        self.floors._drones_paused, self.floors._chain_held = True, True   # drones: the normal rule's
        th._ready_ts = 0.0
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore, \
                mock.patch.object(state, "automation_paused", False), \
                mock.patch("features.catcher.rainbow_lasting", return_value=0.0):
            with self.lock():
                self.floors._before_input()
        self.assertEqual(restore.call_args.kwargs.get("drones"), False)

    def test_a_holder_without_input_changes_nothing_and_wakes_the_worker(self):
        """Owner 2026-12-13: a check that takes the lock and ends without an
        input is unobtrusive: no restore, the due restore is dropped at the
        release, and the worker is woken to press again at once."""
        self.floors._drones_paused, self.floors._chain_held = True, False
        th._mark_ready()
        th._resume_wake.clear()
        self.addCleanup(th._resume_wake.clear)
        lock = self.lock()
        lock.set_release_hook(self.floors._release_hook)
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore, \
                mock.patch.object(state, "automation_paused", False):
            with state.acquiring_for("notices"), lock:
                pass
            self.floors._before_input()                     # a later input: nothing due
        restore.assert_not_called()
        self.assertIsNone(self.floors._restore_due)
        self.assertTrue(th._resume_wake.is_set())
        self.assertTrue(self.floors._drones_paused)

    def test_the_auto_fire_check_does_not_stop_the_hold(self):
        th._mark_ready()
        self.floors._chain_held = True
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore:
            lock = self.lock()
            with state.acquiring_for("floor_manager"), lock:
                pass
        restore.assert_not_called()
        self.assertTrue(th.pressing_recently())

    def test_owner_pause_stops_without_taps(self):
        th._mark_ready()
        self.floors._chain_held = True
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore, \
                mock.patch.object(state, "automation_paused", True):
            with self.lock():
                pass
        restore.assert_not_called()
        self.assertFalse(th.pressing_recently())
        self.assertTrue(self.floors._chain_held)          # flagged for manage_autofire

    def test_a_rainbow_does_not_defer_the_restore_at_lock_acquisition(self):
        """Owner 2026-12-12: rainbows change nothing."""
        th._mark_ready()
        self.floors._chain_held = True
        with mock.patch.object(self.floors, "resume_drones_for_leaving") as restore, \
                mock.patch.object(state, "automation_paused", False), \
                mock.patch("features.catcher.rainbow_lasting", return_value=3.0):
            with self.lock():
                self.floors._before_input()
        restore.assert_called_once()
        self.assertFalse(th.pressing_recently())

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
            with mock.patch.object(state, "workflow_lock_holder", "floor_manager", create=True), \
                    mock.patch.object(th, "_restore") as restore:
                th.step(host, io=_IO().io, log=lambda m: None, now=1001)
            env.lock.release()
        restore.assert_not_called()
        self.assertTrue(th.pressing_recently())


    def test_a_lock_free_auto_fire_check_does_not_count_as_holding_the_lock(self):
        """Review P2 (PR #39): floor_manager runs its checks without the lock
        (workflows_running is set, the holder is not); another feature's lock
        must not make the worker ready."""
        lock = threading.Lock()
        lock.acquire()
        try:
            with mock.patch.object(state, "ingame_action_lock", lock), \
                    mock.patch.object(state, "workflows_running", "floor_manager", create=True), \
                    mock.patch.object(state, "workflow_lock_holder", "lootbug", create=True):
                self.assertFalse(th._held_by_hold_decider())
            with mock.patch.object(state, "ingame_action_lock", lock), \
                    mock.patch.object(state, "workflow_lock_holder", "floor_manager", create=True):
                self.assertTrue(th._held_by_hold_decider())
        finally:
            lock.release()


class FloorMoveRestoreTest(unittest.TestCase):
    """Coordinator 2026-12-12 (PR #11): floor_manager is exempt from the
    acquire hook, so its floor moves restore first: every bot floor move
    opens Floor Select through floors._open_panel (PANEL_BUTTON (840,660) is
    not a leave-the-mine tap box). A game-side floor Auto step cannot happen:
    a press needs floor Auto off on its frame."""

    def setUp(self):
        from features import floors
        self.floors = floors
        for name in ("_drones_paused", "_chain_held", "_restore_due"):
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
