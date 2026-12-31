"""features/stars.py: the rolling three-frame check finds exactly what the
burst detector finds on the labelled sets, tracks a star across sets (one
tap, a retap only after RETAP_S), and taps passively from the frame loop."""
import contextlib
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
from flask import Flask

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools"), os.path.join(ROOT, "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import config.app_state as state  # noqa: E402
import config.settings as s  # noqa: E402
import eval_catcher  # noqa: E402
from config import registry, validation  # noqa: E402
from config.user_overrides import apply_overrides_to_settings, normalize_user_settings  # noqa: E402
from core.frames import Frame  # noqa: E402
from features import catcher, stars  # noqa: E402
from test_founders import load_module  # noqa: E402

DT = 0.43
GOLD = tuple(int(c) for c in cv2.cvtColor(np.uint8([[[28, 200, 240]]]), cv2.COLOR_HSV2BGR)[0, 0])


def frame(stars_=(), static=()):
    """Dark 900x1600 frame with gold discs (radius 32, ~3200 px: star-sized)."""
    img = np.full((1600, 900, 3), 40, np.uint8)
    for x, y in list(stars_) + list(static):
        cv2.circle(img, (int(x), int(y)), 32, GOLD, -1)
    return img


def moving(i, start=(300.0, 400.0), v=(100.0, 40.0)):
    return start[0] + v[0] * i * DT, start[1] + v[1] * i * DT


def fr(img, before, ts, on_mine=True):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return Frame(img, gray, on_mine, before, ts)


class DatasetTest(unittest.TestCase):
    """The stream must reproduce the burst detector set by set (same
    targets), so the labelled score (43/43, no false hit) carries over."""

    @classmethod
    def setUpClass(cls):
        cls.sets = eval_catcher.load()

    def test_stream_matches_the_burst_detector_on_every_labelled_set(self):
        for name, st in self.sets.items():
            stream = stars.Stream()
            for img, t in zip(st["frames"], st["times"]):
                r = stream.push(fr(img, t - 0.17, t), now=t, lead=0.0)
            got = [(t["x"], t["y"]) for t in r["targets"] if t.get("kind") != "super"] if r["on_mine"] else []
            self.assertEqual(got, eval_catcher.detect(st, catcher.STAR), name)
            supers = [(t["x"], t["y"]) for t in r["targets"] if t.get("kind") == "super"] if r["on_mine"] else []
            # owner 2026-12-06: the stream also taps super stars; the only labelled one is super_120411
            self.assertEqual(bool(supers), name == "super_120411", (name, supers))

    def test_detail_keeps_the_plain_aim_points(self):
        st = next(st for st in self.sets.values() if st["stars"])
        kw = dict(lead=0.2, exclude=catcher.STAR_EXCLUDE, times=st["times"])
        plain = catcher.moving_targets(st["frames"], catcher.STAR, **kw)
        detail = catcher.moving_targets(st["frames"], catcher.STAR, detail=True, **kw)
        self.assertEqual(plain, [(d["x"], d["y"]) for d in detail])
        self.assertTrue(all({"vx", "vy", "px", "py", "area"} <= set(d) for d in detail))


class TrackingTest(unittest.TestCase):
    def push_all(self, stream, frames, tap=True):
        results = []
        for i, img in enumerate(frames):
            r = stream.push(fr(img, i * DT - 0.17, i * DT), now=i * DT)
            if tap:
                for track, _t, _k in r["taps"]:
                    stream.tapped(track, i * DT)
            results.append(r)
        return results

    def test_one_track_one_tap_then_a_retap_after_retap_s(self):
        stream = stars.Stream()
        rs = self.push_all(stream, [frame([moving(i)]) for i in range(7)])
        kinds = [[k for _tr, _t, k in r["taps"]] for r in rs]
        self.assertEqual(kinds[:2], [[], []])          # filling the buffer
        self.assertEqual(kinds[2], ["first"])
        self.assertEqual(kinds[3:5], [[], []])        # 0.43 / 0.86 s after the tap
        self.assertEqual(kinds[5], ["retap"])         # 1.29 s >= RETAP_S
        self.assertEqual(stream.next_id, 2, "one star, one track")
        t = rs[2]["targets"][0]
        self.assertAlmostEqual(t["vx"], 100.0, delta=8)
        self.assertAlmostEqual(t["vy"], 40.0, delta=8)
        self.assertGreater(t["x"], t["px"])           # aimed ahead along the motion

    def test_retaps_stop_at_max_taps(self):
        stream = stars.Stream()
        rs = self.push_all(stream, [frame([moving(i, start=(200.0, 300.0), v=(60.0, 30.0))]) for i in range(16)])
        taps = sum(len(r["taps"]) for r in rs)
        self.assertEqual(taps, stars.MAX_TAPS)

    def test_untapped_track_asks_again(self):
        """A skipped tap (other input) is not counted, so the next set asks again."""
        stream = stars.Stream()
        rs = self.push_all(stream, [frame([moving(i)]) for i in range(5)], tap=False)
        self.assertEqual([[k for _tr, _t, k in r["taps"]] for r in rs[2:]], [["first"]] * 3)

    def test_static_gold_is_never_a_target_and_tracks_end(self):
        stream = stars.Stream()
        frames = [frame([moving(i)], static=[(600, 800)]) for i in range(4)] + [frame(static=[(600, 800)])] * 5
        rs = self.push_all(stream, frames)
        for r in rs:
            for t in r["targets"]:
                self.assertGreater(abs(t["px"] - 600) + abs(t["py"] - 800), 100)
        ended = [tr for r in rs for tr in r["ended"]]
        self.assertEqual([tr.id for tr in ended], [1])
        self.assertEqual(ended[0].taps, 1)

    def test_leaving_the_mine_clears_the_buffer_and_ends_tracks(self):
        stream = stars.Stream()
        self.push_all(stream, [frame([moving(i)]) for i in range(3)])
        self.assertEqual(len(stream.tracks), 1)
        r = stream.push(fr(frame(), 1.5, 1.6, on_mine=False))
        self.assertFalse(r["on_mine"])
        self.assertEqual(len(r["ended"]), 1)
        self.assertEqual(len(stream.frames), 0)

class StepTest(unittest.TestCase):
    """The frame-loop consumer: frames from features.watch_loop.py feed
    features.stars._on_frame, which taps once per star with the triggering
    frame's capture time (owner 2026-12-15: workflow input before that frame
    does not suppress the tap)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(s, "TEMP_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        from features import drone_pause
        for name, value in (("star_catcher_enabled", True), ("automation_paused", False),
                            ("emulator_restarting", False), ("game_running", True)):
            p = patch.object(state, name, value)
            p.start()
            self.addCleanup(p.stop)
        for target, name, value in ((stars, "_status", lambda text: setattr(state, "star_catcher_status", text)),
                                    (drone_pause, "_last_mode", "off")):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_steps(self, host, n, tap=None):
        clock = iter(range(n))

        def screen():
            i = next(clock)
            return frame([moving(i)]), i * DT - 0.17, i * DT

        ctx = (patch.object(stars, "passive_tap",
                            lambda x, y, since, settle_s=None, jitter=0: tap(x, y, since))
               if tap is not None else contextlib.nullcontext())
        with ctx:
            for _ in range(n):
                img, before, ts = screen()
                stars._on_frame(host, fr(img, before, ts))

    def test_live_taps_once_with_the_triggering_frame_time(self):
        taps = []
        host = stars._Host()
        self.run_steps(host, 4, tap=lambda x, y, since: taps.append(since) or "tapped")
        self.assertEqual(len(taps), 1)
        self.assertAlmostEqual(taps[0], 2 * DT - 0.17)

    def test_a_full_set_is_remembered_for_the_catcher(self):
        host = stars._Host()
        with patch.object(catcher, "_remember") as remember:
            self.run_steps(host, 4, tap=lambda *a: "tapped")
        self.assertGreaterEqual(remember.call_count, 1)
        frames_arg, times_arg = remember.call_args.args
        self.assertEqual(len(frames_arg), 3)
        self.assertEqual(len(times_arg), 3)
        self.assertTrue(all(img.ndim == 3 for img in frames_arg))

    def test_clear_last_forgets_the_set_but_not_the_rainbow_time(self):
        with patch.object(catcher, "_last", object()), \
                patch.object(catcher, "_rainbow_since", 123.0), \
                patch.object(catcher, "_rainbow_reported", True):
            catcher.clear_last()
            self.assertIsNone(catcher._last)
            self.assertEqual(catcher._rainbow_since, 123.0)
            self.assertTrue(catcher._rainbow_reported)

    def test_no_full_set_and_reset_clear_the_set_but_not_the_rainbow_time(self):
        host = stars._Host()
        with patch.object(catcher, "_last", object()), \
                patch.object(catcher, "_rainbow_since", 123.0):
            self.run_steps(host, 1, tap=lambda *a: "tapped")
            self.assertIsNone(catcher._last)
            self.assertEqual(catcher._rainbow_since, 123.0)
        with patch.object(catcher, "_last", object()), \
                patch.object(catcher, "_rainbow_since", 123.0), \
                patch.object(stars, "_end_tracks"):
            stars._reset(host, "test")
            self.assertIsNone(catcher._last)
            self.assertEqual(catcher._rainbow_since, 123.0)

    def test_check_resets_and_re_raises_an_error_for_the_watch_list(self):
        host = stars._Host()
        with patch.object(stars, "_host", host), \
                patch.object(stars, "_on_frame", side_effect=RuntimeError("boom")), \
                patch.object(stars, "_reset") as reset, \
                patch.object(stars, "bot_log") as log:
            with self.assertRaises(RuntimeError):
                stars.check(fr(frame(), 1.0, 1.1))
        reset.assert_called_once_with(host, "stream error")
        self.assertIn("RuntimeError: boom", log.call_args.args[0])

    def test_starburst_buff_skips_star_logic(self):
        """Owner 2026-12-18: while the Starburst drone buff runs, no star
        detection or taps; the frame loop still feeds the other watchers."""
        from features import buff_zone
        taps = []
        host = stars._Host()
        with patch.object(buff_zone, "skip_stars", return_value=True), \
             patch.object(stars.catcher, "star_targets") as targets:
            self.run_steps(host, 6, tap=lambda *a: taps.append(a) or "tapped")
        self.assertEqual(taps, [])
        targets.assert_not_called()
        self.assertEqual(len(host.stream.frames), 0)
        # Buff gone: the star logic is back.
        self.run_steps(host, 4, tap=lambda *a: taps.append(a) or "tapped")
        self.assertEqual(len(taps), 1)

    def test_off_the_mine_skips_star_code_but_keeps_the_audit(self):
        """Six moving frames off the mine would tap if star code ran on an
        on_mine=True frame; no tap, no colour mask, and the audit stays."""
        host = stars._Host()
        host.audits = [{"t_done": 0.0}]                   # a pending tap check
        with patch.object(stars, "passive_tap") as tap, \
             patch.object(stars, "_audit_check") as audit, \
             patch.object(stars.catcher, "_colour_mask") as mask:
            for i in range(6):
                stars._on_frame(host, fr(frame([moving(i)]), i * DT - 0.17, i * DT, on_mine=False))
        audit.assert_not_called()
        mask.assert_not_called()
        tap.assert_not_called()
        self.assertEqual(len(host.audits), 1)              # kept for the next mine frame

    def test_live_skipped_tap_is_tried_on_the_next_set(self):
        results = iter(["skipped", "tapped"])
        taps = []
        host = stars._Host()
        self.run_steps(host, 5, tap=lambda x, y, since: taps.append(since) or next(results, "tapped"))
        self.assertEqual(len(taps), 2)
        self.assertAlmostEqual(taps[1], 3 * DT - 0.17)

    def test_blocked_states_skip_star_code(self):
        for attr, value, expected in (("star_catcher_enabled", False, "off"),
                                      ("automation_paused", True, "paused"),
                                      ("emulator_restarting", True, "emulator restarting"),
                                      ("game_running", False, "game not running")):
            with self.subTest(attr=attr), \
                    patch.object(state, attr, value), \
                    patch.object(stars, "passive_tap") as tap:
                host = stars._Host()
                stars._on_frame(host, fr(frame([moving(0)]), time.time(), time.time()))
                self.assertEqual(state.star_catcher_status, expected)
                tap.assert_not_called()

    def _passive_taps(self, last_input_ts):
        """Run the real passive_tap (sink instead of a device) with the last
        workflow input at `last_input_ts`; returns the taps that went out."""
        from core import tapper
        sent = []
        with patch.object(tapper, "_input_sink", lambda kind, xy: sent.append(xy)), \
                patch.object(tapper, "_last_active_input_ts", last_input_ts), \
                patch.object(stars, "_audit_tap", lambda *a, **k: None):
            self.run_steps(stars._Host(), 3, tap=None)
        return sent

    def test_workflow_input_before_the_frame_does_not_suppress_the_tap(self):
        # The triggering frame (i=2) starts capturing at 2*DT - 0.17; a workflow
        # touch 0.2 s earlier (inside the old 0.6 s settle, after the oldest frame).
        self.assertEqual(len(self._passive_taps(2 * DT - 0.17 - 0.2)), 1)

    def test_input_after_the_frame_still_skips_the_tap(self):
        self.assertEqual(self._passive_taps(2 * DT - 0.17 + 0.01), [])
        self.assertEqual(self._passive_taps(2 * DT - 0.17 - stars.TAP_SETTLE_S + 0.01), [])

    def test_toggle_flips_the_state(self):
        with patch.object(state, "star_catcher_enabled", False):
            self.assertTrue(stars.toggle())
            self.assertTrue(state.star_catcher_enabled)
            self.assertFalse(stars.toggle())


class TapAuditTest(unittest.TestCase):
    """Owner 2026-12-15: log the landing time and whether the star is still there."""

    class _Track:
        id = 7

    def _host(self):
        return type("H", (), {"audits": []})()

    def _run(self, after_stars, dt=0.4):
        host = self._host()
        logs = []
        with patch.object(stars, "bot_log", lambda m, *a, **k: logs.append(m)), \
                patch.object(catcher, "_save_set", lambda prefix, frames, keep=None: "tap_x" if len(frames) == 2 else ""):
            stars._audit_tap(host, self._Track(), {"x": 300, "y": 400}, "first",
                             frame([(300, 400)]), 100.0, 100.12, 100.2, "tapped")
            stars._audit_check(host, frame(after_stars), 100.2 + dt)
        return host, logs

    def test_logs_the_landing_time_after_the_trigger_frame(self):
        _host, logs = self._run([])
        self.assertIn("sent +0.120s", logs[0])
        self.assertIn("returned +0.200s", logs[0])

    def test_a_star_near_the_tap_is_still_there(self):
        host, logs = self._run([(310, 410)])
        self.assertIn("STILL there", logs[-1])
        self.assertEqual(host.audits, [])

    def test_catch_debris_is_not_a_star(self):
        # The particles of a caught star: small gold bits around the tapped point
        # (saturn 2026-12-15: read as "STILL there" in 282 of 728 checks).
        img = frame()
        for dx, dy in ((-40, -10), (-15, 30), (20, -35), (35, 15), (0, 0)):
            cv2.circle(img, (300 + dx, 400 + dy), 9, GOLD, -1)
        host = self._host()
        logs = []
        with patch.object(stars, "bot_log", lambda m, *a, **k: logs.append(m)), \
                patch.object(catcher, "_save_set", lambda prefix, frames, keep=None: "tap_x"):
            stars._audit_tap(host, self._Track(), {"x": 300, "y": 400}, "first",
                             frame([(300, 400)]), 100.0, 100.12, 100.2, "tapped")
            stars._audit_check(host, img, 100.6)
        self.assertIn("star gone", logs[-1])

    def _run_moving(self, after_stars):
        """A star at (300, 400) moving (100, 0) px/s, aimed 0.07 s ahead; the
        check frame is 0.6 s after the trigger frame."""
        host = self._host()
        logs = []
        target = {"x": 307, "y": 400, "px": 300, "py": 400, "vx": 100.0, "vy": 0.0}
        with patch.object(stars, "bot_log", lambda m, *a, **k: logs.append(m)), \
                patch.object(catcher, "_save_set", lambda prefix, frames, keep=None: "tap_x"):
            stars._audit_tap(host, self._Track(), target, "first",
                             frame([(300, 400)]), 100.0, 100.12, 100.2, "tapped")
            stars._audit_check(host, frame(after_stars), 100.6)
        return logs

    def test_the_star_further_along_its_path_is_still_there(self):
        logs = self._run_moving([(362, 402)])
        self.assertIn("STILL there", logs[-1])
        self.assertIn("expected at (360, 400)", logs[-1])

    def test_another_star_beside_the_tap_is_not_the_tapped_star(self):
        logs = self._run_moving([(300, 470)])      # 70 px below the tap, 92 px off the path
        self.assertIn("star gone", logs[-1])

    def test_no_star_means_gone(self):
        _host, logs = self._run([])
        self.assertIn("star gone", logs[-1])

    def test_a_frame_too_soon_keeps_the_audit_pending(self):
        host, _logs = self._run([], dt=0.05)
        self.assertEqual(len(host.audits), 1)

    def test_a_skipped_tap_is_logged_but_not_audited(self):
        host = self._host()
        with patch.object(stars, "bot_log", lambda *a, **k: None):
            stars._audit_tap(host, self._Track(), {"x": 1, "y": 2}, "first",
                             frame(), 1.0, 1.1, 1.2, "skipped")
        self.assertEqual(host.audits, [])

    def test_no_after_frame_closes_the_audit(self):
        host, logs = self._run([], dt=5.0)
        self.assertIn("no frame", logs[-1])
        self.assertEqual(host.audits, [])


class PassiveTapTests(unittest.TestCase):
    def setUp(self):
        adb_stub = types.ModuleType("core.adb_helper")
        adb_stub.adb = Mock()
        with patch.dict(sys.modules, {"core.adb_helper": adb_stub}):
            self.tapper = load_module("isolated_tapper_passive", "core/tapper.py")
        self.tapper.s = types.SimpleNamespace(TAP_JITTER_PX=0, TAP_HOLD_MS=100,
                                              TAP_HUMANIZE_ENABLED=False, TAP_HOLD_VARIANCE_PCT=0)
        self.adb = adb_stub.adb

    def test_taps_when_no_other_input_since_the_frames(self):
        self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=time.time(), jitter=0), "tapped")
        self.adb.assert_called_once_with("shell", "input", "swipe", "300", "400", "300", "400", "100")

    def test_skips_after_active_input_within_settle_window(self):
        self.tapper.send_input("tap", 1, 2)
        since = time.time() + 0.3   # frames started 0.3 s after the tap: inside a 0.6 s settle window
        self.adb.reset_mock()
        self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=since, settle_s=0.6), "skipped")
        self.adb.assert_not_called()
        self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=since + 1.0, settle_s=0.6), "tapped")

    def test_passive_taps_do_not_count_as_active_input(self):
        since = time.time()
        for _ in range(3):
            self.assertEqual(self.tapper.passive_tap(300, 400, since_ts=since, settle_s=0.0), "tapped")
        self.assertEqual(self.tapper.last_active_input_ts(), 0.0)

    def test_failed_active_input_still_counts_and_failed_passive_reports(self):
        self.adb.side_effect = RuntimeError("adb down")
        self.assertFalse(self.tapper.tap(1, 2))
        self.assertGreater(self.tapper.last_active_input_ts(), 0.0)
        self.assertEqual(self.tapper.passive_tap(5, 6, since_ts=time.time() + 5), "failed")

    def test_never_overlaps_a_running_input_and_drops_the_stale_aim(self):
        spans = []
        entered = threading.Event()

        def slow_adb(*args):
            start = time.time()
            if "999" in args:   # a 200 ms hold from a workflow
                entered.set()
                time.sleep(0.2)
            spans.append((start, time.time(), args))

        self.adb.side_effect = slow_adb
        since = time.time()
        hold = threading.Thread(target=self.tapper.send_input, args=("swipe", 999, 999, 999, 999, 200))
        hold.start()
        self.assertTrue(entered.wait(1.0), "the hold did not reach adb")
        result = self.tapper.passive_tap(300, 400, since_ts=since, settle_s=0.0)
        hold.join()
        self.assertEqual(result, "skipped")   # the hold may have changed the screen
        self.assertEqual(len(spans), 1)

    def test_tap_and_scroll_share_the_gate(self):
        for path in ("core/scroll.py", "features/workflows.py"):
            source = (Path(ROOT) / path).read_text(encoding="utf-8")
            self.assertNotIn('adb("shell", "input"', source, path)
        # The engine's own swipes went with the hold_and_wiggle step (S7): its
        # taps and scrolls go through core.tapper and core.scroll.
        self.assertIn("send_input(", (Path(ROOT) / "core/scroll.py").read_text(encoding="utf-8"))


class CatcherObserveTests(unittest.TestCase):
    def test_since_is_before_the_first_capture(self):
        frames = iter([np.zeros((1600, 900, 3), np.uint8)] * 6)
        with patch.object(catcher, "star_targets", return_value=[(300, 400)]), \
                patch.object(catcher, "burst_on_mine", return_value=True):   # blank frames have no HUD
            before = time.time()
            targets, since = catcher.observe(lambda: next(frames), lambda _s: None, catcher.STAR)
            self.assertEqual(targets, [(300, 400)])
            self.assertTrue(before <= since <= time.time())

    def test_failed_capture_returns_no_targets(self):
        self.assertEqual(catcher.observe(lambda: None, lambda _s: None, catcher.STAR), ([], None))

    def test_hud_buttons_in_the_field_are_excluded(self):
        self.assertLessEqual(catcher.STAR["field"][3], 1060)
        # bomb cauldron icon, the top of the Auto toggle and the tab row, the ore counters
        for x, y in ((120, 1015), (120, 1055), (490, 1050), (800, 150)):
            with self.subTest(point=(x, y)):
                self.assertTrue(any(x1 <= x <= x2 and y1 <= y <= y2
                                    for x1, y1, x2, y2 in catcher.STAR_EXCLUDE))


class SettingTest(unittest.TestCase):
    def test_stars_has_no_old_watcher_entrypoints(self):
        self.assertFalse(hasattr(stars, "on_frame"))
        self.assertFalse(hasattr(stars, "register_watchers"))

    def test_removed_settings_are_gone(self):
        self.assertFalse(any(r.key == "STAR_STREAM_MODE" for r in registry.SETTINGS))
        self.assertFalse(hasattr(s, "STAR_STREAM_MODE"))
        self.assertFalse(any(r.key == "STAR_CATCHER_SETTLE_S" for r in registry.SETTINGS))
        self.assertFalse(hasattr(s, "STAR_CATCHER_SETTLE_S"))
        self.assertFalse(any(r.key == "STAR_CATCHER_INTERVAL_S" for r in registry.SETTINGS))
        self.assertFalse(hasattr(s, "STAR_CATCHER_INTERVAL_S"))
        with self.assertRaises(ValueError):
            validation.validate_settings({"star_stream": {"STAR_STREAM_MODE": "on"}})
        with self.assertRaises(ValueError):
            validation.validate_settings({"star_catcher": {"STAR_CATCHER_SETTLE_S": 0.5}})
        with self.assertRaises(ValueError):
            validation.validate_settings({"star_catcher": {"STAR_CATCHER_INTERVAL_S": 3.0}})
        self.assertEqual(registry.schema()["star_stream"]["fields"][0]["key"], "STAR_CATCH_LEAD_MS")

    def test_catch_lead_is_a_live_registry_int_read_at_call_time(self):
        row = next(r for r in registry.SETTINGS if r.key == "STAR_CATCH_LEAD_MS")
        self.assertEqual((row.section, row.default, row.kind, row.min, row.max),
                         ("star_stream", 200, "int", 0, 1000))
        self.assertIn("STAR_CATCH_LEAD_MS", registry.LIVE_KEYS)
        with patch.object(s, "STAR_CATCH_LEAD_MS", 200, create=True):    # not the local value
            self.assertEqual(catcher.lead_s(), 0.2)
        with patch.object(s, "STAR_CATCH_LEAD_MS", 40, create=True):
            self.assertAlmostEqual(catcher.lead_s(), 0.04)
        with self.assertRaises(ValueError):
            validation.validate_settings({"star_stream": {"STAR_CATCH_LEAD_MS": 5000}})

    def test_invalid_values_rejected(self):
        for section, key, value in (("startup_defaults", "STAR_CATCHER_ENABLED", 1),):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                normalize_user_settings({section: {key: value}})

    def test_api_save_read_and_runtime_application(self):
        api = load_module("star_config_api", "web/config_api.py")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / "config").mkdir()
            with patch.object(api, "BASE_DIR", root), patch.object(api, "_push_log"):
                client = app.test_client()
                defaults = client.get("/api/config/settings").json
                self.assertNotIn("star_catcher", defaults)
                self.assertTrue(defaults["startup_defaults"]["STAR_CATCHER_ENABLED"])
                response = client.post("/api/config/settings/patch", json={
                    "startup_defaults": {"STAR_CATCHER_ENABLED": False}})
                self.assertEqual(response.status_code, 200, response.json)
                self.assertEqual(response.json["restart"], ["STAR_CATCHER_ENABLED"])
                body = client.get("/api/config/settings").json
                self.assertFalse(body["startup_defaults"]["STAR_CATCHER_ENABLED"])
        runtime = {}
        apply_overrides_to_settings(runtime, {"startup_defaults": {"STAR_CATCHER_ENABLED": False}})
        self.assertEqual(runtime, {"STAR_CATCHER_ENABLED": False})


class SharedHitRecordTest(unittest.TestCase):
    def test_taps_are_recorded_in_the_shared_hit_record(self):
        fake = types.ModuleType("features.workflows")
        fake.STAR_HIT_SAVE_INTERVAL_S = 5.0
        calls = []
        fake.record_watch_hit = lambda name, **kw: calls.append((name, kw)) or True
        import features
        with patch.dict(sys.modules, {"features.workflows": fake}), \
                patch.object(features, "workflows", fake, create=True), \
                patch.object(state, "star_catcher_taps", 5), \
                patch.object(state, "star_catcher_skipped", 0), \
                patch.object(stars, "passive_tap", return_value="tapped"), \
                patch.object(stars, "_log"):
            self.assertEqual(stars._tap([(1, 2), (3, 4)], 1.0, 0.1), (2, 0))
            self.assertEqual(stars._tap([(1, 2)], 1.0, 0.1), (1, 0))
            self.assertEqual(stars._tap([(1, 2)], 1.0, 0.1), (1, 0))
            self.assertEqual(state.star_catcher_taps, 9)
        self.assertEqual(calls, [
            ("star_catcher", {"count": 2, "reason": "tapped 2 stars", "min_interval_s": 5.0}),
            ("star_catcher", {"count": 1, "reason": "tapped 1 star", "min_interval_s": 5.0}),
            ("star_catcher", {"count": 1, "reason": "tapped 1 star", "min_interval_s": 5.0}),
        ])


class CatchOutcomeTest(unittest.TestCase):
    """Automator 2026-12-13: a real catch metric for re-fitting the lead."""

    def setUp(self):
        patcher = patch.object(s, "STAR_CATCH_LEAD_MS", 200, create=True)   # not the local value
        patcher.start()
        self.addCleanup(patcher.stop)
        stars._catch_counts.clear()
        stars._catch_summary_ts = 0.0
        self.logs = []
        patcher = patch.object(stars, "bot_log", lambda msg, level="TXT": self.logs.append(msg))
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def track(tid, sightings, tap_at=None, taps=1):
        tr = stars.Track(tid, sightings[0], {"px": 100, "py": 200, "vx": 0, "vy": 0})
        for ts in sightings[1:]:
            tr.add(ts, {"px": 100, "py": 200, "vx": 0, "vy": 0})
        if tap_at is not None:
            for _ in range(taps):
                stars.Stream.tapped(tr, tap_at)
        return tr

    def test_gone_after_the_tap_is_caught_and_seen_again_is_missed(self):
        caught = self.track(1, [10.0], tap_at=10.1)
        missed = self.track(2, [10.0, 10.5], tap_at=10.1)
        untapped = self.track(3, [10.0])
        self.assertEqual([t.outcome() for t in (caught, missed, untapped)], ["caught", "missed", "untapped"])
        self.assertEqual(caught.summary()["outcome"], "caught")

    def test_a_cut_track_has_no_outcome(self):
        stars._end_tracks([self.track(5, [10.0], tap_at=10.1)], natural=False)
        self.assertIn("1 tap(s), cut", self.logs[-1])
        self.assertIn("cut", self.logs[-1])
        self.assertEqual(sum(stars._catch_counts.values()), 1)

    def test_an_off_mine_frame_cuts_a_tapped_track(self):
        stream = stars.Stream()
        tr = self.track(6, [10.0], tap_at=10.1)
        stream.tracks.append(tr)
        r = stream.push(fr(frame(), 11.0, 11.0, on_mine=False))
        self.assertFalse(r["on_mine"])
        self.assertEqual(r["ended"], [tr])
        stars._end_tracks(r["ended"], natural=r.get("on_mine", True))
        self.assertIn("1 tap(s), cut", self.logs[-1])
        self.assertEqual(stars._catch_counts["caught"], 0)

    def test_counts_and_the_five_minute_summary(self):
        with patch.object(stars.time, "time", return_value=1000.0):
            stars._end_tracks([self.track(1, [10.0], tap_at=10.1)])
        self.assertIn("1 tap(s), caught", self.logs[-1])
        with patch.object(stars.time, "time", return_value=1100.0):
            stars._end_tracks([self.track(2, [10.0, 10.5], tap_at=10.1),
                               self.track(3, [10.0], tap_at=10.1, taps=2)])
            stars._end_tracks([self.track(4, [10.0], tap_at=10.1)], natural=False)
        self.assertIn("1 tap(s), cut", self.logs[-1])
        self.assertFalse(any("catches (" in m for m in self.logs))
        with patch.object(stars.time, "time", return_value=1300.0):
            stars._end_tracks([])
        summary = self.logs[-1]
        self.assertIn("3 tapped tracks judged, 2 caught (1 on the first tap), 1 missed, 1 cut", summary)
        self.assertIn("catch rate 67%; lead 200 ms", summary)
        self.assertEqual(sum(stars._catch_counts.values()), 0)


if __name__ == "__main__":
    unittest.main()
