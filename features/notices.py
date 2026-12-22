# features/notices.py - Detect, archive and dismiss game notices
"""Save each visible notice before its single dismiss tap.

The Notices workflow owns timing, its Auto switch and the action lock. The
`notice_visible` watcher calls `check(frame)` on the shared frame; when it
reports a notice, the workflow's `dismiss_notices` step calls
`dismiss(cancelled, log)`. That action captures fresh workflow frames, saves
the notice image before tapping, and rechecks on a fresh frame after the
animation delay. It never waits for or takes the lock itself: the step's
`workflows.take_lock()` call acquires it before the archive marks an attempt,
and the engine's first-tap hook keeps the lock through the tap.
"""
from pathlib import Path
import time

import config.app_state as state
import config.settings as s
from core.notice_archive import NoticeArchive
from core.notice_detection import detect_notice
from core.screen_cache import get_screen
from core.tapper import tap
from core.file_logger import bot_log

archive = NoticeArchive(s.TEMP_DIR / "notices")


def _log(msg: str, log=None):
    if log is not None:
        log(msg)
    else:
        bot_log(msg, getattr(s, "NOTICES_LOG_LEVEL", "FULL"))


def _image():
    """Fresh workflow screenshot; no stale fallback."""
    slot = getattr(s, "WORKFLOWS_OWN_SCREEN_SLOT", "wf_scr")
    image, _, _ = get_screen(slot, max_age=0, force=True, color=True)
    if image is None:
        raise OSError("Notice screenshot unavailable; stale fallback disabled")
    return image


def inspect(image):
    base = Path(getattr(s, "BASE_DIR", "."))
    return detect_notice(image, getattr(s, "NOTICES_DETECT_ROI", (0, 740, 390, 925)),
                         base / "images",
                         getattr(s, "NOTICES_TEMPLATE_GLOB", "Notices/*_frame.png"),
                         getattr(s, "NOTICES_MATCH_THRESHOLD", 0.96))


def check(frame):
    """Watcher check: a notice on the shared Frame, or None."""
    image = frame.img if frame is not None else None
    if image is None:
        return None
    try:
        match = inspect(image)
    except Exception:
        return None
    state.notices_last_score = match["score"]
    state.notices_last_scan_ts = time.time()
    if not match["found"]:
        state.notices_status = "No notices found"
        return None
    state.notices_status = "Notice visible"
    x1, y1 = match["roi"][:2]
    return f"{match['variant']} notice at ({x1},{y1})"


def _take_lock():
    from features import workflows
    workflows.take_lock()


def _sleep(seconds: float, cancelled=lambda: False) -> bool:
    end = time.monotonic() + max(0.0, float(seconds))
    while True:
        if cancelled():
            return False
        left = end - time.monotonic()
        if left <= 0:
            return True
        time.sleep(min(0.05, left))


def _dismiss(cancelled=lambda: False, log=None) -> str:
    count = 0
    limit = int(getattr(s, "NOTICES_MAX_PER_CYCLE", 10))
    if cancelled():
        return "cancelled"
    image = _image()
    state.notices_error = ""
    while True:
        if cancelled():
            return "cancelled"
        match = inspect(image)
        if cancelled():
            return "cancelled"
        state.notices_last_score = match["score"]
        state.notices_last_scan_ts = time.time()
        if not match["found"]:
            archive.clear_pending()
            state.notices_status = "No notices found"
            return "dismissed" if count else "none"
        if count >= limit:
            state.notices_status = "More notices pending"
            return "more"
        x1, y1, x2, y2 = match["roi"]
        ix1, iy1, ix2, iy2 = match["identity_roi"]
        h, w = image.shape[:2]
        j = getattr(s, "NOTICES_TAP_JITTER_PX", 4)
        if not (j <= s.NOTICES_TAP_X < w - j and j <= s.NOTICES_TAP_Y < h - j):
            raise ValueError("Notice tap position and jitter must fit inside the screenshot")
        if cancelled():
            return "cancelled"
        # Saving an attempt before the first tap must be under the action lock.
        if count == 0:
            _take_lock()
        identifier, attempted = archive.prepare(image[y1:y2, x1:x2], match["variant"],
                                                getattr(s, "NOTICES_MAX_ARCHIVE_MB", 100),
                                                identity=image[iy1:iy2, ix1:ix2])
        if attempted:
            state.notices_status = "Unchanged notice; waiting without another tap"
            return "unchanged"
        if cancelled():
            return "cancelled"
        archive.mark_attempted(identifier)
        if not tap(s.NOTICES_TAP_X, s.NOTICES_TAP_Y, jitter=j):
            raise OSError("Notice tap failed; unchanged image will not be clicked again")
        state.notices_clicked_count = getattr(state, "notices_clicked_count", 0) + 1
        count += 1
        _log(f"[NOTICES] saved {match['variant']} ({identifier}); tap sent", log)
        state.notices_status = "Checking next notice"
        if not _sleep(getattr(s, "NOTICES_POST_CLICK_DELAY_S", 0.35), cancelled):
            return "cancelled"
        image = _image()


def dismiss(cancelled=lambda: False, log=None) -> str:
    """One bounded dismiss run on fresh frames.

    Returns: "dismissed" | "none" | "more" | "unchanged" | "cancelled"."""
    try:
        return _dismiss(cancelled, log)
    except Exception as exc:
        state.notices_error = f"{type(exc).__name__}: {exc}"
        state.notices_status = "Retry required"
        _log(f"[NOTICES] {state.notices_error}", log)
        raise
