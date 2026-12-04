"""Incident viewer API: listing, detail, frame serving and path confinement."""
import io
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import config.app_state as state
from web import incidents_api

FIXTURE = Path(__file__).parent / "data" / "incidents"
BUNDLE = "20261205_003227702_auto_wf_demo_step2_click_template"


class IncidentApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "incidents")
        shutil.copytree(FIXTURE, self.root)
        patcher = patch.object(incidents_api, "incidents_root", lambda: self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        vis = patch.object(state, "screenshot_visible", True)
        vis.start()
        self.addCleanup(vis.stop)
        app = Flask(__name__)
        app.register_blueprint(incidents_api.incidents_bp)
        self.client = app.test_client()
        self.frame = sorted(os.listdir(os.path.join(self.root, BUNDLE, "frames")))[0]

    def test_listing_newest_first_with_counts(self):
        shutil.copytree(os.path.join(self.root, BUNDLE), os.path.join(self.root, "20261206_000000000_manual"))
        os.makedirs(os.path.join(self.root, "20261207_000000000_x.part"))   # in-progress: skipped
        os.makedirs(os.path.join(self.root, "notabundle"))
        bundles = self.client.get("/api/incidents").get_json()["bundles"]
        self.assertEqual([b["name"] for b in bundles], ["20261206_000000000_manual", BUNDLE])
        b = bundles[1]
        self.assertEqual((b["frames"], b["auto"], b["time"]), (6, True, "2026-12-05 00:32:27"))
        self.assertEqual(b["reason"], "wf_demo_step2_click_template")
        self.assertGreater(b["bytes"], 1000)

    def test_missing_root_lists_empty(self):
        shutil.rmtree(self.root)
        self.assertEqual(self.client.get("/api/incidents").get_json(), {"bundles": []})

    def test_detail(self):
        d = self.client.get(f"/api/incidents/{BUNDLE}").get_json()
        self.assertEqual(len(d["manifest"]["frames"]), 6)
        self.assertTrue(d["manifest"]["frames"][0]["name"].endswith(".png"))
        self.assertEqual(len(d["inputs"]), 25)
        self.assertTrue(all("msg" in r for r in d["log"]))
        self.assertTrue(d["frames_visible"])

    def test_frame_served_and_hidden_when_screenshots_off(self):
        r = self.client.get(f"/api/incidents/{BUNDLE}/frames/{self.frame}")
        self.assertEqual((r.status_code, r.mimetype), (200, "image/png"))
        r.close()
        with patch.object(state, "screenshot_visible", False):
            self.assertEqual(self.client.get(f"/api/incidents/{BUNDLE}/frames/{self.frame}").status_code, 403)
            names = zipfile.ZipFile(io.BytesIO(self.client.get(f"/api/incidents/{BUNDLE}/zip").data)).namelist()
            self.assertFalse(any(n.startswith("frames/") for n in names))

    def test_invalid_names_rejected(self):
        for name in ("..", "%2e%2e", "20261205_003227702_a%2f..%2f..%2fx", "x", "20261205_003227702_a b"):
            self.assertEqual(self.client.get(f"/api/incidents/{name}").status_code, 404, name)
        for frame in ("..%2f..%2fmanifest.json", "manifest.json", "0000_000000000_a.png.bak", "0000_000000000_..png"):
            self.assertEqual(self.client.get(f"/api/incidents/{BUNDLE}/frames/{frame}").status_code, 404, frame)
        self.assertEqual(self.client.get(f"/api/incidents/{BUNDLE}/frames/9999_000000000_nope.png").status_code, 404)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unavailable")
    def test_symlinks_refused(self):
        secret = os.path.join(self.tmp, "secret")
        os.makedirs(os.path.join(secret, "frames"))
        Path(secret, "manifest.json").write_text('{"reason":"leak"}')
        Path(secret, "frames", self.frame).write_bytes(b"leak")
        os.symlink(secret, os.path.join(self.root, "20261208_000000000_link"))
        self.assertEqual(self.client.get("/api/incidents/20261208_000000000_link").status_code, 404)
        self.assertNotIn("20261208_000000000_link",
                         [b["name"] for b in self.client.get("/api/incidents").get_json()["bundles"]])
        # a symlinked frame inside a real bundle
        link = os.path.join(self.root, BUNDLE, "frames", "0999_000000000_link.png")
        os.symlink(os.path.join(secret, "frames", self.frame), link)
        self.assertEqual(self.client.get(f"/api/incidents/{BUNDLE}/frames/0999_000000000_link.png").status_code, 404)
        # a symlinked frames directory
        shutil.rmtree(os.path.join(self.root, BUNDLE, "frames"))
        os.symlink(os.path.join(secret, "frames"), os.path.join(self.root, BUNDLE, "frames"))
        self.assertEqual(self.client.get(f"/api/incidents/{BUNDLE}/frames/{self.frame}").status_code, 404)
        # a symlinked incidents root
        real = os.path.join(self.tmp, "real")
        os.rename(self.root, real)
        os.symlink(real, self.root)
        self.assertEqual(self.client.get("/api/incidents").get_json(), {"bundles": []})

    def test_zip_roundtrip_and_cap(self):
        r = self.client.get(f"/api/incidents/{BUNDLE}/zip")
        self.assertEqual(r.mimetype, "application/zip")
        self.assertIn(f"{BUNDLE}.zip", r.headers["Content-Disposition"])
        zf = zipfile.ZipFile(io.BytesIO(r.data))
        self.assertIsNone(zf.testzip())
        self.assertIn("manifest.json", zf.namelist())
        self.assertEqual(len([n for n in zf.namelist() if n.startswith("frames/")]), 6)
        with patch.object(incidents_api, "MAX_ZIP_BYTES", 10):
            self.assertEqual(self.client.get(f"/api/incidents/{BUNDLE}/zip").status_code, 413)


if __name__ == "__main__":
    unittest.main()
