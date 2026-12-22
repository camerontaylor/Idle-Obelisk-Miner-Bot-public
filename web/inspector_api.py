"""Recognition inspector endpoints (read-only, no device access).

The inspector matches one template from ./images against the newest screenshot
the bot already cached, or against an uploaded PNG. It never captures a frame.
Every route lives under /api/ so the application's origin/LAN policy applies
(web.security.enforce_dashboard_access_policy runs for all /api/* requests).
"""
import base64
import re
from pathlib import Path

import cv2
import numpy as np
from flask import Blueprint, jsonify, request

from config.validation import relative_path

inspector_bp = Blueprint("inspector_api", __name__)

TEMPLATE_SUFFIXES = (".png", ".jpg", ".bmp")
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + 1024 * 1024
MAX_PIXELS = 4000 * 4000
MAX_TEMPLATES = 5000
_ROI_RE = re.compile(r"^\s*(-?\d+)\s*[, ]\s*(-?\d+)\s*[, ]\s*(-?\d+)\s*[, ]\s*(-?\d+)\s*$")


def _image_root() -> Path:
    from core import vision
    return Path(vision.IMG_DIR).resolve()


def resolve_template(rel: str) -> Path:
    """Validate a template path given relative to images/; raise ValueError if unsafe."""
    relative_path(rel, "template")
    if not rel.lower().endswith(TEMPLATE_SUFFIXES):
        raise ValueError("template: expected a .png, .jpg or .bmp file")
    root = _image_root()
    full = (root / rel.replace("\\", "/")).resolve()
    if root not in full.parents:
        raise ValueError("template: path escapes the image directory")
    if not full.is_file():
        raise FileNotFoundError(rel)
    return full


def parse_roi(value):
    """'x1,y1,x2,y2' (or a 4-list) -> tuple, or None when empty."""
    if value is None or value == "" or value == []:
        return None
    if isinstance(value, (list, tuple)):
        if len(value) != 4 or not all(isinstance(v, int) and not isinstance(v, bool) for v in value):
            raise ValueError("roi: expected four integers x1,y1,x2,y2")
        parts = list(value)
    else:
        match = _ROI_RE.match(str(value))
        if not match:
            raise ValueError("roi: expected four integers x1,y1,x2,y2")
        parts = [int(g) for g in match.groups()]
    x1, y1, x2, y2 = parts
    if x2 <= x1 or y2 <= y1:
        raise ValueError("roi: x2/y2 must be greater than x1/y1")
    return tuple(parts)


def parse_threshold(value):
    if value is None or value == "":
        return 0.8
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("threshold: expected a number between 0 and 1")
    if not 0.0 <= number <= 1.0:
        raise ValueError("threshold: expected a number between 0 and 1")
    return number


def decode_png(data: bytes):
    """Decode an uploaded/cached PNG to BGR, rejecting non-PNG, huge or broken data."""
    if not data or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("image: expected a PNG file")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("image: file too large")
    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("image: cannot decode PNG")
    if img.shape[0] * img.shape[1] > MAX_PIXELS:
        raise ValueError("image: dimensions too large")
    return img


@inspector_bp.get("/api/inspector/templates")
def inspector_templates():
    """Template files under images/ (relative posix paths, with extension)."""
    root = _image_root()
    out = []
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix.lower() in TEMPLATE_SUFFIXES:
                out.append(path.relative_to(root).as_posix())
                if len(out) >= MAX_TEMPLATES:
                    break
    return jsonify(out)


@inspector_bp.post("/api/inspector/run")
def inspector_run():
    """Multipart form: template, roi?, threshold?, source=cache|upload, file? (PNG)."""
    length = request.content_length
    if length is None or length > MAX_REQUEST_BYTES:
        # Reject before touching request.form/files: Werkzeug would spool the whole body first.
        return jsonify({"ok": False, "error": "request too large or missing Content-Length"}), 413
    try:
        from core import vision
        from config import app_state
        template = resolve_template(request.form.get("template", ""))
        roi = parse_roi(request.form.get("roi"))
        threshold = parse_threshold(request.form.get("threshold"))
        source = request.form.get("source", "cache")
        if source == "upload":
            upload = request.files.get("file")
            if upload is None:
                raise ValueError("image: no file uploaded")
            data = upload.stream.read(MAX_UPLOAD_BYTES + 1)
            filename = "upload"
        elif source == "cache":
            if not getattr(app_state, "screenshot_visible", True):
                return jsonify({"ok": False, "error": "screenshot viewer is hidden (startup_defaults.screenshot_visible)"}), 403
            from config import settings as s
            from core.screen_cache import latest_cached_png
            allowed = getattr(s, "SCREENSHOT_VIEWER_FILES", ["star_stream_scr.png", "wf_scr.png"])
            data, filename = latest_cached_png(allowed)
            if data is None:
                return jsonify({"ok": False, "error": "no cached screenshot"}), 404
        else:
            raise ValueError("source: expected cache or upload")
        img = decode_png(data)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        detail = vision.find_template_detail(gray, str(template), roi=roi, threshold=threshold)
        ok, png = cv2.imencode(".png", vision.annotate_detail(img, detail))
        if not ok:
            raise ValueError("image: cannot encode result")
        return jsonify({"ok": True, "source": filename, "template": request.form.get("template"),
                        "detail": detail,
                        "image": "data:image/png;base64," + base64.b64encode(png.tobytes()).decode("ascii")})
    except FileNotFoundError:
        return jsonify({"ok": False, "error": "template not found"}), 404
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
