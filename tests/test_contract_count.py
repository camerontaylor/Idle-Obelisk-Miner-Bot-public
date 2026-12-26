"""The contracts_buy workflow records the contracts completed this run
(owner 2026-12-26). Fixtures: header crops of real Contracts pages."""
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import config.config_workflows as cw
from features import metrics, workflows

DATA = Path(__file__).resolve().parent / "data" / "contracts"
WF = {"name": "t", "steps": []}


def page(number):
    img = np.zeros((1600, 900, 3), np.uint8)
    crop = cv2.imread(str(DATA / f"header_{number}.png"))
    img[110:156, 335:565] = crop
    return img


class ContractCountTest(unittest.TestCase):
    def _run(self, img):
        with patch.object(workflows, "get_screen", return_value=(img, None, None)), \
                patch.object(metrics, "record") as record:
            self.assertTrue(workflows._step_read_metrics({"kind": "contracts"}, WF))
        return [call.args for call in record.call_args_list]

    def test_the_contract_in_progress_is_not_counted_as_completed(self):
        for number in (1, 51, 816, 988, 1127):   # 1 and 51: the box borders are inside the ROI
            with self.subTest(number=number):
                self.assertEqual(self._run(page(number)), [("contracts_completed", number - 1)])

    def test_another_page_or_no_frame_records_nothing(self):
        self.assertEqual(self._run(np.zeros((1600, 900, 3), np.uint8)), [])
        self.assertEqual(self._run(None), [])

    def test_an_unread_digit_rejects_the_whole_number(self):
        for text in ("Contract 98?", "Contract ?88", "Contract 9?8", "? Contract 98?", "Contract", "Contract ?", ""):
            with self.subTest(text=text), patch("core.mono_text.read_line", return_value=(text, 0.0)):
                self.assertIsNone(workflows._contracts_completed(page(988)))

    def test_contracts_buy_reads_after_complete_and_before_buying(self):
        steps = cw._DEFAULT_WORKFLOWS["contracts_buy"]["steps"]
        reads = [i for i, st in enumerate(steps) if st.get("kind") == "contracts"]
        self.assertEqual(len(reads), 1)
        self.assertEqual(steps[reads[0]]["type"], "read_metrics")
        self.assertIn("contracts/complete_tpl", steps[reads[0] - 1]["template"])
        self.assertIn("contracts/buy_1_tpl", steps[reads[0] + 1]["template"])


if __name__ == "__main__":
    unittest.main()
