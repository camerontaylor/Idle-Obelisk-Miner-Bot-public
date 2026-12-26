"""tools/digsite_record.py with a fake clock and a fake endpoint (no network)."""
import json
import tempfile
import unittest
from pathlib import Path

from tools import digsite_record as rec


class RecordTests(unittest.TestCase):
    def test_saves_each_new_frame_once_and_survives_errors(self):
        answers = [b"a", b"a", OSError("restart"), b"b", b"b", b"c"]
        now = [100.0]

        def get():
            answer = answers.pop(0) if answers else b"c"
            if isinstance(answer, Exception):
                raise answer
            return answer

        def sleep(seconds):
            now[0] += seconds

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run"
            saved, errors = rec.record(get, folder, 3.0, clock=lambda: now[0], sleep=sleep)
            self.assertEqual((saved, errors), (3, 1))
            rows = [json.loads(line) for line in (folder / "frames.jsonl").read_text().splitlines()]
            self.assertEqual([(folder / r["file"]).read_bytes() for r in rows], [b"a", b"b", b"c"])
            self.assertEqual(rows[0]["t"], 0.0)
            self.assertGreater(rows[1]["t"], 1.0)

    def test_refuses_a_long_run_and_a_path_as_name(self):
        for argv in (["--seconds", "901"], ["--seconds", "0"], ["--name", "../x"]):
            with self.subTest(argv), self.assertRaises(SystemExit):
                rec.main(argv)


if __name__ == "__main__":
    unittest.main()
