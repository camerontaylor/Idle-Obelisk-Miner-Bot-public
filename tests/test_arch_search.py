"""Running the stat optimizer from the dashboard (features/arch_search.py).

The optimizer itself is not run here: a stub in place of
tools/arch_optimizer.py writes the result file the real one writes, so these
tests cover the part that can go wrong - one run at a time, a result that
belongs to this run, the winners reaching the builds, and a read that is not
worth searching on.
"""
import json
import os
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from config import arch_builds  # noqa: E402
from features import arch_search  # noqa: E402

# One finalist list per target, as `search --json` writes it.
RESULT = {
    "version": 1, "at": "2026-12-28T15:00:00", "points": 65, "final_runs": 3000,
    "targets": ["mythic", "reach"],
    "best": {
        "mythic": [
            {"split": {"Str": 12, "Agi": 3, "Per": 25, "Int": 0, "Luck": 25},
             "rates": {"mythic": 0.31, "legendary": 1.18, "floor": 43.7, "reach": 0.0}},
            {"split": {"Str": 15, "Agi": 0, "Per": 25, "Int": 0, "Luck": 25},
             "rates": {"mythic": 0.30, "legendary": 1.13, "floor": 43.0, "reach": 0.0}},
        ],
        "reach": [
            {"split": {"Str": 27, "Agi": 13, "Per": 0, "Int": 0, "Luck": 25},
             "rates": {"mythic": 0.23, "legendary": 0.78, "floor": 51.4, "reach": 0.034}},
        ],
    },
}

STUB = textwrap.dedent("""
    import json, sys
    args = sys.argv
    out = args[args.index('--json') + 1]
    json.dump(json.load(open(RESULT_PATH)), open(out, 'w'))
""")


class _Fake(unittest.TestCase):
    """A checkout whose tools/arch_optimizer.py is a stub."""

    RESULT = RESULT

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        (root / "tools").mkdir()
        (root / "result.json").write_text(json.dumps(self.RESULT))
        (root / "tools" / "arch_optimizer.py").write_text(
            f"RESULT_PATH = {str(root / 'result.json')!r}\n" + STUB)
        self.root = root
        for module, name, value in ((arch_search, "BASE_DIR", root),
                                    (arch_search, "OUT_DIR", root / "search")):
            patched = mock.patch.object(module, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        arch_builds.PATH = str(root / "arch_builds.json")
        arch_builds._cache.update(stamp=None, builds=None, error="")
        self.addCleanup(lambda: (setattr(arch_builds, "PATH", None),
                                 arch_builds._cache.update(stamp=None, builds=None, error="")))
        self.ok = mock.patch.object(arch_search, "read_problem", lambda: "")
        self.ok.start()
        self.addCleanup(self.stop_ok)

    def stop_ok(self):
        """Put the real read check back. Idempotent: ReadTests wants it back
        during its own setUp, and mock refuses a second stop()."""
        if self.ok is not None:
            self.ok.stop()
            self.ok = None

    def tearDown(self):
        self._tmp.cleanup()

    def wait(self, want="done", timeout=20.0):
        end = time.time() + timeout
        while time.time() < end:
            state = arch_search.status()
            if state["state"] == want:
                return state
            time.sleep(0.05)
        self.fail(f"the search never reached {want!r}: {arch_search.status()}")


class ArgumentTests(_Fake):
    """What start() refuses before it spawns anything. No subprocess, so
    these run on every platform CI covers."""

    def test_nothing_has_run_yet(self):
        self.assertEqual(arch_search.status()["state"], "none")

    def test_jobs_must_be_in_range(self):
        for jobs in (0, arch_search.MAX_JOBS + 1):
            with self.assertRaises(ValueError) as caught:
                arch_search.start(jobs=jobs)
            self.assertIn("jobs", str(caught.exception))

    def test_radius_must_be_in_range(self):
        """Nothing else bounds the run time: each step widens the
        neighbourhood of every refine leader, and `nice` lowers the priority
        rather than stopping anything."""
        for radius in (-1, arch_search.MAX_RADIUS + 1):
            with self.assertRaises(ValueError) as caught:
                arch_search.start(jobs=1, radius=radius)
            self.assertIn("radius", str(caught.exception))

    def test_runs_must_be_in_range(self):
        for runs in (0, arch_search.MAX_RUNS + 1):
            with self.assertRaises(ValueError) as caught:
                arch_search.start(jobs=1, runs=runs)
            self.assertIn("runs", str(caught.exception))

    def test_every_pass_of_the_search_is_given_its_size(self):
        """The tool's own defaults are the exhaustive search: --step 1 and
        --runs 60, 30 million runs at 66 points. The first live press of the
        button was stopped after 2 h 21 min for leaving them out."""
        cmd = arch_search.command(4, 2, None, "out.json")

        def value(flag):
            return cmd[cmd.index(flag) + 1]
        self.assertEqual(cmd[:3], ["nice", "-n", "19"])
        self.assertEqual(value("--step"), "2")
        self.assertEqual(value("--runs"), "15")
        self.assertEqual(value("--refine-runs"), "200")
        self.assertEqual(value("--radius"), "2")
        self.assertEqual(value("--jobs"), "4")
        self.assertEqual(value("--json"), "out.json")

    def test_the_finalists_are_run_often_enough_to_order_a_rare_event(self):
        """`reach` was 0.1% of runs at stage 57. At 3,000 runs that is three
        of them, and one split led another eightfold that 20,000 runs put
        level; the builds are written without anyone reading the table."""
        cmd = arch_search.command(4, 2, None, "out.json")
        self.assertGreaterEqual(int(cmd[cmd.index("--final-runs") + 1]), 20000)

    def test_floor_is_searched_so_the_deep_builds_reach_the_final_pass(self):
        cmd = arch_search.command(4, 2, None, "out.json")
        targets = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--target"]
        self.assertEqual(targets, ["mythic", "reach", "floor"])
        # ... and it names no build: only the two targets do
        self.assertEqual(set(arch_builds.BUILD_TARGETS.values()), set(arch_search.TARGETS))

    def test_runs_asked_for_replace_the_default(self):
        cmd = arch_search.command(2, 0, 40, "out.json")
        self.assertEqual(cmd[cmd.index("--runs") + 1], "40")
        self.assertEqual(cmd[cmd.index("--radius") + 1], "0")

    def test_an_unknowable_pid_is_not_ours(self):
        """Off POSIX there is nothing to ask, and the answer must be "not
        ours" rather than a hang: the `ps` call does not fail on Windows, it
        waits inside subprocess for a reader thread that never starts."""
        with mock.patch.object(arch_search, "_posix", lambda: False):
            self.assertFalse(arch_search._is_ours(os.getpid()))

    def test_it_refuses_to_run_off_posix(self):
        """The command is `nice -n 19 python3 ...`; neither exists on
        Windows. Saying so beats a FileNotFoundError from `nice`."""
        with mock.patch.object(arch_search, "_posix", lambda: False), \
             mock.patch.object(arch_search, "read_problem", lambda: ""):
            with self.assertRaises(ValueError) as caught:
                arch_search.start(jobs=1)
        self.assertIn("macOS and Linux only", str(caught.exception))

    def test_cancel_needs_something_to_cancel(self):
        with self.assertRaises(ValueError) as caught:
            arch_search.cancel()
        self.assertIn("no search is running", str(caught.exception))


@unittest.skipUnless(os.name == "posix", "the optimizer is POSIX-only")
class RunTests(_Fake):

    def test_a_run_finishes_and_fills_both_builds(self):
        arch_search.start(jobs=1)
        state = self.wait()
        self.assertTrue(state["applied_at"])
        builds = arch_builds.current()
        self.assertEqual(builds["farming"]["split"], RESULT["best"]["mythic"][0]["split"])
        self.assertEqual(builds["depth"]["split"], RESULT["best"]["reach"][0]["split"])
        self.assertEqual(builds["farming"]["source"], "search")
        self.assertEqual(builds["farming"]["points"], 65)

    def test_the_winners_keep_the_rates_they_won_on(self):
        arch_search.start(jobs=1)
        self.wait()
        self.assertEqual(arch_builds.current()["farming"]["rates"]["mythic"], 0.31)

    def test_polling_again_does_not_rewrite_the_builds(self):
        arch_search.start(jobs=1)
        first = self.wait()["applied_at"]
        stamp = os.path.getmtime(arch_builds.PATH)
        self.assertEqual(arch_search.status()["applied_at"], first)
        self.assertEqual(os.path.getmtime(arch_builds.PATH), stamp)

    def test_a_second_run_is_refused_while_one_is_alive(self):
        with mock.patch.object(arch_search, "_alive", lambda pid: True):
            arch_search.start(jobs=1)
            with self.assertRaises(ValueError) as caught:
                arch_search.start(jobs=1)
        self.assertIn("already running", str(caught.exception))
        self.wait()     # let the real stub finish, so nothing is left unreaped

    def test_a_result_older_than_the_run_is_not_this_run_s(self):
        """A previous search's file must not be collected as a new answer: the
        run that just failed would silently report the old winners."""
        arch_search.start(jobs=1)
        self.wait()
        state = arch_search._read_state()
        state.update(started_at=time.time() + 60, applied_at=None)
        arch_search._write_state(state)
        with mock.patch.object(arch_search, "_alive", lambda pid: False):
            self.assertEqual(arch_search.status()["state"], "failed")

    def test_a_run_that_wrote_nothing_is_a_failure(self):
        (self.root / "tools" / "arch_optimizer.py").write_text("raise SystemExit(3)\n")
        arch_search.start(jobs=1)
        state = self.wait("failed")
        self.assertIn("without writing a result", state["error"])

    def test_the_log_is_kept_for_the_dashboard(self):
        (self.root / "tools" / "arch_optimizer.py").write_text("print('halfway there')\n")
        arch_search.start(jobs=1)
        state = self.wait("failed")
        self.assertIn("halfway there", "\n".join(state["log"]))

    def test_a_recycled_pid_is_not_a_running_search(self):
        """After a bot restart there is no Popen left and a bare pid proves
        nothing. Reading some unrelated process as the search would hang the
        card on "Running" - and cancel() would SIGTERM that process's whole
        group, which on the bot's own Mac could be the emulator."""
        arch_search.start(jobs=1)
        self.wait()
        state = arch_search._read_state()
        state.update(pid=os.getpid(), applied_at=None)   # this test process: alive, not ours
        arch_search._write_state(state)
        with mock.patch.object(arch_search, "_proc", None):
            self.assertFalse(arch_search._alive(os.getpid()))
            with self.assertRaises(ValueError) as caught:
                arch_search.cancel()
        self.assertIn("no search is running", str(caught.exception))

    def test_an_unknowable_pid_is_not_ours(self):
        """Off POSIX there is nothing to ask, and the answer must be "not
        ours" rather than a hang: CI runs on Windows, where the `ps` call does
        not fail but waits inside subprocess for a reader thread that never
        starts."""
        with mock.patch.object(arch_search, "_posix", lambda: False):
            self.assertFalse(arch_search._is_ours(os.getpid()))


@unittest.skipUnless(os.name == "posix", "the optimizer is POSIX-only")
class NoReachTests(_Fake):
    """`reach` is the share of runs that pass the highest stage reached. When
    no split in the grid manages it the share is 0.0 for every finalist and
    their order says nothing, so the deep build must fall back to the mean
    deepest stage rather than take whatever happened to sort first."""

    RESULT = {**RESULT, "best": {
        "mythic": [
            {"split": {"Str": 12, "Agi": 3, "Per": 25, "Int": 0, "Luck": 25},
             "rates": {"mythic": 0.31, "floor": 43.7, "reach": 0.0}},
            {"split": {"Str": 30, "Agi": 10, "Per": 0, "Int": 0, "Luck": 25},
             "rates": {"mythic": 0.20, "floor": 49.9, "reach": 0.0}},
        ],
        "reach": [
            {"split": {"Str": 12, "Agi": 3, "Per": 25, "Int": 0, "Luck": 25},
             "rates": {"mythic": 0.31, "floor": 43.7, "reach": 0.0}},
        ]}}

    def test_the_deepest_mean_stage_wins_when_nothing_reaches(self):
        arch_search.start(jobs=1)
        self.wait()
        self.assertEqual(arch_builds.current()["depth"]["split"],
                         {"Str": 30, "Agi": 10, "Per": 0, "Int": 0, "Luck": 25})

    def test_the_farming_build_is_unaffected(self):
        arch_search.start(jobs=1)
        self.wait()
        self.assertEqual(arch_builds.current()["farming"]["split"],
                         {"Str": 12, "Agi": 3, "Per": 25, "Int": 0, "Luck": 25})


class ReadTests(_Fake):
    """A card the reader could not name is a card the engine is not given: at
    level 65 the missing 16th card understated the depth tail by about half.
    Searching on such a read spends minutes answering the wrong question."""

    def setUp(self):
        super().setUp()
        self.stop_ok()                      # these tests are about read_problem itself
        self.read = self.root / "latest.json"
        from features import archaeology
        patched = mock.patch.object(archaeology, "OUT_DIR", self.root)
        patched.start()
        self.addCleanup(patched.stop)

    def save(self, read):
        self.read.write_text(json.dumps(read))

    def test_no_read_at_all(self):
        self.assertIn("no Archaeology read yet", arch_search.read_problem())

    def test_a_read_with_a_card_it_could_not_name(self):
        self.save({"cards_named_by_art": True, "failed": ["card 12: not identified"]})
        self.assertIn("card 12", arch_search.read_problem())

    def test_a_read_from_before_cards_were_named_by_art(self):
        self.save({"failed": []})
        self.assertIn("predates cards named by art", arch_search.read_problem())

    def test_a_clean_read_is_no_problem(self):
        self.save({"cards_named_by_art": True, "failed": []})
        self.assertEqual(arch_search.read_problem(), "")

    def test_a_search_is_refused_on_a_read_it_cannot_trust(self):
        self.save({"cards_named_by_art": True, "failed": ["card 12: not identified"]})
        with self.assertRaises(ValueError) as caught:
            arch_search.start(jobs=1)
        self.assertIn("card 12", str(caught.exception))

    @unittest.skipUnless(os.name == "posix", "the optimizer is POSIX-only")
    def test_force_runs_it_anyway(self):
        self.save({"cards_named_by_art": True, "failed": ["card 12: not identified"]})
        arch_search.start(jobs=1, force=True)
        self.wait()
        self.assertIsNotNone(arch_builds.current()["farming"]["split"])


if __name__ == "__main__":
    unittest.main()
