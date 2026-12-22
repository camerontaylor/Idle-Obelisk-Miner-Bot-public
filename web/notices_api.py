"""Notice inbox endpoints; all requests use the application's access policy."""
from flask import Blueprint, jsonify, send_file
from io import BytesIO

from config import settings as s
from core.notice_archive import NoticeArchive

notices_bp = Blueprint("notices_api", __name__)
# Share one archive lock between the worker and API without importing workers.
archive = NoticeArchive(s.TEMP_DIR / "notices")


@notices_bp.get("/api/notices")
def list_notices():
    try:
        entries, unreadable = archive.snapshot()
        return jsonify({"entries": entries, "unreadable": unreadable})
    except (OSError, ValueError, KeyError) as exc:
        return jsonify({"error": f"Cannot read notice archive: {exc}"}), 503


@notices_bp.get("/api/notices/<identifier>/image")
def notice_image(identifier):
    try:
        return send_file(BytesIO(archive.read(identifier)), mimetype="image/png", max_age=0)
    except ValueError:
        return jsonify({"error": "Invalid notice ID"}), 400
    except FileNotFoundError:
        return jsonify({"error": "Notice no longer exists"}), 404
    except OSError:
        return jsonify({"error": "Cannot read notice image"}), 503


@notices_bp.delete("/api/notices/<identifier>")
def delete_notice(identifier):
    try:
        archive.delete(identifier)
        return jsonify({"ok": True})
    except ValueError:
        return jsonify({"error": "Invalid notice ID"}), 400
    except OSError:
        return jsonify({"error": "Cannot delete notice image"}), 503


@notices_bp.post("/api/notices/test")
def test_detection():
    # Read the frame loop's newest frame; never capture, dismiss or archive.
    from core import frames
    from core.notice_detection import detect_notice
    try:
        frame = frames.latest(max_age=s.NOTICES_SCREEN_REUSE_AGE_S)
        if frame is None or frame.img is None:
            return jsonify({"error": "Notice test screenshot unavailable; waiting for a frame"}), 503
        image = frame.img
        return jsonify(detect_notice(image, s.NOTICES_DETECT_ROI, s.BASE_DIR / "images",
                                     s.NOTICES_TEMPLATE_GLOB, s.NOTICES_MATCH_THRESHOLD))
    except (OSError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 503
