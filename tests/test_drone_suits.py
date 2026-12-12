"""Drone suits (features/drone_suits.py): equipped tiles and the Chain
Bomber swap on frames saved 2026-12-06 (tests/data/drones)."""
import unittest
from pathlib import Path
from unittest import mock

import cv2

import config.app_state as state
from config import registry
from features import drone_suits as ds

DATA = Path(__file__).resolve().parent / "data" / "drones"


def frame(name):
    return cv2.imread(str(DATA / f"{name}.png"))


class EquippedTest(unittest.TestCase):
    def test_borders_on_saved_frames(self):
        self.assertEqual(ds.equipped(frame("suits_midas_frogger_equipped")), {"midas", "frogger"})
        self.assertEqual(ds.equipped(frame("suits_midas_only_one_slot_free")), {"midas"})
        self.assertEqual(ds.equipped(frame("suits_chain_midas_equipped")), {"chain", "midas"})
        # 2026-12-09: Veinseeker bought (5th tile, x 786), then swapped in for Frogger
        self.assertEqual(ds.equipped(frame("suits_midas_frogger_veinseeker_owned")), {"midas", "frogger"})
        self.assertEqual(ds.equipped(frame("suits_midas_veinseeker")), {"midas", "veinseeker"})

    def test_suits_page(self):
        self.assertTrue(ds.on_suits(frame("suits_midas_frogger_equipped")))
        for name in ("mine_after_drones_page_closed", "main_menu", "fuel_tab_chain_6m56"):
            self.assertFalse(ds.on_suits(frame(name)), name)

    def test_panel_drawn_higher(self):
        """Live 2026-12-06 ~18:00: the panel moved up ~200 px (row top 197, was
        398); fixed rows saw no equipped suit and every swap failed."""
        img = frame("suits_panel_high_midas_only")
        top = ds.row_top(img)
        self.assertTrue(195 <= top <= 199, top)
        self.assertEqual(ds.equipped(img), {"midas"})
        self.assertTrue(ds.on_suits(img))
        self.assertEqual(ds.tile("chain", top), (282, top + ds.TILE_MID))
        self.assertEqual(ds.row_top(frame("suits_midas_only_one_slot_free")), 398)
        for name in ("main_menu", "mine_after_drones_page_closed", "fuel_tab_chain_6m56"):
            self.assertFalse(ds.on_suits(frame(name)), name)

    def test_setting(self):
        for value, want in (("frogger", "frogger"), ("off", None), ("chain", None), ("Midas", "midas"),
                            ("veinseeker", "veinseeker")):
            with mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT", value, create=True):
                self.assertEqual(ds.replaced_suit(), want, value)


class _Game:
    """Frames that follow the taps: the menu path, then the Suits tab whose
    state changes with each suit tap, then the mine after the close X."""

    def __init__(self, eq, drones_pin=False):
        self.page, self.eq, self.taps, self.drones_pin = "mine", set(eq), [], drones_pin

    def screen(self):
        if self.page == "mine" and self.drones_pin:
            img = frame("mine_after_drones_page_closed").copy()     # Sell pin -> Drones pin
            img[1486:1536, 275:325] = cv2.imread(str(Path(__file__).resolve().parent.parent / "images" / ds.pins.TEMPLATES["drones"]))
            return img
        if self.page in ("mine", "main_menu"):
            return frame("mine_after_drones_page_closed" if self.page == "mine" else "main_menu")
        name = {frozenset({"midas", "frogger"}): "suits_midas_frogger_equipped",
                frozenset({"midas"}): "suits_midas_only_one_slot_free",
                frozenset({"chain", "midas"}): "suits_chain_midas_equipped"}[frozenset(self.eq)]
        return frame(name)

    def tap(self, x, y):
        self.taps.append((x, y))
        if self.page == "mine" and self.drones_pin and y > 1400 and x < 360:
            self.page = "suits"
        elif self.page == "mine" and y > 1400:
            self.page = "main_menu"
        elif self.page == "main_menu" and y < 600:
            self.page = "suits"
        elif self.page == "suits" and y > 1450:
            self.page = "mine"
        elif self.page == "suits":
            name = min(ds.SUITS, key=lambda n: abs(ds.tile(n)[0] - x))
            if name in self.eq:
                self.eq.discard(name)
            elif len(self.eq) < 2:
                self.eq.add(name)


class SwapTest(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT", "frogger", create=True)
        patch.start()
        self.addCleanup(patch.stop)
        # The swap pipeline only runs with actuation on (SUIT_ACTUATE, default
        # off since the Elixir finding; see ActuationSwitchTest).
        patch = mock.patch.object(ds.s, "SUIT_ACTUATE", True, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: setattr(state, "chain_suit_on", False))

    def test_chain_on_then_off(self):
        game, logs = _Game({"midas", "frogger"}), []
        self.assertTrue(ds.chain_on(game.screen, game.tap, lambda s: None, logs.append))
        self.assertEqual((game.eq, game.page, state.chain_suit_on), ({"chain", "midas"}, "mine", True))
        self.assertIn(ds.tile("frogger"), game.taps)
        self.assertLess(game.taps.index(ds.tile("frogger")), game.taps.index(ds.tile("chain")))
        self.assertTrue(ds.chain_off(game.screen, game.tap, lambda s: None, logs.append))
        self.assertEqual((game.eq, game.page, state.chain_suit_on), ({"midas", "frogger"}, "mine", False))
        self.assertEqual(logs, [])

    def test_drones_pin_skips_the_main_menu(self):
        """Owner 2026-12-06: with Drones pinned, one tap opens the page."""
        game, logs = _Game({"midas", "frogger"}, drones_pin=True), []
        self.assertTrue(ds.chain_on(game.screen, game.tap, lambda s: None, logs.append))
        self.assertEqual((game.eq, game.page), ({"chain", "midas"}, "mine"))
        self.assertTrue(abs(game.taps[0][0] - 300) <= 2 and abs(game.taps[0][1] - 1511) <= 2, game.taps)
        self.assertEqual(logs, [])

    def test_no_restore_leaves_the_slot_free(self):
        """Owner 2026-12-06: Frogger stays off; the first run frees its slot, later runs
        equip the Chain Bomber into the free slot and only unequip it."""
        game, logs = _Game({"midas", "frogger"}), []
        noop = lambda s: None
        with mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT_RESTORE", "off", create=True):
            self.assertTrue(ds.chain_on(game.screen, game.tap, noop, logs.append))
            self.assertTrue(ds.chain_off(game.screen, game.tap, noop, logs.append))
            self.assertEqual((game.eq, state.chain_suit_on), ({"midas"}, False))
            game.taps.clear()
            self.assertTrue(ds.chain_on(game.screen, game.tap, noop, logs.append))
            self.assertEqual(game.eq, {"chain", "midas"})
            self.assertNotIn(ds.tile("frogger"), game.taps)
            self.assertTrue(ds.chain_off(game.screen, game.tap, noop, logs.append))
        self.assertEqual((game.eq, logs), ({"midas"}, []))

    def test_already_on_taps_no_suit(self):
        game = _Game({"chain", "midas"})
        self.assertTrue(ds.chain_on(game.screen, game.tap, lambda s: None, lambda m: None))
        self.assertFalse(any(t in game.taps for t in map(ds.tile, ds.SUITS)))

    def test_replaced_suit_not_equipped_changes_nothing(self):
        game, logs = _Game({"midas", "frogger"}), []
        with mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT", "bombbear", create=True):
            self.assertFalse(ds.chain_on(game.screen, game.tap, lambda s: None, logs.append))
        self.assertEqual((game.eq, game.page), ({"midas", "frogger"}, "mine"))
        self.assertTrue(any("no slot to free" in m for m in logs), logs)

    def test_off_setting_does_nothing(self):
        game = _Game({"midas", "frogger"})
        with mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT", "off", create=True):
            self.assertFalse(ds.chain_on(game.screen, game.tap, lambda s: None, lambda m: None))
        self.assertEqual(game.taps, [])


    def test_midas_makes_way_for_chain_next_to_veinseeker(self):
        """Owner 2026-12-09: Midas + Veinseeker equipped; the golden clear swaps
        Midas (not Frogger) for the Chain Bomber and puts Midas back (restore on).
        The tile state comes from the simulated game; the page frame is the live
        Midas + Veinseeker one."""
        game, logs = _Game({"midas", "veinseeker"}), []
        real = frame("suits_midas_veinseeker")
        orig_screen = game.screen
        screen = lambda: real if game.page == "suits" else orig_screen()
        with mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT", "midas", create=True), \
                mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT_RESTORE", "on", create=True), \
                mock.patch.object(ds, "equipped", lambda img, top=None: set(game.eq)):
            self.assertTrue(ds.chain_on(screen, game.tap, lambda s: None, logs.append))
            self.assertEqual((game.eq, game.page), ({"chain", "veinseeker"}, "mine"))
            self.assertLess(game.taps.index(ds.tile("midas", ds.row_top(real))),
                            game.taps.index(ds.tile("chain", ds.row_top(real))))
            self.assertTrue(ds.chain_off(screen, game.tap, lambda s: None, logs.append))
        self.assertEqual((game.eq, state.chain_suit_on, logs), ({"midas", "veinseeker"}, False, []))

    def test_a_missing_replacement_frees_the_remembered_suit(self):
        """Review follow-up 1, F6: the configured replacement moved out by hand;
        the actuator frees the suit it last equipped instead of giving up with
        both slots full."""
        ds.reset_actuator()
        self.addCleanup(ds.reset_actuator)
        game, logs = _Game({"midas", "chain"}), []
        real = frame("suits_chain_midas_equipped")
        orig_screen = game.screen
        screen = lambda: real if game.page == "suits" else orig_screen()
        with mock.patch.object(ds, "_current", "midas"), \
                mock.patch.object(ds, "equipped", lambda img, top=None: set(game.eq)):
            self.assertTrue(ds.swap(screen, game.tap, lambda s: None, logs.append, "frogger", "veinseeker"))
        self.assertEqual(game.eq, {"chain", "frogger"})
        self.assertIn("freeing the remembered suit midas", " ".join(logs))


class ActuationSwitchTest(unittest.TestCase):
    """Owner 2026-12-12 (suit-protocol design review): the grid read only sees
    the first Suits row and Elixir sits in the second, so with Elixir plus
    another suit worn swap() saw a free slot and tapped a suit the game
    rejects ("Capped!"). SUIT_ACTUATE (Tuning) is off by default: the table
    runs in shadow and nothing opens the Drones menu."""

    def setUp(self):
        ds.reset_actuator()
        self.addCleanup(ds.reset_actuator)
        self.addCleanup(lambda: setattr(state, "chain_suit_on", False))
        patch = mock.patch.object(ds.s, "GRAINBOW_CHAIN_SUIT", "frogger", create=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_off_by_default(self):
        self.assertFalse(registry.by_key("SUIT_ACTUATE").default)
        self.assertFalse(getattr(ds.s, "SUIT_ACTUATE"))
        with mock.patch.object(ds.s, "SUIT_ACTUATE", True, create=True):
            self.assertTrue(ds.actuate_enabled())

    def test_a_swap_opens_no_menu_while_off(self):
        game, logs = _Game({"midas", "frogger"}), []
        with mock.patch.object(ds.s, "SUIT_ACTUATE", False, create=True):
            self.assertFalse(ds.chain_on(game.screen, game.tap, lambda s: None, logs.append))
        self.assertEqual((game.taps, game.page), ([], "mine"))
        self.assertFalse(state.chain_suit_on)
        self.assertTrue(any("SUIT_ACTUATE off" in m for m in logs), logs)

    def test_the_actuator_never_reaches_swap_while_off(self):
        with mock.patch.object(ds.s, "SUIT_ACTUATE", False, create=True), \
                mock.patch.object(ds, "swap", return_value=True) as swap:
            self.assertFalse(ds.ensure(None, None, None, lambda _m: None, "midas",
                                       off="veinseeker", now=1000))
            self.assertFalse(ds.unequip(None, None, None, lambda _m: None, "chain", now=1000))
        swap.assert_not_called()
        self.assertIsNone(ds.current_suit())

    def test_a_stale_chain_flag_does_not_restore_while_off(self):
        """A swap from a run with actuation on leaves the flag set; with the
        setting off the restore neither taps nor clears it (turning actuation
        back on retries then)."""
        state.chain_suit_on = True
        game = _Game({"chain", "midas"})
        with mock.patch.object(ds.s, "SUIT_ACTUATE", False, create=True):
            self.assertFalse(ds.chain_off(game.screen, game.tap, lambda s: None, lambda m: None))
        self.assertEqual(game.taps, [])
        self.assertTrue(state.chain_suit_on)


if __name__ == "__main__":
    unittest.main()
