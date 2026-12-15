import os
import unittest

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from tools import w2_upgrade_report as w  # noqa: E402


def rec(ts, rows, complete=True, label="craft_and_buy", **extra):
    return {"ts": ts, "rows": rows, "complete": complete, "label": label, **extra}


class RebuildTest(unittest.TestCase):
    def test_hidden_rows_count_their_cap_and_unread_rows_keep_their_level(self):
        tl = w.rebuild([
            rec(60, {"w2_bomb_damage": 0, "w2_golden_vein_chance": 0, "row_3": 2}),
            rec(120, {"w2_bomb_damage": 25, "w2_golden_vein_chance": 4}),
            rec(180, {"w2_bomb_damage": None}),                  # golden hidden, bomb unread
            rec(240, {"w2_bomb_damage": 30}, complete=False),
        ])
        self.assertEqual([t[1] for t in tl], [0, 29, 38, 43])
        self.assertEqual(tl[0][2], 2)                           # unnamed row apart

    def test_a_row_that_shows_again_was_not_maxed(self):
        tl = w.rebuild([rec(60, {"w2_omega_crit": 2, "w2_exp_gain": 1}),
                        rec(120, {"w2_exp_gain": 1}),
                        rec(180, {"w2_exp_gain": 1, "w2_omega_crit": 3})])
        self.assertEqual([t[1] for t in tl], [3, 14, 4])

    def test_incomplete_scans_do_not_mark_rows_maxed(self):
        tl = w.rebuild([rec(60, {"w2_omega_crit": 2}), rec(120, {}, complete=False)])
        self.assertEqual(tl[-1][1], 2)


class MarksTest(unittest.TestCase):
    def setUp(self):
        level_runs = [{"start": 0, "end": 1500, "best": 160}, {"start": 1600, "end": 2300, "best": 140}]
        records = [rec(300, {"w2_exp_gain": 5}), rec(700, {"w2_exp_gain": 20}),
                   rec(1400, {"w2_exp_gain": 30}, label="before_prestige"),
                   rec(1700, {"w2_exp_gain": 0}), rec(2200, {"w2_exp_gain": 12})]
        self.runs = w.split_runs(records, level_runs, now=2300, live_gap_s=600)

    def test_runs_split_and_the_last_one_is_live(self):
        self.assertEqual(len(self.runs), 2)
        self.assertTrue(self.runs[0]["prestiged"])
        self.assertFalse(self.runs[0]["live"])
        self.assertTrue(self.runs[1]["live"])

    def test_value_at_a_mark_and_runs_too_short_for_it(self):
        first, live = self.runs
        self.assertEqual(w.at_mark(first, 10), 5)
        self.assertEqual(w.at_mark(first, 20), 20)
        self.assertEqual(w.at_mark(first, 25), 30)
        self.assertIsNone(w.at_mark(first, 30))
        self.assertEqual(w.at_mark(live, 10), 12)                # partial run, up to now
        self.assertIsNone(w.at_mark(live, 15))
        self.assertIn("Finished runs: 1", w.report(self.runs, [10, 20]))


if __name__ == "__main__":
    unittest.main()
