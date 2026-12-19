"""Star stream (features/star_stream.py): the rolling three-frame check finds
exactly what the burst check finds on the labelled sets, tracks a star across
sets (one tap, a retap only after RETAP_S), never taps in shadow mode, and
the shadow journal compares (tools/shadow_compare.py)."""
import json
import time
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import eval_catcher  # noqa: E402
import shadow_compare  # noqa: E402
import config.settings as s  # noqa: E402
from config import registry, validation  # noqa: E402
from features import catcher, star_stream  # noqa: E402

DT = 0.43
GOLD = tuple(int(c) for c in cv2.cvtColor(np.uint8([[[28, 200, 240]]]), cv2.COLOR_HSV2BGR)[0, 0])


def frame(stars=(), static=()):
    """Dark 900x1600 frame with gold discs (radius 32, ~3200 px: star-sized)."""
    img = np.full((1600, 900, 3), 40, np.uint8)
    for x, y in list(stars) + list(static):
        cv2.circle(img, (int(x), int(y)), 32, GOLD, -1)
    return img


def moving(i, start=(300.0, 400.0), v=(100.0, 40.0)):
    return start[0] + v[0] * i * DT, start[1] + v[1] * i * DT


class DatasetTest(unittest.TestCase):
    """The stream must reproduce the burst detector set by set (same
    targets), so the labelled score (43/43, no false hit) carries over."""

    @classmethod
    def setUpClass(cls):
        cls.sets = eval_catcher.load()

    def test_stream_matches_the_burst_detector_on_every_labelled_set(self):
        for name, st in self.sets.items():
            stream = star_stream.Stream(check_mine=bool(st.get("guard")))
            for img, t in zip(st["frames"], st["times"]):
                r = stream.push(img, before=t - 0.17, ts=t, now=t, lead=0.0)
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


class OffMineTest(unittest.TestCase):
    def test_the_off_mine_marker_ages_out(self):
        from features import star_stream
        with patch.object(star_stream, "_off_mine_ts", 0.0):
            self.assertFalse(star_stream.off_mine_since(100.0))
            star_stream._note_off_mine(101.0)
            self.assertTrue(star_stream.off_mine_since(100.0))
            self.assertFalse(star_stream.off_mine_since(101.0))


class TrackingTest(unittest.TestCase):
    def push_all(self, stream, frames, tap=True):
        results = []
        for i, img in enumerate(frames):
            r = stream.push(img, before=i * DT - 0.17, ts=i * DT, now=i * DT)
            if tap:
                for track, _t, _k in r["taps"]:
                    stream.tapped(track, i * DT)
            results.append(r)
        return results

    def test_one_track_one_tap_then_a_retap_after_retap_s(self):
        stream = star_stream.Stream(check_mine=False)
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
        stream = star_stream.Stream(check_mine=False)
        rs = self.push_all(stream, [frame([moving(i, start=(200.0, 300.0), v=(60.0, 30.0))]) for i in range(16)])
        taps = sum(len(r["taps"]) for r in rs)
        self.assertEqual(taps, star_stream.MAX_TAPS)

    def test_untapped_track_asks_again(self):
        """A skipped tap (other input) is not counted, so the next set asks again."""
        stream = star_stream.Stream(check_mine=False)
        rs = self.push_all(stream, [frame([moving(i)]) for i in range(5)], tap=False)
        self.assertEqual([[k for _tr, _t, k in r["taps"]] for r in rs[2:]], [["first"]] * 3)

    def test_static_gold_is_never_a_target_and_tracks_end(self):
        stream = star_stream.Stream(check_mine=False)
        frames = [frame([moving(i)], static=[(600, 800)]) for i in range(4)] + [frame(static=[(600, 800)])] * 5
        rs = self.push_all(stream, frames)
        for r in rs:
            for t in r["targets"]:
                self.assertGreater(abs(t["px"] - 600) + abs(t["py"] - 800), 100)
        ended = [tr for r in rs for tr in r["ended"]]
        self.assertEqual([tr.id for tr in ended], [1])
        self.assertEqual(ended[0].taps, 1)

    def test_leaving_the_mine_clears_the_buffer_and_ends_tracks(self):
        stream = star_stream.Stream(check_mine=True)
        with patch("features.floors.on_mine", return_value=True):
            self.push_all(stream, [frame([moving(i)]) for i in range(3)])
        self.assertEqual(len(stream.tracks), 1)
        with patch("features.floors.on_mine", return_value=False):
            r = stream.push(frame(), before=1.5, ts=1.6, now=1.6)
        self.assertFalse(r["on_mine"])
        self.assertEqual(len(r["ended"]), 1)
        self.assertEqual(len(stream.frames), 0)

    def test_rainbow_start_and_end_are_reported_once(self):
        stream = star_stream.Stream(check_mine=False)
        seq = [True, True, True, True, False]
        out = []
        with patch.object(catcher, "rainbow_burst", side_effect=lambda img: (seq.pop(0), 0, 0, 0)), \
                patch.object(catcher, "field_motion", return_value=12):
            for i in range(5):
                out.append(stream.push(frame(), before=i * DT, ts=i * DT, now=i * DT))
        self.assertEqual([r["rainbow"] for r in out], [None, None, "start", None, "end"])
        self.assertEqual(out[2]["motion"], 12)


class StepTest(unittest.TestCase):
    """The worker step: shadow never taps and journals with screenshots; on
    taps once per star with the triggering frame's capture time (owner
    2026-12-15: workflow input before that frame does not suppress the tap)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(s, "TEMP_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        from features import star_catcher
        for name, value in (("_blocked", lambda: ""), ("register_watchers", lambda: None),
                            ("grainbow_check", lambda: False)):
            p = patch.object(star_catcher, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch("features.watchers.tick", return_value={})
        p.start()
        self.addCleanup(p.stop)
        p = patch("features.floors.on_mine", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def run_steps(self, host, n, tap):
        clock = iter(range(n))

        def screen():
            i = next(clock)
            return frame([moving(i)]), i * DT - 0.17, i * DT

        for _ in range(n):
            star_stream.step(host, screen=screen, tap=tap)

    def test_shadow_never_taps_and_journals_each_would_tap_with_a_screenshot(self):
        taps = []
        host = star_stream._Host(live=False)
        self.run_steps(host, 6, tap=lambda *a: taps.append(a) or "tapped")
        self.assertEqual(taps, [])
        journal = Path(self.tmp.name) / "shadow" / "stars.jsonl"
        events = [json.loads(line) for line in journal.read_text().splitlines()]
        tap_events = [e for e in events if e["kind"] == "tap"]
        self.assertEqual([e["tap"] for e in tap_events], ["first", "retap"])
        for e in tap_events:
            for suffix in ("_0.png", "_1.png", "_2.png", "_mark.jpg"):
                self.assertTrue((Path(self.tmp.name) / "shadow" / (e["shot"] + suffix)).exists(), e["shot"])

    def test_live_taps_once_with_the_triggering_frame_time(self):
        taps = []
        host = star_stream._Host(live=True)
        self.run_steps(host, 4, tap=lambda x, y, since: taps.append(since) or "tapped")
        self.assertEqual(len(taps), 1)
        self.assertAlmostEqual(taps[0], 2 * DT - 0.17)
        self.assertFalse((Path(self.tmp.name) / "shadow").exists(), "live mode writes no journal")

    def test_each_frame_is_offered_to_the_floor_tracker(self):
        host = star_stream._Host(live=True)
        with patch("features.detect_floor.offer_frame") as offer:
            self.run_steps(host, 3, tap=lambda *a: "tapped")
        self.assertEqual(offer.call_count, 3)
        img, ts = offer.call_args.args
        self.assertEqual(img.ndim, 3)
        self.assertAlmostEqual(ts, 2 * DT)
        self.assertTrue(offer.call_args.kwargs["on_mine"])

    def test_starburst_buff_skips_star_logic_but_keeps_the_frames(self):
        """Owner 2026-12-18: while the Starburst drone buff runs, no star
        detection or taps; the floor reader and the watchers still get frames."""
        from features import buff_zone
        taps, ticks = [], []
        host = star_stream._Host(live=True)
        host.last_tick = -1e9
        with patch.object(buff_zone, "skip_stars", return_value=True), \
             patch("features.detect_floor.offer_frame") as offer, \
             patch("features.watchers.tick", side_effect=lambda *a, **k: ticks.append(k) or {}), \
             patch.object(star_stream.catcher, "star_targets") as targets:
            self.run_steps(host, 6, tap=lambda *a: taps.append(a) or "tapped")
        self.assertEqual(taps, [])
        targets.assert_not_called()
        self.assertEqual(len(host.stream.frames), 0)
        self.assertEqual(offer.call_count, 6)
        self.assertEqual(len(ticks), 6)
        self.assertFalse(ticks[0].get("fast_only", False), "the regular watcher tick keeps its cadence")
        # Buff gone: the star logic is back.
        self.run_steps(host, 4, tap=lambda *a: taps.append(a) or "tapped")
        self.assertEqual(len(taps), 1)

    def test_off_the_mine_frames_keep_the_period_and_skip_star_code(self):
        """Owner 2026-12-15: menus keep the stream's frame period (the floor
        banner shows about 1 s, top-left over menus); only star code stops."""
        # Wall-clock frame times: restore the module's shared frame state
        # (transmute_hold reads off_mine_since / wait_frame).
        saved = (star_stream._off_mine_ts, star_stream._latest)
        self.addCleanup(lambda: setattr(star_stream, "_off_mine_ts", saved[0]))
        self.addCleanup(lambda: setattr(star_stream, "_latest", saved[1]))
        host = star_stream._Host(live=True)
        host.audits = [{"t_done": 0.0}]                   # a pending tap check
        taps = []

        def screen():
            now = time.time()
            return frame([moving(0)]), now, now

        with patch("features.floors.on_mine", return_value=False), \
             patch("features.detect_floor.offer_frame") as offer, \
             patch.object(star_stream, "_audit_check") as audit, \
             patch.object(star_stream.catcher, "_colour_mask") as mask:
            waits = [star_stream.step(host, screen=screen, tap=lambda *a: taps.append(a) or "tapped")
                     for _ in range(3)]
        self.assertEqual(offer.call_count, 3)
        self.assertFalse(offer.call_args.kwargs["on_mine"])
        for w in waits:
            self.assertLessEqual(w, star_stream.PERIOD_S)
            self.assertGreater(w, 0.0)
        audit.assert_not_called()
        mask.assert_not_called()
        self.assertEqual(taps, [])
        self.assertEqual(len(host.audits), 1)              # kept for the next mine frame

    def test_a_floor_tracker_error_does_not_stop_the_stream(self):
        host = star_stream._Host(live=True)
        with patch("features.detect_floor.offer_frame", side_effect=RuntimeError("boom")):
            self.run_steps(host, 2, tap=lambda *a: "tapped")

    def test_live_skipped_tap_is_tried_on_the_next_set(self):
        results = iter(["skipped", "tapped"])
        taps = []
        host = star_stream._Host(live=True)
        self.run_steps(host, 5, tap=lambda x, y, since: taps.append(since) or next(results, "tapped"))
        self.assertEqual(len(taps), 2)
        self.assertAlmostEqual(taps[1], 3 * DT - 0.17)

    def _passive_taps(self, last_input_ts):
        """Run the real passive_tap (sink instead of a device) with the last
        workflow input at `last_input_ts`; returns the taps that went out."""
        from core import tapper
        sent = []
        with patch.object(tapper, "_input_sink", lambda kind, xy: sent.append(xy)), \
                patch.object(tapper, "_last_active_input_ts", last_input_ts), \
                patch.object(star_stream, "_audit_tap", lambda *a, **k: None):
            self.run_steps(star_stream._Host(live=True), 3, tap=None)
        return sent

    def test_workflow_input_before_the_frame_does_not_suppress_the_tap(self):
        # The triggering frame (i=2) starts capturing at 2*DT - 0.17; a workflow
        # touch 0.2 s earlier (inside the old 0.6 s settle, after the oldest frame).
        self.assertEqual(len(self._passive_taps(2 * DT - 0.17 - 0.2)), 1)

    def test_input_after_the_frame_still_skips_the_tap(self):
        self.assertEqual(self._passive_taps(2 * DT - 0.17 + 0.01), [])
        self.assertEqual(self._passive_taps(2 * DT - 0.17 - star_stream.TAP_SETTLE_S + 0.01), [])


class TapAuditTest(unittest.TestCase):
    """Owner 2026-12-15: log the landing time and whether the star is still there."""

    class _Track:
        id = 7

    def _host(self):
        return type("H", (), {"audits": []})()

    def _run(self, after_stars, dt=0.4):
        host = self._host()
        logs = []
        with patch.object(star_stream, "bot_log", lambda m, *a, **k: logs.append(m)), \
                patch.object(catcher, "_save_set", lambda prefix, frames, keep=None: "tap_x" if len(frames) == 2 else ""):
            star_stream._audit_tap(host, self._Track(), {"x": 300, "y": 400}, "first",
                                   frame([(300, 400)]), 100.0, 100.12, 100.2, "tapped")
            star_stream._audit_check(host, frame(after_stars), 100.2 + dt)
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
        with patch.object(star_stream, "bot_log", lambda m, *a, **k: logs.append(m)), \
                patch.object(catcher, "_save_set", lambda prefix, frames, keep=None: "tap_x"):
            star_stream._audit_tap(host, self._Track(), {"x": 300, "y": 400}, "first",
                                   frame([(300, 400)]), 100.0, 100.12, 100.2, "tapped")
            star_stream._audit_check(host, img, 100.6)
        self.assertIn("star gone", logs[-1])

    def _run_moving(self, after_stars):
        """A star at (300, 400) moving (100, 0) px/s, aimed 0.07 s ahead; the
        check frame is 0.6 s after the trigger frame."""
        host = self._host()
        logs = []
        target = {"x": 307, "y": 400, "px": 300, "py": 400, "vx": 100.0, "vy": 0.0}
        with patch.object(star_stream, "bot_log", lambda m, *a, **k: logs.append(m)), \
                patch.object(catcher, "_save_set", lambda prefix, frames, keep=None: "tap_x"):
            star_stream._audit_tap(host, self._Track(), target, "first",
                                   frame([(300, 400)]), 100.0, 100.12, 100.2, "tapped")
            star_stream._audit_check(host, frame(after_stars), 100.6)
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
        with patch.object(star_stream, "bot_log", lambda *a, **k: None):
            star_stream._audit_tap(host, self._Track(), {"x": 1, "y": 2}, "first",
                                   frame(), 1.0, 1.1, 1.2, "skipped")
        self.assertEqual(host.audits, [])

    def test_no_after_frame_closes_the_audit(self):
        host, logs = self._run([], dt=5.0)
        self.assertIn("no frame", logs[-1])
        self.assertEqual(host.audits, [])


class FramePublishTest(StepTest):
    """star_stream._publish / wait_frame (review PR #12): the newest frame is
    shared with the transmute hold's phase sync, never one older than the
    caller's max_age, and sharing changes nothing in the stream itself."""

    def setUp(self):
        super().setUp()
        p = patch.object(star_stream, "_latest", None)
        p.start()
        self.addCleanup(p.stop)

    def test_publish_then_wait_returns_the_frame(self):
        import time as _t
        img = frame([])
        now = _t.time()
        star_stream._publish(img, now - 0.2, now)
        got = star_stream.wait_frame(0.0, 0.0)
        self.assertIs(got[0], img)
        self.assertEqual(got[1:], (now - 0.2, now))

    def test_only_a_frame_newer_than_after_ts(self):
        import time as _t
        now = _t.time()
        star_stream._publish(frame([]), now - 0.2, now)
        t0 = _t.time()
        self.assertIsNone(star_stream.wait_frame(now, 0.05))          # times out
        self.assertGreaterEqual(_t.time() - t0, 0.04)

    def test_a_waiter_gets_the_next_published_frame(self):
        import threading as _th
        import time as _t
        got = {}

        def waiter():
            got["frame"] = star_stream.wait_frame(0.0, 2.0)
        t = _th.Thread(target=waiter)
        t.start()
        _t.sleep(0.05)
        self.assertNotIn("frame", got)                                 # still waiting
        now = _t.time()
        star_stream._publish(frame([]), now - 0.2, now)
        t.join(1.0)
        self.assertEqual(got["frame"][2], now)

    def test_max_age_drops_an_old_frame(self):
        import time as _t
        now = _t.time()
        star_stream._publish(frame([]), now - 100.2, now - 100.0)     # the stream stopped long ago
        self.assertIsNone(star_stream.wait_frame(0.0, 0.05, max_age=0.6))
        self.assertIsNotNone(star_stream.wait_frame(0.0, 0.0))         # without max_age it is there
        star_stream._publish(frame([]), now - 0.2, now)
        self.assertEqual(star_stream.wait_frame(0.0, 0.0, max_age=0.6)[2], now)

    def test_each_step_publishes_and_catching_is_unchanged(self):
        taps = []
        host = star_stream._Host(live=True)
        self.run_steps(host, 4, tap=lambda x, y, since: taps.append(since) or "tapped")
        self.assertEqual(len(taps), 1)                                 # as test_live_taps_once_...
        self.assertAlmostEqual(taps[0], 2 * DT - 0.17)
        self.assertEqual(star_stream._latest[1:], (3 * DT - 0.17, 3 * DT))


class ActionHoldTest(unittest.TestCase):
    """features/action_hold.py on the real action lock."""

    def setUp(self):
        import config.app_state as app_state
        from features import action_hold
        self.state, self.hold = app_state, action_hold
        self.addCleanup(self._free)

    def _free(self):
        if self.hold.holder():
            self.hold._clear()
        if self.state.ingame_action_lock.locked():
            self.state.ingame_action_lock.release()

    def test_hold_release_and_busy(self):
        self.assertTrue(self.hold.try_hold("a", 1.0))
        self.assertTrue(self.state.ingame_action_lock.locked())
        self.assertFalse(self.hold.try_hold("b", 1.0))
        self.assertFalse(self.hold.release("b"))
        self.assertTrue(self.hold.release("a", "test"))
        self.assertFalse(self.state.ingame_action_lock.locked())
        self.state.ingame_action_lock.acquire()          # another feature busy
        self.assertFalse(self.hold.try_hold("a", 1.0))

    def test_pause_after_current_refuses_a_hold(self):
        with patch.object(self.state, "automation_paused", True, create=True):
            self.assertFalse(self.hold.try_hold("a", 1.0))
        self.assertFalse(self.state.ingame_action_lock.locked())

    def test_reserved_lock_passes_to_that_workflow_only(self):
        self.assertTrue(self.hold.try_hold("a", 1.0))
        self.assertTrue(self.hold.reserve("a", "grainbow_fire", 3.0))
        self.assertFalse(self.hold.take_reserved("other"))
        self.assertTrue(self.hold.take_reserved("grainbow_fire"))
        self.assertIsNone(self.hold.holder())
        self.assertTrue(self.state.ingame_action_lock.locked(), "the workflow owns it now")

    def test_expire_never_leaves_it_stale(self):
        self.assertTrue(self.hold.try_hold("a", 0.5, now=100.0))
        self.assertFalse(self.hold.expire(now=100.4))
        self.assertTrue(self.hold.expire(now=100.6))
        self.assertFalse(self.state.ingame_action_lock.locked())


class RainbowHoldStepTest(StepTest):
    """The stream's rainbow hold: first rainbow frame + green pause -> hold and
    fast frames; three in a row -> Grainbow gets the lock; a plain frame -> release."""

    def setUp(self):
        super().setUp()
        import config.app_state as app_state
        from features import action_hold, drone_pause, star_catcher
        self.lock, self.action_hold = app_state.ingame_action_lock, action_hold
        self.addCleanup(self._free)
        self.grainbow = []
        for target, name, value in ((drone_pause, "_last_mode", "rainbow"),
                                    (drone_pause, "classify", lambda img: ("rainbow", 0.0)),
                                    (star_catcher, "_grainbow",
                                     lambda reason, force=False: self.grainbow.append((reason, force)) or True),
                                    (catcher, "field_motion", lambda frames: 7)):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def _free(self):
        if self.action_hold.holder():
            self.action_hold._clear()
        if self.lock.locked():
            self.lock.release()

    def run_rainbow(self, host, seq):
        seq = list(seq)
        waits = []
        with patch.object(catcher, "rainbow_burst", side_effect=lambda img: (seq.pop(0), 0, 0, 0)):
            clock = iter(range(len(seq)))
            for _ in range(len(seq)):
                i = next(clock)
                waits.append(star_stream.step(host, screen=lambda: (frame(), i * 0.2, i * 0.2)))
        return waits

    def test_live_confirmed_rainbow_hands_the_lock_to_grainbow(self):
        host = star_stream._Host(live=True)
        waits = self.run_rainbow(host, [True, True, True])
        self.assertEqual(waits[:2], [0.0, 0.0], "frames follow at once while confirming")
        self.assertEqual(len(self.grainbow), 1)
        self.assertTrue(self.grainbow[0][1], "forced past the 5 s queue limit")
        self.assertEqual(host.hold["phase"], "reserved")
        self.assertTrue(self.action_hold.take_reserved("grainbow_fire"))
        self.assertTrue(self.lock.locked())

    def test_live_plain_frame_releases_at_once(self):
        host = star_stream._Host(live=True)
        self.run_rainbow(host, [True])
        self.assertTrue(self.lock.locked())
        self.run_rainbow(host, [False])
        self.assertFalse(self.lock.locked())
        self.assertIsNone(host.hold)
        self.assertEqual(self.grainbow, [])

    def test_unconfirmed_hold_times_out(self):
        host = star_stream._Host(live=True)
        self.run_rainbow(host, [True])
        host.hold["since"] -= star_stream.HOLD_CONFIRM_MAX_S + 0.1
        self.run_rainbow(host, [True])
        self.assertFalse(self.lock.locked())

    def test_no_hold_without_the_green_pause(self):
        from features import drone_pause
        host = star_stream._Host(live=True)
        with patch.object(drone_pause, "classify", lambda img: ("off", 0.0)):
            self.run_rainbow(host, [True, True])
        self.assertIsNone(host.hold)
        self.assertFalse(self.lock.locked())

    def test_no_rainbow_test_without_a_pause_mode(self):
        from features import drone_pause
        host = star_stream._Host(live=True)
        with patch.object(drone_pause, "_last_mode", "off"), \
                patch.object(catcher, "rainbow_burst", side_effect=AssertionError("tested")):
            star_stream.step(host, screen=lambda: (frame(), 0.0, 0.0))
        self.assertIsNone(host.hold)

    def test_busy_lock_still_queues_grainbow(self):
        self.lock.acquire()                  # a workflow is running
        host = star_stream._Host(live=True)
        self.run_rainbow(host, [True, True, True])
        self.assertEqual(len(self.grainbow), 1)
        self.assertIsNone(host.hold)
        self.assertIsNone(self.action_hold.holder())

    def test_shadow_journals_the_hold_and_never_locks(self):
        host = star_stream._Host(live=False)
        self.run_rainbow(host, [True, True, True, True, False])
        self.assertFalse(self.lock.locked())
        self.assertEqual(self.grainbow, [])
        journal = Path(self.tmp.name) / "shadow" / "stars.jsonl"
        kinds = [json.loads(line)["kind"] for line in journal.read_text().splitlines()]
        self.assertEqual(kinds, ["hold_start", "hold_confirm", "rainbow_start", "rainbow_end"])


class SettingTest(unittest.TestCase):
    def test_mode_is_a_registry_choice_with_off_default(self):
        row = next(r for r in registry.SETTINGS if r.key == "STAR_STREAM_MODE")
        self.assertEqual((row.section, row.default, row.choices), ("star_stream", "off", ("off", "shadow", "on")))
        self.assertEqual(s.STAR_STREAM_MODE, "off")
        validation.validate_settings({"star_stream": {"STAR_STREAM_MODE": "shadow"}})
        with self.assertRaises(ValueError):
            validation.validate_settings({"star_stream": {"STAR_STREAM_MODE": "maybe"}})
        self.assertEqual(registry.schema()["star_stream"]["fields"][0]["choices"], ["off", "shadow", "on"])
        ns = {}
        registry.apply_overrides({"star_stream": {"STAR_STREAM_MODE": "on"}}, ns)
        self.assertEqual(ns, {"STAR_STREAM_MODE": "on"})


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


class CatchOutcomeTest(unittest.TestCase):
    """Automator 2026-12-13: a real catch metric for re-fitting the lead."""

    def setUp(self):
        patcher = patch.object(s, "STAR_CATCH_LEAD_MS", 200, create=True)   # not the local value
        patcher.start()
        self.addCleanup(patcher.stop)
        star_stream._catch_counts.clear()
        star_stream._catch_summary_ts = 0.0
        self.logs = []
        patcher = patch.object(star_stream, "bot_log", lambda msg, level="TXT": self.logs.append(msg))
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def track(tid, sightings, tap_at=None, taps=1):
        tr = star_stream.Track(tid, sightings[0], {"px": 100, "py": 200, "vx": 0, "vy": 0})
        for ts in sightings[1:]:
            tr.add(ts, {"px": 100, "py": 200, "vx": 0, "vy": 0})
        if tap_at is not None:
            for _ in range(taps):
                star_stream.Stream.tapped(tr, tap_at)
        return tr

    def test_gone_after_the_tap_is_caught_and_seen_again_is_missed(self):
        caught = self.track(1, [10.0], tap_at=10.1)
        missed = self.track(2, [10.0, 10.5], tap_at=10.1)
        untapped = self.track(3, [10.0])
        self.assertEqual([t.outcome() for t in (caught, missed, untapped)], ["caught", "missed", "untapped"])
        self.assertEqual(caught.summary()["outcome"], "caught")

    def test_the_shadow_journal_and_the_log_agree_on_a_cut_track(self):
        records = []
        with patch.object(star_stream, "record", lambda ev, **kw: records.append(ev)):
            star_stream._end_tracks([self.track(5, [10.0], tap_at=10.1)], live=False, natural=False)
        self.assertEqual(records[0]["outcome"], "cut")
        self.assertIn("1 tap(s), cut (shadow)", self.logs[-1])
        self.assertEqual(sum(star_stream._catch_counts.values()), 0)      # shadow tracks are not counted

    def test_an_off_mine_frame_cuts_a_tapped_track(self):
        stream = star_stream.Stream()
        tr = self.track(6, [10.0], tap_at=10.1)
        stream.tracks.append(tr)
        with patch("features.floors.on_mine", return_value=False):
            r = stream.push(frame(), 11.0, 11.0, now=11.0)
        self.assertFalse(r["on_mine"])
        self.assertEqual(r["ended"], [tr])
        star_stream._end_tracks(r["ended"], live=True, natural=r.get("on_mine", True))
        self.assertIn("1 tap(s), cut", self.logs[-1])
        self.assertEqual(star_stream._catch_counts["caught"], 0)

    def test_counts_and_the_five_minute_summary(self):
        with patch.object(star_stream.time, "time", return_value=1000.0):
            star_stream._end_tracks([self.track(1, [10.0], tap_at=10.1)], live=True)
        self.assertIn("1 tap(s), caught", self.logs[-1])
        with patch.object(star_stream.time, "time", return_value=1100.0):
            star_stream._end_tracks([self.track(2, [10.0, 10.5], tap_at=10.1),
                                     self.track(3, [10.0], tap_at=10.1, taps=2)], live=True)
            star_stream._end_tracks([self.track(4, [10.0], tap_at=10.1)], live=True, natural=False)
        self.assertIn("1 tap(s), cut", self.logs[-1])
        self.assertFalse(any("catches (" in m for m in self.logs))
        with patch.object(star_stream.time, "time", return_value=1300.0):
            star_stream._end_tracks([], live=True)
        summary = self.logs[-1]
        self.assertIn("3 tapped tracks judged, 2 caught (1 on the first tap), 1 missed, 1 cut", summary)
        self.assertIn("catch rate 67%; lead 200 ms", summary)
        self.assertEqual(sum(star_stream._catch_counts.values()), 0)


class CompareTest(unittest.TestCase):
    def test_matched_stream_only_burst_only_and_rainbow(self):
        t0 = 1_800_000_000.0
        ev = [
            # star A: stream first at t0, burst 1.1 s later 110 px further on
            {"src": "stream", "kind": "tap", "t": t0, "track": 1, "tap": "first",
             "x": 320, "y": 410, "px": 300, "py": 400, "vx": 100, "vy": 0, "shot": "a"},
            {"src": "burst", "kind": "detect", "t": t0 + 1.1, "status": "caught", "shot": "b",
             "targets": [{"x": 430, "y": 400, "px": 410, "py": 400, "vx": 100, "vy": 0}]},
            {"src": "stream", "kind": "track_end", "track": 1, "first_ts": t0, "last_ts": t0 + 0.86,
             "taps": 1, "points": [[t0, 300, 400], [t0 + 0.43, 343, 400], [t0 + 0.86, 386, 400]]},
            # star B: stream only
            {"src": "stream", "kind": "tap", "t": t0 + 20, "track": 2, "tap": "first",
             "x": 600, "y": 700, "px": 590, "py": 690, "vx": 50, "vy": 50, "shot": "c"},
            # burst only, far from any track
            {"src": "burst", "kind": "detect", "t": t0 + 40, "status": "caught", "shot": "d",
             "targets": [{"x": 200, "y": 900, "px": 200, "py": 880, "vx": 0, "vy": 80}]},
            # rainbow: stream period with one burst hit inside, one burst hit outside
            {"src": "stream", "kind": "rainbow_start", "t": t0 + 60, "motion": 40, "drone_mode": "grainbow", "shot": "r"},
            {"src": "burst", "kind": "grainbow", "t": t0 + 61.5, "reason": "x"},
            {"src": "stream", "kind": "rainbow_end", "t": t0 + 70},
            {"src": "burst", "kind": "grainbow", "t": t0 + 200, "reason": "y"},
        ]
        r = shadow_compare.compare(ev)
        self.assertEqual(len(r["matched"]), 1)
        self.assertEqual(r["matched"][0]["lead_s"], 1.1)
        self.assertEqual([x["track"] for x in r["stream_only"]], ["0:2"])
        self.assertEqual([x["pos"] for x in r["burst_only"]], [(200, 880)])
        p = r["rainbow"]["periods"][0]
        self.assertEqual((p["burst_hits"], p["first_burst_s"], p["length_s"]), (1, 1.5, 10.0))
        self.assertEqual(len(r["rainbow"]["burst_hits_outside"]), 1)

    def test_rainbow_period_without_end_closes_at_the_next_start(self):
        """A restart drops the rainbow_end; the open period must not swallow later hits."""
        t0 = 1_800_000_000.0
        ev = [{"src": "stream", "kind": "rainbow_start", "t": t0},
              {"src": "stream", "kind": "track_end", "t": t0 + 4, "track": 1, "points": []},
              {"src": "stream", "kind": "rainbow_start", "t": t0 + 30},
              {"src": "burst", "kind": "grainbow", "t": t0 + 31},
              {"src": "stream", "kind": "rainbow_end", "t": t0 + 35}]
        p1, p2 = shadow_compare.compare(ev)["rainbow"]["periods"]
        self.assertEqual((p1["length_s"], p1["burst_hits"], p1["end_guessed"]), (4.0, 0, True))
        self.assertEqual(p2["burst_hits"], 1)

    def test_track_ids_restart_with_the_bot(self):
        t0 = 1_800_000_000.0
        tap = {"src": "stream", "kind": "tap", "tap": "first", "track": 1, "x": 0, "y": 0, "px": 0, "py": 0}
        r = shadow_compare.compare([dict(tap, t=t0), dict(tap, t=t0 + 600)])
        self.assertEqual(sorted(x["track"] for x in r["stream_only"]), ["0:1", "1:1"])


if __name__ == "__main__":
    unittest.main()
