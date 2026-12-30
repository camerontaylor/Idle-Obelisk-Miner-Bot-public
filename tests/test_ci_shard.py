"""tools/ci_shard.py: CI runs the suite in shards, so a file that falls out of
the split would silently never run."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("ci_shard", ROOT / "tools" / "ci_shard.py")
ci_shard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_shard)


class TestCiShard(unittest.TestCase):
    def test_every_test_file_is_in_exactly_one_shard(self):
        on_disk = sorted(p.name for p in (ROOT / "tests").glob("test_*.py"))
        self.assertGreater(len(on_disk), 100)
        weights = ci_shard.weigh(ROOT / "tests")
        for total in (1, 2, 4, 7):
            shards = ci_shard.split(weights, total)
            self.assertEqual(len(shards), total)
            self.assertEqual(sorted(n for s in shards for n in s), on_disk, total)

    def test_the_split_is_stable_and_balanced(self):
        weights = {f"test_{i:02d}.py": w for i, w in enumerate([300, 90, 80, 70, 60, 50, 40, 30, 20, 10, 0, 0])}
        shards = ci_shard.split(weights, 3)
        self.assertEqual(shards, ci_shard.split(dict(reversed(list(weights.items()))), 3))
        loads = sorted(sum(weights[n] for n in s) for s in shards)
        self.assertEqual(loads[-1], 300)          # the heavy file sits alone
        self.assertLessEqual(loads[1] - loads[0], 20)

    def test_a_file_without_tests_still_lands_in_a_shard(self):
        shards = ci_shard.split({"test_a.py": 0, "test_b.py": 0, "test_c.py": 0}, 2)
        self.assertEqual(sorted(len(s) for s in shards), [1, 2])

    def test_a_total_below_one_is_an_error(self):
        with self.assertRaises(ValueError):
            ci_shard.split({"test_a.py": 1}, 0)


if __name__ == "__main__":
    unittest.main()
