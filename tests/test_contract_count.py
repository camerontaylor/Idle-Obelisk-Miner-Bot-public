"""The contracts_buy workflow records the contracts completed this run
(owner 2026-12-26). Fixtures: header crops of real Contracts pages."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config.config_workflows as cw
from features import metrics, workflows
from test_verified_taps import _Taps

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


MENU, TILE = "menu/main_menu_tpl", "menu/this_prestige/contracts_tpl"
PRESTIGE = "menu/permanent/prestige_tpl"


class PrestigeCountTest(_Taps):
    """The final count before a prestige (owner 2026-12-26), run through the
    workflow engine on a small model of the game's pages."""

    def setUp(self):
        super().setUp()
        self.page, self.taps, self.drop, self.reads = "drones", [], {}, []
        steps = cw._DEFAULT_WORKFLOWS["prestige"]["steps"]
        end = next(i for i, st in enumerate(steps) if st.get("template") == PRESTIGE)
        start = next(i for i, st in enumerate(steps) if st.get("label") == "after_exchange") + 1
        self.steps = steps[start:end + 1]        # the detour, the required menu step, the Prestige tile

        def visible(tpl):
            return {MENU: True, TILE: self.page == "menu", PRESTIGE: self.page == "menu",
                    "menu/this_prestige/contracts/auto_complete_tpl": self.page == "contracts"}[tpl]

        def find(_img, path, roi=None, threshold=0.8):
            self.last = path.replace("workflows/", "", 1).replace(".png", "")
            shown = visible(self.last)
            return {"found": shown, "score": 0.99 if shown else 0.2, "cx": 450, "cy": 1515}

        def tap(tpl, *_args):
            self.taps.append(tpl)
            if self.drop.get(tpl, 0) > 0:
                self.drop[tpl] -= 1
            elif tpl == MENU:
                self.page = "mine" if self.page == "menu" else "menu"     # an open menu toggles closed
            else:
                self.page = {TILE: "contracts", PRESTIGE: "prestige"}[tpl]
            return True

        self.w.find_template.side_effect = find
        for p in (patch.object(self.w, "_tap_sequence", side_effect=tap),
                  patch.object(self.w, "_prestige_tap_allowed", return_value=True),
                  patch.object(self.w, "_contracts_completed",
                               side_effect=lambda _img: 1047 if self.page == "contracts" else None),
                  patch.object(metrics, "record", side_effect=lambda k, v, **_kw: self.reads.append((k, v)))):
            p.start()
            self.addCleanup(p.stop)

    def run_detour(self):
        self.assertEqual(self.w._run_step_list("prestige", {"name": "Prestige"}, self.steps, 0, [True]), "ok")
        self.assertEqual(self.page, "prestige")          # whatever the detour did, the prestige goes on

    def test_the_count_is_read_and_the_prestige_page_opens(self):
        self.run_detour()
        self.assertEqual(self.reads, [("contracts_completed", 1047)])
        self.assertEqual(self.taps, [MENU, TILE, MENU, PRESTIGE])

    def test_a_dropped_contracts_tap_leaves_the_menu_open_and_still_prestiges(self):
        self.drop = {TILE: 1}
        self.run_detour()
        self.assertEqual(self.reads, [])

    def test_a_menu_that_never_opens_for_the_detour_still_prestiges(self):
        self.drop = {MENU: 6}                            # the first tap and its five retries
        self.run_detour()
        self.assertEqual(self.reads, [])

    def test_the_count_is_in_the_run_summary(self):
        from features import run_tracker
        self.assertIn("contracts_completed", run_tracker._SUMMARY_METRICS)


if __name__ == "__main__":
    unittest.main()
