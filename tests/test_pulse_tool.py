"""tools/transmute_stats.py record, replay, watch, trial and report: the first
three can reach no input, the trial always puts the bot's values back."""
import contextlib
import io
import json
import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from core import adb_helper, emu_grpc, tapper
from tools import pulse_clip, transmute_stats as tool

CLIP = str(Path(__file__).parent / "data" / "pulse_react" / "floor84.clip")


class ClipStream:
    """emu_grpc.ScreenshotStream over a clip: every frame at once, on enter."""
    error = None

    def __init__(self, on_frame):
        self.on_frame = on_frame

    def __enter__(self):
        for i, (ts, rgb) in enumerate(pulse_clip.load(CLIP)):
            self.on_frame(i + 1, rgb, ts)
        return self

    def __exit__(self, *_exc):
        pass


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        tool.main(list(argv))
    return out.getvalue()


class ReadOnlyTest(unittest.TestCase):
    def setUp(self):
        """Every way to the device raises: the tapper, the touch and any gRPC
        call but the stream, adb, the web API."""
        fail = mock.Mock(side_effect=AssertionError("an input"))
        names = [(tapper, n) for n in ("tap", "path", "passive_tap", "hold_until", "send_input", "_touch",
                                       "_grpc_touch", "_send_input_command")]
        names += [(emu_grpc.Client, "touch"), (emu_grpc.Client, "call"), (adb_helper, "adb"),
                  (tool.urllib.request, "urlopen"), (tool.Bot, "call")]
        for target, name in names:
            patch = mock.patch.object(target, name, fail)
            patch.start()
            self.addCleanup(patch.stop)
        client = mock.Mock(spec=["screenshot_stream"], screenshot_stream=ClipStream)     # nothing else on it
        patch = mock.patch.object(emu_grpc, "get_client", return_value=client)
        patch.start()
        self.addCleanup(patch.stop)

    def test_replay(self):
        text = run("replay", CLIP, "--clicks")
        self.assertIn("130 frames, 0 off the mine, 4 landings, refills at [16, 50, 82, 111]", text)
        self.assertIn("fire (refill) 4", text)
        self.assertRegex(text, r"detector: median \d")

    def test_watch(self):
        text = run("watch", "0.2", "--floor", "84", "--clicks")
        self.assertIn("what the bot did (4 presses of Fire seen)", text)
        self.assertIn("3 sets", text)
        self.assertRegex(text, r"the loop would send: .*fire \(refill\) 4")

    def test_record_is_lossless(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(tool.queue, "Queue", lambda maxsize: tool.queue.SimpleQueue()):
            target = os.path.join(tmp, "x.clip")
            short = [(t, rgb.copy()) for (t, rgb), _ in zip(pulse_clip.load(CLIP), range(12))]
            with mock.patch.object(pulse_clip, "load", lambda _p: iter(short)):
                run("record", "84", "0.2", "--out", target, "--note", "n")
            got = [(t, rgb.copy()) for t, rgb in pulse_clip.load(target)]
            self.assertEqual((pulse_clip.head(target)["floor"], len(got)), (84, 12))
            for (ta, a), (tb, b) in zip(short, got):
                self.assertAlmostEqual(ta, tb, places=5)
                self.assertTrue(np.array_equal(a, b))


ROWS = {"target_ore": {"auto": "plenty", "pulse": "transmuter", "extra": {"clicks": 0},
                       "steps": [{"from": 84, "extra": {"clicks": 4}}, {"from": 90, "extra": {"clicks": 3}}]},
        "other": {"auto": "plenty", "pulse": "transmuter", "steps": [{"from": 90, "drones": []}]}}


class FakeBot(tool.Bot):
    """The web API over a dict."""
    preset = "deep"

    def __init__(self, base="", panel=""):
        super().__init__(base, panel)
        self.settings = {**dict(zip(tool.ARM_KEYS, tool.ARMS["fast"][0])), "OTHER": 1}
        self.rows, self.writes = json.loads(json.dumps(ROWS)), []

    def call(self, method, where, body=None):
        if (method, where) == ("GET", "config/settings"):
            return {"transmute_hold": dict(self.settings)}
        if (method, where) == ("GET", "combos"):
            return {"preset": self.preset, "rows": [{"id": k, "value": v} for k, v in self.rows.items()] + [{"id": "star", "value": {}}]}
        self.writes.append((method, where))
        if where == "config/settings/patch":
            self.settings.update(body["transmute_hold"])
        else:
            self.rows[where.split("/")[1]] = body["value"]
        return {}


class TrialTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "t")
        self.bot = FakeBot()
        self.before = self.bot.read()
        stream = mock.MagicMock()
        for patch in (mock.patch.object(tool, "Bot", return_value=self.bot), mock.patch.object(tool, "SETTLE_S", 0),
                      mock.patch.object(emu_grpc, "get_client", return_value=stream),
                      mock.patch.object(self.bot, "now", return_value=(87, "x:tapping", 1e12))):
            patch.start()
            self.addCleanup(patch.stop)
        self.seen = []

    def trial(self, measure, *more):
        with mock.patch.object(tool, "measure", measure):
            return run("trial", "--arms", "fast,react", "--rounds", "2", "--out", self.out, *more)

    def note(self, stream, bot, name, *a, **k):
        self.assertTrue(os.path.exists(os.path.join(self.out, "restore.json")))      # written before the first change
        self.seen.append((name, bot.settings["TRANSMUTE_HOLD_PULSE_TIMING"], bot.rows["other"]["extra"]["clicks"]))
        return {87: tool.Counter(set=10, tag=9, plenty=9, both=8, cycle_ms=5400), None: tool.Counter(dropped=3)}

    def test_the_arms_rotate_and_everything_is_restored(self):
        text = self.trial(self.note)
        self.assertEqual([n for n, *_ in self.seen], ["fast", "react", "react", "fast"])
        self.assertEqual({x[1:] for x in self.seen}, {("phase", 4), ("react", 4)})
        self.assertEqual(self.bot.read(), self.before)
        self.assertEqual(os.listdir(self.out).count("restore.json"), 0)
        self.assertIn("both a minute 89", text)

    def test_restored_after_an_exception_and_a_sigterm(self):
        def broken(*_a, **_k):
            raise RuntimeError("stream ended")

        def killed(*_a, **_k):
            signal.raise_signal(signal.SIGTERM)      # os.kill would end the process on Windows

        def hung_up(*_a, **_k):
            signal.raise_signal(signal.SIGHUP)
        cases = [(broken, RuntimeError), (killed, SystemExit)]
        cases += [(hung_up, SystemExit)] if hasattr(signal, "SIGHUP") else []
        for measure, error in cases:
            with self.assertRaises(error):
                self.trial(measure)
            self.assertEqual(self.bot.read(), self.before)

    def test_an_existing_restore_file_is_never_overwritten(self):
        os.makedirs(self.out)
        target = Path(self.out, "restore.json")
        target.write_text(json.dumps({**self.before, "preset": "kept"}))
        with self.assertRaises(SystemExit):
            self.trial(self.note)
        self.assertEqual((json.loads(target.read_text())["preset"], self.bot.writes), ("kept", []))

    def test_restore_after_a_crash(self):
        os.makedirs(self.out)
        Path(self.out, "restore.json").write_text(json.dumps(self.before))
        self.bot.write(tool.arm_state(self.before, "react"))
        self.assertNotEqual(self.bot.read(), self.before)
        self.assertIn("restored", run("trial", "--restore", "--out", self.out))
        self.assertEqual(self.bot.read(), self.before)

    def test_a_change_made_during_the_trial_is_kept(self):
        def owner_edits(stream, bot, name, *a):
            bot.rows["target_ore"]["auto"] = "exp"
            bot.rows["other"]["steps"].append({"from": 95, "extra": {"clicks": 2}})
            return self.note(stream, bot, name, *a)
        with self.assertRaises(IndexError):                      # it ends right after the edit
            self.trial(lambda *a: (owner_edits(*a), [][0]))
        rows = self.bot.read()["rows"]
        want = json.loads(json.dumps(ROWS))
        want["target_ore"]["auto"] = "exp"
        want["other"]["steps"].append({"from": 95, "extra": {"clicks": 2}})
        self.assertEqual(rows, want)

    def test_a_step_added_between_two_arms_stops_the_trial(self):
        """The next arm would write its clicks over it, and the restore file has no copy."""
        def owner_edits(stream, bot, name, *a):
            bot.rows["other"]["steps"].append({"from": 95, "extra": {"clicks": 2}})
            return self.note(stream, bot, name, *a)
        with self.assertRaisesRegex(RuntimeError, "new step from floor 95"):
            self.trial(owner_edits)
        want = json.loads(json.dumps(ROWS))
        want["other"]["steps"].append({"from": 95, "extra": {"clicks": 2}})
        self.assertEqual((len(self.seen), self.bot.read()["rows"]), (1, want))
        self.assertFalse(os.path.exists(os.path.join(self.out, "restore.json")))

    def test_another_preset_keeps_its_rows_and_the_restore_file(self):
        def switched(*_a):
            self.bot.preset = "other preset"
            raise KeyError
        with self.assertRaisesRegex(RuntimeError, "the clicks are not"):
            self.trial(switched)
        self.assertEqual(self.bot.read()["settings"], self.before["settings"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "restore.json")))

    def test_clicks_change_on_every_floor_of_the_rows(self):
        rows = tool.arm_state(self.before, "off")["rows"]
        self.assertEqual(rows["target_ore"]["steps"], [{"from": 84, "extra": {"clicks": 0}}, {"from": 90, "extra": {"clicks": 0}}])
        self.assertEqual((rows["other"]["extra"], rows["other"]["steps"]), ({"clicks": 0}, ROWS["other"]["steps"]))

    def test_tags(self):
        for name, tag, want in (("fast", "pulse@phase-15+c4d0w360xp22q25:tapping", True),
                                ("fast", "pulse@phase-15+c3d0w360x:tapping", False),
                                ("fast", "pulse@phase-40+c4d0w360x:tapping", False),
                                ("off", "pulse@phase-40:tapping", True), ("off", "pulse@phase-40+c4d40w360x:tapping", False),
                                ("react", "pulse@react+taps:tapping", True), ("react", "pulse@react+taps:waiting", False),
                                ("react", "pulse@phase-15+c4d0w360x:tapping", False),      # in its fallback
                                ("react-off", "pulse@react:tapping", True),
                                ("react-hold", "pulse@react+hold:tapping", True),
                                ("react-predict", "pulse@react+taps+predict:tapping", True)):
            self.assertEqual(tool.arm_matches(name, tag), want, (name, tag))


class MeasureTest(unittest.TestCase):
    def measure(self, floor, now, cycles):
        """The arm "react" over a stream of sets; now(time) is the bot's last panel line then.
        [(start of the record, floor)]"""
        from tests.test_transmute_stats import AGAIN, FRAME_S, SET, FakeStream, frame
        frames, out, at = [], [], [100.0]
        for count, kw in (SET + AGAIN) * cycles:
            image = frame(**kw)
            for _ in range(count):
                frames.append((image, 100 + len(frames) * FRAME_S))
        stream = FakeStream(frames)
        real = stream.next

        def follow(**kw):                                            # the clock runs with the frames
            got = real(**kw)
            at[0] = got[2] if got else at[0]
            return got
        stream.next = follow
        with self.assertRaises(RuntimeError):                        # the stream's end is an error for a trial
            tool.measure(stream, mock.Mock(now=lambda: now(at[0])), "react", floor, 999, 60,
                         lambda rec, on: out.append((rec["ts"], on)), clock=lambda: at[0])
        return out

    def test_samples_of_another_floor_or_tag_are_dropped(self):
        for floor, tag, counted in ((87, "pulse@react+taps:tapping", True), (88, "pulse@react+taps:tapping", False),
                                    (87, "pulse@phase-15:tapping", False)):
            out = self.measure(87, lambda t: (floor, tag, t), 8)
            self.assertEqual({on for _t, on in out}, {87} if counted else set(), (floor, tag))

    def test_without_a_floor_each_sample_counts_for_the_one_it_was_taken_on(self):
        """The bot moves from 84 to 73 while its panel lines come once a second, a second late."""
        moved = 106.3

        def now(t):
            line = int(t) - 1.0
            return 84 if line < moved else 73, "pulse@react+taps:tapping", line
        out = self.measure(None, now, 26)
        self.assertEqual({on for _t, on in out}, {84, 73})
        self.assertTrue(all((t < moved) == (on == 84) for t, on in out), out)


class ReportTest(unittest.TestCase):
    PULSE = {"ts": 1.0, "seconds": 60.0, "armed_s": 54.0, "floor": 87, "timing": "react", "tag": "pulse@react+taps",
             "sets": 100, "tagged": 95, "plenty": 96, "both": 90, "tag_first": 80, "to_step": [1, 3], "fires": 104,
             "second": 4, "touch_ms": [40, 55], "frame_to_tap_ms": [9, 20], "refill_to_tag_ms": [50, 66],
             "click_effect_ms": None, "predict_error_ms": None, "why": {"tap late": 5}}

    def test_both_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            pulse, old = os.path.join(tmp, "p.jsonl"), os.path.join(tmp, "s.jsonl")
            lines = [self.PULSE, {**self.PULSE, "timing": "phase", "tag": "pulse@phase-15", "both": 10}, self.PULSE]
            Path(pulse).write_text("\n".join(map(json.dumps, lines)))
            text = run("report", "--by", "mode", "--file", old, "--pulse-file", pulse)
            self.assertIn("pulse, mode react  (2.0 min on the mine, armed 90%)", text)
            self.assertIn("200 sets (100/min): tag 95%, Plenty 96%, both 90%, tag before Plenty 80%; 90 with both/min", text)
            self.assertIn("touch 40 / 55, frame to tap 9 / 20, refill to tag 50 / 66, click effect -", text)
            self.assertIn("a mark is missing: tap late 10", text)
            for by, title in (("floor", "floor 87"), ("hour", "hour ")):
                self.assertIn(f"pulse, {title}", run("report", "--by", by, "--file", old, "--pulse-file", pulse))

    def test_the_old_report_is_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.path.join(tmp, "s.jsonl")
            Path(old).write_text(json.dumps({"ts": 1.0, "seconds": 60.0, "floor": 84, "tag": "x", "taps": 4, "marked": 1,
                                             "early_ms": {"30": 1}, "refill_after_death_ms": 430,
                                             "refill_after_landing_ms": None, "rise": {}}))
            text = run("report", "--file", old)
            self.assertTrue(text.startswith("tag x  (1.0 min, 0 frames, 0 skipped)\n  1 of 4 Transmuter taps"), text)
            self.assertNotIn("pulse,", text)


if __name__ == "__main__":
    unittest.main()
