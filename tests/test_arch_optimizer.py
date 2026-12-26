"""Stat-split enumeration in tools/arch_optimizer.py. Offline: the engine is
only loaded by load_engine(), which these tests never call."""
import unittest

from tools.arch_optimizer import CAP, STATS, fmt, grid, neighbours


class GridTests(unittest.TestCase):
    def test_every_split_spends_exactly_the_points(self):
        for build in grid(9):
            self.assertEqual(sum(build.values()), 9, fmt(build))

    def test_no_split_breaks_a_stat_cap(self):
        for build in grid(60):
            for stat in STATS:
                self.assertLessEqual(build[stat], CAP[stat], fmt(build))

    def test_a_coarse_grid_is_a_subset_of_the_full_one(self):
        full = {fmt(b) for b in grid(12)}
        self.assertTrue({fmt(b) for b in grid(12, 2)} <= full)

    def test_a_coarse_grid_still_reaches_the_luck_cap(self):
        # Luck takes the remainder, but that is not enough on its own: with an
        # even point total and every stat stepping by 2, the remainder is even
        # too and Luck 25 - which every good split uses - is never sampled.
        # The cap endpoints in the sample are what keep it reachable
        # (CodeRabbit on PR #181). An odd total hides this, so test an even one.
        self.assertTrue(any(b['Luck'] == 25 for b in grid(60, 2)))
        self.assertIn('0/0/0/0/25', {fmt(b) for b in grid(25, 2)})

    def test_the_coarse_grid_of_the_fully_capped_build_is_not_empty(self):
        # 175 points is every cap at once; it has exactly one split, and a
        # coarse grid that dropped the odd caps returned nothing at all.
        self.assertEqual([fmt(b) for b in grid(175, 2)], ['50/50/25/25/25'])

    def test_a_coarse_grid_is_much_smaller(self):
        self.assertLess(len(list(grid(30, 2))), len(list(grid(30))) / 4)


class NeighbourTests(unittest.TestCase):
    base = {'Str': 10, 'Agi': 10, 'Per': 5, 'Int': 0, 'Luck': 5}

    def test_the_build_itself_is_in_its_neighbourhood(self):
        self.assertIn(fmt(self.base), {fmt(b) for b in neighbours(self.base, 2)})

    def test_a_move_conserves_the_point_total(self):
        for build in neighbours(self.base, 3):
            self.assertEqual(sum(build.values()), 30, fmt(build))

    def test_one_move_trades_exactly_one_point(self):
        for build in neighbours(self.base, 1):
            moved = sum(abs(build[s] - self.base[s]) for s in STATS)
            self.assertIn(moved, (0, 2), fmt(build))      # one point off, one point on

    def test_two_moves_reach_further_than_one(self):
        one = {fmt(b) for b in neighbours(self.base, 1)}
        two = {fmt(b) for b in neighbours(self.base, 2)}
        self.assertTrue(one < two)

    def test_a_neighbour_never_breaks_a_cap(self):
        # Luck is already at its cap here, so a move onto Luck must be refused.
        build = {'Str': 20, 'Agi': 10, 'Per': 5, 'Int': 0, 'Luck': 25}
        for near in neighbours(build, 2):
            for stat in STATS:
                self.assertLessEqual(near[stat], CAP[stat], fmt(near))

    def test_a_stat_at_zero_cannot_give_a_point_away(self):
        for near in neighbours({'Str': 1, 'Agi': 0, 'Per': 0, 'Int': 0, 'Luck': 0}, 1):
            self.assertGreaterEqual(min(near.values()), 0, fmt(near))

    def test_radius_zero_is_the_build_alone(self):
        self.assertEqual([fmt(b) for b in neighbours(self.base, 0)], [fmt(self.base)])


if __name__ == '__main__':
    unittest.main()
