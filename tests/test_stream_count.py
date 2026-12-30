"""How many screenshot streams are open together (core/emu_grpc.py), the
count behind "one shared gRPC stream" of docs/SIMPLIFY_PLAN.md S6."""
import unittest
from unittest import mock

from core import emu_grpc as g


class StreamCountTest(unittest.TestCase):
    def setUp(self):
        saved = dict(g._streams)
        g._streams.update(open=0, opened=0, max_open=0, overlap_s=0.0, overlaps=0, since=None)
        self.addCleanup(g._streams.update, saved)
        self.logs = []
        p = mock.patch.object(g, "_stream_log", side_effect=self.logs.append)
        p.start()
        self.addCleanup(p.stop)

    def test_one_stream_at_a_time_is_no_overlap(self):
        for t in (0.0, 100.0):
            g._stream_opened(t)
            g._stream_closed(t + 50)
        self.assertEqual(g.stream_stats(200.0),
                         {"open": 0, "opened": 2, "max_open": 1, "overlaps": 0, "overlap_s": 0.0})
        self.assertEqual(self.logs, [])

    def test_two_together_are_timed_and_logged(self):
        g._stream_opened(0.0)
        g._stream_opened(10.0)
        self.assertEqual(g.stream_stats(14.0)["overlap_s"], 4.0)          # still running
        g._stream_opened(15.0)                                             # a third: the same overlap
        g._stream_closed(20.0)
        g._stream_closed(30.0)                                             # back to one: the overlap ends
        g._stream_closed(40.0)
        self.assertEqual(g.stream_stats(50.0),
                         {"open": 0, "opened": 3, "max_open": 3, "overlaps": 1, "overlap_s": 20.0})
        self.assertEqual(self.logs, ["[GRPC] a second screenshot stream is open beside the first",
                                     "[GRPC] two screenshot streams were open together for 20.0 s"])

    def test_a_stream_is_counted_once_and_only_when_it_started(self):
        stream = g.ScreenshotStream(mock.Mock())
        stream.close()                                                     # never entered: not counted
        self.assertEqual(g.stream_stats()["opened"], 0)
        stream._counted = True
        g._stream_opened(0.0)
        stream.close()
        stream.close()
        self.assertEqual((g.stream_stats()["open"], g.stream_stats()["opened"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
