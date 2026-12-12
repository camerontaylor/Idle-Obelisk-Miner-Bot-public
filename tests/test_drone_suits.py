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


class GridTest(unittest.TestCase):
    """2026-12-12: the whole Suits grid from the panel border (rows 1-3)."""

    def test_row2_equipped_and_padlocks(self):
        g = ds.read_grid(frame("suits_row2_starburst_elixir"))
        self.assertEqual(g["_pt"], 387)
        self.assertEqual(ds.grid_equipped(g), {"starburst", "elixir"})
        self.assertFalse(g["void"]["locked"])
        self.assertTrue(g["angler"]["locked"] and g["prism"]["locked"] and g["minotaur"]["locked"])
        self.assertEqual(ds.grid_problem(g), "")
        self.assertEqual(ds.equipped(frame("suits_row2_starburst_elixir")), {"starburst", "elixir"})
        g = ds.read_grid(frame("suits_row2_midas_elixir_void_locked"))     # 2026-12-10
        self.assertEqual(ds.grid_equipped(g), {"midas", "elixir"})
        self.assertTrue(g["starburst"]["locked"] and g["void"]["locked"])
        self.assertEqual(ds.grid_problem(g), "")

    def test_old_frames_read_the_same(self):
        self.assertEqual(ds.grid_equipped(ds.read_grid(frame("suits_panel_high_midas_only"))), {"midas"})
        self.assertEqual(ds.grid_equipped(ds.read_grid(frame("suits_chain_midas_equipped"))), {"chain", "midas"})
        for name in ("suits_panel_high_midas_only", "suits_chain_midas_equipped", "suits_midas_only_one_slot_free"):
            self.assertEqual(ds.grid_problem(ds.read_grid(frame(name))), "", name)
        for name in ("main_menu", "mine_after_drones_page_closed", "fuel_tab_chain_6m56"):
            self.assertIsNone(ds.read_grid(frame(name)), name)

    def test_tile_positions(self):
        self.assertEqual(ds.tile_at("chain", 387), (282, 448))
        self.assertEqual(ds.tile_at("void", 387), (450, 555))
        self.assertEqual(ds.tile_at("starburst", 185), (114, 353))

    def test_inconsistent_grid_is_a_problem(self):
        g = ds.read_grid(frame("suits_row2_starburst_elixir"))
        g["void"]["capped"] = False
        self.assertIn("not capped", ds.grid_problem(g))
        g = ds.read_grid(frame("suits_panel_high_midas_only"))
        g["chain"]["capped"] = True
        self.assertIn("Capped", ds.grid_problem(g))


class _Grid:
    """A Suits grid that follows taps (tile_at with the panel at 387)."""

    def __init__(self, eq, locked=("angler", "prism", "minotaur"), fail=()):
        self.eq, self.locked, self.fail, self.taps, self.log = set(eq), set(locked), set(fail), [], []
        self.max_free = 0

    def grid(self):
        names = [n for row in ds.GRID for n in row]
        full = len(self.eq) >= 2
        g = {n: {"equipped": n in self.eq, "locked": n in self.locked,
                 "capped": full and n not in self.eq and n not in self.locked} for n in names}
        g["_pt"] = 387
        return g

    def tap(self, x, y):
        name = next(n for row in ds.GRID for n in row if ds.tile_at(n, 387) == (x, y))
        self.taps.append(name)
        if name in self.fail or name in self.locked:
            return
        if name in self.eq:
            self.eq.discard(name)
        elif len(self.eq) < 2:
            self.eq.add(name)
        self.max_free = max(self.max_free, 2 - len(self.eq))


class PairTest(unittest.TestCase):
    def setUp(self):
        ds.reset_pairs()
        self.addCleanup(ds.reset_pairs)
        for p in (mock.patch.object(ds.s, "SUIT_SWITCH", "on", create=True),
                  mock.patch.object(ds, "_open_suits", return_value="img"),
                  mock.patch.object(ds.ui_nav, "back_to_mine", return_value="mine")):
            p.start()
            self.addCleanup(p.stop)

    def run_pair(self, game, applied, now):
        with mock.patch.object(ds, "read_grid", side_effect=lambda img: game.grid()):
            return ds.manage_pair(applied, lambda: "img", game.tap, lambda s: None, game.log.append, now=now)

    def test_hold_then_swap_one_slot_at_a_time(self):
        game = _Grid({"starburst", "elixir"})
        self.assertTrue(self.run_pair(game, "plenty", 1000).startswith("holding"))
        self.assertEqual(self.run_pair(game, "exp", 1050), "leave")          # does not restart the clock
        self.assertEqual(self.run_pair(game, "plenty", 1076), "switched")
        self.assertEqual(game.eq, {"chain", "midas"})
        self.assertEqual(game.taps, ["elixir", "chain", "starburst", "midas"])
        self.assertLessEqual(game.max_free, 1)                               # never two empty slots
        self.assertEqual(self.run_pair(game, "plenty", 1300), "in place")
        self.assertEqual(self.run_pair(game, "veinmorph", 1301)[:7], "holding")
        self.assertEqual(self.run_pair(game, "veinmorph", 1377), "switched")
        self.assertEqual(game.eq, {"void", "elixir"})

    def test_failed_equip_puts_back_and_backs_off(self):
        game = _Grid({"starburst", "elixir"}, fail=("chain",))
        self.run_pair(game, "plenty", 0)
        self.assertEqual(self.run_pair(game, "plenty", 80), "failed")
        self.assertEqual(game.eq, {"starburst", "elixir"})                   # elixir put back
        self.assertTrue(self.run_pair(game, "plenty", 150).startswith("next try"))
        self.assertEqual(self.run_pair(game, "plenty", 201), "failed")
        self.assertEqual(self.run_pair(game, "plenty", 322), "failed")       # 3rd: backs off
        self.assertGreaterEqual(ds.pair_status()["next_ts"] - 322, 240)
        for i in range(4, 9):
            self.run_pair(game, "plenty", ds.pair_status()["next_ts"] + 1)
        self.assertEqual(ds.pair_status()["next_ts"] - ds.pair_status()["since"] > 0, True)
        self.assertTrue(any("backed off to 30 min" in m for m in game.log), game.log)

    def test_unowned_is_skipped_with_a_notice_and_blocked_waits(self):
        game = _Grid({"chain", "midas"}, locked=("void", "angler", "prism", "minotaur"))
        self.run_pair(game, "veinmorph", 0)
        self.assertTrue(self.run_pair(game, "veinmorph", 80, ).startswith("switched"))
        self.assertIn("elixir", game.eq)
        self.assertEqual(len(game.eq), 2)
        self.assertTrue(any("void not owned" in m for m in game.log), game.log)
        ds.reset_pairs()
        with mock.patch.object(ds, "read_grid", side_effect=lambda img: game.grid()):
            ds.manage_pair("plenty", lambda: "img", game.tap, lambda s: None, game.log.append, now=0)
            self.assertEqual(ds.manage_pair("plenty", lambda: "img", game.tap, lambda s: None, game.log.append,
                                            now=80, blocked="paused"), "blocked (paused)")

    def test_grid_settles_after_a_mid_redraw_frame(self):
        """Live 2026-12-13 00:38-00:40: a frame right after a tap read as
        "Suits grid not read" / "slots full but not capped"; re-read briefly."""
        game = _Grid({"chain", "midas"})
        bad = [2]
        def grid(img):
            if bad[0]:
                bad[0] -= 1
                return None
            return game.grid()
        sleeps = []
        with mock.patch.object(ds, "read_grid", side_effect=grid):
            g, problem = ds._fresh_grid(lambda: "img", sleeps.append)
        self.assertEqual(problem, "")
        self.assertEqual(ds.grid_equipped(g), {"chain", "midas"})
        self.assertEqual(len(sleeps), 2)
        with mock.patch.object(ds, "read_grid", return_value=None):
            sleeps.clear()
            g, problem = ds._fresh_grid(lambda: "img", sleeps.append)
        self.assertEqual(problem, "Suits grid not read")                   # gives up after SETTLE_S
        self.assertEqual(len(sleeps), 5)
        with mock.patch.object(ds, "read_grid", return_value=None):
            self.assertEqual(ds._fresh_grid(lambda: "img")[1], "Suits grid not read")   # no sleep: one frame

    def test_worn_suit_read_as_locked_still_unequips(self):
        """Live 2026-12-13 02:17: a worn Midas read as locked; _toggle refused."""
        game = _Grid({"chain", "midas"})
        def grid(img):
            g = game.grid()
            g["midas"] = dict(g["midas"], locked=True)
            return g
        with mock.patch.object(ds, "read_grid", side_effect=grid):
            ok = ds._toggle(lambda: "img", game.tap, lambda s: None, game.log.append, "midas", False)
        self.assertTrue(ok)
        self.assertEqual(game.eq, {"chain"})
        self.assertFalse(any("locked (not owned)" in m for m in game.log))

    def test_off_does_nothing(self):
        with mock.patch.object(ds.s, "SUIT_SWITCH", "off", create=True):
            self.assertEqual(ds.manage_pair("plenty", None, None, None, None, now=0), "off")

    def test_a_worn_suit_read_as_locked_is_not_dropped_from_the_pair(self):
        """Live 2026-12-13 (`0a29c50`): the padlock read is only trusted for a
        suit that is not worn, and the pair visit must follow the same rule. A
        wanted suit that is worn and reads locked is owned: treating it as
        unowned took it out of the targets, so the slot search freed it."""
        game = _Grid({"chain", "midas"})
        def grid(img):
            g = game.grid()
            g["midas"] = dict(g["midas"], locked=True)
            return g
        with mock.patch.object(ds, "_open_suits", return_value="img"), \
                mock.patch.object(ds.ui_nav, "back_to_mine", return_value="mine"), \
                mock.patch.object(ds, "read_grid", side_effect=grid):
            ok, note = ds._apply_pair(("chain", "midas"), lambda: "img", game.tap,
                                      lambda s: None, game.log.append)
        self.assertTrue(ok, note)
        self.assertEqual(game.eq, {"chain", "midas"})
        self.assertEqual(game.taps, [])
        self.assertTrue(any("worn but read locked" in m for m in game.log), game.log)

    def test_an_unworn_locked_suit_is_skipped_by_the_pair_visit(self):
        """The other half of `0a29c50`: equipping a locked suit is still refused,
        so the visit skips it with a notice instead of tapping."""
        game = _Grid({"chain", "midas"})
        game.locked.add("void")
        with mock.patch.object(ds, "_open_suits", return_value="img"), \
                mock.patch.object(ds.ui_nav, "back_to_mine", return_value="mine"), \
                mock.patch.object(ds, "read_grid", side_effect=lambda img: game.grid()):
            ok, note = ds._apply_pair(("chain", "void"), lambda: "img", game.tap,
                                      lambda s: None, game.log.append)
        self.assertTrue(ok, note)
        self.assertNotIn("void", game.eq)
        self.assertNotIn("void", game.taps)
        self.assertTrue(any("void not owned" in m for m in game.log), game.log)


class QueueTest(unittest.TestCase):
    """Owner 2026-12-12: a bomb change queues the swap when the hold ends."""

    def setUp(self):
        ds.reset_pairs()
        self.addCleanup(ds.reset_pairs)

    def test_one_timer_per_due_time(self):
        made = []

        class T:
            def __init__(self, delay, fn):
                made.append((delay, fn))

            def start(self):
                pass
        with mock.patch.object(ds.s, "SUIT_SWITCH", "on", create=True):
            self.assertTrue(ds.manage_pair("plenty", None, None, None, None, now=1000).startswith("holding"))
        self.assertEqual(ds.queue_when_due(lambda: None, now=1010, timer=T), 66.0)
        self.assertIsNone(ds.queue_when_due(lambda: None, now=1020, timer=T))   # already queued
        self.assertEqual(len(made), 1)
        ds._pair["done"] = ds._pair["want"]
        self.assertIsNone(ds.queue_when_due(lambda: None, now=1030, timer=T))   # in place: nothing
