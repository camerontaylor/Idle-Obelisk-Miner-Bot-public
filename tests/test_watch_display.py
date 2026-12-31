"""Hit and lateness record for workflows (docs/WATCHERS_PROPOSAL.md):
hits are counted per run, per day, for every workflow, and survive a restart."""
import json
from pathlib import Path
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch

import features
import test_triggers

TAP = {"type": "tap_xy", "x": 1, "y": 2}
IF_OK = {"type": "if", "branches": [{"condition": {"kind": "last_step_ok"}, "steps": [dict(TAP, x=5)]}]}


class WatchDisplayTests(unittest.TestCase):
    setUp = test_triggers.TriggerQueueTests.setUp

    def run_due(self, slug, wf):
        if "triggers" not in wf:
            wf = {**wf, "triggers": [{"every_s": 60}]}
        self.w.cfg_wf.WORKFLOWS[slug] = wf
        self.w._ensure_runtime_entry(slug, wf)
        rt = self.w.state.workflows[slug]
        rt["enabled"] = True
        rt["next_due_ts"] = time.time() - 1
        self.w._scheduler_tick()
        return rt

    def test_a_matched_top_level_if_is_a_hit_for_every_workflow(self):
        rt = self.run_due("watched", {"steps": [TAP, IF_OK]})
        self.assertEqual(rt["hits_today"], 1)
        self.assertEqual(rt["last_hit"], "ran")            # the condition is for the log only
        self.assertTrue(any("hit (if last_step_ok)" in m for m in self.logs), self.logs)
        self.assertGreater(rt["last_hit_ts"], 0)
        rt = self.run_due("watched", self.w.cfg_wf.WORKFLOWS["watched"])
        self.assertEqual(rt["hits_today"], 2)
        plain = self.run_due("plain", {"steps": [TAP, IF_OK]})
        self.assertEqual(plain["hits_today"], 1)

    def test_a_run_without_a_hit_changes_nothing_and_a_new_day_restarts_the_count(self):
        miss = {"type": "if", "branches": [{"condition": {"kind": "last_step_failed"}, "steps": [TAP]}]}
        rt = self.run_due("watched", {"steps": [TAP, miss]})
        self.assertNotIn("last_hit_ts", rt)
        rt.update(hits_day="2000-01-01", hits_today=7)
        self.run_due("watched", {"steps": [TAP, IF_OK]})
        self.assertEqual(rt["hits_today"], 1)

    def test_hits_inside_a_called_helper_if_do_not_count(self):
        self.w.cfg_wf.WORKFLOWS["helper"] = {"steps": [TAP, IF_OK]}
        rt = self.run_due("watched", {"steps": [{"type": "call_workflow", "target": "helper"}]})
        self.assertNotIn("last_hit_ts", rt)

    def test_check_steps_report_hits(self):
        from features import arbiter, beliefs
        from features.actuators import floor as floor_actuator
        floors = types.SimpleNamespace(manage_autofire=Mock(return_value="switched to exp"),
                                       )
        self.w._game_io = lambda: (Mock(), Mock(), Mock())
        claim = {"activity": "target_farm", "floor": 19, "expires": None, "why": "test"}
        # The current floor is read exactly, so the move needs no panel read first.
        known = {"floor": beliefs.Belief(41, "test", time.time(), True)}
        with patch.object(features, "floors", floors, create=True), \
                patch.object(beliefs, "snapshot", return_value=known), \
                patch.object(arbiter, "decide", return_value=Mock(claim=claim)), \
                patch.object(floor_actuator, "reconcile", return_value="moved to floor 19"):
            rt = self.run_due("floor_manager", {"steps": [{"type": "star_floor"}]})
            self.assertEqual(rt["last_hit"], "floor claim: moved to floor 19")
            floor_actuator.reconcile.return_value = "on a star floor"
            rt = self.run_due("floor_manager", {
                                                "steps": [{"type": "star_floor"}, {"type": "exp_autofire"}]})
            self.assertEqual((rt["hits_today"], rt["last_hit"]), (2, "auto-fire switched to exp"))
            floors.manage_autofire.return_value = "exp already on auto-fire"
            self.run_due("floor_manager", self.w.cfg_wf.WORKFLOWS["floor_manager"])
            self.assertEqual(rt["hits_today"], 2)

    def test_lateness_of_a_watch_workflow_is_recorded_and_logged_when_large(self):
        wf = {"steps": [TAP], "triggers": [{"every_s": 60}]}
        self.w.cfg_wf.WORKFLOWS["watched"] = wf
        self.w._ensure_runtime_entry("watched", wf)
        rt = self.w.state.workflows["watched"]
        rt.update(enabled=True, next_due_ts=time.time() - 45)
        self.w._scheduler_tick()
        self.assertGreaterEqual(rt["last_late_s"], 45)
        self.assertGreaterEqual(rt["late_max_today_s"], 45)
        self.assertTrue(any("watched: started" in m and "late" in m for m in self.logs), self.logs)
        rt.update(next_due_ts=time.time() - 1)
        self.logs.clear()
        self.w._scheduler_tick()
        self.assertLess(rt["last_late_s"], 30)
        self.assertGreaterEqual(rt["late_max_today_s"], 45)
        self.assertFalse(any("late" in m for m in self.logs))

    def test_lateness_counts_busy_retries_from_the_first_due_time(self):
        wf = {"steps": [TAP], "triggers": [{"every_s": 60}]}
        self.w.cfg_wf.WORKFLOWS["watched"] = wf
        self.w._ensure_runtime_entry("watched", wf)
        rt = self.w.state.workflows["watched"]
        rt.update(enabled=True, next_due_ts=time.time() - 40)
        with self.w.state.ingame_action_lock:
            self.w._scheduler_tick()                     # busy: retry in 10 s
        self.assertNotIn("last_late_s", rt)
        rt["next_due_ts"] = time.time() - 1              # the retry is due
        self.w._scheduler_tick()
        self.assertGreaterEqual(rt["last_late_s"], 40)   # measured from the first due time
        self.assertNotIn("late_origin_ts", rt)

    def test_hits_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.w.s.TEMP_DIR = Path(tmp)
            rt = self.run_due("watched", {"steps": [TAP, IF_OK]})
            self.assertTrue((Path(tmp) / "watch_hits.json").exists())
            saved = dict(rt)
            self.w.state.workflows = {"watched": self.w._new_runtime_entry({})}
            self.w._load_hits()
            restored = self.w.state.workflows["watched"]
            for key in ("last_hit_ts", "last_hit", "hits_day", "hits_today"):
                self.assertEqual(restored[key], saved[key], key)

    def test_the_shown_hit_never_names_a_condition(self):
        condition = "if template_visible('pins/craft_pin_tpl' thr=0.9)"
        self.assertEqual(self.w._shown_hit([condition, "bought Gild Statues 9"]), "bought Gild Statues 9")
        # The close-menu check still reads the condition from the run's own notes.
        self.w._run_hits[:] = ["if template_visible('menu/close_menu_tpl' thr=0.9)"]
        self.addCleanup(self.w._run_hits.clear)
        self.assertTrue(self.w._only_close_menu_hit())
        with tempfile.TemporaryDirectory() as tmp:         # saved by a bot from before 2026-12-31
            self.w.s.TEMP_DIR = Path(tmp)
            (Path(tmp) / "watch_hits.json").write_text(json.dumps(
                {"watched": {"last_hit_ts": 5.0, "last_hit": condition, "hits_day": "x", "hits_today": 3}}))
            self.w.state.workflows = {"watched": self.w._new_runtime_entry({})}
            self.w._load_hits()
            self.assertEqual(self.w.state.workflows["watched"]["last_hit"], "ran")

    def test_feature_hits_share_the_record_and_throttle_star_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.w.s.TEMP_DIR = Path(tmp)
            self.w.state.watch_hits = {}
            self.w._hits_last_save_ts = 0.0
            self.assertTrue(self.w.record_watch_hit(
                "star_catcher", count=2, reason="tapped 2 stars", min_interval_s=5.0))
            self.assertFalse(self.w.record_watch_hit(
                "star_catcher", count=1, reason="tapped 1 star", min_interval_s=5.0))
            saved = json.loads((Path(tmp) / "watch_hits.json").read_text())
            self.assertEqual(saved["@stars"]["hits_today"], 2)
            self.w.state.watch_hits = {}
            self.w.state.workflows = {}
            self.w._load_hits()
            star = self.w.state.watch_hits["@stars"]
            # The third tap was inside the 5 s throttle, so only the first two were saved.
            self.assertEqual((star["hits_today"], star["last_hit"]), (2, "tapped 2 stars"))
            self.assertGreater(star["last_hit_ts"], 0)

    def test_star_hit_throttle_window_ends(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.w.s.TEMP_DIR = Path(tmp)
            self.w.state.watch_hits = {}
            self.w._hits_last_save_ts = 0.0
            self.assertTrue(self.w.record_watch_hit("star_catcher", count=1, min_interval_s=5.0))
            self.w._hits_last_save_ts -= 5.0
            self.assertTrue(self.w.record_watch_hit("star_catcher", count=1, min_interval_s=5.0))
            self.assertEqual(self.w.state.watch_hits["@stars"]["hits_today"], 2)

    def test_feature_hit_keys_do_not_collide_with_same_named_workflows(self):
        for slug, key in (("star_catcher", "@stars"),):
            with self.subTest(slug=slug), tempfile.TemporaryDirectory() as tmp:
                self.w.s.TEMP_DIR = Path(tmp)
                self.w.state.watch_hits = {}
                self.w._hits_last_save_ts = 0.0
                rt = self.run_due(slug, {"steps": [TAP, IF_OK]})
                self.assertEqual(rt["hits_today"], 1)
                self.assertTrue(self.w.record_watch_hit(slug, count=1, reason="feature hit"))
                saved = json.loads((Path(tmp) / "watch_hits.json").read_text())
                self.assertEqual(saved[slug]["hits_today"], 1)
                self.assertEqual(saved[key]["hits_today"], 1)
                self.w.state.watch_hits = {}
                self.w.state.workflows = {slug: self.w._new_runtime_entry({})}
                self.w._load_hits()
                self.assertEqual(self.w.state.workflows[slug]["hits_today"], 1)
                self.assertEqual(self.w.state.watch_hits[key]["hits_today"], 1)


if __name__ == "__main__":
    unittest.main()
