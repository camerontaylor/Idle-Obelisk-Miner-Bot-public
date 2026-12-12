"""Drone suits (features/drone_suits.py): the whole Suits grid and the phase 4d
protocol actuator, on frames saved 2026-12-06 and 2026-12-12 (tests/data/drones)."""
import unittest
from pathlib import Path
from unittest import mock

import cv2

from config import registry
from features import drone_suits as ds

DATA = Path(__file__).resolve().parent / "data" / "drones"
SUITS_ROOT = Path(__file__).resolve().parent.parent / "images"
REAL_OPEN_SUITS = ds._open_suits   # ProtocolTest.setUp patches it for the grid tests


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
        398); fixed rows saw no equipped suit and every swap failed. The grid is
        anchored on the panel border, so both heights read."""
        img = frame("suits_panel_high_midas_only")
        pt = ds.panel_top(img)
        self.assertTrue(185 <= pt <= 189, pt)
        self.assertEqual(ds.equipped(img), {"midas"})
        self.assertTrue(ds.on_suits(img))
        self.assertEqual(ds.tile_at("chain", pt), (282, pt + ds.ROW_DY + ds.TILE_MID))
        self.assertEqual(ds.panel_top(frame("suits_midas_only_one_slot_free")), 387)
        for name in ("main_menu", "mine_after_drones_page_closed", "fuel_tab_chain_6m56"):
            self.assertFalse(ds.on_suits(frame(name)), name)


class _Nav:
    """Frames that follow the taps: the menu path (or a Drones pin), then the
    Suits tab, then the mine after the close X. Only the navigation is faked;
    the grid a protocol test reads comes from _Grid."""

    def __init__(self, drones_pin=False):
        self.page, self.taps, self.drones_pin = "mine", [], drones_pin

    def screen(self):
        if self.page == "mine" and self.drones_pin:
            img = frame("mine_after_drones_page_closed").copy()     # Sell pin -> Drones pin
            img[1486:1536, 275:325] = cv2.imread(str(SUITS_ROOT / ds.pins.TEMPLATES["drones"]))
            return img
        return frame({"mine": "mine_after_drones_page_closed", "main_menu": "main_menu"}.get(self.page,
                                                                                          "suits_midas_frogger_equipped"))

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


class ProtocolSwitchTest(unittest.TestCase):
    """Phase 4d: SUIT_PROTOCOL_ACTUATE (Tuning, default off) is the actuator's
    deepest gate. Off, the decision is journaled and the Drones menu never
    opens; on, the pair is worn."""

    def setUp(self):
        ds.reset_protocol()
        self.addCleanup(ds.reset_protocol)

    def test_off_by_default(self):
        self.assertFalse(registry.by_key("SUIT_PROTOCOL_ACTUATE").default)
        self.assertFalse(getattr(ds.s, "SUIT_PROTOCOL_ACTUATE"))
        with mock.patch.object(ds.s, "SUIT_PROTOCOL_ACTUATE", True, create=True):
            self.assertTrue(ds.protocol_actuate_enabled())

    def test_the_interim_switch_stays_live(self):
        """The live interim pair switcher is the only suit actuator while
        SUIT_PROTOCOL_ACTUATE is off, so its switch must stay usable; the 4c
        ensure() interval is what phase 4d retired and phase 6 removed."""
        switch = registry.by_key("SUIT_SWITCH")
        self.assertFalse(switch.retired)
        self.assertEqual(switch.default, "off")
        self.assertIsNone(registry.by_key("SUIT_SWAP_MIN_INTERVAL_S"))
        with mock.patch.object(ds.s, "SUIT_SWITCH", "on", create=True):
            self.assertTrue(ds.switch_enabled())
        with mock.patch.object(ds.s, "SUIT_SWITCH", "off", create=True):
            self.assertFalse(ds.switch_enabled())

    def test_suit_switching_off_stops_the_interim(self):
        """Owner 2026-12-13: the strategy's Suit switching toggle off stops the
        interim pair switcher even with SUIT_SWITCH on (no Drones menu)."""
        from types import SimpleNamespace
        from features.policy import strategy
        off = SimpleNamespace(drones=SimpleNamespace(switching=False))
        game, logs = _Grid({"starburst", "elixir"}), []
        with mock.patch.object(ds.s, "SUIT_SWITCH", "on", create=True), \
                mock.patch.object(strategy, "current", return_value=off):
            self.assertFalse(ds.switch_enabled())
            self.assertEqual(ds.manage_pair("plenty", None, game.tap, lambda s: None,
                                            logs.append, now=1000), "off")
        self.assertEqual(game.taps, [])

    def test_shadow_opens_no_menu(self):
        game, logs = _Grid({"starburst", "elixir"}), []
        with mock.patch.object(ds.s, "SUIT_PROTOCOL_ACTUATE", False, create=True):
            rec = ds.settle(None, game.tap, lambda s: None, logs.append, ("chain", "midas"), now=1000)
        self.assertEqual(rec["status"], "shadow")
        self.assertEqual(game.taps, [])
        self.assertTrue(any("SUIT_PROTOCOL_ACTUATE off" in m for m in logs), logs)


class InterimPairTest(unittest.TestCase):
    """The live interim pair switcher (SUIT_SWITCH, saturn-autoplay 6108d3e /
    79ae57f), kept as the only actuator while SUIT_PROTOCOL_ACTUATE is off."""

    def setUp(self):
        ds.reset_pairs()
        self.addCleanup(ds.reset_pairs)
        for p in (mock.patch.object(ds.s, "SUIT_SWITCH", "on", create=True),
                  mock.patch.object(ds, "_open_suits", return_value="img"),
                  mock.patch.object(ds.ui_nav, "back_to_mine", return_value="mine")):
            p.start()
            self.addCleanup(p.stop)

    def run_pair(self, game, applied, now, **kw):
        with mock.patch.object(ds, "read_grid", side_effect=lambda img: game.grid()):
            return ds.manage_pair(applied, lambda: "img", game.tap, lambda s: None, game.log.append,
                                  now=now, **kw)

    def test_the_interim_pairs_match_the_protocols_rows(self):
        """Shadow parity: the journal's `suit_interim` is only a comparison if
        the interim's table and the protocol's stars_gold rows name the same
        pair for the same bomb. Guarded here so a change to one side (owner
        2026-12-12 ~22:15: Veinmorpher -> Void + Elixir) cannot drift."""
        from config import strategies
        rows = dict(strategies.SUIT_PROTOCOLS["stars_gold"]["rows"])
        self.assertEqual(tuple(rows["plenty_in_use"]), ds.PAIRS["plenty"])
        self.assertEqual(tuple(rows["veinmorph_in_use"]), ds.PAIRS["veinmorph"])
        self.assertEqual(ds.PAIRS["veinmorph"], ("void", "elixir"))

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
        self.assertEqual(game.eq, {"void", "elixir"})        # owner ~22:15: Elixir, not Starburst

    def test_failed_equip_puts_back_and_backs_off(self):
        game = _Grid({"starburst", "elixir"}, fail=("chain",))
        self.run_pair(game, "plenty", 0)
        self.assertEqual(self.run_pair(game, "plenty", 80), "failed")
        self.assertEqual(game.eq, {"starburst", "elixir"})                   # elixir put back
        self.assertTrue(self.run_pair(game, "plenty", 150).startswith("next try"))
        self.assertEqual(self.run_pair(game, "plenty", 201), "failed")
        self.assertEqual(self.run_pair(game, "plenty", 322), "failed")       # 3rd: backs off
        self.assertGreaterEqual(ds.pair_status()["next_ts"] - 322, 240)
        for _ in range(5):
            self.run_pair(game, "plenty", ds.pair_status()["next_ts"] + 1)
        self.assertTrue(any("backed off to 30 min" in m for m in game.log), game.log)

    def test_unowned_is_skipped_with_a_notice_and_blocked_waits(self):
        game = _Grid({"chain", "midas"}, locked=("void", "angler", "prism", "minotaur"))
        self.run_pair(game, "veinmorph", 0)
        self.assertTrue(self.run_pair(game, "veinmorph", 80).startswith("switched"))
        self.assertIn("elixir", game.eq)
        self.assertEqual(len(game.eq), 2)
        self.assertTrue(any("void not owned" in m for m in game.log), game.log)
        ds.reset_pairs()
        game = _Grid({"midas", "frogger"})
        self.run_pair(game, "plenty", 0)
        self.assertEqual(self.run_pair(game, "plenty", 80, blocked="paused"), "blocked (paused)")
        self.assertEqual(game.taps, [])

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

    def test_queue_when_due_uses_the_interim_clock(self):
        """Owner 2026-12-12: a bomb change queues the swap when the hold ends.
        One timer per due time, and the protocol's own clock is untouched."""
        made = []

        class T:
            def __init__(self, delay, fn):
                made.append((delay, fn))

            def start(self):
                pass
        self.assertTrue(self.run_pair(_Grid({"chain", "midas"}), "plenty", 1000).startswith("holding"))
        protocol_since = ds._state["since"]                                    # untouched by the interim
        self.assertEqual(ds.queue_when_due(lambda: None, now=1010, timer=T), 66.0)
        self.assertIsNone(ds.queue_when_due(lambda: None, now=1020, timer=T))   # already queued
        self.assertEqual(len(made), 1)
        self.assertEqual(ds._state["since"], protocol_since)                   # the protocol's clock
        ds._pair["done"] = ds._pair["want"]
        self.assertIsNone(ds.queue_when_due(lambda: None, now=1030, timer=T))   # in place: nothing


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        ds.reset_protocol()
        self.addCleanup(ds.reset_protocol)
        for p in (mock.patch.object(ds.s, "SUIT_PROTOCOL_ACTUATE", True, create=True),
                  mock.patch.object(ds, "_open_suits", return_value="img"),
                  mock.patch.object(ds.ui_nav, "back_to_mine", return_value="mine")):
            p.start()
            self.addCleanup(p.stop)

    def settle(self, game, want, now, **kw):
        with mock.patch.object(ds, "read_grid", side_effect=lambda img: game.grid()):
            return ds.settle(lambda: "img", game.tap, lambda s: None, game.log.append, want,
                             now=now, **kw)

    def test_hold_then_swap_one_slot_at_a_time(self):
        game = _Grid({"starburst", "elixir"})
        self.assertEqual(self.settle(game, ("chain", "midas"), 1000)["status"], "holding")
        self.assertEqual(self.settle(game, None, 1050)["status"], "leave")   # does not restart the clock
        self.assertEqual(self.settle(game, ("chain", "midas"), 1076)["status"], "switched")
        self.assertEqual(game.eq, {"chain", "midas"})
        self.assertEqual(game.taps, ["elixir", "chain", "starburst", "midas"])
        self.assertLessEqual(game.max_free, 1)                               # never two empty slots
        self.assertEqual(self.settle(game, ("chain", "midas"), 1300)["status"], "in place")
        self.assertEqual(self.settle(game, ("void", "starburst"), 1301)["status"], "holding")
        rec = self.settle(game, ("void", "starburst"), 1376)
        self.assertEqual(rec["status"], "switched")
        self.assertAlmostEqual(rec["hold_s"], ds.HOLD_S, places=1)
        self.assertEqual(game.eq, {"void", "starburst"})

    def test_urgent_skips_the_hold(self):
        """The golden clear must be worn before the clear fires (no 75 s)."""
        game = _Grid({"starburst", "elixir"})
        rec = self.settle(game, ("chain", "midas"), 1000, urgent=True)
        self.assertEqual(rec["status"], "switched")
        self.assertEqual(game.eq, {"chain", "midas"})
        # The next pair still holds its 75 s (started at 1000 -> until 1076), then
        # the attempt interval (120 s after the urgent swap) applies.
        self.assertEqual(self.settle(game, ("void", "starburst"), 1050)["status"], "holding")
        self.assertEqual(self.settle(game, ("void", "starburst"), 1120)["status"], "holding")
        self.assertEqual(self.settle(game, ("void", "starburst"), 1126)["status"], "switched")

    def test_failed_equip_puts_back_and_backs_off(self):
        game = _Grid({"starburst", "elixir"}, fail=("chain",))
        self.settle(game, ("chain", "midas"), 0)
        self.assertEqual(self.settle(game, ("chain", "midas"), 80)["status"], "failed")
        self.assertEqual(game.eq, {"starburst", "elixir"})                   # elixir put back
        self.assertEqual(self.settle(game, ("chain", "midas"), 150)["status"], "wait")
        self.assertEqual(self.settle(game, ("chain", "midas"), 201)["status"], "failed")
        self.assertEqual(self.settle(game, ("chain", "midas"), 322)["status"], "failed")   # 3rd: backs off
        self.assertGreaterEqual(ds.status()["next_ts"] - 322, 240)
        for _ in range(5):
            self.settle(game, ("chain", "midas"), ds.status()["next_ts"] + 1)
        self.assertTrue(any("backed off to 30 min" in m for m in game.log), game.log)

    def test_unowned_is_skipped_with_a_notice_and_blocked_waits(self):
        game = _Grid({"chain", "midas"}, locked=("void", "angler", "prism", "minotaur"))
        self.settle(game, ("void", "starburst"), 0)
        rec = self.settle(game, ("void", "starburst"), 80)
        self.assertEqual(rec["status"], "switched")
        self.assertIn("starburst", game.eq)
        self.assertEqual(len(game.eq), 2)
        self.assertTrue(any("void not owned" in m for m in game.log), game.log)
        ds.reset_protocol()
        game = _Grid({"midas", "frogger"})
        self.settle(game, ("chain", "midas"), 0)
        rec = self.settle(game, ("chain", "midas"), 80, blocked="paused")
        self.assertEqual(rec["status"], "blocked (paused)")
        self.assertEqual(game.taps, [])

    def test_invalid_pair_is_refused(self):
        for want in (("chain", "chain"), ("chain", "midas", "void"), ("nope",)):
            rec = self.settle(_Grid(set()), want, 1000, urgent=True)
            self.assertEqual(rec["status"], "invalid", want)
        self.assertEqual(ds.status()["want"], None)

    def test_urgent_is_blocked_too(self):
        """A golden clear asks for the Plenty pair urgently; the prestige guard
        still wins, so the clear does not open the Drones menu during a run."""
        game = _Grid({"starburst", "elixir"})
        rec = self.settle(game, ("chain", "midas"), 1000, urgent=True, blocked="prestige")
        self.assertEqual(rec["status"], "blocked (prestige)")
        self.assertEqual(game.taps, [])
        self.assertEqual(self.settle(game, ("chain", "midas"), 1001, urgent=True)["status"], "switched")

    def test_a_visit_that_raises_is_a_failed_attempt(self):
        """An exception inside the visit (a stalled screen, a broken tap) must
        not escape: the back-off is stamped and the next pass waits it out."""
        game = _Grid({"chain", "midas"})
        with mock.patch.object(ds, "_apply_pair", side_effect=RuntimeError("screen stalled")) as visit:
            rec = self.settle(game, ("void", "starburst"), 1000, urgent=True)
        self.assertEqual(rec["status"], "failed")
        self.assertIn("screen stalled", rec["why"])
        self.assertEqual(ds.status()["fails"], 1)
        self.assertEqual(visit.call_count, 1)
        self.assertTrue(any("treated as a failed attempt" in m for m in game.log), game.log)
        self.assertEqual(self.settle(game, ("void", "starburst"), 1080)["status"], "wait")

    def test_urgent_skips_a_pair_already_on_record(self):
        """CodeRabbit F3 on PR #13: the golden clear normally finds the pair
        already worn, so an urgent call does not open the menu for it; a pair
        that is not on record is still visited urgently."""
        game = _Grid({"starburst", "elixir"})
        self.assertEqual(self.settle(game, ("chain", "midas"), 1000, urgent=True)["status"], "switched")
        visits = len(game.taps)
        self.assertEqual(self.settle(game, ("chain", "midas"), 1001, urgent=True)["status"], "in place")
        self.assertEqual(len(game.taps), visits)                  # no second visit
        self.assertEqual(self.settle(game, ("void", "starburst"), 1002, urgent=True)["status"], "switched")
        self.assertEqual(self.settle(game, ("void", "starburst"), 1003 + ds.RECHECK_S,
                                     urgent=True)["status"], "switched")   # record expired

    def test_resume_after_a_pause_rechecks_the_suits(self):
        """CodeRabbit F5 on PR #13: pause -> running forgets the pair on record
        and restarts the hold, so a manual suit change during the pause is
        read again; the failure back-off survives the pause."""
        game = _Grid({"chain", "midas"})
        self.settle(game, ("chain", "midas"), 1000, urgent=True)
        self.assertEqual(ds.status()["fails"], 0)
        ds.resume_protocol(now=1010)
        self.assertEqual((ds.status()["done"], ds.status()["since"]), (None, 1010))
        self.assertEqual(self.settle(game, ("chain", "midas"), 1011)["status"], "holding")
        # the post-swap interval (120 s from 1000) survives the resume too
        self.assertEqual(self.settle(game, ("chain", "midas"), 1086)["status"], "wait")
        self.assertEqual(self.settle(game, ("chain", "midas"), 1121)["status"], "switched")
        # a failure back-off is kept: a pause is no reason to hammer a bad tap
        ds.reset_protocol()
        game2 = _Grid({"starburst", "elixir"}, fail=("chain",))
        self.settle(game2, ("chain", "midas"), 0, urgent=True)
        ds.resume_protocol(now=5)
        self.assertEqual(ds.status()["fails"], 1)
        self.assertEqual(self.settle(game2, ("chain", "midas"), 10)["status"], "holding")

    def test_shadow_logs_once_per_decision(self):
        game, logs = _Grid({"starburst", "elixir"}), []
        with mock.patch.object(ds.s, "SUIT_PROTOCOL_ACTUATE", False, create=True):
            for now in (1000, 1010, 1020):
                ds.settle(None, game.tap, lambda s: None, logs.append, ("chain", "midas"), now=now)
            ds.settle(None, game.tap, lambda s: None, logs.append, None, now=1030)
            ds.settle(None, game.tap, lambda s: None, logs.append, None, now=1040)
        self.assertEqual(len([m for m in logs if "SUIT_PROTOCOL_ACTUATE off" in m]), 2, logs)
        self.assertTrue(any("would wear chain+midas" in m for m in logs), logs)

    def test_drones_pin_skips_the_main_menu(self):
        """Owner 2026-12-06: with Drones pinned, one tap opens the page (no
        main-menu detour)."""
        nav = _Nav(drones_pin=True)

        def screen():
            return frame("suits_row2_starburst_elixir") if nav.page == "suits" else nav.screen()

        with mock.patch.object(ds, "_open_suits", REAL_OPEN_SUITS), \
                mock.patch.object(ds, "_poll", lambda sc, sl, pred, t, step=0.3: (screen(), True)):
            img = ds._open_suits(screen, nav.tap, lambda s: None, lambda m: None)
        self.assertIsNotNone(img)
        self.assertEqual(nav.page, "suits")
        self.assertEqual(len(nav.taps), 1, nav.taps)
        self.assertTrue(abs(nav.taps[0][0] - 300) <= 2 and abs(nav.taps[0][1] - 1511) <= 2, nav.taps)


if __name__ == "__main__":
    unittest.main()
