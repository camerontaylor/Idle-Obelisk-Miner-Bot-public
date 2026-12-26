"""A lock-free question about a capture already on disk.

`probe` reads text out of a capture, or asks whether a rectangle is unique in
it, without taking the action lock and without touching the game. The capture
must be named in a job result: nothing outside that job's folder is read,
whatever the reference looks like. The rules are in docs/AGENT_JOBS_V2.md
section 4.3.
"""
import base64
import contextlib
import threading
from pathlib import Path

import cv2

from core import mono_text, vision
from features import agent_jobs

LOCK_WAIT_S = 5.0
_lock = threading.Lock()
READ_MAX_WIDTH = 900
READ_MAX_AREA = 300000
READ_MIN = (8, 8)


class NotFound(ValueError):
    """No such job, no such capture, or a listed file that is not there."""


class Busy(Exception):
    """Another probe still holds the module lock after the wait."""


@contextlib.contextmanager
def _guard():
    if not _lock.acquire(timeout=LOCK_WAIT_S):
        raise Busy(f"another probe is still running (waited {LOCK_WAIT_S:g}s)")
    try:
        yield
    finally:
        _lock.release()


def _split_ref(ref):
    if not isinstance(ref, str):
        raise ValueError(f"capture: expected \"<job id>/<name>\", got {ref!r}")
    text = ref.strip()
    job_id, sep, name = text.partition("/")
    if not sep or not job_id or not name:
        raise ValueError("capture: expected \"<job id>/<name>\"")
    if not agent_jobs.ID_RE.fullmatch(job_id):
        raise ValueError(f"capture: '{job_id}' is not a job id; expected \"<job id>/<name>\"")
    if "/" in name or "\\" in name or name in (".", "..") or "\x00" in name:
        raise ValueError(f"capture: '{name}' must be a file name, not a path")
    return job_id, name


def _file_name(capture):
    return Path(str(capture.get("path") or "")).name


def _in_folder(job_id, path):
    folder = agent_jobs._job_dir(job_id)
    try:
        if path.parent != folder and path.parent != folder.resolve():
            return False
        return path.resolve().parent == folder.resolve()
    except OSError:
        return False


def _locate(ref):
    """(path, image, capture name) for one capture the job result lists."""
    job_id, name = _split_ref(ref)
    data = agent_jobs.result(job_id)
    if not data:
        raise NotFound(f"no job '{job_id}'")
    captures = data.get("captures", [])
    by_file = [c for c in captures
               if _file_name(c) == name and _in_folder(job_id, Path(str(c.get("path") or "")))]
    if len(by_file) > 1:
        files = ", ".join(sorted(_file_name(c) for c in by_file))
        raise ValueError(f"capture: '{name}' matches more than one file ({files})")
    if len(by_file) == 1:
        capture = by_file[0]
    else:
        by_name = [c for c in captures
                   if c.get("name") == name
                   and _in_folder(job_id, Path(str(c.get("path") or "")))]
        if len(by_name) > 1:
            files = ", ".join(sorted(_file_name(c) for c in by_name))
            raise ValueError(f"capture: '{name}' matches more than one capture "
                             f"({files}); use the file name instead")
        if not by_name:
            raise NotFound(f"job '{job_id}' has no capture '{name}'")
        capture = by_name[0]
    path = Path(str(capture.get("path") or ""))
    if not _in_folder(job_id, path):
        raise NotFound(f"capture '{name}' is outside job '{job_id}'")
    if not path.is_file():
        raise NotFound(f"capture file '{path.name}' of job '{job_id}' is missing")
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f"capture file '{path.name}' is not a readable image")
    return path, img, str(capture.get("name") or path.stem)


def load(ref):
    """(path, image) of a capture named in its job's result.

    ref is "<job id>/<capture name>" or "<job id>/<file name>"; a bare name
    matching more than one capture is refused, listing the file names.
    """
    with _guard():
        path, img, _capture = _locate(ref)
        return path, img


def _read_rect(value, field="rect"):
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
        raise ValueError(f"{field}: expected four whole numbers [x1, y1, x2, y2]")
    x1, y1, x2, y2 = (int(v) for v in value)
    width, height = x2 - x1, y2 - y1
    if width < READ_MIN[0] or height < READ_MIN[1]:
        raise ValueError(f"{field}: at least {READ_MIN[0]}x{READ_MIN[1]} px, got {width}x{height}")
    if width > READ_MAX_WIDTH:
        raise ValueError(f"{field}: at most {READ_MAX_WIDTH} px wide, got {width}")
    if width * height > READ_MAX_AREA:
        raise ValueError(f"{field}: at most {READ_MAX_AREA} px in area, got {width * height}")
    if x1 < 0 or y1 < 0 or x2 > 900 or y2 > 1600:
        raise ValueError(f"{field}: outside the 900x1600 screen")
    return [x1, y1, x2, y2]


def _check_in_image(rect, img, name):
    height, width = img.shape[:2]
    if rect[2] > width or rect[3] > height:
        raise ValueError(f"rect: outside capture '{name}' ({width}x{height})")


def _crop_png(img, rect):
    from core.screen_cache import encode_png_srgb
    x1, y1, x2, y2 = rect
    return base64.b64encode(encode_png_srgb(img[y1:y2, x1:x2])).decode("ascii")


def read(ref, rect, font="auto"):
    """Read the text in rect of a capture, snapping to the dark label boxes.

    Returns the probe result: op, capture, file, rect, read (mono_text.read_text)
    and crop_png (base64 PNG of the rect).
    """
    with _guard():
        path, img, capture = _locate(ref)
        roi = _read_rect(rect, "rect")
        _check_in_image(roi, img, path.name)
        return {"op": "read", "capture": capture, "file": path.name, "rect": roi,
                "read": mono_text.read_text(img, roi, font=font),
                "crop_png": _crop_png(img, roi)}


def find(ref, rect):
    """Where rect of a capture matches best in the same capture, and second.

    Only a 900x1600 frame is a find source. Returns op, capture, file, rect,
    best, second, margin (best score - second score, or the best score when
    there is no second place), unique_margin and crop_png.
    """
    with _guard():
        path, img, capture = _locate(ref)
        height, width = img.shape[:2]
        if (width, height) != (900, 1600):
            raise ValueError(f"capture '{path.name}' is {width}x{height}, not 900x1600; "
                             "find needs a full frame")
        roi = agent_jobs._rect(rect, "rect")
        x1, y1, x2, y2 = roi
        detail = vision.find_template_detail(img, img[y1:y2, x1:x2])
        best, second = detail.get("best"), detail.get("second")
        best_score = best["score"] if best else 0.0
        second_score = second["score"] if second else 0.0
        return {"op": "find", "capture": capture, "file": path.name, "rect": roi,
                "best": best, "second": second,
                "margin": best_score - second_score if best else 0.0,
                "unique_margin": agent_jobs.SEEN_UNIQUE_MARGIN,
                "crop_png": _crop_png(img, roi)}
