"""tools/run_review.py: which metric samples belong to a run."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_review", ROOT / "tools" / "run_review.py")
run_review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_review)


class BoundaryTest(unittest.TestCase):
    def test_a_sample_at_the_prestige_second_is_the_old_runs(self):
        # 2026-12-14 17:53:04: the metrics line stamped with the run start still
        # read the old run's level 171 (the new run's best was 163)
        t0, t1 = 1000.0, 1000.0 + 19 * 60
        data = {"level": [(t0, "171"), (t0 + 60, "90"), (t0 + 600, "140"), (t1 - 60, "163"), (t1, "163")],
                "floor": [(t0, "1"), (t0 + 600, "45"), (t1, "51")],
                "autofire_bomb": [(t0, "exp"), (t0 + 1000, "exp")]}
        out = run_review.review(data, t0, t1, "pets", 3933)
        # 2026-12-26: labelled "best sampled level", because max() over periodic
        # samples is a floor -- the run's peak is reached in the seconds before
        # prestige, usually after the last sample, so this read 1-2 levels low
        # against run_tracker's continuous best_level on all three runs measured.
        self.assertIn("best sampled level 163", out[0])
        self.assertIn("a floor; see [RUN] for the peak", out[0])
        self.assertIn("  minutes to level: 100@10 120@10 130@10 140@10 150@18 160@18", out)
        self.assertTrue(any("first on auto-fire at 17 min (level 140.0, floor 45.0)" in line for line in out), out)


if __name__ == "__main__":
    unittest.main()
