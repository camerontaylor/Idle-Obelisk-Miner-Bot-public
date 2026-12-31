"""Archaeology read (features/archaeology.py, core/mono_text.py): the readers
on frames recorded 2026-12-20 (tests/data/archaeology/, the owner navigating
by hand), and the flow on a fake game that follows the taps and drags."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from features import archaeology as arch  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "archaeology"
AGENT_DATA = Path(__file__).resolve().parent / "data" / "agent_jobs"
MINE = Path(__file__).resolve().parent / "data" / "stats_export" / "mine.png"
_frames = {}


def frame(name):
    if name not in _frames:
        if name == "mine":
            path = MINE
        else:
            path = DATA / f"{name}.png"
            if not path.exists():
                path = AGENT_DATA / f"{name}.png"
        img = cv2.imread(str(path))
        assert img is not None, name
        _frames[name] = img
    return _frames[name]


POPUP = {"arch_level": 44, "highest_stage": 15, "max_stamina": 170, "current_stamina": 145, "damage": 118,
         "armor_pen": 61, "atk_speed": 1, "crit_chance": 50.25, "crit_damage": 2.01, "super_crit_chance": 5.60,
         "super_crit_damage": 2, "ability_instacharge": 0, "gold_crosshair_chance": 10.50,
         "gold_crosshair_multi": 3, "exp_gain": 1.92, "fragment_gain": 2.55, "exp_mod_chance": 4.20,
         "exp_mod_gain": 3, "loot_mod_chance": 9.75, "loot_mod_gain": 5, "speed_mod_chance": 4.80,
         "speed_mod_gain": 10, "speed_mod_atk_rate": 2, "stamina_mod_chance": 5.25, "stamina_mod_gain": 5}
LEVELS = {3: (1, 48), 4: (0, 25), 5: (3, 25), 20: (16, 25), 21: (14, 20), 22: (1, 10), 23: (2, 5)}

CARD_LEVELS_15 = {
    "dirt1": 3, "dirt2": 3, "dirt3": 3,
    "com1": 3, "com2": 2, "com3": 2,
    "rare1": 3, "rare2": 1, "rare3": 1,
    "epic1": 3, "epic2": 1,
    "leg1": 3, "leg2": 1,
    "myth1": 2, "myth2": 1,
}
# Epic III appeared on 2026-12-28 at level 65 / highest stage 53: the first
# 16-card row, and the first new card since the templates were cut.
CARD_LEVELS_16 = {
    "dirt1": 3, "dirt2": 3, "dirt3": 3,
    "com1": 3, "com2": 2, "com3": 2,
    "rare1": 3, "rare2": 2, "rare3": 2,
    "epic1": 3, "epic2": 2, "epic3": 2,
    "leg1": 3, "leg2": 2,
    "myth1": 3, "myth2": 2,
}
# Legendary III appeared on 2026-12-29 at level 67 / highest stage 57: the
# first 17-card row. Common III is polychrome in this frame.
CARD_LEVELS_17 = {
    "dirt1": 3, "dirt2": 3, "dirt3": 3,
    "com1": 3, "com2": 2, "com3": 3,
    "rare1": 3, "rare2": 2, "rare3": 2,
    "epic1": 3, "epic2": 2, "epic3": 2,
    "leg1": 3, "leg2": 2, "leg3": 2,
    "myth1": 3, "myth2": 2,
}
# Mythic III, silver, on 2026-12-30 at level 69 / highest stage 66. The same
# frame has the "Fish" section under Archaeology, which the 18th card made a problem:
# it filled the second row, so the Fish cards sit where a third row would.
CARD_LEVELS_18 = {**CARD_LEVELS_17, "myth3": 1}
CARD_LEVELS_13 = {
    "dirt1": 3, "dirt2": 3, "dirt3": 2,
    "com1": 3, "com2": 2, "com3": 2,
    "rare1": 3, "rare2": 1,
    "epic1": 3, "epic2": 1,
    "leg1": 2, "leg2": 1,
    "myth1": 2,
}
CARD_LEVELS_4 = {"dirt1": 3, "com1": 2, "rare1": 3, "epic1": 2}
CARD_FRAMES_15 = ("cards_arch_section", "cards_arch_section_low", "cards_refused_ambiguous_rect",
                  "cards_tooltip_leg1_polychrome", "cards_tooltip_leg2_standard",
                  "cards_tooltip_myth2_standard")


def card_top(img):
    m = arch._find(img, arch.CARDS_LABEL_TPL, arch.CARDS_LABEL_ROI, arch.CARDS_LABEL_THRESHOLD)
    return m["y"] + arch.CARD_DY


def card_x(col):
    return arch.CARD_X0 + round(col * arch.CARD_DX_NUM / arch.CARD_DX_DEN)


class ReaderTests(unittest.TestCase):
    def test_popup_values(self):
        values, texts, failed = arch.read_popup(frame("popup"))
        self.assertEqual(failed, [])
        self.assertEqual(values, {k: float(v) for k, v in POPUP.items()})
        self.assertEqual(texts["Crit Chance"], "50.25%")
        self.assertEqual(texts["Atk Speed"], "1/sec")

    def test_popup_s49_reads_the_two_ultra_lines(self):
        # The capital U had no template in the small font, so these two lines
        # read as 'Dltra Crit Chance' and 'Hltra Crit Damage' and failed on
        # every read from 2026-12-26 12:20 on. Both halves are needed: the
        # glyph, and the two POPUP_KEYS entries - with the glyph alone the text
        # is right and the line still fails as an unknown label.
        values, texts, failed = arch.read_popup(frame("popup_s49"))
        self.assertEqual(failed, [])
        self.assertEqual(texts["Ultra Crit Chance"], "11%")
        self.assertEqual(texts["Ultra Crit Damage"], "3x")
        self.assertEqual(values["ultra_crit_chance"], 11.0)
        self.assertEqual(values["ultra_crit_damage"], 3.0)

    def test_a_popup_without_the_ultra_lines_still_reads_clean(self):
        # The stage-15 popup predates the upgrade that adds them. An optional
        # key must not be reported missing, or adding one breaks every older
        # popup.
        values, _texts, failed = arch.read_popup(frame("popup"))
        self.assertEqual(failed, [])
        for key in arch.POPUP_OPTIONAL:
            self.assertNotIn(key, values)

    def test_a_balance_read_in_any_frame_survives_a_later_bad_frame(self):
        # The header ticks while the list scrolls, so a frame caught mid-redraw
        # reads one box as "?". The walk used to keep only the LAST frame's
        # header, so a transient in the final frame failed the whole read: on
        # 2026-12-26 22:02 common and slot5 failed in 2 of 11 frames and read
        # 215 and 29.50 in the other 9.
        vals, failed = {}, {}
        arch._merge_header(vals, failed, ({"common": 215.0, "slot5": None}, ["fragment slot5 '?'"]))
        self.assertEqual(failed, {"slot5": "fragment slot5 '?'"})
        arch._merge_header(vals, failed, ({"common": None, "slot5": 29.5}, ["fragment common '?'"]))
        self.assertEqual(vals, {"common": 215.0, "slot5": 29.5})
        self.assertEqual(failed, {})            # both read in some frame

    def test_a_balance_no_frame_could_read_stays_failed(self):
        vals, failed = {}, {}
        for _ in range(3):
            arch._merge_header(vals, failed, ({"common": None}, ["fragment common '?'"]))
        self.assertEqual(vals, {})
        self.assertEqual(failed, {"common": "fragment common '?'"})

    def test_popup_template(self):
        self.assertTrue(arch.popup_open(frame("popup")))
        for name in ("popup_closed", "upgrades_open", "upgrades_top", "main_menu", "mine"):
            self.assertFalse(arch.popup_open(frame(name)), name)

    def test_header_balances(self):
        for name, common, rare in (("upgrades_open", 89.90, 76.62), ("upgrades_top", 89.99, 76.72),
                                   ("upgrades_s2", 89.99, 76.75), ("upgrades_bottom", 90.03, 76.79)):
            got, failed = arch.read_header(frame(name))
            self.assertEqual(failed, [], name)
            self.assertEqual((got["common"], got["rare"], got["epic"], got["legendary"]),
                             (common, rare, 38.26, 1.51), name)
            self.assertEqual([got[f"slot{i}"] for i in range(5, 9)], [0.0] * 4)

    def test_stat_split(self):
        split, unspent, failed = arch.read_split(frame("upgrades_top"))
        self.assertEqual(failed, [])
        self.assertEqual(split, {"Str": 3, "Agi": 2, "Per": 18, "Int": 0, "Luck": 21})
        self.assertEqual(unspent, 0)
        # first live read after stage 20 (2026-12-20 13:55): the stat-box "4"
        split, unspent, failed = arch.read_split(frame("upgrades_top_s20"))
        self.assertEqual(failed, [])
        self.assertEqual(split, {"Str": 4, "Agi": 4, "Per": 23, "Int": 0, "Luck": 13})
        self.assertEqual(unspent, 0)
        # 2026-12-26: Perception's "6" scored 0.796 against MIN_SCORE 0.80 and
        # read as "?", so every arch_apply run aborted before it could tap or
        # buy. The glyph is one ink column narrower than the stage-20 "6".
        split, unspent, failed = arch.read_split(frame("upgrades_top_s44"))
        self.assertEqual(failed, [])
        self.assertEqual(split, {"Str": 12, "Agi": 7, "Per": 16, "Int": 0, "Luck": 25})
        self.assertEqual(unspent, 2)
        split, _, failed = arch.read_split(frame("upgrades_open"))
        self.assertIsNone(split)
        self.assertTrue(failed)

    def test_rows_on_every_list_frame(self):
        # upgrades_s1..s3 were not used to cut the glyphs (tools/cut_arch_glyphs.py)
        seen = {}
        for name in ("upgrades_open", "upgrades_s1", "upgrades_s2", "upgrades_s3", "upgrades_bottom"):
            for r in arch.read_rows(frame(name)):
                if "locked_stage" in r:
                    seen.setdefault("locked", set()).add(r["locked_stage"])
                    continue
                self.assertIsNotNone(r["row"], (name, r))
                self.assertFalse(r["tentative"])
                self.assertEqual((r["level"], r["max"]), LEVELS[r["row"]], (name, r))
                seen[r["row"]] = r["kind"]
        self.assertEqual(seen.pop("locked"), {17, 18, 20})
        self.assertEqual(seen, {3: "gem", 4: "gem", 5: "gem", 20: "fragment", 21: "fragment",
                                22: "fragment", 23: "fragment"})

    def test_stage_20_rows(self):
        # live frame 2026-12-20 13:55 (new glyphs Q, b and a stat-box 4 cut from it)
        rows = arch.read_rows(frame("upgrades_s20"))
        self.assertEqual(rows[-1], {"top": 1220, "locked_stage": 22, "text": "Highest Stage 22 To Unlock"})
        got = [(r["row"], r["kind"], r["text"], r["effect"], r["box"], r["tentative"]) for r in rows[:-1]]
        self.assertEqual(got, [
            (23, "fragment", "Max Stamina +4, Stamina Mod Gain +1", "+8/+2 > +12/+3", "2/5", False),
            (28, "fragment", "Archaeology Exp Gain +5%, Maximum Stamina +1%", "+0%/+0% > +5%/+1%", "0/15", False),
            (29, "fragment", "Armor Penetration +2%, Ability Cooldowns -1s", "+0%/0s > +2%/-1s", "0/10", False),
            (30, "fragment", "Crit Damage +2%, Super Crit Damage +2%", "+0%/+0% > +2%/+2%", "0/20", False),
            (31, "fragment", "Quake Attacks +1, Quake Cooldown -2s", "+0/0s > +1/-2s", "0/10", False)])
        self.assertFalse(any("?" in r["text"] + r["effect"] + r["box"] for r in rows[:-1]))
        # "Q" and "D" stay apart: the older frames' "Damage" rows still read exactly
        texts = [r["text"] for r in arch.read_rows(frame("upgrades_open"))]
        self.assertIn("Flat Damage +2, Super Crit Chance +0.35%", texts)

    def test_partial_panels_are_skipped(self):
        # upgrades_s1: the stat panels above and the cut-off Flat Damage row below
        self.assertEqual([r["row"] for r in arch.read_rows(frame("upgrades_s1"))], [3, 4, 5])
        # the popup hides the panels it covers; only the rows below it are whole
        self.assertTrue(all(r["top"] > 745 for r in arch.read_rows(frame("popup"))))

    def test_box_nine(self):
        # "19/25" read as "10/25" on the second frame before the extra "9" templates (2026-12-21)
        for name in ("upgrades_box19_a", "upgrades_box19_b"):
            boxes = [r["box"] for r in arch.read_rows(frame(name)) if "Flat Damage" in str(r.get("text"))]
            self.assertEqual(boxes, ["19/25"], name)

    def test_cards(self):
        cards, failed = arch.read_cards(frame("cards_bottom"))
        self.assertEqual(failed, [])
        self.assertEqual(cards, {"dirt1": 3, "com1": 2, "rare1": 3, "epic1": 2})
        cards, failed = arch.read_cards(frame("cards_mid"))
        self.assertIsNone(cards)
        self.assertEqual(failed, ["cards: Archaeology row cut off"])
        # a gold card with a few stray blue pixels in its frame strip (2026-12-21)
        cards, failed = arch.read_cards(frame("cards_gold_stray"))
        self.assertEqual(failed, [])
        self.assertEqual(cards, {"dirt1": 3, "com1": 2, "rare1": 3, "epic1": 2})
        cards, failed = arch.read_cards(frame("upgrades_open"))
        self.assertEqual((cards, failed), (None, ["cards: Archaeology row not visible"]))

    def test_cards_name_by_art_on_every_ground_truth_frame(self):
        for name in CARD_FRAMES_15:
            cards, failed = arch.read_cards(frame(name))
            self.assertEqual(failed, [], name)
            self.assertEqual(cards, CARD_LEVELS_15, name)
        for name in ("cards_bottom", "cards_gold_stray"):
            cards, failed = arch.read_cards(frame(name))
            self.assertEqual(failed, [], name)
            self.assertEqual(cards, CARD_LEVELS_4, name)
        # the rows that each added a card: Epic III, Legendary III, Mythic III
        for name, levels in (("cards_arch_16_cards", CARD_LEVELS_16),
                             ("cards_arch_17_cards", CARD_LEVELS_17),
                             ("cards_arch_18_cards", CARD_LEVELS_18)):
            self.assertEqual(arch.read_cards(frame(name)), (levels, []), name)

    def test_cards_stop_at_the_next_section_title(self):
        # Two full rows, then the "Fish" title with two cards under it. Those
        # were taken for an Archaeology row behind an empty cell ("card 19:
        # looks empty, but 2 card(s) follow it") once the 18th card had filled
        # the second row (2026-12-29 17:28).
        img = frame("cards_arch_18_cards")
        top = card_top(img)
        end = arch.next_section_top(img, top)
        self.assertTrue(top + arch.CARD_ROW_DY + arch.CARD_H <= end < top + 2 * arch.CARD_ROW_DY + arch.CARD_H, end)
        # the title in view is the end of the section: no further drag is asked for
        self.assertEqual(arch.read_cards(img, need_end=True), (CARD_LEVELS_18, []))
        # without the title the old answers stand: cards under an empty cell are reported
        with mock.patch.object(arch, "next_section_top", return_value=None):
            _cards, failed = arch.read_cards(img)
        self.assertTrue(any("card 19: looks empty, but 2 card(s) follow" in f for f in failed), failed)
        # no title where Archaeology was the last section; its own title is never the answer
        other = frame("cards_bottom")
        self.assertIsNone(arch.next_section_top(other, card_top(other)))

    def test_rare3_inserted_later_guards_names_by_art_not_positions(self):
        # rare3 did not exist on 2026-12-26 when cards_arch_13_cards.png was
        # recorded; it was inserted into the middle of the row later. This
        # frame makes the difference between naming the cards and numbering
        # their positions observable (the 9th cell here is epic1, not rare3).
        cards, failed = arch.read_cards(frame("cards_arch_13_cards"))
        self.assertEqual(failed, [])
        self.assertEqual(list(cards.items()), list(CARD_LEVELS_13.items()))
        self.assertNotIn("rare3", cards)

    def test_cards_empty_cells_are_not_cards(self):
        for name, expected in [(n, CARD_LEVELS_15) for n in CARD_FRAMES_15] + [
                ("cards_arch_13_cards", CARD_LEVELS_13),
                ("cards_bottom", CARD_LEVELS_4), ("cards_gold_stray", CARD_LEVELS_4)]:
            img = frame(name)
            top = card_top(img)
            row, col = divmod(len(expected), arch.CARD_COLS)
            y = top + row * arch.CARD_ROW_DY
            for c in range(col, arch.CARD_COLS):
                x = card_x(c)
                self.assertFalse(arch._card_present(img, x, y), (name, row, c))
                self.assertIsNone(arch.card_level(img, x, y), (name, row, c))

    def full_last_row(self):
        """cards_arch_section_low with a full second row; the third would be out of view."""
        img = frame("cards_arch_section_low").copy()
        top = card_top(img)
        y = top + arch.CARD_ROW_DY
        src_x = card_x(0)
        tile = img[y:y + arch.CARD_H, src_x:src_x + arch.CARD_W].copy()
        for col in (6, 7, 8):
            x = card_x(col)
            img[y:y + arch.CARD_H, x:x + arch.CARD_W] = tile
        return img

    def test_cards_full_last_row_with_the_next_out_of_view_is_not_the_end(self):
        self.assertEqual(arch.read_cards(self.full_last_row(), need_end=True), (None, [arch.CARD_END_UNSEEN]))

    def test_cards_pasted_zodiac_tile_is_not_identified_and_later_names_stay(self):
        img = frame("cards_arch_section").copy()
        top = card_top(img)
        zodiac = img[492:492 + arch.CARD_H, 80:80 + arch.CARD_W].copy()
        self.assertTrue(arch._card_present(img, 80, 492))
        dst_x, dst_y = card_x(4), top
        img[dst_y:dst_y + arch.CARD_H, dst_x:dst_x + arch.CARD_W] = zodiac
        cards, failed = arch.read_cards(img)
        expected = {k: v for k, v in CARD_LEVELS_15.items() if k != "com2"}
        self.assertEqual(cards, expected)
        self.assertEqual(len(failed), 1)
        self.assertIn("card 5: not identified", failed[0])

    def test_cards_after_a_tile_that_looks_empty_are_reported_not_lost(self):
        img = frame("cards_arch_section").copy()
        top = card_top(img)
        img[top:top + arch.CARD_H, card_x(4):card_x(4) + arch.CARD_W] = 20
        cards, failed = arch.read_cards(img)
        self.assertEqual(list(cards), ["dirt1", "dirt2", "dirt3", "com1"])
        self.assertEqual(len(failed), 1)
        self.assertIn("card 5: looks empty, but 10 card(s) follow it", failed[0])

    def test_cards_a_row_end_that_looks_empty_does_not_hide_the_next_row(self):
        # col 8 has nothing after it in its row; col 6 has cards in both rows
        for col, later in ((8, 6), (6, 8)):
            img = frame("cards_arch_section").copy()
            top = card_top(img)
            img[top:top + arch.CARD_H, card_x(col):card_x(col) + arch.CARD_W] = 20
            cards, failed = arch.read_cards(img)
            self.assertEqual(list(cards), list(CARD_LEVELS_15)[:col])
            self.assertEqual(len(failed), 1, failed)
            self.assertIn(f"card {col + 1}: looks empty, but {later} card(s) follow it", failed[0])

    def test_cards_duplicate_art_reports_both_cells(self):
        img = frame("cards_arch_section").copy()
        top = card_top(img)
        y0 = top
        tile = img[y0:y0 + arch.CARD_H, card_x(0):card_x(0) + arch.CARD_W].copy()
        x6, y1 = card_x(6), top + arch.CARD_ROW_DY
        img[y1:y1 + arch.CARD_H, x6:x6 + arch.CARD_W] = tile
        cards, failed = arch.read_cards(img)
        self.assertEqual(cards, {k: v for k, v in CARD_LEVELS_15.items() if k != "dirt1"})
        self.assertEqual(len(failed), 2)
        self.assertIn("card 1: duplicate dirt1", failed[0])
        self.assertIn("card 16: duplicate dirt1", failed[1])

    def test_cards_a_tie_with_another_template_is_not_named(self):
        base = arch._card_templates()
        rgb, mask = base["dirt1"]
        with_extra = dict(base)
        with_extra["dirt1_copy"] = (rgb.copy(), mask.copy())
        with mock.patch.object(arch, "_CARD_TEMPLATES", with_extra):
            cards, failed = arch.read_cards(frame("cards_arch_section"))
        self.assertEqual(cards, {k: v for k, v in CARD_LEVELS_15.items() if k != "dirt1"})
        self.assertEqual(failed, ["card 1: not identified (nearest dirt1 1.00, then dirt1_copy 1.00)"])

    def test_cards_a_card_gilded_since_its_template_was_cut(self):
        """Epic II was known in silver only and gilded on 2026-12-26: the read
        failed with 0.69. The saved templates, and one cut from silver alone."""
        gilded = frame("cards_arch_epic2_gilded")
        levels = {**CARD_LEVELS_15, "epic2": 2}
        self.assertEqual(arch.read_cards(gilded), (levels, []))
        import importlib.util
        path = Path(__file__).resolve().parent.parent / "tools" / "cut_arch_cards.py"
        spec = importlib.util.spec_from_file_location("cut_arch_cards_test", path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        silver = [o for o in tool._occurrences() if (o["name"], o["level"]) != ("epic2", 2)]
        mask = tool._masks(silver)["epic2"]
        win = next(o["win"] for o in silver if o["name"] == "epic2")
        x, y = next((o["x"], o["y"]) for o in tool._occurrences()
                    if (o["name"], o["level"]) == ("epic2", 2))
        self.assertGreater(arch._card_score(win, mask, arch._card_region(gilded, x, y)), 0.95)

    def test_cards_leave_one_template_out_reports_only_that_card(self):
        # Leg I and Leg II resemble each other, so without either template both
        # tiles read as the one that is left and the duplicate rule reports
        # both. Never a wrong name. The resemblance was one-directional while
        # the templates were cut without the 16-card frame (leg2 scored 0.826
        # as leg1, leg1 stayed under CARD_MIN_SCORE as leg2); the 2026-12-28
        # re-cut lowered the worst wrong score to 0.795 but made the pair
        # symmetric, because a card's mask is the intersection over its
        # occurrences and a ninth occurrence can only remove pixels from it.
        lookalike = {"leg2": "leg1", "leg1": "leg2"}
        base = arch._card_templates()
        # Every template is left out in turn, so this must be the whole set:
        # a card added to the templates and not here would never be dropped.
        self.assertEqual(sorted(base), sorted(CARD_LEVELS_18))
        rows = (("cards_arch_section", CARD_LEVELS_15),
                ("cards_arch_13_cards", CARD_LEVELS_13),
                ("cards_arch_16_cards", CARD_LEVELS_16),
                ("cards_arch_17_cards", CARD_LEVELS_17),
                ("cards_arch_18_cards", CARD_LEVELS_18))
        for missing in base:
            reduced = {k: v for k, v in base.items() if k != missing}
            for name, levels in rows:
                with mock.patch.object(arch, "_CARD_TEMPLATES", reduced):
                    cards, failed = arch.read_cards(frame(name))
                where = (missing, name)
                # The property: never a wrong name. Everything returned is
                # labelled exactly that, and the dropped card is never
                # invented from another tile.
                for got, level in cards.items():
                    self.assertEqual(level, levels.get(got), (where, got))
                self.assertNotIn(missing, cards, where)
                # Only the dropped card goes missing, and at most its
                # lookalike partner with it - the partner only when the
                # duplicate rule caught them both, which depends on the level
                # the frame happens to show: leg1 at 3 reads as leg2 once its
                # own template is gone, leg1 at 2 stays under CARD_MIN_SCORE.
                lost = set(levels) - set(cards)
                allowed = {missing, lookalike.get(missing)} - {None}
                self.assertLessEqual(lost, allowed, (where, lost))
                # Every card that went missing is reported, so a short read
                # can never pass as a complete one.
                self.assertEqual(len(failed), len(lost), (where, failed))
                if lost == {missing}:
                    n = list(levels).index(missing) + 1
                    self.assertIn(f"card {n}: not identified", failed[0], where)

    def test_identify(self):
        self.assertEqual(arch.identify("gem", "Max Stamina +2, Stamina Mod Chance +0.05%"), (3, False))
        self.assertEqual(arch.identify("fragment", "Max Stamina +2, Stamina Mod Chance +0.05%"), (14, True))
        self.assertEqual(arch.identify("fragment", "Flat Damage +1"), (9, True))
        self.assertEqual(arch.identify("fragment", "Flat Damage +2"), (15, True))
        self.assertEqual(arch.identify("fragment", "Something New +1"), (None, False))
        self.assertEqual(arch.identify("fragment", "Flat ?amage +2"), (None, False))

    def test_identify_late_rows(self):
        # rows 28-31: exact in-game text (seen 2026-12-20), no longer tentative
        for text, mx, row in (("Archaeology Exp Gain +5%, Maximum Stamina +1%", 15, 28),
                              ("Armor Penetration +2%, Ability Cooldowns -1s", 10, 29),
                              ("Crit Damage +2%, Super Crit Damage +2%", 20, 30),
                              ("Quake Attacks +1, Quake Cooldown -2s", 10, 31)):
            self.assertEqual(arch.identify("fragment", text, mx), (row, False), text)
            self.assertEqual(arch.identify("fragment", text), (row, False), text)
        # the wiki's wording is not what the game shows: no longer matched
        self.assertEqual(arch.identify("fragment", "Armor Penetration +2%, Ability Cooldown -1s", 10), (None, False))
        # rows 33 and 35, still unseen: wiki wording, as the reader would join
        # it (spaces dropped). Row 36 was here until its in-game wording was
        # read on 2026-12-26; it now matches exactly, see
        # test_row_36_is_identified_exactly_and_still_falls_back.
        for text, mx, row in (("Perception Skill Buff", 5, 33),
                              ("Mod Chance +0.01% per Perception, Armor Pen +1 per Perception", 5, 33),
                              ("Intellect Skill Buff", 5, 35)):
            self.assertEqual(arch.identify("fragment", text, mx), (row, True), text)
            self.assertEqual(arch.identify("fragment", text), (row, True), text)
            # the card colour of legendary/rare/mythic rows is unknown: not checked
            self.assertEqual(arch.identify("gem", text, mx), (row, True), text)

    def test_identify_rows_37_to_45(self):
        # Read in game 2026-12-26 at highest stage 47, exact wording, and the
        # engine numbering confirmed against the optimizer's UPGRADE_DEF.
        # Exact text, so not tentative - unlike the wiki-worded rows above.
        for text, mx, row in (("Super Crit Chance +0.35%, Ultra Crit Chance +1%", 20, 37),
                              ("Ability Instacharge Ch. +0.30%, Maximum Stamina +4", 20, 39),
                              ("Fragment Gain 1.25x", 1, 42),
                              ("Stamina Mod Gain +2", 1, 43),
                              ("All Mod Chances +1.50%", 1, 44),
                              ("Exp Gain 2.00x, All Stat Point Caps +5", 1, 45)):
            self.assertEqual(arch.identify("fragment", text, mx), (row, False), text)
            self.assertEqual(arch.identify("fragment", text), (row, False), text)

    def test_the_five_rows_that_blocked_every_read_are_identified(self):
        # The 18:01 read of 2026-12-26 returned five unidentified rows, and
        # that alone made the read incomplete: engine_upgrades refuses to
        # assume ANY hidden row is maxed while an unidentified row is on
        # screen, because the unseen row could be that one. So these five
        # cost about twenty other rows as well. This is the regression test
        # for that read: the same five texts, all named, nothing unidentified.
        texts = (("Super Crit Chance +0.35%, Ultra Crit Chance +1%", 20),
                 ("Fragment Gain 1.25x", 1),
                 ("Stamina Mod Gain +2", 1),
                 ("All Mod Chances +1.50%", 1),
                 ("Exp Gain 2.00x, All Stat Point Caps +5", 1))
        got = [arch.identify("fragment", t, mx)[0] for t, mx in texts]
        self.assertNotIn(None, got, got)
        self.assertEqual(got, [37, 42, 43, 44, 45])

    def test_identify_with_unknown_glyphs(self):
        # the unseen rows' keys: "?" stands for any one character
        self.assertEqual(arch.identify("fragment", "Perception S?ill Buff", 5), (33, True))
        # rows 28-31 match their exact text only
        self.assertEqual(arch.identify("fragment", "?uake Attacks +1, ?uake Cooldown -2s", 10), (None, False))
        # too little read to tell: unidentified, never guessed
        self.assertEqual(arch.identify("fragment", "???? ??????? +1, ????? ???????? -2s", 10), (None, False))
        self.assertEqual(arch.identify("fragment", "?????? +1", 10), (None, False))
        # old loose patterns never match through unknown glyphs
        self.assertEqual(arch.identify("fragment", "Flat ?amage +2"), (None, False))

    def test_identify_level_box(self):
        # the level box's max must agree with the matched row's cap
        self.assertEqual(arch.identify("fragment", "Quake Attacks +1, Quake Cooldown -2s", 20), (None, False))
        self.assertEqual(arch.identify("fragment", "Flat Damage +1", 20), (None, False))
        # two loose matches (row 36 keys and row 10 pattern), narrowed by the box
        text = "Armor Penetration +1, Damage +2%, Armor Penetration +3"
        self.assertEqual(arch.identify("fragment", text), (None, False))
        self.assertEqual(arch.identify("fragment", text, 20), (36, True))
        self.assertEqual(arch.identify("fragment", text, 25), (10, True))

    def test_unidentified_new_row_reported_and_blocks_inference(self):
        rows = [{"row": r, "level": lv, "kind": "gem" if r < 6 else "fragment", "text": "x", "box": f"{lv}/{mx}"}
                for r, (lv, mx) in LEVELS.items()]
        rows.append({"row": None, "level": 0, "max": 10, "kind": "fragment", "text": "???? ??????? +1", "box": "0/10"})
        data = arch.finish({"popup": {"arch_level": 46, "highest_stage": 20}, "rows": rows, "failed": []})
        self.assertFalse(data["complete"])
        self.assertIn("unidentified row fragment '???? ??????? +1' '0/10'", data["failed"])
        self.assertEqual(data["assumed_max"], [])
        self.assertNotIn("28", data["engine_upgrades"])

    def test_engine_late_rows(self):
        rows = [{"row": r, "level": lv} for r, (lv, _mx) in LEVELS.items()]
        engine, assumed, failed = arch.engine_upgrades(rows, 15)
        self.assertEqual(failed, [])
        late = (28, 29, 30, 31, 33, 35, 36)
        self.assertEqual({r: engine[r] for r in late}, dict.fromkeys(late, 0))   # not unlocked at stage 15
        rows += [{"row": 28, "level": 3}, {"row": 29, "level": 0}]
        engine, assumed, failed = arch.engine_upgrades(rows, 18)
        self.assertEqual((engine[28], engine[29], engine[30], engine[33]), (3, 0, 0, 0))
        self.assertNotIn(28, assumed)
        # stage 20 unlocks 30 and 31: not on screen (and nothing unidentified) = maxed, as the older rows
        engine, assumed, failed = arch.engine_upgrades(rows, 20)
        self.assertEqual((engine[30], engine[31]), (20, 10))
        self.assertIn(30, assumed)

    def test_upgrades_s49_reads_the_two_rows_the_strips_used_to_lose(self):
        # Rows 38 and 39 have the longest descriptions in the list, and the
        # text reaches into the two colour strips find_panels needs. That broke
        # the run of panel lines, the panel measured short and was dropped, and
        # every read silently missed both rows - after which engine_upgrades
        # assumed row 39 was maxed at 20/20 while the game showed 3/20.
        rows = arch.read_rows(frame("upgrades_s49"))
        self.assertEqual([r["row"] for r in rows], [37, 38, 39, 42, 43])
        self.assertEqual([r["level"] for r in rows], [11, 3, 3, 0, 0])
        self.assertEqual([r["tentative"] for r in rows], [False] * 5)

    def test_an_aborted_read_does_not_replace_a_good_latest(self):
        # Live 2026-12-26 23:41:03: a KeyError ended the read and save() then
        # overwrote a latest.json holding a complete row list with nulls, so
        # arch_apply, tools/arch_plan.py and the optimizer's --from-game all
        # got nothing until the next good read.
        with tempfile.TemporaryDirectory() as tmp:
            good = {"rows": [{"row": 36, "level": 19}], "popup": {"arch_level": 63}, "failed": []}
            arch.save(good, now=1, out_dir=tmp)
            dead = {"rows": [], "popup": {}, "cards": None, "fragments": {},
                    "failed": ["aborted: KeyError: 'kind'"]}
            kept = arch.save(dead, now=2, out_dir=tmp)
            with open(Path(tmp) / "latest.json") as fh:
                self.assertEqual(json.load(fh)["rows"], good["rows"])   # not overwritten
            with open(kept) as fh:
                self.assertIn("aborted", json.load(fh)["failed"][0])     # still saved for diagnosis

    def test_a_first_read_becomes_latest_even_if_it_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            dead = {"rows": [], "popup": {}, "failed": ["aborted"]}
            arch.save(dead, now=1, out_dir=tmp)
            self.assertTrue((Path(tmp) / "latest.json").is_file())

    def test_a_gap_placeholder_survives_the_merge(self):
        # The guard turned a silent miss into a hard abort: _merge keys rows by
        # r["kind"], which a placeholder does not have, so the whole read died
        # with KeyError: 'kind' (live, 2026-12-26 23:41:03). Two placeholders
        # must also both survive, so they cannot share a key.
        img = frame("upgrades_s49")
        gap = arch.PANEL_GAP
        try:
            arch.PANEL_GAP = 0
            found = arch.read_rows(img)
        finally:
            arch.PANEL_GAP = gap
        rows, data = {}, {"failed": [], "locked_stages": []}
        arch._merge(rows, found, data)                      # must not raise
        missed = [k for k in rows if k[0] == "missed"]
        self.assertEqual(len(missed), 2)
        self.assertEqual(sorted(k[1] for k in missed), [602, 792])

    def test_a_gap_in_the_list_blocks_every_assumption(self):
        # The guard, not the fix: if the strips lose a panel again, the gap
        # between the panels either side of it is reported as an unidentified
        # row, so nothing is inferred from absence.
        img = frame("upgrades_s49")
        gap = arch.PANEL_GAP
        try:
            arch.PANEL_GAP = 0                      # reproduce the old behaviour
            rows = arch.read_rows(img)
        finally:
            arch.PANEL_GAP = gap
        missed = [r for r in rows if r.get("missed")]
        self.assertEqual(len(missed), 2)
        self.assertTrue(all("not read" in r["failed"] for r in missed))
        _engine, assumed, _failed = arch.engine_upgrades(rows, 49)
        self.assertEqual(assumed, [])

    def test_row_36_is_identified_exactly_and_still_falls_back(self):
        # Row 36 matched only by `keys`, so every read reported it tentative.
        # Its wording was read in game on 2026-12-26.
        self.assertEqual(arch.identify("fragment", "Damage +2%, Armor Penetration +3", 20), (36, False))
        # a misread glyph still matches loosely, and is still tentative
        self.assertEqual(arch.identify("fragment", "Damage +2%, Armor Penetrati?n +3", 20), (36, True))

    def test_row_20_hides_when_maxed_like_its_neighbours(self):
        # Row 20 was the last row reported as "not read" on an otherwise clean
        # read: it is maxed at 25/25 and therefore not drawn, but it had no
        # hidden_max, so absence was a failure rather than an inference. Its
        # stage 9 comes from the wiki's Ascension 0 table.
        rows = [{"row": r, "level": lv} for r, (lv, _mx) in LEVELS.items() if r != 20]
        engine, assumed, failed = arch.engine_upgrades(rows, 49)
        self.assertEqual([f for f in failed if "row 20" in f], [])
        self.assertEqual(engine[20], 25)
        self.assertIn(20, assumed)
        # and before stage 9 it is locked, not maxed
        engine, assumed, _failed = arch.engine_upgrades(rows, 8)
        self.assertEqual(engine[20], 0)
        self.assertNotIn(20, assumed)

    def test_gem_rows_hidden_at_their_cap_count_as_maxed(self):
        # 2026-12-30: rows 3 (47/50 before) and 5 (15/25 before) were gone from
        # the list and the read said "upgrade row 3 not read" from then on
        rows = [{"row": 4, "level": 6}] + [{"row": r, "level": lv} for r, (lv, _mx) in LEVELS.items() if r > 5]
        engine, assumed, failed = arch.engine_upgrades(rows, 66, arch_level=69)
        self.assertEqual((engine[3], engine[4], engine[5]), (50, 6, 25))
        self.assertTrue({3, 5} <= set(assumed) and 4 not in assumed)
        self.assertFalse([f for f in failed if "row 3 " in f or "row 5 " in f], failed)
        # the cap follows the Archaeology level until the engine's own cap (level box 1/48 at level 44)
        self.assertEqual(arch.engine_upgrades(rows, 66, arch_level=44)[0][3], 48)
        # without the level there is no cap to assume
        _engine, assumed, failed = arch.engine_upgrades(rows, 66)
        self.assertNotIn(3, assumed)
        self.assertIn("upgrade row 3 not read", failed)

    def test_engine_rows(self):
        rows = [{"row": r, "level": lv} for r, (lv, _mx) in LEVELS.items()]
        engine, assumed, failed = arch.engine_upgrades(rows, 15)
        self.assertEqual(failed, [])
        self.assertEqual(sorted(assumed), [8, 9, 10, 11, 13, 14, 15, 16, 18, 25, 26])
        self.assertEqual((engine[9], engine[18], engine[26], engine[3], engine[20]), (25, 15, 5, 1, 16))
        engine, assumed, failed = arch.engine_upgrades(rows, 14)
        self.assertEqual(engine[26], 0)            # not unlocked before stage 15
        self.assertNotIn(26, assumed)
        _engine, _assumed, failed = arch.engine_upgrades(rows[1:], 15)
        self.assertEqual(failed, ["upgrade row 3 not read"])
        # an unidentified row on screen (row 9 with a misread glyph, box 10/25)
        # blocks the hidden-row inference: row 9 must not be exported as 25
        engine, assumed, failed = arch.engine_upgrades(rows + [{"row": None, "level": 10, "max": 25}], 15)
        self.assertEqual(assumed, [])
        self.assertNotIn(9, engine)
        self.assertIn("upgrade row 9 not seen; not assumed maxed while 1 row(s) on screen are unidentified", failed)
        self.assertEqual(engine[3], 1)

    def test_rows_hidden_once_maxed(self):
        rows = [{"row": r, "level": lv} for r, (lv, _mx) in LEVELS.items()]
        without = [r for r in rows if r["row"] != 23]        # row 23 maxed, so not in the list
        engine, assumed, failed = arch.engine_upgrades(without, 23)
        self.assertEqual(failed, [])
        self.assertEqual(engine[23], 5)
        self.assertIn(23, assumed)
        engine, assumed, failed = arch.engine_upgrades(without, 11)   # not unlocked before stage 12
        self.assertEqual((engine[23], failed), (0, []))
        self.assertNotIn(23, assumed)

    def test_parse_value(self):
        self.assertEqual([arch.parse_value(t) for t in ("44", "50.25%", "2.01x", "+10", "1/sec", "4?", "")],
                         [44.0, 50.25, 2.01, 10.0, 1.0, None, None])


class FakeGame:
    """Screens follow the taps and drags the way the game did on 2026-12-20."""

    LIST = ["upgrades_top", "upgrades_s1", "upgrades_s2", "upgrades_s3", "upgrades_bottom"]

    def __init__(self, popup_opens=True, popup_closes=True, list_scrolls=True, popup_left_open=False):
        self.page = "mine"
        self.popup_left_open = popup_left_open
        self.popup_opens, self.popup_closes, self.list_scrolls = popup_opens, popup_closes, list_scrolls
        self.taps, self.swipes = [], []

    def screen(self):
        return frame(self.page)

    def tap(self, x, y):
        self.taps.append((self.page, int(x), int(y)))
        near = lambda px, py, r=30: abs(x - px) <= r and abs(y - py) <= r  # noqa: E731
        if self.page == "mine" and near(450, 1508):
            self.page = "main_menu"
        elif self.page == "main_menu" and near(167, 700):
            self.page = "popup" if self.popup_left_open else "upgrades_open"
        elif self.page in ("upgrades_open", "upgrades_top") + tuple(self.LIST) and near(450, 1508):
            self.page = "main_menu_over_arch"
        elif self.page == "main_menu_over_arch" and near(167, 550):
            self.page = "cards_mid"
        elif self.page == "upgrades_open" and near(147, 157):
            if self.popup_opens:
                self.page = "popup"
        elif self.page == "popup" and near(147, 157):
            if self.popup_closes:
                self.page = "popup_closed"
        elif self.page != "mine" and near(550, 1512):
            self.page = "mine"
        else:
            raise AssertionError(f"unexpected tap {(x, y)} on {self.page}")

    def swipe(self, direction, area, distance, ms):
        self.swipes.append((self.page, direction))
        assert 840 <= (area[0] + area[2]) // 2 <= 880, area      # drags only in the right margin
        if not self.list_scrolls:
            return
        if self.page in ("upgrades_open", "popup_closed") and direction == "down":
            self.page = "upgrades_top"
        elif self.page in self.LIST and direction == "up":
            self.page = self.LIST[min(self.LIST.index(self.page) + 1, len(self.LIST) - 1)]
        elif self.page in self.LIST and direction == "down":
            self.page = self.LIST[max(self.LIST.index(self.page) - 1, 0)]
        elif self.page == "cards_mid" and direction == "up":
            self.page = "cards_bottom"
        elif self.page == "cards_bottom":
            pass
        else:
            raise AssertionError(f"unexpected drag {direction} on {self.page}")


class FlowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_game(self, game):
        logs = []
        result = arch.read_all(game.screen, game.tap, game.swipe, lambda _s: None, logs.append,
                               now=0, out_dir=self.out)
        return result, logs

    def test_full_read(self):
        game = FakeGame()
        result, logs = self.run_game(game)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["ended_on"], "mine")
        data = json.loads((self.out / "latest.json").read_text())
        self.assertEqual(data["failed"], [])
        self.assertTrue(data["complete"])
        self.assertEqual(data["popup"], {k: float(v) for k, v in POPUP.items()})
        self.assertEqual((data["arch_level"], data["highest_stage"]), (44, 15))
        self.assertEqual(data["split"], {"Str": 3, "Agi": 2, "Per": 18, "Int": 0, "Luck": 21})
        self.assertEqual(data["cards"], {"dirt1": 3, "com1": 2, "rare1": 3, "epic1": 2})
        self.assertTrue(data["cards_named_by_art"])
        self.assertEqual(data["fragments"]["common"], 90.03)
        self.assertEqual(data["locked_stages"], [17])
        engine = {int(k): v for k, v in data["engine_upgrades"].items()}
        for row, (level, _mx) in LEVELS.items():
            self.assertEqual(engine[row], level)
        self.assertEqual(engine[9], 25)
        self.assertIn(9, data["assumed_max"])
        self.assertTrue(Path(result["path"]).is_file())
        # the stats popup was opened and closed on its button, nothing else tapped on the page
        arch_taps = [(p, x, y) for p, x, y in game.taps if p.startswith(("upgrades", "popup"))]
        # ...and the page is LEFT AT THE TOP, so the menu tap happens there and not
        # wherever the row scan stopped (owner 2026-12-27).
        self.assertEqual([p for p, _x, _y in arch_taps], ["upgrades_open", "popup", "upgrades_top"])
        self.assertEqual(game.page, "mine")
        # it stopped at the first locked row instead of scrolling to the end, then rewound the
        # three drags it had taken; the Cards list took one drag to the section and two that
        # moved nothing (the row below stays out of view)
        self.assertEqual([p if p.startswith("cards") else d for p, d in game.swipes],
                         ["down", "up", "up", "up", "down", "down", "down",
                          "cards_mid", "cards_bottom", "cards_bottom"])

    def test_the_upgrades_list_is_left_at_the_top(self):
        """Owner 2026-12-27: "it always ends up too low". The list keeps its
        scroll position between visits, so where the row scan stops is where
        the next visitor finds it - `arch_apply` looking for a row to buy, or
        the owner. Reading to the bottom and leaving it there is what
        `_open_upgrades` then has to recover from."""
        game = FakeGame()
        result, _logs = self.run_game(game)
        self.assertTrue(result["ok"], result)
        drags = [d for p, d in game.swipes if not p.startswith("cards")]
        # as many drags back up as the scan took down, and the last one is "down"
        self.assertEqual(drags.count("up"), drags.count("down") - 1)   # -1: the opening rewind
        self.assertEqual(drags[-1], "down")
        self.assertEqual(json.loads((self.out / "latest.json").read_text())["failed"], [])

    def test_a_rewind_that_cannot_reach_the_top_does_not_lose_the_read(self):
        """The rows are already read by the time it runs. Parking the list
        badly is worth a `failed` note, never a thrown-away read."""
        game = FakeGame()
        real_swipe = game.swipe
        seen = {"rows": False}

        def swipe(direction, area, distance, ms):
            # let the read scroll down and up to the top once, then wedge it
            if direction == "down" and seen["rows"]:
                game.swipes.append((game.page, direction))
                return                      # drags stop moving the list
            if direction == "up":
                seen["rows"] = True
            return real_swipe(direction, area, distance, ms)

        game.swipe = swipe
        result, logs = self.run_game(game)
        self.assertTrue(result["ok"], result)        # the read still succeeded
        data = json.loads((self.out / "latest.json").read_text())
        self.assertTrue(data["rows"], "the rows were read")
        self.assertTrue(any("not left at the top" in f for f in data["failed"]), data["failed"])
        self.assertTrue(any("could not rewind" in m for m in logs), logs)

    def read_cards_flow(self, pages):
        """_read_cards on a list whose n-th drag shows pages[n] (the last one stays)."""
        at, data, drags = [0], {"failed": [], "card_failed": [], "_frames": []}, []

        def swipe(direction, *_a):
            drags.append(direction)
            at[0] = min(at[0] + 1, len(pages) - 1)

        with mock.patch.object(arch, "_open_from_menu", lambda *_a, **_k: pages[0]):
            arch._read_cards(lambda: pages[at[0]], None, swipe, lambda _s: None, data, lambda _m: None, None)
        return data, drags

    def test_popup_left_open_is_read_and_closed_first(self):
        # 2026-12-30 14:58: the stats popup was open when the page opened, the
        # tab body empty under it, and the read aborted with nothing read.
        game = FakeGame(popup_left_open=True)
        result, logs = self.run_game(game)
        self.assertTrue(result["ok"], result)
        data = result["data"]
        self.assertEqual((data["failed"], data["complete"]), ([], True))
        self.assertEqual(data["popup"], {k: float(v) for k, v in POPUP.items()})
        self.assertEqual(data["split"], {"Str": 3, "Agi": 2, "Per": 18, "Int": 0, "Luck": 21})
        # one tap on the popup's icon, to close it; it is not opened a second time
        self.assertEqual([(p, x, y) for p, x, y in game.taps if p == "popup"], [("popup",) + arch.STATS_BUTTON_XY])
        self.assertNotIn("upgrades_open", [p for p, _x, _y in game.taps])
        self.assertTrue(any("already open" in m for m in logs), logs)

    def test_popup_left_open_that_does_not_close_costs_the_stats_only(self):
        game = FakeGame(popup_left_open=True, popup_closes=False)
        with mock.patch.object(arch, "_read_cards") as cards:
            result, _logs = self.run_game(game)
        self.assertIn("did not close", result["error"])
        self.assertEqual(result["ended_on"], "mine")
        cards.assert_called_once()                  # the Cards page is still visited, from the mine

    def test_card_that_does_not_read_keeps_the_stats_and_the_last_good_levels(self):
        # owner 2026-12-30: "the read of basic stats should still update even
        # when reading cards errors. Use last good for cards."
        first, _logs = self.run_game(FakeGame())
        good = first["data"]["cards"]
        self.assertEqual((first["data"]["card_failed"], first["data"]["cards_read_at"]),
                         ([], first["data"]["read_at"]))
        partial = ({"dirt1": 3, "com1": 3}, ["card 3: not identified (nearest rare1 0.50)"])
        with mock.patch.object(arch, "read_cards", return_value=partial):
            result = arch.read_all(*self.io(FakeGame()), now=3600, out_dir=self.out)
        data = json.loads((self.out / "latest.json").read_text())
        self.assertEqual((data["failed"], data["complete"]), ([], True))
        self.assertEqual(data["card_failed"], partial[1])
        # what this read named wins (com1 went 2 -> 3), the rest is the last good read's
        self.assertEqual(data["cards"], {**good, "com1": 3})
        self.assertEqual(data["cards_read_at"], first["data"]["read_at"])
        self.assertNotEqual(data["read_at"], first["data"]["read_at"])
        self.assertEqual(data["popup"], result["data"]["popup"])
        # a second bad read still points at the read the levels came from
        with mock.patch.object(arch, "_read_cards", side_effect=arch.ReadError("Cards tile not found")):
            arch.read_all(*self.io(FakeGame()), now=7200, out_dir=self.out)
        data = json.loads((self.out / "latest.json").read_text())
        self.assertEqual((data["failed"], data["card_failed"]), ([], ["aborted: Cards tile not found"]))
        self.assertEqual((data["cards"], data["cards_read_at"]), ({**good, "com1": 3}, first["data"]["read_at"]))
        self.assertTrue(data["popup"] and data["split"])

    def test_stats_abort_never_replaces_the_last_good_read(self):
        # review, PR #294: carried-over cards must not make an empty read usable
        first, _logs = self.run_game(FakeGame())
        before = (self.out / "latest.json").read_text()
        real_open = arch._open_from_menu

        def no_archaeology(screen, tap, sleep, tile_tpl, page_pred, what, cancelled):
            if what == "Archaeology":
                raise arch.ReadError("Archaeology tile not found on the main menu")
            return real_open(screen, tap, sleep, tile_tpl, page_pred, what, cancelled)

        for cards_fail in (True, False):
            with mock.patch.object(arch, "_open_from_menu", side_effect=no_archaeology), \
                    mock.patch.object(arch, "read_cards",
                                      return_value=({"dirt1": 3}, ["card 2: not identified"] if cards_fail else [])):
                result = arch.read_all(*self.io(FakeGame()), now=3600, out_dir=self.out)
            self.assertFalse(result["ok"], cards_fail)
            self.assertIn("Archaeology tile not found", result["error"])
            self.assertEqual((self.out / "latest.json").read_text(), before, cards_fail)
            self.assertEqual(result["data"]["card_failed"], [])
            self.assertNotEqual(result["data"]["cards"], first["data"]["cards"])     # nothing carried over
            self.assertFalse(result["data"]["complete"])
        self.assertEqual(json.loads(before)["cards"], first["data"]["cards"])

    def test_cancelled_before_the_cards_keeps_the_last_good_levels(self):
        first, _logs = self.run_game(FakeGame())
        game, state = FakeGame(), {"n": 0}
        real_list = arch._read_list

        def read_list_then_cancel(*a, **k):
            real_list(*a, **k)
            state["n"] = 1

        with mock.patch.object(arch, "_read_list", side_effect=read_list_then_cancel):
            result = arch.read_all(*self.io(game), cancelled=lambda: bool(state["n"]), now=3600, out_dir=self.out)
        data = result["data"]
        self.assertEqual((data["card_failed"], data["cards"]), (["aborted: cancelled"], first["data"]["cards"]))
        self.assertEqual(data["cards_read_at"], first["data"]["read_at"])

    def test_card_that_does_not_read_with_no_earlier_read_is_a_failure(self):
        partial = ({"dirt1": 3}, ["card 2: not identified"])
        with mock.patch.object(arch, "read_cards", return_value=partial):
            result = arch.read_all(*self.io(FakeGame()), now=0, out_dir=self.out)
        data = result["data"]
        self.assertEqual((data["failed"], data["card_failed"], data["complete"]), (partial[1], [], False))
        self.assertEqual((data["cards"], data["cards_read_at"]), ({"dirt1": 3}, None))

    def test_an_incomplete_card_read_never_stands_in_for_a_later_one(self):
        # review, PR #294: the second partial read passed the first one's cards off as whole
        for n in (0, 1):
            partial = ({"dirt1": 3}, [f"card {n + 2}: not identified"])
            with mock.patch.object(arch, "read_cards", return_value=partial):
                data = arch.read_all(*self.io(FakeGame()), now=3600 * n, out_dir=self.out)["data"]
            self.assertEqual((data["failed"], data["card_failed"], data["cards_read_at"], data["complete"]),
                             (partial[1], [], None, False))
        # a read from before `cards_read_at` tells it in `failed`
        old = {"cards": {"dirt1": 3}, "cards_named_by_art": True}
        self.assertTrue(arch._cards_are_whole({**old, "failed": ["upgrade row 3 not read"]}))
        self.assertFalse(arch._cards_are_whole({**old, "failed": ["card 18: not identified"]}))
        self.assertFalse(arch._cards_are_whole(None))

    def test_close_popup_taps_its_icon_and_reports_one_that_stays(self):
        game = FakeGame(popup_left_open=True)
        game.page = "popup"
        arch.close_popup(game.screen, game.tap, lambda _s: None, lambda _m: None)
        self.assertEqual((game.taps, game.page), ([("popup",) + arch.STATS_BUTTON_XY], "popup_closed"))
        stuck = FakeGame(popup_closes=False)
        stuck.page = "popup"
        with mock.patch.object(arch.time, "monotonic", side_effect=[0, 5, 10]), self.assertRaises(arch.ReadError):
            arch.close_popup(stuck.screen, stuck.tap, lambda _s: None, lambda _m: None)

    @staticmethod
    def io(game):
        return game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None

    def test_cards_scrolls_on_until_the_end_of_the_section_is_in_view(self):
        # the last visible row starts with a tile that looks empty, and the row below is out of view
        low = frame("cards_arch_section_low").copy()
        y = card_top(low) + arch.CARD_ROW_DY
        low[y:y + arch.CARD_H, card_x(0):card_x(0) + arch.CARD_W] = 20
        low[y:y + arch.CARD_H, card_x(1):] = 20
        self.assertEqual(len(arch.read_cards(low)[0]), 9)                   # looks complete, is short
        data, drags = self.read_cards_flow([low, frame("cards_arch_section")])
        self.assertEqual((data["cards"], data["card_failed"], drags), (CARD_LEVELS_15, [], ["up"]))

    def test_cards_one_dropped_drag_is_not_the_end_of_the_list(self):
        low, whole = frame("cards_arch_section_low"), frame("cards_arch_section")
        data, drags = self.read_cards_flow([low, low, whole])
        self.assertEqual((data["cards"], data["card_failed"], len(drags)), (CARD_LEVELS_15, [], 2))

    def test_cards_list_end_before_the_next_row_is_accepted(self):
        data, drags = self.read_cards_flow([frame("cards_bottom")])
        self.assertEqual((data["cards"], data["card_failed"]), (CARD_LEVELS_4, []))
        self.assertEqual(len(drags), arch.CARD_END_STILL_DRAGS)

    def test_cards_full_last_row_at_the_list_end_is_read(self):
        # nine cards, none below, and the row below never comes into view
        img = frame("cards_arch_section_low").copy()
        img[card_top(img) + arch.CARD_ROW_DY - 5:arch.VIEW_BOTTOM] = 20
        img = np.vstack([img[:300], np.full((130, 900, 3), 20, np.uint8), img[300:1470]])
        self.assertIsNone(arch.read_cards(img, need_end=True)[0])
        data, drags = self.read_cards_flow([img])
        self.assertEqual((data["cards"], data["card_failed"]), (dict(list(CARD_LEVELS_15.items())[:9]), []))
        self.assertEqual(len(drags), arch.CARD_END_STILL_DRAGS)

    def test_cards_list_end_confirmed_by_the_last_allowed_drag(self):
        above, bottom = frame("cards_mid"), frame("cards_bottom")
        self.assertIsNone(arch.read_cards(above)[0])
        pages = [above] * (arch.MAX_CARD_SCROLLS - 2) + [bottom]
        data, drags = self.read_cards_flow(pages)
        self.assertEqual((data["cards"], data["card_failed"]), (CARD_LEVELS_4, []))
        self.assertEqual(len(drags), arch.MAX_CARD_SCROLLS)

    def test_cards_section_lost_after_a_short_read_is_reported(self):
        lost = frame("cards_mid")
        data, _drags = self.read_cards_flow([frame("cards_bottom"), lost])
        self.assertEqual((data["cards"], data["card_failed"]), (CARD_LEVELS_4, [arch.CARD_END_UNSEEN]))

    def test_popup_that_does_not_open_is_marked(self):
        game = FakeGame(popup_opens=False)
        result, _ = self.run_game(game)
        self.assertTrue(result["ok"])
        data = result["data"]
        self.assertFalse(data["complete"])
        self.assertIn("stats popup did not open", data["failed"])
        self.assertIsNone(data["arch_level"])
        self.assertEqual(data["split"]["Per"], 18)      # the rest still read
        self.assertEqual(game.page, "mine")

    def test_popup_that_does_not_close_aborts_and_closes(self):
        game = FakeGame(popup_closes=False)
        result, logs = self.run_game(game)
        self.assertIn("did not close", result["error"])
        self.assertTrue(result["ok"])                    # the popup values are saved, marked partial
        self.assertFalse(result["data"]["complete"])
        self.assertEqual(result["data"]["popup"]["damage"], 118.0)
        self.assertEqual(result["data"]["rows"], [])
        self.assertEqual(game.page, "mine")
        self.assertEqual(game.swipes, [])

    def test_list_that_does_not_scroll_gives_up(self):
        game = FakeGame(list_scrolls=False)
        result, _ = self.run_game(game)
        self.assertIn("top of the Upgrades list not reached", result["error"])
        self.assertEqual(len(game.swipes), arch.MAX_TOP_SCROLLS)
        self.assertEqual(game.page, "mine")

    def test_not_on_the_mine_and_cannot_close(self):
        game = FakeGame()
        game.page = "popup"
        with mock.patch.object(arch.ui_nav, "back_to_mine", return_value="unknown"):
            result, _ = self.run_game(game)
        self.assertFalse(result["ok"])
        self.assertEqual(game.taps, [])
        self.assertFalse((self.out / "latest.json").exists())


class FrameDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_needs_frames(self):
        clean = {"failed": [], "popup_text": {"Damage": "118"},
                 "rows": [{"text": "Flat Damage +2,", "effect": "+1 > +2", "box": "1/25"}]}
        self.assertFalse(arch.needs_frames(clean))
        self.assertTrue(arch.needs_frames(dict(clean, failed=["x"])))
        # an identified row with an unknown glyph still saves the frames
        self.assertTrue(arch.needs_frames(dict(clean, rows=[{"text": "?uake", "effect": "", "box": "0/10"}])))
        self.assertTrue(arch.needs_frames(dict(clean, popup_text={"Damage": "1?8"})))

    def test_save_frames_keeps_the_last_three(self):
        img = frame("upgrades_bottom")
        data = {"read_at": "t", "failed": ["unidentified row"], "rows": []}
        folders = [arch.save_frames([("list_00", img), ("list_00", img)], data, now=1_800_000_000 + i,
                                    out_dir=self.out) for i in range(5)]
        kept = sorted(p.name for p in (self.out / "frames").iterdir())
        self.assertEqual(kept, [f.name for f in folders[-arch.FRAMES_KEEP:]])
        last = folders[-1]
        self.assertEqual(sorted(p.name for p in last.iterdir()), ["list_00.png", "list_00_2.png", "read.json"])
        info = json.loads((last / "read.json").read_text())
        self.assertEqual(info["failed"], ["unidentified row"])
        self.assertEqual([p["top"] for p in info["panels"]["list_00"] if not p["locked"]], [358, 548])

    def test_card_frames_are_saved_when_only_a_card_failed(self):
        game = FakeGame()
        arch.read_all(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None, now=0, out_dir=self.out)
        game = FakeGame()
        with mock.patch.object(arch, "read_cards", return_value=({"dirt1": 3}, ["card 2: not identified"])):
            result = arch.read_all(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                                   now=60, out_dir=self.out)
        self.assertEqual(result["data"]["failed"], [])
        self.assertIn("cards_00.png", sorted(p.name for p in Path(result["data"]["frames_dir"]).glob("*.png")))

    def test_failed_read_saves_its_frames(self):
        game = FakeGame(popup_opens=False)
        result = arch.read_all(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                               now=0, out_dir=self.out)
        folder = Path(result["data"]["frames_dir"])
        names = sorted(p.name for p in folder.glob("*.png"))
        self.assertIn("list_top.png", names)
        self.assertIn("cards_00.png", names)
        self.assertNotIn("popup.png", names)            # never opened
        saved = json.loads((self.out / "latest.json").read_text())
        self.assertEqual(saved["frames_dir"], str(folder))
        self.assertNotIn("_frames", saved)

    def test_unknown_glyph_in_a_dropped_reading_saves_frames(self):
        # an unreadable locked row is dropped by _merge, but its "?" still counts (review, PR #124)
        real = arch.read_rows

        def rows_with_bad_lock(img):
            return real(img) + [{"top": 1300, "locked_stage": None, "text": "HighestSta?e17ToUnlock"}]
        game = FakeGame()
        with mock.patch.object(arch, "read_rows", side_effect=rows_with_bad_lock):
            result = arch.read_all(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                                   now=0, out_dir=self.out)
        self.assertEqual(result["data"]["failed"], [])
        self.assertIsNotNone(result["data"]["frames_dir"])
        self.assertNotIn("_unknown_glyph", json.loads((self.out / "latest.json").read_text()))

    def test_failed_png_write_keeps_older_sets(self):
        img = frame("upgrades_bottom")
        data = {"failed": ["x"], "rows": []}
        for i in range(3):
            arch.save_frames([("list_00", img)], data, now=1_800_000_000 + i, out_dir=self.out)
        with mock.patch.object(arch.cv2, "imwrite", return_value=False), self.assertRaises(OSError):
            arch.save_frames([("list_00", img)], data, now=1_800_000_100, out_dir=self.out)
        self.assertEqual(len(list((self.out / "frames").iterdir())), 3)   # the partial set is gone too

    def test_clean_read_saves_no_frames(self):
        game = FakeGame()
        result = arch.read_all(game.screen, game.tap, game.swipe, lambda _s: None, lambda _m: None,
                               now=0, out_dir=self.out)
        self.assertIsNone(result["data"]["frames_dir"])
        self.assertFalse((self.out / "frames").exists())


class OptimizerProfileTests(unittest.TestCase):
    def test_late_rows_reach_upgrades(self):
        from tools import arch_optimizer as opt
        data = {"read_at": "2026-12-21T10:00:00", "arch_level": 47, "highest_stage": 22,
                "engine_upgrades": {"3": 1, "20": 16, "28": 4, "29": 2, "30": 1, "31": 3, "33": 0, "35": 0, "36": 0},
                "split": {"Str": 3, "Agi": 2, "Per": 18, "Int": 0, "Luck": 24}, "cards": {"dirt1": 3}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "latest.json"
            path.write_text(json.dumps(data))
            prof, _popup, notes = opt.profile_from_game(str(path))
        self.assertEqual({r: prof["UPGRADES"][r] for r in (28, 29, 30, 31, 33, 35, 36)},
                         {28: 4, 29: 2, 30: 1, 31: 3, 33: 0, 35: 0, 36: 0})
        # Pinned so the table stays in step with the reader's own rows. The
        # cross-check at the end of this test covers the rows in both, which
        # since 2026-12-26 includes 37, 39 and the four cap-1 rows 42-45;
        # 38, 40 and 41 are optimizer-only (41 is bought and now hidden).
        self.assertEqual(sorted(opt.LATE_ROWS),
                         [28, 29, 30, 31, 33, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45])
        self.assertTrue(any(n.startswith("stage 17+ rows read: 28 ") and "31 Quake" in n for n in notes), notes)
        saved = dict(opt.UPGRADES)
        try:
            opt.apply_profile(prof)
            self.assertEqual(opt.UPGRADES[31], 3)
            self.assertEqual(opt.UPGRADES[9], 25)       # hand-set rows the read lacks stay
        finally:
            opt.UPGRADES.clear()
            opt.UPGRADES.update(saved)
        # engine caps and stages agree with the reader's rows
        for spec in arch.ROWS:
            if spec["row"] in opt.LATE_ROWS:
                self.assertEqual((spec["stage"], spec["cap"]), opt.LATE_ROWS[spec["row"]][:2], spec)


class WorkflowTests(unittest.TestCase):
    def test_workflow_is_on_demand_and_valid(self):
        import config.config_workflows as cfg_wf
        from config.validation import validate_workflows
        wf = cfg_wf._DEFAULT_WORKFLOWS["arch_read"]
        self.assertFalse(wf["enabled_default"])
        self.assertEqual(wf["triggers"], [])
        self.assertNotIn("manual_only", wf)
        validate_workflows({"arch_read": wf})

    def test_empty_triggers_are_never_eligible(self):
        import config.app_state as state
        from features import workflows
        self.assertIn("arch_read", workflows._STEP_EXECUTORS)
        fake = {"arch_read": {"name": "a", "triggers": [], "steps": []},
                "other": {"name": "b", "triggers": [{"every_s": 60}], "steps": []}}
        with mock.patch.object(workflows.cfg_wf, "WORKFLOWS", fake), \
                mock.patch.dict(state.workflows, {"arch_read": {"enabled": True}, "other": {"enabled": True}}), \
                mock.patch.object(workflows, "_wf_auto_enabled", return_value=True):
            slugs = [slug for slug, _wf, _rt in workflows._eligible_workflows()]
        self.assertEqual(slugs, ["other"])

    def test_step_logs_and_fails_without_a_read(self):
        from features import workflows
        with mock.patch.object(workflows, "_game_io", return_value=(lambda: None, lambda x, y: None, lambda s: None)):
            self.assertFalse(workflows._step_arch_read({}, {"name": "w"}))
            self.assertTrue(workflows._step_arch_read({"optional": True}, {"name": "w"}))


if __name__ == "__main__":
    unittest.main()
