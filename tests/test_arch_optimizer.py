"""Stat-split enumeration in tools/arch_optimizer.py. Offline: the engine is
only loaded by load_engine(), which these tests never call."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import arch_optimizer as opt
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


class Row45CapTests(unittest.TestCase):
    """Row 45 raises every stat point cap by 5. Before PR #190 the search
    bounds were a fixed dict, so the standing advice "re-run the optimizer
    after buying row 45" would have returned the old answer without saying
    so - Luck 26-30 was simply never sampled (CodeRabbit on #190)."""

    def _profile(self, level_45):
        import json, tempfile, pathlib
        data = {"read_at": "2026-12-26T18:01:00", "arch_level": 62, "highest_stage": 47,
                "engine_upgrades": {"45": level_45}, "cards": {},
                "split": {"Str": 1, "Agi": 1, "Per": 1, "Int": 1, "Luck": 25}}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "latest.json"
            path.write_text(json.dumps(data))
            return opt.profile_from_game(str(path))

    def test_the_caps_rise_by_five_and_the_note_says_so(self):
        prof, _popup, notes = self._profile(1)
        self.assertEqual(prof["CAP"], {"Str": 55, "Agi": 55, "Per": 30, "Int": 30, "Luck": 30})
        self.assertTrue(any("every stat point cap +5" in n for n in notes), notes)

    def test_the_caps_are_untouched_while_the_row_is_unbought(self):
        prof, _popup, notes = self._profile(0)
        self.assertNotIn("CAP", prof)
        self.assertFalse([n for n in notes if "stat point cap" in n])

    def test_luck_thirty_becomes_reachable(self):
        prof, _popup, _notes = self._profile(1)
        saved = dict(opt.CAP)
        try:
            opt.apply_profile(prof)
            self.assertTrue(any(b["Luck"] == 30 for b in opt.grid(34)))
        finally:
            opt.CAP.clear()
            opt.CAP.update(saved)
        # and back to 25 once the profile is undone
        self.assertFalse(any(b["Luck"] == 30 for b in opt.grid(34)))


class CardReadMarkerTests(unittest.TestCase):
    def _write(self, data):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "latest.json"
        path.write_text(json.dumps(data))
        return str(path)

    def _read(self, **extra):
        data = {"read_at": "2026-12-25T10:00:00", "arch_level": 47, "highest_stage": 22,
                "cards": {"dirt1": 2, "com1": 3},
                "split": {"Str": 3, "Agi": 2, "Per": 18, "Int": 0, "Luck": 24}}
        data.update(extra)
        return self._write(data)

    def test_game_cards_refuses_an_old_positional_read(self):
        path = self._read()
        with self.assertRaises(ValueError) as cm:
            opt.profile_from_game(path, use_cards=True)
        self.assertIn("positional", str(cm.exception))
        self.assertIn("Run the Archaeology read again", str(cm.exception))

    def test_game_cards_uses_a_read_named_by_art(self):
        path = self._read(cards_named_by_art=True)
        prof, _popup, notes = opt.profile_from_game(path, use_cards=True)
        self.assertEqual(prof["CARDS"], {"dirt1": 2, "com1": 3})
        self.assertFalse([n for n in notes if "positional" in n])

    def test_game_cards_replace_the_hand_set_cards_only_when_the_read_is_whole(self):
        # review, PR #294. A whole read is every card owned: a card it lacks is
        # not owned there, so the hand-set default must not be simulated.
        saved = dict(opt.CARDS)
        try:
            prof, _popup, _notes = opt.profile_from_game(self._read(cards_named_by_art=True), use_cards=True)
            opt.apply_profile(prof)
            self.assertEqual(opt.CARDS, {"dirt1": 2, "com1": 3})
            # cards carried over from an earlier read are the whole set too
            opt.CARDS.clear(); opt.CARDS.update(saved)
            prof, _popup, notes = opt.profile_from_game(
                self._read(cards_named_by_art=True, card_failed=["card 3: not identified"],
                           cards_read_at="2026-12-24T09:00:00"), use_cards=True)
            self.assertEqual(prof["CARDS"], {"dirt1": 2, "com1": 3})
            self.assertTrue(any("levels of 2026-12-24T09:00:00 kept" in n for n in notes), notes)
            # a read that is short with nothing to stand on keeps the hand-set rest
            prof, _popup, notes = opt.profile_from_game(
                self._read(cards_named_by_art=True, failed=["card 3: not identified (nearest rare1 0.50)"]),
                use_cards=True)
            self.assertEqual(prof["CARDS"], {**saved, "dirt1": 2, "com1": 3})
            self.assertTrue(any("incomplete" in n for n in notes), notes)
        finally:
            opt.CARDS.clear()
            opt.CARDS.update(saved)

    def test_an_old_read_is_ignored_without_game_cards(self):
        prof, _popup, notes = opt.profile_from_game(self._read())
        self.assertNotIn("CARDS", prof)
        self.assertTrue(any("positional" in n and "ignored" in n for n in notes), notes)

    def test_a_new_read_without_game_cards_is_ignored_without_the_old_warning(self):
        prof, _popup, notes = opt.profile_from_game(self._read(cards_named_by_art=True))
        self.assertNotIn("CARDS", prof)
        self.assertTrue(any("ignored" in n and "--game-cards" in n for n in notes), notes)
        self.assertFalse(any("positional" in n for n in notes), notes)

    def test_the_cli_refuses_old_game_cards_with_a_clear_message(self):
        path = self._read()
        argv = ["arch_optimizer.py", "--from-game-path", path, "--game-cards", "check"]
        err = io.StringIO()
        with mock.patch.object(sys, "argv", argv):
            with contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as cm:
                    opt.main()
        self.assertNotEqual(cm.exception.code, 0)
        self.assertIn("positional", err.getvalue())
        self.assertIn("Run the Archaeology read again", err.getvalue())


class SearchJsonFlagTests(unittest.TestCase):
    """`search --json PATH` is how the dashboard reads a finished search
    (features/arch_search.py). Nothing there parses the human table, so the
    flag disappearing would break the Archaeology tab silently."""

    def help_text(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["arch_optimizer.py", *argv]):
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
                opt.main()
        self.assertEqual(caught.exception.code, 0)
        return out.getvalue()

    def test_search_takes_a_json_path(self):
        self.assertIn("--json", self.help_text("search", "--help"))

    def test_the_other_commands_do_not(self):
        self.assertNotIn("--json", self.help_text("compare", "--help"))

    def test_the_dashboard_s_command_is_one_the_tool_takes(self):
        """Every flag features/arch_search.py sends has to exist here, with a
        value the parser accepts: a renamed flag would otherwise show up as a
        search that fails the moment the button is pressed."""
        from features import arch_search
        cmd = arch_search.command(4, 2, None, "out.json")
        argv = cmd[cmd.index("tools/arch_optimizer.py") + 1:]
        text = self.help_text("search", "--help") + self.help_text("--help")
        for flag in (a for a in argv if a.startswith("--")):
            self.assertIn(flag, text, flag)
        targets = [argv[i + 1] for i, a in enumerate(argv) if a == "--target"]
        self.assertEqual(targets, list(arch_search.SEARCH_TARGETS))
        for target in targets:
            self.assertIn(target, opt.TIER.keys() | {"xp", "floor", "reach"}, target)

