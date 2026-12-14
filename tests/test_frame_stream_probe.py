"""tools/frame_stream_probe.py offline: the zero-copy Image scan, the RGB
slot reader, the frame grid and the stream statistics. No emulator."""
import os
import sys
import unittest

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

import frame_stream_probe as fsp  # noqa: E402
import input_timing_probe as itp  # noqa: E402
from core import emu_grpc  # noqa: E402
from features import bomb_select  # noqa: E402


def image_msg(rgb, seq, ts_us):
    h, w = rgb.shape[:2]
    fmt = emu_grpc._field_varint(1, 2) + emu_grpc._field_varint(3, w) + emu_grpc._field_varint(4, h)
    return (emu_grpc._field_bytes(1, fmt) + emu_grpc._field_bytes(4, rgb.tobytes())
            + emu_grpc._field_varint(5, seq) + emu_grpc._field_varint(6, ts_us))


def rgb_frame(selected_xy):
    img = np.full((1600, 900, 3), 30, np.uint8)
    if selected_xy is not None:
        x, y = selected_xy
        cv2.rectangle(img, (x - 40, y - 40), (x + 40, y + 40), tuple(int(c) for c in bomb_select.GOLD), 5)
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


class StreamProbeTest(unittest.TestCase):
    def test_scan_finds_the_fields_without_copying_pixels(self):
        msg = image_msg(rgb_frame(itp.SLOTS["d20"]), seq=7, ts_us=1_765_000_000_123_456)
        seq, ts, off, size, w, h = fsp.scan_image(msg)
        self.assertEqual((seq, ts, size, w, h), (7, 1_765_000_000_123_456, 900 * 1600 * 3, 900, 1600))
        self.assertEqual(fsp.crop_slot(memoryview(msg)[off:off + size], w, h), "d20")

    def test_the_slot_reader_reads_rgb_and_rejects_other_sizes(self):
        self.assertEqual(fsp.crop_slot(rgb_frame(itp.SLOTS["chain"]).tobytes(), 900, 1600), "chain")
        self.assertIsNone(fsp.crop_slot(rgb_frame(None).tobytes(), 900, 1600))
        self.assertIsNone(fsp.crop_slot(b"", 450, 800))

    def test_grid_and_next_boundary(self):
        s = fsp.FrameStream(client=None)
        for i in range(60):
            s.frames.append((i, 100.0 + i / 60.0, 100.0 + i / 60.0 + 0.004, None, b""))
        period, anchor = s.grid()
        self.assertAlmostEqual(period, 1 / 60.0, places=6)
        self.assertAlmostEqual(fsp.next_boundary((period, anchor), anchor + 0.001), anchor + period, places=6)

    def test_stream_stats_counts_drops_and_changes(self):
        s = fsp.FrameStream(client=None)
        seqs = [0, 1, 2, 4, 5, 6, 9]
        for i, q in enumerate(seqs):
            s.frames.append((q, 10.0 + q / 60.0, 10.0 + q / 60.0 + 0.005, None, bytes([i % 2])))
        st = fsp.Experiment.__new__(fsp.Experiment)
        st.stream = s
        out = st.stream_stats(0)
        self.assertEqual(out["seq_dropped"], 3)
        self.assertEqual(out["changed_share"], 1.0)
        self.assertEqual(out["latency_ms_p50_95"][0], 5.0)

    def test_a_stale_or_dead_stream_frame_is_never_handed_out(self):
        import time
        fresh = np.zeros((1600, 900, 3), np.uint8)
        msg = image_msg(rgb_frame(itp.SLOTS["gem"]), seq=1, ts_us=1)
        _seq, _ts, off, _size, w, h = fsp.scan_image(msg)
        s = fsp.FrameStream(client=None, fallback=lambda: fresh)
        s.latest = (0.0, msg, off, w, h, time.time() - 30)          # a 30 s old frame
        self.assertIs(s.latest_bgr(), fresh)
        s.latest = (0.0, msg, off, w, h, time.time())                # fresh, but the stream died
        s.error = "StatusCode.UNAVAILABLE"
        self.assertIs(s.latest_bgr(), fresh)
        s.error = None                                                # fresh and alive: the stream frame
        self.assertEqual(itp.slot_of(itp.frame_centre(s.latest_bgr())), "gem")
        s.fallback = None
        s.latest = (0.0, msg, off, w, h, time.time() - 30)
        with self.assertRaises(RuntimeError):
            s.latest_bgr()

    def test_a_dead_stream_stops_the_trials(self):
        s = fsp.FrameStream(client=None)
        s.error = "StatusCode.CANCELLED"
        exp = fsp.Experiment.__new__(fsp.Experiment)
        exp.stream = s
        with self.assertRaises(RuntimeError):
            exp.check_stream()

    def test_main_rejects_bad_phases(self):
        for bad in (["--phases", ""], ["--phases", "stream,warp"], ["--reps", "0"], ["--gap-ms", "-1"],
                    ["--seconds", "0"], ["--bins", "0"]):
            with self.assertRaises(SystemExit):
                fsp.main(bad)

    def test_proc_cpu_parses_ps_time(self):
        from unittest import mock
        for text, want in (("1:02.50", 62.5), ("1-00:00:01.00", 86401.0), ("01:00:00", 3600.0)):
            with mock.patch.object(fsp.subprocess, "run", return_value=mock.Mock(stdout=text + "\n")):
                self.assertAlmostEqual(fsp.proc_cpu_s(1), want)


if __name__ == "__main__":
    unittest.main()
