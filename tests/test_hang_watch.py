import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from config.app_state import ActionLock  # noqa: E402
from core import hang_watch  # noqa: E402


class ActionLockHolderTests(unittest.TestCase):
    def test_holder_is_the_acquiring_thread_while_held(self):
        lock = ActionLock()
        self.assertIsNone(lock.holder())
        before = time.monotonic()
        with lock:
            thread, since = lock.holder()
            self.assertIs(thread, threading.current_thread())
            self.assertGreaterEqual(since, before)
        self.assertIsNone(lock.holder())
        self.assertFalse(lock.acquire(blocking=False) and lock.acquire(blocking=False))
        lock.release()
        self.assertIsNone(lock.holder())


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.logged = []
        patcher = mock.patch.object(hang_watch, "_log", self.logged.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def held_by_worker(self):
        """An ActionLock held by a parked worker thread (inside stuck_in_a_call)."""
        lock, parked, release = ActionLock(), threading.Event(), threading.Event()

        def stuck_in_a_call():
            with lock:
                parked.set()
                release.wait()              # cleanup sets it before the join
        worker = threading.Thread(target=stuck_in_a_call, name="workflows-worker", daemon=True)
        worker.start()
        self.assertTrue(parked.wait(5))
        self.addCleanup(worker.join, 5)
        self.addCleanup(release.set)
        return lock

    def test_a_long_hold_is_reported_with_the_holders_stack_once_per_period(self):
        lock = self.held_by_worker()
        _thread, since = lock.holder()
        reported = {}
        w = hang_watch.LOCK_WARN_S
        self.assertIsNone(hang_watch.check(lock, since + w - 1, reported))     # not yet
        message = hang_watch.check(lock, since + w + 1, reported)
        self.assertIn("held 301 s by thread 'workflows-worker'", message)
        self.assertIn("stuck_in_a_call", message)                               # where it is stuck
        self.assertIsNone(hang_watch.check(lock, since + w + 30, reported))    # no repeat yet
        self.assertIsNotNone(hang_watch.check(lock, since + 2 * w + 2, reported))
        self.assertEqual(len(self.logged), 2)

    def test_a_free_lock_or_a_plain_lock_is_never_reported(self):
        self.assertIsNone(hang_watch.check(ActionLock(), 1e9, {}))
        plain = threading.Lock()                                   # tests swap in plain locks
        with plain:
            self.assertIsNone(hang_watch.check(plain, 1e9, {}))
        self.assertEqual(self.logged, [])

    def test_dump_all_writes_every_threads_stack_to_the_file(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(hang_watch, "_file", open(os.path.join(d, "s.log"), "w+")) as fh:
            hang_watch.dump_all("test reason")
            fh.seek(0)
            text = fh.read()
            fh.close()
        self.assertIn("test reason", text)
        self.assertIn("test_dump_all_writes_every_threads_stack_to_the_file", text)


if __name__ == "__main__":
    unittest.main()
