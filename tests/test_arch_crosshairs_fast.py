"""The crosshair mode at frame rate (features/arch_crosshairs_fast.py) and the
emulator's frame stream (core/emu_grpc.ScreenshotStream), without a device.
digsite_spending_*.png are frames of a real "spend banked seconds" run,
2026-12-28."""
import contextlib
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from core import emu_grpc as eg  # noqa: E402
from core import tapper  # noqa: E402
from features import arch_crosshairs as xh  # noqa: E402
from features import arch_crosshairs_fast as fast  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "archaeology"


def frame(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img


FOUR = frame("digsite_4red.png")
CLEAR = FOUR.copy()                                  # the same tab with an empty grid
CLEAR[660:1080, 130:770] = (60, 70, 85)
OTHER = frame("upgrades_top.png")


def only(*cells):
    """FOUR with only these (col, row) crosshairs left."""
    img = CLEAR.copy()
    for col, row in cells:
        x, y = xh.COLUMNS[col], xh.ROWS[row]
        img[y - 45:y + 45, x - 45:x + 45] = FOUR[y - 45:y + 45, x - 45:x + 45]
    return img


class FindFastTests(unittest.TestCase):
    def test_agrees_with_the_careful_detector_on_every_archaeology_frame(self):
        digsite = 0
        for path in sorted(DATA.glob("*.png")):
            img = cv2.imread(str(path))
            if img is None or img.shape != (1600, 900, 3):
                continue
            with self.subTest(path.name):
                if xh.on_digsite(img):
                    digsite += 1
                    self.assertEqual(xh.find_fast(img), xh.find_all(img))
                else:
                    self.assertIsNone(xh.find_fast(img))
        self.assertGreaterEqual(digsite, 5)

    def test_spending_frames(self):
        self.assertEqual(len(xh.find_fast(frame("digsite_spending_10red.png"))), 10)
        self.assertEqual([(h.kind, h.col, h.row) for h in xh.find_fast(frame("digsite_spending_stage1_gold.png"))],
                         [("gold", 0, 3)])

    def test_crosshairs_without_the_label_are_not_proven(self):
        """The same coordinates are the stat and cost buttons on Upgrades."""
        img = OTHER.copy()
        img[630:1120, 90:810] = FOUR[630:1120, 90:810]
        self.assertIsNone(xh.find_fast(img))
        self.assertIsNone(xh.find_fast(None))


class Game:
    """A 60 fps stream over a script of (seconds shown, image); a tap takes
    its hold and gap, and removes nothing unless the script does."""

    def __init__(self, *script, tap_ok=True, late=0.004):
        self.script, self.tap_ok, self.late = script, tap_ok, late
        self.device = self.active = "emulator-5554"
        self.t0 = self.t = 1000.0
        self.end = self.t0 + sum(s for s, _img in script)
        self.taps, self.logs, self.closed, self.error = [], [], False, None
        self.out = {"taps": 0, "gold": 0, "seen": 0, "retapped": 0, "frames": 0, "unproven": 0}
        self.reason_at = lambda: "the time was up" if self.t >= self.end else None

    @contextlib.contextmanager
    def stream(self):
        try:
            yield self
        finally:
            self.closed = True

    def next(self, after, timeout):
        n = int((self.t - self.late - self.t0) * 60) + 1
        if n <= after:
            n = after + 1
            self.t = self.t0 + (n - 1) / 60 + self.late + 1e-6
        ts = self.t0 + (n - 1) / 60
        at = ts - self.t0
        for seconds, img in self.script:
            if at < seconds:
                break
            at -= seconds
        if img is None:                              # nothing was drawn
            self.t += timeout
            return None
        self.t += 0.001                              # looking at it
        return n, img, ts

    def tap(self, x, y, name=None):
        self.taps.append((round(self.t - self.t0, 4), x, y))
        self.t += (xh.HOLD_MS + xh.GAP_MS) / 1000
        return self.tap_ok

    def run(self):
        with mock.patch.object(fast, "_active_device", lambda: self.active):
            return fast.watch(self.out, self.reason_at, self.tap, self.logs.append,
                              open_stream=self.stream, now=lambda: self.t)


class WatchTests(unittest.TestCase):
    def test_the_tap_goes_out_on_the_frame_that_shows_the_crosshair(self):
        game = Game((0.5, CLEAR), (0.06, only((0, 1))), (0.3, CLEAR))
        self.assertEqual(game.run(), "the time was up")
        self.assertEqual([t[1:] for t in game.taps], [(183, 817)])
        self.assertLess(game.taps[0][0] - 0.5, 1 / 60 + 0.006)
        self.assertTrue(game.closed)
        self.assertEqual((game.out["taps"], game.out["seen"], game.out["retapped"]), (1, 1, 0))
        self.assertIn("frame to tap: median 5.0 ms", game.logs[-1])

    def test_all_crosshairs_of_a_busy_frame_go_out_back_to_back(self):
        game = Game((0.21, FOUR), (0.1, CLEAR))
        with mock.patch.object(xh, "RETRY_S", 9.0), mock.patch.object(xh, "RETRY_MAX_S", 9.0):
            game.run()
        self.assertEqual([t[1:] for t in game.taps], [(183, 817), (610, 924), (717, 924), (503, 1031)])
        self.assertLess(game.taps[-1][0], 0.2)

    def test_a_new_crosshair_in_a_cell_just_tapped_is_tapped_at_once(self):
        one = only((0, 1))
        game = Game((0.05, one), (0.05, CLEAR), (0.05, one), (0.05, CLEAR), (0.05, one), (0.1, CLEAR))
        game.run()
        self.assertEqual(len(game.taps), 3)
        self.assertEqual(game.out["retapped"], 0)

    def test_a_crosshair_that_stays_is_retried_ever_more_slowly(self):
        game = Game((4.0, only((0, 1))))
        game.run()
        at = [t[0] for t in game.taps]
        gaps = [b - a for a, b in zip(at, at[1:])]
        self.assertAlmostEqual(gaps[0], 0.1, delta=0.03)
        self.assertAlmostEqual(gaps[-1], 1.0, delta=0.03)
        self.assertEqual(game.out["seen"], 1)
        self.assertEqual(game.out["retapped"], len(game.taps) - 1)

    def test_new_before_retry_and_gold_before_red(self):
        def hit(col, kind="red"):
            return xh.Crosshair(xh.COLUMNS[col], 710, col, 0, 1000, kind)
        def cols(hits, ts):
            return [h.col for h in xh.due(hits, {(0, 0): (10.0, 1)}, ts)]
        self.assertEqual(cols([hit(0), hit(1), hit(2, "gold")], 20.0), [2, 1, 0])
        self.assertEqual(cols([hit(0)], 10.05), [])

    def test_both_modes_tap_with_the_short_press_and_gap(self):
        from features import workflows
        with mock.patch.object(workflows, "tap", return_value=True) as tap:
            self.assertTrue(workflows._tap_crosshair(10, 20, name="arch_crosshair"))
        self.assertEqual((tap.call_args.kwargs["hold_ms"], tap.call_args.kwargs["gap_ms"]), (xh.HOLD_MS, xh.GAP_MS))

    def test_no_tap_off_the_tab_and_the_slice_ends(self):
        pasted = OTHER.copy()
        pasted[630:1120, 90:810] = FOUR[630:1120, 90:810]
        game = Game((9.0, pasted))
        self.assertEqual(game.run(), "the screen left the Digsite")
        self.assertEqual(game.taps, [])
        self.assertLess(game.t - game.t0, fast.LEFT_S + 0.1)

    def test_leaving_the_digsite_is_the_off_switch(self):
        game = Game((0.3, FOUR), (1.2, OTHER), (5.0, FOUR))
        self.assertEqual(game.run(), "the screen left the Digsite")
        self.assertTrue(game.taps)
        self.assertLess(game.taps[-1][0], 0.31)

    def test_a_short_gap_in_the_proof_is_skipped(self):
        game = Game((0.5, OTHER), (0.05, only((0, 1))), (0.1, CLEAR))
        game.run()
        self.assertEqual(len(game.taps), 1)

    def test_a_pause_during_the_wait_beats_the_frame(self):
        game = Game((1.0, FOUR))
        game.reason_at = lambda: "paused"
        self.assertEqual(game.run(), "paused")
        self.assertEqual(game.taps, [])

    def test_an_old_frame_authorises_nothing(self):
        game = Game((1.0, FOUR), late=xh.TAP_WINDOW_S + 0.05)
        game.run()
        self.assertEqual(game.taps, [])
        self.assertIn("not used", game.logs[-1])

    def test_a_silent_or_dead_stream_ends_it(self):
        game = Game((9.0, None))
        self.assertEqual(game.run(), "no fresh frame")
        game = Game((9.0, None))
        game.error = "UNAVAILABLE"
        self.assertEqual(game.run(), "no fresh frame")
        self.assertLess(game.t - game.t0, 0.5)

    def test_another_active_device_gets_no_tap(self):
        """The frame shows one emulator; a tap would go to the other device."""
        game = Game((1.0, FOUR))
        game.active = "phone"
        self.assertEqual(game.run(), "the active device changed")
        self.assertEqual(game.taps, [])

    def test_a_failed_tap_and_a_stream_that_does_not_open_end_the_mode(self):
        game = Game((1.0, FOUR), tap_ok=False)
        self.assertEqual(game.run(), "the tap failed")
        self.assertEqual(len(game.taps), 1)

        def broken():
            raise eg.GrpcUnavailable("no emulator")
        reason = fast.watch(game.out, lambda: None, game.tap, game.logs.append, open_stream=broken)
        self.assertIn("no emulator", reason)

    def test_the_session_runs_it_and_returns_to_the_mine(self):
        game = Game((0.3, FOUR))
        with mock.patch.object(xh, "_open_digsite", lambda *a, **k: FOUR), \
                mock.patch.object(fast, "_active_device", lambda: game.active), \
                mock.patch("features.ui_nav.back_to_mine", lambda *a, **k: "mine"):
            out = xh.session(None, None, None, game.logs.append, minutes=5, cancelled=lambda: game.t > 1000.2,
                             watch=lambda out, why: fast.watch(out, why, game.tap, game.logs.append,
                                                               open_stream=game.stream, now=lambda: game.t))
        self.assertEqual((out["ended"], out["ended_on"]), ("cancelled", "mine"))
        self.assertGreaterEqual(out["taps"], 4)


def no_bank(img):
    """The frame with the "Banked Seconds:" panel gone."""
    out = img.copy()
    x1, y1, x2, y2 = xh.BANKED_LABEL_ROI
    out[y1:y2, x1:x2] = (60, 70, 85)
    return out


class BankTests(unittest.TestCase):
    """Owner 2026-12-31: finish when "Banked Seconds" is no longer shown."""

    def test_the_label_shows_on_every_saved_frame_with_a_bank(self):
        seen = 0
        for path in sorted(DATA.glob("digsite_*.png")):
            img = cv2.imread(str(path))
            with self.subTest(path.name):
                self.assertTrue(xh.shows_banked_label(img))
                self.assertFalse(xh.shows_banked_label(no_bank(img)))
                self.assertIsNotNone(xh.find_fast(no_bank(img)))     # still the Digsite
                seen += 1
        self.assertGreaterEqual(seen, 5)
        self.assertEqual(xh.read_banked(frame("digsite_spending_10red.png")), 42788.0)
        self.assertIsNone(xh.read_banked(no_bank(FOUR)))

    def test_it_ends_when_the_bank_is_spent(self):
        game = Game((1.0, FOUR), (60.0, no_bank(CLEAR)))
        self.assertEqual(game.run(), fast.SPENT)
        self.assertAlmostEqual(game.t - game.t0, 1.0 + fast.BANK_GONE_S, delta=0.1)
        self.assertNotIn(fast.SPENT, xh.STAYS)                       # it goes back to the mine
        self.assertNotIn(fast.SPENT, xh.RESUMABLE)

    def test_crosshairs_are_tapped_until_it_ends(self):
        game = Game((0.5, CLEAR), (60.0, no_bank(only((0, 1)))))
        self.assertEqual(game.run(), fast.SPENT)
        self.assertGreater(game.taps[-1][0], 2.0)

    def test_toasts_over_the_label_do_not_end_it(self):
        gone = no_bank(CLEAR)
        game = Game(*[(0.9, gone), (0.1, CLEAR)] * 5)
        self.assertEqual(game.run(), "the time was up")

    def test_a_digsite_that_never_showed_a_bank_runs_on(self):
        self.assertEqual(Game((5.0, no_bank(CLEAR))).run(), "the time was up")

    def test_frames_that_do_not_prove_the_digsite_do_not_count_as_empty(self):
        game = Game((0.5, CLEAR), (0.9, OTHER), (0.5, CLEAR))
        self.assertEqual(game.run(), "the time was up")

    def run_session(self, game, values):
        with mock.patch.object(xh, "_open_digsite", lambda *a, **k: FOUR), \
                mock.patch.object(fast, "_active_device", lambda: game.active), \
                mock.patch.object(xh, "read_banked", side_effect=values), \
                mock.patch("features.ui_nav.back_to_mine", lambda *a, **k: "mine"):
            return xh.session(None, None, None, game.logs.append, minutes=0.1, now=lambda: game.t,
                              watch=lambda out, why: fast.watch(out, why, game.tap, game.logs.append,
                                                                open_stream=game.stream, now=lambda: game.t))

    def test_the_time_limit_restarts_while_the_bank_drops(self):
        falling = Game((12.0, CLEAR), (5.0, no_bank(CLEAR)))         # 6 s limit
        out = self.run_session(falling, iter(range(9000, 0, -300)))
        self.assertEqual((out["ended"], out["ended_on"]), (fast.SPENT, "mine"))
        self.assertGreater(out["seconds"], 12)
        idle = Game((12.0, CLEAR))
        out = self.run_session(idle, iter([9000.0] * 99))
        self.assertEqual(out["ended"], "the time was up")
        self.assertLess(out["seconds"], 7)
        unread = Game((12.0, CLEAR))
        self.assertLess(self.run_session(unread, iter([None] * 99))["seconds"], 7)


class OnTheDigsiteTests(unittest.TestCase):
    """Owner 2026-12-29: the mode is on while the Digsite shows. A session
    started by the `digsite_open` watcher opens and closes nothing."""

    def session(self, game, screen, **kw):
        def no_open(*a, **k):
            raise AssertionError("it opened the Digsite")
        with mock.patch.object(xh, "_open_digsite", no_open), \
                mock.patch.object(fast, "_active_device", lambda: game.active), \
                mock.patch("features.ui_nav.back_to_mine", lambda *a, **k: "mine"):
            return xh.session(lambda: screen, None, None, game.logs.append, minutes=5, navigate=False,
                              now=lambda: game.t,
                              watch=lambda out, why: fast.watch(out, why, game.tap, game.logs.append,
                                                                open_stream=game.stream, now=lambda: game.t), **kw)

    def test_it_taps_where_it_is_and_leaving_leaves_the_screen_alone(self):
        game = Game((0.3, FOUR), (3.0, OTHER))
        out = self.session(game, FOUR)
        self.assertEqual((out["ended"], out["ended_on"]), (xh.LEFT, xh.LEFT_ALONE))
        self.assertGreaterEqual(out["taps"], 4)

    def test_off_the_digsite_it_does_nothing(self):
        for screen in (OTHER, None):
            game = Game((0.3, FOUR))
            out = self.session(game, screen)
            self.assertEqual((out["ended"], out["ended_on"], out["taps"]), (xh.NOT_SHOWING, xh.LEFT_ALONE, 0))
            self.assertEqual(game.taps, [])

    def test_a_pause_leaves_the_screen_alone_and_the_time_limit_goes_back_to_the_mine(self):
        game = Game((0.3, FOUR))
        with mock.patch.object(xh.state, "automation_paused", True, create=True):
            self.assertEqual(self.session(game, FOUR)["ended_on"], xh.LEFT_ALONE)
        game = Game((400.0, CLEAR))
        out = self.session(game, CLEAR)
        self.assertEqual((out["ended"], out["ended_on"]), ("the time was up", "mine"))

    def test_the_watcher_sees_a_digsite_nobody_is_working_on(self):
        class Frame:
            def __init__(self, img):
                self.img = img
        lock = mock.Mock()
        with mock.patch.object(xh.state, "ingame_action_lock", lock), \
                mock.patch.object(tapper, "input_method", return_value="grpc") as method:
            lock.holder.return_value = None
            self.assertIn("Digsite", fast.detect(Frame(FOUR)))
            self.assertIn("Digsite", fast.detect(Frame(CLEAR)))
            for seen in (Frame(OTHER), Frame(None), None):
                self.assertIsNone(fast.detect(seen))
            lock.holder.return_value = ("a workflow", 0.0)     # the bot's own visit, or this mode running
            self.assertIsNone(fast.detect(Frame(FOUR)))
            lock.holder.return_value = None
            method.return_value = "adb"
            self.assertIsNone(fast.detect(Frame(FOUR)))


def encoded(value, timestamp=1234):
    fmt = eg._field_varint(1, 2) + eg._field_varint(3, 900) + eg._field_varint(4, 1600)
    return (eg._field_bytes(1, fmt) + eg._field_bytes(4, bytes([value]) * (900 * 1600 * 3))
            + eg._field_varint(6, timestamp))


class StreamTests(unittest.TestCase):
    """ScreenshotStream over a fake channel whose frames the test releases."""

    def setUp(self):
        test = self
        self.more, self.frames, self.cancelled, self.channels = threading.Condition(), [], False, []

        class Call:
            def __iter__(self):
                while True:
                    with test.more:
                        test.more.wait_for(lambda: test.frames or test.cancelled, 5)
                        if test.cancelled:
                            raise RuntimeError("CANCELLED")
                        item = test.frames.pop(0)
                    if item is None:
                        return
                    yield item

            def cancel(self):
                with test.more:
                    test.cancelled = True
                    test.more.notify_all()

        class Channel:
            def unary_stream(self, path):
                test.path = path
                return lambda request, metadata=(): Call()

            def close(self):
                pass

        class Grpc:
            RpcError = RuntimeError

            def insecure_channel(self, address, options=()):
                test.channels.append((address, dict(options)))
                return Channel()
        patch = mock.patch.object(eg, "_blocked", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = eg.Client(eg.Endpoint("emulator-5554", 8554, "t", "obelisk", "test"), Grpc())

    def push(self, *items):
        with self.more:
            self.frames.extend(items)
            self.more.notify_all()

    def wait_count(self, stream, n):
        end = time.time() + 5
        while (stream._newest or (0,))[0] < n and time.time() < end:
            time.sleep(0.002)

    def test_only_the_newest_frame_is_handed_out(self):
        with self.client.screenshot_stream() as stream:
            self.assertEqual(stream.device, "emulator-5554")
            self.assertIsNone(stream.next(timeout=0.01))
            self.push(encoded(1), encoded(2), encoded(3, timestamp=5_000_000))
            self.wait_count(stream, 3)
            n, img, ts = stream.next(after=0, timeout=1)
            self.assertEqual((n, int(img[0, 0, 0]), ts), (3, 3, 5.0))
            self.assertIsNone(stream.next(after=3, timeout=0.01))
        self.assertTrue(self.cancelled)
        self.assertIsNone(stream.error)              # our own cancel is not an error
        self.assertFalse(stream._thread.is_alive())
        self.assertTrue(self.path.endswith("EmulatorController/streamScreenshot"))
        self.assertEqual(self.channels[-1][0], "127.0.0.1:8554")
        self.assertEqual(self.channels[-1][1]["grpc.use_local_subchannel_pool"], 1)

    def test_an_empty_frame_has_no_image_and_the_end_of_the_stream_is_told(self):
        with self.client.screenshot_stream() as stream:
            self.push(eg._field_varint(6, 1))
            self.assertIsNone(stream.next(timeout=1)[1])
            self.push(None)
            self.assertIsNone(stream.next(after=1, timeout=5))
            self.assertIn("ended", stream.error)

    def test_no_device_opens_nothing(self):
        eg._blocked.return_value = True
        before = len(self.channels)
        with self.assertRaises(RuntimeError), self.client.screenshot_stream():
            pass
        self.assertEqual(len(self.channels), before)


class WiringTests(unittest.TestCase):
    def setUp(self):
        from features import workflows
        self.w = workflows
        self.logs, self.queued = [], []
        for name, value in (("_game_io", lambda: (None, None, None)), ("_note_hit", lambda m: None),
                            ("_log_step", lambda m, wf=None: self.logs.append(m)),
                            ("queue_run", lambda slug, **k: self.queued.append(slug))):
            patch = mock.patch.object(workflows, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_step(self, method="grpc", paused=False, origin="manual", **out):
        out = {"taps": 1, "seconds": 3.0, "ended": "the screen left the Digsite", "ended_on": "mine",
               "resumable": False, **out}
        with mock.patch.object(tapper, "input_method", return_value=method), \
                mock.patch.object(self.w.state, "automation_paused", paused, create=True), \
                mock.patch.object(self.w, "_current_run_origin", lambda slug, fallback="feature": origin), \
                mock.patch.object(self.w, "take_lock") as self.take_lock, \
                mock.patch.object(xh, "session", return_value=out) as session:
            return self.w._step_arch_crosshairs_fast({"minutes": 15}, {}), session

    def test_it_never_steps_aside_and_never_resumes(self):
        for ended in ("the screen left the Digsite", "no fresh frame", "the time was up"):
            ok, session = self.run_step(ended=ended, resumable=ended in xh.RESUMABLE)
            self.assertTrue(ok)
            self.assertEqual(self.queued, [])
        for reason_to_yield in ("yield_when", "prestige_due"):
            self.assertNotIn(reason_to_yield, session.call_args.kwargs)
        self.assertIsNotNone(session.call_args.kwargs["watch"])

    def test_without_grpc_input_or_while_paused_it_never_leaves_the_mine(self):
        for kw, word in (({"method": "adb"}, "gRPC"), ({"paused": True}, "paused")):
            ok, session = self.run_step(**kw)
            self.assertFalse(ok)
            session.assert_not_called()
            self.assertIn(word, self.logs[-1])

    def test_ending_in_a_menu_is_a_failure(self):
        self.assertFalse(self.run_step(ended_on="main_menu")[0])

    def test_a_watcher_run_takes_the_lock_first_and_does_not_navigate(self):
        ok, session = self.run_step(origin="watcher", ended_on=xh.LEFT_ALONE)
        self.assertTrue(ok)
        self.assertFalse(session.call_args.kwargs["navigate"])
        self.take_lock.assert_called_once_with()
        ok, session = self.run_step()
        self.assertTrue(session.call_args.kwargs["navigate"])
        self.take_lock.assert_not_called()

    def test_the_shipped_workflow_is_valid_on_demand_and_restored(self):
        import config.config_workflows as cw
        from config.validation import validate_workflows
        wf = cw._DEFAULT_WORKFLOWS["arch_crosshairs_fast"]
        validate_workflows({"arch_crosshairs_fast": wf})
        self.assertEqual([t["watcher"] for t in wf["triggers"]], ["digsite_open"])
        self.assertFalse(wf["enabled_default"])                 # Auto is the owner's switch
        self.assertIn("arch_crosshairs_fast", cw.RESTORED_WORKFLOWS)
        self.assertIn("arch_crosshairs_fast", self.w._STEP_EXECUTORS)

    def test_the_tap_gap_reaches_the_pacing(self):
        sent, gaps = [], []
        self.addCleanup(tapper.set_input_sink, None)
        tapper.set_input_sink(lambda kind, args: sent.append(args))
        with mock.patch.object(tapper, "_pace", gaps.append), \
                mock.patch.object(tapper, "input_method", return_value="grpc"):
            self.assertTrue(tapper.tap(10, 20, jitter=0, hold_ms=25, gap_ms=25))
            self.assertTrue(tapper.tap(10, 20, jitter=0))
        self.assertEqual(sent[0], ("swipe", 10, 20, 10, 20, 25))
        self.assertEqual(gaps, [25, None])


if __name__ == "__main__":
    unittest.main()
