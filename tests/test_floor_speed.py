"""The game speed on a floor (owner 2026-12-28): the overall speed times the
floor's modifiers, checked against the auto-fire timer bar."""
import unittest
from unittest import mock

import numpy as np

import config.settings as s
from features import hold_phase, ore_map, transmute_hold as th


class SpeedFactorTest(unittest.TestCase):
    def test_the_speeds_the_owner_reads_in_game(self):
        for floor, shown in ((30, 3.30), (60, 3.30), (78, 2.31), (84, 2.31), (92, 1.73)):
            self.assertAlmostEqual(3.30 * ore_map.speed_factor(floor), shown, delta=0.006, msg=floor)

    def test_every_floor_has_a_listed_factor(self):
        self.assertEqual({ore_map.speed_factor(f) for f in range(1, 103)}, set(ore_map.SPEED_FACTORS))
        slow = [f for f in range(1, 103) if ore_map.speed_factor(f) in (0.75, 0.525)]
        self.assertEqual(slow, [71, 72, 89, 90, 91, 92, 97, 98])

    def test_an_unknown_floor_has_none(self):
        self.assertIsNone(ore_map.speed_factor(None))
        self.assertIsNone(ore_map.speed_factor(400))


def readings(period, n=8, every=None, jitter=0.012, seed=1):
    """One bar reading per tick or so, as the pulse worker gets them."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        t = 50 + i * (every or 0.55)
        ph = (t / period) % 1
        if hold_phase.RAMP0 < ph < hold_phase.FULL_PHASE:
            out.append((t + rng.normal(0, jitter), ph))
    return out


class BestPeriodTest(unittest.TestCase):
    PERIODS = [1.25 / (3.30 * f) for f in ore_map.SPEED_FACTORS]

    def test_finds_the_true_period_from_any_wrong_one(self):
        for true in self.PERIODS:
            seen = readings(true, n=12)
            for current in self.PERIODS:
                self.assertEqual(hold_phase.best_period(seen, current, self.PERIODS), true)

    def test_few_readings_or_no_clear_fit_keep_the_current_one(self):
        true, current = self.PERIODS[2], self.PERIODS[0]
        self.assertEqual(hold_phase.best_period(readings(true, n=4), current, self.PERIODS), current)
        noise = [(50 + i * 0.55, (i * 0.37) % 1) for i in range(12)]
        self.assertEqual(hold_phase.best_period(noise, current, self.PERIODS), current)


class ClockPeriodTest(unittest.TestCase):
    def setUp(self):
        for target, name, value in ((s, "GAME_SPEED", 3.30), (th, "bot_log", mock.Mock())):
            p = mock.patch.object(target, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.host = th._Host()

    def clock(self, floor):
        with mock.patch.object(th, "_known_floor", return_value=floor):
            return th._pulse_clock(self.host)

    def test_the_period_follows_the_floor(self):
        for floor, speed in ((60, 3.30), (84, 2.31), (92, 1.7325), (None, 1.7325), (60, 3.30)):
            self.assertAlmostEqual(self.clock(floor).period, 1.25 / speed, places=4, msg=floor)

    def test_the_bar_overrules_a_misread_floor(self):
        """Floor 96 read as 90 (2026-12-28): 0.70x, not 0.525x."""
        clk = self.clock(90)
        clk.seen.extend(readings(1.25 / 2.31, n=12))
        self.assertAlmostEqual(self.clock(90).period, 1.25 / 2.31, places=4)
        self.assertAlmostEqual(self.clock(90).period, 1.25 / 2.31, places=4)
        self.assertEqual(th.bot_log.call_count, 1)
        self.assertAlmostEqual(self.clock(60).period, 1.25 / 3.30, places=4)


if __name__ == "__main__":
    unittest.main()
