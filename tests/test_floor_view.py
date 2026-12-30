"""The applied floor claim and its views (docs/SIMPLIFY_PLAN.md phase S5c).

One record replaces the four flags the floor actuator used to keep in step
(`state.star_floor_active`, `floors._buff_parked`, `floors._parked_final`,
`floors._parked_floor`). These tests pin what each old flag meant.
"""
import unittest

import config.app_state as state
from features import floor_view, floors


def views():
    return (floor_view.star_active(), floor_view.buff_park(), floor_view.parked_final(),
            floor_view.buff_parked(), floor_view.parked_floor())


class FloorViewTest(unittest.TestCase):
    def setUp(self):
        saved = (getattr(state, "floor_applied", None), getattr(state, "floor_star_floor", None))
        self.addCleanup(lambda: (setattr(state, "floor_applied", saved[0]),
                                 setattr(state, "floor_star_floor", saved[1])))
        floor_view.reset()

    def test_a_cold_start_has_nothing_parked(self):
        # The record lives in the state module only: a restart starts without
        # one, and every view says "no" until the first claim is applied.
        self.assertEqual(views(), (False, False, False, False, None))
        self.assertFalse(floor_view.release_buff_park())

    def test_a_missing_or_broken_record_reads_as_nothing(self):
        for broken in ("star_park", 1, [], {}):
            state.floor_applied = broken
            state.floor_star_floor = True            # a bool is not a floor
            self.assertEqual(views(), (False, False, False, False, None), broken)

    def test_the_old_flags_per_applied_claim(self):
        #        claim                                   star   buff   final  buff_parked
        cases = ((("star_park", False, None),            True,  True,  False, True),
                 (("star_park", False, True),            True,  True,  False, True),
                 (("star_park", False, False),           True,  False, True,  False),
                 (("star_follow", False, None),          True,  False, True,  False),
                 (("hold", False, None),                 True,  False, True,  False),
                 # a star claim whose action was floor Auto holds no floor: it
                 # was "star floor active, neither parked nor final" before.
                 (("star_park", True, True),             True,  False, False, True),
                 (("star_follow", True, None),           True,  False, False, True),
                 (("climb", True, None),                 False, False, False, False),
                 (("target_farm", False, None),          False, False, False, False),
                 (("delve", False, None),                False, False, False, False))
        for (activity, auto, buff), star, park, final, parked in cases:
            with self.subTest(activity=activity, auto=auto, buff=buff):
                floor_view.note_applied(activity, auto=auto, buff_park=buff, floor=46)
                self.assertEqual(views()[:4], (star, park, final, parked))

    def test_the_star_floor_is_set_by_held_star_claims_only_and_outlives_them(self):
        floor_view.note_applied("target_farm", floor=40)
        self.assertIsNone(floor_view.parked_floor())
        floor_view.note_applied("star_park", auto=True, floor=41)
        self.assertIsNone(floor_view.parked_floor())
        floor_view.note_applied("star_park", floor=46)
        self.assertEqual(floor_view.parked_floor(), 46)
        floor_view.note_applied("star_follow")           # the floor is not known: kept
        self.assertEqual(floor_view.parked_floor(), 46)
        floor_view.note_applied("climb", auto=True)
        floor_view.note_none()
        self.assertEqual(views(), (False, False, False, False, 46))

    def test_release_ends_a_buff_park_and_nothing_else(self):
        floor_view.note_applied("star_follow", floor=46)
        self.assertFalse(floor_view.release_buff_park())
        self.assertTrue(floor_view.star_active())
        floor_view.note_applied("star_park", floor=46)
        self.assertTrue(floor_view.release_buff_park())
        self.assertEqual(views(), (False, False, False, False, 46))
        self.assertFalse(floor_view.release_buff_park())

    def test_a_prestige_forgets_the_park_and_its_floor(self):
        floor_view.note_applied("star_follow", floor=46)
        self.assertTrue(floors.final_stretch())
        floors.reset_after_prestige()
        self.assertEqual(views(), (False, False, False, False, None))
        self.assertFalse(floors.final_stretch())

    def test_the_old_names_are_gone(self):
        # Nothing may write a flag the views no longer read.
        for name in ("_buff_parked", "_parked_final", "_parked_floor"):
            self.assertFalse(hasattr(floors, name), name)
        self.assertFalse(hasattr(state, "star_floor_active"))


if __name__ == "__main__":
    unittest.main()
