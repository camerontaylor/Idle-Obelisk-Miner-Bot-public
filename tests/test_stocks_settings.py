"""The `stocks` section (phase 6): general excess, available threshold and the
optional per-bomb excess nothing changes until it is set."""
import unittest

from config import validation
from features.policy import facts


class StocksTest(unittest.TestCase):
    def test_defaults_match_the_live_values(self):
        stocks = facts.Stocks.from_cfg({})
        self.assertEqual((stocks.start, stocks.excess, stocks.band), (100, 1050, 100))
        self.assertEqual(stocks.excess_for("veinmorph"), 1050)

    def test_start_is_separate_from_the_band(self):
        stocks = facts.Stocks.from_cfg({"excess": 900, "excess_range": 80, "stocks_start": 200})
        self.assertEqual((stocks.start, stocks.excess, stocks.band), (200, 900, 80))
        self.assertEqual(facts.stock_level(250, False, stocks), facts.AVAILABLE)
        self.assertEqual(facts.stock_level(50, False, stocks), facts.EMPTY)

    def test_per_bomb_overrides_only_change_that_bomb(self):
        stocks = facts.Stocks.from_cfg({"excess": 1000, "excess_range": 100,
                                        "stocks_overrides": "veinmorph=2500, plenty=1500"})
        self.assertEqual(stocks.excess_for("veinmorph"), 2500)
        self.assertEqual(stocks.excess_for("plenty"), 1500)
        self.assertEqual(stocks.excess_for("exp"), 1000)
        self.assertEqual(facts.stock_level(2400, False, stocks, "veinmorph"), facts.AVAILABLE)
        self.assertEqual(facts.stock_level(2400, False, stocks, "exp"), facts.EXCESS)
        # Firing keeps a bomb down to its own excess minus the shared band.
        self.assertEqual(facts.stock_level(2450, True, stocks, "veinmorph"), facts.EXCESS)
        self.assertEqual(facts.stock_level(2350, True, stocks, "veinmorph"), facts.AVAILABLE)

    def test_overrides_accept_a_map_and_ignore_junk(self):
        stocks = facts.Stocks.from_cfg({"stocks_overrides": {"ExP": "300", "": 5, "plenty": "x"}})
        self.assertEqual(stocks.excess_for("exp"), 300)
        self.assertEqual(stocks.excess_for("plenty"), 1050)

    def test_validation_rejects_unknown_bombs_and_bad_counts(self):
        validation.stock_overrides("", "stocks.excess_overrides")
        validation.stock_overrides("veinmorph=2500, plenty=1500", "stocks.excess_overrides")
        for bad in ("nope=10", "veinmorph", "veinmorph=-1", "veinmorph=ten"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validation.stock_overrides(bad, "stocks.excess_overrides")


if __name__ == "__main__":
    unittest.main()
