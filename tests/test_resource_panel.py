"""Collected-resources panel (features/resource_panel.py): the reader on real
frames (tests/data/resource_panel: the panel band y 90-450 of 900 x 1600
frames from 2026-12-05/07/11), the parsers, the order inference, the CSV
watcher (rate limit, switch, rotation, learned icons, strategy tag), the
registry settings, and the analysis in tools/resource_rates.py."""
import csv
import importlib.util
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from config import registry, validation
from features import resource_panel as rp
from features import watchers
from tests.frame_helpers import make_frame

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data/resource_panel"


def frame(name):
    """A 900 x 1600 frame with the stored panel band at y 90-450."""
    band = cv2.imread(str(DATA / name))
    assert band is not None, name
    img = np.zeros((1600, 900, 3), np.uint8)
    img[90:90 + band.shape[0], :band.shape[1]] = band
    return img


def load_tool():
    spec = importlib.util.spec_from_file_location("resource_rates", ROOT / "tools/resource_rates.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReaderTests(unittest.TestCase):
    def rows(self, name):
        return [(r.raw, r.icon, r.kind) for r in rp.read_panel(frame(name))]

    def test_flower_floor_ores_and_a_bar(self):
        rows = rp.read_panel(frame("flower_3rows.png"))
        self.assertEqual([(r.raw, r.icon, r.kind) for r in rows], [
            ("+284e3/m 143e3", "ore_red_flower", "ore"),
            ("+65746/m 23115", "ore_green_pod", "ore"),
            ("+15.7e6/m 234e6", "bar_orange_flask", "bar")])
        self.assertEqual((rows[0].gain, rows[0].per_min, rows[0].total), (284e3, True, 143e3))
        self.assertEqual((rows[2].gain, rows[2].total), (15.7e6, 234e6))
        self.assertEqual([(r.index, r.y) for r in rows], [(0, 113), (1, 160), (2, 207)])
        self.assertEqual([r.x for r in rows], [637, 637, 625])   # right-aligned, variable width

    def test_snow_floor_ore_vein_and_zodiac_star(self):
        rows = rp.read_panel(frame("snow_ore_vein_star.png"))
        self.assertEqual([(r.raw, r.kind) for r in rows], [
            ("+614e3/m 175e3", "ore"), ("+134e3/m 38562", "ore"),
            ("+79 100e3", "vein"), ("+71.91/m 475", "star")])
        vein = rows[2]
        self.assertEqual((vein.gain, vein.per_min, vein.total, vein.icon), (79.0, False, 100e3, "vein_snowman"))
        self.assertAlmostEqual(rows[3].gain, 71.91)

    def test_grainbow_burst_rows_without_per_minute(self):
        self.assertEqual(self.rows("grainbow_5rows.png"), [
            ("+1.53e6 8.88e6", "ore_purple_cluster", "ore"), ("+658e3 3.33e6", "ore_orange_rock", "ore"),
            ("+68.2e6 3.58e9", "bar_pink", "bar"), ("+29.2e6 945e6", "bar_gold", "bar"),
            ("+11 9953", "vein_brazier", "vein")])
        self.assertFalse(any(r.per_min for r in rp.read_panel(frame("grainbow_5rows.png"))))

    def test_letter_units_of_the_older_notation(self):
        rows = rp.read_panel(frame("letter_units_5rows.png"))
        self.assertEqual([r.raw for r in rows], ["+69878/m 680k", "+74157/m 723k", "+2.90m/m 1.40b",
                                                 "+3.09m/m 1.38b", "+10 10084"])
        self.assertEqual((rows[2].gain, rows[2].total), (2.9e6, 1.4e9))
        self.assertEqual([r.kind for r in rows], ["ore", "ore", "bar", "bar", "vein"])

    def test_rows_that_show_only_a_total_are_read_in_full(self):
        # 2026-12-28: the game stopped drawing the green "+X/m" gain, and a row
        # read as unfinished learned no icon (every live row read "unknown").
        rows = rp.read_panel(frame("total_only_2rows.png"))
        self.assertEqual([r.raw for r in rows], ["- 332.8e6", "- 675.7e6"])
        self.assertEqual([r.total for r in rows], [332.8e6, 675.7e6])
        self.assertTrue(all(r.ok and not r.gain_shown and r.gain is None for r in rows))
        # a gain that is drawn but unreadable stays a "?" and an unfinished row
        with mock.patch.object(rp, "read_text", return_value=(None, "123")):
            row = rp.read_panel(frame("total_only_2rows.png"))[0]
        self.assertEqual((row.raw, row.ok, row.gain_shown), ("? 123", False, True))

    def test_a_fading_row_is_found_but_not_read(self):
        rows = rp.read_panel(frame("snow_fading_row.png"))
        self.assertEqual([r.raw for r in rows], ["+669e3/m 162e3", "+142e3/m 34950", "+1097/m 101e3", "(fading)"])
        self.assertFalse(rows[3].ok)
        self.assertTrue(all(r.ok for r in rows[:3]))

    def test_no_rows_with_a_menu_open_or_on_bad_input(self):
        self.assertEqual(rp.read_panel(frame("menu_open.png")), [])
        self.assertEqual(rp.read_panel(np.zeros((1600, 900, 3), np.uint8)), [])
        self.assertEqual(rp.read_panel(None), [])
        self.assertEqual(rp.read_panel(np.zeros((1600, 900), np.uint8)), [])     # grayscale
        self.assertEqual(rp.read_panel(np.zeros((100, 100, 3), np.uint8)), [])   # too small

    def test_never_raises(self):
        with mock.patch.object(rp, "find_boxes", side_effect=RuntimeError("boom")):
            self.assertEqual(rp.read_panel(frame("flower_3rows.png")), [])

    def test_unknown_icon_gets_a_signature_and_an_order_kind(self):
        with mock.patch.object(rp, "ICON_MATCH_MAX", -1.0):     # nothing matches the library
            rows = rp.read_panel(frame("flower_3rows.png"))
        self.assertTrue(all(r.icon.startswith("u") and not r.known_icon for r in rows))
        self.assertEqual([r.kind for r in rows], ["unknown"] * 3)
        self.assertEqual([r.raw for r in rows][0], "+284e3/m 143e3")   # the text does not depend on it

    def test_cheap_enough_for_the_star_stream_thread(self):
        import time
        img = frame("grainbow_5rows.png")
        rp.read_panel(img)
        t = time.perf_counter()
        for _ in range(10):
            rp.read_panel(img)
        self.assertLess((time.perf_counter() - t) / 10, 0.05)   # ~2-4 ms on saturn; generous for CI


class ParseTests(unittest.TestCase):
    def test_gain(self):
        self.assertEqual(rp.parse_gain("+284e3/m"), (284e3, True))
        self.assertEqual(rp.parse_gain("+12400"), (12400.0, False))
        self.assertEqual(rp.parse_gain("+18.7m/m"), (18.7e6, True))
        self.assertAlmostEqual(rp.parse_gain("+71.91/m")[0], 71.91)
        for bad in (None, "", "284e3/m", "+", "+1..2", "+12/x", "+e3"):
            self.assertIsNone(rp.parse_gain(bad), bad)

    def test_total(self):
        self.assertEqual(rp.parse_total("2.43e6"), 2.43e6)
        self.assertEqual(rp.parse_total("23115"), 23115.0)
        self.assertEqual(rp.parse_total("1.40b"), 1.4e9)
        for bad in (None, "", "+5", "1.2.3", "12/m", "."):
            self.assertIsNone(rp.parse_total(bad), bad)

    def test_infer_kinds_from_the_order(self):
        self.assertEqual(rp.infer_kinds(["ore", "unknown", "ore", "bar"]), ["ore", "ore?", "ore", "bar"])
        self.assertEqual(rp.infer_kinds(["unknown", "ore"]), ["ore?", "ore"])
        self.assertEqual(rp.infer_kinds(["vein", "star", "unknown"]), ["vein", "star", "star?"])
        self.assertEqual(rp.infer_kinds(["ore", "unknown", "bar"]), ["ore", "unknown", "bar"])
        self.assertEqual(rp.infer_kinds(["unknown"]), ["unknown"])

    def test_icon_names(self):
        self.assertEqual(rp.icon_name_kind("vein_snowman_2"), ("vein_snowman", "vein"))
        self.assertEqual(rp.icon_name_kind("bar_pink"), ("bar_pink", "bar"))
        self.assertEqual(rp.icon_name_kind("u33204x2"), ("u33204x2", "unknown"))


class LibraryTests(unittest.TestCase):
    """images/resource_panel/: the icons labelled on 2026-12-30 from the ones
    the watcher had saved itself (World 3 ores and bars, the veins from Virtual
    to Industrial, the zodiac stars)."""

    def test_industrial_floor_rows_are_named(self):
        # floor 87-90, 2026-12-30 10:47: the rows draw no gain; Industrial Veins unlocked that morning
        rows = rp.read_panel(frame("industrial_floor_5rows.png"))
        self.assertEqual([(r.icon, r.kind, r.total) for r in rows], [
            ("ore_steamstone", "ore", 11.35e9), ("ore_equinine", "ore", 3.980e9),
            ("bar_steamstone", "bar", 608.2e12), ("bar_equinine", "bar", 117.2e12),
            ("vein_industrial", "vein", 909818.0)])
        self.assertTrue(all(r.ok and r.known_icon for r in rows))

    def test_every_icon_file_has_a_kind_and_the_icon_size(self):
        files = sorted(rp.ICON_DIR.glob("*.png"))
        library = rp.load_icons()
        self.assertEqual(len(library), len(files))          # none dropped for its size
        self.assertEqual(set(library.kinds) - set(rp.KINDS), set())
        # "_<n>" is another look of the icon before it, so a resource name may
        # not end in a number of its own (Radion-73 is "radion73")
        stems = {f.stem for f in files}
        for stem in stems:
            look = re.search(r"_(\d+)$", stem)
            if look:
                self.assertLess(int(look.group(1)), 10, stem)
                self.assertIn(stem[:look.start()], stems, stem)
        for name in ("ore_cognite", "bar_telophite", "ore_dynamite", "bar_palmite", "ore_radion73", "ore_ransomite", "bar_mvpd1988",
                     "vein_industrial", "vein_jurassic", "star_hercules", "star_super"):
            self.assertIn(name, library.names)

    def test_an_icon_matches_in_the_look_the_library_does_not_have(self):
        """Each icon saved in two looks (drawn for another row offset) reads as
        itself from the other look alone."""
        library = rp.load_icons()
        crops = [c.astype(np.uint8) for c in library._crops]
        twins = 0
        for i, name in enumerate(library.names):
            if library.names.count(name) < 2:
                continue
            twins += 1
            others = rp.IconSet([(n, k, c) for j, (n, k, c) in enumerate(zip(library.names, library.kinds, crops))
                                 if j != i])
            near = others.match(crops[i])
            self.assertEqual(near[0], name)
            self.assertLess(near[2], 1.0, name)
        self.assertGreaterEqual(twins, 50)

    def test_icons_of_different_resources_do_not_match_each_other(self):
        library = rp.load_icons()
        for i, name in enumerate(library.names):
            crop = library._crops[i].astype(np.uint8)
            others = rp.IconSet([(n, k, c.astype(np.uint8)) for n, k, c
                                 in zip(library.names, library.kinds, library._crops) if n != name])
            near = others.match(crop)
            # closest pair: bar_blue and bar_runite, 21.7
            self.assertGreater(near[2], rp.ICON_MATCH_MAX, f"{name} reads as {near[0]}")


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        rp.reset()
        self.addCleanup(rp.reset)
        for p in (mock.patch.object(s, "TEMP_DIR", Path(self.tmp.name)),
                  mock.patch.object(s, "RESOURCE_PANEL_LOG", "on", create=True),
                  mock.patch.object(s, "RESOURCE_PANEL_INTERVAL_S", 1.0, create=True),
                  mock.patch.object(rp, "strategy_tag", return_value="long:holding"),
                  mock.patch.object(rp, "autofire_tag", return_value="transmuter"),
                  mock.patch("features.detect_floor.known_floor", return_value=59),
                  mock.patch.object(state, "currency_panel", None),
                  mock.patch.object(state, "currency_panel_value_ts", {}),
                  mock.patch("core.file_logger.bot_log")):
            p.start()
            self.addCleanup(p.stop)
        self.path = Path(self.tmp.name) / rp.CSV_NAME

    def lines(self):
        with open(self.path, newline="") as fh:
            return list(csv.DictReader(fh))

    def test_appends_readable_rows_with_context_and_a_header(self):
        img = frame("snow_fading_row.png")
        self.assertIsNone(rp.log_detect(make_frame(img, ts=1000.0)))     # never a watcher hit
        lines = self.lines()
        self.assertEqual(list(lines[0].keys()), list(rp.COLUMNS))
        self.assertEqual(len(lines), 3)                         # the fading row is left out
        first = lines[0]
        self.assertEqual((first["floor"], first["row"], first["kind"], first["icon"]), ("59", "0", "ore", "ore_dark_spike"))
        self.assertEqual((float(first["gain"]), first["per_min"], float(first["total"])), (669e3, "1", 162e3))
        self.assertEqual((first["strategy"], first["autofire"]), ("long:holding", "transmuter"))
        self.assertEqual(lines[2]["per_min"], "1")
        self.assertEqual([r.raw for r in rp.latest(max_age_s=1e12)][3], "(fading)")

    def test_an_icon_seen_on_two_frames_of_a_fast_delve_is_learned(self):
        """The rows move between floors, and a second later the icon is gone."""
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        rp.reload_templates()
        self.addCleanup(rp.reload_templates)
        with mock.patch.object(rp, "ICON_DIR", Path(empty.name)):
            img = frame("snow_ore_vein_star.png")
            moved = np.zeros_like(img)
            moved[47:] = img[:-47]                              # one row further down
            rp.log_detect(make_frame(img, ts=1000.0))
            rp.log_detect(make_frame(moved, ts=1000.43))
            rp.log_detect(make_frame(img, ts=1000.86))          # one extra read per interval
        self.assertEqual(len(list((Path(self.tmp.name) / rp.LEARN_DIR).glob("*.png"))), 4)
        self.assertEqual(len(self.lines()), 4)                  # the extra read is not logged

    def test_rate_limited_by_the_live_interval(self):
        img = frame("flower_3rows.png")
        rp.log_detect(make_frame(img, ts=1000.0))
        rp.log_detect(make_frame(img, ts=1000.5))          # too soon
        self.assertEqual(len(self.lines()), 3)
        rp.log_detect(make_frame(img, ts=1001.0))
        self.assertEqual(len(self.lines()), 6)
        with mock.patch.object(s, "RESOURCE_PANEL_INTERVAL_S", 5.0):
            rp.log_detect(make_frame(img, ts=1002.0))
            self.assertEqual(len(self.lines()), 6)
            rp.log_detect(make_frame(img, ts=1006.0))
        self.assertEqual(len(self.lines()), 9)

    def test_switched_off(self):
        with mock.patch.object(s, "RESOURCE_PANEL_LOG", "off"):
            rp.log_detect(make_frame(frame("flower_3rows.png"), ts=1000.0))
        self.assertFalse(self.path.exists())

    def test_nothing_written_without_readable_rows(self):
        rp.log_detect(make_frame(frame("menu_open.png"), ts=1000.0))
        self.assertFalse(self.path.exists())

    def test_rotation(self):
        with mock.patch.object(rp, "CSV_MAX_BYTES", 300):
            for i in range(8):
                rp.log_detect(make_frame(frame("flower_3rows.png"), ts=1000.0 + 2 * i))
        names = sorted(os.listdir(self.tmp.name))
        self.assertIn("resource_panel.csv.1", names)
        self.assertNotIn(f"resource_panel.csv.{rp.CSV_KEEP + 1}", names)
        with open(self.path) as fh:
            self.assertTrue(fh.readline().startswith("ts,time,floor"))   # a fresh file gets a header

    def test_unknown_icon_learned_after_two_reads(self):
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        rp.reload_templates()
        self.addCleanup(rp.reload_templates)
        with mock.patch.object(rp, "ICON_DIR", Path(empty.name)):
            img = frame("snow_ore_vein_star.png")
            rp.log_detect(make_frame(img, ts=1000.0))
            learn_dir = Path(self.tmp.name) / rp.LEARN_DIR
            self.assertFalse(learn_dir.exists())           # one sighting is not enough
            rp.log_detect(make_frame(img, ts=1001.0))
            learned = sorted(p.stem for p in learn_dir.glob("*.png"))
            self.assertEqual(len(learned), 4)
            rp.log_detect(make_frame(img, ts=1002.0))
            icons = [line["icon"] for line in self.lines()]
            self.assertEqual(sorted(set(icons[-4:])), learned)      # matched by the learned name
            self.assertEqual(len(list(learn_dir.glob("*.png"))), 4)  # not saved again

    def test_strategy_tag_from_transmute_hold_or_n_a(self):
        import features
        with mock.patch.dict(sys.modules, {"features.transmute_hold": None}), mock.patch.dict(features.__dict__):
            features.__dict__.pop("transmute_hold", None)
            self.assertEqual(_real_strategy_tag(), "n/a")                  # module missing
        for module, want in ((types.SimpleNamespace(status=lambda: "pulse:idle"), "pulse:idle"),
                             (types.SimpleNamespace(status=mock.Mock(side_effect=RuntimeError("x"))), "n/a")):
            with mock.patch.dict(sys.modules, {"features.transmute_hold": module}), \
                    mock.patch.object(features, "transmute_hold", module, create=True):
                self.assertEqual(_real_strategy_tag(), want)

    def test_in_the_watch_list_as_an_every_frame_watcher(self):
        from features import watch_list
        w = watch_list.get("resource_panel")
        self.assertEqual((w.every_s, w.needs_mine), (0.0, True))
        self.assertFalse(hasattr(w, "fast"))


_real_strategy_tag = rp.strategy_tag


class SettingsTests(unittest.TestCase):
    def test_registry_rows_are_live_and_validated(self):
        log, interval = registry.by_key("RESOURCE_PANEL_LOG"), registry.by_key("RESOURCE_PANEL_INTERVAL_S")
        self.assertEqual((log.section, log.default, log.choices), ("resource_panel", "on", ("off", "on")))
        self.assertEqual((interval.default, interval.min, interval.max), (1.0, 0.5, 60.0))
        self.assertIn("RESOURCE_PANEL_LOG", registry.LIVE_KEYS)
        self.assertIn("RESOURCE_PANEL_INTERVAL_S", registry.LIVE_KEYS)
        self.assertEqual(s.RESOURCE_PANEL_LOG, "on")
        validation.validate_settings({"resource_panel": {"RESOURCE_PANEL_LOG": "off", "RESOURCE_PANEL_INTERVAL_S": 2}})
        for bad in ({"RESOURCE_PANEL_LOG": "maybe"}, {"RESOURCE_PANEL_INTERVAL_S": 0.1}):
            with self.assertRaises(ValueError):
                validation.validate_settings({"resource_panel": bad})
        self.assertIn("resource_panel", registry.schema())


class DashboardSettingsTests(unittest.TestCase):
    """The rows reach the dashboard form (schema + defaults) and a patch applies at once."""

    def setUp(self):
        import json
        from flask import Flask
        from web import config_api as api
        self.json = json
        self.folder = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        (root / "config").mkdir()
        self.path = root / "config/user_settings.json"
        self.path.write_text("{}", encoding="utf-8")
        app = Flask(__name__)
        app.register_blueprint(api.config_bp)
        self.client = app.test_client()
        for target, name, value in ((api, "BASE_DIR", root), (s, "RESOURCE_PANEL_INTERVAL_S", 1.0),
                                    (s, "RESOURCE_PANEL_LOG", "on"), (api, "_push_log", lambda _t: None)):
            patcher = mock.patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_schema_defaults_and_live_patch(self):
        schema = self.client.get("/api/config/schema").get_json()["resource_panel"]
        fields = {f["key"]: f for f in schema["fields"]}
        self.assertEqual(fields["RESOURCE_PANEL_LOG"]["choices"], ["off", "on"])
        self.assertFalse(fields["RESOURCE_PANEL_INTERVAL_S"]["restart_required"])
        from web import config_api as api
        self.assertEqual(api.settings_defaults()["resource_panel"],
                         {"RESOURCE_PANEL_LOG": "on", "RESOURCE_PANEL_INTERVAL_S": 1.0, "TRANSMUTE_STATS": "off"})
        body = self.client.post("/api/config/settings/patch",
                                json={"resource_panel": {"RESOURCE_PANEL_INTERVAL_S": 3.0}}).get_json()
        self.assertEqual(body["apply"], "live")
        self.assertEqual(s.RESOURCE_PANEL_INTERVAL_S, 3.0)
        self.assertEqual(rp.interval_s(), 3.0)
        self.assertEqual(self.json.loads(self.path.read_text())["resource_panel"], {"RESOURCE_PANEL_INTERVAL_S": 3.0})


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    @staticmethod
    def rec(ts, total, gain=0.0, per_min=True, icon="bar_pink", strategy="off", floor="59"):
        return {"ts": ts, "total": total, "gain": gain, "per_min": per_min, "icon": icon,
                "strategy": strategy, "floor": floor, "kind": icon.split("_")[0], "autofire": "", "row": "0"}

    def test_stats_rise_net_shown_and_bursts(self):
        rows = [self.rec(0, 100, 5, False), self.rec(1, 120, 25, False), self.rec(2, 130, 30, False),
                self.rec(3, 160, 600, True), self.rec(4, 40, 600, True),       # spent 120
                self.rec(5, 70, 900, True),
                self.rec(60, 500, 7, False), self.rec(61, 520, 12, False)]    # after a gap: new segment, new burst
        st = self.tool.stats(rows)
        self.assertEqual(st["reads"], 8)
        self.assertAlmostEqual(st["span_min"], 6 / 60, places=3)
        self.assertAlmostEqual(st["rise_per_min"], (20 + 10 + 30 + 30 + 20) / (6 / 60))
        self.assertAlmostEqual(st["net_per_min"], (20 + 10 + 30 - 120 + 30 + 20) / (6 / 60))
        self.assertAlmostEqual(st["shown_per_min"], 700)
        self.assertEqual((st["bursts"], st["burst_sum"]), (2, 30 + 12))
        self.assertEqual(st["last_total"], 520)

    def test_summarize_by_strategy_and_windows(self):
        rows = [self.rec(t, 100 + 10 * t, strategy="off") for t in range(0, 30)] + \
               [self.rec(t, 1000 + 50 * t, strategy="long:holding") for t in range(100, 130)]
        result = self.tool.summarize(rows, by=("strategy",))
        self.assertEqual(list(result), [("long:holding", "bar_pink"), ("off", "bar_pink")])
        self.assertAlmostEqual(result[("off", "bar_pink")]["rise_per_min"], 600)
        self.assertAlmostEqual(result[("long:holding", "bar_pink")]["rise_per_min"], 3000)
        win = self.tool.windows(rows, 60.0)
        self.assertEqual([k[0] for k in win], [0.0, 60.0, 120.0])

    def test_ready_eta(self):
        rows = [self.rec(t, 1000 + 100 * t) for t in range(0, 61)]     # 6000/min, ends at 7000
        eta = self.tool.ready_eta(rows, "bar_pink", 13000)
        self.assertAlmostEqual(eta["rate_per_min"], 6000)
        self.assertAlmostEqual(eta["minutes"], 1.0)
        self.assertEqual(self.tool.ready_eta(rows, "bar_pink", 5000)["minutes"], 0.0)
        self.assertIsNone(self.tool.ready_eta(rows, "bar_gold", 1))
        flat = [self.rec(t, 50) for t in range(5)]
        self.assertIsNone(self.tool.ready_eta(flat, "bar_pink", 100)["minutes"])

    def test_round_trip_through_the_watcher_csv(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, rp.CSV_NAME)
        rows = rp.read_panel(frame("flower_3rows.png"))
        for i in range(3):
            rp.append_csv(rp.csv_rows(rows, 1000.0 + i, 12, "off", "transmuter"), path)
        loaded = self.tool.load(self.tool.default_paths(path))
        self.assertEqual(len(loaded), 9)
        self.assertEqual((loaded[0]["icon"], loaded[0]["gain"], loaded[0]["per_min"]), ("ore_red_flower", 284e3, True))
        result = self.tool.summarize(loaded, by=("floor", "autofire"))
        self.assertEqual(result[("12", "transmuter", "bar_orange_flask")]["reads"], 3)
        with mock.patch("sys.stdout"):
            self.assertEqual(self.tool.main(["--csv", path, "--by", "strategy"]), 0)
            self.assertEqual(self.tool.main(["--csv", path, "--ready", "bar_orange_flask=1e9"]), 0)
            self.assertEqual(self.tool.main(["--csv", os.path.join(tmp.name, "missing.csv")]), 1)


if __name__ == "__main__":
    unittest.main()


class TotalOnlyRowsTest(unittest.TestCase):
    """2026-12-12: the panel showed bare totals from 13:27; the log must keep them."""

    def test_total_only_rows_are_logged_and_counted(self):
        import tempfile, os
        from features.resource_panel import Row, csv_rows, append_csv
        from tools import resource_rates
        rows = [Row(index=0, y=113, x=740, gain=None, per_min=False, total=float(t), raw=str(t), icon="ore_x", kind="ore")
                for t in (32034,)]
        recs = csv_rows(rows, 1000.0, 2, "pulse:tapping", "plenty")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0][6], "")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p.csv")
            append_csv(recs, path)
            later = [Row(index=0, y=113, x=740, gain=None, per_min=False, total=32534.0, raw="32534", icon="ore_x", kind="ore")]
            append_csv(csv_rows(later, 1006.0, 2, "pulse:tapping", "plenty"), path)
            loaded = resource_rates.load([path])
            self.assertEqual([r["gain"] for r in loaded], [None, None])
            st = resource_rates.stats(loaded)
            self.assertEqual(st["rise_per_min"] if isinstance(st, dict) else st.rise_per_min, 5000.0)
