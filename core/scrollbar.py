"""The game's list scrollbar: where the thumb is, from one frame.

The game draws a scrollbar thumb at x 887-899, right of a full-page list and
left of the screen edge. It is translucent, so its brightness alone does not
tell it from the page behind it: compare its columns with the pixels just left
of it. Measured on 16 saved list frames (2026-12-26): every list frame reads
one thumb, and the Digsite tab, which has no list, reads none.

Pure: no settings, no device, no other feature. `features/upgrade_rows.py` has
its own `scroll_thumb` for the Upgrades page only; do not use that one for
other pages (on Contracts it reads the page header as the bar and answers "at
the top" everywhere). The page's track and the thumb's top at the list's top
are data in `config/screens.py` (`track`, `list_tops`).
"""
import numpy as np

THUMB_COLUMNS = (888, 898)   # the thumb's own columns
TRACK_COLUMNS = (874, 884)   # just left of it, for the contrast
THUMB_DIFF = 30              # grey levels brighter than the left columns
THUMB_GAP = 12               # px gap bridged inside one thumb
THUMB_MIN_H = 50             # a shorter run is not a thumb


def thumb(img, track):
    """(top, bottom) y of the scrollbar thumb inside `track` (y0, y1), or None.

    None for a missing, non-colour or too small image, for no track, or when
    no thumb is seen in the track. The thumb is the longest run of rows whose
    thumb columns are brighter than the columns just left of them, bridging
    gaps of up to THUMB_GAP px (a row of text or a divider crossing it).
    """
    if img is None or getattr(img, "ndim", 0) != 3 or img.shape[2] != 3:
        return None
    if track is None or len(track) != 2:
        return None
    y0, y1 = int(track[0]), int(track[1])
    if y0 < 0 or y1 > img.shape[0] or y1 - y0 < THUMB_MIN_H or img.shape[1] < THUMB_COLUMNS[1]:
        return None
    grey = img[y0:y1].astype(float).mean(axis=2)
    diff = (np.median(grey[:, THUMB_COLUMNS[0]:THUMB_COLUMNS[1]], axis=1)
            - np.median(grey[:, TRACK_COLUMNS[0]:TRACK_COLUMNS[1]], axis=1))
    on = diff > THUMB_DIFF
    best = None
    start = last = None
    for i in np.flatnonzero(on):
        if start is None or i - last - 1 > THUMB_GAP:
            start = i
        last = i
        if best is None or last - start > best[1] - best[0]:
            best = (start, last)
    if best is None or best[1] - best[0] < THUMB_MIN_H:
        return None
    return (y0 + int(best[0]), y0 + int(best[1]))
