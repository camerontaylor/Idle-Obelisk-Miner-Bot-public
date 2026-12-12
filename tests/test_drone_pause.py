"""Drone pause mode button (features/drone_pause.py)."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import numpy as np

from features import drone_pause as dp

ROOT = Path(__file__).resolve().parents[1]


def _frame(mode):
    img = np.zeros((1600, 900, 3), np.uint8)
    if mode is not None:
        x1, y1, x2, y2 = dp.ROI
        img[y1:y2, x1:x2] = dp._load()[mode].astype(np.uint8)
    return img


class DronePauseTest(unittest.TestCase):
    def setUp(self):
        dp._last_mode = None
        dp._saved = 0.0

    def test_each_mode_is_recognised_exactly(self):
        for mode in dp.MODES:
            self.assertEqual(dp.classify(_frame(mode))[0], mode)

    def test_golden_and_rainbow_stay_apart(self):
        img = _frame("golden")
        x1, y1, x2, y2 = dp.ROI
        img[y1:y2, x1:x2] = np.clip(img[y1:y2, x1:x2].astype(int) + 4, 0, 255)   # a changed look
        self.assertIsNone(dp.classify(img)[0])

    def test_watch_logs_changes_and_saves_an_unknown_look(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(dp.s, "TEMP_DIR", Path(tmp)), \
                mock.patch.object(dp, "bot_log") as log:
            self.assertEqual(dp.watch(_frame("off"), lambda: True), "off")
            self.assertEqual(dp.watch(_frame("off"), lambda: True), "off")
            self.assertEqual(log.call_count, 1)                       # only the change
            self.assertEqual(dp.watch(_frame("grainbow"), lambda: True), "grainbow")
            self.assertIn("grainbow (was off)", log.call_args.args[0])
            self.assertIsNone(dp.watch(_frame(None), lambda: False))  # panel closed: ignored
            self.assertEqual(log.call_count, 2)
            self.assertIsNone(dp.watch(_frame(None), lambda: True))
            self.assertIn("looks different", log.call_args.args[0])
            self.assertEqual(len(list(Path(tmp, "catch_debug").glob("dronepause_*.png"))), 1)

    def test_set_mode_taps_until_the_wanted_mode(self):
        order = list(dp.MODES)
        state = {"i": 0}
        taps = []

        def tap(x, y):
            taps.append((x, y))
            state["i"] = (state["i"] + 1) % len(order)

        ok = dp.set_mode(lambda: _frame(order[state["i"]]), tap, lambda _s: None, "grainbow", log=lambda _m: None)
        self.assertTrue(ok)
        self.assertEqual(taps, [dp.BUTTON] * 3)
        self.assertFalse(dp.set_mode(lambda: _frame(None), tap, lambda _s: None, "off", log=lambda _m: None))


class BombSelectTest(unittest.TestCase):
    """Gold selection frame (features/bomb_select.py) before a Fire All."""

    def _frame(self, cx, cy):
        import cv2
        img = np.zeros((1600, 900, 3), np.uint8)
        cv2.rectangle(img, (cx - 39, cy - 40), (cx + 40, cy + 39), (75, 196, 236), 5)
        return img

    def test_frame_must_surround_the_tapped_slot(self):
        from features import bomb_select
        img = self._frame(231, 1139)                         # Cherry selected (2026-12-04 frame)
        self.assertTrue(bomb_select.selected_at(img, 231, 1140)[0])
        self.assertFalse(bomb_select.selected_at(img, 139, 1131)[0])      # Gem tapped: not selected
        self.assertFalse(bomb_select.selected_at(np.zeros((1600, 900, 3), np.uint8), 139, 1131)[0])

    def test_click_template_verify_retries_then_fails(self):
        from features import workflows
        frames = [self._frame(231, 1139), self._frame(231, 1139)]        # never Gem
        taps = []
        with mock.patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                mock.patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(workflows, "_interruptible_sleep"), mock.patch.object(workflows, "_log_step"):
            self.assertFalse(workflows._verify_bomb_selected("gem", 139, 1131, 3, {}))
        self.assertEqual(len(taps), 1)                                    # one more tap, then fail
        frames = [self._frame(139, 1131)]
        with mock.patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                mock.patch.object(workflows, "_interruptible_sleep"), mock.patch.object(workflows, "_log_step"):
            self.assertTrue(workflows._verify_bomb_selected("gem", 139, 1131, 3, {}))

    def test_rotation_selects_are_verified(self):
        from config import config_workflows
        # bomb_gem_chain is one bomb_chain step since 2026-12-05 (it always verifies;
        # tests/test_bomb_chain.py); the excess-clearing selects stay click_template.
        self.assertEqual([st["type"] for st in config_workflows.WORKFLOWS["bomb_gem_chain"]["steps"]], ["bomb_chain"])
        for slug in ("bomb_rotation_fire",):
            steps = config_workflows.WORKFLOWS[slug]["steps"]
            flat = []
            def walk(ss):
                for st in ss or []:
                    flat.append(st)
                    for br in st.get("branches") or []:
                        walk(br.get("steps"))
                    walk(st.get("else_steps"))
            walk(steps)
            selects = [st for st in flat if str(st.get("note", "")).startswith("select the")]
            self.assertTrue(selects, slug)
            self.assertTrue(all(st.get("verify_selected") for st in selects), slug)


class GrainbowWiringTest(unittest.TestCase):
    def setUp(self):
        dp._last_mode = None
        dp._saved = 0.0

    def tearDown(self):
        dp._last_mode = None   # a set pause mode would make the lootbug wait in later tests

    def test_unknown_look_with_a_pause_mode_calls_on_active(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(dp.s, "TEMP_DIR", Path(tmp)), \
                mock.patch.object(dp, "bot_log"):
            dp.watch(_frame("off"), lambda: True, on_active=calls.append)
            dp.watch(_frame(None), lambda: True, on_active=calls.append)
            self.assertEqual(calls, [])                          # mode off: no pause expected
            dp.watch(_frame("grainbow"), lambda: True, on_active=calls.append)
            dp.watch(_frame(None), lambda: True, on_active=calls.append)
            dp.watch(_frame(None), lambda: True, on_active=calls.append)   # not rate-limited here
            self.assertEqual(len(calls), 2)
            self.assertIn("mode grainbow", calls[0])

    def test_grainbow_workflow_and_step_validate(self):
        from config import config_workflows, validation
        from features import workflows
        self.assertIn("grainbow", workflows._STEP_EXECUTORS)
        wf = config_workflows.WORKFLOWS["grainbow_fire"]
        self.assertEqual([st["type"] for st in wf["steps"]][-1], "grainbow")
        self.assertFalse(wf["enabled_default"])
        out = validation.validate_workflows({"grainbow_fire": wf})     # raises on a bad step
        self.assertEqual(out["grainbow_fire"]["steps"][-1]["type"], "grainbow")


DATA = Path(__file__).parent / "data" / "grainbow"


class GrainbowHuntTest(unittest.TestCase):
    def setUp(self):
        # The golden-sample probe (owner 2026-12-06) has its own tests below;
        # the protocol tests run as in the Rainbow pause mode (no probe).
        patch = mock.patch("features.floors.SAMPLE_MODES", ())
        patch.start()
        self.addCleanup(patch.stop)

    """Owner 2026-12-04: Grainbow hunting on cheap floors."""

    def frames(self, kind):
        import cv2
        return [cv2.imread(str(DATA / f"{kind}_{i}.png")) for i in range(3)]

    def test_paused_rainbow_on_saved_frames(self):
        from features import catcher
        self.assertEqual(catcher.paused_rainbow(self.frames("paused")), (True, 0))      # 03:00 frozen pause
        paused, motion = catcher.paused_rainbow(self.frames("running"))                 # drones running
        self.assertFalse(paused)
        self.assertGreater(motion, 150)

    def test_flower_floor_and_founders_crates_are_not_rainbow(self):
        """2026-12-05 05:05 and 08:44: a Founders crate on floor 40 (flower
        ores, robot heads) read as rainbow (7 buckets, entropy 1.8), so two
        Grainbow runs never saw it gone and timed out after 60 s."""
        import cv2
        from features import catcher, floors
        img = {n: cv2.imread(str(DATA / f"{n}.png"))
               for n in ("floor40_crate_0", "floor40_crate_1", "floor40_plain", "floor40_rainbow", "crates_dark_floor")}
        for name in ("floor40_crate_0", "floor40_crate_1", "floor40_plain", "crates_dark_floor"):
            self.assertFalse(catcher.rainbow_burst(img[name])[0], name)
        self.assertTrue(catcher.rainbow_burst(img["floor40_rainbow"])[0])     # a real rainbow set on floor 40
        for kind in ("paused", "running", "snow"):
            self.assertTrue(all(catcher.rainbow_burst(f)[0] for f in self.frames(kind)), kind)
        crate = img["floor40_crate_1"]
        self.assertEqual(catcher.paused_rainbow([crate, crate, crate]), (False, None))   # no Grainbow run
        self.assertTrue(floors._rainbow_gone(iter([crate, crate]).__next__))           # a run ends

    def test_hunting_gate(self):
        from features import floors
        on = {"grainbow_fire": {"enabled": True}}
        with mock.patch.object(floors.state, "workflows", on, create=True), \
                mock.patch.object(floors.s, "BOMB_GRAINBOW_MAX_FLOOR", 30), \
                mock.patch.object(floors.state, "grainbow_release_until", 0.0, create=True):
            self.assertTrue(floors.grainbow_hunting(30))
            self.assertFalse(floors.grainbow_hunting(31))
            with mock.patch.object(floors.state, "grainbow_release_until", floors.time.time() + 60, create=True):
                self.assertFalse(floors.grainbow_hunting(5))                         # just released
        with mock.patch.object(floors.state, "workflows", {}, create=True):
            self.assertFalse(floors.grainbow_hunting(5))

    def test_rainbow_gone_needs_two_clear_frames(self):
        import cv2
        from features import floors
        clear = cv2.imread(str(DATA.parent / "floors/autofire_on_mega.png"))
        rainbow = self.frames("paused")[0]
        self.assertTrue(floors._rainbow_gone(iter([clear, clear]).__next__))
        self.assertFalse(floors._rainbow_gone(iter([clear, rainbow]).__next__))
        self.assertFalse(floors._rainbow_gone(iter([rainbow, clear]).__next__))

    def test_protocol_plenty_then_infinity_until_gone(self):
        """Owner 2026-12-04: Transmuter 0.6 s, Plenty 0.6 s, screen check; only if the rainbow
        stays: Infinity on + alternating centre holds until it is gone, then Infinity off."""
        from features import floors
        paused = self.frames("paused")[0]          # bomb panel open, auto-fire off
        for gone, want, n_holds in (([True], "cleared by Plenty", 0),
                                    ([False, False, False, True], "cleared by Infinity + holds", 3)):
            taps, holds, log = [], [], []
            tmp = tempfile.mkdtemp()
            with mock.patch.object(floors.s, "TEMP_DIR", Path(tmp)), \
                    mock.patch.object(floors, "_rainbow_gone", side_effect=gone), \
                    mock.patch.object(floors, "_bomb_count", return_value=900), \
                    mock.patch.object(floors, "current_floor", return_value=12), \
                    mock.patch("features.metrics.record") as rec:
                out = floors.grainbow_mark(lambda: paused, lambda x, y: taps.append((x, y)), lambda s: None,
                                           log.append, hold=lambda x, y, ms: holds.append((x, y)))
            self.assertIn(want, out)
            self.assertEqual(len(holds), n_holds)
            if n_holds:
                self.assertEqual(holds[:2], [floors.GRAINBOW_HOLDS[0]] * 2)        # one point (owner 12-11)
            B, AF = floors.AF_BOMBS, floors.AF_BUTTON
            self.assertEqual(taps[:7], [B["transmuter"], AF, B["plenty"], AF, AF, B["infinity"], AF])
            self.assertEqual(taps[7:], [AF] if n_holds else [])                  # Infinity on only if needed
            self.assertTrue(rec.call_args[0][1].startswith(f"12|{want}|"))
            stages = sorted(p.name.split("_", 2)[2] for p in (Path(tmp) / "grainbow").glob("*.png"))
            self.assertEqual(stages, ["1_detect.png", "2_transmuter_off.png", "3_plenty_off.png",
                                      "4_after.png", "5_after.png"])

    def test_transmuter_in_excess_stays_on_around_a_run(self):
        """Owner 2026-12-05: while hunting with the Transmuter in excess it is already on
        auto-fire (no opening Transmuter shot), and the run puts it back on at the end."""
        from features import floors
        paused = self.frames("paused")[0]
        real_found = floors._found

        def found(gray, tpl, roi, thr):
            if tpl == floors.AF_STOP:
                return {"found": True, "score": 1.0, "cx": 0, "cy": 0}
            return real_found(gray, tpl, roi, thr)
        taps = []
        floors.reset_after_prestige()
        try:
            with mock.patch.object(floors, "_grainbow_shot"), \
                    mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                    mock.patch.object(floors, "_bomb_count", return_value=1100), \
                    mock.patch.object(floors, "current_floor", return_value=12), \
                    mock.patch.object(floors, "_found", side_effect=found), \
                    mock.patch.object(floors, "slot_bomb", return_value="transmuter"), \
                    mock.patch.object(floors, "grainbow_hunting", return_value=True), \
                    mock.patch.object(floors.s, "BOMB_EXCESS", 1050), \
                    mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100), \
                    mock.patch("features.metrics.record"):
                out = floors.grainbow_mark(lambda: paused, lambda x, y: taps.append((x, y)), lambda s: None,
                                           lambda m: None)
            self.assertIn("cleared by Plenty", out)
            B, AF = floors.AF_BOMBS, floors.AF_BUTTON
            # Transmuter off, Plenty on 0.6 s, off; then the Transmuter back on.
            self.assertEqual(taps, [AF, B["plenty"], AF, B["infinity"], AF, B["transmuter"], AF])
            self.assertEqual(floors._applied, "transmuter")
        finally:
            floors.reset_after_prestige()
            floors._last_early.clear()

    def test_exp_in_excess_on_a_star_floor_goes_back_on_after_a_run(self):
        """Owner 2026-12-06: star hunting from STAR_EXP_MIN_FLOOR spends Exp in
        excess; the run stops it like any bomb, then puts Exp (not the Transmuter) back."""
        from features import floors
        paused = self.frames("paused")[0]
        real_found = floors._found

        def found(gray, tpl, roi, thr):
            if tpl == floors.AF_STOP:
                return {"found": True, "score": 1.0, "cx": 0, "cy": 0}
            return real_found(gray, tpl, roi, thr)
        taps, logs = [], []
        floors.reset_after_prestige()
        kept = floors._last_exp_count
        floors._last_exp_count = 1200
        try:
            with mock.patch.object(floors, "_grainbow_shot"), \
                    mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                    mock.patch.object(floors, "_bomb_count", return_value=1100), \
                    mock.patch.object(floors, "current_floor", return_value=27), \
                    mock.patch("features.detect_floor.known_floor", return_value=27), \
                    mock.patch.object(floors, "_found", side_effect=found), \
                    mock.patch.object(floors, "slot_bomb", return_value="exp"), \
                    mock.patch.object(floors, "grainbow_hunting", return_value=True), \
                    mock.patch.object(floors.state, "star_floor_active", True, create=True), \
                    mock.patch.object(floors.s, "STAR_EXP_MIN_FLOOR", 25, create=True), \
                    mock.patch.object(floors.s, "BOMB_EXCESS", 1050), \
                    mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100), \
                    mock.patch("features.metrics.record"):
                out = floors.grainbow_mark(lambda: paused, lambda x, y: taps.append((x, y)), lambda s: None,
                                           logs.append)
            self.assertIn("cleared by Plenty", out)
            self.assertTrue(any("Exp Bomb back on auto-fire" in m for m in logs), logs)
            B, AF = floors.AF_BOMBS, floors.AF_BUTTON
            # Exp off, the Transmuter shot, Plenty, off; then Exp back on.
            self.assertEqual(taps, [AF, B["transmuter"], AF, B["plenty"], AF, AF, B["infinity"], AF,
                                    B["exp"], AF])
            self.assertEqual(floors._applied, "exp")
        finally:
            floors._last_exp_count = kept
            floors.reset_after_prestige()
            floors._last_early.clear()

    def test_veinmorpher_goes_back_on_after_a_run_while_it_qualifies(self):
        """Owner 2026-12-07: the Veinmorpher goes ahead of the hunting bombs, so
        a run puts it back (not the Transmuter); the hysteresis follows the bomb
        that was on before the run (1000 charges: kept, as it was firing)."""
        from features import floors
        paused = self.frames("paused")[0]
        real_found = floors._found

        def found(gray, tpl, roi, thr):
            if tpl == floors.AF_STOP:
                return {"found": True, "score": 1.0, "cx": 0, "cy": 0}
            return real_found(gray, tpl, roi, thr)
        B, AF = floors.AF_BOMBS, floors.AF_BUTTON
        for was, want_back in (("veinmorph", "veinmorph"), ("transmuter", "transmuter")):
            taps, logs = [], []
            floors.reset_after_prestige()
            floors._applied = was
            try:
                with mock.patch.object(floors, "_grainbow_shot"), \
                        mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                        mock.patch.object(floors, "_bomb_count", return_value=1100), \
                        mock.patch.object(floors, "vein_count", return_value=1000), \
                        mock.patch.object(floors, "current_floor", return_value=27), \
                        mock.patch("features.detect_floor.known_floor", return_value=27), \
                        mock.patch.object(floors, "_found", side_effect=found), \
                        mock.patch.object(floors, "slot_bomb", return_value=was), \
                        mock.patch.object(floors, "grainbow_hunting", return_value=True), \
                        mock.patch.object(floors.s, "STAR_MAX_FLOOR", 54, create=True), \
                        mock.patch.object(floors.s, "STAR_PREFER_ZONE", "beach", create=True), \
                        mock.patch.object(floors.s, "STAR_EXP_MIN_FLOOR", 0, create=True), \
                        mock.patch.object(floors.s, "BOMB_EXCESS", 1050), \
                        mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100), \
                        mock.patch("features.metrics.record"):
                    out = floors.grainbow_mark(lambda: paused, lambda x, y: taps.append((x, y)), lambda s: None,
                                               logs.append)
                self.assertIn("cleared by Plenty", out)
                self.assertEqual(taps[-2:], [B[want_back], AF], was)
                self.assertEqual(floors._applied, want_back)
                if want_back == "veinmorph":
                    self.assertTrue(any("Veinmorpher back on auto-fire (1000 charges)" in m for m in logs), logs)
            finally:
                floors._last_vein = None
                floors.reset_after_prestige()
                floors._last_early.clear()

    def test_hunting_keeps_the_transmuter_on_while_in_excess(self):
        from features import floors
        floors.reset_after_prestige()
        try:
            with mock.patch.object(floors.s, "BOMB_EXCESS", 1050), mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100):
                floors._last_early["transmuter"] = 1000
                self.assertEqual(floors.hunt_bomb(), "off")
                floors._last_early["transmuter"] = 1060
                self.assertEqual(floors.hunt_bomb(), "transmuter")
                floors._applied = "transmuter"
                floors._last_early["transmuter"] = 960
                self.assertEqual(floors.hunt_bomb(), "transmuter")        # down to excess - range
                floors._last_early["transmuter"] = 940
                self.assertEqual(floors.hunt_bomb(), "off")
        finally:
            floors.reset_after_prestige()
            floors._last_early.clear()

    def test_protocol_timeout_releases_the_pause(self):
        from features import floors
        paused = self.frames("paused")[0]
        with mock.patch.object(floors, "_grainbow_shot"), \
                mock.patch.object(floors, "_rainbow_gone", return_value=False), \
                mock.patch.object(floors, "_bomb_count", return_value=900), \
                mock.patch.object(floors, "current_floor", return_value=12), \
                mock.patch.object(floors, "GRAINBOW_MAX_S", -1), \
                mock.patch("features.metrics.record"), \
                mock.patch.object(floors.state, "grainbow_release_until", 0.0, create=True), \
                mock.patch("features.drone_pause.set_mode", return_value=True) as set_mode:
            out = floors.grainbow_mark(lambda: paused, lambda x, y: None, lambda s: None, lambda m: None)
        self.assertIn("timeout", out)
        set_mode.assert_called_once()

    def test_drone_pause_off_does_nothing(self):
        """Owner 2026-12-05: no rainbow re-check; the run only needs the green drone
        pause on the frame it reads the bomb panel from."""
        import cv2
        from features import floors
        clear = cv2.imread(str(DATA.parent / "floors/autofire_on_mega.png"))   # pause mode off
        taps = []
        with mock.patch.object(floors, "_grainbow_shot"), mock.patch.object(floors, "current_floor", return_value=12):
            out = floors.grainbow_mark(lambda: clear, lambda x, y: taps.append((x, y)), lambda s: None, lambda m: None)
        self.assertEqual(out, "drone pause not on (off)")
        self.assertEqual(taps, [])

    def test_no_rainbow_recheck_one_frame_starts_the_run(self):
        """The first frame (bomb panel + green pause) is the only read before the first tap."""
        from features import floors
        paused = self.frames("paused")[0]
        reads, taps = [], []

        def screen():
            reads.append(len(taps))
            return paused
        with mock.patch.object(floors, "_grainbow_shot"), \
                mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                mock.patch.object(floors, "_bomb_count", return_value=900), \
                mock.patch.object(floors, "current_floor", return_value=12), \
                mock.patch("features.metrics.record"):
            out = floors.grainbow_mark(screen, lambda x, y: taps.append((x, y)), lambda s: None, lambda m: None)
        self.assertIn("marked", out)
        self.assertEqual(reads[0], 0)
        self.assertEqual(sum(1 for r in reads if r == 0), 1, "one read before the first tap")

    def _probe_run(self, frames, mode="grainbow"):
        from features import floors
        tmp = tempfile.mkdtemp()
        reads, taps, logs = [], [], []
        seq = iter(frames)

        def screen():
            reads.append(len(taps))
            return next(seq, frames[-1])
        with mock.patch.object(floors, "SAMPLE_MODES", ("grainbow", "golden")), \
                mock.patch.object(floors.s, "TEMP_DIR", Path(tmp)), \
                mock.patch("features.drone_pause.classify", return_value=(mode, 0.0)), \
                mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                mock.patch.object(floors, "_bomb_count", return_value=900), \
                mock.patch.object(floors, "current_floor", return_value=12), \
                mock.patch("features.metrics.record") as rec:
            floors.grainbow_mark(screen, lambda x, y: taps.append((x, y)), lambda s: None, logs.append)
        samples = Path(tmp) / "rainbow_samples"
        labels = {p.name: sorted(f.name.split("_", 2)[2] for f in p.glob("*.png")) for p in samples.glob("*")}
        kinds = [c.args[1] for c in rec.call_args_list if c.args[0] == "rainbow_sample"]
        return reads, labels, kinds, logs

    def test_golden_sample_rainbow_still_on_the_first_frame(self):
        """Owner 2026-12-06: in G.Rainbow mode a rainbow still on the run's first frame
        (after the stream's three) is a paused, golden floor; no extra frame is read."""
        paused = self.frames("paused")
        reads, labels, kinds, logs = self._probe_run([paused[0]])
        self.assertEqual(sum(1 for r in reads if r == 0), 1, "one read before the first tap")
        self.assertEqual(list(labels), ["golden"])
        self.assertIn("1_detect.png", labels["golden"])
        self.assertIn("4_after.png", labels["golden"])
        self.assertEqual(kinds, ["12|golden"])
        self.assertTrue(any("sample: golden" in m for m in logs), logs)

    def test_cleared_sample_rainbow_gone(self):
        import cv2
        clear = cv2.imread(str(DATA.parent / "floors/autofire_on_mega.png"))
        with mock.patch("features.floors._found", side_effect=self._panel_found(clear)):
            _reads, labels, kinds, _logs = self._probe_run([clear])
        self.assertEqual((list(labels), kinds), (["cleared"], ["12|cleared"]))

    def _panel_found(self, _img):
        from features import floors
        real = floors._found

        def found(gray, tpl, roi, thr):
            if tpl == floors.EXP_BOMB:
                return {"found": True, "score": 1.0, "cx": 0, "cy": 0}
            return real(gray, tpl, roi, thr)
        return found

    def test_golden_floor_wears_the_plenty_pair(self):
        """Phase 4d: on a golden floor the Plenty pair goes on before Plenty
        fires (urgent: no hold) and the normal settle runs after the clear,
        after the after-shots."""
        from features import drone_suits, floors
        paused = self.frames("paused")[0]
        events, taps = [], []

        def settle(*_a, **kw):
            events.append(("urgent" if kw.get("urgent") else "after", len(taps)))
            want = _a[4]
            return {"status": "switched", "want": want, "hold_s": 0.0, "fails": 0, "why": ""}
        shots = []
        with mock.patch.object(floors, "SAMPLE_MODES", ("grainbow", "golden")), \
                mock.patch.object(floors.s, "SUIT_PROTOCOL_ACTUATE", True, create=True), \
                mock.patch("features.drone_pause.classify", return_value=("grainbow", 0.0)), \
                mock.patch.object(drone_suits, "settle", side_effect=settle), \
                mock.patch("features.ui_nav.where", return_value="mine"), \
                mock.patch.object(floors, "_grainbow_shot", side_effect=lambda st, stage, img: shots.append(
                    (stage, len(events)))), \
                mock.patch.object(floors, "_keep_sample"), \
                mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                mock.patch.object(floors, "_bomb_count", return_value=900), \
                mock.patch.object(floors, "current_floor", return_value=12), \
                mock.patch("features.metrics.record"):
            floors.grainbow_mark(lambda: paused, lambda x, y: taps.append((x, y)), lambda s: None,
                                 lambda m: None)
        B, AF = floors.AF_BOMBS, floors.AF_BUTTON
        self.assertEqual([e[0] for e in events], ["urgent"],
                         "one urgent settle before Plenty fires; no put-back row in 4d")
        # Transmuter shot (3 taps + off) done, then the suit, then Plenty selected and fired
        self.assertEqual(taps[:4], [B["transmuter"], AF, B["plenty"], AF])
        self.assertEqual(events[0][1], 4)
        self.assertEqual(taps[4:6], [B["plenty"], AF])
        self.assertEqual(dict(shots)["5_after"], 1)

    def test_golden_clear_suit_is_shadow_only_while_protocol_actuation_is_off(self):
        """Phase 4d: SUIT_PROTOCOL_ACTUATE is off by default. The golden-clear
        row still asks the table and journals the answer, but neither the pair
        nor the post-clear settle opens the Drones menu."""
        from features import drone_suits, floors
        paused = self.frames("paused")[0]
        taps, logs = [], []
        with mock.patch.object(floors, "SAMPLE_MODES", ("grainbow", "golden")), \
                mock.patch.object(floors.s, "SUIT_PROTOCOL_ACTUATE", False, create=True), \
                mock.patch("features.drone_pause.classify", return_value=("grainbow", 0.0)), \
                mock.patch.object(drone_suits, "settle") as settle, \
                mock.patch("features.ui_nav.where", return_value="mine"), \
                mock.patch.object(floors, "_grainbow_shot"), \
                mock.patch.object(floors, "_keep_sample"), \
                mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                mock.patch.object(floors, "_bomb_count", return_value=900), \
                mock.patch.object(floors, "current_floor", return_value=12), \
                mock.patch("features.metrics.record"):
            floors.grainbow_mark(lambda: paused, lambda x, y: taps.append((x, y)), lambda s: None,
                                 logs.append)
        settle.assert_not_called()
        trace = floors.last_trace
        self.assertFalse(trace["suit_actuate"])
        self.assertEqual(trace["suit_table"], ("chain", "midas"), trace)
        self.assertTrue(trace["suit_urgent"], trace)
        self.assertTrue(any("shadowed (SUIT_PROTOCOL_ACTUATE off)" in m for m in logs), logs)
        # The clear still runs Transmuter, then Plenty exactly as with a swap
        # (no menu visit, so no re-tap of the still-selected Plenty).
        self.assertEqual(taps[:4], [floors.AF_BOMBS["transmuter"], floors.AF_BUTTON,
                                    floors.AF_BOMBS["plenty"], floors.AF_BUTTON])

    def test_golden_clear_urgency_follows_the_chain_clear_row(self):
        """CodeRabbit F7 on PR #13: the golden-clear swap passes the strategy's
        own urgency (drones.chain_clear) instead of forcing it, so an owner who
        turned the row off gets the normal hold."""
        from features import drone_suits, floors
        paused = self.frames("paused")[0]
        for chain_clear, want_urgent in (("on", True), ("off", False)):
            with mock.patch.object(floors, "SAMPLE_MODES", ("grainbow", "golden")), \
                    mock.patch.object(floors.s, "SUIT_PROTOCOL_ACTUATE", True, create=True), \
                    mock.patch("features.drone_pause.classify", return_value=("grainbow", 0.0)), \
                    mock.patch("features.policy.drones.suit",
                               return_value=(("chain", "midas"), want_urgent, "golden clear")), \
                    mock.patch.object(drone_suits, "settle",
                                      return_value={"status": "switched", "want": ("chain", "midas"),
                                                    "hold_s": 0.0, "fails": 0, "why": ""}) as settle, \
                    mock.patch("features.ui_nav.where", return_value="mine"), \
                    mock.patch.object(floors, "_grainbow_shot"), \
                    mock.patch.object(floors, "_keep_sample"), \
                    mock.patch.object(floors, "_rainbow_gone", return_value=True), \
                    mock.patch.object(floors, "_bomb_count", return_value=900), \
                    mock.patch.object(floors, "current_floor", return_value=12), \
                    mock.patch("features.metrics.record"):
                floors.grainbow_mark(lambda: paused, lambda x, y: None, lambda s: None, lambda m: None)
            self.assertEqual(settle.call_args.kwargs["urgent"], want_urgent, chain_clear)

    def test_no_sample_in_rainbow_mode(self):
        paused = self.frames("paused")
        reads, labels, kinds, _logs = self._probe_run([paused[0]], mode="rainbow")
        self.assertEqual((sum(1 for r in reads if r == 0), labels, kinds), (1, {}, []))

    def test_guessed_floor_decides_nothing(self):
        """Owner: only fall back to safer actions - a stale or fallback floor changes nothing."""
        from features import floors
        on = {"grainbow_fire": {"enabled": True}}
        with mock.patch.object(floors.state, "workflows", on, create=True), \
                mock.patch.object(floors.state, "grainbow_release_until", 0.0, create=True), \
                mock.patch.object(floors.state, "current_floor", 30, create=True), \
                mock.patch.object(floors.state, "current_floor_stale", True, create=True), \
                mock.patch.object(floors.state, "floor_hold_until", floors.time.time() + 60, create=True):
            self.assertIsNone(floors.grainbow_hunting())
        with mock.patch("features.drone_pause.set_mode") as set_mode, \
                mock.patch("features.drone_pause.classify", return_value=("rainbow", 0.0)):
            floors._manage_drone_mode(None, None, None, self.frames("running")[0], None, lambda m: None)
        set_mode.assert_not_called()

    def test_reaction_follows_the_pause_mode_not_the_floor(self):
        """Snow (20:49 floor 59) keeps a paused floor moving: a lasting rainbow with a pause
        mode set queues the run; with the pause mode off nothing happens."""
        from features import catcher, star_catcher
        snow = self.frames("snow")
        frozen, motion = catcher.paused_rainbow(snow)
        self.assertFalse(frozen)
        self.assertGreater(motion, 150)
        queued = []
        with mock.patch.object(catcher, "_last", (snow, [0, 0, 0])), \
                mock.patch.object(star_catcher, "_grainbow", side_effect=queued.append):
            with mock.patch.object(star_catcher.drone_pause, "_last_mode", "off"), \
                    mock.patch.object(catcher, "rainbow_lasting", return_value=30.0):
                self.assertFalse(star_catcher.grainbow_check())
            with mock.patch.object(star_catcher.drone_pause, "_last_mode", "rainbow"):
                with mock.patch.object(catcher, "rainbow_lasting", return_value=0.0):
                    self.assertTrue(star_catcher.grainbow_check())      # first check: act at once
        self.assertEqual(len(queued), 1)
        self.assertIn("rainbow, motion", queued[0])
        with mock.patch.object(catcher, "_last", (self.frames("paused"), [0, 0, 0])), \
                mock.patch.object(star_catcher.drone_pause, "_last_mode", "grainbow"), \
                mock.patch.object(catcher, "rainbow_lasting", return_value=0.5), \
                mock.patch.object(star_catcher, "_grainbow", side_effect=queued.append):
            self.assertTrue(star_catcher.grainbow_check())              # frozen: at once
        self.assertIn("frozen", queued[1])

    def test_pause_mode_stays_on_while_a_rainbow_shows(self):
        from features import floors
        snow, logs = self.frames("snow")[0], []
        with mock.patch("features.drone_pause.classify", return_value=("rainbow", 0.0)), \
                mock.patch("features.drone_pause.set_mode") as set_mode:
            floors._manage_drone_mode(lambda: snow, None, None, snow, False, logs.append)
        set_mode.assert_not_called()
        self.assertIn("left on", logs[0])

if __name__ == "__main__":
    unittest.main()


class DronesBelowFloorTest(unittest.TestCase):
    """Owner 2026-12-12: drones paused below DRONE_PAUSE_BELOW_FLOOR unless
    Grainbow is on (drones interfere with the auto bomber)."""

    def want(self, floor, exact=True, setting=55, rainbow=False):
        from unittest import mock
        from features import floors
        from features.policy import strategy
        acts = frozenset({"rainbow"} if rainbow else set())
        with mock.patch.object(floors.s, "DRONE_PAUSE_BELOW_FLOOR", setting, create=True), \
                mock.patch.object(floors.policy, "current",
                                  return_value=mock.Mock(activities=acts)):
            return floors.drones_wanted(floor, exact)

    def test_rule(self):
        self.assertEqual(self.want(30), "paused")
        self.assertEqual(self.want(54), "paused")
        self.assertEqual(self.want(55), "running")
        self.assertEqual(self.want(62), "running")
        self.assertIsNone(self.want(30, exact=None))              # guessed floor: leave it
        self.assertEqual(self.want(30, rainbow=True), "running")  # Grainbow on
        self.assertEqual(self.want(30, setting=0), "running")     # off: the old rule

    def test_transmuter_on_auto_keeps_drones(self):
        """Owner 2026-12-12: the Transmuter does no damage; with it on auto-fire
        paused drones would clear nothing."""
        from unittest import mock
        from features import floors
        with mock.patch.object(floors.s, "DRONE_PAUSE_BELOW_FLOOR", 55, create=True), \
                mock.patch.object(floors.policy, "current", return_value=mock.Mock(activities=frozenset())):
            self.assertEqual(floors.drones_wanted(30, True, "transmuter"), "running")
            self.assertEqual(floors.drones_wanted(30, True, "plenty"), "paused")

    def test_fix_toggles_pauses_the_right_toggle(self):
        from unittest import mock
        taps = []
        looks = iter(["running", "paused"])
        with mock.patch.object(dp, "toggle_state",
                               side_effect=lambda name, img: next(looks) if name == "right" else None):
            dp.fix_toggles(lambda: "img", lambda x, y: taps.append((x, y)), lambda s: None,
                                    "img", lambda m: None, want={"chain": None, "right": "paused"})
        self.assertEqual(taps, [dp.TOGGLES["right"]["button"]])


class DronesOnBeforeLeavingTest(unittest.TestCase):
    """Owner 2026-12-12: drones back on before any tap that leaves the mine
    (core.tapper leave hook), never while the owner's pause is on."""

    def setUp(self):
        from features import floors
        self.floors = floors
        self.saved = floors._drones_paused

    def tearDown(self):
        self.floors._drones_paused = self.saved

    def test_leave_boxes(self):
        from core import tapper
        for xy in ((450, 1508), (100, 1511), (765, 1512), (816, 1407), (843, 1027)):
            self.assertTrue(tapper.leaves_mine(*xy), xy)
        for xy in ((816, 1302), (681, 1073), (430, 810), (658, 1413), (843, 660)):
            self.assertFalse(tapper.leaves_mine(*xy), xy)
        self.assertIs(tapper._leave_hook, self.floors._leave_mine_hook)

    def run_resume(self, panel_open=True, look="paused", paused_owner=False, on_mine=True):
        import config.app_state as state
        f = self.floors
        f._drones_paused = True
        img = np.zeros((1600, 900, 3), np.uint8)
        taps = []
        panel = {"open": panel_open}

        def found(gray, tpl, roi, thr):
            if tpl == f.EXP_BOMB:
                return {"found": panel["open"]}
            return {"found": True, "cx": 816, "cy": 1302}

        def tap(x, y):
            taps.append((x, y))
            panel["open"] = not panel["open"] if (x, y) == (816, 1302) else panel["open"]
        with mock.patch.object(f, "on_mine", return_value=on_mine), \
                mock.patch.object(f, "_found", side_effect=found), \
                mock.patch.object(dp, "right_state", return_value=look), \
                mock.patch.object(dp, "fix_toggle", side_effect=lambda *a, **k: taps.append("toggle") or True), \
                mock.patch.object(state, "automation_paused", paused_owner, create=True):
            ok = f.resume_drones_for_leaving(lambda m: None, lambda: img, tap, lambda s: None)
        return ok, taps

    def test_panel_open_toggle_only(self):
        ok, taps = self.run_resume()
        self.assertTrue(ok)
        self.assertEqual(taps, ["toggle"])
        self.assertFalse(self.floors._drones_paused)
        # Phase 4c: the drone table's "leaving the mine: running" row is the
        # authority this hook acts on (owner 2026-12-12).
        self.assertEqual(self.floors.last_trace.get("right_leave"), "running")
        self.assertIn("leaving the mine", self.floors.last_trace.get("right_leave_because", ""))

    def test_panel_closed_opens_toggles_and_closes(self):
        ok, taps = self.run_resume(panel_open=False)
        self.assertTrue(ok)
        self.assertEqual(taps, [(816, 1302), "toggle", (816, 1302)])

    def test_no_taps_when_paused_by_owner_or_off_the_mine_or_not_paused(self):
        self.assertEqual(self.run_resume(paused_owner=True), (False, []))
        self.assertEqual(self.run_resume(on_mine=False), (False, []))
        self.floors._drones_paused = False
        self.assertFalse(self.floors.resume_drones_for_leaving(lambda m: None, lambda: None, None))

    def test_tap_runs_the_hook_once(self):
        from core import tapper
        calls = []
        with mock.patch.object(tapper, "_leave_hook", lambda x, y: calls.append((x, y)) or tapper.tap(816, 1302)), \
                mock.patch.object(tapper, "send_input"), mock.patch.object(tapper.stuck_guard, "note_tap"):
            tapper.tap(450, 1508)
            tapper.tap(430, 810)
        self.assertEqual(calls, [(450, 1508)])
