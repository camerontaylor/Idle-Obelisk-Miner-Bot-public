# features/upgrades_nav.py - shared Upgrades list navigation helpers
"""Navigation shared by the `read_upgrade_rows` workflow step and the
build targets on the Upgrades page (owner 2026-12-16). Pure callback
interfaces so the workflow uses its own fresh-frame slot, scroll, sleep and
cancel check while a target step uses its screen/tap/sleep callbacks.
"""
import numpy as np

SCROLL_AREA = (850, 250, 900, 1350)
TOP_SWIPES = 16
TOP_SWIPE_MS = 900   # a slow drag: the list follows it ~1:1
LIST_PX_PER_THUMB_PX = 14.2   # the list moves 780 px while the scrollbar thumb moves 55 (2026-12-27 scan)
STILL_PX = 2.0      # mean absolute pixel change of two frames of the list


def same_list_view(img, previous):
    """Two frames of the Upgrades list show the same rows (no scroll between)."""
    return img.shape == previous.shape and \
        float(np.abs(img[150:1390].astype(np.int16) - previous[150:1390]).mean()) < STILL_PX


def to_top(screen, do_scroll, sleep, cancelled=lambda: False, log=lambda message: None,
           detailed=False, stop_at_heading=True):
    """Swipe the Upgrades list up to the World 2 heading or its top, at most
    TOP_SWIPES; a missing frame counts as no view. The game keeps the list
    where the last scan left it, late in a run up to ~11000 px from the top
    in the blank space below the last rows (2026-12-14 21:41).
    The top: the scrollbar thumb at the track's top (upgrade_rows.scroll_thumb),
    or, without a thumb, a frame matching the one before twice in a row (a
    dropped swipe is one still view). Blank frames below the rows look alike,
    so the thumb decides wherever it is seen: a thumb that moved is no still view.
    The swipes are slow drags: the list follows a slow drag about 1:1, a fast
    fling only ~300 px of 1000 (measured 2026-12-14 21:50).
    Stops early once the "World 2 Upgrades" heading is in view: the scan
    reads downwards from it. A drag still settling after the check moves the
    heading down at most to its place at the list top (y ~632 with World 1
    maxed); if the rows above it fill the screen there, the scan's frames
    find it on the way down, as when the swipes end at the top.
    `stop_at_heading=False` goes on to the real top: the Upgrade Pickaxe row is
    above that heading (2026-12-28 20:10: a scan from the heading missed it).
    `screen()` returns a fresh colour frame or None; `do_scroll` takes the
    core.scroll.scroll keyword arguments; `sleep(seconds)` waits.
    False when cancelled (CodeRabbit: no swipe after a cancel). With
    `detailed=True`, returns (ok, why): why is "heading", "thumb top",
    "still view", "cancelled" or "top not confirmed"; ok is False for
    cancelled and an unconfirmed top (the target must not treat that as a
    complete scan)."""
    from features import upgrade_rows

    def result(ok, why):
        return (ok, why) if detailed else ok

    top, top_thumb, still = None, None, 0
    for _ in range(TOP_SWIPES):
        if cancelled():
            return result(False, "cancelled")
        do_scroll("down", area=SCROLL_AREA, distance=1000, duration_ms=TOP_SWIPE_MS)
        sleep(0.6)
        img = screen()
        if img is None:
            continue   # CodeRabbit: a missing frame is no top; the cap bounds it
        if stop_at_heading and upgrade_rows.find_heading(img) is not None:
            return result(True, "heading")   # owner 2026-12-14: the scan starts here
        thumb = upgrade_rows.scroll_thumb(img)
        if thumb is not None and thumb[0] <= upgrade_rows.THUMB_AT_TOP:
            return result(True, "thumb top")
        if thumb is not None and top_thumb is not None:
            same = abs(thumb[0] - top_thumb[0]) <= 2
        else:
            same = top is not None and same_list_view(img, top)
        if same:
            still += 1
            if still >= 2:   # CodeRabbit: one still view may be a dropped swipe
                return result(True, "still view")
        else:
            still = 0
        top = img
        if thumb is not None:
            top_thumb = thumb   # CodeRabbit: a frame without a thumb keeps the last one seen
    log(f"[UPGRADES] list top not confirmed after {TOP_SWIPES} swipes")
    # The legacy bool keeps its old truthy result (the cap was reached);
    # only a detailed caller treats an unconfirmed top as incomplete.
    return result(False, "top not confirmed") if detailed else True
