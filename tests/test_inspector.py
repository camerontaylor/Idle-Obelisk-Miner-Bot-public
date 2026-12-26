"""Recognition inspector: find_template_detail and the /api/inspector endpoints."""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import vision  # noqa: E402


def textured(h, w, seed):
    return np.random.RandomState(seed).randint(0, 256, (h, w), dtype=np.uint8)


def scene_with_two_copies():
    """200x300 noise scene with a 20x20 patch pasted at (40,30) exactly and (200,120) dimmed."""
    scene = textured(200, 300, 1)
    patch = textured(20, 20, 2)
    scene[30:50, 40:60] = patch
    noisy = np.clip(patch.astype(int) + np.random.RandomState(3).randint(-60, 60, patch.shape), 0, 255)
    scene[120:140, 200:220] = noisy.astype(np.uint8)
    return scene, patch


class FindTemplateDetail(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scene, patch = scene_with_two_copies()
        self.tpl = str(Path(self.tmp.name) / "tpl.png")
        cv2.imwrite(self.tpl, patch)

    def test_best_second_and_roi(self):
        d = vision.find_template_detail(self.scene, self.tpl, threshold=0.9)
        self.assertTrue(d["found"])
        self.assertAlmostEqual(d["score"], 1.0, places=3)
        self.assertEqual((d["best"]["x"], d["best"]["y"], d["best"]["w"], d["best"]["h"]), (40, 30, 20, 20))
        self.assertEqual((d["best"]["cx"], d["best"]["cy"]), (50, 40))
        self.assertEqual(d["roi"], [0, 0, 300, 200])
        self.assertEqual(d["image_size"], [300, 200])
        self.assertEqual(d["template_size"], [20, 20])
        second = d["second"]
        self.assertEqual((second["x"], second["y"]), (200, 120))
        self.assertLess(second["score"], d["score"])

    def test_places_lists_every_match_best_first_without_overlap(self):
        scene = self.scene.copy()
        scene[120:140, 60:80] = scene[30:50, 40:60]
        d = vision.find_template_detail(scene, self.tpl, threshold=0.99)
        self.assertEqual(sorted((p["x"], p["y"]) for p in d["places"]), [(40, 30), (60, 120)])
        self.assertEqual(d["places"][0], d["best"])
        # Smooth pictures also match a pixel beside the place: still one entry each.
        noise = np.random.default_rng(4).integers(0, 256, (24, 24), dtype=np.uint8)
        smooth = cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 4), None, 0, 255, cv2.NORM_MINMAX)
        plain = np.zeros((200, 300), np.uint8)
        for x, y in ((10, 10), (100, 60), (200, 150)):
            plain[y:y + 24, x:x + 24] = smooth
        d = vision.find_template_detail(plain, smooth, threshold=0.8)
        self.assertEqual(sorted((p["x"], p["y"]) for p in d["places"]),
                         [(10, 10), (100, 60), (200, 150)])
        # `places_from` lists weaker places too, without calling them found.
        dim = plain.copy()
        dim[150:174, 200:224] = cv2.addWeighted(smooth, 0.7, noise, 0.3, 0)
        for kwargs, count in (({}, 2), ({"places_from": 0.5}, 3)):
            d = vision.find_template_detail(dim, smooth, threshold=0.99, **kwargs)
            self.assertEqual((d["found"], len(d["places"])), (True, count))
        # Nothing at the threshold, nothing in the list, though there is a best.
        d = vision.find_template_detail(scene, self.tpl, roi=(150, 100, 300, 200), threshold=0.99)
        self.assertEqual((d["places"], d["found"]), ([], False))

    def test_second_candidate_is_outside_best_footprint(self):
        d = vision.find_template_detail(self.scene, self.tpl)
        b, s = d["best"], d["second"]
        overlap = abs(b["x"] - s["x"]) < 20 and abs(b["y"] - s["y"]) < 20
        self.assertFalse(overlap)

    def test_roi_restricts_search_and_offsets_coordinates(self):
        d = vision.find_template_detail(self.scene, self.tpl, roi=(150, 100, 300, 200), threshold=0.99)
        self.assertEqual(d["roi"], [150, 100, 300, 200])
        self.assertEqual((d["best"]["x"], d["best"]["y"]), (200, 120))
        self.assertFalse(d["found"])

    def test_agrees_with_find_template(self):
        old = vision.find_template(self.scene, self.tpl, roi=(0, 0, 150, 100))
        new = vision.find_template_detail(self.scene, self.tpl, roi=(0, 0, 150, 100))
        self.assertEqual((old["x"], old["y"]), (new["best"]["x"], new["best"]["y"]))
        self.assertAlmostEqual(old["score"], new["score"], places=6)

    def test_failure_reasons(self):
        self.assertEqual(vision.find_template_detail(None, self.tpl)["reason"], "no_image")
        self.assertEqual(vision.find_template_detail(self.scene, self.tpl + ".none")["reason"], "template_missing")
        self.assertEqual(vision.find_template_detail(self.scene, self.tpl, roi=(0, 0, 10, 10))["reason"],
                         "roi_too_small")
        self.assertEqual(vision.find_template_detail(self.scene, self.tpl, roi=(500, 500, 600, 600))["reason"],
                         "roi_too_small")

    def test_annotate_returns_copy_with_marks(self):
        bgr = cv2.cvtColor(self.scene, cv2.COLOR_GRAY2BGR)
        before = bgr.copy()
        d = vision.find_template_detail(self.scene, self.tpl)
        out = vision.annotate_detail(bgr, d)
        self.assertTrue((bgr == before).all())
        self.assertFalse((out == bgr).all())


def png_bytes(gray):
    return cv2.imencode(".png", gray)[1].tobytes()


class InspectorEndpoints(unittest.TestCase):
    def setUp(self):
        from flask import Flask
        from web import inspector_api, security
        self.api = inspector_api
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "sub").mkdir()
        scene, patch = scene_with_two_copies()
        self.scene = scene
        cv2.imwrite(str(self.root / "sub" / "tpl.png"), patch)
        (self.root / "notes.txt").write_text("x")
        patcher = mock.patch.object(vision, "IMG_DIR", str(self.root))
        patcher.start()
        self.addCleanup(patcher.stop)
        app = Flask(__name__)
        app.before_request(security.enforce_dashboard_access_policy)
        app.register_blueprint(inspector_api.inspector_bp)
        self.client = app.test_client()
        self.local = {"REMOTE_ADDR": "127.0.0.1"}

    def post(self, form, env=None):
        return self.client.post("/api/inspector/run", data=form, content_type="multipart/form-data",
                                headers={"Origin": "http://localhost"}, environ_overrides=env or self.local)

    def upload(self, **extra):
        form = {"template": "sub/tpl.png", "source": "upload",
                "file": (io.BytesIO(png_bytes(self.scene)), "s.png")}
        form.update(extra)
        return self.post(form)

    def test_template_list_only_images(self):
        resp = self.client.get("/api/inspector/templates", environ_overrides=self.local)
        self.assertEqual(resp.get_json(), ["sub/tpl.png"])

    def test_upload_run_returns_detail_and_annotated_png(self):
        resp = self.upload(threshold="0.9", roi="0,0,300,200")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["detail"]["found"])
        self.assertEqual((body["detail"]["best"]["x"], body["detail"]["best"]["y"]), (40, 30))
        self.assertTrue(body["image"].startswith("data:image/png;base64,"))

    def test_cached_screenshot_is_used_without_capture(self):
        with mock.patch("core.screen_cache.latest_cached_png",
                        return_value=(png_bytes(self.scene), "game_scr.png")) as cached:
            resp = self.post({"template": "sub/tpl.png", "source": "cache"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["source"], "game_scr.png")
        cached.assert_called_once()

    def test_no_cached_screenshot_is_404(self):
        with mock.patch("core.screen_cache.latest_cached_png", return_value=(None, None)):
            self.assertEqual(self.post({"template": "sub/tpl.png"}).status_code, 404)

    def test_path_traversal_and_bad_templates_rejected(self):
        for bad in ["../x.png", "/etc/passwd", "sub/../../x.png", "C:\\x.png", "notes.txt", "sub\\..\\..\\x.png", ""]:
            self.assertEqual(self.upload(template=bad).status_code, 400, bad)
        self.assertEqual(self.upload(template="sub/missing.png").status_code, 404)

    def test_symlink_escape_rejected(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        cv2.imwrite(str(outside / "o.png"), textured(20, 20, 9))
        (self.root / "link.png").symlink_to(outside / "o.png")
        self.assertEqual(self.upload(template="link.png").status_code, 400)

    def test_bad_roi_and_threshold(self):
        for roi in ["1,2,3", "a,b,c,d", "10,10,5,5", "1,2,3,4,5"]:
            self.assertEqual(self.upload(roi=roi).status_code, 400, roi)
        for thr in ["x", "1.5", "-0.1", "nan"]:
            self.assertEqual(self.upload(threshold=thr).status_code, 400, thr)

    def test_bad_uploads(self):
        base = {"template": "sub/tpl.png", "source": "upload"}
        self.assertEqual(self.post(dict(base)).status_code, 400)
        self.assertEqual(self.post({**base, "file": (io.BytesIO(b"not a png"), "x.png")}).status_code, 400)
        header_only = b"\x89PNG\r\n\x1a\n" + b"junk"
        self.assertEqual(self.post({**base, "file": (io.BytesIO(header_only), "x.png")}).status_code, 400)
        with mock.patch.object(self.api, "MAX_UPLOAD_BYTES", 100):
            self.assertEqual(self.upload().status_code, 400)
        self.assertEqual(self.post({**base, "source": "adb"}).status_code, 400)

    def test_access_policy_applies(self):
        foreign = {"REMOTE_ADDR": "8.8.8.8"}
        self.assertEqual(self.client.get("/api/inspector/templates", environ_overrides=foreign).status_code, 403)
        self.assertEqual(self.post({"template": "sub/tpl.png"}, env=foreign).status_code, 403)
        cross = self.client.post("/api/inspector/run", data={"template": "sub/tpl.png"},
                                 headers={"Origin": "http://evil.example"}, environ_overrides=self.local)
        self.assertEqual(cross.status_code, 403)
        originless = self.client.post("/api/inspector/run", data={"template": "sub/tpl.png"},
                                      environ_overrides=self.local)
        self.assertEqual(originless.status_code, 403)

    def test_oversized_or_unsized_request_rejected_before_parsing(self):
        with mock.patch.object(self.api, "MAX_REQUEST_BYTES", 200), \
                mock.patch("werkzeug.formparser.FormDataParser.parse") as parse:
            self.assertEqual(self.upload().status_code, 413)
            parse.assert_not_called()
        no_length = self.client.post("/api/inspector/run", data=b"x", headers={"Origin": "http://localhost"},
                                     environ_overrides={**self.local, "CONTENT_LENGTH": None},
                                     content_type="multipart/form-data; boundary=x")
        self.assertEqual(no_length.status_code, 413)

    def test_cache_source_respects_screenshot_visible(self):
        from config import app_state
        with mock.patch.object(app_state, "screenshot_visible", False), \
                mock.patch("core.screen_cache.latest_cached_png",
                           return_value=(png_bytes(self.scene), "game_scr.png")) as cached:
            self.assertEqual(self.post({"template": "sub/tpl.png", "source": "cache"}).status_code, 403)
            cached.assert_not_called()
            # an uploaded image is the user's own data and stays available
            self.assertEqual(self.upload().status_code, 200)

    def test_app_registers_inspector_routes(self):
        text = (ROOT / "web" / "app.py").read_text()
        self.assertIn("app.register_blueprint(inspector_bp)", text)


if __name__ == "__main__":
    unittest.main()
