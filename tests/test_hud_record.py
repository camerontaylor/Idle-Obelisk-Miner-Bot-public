"""The passive record of the bomb panel and the floor check's shadow
comparison (docs/SIMPLIFY_PLAN.md S6)."""
import types
import unittest
from unittest import mock

import numpy as np

import config.app_state as state
from features import drone_pause, floors, hud_record
from features import floor_slot


def frame(ts=100.0):
    return types.SimpleNamespace(img=np.zeros((1600, 900, 3), np.uint8),
                                 gray=np.zeros((1600, 900), np.uint8), ts=ts)


class Base(unittest.TestCase):
    def setUp(self):
        hud_record.reset()
        self.addCleanup(hud_record.reset)
        saved = getattr(state, "hud_record_shadow", None)
        state.hud_record_shadow = None
        self.addCleanup(setattr, state, "hud_record_shadow", saved)

    def panel(self, panel=True, auto=True, slot="exp", counts=None, toggles=None):
        counts = {"exp": 1200, "plenty": 900, "transmuter": 40, "mega": 5, "infinity": 7} \
            if counts is None else counts

        def found(gray, tpl, roi, thr):
            return {"found": panel if tpl == floors.EXP_BOMB else auto, "score": 1.0}
        stack = [mock.patch.object(floors, "_found", side_effect=found),
                 mock.patch.object(floor_slot, "slot_bomb", return_value=slot),
                 mock.patch.object(floor_slot, "_bomb_count", side_effect=lambda img, name: counts.get(name)),
                 mock.patch.object(drone_pause, "toggle_state",
                                   side_effect=lambda name, img: (toggles or {}).get(name))]
        for p in stack:
            p.start()
            self.addCleanup(p.stop)


class RecordTest(Base):
    def test_an_open_panel_is_recorded_and_the_watcher_never_hits(self):
        self.panel(toggles={"right": "running"})
        self.assertIsNone(hud_record.detect(frame(100.0)))
        record = hud_record.latest(now=101.0)
        self.assertEqual((record["ts"], record["panel"], record["slot"]), (100.0, True, "exp"))
        self.assertEqual(record["counts"], {"exp": 1200, "plenty": 900, "transmuter": 40, "mega": 5, "infinity": 7})
        self.assertEqual(record["toggles"]["right"], "running")
        self.assertEqual(set(record["toggles"]), set(drone_pause.TOGGLES))

    def test_auto_fire_off_an_unsure_icon_and_unread_counts(self):
        self.panel(auto=False, counts={"exp": 3})
        hud_record.detect(frame())
        record = hud_record.latest(now=100.0)
        self.assertEqual((record["slot"], record["counts"]), ("off", {"exp": 3}))

    def test_a_closed_panel_records_only_that(self):
        self.panel(panel=False)
        hud_record.detect(frame())
        self.assertEqual(hud_record.latest(now=100.0), {"panel": False, "ts": 100.0})

    def test_an_old_record_and_no_record_are_none(self):
        self.assertIsNone(hud_record.latest())
        self.panel()
        hud_record.detect(frame(100.0))
        self.assertIsNotNone(hud_record.latest(now=100.0 + hud_record.MAX_AGE_S))
        self.assertIsNone(hud_record.latest(now=100.1 + hud_record.MAX_AGE_S))

    def test_a_failing_reader_keeps_the_last_record_and_the_loop(self):
        self.panel()
        hud_record.detect(frame(100.0))
        with mock.patch.object(hud_record, "read", side_effect=RuntimeError("x")):
            self.assertIsNone(hud_record.detect(frame(102.0)))
        self.assertEqual(hud_record.latest(now=102.0)["ts"], 100.0)

    def test_the_watcher_row(self):
        from features import watch_list
        w = watch_list.get("hud_record")
        self.assertEqual((w.every_s, w.needs_mine), (hud_record.EVERY_S, True))


class CompareTest(Base):
    def record(self, **kw):
        self.panel(**kw)
        hud_record.detect(frame(100.0))

    def test_nothing_to_compare_without_a_fresh_open_panel_record(self):
        self.assertIsNone(hud_record.compare({"slot": "exp"}, now=100.0))
        self.record(panel=False)
        self.assertIsNone(hud_record.compare({"slot": "exp"}, now=100.0))

    def test_equal_reads_and_counts_within_the_tolerance_are_no_difference(self):
        self.record()
        own = {"slot": "exp", "counts": {"exp": 1200 + 60, "mega": 5 + hud_record.COUNT_TOL, "plenty": None},
               "toggles": {"right": None}}
        self.assertEqual(hud_record.compare(own, now=101.0), [])

    def test_slot_count_and_toggle_differences_are_named(self):
        self.record(toggles={"right": "running"})
        own = {"slot": "mega", "counts": {"exp": 1200 + 64, "mega": 5 + hud_record.COUNT_TOL + 1},
               "toggles": {"right": "paused"}}
        self.assertEqual(hud_record.compare(own, now=101.0),
                         ["slot: record exp, read mega", "count exp: record 1200, read 1264",
                          "count mega: record 5, read 36", "toggle right: record running, read paused"])

    def test_an_unsure_side_is_not_a_difference(self):
        self.record(slot=None)
        self.assertEqual(hud_record.compare({"slot": "exp"}, now=101.0), [])
        self.assertEqual(hud_record.compare({"slot": None}, now=101.0), [])

    def test_the_shadow_counts_and_journals_only_a_difference(self):
        written = []
        self.assertIsNone(hud_record.shadow({"slot": "exp"}, now=100.0, journal=written.append))
        self.record()
        self.assertEqual(hud_record.shadow({"slot": "exp"}, now=101.0, journal=written.append), [])
        self.assertEqual(written, [])
        diffs = hud_record.shadow({"slot": "mega"}, now=101.5, journal=written.append)
        self.assertEqual(diffs, ["slot: record exp, read mega"])
        self.assertEqual(written, [{"ts": 101.5, "stage": "hud_record", "differs": diffs, "record_age_s": 1.5}])
        self.assertEqual(state.hud_record_shadow, {"checks": 3, "no_record": 1, "differing": 1})

    def test_a_failing_journal_does_not_reach_the_floor_check(self):
        self.record()

        def boom(_entry):
            raise OSError("disk")
        self.assertEqual(len(hud_record.shadow({"slot": "mega"}, now=101.0, journal=boom)), 1)


if __name__ == "__main__":
    unittest.main()
