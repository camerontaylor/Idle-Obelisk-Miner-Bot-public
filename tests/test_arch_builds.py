"""The named Archaeology builds (config/arch_builds.py): the two candidate
stat splits the dashboard's buttons set, and what the file refuses."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from config import arch_builds as store  # noqa: E402

SPLIT = {"Str": 12, "Agi": 3, "Per": 25, "Int": 0, "Luck": 25}
DEEP = {"Str": 27, "Agi": 13, "Per": 0, "Int": 0, "Luck": 25}


class _Fake(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        store.PATH = str(Path(self._tmp.name) / "arch_builds.json")
        store._cache.update(stamp=None, builds=None, error="")

    def tearDown(self):
        store.PATH = None
        store._cache.update(stamp=None, builds=None, error="")
        self._tmp.cleanup()

    def write(self, text):
        with open(store.PATH, "w") as fh:
            fh.write(text)


class StoreTests(_Fake):
    def test_no_file_means_no_build_and_no_error(self):
        builds = store.current()
        self.assertEqual(sorted(builds), sorted(store.BUILD_NAMES))
        self.assertIsNone(builds["farming"]["split"])
        self.assertEqual(store.error(), "")

    def test_each_build_knows_the_target_it_is_for(self):
        builds = store.current()
        self.assertEqual(builds["farming"]["target"], "mythic")
        self.assertEqual(builds["depth"]["target"], "reach")

    def test_a_saved_build_comes_back(self):
        store.set_build("farming", {"split": SPLIT, "points": 65, "source": "search"})
        build = store.current()["farming"]
        self.assertEqual(build["split"], SPLIT)
        self.assertEqual(build["points"], 65)
        self.assertTrue(build["updated_at"])

    def test_setting_one_build_leaves_the_other_alone(self):
        store.set_build("farming", {"split": SPLIT})
        store.set_build("depth", {"split": DEEP})
        self.assertEqual(store.current()["farming"]["split"], SPLIT)
        self.assertEqual(store.current()["depth"]["split"], DEEP)

    def test_a_changed_file_is_read_again_without_a_restart(self):
        store.set_build("farming", {"split": SPLIT})
        self.assertEqual(store.current()["farming"]["split"], SPLIT)
        self.write(json.dumps({"builds": {"farming": {"split": DEEP}}}))
        self.assertEqual(store.current()["farming"]["split"], DEEP)

    def test_a_broken_file_keeps_the_last_good_one_and_says_why(self):
        store.set_build("farming", {"split": SPLIT})
        self.write("{ not json")
        self.assertEqual(store.current()["farming"]["split"], SPLIT)
        self.assertIn("arch_builds.json is not used", store.error())

    def test_set_build_refuses_while_the_file_is_broken(self):
        """load() hands back the last good builds when the file does not
        validate, so merging into them and saving would wipe out whatever the
        owner was in the middle of writing - and a finished search would do it
        unprompted."""
        store.set_build("farming", {"split": SPLIT})
        self.write("{ not json")
        with self.assertRaises(ValueError) as caught:
            store.set_build("depth", {"split": DEEP})
        self.assertIn("arch_builds.json is not used", str(caught.exception))
        self.assertEqual(open(store.PATH).read(), "{ not json")

    def test_set_build_stamps_the_time_it_was_written(self):
        store.set_build("farming", {"split": SPLIT, "updated_at": "1999-01-01T00:00:00"})
        self.assertNotEqual(store.current()["farming"]["updated_at"], "1999-01-01T00:00:00")


class ValidationTests(_Fake):
    def refuse(self, builds, text):
        with self.assertRaises(ValueError) as caught:
            store.save(builds)
        self.assertIn(text, str(caught.exception))

    def test_an_unknown_build_is_refused(self):
        self.refuse({"xp": {"split": SPLIT}}, "builds.xp: unknown build")

    def test_an_unknown_field_is_refused(self):
        self.refuse({"farming": {"split": SPLIT, "buys": []}}, "builds.farming.buys: unknown field")

    def test_a_split_must_name_every_stat(self):
        self.refuse({"farming": {"split": {"Str": 1}}}, "builds.farming.split")

    def test_rates_must_be_numbers(self):
        self.refuse({"farming": {"split": SPLIT, "rates": {"mythic": "a lot"}}},
                    "builds.farming.rates.mythic")

    def test_points_must_be_a_whole_number(self):
        self.refuse({"farming": {"split": SPLIT, "points": 1.5}}, "builds.farming.points")

    def test_a_note_must_be_text(self):
        self.refuse({"farming": {"split": SPLIT, "note": 7}}, "builds.farming.note")

    def test_set_build_refuses_an_unknown_name(self):
        with self.assertRaises(ValueError) as caught:
            store.set_build("deep", {"split": SPLIT})
        self.assertIn("unknown build", str(caught.exception))

    def test_a_build_with_no_split_is_allowed(self):
        store.save({"farming": {"note": "not worked out yet"}})
        self.assertIsNone(store.current()["farming"]["split"])

    def test_a_refused_save_changes_nothing_on_disk(self):
        store.set_build("farming", {"split": SPLIT})
        with self.assertRaises(ValueError):
            store.save({"farming": {"split": SPLIT}, "xp": {}})
        self.assertEqual(store.current()["farming"]["split"], SPLIT)


class ApiTests(unittest.TestCase):
    """PUT /api/arch/builds and POST /api/arch/build/<name>: the two buttons
    on the dashboard's Archaeology tab."""

    def setUp(self):
        from flask import Flask
        from config import arch_plan
        from features import arch_actions, arch_search, archaeology, run_tracker
        from web import arch_api
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        store.PATH = str(root / "arch_builds.json")
        store._cache.update(stamp=None, builds=None, error="")
        arch_plan.PATH = str(root / "arch_plan.json")
        arch_plan._cache.update(stamp=None, plan=None, error="")
        self.plan = arch_plan
        self.addCleanup(self._reset)
        for target, name, value in ((run_tracker, "prestiged_at", lambda: 0.0),
                                    (arch_api, "_log", lambda _t: None),
                                    (arch_actions, "OUT_DIR", root),
                                    (arch_search, "OUT_DIR", root),
                                    (archaeology, "OUT_DIR", root)):
            patched = mock.patch.object(target, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.queued = []
        queue = mock.patch.object(arch_api, "_queue_apply",
                                  lambda: self.queued.append("arch_apply") or True)
        queue.start()
        self.addCleanup(queue.stop)
        app = Flask(__name__)
        app.register_blueprint(arch_api.arch_bp)
        self.client = app.test_client()

    def _reset(self):
        store.PATH = None
        store._cache.update(stamp=None, builds=None, error="")
        self.plan.PATH = None
        self.plan._cache.update(stamp=None, plan=None, error="")
        self._tmp.cleanup()

    def put(self, builds):
        return self.client.put("/api/arch/builds", json={"builds": builds})

    def test_the_plan_answer_carries_the_builds(self):
        self.put({"farming": {"split": SPLIT}})
        body = self.client.get("/api/arch/plan").get_json()
        self.assertEqual(body["builds"]["farming"]["split"], SPLIT)
        self.assertEqual(body["build_names"], list(store.BUILD_NAMES))
        self.assertEqual(body["builds_error"], "")

    def test_setting_a_build_writes_the_plan_and_the_remainder(self):
        self.put({"farming": {"split": SPLIT}})
        body = self.client.post("/api/arch/build/farming", json={}).get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["plan"]["split"], SPLIT)
        # Without it a build worked out for 65 points leaves every later
        # level-up unspent, and a point placed by hand is tapped back out.
        self.assertEqual(body["plan"]["remainder"], "Str")
        self.assertEqual(self.queued, ["arch_apply"])

    def test_setting_a_build_leaves_the_rest_of_the_plan_alone(self):
        self.client.put("/api/arch/plan", json={"plan": {"enabled": True, "max_buys_per_run": 7}})
        self.put({"depth": {"split": DEEP}})
        body = self.client.post("/api/arch/build/depth", json={}).get_json()
        self.assertEqual(body["plan"]["split"], DEEP)
        self.assertTrue(body["plan"]["enabled"])
        self.assertEqual(body["plan"]["max_buys_per_run"], 7)

    def test_a_build_with_no_split_cannot_be_set(self):
        answer = self.client.post("/api/arch/build/farming", json={})
        self.assertEqual(answer.status_code, 400)
        self.assertIn("no split", answer.get_json()["error"])
        self.assertEqual(self.queued, [])

    def test_a_broken_builds_file_says_so_rather_than_blaming_the_optimizer(self):
        """Every build reads as "not worked out yet" when the file does not
        load, and running the optimizer would not fix it: its own write loads
        the same file."""
        self.put({"farming": {"split": SPLIT}})
        with open(store.PATH, "w") as fh:
            fh.write("{ not json")
        answer = self.client.post("/api/arch/build/depth", json={})
        self.assertEqual(answer.status_code, 400)
        self.assertIn("arch_builds.json is not used", answer.get_json()["error"])

    def test_an_unknown_build_is_refused(self):
        answer = self.client.post("/api/arch/build/xp", json={})
        self.assertEqual(answer.status_code, 400)
        self.assertIn("unknown build", answer.get_json()["error"])

    def test_a_refused_put_changes_nothing(self):
        self.put({"farming": {"split": SPLIT}})
        answer = self.put({"farming": {"split": SPLIT}, "xp": {}})
        self.assertEqual(answer.status_code, 400)
        body = self.client.get("/api/arch/plan").get_json()
        self.assertEqual(body["builds"]["farming"]["split"], SPLIT)

    def test_the_plan_answer_says_what_the_optimizer_is_doing(self):
        body = self.client.get("/api/arch/plan").get_json()
        self.assertEqual(body["search"]["state"], "none")
        self.assertIn("no Archaeology read yet", body["search"]["read_problem"])


if __name__ == "__main__":
    unittest.main()
