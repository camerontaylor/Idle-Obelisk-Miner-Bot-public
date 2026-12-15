"""transmute+pulse (owner 2026-12-13): the hold mode that puts the Transmuter
on auto-fire and pulses the hand bomb, called "inverted" in the code.

1. The name: "transmute+pulse" in settings, the bands text, logs and the
   dashboard; the old name "inverted" stays accepted and a saved one is
   rewritten on load (it would otherwise be dropped to "off").
2. When the Transmuter runs out, the pulsed bomb goes on auto-fire at once:
   the table row `_pulsed_on_auto` (and the legacy shadow's twin), and the
   worker queues the floor check on the "Transmuter empty" edge without the
   wake cooldown.
"""
import unittest
from unittest import mock

from config import user_overrides
from features import bomb_policy as bp
from features import transmute_hold as th
from features.policy import hold_bands

from tests.test_policy_autofire import belief, make, run, hand
from tests.test_transmute_hold import _InvEnv, _IO

INV = {"transmute_hold": "long", "transmute_hold_bands": "60:long,1:transmute+pulse",
       "transmute_hold_hand_bomb": "auto", "stocks_start": 300, "excess_range": 300,
       "excess": 2000}


def running(b):
    b["hold_running"] = belief(True)
    return b


class NameTest(unittest.TestCase):
    def test_canon_label_and_parse(self):
        self.assertEqual(hold_bands.canon("Transmute+Pulse"), "inverted")
        self.assertEqual(hold_bands.canon("inverted"), "inverted")
        self.assertEqual(hold_bands.label("inverted"), "transmute+pulse")
        self.assertEqual(hold_bands.label("long"), "long")
        self.assertEqual(hold_bands.parse("60:long,1:transmute+pulse"),
                         hold_bands.parse("60:long,1:inverted"))
        self.assertEqual(hold_bands.mode_at(5, hold_bands.parse("60:long,1:transmute+pulse")), "inverted")

    def test_the_master_switch_accepts_either_name(self):
        for name in ("transmute+pulse", "inverted"):
            cfg = {"transmute_hold": name, "transmute_hold_min_floor": 1}
            self.assertEqual(hold_bands.effective(cfg), ((1, "inverted"),), name)

    def test_errors_name_the_new_mode(self):
        with self.assertRaises(ValueError) as caught:
            hold_bands.parse("1:sideways")
        self.assertIn("transmute+pulse", str(caught.exception))
        self.assertNotIn("inverted", str(caught.exception))

    def test_rename_text(self):
        self.assertEqual(hold_bands.rename_text("60:long,1:inverted"), "60:long,1:transmute+pulse")
        self.assertEqual(hold_bands.rename_text(""), "")
        self.assertEqual(hold_bands.rename_text("0:bad"), "0:bad")      # left for validation
        # review P3: only the old names change; order and spacing stay as written
        self.assertEqual(hold_bands.rename_text("1:inverted, 60:long"), "1:transmute+pulse, 60:long")
        self.assertEqual(hold_bands.rename_text("1:long,60:pulse"), "1:long,60:pulse")

    def test_a_saved_old_name_is_rewritten_not_dropped(self):
        out = user_overrides.normalize_user_settings(
            {"transmute_hold": {"TRANSMUTE_HOLD": "inverted",
                                "TRANSMUTE_HOLD_BANDS": "60:long,1:inverted"}})
        self.assertEqual(out["transmute_hold"]["TRANSMUTE_HOLD"], "transmute+pulse")
        self.assertEqual(out["transmute_hold"]["TRANSMUTE_HOLD_BANDS"], "60:long,1:transmute+pulse")

    def test_the_worker_reads_either_name(self):
        with mock.patch.object(th.s, "TRANSMUTE_HOLD", "transmute+pulse", create=True):
            self.assertEqual(th.mode(), "inverted")


class PulsedOnAutoTest(unittest.TestCase):
    """features/policy/autofire.py `_pulsed_on_auto`, the live table."""

    def test_out_while_running_puts_the_pulsed_bomb_on_auto(self):
        # the hold ran (Veinmorpher pulsed); the Transmuter is now out
        b = running(make(floor=5, applied="transmuter", transmuter=0, veinmorph=2200, plenty=0, cfg=INV))
        bomb, _why = run(b)
        self.assertEqual(bomb, "veinmorph")            # the rows picked it already: their reason stays
        self.assertEqual(hand(b), ("veinmorph", None))

    def test_the_row_swaps_when_the_rows_picked_another_bomb(self):
        # hand bomb Veinmorpher (available, not excess) while the rows pick Plenty
        b = running(make(floor=5, applied="transmuter", transmuter=0, veinmorph=500, plenty=900,
                         cfg={**INV, "transmute_hold_hand_bomb": "veinmorph"}))
        bomb, why = run(b)
        self.assertEqual(bomb, "veinmorph")
        # owner 2026-12-16 (no charge saving): the Veinmorpher's own row
        # picks it below its excess now, before the swap would
        self.assertIn("no charge saving", why)
        self.assertEqual(hand(b), ("veinmorph", None))

    def test_short_after_the_hold_puts_the_pulsed_bomb_on_auto_too(self):
        # 30 charges back, the hold not running: below stocks.start, so the
        # pulsed bomb keeps auto-fire (no flip back to the hold)
        b = make(floor=5, applied="veinmorph", transmuter=30, veinmorph=2200, plenty=0, cfg=INV)
        self.assertEqual(run(b)[0], "veinmorph")

    def test_plenty_as_the_pulsed_bomb(self):
        b = running(make(floor=5, applied="transmuter", transmuter=0, plenty=900,
                         cfg={**INV, "transmute_hold_hand_bomb": "plenty"}))
        self.assertEqual(run(b)[0], "plenty")

    def test_a_stocked_transmuter_keeps_the_hold(self):
        b = make(floor=5, applied="veinmorph", transmuter=300, veinmorph=2200, plenty=0, cfg=INV)
        bomb, why = run(b)
        self.assertEqual(bomb, "transmuter")
        self.assertIn("transmute+pulse: the Transmuter on auto-fire", why)

    def test_an_unread_transmuter_changes_nothing(self):
        b = make(floor=5, applied="transmuter", transmuter=None, veinmorph=2200, plenty=0, cfg=INV)
        self.assertNotIn("the Transmuter is short", run(b)[1])

    def test_other_bands_are_unchanged(self):
        b = make(floor=40, applied="plenty", plenty=1200, transmuter=0,
                 cfg={**INV, "transmute_hold_bands": "1:long"})
        self.assertNotIn("transmute+pulse", run(b)[1])


class LegacyTwinTest(unittest.TestCase):
    """features/bomb_policy.py's row, the reverse shadow, agrees."""

    def pick(self, want, trans, other, running, hand_bomb="auto"):
        return bp.transmute_hold_pick(
            want, {"plenty": other, "transmuter": trans}, on=True, hunting=False, exact=True,
            applied="transmuter", mode="inverted", vein=other, hand_bomb=hand_bomb,
            start=300, running=running)

    def test_out_and_short(self):
        self.assertEqual(self.pick("veinmorph", 0, 2200, True)[0], "veinmorph")      # pick unchanged
        bomb, why = self.pick("early", 0, 900, True, hand_bomb="plenty")
        self.assertEqual(bomb, "plenty")
        self.assertIn("the Transmuter is short", why)
        self.assertEqual(self.pick("early", None, 900, True, hand_bomb="plenty"), ("early", ""))
        self.assertEqual(self.pick("early", 400, 900, False, hand_bomb="plenty")[0], "transmuter")


class EmptyWakeTest(unittest.TestCase):
    """The worker queues the floor check at once on the "Transmuter empty"
    edge, also when it put the drones back itself and inside the cooldown."""

    def run_steps(self, plan, restored=True):
        calls, logs = [], []
        host = th._Host()
        self.addCleanup(th._set_yield_open, False)
        with mock.patch("features.workflows.queue_run",
                        side_effect=lambda *a, **k: calls.append((a, k)) or True), \
                mock.patch.object(th, "_restore", return_value=restored):
            for now, view in plan:
                with _InvEnv(view=view):
                    th.step(host, io=_IO().io, log=logs.append, now=now)
        return calls, host, logs

    EMPTY = {"counts": {"transmuter": 0, "plenty": 800}}

    def test_the_empty_edge_wakes_at_once(self):
        calls, host, logs = self.run_steps([(1000, None), (1001, self.EMPTY)])
        self.assertEqual(host.reason, th.EMPTY_WAKE_REASON)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], ("floor_manager",))
        self.assertEqual(calls[0][1]["priority"], "urgent")
        self.assertTrue(any("the pulsed bomb goes on auto-fire" in m for m in logs), logs)

    def test_inside_the_cooldown_too(self):
        """CodeRabbit (PR #28): each case starts a real cooldown first."""
        # two empty edges 2 s apart: both wake
        calls, host, _logs = self.run_steps([
            (1000, None), (1001, self.EMPTY), (1002, None), (1003, self.EMPTY)])
        self.assertEqual((len(calls), host.wakes), (2, 2))
        # an ordinary stop that wakes (not restored) starts the cooldown; the
        # empty edge 2 s later still wakes, a third ordinary stop does not
        calls, host, _logs = self.run_steps([
            (1000, None), (1001, {"on_mine": False}),
            (1002, None), (1003, self.EMPTY),
            (1004, None), (1005, {"on_mine": False})], restored=False)
        self.assertEqual((len(calls), host.wakes), (2, 2))

    def test_other_stops_keep_the_old_rule(self):
        calls, _host, _logs = self.run_steps([(1000, None), (1001, {"on_mine": False})])
        self.assertEqual(calls, [])                           # restored itself: no wake


class YieldNoWakeTest(unittest.TestCase):
    """Owner 2026-12-13: transmute+pulse is an ongoing state that only gives
    way to an interruption. Leaving the presses for another feature (the lock
    busy or a workflow waiting) queues no floor check; the Transmuter running
    out during the interruption still does."""

    BUSY = "busy"
    EMPTY = {"counts": {"transmuter": 0, "plenty": 800}}

    def run_steps(self, plan, restored=False):
        calls, logs = [], []
        host = th._Host()
        self.addCleanup(th._set_yield_open, False)
        with mock.patch("features.workflows.queue_run",
                        side_effect=lambda *a, **k: calls.append((a, k)) or True), \
                mock.patch.object(th, "_restore", return_value=restored) as self.restore:
            for now, view in plan:
                busy = view if isinstance(view, str) and view != self.BUSY else (
                    "action lock busy" if view == self.BUSY else "")
                with _InvEnv(view=None if isinstance(view, str) else view), \
                        mock.patch.object(th, "busy", return_value=busy):
                    th.step(host, io=_IO().io, log=logs.append, now=now)
        return calls, host, logs

    def test_a_yield_queues_no_floor_check(self):
        for why in ("action lock busy", "a workflow waits for the lock"):
            calls, host, _logs = self.run_steps([(1000, None), (1001, why), (1002, why)])
            self.assertEqual((calls, host.wakes), ([], 0), why)
            self.assertTrue(host.yielded, why)
            # owner 2026-12-13: nothing is put back on a yield (the holder's
            # first input does it); the hold stays active for the hooks
            self.restore.assert_not_called()
            self.assertTrue(th.hold_active(), why)

    def test_resuming_clears_the_yield(self):
        calls, host, _logs = self.run_steps([(1000, None), (1001, self.BUSY), (1002, None)])
        self.assertEqual(calls, [])
        self.assertFalse(host.yielded)
        self.assertTrue(host.in_pressing)

    def test_empty_after_a_yield_still_wakes(self):
        calls, host, logs = self.run_steps([(1000, None), (1001, self.BUSY), (1002, self.EMPTY)])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], ("floor_manager",))
        self.assertFalse(host.yielded)
        self.assertTrue(any("the pulsed bomb goes on auto-fire" in m for m in logs), logs)
        # once: a second empty step does not queue again
        calls, host, _logs = self.run_steps(
            [(1000, None), (1001, self.BUSY), (1002, self.EMPTY), (1003, self.EMPTY)])
        self.assertEqual(len(calls), 1)

    def test_left_paused_after_a_yield_wakes_once(self):
        """Review P3 (PR #31): the lock holder did not put drones / Chain back
        and the hold does not resume: the floor check is queued once."""
        plan = [(1000, None), (1001, self.BUSY), (1002, {"on_mine": False}), (1003, {"on_mine": False})]
        with mock.patch.object(th, "_left_held", return_value=True):
            calls, host, logs = self.run_steps(plan)
        self.assertEqual(len(calls), 1)
        self.assertFalse(host.yielded)
        self.assertTrue(any("still paused after the interruption" in m for m in logs), logs)
        with mock.patch.object(th, "_left_held", return_value=False):   # put back: nothing to do
            calls, host, _logs = self.run_steps(plan)
        self.assertEqual(calls, [])

    def test_a_real_stop_not_put_back_still_wakes(self):
        calls, host, _logs = self.run_steps([(1000, None), (1001, {"on_mine": False})])
        self.assertEqual(len(calls), 1)
        self.assertFalse(host.yielded)



class InputHookTest(unittest.TestCase):
    """core.tapper runs the input hook before every active input, outside
    the input gate, and not for its own inputs."""

    def test_before_send_input_and_path_not_reentrant(self):
        from core import tapper
        calls, sent = [], []
        saved_hook, saved_sink = tapper._input_hook, tapper._input_sink
        self.addCleanup(tapper.set_input_hook, saved_hook)
        self.addCleanup(tapper.set_input_sink, saved_sink)

        def hook():
            calls.append(len(sent))
            tapper.send_input("tap", 1, 1)      # the restore's own tap: no re-entry
        tapper.set_input_hook(hook)
        tapper.set_input_sink(lambda kind, args: sent.append((kind, args)))
        tapper.send_input("tap", 5, 5)
        tapper.path([(1, 1, 0), (2, 2, 0)])
        self.assertEqual(calls, [0, 2])
        self.assertEqual([k for k, _a in sent], ["input", "input", "input", "path"])


    def test_a_leave_tap_with_a_restore_due_toggles_once(self):
        """Review P2 (PR #32): the holder's first input is a tap that leaves
        the mine; the due restore runs once, before the leave hook, which
        then finds nothing to do. One toggle tap, drones on."""
        from core import tapper
        from features import floors
        sent, calls = [], []
        saved_sink = tapper._input_sink
        self.addCleanup(tapper.set_input_sink, saved_sink)
        for name in ("_drones_paused", "_restore_due"):
            self.addCleanup(setattr, floors, name, getattr(floors, name))
        tapper.set_input_sink(lambda kind, args: sent.append(args))
        toggle = (681, 1073)

        def resume(*a, **k):                    # like the real one: read, tap, flag
            calls.append(floors._drones_paused)
            if floors._drones_paused:
                tapper.tap(*toggle, jitter=0, name="drones on")
                floors._drones_paused = False
            return True
        floors._drones_paused, floors._restore_due = True, (True,)
        x1, y1, x2, y2 = tapper.LEAVE_MINE_BOXES[0]
        with mock.patch.object(floors, "resume_drones_for_leaving", side_effect=resume), \
                mock.patch.object(floors.state, "automation_paused", False, create=True):
            tapper.tap((x1 + x2) // 2, (y1 + y2) // 2, jitter=0, name="leave")
        toggles = [a for a in sent if tuple(a[1:3]) == tuple(str(v) for v in toggle)
                   or tuple(a[1:3]) == toggle]
        self.assertEqual(len(toggles), 1, sent)
        self.assertEqual(calls[0], True)
        self.assertIsNone(floors._restore_due)
        self.assertFalse(floors._drones_paused)


    def test_a_restore_call_consumes_the_due_restore(self):
        """CodeRabbit (PR #32): restore_for_hold / the leave hook run the
        restore themselves; the input hook must not run it again under their
        taps. A Chain-only call leaves a due drone restore in place."""
        from features import floors
        for name in ("_drones_paused", "_restore_due", "_chain_held"):
            self.addCleanup(setattr, floors, name, getattr(floors, name))
        floors._drones_paused, floors._chain_held = False, False
        floors._restore_due = (True,)
        floors.resume_drones_for_leaving(drones=False)
        self.assertEqual(floors._restore_due, (True,))
        floors.resume_drones_for_leaving(drones=True)
        self.assertIsNone(floors._restore_due)
        floors._restore_due = (False,)
        floors.resume_drones_for_leaving(drones=False)
        self.assertIsNone(floors._restore_due)


class EndedInCooldownTest(unittest.TestCase):
    """CodeRabbit (PR #32): a hold that ends while drones / Chain are still
    paused and the wake is in its cooldown keeps the retry pending."""

    def test_retry_after_the_cooldown(self):
        calls = []
        host = th._Host()
        host.yielded, host.in_pressing, host.wake_ts = True, False, 1000.0
        self.addCleanup(th._set_yield_open, False)

        def ended(h, io, log, now):
            h.step_why = "off"
            return th.IDLE_S
        with mock.patch.object(th, "_step", side_effect=ended), \
                mock.patch.object(th, "_left_held", return_value=True), \
                mock.patch("features.workflows.queue_run",
                           side_effect=lambda *a, **k: calls.append(a) or True):
            th.step(host, io={}, log=lambda m: None, now=1010.0)        # in the cooldown
            self.assertTrue(host.yielded)
            self.assertEqual(calls, [])
            th.step(host, io={}, log=lambda m: None, now=1031.0)        # cooldown over
        self.assertEqual(len(calls), 1)
        self.assertFalse(host.yielded)


class YieldExpiryTest(unittest.TestCase):
    """Review P3 (PR #32): the given-way state expires when the worker stops
    stepping, so later lock takers do not restore for a hold that is gone."""

    def test_expires(self):
        self.addCleanup(th._set_yield_open, False)
        saved = th._ready_ts
        self.addCleanup(setattr, th, "_ready_ts", saved)
        th._ready_ts = 0.0
        th._set_yield_open(True)
        now = th._yield_open_ts
        self.assertTrue(th.hold_active(now + 1))
        self.assertFalse(th.hold_active(now + th.YIELD_OPEN_MAX_S + 1))


if __name__ == "__main__":
    unittest.main()


class UnverifiedDroneTapTest(unittest.TestCase):
    """Owner 2026-12-13: the drone toggle is one click; no settle wait and no
    verifying capture. A tap that did not land shows on the next frame."""

    def test_right_toggle_taps_once_without_wait_or_capture(self):
        from features import drone_pause
        taps, sleeps, shots = [], [], []
        with mock.patch.object(drone_pause, "toggle_state", return_value="running"):
            ok = drone_pause.fix_toggle("right", lambda: shots.append(1), lambda x, y: taps.append((x, y)),
                                        sleeps.append, object(), log=lambda m: None, want="paused")
        self.assertTrue(ok)
        self.assertEqual(taps, [drone_pause.TOGGLES["right"]["button"]])
        self.assertEqual((sleeps, shots), ([], []))

    def test_chain_toggle_still_verifies(self):
        from features import drone_pause
        sleeps, shots = [], []
        looks = iter(["paused", "running"])
        with mock.patch.object(drone_pause, "toggle_state", side_effect=lambda n, i: next(looks)):
            ok = drone_pause.fix_toggle("chain", lambda: shots.append(1), lambda x, y: None,
                                        sleeps.append, object(), log=lambda m: None, want="running")
        self.assertTrue(ok)
        self.assertEqual((sleeps, len(shots)), ([0.8], 1))

    def test_the_next_frame_corrects_a_missed_tap(self):
        from features import floors, drone_pause
        self.addCleanup(setattr, floors, "_drones_paused", floors._drones_paused)
        self.addCleanup(setattr, floors, "_repause_pending", floors._repause_pending)
        floors.note_drones_look("paused")
        self.assertTrue(floors.drones_paused())
        with mock.patch.object(drone_pause, "right_state", return_value="running"):
            floors._note_drones(object())
        self.assertFalse(floors.drones_paused())
