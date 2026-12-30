"""The `stocks` section as the policy reads it: `stocks.start`, the Transmuter
charges a pulse needs before it begins, and the keys the section still has."""
import unittest

from config import registry, validation
from features.policy import facts


class StocksTest(unittest.TestCase):
    def test_the_default_start_matches_the_registry(self):
        self.assertEqual(facts.Stocks().start, 100)
        self.assertEqual(facts.Stocks.from_cfg({}).start, 100)
        self.assertEqual(registry.by_key("stocks.start").default, 100)

    def test_start_comes_from_the_config_belief(self):
        self.assertEqual(facts.Stocks.from_cfg({"stocks_start": 200}).start, 200)
        self.assertEqual(facts.Stocks.from_cfg({"stocks_start": "250"}).start, 250)
        # 0 is a real choice: a pulse may begin from any stock.
        self.assertEqual(facts.Stocks.from_cfg({"stocks_start": 0}).start, 0)

    def test_an_unusable_start_is_never_negative_or_fatal(self):
        self.assertEqual(facts.Stocks.from_cfg({"stocks_start": -5}).start, 0)
        for junk in ("many", None, [], {}):
            with self.subTest(junk=junk):
                self.assertEqual(facts.Stocks.from_cfg({"stocks_start": junk}).start, 100)

    def test_the_facts_carry_the_start_from_either_factory(self):
        self.assertEqual(facts.live(cfg={"stocks_start": 300}).stocks.start, 300)
        self.assertEqual(facts.live().stocks.start, 100)

    def test_the_section_has_the_three_stock_counts_and_no_per_bomb_map(self):
        keys = [setting.key for setting in registry.for_section("stocks")]
        self.assertEqual(keys, ["stocks.excess", "stocks.start", "stocks.band"])
        self.assertIsNone(registry.by_key("stocks.excess_overrides"))
        validation.validate_settings({"stocks": {"stocks.excess": 1050, "stocks.start": 0,
                                                 "stocks.band": 100}})
        for bad in ({"stocks.start": -1}, {"stocks.start": "many"}, {"stocks.excess": 0},
                    {"stocks.excess_overrides": "veinmorph=2500"}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validation.validate_settings({"stocks": bad})


if __name__ == "__main__":
    unittest.main()
