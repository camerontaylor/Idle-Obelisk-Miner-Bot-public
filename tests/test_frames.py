"""core/frames.py: published frames shared by the frame loop and consumers."""
import collections
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np

from core import frames
from core.frames import Frame


def _frame(ts, on_mine=True, before=None):
    img = np.zeros((4, 4, 3), np.uint8)
    return Frame(img, img[:, :, 0], on_mine, ts - 0.1 if before is None else before, ts)


class FrameStoreTest(unittest.TestCase):
    def setUp(self):
        for name, value in (("_latest", None), ("_off_mine_ts", 0.0)):
            p = patch.object(frames, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(frames, "_recent", collections.deque(maxlen=3))
        p.start()
        self.addCleanup(p.stop)

    def test_publish_then_read_returns_the_frame(self):
        img = np.zeros((4, 4, 3), np.uint8)
        now = time.time()
        f = Frame(img, img[:, :, 0], True, now - 0.2, now)
        frames.publish(f)
        self.assertIs(frames.latest(), f)
        self.assertIs(frames.latest(max_age=600), f)
        got = frames.wait_after(0.0, 0.0)
        self.assertIs(got, f)

    def test_only_a_frame_newer_than_after_ts(self):
        now = time.time()
        frames.publish(_frame(now))
        t0 = time.time()
        self.assertIsNone(frames.wait_after(now, 0.05))
        self.assertGreaterEqual(time.time() - t0, 0.04)

    def test_a_waiter_gets_the_next_published_frame(self):
        got = {}

        def waiter():
            got["frame"] = frames.wait_after(0.0, 2.0)
        t = threading.Thread(target=waiter)
        t.start()
        time.sleep(0.05)
        self.assertNotIn("frame", got)
        f = _frame(time.time())
        frames.publish(f)
        t.join(1.0)
        self.assertIs(got["frame"], f)

    def test_max_age_drops_an_old_frame(self):
        now = time.time()
        frames.publish(_frame(now - 100.0))
        self.assertIsNone(frames.latest(max_age=0.6))
        self.assertIsNone(frames.wait_after(0.0, 0.05, max_age=0.6))
        self.assertIsNotNone(frames.wait_after(0.0, 0.0))       # without max_age it is there
        frames.publish(_frame(now))
        self.assertIsNotNone(frames.wait_after(0.0, 0.0, max_age=0.6))

    def test_age_grows_from_the_frame_arrival(self):
        self.assertEqual(frames.age(), float("inf"))
        now = time.time()
        frames.publish(_frame(now))
        self.assertLess(frames.age(), 0.5)

    def test_recent_keeps_the_newest_three_oldest_first(self):
        for ts in (101.0, 102.0, 103.0, 104.0):
            frames.publish(_frame(ts))
        self.assertEqual([f.ts for f in frames.recent(3)], [102.0, 103.0, 104.0])
        self.assertEqual([f.ts for f in frames.recent(2)], [103.0, 104.0])
        self.assertEqual([f.ts for f in frames.recent(9)], [102.0, 103.0, 104.0])
        self.assertEqual(frames.recent(0), [])
        self.assertEqual(frames.recent(-1), [])

    def test_off_mine_since_uses_the_off_mine_frame_start(self):
        self.assertFalse(frames.off_mine_since(100.0))
        frames.publish(_frame(101.2, on_mine=True, before=101.0))
        self.assertFalse(frames.off_mine_since(100.0))
        frames.publish(_frame(101.5, on_mine=False, before=101.3))
        self.assertTrue(frames.off_mine_since(100.0))
        self.assertTrue(frames.off_mine_since(101.2))
        self.assertFalse(frames.off_mine_since(101.3))
        frames.publish(_frame(102.0, on_mine=True, before=101.8))
        self.assertTrue(frames.off_mine_since(101.2), "an on-mine frame keeps the marker")


if __name__ == "__main__":
    unittest.main()
