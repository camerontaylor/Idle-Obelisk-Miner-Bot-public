"""Dashboard state additions for the unified list and Home runtime line."""
import datetime
import types
import unittest
from unittest.mock import patch

import config.app_state as state
import config.config_workflows as workflow_config
from config.workflow_summaries import SUMMARIES
from web import state_builder


class TriggerTextTests(unittest.TestCase):
    def test_watcher_text_comes_from_the_watch_list_and_timer_is_added_once(self):
        says = {"freebie_gauge": "the freebie gauge is nearly full",
                "lootbug_visible": "a Lootbug is visible"}
        self.assertEqual(
            state_builder._trigger_text(
                [{"watcher": "freebie_gauge"}, {"every_s": 10800}, {"watcher": "lootbug_visible"}],
                says),
            "when the freebie gauge is nearly full, when a Lootbug is visible, or every 3 h")
        self.assertEqual(
            state_builder._trigger_text(
                [{"watcher": "freebie_gauge"}, {"every_s": 10800}], says),
            "when the freebie gauge is nearly full, or every 3 h")
        self.assertEqual(
            state_builder._trigger_text(
                [{"watcher": "freebie_gauge"}, {"watcher": "lootbug_visible"}], says),
            "when the freebie gauge is nearly full or when a Lootbug is visible")
        self.assertEqual(state_builder._trigger_text([{"watcher": "unknown"}], says),
                         "when unknown")
        self.assertEqual(state_builder._trigger_text([{"every_s": 60}], says), "every 1 min")
        self.assertEqual(state_builder._trigger_text([], says), "on demand")

    def test_shipped_trigger_text_uses_one_final_or_and_short_watcher_phrases(self):
        says = state_builder._watcher_says()
        defs = workflow_config._DEFAULT_WORKFLOWS
        text = {slug: state_builder._trigger_text(wf.get("triggers") or [], says)
                for slug, wf in defs.items()}
        self.assertEqual(text["floor_manager"],
                         "when a star buff started, when the star buff on this floor ended, "
                         "when the star sign rotated, when the bot started, or every 30 s")
        self.assertEqual(text["freebies"],
                         "when the freebie gauge is nearly full, or every 3 h")
        self.assertEqual(text["auto_prestige"],
                         "when the level reached the prestige target, or every 1 min")
        self.assertEqual(text["buff_totem"], "when a Bomb Recharge buff started")
        self.assertEqual(text["lootbug"],
                         "when a Lootbug, its Buy box or banked Lootbugs are visible")
        self.assertEqual(text["craft_and_buy"], "every 5 min")  # owner 2027-01-01, setting CRAFT_EVERY_MIN

    def test_every_shipped_workflow_has_a_plain_summary(self):
        self.assertEqual(set(SUMMARIES), set(workflow_config._DEFAULT_WORKFLOWS))
        for slug, text in SUMMARIES.items():
            with self.subTest(slug=slug):
                self.assertNotRegex(text, r"[a-z]/[a-z]|_|\d{4}-\d\d")
                self.assertTrue(text.endswith("."))

    def test_interval_words(self):
        for seconds, text in ((30, "30 s"), (60, "1 min"), (900, "15 min"),
                              (10800, "3 h"), (1.5, "1.5 s")):
            with self.subTest(seconds=seconds):
                self.assertEqual(state_builder._fmt_trigger_interval(seconds), text)

    def test_watcher_says_reads_the_watch_list(self):
        fake = [types.SimpleNamespace(name="stars", says="taps moving stars"),
                types.SimpleNamespace(name="freebie_gauge", says="the freebie gauge is nearly full")]
        with patch("features.watch_list.watchers", return_value=fake):
            self.assertEqual(state_builder._watcher_says(),
                             {"stars": "taps moving stars",
                              "freebie_gauge": "the freebie gauge is nearly full"})


class FrameAgeTests(unittest.TestCase):
    def test_frame_age_rounds_and_turns_infinity_or_failure_into_none(self):
        with patch("core.frames.age", return_value=1.234):
            self.assertEqual(state_builder._frame_age(), 1.2)
        with patch("core.frames.age", return_value=float("inf")):
            self.assertIsNone(state_builder._frame_age())
        with patch("core.frames.age", side_effect=RuntimeError("no frames")):
            self.assertIsNone(state_builder._frame_age())


class StateDictTests(unittest.TestCase):
    def test_workflow_trigger_text_helper_hits_and_shared_feature_hits(self):
        today = datetime.date.today().isoformat()
        defs = {
            "freebies": {"name": "Freebies", "order": 1,
                         "triggers": [{"watcher": "freebie_gauge"}, {"every_s": 10800}],
                         "steps": [{"type": "tap"}]},
            "helper": {"name": "Helper", "order": 2, "triggers": [],
                       "steps": [{"type": "tap"}]},
            "caller": {"name": "Caller", "order": 3, "triggers": [{"every_s": 60}],
                       "steps": [{"type": "call_workflow", "target": "helper"}]},
        }
        runtime = {
            "freebies": {"enabled": True, "last_hit_ts": 100.0, "last_hit": "claimed 3",
                         "hits_day": today, "hits_today": 6},
            "helper": {"enabled": True},
        }
        patches = [
            patch.object(workflow_config, "WORKFLOWS", defs),
            patch.object(state, "workflows", runtime),
            patch.object(state, "workflows_running", None),
            patch.object(state, "workflows_reload_status", "idle"),
            patch.object(state, "workflows_reload_error", ""),
            patch.object(state, "star_catcher_enabled", True),
            patch.object(state, "star_catcher_taps", 500),
            patch.object(state, "watch_hits", {
                "@stars": {"last_hit_ts": 101.0, "last_hit": "tapped 2 stars",
                           "hits_day": today, "hits_today": 212},
            }),
            patch.object(state_builder, "_watcher_says",
                         return_value={"freebie_gauge": "the freebie gauge is nearly full"}),
            patch.object(state_builder, "_frame_age", return_value=0.4),
            patch("features.workflows.trigger_snapshot", return_value={}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        data = state_builder.build_state_dict()
        self.assertTrue(data["started"])
        self.assertEqual(data["frame_age_s"], 0.4)
        rows = {row["slug"]: row for row in data["workflows"]}
        self.assertEqual(rows["freebies"]["trigger_text"],
                         "when the freebie gauge is nearly full, or every 3 h")
        self.assertNotIn("helper", rows["freebies"])
        self.assertNotIn("helper", rows["helper"])
        self.assertEqual(rows["freebies"]["hits_today"], 6)
        self.assertEqual(rows["freebies"]["last_hit"], "claimed 3")
        self.assertEqual(data["star_catcher"]["taps"], 500)
        self.assertEqual(data["star_catcher"]["hits_today"], 212)
        self.assertEqual(data["star_catcher"]["last_hit_ts"], 101.0)
        self.assertEqual(data["star_catcher"]["last_hit"], "tapped 2 stars")
        self.assertNotIn("taps_today", data["star_catcher"])
        self.assertNotIn("smart_craft", data)

    def test_feature_hits_reset_when_the_saved_day_is_older(self):
        today = datetime.date.today().isoformat()
        with patch.object(state, "workflows", {}), \
                patch.object(state, "watch_hits", {"@stars": {
                    "last_hit_ts": 10.0, "hits_day": "2000-01-01", "hits_today": 9}}):
            self.assertEqual(state_builder._hit_fields(
                state.watch_hits["@stars"], today),
                {"last_hit_ts": 10.0, "last_hit": "", "hits_today": 0})


if __name__ == "__main__":
    unittest.main()
