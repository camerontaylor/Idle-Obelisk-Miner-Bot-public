from features import floor_view
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from tests.frame_helpers import isolate_temp
from core import tapper
from features import ore_map
from features import transmute_hold as th

DATA = Path(__file__).parent / "data" / "transmute_hold"
READY = {"on_mine": True, "rainbow": False, "panel": True,
         "selected": True, "slow": True, "counts": {"transmuter": 900, "plenty": 800},
         # the decision put Plenty on auto-fire and named the pulsed Transmuter
         "auto": True, "slot": "plenty"}
HAND = {"bomb": "transmuter", "style": "hold"}
SLOT = "plenty"        # floors.S.last_decision[0].bomb: the bomb the decision put in the slot
FLOOR = 70             # the known floor of _Env


def pulse_row(clicks=0, clicks_from=None, pulse_from=None, auto=SLOT):
    """A combo row with the Transmuter pulse on every floor. `pulse_from`: the
    pulse only from that floor on (a step). `clicks_from`: the clicks only
    from that floor on (a step over a base of 0)."""
    steps = []
    if pulse_from is not None:
        steps.append({"from": pulse_from, "pulse": "transmuter"})
    if clicks and clicks_from is not None:
        steps.append({"from": clicks_from, "extra": {"clicks": clicks}})
    return {"auto": auto, "pulse": "off" if pulse_from is not None else "transmuter",
            "extra": {"clicks": 0 if clicks_from is not None else clicks},
            "drones": "leave", "steps": steps}


NO_PULSE_ROW = {"auto": SLOT, "pulse": "off", "extra": {"clicks": 0}, "drones": "leave", "steps": []}
_ROW = object()        # _Env: the default row


def decision(row, hand=HAND, slot=SLOT, combo=None):
    """What the worker reads of a decision: the slot bomb, the background
    input and the combo answer with its row (`combo` replaces the answer)."""
    return types.SimpleNamespace(bomb=slot, hand=dict(hand) if hand else None,
                                 combo={"row_value": row} if combo is None else combo)


class _Env:
    """Settings and state for a known floor, with a fresh decision whose combo
    row pulses the Transmuter. `decision=None`: no fresh decision.
    `patch_decision=False`: the worker reads floors.S.last_decision itself."""

    def __init__(self, view=None, hand=HAND, slot=SLOT, row=_ROW, combo=None, patch_decision=True, **over):
        self.view = dict(READY, **(view or {}))
        self.patch_decision = patch_decision
        if "decision" in over:
            self.decision = over.pop("decision")
        else:
            self.decision = decision(pulse_row() if row is _ROW else row, hand, slot, combo)
        self.over = {"TRANSMUTE_HOLD_PULSE_TIMING": "interval", **over}

    def __enter__(self):
        self.lock = threading.Lock()
        self.patches = [mock.patch.object(s, k, v, create=True) for k, v in self.over.items()]
        self.patches += [mock.patch.object(state, "automation_paused", False),
                         mock.patch.object(state, "emulator_restarting", False, create=True),
                         mock.patch.object(state, "game_running", True, create=True),
                         mock.patch.object(state, "workflows_waiting", {}),
                         mock.patch.object(state, "ingame_action_lock", self.lock),
                         *( [mock.patch.object(th, "_decision", lambda now=None: self.decision)]
                            if self.patch_decision else [] ),
                         mock.patch.object(th, "_bad_row_msg", None),
                         mock.patch("features.detect_floor.known_floor", return_value=FLOOR),
                         mock.patch("features.catcher.rainbow_lasting", return_value=0.0),
                         mock.patch.object(th, "read", lambda img: dict(self.view))]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class _IO:
    def __init__(self, ptap="tapped"):
        self.sent = []
        self.ptap_result = ptap
        self.io = {"screen": lambda: (np.zeros((4, 4, 3), np.uint8), 1.0),
                   "tap": lambda x, y, name=None: self.sent.append(("tap", x, y)),
                   "ptap": self._ptap, "sleep": lambda _s: None}

    def _ptap(self, x, y, since, ms):
        self.sent.append(("ptap", x, y, ms))
        return self.ptap_result


def _run(io=None, host=None, now=None):
    io = io or _IO()
    host = host or th._Host()
    logs = []
    wait = th.step(host, io=io.io, log=logs.append, now=now)
    return wait, io.sent, logs, host


class GateTest(unittest.TestCase):
    def test_a_row_without_a_pulse_sends_nothing(self):
        with _Env(row=NO_PULSE_ROW):
            wait, sent, logs, host = _run()
            self.assertEqual(th.blocked(), "off")
        self.assertEqual(sent, [])
        self.assertEqual(logs, [])
        self.assertEqual(wait, th.IDLE_S)
        self.assertEqual(th.status(), "off")

    def test_no_fresh_decision_sends_nothing(self):
        """Without a decision the worker idles: it never fires the Transmuter
        on its own."""
        with _Env(decision=None):
            wait, sent, logs, host = _run()
            self.assertEqual(th.blocked(), "no fresh decision")
        self.assertEqual(sent, [])
        self.assertEqual(wait, th.IDLE_S)
        self.assertEqual(host.step_why, "no fresh decision")
        self.assertEqual(host.taps, 0)
        self.assertEqual(th.status(), "off")

    def test_a_combo_that_could_not_decide_sends_nothing(self):
        """The rows were missing or failed: the decision carries
        {"error": ...} and no row, whatever else it still names."""
        with _Env(combo={"error": "no combo rows"}):
            wait, sent, logs, host = _run()
            self.assertEqual(th.blocked(), "no combo row in charge now")
        self.assertEqual(sent, [])
        self.assertEqual(wait, th.IDLE_S)
        self.assertIn("no combo row in charge now", logs[-1])
        self.assertEqual(host.taps, 0)

    def test_a_forced_prestige_bomb_sends_nothing(self):
        """A forced bomb bypasses the rows (`row_value` None): no pulse next
        to it, also when the panel is ready for one."""
        forced = {"row": None, "row_value": None, "auto": "transmuter", "pulse": "off"}
        for hand in (None, HAND):
            with self.subTest(hand=hand), _Env(combo=forced, slot="transmuter", hand=hand,
                                               view={"slot": "transmuter"}):
                wait, sent, logs, host = _run()
                self.assertEqual(th.blocked(), "no combo row in charge now")
                self.assertEqual(sent, [])
                self.assertEqual(wait, th.IDLE_S)
                self.assertEqual(host.taps, 0)

    def test_a_decision_without_a_combo_sends_nothing(self):
        with _Env(decision=types.SimpleNamespace(bomb=SLOT, hand=dict(HAND))):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("no combo row in charge now", logs[-1])

    def test_a_malformed_row_sends_nothing(self):
        with _Env(row={"auto": "plenty", "pulse": "transmuter"}), \
                mock.patch.object(th, "bot_log") as bot_log:
            _wait, sent, logs, _ = _run()
            _run()
        self.assertEqual(sent, [])
        self.assertIn("the combo row is malformed", logs[-1])
        self.assertEqual(bot_log.call_count, 1)            # the row's fault is logged once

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
        # the worker fires the background input the decision carries and
        # nothing when it carries none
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

    def test_no_pulse_on_this_floor(self):
        """The row pulses only from floor 80 on; the worker is on floor 70."""
        with _Env(row=pulse_row(pulse_from=80)):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn(f"the row has no pulse on floor {FLOOR}", logs[-1])
        with _Env(row=pulse_row(pulse_from=FLOOR)):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS)])

    def test_an_unknown_floor(self):
        """A row with the same pulse on every floor goes on; a row whose pulse
        depends on the floor waits for the floor."""
        with _Env(), mock.patch("features.detect_floor.known_floor", return_value=None):
            _wait, sent, _logs, _ = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS)])
        with _Env(row=pulse_row(pulse_from=20)), mock.patch("features.detect_floor.known_floor", return_value=None):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("floor unknown", logs[-1])

    def test_the_pulse_is_off_on_its_own_slot(self):
        """Rule 5: while auto-fire shows the Transmuter no Fire tap goes out,
        also when the decision put the Transmuter there."""
        with _Env(slot="transmuter", view={"slot": "transmuter"}):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("auto-fire shows transmuter, the pulse is off on its slot", logs[-1])
        with _Env(view={"slot": "transmuter"}):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("the pulse is off on its slot", logs[-1])

    def test_not_on_the_mine_or_no_frame(self):
        with _Env(view={"on_mine": False}):
            _wait, sent, logs, _ = _run()
        self.assertEqual(sent, [])
        self.assertIn("not on the mine", logs[-1])
        io = _IO()
        io.io["screen"] = lambda: (None, 1.0)
        with _Env():
            _wait, sent, logs, _ = _run(io=io)
        self.assertEqual(sent, [])
        self.assertIn("no frame", logs[-1])

    def test_never_while_paused_or_a_workflow_waits(self):
        with _Env():
            state.automation_paused = True
            _wait, sent, _logs, host = _run()
            self.assertEqual((sent, host.step_why), ([], "paused"))
        with _Env():
            state.workflows_waiting["floor_manager"] = 1.0
            _wait, sent, logs, host = _run()
            self.assertEqual((sent, logs, host.step_why), ([], [], "a workflow waits for the lock"))
        with _Env(), mock.patch.object(state, "game_running", False):
            self.assertEqual(_run()[1], [])
        with _Env(), mock.patch.object(state, "emulator_restarting", True):
            self.assertEqual(_run()[1], [])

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



class CherrySpendTest(unittest.TestCase):
    """Owner 2026-12-19: free Cherry stacks (every panel count green) go to a
    Battery Fire All (bomb_spend_cherry), not to the hold's slow Fire."""

    GREEN = {"cherry": True, "counts": {"transmuter": 900, "plenty": 800, "battery": 234}}

    def test_green_counts_read_as_pending_stacks(self):
        from features import floor_slot
        green = cv2.imread(str(DATA / "transmuter_selected_fireall.png"))   # Cherry overlay 365
        white = cv2.imread(str(DATA.parent / "floors" / "drones_running_bomb_panel.png"))
        self.assertIs(floor_slot.cherry_pending(green), True)
        self.assertIs(floor_slot.cherry_pending(white), False)
        self.assertEqual(th._read_count(green, th.BATTERY), 234)
        self.assertIsNone(floor_slot.cherry_pending(np.zeros((1600, 900, 3), np.uint8)))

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
                mock.patch("features.floor_slot.cherry_pending", lambda img: img["stack"] > 0), \
                mock.patch("features.floor_slot.cherry_stack", lambda img: img["stack"] or None), \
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
        from features import floor_slot
        for name, stack in (("transmute_hold/transmuter_selected_fireall", 365), ("catcher/magma_floor_16", 1),
                            ("floors/stream_banner_floor_34", 2), ("challenges/main_menu_dot", 3),
                            ("lootbug/bank_counter_7", 4), ("floors/autofire_on_founders", 5),
                            ("floors/banner_floor_9", 6), ("floors/autofire_on_plenty", 7),
                            ("catcher/rock_swap_0", 8), ("grainbow/snow_0", 9), ("bombs/panel_veinmorpher_1740", 14),
                            ("floors/drones_running_bomb_panel", None)):
            img = cv2.imread(str(DATA.parent / f"{name}.png"))
            self.assertEqual(floor_slot.cherry_stack(img), stack, name)



class VariantTest(unittest.TestCase):
    def test_pulse_taps_fire_on_the_interval(self):
        with _Env(GAME_SPEED=1.25):
            wait, sent, logs, host = _run()
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS)])
        self.assertAlmostEqual(wait, 1.0 / ore_map.speed_factor(FLOOR), delta=0.05)    # the interval runs from the step start
        self.assertEqual(host.taps, 1)
        self.assertEqual(th.status(), "pulse:tapping")
        self.assertEqual(logs, [f"[TRANSMUTE_HOLD] pulse: firing the Transmuter (slow) while "
                                f"{th.BOMB_NAMES['plenty']} auto-fires"])

    def test_the_interval_follows_the_floor(self):
        with _Env(GAME_SPEED=1.25), mock.patch("features.detect_floor.known_floor", return_value=84):
            wait, _sent, _logs, _host = _run()
        self.assertAlmostEqual(wait, 1.0 / 0.7, delta=0.05)     # World 3 runs at 0.70x

    def test_skipped_tap_stops_the_round(self):
        with _Env():
            wait, sent, _logs, host = _run(io=_IO(ptap="skipped"))
        self.assertEqual(len(sent), 1)
        self.assertEqual((host.skipped, host.taps), (1, 0))
        self.assertAlmostEqual(wait, 0.3)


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
                self.assertFalse([e for e in io.sent if e[0] == "ptap" and tuple(e[1:3]) == th.FIRE],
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

    def test_a_setup_that_found_the_game_busy_is_tried_again_at_once(self):
        """2027-01-02 01:52:38: a workflow started in that moment, nothing was
        tapped, and the pulse stood still for 20 s on a visible mine."""
        with _Env(view={"slow": False}):
            host = th._Host()
            with mock.patch.object(th, "busy", side_effect=["", "action lock busy"]):
                _run(host=host, now=1000.0)
            _wait, sent, _logs, _ = _run(host=host, now=1000.5)
        self.assertIn(("tap", *th.MODE_BTN), sent)

    def test_a_setup_undone_by_a_workflow_is_repeated_soon(self):
        with _Env(view={"slow": False}) as env:
            host = th._Host()
            io = _IO()
            io.io["tap"] = lambda x, y, name=None: env.view.update(slow=True)
            _run(io=io, host=host, now=1000.0)
            self.assertEqual(host.setups, 1)
            env.view["slow"] = False                       # the rotation set Fire All
            _wait, sent, _logs, _ = _run(host=host, now=1001.0)
            self.assertEqual(sent, [])
            _wait, sent, _logs, _ = _run(host=host, now=1002.5)
        self.assertIn(("tap", *th.MODE_BTN), sent)

    def test_a_workflow_postponed_by_the_setup_runs_right_after_it(self):
        """It slept 10 s with the lock free, and the pulse waited for it."""
        from features import workflows
        with _Env(view={"slow": False}) as env, mock.patch.object(workflows, "retry_waiting_now") as retry:
            retry.side_effect = lambda: self.assertFalse(env.lock.locked())
            _run()
            retry.assert_not_called()                      # nobody waits
            io = _IO()
            io.io["tap"] = lambda x, y, name=None: state.workflows_waiting.update(lootbug=1.0)
            _run(io=io)
            retry.assert_called_once_with()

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
        # the slot read belongs to the auto-fire owner (features/floors.py)
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "plenty_auto_chain_selected.png"))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self.assertTrue(floors._found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])
        self.assertEqual(floor_slot.slot_bomb(gray), "plenty")
        v = th.read(img)
        self.assertFalse(v["selected"])              # the Chain bomb is selected
        self.assertFalse(v["slow"])


class HandTest(unittest.TestCase):
    """The hand is read from floors.S.last_decision, not patched here: the
    worker acts on what the last decision said and on nothing when that is
    old (a stale picture must not hold the Transmuter)."""

    def setUp(self):
        from features import arbiter, floors
        self.floors, self.arbiter = floors, arbiter
        saved = (floors.S.last_decision, floors.S.last_decision_ts)
        self.addCleanup(setattr, floors.S, "last_decision", saved[0])
        self.addCleanup(setattr, floors.S, "last_decision_ts", saved[1])

    def install(self, hand, age=0.0):
        self.floors.S.last_decision = (self.arbiter.Decision(bomb=SLOT, hand=hand, combo={"row_value": pulse_row()}), {})
        self.floors.S.last_decision_ts = time.time() - age

    def test_a_fresh_decision_hand_is_read(self):
        self.install(HAND)
        self.assertEqual(th._hand(), HAND)

    def test_an_old_decision_is_not_acted_on(self):
        self.install(HAND, age=th.HAND_MAX_AGE_S + 1)
        self.assertIsNone(th._hand())

    def test_no_decision_is_none(self):
        self.floors.S.last_decision, self.floors.S.last_decision_ts = None, 0.0
        self.assertIsNone(th._hand())

    def test_the_worker_holds_on_a_fresh_decision(self):
        self.install(HAND)
        with _Env(patch_decision=False):
            _wait, sent, _logs, _ = _run()
        self.assertTrue(sent, "the hold should fire on a fresh decision")

    def test_the_worker_waits_when_the_decision_is_old(self):
        self.install(HAND, age=th.HAND_MAX_AGE_S + 1)
        with _Env(patch_decision=False):
            _wait, sent, logs, _ = _run()
            self.assertEqual(th.blocked(), "no fresh decision")
        self.assertEqual(sent, [])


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
    """floors.manage_autofire on a live frame (Plenty on auto-fire)."""

    def setUp(self):
        isolate_temp(self, "transmute-hold-")
        # manage_autofire writes many module globals; put every one back so later
        # test modules (test_autoplay, test_arbiter*) see the state they expect.
        import copy
        import types
        from features import floors
        # The state lives on floors.S (one object, never replaced): save and
        # restore what it holds, and the module's other plain values beside it.
        holders = [(floors, {k: v for k, v in vars(floors).items()
                             if not k.startswith("__") and v is not floors.S
                             and not isinstance(v, (types.ModuleType, types.FunctionType, type))}),
                   (floors.S, {k: v for k, v in vars(floors.S).items() if k != "_defaults"})]
        saved = [(holder, {k: copy.copy(v) for k, v in values.items()}) for holder, values in holders]

        def restore():
            for holder, values in saved:
                for k, v in values.items():
                    cur = getattr(holder, k, None)
                    if isinstance(cur, (dict, list, set)) and type(cur) is type(v):
                        cur.clear()
                        (cur.update if not isinstance(cur, list) else cur.extend)(v)
                    else:
                        setattr(holder, k, v)
        self.addCleanup(restore)


    def _run(self, **kw):
        from features import floors
        from features.policy import strategy
        img = cv2.imread(str(DATA / "plenty_auto_chain_selected.png"))
        taps = []
        record = strategy.current_snapshot_context()[0]
        patches = [mock.patch.object(s, "DEEP_HOLD_FLOOR", 65, create=True),
                   mock.patch.object(state, "floor_applied", floor_view.record("star_follow"), create=True),
                   mock.patch.object(state, "target_floor", None, create=True),
                   mock.patch.object(state, "floor_star_floor", 65, create=True),
                   mock.patch.object(floors.S, "_applied", "veinmorph"),
                   mock.patch.dict(floors.S._last_early, {"plenty": 2700, "transmuter": 2700}),
                   mock.patch("features.drone_suits.settle", return_value={"status": "ok"}),
                   mock.patch.object(floors, "prestige_runs", return_value=False),
                   # the strategy store was read: the check has its combo rows
                   mock.patch.object(strategy, "current_snapshot_context", return_value=(record, {}, True)),
                   mock.patch("features.detect_floor.known_floor", return_value=65)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        result = floors.manage_autofire(lambda: img, lambda *a, **k: taps.append(a), lambda *_a: None,
                                        lambda _m: None, **kw)
        return result, taps, dict(floors.S.last_trace)

    def test_prestige_forced_bomb_still_wins(self):
        from features import floors
        from features import floor_slot
        _result, taps, _trace = self._run(force="transmuter")
        self.assertEqual(floors.S.last_decision[0].bomb, "transmuter")
        self.assertIn(floor_slot.AF_BOMBS["transmuter"], taps)

    def test_a_forced_bomb_leaves_the_worker_nothing_to_pulse(self):
        """The decision of a forced check carries no row and no hand, so the
        worker reads it as "no combo row in charge"."""
        from features import floors
        self._run(force="transmuter")
        d = floors.S.last_decision[0]
        self.assertIsNone(d.hand)
        self.assertIsNone(d.combo.get("row_value"))
        self.assertIs(th._row(), th._ROW_NONE)

    def test_the_check_decides_once_and_never_as_a_leave(self):
        """Since S5b the floor check asks no table itself (no `facts.live`
        call of its own): its controls are the Decision's. A floor check does
        not leave the mine, so the right toggle's answer must not be the
        "leaving the mine" row."""
        from features import floors
        from features.policy import facts as policy_facts
        calls = []
        real = policy_facts.live

        def spy(**kw):
            calls.append(kw)
            return real(**kw)

        with mock.patch.object(policy_facts, "live", side_effect=spy):
            self._run()
            trace = dict(floors.S.last_trace)
        self.assertEqual(calls, [])
        self.assertIn("right_because", trace)
        self.assertNotIn("leaving the mine", str(trace["right_because"]))
        self.assertNotIn("table_error", trace)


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
        settings = dict(TRANSMUTE_HOLD_PULSE_TIMING="phase",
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

    def test_taps_every_tick_at_any_game_speed(self):
        # Owner 2026-12-31: a fixed interval tapped every second tick once the
        # game speed had grown to 3.39x (369 ms) on a World 1 floor.
        for period in (0.600, 0.528, 0.369, 0.300):
            with self.subTest(period=period):
                self.PERIOD = period
                _host, _io, landings = self._sim(GAME_SPEED=1.25 / period)
                gaps = [round((b - a) / period) for a, b in zip(landings, landings[1:])]
                self.assertTrue(gaps and all(g == 1 for g in gaps), gaps)

    def test_the_offset_is_the_setting(self):
        _host, _io, landings = self._sim(TRANSMUTE_HOLD_PULSE_OFFSET_MS=-100)
        for r in self._against_plenty(landings):
            self.assertAlmostEqual(r, -0.100, delta=0.015)

    def test_the_tap_is_never_more_than_gate_valid_after_its_frame(self):
        host, _io, _landings = self._sim()
        self.assertGreater(host.pulse_phase, 0)
        self.assertEqual(host.pulse_fallback, 0)

    def test_an_unreadable_bar_falls_back_to_the_interval(self):
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            wait, sent, _logs, host = _run()                    # a 4x4 frame has no bar
        self.assertEqual(sent, [("ptap", *th.FIRE, th.TAP_MS)])
        self.assertEqual((host.taps, host.pulse_fallback), (1, 1))

    def test_interval_is_the_default(self):
        with _Env(GAME_SPEED=1.25):
            wait, sent, _logs, host = _run()
        self.assertEqual(th.pulse_timing(), "interval")
        self.assertEqual(host.pulse_fallback, 0)
        self.assertAlmostEqual(wait, 1.0 / ore_map.speed_factor(FLOOR), delta=0.05)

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
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            hosts.append(th._Host())
            for _ in range(20):
                clock["t"] += max(0.001, th.step(hosts[0], io=io.io, log=lambda m: None))
        self.assertEqual(io.sent, [])
        self.assertGreater(hosts[0].pulse_skips, 0)

    def test_on_time_taps_are_within_gate_valid_of_their_frame(self):
        io, clock, hosts = self._wait_then(lambda c: None)
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            hosts.append(th._Host())
            for _ in range(40):
                clock["t"] += max(0.001, th.step(hosts[0], io=io.io, log=lambda m: None))
        self.assertTrue(io.sent)
        self.assertTrue(all(e[4] <= th.GATE_VALID_S for e in io.sent))

    def test_a_row_change_during_the_wait_skips_the_tap(self):
        """The decision is read again after the wait: one that no longer
        carries the pulse (no hand with its new row), or none at all, stops
        the planned tap."""
        for after in (decision(NO_PULSE_ROW, hand=None), None):
            with self.subTest(after=after):
                self._row_change(after)

    def _row_change(self, after):
        box = {}
        io, clock, hosts = self._wait_then(lambda _c: setattr(box["env"], "decision", after))
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase") as box["env"]:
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
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase") as env:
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
    """Owner 2026-12-12: the interval pulse close to the 1.25 s tick."""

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
        with _Env(GAME_SPEED=1.0):
            io, clock, screens = self._io()
            wait = th.step(th._Host(), io=io.io, log=lambda m: None)
        self.assertAlmostEqual(wait, 1.25 / ore_map.speed_factor(FLOOR) - 0.2, places=6)
        self.assertEqual(len(screens), 1)

    def test_every_cycle_reads_a_fresh_frame(self):
        """Review follow-up 1 (B2): no frame is reused. The bomb rotation
        (Fire All every 10 min) resets the fire mode and the selection with
        no tapper input, so a 3 s-old verification could tap Fire in Fire All
        (the whole stock) or on the wrong bomb."""
        with _Env():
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
        with _Env() as env:
            io, clock, screens = self._io()
            host = th._Host()
            th.step(host, io=io.io, log=lambda m: None)
            env.view.update(READY, slow=False)        # the rotation set Fire All
            io.sent.clear()
            host.setup_ts = 0.0
            clock["t"] += 0.5
            th.step(host, io=io.io, log=lambda m: None)
        self.assertFalse([e for e in io.sent if e[0] == "ptap"
                          and tuple(e[1:3]) == th.FIRE])
        self.assertGreater(len(screens), 1)         # the next Fire waited for its own frame

    def test_a_lock_taken_between_cycles_sends_nothing(self):
        with _Env() as env:
            io, clock, screens = self._io()
            host = th._Host()
            th.step(host, io=io.io, log=lambda m: None)
            io.sent.clear()
            env.lock.acquire()
            clock["t"] += 0.5
            th.step(host, io=io.io, log=lambda m: None)
            env.lock.release()
        self.assertEqual(io.sent, [])

    def test_summary_reports_the_cycle(self):
        with _Env():
            io, clock, screens = self._io()
            host, logs = th._Host(), []
            for _ in range(3):
                th.step(host, io=io.io, log=logs.append, now=clock["t"])
                clock["t"] += 1.05
            host.summary_ts = clock["t"] - th.SUMMARY_EVERY_S - 1
            th._summary(host, clock["t"], logs.append)
        self.assertIn("cycle 1.25s avg over 2", logs[-1])



class FireModeReadTest(unittest.TestCase):
    """The fire-mode icon on live frames (2026-12-11 saturn, metrics fixture)."""

    def test_modes(self):
        fireall = cv2.imread(str(DATA / "transmuter_selected_fireall.png"))
        self.assertEqual(th.read(fireall)["fire_mode"], "fireall")
        slow = cv2.imread(str(Path(__file__).parent / "data" / "metrics" / "bomb_panel_fire_slow.png"))
        gray = cv2.cvtColor(slow, cv2.COLOR_BGR2GRAY)
        self.assertEqual(th.fire_mode(gray), "slow")


class ActionLockTest(unittest.TestCase):
    """config.app_state.ActionLock: a threading.Lock that knows its holder."""

    def test_same_api_as_a_lock(self):
        lock = state.ActionLock()
        self.assertIsNone(lock.holder())
        self.assertTrue(lock.acquire())
        self.assertTrue(lock.locked())
        self.assertIs(lock.holder()[0], threading.current_thread())
        self.assertFalse(lock.acquire(blocking=False))
        self.assertFalse(lock.acquire(timeout=0.01))
        lock.release()
        self.assertIsNone(lock.holder())
        with lock:
            self.assertTrue(lock.locked())
        self.assertFalse(lock.locked())
        self.assertIsInstance(state.ingame_action_lock, state.ActionLock)


class FloorPanelTapTest(unittest.TestCase):
    def test_panel_button_is_not_a_leave_the_mine_tap(self):
        from features import floors
        self.assertFalse(tapper.leaves_mine(*floors.PANEL_BUTTON))


if __name__ == "__main__":
    unittest.main()
