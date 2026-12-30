"""features/star_levels.py on real Stargazing frames (2026-12-25, saturn)."""
import unittest
from pathlib import Path
from unittest import mock

import cv2

from features import game_data, star_levels as sl, zodiac
from game import star_costs

DATA = Path(__file__).parent / "data" / "star_levels"
DISCOVER = (675, 218, 825, 308)          # the "Discover New Star" button (gems)


def frame(name):
    return cv2.imread(str(DATA / f"{name}.png"))


def without_aries():
    """top.png after Aries reached its cap: its row is gone, Libra moved up."""
    img, out = frame("top"), frame("top")
    out[470:1360] = frame("past_end")[470:1360]
    out[470:860] = img[877:1267]
    out[877:1260] = frame("scrolled")[614:997]
    return out


def brief(img):
    return [(r["sign"], r["y"], r["level"], r["cap"], r["have"], r["cost"], r["lit"]) for r in sl.read_rows(img)]


class Clean(unittest.TestCase):
    def setUp(self):
        sl.reset()
        zodiac.forget_noted()
        self.addCleanup(sl.reset)
        self.addCleanup(zodiac.forget_noted)
        self.logs = []


class ReadRowsTest(Clean):
    def test_rows_of_real_frames(self):
        aries = ("aries", 478, 20, 21, 17167, 10408, True)
        self.assertEqual(brief(frame("top")), [aries, ("libra", 885, 18, 21, 64289, 13323, True)])
        self.assertEqual(brief(frame("scrolled")), [("aquarius", 622, 9, 11, 75850, 44274, True)])
        self.assertEqual(brief(frame("libra_bought"))[1], ("libra", 885, 19, 21, 50966, 16653, True))

    def test_orion_row_that_cannot_be_paid_yet(self):
        self.assertEqual(brief(frame("orion")), [("orion", 478, 1, 21, 0, 125000, False)])
        self.assertFalse(sl.affordable(sl.read_rows(frame("orion"))[0]))

    def test_hercules_row_below_orion(self):
        rows = sl.read_rows(frame("hercules"))
        self.assertEqual([(r["sign"], r["level"], r["cap"], r["have"], r["lit"]) for r in rows],
                         [("orion", 7, 21, 142000, False), ("hercules", 1, 21, 0, False)])
        self.assertEqual([r["cost"] for r in rows], [524000, 175000])
        self.assertFalse(any(sl.affordable(r) for r in rows))

    def test_draco_row_below_hercules(self):
        """Frame of 2026-12-31 09:26: Hercules' row is scrolled half out and
        is not read; Draco is 3/22 with 192278 of the 422500 its next level costs."""
        rows = sl.read_rows(frame("draco"))
        self.assertEqual([(r["sign"], r["level"], r["cap"], r["have"], r["cost"], r["lit"]) for r in rows],
                         [("draco", 3, 22, 192278, 422500, False)])
        self.assertFalse(sl.affordable(rows[0]))

    def test_the_caps_of_the_rows_read_are_kept(self):
        """Draco reads 3/22, what the calculation gives with two bought cap
        levels; a cap above it (28 here, as Aries had on 2026-12-31) is the
        one that then counts."""
        rows = sl.read_rows(frame("draco"))
        sl._note_rows(rows)
        self.assertEqual(zodiac._noted_caps, {"draco": 22})
        sl._note_rows([{**rows[0], "sign": "aries", "level": 24, "cap": 28}])
        self.assertEqual(zodiac.cap("aries", 2), 28)
        self.assertNotIn("aries", zodiac.maxed_signs({"aries": 24}, 2))
        self.assertIn("aries", zodiac.maxed_signs({"aries": 28}, 2))

    def test_a_row_flashing_after_its_purchase_is_not_offered(self):
        self.assertEqual([r["sign"] for r in sl.read_rows(frame("flash")) if sl.affordable(r)], ["aquarius"])

    def test_nothing_to_tap_elsewhere(self):
        for name in ("past_end", "super_stars_tab"):
            self.assertEqual(sl.read_rows(frame(name)), [], name)
        self.assertEqual(sl.read_rows(None), [])

    def test_a_buy_tap_never_lands_on_the_header_or_the_tab_bar(self):
        self.assertGreater(sl.ROW_MIN_Y + sl.BUY[1] - 40, DISCOVER[3] + 200)
        self.assertLess(sl.ROW_MAX_Y + sl.BUY[1] + 50, 1362)

    def test_dark_button_or_unread_number_is_not_affordable(self):
        row = sl.read_rows(frame("top"))[0]
        self.assertTrue(sl.affordable(row))
        for change in ({"lit": False}, {"sign": None}, {"cost": None}, {"have": 10407}, {"level": 21}):
            self.assertFalse(sl.affordable({**row, **change}), change)

    def test_page_costs_match_the_table(self):
        for name in ("top", "scrolled", "libra_bought"):
            for row in sl.read_rows(frame(name)):
                self.assertEqual(row["cost"], star_costs.cost(row["sign"], row["level"]))


class CostTableTest(unittest.TestCase):
    def test_every_sign_is_priced_up_to_its_highest_cap(self):
        for sign, base in zodiac.BASE_CAPS.items():
            for level in range(1, base + 2):
                self.assertIsNotNone(star_costs.cost(sign, level), (sign, level))
            table = star_costs.COSTS[sign]
            # every level the wiki lists (a real cap can be far above base + 2), and none after
            self.assertIsNotNone(star_costs.cost(sign, len(table)), sign)
            self.assertIsNone(star_costs.cost(sign, len(table) + 1), sign)
            self.assertEqual(list(table), sorted(set(table)), sign)


class CalculationTest(Clean):
    def levels(self, bonus=1, **levels):
        for name, value in (("permanent_levels", levels), ("permanent_cap_bonus", bonus)):
            patch = mock.patch.object(zodiac, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_capped_stars_are_left_out(self):
        self.levels(aries=20, taurus=21, ophiuchus=3, aquarius=9)
        self.assertEqual(sl.open_stars(), {"aries": 10408, "aquarius": 44274})

    def test_due_and_wait(self):
        stars = {"aries": 10408, "libra": 13323}
        sl.note_balance("aries", 1000, 1000.0)
        sl.note_balance("libra", 20000, 1000.0)
        self.assertEqual(sl.due(stars, 1000.0), ["libra"])
        sl._blocked["libra"] = 5000.0
        self.assertEqual(sl.due(stars, 1000.0), [])
        self.assertEqual(sl.read_wait(stars, 300, 1800, 1000.0), sl.FIRST_READ_S)
        sl.note_balance("aries", 7000, 1600.0)         # 10 a second: 341 s to go
        self.assertAlmostEqual(sl.read_wait(stars, 300, 1800, 1600.0), 340.8)
        self.assertEqual(sl.read_wait(stars, 600, 1800, 1600.0), 600)
        self.assertEqual(sl.read_wait(stars, 3600, 1800, 1600.0), 3600)      # inverted limits
        sl.note_balance("aries", 7000, 2200.0)         # its floors rotated away
        self.assertEqual(sl.read_wait(stars, 300, 1800, 2200.0), 1800)

    def test_no_screenshot_and_no_input_while_nothing_is_due(self):
        self.levels(aries=20)
        sl.note_balance("aries", 100, 1000.0)
        sl._next_read = float("inf")
        never = mock.Mock(side_effect=AssertionError("touched the game"))
        self.assertEqual(sl.tick(never, never, never, self.logs.append), [])

    def test_the_caps_are_read_every_caps_read_s(self):
        """Owner 2026-12-31: "we need to occasionally read caps (30m)". The
        export has no caps, so a star whose cap was raised counts as capped
        (here: every star) until the page is read."""
        self.levels(aries=21)
        clock, where = [5000.0], ["menu"]
        with mock.patch.object(sl.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(sl.ui_nav, "where", side_effect=lambda _img: where[0]), \
                mock.patch.object(sl, "collect", return_value=([], {"aries", "draco"})) as page:
            args = (mock.Mock(), mock.Mock(), mock.Mock(), self.logs.append)
            self.assertEqual(sl.tick(*args, caps_read_s=1800), [])       # not on the mine: not now
            page.assert_not_called()
            where[0] = "mine"
            sl.tick(*args, caps_read_s=1800)                              # the first one after the start
            self.assertEqual(page.call_count, 1)
            self.assertEqual(page.call_args.args[0], zodiac.SIGNS)        # down the whole list
            self.assertEqual(page.call_args.kwargs["max_scrolls"], sl.CAPS_SCROLLS)
            clock[0] += 1799.0
            sl.tick(*args, caps_read_s=1800)
            self.assertEqual(page.call_count, 1)
            clock[0] += 2.0
            sl.tick(*args, caps_read_s=1800)
            self.assertEqual(page.call_count, 2)
            page.return_value = (None, set())                             # the page did not open
            clock[0] += 1800.0
            sl.tick(*args, caps_read_s=1800)
            clock[0] += sl.RETRY_S - 1
            sl.tick(*args, caps_read_s=1800)
            self.assertEqual(page.call_count, 3)
            clock[0] += 2.0
            sl.tick(*args, caps_read_s=1800)
            self.assertEqual(page.call_count, 4)
        self.assertTrue(any("cap read: aries" in line and "draco" in line for line in self.logs), self.logs)

    def test_no_cap_read_when_switched_off_or_paused(self):
        self.levels(aries=21)
        never = mock.Mock(side_effect=AssertionError("touched the game"))
        self.assertEqual(sl.tick(never, never, never, self.logs.append, caps_read_s=0), [])
        with mock.patch.object(sl.state, "automation_paused", True, create=True):
            self.assertEqual(sl.tick(never, never, never, self.logs.append, caps_read_s=1800), [])

    def test_a_cap_read_follows_the_list_past_the_usual_scrolls(self):
        """One row a frame and a list that keeps moving: a purchase visit
        turns back after MAX_SCROLLS swipes, a cap read goes on to the end;
        both leave the list at its top."""
        names = [n for n in zodiac.SIGNS[:sl.MAX_SCROLLS + 4]]
        at = [0]
        row = sl.read_rows(frame("draco"))[0]

        def rows(_img):
            return [{**row, "sign": names[min(at[0], len(names) - 1)], "lit": False, "cap": 30}]

        def swipe(direction, **_k):
            at[0] = at[0] + 1 if direction == "up" else max(0, at[0] - 1)
            return True
        with mock.patch.object(sl.targets, "_open_page", return_value=frame("draco")), \
                mock.patch.object(sl.ui_nav, "back_to_mine", return_value="mine"), \
                mock.patch.object(sl.ui_nav, "where", return_value="mine"), \
                mock.patch.object(sl, "read_rows", side_effect=rows), \
                mock.patch.object(sl, "scroll", side_effect=swipe):
            io = (lambda: frame("draco"), mock.Mock(), lambda _s: None, self.logs.append)
            _bought, seen = sl.collect(zodiac.SIGNS, *io)
            self.assertEqual((len(seen), at[0]), (sl.MAX_SCROLLS + 1, 0))
            sl.tick(*io, caps_read_s=1800)
            self.assertEqual(at[0], 0)
        self.assertEqual(zodiac._noted_caps, {name: 30 for name in names})
        self.assertEqual(sum("read off the page" in line for line in self.logs), len(names))

    def test_all_capped_reads_nothing_even_when_a_read_is_overdue(self):
        self.levels(aries=21)
        never = mock.Mock(side_effect=AssertionError("touched the game"))
        for _ in range(2):
            self.assertEqual(sl.tick(never, never, never, self.logs.append), [])
        self.assertEqual(len(self.logs), 1)             # said once

    def test_balances_are_read_once_and_only_a_covered_cost_opens_the_page(self):
        self.levels(aries=20)
        have = {"aries": 9000.0}
        ts = [0.0]

        def refresh(*_a, **_k):
            ts[0] += 1000.0
            return []
        with mock.patch.object(game_data, "refresh", side_effect=refresh) as read, \
                mock.patch.object(game_data, "tab_ts", side_effect=lambda _t: ts[0]), \
                mock.patch.object(game_data, "panel_value", side_effect=lambda _t, s, **_k: have.get(s)), \
                mock.patch.object(sl.ui_nav, "where", return_value="mine"), \
                mock.patch.object(sl, "collect", return_value=(["aries 20 -> 21"], {"aries"})) as page:
            args = (mock.Mock(), mock.Mock(), mock.Mock(), self.logs.append)
            sl.tick(*args)
            sl.tick(*args)
            self.assertEqual((read.call_count, page.call_count), (1, 0))
            sl._next_read, have["aries"] = 0.0, 10408.0
            self.assertEqual(sl.tick(*args), ["aries 20 -> 21"])
            self.assertEqual((read.call_count, page.call_count), (2, 1))
            sl.tick(*args)                              # still "due": left for an hour, not reopened
            self.assertEqual(page.call_count, 1)

    def rows(self, *rows):
        from features import resource_panel
        made = [resource_panel.Row(index=i, y=0, x=0, gain=None, per_min=False, total=total, raw="",
                                   icon=icon, kind=kind, known_icon=known)
                for i, (icon, kind, total, known) in enumerate(rows)]
        return mock.patch.object(resource_panel, "latest", return_value=made)

    def test_the_resource_panel_names_the_signs_it_could_pay_for(self):
        stars = {"aries": 10408, "cancer": 500, "leo": 900}
        with self.rows(("star_aries", "star", 10400.0, True),        # rounded: counts when >= cost only
                       ("star_cancer_2", "star", 500.0, True),       # a second icon of the same sign
                       ("star_cancer", "star", 510.0, True),         # named once
                       ("star_leo", "star", None, True),             # unread total
                       ("star_super", "star", 9e9, True),            # not a sign
                       ("ore_leo", "ore", 9e9, True),
                       ("u123", "star", 9e9, False)) as latest:
            self.assertEqual(sl.passive_due(stars, 1000.0), ["cancer"])
            latest.assert_called_once_with(sl.PASSIVE_MAX_AGE_S)
            sl._blocked["cancer"] = 5000.0
            self.assertEqual(sl.passive_due(stars, 1000.0), [])
        with mock.patch("features.resource_panel.latest", side_effect=RuntimeError("x")):
            self.assertEqual(sl.passive_due(stars, 1000.0), [])

    def test_a_fresh_panel_total_brings_the_exact_read_forward_within_the_minimum(self):
        self.levels(aries=20)
        have, ts, clock = {"aries": 9000.0}, [0.0], [10000.0]

        def refresh(*_a, **_k):
            ts[0] = clock[0]
            return []
        with mock.patch.object(game_data, "refresh", side_effect=refresh) as read, \
                mock.patch.object(game_data, "tab_ts", side_effect=lambda _t: ts[0]), \
                mock.patch.object(game_data, "panel_value", side_effect=lambda _t, s, **_k: have.get(s)), \
                mock.patch.object(sl.ui_nav, "where", return_value="mine"), \
                mock.patch.object(sl.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(sl, "collect", return_value=(["aries 20 -> 21"], {"aries"})) as page:
            args = (mock.Mock(), mock.Mock(), mock.Mock(), self.logs.append)
            sl.tick(*args)                                  # the first read: 9000, not enough
            self.assertEqual(read.call_count, 1)
            self.assertGreaterEqual(sl._next_read, clock[0] + sl.MIN_READ_S)
            with self.rows(("star_aries", "star", 10400.0, True)):      # below the cost: no hint
                clock[0] += 400.0
                sl.tick(*args)
            self.assertEqual(read.call_count, 1)
            with self.rows(("star_aries", "star", 10500.0, True)):
                clock[0] = ts[0] + sl.MIN_READ_S - 1                    # too soon after the last read
                sl.tick(*args)
                self.assertEqual(read.call_count, 1)
                clock[0] = ts[0] + sl.MIN_READ_S
                sl.tick(*args)                                          # read now; the exact 9000 decides
                self.assertEqual((read.call_count, page.call_count), (2, 0))
                have["aries"] = 10450.0
                clock[0] += sl.MIN_READ_S
                self.assertEqual(sl.tick(*args), ["aries 20 -> 21"])
                self.assertEqual((read.call_count, page.call_count), (3, 1))
        self.assertEqual(sum("resource panel shows enough for aries" in m for m in self.logs), 2)

    def test_a_hinted_read_that_fails_is_not_repeated_every_check(self):
        self.levels(aries=20)
        clock = [10000.0]
        sl._next_read = float("inf")
        with mock.patch.object(game_data, "refresh", return_value=["stars"]) as read, \
                mock.patch.object(game_data, "tab_ts", return_value=0.0), \
                mock.patch.object(sl.ui_nav, "where", return_value="mine"), \
                mock.patch.object(sl.time, "time", side_effect=lambda: clock[0]), \
                self.rows(("star_aries", "star", 20000.0, True)):
            args = (mock.Mock(), mock.Mock(), mock.Mock(), self.logs.append)
            for _ in range(4):
                sl.tick(*args)
                clock[0] += 60.0
            self.assertEqual(read.call_count, 1)

    def test_a_hint_away_from_the_mine_reads_nothing_and_is_not_used_up(self):
        self.levels(aries=20)
        sl._next_read = float("inf")
        with mock.patch.object(game_data, "refresh") as read, \
                mock.patch.object(game_data, "tab_ts", return_value=0.0), \
                mock.patch.object(sl.ui_nav, "where", return_value="menu"), \
                self.rows(("star_aries", "star", 20000.0, True)):
            self.assertEqual(sl.tick(mock.Mock(), mock.Mock(), mock.Mock(), self.logs.append), [])
        read.assert_not_called()
        self.assertEqual(sl._hint_ts, 0.0)

    def test_a_failed_read_waits(self):
        self.levels(aries=20)
        with mock.patch.object(game_data, "refresh", return_value=["stars"]) as read, \
                mock.patch.object(game_data, "tab_ts", return_value=0.0), \
                mock.patch.object(sl.ui_nav, "where", return_value="mine"):
            for _ in range(3):
                sl.tick(mock.Mock(), mock.Mock(), mock.Mock(), self.logs.append)
        self.assertEqual(read.call_count, 1)


class PageFlowTest(Clean):
    """The visit against a small model of the page made of the real frames."""

    def run_page(self, frames, wanted, moves):
        """`moves`: {(state, sign tapped): next state}."""
        at, taps = [0], []

        def tap(x, y):
            taps.append((x, y))
            row = next((r for r in sl.read_rows(frames[at[0]]) if abs(r["y"] + sl.BUY[1] - y) < 20), None)
            self.assertIsNotNone(row, f"tapped {x},{y}, which is no star's Buy button")
            at[0] = moves.get((at[0], row["sign"]), at[0])
        with mock.patch.object(sl.targets, "_open_page", return_value=frames[0]), \
                mock.patch.object(sl.ui_nav, "back_to_mine", return_value="mine") as closed, \
                mock.patch.object(sl, "scroll", return_value=True) as scrolled:
            result = sl.collect(wanted, lambda: frames[at[0]], tap, lambda _s: None, self.logs.append)
        closed.assert_called_once()
        return result, taps, scrolled

    def test_buys_the_capped_star_then_the_one_that_moved_up(self):
        dim = without_aries()                           # Libra bought, now short
        for y in (740, 1147):                           # and Aquarius' button dark too
            dim[y:y + 86, 608:758] //= 2
        dim[482:516, 676:708] = frame("libra_bought")[889:923, 676:708]       # "19"
        frames = [frame("top"), without_aries(), dim]
        (bought, seen), taps, _ = self.run_page(frames, ["aries", "libra"], {(0, "aries"): 1, (1, "libra"): 2})
        self.assertEqual(bought, ["aries 20 -> 21", "libra 18 -> 19"])
        self.assertEqual(taps, [(683, 782), (683, 782)])
        self.assertEqual(zodiac._noted["aries"], 21)
        self.assertLessEqual({"aries", "libra"}, seen)

    def test_a_balance_that_keeps_rising_does_not_hide_the_row(self):
        """Live 2026-12-25 15:24: Aquarius could pay, but auto-catch raised its
        balance between any two frames and the row never counted as settled."""
        real, count = sl.read_rows, [0]

        def rising(img):
            count[0] += 1
            return [{**r, "have": r["have"] + count[0]} for r in real(img)]
        with mock.patch.object(sl, "read_rows", side_effect=rising):
            rows = sl._settled_rows(lambda: frame("scrolled"), lambda _s: None)
        self.assertEqual([r["sign"] for r in rows], ["aquarius"])
        self.assertTrue(sl.affordable(rows[0]))

    def test_a_page_that_does_not_open_leaves_no_menu_behind(self):
        with mock.patch.object(sl.targets, "_open_page", return_value=None), \
                mock.patch.object(sl.ui_nav, "back_to_mine") as closed:
            self.assertEqual(sl.collect(["aries"], None, None, None, self.logs.append), (None, set()))
        closed.assert_called_once()

    def test_a_tap_without_effect_is_not_a_purchase_and_not_repeated(self):
        (bought, _seen), taps, _ = self.run_page([frame("top")], ["aries"], {})
        self.assertEqual((bought, len(taps)), ([], 1))
        self.assertNotEqual(zodiac._noted.get("aries"), 21)

    def test_an_unreadable_row_does_not_stop_the_others(self):
        before, after = without_aries(), without_aries()
        for img in (before, after):
            img[1189 - 15:1189 + 30, 620:750] = img[1240, 700]                # Aquarius: no cost text
        after[482:516, 676:708] = frame("libra_bought")[889:923, 676:708]
        after[752:832, 608:758] //= 2
        (bought, _seen), _taps, _ = self.run_page([before, after], ["libra"], {(0, "libra"): 1})
        self.assertEqual(bought, ["libra 18 -> 19"])

    def test_scrolls_for_a_star_below_and_gives_up_at_the_end(self):
        short = frame("top")
        for y in (740, 1147):
            short[y:y + 86, 608:758] //= 2              # both buttons dark
        (bought, seen), taps, scrolled = self.run_page([short], ["aquarius"], {})
        self.assertEqual((bought, taps), ([], []))
        # nothing moved: the end; then back up until nothing moves there either
        self.assertEqual([c.args[0] for c in scrolled.call_args_list], ["up", "down", "down"])
        self.assertNotIn("aquarius", seen)

    def test_a_list_left_at_its_end_is_followed_back_to_the_top(self):
        """Live 2026-12-31 10:40: a cap read had left the list at Draco, the
        game opened it there again, and Gemini (the second row) had "no row
        on the page": blocked for an hour."""
        frames, at, moves = {"end": frame("draco"), "top": frame("orion")}, ["end"], []

        def swipe(direction, **_k):
            moves.append(direction)
            at[0] = "top" if direction == "down" else "end"
            return True
        with mock.patch.object(sl.targets, "_open_page", return_value=frames["end"]), \
                mock.patch.object(sl.ui_nav, "back_to_mine", return_value="mine"), \
                mock.patch.object(sl, "scroll", side_effect=swipe):
            bought, seen = sl.collect(["orion"], lambda: frames[at[0]], mock.Mock(), lambda _s: None,
                                      self.logs.append)
        self.assertEqual((bought, seen, moves), ([], {"draco", "orion"}, ["up", "down"]))


class ZodiacNotesTest(Clean):
    def test_a_bought_level_counts_before_the_next_export(self):
        self.assertEqual(zodiac._with_noted({"aries": 20, "leo": 4}), {"aries": 20, "leo": 4})
        zodiac.note_level("aries", 21)
        self.assertEqual(zodiac._with_noted({"aries": 20, "leo": 4}), {"aries": 21, "leo": 4})
        self.assertIn("aries", zodiac.maxed_signs(zodiac._with_noted({"aries": 20}), bonus=1))


if __name__ == "__main__":
    unittest.main()
